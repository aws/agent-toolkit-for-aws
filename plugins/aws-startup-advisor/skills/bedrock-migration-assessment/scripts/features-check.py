#!/usr/bin/env python3
"""Features check: does each feature the application uses work on its Bedrock target, on the API the application will call?

For every design row it sends small requests per feature to the target model on the row's client API and records the
feature as verified, needs_setting (it works only with a named request setting), failed (with the provider's message),
not_offered, or not_tested (with the reason). `plan` is offline. `run` calls
Bedrock on the user's account through a transport; the real one is in bedrock_transport.py and needs boto3 and
aws-bedrock-token-generator.
"""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import re
import struct
import sys
import zlib
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = _load("bma_features_core", "checks-core.py")
CheckInputError = core.CheckInputError

FEATURES = ("text", "streaming", "tool_calling", "tool_argument_streaming", "structured_output", "image_input", "reasoning_text")
APIS = ("converse", "chat_completions", "responses", "messages")
# integration.capabilities_summary flag -> the features it asks for
FROM_SCAN = {"text_generation": ("text",), "streaming": ("streaming",), "function_calling": ("tool_calling",), "vision": ("image_input",)}
LIVE_MIN_PIECES = 3
LIVE_MIN_SPREAD_S = 0.25
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]$")  # it becomes part of the host name the request is sent to
# The request-wide form of Claude's fine-grained tool streaming, for a model or API that does not take the per-tool field:
# https://docs.aws.amazon.com/bedrock/latest/userguide/model-parameters-anthropic-claude-messages-tool-use.html (read 2026-12-07).
TOOL_STREAMING_BETA = "fine-grained-tool-streaming-2025-05-14"
TIMING_REPEATS = 3  # one timing is noisy: tool-argument streaming is judged on the majority of this many calls
STATUSES = ("verified", "needs_setting", "failed", "not_offered", "not_tested")
ACTION_STATUSES = ("needs_setting", "failed", "not_offered")
INPUT_TOKENS_UPPER = 400  # every probe's prompt, tool and schema are far smaller; the image adds a few hundred at most
TOOL_FEATURES = ("tool_calling", "tool_argument_streaming")  # Claude adds a tool-use system prompt to a request with tools
OUTPUT_TOKENS = {"text": 64, "streaming": 300, "tool_calling": 1000, "tool_argument_streaming": 2000, "structured_output": 400,
                 "image_input": 200, "reasoning_text": 3000}

SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}, "country": {"type": "string"}}, "required": ["city", "country"],
          "additionalProperties": False}
TOOL = {"name": "save_note", "description": "Save a note", "parameters": {
    "type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"], "additionalProperties": False}}
PROMPTS = {
    "text": "Reply with the single word OK.",
    "streaming": "Count from 1 to 30, one number per line.",
    "tool_calling": "Call the save_note tool once with the text: hello",
    "tool_argument_streaming": "Call the save_note tool once. Its text must be an 80-word description of Paris.",
    "structured_output": "Give a city and its country.",
    "image_input": "What is the main colour of this image? Answer with one word.",
    "reasoning_text": ("Three boxes hold 5, 7 and 9 coins. You may move coins only from a larger box to a smaller one, one coin at a time. "
                       "What is the fewest moves to make all three equal? Explain briefly."),
}


class TransportError(Exception):
    """A transport raises this for a failed call. status is the HTTP status when there is one.

    kind is access, throttled, unavailable (a network, credentials or 5xx failure: no Bedrock verdict on the request), or request
    (Bedrock rejected the request, so the feature failed)."""

    def __init__(self, status: int | None, message: str, kind: str = "request") -> None:
        super().__init__(message)
        self.status, self.message, self.kind = status, message, kind


def red_png(size: int = 32) -> bytes:
    """A valid, solid red PNG, built here so the check ships no binary file."""
    raw = b"".join(b"\x00" + bytes((255, 0, 0)) * size for _ in range(size))

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(raw))
            + chunk(b"IEND", b""))


