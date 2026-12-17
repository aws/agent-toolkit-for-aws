"""bedrock-migration-assessment features check: each feature on the API the application calls, judged offline with a fake transport."""
from __future__ import annotations

import importlib.util
import io
import json
import subprocess
import sys
import types
import urllib.error
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
SCRIPT = BMA / "scripts" / "features-check.py"
GUIDE = (BMA / "references/checks/features-check.md").read_text(encoding="utf-8")


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


FC = _module("bma_features_check", "features-check.py")
TRANSPORT = _module("bma_bedrock_transport", "bedrock_transport.py")
CLAUDE, GPT, OTHER = "us.anthropic.model-c", "us.openai.model-g", "us.other.model-o"
PRICING = {"models": {m: {"rates": {"us": {"input": 1.0, "output": 10.0}}} for m in ("anthropic.model-c", "openai.model-g", "other.model-o")}}
LIVE, BURST = [1.0, 1.2, 1.5, 1.9], [1.0, 1.0, 1.01, 1.02]


def _target(model_id: str = CLAUDE, api: str = "converse", mantle: bool = False) -> dict:
    return {"model_id": model_id, "api": api, "mantle": mantle, "source_models": ["src"]}


def _plan(feature: str, model_id: str = CLAUDE, api: str = "converse", ceiling: float = 5.0) -> dict:
    return FC.plan([_target(model_id, api)], [feature], ceiling, excluded={}, pricing=PRICING)


def _answer(api: str, text: str = "", tool: dict | None = None, reasoning: str | None = None) -> dict:
    """A plain answer in the API's own shape. reasoning "" is a reasoning block with no text."""
    if api == "converse":
        content = [{"text": text}] if text else []
        content += [{"toolUse": {"name": "save_note", "input": tool}}] if tool is not None else []
        content += [{"reasoningContent": {"reasoningText": {"text": reasoning}}}] if reasoning is not None else []
        return {"json": {"output": {"message": {"content": content}}, "usage": {"inputTokens": 5, "outputTokens": 7}}}
    if api == "chat_completions":
        calls = [{"function": {"name": "save_note", "arguments": json.dumps(tool)}}] if tool is not None else None
        return {"json": {"choices": [{"message": {"content": text, "tool_calls": calls}}]}}
    if api == "responses":
        output = [{"type": "message", "content": [{"type": "output_text", "text": text}]}]
        output += [{"type": "function_call", "name": "save_note", "arguments": json.dumps(tool)}] if tool is not None else []
        output += [{"type": "reasoning", "summary": [{"type": "summary_text", "text": reasoning}] if reasoning else []}] if reasoning is not None else []
        return {"json": {"output": output}}
    content = [{"type": "text", "text": text}]
    content += [{"type": "tool_use", "name": "save_note", "input": tool}] if tool is not None else []
    content += [{"type": "thinking", "thinking": reasoning}] if reasoning is not None else []
    return {"json": {"content": content}}


def _events(api: str, kind: str, times: list[float]) -> dict:
    def event() -> dict:
        if api == "converse":
            return {"contentBlockDelta": {"delta": {"text": "x"} if kind == "text" else {"toolUse": {"input": "x"}}}}
        if api == "chat_completions":
            return {"choices": [{"delta": {"content": "x"} if kind == "text" else {"tool_calls": [{"function": {"arguments": "x"}}]}}]}
        if api == "responses":
            return {"type": "response.output_text.delta" if kind == "text" else "response.function_call_arguments.delta", "delta": "x"}
        return {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "x"} if kind == "text" else {"type": "input_json_delta", "partial_json": "x"}}
    return {"events": [(t, event()) for t in times]}


def _scripted(*steps):
    """A transport that returns or raises each step in turn and records the request bodies."""
    queue, bodies = list(steps), []

    def transport(api: str, model_id: str, body: dict, stream: bool) -> dict:
        bodies.append(body)
        step = queue.pop(0)
        if isinstance(step, Exception):
            raise step
        return step
    transport.bodies = bodies
    return transport


def _feature(result: dict, feature: str | None = None) -> dict:
    features = result["targets"][0]["features"]
    return features[0] if feature is None else next(f for f in features if f["feature"] == feature)


def _code(fn, *args, **kwargs) -> str:
    with pytest.raises(FC.CheckInputError) as err:
        fn(*args, **kwargs)
    assert err.value.detail
    return err.value.code


# --------------------------------------------------------------------------- requests
@pytest.mark.parametrize("api", FC.APIS)
@pytest.mark.parametrize("feature", FC.FEATURES)
def test_every_probe_is_a_small_request_on_its_own_api(api, feature) -> None:
    built = FC.build_request(api, feature, GPT)
    if (api, feature) == ("chat_completions", "reasoning_text"):
        assert built is None
        return
    body, stream = built
    assert stream is (feature in ("streaming", "tool_argument_streaming"))
    limit = {"converse": lambda b: b["inferenceConfig"]["maxTokens"], "chat_completions": lambda b: b["max_completion_tokens"],
             "responses": lambda b: b["max_output_tokens"], "messages": lambda b: b["max_tokens"]}[api](body)
    assert limit == FC.OUTPUT_TOKENS[feature]
    assert ("modelId" not in body) and (("model" in body) is (api != "converse")) and (body.get("stream") is True) is (stream and api != "converse")
    has_tools = "toolConfig" in body or "tools" in body
    assert has_tools is (feature in ("tool_calling", "tool_argument_streaming"))


