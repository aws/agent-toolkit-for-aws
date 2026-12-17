"""agent-advisor's own AI-only handoff to bedrock-migration-assessment, used when gcp-to-aws is not installed."""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any, Callable

BMA_BASE = Path(__file__).resolve().parent.parent.parent / "bedrock-migration-assessment"
HOST_SKILL = "agent-advisor"
INITIATED_BY = "AGENT_ADVISOR"
MODE = "ai_only"
NEUTRAL_PROFILE = "ai-workload-profile.neutral.json"
RECORD = "ai-handoff.json"
PHASE_ORDER = ("clarify", "design", "estimate", "generate")
PHASE_FILES = {"clarify": ("preferences.json",), "design": ("preferences.json", "aws-design-ai.json"),
               "estimate": ("preferences.json", "aws-design-ai.json", "estimation-ai.json"),
               "generate": ("preferences.json", "aws-design-ai.json", "estimation-ai.json", "generation-ai.json")}
AI_MIGRATION = "ai-migration"
REQUIRED_FILES = ("SKILL.md", "scripts/validate-ai-profile.py", "scripts/readiness.py", "scripts/capability_catalog.py", "references/phases/discover/discover-app-code.md",
                  "references/phases/clarify/clarify-ai-only.md", "references/phases/design/design-ai.md",
                  "references/phases/estimate/estimate-ai.md", "references/phases/generate/generate-ai.md",
                  "references/vendored/ai/ai-capability-catalog.json", "references/contracts/ai-capability-catalog.schema.json")
GOOD_PROFILE = {"schema_version": "1.0", "gateways": [], "ai_sources": [{
    "provider": "openai", "source_service": "openai_api", "model_families": ["gpt"], "model_evidence": "observed",
    "models": ["gpt-4o"], "model_observations": [{"normalized_model": "gpt-4o", "raw_model": "gpt-4o", "model_family": "gpt",
                                                  "evidence": [{"provenance": "code", "confidence": "high"}]}]}]}
SKIP_DIRS = {".git", ".migration", ".agent-advisor", "node_modules", ".venv", "venv", "__pycache__", ".terraform"}
SECRET_NAME = re.compile(r"^(\.env.*|.*\.(pem|key|p12|pfx)|credentials.*|.*secret.*)$", re.I)
SECRET_DIR = re.compile(r"^(\.?secrets?|credentials?|\.ssh|\.gnupg|\.aws|gcloud)$", re.I)
GCP_FILES = {"app.yaml", "app.yml", "cloudbuild.yaml", "cloudbuild.yml", "cloudbuild.json", ".gcloudignore", "firebase.json"}
TERRAFORM_GOOGLE = re.compile(r'provider\s+"google(-beta)?"|resource\s+"google_|"google(-beta)?"\s*:|"google_[a-z0-9_]+"\s*:'
                              r"|terraform-google-modules/|hashicorp/google")
GCP_DEPLOY = re.compile(r"google-github-actions/|\bgsutil\s[^\n]*?\bmb\b|\bbq\s[^\n]*?\bmk\b|gcloud\s[^\n]*?\b(deploy|create)\b|gcloud\s[^\n]*?\b(run|app|functions|compute|container|deployment-manager)\s|gcp-types/"
                        r"|pulumi[-_]gcp|@pulumi/gcp|type:\s*gcp:|provider-google|\.googleapis\.com/v1/projects/"
                        r"|run\.googleapis\.com/|cnrm\.cloud\.google\.com/|\bcloud\.google\.com/[a-z0-9.-]+[\"']?\s*:")
DM_RESOURCE = re.compile(r"type:\s*[a-z]+\.v[0-9]+(beta[0-9]*)?\.[a-z]+|(type|path):\s*\S+\.(py|jinja)\b")
DM_CONFIG = re.compile(r"^(resources|imports):", re.M)
DEPLOY_SUFFIXES = (".yaml", ".yml", ".sh", ".jinja", ".toml", ".cfg")
DEPLOY_NAMES = {"package.json", "requirements.txt", "pyproject.toml", "go.mod", "pom.xml", "build.gradle", "build.gradle.kts",
                "Pulumi.yaml", "Makefile", "Dockerfile"}
