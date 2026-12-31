#!/usr/bin/env python3
"""configure_plans.py — Run the Phase 5 §4 create sequence in ONE invocation.

Batches CreateApp? -> CreateMetric×N -> CreatePlan×M behind ONE process so the AWS CLI calls it
makes (``aws appmonetization ... --region us-east-2``, via aws_cli.py) are children of this already-
approved command and do not re-prompt. Every create carries a fresh clientToken, so a retry the CLI
makes on its own cannot create the resource twice.

DRAFT-ONLY -- this CREATES metrics and plans as DRAFTS and stops. No per-metric/per-plan publish,
no app-level PublishDraft, no archive/update/delete. Making a plan live is the developer's step.

It does NOT do preflight and does NOT decide adopt-vs-create. The agent MUST have already run
preflight, branched on what exists, gotten approval, and put ONLY fresh-create resources in the
spec.

Usage: python3 configure_plans.py SPEC_FILE   (pass a file, not inline JSON)

Spec schema + includedQuotas (AppQuotaConfig union: a ``flat`` AppQuota arm or a ``tiered``
AppTieredQuota arm) shapes are documented in references/api-contracts.md and phase-5-configure.md;
this port preserves them exactly, including the up-front quota validation and the overage-policy rules.

Output: a single JSON report on stdout --
  { appId, steps:[{op,ok,id,response}], metricIds:{code:id}, planIds:{code:id}, warnings:[...], ok }
Exit 0 if every step succeeded, 1 if any failed (partial state is reported, not rolled back).

Metric identity: the spec authors each metric under a ``metricCode`` (the skill's own stable key).
The metricCode is NOT a wire field -- the service mints the metric's id and returns it as
``metric.metricId``; a build that returns ``metric.metricCode`` instead is tolerated as the id.
metricIds maps each spec metricCode to whatever id the server returned, and plan includedQuotas
keys that name a spec metricCode are rewritten to that id before CreatePlan.

Port notes: this is a line-for-line port of the skill's original Node script. The spec is plain JSON
and may carry any JSON value anywhere, so the checks below reproduce the JavaScript semantics the
original relied on (truthiness, ``typeof``, ``String(x)`` / ``Number(x)`` conversion, strict equality,
property-key coercion) through small helpers, and the report is serialized exactly as
``JSON.stringify(report, null, 2)`` would (number formatting, integer-like keys first).
"""

from __future__ import annotations

import calendar
import email.utils
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any, Callable, Dict, Iterable, List, NoReturn, Optional, Set, Tuple

from aws_cli import CliUnavailableError, aws_call, client_token

OVERAGE_POLICIES = ("APPLY_FIXED_OVERAGE", "NO_OVERAGE_THROTTLE")  # kept sorted for the message
MAX_METRICS_PER_APP = 4  # L-84963205, draft offering, not adjustable
# Metric field rules copied from the service model: identifiers (field names, groupBy, unitName) and
# filter values. A metric the service would refuse is refused before any write.
_IDENT_RE = re.compile(r"[a-z][a-z0-9_]{0,63}")
_FILTER_VALUE_RE = re.compile(r"[^'\\]{1,256}")
FILTER_OPERATORS = ("EQUALS", "NOT_EQUALS", "IN", "NOT_IN")
METRIC_FUNCTIONS = ("SUM", "COUNT", "MAX")
# PlanDefinition members the service no longer reads: plan order comes from price.
_UNSUPPORTED_PLAN_FIELDS = ("eligibleUpgradePlanIds", "eligibleDowngradePlanIds")


# ---------------------------------------------------------------------------------------------------
# JavaScript value semantics. The spec is parsed JSON, so a value is None (null), bool, int, float,
# str, list or dict; UNDEFINED stands for a property that is absent (JavaScript's undefined).
# ---------------------------------------------------------------------------------------------------


class _Undefined:
    __slots__ = ()

    def __repr__(self) -> str:
        return "undefined"

    def __bool__(self) -> bool:
        return False


UNDEFINED: Any = _Undefined()

# JavaScript's String.prototype.trim() set (WhiteSpace + LineTerminator), which differs from str.strip().
_JS_WS = (
    "\t\n\v\f\r \u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009"
    "\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
)
_JS_NUMBER_RE = re.compile(
    r"[+-]?(?:Infinity|(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?)"
)
_JS_RADIX_RE = re.compile(r"0([xXoObB])([0-9a-zA-Z]+)")
_ARRAY_INDEX_RE = re.compile(r"0|[1-9][0-9]*")
_SURROGATE_RE = re.compile("[\ud800-\udfff]")
_MAX_SAFE = 2**53


class _ScriptError(Exception):
    """A failure the original raised as a JavaScript TypeError; its message is reproduced."""


def _get(obj: Any, key: str) -> Any:
    """obj[key] as JavaScript reads it: a JSON object's member, else undefined."""
    if isinstance(obj, dict):
        return obj.get(key, UNDEFINED)
    return UNDEFINED


def _nullish(v: Any) -> bool:
    """v == null (null or undefined)."""
    return v is None or v is UNDEFINED


def _is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _is_quantity(v: Any) -> bool:
    """A whole number of 0 or more: the API's long for an included quantity."""
    return _is_num(v) and math.isfinite(v) and float(v).is_integer() and v >= 0


def _is_object(v: Any) -> bool:
    """typeof v === 'object' && v !== null."""
    return isinstance(v, (dict, list))


def _typeof(v: Any) -> str:
    if v is UNDEFINED:
        return "undefined"
    if v is None or isinstance(v, (dict, list)):
        return "object"
    if isinstance(v, bool):
        return "boolean"
    if _is_num(v):
        return "number"
    if isinstance(v, str):
        return "string"
    return "object"


def _truthy(v: Any) -> bool:
    if _nullish(v):
        return False
    if isinstance(v, bool):
        return v
    if _is_num(v):
        return v == v and v != 0
    if isinstance(v, str):
        return v != ""
    return True  # every object and array, even an empty one


def _or(a: Any, b: Any) -> Any:
    """a || b."""
    return a if _truthy(a) else b


def _trim(s: str) -> str:
    return s.strip(_JS_WS)


def _strict_eq(a: Any, b: Any) -> bool:
    """a === b."""
    if _is_num(a) and _is_num(b):
        return bool(a == b)
    if isinstance(a, (dict, list)) or isinstance(b, (dict, list)):
        return a is b
    if isinstance(a, bool) or isinstance(b, bool):
        return isinstance(a, bool) and isinstance(b, bool) and a == b
    if _is_num(a) or _is_num(b):
        return False
    if a is UNDEFINED or b is UNDEFINED:
        return a is b
    return bool(type(a) is type(b) and a == b)


def _key(v: Any) -> Tuple[Any, ...]:
    """A hashable key with SameValueZero equality, as a JavaScript Map / Set compares its keys."""
    if v is UNDEFINED:
        return ("undefined",)
    if v is None:
        return ("null",)
    if isinstance(v, bool):
        return ("boolean", v)
    if _is_num(v):
        return ("number", float(v))
    if isinstance(v, str):
        return ("string", v)
    return ("object", id(v))


def _num_str(x: float) -> str:
    """Number.prototype.toString() for a finite number: the shortest round-trip digits, laid out the way
    ECMAScript does (plain notation from 1e-6 up to 1e21, exponent notation outside it)."""
    if x == 0:
        return "0"
    if x < 0:
        return "-" + _num_str(-x)
    mant, _, exp = repr(float(x)).partition("e")
    int_part, _, frac_part = mant.partition(".")
    digits = int_part + frac_part
    n = len(int_part) + (int(exp) if exp else 0)
    stripped = digits.lstrip("0")
    n -= len(digits) - len(stripped)
    digits = stripped.rstrip("0")
    k = len(digits)
    if k <= n <= 21:
        return digits + "0" * (n - k)
    if 0 < n <= 21:
        return digits[:n] + "." + digits[n:]
    if -6 < n <= 0:
        return "0." + "0" * (-n) + digits
    e = n - 1
    sign = "+" if e >= 0 else "-"
    if k == 1:
        return f"{digits}e{sign}{abs(e)}"
    return f"{digits[0]}.{digits[1:]}e{sign}{abs(e)}"


def _number_text(v: Any) -> Optional[str]:
    """The JavaScript text of a number, or None when it is not finite."""
    if isinstance(v, int):
        if abs(v) < _MAX_SAFE:
            return str(v)
        try:
            v = float(v)
        except OverflowError:
            return None
    if not math.isfinite(v):
        return None
    return _num_str(v)


def _js_str(v: Any) -> str:
    """String(v), as a template literal or a property key converts a value."""
    if v is UNDEFINED:
        return "undefined"
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if _is_num(v):
        text = _number_text(v)
        if text is not None:
            return text
        if v != v:
            return "NaN"
        return "Infinity" if v > 0 else "-Infinity"
    if isinstance(v, str):
        return v
    if isinstance(v, list):
        return _join(v, ",")
    return "[object Object]"


def _join(items: Iterable[Any], sep: str) -> str:
    """Array.prototype.join: null and undefined become empty strings."""
    return sep.join("" if _nullish(x) else _js_str(x) for x in items)


