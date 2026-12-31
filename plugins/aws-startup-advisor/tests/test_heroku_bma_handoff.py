"""Tests for heroku-to-aws scripts/bma-handoff.py: the routes, handing over the neutral profile, host answers, and accepting a bedrock-migration-assessment run."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deep_payloads import DEEP_JSON, PRINT_DEEP_JSON  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
FIXTURES = PLUGIN_ROOT / "fixtures"
PROFILES = FIXTURES / "ai-workload-profiles"
SCRIPT = SKILLS / "heroku-to-aws" / "scripts" / "bma-handoff.py"
RUN_ID = "3e1f2a4b-6c7d-4e8f-9a0b-1c2d3e4f5a6b"
MEASURED = FIXTURES / "bma-estimate-measured"
BMA_FILES = ("ai-workload-profile.json", "preferences.json", "aws-design-ai.json", "estimation-ai.json", "openai-usage-profile.json")
GEMINI_API = {"schema_version": "1.0", "gateways": [], "ai_sources": [{
    "provider": "google", "source_service": "gemini_api", "model_families": ["gemini"], "model_evidence": "observed",
    "models": ["gemini-2.5-flash"], "model_observations": [{"normalized_model": "gemini-2.5-flash", "raw_model": "gemini-2.5-flash",
                                                            "model_family": "gemini",
                                                            "evidence": [{"provenance": "code", "confidence": "high"}]}]}]}
GCP_LEGACY = {"metadata": {}, "summary": {"ai_source": "gemini"}, "models": [{"model_id": "gemini-2.5-flash"}]}


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    """A plugin layout with heroku-to-aws's script beside a real copy of bedrock-migration-assessment."""
    root = tmp_path / "skills"
    (root / "heroku-to-aws" / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "heroku-to-aws" / "scripts" / SCRIPT.name)
    shutil.copytree(SKILLS / "bedrock-migration-assessment", root / "bedrock-migration-assessment",
                    ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _cli(tree: Path, *args: str, cwd: Path | None = None) -> tuple[int, dict]:
    script = tree / "heroku-to-aws" / "scripts" / SCRIPT.name
    out = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, cwd=cwd or tree, timeout=120)
    return out.returncode, json.loads(out.stdout)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _heroku_run(tmp_path: Path, profile: bytes | None = None) -> Path:
    run = tmp_path / ".migration" / "1201-1600"
    run.mkdir(parents=True)
    (run / "ai-workload-profile.json").write_bytes((MEASURED / "ai-workload-profile.json").read_bytes() if profile is None else profile)
    (run / "heroku-resource-inventory.json").write_text(json.dumps({"resources": [
        {"resource_id": "web", "resource_type": "dyno_formation", "heroku_app": "acme-api", "config": {}}]}))
    return run


def _heroku_prefs(run: Path, compliance=None, sources: dict | None = None, startup: str | None = "unknown") -> dict:
    prefs = {"migration_id": "1201-1600", "skill": "heroku-to-aws",
             "metadata": {"timestamp": "2026-12-01T16:00:00Z", "clarify_mode": "fast_path",
                          "inventory_clarifications": {"target_region": "space:virginia"}},
             "global": {"target_region": "us-east-1", "compliance": "none" if compliance is None else compliance,
                        "availability": "multi_az"},
             "design_constraints": {"compute_target": {"default": "elastic_beanstalk", "overrides": [], "chosen_by": "default"}},
             "sources": {"Q1": "extracted", "Q2": "user", "Q3": "user", "Q17": "user", **(sources or {})}}
    if startup is not None:
        prefs["global"]["startup_program_status"] = startup
    (run / "preferences.json").write_text(json.dumps(prefs))
    return prefs


def _bma_run(tmp_path: Path, phases: dict | None = None) -> Path:
    run = tmp_path / ".migration" / "bma-1201-1601"
    run.mkdir(parents=True)
    for name in BMA_FILES:
        shutil.copy(MEASURED / name, run / name)
    status = {"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-12-01T16:00:00Z", "initiated_by": "HEROKU_TO_AWS",
              "phases": phases or dict.fromkeys(("discover", "clarify", "design", "estimate"), "completed")}
    (run / ".phase-status.json").write_text(json.dumps(status))
    return run


def _generated_bma_run(tmp_path: Path) -> Path:
    run = tmp_path / ".migration" / "bma-1116-1900"  # the fixture's rendered setup script names this run
    shutil.copytree(FIXTURES / "bma-generate-same-model", run)
    status = {"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-12-01T16:00:00Z", "initiated_by": "HEROKU_TO_AWS",
              "current_phase": "complete", "run_mode": "decide_and_execute",
              "phases": dict.fromkeys(("discover", "clarify", "design", "estimate", "generate"), "completed")}
    (run / ".phase-status.json").write_text(json.dumps(status))
    return run


def _open(tree: Path, heroku: Path, bma: Path, stop_after: str) -> tuple[int, dict]:
    (heroku / "ai-workload-profile.json").write_bytes((bma / "ai-workload-profile.json").read_bytes())
    assert _cli(tree, "convert", str(heroku))[0] == 0
    return _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", stop_after)


def _accept(tree: Path, heroku: Path, bma: Path, through: str) -> tuple[int, dict]:
    return _cli(tree, "accept", str(heroku), str(bma), "--through", through)


def _break_validator(base: Path) -> None:
    (base / "scripts" / "validate-ai-profile.py").write_text('import json; print(json.dumps({"ok": True, "schema_version": "1.0"}))\n')


