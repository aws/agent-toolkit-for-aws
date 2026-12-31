"""Tests for gcp-to-aws scripts/bma-handoff.py: the four sibling routes, the profile conversion, and accepting a bedrock-migration-assessment run."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
FIXTURES = PLUGIN_ROOT / "fixtures"
SCRIPT = SKILLS / "gcp-to-aws" / "scripts" / "bma-handoff.py"
RUN_ID = "5b0c3d1e-7a2f-4c6b-9e81-2d4f6a8b0c13"
BMA_FILES = ("ai-workload-profile.json", "preferences.json", "aws-design-ai.json", "estimation-ai.json", "openai-usage-profile.json")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A plugin layout with gcp-to-aws's script beside a real copy of bedrock-migration-assessment."""
    root = tmp_path / "skills"
    (root / "gcp-to-aws" / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "gcp-to-aws" / "scripts" / SCRIPT.name)
    shutil.copytree(SKILLS / "bedrock-migration-assessment", root / "bedrock-migration-assessment",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _cli(tree: Path, *args: str, cwd: Path | None = None) -> tuple[int, dict]:
    script = tree / "gcp-to-aws" / "scripts" / SCRIPT.name
    out = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, cwd=cwd or tree, timeout=120)
    return out.returncode, json.loads(out.stdout)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _legacy(models: list[dict], **extra) -> dict:
    return {"metadata": {"profile_source": "merged"}, "summary": {"ai_source": "gemini"}, "models": models,
            "integration": {"pattern": "direct_sdk"}, "infrastructure": [], "workloads": [], **extra}


def _model(model_id: str, service: str, *sources: str) -> dict:
    return {"model_id": model_id, "service": service, "detected_via": list(sources),
            "evidence": [{"source": s, "file": "x"} for s in sources], "capabilities_used": ["text_generation"], "usage_context": "chat"}


def _gcp_run(tmp_path: Path, infra: bool, profile: dict | None = None) -> Path:
    run = tmp_path / ".migration" / "1119-2100"
    run.mkdir(parents=True)
    (run / "ai-workload-profile.json").write_text(json.dumps(profile or _legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "code")])))
    if infra:
        (run / "gcp-resource-inventory.json").write_text(json.dumps({"resources": [{"type": "google_cloud_run_v2_service"}]}))
    return run


def _bma_run(tmp_path: Path, phases: dict | None = None) -> Path:
    run = tmp_path / ".migration" / "bma-1119-2101"
    run.mkdir(parents=True)
    for name in BMA_FILES:
        shutil.copy(FIXTURES / "bma-estimate-measured" / name, run / name)
    status = {"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-11-19T21:00:00Z", "initiated_by": "GCP_TO_AWS",
              "phases": phases or dict.fromkeys(("discover", "clarify", "design", "estimate"), "completed")}
    (run / ".phase-status.json").write_text(json.dumps(status))
    return run


def _legacy_dir(tmp_path: Path) -> Path:
    run = tmp_path / ".migration" / "1119-2100"
    run.mkdir(parents=True, exist_ok=True)
    return run


def _converted(gcp: Path, bma: Path) -> None:
    """Stand in for convert: the assessment run already holds the neutral profile this run handed over."""
    shutil.copy(bma / "ai-workload-profile.json", gcp / "ai-workload-profile.neutral.json")
    (gcp / "ai-handoff.json").write_text(json.dumps({
        "profile_digest": "sha256:" + _sha(gcp / "ai-workload-profile.json"), "status": "converted",
        "assessment_profile_digest": "sha256:" + _sha(bma / "ai-workload-profile.json"), "artifacts": {},
        "infrastructure_moves": (gcp / "gcp-resource-inventory.json").exists()}))


def _open(tree: Path, gcp: Path, bma: Path, stop_after: str, convert: bool = True) -> tuple[int, dict]:
    if convert:
        _converted(gcp, bma)
    return _cli(tree, "host-answers", str(gcp), str(bma), "--stop-after", stop_after)


# --------------------------------------------------------------------------- probe

def test_probe_finds_the_installed_sibling(tree: Path) -> None:
    code, out = _cli(tree, "probe")
    assert code == 0 and out["status"] == "present"
    assert Path(out["bma_base"]).resolve() == (tree / "bedrock-migration-assessment").resolve()


def test_probe_runs_from_the_users_project_directory(tree: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    assert _cli(tree, "probe", cwd=project)[1]["status"] == "present"


def test_probe_reports_a_missing_sibling_as_absent(tree: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    code, out = _cli(tree, "probe")
    assert code == 1 and out["status"] == "absent"


def _break_validator(base: Path) -> None:
    (base / "scripts" / "validate-ai-profile.py").write_text('import json; print(json.dumps({"ok": True}))\n')


def _ready_on_anything(base: Path) -> None:
    (base / "scripts" / "readiness.py").write_text('import json; print(json.dumps({"ready": True}))\n')


def _validator_prints_invalid_bytes(base: Path) -> None:
    (base / "scripts" / "validate-ai-profile.py").write_text('import sys; sys.stdout.buffer.write(b"\\xff\\xfe{}")\n')


def _readiness_without_discover(base: Path) -> None:
    path = base / "scripts" / "readiness.py"
    path.write_text(path.read_text().replace("choices=THROUGH,", "choices=THROUGH[1:],", 1))


def _skill_md_not_utf8(base: Path) -> None:
    (base / "SKILL.md").write_bytes(b"---\nname: bedrock-migration-assessment\n---\n\xff\n")


@pytest.mark.parametrize("tamper", [
    lambda b: (b / "scripts" / "readiness.py").unlink(),
    lambda b: (b / "references" / "phases" / "design" / "design-ai.md").unlink(),
    lambda b: (b / "references" / "phases" / "generate" / "generate-ai.md").unlink(),
    lambda b: (b / "scripts" / "generate-ai.py").unlink(),
    lambda b: (b / "SKILL.md").write_text((b / "SKILL.md").read_text().replace("name: bedrock-migration-assessment", "name: other-skill", 1)),
    lambda b: (b / "SKILL.md").unlink(),
    _break_validator,
    _ready_on_anything,
    _validator_prints_invalid_bytes,
    _skill_md_not_utf8,
    _readiness_without_discover,
], ids=["no-readiness", "no-design-phase", "no-generate-phase", "no-generate-script", "renamed-skill", "no-skill-md", "validator-accepts-legacy", "readiness-always-ready",
        "validator-prints-invalid-bytes", "skill-md-not-utf8",
        "readiness-without-discover"])
def test_probe_reports_a_changed_sibling_as_tampered(tamper, tree: Path) -> None:
    tamper(tree / "bedrock-migration-assessment")
    code, out = _cli(tree, "probe")
    assert code == 1 and out["status"] == "tampered" and out["detail"]


# --------------------------------------------------------------------------- the four routes

def test_route_present_delegates(tree: Path, tmp_path: Path) -> None:
    run = _gcp_run(tmp_path, infra=True)
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "delegate"
    assert not (run / "ai-handoff.json").exists()


def test_route_absent_with_infrastructure_defers_ai_visibly(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=True)
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "defer" and out["reason"] == "bma_absent"
    assert "bedrock-migration-assessment" in out["message"]
    record = json.loads((run / "ai-handoff.json").read_text())
    assert record["status"] == "deferred" and record["reason"] == "bma_absent"
    assert record["profile_digest"] == "sha256:" + _sha(run / "ai-workload-profile.json")


def test_route_absent_ai_only_stops_with_a_named_error(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=False)
    code, out = _cli(tree, "route", str(run))
    assert code == 1 and out["route"] == "stop" and out["reason"] == "bma_required"
    assert "install" in out["message"].lower() and "bedrock-migration-assessment" in out["message"]
    assert not (run / "ai-handoff.json").exists()


def test_a_skip_record_billing_profile_is_not_infrastructure(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=False)
    (run / "billing-profile.json").write_text(json.dumps({"services": [], "warnings": ["skipped"]}))
    assert _cli(tree, "route", str(run))[1]["reason"] == "bma_required"
    (run / "billing-profile.json").write_text(json.dumps({"services": [{"service": "Cloud Run"}]}))
    assert _cli(tree, "route", str(run))[1]["route"] == "defer"


@pytest.mark.parametrize("infra", [True, False])
def test_route_tampered_fails_closed(infra, tree: Path, tmp_path: Path) -> None:
    _break_validator(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=infra)
    code, out = _cli(tree, "route", str(run))
    assert code == 1 and out["route"] == "stop" and out["reason"] == "bma_tampered"
    assert not (run / "ai-handoff.json").exists()


def test_tampered_with_infrastructure_continues_only_when_the_user_chose_infra_only(tree: Path, tmp_path: Path) -> None:
    _break_validator(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=True)
    code, out = _cli(tree, "route", str(run), "--infra-only")
    assert code == 0 and out["route"] == "defer" and out["reason"] == "bma_tampered"
    assert json.loads((run / "ai-handoff.json").read_text())["reason"] == "bma_tampered"


def test_infra_only_defers_when_the_sibling_prints_invalid_bytes(tree: Path, tmp_path: Path) -> None:
    _validator_prints_invalid_bytes(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=True)
    code, out = _cli(tree, "route", str(run), "--infra-only")
    assert code == 0 and out["route"] == "defer" and out["reason"] == "bma_tampered"


def test_infra_only_does_not_rescue_an_ai_only_run(tree: Path, tmp_path: Path) -> None:
    _break_validator(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=False)
    assert _cli(tree, "route", str(run), "--infra-only")[1]["reason"] == "bma_tampered"


def test_route_without_an_ai_profile_has_nothing_to_hand_off(tree: Path, tmp_path: Path) -> None:
    run = _gcp_run(tmp_path, infra=True)
    (run / "ai-workload-profile.json").unlink()
    (run / "ai-handoff.json").write_text("{}")
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "no_ai" and not (run / "ai-handoff.json").exists()


# --------------------------------------------------------------------------- convert

def _scan_profile() -> dict:
    return json.loads((FIXTURES / "bma-estimate-measured" / "ai-workload-profile.json").read_text())


def _validate(tree: Path, path: Path) -> dict:
    script = tree / "bedrock-migration-assessment" / "scripts" / "validate-ai-profile.py"
    out = subprocess.run([sys.executable, str(script), str(path)], capture_output=True, text=True)
    assert out.returncode == 0, out.stdout
    return json.loads(out.stdout)


def test_convert_adds_vertex_models_that_iac_or_monitoring_proved(tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([
        _model("gemini-2.5-flash-preview-05-20", "vertex_ai_generative", "monitoring"),
        _model("Gemini-1.5-Pro-002", "vertex_ai_generative", "code", "terraform"),
        _model("text-embedding-004", "vertex_ai_embeddings", "terraform"),
    ])))
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(_scan_profile()))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    code, out = _cli(tree, "convert", str(legacy.parent), "--scan", str(scan))
    assert code == 0 and out["ok"] is True and out["not_converted"] == []
    profile = json.loads(out_path.read_text())
    vertex = [s for s in profile["ai_sources"] if (s["provider"], s["source_service"]) == ("google", "vertex_ai")]
    assert len(vertex) == 1
    assert vertex[0]["models"] == ["gemini-1.5-pro", "gemini-2.5-flash", "text-embedding-004"]
    assert vertex[0]["model_families"] == ["embedding", "gemini"]
    by_model = {o["normalized_model"]: o for o in vertex[0]["model_observations"]}
    assert by_model["gemini-2.5-flash"]["raw_model"] == "gemini-2.5-flash-preview-05-20"
    assert by_model["gemini-2.5-flash"]["evidence"][0] == {"provenance": "live_api", "confidence": "high",
                                                             "detail": "gcp-to-aws Cloud Monitoring publisher tokens"}
    assert by_model["gemini-1.5-pro"]["raw_model"] == "Gemini-1.5-Pro-002"
    assert [e["provenance"] for e in by_model["gemini-1.5-pro"]["evidence"]] == ["iac"]
    assert [s for s in profile["ai_sources"] if s["provider"] == "openai"] == [s for s in _scan_profile()["ai_sources"] if s["provider"] == "openai"]
    _validate(tree, out_path)


