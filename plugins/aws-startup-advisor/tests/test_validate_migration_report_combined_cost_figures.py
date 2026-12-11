"""The shared report validator must hold the AI cost row and the combined AWS total
of a combined (infrastructure + AI) report to the two estimate files.

Before this check the validator only required `<section id="exec-tco">`; the model
computed the total and a wrong AI row or a wrong sum passed REPORT_OK. The rule
(`report-decision-core.md` § exec-tco, "Combined-run cost anchors"):

- the AI / ML row's AWS figure carries `data-cost-key="ai_monthly_bedrock"` and equals
  `estimation-ai.json` `cost_comparison.projected_bedrock_monthly` when that is a number;
  when it is null (a range, or an unavailable price) the cell carries no anchor;
- the Combined row's AWS cell always carries `data-cost-key="combined_aws_monthly"`; it
  renders infrastructure Balanced + the AI figure when both are numbers and no dollar
  amount ("Not comparable") when either is not.

These tests cover the point, range, unavailable and "Not comparable" cases, the
tolerance boundary, wrong-typed and missing fields, the runs the check does not apply
to, both report modes, and that every key the validator requires is one the
instructions tell the model to write.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script paths
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "scripts" / "validate-migration-report.py"
FIXTURES = PLUGIN_ROOT / "fixtures"
COMBINED_GOLDEN = FIXTURES / "heroku-ai-combined" / "after-generate"
DECISION_GOLDEN = FIXTURES / "heroku-decision-gate" / "after-decide-complete"
CORE = PLUGIN_ROOT / "skills" / "shared" / "report" / "report-decision-core.md"

AI_ANCHOR = 'data-cost-key="ai_monthly_bedrock"'
TOTAL_ANCHOR = 'data-cost-key="combined_aws_monthly"'


def _load():
    spec = importlib.util.spec_from_file_location("validate_migration_report", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


VALIDATOR = _load()

INFRA = {"projected_costs": {"aws_monthly_balanced": 210.0}}
AI_POINT = {"cost_comparison": {"projected_bedrock_monthly": 19.8}}
AI_RANGE = {
    "cost_comparison": {"projected_bedrock_monthly": None},
    "roi_analysis": {"projected_bedrock_monthly_range": {"low": 120.0, "high": 480.0}},
}
AI_UNAVAILABLE = {
    "cost_comparison": {"projected_bedrock_monthly": None},
    "roi_analysis": {"projected_bedrock_monthly_range": {"low": None, "high": None}},
}


def _tco(ai_cell: str, total_cell: str) -> str:
    return (
        '<section id="exec-tco"><h2>Estimated AWS Monthly Run Rate</h2><table><tbody>'
        "<tr><td>Infrastructure</td><td>Est. $210/mo</td></tr>"
        f"<tr><td>AI / ML</td>{ai_cell}</tr>"
        f"<tr><td>Combined</td>{total_cell}</tr>"
        "</tbody></table></section>"
    )


def _ai(text: str) -> str:
    return f"<td {AI_ANCHOR}>{text}</td>"


def _total(text: str) -> str:
    return f"<td {TOTAL_ANCHOR}><strong>{text}</strong></td>"


def _check(html: str, infra=INFRA, ai=AI_POINT, **kwargs) -> list[str]:
    return VALIDATOR._validate_combined_cost_figures(html, infra, ai, **kwargs)


# ---- point figure -----------------------------------------------------------


def test_correct_ai_row_and_total_pass() -> None:
    assert _check(_tco(_ai("Est. $20/mo"), _total("Est. $230/mo"))) == []


def test_wrong_ai_row_fails_with_a_named_reason() -> None:
    errors = _check(_tco(_ai("Est. $25/mo"), _total("Est. $230/mo")))
    assert len(errors) == 1, errors
    assert "AI cost row mismatch" in errors[0] and AI_ANCHOR in errors[0]
    assert "estimation-ai.json cost_comparison.projected_bedrock_monthly = $20" in errors[0]


def test_wrong_total_fails_with_a_named_reason() -> None:
    errors = _check(_tco(_ai("Est. $20/mo"), _total("Est. $240/mo")))
    assert len(errors) == 1, errors
    assert "combined total mismatch" in errors[0] and TOTAL_ANCHOR in errors[0]
    assert "projected_costs.aws_monthly_balanced ($210)" in errors[0] and "= $230" in errors[0]


def test_anchored_cells_with_no_dollar_amount_fail() -> None:
    errors = _check(_tco(_ai("see appendix"), _total("Not comparable")))
    assert len(errors) == 2, errors
    assert "AI cost row" in errors[0] and "renders no dollar amount" in errors[0]
    assert "combined total" in errors[1] and "renders no dollar amount" in errors[1]


def test_missing_anchors_inside_exec_tco_fail() -> None:
    errors = _check(_tco("<td>Est. $20/mo</td>", "<td>Est. $230/mo</td>"))
    assert len(errors) == 2, errors
    assert f"missing {AI_ANCHOR}" in errors[0] and 'id="exec-tco"' in errors[0]
    assert f"missing {TOTAL_ANCHOR}" in errors[1]


def test_an_anchor_outside_exec_tco_does_not_satisfy_the_requirement() -> None:
    html = (
        f'<section id="decision-summary"><span {AI_ANCHOR}>$20</span><span {TOTAL_ANCHOR}>$230</span></section>'
        + _tco("<td>Est. $20/mo</td>", "<td>Est. $230/mo</td>")
    )
    errors = _check(html)
    assert [e for e in errors if e.startswith("missing")] == errors and len(errors) == 2, errors


def test_a_commented_or_hidden_anchor_does_not_satisfy_the_requirement() -> None:
    html = _tco(f"<td><!-- <span {AI_ANCHOR}>$20</span> -->Est. $20/mo</td>", f"<td><span hidden {TOTAL_ANCHOR}>$230</span>$999</td>")
    errors = _check(html)
    assert len(errors) == 2 and all(e.startswith("missing") for e in errors), errors


def test_a_restated_total_elsewhere_is_checked_when_anchored() -> None:
    good = _tco(_ai("Est. $20/mo"), _total("Est. $230/mo"))
    hero = f'<section id="decision-summary"><div class="metric-hero"><span {TOTAL_ANCHOR}>$250/mo</span></div></section>'
    share = f'<section id="exec-share"><div class="share-card"><p>Run rate <span {TOTAL_ANCHOR}>$230</span>.</p></div></section>'
    errors = _check(hero + share + good)
    assert len(errors) == 1 and "combined total mismatch" in errors[0] and '"$250"' in errors[0], errors


def test_minimal_unit_fixtures_are_not_forced_to_anchor_but_anchored_figures_are_still_checked() -> None:
    assert _check(_tco("<td>$20</td>", "<td>$230</td>"), require_anchors=False) == []
    errors = _check(_tco(_ai("$21"), _total("$230")), require_anchors=False)
    assert len(errors) == 1 and "AI cost row mismatch" in errors[0], errors


# ---- range, unavailable, "Not comparable" -----------------------------------


@pytest.mark.parametrize(
    ("estimate", "ai_cell"),
    [(AI_RANGE, "<td>Est. $120 to $480/mo</td>"), (AI_UNAVAILABLE, "<td>Not available</td>")],
    ids=["range", "unavailable"],
)
def test_no_single_ai_figure_means_no_ai_anchor_and_a_not_comparable_total(estimate: dict, ai_cell: str) -> None:
    assert _check(_tco(ai_cell, f"<td {TOTAL_ANCHOR}>Not comparable</td>"), ai=estimate) == []


@pytest.mark.parametrize("estimate", [AI_RANGE, AI_UNAVAILABLE], ids=["range", "unavailable"])
def test_a_total_shown_where_the_rule_says_not_comparable_fails(estimate: dict) -> None:
    errors = _check(_tco("<td>Est. $120 to $480/mo</td>", _total("Est. $330/mo")), ai=estimate)
    assert len(errors) == 1, errors
    assert "combined total" in errors[0] and "holds no single figure" in errors[0] and "Not comparable" in errors[0]
    assert "estimation-ai.json cost_comparison.projected_bedrock_monthly" in errors[0]


@pytest.mark.parametrize("estimate", [AI_RANGE, AI_UNAVAILABLE], ids=["range", "unavailable"])
def test_a_single_ai_figure_anchored_where_the_estimate_has_none_fails(estimate: dict) -> None:
    errors = _check(_tco(_ai("Est. $300/mo"), f"<td {TOTAL_ANCHOR}>Not comparable</td>"), ai=estimate)
    assert len(errors) == 1 and "AI cost row" in errors[0] and "is null" in errors[0], errors


def test_the_combined_anchor_is_required_even_when_there_is_no_total() -> None:
    errors = _check(_tco("<td>Not available</td>", "<td>Not comparable</td>"), ai=AI_UNAVAILABLE)
    assert len(errors) == 1 and f"missing {TOTAL_ANCHOR}" in errors[0], errors


@pytest.mark.parametrize("infra", [{}, {"projected_costs": {}}, {"projected_costs": {"aws_monthly_balanced": None}}])
def test_no_infrastructure_figure_means_not_comparable_and_the_ai_row_is_still_checked(infra: dict) -> None:
    assert _check(_tco(_ai("$20"), f"<td {TOTAL_ANCHOR}>Not comparable</td>"), infra=infra) == []
    errors = _check(_tco(_ai("$21"), _total("$230")), infra=infra)
    assert len(errors) == 2, errors
    assert "AI cost row mismatch" in errors[0]
    assert "estimation-infra.json projected_costs.aws_monthly_balanced holds no single figure" in errors[1]


# ---- runs the check does not apply to ---------------------------------------


@pytest.mark.parametrize(
    ("infra", "ai"),
    [(INFRA, None), (None, AI_POINT), (None, None)],
    ids=["infrastructure-only or deferred AI track", "AI-only", "no estimates"],
)
def test_runs_without_both_estimates_are_not_checked(infra, ai) -> None:
    wrong = _tco(_ai("$999"), _total("$999"))
    assert _check(wrong, infra=infra, ai=ai) == []
    assert _check(_tco("<td>$1</td>", "<td>$2</td>"), infra=infra, ai=ai) == []


def test_a_combined_run_without_exec_tco_gets_only_the_existing_section_error() -> None:
    assert _check("<section id='exec-costs'></section>") == []


# ---- tolerance, stated once in _combined_total_forms ------------------------


@pytest.mark.parametrize(
    ("rendered", "ok"),
    [("$161", False), ("$162", True), ("$163", True), ("$164", False)],
)
def test_total_tolerance_boundary(rendered: str, ok: bool) -> None:
    """112.4 + 50.4 = 162.8: $163 is the rounded sum, $162 the sum of the displayed
    rows ($112 + $50). Both are accepted and nothing one dollar further out is."""
    infra = {"projected_costs": {"aws_monthly_balanced": 112.4}}
    ai = {"cost_comparison": {"projected_bedrock_monthly": 50.4}}
    assert VALIDATOR._combined_total_forms(112.4, 50.4) == {"162", "163"}
    errors = _check(_tco(_ai("$50"), _total(rendered)), infra=infra, ai=ai)
    assert (errors == []) is ok, errors


def test_ai_row_has_no_tolerance_beyond_display_rounding() -> None:
    ai = {"cost_comparison": {"projected_bedrock_monthly": 50.4}}
    assert _check(_tco(_ai("$50"), _total("$260")), ai=ai) == []
    assert len(_check(_tco(_ai("$51"), _total("$260")), ai=ai)) == 1
    assert len(_check(_tco(_ai("$49"), _total("$260")), ai=ai)) == 1


def test_sub_two_dollar_figures_keep_cents() -> None:
    infra = {"projected_costs": {"aws_monthly_balanced": 0.4}}
    ai = {"cost_comparison": {"projected_bedrock_monthly": 0.5}}
    assert _check(_tco(_ai("$0.50"), _total("$0.90")), infra=infra, ai=ai) == []
    assert len(_check(_tco(_ai("$0.50"), _total("$0.95")), infra=infra, ai=ai)) == 1


# ---- wrong-typed and missing fields: a named reason, never a traceback ------


@pytest.mark.parametrize(
    ("ai", "needle"),
    [
        ([], "estimation-ai.json top level is not a JSON object"),
        ("text", "estimation-ai.json top level is not a JSON object"),
        ({}, "cost_comparison.projected_bedrock_monthly is missing"),
        ({"cost_comparison": {}}, "cost_comparison.projected_bedrock_monthly is missing"),
        ({"cost_comparison": "19.8"}, "estimation-ai.json cost_comparison is not a JSON object"),
        ({"cost_comparison": [19.8]}, "estimation-ai.json cost_comparison is not a JSON object"),
        ({"cost_comparison": None}, "estimation-ai.json cost_comparison is not a JSON object"),
        ({"cost_comparison": {"projected_bedrock_monthly": "19.8"}}, "is not a numeric dollar amount: '19.8'"),
        ({"cost_comparison": {"projected_bedrock_monthly": True}}, "is not a numeric dollar amount: True"),
        ({"cost_comparison": {"projected_bedrock_monthly": {"low": 1}}}, "is not a numeric dollar amount"),
        ({"cost_comparison": {"projected_bedrock_monthly": -5}}, "is not a finite, non-negative dollar amount"),
        ({"cost_comparison": {"projected_bedrock_monthly": float("nan")}}, "is not a finite, non-negative dollar amount"),
        ({"cost_comparison": {"projected_bedrock_monthly": float("inf")}}, "is not a finite, non-negative dollar amount"),
    ],
)
def test_wrong_typed_or_missing_ai_field_is_a_named_failure(ai, needle: str) -> None:
    errors = _check(_tco(_ai("$20"), _total("$230")), ai=ai)
    assert len(errors) == 1, errors
    assert errors[0].startswith("combined cost figures: estimation-ai.json") and needle in errors[0]


@pytest.mark.parametrize(
    ("infra", "needle"),
    [
        ([], "estimation-infra.json top level is not a JSON object"),
        ({"projected_costs": "210"}, "estimation-infra.json projected_costs is not a JSON object"),
        ({"projected_costs": {"aws_monthly_balanced": "210"}}, "is not a numeric dollar amount: '210'"),
        ({"projected_costs": {"aws_monthly_balanced": False}}, "is not a numeric dollar amount: False"),
        ({"projected_costs": {"aws_monthly_balanced": -1}}, "is not a finite, non-negative dollar amount"),
    ],
)
def test_wrong_typed_infrastructure_field_is_a_named_failure(infra, needle: str) -> None:
    errors = _check(_tco(_ai("$20"), _total("$230")), infra=infra)
    assert len(errors) == 1, errors
    assert errors[0].startswith("combined cost figures: estimation-infra.json") and needle in errors[0]


@pytest.mark.parametrize("value", [10**400, 1e308, 1e15 + 1], ids=["integer too large for a float", "1e308", "just above the bound"])
@pytest.mark.parametrize("side", ["ai", "infra"])
def test_an_oversized_figure_is_a_named_failure_and_never_overflows(side: str, value) -> None:
    ai = {"cost_comparison": {"projected_bedrock_monthly": value}} if side == "ai" else AI_POINT
    infra = {"projected_costs": {"aws_monthly_balanced": value}} if side == "infra" else INFRA
    errors = _check(_tco(_ai("$20"), _total("$230")), infra=infra, ai=ai)
    assert len(errors) == 1, errors
    assert errors[0].startswith(f"combined cost figures: estimation-{side}.json")
    assert "is not a finite, non-negative dollar amount" in errors[0]


def test_two_figures_at_the_bound_sum_without_overflowing() -> None:
    bound = VALIDATOR._MAX_MONTHLY_DOLLARS
    errors = _check(
        _tco(_ai("$20"), _total("$230")),
        infra={"projected_costs": {"aws_monthly_balanced": bound}},
        ai={"cost_comparison": {"projected_bedrock_monthly": bound}},
    )
    assert len(errors) == 2, errors
    assert "AI cost row mismatch" in errors[0] and "combined total mismatch" in errors[1]


def test_two_overflowing_figures_are_two_named_failures() -> None:
    errors = _check(
        _tco(_ai("$20"), _total("$230")),
        infra={"projected_costs": {"aws_monthly_balanced": 1e308}},
        ai={"cost_comparison": {"projected_bedrock_monthly": 1e308}},
    )
    assert len(errors) == 2 and all("is not a finite, non-negative dollar amount" in e for e in errors), errors


@pytest.mark.parametrize(
    ("loaded", "expected"),
    [
        ({}, []),
        ({"estimation-infra.json": INFRA, "estimation-ai.json": AI_POINT}, []),
        ({"estimation-infra.json": {}}, []),
        ({"estimation-ai.json": None}, ["estimation-ai.json top level is not a JSON object (found NoneType)"]),
        ({"estimation-infra.json": [1]}, ["estimation-infra.json top level is not a JSON object (found list)"]),
        ({"estimation-infra.json": {"projected_costs": "210"}}, ["estimation-infra.json projected_costs is not a JSON object (found str)"]),
        ({"estimation-infra.json": {"projected_costs": None}}, ["estimation-infra.json projected_costs is not a JSON object (found NoneType)"]),
        ({"estimation-infra.json": {"projected_costs": {"aws_monthly_balanced": 10**400}}},
         ["estimation-infra.json projected_costs.aws_monthly_balanced is not a finite, non-negative dollar amount: an integer of 401 digits"]),
        ({"estimation-ai.json": {"cost_comparison": {"projected_bedrock_monthly": 10**400}}},
         ["estimation-ai.json cost_comparison.projected_bedrock_monthly is not a finite, non-negative dollar amount: an integer of 401 digits"]),
        ({"estimation-infra.json": {"projected_costs": {"aws_monthly_balanced": float("inf")}}},
         ["estimation-infra.json projected_costs.aws_monthly_balanced is not a finite, non-negative dollar amount: inf"]),
        ({"estimation-ai.json": {"cost_comparison": {"projected_bedrock_monthly": float("inf")}}},
         ["estimation-ai.json cost_comparison.projected_bedrock_monthly is not a finite, non-negative dollar amount: inf"]),
        ({"estimation-infra.json": {"projected_costs": {"aws_monthly_balanced": float("-inf")}}},
         ["estimation-infra.json projected_costs.aws_monthly_balanced is not a finite, non-negative dollar amount: -inf"]),
        ({"estimation-infra.json": {"projected_costs": {"aws_monthly_balanced": 1e15}}}, []),
        ({"estimation-infra.json": {"projected_costs": {"aws_monthly_balanced": -5}}}, []),
        ({"estimation-ai.json": {"cost_comparison": "x"}}, []),
        ({"estimation-infra.json": {"projected_costs": {"aws_monthly_balanced": True}}}, []),
        ({"estimation-infra.json": 5, "estimation-ai.json": "x"},
         ["estimation-infra.json top level is not a JSON object (found int)", "estimation-ai.json top level is not a JSON object (found str)"]),
    ],
)
def test_estimate_shape_errors_name_the_file_and_the_field(loaded, expected) -> None:
    errors = VALIDATOR._estimate_shape_errors(loaded)
    assert len(errors) == len(expected), errors
    for error, prefix in zip(errors, expected):
        assert error.startswith(prefix), error


# ---- end to end: the command, both modes, real fixtures ---------------------


def _run(*args: object) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, str(SCRIPT), *map(str, args)], capture_output=True, text=True, check=False)  # nosec B603


def _full(run_dir: Path) -> subprocess.CompletedProcess[str]:
    return _run(run_dir / "migration-report.html", "--profile", "heroku", "--mode", "full",
                "--estimation-infra", run_dir / "estimation-infra.json",
                "--estimation-ai", run_dir / "estimation-ai.json", "--migration-dir", run_dir)


def _decision(run_dir: Path) -> subprocess.CompletedProcess[str]:
    return _run(run_dir / "decision-report.html", "--profile", "heroku", "--mode", "decision",
                "--estimation-infra", run_dir / "estimation-infra.json",
                "--estimation-ai", run_dir / "estimation-ai.json", "--migration-dir", run_dir)


def _golden_tco() -> str:
    html = (COMBINED_GOLDEN / "migration-report.html").read_text(encoding="utf-8")
    start = html.index('<section id="exec-tco">')
    return html[start : html.index("</section>", start) + len("</section>\n")]


def _combined_full(tmp_path: Path) -> Path:
    run_dir = tmp_path / "after-generate"
    shutil.copytree(COMBINED_GOLDEN, run_dir)
    return run_dir


def _combined_decision(tmp_path: Path) -> Path:
    """The decision-gate golden with the AI estimate beside it and the combined
    golden's exec-tco section spliced in where the heroku spec places it. Both
    goldens carry the same $210 infrastructure Balanced figure. The AI estimate's
    optimization rows are emptied: the decision golden has no Cost Optimization
    section, which a separate check would otherwise require."""
    run_dir = tmp_path / "after-decide-complete"
    shutil.copytree(DECISION_GOLDEN, run_dir)
    estimate = json.loads((COMBINED_GOLDEN / "estimation-ai.json").read_text(encoding="utf-8"))
    estimate["optimization_opportunities"] = []
    (run_dir / "estimation-ai.json").write_text(json.dumps(estimate), encoding="utf-8")
    report = run_dir / "decision-report.html"
    html = report.read_text(encoding="utf-8")
    costs_link = next(line for line in html.splitlines(keepends=True) if 'href="#exec-costs"' in line)
    html = html.replace(costs_link, costs_link.replace("#exec-costs", "#exec-tco").replace("Costs", "Run rate") + costs_link)
    html = html.replace('<section id="exec-costs">', _golden_tco() + '<section id="exec-costs">')
    report.write_text(html, encoding="utf-8")
    return run_dir


def _edit(path: Path, old: str, new: str) -> None:
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (old, text.count(old))
    path.write_text(text.replace(old, new), encoding="utf-8")


def _refresh_ai_blocks(run_dir: Path, name: str) -> None:
    """Record the estimation-ai.json now on disk in the handoff and write the AI blocks again, as accept then host-section do. A decision report holds none."""
    if name != "migration-report.html":
        return
    handoff_path = run_dir / "ai-handoff.json"
    handoff = json.loads(handoff_path.read_text(encoding="utf-8"))
    handoff["artifacts"]["estimation-ai.json"] = hashlib.sha256((run_dir / "estimation-ai.json").read_bytes()).hexdigest()
    handoff_path.write_text(json.dumps(handoff, indent=2) + "\n", encoding="utf-8")
    builder = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "scripts" / "report-ai.py"
    result = subprocess.run([sys.executable, str(builder), "host-section", str(run_dir)], capture_output=True, text=True, check=False)  # nosec B603
    assert result.returncode == 0, result.stdout + result.stderr


MODES = [("full", _combined_full, _full, "migration-report.html"), ("decision", _combined_decision, _decision, "decision-report.html")]
MODE_IDS = [m[0] for m in MODES]


@pytest.mark.parametrize(("mode", "build", "validate", "name"), MODES, ids=MODE_IDS)
def test_a_correct_combined_report_passes(tmp_path: Path, mode, build, validate, name) -> None:
    result = validate(build(tmp_path))
    assert result.returncode == 0 and "REPORT_OK" in result.stdout, result.stdout + result.stderr


@pytest.mark.parametrize(("mode", "build", "validate", "name"), MODES, ids=MODE_IDS)
@pytest.mark.parametrize(
    ("old", "new", "reason"),
    [
        (f"<td {AI_ANCHOR}>Est. $20/mo</td>", f"<td {AI_ANCHOR}>Est. $28/mo</td>", "AI cost row mismatch"),
        (f"<td {TOTAL_ANCHOR}><strong>Est. $230/mo</strong></td>", f"<td {TOTAL_ANCHOR}><strong>Est. $238/mo</strong></td>",
         "combined total mismatch"),
        (f"<td {AI_ANCHOR}>Est. $20/mo</td>", "<td>Est. $20/mo</td>", f"missing {AI_ANCHOR}"),
        (f"<td {TOTAL_ANCHOR}><strong>", "<td><strong>", f"missing {TOTAL_ANCHOR}"),
    ],
    ids=["wrong AI row", "wrong total", "AI anchor removed", "total anchor removed"],
)
def test_a_wrong_or_unanchored_figure_fails_the_report(tmp_path: Path, mode, build, validate, name, old, new, reason) -> None:
    run_dir = build(tmp_path)
    _edit(run_dir / name, old, new)
    result = validate(run_dir)
    assert result.returncode == 1 and "REPORT_FAIL" in result.stderr and reason in result.stderr, result.stdout + result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(("mode", "build", "validate", "name"), MODES, ids=MODE_IDS)
def test_a_total_shown_against_a_range_estimate_fails_and_not_comparable_passes(tmp_path: Path, mode, build, validate, name) -> None:
    run_dir = build(tmp_path)
    estimate = json.loads((run_dir / "estimation-ai.json").read_text(encoding="utf-8"))
    estimate["cost_comparison"]["projected_bedrock_monthly"] = None
    (run_dir / "estimation-ai.json").write_text(json.dumps(estimate), encoding="utf-8")
    _edit(run_dir / name, f"<td {AI_ANCHOR}>Est. $20/mo</td>", "<td>Est. $15 to $40/mo</td>")
    _refresh_ai_blocks(run_dir, name)
    result = validate(run_dir)
    assert result.returncode == 1 and "holds no single figure" in result.stderr, result.stdout + result.stderr
    _edit(run_dir / name, f"<td {TOTAL_ANCHOR}><strong>Est. $230/mo</strong></td>", f"<td {TOTAL_ANCHOR}>Not comparable</td>")
    _refresh_ai_blocks(run_dir, name)
    result = validate(run_dir)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize(("mode", "build", "validate", "name"), MODES, ids=MODE_IDS)
@pytest.mark.parametrize("value", ["19.8", True, [19.8]], ids=["string", "bool", "list"])
def test_a_wrong_typed_ai_figure_fails_the_command_without_a_traceback(tmp_path: Path, mode, build, validate, name, value) -> None:
    run_dir = build(tmp_path)
    estimate = json.loads((run_dir / "estimation-ai.json").read_text(encoding="utf-8"))
    estimate["cost_comparison"]["projected_bedrock_monthly"] = value
    (run_dir / "estimation-ai.json").write_text(json.dumps(estimate), encoding="utf-8")
    result = validate(run_dir)
    assert result.returncode == 1 and "is not a numeric dollar amount" in result.stderr, result.stdout + result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(("mode", "build", "validate", "name"), MODES, ids=MODE_IDS)
@pytest.mark.parametrize(
    ("filename", "content", "reason"),
    [
        ("estimation-infra.json", {"projected_costs": "210"}, "estimation-infra.json projected_costs is not a JSON object"),
        ("estimation-infra.json", {"projected_costs": None}, "estimation-infra.json projected_costs is not a JSON object"),
        ("estimation-infra.json", [1], "estimation-infra.json top level is not a JSON object"),
        ("estimation-ai.json", [1], "estimation-ai.json top level is not a JSON object"),
        ("estimation-ai.json", None, "estimation-ai.json top level is not a JSON object"),
        ("estimation-ai.json", 5, "estimation-ai.json top level is not a JSON object"),
    ],
    ids=["infra projected_costs string", "infra projected_costs null", "infra list", "ai list", "ai null file", "ai number"],
)
def test_a_wrong_shaped_estimate_file_fails_the_command_without_a_traceback(
    tmp_path: Path, mode, build, validate, name, filename, content, reason
) -> None:
    run_dir = build(tmp_path)
    (run_dir / filename).write_text(json.dumps(content), encoding="utf-8")
    result = validate(run_dir)
    assert result.returncode == 1 and "REPORT_FAIL" in result.stderr and reason in result.stderr, result.stdout + result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(("mode", "build", "validate", "name"), MODES, ids=MODE_IDS)
@pytest.mark.parametrize("side", ["ai", "infra"])
@pytest.mark.parametrize("value", [10**400, float("inf"), float("-inf")], ids=["401-digit integer", "Infinity", "-Infinity"])
def test_an_oversized_figure_fails_the_command_without_a_traceback(
    tmp_path: Path, mode, build, validate, name, side: str, value
) -> None:
    """json.dumps writes float("inf") as Infinity, which the validator reads back as
    inf, the same value a JSON 1e400 parses to."""
    run_dir = build(tmp_path)
    path = run_dir / f"estimation-{side}.json"
    estimate = json.loads(path.read_text(encoding="utf-8"))
    if side == "ai":
        estimate["cost_comparison"]["projected_bedrock_monthly"] = value
    else:
        estimate["projected_costs"]["aws_monthly_balanced"] = value
    path.write_text(json.dumps(estimate), encoding="utf-8")
    result = validate(run_dir)
    assert result.returncode == 1 and "is not a finite, non-negative dollar amount" in result.stderr, result.stdout + result.stderr
    assert "Traceback" not in result.stderr


def test_a_deferred_ai_track_report_is_not_checked(tmp_path: Path) -> None:
    """A deferred AI track leaves no estimation-ai.json and no AI block, so the flag is not passed."""
    run_dir = _combined_full(tmp_path)
    (run_dir / "estimation-ai.json").unlink()
    (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "deferred"}), encoding="utf-8")
    _edit(run_dir / "migration-report.html", f"<td {AI_ANCHOR}>Est. $20/mo</td>", f"<td {AI_ANCHOR}>Est. $28/mo</td>")
    result = _run(run_dir / "migration-report.html", "--profile", "heroku", "--mode", "full",
                  "--estimation-infra", run_dir / "estimation-infra.json", "--migration-dir", run_dir)
    assert result.returncode == 0 and "REPORT_OK" in result.stdout, result.stdout + result.stderr
    assert "AI cost row" not in result.stderr and "combined total" not in result.stderr, result.stderr


def test_the_reference_fixture_passes_against_its_reference_estimates() -> None:
    result = _run(FIXTURES / "migration-report-reference.html",
                  "--estimation-infra", FIXTURES / "estimation-infra-reference.json",
                  "--estimation-ai", FIXTURES / "estimation-ai-reference.json")
    assert result.returncode == 0 and "REPORT_OK" in result.stdout, result.stdout + result.stderr
    html = (FIXTURES / "migration-report-reference.html").read_text(encoding="utf-8")
    infra = json.loads((FIXTURES / "estimation-infra-reference.json").read_text(encoding="utf-8"))
    ai = json.loads((FIXTURES / "estimation-ai-reference.json").read_text(encoding="utf-8"))
    wrong = copy.deepcopy(ai)
    wrong["cost_comparison"]["projected_bedrock_monthly"] = 541
    errors = VALIDATOR.validate_report(html, infra, wrong)
    assert len(errors) == 2 and "AI cost row mismatch" in errors[0] and "combined total mismatch" in errors[1], errors


# ---- gate and emitter agree -------------------------------------------------

INSTRUCTION_FILES = [
    "skills/shared/report/report-decision-core.md",
    "skills/gcp-to-aws/references/vendored/report/report-decision-core.md",
    "skills/azure-to-aws/references/vendored/report/report-decision-core.md",
    "skills/heroku-to-aws/references/vendored/report/report-decision-core.md",
    "skills/gcp-to-aws/references/phases/generate/generate-artifacts-report.md",
    "skills/gcp-to-aws/references/shared/validate-migration-report.md",
    "skills/azure-to-aws/references/phases/generate/generate-artifacts-report.md",
    "skills/heroku-to-aws/references/phases/generate/generate-report.md",
]


@pytest.mark.parametrize("rel", INSTRUCTION_FILES)
def test_every_required_anchor_is_one_the_instructions_tell_the_model_to_write(rel: str) -> None:
    text = (PLUGIN_ROOT / rel).read_text(encoding="utf-8")
    assert f'data-cost-key="{VALIDATOR._AI_COST_KEY}"' in text, rel
    assert f'data-cost-key="{VALIDATOR._COMBINED_COST_KEY}"' in text, rel


def test_the_core_states_the_same_rule_the_validator_applies() -> None:
    core = " ".join(CORE.read_text(encoding="utf-8").split())
    for phrase in (
        "`cost_comparison.projected_bedrock_monthly` is a number",
        "`roi_analysis.projected_bedrock_monthly_range`",
        '"Not available"',
        "do **not** write the anchor",
        'Always put `data-cost-key="combined_aws_monthly"` on it',
        '"Not comparable" with no dollar amount',
        "A required anchor must sit inside `exec-tco`",
        "differ by at most $1",
    ):
        assert phrase in core, phrase


def test_the_core_example_passes_the_validator() -> None:
    core = CORE.read_text(encoding="utf-8")
    ai_cell = f'<td {AI_ANCHOR}>$540</td>'
    total_cell = f'<td {TOTAL_ANCHOR}><strong>$652</strong></td>'
    assert ai_cell in core and total_cell in core
    infra = {"projected_costs": {"aws_monthly_balanced": 112}}
    ai = {"cost_comparison": {"projected_bedrock_monthly": 540}}
    assert _check(_tco(ai_cell, total_cell), infra=infra, ai=ai) == []
