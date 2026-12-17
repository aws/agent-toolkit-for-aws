#!/usr/bin/env python3
# register_seller.py — Phase 5 §7 and sandbox-mode: send a seller (payment) registration request.
# Standard library only: the call goes through the AWS CLI (`aws appmonetization
# create-app-payment-registration` / `update-app-payment-registration --region us-east-2`, via
# aws_cli.py), like the other scripts.
#
# Why a script: these requests carry the seller's business details (legal name, address, tax IDs,
# contact email and phone). The request is read from stdin, so none of it appears on this process's
# command line or the AWS CLI's. aws_cli.py hands it to the AWS CLI as `--cli-input-json
# file://<path>`: the file is created 0600 in a fresh private (0700) temporary directory and deleted as
# soon as the call returns. The script never writes the details anywhere else and never prints them: on
# success it prints only the response fields listed below, and on failure any value from the request is
# redacted from the AWS CLI's message.
#
# What stdin does not cover: a coding agent runs each command as one string (`bash -c '<command>'`), so
# a heredoc body is part of that shell's argv while the call runs and is kept in the agent's session
# transcript. It is not in shell history (the agent's shell is non-interactive).
#
# Usage (from the developer's app directory; the quoted 'EOF' keeps the shell from expanding anything
# inside the body):
#   python3 register_seller.py create <<'EOF'
#   {"appId": "...", "scope": "live", "legalName": "...", ..., "returnUrl": "...", "refreshUrl": "..."}
#   EOF
#   python3 register_seller.py update <<'EOF'
#   {"appId": "...", "scope": "live", "paymentRegistrationId": "..."}
#   EOF
#
# The body is the operation's input as JSON (UTF-8): one object whose keys are the operation's input
# members (the list below). An unknown key, a missing required member, a value of the wrong type (at
# the top level, in developerAddress or in a taxRegistrations entry), or text that is not one JSON
# object is an error naming the key (never its value), and nothing is sent (exit 2).
#
# Output on success (stdout, one JSON object):
#   create  {"registrationUrl": ..., "expiresAt": ...}
#   update  {"appPaymentRegistration": {"appId", "status", "paymentRegistrationId",
#            "paymentRegistrationStatus", "additionalAppEligibility", "createdAt", "updatedAt"}}
#           (the response's legal name, address, tax IDs and contact details are left out)
# On failure, stderr names the error code and, when known, the HTTP status, then the AWS CLI's message
# with every value from the request replaced by <redacted>.
#
# Exit codes: 0 ok; 1 the service returned an error, or a transport error (the outcome may be
# unknown: read the registration back with get-app-payment-registration before sending again); 2
# usage or an invalid body (nothing was sent); 4 the AWS CLI is missing or too old for AWS App
# Monetization, or no AWS credentials were found or they were rejected (nothing was sent, or the
# service refused them).

from __future__ import annotations

import json
import re
import sys
from typing import Any, Dict, Iterator, NoReturn, Tuple

from aws_cli import CliUnavailableError, aws_call

MAX_BODY_BYTES = 64 * 1024

_STRING_MEMBERS = (
    "legalName",
    "taxRegistrationNumber",
    "businessType",
    "email",
    "supportEmail",
    "displayName",
    "supportPhone",
)

# (operation, members it accepts, members it requires). Taken from the service model's
# CreateAppPaymentRegistration / UpdateAppPaymentRegistration inputs. invoiceLogo and clientToken are
# left out on purpose: the logo is binary, and Phase 5 sends it in its own update with the AWS CLI's
# --invoice-logo fileb:// (no business details on that command line); a fresh token per run would not
# make a resend idempotent anyway.
OPS: Dict[str, Tuple[str, frozenset, Tuple[str, ...]]] = {
    "create": (
        "CreateAppPaymentRegistration",
        frozenset(
            {"appId", "scope", "developerAddress", "taxRegistrations", "returnUrl", "refreshUrl"}
            | set(_STRING_MEMBERS)
        ),
        ("appId", "scope", "returnUrl", "refreshUrl"),
    ),
    "update": (
        "UpdateAppPaymentRegistration",
        frozenset(
            {"appId", "scope", "paymentRegistrationId", "developerAddress", "taxRegistrations"}
            | (set(_STRING_MEMBERS) - {"businessType"})
        ),
        ("appId", "scope"),
    ),
}