def test_the_test_image_is_a_valid_red_png() -> None:
    png = FC.red_png()
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR" and png[-12:-8] == b"\x00\x00\x00\x00" and png[-8:-4] == b"IEND"
    import zlib
    start = png.index(b"IDAT") + 4
    raw = zlib.decompress(png[start:png.index(b"IEND") - 8])
    assert len(raw) == 32 * (1 + 32 * 3) and raw[:4] == b"\x00\xff\x00\x00"


@pytest.mark.parametrize(("api", "feature", "model", "count"), [
    ("chat_completions", "tool_calling", GPT, 1), ("chat_completions", "tool_argument_streaming", GPT, 1), ("chat_completions", "tool_calling", CLAUDE, 0),
    ("messages", "tool_argument_streaming", CLAUDE, 2), ("messages", "tool_calling", CLAUDE, 0), ("messages", "reasoning_text", CLAUDE, 1),
    ("responses", "reasoning_text", GPT, 1), ("converse", "reasoning_text", CLAUDE, 1), ("converse", "reasoning_text", GPT, 1),
    ("converse", "reasoning_text", OTHER, 0), ("converse", "tool_argument_streaming", CLAUDE, 1), ("converse", "tool_argument_streaming", GPT, 0),
    ("converse", "tool_argument_streaming", OTHER, 0), ("responses", "text", GPT, 0)])
def test_settings_are_tried_only_where_one_was_seen_to_matter(api, feature, model, count) -> None:
    tries = FC.variants(api, feature, model)
    assert len(tries) == 1 + count and tries[0][0] is None
    plain = FC.build_request(api, feature, model)[0]
    assert tries[0][1] == plain
    for label, body, _ in tries[1:]:
        assert label and body != plain


def test_the_setting_bodies_carry_the_setting_they_name() -> None:
    assert FC.variants("chat_completions", "tool_calling", GPT)[1][1]["reasoning_effort"] == "none"
    assert FC.variants("messages", "tool_argument_streaming", CLAUDE)[1][1]["tools"][0]["eager_input_streaming"] is True
    assert FC.variants("messages", "tool_argument_streaming", CLAUDE)[2][1]["anthropic_beta"] == ["fine-grained-tool-streaming-2025-05-14"]
    assert "eager_input_streaming" not in FC.variants("messages", "tool_argument_streaming", CLAUDE)[2][1]["tools"][0]
    assert FC.variants("converse", "tool_argument_streaming", CLAUDE)[1][1]["additionalModelRequestFields"] == {
        "anthropic_beta": ["fine-grained-tool-streaming-2025-05-14"]}
    assert FC.variants("messages", "reasoning_text", CLAUDE)[1][1]["thinking"] == {"type": "adaptive", "display": "summarized"}
    assert FC.variants("responses", "reasoning_text", GPT)[1][1]["reasoning"] == {"effort": "low", "summary": "auto"}
    assert FC.variants("converse", "reasoning_text", CLAUDE)[1][1]["additionalModelRequestFields"] == {"thinking": {"type": "adaptive", "display": "summarized"}}
    assert FC.variants("converse", "reasoning_text", GPT)[1][1]["additionalModelRequestFields"] == {"reasoning": {"effort": "low", "summary": "auto"}}
    assert "additionalModelRequestFields" not in FC.variants("converse", "reasoning_text", GPT)[0][1]


# --------------------------------------------------------------------------- judging one answer
@pytest.mark.parametrize("api", FC.APIS)
def test_judging_reads_each_api_shape(api) -> None:
    assert FC.judge(api, "text", _answer(api, "OK"))[0] is True and FC.judge(api, "text", _answer(api, "  "))[0] is False
    assert FC.judge(api, "tool_calling", _answer(api, tool={"text": "hello"}))[0] is True
    assert FC.judge(api, "tool_calling", _answer(api, "I would call it"))[0] is False
    assert FC.judge(api, "tool_calling", _answer(api, tool={"note": "wrong key"})) == (False, "The model called the tool with arguments that do not match its schema.")
    assert FC.judge(api, "tool_calling", _answer(api, tool={"text": "hello", "unexpected": True})) == (
        False, "The model called the tool with arguments that do not match its schema.")  # the schema forbids extra properties
    assert FC.judge(api, "structured_output", _answer(api, '{"city": "Oslo", "country": "Norway"}'))[0] is True
    for bad in ('{"city": "Oslo"}', '{"city": "Oslo", "country": 4}', "Oslo, Norway", '{"city": "a", "country": "b", "extra": "c"}'):
        assert FC.judge(api, "structured_output", _answer(api, bad))[0] is False, bad
    assert FC.judge(api, "image_input", _answer(api, "**Red**"))[0] is True and FC.judge(api, "image_input", _answer(api, "Blue"))[0] is False
    if api != "chat_completions":  # that API returns no reasoning, and the check has no probe for it there
        assert FC.judge(api, "reasoning_text", _answer(api, "42", reasoning="first, then"))[0] is True
        assert FC.judge(api, "reasoning_text", _answer(api, "42", reasoning="")) == (
            False, "A reasoning block came back with no text in it, so the application has nothing to show.")
    assert FC.judge(api, "reasoning_text", _answer(api, "42")) == (False, "No reasoning came back.")
    assert FC.judge(api, "streaming", _events(api, "text", [0.5, 0.9]))[0] is True and FC.judge(api, "streaming", _events(api, "text", [0.5]))[0] is False
    assert FC.judge(api, "streaming", _events(api, "tool", LIVE))[0] is False  # tool pieces are not text pieces