def _str_to_number(s: str) -> float:
    """Number(s) for a string."""
    t = _trim(s)
    if t == "":
        return 0.0
    if _JS_NUMBER_RE.fullmatch(t):
        if t.endswith("Infinity"):
            return -math.inf if t.startswith("-") else math.inf
        return float(t)
    m = _JS_RADIX_RE.fullmatch(t)
    if m:
        base = {"x": 16, "o": 8, "b": 2}[m.group(1).lower()]
        try:
            return float(int(m.group(2), base))
        except ValueError:
            return math.nan
        except OverflowError:
            return math.inf
    return math.nan


def _to_number(v: Any) -> float:
    """Number(v)."""
    if v is UNDEFINED:
        return math.nan
    if v is None:
        return 0.0
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if _is_num(v):
        try:
            return float(v)
        except OverflowError:
            return math.inf if v > 0 else -math.inf
    if isinstance(v, str):
        return _str_to_number(v)
    if isinstance(v, list):
        return _str_to_number(_js_str(v))
    return math.nan


def _is_finite(x: float) -> bool:
    return math.isfinite(x)


def _js_round(x: float) -> float:
    """Math.round: the nearest integer, a tie going toward +Infinity (not Python's round-half-even)."""
    if not math.isfinite(x):
        return x
    f = math.floor(x)
    return float(f + 1) if x - f >= 0.5 else float(f)


def _values(obj: Any) -> List[Any]:
    """Object.values for a JSON object or array."""
    if isinstance(obj, dict):
        return list(obj.values())
    if isinstance(obj, list):
        return list(obj)
    return []


def _date_parse(v: Any) -> float:
    """Date.parse for the timestamp forms a service response carries: ISO 8601 (a date-only form is
    UTC, a date-time without an offset is local time) and RFC 2822. NaN when it does not parse."""
    text = _js_str(v)
    m = re.fullmatch(
        r"([+-][0-9]{6}|[0-9]{4})(?:-([0-9]{2})(?:-([0-9]{2}))?)?"
        r"(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:[.,]([0-9]+))?)?)?"
        r"(Z|[+-][0-9]{2}:?[0-9]{2})?",
        text,
    )
    if m:
        year, month, day, hh, mi, ss, frac, tz = m.groups()
        try:
            base = datetime(int(year), int(month or 1), int(day or 1), int(hh or 0), int(mi or 0))
        except ValueError:
            return math.nan
        ms = int(ss or 0) * 1000 + int((frac or "0")[:3].ljust(3, "0"))
        if tz is None and hh is not None:
            local = base.timestamp() * 1000  # no offset on a date-time: local time
            return float(local + ms)
        offset = 0
        if tz and tz != "Z":
            digits = tz[1:].replace(":", "")
            offset = (int(digits[:2]) * 60 + int(digits[2:])) * (1 if tz[0] == "+" else -1)
        utc = base.replace(tzinfo=timezone.utc) - timedelta(minutes=offset)
        return float(calendar.timegm(utc.timetuple()) * 1000 + ms)
    try:
        parsed = email.utils.parsedate_tz(text)
    except (TypeError, ValueError, IndexError):
        parsed = None
    if parsed is None:
        return math.nan
    try:
        return float(email.utils.mktime_tz(parsed) * 1000)
    except (OverflowError, ValueError):
        return math.nan


# ---------------------------------------------------------------------------------------------------
# JSON in and out, as JSON.parse / JSON.stringify do it.
# ---------------------------------------------------------------------------------------------------


def _js_order(d: Dict[str, Any]) -> Dict[str, Any]:
    """A JavaScript object's own-key order: integer-like keys first in ascending order, then the rest in
    insertion order."""
    index_keys = [k for k in d if _ARRAY_INDEX_RE.fullmatch(k) is not None and int(k) < 2**32 - 1]
    if not index_keys:
        return d
    out = {k: d[k] for k in sorted(index_keys, key=int)}
    for k, v in d.items():
        if k not in out:
            out[k] = v
    return out


def _parse_pairs(pairs: List[Tuple[str, Any]]) -> Dict[str, Any]:
    return _js_order(dict(pairs))  # a repeated key keeps its first position and its last value


def _normalize_number(f: float) -> Any:
    # A JSON number is a double. An integral one is kept as an int (so 1000.0 goes to the CLI as 1000,
    # as JSON.stringify writes it, and an integer field does not fail the CLI's type check); one outside
    # the double's exact range is rounded to the double's shortest digits.
    if math.isfinite(f) and f.is_integer() and abs(f) < 1e21:
        return int(f) if abs(f) < _MAX_SAFE else int(Decimal(repr(f)))
    return f


def _parse_int(s: str) -> Any:
    n = int(s)
    return n if abs(n) < _MAX_SAFE else _normalize_number(float(s))


def _reject_constant(name: str) -> Any:
    # JSON has no NaN/Infinity; JSON.parse refuses them.
    raise ValueError(f"{name} is not valid JSON")


def _parse_json(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_parse_pairs,
        parse_float=lambda s: _normalize_number(float(s)),
        parse_int=_parse_int,
        parse_constant=_reject_constant,
    )


