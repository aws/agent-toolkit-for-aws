"""bedrock-migration-assessment checks core: approval gate, candidate filter, spend ceiling, grading and statistics, all offline."""
from __future__ import annotations

import copy
import importlib.util
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
SCRIPT = BMA / "scripts" / "checks-core.py"
GUIDE = (BMA / "references/checks/test-set.md").read_text(encoding="utf-8")

spec = importlib.util.spec_from_file_location("bma_checks_core", SCRIPT)
CORE = importlib.util.module_from_spec(spec)
sys.modules["bma_checks_core"] = CORE
spec.loader.exec_module(CORE)

PRICING = {"models": {"vendor.model-a": {"rates": {"bare": {"input": 1.0, "output": 4.0}, "us": {"input": 2.0, "output": 8.0}}},
                      "vendor.model-b": {"rates": {"bare": {"input": 10.0, "output": 40.0}}},
                      "vendor.broken": {"rates": {"bare": {"input": "1", "output": None}}}}}
A, B = "vendor.model-a", "vendor.model-b"
PRICE_A = {"input": 1.0, "output": 4.0, "basis": "listed"}


def _case(case_id: str = "c1", grader: dict | None = None, **request) -> dict:
    return {"id": case_id, "workload_id": "w1", "origin": "call_site",
            "request": {"messages": [{"role": "user", "content": "Reply with OK"}], "max_output_tokens": 100, **request},
            "grader": grader or {"type": "contains", "value": "OK"}}


def _set(*cases: dict, approved: bool = True) -> dict:
    test_set = {"schema_version": "1.0", "cases": list(cases) or [_case()]}
    return CORE.approve(test_set, "a person") if approved else test_set


def _cands(*ids: str) -> list[dict]:
    return CORE.candidates(list(ids) or [A], excluded={}, pricing=PRICING)


def _client(text: str = "OK", tokens: tuple[int, int] = (10, 5), latency: float = 100.0, calls: list | None = None):
    def client(model_id: str, request: dict) -> dict:
        if calls is not None:
            calls.append((model_id, request["messages"][-1]["content"]))
        return {"text": text, "input_tokens": tokens[0], "output_tokens": tokens[1], "latency_ms": latency}
    return client


def _code(fn, *args, **kwargs) -> str:
    with pytest.raises(CORE.CheckInputError) as err:
        fn(*args, **kwargs)
    assert err.value.detail
    return err.value.code


# --------------------------------------------------------------------------- the test set and its approval
def test_no_model_is_called_until_the_cases_are_approved() -> None:
    calls: list = []
    unapproved = _set(approved=False)
    assert CORE.check_test_set(unapproved)["approved"] is False
    assert _code(CORE.plan, unapproved, _cands()) == "test_set_not_approved"
    assert _code(CORE.run, unapproved, _cands(), _client(calls=calls)) == "test_set_not_approved"
    assert calls == []


@pytest.mark.parametrize("change", [
    lambda t: t["cases"][0]["request"]["messages"][0].update(content="Reply with NO"),
    lambda t: t["cases"][0]["grader"].update(value="NO"),
    lambda t: t["cases"].append(_case("c2")),
    lambda t: t["cases"][0]["request"].update(max_output_tokens=5000),
], ids=["prompt", "grader", "added-case", "output-limit"])
def test_any_change_to_the_cases_after_approval_is_refused(change) -> None:
    calls: list = []
    test_set = _set()
    change(test_set)
    summary = CORE.check_test_set(test_set)
    assert summary["approval_stale"] is True and summary["approved"] is False
    assert _code(CORE.run, test_set, _cands(), _client(calls=calls)) == "test_set_changed_after_approval"
    assert calls == []


def test_approval_records_who_when_and_a_digest_of_exactly_these_cases() -> None:
    test_set = CORE.approve(_set(approved=False), "  Dana  ", datetime(2026, 12, 7, 9, 30, tzinfo=timezone.utc))
    assert test_set["approval"] == {"approved_by": "Dana", "approved_at": "2026-12-07T09:30:00Z", "cases_sha256": CORE.cases_digest(test_set["cases"])}
    reordered = copy.deepcopy(test_set)
    reordered["cases"][0] = dict(reversed(list(reordered["cases"][0].items())))
    assert CORE.require_approved(reordered)["approved"] is True  # key order is not a change
    assert _code(CORE.approve, _set(approved=False), "   ") == "approval_needs_a_name"
    forged = _set(approved=False)
    forged["approval"] = {"approved_by": "x", "approved_at": "now", "cases_sha256": "0" * 64}
    assert _code(CORE.require_approved, forged) == "test_set_changed_after_approval"


@pytest.mark.parametrize(("test_set", "code"), [
    ([], "test_set_invalid"), ({"schema_version": "1.0", "cases": []}, "test_set_invalid"),
    ({"schema_version": "2.0", "cases": [_case()]}, "test_set_invalid"),
    ({"schema_version": "1.0", "cases": [_case(), _case()]}, "test_set_duplicate_case"),
    ({"schema_version": "1.0", "cases": [dict(_case(), origin="invented")]}, "test_set_invalid"),
    ({"schema_version": "1.0", "cases": [_case(grader={"type": "llm_judge"})]}, "test_set_invalid"),
    ({"schema_version": "1.0", "cases": [_case(grader={"type": "contains"})]}, "test_set_bad_grader"),
    ({"schema_version": "1.0", "cases": [_case(grader={"type": "regex", "value": "("})]}, "test_set_bad_grader"),
    ({"schema_version": "1.0", "cases": [_case(grader={"type": "json_fields", "fields": {}})]}, "test_set_bad_grader"),
    ({"schema_version": "1.0", "cases": [_case(grader={"type": "tool_called"})]}, "test_set_bad_grader"),
    ({"schema_version": "1.0", "cases": [_case(grader={"type": "none", "value": "ignored"})]}, "test_set_bad_grader"),
    ({"schema_version": "1.0", "cases": [_case(messages=[{"role": "assistant", "content": "hi"}])]}, "test_set_bad_request"),
    ({"schema_version": "1.0", "cases": [_case(f"c{i}") for i in range(31)]}, "test_set_too_large"),
], ids=["not-object", "no-cases", "version", "duplicate-id", "origin", "model-judge", "contains-no-value", "bad-regex", "empty-fields",
        "no-tool", "unused-key", "ends-with-assistant", "too-many-cases"])
