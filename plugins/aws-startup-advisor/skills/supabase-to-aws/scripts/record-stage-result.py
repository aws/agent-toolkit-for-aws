#!/usr/bin/env python3
"""Record evidence for a migration stage into its results file, atomically.

Each stage writes one results file in the migration directory:
  mobilize-results.json, migrate-results.json, modernize-results.json
The stage report is built only from that file, so evidence is recorded here
as each step finishes instead of being reconstructed from memory at the end.

Usage (exactly one operation per call):
  python3 record-stage-result.py --migration-dir DIR --stage STAGE --set PATH JSON
  python3 record-stage-result.py --migration-dir DIR --stage STAGE --append PATH JSON
  python3 record-stage-result.py --migration-dir DIR --stage STAGE --upsert PATH FIELD JSON
Each operation also has a file variant that reads the JSON value from a file:
  --set-file PATH FILE, --append-file PATH FILE, --upsert-file PATH FIELD FILE
PATH is dotted keys with array indexes, for example resources[0].state.
--upsert replaces the row of the array at PATH whose FIELD equals the new
row's FIELD, and appends the row when there is none.

Behaviour:
  - A missing results file is created from a skeleton (.phase-status.json
    gives the run id).
  - A lock file is held while writing. A lock older than 30 seconds, left by
    a killed process, is taken over. The write goes to a temporary file in
    the same directory, is fsynced, then replaces the results file, so a
    failure leaves the old file untouched.
  - generated_at is refreshed on every write. recorded_at is stamped on every
    verified or failed row that has no recorded_at (a not checked or not verified
    live row carries a reason instead), except incident rows (an incident carries
    its own time in `at`). The environment
    variable STAGE_RECORD_NOW (ISO 8601 UTC) overrides the clock for tests.
  - Nothing is written when the stage is unknown, the JSON is invalid, a key
    is named like a secret, or a value looks like a secret. The exit code is 2.

Exit 0 and print "RECORDED <stage> <path>". Standard library only. No network.
"""
from __future__ import annotations

import argparse
import datetime
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any, List, Tuple

HERE = Path(__file__).resolve().parent
LOCK_TRIES = 100
LOCK_WAIT_SECONDS = 0.05
STALE_LOCK_SECONDS = 30


class RecordError(Exception):
    """A rejection. Nothing has been written."""