# ----------------------------------------------------------------------------- requests
def family(model_id: str) -> str:
    base = core.base_id(model_id)
    return "anthropic" if base.startswith("anthropic.") else "openai" if base.startswith("openai.") else "other"


def build_request(api: str, feature: str, model_id: str) -> tuple[dict, bool] | None:
    """The plain request body for one probe and whether it is streamed, or None when this API has no such probe."""
    prompt, limit = PROMPTS[feature], OUTPUT_TOKENS[feature]
    stream = feature in ("streaming", "tool_argument_streaming")
    tools = feature in ("tool_calling", "tool_argument_streaming")
    if api == "converse":
        content: list[dict] = [{"text": prompt}]
        if feature == "image_input":
            content.insert(0, {"image": {"format": "png", "source": {"bytes": red_png()}}})
        body: dict[str, Any] = {"messages": [{"role": "user", "content": content}], "inferenceConfig": {"maxTokens": limit}}
        if tools:
            body["toolConfig"] = {"tools": [{"toolSpec": {"name": TOOL["name"], "description": TOOL["description"],
                                                          "inputSchema": {"json": TOOL["parameters"]}}}]}
        if feature == "structured_output":
            body["outputConfig"] = {"textFormat": {"type": "json_schema", "structure": {"jsonSchema": {"schema": json.dumps(SCHEMA), "name": "place"}}}}
        return body, stream
    image = "data:image/png;base64," + base64.b64encode(red_png()).decode()
    if api == "chat_completions":
        if feature == "reasoning_text":
            return None
        user: Any = prompt if feature != "image_input" else [{"type": "text", "text": prompt}, {"type": "image_url", "image_url": {"url": image}}]
        body = {"model": model_id, "messages": [{"role": "user", "content": user}], "max_completion_tokens": limit}
        if tools:
            body["tools"] = [{"type": "function", "function": TOOL}]
        if feature == "structured_output":
            body["response_format"] = {"type": "json_schema", "json_schema": {"name": "place", "strict": True, "schema": SCHEMA}}
    elif api == "responses":
        body = {"model": model_id, "max_output_tokens": limit,
                "input": prompt if feature != "image_input" else [{"role": "user", "content": [
                    {"type": "input_text", "text": prompt}, {"type": "input_image", "image_url": image}]}]}
        if tools:
            body["tools"] = [{"type": "function", **TOOL}]
        if feature == "structured_output":
            body["text"] = {"format": {"type": "json_schema", "name": "place", "strict": True, "schema": SCHEMA}}
        if feature == "reasoning_text":
            body["reasoning"] = {"effort": "low"}
    elif api == "messages":
        user = prompt if feature != "image_input" else [
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": base64.b64encode(red_png()).decode()}},
            {"type": "text", "text": prompt}]
        body = {"model": model_id, "max_tokens": limit, "messages": [{"role": "user", "content": user}]}
        if tools:
            body["tools"] = [{"name": TOOL["name"], "description": TOOL["description"], "input_schema": TOOL["parameters"]}]
        if feature == "structured_output":
            body["output_config"] = {"format": {"type": "json_schema", "schema": SCHEMA}}
        if feature == "reasoning_text":
            body["thinking"] = {"type": "adaptive"}
    else:
        raise CheckInputError("api_unknown", f"{api!r} is not one of {', '.join(APIS)}")
    if stream:
        body["stream"] = True
    return body, stream


