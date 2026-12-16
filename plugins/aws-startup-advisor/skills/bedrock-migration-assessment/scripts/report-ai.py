#!/usr/bin/env python3
"""Plan, write and check migration-report.html for a standalone bedrock-migration-assessment run, rendered only from checked artifacts.

host-section writes the same AI appendix tables, an unranked AI migration risks group and the AI glossary terms the report uses into a
host skill's migration-report.html, each as one hashed block in its own section. With --decision it writes the risks group into
decision-report.html."""
from __future__ import annotations

import argparse
import hashlib
import html
import importlib.util
import json
import os
import re
import sys
import tempfile
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    written = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = written
    return module


readiness = _load("bma_report_readiness", "readiness.py")
access_report = _load("bma_report_access", "access_report.py")

REPORT = "migration-report.html"
DECISION_REPORT = "decision-report.html"
HANDOFF = "ai-handoff.json"
GENERATION = "generation-ai.json"
HOST_HEADING = "Appendix D — AI Migration"
BLOCK_CLASS = "bma-ai-sections"
HOST_INPUTS = ("aws-design-ai.json", "estimation-ai.json")
# An old block ends at the first </div> after its open tag. It never runs across a section boundary or another <div>,
# so a block whose closing tag was moved or removed cannot take the host's own sections with it.
HOST_BLOCK = re.compile(r'(?:^[ \t]*)?<div class="bma-ai-sections"[^>]*>(?:(?!</?section\b|<div\b).)*?</div>\n?', re.S | re.M)
HOST_BLOCK_OPEN = '<div class="bma-ai-sections"'
# Each kind of block a host report carries: its class, the section it sits in, and the name errors use. A kind is removed and
# replaced with its own pattern, bounded like HOST_BLOCK, so one kind never takes another kind or the host's content with it.
KINDS = {"appendix": (BLOCK_CLASS, "appendix-ai", "AI appendix"),
         "risks": ("bma-ai-risks", "exec-risks", "AI migration risks"),
         "glossary": ("bma-ai-glossary", "appendix-glossary", "AI glossary")}
KIND_BLOCK = {"appendix": HOST_BLOCK, **{
    kind: re.compile(rf'(?:^[ \t]*)?<div class="{KINDS[kind][0]}"[^>]*>(?:(?!</?section\b|<div\b).)*?</div>\n?', re.S | re.M)
    for kind in ("risks", "glossary")}}
RISKS_HEADING = "AI migration risks"
RISKS_NOTE = ("These risks come from the AI assessment by bedrock-migration-assessment. They are listed in no order and are not rated "
              "for impact or likelihood.")
GLOSSARY_CAPTION = "AI terms used in this report"
GLOSSARY_ROW = re.compile(r"<tr\b[^>]*>\s*<t[dh]\b[^>]*>(.*?)</t[dh]\s*>", re.S | re.I)
# Markup a browser never renders as tags: the plugin's report validator skips it when it counts sections.
INERT = re.compile(r"<!--.*?(?:-->|\Z)|<(script|style|template)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.S | re.I)
SECTION_CLOSE = re.compile(r"</section\s*>", re.I)
HEADING_CLOSE = re.compile(r"</h2\s*>", re.I)
HOST_SECTION_OPEN = re.compile(r"<section\b[^>]*\bid=([\"'])appendix-ai\1[^>]*>", re.I)
HOST_LINK = re.compile(r"<a\b[^>]*\bhref=([\"'])#appendix-ai\1", re.I)
HOST_NEXT_LINK = re.compile(r"<li\b[^>]*>\s*<a\b[^>]*\bhref=([\"'])#appendix-artifacts\1", re.I)
# The contents list of a host report. The plugin's report validator looks for the appendix-ai entry here (_contents_matches).
HOST_TOC = re.compile(r'<nav\b[^>]*\bclass=(["\'])(?:[^"\']*\s)?toc(?:\s[^"\']*)?\1[^>]*>.*?(?:</nav\s*>|\Z)', re.S | re.I)
USAGE_FILES = ("openai-usage-profile.json", "anthropic-usage-profile.json", "openrouter-usage-profile.json")
# The plugin's AI-only report section ids (scripts/validate-migration-report.py) plus exec-share and exec-optimization.
# exec-access is BMA-specific (the Bedrock model-access go-live section) and is required through the validator's
# `bedrock` SKILL_PROFILE, not the shared AI_ONLY_REQUIRED_SECTION_IDS, so the cloud-agnostic decision core is untouched.
SECTIONS = ("decision-summary", "exec-share", "exec-assumptions", "exec-optimization", "exec-risks", "exec-access",
            "appendix-ai", "appendix-artifacts", "appendix-security", "appendix-ai-regime", "appendix-config", "appendix-glossary")
TITLES = {"decision-summary": "Recommendation", "exec-share": "Leadership brief", "exec-assumptions": "Assumptions",
          "exec-optimization": "Cost optimization", "exec-risks": "Risks", "exec-access": "Bedrock model access",
          "appendix-ai": "Models and workloads",
          "appendix-artifacts": "Artifacts", "appendix-security": "AI security posture", "appendix-ai-regime": "AI regulatory posture",
          "appendix-config": "Your answers", "appendix-glossary": "Glossary"}
DIGEST_META = re.compile(r'<meta name="bma-report-digest" content="([0-9a-f]*)">')
SECTION_OPEN = re.compile(r"<section\b[^>]*\bid=([\"'])([^\"']+)\1", re.I)
TOC_HREF = re.compile(r'<nav class="toc"[^>]*>(.*?)</nav>', re.S)
# Answers an older Clarify wrote that no phase reads now (design-ai.py REMOVED_PREFERENCES).
REMOVED_PREFERENCES = ("ai_priority", "cross_cloud", "ai_latency", "ai_complexity", "ai_critical_feature")
# design-ai.py SELECTION_BASES values that mean a rule picked the target.
RULE_BASES = {"same_vendor_tier": "the same vendor's nearest tier", "guide_nearest_price": "the nearest-priced match"}
SOURCES = {"user": "Your answer", "derived": "Derived from your answers", "default": "Default", "extracted": "Found in your code"}
# The target_aws_service enum in references/contracts/aws-design-ai.schema.json.
AWS_SERVICES = {"textract": "Amazon Textract", "rekognition": "Amazon Rekognition", "transcribe": "Amazon Transcribe",
                "comprehend": "Amazon Comprehend", "translate": "Amazon Translate", "polly": "Amazon Polly", "sagemaker": "Amazon SageMaker AI"}
SECTION_INPUTS = {"decision-summary": "estimation-ai.json, preferences.json or generation-ai.json", "exec-share": "estimation-ai.json or aws-design-ai.json",
                  "exec-assumptions": "estimation-ai.json or preferences.json", "exec-optimization": "estimation-ai.json",
                  "exec-risks": "aws-design-ai.json or generation-ai.json", "exec-access": "access-readiness.json (the Access check), when it has been run",
                  "appendix-ai": "aws-design-ai.json or estimation-ai.json",
                  "appendix-artifacts": "generation-ai.json", "appendix-security": "preferences.json, aws-design-ai.json",
                  "appendix-ai-regime": "preferences.json",
                  "appendix-config": "preferences.json", "appendix-glossary": "no artifact"}
GLOSSARY = (("Amazon Bedrock", "The AWS service that runs foundation models through one API, billed per token."),
            ("Inference profile", "A Bedrock model id with a Geo or global prefix (for example us.) that routes requests across Regions."),
            ("Converse", "The Bedrock API that sends the same request shape to every chat model."),
            ("bedrock-mantle", "The Bedrock endpoint that serves the OpenAI and Anthropic APIs with provider-run tools."),
            ("Volume band", "The monthly token range you chose when usage was not measured; figures for it are a low and a high bound."),
            ("Price unavailable", "AWS has not published a rate for that model or Region, so no figure that depends on it is shown."))
# How a glossary term is recognised in a host report's text. A host block defines a term only when the report uses it.
GLOSSARY_MATCH = {"Amazon Bedrock": r"(?<![\w-])bedrock(?![\w-])", "Inference profile": r"inference profiles?",
                  "Converse": r"(?<![\w-])converse(?![\w-])", "bedrock-mantle": r"bedrock-mantle",
                  "Volume band": r"volume band|band you chose", "Price unavailable": r"price unavailable"}
CSS = """body { background: #f6f8fa; color: #1f2328; font: 16px/1.5 system-ui, sans-serif; margin: 0; }
.report { max-width: 960px; margin: 0 auto; padding: 24px; }
section { background: #ffffff; border: 1px solid #d0d7de; border-radius: 8px; padding: 16px 20px; margin: 16px 0; }
.metrics { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 12px; }
.metric { border: 1px solid #d0d7de; border-radius: 8px; padding: 12px; }
.metric .label { display: block; color: #59636e; font-size: 14px; }
.metric .value { display: block; font-size: 22px; font-weight: 600; }
.verdict { background: #ddf4ff; border: 1px solid #54aeff; border-radius: 8px; padding: 12px 16px; }
.savings { color: #1a7f37; }
.share-card { border-left: 4px solid #54aeff; padding-left: 12px; }
.appendix-header { border-top: 2px solid #d0d7de; margin-top: 32px; padding-top: 8px; }
table { border-collapse: collapse; width: 100%; font-size: 14px; }
caption { text-align: left; font-weight: 600; padding: 4px 0; }
th, td { border: 1px solid #d0d7de; padding: 6px 8px; text-align: left; vertical-align: top; }
code { overflow-wrap: anywhere; }
:focus-visible { outline: 2px solid #0969da; outline-offset: 2px; }
@media (max-width: 700px) { .report { padding: 12px; } table { font-size: 12px; } }
@media print { body { background: #ffffff; } section { break-inside: avoid; } nav.toc { display: none; } }"""


class ReportError(Exception):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(f"{code}: {detail}")
        self.code = code
        self.detail = detail


def _text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        return ", ".join(str(v) for v in value)
    if isinstance(value, dict):
        return json.dumps(value, sort_keys=True, ensure_ascii=False)
    return str(value)


def e(value: Any) -> str:
    return html.escape(_text(value), quote=True)


def _num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def money(value: Any) -> str:
    if not _num(value):
        return "Price unavailable"
    if abs(value) >= 1.995:
        return f"${int(Decimal(f'{value:.2f}').quantize(Decimal(1), ROUND_HALF_UP)):,}"
    return f"${value:.2f}"


def money_range(low: Any, high: Any) -> str:
    if not _num(low):
        return "Price unavailable"
    if not _num(high):
        return f"from {money(low)}"
    return money(low) if money(low) == money(high) else f"{money(low)} to {money(high)}"


def cost_cell(value: Any) -> str:
    if isinstance(value, dict):
        return money_range(value.get("low"), value.get("high"))
    return money(value)


def signed(value: float) -> str:
    return ("+" if value >= 0 else "-") + money(abs(value))


def _table(caption: str, headers: list[str], rows: list[list[str]]) -> str:
    head = "".join(f'<th scope="col">{e(h)}</th>' for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in row) + "</tr>" for row in rows)
    return f"<table><caption>{e(caption)}</caption><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _ul(items: list[str], cls: str = "") -> str:
    attr = f' class="{cls}"' if cls else ""
    return f"<ul{attr}>" + "".join(f"<li>{i}</li>" for i in items) + "</ul>"


