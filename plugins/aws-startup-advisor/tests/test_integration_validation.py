"""scripts/integration-validation.py writes integration-validation.json for combined runs and splices its report section."""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script paths
import sys
from pathlib import Path

import jsonschema
import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "scripts" / "integration-validation.py"
SCHEMA = json.loads((PLUGIN_ROOT / "scripts" / "contracts" / "integration-validation.schema.json").read_text(encoding="utf-8"))
GOLDEN = PLUGIN_ROOT / "fixtures" / "heroku-ai-combined" / "after-generate"
SHARED_VALIDATOR = PLUGIN_ROOT / "scripts" / "validate-migration-report.py"
HEROKU_VALIDATOR = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "scripts" / "validate-heroku-migration-report.py"
HOSTS = ("gcp-to-aws", "azure-to-aws", "heroku-to-aws")
RUN_ID = "3c7e9f21-8b4d-4a6e-9f02-5d1c8e7a4b36"
OUT = "integration-validation.json"
GUIDE = """# Migration Guide

## Prerequisites

Install Terraform.

## Cutover

Keep `AI_PROVIDER=source` until the infrastructure cutover passes verification, then follow the AI plan phases.

## Rollback

Revert DNS. For the AI track, set `AI_PROVIDER=source` and reload the service.
"""
BASELINE = 'resource "aws_cloudtrail" "main" {\n  name = "main"\n}\n'


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *map(str, args)], capture_output=True, text=True, check=False)  # nosec B603


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _set_region(run_dir: Path, host: str, region: str) -> None:
    prefs = _json(run_dir / "preferences.json")
    if host == "gcp-to-aws":
        prefs.setdefault("design_constraints", {})["target_region"] = {"value": region, "chosen_by": "user"}
    elif host == "azure-to-aws":
        prefs["global"]["target_region"] = {"value": region, "disposition": "CONFIRMED"}
    else:
        prefs["global"]["target_region"] = region
    _dump(run_dir / "preferences.json", prefs)


def _combined(tmp_path: Path, host: str = "heroku-to-aws") -> Path:
    run_dir = tmp_path / "run"
    shutil.copytree(GOLDEN, run_dir)
    _dump(run_dir / "validation-report.json", {"$schema": "validation-report/v2", "status": "passed", "policy_status": "POLICY_OK"})
    if host == "gcp-to-aws":
        _dump(run_dir / "generation-infra.json", {"phase": "generate", "migration_plan": {"phases": []}})
    (run_dir / "terraform").mkdir()
    (run_dir / "terraform" / "baseline.tf").write_text(BASELINE, encoding="utf-8")
    (run_dir / "MIGRATION_GUIDE.md").write_text(GUIDE, encoding="utf-8")
    _set_region(run_dir, host, "us-east-1")
    return run_dir


def _write(run_dir: Path, host: str = "heroku-to-aws") -> tuple[subprocess.CompletedProcess[str], dict]:
    result = _run(SCRIPT, "write", run_dir, "--host", host)
    return result, json.loads(result.stdout or "{}")


def _edit_copy(run_dir: Path, name: str, edit) -> None:
    path = run_dir / name
    if name.endswith(".json"):
        data = _json(path)
        edit(data)
        _dump(path, data)
    else:
        path.write_text(edit(path.read_text(encoding="utf-8")), encoding="utf-8")
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["artifacts"][name] = _sha(path)
    _dump(run_dir / "ai-handoff.json", handoff)


def _edit_profile(run_dir: Path, edit) -> None:
    for name in ("ai-workload-profile.json", "ai-workload-profile.neutral.json"):
        data = _json(run_dir / name)
        edit(data)
        _dump(run_dir / name, data)
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["assessment_profile_digest"] = "sha256:" + _sha(run_dir / "ai-workload-profile.neutral.json")
    _dump(run_dir / "ai-handoff.json", handoff)


def _failed(out: dict) -> dict[str, set[str]]:
    parts: dict[str, set[str]] = {}
    for item in out["failures"]:
        parts.setdefault(item["part"], set()).add(item["reason"])
    return parts


def _schema_valid(run_dir: Path) -> dict:
    data = _json(run_dir / OUT)
    jsonschema.validate(data, SCHEMA)
    return data


@pytest.mark.parametrize("host", HOSTS)
def test_a_combined_run_writes_a_passed_file_that_matches_the_schema(host, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path, host)
    result, out = _write(run_dir, host)
    assert result.returncode == 0, result.stdout + result.stderr
    assert out["mode"] == "combined" and out["verdict"] == "passed" and out["failures"] == []
    data = _schema_valid(run_dir)
    assert data["run_id"] == RUN_ID and data["verdict"] == "passed"
    infra = data["track_results"]["infrastructure"]["references"]
    assert ("generation-infra.json" in infra) is (host == "gcp-to-aws")
    assert all(part["verdict"] == "passed" for part in data["checks"].values())


def test_a_rerun_rewrites_the_same_bytes(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    first = (run_dir / OUT).read_bytes()
    _write(run_dir)
    assert (run_dir / OUT).read_bytes() == first


def _no_profile(run_dir: Path) -> None:
    (run_dir / "ai-workload-profile.json").unlink()


def _deferred(run_dir: Path) -> None:
    _dump(run_dir / "ai-handoff.json", {"profile_digest": "sha256:x", "status": "deferred", "reason": "user_chose_infra_only"})


def _no_infra(run_dir: Path) -> None:
    (run_dir / "aws-design.json").unlink()


def _traditional_ml(run_dir: Path) -> None:
    data = _json(run_dir / "ai-workload-profile.json")
    data["summary"] = {"ai_source": "other"}
    _dump(run_dir / "ai-workload-profile.json", data)


def _billing_only(run_dir: Path) -> None:
    (run_dir / "aws-design.json").rename(run_dir / "aws-design-billing.json")


@pytest.mark.parametrize(("host", "change", "mode"), [
    ("heroku-to-aws", _no_profile, "infra_only"),
    ("gcp-to-aws", _deferred, "infra_only"),
    ("azure-to-aws", _no_infra, "ai_only"),
    ("azure-to-aws", _traditional_ml, "traditional_ml"),
    ("gcp-to-aws", _billing_only, "billing_only"),
])
def test_a_run_that_is_not_combined_writes_nothing_and_removes_a_stale_file(host, change, mode, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path, host)
    _write(run_dir, host)
    assert (run_dir / OUT).is_file()
    change(run_dir)
    result, out = _write(run_dir, host)
    assert result.returncode == 0, result.stdout + result.stderr
    assert out["mode"] == mode and out["removed"] is True
    assert not (run_dir / OUT).exists()


def test_traditional_ml_is_an_azure_route_only(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path, "gcp-to-aws")
    _traditional_ml(run_dir)
    _, out = _write(run_dir, "gcp-to-aws")
    assert out["mode"] == "combined"


def _policy_fail(run_dir: Path) -> None:
    _dump(run_dir / "validation-report.json", {"$schema": "validation-report/v2", "status": "policy_failed", "policy_status": "POLICY_FAIL"})


def _not_utf8(run_dir: Path) -> None:
    (run_dir / "estimation-infra.json").write_bytes(b"\xff\xfe{")


def _nested(run_dir: Path) -> None:
    (run_dir / "aws-design.json").write_text("[" * 200_000, encoding="utf-8")


def _services_not_list(run_dir: Path) -> None:
    _dump(run_dir / "aws-design.json", {"phase": "design", "services": {"a": 1}})


def _copy_edited(run_dir: Path) -> None:
    path = run_dir / "ai-migration" / "iam-policy.json"
    path.write_text(path.read_text(encoding="utf-8").replace("InvokeModel\"", "InvokeModel\" "), encoding="utf-8")


def _copy_missing(run_dir: Path) -> None:
    (run_dir / "ai-migration" / "prompts.json").unlink()


def _pending(run_dir: Path) -> None:
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["pending_artifacts"] = {}
    _dump(run_dir / "ai-handoff.json", handoff)


def _through_estimate(run_dir: Path) -> None:
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["through"] = "estimate"
    _dump(run_dir / "ai-handoff.json", handoff)


def _escaping_copy(run_dir: Path) -> None:
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["artifacts"]["../outside.json"] = "0" * 64
    _dump(run_dir / "ai-handoff.json", handoff)


def _profile_changed(run_dir: Path) -> None:
    path = run_dir / "ai-workload-profile.neutral.json"
    path.write_text(path.read_text(encoding="utf-8") + "\n", encoding="utf-8")


def _region_changed(run_dir: Path) -> None:
    _set_region(run_dir, "heroku-to-aws", "us-west-2")


def _setup_region(run_dir: Path) -> None:
    _edit_copy(run_dir, "ai-migration/setup_bedrock.sh", lambda text: text.replace("REGION=us-east-1", "REGION=eu-west-1"))


def _regional_warning(run_dir: Path) -> None:
    _edit_copy(run_dir, "aws-design-ai.json", lambda d: d["regional_warnings"].append(
        {"service": "us.openai.gpt-5.6-terra", "target_region": "us-east-1", "nearest_available": "us-west-2", "impact": "x"}))


def _no_regional_validation(run_dir: Path) -> None:
    _edit_copy(run_dir, "aws-design-ai.json", lambda d: d["metadata"].pop("regional_validation"))


def _wildcard_action(run_dir: Path) -> None:
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][0].update(Action=["bedrock:*"]))