@pytest.mark.parametrize("api", FC.APIS)
@pytest.mark.parametrize(("times", "live"), [(LIVE, True), (BURST, False), ([1.0, 1.25], False), ([1.0, 1.1, 1.24], False), ([1.0, 1.1, 1.25], True), ([], False)],
                         ids=["spread", "burst", "two-pieces", "just-under", "at-threshold", "no-tool-call"])
def test_tool_arguments_are_live_only_when_spread_over_time(api, times, live) -> None:
    ok, detail = FC.judge(api, "tool_argument_streaming", _events(api, "tool", times))
    assert ok is live
    assert ("all at once" in detail) is (bool(times) and not live) and (("did not send a tool call" in detail) is (not times))


@pytest.mark.parametrize("response", [{}, {"json": None}, {"json": []}, {"json": {"output": "x", "choices": 3, "content": {"a": 1}}}, {"events": "x"},
                                      {"events": [None, (1,), ("t", {}), (1.0, "x")]}])
@pytest.mark.parametrize("api", FC.APIS)
def test_a_malformed_answer_is_judged_not_shown_and_never_crashes(api, response) -> None:
    for feature in FC.FEATURES:
        assert FC.judge(api, feature, response)[0] is False


# --------------------------------------------------------------------------- plan
def test_plan_counts_every_request_it_might_send_and_its_highest_cost() -> None:
    planned = FC.plan([_target(CLAUDE, "messages")], ["text", "tool_argument_streaming", "reasoning_text"], excluded={}, pricing=PRICING)
    probes = {p["feature"]: p for p in planned["targets"][0]["probes"]}
    assert (probes["text"]["max_calls"], probes["tool_argument_streaming"]["max_calls"], probes["reasoning_text"]["max_calls"]) == (1, 3 * FC.TIMING_REPEATS, 2)
    # Claude adds a tool-use system prompt to a request with tools, so a tool probe's input bound includes checks-core's allowance for it.
    call = ((FC.INPUT_TOKENS_UPPER + FC.core.TOOL_USE_OVERHEAD_TOKENS) * 1.0 + FC.OUTPUT_TOKENS["tool_argument_streaming"] * 10.0) / 1_000_000
    assert probes["tool_argument_streaming"]["call_upper_cost_usd"] == round(call, 6) and probes["tool_argument_streaming"]["upper_cost_usd"] == round(call * 9, 6)
    plain = (FC.INPUT_TOKENS_UPPER * 1.0 + FC.OUTPUT_TOKENS["text"] * 10.0) / 1_000_000
    assert probes["text"]["call_upper_cost_usd"] == round(plain, 6)  # a probe without tools keeps the plain bound
    tool = _plan("tool_calling", CLAUDE, "messages")["targets"][0]["probes"][0]
    assert tool["call_upper_cost_usd"] == round(((FC.INPUT_TOKENS_UPPER + FC.core.TOOL_USE_OVERHEAD_TOKENS) * 1.0 + FC.OUTPUT_TOKENS["tool_calling"] * 10.0) / 1_000_000, 6)
    assert planned["max_calls"] == 12 and planned["upper_cost_usd"] == round(sum(p["upper_cost_usd"] for p in probes.values()), 4)
    assert planned["within_ceiling"] is True and FC.plan([_target()], ["reasoning_text"], 0.001, {}, PRICING)["within_ceiling"] is False


@pytest.mark.parametrize(("target", "reason"), [
    (_target(GPT, "responses", mantle=True), "does not cover the bedrock-mantle endpoint"),
    (_target("amazon.embed", "invoke"), "no probe for the invoke API"),
    (_target("us.vendor.unknown", "converse"), "spend ceiling cannot be enforced"),
    (_target(CLAUDE, None), "no probe for the None API")], ids=["mantle", "invoke", "unpriced", "no-api"])
def test_a_target_the_check_cannot_probe_is_not_tested_with_the_reason(target, reason) -> None:
    planned = FC.plan([target], ["text", "streaming"], excluded={}, pricing=PRICING)
    entry = planned["targets"][0]
    assert entry["probes"] == [] and [n["feature"] for n in entry["not_tested"]] == ["text", "streaming"] and reason in entry["not_tested"][0]["reason"]
    result = FC.run(planned, _scripted())
    assert result["targets"][0]["status"] == "not_tested" and result["status"] == "not_tested" and len(result["not_run"]) == 2


def test_an_excluded_model_is_not_probed() -> None:
    planned = FC.plan([_target()], ["text"], excluded={"anthropic.model-c": "excluded in ai-model-lifecycle.md"}, pricing=PRICING)
    assert planned["max_calls"] == 0 and "excluded" in planned["targets"][0]["not_tested"][0]["reason"]


def test_plan_refuses_unknown_features_and_bad_ceilings() -> None:
    assert _code(FC.plan, [_target()], ["telepathy"], 5.0, {}, PRICING) == "feature_unknown"
    assert _code(FC.plan, [_target()], [], 5.0, {}, PRICING) == "feature_unknown"
    for bad in (0, -1, "5", True):
        assert _code(FC.plan, [_target()], ["text"], bad, {}, PRICING) == "ceiling_invalid"


# --------------------------------------------------------------------------- run: verdicts
def test_a_feature_the_plain_request_shows_is_verified_and_no_setting_is_tried() -> None:
    transport = _scripted(_answer("messages", "42", reasoning="because"))
    result = FC.run(_plan("reasoning_text", CLAUDE, "messages"), transport)
    assert _feature(result) == {"feature": "reasoning_text", "status": "verified", "detail": "The answer came with reasoning text."}
    assert len(transport.bodies) == 1 and result["status"] == "all_verified" and result["inputs"]["calls_made"] == 1