def settings_for(api: str, feature: str, model_id: str) -> list[tuple[str, Callable[[dict], None]]]:
    """Request settings to try when the plain request does not show the feature: (what to tell the user, how to change the body).

    Each was seen to change the outcome on Amazon Bedrock in us-east-1 on 2026-12-07. A setting is tried only after the plain
    request, so a feature that works without it is never reported as needing it.
    """
    fam = family(model_id)
    if api == "chat_completions" and feature in ("tool_calling", "tool_argument_streaming") and fam == "openai":
        return [("`reasoning_effort` set to `none`", lambda b: b.update(reasoning_effort="none"))]
    if api == "converse" and feature == "structured_output" and fam == "openai":
        # https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-56-terra.html: JSON Schema output on Converse
        # also needs this field beside the schema in outputConfig.
        return [('`additionalModelRequestFields` set to `{"text": {"format": {"strict": true}}}`',
                 lambda b: b.update(additionalModelRequestFields={"text": {"format": {"strict": True}}}))]
    if api == "messages" and feature == "tool_argument_streaming":
        return [("`eager_input_streaming: true` on the tool definition", lambda b: b["tools"][0].update(eager_input_streaming=True)),
                (f'`anthropic_beta` set to `["{TOOL_STREAMING_BETA}"]`', lambda b: b.update(anthropic_beta=[TOOL_STREAMING_BETA]))]
    if api == "converse" and feature == "tool_argument_streaming" and fam == "anthropic":
        return [(f'`additionalModelRequestFields` set to `{{"anthropic_beta": ["{TOOL_STREAMING_BETA}"]}}`',
                 lambda b: b.update(additionalModelRequestFields={"anthropic_beta": [TOOL_STREAMING_BETA]}))]
    if feature == "reasoning_text":
        if api == "messages":
            return [('`thinking` set to `{"type": "adaptive", "display": "summarized"}`',
                     lambda b: b.update(thinking={"type": "adaptive", "display": "summarized"}))]
        if api == "responses":
            return [('`reasoning` set to `{"effort": "low", "summary": "auto"}` (any effort, with `summary`)',
                     lambda b: b.update(reasoning={"effort": "low", "summary": "auto"}))]
        if api == "converse" and fam == "anthropic":
            return [('`additionalModelRequestFields` set to `{"thinking": {"type": "adaptive", "display": "summarized"}}`',
                     lambda b: b.update(additionalModelRequestFields={"thinking": {"type": "adaptive", "display": "summarized"}}))]
        if api == "converse" and fam == "openai":
            return [('`additionalModelRequestFields` set to `{"reasoning": {"effort": "low", "summary": "auto"}}` (any effort, with `summary`)',
                     lambda b: b.update(additionalModelRequestFields={"reasoning": {"effort": "low", "summary": "auto"}}))]
    return []


def variants(api: str, feature: str, model_id: str) -> list[tuple[str | None, dict, bool]] | None:
    """The plain request first, then the same request with each setting from settings_for. None when the API has no such probe."""
    built = build_request(api, feature, model_id)
    if built is None:
        return None
    out: list[tuple[str | None, dict, bool]] = [(None, built[0], built[1])]
    for label, change in settings_for(api, feature, model_id):
        body, stream = build_request(api, feature, model_id)
        change(body)
        out.append((label, body, stream))
    return out


def repeats_of(feature: str) -> int:
    return TIMING_REPEATS if feature == "tool_argument_streaming" else 1


# ----------------------------------------------------------------------------- reading answers
def _list(value: Any) -> list:
    return value if isinstance(value, list) else []


