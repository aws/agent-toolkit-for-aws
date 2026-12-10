#!/usr/bin/env python3
"""Shared, offline core of the model checks (features, latency, quality).

Validates and approves a test set, lists candidate models, plans the calls against a spend
ceiling, runs them through a client the caller supplies, grades the answers mechanically,
and writes one result format. This file makes no network call: a check supplies the client.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import math
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
CONTRACTS = SKILL_ROOT / "references" / "contracts"
VENDORED = SKILL_ROOT / "references" / "vendored" / "ai"
TEST_SET_SCHEMA = CONTRACTS / "check-test-set.schema.json"
RESULT_SCHEMA = CONTRACTS / "check-result.schema.json"

spec = importlib.util.spec_from_file_location("bma_checks_design", HERE / "design-ai.py")
design_ai = importlib.util.module_from_spec(spec)
spec.loader.exec_module(design_ai)
validator = design_ai.validator
CRIS_PREFIX = design_ai.CRIS_PREFIX  # one list of inference-profile prefixes for the whole skill

GRADERS = ("exact", "contains", "regex", "json_valid", "json_fields", "tool_called", "none")
DEFAULT_REPEATS = 3
MAX_REPEATS = 20
DEFAULT_MAX_CASES_PER_WORKLOAD = 30
DEFAULT_CEILING_USD = 5.0
DEFAULT_MAX_OUTPUT_TOKENS = 1024  # sent to the client for a case that sets no limit, so the planned output size is a real limit
# The planned input size is one token per UTF-8 byte: a token is never shorter than one byte, so this holds for any
# language and any tokenizer. The allowance covers the tokens an API adds around each message.
MESSAGE_OVERHEAD_TOKENS = 16
# A request with tools makes Claude models add a tool-use system prompt of 286 to 804 tokens; the plan takes the largest.
# https://platform.claude.com/docs/en/agents-and-tools/tool-use/overview#pricing
TOOL_USE_OVERHEAD_TOKENS = 804
Z95 = 1.959964


class CheckInputError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


class CheckCallError(Exception):
    """A client raises this for a failed model call; kind is a short class such as throttled, access_denied, validation."""

    def __init__(self, kind: str, message: str) -> None:
        super().__init__(f"{kind}: {message}")
        self.kind, self.message = kind, message


# ----------------------------------------------------------------------------- test set
def _read_json(path: Path, code: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise CheckInputError(f"{code}_not_found", str(path))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise CheckInputError(f"{code}_unreadable", f"{path}: {exc}")


def cases_digest(cases: list) -> str:
    """SHA-256 of the cases in a canonical form, so an approval names exactly the cases that were shown."""
    return hashlib.sha256(json.dumps(cases, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")).hexdigest()


def _grader_problem(grader: dict) -> str | None:
    kind = grader["type"]
    if kind in ("exact", "contains", "regex"):
        if not isinstance(grader.get("value"), str) or not grader["value"]:
            return f"grader {kind} needs a non-empty string value"
        if kind == "regex":
            try:
                re.compile(grader["value"])
            except re.error as exc:
                return f"grader regex does not compile: {exc}"
    if kind == "json_fields" and not (isinstance(grader.get("fields"), dict) and grader["fields"]):
        return "grader json_fields needs a non-empty fields object"
    if kind == "tool_called" and not (isinstance(grader.get("tool"), str) and grader["tool"]):
        return "grader tool_called needs a tool name"
    extra = {"exact": {"value"}, "contains": {"value"}, "regex": {"value"}, "json_fields": {"fields"}, "tool_called": {"tool", "arguments"}}
    unused = sorted(set(grader) - {"type"} - extra.get(kind, set()))
    return f"grader {kind} does not use {', '.join(unused)}" if unused else None


def check_test_set(test_set: Any, max_cases_per_workload: int = DEFAULT_MAX_CASES_PER_WORKLOAD) -> dict:
    """Shape and meaning of a test set. Returns a summary; raises CheckInputError with the first problems."""
    schema = json.loads(TEST_SET_SCHEMA.read_text(encoding="utf-8"))
    errors = validator._schema_errors(schema, test_set, schema)
    if errors:
        raise CheckInputError("test_set_invalid", "; ".join(errors[:5]))
    seen: set[str] = set()
    per_workload: dict[str, int] = {}
    for case in test_set["cases"]:
        if case["id"] in seen:
            raise CheckInputError("test_set_duplicate_case", f"case id {case['id']!r} appears more than once")
        seen.add(case["id"])
        problem = _grader_problem(case["grader"])
        if problem:
            raise CheckInputError("test_set_bad_grader", f"case {case['id']}: {problem}")
        if case["request"]["messages"][-1]["role"] != "user":
            raise CheckInputError("test_set_bad_request", f"case {case['id']}: the last message must come from the user")
        per_workload[case["workload_id"]] = per_workload.get(case["workload_id"], 0) + 1
    over = sorted(w for w, n in per_workload.items() if n > max_cases_per_workload)
    if over:
        raise CheckInputError("test_set_too_large", f"more than {max_cases_per_workload} cases for {', '.join(over)}")
    digest = cases_digest(test_set["cases"])
    approval = test_set.get("approval")
    return {"cases": len(test_set["cases"]), "workloads": per_workload, "cases_sha256": digest,
            "scored_cases": sum(c["grader"]["type"] != "none" for c in test_set["cases"]),
            "side_by_side_cases": sum(c["grader"]["type"] == "none" for c in test_set["cases"]),
            "origins": {o: sum(c["origin"] == o for c in test_set["cases"]) for o in sorted({c["origin"] for c in test_set["cases"]})},
            "approved": approval is not None and approval["cases_sha256"] == digest,
            "approval_stale": approval is not None and approval["cases_sha256"] != digest}


def approve(test_set: dict, approved_by: str, now: datetime | None = None) -> dict:
    """Record that a person approved exactly these cases. The caller runs this only after the user says yes."""
    summary = check_test_set(test_set)
    if not approved_by.strip():
        raise CheckInputError("approval_needs_a_name", "say who approved the test set")
    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {**test_set, "approval": {"approved_by": approved_by.strip(), "approved_at": stamp, "cases_sha256": summary["cases_sha256"]}}


def require_approved(test_set: dict) -> dict:
    summary = check_test_set(test_set)
    if summary["approval_stale"]:
        raise CheckInputError("test_set_changed_after_approval", "the cases changed after they were approved; show them to the user and approve again")
    if not summary["approved"]:
        raise CheckInputError("test_set_not_approved", "no model is called until the user has approved the test set")
    return summary


# ----------------------------------------------------------------------------- candidates and prices
def base_id(model_id: str) -> str:
    return CRIS_PREFIX.sub("", model_id)


def _tables(text: str) -> list[list[dict[str, str]]]:
    tables, header, rows = [], None, []
    for line in text.splitlines() + [""]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if header is None:
                header = cells
            elif not set("".join(cells)) <= set("-: "):
                rows.append(dict(zip(header, cells)))
        elif header is not None:
            tables.append(rows)
            header, rows = None, []
    return tables


def excluded_models(lifecycle_text: str | None = None, cache_text: str | None = None) -> dict[str, str]:
    """Base model id -> why it is never a candidate: legacy or excluded in the lifecycle file, or restricted in the pricing cache."""
    lifecycle_text = (VENDORED / "ai-model-lifecycle.md").read_text(encoding="utf-8") if lifecycle_text is None else lifecycle_text
    cache_text = (VENDORED / "bedrock-pricing-cache.md").read_text(encoding="utf-8") if cache_text is None else cache_text
    out: dict[str, str] = {}
    for table in _tables(lifecycle_text):
        for row in table:
            status = row.get("Status", "").strip("*").lower()
            if "Model ID" in row and status.startswith(("legacy", "excluded")):
                for model_id in re.findall(r"`([^`]+)`", row["Model ID"]):
                    out[base_id(model_id)] = f"{status.split()[0]} in ai-model-lifecycle.md"
    for table in _tables(cache_text):
        for row in table:
            if row.get("Status", "").lower().startswith("restricted") and row.get("Model ID", "—") not in ("—", ""):
                out.setdefault(base_id(row["Model ID"].strip("`")), "restricted in bedrock-pricing-cache.md")
    return out


UNLISTED_MARGIN = 1.25  # for a spend cap only: above the largest gap between a model's listed inference options


def price_of(model_id: str, pricing: dict | None = None) -> dict | None:
    """USD per 1M input and output tokens for this id, for capping spend.

    `basis` is `listed` when the price file has a rate for this id's inference option. When it has rates for the model but not for
    this option, the highest listed rate times UNLISTED_MARGIN is used and `basis` is `upper_estimate`: good enough to cap spend,
    never a price to quote. None when the price file does not know the model at all.

    `long_context` is present when the price file bills a prompt above `threshold_tokens` at higher rates. Its rates follow the
    same rule: the listed rate for this inference option, else the highest listed long-context rate times UNLISTED_MARGIN.
    """
    pricing = json.loads((VENDORED / "bedrock-pricing.json").read_text(encoding="utf-8")) if pricing is None else pricing
    prefix = CRIS_PREFIX.match(model_id)
    key = prefix.group(1) if prefix else "bare"
    entry = pricing["models"].get(base_id(model_id)) or {}
    rates = _usable_rates(entry.get("rates"))
    if not rates:
        return None
    price = _rate_for(rates, key)
    price["basis"] = "listed" if key in rates else "upper_estimate"
    long_context = entry.get("long_context") if isinstance(entry.get("long_context"), dict) else {}
    threshold, long_rates = long_context.get("threshold_tokens"), _usable_rates(long_context.get("rates"))
    if isinstance(threshold, int) and not isinstance(threshold, bool) and threshold > 0 and long_rates:
        # Never below the short-context rate, whatever the file lists for this option.
        long_price = _rate_for(long_rates, key)
        price["long_context"] = {"threshold_tokens": threshold, "input": max(long_price["input"], price["input"]),
                                 "output": max(long_price["output"], price["output"])}
    return price


def _usable_rates(rates: Any) -> dict[str, dict]:
    return {k: r for k, r in (rates if isinstance(rates, dict) else {}).items()
            if isinstance(r, dict) and all(isinstance(r.get(x), (int, float)) and not isinstance(r.get(x), bool) for x in ("input", "output"))}


def _rate_for(rates: dict[str, dict], key: str) -> dict:
    if key in rates:
        return {"input": float(rates[key]["input"]), "output": float(rates[key]["output"])}
    return {"input": round(max(r["input"] for r in rates.values()) * UNLISTED_MARGIN, 6),
            "output": round(max(r["output"] for r in rates.values()) * UNLISTED_MARGIN, 6)}


def candidates(model_ids: list[str], excluded: dict[str, str] | None = None, pricing: dict | None = None) -> list[dict]:
    """Each requested model once, as usable or refused with the reason. A model the price file does not know is refused: its spend cannot be capped."""
    excluded = excluded_models() if excluded is None else excluded
    out, seen = [], set()
    for model_id in model_ids:
        if model_id in seen:
            continue
        seen.add(model_id)
        reason = excluded.get(base_id(model_id))
        price = price_of(model_id, pricing)
        if reason is None and price is None:
            reason = "no price in bedrock-pricing.json for this model, so the spend ceiling cannot be enforced"
        out.append({"model_id": model_id, "usable": reason is None, **({"refused_because": reason} if reason else {}),
                    **({"price_per_1m": price} if price else {})})
    return out


# ----------------------------------------------------------------------------- plan
def _input_tokens_upper(case: dict) -> int:
    """The most input tokens this request can be: one per UTF-8 byte, plus an allowance for each message and, when it has tools, for the tool-use system prompt."""
    request = case["request"]
    text = request.get("system", "") + "".join(m["content"] for m in request["messages"])
    text += json.dumps(request.get("tools", []), ensure_ascii=False) + json.dumps(request.get("response_format", {}), ensure_ascii=False)
    return len(text.encode("utf-8")) + MESSAGE_OVERHEAD_TOKENS * (len(request["messages"]) + 1) + (TOOL_USE_OVERHEAD_TOKENS if request.get("tools") else 0)


def _output_limit(case: dict) -> int:
    return case["request"].get("max_output_tokens", DEFAULT_MAX_OUTPUT_TOKENS)


def _request_for(case: dict) -> dict:
    """The request a client receives: the case's request with the output limit the plan was costed on."""
    return {**case["request"], "max_output_tokens": _output_limit(case)}