def test_a_rejected_plain_request_that_a_setting_fixes_is_needs_setting_with_bedrocks_message() -> None:
    rejected = FC.TransportError(400, "Function tools with reasoning_effort are not supported", "request")
    transport = _scripted(rejected, _answer("chat_completions", tool={"text": "hello"}))
    result = FC.run(_plan("tool_calling", GPT, "chat_completions"), transport)
    feature = _feature(result)
    assert feature["status"] == "needs_setting" and feature["setting"] == "`reasoning_effort` set to `none`"
    assert feature["detail"] == "Works only with `reasoning_effort` set to `none`. Without it: Bedrock rejected the request."
    assert feature["error"] == "Function tools with reasoning_effort are not supported"
    assert "reasoning_effort" not in transport.bodies[0] and transport.bodies[1]["reasoning_effort"] == "none"
    assert result["targets"][0]["status"] == "action_needed" and result["status"] == "action_needed"


def test_tool_argument_streaming_is_judged_on_most_of_three_calls_then_on_the_setting() -> None:
    burst, live = _events("messages", "tool", BURST), _events("messages", "tool", LIVE)
    transport = _scripted(burst, live, burst, live, burst, live)  # plain: 1 of 3 live; with the setting: 2 of 3 live
    feature = _feature(FC.run(_plan("tool_argument_streaming", CLAUDE, "messages"), transport))
    assert feature["status"] == "needs_setting" and feature["setting"] == "`eager_input_streaming: true` on the tool definition"
    assert "Without it: 1 of 3 calls streamed the arguments live." in feature["detail"] and len(transport.bodies) == 6
    assert ["eager_input_streaming" in b["tools"][0] for b in transport.bodies] == [False] * 3 + [True] * 3
    majority = _feature(FC.run(_plan("tool_argument_streaming", CLAUDE, "messages"), _scripted(live, burst, live)))
    assert majority["status"] == "verified" and majority["detail"].startswith("2 of 3 calls streamed the arguments live.")


def test_a_feature_no_request_shows_is_failed_and_names_the_settings_tried() -> None:
    burst = _events("messages", "tool", BURST)
    feature = _feature(FC.run(_plan("tool_argument_streaming", CLAUDE, "messages"), _scripted(*[burst] * 9)))
    assert feature["status"] == "failed" and "all at once" in feature["detail"] and 'With `anthropic_beta` set to' in feature["detail"]
    field_rejected = FC.TransportError(400, "tools.0.custom.eager_input_streaming: Extra inputs are not permitted")
    older = _feature(FC.run(_plan("tool_argument_streaming", CLAUDE, "messages"), _scripted(burst, burst, burst, field_rejected, live := _events("messages", "tool", LIVE), live, live)))
    assert older["status"] == "needs_setting" and older["setting"] == '`anthropic_beta` set to `["fine-grained-tool-streaming-2025-05-14"]`'
    on_converse = _feature(FC.run(_plan("tool_argument_streaming", CLAUDE, "converse"), _scripted(*[_events("converse", "tool", BURST)] * 3, *[_events("converse", "tool", LIVE)] * 3)))
    assert on_converse["status"] == "needs_setting" and on_converse["setting"].startswith("`additionalModelRequestFields` set to `{\"anthropic_beta\"")
    assert "With `eager_input_streaming: true` on the tool definition: 0 of 3 calls streamed the arguments live." in feature["detail"]
    plain_only = _feature(FC.run(_plan("tool_argument_streaming", OTHER, "converse"), _scripted(*[_events("converse", "tool", [1.0])] * 3)))
    assert plain_only["status"] == "failed" and "With `" not in plain_only["detail"]
    rejected_then_burst = _feature(FC.run(_plan("tool_argument_streaming", GPT, "chat_completions"), _scripted(
        FC.TransportError(400, "Function tools with reasoning_effort are not supported"), *[_events("chat_completions", "tool", BURST)] * 3)))
    assert rejected_then_burst["status"] == "failed" and rejected_then_burst["error"] == "Function tools with reasoning_effort are not supported"
    assert rejected_then_burst["detail"].startswith("Bedrock rejected the request. With `reasoning_effort` set to `none`: 0 of 3 calls streamed the arguments live.")
    rejected = _feature(FC.run(_plan("structured_output", OTHER, "converse"), _scripted(FC.TransportError(400, "This model doesn't support the outputConfig field."))))
    assert rejected == {"feature": "structured_output", "status": "failed", "detail": "Bedrock rejected the request.",
                        "error": "This model doesn't support the outputConfig field."}


def test_gpt_json_schema_output_on_converse_is_needs_setting_when_only_the_strict_field_makes_it_work() -> None:
    answer = _answer("converse", '{"city": "Oslo", "country": "Norway"}')
    rejected = FC.TransportError(400, "JSON Schema output requires text.format.strict to be true", "request")
    transport = _scripted(rejected, answer)
    feature = _feature(FC.run(_plan("structured_output", GPT, "converse"), transport))
    assert feature["status"] == "needs_setting" and feature["setting"] == '`additionalModelRequestFields` set to `{"text": {"format": {"strict": true}}}`'
    assert "additionalModelRequestFields" not in transport.bodies[0]
    assert transport.bodies[1]["additionalModelRequestFields"] == {"text": {"format": {"strict": True}}}
    works = _scripted(answer)  # a GPT target that works without it is never reported as needing it
    assert _feature(FC.run(_plan("structured_output", GPT, "converse"), works))["status"] == "verified" and len(works.bodies) == 1
    assert FC.settings_for("converse", "structured_output", CLAUDE) == []  # only the GPT card names this field


