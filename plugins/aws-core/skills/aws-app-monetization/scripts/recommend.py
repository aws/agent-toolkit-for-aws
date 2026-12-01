#!/usr/bin/env python3
# recommend.py — Phase 3 stage 3.3: get the pricing recommendation from GetPlanRecommendation.
# Standard library only: the call goes through the AWS CLI (`aws appmonetization
# get-plan-recommendation --region us-east-2`, via aws_cli.py), like configure_plans.py.
#
# The recommendation is computed server-side by the AWS App Monetization Recommendation API
# (GetPlanRecommendation). This script is a pure field mapping: it turns the Phase 3 §1.1 inputs in
# .monetize/inputs.json (snake_case, the engine's input) into a GetPlanRecommendationRequest
# (camelCase, request v2), sends it, and saves the response. It does no pricing arithmetic of its
# own. A key the API has no member for is an error naming the field (exit 2, nothing sent): nothing
# is dropped silently. A null value means "use the default" and is left out of the request.
#
# Request and response shapes: the inputs are first mapped to flat member names (map_inputs), then
# turned into the grouped GetPlanRecommendationRequest that is sent (to_grouped_request). The
# grouped response (one with a top-level `costs` object) is normalized to the flat layout before it
# is saved or printed, so recommendation.json and plans.spec.json keep the flat names. See
# build_bodies / normalize_response.
#
# Usage:
#   python3 recommend.py [INPUTS_JSON] [--plan-prices '{"Pro":7.99}'] [--details]
#       INPUTS_JSON defaults to $MONETIZE_APP_ROOT/.monetize/inputs.json. Sends the request, writes
#       the full response to $MONETIZE_APP_ROOT/.monetize/recommendation.json and the Phase 5 plan
#       spec to .monetize/plans.spec.json, and prints the response's `summary` (or `details` with
#       --details). --plan-prices sets what-if prices (plan name or plan code -> monthly USD),
#       replacing the inputs' plan_prices. --kept-prices sets the prices the developer keeps (same
#       names), replacing the inputs' kept_prices: they are sent as planPrices, and plans.spec.json
#       is built from the plans the response rebuilt at them (that evaluatedPlanPrices item's plans
#       and creditPacks).
#   python3 recommend.py --spec RECOMMENDATION_JSON [INPUTS_JSON]
#       Prints the Phase 5 plan spec ({plans, oneTimePrices}: the plans in the shape
#       configure_plans.py consumes, and each credit pack as a OneTimePriceDefinition for the Phase
#       5 §6a call) built from a saved response's `plans` and `creditPacks` (with an INPUTS_JSON
#       that has kept_prices, the plans and packs rebuilt at them). Overage is uncapped: no quota
#       carries a cap and no plan carries a spend limit, so a response's per-quota `overageCap` is
#       not read. No network call. With INPUTS_JSON, its `plan_names` set the plans' display names
#       in the spec.
#   python3 recommend.py --show RECOMMENDATION_JSON [INPUTS_JSON] [--details]
#       Reprints a saved response's summary (or details) in the plan names of INPUTS_JSON's
#       `plan_names`, for example after the developer renames a plan. No network call.
#
# Plan names: inputs.json `plan_names` ({"Pro": "Home Cook", ...}, optional; skill-only, never sent)
# names the plans everywhere the developer sees them: the printed summary and details (competitors'
# plans and the developer's own text are left as they are) and the display `name` of each plan in
# the Phase 5 spec, by planCode. planCode, the request and recommendation.json keep the engine
# names; plan_prices, kept_prices, --plan-prices and --kept-prices take either name.
#
# Listed prices: each comparable's `listed_pricing` in inputs.json (a short summary of the vendor's
# price, period and allowance; skill-only, never sent) is added to the printed competitors table as
# a column after the app name, headed LISTED_PRICING_HEADER and matched by name; a row without one
# shows "-". The value comes from a public page, so it is checked before a run
# (listed_pricing_problem) and printed as one escaped phrase of visible characters
# (listed_pricing_cell). recommendation.json keeps the API's text as returned.
#
# Competitor scores: with feature-scored comparables, the features, weights and every product's scores
# are not printed; they are saved after each successful run
# to .monetize/comparables.last.json; a successful run without them removes that file, so turning
# comparables on again starts fresh. The next run prints what changed since then, and sends a changed
# yardstick (features, weights, this app's scores) only with a new comparables.json
# yardstick.change_reason (exit 2 otherwise; competitive-intelligence.md step 11).
#
# Connection: the AWS CLI's own credential chain (environment, profiles, SSO, credential_process)
# and its endpoint for us-east-2. A missing or too-old AWS CLI, or no credentials, fails closed
# (exit 4) before anything is sent; credentials the service rejected (expired or invalid) also exit
# 4, since only the developer can fix them and a retry returns the same 403. Exit 1 is kept for
# errors a retry can clear (throttling, 5xx, transport).
#
# Comparables: with comparables_opt_in and a non-empty comparables list, .monetize/comparables.json
# (the competitive-intelligence working table) must exist and record every step 6 check, each sent
# comparable must be a HIGH or MEDIUM candidate there with its billing cadence noted, and
# features.weights must be the weights the checks were run on. Otherwise nothing is sent (exit 2)
# and each problem is named.
#
# Exit codes: 0 ok; 1 the service returned an error (its code and message printed), a transport
# error, or a malformed response; 2 usage, unreadable input, an input the API cannot carry, or
# comparables not ready to send; 4 the AWS CLI is missing or too old for AWS App Monetization, or no
# AWS credentials were found (nothing was sent).
#
# Port notes: this is a line-for-line port of the skill's former recommend.mjs, and its printed
# text, exit codes and written files are the same for the same inputs and API response. The few
# JavaScript semantics the output depends on are reproduced by the helpers in the "JavaScript value
# semantics" section: JSON parsing (numbers are IEEE doubles, the same error messages),
# JSON.stringify, Number#toString and #toFixed, object key order (integer-like keys first), string
# lengths in UTF-16 code units, JavaScript's \s, \b and `.` in regular expressions, and the
# TypeError messages a malformed file or response stops on.
"""Phase 3 stage 3.3: get the pricing recommendation from GetPlanRecommendation (see the header)."""

from __future__ import annotations

import decimal
import errno
import math
import os
import re
import sys
import unicodedata
from typing import Any, Callable, Dict, List, NoReturn, Optional, Tuple

from aws_cli import CliUnavailableError, app_root, aws_call

# ---- JavaScript value semantics ----
#
# JSON values are held as Python values: dict (a JavaScript object), list, str, float (every JSON
# number, as JavaScript reads it), bool and None (null). UNDEF stands for JavaScript's `undefined`:
# a missing member. It is left out of a written object, as JSON.stringify leaves it out.


class _Undefined:
    __slots__ = ()

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return "undefined"


UNDEF: Any = _Undefined()

# Members every plain JavaScript object inherits from Object.prototype. A lookup by a key from a
# file (`table[key]`) finds them, so the script's behaviour for such a key is reproduced (_lookup).
_PROTO_FUNCS = (
    "constructor",
    "__defineGetter__",
    "__defineSetter__",
    "hasOwnProperty",
    "__lookupGetter__",
    "__lookupSetter__",
    "isPrototypeOf",
    "propertyIsEnumerable",
    "toString",
    "valueOf",
    "toLocaleString",
)
_PROTO_NAMES = frozenset(_PROTO_FUNCS + ("__proto__",))


class _ProtoMember:
    """An Object.prototype member reached through a plain-object lookup: a native function, or
    Object.prototype itself for `__proto__`."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    @property
    def is_function(self) -> bool:
        return self.name != "__proto__"

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _ProtoMember) and other.name == self.name

    def __hash__(self) -> int:
        return hash(self.name)


class JsTypeError(Exception):
    """The TypeError the JavaScript runtime raises (reading a member of null, a call of a
    non-function), with its message."""


# JavaScript's \s (and String#trim): WhiteSpace and LineTerminator.
_WS_BODY = "\t\n\x0b\x0c\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_WS_CHARS = "\t\n\x0b\x0c\r \u00a0\u1680" + "".join(chr(c) for c in range(0x2000, 0x200B))
_WS_CHARS += "\u2028\u2029\u202f\u205f\u3000\ufeff"
_S = "[" + _WS_BODY + "]"  # \s
_NS = "[^" + _WS_BODY + "]"  # \S
_DOT = "[^\n\r\u2028\u2029]"  # `.` (no s flag)
_A = (
    re.ASCII
)  # \b, \w and \d are ASCII-only in JavaScript, and `i` folds ASCII letters only (no u flag)
_AI = re.ASCII | re.IGNORECASE


def _js_re(src: str, flags: int = 0) -> "re.Pattern[str]":
    """A JavaScript regular expression source with its \\s and \\S as JavaScript means them."""
    src = src.replace("[\\s-]", "[" + _WS_BODY + "-]").replace("\\S", _NS).replace("\\s", _S)
    return re.compile(src, flags)


def js_trim(s: str) -> str:
    return s.strip(_WS_CHARS)


def js_trim_end(s: str) -> str:
    return s.rstrip(_WS_CHARS)


def js_len(s: str) -> int:
    """String#length: UTF-16 code units."""
    return len(s) + sum(1 for ch in s if ord(ch) > 0xFFFF)


def js_pad_end(s: str, width: int) -> str:
    return s + " " * max(0, width - js_len(s))


def _to_units(s: str) -> str:
    """The string as UTF-16 code units (an astral character becomes its surrogate pair)."""
    if all(ord(ch) <= 0xFFFF for ch in s):
        return s
    out = []
    for ch in s:
        c = ord(ch)
        if c > 0xFFFF:
            c -= 0x10000
            out.append(chr(0xD800 + (c >> 10)) + chr(0xDC00 + (c & 0x3FF)))
        else:
            out.append(ch)
    return "".join(out)


_PAIR = re.compile("[\ud800-\udbff][\udc00-\udfff]")


def _from_units(s: str) -> str:
    """UTF-16 code units back to a string: surrogate pairs become their character, lone ones
    stay."""
    return _PAIR.sub(
        lambda m: chr(
            0x10000 + ((ord(m.group(0)[0]) - 0xD800) << 10) + ord(m.group(0)[1]) - 0xDC00
        ),
        s,
    )


def is_obj(v: Any) -> bool:
    return isinstance(v, dict)