MAX_EVIDENCE = 10
RECORDED_COPIES = ("artifacts", "pending_artifacts")
FIRST_ENTRY_FILES = {"migration-plan-injection.json", "ai-workload-profile.scan.json", NEUTRAL_PROFILE}


class HandoffError(Exception):
    def __init__(self, error: str, detail: str, **extra: Any) -> None:
        super().__init__(f"{error}: {detail}")
        self.error, self.detail, self.extra = error, detail, extra


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _read_json(path: Path, error: str) -> Any:
    try:
        return json.loads(path.read_bytes().decode("utf-8"))
    except FileNotFoundError:
        raise HandoffError(error, f"{path.name} does not exist")
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise HandoffError(error, f"{path.name}: {type(exc).__name__}")


def _check_destinations(*paths: Path) -> None:
    for path in paths:
        if path.is_symlink() or (path.exists() and not path.is_file()):
            raise HandoffError("unsafe_destination", f"{path.name} is a symbolic link or not a regular file; remove it and run the command again")


def _write_bytes(path: Path, data: bytes) -> None:
    _check_destinations(path)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, path)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise OSError(exc.errno, exc.strerror or str(exc), str(path)) from exc
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def _write_json(path: Path, doc: Any) -> None:
    _write_bytes(path, (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))


def _run(script: str, *args: str) -> tuple[int, Any]:
    try:
        proc = subprocess.run([sys.executable, str(BMA_BASE / "scripts" / script), *args], capture_output=True, timeout=120)
        return proc.returncode, json.loads(proc.stdout.decode("utf-8"))
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        return 1, None


def scope(repo: Path) -> dict:
    if not repo.is_dir():
        raise HandoffError("repo_not_found", f"{repo.name} is not a directory")
    evidence, unread = [], []

    def unreadable(exc: OSError) -> None:
        unread.append(Path(exc.filename).relative_to(repo).as_posix() + " (unreadable)" if exc.filename else "(unreadable)")

    for root, dirs, files in os.walk(repo, onerror=unreadable):
        linked = sorted(d for d in dirs if d not in SKIP_DIRS and not SECRET_DIR.match(d) and Path(root, d).is_symlink())
        unread += [Path(root, d).relative_to(repo).as_posix() + " (symbolic link, not read)" for d in linked]
        unread += [Path(root, d).relative_to(repo).as_posix() + " (secret directory, not read)" for d in sorted(dirs) if SECRET_DIR.match(d)]
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not SECRET_DIR.match(d) and d not in linked)
        for name in sorted(files):
            path = Path(root, name)
            candidate = name in GCP_FILES or name in DEPLOY_NAMES or name.endswith((".tf", ".tf.json", ".hcl", *DEPLOY_SUFFIXES))
            if SECRET_NAME.match(name) or path.is_symlink():
                if candidate:
                    unread.append(path.relative_to(repo).as_posix() + (" (secret file, not read)" if SECRET_NAME.match(name)
                                                                       else " (symbolic link, not read)"))
                continue
            found = name in GCP_FILES or (name.endswith((".tf", ".tf.json", ".hcl")) and _names_google(path, TERRAFORM_GOOGLE.search)) \
                or ((name.endswith(DEPLOY_SUFFIXES) or name in DEPLOY_NAMES) and _names_google(path, _deploys_google))
            if found is True:
                evidence.append(path.relative_to(repo).as_posix())
            elif found:
                unread.append(path.relative_to(repo).as_posix() + f" ({found})")
        if len(evidence) >= MAX_EVIDENCE:
            break
    return {"ok": True, "gcp_infrastructure": bool(evidence), "evidence": evidence[:MAX_EVIDENCE], "unread": unread[:MAX_EVIDENCE]}


def _deploys_google(text: str) -> bool:
    return bool(GCP_DEPLOY.search(text) or (DM_CONFIG.search(text) and DM_RESOURCE.search(text)))


def _names_google(path: Path, matches: Callable[[str], Any]) -> bool | str:
    try:
        return bool(matches(path.read_bytes().decode("utf-8", "replace")))
    except OSError:
        return "unreadable"


