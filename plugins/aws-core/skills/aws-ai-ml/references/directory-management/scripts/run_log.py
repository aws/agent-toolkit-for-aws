#!/usr/bin/env python3
"""The run-log writer: the only code that appends to `<project-dir>/run-log.jsonl`.

Each event of a run (a job's launch or result, an analysis result, a decision, an
approval, the run parameters, a score) is one JSON object on one line of
`run-log.jsonl`. The file is append-only: a line is never rewritten, and the file
is never rewritten, truncated or reordered. A status change is a new line.

Every entry carries `kind`, `step`, `iteration`, `created_at` and `status`, `arn`
for a `job`, and the fields specific to its kind. The writer also sets `id`,
derived from those fields and unique within the file; an entry is referred to by
its `id`. Paths inside an entry are stored relative to the project directory.
Each line is appended under an exclusive file lock, so writers running at the
same time never interleave lines or reuse an `id`.

Library use (code templates and bundled scripts)::

    from run_log import write_entry, read_entries, latest_entry

    entry_id = write_entry("my-project", kind="job", step="fine-tune-model",
                           iteration=1, status="launched", arn=job_arn,
                           manifest="manifests/training-job.json")

Command line (the agent)::

    python3 run_log.py write --project-dir my-project --kind decision \\
        --step iteration-decision --iteration 2 --status continue \\
        --field reason='"below target"' --field score=0.71
    python3 run_log.py list --project-dir my-project --step evaluate-base-model
    python3 run_log.py list --project-dir my-project --kind job --latest
    python3 run_log.py write --project-dir my-project --kind artifact \\
        --step <step> --iteration 0 --status created \\
        --bind code=my-project/scripts/generation.py
    python3 run_log.py verify --project-dir my-project --entry <id>

`write` prints the new entry's `id`. `--field key=value` parses `value` as JSON
when it can and keeps it as a string otherwise. `--fields-json '{...}'` passes
several fields at once, and `--fields-json -` reads them from stdin.

`write --bind KEY=PATH` (repeatable) binds a local file to the new entry: the writer
reads the file once, in 1 MiB chunks, and records `bindings.KEY` as `{path, sha256,
bytes}`, after the other fields. `path` is stored relative to the project directory
when the file is inside it, the symlinks of its directories resolved (so a working or
project directory reached through a symlink still gives a project-relative path), and
absolute otherwise; a symlinked file is stored as given and hashed by its target's bytes. KEY matches `^[a-z][a-z0-9_]{0,63}$`: no dots, so `list --get
bindings.KEY.sha256` reads one binding. `write` exits 2 and writes nothing on a `--bind`
that is not KEY=PATH, a KEY that breaks the pattern or is given twice, a PATH that is not
an existing regular file, or a `bindings` field passed with `--field` or `--fields-json`;
`write_entry()` and `record_job()` refuse a `bindings` field too, because only the writer
computes one.

`verify --project-dir DIR --entry ID` re-hashes every file the entry binds and prints a
JSON report with `match`, `mismatch` or `missing` per key. It opens the run log and the
bound files for reading only. It exits 0 when every binding matches, 3 when any binding is
`mismatch` or `missing`, 1 when no entry has that id, and 2 when the entry has no
`bindings`, a binding is malformed, or a bound file cannot be read.

Approvals come from the user, so only the command line writes `kind=approval`;
`write_entry()` refuses it.

Stdlib only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, Iterator, List, Optional, Set, Tuple

try:  # POSIX
    import fcntl
except ImportError:  # pragma: no cover - Windows
    fcntl = None  # type: ignore[assignment]
    import msvcrt

RUN_LOG_FILE = "run-log.jsonl"
PLAN_NAMES = ("PLAN.md", os.path.join("specs", "PLAN.md"))

KINDS = ("parameters", "job", "artifact", "analysis", "decision", "approval", "score", "incident")
JOB_STATUSES = ("launched", "completed", "failed", "stopped")
REQUIRED = ("kind", "step", "iteration", "created_at", "status")
#: The entry field `write --bind` fills: {KEY: {"path", "sha256", "bytes"}}, computed by the writer.
BINDINGS = "bindings"
RESERVED = REQUIRED + ("arn", "id") + (BINDINGS,)

_SLUG = re.compile(r"[^a-z0-9]+")
#: A binding's KEY. No dot, because `list --get` splits on dots; no hyphen.
BIND_KEY = re.compile(r"[a-z][a-z0-9_]{0,63}")
_HASH_CHUNK = 1 << 20
_SHA256 = re.compile(r"[0-9a-f]{64}")
#: `verify` exits 3 when a bound file no longer matches its binding, or is missing.
EXIT_MISMATCH = 3
MATCH, MISMATCH, MISSING = "match", "mismatch", "missing"


class RunLogError(ValueError):
    """An entry is missing a required field or has an invalid value."""


class EntryNotFound(LookupError):
    """No entry of the run log has the id asked for."""


def _slug(value: Any) -> str:
    return _SLUG.sub("-", str(value).lower()).strip("-") or "x"


def resolve_project_dir(project_dir: str) -> str:
    """Return the project directory that owns the run log for `project_dir`.

    A project has one run log, beside its PLAN.md. When `project_dir` is a
    subdirectory of a project (such as `iter_2/`), the nearest ancestor that holds
    a `run-log.jsonl` or a PLAN.md is used. When there is none, `project_dir` itself is.
    """
    start = os.path.abspath(project_dir)
    cur = start
    while True:
        if os.path.isfile(os.path.join(cur, RUN_LOG_FILE)) or any(
            os.path.isfile(os.path.join(cur, p)) for p in PLAN_NAMES
        ):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            return start
        cur = parent


def run_log_path(project_dir: str) -> str:
    """Path of the project's `run-log.jsonl`."""
    return os.path.join(resolve_project_dir(project_dir), RUN_LOG_FILE)


