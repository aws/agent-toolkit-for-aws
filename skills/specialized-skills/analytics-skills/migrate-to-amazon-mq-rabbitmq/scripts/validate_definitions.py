#!/usr/bin/env python3
"""Validate a RabbitMQ definitions.json before it is imported into Amazon MQ for RabbitMQ 4.x.

Usage: python3 validate_definitions.py [--source activemq|rabbitmq] <definitions.json>
Exit codes: 0 = OK (warnings allowed), 1 = errors found, 2 = unreadable, too large or not a
definitions document, invalid arguments, or Python older than 3.10. --help prints the usage and
exits 0.

--source says where the file came from (default activemq):
  - activemq: the agent wrote the file from an ActiveMQ source. Queues carry no x-* arguments,
    and only a dead-letter policy counts as dead-letter coverage.
  - rabbitmq: the file is a RabbitMQ 4.x definitions export, raw or converted by
    convert_rabbitmq_definitions.py. Queues keep the x-* arguments their apps declare, so the
    queue-argument and single-active-consumer WARNs are not printed for each queue; one INFO
    line counts those queues and marks them as expected. The JMS-specific WARN about an empty
    'configure' permission is not printed either, because the permissions come from a cluster
    where the applications already run. An x-dead-letter-exchange queue argument counts as
    dead-letter coverage, and a queue that a dead-letter exchange routes to, including through
    the default exchange with a dead-letter routing key, counts as a dead-letter queue.
    What the skill cannot move, or a field of the wrong type, is an ERROR, and each Gate 1
    decision a WARN; objects outside '/' print as vhost/name; grouped findings print one line.
    MQTT and STOMP session queues (mqtt-subscription-*, mqtt-will-*, stomp-subscription-*) are
    a WARN, not an ERROR: they import as ordinary queues but are left orphaned, because Amazon
    MQ for RabbitMQ offers neither MQTT nor STOMP, so delete them after the move or skip them.
    In both modes a list or object in one of these fields is an ERROR that names the field, and
    the object is not checked further: the name of a vhost, user, exchange, queue, policy,
    operator policy, parameter or global parameter; the vhost of a permission, topic permission,
    exchange, queue, binding or policy; the user of a permission or topic permission; the
    exchange of a topic permission; an exchange's type; a binding's source or destination; and a
    policy's dead-letter-exchange. For a RabbitMQ source, a null or non-string vhost (in the
    vhosts section, its name) is an ERROR in every section; for an ActiveMQ source, in the
    bindings section.

Deterministic and read-only: no network access, no environment access, no subprocesses.
Password values and password hashes are never printed. Names taken from the input are printed
with control characters escaped, so a crafted name cannot rewrite the terminal.
A policy pattern that backtracks heavily makes these checks slow, as it would load the broker.

Rules checked (the skill's config-surfaces reference explains each one):
  - no 'guest' user; no password_hash from a source broker; placeholder passwords only; user
    tags other than administrator, management, monitoring and policymaker are reported;
  - every user has permissions; for an ActiveMQ source, its configure and read regexes match
    the jms.durable.queues exchange (an empty or ^$ regex, a deliberate lockout, is skipped;
    write there and rights on jms.durable.topic depend on what the app does, so they are not
    checked); every binding's source exchange,
    destination exchange and destination queue is declared in the file or a built-in exchange
    (each missing one makes POST /api/definitions return HTTP 400 resources_missing; the import
    creates bindings last and queues each one before the first error, so every other object in
    the file is still created and only routing through that binding is lost;
    rabbit_definitions.erl v4.3.6):
    an undeclared source exchange, destination exchange or destination queue (a JMS-client
    exchange included) is a WARN that names the binding
    (source, destination, vhost, routing key) and says so, unless that end already exists on
    the broker it is imported into; the import skips exchanges whose names start with amq., so
    a binding from or to one that is not built in can never import, a WARN that names the
    binding too; a binding from amq.rabbitmq.log (which exists only when a broker sets
    log.exchange) or from amq.rabbitmq.event (the event exchange plugin) is an ERROR;
    a binding whose destination or source is missing, null or not a string is an ERROR (an
    empty source is the default exchange);
  - queues are durable (RabbitMQ 4.3 rejects non-durable, non-exclusive queues, an import
    cannot create exclusive queues, and a missing 'durable' means true) and, for an ActiveMQ
    source, carry no x-* arguments (dead-lettering, limits and TTL belong in policies); no
    stream queues or super streams (Amazon MQ for RabbitMQ does not support streams,
    rabbitmq-version-management.html; an untyped queue in a vhost whose default type is stream
    points to that vhost's ERROR);
  - no queue arguments that RabbitMQ 4.3 rejects (x-queue-mode, x-queue-version other than 2,
    x-queue-master-locator); x-quorum-initial-group-size above 3 is reported, and marked as
    expected for a RabbitMQ source;
  - a vhost default_queue_type of classic is reported; stream or an unknown type is an error;
  - no classic-mirroring (ha-*) or queue-master-locator policy keys; no queue-mode in a policy
    that can apply to quorum queues (apply-to all, queues or quorum_queues): Amazon MQ for
    RabbitMQ applies all or none of the attributes within a policy and requires queue-mode to be
    removed from a policy for quorum queues, so it drops the whole policy, every other key in it
    included, not only queue-mode, as the Amazon MQ developer guide says
    (docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-policy-configurations.html);
    queue-mode with apply-to classic_queues is a WARN, as it has no effect there; no empty policy
    definitions; max-length, max-length-bytes,
    message-ttl, expires and delivery-limit are integers the import accepts, so an unfilled
    CHANGE_ME placeholder is an error; federation keys (rabbitmq only), a priority of 1 or less on vhost '/',
    a higher priority there that sets no max-length or overflow (it replaces the Amazon MQ
    default policies), reject-publish-dlx for quorum queues and at-least-once dead-lettering
    without reject-publish are reported; for an ActiveMQ source, a queue policy that sets
    max-length or max-length-bytes without overflow is an error (a full queue then drops its
    oldest messages); so are queues outside vhost '/' that no length-limit policy
    covers, and queues that policies with different definitions match at the same top priority
    (RabbitMQ applies one of them, which one is not defined, so a key counts only when each of
    them sets it);
  - a dead-letter policy exists, and its dead-letter exchange is declared.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:  # typing.TypeGuard is Python 3.10+; annotations stay strings at runtime
    from typing import TypeGuard

if sys.version_info < (3, 10):  # noqa: UP036 - the skill counts an older Python as no Python
    print(
        f"FATAL: this script needs Python 3.10 or later, not {sys.version.split()[0]}",
        file=sys.stderr,
    )
    sys.exit(2)

MAX_INPUT_BYTES = 10 * 1024 * 1024
SOURCES = ("activemq", "rabbitmq")
LIST_SECTIONS = (
    "vhosts",
    "users",
    "permissions",
    "topic_permissions",
    "exchanges",
    "queues",
    "bindings",
    "policies",
    "operator_policies",
    "parameters",
    "global_parameters",
)
VALID_EXCHANGE_TYPES = {
    "direct",
    "topic",
    "fanout",
    "headers",
    "x-consistent-hash",
    "x-jms-topic",
    "x-modulus-hash",
}
CMQ_POLICY_KEYS = {
    "ha-mode",
    "ha-sync-mode",
    "ha-params",
    "ha-promote-on-shutdown",
    "ha-promote-on-failure",
}
KNOWN_POLICY_KEYS = {
    "message-ttl",
    "expires",
    "max-length",
    "max-length-bytes",
    "overflow",
    "dead-letter-exchange",
    "dead-letter-routing-key",
    "dead-letter-strategy",
    "delivery-limit",
    "queue-leader-locator",
    "consumer-timeout",
    "alternate-exchange",
    "queue-version",
    "delayed-retry-type",
    "delayed-retry-min",
    "delayed-retry-max",
}
FEDERATION_POLICY_KEYS = {"federation-upstream", "federation-upstream-set"}
HANDLED_POLICY_KEYS = {"queue-mode", "queue-master-locator"} | FEDERATION_POLICY_KEYS
POLICY_INTEGER_MINIMUMS = {
    "max-length": 0,
    "max-length-bytes": 0,
    "message-ttl": 0,
    "expires": 1,
    "delivery-limit": None,
}
BUILTIN_EXCHANGES = {
    "",
    "amq.direct",
    "amq.topic",
    "amq.fanout",
    "amq.headers",
    "amq.match",
    "amq.rabbitmq.trace",
}
LOG_EXCHANGE = "amq.rabbitmq.log"
EVENT_EXCHANGE = "amq.rabbitmq.event"
TYPE_ALIASES = {
    "rabbit_classic_queue": "classic",
    "rabbit_quorum_queue": "quorum",
    "rabbit_stream_queue": "stream",
}
# Created by the RabbitMQ JMS client when it first connects, so absent on a new broker: a binding
# from one of them fails the import unless the file declares the exchange.
JMS_CLIENT_EXCHANGES = {
    "jms.durable.queues",
    "jms.durable.topic",
    "jms.temp.queues",
    "jms.temp.topic",
}
# Exchange types Amazon MQ does not offer (the delayed-message plugin is not in the plugin list).
UNSUPPORTED_EXCHANGE_TYPES = {"x-delayed-message"}
# Queue arguments that a JMS or AMQP client re-declaring the queue with different (usually
# empty) arguments would conflict with. Express this behaviour in policies instead.
# x-queue-type quorum matches a typeless declare (default filled in first) and a classic one (relaxed check), so it is not flagged.
CONFLICTING_QUEUE_ARGS = {
    "x-queue-type",
    "x-dead-letter-exchange",
    "x-dead-letter-routing-key",
    "x-max-length",
    "x-max-length-bytes",
    "x-message-ttl",
    "x-expires",
    "x-overflow",
    "x-delivery-limit",
}
# Single active consumer exists only as a queue argument; it cannot move to a policy.
SAC_ARG = "x-single-active-consumer"
SUPPORTED_USER_TAGS = {"administrator", "management", "monitoring", "policymaker"}
SESSION_QUEUE_PREFIXES = ("mqtt-subscription-", "mqtt-will-", "stomp-subscription-")
VERSION_RE = re.compile(r"([0-9]{1,9})\.([0-9]{1,9})(?:\.[0-9]+)?(?:[-+.].*)?")
POLICY_KINDS: tuple[tuple[str, type | tuple[type, ...]], ...] = (
    ("apply-to", str),
    ("pattern", str),
    ("definition", (dict, type(None))),
)
HASHED_FIELDS = set(
    "vhosts.name users.name permissions.user permissions.vhost topic_permissions.user "
    "topic_permissions.vhost topic_permissions.exchange exchanges.name exchanges.vhost "
    "exchanges.type queues.vhost queues.name bindings.vhost bindings.source bindings.destination "
    "policies.name policies.vhost policies.definition.dead-letter-exchange operator_policies.name "
    "parameters.name global_parameters.name".split()
)
# RabbitMQ v4.3.6 (rabbit_definitions.erl, rabbit_db_binding.erl, rabbit_mgmt_wm_definitions.erl): a
# binding whose source exchange, destination exchange or destination queue is missing, or a
# non-built-in amq.* exchange (the import skips those), makes POST /api/definitions return HTTP
# 400 resources_missing. The import creates bindings last and queues each one before the first
# error, so every other object in the file is still created, only routing through the binding
# is lost, and the broker stays usable.
IMPORT_FAILS = (
    "the import returns HTTP 400 resources_missing, and only routing through this binding is lost"
)
# Each undeclared binding end is a WARN that names the binding: an end that is not amq.* makes
# the import miss the binding only if the target broker lacks that end.
DECLARE_OR_REMOVE = "declare it in this file or remove the binding"
# The import skips every amq.* exchange declaration, so such an end never exists at import.
AMQ_SKIPPED = (
    "is not a built-in exchange, and the import skips every exchange whose name starts with 'amq.'"
)
NEVER_IMPORTS = "so this binding can never import"
RENAME_OR_REMOVE = "rename the exchange or remove the binding"
# Every stream finding points to the AWS page, which says only that streams are not supported.
STREAMS_PAGE = "see https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html"
SCOPED_EXPORT = "; with no users section either, this looks like a one-vhost export, so export the whole cluster"
GROUPED_ERRORS = {
    "out-of-scope": "rabbitmq_version is {names}; the skill moves RabbitMQ 4.3.x only, so this source is out of scope",
    "hash": "{n} user(s) carry a password_hash ({names}); replace each with a CHANGE_ME placeholder password",
    "super-stream": (
        "{n} exchange(s) are super streams ({names}); Amazon MQ for RabbitMQ does not support "
        "streams (" + STREAMS_PAGE + "); redesign them on quorum queues"
    ),
    "priority-type": "{n} policy priority(ies) are not integers ({names}); the import accepts only integers",
    "vhost": "{n} object(s) have a null or non-string vhost ({names}); set the vhost name or remove the object",
    "shape": "{n} field(s) have the wrong type ({names}); fix each one or remove its object",
}
GROUPED_WARNINGS = {
    "version": "rabbitmq_version is {names}, which this validator cannot read; confirm that the source runs 4.3.x",
    "product": "product_name is {names}, not RabbitMQ; confirm that this build uses no commercial feature",
    "classic": "{n} durable classic queue(s) ({names}) are not replicated on Amazon MQ; decide if each becomes quorum",
    "max-priority": "{n} queue(s) set x-max-priority ({names}); quorum queues do priorities differently, so test each",
    "trace": "{n} binding(s) from amq.rabbitmq.trace (to {names}) get messages only while tracing is on",
    "untyped": "{n} queue(s) have no type ({names}); each takes the vhost default type, so confirm the type it needs",
    "params": "{n} runtime parameter(s) ({names}); the converter keeps only integer vhost-limits, so check each",
    "session": (
        "{n} queue(s) hold MQTT or STOMP sessions ({names}); they import as ordinary queues but "
        "are left orphaned, because Amazon MQ for RabbitMQ offers neither MQTT nor STOMP; delete "
        "them after the move or skip them"
    ),
    "empty": "the file has no queues, exchanges, bindings or policies; check that it is a full export of a running node",
    "apply-to": "{n} policy match(es) on a queue type that apply-to excludes ({names}); fix apply-to or add a policy",
    "regex": "pattern cannot be checked for {n} policy(ies) ({names}), as Python cannot compile it; check it by hand",
    "tie": "{n} queue(s) match two or more policies at the same top priority ({names}); RabbitMQ applies one of them, and which one is not defined, so give the one each queue needs a higher priority",
}


class StructureError(ValueError):
    """The document is not shaped like a RabbitMQ definitions export."""


def s(value: Any) -> str:
    """Printable form of an input value: control characters escaped, length capped."""
    text = str(value)
    text = "".join(ch if ch.isprintable() else repr(ch)[1:-1] for ch in text)
    return text if len(text) <= 200 else text[:200] + "..."


def j(value: Any) -> str:
    """Printable JSON form of an input value, so false prints as false."""
    return s(json.dumps(value, default=str))


def unless_exists(kind: str) -> str:
    """The proviso of a binding-end WARN: that end may already exist on the target broker."""
    return f"unless that {kind} already exists on the broker you import into"


def binding_name(b: dict[str, Any]) -> str:
    """Printable name of a binding: source, destination (with its type), vhost, routing key."""
    dtype = b.get("destination_type")
    to = f"to {dtype} " if dtype in ("queue", "exchange") else "to "
    return (
        f"binding from exchange '{s(b.get('source', ''))}' {to}"
        f"'{s(b.get('destination'))}' in vhost '{s(b.get('vhost', '/'))}' with routing key "
        f"'{s(b.get('routing_key', ''))}'"
    )


def label(x: dict[str, Any]) -> str:
    """Printable vhost/name of an object, or only its name when its vhost is '/'."""
    return s(x.get("name")) if x.get("vhost", "/") == "/" else f"{s(x['vhost'])}/{s(x.get('name'))}"


def check_structure(defs: Any, source: str = "activemq") -> None:
    """Raise StructureError unless defs is an object whose sections are lists of objects."""
    if not isinstance(defs, dict):
        raise StructureError("top level must be a JSON object")
    for section in LIST_SECTIONS:
        if section not in defs or defs[section] is None:
            continue
        value = defs[section]
        if not isinstance(value, list) or not all(isinstance(x, dict) for x in value):
            raise StructureError(f"'{section}' must be a list of objects")
    for p in (defs.get("policies") or []) if source == "activemq" else ():
        if p.get("definition") is not None and not isinstance(p.get("definition"), dict):
            raise StructureError(f"policy '{s(p.get('name'))}': 'definition' must be an object")
    for q in (defs.get("queues") or []) if source == "activemq" else ():
        if q.get("arguments") is not None and not isinstance(q.get("arguments"), dict):
            raise StructureError(f"queue '{s(q.get('name'))}': 'arguments' must be an object")


QUEUE_APPLY_TO = ("all", "queues", "quorum_queues", "classic_queues")
QUORUM_APPLY_TO = ("all", "queues", "quorum_queues")


def plain_int(value: Any) -> TypeGuard[int]:
    """True for a JSON integer, which excludes booleans."""
    return isinstance(value, int) and not isinstance(value, bool)


def policy_priority(p: dict[str, Any]) -> int:
    """A policy's priority as this validator compares it; missing or not an integer counts as 0."""
    v = p.get("priority")
    return v if plain_int(v) else 0


