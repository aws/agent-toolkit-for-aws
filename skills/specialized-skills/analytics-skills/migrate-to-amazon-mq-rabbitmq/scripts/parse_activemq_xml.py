#!/usr/bin/env python3
"""Parse an ActiveMQ activemq.xml (self-managed or an Amazon MQ configuration) into a JSON inventory.

Usage: python3 parse_activemq_xml.py <activemq.xml | -> [-o inventory.json]
       (- reads the XML from standard input, so it never has to be saved to a file)
Exit codes: 0 = parsed, 2 = unreadable, unsafe or not an ActiveMQ broker configuration, or
Python older than 3.10.

Deterministic and read-only. It reports only what is in the file: destinations, policies,
access-control entries, virtual destinations, connectors, which plugins are present, and
migration-relevant flags (facts, not verdicts). The skill's references turn the flags into
a verdict. A ${...} placeholder that decides schedulerSupport, sendFailIfNoSpace or a transport
connector's scheme is never read as absent: it gets a flag that asks for the resolved value (for
a connector, with a protocol its name suggests). No network access, no environment access, no
subprocesses.

Safety:
  - input larger than MAX_INPUT_BYTES is refused;
  - any DOCTYPE or ENTITY declaration is refused before parsing, so external entities and
    entity expansion ("billion laughs") never reach the XML parser;
  - secrets: a deliberately simple check (the conf reader's, same text) hides only obvious
    secrets as "<redacted>": a secret-named attribute (password, pwd, secret, token, credential,
    cookie, an access, private, API, signing or store key, authorization, verifier, assertion,
    or a local name or last dotted part of sig or pw), the value of a name/value or key/value
    pair (a Spring <property> or map <entry>) whose name is secret-named, and a value that holds
    encrypted:, a PEM block, a user:password@ or token@, a Bearer or Basic credential, a JWT or a
    secret-named query parameter, also after one %-decoding. Such a value keeps only its scheme
    prefix (static:(tcp://<redacted>), so the host and the other query options are hidden too.
    A name is secret when it holds a secret word or stem or ends in sig or pw; a bare "key = v"
    with blanks around the '=' shows, where "key=v" hides; a suffixed ticket or session id
    (ticket.value, x-ticket-id) shows, where plain ticket= and session_id= hide; a parameter name
    inside a value is read from its last 256 characters.
    may_contain_secrets lists each place hidden, each secret-named element with text, and each
    value shown that looks random: the agent tells the user. A filteredDestination selector
    hidden this way stays hidden and gets a flag asking the user for its property names and
    values, which the routing needs. Shown as they are (limits): a
    secret in base64 or encoded twice, a password with no name, a name with a look-alike letter,
    a name in a nested Spring <key> element, hex in one letter case under a name that is not
    secret (not warned about either: it has no second letter case). Users and
    passwords of authentication plugins are never read.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Iterator
from urllib.parse import unquote
from xml.etree import ElementTree
from xml.etree.ElementTree import Element
from xml.parsers import expat

if sys.version_info < (3, 10):  # noqa: UP036 - the skill counts an older Python as no Python
    print(
        f"FATAL: this script needs Python 3.10 or later, not {sys.version.split()[0]}",
        file=sys.stderr,
    )
    sys.exit(2)

from typing import TypedDict  # noqa: E402 - Python 3.8+, so after the version check

MAX_INPUT_BYTES = 5 * 1024 * 1024
REDACTED = "<redacted>"
# ActiveMQ transport and composite schemes, as inclusive() names them: a hidden URI keeps a
# prefix made only of these
TRANSPORTS = frozenset(
    "tcp nio ssl auto amqp stomp mqtt ws wss vm static failover primary-replica multicast "
    "discovery http https udp peer fanout broker mock zeroconf rendezvous mcast network "
    "openwire".split()
)
MAY_CONTAIN_SECRETS = (
    "This configuration may hold secrets at these places. Tell the user which elements and "
    "attributes (never a value), that this parser hides only obvious secrets, and that a secret "
    "in a file or chat they share with you is exposed to you: ask them to keep secrets out and "
    "to rotate any they shared. Where shown is true, the value was not hidden (it is in this "
    "inventory if the parser copies that attribute) and may be a secret: never repeat or write it."
)
# The simple secret check: SECRET_WORDS through looks_random are the same text in
# read_rabbitmq_conf.py (a test keeps them equal). Every check is linear in the value's length.
_DTD = re.compile(rb"<!\s*(DOCTYPE|ENTITY)", re.IGNORECASE)
# ActiveMQ's static failover transport scheme is "masterslave:"; output names it inclusively.
# Only the URI scheme is rewritten, never identifiers such as queue, group or broker names.
_MASTERSLAVE_SCHEME = re.compile(r"(^|[(,\s])masterslave:", re.IGNORECASE)
SELECTIVE_ROUTING_ELEMENTS = (
    "staticallyIncludedDestinations",
    "dynamicallyIncludedDestinations",
    "excludedDestinations",
)
# Plugins that already get their own flag (authentication, authorization, redelivery).
FLAGGED_ELSEWHERE_PLUGINS = frozenset(
    {
        "simpleAuthenticationPlugin",
        "jaasAuthenticationPlugin",
        "jaasCertificateAuthenticationPlugin",
        "jaasDualAuthenticationPlugin",
        "authorizationPlugin",
        "redeliveryPlugin",
    }
)

# A protocol word in a transport connector's name or ${...} URI, read in lower case: the hint
# for a URI the file does not resolve
PROTOCOL_HINT = re.compile(r"stomp|mqtt|amqp|websocket|(?<![a-z])(?:wss?|auto)(?![a-z])")
PROTOCOL_NAMES = {"stomp": "STOMP", "mqtt": "MQTT", "amqp": "AMQP 1.0", "websocket": "WebSocket"}
PROTOCOL_NAMES.update({"ws": "WebSocket", "wss": "WebSocket", "auto": "auto (several protocols)"})

MANAGED_POLICY_ATTRIBUTES = (
    "gcInactiveDestinations",
    "inactiveTimeoutBeforeGC",
    "inactiveTimoutBeforeGC",  # misspelling that ActiveMQ and Amazon MQ also accept
    "producerFlowControl",
)

SECRET_WORDS = (
    r"pass(?:word|wd|phrase)?|pwd|secret|token|credential|cookie|access[-_. ]?key"
    r"|private[-_. ]?key|api[-_. ]?key|signing[-_. ]?key|store[-_. ]?key|authorization"
    r"|verifier|assertion"
)
# secret stems, for a key, an attribute or a parameter name alike: a compound whose head makes
# it a secret (apiKey, account_key, authCode, x-auth, session-id), never a bare key or code
SECRET_STEMS = (
    r"(?:client|account|master|shared|encryption|subscription|app|sas|session|auth|oauth|secret"
    r"|hmac)[-_. ]?key|(?:auth|oauth|access|pass|otp|verification|mfa|totp)[-_. ]?code"
    r"|(?:^|[-_.:/ ])x[-_. ]?auth|(?:^|[-_.:/ ])ticket(?![\w.-])|(?<=[a-z0-9])Ticket(?![\w.-])"
    r"|j?session[-_. ]?id(?![\w.-])|signature|jwt|bearer|hmac"
)
SECRET_KEY = re.compile(SECRET_WORDS + "|" + SECRET_STEMS, re.IGNORECASE)
SECRET_PARAM = re.compile(SECRET_WORDS + "|" + SECRET_STEMS, re.IGNORECASE)
# a whole last name part: after the start or a }, :, ., /, _ or -, or camel case (userPw)
EXACT_END = r"(?i:(?:^|[}:./_-])(?:sig|pw))$|(?<=[a-z0-9])(?:Sig|Pw|PW)$"
EXACT_KEY = re.compile(EXACT_END)
EXACT_PARAM = re.compile(  # key, code, auth, a session id, otp or pin: start or a dotted part
    EXACT_END + r"|(?i:(?:^|[}:./])(?:key|code|auth|j?session(?:[-_]?id)?|t?otp|pin))$"
)
MAX_NAME = 256  # a longer name is read from its last MAX_NAME characters (a name is short)
PARAM_SPLIT = re.compile(r"[\s?&;#,()|{}\[\]<>\"']")
BEARER = re.compile(r"\b(?:bearer|basic)(?:\s|\+|%20)+[\"']?[^\s\"',]", re.IGNORECASE)
TOKEN = re.compile(r"[A-Za-z0-9_.-]+")
OPAQUE = re.compile(r"[A-Za-z0-9+=]{32,}")


def secret_name(name: str, param: bool = False) -> bool:
    """A key, attribute or parameter name counts as secret when it holds a secret word or a
    secret stem (apiKey, account.key, authCode, x-auth, session-id, ticket, jwt, signature), or
    its last part is sig or pw (after the start, a '}', ':', '.', '/', '_' or '-', or in camel
    case: userPw). A parameter name also counts when its last part after the start or a '}', ':',
    '.' or '/' is key, code, auth, a session id, otp, totp or pin (x.code), so routing_key,
    error_code, errorCode and needClientAuth still show. A parameter name inside a value is read
    from its last MAX_NAME characters."""
    words, exact = (SECRET_PARAM, EXACT_PARAM) if param else (SECRET_KEY, EXACT_KEY)
    return bool(words.search(name) or exact.search(name))


def borrowed_name(name: str) -> bool:
    """A name taken from the text before a lone '=': only a secret word, a secret stem, sig or
    pw counts, so "access key = x" is a secret and "code = 5" is not. A bare exact name with a
    blank around its '=' ("key = v") therefore shows, where "key=v" hides."""
    return bool(SECRET_PARAM.search(name) or EXACT_KEY.search(name))


def shape_why(value: str) -> str | None:
    """Why a value is an obvious secret, or None."""
    low = value.lower()
    if "encrypted:" in low:
        return "an encrypted: value"
    if "-----begin" in low:
        return "a PEM block"
    at = value.rfind("@")
    if at > 0 and ":" in value[:at]:
        return "a user:password@ or token@"
    if BEARER.search(value):
        return "a Bearer or Basic credential"
    for m in TOKEN.finditer(value):
        start = m.group().find("eyJ")
        if start >= 0 and m.group().count(".", start) >= 2:
            return "a JWT"
    pieces = [p for p in PARAM_SPLIT.split(value) if p]
    # each distinct name is matched once per rule, so a long value stays cheap and the stricter
    # borrowed-name rule never stands in for the plain one
    tested: dict[bool, set[str]] = {True: set(), False: set()}
    for i, part in enumerate(pieces):  # name=value, or name: value with the ':' last
        names = part.split("=")[:-1] + ([part[:-1]] if part.endswith(":") else [])
        for k, name in enumerate(names):
            if name:
                candidates, own = [name], True
            else:  # "access key = x": the name is a piece before, or two joined ("access key")
                before = pieces[max(0, i - 2) : i] if i and not k else []
                candidates, own = ([" ".join(before), before[-1]] if before else []), False
            for candidate in candidates:
                candidate = candidate[-MAX_NAME:]  # a name is short; this bounds the cost
                if candidate in tested[own]:
                    continue
                tested[own].add(candidate)
                if secret_name(candidate, param=True) if own else borrowed_name(candidate):
                    return "a secret-named parameter"
    return None


def hidden_why(value: str) -> str | None:
    """Why a value is an obvious secret, as it is or after one %-decoding, or None."""
    why = shape_why(value)
    if why is None and "%" in value and shape_why(unquote(value)):
        why = "a %-encoded secret"
    return why


def looks_random(value: str) -> bool:
    """32 or more letters, digits, + or = in a run, with upper case, lower case and a digit. A
    UUID never matches, because its hyphens break the run. Hex in one case (a hash, checksum,
    fingerprint or commit id, or a key written that way) never matches either: it has no second
    letter case. Only mixed-case hex, like base64 or a random token, is warned about."""
    for m in OPAQUE.finditer(value):
        run = m.group()
        mixed = any(c.isupper() for c in run) and any(c.islower() for c in run)
        if mixed and any(c.isdigit() for c in run):
            return True
    return False


class UnsafeInputError(ValueError):
    """The input is refused for safety (size or DTD), not because it is malformed."""


class PolicyChild(TypedDict):
    """A policyEntry child (for example deadLetterStrategy): its own attributes and its grandchildren."""

    element: str
    attributes: dict[str, str]
    detail: list[dict[str, dict[str, str]]]


class PolicyEntry(TypedDict):
    """A destination policyEntry: destination match, attributes, nested children."""

    match: dict[str, str]
    attributes: dict[str, str]
    children: list[PolicyChild]


class Destinations(TypedDict):
    """Declared queues and topics (physical names)."""

    queues: list[str]
    topics: list[str]


class _CompositeDestinationRequired(TypedDict):
    """The keys every CompositeDestination has."""

    type: str
    name: str | None
    # JSON wire key in the inventory output; must stay mixedCase.
    forwardTo: list[dict[str, str | None]]  # noqa: N815


class CompositeDestination(_CompositeDestinationRequired, total=False):
    """A compositeQueue or compositeTopic and its forwarding targets."""

    # Optional key (total=False); stdlib-only form of NotRequired, which is Python 3.11+.
    forwardOnly: str  # noqa: N815


class VirtualDestinations(TypedDict):
    """Virtual topics and composite destinations."""

    virtual_topics: list[dict[str, str]]
    composite_destinations: list[CompositeDestination]


class Flag(TypedDict):
    """A migration-relevant fact (not a judgment) surfaced for the report."""

    severity: str
    flag: str
    detail: str


class Summary(TypedDict):
    """Counts derived from the inventory, appended after parsing."""

    queues: int
    topics: int
    policy_entries: int
    virtual_destinations: int
    authorization_entries: int
    flags: dict[str, int]


class _InventoryRequired(TypedDict):
    """The keys every Inventory has."""

    broker_attributes: dict[str, str]
    destinations: Destinations
    policy_entries: list[PolicyEntry]
    virtual_destinations: VirtualDestinations
    authorization_entries: list[dict[str, str]]
    temp_destination_authorization: list[dict[str, str]]
    redelivery_policies: list[dict[str, str]]
    network_connectors: list[dict[str, object]]
    transport_connectors: list[dict[str, str]]
    plugins_seen: list[str]
    features_present: dict[str, bool]
    flags: list[Flag]
    may_contain_secrets: dict[str, object] | None


class Inventory(_InventoryRequired, total=False):
    """The complete parsed inventory of an activemq.xml broker configuration."""

    # Optional key (total=False); stdlib-only form of NotRequired, which is Python 3.11+.
    summary: Summary


def ns_of(el: Element) -> str:
    """Namespace prefix of an element tag, for example '{http://...}' or ''."""
    t = el.tag if isinstance(el.tag, str) else ""
    return t[: t.index("}") + 1] if t.startswith("{") else ""


def tag(el: Element) -> str:
    """Local (namespace-stripped) tag name of an element."""
    return el.tag.replace(ns_of(el), "") if isinstance(el.tag, str) else ""


def plugin_name(el: Element) -> str:
    """A broker plugin's tag name, or the class name of a Spring <bean class="..."> plugin."""
    name = tag(el)
    return (attrs(el).get("class") or "").strip() or name if name == "bean" else name