def _relativize(value: Any, root: str, given: str) -> Any:
    """Store paths that point inside the project relative to the project directory."""
    if isinstance(value, dict):
        return {k: _relativize(v, root, given) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_relativize(v, root, given) for v in value]
    if not isinstance(value, str) or "://" in value or not value:
        return value
    candidate = None
    if os.path.isabs(value):
        candidate = os.path.normpath(value)
    elif given and not os.path.isabs(given):
        # A relative value is relative to the working directory, as `given` is. It
        # points inside the project when it starts with the project directory's own
        # relative path, which `given` names or, for a subdirectory, contains.
        try:
            rel_root = os.path.relpath(root)
        except ValueError:  # pragma: no cover - Windows, another drive
            rel_root = os.curdir
        if rel_root != os.curdir and os.path.normpath(value).startswith(rel_root + os.sep):
            candidate = os.path.abspath(value)
    if candidate and (candidate == root or candidate.startswith(root + os.sep)):
        return os.path.relpath(candidate, root)
    return value


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _validate(entry: Dict[str, Any]) -> None:
    for key in REQUIRED:
        if entry.get(key) in (None, ""):
            raise RunLogError(f"run-log entry needs `{key}`")
    if entry["kind"] not in KINDS:
        raise RunLogError(f"`kind` must be one of {', '.join(KINDS)}, not {entry['kind']!r}")
    iteration = entry["iteration"]
    if isinstance(iteration, bool) or not isinstance(iteration, int) or iteration < 0:
        raise RunLogError("`iteration` must be a non-negative integer (0 for setup and baseline)")
    if entry["kind"] == "job":
        if not entry.get("arn"):
            raise RunLogError("a `job` entry needs `arn`")
        if entry["status"] not in JOB_STATUSES:
            raise RunLogError(f"a `job` status must be one of {', '.join(JOB_STATUSES)}")