def _dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _answer(api: str, data: Any) -> dict:
    """A non-streamed answer in one shape: text, the names and arguments of tool calls, reasoning text, tokens."""
    data = _dict(data)
    text, tool_calls, reasoning, reasoning_blocks = "", [], "", 0
    if api == "converse":
        for block in _list(_dict(_dict(data.get("output")).get("message")).get("content")):
            block = _dict(block)
            text += block.get("text") or ""
            if "toolUse" in block:
                tool_calls.append((_dict(block["toolUse"]).get("name"), _dict(block["toolUse"]).get("input")))
            if "reasoningContent" in block:
                reasoning_blocks += 1
                reasoning += _dict(_dict(block["reasoningContent"]).get("reasoningText")).get("text") or ""
        usage = _dict(data.get("usage"))
        tokens = (usage.get("inputTokens"), usage.get("outputTokens"))
    elif api == "chat_completions":
        message = _dict(_dict((_list(data.get("choices")) or [{}])[0]).get("message"))
        text = message.get("content") or ""
        for call in _list(message.get("tool_calls")):
            fn = _dict(_dict(call).get("function"))
            tool_calls.append((fn.get("name"), _parse(fn.get("arguments"))))
        usage = _dict(data.get("usage"))
        tokens = (usage.get("prompt_tokens"), usage.get("completion_tokens"))
    elif api == "responses":
        for item in _list(data.get("output")):
            item = _dict(item)
            if item.get("type") == "message":
                text += "".join(_dict(c).get("text") or "" for c in _list(item.get("content")))
            elif item.get("type") == "function_call":
                tool_calls.append((item.get("name"), _parse(item.get("arguments"))))
            elif item.get("type") == "reasoning":
                reasoning_blocks += 1
                reasoning += "".join(_dict(s).get("text") or "" for s in _list(item.get("summary")))
        usage = _dict(data.get("usage"))
        tokens = (usage.get("input_tokens"), usage.get("output_tokens"))
    else:
        for block in _list(data.get("content")):
            block = _dict(block)
            if block.get("type") == "text":
                text += block.get("text") or ""
            elif block.get("type") == "tool_use":
                tool_calls.append((block.get("name"), block.get("input")))
            elif block.get("type") == "thinking":
                reasoning_blocks += 1
                reasoning += block.get("thinking") or ""
        usage = _dict(data.get("usage"))
        tokens = (usage.get("input_tokens"), usage.get("output_tokens"))
    return {"text": text, "tool_calls": tool_calls, "reasoning": reasoning, "reasoning_blocks": reasoning_blocks,
            "input_tokens": core._count(tokens[0]), "output_tokens": core._count(tokens[1])}


def _parse(value: Any) -> Any:
    if isinstance(value, str):
        try:
            return json.loads(value)
        except json.JSONDecodeError:
            return None
    return value


def _delta_times(api: str, events: Any, kind: str) -> list[float]:
    """Arrival times, in seconds, of the streamed pieces of text (`kind` text) or of a tool call's arguments (`kind` tool)."""
    times = []
    for item in _list(events):
        if not (isinstance(item, (list, tuple)) and len(item) == 2 and isinstance(item[0], (int, float))):
            continue
        at, event = float(item[0]), _dict(item[1])
        if api == "converse":
            delta = _dict(_dict(event.get("contentBlockDelta")).get("delta"))
            hit = bool(delta.get("text")) if kind == "text" else bool(_dict(delta.get("toolUse")).get("input"))
        elif api == "chat_completions":
            delta = _dict(_dict((_list(event.get("choices")) or [{}])[0]).get("delta"))
            hit = bool(delta.get("content")) if kind == "text" else any(
                _dict(_dict(c).get("function")).get("arguments") for c in _list(delta.get("tool_calls")))
        elif api == "responses":
            hit = event.get("type") == ("response.output_text.delta" if kind == "text" else "response.function_call_arguments.delta") \
                and bool(event.get("delta"))
        else:
            delta = _dict(event.get("delta"))
            hit = event.get("type") == "content_block_delta" and (
                (delta.get("type") == "text_delta" and bool(delta.get("text"))) if kind == "text"
                else (delta.get("type") == "input_json_delta" and bool(delta.get("partial_json"))))
        if hit:
            times.append(at)
    return times


