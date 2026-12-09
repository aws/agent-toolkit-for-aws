"""bedrock-migration-assessment live client: build a request per API, read the answer back, time the call, offline."""
from __future__ import annotations

import importlib.util
import json
import sys
import types
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


CL = _module("bma_bedrock_client", "bedrock_client.py")
GPT, CLAUDE = "us.openai.model-g", "us.anthropic.model-c"


def _request(system: str | None = None, tools: list | None = None, response_format: dict | None = None) -> dict:
    request = {"messages": [{"role": "user", "content": "hi"}], "max_output_tokens": 128}
    if system:
        request["system"] = system
    if tools is not None:
        request["tools"] = tools
    if response_format is not None:
        request["response_format"] = response_format
    return request


def _code(fn, *args, **kwargs) -> str:
    with pytest.raises(CL.CheckInputError) as err:
        fn(*args, **kwargs)
    assert err.value.detail
    return err.value.code


# --------------------------------------------------------------------------- building the request
@pytest.mark.parametrize("api", CL.APIS)
def test_the_body_carries_the_output_limit_and_the_messages_on_each_api(api) -> None:
    body = CL.build_body(api, GPT, _request())
    limit = {"converse": lambda b: b["inferenceConfig"]["maxTokens"], "chat_completions": lambda b: b["max_completion_tokens"],
             "responses": lambda b: b["max_output_tokens"], "messages": lambda b: b["max_tokens"]}[api](body)
    assert limit == 128
    assert ("model" in body) is (api != "converse")
    assert "stream" not in body


def test_the_body_places_the_system_prompt_where_each_api_reads_it() -> None:
    assert CL.build_body("converse", GPT, _request(system="S"))["system"] == [{"text": "S"}]
    assert CL.build_body("chat_completions", GPT, _request(system="S"))["messages"][0] == {"role": "system", "content": "S"}
    assert CL.build_body("responses", GPT, _request(system="S"))["input"][0] == {"role": "system", "content": "S"}
    assert CL.build_body("messages", GPT, _request(system="S"))["system"] == "S"
    assert "system" not in CL.build_body("messages", GPT, _request())


SCHEMA = {"type": "object", "properties": {"city": {"type": "string"}}, "required": ["city"]}
# The same tool and the same format as an application writes them for each API.
TOOL_SHAPES = {"converse": {"toolSpec": {"name": "save", "description": "Save", "inputSchema": {"json": SCHEMA}}},
               "chat_completions": {"type": "function", "function": {"name": "save", "description": "Save", "parameters": SCHEMA}},
               "responses": {"type": "function", "name": "save", "description": "Save", "parameters": SCHEMA},
               "messages": {"name": "save", "description": "Save", "input_schema": SCHEMA}}
FORMAT_SHAPES = {"converse": {"type": "json_schema", "structure": {"jsonSchema": {"schema": json.dumps(SCHEMA), "name": "place"}}},
                 "chat_completions": {"type": "json_schema", "json_schema": {"name": "place", "strict": True, "schema": SCHEMA}},
                 "responses": {"type": "json_schema", "name": "place", "strict": True, "schema": SCHEMA},
                 "messages": {"type": "json_schema", "schema": SCHEMA}}


def _tools_field(api: str, body: dict) -> list:
    return body["toolConfig"]["tools"] if api == "converse" else body["tools"]


def _format_field(api: str, body: dict) -> dict:
    return {"converse": lambda b: b["outputConfig"]["textFormat"], "chat_completions": lambda b: b["response_format"],
            "responses": lambda b: b["text"]["format"], "messages": lambda b: b["output_config"]["format"]}[api](body)


@pytest.mark.parametrize("target", CL.APIS)
@pytest.mark.parametrize("written_for", CL.APIS)
def test_a_tool_and_a_response_format_written_for_any_api_are_rebuilt_in_the_target_apis_own_shape(written_for, target) -> None:
    body = CL.build_body(target, CLAUDE, _request(tools=[TOOL_SHAPES[written_for]], response_format=FORMAT_SHAPES[written_for]))
    assert _tools_field(target, body) == [TOOL_SHAPES[target]]
    name = "response" if written_for == "messages" else "place"  # Anthropic's format has no name: a neutral one is supplied
    strict = {"strict": True} if written_for in ("chat_completions", "responses") else {}  # only the OpenAI shapes carry the flag
    expected = {"converse": {"type": "json_schema", "structure": {"jsonSchema": {"schema": json.dumps(SCHEMA), "name": name}}},
                "chat_completions": {"type": "json_schema", "json_schema": {"name": name, **strict, "schema": SCHEMA}},
                "responses": {"type": "json_schema", "name": name, **strict, "schema": SCHEMA},
                "messages": {"type": "json_schema", "schema": SCHEMA}}[target]
    assert _format_field(target, body) == expected