def _load(name: str, path: Path) -> Any:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RecordError(f"cannot load {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _model() -> Any:
    return _load("stage_report_model_for_record", HERE / "stage-report-model.py")


def _scan_secrets(name: str, text: str) -> List[str]:
    validator = _load("validate_supabase_plan_for_record", HERE / "validate-supabase-migration-plan.py")
    return list(validator.scan_secrets(name, _model().mask_secret_arn_names(text)))


# --------------------------------------------------------------------------- paths

_TOKEN_RE = re.compile(r"^([A-Za-z_][A-Za-z0-9_\-]*)((?:\[\d+\])*)$")


def parse_path(path: str) -> List[Any]:
    """'resources[0].state' -> ['resources', 0, 'state']."""
    if not path or path.strip() != path:
        raise RecordError("PATH is empty")
    parts: List[Any] = []
    for segment in path.split("."):
        match = _TOKEN_RE.match(segment)
        if not match:
            raise RecordError(f"PATH segment '{segment}' is not a key with optional [index]")
        parts.append(match.group(1))
        for idx in re.findall(r"\[(\d+)\]", match.group(2)):
            parts.append(int(idx))
    return parts


def _step(container: Any, key: Any, create: bool, next_key: Any) -> Any:
    if isinstance(key, int):
        if not isinstance(container, list):
            raise RecordError("PATH indexes into something that is not an array")
        if key >= len(container):
            raise RecordError(f"PATH index [{key}] is out of range")
        return container[key]
    if not isinstance(container, dict):
        raise RecordError(f"PATH key '{key}' is applied to something that is not an object")
    if key not in container or container[key] is None:
        if not create:
            raise RecordError(f"PATH key '{key}' does not exist")
        container[key] = [] if isinstance(next_key, int) else {}
    return container[key]


def _walk_to_parent(doc: Any, parts: List[Any]) -> Tuple[Any, Any]:
    node = doc
    for i, key in enumerate(parts[:-1]):
        node = _step(node, key, True, parts[i + 1])
    return node, parts[-1]


def _get(parent: Any, last: Any) -> Any:
    if isinstance(last, int):
        if not isinstance(parent, list) or last >= len(parent):
            raise RecordError(f"PATH index [{last}] is out of range")
        return parent[last]
    if not isinstance(parent, dict):
        raise RecordError(f"PATH key '{last}' is applied to something that is not an object")
    return parent.get(last)


def _put(parent: Any, last: Any, value: Any) -> None:
    if isinstance(last, int):
        if not isinstance(parent, list) or last >= len(parent):
            raise RecordError(f"PATH index [{last}] is out of range")
        parent[last] = value
    else:
        if not isinstance(parent, dict):
            raise RecordError(f"PATH key '{last}' is applied to something that is not an object")
        parent[last] = value


def apply_set(doc: Any, path: str, value: Any) -> None:
    parent, last = _walk_to_parent(doc, parse_path(path))
    _put(parent, last, value)


def _array_at(doc: Any, path: str) -> List[Any]:
    parent, last = _walk_to_parent(doc, parse_path(path))
    current = _get(parent, last)
    if current is None:
        current = []
        _put(parent, last, current)
    if not isinstance(current, list):
        raise RecordError(f"PATH '{path}' is not an array")
    return current


def apply_append(doc: Any, path: str, value: Any) -> None:
    _array_at(doc, path).append(value)


def apply_upsert(doc: Any, path: str, field: str, value: Any) -> None:
    if not isinstance(value, dict) or field not in value:
        raise RecordError(f"the row must be an object that has the field '{field}'")
    rows = _array_at(doc, path)
    for i, row in enumerate(rows):
        if isinstance(row, dict) and row.get(field) == value[field]:
            rows[i] = value
            return
    rows.append(value)


# --------------------------------------------------------------------------- checks


def check_keys(value: Any, model: Any, where: str = "value") -> None:
    key_re = re.compile(model.SECRET_KEY_RE, re.IGNORECASE)
    if isinstance(value, dict):
        for key, child in value.items():
            if key_re.search(str(key)):
                raise RecordError(f"the key '{key}' is named like a secret; record names and status only")
            check_keys(child, model, f"{where}.{key}")
    elif isinstance(value, list):
        for i, child in enumerate(value):
            check_keys(child, model, f"{where}[{i}]")


def check_path_keys(path_parts: List[Any], model: Any) -> None:
    key_re = re.compile(model.SECRET_KEY_RE, re.IGNORECASE)
    for part in path_parts:
        if isinstance(part, str) and key_re.search(part):
            raise RecordError(f"the key '{part}' is named like a secret; record names and status only")


def check_secrets(value: Any) -> None:
    text = json.dumps(value, ensure_ascii=False, indent=2)
    findings = _scan_secrets("the recorded value", text)
    if findings:
        raise RecordError(findings[0])


# --------------------------------------------------------------------------- state


def now_iso() -> str:
    override = os.environ.get("STAGE_RECORD_NOW", "").strip()
    if override:
        return override
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise RecordError(f"{path.name} is not valid JSON: {exc.msg}")


def skeleton(stage: str, migration_dir: Path, model: Any) -> dict:
    run_id = migration_dir.name
    status_path = migration_dir / ".phase-status.json"
    if status_path.is_file():
        try:
            data = _read_json(status_path)
            if isinstance(data, dict) and isinstance(data.get("migration_id"), str):
                run_id = data["migration_id"]
        except RecordError:
            pass
    project = "unknown"
    inventory = migration_dir / "source-inventory.json"
    if inventory.is_file():
        try:
            data = _read_json(inventory)
            ref = data.get("project", {}).get("ref") if isinstance(data, dict) else None
            if isinstance(ref, str) and ref:
                project = ref
        except (RecordError, AttributeError):
            pass
    doc: dict = {
        "schema_version": model.SCHEMA_VERSION,
        "stage": stage,
        "run_id": run_id,
        "project": project,
        "generated_at": now_iso(),
    }
    if stage == "mobilize":
        doc.update({"resources": [], "connectivity_checks": []})
    elif stage == "migrate":
        doc.update({"tables": [], "source_cleanup": []})
    else:
        doc.update({"checklist": [], "decommission": []})
    doc.update({"incidents": [], "open_items": []})
    return doc


def stamp(value: Any, model: Any, stamp_time: str) -> None:
    if isinstance(value, dict):
        if value.get("status") in model.STATUS_NEEDS_SOURCE and not value.get("recorded_at"):
            value["recorded_at"] = stamp_time
        for key, child in value.items():
            # An incident row carries its own time (`at`); the schema has no recorded_at for it.
            if key != "incidents":
                stamp(child, model, stamp_time)
    elif isinstance(value, list):
        for child in value:
            stamp(child, model, stamp_time)


# --------------------------------------------------------------------------- writing


def _remove_stale_lock(lock_path: Path) -> bool:
    """Remove a lock left by a killed writer. A write holds the lock for milliseconds."""
    try:
        age = time.time() - lock_path.stat().st_mtime
        if age < STALE_LOCK_SECONDS:
            return False
        lock_path.unlink()
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def _acquire_lock(lock_path: Path) -> None:
    for _ in range(LOCK_TRIES):
        try:
            fd = os.open(str(lock_path), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            if not _remove_stale_lock(lock_path):
                time.sleep(LOCK_WAIT_SECONDS)
            continue
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
        return
    raise RecordError(
        f"{lock_path.name} is held by another writer; try again. If no other run is recording, "
        f"delete {lock_path} (a lock older than {STALE_LOCK_SECONDS} seconds is taken over automatically)"
    )


def _write_atomic(target: Path, text: str) -> None:
    tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            tmp.unlink()
        except FileNotFoundError:
            pass
        raise


def record(migration_dir: Path, stage: str, op: str, path: str, value: Any, field: str = "") -> Path:
    """Apply one operation and write the results file. Raises RecordError with nothing written."""
    model = _model()
    if stage not in model.STAGES:
        raise RecordError(f"unknown stage '{stage}'")
    if not migration_dir.is_dir():
        raise RecordError(f"migration directory not found: {migration_dir}")
    parts = parse_path(path)
    check_path_keys(parts, model)
    check_keys(value, model)
    check_secrets(value)

    target = migration_dir / model.RESULTS_FILES[stage]
    lock_path = migration_dir / f".{target.name}.lock"
    _acquire_lock(lock_path)
    try:
        if target.exists():
            doc = _read_json(target)
            if not isinstance(doc, dict):
                raise RecordError(f"{target.name} is not a JSON object")
            if doc.get("stage") not in (None, stage):
                raise RecordError(f"{target.name} belongs to stage '{doc.get('stage')}'")
        else:
            doc = skeleton(stage, migration_dir, model)
        if op == "set":
            apply_set(doc, path, value)
        elif op == "append":
            apply_append(doc, path, value)
        elif op == "upsert":
            apply_upsert(doc, path, field, value)
        else:
            raise RecordError(f"unknown operation '{op}'")
        stamp_time = now_iso()
        stamp(doc, model, stamp_time)
        doc["generated_at"] = stamp_time
        check_keys(doc, model)
        text = json.dumps(doc, indent=2, ensure_ascii=False) + "\n"
        _write_atomic(target, text)
    finally:
        try:
            lock_path.unlink()
        except FileNotFoundError:
            pass
    return target


# --------------------------------------------------------------------------- CLI


def _json_arg(raw: str) -> Any:
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        raise RecordError(f"the value is not valid JSON: {exc.msg}")


def _json_file(raw: str) -> Any:
    path = Path(raw)
    if not path.is_file():
        raise RecordError(f"value file not found: {raw}")
    return _json_arg(path.read_text(encoding="utf-8"))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Record stage evidence into the results file.")
    parser.add_argument("--migration-dir", required=True)
    parser.add_argument("--stage", required=True, choices=("mobilize", "migrate", "modernize"))
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--set", nargs=2, metavar=("PATH", "JSON"))
    group.add_argument("--append", nargs=2, metavar=("PATH", "JSON"))
    group.add_argument("--upsert", nargs=3, metavar=("PATH", "FIELD", "JSON"))
    group.add_argument("--set-file", nargs=2, metavar=("PATH", "FILE"))
    group.add_argument("--append-file", nargs=2, metavar=("PATH", "FILE"))
    group.add_argument("--upsert-file", nargs=3, metavar=("PATH", "FIELD", "FILE"))
    return parser


def main(argv: List[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        field = ""
        if args.set:
            op, path, value = "set", args.set[0], _json_arg(args.set[1])
        elif args.append:
            op, path, value = "append", args.append[0], _json_arg(args.append[1])
        elif args.upsert:
            op, path, field, value = "upsert", args.upsert[0], args.upsert[1], _json_arg(args.upsert[2])
        elif args.set_file:
            op, path, value = "set", args.set_file[0], _json_file(args.set_file[1])
        elif args.append_file:
            op, path, value = "append", args.append_file[0], _json_file(args.append_file[1])
        else:
            op, path, field, value = "upsert", args.upsert_file[0], args.upsert_file[1], _json_file(args.upsert_file[2])
        target = record(Path(args.migration_dir), args.stage, op, path, value, field)
    except RecordError as exc:
        print(f"REJECTED {exc}", file=sys.stderr)
        return 2
    print(f"RECORDED {args.stage} {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