def probe() -> dict:
    if not BMA_BASE.is_dir():
        return {"status": "absent", "bma_base": str(BMA_BASE), "detail": "bedrock-migration-assessment is not installed"}
    missing = [f for f in REQUIRED_FILES if not (BMA_BASE / f).is_file()]
    if missing:
        return {"status": "tampered", "bma_base": str(BMA_BASE), "detail": f"missing {', '.join(missing)}"}
    try:
        front = (BMA_BASE / "SKILL.md").read_text(encoding="utf-8").split("---", 2)
    except (OSError, UnicodeDecodeError):
        front = []
    if len(front) < 3 or not re.search(r"^name: bedrock-migration-assessment\s*$", front[1], re.M):
        return {"status": "tampered", "bma_base": str(BMA_BASE), "detail": "SKILL.md does not name bedrock-migration-assessment"}
    with tempfile.TemporaryDirectory() as tmp:
        good = Path(tmp) / "good.json"
        good.write_text(json.dumps(GOOD_PROFILE))
        code, out = _run("validate-ai-profile.py", str(good))
        if code != 0 or not isinstance(out, dict) or out.get("ok") is not True:
            return {"status": "tampered", "bma_base": str(BMA_BASE), "detail": "validate-ai-profile.py rejected a valid neutral profile"}
        code, out = _run("capability_catalog.py")
        if code != 0 or not isinstance(out, dict) or out.get("ok") is not True:
            return {"status": "tampered", "bma_base": str(BMA_BASE), "detail": "the capability catalog failed its checks"}
        code, out = _run("readiness.py", str(Path(tmp) / "no-run"), "--through", "discover")
        if code == 0 or not isinstance(out, dict) or out.get("reason") != "run_not_found":
            return {"status": "tampered", "bma_base": str(BMA_BASE), "detail": "readiness.py did not report run_not_found for a missing run"}
    return {"status": "present", "bma_base": str(BMA_BASE), "detail": "checks passed"}


def _require_present() -> None:
    result = probe()
    if result["status"] != "present":
        raise HandoffError("bma_absent" if result["status"] == "absent" else "bma_tampered", result["detail"])


def _check_plan_dir(plan_dir: Path) -> None:
    if plan_dir.is_symlink() or plan_dir.parent.is_symlink() or not plan_dir.is_dir():
        raise HandoffError("unsafe_destination", f"{plan_dir.name} or its parent is a symbolic link or not a directory; "
                           "choose a plan directory inside the repository")


def _record(plan_dir: Path, bma_dir: Path | None = None) -> dict:
    path = plan_dir / RECORD
    if not path.exists():
        raise HandoffError("handoff_not_open", "no AI-only handoff in this plan directory; run ai-only open first")
    record = _read_json(path, "handoff_unreadable")
    copies = [record.get(f, {}) for f in RECORDED_COPIES] if isinstance(record, dict) else [None]
    if not isinstance(record, dict) or record.get("mode") != MODE or "artifacts" not in record \
            or not all(isinstance(c, dict) and all(isinstance(v, str) for v in c.values()) for c in copies) \
            or record.get("through", "clarify") not in PHASE_ORDER:
        raise HandoffError("handoff_unreadable", f"{RECORD} is not an AI-only handoff record; run ai-only open again")
    if bma_dir is not None and record.get("assessment_dir") not in (None, bma_dir.name):
        raise HandoffError("handoff_mismatch", f"the open handoff names {record.get('assessment_dir')!r}, not {bma_dir.name!r}")
    return record


def _remove_copies(plan_dir: Path, copied: dict) -> None:
    for rel, sha in copied.items():
        parts = rel.split("/")
        if any(p in ("", ".", "..") for p in parts) or (len(parts) > 1 and parts[0] != AI_MIGRATION):
            continue
        path = plan_dir.joinpath(*parts)
        if not any(p.is_symlink() for p in (path, *path.parents) if p.is_relative_to(plan_dir)) and path.is_file() \
                and _sha(path.read_bytes()) == sha:
            path.unlink()


def _occupied(plan_dir: Path) -> None:
    others = sorted(p.name for p in plan_dir.iterdir() if p.name not in FIRST_ENTRY_FILES | {RECORD})
    if others:
        raise HandoffError("directory_in_use", f"{others[0]} is in this plan directory, which no AI-only plan opened; "
                           "choose a new plan directory")