def test_the_converse_body_for_a_tool_is_one_botocore_accepts() -> None:
    body = CL.build_body("converse", CLAUDE, _request(tools=[TOOL_SHAPES["chat_completions"]]))
    assert list(body["toolConfig"]["tools"][0]) == ["toolSpec"] and body["toolConfig"]["tools"][0]["toolSpec"]["inputSchema"] == {"json": SCHEMA}


def test_a_gpt_target_on_converse_gets_the_strict_flag_beside_its_json_schema_and_a_claude_target_does_not() -> None:
    gpt = CL.build_body("converse", GPT, _request(response_format=FORMAT_SHAPES["responses"]))
    assert gpt["additionalModelRequestFields"] == {"text": {"format": {"strict": True}}}
    assert "additionalModelRequestFields" not in CL.build_body("converse", CLAUDE, _request(response_format=FORMAT_SHAPES["responses"]))
    assert "additionalModelRequestFields" not in CL.build_body("converse", GPT, _request())


def test_json_object_mode_is_sent_where_it_exists_and_refused_where_it_does_not() -> None:
    mode = {"type": "json_object"}
    assert CL.build_body("chat_completions", GPT, _request(response_format=mode))["response_format"] == mode
    assert CL.build_body("responses", GPT, _request(response_format=mode))["text"] == {"format": mode}
    for api in ("converse", "messages"):
        assert _code(CL.build_body, api, GPT, _request(response_format=mode)) == "request_shape_unsupported"


def test_a_tool_or_format_in_no_known_shape_is_refused_not_sent_as_it_is() -> None:
    assert _code(CL.build_body, "converse", GPT, _request(tools=[{"name": "t"}])) == "request_shape_unsupported"
    assert _code(CL.build_body, "messages", GPT, _request(tools=[{"type": "web_search"}])) == "request_shape_unsupported"
    assert _code(CL.build_body, "converse", GPT, _request(response_format={"type": "xml"})) == "request_shape_unsupported"


def test_check_requests_names_each_case_and_model_that_has_no_valid_request_before_any_call() -> None:
    def case(cid: str, **request) -> dict:
        return {"id": cid, "workload_id": "w", "origin": "generated", "grader": {"type": "none"},
                "request": {"messages": [{"role": "user", "content": "hi"}], **request}}
    good = case("good", tools=[TOOL_SHAPES["chat_completions"]])
    CL.check_requests({"cases": [good]}, {GPT: "converse", CLAUDE: "messages"})
    with pytest.raises(CL.CheckInputError) as err:
        CL.check_requests({"cases": [good, case("bad", tools=[{"name": "t"}]), case("json", response_format={"type": "json_object"})]},
                          {GPT: "converse", CLAUDE: "chat_completions"})
    assert err.value.code == "request_shape_unsupported"
    assert "case bad on us.openai.model-g (converse)" in err.value.detail and "case json on us.openai.model-g (converse)" in err.value.detail
    assert "case json on us.anthropic.model-c" not in err.value.detail


def test_a_request_without_tools_or_a_format_sends_neither() -> None:
    body = CL.build_body("chat_completions", GPT, _request())
    assert "tools" not in body and "response_format" not in body


def test_an_unknown_api_is_refused() -> None:
    assert _code(CL.build_body, "embeddings", GPT, _request()) == "api_unknown"