def find_all(root: Element, name: str) -> Iterator[Element]:
    """All descendants whose local tag matches `name`.

    Namespace-agnostic on purpose: Amazon MQ configurations use the ActiveMQ core namespace,
    a full activemq.xml may wrap <broker> in Spring <beans>, and hand-written files sometimes
    carry no namespace. A hard-coded namespace would silently produce an empty inventory.
    """
    return (el for el in root.iter() if tag(el) == name)


def inclusive(value: str) -> str:
    """Show the ActiveMQ masterslave: transport scheme as primary-replica:."""
    return _MASTERSLAVE_SCHEME.sub(lambda m: m.group(1) + "primary-replica:", value)


def local_name(key: str) -> str:
    """An attribute's local name: without its {namespace} or prefix: part ({ns}pw, p:pw)."""
    return key.rsplit("}", 1)[-1].rsplit(":", 1)[-1]


def pair_is_secret(el: Element) -> bool:
    """A name/value pair (a Spring <property> name, a map <entry> key) whose name is secret."""
    names = [v for k, v in el.attrib.items() if local_name(k) in ("name", "key")]
    return any(secret_name(n) for n in names)


def attr_whys(el: Element) -> dict[str, str | None]:
    """Why each attribute's value is hidden as an obvious secret (None when it is not), worked
    out once per element so the cost stays linear in its attributes."""
    pair = pair_is_secret(el)
    whys: dict[str, str | None] = {}
    for key, value in el.attrib.items():
        local = local_name(key)  # a namespace URI never makes an attribute secret
        if secret_name(local):
            whys[key] = "a secret-named attribute"
        elif pair and local in ("value", "value-ref"):
            whys[key] = "the value of a secret-named property or entry"
        else:
            whys[key] = hidden_why(value)
    return whys