def _quote(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\b":
            out.append("\\b")
        elif ch == "\f":
            out.append("\\f")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 0x20 or 0xD800 <= o <= 0xDFFF:  # control characters and lone surrogates
            out.append(f"\\u{o:04x}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def _dumps(v: Any, indent: str = "  ", cur: str = "") -> Optional[str]:
    """JSON.stringify(v, null, indent); None where JSON.stringify returns undefined."""
    if v is UNDEFINED:
        return None
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if _is_num(v):
        text = _number_text(v)
        return "null" if text is None else text
    if isinstance(v, str):
        return _quote(v)
    inner = cur + indent
    if isinstance(v, list):
        if not v:
            return "[]"
        items = [_dumps(x, indent, inner) or "null" for x in v]
        if not indent:
            return "[" + ",".join(items) + "]"
        return "[\n" + inner + (",\n" + inner).join(items) + "\n" + cur + "]"
    if isinstance(v, dict):
        parts = []
        for k, x in _js_order(v).items():
            text = _dumps(x, indent, inner)
            if text is None:
                continue
            parts.append(_quote(str(k)) + (": " if indent else ":") + text)
        if not parts:
            return "{}"
        if not indent:
            return "{" + ",".join(parts) + "}"
        return "{\n" + inner + (",\n" + inner).join(parts) + "\n" + cur + "}"
    raise TypeError(f"cannot serialize {type(v).__name__}")


def _compact(v: Any) -> str:
    """JSON.stringify(v), as interpolated into a template literal."""
    text = _dumps(v, "")
    return "undefined" if text is None else text


def _to_wire(v: Any) -> Any:
    """The value JSON.stringify would put on the wire: absent members dropped, non-finite numbers null."""
    if isinstance(v, dict):
        return {k: _to_wire(x) for k, x in v.items() if x is not UNDEFINED}
    if isinstance(v, list):
        return [None if x is UNDEFINED else _to_wire(x) for x in v]
    if isinstance(v, float) and not math.isfinite(v):
        return None
    return v


def _write(stream: Any, text: str) -> None:
    # Always UTF-8, as Node writes; a lone surrogate (only possible in free text) becomes U+FFFD.
    data = _SURROGATE_RE.sub("\ufffd", text).encode("utf-8")
    stream.flush()
    buffer = getattr(stream, "buffer", None)
    if buffer is None:
        stream.write(data.decode("utf-8"))
        stream.flush()
        return
    buffer.write(data)
    buffer.flush()


# ---------------------------------------------------------------------------------------------------
# The run.
# ---------------------------------------------------------------------------------------------------


class _Run:
    def __init__(self) -> None:
        self.app_id: Any = UNDEFINED  # resolved below
        self.steps: List[Dict[str, Any]] = []
        self.metric_ids: Dict[str, Any] = {}
        self.plan_ids: Dict[str, Any] = {}
        self.warnings: List[str] = []
        self.overall_ok = True


_R = _Run()


def _is_price(p: Any) -> bool:
    if not _is_object(p):
        return False
    currency = _get(p, "currencyCode")
    amount = _get(p, "amount")
    return (
        isinstance(currency, str)
        and currency != ""
        and isinstance(amount, str)
        and _trim(amount) != ""
    )


def _emit_fail(message: str) -> NoReturn:
    # Emit the partial report and exit 1 -- a malformed spec must not crash with a bare stack, or the
    # agent loses the record of what was already created. The report is written and flushed before
    # the exit, and the exit stops the flow immediately (callers rely on emit_fail to abort, so the
    # loop never runs on and emits a second report).
    report = {
        "appId": _R.app_id,
        "steps": _R.steps,
        "metricIds": _R.metric_ids,
        "planIds": _R.plan_ids,
        "warnings": _R.warnings,
        "ok": False,
        "error": message,
    }
    _write(sys.stdout, (_dumps(report) or "") + "\n")
    sys.exit(1)


def _validate_quotas(plan_name_value: Any, definition: Any) -> None:
    plan_name = _js_str(plan_name_value)
    if not _truthy(definition) or not _is_object(definition):
        _emit_fail(f"plan '{plan_name}': definition must be an object")
    # Plans carry no spend limit: overage and pay-as-you-go are uncapped, and the skill never sends a plan budget.
    # Refused before any write rather than dropped silently.
    if not _nullish(_get(definition, "budget")):
        _emit_fail(
            f"plan '{plan_name}': definition carries 'budget', which this skill version never sends "
            "(overage is uncapped). A spec written by an earlier skill version can carry it: remove "
            "'budget' from this plan's definition, then run configure_plans.py again. Nothing was "
            "created."
        )
    quotas = _or(_get(definition, "includedQuotas"), {})
    if not isinstance(quotas, dict):
        _emit_fail(f"plan '{plan_name}': includedQuotas must be a metricCode-keyed object")
    for metric_code, cfg in quotas.items():
        if not _is_object(cfg):
            _emit_fail(f"plan '{plan_name}': quota for '{metric_code}' must be an object")
        # Each includedQuotas value is an AppQuotaConfig union: exactly one of `flat` or `tiered`.
        has_flat = not _nullish(_get(cfg, "flat"))
        has_tiered = not _nullish(_get(cfg, "tiered"))
        if not has_flat and not has_tiered:
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' must be an AppQuotaConfig union — "
                "wrap it in a 'flat' arm ({ \"flat\": { \"includedQuantity\": ... } }) or a 'tiered' "
                'arm ({ "tiered": { "includedQuantity": ..., "tieredPrice": {...} } }). A bare '
                "{ includedQuantity, overagePolicy } is the old pre-union shape; put it under 'flat'."
            )
        if has_flat and has_tiered:
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' sets both 'flat' and 'tiered'; an "
                "AppQuotaConfig union is exactly one arm"
            )

        if has_tiered:
            t = cfg["tiered"]
            if not _is_object(t):
                _emit_fail(
                    f"plan '{plan_name}': quota for '{metric_code}' 'tiered' arm must be an object"
                )
            if _nullish(_get(t, "includedQuantity")):
                _emit_fail(
                    f"plan '{plan_name}': tiered quota for '{metric_code}' missing required "
                    "'includedQuantity' (the free allowance; may be 0 to tier-price from the first "
                    "charged unit)"
                )
            # Checked before any write, like the price fields: a string, negative or fractional
            # quantity would otherwise reach CreatePlan as a 400 partway through the sequence.
            if not _is_quantity(_get(t, "includedQuantity")):
                _emit_fail(
                    f"plan '{plan_name}': tiered quota for '{metric_code}' 'includedQuantity' must be "
                    f"a whole number of 0 or more (got {_js_str(_get(t, 'includedQuantity'))})"
                )
            tp = _get(t, "tieredPrice")
            if not _is_object(tp):
                _emit_fail(
                    f"plan '{plan_name}': tiered quota for '{metric_code}' missing 'tieredPrice' "
                    "(need {semantics, tiers[]})"
                )
            semantics = _get(tp, "semantics")
            if not (isinstance(semantics, str) and semantics in ("GRADUATED", "VOLUME")):
                _emit_fail(
                    f"plan '{plan_name}': tiered quota for '{metric_code}' tieredPrice.semantics must "
                    "be 'GRADUATED' or 'VOLUME'"
                )
            ptiers = _get(tp, "tiers")
            if not isinstance(ptiers, list) or len(ptiers) == 0:
                _emit_fail(
                    f"plan '{plan_name}': tiered quota for '{metric_code}' tieredPrice.tiers must be "
                    "a non-empty list of price bands"
                )
            # The script derives each band's firstUnit: band 1 starts at 1, each next band at the previous
            # band's lastUnit + 1. A firstUnit the spec supplies that disagrees is refused (naming the band)
            # rather than silently overwritten; the derived value is what reaches the wire. Every band but
            # the last carries a lastUnit greater than its firstUnit - 1; the last band carries no lastUnit.
            expected_first: Any = 1
            for i, band in enumerate(ptiers):
                is_top = i == len(ptiers) - 1
                where = f"plan '{plan_name}': tiered quota for '{metric_code}' tieredPrice band #{i + 1}"
                if not _is_object(band):
                    _emit_fail(f"{where} must be an object")
                if not _is_price(_get(band, "unitPrice")):
                    _emit_fail(
                        f"{where} 'unitPrice' missing/invalid (need {{currencyCode, "
                        "amount:'<decimal $>'})"
                    )
                # A numeric guard like the flat arm's overagePrice, so a band like "abc" or "-0.02" is refused here, before
                # any write, instead of by a 400 partway through the sequence. Unlike an overage price, a band may be
                # "0.00": an all-zero ladder is a legitimate free plan (D102).
                band_amount = _str_to_number(band["unitPrice"]["amount"])
                if not _is_finite(band_amount) or band_amount < 0:
                    _emit_fail(
                        f"{where} unitPrice.amount must be a decimal-dollar string of 0 or more "
                        f"(got '{band['unitPrice']['amount']}')"
                    )
                first_unit = _get(band, "firstUnit")
                if not _nullish(first_unit) and not _strict_eq(first_unit, expected_first):
                    _emit_fail(
                        f"{where} firstUnit {_js_str(first_unit)} does not match the derived "
                        f"{_js_str(expected_first)} (band 1 starts at 1, each next band at the "
                        "previous band's lastUnit + 1); omit firstUnit or set it to "
                        f"{_js_str(expected_first)}"
                    )
                band["firstUnit"] = expected_first
                last_unit = _get(band, "lastUnit")
                if is_top:
                    if not _nullish(last_unit):
                        _emit_fail(
                            f"{where} is the final band and must not set 'lastUnit' (the top band "
                            "is unbounded)"
                        )
                else:
                    if _nullish(last_unit):
                        _emit_fail(
                            f"{where} must set 'lastUnit' (only the final band omits it for an "
                            "unbounded top)"
                        )
                    if not _is_num(last_unit) or last_unit <= expected_first - 1:
                        _emit_fail(
                            f"{where} 'lastUnit' must be greater than {_js_str(expected_first - 1)}"
                        )
                    expected_first = last_unit + 1
            continue

        q = cfg["flat"]
        if not _is_object(q):
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' 'flat' arm must be an object"
            )
        if _nullish(_get(q, "includedQuantity")):
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' missing required 'includedQuantity' "
                "(the per-action quota; a metric the plan omits is denied, it is not unlimited "
                "(QUOTA_EXCEEDED (limit 0)). A metric listed on a plan needs a number: set a large "
                "number for now, e.g. 1000000000, to include it without a cap; set 0 plus an overage "
                "price to sell per use.)"
            )
        if not _is_quantity(_get(q, "includedQuantity")):
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' 'includedQuantity' must be a whole "
                f"number of 0 or more (got {_js_str(_get(q, 'includedQuantity'))})"
            )
        # Checked before the policy is read: this cap is not an AppQuota member on ANY overage policy,
        # and an omitted overagePolicy returns early below -- a per-policy check would let the default
        # spelling through.
        if not _nullish(_get(q, "maxOverageCap")):
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' carries 'maxOverageCap', which is not "
                "a member of AppQuota on any authoring surface; overage is uncapped, so drop it"
            )
        # Checked before the policy is read, like maxOverageCap above: an omitted overagePolicy means
        # NO_OVERAGE_THROTTLE (block). The backend rejects an overage price only on an EXPLICIT
        # NO_OVERAGE_THROTTLE (PlanDefinitionValidator's NO_OVERAGE_THROTTLE check: "overagePrice must
        # not be set when overagePolicy is NO_OVERAGE_THROTTLE"); its handling of an OMITTED policy that
        # carries an overage price is not verified. The skill refuses that same contradiction here,
        # before any write, rather than rely on unverified backend behavior. This also catches a spec
        # migrated off APPLY_TIERED_OVERAGE that drops the policy line but keeps a tieredOverage blob.
        carries_price = not _nullish(_get(q, "overagePrice")) or not _nullish(
            _get(q, "tieredOverage")
        )
        if _nullish(_get(q, "overagePolicy")) and carries_price:
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' omits overagePolicy, which means "
                "overage is blocked (NO_OVERAGE_THROTTLE), but it carries an overage price; drop "
                "overagePrice/tieredOverage, or set overagePolicy APPLY_FIXED_OVERAGE"
            )
        policy = _get(q, "overagePolicy")
        if _nullish(policy):
            continue  # default NO_OVERAGE_THROTTLE
        if policy == "APPLY_TIERED_OVERAGE":
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' uses APPLY_TIERED_OVERAGE; tiered "
                "overage on an included quantity is not accepted by the service; use the quota's "
                "'tiered' arm (tieredPrice)"
            )
        if not (isinstance(policy, str) and policy in OVERAGE_POLICIES):
            _emit_fail(
                f"plan '{plan_name}': quota for '{metric_code}' has unknown overagePolicy "
                f"'{_js_str(policy)}' (expected one of {', '.join(sorted(OVERAGE_POLICIES))})"
            )
        if policy == "NO_OVERAGE_THROTTLE":
            if carries_price:
                _emit_fail(
                    f"plan '{plan_name}': quota for '{metric_code}' is NO_OVERAGE_THROTTLE (blocks "
                    "over-quota) but also carries an overage price; drop overagePrice/tieredOverage "
                    "or choose a charging policy"
                )
        elif policy == "APPLY_FIXED_OVERAGE":
            if not _is_price(_get(q, "overagePrice")):
                _emit_fail(
                    f"plan '{plan_name}': quota for '{metric_code}' is APPLY_FIXED_OVERAGE but "
                    "'overagePrice' is missing/invalid (need {currencyCode, amount:'<decimal $>'} -- "
                    "a decimal-dollar string like '0.03', never cents)"
                )
            # The backend refuses a fixed overage priced at or below 0 (PlanDefinitionValidator: overagePrice
            # must be greater than 0 under APPLY_FIXED_OVERAGE); a 0 rate would bill unbounded usage for free.
            # Refuse it here before any write rather than let the create 400. A non-numeric amount (_is_price
            # only checks it is a non-empty string) parses to NaN, which is likewise not above 0, so the
            # finite guard rejects it here too instead of leaking it to the create.
            overage_text = q["overagePrice"]["amount"]
            overage_amount = _str_to_number(overage_text)
            if not _is_finite(overage_amount) or overage_amount <= 0:
                _emit_fail(
                    f"plan '{plan_name}': quota for '{metric_code}' charges overage at "
                    f"${overage_text}; the service refuses an overage price that is not above 0 -- use "
                    "NO_OVERAGE_THROTTLE to block, or set a price of at least 0.01"
                )
            if not _nullish(_get(q, "tieredOverage")):
                _emit_fail(
                    f"plan '{plan_name}': quota for '{metric_code}' carries 'tieredOverage', which the "
                    "service no longer accepts; price the metric with the quota's 'tiered' arm "
                    "(tieredPrice) instead"
                )