def user_tags(u: dict[str, Any]) -> list[str]:
    """A user's tags, from a list or from the older comma-separated string."""
    tags = u.get("tags")
    if isinstance(tags, str):
        return [t.strip() for t in tags.split(",") if t.strip()]
    if isinstance(tags, list):
        return [str(t) for t in tags]
    return []


def matches_exchange(regex: Any, name: str) -> bool:
    """True when a permission regex matches the exchange name, or cannot be checked."""
    try:
        return re.search(str(regex), name) is not None
    except (re.error, OverflowError, RecursionError):
        return True


def missing_jms_rights(p: dict[str, Any]) -> list[str]:
    """For an ActiveMQ-source permission, the rights that do not reach jms.durable.queues.

    Every JMS client user declares jms.durable.queues and binds its queues from it, so it needs
    configure and read there. Write there is only for a user that sends, and rights on
    jms.durable.topic only for apps that use JMS topics, which this file does not show, so
    neither is checked. An empty or ^$ regex, a deliberate lockout, is skipped."""
    return [
        right
        for right in ("configure", "read")
        if p.get(right) not in ("", "^$", None)
        and not matches_exchange(p.get(right), "jms.durable.queues")
    ]


def missing_jms_write(p: dict[str, Any]) -> bool:
    """Whether an ActiveMQ-source permission sets a write regex that misses jms.durable.queues.

    The file cannot show whether the user sends, so the WARN is conditional. An empty or ^$
    write regex, the usual consumer-only grant, is skipped."""
    write = p.get("write")
    return write not in ("", "^$", None) and not matches_exchange(write, "jms.durable.queues")


