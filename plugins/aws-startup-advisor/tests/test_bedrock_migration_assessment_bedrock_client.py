"""bedrock-migration-assessment live client: build a request per API, read the answer back, time the call, offline."""
from __future__ import annotations

import importlib.util
import sys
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


def test_tools_and_response_format_are_passed_through_into_the_field_each_api_reads() -> None:
    tools, rf = [{"name": "t"}], {"type": "json_schema"}
    assert CL.build_body("converse", GPT, _request(tools=tools))["toolConfig"] == {"tools": tools}
    assert CL.build_body("chat_completions", GPT, _request(tools=tools))["tools"] == tools
    assert CL.build_body("responses", GPT, _request(tools=tools))["tools"] == tools
    assert CL.build_body("messages", GPT, _request(tools=tools))["tools"] == tools
    assert CL.build_body("converse", GPT, _request(response_format=rf))["outputConfig"] == {"textFormat": rf}
    assert CL.build_body("chat_completions", GPT, _request(response_format=rf))["response_format"] == rf
    assert CL.build_body("responses", GPT, _request(response_format=rf))["text"] == {"format": rf}
    assert CL.build_body("messages", GPT, _request(response_format=rf))["output_config"] == {"format": rf}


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


def test_the_first_api_wins_when_a_model_appears_twice() -> None:
    design = _design({"aws_model_id": GPT, "required_client_api": "responses", "source_model_id": "a"},
                     {"aws_model_id": GPT, "required_client_api": "chat_completions", "source_model_id": "b"})
    assert CL.model_apis_from_design(design) == {GPT: "responses"}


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
