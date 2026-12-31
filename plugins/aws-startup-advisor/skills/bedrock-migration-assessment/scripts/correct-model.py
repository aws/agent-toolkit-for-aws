#!/usr/bin/env python3
"""Replace one observed model in a run's ai-workload-profile.json with the model the user says the code really calls.

Clarify runs this when the user corrects a detected model, so Design, Estimate and Generate work from the corrected
profile. The replacement is recorded as user_confirmed evidence. Only a run this skill started on its own may be
changed: a host skill's profile is fingerprinted by its handoff.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
PROFILE = "ai-workload-profile.json"
MODEL_RE = re.compile(r"^(?!(?:both|unknown)$)[a-z0-9][a-z0-9._:/-]*$")
FAMILY_RE = re.compile(r"^(?!(?:both|unknown)$)[a-z][a-z0-9_.-]*$")



def _load(name: str, file: str) -> Any:
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


validator = _load("bma_correction_validator", "validate-ai-profile.py")
readiness = _load("bma_correction_readiness", "readiness.py")


class Refused(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def model_family(model: str) -> str:
    """The family rule of discover-app-code.md Step 4, applied to a normalized model."""
    base = model.split(":")[1] if model.startswith("ft:") and model.count(":") >= 1 else model
    if base.startswith("gpt-"):
        return "gpt"
    # Step 4 writes `o1*`, `o3*`, `o4*`: a plain prefix, as openai-usage.py applies it, so `o4mini` is o_series too.
    for prefix, family in (("o1", "o_series"), ("o3", "o_series"), ("o4", "o_series"), ("claude-", "claude"),
                           ("gemini-", "gemini"), ("text-embedding-", "embedding")):
        if base.startswith(prefix):
            return family
    word = re.split(r"[-._:/]", base)[0]
    if not FAMILY_RE.match(word):
        raise Refused("family_unknown", f"cannot derive a model family from {model!r}; give the model's full identifier")
    return word


def _escape(model: str) -> str:
    # Same escapes design-ai.py and discover-app-code.md use in workload ids.
    return "".join({"_": "_5f", ":": "_3a", "/": "_2f"}.get(ch, ch) for ch in model)


def _read_json(path: Path, code: str) -> Any:
    try:
        if path.is_symlink() or not path.is_file():
            raise Refused(code, f"{path.name} is missing or not a regular file")
        return json.loads(path.read_bytes().decode("utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise Refused(code, f"{path.name} cannot be read ({type(exc).__name__})") from None


def _check_run(run_dir: Path) -> None:
    status = _read_json(run_dir / ".phase-status.json", "status_unreadable")
    phases = status.get("phases") if isinstance(status, dict) else None
    if not isinstance(phases, dict) or not str(status.get("migration_id", "")).startswith("bma-") or "owning_skill" in status:
        raise Refused("not_this_skill", "the run directory was not created by bedrock-migration-assessment")
    # The same test the rest of the skill uses, so a host-answers.json that is a link (even a dangling one) counts.
    if readiness.is_combined(run_dir, status.get("initiated_by")):
        raise Refused("combined_run", "a host skill started this run and fingerprints its profile, so the run stays designed for "
                                      "the detected model; a model can be corrected only in a run this skill started on its own")
    if phases.get("discover") != "completed":
        raise Refused("discover_not_completed", "Discover must complete before a model can be corrected")


def _replace_in_gateways(profile: dict, key: tuple[str, str], old: str, new: str, old_family: str, new_family: str, evidence: str) -> None:
    only_source_of_provider = sum(1 for s in profile["ai_sources"] if s["provider"] == key[0]) == 1
    for gateway in profile["gateways"]:
        for upstream in gateway["upstreams"]:
            service = upstream.get("source_service")
            if upstream["provider"] != key[0] or (service != key[1] if service is not None else not only_source_of_provider):
                continue
            families = upstream["model_families"]
            holder = next((f for f in families if f["family"] == old_family and old in f["models"]), None)
            if holder is None:
                continue
            holder["models"] = [m for m in holder["models"] if m != old]
            target = next((f for f in families if f["family"] == new_family), None)
            if target is None:
                target = {"family": new_family, "model_evidence": evidence, "models": []}
                families.append(target)
            if new not in target["models"]:
                target["models"].append(new)
            upstream["model_families"] = [f for f in families if f["models"]]


def apply_correction(profile: dict, provider: str, service: str, old: str, new: str) -> dict:
    """Return the corrected profile and what changed. The input is not modified."""
    if not MODEL_RE.match(new):
        raise Refused("model_invalid", f"{new!r} is not a normalized model identifier (lowercase letters, digits and . _ : / -)")
    profile = json.loads(json.dumps(profile))
    source = next((s for s in profile["ai_sources"] if (s["provider"], s["source_service"]) == (provider, service)), None)
    if source is None:
        raise Refused("source_not_found", f"the profile has no {provider}/{service} source")
    if old not in source["models"]:
        raise Refused("model_not_observed", f"{provider}/{service} does not observe {old}; observed: {', '.join(source['models']) or 'none'}")
    if new == old:
        raise Refused("nothing_to_change", f"{old} is already the recorded model")
    if new in source["models"]:
        raise Refused("model_already_observed", f"{provider}/{service} already observes {new}; merging two observed models is not "
                                                "supported, so supply a corrected profile to Discover instead")
    observation = next(o for o in source["model_observations"] if o["normalized_model"] == old)
    old_family, new_family = observation["model_family"], model_family(new)
    source["models"] = [new if m == old else m for m in source["models"]]
    observation.update(normalized_model=new, raw_model=new, model_family=new_family)
    observation["evidence"] = [*observation["evidence"],
                               {"provenance": "user_confirmed", "confidence": "high", "detail": f"Clarify: the user replaced {old} with {new}"}]
    source["model_families"] = list(dict.fromkeys(o["model_family"] for o in source["model_observations"]))
    key = (provider, service)
    _replace_in_gateways(profile, key, old, new, old_family, new_family, source["model_evidence"])
    renamed: dict[str, str] = {}
    old_prefix, new_prefix = f"{service}.{_escape(old)}.".lower(), f"{service}.{_escape(new)}.".lower()
    for workload in profile.get("workloads", []):
        if (workload["provider"], workload["source_service"], workload["model"]) != (provider, service, old):
            continue
        workload["model"] = new
        if workload["workload_id"].startswith(old_prefix):
            renamed[workload["workload_id"]] = new_prefix + workload["workload_id"][len(old_prefix):]
            workload["workload_id"] = renamed[workload["workload_id"]]
    for signal in profile.get("mantle_signals", []):
        if (signal["provider"], signal["source_service"], signal["model"]) == (provider, service, old):
            signal["model"] = new
    still_observed = {m for s in profile["ai_sources"] for m in s["models"]}
    agents = 0
    if old not in still_observed:
        for agent in (profile.get("agentic_profile") or {}).get("agents", []):
            if agent["model"] == old:
                agent["model"], agents = new, agents + 1
    return {"profile": profile, "renamed_workloads": renamed, "agents_changed": agents, "model_family": new_family}


def _atomic_write(path: Path, data: bytes) -> None:
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o644)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    except OSError as exc:
        tmp.unlink(missing_ok=True)
        raise Refused("filesystem_error", f"could not write {path.name}: {exc.strerror or exc}") from None


def correct(run_dir: Path, provider: str, service: str, old: str, new: str) -> dict:
    if not run_dir.is_dir():
        raise Refused("run_not_found", f"{run_dir} is not a directory")
    _check_run(run_dir)
    path = run_dir / PROFILE
    profile = _read_json(path, "profile_unreadable")
    try:
        validator.validate_profile(profile)
    except validator.ProfileRejected as exc:
        raise Refused("profile_invalid", f"{exc.code}: {exc.detail}") from None
    result = apply_correction(profile, provider, service, old, new)
    try:
        summary = validator.validate_profile(result["profile"])
    except validator.ProfileRejected as exc:
        raise Refused("correction_invalid", f"the corrected profile does not validate ({exc.code}: {exc.detail}); nothing was written") from None
    _atomic_write(path, (json.dumps(result["profile"], indent=2) + "\n").encode("utf-8"))
    return {"ok": True, "provider": provider, "source_service": service, "from": old, "to": new,
            "model_family": result["model_family"], "renamed_workloads": result["renamed_workloads"],
            "agents_changed": result["agents_changed"], "models_extractable": summary["models_extractable"]}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="the run's $MIGRATION_DIR")
    parser.add_argument("--provider", required=True)
    parser.add_argument("--source-service", required=True)
    parser.add_argument("--from", dest="old", required=True, help="the observed model to replace")
    parser.add_argument("--to", dest="new", required=True, help="the model the user says the code calls")
    args = parser.parse_args(argv)
    try:
        print(json.dumps(correct(args.run_dir, args.provider, args.source_service, args.old, args.new), indent=2))
        return 0
    except Refused as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1


if __name__ == "__main__":
    sys.exit(main())