def test_reasoning_is_not_offered_only_when_none_comes_back_and_no_setting_asks_for_it() -> None:
    none = _feature(FC.run(_plan("reasoning_text", OTHER, "converse"), _scripted(_answer("converse", "42"))))
    assert none["status"] == "not_offered" and "knows no request setting" in none["detail"]
    empty_block = _feature(FC.run(_plan("reasoning_text", OTHER, "converse"), _scripted(_answer("converse", "42", reasoning=""))))
    assert empty_block["status"] == "failed"
    asked = _feature(FC.run(_plan("reasoning_text", GPT, "converse"), _scripted(_answer("converse", "42"), _answer("converse", "42"))))
    assert asked["status"] == "failed" and asked["detail"].startswith("No reasoning came back. With `additionalModelRequestFields`")
    with_setting = _feature(FC.run(_plan("reasoning_text", GPT, "converse"), _scripted(_answer("converse", "42", reasoning=""), _answer("converse", "42", reasoning="so"))))
    assert with_setting["status"] == "needs_setting" and "Without it: A reasoning block came back with no text in it" in with_setting["detail"]


# --------------------------------------------------------------------------- run: calls that could not be judged
def test_no_access_stops_the_target_and_is_never_a_feature_result() -> None:
    planned = FC.plan([_target(), _target(GPT, "responses")], ["text", "streaming", "image_input"], excluded={}, pricing=PRICING)
    transport = _scripted(FC.TransportError(403, "AccessDeniedException: not authorized", "access"),
                          _answer("responses", "OK"), _events("responses", "text", [0.1, 0.4]), _answer("responses", "red"))
    result = FC.run(planned, transport)
    first, second = result["targets"]
    assert first["status"] == "no_access" and {f["status"] for f in first["features"]} == {"not_tested"} and first["features"][0]["error"]
    assert all("cannot call this model" in f["detail"] for f in first["features"]) and len(transport.bodies) == 4
    assert second["status"] == "all_verified" and result["status"] == "no_access"


@pytest.mark.parametrize(("raised", "detail"), [(FC.TransportError(429, "ThrottlingException", "throttled"), "the call was throttled; run the check again"),
                                                (FC.TransportError(None, "ReadTimeoutError: timed out", "unavailable"),
                                                 "the call did not reach a Bedrock verdict (a network, credentials or service error); run the check again"),
                                                (RuntimeError("socket closed"), "the call could not be made")])
def test_a_throttled_or_broken_call_is_not_tested_and_the_run_goes_on(raised, detail) -> None:
    planned = FC.plan([_target()], ["text", "image_input"], excluded={}, pricing=PRICING)
    result = FC.run(planned, _scripted(raised, _answer("converse", "red")))
    text, image = result["targets"][0]["features"]
    assert (text["status"], text["detail"]) == ("not_tested", detail) and text["error"] and image["status"] == "verified"
    assert result["targets"][0]["status"] == "partly_tested"


def test_the_run_stops_before_the_call_that_could_pass_the_ceiling() -> None:
    planned = FC.plan([_target()], ["text", "reasoning_text"], 5.0, {}, PRICING)
    planned["ceiling_usd"] = planned["targets"][0]["probes"][0]["call_upper_cost_usd"]  # room for the first call only
    transport = _scripted(_answer("converse", "OK"))
    result = FC.run(planned, transport)
    text, reasoning = result["targets"][0]["features"]
    assert text["status"] == "verified" and (reasoning["status"], reasoning["detail"]) == ("not_tested", "spend ceiling reached") and len(transport.bodies) == 1
    assert result["inputs"]["counted_toward_ceiling_usd"] <= planned["ceiling_usd"] + 1e-9


def test_a_failed_call_still_counts_toward_the_ceiling() -> None:
    planned = _plan("structured_output", OTHER, "converse")
    result = FC.run(planned, _scripted(FC.TransportError(400, "no")))
    assert result["inputs"]["counted_toward_ceiling_usd"] == round(planned["targets"][0]["probes"][0]["call_upper_cost_usd"], 4)


def test_the_result_is_in_the_shared_format() -> None:
    result = FC.run(_plan("text"), _scripted(_answer("converse", "OK")))
    assert FC.core.check_result(result) == {"ok": True, "check": "features", "status": "all_verified", "targets": 1}
    assert {f["status"] for t in result["targets"] for f in t["features"]} <= set(FC.STATUSES)


# --------------------------------------------------------------------------- targets and features
def test_targets_come_from_the_design_one_per_model_and_api() -> None:
    row = {"aws_model_id": GPT, "required_client_api": "responses", "migration_path": "runtime_openai_cris", "source_model_id": "gpt-4o"}
    design = {"ai_architecture": {"bedrock_models": [row, dict(row, source_model_id="gpt-4.1"), dict(row, required_client_api="chat_completions"),
                                                     dict(row, aws_model_id="openai.model-g", migration_path="mantle_openai_responses")]}}
    targets = FC.targets_from_design(design)
    assert [(t["model_id"], t["api"], t["mantle"]) for t in targets] == [(GPT, "responses", False), (GPT, "chat_completions", False),
                                                                        ("openai.model-g", "responses", True)]
    assert targets[0]["source_models"] == ["gpt-4o", "gpt-4.1"]
    for bad in ([], {}, {"ai_architecture": {"bedrock_models": [{"aws_model_id": 5}]}}):
        assert _code(FC.targets_from_design, bad) == "design_unreadable"
    assert FC.targets_from_map([f"{CLAUDE}=messages"]) == [{"model_id": CLAUDE, "api": "messages", "mantle": False, "source_models": []}]
    for bad in (CLAUDE, f"{CLAUDE}=invoke", "=converse"):
        assert _code(FC.targets_from_map, [bad]) == "target_invalid"