def is_num(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def present(v: Any) -> bool:
    return v is not UNDEF and v is not None


def js_truthy(v: Any) -> bool:
    if v is None or v is UNDEF or v is False:
        return False
    if v is True:
        return True
    if is_num(v):
        return v == v and v != 0
    if isinstance(v, str):
        return v != ""
    return True


def _num_float(x: Any) -> float:
    if isinstance(x, int):
        try:
            return float(x)
        except OverflowError:
            return math.inf if x > 0 else -math.inf
    return float(x)


def js_num_str(x: Any) -> str:
    """Number#toString(): the shortest round-trip digits, in JavaScript's notation."""
    f = _num_float(x)
    if f != f:
        return "NaN"
    if f in (math.inf, -math.inf):
        return "Infinity" if f > 0 else "-Infinity"
    if f == 0:
        return "0"
    sign = "-" if f < 0 else ""
    t = decimal.Decimal(repr(abs(f))).as_tuple()
    digits = "".join(str(d) for d in t.digits)
    exp = int(t.exponent)
    stripped = digits.rstrip("0")
    exp += len(digits) - len(stripped)
    digits = stripped or "0"
    k = len(digits)
    n = k + exp
    if k <= n <= 21:
        body = digits + "0" * (n - k)
    elif 0 < n <= 21:
        body = digits[:n] + "." + digits[n:]
    elif -6 < n <= 0:
        body = "0." + "0" * (-n) + digits
    else:
        e = n - 1
        mant = digits if k == 1 else digits[0] + "." + digits[1:]
        body = f"{mant}e{'+' if e >= 0 else '-'}{abs(e)}"
    return sign + body


def js_to_fixed(x: Any, places: int) -> str:
    """Number#toFixed(places): the exact value rounded half away from zero (not banker's
    rounding)."""
    f = _num_float(x)
    if not math.isfinite(f) or abs(f) >= 1e21:
        return js_num_str(f)
    neg = f < 0
    ctx = decimal.Context(prec=200)
    q = decimal.Decimal(abs(f)).quantize(
        decimal.Decimal(1).scaleb(-places), rounding=decimal.ROUND_HALF_UP, context=ctx
    )
    return ("-" if neg else "") + format(q, "f")


def js_str(v: Any) -> str:
    """String(v), as a template literal shows a value."""
    if isinstance(v, str):
        return v
    if v is None:
        return "null"
    if v is UNDEF:
        return "undefined"
    if v is True:
        return "true"
    if v is False:
        return "false"
    if is_num(v):
        return js_num_str(v)
    if isinstance(v, list):
        return ",".join("" if (x is None or x is UNDEF) else js_str(x) for x in v)
    if isinstance(v, _ProtoMember):
        if not v.is_function:
            return "[object Object]"
        return f"function {'Object' if v.name == 'constructor' else v.name}() {{ [native code] }}"
    if callable(v):
        return "function () { [native code] }"
    return "[object Object]"


_INDEX_KEY = re.compile("(?:0|[1-9][0-9]*)")


def _is_index_key(k: str) -> bool:
    return bool(k) and "0" <= k[0] <= "9" and bool(_INDEX_KEY.fullmatch(k)) and int(k) < 4294967295


def js_keys(d: Dict[str, Any]) -> List[str]:
    """Object.keys order: integer-like keys ascending, then the others in insertion order."""
    idx = [k for k in d if _is_index_key(k)]
    if not idx:
        return list(d)
    idx.sort(key=int)
    return idx + [k for k in d if not _is_index_key(k)]


def _lookup(table: Dict[str, Any], key: Any) -> Any:
    """table[key] on a plain JavaScript object: an own member, else an inherited Object.prototype
    member, else undefined."""
    k = key if isinstance(key, str) else js_str(key)
    if k in table:
        return table[k]
    if k in _PROTO_NAMES:
        return _ProtoMember(k)
    return UNDEF


def _set(d: Dict[str, Any], key: Any, value: Any) -> None:
    """obj[key] = value. Assigning `__proto__` sets the object's prototype, not a member, so it adds
    nothing an Object.keys or JSON.stringify sees."""
    k = key if isinstance(key, str) else js_str(key)
    if k == "__proto__":
        return
    d[k] = value


def _prop(obj: Any, key: str) -> Any:
    """obj.key on any JSON value; reading a member of null or undefined is a TypeError."""
    if obj is None or obj is UNDEF:
        raise JsTypeError(
            f"Cannot read properties of {'null' if obj is None else 'undefined'} (reading '{key}')"
        )
    if isinstance(obj, dict):
        return obj.get(key, UNDEF)
    return UNDEF


def _get(d: Dict[str, Any], key: str) -> Any:
    return d.get(key, UNDEF)


def _strict_eq(a: Any, b: Any) -> bool:
    """a === b."""
    if is_num(a) and is_num(b):
        return bool(a == b)
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    if isinstance(a, bool) and isinstance(b, bool):
        return a is b
    if isinstance(a, _ProtoMember) and isinstance(b, _ProtoMember):
        return a.name == b.name
    return a is b


def _iterable(v: Any) -> List[Any]:
    """The values a `for ... of` loop visits."""
    if isinstance(v, list):
        return v
    if isinstance(v, str):
        return list(v)
    if isinstance(v, bool):
        raise JsTypeError(
            f"boolean {js_str(v)} is not iterable (cannot read property Symbol(Symbol.iterator))"
        )
    if is_num(v):
        raise JsTypeError(
            f"number {js_str(v)} is not iterable (cannot read property Symbol(Symbol.iterator))"
        )
    if isinstance(v, _ProtoMember) and v.is_function:
        raise JsTypeError(f"{js_str(v)} is not iterable")
    raise JsTypeError("object is not iterable (cannot read property Symbol(Symbol.iterator))")


def _array_method(v: Any, what: str) -> List[Any]:
    """`(x || []).filter(...)` and the like: a value with no such method is a TypeError naming the
    call."""
    if isinstance(v, list):
        return v
    raise JsTypeError(f"{what} is not a function")


def _clone(v: Any) -> Any:
    """structuredClone of a JSON value."""
    if isinstance(v, dict):
        return {k: _clone(v[k]) for k in js_keys(v)}
    if isinstance(v, list):
        return [_clone(x) for x in v]
    return v


def _drops(v: Any) -> bool:
    """A member JSON.stringify leaves out of an object (undefined, a function)."""
    return v is UNDEF or (isinstance(v, _ProtoMember) and v.is_function) or callable(v)


def _quote(s: str) -> str:
    out = ['"']
    for ch in s:
        c = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif c < 0x20:
            out.append({8: "\\b", 9: "\\t", 10: "\\n", 12: "\\f", 13: "\\r"}.get(c, "\\u%04x" % c))
        elif 0xD800 <= c <= 0xDFFF:
            out.append("\\u%04x" % c)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def js_stringify(v: Any, indent: int = 0) -> str:
    """JSON.stringify(v, null, indent) for a JSON value (undefined members left out)."""
    gap = " " * indent

    def ser(x: Any, cur: str) -> Optional[str]:
        if x is None:
            return "null"
        if x is True:
            return "true"
        if x is False:
            return "false"
        if isinstance(x, str):
            return _quote(x)
        if is_num(x):
            f = _num_float(x)
            return js_num_str(f) if math.isfinite(f) else "null"
        if _drops(x):
            return None
        inner = cur + gap
        if isinstance(x, list):
            items = [ser(y, inner) for y in x]
            parts = ["null" if p is None else p for p in items]
            if not parts:
                return "[]"
            if not gap:
                return "[" + ",".join(parts) + "]"
            return "[\n" + inner + (",\n" + inner).join(parts) + "\n" + cur + "]"
        if isinstance(x, dict):
            members = []
            for k in js_keys(x):
                s = ser(x[k], inner)
                if s is not None:
                    members.append(_quote(k) + (": " if gap else ":") + s)
            if not members:
                return "{}"
            if not gap:
                return "{" + ",".join(members) + "}"
            return "{\n" + inner + (",\n" + inner).join(members) + "\n" + cur + "}"
        return "{}"  # Object.prototype: no own enumerable members

    out = ser(v, "")
    return "null" if out is None else out


def to_wire(v: Any) -> Any:
    """The value the request file carries, as Python's json module writes it: each number as the
    text JSON.stringify writes for it reads back (8.0 goes as 8, an integer, as the API's integer
    members need), keys in JavaScript order, undefined members left out."""
    if isinstance(v, bool) or v is None or isinstance(v, str):
        return v
    if is_num(v):
        s = js_num_str(v)
        if s in ("NaN", "Infinity", "-Infinity"):
            return None
        return int(s) if re.fullmatch("-?[0-9]+", s) else float(s)
    if isinstance(v, list):
        return [None if _drops(x) else to_wire(x) for x in v]
    if isinstance(v, dict):
        return {k: to_wire(v[k]) for k in js_keys(v) if not _drops(v[k])}
    return {}


class JsonSyntaxError(ValueError):
    """JSON.parse's SyntaxError, with V8's message."""


class _JsonParser:
    """JSON.parse: numbers as doubles, the same accepted text and V8's error messages."""

    _SPECIAL = ("[object Object]", "undefined", "Infinity", "NaN")

    def __init__(self, text: str) -> None:
        self.src = _to_units(text)  # positions in messages count UTF-16 code units
        self.n = len(self.src)
        self.pos = 0

    def fail(self, pos: int, message: Optional[str] = None) -> Any:
        src = self.src
        if message is None:
            if pos >= self.n:
                raise JsonSyntaxError("Unexpected end of JSON input")
            ch = src[pos]
            if ch == "-" or "0" <= ch <= "9":
                message = "Unexpected number"
            elif ch == '"':
                message = "Unexpected string"
            elif src in self._SPECIAL:
                raise JsonSyntaxError(f'"{_from_units(src)}" is not valid JSON')
            else:
                if self.n < 21:
                    ctx = f'"{src}"'
                elif pos < 10:
                    ctx = f'"{src[: pos + 10]}"...'
                elif pos < self.n - 10:
                    ctx = f'..."{src[pos - 10 : pos + 10]}"...'
                else:
                    ctx = f'..."{src[pos - 10 :]}"'
                raise JsonSyntaxError(
                    _from_units(f"Unexpected token '{ch}', {ctx} is not valid JSON")
                )
        line = 1
        last_break = 0
        i = 0
        while i < pos:
            if src[i] == "\r" and i < pos - 1 and src[i + 1] == "\n":
                i += 1
            if src[i] in "\r\n":
                line += 1
                last_break = i + 1
            i += 1
        column = 1 + i - last_break
        where = "" if message.endswith("after JSON") else " in JSON"
        raise JsonSyntaxError(f"{message}{where} at position {pos} (line {line} column {column})")

    def ws(self) -> None:
        while self.pos < self.n and self.src[self.pos] in " \t\n\r":
            self.pos += 1

    def parse(self) -> Any:
        v = self.value()
        self.ws()
        if self.pos < self.n:
            self.fail(self.pos, "Unexpected non-whitespace character after JSON")
        return v

    def value(self) -> Any:
        self.ws()
        if self.pos >= self.n:
            self.fail(self.pos)
        ch = self.src[self.pos]
        if ch == '"':
            return self.string()
        if ch == "{":
            return self.obj()
        if ch == "[":
            return self.arr()
        if ch == "-" or "0" <= ch <= "9":
            return self.number()
        for word, val in (("true", True), ("false", False), ("null", None)):
            if ch == word[0]:
                return self.literal(word, val)
        return self.fail(self.pos)

    def literal(self, word: str, val: Any) -> Any:
        for c in word[1:]:
            self.pos += 1
            if self.pos >= self.n:
                self.fail(self.pos)
            if self.src[self.pos] != c:
                self.fail(self.pos)
        self.pos += 1
        return val

    def digits(self) -> None:
        while self.pos < self.n and "0" <= self.src[self.pos] <= "9":
            self.pos += 1

    def _digit_at(self, i: int) -> bool:
        return i < self.n and "0" <= self.src[i] <= "9"

    def number(self) -> float:
        start = self.pos
        if self.src[self.pos] == "-":
            self.pos += 1
            if not self._digit_at(self.pos):
                self.fail(self.pos, "No number after minus sign")
        if self.src[self.pos] == "0":
            self.pos += 1
            if self._digit_at(self.pos):
                self.fail(self.pos)
        else:
            self.digits()
        if self.pos < self.n and self.src[self.pos] == ".":
            self.pos += 1
            if not self._digit_at(self.pos):
                self.fail(self.pos, "Unterminated fractional number")
            self.digits()
        if self.pos < self.n and self.src[self.pos] in "eE":
            self.pos += 1
            if self.pos < self.n and self.src[self.pos] in "+-":
                self.pos += 1
            if not self._digit_at(self.pos):
                self.fail(self.pos, "Exponent part is missing a number")
            self.digits()
        return float(self.src[start : self.pos])

    def string(self) -> str:
        self.pos += 1
        out: List[str] = []
        src = self.src
        while True:
            if self.pos >= self.n:
                self.fail(self.pos, "Unterminated string")
            ch = src[self.pos]
            if ch == '"':
                self.pos += 1
                return _from_units("".join(out))
            if ch == "\\":
                self.pos += 1
                if self.pos >= self.n:
                    self.fail(self.pos)
                esc = src[self.pos]
                simple = {'"': '"', "\\": "\\", "/": "/", "b": "\b", "f": "\f", "n": "\n"}
                simple.update({"r": "\r", "t": "\t"})
                if esc in simple:
                    out.append(simple[esc])
                    self.pos += 1
                elif esc == "u":
                    code = 0
                    for _ in range(4):
                        self.pos += 1
                        h = src[self.pos] if self.pos < self.n else ""
                        if not h or h not in "0123456789abcdefABCDEF":
                            self.fail(self.pos, "Bad Unicode escape")
                        code = code * 16 + int(h, 16)
                    out.append(chr(code))
                    self.pos += 1
                else:
                    self.fail(self.pos, "Bad escaped character")
                continue
            if ord(ch) < 0x20:
                self.fail(self.pos, "Bad control character in string literal")
            out.append(ch)
            self.pos += 1

    def obj(self) -> Dict[str, Any]:
        self.pos += 1
        d: Dict[str, Any] = {}
        self.ws()
        if self.pos >= self.n or self.src[self.pos] not in '"}':
            self.fail(self.pos, "Expected property name or '}'")
        if self.src[self.pos] == "}":
            self.pos += 1
            return d
        while True:
            key = self.string()
            self.ws()
            if self.pos >= self.n or self.src[self.pos] != ":":
                self.fail(self.pos, "Expected ':' after property name")
            self.pos += 1
            d[key] = self.value()
            self.ws()
            if self.pos < self.n and self.src[self.pos] == ",":
                self.pos += 1
                self.ws()
                if self.pos >= self.n or self.src[self.pos] != '"':
                    self.fail(self.pos, "Expected double-quoted property name")
                continue
            if self.pos < self.n and self.src[self.pos] == "}":
                self.pos += 1
                return d
            self.fail(self.pos, "Expected ',' or '}' after property value")

    def arr(self) -> List[Any]:
        self.pos += 1
        out: List[Any] = []
        self.ws()
        if self.pos < self.n and self.src[self.pos] == "]":
            self.pos += 1
            return out
        while True:
            out.append(self.value())
            self.ws()
            if self.pos < self.n and self.src[self.pos] == ",":
                self.pos += 1
                continue
            if self.pos < self.n and self.src[self.pos] == "]":
                self.pos += 1
                return out
            self.fail(self.pos, "Expected ',' or ']' after array element")


def js_json_parse(text: str) -> Any:
    """JSON.parse(text); raises JsonSyntaxError with V8's message."""
    return _JsonParser(text).parse()


def _cat(ch: str) -> str:
    return unicodedata.category(ch)


def _is_letter(ch: str) -> bool:  # \p{L}
    return _cat(ch)[0] == "L"


def _is_number(ch: str) -> bool:  # \p{N}
    return _cat(ch)[0] == "N"


# ---- recommendation ----

API_PATH = "/plan-recommendation"

# Plan name -> planCode, as the recommendation names its plans. What-if prices may name these plans
# only.
PLAN_CODES: Dict[str, str] = {
    "Free": "free",
    "Pro": "pro",
    "Max": "max",
    "Pay as you go": "pay_as_you_go",
    "Annual": "pro_annual",
}
WHATIF_PLANS = ["Pro", "Max", "Pay as you go"]

# Engine plans a developer may rename via plan_names (the display name in the Phase 5 spec). The
# engine's annual plan keeps its name, "Annual", and no other plan may take it.
NAMEABLE_PLANS = ["Free", "Pro", "Max", "Pay as you go"]
_ANNUAL_PLAN = "Annual"
_PLAN_NAME_MAX = 40


class MappingError(Exception):
    pass


def _plan_name_chars_ok(name: str) -> bool:
    # /^[\p{L}][\p{L}\p{N}'&.\- ]*$/u
    return _is_letter(name[0]) and all(
        _is_letter(ch) or _is_number(ch) or ch in "'&.- " for ch in name[1:]
    )


_PROMISE = re.compile(r"\b(free|trial|unlimited|lifetime)\b", _AI)
_SEVERAL = re.compile(
    r"\b(team|teams|family|seat|seats|company|org|organization|enterprise|group)\b", _AI
)
_RUNS_OF_SPACE = re.compile(_S + "+")


def plan_names(pn: Any) -> Dict[str, str]:
    """plan_names -> {engineWord: displayName}, validated. null/undefined/{} = standard names."""
    if not present(pn):
        return {}
    if not is_obj(pn):
        raise MappingError(
            "plan_names must be an object of engine plan -> your plan name, e.g. "
            '{"Pro": "Home Cook"}'
        )
    out_names: Dict[str, str] = {}
    seen: Dict[str, str] = {}
    for k in js_keys(pn):
        v = pn[k]
        if not present(v):
            continue
        if k not in NAMEABLE_PLANS:
            raise MappingError(
                f"plan_names: unknown plan '{k}'; rename one of {', '.join(NAMEABLE_PLANS)}"
            )
        name = _RUNS_OF_SPACE.sub(" ", js_trim(v)) if isinstance(v, str) else v
        if not isinstance(name, str) or not name or js_len(name) > _PLAN_NAME_MAX:
            raise MappingError(
                f"plan_names.{k}: a plan name is 1-{_PLAN_NAME_MAX} characters of text"
            )
        if "(" in name or ")" in name:
            raise MappingError(f"plan_names.{k}: a plan name has no parentheses")
        if name.lower() == _ANNUAL_PLAN.lower():
            raise MappingError(
                f"plan_names.{k}: '{name}' is the name of the annual plan; pick another name"
            )
        if len(name.split(" ")) > 3:
            raise MappingError(f"plan_names.{k}: '{name}' is more than 3 words; use a short name")
        if not _plan_name_chars_ok(name):
            raise MappingError(
                f"plan_names.{k}: '{name}' must start with a letter and use only letters, digits, "
                "spaces, ' & . -"
            )
        # Words a plan name must not promise: a paid plan is never free or a trial; any plan can
        # carry a quota.
        promise = _PROMISE.search(name)
        if promise and not (k == "Free" and promise.group(1).lower() == "free"):
            raise MappingError(
                f"plan_names.{k}: '{name}' says \"{promise.group(1)}\", which the {k} plan does "
                "not promise; pick another name"
            )
        # A plan sold to one person: no name that implies seats or several people.
        if _SEVERAL.search(name):
            raise MappingError(
                f"plan_names.{k}: '{name}' suggests several people, but every plan is for one "
                "buyer; pick another name"
            )
        key = name.lower()
        if key in seen:
            raise MappingError(f"plan_names: '{name}' is used for both {seen[key]} and {k}")
        seen[key] = k
        out_names[k] = name
    # A new name holding another engine plan's word ("Pro Max", "Max Chef") would read as that plan:
    # never allowed.
    for k in js_keys(out_names):
        name = out_names[k]
        clash = next(
            (
                w
                for w in NAMEABLE_PLANS
                if w != k and re.search(r"\b" + w.replace(" ", _S + "+") + r"\b", name, _AI)
            ),
            None,
        )
        if clash:
            raise MappingError(
                f"plan_names.{k}: '{name}' uses the word '{clash}', which is another plan's name; "
                "pick another name"
            )
    return out_names


_DISPLAY = re.compile("^(" + _DOT + r"*?)( \(annual\))?\Z")


def plan_display_name(engine_name: Any, names: Any) -> Any:
    """Display name of one engine plan name under plan_names; unchanged when not renamed ("Annual"
    never is). A response from an engine before the "Annual" name ("Pro (annual)") keeps its suffix
    on the renamed Pro."""
    m = _DISPLAY.match(js_str(engine_name))
    if not m:
        raise JsTypeError("Cannot read properties of null (reading '1')")
    base = _lookup(names, m.group(1)) if js_truthy(names) else names
    return js_str(base) + (m.group(2) or "") if js_truthy(base) else engine_name


def _md_escape(s: Any) -> str:
    """The API's markdown escape for a name from the developer or a public page (engine
    common.md_escape)."""
    return re.sub(r"[|\[\]`]", lambda m: "\\" + m.group(0), js_str(s))


_LINK = re.compile(
    r"\[(?:[^\]\\]|\\" + _DOT + r")*\]\([^)" + _WS_BODY + r"]*\)|https?://" + _NS + "+", _A
)


def _protected_spans(text: str, inp: Any) -> List[Tuple[int, int]]:
    """Text in the response that must never be renamed: competitors' and alternatives' names (with a
    plan word right after them, which is their plan, e.g. "Acme Pro"), the developer's own free text
    (an app called "Max Notes"), and links. Only strings that hold a plan word matter; a string that
    is just a plan word is not protected."""
    words = "|".join(re.escape(w) for w in NAMEABLE_PLANS)
    has_word = re.compile(r"\b(?:" + words + r")\b", _A)
    named: List[str] = []  # names followed by their own plan word
    plain: List[str] = []

    def add(lst: List[str], v: Any) -> None:
        if isinstance(v, str) and js_trim(v):
            lst.extend([v, _md_escape(v)])

    if is_obj(inp):
        for k in ["comparables", "outside_options"]:
            for c in inp[k] if isinstance(_get(inp, k), list) else []:
                if is_obj(c):
                    add(named, _get(c, "name"))
        # A competitor's listed price is the vendor's own text ("Pro $9.99/month"): its plan words
        # are theirs.
        for c in inp["comparables"] if isinstance(_get(inp, "comparables"), list) else []:
            lp = _get(c, "listed_pricing") if is_obj(c) else UNDEF
            if isinstance(lp, str) and js_trim(lp):
                plain.extend([lp, _md_escape(lp), _md_escape(lp).replace("~", "\\~")])
        add(plain, _get(inp, "app"))
        for p in TEXT_LIMITS:
            lst, _, field = p.partition("[].")
            if not field:
                add(plain, _get(inp, p))
            else:
                for x in inp[lst] if isinstance(_get(inp, lst), list) else []:
                    if is_obj(x):
                        add(plain, _get(x, field))
    spans: List[Tuple[int, int]] = []

    def mark(rx: "re.Pattern[str]") -> None:
        for m in rx.finditer(text):
            spans.append((m.start(), m.end()))

    for n in dict.fromkeys(named):
        mark(
            re.compile(
                "(?<![A-Za-z0-9_])" + re.escape(n) + "(?:" + _S + "+(?:" + words + r")\b)?", _A
            )
        )
    for s in dict.fromkeys(plain):
        if has_word.search(s) and js_trim(s) not in NAMEABLE_PLANS:
            mark(re.compile(re.escape(s)))
    mark(_LINK)  # a link: its label is a source, e.g. rival.example/pro
    return spans


_VOWEL = re.compile("[AEIOaeio]")
_U_START = re.compile("[Uu]")
_U_CONSONANT = re.compile("[Uu](ni|s[eu]|ti|ra|re)")


def _starts_with_vowel_sound(word: str) -> bool:
    """ "an" before Author, Athlete, Elite, Expert, Insider, Owner, Ultimate; "a" before User,
    Unicorn, Home."""
    return bool(_VOWEL.match(word)) or (bool(_U_START.match(word)) and not _U_CONSONANT.match(word))


_ARTICLE = re.compile(r"\b([Aa]) ", _A)
_ADD_NO_MAX = re.compile("(add|no) max")


def _rename_line(line: str, names: Dict[str, str], spans: List[Tuple[int, int]]) -> str:
    """One line with the plan words renamed, in a single pass (a new name that holds another plan's
    word is never renamed again); positions inside `spans` (offsets into the line) are left as they
    are."""
    words = js_keys(names)
    if not words:
        return line
    lower_free = "|free plan" if js_truthy(names.get("Free")) else ""
    max_cmd = '|(?<=")(?:add|no) max(?=")' if js_truthy(names.get("Max")) else ""
    rx = re.compile(
        r"\b(?:" + "|".join(re.escape(w) for w in words) + lower_free + max_cmd + r")\b", _A
    )

    def rename(m: "re.Match[str]") -> str:
        w = m.group(0)
        at = m.start()
        if any(at < b and at + len(w) > a for a, b in spans):
            return w
        if w == "free plan":
            return f"{names['Free']} plan"
        if _ADD_NO_MAX.fullmatch(w):
            return f"{w[:-3]}{names['Max']}"
        return names[w]

    renamed = rx.sub(rename, line)
    # The engine writes "a Pro plan"; a new name that starts with a vowel sound takes "an".
    out: List[str] = []
    last = 0
    for m in _ARTICLE.finditer(renamed):
        j = m.end()
        while j < len(renamed) and _is_letter(renamed[j]):
            j += 1
        if j == m.end():
            continue
        nxt = renamed[m.end() : j]
        is_renamed = any(names[k].split(" ")[0] == nxt for k in js_keys(names))
        if is_renamed and _starts_with_vowel_sound(nxt):
            out.append(renamed[last : m.start()])
            out.append(f"{m.group(1)}n ")
            last = m.end()
    out.append(renamed[last:])
    return "".join(out)


# Plain-text plan list in the details: a run of lines "  <label>  <rest>" whose rest starts at one
# column.
_PLAN_LIST = re.compile("^ {2}(" + _NS + _DOT + "*?)(?: {2,}| (?=\\$))(" + _NS + _DOT + "*)\\Z")


def rename_plans_in_text(text: Any, names: Any, inp: Any) -> Any:
    """The API's summary or details with every plan the developer renamed (plan_names) shown by its
    new name, so the developer sees one set of names. Competitors' plans and the developer's own
    text are untouched, and the plain-text plan list in the details ("  Pro         $16.99/mo ...")
    is re-aligned to the longer names."""
    if not isinstance(text, str) or not js_truthy(names) or not js_keys(names):
        return text
    lines = text.split("\n")
    starts: List[int] = []
    s = 0
    for ln in lines:
        starts.append(s)
        s += len(ln) + 1
    all_spans = _protected_spans(text, inp)

    def spans_of(k: int, frm: int, length: int) -> List[Tuple[int, int]]:
        # Protected spans as offsets into the slice [frm, frm + length) of line k.
        s0 = starts[k] + frm
        return [(a - s0, b - s0) for a, b in all_spans if a < s0 + length and b > s0]

    def piece(k: int, frm: int, to: Optional[int] = None) -> str:
        end = len(lines[k]) if to is None else to
        return _rename_line(lines[k][frm:end], names, spans_of(k, frm, end - frm))

    out_lines = [piece(k, 0) for k in range(len(lines))]
    i = 0
    while i < len(lines):
        if not _PLAN_LIST.match(lines[i]):
            i += 1
            continue
        j = i
        while j < len(lines) and _PLAN_LIST.match(lines[j]):
            j += 1
        cols16: List[int] = []  # the column in UTF-16 code units, as the layout is measured
        cols: List[int] = []
        for ln in lines[i:j]:
            m = _PLAN_LIST.match(ln)
            rest = m.group(2) if m else ""
            cols16.append(js_len(ln) - js_len(rest))
            cols.append(len(ln) - len(rest))
        if j - i >= 2 and all(c == cols16[0] for c in cols16):
            labels = [js_trim_end(piece(k, 0, cols[k - i])) for k in range(i, j)]
            width = max([cols16[0]] + [js_len(lb) + 2 for lb in labels])
            for k in range(i, j):
                out_lines[k] = js_pad_end(labels[k - i], width) + piece(k, cols[k - i])
        i = j
    return "\n".join(out_lines)


# Longest listed price shown or accepted, in characters.
LISTED_PRICING_MAX = 120
# Header of the column, naming where the text comes from so it reads as copied data, not the API's
# own text.
LISTED_PRICING_HEADER = "Listed price (vendor page, unverified)"


def _is_line_break(ch: str) -> bool:
    """Line breaks and other control characters, which would end a table row:
    [\\p{Cc}\\p{Zl}\\p{Zp}]."""
    return _cat(ch) in ("Cc", "Zl", "Zp")


def _not_visible(ch: str) -> bool:
    """Anything that is not a visible letter, digit, punctuation mark, symbol or space. This is an
    allowlist, so it also covers characters that render as nothing: zero-width spaces and joiners,
    direction overrides, Unicode tag characters, variation selectors and other combining marks (text
    is NFC-normalized first, so accented letters stay single letters).
    [^\\p{L}\\p{N}\\p{P}\\p{S}\\p{Zs}]"""
    c = _cat(ch)
    return not (c[0] in "LNPS" or c == "Zs")


# Markdown or HTML that would render as something other than plain text in a table cell: a link or
# image, inline code, a tag, a backslash escape.
_LISTED_MARKUP = re.compile(r"\]\(|`|</?[a-z!]|\\", _AI)
# Sentence breaks: a listed price is one phrase, so a full stop before a space or the end, or any of
# ! ? ; is not part of one. A decimal point ("$0.01") is not a break.
_LISTED_SENTENCE = re.compile(r"\.(?:" + _S + r"|\Z)|[!?;]")


def _is_word_iu(ch: str) -> bool:
    """\\w with the i and u flags: the ASCII word characters and the two that case-fold to them."""
    return (ch.isascii() and (ch.isalnum() or ch == "_")) or ch in "\u017f\u212a"


def _listed_price_ok(t: str) -> bool:
    """Starts with a price in US dollars ("$10/month", "$0.004 per minute") or a free tier ("Free:
    15 recipes/week"), after at most a short tier name ("Pro $9.99/month", "Team: $19/user/month",
    "c.ai+ $9.99/month", "Gemini 2.5 Pro $19.99/month"):
    /^(?:[\\p{L}\\p{N}+&'.-]+:? ){0,3}(?:\\$\\s?\\d|free\\b)/iu. A full stop inside a name is kept; one
    before a space is still refused by _LISTED_SENTENCE."""
    n = len(t)
    starts = [0]  # where the price may start: after 0, 1, 2 or 3 tier-name words
    pos = 0
    for _ in range(3):
        j = pos
        while j < n and (_is_letter(t[j]) or _is_number(t[j]) or t[j] in "+&'.-"):
            j += 1
        if j == pos:
            break
        if j < n and t[j] == ":":
            j += 1
        if j >= n or t[j] != " ":
            break
        pos = j + 1
        starts.append(pos)

    def digit(i: int) -> bool:
        return i < n and "0" <= t[i] <= "9"

    for p in starts:
        if p < n and t[p] == "$":
            if (p + 1 < n and t[p + 1] in _WS_CHARS and digit(p + 2)) or digit(p + 1):
                return True
        word = t[p : p + 4]
        if word.isascii() and word.lower() == "free":
            if p + 4 >= n or not _is_word_iu(t[p + 4]):
                return True
    return False


def listed_pricing_problem(v: Any) -> Optional[str]:
    """Why a comparable's listed_pricing cannot be shown, or None when it can (or is absent)."""
    if v is UNDEF or v is None:
        return None
    if not isinstance(v, str):
        return "listed_pricing must be text"
    t = js_trim(unicodedata.normalize("NFC", v))
    if not t:
        return None
    if any(_is_line_break(ch) for ch in t):
        return "listed_pricing must be one line with no control characters"
    if any(_not_visible(ch) for ch in t):
        return (
            "listed_pricing must use only visible characters (no zero-width, text-direction or tag "
            "characters)"
        )
    length = len(t)
    if length > LISTED_PRICING_MAX:
        return f"listed_pricing is {length} characters; keep it to {LISTED_PRICING_MAX} or fewer"
    if _LISTED_MARKUP.search(t):
        return "listed_pricing must be plain text: no links, code, HTML tags or backslashes"
    if not _listed_price_ok(t):
        return (
            'listed_pricing must start with the price ("$10/month, 1,500 credits"), or "Free", '
            "after at most a tier name"
        )
    if _LISTED_SENTENCE.search(t):
        return "listed_pricing must be one phrase: commas and parentheses, no full stops, !, ? or ;"
    return None


def listed_pricing_cell(v: Any) -> str:
    """A listed price as one table cell: after NFC normalization, line breaks, control characters
    and other spaces become plain spaces, every other character that is not a visible letter, digit,
    punctuation mark or symbol is removed, runs of spaces become one, the text is cut to
    LISTED_PRICING_MAX characters, then backslashes, bars, brackets, backticks, tildes and angle
    brackets are escaped. add_listed_prices prints only values that pass listed_pricing_problem, so
    a saved recommendation shown again (--show) gets the same check as a run; this encoding keeps
    the table intact even so."""
    t = unicodedata.normalize("NFC", js_str(v))
    t = "".join(" " if (_is_line_break(ch) or _cat(ch) == "Zs") else ch for ch in t)
    t = "".join(ch for ch in t if not _not_visible(ch))
    t = js_trim(re.sub(" +", " ", t))
    if len(t) > LISTED_PRICING_MAX:
        t = js_trim_end(t[: LISTED_PRICING_MAX - 1]) + "\u2026"
    t = t.replace("\\", "\\\\")
    return re.sub(r"[|\[\]`~<>]", lambda m: "\\" + m.group(0), t)


def _table_cells(line: str) -> List[str]:
    """Cells of one markdown table row, split at bars that are not escaped ("| a | b\\|c |" -> ["a",
    "b\\|c"])."""
    inner = re.sub(r"^\||\|\Z", "", js_trim(line))
    return [js_trim(c) for c in re.split(r"(?<!\\)\|", inner)]


_MAIN_ALT = re.compile(_S + r"*\(main alternative\)\Z")
_BOLD = re.compile(r"^\*\*(" + _DOT + r"*)\*\*\Z")
_UNESCAPE = re.compile(r"\\([|\[\]`~\\])")


def _plain_name(cell: str) -> str:
    """A name cell as plain text: bold and the "(main alternative)" note removed, markdown escapes
    undone."""
    s = _MAIN_ALT.sub("", cell, count=1)
    s = _BOLD.sub(lambda m: m.group(1), s, count=1)
    return _UNESCAPE.sub(lambda m: m.group(1), s)


_LISTED_TABLE_HEAD = re.compile(r"^\| App \|")
_TABLE_SEPARATOR = re.compile(r"^\|(?:" + _S + "*:?-+:?" + _S + r"*\|)+" + _S + r"*\Z")
_TABLE_ROW = re.compile(r"^\|" + _DOT + r"*\|" + _S + r"*\Z")
COMPETITORS_HEADING = "### Similar apps' pricing"


def add_listed_prices(text: Any, inp: Any) -> Dict[str, Any]:
    """The competitors table ("| App | ..." under "Similar apps' pricing") with a
    LISTED_PRICING_HEADER column after the app name: each row's comparable, matched by name, shows
    its listed_pricing (skill-only, never sent) when it passes listed_pricing_problem, else "-".
    `found` is False when inputs carry a listed price and the text has the competitors section but
    no table in the layout this reads (a header row starting "| App |" and its separator)."""
    comps = (
        [c for c in inp["comparables"] if is_obj(c)]
        if is_obj(inp) and isinstance(_get(inp, "comparables"), list)
        else []
    )
    listed: Dict[str, str] = {}
    for c in comps:
        lp = _get(c, "listed_pricing")
        name = _get(c, "name")
        if (
            isinstance(lp, str)
            and js_trim(lp)
            and isinstance(name, str)
            and not listed_pricing_problem(lp)
        ):
            listed[js_trim(name)] = js_trim(lp)
    if not isinstance(text, str) or not listed:
        return {"text": text, "found": True}
    lines = text.split("\n")
    found = False
    i = 0
    while i < len(lines):
        nxt = lines[i + 1] if i + 1 < len(lines) else ""
        if not _LISTED_TABLE_HEAD.match(lines[i]) or not _TABLE_SEPARATOR.match(nxt):
            i += 1
            continue
        found = True
        lines[i] = _LISTED_TABLE_HEAD.sub(
            lambda m: f"| App | {LISTED_PRICING_HEADER} |", lines[i], count=1
        )
        lines[i + 1] = re.sub(r"^\|", "|---|", lines[i + 1], count=1)
        j = i + 2
        while j < len(lines) and _TABLE_ROW.match(lines[j]):
            first = _table_cells(lines[j])[0]
            v = listed.get(_plain_name(first))
            at = lines[j].find("|", lines[j].find(first) + len(first))
            cell = listed_pricing_cell(v) if v else "-"
            lines[j] = f"{lines[j][:at]}| {cell} {lines[j][at:]}"
            j += 1
        i = j
    return {"text": "\n".join(lines), "found": found or COMPETITORS_HEADING not in text}


def present_text(text: Any, names: Any, inp: Any) -> Any:
    """The printed summary or details: plans in the developer's names, then the listed prices in the
    competitors table (after renaming, so a competitor's listed text keeps its own plan words). A
    listed price with no table to show it in is said on stderr, so a change in the table's layout is
    not silent."""
    r = add_listed_prices(rename_plans_in_text(text, names, inp), inp)
    if not r["found"]:
        _write(
            2,
            "note: the competitors table was not found in this text, so the listed prices are not "
            "shown\n",
        )
    return r["text"]


# ---- Competitor scores: the feature scores and weights the agent chose (skill-only display) ----
#
# The engine turns `features` (this app's scores, the shared weights, each customer type's
# feature_weights) and each comparable's or outside option's `features` into a quality per
# competitor, and that quality moves the price. They are the agent's estimates; they are not printed
# (a developer cannot read them). After every successful run the yardstick and
# each competitor's public terms and scores are saved to .monetize/comparables.last.json
# (scores_snapshot); the next run prints what changed (score_changes), and a change to the
# yardstick itself (the features, the weights, this app's scores) is sent only with a new
# comparables.json yardstick.change_reason (yardstick_change_problem). The display does no pricing
# arithmetic: weights are shown as their share of the total.

LAST_SCORES_FILE = "comparables.last.json"
CHANGES_HEADING = (
    "**What changed since the last recommendation** (scores and weights are my estimates; prices are "
    "from public pages):"
)


def _score_cell(v: Any) -> str:
    """A name, feature or reason as one table cell or phrase: the listed-price encoding (visible
    characters only, escaped, at most LISTED_PRICING_MAX characters)."""
    return listed_pricing_cell(v)


def _num_map(v: Any) -> Dict[str, float]:
    """{feature: number} from a features or weights object; other members are left out."""
    if not is_obj(v):
        return {}
    return {js_str(k): float(v[k]) for k in js_keys(v) if is_num(v[k])}


def _weight_shares(w: Dict[str, float]) -> Dict[str, float]:
    total = sum(x for x in w.values() if x > 0)
    return {k: (x / total if total > 0 else 0.0) for k, x in w.items()}


def _pct(x: float) -> str:
    return f"{js_num_str(round(x * 100))}%"


def scores_snapshot(inp: Any, reason: Any = None) -> Optional[Dict[str, Any]]:
    """What the next run compares against: the yardstick (features, weights, this app's scores,
    each customer type's feature_weights) and each comparable's name, public terms and scores. None
    when no feature-scored comparables are sent."""
    if not is_obj(inp) or _get(inp, "comparables_opt_in") is not True:
        return None
    comps = _get(inp, "comparables")
    feats = _get(inp, "features")
    if not isinstance(comps, list) or not comps or not is_obj(feats):
        return None
    ours = _num_map(_get(feats, "ours"))
    if not ours:
        return None
    weights = _num_map(_get(feats, "weights")) or {k: 1.0 for k in ours}
    seg_w: Dict[str, Dict[str, float]] = {}
    segs = _get(inp, "customer_segments")
    for s in segs if isinstance(segs, list) else []:
        if is_obj(s) and is_obj(_get(s, "feature_weights")):
            seg_w[js_str(_get(s, "name"))] = _num_map(s["feature_weights"])
    rows = []
    for kind, lst in (("app", comps), ("by hand", _get(inp, "outside_options"))):
        for c in lst if isinstance(lst, list) else []:
            if not is_obj(c):
                continue
            row: Dict[str, Any] = {"kind": kind, "name": js_str(_get(c, "name"))}
            for k in ("mechanism", "price", "included", "overage"):
                if present(_get(c, k)):
                    row[k] = c[k]
            if is_obj(_get(c, "features")):
                row["features"] = _num_map(c["features"])
            elif is_num(_get(c, "quality")):
                row["quality"] = float(c["quality"])
            rows.append(row)
    out: Dict[str, Any] = {
        "ours": ours,
        "weights": weights,
        "segment_weights": seg_w,
        "competitors": rows,
    }
    if isinstance(reason, str) and js_trim(reason):
        out["change_reason"] = js_trim(reason)
    return out


def _yardstick_diffs(old: Any, new: Dict[str, Any]) -> List[str]:
    """The yardstick changes, in plain words: features added or dropped, weights moved by at least one
    percentage point, this app's scores, each customer type's weights. [] when unchanged."""
    if not is_obj(old):
        return []
    out: List[str] = []
    ow, nw = _num_map(_get(old, "weights")), new["weights"]
    oo, no = _num_map(_get(old, "ours")), new["ours"]
    osh, nsh = _weight_shares(ow), _weight_shares(nw)
    added = [k for k in no if k not in oo]
    dropped = [k for k in oo if k not in no]
    if added:
        out.append(
            "features added: "
            + ", ".join(
                f"{_score_cell(k)} (weight {_pct(nsh.get(k, 0.0))}, your app {js_num_str(no[k])})"
                for k in added
            )
        )
    if dropped:
        out.append(
            "features dropped: "
            + ", ".join(f"{_score_cell(k)} (was weight {_pct(osh.get(k, 0.0))})" for k in dropped)
        )
    moved = [
        f"{_score_cell(k)} {_pct(osh[k])} -> {_pct(nsh[k])}"
        for k in no
        if k in oo and k in osh and k in nsh and abs(round(osh[k] * 100) - round(nsh[k] * 100)) >= 1
    ]
    if moved:
        out.append("weights: " + ", ".join(moved))
    ours = [
        f"{_score_cell(k)} {js_num_str(oo[k])} -> {js_num_str(no[k])}"
        for k in no
        if k in oo and oo[k] != no[k]
    ]
    if ours:
        out.append("your app's scores: " + ", ".join(ours))
    oseg = _get(old, "segment_weights")
    oseg = oseg if is_obj(oseg) else {}
    for name in sorted(set(js_keys(oseg)) | set(new["segment_weights"])):
        a = _num_map(_get(oseg, name)) if present(_get(oseg, name)) else {}
        b = new["segment_weights"].get(name, {})
        if js_stringify(_sort_keys(a)) != js_stringify(_sort_keys(b)):
            sa, sb = _weight_shares(a), _weight_shares(b)
            words = ", ".join(f"{_score_cell(k)} {_pct(sb[k])}" for k in b) or "the shared weights"
            was = ", ".join(f"{_score_cell(k)} {_pct(sa[k])}" for k in a) or "the shared weights"
            out.append(f"customer type {_score_cell(name)} now decides on {words} (was {was})")
    return out


def _term_text(v: Any) -> str:
    """A competitor's public term (price, allowance, overage, how it charges) in the change list: a
    number as JavaScript prints it, any other value through the listed-price encoding (it comes from
    inputs.json, which holds text read from public pages); 'none' when absent."""
    if not present(v):
        return "none"
    return js_num_str(v) if is_num(v) else _score_cell(v)


def score_changes(old: Any, new: Optional[Dict[str, Any]]) -> List[str]:
    """Every change between the last run's snapshot and this one, one line each: the yardstick, then
    competitors added or dropped, their public terms and their scores. [] when nothing changed or
    there is no earlier snapshot."""
    if not is_obj(old) or new is None:
        return []
    out = _yardstick_diffs(old, new)
    olist = _get(old, "competitors")
    by_old = {
        (js_str(_get(r, "kind")), js_str(_get(r, "name"))): r
        for r in (olist if isinstance(olist, list) else [])
        if is_obj(r)
    }
    by_new = {(r["kind"], r["name"]): r for r in new["competitors"]}
    added = [k for k in by_new if k not in by_old]
    dropped = [k for k in by_old if k not in by_new]
    if added:
        out.append("alternatives added: " + ", ".join(_score_cell(n) for _, n in added))
    if dropped:
        out.append("alternatives dropped: " + ", ".join(_score_cell(n) for _, n in dropped))
    for key, r in by_new.items():
        o = by_old.get(key)
        if o is None:
            continue
        bits = []
        for k, label in (("price", "price"), ("included", "included"), ("overage", "overage"),
                         ("mechanism", "how it charges")):  # fmt: skip
            a, b = _get(o, k), _get(r, k)
            if js_stringify(a if present(a) else None) != js_stringify(b if present(b) else None):
                bits.append(f"{label} {_term_text(a)} -> {_term_text(b)}")
        # Only features both runs scored on: a feature added or dropped is listed once, above, and the
        # new scores on it are in the table.
        of, nf = _num_map(_get(o, "features")), r.get("features", {})
        both = [k for k in nf if k in of and k in new["ours"] and k in _num_map(_get(old, "ours"))]
        sc = [f"{_score_cell(k)} {js_num_str(of[k])} -> {js_num_str(nf[k])}" for k in both if of[k] != nf[k]]
        if sc:
            bits.append("scores: " + ", ".join(sc))
        oq, nq = _get(o, "quality"), r.get("quality")
        if is_num(oq) and nq is not None and float(oq) != nq:
            bits.append(f"quality {js_num_str(oq)} -> {js_num_str(nq)}")
        if bits:
            out.append(f"{_score_cell(r['name'])}: " + "; ".join(bits))
    if out and isinstance(new.get("change_reason"), str) and _yardstick_diffs(old, new):
        out.append(
            "why the features, weights or your app's scores changed: "
            + _score_cell(new["change_reason"])
        )
    return out


def yardstick_change_problem(last: Any, inp: Any, table: Any) -> Optional[str]:
    """A yardstick that differs from the last run's needs a new reason in comparables.json
    (yardstick.change_reason, different from the one the last run recorded): re-research keeps the
    features, weights and this app's scores unless there is new evidence. None when allowed."""
    new = scores_snapshot(inp)
    diffs = _yardstick_diffs(last, new) if new is not None else []
    if not diffs:
        return None
    yardstick = _get(table, "yardstick") if is_obj(table) else UNDEF
    reason = _get(yardstick, "change_reason") if is_obj(yardstick) else UNDEF
    old_reason = _get(last, "change_reason") if is_obj(last) else UNDEF
    if isinstance(reason, str) and js_trim(reason) and js_trim(reason) != js_str(
        old_reason if present(old_reason) else ""
    ):
        return None
    return (
        "the features, weights or your app's scores differ from the last recommendation ("
        + "; ".join(diffs)
        + f"). Keep the last ones (.monetize/{LAST_SCORES_FILE}), or record the new evidence in "
        "comparables.json yardstick.change_reason (competitive-intelligence.md step 11)"
    )


def _read_last_scores(path: str) -> Any:
    """The last run's competitor scores (LAST_SCORES_FILE), or None when there is none. A file that
    cannot be read or is not a JSON object is set aside with a note: it only feeds the change list
    and the yardstick check, so it never stops a run."""
    if not os.path.exists(path):
        return None
    try:
        with open(path, "rb") as fh:
            last = js_json_parse(fh.read().decode("utf-8", "replace"))
    except Exception:  # noqa: BLE001 - any unreadable file is treated the same way
        last = None
    if not is_obj(last):
        _write(2, f"note: {path} could not be read, so changes since the last run are not shown\n")
        return None
    return last


def _price_text(p: Any) -> Optional[str]:
    """"$9.99" from a response Money ({currencyCode, amount}); None when there is none."""
    amount = _get(p, "amount") if is_obj(p) else UNDEF
    return f"${js_str(amount)}" if isinstance(amount, str) and amount else None


def _read_saved_price(path: str) -> Any:
    """The recommendedPrice of the last saved recommendation, or None when it cannot be read."""
    try:
        with open(path, "rb") as fh:
            rec = normalize_response(js_json_parse(fh.read().decode("utf-8", "replace")))
    except Exception:  # noqa: BLE001 - an unreadable earlier file only drops the price line
        return None
    return _get(rec, "recommendedPrice") if is_obj(rec) else None


def add_competitor_scores(text: Any, inp: Any, changes: Optional[List[str]] = None) -> Any:
    """After a re-run, what changed since the last one, right after the competitors table under
    "Similar apps' pricing", or at the end when the text has no such table. The scores themselves
    are not printed: they are saved for the next run's comparison only."""
    block = [CHANGES_HEADING, ""] + [f"- {c}" for c in changes] if changes else []
    if not isinstance(text, str) or not block:
        return text
    lines = text.split("\n")
    at = None
    for i in range(len(lines) - 1):
        if _LISTED_TABLE_HEAD.match(lines[i]) and _TABLE_SEPARATOR.match(lines[i + 1]):
            j = i + 2
            while j < len(lines) and _TABLE_ROW.match(lines[j]):
                j += 1
            at = j
            break
    if at is None:
        return text + "\n\n" + "\n".join(block)
    return "\n".join(lines[:at] + [""] + block + lines[at:])



def to_engine_keys(pp: Any, names: Any) -> Any:
    """plan_prices / kept_prices keyed by the developer's plan names -> the engine names (planCodes
    and engine names pass through), so a what-if can name a plan the way the developer sees it."""
    if not is_obj(pp) or not js_truthy(names) or not js_keys(names):
        return pp
    back: Dict[str, Any] = {}
    for k in js_keys(names):
        back[js_str(names[k]).lower()] = k
    out: Dict[str, Any] = {}
    for k in js_keys(pp):
        engine = _lookup(back, js_str(k).lower())
        out[js_str(engine if js_truthy(engine) else k)] = pp[k]
    return out


# prior_overrides path -> AssumptionName on the flat request; population.seed was the flat request's
# `seed`. The grouped request takes the four checkout drop-off rates as market.checkoutDropOff
# (CHECKOUT_DROP_OFF); it has no seed and no value spread, so population.seed, population.sigma_m
# and every unknown path are refused before anything is sent (map_inputs refuses unknown paths,
# to_grouped_request seed and VALUE_SPREAD).
ASSUMPTION_PATHS: Dict[str, str] = {
    "friction.free": "CHECKOUT_DROP_OFF_FREE",
    "friction.per_use": "CHECKOUT_DROP_OFF_PER_USE",
    "friction.tiered": "CHECKOUT_DROP_OFF_TIERED",
    "friction.flat": "CHECKOUT_DROP_OFF_FLAT",
    "population.sigma_m": "VALUE_SPREAD",
}
_SEED_PATH = "population.seed"
# AssumptionName -> its member of the grouped market.checkoutDropOff. An absent member is the
# engine's benchmark.
CHECKOUT_DROP_OFF: Dict[str, str] = {
    "CHECKOUT_DROP_OFF_FREE": "freePlan",
    "CHECKOUT_DROP_OFF_FLAT": "flat",
    "CHECKOUT_DROP_OFF_PER_USE": "perUse",
    "CHECKOUT_DROP_OFF_TIERED": "tiered",
}

# v1 / pre-v2 keys: still rejected by name, with what replaced them.
_REPLACED: Dict[str, str] = {
    "value": "replaced by actions[].minutes_saved, the minutes one use saves",
    "value_basis": "replaced by minutes_saved_basis",
    "diy": 'replaced by outside_options [{name, mechanism: "diy", effort_hrs, quality}]',
    "archetype_weights": "replaced by customer_segments",
    "one_time": "not an input: one-time payments are credit packs (credit_pack: true)",
    "actions[].weight": "removed in request v2",
    "actions[].value_per_use": "renamed prv, the dollar value of one use",
    "actions[].typical_monthly_usage": "renamed typical_usage",
    "comparables[].overlap": "removed in request v2; give quality or features",
    "team_size": (
        "removed: there is no Team or per-seat plan, so leave it out (prices are per user)"
    ),
    "team_size_basis": "removed: there is no Team or per-seat plan, so leave it out",
    "diminishing": "removed: how fast later uses lose value is set by app_type on the server",
    "access_premium": (
        "removed: what a monthly plan is worth over paying per use is set by app_type on the server"
    ),
    "customer_segments[].access_premium": (
        "removed: what a monthly plan is worth over paying per use is set by app_type on the server"
    ),
}

# Kept in inputs.json for the agent's own record, never sent: they change no price, plan, verdict or
# label. minutes_saved_low/high: a value range moved only the confidence reason text.
# customer_segments_basis: the engine never read it. segment_confirmed / segment_hint: the API takes
# the segment as the caller's answer (phase 3 asks before calling), so where it came from only
# matters to the agent. pricing_model_pref_confirmed: false while a FLAT pricing_model_pref is the
# agent's access-app proposal (phase 3 1.1), so the agent keeps saying it is its own. They stay
# legal here so older inputs.json files still map. comparables[].listed_pricing: the price as the
# vendor states it, which recommend.py adds to the printed competitors table itself
# (add_listed_prices); the API prices from price, included and overage. sources: who gave each
# answer ({"free_tier": "developer", "actions[0].minutes_saved": "developer", ...}); the API has no
# member for it and labels a plan choice as the developer's whenever one is sent, so
# _check_plan_choice_sources sends a plan choice only when sources says the developer made it.
LOCAL_ONLY = [
    "customer_segments_basis",
    "segment_confirmed",
    "segment_hint",
    "cost_check_declined",
    "pricing_model_pref_confirmed",
    "actions[].minutes_saved_low",
    "actions[].minutes_saved_high",
    "comparables[].listed_pricing",
    "sources",
]

_Handler = Callable[[Any, Dict[str, Any], str], None]


def _drop(_v: Any, _out: Dict[str, Any], _p: str) -> None:
    pass


def _local_only(prefix: str) -> Dict[str, _Handler]:
    """LOCAL_ONLY paths under `prefix` ('' for the top level, 'actions[]' for each action,
    'comparables[]' for each comparable) -> _map_struct extra handlers that drop the field. Adding a
    path to LOCAL_ONLY is the only change needed to keep a field local."""
    return {
        (p[len(prefix) + 1 :] if prefix else p): _drop
        for p in LOCAL_ONLY
        if (p.startswith(f"{prefix}.") if prefix else "." not in p)
    }


# Free-text inputs.json fields and the most characters GetPlanRecommendation takes for each
# (printable, no < or >). Checked before sending, so an over-long note is named here instead of
# coming back as a 400 from the API. A path ending in [] applies to every element of that list.
TEXT_LIMITS: Dict[str, int] = {
    "app": 128,
    "minutes_saved_basis": 256,
    "value_share_basis": 256,
    "expected_users_basis": 256,
    "non_aws_costs_note": 256,
    "actions[].unit": 64,
    "customer_segments[].name": 64,
    "customer_segments[].who": 256,
    "outside_options[].name": 128,
    "comparables[].name": 128,
}


def _check_text(inp: Dict[str, Any], bad: List[str]) -> None:
    def one(p: str, v: Any, mx: int) -> None:
        if not isinstance(v, str):
            return  # a wrong type is named by the API's own validation
        length = js_len(v)
        if length == 0:
            why: Optional[str] = "is empty"
        elif length > mx:
            why = f"is {length} characters"
        elif "<" in v or ">" in v:
            why = "contains < or >"
        elif any(_cat(ch) in ("Cc", "Cf") for ch in v):
            why = "contains a control character"
        else:
            why = None
        if why:
            bad.append(f"{p}: {why}; the API takes 1-{mx} printable characters without < or >")

    for path, mx in TEXT_LIMITS.items():
        lst, _, field = path.partition("[].")
        if not field:
            one(path, _get(inp, path), mx)
            continue
        for i, x in enumerate(inp[lst] if isinstance(_get(inp, lst), list) else []):
            if is_obj(x):
                one(f"{lst}[{i}].{field}", _get(x, field), mx)


def _same(v: Any, _p: str = "") -> Any:
    return v


def _upper(v: Any, _p: str = "") -> Any:
    return v.upper() if isinstance(v, str) else v


def _inclusion(v: Any, _p: str = "") -> Any:
    return "INCLUDE" if v is True else "EXCLUDE" if v is False else v


def usd_price(x: Any, _p: str = "") -> Dict[str, Any]:
    """A USD number -> the API's Price {currencyCode, amount: decimal string}, at least two decimal
    places ("19.00", "14.99"); more only when the number has them (a per-request price of 0.035
    stays "0.035"). A non-number is passed through unchanged so the server's validation names the
    field."""
    if is_num(x) and math.isfinite(_num_float(x)):
        s = re.sub("0+$", "", js_to_fixed(x, 10))
        whole, _, frac = s.partition(".")
        s = f"{whole}.{frac.ljust(2, '0')}"
        if re.fullmatch(r"-0\.0+", s):
            s = s[1:]
        return {"currencyCode": "USD", "amount": s}
    return {"currencyCode": "USD", "amount": x}


_Field = Tuple[str, Callable[[Any, str], Any]]


def _call_extra(h: Any, v: Any, out: Dict[str, Any], p: str) -> None:
    if isinstance(h, _ProtoMember):
        # An inherited Object.prototype member called as a handler: most ignore the arguments.
        if not h.is_function:
            raise JsTypeError("extra[k] is not a function")
        if h.name in ("__defineGetter__", "__defineSetter__"):
            raise JsTypeError(f"Object.prototype.{h.name}: Expecting function")
        return
    h(v, out, p)


def _map_struct(
    src: Any,
    where: str,
    fields: Dict[str, _Field],
    bad: List[str],
    extra: Optional[Dict[str, _Handler]] = None,
) -> Any:
    """One structure: field spec = {inputKey: (member, convert)}. Null fields are left out (engine
    default); a key with no member is recorded as unmappable, named by its path."""
    if not is_obj(src):
        return src  # the server's validation names a wrong type
    handlers: Dict[str, Any] = extra or {}
    out: Dict[str, Any] = {}
    for k in js_keys(src):
        v = src[k]
        if not present(v):
            continue
        p = f"{where}.{k}" if where else k
        h = _lookup(handlers, k)
        if js_truthy(h):
            _call_extra(h, v, out, p)
            continue
        f = _lookup(fields, k)
        if not js_truthy(f):
            _unmappable(bad, p)
            continue
        out[f[0]] = f[1](v, p)
    return out


# Phase 1 value kind. An experiential app has no time value; it is sent as valueKind EXPERIENTIAL so
# the API can value it at the typical public price for its app type when nothing else prices it.
# productivity is the API default, so it is not sent.
_VALUE_KINDS = ["productivity", "experiential"]


def _check_value_kind(inp: Dict[str, Any], bad: List[str]) -> None:
    kind = _get(inp, "value_kind")
    if not present(kind):
        return
    if not any(_strict_eq(kind, k) for k in _VALUE_KINDS):
        bad.append(f"value_kind: must be {' or '.join(_VALUE_KINDS)}")
        return
    if kind != "experiential":
        return
    actions = inp["actions"] if isinstance(_get(inp, "actions"), list) else []
    sent = [k for k in ["hourly_rate", "value_share"] if present(_get(inp, k))]
    for i, a in enumerate(actions):
        for k in ["minutes_saved", "money_saved", "prv"]:
            if present(_get(a, k) if is_obj(a) else UNDEF):
                sent.append(f"actions[{i}].{k}")
    if sent:
        bad.append(
            f"value_kind experiential: remove {', '.join(sent)} (an experiential app has no time "
            "or money value)"
        )


# A per-use price has no Free, Max or Annual plan, and a Free plan makes a flat price tiered, so
# asking for one together with that preference is a contradiction only the developer can resolve.
# The grouped API rejects it too. The flat API keeps one of the two: with a per-use preference, or
# with FLAT and a value estimate, it drops the plan; with FLAT and no value estimate, it drops FLAT.
# A credit pack goes with per-use; Max and Annual go with FLAT; a Free plan goes with TIERED.
_PLANS_A_PREFERENCE_CANNOT_HAVE: Dict[str, List[str]] = {
    "PER_USE": ["free_tier", "max_tier", "annual_opt_in"],
    "PER_USE_SPLIT": ["free_tier", "max_tier", "annual_opt_in"],
    "FLAT": ["free_tier"],
}


def _check_plan_inclusions(inp: Dict[str, Any], bad: List[str]) -> None:
    pref = _get(inp, "pricing_model_pref")
    found = _lookup(_PLANS_A_PREFERENCE_CANNOT_HAVE, pref)
    plans = _array_method(
        found if js_truthy(found) else [], "(PLANS_A_PREFERENCE_CANNOT_HAVE[pref] || []).filter"
    )
    asked = [k for k in plans if _inclusion(_get(inp, k)) == "INCLUDE"]
    if not asked:
        return
    if pref == "FLAT":
        price, has = "a flat price", "a Free plan makes a flat price tiered (TIERED asks for one)"
    else:
        price, has = "per-use", "a per-use price has no Free, Max or Annual plan"
    bad.append(
        f"pricing_model_pref {js_str(pref)}: {has}; ask the developer whether they want {price} or "
        f"{', '.join(asked)}, and drop the other"
    )


# Plan choices the API labels "Your answer" whenever they are sent (free_tier, max_tier,
# annual_opt_in, pricing_model_pref). Left null, the engine decides and labels the row as its rule.
PLAN_CHOICES = ["free_tier", "max_tier", "annual_opt_in", "pricing_model_pref"]
SOURCE_VALUES = ["developer", "agent"]


def _check_plan_choice_sources(inp: Dict[str, Any], bad: List[str]) -> None:
    """A plan choice is sent only when `sources` says the developer made it, because the API prints
    every plan choice it receives as the developer's answer. pricing_model_pref FLAT with
    pricing_model_pref_confirmed false is the agent's access-app proposal (Phase 3 1.1), which the
    agent says is its own, so it is sent without a source. An inputs.json with no sources at all was
    written before sources existed: its plan choices are sent as before (as the developer's)."""
    src = _get(inp, "sources")
    if not present(src):
        return
    if not is_obj(src):
        bad.append(
            'sources must be an object of field -> "developer" or "agent", e.g. '
            '{"free_tier": "developer"}'
        )
        return
    src = src if is_obj(src) else {}
    for k in js_keys(src):
        if src[k] not in SOURCE_VALUES:
            bad.append(f'sources.{k}: {js_str(src[k])} is not "developer" or "agent"')
    for k in PLAN_CHOICES:
        if not present(_get(inp, k)) or _get(src, k) == "developer":
            continue
        if (
            k == "pricing_model_pref"
            and _get(inp, "pricing_model_pref") == "FLAT"
            and _get(inp, "pricing_model_pref_confirmed") is False
        ):
            continue
        bad.append(
            f"{k}: the recommendation labels it as the developer's answer, but sources.{k} is not "
            f'"developer"; set {k}: null unless the developer chose it, then set sources.{k}: '
            '"developer" (Phase 3 section 1.1)'
        )


def _check_cost_source(inp: Dict[str, Any], bad: List[str]) -> None:
    """cost_source "none" means the developer declined the cost check: the block then states that
    cost was not checked and does not offer the check again. A first run sends "estimate" (Phase 3
    1.1) so the block offers Check costs."""
    if _get(inp, "cost_source") == "none" and not js_truthy(_get(inp, "cost_check_declined")):
        bad.append(
            'cost_source: "none" is only for a developer who declined the cost check (set '
            'cost_check_declined: true); before the cost check send "estimate" with cost_complete: '
            "false, so the recommendation offers Check costs (Phase 3 section 1.1)"
        )


def _check_distinct_units(inp: Dict[str, Any], bad: List[str]) -> None:
    """Two actions with the same unit read the same in the plans table ("150 queries, 40 queries"),
    so the developer and their customers cannot tell which allowance is which. The unit names what
    one use of that action is; give each action its own (Phase 1 section 3)."""
    seen: Dict[str, int] = {}
    for i, a in enumerate(inp["actions"] if isinstance(_get(inp, "actions"), list) else []):
        if not is_obj(a) or not isinstance(_get(a, "unit"), str):
            continue
        key = js_trim(a["unit"]).lower()
        if key in seen:
            bad.append(
                f'actions[{i}].unit: "{a["unit"]}" is also the unit of actions[{seen[key]}]; give '
                "each "
                'action its own unit, naming what one use of it is (for example "chat reply" and '
                '"web '
                'search" instead of "query" twice), so the plans can tell the allowances apart '
                "(Phase 1 section 3)"
            )
        else:
            seen[key] = i


def _unmappable(bad: List[str], p: str, why: Optional[str] = None) -> None:
    generic = re.sub(r"\[[0-9]+\]", "[]", p)
    replaced = _lookup(_REPLACED, generic)
    if why:
        reason = why
    elif js_truthy(replaced):
        reason = js_str(replaced)
    else:
        reason = "no GetPlanRecommendation member"
    bad.append(f"{p}: {reason}")


def _list(
    fields: Dict[str, _Field], bad: List[str], extra: Callable[[int], Dict[str, _Handler]]
) -> Callable[[Any, str], Any]:
    def convert(v: Any, p: str) -> Any:
        if not isinstance(v, list):
            return v
        return [_map_struct(x, f"{p}[{i}]", fields, bad, extra(i)) for i, x in enumerate(v)]

    return convert


def _copy_map(v: Any, _p: str = "") -> Any:
    return dict(v) if is_obj(v) else v


def _flatten(
    obj: Dict[str, Any], prefix: str = "", out: Optional[List[Tuple[str, Any]]] = None
) -> List[Tuple[str, Any]]:
    out = [] if out is None else out
    for k in js_keys(obj):
        v = obj[k]
        p = f"{prefix}.{k}" if prefix else k
        if is_obj(v):
            _flatten(v, p, out)
        else:
            out.append((p, v))
    return out


def _plan_prices(pp: Any, field: str = "plan_prices") -> List[Dict[str, Any]]:
    """inputs.json plan_prices / kept_prices -> planPrices: plan name (or plan code) -> price; `Pay
    as you go` takes one rate for every charged action, or {action name: rate} for one action's rate
    (sent with its actionName; the other actions keep their recommended rates). Prices are checked
    by the API (whole cents, at least $0.01, a plan the recommendation has); this only maps the
    names. `field` names the inputs.json member in errors."""
    if not is_obj(pp):
        raise MappingError(
            f'{field} must be an object of plan name -> USD price, e.g. {{"Pro": 7.99}} or '
            '{"Pay as you go": {"headshot_set": 29}}'
        )
    by_code = {PLAN_CODES[n]: n for n in WHATIF_PLANS}
    out: List[Dict[str, Any]] = []
    for name in js_keys(pp):
        price = pp[name]
        if name in WHATIF_PLANS:
            code: Optional[str] = PLAN_CODES[name]
        elif js_truthy(_lookup(by_code, name)):
            code = name
        else:
            code = None
        if not code:
            raise MappingError(
                f"{field}: unknown plan '{name}'; use one of {', '.join(WHATIF_PLANS)}"
            )
        if code == "pay_as_you_go" and is_obj(price):
            rates = js_keys(price)
            if len(rates) != 1:
                raise MappingError(
                    f"{field}['{name}'] takes one action's rate, e.g. {{\"headshot_set\": 29}}; "
                    "set one rate per call"
                )
            out.append(
                {"planCode": code, "actionName": rates[0], "price": usd_price(price[rates[0]])}
            )
            continue
        out.append({"planCode": code, "price": usd_price(price)})
    return out


# Request members that only say where an input came from, or carry a note. GetPlanRecommendation
# takes them in one optional `context` member (RequestContext): they change no price, plan, verdict
# or confidence label, only how the rendered summary and details label and word the inputs.
CONTEXT_MEMBERS = [
    "nonAwsCostsConfirmed",
    "nonAwsCostsNote",
    "minutesSavedBasis",
    "expectedUsersBasis",
    "valueShareBasis",
    "publishedPrice",
]


def _move_to_context(req: Dict[str, Any]) -> None:
    ctx: Dict[str, Any] = {}
    for m in CONTEXT_MEMBERS:
        if m in req:
            ctx[m] = req.pop(m)
    usage: Dict[str, Any] = {}
    acts = req["actions"] if isinstance(_get(req, "actions"), list) else []
    for a in acts:
        if not is_obj(a) or "usageSource" not in a:
            continue
        # Key by the name the action will carry: a single unnamed action is "usage" to the API.
        # Several unnamed actions are rejected on actions[].name, so their usage source is not
        # keyed.
        name = a["name"] if present(_get(a, "name")) else ("usage" if len(acts) == 1 else None)
        if name is not None:
            _set(usage, name, a["usageSource"])
        del a["usageSource"]
    if js_keys(usage):
        ctx["usageSources"] = usage
    who: Dict[str, Any] = {}
    for t in req["customerSegments"] if isinstance(_get(req, "customerSegments"), list) else []:
        if is_obj(t) and "description" in t:
            _set(who, _get(t, "name"), t["description"])
            del t["description"]
    if js_keys(who):
        ctx["customerTypeDescriptions"] = who
    if js_keys(ctx):
        req["context"] = ctx


def _map_inputs(
    inp: Any, plan_prices_override: Any = UNDEF, kept_prices_override: Any = UNDEF
) -> Tuple[Dict[str, Any], List[str]]:
    """inputs.json (engine input, Phase 3 §1.1) -> the flat request mapping (contractVersion 1
    member names) plus every field the API cannot carry. build_bodies turns it into the body
    recommend.py sends."""
    if not is_obj(inp):
        raise MappingError("inputs.json must be a JSON object")
    bad: List[str] = []

    def none(_i: int) -> Dict[str, _Handler]:
        return {}

    action: Dict[str, _Field] = {
        "name": ("name", _same),
        "unit": ("unit", _same),
        "unit_cost": ("unitCost", _same),
        "typical_usage": ("typicalMonthlyUsage", _same),
        "usage_source": ("usageSource", _upper),
        "minutes_saved": ("minutesSaved", _same),
        "prv": ("valuePerUse", _same),
        "money_saved": ("moneySaved", _same),
    }

    def action_extra(_i: int) -> Dict[str, _Handler]:
        return _local_only("actions[]")

    segment: Dict[str, _Field] = {
        "name": ("name", _same),
        "who": ("description", _same),
        "share": ("share", _same),
        "usage_multiplier": ("usageMultiplier", _same),
        "value_per_use_multiplier": ("valuePerUseMultiplier", _same),
        "usage_spread": ("usageSpread", _upper),
        "feature_weights": ("featureWeights", _copy_map),
    }
    outside: Dict[str, _Field] = {
        "name": ("name", _same),
        "effort_hrs": ("effortHours", _same),
        "monthly_cost": ("monthlyCost", _same),
        "quality": ("quality", _same),
        "features": ("features", _copy_map),
    }

    # The API carries only what customers do without a product, so mechanism "diy" is implied and
    # dropped.
    def mechanism(v: Any, _out: Dict[str, Any], p: str) -> None:
        if v != "diy":
            _unmappable(
                bad,
                p,
                'outside_options hold only what customers do by hand (mechanism "diy"); '
                "competing products go in comparables",
            )

    def outside_extra(_i: int) -> Dict[str, _Handler]:
        return {"mechanism": mechanism}

    comparable: Dict[str, _Field] = {
        "name": ("name", _same),
        "url": ("url", _same),
        "mechanism": ("mechanism", _upper),
        "price": ("price", usd_price),
        "cap": ("cap", _same),
        "quality": ("quality", _same),
        "features": ("features", _copy_map),
        # In-choice comparables: the plan's allowance in this app's unit and the per-unit overage
        # past it.
        "included": ("includedUnits", _same),
        "overage": ("overageRate", _same),
    }
    features: Dict[str, _Field] = {"ours": ("ours", _copy_map), "weights": ("weights", _copy_map)}
    conversion: Dict[str, _Field] = {
        "paying_users": ("payingUsers", _same),
        "users": ("users", _same),
    }

    def comparable_extra(_i: int) -> Dict[str, _Handler]:
        return _local_only("comparables[]")

    top: Dict[str, _Field] = {
        "app": ("appName", _same),
        "segment": ("segment", _same),
        "app_type": ("appType", _upper),
        "actions": ("actions", _list(action, bad, action_extra)),
        "minutes_saved_basis": ("minutesSavedBasis", _same),
        "hourly_rate": ("hourlyRate", _same),
        "value_share": ("valueShare", _same),
        "value_share_basis": ("valueShareBasis", _same),
        "customer_segments": ("customerSegments", _list(segment, bad, none)),
        "features": ("features", lambda v, p: _map_struct(v, p, features, bad)),
        "outside_options": ("outsideOptions", _list(outside, bad, outside_extra)),
        "fixed_monthly_cost": ("fixedMonthlyCost", _same),
        "cost_source": ("costSource", _upper),
        "cost_complete": ("costComplete", _same),
        "non_aws_costs_note": ("nonAwsCostsNote", _same),
        "non_aws_costs_confirmed": ("nonAwsCostsConfirmed", _same),
        "expected_users": ("expectedUsers", _same),
        "expected_users_basis": ("expectedUsersBasis", _same),
        "margins": ("margins", _same),
        "comparables_opt_in": ("comparablesOptIn", _same),
        "comparables": ("comparables", _list(comparable, bad, comparable_extra)),
        "pricing_model_pref": ("pricingModelPreference", _same),
        "credit_pack": ("creditPacks", _inclusion),
        "max_tier": ("maxTier", _inclusion),
        "free_tier": ("freeTier", _inclusion),
        "annual_opt_in": ("annualPlans", _inclusion),
        "published_price": ("publishedPrice", usd_price),
        "measured_conversion": (
            "measuredConversion",
            lambda v, p: _map_struct(v, p, conversion, bad),
        ),
    }

    # A --kept-prices call keeps a price instead of evaluating the inputs' what-if prices (it
    # replaces them for that call). validated here so a bad name fails before anything is sent;
    # prices may name a plan by its new name
    names = plan_names(_get(inp, "plan_names"))
    if plan_prices_override is not UNDEF:
        pp_in = plan_prices_override
    elif kept_prices_override is not UNDEF:
        pp_in = UNDEF
    else:
        pp_in = _get(inp, "plan_prices")
    pp = to_engine_keys(pp_in, names)
    kp = to_engine_keys(
        kept_prices_override if kept_prices_override is not UNDEF else _get(inp, "kept_prices"),
        names,
    )

    def value_kind(v: Any, out: Dict[str, Any], _p: str) -> None:
        if v == "experiential":  # checked by _check_value_kind
            out["valueKind"] = "EXPERIENTIAL"

    def prior_overrides(po: Any, out: Dict[str, Any], _p: str) -> None:
        if not is_obj(po):
            raise MappingError("prior_overrides must be an object")
        overrides: List[Dict[str, Any]] = []
        for p, value in _flatten(po):
            name = _lookup(ASSUMPTION_PATHS, p)
            if p == _SEED_PATH:
                out["seed"] = value
            elif js_truthy(name):
                overrides.append({"name": name, "value": value})
            else:
                # An unknown path has no member on either request (to_grouped_request also refuses
                # the seed and VALUE_SPREAD).
                _unmappable(bad, f"prior_overrides.{p}", _GONE)
        if overrides:
            out["assumptionOverrides"] = overrides

    extra: Dict[str, _Handler] = dict(_local_only(""))
    extra.update(
        {
            "plan_prices": _drop,  # handled below (plan_prices_override may replace it)
            "kept_prices": _drop,  # handled below (kept_prices_override may replace it)
            "plan_names": _drop,  # skill-only: display names for the Phase 5 spec, never sent
            "value_kind": value_kind,
            "prior_overrides": prior_overrides,
        }
    )
    req: Dict[str, Any] = _map_struct(inp, "", top, bad, extra)
    if present(pp) and present(kp):
        raise MappingError(
            "plan_prices and kept_prices go in separate calls: run the what-if with plan_prices, "
            "then keep a price with kept_prices alone"
        )
    if present(kp):
        req["planPrices"] = _plan_prices(kp, "kept_prices")
    elif present(pp):
        req["planPrices"] = _plan_prices(pp)
    _check_text(inp, bad)
    _check_value_kind(inp, bad)
    _check_plan_inclusions(inp, bad)
    _check_plan_choice_sources(inp, bad)
    _check_cost_source(inp, bad)
    _check_distinct_units(inp, bad)
    _move_to_context(req)
    return req, bad


def build_bodies(
    inp: Any, plan_prices_override: Any = UNDEF, kept_prices_override: Any = UNDEF
) -> Dict[str, Any]:
    """The body for one call: {"grouped": the GetPlanRecommendationRequest that is sent}. Raises
    MappingError naming every field the request cannot carry, so nothing is sent unless it can.
    `details` only chooses what main() prints: the response always carries summary and details."""
    req, bad = _map_inputs(inp, plan_prices_override, kept_prices_override)
    grouped = to_grouped_request(req, bad)
    if bad:
        raise MappingError(
            "inputs.json has fields the recommendation API cannot carry or accept (nothing was "
            "sent):\n  " + "\n  ".join(bad)
        )
    return {"grouped": grouped}


def build_request(
    inp: Any, plan_prices_override: Any = UNDEF, kept_prices_override: Any = UNDEF
) -> Dict[str, Any]:
    """The request recommend.py sends."""
    grouped: Dict[str, Any] = build_bodies(inp, plan_prices_override, kept_prices_override)[
        "grouped"
    ]
    return grouped


# ---- Request shapes: the flat mapping (_map_inputs) and the grouped request that is sent ----
# The response is normalized to the flat layout before it is saved or read, so recommendation.json,
# plans.spec.json and every doc keep the flat names.

# Request members that move one to one between the flat and the grouped shape: group -> {grouped:
# flat}. appName, segment, appType, valueKind (when the flat body has it), actions (minutesSaved,
# moneySaved and valuePerUse as given), hourlyRate, valueShare, features and context are top level
# in both. What has no one-to-one place (outsideOptions[].effortHours, costComplete,
# nonAwsCostsConfirmed, the basis notes) is converted by to_grouped_request, and
# context.publishedPrice moves to planOptions.publishedPrice (REQUEST_MOVED); the
# CHECKOUT_DROP_OFF_* assumptionOverrides become the members of market.checkoutDropOff
# (CHECKOUT_DROP_OFF); seed and VALUE_SPREAD have no grouped member. alternatives.comparablesOptIn
# has the same place but another type: the flat Boolean becomes the grouped ComparablesOptIn enum
# (COMPARABLES_OPT_IN).
REQUEST_GROUPS: Dict[str, Dict[str, str]] = {
    "costs": {"source": "costSource", "fixedMonthlyCost": "fixedMonthlyCost", "margins": "margins"},
    "alternatives": {
        "comparablesOptIn": "comparablesOptIn",
        "comparables": "comparables",
        "outsideOptions": "outsideOptions",
    },
    "market": {
        "expectedUsers": "expectedUsers",
        "customerTypes": "customerSegments",
        "measuredConversion": "measuredConversion",
    },
    "planOptions": {
        "pricingModelPreference": "pricingModelPreference",
        "freeTierInclusion": "freeTier",
        "maxTierInclusion": "maxTier",
        "annualPlanInclusion": "annualPlans",
        "creditPackInclusion": "creditPacks",
        "planPrices": "planPrices",
    },
}
# Four planOptions request members have their own names on the grouped request (freeTierInclusion
# and so on; the response's freeTier and maxTier outcomes keep the flat names), and features.ours is
# features.appScores there. Flat members that sit in another group on the grouped request: grouped
# path -> flat path. publishedPrice is in planOptions on contractVersion 2 because it can set the
# price (no value basis and no comparables used).
REQUEST_MOVED: Dict[str, str] = {"planOptions.publishedPrice": "context.publishedPrice"}

# comparables_opt_in (the flat body's Boolean comparablesOptIn) -> the grouped
# alternatives.comparablesOptIn (ComparablesOptIn enum).
COMPARABLES_OPT_IN: Dict[str, str] = {"true": "OPTED_IN", "false": "OPTED_OUT"}

# costs.unknown's item when cost_complete is false. The non-AWS cost note is not used: it names
# costs already in the unit costs, and the API prints costs.unknown as not yet known.
UNKNOWN_COST_ITEM = "other costs not counted yet"
# The item when the cost check has not run (costSource ESTIMATE): the AWS rates are the estimate, not
# vendor costs, so the Costs row must not read as if the developer's "none" were unknown.
UNCHECKED_AWS_ITEM = "AWS rates (cost check not run yet)"
# An action's value bases (request member -> inputs.json field). Both request shapes carry all three
# as given.
_VALUE_BASES: Dict[str, str] = {
    "minutesSaved": "minutes_saved",
    "moneySaved": "money_saved",
    "valuePerUse": "prv",
}
_VALUE_BASIS_MAX = 256
_GONE = "the recommendation API no longer takes it (grouped request); remove it from inputs.json"


def _unknown_costs(f: Dict[str, Any], ctx: Dict[str, Any]) -> Any:
    """costs.unknown from costComplete / nonAwsCostsConfirmed: complete -> [] when confirmed, else
    left out (complete, unconfirmed); incomplete (false, or left out while costs are checked: the
    flat API reads a missing costComplete as false) -> one item: UNCHECKED_AWS_ITEM when costSource is
    ESTIMATE (the cost check has not run), else UNKNOWN_COST_ITEM. Left out when
    costComplete is not given and the cost check has not run (NONE): costs are not checked either
    way."""
    if _get(f, "costComplete") is True:
        return [] if _get(ctx, "nonAwsCostsConfirmed") is True else UNDEF
    acts = f["actions"] if isinstance(_get(f, "actions"), list) else []
    if present(_get(f, "costSource")):
        source: Optional[str] = js_str(f["costSource"]).upper()
    else:
        no_cost = all(not is_obj(a) or not present(_get(a, "unitCost")) for a in acts)
        source = "NONE" if no_cost else None
    if _get(f, "costComplete") is not False and source == "NONE":
        return UNDEF
    return [UNCHECKED_AWS_ITEM if source == "ESTIMATE" else UNKNOWN_COST_ITEM]


def _zero(v: Any) -> bool:
    return is_num(v) and v == 0


def to_grouped_request(f: Dict[str, Any], bad: Optional[List[str]] = None) -> Dict[str, Any]:
    """A flat request mapping (_map_inputs) -> the grouped request (comparablesOptIn as the
    ComparablesOptIn enum). Fields the grouped request cannot carry are added to `bad`. The grouped
    API applies its own defaults, so none is filled in here."""
    bad = [] if bad is None else bad
    g: Dict[str, Any] = {}
    # valueKind goes as is, right after appType, when the flat body has it: only EXPERIENTIAL, for
    # an experiential app (value_kind, checked by _check_value_kind). productivity is the API
    # default and is not sent on either body.
    for k in ["appName", "segment", "appType", "valueKind"]:
        if present(_get(f, k)):
            g[k] = f[k]
    ctx: Dict[str, Any] = f["context"] if is_obj(_get(f, "context")) else {}
    rate = _get(f, "hourlyRate")
    needs_rate = False
    rate_out_of_range = False
    actions = _get(f, "actions")
    if isinstance(actions, list):
        # per action: True / False, or None for a non-object entry (kept aligned with the index)
        with_value: List[Optional[bool]] = []
        g_actions: List[Any] = []
        for i, a in enumerate(actions):
            if not is_obj(a):
                with_value.append(None)
                g_actions.append(a)
                continue
            # Value bases go as given: minutes_saved (minutesSaved, with hourlyRate and valueShare
            # at the top level), money_saved (moneySaved) and prv (valuePerUse). At most one per
            # action, any pair (the API rejects two on one action on both contract versions).
            bases = [m for m in _VALUE_BASES if present(_get(a, m))]
            with_value.append(len(bases) > 0)
            if len(bases) > 1:
                which = "money_saved" if present(_get(a, "moneySaved")) else "prv"
                bad.append(
                    f"actions[{i}].{which}: give one value basis per action (minutes_saved, "
                    f"money_saved or prv), not {' and '.join(_VALUE_BASES[m] for m in bases)}"
                )
            g_actions.append(_clone(a))
        g["actions"] = g_actions
        # A value basis goes on every action or on none (the engine's rule on both contract
        # versions).
        if any(with_value):
            for i, w in enumerate(with_value):
                if w is False:
                    bad.append(
                        f"actions[{i}]: minutes_saved, money_saved or prv is required when another "
                        "action has a value (0 is allowed)"
                    )
    elif present(actions):
        g["actions"] = actions
    # hourlyRate as given, but only when an action has minutesSaved: it values time saved and
    # nothing else. valueShare as given only when an action's value (minutesSaved, moneySaved or
    # valuePerUse) is above 0, and then when an action has minutesSaved (0 counts) or an outside
    # option costs something: with no value above 0 the engine has no value estimate and counts an
    # outside option in full, and a monthlyCost of 0 weighs nothing at any share. The grouped API
    # rejects either one otherwise; the flat body keeps them as given. An absent valueShare gets the
    # engine's fallback share; a missing hourlyRate next to minutesSaved is the API's to name.
    time_saved = isinstance(actions, list) and any(
        is_obj(a) and present(_get(a, "minutesSaved")) for a in actions
    )
    valued = isinstance(actions, list) and any(
        is_obj(a)
        and any(
            present(_get(a, k)) and not _zero(a[k])
            for k in ["minutesSaved", "moneySaved", "valuePerUse"]
        )
        for a in actions
    )

    # An outside option's monthly cost on the grouped body, as converted below: its monthlyCost as
    # given, else hours by hand x hourly rate. It counts unless that cost is 0, as the API checks
    # it; a cost that cannot be worked out here is the API's (or this script's) to name, so it
    # counts.
    def sent_cost(o: Dict[str, Any]) -> Any:
        if present(_get(o, "monthlyCost")):
            return o["monthlyCost"]
        eh = _get(o, "effortHours")
        return eh * rate if is_num(eh) and is_num(rate) else UNDEF

    outside = _get(f, "outsideOptions")
    costed = isinstance(outside, list) and any(
        not is_obj(o) or not _zero(sent_cost(o)) for o in outside
    )
    if time_saved and present(rate):
        g["hourlyRate"] = rate
    if valued and (time_saved or costed) and present(_get(f, "valueShare")):
        g["valueShare"] = f["valueShare"]
    # features only when a comparable or an outside option is scored by features: nothing else reads
    # it, and the grouped API rejects it otherwise. The flat body keeps it as given.
    by_features = any(
        isinstance(lst, list) and any(is_obj(x) and present(_get(x, "features")) for x in lst)
        for lst in [_get(f, "comparables"), outside]
    )
    if present(_get(f, "features")) and by_features:
        gf = _clone(f["features"])
        # features.ours is features.appScores on the grouped request.
        if is_obj(gf) and present(_get(gf, "ours")):
            rest = {k: gf[k] for k in js_keys(gf) if k != "ours"}
            gf = {"appScores": gf["ours"], **rest}
        g["features"] = gf

    costs: Dict[str, Any] = {}
    if present(_get(f, "costSource")):
        costs["source"] = f["costSource"]
    unknown = _unknown_costs(f, ctx)
    if unknown is not UNDEF:
        costs["unknown"] = unknown
    if present(_get(f, "fixedMonthlyCost")):
        costs["fixedMonthlyCost"] = f["fixedMonthlyCost"]
    if present(_get(f, "margins")):
        costs["margins"] = _clone(f["margins"])

    alt: Dict[str, Any] = {}
    # True -> OPTED_IN, False -> OPTED_OUT. Anything else is refused here rather than passed
    # through: an "OPTED_IN" string would be taken by the grouped API while
    # comparables_table_problems, which reads comparables_opt_in is True, skipped the comparables
    # checks.
    opt_in = _get(f, "comparablesOptIn")
    if present(opt_in):
        if isinstance(opt_in, bool):
            alt["comparablesOptIn"] = COMPARABLES_OPT_IN[js_str(opt_in)]
        else:
            bad.append("comparables_opt_in: must be true or false, the developer's explicit answer")
    if present(_get(f, "comparables")):
        alt["comparables"] = _clone(f["comparables"])
    if isinstance(outside, list):
        # monthlyCost = hours by hand per month x hourly rate: the engine's diy surplus is
        # effort_hrs x rate x m per customer, so the grouped number gives the same result.
        g_outside: List[Any] = []
        for i, o in enumerate(outside):
            if not is_obj(o):
                g_outside.append(o)
                continue
            out: Dict[str, Any] = {}
            if "name" in o:
                out["name"] = o["name"]
            eh = _get(o, "effortHours")
            mc = _get(o, "monthlyCost")
            if present(eh) and present(mc):
                # Two prices for one route: the API takes only monthlyCost, so one would be lost.
                bad.append(f"outside_options[{i}]: give effort_hrs or monthly_cost, not both")
                eh = UNDEF
            elif present(mc) and not (is_num(mc) and mc >= 0):
                bad.append(
                    f"outside_options[{i}].monthly_cost: must be a number of dollars a month from 0"
                )
            if present(eh):
                if not is_num(eh):
                    bad.append(f"outside_options[{i}].effort_hrs: must be a number of hours")
                elif not is_num(rate):
                    needs_rate = True
                else:
                    # The flat API takes hourlyRate from 0.01 to 10000; the grouped body sends only
                    # the monthly cost, so the range is checked here (a rate of 0 would make doing
                    # it by hand free).
                    if not (rate >= 0.01 and rate <= 10000):
                        rate_out_of_range = True
                    out["monthlyCost"] = eh * rate
            for k in js_keys(o):
                if k not in ("name", "effortHours"):
                    out[k] = _clone(o[k])
            g_outside.append(out)
        alt["outsideOptions"] = g_outside
    elif present(outside):
        alt["outsideOptions"] = outside
    if needs_rate:
        bad.append(
            "hourly_rate: is required with outside_options (the monthly cost of doing it by hand "
            "is worked out from it); propose it (Phase 3 P-RATE)"
        )
    if rate_out_of_range:
        bad.append(
            "hourly_rate: must be a number from 0.01 to 10000 (the monthly cost of doing it by "
            "hand in outside_options is worked out from it); propose it (Phase 3 P-RATE)"
        )

    market: Dict[str, Any] = {}
    if present(_get(f, "expectedUsers")):
        market["expectedUsers"] = f["expectedUsers"]
    if present(_get(f, "customerSegments")):
        market["customerTypes"] = _clone(f["customerSegments"])
    # A customer type's featureWeights only when a comparable or an outside option is scored by
    # features: they weigh the features comparison, and the grouped API rejects them otherwise. With
    # features missing next to a scored alternative they stay: the API names the missing features,
    # and the weights then count. The flat body keeps them as given.
    if not by_features and isinstance(_get(market, "customerTypes"), list):
        for t in market["customerTypes"]:
            if is_obj(t):
                t.pop("featureWeights", None)
    # measured_conversion as given (market.measuredConversion, same members as the flat request).
    if present(_get(f, "measuredConversion")):
        market["measuredConversion"] = _clone(f["measuredConversion"])
    # prior_overrides friction.* -> market.checkoutDropOff: each override's value under its member.
    drop_off: Dict[str, Any] = {}
    overrides = f["assumptionOverrides"] if isinstance(_get(f, "assumptionOverrides"), list) else []
    for o in overrides:
        member = _lookup(CHECKOUT_DROP_OFF, _get(o, "name")) if is_obj(o) else UNDEF
        if is_obj(o) and js_truthy(member):
            _set(drop_off, member, _get(o, "value"))
    if drop_off:
        market["checkoutDropOff"] = drop_off

    plan: Dict[str, Any] = {}
    for grouped, flat_name in REQUEST_GROUPS["planOptions"].items():
        if present(_get(f, flat_name)):
            plan[grouped] = _clone(f[flat_name])
    # published_price: the developer's current or intended price (a Price), in planOptions on the
    # grouped request.
    if present(_get(ctx, "publishedPrice")):
        plan["publishedPrice"] = _clone(ctx["publishedPrice"])

    # prior_overrides: the grouped request has no seed and no value spread (the default seed and
    # spread apply).
    if present(_get(f, "seed")):
        bad.append(f"prior_overrides.{_SEED_PATH}: {_GONE}")
    path_of = {n: p for p, n in ASSUMPTION_PATHS.items()}
    for o in overrides:
        if not (is_obj(o) and js_truthy(_lookup(CHECKOUT_DROP_OFF, _get(o, "name")))):
            name = _prop(o, "name")
            path = _lookup(path_of, name)
            bad.append(f"prior_overrides.{js_str(path if js_truthy(path) else name)}: {_GONE}")

    c: Dict[str, Any] = {}
    if present(_get(ctx, "nonAwsCostsNote")):
        c["nonAwsCostsNote"] = ctx["nonAwsCostsNote"]
    # context.valueBasis: the developer's basis notes, minutes_saved_basis then value_share_basis.
    notes = [
        (m, k)
        for m, k in [
            ("minutesSavedBasis", "minutes_saved_basis"),
            ("valueShareBasis", "value_share_basis"),
        ]
        if isinstance(_get(ctx, m), str) and ctx[m]
    ]
    if notes:
        c["valueBasis"] = "; ".join(ctx[m] for m, _ in notes)
        # Each note alone is checked against its own limit (_check_text); only the two joined can
        # pass it here.
        if len(notes) > 1 and js_len(c["valueBasis"]) > _VALUE_BASIS_MAX:
            bad.append(
                f"{', '.join(k for _, k in notes)}: together they make the API's "
                "context.valueBasis "
                f"{js_len(c['valueBasis'])} characters; it takes 1-{_VALUE_BASIS_MAX}, so shorten "
                "them"
            )
    for k in ["expectedUsersBasis", "usageSources", "customerTypeDescriptions"]:
        if present(_get(ctx, k)):
            c[k] = _clone(ctx[k])
    # segment_confirmed / segment_hint are LOCAL_ONLY, so neither body carries them (the caller
    # states the segment).

    for k, v in [
        ("costs", costs),
        ("alternatives", alt),
        ("market", market),
        ("planOptions", plan),
        ("context", c),
    ]:
        if v:
            g[k] = v
    return g


# Response: group -> {grouped member: flat member}. Members not listed are top level in both shapes.
# The grouped response has no simulation group, analysis.sensitivity / betterPrices or
# maxTier.profitGain / upgradeShare, and carries one opaque top-level recommendationVersion (kept
# under its own name in recommendation.json, for support).
RESPONSE_GROUPS: Dict[str, Dict[str, str]] = {
    "costs": {
        "status": "costStatus",
        "coverStatus": "costCoverStatus",
        "coverPrices": "costCover",
        "breakEven": "breakEven",
        "impliedMargin": "impliedMargin",
    },
    "alternatives": {
        "comparablesUsed": "comparablesUsed",
        "comparablesDropped": "comparablesDropped",
    },
    "planOptions": {
        "preferenceOutcome": "preferenceOutcome",
        "freeTier": "freeTier",
        "maxTier": "maxTier",
        "evaluatedPlanPrices": "evaluatedPlanPrices",
    },
    "analysis": {
        "modelComparison": "modelComparison",
        "frictionAlternative": "frictionAlternative",
    },
}

# Grouped analysis.pricingModelCaveats -> the flat Booleans: each caveat -> its flat member, True
# when the list has it. The two Booleans are always set from the list, so recommendation.json keeps
# the flat members.
PRICING_MODEL_CAVEATS: Dict[str, str] = {
    "CLOSE_CALL": "closeCall",
    "CHECKOUT_DROP_OFF": "frictionSensitive",
}


def _caveats_to_flat(lst: Any, flat: Dict[str, Any]) -> None:
    """Sets closeCall / frictionSensitive on `flat` from a grouped pricingModelCaveats list. The
    list itself is kept under its own name only when it is not a list or has a caveat the flat
    layout has no member for, so nothing is dropped."""
    if not isinstance(lst, list):
        flat["pricingModelCaveats"] = lst
        return
    for caveat, m in PRICING_MODEL_CAVEATS.items():
        flat[m] = any(_strict_eq(c, caveat) for c in lst)
    if any(js_str(c) not in PRICING_MODEL_CAVEATS for c in lst):
        flat["pricingModelCaveats"] = lst


# Flat response member order (as a flat response returns them), so a normalized response reads like
# a flat one. The grouped-only recommendationVersion goes first, where the flat response has its
# engine and priors versions.
_FLAT_RESPONSE_ORDER = [
    "recommendationVersion",
    "engineVersion",
    "priorsVersion",
    "seed",
    "simulatedCustomers",
    "pricingModel",
    "preferenceOutcome",
    "verdict",
    "costStatus",
    "costCoverStatus",
    "confidence",
    "confidenceReason",
    "plans",
    "creditPacks",
    "basis",
    "closeCall",
    "frictionSensitive",
    "costCover",
    "modelComparison",
    "sensitivity",
    "betterPrices",
    "evaluatedPlanPrices",
    "populationDescription",
    "comparablesUsed",
    "comparablesDropped",
    "summary",
    "details",
    "recommendedPrice",
    "recommendedPriceRange",
    "unitPrices",
    "frictionAlternative",
    "impliedMargin",
    "breakEven",
    "freeTier",
    "maxTier",
]


def is_grouped_response(resp: Any) -> bool:
    """A grouped response has a top-level `costs` object; a flat one has none (its cost members are
    costStatus etc.)."""
    return is_obj(resp) and is_obj(_get(resp, "costs"))


def normalize_response(resp: Any) -> Any:
    """Either response shape -> the flat layout. A flat response is returned as is. A grouped
    response's group members move to their flat names (analysis.pricingModelCaveats becomes
    closeCall and frictionSensitive); a member the map does not know keeps its own name, so nothing
    is dropped."""
    if not is_grouped_response(resp):
        return resp
    flat: Dict[str, Any] = {}
    for k in js_keys(resp):
        v = resp[k]
        members = RESPONSE_GROUPS.get(k)
        if members is None and k in _PROTO_NAMES:
            members = {}  # an inherited member: its own members are not group members
        if members is not None and is_obj(v):
            for m in js_keys(v):
                mv = v[m]
                if k == "analysis" and m == "pricingModelCaveats":
                    _caveats_to_flat(mv, flat)
                else:
                    flat_name = _lookup(members, m)
                    _set(flat, flat_name if js_truthy(flat_name) else m, mv)
        else:
            _set(flat, k, v)
    ordered: Dict[str, Any] = {}
    for k in _FLAT_RESPONSE_ORDER:
        if k in flat:
            ordered[k] = flat[k]
    for k in js_keys(flat):
        if k not in ordered and k not in _PROTO_NAMES:
            ordered[k] = flat[k]
    return ordered


# market.checkoutDropOff.<member> -> its inputs.json path (prior_overrides.friction.*). The flat
# request carries the rate in its assumptionOverrides list, so there is no flat path to name for one
# rate. Anything else: None.
_DROP_OFF_INPUT: Dict[str, str] = {
    f"market.checkoutDropOff.{CHECKOUT_DROP_OFF[n]}": f"prior_overrides.{p}"
    for p, n in ASSUMPTION_PATHS.items()
    if n in CHECKOUT_DROP_OFF
}


def inputs_path(p: Any) -> Any:
    found = _lookup(_DROP_OFF_INPUT, js_str(p))
    return None if found is UNDEF else found


_FLAT_PATH = re.compile("^([A-Za-z]+)\\.([A-Za-z]+)(" + _DOT + "*)\\Z")


def flat_path(p: Any) -> str:
    """A request field path in either shape ("costs.source", "market.customerTypes[1].share",
    "costSource") -> its flat path, the one api-contracts.md maps to an inputs.json field. A flat
    path is returned unchanged."""
    s = js_str(p)
    m = _FLAT_PATH.match(s)
    if m and m.group(1) == "features" and m.group(2) == "appScores":
        return f"features.ours{m.group(3)}"  # grouped name, flat `ours`
    if not m:
        return s
    group = REQUEST_GROUPS.get(m.group(1))
    flat_name = _lookup(group, m.group(2)) if group is not None else UNDEF
    if not js_truthy(flat_name):
        flat_name = _lookup(REQUEST_MOVED, f"{m.group(1)}.{m.group(2)}")
    return js_str(flat_name) + m.group(3) if js_truthy(flat_name) else s


# ---- comparables working table (competitive-intelligence.md steps 6 and 9a) ----

# The step 6 checks that must be written in .monetize/comparables.json `checks` before comparables
# are sent.
COMPARABLES_CHECKS = [
    "equality",
    "self_scoring",
    "missing_strength",
    "substitute",
    "segment_weights",
    "usage",
]
_SENDABLE_CONFIDENCE = ["HIGH", "MEDIUM"]
# The billing_note values step 3b allows: the price billed month to month, an annual-only price
# divided by 12, or a per-unit rate. Anything else (an annual-billed figure when a monthly price
# exists) makes the competitor look cheaper.
_BILLING_NOTE_PREFIXES = ["monthly", "annual only", "pay per use"]
# Step 3b sends only a price a public source lists in US dollars. A note naming another currency or
# a conversion shows the price was converted at an exchange rate the vendor never published.
_NON_USD_NOTE = re.compile(
    "[€£¥₣₹]|\\b(?:EUR|GBP|CHF|JPY|CAD|AUD|NZD|INR|SEK|NOK|DKK|PLN|BRL|MXN)\\b|"
    "\\b(?:euros?|pounds? "
    "sterling|convert(?:ed|ing)?|conversion|exchange rate)\\b",
    _AI,
)

# A note that starts "monthly" but whose own words show the price is the annual plan's per-month
# figure: it states an annual amount equal to 12x the price ("$360 billed annually" with price 30),
# or the price itself "on annual billing" / "billed annually". Not flagged when the note also states
# that price as a per-month figure not tied to annual billing ("$30/mo", "$30 billed monthly"): then
# the annual amount is just 12x the monthly price, with no annual discount. An annual clause
# followed by a saving ("$30 a month, with annual billing you save 17%") describes a discount, not
# the price's billing. A bare "$30" beside "$360/yr" is refused: the same words describe an annual
# plan's rate, so the note must mark which.
_MONEY = r"\$\s?([\d,]+(?:\.\d+)?)"
_PER_MONTH = r"\s*(?:/\s*mo(?:nth)?\b|per\s+month|a\s+month)"
_ANNUAL_BINDING = (
    r"\s*,?\s*(?:billed\s+(?:annually|yearly)|(?:on|with|when|if)\s+(?:billed\s+)?(?:annual(?:ly)?"
    r"|yearly)(?:\s+(?:billing|plan|commitment|subscription))?)"
)
_ANNUAL_TOTAL = _js_re(
    _MONEY
    + r"\s*(?:/\s*(?:yr|year)\b|per\s+year|a\s+year|billed\s+(?:annually|yearly)|annually"
    + "|yearly)",
    _AI,
)
_PER_MONTH_ANNUAL = _js_re(
    _MONEY
    + f"(?:{_PER_MONTH})?"
    + _ANNUAL_BINDING
    + r"(?![^;()]{0,20}?\b(?:you|save|saves|saving)\b)",
    _AI,
)
_PER_MONTH_STATED = _js_re(
    _MONEY
    + f"(?:{_PER_MONTH}"
    + r"|\s*,?\s*(?:billed\s+)?(?:monthly|month[\s-]to[\s-]month|on\s+monthly\s+billing))",
    _AI,
)


def _matches_at(rx: "re.Pattern[str]", s: str) -> List[Tuple[int, float]]:
    out = []
    for m in rx.finditer(s):
        digits = m.group(1).replace(",", "")
        out.append((m.start(), float(digits) if digits else 0.0))
    return out


def _near(a: float, b: float) -> bool:
    return abs(a - b) <= max(0.5, 0.01 * b)


def annual_price_labelled_monthly(note: Any, price: Any) -> bool:
    if not isinstance(note, str) or not js_trim(note).lower().startswith("monthly"):
        return False
    if not is_num(price) or not (price > 0):
        return False
    units = _to_units(note)  # these patterns count UTF-16 code units, as JavaScript's do
    annual_per_month = _matches_at(_PER_MONTH_ANNUAL, units)
    annual_at = {at for at, _ in annual_per_month}
    # The price stated per month, and not as the annual plan's rate, is the monthly price.
    if any(
        at not in annual_at and _near(amount, price)
        for at, amount in _matches_at(_PER_MONTH_STATED, units)
    ):
        return False
    return any(_near(amount / 12, price) for _, amount in _matches_at(_ANNUAL_TOTAL, units)) or any(
        _near(amount, price) for _, amount in annual_per_month
    )


# Step 3b: a monthly paid_sub sent for an app used less than once a month must say the customer keeps
# the plan between sittings.
_KEPT_EVERY_MONTH = re.compile(r"\bkept every month\b", re.I)


def _every_action_occasional(inp: Any) -> bool:
    """Every action is used less than once a month (the engine's plans.occasional_use): a job done
    in one sitting a few times a year."""
    acts = _get(inp, "actions") if is_obj(inp) else UNDEF
    if not isinstance(acts, list) or not acts:
        return False
    return all(
        is_obj(a) and is_num(_get(a, "typical_usage")) and 0 < a["typical_usage"] < 1 for a in acts
    )


def _reference_usage(inp: Dict[str, Any], table: Dict[str, Any]) -> Any:
    """The usage a matching tier must cover (step 1): yardstick.reference_usage, else the typical
    usage of the action carrying the most value (minutes_saved x typical_usage), or the only action;
    with no value on any action (no minutes_saved, money_saved or prv: an experiential app), the
    most-used action, the unit the API converts competitors to. None when neither is known."""
    yardstick = _get(table, "yardstick")
    ref = _get(yardstick, "reference_usage") if is_obj(yardstick) else UNDEF
    if is_num(ref) and ref > 0:
        return ref
    acts = [
        a
        for a in (inp["actions"] if isinstance(_get(inp, "actions"), list) else [])
        if is_obj(a) and is_num(_get(a, "typical_usage"))
    ]
    if len(acts) == 1:
        return acts[0]["typical_usage"]
    scored = [a for a in acts if is_num(_get(a, "minutes_saved"))]
    if not scored:
        if acts and not any(
            present(_get(a, k)) for a in acts for k in ("minutes_saved", "money_saved", "prv")
        ):
            best = acts[0]
            for a in acts[1:]:
                if a["typical_usage"] > best["typical_usage"]:
                    best = a
            return best["typical_usage"]
        return None
    best = scored[0]
    for a in scored[1:]:
        if a["minutes_saved"] * a["typical_usage"] > best["minutes_saved"] * best["typical_usage"]:
            best = a
    return best["typical_usage"]


def _map_key(v: Any) -> Tuple[Any, ...]:
    """A Map key: primitives by value (SameValueZero), objects by identity."""
    if isinstance(v, str):
        return ("s", v)
    if isinstance(v, bool):
        return ("b", v)
    if is_num(v):
        return ("n", _num_float(v))
    if v is None:
        return ("null",)
    if v is UNDEF:
        return ("undefined",)
    return ("o", id(v))


def _sort_keys(o: Dict[str, Any]) -> Dict[str, Any]:
    return {k: o[k] for k in sorted(js_keys(o), key=_to_units)}


def comparables_table_problems(inp: Any, table: Any) -> List[str]:
    """Problems that stop comparables from being sent: the working table is missing, a step 6 check
    is not recorded, a sent comparable is not a HIGH or MEDIUM candidate, its listed price cannot be
    shown, its price is not one a public source lists in US dollars, its billing cadence is not
    monthly / annual only / pay per use, a subscription tier stops below the reference usage, or the
    weights sent differ from the ones the checks were run on. [] when nothing is wrong or no
    comparables are sent."""
    sent = (
        inp["comparables"]
        if is_obj(inp)
        and _get(inp, "comparables_opt_in") is True
        and isinstance(_get(inp, "comparables"), list)
        else []
    )
    if not sent:
        return []
    if not is_obj(table):
        return [
            ".monetize/comparables.json is missing: follow references/competitive-intelligence.md "
            "and write the working table (step 9a) before sending comparables"
        ]
    problems: List[str] = []
    checks = table["checks"] if is_obj(_get(table, "checks")) else {}
    for k in COMPARABLES_CHECKS:
        if not isinstance(_get(checks, k), str) or not js_trim(checks[k]):
            problems.append(f"checks.{k}: record the result of this step 6 check")
    by_name: Dict[Tuple[Any, ...], Any] = {}
    candidates = table["candidates"] if isinstance(_get(table, "candidates"), list) else []
    for cand in candidates:
        if is_obj(cand):
            by_name[_map_key(_get(cand, "name"))] = cand
    ref = _reference_usage(inp, table)
    occasional = _every_action_occasional(inp)
    for i, c in enumerate(sent):
        name = _get(c, "name") if is_obj(c) else UNDEF
        listed_problem = listed_pricing_problem(_get(c, "listed_pricing")) if is_obj(c) else None
        if listed_problem:
            problems.append(
                f"comparables[{i}] ({js_str(name)}): {listed_problem}; summarize the page's price, "
                "period and allowance (step 9b)"
            )
        cand = by_name.get(_map_key(name))
        if cand is None:
            problems.append(
                f"comparables[{i}] ({js_str(name)}): not a candidate in comparables.json"
            )
            continue
        confidence = _get(cand, "confidence")
        if not any(_strict_eq(confidence, s) for s in _SENDABLE_CONFIDENCE):
            shown = js_str(confidence) if present(confidence) else "missing"
            problems.append(
                f"comparables[{i}] ({js_str(name)}): confidence is {shown}; only HIGH or MEDIUM "
                "candidates are sent (step 7)"
            )
        currency = _get(cand, "currency")
        note = _get(cand, "billing_note")
        if currency != "USD":
            shown = js_str(currency) if present(currency) else "missing"
            problems.append(
                f"comparables[{i}] ({js_str(name)}): currency is {shown}; send only a price a "
                "public "
                "source lists in US dollars, never one converted from another currency (step 3b)"
            )
        elif isinstance(note, str) and _NON_USD_NOTE.search(note):
            problems.append(
                f'comparables[{i}] ({js_str(name)}): billing_note "{note}" shows a price in '
                "another "
                "currency or a conversion; send only a price a public source lists in US dollars "
                "(step 3b)"
            )
        if not isinstance(note, str) or not js_trim(note):
            problems.append(
                f"comparables[{i}] ({js_str(name)}): billing_note is missing; record whether the "
                "price is billed monthly (step 3b)"
            )
        elif not any(js_trim(note).lower().startswith(p) for p in _BILLING_NOTE_PREFIXES):
            problems.append(
                f'comparables[{i}] ({js_str(name)}): billing_note "{note}" must start with '
                '"monthly", '
                '"annual only, /12" or "pay per use"; send the price billed month to month when '
                "the page shows one (step 3b)"
            )
        else:
            price = _prop(c, "price")
            if annual_price_labelled_monthly(
                note, price if is_num(price) else _get(cand, "list_price")
            ):
                problems.append(
                    f'comparables[{i}] ({js_str(name)}): billing_note "{note}" says monthly, but '
                    "the "
                    "price sent is the per-month figure of the annual plan; send the price billed "
                    "month "
                    'to month and mark it ("$30/mo", "$30 billed monthly"), or write "annual '
                    'only, /12" '
                    "if the vendor sells no monthly billing (step 3b)"
                )
        # An app used less than once a month: a month-to-month plan is bought for the month of the
        # sitting and cancelled, but the API bills a paid_sub every month (12 bills for one sitting).
        # Step 3b sends it as per_request at its monthly price, unless the customer must keep it.
        mech_sent = _prop(c, "mechanism")
        if (
            occasional
            and js_str(mech_sent if present(mech_sent) else "").lower() == "paid_sub"
            and isinstance(note, str)
            and js_trim(note).lower().startswith("monthly")
            and not _KEPT_EVERY_MONTH.search(note)
        ):
            problems.append(
                f"comparables[{i}] ({js_str(name)}): every action is used less than once a month, "
                "so a customer buys this month-to-month plan only for the month of a sitting, but a "
                'paid_sub is billed every month; send it as mechanism "per_request" at its monthly '
                'price with billing_note "pay per use, one month of the plan per sitting", or write '
                '"monthly, kept every month" and why when the customer must keep it between sittings '
                "(step 3b)"
            )
        # A subscription whose allowance stops (no overage) below the usage this app's typical
        # customer needs is a tier that customer could not buy: it makes the competitor look
        # cheaper. Send the lowest tier that covers it.
        mech_value = _prop(c, "mechanism")
        mech = js_str(mech_value if present(mech_value) else "").lower()
        if ref is not None and mech == "paid_sub":
            included = _prop(c, "included")
            if is_num(included) and not present(_prop(c, "overage")) and included < ref:
                tier = _get(cand, "tier")
                problems.append(
                    f"comparables[{i}] ({js_str(name)}): the "
                    f"{js_str(tier) if present(tier) else 'chosen'} tier stops at "
                    f"{js_str(included)} a month with no overage, below the reference usage "
                    f"{js_str(ref)}; send the lowest tier whose allowance covers it (steps 3b, 4b)"
                )
    features = _get(inp, "features")
    sent_weights = _get(features, "weights") if is_obj(features) else UNDEF
    yardstick = _get(table, "yardstick")
    checked_weights = _get(yardstick, "weights") if is_obj(yardstick) else UNDEF
    # Both absent: no custom weights, nothing to compare. Exactly one present: the weights sent were
    # never the ones checked (or the checked ones are not sent), so the step 6 checks do not cover
    # what reaches the engine.
    if is_obj(sent_weights) != is_obj(checked_weights):
        problems.append(
            "features.weights are sent but comparables.json has no yardstick.weights; record the "
            "weights the step 6 checks ran on"
            if is_obj(sent_weights)
            else "comparables.json yardstick.weights are not sent as features.weights; send the "
            "weights the step 6 checks ran on"
        )
    elif is_obj(sent_weights) and js_stringify(_sort_keys(sent_weights)) != js_stringify(
        _sort_keys(checked_weights)
    ):
        problems.append(
            "features.weights differ from comparables.json yardstick.weights; re-run the step 6 "
            "checks on the weights you send"
        )
    return problems


# ---- --spec: response plans/creditPacks -> configure_plans.py spec, with the API's PlanDefinition
# field names (billingCycle MONTHLY | ANNUAL). The spec carries no upgrade / downgrade lists: the
# service orders plans by price and lets a buyer move between billing cycles. ----

# Response BillingCycle -> the PlanDefinition billingCycle configure_plans.py validates
# (references/api-contracts.md: MONTHLY | ANNUAL, the same words the recommendation uses).
_SPEC_BILLING: Dict[str, str] = {"MONTHLY": "MONTHLY", "ANNUAL": "ANNUAL"}


def kept_plan_code(kp: Any) -> Optional[str]:
    """The evaluatedPlanPrices item whose plans are the plans at the developer's kept prices: the
    Max price when Max is kept (it is evaluated with the kept Pro price, if any), else the Pro
    price, else the pay-as-you-go rate."""
    if not is_obj(kp):
        return None
    keys = js_keys(kp)

    def has(name: str) -> bool:
        return any(k == name or k == PLAN_CODES[name] for k in keys)

    if has("Max"):
        return PLAN_CODES["Max"]
    if has("Pro"):
        return PLAN_CODES["Pro"]
    if has("Pay as you go"):
        return PLAN_CODES["Pay as you go"]
    return None


def _find_evaluated(resp: Dict[str, Any], code: str) -> Any:
    items = _get(resp, "evaluatedPlanPrices")
    seq = _array_method(items if js_truthy(items) else [], "(resp.evaluatedPlanPrices || []).find")
    return next((x for x in seq if is_obj(x) and _strict_eq(_get(x, "planCode"), code)), UNDEF)


def spec_source(resp: Any, kp: Any = None) -> Any:
    """The plans the spec is built from: with kept prices, the plans the API rebuilt at them (one
    evaluatedPlanPrices item's plans and creditPacks), else the recommended plans. Either way the
    API built them; nothing here changes a price."""
    code = kept_plan_code(kp)
    if not code or not is_obj(resp):
        return resp
    e = _find_evaluated(resp, code)
    if js_truthy(e) and isinstance(_get(e, "plans"), list):
        packs = _get(e, "creditPacks")
        return {"plans": e["plans"], "creditPacks": packs if js_truthy(packs) else []}
    return resp


# A request that kept a price must get the plans rebuilt at it: without them the spec would be built
# at the recommended prices, not the developer's. Returns the error to stop on, or None.
KEPT_PLANS_MISSING = (
    "kept_prices were sent but the response has no plans at that price (this endpoint does not "
    "rebuild plans at a price yet), so the plans at your prices are not available; nothing saved. "
    "Remove kept_prices to set up the recommended plans, or use plan_prices to see what a price "
    "earns."
)


def kept_plans_problem(kp: Any, resp: Any) -> Optional[str]:
    return KEPT_PLANS_MISSING if kept_plan_code(kp) and spec_source(resp, kp) is resp else None


# One action's rate (planPrices with an actionName) needs an endpoint that takes it: one that does
# not, drops the actionName and evaluates the rate for every action, and its answer has no plans at
# the price. Returns the error to stop on, or None.
ACTION_RATE_UNSUPPORTED = (
    "one action's rate was sent but this endpoint does not evaluate a rate for one action yet (its "
    "answer has no plans at that price), so its result would be for one rate on every action; "
    "nothing saved. Use one rate for every action, or try again later."
)


def action_rate_problem(plan_prices_sent: Any, resp: Any) -> Optional[str]:
    sent = any(
        is_obj(x) and js_truthy(_get(x, "actionName"))
        for x in (plan_prices_sent if js_truthy(plan_prices_sent) else [])
    )
    if not sent or not is_obj(resp):
        return None
    e = _find_evaluated(resp, PLAN_CODES["Pay as you go"])
    return None if js_truthy(e) and isinstance(_get(e, "plans"), list) else ACTION_RATE_UNSUPPORTED


def _kept_of(inp: Any) -> Any:
    kp = _get(inp, "kept_prices") if is_obj(inp) else UNDEF
    return kp if is_obj(kp) and js_keys(kp) else None


def build_spec(resp: Any, names: Any = None, kp: Any = None) -> Dict[str, Any]:
    names = {} if names is None else names
    if not is_obj(resp) or not isinstance(_get(resp, "plans"), list):
        raise MappingError(
            "recommendation.json has no `plans` list (is it a GetPlanRecommendation response?)"
        )
    src = spec_source(resp, kp)
    src_plans: List[Any] = src["plans"]
    plans: List[Dict[str, Any]] = []
    for p in src_plans:
        included_quotas: Dict[str, Any] = {}
        quotas = _prop(p, "includedQuotas")
        for q in _iterable(quotas if js_truthy(quotas) else []):
            arm = {
                "includedQuantity": _prop(q, "includedQuantity"),
                "overagePolicy": _prop(q, "overagePolicy"),
            }
            if js_truthy(_prop(q, "overagePrice")):
                arm["overagePrice"] = _prop(q, "overagePrice")
            _set(included_quotas, _prop(q, "actionName"), {"flat": arm})
        cycle = _prop(p, "billingCycle")
        billing_cycle = _lookup(_SPEC_BILLING, cycle)
        if not js_truthy(billing_cycle):
            raise MappingError(
                f"plan '{js_str(_prop(p, 'planCode'))}': unknown billingCycle '{js_str(cycle)}'"
            )
        d: Dict[str, Any] = {
            "name": plan_display_name(_prop(p, "name"), names),
            "subscriptionPrice": _prop(p, "price"),
            "billingCycle": billing_cycle,
            "includedQuotas": included_quotas,
        }
        plans.append({"planId": _prop(p, "planCode"), "definition": d})
    # A one-time price's id is server-minted (references/api-contracts.md), so a pack carries only
    # its definition; Phase 5 §6a replaces metricCode with the created metric's id as metricId
    # before the call.
    packs = _get(src, "creditPacks")
    one_time = []
    for c in _array_method(packs if js_truthy(packs) else [], "(src.creditPacks || []).map"):
        one_time.append(
            {
                "definition": {
                    "name": _prop(c, "name"),
                    "price": _prop(c, "price"),
                    "metricCode": _prop(c, "actionName"),
                    "capacity": _prop(c, "quantity"),
                }
            }
        )
    return {"plans": plans, "oneTimePrices": one_time}


# ---- CLI ----

USAGE = (
    "Usage: recommend.py [INPUTS_JSON] [--plan-prices '{\"Pro\":7.99}'] [--kept-prices "
    "'{\"Pro\":9.99}'] [--details]\n"
    "       recommend.py --spec RECOMMENDATION_JSON [INPUTS_JSON]\n"
    "       recommend.py --show RECOMMENDATION_JSON [INPUTS_JSON] [--details]"
)
RETRY = "A retry is safe and returns the same answer for the same inputs. Never price by hand."
_RETRYABLE = re.compile("Throttling|InternalServer|ServiceUnavailable|Timeout", _AI)
# A 403 is never transient. AccessDeniedException: the developer's identity lacks the IAM action,
# which is account-scoped (no app exists yet), so Resource is "*". Any other 403: the credentials
# were rejected.
ACCESS_DENIED_HINT = (
    "Your AWS identity is not allowed to call GetPlanRecommendation. Add this statement to its IAM "
    "policy, then call again (a retry alone returns the same 403): "
    '{ "Effect": "Allow", "Action": "appmonetization:GetPlanRecommendation", "Resource": "*" }'
)
CREDENTIALS_REJECTED_HINT = (
    "The AWS credentials were rejected (for example expired or invalid). "
    "Refresh them (for an SSO profile, run `aws sso login`) and call again."
)

_LONE_SURROGATE = re.compile("[\ud800-\udfff]")


def _write(fd: int, s: str) -> None:
    """fs.writeSync(fd, s): UTF-8, a lone surrogate written as U+FFFD."""
    stream = sys.stdout if fd == 1 else sys.stderr
    text = _LONE_SURROGATE.sub("\ufffd", s)
    buffer = getattr(stream, "buffer", None)
    if buffer is None:  # a replaced stream with no byte buffer (e.g. a StringIO)
        stream.write(text)
        stream.flush()
        return
    stream.flush()
    buffer.write(text.encode("utf-8"))
    buffer.flush()


def _out(s: str) -> None:
    _write(1, s if s.endswith("\n") else s + "\n")


def _fail(code: int, msg: str) -> NoReturn:
    _write(2, f"recommend: {msg}\n")
    sys.exit(code)


def _message(e: BaseException) -> str:
    return str(e)


# libuv's messages for the errors a file read or write can meet, as Node prints them.
_UV_MESSAGES: Dict[str, str] = {
    "ENOENT": "no such file or directory",
    "EACCES": "permission denied",
    "EPERM": "operation not permitted",
    "ENOTDIR": "not a directory",
    "EISDIR": "illegal operation on a directory",
    "ELOOP": "too many symbolic links encountered",
    "ENAMETOOLONG": "name too long",
    "EMFILE": "too many open files",
    "ENFILE": "file table overflow",
    "EEXIST": "file already exists",
    "EROFS": "read-only file system",
    "ENOSPC": "no space left on device",
    "EIO": "i/o error",
    "ENXIO": "no such device or address",
    "EBUSY": "resource busy or locked",
}


def _node_error(e: OSError, syscall: str, path: str) -> str:
    """The message Node's fs gives for an OSError ("ENOENT: no such file or directory, open
    'x'")."""
    code = errno.errorcode.get(e.errno or 0, "EIO")
    text = _UV_MESSAGES.get(code, (e.strerror or "").lower())
    if code == "EISDIR" and syscall == "open-read":
        return f"{code}: {text}, read"
    return f"{code}: {text}, {'open' if syscall == 'open-read' else syscall} '{path}'"


def _read_json(file: str, what: str) -> Any:
    try:
        with open(file, "rb") as fh:
            data = fh.read()
    except OSError as e:
        _fail(2, f"cannot read {what} {file}: {_node_error(e, 'open-read', file)}")
    try:
        return js_json_parse(data.decode("utf-8", "replace"))
    except JsonSyntaxError as e:
        _fail(2, f"{what} {file} is not valid JSON: {e}")


def _path_join(*parts: str) -> str:
    """path.join: the parts joined with '/', then normalized as Node's path.posix.normalize does."""
    joined = "/".join(p for p in parts if p)
    if not joined:
        return "."
    is_abs = joined.startswith("/")
    trailing = joined.endswith("/")
    segs: List[str] = []
    for s in joined.split("/"):
        if s in ("", "."):
            continue
        if s == "..":
            if segs and segs[-1] != "..":
                segs.pop()
            elif not is_abs:
                segs.append("..")
        else:
            segs.append(s)
    out = "/".join(segs)
    if not out:
        return "/" if is_abs else ("./" if trailing else ".")
    if trailing:
        out += "/"
    return "/" + out if is_abs else out


def _write_file(path: str, text: str) -> None:
    try:
        with open(path, "wb") as fh:
            fh.write(_LONE_SURROGATE.sub("\ufffd", text).encode("utf-8"))
    except OSError as e:
        raise OSError(_node_error(e, "open", path)) from None


def error_lines(res: Any) -> List[str]:
    """A failed AWS CLI call (code, status, raw from aws_call): the CLI's own message, then what to
    do. The CLI prints the service error as "An error occurred (<Code>) when calling the
    GetPlanRecommendation operation: <message>". A status of None is a transport failure or an error
    the CLI did not name: retrying is safe, nothing is stored."""
    code = res.code
    status = res.status
    raw = res.raw
    lines = [
        js_trim(js_str(raw if js_truthy(raw) else "")) or "the AWS CLI call failed with no message"
    ]
    if code == "ParamValidation":
        lines.append(
            "The AWS CLI rejected the request before sending it: a member the API does not have, "
            "or a wrong type. Fix the named field in inputs.json and call again."
        )
    elif (
        status is None
        or status == 429
        or status >= 500
        or _RETRYABLE.search(js_str(code if js_truthy(code) else ""))
    ):
        lines.append(f"Retry the call. {RETRY}")
    elif status == 400:
        lines.append("Fix the named field in inputs.json and call again.")
    elif status == 403:
        lines.append(
            ACCESS_DENIED_HINT if code == "AccessDeniedException" else CREDENTIALS_REJECTED_HINT
        )
    return lines


def _print_error(res: Any) -> None:
    _write(2, "\n".join(error_lines(res)) + "\n")


def main(argv: List[str]) -> None:
    args = list(argv)

    def flag(name: str) -> bool:
        if name not in args:
            return False
        args.remove(name)
        return True

    def option(name: str) -> Any:
        if name not in args:
            return UNDEF
        i = args.index(name)
        if i + 1 >= len(args):
            _fail(2, f"{name} needs a value\n{USAGE}")
        value = args[i + 1]
        del args[i : i + 2]
        return value

    if flag("--spec"):
        if len(args) < 1 or len(args) > 2:
            _fail(2, USAGE)
        try:
            spec_inputs = _read_json(args[1], "inputs") if len(args) > 1 and args[1] else None
            names = plan_names(_prop(spec_inputs, "plan_names")) if js_truthy(spec_inputs) else {}
            rec = normalize_response(_read_json(args[0], "recommendation"))
            kept = to_engine_keys(_kept_of(spec_inputs), names)
            problem = kept_plans_problem(kept, rec)
            if problem:
                raise MappingError(problem)
            _out(js_stringify(build_spec(rec, names, kept), 2))
        except Exception as e:  # noqa: BLE001 - every error is reported as the message it carries
            _fail(2, _message(e))
        return

    details = flag("--details")
    if flag("--show"):
        # Reprint a saved recommendation in the developer's plan names (after a rename), with no API
        # call.
        if len(args) < 1 or len(args) > 2:
            _fail(2, USAGE)
        try:
            show_inputs = _read_json(args[1], "inputs") if len(args) > 1 and args[1] else None
            names = plan_names(_prop(show_inputs, "plan_names")) if js_truthy(show_inputs) else {}
            rec = normalize_response(_read_json(args[0], "recommendation"))
            raw = _prop(rec, "details" if details else "summary")
            if not isinstance(raw, str):
                raise MappingError(
                    f"recommendation has no {'details' if details else 'summary'} text"
                )
            _out(add_competitor_scores(present_text(raw, names, show_inputs), show_inputs))
        except Exception as e:  # noqa: BLE001 - every error is reported as the message it carries
            _fail(2, _message(e))
        return
    pp_arg = option("--plan-prices")
    kp_arg = option("--kept-prices")
    if len(args) > 1 or any(a.startswith("--") for a in args):
        _fail(2, USAGE)
    root = app_root()
    inp = _read_json(
        args[0] if args and args[0] else _path_join(root, ".monetize", "inputs.json"), "inputs"
    )
    plan_prices_override: Any = UNDEF
    if pp_arg is not UNDEF:
        try:
            plan_prices_override = js_json_parse(pp_arg)
        except JsonSyntaxError as e:
            _fail(2, f"--plan-prices is not valid JSON: {e}")
    kept_prices_override: Any = UNDEF
    if kp_arg is not UNDEF:
        try:
            kept_prices_override = js_json_parse(kp_arg)
        except JsonSyntaxError as e:
            _fail(2, f"--kept-prices is not valid JSON: {e}")
    try:
        bodies = build_bodies(inp, plan_prices_override, kept_prices_override)
    except Exception as e:  # noqa: BLE001 - every error is reported as the message it carries
        _fail(2, _message(e))

    table_file = _path_join(root, ".monetize", "comparables.json")
    # The working table matters only when comparables are sent; a leftover or broken file must not
    # block a run without them.
    sends_comparables = (
        is_obj(inp)
        and _get(inp, "comparables_opt_in") is True
        and isinstance(_get(inp, "comparables"), list)
        and len(inp["comparables"]) > 0
    )
    table = (
        _read_json(table_file, "comparables working table")
        if sends_comparables and os.path.exists(table_file)
        else None
    )
    table_problems = comparables_table_problems(inp, table)
    if table_problems:
        _fail(
            2,
            "comparables are not ready to send (nothing was sent):\n  "
            + "\n  ".join(table_problems),
        )
    last_file = _path_join(root, ".monetize", LAST_SCORES_FILE)
    last = _read_last_scores(last_file) if sends_comparables else None
    yardstick_problem = yardstick_change_problem(last, inp, table)
    if yardstick_problem:
        _fail(2, f"comparables are not ready to send (nothing was sent):\n  {yardstick_problem}")

    try:
        res = aws_call("GetPlanRecommendation", to_wire(bodies["grouped"]))
    except CliUnavailableError as e:
        _fail(4, f"{_message(e)} Nothing was sent.")
    except Exception as e:  # noqa: BLE001 - a failure to run the CLI is a transport error
        _fail(1, f"transport error: {_message(e)}\n{RETRY}")
    if not res.ok:
        if res.code == "NoCredentials":
            _fail(
                4,
                "no AWS credentials found by the AWS CLI. Configure them (for example `aws "
                "configure "
                "sso` or a profile) and run again; the recommendation call needs them from the "
                "recommendation step on. Nothing was sent.",
            )
        # Credentials that were found but rejected (expired, invalid, an expired SSO session): like
        # missing ones, only the developer can fix them, so exit 4, not the retryable 1. (A 403
        # AccessDeniedException is a missing permission, handled with its IAM statement below.) The
        # Recommendation API stores nothing either way.
        if res.status == 403 and res.code != "AccessDeniedException":
            _fail(4, "\n".join(error_lines(res)) + "\nNo recommendation was made.")
        _print_error(res)
        sys.exit(1)

    if not is_obj(res.parsed):
        _fail(1, f"response is not a JSON object; nothing saved\n{res.raw}")
    resp = normalize_response(res.parsed)
    # A 2xx body that parses but is not an object (for example `null`) has no recommendation to
    # read.
    if not is_obj(resp):
        _fail(1, "response is not a JSON object; nothing saved")
    names = plan_names(_get(inp, "plan_names"))  # already validated by build_bodies
    raw = _get(resp, "details" if details else "summary")
    if not isinstance(raw, str):
        _fail(1, f"response has no {'details' if details else 'summary'} text; nothing saved")
    # Printed in the developer's plan names (plan_names); recommendation.json keeps the API's text
    # as returned.
    snap = scores_snapshot(inp)
    if snap is not None:
        new_reason = (
            _get(_get(table, "yardstick"), "change_reason")
            if is_obj(table) and is_obj(_get(table, "yardstick"))
            else UNDEF
        )
        if _yardstick_diffs(last, snap) and isinstance(new_reason, str):
            snap["change_reason"] = js_trim(new_reason)
        elif is_obj(last) and isinstance(_get(last, "change_reason"), str):
            snap["change_reason"] = last["change_reason"]
    changes = score_changes(last, snap)
    if changes:
        before = _price_text(_read_saved_price(_path_join(root, ".monetize", "recommendation.json")))
        after = _price_text(_get(resp, "recommendedPrice"))
        if before and after and before != after:
            changes.insert(0, f"recommended price: {before} -> {after}")
    text = add_competitor_scores(present_text(raw, names, inp), inp, changes)
    kept = to_engine_keys(
        kept_prices_override if kept_prices_override is not UNDEF else _kept_of(inp), names
    )
    plan_options = _get(bodies["grouped"], "planOptions")
    plan_prices_sent = _get(plan_options, "planPrices") if is_obj(plan_options) else UNDEF
    kept_problem = kept_plans_problem(kept, resp) or action_rate_problem(plan_prices_sent, resp)
    if kept_problem:
        _fail(1, kept_problem)
    try:
        spec = build_spec(resp, names, kept)
    except Exception as e:  # noqa: BLE001 - every error is reported as the message it carries
        _fail(1, f"{_message(e)}; nothing saved")
    directory = _path_join(root, ".monetize")
    try:
        os.makedirs(directory, exist_ok=True)
    except OSError as e:
        raise OSError(_node_error(e, "mkdir", directory)) from None
    _write_file(_path_join(directory, "recommendation.json"), js_stringify(resp, 2) + "\n")
    _write_file(_path_join(directory, "plans.spec.json"), js_stringify(spec, 2) + "\n")
    last_path = _path_join(directory, LAST_SCORES_FILE)
    if snap is not None:
        _write_file(last_path, js_stringify(snap, 2) + "\n")
    elif os.path.exists(last_path):
        # A run without feature-scored comparables ends the yardstick: turning them on again later is a
        # fresh start, not a change to explain.
        try:
            os.remove(last_path)
        except OSError as e:
            raise OSError(_node_error(e, "unlink", last_path)) from None
    _out(text)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except Exception as err:  # noqa: BLE001 - any other failure exits 1 with its message
        _fail(1, _message(err) or "Error")