def _cost(price: dict, tokens_in: int, tokens_out: int) -> float:
    """USD for one call. A prompt above the model's long-context threshold is billed at the long-context rates."""
    long_context = price.get("long_context")
    rates = long_context if long_context and tokens_in > long_context["threshold_tokens"] else price
    return (tokens_in * rates["input"] + tokens_out * rates["output"]) / 1_000_000


def _call_cost_upper(case: dict, price: dict) -> float:
    """The most one call of this case can cost at this price (`price_of`'s shape)."""
    return _cost(price, _input_tokens_upper(case), _output_limit(case))


def _round_up(usd: float) -> float:
    """USD to 4 decimals, rounded up, so a planned figure is never below the cost it stands for."""
    return math.ceil(round(usd * 10_000, 6)) / 10_000
def plan(test_set: dict, cands: list[dict], repeats: int = DEFAULT_REPEATS, ceiling_usd: float = DEFAULT_CEILING_USD) -> dict:
    """What a run would do and the most it could cost, before any call. Says so when the ceiling would stop it early."""
    summary = require_approved(test_set)
    if not (isinstance(repeats, int) and not isinstance(repeats, bool) and 1 <= repeats <= MAX_REPEATS):
        raise CheckInputError("repeats_invalid", f"repeats must be a whole number from 1 to {MAX_REPEATS}")
    if not (isinstance(ceiling_usd, (int, float)) and not isinstance(ceiling_usd, bool) and ceiling_usd > 0):
        raise CheckInputError("ceiling_invalid", "the spend ceiling must be above zero")
    usable = [c for c in cands if c["usable"]]
    if not usable:
        raise CheckInputError("no_usable_candidate", "every candidate was refused: " + "; ".join(f"{c['model_id']}: {c['refused_because']}" for c in cands))
    per_model, exact = [], 0.0
    for c in usable:
        price = c["price_per_1m"]
        cost = sum(_call_cost_upper(case, price) for case in test_set["cases"]) * repeats
        exact += cost
        per_model.append({"model_id": c["model_id"], "calls": summary["cases"] * repeats, "price_basis": c["price_per_1m"]["basis"],
                          "upper_cost_usd": _round_up(cost)})
    total = _round_up(exact)  # shown rounded up, so the figure is never below the cost; the ceiling is judged on the exact cost, as run() does
    return {"ok": True, "cases": summary["cases"], "cases_sha256": summary["cases_sha256"], "repeats": repeats, "ceiling_usd": ceiling_usd,
            "calls": sum(m["calls"] for m in per_model), "upper_cost_usd": total, "within_ceiling": exact <= ceiling_usd,
            "candidates": per_model, "refused": [c for c in cands if not c["usable"]]}