def judge(api: str, feature: str, response: dict) -> tuple[bool, str]:
    """Whether one answer shows the feature, with one sentence a person can act on."""
    if feature in ("streaming", "tool_argument_streaming"):
        times = _delta_times(api, response.get("events"), "text" if feature == "streaming" else "tool")
        spread = round(times[-1] - times[0], 2) if times else 0.0
        if feature == "streaming":
            if len(times) >= 2:
                return True, f"The answer arrived in {len(times)} pieces over {spread} s."
            return False, f"The answer arrived in {len(times)} piece(s), so it was not streamed."
        if not times:
            return False, "The model did not send a tool call in the stream."
        if len(times) >= LIVE_MIN_PIECES and spread >= LIVE_MIN_SPREAD_S:
            return True, f"The tool arguments arrived in {len(times)} pieces over {spread} s."
        return False, (f"The tool call works, but its arguments arrived in {len(times)} piece(s) within {spread} s, all at once. "
                       "An interface that shows tool arguments as they are written (generated code, a long draft) will show nothing until the end.")
    answer = _answer(api, response.get("json"))
    if feature == "text":
        return (True, "The model answered.") if answer["text"].strip() else (False, "The answer had no text.")
    if feature == "tool_calling":
        named = [args for name, args in answer["tool_calls"] if name == TOOL["name"]]
        if named and isinstance(named[0], dict) and isinstance(named[0].get("text"), str) and set(named[0]) <= set(TOOL["parameters"]["properties"]):
            return True, "The model called the tool with arguments that match its schema."
        return False, ("The model called the tool with arguments that do not match its schema." if named
                       else "The model answered without calling the tool.")
    if feature == "structured_output":
        parsed = _parse(answer["text"])
        if isinstance(parsed, dict) and set(parsed) == set(SCHEMA["required"]) and all(isinstance(v, str) for v in parsed.values()):
            return True, "The answer was JSON that matches the schema."
        return False, "The answer was not JSON that matches the schema."
    if feature == "image_input":
        return (True, "The model read the image.") if "red" in answer["text"].lower() else (
            False, "The model did not name the image's colour, so it may not have read the image.")
    if answer["reasoning"].strip():
        return True, "The answer came with reasoning text."
    if answer["reasoning_blocks"]:
        return False, "A reasoning block came back with no text in it, so the application has nothing to show."
    return False, "No reasoning came back."


# ----------------------------------------------------------------------------- what to probe
def targets_from_design(design: dict) -> list[dict]:
    rows = _dict(design.get("ai_architecture")).get("bedrock_models") if isinstance(design, dict) else None
    if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("aws_model_id"), str) for r in rows):
        raise CheckInputError("design_unreadable", "aws-design-ai.json has no ai_architecture.bedrock_models rows with model ids")
    out, seen = [], set()
    for row in rows:
        key = (row["aws_model_id"], row.get("required_client_api"), str(row.get("migration_path", "")).startswith("mantle_"))
        if key not in seen:
            seen.add(key)
            out.append({"model_id": key[0], "api": key[1], "mantle": key[2], "source_models": []})
        next(t for t in out if (t["model_id"], t["api"], t["mantle"]) == key)["source_models"].append(row.get("source_model_id"))
    return out


def targets_from_map(pairs: list[str]) -> list[dict]:
    out = []
    for pair in pairs:
        model, _, api = pair.rpartition("=")
        if not model.strip() or api not in APIS:
            raise CheckInputError("target_invalid", f"{pair!r} is not <Bedrock model id>=<{' | '.join(APIS)}>")
        out.append({"model_id": model.strip(), "api": api, "mantle": False, "source_models": []})
    return out


def features_from_profile(profile: Any) -> list[str]:
    """The features the code scan found in use. Tool arguments while streaming is added when the code both streams and calls tools."""
    summary = _dict(_dict(_dict(profile).get("integration")).get("capabilities_summary"))
    found = [f for flag, features in FROM_SCAN.items() if summary.get(flag) is True for f in features]
    if any(_dict(w).get("structured_output") is True for w in _list(_dict(profile).get("workloads"))):
        found.append("structured_output")
    if "streaming" in found and "tool_calling" in found:
        found.append("tool_argument_streaming")
    return [f for f in FEATURES if f in found]