def redact(key: str, value: str, why: str | None) -> str:
    """REDACTED for a hidden value, keeping a URI's scheme prefix (static:(tcp://<redacted>)."""
    if why is None:
        return inclusive(value)
    head, slashes, _ = value.strip().partition("//")  # build_flags reads the stripped scheme
    head = inclusive(head)  # the vendor failover scheme, as its inclusive name
    parts = head.replace("(", ":").lower().split(":")  # "static:(tcp:" -> static, "", tcp, ""
    schemes = [x for part in parts[:-1] if part for x in part.split("+")]
    if slashes and parts[-1] == "" and schemes and all(x in TRANSPORTS for x in schemes):
        return head + slashes + REDACTED
    return REDACTED


def connector_scheme(uri: str) -> str:
    """The scheme of a transportConnector uri, read before any secret is hidden, so a URI the
    secret check hides whole keeps it: a chain of TRANSPORTS names (nio+ssl), or the ${...} or
    #{...} expression that decides it, up to its first '}' (shown as ${...} when it is
    secret-named), or "" for anything else. Nothing else of the URI is kept."""
    value = inclusive(uri.strip()).lower()
    if value.startswith(("${", "#{")):
        expr = value[: value.find("}") + 1] if "}" in value else value[:2] + "...}"
        hidden = secret_name(expr, param=True) or hidden_why(expr) is not None
        return value[0] + "{...}" if hidden else expr
    scheme = value.split(":", 1)[0]
    parts = scheme.split("+")
    return scheme if ":" in value and all(p in TRANSPORTS for p in parts) else ""