# ----------------------------------------------------------------------------- grading
def _json_equal(got: Any, want: Any) -> bool:
    """Equality as JSON has it: true is not 1, null is only null, and 1 equals 1.0."""
    if isinstance(got, bool) or isinstance(want, bool):
        return isinstance(got, bool) and isinstance(want, bool) and got == want
    if isinstance(got, (int, float)) and isinstance(want, (int, float)):
        return got == want
    if isinstance(got, dict) and isinstance(want, dict):
        return got.keys() == want.keys() and all(_json_equal(got[k], want[k]) for k in want)
    if isinstance(got, list) and isinstance(want, list):
        return len(got) == len(want) and all(_json_equal(g, w) for g, w in zip(got, want))
    return type(got) is type(want) and got == want


def _has_fields(got: dict, want: dict) -> bool:
    """Every wanted key is present with an equal value. A missing key is not null."""
    return all(k in got and _json_equal(got[k], v) for k, v in want.items())


def grade(case: dict, output: dict) -> bool | None:
    """True or False for a scored case, None for a case that is only shown side by side."""
    grader, text = case["grader"], output.get("text") or ""
    kind = grader["type"]
    if kind == "none":
        return None
    if kind == "exact":
        return text.strip() == grader["value"].strip()
    if kind == "contains":
        return grader["value"] in text
    if kind == "regex":
        return re.search(grader["value"], text) is not None
    if kind == "tool_called":
        wanted = grader.get("arguments") or {}
        return any(isinstance(call, dict) and call.get("name") == grader["tool"] and isinstance(call.get("arguments"), dict)
                   and _has_fields(call["arguments"], wanted) for call in output.get("tool_calls") or [])
    try:
        parsed = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return False
    if kind == "json_valid":
        return True
    return isinstance(parsed, dict) and _has_fields(parsed, grader["fields"])