def test_a_bad_test_set_is_named_and_refused(test_set, code) -> None:
    assert _code(CORE.check_test_set, test_set) == code


def test_graders_are_mechanical_only() -> None:
    assert CORE.GRADERS == ("exact", "contains", "regex", "json_valid", "json_fields", "tool_called", "none")
    schema = json.loads(CORE.TEST_SET_SCHEMA.read_text(encoding="utf-8"))
    assert tuple(schema["definitions"]["grader"]["properties"]["type"]["enum"]) == CORE.GRADERS
    for name in ("check-test-set.schema.json", "check-result.schema.json"):
        assert (PLUGIN_ROOT / "scripts/contracts" / name).read_bytes() == (BMA / "references/contracts" / name).read_bytes(), name


# --------------------------------------------------------------------------- candidates
def test_a_legacy_excluded_or_restricted_model_is_never_a_candidate() -> None:
    lifecycle = ("| Model | Model ID | Status |\n| --- | --- | --- |\n| Old | `vendor.old-v1:0` | **excluded** |\n| Older | `vendor.older-v1:0` | legacy |\n"
                 "| Fine | `vendor.model-a` | active |\n")
    cache = "| Model | Model ID | Status |\n| --- | --- | --- |\n| Gated | global.vendor.gated | restricted (opt-in) |\n| B | vendor.model-b | active |\n"
    excluded = CORE.excluded_models(lifecycle, cache)
    assert excluded == {"vendor.old-v1:0": "excluded in ai-model-lifecycle.md", "vendor.older-v1:0": "legacy in ai-model-lifecycle.md",
                        "vendor.gated": "restricted in bedrock-pricing-cache.md"}
    pricing = {"models": {m: {"rates": {"bare": {"input": 1, "output": 1}}} for m in ("vendor.old-v1:0", "vendor.gated", A)}}
    got = {c["model_id"]: c for c in CORE.candidates(["us.vendor.old-v1:0", "vendor.gated", A], excluded, pricing)}
    assert [c["usable"] for c in got.values()] == [False, False, True]
    assert "excluded" in got["us.vendor.old-v1:0"]["refused_because"] and "restricted" in got["vendor.gated"]["refused_because"]


def test_the_shipped_lifecycle_and_cache_files_yield_exclusions() -> None:
    excluded = CORE.excluded_models()
    assert excluded and {r.split()[0] for r in excluded.values()} <= {"legacy", "excluded", "restricted"}
    assert any(r.startswith("restricted") for r in excluded.values()) and any(r.startswith(("legacy", "excluded")) for r in excluded.values())


def test_a_model_the_price_file_does_not_know_is_refused_because_its_spend_cannot_be_capped() -> None:
    got = {c["model_id"]: c for c in _cands("vendor.unknown", "vendor.broken", A, A)}
    assert list(got) == ["vendor.unknown", "vendor.broken", A]  # a repeated id is listed once
    assert got["vendor.unknown"]["usable"] is False and got["vendor.broken"]["usable"] is False and got[A]["usable"] is True
    assert "spend ceiling cannot be enforced" in got["vendor.unknown"]["refused_because"]
    assert _code(CORE.plan, _set(), _cands("vendor.unknown")) == "no_usable_candidate"


def test_an_unlisted_inference_option_is_capped_at_an_upper_estimate_and_says_so() -> None:
    assert CORE.price_of("us.vendor.model-a", PRICING) == {"input": 2.0, "output": 8.0, "basis": "listed"}
    assert CORE.price_of("vendor.model-a", PRICING) == {"input": 1.0, "output": 4.0, "basis": "listed"}
    assert CORE.price_of("eu.vendor.model-a", PRICING) == {"input": 2.5, "output": 10.0, "basis": "upper_estimate"}  # highest listed x 1.25
    assert CORE.price_of("vendor.unknown", PRICING) is None
    assert CORE.plan(_set(), _cands("eu.vendor.model-a"))["candidates"][0]["price_basis"] == "upper_estimate"


# --------------------------------------------------------------------------- plan and spend ceiling
def test_plan_counts_calls_and_an_upper_cost_before_any_call() -> None:
    cases = [_case("c1"), _case("c2", max_output_tokens=1000)]
    planned = CORE.plan(_set(*cases), _cands(A, B), repeats=2, ceiling_usd=1.0)
    tokens_in = len("Reply with OK" + "[]" + "{}") + CORE.MESSAGE_OVERHEAD_TOKENS * 2  # one token per byte, plus the allowance
    upper_a = ((tokens_in * 1.0 + 100 * 4.0) + (tokens_in * 1.0 + 1000 * 4.0)) / 1_000_000 * 2
    assert planned["calls"] == 8 and [c["calls"] for c in planned["candidates"]] == [4, 4]
    assert planned["candidates"][0]["upper_cost_usd"] == CORE._round_up(upper_a)
    assert planned["candidates"][1]["upper_cost_usd"] == CORE._round_up(upper_a * 10)  # model-b costs ten times model-a
    assert planned["upper_cost_usd"] == CORE._round_up(upper_a * 11) and planned["within_ceiling"] is True
    assert CORE.plan(_set(*cases), _cands(A, B), 2, 0.01)["within_ceiling"] is False


@pytest.mark.parametrize(("repeats", "ceiling", "code"), [(0, 1.0, "repeats_invalid"), (21, 1.0, "repeats_invalid"), (2.5, 1.0, "repeats_invalid"),
                                                          (True, 1.0, "repeats_invalid"), (3, 0, "ceiling_invalid"), (3, -1, "ceiling_invalid"),
                                                          (3, "5", "ceiling_invalid")])