# A plan that lists a metered metric as a flat 0 allowance with no charging overage denies it
# exactly like leaving the metric out (QUOTA_EXCEEDED, limit 0). _validate_quotas has already run and
# refused a fixed overage priced at or below 0 and any tiered overage on a flat quota, so a flat 0
# line that still carries APPLY_FIXED_OVERAGE here always charges (pay-per-use) and must not warn;
# the APPLY_TIERED_OVERAGE arm is unreachable once _validate_quotas has passed.
def _flat_zero_without_overage(cfg: Any) -> bool:
    if not _is_object(cfg):
        return False
    q = _get(cfg, "flat")
    if _nullish(q) or not _is_object(q):
        return False
    return (
        _to_number(_get(q, "includedQuantity")) == 0
        and _get(q, "overagePolicy") != "APPLY_FIXED_OVERAGE"
    )


def _dig(parsed: Any, *keys: str) -> Optional[str]:
    if not isinstance(parsed, dict):
        return None
    for k in keys:
        if isinstance(parsed.get(k), str):
            return str(parsed[k])
    for wrapper in ("app", "metric", "plan"):
        inner = parsed.get(wrapper)
        if isinstance(inner, dict):
            for k in keys:
                if isinstance(inner.get(k), str):
                    return str(inner[k])
    return None


def _is_app_name_conflict(parsed: Any, raw: str) -> bool:
    blob = raw or ""
    if _truthy(parsed) and _is_object(parsed):
        blob += " " + " ".join(_js_str(v) for v in _values(parsed))
    low = blob.lower()
    return "conflictexception" in low or "already exists" in low or "already in use" in low


class _Res:
    """One AWS CLI call's outcome: parsed (None on failure), raw, rc (0 ok / 1 failed), status, code."""

    __slots__ = ("parsed", "raw", "rc", "status", "code")

    def __init__(
        self, parsed: Any, raw: str, rc: int, status: Optional[int], code: Optional[str]
    ) -> None:
        self.parsed = parsed
        self.raw = raw
        self.rc = rc
        self.status = status
        self.code = code


# One AWS CLI call. status is the HTTP status the CLI's error code stands for, or None when the outcome is
# unknown (a transport failure or an unrecognized error): a create with a None status is read back.
def _call(op: str, inp: Dict[str, Any]) -> _Res:
    try:
        r = aws_call(op, _to_wire(inp))
    except CliUnavailableError as e:
        _emit_fail(str(e))
    except Exception as e:  # any other failure is reported as an unknown outcome, never raised
        return _Res(None, str(e), 1, None, None)
    return _Res(
        r.parsed if r.ok else None, r.raw, 0 if r.ok else 1, 200 if r.ok else r.status, r.code
    )


def _response(parsed: Any, raw: str) -> Any:
    return parsed if parsed is not None else {"_raw": raw}


def _record(op: str, parsed: Any, raw: str, rc: int, id_keys: List[str]) -> Tuple[bool, Any]:
    id_ = _dig(parsed, *id_keys) if id_keys else None
    ok = rc == 0 and (id_ is not None or not id_keys)
    if not ok:
        _R.overall_ok = False
    _R.steps.append({"op": op, "ok": ok, "id": id_, "response": _response(parsed, raw)})
    return ok, id_


Verified = Dict[str, Any]


# A read-back that could not see every page (a failed page, or more pages than the bound) proves neither
# that the resource exists nor that it doesn't, so it is reported apart from "not found": the outcome is
# unknown and the developer checks the app before anything is re-run.
def _read_incomplete(kind: str, reason: str) -> Verified:
    return {"exists": False, "id": None, "incomplete": True, "kind": kind, "reason": reason}


def _page_input(base: Dict[str, Any], token: Optional[str]) -> Dict[str, Any]:
    return {**base, "nextToken": token} if token else dict(base)


def _next_token(parsed: Any) -> Optional[str]:
    token = _get(parsed, "nextToken")
    return token if isinstance(token, str) and token else None


# POST a create and record exactly ONE step. On a 5xx the write may already have landed (the
# tester saw 500s on a CreateMetric/CreatePlan that all existed on read-back), so before declaring
# failure this reads the resource back ONCE via verify_fn and, if present, marks the step ok:true
# with a note. The POST is NEVER retried -- a blind re-create would duplicate. A 4xx (a definitive
# client error that created nothing) records the failure without a re-read.
def _create_or_verify(
    op: str,
    cli_op: str,
    inp: Dict[str, Any],
    id_keys: List[str],
    verify_fn: Callable[[], Verified],
) -> Tuple[bool, Any]:
    res = _call(cli_op, {**inp, "clientToken": client_token()})
    parsed, raw, rc, status = res.parsed, res.raw, res.rc, res.status
    id_ = _dig(parsed, *id_keys)
    if rc == 0 and id_ is not None:
        _R.steps.append({"op": op, "ok": True, "id": id_, "response": _response(parsed, raw)})
        return True, id_
    # A 5xx server error, a transport-level failure (status None: timeout/reset -- the write may have
    # landed even though the client saw no response), or a CLI exit 0 whose output carries no id (the
    # create was accepted, but the response can't say what it created) is the "landed but reported
    # failed" case, so verify by read-back before failing. A 4xx is a definitive client error (bad
    # input, authz, 409) that created nothing and is not verified. Read-back is authoritative: an
    # absent resource means the create truly failed and this falls through.
    accepted_without_id = rc == 0 and id_ is None
    if accepted_without_id or status is None or 500 <= status <= 599:
        verified = verify_fn()
        if verified.get("exists"):
            if accepted_without_id:
                cause = "a successful response that carried no id"
            elif status is None:
                cause = "a transport failure or an unrecognized error"
            else:
                cause = f"HTTP {status}"
            _R.steps.append(
                {
                    "op": op,
                    "ok": True,
                    "id": verified["id"],
                    "note": f"verified after {cause}: the create response failed but the resource "
                    "exists on read-back; the POST was not retried",
                    "response": {"verifiedAfterFailure": True, "id": verified["id"]},
                }
            )
            return True, verified["id"]
        if verified.get("ambiguous"):
            _R.overall_ok = False
            _R.steps.append(
                {
                    "op": op,
                    "ok": False,
                    "id": None,
                    "note": f"read-back ambiguous: {verified['count']} {verified['kind']} named "
                    f"{_js_str(verified['name'])}; check the app before re-running",
                    "response": _response(parsed, raw),
                }
            )
            return False, None
        if verified.get("incomplete"):
            _R.overall_ok = False
            _R.steps.append(
                {
                    "op": op,
                    "ok": False,
                    "id": None,
                    "note": "outcome unknown: the create may have landed, but the read-back of "
                    f"{verified['kind']} could not finish ({verified['reason']}); check the app "
                    "before re-running",
                    "response": _response(parsed, raw),
                }
            )
            return False, None
    _R.overall_ok = False
    _R.steps.append({"op": op, "ok": False, "id": id_, "response": _response(parsed, raw)})
    return False, id_


def _metric_id_of(m: Any) -> Optional[str]:
    if not _is_object(m):
        return None
    code = _get(m, "metricCode")
    if isinstance(code, str) and code:
        return code
    mid = _get(m, "metricId")
    if isinstance(mid, str) and mid:
        return mid
    return None


