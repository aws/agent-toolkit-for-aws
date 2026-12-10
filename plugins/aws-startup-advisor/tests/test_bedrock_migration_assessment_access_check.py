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
AMAZON_MODEL = "amazon.nova-pro-v1:0"                # first-party, not sold through AWS Marketplace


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


def test_an_unauthorized_marketplace_sold_model_needs_marketplace_perms() -> None:
    # Claude and GPT are sold through AWS Marketplace, so the Marketplace permissions are the fix
    assert _status(_resp(model_id=RUNTIME_MODEL, authz="NOT_AUTHORIZED", entitlement="NOT_AVAILABLE", agreement="NOT_AVAILABLE"),
                   RUNTIME_MODEL) == "needs_marketplace_perms"


def test_an_unauthorized_non_marketplace_model_needs_account_access_not_marketplace() -> None:
    # Amazon's own models are not sold through AWS Marketplace, so Marketplace perms cannot unblock them
    verdict = AC.classify(_resp(model_id=AMAZON_MODEL, authz="NOT_AUTHORIZED", entitlement="NOT_AVAILABLE", agreement="NOT_AVAILABLE"),
                          AMAZON_MODEL, "bedrock-runtime")
    assert verdict["status"] == "needs_account_access"
    assert "Marketplace" in verdict["detail"]  # it explains that Marketplace does not apply


@pytest.mark.parametrize(("model_id", "sold"), [
    ("us.anthropic.claude-sonnet-5", True),
    ("anthropic.claude-opus-4-5", True),
    ("openai.gpt-5.6", True),
    ("us.openai.gpt-6-astra", True),
    ("openai.gpt-oss-120b-1:0", False),   # open-weight, not a Marketplace subscription
    ("amazon.nova-pro-v1:0", False),
    ("meta.llama4-maverick", False),
    ("mistral.mistral-large", False),
])
def test_sold_via_marketplace_is_claude_and_proprietary_gpt_only(model_id: str, sold: bool) -> None:
    assert AC.sold_via_marketplace(model_id) is sold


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
    # dated Claude 4 ids -> the 8-digit date is read as minor 0, so 4.0 is still pre-4.7. Synthetic
    # dates: the real dated Sonnet 4 id is retired and banned by the model-id lint, and the integer
    # 20240101 is far above 7, so only the 8-digit rule makes these True.
    ("anthropic.claude-sonnet-4-20240101-v1:0", True),
    ("us.anthropic.claude-opus-4-20240101-v1:0", True),  # same, with a Geo profile prefix
    ("us.anthropic.claude-opus-4-7", False),
    ("anthropic.claude-opus-5-5", False),
    ("us.openai.gpt-5.6-terra", False),
    ("anthropic.claude-sonnet", False),  # unparseable version -> never asserted on a guess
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


def test_a_mantle_path_row_is_classified_on_the_mantle_endpoint_even_with_a_runtime_id() -> None:
    # F1: a mantle_messages row carries a bare anthropic.claude-* id; migration_path, not the id shape, decides
    design = {"ai_architecture": {"bedrock_models": [
        {"source_model_id": "claude", "aws_model_id": "anthropic.claude-sonnet-4-5", "migration_path": "mantle_messages"}]}}
    avail = {"anthropic.claude-sonnet-4-5": _resp(model_id="anthropic.claude-sonnet-4-5")}  # looks fully enabled
    target = AC.check(design, avail, "us-east-1", "us-east-1")["targets"][0]
    assert target["endpoint"] == "bedrock-mantle" and target["status"] == "needs_mantle"


def test_a_mantle_id_with_a_runtime_path_is_classified_on_runtime() -> None:
    # the inverse: an id-shape heuristic would say mantle, but an explicit runtime path wins
    design = {"ai_architecture": {"bedrock_models": [
        {"source_model_id": "gpt", "aws_model_id": "us.openai.gpt-5.6-terra", "migration_path": "runtime_openai_cris"}]}}
    target = AC.check(design, {"us.openai.gpt-5.6-terra": _resp(model_id="us.openai.gpt-5.6-terra")}, "us-east-1", "us-east-1")["targets"][0]
    assert target["endpoint"] == "bedrock-runtime" and target["status"] == "enabled"