def test_plan_refuses_bad_repeats_and_ceilings(repeats, ceiling, code) -> None:
    assert _code(CORE.plan, _set(), _cands(), repeats, ceiling) == code


def test_the_run_stops_before_the_call_that_could_pass_the_ceiling() -> None:
    calls: list = []
    case = _case(max_output_tokens=250_000)  # one call can cost up to about 1 USD on model-a
    upper = CORE._call_cost_upper(case, PRICE_A)
    result = CORE.run(_set(case), _cands(A), _client(tokens=(0, 250_000), calls=calls), repeats=5, ceiling_usd=upper * 2.5)
    assert len(calls) == 2 and len(result["samples"]) == 2 and result["spent_usd"] <= upper * 2.5
    assert [n["repeat"] for n in result["not_run"]] == [3, 4, 5] and {n["reason"] for n in result["not_run"]} == {"spend ceiling reached"}
    assert CORE.run(_set(case), _cands(A), _client(calls=[]), repeats=1, ceiling_usd=upper / 2)["samples"] == []


def test_a_failed_call_is_not_an_answer_and_still_counts_toward_the_ceiling() -> None:
    def client(model_id: str, request: dict) -> dict:
        raise CORE.CheckCallError("throttled", "Too many requests")
    result = CORE.run(_set(_case(), _case("side", {"type": "none"})), _cands(A), client, repeats=1)
    scored, side = result["samples"]
    assert scored["passed"] is None and scored["scored_case"] is True and "text" not in scored
    assert scored["error"] == {"kind": "throttled", "message": "Too many requests"}
    assert side["passed"] is None and side["scored_case"] is False and "error" in side
    upper = sum(CORE._call_cost_upper(c, PRICE_A) for c in (_case(), _case("side")))
    assert result["spent_usd"] == pytest.approx(upper)
    target = CORE.summarize(result["samples"], model_ids=result["model_ids"])[0]
    # Nothing was answered, so there is no pass rate: 0% would read as "every answer was wrong".
    assert (target["failed_calls"], target["failed_scored_calls"], target["scored_samples"], target["passes"]) == (2, 1, 0, 0)
    assert (target["pass_rate"], target["pass_rate_interval_95"], target["status"]) == (None, None, "not_measured")
    assert target["cost_usd"] == pytest.approx(upper, abs=1e-6)


def _flaky_client(fail_for: str, every: int):
    """Every answer is correct; every `every`-th call to `fail_for` is throttled."""
    seen = {"n": 0}

    def client(model_id: str, request: dict) -> dict:
        if model_id == fail_for:
            seen["n"] += 1
            if seen["n"] % every == 0:
                raise CORE.CheckCallError("throttled", "Too many requests")
        return {"text": "OK", "input_tokens": 10, "output_tokens": 5, "latency_ms": 100.0}
    return client


def test_throttled_calls_do_not_separate_two_models_that_answered_the_same() -> None:
    cases = [_case(f"c{i}") for i in range(30)]
    result = CORE.run(_set(*cases), _cands(A, B), _flaky_client(B, 2), repeats=3)
    by_id = {t["model_id"]: t for t in CORE.summarize(result["samples"], model_ids=result["model_ids"])}
    assert (by_id[A]["pass_rate"], by_id[A]["scored_samples"], by_id[A]["failed_calls"]) == (1.0, 90, 0)
    # Model B answered 45 calls, all correctly. The 45 throttled calls are not wrong answers.
    assert (by_id[B]["pass_rate"], by_id[B]["scored_samples"], by_id[B]["failed_calls"], by_id[B]["failed_scored_calls"]) == (1.0, 45, 45, 45)
    assert by_id[B]["status"] == "measured"
    assert by_id[A]["cannot_tell_apart_from"] == [B] and by_id[B]["cannot_tell_apart_from"] == [A]


def test_a_model_whose_every_call_is_denied_is_not_measured_and_is_never_the_loser() -> None:
    def client(model_id: str, request: dict) -> dict:
        if model_id == B:
            raise CORE.CheckCallError("access_denied", "You don't have access to the model")
        return {"text": "OK", "input_tokens": 10, "output_tokens": 5, "latency_ms": 100.0}
    result = CORE.run(_set(*[_case(f"c{i}") for i in range(30)]), _cands(A, B), client, repeats=3)
    by_id = {t["model_id"]: t for t in CORE.summarize(result["samples"], model_ids=result["model_ids"])}
    assert (by_id[B]["status"], by_id[B]["pass_rate"], by_id[B]["pass_rate_interval_95"], by_id[B]["failed_calls"]) == ("not_measured", None, None, 90)
    assert by_id[A]["cannot_tell_apart_from"] == [B] and by_id[B]["cannot_tell_apart_from"] == [A]


def test_a_sample_with_an_error_is_never_counted_as_an_answer() -> None:
    # Whatever a caller put in `passed`, a sample that carries an error has no answer to count.
    samples = _samples(A, 3, 3) + [{"model_id": A, "case_id": "c0", "repeat": 9, "passed": False, "latency_ms": 5.0, "error": {"kind": "throttled", "message": "x"}}]
    target = CORE.summarize(samples)[0]
    assert (target["scored_samples"], target["passes"], target["pass_rate"], target["failed_calls"], target["failed_scored_calls"]) == (3, 3, 1.0, 1, 1)
    assert target["latency_ms"]["samples"] == 3