def _wildcard_resource(run_dir: Path) -> None:
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][0].update(Resource="*"))


def _not_action(run_dir: Path) -> None:
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][1].update(NotAction=["iam:*"]))


def _other_region_arn(run_dir: Path) -> None:
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][1].update(
        Resource=["arn:aws:bedrock:eu-west-1:ACCOUNT_ID:inference-profile/us.openai.gpt-5.6-terra"]))


def _other_partition_arn(run_dir: Path) -> None:
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][1].update(
        Resource=["arn:aws-us-gov:bedrock:us-east-1:ACCOUNT_ID:inference-profile/us.openai.gpt-5.6-terra"]))


def _access_key(run_dir: Path) -> None:
    key = "AKIA" + "Q" * 16
    _edit_copy(run_dir, "ai-migration/routes/gpt-4o__runtime-openai-cris__chat-completions.py", lambda text: text + f"\nKEY = '{key}'\n")


def _second_source_dropped(run_dir: Path) -> None:
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(
        {"provider": "google", "source_service": "gemini_api", "model_families": ["gemini"], "model_evidence": "observed",
         "models": ["gemini-2.5-flash"], "model_observations": []}))


def _upstream_dropped(run_dir: Path) -> None:
    _edit_profile(run_dir, lambda d: d.update(gateways=[{"product": "openrouter", "type": "llm_router", "upstream_evidence": "observed",
                                                          "upstreams": [
        {"provider": "openai", "source_service": "openai_api", "model_families": [{"family": "gpt", "model_evidence": "observed", "models": ["gpt-4o"]}]},
        {"provider": "google", "source_service": "vertex_ai", "model_families": [{"family": "gemini", "model_evidence": "observed", "models": ["gemini-1.5-pro"]}]}]}]))


def _empty_dashboards(run_dir: Path) -> None:
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["monitoring"].update(dashboards=[]))


def _no_cloudtrail(run_dir: Path) -> None:
    (run_dir / "terraform" / "baseline.tf").write_text('resource "aws_guardduty_detector" "main" {}\n', encoding="utf-8")


def _phase_order(run_dir: Path) -> None:
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["migration_plan"]["phases"][1].update(sequence=1))


def _phases_not_objects(run_dir: Path) -> None:
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["migration_plan"].update(phases=[42]))


def _dashboards_not_list(run_dir: Path) -> None:
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["monitoring"].update(dashboards="Requests"))


def _switch_default(run_dir: Path) -> None:
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["rollback_plan"].update(default_value="bedrock"))


def _cutover_missing(run_dir: Path) -> None:
    text = GUIDE.replace("Keep `AI_PROVIDER=source` until", "Wait until")
    (run_dir / "MIGRATION_GUIDE.md").write_text(text, encoding="utf-8")


def _rollback_missing(run_dir: Path) -> None:
    text = GUIDE.replace("For the AI track, set `AI_PROVIDER=source` and reload the service.", "")
    (run_dir / "MIGRATION_GUIDE.md").write_text(text, encoding="utf-8")


def _no_guide(run_dir: Path) -> None:
    (run_dir / "MIGRATION_GUIDE.md").unlink()


def _bedrock_line(run_dir: Path) -> None:
    data = _json(run_dir / "estimation-infra.json")
    data["projected_costs"]["breakdown"]["Amazon Bedrock"] = {"monthly": 20}
    _dump(run_dir / "estimation-infra.json", data)


def _bedrock_list_line(run_dir: Path) -> None:
    data = _json(run_dir / "estimation-infra.json")
    data["projected_costs"]["breakdown"] = [{"service": "Fargate", "monthly": 10}, {"service": "Bedrock tokens", "monthly": 20}]
    _dump(run_dir / "estimation-infra.json", data)


def _no_harness(run_dir: Path) -> None:
    handoff = _json(run_dir / "ai-handoff.json")
    del handoff["artifacts"]["ai-migration/test_comparison.py"]
    _dump(run_dir / "ai-handoff.json", handoff)


