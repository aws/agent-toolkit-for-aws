#!/usr/bin/env python3
"""Render the Supabase to Aurora migration plan (HTML plus Markdown twin).

Assess step A5 writes the plan the user reads before anything is created on AWS.
This helper renders both files from the Assess artifacts so the agent does not
type thirteen sections twice by hand. The rules it follows live in
references/shared/report-template.md. validate-supabase-migration-plan.py is the
gate and still runs afterwards: this script never calls it and never weakens it.

Inputs, read from the migration directory (nothing is written back to them):
  source-inventory.json, preferences.json, cost-estimate.json,
  decision-summary.md, .phase-status.json
Outputs, overwritten in the same directory:
  migration-plan.html, migration-plan.md

The output is deterministic: the same inputs give the same bytes, with no
timestamps. Standard library only. No network, no subprocess, no AWS calls.
Every value that comes from the database, the workspace or the user is escaped.
The narrative (verdict, risks, strategy, rollback, cutover, open items) is derived
from the stored data and decisions, never from a project name.

Exit 0 and print "RENDERED <html path> <markdown path>". On a missing or invalid
input, or a template it cannot use, exit 1 with one line on stderr and write nothing.

Usage:
  python3 render-supabase-migration-plan.py --mode decision --migration-dir "$MIGRATION_DIR"
  python3 render-supabase-migration-plan.py --mode confirmed --migration-dir "$MIGRATION_DIR"
"""

from __future__ import annotations

import argparse
import datetime
import html
import json
import os
import re
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

# --------------------------------------------------------------------------
# Fixed vocabulary. The validator defines the same values and a test compares
# the two, so the renderer and the gate cannot drift.
# --------------------------------------------------------------------------

REPORT_TITLE = "Supabase to Aurora PostgreSQL Migration Plan"

SECTION_ORDER = [
    "decision-summary",
    "source-inventory",
    "feature-audit",
    "migration-strategy",
    "target-config",
    "network-plan",
    "exec-costs",
    "exec-risks",
    "rollback-plan",
    "cutover-plan",
    "phases-and-gates",
    "exec-assumptions",
    "plan-approvals",
]

SECTION_TITLES = {
    "decision-summary": "Migration Plan Summary",
    "source-inventory": "Source Database Inventory",
    "feature-audit": "Supabase Features and AWS Replacements",
    "migration-strategy": "Migration Path and Strategy",
    "target-config": "Target Aurora Configuration",
    "network-plan": "Network and Connectivity Plan (Preliminary)",
    "exec-costs": "Estimated Monthly Cost Comparison",
    "exec-risks": "Top Risks",
    "rollback-plan": "Rollback Plan",
    "cutover-plan": "Cutover Plan",
    "phases-and-gates": "Phases and Gates",
    "exec-assumptions": "Assumptions and Open Items",
    "plan-approvals": "Approvals",
}

DECISION_NAMES = [
    "Target engine",
    "App refactoring scope",
    "Connectivity method",
    "Migration approach",
    "DMS involvement",
    "Instance sizing",
    "RLS handling",
    "Cutover strategy",
    "Rollback strategy",
    "Cost estimation scope",
]

FEATURE_ROWS = [
    "Auth",
    "Storage",
    "Realtime",
    "Edge Functions",
    "PostgREST/SDK",
    "Row-Level Security",
]
# feature-audit row -> key under "features" in source-inventory.json and preferences.json
FEATURE_KEYS = {
    "Auth": "auth",
    "Storage": "storage",
    "Realtime": "realtime",
    "Edge Functions": "edge_functions",
    "PostgREST/SDK": "postgrest",
    "Row-Level Security": "rls",
}

PATH_LABELS = {
    "offline": "Offline",
    "online-native-replication": "Online (native replication)",
    "online-dms": "Online (DMS)",
    "hybrid": "Hybrid",
}
MODE_LABELS = {"full_path": "Full Path", "fast_path": "Fast Path"}
PRICING_METHOD_LABELS = {
    "aws_pricing_mcp": "AWS Pricing MCP server",
    "price_list_api": "AWS Price List API",
    "published_rates": "Published AWS rates",
}

RISK_HEADERS = ["Risk", "Impact", "Likelihood", "Mitigation"]
MAX_RISK_ROWS = {"fast_path": 4}
ROUNDING_NOTE = "Each figure is rounded separately, so the parts may not add up to the total."
# Where the current Supabase monthly figure came from. OPTIONAL in cost-estimate.json and preferences.json.
CURRENT_MONTHLY_SOURCES = ("mcp", "user_stated", "unknown")
CURRENT_COST_SOURCE_LINES = {
    "mcp": "Source of the Supabase figure: the plan read through the Supabase MCP.",
    "user_stated": "Source of the Supabase figure: stated by you.",
    "unknown": "Source of the Supabase figure: unknown.",
}
ZERO_BASELINE_SENTENCE = "Supabase today is $0 per month, so this migration adds cost. It does not save money."
FREE_PLAN_NAMES = frozenset({"free", "free tier", "free plan"})


def is_free_plan(value: object) -> bool:
    """True for the spellings of the Supabase Free plan: Free, Free tier, Free plan, in any
    case, with surrounding or repeated whitespace ignored. Anything else, including a
    non-string, is not Free. The same function is defined in validate-supabase-migration-plan.py
    and a test keeps the two in step."""
    if not isinstance(value, str):
        return False
    return " ".join(value.split()).casefold() in FREE_PLAN_NAMES


FREE_PLAN_CHANGE_SENTENCES = {
    "always_on": (
        "A Free project has no automatic backups or point-in-time recovery and is paused after one week of "
        "inactivity (Supabase pricing page, checked 2026-10-21). Aurora keeps automated backups with "
        "point-in-time restore for the retention period you choose, and the cluster stays available all the time. "
        "That is a change in what you get, not a saving."
    ),
    "auto_pause": (
        "A Free project has no automatic backups or point-in-time recovery and is paused after one week of "
        "inactivity (Supabase pricing page, checked 2026-10-21). Aurora keeps automated backups with "
        "point-in-time restore for the retention period you choose. This cluster pauses when idle and resumes on "
        "the next request, which is a shorter pause than a week and ends by itself. "
        "That is a change in what you get, not a saving."
    ),
}
FOOTER_TEXT = (
    "Generated by Supabase to AWS Migration Advisor - draft for review; "
    "verify figures before sign-off."
)
FOOTER_MD = "_Draft for review; verify figures before sign-off._"
APPROVAL_NOTE = "No AWS resource is created and no application code changes before the plan is confirmed."
ENGINE_MINOR_NOTE = "newest available minor, confirmed at Mobilize"
PRIOR_MIGRATION_SENTENCE = (
    "The source holds awsdms tables or the account holds DMS resources named after this app, "
    "which points to an earlier migration of this database."
)
AUTO_PAUSE_ASSUMPTION_ID = "Q17"
AUTO_PAUSE_NOTE = "Automatic pause: the first request after idle waits for a resume."
DMS_COST_SENTENCE = (
    "The AWS DMS replication instance is not part of these figures. It is priced at Mobilize from the "
    "AWS Price List and runs only while the migration runs."
)
DUAL_STACK_SENTENCE = (
    "Online migration for an IPv6-only source is covered under Dual-Stack connectivity "
    "in the prerequisites reference."
)

IPV6_ONLINE_ROUTE_SENTENCE = (
    "For an IPv6-only source the online route is DMS in dual-stack mode, DMS over the Supabase IPv4 add-on "
    "with a NAT gateway and a private replication instance (Route C, the architecture; the user verifies it "
    "in their own environment), native replication over the IPv4 add-on path, native replication through a "
    "relay instance you operate, or native replication "
    "from a publicly accessible dual-stack Aurora writer when you require that. A direct subscription "
    "from a private dual-stack writer timed out in the tests listed under Verification status in the "
    "prerequisites reference."
)
PUBLIC_DMS_INSTANCE_SENTENCE = (
    "Route A: the DMS replication instance will have a public address, because it must reach an IPv6-only "
    "source. You are asked before it is created. Aurora stays private."
)
PUBLIC_DMS_INSTANCE_OFFER_SENTENCE = (
    "If you choose Route A, the DMS replication instance will have a public address, because it must reach an "
    "IPv6-only source. You are asked before it is created. Aurora stays private. Route B2 (a relay host you "
    "operate) and Route C (the IPv4 add-on with a NAT gateway) keep the replication instance private."
)
NETWORK_ROUTE_VALUES = ("public_dual_stack", "private_relay", "private_nat", "undecided")
NATIVE_REPLICATION_PATHS = ("online-native-replication", "hybrid")
TEMPLATE_RELATIVE = Path("references") / "shared" / "report-template.md"
INPUT_NAMES = (
    "source-inventory.json",
    "preferences.json",
    "cost-estimate.json",
    "decision-summary.md",
    ".phase-status.json",
)
OUTPUT_NAMES = ("migration-plan.html", "migration-plan.md")

ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HTML_FENCE_RE = re.compile(r"^```html[ \t]*\n(.*?)^```[ \t]*$", re.S | re.M)
STYLE_RE = re.compile(r"<style[\s>].*?</style>", re.S | re.I)
CSS_FORBIDDEN = (
    (re.compile(r"var\s*\(", re.I), "var()"),
    (re.compile(r":root\b", re.I), ":root"),
    (re.compile(r"(?<![\w-])--[A-Za-z0-9_-]+\s*:"), "a custom property declaration"),
)


class RenderError(Exception):
    """A missing or invalid input. The message is the one line shown to the user."""


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def ws(value: object) -> str:
    """Collapse whitespace so a value never breaks a table row or a list item."""
    return " ".join(str(value).split())


def dig(data: object, *path: str, default: object = None) -> object:
    """Read a nested key, returning default when any step is missing or not an object."""
    for key in path:
        if not isinstance(data, dict) or key not in data:
            return default
        data = data[key]
    return data


def as_dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def as_list(value: object) -> list:
    return value if isinstance(value, list) else []


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def text_or(value: object, fallback: str = "") -> str:
    if isinstance(value, str) and value.strip():
        return ws(value)
    return fallback


def join_words(items: list[str]) -> str:
    """["a"] -> a, ["a", "b"] -> a and b, ["a", "b", "c"] -> a, b, and c."""
    if len(items) <= 1:
        return "".join(items)
    if len(items) == 2:
        return items[0] + " and " + items[1]
    return ", ".join(items[:-1]) + ", and " + items[-1]


def plural(count: int, singular: str, many: str | None = None) -> str:
    word = singular if count == 1 else (many or singular + "s")
    return str(count) + " " + word


NUMBER_WORDS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six",
    7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven", 12: "twelve",
}


def number_word(count: int) -> str:
    return NUMBER_WORDS.get(count, str(count))


def capitalize(text: str) -> str:
    return text[:1].upper() + text[1:]


