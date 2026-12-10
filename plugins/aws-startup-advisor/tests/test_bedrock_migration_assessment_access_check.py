"""bedrock-migration-assessment access check: captured GetFoundationModelAvailability status to one
per-model verdict, never a guessed 'enabled' for a model it did not see reachable."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
SCRIPT = BMA / "scripts" / "access-check.py"
READINESS = BMA / "scripts" / "readiness.py"
GUIDE = (BMA / "references/checks/access-check.md").read_text(encoding="utf-8")
SKILL = (BMA / "SKILL.md").read_text(encoding="utf-8")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


AC = _load("bma_access_check", SCRIPT)


def _resp(model_id: str = "us.anthropic.claude-sonnet-5", region: str = "AVAILABLE", authz: str = "AUTHORIZED",
          entitlement: str = "AVAILABLE", agreement: str = "AVAILABLE", error_message: str = "") -> dict:
    """A GetFoundationModelAvailability response for one model."""
    return {"modelId": model_id, "regionAvailability": region, "authorizationStatus": authz,
            "entitlementAvailability": entitlement,
            "agreementAvailability": {"status": agreement, "errorMessage": error_message}}


def _design(*pairs: tuple[str, str], path: str = "runtime") -> dict:
    return {"ai_architecture": {"bedrock_models": [{"source_model_id": s, "aws_model_id": t, "migration_path": path} for s, t in pairs]}}


RUNTIME_MODEL = "us.anthropic.claude-sonnet-5"       # not mantle, not pre-4.7
FTU_MODEL = "us.anthropic.claude-opus-4-5"           # Anthropic earlier than Opus 4.7
MANTLE_MODEL = "openai.gpt-5.6"                       # bedrock-mantle endpoint


# --------------------------------------------------------------------------- classify(): one record -> one status
def _status(record, aws_model_id: str = RUNTIME_MODEL, endpoint: str = "bedrock-runtime") -> str:
    return AC.classify(record, aws_model_id, endpoint)["status"]


def test_all_four_signals_favourable_is_the_only_enabled() -> None:
    assert _status(_resp()) == "enabled"


def test_a_pending_agreement_is_requested_pending_not_enabled() -> None:
    assert _status(_resp(agreement="PENDING")) == "requested_pending"


def test_a_region_that_does_not_serve_the_model_is_reported_as_such() -> None:
    assert _status(_resp(region="NOT_AVAILABLE")) == "not_available_in_region"


def test_a_resource_not_found_capture_is_model_not_found() -> None:
    assert _status({"error": "ResourceNotFoundException", "message": "no such model"}) == "model_not_found"


def test_an_authorized_but_not_enabled_runtime_model_needs_explicit_enable() -> None:
    assert _status(_resp(entitlement="NOT_AVAILABLE"), RUNTIME_MODEL) == "needs_explicit_enable"


def test_a_pre_4_7_anthropic_model_not_enabled_needs_the_first_use_form() -> None:
    assert _status(_resp(model_id=FTU_MODEL, entitlement="NOT_AVAILABLE"), FTU_MODEL) == "needs_first_use_form"


def test_a_mantle_target_is_needs_mantle_whatever_the_record_says() -> None:
    assert _status(_resp(), MANTLE_MODEL, endpoint="bedrock-mantle") == "needs_mantle"
    # even an otherwise-enabled-looking record does not override it, because this API does not cover mantle
    assert _status(None, MANTLE_MODEL, endpoint="bedrock-mantle") == "needs_mantle"


ANTHROPIC_MANTLE_MODEL = "anthropic.claude-opus-5-5"  # Mantle Messages target, not a bare proprietary GPT id


def test_an_anthropic_mantle_messages_target_is_needs_mantle_from_the_design_migration_path() -> None:
    # the design's migration_path convention (mantle_*), not is_mantle_model, drives this: an Anthropic
    # id never matches is_mantle_model, so without reading migration_path this would be mis-checked as
    # bedrock-runtime (PR #939 issue #2).
    design = _design((ANTHROPIC_MANTLE_MODEL, ANTHROPIC_MANTLE_MODEL), path="mantle_messages")
    result = AC.check(design, {ANTHROPIC_MANTLE_MODEL: _resp(model_id=ANTHROPIC_MANTLE_MODEL)}, None, None)
    target = result["targets"][0]
    assert target["endpoint"] == "bedrock-mantle" and target["status"] == "needs_mantle"


def test_an_unauthorized_account_needs_marketplace_perms() -> None:
    assert _status(_resp(authz="NOT_AUTHORIZED", entitlement="NOT_AVAILABLE", agreement="NOT_AVAILABLE")) == "needs_marketplace_perms"


@pytest.mark.parametrize("record", [
    None,
    {"error": "AccessDeniedException", "message": "denied"},
    {"error": "ThrottlingException", "message": "slow down"},
], ids=["not-captured", "access-denied", "throttled"])
def test_a_model_not_seen_reachable_is_unknown_never_enabled(record) -> None:
    assert _status(record) == "unknown"


def test_an_agreement_error_is_unknown() -> None:
    assert _status(_resp(agreement="ERROR", error_message="boom")) == "unknown"


def test_an_unrecognized_combination_is_unknown_not_a_pass() -> None:
    # region blank but everything else favourable -> not asserted enabled
    assert _status(_resp(region="")) == "unknown"


@pytest.mark.parametrize("agreement", ["AVAILABLE", ["AVAILABLE"], 5, None], ids=["str", "list", "int", "null"])
def test_a_wrong_typed_agreement_never_crashes_and_is_never_enabled(agreement) -> None:
    # the captured file is untrusted; a malformed agreementAvailability must not be read as enabled
    record = _resp()
    record["agreementAvailability"] = agreement
    assert AC.classify(record, RUNTIME_MODEL, "bedrock-runtime")["status"] != "enabled"


def test_the_access_denied_detail_names_the_permission_to_grant() -> None:
    detail = AC.classify({"error": "AccessDeniedException", "message": "denied"}, RUNTIME_MODEL, "bedrock-runtime")["detail"]
    assert "bedrock:GetFoundationModelAvailability" in detail


# --------------------------------------------------------------------------- the First-Time-Use rule
@pytest.mark.parametrize(("model_id", "needs"), [
    ("us.anthropic.claude-opus-4-5", True),
    ("anthropic.claude-sonnet-4-5", True),
    ("anthropic.claude-3-5-sonnet", True),
    ("us.anthropic.claude-opus-4-7", False),
    ("anthropic.claude-opus-5-5", False),
    ("us.openai.gpt-5.6-terra", False),
    ("anthropic.claude-sonnet", False),  # unparseable version -> never asserted on a guess
    ("anthropic.claude-sonnet-4-20261201-v1:0", True),  # dated snapshot: no minor version, not the date
    ("anthropic.claude-opus-4-20261201-v1:0", True),
    ("anthropic.claude-opus-4-1-20261201-v1:0", True),  # a real minor version before a date still parses
])
def test_first_use_form_only_for_anthropic_before_opus_4_7(model_id: str, needs: bool) -> None:
    assert AC.anthropic_needs_ftu(model_id) is needs


# --------------------------------------------------------------------------- the availability index
def test_availability_accepts_an_object_or_a_list() -> None:
    resp = _resp(model_id="anthropic.claude-sonnet-5")
    assert AC._availability_index({"anthropic.claude-sonnet-5": resp})["anthropic.claude-sonnet-5"] == resp
    assert AC._availability_index([resp])["anthropic.claude-sonnet-5"] == resp


def test_a_list_entry_without_a_model_id_is_rejected() -> None:
    with pytest.raises(AC.AccessInputError) as exc:
        AC._availability_index([{"regionAvailability": "AVAILABLE"}])
    assert exc.value.code == "availability_invalid"


# --------------------------------------------------------------------------- check(): severity and shape
def test_the_top_status_is_the_most_serious_among_the_targets() -> None:
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL), (FTU_MODEL, FTU_MODEL))
    avail = {RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL),
             FTU_MODEL: _resp(model_id=FTU_MODEL, entitlement="NOT_AVAILABLE")}
    result = AC.check(design, avail, "us-east-1", "us-east-1")
    assert result["status"] == "needs_first_use_form"  # more serious than enabled
    assert [t["status"] for t in result["targets"]] == ["enabled", "needs_first_use_form"]
    assert result["availability_read"] is True


def test_with_no_availability_every_target_is_unknown() -> None:
    result = AC.check(_design((RUNTIME_MODEL, RUNTIME_MODEL)), None, "us-east-1", None)
    assert result["status"] == "unknown" and result["availability_read"] is False
    assert result["targets"][0]["availability"] is None


def test_the_enabled_record_is_echoed_but_an_errored_one_is_not() -> None:
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL))
    good = AC.check(design, {RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)}, None, None)["targets"][0]
    assert good["availability"] is not None
    bad = AC.check(design, {RUNTIME_MODEL: {"error": "ResourceNotFoundException"}}, None, None)["targets"][0]
    assert bad["availability"] is None and bad["status"] == "model_not_found"


def test_a_record_is_matched_by_the_base_foundation_model_id_too() -> None:
    # captured under the base id, design targets the cross-region profile id
    result = AC.check(_design((RUNTIME_MODEL, RUNTIME_MODEL)), {"anthropic.claude-sonnet-5": _resp(model_id="anthropic.claude-sonnet-5")}, None, None)
    assert result["targets"][0]["status"] == "enabled"


def test_check_records_the_design_sha256_it_was_given() -> None:
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL))
    avail = {RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)}
    assert AC.check(design, avail, "us-east-1", "us-east-1", "deadbeef")["design_sha256"] == "deadbeef"
    assert AC.check(design, avail, "us-east-1", "us-east-1")["design_sha256"] is None


def test_a_region_mismatch_downgrades_an_otherwise_enabled_target_to_unknown() -> None:
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL))
    avail = {RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)}
    mismatched = AC.check(design, avail, "us-east-1", "eu-west-1")["targets"][0]
    assert mismatched["status"] == "unknown"
    assert "us-east-1" in mismatched["detail"] and "eu-west-1" in mismatched["detail"]
    # same Region on both sides, or either Region unknown: no downgrade
    assert AC.check(design, avail, "us-east-1", "us-east-1")["targets"][0]["status"] == "enabled"
    assert AC.check(design, avail, "us-east-1", None)["targets"][0]["status"] == "enabled"
    assert AC.check(design, avail, None, "eu-west-1")["targets"][0]["status"] == "enabled"


def test_a_region_mismatch_never_upgrades_a_target_that_was_not_already_enabled() -> None:
    design = _design((FTU_MODEL, FTU_MODEL))
    avail = {FTU_MODEL: _resp(model_id=FTU_MODEL, entitlement="NOT_AVAILABLE")}
    result = AC.check(design, avail, "us-east-1", "eu-west-1")["targets"][0]
    assert result["status"] == "needs_first_use_form"


# --------------------------------------------------------------------------- the CLI
def _cli(tmp_path: Path, *args: str, design=..., availability=None):
    if design is not ...:
        if design is not None:
            (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    extra = list(args)
    if availability is not None:
        (tmp_path / "avail.json").write_text(availability if isinstance(availability, str) else json.dumps(availability))
        extra += ["--availability", str(tmp_path / "avail.json")]
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), str(tmp_path), *extra], capture_output=True, text=True)
    assert "Traceback" not in proc.stderr, proc.stderr
    return proc.returncode, json.loads(proc.stdout)


def test_cli_writes_the_result_and_exits_zero(tmp_path) -> None:
    code, out = _cli(tmp_path, "--out", str(tmp_path / "access-readiness.json"),
                     design=_design((RUNTIME_MODEL, RUNTIME_MODEL)),
                     availability={RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)})
    assert code == 0 and out["ok"] is True and out["status"] == "enabled" and out["check"] == "access"
    assert json.loads((tmp_path / "access-readiness.json").read_text()) == out


def test_cli_takes_the_region_from_the_flag_or_preferences(tmp_path) -> None:
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL))
    code, out = _cli(tmp_path, "--region", "eu-west-1", design=design,
                     availability={RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)})
    assert code == 0 and out["design_region"] == "eu-west-1" and out["availability_region"] == "eu-west-1"
    (tmp_path / "preferences.json").write_text(json.dumps({"design_constraints": {"target_region": {"value": "us-west-2"}}}))
    code, out = _cli(tmp_path, design=design, availability={RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)})
    assert code == 0 and out["design_region"] == "us-west-2"


def test_cli_map_replaces_the_design_and_marks_a_mantle_target(tmp_path) -> None:
    code, out = _cli(tmp_path, "--map", f"gpt-4o=mantle:{MANTLE_MODEL}", design=None)
    assert code == 0 and out["targets"][0]["endpoint"] == "bedrock-mantle" and out["targets"][0]["status"] == "needs_mantle"


def test_cli_map_marks_an_anthropic_mantle_target_too(tmp_path) -> None:
    code, out = _cli(tmp_path, "--map", f"claude=mantle:{ANTHROPIC_MANTLE_MODEL}", design=None)
    assert code == 0 and out["targets"][0]["endpoint"] == "bedrock-mantle" and out["targets"][0]["status"] == "needs_mantle"


def test_cli_map_of_a_bare_gpt_id_without_the_mantle_prefix_is_still_mantle(tmp_path) -> None:
    # A bare proprietary GPT id has no bedrock-runtime form; an unprefixed --map records migration_path
    # "runtime", but the target must still be checked as bedrock-mantle and never reported Reachable now,
    # even with an all-AVAILABLE capture.
    code, out = _cli(tmp_path, "--map", f"gpt-4o={MANTLE_MODEL}",
                     availability={MANTLE_MODEL: _resp(model_id=MANTLE_MODEL)}, design=None)
    assert code == 0 and out["targets"][0]["endpoint"] == "bedrock-mantle" and out["targets"][0]["status"] == "needs_mantle"


def test_cli_map_design_has_no_design_sha256_because_it_was_never_on_disk(tmp_path) -> None:
    code, out = _cli(tmp_path, "--map", f"gpt-4o={MANTLE_MODEL}", design=None)
    assert code == 0 and out["design_sha256"] is None


def test_cli_run_records_the_sha256_of_the_exact_design_bytes_it_read(tmp_path) -> None:
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL))
    code, out = _cli(tmp_path, design=design, availability={RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)})
    assert code == 0 and out["design_sha256"] == hashlib.sha256((tmp_path / "aws-design-ai.json").read_bytes()).hexdigest()


@pytest.mark.parametrize(("kwargs", "args", "error"), [
    ({"design": None}, [], "design_missing"),
    ({"design": {"ai_architecture": {}}}, [], "design_invalid"),
    ({"design": {"ai_architecture": {"bedrock_models": []}}}, [], "design_invalid"),
    ({"design": {"ai_architecture": {"bedrock_models": [{"source_model_id": "x"}]}}}, [], "design_invalid"),
    ({"design": {"ai_architecture": {"bedrock_models": ["us.anthropic.claude-sonnet-5"]}}}, [], "design_invalid"),
    ({"availability": "{not json"}, [], "availability_unreadable"),
    ({"design": None}, ["--map", "gpt-4o"], "map_invalid"),
], ids=["no-design", "no-rows-key", "empty-rows", "row-without-target", "non-object-row", "bad-availability-json", "bad-map"])
def test_cli_names_a_bad_input_and_never_crashes(tmp_path, kwargs, args, error) -> None:
    design = kwargs.get("design", _design((RUNTIME_MODEL, RUNTIME_MODEL)))
    code, out = _cli(tmp_path, *args, design=design, availability=kwargs.get("availability"))
    assert code == 1 and out["ok"] is False and out["error"] == error and out["detail"]


# --------------------------------------------------------------------------- the readiness exposure
def test_readiness_surfaces_the_access_result_only_for_the_design_it_checked(tmp_path) -> None:
    R = _load("bma_readiness_for_access_test", READINESS)
    design_bytes = b'{"ai_architecture": {"bedrock_models": []}}'
    design_sha = hashlib.sha256(design_bytes).hexdigest()
    assert R._access_readiness(tmp_path, design_sha) is None  # absent
    (tmp_path / "access-readiness.json").write_text(json.dumps({"ok": True, "check": "access",
                                                                 "status": "needs_first_use_form",
                                                                 "design_sha256": design_sha}))
    surfaced = R._access_readiness(tmp_path, design_sha)
    assert surfaced["status"] == "needs_first_use_form" and surfaced["path"].endswith("access-readiness.json") and len(surfaced["sha256"]) == 64
    # a result for a different design, or no design read yet, is never surfaced
    assert R._access_readiness(tmp_path, "0" * 64) is None
    assert R._access_readiness(tmp_path, None) is None
    read = {"aws-design-ai.json": design_bytes}
    ready = R._ready({"migration_id": "bma-x", "run_id": "r"}, tmp_path, (), read, "design")
    assert ready["access_readiness"] == surfaced
    assert "access_readiness" not in R._ready({"migration_id": "bma-x", "run_id": "r"}, tmp_path, (), {}, "discover")
    # wrong shape or a different check artifact is not surfaced
    (tmp_path / "access-readiness.json").write_text(json.dumps({"ok": True, "check": "quota", "status": "enough",
                                                                 "design_sha256": design_sha}))
    assert R._access_readiness(tmp_path, design_sha) is None
    (tmp_path / "access-readiness.json").write_text("{not json")
    assert R._access_readiness(tmp_path, design_sha) is None
    (tmp_path / "access-readiness.json").unlink()
    assert "access_readiness" not in R._ready({"migration_id": "bma-x", "run_id": "r"}, tmp_path, (), read, "design")


# --------------------------------------------------------------------------- the guide and the skill
def test_guide_names_every_status_the_script_can_emit() -> None:
    assert set(AC.SEVERITY) == set(re.findall(r"^\| `([a-z_]+)` \|", GUIDE, flags=re.M)) - {"status"}


def test_guide_states_the_read_only_discipline_and_the_capture_command() -> None:
    for rule in ("aws bedrock get-foundation-model-availability --model-id <foundation-model-id> --region <Region>",
                 "`bedrock:GetFoundationModelAvailability`",
                 "Ask the user before running this read-only command",
                 "Never treat a model whose access was not read as enabled",
                 "It never requests access and never submits an agreement",
                 "`bedrock-model-access-for-startups`",
                 "--out $MIGRATION_DIR/access-readiness.json"):
        assert rule in GUIDE, rule


def test_the_skill_registers_the_access_check() -> None:
    checks = SKILL[SKILL.index("## Checks"):]
    assert "`references/checks/access-check.md`" in checks and "| Access " in checks
    assert "access_readiness" in SKILL  # readiness output documents the optional key


def test_the_skill_routes_to_the_access_check() -> None:
    manifest = json.loads((BMA / "references/phase-load-manifest.json").read_text(encoding="utf-8"))
    assert manifest["routes"]["check: access"] == {"orchestrator": "SKILL.md", "files": ["references/checks/access-check.md"]}