@pytest.mark.parametrize(("change", "expected"), [
    (_policy_fail, {"infrastructure": "infra_validation_not_passed", "validation_dependencies": "infra_validation_not_passed"}),
    (_not_utf8, {"infrastructure": "file_unreadable", "cost_estimate": "file_unreadable"}),
    (_nested, {"infrastructure": "file_unreadable", "data_flow": "file_unreadable"}),
    (_services_not_list, {"infrastructure": "infra_design_malformed", "data_flow": "infra_design_malformed"}),
    (_copy_edited, {"ai": "copy_changed"}),
    (_copy_missing, {"ai": "copy_missing"}),
    (_pending, {"ai": "handoff_incomplete"}),
    (_through_estimate, {"ai": "handoff_incomplete"}),
    (_escaping_copy, {"ai": "copy_path_invalid"}),
    (_profile_changed, {"ai": "profile_changed"}),
    (_region_changed, {"networking": "region_mismatch", "iam_and_secrets": "iam_region_mismatch"}),
    (_setup_region, {"networking": "region_mismatch"}),
    (_regional_warning, {"networking": "regional_warning"}),
    (_no_regional_validation, {"networking": "regional_validation_missing"}),
    (_wildcard_action, {"iam_and_secrets": "iam_unscoped"}),
    (_wildcard_resource, {"iam_and_secrets": "iam_unscoped"}),
    (_not_action, {"iam_and_secrets": "iam_unscoped"}),
    (_other_region_arn, {"iam_and_secrets": "iam_region_mismatch"}),
    (_other_partition_arn, {"iam_and_secrets": "iam_partition_mismatch"}),
    (_access_key, {"iam_and_secrets": "access_key_literal"}),
    (_second_source_dropped, {"data_flow": "ai_source_dropped"}),
    (_upstream_dropped, {"data_flow": "gateway_upstream_dropped"}),
    (_empty_dashboards, {"observability": "ai_monitoring_empty"}),
    (_no_cloudtrail, {"observability": "infra_audit_trail_missing"}),
    (_phase_order, {"deployment_order": "ai_phase_order"}),
    (_phases_not_objects, {"deployment_order": "ai_phase_order"}),
    (_dashboards_not_list, {"observability": "ai_monitoring_empty"}),
    (_switch_default, {"deployment_order": "ai_switch_default", "cutover": "guide_ai_switch_missing",
                       "rollback": "guide_ai_switch_missing"}),
    (_cutover_missing, {"cutover": "guide_ai_switch_missing"}),
    (_rollback_missing, {"rollback": "guide_ai_switch_missing"}),
    (_no_guide, {"cutover": "file_unreadable", "rollback": "file_unreadable"}),
    (_bedrock_line, {"cost_estimate": "bedrock_double_counted"}),
    (_bedrock_list_line, {"cost_estimate": "bedrock_double_counted"}),
    (_no_harness, {"validation_dependencies": "ai_harness_missing"}),
])
def test_each_broken_input_fails_only_the_parts_that_read_it(change, expected, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    change(run_dir)
    result, out = _write(run_dir)
    assert result.returncode == 1, result.stdout + result.stderr
    assert out["verdict"] == "failed"
    failed = _failed(out)
    assert set(failed) == set(expected), failed
    for part, reason in expected.items():
        assert reason in failed[part], failed
    data = _schema_valid(run_dir)
    for part in ("infrastructure", "ai"):
        assert data["track_results"][part]["verdict"] == ("failed" if part in expected else "passed")
    for part, result_ in data["checks"].items():
        assert result_["verdict"] == ("failed" if part in expected else "passed"), part
    for item in out["failures"]:
        assert item["file"] and item["fix"], item


def test_a_switch_named_only_under_a_heading_that_names_both_counts_for_rollback_only(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    guide = ("# Guide\n\n## Cutover sequence (tier order)\n\nMove the data tier.\n\n### Rollback for the data tier\n\n"
             "Set `AI_PROVIDER=source`.\n\n## Rollback / cutover notes\n\nSet `AI_PROVIDER=source`.\n")
    (run_dir / "MIGRATION_GUIDE.md").write_text(guide, encoding="utf-8")
    _, out = _write(run_dir)
    assert _failed(out) == {"cutover": {"guide_ai_switch_missing"}}


def test_a_nested_cutover_heading_under_another_section_counts(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    guide = ("# Guide\n\n## Phase 2\n\n### DNS Cutover\n\nKeep `AI_PROVIDER=source`.\n\n## Phase 6: Rollback\n\n"
             "Set `AI_PROVIDER=source`.\n")
    (run_dir / "MIGRATION_GUIDE.md").write_text(guide, encoding="utf-8")
    result, out = _write(run_dir)
    assert result.returncode == 0, out


def test_a_switch_under_bold_items_instead_of_headings_fails_both_guide_checks(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    guide = ("# Guide\n\n3. **Cutover sequence (tier order)** — keep `AI_PROVIDER=source` until the edge tier is verified.\n\n"
             "6. **Rollback / cutover notes** — set `AI_PROVIDER=source`.\n")
    (run_dir / "MIGRATION_GUIDE.md").write_text(guide, encoding="utf-8")
    result, out = _write(run_dir)
    assert result.returncode == 1
    assert _failed(out) == {"cutover": {"guide_ai_switch_missing"}, "rollback": {"guide_ai_switch_missing"}}


GUIDE_DOCS = {
    "gcp-to-aws": "skills/gcp-to-aws/references/phases/generate/generate-artifacts-docs.md",
    "azure-to-aws": "skills/azure-to-aws/references/phases/generate/generate-artifacts-docs.md",
    "heroku-to-aws": "skills/heroku-to-aws/references/phases/generate/generate-docs.md",
}


@pytest.mark.parametrize("host", HOSTS)
def test_the_headings_each_host_doc_names_for_the_ai_switch_pass_the_guide_checks(tmp_path: Path, host: str) -> None:
    rule = next(p for p in (PLUGIN_ROOT / GUIDE_DOCS[host]).read_text(encoding="utf-8").split("\n\n") if "integration-validation.py` checks" in p)
    headings = re.findall(r"`(#{1,6} [^`]+)`", rule)
    assert len(headings) == 2, headings
    run_dir = _combined(tmp_path, host)
    guide = "# Guide\n\n" + "".join(f"{h}\n\nSet `AI_PROVIDER=source`.\n\n" for h in headings)
    (run_dir / "MIGRATION_GUIDE.md").write_text(guide, encoding="utf-8")
    result, out = _write(run_dir, host)
    assert result.returncode == 0, out


def test_an_unscannable_file_under_ai_migration_fails_the_secret_sweep(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    os.symlink(tmp_path / "elsewhere.txt", run_dir / "ai-migration" / "linked.txt")
    unreadable = run_dir / "ai-migration" / "locked.txt"
    unreadable.write_text("x", encoding="utf-8")
    unreadable.chmod(0)
    try:
        _, out = _write(run_dir)
    finally:
        unreadable.chmod(0o644)
    files = {f["file"] for f in out["failures"] if f["part"] == "iam_and_secrets" and f["reason"] == "file_unreadable"}
    assert "ai-migration/linked.txt" in files
    assert os.geteuid() == 0 or "ai-migration/locked.txt" in files


def test_a_symlinked_ai_migration_directory_fails_the_copies_and_the_sweep(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    shutil.move(run_dir / "ai-migration", tmp_path / "outside")
    os.symlink(tmp_path / "outside", run_dir / "ai-migration")
    _, out = _write(run_dir)
    failed = _failed(out)
    assert "copy_missing" in failed["ai"] and "file_unreadable" in failed["iam_and_secrets"]
    assert "ai_harness_missing" in failed["validation_dependencies"]


def test_the_profile_each_part_read_is_the_one_it_references(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    data = _json(run_dir / OUT)
    assert "ai-workload-profile.neutral.json" in data["checks"]["data_flow"]["references"]
    assert "ai-workload-profile.json" not in data["checks"]["data_flow"]["references"]
    assert "ai-workload-profile.neutral.json" in data["track_results"]["ai"]["references"]
    (run_dir / "ai-workload-profile.neutral.json").unlink()
    _write(run_dir)
    assert "ai-workload-profile.json" in _json(run_dir / OUT)["checks"]["data_flow"]["references"]


@pytest.mark.parametrize("name", ["ai-workload-profile.json", "ai-workload-profile.neutral.json"])
def test_an_unreadable_profile_names_discover_as_the_step_to_rerun(name, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    (run_dir / name).write_bytes(b"\xff")
    _, out = _write(run_dir)
    fixes = [f["fix"] for f in out["failures"] if f["reason"] == "file_unreadable" and f["file"] == name]
    assert fixes and all("heroku-to-aws Discover" in fix for fix in fixes)


def test_the_engine_s_wildcard_resource_grants_pass(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"].extend([
        {"Sid": "BedrockMantleInference", "Effect": "Allow", "Action": ["bedrock-mantle:CreateInference", "bedrock-mantle:Get*"],
         "Resource": "arn:aws:bedrock-mantle:us-east-1:ACCOUNT_ID:project/*"},
        {"Sid": "BedrockMantleCallWithBearerToken", "Effect": "Allow", "Action": ["bedrock-mantle:CallWithBearerToken"], "Resource": "*"},
        {"Sid": "BedrockWebSearch", "Effect": "Allow", "Action": ["bedrock-websearch:InvokeFetch", "bedrock-websearch:InvokeSearch"],
         "Resource": "*", "Condition": {"StringEquals": {"aws:RequestedRegion": "us-east-1"}}}]))
    result, out = _write(run_dir)
    assert result.returncode == 0, out


def test_a_wildcard_resource_mixed_into_a_bearer_token_statement_fails(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"].append(
        {"Effect": "Allow", "Action": ["bedrock-mantle:CallWithBearerToken", "bedrock:InvokeModel"], "Resource": "*"}))
    _, out = _write(run_dir)
    assert _failed(out) == {"iam_and_secrets": {"iam_unscoped"}}


def test_a_web_search_grant_without_the_region_condition_fails(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"].append(
        {"Effect": "Allow", "Action": ["bedrock-websearch:InvokeSearch"], "Resource": "*"}))
    _, out = _write(run_dir)
    assert _failed(out) == {"iam_and_secrets": {"iam_unscoped"}}


def test_an_any_region_arn_passes_only_for_foundation_models(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][1].update(
        Resource=["arn:aws:bedrock:*:ACCOUNT_ID:inference-profile/us.openai.gpt-5.6-terra"]))
    _, out = _write(run_dir)
    assert _failed(out) == {"iam_and_secrets": {"iam_region_mismatch"}}


@pytest.mark.parametrize("resource", ["arn:aws:*:us-east-1:*:*", "arn:aws:*::*:*", "arn:aws:bedrock:us-east-1:*:inference-profile/x",
                                      "arn:aws:bedrock:us-east-1:ACCOUNT_ID:*", "arn:aws:b?drock:us-east-1:ACCOUNT_ID:project/default"])
def test_a_wildcard_inside_an_arn_fails(resource, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][1].update(Resource=[resource]))
    _, out = _write(run_dir)
    assert _failed(out) == {"iam_and_secrets": {"iam_unscoped"}}


def test_an_arn_without_a_region_fails(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"][1].update(
        Resource=["arn:aws:bedrock::ACCOUNT_ID:inference-profile/us.openai.gpt-5.6-terra"]))
    _, out = _write(run_dir)
    assert _failed(out) == {"iam_and_secrets": {"iam_region_mismatch"}}


def test_a_mantle_arn_in_another_region_fails(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"].append(
        {"Effect": "Allow", "Action": ["bedrock-mantle:CreateInference"], "Resource": "arn:aws:bedrock-mantle:us-west-2:ACCOUNT_ID:project/*"}))
    _, out = _write(run_dir)
    assert _failed(out) == {"iam_and_secrets": {"iam_region_mismatch"}}


