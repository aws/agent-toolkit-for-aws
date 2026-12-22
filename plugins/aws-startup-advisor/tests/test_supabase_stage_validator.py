"""Tests for the stage report validator (skills/supabase-to-aws/scripts/validate-stage-report.py)
and the `supabase-stage-results` rule in scripts/validate-artifacts.py.

The validator is the exit gate of a stage: it checks <stage>-results.json (evidence rules and
the figures against preferences.json, source-inventory.json, cost-estimate.json and
.phase-status.json) and the report pair (byte equality with a fresh render, then independent
HTML and Markdown checks). Invalid cases live in tests/data/supabase-stage-reports-invalid;
each one is overlaid on a copy of the complete-run golden. In-test mutations cover the report
files. Every test works on copies; the checked-in fixtures are never written.
Fake secrets are built from split strings so scanners stay quiet about this file.
"""
from __future__ import annotations

import ast
import difflib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
SCRIPT = SKILL_DIR / "scripts" / "validate-stage-report.py"
ARTIFACTS = PLUGIN_ROOT / "scripts" / "validate-artifacts.py"
MANIFEST = PLUGIN_ROOT / "scripts" / "artifact-contracts.json"
FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-stage-reports"
INVALID = PLUGIN_ROOT / "tests" / "data" / "supabase-stage-reports-invalid"
PLAN_GATE = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate" / "after-plan-saved"
STAGES = ("mobilize", "migrate", "modernize")
FIXTURE_DIRS = ("complete-run", "rehearsal-rolled-back", "fast-path-offline")
RULE = "supabase-stage-results"
FAKE_KEY = "AKIA" + "IOSFODNN7" + "EXAMPLE"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


validator = _load("stage_validator_under_test", SCRIPT)
model = validator.M
CASES = [(d, s) for d in FIXTURE_DIRS for s in STAGES if (FIXTURES / d / f"{s}-results.json").is_file()]

# case -> (stage, messages the stage validator must report). unknown-key is the shape engine's job.
INVALID_CASES = {
    "verified-without-source": ("mobilize", ["resources[0] is verified but has no source"]),
    "not-checked-without-reason": ("migrate", ["source_cleanup[1] is not checked but has no reason"]),
    "secret-in-detail": ("modernize", ["possible secret (aws-access-key-id) in modernize-results.json"]),
    "secret-key-name": ("modernize", ["key named like a credential (password)"]),
    "migrate-complete-with-undecoded-mismatch": ("migrate", ["has DMS validation Mismatched records but no decoded conclusion"]),
    "migrate-complete-with-data-difference": ("migrate", ["is decoded as data_difference", "does not match"]),
    "migrate-complete-with-failed-row": ("migrate", ["cdc_test is failed, so the verdict cannot be complete", "cdc_test.steps[2] is failed"]),
    "dms-differs-from-preferences": ("mobilize", ["decisions.replication.dms differs from decisions.dms in preferences.json (differs in: plugin)"]),
    "table-count-differs-from-inventory": ("migrate", ["tables lists 6 tables but source-inventory.json lists 7"]),
    "mobilize-ready-with-failed-check": ("mobilize", ["ready_for_migrate but connectivity_checks[1] is failed"]),
    "modernize-cost-differs-from-plan": ("modernize", ["differs from recommended.monthly_total in cost-estimate.json (97)"]),
    "bare-account-id": ("mobilize", ["resources[0].purpose holds a bare 12-digit number"]),
    "slash-date": ("migrate", ["timeline.events[0].note holds a slash date"]),
    "blocked-with-phase-completed": ("mobilize", ["marks mobilize completed but the verdict is blocked"]),
}


def _cli(stage: str, directory: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--stage", stage, "--migration-dir", str(directory), *extra],
        capture_output=True, text=True,
    )


def _artifacts(run_dir: Path) -> dict:
    result = subprocess.run(
        [sys.executable, str(ARTIFACTS), "--run-dir", str(run_dir), "--skill", "supabase-to-aws", "--json"],
        capture_output=True, text=True, cwd=str(PLUGIN_ROOT),
    )
    return json.loads(result.stdout)


def _copy(name: str, dst: Path, reports: bool = True) -> Path:
    shutil.copytree(FIXTURES / name, dst)
    if not reports:
        for report in dst.glob("*-report.*"):
            report.unlink()
    return dst