def attrs(el: Element, whys: dict[str, str | None] | None = None) -> dict[str, str]:
    """An element's attributes, each obvious secret redacted."""
    whys = attr_whys(el) if whys is None else whys
    return {k: redact(k, v, whys[k]) for k, v in el.attrib.items()}


def secret_places(document: Element) -> list[dict[str, object]]:
    """Every place in the document that may hold a secret: a hidden attribute value, the text of
    a secret-named element or of a secret-named property's <value> (never read), or a shown
    value that looks random."""
    places: list[dict[str, object]] = []
    for el in document.iter():
        whys, pair = attr_whys(el), pair_is_secret(el)
        name = next((v for k, v in attrs(el, whys).items() if local_name(k) == "name"), None)
        name = None if name is None or looks_random(name) else name  # never the flagged value
        where = {"element": tag(el), **({"name": name} if name else {})}
        texts = [el] if secret_name(tag(el)) or pair else []  # <prop key="password">
        texts += [c for c in el if tag(c) == "value"] if pair else []
        if any((t.text or "").strip() for t in texts):
            places.append({**where, "why": "a secret-named element", "shown": False})
        for k, v in el.attrib.items():
            why = whys[k]
            shown = why is None and looks_random(v)
            if why or shown:
                why = why or "a random-looking value"
                places.append({**where, "attribute": local_name(k), "why": why, "shown": shown})
    return places


def forward_target(d: Element) -> dict[str, str | None]:
    """One forwardTo entry: {"queue"|"topic": name}, plus "selector" for a filteredDestination.

    A filteredDestination names its target in a queue/topic attribute or a nested element.
    """
    if tag(d) != "filteredDestination":
        return {tag(d): attrs(d).get("physicalName")}
    a = attrs(d)
    entry: dict[str, str | None] = {k: a[k] for k in ("queue", "topic") if k in a}
    if not entry:
        nested = next((e for e in d.iter() if tag(e) in ("queue", "topic")), None)
        entry = (
            {tag(nested): attrs(nested).get("physicalName")}
            if nested is not None
            else {"destination": None}
        )
    entry["selector"] = a.get("selector")
    return entry


def read_safely(path: str) -> bytes:
    """Read the file (or standard input for '-') with a size cap and refuse DTDs before anything
    parses it."""
    if path == "-":
        data = sys.stdin.buffer.read(MAX_INPUT_BYTES + 1)
    else:
        with open(path, "rb") as f:
            data = f.read(MAX_INPUT_BYTES + 1)
    if len(data) > MAX_INPUT_BYTES:
        raise UnsafeInputError(f"input too large (limit {MAX_INPUT_BYTES} bytes)")
    if _DTD.search(data):
        raise UnsafeInputError(
            "refused: DOCTYPE or ENTITY declarations are not allowed in a broker configuration"
        )
    refuse_dtd_any_encoding(data)
    return data


