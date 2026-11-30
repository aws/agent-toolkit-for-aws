#!/usr/bin/env python3
"""Make the mechanical changes that a RabbitMQ 4.3 definitions export needs for Amazon MQ.

Usage:
  python3 -I convert_rabbitmq_definitions.py <export.json> -o <dir>/definitions.json
      --changes <dir>/definitions-changes.json [--target-instance <mq.m7g.size>]
      [--quorum <file>] [--admin-user <name>]
Exit codes: 0 = converted, 2 = the input is unreadable, too large or the wrong shape, an option
or an output path is bad, the run is interrupted, Python is older than 3.10, or an unexpected
error; 120 = a failed run whose usage or FATAL: line stderr could not take.

Inputs: the export comes from rabbitmqctl export_definitions or GET /api/definitions on the
source cluster. The --quorum file names the queues to make quorum queues, one per line as
<vhost>/<queue>, or as <vhost><TAB><queue> when a name holds a /; spaces count as part of a
name, and only a line that matches no queue is retried with its outer spaces trimmed. /<queue>
is a queue in the default vhost. Blank lines and lines that start with # are
skipped. --admin-user is the broker admin name that CreateBroker uses. --target-instance is
the HostInstanceType, whose Amazon MQ default max-length the policy edits copy.
Without it they hold CHANGE_ME_max_length.

Outputs: definitions.json for POST /api/definitions, and definitions-changes.json, which holds
{source, output, options, summary, changes}; output.sha256 is the sha256 of the
definitions.json written with it. Each change has an action (removed, changed, added,
placeholder, decision or kept), a rule, the object and its vhost and name, and for a changed
field its key, from and to. references/rabbitmq-source.md explains each rule. Policies get its
policy rules 1 to 6, and each vhost other than / gets a rule 7 decision entry. A queue that
policies with different definitions match at the same top priority gets a policy-tie decision. A
queue that sets x-dead-letter-exchange under a byte-only policy given reject-publish gets a
byte-limit-queue-dlx decision naming that policy. The converter
refuses nothing because of what the export holds. The validator reports what blocks the import.

Safety: deterministic and local, with no network, environment or subprocess access. The export
is capped at 10 MiB and 64 levels of nesting, must be UTF-8, and may not hold NaN, Infinity, a
number too large for a float or an integer of more than 4300 digits. Of a user, only the name,
tags and limits are copied, and a password hash becomes a CHANGE_ME_<user> password.
Parameters, global parameters and operator policies are never copied, except vhost limits that
hold only whole-number max-connections and max-queues, and no change entry holds their values.
Queue, exchange and binding arguments, policy definitions apart from the rule 1 to 6 edits,
vhost metadata, user tags and user limits are copied as the export has them. No output may name
or link to an input, and an existing output must be a regular file or a symlink, and not another
user's file in a sticky folder this user does not own, which the rename could not replace. Each
output is first written as a new file beside it, named .<output name>.<random>.tmp, with mode
0600 on POSIX, and only when both are written are they renamed over the outputs, so an older
output or a symlink there is replaced, never written through. An output path that lstat cannot
check, for a reason other than that nothing is there, such as a folder that cannot be searched,
stops the run before any write. Before the renames each older output is kept beside it as a hard
link, .<output name>.<random>.bak, and success removes it. A failed run changes no file: a bad
option, a refused output path, a bad input, an error while writing, linking or renaming, or a
stop signal (Ctrl-C, SIGTERM, SIGHUP or SIGQUIT) leaves the older outputs as they were and
removes the new files. If the second rename fails after the first, the first is undone: the
older -o is put back from its backup, or, when there was no older -o, the new one is removed.
The exceptions are SIGKILL and any other fatal signal that convert does not handle, a crash or a
power loss (below), and a cleanup that itself fails, which the FATAL: line names: a .tmp or .bak
file that may not have been removed ("left, safe to remove: <file> in <folder>", or, when this
user may not remove it, "left, and this user cannot remove: <file> in <folder> (who can)"), a
new -o where there was none that cannot be removed, or an older output that cannot be put back,
which is then the .bak file it names. Every file and folder name in a FATAL: or WARNING: line is
in double quotes, with a control or separator character, a quote or a backslash escaped. The
stop signals stop the run with exit 2 until both new files are written, and are ignored from
then on until the process exits; the run then exits 0 unless a backup link or a rename fails. A
signal that comes just before they are ignored can still stop the run, with exit 2. A stop
signal that is ignored at start stays ignored, as SIGHUP is under nohup and Ctrl-C is in a
background job of a non-interactive shell. A signal that comes before convert sets its handlers,
as it starts, changes no file and ends it as the signal does. A bad option prints the usage; any
other failure prints one FATAL: line on stderr, which quotes no value from the inputs. If stderr
cannot take the usage or the FATAL: line, as on a full disk, the exit code is 120; with no
stderr at all (fd 2 closed at start), the FATAL: line is dropped. After an exit 2, use neither
output. Exit 0 means both outputs are replaced, even if the summary line cannot be written to
stdout, or the WARNING: line to stderr that names a .bak file success could not remove. SIGKILL,
another fatal signal convert does not handle, a crash or a power loss during the run can leave
.tmp or .bak files, and during the renames a new -o with the older changes file. Another process
that writes to the output folders during the run is not supported: a file it creates at an
output path between convert's last check and its rename is replaced, and if the run then fails,
removed as the new output. A file name of -o or --changes longer than the file-name limit minus
22 bytes (233 bytes under a 255-byte limit) fails, because of the temp and backup names, and a
rerun over older outputs needs a file system with hard links.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import json
import math
import os
import re
import signal
import stat
import sys
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any, TextIO, cast

if sys.version_info < (3, 10):  # noqa: UP036 - the skill counts an older Python as no Python
    print(
        f"FATAL: this script needs Python 3.10 or later, not {sys.version.split()[0]}",
        file=sys.stderr,
    )
    sys.exit(2)

MAX_EXPORT_BYTES = 10 * 1024 * 1024
MAX_SIDE_BYTES = 1024 * 1024
MAX_DEPTH = 64
HEADER_KEYS = (
    "rabbit_version",
    "rabbitmq_version",
    "product_name",
    "product_version",
    "rabbitmq_definition_format",
    "original_cluster_name",
    "explanation",
)
SHAPE: dict[str, tuple[dict[str, type], dict[str, type]]] = {
    "users": ({"name": str}, {"password_hash": str, "password": str, "hashing_algorithm": str}),
    "vhosts": ({"name": str}, {"default_queue_type": str, "metadata": dict}),
    "permissions": ({"user": str, "vhost": str}, {}),
    "topic_permissions": ({"user": str, "vhost": str}, {"exchange": str}),
    "parameters": ({"component": str, "name": str}, {"vhost": str}),
    "global_parameters": ({"name": str}, {}),
    "policies": (
        {"name": str, "pattern": str, "definition": dict},
        {"vhost": str, "apply-to": str},
    ),
    "operator_policies": (
        {"name": str},
        {"vhost": str, "pattern": str, "apply-to": str, "definition": dict},
    ),
    "queues": (
        {"name": str},
        {
            "vhost": str,
            "type": str,
            "durable": bool,
            "auto_delete": bool,
            "exclusive": bool,
            "arguments": dict,
        },
    ),
    "exchanges": ({"name": str}, {"vhost": str, "arguments": dict}),
    "bindings": (
        {"source": str, "destination": str, "destination_type": str},
        {"vhost": str, "routing_key": str, "arguments": dict},
    ),
}
KINDS = {str: "a string", bool: "true or false", dict: "an object"}
ACTIONS = ("removed", "changed", "added", "placeholder", "decision", "kept")
DEFAULT_MAX_LENGTH = {
    "mq.m7g.medium": 500_000,
    "mq.m7g.large": 8_000_000,
    "mq.m7g.xlarge": 9_000_000,
    "mq.m7g.2xlarge": 10_000_000,
    "mq.m7g.4xlarge": 12_000_000,
    "mq.m7g.8xlarge": 20_000_000,
    "mq.m7g.12xlarge": 30_000_000,
    "mq.m7g.16xlarge": 40_000_000,
}
MAX_LENGTH_PLACEHOLDER = "CHANGE_ME_max_length"
# the signals that stop a run until both new files are written, and are ignored from then on
STOP_SIGNALS = tuple(
    getattr(signal, n) for n in ("SIGINT", "SIGTERM", "SIGHUP", "SIGQUIT") if hasattr(signal, n)
)
# lstat errors that mean nothing is at an output path
ABSENT = (errno.ENOENT, errno.ENOTDIR)
DEFAULT_OVERFLOW = "reject-publish"
DLX_OVERFLOW = "reject-publish-dlx"
# RabbitMQ's own default, which a policy with its own length limit and no overflow had on the
# source, and what a quorum queue does under reject-publish-dlx.
SOURCE_OVERFLOW = "drop-head"
LENGTH_KEYS = {"x-max-length", "x-max-length-bytes"}
CMQ_POLICY_KEYS = {
    "ha-mode",
    "ha-sync-mode",
    "ha-params",
    "ha-promote-on-shutdown",
    "ha-promote-on-failure",
}
FEDERATION_POLICY_KEYS = {"federation-upstream", "federation-upstream-set"}
HANDLED_POLICY_KEYS = {"queue-mode", "queue-master-locator"} | FEDERATION_POLICY_KEYS
QUEUE_APPLY_TO = ("all", "queues", "quorum_queues", "classic_queues")
QUORUM_APPLY_TO = ("all", "queues", "quorum_queues")
SUPPORTED_TAGS = ("administrator", "management", "monitoring", "policymaker")
SECRET_FIELDS = ("password_hash", "password", "hashing_algorithm")
LINK_COMPONENTS = ("shovel", "federation-upstream", "federation-upstream-set")
DROPPED_GLOBALS = ("cluster_name", "internal_cluster_id")
RESERVED_USER_MARK = "AWS-OWNED-DO-NOT-DELETE"
ADMIN_USER_RE = re.compile(r"[A-Za-z0-9._-]{2,100}")
USER_FIELDS = ("name", "tags", "limits")
LIMIT_KEYS = ("max-connections", "max-queues")
PLACEHOLDER_CHARS = re.compile(r"[^A-Za-z0-9_]")
PARAMETER_FIELDS = ("vhost", "component", "name", "value")
BINDING_FIELDS = ("vhost", "source", "destination", "destination_type", "routing_key")
BUILTIN_EXCHANGES = (
    "amq.direct",
    "amq.topic",
    "amq.fanout",
    "amq.headers",
    "amq.match",
    "amq.rabbitmq.trace",
)
TRACE_EXCHANGE = "amq.rabbitmq.trace"
LOG_EXCHANGE = "amq.rabbitmq.log"
EVENT_EXCHANGE = "amq.rabbitmq.event"
QUEUE_TYPE_KEY = "arguments.x-queue-type"
TYPE_ALIASES = {
    "rabbit_classic_queue": "classic",
    "rabbit_quorum_queue": "quorum",
    "rabbit_stream_queue": "stream",
}
SESSION_QUEUE_PREFIXES = {
    "mqtt-subscription-": "mqtt-queue",
    "mqtt-will-": "mqtt-queue",
    "stomp-subscription-": "stomp-queue",
}
SURROGATE = re.compile("[\ud800-\udfff]")
CREATE_FLAGS = (
    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
)


class InputError(ValueError):
    pass


def keeps_drop_head(d: dict[str, Any]) -> bool:
    """Whether a source policy definition with no overflow of its own keeps drop-head, decided
    before default_limit adds a max-length. RabbitMQ applies one overflow to both length limits.
    With its own max-length (count) limit, the policy dropped the oldest messages at that limit
    on the source, so drop-head keeps that. With only max-length-bytes and a dead-letter-exchange,
    drop-head dead-letters the oldest messages at either limit instead of discarding them, while
    reject-publish would reject new publishes at the source's own byte limit, which a publisher
    without confirms loses silently. With only max-length-bytes and no dead-letter-exchange,
    drop-head would discard the oldest messages at the count limit convert adds, so the policy
    gets reject-publish, which rejects at both limits."""
    if "max-length" in d:
        return True
    return "max-length-bytes" in d and "dead-letter-exchange" in d


def byte_only_without_dlx(d: dict[str, Any]) -> bool:
    """A source policy definition with max-length-bytes, no max-length and no dead-letter-exchange:
    convert gives it reject-publish (keeps_drop_head), so a queue under it that sets its own
    x-dead-letter-exchange, whose oldest messages the source dead-lettered at the byte limit, now
    rejects publishes there (byte_limit_decisions)."""
    return "max-length-bytes" in d and "max-length" not in d and "dead-letter-exchange" not in d


def quorum_dlx_overflow(d: dict[str, Any]) -> str:
    """The overflow for the quorum copy of a reject-publish-dlx policy, decided on the source
    definition before default_limit adds a max-length: drop-head (what a quorum queue did at the
    source's own limit) when keeps_drop_head(d) and the policy has no at-least-once
    dead-lettering, which needs reject-publish; otherwise reject-publish, so a limit convert adds
    never discards the oldest messages."""
    if keeps_drop_head(d) and d.get("dead-letter-strategy") != "at-least-once":
        return SOURCE_OVERFLOW
    return DEFAULT_OVERFLOW


def refuse_constant(name: str) -> Any:
    raise InputError(f"the export is not valid JSON: {name} is not allowed")


def finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise InputError("refused: the export holds a number too large for a float")
    return value


def read_text(path: str, limit: int, what: str) -> tuple[bytes, str]:
    try:
        with open(path, "rb") as f:
            data = f.read(limit + 1)
    except OSError as e:
        raise InputError(f"cannot read the {what}: {e.strerror}") from e
    if len(data) > limit:
        raise InputError(f"the {what} is too large (limit {limit} bytes)")
    try:
        return data, data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise InputError(f"the {what} is not UTF-8 text") from e


def check_depth(doc: Any) -> None:
    stack = [(doc, 1)]
    while stack:
        node, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise InputError(f"refused: the export nests deeper than {MAX_DEPTH} levels")
        if isinstance(node, dict):
            stack.extend((v, depth + 1) for v in node.values())
        elif isinstance(node, list):
            stack.extend((v, depth + 1) for v in node)


def check_shape(defs: Any) -> None:
    if not isinstance(defs, dict):
        raise InputError("wrong shape: the export must be a JSON object")
    for key in HEADER_KEYS:
        if defs.get(key) is not None and not isinstance(defs[key], str):
            raise InputError(f"wrong shape: '{key}' must be a string")
    for section, (required, optional) in SHAPE.items():
        items = defs.get(section)
        if items is None:
            continue
        if not isinstance(items, list) or not all(isinstance(x, dict) for x in items):
            raise InputError(f"wrong shape: '{section}' must be a list of objects")
        for i, item in enumerate(items):
            for field, kind in required.items():
                if not isinstance(item.get(field), kind):
                    raise InputError(
                        f"wrong shape: {section}[{i}] needs '{field}' as {KINDS[kind]}"
                    )
            for field, kind in optional.items():
                given = field in item if field == "vhost" else item.get(field) is not None
                if given and not isinstance(item[field], kind):
                    raise InputError(
                        f"wrong shape: {section}[{i}] has '{field}' that is not {KINDS[kind]}"
                    )
    for section in ("policies", "operator_policies"):
        for i, p in enumerate(defs.get(section) or []):
            if "priority" in p and type(p["priority"]) is not int:
                raise InputError(
                    f"wrong shape: {section}[{i}] has 'priority' that is not a whole number"
                )
    for i, v in enumerate(defs.get("vhosts") or []):
        value = (v.get("metadata") or {}).get("default_queue_type")
        if value is not None and not isinstance(value, str):
            raise InputError(
                f"wrong shape: vhosts[{i}] metadata.default_queue_type is not a string"
            )


def load_export(path: str) -> tuple[dict[str, Any], str]:
    data, text = read_text(path, MAX_EXPORT_BYTES, "export")
    try:
        doc = json.loads(text, parse_constant=refuse_constant, parse_float=finite_float)
    except RecursionError as e:
        raise InputError("refused: the export nests too deeply") from e
    except InputError:
        raise
    except json.JSONDecodeError as e:
        raise InputError(f"the export is not valid JSON: {e}") from e
    except ValueError as e:
        raise InputError("refused: the export holds a number with more than 4300 digits") from e
    check_depth(doc)
    check_shape(doc)
    return doc, hashlib.sha256(data).hexdigest()


def read_quorum(path: str, defs: dict[str, Any]) -> dict[tuple[str, str], int]:
    _, text = read_text(path, MAX_SIDE_BYTES, "--quorum file")
    names: set[tuple[str, str]] = set()
    forms: dict[str, set[tuple[str, str]]] = {}
    for q in defs.get("queues") or []:
        vhost, name = q.get("vhost", "/"), q["name"]
        names.add((vhost, name))
        for prefix in {"/": ("//", "/"), "": ()}.get(vhost, (vhost + "/",)):
            forms.setdefault(prefix + name, set()).add((vhost, name))
    wanted: dict[tuple[str, str], int] = {}
    for lineno, raw in enumerate(text.split("\n"), 1):
        exact = raw.removesuffix("\r")
        if not exact.strip() or exact.lstrip().startswith("#"):
            continue
        for line in dict.fromkeys((exact, exact.strip(" "))):
            if "\t" in line:
                vhost, _, queue = line.partition("\t")
                matches = {(vhost or "/", queue)} & names
            else:
                matches = forms.get(line) or set()
            if matches:
                break
        if len(matches) != 1:
            problem = "matches no queue" if not matches else "matches more than one queue"
            raise InputError(
                f"--quorum line {lineno} {problem} in the export. Write <vhost>/<queue>, or "
                "<vhost><TAB><queue> when a name contains /"
            )
        wanted.setdefault(next(iter(matches)), lineno)
    return wanted


def check_admin_user(name: str | None) -> None:
    if name is None:
        return
    if not ADMIN_USER_RE.fullmatch(name):
        raise InputError(
            "--admin-user must be 2 to 100 characters of letters, digits, '-', '.' and '_'"
        )
    if name == "guest" or RESERVED_USER_MARK in name:
        raise InputError("--admin-user cannot be guest or a name Amazon MQ reserves")


def type_name(value: Any) -> str | None:
    lowered = value.lower() if isinstance(value, str) and value else None
    return TYPE_ALIASES.get(lowered, lowered) if lowered else None


def vhost_default(v: dict[str, Any]) -> str | None:
    meta = v.get("metadata") or {}
    return type_name(meta.get("default_queue_type") or v.get("default_queue_type"))


def user_drop(name: str, admin_user: str | None) -> str | None:
    if name == "guest":
        return "guest-user"
    if RESERVED_USER_MARK in name:
        return "reserved-user"
    return "admin-user" if name == admin_user else None


def queue_drop(q: dict[str, Any]) -> str | None:
    if q["name"].startswith("amq."):
        return "reserved-name"
    if q.get("exclusive"):
        return "exclusive-queue"
    return None if q.get("durable", True) is True else "transient-queue"


def reserved_exchange(name: str) -> bool:
    return name.startswith("amq.") and name not in BUILTIN_EXCHANGES


def definition(p: dict[str, Any]) -> dict[str, Any]:
    d = p.get("definition")
    return d if isinstance(d, dict) else {}


def policy_where(p: dict[str, Any]) -> dict[str, Any]:
    return {"vhost": p.get("vhost", "/"), "name": p["name"]}


def policy_key_rule(key: str) -> str | None:
    if key.startswith("ha-") or key in CMQ_POLICY_KEYS:
        return "classic-mirroring"
    if key in FEDERATION_POLICY_KEYS or key == "queue-master-locator":
        return "shovel-or-federation" if key in FEDERATION_POLICY_KEYS else key
    return "removed-policy-key" if key in HANDLED_POLICY_KEYS | {"queue-version"} else None


def tag_list(tags: Any) -> list[Any]:
    if isinstance(tags, str):
        return [t.strip() for t in tags.split(",") if t.strip()]
    return [t for t in tags if t] if isinstance(tags, list) else []


def no_configure(regex: Any) -> bool:
    return regex in ("", "^$", None)


def top_policies(policies: list, vhost: str, name: str, qtype: str) -> list[dict]:
    """The policies at the highest priority that apply to the queue; RabbitMQ applies one."""
    hits: list[dict[str, Any]] = []
    for p in policies:
        fits = p.get("apply-to", "all") in ("all", "queues", f"{qtype}_queues")
        try:
            if fits and p.get("vhost", "/") == vhost and re.search(p["pattern"], name):
                hits.append(p)
        except (re.error, OverflowError, RecursionError):
            pass
    best = max((p.get("priority", 0) for p in hits), default=None)
    return [p for p in hits if p.get("priority", 0) == best]


def effective_policy(policies: list, vhost: str, name: str, qtype: str) -> dict | None:
    return next(iter(top_policies(policies, vhost, name, qtype)), None)


def queue_policies(q: dict[str, Any], policies: list[dict[str, Any]]) -> list[dict[str, Any]]:
    args = q.get("arguments") or {}
    qtype = type_name(args.get("x-queue-type") or q.get("type")) or "quorum"
    return top_policies(policies, q.get("vhost", "/"), q["name"], qtype)


def length_limited(q: dict[str, Any], policies: list[dict[str, Any]]) -> bool:
    tops = queue_policies(q, policies)
    limited = bool(tops) and all({"x-" + k for k in definition(p)} & LENGTH_KEYS for p in tops)
    return limited or bool(set(q.get("arguments") or {}) & LENGTH_KEYS)


class Conversion:
    def __init__(
        self, defs: dict[str, Any], quorum: dict[tuple[str, str], int], admin_user: str | None
    ) -> None:
        self.defs = defs
        self.quorum = quorum
        self.admin_user = admin_user
        self.size: str | None = None
        self.taken: set[tuple[str, str]] = set()
        self.changes: list[dict[str, Any]] = []
        self.dropped_queues: dict[tuple[str, str], str] = {}
        self.made_quorum: list[dict[str, Any]] = []
        # Policy parts that got reject-publish only because they are byte-only without a
        # dead-letter-exchange (byte_only_without_dlx); byte_limit_decisions names their queues.
        self.byte_reject: list[dict[str, Any]] = []
        # The ids of the byte_reject parts whose source policy set no overflow, so that a quorum
        # queue's own x-overflow governed under them on the source (default_limit).
        self.own_overflow_parts: set[int] = set()
        # The only handlers a section name can reach. A name that is not a key here, even one
        # that names a method, is an unknown export key: reported as removed, never dispatched.
        self.handlers: dict[str, Callable[[str, list[dict[str, Any]]], Any]] = {
            "users": self.users,
            "vhosts": self.vhosts,
            "permissions": self.permissions,
            "topic_permissions": self.permissions,
            "parameters": self.parameters,
            "global_parameters": self.global_parameters,
            "policies": self.policies,
            "operator_policies": self.operator_policies,
            "queues": self.queues,
            "exchanges": self.exchanges,
            "bindings": self.bindings,
        }

    def add(self, action: str, rule: str, obj: str, fields: dict[str, Any]) -> None:
        self.changes.append({"action": action, "rule": rule, "object": obj, **fields})

    def changed(
        self, rule: str, obj: str, where: dict[str, Any], key: str, old: Any, new: Any
    ) -> None:
        self.add("changed", rule, obj, {**where, "key": key, "from": old, "to": new})

    def run(self) -> dict[str, Any]:
        out = {k: self.defs[k] for k in HEADER_KEYS if k in self.defs}
        for key in self.defs:
            if key not in HEADER_KEYS and key not in self.handlers:
                self.add("removed", "export-key", "definitions", {"name": key})
        late = ("policies", "operator_policies")
        for section in [s for s in SHAPE if s not in late] + list(late):
            handler = self.handlers.get(section)
            if handler is not None and self.defs.get(section) is not None:
                kept = handler(section, self.defs[section])
                if kept is not None:
                    out[section] = kept
        self.quorum_decisions(out.get("policies") or [])
        self.byte_limit_decisions(out)
        self.tie_decisions(out)
        self.vhost_decisions(out)
        return {k: out[k] for k in (*HEADER_KEYS, *SHAPE) if k in out}

    def users(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out, seen = [], False
        for u in items:
            name = u["name"]
            rule = user_drop(name, self.admin_user)
            seen = seen or rule == "admin-user"
            if rule:
                self.add("removed", rule, "user", {"name": name})
                continue
            new = {k: v for k, v in u.items() if k in USER_FIELDS}
            if u.get("password_hash") or u.get("password"):
                new["password"] = "CHANGE_ME_" + PLACEHOLDER_CHARS.sub("_", name)
                fields = {"name": name, "dropped_keys": [k for k in SECRET_FIELDS if k in u]}
                fields.update(key="password", to=new["password"])
                self.add("changed", "placeholder-password", "user", fields)
            else:
                self.add("kept", "passwordless-user", "user", {"name": name})
            tags = tag_list(u.get("tags"))
            other = [t for t in tags if t not in SUPPORTED_TAGS]
            if other:
                self.add("kept", "user-tags", "user", {"name": name, "tags": other})
            if "administrator" in tags:
                self.add("decision", "administrator-user", "user", {"name": name})
            out.append(new)
        if self.admin_user is not None and not seen:
            self.add("kept", "admin-user", "user", {"name": self.admin_user})
        return out

    def vhosts(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for v in items:
            new = dict(v)
            where, old = {"name": v["name"]}, v.get("default_queue_type")
            if isinstance(old, str) and old != "quorum":
                new["default_queue_type"] = "quorum"
                key = "default_queue_type"
                self.changed("vhost-default-queue-type", "vhost", where, key, old, "quorum")
            meta = v.get("metadata") or {}
            old = meta.get("default_queue_type")
            if isinstance(old, str) and old != "quorum":
                new["metadata"] = dict(meta, default_queue_type="quorum")
                key = "metadata.default_queue_type"
                self.changed("vhost-default-queue-type", "vhost", where, key, old, "quorum")
            out.append(new)
        return out

    def permissions(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for p in items:
            rule = user_drop(p["user"], None)
            where = {"vhost": p["vhost"], "name": p["user"]}
            if rule is None:
                out.append(dict(p))
                regexes = [p.get("configure"), p.get("write"), p.get("read")]
                if section == "permissions" and all(r == ".*" for r in regexes):
                    self.add("decision", "broad-permissions", "permission", where)
                if section == "permissions" and no_configure(regexes[0]):
                    if not all(map(no_configure, regexes[1:])):
                        self.add("decision", "passive-declare-permissions", "permission", where)
                continue
            if "exchange" in p:
                where["exchange"] = p["exchange"]
            self.add("removed", rule, section[:-1], where)
        return out

    def parameters(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for p in items:
            value = p.get("value")
            whole = isinstance(value, dict) and all(
                k in LIMIT_KEYS and type(n) is int for k, n in value.items()
            )
            comp = p["component"]
            if comp == "vhost-limits" and whole:
                out.append({k: v for k, v in p.items() if k in PARAMETER_FIELDS})
            else:
                where = dict(vhost=p.get("vhost", "/"), name=p["name"], component=comp)
                rule = "operator-policy" if comp == "operator_policy" else "runtime-parameter"
                rule = "shovel-or-federation" if comp in LINK_COMPONENTS else rule
                self.add("removed", rule, "parameter", where)
        return out

    def global_parameters(self, section: str, items: list[dict[str, Any]]) -> None:
        for g in items:
            rule = "cluster-name" if g["name"] in DROPPED_GLOBALS else "global-parameter"
            self.add("removed", rule, "global_parameter", {"name": g["name"]})

    def edit(self, rule: str, p: dict[str, Any], key: str, old: Any, new: Any) -> None:
        self.changed(rule, "policy", policy_where(p), key, old, new)

    def policies(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        self.taken = {(p.get("vhost", "/"), p["name"]) for p in items}
        out = [part for p in items for c in self.clean_policy(p) for part in self.split_policy(c)]
        for p in out:
            self.at_least_once(p)
        for vhost in dict.fromkeys(p.get("vhost", "/") for p in out):
            self.raise_policies([p for p in out if p.get("vhost", "/") == vhost])
        return out

    def clean_policy(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        d = dict(p["definition"])
        for key in [k for k in d if policy_key_rule(k)]:
            self.edit(str(policy_key_rule(key)), p, "definition." + key, d.pop(key), None)
        if not d:
            self.add("removed", "empty-policy", "policy", policy_where(p))
        return [dict(p, definition=d)] if d else []

    def split_policy(self, p: dict[str, Any]) -> list[dict[str, Any]]:
        d, apply_to = definition(p), p.get("apply-to", "all")
        if d.get("overflow") != DLX_OVERFLOW or apply_to not in QUORUM_APPLY_TO:
            return [p]
        quorum_overflow = quorum_dlx_overflow(d)
        # with at-least-once, rule 4 needs reject-publish anyway (at_least_once records it)
        alo = d.get("dead-letter-strategy") == "at-least-once"
        byte_reject = quorum_overflow == DEFAULT_OVERFLOW and byte_only_without_dlx(d) and not alo
        if apply_to == "quorum_queues":
            d["overflow"] = quorum_overflow
            self.edit(DLX_OVERFLOW, p, "definition.overflow", DLX_OVERFLOW, d["overflow"])
            self.byte_reject += [p] if byte_reject else []
            return [p]
        moved = {k: d.pop(k) for k in ["alternate-exchange"] if apply_to == "all" and k in d}
        self.edit(DLX_OVERFLOW, p, "apply-to", apply_to, "classic_queues")
        p["apply-to"] = "classic_queues"
        parts = [p, self.policy_part(p, "quorum", dict(d, overflow=quorum_overflow))]
        self.byte_reject += [parts[1]] if byte_reject else []
        parts += self.moved_part(p, dict(d, overflow=DEFAULT_OVERFLOW))
        for key, value in moved.items():
            self.edit(DLX_OVERFLOW, p, "definition." + key, value, None)
        return parts + [self.policy_part(p, "exchanges", moved)] if moved else parts

    def moved_part(self, p: dict[str, Any], d: dict[str, Any]) -> list[dict[str, Any]]:
        """For the classic queues that --quorum moves from under a reject-publish-dlx policy, a
        part that names only them, one priority higher, with reject-publish: they keep rejecting
        publishes at the limit (quorum queues have no reject-publish-dlx), while queues that were
        already quorum keep the -quorum part's overflow (see quorum_dlx_overflow)."""
        vhost, source = p.get("vhost", "/"), self.defs.get("policies") or []
        names = []
        for w in self.made_quorum:
            before = effective_policy(source, vhost, w["name"], "classic") or {}
            if w["vhost"] == vhost and before.get("name") == p["name"]:
                names.append(w["name"])
        if not names:
            return []
        part = self.policy_part(p, "quorum-moved", d)
        part["pattern"] = "^(" + "|".join(re.escape(n) for n in names) + ")$"
        part["priority"] = p.get("priority", 0) + 1
        return [part]

    def free_name(self, vhost: str, base: str) -> str:
        name, n = base, 2
        while (vhost, name) in self.taken:
            name, n = f"{base}-{n}", n + 1
        self.taken.add((vhost, name))
        return name

    def policy_part(self, p: dict[str, Any], kind: str, d: dict[str, Any]) -> dict[str, Any]:
        vhost = p.get("vhost", "/")
        new = dict(p, name=self.free_name(vhost, f"{p['name']}-{kind}"), definition=d)
        new["apply-to"] = "quorum_queues" if kind.startswith("quorum") else kind
        self.add("added", DLX_OVERFLOW, "policy", policy_where(new))
        return new

    def at_least_once(self, p: dict[str, Any]) -> None:
        d = definition(p)
        quorum = p.get("apply-to", "all") in QUORUM_APPLY_TO
        if quorum and d.get("dead-letter-strategy") == "at-least-once" and "overflow" not in d:
            d["overflow"] = DEFAULT_OVERFLOW
            self.edit("at-least-once", p, "definition.overflow", None, d["overflow"])
        elif quorum and d.get("dead-letter-strategy") == "at-least-once":
            if d["overflow"] != DEFAULT_OVERFLOW:
                self.add("kept", "at-least-once", "policy", policy_where(p))

    def raise_policies(self, members: list[dict[str, Any]]) -> None:
        queue_policies = [p for p in members if p.get("apply-to", "all") in QUEUE_APPLY_TO]
        offset = max(0, 2 - min((p.get("priority", 0) for p in queue_policies), default=2))
        for p in members if offset else []:
            old = p.get("priority", 0)
            p["priority"] = old + offset
            self.edit("policy-priority", p, "priority", old, p["priority"])
        for p in queue_policies:
            self.default_limit(p)

    def default_limit(self, p: dict[str, Any]) -> None:
        d, key = p["definition"], "definition.max-length"
        own_limit = keeps_drop_head(d)
        byte_reject = "overflow" not in d and byte_only_without_dlx(d)
        if "max-length" not in d:
            d["max-length"] = DEFAULT_MAX_LENGTH.get(self.size or "", MAX_LENGTH_PLACEHOLDER)
            if self.size:
                self.edit("default-guardrail", p, key, None, d["max-length"])
            else:
                fields = {**policy_where(p), "key": key, "to": d["max-length"]}
                self.add("placeholder", "default-guardrail", "policy", fields)
        if "overflow" not in d:
            # at_least_once() runs on every part first (policies()) and has already set
            # reject-publish on a quorum at-least-once policy; the ownalo check in
            # test_trk046_a_limit_convert_adds_never_drops_the_oldest fails if that order changes
            d["overflow"] = SOURCE_OVERFLOW if own_limit else DEFAULT_OVERFLOW
            self.edit("default-guardrail", p, "definition.overflow", None, d["overflow"])
            self.byte_reject += [p] if byte_reject else []
            self.own_overflow_parts |= {id(p)} if byte_reject else set()

    def quorum_decisions(self, policies: list[dict[str, Any]]) -> None:
        for where in self.made_quorum:
            vhost, name = where["vhost"], where["name"]
            before = effective_policy(policies, vhost, name, "classic")
            after = effective_policy(policies, vhost, name, "quorum") or {"name": None}
            if before is None or after["name"] == before["name"]:
                continue
            fields = {**where, "policy": before["name"]}
            self.add("decision", "quorum-side-effect", "queue", fields)

    def byte_limit_decisions(self, out: dict[str, Any]) -> None:
        """A byte-limit-queue-dlx decision for each exported queue with its own
        x-dead-letter-exchange whose top policy (effective_policy) is a part in byte_reject, named
        in "policy": the source dead-lettered that queue's oldest messages at the byte limit, and
        now it rejects publishes there. A quorum queue takes overflow from its policy first; a
        classic queue with its own x-overflow keeps it, so it is left out. So is a queue whose own
        x-overflow reject-publish governed on the source, where it already rejected publishes:
        under a part whose source policy set no overflow (own_overflow_parts), or a classic queue
        that --quorum moves, whose reject-publish-dlx make_quorum rewrote to reject-publish. Under
        a reject-publish-dlx source policy, a quorum queue took drop-head from the policy instead,
        whatever its own x-overflow, so it is named."""
        policies, marked = out.get("policies") or [], {id(p) for p in self.byte_reject}
        moved = {(w["vhost"], w["name"]) for w in self.made_quorum}
        for q in out.get("queues") or []:
            vhost, args = q.get("vhost", "/"), q.get("arguments") or {}
            qtype = type_name(args.get("x-queue-type") or q.get("type")) or "quorum"
            if "x-dead-letter-exchange" not in args or qtype == "classic" and "x-overflow" in args:
                continue
            top = effective_policy(policies, vhost, q["name"], qtype)
            if top is None or id(top) not in marked:
                continue
            governed = id(top) in self.own_overflow_parts or (vhost, q["name"]) in moved
            if args.get("x-overflow") != DEFAULT_OVERFLOW or not governed:
                fields = {"vhost": vhost, "name": q["name"], "policy": top["name"]}
                self.add("decision", "byte-limit-queue-dlx", "queue", fields)

    def tie_decisions(self, out: dict[str, Any]) -> None:
        for q in out.get("queues") or []:
            tops = queue_policies(q, out.get("policies") or [])
            if len({json.dumps(definition(p), sort_keys=True) for p in tops}) > 1:
                fields = {"vhost": q.get("vhost", "/"), "name": q["name"]}
                fields["policies"] = [p["name"] for p in tops]
                self.add("decision", "policy-tie", "queue", fields)

    def vhost_decisions(self, out: dict[str, Any]) -> None:
        policies, queues = out.get("policies") or [], out.get("queues") or []
        for v in [v for v in out.get("vhosts") or [] if v["name"] != "/"]:
            mine = [q for q in queues if q.get("vhost", "/") == v["name"]]
            loose = [q["name"] for q in mine if not length_limited(q, policies)]
            fields = {"name": v["name"], "queues_without_length_limit": loose}
            self.add("decision", "vhost-without-defaults", "vhost", fields)

    def operator_policies(self, section: str, items: list[dict[str, Any]]) -> None:
        for p in items:
            where = {"vhost": p.get("vhost", "/"), "name": p["name"]}
            self.add("removed", "operator-policy", "operator_policy", where)

    def queues(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        defaults = {v["name"]: vhost_default(v) for v in self.defs.get("vhosts") or []}
        out = []
        for q in items:
            vhost, name = q.get("vhost", "/"), q["name"]
            where = {"vhost": vhost, "name": name}
            args = dict(q.get("arguments") or {})
            given, declared = type_name(q.get("type")), type_name(args.get("x-queue-type"))
            qtype = given or declared or defaults.get(vhost)
            line = self.quorum.get((vhost, name))
            prefixes = SESSION_QUEUE_PREFIXES.items()
            session = next((rule for p, rule in prefixes if name.startswith(p)), None)
            if session:
                self.add("kept", session, "queue", dict(where, quorum_line=line) if line else where)
                out.append(dict(q))
                continue
            rule = queue_drop(q)
            if rule:
                self.dropped_queues[(vhost, name)] = rule
                self.add("removed", rule, "queue", dict(where, quorum_line=line) if line else where)
                continue
            if line and qtype not in ("classic", "quorum", None):
                raise InputError(
                    f"--quorum line {line} names a queue whose type cannot become quorum"
                )
            if line and q.get("auto_delete"):
                raise InputError(
                    f"--quorum line {line} names an auto-delete queue, and quorum queues "
                    "cannot be auto-delete"
                )
            self.clean_arguments(args, where)
            new = dict(q)
            bad = "x-queue-type" in args and declared is None
            loose = "x-queue-type" not in args and given is None
            if declared is not None and declared != qtype or bad and given:
                old = args["x-queue-type"]
                self.changed("queue-type-mismatch", "queue", where, QUEUE_TYPE_KEY, old, qtype)
                args["x-queue-type"] = qtype
            elif (
                "x-queue-type" not in args
                and qtype == "classic"
                and not line
                or (loose and qtype == "stream" and not q.get("auto_delete"))
            ):
                self.changed("queue-type-explicit", "queue", where, QUEUE_TYPE_KEY, None, qtype)
                args["x-queue-type"] = qtype
            elif loose and q.get("auto_delete"):
                self.changed("classic-auto-delete", "queue", where, QUEUE_TYPE_KEY, None, "classic")
                args["x-queue-type"] = qtype = "classic"
            elif qtype is None and not line:
                self.add("decision", "queue-type-unknown", "queue", where)
            if line and qtype != "quorum":
                if qtype is None:  # treated as classic, RabbitMQ's own default; the user confirms
                    self.add(
                        "decision", "queue-type-unknown", "queue", dict(where, quorum_line=line)
                    )
                self.make_quorum(args, where, args.get("x-queue-type", qtype))
                if "type" in new:
                    new["type"] = "quorum"
            elif line:
                self.add("kept", "quorum-requested", "queue", where)
            elif qtype == "classic":
                rule = "classic-auto-delete" if q.get("auto_delete") else "classic-queue-decision"
                self.add("decision", rule, "queue", where)
            if "arguments" in q or args:
                new["arguments"] = args
            out.append(new)
        return out

    def clean_arguments(self, args: dict[str, Any], where: dict[str, Any]) -> None:
        version = args.get("x-queue-version", 2)
        removed = ["x-queue-mode", "x-queue-master-locator"]
        if type(version) is not int or version != 2:
            removed.insert(1, "x-queue-version")
        for arg in removed:
            if arg in args:
                key, rule = "arguments." + arg, "removed-queue-argument"
                rule = "queue-master-locator" if arg == "x-queue-master-locator" else rule
                self.changed(rule, "queue", where, key, args.pop(arg), None)
        size = args.get("x-quorum-initial-group-size")
        if str(size).strip().isdecimal() and int(cast(str, size)) > 3:
            fields = {**where, "key": "arguments.x-quorum-initial-group-size"}
            self.add("kept", "quorum-group-size", "queue", fields)

    def make_quorum(self, args: dict[str, Any], where: dict[str, Any], old: Any) -> None:
        self.changed("quorum-requested", "queue", where, QUEUE_TYPE_KEY, old, "quorum")
        self.made_quorum.append(where)
        args["x-queue-type"] = "quorum"
        for arg in ("x-max-priority", "x-queue-version"):
            if arg in args:
                key = "arguments." + arg
                self.changed("quorum-side-effect", "queue", where, key, args.pop(arg), None)
        if args.get("x-overflow") == DLX_OVERFLOW:
            # quorum queues have no reject-publish-dlx; reject-publish keeps the back-pressure,
            # but a rejected message is no longer dead-lettered (rule 3 does the same for a policy)
            args["x-overflow"] = DEFAULT_OVERFLOW
            key = "arguments.x-overflow"
            self.changed("quorum-side-effect", "queue", where, key, DLX_OVERFLOW, DEFAULT_OVERFLOW)

    def exchanges(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for x in items:
            if x["name"].startswith("amq."):
                where = {"vhost": x.get("vhost", "/"), "name": x["name"]}
                self.add("removed", "reserved-name", "exchange", where)
            else:
                out.append(dict(x))
        return out

    def bindings(self, section: str, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for b in items:
            rule = self.binding_drop(b)
            where = {k: b.get(k, "/" if k == "vhost" else "") for k in BINDING_FIELDS}
            if rule:
                self.add("removed", rule, "binding", where)
                continue
            if b["source"] == TRACE_EXCHANGE:
                self.add("kept", "internal-exchange-binding", "binding", where)
            out.append(dict(b))
        return out

    def binding_drop(self, b: dict[str, Any]) -> str | None:
        if b["destination_type"] == "queue":
            rule = self.dropped_queues.get((b.get("vhost", "/"), b["destination"]))
            if rule:
                return rule
        to_exchange = b["destination"] if b["destination_type"] == "exchange" else ""
        if b["source"] == EVENT_EXCHANGE:
            return "reserved-name" if reserved_exchange(to_exchange) else None
        if b["source"] == LOG_EXCHANGE:
            return "log-exchange-binding"
        if reserved_exchange(b["source"]) or reserved_exchange(to_exchange):
            return "reserved-name"
        return None


def same_file(a: str, b: str) -> bool:
    try:
        return os.path.samefile(a, b)
    except OSError:
        return False


def check_paths(inputs: list[str | None], outputs: list[str]) -> None:
    ins = [p for p in inputs if p]
    outs = {os.path.realpath(p) for p in outputs}
    linked = any(same_file(o, i) for o in outputs for i in ins)
    if linked or outs & {os.path.realpath(p) for p in ins}:
        raise InputError("refusing to overwrite an input file")
    if len(outs) != len(outputs) or same_file(*outputs):
        raise InputError("two outputs name the same file")
    for path in outputs:
        st = lstat_output(path)
        if st is None:
            continue
        if not (stat.S_ISREG(st.st_mode) or stat.S_ISLNK(st.st_mode)):
            raise InputError(
                f"refusing to replace {quoted(name_of(path))}, which is not a regular file"
            )
        check_replaceable(path, st)


def lstat_output(path: str) -> os.stat_result | None:
    """lstat an output path, or None if nothing is there. Any other error, such as a folder that
    cannot be searched or an I/O error, stops the run, because an older output there could not
    be kept and put back."""
    try:
        return os.lstat(path)
    except OSError as e:
        if e.errno in ABSENT:
            return None
        raise InputError(f"cannot check {quoted(name_of(path))}: {e.strerror}") from e


def check_replaceable(path: str, st: os.stat_result) -> None:
    """Refuse an older output that is another user's file in a sticky folder this user does not
    own: the rename over it would fail, and its .bak link could not be removed either."""
    euid = os.geteuid() if hasattr(os, "geteuid") else 0
    if euid == 0 or st.st_uid == euid:
        return
    try:
        parent = os.stat(folder_of(path))
    except OSError as e:
        raise InputError(f"cannot check the folder of {quoted(name_of(path))}: {e.strerror}") from e
    if parent.st_mode & stat.S_ISVTX and parent.st_uid != euid:
        raise InputError(
            f"refusing to replace {quoted(name_of(path))}, another user's file in a sticky "
            "folder, which only its owner, the folder's owner or root can replace"
        )


def quoted(text: str) -> str:
    """text in double quotes, safe to print on one line: a backslash, a double quote and each
    control, format (bidi included), separator other than the space, surrogate, private-use or
    unassigned character becomes its Python escape, so no file name can start a forged FATAL or
    WARNING line or blur a list of names."""
    out = []
    for c in text:
        if c in '"\\':
            out.append("\\" + c)
        elif c == " " or unicodedata.category(c)[0] not in "CZ":
            out.append(c)
        else:
            out.append(ascii(c)[1:-1])
    return '"' + "".join(out) + '"'


def name_of(path: str) -> str:
    return Path(path).name


def folder_of(path: str) -> str:
    return os.path.dirname(path) or os.curdir


def place(path: str) -> str:
    """A file convert made, as messages name it: its name and its folder."""
    return f"{quoted(name_of(path))} in {quoted(folder_of(path))}"


def remove(paths: list[str]) -> list[tuple[str, str]]:
    """Remove each file. Returns, for each file that may still be there, place(file) and why it
    stays: "" for an error that says nothing of who may remove it, else who can. Only an unlink,
    or an lstat that finds nothing, shows a file gone."""
    left = []
    for path in paths:
        try:
            os.unlink(path)
            continue
        except OSError as e:
            denied = e.errno in (errno.EPERM, errno.EACCES)
        try:
            os.lstat(path)
        except OSError as e:
            if e.errno in ABSENT:
                continue
        left.append((place(path), who_can_remove(path) if denied else ""))
    return left


def who_can_remove(path: str) -> str:
    try:
        sticky = bool(os.stat(folder_of(path)).st_mode & stat.S_ISVTX)
    except OSError:
        return "removal is denied to this user"
    if sticky:
        return "only its owner, the folder's owner or root can remove it"
    return "only a user who can write to the folder, or root, can remove it"


def left_note(left: list[tuple[str, str]]) -> list[str]:
    """The FATAL or WARNING parts that name the files remove() could not remove."""
    notes = []
    free = [where for where, why in left if not why]
    if free:
        notes.append("left, safe to remove: " + ", ".join(free))
    denied = [f"{where} ({why})" for where, why in left if why]
    if denied:
        notes.append("left, and this user cannot remove: " + ", ".join(denied))
    return notes


def json_text(path: str, doc: Any) -> str:
    text = json.dumps(doc, indent=2, allow_nan=False) + "\n"
    if len(text.encode("utf-8")) > MAX_EXPORT_BYTES:
        text = json.dumps(doc, separators=(",", ":"), ensure_ascii=False, allow_nan=False) + "\n"
        text = SURROGATE.sub(lambda m: f"\\u{ord(m.group()):04x}", text)
        if len(text.encode("utf-8")) > MAX_EXPORT_BYTES:
            raise InputError(
                f"{quoted(name_of(path))} would be larger than {MAX_EXPORT_BYTES} bytes, the "
                "limit of the validator and of the converter's input"
            )
    return text


def write_new(path: str, text: str, shown: str) -> None:
    try:
        fd = os.open(path, CREATE_FLAGS, 0o600)
        with open(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
    except OSError as e:
        raise InputError(f"cannot write {quoted(shown)}: {e.strerror}") from e


def ignore_signals() -> None:
    """Ignore the stop signals until the process exits; nothing puts the handlers back. Each is
    blocked while it is set to SIG_IGN, so none can arrive between CPython's check for a pending
    signal and the change, which would print "ignored due to race condition"; the signal mask is
    then put back. A stop handler that runs meanwhile raises KeyboardInterrupt, which is dropped,
    and the signals are set again, so each one ends as SIG_IGN. Python keeps SIG_IGN at exit,
    while it resets a Python handler to the default there, which would let a late signal kill a
    finished run."""
    mask = getattr(signal, "pthread_sigmask", None)
    while True:
        try:
            # only reads the mask, so a retry changes nothing
            old = mask(signal.SIG_BLOCK, []) if mask else None
            break
        except KeyboardInterrupt:
            pass
    while True:
        try:
            if mask:
                mask(signal.SIG_BLOCK, STOP_SIGNALS)
            for signum in STOP_SIGNALS:
                signal.signal(signum, signal.SIG_IGN)
            if mask:
                mask(signal.SIG_SETMASK, old)
            return
        except KeyboardInterrupt:
            pass


def beside(path: str, suffix: str) -> str:
    name = f".{os.path.basename(path)}.{os.urandom(8).hex()}.{suffix}"
    return os.path.join(os.path.dirname(path), name)


def undo(outputs: list[str], temps: list[str], backups: dict[str, str], renamed: list[str]) -> str:
    """Put each older output back over the new file renamed onto it, remove a new output that had
    no older file, then remove the new files and the hard links that were not needed. Returns ""
    if that all worked, else a note for the FATAL line: an older output that cannot be put back
    and where it is, a new output that cannot be removed, and each file that may be left."""
    notes = []
    kept = False
    for path in reversed(renamed):
        name = quoted(name_of(path))
        backup = backups.pop(path, None)
        if backup is None:
            if remove([path]):
                notes.append(f"{name} is a new file, where there was none: remove it")
            continue
        try:
            os.replace(backup, path)
        except OSError as e:
            # the older output survives only under the backup name: keep it and say where
            kept = True
            notes.append(
                f"cannot put the older {name} back: {e.strerror}; {name} is the new file and the "
                f"older one is {place(backup)}: rename it to {name}"
            )
    if kept:
        notes += [f"{quoted(name_of(p))} is unchanged" for p in outputs if p not in renamed]
    # a new file that was renamed into place is no longer at its temp name
    files = [temp for i, temp in enumerate(temps) if outputs[i] not in renamed]
    notes += left_note(remove(files + list(backups.values())))
    return "".join(f"; {n}" for n in notes)


def commit(outputs: list[str], texts: list[str], done: list[bool]) -> list[tuple[str, str]]:
    """Write each text to a new file beside its output, keep a hard link to each older output
    beside it, then rename both new files over the outputs. A failure or a stop signal before both
    renames are done puts each older output back and removes the new files and the links, so the
    outputs are as they were; a file that cannot be put back or removed is named in the error.
    From the moment both new files are written, the stop signals are ignored until the process
    exits. Once both are renamed, append True to done and remove the links. Returns what remove()
    returns for the links it could not remove."""
    temps: list[str] = []
    backups: dict[str, str] = {}
    renamed: list[str] = []
    try:
        try:
            for path in outputs:
                if os.path.basename(path) in ("", ".", ".."):
                    raise InputError(
                        f"cannot write {quoted(name_of(path))}: {os.strerror(errno.EISDIR)}"
                    )
            for path, text in zip(outputs, texts, strict=True):
                temps.append(beside(path, "tmp"))
                write_new(temps[-1], text, name_of(path))
            ignore_signals()
            for path in outputs:
                st = lstat_output(path)
                if st is None:
                    continue
                check_replaceable(path, st)
                backup = beside(path, "bak")
                try:
                    # the same inode, and a symlink stays a symlink
                    os.link(path, backup, follow_symlinks=False)
                except OSError as e:
                    raise InputError(f"cannot replace {quoted(name_of(path))}: {e.strerror}") from e
                backups[path] = backup
            for temp, path in zip(temps, outputs, strict=True):
                try:
                    os.replace(temp, path)
                except OSError as e:
                    raise InputError(f"cannot replace {quoted(name_of(path))}: {e.strerror}") from e
                renamed.append(path)
        except BaseException:
            # a first stop signal can still interrupt this, but only once, since its handler
            # makes every stop signal a no-op; the outer handler then undoes the commit
            ignore_signals()
            raise
    except BaseException as e:
        ignore_signals()
        note = undo(outputs, temps, backups, renamed)
        if note:
            raise InputError(failure(e) + note) from e
        raise
    done.append(True)
    return remove(list(backups.values()))


def report(line: str, stream: TextIO | None) -> None:
    """Print the summary or WARNING line once both outputs are in place. A stream that cannot
    take it, such as a closed pipe, a full disk or a closed stream object, loses only this line
    and the run still succeeds; pointing the stream at the null device keeps the flush at exit
    from failing too (exit 120). With no stream at all (fd 2 closed at start), the line is
    dropped, rather than sent to stdout as print would."""
    if stream is None:
        return
    try:
        print(line, file=stream, flush=True)
    except (OSError, ValueError):  # ValueError: the stream object itself is closed
        with contextlib.suppress(OSError, ValueError, AttributeError):
            null = os.open(os.devnull, os.O_WRONLY)
            try:
                os.dup2(null, stream.fileno())
            finally:
                os.close(null)


def failure(e: BaseException) -> str:
    if isinstance(e, KeyboardInterrupt):
        return "interrupted"
    return str(e) if isinstance(e, InputError) else f"unexpected {type(e).__name__}"


def convert(args: argparse.Namespace) -> tuple[list[str], str]:
    """The text of the two outputs and the summary line for stdout."""
    check_admin_user(args.admin_user)
    defs, digest = load_export(args.export)
    quorum = read_quorum(args.quorum, defs) if args.quorum else {}
    conv = Conversion(defs, quorum, args.admin_user)
    conv.size = args.target_instance
    out = conv.run()
    summary = {a: sum(e["action"] == a for e in conv.changes) for a in ACTIONS}
    source = {"file": Path(args.export).name, "export_sha256": digest}
    text = json_text(args.output, out)
    output = {"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()}
    options = {
        "target_instance": args.target_instance,
        "quorum_file": Path(args.quorum).name if args.quorum else None,
        "admin_user": args.admin_user,
    }
    doc: dict[str, Any] = {"source": source, "output": output, "options": options}
    doc.update(summary=summary, changes=conv.changes)
    texts = [text, json.dumps(doc, indent=2, allow_nan=False) + "\n"]
    counts = ", ".join(f"{k} {len(v)}" for k, v in out.items() if isinstance(v, list))
    actions = ", ".join(f"{a} {n}" for a, n in summary.items())
    return texts, f"converted: {counts}; changes: {actions}"


def stop(signum: int, frame: Any) -> None:
    for other in STOP_SIGNALS:
        # a signal ignored at start, such as SIGHUP under nohup, stays ignored
        if signal.getsignal(other) != signal.SIG_IGN:
            signal.signal(other, lambda *_: None)
    raise KeyboardInterrupt


def fatal(message: str) -> None:
    """Print the FATAL line. If stderr cannot take it, as on a full disk, the flush at exit fails
    and the exit code is 120; with no stderr at all (fd 2 closed at start), the line is dropped,
    rather than sent to stdout as print would."""
    if sys.stderr is not None:
        print(f"FATAL: {message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Make the mechanical changes a RabbitMQ 4.3 export needs for Amazon MQ."
    )
    ap.add_argument("export")
    ap.add_argument("-o", "--output", required=True, help="definitions.json to write")
    ap.add_argument("--changes", required=True, help="definitions-changes.json to write")
    ap.add_argument(
        "--target-instance",
        choices=list(DEFAULT_MAX_LENGTH),
        help="the HostInstanceType, for the default max-length that policy edits copy",
    )
    ap.add_argument("--quorum", help="file with one <vhost>/<queue> per line to make quorum")
    ap.add_argument("--admin-user", help="the CreateBroker admin user name, dropped from users")
    args = ap.parse_args(sys.argv[1:] if argv is None else argv)
    if "-" in (args.output, args.changes):
        # convert writes two files and reports on stdout, so "-" is never an output; refuse it
        # rather than write a file named "-"
        fatal("-o and --changes need file names, not -")
        return 2
    outputs = [args.output, args.changes]
    done: list[bool] = []
    left: list[tuple[str, str]] = []
    try:
        try:
            for signum in STOP_SIGNALS:
                # a signal ignored at start stays ignored: under nohup a hangup, and in a
                # background job of a non-interactive shell Ctrl-C, does not stop the run
                if signal.getsignal(signum) != signal.SIG_IGN:
                    signal.signal(signum, stop)
            check_paths([args.export, args.quorum], outputs)
            texts, line = convert(args)
            left = commit(outputs, texts, done)
        except BaseException:
            # a first stop signal can still interrupt this, but only once, since its handler
            # makes every stop signal a no-op; the outer handler then reports it
            ignore_signals()
            raise
    except (Exception, KeyboardInterrupt) as e:
        ignore_signals()
        if not done:
            fatal(failure(e))
            return 2
    # both outputs are replaced, so the run has succeeded: the stop signals stay ignored until
    # the process exits, and an error writing the summary or the WARNING line does not fail it
    report(line, sys.stdout)
    if left:
        notes = "; ".join(left_note(left))
        report(f"WARNING: both outputs are written; {notes}", sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
