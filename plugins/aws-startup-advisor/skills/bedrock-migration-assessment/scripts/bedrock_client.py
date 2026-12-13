#!/usr/bin/env python3
"""The live client for the latency and quality checks: one non-streamed Bedrock call per case, on the user's account.

It turns the transport in bedrock_transport.py into the `client(model_id, request)` that checks-core.run expects. For each
case it builds the request body for the model's client API, measures the wall-clock latency around the call, reads the
answer, its tool calls and its token counts back into one shape, and raises checks-core's CheckCallError on a failed call.
It streams nothing: latency is the time to the whole answer, and quality grades the whole answer.

The transport, the design reader and the request builder are separate so the builder and the reader can be tested offline:
`make_client` loads bedrock_transport.py (and so boto3 and aws-bedrock-token-generator) only when it is not given a transport.
"""
from __future__ import annotations

import importlib.util
import json
import time
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = _load("bma_client_core", "checks-core.py")  # the latency and quality checks use this instance, so all share one set of exception classes
CheckInputError = core.CheckInputError
APIS = ("converse", "chat_completions", "responses", "messages")


class TransportError(Exception):
    """What a transport raises for a failed call: bedrock_transport.make_transport builds its transport to raise this shape.

    kind is access, throttled, unavailable (a network, credentials or 5xx failure: no Bedrock verdict on the request), or
    request (Bedrock rejected the request). make_client turns it into checks-core's CheckCallError so run() can read its kind.
    """

    def __init__(self, status: int | None, message: str, kind: str = "request") -> None:
        super().__init__(message)
        self.status, self.message, self.kind = status, message, kind


def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


# ----------------------------------------------------------------------------- building the request
def _tool_parts(tool: Any) -> tuple[str, str | None, dict] | None:
    """(name, description, JSON Schema of the arguments) from a tool in any shape an application writes, or None.

    Recognised: Converse `toolSpec`, OpenAI Chat Completions `{type: function, function: {...}}`, OpenAI Responses and the plain
    `{name, description, parameters}`, and Anthropic Messages `{name, description, input_schema}`.
    """
    tool = _dict(tool)
    if isinstance(tool.get("toolSpec"), dict):
        spec = tool["toolSpec"]
        name, description, schema = spec.get("name"), spec.get("description"), _dict(spec.get("inputSchema")).get("json")
    elif isinstance(tool.get("function"), dict):
        name, description, schema = tool["function"].get("name"), tool["function"].get("description"), tool["function"].get("parameters")
    elif "input_schema" in tool:
        name, description, schema = tool.get("name"), tool.get("description"), tool["input_schema"]
    else:
        name, description, schema = tool.get("name"), tool.get("description"), tool.get("parameters")
    if not (isinstance(name, str) and name and isinstance(schema, dict)):
        return None
    return name, description if isinstance(description, str) else None, schema


def _tool_for(api: str, name: str, description: str | None, schema: dict) -> dict:
    described = {"description": description} if description else {}
    if api == "converse":
        return {"toolSpec": {"name": name, **described, "inputSchema": {"json": schema}}}
    if api == "chat_completions":
        return {"type": "function", "function": {"name": name, **described, "parameters": schema}}
    if api == "responses":
        return {"type": "function", "name": name, **described, "parameters": schema}
    return {"name": name, **described, "input_schema": schema}


