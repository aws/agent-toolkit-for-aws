#!/usr/bin/env python3
"""Compare the measured peak traffic of each designed Bedrock model with the account's Bedrock quotas.

Reads aws-design-ai.json and the usage profiles in a run directory, plus a quota file the user
captured with a read-only AWS CLI call. Makes no network call and changes nothing in AWS.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


estimate = _load("bma_quota_estimate", "estimate-ai.py")
BURNDOWN_PATH = HERE.parent / "references" / "vendored" / "ai" / "bedrock-quota-burndown.json"
PROFILE_PREFIX = re.compile(r"^(us|eu|apac|global|us-gov|jp|au)\.")
VERSION_TAIL = re.compile(r"(-\d{8})?(-v\d+)?(:\d+)?$")
VENDOR_WORDS = {"anthropic", "amazon", "openai", "cohere", "meta", "mistral", "ai", "stability", "ai21", "labs", "deepseek", "writer", "twelvelabs",
                "luma", "google", "nvidia", "qwen", "minimax", "moonshot", "zai"}
SCOPES = {
    "global": ("global cross-region model inference", "Global cross-Region inference profile"),
    "geo": ("cross-region model inference", "cross-Region inference profile"),
    "in_region": ("on-demand model inference", "in-Region on-demand"),
}
DEFAULT_HEADROOM = 1.5
PER_MINUTE = ("peak_input_tokens_per_minute", "peak_output_tokens_per_minute", "peak_requests_per_minute")


class QuotaInputError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


SAME_WORD = {"embeddings": "embed", "embedding": "embed"}


def _tokens(text: str) -> list[str]:
    return [SAME_WORD.get(t, t) for t in re.split(r"[^a-z0-9]+", text.lower()) if t]


def model_tokens(aws_model_id: str) -> list[str]:
    """The model's name as tokens, without the profile prefix, the vendor, a date, or a default version suffix."""
    base = PROFILE_PREFIX.sub("", aws_model_id.lower())
    base = base.split(".", 1)[1] if "." in base and base.split(".", 1)[0] in VENDOR_WORDS else base
    tail = VERSION_TAIL.search(base)
    version = tail.group(2) if tail else None
    base = VERSION_TAIL.sub("", base)
    return _tokens(base) + ([version.lstrip("-")] if version and version != "-v1" else [])


def quota_model_tokens(quota_name: str) -> list[str] | None:
    """The model part of a per-minute quota name ('... for <vendor> <model>'), as tokens without vendor words."""
    if " for " not in quota_name:
        return None
    tokens = [t for t in _tokens(quota_name.split(" for ", 1)[1]) if t not in VENDOR_WORDS]
    return [t for t in tokens if t != "v1"]


def scope_of(row: dict) -> str:
    if str(row.get("migration_path", "")).startswith("mantle_"):
        return "mantle"
    prefix = PROFILE_PREFIX.match(row["aws_model_id"].lower())
    return "in_region" if prefix is None else "global" if prefix.group(1) == "global" else "geo"


def burndown(aws_model_id: str, table: dict) -> tuple[float | None, str]:
    """Output-token rate on bedrock-runtime and where it comes from: a listed model, the default for models the table does not list, or unknown."""
    base = PROFILE_PREFIX.sub("", aws_model_id.lower())
    exact = [m for m in table["models"] if base == m["id"] or re.fullmatch(re.escape(m["id"]) + r"(-\d{8})?(-v\d+)?(:\d+)?", base)]
    if exact:
        return max(exact, key=lambda m: len(m["id"]))["rate"], "listed"
    if not base.startswith("anthropic.claude"):
        return table["other_models"], "default"
    name = VERSION_TAIL.sub("", base.split(".", 1)[1])
    numbers = [int(n) for n in re.findall(r"(?<=-)(\d{1,2})(?=-|$)", name)]
    if not numbers:
        return table["unlisted_claude"], "unknown"
    version = (numbers[0], numbers[1] if len(numbers) > 1 else 0)
    for rule in table["claude_by_version"]:
        if "version" in rule and version == tuple(rule["version"]):
            return rule["rate"], "listed"
        if "up_to_version" in rule and version <= tuple(rule["up_to_version"]):
            return rule["rate"], "listed"
    return table["unlisted_claude"], "unknown"