def test_failed_calls_that_could_not_close_the_gap_leave_the_separation_standing() -> None:
    # 2 failed calls out of 100 cannot move model B from about 60% to model A's 98%.
    samples = _samples(A, 98, 100) + _samples(B, 59, 98) + [
        {"model_id": B, "case_id": "c0", "repeat": 200 + i, "passed": None, "scored_case": True, "error": {"kind": "throttled", "message": "x"}} for i in range(2)]
    by_id = {t["model_id"]: t for t in CORE.summarize(samples)}
    assert by_id[B]["failed_scored_calls"] == 2 and by_id[A]["cannot_tell_apart_from"] == [] and by_id[B]["cannot_tell_apart_from"] == []
    # 50 failed calls could: had they all been right, model B would be at 90 of 100, which overlaps model A.
    half = _samples(A, 98, 100) + _samples(B, 40, 50) + [
        {"model_id": B, "case_id": "c0", "repeat": 200 + i, "passed": None, "scored_case": True, "error": {"kind": "throttled", "message": "x"}} for i in range(50)]
    by_id = {t["model_id"]: t for t in CORE.summarize(half)}
    assert by_id[B]["pass_rate"] == 0.8 and by_id[B]["pass_rate_interval_95"][1] < by_id[A]["pass_rate_interval_95"][0]
    assert by_id[A]["cannot_tell_apart_from"] == [B] and by_id[B]["cannot_tell_apart_from"] == [A]
    # A failed call on a side-by-side case was never going to be scored, so it widens nothing.
    shown = _samples(A, 98, 100) + _samples(B, 60, 100) + [
        {"model_id": B, "case_id": "side", "repeat": i, "passed": None, "scored_case": False, "error": {"kind": "throttled", "message": "x"}} for i in range(500)]
    by_id = {t["model_id"]: t for t in CORE.summarize(shown)}
    assert by_id[B]["failed_scored_calls"] == 0 and by_id[A]["cannot_tell_apart_from"] == []


def test_whatever_a_client_raises_is_a_failed_call_and_the_run_goes_on() -> None:
    seen: list = []

    def client(model_id: str, request: dict) -> dict:
        seen.append(model_id)
        if len(seen) == 1:
            raise RuntimeError("connection reset")
        return {"text": "OK", "input_tokens": 1, "output_tokens": 1, "latency_ms": 5}
    first, second = CORE.run(_set(), _cands(A), client, repeats=2)["samples"]
    assert first["passed"] is None and first["error"] == {"kind": "client_error", "message": "RuntimeError: connection reset"}
    assert second["passed"] is True and "error" not in second


@pytest.mark.parametrize("output", [None, "text", ["x"], {"text": None, "input_tokens": "many", "output_tokens": -3, "latency_ms": "fast"}])
def test_a_malformed_client_answer_never_crashes_or_passes(output) -> None:
    result = CORE.run(_set(), _cands(A), lambda model_id, request: output, repeats=1)
    sample = result["samples"][0]
    upper = CORE._call_cost_upper(_case(), PRICE_A)
    assert sample["cost_usd"] == pytest.approx(upper, abs=1e-6) and result["spent_usd"] == pytest.approx(upper, abs=1e-6)
    if isinstance(output, dict):
        assert sample["passed"] is False and sample["usage_missing"] is True
        assert (sample["input_tokens"], sample["output_tokens"], sample["latency_ms"]) == (0, 0, None)
    else:
        assert sample["passed"] is None and sample["error"]["kind"] == "bad_client_output"


@pytest.mark.parametrize("usage", [{}, {"input_tokens": None, "output_tokens": None}, {"input_tokens": 10}, {"output_tokens": 5},
                                   {"input_tokens": "10", "output_tokens": 5}, {"input_tokens": 10, "output_tokens": -1},
                                   {"input_tokens": True, "output_tokens": 5}, {"input_tokens": 10.5, "output_tokens": 5}])
def test_an_answer_without_usable_token_counts_is_charged_the_most_it_could_cost_so_the_ceiling_stops_the_run(usage) -> None:
    calls: list = []
    case = _case(max_output_tokens=250_000)  # one call can cost up to about 1 USD on model-a
    upper = CORE._call_cost_upper(case, PRICE_A)

    def client(model_id: str, request: dict) -> dict:
        calls.append(model_id)
        return {"text": "OK", **usage}
    result = CORE.run(_set(case), _cands(A), client, repeats=20, ceiling_usd=3.0)
    assert len(calls) == 2 and upper * 2 <= 3.0 < upper * 3
    assert result["spent_usd"] == pytest.approx(upper * 2, abs=1e-5) and len(result["not_run"]) == 18
    assert all(s["usage_missing"] is True and s["passed"] is True and s["cost_usd"] == pytest.approx(upper, abs=1e-6) for s in result["samples"])


def test_an_answer_with_token_counts_is_charged_what_it_used() -> None:
    result = CORE.run(_set(), _cands(A), _client(tokens=(0, 0)), repeats=2)
    assert result["spent_usd"] == 0.0 and all("usage_missing" not in s and s["cost_usd"] == 0.0 for s in result["samples"])
    result = CORE.run(_set(), _cands(A), _client(tokens=(1_000_000, 500_000)), repeats=1)
    assert result["spent_usd"] == pytest.approx(1.0 + 2.0)


# --------------------------------------------------------------------------- the planned cost is an upper bound

LONG = {"models": {"vendor.long": {"rates": {"bare": {"input": 0.1, "output": 0.5}, "global": {"input": 0.1, "output": 0.5}, "us": {"input": 0.11, "output": 0.55}},
                                   "long_context": {"threshold_tokens": 100_000,
                                                    "rates": {"bare": {"input": 0.5, "output": 2.5}, "global": {"input": 0.5, "output": 2.5}}}},
                   "vendor.cheaper-long": {"rates": {"bare": {"input": 2.0, "output": 8.0}},
                                           "long_context": {"threshold_tokens": 1000, "rates": {"bare": {"input": 1.0, "output": 4.0}}}},
                   "vendor.bad-long": {"rates": {"bare": {"input": 1.0, "output": 4.0}},
                                       "long_context": {"threshold_tokens": "many", "rates": {"bare": {"input": 9.0, "output": 9.0}}}}}}