def plan(targets: list[dict], features: list[str], ceiling_usd: float = core.DEFAULT_CEILING_USD, excluded: dict | None = None,
         pricing: dict | None = None) -> dict:
    """Every probe that would run, what is left out and why, and the most the run could cost. Makes no call."""
    unknown = [f for f in features if f not in FEATURES]
    if unknown or not features:
        raise CheckInputError("feature_unknown", f"features must be chosen from {', '.join(FEATURES)}" + (f"; got {', '.join(unknown)}" if unknown else ""))
    if not (isinstance(ceiling_usd, (int, float)) and not isinstance(ceiling_usd, bool) and ceiling_usd > 0):
        raise CheckInputError("ceiling_invalid", "the spend ceiling must be above zero")
    features = [f for f in FEATURES if f in features]
    planned = []
    for target in targets:
        entry = {**target, "probes": [], "not_tested": [], "upper_cost_usd": 0.0}
        planned.append(entry)
        cand = core.candidates([target["model_id"]], excluded, pricing)[0]
        why = None
        if target["mantle"]:
            why = "this check does not cover the bedrock-mantle endpoint yet"
        elif target["api"] not in APIS:
            why = f"this check has no probe for the {target['api']} API (an embedding or image call, or an API it does not know)"
        elif not cand["usable"]:
            why = cand["refused_because"]
        if why:
            entry["not_tested"] = [{"feature": f, "reason": why} for f in features]
            continue
        price = cand["price_per_1m"]
        entry["price_basis"] = price["basis"]
        for feature in features:
            tries = variants(target["api"], feature, target["model_id"])
            if tries is None:
                entry["not_tested"].append({"feature": feature, "reason": f"the {target['api']} API does not return this; it is not a fault of the model"})
                continue
            input_upper = INPUT_TOKENS_UPPER + (core.TOOL_USE_OVERHEAD_TOKENS if feature in TOOL_FEATURES else 0)
            call = (input_upper * price["input"] + OUTPUT_TOKENS[feature] * price["output"]) / 1_000_000
            calls = len(tries) * repeats_of(feature)
            entry["probes"].append({"feature": feature, "max_calls": calls, "call_upper_cost_usd": round(call, 6), "upper_cost_usd": round(call * calls, 6)})
            entry["upper_cost_usd"] = round(entry["upper_cost_usd"] + call * calls, 6)
    total = round(sum(t["upper_cost_usd"] for t in planned), 4)
    return {"ok": True, "features": features, "max_calls": sum(p["max_calls"] for t in planned for p in t["probes"]), "upper_cost_usd": total,
            "ceiling_usd": ceiling_usd,
            "within_ceiling": total <= ceiling_usd, "targets": planned}


# ----------------------------------------------------------------------------- run
class _Stop(Exception):
    """Ends one probe early: the account has no access, the call was throttled, the ceiling was reached, or the call could not be made."""

    def __init__(self, detail: str, error: str | None = None, access: bool = False) -> None:
        super().__init__(detail)
        self.detail, self.error, self.access = detail, error, access


