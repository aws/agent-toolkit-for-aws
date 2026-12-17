#!/usr/bin/env python3
"""Tell another skill whether a bedrock-migration-assessment run is complete and valid through a phase, re-checking every artifact."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


design_ai = _load("bma_readiness_design", "design-ai.py")
estimate_ai = _load("bma_readiness_estimate", "estimate-ai.py")
validator = design_ai.validator
catalog_reader = design_ai.catalog_reader

STATUS_SCHEMA = HERE.parent / "references" / "vendored" / "state" / "phase-status.schema.json"
# Phases in run order, each with the artifacts that phase leaves behind.
PHASES = (("discover", ("ai-workload-profile.json",)), ("clarify", ("preferences.json",)),
          ("design", ("aws-design-ai.json",)), ("estimate", ("estimation-ai.json",)), ("generate", ("generation-ai.json",)))
THROUGH = tuple(name for name, _ in PHASES)
HOST_FIELDS = ("target_region", "compliance", "data_classification")
HOST_STARTUP_FIELDS = ("startup_program_status",)  # a host that asked about credits passes its answer (clarify-ai-only.md § Combined mode)
HOST_STOPS = ("clarify", "design", "estimate", "generate")


class NotReady(Exception):
    def __init__(self, reason: str, detail: str) -> None:
        super().__init__(f"{reason}: {detail}")
        self.reason = reason
        self.detail = detail


def _json(path: Path, missing: str, unreadable: str, read: dict[str, bytes] | None = None) -> Any:
    try:
        raw = path.read_bytes()
        if read is not None:
            read[path.name] = raw
        return json.loads(raw.decode("utf-8"))
    except FileNotFoundError:
        raise NotReady(missing, f"{path.name} is not in the run directory")
    except (json.JSONDecodeError, UnicodeDecodeError, OSError, RecursionError) as exc:
        raise NotReady(unreadable, f"{path.name}: {exc}")


def _status(run_dir: Path) -> dict:
    if not run_dir.is_dir():
        raise NotReady("run_not_found", f"{run_dir} is not a directory")
    status = _json(run_dir / ".phase-status.json", "status_not_found", "status_unreadable")
    schema = json.loads(STATUS_SCHEMA.read_text(encoding="utf-8"))
    errors = validator._schema_errors(schema, status, schema) if isinstance(status, dict) else ["not an object"]
    if not errors:
        allowed = schema["properties"]["phases"]["additionalProperties"]["enum"]
        errors = [f"$.phases.{k}: {v!r} not in {allowed}" for k, v in status["phases"].items() if v not in allowed]
        errors += [] if status["phases"] else ["$.phases: no phases"]
    if errors:
        raise NotReady("status_invalid", "; ".join(errors[:3]))
    if not status["migration_id"].startswith("bma-") or "owning_skill" in status:
        raise NotReady("not_this_skill", f"run {status['migration_id']!r} was not created by bedrock-migration-assessment")
    return status


def _wrappers_ok(given: Any, fields: tuple[str, ...]) -> bool:
    return isinstance(given, dict) and not set(given) - set(fields) and all(isinstance(v, dict) and "value" in v for v in given.values())


def _access_offer_ok(value: Any) -> bool:
    # Optional, PROPOSED (PR 5 of #933): records whether the host offered the early Bedrock model-access
    # request in this combined run, and whether it was started — the one-offer-per-run marker BMA reads.
    return value is None or (isinstance(value, dict) and not set(value) - {"offered", "started"}
                             and isinstance(value.get("offered"), bool) and isinstance(value.get("started", False), bool))


def _host_shape_ok(host: Any) -> bool:
    return isinstance(host, dict) and isinstance(host.get("host_skill"), str) and _wrappers_ok(host.get("design_constraints"), HOST_FIELDS) \
        and host.get("stop_after") in HOST_STOPS and isinstance(host.get("infrastructure_moves"), bool) \
        and _wrappers_ok(host.get("startup_constraints", {}), HOST_STARTUP_FIELDS) and _access_offer_ok(host.get("access_offer"))


HOST_SHAPE = (f"host-answers.json must name host_skill, stop_after, infrastructure_moves, only {', '.join(HOST_FIELDS)} wrappers "
              f"in design_constraints, only a {', '.join(HOST_STARTUP_FIELDS)} wrapper in startup_constraints, and an optional "
              "access_offer {offered, started} object")


def _host_answers(run_dir: Path, prefs: dict) -> None:
    path = run_dir / "host-answers.json"
    if not path.exists():
        return
    host = _json(path, "host_answers_invalid", "host_answers_invalid")
    if not _host_shape_ok(host):
        raise NotReady("host_answers_invalid", HOST_SHAPE)
    for section in ("design_constraints", "startup_constraints"):
        kept = prefs.get(section) or {}
        for field, answer in host.get(section, {}).items():
            if not isinstance(kept.get(field), dict) or kept[field].get("value") != answer["value"]:
                raise NotReady("host_answers_mismatch", f"preferences.json {section}.{field} differs from the host's answer")


def is_combined(run_dir: Path, initiated_by: str | None) -> bool:
    host = run_dir / "host-answers.json"
    return initiated_by is not None or host.exists() or host.is_symlink()


def refuse_combined(run_dir: Path, migration_id: str, initiated_by: str | None) -> None:
    if not is_combined(run_dir, initiated_by):
        return
    host = run_dir / "host-answers.json"
    if not host.exists() and not host.is_symlink():
        answers = None
    elif host.is_symlink() or not host.is_file():
        raise NotReady("host_answers_invalid", "host-answers.json must be a regular file in the run directory")
    elif not _host_shape_ok(answers := _json(host, "host_answers_invalid", "host_answers_invalid")):
        raise NotReady("host_answers_invalid", HOST_SHAPE)
    if answers is None or answers["stop_after"] != "generate":
        raise NotReady("combined_run", f"run {migration_id!r} is a host skill's run (initiated_by {initiated_by!r} or host-answers.json) "
                       "and the host did not ask for Generate; Generate runs only in a run this skill started on its own, "
                       "or when host-answers.json has stop_after generate")


def _check_host(status: dict) -> None:
    try:
        catalog = catalog_reader.load()
    except catalog_reader.CatalogInvalid as exc:
        raise NotReady("catalog_invalid", exc.detail)
    initiated_by = status.get("initiated_by")
    if initiated_by is not None and catalog_reader.host(catalog, initiated_by) is None:
        raise NotReady("host_not_supported", f"run {status['migration_id']!r} was started by {initiated_by!r}, which is not a host "
                       "skill this release of bedrock-migration-assessment supports; update the plugin, or start the run with that "
                       "host skill's supported release")


def check(run_dir: Path, through: str) -> dict:
    status = _status(run_dir)
    _check_host(status)
    if through == "generate":
        refuse_combined(run_dir, status["migration_id"], status.get("initiated_by"))
    read: dict[str, bytes] = {}
    needed = PHASES[: [name for name, _ in PHASES].index(through) + 1]
    for name, _ in needed:
        state = status["phases"].get(name)
        if state != "completed":
            raise NotReady("phase_incomplete", f"phases.{name} is {state!r}; resume the run with bedrock-migration-assessment")
    profile = _json(run_dir / "ai-workload-profile.json", "artifact_missing", "artifact_unreadable", read)
    try:
        validator.validate_profile(profile)
    except validator.ProfileRejected as exc:
        raise NotReady("profile_invalid", f"{exc.code}: {exc.detail}")
    if through == "discover":
        return _ready(status, run_dir, needed, read, through)
    prefs = _json(run_dir / "preferences.json", "artifact_missing", "artifact_unreadable", read)
    try:
        if not isinstance(prefs, dict):
            raise design_ai.DesignInputError("preferences_invalid", "preferences.json must be a JSON object")
        design_ai.build_plan(profile, prefs)
    except design_ai.DesignInputError as exc:
        if exc.code == "catalog_invalid":
            raise NotReady("catalog_invalid", exc.detail)
        raise NotReady("preferences_invalid", f"{exc.code}: {exc.detail}")
    _host_answers(run_dir, prefs)
    if through == "clarify":
        return _ready(status, run_dir, needed, read, through)
    design = _json(run_dir / "aws-design-ai.json", "artifact_missing", "artifact_unreadable", read)
    result = design_ai.check_design(design, profile, prefs)
    if not result["ok"]:
        raise NotReady("design_invalid", "; ".join(e["code"] for e in result["errors"][:5]))
    if through in ("estimate", "generate"):
        estimate = _json(run_dir / "estimation-ai.json", "artifact_missing", "artifact_unreadable", read)
        try:
            result = estimate_ai.check_estimate(estimate, estimate_ai.figures_for(run_dir))
        except (estimate_ai.EstimateInputError, design_ai.DesignInputError) as exc:
            raise NotReady("estimate_invalid", f"{exc.code}: {exc.detail}")
        if not result["ok"]:
            raise NotReady("estimate_invalid", "; ".join(e["code"] for e in result["errors"][:5]))
    if through == "generate":
        # Loaded here, not at import: generate-ai.py loads this module.
        generate_ai = _load("bma_readiness_generate", "generate-ai.py")
        try:
            result = generate_ai.check(run_dir)
        except (generate_ai.GenerateInputError, estimate_ai.EstimateInputError, design_ai.DesignInputError) as exc:
            reason = {"generation_not_found": "artifact_missing", "generation_unreadable": "artifact_unreadable"}.get(exc.code, "generate_invalid")
            raise NotReady(reason, f"{exc.code}: {exc.detail}")
        if not result["ok"]:
            raise NotReady("generate_invalid", "; ".join(e["code"] for e in result["errors"][:5]))
        for rel in ["generation-ai.json"] + result["files"]:
            read[rel] = (run_dir / rel).read_bytes()
    return _ready(status, run_dir, needed, read, through)


def _access_readiness(run_dir: Path) -> dict | None:
    """Surface the access check's result (access-check.py --out access-readiness.json) when it has
    been run in this directory. It is a check artifact, not a phase artifact: optional, never required
    for readiness, and omitted entirely when absent or not the shape the check writes."""
    path = run_dir / "access-readiness.json"
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("check") != "access" or data.get("ok") is not True:
        return None
    # Surface it only when it was computed for the CURRENT design. The access result records the
    # sha256 of the aws-design-ai.json it ran against (null for a --map run); a result whose design
    # has since changed, or one not tied to this design, is stale and must not be read as its status.
    design_sha = data.get("design_sha256")
    try:
        current_design_sha = hashlib.sha256((run_dir / "aws-design-ai.json").read_bytes()).hexdigest()
    except (FileNotFoundError, OSError):
        current_design_sha = None
    if not isinstance(design_sha, str) or design_sha != current_design_sha:
        return None
    return {"path": str(path), "sha256": hashlib.sha256(raw).hexdigest(), "status": data.get("status"),
            "design_sha256": design_sha}


def _ready(status: dict, run_dir: Path, needed: tuple, read: dict[str, bytes], through: str) -> dict:
    artifacts = {f: {"path": str(run_dir / f), "sha256": hashlib.sha256(read[f]).hexdigest()}
                 for f in [f for _, files in needed for f in files] + sorted(k for k in read if "/" in k)}
    result = {"ready": True, "through": through, "migration_id": status["migration_id"], "run_id": status.get("run_id"),
              "initiated_by": status.get("initiated_by"), "artifacts": artifacts}
    access = _access_readiness(run_dir)
    if access is not None:
        result["access_readiness"] = access
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path, help="the bedrock-migration-assessment $MIGRATION_DIR")
    parser.add_argument("--through", choices=THROUGH, required=True, help="the last phase the caller needs")
    args = parser.parse_args(argv)
    try:
        result = check(args.run_dir, args.through)
    except NotReady as exc:
        result = {"ready": False, "through": args.through, "reason": exc.reason, "detail": exc.detail}
    print(json.dumps(result, indent=2))
    return 0 if result["ready"] else 1


if __name__ == "__main__":
    sys.exit(main())