SCOPES = ("live", "sandbox")

# Nested structures: (members accepted, members required), from the service model's DeveloperAddress
# and TaxRegistration shapes. Every member is a string.
NESTED: Dict[str, Tuple[frozenset, Tuple[str, ...]]] = {
    "developerAddress": (
        frozenset({"street1", "street2", "city", "state", "postalCode", "country"}),
        ("street1", "city", "state", "postalCode", "country"),
    ),
    "taxRegistrations": (
        frozenset({"countryCode", "state", "collectionType", "registrationType", "registrationId", "locality"}),
        ("countryCode", "collectionType"),
    ),
}

# Request members that are identifiers, not the seller's details: left readable in an error message.
_NOT_REDACTED = frozenset({"appId", "scope", "paymentRegistrationId"})
REDACTED = "<redacted>"
# botocore's local validation messages carry the offending value: "Invalid type for parameter
# developerAddress.postalCode, value: 94107, type: <class 'int'>, valid types: <class 'str'>".
_VALUE_RE = re.compile(r", value: .*?(?=, (?:type|valid)[a-z ]*:|$)", re.MULTILINE)

# Response fields that are safe to print: identifiers, statuses and timestamps, never the seller's
# details.
_UPDATE_OUTPUT_FIELDS = (
    "appId",
    "status",
    "paymentRegistrationId",
    "paymentRegistrationStatus",
    "additionalAppEligibility",
    "createdAt",
    "updatedAt",
)

USAGE = "usage: python3 register_seller.py create|update <<'EOF'\n{...request JSON...}\nEOF"


def _fail(code: int, msg: str) -> NoReturn:
    sys.stderr.write(f"register_seller: {msg}\n")
    sys.exit(code)


def validate(action: str, body: Any) -> Dict[str, Any]:
    """Return the request to send, or raise ValueError naming the first problem."""
    _, allowed, required = OPS[action]
    if not isinstance(body, dict):
        raise ValueError("the body must be one JSON object")
    unknown = sorted(set(body) - allowed)
    if unknown:
        raise ValueError(
            f"unknown key(s) for {action}: {', '.join(unknown)} "
            f"(accepted: {', '.join(sorted(allowed))})"
        )
    for key in required:
        if key not in body or body[key] in (None, ""):
            raise ValueError(f"'{key}' is required for {action}")
    if body["scope"] not in SCOPES:
        raise ValueError(f"'scope' must be one of {', '.join(SCOPES)}")
    for key, value in body.items():
        if key == "developerAddress":
            if not isinstance(value, dict):
                raise ValueError(f"'{key}' must be a JSON object")
            _validate_nested(key, key, value)
        elif key == "taxRegistrations":
            if not isinstance(value, list) or not all(isinstance(t, dict) for t in value):
                raise ValueError("'taxRegistrations' must be a list of JSON objects")
            for i, entry in enumerate(value):
                _validate_nested(key, f"taxRegistrations[{i}]", entry)
        elif not isinstance(value, str):
            raise ValueError(f"'{key}' must be a string")
    return body


def _validate_nested(shape: str, where: str, obj: Dict[str, Any]) -> None:
    allowed, required = NESTED[shape]
    unknown = sorted(set(obj) - allowed)
    if unknown:
        raise ValueError(
            f"unknown key(s) in {where}: {', '.join(unknown)} (accepted: {', '.join(sorted(allowed))})"
        )
    for key in required:
        if key not in obj or obj[key] in (None, ""):
            raise ValueError(f"'{where}.{key}' is required")
    for key, value in obj.items():
        if not isinstance(value, str):
            raise ValueError(f"'{where}.{key}' must be a string")


