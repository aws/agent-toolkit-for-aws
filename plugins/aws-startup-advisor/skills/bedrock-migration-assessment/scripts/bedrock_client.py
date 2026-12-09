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


core = _load("bma_client_core", "checks-core.py")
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
def build_body(api: str, model_id: str, request: dict) -> dict:
    """The request body for one case on its client API.

    `request` is a test-set case's request (checks-core._request_for): a `system` string, `messages` of plain text, an output
    limit, and the application's own `tools` and `response_format` copied as they are. Those two are placed in the field each
    API reads them from and are not rewritten, so a case that uses them must carry them in that API's own shape, the same shape
    the application sends (the guide says which field each API reads, with the features check's bodies as the worked example).
    """
    system, messages, limit = request.get("system"), request["messages"], request["max_output_tokens"]
    tools, response_format = request.get("tools"), request.get("response_format")
    if api == "converse":
        body: dict[str, Any] = {"messages": [{"role": m["role"], "content": [{"text": m["content"]}]} for m in messages],
                                "inferenceConfig": {"maxTokens": limit}}
        if system:
            body["system"] = [{"text": system}]
        if tools:
            body["toolConfig"] = {"tools": tools}
        if response_format:
            body["outputConfig"] = {"textFormat": response_format}
        return body
    if api == "chat_completions":
        msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": m["role"], "content": m["content"]} for m in messages]
        body = {"model": model_id, "messages": msgs, "max_completion_tokens": limit}
        if tools:
            body["tools"] = tools
        if response_format:
            body["response_format"] = response_format
        return body
    if api == "responses":
        inp = ([{"role": "system", "content": system}] if system else []) + [{"role": m["role"], "content": m["content"]} for m in messages]
        body = {"model": model_id, "input": inp, "max_output_tokens": limit}
        if tools:
            body["tools"] = tools
        if response_format:
            body["text"] = {"format": response_format}
        return body
    if api == "messages":
        body = {"model": model_id, "max_tokens": limit, "messages": [{"role": m["role"], "content": m["content"]} for m in messages]}
        if system:
            body["system"] = system
        if tools:
            body["tools"] = tools
        if response_format:
            body["output_config"] = {"format": response_format}
        return body
    raise CheckInputError("api_unknown", f"{api!r} is not one of {', '.join(APIS)}")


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
def model_apis_from_design(design: Any) -> dict[str, str]:
    """{Bedrock model id -> the client API it is called on}, from aws-design-ai.json. Leaves out bedrock-mantle rows.

    The latency and quality checks call a model on exactly the API the design row records, because a model can answer on one
    API and fail on another. A mantle row is skipped: this client does not reach the bedrock-mantle endpoint.
    """
    rows = _dict(_dict(design).get("ai_architecture")).get("bedrock_models") if isinstance(design, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("aws_model_id"), str) for r in rows):
        raise CheckInputError("design_unreadable", "aws-design-ai.json has no ai_architecture.bedrock_models rows with model ids")
    out: dict[str, str] = {}
    for row in rows:
        if str(row.get("migration_path", "")).startswith("mantle_"):
            continue
        api = row.get("required_client_api")
        if api not in APIS:
            raise CheckInputError("api_unknown", f"{row['aws_model_id']} has client API {api!r}, not one of {', '.join(APIS)}")
        out.setdefault(row["aws_model_id"], api)
    if not out:
        raise CheckInputError("design_unreadable", "aws-design-ai.json has no runtime Bedrock model this client can call")
    return out


def parse_target(pair: str) -> tuple[str, str]:
    """`<Bedrock model id>=<api>` -> (model id, api)."""
    model, _, api = pair.rpartition("=")
    if not model.strip() or api not in APIS:
        raise CheckInputError("target_invalid", f"{pair!r} is not <Bedrock model id>=<{' | '.join(APIS)}>")
    return model.strip(), api


# ----------------------------------------------------------------------------- the client
def make_client(region: str, model_apis: dict[str, str], transport: Callable | None = None) -> Callable[[str, dict], dict]:
    """`client(model_id, request)` for checks-core.run: build the body, time the call, read the answer, raise CheckCallError on failure.

    `model_apis` maps each model id this run may call to its client API. `transport` is injected in tests; in a real run it is
    built from bedrock_transport.py, which needs boto3 and aws-bedrock-token-generator. The wall-clock latency is measured here,
    around the one transport call, so it is the time to the whole answer.
    """
    if transport is None:
        transport = _load("bma_client_transport", "bedrock_transport.py").make_transport(region, TransportError)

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
        latency_ms = round((time.perf_counter() - started) * 1000)
        answer = read_answer(api, _dict(raw).get("json"))
        return {**answer, "latency_ms": latency_ms}

    return client