def _foreign_check(record_path: Path) -> dict:
    if (record_path.parent / ".phase-status.json").exists():
        raise HandoffError("directory_in_use", "another skill's .phase-status.json is in this plan directory; choose a new plan directory")
    if not record_path.exists():
        _occupied(record_path.parent)
        return {}
    try:
        return _record(record_path.parent)
    except HandoffError:
        try:
            doc = json.loads(record_path.read_bytes().decode("utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            doc = None
        if isinstance(doc, dict) and doc.get("mode") != MODE:
            raise HandoffError("directory_in_use", f"{RECORD} belongs to another handoff, not an AI-only plan; choose a new plan directory")
        _occupied(record_path.parent)
        return {}


def open_handoff(plan_dir: Path, scan: Path) -> dict:
    _require_present()
    _check_plan_dir(plan_dir)
    record_path, out_path = plan_dir / RECORD, plan_dir / NEUTRAL_PROFILE
    _check_destinations(record_path, out_path)
    try:
        raw = scan.read_bytes()
    except OSError as exc:
        raise HandoffError("scan_unreadable", f"{scan.name}: {type(exc).__name__}")
    code, out = _run("validate-ai-profile.py", str(scan))
    if code != 0:
        found = out if isinstance(out, dict) else {}
        raise HandoffError("scan_invalid", f"bedrock-migration-assessment's validator rejected the scan: {found.get('error')}: {found.get('detail')}")
    held = _foreign_check(record_path)
    for field in RECORDED_COPIES:
        _remove_copies(plan_dir, held.get(field, {}))
    _write_bytes(out_path, raw)
    _write_json(record_path, {"mode": MODE, "status": "converted", "assessment_profile_digest": "sha256:" + _sha(raw),
                              "artifacts": {}, "infrastructure_moves": False})
    return {"ok": True, "out": str(out_path)}


def _ready(bma_dir: Path, through: str) -> dict:
    code, ready = _run("readiness.py", str(bma_dir), "--through", through)
    if code != 0 or not isinstance(ready, dict) or ready.get("ready") is not True:
        if isinstance(ready, dict) and ready.get("ready") is False:
            raise HandoffError("assessment_not_ready", str(ready.get("detail", "")), reason=ready.get("reason"))
        raise HandoffError("bma_tampered", "readiness.py did not return a readiness answer")
    if ready.get("initiated_by") != INITIATED_BY:
        raise HandoffError("handoff_mismatch", f"{bma_dir.name} was not started by {HOST_SKILL}")
    return ready


def _verified(bma_dir: Path, ready: dict, through: str) -> dict[str, bytes]:
    reported = ready.get("artifacts") or {}
    expected = ("ai-workload-profile.json", *PHASE_FILES[through])
    generated = sorted(rel for rel in reported if rel not in expected) if through == "generate" else []
    data = {}
    for rel in (*expected, *generated):
        parts = rel.split("/")
        if rel not in expected and (len(parts) < 2 or parts[0] != AI_MIGRATION or any(p in ("", ".", "..") for p in parts)):
            raise HandoffError("bma_tampered", f"readiness.py reported {rel!r}, which is not a file under {AI_MIGRATION}/")
        try:
            raw = bma_dir.joinpath(*parts).read_bytes()
        except OSError as exc:
            raise HandoffError("bma_tampered", f"{rel} became unreadable after readiness.py checked it: {type(exc).__name__}")
        if not isinstance(reported.get(rel), dict) or reported[rel].get("sha256") != _sha(raw):
            raise HandoffError("bma_tampered", f"readiness.py reported a SHA-256 for {rel} that does not match the file")
        data[rel] = raw
    return data


def host_answers(plan_dir: Path, bma_dir: Path, stop_after: str) -> dict:
    _require_present()
    _check_plan_dir(plan_dir)
    record_path, held_path = plan_dir / RECORD, bma_dir / "host-answers.json"
    _check_destinations(record_path, held_path)
    record = _record(plan_dir, bma_dir)
    profile = (_ready(bma_dir, "discover").get("artifacts") or {}).get("ai-workload-profile.json")
    if not isinstance(profile, dict) or "sha256:" + str(profile.get("sha256")) != record.get("assessment_profile_digest"):
        raise HandoffError("assessment_profile_mismatch", f"{bma_dir.name} did not assess the profile ai-only open wrote")
    record.update(assessment_dir=bma_dir.name, status="in_progress")
    _write_json(record_path, record)
    _write_json(held_path, {"host_skill": HOST_SKILL, "infrastructure_moves": False, "stop_after": stop_after, "design_constraints": {}})
    return {"ok": True, "assessment_dir": bma_dir.name, "stop_after": stop_after}


def accept(plan_dir: Path, bma_dir: Path, through: str) -> dict:
    _require_present()
    _check_plan_dir(plan_dir)
    record_path = plan_dir / RECORD
    _check_destinations(record_path)
    record = _record(plan_dir, bma_dir)
    if record.get("status") == "converted" or not (bma_dir / "host-answers.json").exists():
        raise HandoffError("handoff_not_open", "no open AI handoff; start it with ai-only host-answers")
    if "through" in record and PHASE_ORDER.index(through) < PHASE_ORDER.index(record["through"]):
        raise HandoffError("accept_regressed", f"this handoff already accepted {record['through']}; accept {record['through']} or later")
    data = _verified(bma_dir, _ready(bma_dir, through), through)
    if "sha256:" + _sha(data["ai-workload-profile.json"]) != record.get("assessment_profile_digest"):
        raise HandoffError("assessment_profile_mismatch", f"{bma_dir.name} no longer holds the profile this plan handed over")
    copies = {rel: raw for rel, raw in data.items() if rel != "ai-workload-profile.json"}
    for rel in copies:
        target = plan_dir.joinpath(*rel.split("/"))
        if any(p.is_symlink() or (p.exists() and not p.is_dir()) for p in target.parents if p.is_relative_to(plan_dir) and p != plan_dir):
            raise HandoffError("unsafe_destination", f"{rel} passes through a symbolic link or a file in this plan directory; remove it and accept again")
        _check_destinations(target)
        if target.is_file() and _sha(target.read_bytes()) not in {_sha(copies[rel]), *(record.get(f, {}).get(rel) for f in RECORDED_COPIES)}:
            raise HandoffError("destination_changed", f"{rel} in this plan directory was not written by the last accept; "
                               "copy it elsewhere, remove it, and accept again")
    for field in RECORDED_COPIES:
        _remove_copies(plan_dir, {k: v for k, v in record.get(field, {}).items() if k not in copies})
    _write_json(record_path, record | {"pending_artifacts": {rel: _sha(raw) for rel, raw in copies.items()}})
    for rel, raw in copies.items():
        target = plan_dir.joinpath(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        _write_bytes(target, raw)
    record.pop("pending_artifacts", None)
    record.update(status="assessment_completed" if through in ("estimate", "generate") else "in_progress", through=through,
                  artifacts={rel: _sha(raw) for rel, raw in copies.items()})
    _write_json(record_path, record)
    return {"ok": True, "through": through, "copied": sorted(copies)}


def main(argv: list[str]) -> int:
    try:
        if argv[:1] == ["scope"] and len(argv) == 2:
            result, code = scope(Path(argv[1])), 0
        elif argv[:2] == ["ai-only", "probe"] and len(argv) == 2:
            result = probe()
            code = 0 if result["status"] == "present" else 1
        elif argv[:2] == ["ai-only", "open"] and len(argv) == 5 and argv[3] == "--scan":
            result, code = open_handoff(Path(argv[2]), Path(argv[4])), 0
        elif argv[:2] in (["ai-only", "host-answers"], ["ai-only", "accept"]) and len(argv) == 6 \
                and argv[4] == ("--stop-after" if argv[1] == "host-answers" else "--through") and argv[5] in PHASE_ORDER:
            command = host_answers if argv[1] == "host-answers" else accept
            result, code = command(Path(argv[2]), Path(argv[3]), argv[5]), 0
        else:
            raise HandoffError("usage", "scope REPO | ai-only probe | ai-only open PLAN_DIR --scan SCAN | "
                               "ai-only host-answers PLAN_DIR BMA_DIR --stop-after PHASE | ai-only accept PLAN_DIR BMA_DIR --through PHASE")
    except HandoffError as exc:
        result, code = {"ok": False, "error": exc.error, "detail": exc.detail, **exc.extra}, 1
    except OSError as exc:
        name = Path(exc.filename).name if exc.filename else "a file"
        result, code = {"ok": False, "error": "filesystem_error", "detail": f"{name}: {exc.strerror or exc}; fix the file system "
                        "problem and run the command again"}, 1
    print(json.dumps(result, indent=2))
    return code