def _format_parts(fmt: Any) -> tuple[str, dict | None, bool | None] | None:
    """(name, JSON Schema or None for JSON mode, strict) from a response format in any shape an application writes, or None.

    Recognised: OpenAI Chat Completions `json_schema`, OpenAI Responses and Anthropic `{type: json_schema, schema}`, Converse
    `structure.jsonSchema` (its schema is a JSON string), and OpenAI's `{type: json_object}`, which has no schema.
    """
    fmt = _dict(fmt)
    if fmt.get("type") == "json_object":
        return "json_object", None, None
    if fmt.get("type") != "json_schema":
        return None
    if isinstance(fmt.get("json_schema"), dict):
        inner = fmt["json_schema"]
        name, schema, strict = inner.get("name"), inner.get("schema"), inner.get("strict")
    elif isinstance(fmt.get("structure"), dict):
        inner = _dict(fmt["structure"].get("jsonSchema"))
        name, schema, strict = inner.get("name"), _parse(inner.get("schema")), None
    else:
        name, schema, strict = fmt.get("name"), fmt.get("schema"), fmt.get("strict")
    if not isinstance(schema, dict):
        return None
    return name if isinstance(name, str) and name else "response", schema, strict if isinstance(strict, bool) else None


def _format_for(api: str, name: str, schema: dict, strict: bool | None) -> dict:
    flag = {"strict": strict} if strict is not None else {}
    if api == "converse":
        return {"type": "json_schema", "structure": {"jsonSchema": {"schema": json.dumps(schema), "name": name}}}
    if api == "chat_completions":
        return {"type": "json_schema", "json_schema": {"name": name, **flag, "schema": schema}}
    if api == "responses":
        return {"type": "json_schema", "name": name, **flag, "schema": schema}
    return {"type": "json_schema", "schema": schema}


def _is_openai(model_id: str) -> bool:
    return core.base_id(model_id).startswith("openai.")