# --------------------------------------------------------------------------- reading the answer
def _answer(api: str, text: str = "", tool: dict | None = None, tokens: tuple[int, int] = (5, 7)) -> dict:
    """A plain answer in the API's own shape, as the transport returns it under "json"."""
    import json
    if api == "converse":
        content = ([{"text": text}] if text else []) + ([{"toolUse": {"name": "save", "input": tool}}] if tool is not None else [])
        return {"output": {"message": {"content": content}}, "usage": {"inputTokens": tokens[0], "outputTokens": tokens[1]}}
    if api == "chat_completions":
        calls = [{"function": {"name": "save", "arguments": json.dumps(tool)}}] if tool is not None else None
        return {"choices": [{"message": {"content": text, "tool_calls": calls}}], "usage": {"prompt_tokens": tokens[0], "completion_tokens": tokens[1]}}
    if api == "responses":
        output = [{"type": "message", "content": [{"type": "output_text", "text": text}]}]
        output += [{"type": "function_call", "name": "save", "arguments": json.dumps(tool)}] if tool is not None else []
        return {"output": output, "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}}
    content = [{"type": "text", "text": text}] + ([{"type": "tool_use", "name": "save", "input": tool}] if tool is not None else [])
    return {"content": content, "usage": {"input_tokens": tokens[0], "output_tokens": tokens[1]}}


@pytest.mark.parametrize("api", CL.APIS)
def test_the_answer_reads_the_text_and_token_counts_on_each_api(api) -> None:
    answer = CL.read_answer(api, _answer(api, text="OK", tokens=(11, 13)))
    assert answer["text"] == "OK" and answer["input_tokens"] == 11 and answer["output_tokens"] == 13 and answer["tool_calls"] == []


@pytest.mark.parametrize("api", CL.APIS)
def test_a_tool_call_reads_as_a_name_and_an_arguments_object_checks_core_can_grade(api) -> None:
    answer = CL.read_answer(api, _answer(api, tool={"text": "note"}))
    assert answer["tool_calls"] == [{"name": "save", "arguments": {"text": "note"}}]


def test_a_junk_payload_reads_as_an_empty_answer_rather_than_crashing() -> None:
    answer = CL.read_answer("converse", None)
    assert answer == {"text": "", "tool_calls": [], "input_tokens": None, "output_tokens": None}


# --------------------------------------------------------------------------- the design reader
def _design(*rows: dict) -> dict:
    return {"ai_architecture": {"bedrock_models": list(rows)}}


def test_the_design_reader_maps_each_model_to_its_api_and_skips_mantle_rows() -> None:
    design = _design({"aws_model_id": GPT, "required_client_api": "responses", "migration_path": "runtime_openai_cris"},
                     {"aws_model_id": CLAUDE, "required_client_api": "messages", "migration_path": "runtime_messages"},
                     {"aws_model_id": "us.openai.on-mantle", "required_client_api": "chat_completions", "migration_path": "mantle_openai"})
    assert CL.model_apis_from_design(design) == {GPT: "responses", CLAUDE: "messages"}


def test_a_model_on_two_apis_is_measured_on_the_first_and_the_other_row_is_named() -> None:
    design = _design({"aws_model_id": GPT, "required_client_api": "responses", "source_model_id": "a"},
                     {"aws_model_id": GPT, "required_client_api": "chat_completions", "source_model_id": "b"},
                     {"aws_model_id": GPT, "required_client_api": "responses", "source_model_id": "c"})
    apis, skipped = CL.read_design(design)
    assert apis == {GPT: "responses"} == CL.model_apis_from_design(design)
    assert skipped == [{"model_id": GPT, "api": "chat_completions", "reason": "already measured on responses; a model is measured once"}]


def test_an_embedding_or_image_row_is_skipped_and_named_and_the_text_rows_are_still_read() -> None:
    design = _design({"aws_model_id": CLAUDE, "required_client_api": "messages", "migration_path": "runtime_messages"},
                     {"aws_model_id": "amazon.titan-embed-text-v2:0", "required_client_api": "invoke", "migration_path": "direct"},
                     {"aws_model_id": "us.openai.on-mantle", "required_client_api": "chat_completions", "migration_path": "mantle_openai"})
    apis, skipped = CL.read_design(design)
    assert apis == {CLAUDE: "messages"}
    assert [(r["model_id"], r["api"]) for r in skipped] == [("amazon.titan-embed-text-v2:0", "invoke"), ("us.openai.on-mantle", "chat_completions")]
    assert all(r["reason"] for r in skipped)


def test_a_design_with_only_embedding_rows_has_nothing_to_call() -> None:
    assert _code(CL.model_apis_from_design, _design({"aws_model_id": "amazon.titan-embed-text-v2:0", "required_client_api": "invoke"})) == "design_unreadable"


def test_the_design_reader_names_a_bad_design_a_bad_api_and_an_all_mantle_design() -> None:
    assert _code(CL.model_apis_from_design, {}) == "design_unreadable"
    assert _code(CL.model_apis_from_design, _design({"aws_model_id": GPT, "required_client_api": "chat"})) == "api_unknown"
    assert _code(CL.model_apis_from_design, _design({"aws_model_id": GPT, "required_client_api": "converse", "migration_path": "mantle_x"})) == "design_unreadable"


def test_parse_target_reads_a_model_and_api_pair_and_refuses_a_bad_one() -> None:
    assert CL.parse_target("us.x.y=converse") == ("us.x.y", "converse")
    assert _code(CL.parse_target, "us.x.y=nope") == "target_invalid"
    assert _code(CL.parse_target, "=converse") == "target_invalid"


# --------------------------------------------------------------------------- the client
def test_the_client_times_the_call_and_returns_the_answer() -> None:
    def transport(api, model_id, body, stream):
        assert api == "converse" and model_id == CLAUDE and stream is False
        return {"json": _answer("converse", text="OK", tokens=(5, 7))}
    client = CL.make_client("us-east-1", {CLAUDE: "converse"}, transport=transport)
    out = client(CLAUDE, _request())
    assert out["text"] == "OK" and out["input_tokens"] == 5 and out["output_tokens"] == 7
    assert isinstance(out["latency_ms"], int) and out["latency_ms"] >= 0


def test_a_transport_failure_becomes_a_check_call_error_with_the_same_kind() -> None:
    def transport(api, model_id, body, stream):
        raise CL.TransportError(429, "slow down", "throttled")
    client = CL.make_client("us-east-1", {CLAUDE: "converse"}, transport=transport)
    with pytest.raises(CL.core.CheckCallError) as err:
        client(CLAUDE, _request())
    assert err.value.kind == "throttled" and "slow down" in err.value.message


def test_a_model_with_no_known_api_is_a_failed_call_not_a_crash() -> None:
    client = CL.make_client("us-east-1", {CLAUDE: "converse"}, transport=lambda *a: {"json": {}})
    with pytest.raises(CL.core.CheckCallError) as err:
        client("us.unknown.model", _request())
    assert err.value.kind == "unknown_model"


def test_the_latency_is_the_transports_own_elapsed_time_when_it_reports_one() -> None:
    def transport(api, model_id, body, stream):
        return {"json": _answer("converse", text="OK"), "elapsed_s": 0.05}
    client = CL.make_client("us-east-1", {CLAUDE: "converse"}, transport=transport)
    assert client(CLAUDE, _request())["latency_ms"] == 50


def test_a_transport_with_no_elapsed_time_is_timed_around_the_call(monkeypatch) -> None:
    ticks = iter([100.0, 100.25])
    monkeypatch.setattr(CL.time, "perf_counter", lambda: next(ticks))
    client = CL.make_client("us-east-1", {CLAUDE: "converse"}, transport=lambda *a: {"json": _answer("converse", text="OK")})
    assert client(CLAUDE, _request())["latency_ms"] == 250


def test_the_client_hands_the_transport_the_single_attempt_choice(monkeypatch) -> None:
    seen = []
    fake = types.SimpleNamespace(make_transport=lambda region, error_class, single_attempt=False: seen.append(single_attempt) or (lambda *a: {"json": {}}))
    monkeypatch.setattr(CL, "_load", lambda name, file: fake)
    CL.make_client("us-east-1", {CLAUDE: "converse"})
    CL.make_client("us-east-1", {CLAUDE: "converse"}, single_attempt=False)
    assert seen == [True, False]


def test_the_two_checks_and_the_client_share_one_checks_core() -> None:
    for name in ("latency-check.py", "quality-check.py"):
        check = _module("bma_check_" + name.split("-")[0], name)
        assert check.core is check.client_mod.core
        assert check.CheckInputError is check.client_mod.CheckInputError
        assert check.core.CheckCallError is check.client_mod.core.CheckCallError