def test_features_come_from_what_the_scan_found() -> None:
    def profile(structured: bool = False, **flags) -> dict:
        return {"integration": {"capabilities_summary": flags}, "workloads": [{"structured_output": structured}]}
    assert FC.features_from_profile(profile(text_generation=True, embeddings=True)) == ["text"]
    assert FC.features_from_profile(profile(text_generation=True, streaming=True, function_calling=True, vision=True, structured=True)) == [
        "text", "streaming", "tool_calling", "tool_argument_streaming", "structured_output", "image_input"]
    assert FC.features_from_profile(profile(function_calling=True)) == ["tool_calling"]  # no streaming, so no tool-argument streaming
    for empty in ({}, None, {"integration": None}, {"schema_version": "1.0"}):
        assert FC.features_from_profile(empty) == []


# --------------------------------------------------------------------------- the live transport, offline parts
def test_server_sent_events_are_timed_and_noise_is_skipped() -> None:
    ticks = iter([10.5, 11.25])
    lines = [b": keep-alive\n", b"event: x\n", b'data: {"a": 1}\n', b"\n", b"data: not json\n", 'data: {"b": 2}\n', b"data: [DONE]\n"]
    assert TRANSPORT.read_sse(lines, 10.0, clock=lambda: next(ticks)) == [(0.5, {"a": 1}), (1.25, {"b": 2})]


@pytest.mark.parametrize(("status", "code", "kind"), [(403, "", "access"), (401, "", "access"), (400, "AccessDeniedException", "access"),
                                                      (429, "", "throttled"), (400, "ThrottlingException", "throttled"), (400, "ValidationException", "request"),
                                                      (422, "", "request"), (None, "", "unavailable"), (500, "", "unavailable"), (503, "ServiceUnavailableException", "unavailable"),
                                                      (408, "ModelTimeoutException", "unavailable"), (400, "InternalServerException", "unavailable")])
def test_transport_errors_are_sorted_into_access_throttled_unavailable_and_request(status, code, kind) -> None:
    assert TRANSPORT.kind_of(status, code) == kind


class _ClientError(Exception):
    def __init__(self, status: int | None, code: str, message: str = "") -> None:
        super().__init__(message)
        self.response = {"ResponseMetadata": {"HTTPStatusCode": status}, "Error": {"Code": code, "Message": message}}


class _BotoCoreError(Exception):
    pass


def _live_transport(monkeypatch, client=None, urlopen=None, single_attempt: bool = False, on_token=None):
    """This module's real error mapping, with boto3, the token generator and urlopen stubbed. Returns (transport, tokens minted).

    The keyword arguments boto3.client was given are left in `_live_transport.boto_kwargs`; `on_token` runs whenever a token is minted.
    """
    minted: list[str] = []
    _live_transport.boto_kwargs = []

    def provide_token(region: str) -> str:
        minted.append(f"token-{len(minted) + 1}")
        if on_token:
            on_token()
        return minted[-1]

    def boto_client(service, region_name, **kwargs):
        _live_transport.boto_kwargs.append(kwargs)
        return client
    stubs = {"boto3": types.SimpleNamespace(client=boto_client),
             "aws_bedrock_token_generator": types.SimpleNamespace(provide_token=provide_token),
             "botocore": types.SimpleNamespace(), "botocore.exceptions": types.SimpleNamespace(ClientError=_ClientError, BotoCoreError=_BotoCoreError),
             "botocore.config": types.SimpleNamespace(Config=lambda **kwargs: types.SimpleNamespace(**kwargs))}
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)
    if urlopen is not None:
        monkeypatch.setattr(TRANSPORT.urllib.request, "urlopen", urlopen)
    return TRANSPORT.make_transport("us-east-1", FC.TransportError, single_attempt=single_attempt), minted


def _http_error(status: int, body: str) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://bedrock-runtime.us-east-1.amazonaws.com/x", status, "err", {}, io.BytesIO(body.encode()))


@pytest.mark.parametrize(("raised", "status", "kind"), [
    (_ClientError(503, "ServiceUnavailableException", "try later"), 503, "unavailable"),
    (_ClientError(None, "", "no status"), None, "unavailable"),
    (_ClientError(400, "ValidationException", "bad field"), 400, "request"),
    (_ClientError(400, "ThrottlingException", "slow down"), 400, "throttled"),
    (_ClientError(403, "AccessDeniedException", "no"), 403, "access"),
    (_BotoCoreError("Unable to locate credentials"), None, "unavailable")],
    ids=["converse-503", "converse-no-status", "converse-400", "converse-throttled", "converse-403", "credentials"])
def test_the_live_converse_calls_map_their_errors_to_a_kind(monkeypatch, raised, status, kind) -> None:
    def converse(**_):
        raise raised
    transport, _ = _live_transport(monkeypatch, client=types.SimpleNamespace(converse=converse))
    with pytest.raises(FC.TransportError) as err:
        transport("converse", "us.anthropic.model-c", {}, False)
    assert (err.value.status, err.value.kind) == (status, kind) and err.value.message


@pytest.mark.parametrize(("api", "raised", "status", "kind"), [
    ("messages", TimeoutError("timed out"), None, "unavailable"),
    ("responses", urllib.error.URLError("Name or service not known"), None, "unavailable"),
    ("chat_completions", _http_error(503, '{"message": "ServiceUnavailableException"}'), 503, "unavailable"),
    ("messages", _http_error(400, '{"error": {"message": "max_tokens: too large"}}'), 400, "request"),
    ("messages", _http_error(401, '{"message": "expired"}'), 401, "access")],
    ids=["read-timeout", "dns", "http-503", "http-400", "http-401"])