# Read a metric back -- used only to confirm a 5xx/transport-failed create landed. The service
# mints the id, so GetMetric by the spec code usually 404s; a build that still addresses the
# metric by that code is tolerated, so try GetMetric by code first, then fall back to ListMetrics
# (following nextToken, bounded) and match by metricCode or display name, taking the server's id.
def _verify_metric(code: Any, display_name: Any) -> Callable[[], Verified]:
    def verify() -> Verified:
        got = _call(
            "GetMetric", {"appId": _R.app_id, "metricId": code, "scope": "live", "stage": "DRAFT"}
        )
        id_ = _dig(got.parsed, "metricCode", "metricId")
        if got.rc == 0 and id_ is not None:
            return {"exists": True, "id": id_}
        max_metric_pages = 50
        name_match_ids: List[str] = []
        token: Optional[str] = None
        base = {"appId": _R.app_id, "scope": "live", "stage": "DRAFT"}
        for _page in range(max_metric_pages):
            listed = _call("ListMetrics", _page_input(base, token))
            if listed.rc != 0 or not _is_object(listed.parsed):
                return _read_incomplete("metrics", "a ListMetrics page failed")
            metrics = _get(listed.parsed, "metrics")
            for m in metrics if isinstance(metrics, list) else []:
                if not _is_object(m):
                    continue
                found = _metric_id_of(m)
                if not found:
                    continue
                # An exact client-code match is authoritative (a build that stored the client code addresses
                # the metric by it); a display-name match is the only handle on a mint server that never
                # stored the code, and is ambiguous when more than one listed metric carries that name.
                if _strict_eq(_get(m, "metricCode"), code):
                    return {"exists": True, "id": found}
                if _truthy(display_name) and _strict_eq(_get(m, "name"), display_name):
                    name_match_ids.append(found)
            token = _next_token(listed.parsed)
            if not token:
                break
        if token:
            return _read_incomplete(
                "metrics", f"ListMetrics had more than {max_metric_pages} pages"
            )
        if len(name_match_ids) > 1:
            return {
                "exists": False,
                "id": None,
                "ambiguous": True,
                "count": len(name_match_ids),
                "name": display_name,
                "kind": "metrics",
            }
        if len(name_match_ids) == 1:
            return {"exists": True, "id": name_match_ids[0]}
        return {"exists": False, "id": None}

    return verify


# Read plans back and match by display name (ListPlans) -- used only to confirm a 5xx/transport-
# failed create landed, since the failed create returned no server id to GET by. The request no
# longer carries a client planId, so a listed plan's server id can never equal the spec code; the
# display name is the only handle on read-back. ListPlans is paginated ({ plans, nextToken }), so
# follow nextToken (never assume one page, or a just-created plan on a later page reads as absent
# and a re-run duplicates it); bounded so a misbehaving token cannot spin forever. If two listed
# plans share the name the match is ambiguous: do not bind, because binding the wrong server id
# would report the wrong plan in planIds.
def _verify_plan(display_name: Any) -> Callable[[], Verified]:
    def verify() -> Verified:
        max_plan_pages = 50
        matched_ids: List[str] = []
        token: Optional[str] = None
        base = {"appId": _R.app_id, "scope": "live", "stage": "DRAFT"}
        for _page in range(max_plan_pages):
            listed = _call("ListPlans", _page_input(base, token))
            if listed.rc != 0 or not _is_object(listed.parsed):
                return _read_incomplete("plans", "a ListPlans page failed")
            plans = _get(listed.parsed, "plans")
            for pl in plans if isinstance(plans, list) else []:
                if not _is_object(pl):
                    continue
                name = _get(_or(_get(pl, "definition"), {}), "name")
                plan_id = _get(pl, "planId")
                if (
                    _truthy(display_name)
                    and _strict_eq(name, display_name)
                    and isinstance(plan_id, str)
                ):
                    matched_ids.append(plan_id)
            token = _next_token(listed.parsed)
            if not token:
                break
        if token:
            return _read_incomplete("plans", f"ListPlans had more than {max_plan_pages} pages")
        if len(matched_ids) > 1:
            return {
                "exists": False,
                "id": None,
                "ambiguous": True,
                "count": len(matched_ids),
                "name": display_name,
                "kind": "plans",
            }
        if len(matched_ids) == 1:
            return {"exists": True, "id": matched_ids[0]}
        return {"exists": False, "id": None}

    return verify


# Read an app back after a CreateApp whose outcome is unknown: page ListApps and match the exact name just
# sent, on an app created during this call (createdAt no earlier than shortly before it was sent), so an
# older app that happens to share the name never matches. A read that cannot finish (a failed page, or more
# pages than the bound) is reported as incomplete: the outcome stays unknown, never "not created".
CLOCK_SKEW_MS = 2 * 60 * 1000


def _verify_app(name: str, sent_at_ms: float) -> Verified:
    max_app_pages = 50
    matched_ids: List[str] = []
    # An app with the exact name whose createdAt can't be parsed may be the one just created: it is
    # never bound, and it makes the outcome unknown rather than "not created", so a re-run can't
    # create a duplicate.
    undated = False
    token: Optional[str] = None
    for _page in range(max_app_pages):
        listed = _call("ListApps", {"nextToken": token} if token else {})
        if listed.rc != 0 or not _is_object(listed.parsed):
            return _read_incomplete("apps", "a ListApps page failed")
        apps = _get(listed.parsed, "apps")
        for a in apps if isinstance(apps, list) else []:
            if (
                not _is_object(a)
                or not _strict_eq(_get(a, "name"), name)
                or _get(a, "status") == "DELETED"
                or not isinstance(_get(a, "appId"), str)
            ):
                continue
            created = _date_parse(_get(a, "createdAt"))
            if not _is_finite(created):
                undated = True
            elif created >= sent_at_ms - CLOCK_SKEW_MS:
                matched_ids.append(a["appId"])
        token = _next_token(listed.parsed)
        if not token:
            break
    if token:
        return _read_incomplete("apps", f"ListApps had more than {max_app_pages} pages")
    if undated:
        return _read_incomplete("apps", f"an app named '{name}' has no readable createdAt")
    if len(matched_ids) > 1:
        return {"exists": False, "id": None, "ambiguous": True, "count": len(matched_ids)}
    if len(matched_ids) == 1:
        return {"exists": True, "id": matched_ids[0]}
    return {"exists": False, "id": None}


def _price_amount(pr: Any) -> float:
    amount = _get(pr, "amount")
    a = _str_to_number(amount) if isinstance(amount, str) else math.nan
    return a if _is_finite(a) else 0.0


# Duplicate fee: the service keys a plan by (currency, amount in cents, isFree) with the billing
# cycle deliberately excluded, so two plans sharing that key are refused at publish -- two monthly,
# two annual, or a monthly and an annual. isFree is a zero fee AND every price zero: no overagePrice
# amount above 0 and no tiered band unitPrice above 0. A charging arm whose rate is 0.00 is still
# free, so a Free plan (USD, 0, free) and a $0 pay-as-you-go plan that actually charges (USD, 0,
# paid) key differently and do NOT collide. Surface each collision as a warning (not a failure):
# the spec still authors and the agent tells the seller to change one fee or drop a plan.
def _plan_fee_key(p: Any) -> Optional[Tuple[str, bool]]:
    definition = _get(p, "definition")
    price = _get(definition, "subscriptionPrice")
    currency = _get(price, "currencyCode")
    amount = _get(price, "amount")
    if not isinstance(currency, str):
        return None
    n = _str_to_number(amount) if isinstance(amount, str) else math.nan
    if not _is_finite(n):
        return None
    cents = _js_round(n * 100)
    iq = _get(definition, "includedQuotas")
    quotas = iq if _is_object(iq) else {}

    def charges(q: Any) -> bool:
        if not _is_object(q):
            return False
        flat = _get(q, "flat")
        if (
            _truthy(flat)
            and _get(flat, "overagePolicy") == "APPLY_FIXED_OVERAGE"
            and _price_amount(_get(flat, "overagePrice")) > 0
        ):
            return True
        tiered = _get(q, "tiered")
        tiered_price = _get(tiered, "tieredPrice")
        if (
            _truthy(tiered)
            and _truthy(tiered_price)
            and isinstance(_get(tiered_price, "tiers"), list)
        ):
            return any(_price_amount(_get(b, "unitPrice")) > 0 for b in tiered_price["tiers"])
        return False

    free = cents == 0 and not any(charges(q) for q in _values(quotas))
    return f"{currency}:{_js_str(cents)}:{'true' if free else 'false'}", free


def _list_all(op: str, array_key: str) -> Optional[List[Any]]:
    max_pages = 50
    items: List[Any] = []
    token: Optional[str] = None
    base = {"appId": _R.app_id, "scope": "live", "stage": "DRAFT"}
    for _page in range(max_pages):
        listed = _call(op, _page_input(base, token))
        if listed.rc != 0 or not _is_object(listed.parsed):
            return None
        arr = _get(listed.parsed, array_key)
        for it in arr if isinstance(arr, list) else []:
            if _is_object(it):
                items.append(it)
        token = _next_token(listed.parsed)
        if not token:
            break
    # Pages left unread mean a collision could sit on one of them: fail like a failed read, before any write.
    if token:
        return None
    return items


