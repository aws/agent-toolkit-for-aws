#!/usr/bin/env python3
"""Validate migration-report.html completeness after Generate phase.

Checks required section IDs, TOC anchor integrity, minimum appendix content,
artifact-derived cost markers, and customer-facing readability rules. With
--migration-dir, a run whose AI track bedrock-migration-assessment ran must
carry that skill's AI appendix block, unedited and current. Exit 0
on PASS, 1 on FAIL.

Usage:
  python3 validate-migration-report.py /path/to/migration-report.html
  python3 validate-migration-report.py report.html \\
      --estimation-infra estimation-infra.json \\
      --estimation-ai estimation-ai.json

Script location: this file lives at
  plugins/aws-startup-advisor/scripts/validate-migration-report.py
Agents should invoke it via Path(__file__) resolution or:
  python3 "$(dirname ...)/scripts/validate-migration-report.py" ...
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import re
import sys
from html import unescape
from html.parser import HTMLParser
from pathlib import Path

# Plugin root: plugins/aws-startup-advisor/
PLUGIN_ROOT = Path(__file__).resolve().parent.parent

REQUIRED_SECTION_IDS = [
    "decision-summary",
    "exec-assumptions",
    "exec-services",
    "exec-costs",
    "exec-timeline",
    "exec-risks",
    "appendix-services",
    "appendix-costs",
    "appendix-steps",
    "appendix-artifacts",
]

# Decision mode (decision-report.html rendered at the post-Estimate Decision
# gate, choice A): executive sections + CTA only — appendices are forbidden
# because no Generate artifacts exist yet.
DECISION_REQUIRED_SECTION_IDS = [
    "decision-summary",
    "exec-assumptions",
    "exec-services",
    "exec-costs",
    "exec-timeline",
    "exec-risks",
    "decision-cta",
]

# AI-only mode (migration-report.html for an app-code-only / AI-workload repo with
# NO infrastructure track — no aws-design.json / estimation-infra.json / terraform/).
# The report is rendered from the AI artifacts (ai-workload-profile.json,
# aws-design-ai.json, estimation-ai.json, generation-ai.json) so it MUST NOT require
# the infra executive/appendix sections (exec-services, exec-costs, appendix-costs,
# appendix-services, appendix-steps) that an AI-only run cannot populate. It still
# requires the decision core, the assumptions panel, the risk panel, and the AI
# appendices so the customer always receives a structured report, never a stub.
AI_ONLY_REQUIRED_SECTION_IDS = [
    "decision-summary",
    "exec-assumptions",
    "exec-risks",
    "appendix-ai",
    "appendix-artifacts",
    "appendix-config",
    "appendix-glossary",
]

OPTIONAL_SECTION_IDS = [
    "exec-share",
    "exec-tco",
    "exec-architecture",
    "exec-security-teaser",
    "exec-optimization",
    "what-if-scenarios",
    "appendix-ai",
    "appendix-config",
    "appendix-security",
    "appendix-security-gap",
    "appendix-assumptions",
    "appendix-optimization",
    "appendix-glossary",
]

# Skill profiles: an explicit `--profile` opt-in for a skill whose report contract
# differs in SHAPE from the gcp-derived default (heroku-to-aws is a PaaS source:
# it adds exec-share, developer-workflow and an always-rendered optimization pair
# in full mode). A profile replaces the per-mode required-section set and names,
# each with a one-line reason, the default checks it switches off.
# Without --profile nothing here is consulted, so gcp-to-aws / azure-to-aws /
# render-to-aws / bedrock-migration-assessment behave exactly as before.
# "not_required" is documentary: those IDs are simply absent from the sets; the
# dict records WHY each PaaS omission is deliberate. "skip" names the checks
# validate_report() guards on; heroku skips none — every vocabulary difference
# was converged on the shared contract.
SKILL_PROFILES: dict[str, dict] = {
    "heroku": {
        "required_sections": {
            "full": [
                "decision-summary",
                "exec-share",
                "exec-services",
                "exec-costs",
                "exec-optimization",
                "developer-workflow",
                "exec-timeline",
                "exec-risks",
                "exec-assumptions",
                "appendix-services",
                "appendix-costs",
                "appendix-optimization",
                "appendix-artifacts",
                "appendix-config",
                "appendix-security",
                "appendix-assumptions",
                "appendix-glossary",
            ],
            "decision": [
                "decision-summary",
                "exec-share",
                "exec-services",
                "exec-costs",
                "developer-workflow",
                "exec-timeline",
                "exec-risks",
                "exec-assumptions",
                "decision-cta",
            ],
        },
        "not_required": {
            "appendix-steps": "cutover procedure stays in MIGRATION_GUIDE.md",
            "appendix-security-gap": "no source-cloud security posture to gap-compare on a PaaS",
        },
        "skip": {},
    },
    # bedrock-migration-assessment's AI-only report adds one Bedrock-specific executive section,
    # exec-access (the model-access go-live gate, rendered by skills/.../report-ai.py render_access).
    # It is scoped here, to the ai_only mode under `--profile bedrock`, rather than added to the shared
    # AI_ONLY_REQUIRED_SECTION_IDS: exec-access is not part of the cloud-agnostic decision core, and the
    # other skills' ai_only reports (azure-to-aws, for one) neither render nor need it.
    "bedrock": {
        "required_sections": {
            "ai_only": [*AI_ONLY_REQUIRED_SECTION_IDS, "exec-access"],
        },
        "not_required": {},
        "skip": {},
    },
}

FORBIDDEN_PATTERNS = [
    (r"\[placeholder\]", "placeholder text"),
    (r"\bTODO\b", "TODO marker"),
]

# Customer-facing readability rules (enforced unless --no-readability).
# These move the de-jargoning and no-numbering conventions from "example in the
# fixture" to "enforced gate", so a stray internal scoring trace or a patched
# "Section 0/1b" heading fails the report instead of silently shipping.
READABILITY_PATTERNS = [
    (
        r"(?<![-_])\bTCO\b|Total\s+Cost\s+of\s+Ownership",
        'misleading ownership-cost label ("TCO") — use "estimated AWS monthly '
        'run rate"; the report does not price staffing or operating labor',
    ),
    (
        r"Rubric:",
        'internal scoring trace ("Rubric:") — drop it or gate behind a '
        '<details> "Why this mapping?" block',
    ),
    (
        r"\d+\s*(?:–|-|to)\s*\d+\s*(?:engineering\s+|effort\s+)?hours\b",
        "effort-hours range — the plugin has no calibrated effort data and "
        "hour figures get pasted into budgets; communicate time as stage "
        "sequence + duration drivers (migration-complexity.md § Provenance)",
    ),
    (
        r"(?<!uncalibrated\):\s)(?<!uncalibrated\): )\b\d+\s*(?:–|-|to)\s*\d+\+?\s*weeks\b",
        'bare week-range estimate — durations are uncalibrated; either drop it '
        'or label it "Legacy planning heuristic (uncalibrated): N–M weeks"',
    ),
    (
        r"Section\s+0\b",
        'literal "Section 0" heading — drop numeric "Section N" prefixes from '
        "customer-facing headings; let the table of contents carry structure",
    ),
    (
        r"<h[1-6][^>]*>\s*Section\s+\d+[a-z]?\s*[—-]",
        'numbered "Section N —" heading — drop numeric prefixes from headings; '
        "let the table of contents carry structure",
    ),
    (
        r"\b(?:very|significantly|extremely|vastly)\b",
        "vague intensifier (very/significantly/extremely/vastly) — quantify the "
        'claim from artifact data instead ("-32% ($497/mo lower)"), or drop it',
    ),
    (
        r"\b\d{1,2}/\d{1,2}/\d{4}\b",
        "slash-format date (N/N/YYYY reads differently across locales) — use "
        "ISO YYYY-MM-DD for all dates",
    ),
]

# Visual readability contract for generated reports. This intentionally checks
# structural CSS capabilities rather than pixel-perfect declarations: agents
# may refine colors and spacing, but they must not regress to unboxed prose on
# a plain white page or uneven inline-block metric cards.
VISUAL_CONTRACT_CHECKS = [
    (
        r"body\s*\{[^}]*background\s*:\s*(?:var\([^)]*\)|#f6f8fa)",
        "body must use a contrasting page background",
    ),
    (
        r"\.(?:report|container)\s*\{[^}]*max-width\s*:",
        "report shell must constrain line length with max-width",
    ),
    (
        r"section\s*\{[^}]*background\s*:[^;}]+;?[^}]*border\s*:[^;}]+;?"
        r"[^}]*border-radius\s*:",
        "sections must render as bordered surface cards",
    ),
    (
        r"\.metrics\s*\{[^}]*display\s*:\s*grid[^}]*grid-template-columns\s*:",
        "executive metrics must use a responsive CSS grid",
    ),
    (
        r"\.metric\s*\{[^}]*border\s*:[^;}]+;?[^}]*border-radius\s*:",
        "metric cards must have a bordered card treatment",
    ),
    (
        r"\.verdict\s*\{[^}]*background\s*:[^;}]+;?[^}]*border\s*:",
        "recommendation must have a visually distinct callout treatment",
    ),
    (
        r"\.savings\s*\{[^}]*color\s*:",
        "supported savings values must have a reusable visual treatment",
    ),
    (
        r"\.appendix-header\s*\{",
        "full/decision shared shell must define an appendix divider",
    ),
    (
        r":focus-visible\s*\{",
        "keyboard focus must be visibly styled",
    ),
    (
        r"@media\s*\([^)]*max-width\s*:\s*700px[^)]*\)",
        "mobile readability breakpoint (700px) is required",
    ),
    (
        r"@media\s+print\s*\{",
        "print-specific styling is required",
    ),
]

# Executive-flow sections must speak the reader's language, not the system's.
# Artifact filenames and Terraform resource IDs are internal build vocabulary —
# they belong in the technical appendices, not the executive summary. (Enforced
# unless --no-readability.)
EXEC_SECTION_IDS = (
    "decision-summary",
    "exec-share",
    "exec-tco",
    "exec-services",
    "exec-costs",
    "exec-architecture",
    "exec-security-teaser",
    "exec-optimization",
    "what-if-scenarios",
    "exec-timeline",
    "exec-risks",
    "exec-access",
)

ARTIFACT_FILENAME_RE = re.compile(r"\b[a-z0-9][a-z0-9_-]*\.json\b", re.IGNORECASE)
TERRAFORM_RESOURCE_RE = re.compile(r"\baws_[a-z0-9_]+\.[a-z0-9_]+\b")

APPENDIX_STUB_PATTERNS = [
    re.compile(
        r'<section[^>]*id="appendix-costs"[^>]*>.*?Full artifacts:\s*<code>estimation-infra\.json</code>',
        re.DOTALL | re.IGNORECASE,
    ),
    re.compile(
        r'<section[^>]*id="appendix-services"[^>]*>\s*<p>\s*See\s*<code>aws-design\.json</code>',
        re.DOTALL | re.IGNORECASE,
    ),
]

MIN_CONTENT_DEPTH = {
    "appendix-costs": 3,
    "appendix-services": 2,
    "appendix-steps": 2,
}


# Migration ID baked into the reference fixture. If this appears in a real
# $MIGRATION_DIR run, the agent copied the golden file verbatim (fixture bleed).
FIXTURE_CANARY_ID = "0611-0606"
MIGRATION_ID_RE = re.compile(r"\b(\d{4}-\d{4})\b")

def plugin_script_path() -> Path:
    """Return absolute path to this validator (for agent invocation)."""
    return Path(__file__).resolve()


class _SectionScopeParser(HTMLParser):
    """Locate <section id="..."> ... </section> by parsed tag structure rather
    than a literal `id="value"` regex, so that:
      - any legal attribute-value spelling is recognized (single-quoted
        id='exec-costs', unquoted id=exec-costs, spaces around `=`) — a regex
        anchored to `id=\"value\"` silently misses all of these;
      - the matching CLOSE tag is found by counting nested <section> opens and
        closes of the same tag name, so `</section >` (whitespace before `>`)
        or a newline before the `>` still closes the section correctly, and a
        nested <section> (if one ever appears) does not truncate the match
        early;
      - when `_section_html` returns None for a section that IS present in the
        source but in a spelling regex doesn't recognize, callers must not
        silently skip validation that section was supposed to gate (this was
        the direct cause of a missing-anchor bypass: a validator's
        `if exec_costs_html is not None:` guard skipped a real, rendered
        section entirely because the extraction, not the requirement, failed).
    Reuses the same approach already used elsewhere in this codebase
    (`_CostAnchorParser`, and the Heroku validator's tag-depth section finder)
    rather than inventing a third one.
    """

    def __init__(self, target_id: str) -> None:
        super().__init__(convert_charrefs=True)
        self.target_id = target_id
        self.found_html: str | None = None
        self._depth = 0  # >0 while inside the matched <section>, counting nested <section>s
        self._parts: list[str] = []
        self._raw_pos_stack: list[int] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "section":
            if self._depth > 0:
                self._parts.append(self.get_starttag_text() or "")
            return
        if self._depth > 0:
            self._depth += 1
            self._parts.append(self.get_starttag_text() or "")
            return
        if dict(attrs).get("id") == self.target_id:
            self._depth = 1
            self._parts = []

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._depth > 0:
            self._parts.append(self.get_starttag_text() or "")

    def handle_endtag(self, tag: str) -> None:
        if tag != "section" or self._depth == 0:
            if self._depth > 0:
                self._parts.append(f"</{tag}>")
            return
        self._depth -= 1
        if self._depth == 0:
            if self.found_html is None:
                self.found_html = "".join(self._parts)
        else:
            self._parts.append("</section>")

    def handle_data(self, data: str) -> None:
        if self._depth > 0:
            # Re-escape markup-syntax characters before appending. With
            # convert_charrefs=True (the default this parser wants — plain
            # decoded text is what every OTHER caller of _section_html
            # expects, e.g. matching a dollar amount written as a numeric
            # character reference), handle_data receives ALREADY-DECODED
            # text: an escaped code example like `&lt;span
            # data-cost-key="x"&gt;$112&lt;/span&gt;` decodes to the literal
            # text `<span data-cost-key="x">$112</span>` — indistinguishable,
            # once appended into the returned string, from a REAL <span> tag
            # that was never actually in the source. Re-escaping `<`, `>`,
            # and `&` here (the only characters that make reparsed text look
            # like markup) makes the returned string round-trip safely
            # through a second HTMLParser pass (e.g. _cost_anchor_matches)
            # while leaving every other decoded character — including
            # decoded numeric/named character references that are NOT
            # `<`/`>`/`&` themselves, like a literal "$" from `&#36;` — as
            # plain, matchable text for callers that scan for prose/dollar
            # amounts rather than reparsing HTML structure.
            self._parts.append(
                data.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            )

    def handle_comment(self, data: str) -> None:
        if self._depth > 0:
            self._parts.append(f"<!--{data}-->")


def _section_html(html: str, section_id: str) -> str | None:
    """Return the inner HTML of the first <section id="section_id"> in `html`,
    found via parsed tag structure (any legal attribute/closing-tag spelling),
    or None if that section is genuinely absent."""
    parser = _SectionScopeParser(section_id)
    parser.feed(html)
    parser.close()
    return parser.found_html


class _SectionIdCountParser(HTMLParser):
    """Count rendered <section id="..."> opens by parsed tag structure.

    A regex over the raw source counts a section that exists only inside an HTML
    comment (e.g. a skeleton's commented what-if placeholder) or a <template> /
    <script> / <style> subtree, and misses unquoted or spaced `id = x`. The
    required-section gates depend on this count, so it must follow what a browser
    renders: comments are never tokenized as tags, inert subtrees are skipped, the
    real `id` attribute is read in any legal spelling, and `data-id` is not `id`.
    """
    _INERT = {"script", "style", "template"}
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.counts: dict[str, int] = {}
        self._inert_depth = 0
    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._INERT:
            self._inert_depth += 1
            return
        if self._inert_depth == 0 and tag == "section":
            sid = dict(attrs).get("id")
            if sid:
                self.counts[sid] = self.counts.get(sid, 0) + 1
    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._INERT:
            return  # a self-closed inert tag has no subtree
        self.handle_starttag(tag, attrs)
    def handle_endtag(self, tag: str) -> None:
        if tag in self._INERT and self._inert_depth > 0:
            self._inert_depth -= 1
def _section_id_counts(html: str) -> dict[str, int]:
    parser = _SectionIdCountParser()
    parser.feed(html)
    parser.close()
    return parser.counts


def _validate_required_sections(
    html: str, required_ids: list[str] | None = None
) -> list[str]:
    errors: list[str] = []
    counts = _section_id_counts(html)
    for section_id in required_ids if required_ids is not None else REQUIRED_SECTION_IDS:
        n = counts.get(section_id, 0)
        if n == 0:
            errors.append(f'missing required <section id="{section_id}">')
        elif n > 1:
            errors.append(f'duplicate <section id="{section_id}"> ({n} occurrences)')
    return errors


def _toc_hrefs(html: str) -> list[str]:
    nav_match = re.search(
        r"<nav\b[^>]*\bclass=[\"'][^\"']*toc[^\"']*[\"'][^>]*>(.*?)</nav>",
        html,
        re.DOTALL | re.IGNORECASE,
    )
    if not nav_match:
        return []
    return re.findall(r'href="#([^"]+)"', nav_match.group(1), re.IGNORECASE)


def _validate_toc(html: str, required_ids: list[str] | None = None) -> list[str]:
    if required_ids is None:
        required_ids = REQUIRED_SECTION_IDS
    errors: list[str] = []
    hrefs = _toc_hrefs(html)
    if not hrefs:
        return errors  # TOC optional if nav.toc absent; spec requires it in generated reports

    section_ids = set(_section_id_counts(html).keys())
    for href in hrefs:
        if href not in section_ids:
            errors.append(f'TOC broken link href="#{href}" — no matching <section id="{href}">')

    # Every required section must be linked from the TOC.
    for section_id in required_ids:
        if section_id in section_ids and section_id not in hrefs and hrefs:
            errors.append(
                f'TOC missing link to required section id="{section_id}" '
                f'(add <a href="#{section_id}">)'
            )
    return errors


def _validate_decision_first(html: str) -> list[str]:
    """The verdict is the report thesis and must precede navigation."""
    decision = re.search(
        r'<section\b[^>]*\bid=["\']decision-summary["\']',
        html,
        re.IGNORECASE,
    )
    toc = re.search(
        r'<nav\b[^>]*\bclass=["\'][^"\']*\btoc\b[^"\']*["\']',
        html,
        re.IGNORECASE,
    )
    if decision and toc and decision.start() > toc.start():
        return [
            "decision-summary must appear before the table of contents "
            "(show the report thesis before navigation)"
        ]
    return []


def _count_table_rows(section_html: str) -> int:
    tbody = re.search(r"<tbody>(.*?)</tbody>", section_html, re.DOTALL | re.IGNORECASE)
    if not tbody:
        return 0
    return len(re.findall(r"<tr\b", tbody.group(1), re.IGNORECASE))


def _accounted_service_count(estimation_infra: dict | None) -> int | None:
    """Priced services plus specialist deferrals, when Estimate recorded both.

    Skipped resources are not in deferred_count. None means the artifact did not
    say, and the caller keeps the stub floor.
    """
    if not isinstance(estimation_infra, dict):
        return None
    inputs = estimation_infra.get("complexity_inputs")
    if not isinstance(inputs, dict):
        return None
    try:
        services = int(inputs["service_count"])
        deferred = int(inputs["deferred_count"])
    except (KeyError, TypeError, ValueError):
        return None
    if services < 0 or deferred < 0:
        return None
    return services + deferred


def _section_content_depth(section_id: str, section_html: str) -> int:
    rows = _count_table_rows(section_html)
    if section_id == "appendix-services":
        clusters = len(re.findall(r'class="cluster-block"', section_html))
        return max(rows, clusters)
    if section_id == "appendix-steps":
        phases = len(re.findall(r"<h3>Phase\s+\d", section_html, re.IGNORECASE))
        return max(rows, phases)
    return rows


def _security_scoped_html(html: str) -> str:
    chunks: list[str] = []
    for sid in ("appendix-security", "appendix-costs", "exec-security-teaser"):
        part = _section_html(html, sid)
        if part:
            chunks.append(part)
    return "\n".join(chunks)


def _dollar_amount_present(amount: float | int, text: str) -> bool:
    """True when a dollar-formatted value appears in text (not bare CSS integers)."""
    normalized = text.replace(",", "")
    v = float(amount)
    candidates: list[str] = []
    if v == int(v):
        i = int(v)
        candidates.extend([f"${i}", f"${i}.00", f"${i}.0"])
    candidates.append(f"${v:.2f}")
    return any(c in normalized for c in candidates)


def _has_guardduty_or_baseline(html: str, estimation_infra: dict | None) -> tuple[bool, str]:
    scope = _security_scoped_html(html)
    if not scope:
        return False, "missing security content in appendix-security or appendix-costs sections"

    if re.search(r"GuardDuty", scope, re.IGNORECASE):
        return True, ""

    if not estimation_infra:
        return False, "missing GuardDuty mention in security/cost appendix sections"

    breakdown = estimation_infra.get("projected_costs", {}).get("breakdown", {})
    baseline = breakdown.get("security_baseline")
    if not baseline:
        return True, ""  # no baseline in estimate — nothing to cross-check

    components = baseline.get("components") or {}
    for _key, val in components.items():
        if val is not None and float(val) > 0 and _dollar_amount_present(val, scope):
            return True, ""

    return False, (
        "appendix-security/appendix-costs must mention GuardDuty or include dollar-formatted "
        "security_baseline component costs from estimation-infra.json "
        "(e.g. GuardDuty $13.00, CloudTrail $1.50)"
    )


def _readability_scope(html: str) -> str:
    """Body only, excluding <style> blocks so CSS class names like .rubric or
    selectors never trip the readability patterns."""
    no_style = re.sub(r"<style\b.*?</style>", "", html, flags=re.DOTALL | re.IGNORECASE)
    body = re.search(r"<body\b[^>]*>(.*?)</body>", no_style, re.DOTALL | re.IGNORECASE)
    return body.group(1) if body else no_style


def _validate_readability(html: str) -> list[str]:
    errors: list[str] = []
    scope = _readability_scope(html)
    for pattern, label in READABILITY_PATTERNS:
        if re.search(pattern, scope, re.IGNORECASE):
            errors.append(f"readability: {label}")
    return errors


# generate-artifacts-report.md rule 2 ("Currency formatting"): monthly figures
# render as whole dollars with thousands separators ($1,415, $118); cents are
# reserved for genuinely sub-dollar precision ($1.50, $0.40) — e.g. hourly or
# per-unit rates, or small monthly totals under ~$2 where a cents digit is
# still meaningful. A multi-hundred/thousand-dollar figure rendered with cents
# (e.g. $25,684.89/mo) is the regression this check exists to catch: it read
# as unrounded raw arithmetic output rather than an authored report figure,
# and it is long enough to overflow a fixed-width metric card.
CENTS_RE = re.compile(r"\$([0-9][0-9,]*)\.([0-9]{2})\b")

# A cents figure immediately followed (within ~25 chars of DECODED, tag-free
# text) by one of these is a per-unit rate, not an absolute monthly cost —
# cents are meaningful there regardless of the whole-dollar magnitude (e.g.
# "$21.18 (1-mo commit)" for a model-unit-hour rate, "$5.00/mo per policy").
# Deliberately does NOT accept a BARE "month"/"mo" as itself the qualifying
# unit: that is exactly the unit an ordinary MONTHLY total is denominated in,
# so treating it alone as a rate suffix would exempt the very figures this
# rule targets (the regression case itself renders as "$25,684.89/mo" —
# trailing "/mo" alone is not evidence of a per-unit rate). "/mo per <unit>"
# IS still accepted, since "per <unit>" is what actually marks it a rate —
# "/mo" there is just a connector before the real per-unit qualifier, as in
# "$5.00/mo per policy". Genuine sub-dollar-precision monthly totals are
# instead handled by the _CENTS_MEANINGFUL_BELOW threshold below, not by
# unit text.
_RATE_SUFFIX_RE = re.compile(
    r"^\s*(?:/|\(|\bper\b)?\s*(?:mo\b\s*(?:per\b\s*)?)?"
    r"(?:hr|hour|hourly|vcpu|gb|gib|tb|image|unit|policy|1m|10k|"
    r"[0-9]+-mo)\b",
    re.IGNORECASE,
)

# Whole-dollar part below this is small enough that a cents digit is itself
# meaningful precision (matches the skill rule's own examples: $1.50, $0.40).
_CENTS_MEANINGFUL_BELOW = 2

# Appendix B's documented per-service cost breakdown table
# (generate-artifacts-report.md: "Service Category, AWS Service, Monthly Cost
# (Balanced), Calculation/Notes") renders its arithmetic show-work in a
# dedicated column, e.g. "1 vCPU × $0.04048 × 511 hrs" — a per-unit rate with
# no adjacent unit suffix at all (it's followed by "× <quantity> <unit>", not
# "/hr"). Cells under a "Calculation" or "Notes" column header ARE where rate
# operands like this legitimately appear with cents, but the column header
# alone is not proof every dollar figure in the cell is a rate: the same
# cell's prose can carry ordinary whole-dollar component amounts summed
# together ("ALB $22 + NAT $33 for VPC-attached Fargate/RDS") or the
# calculated monthly RESULT of the shown arithmetic ("... = $12,008.50/mo")
# — neither of those is itself a per-unit rate, and both must still be held
# to the whole-dollar rule. Only an operand actually adjacent to a
# multiplication marker (×, "x", or "times") — on EITHER side, since the
# rate can be the left or right operand ("1 vCPU × $0.04048" vs.
# "511 hrs × $23.50") — is exempt; scope the exemption to that operand
# specifically, not the whole cell.
#
# The bare "x" alternative must not match a capital "X" that merely opens an
# unrelated word like "X-Ray": a plain \b is satisfied by the letter/hyphen
# boundary there, so the marker additionally requires either end-of-string
# or a following separator (whitespace, "$", or a digit) that actually looks
# like the start of the other operand, never a letter/hyphen continuing a
# service name.
_CALC_NOTES_HEADER_RE = re.compile(r"calculation|\bnotes\b", re.IGNORECASE)
_CALC_RATE_OPERAND_TRAILING_RE = re.compile(
    r"^\s*(?:×|times\b|x(?=\s|$|[$0-9]))", re.IGNORECASE
)
_CALC_RATE_OPERAND_LEADING_RE = re.compile(
    r"(?:×|\btimes|(?<=[\s0-9])x)\s*$", re.IGNORECASE
)


class _DecodedTextRunParser(HTMLParser):
    """Extract rendered text as the browser would present it — entities
    decoded, comments and inert content (script/style/template) excluded —
    while preserving amount/unit adjacency across inline markup and marking
    which text runs fall inside a table cell under a "Calculation"/"Notes"
    column header.

    Rationale (all three are real gaps in matching raw HTML source directly):
      - character references (`&nbsp;`, `&times;`) are never decoded before
        pattern matching, so a rate written with an entity separator reads as
        different text than the same rate written with a literal character;
      - comments and <script>/<style> content are not rendered, but a plain
        substring/regex scan over raw HTML sees them as ordinary text — a
        commented-out raw figure must not be flagged, since the browser never
        shows it;
      - inline tags split adjacent tokens in the source (`<strong>$23.50</strong>/hr`
        has `</strong>` between the amount and its unit) even though a reader
        sees "$23.50/hr" as one continuous phrase — inline tags must not
        introduce a gap, while block-level tags (row/cell/paragraph
        boundaries) SHOULD still separate otherwise-unrelated text so two
        different table cells' numbers never fuse into one token.
    """

    # A conservative set of tags that visually run text together with their
    # siblings (the browser renders no line break) — every other tag is
    # treated as block-level and gets a separating space.
    _INLINE_TAGS = {
        "a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "dfn", "em",
        "i", "kbd", "mark", "q", "s", "samp", "small", "span", "strong",
        "sub", "sup", "time", "u", "var", "wbr",
    }
    _INERT_TAGS = {"script", "style", "template"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._parts: list[str] = []
        self._calc_col: list[bool] = []  # per-part flag: inside a Calculation/Notes cell
        self._inert_depth = 0
        # Table header tracking: which <th> column index (0-based) is a
        # Calculation/Notes column, per currently-open table (stack, for
        # nested tables — innermost wins).
        self._table_stack: list[dict[str, object]] = []
        # Absolute character offsets (into text()) where a block-level
        # boundary (a separating space from a non-inline tag) was inserted.
        # A rate-suffix match must never read PAST one of these into
        # unrelated content from a different cell/row/paragraph — a single
        # space alone doesn't stop a word-based regex, since a real word
        # like "Hourly" can legitimately start the very next cell's text
        # (see the class docstring's third bullet).
        self._boundaries: list[int] = []

    def _current_table(self) -> dict[str, object] | None:
        return self._table_stack[-1] if self._table_stack else None

    def _emit(self, text: str, *, is_boundary: bool = False) -> None:
        if not text:
            return
        if is_boundary:
            self._boundaries.append(sum(len(p) for p in self._parts))
        table = self._current_table()
        in_calc = bool(table and table.get("in_calc_cell"))
        self._parts.append(text)
        self._calc_col.append(in_calc)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._INERT_TAGS:
            self._inert_depth += 1
            return
        if self._inert_depth > 0:
            return
        if tag == "table":
            self._table_stack.append(
                {"header_row": False, "col": 0, "calc_col_index": None,
                 "in_calc_cell": False, "cell_col": 0}
            )
        elif tag in ("thead", "tr"):
            table = self._current_table()
            if table is not None and tag == "tr":
                table["cell_col"] = 0
        elif tag in ("th", "td") and self._current_table() is not None:
            table = self._current_table()
            col_index = table["cell_col"]
            if tag == "th":
                table["_pending_th_col"] = col_index
            elif tag == "td" and table.get("calc_col_index") == col_index:
                table["in_calc_cell"] = True
        elif tag not in self._INLINE_TAGS:
            self._emit(" ", is_boundary=True)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in self._INLINE_TAGS and tag not in self._INERT_TAGS:
            self._emit(" ", is_boundary=True)

    def handle_endtag(self, tag: str) -> None:
        if tag in self._INERT_TAGS:
            if self._inert_depth > 0:
                self._inert_depth -= 1
            return
        if self._inert_depth > 0:
            return
        table = self._current_table()
        if tag == "th" and table is not None and "_pending_th_col" in table:
            table["cell_col"] = table["_pending_th_col"] + 1
        elif tag == "td" and table is not None:
            table["in_calc_cell"] = False
            table["cell_col"] = table["cell_col"] + 1
        elif tag == "table" and self._table_stack:
            self._table_stack.pop()
        if tag not in self._INLINE_TAGS:
            self._emit(" ", is_boundary=True)

    def handle_data(self, data: str) -> None:
        if self._inert_depth > 0:
            return
        table = self._current_table()
        if table is not None and "_pending_th_col" in table:
            if _CALC_NOTES_HEADER_RE.search(data):
                table["calc_col_index"] = table["_pending_th_col"]
        self._emit(data)

    def text(self) -> str:
        return "".join(self._parts)

    def calc_mask(self) -> list[bool]:
        """Per-character (matching text()) flag: True while inside a
        Calculation/Notes column cell."""
        mask: list[bool] = []
        for part, in_calc in zip(self._parts, self._calc_col):
            mask.extend([in_calc] * len(part))
        return mask

    def boundaries(self) -> list[int]:
        """Absolute offsets (into text()) of every block-level separator —
        the hard stops a rate-suffix match must never read past."""
        return self._boundaries


def _decoded_text_with_calc_mask(html: str) -> tuple[str, list[bool], list[int]]:
    scope = _readability_scope(html)
    parser = _DecodedTextRunParser()
    parser.feed(scope)
    parser.close()
    return parser.text(), parser.calc_mask(), parser.boundaries()


def _validate_currency_formatting(html: str) -> list[str]:
    """Monthly cost figures must render as whole dollars (rule 2). Flag any
    $X.YY figure whose whole-dollar part is >= $2 and that is not immediately
    followed by a per-unit-rate suffix (/hr, per policy, etc.) — those are
    legitimately sub-dollar-precision rates, not rounded monthly totals — and
    that is not inside a documented Calculation/Notes column cell (Appendix B
    per-service breakdown show-work, which legitimately renders rate
    arithmetic like "1 vCPU × $0.04048 × 511 hrs" with no adjacent unit
    suffix at all)."""
    errors: list[str] = []
    text, calc_mask, boundaries = _decoded_text_with_calc_mask(html)
    seen: set[str] = set()
    for match in CENTS_RE.finditer(text):
        whole = int(match.group(1).replace(",", ""))
        if whole < _CENTS_MEANINGFUL_BELOW:
            continue
        # The rate-suffix / rate-operand window must stop at the next
        # block-level boundary (table cell/row, paragraph, etc.) even if
        # that's before the normal 25-char lookahead — a boundary is
        # inserted as a single space, which does not itself stop a
        # word-based regex, so an unrelated word that happens to start the
        # NEXT cell/block (e.g. "Hourly" opening a sibling note column) must
        # never be readable as this figure's own rate suffix. bisect finds
        # the first boundary offset > match.end(); a boundary exactly AT
        # match.end() (the very next char) also cuts the window to empty,
        # correctly blocking any suffix read across it.
        cutoff = match.end() + 25
        for boundary in boundaries:
            if boundary >= match.end():
                cutoff = min(cutoff, boundary)
                break
        trailing = text[match.end():cutoff]
        if _RATE_SUFFIX_RE.match(trailing):
            continue
        # In a Calculation/Notes cell, ONLY a figure immediately adjacent to
        # a multiplication marker (×, "x", "times") is a rate operand and
        # exempt — a component amount being summed ("ALB $22 + NAT $33") or
        # the calculated monthly result ("= $12,008.50/mo") in the SAME cell
        # is not itself a rate and must still be held to the whole-dollar
        # rule, even though the cell as a whole is rate context. The rate
        # can appear as either operand of the multiplication ("$0.04048 ×
        # 511 hrs" or "511 hrs × $23.50"), so both a trailing marker
        # (checked above the figure) and a leading marker (checked below,
        # from the previous boundary up to the figure) qualify.
        if any(calc_mask[match.start():match.end()]):
            if _CALC_RATE_OPERAND_TRAILING_RE.match(trailing):
                continue
            lead_start = 0
            for boundary in reversed(boundaries):
                if boundary <= match.start():
                    lead_start = boundary
                    break
            leading = text[max(lead_start, match.start() - 25):match.start()]
            if _CALC_RATE_OPERAND_LEADING_RE.search(leading):
                continue
        token = match.group(0)
        if token in seen:
            continue
        seen.add(token)
        errors.append(
            f'currency formatting: "{token}" renders cents on a monthly-scale '
            "figure — round to a whole dollar (generate-artifacts-report.md "
            'rule 2: cents only for genuinely sub-dollar precision, e.g. "'
            '$1.50", "$0.40", or a per-unit rate like "$0.018/hr")'
        )
    return errors


def _validate_visual_contract(html: str) -> list[str]:
    """Validate the shared report shell's minimum visual readability contract."""
    style_blocks = re.findall(
        r"<style\b[^>]*>(.*?)</style>",
        html,
        re.DOTALL | re.IGNORECASE,
    )
    if not style_blocks:
        return ["visual readability: missing inline <style> report shell"]
    css = "\n".join(style_blocks)
    errors: list[str] = []
    for pattern, label in VISUAL_CONTRACT_CHECKS:
        if not re.search(pattern, css, re.DOTALL | re.IGNORECASE):
            errors.append(f"visual readability: {label}")
    return errors


def _validate_exec_vocabulary(html: str) -> list[str]:
    """Executive-flow sections must name what the reader controls, not how the
    system is built. Artifact filenames (*.json) and Terraform resource IDs
    (aws_<resource>.<name>) are internal vocabulary and belong in the technical
    appendices. Appendix sections are exempt by design."""
    errors: list[str] = []
    for sid in EXEC_SECTION_IDS:
        section = _section_html(html, sid)
        if not section:
            continue
        filenames = sorted(set(m.lower() for m in ARTIFACT_FILENAME_RE.findall(section)))
        resources = sorted(set(TERRAFORM_RESOURCE_RE.findall(section)))
        if filenames:
            errors.append(
                f'exec vocabulary: <section id="{sid}"> exposes artifact filename(s) '
                f"{filenames} — name what the reader controls in the executive flow; "
                "keep artifact filenames in the technical appendices"
            )
        if resources:
            errors.append(
                f'exec vocabulary: <section id="{sid}"> exposes Terraform resource ID(s) '
                f"{resources} — move resource names to the appendix; the executive flow "
                "names what the reader controls"
            )
    return errors


def _has_security_baseline(estimation_infra: dict | None) -> bool:
    if not estimation_infra:
        return False
    return bool(
        estimation_infra.get("projected_costs", {}).get("breakdown", {}).get("security_baseline")
    )


def _validate_security_teaser(html: str, estimation_infra: dict | None) -> list[str]:
    """When a security baseline exists, the executive flow must carry a compact
    teaser (exec-security-teaser) — not the full control table inline."""
    if not _has_security_baseline(estimation_infra):
        return []
    if _section_id_counts(html).get("exec-security-teaser", 0) >= 1:
        return []
    return [
        'security_baseline exists but no <section id="exec-security-teaser"> — keep a compact '
        "teaser in the executive flow and the full control table in appendix-security"
    ]


def _validate_action_lists(html: str) -> list[str]:
    """Key decisions ahead and Next steps must be ordered lists — actionable sequence."""
    errors: list[str] = []
    summary = _section_html(html, "decision-summary") or ""
    for heading in ("Key decisions ahead", "Next steps"):
        pattern = re.compile(
            rf"<h3[^>]*>\s*{re.escape(heading)}\s*</h3>\s*<(ul|ol)\b",
            re.IGNORECASE | re.DOTALL,
        )
        match = pattern.search(summary)
        if match and match.group(1).lower() == "ul":
            errors.append(
                f'decision-summary: "{heading}" must use <ol class="compact"> (ordered action '
                "items), not a bullet list"
            )
    return errors


def _validate_decision_language(
    html: str, estimation_infra: dict | None, *, check_stay_if: bool = True
) -> list[str]:
    """Keep whole-stack decisions distinct from track-scoped holds.

    `check_stay_if=False` (a SKILL_PROFILES "stay_if_heading" skip) drops only the
    heading-wording rules; the badge-verdict ban below always runs."""
    summary = _section_html(html, "decision-summary") or ""
    errors: list[str] = []
    recommendation = (estimation_infra or {}).get("recommendation") or {}
    has_stay_reasons = bool(recommendation.get("stay_if"))
    expected_heading_count = len(
        re.findall(
            r"<h[1-6][^>]*>\s*Stay\s+entirely\s+if\s*</h[1-6]>",
            summary,
            re.I,
        )
    )
    if not check_stay_if:
        pass
    elif has_stay_reasons and expected_heading_count != 1:
        errors.append(
            "decision-summary has recommendation.stay_if reasons and must contain "
            'exactly one "Stay entirely if" heading '
            f"(found {expected_heading_count})"
        )
    elif re.search(r"<h[1-6][^>]*>\s*Stay\s+if\s*</h[1-6]>", summary, re.I):
        errors.append(
            'decision-summary heading "Stay if" is ambiguous — use '
            '"Stay entirely if" for whole-stack reasons'
        )
    if re.search(r'class=["\'][^"\']*\bbadge-verdict-', summary, re.I):
        errors.append(
            "decision-summary must use a typography-first verdict headline and "
            "plain-text metadata, not badge-verdict-* pills"
        )
    return errors


OPTIMIZATION_EXEC_ID = "exec-optimization"
OPTIMIZATION_APPENDIX_ID = "appendix-optimization"
_SP_RE = re.compile(r"savings\s*plans?", re.I)
_RI_RE = re.compile(r"reserved\s+(?:instances?|capacity|nodes?)", re.I)
_COMMITMENT_SERVICE_RE = re.compile(
    r"\b(?:rds|aurora|fargate|lambda|elasticache|dynamodb|ec2)\b", re.I
)
_NON_STACK_RE = re.compile(
    r"(?:not\s+additive|do\s+not\s+add|already\s+embed|already\s+includes|"
    r"not\s+a\s+sum|already\s+assume)",
    re.I,
)


def _optimization_opportunities(
    estimation_infra: dict | None,
    estimation_ai: dict | None,
) -> list[dict]:
    rows: list[dict] = []
    for artifact in (estimation_infra, estimation_ai):
        if not artifact:
            continue
        for item in artifact.get("optimization_opportunities") or []:
            if isinstance(item, dict):
                rows.append(item)
    return rows


def _opp_blob(item: dict) -> str:
    targets = item.get("target_services")
    if isinstance(targets, list):
        target_text = " ".join(str(t) for t in targets)
    else:
        target_text = str(targets or "")
    return " ".join(
        [
            str(item.get("opportunity") or ""),
            str(item.get("type") or ""),
            str(item.get("description") or ""),
            target_text,
        ]
    )


def _has_optimization_columns(section: str) -> bool:
    """True if ANY <thead> in the section has the required columns.

    Section 3c allows a decision-mode exec-optimization to render a posture
    comparison table *and* the opportunity table in the same section. Only
    the opportunity table needs these columns — checking just the first
    <thead> rejects a valid report whenever the posture table (which has its
    own, different columns) happens to come first.
    """
    headers = re.findall(r"<thead\b[^>]*>(.*?)</thead>", section, re.DOTALL | re.IGNORECASE)
    for header in headers:
        text = unescape(re.sub(r"<[^>]+>", " ", header)).lower()
        if (
            "optimization" in text
            and "target" in text
            and "commitment" in text
            and "effort" in text
            and "saving" in text
        ):
            return True
    return False


def _table_rows_text(section: str) -> str:
    """Plain text from every <tbody> in a section — data rows only.

    Headings, explanatory prose, and links can legitimately say "Savings
    Plans and Reserved Instances" while the actual commitment-discount rows
    were removed. Presence checks for a specific product must look at
    rendered data, not surrounding copy.
    """
    bodies = re.findall(r"<tbody\b[^>]*>(.*?)</tbody>", section, re.DOTALL | re.IGNORECASE)
    if not bodies:
        return ""
    return unescape(re.sub(r"<[^>]+>", " ", " ".join(bodies)))


def _thead_has_optimization_columns(thead_html: str) -> bool:
    """True if this <thead> is the opportunity table's header (not the posture table)."""
    text = unescape(re.sub(r"<[^>]+>", " ", thead_html)).lower()
    return (
        "optimization" in text
        and "target" in text
        and "commitment" in text
        and "effort" in text
        and "saving" in text
    )


def _opportunity_table_optimization_cells(section: str) -> list[str]:
    """First-column (Optimization) text of each data row in the *opportunity* table.

    A Section 3c optimization section can carry two tables: a posture
    comparison (Balanced / Savings Plan / Optimized rows, whose cells and
    caveats name "Savings Plan") and the line-level opportunity table (the
    one with Optimization / Target / Commitment / Effort columns). Presence of
    a product must be proven by an opportunity row, so this isolates the
    table whose <thead> matches the required columns and returns the
    Optimization cell (first <td>) of every <tbody> data row. Posture rows,
    heading prose, and Optimized-tier caveats are therefore never counted, and
    an empty opportunity <tbody> yields no cells.
    """
    cells: list[str] = []
    for table in re.findall(r"<table\b[^>]*>(.*?)</table>", section, re.DOTALL | re.IGNORECASE):
        thead = re.search(r"<thead\b[^>]*>(.*?)</thead>", table, re.DOTALL | re.IGNORECASE)
        if not thead or not _thead_has_optimization_columns(thead.group(1)):
            continue
        for body in re.findall(r"<tbody\b[^>]*>(.*?)</tbody>", table, re.DOTALL | re.IGNORECASE):
            for row in re.findall(r"<tr\b[^>]*>(.*?)</tr>", body, re.DOTALL | re.IGNORECASE):
                first_cell = re.search(
                    r"<t[dh]\b[^>]*>(.*?)</t[dh]>", row, re.DOTALL | re.IGNORECASE
                )
                if first_cell:
                    cells.append(unescape(re.sub(r"<[^>]+>", " ", first_cell.group(1))).strip())
    return cells


def _opp_classification_blob(item: dict) -> str:
    """Text used ONLY to classify an opportunity as a Savings Plan / RI product.

    Deliberately excludes `description` and `target_services`: description is
    explanatory prose that can state a product does NOT apply (e.g. "Database
    Savings Plans do not cover ElastiCache for Redis OSS or Memcached"), which
    would otherwise get matched as evidence the artifact contains that
    product. Classification uses only the structured `opportunity` name and
    `type` (underscores normalized to spaces so `elasticache_reserved_nodes`
    matches the same regex as "ElastiCache Reserved Nodes").
    """
    type_text = str(item.get("type") or "").replace("_", " ")
    return f"{item.get('opportunity') or ''} {type_text}"


def _design_has_commitment_eligible(aws_design: dict | None) -> bool:
    if not aws_design:
        return False
    return bool(_COMMITMENT_SERVICE_RE.search(json.dumps(aws_design)))


def _opportunities_target_commitment_eligible(opportunities: list[dict]) -> bool:
    return any(_COMMITMENT_SERVICE_RE.search(_opp_blob(item)) for item in opportunities)


def _validate_optimization_sections(
    html: str,
    estimation_infra: dict | None,
    estimation_ai: dict | None,
    aws_design: dict | None,
    *,
    mode: str,
    require_toc: bool,
) -> list[str]:
    """Dedicated Cost Optimization section is required when Estimate emitted rows.

    A table buried only under appendix-costs is not enough — that is how
    Savings Plans / RI content was dropped from generated reports.
    """
    opportunities = _optimization_opportunities(estimation_infra, estimation_ai)
    if not opportunities:
        return []

    errors: list[str] = []
    counts = _section_id_counts(html)
    exec_n = counts.get(OPTIMIZATION_EXEC_ID, 0)
    appendix_n = counts.get(OPTIMIZATION_APPENDIX_ID, 0)

    if exec_n == 0:
        errors.append(
            "optimization_opportunities exist but no "
            f'<section id="{OPTIMIZATION_EXEC_ID}"> — render a standalone Cost '
            "Optimization section (Balanced on-demand vs Savings Plans / Reserved "
            "Instances). A table buried only in appendix-costs does not satisfy this gate"
        )
    elif exec_n > 1:
        errors.append(f'duplicate <section id="{OPTIMIZATION_EXEC_ID}"> ({exec_n} occurrences)')

    if mode == "full":
        if appendix_n == 0:
            errors.append(
                "optimization_opportunities exist but no "
                f'<section id="{OPTIMIZATION_APPENDIX_ID}"> — the opportunity table '
                "must be its own appendix section, not only a subsection of appendix-costs"
            )
        elif appendix_n > 1:
            errors.append(
                f'duplicate <section id="{OPTIMIZATION_APPENDIX_ID}"> ({appendix_n} occurrences)'
            )

    if require_toc:
        hrefs = _toc_hrefs(html)
        if hrefs:
            if exec_n and OPTIMIZATION_EXEC_ID not in hrefs:
                errors.append(
                    f'TOC missing link to required section id="{OPTIMIZATION_EXEC_ID}" '
                    f'(add <a href="#{OPTIMIZATION_EXEC_ID}">)'
                )
            if mode == "full" and appendix_n and OPTIMIZATION_APPENDIX_ID not in hrefs:
                errors.append(
                    f'TOC missing link to required section id="{OPTIMIZATION_APPENDIX_ID}" '
                    f'(add <a href="#{OPTIMIZATION_APPENDIX_ID}">)'
                )

    exec_html = _section_html(html, OPTIMIZATION_EXEC_ID) or ""
    appendix_html = _section_html(html, OPTIMIZATION_APPENDIX_ID) or ""
    table_scope = appendix_html if mode == "full" else exec_html
    if table_scope and not _has_optimization_columns(table_scope):
        where = OPTIMIZATION_APPENDIX_ID if mode == "full" else OPTIMIZATION_EXEC_ID
        errors.append(
            f"{where} table must include Optimization, Target, Monthly savings "
            "(or Est. savings), Commitment, and Effort columns"
        )

    if exec_html:
        if not re.search(r"balanced", exec_html, re.I):
            errors.append(
                "exec-optimization must compare commitment savings to the Balanced "
                "on-demand baseline"
            )
        if re.search(r"optimized", exec_html, re.I) and not _NON_STACK_RE.search(exec_html):
            errors.append(
                "exec-optimization mentions Optimized but does not warn that Savings "
                "Plans / RI savings are incremental to Balanced and must not be added "
                "on top of the Optimized tier"
            )

    # Classify using only the structured opportunity name/type — never
    # `description`, which can state a product does NOT apply (see
    # _opp_classification_blob docstring).
    has_sp_opp = any(_SP_RE.search(_opp_classification_blob(item)) for item in opportunities)
    has_ri_opp = any(_RI_RE.search(_opp_classification_blob(item)) for item in opportunities)

    # Presence in the report must be a rendered opportunity row, not a
    # heading, a caveat paragraph, or a posture-comparison row that merely
    # names the product. Bind the check to the opportunity table (identified
    # by its required columns) and read only its Optimization cells, so an
    # empty opportunity <tbody> or an Optimized-tier caveat cannot substitute
    # for an actual Savings Plan / RI option row. The opportunity table lives
    # in appendix-optimization (full mode) or exec-optimization (decision mode).
    opp_cells = _opportunity_table_optimization_cells(appendix_html) + (
        _opportunity_table_optimization_cells(exec_html)
    )
    opp_row_text = "\n".join(opp_cells)

    if has_sp_opp and not _SP_RE.search(opp_row_text):
        errors.append(
            "optimization_opportunities include a Savings Plan but the opportunity "
            "table (appendix-optimization / exec-optimization) has no Savings Plans "
            "data row — a heading, caveat, or posture-comparison row does not satisfy this gate"
        )
    if has_ri_opp and not _RI_RE.search(opp_row_text):
        errors.append(
            "optimization_opportunities include a Reserved Instance (or reserved "
            "capacity/nodes) but the opportunity table (appendix-optimization / "
            "exec-optimization) has no Reserved Instances data row — a heading, caveat, "
            "or posture-comparison row does not satisfy this gate"
        )
    if (
        not has_sp_opp
        and not has_ri_opp
        and (
            _design_has_commitment_eligible(aws_design)
            or _opportunities_target_commitment_eligible(opportunities)
        )
        and not (_SP_RE.search(opp_row_text) or _RI_RE.search(opp_row_text))
    ):
        errors.append(
            "RDS, Aurora, Fargate, or Lambda is in the design (or opportunity targets) "
            "but the opportunity table has no Savings Plans or Reserved Instances row"
        )

    return errors


def _validate_share_section(
    html: str,
    estimation_infra: dict | None,
    estimation_ai: dict | None,
) -> list[str]:
    """A copy-ready leadership brief is required when estimates are available."""
    if estimation_infra is None and estimation_ai is None:
        return []
    section = _section_html(html, "exec-share")
    if section is None:
        return [
            "monthly estimation artifacts exist but no <section id=\"exec-share\"> "
            "copy-ready leadership brief was rendered"
        ]
    errors: list[str] = []
    card = re.search(
        r'<(?P<tag>div|aside)\b[^>]*class=["\'][^"\']*\bshare-card\b[^"\']*["\'][^>]*>'
        r"(?P<body>.*?)</(?P=tag)>",
        section,
        re.I | re.DOTALL,
    )
    if not card:
        errors.append('exec-share must contain a class="share-card" decision brief')
        return errors
    paragraphs = re.findall(
        r"<p\b[^>]*>(.*?)</p>", card.group("body"), re.I | re.DOTALL
    )
    if len(paragraphs) != 1:
        errors.append(
            "exec-share share-card must contain exactly one standalone <p> "
            f"(found {len(paragraphs)})"
        )
    else:
        text = unescape(re.sub(r"<[^>]+>", " ", paragraphs[0]))
        word_count = len(re.findall(r"\b[\w'-]+\b", text))
        if word_count < 20:
            errors.append(
                "exec-share share-card paragraph must contain a substantive "
                f"copy-ready brief of at least 20 words (found {word_count})"
            )
    if re.search(r"<(?:button|script|input|textarea)\b", section, re.I):
        errors.append(
            "exec-share must be a static copy-ready paragraph without buttons, "
            "scripts, or editable controls"
        )
    return errors


def _validate_appendix_config(html: str) -> list[str]:
    """When appendix-config is present, require provenance columns."""
    section = _section_html(html, "appendix-config")
    if not section:
        return []
    errors: list[str] = []
    if not re.search(r"<table\b", section, re.IGNORECASE):
        errors.append("appendix-config must contain an HTML table of configuration choices")
        return errors
    header = re.search(r"<thead\b.*?</thead>", section, re.DOTALL | re.IGNORECASE)
    if not header:
        errors.append("appendix-config table must have <thead> with column headers")
        return errors
    hdr_text = header.group(0).lower()
    if "question" not in hdr_text and "assumption" not in hdr_text:
        errors.append(
            'appendix-config table must include a "Question" or "Assumption" column (from preferences.prompt)'
        )
    if "choice" not in hdr_text:
        errors.append(
            'appendix-config table must include a "Your choice" column (the value the reader confirmed)'
        )
    if "source" not in hdr_text:
        errors.append(
            'appendix-config table must include a "Source" column (user answer, extracted, or default)'
        )
    if "consequence" not in hdr_text:
        errors.append(
            "appendix-config table must include a Design consequence column (from preferences.design_consequence)"
        )
    rows = _count_table_rows(section)
    if rows < 2:
        errors.append(f"appendix-config must have >=2 configuration rows (found {rows})")
    return errors


def _canonical_money(value: float) -> str:
    """Canonical display form for a dollar amount, matching the emitter's own
    rule (generate-artifacts-report.md rule 19 / the currency-formatting gate):
    monthly-scale totals (>= $2) round to the nearest whole dollar; genuinely
    small totals (< $2) keep two-decimal cents. Both the rendered figure and the
    JSON figure pass through this SAME function before comparison, so a correctly
    rounded `$113` for `112.90` matches, and the small-total exception (e.g.
    `$0.40`) is preserved instead of being truncated to `0`."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise
    # Decide precision on the ROUNDED magnitude, not the raw one, so a value that
    # rounds up ACROSS the $2 threshold canonicalizes consistently with how it
    # renders. Otherwise 1.999 (raw < 2 -> "2.00") would mismatch a displayed $2
    # (2.0 >= 2 -> "2"): both must land on "2". round() first, then classify.
    rounded_whole = int(round(v))
    if abs(rounded_whole) >= _CENTS_MEANINGFUL_BELOW:
        return str(rounded_whole)  # nearest-dollar; 112.90->113, 112.4->112, 1.999->2
    return f"{v:.2f}"  # genuinely small total: retain cents (0.40 -> "0.40")


def _normalize_money(text: str) -> str | None:
    """Reduce a rendered money string to its canonical display form for exact
    comparison against the JSON figure (same normalization on both sides via
    `_canonical_money`). '$1,415/mo' -> '1415'; '$112.90' -> '113'; '$0.40' ->
    '0.40'. Returns None when no dollar amount is present."""
    m = re.search(r"\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)", text)
    if not m:
        return None
    try:
        return _canonical_money(float(m.group(1).replace(",", "")))
    except (TypeError, ValueError):
        return None


# Which estimation-infra.json figure each data-cost-key anchor must equal. The
# validator asserts every figure the emitter tagged with a data-cost-key anchor
# (generate-artifacts-report.md); an untagged *illustrative* figure is never guessed
# at. Required keys are the exception: a required figure whose JSON value exists must
# BE anchored when exec-costs is present (see _REQUIRED_COST_KEYS) — a missing anchor
# there is a FAIL, not a skip.
#
# Each key maps to an ordered tuple of candidate JSON paths; the FIRST path whose
# value is present wins (see _resolve_cost_anchor). `current_monthly` has one
# candidate per source cloud because each skill names its current-spend field after
# the platform it reads (gcp-to-aws: `current_costs.gcp_monthly`; azure-to-aws:
# `current_costs.azure_monthly`; render-to-aws: `current_costs.render_monthly`;
# heroku-to-aws: `cost_comparison.heroku_monthly_baseline`, whose `current_costs`
# object holds provenance metadata rather than a total) — the
# anchor itself is source-cloud-agnostic.
_COST_ANCHORS = {
    "aws_monthly_balanced": (("projected_costs", "aws_monthly_balanced"),),
    "aws_monthly_premium": (("projected_costs", "aws_monthly_premium"),),
    "aws_monthly_optimized": (("projected_costs", "aws_monthly_optimized"),),
    "current_monthly": (
        ("current_costs", "gcp_monthly"),
        ("current_costs", "azure_monthly"),
        ("current_costs", "render_monthly"),
        ("cost_comparison", "heroku_monthly_baseline"),
    ),
}

# Keys whose figure is load-bearing: when its JSON value exists AND the report has
# an exec-costs section, the anchor MUST be present (a missing anchor is a FAIL, not
# a skip — otherwise an un-anchored wrong figure passes, which is the bug P1-C exists
# to catch). Premium/optimized are optional (skip when absent).
_REQUIRED_COST_KEYS = ("aws_monthly_balanced", "current_monthly")

# Elements whose subtree the browser never renders — an anchor (or its text)
# inside one must never stand in for the visible figure. Mirrors
# _DecodedTextRunParser's _INERT_TAGS so the anchor collector and the currency
# text parser agree on what "rendered" means.
_ANCHOR_INERT_TAGS = {"script", "style", "template"}


class _CostAnchorParser(HTMLParser):
    """Collect the rendered text of every `data-cost-key="..."` element.

    Uses the stdlib HTML parser rather than a regex so that:
    (a) markup inside an HTML comment is never mistaken for a real anchor —
        comments are a distinct token the parser never re-tokenizes as tags;
    (b) nested child markup is read through the anchored element's OWN matching
        close tag, not the first `</` encountered, by counting nested
        opens/closes — and a NESTED `data-cost-key` element is collected as its
        own anchor too (an outer anchor being open must not swallow a recognized
        inner figure), tracked on a stack;
    (c) inert subtrees (`<script>`, `<style>`, `<template>`) are skipped — their
        content is never rendered by the browser, so an anchor or dollar token
        placed there must not satisfy the visible-figure requirement, even when
        the inert element itself carries `data-cost-key`;
    (d) an element with a truthy `hidden` attribute is skipped for the same
        reason — its subtree is not rendered.
    Character references are decoded automatically (`convert_charrefs=True`).
    """

    # Void elements never have an end tag, so they must not be pushed onto the
    # element stack (doing so would desync every subsequent close).
    _VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.results: list[tuple[str, str]] = []  # (key, inner text), document order
        # One frame per open non-void element, innermost last. Each frame:
        #   {"tag", "inert": bool, "hidden": bool, "anchor": {key,parts}|None}
        # `inert`/`hidden` are STICKY down the subtree (an element inside an inert
        # or hidden ancestor is itself skipped) — computed as ancestor-or-self.
        self._stack: list[dict] = []

    def _in_skip(self) -> bool:
        """True when the current point is inside an inert or hidden subtree."""
        return bool(self._stack) and (self._stack[-1]["inert"] or self._stack[-1]["hidden"])

    @staticmethod
    def _is_hidden(attrs: list[tuple[str, str | None]]) -> bool:
        # `hidden` is a BOOLEAN attribute: its mere presence hides the subtree,
        # regardless of value. In HTML `hidden="false"` is NOT a not-hidden value —
        # "false" is an invalid value for a boolean attribute, whose invalid-value
        # default is the Hidden state. So any `hidden` attribute (including
        # `hidden=""`, `hidden="hidden"`, and `hidden="false"`) hides the element;
        # only the attribute's ABSENCE leaves it visible.
        return "hidden" in dict(attrs)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        parent = self._stack[-1] if self._stack else None
        # inert/hidden are STICKY: an element inside an inert/hidden ancestor is
        # itself inert/hidden. Kept as clean booleans (never a truthy list).
        inert = bool(parent and parent["inert"]) or tag in _ANCHOR_INERT_TAGS
        hidden = bool(parent and parent["hidden"]) or self._is_hidden(attrs)
        anchor = None
        key = dict(attrs).get("data-cost-key")
        # Start a new anchor only when this element is actually rendered.
        if key and not inert and not hidden:
            anchor = {"key": key.lower(), "parts": []}
        frame = {"tag": tag, "inert": inert, "hidden": hidden, "anchor": anchor}
        if tag not in self._VOID_TAGS:
            self._stack.append(frame)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _ANCHOR_INERT_TAGS or self._in_skip():
            return
        parent_hidden = self._stack[-1]["hidden"] if self._stack else False
        key = dict(attrs).get("data-cost-key")
        # A self-closed anchor has no text content; record it (empty) only if rendered.
        if key and not parent_hidden and not self._is_hidden(attrs):
            self.results.append((key.lower(), ""))

    def handle_endtag(self, tag: str) -> None:
        if tag in self._VOID_TAGS:
            return
        # Pop to the nearest matching open tag (tolerate minor misnesting). Every
        # frame in the popped slice that carried an anchor is emitted — including
        # any INNER anchors implicitly closed by an outer element's end tag — so a
        # nested `data-cost-key` is never silently dropped. Emit innermost-first,
        # then the matched frame, all in the order they closed.
        for i in range(len(self._stack) - 1, -1, -1):
            if self._stack[i]["tag"] == tag:
                popped = self._stack[i:]
                del self._stack[i:]
                for frame in reversed(popped):  # innermost closes first
                    if frame["anchor"] is not None:
                        self.results.append(
                            (frame["anchor"]["key"], "".join(frame["anchor"]["parts"]))
                        )
                return
        # Unmatched close tag: ignore.

    def handle_data(self, data: str) -> None:
        if self._in_skip():
            return
        # Append rendered text to every open anchor on the stack (an outer
        # anchor's text legitimately includes its children's text).
        for frame in self._stack:
            if frame["anchor"] is not None:
                frame["anchor"]["parts"].append(data)


def _cost_anchor_matches(html: str) -> list[tuple[str, str]]:
    """Parse `html` and return every (data-cost-key, rendered text) pair found
    outside comments and non-rendered markup (script/style/template/hidden),
    including nested recognized anchors."""
    parser = _CostAnchorParser()
    parser.feed(html)
    parser.close()
    return parser.results


def _dig(d: dict, path: tuple[str, ...]):
    cur = d
    for key in path:
        if not isinstance(cur, dict) or key not in cur:
            return None
        cur = cur[key]
    return cur


def _resolve_cost_anchor(
    estimation_infra: dict, key: str
) -> tuple[tuple[str, ...], object]:
    """Return (path, value) for the first _COST_ANCHORS[key] candidate path whose
    value is present in `estimation_infra`. When none is present, return the first
    candidate path with None so callers can name it in a skip or error message."""
    paths = _COST_ANCHORS[key]
    for path in paths:
        value = _dig(estimation_infra, path)
        if value is not None:
            return path, value
    return paths[0], None


def _validate_cost_figures(
    html: str, estimation_infra: dict | None, *, require_anchors: bool = True
) -> list[str]:
    """Assert the report's cost figures match estimation-infra.json (P1-C).

    Fail direction:
    - No estimation-infra.json / not a dict -> skip (fail open on absence).
    - A REQUIRED key (aws_monthly_balanced, current_monthly) whose JSON value is
      present, when exec-costs exists, MUST carry a data-cost-key anchor -> a
      missing anchor FAILs (an un-anchored wrong figure must not pass).
    - Anchor present + JSON value present but rendered dollars differ -> FAIL.
    - Anchored element with a real JSON value but no $ amount rendered -> FAIL.
    - Non-numeric / non-whole-dollar JSON value -> FAIL (named), never a crash.
    - Unknown anchor key, or an optional key's absent JSON value -> skip.
    """
    if not isinstance(estimation_infra, dict):
        return []
    errors: list[str] = []

    for key, text in _cost_anchor_matches(html):
        key = key.lower()
        if key not in _COST_ANCHORS:
            continue  # unknown anchor key -> not ours to assert
        path, expected = _resolve_cost_anchor(estimation_infra, key)
        if expected is None:
            continue  # the JSON does not carry this figure -> nothing to assert
        try:
            # Normalize the JSON figure to the SAME display precision the emitter
            # renders at (nearest dollar for monthly-scale, cents for small
            # totals) so a correctly rounded report matches — not a truncation.
            expected_dollars = _canonical_money(float(expected))
        except (TypeError, ValueError):
            errors.append(
                f'estimation-infra.json {".".join(path)} is not a numeric dollar '
                f"amount: {expected!r}"
            )
            continue
        rendered = _normalize_money(text)
        if rendered is None:
            errors.append(
                f'data-cost-key="{key}" element renders no dollar amount '
                f"(expected ${expected_dollars} from {'.'.join(path)})"
            )
            continue
        if expected_dollars != rendered:
            errors.append(
                f'cost figure mismatch: data-cost-key="{key}" renders '
                f'"${rendered}" but estimation-infra.json {".".join(path)} = '
                f"${expected_dollars}"
            )

    # Required figures must be anchored INSIDE <section id="exec-costs"> when their
    # JSON value exists and that section is rendered — per generate-artifacts-report.md
    # rule 21 ("Wrap ... in exec-costs with a data-cost-key attribute"). A redundant
    # anchor elsewhere (e.g. a decision-summary hero metric) is still cross-checked by
    # the mismatch loop above, but does not satisfy this requirement: exec-costs is the
    # section customers read as the authoritative cost comparison, and its own dollar
    # cells must be the ones a validator can hold to the estimate. Gated on
    # require_anchors so deliberately minimal unit fixtures (run with --no-require-toc)
    # are not forced to anchor; the mismatch / no-$ / non-numeric checks above always run.
    if require_anchors:
        exec_costs_html = _section_html(html, "exec-costs")
        if exec_costs_html is not None:
            exec_costs_keys = {k.lower() for k, _ in _cost_anchor_matches(exec_costs_html)}
            for key in _REQUIRED_COST_KEYS:
                path, value = _resolve_cost_anchor(estimation_infra, key)
                if value is None:
                    continue  # JSON does not carry it -> nothing to require
                if key not in exec_costs_keys:
                    errors.append(
                        f'missing data-cost-key="{key}" anchor inside '
                        f'<section id="exec-costs">; cannot confirm the rendered figure '
                        f"matches estimation-infra.json {'.'.join(path)} (wrap that "
                        f'figure in <span data-cost-key="{key}">...</span> inside '
                        f"exec-costs)"
                    )
    return errors


# ---- Combined-run cost figures in exec-tco (infrastructure + AI) ----
# Written rule, shared with report-decision-core.md § exec-tco:
#   A cell holds one dollar figure only when the estimate files hold one.
#   - AI / ML AWS cell: when estimation-ai.json
#     cost_comparison.projected_bedrock_monthly is a number, the cell carries
#     data-cost-key="ai_monthly_bedrock" and renders that figure. When it is null
#     (a volume-band range, or a price that is unavailable) the cell shows the
#     range or "Not available" and carries NO anchor.
#   - Combined AWS cell: always carries data-cost-key="combined_aws_monthly". It
#     renders infrastructure Balanced + the AI figure when both are numbers, and
#     "Not comparable" (no dollar amount) when either is not.
# The anchors are required inside exec-tco. A copy anchored anywhere else (a hero
# metric, the CFO paragraph) is held to the same figure but is not required.
# The combined source-cloud cell is NOT checked: its AI addend can be a
# user-stated band midpoint that no estimate file carries.
_AI_COST_KEY = "ai_monthly_bedrock"
_COMBINED_COST_KEY = "combined_aws_monthly"
_AI_COST_PATH = ("cost_comparison", "projected_bedrock_monthly")
_INFRA_BALANCED_PATH = ("projected_costs", "aws_monthly_balanced")
# A monthly figure above this is not a plausible estimate. The bound also keeps
# float(figure) and the sum of the two figures from overflowing.
_MAX_MONTHLY_DOLLARS = 1e15


def _single_dollar_figure(
    doc: object, path: tuple[str, ...], filename: str, *, required: bool
) -> tuple[float | None, str | None]:
    """Read one dollar figure. Returns (value, None) for a number, (None, None)
    when the file holds no single figure (null, or absent and not `required`),
    and (None, reason) for a wrong type or a missing required field. Never raises."""
    dotted = ".".join(path)
    cur = doc
    for i, key in enumerate(path):
        if not isinstance(cur, dict):
            where = ".".join(path[:i]) or "top level"
            return None, f"{filename} {where} is not a JSON object; cannot read {dotted}"
        if key not in cur:
            if required:
                return None, f"{filename} {dotted} is missing"
            return None, None
        cur = cur[key]
    if cur is None:
        return None, None
    if isinstance(cur, bool) or not isinstance(cur, (int, float)):
        return None, f"{filename} {dotted} is not a numeric dollar amount: {cur!r}"
    not_plausible = f"{filename} {dotted} is not a finite, non-negative dollar amount"
    try:
        value = float(cur)
    except OverflowError:  # a JSON integer too large for a float
        return None, f"{not_plausible}: an integer of {len(str(abs(cur)))} digits"
    if value != value or not 0 <= value <= _MAX_MONTHLY_DOLLARS:
        return None, f"{not_plausible}: {cur!r}"
    return value, None


def _estimate_shape_errors(loaded: dict[str, object]) -> list[str]:
    """Named reasons for an estimate file whose shape the cost checks cannot read:
    a top level that is not a JSON object (including a file that holds `null`),
    an estimation-infra.json `projected_costs` that is present and not an object,
    or a combined-check figure that is not finite or is above the bound
    (`_MAX_MONTHLY_DOLLARS`), as an integer or a float.
    `loaded` maps a file name to its parsed content, for the files that were read.
    main() calls this before validate_report so these fail the report with a
    reason. Never raises."""
    figure_paths = {
        "estimation-infra.json": _INFRA_BALANCED_PATH,
        "estimation-ai.json": _AI_COST_PATH,
    }
    errors: list[str] = []
    for filename, doc in loaded.items():
        if not isinstance(doc, dict):
            errors.append(
                f"{filename} top level is not a JSON object "
                f"(found {type(doc).__name__}); cannot read its cost figures"
            )
        elif filename == "estimation-infra.json" and not isinstance(
            doc.get("projected_costs", {}), dict
        ):
            errors.append(
                f"{filename} projected_costs is not a JSON object "
                f"(found {type(doc['projected_costs']).__name__}); cannot read "
                "its cost figures"
            )
        elif filename in figure_paths:
            parent, leaf = figure_paths[filename]
            figure = doc.get(parent)
            figure = figure.get(leaf) if isinstance(figure, dict) else None
            if (
                isinstance(figure, (int, float))
                and not isinstance(figure, bool)
                and not abs(figure) <= _MAX_MONTHLY_DOLLARS
            ):
                shown = (
                    f"an integer of {len(str(abs(figure)))} digits"
                    if isinstance(figure, int)
                    else repr(figure)
                )
                errors.append(
                    f"{filename} {parent}.{leaf} is not a finite, non-negative "
                    f"dollar amount: {shown}"
                )
    return errors


def _combined_total_forms(infra: float, ai: float) -> set[str]:
    """The ONE place the combined-total tolerance is stated. A rendered total is
    accepted when it equals either (a) the sum of the two estimate figures,
    rounded for display, or (b) the sum of the two figures as each is displayed.
    The two differ by at most $1 (112.4 + 50.4: (a) $163, (b) $162). Nothing else
    is accepted. Display rounding is `_canonical_money`, as for every anchor."""
    shown = float(_canonical_money(infra)) + float(_canonical_money(ai))
    return {_canonical_money(infra + ai), _canonical_money(shown)}


def _validate_combined_cost_figures(
    html: str,
    estimation_infra: object,
    estimation_ai: object,
    *,
    require_anchors: bool = True,
) -> list[str]:
    """Hold the AI cost row and the combined AWS total of a combined report to
    the two estimate files (rule in the comment block above). Applies only when
    BOTH estimates were passed: infrastructure-only, AI-only and deferred-AI runs
    have no estimation-ai.json or no estimation-infra.json and are skipped."""
    if estimation_infra is None or estimation_ai is None:
        return []
    errors: list[str] = []
    ai, ai_error = _single_dollar_figure(
        estimation_ai, _AI_COST_PATH, "estimation-ai.json", required=True
    )
    infra, infra_error = _single_dollar_figure(
        estimation_infra, _INFRA_BALANCED_PATH, "estimation-infra.json", required=False
    )
    for reason in (ai_error, infra_error):
        if reason:
            errors.append(f"combined cost figures: {reason}")
    ai_path = "estimation-ai.json " + ".".join(_AI_COST_PATH)
    infra_path = "estimation-infra.json " + ".".join(_INFRA_BALANCED_PATH)
    summable = ai is not None and infra is not None

    for key, text in _cost_anchor_matches(html):
        if key == _AI_COST_KEY and not ai_error:
            rendered = _normalize_money(text)
            if ai is None:
                if rendered is not None:
                    errors.append(
                        f'AI cost row: data-cost-key="{_AI_COST_KEY}" renders "${rendered}" '
                        f"but {ai_path} is null (a range or an unavailable price); show the "
                        'range or "Not available" without this anchor'
                    )
                continue
            expected = _canonical_money(ai)
            if rendered is None:
                errors.append(
                    f'AI cost row: data-cost-key="{_AI_COST_KEY}" element renders no dollar '
                    f"amount (expected ${expected} from {ai_path})"
                )
            elif rendered != expected:
                errors.append(
                    f'AI cost row mismatch: data-cost-key="{_AI_COST_KEY}" renders '
                    f'"${rendered}" but {ai_path} = ${expected}'
                )
        elif key == _COMBINED_COST_KEY and not (ai_error or infra_error):
            rendered = _normalize_money(text)
            if not summable:
                if rendered is not None:
                    missing = ai_path if ai is None else infra_path
                    errors.append(
                        f'combined total: data-cost-key="{_COMBINED_COST_KEY}" renders '
                        f'"${rendered}" but {missing} holds no single figure, so there is '
                        'no total to show; render "Not comparable" in that cell'
                    )
                continue
            accepted = _combined_total_forms(infra, ai)
            expected = _canonical_money(infra + ai)
            if rendered is None:
                errors.append(
                    f'combined total: data-cost-key="{_COMBINED_COST_KEY}" element renders '
                    f"no dollar amount (expected ${expected} = {infra_path} + {ai_path})"
                )
            elif rendered not in accepted:
                errors.append(
                    f'combined total mismatch: data-cost-key="{_COMBINED_COST_KEY}" renders '
                    f'"${rendered}" but {infra_path} (${_canonical_money(infra)}) + '
                    f"{ai_path} (${_canonical_money(ai)}) = ${expected}"
                )

    # Required inside exec-tco, gated like the exec-costs anchors: minimal unit
    # fixtures run with --no-require-toc are not forced to anchor.
    if require_anchors:
        exec_tco_html = _section_html(html, "exec-tco")
        if exec_tco_html is not None:
            present = {k for k, _ in _cost_anchor_matches(exec_tco_html)}
            required = [(_COMBINED_COST_KEY, "the Combined row's AWS cell")]
            if ai is not None:
                required.insert(0, (_AI_COST_KEY, "the AI / ML row's AWS figure"))
            for key, what in required:
                if key not in present:
                    errors.append(
                        f'missing data-cost-key="{key}" anchor inside '
                        f'<section id="exec-tco">; cannot confirm {what} against the '
                        f'estimate files (put data-cost-key="{key}" on that element)'
                    )
    return errors


def _validate_verdict(html: str, estimation_infra: dict | None) -> list[str]:
    """When a recommendation block exists, the decision summary must state a
    one-sentence verdict in a visually distinct class="verdict" callout."""
    if not estimation_infra or not estimation_infra.get("recommendation"):
        return []
    summary = _section_html(html, "decision-summary") or ""
    # Match the `verdict` class TOKEN exactly: split each class attribute on
    # whitespace so `verdict-headline` / `verdict-meta` cannot satisfy the rule
    # (a \b regex treats the hyphen as a word boundary and accepted them).
    for attr in re.findall(r'class="([^"]*)"', summary, re.IGNORECASE):
        if "verdict" in attr.lower().split():
            return []
    return [
        "recommendation block exists but decision-summary has no verdict banner "
        '(wrap the one-sentence recommendation in class="verdict")'
    ]


def _validate_activate_link(html: str) -> list[str]:
    """Keep the Activate action attached to its executive-summary benefit."""
    summary = _section_html(html, "decision-summary") or ""
    if not re.search(r"AWS\s+Activate|Activate\s+(?:Founders|Portfolio|credits)", summary, re.I):
        return []
    if re.search(
        r'href=["\']https://aws\.amazon\.com/startups/credits/?["\']',
        summary,
        re.IGNORECASE,
    ):
        return []
    return [
        "decision-summary mentions AWS Activate but has no clickable official "
        "apply link (https://aws.amazon.com/startups/credits/)"
    ]


def _validate_glossary_table(html: str) -> list[str]:
    """Full reports present terms and meanings in a scannable two-column table."""
    section = _section_html(html, "appendix-glossary")
    if section is None:
        return [
            'full report must include a dedicated <section id="appendix-glossary">'
        ]
    match = re.search(
        r'<table\b[^>]*class=["\'][^"\']*\bglossary-table\b[^"\']*["\'][^>]*>'
        r"(.*?)</table>",
        section,
        re.DOTALL | re.IGNORECASE,
    )
    if not match:
        return [
            'full report glossary must use <table class="glossary-table"> '
            "with distinct Term and Meaning cells"
        ]
    table = match.group(1)
    header = re.search(r"<thead\b[^>]*>(.*?)</thead>", table, re.DOTALL | re.I)
    if not header or not re.search(r">\s*Term\s*<", header.group(1), re.I) or not re.search(
        r">\s*Meaning\s*<", header.group(1), re.I
    ):
        return ['glossary-table must have "Term" and "Meaning" column headers']
    if _count_table_rows(f"<table>{table}</table>") < 3:
        return ["glossary-table must contain at least 3 term-definition rows"]
    return []


def _validate_accessibility(html: str) -> list[str]:
    """Dependency-free checks for high-value WCAG-oriented HTML semantics."""
    errors: list[str] = []
    if not re.search(r"<html\b[^>]*\blang=[\"'][a-z]{2}(?:-[A-Za-z0-9]+)?[\"']", html, re.I):
        errors.append('accessibility: <html> must declare a valid lang attribute')

    body = re.sub(r"<style\b.*?</style>", "", html, flags=re.I | re.S)
    if len(re.findall(r"<h1\b", body, re.I)) != 1:
        errors.append("accessibility: report must contain exactly one <h1>")

    for index, table_match in enumerate(re.finditer(r"<table\b[^>]*>.*?</table>", body, re.I | re.S), 1):
        table = table_match.group(0)
        if not re.search(r"<caption\b", table, re.I):
            errors.append(f"accessibility: table {index} must include a <caption>")
        for th in re.findall(r"<th\b[^>]*>", table, re.I):
            if not re.search(r"\bscope=[\"'](?:col|row)[\"']", th, re.I):
                errors.append(
                    f'accessibility: table {index} header cells must declare scope="col" or scope="row"'
                )
                break

    for index, figure_match in enumerate(
        re.finditer(r"<figure\b[^>]*>.*?</figure>", body, re.I | re.S), 1
    ):
        figure = figure_match.group(0)
        opening = re.match(r"<figure\b[^>]*>", figure, re.I)
        opening_tag = opening.group(0) if opening else ""
        if not re.search(r'\brole=["\']img["\']', opening_tag, re.I):
            errors.append(f'accessibility: figure {index} must declare role="img"')
        if not re.search(r'\baria-label=["\'][^"\']+["\']', opening_tag, re.I):
            errors.append(f"accessibility: figure {index} must have an aria-label")
        if not re.search(r"<figcaption\b", figure, re.I):
            errors.append(f"accessibility: figure {index} must include a <figcaption>")
    return errors


def _load_access_report():
    """Load bedrock-migration-assessment's scripts/access_report.py (the shared source of the
    model-access vocabulary and the gate-vs-table decision). Returns the module, or None when the
    sibling skill cannot be read. Only reached on a combined run, which always has BMA installed.
    The three bases mirror integration-validation.py's ENGINE_DIRS so the packaged validator resolves
    the same module: the plugin layout (skills/bedrock-migration-assessment beside scripts/), the
    gamma-skillset archive layout (this file is copied into skills/<host>/scripts/ and the assessment
    ships beside the host at skills/bedrock-migration-assessment), and the plugin-root fallback."""
    for base in (Path(__file__).resolve().parent.parent / "skills" / "bedrock-migration-assessment",
                 Path(__file__).resolve().parent.parent.parent / "bedrock-migration-assessment",
                 Path(__file__).resolve().parent.parent):
        module_file = base / "scripts" / "access_report.py"
        if not module_file.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location("validate_access_report", module_file)
            module = importlib.util.module_from_spec(spec)
            before = sys.dont_write_bytecode
            sys.dont_write_bytecode = True  # leave no __pycache__ inside the other skill
            try:
                spec.loader.exec_module(module)
            finally:
                sys.dont_write_bytecode = before
            return module
        except (Exception, SystemExit):  # noqa: BLE001
            return None
    return None


def _validate_access_section(html: str, migration_dir: Path | None) -> list[str]:
    """In a combined run the host report inherits the assessment's Bedrock model-access go-live
    gate: integration-validation.py report splices a <section id="exec-access">. Require it, and
    require it to agree with access-readiness.json — the gate when access was not read, the per-model
    table when it was (report-integration-validation.md, PR 5 of #933). Not a combined run (no
    integration-validation.json in --migration-dir) -> nothing to require here."""
    if migration_dir is None or not (migration_dir / "integration-validation.json").is_file():
        return []
    rerun = "run integration-validation.py report again"
    count = _section_id_counts(html).get("exec-access", 0)
    if count != 1:
        return [f'a combined run must render exactly one <section id="exec-access"> (the Bedrock '
                f"model-access go-live gate); the report has {count}; {rerun}"]
    access_mod = _load_access_report()
    if access_mod is None:
        return ["cannot read bedrock-migration-assessment scripts/access_report.py to check the "
                "exec-access section; both skills must come from the same plugin release"]
    state, _data, digest = access_mod.section_state(migration_dir / "access-readiness.json")
    tag = re.search(r'<section\b[^>]*\bid=["\']exec-access["\'][^>]*>', html, re.IGNORECASE)
    attrs = dict(re.findall(r'\b(data-[a-z0-9-]+)=["\']([^"\']*)["\']', tag.group(0) if tag else ""))
    if state == "table":
        if attrs.get("data-access-read") != "true":
            return [f"exec-access is the gate but access-readiness.json has model results; {rerun}"]
        if attrs.get("data-source-sha256") != digest:
            return [f"exec-access section was rendered from another access-readiness.json; {rerun}"]
        return []
    if attrs.get("data-access-read") != "false":
        return [f"exec-access claims access was read but the run has no usable access-readiness.json; {rerun}"]
    return []


def _validate_integration_section(html: str, migration_dir: Path | None) -> list[str]:
    """The integration-validation section matches integration-validation.json (report-integration-validation.md)."""
    if migration_dir is None:
        return []
    source = migration_dir / "integration-validation.json"
    count = _section_id_counts(html).get("integration-validation", 0)
    rerun = "run integration-validation.py report again"
    if not source.is_file():
        return [f'<section id="integration-validation"> is rendered but the run has no integration-validation.json; {rerun}'] if count else []
    try:
        raw = source.read_bytes()
        verdict = json.loads(raw.decode("utf-8")).get("verdict")
    except (OSError, UnicodeDecodeError, ValueError, RecursionError, AttributeError):
        return ["integration-validation.json is not readable JSON; run integration-validation.py write again"]
    if count != 1:
        return [f'integration-validation.json exists but the report has {count} <section id="integration-validation">; {rerun}']
    tag = re.search(r'<section\b[^>]*\bid=["\']integration-validation["\'][^>]*>', html, re.IGNORECASE)
    attrs = dict(re.findall(r'\b(data-[a-z0-9-]+)=["\']([^"\']*)["\']', tag.group(0) if tag else ""))
    errors = []
    if attrs.get("data-integration-verdict") != verdict:
        errors.append(f'integration-validation section verdict {attrs.get("data-integration-verdict")!r} is not the file\'s {verdict!r}; {rerun}')
    if attrs.get("data-source-sha256") != hashlib.sha256(raw).hexdigest():
        errors.append(f"integration-validation section was rendered from another integration-validation.json; {rerun}")
    return errors


# The same bounds as report-ai.py: a block ends at the first </div> and never crosses a section boundary or another <div>.
AI_BLOCK = re.compile(r'<div class="bma-ai-sections"([^>]*)>((?:(?!</?section\b|<div\b).)*?)</div>', re.DOTALL)
AI_INERT = re.compile(r"<!--.*?(?:-->|\Z)|<(script|style|template)\b[^>]*>.*?(?:</\1\s*>|\Z)", re.DOTALL | re.IGNORECASE)
AI_SECTION_OPEN = re.compile(r'<section\b[^>]*\bid=["\']appendix-ai["\'][^>]*>', re.IGNORECASE)
AI_LINK = re.compile(r'<a\b[^>]*\bhref=["\']#appendix-ai["\']', re.IGNORECASE)
AI_NEXT_LINK = re.compile(r'<li\b[^>]*>\s*<a\b[^>]*\bhref=["\']#appendix-artifacts["\']', re.IGNORECASE)
AI_SECTION_CLOSE = re.compile(r"</section\s*>", re.IGNORECASE)
AI_TOC = re.compile(r'<nav\b[^>]*\bclass=(["\'])(?:[^"\']*\s)?toc(?:\s[^"\']*)?\1[^>]*>.*?(?:</nav\s*>|\Z)', re.DOTALL | re.IGNORECASE)
AI_CAPTION = re.compile(r"<caption\b[^>]*>(.*?)</caption>", re.DOTALL | re.IGNORECASE)
AI_BLOCK_SOURCES = (("aws-design-ai.json", "data-aws-design-ai-sha256"), ("estimation-ai.json", "data-estimation-ai-sha256"))
# The blocks report-ai.py appends to a section the host writes: name, class, section id. Each is matched with its own pattern, the
# one report-ai.py removes it with, so the hash of the rest of the report is taken over the text report-ai.py hashed. Like the
# appendix block, only a block the browser renders is the block (_live_matches), and its section ends at its first rendered </section>.
AI_ADDED_BLOCKS = (("AI migration risks", "bma-ai-risks", "exec-risks"), ("AI glossary", "bma-ai-glossary", "appendix-glossary"))
AI_ADDED_BLOCK = {
    cls: re.compile(rf'(?:^[ \t]*)?<div class="{cls}"([^>]*)>((?:(?!</?section\b|<div\b).)*?)</div>\n?', re.DOTALL | re.MULTILINE)
    for _, cls, _ in AI_ADDED_BLOCKS}
AI_GLOSSARY_TABLE = re.compile(r'<table\b[^>]*class=["\'][^"\']*\bglossary-table\b', re.IGNORECASE)


def _live_matches(pattern: re.Pattern, html: str) -> list[re.Match]:
    """Matches outside comments and inert subtrees, so a raw search agrees with _section_id_counts."""
    inert = [m.span() for m in AI_INERT.finditer(html)]
    return [m for m in pattern.finditer(html) if not any(a <= m.start() < b for a, b in inert)]


def _contents_matches(pattern: re.Pattern, html: str) -> list[re.Match]:
    """Live matches inside the contents list: <nav class="toc"> when the report has one, else the whole document.

    report-ai.py host-section makes the same test (_contents), so its rerun adds the entry this check asks for.
    """
    spans = [m.span() for m in _live_matches(AI_TOC, html)]
    return [m for m in _live_matches(pattern, html) if not spans or any(a <= m.start() < b for a, b in spans)]


def _caption_text(inner: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", "", inner).split()).casefold()


def _file_sha256(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def _validate_ai_added_block(html: str, migration_dir: Path, handoff: object, label: str, cls: str, sid: str, rerun: str) -> list[str]:
    """One block report-ai.py appends to a host section: present once, last in its section, unedited and current.
    A report without the section is not checked here; the required-section check owns that."""
    count = _section_id_counts(html).get(sid, 0)
    if count == 0:
        return []
    if count != 1:
        return [f'the {label} block needs one <section id="{sid}"> and the report has {count}; remove the extra section, then {rerun}']
    # Only a block the browser renders counts: one inside a comment or a <template> shows nothing. An open tag with no closing
    # tag inside its section is refused wherever it is, because report-ai.py refuses to write beside it.
    blocks = _live_matches(AI_ADDED_BLOCK[cls], html)
    if html.count(f'<div class="{cls}"') > len(AI_ADDED_BLOCK[cls].findall(html)):
        return [f"the {label} block has no closing tag inside its section; remove the block's remains by hand or "
                f"write the report again, then {rerun}"]
    if len(blocks) != 1:
        return [f'<section id="{sid}"> must hold exactly one {label} block written by bedrock-migration-assessment, '
                f"found {len(blocks)}; {rerun}"]
    block = blocks[0]
    opened = next(iter(_live_matches(re.compile(rf'<section\b[^>]*\bid=["\']{sid}["\'][^>]*>', re.IGNORECASE), html)), None)
    closed = next((m.start() for m in _live_matches(AI_SECTION_CLOSE, html) if m.start() >= opened.end()), -1) if opened else -1
    end = closed if closed != -1 else len(html)
    if not opened or not opened.end() <= block.start() < end:
        return [f'the {label} block sits outside <section id="{sid}">; {rerun}']
    if html[block.end():end].strip():
        return [f'the {label} block is not the last thing in <section id="{sid}">; {rerun}']
    inner = block.group(2)
    body = inner[1:-1] if len(inner) >= 2 and inner[0] == inner[-1] == "\n" else None
    attrs = dict(re.findall(r'\b(data-[a-z0-9-]+)="([^"]*)"', block.group(1)))
    errors = []
    if body is None or attrs.get("data-block-sha256") != hashlib.sha256(body.encode("utf-8")).hexdigest():
        errors.append(f"the {label} block was edited after it was written; {rerun}")
    if cls == "bma-ai-risks":
        current = _file_sha256(migration_dir / "aws-design-ai.json")
        if current is None or attrs.get("data-aws-design-ai-sha256") != current:
            errors.append(f"the {label} block was rendered from another aws-design-ai.json, or that file is missing or unreadable; {rerun}")
        accepted = handoff.get("artifacts") if isinstance(handoff, dict) else None
        if isinstance(accepted, dict) and "generation-ai.json" in accepted:
            current = _file_sha256(migration_dir / "generation-ai.json")
            if current is None or attrs.get("data-generation-ai-sha256") != current:
                errors.append(f"the {label} block was rendered from another generation-ai.json, or that file is missing or unreadable; {rerun}")
        elif attrs.get("data-generation-ai-sha256") != "none":
            errors.append(f"the {label} block was rendered from a generation-ai.json that ai-handoff.json does not record; {rerun}")
        return errors
    # The rest of the report is everything but the rendered block. report-ai.py leaves no other block of this kind behind.
    rest = (html[:block.start()] + html[block.end():]).replace("\r\n", "\n").replace("\r", "\n")
    if attrs.get("data-report-sha256") != hashlib.sha256(rest.encode("utf-8")).hexdigest():
        errors.append(f"the {label} block was written for another version of this report; {rerun}")
    if not any(opened.end() <= m.start() < block.start() for m in _live_matches(AI_GLOSSARY_TABLE, html)):
        errors.append(f'the {label} block must come after the <table class="glossary-table"> the report writes itself; '
                      f"write that table, then {rerun}")
    written = {_caption_text(c) for c in AI_CAPTION.findall(inner)}
    beside = [m.group(1) for m in _live_matches(AI_CAPTION, html) if opened.end() <= m.start() < block.start()]
    for caption in sorted({_caption_text(c) for c in beside} & written):
        errors.append(f'the glossary has a second table captioned "{caption}" beside the block that already holds it; '
                      "remove the table written by hand")
    return errors


def _validate_ai_block(html: str, migration_dir: Path | None, mode: str) -> list[str]:
    """When the run holds an AI track handed off to bedrock-migration-assessment, the report carries that skill's blocks, unedited
    and current: the appendix tables in appendix-ai, the risks group in exec-risks and the AI terms in appendix-glossary. A decision
    report carries the risks group only."""
    if migration_dir is None or mode not in ("full", "ai_only", "decision") or not (migration_dir / "ai-handoff.json").is_file():
        return []
    if not any((migration_dir / name).is_file() for name, _ in AI_BLOCK_SOURCES):
        return []
    try:
        handoff = json.loads((migration_dir / "ai-handoff.json").read_bytes())
    except (OSError, ValueError, RecursionError):
        handoff = None  # unreadable: report-ai.py refuses it too, so the block stays required
    if isinstance(handoff, dict) and handoff.get("status") == "deferred":
        return []  # report-ai.py host-section writes no block for a deferred track
    rerun = "run bedrock-migration-assessment's report-ai.py host-section on this run directory again"
    if mode == "decision":
        label, cls, sid = AI_ADDED_BLOCKS[0]
        return _validate_ai_added_block(html, migration_dir, handoff, label, cls, sid, rerun + " with --decision")
    errors = _validate_ai_appendix_block(html, migration_dir, rerun)
    for label, cls, sid in AI_ADDED_BLOCKS:
        errors.extend(_validate_ai_added_block(html, migration_dir, handoff, label, cls, sid, rerun))
    return errors


def _validate_ai_appendix_block(html: str, migration_dir: Path, rerun: str) -> list[str]:
    count = _section_id_counts(html).get("appendix-ai", 0)
    if count != 1:
        return [f'the run has an AI track but the report has {count} <section id="appendix-ai">; {rerun}']
    # Only a block the browser renders counts: one inside a comment or a <template> shows no table.
    blocks = _live_matches(AI_BLOCK, html)
    if not AI_BLOCK.search(html) and '<div class="bma-ai-sections"' in html:
        return ["the AI appendix block has no closing tag inside its section; remove the block's remains by hand or "
                f"write the report again, then {rerun}"]
    if len(blocks) != 1:
        return [f"the AI appendix must hold exactly one block written by bedrock-migration-assessment, found {len(blocks)}; {rerun}"]
    block = blocks[0]
    inner = block.group(2)
    body = inner[1:-1] if len(inner) >= 2 and inner[0] == inner[-1] == "\n" else None  # report-ai.py writes ">\n", the body, "\n</div>"
    opened = next(iter(_live_matches(AI_SECTION_OPEN, html)), None)
    closed = next((m.start() for m in _live_matches(AI_SECTION_CLOSE, html) if m.start() >= opened.end()), -1) if opened else -1
    if not opened or not opened.end() <= block.start() < (closed if closed != -1 else len(html)):
        return [f'the AI appendix block sits outside <section id="appendix-ai">; {rerun}']
    attrs = dict(re.findall(r'\b(data-[a-z0-9-]+)="([^"]*)"', block.group(1)))
    errors = []
    if body is None or attrs.get("data-block-sha256") != hashlib.sha256(body.encode("utf-8")).hexdigest():
        errors.append(f"the AI appendix block was edited after it was written; {rerun}")
    for name, attr in AI_BLOCK_SOURCES:
        try:
            current = hashlib.sha256((migration_dir / name).read_bytes()).hexdigest()
        except OSError:
            current = None
        if current is None or attrs.get(attr) != current:
            errors.append(f"the AI appendix block was rendered from another {name}, or that file is missing or unreadable; {rerun}")
    end = closed if closed != -1 else len(html)
    beside = [m.group(1) for m in _live_matches(AI_CAPTION, html)
              if opened.end() <= m.start() < end and not block.start() <= m.start() < block.end()]
    written = {_caption_text(c) for c in AI_CAPTION.findall(inner)}
    for caption in sorted({_caption_text(c) for c in beside} & written):
        errors.append(f'the AI appendix has a second table captioned "{caption}" beside the block that already holds it; '
                      "remove the table written by hand")
    if _contents_matches(AI_NEXT_LINK, html) and not _contents_matches(AI_LINK, html):
        errors.append(f"the contents list has no link to the AI appendix (#appendix-ai); {rerun}")
    return errors


def _validate_fixture_bleed(html: str, migration_dir: Path | None) -> list[str]:
    """Catch agents that copied the reference fixture verbatim into a real run.

    Only active when --migration-dir is passed (i.e. validating a real
    $MIGRATION_DIR report, not the fixture itself). Fails if the fixture canary
    ID appears, or if the report's stated migration ID does not match the run dir.
    """
    if migration_dir is None:
        return []  # fixture-self-exemption: no run dir → don't flag the canary

    errors: list[str] = []
    dir_name = migration_dir.name
    body = _readability_scope(html)

    if FIXTURE_CANARY_ID in body and dir_name != FIXTURE_CANARY_ID:
        errors.append(
            f'fixture bleed: reference canary migration ID "{FIXTURE_CANARY_ID}" appears in a '
            f'real run (--migration-dir={dir_name}) — the report was copied from the fixture'
        )

    ids_in_report = {m.group(1) for m in MIGRATION_ID_RE.finditer(body)}
    if re.fullmatch(r"\d{4}-\d{4}", dir_name) and ids_in_report and dir_name not in ids_in_report:
        errors.append(
            f'migration ID mismatch: report references {sorted(ids_in_report)} but '
            f"--migration-dir is {dir_name} — verify the report belongs to this run"
        )
    return errors


class _VisibleTextParser(HTMLParser):
    """Collect decoded text from rendered content, excluding hidden ancestors."""

    _INERT_TAGS = {"script", "style", "template"}
    _INLINE_TAGS = {
        "a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "dfn", "em",
        "i", "kbd", "mark", "q", "s", "samp", "small", "span", "strong",
        "sub", "sup", "time", "u", "var", "wbr",
    }
    _VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._inert_depth = 0
        self._stack: list[dict[str, object]] = []

    def _hidden(self) -> bool:
        return bool(self._stack and self._stack[-1]["hidden"])

    @staticmethod
    def _is_hidden(attrs: list[tuple[str, str | None]]) -> bool:
        return "hidden" in dict(attrs)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._INERT_TAGS:
            self._inert_depth += 1
            return
        if self._inert_depth > 0:
            return
        hidden = self._hidden() or self._is_hidden(attrs)
        if tag not in self._INLINE_TAGS:
            self.parts.append(" ")
        if tag not in self._VOID_TAGS:
            self._stack.append({"tag": tag, "hidden": hidden})

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        return

    def handle_endtag(self, tag: str) -> None:
        if tag in self._INERT_TAGS:
            if self._inert_depth > 0:
                self._inert_depth -= 1
            return
        if self._inert_depth > 0:
            return
        hidden = False
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index]["tag"] == tag:
                hidden = any(bool(frame["hidden"]) for frame in self._stack[index:])
                del self._stack[index:]
                break
        if tag not in self._INLINE_TAGS:
            self.parts.append(" ")
        if hidden:
            return

    def handle_data(self, data: str) -> None:
        if self._inert_depth == 0 and not self._hidden():
            self.parts.append(data)


def _plain_text(fragment: str) -> str:
    """Decoded visible text, with dashes folded so artifact prose can be matched.

    Inert subtrees (`<script>`, `<style>`, `<template>`), native-hidden
    subtrees, and HTML comments are excluded because the browser does not render
    their contents.
    """
    parser = _VisibleTextParser()
    parser.feed(fragment)
    parser.close()
    text = "".join(parser.parts)
    text = text.replace("\u2014", "-").replace("\u2013", "-")
    return re.sub(r"\s+", " ", text).strip().lower()


def _word_shingles(text: str, size: int = 4) -> set[str]:
    """Word phrases used to recognize a rendered condition without requiring a verbatim copy."""
    words = re.findall(r"[a-z0-9]+", text.lower())
    if not words:
        return set()
    if len(words) <= size:
        return {" ".join(words)}
    return {" ".join(words[i : i + size]) for i in range(len(words) - size + 1)}


def _phrase_rendered(phrase: str, rendered_text: str, max_width: int = 4) -> bool:
    """True when `rendered_text` shares a word phrase with the artifact `phrase`.

    The shingle width is the phrase's own token count, capped at `max_width`:
    a one-to-three-word condition such as "Confirm capacity" is a single
    shingle, and the rendered text must be cut at that same width or the two
    sets can never intersect (a fixed four-word cut only ever matched
    conditions of four or more words). An empty phrase has nothing to render.
    """
    words = re.findall(r"[a-z0-9]+", _plain_text(phrase))
    if not words:
        return True
    width = min(len(words), max_width)
    return bool(_word_shingles(" ".join(words), width) & _word_shingles(rendered_text, width))


def _unmatched_phrases(phrases: list[object], rendered_items: list[str]) -> list[str]:
    """Return artifact phrases that cannot be assigned distinct rendered items."""
    matched_items: dict[int, int] = {}

    def assign(phrase_index: int, seen_items: set[int]) -> bool:
        phrase = str(phrases[phrase_index])
        for item_index, item in enumerate(rendered_items):
            if item_index in seen_items or not _phrase_rendered(phrase, item):
                continue
            seen_items.add(item_index)
            previous = matched_items.get(item_index)
            if previous is None or assign(previous, seen_items):
                matched_items[item_index] = phrase_index
                return True
        return False

    for phrase_index in range(len(phrases)):
        assign(phrase_index, set())
    matched_phrases = set(matched_items.values())
    return [str(phrase) for index, phrase in enumerate(phrases) if index not in matched_phrases]


class _RenderedFragmentParser(HTMLParser):
    """Flatten a fragment into what the browser would show, in document order.

    Produces `entries` — `("heading", run)` for an `<h1>`–`<h6>`, `("li", item)`
    for each list item and `("text", run)` for any other prose, all decoded,
    lower-cased, whitespace-collapsed and dash-folded like `_plain_text` — plus
    `class_tokens`, the set of class attribute tokens on rendered start tags.
    Inert subtrees (`<script>`, `<style>`, `<template>`) and comments are
    skipped entirely, so a heading, list item or class that exists only there
    is not counted as rendered. Inline tags do not split a run ("What
    <em>would</em> flip this" stays one phrase); every other tag closes the
    current run.
    """

    _INLINE_TAGS = _DecodedTextRunParser._INLINE_TAGS
    _INERT_TAGS = _DecodedTextRunParser._INERT_TAGS
    _HEADING_TAGS = {"h1", "h2", "h3", "h4", "h5", "h6"}
    _VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr", "img", "input",
        "link", "meta", "param", "source", "track", "wbr",
    }

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.entries: list[tuple[str, str]] = []
        self.class_tokens: set[str] = set()
        self._inert_depth = 0
        self._stack: list[dict[str, object]] = []
        self._li_depth = 0
        self._heading_depth = 0
        self._buf: list[str] = []

    def _hidden(self) -> bool:
        return bool(self._stack and self._stack[-1]["hidden"])

    @staticmethod
    def _is_hidden(attrs: list[tuple[str, str | None]]) -> bool:
        return "hidden" in dict(attrs)

    def _pop_to(self, tag: str) -> bool:
        for index in range(len(self._stack) - 1, -1, -1):
            if self._stack[index]["tag"] == tag:
                popped = self._stack[index:]
                del self._stack[index:]
                return any(bool(frame["hidden"]) for frame in popped)
        return False

    def _flush(self) -> None:
        text = _plain_text(" ".join(self._buf))
        self._buf = []
        if not text:
            return
        if self._li_depth:
            kind = "li"
        elif self._heading_depth:
            kind = "heading"
        else:
            kind = "text"
        self.entries.append((kind, text))

    def _record_classes(self, attrs: list[tuple[str, str | None]]) -> None:
        for name, value in attrs:
            if name == "class" and value:
                self.class_tokens.update(value.split())

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._INERT_TAGS:
            self._inert_depth += 1
            return
        if self._inert_depth > 0:
            return
        hidden = self._hidden() or self._is_hidden(attrs)
        if tag not in self._VOID_TAGS:
            self._stack.append({"tag": tag, "hidden": hidden})
        if hidden:
            return
        self._record_classes(attrs)
        if tag not in self._INLINE_TAGS:
            self._flush()
        if tag == "li":
            self._li_depth += 1
        elif tag in self._HEADING_TAGS:
            self._heading_depth += 1

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._INERT_TAGS or self._inert_depth > 0 or self._hidden():
            return
        if self._is_hidden(attrs):
            return
        self._record_classes(attrs)
        if tag not in self._INLINE_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        if tag in self._INERT_TAGS:
            if self._inert_depth > 0:
                self._inert_depth -= 1
            return
        if self._inert_depth > 0:
            return
        hidden = self._pop_to(tag)
        if hidden or self._hidden():
            return
        if tag not in self._INLINE_TAGS:
            self._flush()
        if tag == "li" and self._li_depth > 0:
            self._li_depth -= 1
        elif tag in self._HEADING_TAGS and self._heading_depth > 0:
            self._heading_depth -= 1

    def handle_data(self, data: str) -> None:
        if self._inert_depth == 0 and not self._hidden():
            self._buf.append(data)

    def close(self) -> None:
        super().close()
        self._flush()


def _rendered_fragment(fragment: str) -> _RenderedFragmentParser:
    parser = _RenderedFragmentParser()
    parser.feed(fragment)
    parser.close()
    return parser


def _rendered_list_after_heading(
    entries: list[tuple[str, str]], heading_phrase: str
) -> list[str] | None:
    """Items of the rendered list that `heading_phrase` introduces.

    Two rendered shapes introduce the list, both legitimate under the report
    specs ("short unordered list"):

    - a heading (preferred) or prose run carrying the phrase, such as
      `<h3>What would flip this</h3>`, then the list. Lead-in prose between the
      heading and the first `<li>` is skipped; the items run ends at the first
      non-item entry after it, and reaching another heading before any item
      means the list is empty.
    - a list item carrying the phrase as an inline label, such as
      `<li>What would flip this: …</li>`. The remainder of that item plus its
      following sibling items are the list.

    Returns None when no rendered run carries the phrase, and an empty list when
    the phrase is present but no item renders under it (heading only, empty
    `<ul>`).
    """

    def items_from(start: int) -> list[str]:
        items: list[str] = []
        for kind, text in entries[start:]:
            if kind != "li":
                break
            items.append(text)
        return items

    for wanted in ("heading", "text", "li"):
        for index, (kind, text) in enumerate(entries):
            if kind != wanted or heading_phrase not in text:
                continue
            if kind == "li":
                remainder = text.split(heading_phrase, 1)[1].lstrip(" :;,.-")
                return ([remainder] if remainder else []) + items_from(index + 1)
            for offset, (next_kind, _next_text) in enumerate(entries[index + 1 :], index + 1):
                if next_kind == "li":
                    return items_from(offset)
                if next_kind == "heading":
                    break
            return []
    return None


def _iter_aws_services(node: object):
    if isinstance(node, dict):
        service = node.get("aws_service")
        if isinstance(service, str):
            yield service
        for value in node.values():
            yield from _iter_aws_services(value)
    elif isinstance(node, list):
        for item in node:
            yield from _iter_aws_services(item)


def _design_has_clusters(aws_design: dict | None) -> bool:
    if not aws_design:
        return False
    clusters = aws_design.get("clusters")
    return isinstance(clusters, list) and len(clusters) > 0


def _design_has_deferred_service(aws_design: dict | None) -> bool:
    if not aws_design:
        return False
    return any(
        service.strip().lower().startswith("deferred")
        for service in _iter_aws_services(aws_design)
    )


def _what_if_column_errors(section: str) -> list[str]:
    """Workshop compare tables must carry the decision-core column set."""
    header = re.search(r"<thead\b.*?</thead>", section, re.DOTALL | re.IGNORECASE)
    if not header:
        return [
            "what-if-scenarios must contain a table whose header includes "
            "Scenario, Region, HA, Compute, Arch, the three monthly tiers, and Complexity"
        ]
    text = _plain_text(header.group(0))
    missing: list[str] = []
    for label, present in (
        ("Scenario", "scenario" in text),
        ("Region", "region" in text),
        ("HA", "ha" in text or "availability" in text),
        ("Compute", "compute" in text),
        ("Arch", "arch" in text),
        ("Complexity", "complexity" in text),
    ):
        if not present:
            missing.append(label)
    if not ("premium" in text and "balanced" in text and "optimized" in text):
        missing.append("Premium/Balanced/Optimized")
    if not missing:
        return []
    return [
        "what-if-scenarios table is missing decision-core column(s): "
        + ", ".join(missing)
        + " (report-decision-core.md Section 3b)"
    ]


def _validate_decision_core_render(
    html: str,
    estimation_infra: dict | None,
    aws_design: dict | None,
    *,
    mode: str,
    migration_dir: Path | None,
) -> list[str]:
    """Fail when artifact fields that the decision core requires are not rendered.

    REPORT_OK used to mean "the section IDs exist." A report can satisfy that
    and still omit the verdict headline, hero metrics, flip conditions, the
    specialist callout, and the architecture section. These checks fire only
    when the corresponding artifact data was passed in, so a pre-extension
    estimate is not rejected for fields it does not have.
    """
    if mode not in ("full", "decision"):
        return []
    errors: list[str] = []
    summary = _section_html(html, "decision-summary") or ""
    summary_text = _plain_text(summary)
    # Rendered view of the summary: class tokens and list items are read from
    # elements the browser shows, so markup that exists only inside a
    # <template> (or a comment) cannot satisfy a check.
    rendered = _rendered_fragment(summary)
    recommendation = (estimation_infra or {}).get("recommendation") or {}

    if recommendation:
        if "metric-hero" not in rendered.class_tokens:
            errors.append(
                "recommendation block exists but decision-summary has no hero metric "
                '(render the AWS run rate and migration shape with class="metric-hero")'
            )
        outcome = recommendation.get("outcome") or recommendation.get("outcome_label")
        if outcome and "verdict-headline" not in rendered.class_tokens:
            errors.append(
                "recommendation.outcome exists but decision-summary has no "
                'verdict-headline (render outcome_label as <p class="verdict-headline">)'
            )

    flips = recommendation.get("would_flip_if")
    if isinstance(flips, list) and flips:
        items = _rendered_list_after_heading(rendered.entries, "what would flip")
        if items is None:
            errors.append(
                "recommendation.would_flip_if is non-empty but decision-summary has no "
                '"What would flip this" list'
            )
        else:
            # The heading alone is not the content: every artifact flip condition
            # must appear as a rendered item of that list.
            missing = _unmatched_phrases(flips, items)
            if missing:
                errors.append(
                    f'"What would flip this" list renders {len(flips) - len(missing)} of '
                    f"{len(flips)} recommendation.would_flip_if entries — missing: "
                    + "; ".join(f'"{flip}"' for flip in missing)
                )

    tracks = recommendation.get("track_outcomes")
    if isinstance(tracks, list) and tracks and "by track" not in summary_text:
        errors.append(
            "recommendation.track_outcomes exists but decision-summary has no "
            '"By track" disposition line'
        )

    conditions = recommendation.get("conditions")
    if (
        recommendation.get("outcome") == "conditional_go"
        and isinstance(conditions, list)
        and conditions
    ):
        # The spec renders conditions[] as a checklist, so match each condition
        # against the rendered list items only. Scanning the whole summary let a
        # one-word condition ("Confirm") be satisfied by that word anywhere in
        # the verdict prose, so it could never be reported as omitted.
        checklist = [text for kind, text in rendered.entries if kind == "li"]
        for condition in conditions:
            if not any(_phrase_rendered(str(condition), item) for item in checklist):
                errors.append(
                    "recommendation.conditions is non-empty but decision-summary does "
                    "not render that condition as a checklist (a shared phrase from the "
                    "artifact condition is missing)"
                )
                break

    if _design_has_deferred_service(aws_design) and "specialist engagement" not in summary_text:
        errors.append(
            'aws-design.json maps a service to "Deferred — specialist engagement" but '
            "decision-summary has no specialist-engagement callout"
        )

    if mode == "full" and _design_has_clusters(aws_design):
        if _section_html(html, "exec-architecture") is None:
            errors.append(
                'aws-design.json has clusters but no <section id="exec-architecture"> '
                "(the architecture overview is required in full mode)"
            )

    risks = re.search(r'<section\b[^>]*\bid=["\']exec-risks["\']', html, re.IGNORECASE)
    assumptions = re.search(
        r'<section\b[^>]*\bid=["\']exec-assumptions["\']', html, re.IGNORECASE
    )
    if risks and assumptions and assumptions.start() < risks.start():
        errors.append(
            "exec-assumptions must follow exec-risks — the assumptions panel is the "
            "last executive section (report-decision-core.md Section 8)"
        )

    risks_html = _section_html(html, "exec-risks")
    if risks_html is not None and not re.search(r"<table\b", risks_html, re.IGNORECASE):
        errors.append(
            "exec-risks must render risks in a table (impact, likelihood, mitigation), "
            "not a bullet list"
        )

    if migration_dir is not None:
        index_path = migration_dir / "scenarios" / "index.json"
        if index_path.is_file():
            try:
                index = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                index = None
            scenarios = (index or {}).get("scenarios") or []
            section = _section_html(html, "what-if-scenarios")
            if len(scenarios) >= 2 and section is not None:
                errors.extend(_what_if_column_errors(section))

    return errors


def _required_ids_for(mode: str, profile: str | None) -> list[str]:
    """Required-section set for `mode`, swapped for the profile's own when given."""
    if profile is not None:
        sets = SKILL_PROFILES[profile]["required_sections"]
        if mode not in sets:
            raise ValueError(
                f"profile {profile!r} has no required-section set for mode {mode!r}"
            )
        return sets[mode]
    if mode == "ai_only":
        return AI_ONLY_REQUIRED_SECTION_IDS
    if mode == "decision":
        return DECISION_REQUIRED_SECTION_IDS
    return REQUIRED_SECTION_IDS


def validate_report(
    html: str,
    estimation_infra: dict | None = None,
    estimation_ai: dict | None = None,
    aws_design: dict | None = None,
    *,
    require_toc: bool = True,
    check_readability: bool = True,
    migration_dir: Path | None = None,
    mode: str = "full",
    profile: str | None = None,
) -> list[str]:
    errors: list[str] = []

    required_ids = _required_ids_for(mode, profile)
    # Default checks a SKILL_PROFILES entry switches off; empty without --profile.
    skips = SKILL_PROFILES[profile]["skip"] if profile is not None else {}
    errors.extend(_validate_required_sections(html, required_ids))

    if mode == "decision":
        # No Generate artifacts exist at decision time: appendices are forbidden.
        counts = _section_id_counts(html)
        for sid in counts:
            if sid.startswith("appendix-"):
                errors.append(
                    f'decision mode forbids <section id="{sid}"> — the decision report '
                    "has no appendices; the full migration report (Generate) carries them"
                )

    if require_toc:
        if not _toc_hrefs(html):
            errors.append('missing <nav class="toc"> with href="#section-id" links')
        errors.extend(_validate_toc(html, required_ids))
        errors.extend(_validate_decision_first(html))

    for pattern, label in FORBIDDEN_PATTERNS:
        if re.search(pattern, html, re.IGNORECASE):
            errors.append(f"forbidden content: {label}")

    if check_readability:
        errors.extend(_validate_readability(html))
        errors.extend(_validate_currency_formatting(html))
        errors.extend(_validate_exec_vocabulary(html))
        errors.extend(
            _validate_decision_language(
                html, estimation_infra, check_stay_if="stay_if_heading" not in skips
            )
        )
        # Normal generated reports require a TOC. Use the same signal to
        # enforce the visual shell while preserving --no-require-toc as the
        # lightweight escape hatch for deliberately minimal unit fixtures.
        if require_toc:
            errors.extend(_validate_visual_contract(html))
    # Accessibility semantics are independent of prose/readability checks.
    # --no-require-toc remains the deliberate escape hatch for minimal unit
    # fixtures, but --no-readability must never disable HTML accessibility.
    if require_toc:
        errors.extend(_validate_accessibility(html))

    for section_id, min_depth in MIN_CONTENT_DEPTH.items():
        section = _section_html(html, section_id)
        if section is None:
            continue
        floor = min_depth
        if section_id == "appendix-services":
            accounted = _accounted_service_count(estimation_infra)
            # A one-resource estate has one truthful row. Do not demand a second
            # row that the design does not have. A larger estate keeps the stub
            # floor, so a single row of a many-service report still fails.
            if accounted is not None and accounted < min_depth:
                floor = accounted
        depth = _section_content_depth(section_id, section)
        if floor > 0 and depth < floor:
            errors.append(
                f"appendix section id={section_id} has insufficient content ({depth}), "
                f"need >= {floor}"
            )

    for stub in APPENDIX_STUB_PATTERNS:
        if stub.search(html):
            errors.append(
                "appendix appears to be a stub (links to JSON only) — "
                "expand per generate-artifacts-report.md"
            )

    if "draft for review" not in html.lower():
        errors.append('footer must contain "draft for review" disclaimer')

    if estimation_infra and estimation_infra.get("projected_costs", {}).get("breakdown", {}).get(
        "security_baseline"
    ):
        ok, msg = _has_guardduty_or_baseline(html, estimation_infra)
        if not ok:
            errors.append(msg)

    # Combined AWS monthly run-rate section required only when BOTH estimate
    # artifacts exist (not AI-only runs). exec-tco is a legacy structural ID.
    if estimation_infra is not None and estimation_ai is not None:
        counts = _section_id_counts(html)
        if counts.get("exec-tco", 0) != 1:
            errors.append(
                "when both estimation-infra.json and estimation-ai.json exist, "
                'include exactly one <section id="exec-tco"> with the combined '
                "infra+AI estimated AWS monthly run rate"
            )

    # Security teaser must exist in the exec flow when a baseline is estimated.
    errors.extend(_validate_security_teaser(html, estimation_infra))

    # Decision summary must state a one-sentence verdict when a recommendation exists.
    errors.extend(_validate_verdict(html, estimation_infra))
    errors.extend(
        _validate_cost_figures(html, estimation_infra, require_anchors=require_toc)
    )
    errors.extend(
        _validate_combined_cost_figures(
            html, estimation_infra, estimation_ai, require_anchors=require_toc
        )
    )
    errors.extend(_validate_activate_link(html))
    if require_toc:
        errors.extend(_validate_share_section(html, estimation_infra, estimation_ai))
    if mode in ("full", "ai_only") and require_toc and "glossary" not in skips:
        errors.extend(_validate_glossary_table(html))

    # Ordered action lists and configuration provenance (when sections present).
    errors.extend(_validate_action_lists(html))
    if "appendix_config_columns" not in skips:
        errors.extend(_validate_appendix_config(html))

    # Dedicated Cost Optimization section when Estimate emitted opportunities.
    if "optimization_sections" not in skips:
        errors.extend(
            _validate_optimization_sections(
                html,
                estimation_infra,
                estimation_ai,
                aws_design,
                mode=mode,
                require_toc=require_toc,
            )
        )

    # Decision-core content. --no-require-toc remains the escape hatch for
    # minimal unit fixtures; a normal Generate or Decision report must render
    # the artifact fields, not only the section IDs.
    if require_toc:
        errors.extend(
            _validate_decision_core_render(
                html,
                estimation_infra,
                aws_design,
                mode=mode,
                migration_dir=migration_dir,
            )
        )

    # Catch verbatim copies of the reference fixture into a real run.
    errors.extend(_validate_fixture_bleed(html, migration_dir))
    errors.extend(_validate_integration_section(html, migration_dir))
    errors.extend(_validate_access_section(html, migration_dir))
    errors.extend(_validate_ai_block(html, migration_dir, mode))

    # What-if workshop scenario table — required when ≥2 scenarios were snapshotted.
    if migration_dir is not None:
        index_path = migration_dir / "scenarios" / "index.json"
        if index_path.is_file():
            try:
                index = json.loads(index_path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                index = None
            scenarios = (index or {}).get("scenarios") or []
            counts = _section_id_counts(html)
            if len(scenarios) >= 2 and counts.get("what-if-scenarios", 0) < 1:
                errors.append(
                    'scenarios/index.json has ≥2 scenarios but no '
                    '<section id="what-if-scenarios"> (workshop compare table is '
                    "required in the migration report when variants exist)"
                )

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate migration-report.html")
    parser.add_argument("report_path", type=Path, help="Path to migration-report.html")
    parser.add_argument("--estimation-infra", type=Path, default=None)
    parser.add_argument("--estimation-ai", type=Path, default=None)
    parser.add_argument(
        "--aws-design",
        type=Path,
        default=None,
        help="aws-design.json. When RDS/Aurora/Fargate/Lambda is in the design, "
        "the Cost Optimization section must include a Savings Plan or Reserved "
        "Instance row if optimization_opportunities exist.",
    )
    parser.add_argument(
        "--migration-dir",
        type=Path,
        default=None,
        help="Migration output dir ($MIGRATION_DIR). Enables fixture-bleed detection: "
        "the report's migration ID must match this folder, and the reference fixture's "
        "canary ID must not appear in a real run.",
    )
    parser.add_argument(
        "--no-require-toc",
        action="store_true",
        help="Skip TOC requirement (for minimal test fixtures)",
    )
    parser.add_argument(
        "--no-readability",
        action="store_true",
        help="Skip customer-facing readability checks (Rubric:/Section N/intensifiers/dates)",
    )
    parser.add_argument(
        "--mode",
        choices=["full", "decision", "ai_only"],
        default="full",
        help="full = migration-report.html (default); decision = decision-report.html "
        "written at the post-Estimate Decision gate (exec sections + CTA, no appendices)",
    )
    parser.add_argument(
        "--profile",
        choices=sorted(SKILL_PROFILES),
        default=None,
        help="Skill profile (see SKILL_PROFILES): swaps in that skill's required-section "
        "set and switches off the default checks the profile names. Omit for the "
        "gcp-derived default contract.",
    )
    args = parser.parse_args()
    if args.profile and args.mode not in SKILL_PROFILES[args.profile]["required_sections"]:
        parser.error(f"--profile {args.profile} does not define --mode {args.mode}")

    if not args.report_path.is_file():
        print(f"REPORT_FAIL | file={args.report_path} | reason=not_found", file=sys.stderr)
        return 1

    html = args.report_path.read_text(encoding="utf-8")

    estimation_infra = None
    if args.estimation_infra and args.estimation_infra.is_file():
        estimation_infra = json.loads(args.estimation_infra.read_text(encoding="utf-8"))

    estimation_ai = None
    if args.estimation_ai and args.estimation_ai.is_file():
        estimation_ai = json.loads(args.estimation_ai.read_text(encoding="utf-8"))

    aws_design = None
    if args.aws_design and args.aws_design.is_file():
        aws_design = json.loads(args.aws_design.read_text(encoding="utf-8"))

    shape_errors = _estimate_shape_errors(
        {
            name: doc
            for name, path, doc in (
                ("estimation-infra.json", args.estimation_infra, estimation_infra),
                ("estimation-ai.json", args.estimation_ai, estimation_ai),
            )
            if path and path.is_file()
        }
    )
    if shape_errors:
        print("REPORT_FAIL | migration-report.html", file=sys.stderr)
        for err in shape_errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    errors = validate_report(
        html,
        estimation_infra,
        estimation_ai,
        aws_design,
        require_toc=not args.no_require_toc,
        check_readability=not args.no_readability,
        migration_dir=args.migration_dir,
        mode=args.mode,
        profile=args.profile,
    )
    if errors:
        print("REPORT_FAIL | migration-report.html", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    counts = _section_id_counts(html)
    optional_present = [sid for sid in OPTIONAL_SECTION_IDS if counts.get(sid, 0) >= 1]
    required_count = len(_required_ids_for(args.mode, args.profile))
    mode_tag = "" if args.mode == "full" else f"mode={args.mode} | "
    if args.profile:
        mode_tag += f"profile={args.profile} | "
    print(
        f"REPORT_OK | {mode_tag}structure=complete | sections="
        + str(required_count)
        + f"/{required_count}"
        + (f" | optional={','.join(optional_present)}" if optional_present else "")
        + " | note=verify dollar figures against estimation JSON before sign-off"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