def test_convert_never_guesses_a_service_from_code_or_names(tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([
        _model("gemini-2.5-flash", "vertex_ai_generative", "code"),
        _model("claude-3-5-sonnet", "vertex_partner_model", "monitoring"),
        _model("gpt-4o", "openai_api", "code"),
        _model("gemini-2.0-flash-lite-001", "vertex_ai_generative", "terraform"),
    ])))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    code, out = _cli(tree, "convert", str(legacy.parent))
    assert code == 0
    assert {(n["model"], n["reason"]) for n in out["not_converted"]} == {
        ("gemini-2.5-flash", "code_evidence_only"),
        ("claude-3-5-sonnet", "unsupported_service"),
        ("gpt-4o", "code_evidence_only"),
    }
    profile = json.loads(out_path.read_text())
    assert profile["schema_version"] == "1.0" and profile["gateways"] == []
    assert [s["models"] for s in profile["ai_sources"]] == [["gemini-2.0-flash-lite"]]
    _validate(tree, out_path)


def test_convert_with_nothing_proved_and_no_scan_writes_nothing(tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "code")])))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    code, out = _cli(tree, "convert", str(legacy.parent))
    assert code == 1 and out["error"] == "no_ai_sources" and not out_path.exists()


def test_convert_adds_proof_to_a_vertex_source_the_scan_already_has(tree: Path, tmp_path: Path) -> None:
    scan_doc = _scan_profile()
    scan_doc["ai_sources"].append({"provider": "google", "source_service": "vertex_ai", "model_families": ["gemini"],
                                   "model_evidence": "observed", "models": ["gemini-2.5-flash"],
                                   "model_observations": [{"normalized_model": "gemini-2.5-flash", "raw_model": "gemini-2.5-flash",
                                                           "model_family": "gemini",
                                                           "evidence": [{"provenance": "code", "confidence": "high"}]}]})
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(scan_doc))
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "monitoring", "code")])))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    assert _cli(tree, "convert", str(legacy.parent), "--scan", str(scan))[0] == 0
    vertex = [s for s in json.loads(out_path.read_text())["ai_sources"] if s["source_service"] == "vertex_ai"]
    assert len(vertex) == 1 and vertex[0]["models"] == ["gemini-2.5-flash"]
    assert [e["provenance"] for e in vertex[0]["model_observations"][0]["evidence"]] == ["code", "live_api"]
    _validate(tree, out_path)


def test_convert_merges_rows_that_name_the_same_model(tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([
        _model("publishers/google/models/gemini-2.5-flash-preview-05-20", "vertex_ai_generative", "monitoring"),
        _model("gemini-2.5-flash", "vertex_ai_generative", "terraform"),
        _model("gemini-2.5-flash-lite", "vertex_ai_generative", "terraform"),
        _model("gemini-3", "vertex_ai_generative", "terraform"),
        _model("projects/acme-prod/locations/us-central1/publishers/google/models/gemini-3", "vertex_ai_generative", "monitoring"),
    ])))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    assert _cli(tree, "convert", str(legacy.parent))[0] == 0
    (source,) = json.loads(out_path.read_text())["ai_sources"]
    assert source["models"] == ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-3"]
    flash = source["model_observations"][0]
    assert flash["raw_model"] == "publishers/google/models/gemini-2.5-flash-preview-05-20"
    assert [e["provenance"] for e in flash["evidence"]] == ["live_api", "iac"]
    assert [e["provenance"] for e in source["model_observations"][2]["evidence"]] == ["iac", "live_api"]
    _validate(tree, out_path)


def test_convert_refuses_to_change_a_vertex_source_a_gateway_routes_to(tree: Path, tmp_path: Path) -> None:
    scan_doc = {"schema_version": "1.0", "ai_sources": [{
        "provider": "google", "source_service": "vertex_ai", "model_families": ["gemini"], "model_evidence": "observed",
        "models": ["gemini-2.5-pro"], "model_observations": [{"normalized_model": "gemini-2.5-pro", "raw_model": "google/gemini-2.5-pro",
                                                              "model_family": "gemini", "evidence": [{"provenance": "code", "confidence": "high"}]}]}],
        "gateways": [{"product": "openrouter", "type": "llm_router", "upstream_evidence": "observed", "upstreams": [
            {"provider": "google", "source_service": "vertex_ai",
             "model_families": [{"family": "gemini", "model_evidence": "observed", "models": ["gemini-2.5-pro"]}]}]}]}
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(scan_doc))
    _validate(tree, scan)
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")])))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    code, out = _cli(tree, "convert", str(legacy.parent), "--scan", str(scan))
    assert code == 1 and out["error"] == "convert_conflict" and not out_path.exists()


