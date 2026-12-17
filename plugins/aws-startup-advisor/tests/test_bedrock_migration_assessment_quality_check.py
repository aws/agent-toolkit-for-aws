"""bedrock-migration-assessment quality check: a cheaper candidate against the baseline, judged offline with a fake client."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
GUIDE = (BMA / "references/checks/quality-check.md").read_text(encoding="utf-8")


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


QC = _module("bma_quality_check", "quality-check.py")
CORE = QC.core
BASE, CAND = "us.anthropic.base", "us.anthropic.cand"
PRICING = {"models": {"anthropic.base": {"rates": {"us": {"input": 2.0, "output": 20.0}}},
                      "anthropic.cand": {"rates": {"us": {"input": 1.0, "output": 10.0}}}}}


def _case(cid: str, grader: dict) -> dict:
    return {"id": cid, "workload_id": "w", "origin": "generated", "request": {"messages": [{"role": "user", "content": "hi"}]}, "grader": grader}


def _set(*cases: dict) -> dict:
    return CORE.approve({"schema_version": "1.0", "cases": list(cases)}, "Dana")


def _sample(model_id: str, case_id: str, repeat: int, passed, text: str = "", cost: float = 0.001, error: bool = False) -> dict:
    if error:
        return {"model_id": model_id, "case_id": case_id, "repeat": repeat, "passed": None, "scored_case": True,
                "error": {"kind": "throttled", "message": "slow"}, "cost_usd": cost}
    return {"model_id": model_id, "case_id": case_id, "repeat": repeat, "passed": passed, "text": text,
            "input_tokens": 3, "output_tokens": 2, "cost_usd": cost, "latency_ms": 10}


def _result(samples: list[dict], model_ids=(BASE, CAND)) -> dict:
    return {"plan": {"repeats": 1, "cases": 1, "ceiling_usd": 5.0, "upper_cost_usd": 0.1}, "model_ids": list(model_ids),
            "samples": samples, "not_run": [], "spent_usd": round(sum(s["cost_usd"] for s in samples), 6)}


def _target(out: dict, model_id: str = CAND) -> dict:
    return next(t for t in out["targets"] if t["model_id"] == model_id)


def _code(fn, *args, **kwargs) -> str:
    with pytest.raises(CORE.CheckInputError) as err:
        fn(*args, **kwargs)
    assert err.value.detail
    return err.value.code


# --------------------------------------------------------------------------- the comparison
def _scored(cases: int = 30) -> dict:
    return _set(*[_case(f"c{i}", {"type": "contains", "value": "OK"}) for i in range(cases)])


def test_a_candidate_that_passes_as_often_and_costs_less_is_as_good_or_better() -> None:
    ts = _scored(30)
    samples = [_sample(m, f"c{i}", 1, True, "OK", cost=(0.01 if m == BASE else 0.004)) for m in (BASE, CAND) for i in range(30)]
    out = QC.compare(_result(samples), ts, BASE, [])
    target = _target(out)
    # identical pass rates -> intervals overlap -> cannot tell apart, but the cheaper cost is recorded
    assert target["status"] == "cannot_tell_apart" and target["cheaper"] is True and target["cheaper_by_usd"] > 0
    assert out["inputs"]["baseline_model"] == BASE


def test_a_clearly_worse_candidate_is_worse() -> None:
    ts = _scored(30)
    samples = [_sample(BASE, f"c{i}", 1, True, "OK", cost=0.01) for i in range(30)]
    samples += [_sample(CAND, f"c{i}", 1, i < 6, "OK" if i < 6 else "no", cost=0.004) for i in range(30)]  # ~20% vs 100%
    out = QC.compare(_result(samples), ts, BASE, [])
    assert _target(out)["status"] == "worse" and out["status"] == "worse"


def test_a_clearly_better_candidate_is_as_good_or_better() -> None:
    ts = _scored(30)
    samples = [_sample(BASE, f"c{i}", 1, i < 6, "OK" if i < 6 else "no", cost=0.01) for i in range(30)]  # ~20%
    samples += [_sample(CAND, f"c{i}", 1, True, "OK", cost=0.004) for i in range(30)]  # 100%
    out = QC.compare(_result(samples), ts, BASE, [])
    assert _target(out)["status"] == "as_good_or_better"


def test_a_side_by_side_case_has_no_pass_rate_and_shows_both_answers() -> None:
    ts = _set(_case("c1", {"type": "none"}))
    samples = [_sample(BASE, "c1", 1, None, "baseline says this", cost=0.01), _sample(CAND, "c1", 1, None, "candidate says that", cost=0.004)]
    out = QC.compare(_result(samples), ts, BASE, [])
    target = _target(out)
    assert target["status"] == "not_measured" and target["pass_rate"] is None
    assert target["side_by_side"] == [{"case_id": "c1", "baseline_text": "baseline says this", "candidate_text": "candidate says that"}]


def test_a_failed_call_is_not_a_pass_and_is_counted() -> None:
    ts = _scored(2)
    samples = [_sample(BASE, "c0", 1, True, "OK"), _sample(BASE, "c1", 1, True, "OK"),
               _sample(CAND, "c0", 1, True, "OK"), _sample(CAND, "c1", 1, None, error=True)]
    out = QC.compare(_result(samples), ts, BASE, [])
    assert _target(out)["failed_calls"] == 1 and _target(out)["scored_samples"] == 1


def test_the_cost_leaves_out_the_ceiling_charge_of_a_failed_call_and_says_the_comparison_is_not_like_for_like() -> None:
    ts = _scored(2)
    samples = [_sample(BASE, "c0", 1, True, "OK", cost=0.01), _sample(BASE, "c1", 1, True, "OK", cost=0.01),
               _sample(CAND, "c0", 1, True, "OK", cost=0.004), _sample(CAND, "c1", 1, None, cost=0.5, error=True)]  # 0.5 is the ceiling charge
    target = _target(QC.compare(_result(samples), ts, BASE, []))
    assert target["cost_usd"] == 0.004 and target["baseline_cost_usd"] == 0.02 and target["cost_comparable"] is False
    assert target["cheaper"] is None and target["cheaper_by_usd"] is None


def test_an_answer_without_token_counts_is_also_left_out_of_the_cost() -> None:
    ts = _scored(2)
    missing = {**_sample(CAND, "c1", 1, True, "OK", cost=0.9), "usage_missing": True}
    samples = [_sample(BASE, "c0", 1, True, "OK", cost=0.01), _sample(BASE, "c1", 1, True, "OK", cost=0.01), _sample(CAND, "c0", 1, True, "OK", cost=0.004), missing]
    target = _target(QC.compare(_result(samples), ts, BASE, []))
    assert target["cost_usd"] == 0.004 and target["cost_comparable"] is False and target["cheaper"] is None


def test_when_every_call_was_answered_the_cost_is_measured_and_the_comparison_stands() -> None:
    ts = _scored(2)
    samples = [_sample(m, f"c{i}", 1, True, "OK", cost=(0.01 if m == BASE else 0.004)) for m in (BASE, CAND) for i in range(2)]
    out = QC.compare(_result(samples), ts, BASE, [])
    target = _target(out)
    assert (target["cost_usd"], target["cost_comparable"], target["cheaper"], target["cheaper_by_usd"]) == (0.008, True, True, 0.012)
    assert out["inputs"]["baseline_cost_usd"] == 0.02


def test_the_result_conforms_to_the_shared_check_format() -> None:
    ts = _scored(2)
    samples = [_sample(m, f"c{i}", 1, True, "OK") for m in (BASE, CAND) for i in range(2)]
    out = QC.compare(_result(samples), ts, BASE, [])
    assert CORE.check_result(out) == {"ok": True, "check": "quality", "status": out["status"], "targets": 1}


REFUSED = "us.anthropic.refused"


def test_a_refused_candidate_is_named_not_measured_with_its_reason_not_left_out() -> None:
    """A partial refusal: the baseline and one candidate are usable and measured; the other candidate was refused
    before any call. It must still get a target, not be silently dropped."""
    ts = _scored(2)
    samples = [_sample(m, f"c{i}", 1, True, "OK") for m in (BASE, CAND) for i in range(2)]
    result = _result(samples)
    result["plan"]["refused"] = [{"model_id": REFUSED, "usable": False, "refused_because": "no price in bedrock-pricing.json for this model, so the spend ceiling cannot be enforced"}]
    out = QC.compare(result, ts, BASE, [])
    assert {t["model_id"] for t in out["targets"]} == {CAND, REFUSED}
    assert _target(out, REFUSED) == {"model_id": REFUSED, "status": "not_measured",
                                     "refused_because": result["plan"]["refused"][0]["refused_because"]}
    assert out["status"] == "not_measured"  # the refused candidate is the most serious target


def test_a_refused_baseline_in_the_plans_refused_list_is_not_duplicated_as_a_target() -> None:
    # require_usable_baseline refuses before any call, so a refused baseline never reaches compare() in practice;
    # compare() still must not turn it into a target of itself if it ever appears in plan["refused"].
    ts = _scored(2)
    samples = [_sample(m, f"c{i}", 1, True, "OK") for m in (BASE, CAND) for i in range(2)]
    result = _result(samples)
    result["plan"]["refused"] = [{"model_id": BASE, "usable": False, "refused_because": "irrelevant"}]
    out = QC.compare(result, ts, BASE, [])
    assert {t["model_id"] for t in out["targets"]} == {CAND}


# --------------------------------------------------------------------------- the command line
def _write(tmp_path: Path, scored: bool = True) -> None:
    design = {"ai_architecture": {"bedrock_models": [
        {"aws_model_id": BASE, "required_client_api": "converse", "source_model_id": "s"},
        {"aws_model_id": CAND, "required_client_api": "converse", "source_model_id": "s"}]}}
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    (tmp_path / "checks").mkdir()
    grader = {"type": "contains", "value": "OK"} if scored else {"type": "none"}
    (tmp_path / "checks" / "test-set.json").write_text(json.dumps(_set(_case("c1", grader))))


def _patch_pricing(monkeypatch) -> None:
    real = CORE.candidates
    monkeypatch.setattr(CORE, "candidates", lambda ids, *a, **k: real(ids, excluded={}, pricing=PRICING))


def test_cli_plan_names_the_baseline_and_the_default_candidates_from_the_design(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    assert QC.main(["plan", str(tmp_path), "--baseline", f"{BASE}=converse"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["baseline_model"] == BASE and out["candidate_models"] == [CAND]
    assert [(c["model_id"], c["calls"]) for c in out["candidates"]] == [(BASE, out["cases"] * out["repeats"]), (CAND, out["cases"] * out["repeats"])]  # per-model rows are kept


def test_cli_run_calls_the_client_and_writes_the_result(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    client = lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 10}
    monkeypatch.setattr(QC.client_mod, "make_client", lambda region, apis, transport=None, single_attempt=True: client)
    out_path = tmp_path / "checks" / "quality-result.json"
    assert QC.main(["run", str(tmp_path), "--baseline", f"{BASE}=converse", "--region", "us-east-1", "--out", str(out_path)]) == 0
    printed = json.loads(capsys.readouterr().out)
    assert printed["check"] == "quality" and json.loads(out_path.read_text()) == printed


def test_cli_run_refuses_a_bad_region_before_calling(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    called = []
    monkeypatch.setattr(QC.client_mod, "make_client", lambda *a, **k: (lambda *x: called.append(1)))
    assert QC.main(["run", str(tmp_path), "--baseline", f"{BASE}=converse", "--region", "US_EAST"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "region_invalid" and called == []


def test_cli_plan_and_run_refuse_a_baseline_that_cannot_be_priced_before_any_call(tmp_path: Path, monkeypatch, capsys) -> None:
    unpriced = "us.anthropic.claude-opus-5-5"
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    built = []
    monkeypatch.setattr(QC.client_mod, "make_client", lambda *a, **k: built.append(1))
    for command in ("plan", "run"):
        args = [command, str(tmp_path), "--baseline", f"{unpriced}=converse", "--candidate", f"{CAND}=converse", "--region", "us-east-1"]
        assert QC.main(args) == 1
        out = json.loads(capsys.readouterr().out)
        assert out["error"] == "baseline_refused" and unpriced in out["detail"] and "no price" in out["detail"]
    assert built == []


def test_cli_plan_and_run_refuse_when_every_candidate_is_refused_before_any_call(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    built = []
    monkeypatch.setattr(QC.client_mod, "make_client", lambda *a, **k: built.append(1))
    unpriced = "us.anthropic.claude-opus-5-5"
    for command in ("plan", "run"):
        assert QC.main([command, str(tmp_path), "--baseline", f"{BASE}=converse", "--candidate", f"{unpriced}=converse", "--region", "us-east-1"]) == 1
        out = json.loads(capsys.readouterr().out)
        assert out["error"] == "no_usable_candidate" and unpriced in out["detail"] and "no price" in out["detail"]
    assert built == []
    # one usable candidate beside a refused one still runs, and the refused one is named in the plan
    assert QC.main(["plan", str(tmp_path), "--baseline", f"{BASE}=converse", "--candidate", f"{unpriced}=converse", "--candidate", f"{CAND}=converse"]) == 0
    assert [r["model_id"] for r in json.loads(capsys.readouterr().out)["refused"]] == [unpriced]


def test_cli_run_still_measures_the_usable_candidate_and_names_the_refused_one_in_the_result(tmp_path: Path, monkeypatch, capsys) -> None:
    """Round trip: a baseline, one usable candidate and one refused candidate. The refused one must show up in the
    written result's targets, with its refused_because, not only in the plan's refused list."""
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    unpriced = "us.anthropic.claude-opus-5-5"
    client = lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 10}
    monkeypatch.setattr(QC.client_mod, "make_client", lambda region, apis, transport=None, single_attempt=True: client)
    args = ["run", str(tmp_path), "--baseline", f"{BASE}=converse", "--candidate", f"{unpriced}=converse",
            "--candidate", f"{CAND}=converse", "--region", "us-east-1"]
    assert QC.main(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert {t["model_id"] for t in out["targets"]} == {unpriced, CAND}
    refused = _target(out, unpriced)
    assert refused["status"] == "not_measured" and "no price" in refused["refused_because"]
    assert _target(out, CAND)["status"] != "not_measured"


def test_cli_plan_skips_an_embedding_row_and_names_it(tmp_path: Path, monkeypatch, capsys) -> None:
    _write(tmp_path)
    design = json.loads((tmp_path / "aws-design-ai.json").read_text())
    design["ai_architecture"]["bedrock_models"].append({"aws_model_id": "amazon.titan-embed-text-v2:0", "required_client_api": "invoke", "migration_path": "direct"})
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    _patch_pricing(monkeypatch)
    assert QC.main(["plan", str(tmp_path), "--baseline", f"{BASE}=converse"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["candidate_models"] == [CAND] and [(r["model_id"], r["api"]) for r in out["skipped_rows"]] == [("amazon.titan-embed-text-v2:0", "invoke")]


def test_cli_a_bad_baseline_prints_the_json_error_instead_of_a_traceback(tmp_path: Path, capsys) -> None:
    assert QC.main(["plan", str(tmp_path), "--baseline", f"{BASE}=invoke"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "target_invalid"


def test_cli_the_client_is_built_so_the_sdk_may_retry_a_throttled_call(tmp_path: Path, monkeypatch) -> None:
    _write(tmp_path)
    _patch_pricing(monkeypatch)
    seen = []
    monkeypatch.setattr(QC.client_mod, "make_client", lambda region, apis, transport=None, single_attempt=True: seen.append(single_attempt) or
                        (lambda model_id, request: {"text": "OK", "input_tokens": 3, "output_tokens": 2, "latency_ms": 10}))
    assert QC.main(["run", str(tmp_path), "--baseline", f"{BASE}=converse", "--region", "us-east-1"]) == 0
    assert seen == [False]


def test_cli_a_run_with_no_candidate_and_no_design_is_refused(tmp_path: Path, monkeypatch, capsys) -> None:
    (tmp_path / "checks").mkdir()
    (tmp_path / "checks" / "test-set.json").write_text(json.dumps(_set(_case("c1", {"type": "none"}))))
    assert QC.main(["plan", str(tmp_path), "--baseline", f"{BASE}=converse"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] in ("design_not_found", "design_unreadable")


# --------------------------------------------------------------------------- the guide and the skill
def test_the_guide_names_every_status_and_the_consent_step() -> None:
    assert set(re.findall(r"^\| `([a-z_]+)` \|", GUIDE, flags=re.M)) == set(QC.STATUSES)
    for rule in ("Tell the user both numbers and wait for a yes", "the application's own prompts", "[the test set guide](test-set.md)",
                 "`bedrock-model-access-for-startups`", f"{CORE.DEFAULT_CEILING_USD:g} US dollars", "told apart",
                 "'boto3>=1.35,<2'", "'aws-bedrock-token-generator>=1,<2'", "This check does not tune prompts"):
        assert rule in GUIDE, rule


def test_the_skill_routes_to_the_quality_check() -> None:
    skill = (BMA / "SKILL.md").read_text(encoding="utf-8")
    checks = skill[skill.index("## Checks"):]
    assert "`references/checks/quality-check.md`" in checks
    manifest = json.loads((BMA / "references/phase-load-manifest.json").read_text(encoding="utf-8"))
    assert manifest["routes"]["check: quality"] == {"orchestrator": "SKILL.md", "files": ["references/checks/quality-check.md"]}
