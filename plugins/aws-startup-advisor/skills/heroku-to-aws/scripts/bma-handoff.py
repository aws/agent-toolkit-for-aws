#!/usr/bin/env python3
"""Hand heroku-to-aws's AI track to the sibling bedrock-migration-assessment skill: probe it, route, convert, pass host answers, accept its artifacts."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
BMA_BASE = HERE.parent.parent / "bedrock-migration-assessment"
HOST_SKILL = "heroku-to-aws"
INITIATED_BY = "HEROKU_TO_AWS"
INSTALL_HINT = ("Install the bedrock-migration-assessment skill from the same plugin as heroku-to-aws, "
                "then resume this migration.")
REQUIRED_FILES = (
    "SKILL.md",
    "scripts/validate-ai-profile.py",
    "scripts/readiness.py",
    "references/phases/discover/discover.md",
    "references/phases/discover/discover-app-code.md",
    "references/phases/clarify/clarify-ai-only.md",
    "references/phases/design/design-ai.md",
    "references/phases/estimate/estimate-ai.md",
    "references/phases/generate/generate-ai.md",
    "scripts/generate-ai.py",
)
# Fixed probe inputs: a minimal neutral profile the validator must accept and a legacy one it must reject.
GOOD_PROFILE = {"schema_version": "1.0", "gateways": [], "ai_sources": [{
    "provider": "openai", "source_service": "openai_api", "model_families": ["gpt"], "model_evidence": "observed",
    "models": ["gpt-4o"], "model_observations": [{"normalized_model": "gpt-4o", "raw_model": "gpt-4o", "model_family": "gpt",
                                                  "evidence": [{"provenance": "code", "confidence": "high"}]}]}]}
LEGACY_PROFILE = {"metadata": {}, "summary": {"ai_source": "openai"}, "models": []}
NEUTRAL_PROFILE = "ai-workload-profile.neutral.json"
LEGACY_TRACK = "ai-track.json"  # written by Discover before the combined handoff; nothing reads it now
PHASE_ORDER = ("clarify", "design", "estimate", "generate")
THROUGH_FILES = {"clarify": ("preferences.json",), "design": ("preferences.json", "aws-design-ai.json"),
                 "estimate": ("preferences.json", "aws-design-ai.json", "estimation-ai.json"),
                 "generate": ("preferences.json", "aws-design-ai.json", "estimation-ai.json", "generation-ai.json")}
AI_MIGRATION = "ai-migration"
USAGE_PROFILES = ("openai-usage-profile.json", "anthropic-usage-profile.json", "openrouter-usage-profile.json")
PREFS_OBJECTS = ("global", "metadata", "sources", "design_constraints", "startup_constraints", "ai_constraints")
SOURCES = ("user", "extracted", "default")  # clarify-assemble.md Schema Rules 1
STARTUP_STATUSES = ("has_credits", "eligible_founders", "eligible_portfolio", "unknown")  # clarify-assemble.md rule 12
# Heroku field -> (question id that records how it was answered, assessment section).
HOST_FIELDS = {"target_region": ("Q1", "design_constraints"), "compliance": ("Q2", "design_constraints"),
               "startup_program_status": ("Q17", "startup_constraints")}
# bedrock-migration-assessment schema-preferences.md constraint catalog: question text and design_consequence per host answer.
HOST_QUESTIONS = {"target_region": "Which AWS Region should this migration target?",
                  "compliance": "Do you have any compliance or regulatory requirements?",
                  "startup_program_status": "Have you applied for AWS Activate credits?"}
HOST_CONSEQUENCES = {"target_region": "Bedrock resources deploy in {}; model availability is checked for this region",
                     "compliance": "{} gates Bedrock models, regions, and logging",
                     "startup_program_status": "{} picks Generate's one-line Activate credits note"}
FIXES = {"profile_unreadable": "; run heroku-to-aws Discover again", "preferences_unreadable": "; run heroku-to-aws Clarify again",
         "handoff_unreadable": "; run route and convert again", "host_answers_unreadable": "; run host-answers again"}
RECORDED_COPIES = ("artifacts", "pending_artifacts", "usage_copies")  # pending_artifacts lists copies an accept is still writing
UNREADABLE = object()  # an ai-handoff.json that cannot be parsed; withdrawn like a non-object record


class HandoffError(Exception):
    def __init__(self, error: str, detail: str, **extra: Any) -> None:
        super().__init__(f"{error}: {detail}")
        self.error, self.detail, self.extra = error, detail, extra


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse(raw: bytes) -> Any:
    return json.loads(raw.decode("utf-8"))


def _read_json(path: Path, error: str) -> Any:
    try:
        return _parse(path.read_bytes())
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise HandoffError(error, f"{path.name}: {exc}{FIXES.get(error, '')}")


def _check_destinations(*paths: Path) -> None:
    for path in paths:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise HandoffError("unsafe_destination", f"{path.name} is a symbolic link or not a regular file; remove it and run the command again")


def _write_bytes(path: Path, data: bytes, mode: int | None = None) -> None:
    _check_destinations(path)
    tmp = None
    try:
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        if mode is not None:
            os.chmod(tmp, mode)
        os.replace(tmp, path)
    except OSError as exc:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
        raise OSError(exc.errno, exc.strerror or str(exc), str(path)) from exc
    except BaseException:
        if tmp:
            Path(tmp).unlink(missing_ok=True)
        raise


def _write_json(path: Path, doc: Any) -> None:
    _write_bytes(path, (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _run(script: str, *args: str) -> tuple[int, Any]:
    try:
        proc = subprocess.run([sys.executable, str(BMA_BASE / "scripts" / script), *args], capture_output=True, timeout=120)
        return proc.returncode, _parse(proc.stdout)
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return 1, None


def probe() -> dict:
    if not BMA_BASE.is_dir():
        return {"status": "absent", "bma_base": str(BMA_BASE), "detail": "bedrock-migration-assessment is not installed"}
    try:
        _check_sibling()
    except HandoffError as exc:
        return {"status": "tampered", "bma_base": str(BMA_BASE), "detail": exc.detail}
    return {"status": "present", "bma_base": str(BMA_BASE), "detail": "checks passed"}


def _check_sibling() -> None:
    missing = [f for f in REQUIRED_FILES if not (BMA_BASE / f).is_file()]
    if missing:
        raise HandoffError("bma_tampered", f"missing {', '.join(missing)}")
    try:
        front = (BMA_BASE / "SKILL.md").read_text(encoding="utf-8").split("---", 2)
    except (OSError, UnicodeDecodeError) as exc:
        raise HandoffError("bma_tampered", f"SKILL.md is unreadable: {exc}")
    if len(front) < 3 or not re.search(r"^name: bedrock-migration-assessment\s*$", front[1], re.M):
        raise HandoffError("bma_tampered", "SKILL.md does not name bedrock-migration-assessment")
    with tempfile.TemporaryDirectory() as tmp:
        good, legacy = Path(tmp) / "good.json", Path(tmp) / "legacy.json"
        good.write_text(json.dumps(GOOD_PROFILE))
        legacy.write_text(json.dumps(LEGACY_PROFILE))
        code, out = _run("validate-ai-profile.py", str(good))
        if code != 0 or not isinstance(out, dict) or out.get("ok") is not True or out.get("schema_version") != "1.0":
            raise HandoffError("bma_tampered", "validate-ai-profile.py rejected a valid neutral profile")
        code, out = _run("validate-ai-profile.py", str(legacy))
        if code == 0 or not isinstance(out, dict) or out.get("error") != "legacy_profile_rejected":
            raise HandoffError("bma_tampered", "validate-ai-profile.py did not reject a legacy profile")
        code, out = _run("readiness.py", str(Path(tmp) / "no-run"), "--through", "discover")
        if code == 0 or not isinstance(out, dict) or out.get("reason") != "run_not_found":
            raise HandoffError("bma_tampered", "readiness.py did not report run_not_found for a missing run")


def _require_present() -> None:
    result = probe()
    if result["status"] != "present":
        raise HandoffError("bma_tampered" if result["status"] == "tampered" else "bma_absent", result["detail"])


def _profile_bytes(heroku_dir: Path) -> bytes:
    path = heroku_dir / "ai-workload-profile.json"
    if path.is_symlink() or not path.is_file():
        raise HandoffError("profile_unreadable", f"{path.name} is a symbolic link or not a regular file{FIXES['profile_unreadable']}")
    try:
        raw = path.read_bytes()
        _parse(raw)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise HandoffError("profile_unreadable", f"{path.name}: {exc}{FIXES['profile_unreadable']}")
    return raw


def _profile_digest(heroku_dir: Path) -> str:
    return "sha256:" + _sha(_profile_bytes(heroku_dir))


def _copy_mode(source: Path) -> int:
    return 0o755 if source.stat().st_mode & 0o111 else 0o644


def _source(bma_dir: Path, rel: str) -> Path:
    if not _inside(bma_dir, rel) or not (bma_dir / rel).is_file():
        raise HandoffError("bma_tampered", f"{rel} in the assessment run is a symbolic link or not a regular file")
    return bma_dir / rel


def _generated_file(rel: Any) -> bool:
    parts = rel.split("/") if isinstance(rel, str) else []
    return len(parts) > 1 and parts[0] == AI_MIGRATION and all(p not in ("", ".", "..") and not {"\\", ":", "\0"} & set(p) for p in parts)


def _inside(heroku_dir: Path, rel: str) -> bool:
    path = heroku_dir
    for part in rel.split("/"):
        path = path / part
        if path.is_symlink():
            return False
    return True


def _remove_copies(heroku_dir: Path, copied: dict) -> None:
    for rel, sha in copied.items():
        if rel not in (*THROUGH_FILES["generate"][1:], *USAGE_PROFILES) and not _generated_file(rel):
            continue
        path = heroku_dir / rel
        if _inside(heroku_dir, rel) and path.is_file() and sha == _sha(path.read_bytes()):
            path.unlink()
    root = heroku_dir / AI_MIGRATION
    if root.is_dir() and not root.is_symlink():
        for folder in sorted((d for d in root.rglob("*") if d.is_dir() and not d.is_symlink()), key=lambda d: len(d.parts), reverse=True):
            if not any(folder.iterdir()):
                folder.rmdir()
        if not any(root.iterdir()):
            root.rmdir()


def _unrecorded_ai_files(heroku_dir: Path) -> list[str]:
    names = [n for n in (*THROUGH_FILES["generate"][1:], *USAGE_PROFILES) if (heroku_dir / n).exists() or (heroku_dir / n).is_symlink()]
    root = heroku_dir / AI_MIGRATION
    if root.is_symlink() or root.is_file():
        names.append(f"{AI_MIGRATION}/")
    elif root.is_dir():
        names += sorted(str(f.relative_to(heroku_dir)) for f in root.rglob("*") if not f.is_dir() or f.is_symlink())
    return names


def _held_record(path: Path) -> Any:
    try:
        return _read_json(path, "handoff_unreadable") if path.exists() else None
    except HandoffError:
        return UNREADABLE


def _heroku_prefs(path: Path) -> dict:
    prefs = _read_json(path, "preferences_unreadable")
    ok = isinstance(prefs, dict) and all(k not in prefs or isinstance(prefs[k], dict) for k in PREFS_OBJECTS)
    source = (prefs.get("metadata") or {}).get("ai_preferences_source") if ok else None
    if source is not None:
        keys = source.get("startup_keys", []) if isinstance(source, dict) else None
        ok = isinstance(keys, list) and all(isinstance(k, str) for k in keys) and isinstance(source.get("startup_before", {}), dict)
    if not ok:
        raise HandoffError("preferences_unreadable", f"{path.name} has a field of the wrong type; run heroku-to-aws Clarify again")
    return prefs


def _withdraw(heroku_dir: Path) -> None:
    record_path = heroku_dir / "ai-handoff.json"
    record = _held_record(record_path)
    for field in RECORDED_COPIES:
        copied = record.get(field) if isinstance(record, dict) else None
        _remove_copies(heroku_dir, copied if isinstance(copied, dict) else {})
    (heroku_dir / NEUTRAL_PROFILE).unlink(missing_ok=True)
    _restore_preferences(heroku_dir)
    record_path.unlink(missing_ok=True)


def _restore_preferences(heroku_dir: Path) -> None:
    prefs_path = heroku_dir / "preferences.json"
    prefs = _heroku_prefs(prefs_path) if prefs_path.exists() else None
    if not isinstance(prefs, dict) or "ai_preferences_source" not in (prefs.get("metadata") or {}):
        return
    source = prefs["metadata"].pop("ai_preferences_source")
    prefs.pop("ai_constraints", None)
    if isinstance(source, dict) and "ai_constraints_before" in source:
        prefs["ai_constraints"] = source["ai_constraints_before"]
    source = source if isinstance(source, dict) else {}
    startup = dict(prefs.get("startup_constraints") or {})
    for key in source.get("startup_keys", []):
        startup.pop(key, None)
    startup.update(source.get("startup_before", {}))
    prefs["startup_constraints"] = startup
    if source.get("startup_absent") and not startup:
        prefs.pop("startup_constraints")
    _write_json(prefs_path, prefs)


def _withdraw_if_stale(heroku_dir: Path) -> None:
    held = _held_record(heroku_dir / "ai-handoff.json")
    if held is not None and (not isinstance(held, dict) or held.get("status") == "deferred"
                             or held.get("profile_digest") != _profile_digest(heroku_dir)
                             or held.get("infrastructure_moves") is not True):
        _withdraw(heroku_dir)


def _deferred(heroku_dir: Path, reason: str) -> None:
    _withdraw(heroku_dir)
    _write_json(heroku_dir / "ai-handoff.json", {"profile_digest": _profile_digest(heroku_dir), "status": "deferred", "reason": reason})


def _earlier_skip(heroku_dir: Path) -> bool:
    """Retire a record an earlier version wrote (no infrastructure_moves); True when it was a skip of this same profile."""
    held = _held_record(heroku_dir / "ai-handoff.json")
    if not isinstance(held, dict) or "infrastructure_moves" in held or held.get("status") == "deferred":
        return False
    skipped = held.get("status") == "skipped" and held.get("profile_digest") == _profile_digest(heroku_dir)
    _check_destinations(heroku_dir / LEGACY_TRACK)
    (heroku_dir / LEGACY_TRACK).unlink(missing_ok=True)
    _withdraw(heroku_dir)
    return skipped


def _kept_deferral(heroku_dir: Path) -> bool:
    held = _held_record(heroku_dir / "ai-handoff.json")
    return isinstance(held, dict) and held.get("status") == "deferred" and held.get("reason") == "user_chose_infra_only" \
        and held.get("profile_digest") == _profile_digest(heroku_dir)


def route(heroku_dir: Path, infra_only: bool, resume_ai: bool = False) -> tuple[int, dict]:
    profile = heroku_dir / "ai-workload-profile.json"
    if not profile.exists() and not profile.is_symlink():
        _withdraw(heroku_dir)
        return 0, {"route": "no_ai", "message": "No AI workload was discovered; nothing to hand off."}
    _profile_bytes(heroku_dir)
    status = probe()["status"]
    if _earlier_skip(heroku_dir) or infra_only or (not resume_ai and _kept_deferral(heroku_dir)):
        _deferred(heroku_dir, "user_chose_infra_only")
        return 0, {"route": "defer", "reason": "user_chose_infra_only",
                   "message": "The AI workloads are deferred at your request; the infrastructure migration continues."}
    if status == "present":
        _withdraw_if_stale(heroku_dir)
        held = _held_record(heroku_dir / "ai-handoff.json")
        opened = held.get("assessment_dir") if isinstance(held, dict) and held.get("status") in ("in_progress", "assessment_completed") else None
        return 0, {"route": "delegate", "message": "AI Clarify, Design, Estimate, and Generate run in bedrock-migration-assessment."} | (
            {"resume": opened} if isinstance(opened, str) and opened else {})
    if status == "absent":
        _deferred(heroku_dir, "bma_absent")
        return 0, {"route": "defer", "reason": "bma_absent", "message": (
            "The AI workloads in these Heroku apps are deferred: bedrock-migration-assessment is not installed. "
            "The heroku-to-aws infrastructure migration continues without a Bedrock design. " + INSTALL_HINT)}
    _withdraw_if_stale(heroku_dir)
    return 1, {"route": "stop", "reason": "bma_tampered", "message": (
        "bedrock-migration-assessment is installed but failed its checks, so its results cannot be trusted. "
        "Reinstall it, or continue with the infrastructure only and defer the AI workloads.")}


def convert(heroku_dir: Path) -> dict:
    _require_present()
    out_path, record_path = heroku_dir / NEUTRAL_PROFILE, heroku_dir / "ai-handoff.json"
    _check_destinations(out_path, record_path)
    raw = _profile_bytes(heroku_dir)
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "profile.json"
        candidate.write_bytes(raw)
        code, out = _run("validate-ai-profile.py", str(candidate))
    if code != 0:
        reason = out.get("error") if isinstance(out, dict) else None
        raise HandoffError("profile_invalid", f"bedrock-migration-assessment's validator rejected ai-workload-profile.json ({reason}); "
                           "run heroku-to-aws Discover again")
    profile = _parse(raw)
    if not profile["ai_sources"] and not profile["gateways"]:
        raise HandoffError("profile_invalid", "ai-workload-profile.json names no AI source or gateway; run heroku-to-aws Discover again")
    _withdraw(heroku_dir)
    left = _unrecorded_ai_files(heroku_dir)
    if left:
        raise HandoffError("ai_files_unrecorded", f"{', '.join(left)} came from no open handoff; follow AI files no handoff recorded, "
                           "then run convert again", files=left)
    _write_bytes(out_path, raw)
    _write_json(record_path, {"profile_digest": "sha256:" + _sha(raw), "status": "converted",
                              "assessment_profile_digest": "sha256:" + _sha(raw), "artifacts": {}, "infrastructure_moves": True})
    return {"ok": True, "out": str(out_path),
            "sources": sorted(f"{s['provider']}/{s['source_service']}" for s in profile["ai_sources"]),
            "gateways": sorted(g["product"] for g in profile["gateways"])}


def _answer_value(field: str, value: Any) -> Any:
    if field == "compliance":
        if isinstance(value, str) and value:
            return [value]
        if isinstance(value, list) and all(isinstance(v, str) and v for v in value):
            return value or ["none"]
        return None
    if field == "startup_program_status":
        return value if value in STARTUP_STATUSES else None
    return value if isinstance(value, str) and value else None


def _host_constraints(heroku_dir: Path) -> tuple[dict, dict]:
    prefs_path = heroku_dir / "preferences.json"
    if not prefs_path.exists():
        raise HandoffError("preferences_missing", "this run has no preferences.json; run heroku-to-aws Clarify first")
    prefs = _heroku_prefs(prefs_path)
    given, sources = prefs.get("global") or {}, prefs.get("sources") or {}
    signal = (prefs.get("metadata") or {}).get("inventory_clarifications")
    signal = signal.get("target_region") if isinstance(signal, dict) else None
    out: dict[str, dict] = {"design_constraints": {}, "startup_constraints": {}}
    for field, (question, section) in HOST_FIELDS.items():
        if field not in given:
            continue
        value, chosen_by = _answer_value(field, given[field]), sources.get(question)
        if value is None or chosen_by not in SOURCES:
            raise HandoffError("preferences_unreadable", f"preferences.json global.{field} or sources.{question} is not a value "
                               "heroku-to-aws Clarify writes; run heroku-to-aws Clarify again")
        shown = value if isinstance(value, str) else ", ".join(value)
        detail = f" ({signal})" if field == "target_region" and isinstance(signal, str) and signal.strip() else ""
        prompt = {"extracted": f"Detected by {HOST_SKILL}: {shown}{detail}",
                  "user": f"{HOST_QUESTIONS[field]} (answered in {HOST_SKILL} Clarify)",
                  "default": f"{HOST_QUESTIONS[field]} (default applied)"}[chosen_by]
        out[section][field] = {"value": value, "chosen_by": chosen_by, "prompt": prompt,
                               "design_consequence": HOST_CONSEQUENCES[field].format(shown), "source": f"host:{HOST_SKILL}"}
    return out["design_constraints"], out["startup_constraints"]


def _open_record(heroku_dir: Path, bma_dir: Path) -> dict:
    record_path = heroku_dir / "ai-handoff.json"
    record = _read_json(record_path, "handoff_unreadable") if record_path.exists() else None
    if not isinstance(record, dict) or record.get("status") not in ("converted", "in_progress", "assessment_completed"):
        raise HandoffError("handoff_not_open", "no open AI handoff; run route and convert first")
    if "infrastructure_moves" not in record:
        raise HandoffError("handoff_not_open", "ai-handoff.json was written by an earlier version of heroku-to-aws; run route, then convert")
    copies = [record.get(f, {}) for f in RECORDED_COPIES]
    if (not all(isinstance(c, dict) and all(isinstance(v, str) for v in c.values()) for c in copies)
            or record.get("through", "clarify") not in PHASE_ORDER or record["infrastructure_moves"] is not True):
        raise HandoffError("handoff_unreadable", "ai-handoff.json has a malformed artifacts, usage_copies, through or "
                           "infrastructure_moves field; run route and convert again")
    if record.get("profile_digest") != _profile_digest(heroku_dir):
        raise HandoffError("profile_changed", "ai-workload-profile.json changed after convert; run route and convert again "
                           "and start a new assessment run")
    if record.get("assessment_dir") not in (None, bma_dir.name):
        raise HandoffError("handoff_mismatch", f"the open handoff names {record.get('assessment_dir')!r}, not {bma_dir.name!r}")
    return record


def _ready(bma_dir: Path, through: str) -> dict:
    code, ready = _run("readiness.py", str(bma_dir), "--through", through)
    if code != 0 or not isinstance(ready, dict) or ready.get("ready") is not True:
        if isinstance(ready, dict) and ready.get("ready") is False:
            raise HandoffError("assessment_not_ready", str(ready.get("detail", "")), reason=ready.get("reason"))
        raise HandoffError("bma_tampered", "readiness.py did not return a readiness answer")
    if ready.get("initiated_by") != INITIATED_BY:
        raise HandoffError("handoff_mismatch", f"{bma_dir.name} was not started by {HOST_SKILL}")
    return ready


def _host_doc(design: dict, startup: dict, stop_after: str) -> dict:
    doc = {"host_skill": HOST_SKILL, "infrastructure_moves": True, "stop_after": stop_after, "design_constraints": design}
    return doc | ({"startup_constraints": startup} if startup else {})


def _host_matches(held: Any, design: dict, startup: dict) -> bool:
    return isinstance(held, dict) and held.get("design_constraints") == design and held.get("startup_constraints", {}) == startup


def host_answers(heroku_dir: Path, bma_dir: Path, stop_after: str) -> dict:
    _require_present()
    record_path, held_path = heroku_dir / "ai-handoff.json", bma_dir / "host-answers.json"
    _check_destinations(record_path, held_path, heroku_dir / "preferences.json")
    record = _open_record(heroku_dir, bma_dir)
    data = _verified(bma_dir, _ready(bma_dir, "discover"), "discover")
    if "sha256:" + _sha(data["ai-workload-profile.json"]) != record.get("assessment_profile_digest"):
        raise HandoffError("assessment_profile_mismatch", f"{bma_dir.name} did not assess the profile convert wrote")
    design, startup = _host_constraints(heroku_dir)
    if record["status"] == "converted":
        record.update(assessment_dir=bma_dir.name, status="in_progress")
    held = _held_record(held_path)
    copied = "through" in record or "pending_artifacts" in record
    if copied and not _host_matches(held, design, startup):
        for field in RECORDED_COPIES:
            _remove_copies(heroku_dir, record.pop(field, {}))
        _restore_preferences(heroku_dir)
        record.pop("through", None)
        record.update(status="in_progress", artifacts={})
    stop_after = max(stop_after, record.get("through", "clarify"), key=PHASE_ORDER.index)  # a rerun keeps the accepted phase
    _write_json(record_path, record)
    doc = _host_doc(design, startup, stop_after)
    carried = _access_offer_of(held)  # a resumed handoff keeps whether the access request was already offered
    if carried is not None:
        doc["access_offer"] = carried
    _write_json(held_path, doc)
    return {"ok": True, "assessment_dir": bma_dir.name, "stop_after": stop_after,
            "host_answers": sorted([*design, *startup]), "access_offer": carried}


def _access_offer_of(held: Any) -> dict | None:
    """The valid access_offer carried in a host-answers.json, or None. PROPOSED (PR 5 of #933)."""
    value = held.get("access_offer") if isinstance(held, dict) else None
    if isinstance(value, dict) and not set(value) - {"offered", "started"} and isinstance(value.get("offered"), bool) \
            and isinstance(value.get("started", False), bool):
        return {"offered": bool(value.get("offered")), "started": bool(value.get("started"))}
    return None


def access_offer(bma_dir: Path, started: bool) -> dict:
    """Record on the open handoff that the host offered the early Bedrock model-access request this
    run (and whether the user started it), so the assessment offers it once. PROPOSED (PR 5 of #933)."""
    held_path = bma_dir / "host-answers.json"
    held = _held_record(held_path)
    if not isinstance(held, dict):
        raise HandoffError("handoff_not_open", "no readable host-answers.json to record the access offer on; run host-answers first")
    prev = _access_offer_of(held) or {}
    held["access_offer"] = {"offered": True, "started": bool(started) or bool(prev.get("started"))}
    _write_json(held_path, held)
    return {"ok": True, "access_offer": held["access_offer"]}


def accept(heroku_dir: Path, bma_dir: Path, through: str) -> dict:
    _require_present()
    record_path = heroku_dir / "ai-handoff.json"
    _check_destinations(record_path, *(heroku_dir / name for name in THROUGH_FILES["generate"]))
    record = _open_record(heroku_dir, bma_dir)
    if record["status"] == "converted" or not (bma_dir / "host-answers.json").exists():
        raise HandoffError("handoff_not_open", "no open AI handoff; start it with host-answers")
    through = max(through, record.get("through", "clarify"), key=PHASE_ORDER.index)  # a rerun of an earlier phase re-checks what is held
    host = _read_json(bma_dir / "host-answers.json", "host_answers_unreadable")
    if not _host_matches(host, *_host_constraints(heroku_dir)):
        raise HandoffError("host_answers_stale", "heroku-to-aws region, compliance or credits answer changed after the handoff; "
                           "run host-answers again, then resume AI Clarify")
    data = _verified(bma_dir, _ready(bma_dir, through), through)
    if "sha256:" + _sha(data["ai-workload-profile.json"]) != record.get("assessment_profile_digest"):
        raise HandoffError("assessment_profile_mismatch", f"{bma_dir.name} no longer holds the profile this run handed over")
    copies = [name for name in data if name not in ("ai-workload-profile.json", "preferences.json")]
    unsafe = [rel for rel in copies if not _inside(heroku_dir, rel)]
    if unsafe:
        raise HandoffError("unsafe_destination", f"{unsafe[0]} passes through a symbolic link in this run directory; remove the link and accept again")
    edited = [rel for rel in copies if (heroku_dir / rel).is_file()
              and _sha((heroku_dir / rel).read_bytes()) not in {_sha(data[rel]), *_recorded(record, rel)}]
    if edited:
        raise HandoffError("destination_changed", f"{edited[0]} was changed after the last accept; copy it elsewhere, remove it, and accept again")
    usage = _usage_plan(heroku_dir, bma_dir, record)
    planned = {name: _sha(data[name]) for name in copies} | {name: _sha(raw) for name, raw in usage.items()}
    for field in RECORDED_COPIES:
        _remove_copies(heroku_dir, {k: v for k, v in record.get(field, {}).items() if k not in planned})
    _write_json(record_path, record | {"pending_artifacts": planned})
    _merge_preferences(heroku_dir, bma_dir, data["preferences.json"])
    for name, raw in (*((n, data[n]) for n in copies), *usage.items()):
        (heroku_dir / name).parent.mkdir(parents=True, exist_ok=True)
        _write_bytes(heroku_dir / name, raw, _copy_mode(bma_dir / name))
    record.pop("pending_artifacts", None)
    record.update(status="in_progress" if through in ("clarify", "design") else "assessment_completed", through=through,
                  artifacts={name: _sha(raw) for name, raw in data.items() if name != "ai-workload-profile.json"},
                  usage_copies={name: _sha(raw) for name, raw in usage.items()})
    _write_json(record_path, record)
    return {"ok": True, "through": through, "copied": copies, "artifacts": record["artifacts"], "usage_profiles": sorted(usage)}


def _recorded(record: dict, rel: str) -> set:
    return {record.get(field, {}).get(rel) for field in RECORDED_COPIES} - {None}


def _usage_plan(heroku_dir: Path, bma_dir: Path, record: dict) -> dict[str, bytes]:
    plan = {}
    for name in USAGE_PROFILES:
        source, target = bma_dir / name, heroku_dir / name
        if not source.exists() and not source.is_symlink():
            continue
        try:
            plan[name] = _source(bma_dir, name).read_bytes()
        except OSError as exc:
            raise HandoffError("bma_tampered", f"{name} in the assessment run is unreadable: {exc}")
        _check_destinations(target)
        if target.exists() and _sha(target.read_bytes()) not in _recorded(record, name) | {_sha(plan[name])}:
            raise HandoffError("destination_changed", f"{name} is in this run directory but no accept recorded it; copy it elsewhere, "
                               "remove it, and accept again")
    return plan


def _verified(bma_dir: Path, ready: dict, through: str) -> dict[str, bytes]:
    reported = ready.get("artifacts") or {}
    expected = ("ai-workload-profile.json", *THROUGH_FILES.get(through, ()))
    generated = [rel for rel in reported if rel not in expected] if through == "generate" else []
    outside = [rel for rel in generated if not _generated_file(rel)]
    if outside:
        raise HandoffError("bma_tampered", f"readiness.py reported {outside[0]!r}, which is not a file under {AI_MIGRATION}/")
    data = {}
    for name in (*expected, *sorted(generated)):
        try:
            raw = _source(bma_dir, name).read_bytes()
        except OSError as exc:
            raise HandoffError("bma_tampered", f"{name} became unreadable after readiness.py checked it: {exc}")
        if not isinstance(reported.get(name), dict) or reported[name].get("sha256") != _sha(raw):
            raise HandoffError("bma_tampered", f"readiness.py reported a SHA-256 for {name} that does not match the file")
        data[name] = raw
    return data


def _merge_preferences(heroku_dir: Path, bma_dir: Path, raw: bytes) -> None:
    assessment = _parse(raw)
    source: dict[str, Any] = {"assessment_dir": bma_dir.name, "sha256": _sha(raw)}
    path = heroku_dir / "preferences.json"
    prefs = _heroku_prefs(path)
    earlier = (prefs.get("metadata") or {}).get("ai_preferences_source")
    if earlier.get("startup_absent") if earlier is not None else "startup_constraints" not in prefs:
        source["startup_absent"] = True
    earlier = earlier or {}
    current = prefs.setdefault("startup_constraints", {})
    owned = set(earlier.get("startup_keys", []))
    host = {k: v for k, v in current.items() if k not in owned} | earlier.get("startup_before", {})
    startup = assessment.get("startup_constraints", {})
    prefs["startup_constraints"] = host | startup
    if "ai_preferences_source" in (prefs.get("metadata") or {}):
        if "ai_constraints_before" in earlier:
            source["ai_constraints_before"] = earlier["ai_constraints_before"]
    elif "ai_constraints" in prefs:
        source["ai_constraints_before"] = prefs["ai_constraints"]
    prefs["ai_constraints"] = assessment.get("ai_constraints", {})
    prefs.setdefault("metadata", {})["ai_preferences_source"] = source | {
        "startup_keys": sorted(startup), "startup_before": {k: host[k] for k in startup if k in host}}
    _write_json(path, prefs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe", help="check that the sibling skill is installed and behaves as expected")
    p = sub.add_parser("route", help="decide how this run's AI track proceeds")
    p.add_argument("heroku_dir", type=Path)
    p.add_argument("--infra-only", action="store_true", help="the user chose to continue without the AI track")
    p.add_argument("--resume-ai", action="store_true", help="the user asked to bring back AI workloads they deferred")
    p = sub.add_parser("convert", help=f"copy the Discover profile to {NEUTRAL_PROFILE}, the file the assessment reads, and open the handoff")
    p.add_argument("heroku_dir", type=Path)
    p = sub.add_parser("host-answers", help="open the handoff and pass this run's region, compliance and credits answers")
    p.add_argument("heroku_dir", type=Path)
    p.add_argument("bma_dir", type=Path)
    p.add_argument("--stop-after", choices=tuple(THROUGH_FILES), required=True)
    p = sub.add_parser("accept", help="check the assessment run and copy its artifacts into this run")
    p.add_argument("heroku_dir", type=Path)
    p.add_argument("bma_dir", type=Path)
    p.add_argument("--through", choices=tuple(THROUGH_FILES), required=True)
    p = sub.add_parser("access-offer", help="record that the early Bedrock model-access request was offered this run")
    p.add_argument("bma_dir", type=Path)
    p.add_argument("--started", action="store_true", help="the user chose to start the request (routed to bedrock-model-access-for-startups)")
    args = parser.parse_args(argv)
    try:
        if args.command == "probe":
            result = probe()
            code = 0 if result["status"] == "present" else 1
        elif args.command == "route":
            code, result = route(args.heroku_dir, args.infra_only, args.resume_ai)
        else:
            if args.command == "convert":
                result = convert(args.heroku_dir)
            elif args.command == "host-answers":
                result = host_answers(args.heroku_dir, args.bma_dir, args.stop_after)
            elif args.command == "access-offer":
                result = access_offer(args.bma_dir, args.started)
            else:
                result = accept(args.heroku_dir, args.bma_dir, args.through)
            code = 0
    except HandoffError as exc:
        result, code = {"ok": False, "error": exc.error, "detail": exc.detail, **exc.extra}, 1
    except OSError as exc:
        name = Path(exc.filename).name if exc.filename else "a file"
        result, code = {"ok": False, "error": "filesystem_error", "detail": f"{name}: {exc.strerror or exc}; fix the file system "
                        "problem and run the command again"}, 1
    print(json.dumps(result, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
