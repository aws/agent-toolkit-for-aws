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
    tokens_in = -(-len("Reply with OK" + "[]" + "{}") // CORE.CHARS_PER_TOKEN)
    upper_a = ((tokens_in * 1.0 + 100 * 4.0) + (tokens_in * 1.0 + 1000 * 4.0)) / 1_000_000 * 2
    assert planned["calls"] == 8 and [c["calls"] for c in planned["candidates"]] == [4, 4]
    assert planned["candidates"][0]["upper_cost_usd"] == round(upper_a, 4)
    assert planned["candidates"][1]["upper_cost_usd"] == round(upper_a * 10, 4)  # model-b costs ten times model-a
    assert planned["upper_cost_usd"] == round(sum(c["upper_cost_usd"] for c in planned["candidates"]), 4) and planned["within_ceiling"] is True
    assert CORE.plan(_set(*cases), _cands(A, B), 2, 0.01)["within_ceiling"] is False


@pytest.mark.parametrize(("repeats", "ceiling", "code"), [(0, 1.0, "repeats_invalid"), (21, 1.0, "repeats_invalid"), (2.5, 1.0, "repeats_invalid"),
                                                          (True, 1.0, "repeats_invalid"), (3, 0, "ceiling_invalid"), (3, -1, "ceiling_invalid"),
                                                          (3, "5", "ceiling_invalid")])
def test_plan_refuses_bad_repeats_and_ceilings(repeats, ceiling, code) -> None:
    assert _code(CORE.plan, _set(), _cands(), repeats, ceiling) == code


def test_the_run_stops_before_the_call_that_could_pass_the_ceiling() -> None:
    calls: list = []
    case = _case(max_output_tokens=250_000)  # one call can cost up to about 1 USD on model-a
    upper = CORE._call_cost_upper(case, (1.0, 4.0))
    result = CORE.run(_set(case), _cands(A), _client(tokens=(0, 250_000), calls=calls), repeats=5, ceiling_usd=upper * 2.5)
    assert len(calls) == 2 and len(result["samples"]) == 2 and result["spent_usd"] <= upper * 2.5
    assert [n["repeat"] for n in result["not_run"]] == [3, 4, 5] and {n["reason"] for n in result["not_run"]} == {"spend ceiling reached"}
    assert CORE.run(_set(case), _cands(A), _client(calls=[]), repeats=1, ceiling_usd=upper / 2)["samples"] == []


def test_a_failed_call_is_a_failed_sample_that_still_counts_toward_the_ceiling() -> None:
    def client(model_id: str, request: dict) -> dict:
        raise CORE.CheckCallError("throttled", "Too many requests")
    result = CORE.run(_set(_case(), _case("side", {"type": "none"})), _cands(A), client, repeats=1)
    scored, side = result["samples"]
    assert scored["passed"] is False and scored["error"] == {"kind": "throttled", "message": "Too many requests"} and "text" not in scored
    assert side["passed"] is None and "error" in side
    assert result["spent_usd"] == pytest.approx(sum(CORE._call_cost_upper(c, (1.0, 4.0)) for c in (_case(), _case("side"))))
    target = CORE.summarize(result["samples"])[0]
    assert (target["failed_calls"], target["passes"], target["pass_rate"]) == (2, 0, 0.0)


def test_whatever_a_client_raises_is_a_failed_call_and_the_run_goes_on() -> None:
    seen: list = []

    def client(model_id: str, request: dict) -> dict:
        seen.append(model_id)
        if len(seen) == 1:
            raise RuntimeError("connection reset")
        return {"text": "OK", "input_tokens": 1, "output_tokens": 1, "latency_ms": 5}
    first, second = CORE.run(_set(), _cands(A), client, repeats=2)["samples"]
    assert first["passed"] is False and first["error"] == {"kind": "client_error", "message": "RuntimeError: connection reset"}
    assert second["passed"] is True and "error" not in second


@pytest.mark.parametrize("output", [None, "text", ["x"], {"text": None, "input_tokens": "many", "output_tokens": -3, "latency_ms": "fast"}])
def test_a_malformed_client_answer_never_crashes_or_passes(output) -> None:
    result = CORE.run(_set(), _cands(A), lambda model_id, request: output, repeats=1)
    sample = result["samples"][0]
    assert sample["passed"] is False
    if isinstance(output, dict):
        assert (sample["input_tokens"], sample["output_tokens"], sample["latency_ms"], sample["cost_usd"]) == (0, 0, None, 0.0)
    else:
        assert sample["error"]["kind"] == "bad_client_output"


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
                 "cannot be told apart"):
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