def _leaf_values(value: Any) -> Iterator[str]:
    if isinstance(value, dict):
        for v in value.values():
            yield from _leaf_values(v)
    elif isinstance(value, list):
        for v in value:
            yield from _leaf_values(v)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def redact(message: str, body: Dict[str, Any]) -> str:
    """The AWS CLI's message with every value from the request removed, keeping parameter names."""
    out = _VALUE_RE.sub(f", value: {REDACTED}", message)
    secrets = {
        v
        for key, value in body.items()
        if key not in _NOT_REDACTED
        for v in _leaf_values(value)
        if len(v) >= 2
    }
    # Longest first, so a value that contains another is removed whole.
    for v in sorted(secrets, key=len, reverse=True):
        # The CLI may print a value JSON-escaped (a quote or a non-ASCII letter).
        escaped = json.dumps(v)[1:-1]
        for form in {v, escaped}:
            out = _replace_value(out, form)
    return out


# A value shorter than this (a country or state code such as "US" or "WA") is removed only where it
# stands alone, so it does not clobber the same letters inside an unrelated word of the message. A
# longer value is removed wherever it appears.
_WHOLE_TOKEN_BELOW = 4


def _replace_value(message: str, value: str) -> str:
    if len(value) >= _WHOLE_TOKEN_BELOW:
        return message.replace(value, REDACTED)
    return re.sub(rf"(?<![^\W_]){re.escape(value)}(?![^\W_])", REDACTED, message)


def read_body(stream: Any) -> Any:
    """Read and parse the request. Pass the binary stream (sys.stdin.buffer): the body is decoded as
    UTF-8 whatever the locale, so a non-ASCII name is not mis-decoded (cp1252 under Git Bash)."""
    raw = stream.read(MAX_BODY_BYTES + 1)
    if isinstance(raw, bytes):
        if len(raw) > MAX_BODY_BYTES:
            raise ValueError(f"the body is larger than {MAX_BODY_BYTES} bytes")
        try:
            raw = raw.decode("utf-8-sig")
        except UnicodeDecodeError as e:
            raise ValueError(f"the body is not UTF-8 (byte {e.start})") from None
    elif len(raw.encode("utf-8")) > MAX_BODY_BYTES:
        raise ValueError(f"the body is larger than {MAX_BODY_BYTES} bytes")
    if not raw.strip():
        raise ValueError("no request on stdin (send it with a quoted heredoc, see usage)")
    try:
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"the body is not valid JSON: {e.msg} (line {e.lineno}, column {e.colno})")


def safe_output(action: str, parsed: Any) -> Dict[str, Any]:
    """The response fields to print: nothing that carries the seller's details."""
    parsed = parsed if isinstance(parsed, dict) else {}
    if action == "create":
        return {k: parsed[k] for k in ("registrationUrl", "expiresAt") if k in parsed}
    reg = parsed.get("appPaymentRegistration")
    reg = reg if isinstance(reg, dict) else {}
    return {"appPaymentRegistration": {k: reg[k] for k in _UPDATE_OUTPUT_FIELDS if k in reg}}


def main(argv: list) -> None:
    if len(argv) != 1 or argv[0] not in OPS:
        _fail(2, USAGE)
    action = argv[0]
    if sys.stdin is None or sys.stdin.isatty():
        _fail(2, f"no request on stdin\n{USAGE}")
    try:
        body = validate(action, read_body(getattr(sys.stdin, "buffer", sys.stdin)))
    except (ValueError, UnicodeDecodeError) as e:
        _fail(2, f"{e}. Nothing was sent.")

    op = OPS[action][0]
    try:
        res = aws_call(op, body)
    except CliUnavailableError as e:
        _fail(4, f"{e} Nothing was sent.")
    except Exception as e:  # noqa: BLE001 - a failure to run the CLI is a transport error
        _fail(1, f"transport error: {redact(str(e), body)}. The outcome is unknown: read the registration back before sending again.")

    if not res.ok:
        status = f" (HTTP {res.status})" if res.status else ""
        message = redact((res.raw or "").strip(), body)
        if res.code in ("NoCredentials", "SsoExpired") or (
            res.status == 403 and res.code != "AccessDeniedException"
        ):
            _fail(4, f"{res.code or 'error'}{status}: {message}")
        if res.status is None:
            message += "\nThe outcome is unknown: read the registration back before sending again."
        _fail(1, f"{res.code or 'error'}{status}: {message}")

    sys.stdout.write(json.dumps(safe_output(action, res.parsed)) + "\n")


if __name__ == "__main__":
    main(sys.argv[1:])