def _probe(target: dict, probe: dict, transport: Callable, budget: dict) -> dict:
    """Run one feature's requests: the plain one, then each setting, stopping at the first that shows the feature."""
    api, model_id, feature = target["api"], target["model_id"], probe["feature"]
    repeats = repeats_of(feature)
    plain: tuple[str, str | None] | None = None
    tried: list[str] = []  # what happened with each setting, in words
    for label, body, stream in variants(api, feature, model_id):
        shown, detail, error = 0, "", None
        for _ in range(repeats):
            if budget["spent"] + probe["call_upper_cost_usd"] > budget["ceiling"]:
                raise _Stop("spend ceiling reached")
            budget["spent"] += probe["call_upper_cost_usd"]  # counted before the call, so a failed call still counts
            budget["calls"] += 1
            try:
                ok, detail = judge(api, feature, _dict(transport(api, model_id, body, stream)))
                shown += ok
            except TransportError as exc:
                if exc.kind == "access":
                    raise _Stop("the account cannot call this model, so no feature was tested", exc.message, access=True)
                if exc.kind == "throttled":
                    raise _Stop("the call was throttled; run the check again", exc.message)
                if exc.kind == "unavailable":
                    raise _Stop("the call did not reach a Bedrock verdict (a network, credentials or service error); run the check again", exc.message)
                detail, error = "Bedrock rejected the request.", exc.message
                break  # the same request is rejected every time
            except Exception as exc:  # noqa: BLE001 - whatever a transport raises is a probe that could not run, never a crash mid-run
                raise _Stop("the call could not be made", f"{type(exc).__name__}: {exc}")
        works = error is None and shown * 2 > repeats
        if repeats > 1 and error is None:
            detail = f"{shown} of {repeats} calls streamed the arguments live. Last call: {detail}"
        if works and label is None:
            return {"feature": feature, "status": "verified", "detail": detail}
        if works:
            out = {"feature": feature, "status": "needs_setting", "setting": label,
                   "detail": f"Works only with {label}. Without it: {plain[0]}"}
            return {**out, "error": plain[1]} if plain[1] else out
        if label is None:
            plain = (detail, error)
        else:
            tried.append(f"With {label}: {detail}")
    detail, error = plain
    if feature == "reasoning_text" and error is None and detail == "No reasoning came back." and not tried:
        return {"feature": feature, "status": "not_offered",
                "detail": "The model returned no reasoning, and this check knows no request setting that asks this model for it."}
    if tried:
        detail += " " + " ".join(tried)
    out = {"feature": feature, "status": "failed", "detail": detail}
    return {**out, "error": error} if error else out


def run(planned: dict, transport: Callable[[str, str, dict, bool], dict]) -> dict:
    """Send each planned probe through `transport(api, model_id, body, stream)` and judge the answers.

    The transport returns {"json": ...} for a plain call and {"events": [(seconds, event), ...]} for a streamed one, or raises
    TransportError. A model the account cannot call stops that target's remaining probes: it is an access problem, not a feature result.
    """
    budget = {"spent": 0.0, "ceiling": planned["ceiling_usd"], "calls": 0}
    results = []
    for target in planned["targets"]:
        features = [{"feature": n["feature"], "status": "not_tested", "detail": n["reason"]} for n in target["not_tested"]]
        blocked = None
        for probe in target["probes"]:
            if blocked:
                features.append({"feature": probe["feature"], "status": "not_tested", "detail": blocked})
                continue
            try:
                features.append(_probe(target, probe, transport, budget))
            except _Stop as stop:
                blocked = stop.detail if stop.access else None
                features.append({"feature": probe["feature"], "status": "not_tested", "detail": stop.detail, **({"error": stop.error} if stop.error else {})})
        features.sort(key=lambda f: FEATURES.index(f["feature"]))
        statuses = {f["status"] for f in features}
        status = ("no_access" if blocked else "action_needed" if statuses & set(ACTION_STATUSES) else "all_verified" if statuses == {"verified"}
                  else "partly_tested" if "verified" in statuses else "not_tested")
        results.append({"model_id": target["model_id"], "api": target["api"], "endpoint": "bedrock-mantle" if target["mantle"] else "bedrock-runtime",
                        "source_models": target["source_models"], "status": status, "features": features})
    order = ("action_needed", "no_access", "not_tested", "partly_tested", "all_verified")
    overall = min((r["status"] for r in results), key=order.index) if results else "not_tested"
    return core.build_result(
        "features", overall,
        {"features": planned["features"], "ceiling_usd": planned["ceiling_usd"], "upper_cost_usd": planned["upper_cost_usd"], "calls_made": budget["calls"],
         "counted_toward_ceiling_usd": round(budget["spent"], 4)},
        results,
        [{"model_id": r["model_id"], "api": r["api"], "feature": f["feature"], "reason": f["detail"]}
         for r in results for f in r["features"] if f["status"] == "not_tested"],
        ["Each feature was tested with one small request, not with the application's own prompts. A verified feature works for that request.",
         f"Tool arguments count as streamed live when they arrive in at least {LIVE_MIN_PIECES} pieces spread over at least {LIVE_MIN_SPREAD_S} s, "
         f"in most of {TIMING_REPEATS} calls.",
         "needs_setting means the plain request did not show the feature and the same request with the named setting did.",
         "The amount counted toward the ceiling is the most each call could cost, not the amount billed."])