def test_availability_from_another_region_is_unknown_not_enabled() -> None:
    # F2: access is per Region; a capture from a different Region cannot vouch for the design's Region
    design = _design((RUNTIME_MODEL, RUNTIME_MODEL))
    avail = {RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)}  # all-favourable
    assert AC.check(design, avail, "us-east-1", "us-east-1")["targets"][0]["status"] == "enabled"
    cross = AC.check(design, avail, "us-east-1", "eu-west-1")["targets"][0]
    assert cross["status"] == "unknown" and "us-east-1" in cross["detail"] and "eu-west-1" in cross["detail"]


def test_a_mantle_target_is_not_downgraded_by_a_region_mismatch() -> None:
    # needs_mantle is endpoint-derived, not read from the capture, so a region mismatch leaves it alone
    design = {"ai_architecture": {"bedrock_models": [
        {"source_model_id": "gpt", "aws_model_id": MANTLE_MODEL, "migration_path": "mantle"}]}}
    target = AC.check(design, {MANTLE_MODEL: _resp(model_id=MANTLE_MODEL)}, "us-east-1", "eu-west-1")["targets"][0]
    assert target["status"] == "needs_mantle"


def test_check_records_the_design_digest_it_was_given() -> None:
    # F3: the digest is carried through so readiness.py and report-ai.py can reject a stale result
    result = AC.check(_design((RUNTIME_MODEL, RUNTIME_MODEL)), None, "us-east-1", None, "abc123")
    assert result["design_sha256"] == "abc123"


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


def test_cli_binds_the_result_to_the_design_file_digest(tmp_path) -> None:
    # F3: a run against aws-design-ai.json records that file's sha256 in the result
    code, out = _cli(tmp_path, design=_design((RUNTIME_MODEL, RUNTIME_MODEL)),
                     availability={RUNTIME_MODEL: _resp(model_id=RUNTIME_MODEL)})
    assert code == 0 and out["design_sha256"] == hashlib.sha256((tmp_path / "aws-design-ai.json").read_bytes()).hexdigest()


def test_cli_map_run_has_no_design_digest(tmp_path) -> None:
    # --map has no design file to bind to, so the result is not tied to one
    code, out = _cli(tmp_path, "--map", f"gpt-4o=mantle:{MANTLE_MODEL}", design=None)
    assert code == 0 and out["design_sha256"] is None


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
def test_readiness_surfaces_the_access_result_only_when_present_well_shaped_and_bound_to_the_design(tmp_path) -> None:
    R = _load("bma_readiness_for_access_test", READINESS)
    assert R._access_readiness(tmp_path) is None  # absent
    design_bytes = json.dumps(_design((RUNTIME_MODEL, RUNTIME_MODEL))).encode("utf-8")
    (tmp_path / "aws-design-ai.json").write_bytes(design_bytes)
    digest = hashlib.sha256(design_bytes).hexdigest()
    # well-shaped and bound to the current design -> surfaced
    (tmp_path / "access-readiness.json").write_text(json.dumps(
        {"ok": True, "check": "access", "status": "needs_first_use_form", "design_sha256": digest}))
    surfaced = R._access_readiness(tmp_path)
    assert surfaced["status"] == "needs_first_use_form" and surfaced["path"].endswith("access-readiness.json") and len(surfaced["sha256"]) == 64
    ready = R._ready({"migration_id": "bma-x", "run_id": "r"}, tmp_path, (), {}, "discover")
    assert ready["access_readiness"] == surfaced
    # F3: a result bound to a different design is ignored
    (tmp_path / "access-readiness.json").write_text(json.dumps(
        {"ok": True, "check": "access", "status": "needs_first_use_form", "design_sha256": "0" * 64}))
    assert R._access_readiness(tmp_path) is None
    # the same result, but with no design to bind against, is also ignored
    good = json.dumps({"ok": True, "check": "access", "status": "needs_first_use_form", "design_sha256": digest})
    (tmp_path / "access-readiness.json").write_text(good)
    (tmp_path / "aws-design-ai.json").unlink()
    assert R._access_readiness(tmp_path) is None
    (tmp_path / "aws-design-ai.json").write_bytes(design_bytes)
    # wrong shape or a different check artifact is not surfaced
    (tmp_path / "access-readiness.json").write_text(json.dumps({"ok": True, "check": "quota", "status": "enough", "design_sha256": digest}))
    assert R._access_readiness(tmp_path) is None
    (tmp_path / "access-readiness.json").write_text("{not json")
    assert R._access_readiness(tmp_path) is None
    (tmp_path / "access-readiness.json").unlink()
    assert "access_readiness" not in R._ready({"migration_id": "bma-x", "run_id": "r"}, tmp_path, (), {}, "discover")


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