def _lower_name(v: Any) -> str:
    return _trim(v).lower() if isinstance(v, str) else ""


def _effective_metric(m: Dict[str, Any]) -> Tuple[Any, Any]:
    """The unitName and definition CreateMetric sends: the spec's, or the defaults for a missing value."""
    return (
        _or(_get(m, "unitName"), "request"),
        _or(_get(m, "definition"), {"filters": [], "function": "COUNT", "groupBy": [], "period": "MONTHLY"}),
    )


def _is_ident(v: Any) -> bool:
    return isinstance(v, str) and _IDENT_RE.fullmatch(v) is not None


def _metric_problem(unit_name: Any, d: Any) -> Optional[str]:
    """The first problem the service would refuse in a metric's effective unitName or definition, or None."""
    ident = "1-64 lowercase letters, digits or _, starting with a letter"
    if not _is_ident(unit_name):
        return f"unitName {_compact(unit_name)} must be {ident}"
    if not isinstance(d, dict):
        return "definition must be an object"
    filters = _get(d, "filters")
    if not isinstance(filters, list) or len(filters) > 10:
        return f"definition.filters must be a list of at most 10 filters (got {_compact(filters)})"
    for f in filters:
        if not _is_ident(_get(f, "field")):
            return f"filter field {_compact(_get(f, 'field'))} must be {ident}"
        if _get(f, "operator") not in FILTER_OPERATORS:
            return f"filter operator {_compact(_get(f, 'operator'))} must be EQUALS, NOT_EQUALS, IN or NOT_IN"
        values = _get(f, "values")
        if not isinstance(values, list) or not 1 <= len(values) <= 20 or not all(
            isinstance(v, str) and _FILTER_VALUE_RE.fullmatch(v) for v in values
        ):
            return f"filter values {_compact(values)} must be 1-20 strings of 1-256 characters without ' or \\"
    function = _get(d, "function")
    if function not in METRIC_FUNCTIONS:
        return f"definition.function {_compact(function)} must be SUM, COUNT or MAX"
    function_field = _get(d, "functionField")
    if (function != "COUNT" or not _nullish(function_field)) and not _is_ident(function_field):
        hint = "" if function == "COUNT" else f" ({function} needs one)"
        return f"definition.functionField {_compact(function_field)} must be {ident}{hint}"
    group_by = _get(d, "groupBy")
    if not isinstance(group_by, list) or len(group_by) > 5 or not all(_is_ident(g) for g in group_by):
        return f"definition.groupBy must be a list of at most 5 field names, each {ident} (got {_compact(group_by)})"
    if _get(d, "period") != "MONTHLY":
        return f"definition.period {_compact(_get(d, 'period'))} must be MONTHLY"
    return None


def _fail_metric_cap(added: int, existing: int) -> NoReturn:
    _emit_fail(
        f"this spec adds {added} new metric(s) and the app already has {existing}; the Metrics per app "
        f"quota (L-84963205) allows {MAX_METRICS_PER_APP} and is not adjustable. Return the choice to the "
        "developer: group actions into fewer meters, swap one meter out, or leave it as is. Do not "
        "redefine or archive an existing metric to make room without the developer's approval. Nothing "
        "was created."
    )