def _load_module(tree: Path):
    spec = importlib.util.spec_from_file_location("heroku_bma_handoff", tree / "heroku-to-aws" / "scripts" / SCRIPT.name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _snapshot(root: Path) -> dict[str, bytes]:
    return {str(p.relative_to(root)): p.read_bytes() for p in root.rglob("*") if p.is_file() and not p.is_symlink()}


def _accepted_estimate(tree: Path, tmp_path: Path) -> tuple[Path, Path, dict]:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 0, out
    return heroku, bma, prefs


# --------------------------------------------------------------------------- probe

def test_probe_finds_the_installed_sibling_from_the_users_project(tree: Path, tmp_path: Path) -> None:
    project = tmp_path / "project"
    project.mkdir()
    code, out = _cli(tree, "probe", cwd=project)
    assert code == 0 and out["status"] == "present"
    assert Path(out["bma_base"]).resolve() == (tree / "bedrock-migration-assessment").resolve()


def test_probe_reports_a_missing_sibling_as_absent(tree: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    code, out = _cli(tree, "probe")
    assert code == 1 and out["status"] == "absent"


@pytest.mark.parametrize("tamper", [
    lambda b: (b / "scripts" / "readiness.py").unlink(),
    lambda b: (b / "SKILL.md").write_text((b / "SKILL.md").read_text().replace("name: bedrock-migration-assessment", "name: other", 1)),
    _break_validator,
    lambda b: (b / "scripts" / "validate-ai-profile.py").write_text('import sys; sys.stdout.buffer.write(b"\\xff\\xfe{}")\n'),
    lambda b: (b / "scripts" / "validate-ai-profile.py").write_text(PRINT_DEEP_JSON),
], ids=["no-readiness", "renamed-skill", "validator-accepts-anything", "validator-prints-invalid-bytes", "validator-prints-deep-json"])
def test_probe_reports_a_changed_sibling_as_tampered(tamper, tree: Path) -> None:
    tamper(tree / "bedrock-migration-assessment")
    code, out = _cli(tree, "probe")
    assert code == 1 and out["status"] == "tampered" and out["detail"]


@pytest.mark.parametrize("failure", [subprocess.TimeoutExpired(cmd="x", timeout=1), OSError("cannot launch")], ids=["timeout", "launch-error"])
def test_a_sibling_that_hangs_or_cannot_start_is_tampered(failure, tree: Path, monkeypatch) -> None:
    module = _load_module(tree)

    def fail(*args, **kwargs):
        raise failure
    monkeypatch.setattr(module.subprocess, "run", fail)
    assert module.probe()["status"] == "tampered"


# --------------------------------------------------------------------------- route

def test_route_present_delegates(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "delegate" and not (run / "ai-handoff.json").exists()


def test_route_without_an_ai_profile_has_nothing_to_hand_off(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    (run / "ai-workload-profile.json").unlink()
    (run / "ai-handoff.json").write_text("{}")
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "no_ai" and not (run / "ai-handoff.json").exists()


def test_route_absent_defers_because_heroku_infrastructure_always_moves(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    run = _heroku_run(tmp_path)
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "defer" and out["reason"] == "bma_absent"
    assert "heroku-to-aws" in out["message"] and "azure" not in out["message"].lower()
    assert json.loads((run / "ai-handoff.json").read_text()) == {
        "profile_digest": "sha256:" + _sha(run / "ai-workload-profile.json"), "status": "deferred", "reason": "bma_absent"}


def test_route_tampered_stops_and_offers_the_infrastructure_only(tree: Path, tmp_path: Path) -> None:
    _break_validator(tree / "bedrock-migration-assessment")
    run = _heroku_run(tmp_path)
    code, out = _cli(tree, "route", str(run))
    assert code == 1 and out["route"] == "stop" and out["reason"] == "bma_tampered" and "infrastructure only" in out["message"]
    assert not (run / "ai-handoff.json").exists()
    code, out = _cli(tree, "route", str(run), "--infra-only")
    assert code == 0 and out["route"] == "defer" and out["reason"] == "user_chose_infra_only"
    assert _cli(tree, "route", str(run))[1]["reason"] == "user_chose_infra_only"


def test_an_infra_only_choice_made_while_the_sibling_is_absent_survives_its_install(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    saved = tmp_path / "saved-bma"
    shutil.move(str(tree / "bedrock-migration-assessment"), saved)
    assert _cli(tree, "route", str(run), "--infra-only")[1]["reason"] == "user_chose_infra_only"
    shutil.move(str(saved), tree / "bedrock-migration-assessment")
    assert _cli(tree, "route", str(run))[1]["reason"] == "user_chose_infra_only"


def test_infra_only_defers_when_the_sibling_is_present(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    code, out = _cli(tree, "route", str(run), "--infra-only")
    assert code == 0 and out["route"] == "defer" and out["reason"] == "user_chose_infra_only"
    assert json.loads((run / "ai-handoff.json").read_text())["status"] == "deferred"


def test_a_plain_route_keeps_the_users_deferral_until_they_bring_the_ai_back(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    assert _cli(tree, "route", str(run), "--infra-only")[1]["route"] == "defer"
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "defer" and out["reason"] == "user_chose_infra_only"
    assert json.loads((run / "ai-handoff.json").read_text())["status"] == "deferred"
    assert _cli(tree, "route", str(run), "--resume-ai")[1]["route"] == "delegate"
    assert not (run / "ai-handoff.json").exists()


def test_a_deferral_for_an_earlier_profile_does_not_carry_over(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    assert _cli(tree, "route", str(run), "--infra-only")[1]["route"] == "defer"
    (run / "ai-workload-profile.json").write_text(json.dumps(GEMINI_API))
    assert _cli(tree, "route", str(run))[1]["route"] == "delegate"
    assert not (run / "ai-handoff.json").exists()


def test_a_deferral_for_a_missing_sibling_clears_once_it_is_installed(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    saved = tmp_path / "saved-bma"
    shutil.move(str(tree / "bedrock-migration-assessment"), saved)
    assert _cli(tree, "route", str(run))[1]["reason"] == "bma_absent"
    shutil.move(str(saved), tree / "bedrock-migration-assessment")
    assert _cli(tree, "route", str(run))[1]["route"] == "delegate"
    assert not (run / "ai-handoff.json").exists()


@pytest.mark.parametrize("record", [b"[]", b'"converted"', b"{not json", b"\xff\xfe{}", DEEP_JSON],
                         ids=["list", "string", "not-json", "not-utf8", "too-deep"])
@pytest.mark.parametrize(("args", "want"), [((), "delegate"), (("--infra-only",), "defer")])
def test_rerouting_replaces_a_handoff_record_that_is_not_an_object(record, args, want, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    (run / "ai-handoff.json").write_bytes(record)
    code, out = _cli(tree, "route", str(run), *args)
    assert code == 0 and out["route"] == want, out
    assert not (run / "ai-handoff.json").exists() or json.loads((run / "ai-handoff.json").read_text())["status"] == "deferred"


# --------------------------------------------------------------------------- records an earlier version wrote

def _legacy_record(run: Path, status: str, digest: str | None = None) -> None:
    (run / "ai-handoff.json").write_text(json.dumps({
        "profile_digest": digest or "sha256:" + _sha(run / "ai-workload-profile.json"), "assessment_dir": "bma-1101-0900", "status": status}))
    (run / "ai-track.json").write_text(json.dumps({"status": "deferred_shared_ai_engine", "profile_path": "ai-workload-profile.json"}))


def test_a_skip_from_an_earlier_version_becomes_a_deferral(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    _legacy_record(run, "skipped")
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "defer" and out["reason"] == "user_chose_infra_only"
    assert json.loads((run / "ai-handoff.json").read_text()) == {
        "profile_digest": "sha256:" + _sha(run / "ai-workload-profile.json"), "status": "deferred", "reason": "user_chose_infra_only"}
    assert not (run / "ai-track.json").exists()


def test_a_skip_for_another_profile_does_not_carry_over(tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    _legacy_record(run, "skipped", digest="sha256:" + "0" * 64)
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "delegate"
    assert not (run / "ai-handoff.json").exists() and not (run / "ai-track.json").exists()


@pytest.mark.parametrize("status", ["in_progress", "assessment_completed"])
def test_a_standalone_assessment_from_an_earlier_version_is_withdrawn_and_left_on_disk(status, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    _legacy_record(run, status)
    old = tmp_path / ".migration" / "bma-1101-0900"
    old.mkdir()
    (old / "migration-report.html").write_text("<html>standalone</html>")
    code, out = _cli(tree, "route", str(run))
    assert code == 0 and out["route"] == "delegate"
    assert not (run / "ai-handoff.json").exists() and not (run / "ai-track.json").exists()
    assert (old / "migration-report.html").read_text() == "<html>standalone</html>"


@pytest.mark.parametrize("status", ["in_progress", "assessment_completed", "skipped"])
def test_host_answers_and_accept_refuse_a_record_from_an_earlier_version(status, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    _heroku_prefs(run)
    bma = _bma_run(tmp_path)
    _legacy_record(run, status)
    for command, flag, phase in (("host-answers", "--stop-after", "clarify"), ("accept", "--through", "clarify")):
        code, out = _cli(tree, command, str(run), str(bma), flag, phase)
        assert code == 1 and out["error"] == "handoff_not_open" and "route" in out["detail"], out
    assert not (bma / "host-answers.json").exists()


# --------------------------------------------------------------------------- convert

@pytest.mark.parametrize("source", [
    MEASURED / "ai-workload-profile.json",
    PROFILES / "ai-only-multi-direct" / "ai-workload-profile.json",
    PROFILES / "openrouter-multi-upstream" / "ai-workload-profile.json",
    PROFILES / "openrouter-unresolved" / "ai-workload-profile.json",
    FIXTURES / "bma-scan-openrouter-gemini" / "ai-workload-profile.json",
    None,
], ids=["openai-and-anthropic", "anthropic-and-vertex", "openrouter-multi-upstream", "openrouter-unresolved", "openrouter-and-gemini-1.1",
        "gemini-api"])
def test_convert_hands_over_every_provider_byte_for_byte(source, tree: Path, tmp_path: Path) -> None:
    raw = json.dumps(GEMINI_API).encode() if source is None else source.read_bytes()
    run = _heroku_run(tmp_path, raw)
    code, out = _cli(tree, "convert", str(run))
    assert code == 0, out
    neutral = run / "ai-workload-profile.neutral.json"
    assert neutral.read_bytes() == raw
    profile = json.loads(raw)
    assert out["sources"] == sorted(f"{s['provider']}/{s['source_service']}" for s in profile["ai_sources"])
    assert out["gateways"] == sorted(g["product"] for g in profile["gateways"])
    assert json.loads((run / "ai-handoff.json").read_text()) == {
        "profile_digest": "sha256:" + _sha(run / "ai-workload-profile.json"), "status": "converted", "artifacts": {},
        "assessment_profile_digest": "sha256:" + _sha(neutral), "infrastructure_moves": True}


@pytest.mark.parametrize("raw", [b"{not json", b"\xff\xfe{}", DEEP_JSON], ids=["not-json", "not-utf8", "too-deep"])
@pytest.mark.parametrize("command", ["route", "convert"])
def test_an_unreadable_profile_gets_a_named_error(raw, command, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path, raw)
    code, out = _cli(tree, command, str(run))
    assert code == 1 and out["error"] == "profile_unreadable" and "Discover" in out["detail"], out
    assert not (run / "ai-workload-profile.neutral.json").exists()


@pytest.mark.parametrize("target", ["file", "dangling", "directory"])
@pytest.mark.parametrize("command", ["route", "convert"])
def test_a_profile_that_is_a_symlink_or_not_a_file_is_never_read(target, command, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    (run / "ai-workload-profile.json").unlink()
    outside = tmp_path / "outside.json"
    if target == "file":
        outside.write_bytes((MEASURED / "ai-workload-profile.json").read_bytes())
    if target == "directory":
        (run / "ai-workload-profile.json").mkdir()
    else:
        (run / "ai-workload-profile.json").symlink_to(outside)
    code, out = _cli(tree, command, str(run))
    assert code == 1 and out["error"] == "profile_unreadable", out
    assert not (run / "ai-workload-profile.neutral.json").exists()


@pytest.mark.parametrize("profile", [GCP_LEGACY, {"schema_version": "1.0", "ai_sources": [], "gateways": []}, []],
                         ids=["legacy-shape", "no-sources", "array"])
def test_convert_refuses_a_profile_the_assessment_rejects(profile, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path, json.dumps(profile).encode())
    code, out = _cli(tree, "convert", str(run))
    assert code == 1 and out["error"] == "profile_invalid" and "Discover" in out["detail"], out
    assert not (run / "ai-workload-profile.neutral.json").exists() and not (run / "ai-handoff.json").exists()


@pytest.mark.parametrize(("sibling", "error"), [("absent", "bma_absent"), ("tampered", "bma_tampered")])
def test_convert_refuses_when_the_sibling_is_not_present(sibling, error, tree: Path, tmp_path: Path) -> None:
    if sibling == "absent":
        shutil.rmtree(tree / "bedrock-migration-assessment")
    else:
        _break_validator(tree / "bedrock-migration-assessment")
    run = _heroku_run(tmp_path)
    code, out = _cli(tree, "convert", str(run))
    assert code == 1 and out["error"] == error and not (run / "ai-handoff.json").exists()


@pytest.mark.parametrize("name", ["ai-workload-profile.neutral.json", "ai-handoff.json"])
def test_convert_never_writes_through_a_symlink(name, tree: Path, tmp_path: Path) -> None:
    run = _heroku_run(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("keep")
    (run / name).symlink_to(outside)
    code, out = _cli(tree, "convert", str(run))
    assert code == 1 and out["error"] == "unsafe_destination", out
    assert outside.read_text() == "keep" and (run / name).is_symlink()


@pytest.mark.parametrize("record", [b"{not json", b"[]"], ids=["damaged", "not-an-object"])
def test_convert_stops_on_ai_files_a_damaged_record_no_longer_lists(record, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku, startup=None)
    bma = _generated_bma_run(tmp_path)
    assert _open(tree, heroku, bma, "generate")[0] == 0
    assert _accept(tree, heroku, bma, "generate")[0] == 0
    (heroku / "ai-handoff.json").write_bytes(record)
    code, out = _cli(tree, "convert", str(heroku))
    assert code == 1 and out["error"] == "ai_files_unrecorded", out
    assert "ai-migration/setup_bedrock.sh" in out["files"] and "aws-design-ai.json" in out["files"]
    for rel in out["files"]:
        (heroku / rel).unlink()
    assert _cli(tree, "convert", str(heroku))[0] == 0


def test_converting_again_removes_what_the_previous_handoff_copied(tree: Path, tmp_path: Path) -> None:
    heroku, bma, prefs = _accepted_estimate(tree, tmp_path)
    assert _cli(tree, "convert", str(heroku))[0] == 0
    assert not (heroku / "aws-design-ai.json").exists() and not (heroku / "estimation-ai.json").exists()
    assert json.loads((heroku / "preferences.json").read_text()) == prefs
    assert json.loads((heroku / "ai-handoff.json").read_text())["status"] == "converted"


# --------------------------------------------------------------------------- host answers

def test_host_answers_pass_region_compliance_and_credits_in_the_assessment_shape(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    code, out = _open(tree, heroku, bma, "clarify")
    assert code == 0 and out["host_answers"] == ["compliance", "startup_program_status", "target_region"], out
    assert json.loads((bma / "host-answers.json").read_text()) == {
        "host_skill": "heroku-to-aws", "infrastructure_moves": True, "stop_after": "clarify",
        "design_constraints": {
            "target_region": {"value": "us-east-1", "chosen_by": "extracted", "source": "host:heroku-to-aws",
                              "prompt": "Detected by heroku-to-aws: us-east-1 (space:virginia)",
                              "design_consequence": "Bedrock resources deploy in us-east-1; model availability is checked for this region"},
            "compliance": {"value": ["none"], "chosen_by": "user", "source": "host:heroku-to-aws",
                           "prompt": "Do you have any compliance or regulatory requirements? (answered in heroku-to-aws Clarify)",
                           "design_consequence": "none gates Bedrock models, regions, and logging"}},
        "startup_constraints": {
            "startup_program_status": {"value": "unknown", "chosen_by": "user", "source": "host:heroku-to-aws",
                                       "prompt": "Have you applied for AWS Activate credits? (answered in heroku-to-aws Clarify)",
                                       "design_consequence": "unknown picks Generate's one-line Activate credits note"}}}
    record = json.loads((heroku / "ai-handoff.json").read_text())
    assert record["status"] == "in_progress" and record["assessment_dir"] == bma.name and record["infrastructure_moves"] is True


@pytest.mark.parametrize(("compliance", "source", "want"), [
    ("none", "user", {"value": ["none"], "chosen_by": "user"}),
    ("none", "default", {"value": ["none"], "chosen_by": "default"}),
    ("hipaa", "extracted", {"value": ["hipaa"], "chosen_by": "extracted"}),
    (["soc2", "pci"], "user", {"value": ["soc2", "pci"], "chosen_by": "user"}),
    ([], "user", {"value": ["none"], "chosen_by": "user"}),
], ids=["string", "defaulted-none", "extracted", "list", "empty-list"])
def test_each_heroku_compliance_answer_maps_to_one_host_answer(compliance, source, want, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku, compliance=compliance, sources={"Q2": source})
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "clarify")[0] == 0
    answer = json.loads((bma / "host-answers.json").read_text())["design_constraints"]["compliance"]
    assert {k: answer[k] for k in ("value", "chosen_by")} == want
    assert all(isinstance(answer[k], str) and answer[k].strip() for k in ("prompt", "design_consequence", "source"))
    assert "question_id" not in answer


@pytest.mark.parametrize(("source", "prompt"), [
    ("user", "Which AWS Region should this migration target? (answered in heroku-to-aws Clarify)"),
    ("extracted", "Detected by heroku-to-aws: eu-west-1 (space:virginia)"),
    ("default", "Which AWS Region should this migration target? (default applied)"),
])
def test_each_region_source_names_how_heroku_chose_it(source, prompt, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku, sources={"Q1": source})
    prefs["global"]["target_region"] = "eu-west-1"
    (heroku / "preferences.json").write_text(json.dumps(prefs))
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "clarify")[0] == 0
    answer = json.loads((bma / "host-answers.json").read_text())["design_constraints"]["target_region"]
    assert answer["chosen_by"] == source and answer["prompt"] == prompt and answer["value"] == "eu-west-1"


@pytest.mark.parametrize(("status", "source", "want"), [
    ("eligible_founders", "user", "user"), ("unknown", "default", "default"), (None, "default", None)],
    ids=["answered", "defaulted", "legacy-preferences-without-q17"])
def test_the_credits_answer_is_passed_only_when_heroku_clarify_recorded_it(status, source, want, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku, startup=status, sources={"Q17": source})
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "clarify")[0] == 0
    host = json.loads((bma / "host-answers.json").read_text())
    if want is None:
        assert "startup_constraints" not in host
    else:
        assert host["startup_constraints"]["startup_program_status"]["chosen_by"] == want


@pytest.mark.parametrize("change", [
    lambda p: p["global"].update(compliance=7),
    lambda p: p["global"].update(compliance=["hipaa", 3]),
    lambda p: p["global"].update(target_region=["us-east-1"]),
    lambda p: p["global"].update(startup_program_status="eligible_for_everything"),
    lambda p: p["sources"].update(Q1="guessed"),
    lambda p: p["sources"].pop("Q2"),
    lambda p: p.update(sources=[]),
    lambda p: p.update(global_="x", **{"global": "us-east-1"}),
    lambda p: p.update(metadata={"ai_preferences_source": {"startup_keys": "x"}}),
], ids=["compliance-number", "compliance-list-mixed", "region-list", "startup-unknown-value", "source-unknown", "source-missing",
        "sources-not-object", "global-not-object", "bad-ai-source"])
def test_heroku_preferences_with_a_wrong_field_get_a_named_error(change, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    (heroku / "ai-workload-profile.json").write_bytes((bma / "ai-workload-profile.json").read_bytes())
    assert _cli(tree, "convert", str(heroku))[0] == 0
    change(prefs)
    prefs.pop("global_", None)
    (heroku / "preferences.json").write_text(json.dumps(prefs))
    code, out = _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", "clarify")
    assert code == 1 and out["error"] == "preferences_unreadable" and "heroku-to-aws Clarify" in out["detail"], out
    assert not (bma / "host-answers.json").exists()


@pytest.mark.parametrize("raw", [b"{not json", b"\xff\xfe{}", DEEP_JSON], ids=["not-json", "not-utf8", "too-deep"])
def test_unreadable_heroku_preferences_get_a_named_error(raw, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    (heroku / "preferences.json").write_bytes(raw)
    code, out = _cli(tree, "convert", str(heroku))
    assert code == 1 and out["error"] == "preferences_unreadable" and "Clarify" in out["detail"], out
    assert (heroku / "preferences.json").read_bytes() == raw


def test_host_answers_need_heroku_preferences(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    bma = _bma_run(tmp_path)
    code, out = _open(tree, heroku, bma, "clarify")
    assert code == 1 and out["error"] == "preferences_missing" and "heroku-to-aws Clarify" in out["detail"]
    assert not (bma / "host-answers.json").exists()


def test_host_answers_need_a_converted_profile(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    code, out = _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", "clarify")
    assert code == 1 and out["error"] == "handoff_not_open"


def test_host_answers_refuse_a_run_that_assessed_another_profile(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path, json.dumps(GEMINI_API).encode())
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _cli(tree, "convert", str(heroku))[0] == 0
    code, out = _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", "clarify")
    assert code == 1 and out["error"] == "assessment_profile_mismatch"
    assert not (bma / "host-answers.json").exists()


@pytest.mark.parametrize("initiated_by", [None, "AZURE_TO_AWS"])
def test_host_answers_and_accept_refuse_a_run_this_skill_did_not_start(initiated_by, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    status = json.loads((bma / ".phase-status.json").read_text())
    status.pop("initiated_by")
    if initiated_by:
        status["initiated_by"] = initiated_by
    (bma / ".phase-status.json").write_text(json.dumps(status))
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == "handoff_mismatch" and not (heroku / "aws-design-ai.json").exists()


def test_host_answers_never_write_through_a_symlink(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    outside = tmp_path / "outside.json"
    outside.write_text("keep")
    (bma / "host-answers.json").symlink_to(outside)
    code, out = _open(tree, heroku, bma, "clarify")
    assert code == 1 and out["error"] == "unsafe_destination", out
    assert outside.read_text() == "keep"


# --------------------------------------------------------------------------- accept

def test_accept_clarify_merges_the_ai_answers_and_keeps_heroku_answers(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku)
    bma = _bma_run(tmp_path, {"discover": "completed", "clarify": "completed", "design": "pending", "estimate": "pending"})
    assert _open(tree, heroku, bma, "clarify")[0] == 0
    code, out = _accept(tree, heroku, bma, "clarify")
    assert code == 0, out
    merged = json.loads((heroku / "preferences.json").read_text())
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    assert merged["ai_constraints"] == bma_prefs["ai_constraints"]
    assert merged["startup_constraints"] == bma_prefs["startup_constraints"]
    assert {k: merged[k] for k in ("global", "design_constraints", "sources", "skill")} == \
        {k: prefs[k] for k in ("global", "design_constraints", "sources", "skill")}
    assert merged["metadata"]["ai_preferences_source"] == {"assessment_dir": bma.name, "sha256": _sha(bma / "preferences.json"),
                                                           "startup_keys": ["startup_program_status"], "startup_before": {},
                                                           "startup_absent": True}
    record = json.loads((heroku / "ai-handoff.json").read_text())
    assert record["status"] == "in_progress" and record["through"] == "clarify"
    assert not (heroku / "aws-design-ai.json").exists()


def test_accepting_phase_by_phase_never_reports_unchanged_answers_as_stale(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    for through in ("clarify", "design", "estimate", "estimate"):
        code, out = _accept(tree, heroku, bma, through)
        assert code == 0, (through, out)
    for name in ("aws-design-ai.json", "estimation-ai.json", "openai-usage-profile.json"):
        assert (heroku / name).read_bytes() == (bma / name).read_bytes(), name
    record = json.loads((heroku / "ai-handoff.json").read_text())
    assert record["status"] == "assessment_completed" and record["through"] == "estimate"


def _accepted_generate(tree: Path, tmp_path: Path) -> tuple[Path, Path, dict]:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku, startup=None)
    bma = _generated_bma_run(tmp_path)
    assert _open(tree, heroku, bma, "generate")[0] == 0
    code, out = _accept(tree, heroku, bma, "generate")
    assert code == 0, out
    return heroku, bma, prefs


@pytest.mark.parametrize(("accepted", "earlier"), [("estimate", "clarify"), ("estimate", "design"),
                                                   ("generate", "clarify"), ("generate", "design"), ("generate", "estimate")])
def test_rerunning_an_earlier_phase_rechecks_and_keeps_the_later_accept(accepted, earlier, tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = (_accepted_generate if accepted == "generate" else _accepted_estimate)(tree, tmp_path)
    before = _snapshot(heroku)
    code, out = _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", earlier)
    assert code == 0 and out["stop_after"] == accepted, out
    assert json.loads((bma / "host-answers.json").read_text())["stop_after"] == accepted
    code, out = _accept(tree, heroku, bma, earlier)
    assert code == 0 and out["through"] == accepted, out
    assert json.loads((heroku / "ai-handoff.json").read_text())["through"] == accepted
    assert {k: v for k, v in _snapshot(heroku).items() if k != "ai-handoff.json"} == \
        {k: v for k, v in before.items() if k != "ai-handoff.json"}


def test_rechecking_a_later_accept_still_fails_closed_when_the_assessment_changed(tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    (bma / "estimation-ai.json").write_text("{}")
    code, out = _accept(tree, heroku, bma, "design")
    assert code == 1 and out["error"] == "assessment_not_ready", out


def test_accept_stops_on_a_run_that_is_not_ready(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path, {"discover": "completed", "clarify": "completed", "design": "in_progress", "estimate": "pending"})
    assert _open(tree, heroku, bma, "design")[0] == 0
    code, out = _accept(tree, heroku, bma, "design")
    assert code == 1 and out["error"] == "assessment_not_ready" and out["reason"] == "phase_incomplete"
    assert not (heroku / "aws-design-ai.json").exists()


@pytest.mark.parametrize("output", ['import sys; sys.stdout.buffer.write(b"\\xff\\xfe{}")\n', 'print("ready")\n', PRINT_DEEP_JSON],
                         ids=["not-utf8", "not-json", "too-deep"])
def test_accept_fails_closed_when_readiness_prints_garbage(output, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    (tree / "bedrock-migration-assessment" / "scripts" / "readiness.py").write_text(output)
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == "bma_tampered"


@pytest.mark.parametrize("name", ["aws-design-ai.json", "estimation-ai.json", "preferences.json", "ai-handoff.json"])
def test_accept_never_writes_through_a_symlink(name, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    outside = tmp_path / "outside.json"
    shutil.copy(heroku / name, outside) if (heroku / name).exists() else outside.write_text("{}")
    before = outside.read_bytes()
    (heroku / name).unlink(missing_ok=True)
    (heroku / name).symlink_to(outside)
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == "unsafe_destination", out
    assert outside.read_bytes() == before


def test_accept_stops_when_discovery_changed_after_the_handoff(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    (heroku / "ai-workload-profile.json").write_text(json.dumps(GEMINI_API))
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == "profile_changed"


@pytest.mark.parametrize("change", [
    lambda g: g.update(target_region="eu-west-1"),
    lambda g: g.update(compliance="hipaa"),
    lambda g: g.update(startup_program_status="has_credits"),
], ids=["workshop-region", "compliance", "credits"])
def test_a_heroku_answer_changed_after_the_handoff_makes_accept_stale(change, tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    merged = json.loads((heroku / "preferences.json").read_text())
    change(merged["global"])
    (heroku / "preferences.json").write_text(json.dumps(merged))
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == "host_answers_stale" and "AI Clarify" in out["detail"], out


def test_new_host_answers_after_a_region_change_reopen_clarify(tree: Path, tmp_path: Path) -> None:
    heroku, bma, prefs = _accepted_estimate(tree, tmp_path)
    merged = json.loads((heroku / "preferences.json").read_text())
    merged["global"]["target_region"] = prefs["global"]["target_region"] = "eu-west-1"
    (heroku / "preferences.json").write_text(json.dumps(merged))
    assert _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", "clarify")[0] == 0
    assert json.loads((bma / "host-answers.json").read_text())["stop_after"] == "clarify"
    assert not (heroku / "aws-design-ai.json").exists() and not (heroku / "estimation-ai.json").exists()
    assert json.loads((heroku / "preferences.json").read_text()) == prefs
    code, out = _accept(tree, heroku, bma, "clarify")
    assert code == 1 and out["reason"] == "host_answers_mismatch", out
    bma_prefs = json.loads((bma / "preferences.json").read_text())
    bma_prefs["design_constraints"]["target_region"]["value"] = "eu-west-1"
    (bma / "preferences.json").write_text(json.dumps(bma_prefs))
    assert _accept(tree, heroku, bma, "clarify")[0] == 0


def test_repeating_unchanged_host_answers_keeps_the_accepted_design(tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    before = _snapshot(heroku)
    assert _cli(tree, "host-answers", str(heroku), str(bma), "--stop-after", "estimate")[0] == 0
    after = _snapshot(heroku)
    assert {k: v for k, v in after.items() if k != "ai-handoff.json"} == {k: v for k, v in before.items() if k != "ai-handoff.json"}


def test_accept_generate_copies_the_plan_and_every_listed_file(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku, startup=None)
    bma = _generated_bma_run(tmp_path)
    code, out = _open(tree, heroku, bma, "generate")
    assert code == 0, out
    code, out = _accept(tree, heroku, bma, "generate")
    assert code == 0, out
    listed = sorted(str(p.relative_to(bma)) for p in (bma / "ai-migration").rglob("*") if p.is_file())
    for rel in ["aws-design-ai.json", "estimation-ai.json", "generation-ai.json", *listed]:
        assert (heroku / rel).read_bytes() == (bma / rel).read_bytes(), rel
    assert (heroku / "ai-migration" / "setup_bedrock.sh").stat().st_mode & 0o777 == 0o755
    assert (heroku / "aws-design-ai.json").stat().st_mode & 0o777 == 0o644
    assert json.loads((heroku / "ai-handoff.json").read_text())["through"] == "generate"


@pytest.mark.parametrize("rel", ["ai-migration/README.md", "openai-usage-profile.json"])
def test_accept_refuses_an_assessment_file_that_is_a_symlink(rel, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku, startup=None)
    bma = _generated_bma_run(tmp_path)
    assert _open(tree, heroku, bma, "generate")[0] == 0
    outside = tmp_path / "secret.txt"
    outside.write_bytes((bma / rel).read_bytes())
    (bma / rel).unlink()
    (bma / rel).symlink_to(outside)
    code, out = _accept(tree, heroku, bma, "generate")
    assert code == 1 and out["error"] in ("bma_tampered", "assessment_not_ready"), out
    assert not (heroku / rel).exists() and not (heroku / "generation-ai.json").exists()


# --------------------------------------------------------------------------- withdrawing on every exit

@pytest.mark.parametrize("reroute", ["no_ai", "defer_absent", "infra_only", "delegate_new_profile", "stop_new_profile", "convert"])
def test_every_exit_withdraws_what_an_earlier_accept_copied_and_restores_preferences(reroute, tree: Path, tmp_path: Path) -> None:
    heroku, bma, prefs = _accepted_estimate(tree, tmp_path)
    assert (heroku / "aws-design-ai.json").exists() and (heroku / "openai-usage-profile.json").exists()
    args: tuple[str, ...] = ("route", str(heroku))
    if reroute == "no_ai":
        (heroku / "ai-workload-profile.json").unlink()
    elif reroute == "defer_absent":
        shutil.rmtree(tree / "bedrock-migration-assessment")
    elif reroute == "infra_only":
        args += ("--infra-only",)
    elif reroute == "delegate_new_profile":
        (heroku / "ai-workload-profile.json").write_text(json.dumps(GEMINI_API))
    elif reroute == "stop_new_profile":
        (heroku / "ai-workload-profile.json").write_text(json.dumps(GEMINI_API))
        _break_validator(tree / "bedrock-migration-assessment")
    else:
        args = ("convert", str(heroku))
    _cli(tree, *args)
    for name in ("aws-design-ai.json", "estimation-ai.json", "openai-usage-profile.json"):
        assert not (heroku / name).exists(), name
    assert json.loads((heroku / "preferences.json").read_text()) == prefs
    assert (heroku / "ai-workload-profile.neutral.json").exists() is (reroute == "convert")


def test_a_stop_keeps_copies_that_still_match_the_profile(tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    _break_validator(tree / "bedrock-migration-assessment")
    before = _snapshot(heroku)
    code, out = _cli(tree, "route", str(heroku))
    assert code == 1 and out["route"] == "stop"
    assert _snapshot(heroku) == before


def test_delegating_again_keeps_a_handoff_for_the_same_profile_and_names_the_run_to_resume(tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    before = _snapshot(heroku)
    out = _cli(tree, "route", str(heroku))[1]
    assert out["route"] == "delegate" and out["resume"] == bma.name
    assert _snapshot(heroku) == before


def test_a_converted_handoff_with_no_assessment_yet_names_nothing_to_resume(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    assert _cli(tree, "convert", str(heroku))[0] == 0
    out = _cli(tree, "route", str(heroku))[1]
    assert out["route"] == "delegate" and "resume" not in out


@pytest.mark.parametrize("name", ["aws-design-ai.json", "estimation-ai.json"])
def test_accept_never_overwrites_an_ai_artifact_the_user_edited(name, tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    (heroku / name).write_text('{"edited": true}')
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == "destination_changed" and name in out["detail"], out
    assert (heroku / name).read_text() == '{"edited": true}'
    (heroku / name).unlink()
    assert _accept(tree, heroku, bma, "estimate")[0] == 0


def test_accept_takes_a_stray_ai_artifact_no_accept_recorded_only_after_it_is_removed(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    (heroku / "aws-design-ai.json").write_text("{}")
    assert _accept(tree, heroku, bma, "design")[1]["error"] == "destination_changed"


@pytest.mark.parametrize("kind", ["stray-file", "symlink"])
def test_accept_never_replaces_a_usage_profile_no_accept_recorded(kind, tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    target = heroku / "openai-usage-profile.json"
    outside = tmp_path / "outside.json"
    outside.write_text('{"old": true}')
    target.symlink_to(outside) if kind == "symlink" else target.write_text('{"old": true}')
    code, out = _accept(tree, heroku, bma, "estimate")
    assert code == 1 and out["error"] == ("unsafe_destination" if kind == "symlink" else "destination_changed"), out
    assert outside.read_text() == '{"old": true}' and not (heroku / "aws-design-ai.json").exists()


def test_a_usage_profile_the_last_accept_wrote_is_refreshed(tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    profile = json.loads((bma / "openai-usage-profile.json").read_text())
    profile["refreshed"] = True
    (bma / "openai-usage-profile.json").write_text(json.dumps(profile))
    assert _accept(tree, heroku, bma, "estimate")[0] == 0
    assert json.loads((heroku / "openai-usage-profile.json").read_text())["refreshed"] is True


def test_withdrawing_keeps_an_ai_design_the_user_changed(tree: Path, tmp_path: Path) -> None:
    heroku, bma, _ = _accepted_estimate(tree, tmp_path)
    (heroku / "aws-design-ai.json").write_text("{}")
    assert _cli(tree, "route", str(heroku), "--infra-only")[0] == 0
    assert (heroku / "aws-design-ai.json").read_text() == "{}" and not (heroku / "estimation-ai.json").exists()


def test_withdrawing_restores_an_earlier_startup_answer_the_accept_replaced(tree: Path, tmp_path: Path) -> None:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku)
    prefs["startup_constraints"] = {"startup_program_status": {"value": "has_credits", "chosen_by": "user"}}
    prefs["ai_constraints"] = {"ai_priority": {"value": "cost", "chosen_by": "user"}}
    (heroku / "preferences.json").write_text(json.dumps(prefs))
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    assert _accept(tree, heroku, bma, "estimate")[0] == 0
    merged = json.loads((heroku / "preferences.json").read_text())
    assert merged["startup_constraints"]["startup_program_status"]["value"] == "unknown"
    assert _cli(tree, "route", str(heroku), "--infra-only")[0] == 0
    assert json.loads((heroku / "preferences.json").read_text()) == prefs


def _failing_replace(module, name: str):
    real = module.os.replace

    def replace(src, dst):
        if Path(dst).name == name:
            raise OSError(28, "No space left on device", str(src))
        real(src, dst)
    return replace


def test_an_accept_interrupted_between_copies_names_the_file_and_can_still_be_withdrawn(tree: Path, tmp_path: Path, monkeypatch,
                                                                                          capsys) -> None:
    heroku = _heroku_run(tmp_path)
    prefs = _heroku_prefs(heroku)
    bma = _bma_run(tmp_path)
    assert _open(tree, heroku, bma, "estimate")[0] == 0
    module = _load_module(tree)
    monkeypatch.setattr(module.os, "replace", _failing_replace(module, "estimation-ai.json"))
    assert module.main(["accept", str(heroku), str(bma), "--through", "estimate"]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["error"] == "filesystem_error" and out["detail"].startswith("estimation-ai.json: "), out
    assert str(tmp_path) not in out["detail"]
    assert not list(heroku.glob(".estimation-ai.json.*"))
    record = json.loads((heroku / "ai-handoff.json").read_text())
    assert "through" not in record and "estimation-ai.json" in record["pending_artifacts"]
    (heroku / "ai-workload-profile.json").unlink()
    assert _cli(tree, "route", str(heroku))[1]["route"] == "no_ai"
    assert not (heroku / "aws-design-ai.json").exists() and json.loads((heroku / "preferences.json").read_text()) == prefs


def test_a_real_write_error_names_the_destination_not_the_temp_file(tree: Path, tmp_path: Path, monkeypatch) -> None:
    module = _load_module(tree)
    target = tmp_path / "estimation-ai.json"

    def replace(src, dst):
        raise OSError(13, "Permission denied", str(src))
    monkeypatch.setattr(module.os, "replace", replace)
    with pytest.raises(OSError) as caught:
        module._write_bytes(target, b"{}")
    assert Path(caught.value.filename).name == "estimation-ai.json" and not list(tmp_path.glob(".estimation-ai.json.*"))