@pytest.mark.parametrize("bad", ["not json", json.dumps({"schema_version": "1.0", "ai_sources": [], "gateways": []})])
def test_convert_rejects_a_scan_the_validator_rejects(bad, tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")])))
    scan = tmp_path / "scan.json"
    scan.write_text(bad if bad == "not json" else json.dumps({**json.loads(bad), "summary": {}}))
    out_path = legacy.parent / "ai-workload-profile.neutral.json"
    code, out = _cli(tree, "convert", str(legacy.parent), "--scan", str(scan))
    assert code == 1 and out["error"] in {"scan_unreadable", "scan_invalid"} and not out_path.exists()


def test_convert_refuses_when_the_sibling_is_not_present(tree: Path, tmp_path: Path) -> None:
    _break_validator(tree / "bedrock-migration-assessment")
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")])))
    code, out = _cli(tree, "convert", str(legacy.parent))
    assert code == 1 and out["error"] == "bma_tampered"


# --------------------------------------------------------------------------- host answers and accept

def _gcp_prefs(run: Path) -> dict:
    bma = json.loads((FIXTURES / "bma-estimate-measured" / "preferences.json").read_text())
    prefs = {"metadata": {"migration_type": "full", "clarify_mode": "wizard"},
             "design_constraints": {k: bma["design_constraints"][k] for k in ("target_region", "compliance")},
             "startup_constraints": {}}
    prefs["design_constraints"]["availability"] = {"value": "single-az", "chosen_by": "default", "prompt": "p",
                                                   "design_consequence": "c", "source": "default:Q5"}
    (run / "preferences.json").write_text(json.dumps(prefs))
    return prefs


def test_host_answers_pass_only_region_and_compliance_and_open_the_handoff(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    code, out = _open(tree, gcp, bma, "clarify")
    assert code == 0
    host = json.loads((bma / "host-answers.json").read_text())
    expected = {k: {f: v for f, v in prefs["design_constraints"][k].items() if f not in ("question_id", "source")} | {"source": "host:gcp-to-aws"}
                for k in ("target_region", "compliance")}
    assert host == {"host_skill": "gcp-to-aws", "infrastructure_moves": True, "stop_after": "clarify", "design_constraints": expected}
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record == {"profile_digest": "sha256:" + _sha(gcp / "ai-workload-profile.json"), "assessment_dir": bma.name,
                      "assessment_profile_digest": "sha256:" + _sha(bma / "ai-workload-profile.json"),
                      "status": "in_progress", "artifacts": {}, "infrastructure_moves": True}


def test_host_answers_also_pass_data_classification_when_recorded(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    prefs["design_constraints"]["data_classification"] = {"value": ["cardholder"], "chosen_by": "user", "prompt": "p",
                                                           "design_consequence": "c", "source": "user:CQ1"}
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    bma = _bma_run(tmp_path)
    code, out = _open(tree, gcp, bma, "clarify")
    assert code == 0
    host = json.loads((bma / "host-answers.json").read_text())
    assert host["design_constraints"]["data_classification"] == {"value": ["cardholder"], "chosen_by": "user", "prompt": "p",
                                                                  "design_consequence": "c", "source": "host:gcp-to-aws"}


def test_host_answers_for_an_ai_only_run_answer_nothing(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _bma_run(tmp_path)
    assert _open(tree, gcp, bma, "clarify")[0] == 0
    host = json.loads((bma / "host-answers.json").read_text())
    assert host["design_constraints"] == {} and host["infrastructure_moves"] is False


def test_accept_clarify_copies_ai_answers_into_gcp_preferences(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path, {"discover": "completed", "clarify": "completed", "design": "pending", "estimate": "pending"})
    _open(tree, gcp, bma, "clarify")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0 and out["ok"] is True
    merged = json.loads((gcp / "preferences.json").read_text())
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    assert merged["ai_constraints"] == bma_prefs["ai_constraints"]
    assert merged["startup_constraints"]["startup_program_status"] == bma_prefs["startup_constraints"]["startup_program_status"]
    assert merged["design_constraints"] == prefs["design_constraints"]
    assert merged["metadata"]["migration_type"] == "full"
    assert merged["metadata"]["ai_preferences_source"] == {"assessment_dir": bma.name, "sha256": _sha(bma / "preferences.json"),
                                                           "startup_keys": ["startup_program_status"], "startup_before": {}}
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record["status"] == "in_progress" and record["through"] == "clarify"
    assert record["artifacts"] == {"preferences.json": _sha(bma / "preferences.json")}
    assert not (gcp / "aws-design-ai.json").exists()


def test_accept_clarify_for_an_ai_only_run_writes_the_assessment_preferences(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "clarify")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")[0] == 0
    written = json.loads((gcp / "preferences.json").read_text())
    source = written["metadata"].pop("ai_preferences_source")
    assert written == json.loads((bma / "preferences.json").read_text()) and source["sha256"] == _sha(bma / "preferences.json")


def test_accept_estimate_copies_the_design_and_estimate_and_closes_the_handoff(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 0
    for name in ("aws-design-ai.json", "estimation-ai.json"):
        assert (gcp / name).read_bytes() == (bma / name).read_bytes()
    assert json.loads((gcp / "ai-workload-profile.json").read_text())["summary"]["ai_source"] == "gemini"
    merged = json.loads((gcp / "preferences.json").read_text())
    assert merged["ai_constraints"] == json.loads((bma / "preferences.json").read_text())["ai_constraints"]
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record["status"] == "assessment_completed" and record["through"] == "estimate"
    assert set(record["artifacts"]) == {"preferences.json", "aws-design-ai.json", "estimation-ai.json"}


def test_accept_stops_on_a_run_that_is_not_ready(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path, {"discover": "completed", "clarify": "completed", "design": "in_progress", "estimate": "pending"})
    _open(tree, gcp, bma, "design")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "design")
    assert code == 1 and out["error"] == "assessment_not_ready" and out["reason"] == "phase_incomplete"
    assert not (gcp / "aws-design-ai.json").exists()


def test_accept_fails_closed_when_readiness_reports_a_wrong_hash(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    base = tree / "bedrock-migration-assessment" / "scripts"
    real = (base / "readiness.py").read_text()
    (base / "readiness.py").write_text(real.replace('hashlib.sha256(read[f]).hexdigest()', '"0" * 64'))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 1 and out["error"] == "bma_tampered"
    assert not (gcp / "aws-design-ai.json").exists() and not (gcp / "estimation-ai.json").exists()


def test_accept_stops_when_discovery_changed_after_the_handoff(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([])))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 1 and out["error"] == "profile_changed"


def test_a_changed_profile_cannot_reopen_the_old_assessment_run(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([])))
    code, out = _open(tree, gcp, bma, "estimate", convert=False)
    assert code == 1 and out["error"] == "profile_changed"
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[1]["error"] == "profile_changed"
    fresh = bma.parent / "bma-1119-2300"
    shutil.copytree(bma, fresh)
    assert _open(tree, gcp, fresh, "estimate")[0] == 0
    assert _cli(tree, "accept", str(gcp), str(fresh), "--through", "estimate")[0] == 0


def test_accept_stops_when_gcp_answers_changed_after_the_handoff(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path, {"discover": "completed", "clarify": "completed", "design": "pending", "estimate": "pending"})
    _open(tree, gcp, bma, "clarify")
    prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 1 and out["error"] == "host_answers_stale"


def test_accept_without_an_open_handoff_is_refused(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    bma = _bma_run(tmp_path)
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 1 and out["error"] == "handoff_not_open"


def test_accept_refuses_an_assessment_dir_the_handoff_did_not_name(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    other = bma.parent / "bma-1119-2200"
    shutil.copytree(bma, other)
    code, out = _cli(tree, "accept", str(gcp), str(other), "--through", "estimate")
    assert code == 1 and out["error"] == "handoff_mismatch"


def test_host_answers_refuse_a_run_that_assessed_another_profile(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _converted(gcp, bma)
    record = json.loads((gcp / "ai-handoff.json").read_text())
    record["assessment_profile_digest"] = "sha256:" + hashlib.sha256(json.dumps(GOOD_PROFILE_FOR_TEST).encode()).hexdigest()
    (gcp / "ai-handoff.json").write_text(json.dumps(record))
    code, out = _open(tree, gcp, bma, "clarify", convert=False)
    assert code == 1 and out["error"] == "assessment_profile_mismatch"
    assert json.loads((gcp / "ai-handoff.json").read_text())["status"] == "converted" and not (bma / "host-answers.json").exists()


def test_host_answers_refuse_a_run_the_user_started_before_writing(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    status = json.loads((bma / ".phase-status.json").read_text())
    del status["initiated_by"]
    (bma / ".phase-status.json").write_text(json.dumps(status))
    code, out = _open(tree, gcp, bma, "clarify")
    assert code == 1 and out["error"] == "handoff_mismatch" and not (bma / "host-answers.json").exists()


def test_host_answers_need_a_converted_profile(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    bma = _bma_run(tmp_path)
    code, out = _open(tree, gcp, bma, "clarify", convert=False)
    assert code == 1 and out["error"] == "handoff_not_open"


def test_convert_opens_the_handoff_with_both_profile_digests(tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")])))
    assert _cli(tree, "convert", str(legacy.parent))[0] == 0
    record = json.loads((legacy.parent / "ai-handoff.json").read_text())
    assert record == {"profile_digest": "sha256:" + _sha(legacy), "status": "converted", "artifacts": {}, "infrastructure_moves": False,
                      "assessment_profile_digest": "sha256:" + _sha(legacy.parent / "ai-workload-profile.neutral.json")}


def test_accept_never_moves_a_handoff_back_to_an_earlier_phase(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 1 and out["error"] == "accept_regressed"
    assert json.loads((gcp / "ai-handoff.json").read_text())["status"] == "assessment_completed"
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0


def test_a_project_billed_only_for_vertex_ai_has_no_infrastructure(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=False)
    (run / "billing-profile.json").write_text(json.dumps({"services": [
        {"gcp_service": "Vertex AI", "gcp_service_type": "google_vertex_ai_endpoint", "ai_signals": ["vertex_ai"]}]}))
    (run / "gcp-resource-inventory.json").write_text(json.dumps({"resources": [{"type": "google_vertex_ai_endpoint"}]}))
    assert _cli(tree, "route", str(run))[1]["reason"] == "bma_required"
    (run / "billing-profile.json").write_text(json.dumps({"services": [
        {"gcp_service": "Vertex AI", "gcp_service_type": "google_vertex_ai_endpoint", "ai_signals": ["vertex_ai"]},
        {"gcp_service": "Cloud Run", "gcp_service_type": "google_cloud_run_v2_service", "ai_signals": []}]}))
    assert _cli(tree, "route", str(run))[1]["route"] == "defer"


@pytest.mark.parametrize("row, route", [
    ({"gcp_service": "Compute Engine", "gcp_service_type": "google_compute_instance", "ai_signals": ["gpu"]}, "defer"),
    ({"gcp_service": "Generative Language API", "ai_signals": ["generative_ai"]}, "stop"),
    ("Cloud Run", "defer"),
], ids=["typed-service-with-ai-signals", "untyped-ai-service", "non-object-row"])
def test_only_vertex_or_untyped_ai_billing_rows_are_ai(row, route, tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=False)
    (run / "billing-profile.json").write_text(json.dumps({"services": [row]}))
    assert _cli(tree, "route", str(run))[1]["route"] == route


def test_accept_refuses_a_run_another_skill_or_the_user_started(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    status = json.loads((bma / ".phase-status.json").read_text())
    del status["initiated_by"]
    (bma / ".phase-status.json").write_text(json.dumps(status))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 1 and out["error"] == "handoff_mismatch" and not (gcp / "aws-design-ai.json").exists()


def test_an_inventory_with_no_resources_is_not_infrastructure(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _gcp_run(tmp_path, infra=False)
    (run / "gcp-resource-inventory.json").write_text(json.dumps({"metadata": {}, "resources": []}))
    assert _cli(tree, "route", str(run))[1]["reason"] == "bma_required"


GOOD_PROFILE_FOR_TEST = {"schema_version": "1.0", "gateways": [], "ai_sources": [{
    "provider": "anthropic", "source_service": "anthropic_api", "model_families": ["claude"], "model_evidence": "not_observed",
    "models": [], "model_observations": []}]}


@pytest.mark.parametrize("reroute", ["no_ai", "defer", "delegate"])
def test_rerouting_removes_what_an_earlier_accept_copied(reroute, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    if reroute == "no_ai":
        (gcp / "ai-workload-profile.json").unlink()
    elif reroute == "defer":
        shutil.rmtree(tree / "bedrock-migration-assessment")
    else:
        (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([_model("gemini-2.5-pro", "vertex_ai_generative", "code")])))
    assert _cli(tree, "route", str(gcp))[1]["route"] == reroute
    if reroute == "delegate":
        assert _cli(tree, "convert", str(gcp))[1]["error"] == "no_ai_sources"
    for name in ("aws-design-ai.json", "estimation-ai.json", "ai-workload-profile.neutral.json"):
        assert not (gcp / name).exists(), name
    assert json.loads((gcp / "preferences.json").read_text()) == prefs
    assert (gcp / "ai-handoff.json").exists() is (reroute == "defer")


def test_delegating_again_keeps_a_handoff_for_the_same_profile(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "design")[0] == 0
    assert _cli(tree, "route", str(gcp))[1]["route"] == "delegate"
    assert (gcp / "aws-design-ai.json").exists()
    assert json.loads((gcp / "ai-handoff.json").read_text())["through"] == "design"


def test_delegating_after_a_deferral_clears_the_deferral(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    assert _cli(tree, "route", str(gcp), "--infra-only")[1]["route"] == "defer"
    assert _cli(tree, "route", str(gcp))[1]["route"] == "delegate"
    assert not (gcp / "ai-handoff.json").exists()


@pytest.mark.parametrize("record", [b"[]", b'"converted"', b"{not json", b"\xff\xfe{}"])
@pytest.mark.parametrize(("args", "want"), [((), "delegate"), (("--infra-only",), "defer")])
def test_rerouting_replaces_a_handoff_record_that_is_not_an_object(record, args, want, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    (gcp / "ai-handoff.json").write_bytes(record)
    assert _cli(tree, "route", str(gcp), *args)[1]["route"] == want
    held = gcp / "ai-handoff.json"
    assert not held.exists() if want == "delegate" else json.loads(held.read_text())["status"] == "deferred"


def test_an_infrastructure_run_needs_gcp_preferences_before_the_handoff(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    bma = _bma_run(tmp_path)
    code, out = _open(tree, gcp, bma, "estimate")
    assert code == 1 and out["error"] == "preferences_missing"
    assert not (bma / "host-answers.json").exists()
    assert json.loads((gcp / "ai-handoff.json").read_text())["status"] == "converted"


def test_accept_stops_when_gcp_preferences_disappear_after_the_handoff(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    assert _open(tree, gcp, bma, "estimate")[0] == 0
    (gcp / "preferences.json").unlink()
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 1 and out["error"] == "preferences_missing"
    assert not (gcp / "preferences.json").exists()


def test_accepting_phase_by_phase_never_reports_unchanged_answers_as_stale(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    assert _open(tree, gcp, bma, "estimate")[0] == 0
    for through in ("clarify", "design", "estimate"):
        code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", through)
        assert code == 0, out


def test_rerouting_keeps_an_ai_design_the_handoff_did_not_copy(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    (gcp / "aws-design-ai.json").write_text("{}")
    (gcp / "ai-workload-profile.json").unlink()
    assert _cli(tree, "route", str(gcp))[1]["route"] == "no_ai"
    assert (gcp / "aws-design-ai.json").read_text() == "{}"


def test_convert_reports_rows_without_a_model_id(tree: Path, tmp_path: Path) -> None:
    legacy = _legacy_dir(tmp_path) / "ai-workload-profile.json"
    legacy.write_text(json.dumps(_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform"),
                                          {"service": "vertex_ai_generative", "model_id": ""}, "not a row"])))
    code, out = _cli(tree, "convert", str(legacy.parent))
    assert code == 0 and out["not_converted"] == [{"model": "", "reason": "invalid_model_id"},
                                                  {"model": None, "reason": "invalid_model_id"}]


@pytest.mark.parametrize("gcp_ai", [True, False], ids=["gcp-ai-constraints", "no-gcp-ai-constraints"])
def test_withdrawing_restores_the_answers_the_accept_replaced(gcp_ai, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    prefs["startup_constraints"] = {"startup_program_status": {"value": "has_credits", "chosen_by": "user", "prompt": "p",
                                                               "design_consequence": "c"}}
    if gcp_ai:
        prefs["ai_constraints"] = {"ai_priority": {"value": "quality", "chosen_by": "user"}}
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "design")[0] == 0
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    (gcp / "ai-workload-profile.json").unlink()
    _cli(tree, "route", str(gcp))
    assert json.loads((gcp / "preferences.json").read_text()) == prefs


def test_converting_again_removes_what_the_previous_handoff_copied(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True, profile=_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")]))
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    assert _cli(tree, "convert", str(gcp))[0] == 0
    assert not (gcp / "aws-design-ai.json").exists() and not (gcp / "estimation-ai.json").exists()
    assert json.loads((gcp / "preferences.json").read_text()) == prefs
    assert json.loads((gcp / "ai-handoff.json").read_text())["status"] == "converted"


def test_infra_only_is_honored_when_the_sibling_is_present(tree: Path, tmp_path: Path) -> None:
    run = _gcp_run(tmp_path, infra=True)
    code, out = _cli(tree, "route", str(run), "--infra-only")
    assert code == 0 and out["route"] == "defer" and out["reason"] == "user_chose_infra_only"
    assert json.loads((run / "ai-handoff.json").read_text())["reason"] == "user_chose_infra_only"
    ai_only = _gcp_run(tmp_path / "other", infra=False)
    assert _cli(tree, "route", str(ai_only), "--infra-only")[1]["route"] == "delegate"


def test_a_reassessment_that_changes_startup_keys_still_restores_the_host_answers(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    host_value = {"value": "has_credits", "chosen_by": "user", "prompt": "p", "design_consequence": "c"}
    prefs["startup_constraints"] = {"startup_program_status": host_value, "funding_stage": host_value}
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")[0] == 0
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    bma_prefs["startup_constraints"] = {"funding_stage": {**host_value, "value": "seed", "chosen_by": "default"}}
    (bma / "preferences.json").write_text(json.dumps(bma_prefs))
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")[0] == 0
    merged = json.loads((gcp / "preferences.json").read_text())["startup_constraints"]
    assert merged == {"startup_program_status": host_value, "funding_stage": bma_prefs["startup_constraints"]["funding_stage"]}
    (gcp / "ai-workload-profile.json").unlink()
    _cli(tree, "route", str(gcp))
    assert json.loads((gcp / "preferences.json").read_text()) == prefs


def test_stale_host_answers_name_the_command_that_clears_them(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 1 and out["error"] == "host_answers_stale" and "host-answers" in out["detail"]


def test_new_host_answers_after_an_estimate_accept_let_clarify_be_accepted_again(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (gcp / "preferences.json").write_text(json.dumps({**json.loads((gcp / "preferences.json").read_text()),
                                                      "design_constraints": prefs["design_constraints"]}))
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[1]["error"] == "host_answers_stale"
    assert _open(tree, gcp, bma, "clarify", convert=False)[0] == 0
    assert not (gcp / "aws-design-ai.json").exists() and not (gcp / "estimation-ai.json").exists()
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    bma_prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (bma / "preferences.json").write_text(json.dumps(bma_prefs))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0, out
    assert json.loads((gcp / "ai-handoff.json").read_text())["through"] == "clarify"


def test_repeating_unchanged_host_answers_keeps_the_accepted_design(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "design")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "design")[0] == 0
    assert _open(tree, gcp, bma, "estimate", convert=False)[0] == 0
    assert (gcp / "aws-design-ai.json").exists()
    assert json.loads((gcp / "ai-handoff.json").read_text())["through"] == "design"


@pytest.mark.parametrize("field", [{"artifacts": ["aws-design-ai.json"]}, {"through": None}, {"through": "feedback"},
                                   {"usage_copies": ["openai-usage-profile.json"]}, {"pending_artifacts": "x"},
                                   {"pending_artifacts": {"aws-design-ai.json": 1}}],
                         ids=["artifacts-list", "through-null", "through-unknown", "usage-copies-list", "pending-string",
                              "pending-hash-not-string"])
def test_a_handoff_record_with_malformed_fields_is_a_named_error(field, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _converted(gcp, bma)
    record = json.loads((gcp / "ai-handoff.json").read_text()) | {"status": "in_progress"} | field
    (gcp / "ai-handoff.json").write_text(json.dumps(record))
    for command in (("host-answers", str(gcp), str(bma), "--stop-after", "clarify"), ("accept", str(gcp), str(bma), "--through", "clarify")):
        code, out = _cli(tree, *command)
        assert code == 1 and out["error"] == "handoff_unreadable"
    (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([_model("gemini-2.5-pro", "vertex_ai_generative", "code")])))
    assert _cli(tree, "route", str(gcp))[1]["route"] == "delegate"
    assert not (gcp / "ai-handoff.json").exists()


@pytest.mark.parametrize("change", [
    lambda p: p.update(design_constraints=["target_region"]),
    lambda p: p.update(metadata="full"),
    lambda p: p.update(startup_constraints=["credits"]),
    lambda p: p["metadata"].update(ai_preferences_source={"startup_keys": "credits"}),
    lambda p: p["metadata"].update(ai_preferences_source=[]),
], ids=["design-list", "metadata-string", "startup-list", "startup-keys-string", "source-list"])
@pytest.mark.parametrize("command", ["host-answers", "route"])
def test_gcp_preferences_with_a_wrong_field_type_get_a_named_error(change, command, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    bma = _bma_run(tmp_path)
    prefs = _gcp_prefs(gcp)
    change(prefs)
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    if command == "host-answers":
        code, out = _open(tree, gcp, bma, "estimate")
    else:
        (gcp / "ai-workload-profile.json").unlink()
        code, out = _cli(tree, "route", str(gcp))
    assert code == 1 and out["error"] == "preferences_unreadable", out


@pytest.mark.parametrize("infra_before", [True, False])
def test_a_change_in_whether_infrastructure_moves_reopens_the_handoff(infra_before, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=infra_before)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    assert _open(tree, gcp, bma, "estimate")[0] == 0
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    inventory = gcp / "gcp-resource-inventory.json"
    if infra_before:
        inventory.unlink()
    else:
        inventory.write_text(json.dumps({"resources": [{"type": "google_cloud_run_v2_service"}]}))
    for args in (("host-answers", str(gcp), str(bma), "--stop-after", "estimate"), ("accept", str(gcp), str(bma), "--through", "estimate")):
        code, out = _cli(tree, *args)
        assert code == 1 and out["error"] == "infrastructure_changed", out
    assert _cli(tree, "route", str(gcp))[1]["route"] == "delegate"
    assert not (gcp / "ai-handoff.json").exists() and not (gcp / "aws-design-ai.json").exists()


@pytest.mark.parametrize(("name", "error"), [("gcp-resource-inventory.json", "inventory_unreadable"),
                                             ("billing-profile.json", "billing_unreadable")])
def test_an_unreadable_discovery_file_gets_a_plain_error_code(name, error, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    (gcp / name).write_text("{not json")
    code, out = _cli(tree, "route", str(gcp))
    assert code == 1 and out["error"] == error, out


def test_accept_names_an_assessment_file_removed_after_readiness(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    readiness = tree / "bedrock-migration-assessment" / "scripts" / "readiness.py"
    readiness.write_text(readiness.read_text().replace('if __name__ == "__main__":', (
        "import atexit as _atexit\n"
        "if 'estimate' in sys.argv:\n"
        "    _atexit.register(lambda: (Path(sys.argv[1]) / 'estimation-ai.json').unlink(missing_ok=True))\n"
        'if __name__ == "__main__":'), 1))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 1 and out["error"] == "bma_tampered", out
    assert not (gcp / "aws-design-ai.json").exists()


# --------------------------------------------------------------------------- Generate and usage profiles

def _generated_bma_run(tmp_path: Path) -> Path:
    run = tmp_path / ".migration" / "bma-1116-1900"
    shutil.copytree(FIXTURES / "bma-generate-same-model", run)
    status = {"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-11-19T21:00:00Z", "initiated_by": "GCP_TO_AWS",
              "current_phase": "complete", "run_mode": "decide_and_execute",
              "phases": dict.fromkeys(("discover", "clarify", "design", "estimate", "generate"), "completed")}
    (run / ".phase-status.json").write_text(json.dumps(status))
    return run


def _listed(bma: Path) -> list[str]:
    return sorted(str(p.relative_to(bma)) for p in (bma / "ai-migration").rglob("*") if p.is_file())


def test_accept_generate_copies_the_plan_and_every_listed_file(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    code, out = _open(tree, gcp, bma, "generate")
    assert code == 0 and json.loads((bma / "host-answers.json").read_text())["stop_after"] == "generate"
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")
    assert code == 0, out
    for rel in ["aws-design-ai.json", "estimation-ai.json", "generation-ai.json", *_listed(bma)]:
        assert (gcp / rel).read_bytes() == (bma / rel).read_bytes(), rel
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record["status"] == "assessment_completed" and record["through"] == "generate"
    assert record["artifacts"] == {rel: _sha(bma / rel) for rel in
                                   ["preferences.json", "aws-design-ai.json", "estimation-ai.json", "generation-ai.json", *_listed(bma)]}


def test_withdrawing_a_generate_accept_keeps_files_the_user_changed_or_added(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    _open(tree, gcp, bma, "generate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")[0] == 0
    (gcp / "ai-migration" / "README.md").write_text("my notes\n")
    (gcp / "ai-migration" / "comparison_results.json").write_text("{}\n")
    (gcp / "ai-workload-profile.json").unlink()
    assert _cli(tree, "route", str(gcp))[1]["route"] == "no_ai"
    left = sorted(str(p.relative_to(gcp)) for p in (gcp / "ai-migration").rglob("*") if p.is_file())
    assert left == ["ai-migration/README.md", "ai-migration/comparison_results.json"]
    assert not (gcp / "generation-ai.json").exists() and not (gcp / "ai-migration" / "routes").exists()


def _readiness_reports_extra(base: Path, rel: str) -> None:
    path = base / "scripts" / "readiness.py"
    path.write_text(path.read_text().replace('if __name__ == "__main__":', (
        "_real_check = check\n"
        "def check(run_dir, through):\n"
        "    out = _real_check(run_dir, through)\n"
        "    if through == 'generate':\n"
        f"        out['artifacts'][{rel!r}] = {{'path': 'x', 'sha256': hashlib.sha256((run_dir / 'escape.txt').read_bytes()).hexdigest()}}\n"
        "    return out\n"
        'if __name__ == "__main__":'), 1))


@pytest.mark.parametrize("rel", ["ai-migration/../escape.txt", "escape.txt", "ai-migration//escape.txt"])
def test_accept_generate_refuses_a_path_outside_ai_migration(rel, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    (bma / "escape.txt").write_text("x")
    _readiness_reports_extra(tree / "bedrock-migration-assessment", rel)
    _open(tree, gcp, bma, "generate")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")
    assert code == 1 and out["error"] == "bma_tampered" and "ai-migration/" in out["detail"], out
    assert not (gcp / "escape.txt").exists() and not (gcp.parent / "escape.txt").exists()
    assert not (gcp / "generation-ai.json").exists()


def test_a_region_change_after_a_generate_accept_reopens_clarify(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _generated_bma_run(tmp_path)
    _open(tree, gcp, bma, "generate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")[0] == 0
    prefs = json.loads((gcp / "preferences.json").read_text())
    prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (gcp / "preferences.json").write_text(json.dumps(prefs))
    assert _open(tree, gcp, bma, "clarify", convert=False)[0] == 0
    assert not (gcp / "generation-ai.json").exists() and not (gcp / "ai-migration").exists()
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert (code, out["error"], out["reason"]) == (1, "assessment_not_ready", "host_answers_mismatch"), out
    status = json.loads((bma / ".phase-status.json").read_text())
    assert status["phases"]["generate"] == "completed"
    assert json.loads((bma / "host-answers.json").read_text())["stop_after"] == "clarify"
    # The assessment's Step 0 line (e) Change answers write, then its Clarify keeps the host's region.
    status["phases"].update(clarify="completed", design="pending", estimate="pending", generate="pending")
    (bma / ".phase-status.json").write_text(json.dumps(status))
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    bma_prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (bma / "preferences.json").write_text(json.dumps(bma_prefs))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0, out
    assert json.loads((gcp / "ai-handoff.json").read_text())["through"] == "clarify"


def test_accept_never_moves_back_from_generate(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    _open(tree, gcp, bma, "generate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")[0] == 0
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 1 and out["error"] == "accept_regressed"


def test_accept_copies_the_assessments_usage_profiles_back(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "clarify")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0 and out["usage_profiles"] == ["openai-usage-profile.json"]
    assert (gcp / "openai-usage-profile.json").read_bytes() == (bma / "openai-usage-profile.json").read_bytes()
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record["usage_copies"] == {"openai-usage-profile.json": _sha(bma / "openai-usage-profile.json")}
    assert "openai-usage-profile.json" not in record["artifacts"]
    (gcp / "ai-workload-profile.json").unlink()
    _cli(tree, "route", str(gcp))
    assert not (gcp / "openai-usage-profile.json").exists()


def test_accept_keeps_a_usage_profile_gcp_discover_captured(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    (gcp / "openai-usage-profile.json").write_text('{"metadata": {"source": "gcp"}}\n')
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "clarify")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0 and out["usage_profiles"] == []
    assert json.loads((gcp / "openai-usage-profile.json").read_text()) == {"metadata": {"source": "gcp"}}
    (gcp / "ai-workload-profile.json").unlink()
    _cli(tree, "route", str(gcp))
    assert (gcp / "openai-usage-profile.json").exists()


def test_accept_generate_never_writes_through_a_symlinked_ai_migration(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (gcp / "ai-migration").symlink_to(outside, target_is_directory=True)
    _open(tree, gcp, bma, "generate")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")
    assert code == 1 and out["error"] == "unsafe_destination", out
    assert not any(outside.iterdir()) and not (gcp / "generation-ai.json").exists()


def test_accept_generate_never_overwrites_a_generated_file_the_user_edited(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    _open(tree, gcp, bma, "generate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")[0] == 0
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")[0] == 0
    (gcp / "ai-migration" / "README.md").write_text("my notes\n")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")
    assert code == 1 and out["error"] == "destination_changed" and "ai-migration/README.md" in out["detail"], out
    assert (gcp / "ai-migration" / "README.md").read_text() == "my notes\n"
    (gcp / "ai-migration" / "README.md").unlink()
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")[0] == 0


# --------------------------------------------------------------------------- interrupted writes and unsafe destinations

def _load_module(tree: Path):
    spec = importlib.util.spec_from_file_location("gcp_bma_handoff", tree / "gcp-to-aws" / "scripts" / SCRIPT.name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _failing_write(module, name: str):
    real = module._write_bytes

    def write(path, data):
        if path.name == name:
            raise OSError(28, "No space left on device", str(path))
        real(path, data)
    return write


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def _change_region(gcp: Path, prefs: dict) -> None:
    prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (gcp / "preferences.json").write_text(json.dumps({**json.loads((gcp / "preferences.json").read_text()),
                                                      "design_constraints": prefs["design_constraints"]}))


def test_an_accept_interrupted_between_copies_can_still_be_withdrawn(tree: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    module = _load_module(tree)
    real_replace = module.os.replace

    def replace(src, dst):
        if Path(dst).name == "estimation-ai.json":
            raise OSError(28, "No space left on device", str(dst))
        real_replace(src, dst)
    monkeypatch.setattr(module.os, "replace", replace)
    assert module.main(["accept", str(gcp), str(bma), "--through", "estimate"]) == 1
    monkeypatch.undo()
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "filesystem_error" and "estimation-ai.json" in out["detail"] and str(tmp_path) not in out["detail"]
    assert (gcp / "aws-design-ai.json").exists() and not list(gcp.glob(".estimation-ai.json.*"))
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert "through" not in record and set(record["pending_artifacts"]) == {
        "aws-design-ai.json", "estimation-ai.json", "openai-usage-profile.json"}
    (gcp / "ai-workload-profile.json").unlink()
    assert _cli(tree, "route", str(gcp))[1]["route"] == "no_ai"
    assert not (gcp / "aws-design-ai.json").exists() and json.loads((gcp / "preferences.json").read_text()) == prefs


def test_an_interrupted_accept_retried_through_an_earlier_phase_removes_the_later_copy(tree: Path, tmp_path: Path, monkeypatch,
                                                                                         capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    module = _load_module(tree)
    monkeypatch.setattr(module, "_write_bytes", _failing_write(module, "estimation-ai.json"))
    assert module.main(["accept", str(gcp), str(bma), "--through", "estimate"]) == 1
    capsys.readouterr()
    assert (gcp / "aws-design-ai.json").exists()
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0, out
    assert not (gcp / "aws-design-ai.json").exists()
    assert set(json.loads((gcp / "ai-handoff.json").read_text())["artifacts"]) == {"preferences.json"}


def test_an_interrupted_accept_finishes_when_run_again(tree: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    module = _load_module(tree)
    monkeypatch.setattr(module, "_write_bytes", _failing_write(module, "aws-design-ai.json"))
    assert module.main(["accept", str(gcp), str(bma), "--through", "estimate"]) == 1
    capsys.readouterr()
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 0, out
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record["status"] == "assessment_completed" and "pending_artifacts" not in record
    assert (gcp / "estimation-ai.json").read_bytes() == (bma / "estimation-ai.json").read_bytes()


def test_a_copy_the_user_edited_after_an_interrupted_accept_is_kept(tree: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    module = _load_module(tree)
    monkeypatch.setattr(module, "_write_bytes", _failing_write(module, "estimation-ai.json"))
    assert module.main(["accept", str(gcp), str(bma), "--through", "estimate"]) == 1
    capsys.readouterr()
    (gcp / "aws-design-ai.json").write_text('{"mine": true}\n')
    (gcp / "ai-workload-profile.json").unlink()
    assert _cli(tree, "route", str(gcp))[1]["route"] == "no_ai"
    assert (gcp / "aws-design-ai.json").read_text() == '{"mine": true}\n'


def test_new_host_answers_after_an_interrupted_clarify_accept_with_nothing_to_copy_restore_preferences(
        tree: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    (bma / "openai-usage-profile.json").unlink()
    _open(tree, gcp, bma, "clarify")
    module = _load_module(tree)
    real, writes = module._write_bytes, []

    def fail_second_record_write(path, data):
        writes.append(path.name)
        if path.name == "ai-handoff.json" and writes.count("ai-handoff.json") == 2:
            raise OSError(28, "No space left on device", str(path))
        real(path, data)
    monkeypatch.setattr(module, "_write_bytes", fail_second_record_write)
    assert module.main(["accept", str(gcp), str(bma), "--through", "clarify"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "filesystem_error"
    monkeypatch.undo()
    record = json.loads((gcp / "ai-handoff.json").read_text())
    assert record["pending_artifacts"] == {} and "through" not in record
    assert json.loads((gcp / "preferences.json").read_text()) != prefs
    _change_region(gcp, prefs)
    assert _open(tree, gcp, bma, "clarify", convert=False)[0] == 0
    assert json.loads((gcp / "preferences.json").read_text()) == prefs
    assert "pending_artifacts" not in json.loads((gcp / "ai-handoff.json").read_text())


def test_new_host_answers_interrupted_before_the_reset_record_is_saved_reopen_on_retry(tree: Path, tmp_path: Path, monkeypatch,
                                                                                         capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    _change_region(gcp, prefs)
    module = _load_module(tree)
    monkeypatch.setattr(module, "_write_bytes", _failing_write(module, "ai-handoff.json"))
    assert module.main(["host-answers", str(gcp), str(bma), "--stop-after", "clarify"]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "filesystem_error"
    monkeypatch.undo()
    assert _open(tree, gcp, bma, "clarify", convert=False)[0] == 0
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    bma_prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (bma / "preferences.json").write_text(json.dumps(bma_prefs))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")
    assert code == 0, out
    assert json.loads((gcp / "ai-handoff.json").read_text())["through"] == "clarify"


def test_a_retry_after_an_interrupted_accept_keeps_tracking_the_usage_profile_it_wrote(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "clarify")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "clarify")[0] == 0
    (bma / "openai-usage-profile.json").write_text('{"refreshed": true}\n')
    (gcp / "openai-usage-profile.json").write_text('{"refreshed": true}\n')
    record = json.loads((gcp / "ai-handoff.json").read_text())
    record["pending_artifacts"] = {"openai-usage-profile.json": _sha(bma / "openai-usage-profile.json")}
    (gcp / "ai-handoff.json").write_text(json.dumps(record))
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "design")
    assert code == 0 and out["usage_profiles"] == ["openai-usage-profile.json"], out
    (gcp / "ai-workload-profile.json").unlink()
    _cli(tree, "route", str(gcp))
    assert not (gcp / "openai-usage-profile.json").exists()


def test_a_file_system_error_is_named_json_without_the_full_path(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    (gcp / "ai-workload-profile.json").unlink()
    (gcp / "ai-workload-profile.json").mkdir()
    (gcp / "ai-handoff.json").write_text(json.dumps({"status": "converted"}))
    code, out = _cli(tree, "route", str(gcp))
    assert code == 1 and out["error"] == "filesystem_error", out
    assert "ai-workload-profile.json" in out["detail"] and str(tmp_path) not in out["detail"]


DESTINATIONS = [("convert", "gcp", "ai-workload-profile.neutral.json"), ("convert", "gcp", "ai-handoff.json"),
                ("convert", "gcp", "preferences.json"), ("host-answers", "gcp", "preferences.json"),
                ("host-answers", "gcp", "ai-handoff.json"), ("host-answers", "bma", "host-answers.json"),
                ("accept", "gcp", "ai-handoff.json"), ("accept", "gcp", "preferences.json"), ("accept", "gcp", "aws-design-ai.json"),
                ("accept", "gcp", "estimation-ai.json"), ("accept", "gcp", "generation-ai.json")]


@pytest.mark.parametrize("kind", ["symlink", "directory"])
@pytest.mark.parametrize(("command", "side", "name"), DESTINATIONS, ids=[f"{c}-{n}" for c, _, n in DESTINATIONS])
def test_no_command_writes_through_a_symlink_or_onto_a_non_regular_file(command, side, name, kind, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True, profile=_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")]))
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    if command == "host-answers":
        _converted(gcp, bma)
    elif command == "accept":
        assert _open(tree, gcp, bma, "estimate")[0] == 0
    path = (gcp if side == "gcp" else bma) / name
    outside = tmp_path / "outside.json"
    outside.write_bytes(path.read_bytes() if path.exists() else b"{}")
    path.unlink(missing_ok=True)
    path.symlink_to(outside) if kind == "symlink" else path.mkdir()
    before, outside_before = _snapshot(tmp_path / ".migration"), outside.read_bytes()
    args = {"convert": ("convert", str(gcp)), "host-answers": ("host-answers", str(gcp), str(bma), "--stop-after", "clarify"),
            "accept": ("accept", str(gcp), str(bma), "--through", "estimate")}[command]
    code, out = _cli(tree, *args)
    assert code == 1 and out["error"] == "unsafe_destination" and name in out["detail"], out
    assert outside.read_bytes() == outside_before and _snapshot(tmp_path / ".migration") == before
    assert path.is_symlink() if kind == "symlink" else path.is_dir()


@pytest.mark.parametrize("command", ["host-answers", "convert", "route"])
def test_a_reset_refuses_a_symlinked_preferences_file_before_removing_any_copy(command, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True, profile=_legacy([_model("gemini-2.5-flash", "vertex_ai_generative", "terraform")]))
    prefs = _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    if command == "host-answers":
        _change_region(gcp, prefs)
    elif command == "route":
        (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([_model("gemini-2.5-pro", "vertex_ai_generative", "terraform")])))
    outside = tmp_path / "outside.json"
    outside.write_bytes((gcp / "preferences.json").read_bytes())
    (gcp / "preferences.json").unlink()
    (gcp / "preferences.json").symlink_to(outside)
    before, outside_before = _snapshot(tmp_path / ".migration"), outside.read_bytes()
    args = {"host-answers": ("host-answers", str(gcp), str(bma), "--stop-after", "clarify"), "convert": ("convert", str(gcp)),
            "route": ("route", str(gcp))}[command]
    code, out = _cli(tree, *args)
    assert code == 1 and out["error"] == "unsafe_destination" and "preferences.json" in out["detail"], out
    assert _snapshot(tmp_path / ".migration") == before and outside.read_bytes() == outside_before


@pytest.mark.parametrize("blocker", ["ai-migration/README.md", "ai-migration/routes", "ai-migration"])
def test_accept_generate_refuses_a_blocked_listed_file_before_writing_anything(blocker, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _generated_bma_run(tmp_path)
    _open(tree, gcp, bma, "generate")
    if blocker.endswith(".md"):
        (gcp / blocker).mkdir(parents=True)
        (gcp / blocker / "notes.txt").write_text("mine\n")
    else:
        (gcp / blocker).parent.mkdir(parents=True, exist_ok=True)
        (gcp / blocker).write_text("mine\n")
    before = _snapshot(tmp_path / ".migration")
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "generate")
    assert code == 1 and out["error"] == "unsafe_destination" and blocker.split("/")[-1] in out["detail"], out
    assert _snapshot(tmp_path / ".migration") == before


class _FailingFile:
    def __init__(self, fh) -> None:
        self.fh = fh

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        self.fh.close()

    def write(self, data) -> None:
        raise OSError(27, "File too large")


@pytest.mark.parametrize("step", ["write", "replace"])
def test_a_failed_write_names_the_destination_file_and_leaves_no_temp_file(step, tree: Path, tmp_path: Path, monkeypatch, capsys) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    module = _load_module(tree)
    real_fdopen, real_replace = module.os.fdopen, module.os.replace

    target = [False]

    def fdopen(fd, *args):
        fh = real_fdopen(fd, *args)
        return _FailingFile(fh) if step == "write" and target[0] else fh

    def replace(src, dst):
        if Path(dst).name == "estimation-ai.json":
            raise OSError(28, "No space left on device", str(src), None, str(dst))
        real_replace(src, dst)
    real_mkstemp = module.tempfile.mkstemp

    def mkstemp(*args, **kwargs):
        target[0] = kwargs.get("prefix") == ".estimation-ai.json."
        return real_mkstemp(*args, **kwargs)
    monkeypatch.setattr(module.tempfile, "mkstemp", mkstemp)
    monkeypatch.setattr(module.os, "fdopen", fdopen)
    monkeypatch.setattr(module.os, "replace", replace if step == "replace" else real_replace)
    assert module.main(["accept", str(gcp), str(bma), "--through", "estimate"]) == 1
    monkeypatch.undo()
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "filesystem_error" and out["detail"].startswith("estimation-ai.json: "), out
    assert str(tmp_path) not in out["detail"] and not list(gcp.glob(".*.json.*"))


@pytest.mark.parametrize("profile_changes", [True, False])
@pytest.mark.parametrize("sibling", ["absent", "tampered"])
def test_a_stop_withdraws_copies_only_when_they_no_longer_match_the_profile(profile_changes, sibling, tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")[0] == 0
    if profile_changes:
        (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([_model("gemini-2.5-pro", "vertex_ai_generative", "code")])))
    if sibling == "absent":
        shutil.rmtree(tree / "bedrock-migration-assessment")
    else:
        _break_validator(tree / "bedrock-migration-assessment")
    code, out = _cli(tree, "route", str(gcp))
    assert code == 1 and out["route"] == "stop"
    for name in ("aws-design-ai.json", "estimation-ai.json", "preferences.json", "ai-handoff.json", "ai-workload-profile.neutral.json",
                 "openai-usage-profile.json"):
        assert (gcp / name).exists() is not profile_changes, name


def test_a_stop_without_a_handoff_writes_nothing(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=False)
    shutil.rmtree(tree / "bedrock-migration-assessment")
    before = _snapshot(gcp)
    code, out = _cli(tree, "route", str(gcp))
    assert code == 1 and out["reason"] == "bma_required"
    assert _snapshot(gcp) == before and sorted(p.name for p in gcp.iterdir()) == ["ai-workload-profile.json"]


# --------------------------------------------------------------------------- destination and staleness helpers

def test_check_destinations_accepts_a_regular_file_and_a_missing_path(tree: Path, tmp_path: Path) -> None:
    module = _load_module(tree)
    gcp = _gcp_run(tmp_path, infra=True)
    module._check_destinations(gcp / "ai-workload-profile.json", gcp / "ai-handoff.json")


@pytest.mark.parametrize("kind", ["symlink", "directory"])
def test_check_destinations_refuses_a_symlink_or_a_directory(kind, tree: Path, tmp_path: Path) -> None:
    module = _load_module(tree)
    gcp = _gcp_run(tmp_path, infra=True)
    target = gcp / "ai-handoff.json"
    if kind == "symlink":
        outside = tmp_path / "outside.json"
        outside.write_text("keep")
        target.symlink_to(outside)
    else:
        target.mkdir()
    with pytest.raises(module.HandoffError) as caught:
        module._check_destinations(gcp / "ai-workload-profile.json", target)
    assert caught.value.error == "unsafe_destination" and "ai-handoff.json" in caught.value.detail


def test_withdraw_if_stale_withdraws_a_handoff_for_another_profile(tree: Path, tmp_path: Path) -> None:
    module = _load_module(tree)
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "design")[0] == 0
    (gcp / "ai-workload-profile.json").write_text(json.dumps(_legacy([_model("gemini-2.5-pro", "vertex_ai_generative", "code")])))
    module._withdraw_if_stale(gcp, True)
    assert not (gcp / "ai-handoff.json").exists() and not (gcp / "aws-design-ai.json").exists()
    assert not (gcp / "ai-workload-profile.neutral.json").exists()


def test_withdraw_if_stale_keeps_a_matching_handoff_and_withdraws_when_infrastructure_changes(tree: Path, tmp_path: Path) -> None:
    module = _load_module(tree)
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    _open(tree, gcp, bma, "estimate")
    assert _cli(tree, "accept", str(gcp), str(bma), "--through", "design")[0] == 0
    before = _snapshot(gcp)
    module._withdraw_if_stale(gcp, True)
    assert _snapshot(gcp) == before
    module._withdraw_if_stale(gcp, False)
    assert not (gcp / "ai-handoff.json").exists() and not (gcp / "aws-design-ai.json").exists()


# --------------------------------------------------------------------------- access-offer (one-offer-per-run, PR 5 of #933)


def test_access_offer_records_the_offer_and_host_answers_preserves_it(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True)
    _gcp_prefs(gcp)
    bma = _bma_run(tmp_path)
    assert _open(tree, gcp, bma, "clarify")[0] == 0
    assert "access_offer" not in json.loads((bma / "host-answers.json").read_text())  # fresh handoff has not offered
    code, out = _cli(tree, "access-offer", str(bma))
    assert code == 0 and out["access_offer"] == {"offered": True, "started": False}
    assert json.loads((bma / "host-answers.json").read_text())["access_offer"] == {"offered": True, "started": False}
    # A later phase's host-answers keeps the recorded offer, so the assessment does not re-offer.
    assert _cli(tree, "host-answers", str(gcp), str(bma), "--stop-after", "estimate")[0] == 0
    assert json.loads((bma / "host-answers.json").read_text())["access_offer"] == {"offered": True, "started": False}
    # --started implies offered and is sticky across another record.
    code, out = _cli(tree, "access-offer", str(bma), "--started")
    assert code == 0 and out["access_offer"] == {"offered": True, "started": True}
    assert _cli(tree, "access-offer", str(bma))[1]["access_offer"] == {"offered": True, "started": True}


def test_access_offer_needs_an_open_handoff(tree: Path, tmp_path: Path) -> None:
    bma = _bma_run(tmp_path)  # no host-answers.json written
    code, out = _cli(tree, "access-offer", str(bma))
    assert code == 1 and out["error"] == "handoff_not_open"