def test_the_planned_input_size_is_one_token_per_utf8_byte_so_it_holds_for_any_language() -> None:
    chinese = "\u6d4b\u8bd5\u6587\u672c" * 250  # 1,000 characters, 3,000 bytes; a public tokenizer counts about 880 tokens
    case = _case(messages=[{"role": "user", "content": chinese}])
    assert CORE._input_tokens_upper(case) == 3000 + len("[]" + "{}") + CORE.MESSAGE_OVERHEAD_TOKENS * 2
    assert CORE._input_tokens_upper(case) >= 880
    ascii_case = _case(messages=[{"role": "user", "content": "a" * 1000}])
    assert CORE._input_tokens_upper(ascii_case) == 1000 + 4 + CORE.MESSAGE_OVERHEAD_TOKENS * 2
    # The system prompt, every message, the tools and the response format all count, non-ASCII at its byte length.
    full = _case(system="s" * 10, messages=[{"role": "user", "content": "u" * 20}, {"role": "assistant", "content": "a" * 30}, {"role": "user", "content": "\u00e9"}],
                 tools=[{"name": "caf\u00e9"}], response_format={"type": "json"})
    expected = 10 + 20 + 30 + 2 + len('[{"name": "caf\u00e9"}]'.encode("utf-8")) + len('{"type": "json"}') + CORE.MESSAGE_OVERHEAD_TOKENS * 4 + CORE.TOOL_USE_OVERHEAD_TOKENS
    assert CORE._input_tokens_upper(full) == expected


def test_a_request_with_tools_is_planned_with_the_tool_use_system_prompt() -> None:
    bare, tooled = _case(), _case(tools=[{"name": "lookup"}])
    assert CORE.TOOL_USE_OVERHEAD_TOKENS == 804  # the largest documented overhead; the smallest on a model this skill accepts is 286
    assert CORE._input_tokens_upper(tooled) - CORE._input_tokens_upper(bare) == len('[{"name": "lookup"}]') - len("[]") + CORE.TOOL_USE_OVERHEAD_TOKENS
    assert CORE._input_tokens_upper(_case(tools=[])) == CORE._input_tokens_upper(bare)
def test_a_cost_just_above_the_ceiling_is_not_within_it_and_the_shown_figure_is_never_below_the_cost() -> None:
    planned = CORE.plan(_set(), _cands(A), repeats=1, ceiling_usd=0.0004)  # the exact upper cost is 0.000447 USD
    assert planned["upper_cost_usd"] == 0.0005 and planned["within_ceiling"] is False
    assert CORE.plan(_set(), _cands(A), repeats=1, ceiling_usd=0.00045)["within_ceiling"] is True
    ran = CORE.run(_set(), _cands(A), _client(), repeats=1, ceiling_usd=0.0004)
    assert ran["samples"] == [] and len(ran["not_run"]) == 1  # run() and plan() agree: no call fits
    assert CORE._round_up(0.0005) == 0.0005 and CORE._round_up(0.00050001) == 0.0006 and CORE._round_up(0.0) == 0.0
def test_a_request_that_can_pass_the_long_context_threshold_is_planned_at_the_long_context_rate() -> None:
    assert CORE.price_of("vendor.long", LONG) == {"input": 0.1, "output": 0.5, "basis": "listed",
                                                  "long_context": {"threshold_tokens": 100_000, "input": 0.5, "output": 2.5}}
    # No long-context rate is listed for the us. profile: the highest listed one with the margin, as for an unlisted short rate.
    assert CORE.price_of("us.vendor.long", LONG) == {"input": 0.11, "output": 0.55, "basis": "listed",
                                                     "long_context": {"threshold_tokens": 100_000, "input": 0.625, "output": 3.125}}
    assert CORE.price_of("eu.vendor.long", LONG)["long_context"] == {"threshold_tokens": 100_000, "input": 0.625, "output": 3.125}
    # A long-context rate below the short one never lowers the cap, and an unreadable threshold is ignored.
    assert CORE.price_of("vendor.cheaper-long", LONG)["long_context"] == {"threshold_tokens": 1000, "input": 2.0, "output": 8.0}
    assert "long_context" not in CORE.price_of("vendor.bad-long", LONG)
    price = CORE.price_of("vendor.long", LONG)
    short = _case(messages=[{"role": "user", "content": "a" * 50_000}], max_output_tokens=1000)
    long = _case(messages=[{"role": "user", "content": "a" * 150_000}], max_output_tokens=1000)
    assert CORE._call_cost_upper(short, price) == pytest.approx((CORE._input_tokens_upper(short) * 0.1 + 1000 * 0.5) / 1_000_000)
    assert CORE._call_cost_upper(long, price) == pytest.approx((CORE._input_tokens_upper(long) * 0.5 + 1000 * 2.5) / 1_000_000)
    cands = CORE.candidates(["vendor.long"], excluded={}, pricing=LONG)
    planned = CORE.plan(_set(long), cands, repeats=1, ceiling_usd=1.0)
    assert planned["candidates"][0]["upper_cost_usd"] == CORE._round_up(CORE._call_cost_upper(long, price))


def test_a_measured_prompt_above_the_threshold_is_charged_at_the_long_context_rate() -> None:
    cands = CORE.candidates(["vendor.long"], excluded={}, pricing=LONG)
    below = CORE.run(_set(), cands, _client(tokens=(100_000, 1000)), repeats=1)
    above = CORE.run(_set(), cands, _client(tokens=(100_001, 1000)), repeats=1)
    assert below["spent_usd"] == pytest.approx((100_000 * 0.1 + 1000 * 0.5) / 1_000_000)
    assert above["spent_usd"] == pytest.approx((100_001 * 0.5 + 1000 * 2.5) / 1_000_000, abs=1e-6)


def test_the_shipped_price_file_yields_long_context_rates() -> None:
    price = CORE.price_of("anthropic.claude-haiku-5-5")
    assert price["long_context"]["threshold_tokens"] == 100_000
    assert price["long_context"]["input"] > price["input"] and price["long_context"]["output"] > price["output"]


def test_the_client_is_always_given_the_output_limit_the_plan_was_costed_on() -> None:
    seen: list = []

    def client(model_id: str, request: dict) -> dict:
        seen.append(request)
        return {"text": "OK", "input_tokens": 1, "output_tokens": 1}
    no_limit = _case("unset")
    del no_limit["request"]["max_output_tokens"]
    test_set = _set(no_limit, _case("set", max_output_tokens=7))
    before = copy.deepcopy(test_set)
    CORE.run(test_set, _cands(A), client, repeats=1)
    assert [r["max_output_tokens"] for r in seen] == [CORE.DEFAULT_MAX_OUTPUT_TOKENS, 7]
    assert seen[0]["messages"] == no_limit["request"]["messages"] and test_set == before  # the test set itself is not changed
    assert CORE._call_cost_upper(no_limit, PRICE_A) == pytest.approx(
        (CORE._input_tokens_upper(no_limit) * 1.0 + CORE.DEFAULT_MAX_OUTPUT_TOKENS * 4.0) / 1_000_000)


