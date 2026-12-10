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
# The inference-profile prefixes design-ai.py accepts (its CRIS_PREFIX); a test keeps the two patterns equal.
PROFILE_PREFIX = re.compile(r"^(us|us-gov|eu|apac|jp|au|ca|in|global)\.")
QUOTA_ARN_REGION = re.compile(r"^arn:[^:]+:servicequotas:([a-z0-9-]+):")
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
    """Per (target model, scope): the summed on-demand peaks of the source models that move to it.

    A model that a direct provider profile and the OpenRouter profile both measured can be BYOK traffic seen twice. The
    OpenRouter row is left out only when its traffic is all BYOK (`cost_provenance: byok_passthrough`) and the direct profile
    has a peak for the model. A row that is `mixed`, `uncertain` or `unknown` can carry credit-funded traffic the direct
    profile never saw, so its peak stays in the need (Estimate drops such a row, but it withholds its answer; a quota verdict
    cannot).
    """
    overlap = estimate.preview._overlaps(usage) if usage else set()
    targets: dict[tuple[str, str], dict] = {}
    for row in design_rows:
        key = (row["aws_model_id"], scope_of(row))
        entry = targets.setdefault(key, {"source_models": [], "input_tpm": 0.0, "output_tpm": 0.0, "rpm": 0.0, "rpm_measured": False,
                                         "measured_models": [], "unmeasured_models": [], "peak_sources": set(), "overlap_excluded": [],
                                         "overlap_counted": []})
        source = row["source_model_id"].lower()
        if source in entry["source_models"]:
            continue
        entry["source_models"].append(source)
        peaks = []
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
                provenance = str(u.get("cost_provenance") or "unknown")
                seen = None if id(u) not in overlap else "twice" if provenance == "byok_passthrough" else "maybe"
                peaks.append((seen, {"model": u["model"], "cost_provenance": provenance}, i, o, _number(peak.get(PER_MINUTE[2])),
                              str(peak.get("peak_source", "unknown"))))
        if any(seen is None for seen, *_ in peaks):
            entry["overlap_excluded"] += [row for seen, row, *_ in peaks if seen == "twice"]
            entry["overlap_counted"] += [row for seen, row, *_ in peaks if seen == "maybe"]
            peaks = [p for p in peaks if p[0] != "twice"]
        for _, _, i, o, r, peak_source in peaks:
            entry["input_tpm"] += i or 0.0
            entry["output_tpm"] += o or 0.0
            if r is not None:
                entry["rpm"] += r
                entry["rpm_measured"] = True
            entry["peak_sources"].add(peak_source)
        entry["measured_models" if peaks else "unmeasured_models"].append(source)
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


def _need(kind: str, need: float, headroom: float, status: str) -> dict:
    """The measured need on one dimension, with no quota beside it."""
    return {"dimension": kind, "peak": round(need, 2), "with_headroom": math.ceil(need * headroom), "status": status}


def _line(kind: str, need: float, quota: dict | None, headroom: float, mantle: dict | None = None) -> dict:
    line = _need(kind, need, headroom, status="quota_not_found")
    if quota is None:
        return line
    wanted = line["with_headroom"]
    status = "enough" if quota["value"] >= wanted else "increase_needed"
    line.update(quota=quota["value"], quota_name=quota["name"], quota_code=quota["code"], adjustable=quota["adjustable"], status=status)
    if status != "increase_needed":
        return line
    measured = f"Measured peak on the current provider is {need:,.0f} per minute; {wanted:,} includes {headroom}x headroom for growth and bursts."
    if mantle is not None:
        # Service Quotas shows bedrock-mantle quotas but does not process increases for them: the request goes through AWS Support.
        line["request_via"] = "aws_support_limit_increase_form"
        line["request"] = (f"AWS Support limit increase request, service Amazon Bedrock. Endpoint: bedrock-mantle. Region: {mantle['region']}. "
                           f"Model: {mantle['model']}. Quota: \"{quota['name']}\". Requested value: {wanted:,} (now {quota['value']:,.0f}). {measured}")
    elif quota["adjustable"]:
        line["request_via"] = "service_quotas"
        line["request"] = f"Requesting {wanted:,} for \"{quota['name']}\" ({quota['code']}), now {quota['value']:,.0f}. {measured}"
    else:
        line["request"] = (f"\"{quota['name']}\" ({quota['code']}) is {quota['value']:,.0f} and is not adjustable; the measured peak with headroom is "
                           f"{wanted:,}. Use another inference profile or endpoint for this model, or contact AWS Support.")
    return line