def _id_stem(entry: Dict[str, Any]) -> str:
    return "-".join(
        (
            _slug(entry["kind"]),
            _slug(entry["step"]),
            f"iter{entry['iteration']}",
            _slug(entry["status"]),
        )
    )


def _parse_lines(lines: Iterable[str]) -> Iterator[Dict[str, Any]]:
    """Yield each line that is a JSON object; skip blank or unreadable lines."""
    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


@contextmanager
def _locked(fh) -> Iterator[None]:
    """Hold an exclusive lock on the open run-log file."""
    if fcntl is not None:
        fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
    else:  # pragma: no cover - Windows
        fh.seek(0)
        msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
        try:
            yield
        finally:
            fh.seek(0)
            msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)


def _write(project_dir: str, entry: Dict[str, Any]) -> str:
    root = resolve_project_dir(project_dir)
    entry = {k: _relativize(v, root, project_dir) for k, v in entry.items()}
    entry.setdefault("created_at", _now())
    _validate(entry)
    os.makedirs(root, exist_ok=True)
    path = os.path.join(root, RUN_LOG_FILE)
    stem = _id_stem(entry)
    # "a+" never truncates; every write lands at the end of the file.
    with open(path, "a+", encoding="utf-8") as fh:
        with _locked(fh):
            fh.seek(0)
            text = fh.read()
            taken: Set[str] = {str(e["id"]) for e in _parse_lines(text.splitlines()) if e.get("id")}
            n = 1
            entry_id = stem
            while entry_id in taken:
                n += 1
                entry_id = f"{stem}-{n}"
            line = json.dumps({"id": entry_id, **entry}, sort_keys=False, default=str)
            # A line cut short by an interrupted writer stays as it is; the new line starts fresh.
            prefix = "\n" if text and not text.endswith("\n") else ""
            fh.write(prefix + line + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    return entry_id


def _build(kind, step, iteration, status, arn, fields, bindings=None) -> Dict[str, Any]:
    if BINDINGS in fields:
        raise RunLogError(f"the writer computes {BINDINGS} from --bind; do not pass it")
    clash = sorted(set(fields) & set(RESERVED))
    if clash:
        raise RunLogError(f"pass {', '.join(clash)} as arguments, not as fields")
    entry: Dict[str, Any] = {"kind": kind, "step": step, "iteration": iteration, "status": status}
    if arn:
        entry["arn"] = arn
    entry.update(fields)
    if bindings:
        entry[BINDINGS] = bindings
    return entry


def write_entry(
    project_dir: str,
    *,
    kind: str,
    step: str,
    iteration: int,
    status: str,
    arn: Optional[str] = None,
    **fields: Any,
) -> str:
    """Append one new entry and return its `id`.

    Code never records an approval: `kind="approval"` is refused here and is
    written by the agent through the command line after the user gives it.
    """
    if kind == "approval":
        raise RunLogError(
            "approvals come from the user; the agent records them with the run_log.py CLI"
        )
    return _write(project_dir, _build(kind, step, iteration, status, arn, fields))


def record_job(
    project_dir: str, *, step: str, iteration: int, status: str, arn: str, **fields: Any
) -> str:
    """Shorthand for a `job` entry: a launch (`launched`) or a result."""
    return write_entry(
        project_dir, kind="job", step=step, iteration=iteration, status=status, arn=arn, **fields
    )


def read_entries(project_dir: str, **filters: Any) -> List[Dict[str, Any]]:
    """Return every entry matching `filters` (field == value), in file order (oldest first)."""
    path = run_log_path(project_dir)
    if not os.path.isfile(path):
        return []
    with open(path, encoding="utf-8", errors="replace") as fh:
        entries = list(_parse_lines(fh))
    return [e for e in entries if all(e.get(k) == v for k, v in filters.items() if v is not None)]


def latest_entry(project_dir: str, **filters: Any) -> Optional[Dict[str, Any]]:
    """The newest entry matching `filters`, or None."""
    entries = read_entries(project_dir, **filters)
    return entries[-1] if entries else None


def _hash_file(path: str) -> Tuple[str, int]:
    """The sha256 and the byte count of one read of `path`, in 1 MiB chunks."""
    digest = hashlib.sha256()
    size = 0
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(_HASH_CHUNK), b""):
            digest.update(chunk)
            size += len(chunk)
    return digest.hexdigest(), size