def plain_number(value: float) -> str:
    """160.0 -> 160 and 0.5 -> 0.5, the way a person writes the number."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def round_half_up(value: float, places: int = 0) -> Decimal:
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def money(value: object) -> str:
    """Whole dollars (half up) for monthly figures, cents only below two dollars."""
    if not is_number(value):
        return "Unknown"
    whole = round_half_up(value)
    if abs(whole) >= 2:
        return "$" + str(int(whole))
    if value == 0:
        return "$0"
    return "$" + str(round_half_up(value, 2))


def rate_text(value: object) -> str:
    """A per-unit rate keeps at least two decimals, for example 0.12."""
    number = Decimal(str(value))
    shown = format(number.normalize(), "f")
    if "." not in shown:
        return shown + ".00"
    if len(shown.split(".")[1]) < 2:
        return shown + "0"
    return shown


def percent(value: object) -> str:
    whole = int(round_half_up(value))
    return ("+" if whole > 0 else "") + str(whole) + "%"


def size_text(size_gb: object) -> str:
    if not is_number(size_gb):
        return "size unknown"
    if size_gb >= 0.1:
        return format(size_gb, "g") + " GB"
    megabytes = round_half_up(size_gb * 1024)
    if megabytes < 1:
        return "less than 1 MB"
    return str(int(megabytes)) + " MB"


def humanize(token: str) -> str:
    return capitalize(ws(token.replace("_", " ")))


def strip_markdown(text: str) -> str:
    """The same reduction the validator applies to decision-summary.md cells."""
    return ws(re.sub(r"[`*]|(?<!\w)_|_(?!\w)", "", text))


# --------------------------------------------------------------------------
# Inline segments and escaping
#   plain text            "text"
#   cost anchor           ("a", data-cost-key, "text")
#   bold                  ("b", "text")
#   impact/likelihood tag ("badge", "impact"|"like", "Label")
# --------------------------------------------------------------------------


def squash(value: object) -> str:
    """Collapse whitespace runs to one space but keep the edges, so inline pieces still join with their spaces."""
    return re.sub(r"\s+", " ", str(value))


def sentence(value: object) -> str:
    """The text as one sentence: stripped, and closed with a full stop when it has no end mark."""
    text = ws(value)
    return text if not text or text[-1] in ".!?" else text + "."


def h(value: object) -> str:
    return html.escape(squash(value), quote=True)


_MD_SPECIAL = re.compile(r"[\\`<*\[\]]|!(?=\[)|(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])|&(?=#?\w+;)")
_MD_BLOCK_START = re.compile(r"^( {0,3})(#+(?=\s|$)|>|[-+](?=\s)|\d+[.)](?=\s))")


def md_escape(value: object, cell: bool = False, lead: bool = True) -> str:
    """Text as literal Markdown: a database or user value never becomes a link, an image, emphasis or an entity.

    Backslash, backtick, "<", "*", "[" and "]" are always escaped, "!" before "[", "_" except between two letters or digits
    (where it cannot form emphasis), "&" where it starts an entity, "|" in a table cell, and, when the text starts a
    paragraph (lead), a heading, quote or list marker. The validator removes the same backslashes before it
    compares the twin with the HTML.
    """
    text = _MD_SPECIAL.sub(lambda m: "\\" + m.group(0), squash(value))
    if cell:
        return text.replace("|", "\\|")
    if not lead:
        return text

    def block(m: re.Match) -> str:
        marker = m.group(2)
        if marker[0].isdigit():
            return m.group(1) + marker[:-1] + "\\" + marker[-1]
        return m.group(1) + "\\" + marker

    return _MD_BLOCK_START.sub(block, text)


def inline_html(parts: object) -> str:
    if isinstance(parts, str):
        return h(parts)
    out: list[str] = []
    for part in parts:
        if isinstance(part, str):
            out.append(h(part))
        elif part[0] == "a":
            out.append('<strong data-cost-key="' + h(part[1]) + '">' + h(part[2]) + "</strong>")
        elif part[0] == "b":
            out.append("<strong>" + h(part[1]) + "</strong>")
        elif part[0] == "badge":
            label = ws(part[2])
            out.append(
                '<span class="badge badge-' + part[1] + "-" + h(label.lower()) + '">' + h(label) + "</span>"
            )
    return "".join(out)


def cell_html(parts: object) -> str:
    """A table cell: an anchor becomes a span, so the figure stays machine-readable."""
    if isinstance(parts, str):
        return h(parts)
    out: list[str] = []
    for part in parts:
        if not isinstance(part, str) and part[0] == "a":
            out.append('<span data-cost-key="' + h(part[1]) + '">' + h(part[2]) + "</span>")
        else:
            out.append(inline_html([part]))
    return "".join(out)


def inline_plain(parts: object) -> str:
    if isinstance(parts, str):
        return ws(parts)
    out: list[str] = []
    for part in parts:
        if isinstance(part, str):
            out.append(part)
        elif part[0] in ("a", "b"):
            out.append(part[-1])
        elif part[0] == "badge":
            out.append(part[2])
    return ws("".join(out))


def inline_md(parts: object, cell: bool = False) -> str:
    if isinstance(parts, str):
        return md_escape(parts, cell)
    out: list[str] = []
    for index, part in enumerate(parts):
        lead = index == 0
        if isinstance(part, str):
            out.append(md_escape(part, cell, lead))
        elif part[0] == "b" and not cell:
            out.append("**" + md_escape(part[1], lead=False) + "**")
        else:
            out.append(md_escape(part[-1], cell, lead))
    return "".join(out)


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------


def read_json_object(path: Path) -> dict:
    if not path.is_file():
        raise RenderError("input missing: " + path.name + " is not in " + str(path.parent))
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        raise RenderError("input invalid: " + path.name + " is not valid JSON") from None
    if not isinstance(data, dict):
        raise RenderError("input invalid: " + path.name + " must hold a JSON object")
    return data


def parse_decision_rows(path: Path) -> dict[str, tuple[str, str]]:
    """The ten rows of decision-summary.md as {decision: (choice, justification)}."""
    if not path.is_file():
        raise RenderError("input missing: decision-summary.md is not in " + str(path.parent))
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        raise RenderError("input invalid: decision-summary.md cannot be read") from None
    rows: list[list[str]] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", stripped.strip("|"))]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        rows.append([strip_markdown(c).replace("\\|", "|") for c in cells])
    rows = [r for r in rows if r and r[0] != "Decision"]
    if [r[0] for r in rows] != DECISION_NAMES or any(len(r) < 3 for r in rows):
        raise RenderError(
            "input invalid: decision-summary.md must hold the ten decisions in the canonical order "
            "with Choice and Justification columns"
        )
    return {r[0]: (r[1], r[2]) for r in rows}


class Plan:
    """Everything the section builders read."""

    def __init__(self, migration_dir: Path, mode: str) -> None:
        self.mode = mode
        self.inv = read_json_object(migration_dir / "source-inventory.json")
        self.prefs = read_json_object(migration_dir / "preferences.json")
        self.cost = read_json_object(migration_dir / "cost-estimate.json")
        self.phase = read_json_object(migration_dir / ".phase-status.json")
        self.decisions = parse_decision_rows(migration_dir / "decision-summary.md")
        self._check_required()

    # -- accessors ----------------------------------------------------------
    @property
    def verdict(self) -> dict:
        return as_dict(dig(self.prefs, "decisions", "plan_verdict"))

    @property
    def recommended(self) -> dict:
        return as_dict(self.cost.get("recommended"))

    @property
    def options(self) -> list[dict]:
        return [o for o in as_list(self.cost.get("options")) if isinstance(o, dict)]

    @property
    def target(self) -> dict:
        return as_dict(self.prefs.get("target"))

    @property
    def cluster(self) -> dict:
        return as_dict(self.target.get("cluster"))

    @property
    def cost_target(self) -> dict:
        return as_dict(self.cost.get("target"))

    @property
    def path(self) -> str:
        return str(dig(self.prefs, "decisions", "path"))

    @property
    def fast(self) -> bool:
        return dig(self.prefs, "decisions", "path_mode") == "fast_path"

    @property
    def current_monthly(self) -> object:
        return dig(self.cost, "source", "current_monthly")

    @property
    def current_monthly_source(self) -> object:
        return dig(self.cost, "source", "current_monthly_source")

    @property
    def free_plan(self) -> bool:
        return is_free_plan(dig(self.cost, "source", "plan"))

    @property
    def zero_baseline(self) -> bool:
        value = self.current_monthly
        return is_number(value) and value == 0

    @property
    def auto_pause(self) -> bool:
        return self.cost_target.get("auto_pause") is True

    @property
    def rls_off(self) -> int:
        count = dig(self.inv, "rls", "public_tables_without_rls")
        return count if isinstance(count, int) and not isinstance(count, bool) else 0

    @property
    def ipv6_only(self) -> bool:
        return dig(self.inv, "connectivity", "ipv6_only") is True

    @property
    def unavailable(self) -> dict[str, str]:
        found: dict[str, str] = {}
        for item in as_list(self.inv.get("unavailable")):
            if isinstance(item, dict) and isinstance(item.get("id"), str):
                found[item["id"]] = text_or(item.get("reason"), "no reason recorded")
        return found

    def decision(self, name: str) -> tuple[str, str]:
        return self.decisions[name]

    # -- input checks ---------------------------------------------------------
    def _check_required(self) -> None:
        decisions = as_dict(self.prefs.get("decisions"))
        if decisions.get("path") not in PATH_LABELS:
            raise RenderError("input invalid: preferences.json decisions.path must be one of " + ", ".join(PATH_LABELS))
        if decisions.get("path_mode") not in MODE_LABELS:
            raise RenderError("input invalid: preferences.json decisions.path_mode must be fast_path or full_path")
        verdict = self.verdict
        if not text_or(verdict.get("outcome_label")):
            raise RenderError("input invalid: preferences.json decisions.plan_verdict.outcome_label is missing")
        for key in ("conditions", "would_flip_if"):
            value = verdict.get(key)
            if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
                raise RenderError("input invalid: decisions.plan_verdict." + key + " must be a list of strings")
        if not self.options or not self.recommended:
            raise RenderError("input invalid: cost-estimate.json needs options and recommended")
        if not isinstance(self.cost.get("component_comparison"), list):
            raise RenderError("input invalid: cost-estimate.json component_comparison must be a list")
        source_block = as_dict(self.cost.get("source"))
        if "current_monthly_source" in source_block and source_block["current_monthly_source"] not in CURRENT_MONTHLY_SOURCES:
            raise RenderError(
                "input invalid: cost-estimate.json source.current_monthly_source must be one of "
                + ", ".join(CURRENT_MONTHLY_SOURCES)
            )
        pricing = as_dict(self.cost.get("pricing_source"))
        if pricing.get("method") not in PRICING_METHOD_LABELS:
            raise RenderError("input invalid: cost-estimate.json pricing_source.method is not a known method")
        for name in ("project", "database", "objects", "connectivity", "features"):
            if not isinstance(self.inv.get(name), dict):
                raise RenderError("input invalid: source-inventory.json " + name + " must be an object")
        if self.mode == "confirmed":
            approval = as_dict(decisions.get("approval"))
            approver = approval.get("approver")
            confirmed_on = approval.get("confirmed_on")
            if decisions.get("plan_confirmed") is not True:
                raise RenderError("confirmed mode needs decisions.plan_confirmed true in preferences.json")
            if not isinstance(approver, str) or not approver.strip():
                raise RenderError("confirmed mode needs decisions.approval.approver in preferences.json")
            if not (isinstance(confirmed_on, str) and ISO_DATE_RE.match(confirmed_on)):
                raise RenderError("confirmed mode needs decisions.approval.confirmed_on as YYYY-MM-DD")
            try:
                datetime.date.fromisoformat(confirmed_on)
            except ValueError:
                raise RenderError("confirmed mode needs decisions.approval.confirmed_on as a real date") from None
        meta = as_dict(self.prefs.get("metadata"))
        listed = {a.get("id") for a in as_list(self.prefs.get("assumptions")) if isinstance(a, dict)}
        for key in ("questions_defaulted", "questions_deferred"):
            for qid in as_list(meta.get(key)):
                if qid not in listed and not (qid == AUTO_PAUSE_ASSUMPTION_ID and self.auto_pause):
                    raise RenderError(
                        "input invalid: metadata." + key + " lists " + str(qid)
                        + " but preferences.json assumptions[] has no entry for it"
                    )


# --------------------------------------------------------------------------
# CSS from the template
# --------------------------------------------------------------------------


def extract_css(skill_base: Path) -> str:
    """The <style> block of the first fenced html block of report-template.md that has one.

    A prose mention of the style element (in a sentence or in inline code) is not a fenced block
    and is never matched.
    """
    path = skill_base / TEMPLATE_RELATIVE
    if not path.is_file():
        raise RenderError("template missing: " + str(path))
    try:
        template = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        raise RenderError("template unreadable: " + str(path)) from None
    css = None
    for block in HTML_FENCE_RE.finditer(template):
        found = STYLE_RE.search(block.group(1))
        if found:
            css = found.group(0)
            break
    if css is None:
        raise RenderError("template invalid: no fenced html block with a style element in " + path.name)
    for pattern, label in CSS_FORBIDDEN:
        if pattern.search(css):
            raise RenderError("template invalid: the CSS contains " + label + "; use literal colours only")
    return css


# --------------------------------------------------------------------------
# Section builders. Each returns (section id, [blocks]). Blocks:
#   ("verdict", text) ("meta", text) ("p", inline) ("h3", text) ("label", text)
#   ("ul", [inline]) ("ol", [inline]) ("table", caption, headers, rows, num columns)
#   ("risks", caption, rows) ("box", css extra, label, inline)
# --------------------------------------------------------------------------


def classify(choice: str, table: list[tuple[str, tuple[str, ...]]]) -> str | None:
    low = choice.casefold()
    for key, needles in table:
        if any(needle in low for needle in needles):
            return key
    return None


ROLLBACK_KINDS = [
    ("fall_forward", ("fall forward", "fall-forward")),
    ("dual_write", ("dual write", "dual-write")),
    ("bidirectional", ("bidirectional",)),
    ("basic", ("basic fallback",)),
]
CUTOVER_KINDS = [
    ("rolling", ("rolling",)),
    ("merge", ("merge",)),
    ("connection", ("connection string",)),
    ("maintenance", ("maintenance",)),
]
INTENT_LABELS = {
    "cognito": "Amazon Cognito",
    "auth0": "Auth0",
    "custom_jwt": "Custom JWT",
    "s3": "Amazon S3",
    "appsync": "AWS AppSync",
    "websocket_api": "Amazon API Gateway WebSocket API",
    "lambda": "AWS Lambda",
    "direct_driver": "Direct PostgreSQL driver",
    "aurora_data_api": "Aurora Data API",
    "api_gateway_lambda": "Amazon API Gateway with AWS Lambda",
    "postgrest_fargate": "PostgREST on AWS Fargate",
    "keep_on_aurora": "Keep on Aurora",
    "move_to_app": "Move to the application layer",
    "keep_on_supabase": "Keep on Supabase",
}
SERVICE_BY_INTENT = {
    "cognito": "Amazon Cognito",
    "auth0": "Auth0",
    "custom_jwt": "Custom JWT",
    "s3": "Amazon S3",
    "appsync": "AWS AppSync",
    "websocket_api": "Amazon API Gateway WebSocket API",
    "lambda": "AWS Lambda",
    "api_gateway_lambda": "Amazon API Gateway with AWS Lambda",
    "postgrest_fargate": "PostgREST on AWS Fargate",
    "aurora_data_api": "Aurora Data API",
}
DEFAULT_REPLACEMENT = {
    "auth": "Amazon Cognito",
    "storage": "Amazon S3",
    "realtime": "AWS AppSync",
    "edge_functions": "AWS Lambda",
    "postgrest": "Direct PostgreSQL driver in place of the Supabase SDK",
}
REPLACEMENT_FEATURES = ("auth", "storage", "realtime", "edge_functions")
AUTH_DECISION_REPLACEMENT = "None until you decide (no sign-in in the app)"
AUTH_DECISION_OPEN_ITEM = (
    "Auth: decision needed, no sign-in in the app. The Supabase project has users, and the app source has no "
    "Supabase Auth calls. No Amazon Cognito work is planned until you answer the Auth part of Q16."
)
FEATURE_NAMES = {"auth": "Auth", "storage": "Storage", "realtime": "Realtime", "edge_functions": "Edge Functions"}
SUPABASE_FEATURE_NAMES = {
    "auth": "Supabase Auth",
    "storage": "Supabase Storage",
    "realtime": "Supabase Realtime",
    "edge_functions": "Supabase Edge Functions",
}


def intent_token(value: object) -> str:
    return ws(value).casefold().replace(" ", "_") if isinstance(value, str) else ""


def keeps_on_supabase(value: object) -> bool:
    low = ws(value).casefold() if isinstance(value, str) else ""
    return "keep" in low and "supabase" in low


def intent_label(value: object) -> str:
    if not isinstance(value, str) or not value.strip() or value.strip().casefold() == "n/a":
        return "Not yet decided"
    token = intent_token(value)
    if token in INTENT_LABELS:
        return INTENT_LABELS[token]
    if keeps_on_supabase(value):
        return "Keep on Supabase"
    return capitalize(ws(value).replace("_", " "))


def auth_decision_needed(plan: Plan) -> bool:
    """Auth is detected with users, the app has no sign-in calls, and Q16 has no answer for Auth."""
    if dig(plan.inv, "features", "auth", "detected") is not True:
        return False
    users = dig(plan.inv, "features", "auth", "users")
    if not is_number(users) or users <= 0:
        return False
    if dig(plan.inv, "application", "uses_supabase_auth_calls") is not False:
        return False
    intent = dig(plan.prefs, "features", "auth", "intent")
    return intent is None or (isinstance(intent, str) and not intent.strip())
def pending_replacements(plan: Plan) -> list[str]:
    """Detected replaceable features whose replacement has not started (and is not kept on Supabase)."""
    found: list[str] = []
    for key in REPLACEMENT_FEATURES:
        if dig(plan.inv, "features", key, "detected") is not True:
            continue
        if key == "auth" and auth_decision_needed(plan):
            continue
        intent = dig(plan.prefs, "features", key, "intent")
        if keeps_on_supabase(intent) or (isinstance(intent, str) and intent.strip().casefold() == "n/a"):
            continue
        found.append(key)
    return found


def replacement_service(plan: Plan, key: str) -> str:
    token = intent_token(dig(plan.prefs, "features", key, "intent"))
    return SERVICE_BY_INTENT.get(token) or DEFAULT_REPLACEMENT.get(key, "an AWS service")


def uses_data_api(plan: Plan) -> bool:
    return "data api" in plan.decision("Connectivity method")[0].casefold()


# -- 1. summary -------------------------------------------------------------


def build_summary(plan: Plan) -> list[tuple]:
    verdict = plan.verdict
    rec = plan.recommended
    rec_option = next((o for o in plan.options if o.get("key") == rec.get("option_key")), {})
    rec_label = text_or(rec_option.get("label"), "recommended")
    mode_label = MODE_LABELS[dig(plan.prefs, "decisions", "path_mode")]
    cost_line: list = [
        "Estimated monthly Aurora cost: ",
        ("a", "aurora_monthly_recommended", money(rec.get("monthly_total"))),
        " for the recommended " + rec_label + " option",
    ]
    if is_number(plan.current_monthly):
        cost_line += [", against ", ("a", "supabase_monthly_current", money(plan.current_monthly)),
                      " on Supabase today, so this migration adds cost." if plan.zero_baseline else " on Supabase today."]
    else:
        cost_line.append(". Current Supabase cost unknown; savings or increase cannot be stated.")
    if plan.mode == "confirmed":
        next_step = "Plan confirmed. Mobilize is next."
    else:
        next_step = "Confirm to continue to Mobilize, save the plan, or adjust it."
    warning = " verdict-warning" if verdict.get("outcome") == "defer_for_evidence" else ""

    def lists(label_plan: str, plan_items: list, label_option: str, option_items: list) -> list[tuple]:
        blocks: list[tuple] = [("label", label_plan)]
        blocks.append(("ul", plan_items) if plan_items else ("p", "No conditions apply."))
        blocks.append(("label", label_option))
        blocks.append(("ul", option_items) if option_items else ("p", "No conditions apply."))
        return blocks

    blocks: list[tuple] = [
        ("verdict", ws(verdict["outcome_label"])),
        ("meta", "Migration path: " + PATH_LABELS[plan.path] + " · Mode: " + mode_label),
        ("p", cost_line),
        ("h3", "Conditions"),
    ]
    blocks += lists(
        "Plan conditions", [ws(c) for c in verdict["conditions"]],
        "Aurora option conditions", [ws(c) for c in as_list(rec.get("conditions"))],
    )
    blocks.append(("h3", "What would change this"))
    blocks += lists(
        "Plan", [ws(c) for c in verdict["would_flip_if"]],
        "Aurora option", [ws(c) for c in as_list(rec.get("would_flip_if"))],
    )
    blocks.append(("box", warning, "Next step:", next_step))
    return blocks


# -- 2. inventory -----------------------------------------------------------


def d11_label_source(extensions: list[dict]) -> str:
    """Sentences for the D11 row that say which check decided the labels. Empty when no entry has aurora_source."""
    sources = {e.get("aurora_source") for e in extensions}
    sentences: list[str] = []
    if "docs" in sources:
        versions = sorted(
            {text_or(e.get("aurora_doc_checked_version")) for e in extensions if e.get("aurora_source") == "docs"} - {""}
        )
        sentences.append(
            "Labels are from the AWS documentation for Aurora PostgreSQL"
            + (" " + ", ".join(versions) if versions else "")
            + " and are checked again on the cluster at Mobilize."
        )
    if "fixed_list" in sources:
        sentences.append(
            "Labels come from a fixed list. The AWS documentation was not checked. The cluster is checked at Mobilize."
        )
    if "cluster" in sources:
        sentences.append("Labels were confirmed on the cluster.")
    return (". " + " ".join(sentences)) if sentences else ""


def inventory_rows(plan: Plan) -> list[list[str]]:
    inv = plan.inv
    unavailable = plan.unavailable
    project, database, objects = as_dict(inv["project"]), as_dict(inv["database"]), as_dict(inv["objects"])
    conn, features = as_dict(inv["connectivity"]), as_dict(inv["features"])
    rls = as_dict(inv.get("rls"))

    def missing(item: str, partial: str = "") -> str | None:
        """None when the item was collected, otherwise the result text with the reason."""
        if item not in unavailable:
            return None
        reason = "not collected: " + unavailable[item]
        return (partial + ". " + capitalize(reason)) if partial else reason

    rows: list[list[str]] = []

    rows.append(["D1", "Supabase project reference", missing("D1") or text_or(project.get("ref"), "not recorded")])

    d2 = "PostgreSQL " + text_or(database.get("pg_version"), "version unknown") + ", " + size_text(database.get("size_gb"))
    d2 += ", database " + text_or(database.get("name"), "name unknown")
    rows.append(["D2", "PostgreSQL version, size, database name", missing("D2") or d2])

    counts = [
        plural(int(objects.get("tables", 0) or 0), "table"),
        plural(int(objects.get("views", 0) or 0), "view"),
        plural(int(objects.get("functions", 0) or 0), "function"),
        plural(int(objects.get("indexes", 0) or 0), "index", "indexes"),
        plural(int(objects.get("triggers", 0) or 0), "trigger"),
        plural(int(objects.get("sequences", 0) or 0), "sequence"),
        plural(int(objects.get("extensions_count", 0) or 0), "extension"),
    ]
    d3 = ", ".join(counts)
    leftovers = [a for a in as_list(objects.get("dms_artifacts")) if isinstance(a, dict)]
    if leftovers:
        names = ", ".join(text_or(a.get("table"), "unnamed") for a in leftovers)
        d3 += ". Excluded: " + plural(len(leftovers), "DMS leftover table") + " (" + names + ")"
    leftover_fns = [a for a in as_list(objects.get("dms_artifact_functions")) if isinstance(a, dict)]
    leftover_triggers = [a for a in as_list(objects.get("dms_artifact_event_triggers")) if isinstance(a, dict)]
    if leftover_fns or leftover_triggers:
        d3 += ". Also left by DMS: " + ", ".join(
            part for part in (
                plural(len(leftover_fns), "function") if leftover_fns else "",
                plural(len(leftover_triggers), "event trigger") if leftover_triggers else "",
            ) if part
        )
    rows.append(["D3", "Object inventory", missing("D3") or d3])

    no_pk = [t for t in as_list(inv.get("tables_without_pk")) if isinstance(t, dict)]
    if no_pk:
        d4 = str(len(no_pk)) + ": " + ", ".join(
            text_or(t.get("schema"), "public") + "." + text_or(t.get("table"), "unnamed") for t in no_pk
        )
    else:
        d4 = "None"
    rows.append(["D4", "Tables without primary keys", missing("D4") or d4])

    flags = [f for f in as_list(inv.get("type_flags")) if isinstance(f, dict)]
    d5 = ", ".join(text_or(f.get("type"), "unknown") + " " + str(f.get("count", 0)) for f in flags) or "None"
    rows.append(["D5", "Data types flagged for DMS limits", missing("D5") or d5])

    fk = as_dict(inv.get("foreign_keys")).get("count", 0)
    rows.append(["D6", "Foreign key dependencies", missing("D6") or plural(int(fk or 0), "foreign key")])

    with_rls = int(rls.get("tables_with_rls", 0) or 0)
    policies = int(rls.get("policies", 0) or 0)
    if with_rls == 0 and policies == 0:
        d7 = "No tables with RLS enabled and no policies"
    else:
        d7 = (
            plural(with_rls, "table") + " with RLS, " + plural(policies, "policy", "policies") + ", "
            + str(rls.get("policies_using_supabase_functions", 0)) + " of them use Supabase auth functions"
        )
    if plan.rls_off:
        d7 += ". Row-level security is disabled on " + plural(plan.rls_off, "public table")
    rows.append(["D7", "Row-level security", missing("D7") or d7])

    def used(key: str, detail: str) -> str:
        return detail if as_dict(features.get(key)).get("detected") is True else "not used"

    auth = as_dict(features.get("auth"))
    providers = ", ".join(str(p) for p in as_list(auth.get("providers")))
    auth_detail = str(auth.get("users", 0)) + " users" + (" (" + providers + ")" if providers else "")
    storage = as_dict(features.get("storage"))
    storage_detail = str(storage.get("buckets", 0)) + " buckets, " + str(storage.get("objects", 0)) + " objects"
    realtime = as_dict(features.get("realtime"))
    edge = as_dict(features.get("edge_functions"))
    post = as_dict(features.get("postgrest"))
    d8 = (
        "Auth: " + used("auth", auth_detail)
        + ". Storage: " + used("storage", storage_detail)
        + ". Realtime: " + used("realtime", str(realtime.get("subscriptions", 0)) + " subscriptions")
        + ". Edge Functions: " + used("edge_functions", str(edge.get("functions", 0)) + " functions")
        + ". PostgREST or SDK: " + ("in use" if post.get("detected") is True else "not used")
    )
    rows.append(["D8", "Supabase feature usage", missing("D8") or d8])

    if conn.get("ipv6_only") is True:
        reach = "IPv6 only"
    elif conn.get("ipv4") is True and conn.get("ipv6") is True:
        reach = "Reachable over IPv4 and IPv6, not IPv6-only"
    elif conn.get("ipv6") is True:
        reach = "Reachable over IPv6"
    elif conn.get("ipv4") is True:
        reach = "Reachable over IPv4 only"
    else:
        reach = "Reachability unknown"
    reach += ". IPv4 add-on " + text_or(conn.get("ipv4_addon"), "unknown")
    restrictions = text_or(conn.get("restrictions"), "unknown")
    restriction_text = "No network restrictions" if restrictions.casefold() == "none" else "Network restrictions: " + restrictions
    rows.append(["D9", "Connectivity", missing("D9", reach) or (reach + ". " + restriction_text)])

    plan_name = text_or(project.get("plan"), "unknown")
    compute = text_or(project.get("compute_size"), "unknown")
    parts = [
        ("plan unknown" if plan_name.casefold() == "unknown" else plan_name + " plan"),
        ("compute size unknown" if compute.casefold() == "unknown" else compute + " compute"),
    ]
    region = text_or(project.get("region"))
    if region and region.casefold() != "unknown":
        parts.append("region " + region)
    d10 = ", ".join(parts)
    rows.append(["D10", "Supabase plan and compute size", missing("D10", d10) or d10])

    extensions = [e for e in as_list(inv.get("extensions")) if isinstance(e, dict)]
    compatible = [e for e in extensions if e.get("aurora") == "compatible"]
    other = [e for e in extensions if e.get("aurora") != "compatible"]
    d11 = str(len(compatible)) + " compatible"
    # Group the non-compatible entries by label so an unsupported extension does not read as "needs review".
    unsupported = [e for e in other if e.get("aurora") == "unsupported"]
    review = [e for e in other if e.get("aurora") != "unsupported"]
    if unsupported:
        d11 += ", " + str(len(unsupported)) + " unsupported (" + ", ".join(text_or(e.get("name"), "unnamed") for e in unsupported) + ")"
    if review:
        d11 += ", " + str(len(review)) + " " + ("needs review" if len(review) == 1 else "need review") + " ("
        d11 += ", ".join(
            text_or(e.get("name"), "unnamed") + ("" if e.get("aurora") == "needs_review" else ", " + humanize(str(e.get("aurora"))).lower())
            for e in review
        ) + ")"
    d11 += d11_label_source(extensions)
    rows.append(["D11", "Extension compatibility with Aurora", missing("D11") or d11])

    connections = as_dict(inv.get("connections"))
    d12 = str(connections.get("active", 0)) + " active of " + str(connections.get("max", "unknown")) + " maximum"
    rows.append(["D12", "Active connections", missing("D12") or d12])

    perf = as_dict(inv.get("performance"))
    if perf.get("source") in (None, "unavailable"):
        d13 = missing("D13") or "not collected: no performance source was available"
    else:
        bits = []
        if is_number(perf.get("slow_queries")):
            bits.append(plural(int(perf["slow_queries"]), "slow query", "slow queries"))
        if is_number(perf.get("cpu_avg_pct")):
            bits.append(plan_number(perf["cpu_avg_pct"]) + "% average CPU")
        d13 = (", ".join(bits) or "no figures recorded") + " (from " + text_or(perf.get("source"), "unknown") + ")"
        d13 = missing("D13", d13) or d13
    rows.append(["D13", "Performance baseline", d13])

    app = as_dict(inv.get("application"))
    stack = text_or(app.get("framework"), "framework unknown")
    if text_or(app.get("hosting")):
        stack += " on " + text_or(app.get("hosting"))
    if text_or(app.get("driver")):
        stack += ", " + text_or(app.get("driver")) + " driver"
    pooler = text_or(app.get("pooler"))
    if pooler and pooler.casefold() not in ("none", "unknown"):
        stack += ", " + pooler + " pooler"
    elif pooler.casefold() == "none":
        stack += ", no pooler"
    rows.append(["D14", "Application stack", missing("D14") or stack])
    return rows


def plan_number(value: object) -> str:
    return plain_number(value) if is_number(value) else ws(value)


def build_inventory(plan: Plan) -> list[tuple]:
    return [
        (
            "table", "Source database inventory from automated discovery",
            ["ID", "What", "Result"], inventory_rows(plan), (),
        )
    ]


# -- 3. features ------------------------------------------------------------


def feature_rows(plan: Plan) -> list[list[str]]:
    rls = as_dict(plan.inv.get("rls"))
    rows: list[list[str]] = []
    for name in FEATURE_ROWS:
        key = FEATURE_KEYS[name]
        intent_value = dig(plan.prefs, "features", key, "intent")
        if key == "rls":
            detected = bool(rls.get("policies")) or bool(rls.get("tables_with_rls"))
        else:
            detected = dig(plan.inv, "features", key, "detected") is True
        if not detected:
            if key == "rls" and plan.rls_off:
                rows.append([
                    name, "No", "n/a",
                    "Enable row-level security with policies on Aurora, or move access behind the application layer",
                    "Decision needed",
                ])
            else:
                rows.append([name, "No", "n/a", "Not needed", "Not applicable"])
            continue
        intent = intent_label(intent_value)
        token = intent_token(intent_value)
        if key == "auth" and auth_decision_needed(plan):
            rows.append([name, "Yes", intent, AUTH_DECISION_REPLACEMENT, "Decision needed"])
            continue
        if keeps_on_supabase(intent_value):
            replacement, status = "None (stays on Supabase)", "Out of scope"
        elif key == "rls":
            if token == "move_to_app":
                replacement = "Authorization enforced in the application layer"
            else:
                replacement = "Aurora PostgreSQL row-level security"
                if int(rls.get("policies_using_supabase_functions", 0) or 0) > 0:
                    replacement += " with the Supabase function calls rewritten"
            status = "Not started"
            if plan.rls_off:
                status = "Decision needed"
            elif int(rls.get("policies_using_supabase_functions", 0) or 0) > 0:
                status = "Policies need a rewrite"
        elif key == "postgrest":
            replacement = SERVICE_BY_INTENT.get(token) or DEFAULT_REPLACEMENT["postgrest"]
            status = "Not started"
        else:
            replacement = replacement_service(plan, key)
            status = "Not started"
        rows.append([name, "Yes", intent, replacement, status])
    return rows


def build_features(plan: Plan) -> list[tuple]:
    return [(
        "table", "Supabase features detected, your intent, and the AWS replacement",
        ["Feature", "Detected", "Your intent", "AWS replacement", "Status"], feature_rows(plan), (),
    )]


# -- 4. strategy ------------------------------------------------------------


def connectivity_phrase(plan: Plan) -> str:
    conn = as_dict(plan.inv.get("connectivity"))
    if conn.get("ipv6_only") is True:
        return "The source is IPv6-only."
    if conn.get("ipv4") is True and conn.get("ipv6") is True:
        return "The Supabase host is reachable over IPv4 and IPv6, so the source is not IPv6-only."
    if conn.get("ipv4") is True:
        return "The Supabase host is reachable over IPv4 only."
    return "The reachability of the Supabase host over IPv4 and IPv6 is unknown."


def downtime_phrase(plan: Plan) -> str:
    value = dig(plan.prefs, "business", "downtime")
    if not isinstance(value, str) or not value.strip():
        return ""
    token = intent_token(value)
    if token == "near_zero":
        return "near-zero downtime is required"
    if token in ("brief_acceptable", "brief"):
        return "brief downtime is acceptable"
    return "its recorded downtime tolerance is: " + ws(value).replace("_", " ")


def validation_phrase(plan: Plan) -> str:
    stored = dig(plan.prefs, "decisions", "validation_strategy")
    if isinstance(stored, str) and stored.strip():
        return ws(stored)
    if plan.path in ("online-dms", "hybrid"):
        return "AWS DMS validation plus exact row counts on every table"
    return "exact row counts on every table, then spot-checks of sample rows"


def build_strategy(plan: Plan) -> list[tuple]:
    mode_label = MODE_LABELS[dig(plan.prefs, "decisions", "path_mode")]
    no_pk = [t for t in as_list(plan.inv.get("tables_without_pk")) if isinstance(t, dict)]
    size = size_text(dig(plan.inv, "database", "size_gb"))
    down = downtime_phrase(plan)
    sentences: list = [
        ["Migration path: ", ("b", PATH_LABELS[plan.path]), ", in " + mode_label + " mode. The source is " + size
         + (" and " + down if down else "") + "."],
    ]
    first = sentences[0]
    if no_pk:
        names = ", ".join(text_or(t.get("table"), "unnamed") for t in no_pk)
        first.append(" " + plural(len(no_pk), "table has", "tables have") + " no primary key (" + names + ").")
    else:
        first.append(" Every table has a primary key.")
    path_sentence = {
        "offline": "Data moves with a dump and restore, so no replication task is needed.",
        "online-native-replication": "Tables are carried by native logical replication.",
        "online-dms": ("Tables with a primary key are carried by AWS DMS with change data capture. Tables without a primary "
                       "key are copied offline at cutover." if no_pk else "Tables are carried by AWS DMS with change data capture."),
        "hybrid": ("Tables with a primary key use native logical replication, and DMS carries only the tables where native "
                   "replication does not apply. Tables without a primary key are copied offline at cutover."),
    }[plan.path]
    first.append(" " + path_sentence + " " + connectivity_phrase(plan))
    blocks: list[tuple] = [
        ("p", first),
        ("p", "Validation method: " + validation_phrase(plan) + "."),
    ]
    if plan.ipv6_only:
        blocks.append(("p", DUAL_STACK_SENTENCE))
        if plan.path in NATIVE_REPLICATION_PATHS:
            blocks.append(("p", IPV6_ONLINE_ROUTE_SENTENCE))
    rows = [[name, plan.decision(name)[0], plan.decision(name)[1]] for name in DECISION_NAMES]
    blocks += [
        ("h3", "Decision table"),
        ("table", "The ten migration decisions and why each was made", ["Decision", "Choice", "Justification"], rows, ()),
    ]
    return blocks


# -- 5. target --------------------------------------------------------------

NO_INBOUND_SENTENCE = (
    "The Data API is reached over HTTPS, so the cluster needs no inbound rule. "
    "Port 5432 is opened only for an application host in the VPC, native replication, or DMS."
)
NOT_CHECKED_SENTENCE = "Not checked: the existing-resources check (PF7) did not run."
ACCOUNT_LABELS = {"test": "test", "non_production": "non-production", "production": "production", "unknown": "unknown"}


def existing_resources_text(plan: Plan) -> str | None:
    target = plan.target
    if "existing_resources" not in target:
        if not target:
            return None
        text = NOT_CHECKED_SENTENCE
        if target.get("prior_migration_evidence") is True:
            text += " " + PRIOR_MIGRATION_SENTENCE
        return text
    if not isinstance(target.get("existing_resources"), list):
        return None
    items = [r for r in target["existing_resources"] if isinstance(r, dict)]
    if items:
        pieces = [
            text_or(r.get("type")).replace("_", " ") + " " + text_or(r.get("id")) + ": " + text_or(r.get("note"))
            for r in items
        ]
        # A period at the end of a note would double with the "; " and ". " joins.
        text = "; ".join([piece.rstrip(".") for piece in pieces[:-1]] + pieces[-1:])
    else:
        text = "None found"
    if target.get("prior_migration_evidence") is True:
        text = text.rstrip(".") + ". " + PRIOR_MIGRATION_SENTENCE
    return text


def capacity_text(plan: Plan) -> str:
    capacity = as_dict(plan.cluster.get("capacity"))
    graviton = ", on Graviton" if plan.cost_target.get("graviton") is True else ""
    if capacity.get("model") == "serverless_v2":
        low, high = capacity.get("acu_min"), capacity.get("acu_max")
        text = "Serverless v2, " + plan_number(low) + " to " + plan_number(high) + " ACU"
        if plan.auto_pause:
            text += ", with automatic pause when idle"
        return text + graviton
    instance = text_or(capacity.get("instance_class") or plan.cost_target.get("instance_class"), "instance class not recorded")
    return "Provisioned, " + instance + graviton


def target_rows(plan: Plan) -> list[list[str]]:
    target, cluster = plan.target, plan.cluster
    rows: list[list[str]] = [["Region", text_or(target.get("region"), "not recorded")]]
    account = target.get("account")
    if isinstance(account, dict):
        text = text_or(account.get("id")) + ", " + ACCOUNT_LABELS.get(str(account.get("environment")), "unknown")
        text += ", shared with other teams: " + ("yes" if account.get("shared") is True else "no")
        if account.get("environment") in ("production", "unknown") and account.get("acknowledged") is True:
            text += ", acknowledged by you"
        rows.append(["AWS account", text])
    mode = text_or(cluster.get("mode"), "new")
    cluster_id = text_or(cluster.get("id"), "not named yet")
    rows.append(["Cluster", ("New cluster named " + cluster_id) if mode == "new" else ("Existing cluster " + cluster_id)])
    existing = existing_resources_text(plan)
    if existing is not None:
        rows.append(["Existing resources found", existing])
    version = text_or(cluster.get("version"))
    if version:
        if "." in version:
            rows.append(["Engine version", "Aurora PostgreSQL " + version + " (pinned by you)"])
        else:
            rows.append(["Engine version", "Aurora PostgreSQL " + version + " (" + ENGINE_MINOR_NOTE + ")"])
    rows.append(["Database name", text_or(cluster.get("db_name"), "postgres")])
    rows.append(["Capacity", capacity_text(plan)])
    rows.append(["Availability", "Multi-AZ with a reader instance" if cluster.get("multi_az") is True else "Single instance, no standby"])
    rows.append(["Encryption", "Enabled" if cluster.get("encryption") is not False else "Not enabled"])
    days = cluster.get("backup_days")
    rows.append(["Backup retention", plural(int(days), "day") if is_number(days) else "not recorded"])
    choice = plan.decision("Connectivity method")[0]
    if uses_data_api(plan):
        hosting = text_or(dig(plan.prefs, "application", "hosting") or dig(plan.inv, "application", "hosting"))
        rows.append(["Access from outside the VPC", choice + (", because the application runs on " + hosting if hosting else "")])
    else:
        rows.append(["Access from outside the VPC", "Not used. Connectivity method: " + choice])
    return rows


def build_target(plan: Plan) -> list[tuple]:
    return [("table", "Proposed Aurora PostgreSQL cluster settings", ["Setting", "Value"], target_rows(plan), ())]


# -- 6. network -------------------------------------------------------------


def network_route(plan: Plan) -> str:
    value = dig(plan.prefs, "decisions", "network_route")
    return value if isinstance(value, str) and value in NETWORK_ROUTE_VALUES else "undecided"
def public_instance_sentence(plan: Plan) -> str:
    """Required in the Network section for an IPv6-only source on the online DMS path, except when the user chose a private route."""
    if not plan.ipv6_only or plan.path != "online-dms":
        return ""
    route = network_route(plan)
    if route == "public_dual_stack":
        return PUBLIC_DMS_INSTANCE_SENTENCE
    if route == "undecided":
        return PUBLIC_DMS_INSTANCE_OFFER_SENTENCE
    return ""
def build_network(plan: Plan) -> list[tuple]:
    exception = dig(plan.prefs, "target", "public_access_exception")
    if isinstance(exception, str) and exception.strip():
        private = "Aurora stays private by default. Public access exception (required by you): " + ws(exception)
    else:
        private = "Aurora stays private. Public database access stays off, and no exception has been requested."
    choice, why = plan.decision("Connectivity method")
    items: list = [
        private,
        "Connectivity method (Assess Decision 3): " + choice + ". " + sentence(why),
    ]
    conn = as_dict(plan.inv.get("connectivity"))
    if not plan.fast or plan.ipv6_only:
        reach = "Source reachability: " + connectivity_phrase(plan)
        addon = text_or(conn.get("ipv4_addon"))
        if addon and addon.casefold() != "unknown":
            reach += " The IPv4 add-on is " + addon + "."
        items.append(reach)
    data_api = uses_data_api(plan)
    if plan.fast:
        if data_api:
            items.append(NO_INBOUND_SENTENCE + " SSL is enforced on every connection.")
        else:
            items.append("Inbound port 5432 is allowed only from the application security group, and SSL is enforced on every connection.")
    else:
        items.append(NO_INBOUND_SENTENCE if data_api else "Security group intent: inbound port 5432 only from the application security group.")
        items.append("SSL is enforced on every connection.")
    blocks: list[tuple] = [
        ("p", "This section is preliminary. It records what Assess learned. "
              "Mobilize Decision 0 verifies subnets and CIDRs with your consent before anything is created."),
        ("ul", items),
    ]
    if plan.ipv6_only:
        blocks.append(("p", DUAL_STACK_SENTENCE))
        if plan.path in NATIVE_REPLICATION_PATHS:
            blocks.append(("p", IPV6_ONLINE_ROUTE_SENTENCE))
        public_sentence = public_instance_sentence(plan)
        if public_sentence:
            blocks.append(("p", public_sentence))
    return blocks


# -- 7. costs ---------------------------------------------------------------

COMMITMENTS = {"none": "None", "1_year": "1 year", "3_years": "3 years"}


def option_notes(plan: Plan, option: dict) -> str:
    notes = ws(option.get("notes") or "")
    if option.get("applicable") is not True:
        return notes or "Not applicable"
    if option.get("pricing_basis") == "approximate" and not notes.startswith("Approximate."):
        notes = ("Approximate. " + notes).strip()
    if plan.auto_pause and option.get("key") in ("serverless_v2", "serverless_v2_savings_plan") and AUTO_PAUSE_NOTE not in notes:
        notes = (notes + " " + AUTO_PAUSE_NOTE).strip()
    if option.get("key") == plan.recommended.get("option_key") and "recommended" not in notes.casefold():
        notes = (notes + " Recommended").strip()
    return notes


def build_costs(plan: Plan) -> list[tuple]:
    cost, rec = plan.cost, plan.recommended
    pricing = as_dict(cost.get("pricing_source"))
    rec_option = next((o for o in plan.options if o.get("key") == rec.get("option_key")), {})
    rec_label = text_or(rec_option.get("label"), "recommended option")
    region = text_or(cost.get("region") or plan.target.get("region"), "the target region")
    replacement_scope = cost.get("scope") == "database_plus_replacement_services"
    intro = (
        "Every figure is an estimated monthly cost in USD for " + region + ". Aurora option totals cover the "
        "database cluster only."
        + (" Replacement services are listed separately." if replacement_scope else "")
        + " " + ROUNDING_NOTE
    )
    blocks: list[tuple] = [
        ("p", intro),
        ("p", "Pricing source: " + PRICING_METHOD_LABELS[pricing["method"]] + ", " + text_or(pricing.get("status"), "unknown")
         + ", as of " + text_or(pricing.get("as_of"), "unknown date")),
    ]
    if text_or(pricing.get("note")):
        blocks.append(("p", text_or(pricing.get("note"))))
    if is_number(plan.current_monthly):
        status = dig(cost, "source", "current_monthly_status")
        if status != "provided":
            tail = "."
        elif plan.current_monthly_source == "mcp":
            tail = ", as read through the Supabase MCP."
        else:
            tail = ", as you provided."
        blocks.append(("p", ["Supabase today: ", ("a", "supabase_monthly_current", money(plan.current_monthly)), " estimated monthly" + tail]))
    else:
        blocks.append(("p", "Current Supabase cost is unknown; savings or increase cannot be stated."))
    if plan.current_monthly_source in CURRENT_COST_SOURCE_LINES:
        blocks.append(("p", CURRENT_COST_SOURCE_LINES[str(plan.current_monthly_source)]))
    if plan.zero_baseline:
        blocks.append(("p", ZERO_BASELINE_SENTENCE))
        if plan.free_plan:
            blocks.append(("p", FREE_PLAN_CHANGE_SENTENCES["auto_pause" if plan.auto_pause else "always_on"]))

    # Source versus recommended
    rows: list[list] = []
    for comp in [c for c in as_list(cost.get("component_comparison")) if isinstance(c, dict)]:
        key = text_or(comp.get("key"), "component")
        if is_number(comp.get("source_monthly")):
            source_cell: object = [("a", "component_" + key + "_source", money(comp["source_monthly"]))]
        else:
            source_cell = text_or(comp.get("source_note"), "Unknown")
        aurora_cell: object = [("a", "component_" + key + "_aurora", money(comp.get("aurora_monthly")))] if is_number(comp.get("aurora_monthly")) else "Unknown"
        note_bits = [text_or(comp.get("source_note")) if is_number(comp.get("source_monthly")) else "", text_or(comp.get("note"))]
        rows.append([text_or(comp.get("label"), key), source_cell, aurora_cell, ". ".join(b for b in note_bits if b)])
    total_note = "Database cluster only" + (". Replacement services are listed separately" if replacement_scope else "")
    source_total: object = [("a", "supabase_monthly_current", money(plan.current_monthly))] if is_number(plan.current_monthly) else "Unknown"
    rows.append(["Total", source_total, [("a", "aurora_monthly_recommended", money(rec.get("monthly_total")))], total_note])
    blocks += [
        ("h3", "Source versus recommended Aurora option"),
        ("table", "Estimated monthly cost: Supabase today versus the recommended Aurora option, by component",
         ["Component", "Supabase today", "Aurora (" + rec_label + ")", "Notes"], rows, (1, 2)),
    ]

    # Options
    option_rows: list[list] = []
    for option in plan.options:
        key = text_or(option.get("key"), "option")
        label = text_or(option.get("label"), key)
        commitment = COMMITMENTS.get(str(option.get("commitment")), humanize(str(option.get("commitment"))))
        if option.get("applicable") is True and is_number(option.get("monthly_total")):
            if is_number(option.get("vs_source_pct")):
                versus: object = [("a", "option_pct_" + key, percent(option["vs_source_pct"]))]
            else:
                versus = "Cannot be stated" if not is_number(plan.current_monthly) else ("Adds cost" if plan.zero_baseline else "n/a")
            option_rows.append([
                label, commitment, money(option.get("monthly_compute")), money(option.get("monthly_non_compute")),
                [("a", "option_monthly_" + key, money(option["monthly_total"]))], versus, option_notes(plan, option),
            ])
        else:
            option_rows.append([label, commitment, "n/a", "n/a", "Not applicable", "n/a", option_notes(plan, option)])
    blocks += [
        ("h3", "Aurora pricing options"),
        ("table", "Estimated monthly cost: Aurora pricing options, database cluster only",
         ["Option", "Commitment", "Compute", "Other", "Total", "Versus Supabase today", "Notes"], option_rows, (2, 3, 4, 5)),
    ]
    rates = [r for r in as_list(cost.get("unit_rates")) if isinstance(r, dict) and is_number(r.get("rate"))]
    if rates:
        bits = [text_or(r.get("label"), text_or(r.get("key"), "rate")) + " $" + rate_text(r["rate"]) + "/" + text_or(r.get("unit"), "unit") for r in rates]
        blocks.append(("p", ("Unit rate: " if len(bits) == 1 else "Unit rates: ") + "; ".join(bits) + "."))

    if plan.path == "online-dms":
        blocks.append(("p", DMS_COST_SENTENCE))
    # Recommended
    rec_line: list = ["Recommended: " + rec_label + " at ", ("a", "aurora_monthly_recommended", money(rec.get("monthly_total"))), " estimated monthly"]
    if is_number(rec.get("vs_source_pct")) and is_number(plan.current_monthly):
        rec_line.append(", which is " + percent(rec["vs_source_pct"]) + " versus Supabase today")
    rec_line.append(". Confidence: " + text_or(rec.get("confidence"), "not stated") + ".")
    blocks += [("h3", "Recommended option"), ("p", rec_line)]
    if text_or(rec.get("rationale")):
        blocks.append(("p", "Rationale: " + text_or(rec.get("rationale"))))

    interpretation = as_dict(cost.get("interpretation"))
    drivers = [d for d in as_list(interpretation.get("drivers")) if isinstance(d, str) and d.strip()]
    if interpretation.get("aurora_costs_more") is True and drivers:
        blocks += [
            ("h3", "Why Aurora costs more"),
            ("p", "The recommended option costs more than the current Supabase bill. These are the capabilities that account for the difference:"),
            ("ul", [ws(d) for d in drivers]),
        ]
    if replacement_scope:
        blocks.append(("h3", "Replacement services"))
        items = [r for r in as_list(cost.get("replacement_services")) if isinstance(r, dict)]
        if items:
            repl_rows = []
            for item in items:
                feature = text_or(item.get("feature"), "feature")
                amount: object = [("a", "replacement_" + feature, money(item["monthly"]))] if is_number(item.get("monthly")) else "Not estimated"
                repl_rows.append([
                    SUPABASE_FEATURE_NAMES.get(feature, humanize(feature)), text_or(item.get("aws_service"), "AWS service"),
                    amount, capitalize(ws(str(item.get("status", "estimated")).replace("_", " "))),
                ])
            blocks.append((
                "table", "Estimated monthly cost: replacement services, separate from the database cluster",
                ["Supabase feature", "AWS service", "Estimated monthly", "Status"], repl_rows, (2,),
            ))
        else:
            blocks.append(("p", "No replacement service is costed in this estimate."))
    return blocks


# -- 8. risks ---------------------------------------------------------------


def risk_rows(plan: Plan) -> list[list]:
    inv = plan.inv
    rls = as_dict(inv.get("rls"))
    online = plan.path != "offline"
    candidates: list[tuple[str, str, str, str]] = []

    if plan.rls_off:
        candidates.append((
            "Row-level security is disabled on " + plural(plan.rls_off, "public table")
            + ", so anyone holding the public key can read and change every row until the source is secured or retired",
            "High", "High",
            "Review the Supabase security advisor now. Enabling row-level security is your decision, and policies must be "
            "added at the same time or access will be blocked. This plan does not change the source",
        ))
    no_pk = [t for t in as_list(inv.get("tables_without_pk")) if isinstance(t, dict)]
    if no_pk:
        names = ", ".join(text_or(t.get("table"), "unnamed") for t in no_pk)
        if plan.path == "offline":
            fix = "Copy them with the rest of the dump and compare exact row counts after the restore"
        else:
            fix = ("Add a primary key, migrate these tables offline during cutover, or set REPLICA IDENTITY FULL "
                   "on low-throughput tables, then compare their row counts after the copy")
        candidates.append(("Tables without a primary key (" + names + ")", "High", "High", fix))
    flagged = [
        e for e in as_list(inv.get("extensions"))
        if isinstance(e, dict) and e.get("aurora") not in (None, "compatible") and e.get("used") is not False
    ]
    if flagged:
        names = ", ".join(
            text_or(e.get("name"), "unnamed") + " (" + ("needs review" if e.get("aurora") == "needs_review" else humanize(str(e.get("aurora"))).lower()) + ")"
            for e in flagged
        )
        severe = any(e.get("aurora") == "unsupported" for e in flagged)
        candidates.append((
            "Extensions that are not clearly compatible with Aurora: " + names,
            "High" if severe else "Medium", "High" if severe else "Medium",
            "Confirm which of them the application uses, then replace or drop the rest before cutover",
        ))
    if plan.auto_pause:
        candidates.append((
            "Automatic pause: the first request after the database has been idle waits for a resume",
            "Medium", "High",
            "Make the application retry a connection or Data API call that fails while the database is resuming",
        ))
    uses = rls.get("policies_using_supabase_functions")
    if is_number(uses) and uses > 0:
        candidates.append((
            plural(int(uses), "row-level security policy", "row-level security policies") + " call Supabase functions",
            "High", "High",
            "Rewrite the policies to read a session setting and test them against Aurora in staging",
        ))
    pending = pending_replacements(plan)
    if pending:
        services = join_words([replacement_service(plan, k) for k in pending])
        candidates.append((
            join_words([FEATURE_NAMES[k] for k in pending]) + " replacements not started",
            "Medium", "Medium", "Plan the " + services + " work alongside the database migration",
        ))
    if not is_number(plan.current_monthly):
        candidates.append((
            "Current Supabase cost is unknown, so savings or increase cannot be stated",
            "Low", "High", "Provide the Supabase plan and monthly cost, then refresh the estimate",
        ))
    generic = [
        ("Data loss during migration", "Critical", "Low",
         "Use CDC and validation, keep the source intact until verified" if online
         else "Keep the source intact until exact row counts match on Aurora"),
        ("Extended downtime", "High", "Medium",
         "Use online migration (native replication or DMS CDC)" if online
         else "Rehearse the dump and restore, and schedule the maintenance window for a low-traffic period"),
        ("Performance degradation on target", "Medium", "Medium",
         "Baseline the source, right-size the target, tune after migration"),
        ("Extension incompatibility", "Medium", "Low",
         "Audit extensions early, verify on target, find alternatives"),
        ("Application connection failures", "High", "Low",
         "Test connection strings in staging, use Secrets Manager"),
        ("Replication lag during cutover", "Medium", "Medium",
         "Monitor lag, schedule cutover during a low-traffic window"),
    ]
    for entry in generic:
        if entry[0] == "Extension incompatibility" and flagged:
            continue
        if entry[0] == "Replication lag during cutover" and not online:
            continue
        candidates.append(entry)
    cap = MAX_RISK_ROWS.get(dig(plan.prefs, "decisions", "path_mode"))
    if cap is not None:
        candidates = candidates[:cap]
    return [
        [risk, [("badge", "impact", impact)], [("badge", "like", likelihood)], mitigation]
        for risk, impact, likelihood, mitigation in candidates
    ]


def build_risks(plan: Plan) -> list[tuple]:
    return [("table", "Top migration risks with impact, likelihood, and mitigation", RISK_HEADERS, risk_rows(plan), ())]


# -- 9. rollback and 10. cutover --------------------------------------------

STAYS_SENTENCE = "The Supabase source stays in place until the stabilization period ends."


def revert_step(cutover_kind: str | None) -> str:
    return {
        "rolling": "Re-promote the original production deployment, or revert the domain assignment.",
        "merge": "Revert the merge commit on the main branch and redeploy.",
        "connection": "Revert the connection setting to the source endpoint and restart the application.",
    }.get(cutover_kind or "", "Revert the application to the source database.")


def build_rollback(plan: Plan) -> list[tuple]:
    choice, why = plan.decision("Rollback strategy")
    kind = classify(choice, ROLLBACK_KINDS)
    cutover_kind = classify(plan.decision("Cutover strategy")[0], CUTOVER_KINDS)
    intro = ["Strategy (Assess Decision 9): ", ("b", choice), ". " + sentence(why)]
    verify = "Verify the application works against the source database."
    if kind == "basic":
        loss = "Any transactions written to Aurora after cutover are lost."
        setup = ["Keep the Supabase database untouched and note the previous connection settings."]
        steps = [revert_step(cutover_kind), "Disable maintenance mode.", verify, "Investigate the issue before attempting cutover again."]
    elif kind == "fall_forward":
        loss = "No transactions written to Aurora after cutover are lost, because the replica receives them through a reverse stream."
        setup = [
            "Create a replica of the source database.",
            "Set up a DMS replication task from Aurora to that replica.",
            "Test the Aurora-to-replica stream thoroughly.",
            "At cutover, stop replication from the source to Aurora and keep the Aurora-to-replica stream running.",
        ]
        steps = [
            "Stop all DMS replication tasks.", "Point the application to the replica.",
            "Verify the application works against the replica.", "The replica becomes the new source of truth.",
        ]
    elif kind == "dual_write":
        loss = "No data is lost, because the application keeps writing to the source as well as to Aurora."
        setup = [
            "Change the application to write to both the source and Aurora.",
            "Handle a failed write to either database without losing the other write.",
            "Test the dual-write path on a preview or staging deployment before cutover.",
        ]
        steps = ["Stop writing to Aurora.", "Continue with the source database only.", verify]
    elif kind == "bidirectional":
        loss = ("No data is lost while the bidirectional stream works. The reverse stream cannot be fully tested "
                "until after cutover.")
        setup = [
            "Create a test copy of the source and validate the Aurora-to-test-copy replication task before cutover.",
            "Configure DMS bidirectional replication between the source and Aurora.",
        ]
        steps = ["Stop the DMS tasks.", "Point the application back to the source, which has been kept up to date.", verify,
                 "Treat the Aurora cluster as deprecated."]
    else:
        text = ("The rollback plan for this strategy is documented and reviewed before cutover, using the rollback "
                "procedure of the Migrate phase.")
        return [("p", intro), ("p", text), ("p", STAYS_SENTENCE)]
    if plan.fast:
        return [("p", intro), ("p", loss), ("ol", steps), ("p", STAYS_SENTENCE)]
    return [
        ("p", intro),
        ("h3", "Data-loss risk"), ("p", loss),
        ("h3", "Set up before cutover"), ("ol", setup),
        ("h3", "Rollback steps"), ("ol", steps),
        ("p", STAYS_SENTENCE),
    ]


def build_cutover(plan: Plan) -> list[tuple]:
    choice, why = plan.decision("Cutover strategy")
    kind = classify(choice, CUTOVER_KINDS)
    switch = {
        "rolling": "Promote the migration branch preview deployment to production, and merge to the main branch once it is healthy.",
        "merge": "Merge the migration branch to the main branch, which triggers a production deploy.",
        "connection": "Update the database connection setting or secret to the Aurora writer endpoint and restart the application.",
        "maintenance": "Update the application connection configuration to the Aurora endpoint and redeploy.",
    }.get(kind or "", "Switch the application to Aurora as the chosen cutover strategy describes (" + choice + ").")
    verify = "Verify application health: logs, read and write operations, and critical flows."
    if plan.path == "offline":
        steps = [
            "Stop application writes (maintenance mode).",
            "Run the final copy and compare exact row counts between Supabase and Aurora.",
            "Reset sequences on Aurora.",
            switch, verify,
        ]
    else:
        steps = [
            "Confirm replication lag is near zero and row counts match between source and target.",
            "Stop application writes so replication can drain.",
            "Run a final row count comparison.",
            "Reset sequences on Aurora, because replication does not copy sequence values.",
            switch, verify,
        ]
    gate = ('Do not announce "ready for cutover" until both are true: data replication or copy is complete and '
            "validated, and application refactoring is complete and tested against Aurora on a preview or "
            "staging deployment.")
    return [
        ("p", ["Strategy (Assess Decision 8): ", ("b", choice), ". " + sentence(why)]),
        ("ol", steps),
        ("box", " verdict-warning", "CUTOVER GATE:", gate),
    ]


# -- 11. phases ---------------------------------------------------------------


def build_phases(plan: Plan) -> list[tuple]:
    if plan.fast:
        items = [
            ["Assess.", " Entry: none. Exit: plan validated and confirmed by you."],
            ["Mobilize.", " Entry: Assess completed. The Mobilize Decision 0 network assessment comes first. Exit: target ready and reachable."],
            ["Migrate.", " Entry: Mobilize completed. Exit: data migrated and validated, application switched to Aurora, and source decommissioned. The CUTOVER GATE must pass first."],
            ["Modernize.", " Entry: Migrate completed. Exit: optimization and cost review done."],
        ]
    else:
        items = [
            ["Assess.", " Entry: none. Exit: intake complete, cost analysis done, plan validated, and the plan explicitly confirmed by you."],
            ["Mobilize.", " Entry: Assess completed. The Mobilize Decision 0 network assessment comes first. Exit: infrastructure ready, connections tested, and the migration approach validated."],
            ["Migrate.", " Entry: Mobilize completed. Exit: data migrated and validated, application switched to Aurora, and source decommissioned. The CUTOVER GATE must pass first."],
            ["Modernize.", " Entry: Migrate completed. Exit: optimization, high availability and disaster recovery, and cost review done."],
        ]
    return [("ol", [[("b", name), rest] for name, rest in items])]


# -- 12. assumptions and open items -------------------------------------------


def assumption_rows(plan: Plan) -> tuple[list[list[str]], list[list[str]]]:
    meta = as_dict(plan.prefs.get("metadata"))
    entries = [a for a in as_list(plan.prefs.get("assumptions")) if isinstance(a, dict) and isinstance(a.get("id"), str)]
    defaulted = set(as_list(meta.get("questions_defaulted"))) | {a["id"] for a in entries if a.get("status") == "defaulted"}
    deferred = set(as_list(meta.get("questions_deferred"))) | {a["id"] for a in entries if a.get("status") == "deferred"}
    shown: list[list[str]] = []
    later: list[list[str]] = []
    for entry in entries:
        qid = entry["id"]
        if qid in defaulted:
            shown.append([qid, text_or(entry.get("label")), text_or(entry.get("value")), text_or(entry.get("consequence"))])
        if qid in deferred:
            later.append([qid, text_or(entry.get("label")), text_or(entry.get("asked_at"))])
    if plan.auto_pause:
        hours, acu = plan.cost_target.get("awake_hours_per_month"), plan.cost_target.get("awake_acu")
        awake = plan_number(hours) + " awake hours per month at " + plan_number(acu) + " ACU"
        index = next((i for i, r in enumerate(shown) if r[0] == AUTO_PAUSE_ASSUMPTION_ID), None)
        if index is None:
            entry = next((a for a in entries if a.get("id") == AUTO_PAUSE_ASSUMPTION_ID), {})
            shown.append([
                AUTO_PAUSE_ASSUMPTION_ID, text_or(entry.get("label"), "Workload shape"), awake,
                text_or(entry.get("consequence"), "Sets the Serverless v2 compute figure with automatic pause"),
            ])
        else:
            value = shown[index][2]
            has_both = all(
                re.search(r"(?<![\d.])" + re.escape(plain_number(n)) + r"(?![\d]|\.\d)", value)
                for n in (hours, acu) if is_number(n)
            )
            if not has_both:
                shown[index][2] = (value + ". " + awake) if value else awake
    return shown, later


def open_items(plan: Plan) -> list[str]:
    items: list[str] = []
    conditions = plan.verdict.get("conditions") or []
    if len(conditions) == 1:
        items.append("The plan condition in the summary stays open until it is resolved or accepted.")
    elif conditions:
        items.append(
            "The " + number_word(len(conditions)) + " plan conditions in the summary stay open until each is resolved or accepted."
        )
    pending = pending_replacements(plan)
    if pending:
        services = join_words([replacement_service(plan, k) for k in pending])
        items.append("The " + services + " " + ("replacement has" if len(pending) == 1 else "replacements have") + " not started.")
    if auth_decision_needed(plan):
        items.append(AUTH_DECISION_OPEN_ITEM)
    if not is_number(plan.current_monthly):
        items.append("Provide the Supabase plan and monthly cost so savings or increase can be stated.")
    if plan.rls_off:
        items.append(
            plural(plan.rls_off, "public table") + " " + ("has" if plan.rls_off == 1 else "have")
            + " row-level security disabled, so the source stays exposed to anyone holding the public key until it "
            "is secured or decommissioned. Enabling row-level security without policies blocks all access, so the "
            "remediation SQL is yours to run: this plan changes nothing on the source."
        )
        choice = plan.decision("Connectivity method")[0]
        reach = "Aurora is reached with IAM through the Data API" if uses_data_api(plan) else "the application reaches Aurora through " + choice
        items.append(
            "After cutover the application stops using the public key, so authorization has to be enforced in the "
            "application, server-side, because " + reach + "."
        )
    leftovers = [a for a in as_list(dig(plan.inv, "objects", "dms_artifacts")) if isinstance(a, dict)]
    if leftovers:
        names = ", ".join(text_or(a.get("table"), "unnamed") for a in leftovers)
        items.append(
            plural(len(leftovers), "table") + " with awsdms names (" + names + ") "
            + ("was" if len(leftovers) == 1 else "were") + " left by an earlier DMS task and "
            + ("is" if len(leftovers) == 1 else "are") + " excluded from the copy and from the table counts."
        )
    left_fns = [a for a in as_list(dig(plan.inv, "objects", "dms_artifact_functions")) if isinstance(a, dict)]
    left_triggers = [a for a in as_list(dig(plan.inv, "objects", "dms_artifact_event_triggers")) if isinstance(a, dict)]
    if left_fns or left_triggers:
        found_bits = [
            "function " + text_or(a.get("schema"), "public") + "." + text_or(a.get("function"), "unnamed") for a in left_fns
        ] + ["event trigger " + text_or(a.get("name"), "unnamed") for a in left_triggers]
        items.append(
            "The source also holds objects with awsdms names from an earlier DMS task (" + "; ".join(found_bits)
            + "). An event trigger of that kind runs on every DDL statement on the source. Decide whether to keep or "
            "drop them before a new DMS task starts. This plan changes nothing on the source."
        )
    resources = [r for r in as_list(plan.target.get("existing_resources")) if isinstance(r, dict) and text_or(r.get("id"))]
    evidence = plan.target.get("prior_migration_evidence") is True
    if resources:
        found = "; ".join(text_or(r.get("type")).replace("_", " ") + " " + text_or(r.get("id")) for r in resources)
        text = (
            "Existing resources were found in the target account (" + found + "). Decide whether to reuse them or "
            "create new ones: restoring into an existing cluster can collide with contents this plan does not know."
        )
        if evidence:
            text += " The evidence also points to an earlier migration of this database."
        items.append(text)
    elif evidence:
        items.append(
            "The source points to an earlier migration of this database. Check the account for resources it left "
            "behind before creating a new cluster."
        )
    if plan.ipv6_only and plan.path in ("offline", "hybrid"):
        items.append(
            "The source is IPv6-only. Check that the machine that runs the copy has an IPv6 route, or use a host "
            "that does. The options are covered under Dual-Stack connectivity in the prerequisites reference."
        )
    if not items:
        items.append("No open items remain beyond the assumptions and deferred questions above.")
    return items


def build_assumptions(plan: Plan) -> list[tuple]:
    shown, later = assumption_rows(plan)
    blocks: list[tuple] = [("h3", "Assumptions")]
    if shown:
        blocks.append((
            "table", "Answers that were defaulted, with what each one decides",
            ["ID", "Assumption", "Value applied", "What it decides"], shown, (),
        ))
    else:
        blocks.append(("p", "No answer was defaulted."))
    blocks.append(("h3", "Deferred to later phases"))
    if later:
        blocks.append(("table", "Questions that are asked in a later phase", ["ID", "Question", "Asked at"], later, ()))
    else:
        blocks.append(("p", "No question is deferred."))
    blocks += [("h3", "Open items"), ("ul", open_items(plan))]
    return blocks


# -- 13. approvals --------------------------------------------------------------


def build_approvals(plan: Plan) -> list[tuple]:
    blocks: list[tuple] = [("p", APPROVAL_NOTE)]
    if plan.mode == "confirmed":
        approval = as_dict(dig(plan.prefs, "decisions", "approval"))
        blocks += [
            ("p", "Plan confirmed: yes"),
            ("p", "Approver: " + ws(approval["approver"])),
            ("p", "Confirmed on: " + ws(approval["confirmed_on"])),
        ]
    else:
        blocks += [("p", "Plan confirmed: no (pending your review)"), ("p", "Approver: not yet recorded")]
    return blocks


BUILDERS = {
    "decision-summary": build_summary,
    "source-inventory": build_inventory,
    "feature-audit": build_features,
    "migration-strategy": build_strategy,
    "target-config": build_target,
    "network-plan": build_network,
    "exec-costs": build_costs,
    "exec-risks": build_risks,
    "rollback-plan": build_rollback,
    "cutover-plan": build_cutover,
    "phases-and-gates": build_phases,
    "exec-assumptions": build_assumptions,
    "plan-approvals": build_approvals,
}


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def render_html(sections: list[tuple[str, list[tuple]]], css: str) -> str:
    toc = ['<nav class="toc" id="toc" aria-label="Table of contents">', '<p class="toc-title">Contents</p>']
    toc += ['<a href="#' + sid + '">' + h(SECTION_TITLES[sid]) + "</a>" for sid, _ in sections]
    toc.append("</nav>")
    out = [
        "<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        "<title>" + h(REPORT_TITLE) + "</title>", css, "</head>", "<body>", '<div class="report">',
        "<h1>" + h(REPORT_TITLE) + "</h1>",
    ]
    for index, (sid, blocks) in enumerate(sections):
        out += ['<section id="' + sid + '">', "<h2>" + h(SECTION_TITLES[sid]) + "</h2>"]
        for block in blocks:
            kind = block[0]
            if kind == "verdict":
                out.append('<p class="verdict-headline">' + h(block[1]) + "</p>")
            elif kind == "meta":
                out.append('<p class="verdict-meta">' + h(block[1]) + "</p>")
            elif kind == "p":
                out.append("<p>" + inline_html(block[1]) + "</p>")
            elif kind == "h3":
                out.append("<h3>" + h(block[1]) + "</h3>")
            elif kind == "label":
                out.append('<p class="list-label">' + h(block[1]) + "</p>")
            elif kind in ("ul", "ol"):
                out.append("<" + kind + ">")
                out += ["<li>" + inline_html(item) + "</li>" for item in block[1]]
                out.append("</" + kind + ">")
            elif kind == "box":
                out.append('<div class="verdict' + block[1] + '"><strong>' + h(block[2]) + "</strong> " + inline_html(block[3]) + "</div>")
            elif kind == "table":
                _, caption, headers, rows, nums = block
                out.append("<table><caption>" + h(caption) + "</caption>")
                head = "".join(
                    '<th scope="col"' + (' class="num"' if i in nums else "") + ">" + h(name) + "</th>"
                    for i, name in enumerate(headers)
                )
                out += ["<thead><tr>" + head + "</tr></thead>", "<tbody>"]
                for row in rows:
                    cells = "".join(
                        "<td" + (' class="num"' if i in nums else "") + ">" + cell_html(cell) + "</td>"
                        for i, cell in enumerate(row)
                    )
                    out.append("<tr>" + cells + "</tr>")
                out.append("</tbody></table>")
        out.append("</section>")
        if index == 0:
            out += toc
    out += ["<footer>" + h(FOOTER_TEXT) + "</footer>", "</div>", "</body>", "</html>"]
    return "\n".join(out) + "\n"


def render_markdown(sections: list[tuple[str, list[tuple]]]) -> str:
    out = ["# " + REPORT_TITLE, ""]
    for sid, blocks in sections:
        out += ["## " + SECTION_TITLES[sid], ""]
        for block in blocks:
            kind = block[0]
            if kind == "verdict":
                out += ["Verdict: **" + md_escape(block[1]) + "**", ""]
            elif kind == "meta":
                out += [md_escape(block[1]), ""]
            elif kind == "p":
                out += [inline_md(block[1]), ""]
            elif kind == "h3":
                out += ["### " + md_escape(block[1]), ""]
            elif kind == "label":
                out += [md_escape(block[1]), ""]
            elif kind == "ul":
                out += ["- " + inline_md(item) for item in block[1]] + [""]
            elif kind == "ol":
                out += [str(n) + ". " + inline_md(item) for n, item in enumerate(block[1], 1)] + [""]
            elif kind == "box":
                out += [md_escape(block[2]) + " " + inline_md(block[3]), ""]
            elif kind == "table":
                _, caption, headers, rows, _nums = block
                out += ["Table: " + md_escape(caption), ""]
                out.append("| " + " | ".join(md_escape(name, True) for name in headers) + " |")
                out.append("| " + " | ".join("---" for _ in headers) + " |")
                for row in rows:
                    out.append("| " + " | ".join(inline_md(cell, True) for cell in row) + " |")
                out.append("")
    out += [FOOTER_MD, ""]
    return "\n".join(out)


def render(migration_dir: Path, mode: str, skill_base: Path) -> tuple[str, str]:
    """Both documents as strings. Raises RenderError before anything is written."""
    css = extract_css(skill_base)
    plan = Plan(migration_dir, mode)
    sections = [(sid, BUILDERS[sid](plan)) for sid in SECTION_ORDER]
    return render_html(sections, css), render_markdown(sections)


def write_pair(migration_dir: Path, html_text: str, md_text: str) -> tuple[Path, Path]:
    targets = [(migration_dir / OUTPUT_NAMES[0], html_text), (migration_dir / OUTPUT_NAMES[1], md_text)]
    temporary = []
    try:
        for path, text in targets:
            temp = path.with_name(path.name + ".tmp")
            with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            temporary.append((temp, path))
        for temp, path in temporary:
            os.replace(temp, path)
    except OSError as exc:
        for temp, _ in temporary:
            try:
                temp.unlink()
            except OSError:
                pass
        raise RenderError("cannot write the plan files: " + type(exc).__name__) from None
    return targets[0][0], targets[1][0]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render the Supabase migration plan (HTML and Markdown).")
    parser.add_argument("--mode", required=True, choices=["decision", "confirmed"])
    parser.add_argument("--migration-dir", required=True, help="the migration directory that holds the JSON inputs")
    parser.add_argument(
        "--skill-base", default=None,
        help="the directory that holds SKILL.md (default: the skill that contains this script)",
    )
    args = parser.parse_args(argv)
    migration_dir = Path(args.migration_dir)
    skill_base = Path(args.skill_base) if args.skill_base else Path(__file__).resolve().parent.parent
    try:
        if not migration_dir.is_dir():
            raise RenderError("input missing: migration directory " + str(migration_dir) + " does not exist")
        html_text, md_text = render(migration_dir, args.mode, skill_base)
        html_path, md_path = write_pair(migration_dir, html_text, md_text)
    except RenderError as exc:
        print("render-supabase-migration-plan: " + str(exc), file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - never show a traceback for a malformed input
        print("render-supabase-migration-plan: internal error (" + type(exc).__name__ + "): check the inputs", file=sys.stderr)
        return 1
    print("RENDERED " + str(html_path) + " " + str(md_path))
    return 0


if __name__ == "__main__":
    sys.exit(main())