def refuse_dtd_any_encoding(data: bytes) -> None:
    """Second DTD guard that works in every encoding (for example UTF-16).

    A throw-away expat parser decodes the document as the real parser would and stops at the
    first DOCTYPE or ENTITY declaration, before any entity is expanded.
    """

    def refuse(*_args: object) -> None:
        raise UnsafeInputError(
            "refused: DOCTYPE or ENTITY declarations are not allowed in a broker configuration"
        )

    p = expat.ParserCreate()
    p.StartDoctypeDeclHandler = refuse
    p.EntityDeclHandler = refuse
    try:
        p.Parse(data, True)
    except expat.ExpatError:
        pass  # malformed input is reported by the real parse


def parse_bytes(data: bytes) -> Inventory:
    """Build the inventory from already size- and DTD-checked XML bytes."""
    root = document = ElementTree.fromstring(data)
    if tag(root) != "broker":
        brokers = list(find_all(root, "broker"))
        if not brokers:
            raise ValueError("no <broker> element found")
        root = brokers[0]

    inv: Inventory = {
        "broker_attributes": attrs(root),
        "destinations": {"queues": [], "topics": []},
        "policy_entries": [],
        "virtual_destinations": {"virtual_topics": [], "composite_destinations": []},
        "authorization_entries": [],
        "temp_destination_authorization": [],
        "redelivery_policies": [],
        "network_connectors": [],
        "transport_connectors": [],
        "plugins_seen": [],
        "features_present": {},
        "flags": [],
        "may_contain_secrets": None,
    }

    # <queue>/<topic> elements inside <forwardTo> or a networkConnector's destination filters
    # are references, not declared destinations.
    not_declared = {id(d) for f in find_all(root, "forwardTo") for d in f.iter() if d is not f}
    for nc in find_all(root, "networkConnector"):
        not_declared |= {id(d) for d in nc.iter() if d is not nc}

    for kind, key in (("queue", "queues"), ("topic", "topics")):
        names: list[str] = inv["destinations"][key]  # type: ignore[literal-required]
        seen: set[str] = set()  # raw names, so two hidden names still count as two queues
        for el in find_all(root, kind):
            raw = el.attrib.get("physicalName")
            if id(el) not in not_declared and raw and raw not in seen:
                seen.add(raw)
                names.append(attrs(el)["physicalName"])

    for pe in find_all(root, "policyEntry"):
        entry: PolicyEntry = {"match": {}, "attributes": {}, "children": []}
        for k, v in attrs(pe).items():
            (
                entry["match"]
                if k in ("queue", "topic", "tempQueue", "tempTopic")
                else entry["attributes"]
            )[k] = v
        for child in pe:
            entry["children"].append(
                {
                    "element": tag(child),
                    "attributes": attrs(child),
                    "detail": [{tag(g): attrs(g)} for g in child],
                }
            )
        inv["policy_entries"].append(entry)

    for vt in find_all(root, "virtualTopic"):
        inv["virtual_destinations"]["virtual_topics"].append(attrs(vt))
    for kind in ("compositeQueue", "compositeTopic"):
        for c in find_all(root, kind):
            fwd = [forward_target(d) for f in c if tag(f) == "forwardTo" for d in f]
            comp: CompositeDestination = {
                "type": kind,
                "name": attrs(c).get("name"),
                "forwardTo": fwd,
            }
            if "forwardOnly" in c.attrib:
                comp["forwardOnly"] = attrs(c)["forwardOnly"]
            inv["virtual_destinations"]["composite_destinations"].append(comp)

    for ae in find_all(root, "authorizationEntry"):
        inv["authorization_entries"].append(attrs(ae))
    for te in find_all(root, "tempDestinationAuthorizationEntry"):
        if te.attrib:
            inv["temp_destination_authorization"].append(attrs(te))
    for rp in find_all(root, "redeliveryPolicy"):
        inv["redelivery_policies"].append(attrs(rp))
    for nc in find_all(root, "networkConnector"):
        entry_nc: dict[str, object] = dict(attrs(nc))
        entry_nc["selective_routing_elements"] = [
            name for name in SELECTIVE_ROUTING_ELEMENTS if any(tag(c) == name for c in nc)
        ]
        inv["network_connectors"].append(entry_nc)
    for tc in find_all(root, "transportConnector"):
        entry_tc = attrs(tc)
        raw_uri = next((v for k, v in tc.attrib.items() if local_name(k) == "uri"), "")
        if entry_tc.get("uri") == REDACTED:  # hidden whole: keep only what build_flags reads
            entry_tc["uri_scheme"] = connector_scheme(raw_uri)
        inv["transport_connectors"].append(entry_tc)

    plugins = next(iter(find_all(root, "plugins")), None)
    if plugins is not None:
        inv["plugins_seen"] = sorted({plugin_name(p) for p in plugins})

    send_fail = send_fail_if_no_space(document)  # Spring beans sit outside <broker>

    def present(name: str) -> bool:
        return next(iter(find_all(root, name)), None) is not None

    scheduler = root.attrib.get("schedulerSupport", "").strip().lower()
    inv["features_present"] = {
        "scheduler_support": scheduler == "true",
        "scheduler_support_unresolved": "${" in scheduler,
        "simple_authentication_plugin": present("simpleAuthenticationPlugin"),
        "jaas_authentication_plugin": any(
            tag(e).startswith("jaas") and tag(e).endswith("AuthenticationPlugin")
            for e in root.iter()
        ),
        "kahadb": present("kahaDB"),
        "ssl_context": present("sslContext"),
        "redelivery_plugin": present("redeliveryPlugin"),
        "send_fail_if_no_space": send_fail == "set",
        "send_fail_if_no_space_unresolved": send_fail == "unresolved",
    }

    inv["flags"] = build_flags(inv)
    places = secret_places(document)
    warning: dict[str, object] = {"warning": MAY_CONTAIN_SECRETS, "places": places}
    inv["may_contain_secrets"] = warning if places else None
    inv["summary"] = summarise(inv)
    return inv