def bind_file(path: str) -> Dict[str, Any]:
    """`{"path", "sha256", "bytes"}` of an existing regular file, `path` made absolute against
    the working directory (a symlink is kept, and its target's bytes are hashed).

    Raises RunLogError when `path` is missing, is not a regular file, or cannot be read."""
    absolute = os.path.abspath(path)
    if not os.path.exists(absolute):
        raise RunLogError(f"cannot bind {path}: no such file")
    if not os.path.isfile(absolute):
        raise RunLogError(f"cannot bind {path}: not a regular file")
    try:
        sha256, size = _hash_file(absolute)
    except OSError as exc:
        raise RunLogError(f"cannot bind {path}: {exc.strerror or exc}") from None
    return {"path": absolute, "sha256": sha256, "bytes": size}


def _malformed(binding: Any) -> bool:
    if not isinstance(binding, dict):
        return True
    path, sha256, size = binding.get("path"), binding.get("sha256"), binding.get("bytes")
    return (
        not (isinstance(path, str) and path)
        or not (isinstance(sha256, str) and _SHA256.fullmatch(sha256))
        or isinstance(size, bool)
        or not isinstance(size, int)
        or size < 0
    )


def verify_entry(project_dir: str, entry_id: str) -> Dict[str, Any]:
    """Re-hash every file the entry `entry_id` binds; read-only.

    Returns `{"entry", "status", "bindings": {KEY: {"path", "status", "expected_sha256",
    "actual_sha256", "expected_bytes", "actual_bytes"}}}`. A key's status is `match` (sha256
    and bytes equal), `mismatch` (either differs) or `missing` (no regular file at the path,
    `actual_*` None); the top-level status is `mismatch` when any key is not `match`. A
    relative path is read against the project directory. Raises EntryNotFound when no entry
    has the id, and RunLogError when it has no `bindings`, a binding is malformed, or a bound
    file cannot be read."""
    root = resolve_project_dir(project_dir)
    entry = next(iter(read_entries(project_dir, id=entry_id)), None)
    if entry is None:
        raise EntryNotFound(f"no entry has id {entry_id!r}")
    bindings = entry.get(BINDINGS)
    if not isinstance(bindings, dict) or not bindings:
        raise RunLogError(
            f"entry {entry_id} has no `{BINDINGS}`; only an entry written with --bind binds files"
        )
    bad = sorted(str(key) for key, binding in bindings.items() if _malformed(binding))
    if bad:
        raise RunLogError(
            f"entry {entry_id}: `{BINDINGS}` {', '.join(bad)} is not a {{path, sha256, bytes}} binding"
        )
    report: Dict[str, Any] = {}
    for key, binding in bindings.items():
        stored = binding["path"]
        path = stored if os.path.isabs(stored) else os.path.join(root, stored)
        actual_sha256 = actual_bytes = None
        status = MISSING
        if os.path.isfile(path):
            try:
                actual_sha256, actual_bytes = _hash_file(path)
            except OSError as exc:
                raise RunLogError(
                    f"entry {entry_id}: cannot read `{BINDINGS}.{key}` {stored}: "
                    f"{exc.strerror or exc}"
                ) from None
            same = (actual_sha256, actual_bytes) == (binding["sha256"], binding["bytes"])
            status = MATCH if same else MISMATCH
        report[key] = {
            "path": stored,
            "status": status,
            "expected_sha256": binding["sha256"],
            "actual_sha256": actual_sha256,
            "expected_bytes": binding["bytes"],
            "actual_bytes": actual_bytes,
        }
    overall = MATCH if all(item["status"] == MATCH for item in report.values()) else MISMATCH
    return {"entry": entry_id, "status": overall, "bindings": report}