# ----------------------------------------------------------------------------- run
def _count(value: Any) -> int:
    return value if _is_count(value) else 0


def _is_count(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def refused_models(cands: list[dict]) -> list[dict]:
    """Each refused candidate with its reason, for a result file: a model left out of a run is named, not silently missing."""
    return [{"model_id": c["model_id"], "refused_because": c["refused_because"]} for c in cands if not c["usable"]]


def refused_notes(refused: list[dict]) -> list[str]:
    return [f"Not measured: {r['model_id']} was refused before any call: {r['refused_because']}." for r in refused]


def run(test_set: dict, cands: list[dict], client: Callable[[str, dict], dict], repeats: int = DEFAULT_REPEATS,
        ceiling_usd: float = DEFAULT_CEILING_USD) -> dict:
    """Call each usable candidate on each case `repeats` times through `client`, stopping before a round that could pass the ceiling.

    `client(model_id, request)` returns {text, tool_calls, input_tokens, output_tokens, latency_ms} or raises CheckCallError.
    `request` is the case's request with `max_output_tokens` always set (DEFAULT_MAX_OUTPUT_TOKENS when the case sets none); the
    client must send that limit to the model, because the plan is costed on it.

    A round is one case, one repeat, every usable candidate. The run stops at the first round whose highest possible cost does
    not fit under the ceiling, and lists that round and every later one in `not_run`. So every candidate is measured on the
    same cases and repeats, and no candidate uses up the budget before another starts.

    A failed call is a sample with an error: never a pass, never a wrong answer, never a crash. It is charged at the call's
    highest possible cost, and so is an answer whose token counts are missing or invalid (`usage_missing`).
    """
    planned = plan(test_set, cands, repeats, ceiling_usd)
    usable = [c for c in cands if c["usable"]]
    samples, not_run, spent, stopped = [], [], 0.0, False
    for repeat in range(1, repeats + 1):
        for case in test_set["cases"]:
            stopped = stopped or spent + sum(_call_cost_upper(case, c["price_per_1m"]) for c in usable) > ceiling_usd
            scored_case = case["grader"]["type"] != "none"
            for c in usable:
                if stopped:
                    not_run.append({"model_id": c["model_id"], "case_id": case["id"], "repeat": repeat, "reason": "spend ceiling reached"})
                    continue
                price, upper = c["price_per_1m"], _call_cost_upper(case, c["price_per_1m"])
                sample = {"model_id": c["model_id"], "case_id": case["id"], "repeat": repeat}
                try:
                    output = client(c["model_id"], _request_for(case))
                    if not isinstance(output, dict):
                        raise CheckCallError("bad_client_output", "the client did not return an object")
                    tokens_in, tokens_out = output.get("input_tokens"), output.get("output_tokens")
                    usage_missing = not (_is_count(tokens_in) and _is_count(tokens_out))
                    # Without usable counts the call cannot be priced, so it is charged the most it could cost.
                    cost = upper if usage_missing else _cost(price, tokens_in, tokens_out)
                    latency = output.get("latency_ms")
                    sample.update(passed=grade(case, output), text=output.get("text") or "", input_tokens=_count(tokens_in),
                                  output_tokens=_count(tokens_out), cost_usd=round(cost, 6),
                                  latency_ms=latency if isinstance(latency, (int, float)) and not isinstance(latency, bool) and latency >= 0 else None)
                    if usage_missing:
                        sample["usage_missing"] = True
                    spent += cost
                except Exception as exc:  # noqa: BLE001 - whatever a client raises is a failed call, never a crash mid-run
                    kind, message = (exc.kind, exc.message) if isinstance(exc, CheckCallError) else ("client_error", f"{type(exc).__name__}: {exc}")
                    # No answer came back, so there is nothing to grade: a throttled or denied call says nothing about quality.
                    sample.update(passed=None, scored_case=scored_case, error={"kind": kind, "message": message}, cost_usd=round(upper, 6))
                    spent += upper  # a failed call may still be billed; count the most it could cost
                samples.append(sample)
    return {"plan": planned, "model_ids": [c["model_id"] for c in usable], "refused": refused_models(cands), "samples": samples, "not_run": not_run, "spent_usd": round(spent, 6)}


# ----------------------------------------------------------------------------- statistics
def wilson(passes: int, n: int) -> tuple[float, float] | None:
    """95% Wilson score interval for a pass rate, or None with no scored sample."""
    if n <= 0:
        return None
    p = passes / n
    denom = 1 + Z95 ** 2 / n
    centre = (p + Z95 ** 2 / (2 * n)) / denom
    half = Z95 * math.sqrt(p * (1 - p) / n + Z95 ** 2 / (4 * n ** 2)) / denom
    return round(max(0.0, centre - half), 4), round(min(1.0, centre + half), 4)


def percentile(values: list[float], p: float) -> float | None:
    """Nearest-rank percentile, or None when there are too few samples for it to mean anything (fewer than 1 / (1 - p))."""
    if not 0 < p < 1:
        raise CheckInputError("percentile_invalid", "a percentile is a number between 0 and 1, for example 0.95")
    if not values or len(values) < math.ceil(round(1 / (1 - p), 6)):
        return None
    ordered = sorted(values)
    return ordered[max(1, math.ceil(p * len(ordered))) - 1]


def _possible_range(passes: int, answered: int, failed: int) -> tuple[float, float] | None:
    """The pass-rate interval, widened to what it could have been had the failed calls on scored cases been answered.

    Every failed call could have been a wrong answer or a right one, so the range runs from the lower bound with all of them
    wrong to the upper bound with all of them right. With no failed call it is the plain interval.
    """
    if answered + failed <= 0:
        return None
    lows = [wilson(passes, answered + failed)[0]] + ([wilson(passes, answered)[0]] if answered else [])
    highs = [wilson(passes + failed, answered + failed)[1]] + ([wilson(passes, answered)[1]] if answered else [])
    return min(lows), max(highs)


def summarize(samples: list[dict], latency_percentile: float = 0.95, model_ids: list[str] | None = None) -> list[dict]:
    """Per candidate: pass rate with its interval, latency, cost, failed calls. Then which candidates the data cannot tell apart.

    A failed call is not an answer: it is counted in `failed_calls` and left out of the pass rate. `model_ids` (run()'s
    `model_ids`) lists every candidate, so one with no sample still gets a target, as `not_measured`. A candidate with no
    answered scored sample has no pass rate. Two candidates are told apart only when their intervals stay apart whatever
    the failed calls on scored cases would have answered.
    """
    targets, ranges = [], {}
    for model_id in dict.fromkeys(list(model_ids or []) + [s["model_id"] for s in samples]):
        mine = [s for s in samples if s["model_id"] == model_id]
        answered = [s for s in mine if "error" not in s]
        scored = [s for s in answered if s["passed"] is not None]
        passes = sum(s["passed"] is True for s in scored)
        failed_scored = sum("error" in s and s.get("scored_case", s.get("passed") is not None) for s in mine)
        latencies = [s["latency_ms"] for s in answered if s.get("latency_ms") is not None]
        interval = wilson(passes, len(scored))
        by_case = {}
        for s in scored:
            entry = by_case.setdefault(s["case_id"], [0, 0])
            entry[0] += s["passed"] is True
            entry[1] += 1
        ranges[model_id] = _possible_range(passes, len(scored), failed_scored)
        targets.append({"model_id": model_id, "samples": len(mine), "scored_samples": len(scored), "passes": passes,
                        "pass_rate": round(passes / len(scored), 4) if scored else None, "pass_rate_interval_95": list(interval) if interval else None,
                        "unstable_cases": sorted(c for c, (p, n) in by_case.items() if 0 < p < n),
                        "failed_calls": sum("error" in s for s in mine), "failed_scored_calls": failed_scored,
                        "latency_ms": {"samples": len(latencies), "p50": percentile(latencies, 0.5), "p90": percentile(latencies, 0.9),
                                       f"p{round(latency_percentile * 100):d}": percentile(latencies, latency_percentile)},
                        "cost_usd": round(sum(s.get("cost_usd", 0.0) for s in mine), 6), "status": "measured" if scored or latencies else "not_measured"})
    for target in targets:
        mine = ranges[target["model_id"]]
        target["cannot_tell_apart_from"] = sorted(
            other["model_id"] for other in targets if other is not target and mine and ranges[other["model_id"]]
            and mine[0] <= ranges[other["model_id"]][1] and ranges[other["model_id"]][0] <= mine[1])
    return targets


# ----------------------------------------------------------------------------- result file
def build_result(check: str, status: str, inputs: dict, targets: list[dict], not_run: list[dict] | None = None, notes: list[str] | None = None,
                 now: datetime | None = None) -> dict:
    result = {"schema_version": "1.0", "check": check, "status": status,
              "generated_at": (now or datetime.now(timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ"),
              "inputs": inputs, "targets": targets, "not_run": not_run or [], "notes": notes or []}
    check_result(result)
    return result


def check_result(result: Any) -> dict:
    schema = json.loads(RESULT_SCHEMA.read_text(encoding="utf-8"))
    errors = validator._schema_errors(schema, result, schema)
    if errors:
        raise CheckInputError("result_invalid", "; ".join(errors[:5]))
    return {"ok": True, "check": result["check"], "status": result["status"], "targets": len(result["targets"])}


# ----------------------------------------------------------------------------- command line
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("validate", help="check a test set and print its summary")
    p.add_argument("test_set", type=Path)
    p = sub.add_parser("approve", help="record the user's approval of the cases as they are now")
    p.add_argument("test_set", type=Path)
    p.add_argument("--by", required=True, help="who approved, for example the user's name")
    p = sub.add_parser("plan", help="count the calls and the most they could cost, before any call")
    p.add_argument("test_set", type=Path)
    p.add_argument("--model", action="append", required=True, help="a Bedrock model id to test; repeat for each candidate")
    p.add_argument("--repeats", type=int, default=DEFAULT_REPEATS)
    p.add_argument("--ceiling-usd", type=float, default=DEFAULT_CEILING_USD)
    p = sub.add_parser("check-result", help="check a result file against the result format")
    p.add_argument("result", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.command == "check-result":
            out = check_result(_read_json(args.result, "result"))
        else:
            test_set = _read_json(args.test_set, "test_set")
            if args.command == "validate":
                out = {"ok": True, **check_test_set(test_set)}
            elif args.command == "approve":
                approved = approve(test_set, args.by)
                args.test_set.write_text(json.dumps(approved, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
                out = {"ok": True, "approval": approved["approval"]}
            else:
                out = plan(test_set, candidates(args.model), args.repeats, args.ceiling_usd)
    except CheckInputError as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1
    print(json.dumps(out, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