# ----------------------------------------------------------------------------- command line
def _inputs(args) -> tuple[list[dict], list[str]]:
    if args.target:
        targets = targets_from_map(args.target)
    else:
        targets = targets_from_design(core._read_json(args.run_dir / "aws-design-ai.json", "design"))
    features = list(args.feature)
    profile_path = args.run_dir / "ai-workload-profile.json"
    if not args.only_named_features and profile_path.exists():
        features += features_from_profile(core._read_json(profile_path, "profile"))
    if not features:
        raise CheckInputError("no_feature", "the profile records no feature in use; name the features to test with --feature")
    return targets, features


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run"))
    parser.add_argument("run_dir", type=Path, help="the run directory, or any directory when --target is used")
    parser.add_argument("--target", action="append", default=[], metavar="MODEL=API", help=f"use instead of aws-design-ai.json; API is one of {', '.join(APIS)}")
    parser.add_argument("--feature", action="append", default=[], choices=FEATURES, help="a feature to test besides those the code scan found")
    parser.add_argument("--only-named-features", action="store_true", help="test only the --feature values")
    parser.add_argument("--ceiling-usd", type=float, default=core.DEFAULT_CEILING_USD)
    parser.add_argument("--region", help="the AWS Region to call (run only)")
    parser.add_argument("--out", type=Path, help="write the result here as well as printing it (run only)")
    args = parser.parse_args(argv)
    write_error = None
    try:
        targets, features = _inputs(args)
        planned = plan(targets, features, args.ceiling_usd)
        if args.command == "plan":
            out = planned
        else:
            if not args.region:
                raise CheckInputError("region_missing", "run needs --region, the Region the design targets")
            if not REGION.fullmatch(args.region):
                raise CheckInputError("region_invalid", f"{args.region!r} is not an AWS Region name such as us-east-1")
            if not planned["within_ceiling"]:
                raise CheckInputError("over_ceiling", f"the planned calls could cost {planned['upper_cost_usd']} US dollars, above the "
                                      f"{planned['ceiling_usd']} ceiling; test fewer features or models, or raise --ceiling-usd")
            if args.out:  # before the first paid call, so an unusable path costs nothing
                try:
                    args.out.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise CheckInputError("out_unusable", f"cannot create the folder for --out {args.out}: {exc}")
            try:
                transport = _load("bma_features_transport", "bedrock_transport.py").make_transport(args.region, TransportError)
            except ImportError as exc:
                raise CheckInputError("dependencies_missing", f"{exc}. Run with: uv run --no-project --with 'boto3>=1.35,<2' "
                                      "--with 'aws-bedrock-token-generator>=1,<2' python3 <this script> run ...")
            out = run(planned, transport)
            if args.out:
                try:
                    args.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
                except OSError as exc:  # the calls are paid for, so the result is still printed below
                    write_error = f"could not write the result to {args.out}: {exc}"
    except CheckInputError as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1
    print(json.dumps(out, indent=2, default=lambda o: f"<{len(o)} bytes>" if isinstance(o, bytes) else str(o)))
    if write_error:
        print(write_error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