def importable_exchange(name: Any) -> bool:
    """False for names a definitions import never creates: '' and names starting with amq."""
    return isinstance(name, str) and name != "" and not name.startswith("amq.")


def type_name(value: Any) -> Any:
    """A queue type with the rabbit_*_queue aliases of older exports mapped to their short name."""
    if not isinstance(value, str):
        return None
    lowered = value.lower()
    return TYPE_ALIASES.get(lowered, lowered)


def vhost_default_type(v: dict[str, Any]) -> Any:
    """A vhost's default queue type, from metadata or the top-level field."""
    meta = v["metadata"] if isinstance(v.get("metadata"), dict) else {}
    return type_name(meta.get("default_queue_type") or v.get("default_queue_type"))


def queue_type(q: dict[str, Any], vhost_defaults: dict[Any, Any]) -> str:
    """classic or quorum: x-queue-type, else the type field, else the vhost default, else quorum."""
    declared = type_name((q.get("arguments") or {}).get("x-queue-type") or q.get("type"))
    if declared not in ("classic", "quorum"):
        declared = vhost_defaults.get(q.get("vhost", "/"))
    return declared if declared in ("classic", "quorum") else "quorum"


def matching_policies(q: dict, policies: list, qtype: str) -> tuple[list, list, list]:
    """Queue policies of q's vhost whose pattern matches its name, then those whose apply-to covers
    qtype, as (priority, policy) pairs; then the top ones of the second. A bad pattern matches
    nothing."""
    kinds = ("all", "queues", f"{qtype}_queues")
    vhost, name, hits = q.get("vhost", "/"), str(q.get("name")), []
    for p in policies:
        try:
            same = p.get("vhost", "/") == vhost and p.get("apply-to", "all") in QUEUE_APPLY_TO
            if same and re.search(str(p.get("pattern", "")), name):
                hits.append((policy_priority(p), p))
        except (re.error, OverflowError, RecursionError):
            pass
    fits = [(r, p) for r, p in hits if p.get("apply-to", "all") in kinds]
    best = max((r for r, _ in fits), default=0)
    return hits, fits, [p for r, p in fits if r == best]