SEND_FAIL_KEYS = ("sendFailIfNoSpace", "sendFailIfNoSpaceAfterTimeout")


def send_fail_if_no_space(root: Element) -> str:
    """ "set" when a SystemUsage makes a full memory or store limit fail the send, "unresolved"
    when only a ${...} placeholder decides it, else "". Reads the core <systemUsage> element,
    a Spring <bean> of class ...SystemUsage with <property> children or p: attributes."""
    values: list[tuple[str, str]] = []
    for e in root.iter():
        name = tag(e)
        is_bean = name == "bean" and e.attrib.get("class", "").endswith("SystemUsage")
        if name != "systemUsage" and not is_bean:
            continue
        for k, v in e.attrib.items():
            if local_name(k) in SEND_FAIL_KEYS:
                values.append((local_name(k), v))
        if is_bean:
            for prop in e:
                if tag(prop) == "property" and prop.attrib.get("name") in SEND_FAIL_KEYS:
                    values.append((prop.attrib["name"], prop.attrib.get("value", "")))
    state = ""
    for key, raw in values:
        v = raw.strip().lower()
        if "${" in v:
            state = state or "unresolved"
        elif key == "sendFailIfNoSpace" and v in ("true", "on", "yes", "1"):
            return "set"
        elif key == "sendFailIfNoSpaceAfterTimeout" and v.isdigit() and int(v) > 0:
            return "set"
    return state