def _main(argv: List[str]) -> int:
    spec_file = argv[0] if argv else ""
    if not spec_file:
        _write(sys.stderr, "Usage: configure_plans.py SPEC_FILE\n")
        return 2
    if not os.path.exists(spec_file):
        _write(sys.stderr, f"spec file not found: {spec_file}\n")
        return 2

    try:
        with open(spec_file, encoding="utf-8", errors="replace") as fh:
            spec = _parse_json(fh.read())
    except (OSError, ValueError, RecursionError) as e:
        _write(sys.stderr, f"spec file is not valid JSON: {e}\n")
        return 2

    # The region is fixed (us-east-2, in aws_cli.py); a spec never carries one.
    if _truthy(spec) and _is_object(spec) and not _nullish(_get(spec, "region")):
        _emit_fail(
            f"the spec carries 'region' ({_compact(spec['region'])}); remove it. The region is fixed "
            "at us-east-2 and is never set in a spec. Nothing was created."
        )

    if spec is None:
        raise _ScriptError("Cannot read properties of null (reading 'appId')")
    _R.app_id = _get(spec, "appId")
    # When no appId is given this run creates the app (Step 0), so it has no existing metrics or plans
    # to read; when an appId is given the app may already carry resources this run must not collide with.
    app_created_this_run = not _truthy(_R.app_id)

    # Step -1: validate EVERY plan up front, before ANY network mutation (creates have no rollback).
    # Type-guard the array and each entry: a non-object entry or a non-array `spec.plans` must never
    # escape as a bare traceback, regressing the D12 "partial report, not a traceback" contract. An
    # absent `plans` means none; one that is present but not an array (an object, a string, a misspelled
    # shape) is refused, or the run would create nothing and report ok.
    spec_plans_raw = _get(spec, "plans")
    spec_metrics_raw = _get(spec, "metrics")
    if not _nullish(spec_plans_raw) and not isinstance(spec_plans_raw, list):
        _emit_fail(
            "spec 'plans' must be an array of { planId, definition } "
            f"(got {_typeof(spec_plans_raw)}). Nothing was created."
        )
    if not _nullish(spec_metrics_raw) and not isinstance(spec_metrics_raw, list):
        _emit_fail(
            "spec 'metrics' must be an array of { name, metricCode, ... } "
            f"(got {_typeof(spec_metrics_raw)}). Nothing was created."
        )
    # Creating the app needs the developer's app name. A generic default would create an app nobody can tell
    # apart, and the CreateApp read-back (_verify_app) matches by that exact name.
    app_name_value = _get(_get(spec, "app"), "name")
    if app_created_this_run and (not isinstance(app_name_value, str) or not _trim(app_name_value)):
        _emit_fail(
            "spec has no 'appId', so this run creates the app, and that needs a non-empty "
            "'app.name'. Nothing was created."
        )
    spec_plans: List[Any] = spec_plans_raw if isinstance(spec_plans_raw, list) else []
    for plan in spec_plans:
        if not isinstance(plan, dict) or "planId" not in plan or "definition" not in plan:
            _emit_fail(f"plan missing required 'planId'/'definition': {_compact(plan)}")
        _validate_quotas(plan["planId"], plan["definition"])
        pid = _js_str(plan["planId"])
        d = _or(plan["definition"], {})
        name = _get(d, "name")
        if not isinstance(name, str) or not _trim(name):
            _emit_fail(f"plan '{pid}': definition.name must be a non-empty string")
        # subscriptionPrice is required on every plan (a free plan is an explicit "0.00"), so a plan without one is
        # refused here, before any write, rather than by a 400 partway through the sequence.
        sub_price = _get(d, "subscriptionPrice")
        if not _is_price(sub_price):
            _emit_fail(
                f"plan '{pid}': subscriptionPrice is required as {{currencyCode, "
                "amount:'<decimal $>'} (a string, not cents; \"0.00\" for a free plan)"
            )
        # A numeric guard like the tiered bands' unitPrice, so a base fee like "abc" or "-5.00" is refused here, before
        # any write, instead of by a 400 at CreatePlan after the app and metrics were created. "0.00" stays valid: it is
        # how a free plan is written.
        sub_amount = _str_to_number(sub_price["amount"])
        if not _is_finite(sub_amount) or sub_amount < 0:
            _emit_fail(
                f"plan '{pid}': subscriptionPrice.amount must be a decimal-dollar string of 0 or more "
                f"(got '{sub_price['amount']}')"
            )
        # billingCycle is @required on every plan (FrontEndModel plan.smithy) with no server default, so a
        # spec plan that omits it, or carries anything other than MONTHLY/ANNUAL, is refused before any write.
        billing_cycle = _get(plan["definition"], "billingCycle")
        if not (isinstance(billing_cycle, str) and billing_cycle in ("MONTHLY", "ANNUAL")):
            _emit_fail(
                f"plan '{pid}' has no valid billingCycle (got '{_js_str(billing_cycle)}'); it is "
                "required (MONTHLY or ANNUAL)"
            )
    # Duplicate spec plan code: the script binds the server plan id by the spec planId, so two spec
    # plans sharing one code would overwrite each other's binding. Refuse before any write.
    seen_plan_codes: Set[Tuple[Any, ...]] = set()
    for plan in spec_plans:
        code_key = _key(plan["planId"])
        if code_key in seen_plan_codes:
            _emit_fail(
                f"plan code '{_js_str(plan['planId'])}' is used by more than one spec plan; the script "
                "binds ids by code"
            )
        seen_plan_codes.add(code_key)
    # Upgrade / downgrade lists: the service orders plans by price and lets a buyer move between
    # billing cycles, so a plan carries no list of the plans it can change to. A spec that still
    # names one is refused before any write rather than sent.
    for plan in spec_plans:
        definition = _or(plan["definition"], {})
        for field in _UNSUPPORTED_PLAN_FIELDS:
            if isinstance(definition, dict) and field in definition:
                _emit_fail(
                    f"plan '{_js_str(plan['planId'])}' carries '{field}', which is not supported: "
                    "plan order comes from price (within one billing cycle a pricier plan is an "
                    "upgrade and a cheaper one a downgrade) and a buyer can move between monthly and "
                    "annual. Remove the field. Nothing was created."
                )
    # Plan display names must be unique across the spec. A failed (5xx/transport) CreatePlan returns no
    # server id, so _verify_plan identifies the landed plan only by its display name -- the request no
    # longer carries a client planId. Two spec plans sharing a name could then bind the wrong server
    # id. Reject before any network write; names compare trimmed and
    # case-insensitive. A spec name that collides with an EXISTING plan on the app is caught separately,
    # against the listed existing plans, before any write (below).
    seen_plan_names: Set[str] = set()
    for plan in spec_plans:
        name = _get(plan["definition"], "name")
        raw_name = _trim(name) if isinstance(name, str) else ""
        if raw_name == "":
            continue
        name_key = raw_name.lower()
        if name_key in seen_plan_names:
            _emit_fail(
                "plan names must be unique; the service refuses duplicate plan names at publish, and "
                f"the 5xx read-back identifies a plan by name (duplicate name: '{raw_name}')"
            )
        seen_plan_names.add(name_key)
    # Validate metric SHAPE up front too, alongside plans: CreateApp (Step 0) and CreateMetric
    # (Step 1) have side effects with no rollback, so a malformed metric #2 discovered mid-loop would
    # orphan the app + metric #1 on AWS. Fail before ANY network write. The effective unitName and
    # definition (the values CreateMetric sends) are checked against the service's rules, and on a new
    # app the metric count against the per-app cap; an adopted app's cap check follows its ListMetrics
    # read. (Guarded list so a non-list spec.metrics / non-object entry never throws a bare traceback
    # -- D12 contract.)
    spec_metrics: List[Any] = spec_metrics_raw if isinstance(spec_metrics_raw, list) else []
    for m in spec_metrics:
        if not isinstance(m, dict) or "name" not in m or "metricCode" not in m:
            _emit_fail(f"metric missing required 'name'/'metricCode': {_compact(m)}")
        event_type = _get(m, "eventType")
        if not isinstance(event_type, str) or _trim(event_type) == "":
            _emit_fail(
                f"metric '{_js_str(m['metricCode'])}' missing required 'eventType' (the billable "
                "action name the runtime meters; CreateMetric needs it)"
            )
        if not _is_ident(event_type):
            _emit_fail(
                f"metric '{_js_str(m['metricCode'])}': eventType {_compact(event_type)} must be 1-64 "
                "lowercase letters, digits or _, starting with a letter; the service refuses it. Fix the "
                "spec (and the app's putEvent calls to match), then run configure_plans.py again. Nothing "
                "was created."
            )
        problem = _metric_problem(*_effective_metric(m))
        if problem:
            _emit_fail(
                f"metric '{_js_str(m['metricCode'])}': {problem}; the service refuses it. Fix the spec "
                '(for "no filters" write "filters": []), then run configure_plans.py again. Nothing was '
                "created."
            )
    if app_created_this_run and len(spec_metrics) > MAX_METRICS_PER_APP:
        _fail_metric_cap(len(spec_metrics), 0)
    # Duplicate spec metric code: the script binds the server metric id by the spec metricCode and a
    # plan's includedQuotas references it by that code, so two spec metrics sharing one code would
    # overwrite the binding and misroute a plan's quota. Refuse before any write.
    seen_metric_codes: Set[Tuple[Any, ...]] = set()
    for m in spec_metrics:
        code_key = _key(m["metricCode"])
        if code_key in seen_metric_codes:
            _emit_fail(
                f"metric code '{_js_str(m['metricCode'])}' is used by more than one spec metric; the "
                "script binds metric ids and plan quota keys by code"
            )
        seen_metric_codes.add(code_key)
    # Metric display names must be unique across the spec, for the same reason as plan names: the
    # CreateMetric body no longer carries the client metricCode, so a mint server never stores it and
    # _verify_metric must identify a landed metric by display name after a 5xx/transport failure. Two
    # spec metrics sharing a name could otherwise bind the wrong server id, wiring a plan's
    # includedQuotas to the wrong metric. Reject before any write; names compare trimmed and
    # case-insensitive.
    seen_metric_names: Set[str] = set()
    for m in spec_metrics:
        raw_name = _trim(m["name"]) if isinstance(m["name"], str) else ""
        if raw_name == "":
            continue
        name_key = raw_name.lower()
        if name_key in seen_metric_names:
            _emit_fail(
                "metric names must be unique; the service refuses duplicate metric names per app at "
                "publish, and the 5xx read-back identifies a metric by name (duplicate name: "
                f"'{raw_name}')"
            )
        seen_metric_names.add(name_key)

    # Duplicate fee (see _plan_fee_key).
    plans_by_fee_key: Dict[str, Dict[str, Any]] = {}
    for plan in spec_plans:
        fk = _plan_fee_key(plan)
        if fk is None:
            continue
        group = plans_by_fee_key.setdefault(fk[0], {"plans": [], "free": fk[1]})
        group["plans"].append(plan)
    for group in plans_by_fee_key.values():
        if len(group["plans"]) <= 1:
            continue
        ids = ", ".join(f"'{_js_str(p['planId'])}'" for p in group["plans"])
        kind = "free" if group["free"] else "paid/pay-as-you-go"
        _R.warnings.append(
            f"plans {ids} have the same fee and are both {kind}; the service refuses the second at "
            "publish -- change one fee or drop a plan"
        )

    # Warn (never fail) when a plan omits a metric this spec meters. Under the entitlement ruling a
    # metric the app meters but a plan does not list is DENIED for buyers on that plan
    # (QUOTA_EXCEEDED, limit 0), not granted unlimited. The same warning covers a listed metric whose
    # flat line is a 0 allowance with no overage price -- the gate denies it identically; a 0 with a
    # positive overage price is pay-per-use and does not warn. This only reports; the request shapes
    # are unchanged. A plan quota keyed by an adopted (non-spec) metric is out of view here.
    metered_codes = [
        m["metricCode"]
        for m in spec_metrics
        if isinstance(m["metricCode"], str) and m["metricCode"] != ""
    ]
    for plan in spec_plans:
        pid = _js_str(plan["planId"])
        quotas = _or(_get(plan["definition"], "includedQuotas"), {})
        listed = set(quotas.keys()) if isinstance(quotas, dict) else set()
        for code in metered_codes:
            if code not in listed:
                w = (
                    f"plan '{pid}' omits metric '{code}': buyers on '{pid}' will be denied that "
                    "feature (QUOTA_EXCEEDED, limit 0). Leaving a metric out is not unlimited; add an "
                    "includedQuotas line (a number) to include it."
                )
                _R.warnings.append(w)
                _write(sys.stderr, f"WARN: {w}\n")
            elif _flat_zero_without_overage(quotas[code]):
                w = (
                    f"plan '{pid}' includes metric '{code}' with an included quantity of 0 and no "
                    f"overage price: buyers on '{pid}' will be denied that feature (QUOTA_EXCEEDED, "
                    "limit 0). A 0 allowance with no overage price is not included; raise the included "
                    "quantity, or add an overage price to sell it per use."
                )
                _R.warnings.append(w)
                _write(sys.stderr, f"WARN: {w}\n")

    # Step 0: CreateApp only when no appId was given.
    if not _truthy(_R.app_id):
        app = _or(_get(spec, "app"), {})
        # CreateApp takes name and description (plus clientToken); the model has no appKey member.
        app_name = _trim(app["name"])  # validated non-empty in Step -1
        sent_at_ms = time.time() * 1000
        res = _call(
            "CreateApp",
            {
                "name": app_name,
                "description": _or(_get(app, "description"), ""),
                "clientToken": client_token(),
            },
        )
        parsed, raw, rc, status = res.parsed, res.raw, res.rc, res.status
        created_id = _dig(parsed, "appId")
        # Like _create_or_verify for metrics and plans: on a 5xx, a transport failure, or an exit 0 with no id,
        # the app may have been created, so read it back before failing (the POST is never retried). This is
        # the one read of an app by name the skill allows: the exact name this call just sent, in the caller's
        # own account, on an app created during this call (_verify_app checks createdAt). It never adopts an app
        # that existed before this run, and two matches are reported as ambiguous rather than guessed.
        unknown_outcome = (rc == 0 and created_id is None) or status is None or 500 <= status <= 599
        if unknown_outcome:
            verified = _verify_app(app_name, sent_at_ms)
            if verified.get("exists"):
                if rc == 0:
                    cause = "a successful response that carried no id"
                elif status is None:
                    cause = "a transport failure or an unrecognized error"
                else:
                    cause = f"HTTP {status}"
                _R.steps.append(
                    {
                        "op": "CreateApp",
                        "ok": True,
                        "id": verified["id"],
                        "note": f"verified after {cause}: the create response failed but an app with "
                        "this exact name exists on read-back; the POST was not retried",
                        "response": {"verifiedAfterFailure": True, "id": verified["id"]},
                    }
                )
                _R.app_id = verified["id"]
            elif verified.get("ambiguous"):
                _R.steps.append(
                    {"op": "CreateApp", "ok": False, "id": None, "response": _response(parsed, raw)}
                )
                _emit_fail(
                    f"CreateApp outcome unknown and {verified['count']} apps named '{app_name}' exist "
                    "on read-back: check the account before re-running, and pass the right appId."
                )
            elif verified.get("incomplete"):
                _R.steps.append(
                    {"op": "CreateApp", "ok": False, "id": None, "response": _response(parsed, raw)}
                )
                _emit_fail(
                    "CreateApp outcome unknown: the app may have been created, but the read-back "
                    f"could not finish ({verified['reason']}). Check the account for an app named "
                    f"'{app_name}' before re-running, and pass its appId if it exists."
                )
        if _truthy(_R.app_id):
            ok, id_ = True, _R.app_id
        else:
            ok, id_ = _record("CreateApp", parsed, raw, rc, ["appId"])
        _R.app_id = id_
        if not ok:
            if _is_app_name_conflict(parsed, raw):
                _emit_fail(
                    "CreateApp conflict (409): an app with this name or appKey already exists for this "
                    "account. STOP and ask the developer whether to reuse the existing app -- they "
                    "supply its appId -- or create with a new name; never resolve the app by name "
                    "(Phase 5 §3)."
                )
            _emit_fail("CreateApp failed")

    # Before any metric or plan write: on an adopted app, read its current metrics and plans and refuse
    # a spec name that already exists, so a 5xx/transport read-back (which identifies a resource only by
    # name) can only ever match a resource THIS run created -- never one that existed before. A list read
    # that fails is fatal before any write (the alternative is to create blind and risk binding a
    # pre-existing resource). A freshly created app (Step 0) has nothing to read, so skip.
    if not app_created_this_run:
        # Existing metrics -- refuse a spec metric whose name matches one (trimmed, lowercased).
        m_items = _list_all("ListMetrics", "metrics")
        if m_items is None:
            _emit_fail(
                "could not read the app's existing metrics; refusing before any write -- a failed "
                "read-back could otherwise bind a metric that existed before this run. Nothing was "
                "created."
            )
        existing_metric_by_name: Dict[str, str] = {}
        for m in m_items:
            nm = _lower_name(_get(m, "name"))
            if nm and nm not in existing_metric_by_name:
                existing_metric_by_name[nm] = _metric_id_of(m) or "(id unknown)"
        for m in spec_metrics:
            nm = _lower_name(m["name"])
            if nm and nm in existing_metric_by_name:
                _emit_fail(
                    f"a metric named '{_trim(m['name'])}' already exists on the app (id "
                    f"{existing_metric_by_name[nm]}); adopt it or rename the spec metric (section 3)"
                )
        # The cap counts the app's DRAFT metrics (archived ones are not listed; adopted ones are listed
        # and never in the spec).
        if len(m_items) + len(spec_metrics) > MAX_METRICS_PER_APP:
            _fail_metric_cap(len(spec_metrics), len(m_items))
        # Existing plans (stage=DRAFT names the authored draft explicitly: scope=live alone reads the published offering, which is empty before the first publish and would let a duplicate plan through) -- refuse a name collision, and warn on a fee-key
        # collision with an existing plan (the duplicate-fee rule spans the whole app, not just the spec).
        p_items = _list_all("ListPlans", "plans")
        if p_items is None:
            _emit_fail(
                "could not read the app's existing plans; refusing before any write -- a failed "
                "read-back could otherwise bind a plan that existed before this run. Nothing was "
                "created."
            )
        existing_plan_by_name: Dict[str, str] = {}
        existing_fee_keys: Dict[str, str] = {}
        for pl in p_items:
            nm = _lower_name(_get(_get(pl, "definition"), "name"))
            plan_id = _get(pl, "planId")
            pid_text = plan_id if isinstance(plan_id, str) else "(id unknown)"
            if nm and nm not in existing_plan_by_name:
                existing_plan_by_name[nm] = pid_text
            fk = _plan_fee_key(pl)
            if fk and fk[0] not in existing_fee_keys:
                existing_fee_keys[fk[0]] = pid_text
        for plan in spec_plans:
            nm = _lower_name(_get(plan["definition"], "name"))
            if nm and nm in existing_plan_by_name:
                _emit_fail(
                    f"a plan named '{_trim(plan['definition']['name'])}' already exists on the app (id "
                    f"{existing_plan_by_name[nm]}); adopt it or rename the spec plan (section 3)"
                )
        for plan in spec_plans:
            fk = _plan_fee_key(plan)
            if fk and fk[0] in existing_fee_keys:
                _R.warnings.append(
                    f"plan '{_js_str(plan['planId'])}' has the same fee as an existing plan on the app "
                    f"(id {existing_fee_keys[fk[0]]}); the service refuses the second at publish -- "
                    "change the fee or adopt the existing plan"
                )

    # Step 1: metrics -- CREATE ONLY (DRAFT). Bind the spec metricCode -> the id the server returned. No publish.
    # spec_metrics is the guarded, presence-validated list from Step -1 (validated before any write).
    # metricCode is the skill's own client key; it is NOT sent in the request body -- the service mints
    # the id. The server returns the id as metricId (newer builds) or metricCode (some builds);
    # whichever is present is read back and bound. The ARN is never the id.
    for m in spec_metrics:
        code = m["metricCode"]
        unit_name, definition = _effective_metric(m)
        body = {
            "name": m["name"],
            "description": _or(_get(m, "description"), ""),
            "unitName": unit_name,
            "eventType": m["eventType"],
            "definition": definition,
        }
        ok, id_ = _create_or_verify(
            f"CreateMetric[{_js_str(code)}]",
            "CreateMetric",
            {"appId": _R.app_id, **body},
            ["metricCode", "metricId"],
            _verify_metric(code, m["name"]),
        )
        if ok:
            _R.metric_ids[_js_str(code)] = (
                id_  # bind on create (or after a verified 5xx); no publish
            )

    # Rewrite a plan's includedQuotas keys from spec metricCodes to the server ids bound in Step 1.
    # A key that names no spec metric is passed through verbatim (an adopted metric, addressed by
    # the id the developer supplied). A key naming a spec metric whose create failed is reported as
    # missing, so the plan is not created with a quota on a metric that does not exist.
    spec_metric_codes = {_key(m["metricCode"]) for m in spec_metrics}

    def bind_quotas(definition: Dict[str, Any]) -> Tuple[Dict[str, Any], List[str]]:
        quotas = _get(definition, "includedQuotas")
        if not isinstance(quotas, dict):
            return definition, []
        bound: Dict[str, Any] = {}
        missing: List[str] = []
        changed = False
        for key, q in quotas.items():
            if _key(key) not in spec_metric_codes:
                bound[key] = q
                continue
            if _nullish(_R.metric_ids.get(key)):
                missing.append(key)
                continue
            bound[_R.metric_ids[key]] = q
            if _R.metric_ids[key] != key:
                changed = True
        return ({**definition, "includedQuotas": bound} if changed else definition), missing

    # Step 2: plans -- CREATE ONLY (DRAFT). Body {definition:<PlanDefinition>}; the server mints the planId.
    # The spec's planId is the skill's own client code -- used to bind the response id, NOT sent in the
    # body.
    for plan in spec_plans:
        plan_key = _js_str(plan["planId"])  # presence + quota shape already validated (Step -1)
        definition, unbound_metrics = bind_quotas(plan["definition"])
        if unbound_metrics:
            _R.overall_ok = False
            _R.steps.append(
                {
                    "op": f"CreatePlan[{plan_key}]",
                    "ok": False,
                    "id": None,
                    "note": "not created: includedQuotas names metric(s) whose create failed (no "
                    f"server id): {', '.join(unbound_metrics)}",
                }
            )
            continue
        ok, id_ = _create_or_verify(
            f"CreatePlan[{plan_key}]",
            "CreatePlan",
            {"appId": _R.app_id, "definition": definition},
            ["planId"],
            _verify_plan(definition["name"]),
        )
        if ok:
            _R.plan_ids[plan_key] = id_  # DRAFT plan; the server minted the id; no publish

    report = {
        "appId": _R.app_id,
        "steps": _R.steps,
        "metricIds": _R.metric_ids,
        "planIds": _R.plan_ids,
        "warnings": _R.warnings,
        "ok": _R.overall_ok,
    }
    _write(sys.stdout, (_dumps(report) or "") + "\n")
    return 0 if _R.overall_ok else 1


def main() -> None:
    try:
        code = _main(sys.argv[1:])
    except Exception as e:  # noqa: BLE001
        # Safety net: any unforeseen exception (a malformed spec that slips past the guards) must still
        # emit the structured {..., ok:false, error} report, not a bare traceback (D12 contract).
        _emit_fail(str(e) or type(e).__name__)
    sys.exit(code)


if __name__ == "__main__":
    main()