def _number(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0 else None


def peak_demand(design_rows: list[dict], usage: list[dict]) -> dict[tuple[str, str], dict]:
    """Per (target model, scope): the summed on-demand peaks of the source models that move to it."""
    targets: dict[tuple[str, str], dict] = {}
    for row in design_rows:
        key = (row["aws_model_id"], scope_of(row))
        entry = targets.setdefault(key, {"source_models": [], "input_tpm": 0.0, "output_tpm": 0.0, "rpm": 0.0, "rpm_measured": False,
                                         "measured_models": [], "unmeasured_models": [], "peak_sources": set()})
        source = row["source_model_id"].lower()
        if source in entry["source_models"]:
            continue
        entry["source_models"].append(source)
        found = False
        for profile in usage:
            for u in profile["usage_by_model"]:
                peak = u.get("peak")
                if estimate._usage_model(u["model"]) != source or u.get("batch") is True or u.get("service_tier") in ("batch", "unknown"):
                    continue
                if not isinstance(peak, dict):
                    continue
                i, o = _number(peak.get(PER_MINUTE[0])), _number(peak.get(PER_MINUTE[1]))
                if i is None and o is None:
                    continue
                found = True
                entry["input_tpm"] += i or 0.0
                entry["output_tpm"] += o or 0.0
                r = _number(peak.get(PER_MINUTE[2]))
                if r is not None:
                    entry["rpm"] += r
                    entry["rpm_measured"] = True
                entry["peak_sources"].add(str(peak.get("peak_source", "unknown")))
        entry["measured_models" if found else "unmeasured_models"].append(source)
    return targets


def find_quotas(quotas: list[dict], aws_model_id: str, scope: str) -> dict:
    """The per-minute quotas whose name is this scope and exactly this model; never a partial name match."""
    want = sorted(model_tokens(aws_model_id))
    out: dict[str, Any] = {"near_misses": []}
    for q in quotas:
        name = str(q.get("QuotaName", ""))
        low = name.lower()
        if "per minute" not in low or " for " not in low:
            continue
        head = low.split(" for ", 1)[0]
        if scope == "mantle":
            kind = "input_tpm" if head == "[bedrock-mantle endpoint] input tokens per minute" else \
                "output_tpm" if head == "[bedrock-mantle endpoint] output tokens per minute" else None
        else:
            label = SCOPES[scope][0]
            kind = "tpm" if head == f"{label} tokens per minute" else "rpm" if head == f"{label} requests per minute" else None
        if kind is None:
            continue
        have = quota_model_tokens(name)
        if have is not None and sorted(have) == want:
            value = _number(q.get("Value"))
            if value is not None and kind not in out:
                out[kind] = {"name": name, "code": q.get("QuotaCode"), "value": value, "adjustable": bool(q.get("Adjustable"))}
        elif have is not None and set(want) <= set(have) | {"v1"} and len(out["near_misses"]) < 5:
            out["near_misses"].append(name)
    return out


def _line(kind: str, need: float, quota: dict | None, headroom: float) -> dict:
    wanted = math.ceil(need * headroom)
    if quota is None:
        return {"dimension": kind, "peak": round(need, 2), "with_headroom": wanted, "status": "quota_not_found"}
    status = "enough" if quota["value"] >= wanted else "increase_needed"
    line = {"dimension": kind, "peak": round(need, 2), "with_headroom": wanted, "quota": quota["value"], "quota_name": quota["name"],
            "quota_code": quota["code"], "adjustable": quota["adjustable"], "status": status}
    if status == "increase_needed":
        line["request"] = (f"Requesting {wanted:,} for \"{quota['name']}\" ({quota['code']}), now {quota['value']:,.0f}. Measured peak on the current "
                           f"provider is {need:,.0f} per minute; {wanted:,} includes {headroom}x headroom for growth and bursts."
                           if quota["adjustable"] else
                           f"\"{quota['name']}\" ({quota['code']}) is {quota['value']:,.0f} and is not adjustable; the measured peak with headroom is "
                           f"{wanted:,}. Use another inference profile or endpoint for this model, or contact AWS Support.")
    return line


def check(design: dict, usage: list[dict], quotas: list[dict] | None, headroom: float, table: dict) -> dict:
    rows = design["ai_architecture"]["bedrock_models"]
    results = []
    for (model, scope), demand in peak_demand(rows, usage).items():
        result: dict[str, Any] = {"aws_model_id": model, "endpoint": "bedrock-mantle" if scope == "mantle" else "bedrock-runtime",
                                  "quota_scope": "bedrock-mantle" if scope == "mantle" else SCOPES[scope][1],
                                  "source_models": demand["source_models"], "unmeasured_source_models": demand["unmeasured_models"],
                                  "peak_sources": sorted(demand["peak_sources"]), "lines": []}
        results.append(result)
        if not demand["measured_models"]:
            result.update(status="no_peak_measured", detail="No usage profile has a per-minute on-demand peak for these source models.")
            continue
        if quotas is None:
            result.update(status="quota_not_read", detail="No quota file was supplied, so the account's quota is unknown.")
            continue
        found = find_quotas(quotas, model, scope)
        if scope == "mantle":
            result["lines"] = [_line("input tokens per minute", demand["input_tpm"], found.get("input_tpm"), headroom),
                               _line("output tokens per minute", demand["output_tpm"], found.get("output_tpm"), headroom)]
        else:
            rate, basis = burndown(model, table)
            result.update(output_burndown=rate, output_burndown_basis=basis)
            if basis == "default":
                result["output_burndown_note"] = "This model is not in the vendored rate table, so the default rate is used. Confirm it on the model card."
            rates = [rate] if rate is not None else [table["other_models"], max(r["rate"] for r in table["claude_by_version"])]
            for r in rates:
                line = _line(f"tokens per minute (input + output x {r:g})", demand["input_tpm"] + demand["output_tpm"] * r, found.get("tpm"), headroom)
                result["lines"].append(line)
            if demand["rpm_measured"] and "rpm" in found:
                result["lines"].append(_line("requests per minute", demand["rpm"], found["rpm"], headroom))
        statuses = {line["status"] for line in result["lines"]}
        if "quota_not_found" in statuses:
            result.update(status="quota_not_found", near_misses=found["near_misses"],
                          detail="No quota name matches this model and scope exactly. Look the quota up by hand; nothing here says the quota is enough.")
        elif scope != "mantle" and result["output_burndown"] is None and len(statuses) > 1:
            result.update(status="burndown_unknown", detail="This model's output-token rate is not published in the vendored table, and the answer "
                          "differs between the lowest and highest rate. Read the model card for the rate.")
        else:
            result["status"] = "increase_needed" if "increase_needed" in statuses else "enough"
        if demand["unmeasured_models"] and result["status"] == "enough":
            result.update(status="partly_measured", detail="The measured source models fit, but others that move to this model have no measured peak.")
    order = ("increase_needed", "quota_not_found", "burndown_unknown", "quota_not_read", "partly_measured", "no_peak_measured", "enough")
    worst = min((r["status"] for r in results), key=order.index) if results else "no_peak_measured"
    return {"ok": True, "check": "quota", "headroom": headroom, "status": worst, "targets": results,
            "notes": ["Peaks of several source models are added together, which can overstate the need when they peak at different minutes.",
                      "A peak taken from hourly data is an hourly average per minute; the busiest minute can be higher.",
                      "max_tokens is reserved against the quota when a request starts, so a large max_tokens lowers real throughput.",
                      "A measured input peak can include cached input that Bedrock does not count against the quota, which overstates the need."]}


def _quotas(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise QuotaInputError("quotas_not_found", str(path))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError) as exc:
        raise QuotaInputError("quotas_unreadable", f"{path}: {exc}")
    rows = data.get("Quotas") if isinstance(data, dict) else data
    if not isinstance(rows, list) or not all(isinstance(q, dict) for q in rows):
        raise QuotaInputError("quotas_unreadable", f"{path} is not the output of `aws service-quotas list-service-quotas`")
    if not any("per minute" in str(q.get("QuotaName", "")).lower() for q in rows):
        raise QuotaInputError("quotas_empty", f"{path} has no per-minute Bedrock quota; an access error or the wrong service code produces this")
    return rows


def _mapped(pairs: list[str]) -> dict:
    """A design made of --map pairs: source=target, or source=mantle:target for the bedrock-mantle endpoint."""
    rows = []
    for pair in pairs:
        source, _, target = pair.partition("=")
        mantle = target.startswith("mantle:")
        target = target[len("mantle:"):] if mantle else target
        if not source.strip() or not target.strip():
            raise QuotaInputError("map_invalid", f"{pair!r} is not <source model>=<Bedrock model id>")
        rows.append({"source_model_id": source.strip(), "aws_model_id": target.strip(), "migration_path": "mantle_" if mantle else "runtime"})
    return {"ai_architecture": {"bedrock_models": rows}}


def run(run_dir: Path, quotas_path: Path | None, headroom: float, pairs: list[str] | None = None) -> dict:
    try:
        design = _mapped(pairs) if pairs else estimate._read_json(run_dir / "aws-design-ai.json", "design")
        rows = design.get("ai_architecture", {}).get("bedrock_models") if isinstance(design, dict) else None
        if not isinstance(rows, list) or not all(isinstance(r, dict) and isinstance(r.get("aws_model_id"), str)
                                                 and isinstance(r.get("source_model_id"), str) for r in rows):
            raise QuotaInputError("design_unreadable", "aws-design-ai.json has no ai_architecture.bedrock_models rows with model ids")
        usage = []
        for name in estimate.USAGE_FILES:
            if (run_dir / name).exists():
                profile = estimate._read_json(run_dir / name, "usage")
                if not estimate._usage_ok(profile):
                    raise QuotaInputError("usage_unreadable", f"{name} does not have metadata, summary and usage_by_model rows")
                usage.append(profile)
    except estimate.EstimateInputError as exc:
        raise QuotaInputError(str(exc).split(":", 1)[0], str(exc))
    if not headroom >= 1:
        raise QuotaInputError("headroom_invalid", "headroom must be 1 or more")
    table = json.loads(BURNDOWN_PATH.read_text(encoding="utf-8"))
    return check(design, usage, _quotas(quotas_path) if quotas_path else None, headroom, table)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--quotas", type=Path, help="output of `aws service-quotas list-service-quotas --service-code bedrock --region <Region> --output json`")
    parser.add_argument("--map", action="append", default=[], metavar="SOURCE=TARGET",
                        help="use instead of aws-design-ai.json: a source model and the Bedrock model id it moves to; prefix the target with mantle: for bedrock-mantle")
    parser.add_argument("--headroom", type=float, default=DEFAULT_HEADROOM, help=f"multiplier on the measured peak (default {DEFAULT_HEADROOM})")
    parser.add_argument("--out", type=Path, help="write the result here as well as printing it")
    args = parser.parse_args(argv)
    try:
        result = run(args.run_dir, args.quotas, args.headroom, args.map)
    except QuotaInputError as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1
    text = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
