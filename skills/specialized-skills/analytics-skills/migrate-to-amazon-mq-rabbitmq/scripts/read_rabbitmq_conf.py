#!/usr/bin/env python3
"""Print only the safe facts of a self-managed RabbitMQ node's rabbitmq.conf and enabled_plugins.

Usage:
  python3 -I read_rabbitmq_conf.py [--rabbitmq-conf <file>]... [--enabled-plugins <file>]
Exit codes: 0 = read, 2 = a file is unreadable, over 1 MiB, binary, not UTF-8 or in the wrong
format, a bad option, Python older than 3.10, or an unexpected error, with one FATAL: line on
stderr.

Repeat --rabbitmq-conf (at most 32) for rabbitmq.conf and each conf.d file in read order; a later
value for a key wins. --enabled-plugins takes that file ([]. for none) or rabbitmq-plugins list -E
-m output. stdout gets one JSON document: per conf file its base name, settings and include line
count, the plugin names, up to 20 problems by line number, and may_contain_secrets. A setting
is {key, value} only when the rabbitmq-source.md key map names the key and neither key nor value
is an obvious secret, else {key, value_hidden: true}. As in cuttlefish, a # outside single quotes
starts a comment, and a double quote is part of the value. No network, environment, subprocess
or file write, and no hidden value, comment, include path or unparsed line is printed.

The secret check is deliberately simple and hides only obvious secrets: a secret-named key, and
a value that holds encrypted:, a PEM block, a user:password@ or token@ (any ':' before the last
'@'), a Bearer or Basic credential, a JWT, or a secret-named parameter (name=value or name: value),
also after one %-decoding or in text a # comment cut off. may_contain_secrets is null, or lists
each key whose value was hidden as a secret or could not be read, each unread line with a secret,
and each value shown that looks random (32 or more letters, digits, + or =, with both letter
cases and a digit): the agent tells the user.
Shown as they are (limits): a secret in base64 or encoded twice, a password with no name, a name
with a look-alike letter, a secret in a path segment, a bare "key = v" with blanks around the
'=' (where "key=v" hides), a suffixed ticket or session id (ticket.value, session_id.0, where
plain ticket= and session_id= hide), hex in one letter case under a name that is not secret
(it is not warned about either), and a parameter name inside a value longer than 256
characters, of which only the last 256 are read.
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, NoReturn
from urllib.parse import unquote

if sys.version_info < (3, 10):  # noqa: UP036 - the skill counts an older Python as no Python
    print(
        f"FATAL: this script needs Python 3.10 or later, not {sys.version.split()[0]}",
        file=sys.stderr,
    )
    sys.exit(2)

MAX_SIDE_BYTES = 1024 * 1024
MAX_CONF_FILES = 32
LISTED = 20
CONF_PREFIX_RULES = ("stream", "mqtt", "stomp", "web_mqtt", "web_stomp")
ALLOWED_KEYS = frozenset(
    "consumer_timeout heartbeat max_message_size connection_max channel_max_per_node "
    "consumer_max_per_channel cluster_queue_limit cluster_exchange_limit vhost_max "
    "runtime_parameters.limits.shovel management.restrictions.operator_policy_changes.disabled "
    "quorum_queue.property_equivalence.relaxed_checks_on_redeclaration "
    "secure.management.http.headers.enabled ssl_cert_login_from ssl_cert_login_san_type "
    "ssl_cert_login_san_index vm_memory_high_watermark_paging_ratio vm_memory_calculation_strategy "
    "total_memory_available_override_value cluster_name cluster_partition_handling "
    "cluster_keepalive_interval default_queue_type queue_leader_locator queue_master_locator "
    "default_user default_pass default_vhost loopback_users load_definitions frame_max channel_max "
    "collect_statistics_interval management.rates_mode credit_flow_default_credit".split()
)
ALLOWED_PREFIXES = tuple(
    "auth_backends. auth_mechanisms. auth_oauth2. auth_ldap. auth_http. management.oauth_ "
    "ssl_options. "
    "management.ssl. message_interceptors. listeners. num_acceptors. tcp_listen_options. "
    "management.tcp. management.listener. prometheus. vm_memory_high_watermark. disk_free_limit. "
    "cluster_formation. log. default_permissions. default_user_tags. loopback_users. definitions. "
    "deprecated_features.permit. classic_queue. quorum_queue. raft. distribution.".split()
)
CONF_KEY = re.compile(r"(?:\\\.|[\w-])+(?:\.(?:\\\.|[\w-])+)*", re.ASCII)
PLUGIN_NAME = re.compile(r"[a-z][a-z0-9_]*")
LISTED_PLUGIN = re.compile(r"rabbitmq_[a-z0-9_]+")
MULTILINE = "'''"
PLUGIN_TOKEN = re.compile(r"\s+|%[^\n]*|[\[\],.]|'[^']*'|[a-z][A-Za-z0-9_@]*")
SKIPPED_LINES = ("Listing plugins", "Configured:", "|")
PLUGIN_LIST = re.compile(r"\[(?:a(?:,a)*)?\]\.")
MAY_CONTAIN_SECRETS = (
    "These settings may hold secrets. Tell the user which keys (never a value), that this reader "
    "hides only obvious secrets, and that a secret in a file or chat they share with you is "
    "exposed to you: ask them to keep secrets out and to rotate any they shared. Where shown is "
    "true, the value is printed here and may be a secret: never repeat or write it."
)
# The simple secret check: SECRET_WORDS through looks_random are the same text in
# parse_activemq_xml.py (a test keeps them equal), since scripts run with python3 -I and cannot
# import each other. Every check is linear in the value's length.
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


class InputError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        raise InputError("unknown arguments" if message.startswith("unrecognized") else message)


def read_text(path: str, what: str) -> str:
    try:
        with open(path, "rb") as f:
            data = f.read(MAX_SIDE_BYTES + 1)
    except OSError as e:
        raise InputError(f"cannot read the {what}: {e.strerror or type(e).__name__}") from e
    if len(data) > MAX_SIDE_BYTES:
        raise InputError(f"the {what} is too large (limit {MAX_SIDE_BYTES} bytes)")
    if b"\x00" in data:
        raise InputError(f"the {what} is a binary file, not text")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise InputError(f"the {what} is not UTF-8 text") from e


def conf_value(value: str) -> str | None:
    if value[:1] != "'":
        return value.split("#", 1)[0].strip(" \t")
    n = 3 if value.startswith(MULTILINE) else 1  # cuttlefish reads '''x''' on one line as x
    end = value.find(value[:n], n)
    return value[n:end] if end > 0 and value[end + n :].strip()[:1] in ("", "#") else None


def allowed(key: str) -> bool:
    known = key in ALLOWED_KEYS or key.startswith(ALLOWED_PREFIXES)
    return known or key.split(".", 1)[0] in CONF_PREFIX_RULES


Settings = list[tuple[str, str | None, str]]  # key, value (None when not read), the raw text


def parse_conf(text: str) -> tuple[Settings, int, list[tuple[int, str]], list[int]]:
    """Settings, include line count, problems, and the lines not read that look secret."""
    lines = [ln.removesuffix("\r").strip(" \t") for ln in text.split("\n")]
    first = next((s for s in lines if s and s[0] != "#"), "")
    if first[:1] in ("[", "{", "%"):
        raise InputError("the file holds Erlang terms; pass rabbitmq.conf in key = value form")
    settings: Settings = []
    problems, includes, opened, quote, unread = [], 0, 0, MULTILINE, []
    for lineno, line in enumerate(lines, 1):
        if opened:
            opened = 0 if quote in line else opened
        elif line and not line.startswith("#"):
            key, sep, rest = (part.strip(" \t") for part in line.partition("="))
            value = conf_value(rest)
            if sep and "#" not in key and rest.startswith(MULTILINE) and value is None:
                opened, quote = (0 if MULTILINE in rest[3:] else lineno), MULTILINE
                problems.append((lineno, f"a {MULTILINE} multiline value is not read"))
                settings += [(key, None, rest)] if CONF_KEY.fullmatch(key) else []
                bad_key = not CONF_KEY.fullmatch(key)
                unread += [lineno] if bad_key and (secret_name(key) or hidden_why(line)) else []
            elif sep and "#" not in key and rest.startswith("'") and "'" not in rest[1:]:
                # cuttlefish reads a single-quoted value up to its closing quote, across lines
                opened, quote = lineno, "'"
                problems.append((lineno, "a quoted value spans lines and is not read"))
                settings += [(key, None, rest)] if CONF_KEY.fullmatch(key) else []
                bad_key = not CONF_KEY.fullmatch(key)
                unread += [lineno] if bad_key and (secret_name(key) or hidden_why(line)) else []
            elif re.match(r"include\s", line) and not (sep and key == "include"):
                includes += 1
            elif not (sep and CONF_KEY.fullmatch(key) and (allowed(key) or key == key.lower())):
                problems.append((lineno, "not a key = value line"))
                unread += [lineno] if secret_name(key) or hidden_why(line) else []
            elif value is None:
                problems.append((lineno, "a quoted value has no closing quote, or text after it"))
                unread += [lineno] if secret_name(key) or hidden_why(line) else []
            elif not value:
                problems.append((lineno, "the value is empty"))
            else:
                settings.append((key, value, rest))
    if opened:
        what = f"{MULTILINE} multiline" if quote == MULTILINE else "quoted"
        problems.append((opened, f"the {what} value has no closing {quote}"))
    return settings, includes, problems, unread


def file_name(path: str) -> str:
    """The base name, or the path as given when it has none, such as . or /."""
    return Path(path).name or path


def load_confs(paths: list[str]) -> list[tuple[str, Any]]:
    if len(paths) > MAX_CONF_FILES:
        raise InputError(f"--rabbitmq-conf takes at most {MAX_CONF_FILES} files")
    if not all(paths):
        raise InputError("--rabbitmq-conf got an empty file name")
    parts = []
    for path in paths:
        try:
            parts.append((file_name(path), parse_conf(read_text(path, "rabbitmq.conf file"))))
        except InputError as e:
            raise InputError(f"{ascii(file_name(path))[1:-1]}: {e}") from e
    return parts


def setting(key: str, value: str | None, raw: str = "") -> tuple[dict[str, Any], str | None]:
    """The output row of one setting, and why it may hold a secret (None when it does not). raw
    is the text after the '=', so a user:password@ that a '#' comment cut off still hides."""
    if value is None:
        return {"key": key, "value_hidden": True}, "a value the reader cannot read"
    last = key.rsplit(".", 1)[-1]  # a key under ..._params. names a URL parameter
    if secret_name(key) or ("params." in key and secret_name(last, param=True)):
        why: str | None = "a secret-named key"
    else:  # a password with a '#' that the comment rule cut off (https://u:pw#x@host)
        head, hash_, tail = raw.partition("#")
        joined = head.split()[-1:] if hash_ and head[-1:].strip() else []
        glued = joined[0] + "#" + tail.split()[0] if joined and tail[:1].strip() else ""
        why = hidden_why(value) or ("a secret cut by a #" if glued and shape_why(glued) else None)
    if why is None and allowed(key):
        return {"key": key, "value": value}, (
            "a random-looking value" if looks_random(value) else None
        )
    return {"key": key, "value_hidden": True}, why


def parse_plugins(text: str) -> list[str]:
    first = next((s for s in (ln.strip() for ln in text.splitlines()) if s and s[0] != "%"), "")
    if first and not first.startswith("["):
        lines = [(k, ln.strip()) for k, ln in enumerate(text.splitlines(), 1)]
        names = [(k, ln) for k, ln in lines if ln and not ln.startswith(SKIPPED_LINES)]
        bad = [k for k, ln in names if not LISTED_PLUGIN.fullmatch(ln)]
        if bad:
            hint = "; for a plugin whose name does not start with rabbitmq_, pass the file itself"
            raise InputError(f"the enabled_plugins input line {bad[0]} is not a plugin name{hint}")
        if not names:
            raise InputError("the enabled_plugins input names no plugin; for none, pass `[].`")
        return sorted({ln for _, ln in names})
    shape, atoms, i = "", [], 0
    while i < len(text):
        m = PLUGIN_TOKEN.match(text, i)
        if not m:
            what = "has an unclosed quote" if text[i] == "'" else "is not a list of plugin names"
            raise InputError(f"the enabled_plugins file {what}")
        token, i = m.group(), m.end()
        if token in ("[", "]", ",", "."):
            shape += token
        elif token[0] == "'" or token[0].isalpha():
            shape += "a"
            atoms.append(token[1:-1] if token[0] == "'" else token)
    if not PLUGIN_LIST.fullmatch(shape):
        raise InputError("the enabled_plugins file is not a list such as [rabbitmq_management].")
    if any(not PLUGIN_NAME.fullmatch(a) for a in atoms):
        raise InputError("the enabled_plugins file names a plugin with unexpected characters")
    return sorted(set(atoms))


def read_all(confs: list[str], plugins: str | None) -> dict[str, Any]:
    files, problems, found, places = [], [], None, []
    for name, (settings, includes, bad, unread) in load_confs(confs):
        rows = []
        for k, v, raw in settings:
            row, why = setting(k, v, raw)
            rows.append(row)
            if why:
                places.append({"file": name, "key": k, "why": why, "shown": "value" in row})
        why = "a line the reader does not read, with a secret-named key or a secret"
        places += [{"file": name, "line": n, "why": why, "shown": False} for n in unread]
        files.append({"file": name, "settings": rows, "include_lines": includes})
        problems += [{"file": name, "line": n, "problem": p} for n, p in bad]
    if plugins is not None:
        names = parse_plugins(read_text(plugins, "enabled_plugins file"))
        found = {"file": file_name(plugins), "plugins": names}
    doc = {"rabbitmq_conf": files, "enabled_plugins": found, "problems": problems[:LISTED]}
    warning = {"warning": MAY_CONTAIN_SECRETS, "places": places} if places else None
    return {**doc, "problem_count": len(problems), "may_contain_secrets": warning}


def main(argv: list[str] | None = None) -> int:
    ap = Parser(description="Print the safe facts of rabbitmq.conf files and enabled_plugins.")
    ap.add_argument("--rabbitmq-conf", action="append", default=[], help="repeat in read order")
    ap.add_argument(
        "--enabled-plugins", action="append", help="or the output of rabbitmq-plugins list -E -m"
    )
    try:
        args = ap.parse_args(argv)
        plugins = args.enabled_plugins or [None]
        if len(plugins) > 1:
            raise InputError("--enabled-plugins takes one file")
        if not args.rabbitmq_conf and plugins[0] is None:
            raise InputError("pass --rabbitmq-conf, --enabled-plugins or both")
        doc = read_all(args.rabbitmq_conf, plugins[0])
    except (Exception, KeyboardInterrupt) as e:
        print(f"FATAL: {e if isinstance(e, InputError) else type(e).__name__}", file=sys.stderr)
        return 2
    print(json.dumps(doc, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