# --------------------------------------------------------------------------- every candidate gets the same cases

def test_a_binding_ceiling_measures_every_candidate_on_the_same_cases_and_repeats() -> None:
    small, big = _case("small", max_output_tokens=100), _case("big", max_output_tokens=250_000)
    price_b = {"input": 10.0, "output": 40.0}
    round_small = CORE._call_cost_upper(small, PRICE_A) + CORE._call_cost_upper(small, price_b)
    round_big = CORE._call_cost_upper(big, PRICE_A) + CORE._call_cost_upper(big, price_b)
    calls: list = []

    def client(model_id: str, request: dict) -> dict:  # every call costs the most it can
        calls.append(model_id)
        return {"text": "OK"}
    # Room for both cases once and the small case a second time, but not for the big case a second time.
    ceiling = round_small * 2 + round_big * 1.5
    result = CORE.run(_set(small, big), _cands(A, B), client, repeats=3, ceiling_usd=ceiling)
    ran = {(s["model_id"], s["case_id"], s["repeat"]) for s in result["samples"]}
    assert ran == {(m, c, r) for m in (A, B) for c, r in (("small", 1), ("big", 1), ("small", 2))}
    assert calls == [A, B, A, B, A, B]  # the candidates take turns
    # Once a round does not fit, nothing later runs, so a later small case cannot give one model an extra sample.
    skipped = {(n["model_id"], n["case_id"], n["repeat"]) for n in result["not_run"]}
    assert skipped == {(m, c, r) for m in (A, B) for c, r in (("big", 2), ("small", 3), ("big", 3))}
    assert result["spent_usd"] <= ceiling and result["model_ids"] == [A, B]
    by_id = {t["model_id"]: t for t in CORE.summarize(result["samples"], model_ids=result["model_ids"])}
    assert by_id[A]["samples"] == by_id[B]["samples"] == 3


def test_a_candidate_with_no_sample_is_listed_as_not_measured() -> None:
    case = _case(max_output_tokens=250_000)
    result = CORE.run(_set(case), _cands(A, B), _client(), repeats=1, ceiling_usd=CORE._call_cost_upper(case, PRICE_A) * 1.5)
    assert result["samples"] == [] and len(result["not_run"]) == 2  # model-a alone would fit, but then model-b would have nothing
    targets = CORE.summarize(result["samples"], model_ids=result["model_ids"])
    assert [(t["model_id"], t["status"], t["samples"], t["pass_rate"]) for t in targets] == [(A, "not_measured", 0, None), (B, "not_measured", 0, None)]
    assert all(t["cannot_tell_apart_from"] == [] for t in targets)
    CORE.build_result("quality", "not_measured", {}, targets, result["not_run"])
    # Without the list, a model that has samples keeps its place and one without is still added.
    mixed = CORE.summarize(_samples(B, 3, 3), model_ids=[A, B])
    assert [(t["model_id"], t["status"]) for t in mixed] == [(A, "not_measured"), (B, "measured")]


# --------------------------------------------------------------------------- grading
@pytest.mark.parametrize(("grader", "output", "expected"), [
    ({"type": "exact", "value": "OK"}, {"text": " OK\n"}, True), ({"type": "exact", "value": "OK"}, {"text": "OK."}, False),
    ({"type": "contains", "value": "OK"}, {"text": "it is OK"}, True), ({"type": "contains", "value": "OK"}, {"text": "ok"}, False),
    ({"type": "regex", "value": r"^\d{3}$"}, {"text": "123"}, True), ({"type": "regex", "value": r"^\d{3}$"}, {"text": "1234"}, False),
    ({"type": "json_valid"}, {"text": '{"a": 1}'}, True), ({"type": "json_valid"}, {"text": "{a: 1}"}, False), ({"type": "json_valid"}, {}, False),
    ({"type": "json_fields", "fields": {"a": 1}}, {"text": '{"a": 1, "b": 2}'}, True),
    ({"type": "json_fields", "fields": {"a": 1}}, {"text": '{"a": "1"}'}, False), ({"type": "json_fields", "fields": {"a": 1}}, {"text": "[1]"}, False),
    ({"type": "tool_called", "tool": "search"}, {"tool_calls": [{"name": "search", "arguments": {"q": "x"}}]}, True),
    ({"type": "tool_called", "tool": "search", "arguments": {"q": "x"}}, {"tool_calls": [{"name": "search", "arguments": {"q": "y"}}]}, False),
    ({"type": "tool_called", "tool": "search"}, {"tool_calls": [{"name": "lookup", "arguments": {}}]}, False),
    ({"type": "tool_called", "tool": "search"}, {"text": "I would call search", "tool_calls": None}, False),
    ({"type": "tool_called", "tool": "search"}, {"tool_calls": ["search", {"name": "search", "arguments": "q=x"}]}, False),
    ({"type": "none"}, {"text": "anything"}, None),
])
def test_grading(grader, output, expected) -> None:
    assert CORE.grade(_case(grader=grader), output) is expected