# --------------------------------------------------------------------------
# command line
# --------------------------------------------------------------------------


def _parse_value(raw: str) -> Any:
    try:
        return json.loads(raw)
    except ValueError:
        return raw


#: `--fields-json -` reads the fields object from stdin.
STDIN = "-"


def _read_fields_json(fields_json: str) -> str:
    """The JSON text `--fields-json` names: the argument itself, or stdin for `-`."""
    if fields_json != STDIN:
        return fields_json
    text = sys.stdin.read()
    if not text.strip():
        raise RunLogError("--fields-json -: stdin is empty; pipe the fields object in")
    return text


def _parse_fields(pairs: Iterable[str], fields_json: Optional[str]) -> Dict[str, Any]:
    fields: Dict[str, Any] = {}
    if fields_json:
        text = _read_fields_json(fields_json)
        try:
            loaded = json.loads(text)
        except ValueError as exc:
            raise RunLogError(f"--fields-json is not JSON ({exc})") from None
        if not isinstance(loaded, dict):
            raise RunLogError("--fields-json must be a JSON object")
        fields.update(loaded)
    for pair in pairs:
        key, sep, raw = pair.partition("=")
        if not sep or not key:
            raise RunLogError(f"--field needs key=value, got {pair!r}")
        fields[key] = _parse_value(raw)
    return fields


def _through_project(path: str, root: str) -> str:
    """`path` (absolute) re-rooted on the project directory `root` when the directory that holds
    it resolves inside the project only once symlinks are followed, so that `_relativize` stores
    it project-relative; otherwise `path` itself. Only the directories are resolved: a
    symlinked file keeps its own name."""
    if path == root or path.startswith(root + os.sep):
        return path
    real_root = os.path.realpath(root)
    real_dir = os.path.realpath(os.path.dirname(path))
    if real_dir == real_root or real_dir.startswith(real_root + os.sep):
        inside = os.path.relpath(os.path.join(real_dir, os.path.basename(path)), real_root)
        return os.path.join(root, inside)
    return path


def _parse_binds(pairs: Iterable[str], project_dir: str) -> Optional[Dict[str, Dict[str, Any]]]:
    """The `bindings` of `--bind KEY=PATH` pairs, keys in the order given; None for none.

    Every pair is checked before any file is read. A path inside the project reached through a
    symlinked directory is re-rooted on the project directory (`_through_project`)."""
    named: List[Tuple[str, str]] = []
    for pair in pairs:
        key, sep, path = pair.partition("=")
        if not sep or not key or not path:
            raise RunLogError(f"--bind needs KEY=PATH, got {pair!r}")
        if not BIND_KEY.fullmatch(key):
            raise RunLogError(
                f"--bind key {key!r} must match ^{BIND_KEY.pattern}$ (no dots or hyphens)"
            )
        if key in dict(named):
            raise RunLogError(f"--bind key {key!r} is given twice")
        named.append((key, path))
    root = resolve_project_dir(project_dir) if named else ""
    bindings = {key: bind_file(path) for key, path in named}
    for binding in bindings.values():
        binding["path"] = _through_project(binding["path"], root)
    return bindings or None