def test_the_live_http_calls_map_their_errors_to_a_kind(monkeypatch, api, raised, status, kind) -> None:
    def urlopen(request, timeout):
        raise raised
    transport, _ = _live_transport(monkeypatch, urlopen=urlopen)
    with pytest.raises(FC.TransportError) as err:
        transport(api, "us.anthropic.model-c", {}, False)
    assert (err.value.status, err.value.kind) == (status, kind)


def test_a_call_that_never_reached_a_verdict_is_not_tested_never_failed(monkeypatch) -> None:
    def urlopen(request, timeout):
        raise TimeoutError("read timed out")
    transport, _ = _live_transport(monkeypatch, urlopen=urlopen)
    planned = FC.plan([_target(CLAUDE, "messages")], ["text", "image_input"], excluded={}, pricing=PRICING)
    result = FC.run(planned, transport)
    features = result["targets"][0]["features"]
    assert {f["status"] for f in features} == {"not_tested"} and all("TimeoutError" in f["error"] for f in features)
    assert result["targets"][0]["status"] == "not_tested" and result["status"] == "not_tested"


def test_the_live_transport_mints_a_new_token_for_every_request_and_keeps_it_out_of_errors(monkeypatch) -> None:
    sent: list[str] = []

    class _Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def urlopen(request, timeout):
        sent.append(request.get_header("Authorization"))
        if len(sent) == 3:
            raise _http_error(400, '{"message": "bad bearer token-3"}')
        return _Reply(b'{"ok": true}')
    transport, minted = _live_transport(monkeypatch, urlopen=urlopen)
    transport("chat_completions", "us.openai.model-g", {}, False)
    transport("chat_completions", "us.openai.model-g", {}, False)
    assert sent == ["Bearer token-1", "Bearer token-2"] and minted == ["token-1", "token-2"]
    with pytest.raises(FC.TransportError) as err:
        transport("chat_completions", "us.openai.model-g", {}, False)
    assert "token-3" not in err.value.message and "[token]" in err.value.message


def test_a_single_attempt_converse_client_makes_one_attempt_and_the_same_read_timeout_as_the_other_apis(monkeypatch) -> None:
    _live_transport(monkeypatch, client=object(), single_attempt=True)
    config = _live_transport.boto_kwargs[0]["config"]
    assert config.retries == {"total_max_attempts": 1} and config.read_timeout == TRANSPORT.TIMEOUT_S
    _live_transport(monkeypatch, client=object())
    assert _live_transport.boto_kwargs == [{}]  # the features check keeps boto3's default retries


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def perf_counter(self) -> float:
        return self.now