def _demand(scope: str, model: str, demand: dict, table: dict) -> tuple[list[tuple[str, float, str]], dict]:
    """Each comparison as (dimension, need per minute, quota kind), and the output-token rate fields for bedrock-runtime."""
    if scope == "mantle":
        return [("input tokens per minute", demand["input_tpm"], "input_tpm"), ("output tokens per minute", demand["output_tpm"], "output_tpm")], {}
    rate, basis = burndown(model, table)
    info: dict[str, Any] = {"output_burndown": rate, "output_burndown_basis": basis}
    if basis == "default":
        info["output_burndown_note"] = "This model is not in the vendored rate table, so the default rate is used. Confirm it on the model card."
    rates = [rate] if rate is not None else [table["other_models"], max(r["rate"] for r in table["claude_by_version"])]
    wanted = [(f"tokens per minute (input + output x {r:g})", demand["input_tpm"] + demand["output_tpm"] * r, "tpm") for r in rates]
    return wanted + ([("requests per minute", demand["rpm"], "rpm")] if demand["rpm_measured"] else []), info


def listing_regions(quotas: list[dict]) -> list[str]:
    """The Regions the quota rows were read in, from each row's QuotaArn; empty when the file carries no ARN."""
    found = {m.group(1) for q in quotas if (m := QUOTA_ARN_REGION.match(str(q.get("QuotaArn", ""))))}
    return sorted(found)