def build_body(api: str, model_id: str, request: dict) -> dict:
    """The request body for one case on its client API.

    `request` is a test-set case's request (checks-core._request_for): a `system` string, `messages` of plain text, an output
    limit, and the application's own `tools` and `response_format`. Those two are read in whichever of the four API shapes the
    application writes them (`_tool_parts`, `_format_parts`) and written in the shape this API reads, so one test set runs on
    every target. A tool or format that is in none of those shapes, or has no form on this API (OpenAI's `json_object` on
    Converse or Messages), raises CheckInputError `request_shape_unsupported`. What a shape cannot carry is dropped: a tool's
    `strict` flag and `tool_choice` are not sent.
    """
    system, messages, limit = request.get("system"), request["messages"], request["max_output_tokens"]
    if api not in APIS:
        raise CheckInputError("api_unknown", f"{api!r} is not one of {', '.join(APIS)}")
    tools: list[dict] = []
    for tool in _list(request.get("tools")):
        parts = _tool_parts(tool)
        if parts is None:
            raise CheckInputError("request_shape_unsupported", "a tool is not in a shape this check can convert "
                                  "(Converse toolSpec, OpenAI function, or Anthropic input_schema)")
        tools.append(_tool_for(api, *parts))
    fmt = request.get("response_format")
    format_parts = _format_parts(fmt) if fmt else None
    if fmt and format_parts is None:
        raise CheckInputError("request_shape_unsupported", "the response format is not a JSON Schema format this check can convert")
    if format_parts and format_parts[1] is None and api in ("converse", "messages"):
        raise CheckInputError("request_shape_unsupported", f"a json_object response format has no form on the {api} API; use a JSON Schema")
    rendered = ({"type": "json_object"} if format_parts and format_parts[1] is None else
                _format_for(api, *format_parts) if format_parts else None)
    if api == "converse":
        body: dict[str, Any] = {"messages": [{"role": m["role"], "content": [{"text": m["content"]}]} for m in messages],
                                "inferenceConfig": {"maxTokens": limit}}
        if system:
            body["system"] = [{"text": system}]
        if tools:
            body["toolConfig"] = {"tools": tools}
        if rendered:
            body["outputConfig"] = {"textFormat": rendered}
            if _is_openai(model_id):  # GPT on Converse needs this beside the schema, or the schema is not enforced
                body["additionalModelRequestFields"] = {"text": {"format": {"strict": True}}}
        return body
    if api == "chat_completions":
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": m["role"], "content": m["content"]} for m in messages]
        body = {"model": model_id, "messages": msgs, "max_completion_tokens": limit}
        if tools:
            body["tools"] = tools
        if rendered:
            body["response_format"] = rendered
        return body
    if api == "responses":
        inp = ([{"role": "system", "content": system}] if system else []) + [{"role": m["role"], "content": m["content"]} for m in messages]
        body = {"model": model_id, "input": inp, "max_output_tokens": limit}
        if tools:
            body["tools"] = tools
        if rendered:
            body["text"] = {"format": rendered}
        return body
    body = {"model": model_id, "max_tokens": limit, "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
    if system:
        body["system"] = system
    if tools:
        body["tools"] = tools
    if rendered:
        body["output_config"] = {"format": rendered}
    return body


def check_requests(test_set: dict, model_apis: dict[str, str]) -> None:
    """Build every case for every target before any call, and refuse naming each case and model that has no valid request.

    Run in `plan` and `run`, so a tool or format that cannot be sent to a target is found before the user is asked to pay.
    """
    problems = []
    for case in test_set["cases"]:
        request = {**case["request"], "max_output_tokens": case["request"].get("max_output_tokens", core.DEFAULT_MAX_OUTPUT_TOKENS)}
        for model_id, api in model_apis.items():
            try:
                build_body(api, model_id, request)
            except CheckInputError as exc:
                problems.append(f"case {case['id']} on {model_id} ({api}): {exc.detail}")
    if problems:
        raise CheckInputError("request_shape_unsupported", "; ".join(problems[:5]) + (f"; and {len(problems) - 5} more" if len(problems) > 5 else ""))


# ----------------------------------------------------------------------------- reading the answer
def _parse(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    return value


def read_answer(api: str, data: Any) -> dict:
    """A non-streamed answer in the shape checks-core grades: text, tool calls as {name, arguments}, and the token counts."""
    data = _dict(data)
    text, tool_calls = "", []
    if api == "converse":
        for block in _list(_dict(_dict(data.get("output")).get("message")).get("content")):
            block = _dict(block)
            text += block.get("text") or ""
            if "toolUse" in block:
                tool_calls.append({"name": _dict(block["toolUse"]).get("name"), "arguments": _dict(block["toolUse"]).get("input")})
        usage = _dict(data.get("usage"))
        tokens = (usage.get("inputTokens"), usage.get("outputTokens"))
    elif api == "chat_completions":
        message = _dict(_dict((_list(data.get("choices")) or [{}])[0]).get("message"))
        text = message.get("content") or ""
        for call in _list(message.get("tool_calls")):
            fn = _dict(_dict(call).get("function"))
            tool_calls.append({"name": fn.get("name"), "arguments": _parse(fn.get("arguments"))})
        usage = _dict(data.get("usage"))
        tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
    elif api == "responses":
        for item in _list(data.get("output")):
            item = _dict(item)
            if item.get("type") == "message":
                text += "".join(_dict(c).get("text") or "" for c in _list(item.get("content")))
            elif item.get("type") == "function_call":
                tool_calls.append({"name": item.get("name"), "arguments": _parse(item.get("arguments"))})
        usage = _dict(data.get("usage"))
        tokens = (usage.get("input_tokens"), usage.get("output_tokens"))
    else:
        for block in _list(data.get("content")):
            block = _dict(block)
            if block.get("type") == "text":
                text += block.get("text") or ""
            elif block.get("type") == "tool_use":
                tool_calls.append({"name": block.get("name"), "arguments": block.get("input")})
        usage = _dict(data.get("usage"))
        tokens = (usage.get("input_tokens"), usage.get("output_tokens"))
    return {"text": text, "tool_calls": tool_calls, "input_tokens": tokens[0], "output_tokens": tokens[1]}


# ----------------------------------------------------------------------------- the design reader both checks share
def read_design(design: Any) -> tuple[dict[str, str], list[dict]]:
    """({Bedrock model id -> the client API it is called on}, the rows left out and why), from aws-design-ai.json.

    The latency and quality checks call a model on exactly the API the design row records, because a model can answer on one
    API and fail on another. A row is left out, and named in `skipped`, when it is a bedrock-mantle row (this client does not
    reach that endpoint), an `invoke` row (an embedding or image model: not a text request), or a second row for a model the
    run already measures on another API (one model is measured once, on the first row's API).
    """
    rows = _dict(_dict(design).get("ai_architecture")).get("bedrock_models") if isinstance(design, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("aws_model_id"), str) for r in rows):
        raise CheckInputError("design_unreadable", "aws-design-ai.json has no ai_architecture.bedrock_models rows with model ids")
    out: dict[str, str] = {}
    skipped: list[dict] = []
    for row in rows:
        model, api = row["aws_model_id"], row.get("required_client_api")
        if str(row.get("migration_path", "")).startswith("mantle_"):
            skipped.append({"model_id": model, "api": api, "reason": "a bedrock-mantle row: this client does not call that endpoint"})
            continue
        if api == "invoke":
            skipped.append({"model_id": model, "api": api, "reason": "an embedding or image model on the invoke API: not a text request"})
            continue
        if api not in APIS:
            raise CheckInputError("api_unknown", f"{model} has client API {api!r}, not one of {', '.join(APIS)}")
        if model not in out:
            out[model] = api
        elif out[model] != api:
            skipped.append({"model_id": model, "api": api, "reason": f"already measured on {out[model]}; a model is measured once"})
    if not out:
        raise CheckInputError("design_unreadable", "aws-design-ai.json has no runtime Bedrock model this client can call")
    return out, skipped


def model_apis_from_design(design: Any) -> dict[str, str]:
    """{Bedrock model id -> the client API it is called on}, from aws-design-ai.json. See read_design for the rows it leaves out."""
    return read_design(design)[0]


def parse_target(pair: str) -> tuple[str, str]:
    """`<Bedrock model id>=<api>` -> (model id, api)."""
    model, _, api = pair.rpartition("=")
    if not model.strip() or api not in APIS:
        raise CheckInputError("target_invalid", f"{pair!r} is not <Bedrock model id>=<{' | '.join(APIS)}>")
    return model.strip(), api


# ----------------------------------------------------------------------------- the client
def make_client(region: str, model_apis: dict[str, str], transport: Callable | None = None, single_attempt: bool = True) -> Callable[[str, dict], dict]:
    """`client(model_id, request)` for checks-core.run: build the body, time the call, read the answer, raise CheckCallError on failure.

    `model_apis` maps each model id this run may call to its client API. `transport` is injected in tests; in a real run it is
    built from bedrock_transport.py, which needs boto3 and aws-bedrock-token-generator. `single_attempt` (default on) makes
    Converse calls without SDK retries, so a throttled attempt is a failed call; the quality check turns it off, because it
    does not use the time and a retry only recovers an answer.

    The latency is the transport's `elapsed_s` when it reports one: the request alone, with the token already minted. A
    transport that reports none is timed here around the whole call.
    """
    if transport is None:
        transport = _load("bma_client_transport", "bedrock_transport.py").make_transport(region, TransportError, single_attempt=single_attempt)

    def client(model_id: str, request: dict) -> dict:
        api = model_apis.get(model_id)
        if api is None:
            raise core.CheckCallError("unknown_model", f"no client API is known for {model_id}")
        body = build_body(api, model_id, request)
        started = time.perf_counter()
        try:
            raw = transport(api, model_id, body, False)
        except TransportError as exc:
            raise core.CheckCallError(exc.kind, exc.message)
        measured = _dict(raw).get("elapsed_s")
        seconds = measured if isinstance(measured, (int, float)) and not isinstance(measured, bool) and measured >= 0 else time.perf_counter() - started
        answer = read_answer(api, _dict(raw).get("json"))
        return {**answer, "latency_ms": round(seconds * 1000)}

    return client