def _ol(items: list[str]) -> str:
    return '<ol class="compact">' + "".join(f"<li>{i}</li>" for i in items) + "</ol>"


def _section(sid: str, body: str) -> str:
    return f'<section id="{sid}">\n<h2>{e(TITLES[sid])}</h2>\n{body}\n</section>'


def _read(run_dir: Path, name: str) -> tuple[Any, bytes]:
    try:
        raw = (run_dir / name).read_bytes()
        return json.loads(raw.decode("utf-8")), raw
    except FileNotFoundError:
        raise ReportError("artifact_missing", f"{name} is not in the run directory")
    except (OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ReportError("artifact_unreadable", f"{name}: {exc}")


def _guardrail_posture(run_dir: Path, generated: bool, inputs: dict) -> dict:
    """What the generated iam-policy.json actually does, so the security appendix describes the
    artifact rather than an assumed posture. A guardrail is `created` when the policy grants
    `bedrock:ApplyGuardrail`, and `pinned` when it carries the `bedrock:GuardrailIdentifier`
    condition. `mixed` is True when the policy pins some routes but also has an unconditioned
    `BedrockInvokeModelUnguarded` statement — the appendix then must not claim every call is
    covered. A compliance run whose only runtime routes are OpenAI-/Anthropic-compatible creates
    the guardrail but pins nothing (the condition cannot reach that surface); a Mantle-only run
    creates neither. Before Generate there is no artifact, so all are False."""
    if not generated:
        return {"created": False, "pinned": False, "mixed": False}
    key = next((k for k in inputs if k == "iam-policy.json" or k.endswith("/iam-policy.json")), None)
    path = run_dir / key if key else run_dir / "ai-migration" / "iam-policy.json"
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ReportError("artifact_unreadable", f"iam-policy.json: {exc}")
    if key and hashlib.sha256(raw).hexdigest() != inputs[key]:
        raise ReportError("artifact_changed", "iam-policy.json changed while the report was being rendered; run the command again")
    text = raw.decode("utf-8", "replace")
    return {"created": "bedrock:ApplyGuardrail" in text, "pinned": "bedrock:GuardrailIdentifier" in text,
            "mixed": "BedrockInvokeModelUnguarded" in text}


def gather(run_dir: Path) -> dict:
    """Check the run, then read every input the report renders from, with its SHA-256."""
    try:
        status = readiness._status(run_dir)
        if readiness.is_combined(run_dir, status.get("initiated_by")):
            raise ReportError("combined_run", f"run {status['migration_id']!r} is a host skill's run; the host skill writes its report")
        generated = status["phases"].get("generate") == "completed"
        ready = readiness.check(run_dir, "generate" if generated else "estimate")
    except readiness.NotReady as exc:
        raise ReportError(exc.reason, exc.detail)
    inputs = {name: a["sha256"] for name, a in ready["artifacts"].items()}
    data = {}
    for name in ("ai-workload-profile.json", "preferences.json", "aws-design-ai.json", "estimation-ai.json") + \
            (("generation-ai.json",) if generated else ()):
        data[name], raw = _read(run_dir, name)
        if hashlib.sha256(raw).hexdigest() != inputs[name]:
            raise ReportError("artifact_changed", f"{name} changed while the report was being rendered; run the command again")
    try:
        catalog_raw = readiness.catalog_reader.CATALOG_PATH.read_bytes()
        capability_gaps = readiness.design_ai._gaps(data["ai-workload-profile.json"], readiness.catalog_reader.load())
        changed = catalog_raw != readiness.catalog_reader.CATALOG_PATH.read_bytes()
    except (OSError, readiness.catalog_reader.CatalogInvalid) as exc:
        raise ReportError("catalog_invalid", getattr(exc, "detail", "ai-capability-catalog.json cannot be read; reinstall the skill"))
    if changed:
        raise ReportError("artifact_changed", "ai-capability-catalog.json changed while the report was being rendered; run the command again")
    inputs[readiness.catalog_reader.CATALOG_PATH.name] = hashlib.sha256(catalog_raw).hexdigest()
    for name in USAGE_FILES:
        if (run_dir / name).is_file():
            try:
                inputs[name] = hashlib.sha256((run_dir / name).read_bytes()).hexdigest()
            except OSError as exc:
                raise ReportError("artifact_unreadable", f"{name}: {exc}")
    # The Access check's result (access-check.py --out access-readiness.json) is an optional check artifact,
    # not a phase artifact: it drives exec-access when present, well-shaped, and still for the current design,
    # and is ignored otherwise so a malformed, absent, or stale-design file renders the go-live gate rather
    # than failing the report. access_report.section_state is the one reader that decides table-vs-gate, so the
    # assessment report, the combined-run report, and the validator never disagree.
    access_state, access, access_digest = access_report.section_state(run_dir / "access-readiness.json")
    if access_state == "table" and access_digest is not None:
        inputs["access-readiness.json"] = access_digest
    return {"migration_id": status["migration_id"], "generated": generated, "data": data, "capability_gaps": capability_gaps,
            "access": access, "guardrail": _guardrail_posture(run_dir, generated, inputs),
            "inputs": dict(sorted(inputs.items(), key=lambda kv: ("/" in kv[0], kv[0])))}


def _current(est: dict) -> tuple[str, str]:
    cc, roi = est["cost_comparison"], est["roi_analysis"]
    if _num(cc.get("current_source_monthly")):
        how = "measured spend" if est["current_costs"].get("source") == "measured_usage" else "at list price"
        return money(cc["current_source_monthly"]), how
    src = roi.get("source_list_monthly_range") or {}
    if _num(src.get("low")):
        return money_range(src.get("low"), src.get("high")), "at list price for your volume band"
    return "Unknown", "no measured spend or list price"


def _projected(est: dict) -> str:
    point = est["cost_comparison"].get("projected_bedrock_monthly")
    if _num(point):
        return money(point)
    rng = est["roi_analysis"].get("projected_bedrock_monthly_range") or {}
    return money_range(rng.get("low"), rng.get("high"))


def _region(prefs: dict) -> str | None:
    wrapper = (prefs.get("design_constraints") or {}).get("target_region")
    return wrapper.get("value") if isinstance(wrapper, dict) else None


# The managed-PII set the guardrail widens per regime, mirroring generate-ai.py _PII_BY_REGIME.
PII_REGIME_NOTE = {"pci": "cardholder data", "hipaa": "health identifiers (Social Security number, age)"}


def _regimes(prefs: dict) -> list[str]:
    wrapper = (prefs.get("design_constraints") or {}).get("compliance")
    values = wrapper.get("value") if isinstance(wrapper, dict) else None
    # "none" and "unknown" are not regimes (generate-ai.py build_plan drops both before it
    # builds the guardrail), so neither triggers the security appendix.
    return [r for r in values if r and r not in ("none", "unknown")] if isinstance(values, list) else []


def _ai_regime(prefs: dict) -> dict:
    """design_constraints.ai_regime, normalized. An absent or malformed wrapper is out of scope."""
    wrapper = (prefs.get("design_constraints") or {}).get("ai_regime")
    value = wrapper.get("value") if isinstance(wrapper, dict) else None
    if not isinstance(value, dict):
        return {"eu_ai_act_tier": "none", "applies": False}
    tier = value.get("eu_ai_act_tier")
    return {"eu_ai_act_tier": tier if tier in ("high_risk", "limited", "minimal", "none") else "none",
            "applies": bool(value.get("applies"))}


DATA_RETENTION_MODES = ("none", "default", "aws_review", "unknown")


def _retention_mode(prefs: dict) -> str:
    """design_constraints.data_retention_mode (clarify AQ2), fail-closed to `unknown` when unset or
    not a known mode — the report never treats an unread mode as zero data retention."""
    wrapper = (prefs.get("design_constraints") or {}).get("data_retention_mode")
    value = wrapper.get("value") if isinstance(wrapper, dict) else None
    return value if value in DATA_RETENTION_MODES else "unknown"


def render_decision(ctx: dict) -> str:
    est, gen = ctx["data"]["estimation-ai.json"], ctx["data"].get("generation-ai.json")
    rec = est["recommendation"]
    current, how = _current(est)
    cc = est["cost_comparison"]
    if _num(cc.get("monthly_difference")):
        pct = f" ({cc['percent_change']:+.0f}%)" if _num(cc.get("percent_change")) else ""
        diff, diff_note = signed(cc["monthly_difference"]) + pct, "Bedrock minus current, a month"
    else:
        diff, diff_note = "Not computed", "needs a single current and a single Bedrock figure"
    metrics = [("Current monthly cost", current, how), ("Estimated Bedrock monthly cost", _projected(est), est["accuracy_confidence"]),
               ("Monthly difference", diff, diff_note), ("Recommended model", est["recommended_model"].get("model"), rec.get("confidence") and f"{rec['confidence']} confidence")]
    cards = "".join(f'<div class="metric"><span class="label">{e(a)}</span><span class="value">{e(b)}</span>'
                    f'<span class="label">{e(c)}</span></div>' for a, b, c in metrics)
    region = _region(ctx["data"]["preferences.json"])
    if gen is not None:
        steps = ["Review the files in the ai-migration folder; your code was not changed.",
                 "Run the setup script in dry-run mode, then attach the IAM policy to your application role.",
                 "Run the comparison harness with representative prompts before you move any traffic.",
                 f"Move traffic with the {e(gen['rollback_plan'].get('flag_name'))} flag one service at a time."]
    else:
        steps = ["Resume this run with bedrock-migration-assessment and ask it to generate the migration artifacts.",
                 f"Confirm Bedrock model access for {e(est['recommended_model'].get('model'))}" + (f" in {e(region)}." if region else "."),
                 "Check the Bedrock quotas for each recommended model before you plan a cutover."]
    return _section("decision-summary", f'<div class="verdict"><p><strong>{e(rec["path_label"])}.</strong> {e(rec["rationale"])}</p></div>\n'
                    f'<div class="metrics">{cards}</div>\n<h3>Migrate if</h3><p>{e(rec["migrate_if"])}</p>\n'
                    f'<h3>Stay entirely if</h3><p>{e(rec["stay_if"])}</p>\n<h3>Next steps</h3>{_ol(steps)}')


def _and(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _elsewhere(skipped: list[dict]) -> str:
    by_service: dict[str, list[str]] = {}
    for s in skipped:
        by_service.setdefault(s["target_aws_service"], []).append(f"<code>{e(s['workload_id'])}</code>")
    parts = [f"{_and(ids)} {'goes' if len(ids) == 1 else 'go'} to {e(AWS_SERVICES.get(svc, svc))}" for svc, ids in by_service.items()]
    its = "its" if len(skipped) == 1 else "their"
    return f" {_and(parts)}; {its} cost and setup are outside this estimate."


def render_share(ctx: dict) -> str:
    est, design = ctx["data"]["estimation-ai.json"], ctx["data"]["aws-design-ai.json"]
    rec = est["recommendation"]
    current, how = _current(est)
    on_bedrock = [b for b in design["design_blocks"] if b.get("target_bedrock_model")]
    sources = sorted({b["model_id"] for b in on_bedrock})
    one = len(on_bedrock) == 1
    text = (f"Draft estimate for {len(on_bedrock)} AI workload{'' if one else 's'} that use{'s' if one else ''} {e(sources)}: "
            f"running {'it' if one else 'them'} on Amazon Bedrock "
            f"with {e(est['recommended_model'].get('model'))} as the main model is estimated at {e(_projected(est))} a month, "
            f"against {e(current)} today ({e(how)}). The recommendation is {e(rec['path_label'])}, with {e(rec['confidence'])} confidence, "
            f"and every figure is an estimate to confirm before any commitment.")
    skipped = est.get("services_not_estimated") or []
    return _section("exec-share", f'<div class="share-card"><p>{text}{_elsewhere(skipped) if skipped else ""}</p></div>')


def _volume(est: dict) -> str:
    tv = est["token_volume"]
    if tv.get("basis") == "measured":
        return (f"Volume is measured: {tv.get('monthly_input_tokens', 0):,} input and {tv.get('monthly_output_tokens', 0):,} "
                "output tokens a month.")
    high = f"{tv['max_tokens']:,}" if _num(tv.get("max_tokens")) else "no upper bound"
    return (f"Volume is the {e(tv.get('tier'))} band you chose: {tv.get('min_tokens', 0):,} to {high} tokens a month, "
            f"{round(tv.get('input_share', 0) * 100)}% of them input. Costs show both bounds.")


def _monthly(cost: str) -> str:
    """A cost with its period; the period is left off the words that stand in for a missing figure."""
    return f"{cost} a month" if "$" in cost else cost


def render_assumptions(ctx: dict) -> str:
    est, prefs = ctx["data"]["estimation-ai.json"], ctx["data"]["preferences.json"]
    volume = _volume(est)
    pricing = ("Bedrock prices come from the plugin's cached list prices." if est["pricing_source"] == "cached" else
               "At least one Bedrock price is not published, so totals that depend on it show Price unavailable.")
    items = [volume, pricing, f"Accuracy: {e(est['accuracy_confidence'])}."]
    if _region(prefs):
        items.append(f"Target Region: {e(_region(prefs))}.")
    note = (est.get("migration_cost_considerations") or {}).get("note")
    if note:
        items.append(e(note))
    # Surface the Clarify caveats (Q1.5 compliance / AQ1 EU AI Act not confirmed by the user) that
    # clarify-ai-only.md writes to metadata.report_caveats so the report honors the promise to show
    # them; without this they were written and never rendered.
    for caveat in (prefs.get("metadata") or {}).get("report_caveats") or []:
        if isinstance(caveat, str) and caveat.strip():
            items.append(e(caveat))
    return _section("exec-assumptions", _ul(items))


def render_optimization(ctx: dict) -> str:
    opps = ctx["data"]["estimation-ai.json"]["optimization_opportunities"]
    rows = [[e(o.get("opportunity")), e(o.get("target_services")), e(o.get("commitment")), e(o.get("implementation_effort")),
             f'<span class="savings">{e(money(o["potential_savings_monthly"]) if _num(o.get("potential_savings_monthly")) else o.get("potential_savings_percent"))}</span>',
             e(o.get("available")), e(o.get("description"))] for o in opps]
    return _section("exec-optimization", "<p>Each saving is measured against the Balanced on-demand baseline, the estimated Bedrock "
                    "monthly cost above. The levers overlap, so do not add their savings together.</p>\n"
                    + _table("Cost optimization opportunities", ["Optimization", "Target", "Commitment", "Effort", "Est. savings",
                                                                 "Available", "Description"], rows))


def risks_list(ctx: dict) -> str:
    """The AI risk list. The standalone report and a host skill's report both take it from here."""
    design, gen = ctx["data"]["aws-design-ai.json"], ctx["data"].get("generation-ai.json")
    risks = [e(r) for r in (gen["recommendation"].get("key_risks") or [])] if gen else []
    for row in design["ai_architecture"]["bedrock_models"]:
        pair = f"{e(row['source_model_id'])} to {e(row['aws_model_id'])}"
        risks += [f"{pair}: {e(gap)}" for gap in row.get("capability_gaps") or []]
        if row.get("model_change"):
            rule = RULE_BASES.get(row.get("selection_basis"))
            risks.append(f"{pair} is a model change: compare outputs before you move traffic."
                         + (f" The target was chosen by rule ({rule}) and was not tested on your workload." if rule else ""))
        if row.get("quota_risk") == "high":
            risks.append(f"Quota risk is high for {e(row['aws_model_id'])}: request a quota increase before you move traffic.")
    risks += [f"{e(w['service'])} in {e(w['target_region'])} (nearest available Region: {e(w['nearest_available'])}): {e(w['impact'])}"
              for w in design.get("regional_warnings") or []]
    risks += [e(w["message"]) for w in design.get("multi_model_warnings") or []]
    risks += [_gap_risk(g) for g in ctx.get("capability_gaps", [])]
    risks = list(dict.fromkeys(risks)) or ["No risk was recorded beyond the confidence of the estimate."]
    return _ul(risks)


def render_risks(ctx: dict) -> str:
    return _section("exec-risks", risks_list(ctx))


def host_risks(ctx: dict) -> str:
    return f"<h3>{e(RISKS_HEADING)}</h3>\n<p>{e(RISKS_NOTE)}</p>\n" + risks_list(ctx)


def _gap_risk(gap: dict) -> str:
    if gap["gateway"] and gap["workload_ids"]:
        return f"{e(gap['detail'])}: the models behind it were designed, but move the {e(gap['gateway'])} setup by hand."
    if gap["gateway"]:
        return f"{e(gap['detail'])}: no designed workload sits behind it, so move or retire the {e(gap['gateway'])} setup separately."
    what = ", ".join(gap["models"]) or f"{gap['provider']}/{gap['source_service']}"
    return f"Not designed: {e(what)}. {e(gap['detail'])}; keep it on its current provider or plan its move separately."


# The status vocabulary and founder-facing copy are the shared SSOT in access_report.py, so this
# section and the combined-run report (scripts/integration-validation.py) stay in lockstep. That
# wording is PROPOSED, pending the Startups-team / brand sign-off noted in #933.
ACCESS_STATUS_LABELS = access_report.ACCESS_STATUS_LABELS


def render_access(ctx: dict) -> str:
    """Bedrock model-access readiness — a go-live gate. Always rendered. With the Access check's
    access-readiness.json it reports each model's reachability; without it, it is the gate itself,
    telling the reader to verify access before cutover and never implying a model is reachable."""
    access = ctx.get("access")
    targets = access_report.target_rows(access) if access else []
    if not access or not targets:
        return _section("exec-access", access_report.GATE_BODY)
    rows = [[f"<code>{e(t.get('source_model_id'))}</code>", f"<code>{e(t.get('aws_model_id'))}</code>",
             e(access_report.status_label(t.get("status"))), e(t.get("detail"))] for t in targets]
    region = access.get("availability_region") or access.get("design_region")
    top = access_report.status_label(access.get("status"))
    return _section("exec-access", access_report.intro(region, top) + _table("Model access readiness",
                    ["Source model", "Bedrock model", "Access status", "What to do"], rows))


def ai_body(ctx: dict) -> str:
    """The AI appendix content. The standalone report and a host skill's report both take it from here."""
    design, est = ctx["data"]["aws-design-ai.json"], ctx["data"]["estimation-ai.json"]
    arch = design["ai_architecture"]
    mapping = [[f"<code>{e(r['source_model_id'])}</code>", f"<code>{e(r['aws_model_id'])}</code>", e(r.get("required_client_api")),
                e(r.get("migration_path")), e(r.get("source_provider_price")), e(r.get("bedrock_price")), e(r.get("honest_assessment"))]
               for r in arch["bedrock_models"]]
    costs = [[f"<code>{e(m.get('model'))}</code>", e(cost_cell(m.get("monthly_cost"))), e(m.get("vs_current") or "Not computed"),
              e(m.get("quality")), e(m.get("missing_capabilities") or "None")] for m in est["model_comparison"]]
    blocks = [[f"<code>{e(b['workload_id'])}</code>", f"<code>{e(b['model_id'])}</code>",
               e(b.get("target_bedrock_model") or b.get("target_aws_service") or "Not migrated"), e(b.get("rationale"))]
              for b in design["design_blocks"]]
    current, how = _current(est)
    body = [f"<p>bedrock-migration-assessment designed and priced these AI workloads. Design assessment: {e(arch.get('honest_assessment'))}.</p>",
            f"<p>Current AI cost: {e(_monthly(current))} ({e(how)}). Estimated Bedrock cost: {e(_monthly(_projected(est)))}, with "
            f"<code>{e(est['recommended_model'].get('model'))}</code> as the main model. {_volume(est)}</p>",
            _table("Model mapping", ["Source model", "Bedrock model", "Client API", "Endpoint path", "Source price", "Bedrock price",
                                     "Assessment"], mapping),
            _table("Estimated monthly cost by Bedrock model", ["Bedrock model", "Monthly cost", "Compared with now", "Quality",
                                                              "Missing capabilities"], costs),
            _table("Workloads", ["Workload", "Source model", "Target", "Rationale"], blocks)]
    emb = est.get("embeddings")
    if isinstance(emb, dict):
        body.append(f"<p>Embeddings: <code>{e(emb.get('model'))}</code>, {e(_monthly(money(emb.get('monthly_cost'))))}. {e(emb.get('note'))}</p>")
    skipped = est.get("services_not_estimated") or []
    if skipped:
        body.append("<p>Not estimated, because they are not priced per token:</p>"
                    + _ul([f"<code>{e(s.get('workload_id'))}</code>: {e(AWS_SERVICES.get(s.get('target_aws_service'), s.get('target_aws_service')))}" for s in skipped]))
    return "\n".join(body)


def render_ai(ctx: dict) -> str:
    return _section("appendix-ai", ai_body(ctx))


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def kind_block(kind: str, body: str, sources: list[tuple[str, str]]) -> str:
    """A block a host report carries: the body, its SHA-256, and the SHA-256 of each source it was rendered from."""
    attrs = "".join(f' data-{name}-sha256="{sha}"' for name, sha in sources)
    return f'<div class="{KINDS[kind][0]}" data-block-sha256="{_sha(body.encode("utf-8"))}"{attrs}>\n{body}\n</div>'


def host_block(design_raw: bytes, est_raw: bytes, body: str) -> str:
    """The AI appendix block: the body, its SHA-256, and the SHA-256 of the two files it was rendered from."""
    return kind_block("appendix", body, [("aws-design-ai", _sha(design_raw)), ("estimation-ai", _sha(est_raw))])


def render_artifacts(ctx: dict) -> str:
    gen = ctx["data"].get("generation-ai.json")
    inputs = [[f"<code>{e(name)}</code>", f"<code>{sha}</code>"] for name, sha in ctx["inputs"].items() if "/" not in name]
    body = [f"<p>Run <code>{e(ctx['migration_id'])}</code>. The report was rendered from these files; it is out of date when any of them "
            "changes.</p>", _table("Input artifacts", ["File", "SHA-256"], inputs)]
    if gen is None:
        body.append("<p>No migration artifacts were generated in this run.</p>")
    else:
        plan, rollback = gen["migration_plan"], gen["rollback_plan"]
        files = [[f"<code>{e(name)}</code>", f"<code>{sha}</code>"] for name, sha in ctx["inputs"].items() if "/" in name]
        phases = [f"{e(p.get('name'))}: {e(p.get('activities'))}" for p in sorted(plan.get("phases") or [], key=lambda p: p.get("sequence", 0))]
        body += [f"<p>Approach: {e(gen['recommendation'].get('approach'))}</p>",
                 _table("Generated migration artifacts", ["File", "SHA-256"], files),
                 "<h3>Migration stages</h3>" + _ol(phases),
                 f"<p>Rollback: set <code>{e(rollback.get('flag_name'))}={e(rollback.get('default_value'))}</code>. "
                 f"{e(rollback.get('rollback_time'))}.</p>"]
    return _section("appendix-artifacts", "\n".join(body))


def render_config(ctx: dict) -> str:
    prefs = ctx["data"]["preferences.json"]
    rows = []
    for group in ("design_constraints", "ai_constraints"):
        for key, w in sorted((prefs.get(group) or {}).items()):
            if isinstance(w, dict) and "value" in w and key not in REMOVED_PREFERENCES:
                measured = w.get("chosen_by") == "extracted" and str(w.get("source", "")).startswith("migration-preview.json:measured_usage")
                rows.append([e(w.get("prompt") or key), e(w["value"]),
                             e("Measured usage" if measured else SOURCES.get(w.get("chosen_by"), w.get("chosen_by"))),
                             e(w.get("design_consequence"))])
    return _section("appendix-config", _table("Answers that shaped the design", ["Question", "Your choice", "Source", "Design consequence"], rows))


def glossary_table(caption: str, terms) -> str:
    """The glossary table. The standalone report and a host skill's report both take it from here."""
    rows = "".join(f"<tr><td>{e(t)}</td><td>{e(m)}</td></tr>" for t, m in terms)
    return (f'<table class="glossary-table"><caption>{e(caption)}</caption>'
            f'<thead><tr><th scope="col">Term</th><th scope="col">Meaning</th></tr></thead><tbody>{rows}</tbody></table>')


def render_glossary(ctx: dict) -> str:
    return _section("appendix-glossary", glossary_table("Terms used in this report", GLOSSARY))


# The Bedrock data-retention posture (the third eligibility gate, ai-security-core.md Part 1/6).
# Fail-closed: the mode reads `unknown` when unset, and the block asserts only the retention_posture
# the design recorded — it never derives none-capability itself (authoritative in abuse-detection.html).
# No untrusted data reaches the literals; model ids from the design artifact are escaped with e().
_RETENTION_MODE_NOTE = {
    "none": "zero data retention (ZDR) required",
    "default": "the model's own default retention policy",
    "aws_review": "AWS-review retention (inside the AWS boundary)",
    "unknown": "not confirmed",
}
_RETENTION_POSTURE_NOTE = {
    "zdr_enforced": "runs under zero data retention (a none-capable target)",
    "trusted_program_exception": "kept via a trusted-access program (OpenAI ZDR / PSP / EFS / EDC)",
    "excluded_retention_required": "excluded — requires retention with no applicable program (staying on the source is recommended)",
    "aws_review_required": "retention applies, disclosed as aws_review",
}


def _retention_block(ctx: dict) -> str:
    """The data-retention posture, or "" when there is nothing to disclose (no Bedrock model, or no
    confirmed mode and no recorded posture). The mode comes from preferences.json and each target's
    posture from the design artifact; the block asserts only what the design recorded."""
    prefs = ctx["data"]["preferences.json"]
    arch = ctx["data"]["aws-design-ai.json"].get("ai_architecture") or {}
    rows = arch.get("bedrock_models") or []
    mode = _retention_mode(prefs)
    rollup = arch.get("retention_posture")
    postures = [(r.get("aws_model_id"), r.get("retention_posture")) for r in rows]
    if not rows or (mode == "unknown" and not rollup and not any(p for _, p in postures)):
        return ""
    lead = ("<strong>Bedrock data-retention posture</strong> — the third eligibility gate beside model access and "
            f"quota. The design was built for data-retention mode <code>{e(mode)}</code> ({_RETENTION_MODE_NOTE[mode]}).")
    if mode == "unknown":
        lead += " The mode was not confirmed, so no target was treated as running under zero data retention."
    elif mode != "none":
        lead += (" Retention is acceptable under this mode; whether a target is none-capable is model-specific and "
                 "authoritative in <code>abuse-detection.html</code>, not assumed here.")
    parts = [f"<p>{lead}</p>"]
    items = [f"<code>{e(aws_id)}</code>: {_RETENTION_POSTURE_NOTE.get(posture, 'not assessed for zero data retention')}"
             for aws_id, posture in postures]
    if items:
        parts.append(_ul(items))
    if rollup:
        parts.append(f"<p>Overall posture: {_RETENTION_POSTURE_NOTE.get(rollup, e(str(rollup)))}.</p>")
    detail = ("The Design summary (Step 8) and the generated migration README carry the full per-target detail"
              + (" and the mode / SCP enforcement setup." if mode == "none" else "."))
    parts.append(f"<p>{detail}</p>")
    return "\n".join(parts)


def render_security(ctx: dict) -> str:
    regimes = _regimes(ctx["data"]["preferences.json"])
    retention = _retention_block(ctx)
    if not regimes:
        # No compliance regime → generate-ai.py builds no guardrail/IAM posture, so render only the
        # regime-independent data-retention posture (clarify AQ2 is regime-independent). sections_for
        # keeps this section without a regime only when that block is non-empty.
        return _section("appendix-security", retention)
    generated = ctx["generated"]
    posture = ctx.get("guardrail") or {"created": False, "pinned": False}
    widen = [PII_REGIME_NOTE[r] for r in regimes if r in PII_REGIME_NOTE]
    pii = "managed-PII masking" + (f", widened for {_and(widen)}" if widen else "")
    if not generated:
        # Before Generate there is no artifact to read, so describe the posture the run will produce.
        guardrail_control = (
            f"A Bedrock Guardrail attached to every direct model call: content filters at the High threshold, prompt-attack "
            f"detection on input, and {pii}. The generated <code>setup_bedrock.sh</code> will create it before the IAM policy, so the "
            "policy can require it.")
        iam_control = (
            "Least-privilege IAM: <code>iam-policy.json</code> will pin the <code>bedrock:GuardrailIdentifier</code> condition on the "
            "<code>bedrock:InvokeModel</code> / Converse statement, so a call on that path that leaves the guardrail off is denied, and will grant "
            "<code>bedrock:ApplyGuardrail</code> on the guardrail alone. The condition reaches only the <code>bedrock:</code> inference path, "
            "so a <code>bedrock-mantle</code> (OpenAI-compatible) route is enforced in application code, not by IAM.")
    elif posture["pinned"] and posture.get("mixed"):
        # Mixed plan: iam-policy.json conditions some ARNs but also has a BedrockInvokeModelUnguarded
        # statement, so some routes are pinned (fail-closed) and some are not. The unconditioned set
        # can hold compat surfaces, embedding/reranking models, AND native routes whose foundation-
        # model ARN is shared with a compat route (sent in-band, not IAM-pinned). The appendix must
        # not claim every native call is pinned — it credits only the conditioned routes and says the
        # rest are enforced in app code, matching the Generate disclosures, so nothing is overstated.
        guardrail_control = (
            f"A Bedrock Guardrail pinned on the native <code>bedrock:InvokeModel</code> / Converse calls that "
            f"<code>iam-policy.json</code> conditions: content filters at the High threshold, prompt-attack detection on input, "
            f"and {pii}. The generated <code>setup_bedrock.sh</code> creates it before the IAM policy, so the policy can require it. "
            "Routes the condition does not reach — OpenAI-/Anthropic-compatible surfaces, embedding or reranking models, and any "
            "native route whose foundation-model ARN is shared with a compat route — apply it in application code with the "
            "<code>bedrock:ApplyGuardrail</code> API instead.")
        iam_control = (
            "Least-privilege IAM: <code>iam-policy.json</code> pins the <code>bedrock:GuardrailIdentifier</code> condition on the "
            "<code>bedrock:InvokeModel</code> / Converse statement for the routes it conditions, so a call on that path that leaves "
            "the guardrail off is denied, and grants <code>bedrock:ApplyGuardrail</code> on the guardrail alone. The routes it leaves "
            "unconditioned — compat surfaces, embeddings, and any native model also reached through a compat surface — are "
            "enforced in application code, not by IAM.")
    elif posture["pinned"]:
        guardrail_control = (
            f"A Bedrock Guardrail attached to every direct model call: content filters at the High threshold, prompt-attack "
            f"detection on input, and {pii}. The generated <code>setup_bedrock.sh</code> creates it before the IAM policy, so the "
            "policy can require it.")
        iam_control = (
            "Least-privilege IAM: <code>iam-policy.json</code> pins the <code>bedrock:GuardrailIdentifier</code> condition on the "
            "<code>bedrock:InvokeModel</code> / Converse statement, so a call on that path that leaves the guardrail off is denied, and grants "
            "<code>bedrock:ApplyGuardrail</code> on the guardrail alone. The condition reaches only the <code>bedrock:</code> inference path, "
            "so a <code>bedrock-mantle</code> (OpenAI-compatible) route is enforced in application code, not by IAM.")
    elif posture["created"]:
        # The guardrail exists, but iam-policy.json pins no route: every runtime model is reached
        # through an OpenAI-/Anthropic-compatible surface, or is a native model whose only
        # foundation-model ARN is shared with such a route, so the bedrock:GuardrailIdentifier
        # condition cannot be applied to any ARN. A native route among them still sends the guardrail
        # in-band, but IAM enforces none of them.
        guardrail_control = (
            f"A Bedrock Guardrail: content filters at the High threshold, prompt-attack detection on input, and {pii}. "
            "The generated <code>setup_bedrock.sh</code> creates it, and the application applies it with the "
            "<code>bedrock:ApplyGuardrail</code> API — <code>iam-policy.json</code> pins no route, because every runtime model is "
            "reached through an OpenAI-/Anthropic-compatible surface, shares its foundation-model ARN with one, or is an embedding "
            "/ reranking model that cannot carry a guardrail, so the <code>bedrock:GuardrailIdentifier</code> condition cannot be applied.")
        iam_control = (
            "Least-privilege IAM: <code>iam-policy.json</code> scopes the role to the specific model ARNs and grants "
            "<code>bedrock:ApplyGuardrail</code> on the guardrail, but does <strong>not</strong> pin the "
            "<code>bedrock:GuardrailIdentifier</code> condition: no model ARN can carry it — each is a compat surface, a native "
            "model whose only ARN is shared with a compat route, or an embedding / reranking model — so the guardrail is enforced "
            "in application code, not by IAM.")
    else:
        # Mantle-only: every route is a bedrock-mantle (OpenAI-compatible) target, so no guardrail is generated.
        guardrail_control = (
            f"A Bedrock Guardrail (content filters at the High threshold, prompt-attack detection on input, and {pii}) is "
            "<strong>not</strong> generated for this run: every route uses the <code>bedrock-mantle</code> (OpenAI-compatible) path, "
            "which cannot carry a guardrail in-band. Create one and apply it in application code with the "
            "<code>bedrock:ApplyGuardrail</code> API.")
        iam_control = (
            "Least-privilege IAM: <code>iam-policy.json</code> scopes the role to the specific model ARNs. The "
            "<code>bedrock-mantle</code> path cannot be IAM-forced, so there is no <code>bedrock:GuardrailIdentifier</code> condition "
            "to pin; enforce the guardrail in application code.")
    controls = [
        guardrail_control,
        iam_control,
        "Model-invocation logging to CloudWatch Logs or S3 under a customer-managed KMS key: the logs keep the original request "
        "and response that Guardrail masking does not redact.",
        "A <code>bedrock-runtime</code> VPC interface endpoint (PrivateLink) where the regime needs a private data plane.",
    ]
    cost = ("Beyond token inference, this posture adds operating cost: Bedrock Guardrails bill per 1,000 text units (word "
            "filters and regex PII matching are free), plus the per-Availability-Zone cost of any <code>bedrock-runtime</code> "
            "VPC endpoint, model-invocation logging, and the KMS key. ") + (
        "The migration README's hardening section gives the rates and the request-volume and text-length assumption behind the "
        "figure." if generated else
        "Generate the migration artifacts for the costed breakdown — the rates and the request-volume assumption — in the README.")
    intro = (f"Your compliance answer ({_and([e(r) for r in regimes])}) calls for hardening the Bedrock integration beyond the "
             "model swap. These controls follow the data classification; the design added none the regime does not need.")
    mapping = ("Framework mapping: each control above maps to NIST AI RMF functions and ISO/IEC 42001 clauses — the Bedrock "
               "Guardrail to Manage and Measure (ISO/IEC 42001 clause 8 and Annex A.6.2); least-privilege IAM to Govern and Manage "
               "(clause 8); model-invocation logging under a customer-managed KMS key to Measure and Govern (clause 9.1 and Annex "
               "A.6.2); and the <code>bedrock-runtime</code> VPC endpoint to Manage (clause 8 and Annex A.6.2). It is governance "
               "guidance, not an ISO/IEC 42001 certification or a NIST AI RMF profile, which are organizational programs beyond "
               "this assessment.")
    body = f"<p>{intro}</p>\n{_ul(controls)}\n<p>{cost}</p>\n<p>{mapping}</p>"
    if retention:
        body += f"\n{retention}"
    return _section("appendix-security", body)


# EU AI Act posture (Part 7 of ai-security-core.md). Rendered only when design_constraints.ai_regime applies.
# No untrusted data reaches this section, so the literals carry their own intentional <code>/<strong> markup.
def render_ai_regime(ctx: dict) -> str:
    prefs = ctx["data"]["preferences.json"]
    regime = _ai_regime(prefs)
    tier, generated = regime["eu_ai_act_tier"], ctx["generated"]
    # A security posture (guardrail + invocation logging) is set up only when a compliance regime
    # was selected (Q1.5) — the same signal that keeps the security appendix. When it was not, a
    # high-risk run has no logging destination to extend, so the retention obligation becomes a
    # step the user must take rather than a description of a posture that does not exist.
    has_posture = bool(_regimes(prefs))
    intro = ("Your EU AI Act answer classifies this workload, so the report carries the obligations below. This is a "
             "regulatory posture informed by the NIST AI RMF (Govern, Map, Measure, Manage) and the ISO/IEC 42001 "
             "management-system clauses, not legal advice: you remain responsible for "
             "the classification and any conformity assessment.")
    if tier == "high_risk":
        card = ("<code>ai-system-card.md</code> in the migration folder records" if generated
                else "an <code>ai-system-card.md</code> artifact (generate the migration artifacts) will record")
        logging_control = (
            "Logging retention: the Bedrock model-invocation logs are kept for the AI Act record-keeping window — at least "
            "six months (Art. 19), longer where sectoral law requires — on the KMS-encrypted, IAM-restricted destination of "
            "the security posture." if has_posture else
            "Logging retention: no compliance regime was selected, so the migration configures no invocation-logging posture. "
            "Enable Bedrock model-invocation logging to a KMS-encrypted, IAM-restricted destination and keep the logs for at "
            "least six months (Art. 19), longer where sectoral law requires — this is a step you must take.")
        controls = [
            logging_control,
            "Data residency (Map / Manage): Bedrock cross-region inference can route a request to another AWS Region. Where the "
            "design selects an out-of-boundary cross-region inference profile, pin an in-Region model id or an in-boundary geo "
            "inference profile — or disable cross-region inference — so processing stays in one Region. The design flags this in "
            "its regional warnings when it occurs, and the AI Act record-keeping window (Art. 19) favors single-Region processing.",
            "Human oversight (Art. 14): a reviewer who can interpret the output, override it, and halt the system must be "
            "documented and operational before go-live. Bedrock does not provide this; it is an application control.",
            "Risk-management system (Art. 9): maintain a continuous identify, evaluate, mitigate and monitor process over the "
            "lifecycle, evidenced by the safety eval and the invocation logs.",
            f"System card: {card} the intended purpose, the data processed, known limitations, the oversight measure, and the "
            "model and guardrail configuration — the seed of the Art. 11 technical documentation, not a substitute for it.",
            "Conformity assessment (Art. 43): outside this assessment, and the procedure depends on the use — most high-risk "
            "uses (Annex III points 2–8) take the internal-control route (Annex VI, no notified body), while biometrics "
            "(point 1) may require a notified body. Check which applies and engage your AWS account team and/or an EU AI Act "
            "conformity-assessment partner; this skill does not perform it.",
        ]
        body = f'<p>{e(intro)} This workload is <strong>high-risk</strong>.</p>\n{_ul(controls)}'
    elif tier == "limited":
        controls = [
            "AI-interaction notice (Art. 50(1)): tell people they are interacting with an AI system, unless it is obvious "
            "from the context. This is separate from the AI-generated-content disclosure below.",
            "Transparency (Art. 50(2)/(4)): end users must be told the content is AI-generated. Surface the disclosure in "
            "the product interface; the migration README carries it as a step for the client code.",
            "Output marking: where the target model supports a machine-readable watermark or provenance metadata, enable it; "
            "where it does not, the disclosure stays a product-interface obligation on the application.",
        ]
        body = f'<p>{e(intro)} This workload is <strong>limited-risk</strong>.</p>\n{_ul(controls)}'
    else:
        body = (f'<p>{e(intro)} This workload is <strong>minimal-risk</strong>: no extra EU AI Act obligations apply. '
                "Re-classifying is your duty if the use changes — a new regulated decision, biometric use, or EU market "
                "placement can move it into a higher tier.</p>")
    return _section("appendix-ai-regime", body)


RENDERERS = {"decision-summary": render_decision, "exec-share": render_share, "exec-assumptions": render_assumptions,
             "exec-optimization": render_optimization, "exec-risks": render_risks, "exec-access": render_access,
             "appendix-ai": render_ai,
             "appendix-artifacts": render_artifacts, "appendix-security": render_security, "appendix-ai-regime": render_ai_regime,
             "appendix-config": render_config, "appendix-glossary": render_glossary}


def sections_for(ctx: dict) -> list[str]:
    opps = ctx["data"]["estimation-ai.json"]["optimization_opportunities"]
    prefs = ctx["data"]["preferences.json"]
    regimes = _regimes(prefs)
    drop = ({"exec-optimization"} if not opps else set()) \
        | ({"appendix-security"} if not regimes and not _retention_block(ctx) else set()) \
        | ({"appendix-ai-regime"} if not _ai_regime(prefs)["applies"] else set())
    return [s for s in SECTIONS if s not in drop]


def digest(document: str) -> str:
    return hashlib.sha256(DIGEST_META.sub('<meta name="bma-report-digest" content="">', document, count=1).encode("utf-8")).hexdigest()


def _render_section(sid: str, ctx: dict, renderer=None) -> str:
    try:
        return (renderer or RENDERERS[sid])(ctx)
    except (AttributeError, KeyError, TypeError, ValueError, IndexError) as exc:
        raise ReportError("report_render_failed", f"{sid}: {SECTION_INPUTS[sid]} has a shape the report cannot read "
                                                  f"({type(exc).__name__}: {exc})")


def render(ctx: dict) -> str:
    ids = sections_for(ctx)
    frag = {sid: _render_section(sid, ctx) for sid in ids}
    toc = '<nav class="toc" aria-label="Contents"><h2>Contents</h2>' + _ul([f'<a href="#{sid}">{e(TITLES[sid])}</a>' for sid in ids]) + "</nav>"
    est = ctx["data"]["estimation-ai.json"]
    execs = "\n".join(frag[s] for s in ids if s.startswith("exec-"))
    appendix = "\n".join(frag[s] for s in ids if s.startswith("appendix-"))
    doc = (f'<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
           f'<meta name="viewport" content="width=device-width, initial-scale=1">\n'
           f'<meta name="bma-report-run" content="{e(ctx["migration_id"])}">\n<meta name="bma-report-digest" content="">\n'
           f"<title>Amazon Bedrock migration assessment</title>\n<style>\n{CSS}\n</style>\n</head>\n<body>\n<main class=\"report\">\n"
           f"<header><h1>Amazon Bedrock migration assessment</h1><p>Run <code>{e(ctx['migration_id'])}</code>, estimate of "
           f"{e(est.get('timestamp'))}.</p></header>\n{frag['decision-summary']}\n{toc}\n{execs}\n"
           f'<div class="appendix-header"><h2>Technical appendix</h2></div>\n{appendix}\n'
           "<footer><p>This report is a draft for review. Every cost is an estimated monthly figure: Bedrock and source figures use list "
           "prices, and the current cost is measured spend when usage was measured. Confirm them in the AWS Pricing Calculator before "
           "any commitment.</p></footer>\n</main>\n</body>\n</html>\n")
    return doc.replace('<meta name="bma-report-digest" content="">', f'<meta name="bma-report-digest" content="{digest(doc)}">', 1)


def _target(run_dir: Path, report: str = REPORT) -> Path:
    path = run_dir / report
    if path.is_symlink() or (path.exists() and not path.is_file()):
        raise ReportError("report_target_invalid", f"{report} is a symlink or not a regular file; remove it and run write again")
    return path


def existing(run_dir: Path, report: str = REPORT) -> dict | None:
    path = _target(run_dir, report)
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ReportError("report_unreadable", f"{report}: {exc}")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    meta = DIGEST_META.search(text) if text is not None else None
    return {"sha256": hashlib.sha256(raw).hexdigest(), "text": text,
            "written_by_this_skill": bool(meta and meta.group(1) == digest(text))}


def plan(run_dir: Path) -> dict:
    ctx = gather(run_dir)
    document = render(ctx)
    prior = existing(run_dir)
    result = {"ok": True, "report": REPORT, "generated": ctx["generated"], "inputs": ctx["inputs"], "sections": sections_for(ctx)}
    if prior is None:
        return {**result, "state": "absent", "sha256": None, "current": False}
    return {**result, "state": "unchanged" if prior["written_by_this_skill"] else "edited", "sha256": prior["sha256"],
            "current": prior["text"] == document}


def _replace(run_dir: Path, data: bytes, unchanged_since: bytes | None = None, report: str = REPORT) -> None:
    """Write the report through a temporary file. With unchanged_since, refuse when the report no longer holds those bytes."""
    try:
        fd, tmp = tempfile.mkstemp(dir=run_dir, prefix=f".{report}.", suffix=".tmp")
    except OSError as exc:
        raise ReportError("report_write_failed", f"cannot create a file in the run directory: {exc}")
    try:
        with os.fdopen(fd, "wb") as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        target = _target(run_dir, report)
        if unchanged_since is not None and (not target.is_file() or target.read_bytes() != unchanged_since):
            raise ReportError("report_hash_mismatch", f"{report} changed while the block was being written; run the command again")
        os.replace(tmp, run_dir / report)
    except OSError as exc:
        Path(tmp).unlink(missing_ok=True)
        raise ReportError("report_write_failed", f"{report}: {exc}")
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write(run_dir: Path, expected: str | None) -> dict:
    ctx = gather(run_dir)
    document = render(ctx)
    prior = existing(run_dir)
    if prior is None and expected is not None:
        raise ReportError("report_hash_unexpected", f"--expected-sha256 was given but {REPORT} does not exist; run plan again")
    if prior is not None and expected is None:
        raise ReportError("report_exists", f"{REPORT} exists; run plan and pass its sha256 as --expected-sha256 to replace it")
    if prior is not None and prior["sha256"] != expected.lower():
        raise ReportError("report_hash_mismatch", f"{REPORT} changed since plan read it (sha256 {prior['sha256']}); run plan again")
    _replace(run_dir, document.encode("utf-8"))
    return {"ok": True, "written": REPORT, "sha256": hashlib.sha256(document.encode("utf-8")).hexdigest(),
            "replaced": prior is not None, "sections": sections_for(ctx)}


def check(run_dir: Path) -> dict:
    ctx = gather(run_dir)
    prior = existing(run_dir)
    if prior is None:
        raise ReportError("report_not_found", f"{REPORT} is not in the run directory; run write")
    if prior["text"] is None:
        return {"ok": False, "errors": [{"code": "report_edited", "detail": f"{REPORT} is not UTF-8, so this skill did not write it"}]}
    text, fresh = prior["text"], render(ctx)
    if text == fresh:
        return {"ok": True, "sha256": prior["sha256"], "sections": sections_for(ctx)}
    if prior["written_by_this_skill"]:
        return {"ok": False, "errors": [{"code": "report_stale",
                                         "detail": "an input artifact changed after the report was written; run plan and write"}]}
    errors = []
    counts: dict[str, int] = {}
    for m in SECTION_OPEN.finditer(text):
        counts[m.group(2)] = counts.get(m.group(2), 0) + 1
    for sid in sections_for(ctx):
        if counts.get(sid, 0) == 0:
            errors.append({"code": "report_section_missing", "detail": f'<section id="{sid}"> is missing'})
        elif counts[sid] > 1:
            errors.append({"code": "report_section_duplicate", "detail": f'<section id="{sid}"> appears {counts[sid]} times'})
    nav = TOC_HREF.search(text)
    for href in re.findall(r'href="#([^"]+)"', nav.group(1)) if nav else []:
        if href not in counts:
            errors.append({"code": "report_toc_broken", "detail": f'the contents link #{href} has no matching section'})
    if not nav:
        errors.append({"code": "report_toc_broken", "detail": '<nav class="toc"> is missing'})
    if not errors:
        errors.append({"code": "report_edited", "detail": f"{REPORT} was changed after this skill wrote it, or another tool wrote it"})
    return {"ok": False, "errors": errors}


def _section_open(sid: str) -> re.Pattern:
    return re.compile(rf"<section\b[^>]*\bid=([\"']){sid}\1[^>]*>", re.I)


def _live(pattern: re.Pattern, text: str, start: int = 0) -> list[re.Match]:
    """The pattern's matches outside comments and script, style and template subtrees."""
    inert = [m.span() for m in INERT.finditer(text)]
    return [m for m in pattern.finditer(text, start) if not any(a <= m.start() < b for a, b in inert)]


def _contents(pattern: re.Pattern, text: str) -> list[re.Match]:
    """The pattern's live matches inside the contents list: <nav class="toc"> when the report has one, else the whole report.
    A link to the section from the body of the report is not a contents entry."""
    spans = [m.span() for m in _live(HOST_TOC, text)]
    return [m for m in _live(pattern, text) if not spans or any(a <= m.start() < b for a, b in spans)]


def _place(text: str, block: str) -> tuple[str, bool]:
    """Put the block under the appendix-ai heading, creating the section when the report has none, and add the contents link
    before the appendix-artifacts entry when the contents list has none. The second value says whether the list links to the section."""
    opens = _live(HOST_SECTION_OPEN, text)
    if len(opens) > 1:
        raise ReportError("report_section_duplicate", f'<section id="appendix-ai"> appears {len(opens)} times')
    if opens:
        at = opens[0].end()
        close = next((m.start() for m in _live(SECTION_CLOSE, text, at)), len(text))
        at = next((m.end() for m in _live(HEADING_CLOSE, text, at) if m.end() <= close), at)
        if text[at:at + 1] == "\n":
            at += 1
        text = text[:at] + block + "\n" + text[at:]
    else:
        section = f'<section id="appendix-ai">\n<h2>{e(HOST_HEADING)}</h2>\n{block}\n</section>\n'
        found = [m.start() for sid in ("appendix-artifacts", "appendix-config") for m in _live(_section_open(sid), text)[:1]]
        at = found[0] if found else next((i for i in (text.find("</main>"), text.find("</body>")) if i != -1), len(text))
        text = text[:at] + section + text[at:]
    entry = _contents(HOST_NEXT_LINK, text)
    if entry and not _contents(HOST_LINK, text):
        item, at = f'<li><a href="#appendix-ai">{e(HOST_HEADING)}</a></li>', entry[0].start()
        line = text.rfind("\n", 0, at) + 1
        if text[line:at].strip(" \t"):
            text = text[:at] + item + text[at:]  # the entry shares its line with other markup
        else:
            text = text[:line] + text[line:at] + item + "\n" + text[line:]
    return text, bool(_contents(HOST_LINK, text))


def _append(text: str, sid: str, block: str) -> str | None:
    """Put the block at the end of the section, after everything the host wrote there. None when the report has no such section.
    The block goes on its own line above the closing tag, so removing it and placing it again gives the same bytes."""
    opens = _live(_section_open(sid), text)
    if len(opens) > 1:
        raise ReportError("report_section_duplicate", f'<section id="{sid}"> appears {len(opens)} times')
    close = next((m.start() for m in _live(SECTION_CLOSE, text, opens[0].end())), None) if opens else None
    if close is None:
        return None
    line = text.rfind("\n", 0, close) + 1
    if not text[line:close].strip(" \t"):
        return text[:line] + block + "\n" + text[line:]
    return text[:close] + "\n" + block + "\n" + text[close:]  # the closing tag shares its line with other markup


def _visible(fragment: str) -> str:
    """The text a reader sees: no comments, scripts or styles, no tags, entities decoded, whitespace folded."""
    return " ".join(html.unescape(re.sub(r"<[^>]*>", " ", INERT.sub(" ", fragment))).split())


def glossary_terms(text: str) -> list[tuple[str, str]]:
    """The glossary terms the report uses and the host's own glossary rows do not define. `text` holds no glossary block."""
    seen = _visible(text)
    opens = _live(_section_open(KINDS["glossary"][1]), text)
    close = next((m.start() for m in _live(SECTION_CLOSE, text, opens[0].end())), len(text)) if opens else 0
    # A row inside a comment or a <template> defines nothing for the reader, so it does not keep a term out of the block.
    defined = [_visible(cell) for cell in GLOSSARY_ROW.findall(INERT.sub(" ", text[opens[0].end():close]))] if opens else []
    return [(term, meaning) for term, meaning in GLOSSARY
            if re.search(GLOSSARY_MATCH[term], seen, re.I) and not any(re.search(GLOSSARY_MATCH[term], cell, re.I) for cell in defined)]


def report_sha(text: str) -> str:
    """The SHA-256 the glossary block records for the rest of the report, with line endings folded as a text-mode read folds them."""
    return _sha(text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8"))


def host_section(run_dir: Path, decision: bool = False) -> dict:
    """Write the AI blocks into a host skill's report, from the files the handoff accepted: the appendix tables, the risks group
    and the glossary terms into migration-report.html, or with `decision` the risks group into decision-report.html."""
    report = DECISION_REPORT if decision else REPORT
    kinds = ("risks",) if decision else ("appendix", "risks", "glossary")
    none = {"ok": True, "state": "no_ai_track", "report": report}
    if not (run_dir / HANDOFF).is_file() or not any((run_dir / name).is_file() for name in HOST_INPUTS):
        return none
    try:
        handoff = json.loads((run_dir / HANDOFF).read_bytes().decode("utf-8"))
    except (OSError, ValueError, RecursionError) as exc:
        raise ReportError("handoff_unreadable", f"{HANDOFF}: {exc}")
    if not isinstance(handoff, dict):
        raise ReportError("handoff_unreadable", f"{HANDOFF} is not a JSON object")
    if handoff.get("status") == "deferred":
        return none
    accepted = handoff.get("artifacts")
    data, raws, inputs = {}, [], {}
    # generation-ai.json feeds the risks group only when the handoff recorded it, so a stray copy in the directory is never rendered.
    for name in HOST_INPUTS + ((GENERATION,) if isinstance(accepted, dict) and GENERATION in accepted else ()):
        data[name], raw = _read(run_dir, name)
        inputs[name] = _sha(raw)
        if not isinstance(accepted, dict) or accepted.get(name) != inputs[name]:
            raise ReportError("artifact_changed", f"{name} is not the copy {HANDOFF} recorded; run the handoff's accept step again")
        raws.append(raw)
    blocks = {"risks": kind_block("risks", _render_section("exec-risks", {"data": data}, host_risks),
                                  [("aws-design-ai", inputs[HOST_INPUTS[0]]), ("generation-ai", inputs.get(GENERATION, "none"))])}
    if not decision:
        blocks["appendix"] = host_block(raws[0], raws[1], _render_section("appendix-ai", {"data": data}, ai_body))
    path = _target(run_dir, report)
    try:
        before = path.read_bytes()
        text = before.decode("utf-8")
    except FileNotFoundError:
        raise ReportError("report_not_found", f"{report} is not in the run directory; the host skill writes it first")
    except (OSError, UnicodeDecodeError) as exc:
        raise ReportError("report_unreadable", f"{report}: {exc}")
    result, removed = text, 0
    for kind in kinds:
        result, count = KIND_BLOCK[kind].subn("", result)
        removed += count
        if f'<div class="{KINDS[kind][0]}"' in result:
            raise ReportError("report_block_malformed", f"{report} holds an {KINDS[kind][2]} block with no closing tag inside its "
                                                        "section; remove the block's remains by hand or write the report again")
    linked = None
    if not decision:
        result, linked = _place(result, blocks["appendix"])
    written = {}
    placed = _append(result, KINDS["risks"][1], blocks["risks"])
    if placed is not None:
        result, written["risks"] = placed, {"state": "written", "block_sha256": _body_sha(blocks["risks"])}
    else:
        written["risks"] = {"state": "no_section"}
    if not decision:
        # The glossary goes last: its terms and its hash both come from the report as it stands with the other blocks in place.
        terms = glossary_terms(result)
        body = glossary_table(GLOSSARY_CAPTION, terms) if terms else ""
        probe = _append(result, KINDS["glossary"][1], kind_block("glossary", body, [("report", "")]))
        if probe is not None:
            blocks["glossary"] = kind_block("glossary", body, [("report", report_sha(KIND_BLOCK["glossary"].sub("", probe)))])
            result = _append(result, KINDS["glossary"][1], blocks["glossary"])
            written["glossary"] = {"state": "written", "block_sha256": _body_sha(blocks["glossary"]), "terms": [t for t, _ in terms]}
        else:
            written["glossary"] = {"state": "no_section"}
    if result == text:
        state = "unchanged"
    else:
        _replace(run_dir, result.encode("utf-8"), before, report)
        state = "replaced" if removed else "inserted"
    out = {"ok": True, "state": state, "report": report}
    if not decision:
        out["block_sha256"] = _body_sha(blocks["appendix"])
    out["inputs"] = inputs
    if not decision:
        out["contents_link"] = linked
    return {**out, "blocks": written}


def _body_sha(block: str) -> str:
    return _sha(block.split("\n", 1)[1].rsplit("\n", 1)[0].encode("utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "write", "check", "host-section"))
    parser.add_argument("run_dir", type=Path, help="the $MIGRATION_DIR with a completed Estimate; for host-section, the host skill's "
                                                    "$MIGRATION_DIR, which holds its report and the AI files the handoff accepted")
    parser.add_argument("--expected-sha256", help="for write: the sha256 plan reported for the existing report")
    parser.add_argument("--decision", action="store_true", help="for host-section: write the AI migration risks group into "
                                                                "decision-report.html instead of the blocks in migration-report.html")
    args = parser.parse_args(argv)
    if args.decision and args.command != "host-section":
        parser.error("--decision applies to host-section only")
    try:
        if args.command == "plan":
            result = plan(args.run_dir)
        elif args.command == "write":
            result = write(args.run_dir, args.expected_sha256)
        elif args.command == "host-section":
            result = host_section(args.run_dir, args.decision)
        else:
            result = check(args.run_dir)
    except ReportError as exc:
        result = {"ok": False, "error": exc.code, "detail": exc.detail}
    print(json.dumps(result, indent=2))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