def build_flags(inv: Inventory) -> list[Flag]:
    """Migration-relevant facts, each with a severity label. Never a verdict."""
    flags: list[Flag] = []

    def add(severity: str, flag: str, detail: str) -> None:
        flags.append({"severity": severity, "flag": flag, "detail": detail})

    if inv["features_present"].get("send_fail_if_no_space_unresolved"):
        add(
            "approximate",
            "systemUsage sendFailIfNoSpace from a placeholder",
            "a ${...} property decides whether a full memory or store limit makes an ActiveMQ "
            "send fail with ResourceAllocationException; ask for its resolved value, because "
            "Amazon MQ for RabbitMQ blocks publishers under its alarm and raises no exception",
        )
    if inv["features_present"].get("send_fail_if_no_space"):
        add(
            "approximate",
            "systemUsage sendFailIfNoSpace",
            "at a full memory or store limit an ActiveMQ send fails with "
            "ResourceAllocationException instead of blocking; Amazon MQ for RabbitMQ blocks "
            "publishers under its memory or disk alarm and raises no exception, so an app that "
            "catches that exception to back off or alert needs a publish timeout or publisher "
            "confirms instead",
        )
    if inv["network_connectors"]:
        add(
            "blocker-discussion",
            "networkConnectors present",
            "a network of brokers has no direct equivalent; ask what it is for: a load-balancing "
            "or scale-out mesh is replaced by one Amazon MQ for RabbitMQ cluster (3 nodes); "
            "selective store-and-forward routing between sites needs a design decision",
        )
    for nc in inv["network_connectors"]:
        if str(nc.get("uri", "")).lower().startswith("primary-replica:"):
            add(
                "blocker-discussion",
                "primary/replica network transport",
                "ActiveMQ's static primary/replica failover transport (shown here as "
                "primary-replica:); on Amazon MQ for RabbitMQ a 3-node cluster gives node "
                "redundancy behind one endpoint, so ask what the pair is for",
            )
        sel = nc.get("selective_routing_elements") or []
        if isinstance(sel, list) and sel:
            add(
                "blocker-discussion",
                f"selective routing indicators on networkConnector {nc.get('name', '?')}",
                f"{', '.join(str(x) for x in sel)} route chosen destinations between brokers; this looks like "
                "store-and-forward routing rather than a load-balancing mesh",
            )

    for tconn in inv["transport_connectors"]:
        uri = tconn.get("uri", "").strip().lower()
        scheme = tconn.get("uri_scheme", uri.split(":", 1)[0])
        base = scheme.split("+", 1)[0]
        text = f"{tconn.get('name', '')} {scheme}".lower()
        hints = dict.fromkeys(PROTOCOL_NAMES[m] for m in PROTOCOL_HINT.findall(text))
        hint = f"; its name suggests {', '.join(hints)}" if hints else ""
        if "${" in scheme or "#{" in scheme:
            add(
                "blocker-discussion",
                f"transport connector {tconn.get('name', '?')} URI from a placeholder",
                "a ${...} property or #{...} expression sets this connector's URI, so the file "
                "does not say which protocol it serves; ask for its resolved value and apply that "
                "protocol's rule (STOMP and MQTT are not offered on Amazon MQ for RabbitMQ)" + hint,
            )
        elif uri and base not in TRANSPORTS:
            add(
                "blocker-discussion",
                f"transport connector {tconn.get('name', '?')} URI scheme not recognised",
                "the parser cannot tell which protocol this connector serves (its URI may also "
                "be hidden as a possible secret); ask which protocol clients use on it and apply "
                "that protocol's rule (STOMP and MQTT are not offered on Amazon MQ for RabbitMQ)"
                + hint,
            )
        elif base in ("stomp", "mqtt"):
            add(
                "blocker",
                f"{base} transport in use",
                f"{base.upper()} is not offered on Amazon MQ for RabbitMQ today (documented "
                "protocols: AMQP 0-9-1, AMQP 1.0, JMS); confirm whether clients use it",
            )
        elif base in ("ws", "wss"):
            add(
                "blocker-discussion",
                "websocket transport",
                "ask which protocol runs over the WebSocket connector (often STOMP or MQTT from "
                "browsers), then apply that protocol's rule",
            )
        elif base == "auto":
            add(
                "blocker-discussion",
                "auto transport connector",
                "auto connectors accept OpenWire, AMQP, STOMP and MQTT on one port; ask which "
                "protocols clients actually use",
            )
        elif base == "amqp":
            add(
                "mappable",
                "amqp transport",
                "AMQP 1.0 clients connect to the RabbitMQ AMQP 1.0 endpoint; confirm the client "
                "library and that it does not rely on AMQP 1.0 transactions",
            )

    scheduler = (
        "the ActiveMQ scheduler has no Amazon MQ for RabbitMQ equivalent: there is no "
        "delayed-message plugin, and JMS 2.0 setDeliveryDelay is not supported on Amazon MQ; "
        "check whether producers set AMQ_SCHEDULED_* properties"
    )
    if inv["features_present"].get("scheduler_support_unresolved"):
        add(
            "blocker-discussion",
            "schedulerSupport from a placeholder",
            "a ${...} property decides whether the scheduler is on; ask for its resolved value. "
            "If it is true, " + scheduler,
        )
    if inv["features_present"].get("scheduler_support"):
        add("blocker-discussion", "scheduler enabled", scheduler)
    for name, label in (
        ("simple_authentication_plugin", "simpleAuthenticationPlugin"),
        ("jaas_authentication_plugin", "JAAS authentication plugin"),
    ):
        if inv["features_present"].get(name):
            add(
                "mappable",
                f"{label} present",
                "users are recreated on the target (values not read by this parser)",
            )
    for name, label in (("kahadb", "kahaDB persistence"), ("ssl_context", "sslContext")):
        if inv["features_present"].get(name):
            add(
                "managed",
                f"{label} present",
                "managed by Amazon MQ on the target; nothing to migrate",
            )
    if inv["features_present"].get("redelivery_plugin"):
        add(
            "approximate",
            "redeliveryPlugin present",
            "broker-side redelivery maps to a delivery-limit plus dead-letter policy, which on "
            "RabbitMQ 4.3 does not bound listener-failure retries; 4.3 quorum-queue delayed retry "
            "gives a JMS client's retries (nack or recover) a fixed delay, delayed-retry-min each "
            "time, with no back-off",
        )

    support = inv["broker_attributes"].get("advisorySupport")
    if support is not None and support.strip().lower() == "false":
        add(
            "mappable",
            f"broker advisory attribute: advisorySupport={support}",
            "advisories are off, so no application can depend on them",
        )
    else:
        # Any value but false leaves advisories on, the same as the absent default.
        shown = " absent (default true)" if support is None else f"={support}"
        add(
            "mappable",
            f"broker advisory attribute: advisorySupport{shown}",
            "advisories are on by default; ActiveMQ clients use them internally, so only "
            "application code that consumes ActiveMQ.Advisory.* topics is a concern; check the "
            "code",
        )
    others = [
        p
        for p in inv["plugins_seen"]
        if p not in FLAGGED_ELSEWHERE_PLUGINS
        or (p == "authorizationPlugin" and not inv["authorization_entries"])
    ]
    if others:
        add(
            "blocker-discussion",
            "broker plugins: " + ", ".join(others),
            "ActiveMQ broker plugins do not carry over to Amazon MQ for RabbitMQ; ask what each "
            "does and whether an application relies on it (for example timestamps set by "
            "timeStampingBrokerPlugin)",
        )
    for comp in inv["virtual_destinations"]["composite_destinations"]:
        if comp.get("forwardOnly", "").strip().lower() == "false":
            add(
                "mappable",
                f"{comp['type']} {comp.get('name')} forwardOnly={comp.get('forwardOnly')}",
                "messages are also kept on the composite destination itself, not only forwarded; "
                + (
                    "the target needs a queue of that name bound alongside the forward targets"
                    if comp["type"] == "compositeQueue"
                    else "the topic's own subscribers keep receiving them on the target"
                ),
            )
        for fwd in comp["forwardTo"]:
            if REDACTED in (fwd.get("selector") or ""):
                kind, target = next((k, v) for k, v in fwd.items() if k != "selector")
                dest = f"{kind} {target}" if target is not None else "(no target)"
                add(
                    "blocker-discussion",
                    f"{comp['type']} {comp.get('name')} -> {dest}: selector hidden",
                    "the secret check hid this filteredDestination selector as a possible secret, "
                    "so its routing rule is not in this inventory; ask the user for the "
                    "selector's property names and the values it compares (never a secret) "
                    "before mapping it to a headers exchange or a routing key",
                )

    if (
        inv["virtual_destinations"]["virtual_topics"]
        or inv["virtual_destinations"]["composite_destinations"]
    ):
        add(
            "mappable",
            "virtual destinations present",
            "map to exchange topology (topic exchange plus a queue per consumer group, or fanout)",
        )
    if inv["authorization_entries"]:
        add(
            "mappable",
            "authorization map present",
            "map groups to users with placeholder passwords and permission regexes",
        )
    if any("ActiveMQ.Advisory" in str(v) for e in inv["authorization_entries"] for v in e.values()):
        add(
            "mappable",
            "advisory ACL entries present",
            "access rules for ActiveMQ.Advisory.* are common (ActiveMQ clients need them) and are "
            "dropped; only application code that consumes advisories is a concern, so check the code",
        )
    if inv["redelivery_policies"]:
        add(
            "approximate",
            "redelivery policies present",
            "maps to delivery-limit on quorum queues, which on RabbitMQ 4.3 does not bound "
            "listener-failure retries (no exponential back-off)",
        )
    advisories_on = (
        str(inv["broker_attributes"].get("advisorySupport", "")).strip().lower() != "false"
    )
    for pol in inv["policy_entries"]:
        a = pol["attributes"]
        children = {c["element"] for c in pol["children"]}
        where = json.dumps(pol["match"], sort_keys=True)
        if "deadLetterStrategy" in children:
            add(
                "mappable",
                f"DLQ strategy on {where}",
                "map to a dead-letter-exchange policy plus DLQ queues",
            )
        if "expireMessagesPeriod" in a:
            add(
                "managed",
                f"expireMessagesPeriod on {where}",
                "the broker's expiry-sweep interval, not a message TTL; RabbitMQ handles expiry "
                "internally",
            )
        if "memoryLimit" in a:
            add(
                "managed",
                f"memoryLimit on {where}",
                "a memory threshold: ActiveMQ then throttles or blocks producers (producer flow "
                "control, the default) or pages messages to disk; it does not drop them, so map "
                "it to no length limit (a length-limit policy would drop or reject messages); "
                "RabbitMQ blocks publishers under its memory alarm",
            )
        advisory = sorted(k for k in a if k.startswith(("advisory", "sendAdvisory")))
        if advisories_on and any(a[k].strip().lower() != "false" for k in advisory):
            add(
                "blocker-discussion",
                f"advisory policy attributes on {where}: "
                + ", ".join(f"{k}={a[k]}" for k in advisory),
                "the broker publishes or tunes ActiveMQ.Advisory.* messages here; check whether "
                "any application consumes advisory topics (RabbitMQ has none, so a dependency on "
                "them is No as-is)",
            )
        for managed in MANAGED_POLICY_ATTRIBUTES:
            if managed in a:
                add(
                    "managed",
                    f"{managed} on {where}",
                    "broker-resource behaviour handled by Amazon MQ",
                )
        if "pendingMessageLimitStrategy" in children:
            add(
                "managed",
                f"pendingMessageLimitStrategy on {where}",
                "slow-consumer handling; RabbitMQ uses flow control and queue limits",
            )
    return flags