def queues_without_dlx(
    queues: list[dict[str, Any]],
    policies: list[dict[str, Any]],
    bindings: list[dict[str, Any]],
    argument_dlx: bool = False,
    vhost_defaults: dict[Any, Any] | None = None,
    tops: list | None = None,
) -> list[str]:
    """Queues whose effective policy sets no dead-letter-exchange, except the dead-letter queues.

    The effective policy is tops[i], else the highest-priority policy in the queue's vhost whose
    pattern matches the queue name and whose apply-to covers the queue's type (RabbitMQ applies
    one policy per queue). When several policies tie at that priority, RabbitMQ may apply any one
    of them, so the queue counts as covered only when each of them sets a dead-letter-exchange.
    With argument_dlx (a RabbitMQ source), an x-dead-letter-exchange queue argument also counts,
    and the queue that a default-exchange dead-letter routing key names is a dead-letter queue.
    """
    dlx_names = {
        (p.get("vhost", "/"), (p.get("definition") or {}).get("dead-letter-exchange"))
        for p in policies
    }
    routed_dead_letter_queues = set()
    if argument_dlx:
        tables = [(p.get("vhost", "/"), p.get("definition") or {}, "") for p in policies]
        tables += [(q.get("vhost", "/"), q.get("arguments") or {}, "x-") for q in queues]
        for vh, table, x in tables:
            dlx, key = table.get(x + "dead-letter-exchange"), table.get(
                x + "dead-letter-routing-key"
            )
            if isinstance(dlx, str):
                dlx_names.add((vh, dlx))
            if dlx == "" and isinstance(key, str):
                routed_dead_letter_queues.add((vh, key))
    dead_letter_queues = {
        (b.get("vhost", "/"), b.get("destination"))
        for b in bindings
        if b.get("destination_type") == "queue"
        and (b.get("vhost", "/"), b.get("source")) in dlx_names
    } | routed_dead_letter_queues
    uncovered = []
    for i, q in enumerate(queues):
        vh, name = q.get("vhost", "/"), q.get("name")
        if not isinstance(name, str) or (vh, name) in dead_letter_queues:
            continue
        if argument_dlx and (q.get("arguments") or {}).get("x-dead-letter-exchange") is not None:
            continue
        qtype = queue_type(q, vhost_defaults or {})
        top = tops[i] if tops else matching_policies(q, policies, qtype)[2]
        if not top or not all("dead-letter-exchange" in (p.get("definition") or {}) for p in top):
            # vhost/name for a RabbitMQ source, as its other grouped findings print
            uncovered.append(label(q) if argument_dlx else s(name))
    return sorted(uncovered)


