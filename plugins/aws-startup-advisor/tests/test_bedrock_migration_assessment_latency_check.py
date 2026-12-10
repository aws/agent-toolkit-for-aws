"""bedrock-migration-assessment latency check: response time per target at a percentile, judged offline with a fake client."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
import types
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
GUIDE = (BMA / "references/checks/latency-check.md").read_text(encoding="utf-8")


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


LC = _module("bma_latency_check", "latency-check.py")
CORE = LC.core
A, B = "us.anthropic.model-a", "us.anthropic.model-b"
PRICING = {"models": {m: {"rates": {"us": {"input": 1.0, "output": 10.0}}} for m in ("anthropic.model-a", "anthropic.model-b")}}


def _case(cid: str = "c1", grader: dict | None = None) -> dict:
    return {"id": cid, "workload_id": "w", "origin": "generated", "request": {"messages": [{"role": "user", "content": "hi"}]},
            "grader": grader or {"type": "contains", "value": "OK"}}


def _set(*cases: dict) -> dict:
    return CORE.approve({"schema_version": "1.0", "cases": list(cases) or [_case()]}, "Dana")


def _samples(model_latencies: dict[str, list[float]]) -> dict:
    """A checks-core.run result: each model gets one sample per latency, all answered, all passing."""
    samples = []
    for model_id, latencies in model_latencies.items():
        for i, ms in enumerate(latencies):
            samples.append({"model_id": model_id, "case_id": f"c{i}", "repeat": 1, "passed": True, "text": "OK",
                            "input_tokens": 3, "output_tokens": 2, "cost_usd": 0.0, "latency_ms": ms})
    return {"plan": {"repeats": 1, "cases": 1, "ceiling_usd": 5.0, "upper_cost_usd": 0.01}, "model_ids": list(model_latencies),
            "samples": samples, "not_run": [], "spent_usd": 0.0}


def _code(fn, *args, **kwargs) -> str:
    with pytest.raises(CORE.CheckInputError) as err:
        fn(*args, **kwargs)
    assert err.value.detail
    return err.value.code


# --------------------------------------------------------------------------- budgets
def test_an_overall_budget_applies_to_every_model_and_a_pair_overrides_one() -> None:
    assert LC.budgets_from_args(["1500"], [A, B]) == {A: 1500, B: 1500}
    assert LC.budgets_from_args([f"{A}=900", "1500"], [A, B]) == {A: 900, B: 1500}


def test_a_non_positive_or_non_numeric_budget_is_refused() -> None:
    assert _code(LC.budgets_from_args, ["0"], [A]) == "budget_invalid"
    assert _code(LC.budgets_from_args, ["fast"], [A]) == "budget_invalid"
    assert _code(LC.budgets_from_args, [f"{A}=-5"], [A]) == "budget_invalid"


# --------------------------------------------------------------------------- the verdict
def test_p50_within_and_over_a_budget() -> None:
    # p50 of two samples is the nearest rank: the lower of the two.
    result = _samples({A: [100.0, 120.0], B: [1100.0, 1200.0]})
    out = LC.summarize(result, 0.5, {A: 1000, B: 1000}, [])
    by = {t["model_id"]: t for t in out["targets"]}
    assert by[A]["status"] == "within_budget" and by[A]["measured_ms"] == 100.0 and by[A]["percentile"] == "p50"
    assert by[B]["status"] == "over_budget" and by[B]["measured_ms"] == 1100.0 and by[B]["budget_ms"] == 1000
    assert out["status"] == "over_budget"  # the most serious target


def test_without_a_budget_a_measured_model_is_no_budget_set() -> None:
    out = LC.summarize(_samples({A: [100.0, 120.0]}), 0.5, {}, [])
    assert out["targets"][0]["status"] == "no_budget_set" and "budget_ms" not in out["targets"][0]
    assert out["status"] == "no_budget_set"


def test_too_few_samples_for_the_percentile_is_not_measured() -> None:
    # p95 needs at least 20 samples (1 / (1 - 0.95)); two cannot measure it.
    out = LC.summarize(_samples({A: [100.0, 120.0]}), 0.95, {A: 1000}, [])
    assert out["targets"][0]["status"] == "not_measured" and out["targets"][0]["measured_ms"] is None
    assert out["targets"][0]["latency_ms"]["p50"] == 100.0  # lower percentiles still reported


def test_a_model_with_no_answered_call_is_not_measured() -> None:
    result = _samples({A: [100.0]})
    result["samples"][0]["latency_ms"] = None  # the one call had no timing
    out = LC.summarize(result, 0.5, {A: 1000}, [])
    assert out["targets"][0]["status"] == "not_measured"


def test_the_result_conforms_to_the_shared_check_format() -> None:
    out = LC.summarize(_samples({A: [100.0, 120.0]}), 0.5, {A: 1000}, [])
    assert CORE.check_result(out) == {"ok": True, "check": "latency", "status": out["status"], "targets": 1}


def test_a_refused_target_is_named_not_measured_with_its_reason_not_left_out() -> None:
    """A partial refusal: one target is usable and measured; another was refused before any call. It must still get
    a target, not be silently dropped."""
    result = _samples({A: [100.0, 120.0]})
    result["plan"]["refused"] = [{"model_id": B, "usable": False, "refused_because": "no price in bedrock-pricing.json for this model, so the spend ceiling cannot be enforced"}]
    out = LC.summarize(result, 0.5, {A: 1000}, [])
    by = {t["model_id"]: t for t in out["targets"]}
    assert by[B] == {"model_id": B, "status": "not_measured", "percentile": "p50",
                     "refused_because": result["plan"]["refused"][0]["refused_because"]}
    assert by[A]["status"] == "within_budget"


# --------------------------------------------------------------------------- the command line
def _write_design(tmp_path: Path) -> None:
    design = {"ai_architecture": {"bedrock_models": [{"aws_model_id": A, "required_client_api": "converse", "source_model_id": "s"}]}}
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    (tmp_path / "checks").mkdir()
    (tmp_path / "checks" / "test-set.json").write_text(json.dumps(_set()))


def _patch_pricing(monkeypatch) -> None:
    real = CORE.candidates
    monkeypatch.setattr(CORE, "candidates", lambda ids, *a, **k: real(ids, excluded={}, pricing=PRICING))


def test_cli_plan_reads_the_design_and_the_test_set(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    _patch_pricing(monkeypatch)
    assert LC.main(["plan", str(tmp_path), "--percentile", "0.5"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True and out["percentile"] == "p50" and out["candidates"][0]["model_id"] == A


def _run_main(monkeypatch, tmp_path: Path, *extra: str, client=None) -> int:
    _patch_pricing(monkeypatch)
    monkeypatch.setattr(LC.client_mod, "make_client", lambda region, apis, transport=None, single_attempt=True: client)
    return LC.main(["run", str(tmp_path), "--region", "us-east-1", "--percentile", "0.5", *extra])


def test_cli_run_calls_the_client_and_writes_the_result(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    out_path = tmp_path / "checks" / "latency-result.json"
    client = lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 120}
    assert _run_main(monkeypatch, tmp_path, "--out", str(out_path), client=client) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["check"] == "latency" and json.loads(out_path.read_text()) == printed


def test_cli_run_refuses_a_bad_region_before_calling(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    _patch_pricing(monkeypatch)
    called = []
    monkeypatch.setattr(LC.client_mod, "make_client", lambda *a, **k: (lambda *x: called.append(1)))
    assert LC.main(["run", str(tmp_path), "--region", "US_EAST", "--percentile", "0.5"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "region_invalid" and called == []


def test_cli_run_reports_missing_dependencies_with_the_uv_command(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    _patch_pricing(monkeypatch)

    def boom(region, apis, transport=None, single_attempt=True):
        raise ImportError("No module named 'boto3'")
    monkeypatch.setattr(LC.client_mod, "make_client", boom)
    assert LC.main(["run", str(tmp_path), "--region", "us-east-1", "--percentile", "0.5"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "dependencies_missing" and "uv run" in out["detail"]


def _write_text_set(tmp_path: Path, cases: int, **request) -> None:
    ts = _set(*[{**_case(f"c{i}"), "request": {"messages": [{"role": "user", "content": "hi"}], **request}} for i in range(cases)])
    (tmp_path / "checks" / "test-set.json").write_text(json.dumps(ts))


def test_cli_plan_skips_an_embedding_row_names_it_and_still_plans_the_text_row(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    design = json.loads((tmp_path / "aws-design-ai.json").read_text())
    design["ai_architecture"]["bedrock_models"].append({"aws_model_id": "amazon.titan-embed-text-v2:0", "required_client_api": "invoke", "migration_path": "direct"})
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    _patch_pricing(monkeypatch)
    assert LC.main(["plan", str(tmp_path), "--percentile", "0.5"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert [c["model_id"] for c in out["candidates"]] == [A]
    assert [(r["model_id"], r["api"]) for r in out["skipped_rows"]] == [("amazon.titan-embed-text-v2:0", "invoke")]
    client = lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 120}
    assert _run_main(monkeypatch, tmp_path, client=client) == 0
    assert any("amazon.titan-embed-text-v2:0 on invoke" in n for n in json.loads(capsys.readouterr().out)["notes"])


def test_cli_run_still_measures_the_usable_target_and_names_the_refused_one_in_the_result(tmp_path: Path, monkeypatch, capsys) -> None:
    """Round trip: one usable target and one refused target. The refused one must show up in the written result's
    targets, with its refused_because, not only in the plan's refused list."""
    _write_design(tmp_path)
    unpriced = "us.anthropic.claude-opus-5-5"
    design = json.loads((tmp_path / "aws-design-ai.json").read_text())
    design["ai_architecture"]["bedrock_models"].append({"aws_model_id": unpriced, "required_client_api": "converse", "source_model_id": "s2"})
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    client = lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 120}
    assert _run_main(monkeypatch, tmp_path, client=client) == 0
    out = json.loads(capsys.readouterr().out)
    by = {t["model_id"]: t for t in out["targets"]}
    assert set(by) == {A, unpriced}
    assert by[unpriced]["status"] == "not_measured" and "no price" in by[unpriced]["refused_because"]
    assert by[A]["status"] != "not_measured"