def test_the_reported_elapsed_time_leaves_out_minting_the_token_and_the_converse_retries_budget(monkeypatch) -> None:
    clock = _Clock()
    monkeypatch.setattr(TRANSPORT, "time", types.SimpleNamespace(time=lambda: 0.0, perf_counter=clock.perf_counter))

    class _Reply(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

    def urlopen(request, timeout):
        clock.now += 0.05  # the model's answer
        return _Reply(b'{"ok": true}')

    def converse(**_):
        clock.now += 0.07
        return {"ok": True}
    transport, _ = _live_transport(monkeypatch, client=types.SimpleNamespace(converse=converse), urlopen=urlopen,
                                   on_token=lambda: setattr(clock, "now", clock.now + 0.4))  # a slow credential process
    assert transport("messages", "us.anthropic.model-c", {}, False) == {"json": {"ok": True}, "elapsed_s": pytest.approx(0.05)}
    assert transport("converse", "us.anthropic.model-c", {}, False) == {"json": {"ok": True}, "elapsed_s": pytest.approx(0.07)}
    assert clock.now == pytest.approx(0.4 + 0.05 + 0.07)  # the sign-in still happened; it is only not timed


@pytest.mark.parametrize("region", ["us-east-1.evil.example/x#", "evil.example", "", "us east 1", None, "us-east-1\n"])
def test_the_transport_refuses_a_region_that_is_not_a_region_name_before_any_credential_is_used(region) -> None:
    with pytest.raises(ValueError, match="not an AWS Region name"):
        TRANSPORT.make_transport(region, FC.TransportError)
    for good in ("us-east-1", "eu-central-2", "us-gov-west-1", "ap-southeast-4"):
        assert TRANSPORT.REGION.fullmatch(good) and FC.REGION.fullmatch(good)
    assert TRANSPORT.REGION.pattern == FC.REGION.pattern


# --------------------------------------------------------------------------- command line
def _cli(*args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True)
    assert "Traceback" not in proc.stderr, proc.stderr
    return proc.returncode, json.loads(proc.stdout)


def test_cli_plan_from_a_design_and_profile_makes_no_call(tmp_path: Path) -> None:
    (tmp_path / "aws-design-ai.json").write_text(json.dumps({"ai_architecture": {"bedrock_models": [
        {"aws_model_id": "us.anthropic.claude-sonnet-5", "required_client_api": "messages", "migration_path": "runtime_messages", "source_model_id": "claude-x"}]}}))
    (tmp_path / "ai-workload-profile.json").write_text(json.dumps({"integration": {"capabilities_summary": {"text_generation": True, "streaming": True}}}))
    code, out = _cli("plan", str(tmp_path), "--feature", "reasoning_text")
    assert code == 0 and out["features"] == ["text", "streaming", "reasoning_text"] and out["max_calls"] == 4 and out["within_ceiling"] is True
    code, out = _cli("plan", str(tmp_path), "--feature", "text", "--only-named-features")
    assert code == 0 and out["features"] == ["text"]


@pytest.mark.parametrize(("args", "error"), [
    (["plan", "DIR"], "design_not_found"), (["plan", "DIR", "--target", "x=converse"], "no_feature"),
    (["plan", "DIR", "--target", "x=soap", "--feature", "text"], "target_invalid"),
    (["run", "DIR", "--target", "us.anthropic.claude-sonnet-5=converse", "--feature", "text"], "region_missing"),
    (["run", "DIR", "--target", "us.anthropic.claude-sonnet-5=converse", "--feature", "text", "--region", "us-east-1.evil.example/x#"], "region_invalid"),
    (["run", "DIR", "--target", "us.anthropic.claude-sonnet-5=converse", "--feature", "text", "--region", "US-EAST-1"], "region_invalid"),
    (["run", "DIR", "--target", "us.anthropic.claude-sonnet-5=converse", "--feature", "reasoning_text", "--region", "us-east-1", "--ceiling-usd", "0.0001"], "over_ceiling"),
], ids=["no-design", "no-feature", "bad-target", "no-region", "region-with-a-host", "region-case", "over-ceiling"])
def test_cli_names_a_bad_input_before_any_call(tmp_path: Path, args, error) -> None:
    code, out = _cli(*[str(tmp_path) if a == "DIR" else a for a in args])
    assert code == 1 and out["ok"] is False and out["error"] == error and out["detail"]


def test_cli_run_without_its_dependencies_says_how_to_get_them(tmp_path: Path, monkeypatch, capsys) -> None:
    real = FC._load

    def load(name: str, file: str):
        if file == "bedrock_transport.py":
            raise ImportError("No module named 'boto3'")
        return real(name, file)
    monkeypatch.setattr(FC, "_load", load)
    code = FC.main(["run", str(tmp_path), "--target", "us.anthropic.claude-sonnet-5=converse", "--feature", "text", "--region", "us-east-1"])
    out = json.loads(capsys.readouterr().out)
    assert code == 1 and out["error"] == "dependencies_missing" and "boto3" in out["detail"] and "aws-bedrock-token-generator" in out["detail"]


def _run_main(monkeypatch, tmp_path: Path, *extra: str, transport=None) -> int:
    real = FC._load

    def load(name: str, file: str):
        if file == "bedrock_transport.py":
            return types.SimpleNamespace(make_transport=lambda region, error_class: transport)
        return real(name, file)
    monkeypatch.setattr(FC, "_load", load)
    return FC.main(["run", str(tmp_path), "--target", "us.anthropic.claude-sonnet-5=converse", "--feature", "text", "--region", "us-east-1", *extra])


def test_cli_run_creates_the_folder_for_out_and_writes_the_result(tmp_path: Path, monkeypatch, capsys) -> None:
    out = tmp_path / "checks" / "features-result.json"
    transport = _scripted(_answer("converse", "OK"))
    assert _run_main(monkeypatch, tmp_path, "--out", str(out), transport=transport) == 0
    printed = json.loads(capsys.readouterr().out)
    assert len(transport.bodies) == 1 and json.loads(out.read_text(encoding="utf-8")) == printed


def test_cli_run_refuses_an_unusable_out_before_any_paid_call(tmp_path: Path, monkeypatch, capsys) -> None:
    (tmp_path / "afile").write_text("x")
    transport = _scripted(_answer("converse", "OK"))
    assert _run_main(monkeypatch, tmp_path, "--out", str(tmp_path / "afile" / "result.json"), transport=transport) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and out["error"] == "out_unusable" and transport.bodies == []


def test_cli_run_still_prints_the_result_when_the_file_cannot_be_written(tmp_path: Path, monkeypatch, capsys) -> None:
    def refuse(self, *args, **kwargs):
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(Path, "write_text", refuse)
    transport = _scripted(_answer("converse", "OK"))
    assert _run_main(monkeypatch, tmp_path, "--out", str(tmp_path / "result.json"), transport=transport) == 1
    captured = capsys.readouterr()
    assert json.loads(captured.out)["status"] == "all_verified" and "could not write the result" in captured.err and len(transport.bodies) == 1


# --------------------------------------------------------------------------- the guide and the skill
def test_the_guide_names_every_status_and_the_consent_step() -> None:
    import re
    assert set(re.findall(r"^\| `([a-z_]+)` \|", GUIDE, flags=re.M)) == set(FC.STATUSES) | {"all_verified", "action_needed", "partly_tested", "no_access"} | set(FC.FEATURES)
    for rule in ("Tell the user both numbers and wait for a yes", "on the API the application will call", "never on a substitute",
                 "`bedrock-model-access-for-startups`", "It never changes the application's code", f"{FC.core.DEFAULT_CEILING_USD:g} US dollars",
                 "'boto3>=1.35,<2'", "'aws-bedrock-token-generator>=1,<2'", "Quote the provider's message word for word"):
        assert rule in GUIDE, rule


def test_the_skill_routes_to_the_features_check() -> None:
    skill = (BMA / "SKILL.md").read_text(encoding="utf-8")
    checks = skill[skill.index("## Checks"):]
    assert "`references/checks/features-check.md`" in checks and "The latency and quality checks" in checks
    manifest = json.loads((BMA / "references/phase-load-manifest.json").read_text(encoding="utf-8"))
    assert manifest["routes"]["check: features"] == {"orchestrator": "SKILL.md", "files": ["references/checks/features-check.md"]}