def validate(
    defs: dict[str, Any], source: str = "activemq"
) -> tuple[list[str], list[str], list[str]]:
    """Return (errors, warnings, notes) for an already structure-checked definitions document."""
    errors: list[str] = []
    warnings: list[str] = []
    notes: list[str] = []
    err, warn, note = errors.append, warnings.append, notes.append
    from_rabbitmq = source == "rabbitmq"
    found: dict[str, list[str]] = defaultdict(list)
    topology = any(defs.get(k) for k in ("queues", "exchanges", "bindings", "policies"))
    if from_rabbitmq:
        version = defs.get("rabbitmq_version") or defs.get("rabbit_version")
        m = VERSION_RE.fullmatch(version) if isinstance(version, str) else None
        if not m or (int(m[1]), int(m[2])) != (4, 3):
            found["out-of-scope" if m else "version"] = [j(version)]
        if defs.get("product_name") not in (None, "RabbitMQ"):
            found["product"] = [j(defs["product_name"])]
        found["empty"] = [] if topology else [""]
    kept: dict[str, list[dict[str, Any]]] = {k: [] for k in LIST_SECTIONS}
    for section in LIST_SECTIONS:
        for i, x in enumerate(defs.get(section) or []):
            key = "name" if section == "vhosts" else "vhost"
            # a binding's vhost is checked in both modes: a non-string one cannot name a vhost
            strict = from_rabbitmq or section == "bindings"
            bad = [key] if strict and not isinstance(x.get(key, ""), str) else []
            inner = x["definition"] if isinstance(x.get("definition"), dict) else {}
            pairs = [*x.items(), *((f"definition.{k}", v) for k, v in inner.items())]
            bad += [
                k
                for k, v in pairs
                if f"{section}.{k}" in HASHED_FIELDS and isinstance(v, (list, dict))
            ]
            if (
                from_rabbitmq
                and section.endswith("policies")
                and not plain_int(x.get("priority", 0))
            ):
                found["priority-type"].append(f"{label(x)} in {section}")
            if from_rabbitmq and section == "policies":
                bad += [k for k, kind in POLICY_KINDS if k in x and not isinstance(x[k], kind)]
                try:
                    re.compile("" if "pattern" in bad else x.get("pattern", ""))
                except (re.error, OverflowError, RecursionError):
                    found["regex"].append(label(x))
            if (
                from_rabbitmq
                and section in ("queues", "exchanges", "bindings")
                and not isinstance(x.get("arguments"), (dict, type(None)))
            ):
                bad += ["arguments"]
            found["vhost"] += [f"{section}[{i}]"] if key in bad else []
            found["shape"] += [f"{section}[{i}] {k}" for k in dict.fromkeys(bad) if k != key]
            kept[section] += [] if bad else [x]
    defs = {**defs, **{k: v for k, v in kept.items() if k in defs}}

    vhosts = {v.get("name") for v in defs.get("vhosts") or []}
    if not vhosts:
        warn(
            "no vhosts section; objects must target vhosts that already exist on the broker (for example '/')"
            + (SCOPED_EXPORT if from_rabbitmq and topology and "users" not in defs else "")
        )
        vhosts = {"/"}
    for v in defs.get("vhosts") or []:
        metadata = v.get("metadata")
        dqt = metadata.get("default_queue_type") if isinstance(metadata, dict) else None
        field = "metadata.default_queue_type"
        if from_rabbitmq and dqt is None and v.get("default_queue_type"):
            dqt, field = v["default_queue_type"], "default_queue_type"
        dqt = TYPE_ALIASES.get(dqt, dqt) if from_rabbitmq and isinstance(dqt, str) else dqt
        vname = s(v.get("name"))
        if dqt is None or dqt in ("quorum", "undefined"):
            continue
        if dqt == "classic":
            warn(
                f"vhost '{vname}': {field} is classic; the import makes it the "
                "vhost default, so queues declared without x-queue-type become classic queues, which "
                "are not replicated, instead of quorum queues; remove the key or set it to quorum "
                "unless that is intended"
            )
        elif dqt == "stream":
            err(
                f"vhost '{vname}': {field} is stream; stream queues are not supported on Amazon "
                "MQ for RabbitMQ (" + STREAMS_PAGE + "), so set it to quorum or remove the key"
            )
        else:
            err(
                f"vhost '{vname}': {field} {j(dqt)} is not a queue type; set it "
                "to quorum or remove the key"
            )

    users = defs.get("users") or []
    user_names = set()
    for u in users:
        name = u.get("name", "")
        user_names.add(name)
        if name == "guest":
            err("user 'guest' is not supported on Amazon MQ for RabbitMQ; remove it")
        has_hash = "password_hash" in u and not (from_rabbitmq and u["password_hash"] == "")
        found["hash"] += [s(name)] if has_hash and from_rabbitmq else []
        if has_hash and not from_rabbitmq:
            err(
                f"user '{s(name)}' carries a password_hash; replace it with a CHANGE_ME placeholder "
                "password; provision fills in the real password before the import (never import "
                "source hashes)"
            )
        pw = u.get("password", "")
        if pw and not str(pw).startswith("CHANGE_ME"):
            warn(
                f"user '{s(name)}' has a literal password that is not a CHANGE_ME placeholder; "
                "keep real passwords out of this file; provision fills them in from Secrets Manager "
                "in a private copy before the import"
            )
        if not has_hash and not pw and from_rabbitmq:
            warn(
                f"user '{s(name)}' has no password; it keeps the sign-in method it had on the source, "
                "such as a client certificate or another backend, which the plan maps; give it no password"
            )
        elif "password_hash" not in u and not pw:
            warn(
                f"user '{s(name)}' has no password; add a CHANGE_ME placeholder (or use OAuth 2.0)"
            )
        other_tags = sorted({s(t) for t in user_tags(u)} - SUPPORTED_USER_TAGS)
        if other_tags:
            warn(
                f"user '{s(name)}' has tag(s) {other_tags}; Amazon MQ supports the administrator, "
                "management, monitoring and policymaker tags only, so remove the others or confirm "
                "how the broker treats them"
            )

    placeholders = sorted(
        s(u.get("name")) for u in users if str(u.get("password", "")).startswith("CHANGE_ME")
    )
    if placeholders:
        warn(
            f"{len(placeholders)} user(s) have CHANGE_ME placeholder passwords ({', '.join(placeholders)}); "
            "the import makes them working credentials, so provision fills in each user's real "
            "password from its own Secrets Manager secret in a private copy before the import "
            "(provision.md step 6)"
        )

    perms = defs.get("permissions") or []
    users_with_perms = {p.get("user") for p in perms}
    for name in sorted(user_names - users_with_perms, key=str):  # a null or numeric name too
        warn(f"user '{s(name)}' has no permissions entry; it cannot access any vhost")
    for p in perms:
        if p.get("user") not in user_names:
            warn(
                f"permissions reference user '{s(p.get('user'))}' not declared in this file "
                "(OK only if the user already exists on the broker)"
            )
        if p.get("vhost", "/") not in vhosts:
            warn(
                f"permissions for '{s(p.get('user'))}' target vhost '{s(p.get('vhost', '/'))}' not declared in this file"
            )
        if p.get("configure") in ("", None) and not from_rabbitmq:
            warn(
                f"user '{s(p.get('user'))}' has an empty 'configure' regex; JMS clients declare queues "
                "and exchanges when they create producers and consumers, so they need configure rights"
            )
        missing = [] if from_rabbitmq else missing_jms_rights(p)
        if missing:
            warn(
                f"user '{s(p.get('user'))}' on vhost '{s(p.get('vhost', '/'))}': the "
                f"{' and '.join(missing)} regex does not match the jms.* exchanges that every "
                "RabbitMQ JMS client user declares and binds its queues from (jms.durable.queues); "
                "add it, or the client fails with ACCESS_REFUSED. A user that sends also needs "
                "write there, and apps that use JMS topics need the same rights on jms.durable.topic"
            )
        elif not from_rabbitmq and missing_jms_write(p):
            warn(
                f"user '{s(p.get('user'))}' on vhost '{s(p.get('vhost', '/'))}': the write regex "
                "does not match jms.durable.queues, which the RabbitMQ JMS client publishes to; if "
                "this user sends, add it, or its first send fails with ACCESS_REFUSED (a "
                "consumer-only user needs no write right)"
            )

    exchanges = defs.get("exchanges") or []
    declared_ex = {
        (e.get("vhost", "/"), e.get("name"))
        for e in exchanges
        if importable_exchange(e.get("name"))
    }
    for e in exchanges:
        etype = e.get("type")
        offered = not from_rabbitmq or etype in VALID_EXCHANGE_TYPES
        if etype in UNSUPPORTED_EXCHANGE_TYPES or etype in (None, "") or not offered:
            err(
                f"exchange '{s(e.get('name'))}' has type '{s(etype)}', which Amazon MQ for RabbitMQ "
                f"does not offer (known types: {sorted(VALID_EXCHANGE_TYPES)})"
            )
        elif etype not in VALID_EXCHANGE_TYPES:
            warn(
                f"exchange '{s(e.get('name'))}' has type '{s(etype)}', which this validator does not "
                "know; confirm the target broker offers it before import"
            )
        stream = isinstance(e.get("arguments"), dict) and e["arguments"].get("x-super-stream")
        found["super-stream"] += [label(e)] if from_rabbitmq and stream in (True, "true") else []
        if str(e.get("name", "")).startswith("jms."):
            warn(
                f"exchange '{s(e.get('name'))}': jms.* exchanges are created by the RabbitMQ JMS client; "
                "pre-declare one only to pin its properties"
            )

    queues = defs.get("queues") or []
    declared_q = {(q.get("vhost", "/"), q.get("name")) for q in queues}
    vhost_list = (defs.get("vhosts") or []) if from_rabbitmq else []
    stream_vhosts = {v.get("name") for v in vhost_list if vhost_default_type(v) == "stream"}
    queues_with_source_args = 0
    source_arg_names: set[str] = set()
    for q in queues:
        name = label(q) if from_rabbitmq else s(q.get("name"))
        args = q.get("arguments") or {}
        qtype = (q.get("type") if from_rabbitmq else None) or args.get("x-queue-type")
        from_default = False  # the stream type comes from the vhost default
        if from_rabbitmq and qtype is None:
            stream = q.get("vhost", "/") in stream_vhosts
            qtype = "classic" if q.get("auto_delete") is True else "stream" if stream else None
            from_default = qtype == "stream"
        qtype = (
            TYPE_ALIASES.get(qtype, qtype) if from_rabbitmq and isinstance(qtype, str) else qtype
        )
        if from_default:
            err(
                f"queue '{name}': stream queues are not supported on Amazon MQ for RabbitMQ: it "
                f"has no type, so it takes the stream default of vhost '{s(q.get('vhost', '/'))}', "
                "which is not supported (see that vhost's ERROR); set the vhost "
                "default to quorum (and, if wanted, give the queue x-queue-type quorum)"
            )
        elif qtype == "stream":
            err(
                f"queue '{name}': stream queues are not supported on Amazon MQ for RabbitMQ "
                f"({STREAMS_PAGE}); use a quorum queue"
            )
        elif qtype is not None and qtype not in ("quorum", "classic"):
            err(f"queue '{name}': invalid x-queue-type '{s(qtype)}'")
        if from_rabbitmq and str(q.get("name")).startswith(SESSION_QUEUE_PREFIXES):
            found["session"].append(name)
        if "x-queue-mode" in args:
            err(
                f"queue '{name}': argument x-queue-mode is not supported on RabbitMQ 4.3 (the 4.3.0 "
                "release notes say declares that set it fail, and quorum queues never accept it); "
                "remove it here and from every application that declares this queue"
            )
        if "x-queue-version" in args and not (
            plain_int(args.get("x-queue-version")) and args.get("x-queue-version") == 2
        ):
            err(
                f"queue '{name}': x-queue-version is {j(args.get('x-queue-version'))}, and RabbitMQ "
                "4.3 accepts only 2 (classic queue storage version 1 was removed); remove the "
                "argument here and from every application that declares this queue"
            )
        if "x-queue-master-locator" in args:
            err(
                f"queue '{name}': argument x-queue-master-locator is rejected on RabbitMQ 4.3 (the "
                "queue_master_locator deprecated feature is denied by default); use "
                "x-queue-leader-locator here and in every application that declares this queue"
            )
        group_size = args.get("x-quorum-initial-group-size")
        if plain_int(group_size) and group_size > 3:
            expected = (
                "; this is expected for a RabbitMQ source, because the file keeps the argument so "
                "that applications that declare it can still re-declare the queue"
                if from_rabbitmq
                else ""
            )
            warn(
                f"queue '{name}': x-quorum-initial-group-size is {group_size}, but an Amazon MQ "
                "cluster has 3 nodes and keeps a replication factor of 3, so this queue gets 3 "
                f"replicas and survives 1 node down instead of {(group_size - 1) // 2}{expected}"
            )
        conflicting = CONFLICTING_QUEUE_ARGS & set(args)
        if type_name(args.get("x-queue-type")) == "quorum":
            conflicting.discard("x-queue-type")
        if from_rabbitmq and (conflicting or SAC_ARG in args):
            queues_with_source_args += 1
            source_arg_names.update(conflicting | ({SAC_ARG} & set(args)))
        elif conflicting:
            warn(
                f"queue '{name}': carries queue argument(s) {sorted(conflicting)}. Clients that "
                "re-declare the queue with other arguments can fail with 406 PRECONDITION_FAILED. "
                "Leave 'arguments' empty and move dead-lettering, limits and TTL into a policy; "
                "quorum is the default queue type when no type is given"
            )
        if SAC_ARG in args and not from_rabbitmq:
            warn(
                f"queue '{name}': {SAC_ARG} works only as a queue argument; every client that "
                "declares this queue must declare it with the same argument, or the re-declare can "
                "fail with 406 PRECONDITION_FAILED"
            )
        durable = q.get("durable", True)
        if durable is not True:
            err(
                f"queue '{name}': durable is {j(durable)}; RabbitMQ 4.3 rejects queues that are "
                "neither durable nor exclusive, and an import cannot create exclusive queues; set "
                "durable to true (a client that needs a temporary queue declares it exclusive itself)"
            )
        if (
            from_rabbitmq
            and qtype == "classic"
            and durable is True
            and not q.get("exclusive")
            and not q.get("auto_delete")
        ):
            found["classic"].append(name)
        found["max-priority"] += [name] if from_rabbitmq and "x-max-priority" in args else []
        found["untyped"] += [name] if from_rabbitmq and qtype is None else []
        arg_dlx = args.get("x-dead-letter-exchange")
        if (
            from_rabbitmq
            and isinstance(arg_dlx, str)
            and arg_dlx not in BUILTIN_EXCHANGES
            and (q.get("vhost", "/"), arg_dlx) not in declared_ex
        ):
            warn(
                f"queue '{name}': x-dead-letter-exchange '{s(arg_dlx)}' is not declared in this file; "
                "dead-lettered messages are dropped if it does not exist"
            )
    if queues_with_source_args:
        note(
            f"{queues_with_source_args} queue(s) keep queue arguments from the source export "
            f"({', '.join(sorted(source_arg_names))}), which is expected for a RabbitMQ source: their "
            "applications declare them with these arguments. An application that declares one of "
            "these queues with other arguments gets 406 PRECONDITION_FAILED, so change this file "
            "and the application together"
        )

    for b in defs.get("bindings") or []:
        vh, src = b.get("vhost", "/"), b.get("source", "")
        if from_rabbitmq and src == "amq.rabbitmq.trace":
            found["trace"].append(label(dict(b, name=b.get("destination"))))
        if src == LOG_EXCHANGE:
            err(
                f"binding source exchange '{LOG_EXCHANGE}' (vhost '{s(vh)}') exists only when a broker "
                "sets log.exchange = true, which is not one of the Amazon MQ configurable values, so "
                "the import returns HTTP 400 resources_missing for this binding; remove the "
                "binding (Amazon MQ sends broker logs to CloudWatch Logs)"
            )
        elif src == EVENT_EXCHANGE:  # an ERROR in both modes, not the amq.* WARN below
            err(
                f"binding source exchange '{EVENT_EXCHANGE}' (vhost '{s(vh)}') comes from the event "
                "exchange plugin, which Amazon MQ for RabbitMQ does not offer, so it does not exist "
                "at import; remove the binding"
            )
        elif "source" not in b or not isinstance(src, str):
            # malformed, so not one of the binding-end WARNs below: missing, null or not a string
            # (only an explicit "" is the default exchange)
            dtype = b.get("destination_type")
            to = f"{dtype} " if dtype in ("queue", "exchange") else ""
            err(
                f"binding to {to}'{s(b.get('destination'))}' (vhost '{s(vh)}', routing key "
                f"'{s(b.get('routing_key', ''))}') has "
                + ("no source" if "source" not in b else f"source {j(src)}")
                + "; a source must be an "
                "exchange name, so fix it or remove the binding"
            )
        elif src in JMS_CLIENT_EXCHANGES and (vh, src) not in declared_ex:
            # a WARN, not an ERROR
            warn(
                f"binding source exchange '{s(src)}' (vhost '{s(vh)}') is not declared and is not "
                f"a built-in, and it is created by the JMS client only when it first connects "
                f"({binding_name(b)}); {unless_exists('exchange')}, {IMPORT_FAILS}; "
                f"{DECLARE_OR_REMOVE}"
            )
        elif (
            src not in BUILTIN_EXCHANGES
            and src not in JMS_CLIENT_EXCHANGES
            and (vh, src) not in declared_ex
        ):
            if str(src).startswith("amq."):
                # a WARN, with no "unless it exists": the import never creates it
                warn(
                    f"binding source exchange '{s(src)}' (vhost '{s(vh)}') {AMQ_SKIPPED} "
                    f"({binding_name(b)}), {NEVER_IMPORTS}: {IMPORT_FAILS}; {RENAME_OR_REMOVE}"
                )
            else:
                # a WARN, not an ERROR
                warn(
                    f"binding source exchange '{s(src)}' (vhost '{s(vh)}') is not declared and is "
                    f"not a built-in ({binding_name(b)}); {unless_exists('exchange')}, "
                    f"{IMPORT_FAILS}; {DECLARE_OR_REMOVE}"
                )
        dest, dtype = b.get("destination"), b.get("destination_type")
        if dtype not in ("queue", "exchange"):
            err(
                f"binding to '{s(dest)}' (vhost '{s(vh)}') has invalid destination_type '{s(dtype)}'; "
                "use 'queue' or 'exchange'"
            )
        elif not isinstance(dest, str):
            # malformed, so not one of the binding-end WARNs below: missing, null or not a string
            # ("" is the default exchange, a built-in, so it gives no finding; a "" queue is not
            # declared)
            article = "a" if dtype == "queue" else "an"
            err(
                f"binding from exchange '{s(src)}' (vhost '{s(vh)}', routing key "
                f"'{s(b.get('routing_key', ''))}') has destination_type '{dtype}' but "
                + ("no destination" if "destination" not in b else f"destination {j(dest)}")
                + f"; a destination {dtype} must be {article} {dtype} name, so fix it or "
                "remove the binding"
            )
        elif dtype == "queue" and (vh, dest) not in declared_q:
            # a WARN, not an ERROR
            warn(
                f"binding destination queue '{s(dest)}' (vhost '{s(vh)}') is not declared in "
                f"this file ({binding_name(b)}); {unless_exists('queue')}, {IMPORT_FAILS}; "
                f"{DECLARE_OR_REMOVE}"
            )
        elif dtype == "exchange" and dest in JMS_CLIENT_EXCHANGES and (vh, dest) not in declared_ex:
            # a WARN, not an ERROR
            warn(
                f"binding destination exchange '{s(dest)}' (vhost '{s(vh)}') is not declared in "
                f"this file, and it is created by the JMS client only when it first connects "
                f"({binding_name(b)}); {unless_exists('exchange')}, {IMPORT_FAILS}; "
                f"{DECLARE_OR_REMOVE}"
            )
        elif (
            dtype == "exchange" and (vh, dest) not in declared_ex and dest not in BUILTIN_EXCHANGES
        ):
            if str(dest).startswith("amq."):
                # a WARN, with no "unless it exists": the import never creates it
                warn(
                    f"binding destination exchange '{s(dest)}' (vhost '{s(vh)}') {AMQ_SKIPPED} "
                    f"({binding_name(b)}), {NEVER_IMPORTS}: {IMPORT_FAILS}; {RENAME_OR_REMOVE}"
                )
            else:
                # a WARN, not an ERROR
                warn(
                    f"binding destination exchange '{s(dest)}' (vhost '{s(vh)}') is not declared "
                    f"in this file ({binding_name(b)}); {unless_exists('exchange')}, "
                    f"{IMPORT_FAILS}; {DECLARE_OR_REMOVE}"
                )

    policies = defs.get("policies") or []
    has_dlx = False
    for p in policies:
        definition = p.get("definition") or {}
        pname = s(p.get("name"))
        apply_to = p.get("apply-to", "all")
        cmq_keys = CMQ_POLICY_KEYS & set(definition)
        if cmq_keys:
            err(
                f"policy '{pname}' contains classic-mirroring keys {sorted(cmq_keys)}; they do not exist on "
                "RabbitMQ 4.x (replication comes from quorum queues)"
            )
        if "queue-master-locator" in definition:
            err(
                f"policy '{pname}' sets queue-master-locator, which RabbitMQ 4.3 rejects (the "
                "queue_master_locator deprecated feature is denied by default); use queue-leader-locator"
            )
        if "queue-mode" in definition and apply_to in QUORUM_APPLY_TO:
            others = ", ".join(sorted(str(k) for k in definition if k != "queue-mode"))
            err(
                f"policy '{pname}' sets queue-mode and applies to {s(apply_to)}: Amazon MQ for "
                "RabbitMQ applies a policy's attributes all or none, and a policy for quorum "
                "queues must not set queue-mode, so it drops the whole policy for quorum queues"
                + (f", and every other key in it ({s(others)}) is lost too" if others else "")
                + "; remove queue-mode, or split the policy with apply-to classic_queues"
            )
        elif "queue-mode" in definition:
            warn(
                f"policy '{pname}': queue-mode has no effect on RabbitMQ 4.x classic queues; "
                "you can remove it"
            )
        for k in sorted(FEDERATION_POLICY_KEYS & set(definition) if from_rabbitmq else ()):
            warn(
                f"policy '{pname}' sets {k}, which starts federation from the upstreams it names; the "
                "skill does not migrate federation, so remove the key, and recreate federation after "
                "cutover if you still need it"
            )
        if from_rabbitmq and "queue-version" in definition:
            warn(
                f"policy '{pname}' on vhost '{s(p.get('vhost', '/'))}' sets queue-version, which has "
                "no use on RabbitMQ 4.x; remove it"
            )
        handled = (
            HANDLED_POLICY_KEYS if from_rabbitmq else HANDLED_POLICY_KEYS - {"federation-upstream"}
        )
        unknown_keys = set(definition) - KNOWN_POLICY_KEYS - CMQ_POLICY_KEYS - handled
        for k in sorted(unknown_keys):
            warn(
                f"policy '{pname}': key '{s(k)}' is not in the known-safe list; verify it is valid on 4.x"
            )
        if not definition:
            err(f"policy '{pname}' has an empty definition, which the import rejects")
        for k, minimum in POLICY_INTEGER_MINIMUMS.items():
            if k not in definition:
                continue
            value = definition[k]
            if plain_int(value) and (minimum is None or value >= minimum):
                continue
            accepted = "an integer" if minimum is None else f"an integer of {minimum} or more"
            fix = (
                "replace the CHANGE_ME placeholder with a real value"
                if str(value).startswith("CHANGE_ME")
                else "fix the value"
            )
            err(
                f"policy '{pname}': {k} is {j(value)}, but the import accepts only {accepted}; "
                f"{fix}"
            )
        unset_limits = " or ".join(k for k in ("max-length", "overflow") if k not in definition)
        limit_keys = sorted({"max-length", "max-length-bytes"} & set(definition))
        # the agent wrote an ActiveMQ-source file, so an unset overflow is never a source choice
        drop_head = (
            not from_rabbitmq
            and apply_to in QUEUE_APPLY_TO
            and bool(limit_keys)
            and "overflow" not in definition
        )
        if drop_head:
            err(
                f"policy '{pname}' sets {' and '.join(limit_keys)} without overflow, so a full "
                "queue drops its oldest messages (drop-head, the default) and the publisher gets "
                "no error; add overflow reject-publish"
            )
        if p.get("vhost", "/") == "/" and apply_to in QUEUE_APPLY_TO and policy_priority(p) <= 1:
            raw_priority = p.get("priority")
            shown = "no priority" if raw_priority is None else f"priority {s(raw_priority)}"
            warn(
                f"policy '{pname}' on vhost '/' has {shown}: on a cluster broker the Amazon MQ default "
                "policies there have priority 1, so this policy needs a priority above 1 to apply to "
                "the queues that they also match"
            )
        elif (
            p.get("vhost", "/") == "/"
            and apply_to in QUEUE_APPLY_TO
            and unset_limits
            and not drop_head
        ):
            warn(
                f"policy '{pname}' on vhost '/' has priority {policy_priority(p)} and replaces the "
                f"Amazon MQ default policies for the queues it matches, but sets no {unset_limits}; "
                "copy the default's limit for the target's instance type and deployment mode (a "
                "cluster or mq.m7g.medium sets one; a single instance from mq.m7g.large up sets none)"
            )
        if definition.get("overflow") == "reject-publish-dlx" and apply_to in QUORUM_APPLY_TO:
            warn(
                f"policy '{pname}' sets overflow reject-publish-dlx, which quorum queues do not support; "
                "a quorum queue uses drop-head instead and drops its oldest messages at the length "
                "limit; use reject-publish"
            )
        if (
            definition.get("dead-letter-strategy") == "at-least-once"
            and definition.get("overflow") != "reject-publish"
        ):
            warn(
                f"policy '{pname}' sets dead-letter-strategy at-least-once without overflow "
                "reject-publish, so RabbitMQ falls back to at-most-once dead-lettering; add overflow "
                "reject-publish to this policy"
            )
        dlx = definition.get("dead-letter-exchange")
        if dlx is not None:
            has_dlx = True
            vh = p.get("vhost", "/")
            if (
                dlx not in BUILTIN_EXCHANGES and (vh, dlx) not in declared_ex
            ):  # jms.* do not exist yet either
                warn(
                    f"policy '{pname}': dead-letter-exchange '{s(dlx)}' is not declared in this file; "
                    "dead-lettered messages are dropped if it does not exist"
                )
    if from_rabbitmq and any(
        (q.get("arguments") or {}).get("x-dead-letter-exchange") is not None for q in queues
    ):
        has_dlx = True

    vhost_defaults = {v.get("name"): vhost_default_type(v) for v in defs.get("vhosts") or []}
    limited_vhosts: set[Any] = set()
    if from_rabbitmq:
        limited_vhosts = {
            p.get("vhost", "/")
            for p in policies
            if p.get("apply-to", "all") in QUEUE_APPLY_TO
            and {"max-length", "max-length-bytes"} & set(p.get("definition") or {})
        }
    empty = vhosts - limited_vhosts - {"/"} - {q.get("vhost", "/") for q in queues}
    unlimited: dict[Any, list[str]] = {v: [] for v in empty if from_rabbitmq}
    tops: list = []
    for q in queues:
        vh, args = q.get("vhost", "/"), q.get("arguments") or {}
        loose = from_rabbitmq and (q.get("type") or args.get("x-queue-type")) is None
        qtype = "classic" if loose and q.get("auto_delete") is True else None
        hits, fits, top = matching_policies(q, policies, qtype or queue_type(q, vhost_defaults))
        tops.append(top)
        tied = [{"x-" + k for k in p.get("definition") or {}} for p in top]
        keys = set.intersection(*tied) if tied else set()
        keys |= set(args) if from_rabbitmq else set()
        if len({json.dumps(p.get("definition"), sort_keys=True, default=str) for p in top}) > 1:
            found["tie"].append(f"{label(q)}: {', '.join(label(p) for p in top)}")
        if vh != "/" and not keys & {"x-max-length", "x-max-length-bytes"}:
            unlimited.setdefault(vh, []).append(s(q.get("name")))
        if from_rabbitmq:
            twins = {(t.get("pattern"), r) for r, t in fits}
            miss = [p for r, p in hits if (p.get("pattern"), r) not in twins]
            found["apply-to"] += [f"{label(p)} ({s(p.get('apply-to'))}): {label(q)}" for p in miss]
    for vh in sorted(unlimited, key=str):
        what = f"{len(unlimited[vh])} queue(s)" if unlimited[vh] else "queues that apps create"
        what += f" ({', '.join(unlimited[vh])})" if from_rabbitmq and unlimited[vh] else ""
        warn(
            f"vhost '{s(vh)}': Amazon MQ adds its default policies to vhost '/' only, so the "
            f"{what} here have no default length limit; add a policy with "
            "max-length and overflow reject-publish, or decide that they need none"
        )

    if queues and not has_dlx:
        if from_rabbitmq:
            warn(
                "no policy or queue argument sets a dead-letter exchange: on quorum queues a message "
                "is dropped after 20 counted (failed) deliveries (the RabbitMQ 4 default delivery limit) unless "
                "a dead-letter target is configured; add a DLX policy and DLQ queues"
            )
        else:
            warn(
                "no policy sets dead-letter-exchange: on quorum queues a message is dropped after 20 "
                "counted (failed) deliveries (the RabbitMQ 4 default delivery limit) unless a dead-letter target "
                "is configured; add a DLX policy and DLQ queues"
            )
    elif queues:
        uncovered = queues_without_dlx(
            queues, policies, defs.get("bindings") or [], argument_dlx=from_rabbitmq, tops=tops
        )
        if uncovered:
            shown = ", ".join(uncovered[:10]) + (", ..." if len(uncovered) > 10 else "")
            if from_rabbitmq:
                warn(
                    f"{len(uncovered)} queue(s) get no dead-letter exchange from their effective policy "
                    f"or an x-dead-letter-exchange argument ({shown}), so on quorum queues a message is "
                    "dropped after 20 counted (failed) deliveries; extend a DLX policy to them"
                )
            else:
                warn(
                    f"{len(uncovered)} queue(s) are not covered by a dead-letter policy ({shown}): "
                    "their effective policy (highest priority match) sets no dead-letter-exchange, so on quorum "
                    "queues a message is dropped after 20 counted (failed) deliveries; extend a DLX policy to them"
                )

    if defs.get("operator_policies"):
        warn(
            "'operator_policies' present; operator policy changes are disabled on Amazon MQ by default"
        )
    if defs.get("global_parameters"):
        warn(
            "'global_parameters' present; these are usually cluster-scoped and managed by Amazon MQ"
        )
    for param in defs.get("parameters") or []:
        if param.get("component", "") in ("federation-upstream", "shovel"):
            warn(
                f"runtime parameter '{s(param.get('name'))}' ({s(param.get('component'))}): check the "
                "Amazon MQ plugin restrictions for shovel and federation before import"
            )
        elif from_rabbitmq:
            found["params"].append(f"{label(param)} ({s(param.get('component'))})")
    for groups, add in ((GROUPED_ERRORS, err), (GROUPED_WARNINGS, warn)):
        for k in filter(found.get, groups):
            add(groups[k].format(n=len(found[k]), names=", ".join(found[k])))
    return errors, warnings, notes