# --------------------------------------------------------------------------- statistics
@pytest.mark.parametrize(("grader", "output", "expected"), [
    # A missing key is not null.
    ({"type": "json_fields", "fields": {"error": None}}, {"text": "{}"}, False),
    ({"type": "json_fields", "fields": {"error": None}}, {"text": '{"error": null}'}, True),
    ({"type": "json_fields", "fields": {"error": None}}, {"text": '{"error": 0}'}, False),
    ({"type": "json_fields", "fields": {"error": None}}, {"text": '{"error": false}'}, False),
    # A boolean is not a number, in either direction; 1 and 1.0 are the same JSON number.
    ({"type": "json_fields", "fields": {"n": 1}}, {"text": '{"n": true}'}, False),
    ({"type": "json_fields", "fields": {"n": 0}}, {"text": '{"n": false}'}, False),
    ({"type": "json_fields", "fields": {"ok": True}}, {"text": '{"ok": 1}'}, False),
    ({"type": "json_fields", "fields": {"ok": True}}, {"text": '{"ok": true}'}, True),
    ({"type": "json_fields", "fields": {"n": 1}}, {"text": '{"n": 1.0}'}, True),
    ({"type": "json_fields", "fields": {"n": 1}}, {"text": '{"n": "1"}'}, False),
    # The same rules hold inside nested values.
    ({"type": "json_fields", "fields": {"a": {"b": [1, True, None]}}}, {"text": '{"a": {"b": [1, true, null]}}'}, True),
    ({"type": "json_fields", "fields": {"a": {"b": [1, True, None]}}}, {"text": '{"a": {"b": [true, 1, null]}}'}, False),
    ({"type": "json_fields", "fields": {"a": {"b": 1}}}, {"text": '{"a": {"b": 1, "c": 2}}'}, False),
    ({"type": "json_fields", "fields": {"a": [1]}}, {"text": '{"a": [1, 2]}'}, False),
    ({"type": "tool_called", "tool": "list", "arguments": {"cursor": None}}, {"tool_calls": [{"name": "list", "arguments": {}}]}, False),
    ({"type": "tool_called", "tool": "list", "arguments": {"cursor": None}}, {"tool_calls": [{"name": "list", "arguments": {"cursor": None}}]}, True),
    ({"type": "tool_called", "tool": "list", "arguments": {"limit": 1}}, {"tool_calls": [{"name": "list", "arguments": {"limit": True}}]}, False),
    ({"type": "tool_called", "tool": "list", "arguments": {"all": False}}, {"tool_calls": [{"name": "list", "arguments": {"all": 0}}]}, False),
    ({"type": "tool_called", "tool": "list", "arguments": {"limit": 1}}, {"tool_calls": [{"name": "list", "arguments": {"limit": 1, "extra": "x"}}]}, True),
])
def test_grading_needs_the_key_to_be_present_and_compares_json_types(grader, output, expected) -> None:
    assert CORE.grade(_case(grader=grader), output) is expected


@pytest.mark.parametrize(("passes", "n", "interval"), [(0, 0, None), (0, 10, (0.0, 0.2775)), (10, 10, (0.7225, 1.0)), (5, 10, (0.2366, 0.7634)),
                                                       (90, 100, (0.8256, 0.9448))])
def test_wilson_interval(passes, n, interval) -> None:
    assert CORE.wilson(passes, n) == interval


@pytest.mark.parametrize(("n", "p", "expected"), [(0, 0.5, None), (1, 0.5, None), (2, 0.5, 1), (9, 0.9, None), (10, 0.9, 9), (19, 0.95, None),
                                                  (20, 0.95, 19), (100, 0.99, 99), (100, 0.5, 50)])
def test_percentile_is_nearest_rank_and_absent_with_too_few_samples(n, p, expected) -> None:
    assert CORE.percentile([float(i) for i in range(1, n + 1)], p) == expected


def test_a_percentile_outside_zero_to_one_is_refused() -> None:
    for bad in (0, 1, 95):
        assert _code(CORE.percentile, [1.0, 2.0], bad) == "percentile_invalid"


def _samples(model_id: str, passes: int, total: int, latency: float = 100.0) -> list[dict]:
    return [{"model_id": model_id, "case_id": f"c{i % 5}", "repeat": i, "passed": i < passes, "latency_ms": latency, "cost_usd": 0.001}
            for i in range(total)]


def test_overlapping_candidates_are_reported_as_not_told_apart_and_separated_ones_are_not() -> None:
    close = {t["model_id"]: t for t in CORE.summarize(_samples(A, 18, 20) + _samples(B, 16, 20))}
    assert close[A]["cannot_tell_apart_from"] == [B] and close[B]["cannot_tell_apart_from"] == [A]
    far = {t["model_id"]: t for t in CORE.summarize(_samples(A, 98, 100) + _samples(B, 60, 100))}
    assert far[A]["cannot_tell_apart_from"] == [] and far[B]["cannot_tell_apart_from"] == []
    assert (far[A]["pass_rate"], far[A]["passes"], far[A]["scored_samples"]) == (0.98, 98, 100)
    assert far[A]["cost_usd"] == pytest.approx(0.1) and far[A]["latency_ms"]["samples"] == 100 and far[A]["latency_ms"]["p95"] == 100.0


def test_summary_separates_scored_from_side_by_side_and_names_unstable_cases() -> None:
    samples = [{"model_id": A, "case_id": "flaky", "repeat": 1, "passed": True, "latency_ms": 10.0, "cost_usd": 0.0},
               {"model_id": A, "case_id": "flaky", "repeat": 2, "passed": False, "latency_ms": 20.0, "cost_usd": 0.0},
               {"model_id": A, "case_id": "steady", "repeat": 1, "passed": True, "latency_ms": 30.0, "cost_usd": 0.0},
               {"model_id": A, "case_id": "shown", "repeat": 1, "passed": None, "latency_ms": None, "cost_usd": 0.0}]
    target = CORE.summarize(samples)[0]
    assert (target["samples"], target["scored_samples"], target["passes"], target["unstable_cases"]) == (4, 3, 2, ["flaky"])
    assert target["latency_ms"] == {"samples": 3, "p50": 20.0, "p90": None, "p95": None}
    only_shown = CORE.summarize([samples[3]])[0]
    assert only_shown["pass_rate"] is None and only_shown["pass_rate_interval_95"] is None and only_shown["status"] == "not_measured"
    # An answered case with no grader still has a latency: no pass rate, but the latency check measured it.
    timed = CORE.summarize([{**samples[3], "latency_ms": 40.0}])[0]
    assert timed["scored_samples"] == 0 and timed["pass_rate"] is None and timed["latency_ms"]["samples"] == 1 and timed["status"] == "measured"