def test_cli_a_bad_target_prints_the_json_error_instead_of_a_traceback(tmp_path: Path, capsys) -> None:
    for bad, code in ((f"{A}=invoke", "target_invalid"), (f"{A}", "target_invalid")):
        assert LC.main(["plan", str(tmp_path), "--target", bad]) == 1
        out = json.loads(capsys.readouterr().out)
        assert out["error"] == code and out["detail"]


def test_a_throttled_call_keeps_its_kind_in_the_run_result() -> None:
    def transport(api, model_id, body, stream):
        raise LC.client_mod.TransportError(429, "slow down", "throttled")
    client = LC.client_mod.make_client("us-east-1", {A: "converse"}, transport=transport)
    cands = CORE.candidates([A], excluded={}, pricing=PRICING)
    result = CORE.run(_set(), cands, client, repeats=1)
    assert [s["error"]["kind"] for s in result["samples"]] == ["throttled"]


@pytest.mark.parametrize("bad", ["95", "0", "1", "-0.5"])
def test_a_percentile_that_is_not_between_0_and_1_is_refused_in_plan_not_printed_as_p9500(bad, tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    _patch_pricing(monkeypatch)
    assert LC.main(["plan", str(tmp_path), "--percentile", bad]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "percentile_invalid" and "p9500" not in json.dumps(out)


def test_the_plan_says_when_the_calls_cannot_measure_the_percentile_and_run_refuses_before_any_call(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    _write_text_set(tmp_path, 5)  # 5 cases x 3 repeats = 15 calls; p95 needs 20
    _patch_pricing(monkeypatch)
    assert LC.main(["plan", str(tmp_path)]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert (plan["calls_per_model"], plan["calls_needed"], plan["percentile_reachable"], plan["repeats_needed"]) == (15, 20, False, 4)
    built = []
    monkeypatch.setattr(LC.client_mod, "make_client", lambda *a, **k: built.append(1))
    assert LC.main(["run", str(tmp_path), "--region", "us-east-1"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "too_few_calls_for_percentile" and "--repeats 4" in out["detail"] and "--percentile 0.5" in out["detail"] and built == []
    assert LC.main(["plan", str(tmp_path), "--repeats", "4"]) == 0
    assert json.loads(capsys.readouterr().out)["percentile_reachable"] is True


def test_the_plan_refuses_a_case_whose_tool_cannot_be_sent_to_a_target_naming_the_case(tmp_path: Path, monkeypatch, capsys) -> None:
    _write_design(tmp_path)
    _write_text_set(tmp_path, 1, tools=[{"type": "web_search"}])
    _patch_pricing(monkeypatch)
    assert LC.main(["plan", str(tmp_path), "--percentile", "0.5"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "request_shape_unsupported" and f"case c0 on {A} (converse)" in out["detail"]


def test_the_client_is_built_with_single_attempt_converse_calls(tmp_path: Path, monkeypatch) -> None:
    _write_design(tmp_path)
    _patch_pricing(monkeypatch)
    seen = []
    monkeypatch.setattr(LC.client_mod, "make_client", lambda region, apis, transport=None, single_attempt=True: seen.append(single_attempt) or
                        (lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 5}))
    assert LC.main(["run", str(tmp_path), "--region", "us-east-1", "--percentile", "0.5"]) == 0
    assert seen == [True]


# --------------------------------------------------------------------------- the guide and the skill
def test_the_guide_names_every_status_and_the_consent_step() -> None:
    assert set(re.findall(r"^\| `([a-z_]+)` \|", GUIDE, flags=re.M)) == set(LC.STATUSES)
    for rule in ("Tell the user both numbers and wait for a yes", "the application's own prompts", "[the test set guide](test-set.md)",
                 "`bedrock-model-access-for-startups`", f"{CORE.DEFAULT_CEILING_USD:g} US dollars",
                 "'boto3>=1.35,<2'", "'aws-bedrock-token-generator>=1,<2'"):
        assert rule in GUIDE, rule


def test_the_skill_routes_to_the_latency_check() -> None:
    skill = (BMA / "SKILL.md").read_text(encoding="utf-8")
    checks = skill[skill.index("## Checks"):]
    assert "`references/checks/latency-check.md`" in checks
    manifest = json.loads((BMA / "references/phase-load-manifest.json").read_text(encoding="utf-8"))
    assert manifest["routes"]["check: latency"] == {"orchestrator": "SKILL.md", "files": ["references/checks/latency-check.md"]}