def _read(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _write(path: Path, data) -> None:
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def _mutate(directory: Path, stage: str, change) -> None:
    path = directory / f"{stage}-results.json"
    data = _read(path)
    change(data)
    _write(path, data)


def _edit_text(path: Path, change) -> None:
    path.write_text(change(path.read_text(encoding="utf-8")), encoding="utf-8")


def _results_errors(stage: str, directory: Path) -> list:
    return validator.validate_results(stage, directory)


def _has(errors: list, needle: str) -> bool:
    return any(needle in message for message in errors)


# --------------------------------------------------------------------------
# Valid goldens
# --------------------------------------------------------------------------


@pytest.mark.parametrize("fixture,stage", CASES)
def test_valid_fixture_passes_in_strict_mode(fixture, stage):
    assert validator.validate(stage, FIXTURES / fixture) == []
    result = _cli(stage, FIXTURES / fixture)
    total = len(model.SECTION_IDS[stage])
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == f"REPORT_OK | stage={stage} | mode=strict | sections={total}/{total}"
    assert result.stderr == ""


def test_there_are_seven_valid_stage_cases():
    assert len(CASES) == 7


@pytest.mark.parametrize("fixture,stage", CASES)
def test_results_only_mode_needs_no_report_files(fixture, stage, tmp_path):
    run = _copy(fixture, tmp_path / "run", reports=False)
    assert not list(run.glob("*-report.*"))
    result = _cli(stage, run, "--results-only")
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(f"REPORT_OK | stage={stage} | mode=results-only")
    assert validator.validate_results(stage, run) == []


@pytest.mark.parametrize("stage", STAGES)
def test_strict_mode_needs_both_report_files(stage, tmp_path):
    run = _copy("complete-run", tmp_path / "run", reports=False)
    result = _cli(stage, run)
    assert result.returncode == 1
    assert f"{stage}-report.html is missing" in result.stderr
    assert f"{stage}-report.md is missing" in result.stderr


def test_strict_mode_fails_when_only_one_report_file_is_missing(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    (run / "migrate-report.md").unlink()
    errors = validator.validate_report("migrate", run)
    assert errors == ["migrate-report.md is missing in " + str(run) + "; run render-stage-report.py"]


# --------------------------------------------------------------------------
# Invalid cases
# --------------------------------------------------------------------------


def test_every_invalid_case_dir_is_covered_and_holds_one_results_file():
    names = sorted(p.name for p in INVALID.iterdir() if p.is_dir())
    assert names == sorted([*INVALID_CASES, "unknown-key"])
    assert len(names) == 15
    for name in names:
        files = sorted(p.name for p in (INVALID / name).iterdir())
        assert len(files) == 1 and files[0].endswith("-results.json"), (name, files)
        assert isinstance(_read(INVALID / name / files[0]), dict)


@pytest.mark.parametrize("case", sorted(INVALID_CASES))
def test_invalid_case_is_rejected_with_an_actionable_message(case, tmp_path):
    stage, needles = INVALID_CASES[case]
    run = _copy("complete-run", tmp_path / "run")
    shutil.copy2(INVALID / case / f"{stage}-results.json", run / f"{stage}-results.json")
    errors = _results_errors(stage, run)
    assert errors, case
    for needle in needles:
        assert _has(errors, needle), (case, needle, errors)
    result = _cli(stage, run, "--results-only")
    assert result.returncode == 1
    assert result.stdout == ""
    assert result.stderr.startswith(f"REPORT_FAIL | stage={stage} | errors={len(errors)}\n")
    assert result.stderr.count("\n  - ") == len(errors)
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize("case", sorted(INVALID_CASES))
def test_invalid_case_differs_from_its_golden_in_a_few_values_only(case):
    stage = INVALID_CASES[case][0]
    golden = json.dumps(_read(FIXTURES / "complete-run" / f"{stage}-results.json"), indent=2, sort_keys=True).splitlines()
    bad = json.dumps(_read(INVALID / case / f"{stage}-results.json"), indent=2, sort_keys=True).splitlines()
    changed = [line for line in difflib.unified_diff(golden, bad, lineterm="", n=0) if line[:1] in "+-" and line[:3] not in ("+++", "---")]
    assert 0 < len(changed) <= 20, case


def test_unknown_key_is_rejected_by_the_artifact_shape_check(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    shutil.copy2(INVALID / "unknown-key" / "mobilize-results.json", run / "mobilize-results.json")
    report = _artifacts(run)
    codes = [(e["code"], e["path"]) for e in report["errors"]]
    assert ("UNKNOWN_KEY", "decisions.target.undocumented_setting") in codes
    # Key lists are the shape engine's job; the stage rule adds no second opinion on keys.
    assert validator.validate_results("mobilize", run) == []


@pytest.mark.parametrize("stage", STAGES)
def test_every_evidence_row_may_carry_a_detail_text(stage, tmp_path):
    """The schemas say `detail` sits flat on every evidence-bearing row; the shape check must agree."""
    run = _copy("complete-run", tmp_path / "run")

    def add_detail(data):
        incidents = {id(x) for x in data.get("incidents", [])}
        for row in model.evidence_rows(stage, data):
            if id(row) not in incidents:
                row["detail"] = "Extra context for the reader"

    _mutate(run, stage, add_detail)
    shape = [e for e in _artifacts(run)["errors"] if e["code"] == "UNKNOWN_KEY" and e["artifact"].endswith(f"{stage}-results.json")]
    assert shape == []


def _shape_errors(run: Path, stage: str) -> list:
    return [e for e in _artifacts(run)["errors"] if e["code"] != "RULE_VIOLATION" and e["artifact"].endswith(f"{stage}-results.json")]


def test_a_reused_resource_and_a_kept_decommission_row_pass_the_shape_check(tmp_path):
    """Mobilize reuses resources it did not create; Modernize keeps resources on purpose."""
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["resources"][0].update(state="reused"))
    assert _shape_errors(run, "mobilize") == []
    assert _results_errors("mobilize", run) == []

    def keep(d):
        d["decommission"][0].update(state="kept", deferred_reason="", status="not checked", reason="The user keeps it")
        d["decommission"][0].pop("source", None)
        d["decommission"][0].pop("recorded_at", None)

    _mutate(run, "modernize", keep)
    assert _shape_errors(run, "modernize") == []
    assert _results_errors("modernize", run) == []


def test_a_failed_exploratory_check_does_not_block_ready_for_migrate(tmp_path):
    """A route that was tried and is not used (`required: false`) may fail without blocking Migrate."""
    run = _copy("complete-run", tmp_path / "run")
    failed = {"status": "failed", "source": "subscription log on the target", "recorded_at": "2026-05-12T10:52:00Z"}
    _mutate(run, "mobilize", lambda d: d["connectivity_checks"][1].update(failed))
    assert _has(_results_errors("mobilize", run), "ready_for_migrate but connectivity_checks[1] is failed")
    _mutate(run, "mobilize", lambda d: d["connectivity_checks"][1].update(required=False))
    assert _results_errors("mobilize", run) == []
    assert _shape_errors(run, "mobilize") == []
    # The flag does not excuse other rows: a failed resource still blocks.
    _mutate(run, "mobilize", lambda d: d["resources"][0].update(failed))
    assert _has(_results_errors("mobilize", run), "ready_for_migrate but resources[0] is failed")


def test_the_required_flag_must_be_true_or_false(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["connectivity_checks"][0].update(required="no"))
    assert _has(_results_errors("mobilize", run), "connectivity_checks[0].required must be true or false")


def test_modernize_not_complete_covers_a_phase_that_has_not_finished(tmp_path):
    """`blocked` means a required item failed; a phase that is only unfinished needs its own outcome."""
    run = _copy("complete-run", tmp_path / "run")

    def unfinished(d):
        d["verdict"] = {"outcome": "not_complete", "reason": "Checklist items and decommission steps remain"}
        d["checklist"][0].update(state="pending", status="not checked", reason="Not done yet")
        d["checklist"][0].pop("source", None)
        d["checklist"][0].pop("recorded_at", None)

    status = _read(run / ".phase-status.json")
    status["phases"]["modernize"] = "in_progress"
    _write(run / ".phase-status.json", status)
    _mutate(run, "modernize", unfinished)
    assert _shape_errors(run, "modernize") == []
    assert _results_errors("modernize", run) == []
    # A phase marked completed still needs a positive verdict.
    status["phases"]["modernize"] = "completed"
    _write(run / ".phase-status.json", status)
    assert _has(_results_errors("modernize", run), "marks modernize completed but the verdict is not_complete")


def test_an_md5_value_is_a_hex_prefix_or_the_full_hash(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["tables"][0].update(source_md5="d5434c80", target_md5="d5434c80"))
    assert _results_errors("migrate", run) == []
    _mutate(run, "migrate", lambda d: d["tables"][0].update(source_md5="d54"))
    assert _has(_results_errors("migrate", run), "tables[0] (app_table_1) source_md5 must be 8 to 32 hexadecimal characters")
    _mutate(run, "migrate", lambda d: d["tables"][0].update(source_md5="not-a-hash-at-all"))
    assert _has(_results_errors("migrate", run), "source_md5 must be 8 to 32 hexadecimal characters")


def test_a_dms_validation_state_may_be_recorded_as_not_recorded(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["tables"][0].update(dms_validation="not recorded"))
    assert _results_errors("migrate", run) == []
    assert _shape_errors(run, "migrate") == []


def test_optional_live_run_keys_pass_the_shape_check_and_the_rule(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def migrate(d):
        d["path"].update(target_database="app_db", rehearsal={"method": "online-dms", "database": "app_db_test", "note": "Test database"})
        d["cutover"]["steps"][0]["scope"] = "rehearsal"
        d["application"]["preview"].update(status="verified", source="CloudTrail events", recorded_at="2026-05-12T13:25:00Z", detail="3 events")
        d["tables"][3]["decoded"].update(failed_rows=9, columns=["flag"])

    def mobilize(d):
        d["decisions"]["target"].update(data_api=True, encrypted=True, backup_retention_days=7, admin_credentials_managed=True,
                                        subnet_group="example-private-subnets", vpc_id="vpc-example", network_type="DUAL", parameter_group="p")
        d["decisions"]["extension_check"] = {"rows_checked": 97, "installed": ["plpgsql"], "status": "verified", "source": "pg_available_extensions query", "recorded_at": "2026-05-12T10:56:00Z"}

    _mutate(run, "migrate", migrate)
    _mutate(run, "mobilize", mobilize)
    assert _shape_errors(run, "migrate") == [] and _shape_errors(run, "mobilize") == []
    assert _results_errors("migrate", run) == [] and _results_errors("mobilize", run) == []


def test_a_rehearsal_step_does_not_have_to_be_verified_for_a_complete_cutover(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        step = d["cutover"]["steps"][0]
        step.update(scope="rehearsal", state="pending", status="not checked", reason="Not run")
        for key in ("source", "recorded_at"):
            step.pop(key, None)

    _mutate(run, "migrate", change)
    assert _results_errors("migrate", run) == []
    _mutate(run, "migrate", lambda d: d["cutover"]["steps"][1].update(status="not checked", reason="Not run"))
    assert _has(_results_errors("migrate", run), "cutover step Final sync check is not verified")
    _mutate(run, "migrate", lambda d: d["cutover"]["steps"][1].update(status="verified"))
    _mutate(run, "migrate", lambda d: [s.update(scope="rehearsal") for s in d["cutover"]["steps"]])
    assert _has(_results_errors("migrate", run), "a complete verdict needs cutover.steps")


def test_an_unverified_preview_deployment_row_needs_its_evidence(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["application"]["preview"].update(status="verified"))
    assert _has(_results_errors("migrate", run), "application.preview is verified but has no source")
    _mutate(run, "migrate", lambda d: d["application"]["preview"].update(status="failed", source="log", recorded_at="2026-05-12T13:20:00Z"))
    assert _has(_results_errors("migrate", run), "application.preview is failed, so the verdict cannot be complete")


@pytest.mark.parametrize("case", sorted(INVALID_CASES))
def test_validate_artifacts_reports_a_rule_violation_for_each_invalid_case(case, tmp_path):
    stage, needles = INVALID_CASES[case]
    run = _copy("complete-run", tmp_path / "run")
    shutil.copy2(INVALID / case / f"{stage}-results.json", run / f"{stage}-results.json")
    rule_errors = [e for e in _artifacts(run)["errors"] if e["code"] == "RULE_VIOLATION" and e["contract"] == RULE]
    assert rule_errors, case
    assert all(e["artifact"].endswith(f"{stage}-results.json") for e in rule_errors)
    for needle in needles:
        assert any(needle in e["message"] for e in rule_errors), (case, needle)


# --------------------------------------------------------------------------
# In-test mutations of the results JSON
# --------------------------------------------------------------------------


def test_run_id_must_equal_the_migration_id(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d.update(run_id="9999-0000"))
    assert _has(_results_errors("migrate", run), "run_id differs from migration_id")


def test_a_row_needs_one_of_the_four_status_words(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["connectivity_checks"][0].update(status="mostly fine"))
    assert _has(_results_errors("mobilize", run), "connectivity_checks[0] needs a status, one of: verified, not verified live, not checked, failed")


def test_a_not_verified_live_row_needs_a_reason(tmp_path):
    run = _copy("fast-path-offline", tmp_path / "run")

    def change(d):
        d["connectivity_checks"][2].pop("reason", None)

    _mutate(run, "mobilize", change)
    assert _has(_results_errors("mobilize", run), "connectivity_checks[2] is not verified live but has no reason")


def test_a_verified_row_needs_recorded_at_in_iso_format(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["resources"][1].update(recorded_at="yesterday"))
    assert _has(_results_errors("mobilize", run), "resources[1] recorded_at is not an ISO 8601 timestamp")
    _mutate(run, "mobilize", lambda d: d["resources"][1].pop("recorded_at"))
    assert _has(_results_errors("mobilize", run), "resources[1] is verified but has no recorded_at")


def test_an_incident_is_its_own_evidence(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    assert "source" not in _read(run / "migrate-results.json")["incidents"][0]
    assert _results_errors("migrate", run) == []


def test_ready_for_migrate_needs_verified_network_consent(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["decisions"]["network_consent"].update(status="not checked", reason="Asked later")

    _mutate(run, "mobilize", change)
    assert _has(_results_errors("mobilize", run), "ready_for_migrate needs decisions.network_consent verified")


def test_a_parity_difference_needs_a_skipped_item_or_a_blocked_verdict(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["schema"]["parity"][2].update(target=11))
    assert _has(_results_errors("mobilize", run), "schema.parity[2] (indexes) differs between source and target")

    def skip(d):
        d["schema"]["skipped"].append({"item": "indexes on the audit table", "reason": "Rebuilt after the load"})

    _mutate(run, "mobilize", skip)
    assert not _has(_results_errors("mobilize", run), "schema.parity[2]")


def test_parity_table_count_must_match_the_inventory_unless_explained(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["schema"]["parity"][0].update(source=6, target=6))
    assert _has(_results_errors("mobilize", run), "counts 6 source tables but source-inventory.json lists 7")
    _mutate(run, "mobilize", lambda d: d["schema"].update(parity_difference_note="One table is created at cutover"))
    assert not _has(_results_errors("mobilize", run), "source-inventory.json lists")


def test_dms_is_required_for_a_dms_path(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["decisions"]["replication"].update(dms=None))
    assert _has(_results_errors("mobilize", run), "decisions.replication.dms is required when the method is online-dms or hybrid")


def test_replication_method_must_equal_the_chosen_path(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["decisions"]["replication"].update(method="offline", dms=None))
    assert _has(_results_errors("mobilize", run), "decisions.replication.method differs from decisions.path in preferences.json")


def test_migrate_complete_needs_every_cutover_step_verified(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["cutover"]["steps"][1].update(status="not checked", reason="Skipped")

    _mutate(run, "migrate", change)
    assert _has(_results_errors("migrate", run), "cutover step Final sync check is not verified")


def test_migrate_complete_needs_a_stabilization_status(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["stabilization"].update(status="soon"))
    assert _has(_results_errors("migrate", run), "a complete verdict needs stabilization.status")


@pytest.mark.parametrize("path", ["tables[0]", "application.refactor", "cutover.steps[0]", "rollback.rehearsal"])
def test_migrate_complete_rejects_a_failed_evidence_row(path, tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    def change(d):
        node = d
        for part in re.findall(r"[^.\[\]]+", path):
            node = node[int(part)] if part.isdigit() else node.setdefault(part, {})
        node["status"] = "failed"
    _mutate(run, "migrate", change)
    errors = _results_errors("migrate", run)
    assert _has(errors, path + " is failed, so the verdict cannot be complete"), errors


def test_migrate_complete_allows_a_failed_source_cleanup_row_and_a_recovered_incident(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    def change(d):
        d["source_cleanup"][0]["status"] = "failed"
        d.setdefault("incidents", []).append({"what": "Connection reset during load", "status": "failed", "source": "task log, resumed"})
    _mutate(run, "migrate", change)
    errors = [e for e in _results_errors("migrate", run) if "is failed, so the verdict cannot be complete" in e]
    assert errors == []


def test_not_complete_verdict_allows_a_failed_evidence_row(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    def change(d):
        d["cdc_test"]["status"] = "failed"
        d["verdict"].update(outcome="not_complete", reason="CDC test failed")
    _mutate(run, "migrate", change)
    assert not _has(_results_errors("migrate", run), "is failed")


def test_not_complete_verdict_allows_a_table_that_does_not_match(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["tables"][0]["target_count"] = 2
        d["verdict"].update(outcome="not_complete", reason="Table 1 differs")

    _mutate(run, "migrate", change)
    _edit_text(run / ".phase-status.json", lambda t: t.replace('"migrate": "completed"', '"migrate": "in_progress"'))
    assert _results_errors("migrate", run) == []


def test_a_suspended_table_also_needs_a_decoded_conclusion(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["tables"][0].update(dms_validation="Suspended"))
    assert _has(_results_errors("migrate", run), "tables[0] (app_table_1) has DMS validation Suspended but no decoded conclusion")


def test_rolled_back_needs_a_verified_rollback(tmp_path):
    run = _copy("rehearsal-rolled-back", tmp_path / "run")
    assert _results_errors("migrate", run) == []

    def change(d):
        d["rollback"]["rehearsal"].update(status="not checked", reason="Not run")
        for step in d["cutover"]["steps"]:
            if step["status"] == "verified":
                step.update(status="not checked", reason="Not run")

    _mutate(run, "migrate", change)
    assert _has(_results_errors("migrate", run), "a rolled_back verdict needs a verified rollback step")


def test_modernize_cost_status_follows_the_observed_figure(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "modernize", lambda d: d["cost"].update(status="measured"))
    assert _has(_results_errors("modernize", run), "observed_monthly_usd is null, so cost.status must be not measured")
    _mutate(run, "modernize", lambda d: d["cost"].update(status="not measured", observed_monthly_usd=88))
    assert _has(_results_errors("modernize", run), "observed_monthly_usd is recorded, so cost.status must be measured")


def test_modernize_complete_has_no_pending_or_unexplained_deferred_rows(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "modernize", lambda d: d["checklist"][0].update(state="pending"))
    assert _has(_results_errors("modernize", run), "checklist[0] (statistics) is still pending")
    _mutate(run, "modernize", lambda d: d["checklist"][0].update(state="done"))
    _mutate(run, "modernize", lambda d: d["decommission"][2].update(deferred_reason=""))
    assert _has(_results_errors("modernize", run), "decommission[2] (Supabase source database) is deferred but has no deferred_reason")


def test_modernize_complete_has_no_failed_row(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "modernize", lambda d: d["checklist"][1].update(status="failed"))
    assert _has(_results_errors("modernize", run), "checklist[1] (pg_stat_statements) is failed")


def test_labour_estimates_are_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "modernize", lambda d: d["open_items"].append("Plan for 3 engineer-days of tuning"))
    assert _has(_results_errors("modernize", run), "open_items[1] holds a labour or staffing estimate")


def test_banned_phrases_and_ipv6_claims_are_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    banned = "Ki" + "ro Po" + "wer"
    claim = "Au" + "rora cannot make outbound IP" + "v6 connections"
    _mutate(run, "modernize", lambda d: d["open_items"].extend([f"Use the {banned} setup", claim]))
    errors = _results_errors("modernize", run)
    assert _has(errors, "holds a phrase that must not appear in a report")
    assert _has(errors, "makes a claim about IPv6 support")
    assert not any(banned in message or claim in message for message in errors)


def test_dates_must_be_iso(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["stabilization"].update(ends_on="19 May"))
    assert _has(_results_errors("migrate", run), "stabilization.ends_on must be an ISO 8601 date")
    _mutate(run, "migrate", lambda d: d["stabilization"].update(ends_on="2026-05-19"))
    _mutate(run, "migrate", lambda d: d.update(generated_at="12 May 2026"))
    assert _has(_results_errors("migrate", run), "generated_at must be an ISO 8601 timestamp")


def test_the_account_id_of_the_target_may_stand_alone(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["resources"][0].update(purpose="Migration target in account 111122223333"))
    assert not _has(_results_errors("mobilize", run), "bare 12-digit number")


def test_account_ids_inside_arns_are_allowed(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    assert "arn:aws:rds:us-east-1:111122223333" in (run / "mobilize-results.json").read_text(encoding="utf-8")
    assert not _has(_results_errors("mobilize", run), "bare 12-digit number")


def test_missing_and_malformed_results_files_are_reported_not_raised(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    assert _has(_results_errors("migrate", run), "migrate-results.json is missing")
    (run / "migrate-results.json").write_text("{not json", encoding="utf-8")
    assert _has(_results_errors("migrate", run), "migrate-results.json is not valid JSON")
    (run / "migrate-results.json").write_text("[]", encoding="utf-8")
    assert _has(_results_errors("migrate", run), "must hold a JSON object")
    (run / "migrate-results.json").write_text("{}", encoding="utf-8")
    assert _results_errors("migrate", run)


def test_wrong_types_never_crash_the_validator(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    for stage in STAGES:
        _write(run / f"{stage}-results.json", {"schema_version": 1, "stage": stage, "tables": 5, "resources": "x", "checklist": {}, "verdict": []})
        errors = _results_errors(stage, run)
        assert errors
        result = _cli(stage, run, "--results-only")
        assert result.returncode == 1 and "Traceback" not in result.stderr


# --------------------------------------------------------------------------
# Secrets are never echoed
# --------------------------------------------------------------------------


def test_a_secret_value_is_never_echoed_by_the_cli(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["checklist"][0]["detail"] = f"Used {FAKE_KEY}"
        d["checklist"][1]["changed"] = "password=" + "Hunter2" + "Value99"
        d["checklist"][2][FAKE_KEY] = "x"
        d["checklist"][3]["name"] = "postgresql://admin:" + "S3cretPass99" + "@db.example.internal:5432/app"

    _mutate(run, "modernize", change)
    result = _cli("modernize", run, "--results-only")
    assert result.returncode == 1
    output = result.stdout + result.stderr
    for secret in (FAKE_KEY, "Hunter2" + "Value99", "S3cretPass99"):
        assert secret not in output
    assert "possible secret (aws-access-key-id)" in output
    assert "possible secret (credential-like assignment)" in output
    assert "possible secret (postgres-uri-with-password)" in output


def test_a_secrets_manager_arn_in_the_results_is_not_read_as_a_secret_value(tmp_path):
    run = _copy("complete-run", tmp_path / "run", reports=False)
    arn = "arn:aws:secretsmanager:us-east-1:111122223333:" + "secret:rds!cluster-0a1b2c3d-1111-2222-3333-444455556666-AbCdEf"
    def change(d):
        d["resources"][0]["arn"] = arn
    _mutate(run, "mobilize", change)
    errors = _results_errors("mobilize", run)
    assert not [e for e in errors if "possible secret" in e], errors
    def leak(d):
        d["resources"][0]["purpose"] = "pass" + "word = " + "correcthorsebattery"
    _mutate(run, "mobilize", leak)
    assert _has(_results_errors("mobilize", run), "possible secret (credential-like assignment)")
def test_a_secret_in_a_report_file_is_reported_without_its_value(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "modernize-report.html", lambda t: t.replace("<footer>", f"<p>{FAKE_KEY}</p><footer>", 1))
    _edit_text(run / "modernize-report.md", lambda t: t + f"\nkey {FAKE_KEY}\n")
    result = _cli("modernize", run)
    assert result.returncode == 1
    assert FAKE_KEY not in result.stdout + result.stderr
    assert "possible secret (aws-access-key-id) in modernize-report.html" in result.stderr
    assert "possible secret (aws-access-key-id) in modernize-report.md" in result.stderr


def test_a_secret_in_a_table_cell_is_redacted_in_a_parity_message(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "modernize-report.md", lambda t: t.replace("Table statistics", f"Table {FAKE_KEY}", 1))
    result = _cli("modernize", run)
    assert FAKE_KEY not in result.stdout + result.stderr


# --------------------------------------------------------------------------
# Report mutations
# --------------------------------------------------------------------------


def _strict_errors(stage: str, run: Path) -> list:
    return validator.validate_report(stage, run)


def test_a_figure_changed_in_the_html_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "migrate-report.html", lambda t: t.replace('<td class="num">10</td>', '<td class="num">11</td>', 1))
    errors = _strict_errors("migrate", run)
    assert _has(errors, "migrate-report.html differs from a fresh render of migrate-results.json")
    assert _has(errors, "figures differ from migrate-report.html")
    assert _has(errors, "migrate-report.md: table")


def test_a_figure_changed_in_the_markdown_twin_only_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "migrate-report.md", lambda t: t.replace("| 10 |", "| 11 |", 1))
    errors = _strict_errors("migrate", run)
    assert _has(errors, "migrate-report.md differs from a fresh render of migrate-results.json")
    assert not _has(errors, "migrate-report.html differs")
    assert _has(errors, "figures differ from migrate-report.html")
    assert _has(errors, "column 2 differs from migrate-report.html")


def test_a_removed_section_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "migrate-report.html", lambda t: re.sub(r'<section id="rollback">.*?</section>\n', "", t, flags=re.S))
    errors = _strict_errors("migrate", run)
    assert _has(errors, "sections must be summary, path-timeline")
    assert _has(errors, "(missing: rollback)")
    assert _has(errors, "a contents link does not point at a section (#rollback)")


def test_a_broken_toc_anchor_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "migrate-report.html", lambda t: t.replace('href="#cutover"', 'href="#nowhere"', 1))
    errors = _strict_errors("migrate", run)
    assert _has(errors, "a contents link does not point at a section (#nowhere)")
    assert _has(errors, "the contents must link every section, in order")


def test_a_css_custom_property_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "mobilize-report.html", lambda t: t.replace("</style>", ".x { color: var(--x); }\n</style>", 1))
    errors = _strict_errors("mobilize", run)
    assert _has(errors, "CSS custom properties and var()")
    assert _has(errors, "mobilize-report.html differs from a fresh render")


def test_a_script_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "modernize-report.html", lambda t: t.replace("</body>", "<script>run()</script></body>", 1))
    errors = _strict_errors("modernize", run)
    assert _has(errors, "the report must not contain <script>")


def test_an_external_link_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "modernize-report.html", lambda t: t.replace("</head>", '<link rel="stylesheet" href="https://example.invalid/x.css"></head>', 1))
    errors = _strict_errors("modernize", run)
    assert _has(errors, "the report must not contain <link>")


def test_html_tags_in_the_markdown_twin_are_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "modernize-report.md", lambda t: t + "<b>x</b>\n")
    assert _has(_strict_errors("modernize", run), "modernize-report.md: must not contain HTML tags")


def test_a_stale_report_after_the_results_change_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["verdict"].update(reason="Changed after the report was rendered"))
    errors = validator.validate("migrate", run)
    assert _has(errors, "migrate-report.html differs from a fresh render of migrate-results.json")
    assert _has(errors, "migrate-report.md differs from a fresh render of migrate-results.json")
    assert "re-run render-stage-report.py" in " ".join(errors)


def test_rendering_again_clears_the_stale_error(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["verdict"].update(reason="Changed after the report was rendered"))
    assert validator.validate("migrate", run)
    renderer = SKILL_DIR / "scripts" / "render-stage-report.py"
    done = subprocess.run([sys.executable, str(renderer), "--stage", "migrate", "--migration-dir", str(run)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert validator.validate("migrate", run) == []


def test_a_banned_phrase_in_a_report_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    banned = "Ki" + "ro Po" + "wer"
    _edit_text(run / "modernize-report.md", lambda t: t + f"\n{banned}\n")
    errors = _strict_errors("modernize", run)
    assert _has(errors, "modernize-report.md: holds a phrase that must not appear in a report")
    assert not any(banned in message for message in errors)


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def test_cli_exit_codes_and_streams(tmp_path):
    ok = _cli("migrate", FIXTURES / "complete-run")
    assert (ok.returncode, ok.stderr) == (0, "")
    bad = _cli("migrate", tmp_path / "missing")
    assert bad.returncode == 1
    assert bad.stdout == ""
    assert bad.stderr.startswith("REPORT_FAIL | stage=migrate | errors=1\n  - migration directory ")
    usage = subprocess.run([sys.executable, str(SCRIPT), "--stage", "bogus", "--migration-dir", "."], capture_output=True, text=True)
    assert usage.returncode == 2
    assert "Traceback" not in usage.stderr


def test_cli_does_not_write_into_the_migration_directory(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    before = sorted((p.name, p.read_bytes()) for p in run.iterdir())
    for stage in STAGES:
        _cli(stage, run)
    assert before == sorted((p.name, p.read_bytes()) for p in run.iterdir())


# --------------------------------------------------------------------------
# validate-artifacts.py integration
# --------------------------------------------------------------------------


def test_rule_is_registered_on_the_three_results_artifacts():
    manifest = _read(MANIFEST)["skills"]["supabase-to-aws"]
    for stage in STAGES:
        entry = manifest[f"{stage}-results.json"]
        assert entry["rules"] == [RULE]
        assert entry["_rules_why"]
    spec = importlib.util.spec_from_file_location("validate_artifacts_stage", ARTIFACTS)
    module = importlib.util.module_from_spec(spec)
    sys.modules["validate_artifacts_stage"] = module
    spec.loader.exec_module(module)
    assert RULE in module.RULES


def test_self_check_and_fixtures_pass_with_the_rule():
    for args in (["--self-check"], ["--fixtures"]):
        result = subprocess.run([sys.executable, str(ARTIFACTS), *args], capture_output=True, text=True, cwd=str(PLUGIN_ROOT))
        assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("fixture", FIXTURE_DIRS)
def test_validate_artifacts_passes_each_fixture_run_dir(fixture):
    report = _artifacts(FIXTURES / fixture)
    assert report["errors"] == []


def test_rule_checks_the_report_files_only_when_they_exist(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _edit_text(run / "migrate-report.html", lambda t: t.replace('<td class="num">10</td>', '<td class="num">11</td>', 1))
    assert any("differs from a fresh render" in e["message"] for e in _artifacts(run)["errors"])
    (run / "migrate-report.html").unlink()
    assert [e for e in _artifacts(run)["errors"]] == []


def test_a_stale_report_is_a_rule_violation_naming_the_rule(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "modernize", lambda d: d["open_items"].append("One more item"))
    errors = _artifacts(run)["errors"]
    assert errors
    assert {e["code"] for e in errors} == {"RULE_VIOLATION"}
    assert {e["contract"] for e in errors} == {RULE}


def test_a_legacy_run_dir_without_results_is_untouched(tmp_path):
    run = tmp_path / "legacy"
    shutil.copytree(PLAN_GATE, run)
    assert not list(run.glob("*-results.json"))
    report = _artifacts(run)
    assert not [e for e in report["errors"] if e["contract"] == RULE]
    assert report["errors"] == []


def test_a_phase_marked_completed_with_a_blocked_verdict_is_reported_by_the_rule(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    shutil.copy2(INVALID / "blocked-with-phase-completed" / "mobilize-results.json", run / "mobilize-results.json")
    messages = [e["message"] for e in _artifacts(run)["errors"] if e["contract"] == RULE]
    assert any("marks mobilize completed but the verdict is blocked" in m for m in messages)


# --------------------------------------------------------------------------
# Gates for complete and ready_for_migrate (fix round)
# --------------------------------------------------------------------------


def _unverified(row: dict, status: str, reason: str) -> None:
    """Turn an evidence row into an unverified one: a reason replaces source and recorded_at."""
    row.pop("source", None)
    row.pop("recorded_at", None)
    row.update(status=status, reason=reason)


def test_migrate_complete_needs_every_table_row_verified(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        for table in d["tables"]:
            _unverified(table, "not verified live", "The counts were not read in this session")

    _mutate(run, "migrate", change)
    errors = _results_errors("migrate", run)
    assert sum("every table row needs status verified" in e for e in errors) == 7, errors
    assert not any("has no reason" in e for e in errors)


def test_one_table_row_that_is_not_verified_live_blocks_complete(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: _unverified(d["tables"][3], "not verified live", "Not read"))
    errors = _results_errors("migrate", run)
    assert _has(errors, "tables[3] (app_table_4) is not verified live, so the verdict cannot be complete")


def test_migrate_complete_needs_the_application_refactor_and_the_preview_recorded(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        _unverified(d["application"]["refactor"], "not checked", "No refactor was run")
        d["application"]["preview"].pop("constraint_error")
        d["application"]["preview"].update(status="not checked", reason="No preview deployment")

    _mutate(run, "migrate", change)
    errors = _results_errors("migrate", run)
    assert _has(errors, "a complete verdict needs application.refactor recorded as verified or not verified live")
    assert _has(errors, "a complete verdict needs application.preview recorded as verified or not verified live, or a verified connection test in cutover.steps")


def test_a_verified_connection_step_stands_in_for_the_preview(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    _mutate(run, "migrate", lambda d: d["application"]["preview"].pop("constraint_error"))
    assert _has(_results_errors("migrate", run), "a complete verdict needs application.preview recorded")
    _mutate(run, "migrate", lambda d: d["cutover"]["steps"][3].update(step="Test the application connection to the target"))
    assert _results_errors("migrate", run) == []


def test_not_complete_verdict_allows_unverified_tables_and_application(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["verdict"].update(outcome="not_complete", reason="Evidence is missing")
        for table in d["tables"]:
            _unverified(table, "not checked", "Not read")
        _unverified(d["application"]["refactor"], "not checked", "Not run")

    _mutate(run, "migrate", change)
    assert not _has(_results_errors("migrate", run), "cannot be complete")
    _mutate(run, "migrate", lambda d: d["verdict"].update(outcome="complete", reason="Evidence recorded"))
    assert _has(_results_errors("migrate", run), "every table row needs status verified")


def test_ready_for_migrate_on_a_dms_path_needs_the_target_and_both_endpoint_tests(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["resources"] = []
        d["connectivity_checks"] = []
        _unverified(d["pilot"], "not checked", "Decision 9: small, simple database; pilot skipped")
        d["pilot"]["ran"] = False

    _mutate(run, "mobilize", change)
    errors = _results_errors("mobilize", run)
    assert _has(errors, "ready_for_migrate needs a verified target database row in resources")
    assert _has(errors, "needs a verified DMS source endpoint test")
    assert _has(errors, "needs a verified DMS target endpoint test")
    assert not _has(errors, "needs pilot verified")


def test_ready_for_migrate_on_a_dms_path_with_one_endpoint_test_is_rejected(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["connectivity_checks"] = [c for c in d["connectivity_checks"] if c["name"] != "DMS target endpoint test"]

    _mutate(run, "mobilize", change)
    errors = _results_errors("mobilize", run)
    assert _has(errors, "needs a verified DMS target endpoint test")
    assert not _has(errors, "needs a verified DMS source endpoint test")


def test_an_endpoint_test_that_is_not_verified_does_not_count(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        for check in d["connectivity_checks"]:
            if check["kind"] == "dms_connection":
                _unverified(check, "not verified live", "Not run")

    _mutate(run, "mobilize", change)
    errors = _results_errors("mobilize", run)
    assert _has(errors, "needs a verified DMS source endpoint test") and _has(errors, "needs a verified DMS target endpoint test")


def test_ready_for_migrate_on_a_dms_path_needs_a_verified_pilot_or_a_recorded_skip(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: _unverified(d["pilot"], "not verified live", "Not run live"))
    assert _has(_results_errors("mobilize", run), "ready_for_migrate on a DMS path needs pilot verified, a Decision 9 skip")

    def skip(d):
        _unverified(d["pilot"], "not checked", "Decision 9: small, simple database; pilot skipped")
        d["pilot"]["ran"] = False

    _mutate(run, "mobilize", skip)
    assert _results_errors("mobilize", run) == []
    assert validator._pilot_state({"ran": False, "status": "not checked", "reason": "Decision 9: small, simple database"}) == "skipped"
    assert validator._pilot_state({"ran": False, "status": "not checked", "reason": "First Migrate load", "deferred_to": "migrate"}) == "deferred"
    assert validator._pilot_state({"ran": False, "status": "not checked", "reason": ""}) == "missing"


def _defer_pilot(d):
    _unverified(d["pilot"], "not checked", "The DMS pilot is the first Migrate load on a table subset")
    d["pilot"].update(ran=False, deferred_to="migrate")


def test_a_pilot_deferred_to_migrate_passes_mobilize_and_the_decision_9_skip_stays_distinct(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", _defer_pilot)
    assert _results_errors("mobilize", run) == []
    assert not any(e["code"] == "UNKNOWN_KEY" for e in _artifacts(run)["errors"])

    def skip(d):
        _unverified(d["pilot"], "not checked", "Decision 9: small, simple database; pilot skipped")
        d["pilot"]["ran"] = False
        d["pilot"].pop("deferred_to", None)

    _mutate(run, "mobilize", skip)
    assert "deferred_to" not in _read(run / "mobilize-results.json")["pilot"]
    assert _results_errors("mobilize", run) == []


def test_a_complete_verdict_on_a_dms_path_needs_the_deferred_pilot_to_have_run(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    assert _results_errors("migrate", run) == []
    _mutate(run, "mobilize", _defer_pilot)
    errors = _results_errors("migrate", run)
    assert _has(errors, "a complete verdict on a DMS path needs the pilot load recorded")
    assert _has(errors, "still deferred to Migrate")

    def ran(d):
        d["pilot"] = {"ran": True, "scope": "Pilot subset", "tables": ["app_table_6"], "duration_seconds": 30, "status": "verified",
                      "source": "DMS task statistics", "recorded_at": "2026-05-12T12:00:00Z"}

    _mutate(run, "mobilize", ran)
    assert _results_errors("migrate", run) == []


@pytest.mark.parametrize("damage", ["missing", "not json", "not an object"])
def test_a_complete_dms_verdict_needs_a_readable_mobilize_results_file(tmp_path, damage):
    run = _copy("complete-run", tmp_path / "run")
    assert _results_errors("migrate", run) == []
    target = run / "mobilize-results.json"
    if damage == "missing":
        target.unlink()
    else:
        target.write_text("{not json" if damage == "not json" else "[]", encoding="utf-8")
    errors = _results_errors("migrate", run)
    assert _has(errors, "a complete verdict on a DMS path needs mobilize-results.json in the run folder as valid JSON")
    assert _has(errors, "the pilot is enforced at Migrate")
def test_a_missing_mobilize_results_file_is_not_an_error_off_the_dms_paths_or_for_not_complete(tmp_path):
    offline = _copy("fast-path-offline", tmp_path / "offline")
    (offline / "mobilize-results.json").unlink()
    assert not _has(_results_errors("migrate", offline), "needs mobilize-results.json")
    dms = _copy("complete-run", tmp_path / "dms")
    (dms / "mobilize-results.json").unlink()
    # Same run, same missing file: a complete verdict is refused (the 5377f2c validator returns no error here) and a not_complete verdict is not.
    assert _has(_results_errors("migrate", dms), "needs mobilize-results.json")
    _mutate(dms, "migrate", lambda d: d["verdict"].update(outcome="not_complete"))
    assert not _has(_results_errors("migrate", dms), "needs mobilize-results.json")
def test_the_pilot_check_in_migrate_applies_to_dms_paths_only(tmp_path):
    run = _copy("fast-path-offline", tmp_path / "run")
    mobilize = _read(run / "mobilize-results.json")
    mobilize["pilot"] = {"ran": False, "status": "not checked", "reason": "Offline path", "deferred_to": "migrate"}
    _write(run / "mobilize-results.json", mobilize)
    assert not _has(_results_errors("migrate", run), "pilot load")
    dms = _copy("complete-run", tmp_path / "dms")
    _mutate(dms, "mobilize", _defer_pilot)
    assert _has(_results_errors("migrate", dms), "pilot load")


def test_one_row_that_names_both_endpoints_counts_for_neither_side(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["connectivity_checks"] = [c for c in d["connectivity_checks"] if c["name"] != "DMS target endpoint test"]
        for check in d["connectivity_checks"]:
            if check["kind"] == "dms_connection":
                check["name"] = "DMS endpoint test (source and target)"

    _mutate(run, "mobilize", change)
    errors = _results_errors("mobilize", run)
    assert _has(errors, "needs a verified DMS source endpoint test") and _has(errors, "needs a verified DMS target endpoint test")


def test_a_resource_row_that_is_not_a_database_does_not_count_as_the_target(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        for row in d["resources"]:
            if row["type"] == "aurora-cluster":
                row["type"] = "aurora-cluster-parameter-group"
        d["resources"].append({"type": "rds-subnet-group", "name": "example-subnets", "state": "created", "status": "verified",
                               "source": "aws rds describe-db-subnet-groups", "recorded_at": "2026-05-12T10:00:00Z"})

    _mutate(run, "mobilize", change)
    assert _has(_results_errors("mobilize", run), "ready_for_migrate needs a verified target database row in resources")


@pytest.mark.parametrize("step", ["Disconnect the replication", "Reconnect replication to the source"])
def test_a_disconnect_or_reconnect_step_is_not_a_connection_test(tmp_path, step):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "migrate", lambda d: d["application"]["preview"].pop("constraint_error"))
    _mutate(run, "migrate", lambda d: d["cutover"]["steps"][3].update(step=step))
    assert _has(_results_errors("migrate", run), "a complete verdict needs application.preview recorded")


def test_ready_for_migrate_needs_a_verified_schema_and_target_on_every_path(tmp_path):
    run = _copy("fast-path-offline", tmp_path / "run")

    def change(d):
        _unverified(d["schema"]["applied"], "not checked", "Schema not applied")
        d["resources"][0].update(state="deleted")

    _mutate(run, "mobilize", change)
    errors = _results_errors("mobilize", run)
    assert _has(errors, "ready_for_migrate needs schema.applied verified")
    assert _has(errors, "ready_for_migrate needs a verified target database row in resources")
    assert not _has(errors, "DMS")


def test_ready_for_migrate_needs_decisions_target(tmp_path):
    run = _copy("fast-path-offline", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: d["decisions"].pop("target"))
    assert _has(_results_errors("mobilize", run), "ready_for_migrate needs decisions.target")


def test_a_blocked_verdict_does_not_need_the_ready_evidence(tmp_path):
    run = _copy("complete-run", tmp_path / "run")

    def change(d):
        d["verdict"].update(outcome="blocked", reason="Endpoint tests are missing")
        d["connectivity_checks"] = []

    _mutate(run, "mobilize", change)
    assert not _has(_results_errors("mobilize", run), "ready_for_migrate needs")
    _mutate(run, "mobilize", lambda d: d["verdict"].update(outcome="ready_for_migrate", reason="All verified"))
    assert _has(_results_errors("mobilize", run), "needs a verified DMS source endpoint test")


def test_a_not_checked_row_with_a_reason_passes_the_shape_check_on_schema_applied_and_tables(tmp_path):
    run = _copy("complete-run", tmp_path / "run")
    _mutate(run, "mobilize", lambda d: _unverified(d["schema"]["applied"], "not checked", "The user applied the schema"))
    _mutate(run, "migrate", lambda d: _unverified(d["tables"][0], "not verified live", "Counts not read"))
    paths = [e["path"] for e in _artifacts(run)["errors"] if e["code"] == "UNKNOWN_KEY"]
    assert paths == []


# --------------------------------------------------------------------------
# Script hygiene
# --------------------------------------------------------------------------


@pytest.mark.parametrize("path", [SCRIPT, ARTIFACTS])
def test_scripts_parse_as_python_3_9(path):
    ast.parse(path.read_text(encoding="utf-8"), filename=str(path), feature_version=(3, 9))


def test_validator_is_under_the_size_budget():
    assert len(SCRIPT.read_text(encoding="utf-8").splitlines()) < 800


def test_validator_uses_only_the_standard_library():
    tree = ast.parse(SCRIPT.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    if hasattr(sys, "stdlib_module_names"):
        assert imported <= set(sys.stdlib_module_names)
    assert "pytest" not in imported