# --------------------------------------------------------------------------- the result format
def test_a_result_is_checked_against_the_format_before_it_is_returned() -> None:
    result = CORE.build_result("quality", "measured", {"repeats": 3}, CORE.summarize(_samples(A, 3, 3)), notes=["one run"],
                               now=datetime(2026, 12, 7, tzinfo=timezone.utc))
    assert result["schema_version"] == "1.0" and result["generated_at"] == "2026-12-07T00:00:00Z" and result["not_run"] == []
    assert CORE.check_result(result) == {"ok": True, "check": "quality", "status": "measured", "targets": 1}
    assert _code(CORE.build_result, "vibes", "measured", {}, []) == "result_invalid"
    assert _code(CORE.build_result, "quality", "", {}, []) == "result_invalid"
    assert _code(CORE.build_result, "quality", "measured", {}, [{"model_id": A}]) == "result_invalid"
    assert _code(CORE.build_result, "quality", "measured", {}, [], [{"model_id": A}]) == "result_invalid"
    for broken in ([], {**result, "extra": 1}, {k: v for k, v in result.items() if k != "notes"}):
        assert _code(CORE.check_result, broken) == "result_invalid"


def test_the_result_format_is_for_the_model_checks_and_does_not_claim_the_quota_check() -> None:
    schema = json.loads(CORE.RESULT_SCHEMA.read_text(encoding="utf-8"))
    assert schema["properties"]["check"]["enum"] == ["features", "latency", "quality"]
    assert "every bedrock-migration-assessment check" not in schema["description"] and "quota-check.py prints its own" in schema["description"]
    assert CORE.RESULT_SCHEMA.read_bytes() == (PLUGIN_ROOT / "scripts" / "contracts" / "check-result.schema.json").read_bytes()
    assert _code(CORE.build_result, "quota", "ok", {}, []) == "result_invalid"
    # What quota-check.py prints today is not this format, which is why the format does not name it.
    spec = importlib.util.spec_from_file_location("bma_quota_check_for_format", BMA / "scripts" / "quota-check.py")
    quota = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(quota)
    printed = quota.check({"ai_architecture": {"bedrock_models": []}}, [], None, 1.5, {})
    assert printed["check"] == "quota" and "ok" in printed and "generated_at" not in printed
    assert _code(CORE.check_result, printed) == "result_invalid"


# --------------------------------------------------------------------------- command line
def _cli(*args: str) -> tuple[int, dict]:
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), *args], capture_output=True, text=True)
    assert "Traceback" not in proc.stderr, proc.stderr
    return proc.returncode, json.loads(proc.stdout)


def test_cli_validate_approve_and_plan(tmp_path: Path) -> None:
    path = tmp_path / "test-set.json"
    path.write_text(json.dumps(_set(approved=False)))
    code, out = _cli("validate", str(path))
    assert code == 0 and out["ok"] is True and out["approved"] is False and out["cases"] == 1
    code, out = _cli("plan", str(path), "--model", "us.anthropic.claude-sonnet-5")
    assert code == 1 and out["error"] == "test_set_not_approved"
    code, out = _cli("approve", str(path), "--by", "Dana")
    assert code == 0 and out["approval"]["approved_by"] == "Dana" and json.loads(path.read_text())["approval"] == out["approval"]
    code, out = _cli("plan", str(path), "--model", "us.anthropic.claude-sonnet-5", "--model", "vendor.unknown", "--repeats", "2")
    assert code == 0 and out["calls"] == 2 and out["within_ceiling"] is True and [r["model_id"] for r in out["refused"]] == ["vendor.unknown"]


@pytest.mark.parametrize(("content", "error"), [(None, "test_set_not_found"), ("{not json", "test_set_unreadable"), ("[]", "test_set_invalid")])
def test_cli_names_a_bad_file(tmp_path: Path, content, error) -> None:
    path = tmp_path / "test-set.json"
    if content is not None:
        path.write_text(content)
    code, out = _cli("validate", str(path))
    assert code == 1 and out == {"ok": False, "error": error, "detail": out["detail"]} and out["detail"]


# --------------------------------------------------------------------------- the guide
def test_the_guide_states_the_rules_the_core_enforces() -> None:
    for rule in ("No model is called until the user has approved the test set", "Run `approve` only after the user says yes",
                 "Changing a case after approval cancels it", "`call_site`", "`log`", "`generated`", "Never invent an expected answer",
                 f"{CORE.DEFAULT_REPEATS} repeats", f"{CORE.DEFAULT_MAX_CASES_PER_WORKLOAD} cases", f"{CORE.DEFAULT_CEILING_USD:g} US dollars",
                 "cannot be told apart", f"limit of {CORE.DEFAULT_MAX_OUTPUT_TOKENS:,} output tokens", "one input token for every byte",
                 "long-context rate", "every model measured on the same smaller set of cases and repeats",
                 "So does an answer that comes back without token counts", "is not a wrong answer", "`failed_calls`", "`not_measured`",
                 "or would overlap had the failed calls been answered"):
        assert rule in GUIDE, rule
    for grader in CORE.GRADERS:
        assert f"`{grader}`" in GUIDE, grader
    assert "judge" not in GUIDE.lower() or "no model judges" in GUIDE.lower()


def test_the_skill_routes_to_the_test_set_guide_and_forbids_any_other_route_to_a_model() -> None:
    skill = (BMA / "SKILL.md").read_text(encoding="utf-8")
    checks = skill[skill.index("## Checks"):]
    for rule in ("`references/checks/test-set.md`", "`scripts/checks-core.py`", "refuses any run without that approval",
                 "Do not call a model for those two checks by any other route", "are not in this release"):
        assert rule in checks, rule
    manifest = json.loads((BMA / "references/phase-load-manifest.json").read_text(encoding="utf-8"))
    assert manifest["routes"]["check: test set"] == {"orchestrator": "SKILL.md", "files": ["references/checks/test-set.md"]}