def summarise(inv: Inventory) -> Summary:
    """Counts for the report header."""
    flags = inv["flags"]
    return {
        "queues": len(inv["destinations"]["queues"]),
        "topics": len(inv["destinations"]["topics"]),
        "policy_entries": len(inv["policy_entries"]),
        "virtual_destinations": len(inv["virtual_destinations"]["virtual_topics"])
        + len(inv["virtual_destinations"]["composite_destinations"]),
        "authorization_entries": len(inv["authorization_entries"]),
        "flags": {
            s: sum(1 for f in flags if f["severity"] == s)
            for s in ("blocker", "blocker-discussion", "approximate", "mappable", "managed")
        },
    }


def parse(path: str) -> Inventory:
    """Read, safety-check and parse an activemq.xml file."""
    return parse_bytes(read_safely(path))


def main(argv: list[str] | None = None) -> int:
    """Command-line entry point. Returns the process exit code."""
    ap = argparse.ArgumentParser(description="Parse activemq.xml into a JSON inventory.")
    ap.add_argument("xml_file", help="the activemq.xml file, or - for standard input")
    ap.add_argument("-o", "--output", help="write JSON here (default, or -, stdout)")
    args = ap.parse_args(argv)
    if (
        args.output
        and args.output != "-"
        and args.xml_file != "-"
        and os.path.realpath(args.output) == os.path.realpath(args.xml_file)
    ):
        print("FATAL: -o names the input file; choose another output file", file=sys.stderr)
        return 2
    try:
        inv = parse(args.xml_file)
    except UnsafeInputError as e:
        print(f"FATAL: {e}", file=sys.stderr)
        return 2
    except (OSError, ElementTree.ParseError, ValueError) as e:
        print(f"FATAL: cannot parse the input file: {e}", file=sys.stderr)
        return 2
    s = inv["summary"]
    if (
        (
            s["queues"]
            + s["topics"]
            + s["policy_entries"]
            + s["virtual_destinations"]
            + s["authorization_entries"]
            + len(inv["transport_connectors"])
            + len(inv["network_connectors"])
            + len(inv["redelivery_policies"])
        )
        == 0
        and not any(inv["features_present"].values())
        and not inv["plugins_seen"]
    ):
        print(
            "WARNING: inventory is empty; check that the input is a real ActiveMQ configuration",
            file=sys.stderr,
        )
    out = json.dumps(inv, indent=2)
    # "-" means standard output, as it means standard input for the xml_file argument; never a
    # file named "-" in the working directory
    if args.output and args.output != "-":
        try:
            with open(args.output, "w", encoding="utf-8") as f:
                f.write(out + "\n")
        except OSError as e:
            print(f"FATAL: cannot write the output file: {e}", file=sys.stderr)
            return 2
        print(f"inventory written to {args.output}; summary: {json.dumps(inv['summary'])}")
        if inv["may_contain_secrets"]:
            n = len(inv["may_contain_secrets"]["places"])  # type: ignore[arg-type]
            print(f"may_contain_secrets: {n} places; read may_contain_secrets in {args.output}")
    else:
        print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