def check(design: dict, usage: list[dict], quotas: list[dict] | None, headroom: float, table: dict, design_region: str | None = None) -> dict:
    rows = design["ai_architecture"]["bedrock_models"]
    results = []
    regions = listing_regions(quotas) if quotas is not None else []
    quota_region = regions[0] if len(regions) == 1 else None
    # Bedrock quotas are per Region: a listing read in another Region than the design's says nothing about the design's quotas.
    # A file that mixes Regions cannot be matched to one Region either.
    other_region = len(regions) > 1 or (bool(regions) and design_region is not None and regions != [design_region])
    for (model, scope), demand in peak_demand(rows, usage).items():
        result: dict[str, Any] = {"aws_model_id": model, "endpoint": "bedrock-mantle" if scope == "mantle" else "bedrock-runtime",
                                  "quota_scope": "bedrock-mantle" if scope == "mantle" else SCOPES[scope][1],
                                  "source_models": demand["source_models"], "unmeasured_source_models": demand["unmeasured_models"],
                                  "peak_sources": sorted(demand["peak_sources"]), "lines": []}
        for field in ("overlap_excluded", "overlap_counted"):
            if demand[field]:
                result[field] = demand[field]
        results.append(result)
        if not demand["measured_models"]:
            result.update(status="no_peak_measured", detail="No usage profile has a per-minute on-demand peak for these source models.")
            continue
        wanted, rate_fields = _demand(scope, model, demand, table)
        result.update(rate_fields)
        if quotas is None:
            result["lines"] = [_need(kind, need, headroom, status="quota_not_read") for kind, need, _ in wanted]
            result.update(status="quota_not_read", detail="No quota file was supplied, so the account's quota is unknown. The lines give the measured need.")
            continue
        if other_region:
            result["lines"] = [_need(kind, need, headroom, status="quota_region_mismatch") for kind, need, _ in wanted]
            result.update(status="quota_region_mismatch", detail=f"The quota file was read in {', '.join(regions)}, and the design uses {design_region or 'one Region'}. "
                          "Bedrock quotas are per Region, so read the quotas in the design's Region. The lines give the measured need.")
            continue
        found = find_quotas(quotas, model, scope)
        mantle = {"model": model, "region": quota_region or design_region or "<the Region the quotas were read in>"} if scope == "mantle" else None
        # A requests-per-minute peak is compared only when the account has that quota for this model and scope.
        result["lines"] = [_line(kind, need, found.get(key), headroom, mantle) for kind, need, key in wanted if key != "rpm" or "rpm" in found]
        statuses = {line["status"] for line in result["lines"]}
        token_statuses = {line["status"] for line in result["lines"] if line["dimension"].startswith("tokens per minute")}
        other_statuses = {line["status"] for line in result["lines"] if not line["dimension"].startswith("tokens per minute")}
        rate_unknown = scope != "mantle" and result["output_burndown"] is None
        if "quota_not_found" in statuses:
            result.update(status="quota_not_found", near_misses=found["near_misses"],
                          detail="No quota name matches this model and scope exactly. Look the quota up by hand; nothing here says the quota is enough.")
        elif rate_unknown and len(token_statuses) > 1 and "increase_needed" not in other_statuses:
            # Only the two token lines depend on the rate, so only their disagreement leaves the answer open.
            result.update(status="burndown_unknown", detail="This model's output-token rate is not published in the vendored table, and the answer "
                          "differs between the lowest and highest rate. Read the model card for the rate.")
        else:
            result["status"] = "increase_needed" if "increase_needed" in statuses else "enough"
            if rate_unknown and len(token_statuses) > 1:
                result["detail"] = ("Requests per minute need an increase. Whether tokens per minute do too depends on this model's output-token "
                                    "rate, which the vendored table does not publish: read the model card for the rate.")
        if demand["unmeasured_models"] and result["status"] == "enough":
            result.update(status="partly_measured", detail="The measured source models fit, but others that move to this model have no measured peak.")
    order = ("increase_needed", "quota_region_mismatch", "quota_not_found", "burndown_unknown", "quota_not_read", "partly_measured",
             "no_peak_measured", "enough")
    worst = min((r["status"] for r in results), key=order.index) if results else "no_peak_measured"
    region_notes = []
    if quotas is not None and not regions:
        region_notes.append("The quota file does not say which Region it was read in. Confirm it is the Region the design uses.")
    elif quotas is not None and design_region is None and not other_region:
        region_notes.append(f"The quotas were read in {', '.join(regions)}. The design's Region is not known to this check, so confirm they match "
                            "(pass --region).")
    if any(r.get("overlap_excluded") for r in results):
        region_notes.append("A model measured by both a direct provider profile and the OpenRouter profile is counted once when the OpenRouter "
                            "row is all BYOK traffic (byok_passthrough): the row is left out, because that traffic is in the direct profile too.")
    counted = sorted({row["cost_provenance"] for r in results for row in r.get("overlap_counted", [])})
    if counted:
        region_notes.append(f"An OpenRouter row for a model a direct provider profile also measured is added to the direct peak when its traffic "
                            f"is not confirmed as all BYOK (here: {', '.join(counted)}), because its credit-funded traffic is not in the direct "
                            "profile. This can overstate the need by the row's BYOK share.")
    return {"ok": True, "check": "quota", "headroom": headroom, "status": worst, "design_region": design_region,
            "quota_region": quota_region if quotas is not None else None, "targets": results,
            "notes": region_notes + ["Peaks of several source models are added together, which can overstate the need when they peak at different minutes.",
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


def _design_region(run_dir: Path) -> str | None:
    """The target Region Clarify recorded in the run's preferences.json, when there is one."""
    try:
        value = json.loads((run_dir / "preferences.json").read_text(encoding="utf-8"))["design_constraints"]["target_region"]["value"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return value if isinstance(value, str) and value else None


def run(run_dir: Path, quotas_path: Path | None, headroom: float, pairs: list[str] | None = None, region: str | None = None) -> dict:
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
    return check(design, usage, _quotas(quotas_path) if quotas_path else None, headroom, table, region or _design_region(run_dir))


def _measured_short(target: dict) -> bool:
    """True when the target is increase_needed, or any one of its validated lines is.

    A target whose other line's quota was not found carries status quota_not_found, yet a line that was found and is short is a
    measured shortfall, so the target is raised on that line. A burndown_unknown target's token lines disagree only because the
    model's output-token rate is unpublished, not because either was measured short, so it is never raised on its lines.
    """
    if target.get("status") == "increase_needed":
        return True
    if target.get("status") == "burndown_unknown":
        return False
    lines = target.get("lines")
    return isinstance(lines, list) and any(isinstance(l, dict) and l.get("status") == "increase_needed" for l in lines)


def raised_rows(run_dir: Path, region: str | None = None) -> dict:
    """The design rows a stored quota-check.json raises to quota_risk "high": the targets with a measured shortfall (status increase_needed, or any validated line increase_needed).

    Design Step 4 applies this while it writes aws-design-ai.json, so a result is used only when it belongs to the design being
    written: its `design_region` must equal the run's target Region (`--region`, else preferences.json), otherwise nothing is
    raised and `reason` says why. A row is raised when its `aws_model_id` and `endpoint` equal a target's. Raise-only: no row is
    ever lowered, and a result that is absent, unreadable or measured nothing raises nothing.
    """
    path = run_dir / "quota-check.json"
    base: dict[str, Any] = {"ok": True, "raise": []}
    if not path.exists():
        return {**base, "reason": "no_quota_check"}
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        return {**base, "reason": "quota_check_unreadable"}
    targets = result.get("targets") if isinstance(result, dict) and result.get("check") == "quota" else None
    if not isinstance(targets, list):
        return {**base, "reason": "quota_check_unreadable"}
    current = region or _design_region(run_dir)
    if current is None or result.get("design_region") != current:
        return {**base, "reason": "design_region_mismatch", "quota_check_region": result.get("design_region"), "design_region": current}
    rows = [{"aws_model_id": t["aws_model_id"], "endpoint": t["endpoint"]} for t in targets
            if isinstance(t, dict) and _measured_short(t) and isinstance(t.get("aws_model_id"), str)
            and t.get("endpoint") in ("bedrock-runtime", "bedrock-mantle")]
    return {**base, "raise": rows, "design_region": current, **({} if rows else {"reason": "no_increase_needed"})}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_dir", type=Path)
    parser.add_argument("--raised-rows", action="store_true",
                        help="print the design rows the run's quota-check.json raises to quota_risk high (Design Step 4), and exit")
    parser.add_argument("--quotas", type=Path, help="output of `aws service-quotas list-service-quotas --service-code bedrock --region <Region> --output json`")
    parser.add_argument("--map", action="append", default=[], metavar="SOURCE=TARGET",
                        help="use instead of aws-design-ai.json: a source model and the Bedrock model id it moves to; prefix the target with mantle: for bedrock-mantle")
    parser.add_argument("--region", help="the Region the design uses; defaults to preferences.json design_constraints.target_region. A quota file "
                        "read in another Region is not compared")
    parser.add_argument("--headroom", type=float, default=DEFAULT_HEADROOM, help=f"multiplier on the measured peak (default {DEFAULT_HEADROOM})")
    parser.add_argument("--out", type=Path, help="write the result here as well as printing it")
    args = parser.parse_args(argv)
    if args.raised_rows:
        print(json.dumps(raised_rows(args.run_dir, args.region), indent=2))
        return 0
    try:
        result = run(args.run_dir, args.quotas, args.headroom, args.map, args.region)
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