def _get_dotted(entry: Dict[str, Any], dotted: str) -> Any:
    """The field of `entry` at a dotted path (a numeric segment indexes a list).

    Raises KeyError when the entry lacks it."""
    cur: Any = entry
    for seg in dotted.split("."):
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(cur, list) and seg.isdigit() and int(seg) < len(cur):
            cur = cur[int(seg)]
        else:
            raise KeyError(dotted)
    return cur


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Append or list run-log entries.")
    sub = parser.add_subparsers(dest="command", required=True)

    w = sub.add_parser("write", help="append one new entry; prints its id")
    w.add_argument("--project-dir", required=True)
    w.add_argument("--kind", required=True, choices=KINDS)
    w.add_argument("--step", required=True)
    w.add_argument("--iteration", required=True, type=int)
    w.add_argument("--status", required=True)
    w.add_argument("--arn")
    w.add_argument("--field", action="append", default=[], metavar="KEY=VALUE")
    w.add_argument(
        "--fields-json", metavar="JSON", help="a JSON object of fields, or - to read it from stdin"
    )
    w.add_argument(
        "--bind",
        action="append",
        default=[],
        metavar="KEY=PATH",
        help="bind a local file to the entry, repeatable: the writer reads PATH (an existing "
        "regular file) and records bindings.KEY = {path, sha256, bytes}; KEY matches "
        f"^{BIND_KEY.pattern}$. A malformed or repeated --bind, a PATH that is not a regular "
        f"file, or a {BINDINGS} field passed another way exits 2 and writes nothing",
    )

    vf = sub.add_parser(
        "verify",
        help="re-hash the files one entry binds and report match, mismatch "
        "or missing per key; writes nothing",
        epilog="Prints {entry, status, bindings: {KEY: {path, status, expected_sha256, "
        "actual_sha256, expected_bytes, actual_bytes}}}. Exits 0 when every binding "
        f"matches, {EXIT_MISMATCH} when any is mismatch or missing, 1 when no entry has "
        f"the id, 2 when the entry has no {BINDINGS}, a binding is malformed or a bound "
        "file cannot be read.",
    )
    vf.add_argument("--project-dir", required=True)
    vf.add_argument(
        "--entry", required=True, metavar="ID", help="the id of the entry whose files to re-hash"
    )

    ls = sub.add_parser("list", help="print matching entries as JSON, oldest first")
    ls.add_argument("--project-dir", required=True)
    ls.add_argument("--id")
    ls.add_argument("--kind")
    ls.add_argument("--step")
    ls.add_argument("--iteration", type=int)
    ls.add_argument("--status")
    ls.add_argument("--latest", action="store_true", help="print only the newest match")
    ls.add_argument(
        "--get",
        metavar="DOTTED",
        help="print only this dotted field of the single match (with --id, or the "
        "newest with --latest) as JSON; exits 1 when no entry matches or the "
        "field is absent, 2 when several match without --latest",
    )

    args = parser.parse_args(argv)
    try:
        if args.command == "write":
            fields = _parse_fields(args.field, args.fields_json)
            bindings = _parse_binds(args.bind, args.project_dir)
            entry = _build(
                args.kind, args.step, args.iteration, args.status, args.arn, fields, bindings
            )
            print(_write(args.project_dir, entry))
            return 0
        if args.command == "verify":
            try:
                report = verify_entry(args.project_dir, args.entry)
            except EntryNotFound as exc:
                print(f"run_log: verify: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(report, indent=2))
            return 0 if report["status"] == MATCH else EXIT_MISMATCH
        entries = read_entries(
            args.project_dir,
            id=args.id,
            kind=args.kind,
            step=args.step,
            iteration=args.iteration,
            status=args.status,
        )
        if args.latest:
            entries = entries[-1:]
        if args.get:
            if len(entries) > 1:
                print(
                    f"run_log: --get: {len(entries)} entries match; narrow them with --id or "
                    "pass --latest",
                    file=sys.stderr,
                )
                return 2
            if not entries:
                print("run_log: --get: no entry matches", file=sys.stderr)
                return 1
            try:
                value = _get_dotted(entries[0], args.get)
            except KeyError:
                print(
                    f"run_log: --get: entry {entries[0].get('id')} has no `{args.get}`",
                    file=sys.stderr,
                )
                return 1
            print(json.dumps(value, indent=2))
            return 0
        print(json.dumps(entries, indent=2))
        return 0
    except (RunLogError, ValueError) as exc:
        print(f"run_log: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