def finite(text: str) -> float:
    """json.loads hook for NaN, Infinity and every float: raises unless the value is finite."""
    value = float(text)
    if math.isfinite(value):
        return value
    raise ValueError("NaN, Infinity and numbers too large for a float are not allowed")


def load(path: str, source: str = "activemq") -> dict[str, Any]:
    """Read and structure-check a definitions file. Raises OSError, ValueError or StructureError."""
    with open(path, "rb") as f:
        data = f.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise StructureError(f"input too large (limit {MAX_INPUT_BYTES} bytes)")
    hooks: dict[str, Any] = (
        {"parse_constant": finite, "parse_float": finite} if source == "rabbitmq" else {}
    )
    defs = json.loads(data.decode("utf-8-sig" if hooks else "utf-8"), **hooks)
    check_structure(defs, source)
    return defs


def parse_args(argv: list[str]) -> argparse.Namespace:
    """Parse the command line. A usage error exits 2, and --help exits 0."""
    parser = argparse.ArgumentParser(
        description=(
            "Validate a RabbitMQ definitions.json before it is imported into Amazon MQ for "
            "RabbitMQ 4.x. Read-only; prints INFO, WARN and ERROR lines, then a RESULT line."
        ),
        epilog=(
            "Exit codes: 0 OK (warnings allowed), 1 errors found, 2 unreadable, too large, "
            "not a definitions document, or invalid arguments."
        ),
        allow_abbrev=False,
    )
    parser.add_argument("definitions", metavar="definitions.json", help="the file to check")
    parser.add_argument(
        "--source",
        choices=SOURCES,
        default="activemq",
        help=(
            "where the file came from: activemq (default) for a file written from an ActiveMQ "
            "source, rabbitmq for a RabbitMQ 4.x export or a file that "
            "convert_rabbitmq_definitions.py converted from one"
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns the process exit code."""
    args = parse_args(sys.argv[1:] if argv is None else argv)
    try:
        defs = load(args.definitions, args.source)
    except StructureError as e:
        print(f"FATAL: {e}")
        return 2
    except (OSError, ValueError, RecursionError) as e:
        # json.JSONDecodeError and UnicodeDecodeError are ValueErrors
        print(f"FATAL: cannot read or parse the input file: {s(e)}")
        return 2
    try:
        errors, warnings, notes = validate(defs, args.source)
    except Exception as e:
        print(f"FATAL: cannot check the input file: unexpected {type(e).__name__}")
        return 2

    for n in notes:
        print(f"INFO:  {n}")
    for w in warnings:
        print(f"WARN:  {w}")
    for err in errors:
        print(f"ERROR: {err}")
    counts = (
        f"{len(defs.get('queues') or [])} queues, {len(defs.get('exchanges') or [])} exchanges, "
        f"{len(defs.get('bindings') or [])} bindings, {len(defs.get('users') or [])} users, "
        f"{len(defs.get('policies') or [])} policies"
    )
    if errors:
        print(f"\nRESULT: FAIL, {len(errors)} error(s), {len(warnings)} warning(s) ({counts})")
        return 1
    print(f"\nRESULT: OK, 0 errors, {len(warnings)} warning(s) ({counts})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