def test_static_regional_validation_passes(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "aws-design-ai.json", lambda d: d["metadata"].update(regional_validation="fallback_static"))
    result, out = _write(run_dir)
    assert result.returncode == 0, out


def test_two_sources_both_covered_pass_and_one_dropped_names_only_that_one(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _second_source_dropped(run_dir)
    _, out = _write(run_dir)
    dropped = [f for f in out["failures"] if f["reason"] == "ai_source_dropped"]
    assert len(dropped) == 1 and "gemini_api" in dropped[0]["detail"] and "openai_api" not in dropped[0]["detail"]
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["artifacts_by_source"].append(
        {"provider": "google", "source_service": "gemini_api", "models": [{"model": "gemini-2.5-flash", "generated_files": ["ai-migration/README.md"]}]}))
    result, out = _write(run_dir)
    assert result.returncode == 0, out


def test_a_model_designed_to_another_aws_service_counts_as_reached(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _second_source_dropped(run_dir)
    _edit_copy(run_dir, "aws-design-ai.json", lambda d: d["design_blocks"].append(
        {"workload_id": "gemini_api.gemini-2.5-flash", "model_id": "gemini-2.5-flash", "target_bedrock_model": None,
         "target_aws_service": "amazon_polly", "capability": "unknown", "capability_confidence": "low", "rationale": "x",
         "confidence_warning": None}))
    _edit_copy(run_dir, "estimation-ai.json", lambda d: d["services_not_estimated"].append(
        {"workload_id": "gemini_api.gemini-2.5-flash", "target_aws_service": "amazon_polly", "reason": "not_token_priced"}))
    result, out = _write(run_dir)
    assert result.returncode == 0, out


def test_a_not_estimated_block_covers_only_its_own_source_when_two_sources_share_a_model(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(
        {"provider": "openai", "source_service": "azure_openai", "model_families": ["gpt"], "model_evidence": "observed",
         "models": ["gpt-4o"], "model_observations": []}))
    _edit_copy(run_dir, "aws-design-ai.json", lambda d: d["design_blocks"].append(
        {"workload_id": "openai_api.gpt-4o-audio", "model_id": "gpt-4o", "target_bedrock_model": None,
         "target_aws_service": "amazon_transcribe", "capability": "unknown", "capability_confidence": "low", "rationale": "x",
         "confidence_warning": None}))
    _edit_copy(run_dir, "estimation-ai.json", lambda d: d["services_not_estimated"].append(
        {"workload_id": "openai_api.gpt-4o-audio", "target_aws_service": "amazon_transcribe", "reason": "not_token_priced"}))
    _, out = _write(run_dir)
    dropped = [f["detail"] for f in out["failures"] if f["reason"] == "ai_source_dropped"]
    assert dropped == ["openai/azure_openai/gpt-4o"]
    _edit_copy(run_dir, "aws-design-ai.json", lambda d: d["design_blocks"].append(
        {"workload_id": "azure_openai.gpt-4o", "model_id": "gpt-4o", "target_bedrock_model": None,
         "target_aws_service": "amazon_transcribe", "capability": "unknown", "capability_confidence": "low", "rationale": "x",
         "confidence_warning": None}))
    _edit_copy(run_dir, "estimation-ai.json", lambda d: d["services_not_estimated"].append(
        {"workload_id": "azure_openai.gpt-4o", "target_aws_service": "amazon_transcribe", "reason": "not_token_priced"}))
    result, out = _write(run_dir)
    assert result.returncode == 0, out


@pytest.mark.parametrize("change", [
    lambda run_dir: _edit_copy(run_dir, "aws-design-ai.json", lambda d: d.update(metadata="x")),
    lambda run_dir: _edit_copy(run_dir, "ai-migration/iam-policy.json", lambda d: d["Statement"].append(
        {"Effect": "Allow", "Action": ["bedrock-websearch:InvokeSearch"], "Resource": "*", "Condition": {"StringEquals": "x"}})),
    lambda run_dir: _edit_profile(run_dir, lambda d: d.update(ai_sources=5, gateways=5)),
    lambda run_dir: _edit_profile(run_dir, lambda d: d["ai_sources"][0].update(models=[{"m": 1}])),
    lambda run_dir: _edit_profile(run_dir, lambda d: d.update(gateways=[{"upstreams": 5}, {"upstreams": [{"model_families": 5}]},
                                                                         {"upstreams": [{"model_families": [{"models": [{"x": 1}]}]}]}])),
    lambda run_dir: _edit_copy(run_dir, "generation-ai.json", lambda d: d.update(artifacts_by_source=5)),
    lambda run_dir: _edit_copy(run_dir, "generation-ai.json", lambda d: d["artifacts_by_source"][0].update(models=[{"model": ["x"]}])),
    lambda run_dir: _edit_copy(run_dir, "generation-ai.json", lambda d: d.update(migration_plan=5, monitoring=5, rollback_plan=5)),
    lambda run_dir: _dump(run_dir / "preferences.json", {"global": 5}),
    lambda run_dir: _dump(run_dir / "ai-handoff.json", [1]),
    lambda run_dir: _edit_copy(run_dir, "generation-ai.json", lambda d: d["monitoring"].update(dashboards=[42])),
    lambda run_dir: _edit_copy(run_dir, "generation-ai.json", lambda d: d["monitoring"].update(alerting_rules=["x"])),
    lambda run_dir: _edit_profile(run_dir, lambda d: d["ai_sources"].append(5)),
    lambda run_dir: _edit_profile(run_dir, lambda d: d.update(workloads=[5])),
])
def test_wrong_nested_types_fail_with_named_results_not_a_traceback(change, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    change(run_dir)
    result, out = _write(run_dir)
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr and out["verdict"] == "failed" and out["failures"]


@pytest.mark.parametrize("model_row", [{"model": "gpt-4o"}, {"model": "gpt-4o", "generated_files": []},
                                       {"model": "gpt-4o", "generated_files": [""]}])
def test_a_model_row_without_generated_files_is_not_reached(model_row, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_copy(run_dir, "generation-ai.json", lambda d: d["artifacts_by_source"][0].update(models=[model_row]))
    _, out = _write(run_dir)
    assert _failed(out) == {"data_flow": {"ai_source_dropped"}}


def test_a_write_that_cannot_finish_removes_an_earlier_passed_file(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    assert _json(run_dir / OUT)["verdict"] == "passed"
    status = _json(run_dir / ".phase-status.json")
    status["run_id"] = "not-a-uuid"
    _dump(run_dir / ".phase-status.json", status)
    result, out = _write(run_dir)
    assert result.returncode == 2 and out["error"] == "run_id_invalid"
    assert not (run_dir / OUT).exists()


def test_an_openrouter_gateway_whose_upstreams_all_reach_the_plan_passes(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _upstream_dropped(run_dir)
    _, out = _write(run_dir)
    dropped = [f for f in out["failures"] if f["reason"] == "gateway_upstream_dropped"]
    assert len(dropped) == 1 and "vertex_ai" in dropped[0]["detail"]
    _edit_profile(run_dir, lambda d: d["gateways"][0].update(upstreams=d["gateways"][0]["upstreams"][:1]))
    result, out = _write(run_dir)
    assert result.returncode == 0, out


def test_profile_workloads_take_precedence_over_source_models(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d.update(workloads=[
        {"workload_id": "w1", "model": "gpt-4o", "provider": "openai", "source_service": "openai_api"},
        {"workload_id": "w2", "model": "gpt-4.1", "provider": "openai", "source_service": "openai_api"}]))
    _, out = _write(run_dir)
    assert _failed(out) == {"data_flow": {"ai_source_dropped"}}


def test_a_missing_run_id_is_a_named_error_and_writes_nothing(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    status = _json(run_dir / ".phase-status.json")
    del status["run_id"]
    _dump(run_dir / ".phase-status.json", status)
    result, out = _write(run_dir)
    assert result.returncode == 2 and out["error"] == "run_id_invalid"
    assert not (run_dir / OUT).exists()


def test_a_symlinked_output_is_refused_and_its_target_kept(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    target = tmp_path / "elsewhere.json"
    target.write_text("keep", encoding="utf-8")
    os.symlink(target, run_dir / OUT)
    result, out = _write(run_dir)
    assert result.returncode == 2 and out["error"] == "output_not_regular"
    assert target.read_text(encoding="utf-8") == "keep" and (run_dir / OUT).is_symlink()
    _no_profile(run_dir)
    result, out = _write(run_dir)
    assert result.returncode == 2 and out["error"] == "output_not_regular" and (run_dir / OUT).is_symlink()


def test_an_unknown_host_or_missing_dir_is_a_named_error(tmp_path: Path) -> None:
    result = _run(SCRIPT, "write", tmp_path / "nope", "--host", "heroku-to-aws")
    assert result.returncode == 2 and json.loads(result.stdout)["error"] == "run_dir_missing"
    result = _run(SCRIPT, "write", tmp_path, "--host", "render-to-aws")
    assert result.returncode == 2


def _validators(run_dir: Path) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    report = run_dir / "migration-report.html"
    shared = _run(SHARED_VALIDATOR, report, "--profile", "heroku", "--mode", "full", "--estimation-infra", run_dir / "estimation-infra.json",
                  "--estimation-ai", run_dir / "estimation-ai.json", "--migration-dir", run_dir)
    return shared, _run(HEROKU_VALIDATOR, report, "--mode", "full", "--migration-dir", run_dir)


def _ai_blocks(run_dir: Path) -> None:
    """The host's next main-window command after `report`: the AI glossary block records the rest of the report, so it is written again."""
    result = _run(PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "scripts" / "report-ai.py", "host-section", run_dir)
    assert result.returncode == 0 and json.loads(result.stdout)["state"] == "replaced", result.stdout + result.stderr


def test_report_splices_one_section_that_both_validators_accept(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    result = _run(SCRIPT, "report", run_dir)
    assert result.returncode == 0, result.stdout + result.stderr
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="integration-validation"') == 1 and html.count('href="#integration-validation"') == 1
    assert html.index('id="integration-validation"') < html.index('<section id="exec-assumptions"')
    assert f'data-source-sha256="{_sha(run_dir / OUT)}"' in html and 'data-integration-verdict="passed"' in html
    assert len(re.findall(r"<tr><td>", html.split('id="integration-validation"')[1].split("</section>")[0])) == 11
    first = html
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    assert (run_dir / "migration-report.html").read_text(encoding="utf-8") == first
    stale, _ = _validators(run_dir)
    assert stale.returncode == 1 and "the AI glossary block was written for another version of this report" in stale.stderr, stale.stderr
    _ai_blocks(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    shared, local = _validators(run_dir)
    assert shared.returncode == 0, shared.stdout + shared.stderr
    assert local.returncode == 0, local.stdout + local.stderr


def test_the_report_follows_a_failed_verdict_and_the_validator_catches_a_stale_section(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    _run(SCRIPT, "report", run_dir)
    _no_cloudtrail(run_dir)
    _write(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 1 and "integration-validation" in shared.stderr
    _run(SCRIPT, "report", run_dir)
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert 'data-integration-verdict="failed"' in html and html.count('id="integration-validation"') == 1
    _ai_blocks(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 0, shared.stderr


def test_report_removes_the_section_when_the_run_has_no_file(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    original = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    _write(run_dir)
    _run(SCRIPT, "report", run_dir)
    _no_profile(run_dir)
    _write(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 1 and "integration-validation" in shared.stderr
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    assert (run_dir / "migration-report.html").read_text(encoding="utf-8") == original


def test_report_refuses_a_symlinked_report_and_an_unreadable_file(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    (run_dir / OUT).write_text("[" * 200_000, encoding="utf-8")
    result = _run(SCRIPT, "report", run_dir)
    assert result.returncode == 2 and json.loads(result.stdout)["error"] == "integration_file_unreadable"
    _write(run_dir)
    data = _json(run_dir / OUT)
    data["checks"]["networking"]["references"] = [1]
    _dump(run_dir / OUT, data)
    result = _run(SCRIPT, "report", run_dir)
    assert result.returncode == 2 and json.loads(result.stdout)["error"] == "integration_file_unreadable"
    _write(run_dir)
    target = tmp_path / "outside.html"
    shutil.move(run_dir / "migration-report.html", target)
    os.symlink(target, run_dir / "migration-report.html")
    before = target.read_text(encoding="utf-8")
    result = _run(SCRIPT, "report", run_dir)
    assert result.returncode == 2 and json.loads(result.stdout)["error"] == "report_not_regular"
    assert target.read_text(encoding="utf-8") == before


@pytest.mark.parametrize("edit", [
    lambda d: d.update(track_results={}, checks={}),
    lambda d: d["checks"].pop("cutover"),
    lambda d: d["checks"].update(extra={"verdict": "passed", "references": ["x"]}),
    lambda d: d["checks"]["cutover"].update(verdict="failed"),
    lambda d: d.update(verdict="failed"),
    lambda d: d["checks"]["cutover"].update(references=[]),
])
def test_report_refuses_an_integration_file_whose_parts_do_not_add_up(edit, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    data = _json(run_dir / OUT)
    edit(data)
    _dump(run_dir / OUT, data)
    result = _run(SCRIPT, "report", run_dir)
    assert result.returncode == 2 and json.loads(result.stdout)["error"] == "integration_file_unreadable"


def test_report_with_no_file_and_no_report_is_a_no_op(tmp_path: Path) -> None:
    result = _run(SCRIPT, "report", tmp_path)
    assert result.returncode == 0 and json.loads(result.stdout)["report"] == "absent"


GENERATE_DOCS = {
    "gcp-to-aws": "skills/gcp-to-aws/references/phases/generate/generate.md",
    "azure-to-aws": "skills/azure-to-aws/references/phases/generate/generate.md",
    "heroku-to-aws": "skills/heroku-to-aws/references/phases/generate/generate.md",
}
GUIDE_DOCS = {
    "gcp-to-aws": "skills/gcp-to-aws/references/phases/generate/generate-artifacts-docs.md",
    "azure-to-aws": "skills/azure-to-aws/references/phases/generate/generate-artifacts-docs.md",
    "heroku-to-aws": "skills/heroku-to-aws/references/phases/generate/generate-docs.md",
}


@pytest.mark.parametrize("host", HOSTS)
def test_each_host_generate_doc_runs_the_check_and_gates_on_it(host) -> None:
    text = (PLUGIN_ROOT / GENERATE_DOCS[host]).read_text(encoding="utf-8")
    assert f'$PLUGIN_ROOT/scripts/integration-validation.py" write "$MIGRATION_DIR" --host {host}' in text
    assert '$PLUGIN_ROOT/scripts/integration-validation.py" report "$MIGRATION_DIR"' in text
    assert "integration-validation.json" in text and "verdict `passed`" in text
    assert text.index('integration-validation.py" write') < text.index('integration-validation.py" report')


# The Generate doc that sequences the main-window report command for each host: gcp-to-aws runs it
# from generate-report.md Step C, azure-to-aws from generate.md step 7, heroku-to-aws from step 0.
ACCESS_STEP_DOCS = {
    "gcp-to-aws": "skills/gcp-to-aws/references/phases/generate/generate-report.md",
    "azure-to-aws": "skills/azure-to-aws/references/phases/generate/generate.md",
    "heroku-to-aws": "skills/heroku-to-aws/references/phases/generate/generate.md",
}


@pytest.mark.parametrize("host", HOSTS)
def test_each_host_generate_runs_the_access_check_before_the_report(host) -> None:
    """P2: the host Generate sequence itself runs the bedrock-migration-assessment Access check
    against the host $MIGRATION_DIR before `integration-validation.py report` splices the section,
    so a run that follows the documented steps reaches the per-model table rather than being stuck
    on the gate. Documenting the step only in report-integration-validation.md was not enough —
    the host Generate steps do not load that file."""
    text = (PLUGIN_ROOT / ACCESS_STEP_DOCS[host]).read_text(encoding="utf-8")
    assert "access-check.py" in text and "access-readiness.json" in text, host
    report = re.search(r'integration-validation\.py"? report', text)
    assert report is not None, host
    assert text.index("access-check.py") < report.start(), host
    # It is the combined-report model-access table this step populates, read back by the splice.
    assert "report-integration-validation.md" in text
    # F8: the step must ALWAYS run the check — pass the named capture when it exists and drop only
    # --availability otherwise — never skip it when there is no capture. The always-run form is what
    # stops a re-accepted design from leaving a stale table; restoring the pre-fix "skip it … shows
    # the gate" wording must fail here.
    assert '--availability "$BMA_DIR/model-availability.json"' in text, host
    assert "shows the gate" not in text, host


@pytest.mark.parametrize("host", HOSTS)
def test_each_host_guide_names_the_ai_switch_in_cutover_and_rollback(host) -> None:
    text = (PLUGIN_ROOT / GUIDE_DOCS[host]).read_text(encoding="utf-8")
    assert "rollback_plan.flag_name" in text and "rollback_plan.default_value" in text


@pytest.mark.parametrize("host", HOSTS)
def test_each_host_vendors_the_report_contract_and_its_layer_points_at_it(host) -> None:
    canonical = PLUGIN_ROOT / "skills" / "shared" / "report" / "report-integration-validation.md"
    copy = PLUGIN_ROOT / "skills" / host / "references" / "vendored" / "report" / "report-integration-validation.md"
    assert copy.read_bytes() == canonical.read_bytes()
    layer = (PLUGIN_ROOT / "skills" / host / "references" / "shared" / "report-decision-core.md").read_text(encoding="utf-8")
    assert "references/vendored/report/report-integration-validation.md" in layer


def test_render_does_not_vendor_the_combined_run_contract() -> None:
    assert not (PLUGIN_ROOT / "skills" / "render-to-aws" / "references" / "vendored" / "report" / "report-integration-validation.md").exists()


def test_the_gamma_package_ships_the_script_to_each_combined_host() -> None:
    import importlib.util
    spec = importlib.util.spec_from_file_location("gamma_builder", PLUGIN_ROOT / "scripts" / "build-gamma-skillset.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    for host in HOSTS:
        assert "integration-validation.py" in builder.ROOT_HELPERS[host]


MISTRAL_SOURCE = {"provider": "mistral", "source_service": "mistral_api", "model_families": ["mistral"], "model_evidence": "observed",
                  "models": ["mistral-large-3"], "model_observations": []}
ENGINE = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
ENGINE_READER = "scripts/capability_catalog.py"
ENGINE_CATALOG = "references/vendored/ai/ai-capability-catalog.json"


def _dropped(out: dict) -> list[str]:
    return [f["detail"] for f in out["failures"] if f["reason"] == "ai_source_dropped"]


def _copy_engine(skills: Path) -> Path:
    for name in ("scripts", "references/contracts", "references/vendored/ai"):
        shutil.copytree(ENGINE / name, skills / "bedrock-migration-assessment" / name, ignore=shutil.ignore_patterns("__pycache__"))
    return skills / "bedrock-migration-assessment"


def test_a_source_the_capability_catalog_does_not_support_is_not_a_dropped_source(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(dict(MISTRAL_SOURCE)))
    result, out = _write(run_dir)
    assert result.returncode == 0 and out["verdict"] == "passed", out


def test_a_supported_source_dropped_next_to_a_capability_gap_still_fails(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(dict(MISTRAL_SOURCE)))
    _second_source_dropped(run_dir)
    result, out = _write(run_dir)
    assert result.returncode == 1 and _dropped(out) == ["google/gemini_api/gemini-2.5-flash"], out


def test_an_unsupported_model_family_of_a_supported_provider_is_excused_and_its_sibling_model_is_not(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(
        {"provider": "openai", "source_service": "azure_openai", "model_families": ["gpt", "made-up-family"], "model_evidence": "observed",
         "models": ["gpt-4o-mini", "made-up-model-1"], "model_observations": [
             {"model_family": "gpt", "normalized_model": "gpt-4o-mini"},
             {"model_family": "made-up-family", "normalized_model": "made-up-model-1"}]}))
    _, out = _write(run_dir)
    assert _dropped(out) == ["openai/azure_openai/gpt-4o-mini"], out


def test_a_profile_the_catalog_reader_cannot_parse_excuses_no_model(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].extend([dict(MISTRAL_SOURCE), {
        "provider": "openai", "source_service": "azure_openai", "model_families": ["gpt"], "model_evidence": "observed",
        "models": ["gpt-4o-mini"], "model_observations": [{"unexpected": 1}]}]))
    result, out = _write(run_dir)
    assert result.returncode == 1 and "Traceback" not in result.stderr, result.stderr
    assert _dropped(out) == ["mistral/mistral_api/mistral-large-3", "openai/azure_openai/gpt-4o-mini"], out


@pytest.mark.parametrize("break_engine", ["absent", "catalog_missing", "catalog_not_json", "reader_raises"])
def test_without_a_readable_catalog_an_undesigned_source_stays_dropped(break_engine: str, tmp_path: Path) -> None:
    plugin = tmp_path / "plugin"
    (plugin / "scripts").mkdir(parents=True)
    script = plugin / "scripts" / SCRIPT.name
    shutil.copy(SCRIPT, script)
    if break_engine != "absent":
        engine = _copy_engine(plugin / "skills")
        if break_engine == "catalog_missing":
            (engine / ENGINE_CATALOG).unlink()
        elif break_engine == "catalog_not_json":
            (engine / ENGINE_CATALOG).write_text("{", encoding="utf-8")
        else:
            (engine / ENGINE_READER).write_text("raise SystemExit(3)\n", encoding="utf-8")
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(dict(MISTRAL_SOURCE)))
    result = _run(script, "write", run_dir, "--host", "heroku-to-aws")
    out = json.loads(result.stdout)
    assert result.returncode == 1 and "Traceback" not in result.stderr, result.stderr
    assert _dropped(out) == ["mistral/mistral_api/mistral-large-3"], out


def test_the_script_copied_into_a_skill_reads_the_sibling_skills_catalog(tmp_path: Path) -> None:
    skills = tmp_path / "skills"
    (skills / "heroku-to-aws" / "scripts").mkdir(parents=True)
    script = skills / "heroku-to-aws" / "scripts" / SCRIPT.name
    shutil.copy(SCRIPT, script)
    _copy_engine(skills)
    run_dir = _combined(tmp_path)
    _edit_profile(run_dir, lambda d: d["ai_sources"].append(dict(MISTRAL_SOURCE)))
    result = _run(script, "write", run_dir, "--host", "heroku-to-aws")
    assert result.returncode == 0, result.stdout + result.stderr


# --------------------------------------------------------------------------- Bedrock model-access section (PR 5 of #933)


def _access(run_dir: Path, status: str = "needs_explicit_enable") -> None:
    """Write an access-readiness.json the way bedrock-migration-assessment's Access check would,
    recording the sha256 of the current aws-design-ai.json as its design_sha256 so section_state
    treats it as current (a result for an older design renders the gate)."""
    _dump(run_dir / "access-readiness.json", {
        "ok": True, "check": "access", "status": status, "design_sha256": _sha(run_dir / "aws-design-ai.json"),
        "design_region": "us-east-1", "availability_region": "us-east-1", "availability_read": True,
        "targets": [{"source_model_id": "gpt-4o", "aws_model_id": "anthropic.claude-sonnet-4-5-20250929-v1:0",
                     "foundation_model_id": "anthropic.claude-sonnet-4-5-20250929-v1:0", "endpoint": "bedrock-runtime",
                     "status": status, "detail": "Enable it in the Bedrock Model catalog and run it once."}],
    })


def test_a_combined_report_carries_the_access_gate_when_access_was_not_read(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="false"' in html
    assert html.count('href="#exec-access"') == 1
    assert "Model access has not been verified for this run" in html and "data-source-sha256" not in html.split('id="exec-access"')[1].split("</section>")[0]
    _ai_blocks(run_dir)
    shared, local = _validators(run_dir)
    assert shared.returncode == 0, shared.stdout + shared.stderr
    assert local.returncode == 0, local.stdout + local.stderr


def test_a_combined_report_carries_the_access_table_when_the_check_ran(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _access(run_dir)
    _write(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    section = html.split('id="exec-access"')[1].split("</section>")[0]
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="true"' in html
    assert f'data-source-sha256="{_sha(run_dir / "access-readiness.json")}"' in html
    assert 'data-access-status="needs_explicit_enable"' in html
    assert "anthropic.claude-sonnet-4-5-20250929-v1:0" in section and "Enable in the Bedrock Model catalog" in section
    # Section order and TOC order both read integration-validation, then exec-access, then exec-assumptions.
    assert (html.index('<section id="integration-validation"') < html.index('<section id="exec-access"')
            < html.index('<section id="exec-assumptions"'))
    toc = [m.group(1) for m in re.finditer(r'<li><a href="#([a-z-]+)">', html)]
    assert toc.index("integration-validation") < toc.index("exec-access") < toc.index("exec-assumptions")
    first = html
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    assert (run_dir / "migration-report.html").read_text(encoding="utf-8") == first
    _ai_blocks(run_dir)
    shared, local = _validators(run_dir)
    assert shared.returncode == 0, shared.stdout + shared.stderr
    assert local.returncode == 0, local.stdout + local.stderr


def test_the_validator_catches_a_stale_access_section(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _access(run_dir)
    _write(run_dir)
    _run(SCRIPT, "report", run_dir)
    _access(run_dir, status="unknown")  # change the file after the report was spliced
    _ai_blocks(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 1 and "access-readiness.json" in shared.stderr
    _run(SCRIPT, "report", run_dir)  # re-splice picks up the new file
    _ai_blocks(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 0, shared.stderr


def test_a_combined_report_missing_the_access_section_fails(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    _write(run_dir)
    _run(SCRIPT, "report", run_dir)
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    stripped = re.sub(r'<section id="exec-access"[^>]*>.*?</section>\n?', "", html, flags=re.S)
    (run_dir / "migration-report.html").write_text(stripped, encoding="utf-8")
    shared, _ = _validators(run_dir)
    assert shared.returncode == 1 and "exec-access" in shared.stderr


@pytest.mark.parametrize("payload", ["{ not json", json.dumps({"check": "quota", "ok": True}),
                                     json.dumps({"check": "access", "ok": False}),
                                     json.dumps({"check": "access", "ok": True, "targets": {}})],
                         ids=["not-json", "wrong-check", "not-ok", "targets-not-list"])
def test_a_malformed_access_readiness_renders_the_gate_not_a_crash(payload: str, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path)
    (run_dir / "access-readiness.json").write_text(payload, encoding="utf-8")
    _write(run_dir)
    result = _run(SCRIPT, "report", run_dir)
    assert result.returncode == 0 and "Traceback" not in result.stderr, result.stderr
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="false"' in html
    _ai_blocks(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 0, shared.stderr


def test_the_host_step_regenerates_readiness_so_a_design_change_leaves_no_stale_table(tmp_path: Path) -> None:
    """F4: because the host step runs access-check.py against $MIGRATION_DIR every time, it rewrites
    access-readiness.json from the CURRENT aws-design-ai.json. A design re-accepted with different
    models and no fresh capture must therefore not leave the earlier run's models in the table
    showing as reachable — the stale rows are replaced by the current models, read as unknown."""
    run_dir = _combined(tmp_path)
    old_model = _json(run_dir / "aws-design-ai.json")["ai_architecture"]["bedrock_models"][0]["aws_model_id"]
    assert _host_access_check(run_dir, with_availability=True).returncode == 0
    assert json.loads((run_dir / "access-readiness.json").read_text(encoding="utf-8"))["status"] == "enabled"

    new_model = "amazon.nova-pro-v1:0"
    assert new_model != old_model
    _edit_copy(run_dir, "aws-design-ai.json",
               lambda d: d["ai_architecture"]["bedrock_models"][0].__setitem__("aws_model_id", new_model))
    # The no-capture path after the design change: run the step again without a fresh availability file.
    assert _host_access_check(run_dir, with_availability=False).returncode == 0
    readiness = json.loads((run_dir / "access-readiness.json").read_text(encoding="utf-8"))
    assert [t["aws_model_id"] for t in readiness["targets"]] == [new_model]
    assert readiness["status"] == "unknown"  # the current model is unverified, not the stale "enabled"

    _write(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    section = (run_dir / "migration-report.html").read_text(encoding="utf-8").split('id="exec-access"')[1].split("</section>")[0]
    assert new_model in section and old_model not in section


def test_a_failed_refresh_after_a_design_change_renders_the_gate_not_the_stale_table(tmp_path: Path) -> None:
    """F6: the host step always runs access-check.py, but a refresh that FAILS after a design change
    (a malformed capture → availability_invalid, exit 1) leaves the earlier design's
    access-readiness.json on disk with `--out` untouched. The report must then fall back to the
    go-live gate, never render the old design's models as reachable, because the file's design_sha256
    no longer matches the current aws-design-ai.json (access_report.section_state is the one reader
    that decides this, so the renderer and both validators agree)."""
    run_dir = _combined(tmp_path)
    old_model = _json(run_dir / "aws-design-ai.json")["ai_architecture"]["bedrock_models"][0]["aws_model_id"]
    assert _host_access_check(run_dir, with_availability=True).returncode == 0
    assert json.loads((run_dir / "access-readiness.json").read_text(encoding="utf-8"))["status"] == "enabled"

    new_model = "amazon.nova-pro-v1:0"
    assert new_model != old_model
    _edit_copy(run_dir, "aws-design-ai.json",
               lambda d: d["ai_architecture"]["bedrock_models"][0].__setitem__("aws_model_id", new_model))
    # The refresh fails: a malformed capture makes access-check.py exit non-zero and leave --out untouched.
    (run_dir / "model-availability.json").write_text("{ not json", encoding="utf-8")
    failed = _run(ACCESS_CHECK, run_dir, "--region", "us-east-1",
                  "--availability", run_dir / "model-availability.json", "--out", run_dir / "access-readiness.json")
    assert failed.returncode != 0
    stale = json.loads((run_dir / "access-readiness.json").read_text(encoding="utf-8"))
    assert [t["aws_model_id"] for t in stale["targets"]] == [old_model] and stale["status"] == "enabled"

    _write(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="false"' in html
    section = html.split('id="exec-access"')[1].split("</section>")[0]
    assert old_model not in section and "Model access has not been verified for this run" in section

    _ai_blocks(run_dir)
    shared, local = _validators(run_dir)
    assert shared.returncode == 0, shared.stdout + shared.stderr
    assert local.returncode == 0, local.stdout + local.stderr


def _extracted_gamma(tmp_path: Path, host: str) -> Path:
    """Build and extract the gamma skillset archive for `host`; return its `skills/` root.
    In that layout validate-migration-report.py and integration-validation.py run from
    skills/<host>/scripts/ and bedrock-migration-assessment ships beside the host."""
    import importlib.util
    import zipfile

    spec = importlib.util.spec_from_file_location("gamma_builder_pkg", PLUGIN_ROOT / "scripts" / "build-gamma-skillset.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    archive = tmp_path / "candidate.zip"
    builder.build_archive(PLUGIN_ROOT, host, archive)
    package = tmp_path / "package"
    with zipfile.ZipFile(archive) as handle:
        handle.extractall(package)
    return package / "skills"


def test_the_packaged_validator_accepts_a_combined_report_spliced_in_the_archive_layout(tmp_path: Path) -> None:
    """P1 regression: in the gamma archive the validator runs from skills/<host>/scripts/ and the
    assessment sits beside the host at skills/bedrock-migration-assessment. The packaged validator
    must resolve the sibling access_report.py and accept the exec-access section the packaged
    integration-validation.py splices — not fail with 'cannot read ... scripts/access_report.py'."""
    host = "heroku-to-aws"
    skills = _extracted_gamma(tmp_path, host)
    host_scripts = skills / host / "scripts"
    engine_scripts = skills / "bedrock-migration-assessment" / "scripts"
    write_report = host_scripts / "integration-validation.py"
    validator = host_scripts / "validate-migration-report.py"
    report_ai = engine_scripts / "report-ai.py"
    # The archive layout the reviewer described: sibling assessment, not a nested skills/ dir.
    assert write_report.is_file() and validator.is_file() and (engine_scripts / "access_report.py").is_file()
    assert not (skills / host / "skills").exists()

    run_dir = _combined(tmp_path, host)
    _access(run_dir)
    assert _run(write_report, "write", run_dir, "--host", host).returncode == 0
    assert _run(write_report, "report", run_dir).returncode == 0
    assert _run(report_ai, "host-section", run_dir).returncode == 0
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="true"' in html

    result = _run(validator, run_dir / "migration-report.html", "--profile", "heroku", "--mode", "full",
                  "--estimation-infra", run_dir / "estimation-infra.json",
                  "--estimation-ai", run_dir / "estimation-ai.json", "--migration-dir", run_dir)
    assert result.returncode == 0, result.stdout + result.stderr
    assert "access_report.py" not in result.stderr


ACCESS_CHECK = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "scripts" / "access-check.py"


def _host_access_check(run_dir: Path, *, with_availability: bool, region: str = "us-east-1") -> subprocess.CompletedProcess[str]:
    """The documented host step (report-integration-validation.md § How the run directory gets
    access-readiness.json): run the bedrock-migration-assessment Access check against the host
    $MIGRATION_DIR, which holds aws-design-ai.json and preferences.json after accept, so it writes
    access-readiness.json there. With availability, build a capture that reports every designed
    model reachable, the way `aws bedrock get-foundation-model-availability` would after enabling."""
    args = [ACCESS_CHECK, run_dir, "--region", region, "--out", run_dir / "access-readiness.json"]
    if with_availability:
        design = _json(run_dir / "aws-design-ai.json")
        availability = {
            str(model["aws_model_id"]): {
                "regionAvailability": "AVAILABLE", "authorizationStatus": "AUTHORIZED",
                "entitlementAvailability": "AVAILABLE", "agreementAvailability": {"status": "AVAILABLE"},
            }
            for model in design["ai_architecture"]["bedrock_models"]
        }
        capture = run_dir / "model-availability.json"
        _dump(capture, availability)
        args[1:1] = ["--availability", capture]
    return _run(*args)


def test_the_host_access_check_step_moves_the_combined_report_to_the_verified_table(tmp_path: Path) -> None:
    """P2: the documented host step runs the Access check on the host $MIGRATION_DIR, writing
    access-readiness.json there, so `integration-validation.py report` renders the per-model table
    (data-access-read="true") instead of the gate. Goes through access-check.py end to end — the
    file is not written straight into the host directory."""
    run_dir = _combined(tmp_path)
    assert not (run_dir / "access-readiness.json").exists()
    result = _host_access_check(run_dir, with_availability=True)
    assert result.returncode == 0, result.stdout + result.stderr
    readiness = json.loads((run_dir / "access-readiness.json").read_text(encoding="utf-8"))
    assert readiness["check"] == "access" and readiness["ok"] is True and readiness["status"] == "enabled"

    _write(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="true"' in html
    assert f'data-source-sha256="{_sha(run_dir / "access-readiness.json")}"' in html
    assert 'data-access-status="enabled"' in html

    _ai_blocks(run_dir)
    shared, local = _validators(run_dir)
    assert shared.returncode == 0, shared.stdout + shared.stderr
    assert local.returncode == 0, local.stdout + local.stderr


def test_the_host_access_check_step_reaches_the_table_even_without_captured_availability(tmp_path: Path) -> None:
    """The same host step without an availability file still writes a readiness file with target
    rows, so the section reaches the table (data-access-read="true") with every model read as
    "Not verified" (unknown) — not the gate, which only remains when the step is not run at all."""
    run_dir = _combined(tmp_path)
    result = _host_access_check(run_dir, with_availability=False)
    assert result.returncode == 0, result.stdout + result.stderr
    assert json.loads((run_dir / "access-readiness.json").read_text(encoding="utf-8"))["status"] == "unknown"

    _write(run_dir)
    assert _run(SCRIPT, "report", run_dir).returncode == 0
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="exec-access"') == 1 and 'data-access-read="true"' in html
    assert 'data-access-status="unknown"' in html

    _ai_blocks(run_dir)
    shared, _ = _validators(run_dir)
    assert shared.returncode == 0, shared.stderr
