#!/usr/bin/env python3
"""Validate the Supabase to Aurora migration plan report (HTML plus Markdown twin).

The plan is written at the end of Assess (step A5), before anything is created
on AWS. This script is the gate that stops a plan with a wrong or invented
number, a missing section, or a leaked secret from reaching the user. Rendering
rules live in references/shared/report-template.md. Cost figures come from
cost-estimate.json, the verdict and approvals from preferences.json.

Modes:
  decision   The draft shown at the confirmation gate (also the "saved, stop
             here" end state). Approvals are pending.
  confirmed  The plan after the user confirmed it. Approvals are stamped.

Beyond layout and figures it ties the verdict (go needs no blocking inventory
fact), the costed replacement services, a recorded public access exception and
the phase state to the data in the JSON inputs.

Both --mode and --migration-dir are required. A missing or unreadable input is
an error, never a skip. The HTML is parsed with the stdlib parser (same approach
as the plugin's other report validators), so markup inside comments, templates,
scripts and hidden elements never counts as rendered content.

Exit 0 and print REPORT_OK on success. Exit 1, print REPORT_FAIL and one bullet
per error on stderr on failure. Nothing here calls the network or AWS.

Usage:
  python3 validate-supabase-migration-plan.py "$MIGRATION_DIR/migration-plan.html" \\
      --mode decision --migration-dir "$MIGRATION_DIR"
"""

from __future__ import annotations

import argparse
import datetime
import json
import math
import re
import sys
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from pathlib import Path

# --------------------------------------------------------------------------
# Fixed vocabulary. report-template.md lists the same values; a test compares
# the two so docs and code cannot drift.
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

SOURCE_INVENTORY_IDS = [f"D{i}" for i in range(1, 15)]

FEATURE_ROWS = [
    "Auth",
    "Storage",
    "Realtime",
    "Edge Functions",
    "PostgREST/SDK",
    "Row-Level Security",
]
# feature-audit row -> key under source-inventory.json "features". Row-Level
# Security is read from the "rls" object instead.
FEATURE_INVENTORY_KEY = {
    "Auth": "auth",
    "Storage": "storage",
    "Realtime": "realtime",
    "Edge Functions": "edge_functions",
    "PostgREST/SDK": "postgrest",
}

PHASE_NAMES = ["Assess", "Mobilize", "Migrate", "Modernize"]

OPTION_KEYS = [
    "provisioned_on_demand",
    "provisioned_ri_1yr",
    "provisioned_ri_3yr",
    "db_savings_plan_1yr",
    "serverless_v2",
    "serverless_v2_savings_plan",
]

PRICING_BASES = ("live", "approximate")
# Options whose rates the Price List API does not return (Database Savings Plans).
ALWAYS_APPROXIMATE_OPTIONS = ("db_savings_plan_1yr", "serverless_v2_savings_plan")
# data-cost-key anchors. Names ending in an underscore take a suffix (an option
# key, a component key plus _aurora or _source, or a replacement feature).
COST_ANCHOR_NAMES = [
    "aurora_monthly_recommended",
    "supabase_monthly_current",
    "option_monthly_",
    "option_pct_",
    "component_",
    "replacement_",
]

PRICING_METHOD_LABELS = {
    "aws_pricing_mcp": "AWS Pricing MCP server",
    "price_list_api": "AWS Price List API",
    "published_rates": "Published AWS rates",
}

PATH_LABELS = {
    "offline": "Offline",
    "online-native-replication": "Online (native replication)",
    "online-dms": "Online (DMS)",
    "hybrid": "Hybrid",
}
MODE_LABELS = {"full_path": "Full Path", "fast_path": "Fast Path"}
NATIVE_REPLICATION_PATHS = ("online-native-replication", "hybrid")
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
AUTH_DECISION_PHRASE = "auth: decision needed, no sign-in in the app"
AUTH_PENDING_RE = re.compile(r"(?:\bauth\b|amazon cognito)[^.|]{0,60}?\bnot started\b")
VERDICT_OUTCOMES = ("go", "conditional_go", "defer_for_evidence")
AURORA_SOURCES = ("docs", "fixed_list", "cluster")

RISK_HEADERS = ["Risk", "Impact", "Likelihood", "Mitigation"]
MIN_RISK_ROWS = {"full_path": 3, "fast_path": 1}
MAX_RISK_ROWS = {"fast_path": 4}
RLS_FIRST_MODES = ("fast_path",)
RLS_OFF_PHRASE = "row-level security"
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
    non-string, is not Free. The same function is defined in render-supabase-migration-plan.py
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

CONDITIONS_H3 = "Conditions"
FLIP_H3 = "What would change this"
ASSUMPTIONS_H3 = "Assumptions"
DEFERRED_H3 = "Deferred to later phases"
OPEN_ITEMS_H3 = "Open items"

FOOTER_PHRASES = ("draft for review", "verify figures before", "sign-off")
APPROVAL_EXPECTATION_NOTE = "no aws resource is created"

# Secret patterns scanned in the report files and the JSON inputs. A finding
# reports the pattern name and the line, never the matched value.
SECRET_PATTERNS = [
    ("aws-access-key-id", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("aws-temporary-key-id", re.compile(r"ASIA[0-9A-Z]{16}")),
    # Split literals keep secret scanners quiet about this file.
    ("aws-secret-access-key", re.compile(r"aws_secret" r"_access_key", re.I)),
    ("aws-session-token", re.compile(r"aws_session" r"_token", re.I)),
    ("private-key-block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "jwt",
        re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,}"),
    ),
    ("supabase-secret-key", re.compile(r"sb_secret_[A-Za-z0-9_-]+")),
    ("github-token", re.compile(r"gh[pousr]_[A-Za-z0-9]{36,}")),
    ("slack-token", re.compile(r"xox[baprs]-[A-Za-z0-9-]{10,}")),
]
# scheme://user:password@host for any scheme (postgres, postgresql+psycopg2,
# mysql, redis, amqp). Group 1 is the scheme, group 2 the password. A password
# that is an environment variable reference or a placeholder is allowed.
URI_PASSWORD_RE = re.compile(r"\b([a-z][a-z0-9+.-]*)://[^\s:@/]+:([^\s@]+)@", re.I)
URI_PLACEHOLDER_RE = re.compile(
    r"^(?:\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|\[[^\]]*\]|<[^>]*>|&lt;.*?&gt;)$"
)
# A bare 40-character AWS secret access key: base64 alphabet, mixed case and a
# digit. Hex-only strings (commit hashes) have no upper and lower case together.
BARE_AWS_SECRET_RE = re.compile(r"(?<![A-Za-z0-9/+=_-])[A-Za-z0-9/+]{40}(?![A-Za-z0-9/+=_-])")
# Group 1 is the keyword, group 2 the value. A value that is an environment
# variable reference or a <placeholder> is allowed. For the keywords "secret"
# and "token" only, lowercase words joined by hyphens are prose, not a value
# (for example the name of a Secrets Manager secret).
GENERIC_SECRET_RE = re.compile(
    r"(password|passwd|secret|token|api[_-]?key|service[_-]?role(?:\s+key)?)"
    r"[\"']?\s*[:=]\s*[\"']?([^\s\"',]{8,})",
    re.I,
)
ENV_REFERENCE_RE = re.compile(r"^(?:\$\{?[A-Za-z_][A-Za-z0-9_]*\}?|<[^>]*>)")
HYPHENATED_WORDS_RE = re.compile(r"[a-z]+(?:-[a-z]+)+")

# The report must not assert anything about Aurora and outbound IPv6. The
# legacy pattern is kept as an extra net; find_ipv6_claim is the real detector.
# Every pattern is built from split literals so this file never carries the
# wording itself.
BANNED_IPV6_RE = re.compile(
    r"(?:cannot|can't|can\s+not|unable\s+to)\s+(?:make\s+)?(?:any\s+)?outbound\s+IP" r"v6",
    re.I,
)
_V6 = r"IP" r"v6"
AURORA_WORD_RE = re.compile(r"\bAu" r"rora\b", re.I)
IPV6_WORD_RE = re.compile(_V6, re.I)
IPV6_ONLY_RE = re.compile(_V6 + r"[- ]only", re.I)
IPV6_NEGATION_RE = re.compile(
    r"\b(?:cannot|can't|can\s+not|unable|not\s+able|isn't|is\s+not|aren't|are\s+not|"
    r"does\s+not|doesn't|do\s+not|don't|never|without|fails?\s+to|"
    r"not\s+(?:possible|supported|available|working)|unsupported|impossible|limited|blocked)\b",
    re.I,
)
# "a confirmed limitation of X", not a topic label such as "IPv6 limitation, MCP setup".
IPV6_LIMITATION_RE = re.compile(
    r"\b(?:confirmed|known|hard)\s+limitation|\blimitations?\s+(?:of|in|with|for|on)\b", re.I
)
IPV6_NO_OUTBOUND_RE = re.compile(
    r"\bno\s+outbound\s+" + _V6 + r"|outbound\s+" + _V6 + r"\b[^.]*\b(?:not|no)\b", re.I
)

_NUMBER_WORDS = (
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"a\s+few|a\s+couple\s+of|a|an|few|several|couple)"
)
_TIME_UNITS = r"(?:business\s+)?(?:days?|weeks?|hours?|months?|sprints?)"
# "monthly" and "per month" are fine (they appear in "estimated monthly"), and
# so are Q1..Q4 (they collide with the intake question IDs).
DURATION_RE = re.compile(
    rf"\b\d+\s*(?:-|to)?\s*\d*\s*{_TIME_UNITS}\b"
    rf"|\b{_NUMBER_WORDS}[\s-]+{_TIME_UNITS}\b"
    r"|\b(?:per|every|each)\s+(?:day|week|hour)\b"
    r"|\b(?:daily|weekly)\b"
    r"|\bweek\s*\d+\b",
    re.I,
)
LABOUR_RE = re.compile(
    r"engineer[- ]hours?|person[- ](?:weeks?|days?|months?)|\bFTEs?\b|"
    r"\blabou?r\s+(?:cost|rate)s?\b|"
    r"\bman[- ](?:days?|weeks?|months?)\b|"
    r"\b(?:developer|engineer|consultant)[- ](?:days?|weeks?|months?|hours?)\b|"
    r"(?<![$\d.])\b\d+(?:\.\d+)?\s*(?:/|per\s+)(?:hour|hr)\b",
    re.I,
)
JSON_FILENAME_RE = re.compile(r"\b[\w.-]+\.json\b", re.I)
RESOURCE_ID_RE = re.compile(r"\baws_[a-z0-9_]+\.[a-z0-9_]+")
SLASH_DATE_RE = re.compile(r"\b\d{1,2}/\d{1,2}/\d{4}\b")
SECTION_N_RE = re.compile(r"^\s*section\s+\d+", re.I)
ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

NO_DURATION_SECTIONS = ("phases-and-gates", "decision-summary")
NO_INTERNAL_VOCAB_SECTIONS = ("decision-summary", "exec-costs", "exec-risks")

# Keys of cost-estimate.json that hold a dollar amount.
MONEY_KEYS = {
    "current_monthly",
    "source_monthly",
    "aurora_monthly",
    "monthly_compute",
    "monthly_non_compute",
    "monthly_total",
    "monthly",
    "rate",
}

# A "$" glued to a name (price$500) belongs to the name, not to a dollar figure.
# Group 1 is the amount, group "scale" a k/M/B or thousand/million/billion suffix.
MONEY_RE = re.compile(
    r"(?<![A-Za-z0-9_])(?:US)?\$\s*([0-9][0-9,]*(?:\.[0-9]+)?)"
    r"(?P<scale>[kKmMbB]\b|\s*(?:thousand|million|billion)\b)?"
)
CENTS_RE = re.compile(r"(?<![A-Za-z0-9_])\$([0-9][0-9,]*)\.([0-9]{2})\b")
# "4000 dollars", "4000 USD" and friends: an amount that skips the $N form.
WORD_DOLLARS_RE = re.compile(
    r"(?<![$\d.,])\b\d[\d,]*(?:\.\d+)?\s*(?:dollars?|USD|bucks?)\b", re.I
)
# Any currency other than the ASCII dollar sign (after NFKC folding).
OTHER_CURRENCY_RE = re.compile(
    "[\u20ac\u00a3\u00a5\u20b9]\\s*\\d|\\b\\d[\\d,.]*\\s*(?:EUR|GBP|JPY|INR)\\b"
)
# A bare "/mo" is the unit of an ordinary monthly total, so it does not make a
# cents figure acceptable. "/mo per <unit>" and real units do.
RATE_SUFFIX_RE = re.compile(
    r"^\s*(?:/|\(|\bper\b)?\s*(?:mo\b\s*(?:per\b\s*)?)?"
    r"(?:hr|hour|hourly|acu|acu-hr|vcpu|gb|gib|tb|image|unit|policy|1m|10k|"
    r"[0-9]+-mo)\b",
    re.I,
)
CENTS_MEANINGFUL_BELOW = 2
PCT_RE = re.compile(r"([+\-\u2212]?\d+(?:\.\d+)?)\s*%")

# Inline CSS the report must carry (checked on the body and on the section card
# rule separately because declaration order is free).
CSS_CONTRACT = [
    (r":focus-visible\s*\{", "keyboard focus must be visibly styled"),
    (
        r"@media\s*\([^)]*max-width\s*:\s*700px[^)]*\)",
        "a 700px mobile breakpoint is required",
    ),
    (r"@media\s+print\s*\{", "print styling is required"),
    (
        r"\.(?:report|container)\s*\{[^}]*max-width\s*:",
        "the report shell must constrain line length with max-width",
    ),
]

INPUT_FILES = {
    "cost": "cost-estimate.json",
    "prefs": "preferences.json",
    "inventory": "source-inventory.json",
}

# --------------------------------------------------------------------------
# Small HTML tree (stdlib parser). Inert subtrees (script, style, template) and
# hidden subtrees are flagged so "rendered" checks can skip them.
# --------------------------------------------------------------------------

VOID_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}
INERT_TAGS = {"script", "style", "template"}
INLINE_TAGS = {
    "a", "abbr", "b", "bdi", "bdo", "cite", "code", "data", "dfn", "em", "i",
    "kbd", "mark", "q", "s", "samp", "small", "span", "strong", "sub", "sup",
    "time", "u", "var", "wbr",
}


class Node:
    """One element. Children are Node objects or plain text strings."""

    __slots__ = ("tag", "attrs", "children", "parent", "inert", "hidden")

    def __init__(self, tag: str, attrs: dict[str, str], parent: "Node | None") -> None:
        self.tag = tag
        self.attrs = attrs
        self.children: list[Node | str] = []
        self.parent = parent
        self.inert = bool(parent and parent.inert) or tag in INERT_TAGS
        style = re.sub(r"\s+", "", attrs.get("style", "")).lower()
        self.hidden = (
            bool(parent and parent.hidden)
            or "hidden" in attrs
            or attrs.get("aria-hidden", "").strip().lower() == "true"
            or "display:none" in style
            or "visibility:hidden" in style
        )

    @property
    def rendered(self) -> bool:
        return not (self.inert or self.hidden)

    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())


# Elements whose missing end tag changes what the page shows (a table that
# swallows the next section, a div that never closes). Optional-end-tag
# elements such as li, p, tr and td are not tracked.
STRUCTURAL_TAGS = {
    "table", "thead", "tbody", "section", "div", "nav", "ul", "ol", "footer",
    "style", "title", "caption",
}


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root", {}, None)
        self._cur = self.root
        self.doctype = ""
        self.stray_end_tags: dict[str, int] = {}
        self.unclosed: dict[str, int] = {}

    def handle_decl(self, decl: str) -> None:
        if not self.doctype:
            self.doctype = norm(decl).casefold()

    def _note_unclosed(self, node: "Node | None", stop: "Node | None") -> None:
        while node is not None and node is not stop and node is not self.root:
            if node.tag in STRUCTURAL_TAGS:
                self.unclosed[node.tag] = self.unclosed.get(node.tag, 0) + 1
            node = node.parent

    def close(self) -> None:
        super().close()
        self._note_unclosed(self._cur, None)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self._cur)
        self._cur.children.append(node)
        if tag not in VOID_TAGS:
            self._cur = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k.lower(): (v or "") for k, v in attrs}, self._cur)
        self._cur.children.append(node)

    def handle_endtag(self, tag: str) -> None:
        if tag in VOID_TAGS:
            return
        node: Node | None = self._cur
        while node is not None and node is not self.root:
            if node.tag == tag:
                self._note_unclosed(self._cur, node)
                self._cur = node.parent or self.root
                return
            node = node.parent
        self.stray_end_tags[tag] = self.stray_end_tags.get(tag, 0) + 1

    def handle_data(self, data: str) -> None:
        self._cur.children.append(data)


def parse_html_checked(html: str) -> _TreeBuilder:
    """Parse and keep what the parse learned: the doctype and the structure issues."""
    builder = _TreeBuilder()
    builder.feed(html)
    builder.close()
    return builder


def parse_html(html: str) -> Node:
    return parse_html_checked(html).root


def walk(node: Node):
    """All descendant elements in document order (rendered or not).

    Iterative on purpose: a hostile or broken report can nest elements far
    deeper than the interpreter recursion limit.
    """
    stack = [iter(node.children)]
    while stack:
        for child in stack[-1]:
            if isinstance(child, Node):
                yield child
                stack.append(iter(child.children))
                break
        else:
            stack.pop()


def find_all(node: Node, tag: str | None = None, rendered_only: bool = True) -> list[Node]:
    return [
        n
        for n in walk(node)
        if (tag is None or n.tag == tag) and (n.rendered or not rendered_only)
    ]


def rendered_text(node: Node) -> tuple[str, list[int]]:
    """Decoded text a reader sees, plus the offsets of block boundaries."""
    parts: list[str] = []
    boundaries: list[int] = []
    size = 0

    def add(text: str, boundary: bool = False) -> None:
        nonlocal size
        if not text:
            return
        if boundary:
            boundaries.append(size)
        parts.append(text)
        size += len(text)

    # Explicit stack of (children iterator, closes a block element).
    stack: list[tuple] = [(iter(node.children), False)]
    while stack:
        children, closes_block = stack[-1]
        for child in children:
            if isinstance(child, str):
                add(child)
                continue
            if not child.rendered:
                continue
            block = child.tag not in INLINE_TAGS
            if block:
                add(" ", True)
            stack.append((iter(child.children), block))
            break
        else:
            stack.pop()
            if closes_block:
                add(" ", True)
    return "".join(parts), boundaries


def norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def text_of(node: Node) -> str:
    return norm(rendered_text(node)[0])


def fold(text: str) -> str:
    return norm(text).casefold()


# --------------------------------------------------------------------------
# Money helpers
# --------------------------------------------------------------------------


def round_half_up(value: float, places: int = 0) -> Decimal:
    """Round half up (98.5 -> 99, 2.5 -> 3, 0.125 -> 0.13). Rejects NaN and infinity."""
    if isinstance(value, bool) or not math.isfinite(value):
        raise ValueError("not a finite number")
    return Decimal(str(value)).quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP)


def canonical_money(value: float) -> str:
    """Whole dollars for monthly-scale figures, cents below $2. Rounds half up."""
    whole = round_half_up(value)
    if abs(whole) >= CENTS_MEANINGFUL_BELOW:
        return str(int(whole))
    return str(round_half_up(value, 2))


def fold_unicode(text: str) -> str:
    """NFKC folding, so a full-width dollar sign counts as a dollar sign."""
    return unicodedata.normalize("NFKC", text)


def money_tokens(text: str) -> list[str]:
    out: list[str] = []
    for match in MONEY_RE.finditer(fold_unicode(text)):
        try:
            out.append(canonical_money(float(match.group(1).replace(",", ""))))
        except ValueError:
            continue
    return out


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def money_leaves(data: object) -> set[str]:
    found: set[str] = set()
    stack = [data]
    while stack:
        obj = stack.pop()
        if isinstance(obj, dict):
            for key, value in obj.items():
                if key in MONEY_KEYS and is_number(value):
                    found.add(canonical_money(value))
                else:
                    stack.append(value)
        elif isinstance(obj, list):
            stack.extend(obj)
    return found


# --------------------------------------------------------------------------
# Inputs
# --------------------------------------------------------------------------


class Context:
    """Everything the checks read."""

    def __init__(self, report_path: Path, mode: str, migration_dir: Path) -> None:
        self.report_path = report_path
        self.mode = mode
        self.dir = migration_dir
        self.html = ""
        self.md = ""
        self.decision_md = ""
        self.root: Node = Node("#root", {}, None)
        self.body: Node = self.root
        self.doctype = ""
        self.stray_end_tags: dict[str, int] = {}
        self.unclosed: dict[str, int] = {}
        self.sections: dict[str, list[Node]] = {}
        self.section_order: list[str] = []
        self.cost: dict = {}
        self.prefs: dict = {}
        self.inventory: dict = {}
        self.phase: dict | None = None
        self.path_mode = "full_path"

    # Convenience accessors -------------------------------------------------
    def decisions(self) -> dict:
        value = self.prefs.get("decisions")
        return value if isinstance(value, dict) else {}

    def verdict(self) -> dict:
        value = self.decisions().get("plan_verdict")
        return value if isinstance(value, dict) else {}

    def section(self, section_id: str) -> Node | None:
        found = self.sections.get(section_id)
        return found[0] if found else None

    def section_text(self, section_id: str) -> str:
        node = self.section(section_id)
        return text_of(node) if node else ""


def _reject_constant(token: str) -> float:
    raise ValueError(f"{token} is not allowed in JSON")


def _finite_float(token: str) -> float:
    value = float(token)
    if not math.isfinite(value):
        raise ValueError("number out of range")
    return value


def _slurp(path: Path, label: str, errors: list[str], missing: str) -> str | None:
    """Read one input as UTF-8. A NUL byte is never legitimate in these files."""
    if not path.is_file():
        errors.append(f"input missing: {label} {missing}")
        return None
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, ValueError) as exc:
        errors.append(f"input unreadable: {label} ({type(exc).__name__})")
        return None
    if "\x00" in text:
        errors.append(f"input invalid: {label} contains a NUL byte")
        return None
    return text


def _read_json(path: Path, label: str, errors: list[str]) -> dict | None:
    text = _slurp(path, label, errors, "not found in the migration directory")
    if text is None:
        return None
    try:
        data = json.loads(text, parse_constant=_reject_constant, parse_float=_finite_float)
    except (ValueError, RecursionError) as exc:
        errors.append(f"input unreadable: {label} is not valid JSON ({type(exc).__name__})")
        return None
    if not isinstance(data, dict):
        errors.append(f"input invalid: {label} must contain a JSON object")
        return None
    return data


def _read_text(path: Path, label: str, errors: list[str]) -> str | None:
    text = _slurp(path, label, errors, "not found")
    if text is None:
        return None
    if not text.strip():
        errors.append(f"input empty: {label}")
        return None
    return text


def check_inputs(ctx: Context) -> list[str]:
    """Check 1: every input exists, parses, and carries the fields the checks need."""
    errors: list[str] = []
    if not ctx.dir.is_dir():
        return [f"input missing: migration directory {ctx.dir} does not exist"]
    html = _read_text(ctx.report_path, f"report {ctx.report_path.name}", errors)
    md = _read_text(ctx.dir / "migration-plan.md", "migration-plan.md", errors)
    decision_md = _read_text(ctx.dir / "decision-summary.md", "decision-summary.md", errors)
    cost = _read_json(ctx.dir / INPUT_FILES["cost"], INPUT_FILES["cost"], errors)
    prefs = _read_json(ctx.dir / INPUT_FILES["prefs"], INPUT_FILES["prefs"], errors)
    inventory = _read_json(ctx.dir / INPUT_FILES["inventory"], INPUT_FILES["inventory"], errors)
    if errors:
        return errors
    assert html is not None and md is not None and decision_md is not None
    assert cost is not None and prefs is not None and inventory is not None
    ctx.html, ctx.md, ctx.decision_md = html, md, decision_md
    ctx.cost, ctx.prefs, ctx.inventory = cost, prefs, inventory

    decisions = ctx.decisions()
    verdict = ctx.verdict()
    if not decisions:
        errors.append("preferences.json: decisions object is missing")
    if verdict.get("outcome") not in VERDICT_OUTCOMES:
        errors.append(
            "preferences.json: decisions.plan_verdict.outcome must be one of "
            + ", ".join(VERDICT_OUTCOMES)
        )
    if not isinstance(verdict.get("outcome_label"), str) or not verdict.get("outcome_label", "").strip():
        errors.append("preferences.json: decisions.plan_verdict.outcome_label must be a non-empty string")
    for key in ("conditions", "would_flip_if"):
        value = verdict.get(key)
        if not isinstance(value, list) or not all(isinstance(v, str) and v.strip() for v in value):
            errors.append(f"preferences.json: decisions.plan_verdict.{key} must be a list of non-empty strings")
    if decisions.get("path_mode") not in MODE_LABELS:
        errors.append("preferences.json: decisions.path_mode must be fast_path or full_path")
    else:
        ctx.path_mode = decisions["path_mode"]
    if decisions.get("path") not in PATH_LABELS:
        errors.append("preferences.json: decisions.path must be one of " + ", ".join(PATH_LABELS))
    errors.extend(_check_input_types(ctx))
    return errors


def _check_input_types(ctx: Context) -> list[str]:
    """Shapes the later checks index into. A wrong type is an error, never a crash."""
    errors: list[str] = []
    unavailable = ctx.inventory.get("unavailable")
    if unavailable is not None and not (
        isinstance(unavailable, list)
        and all(isinstance(i, dict) and isinstance(i.get("id"), str) for i in unavailable)
    ):
        errors.append(
            "input invalid: source-inventory.json unavailable must be a list of objects with a string id"
        )
    no_pk = ctx.inventory.get("tables_without_pk")
    if no_pk is not None and not (
        isinstance(no_pk, list)
        and all(isinstance(i, dict) and isinstance(i.get("table"), str) for i in no_pk)
    ):
        errors.append(
            "input invalid: source-inventory.json tables_without_pk must be a list of objects with a string table"
        )
    extensions = ctx.inventory.get("extensions")
    for index, ext in enumerate(extensions if isinstance(extensions, list) else []):
        if not isinstance(ext, dict):
            continue
        if "aurora_source" in ext and ext["aurora_source"] not in AURORA_SOURCES:
            errors.append(
                f"input invalid: source-inventory.json extensions[{index}].aurora_source must be one of "
                + ", ".join(AURORA_SOURCES)
            )
        if "used" in ext and not isinstance(ext["used"], bool):
            errors.append(f"input invalid: source-inventory.json extensions[{index}].used must be true or false")
        checked = ext.get("aurora_doc_checked_version")
        if "aurora_doc_checked_version" in ext and not (isinstance(checked, str) and checked.strip()):
            errors.append(
                f"input invalid: source-inventory.json extensions[{index}].aurora_doc_checked_version "
                "must be a non-empty string"
            )
    assumptions = ctx.prefs.get("assumptions")
    if assumptions is not None and not (
        isinstance(assumptions, list)
        and all(isinstance(i, dict) and isinstance(i.get("id"), str) for i in assumptions)
    ):
        errors.append(
            "input invalid: preferences.json assumptions must be a list of objects with a string id"
        )
    target = ctx.prefs.get("target")
    if isinstance(target, dict):
        exception = target.get("public_access_exception")
        if exception is not None and not isinstance(exception, str):
            errors.append("input invalid: preferences.json target.public_access_exception must be a string or null")
    metadata = ctx.prefs.get("metadata")
    if metadata is not None and not isinstance(metadata, dict):
        errors.append("input invalid: preferences.json metadata must be an object")
    elif isinstance(metadata, dict):
        for key, value in metadata.items():
            if key.startswith("questions_") and not (
                isinstance(value, list) and all(isinstance(q, str) for q in value)
            ):
                errors.append(f"input invalid: preferences.json metadata.{key} must be a list of strings")
    return errors


# --------------------------------------------------------------------------
# Structure
# --------------------------------------------------------------------------


def index_sections(ctx: Context) -> None:
    builder = parse_html_checked(ctx.html)
    ctx.root = builder.root
    ctx.doctype = builder.doctype
    ctx.stray_end_tags = builder.stray_end_tags
    ctx.unclosed = builder.unclosed
    bodies = find_all(ctx.root, "body")
    ctx.body = bodies[0] if bodies else ctx.root
    ctx.sections = {}
    ctx.section_order = []
    for node in find_all(ctx.root, "section"):
        sid = node.attrs.get("id")
        if not sid:
            continue
        ctx.sections.setdefault(sid, []).append(node)
        ctx.section_order.append(sid)


def check_sections(ctx: Context) -> list[str]:
    """Check 2: 13 sections, once each, in order, with the fixed h2 titles."""
    errors: list[str] = []
    for sid in SECTION_ORDER:
        count = len(ctx.sections.get(sid, []))
        if count == 0:
            errors.append(f'missing section: <section id="{sid}"> is not rendered')
        elif count > 1:
            errors.append(f'duplicate section: <section id="{sid}"> appears {count} times')
    present = [s for s in ctx.section_order if s in SECTION_TITLES]
    expected_present = [s for s in SECTION_ORDER if s in ctx.sections]
    if present and sorted(set(present), key=present.index) != expected_present:
        errors.append("section order: sections must appear in the order " + ", ".join(SECTION_ORDER))
    for sid in SECTION_ORDER:
        node = ctx.section(sid)
        if node is None:
            continue
        h2s = [n for n in find_all(node, "h2")]
        if not h2s:
            errors.append(f'section "{sid}" has no <h2>')
        elif text_of(h2s[0]) != SECTION_TITLES[sid]:
            errors.append(
                f'section "{sid}" h2 is "{text_of(h2s[0])}" but must be "{SECTION_TITLES[sid]}"'
            )
    for heading in find_all(ctx.body):
        if heading.tag in ("h1", "h2", "h3", "h4") and SECTION_N_RE.match(text_of(heading)):
            errors.append(f'heading "{text_of(heading)}" uses a numeric "Section N" label; use the plain title')
    return errors


def check_toc(ctx: Context) -> list[str]:
    """Check 3: the contents list follows the summary and links to every section."""
    navs = [n for n in find_all(ctx.body, "nav") if "toc" in n.classes()]
    if len(navs) != 1:
        return [f'expected exactly one <nav class="toc">, found {len(navs)}']
    nav = navs[0]
    errors: list[str] = []
    first_child = next((c for c in nav.children if isinstance(c, Node)), None)
    if not (
        first_child is not None
        and first_child.tag == "p"
        and "toc-title" in first_child.classes()
        and text_of(first_child) == "Contents"
    ):
        errors.append('contents list needs a visible "Contents" label: <p class="toc-title">Contents</p> as its first child')
    order = {id(n): i for i, n in enumerate(walk(ctx.root))}
    summary = ctx.section("decision-summary")
    first_after = ctx.section("source-inventory")
    if summary is not None:
        last_in_summary = max(order[id(n)] for n in [summary, *walk(summary)])
        if order[id(nav)] < last_in_summary:
            errors.append("contents list (nav.toc) must come after the decision-summary section")
    if first_after is not None and order[id(nav)] > order[id(first_after)]:
        errors.append("contents list (nav.toc) must come before the source-inventory section")
    linked: set[str] = set()
    for link in find_all(nav, "a"):
        href = link.attrs.get("href", "")
        if not href.startswith("#"):
            continue
        target = href[1:]
        linked.add(target)
        if target not in ctx.sections:
            errors.append(f'contents link "{href}" does not resolve to a rendered section')
    for sid in SECTION_ORDER:
        if sid in ctx.sections and sid not in linked:
            errors.append(f'contents list does not link to section "{sid}"')
    return errors


# --------------------------------------------------------------------------
# Verdict
# --------------------------------------------------------------------------


def _list_items(section: Node) -> list[str]:
    return [text_of(li) for li in find_all(section, "li")]


def _contains_item(items: list[str], entry: str) -> bool:
    wanted = fold(entry)
    return any(wanted in fold(item) for item in items)


def _plan_lists(ctx: Context) -> tuple[list[str], list[str], list[str], list[str]]:
    verdict = ctx.verdict()
    recommended = ctx.cost.get("recommended") if isinstance(ctx.cost.get("recommended"), dict) else {}
    return (
        [c for c in verdict.get("conditions", []) if isinstance(c, str)],
        [c for c in recommended.get("conditions", []) if isinstance(c, str)],
        [c for c in verdict.get("would_flip_if", []) if isinstance(c, str)],
        [c for c in recommended.get("would_flip_if", []) if isinstance(c, str)],
    )


def _go_blockers(ctx: Context) -> list[str]:
    """Facts in the inventory that rule out a plain "go" (D-E). conditional_go needs no trigger."""
    inv = ctx.inventory
    reasons: list[str] = []
    no_pk = inv.get("tables_without_pk")
    if isinstance(no_pk, list) and no_pk:
        reasons.append(f"{len(no_pk)} table(s) have no primary key")
    extensions = inv.get("extensions") if isinstance(inv.get("extensions"), list) else []
    risky = [
        e for e in extensions
        if isinstance(e, dict) and e.get("aurora") not in (None, "compatible") and e.get("used") is not False
    ]
    if risky:
        reasons.append(f"{len(risky)} extension(s) are not clearly compatible with Aurora")
    connectivity = inv.get("connectivity") if isinstance(inv.get("connectivity"), dict) else {}
    if connectivity.get("ipv6_only") is True:
        reasons.append("the source is IPv6-only")
    rls = inv.get("rls") if isinstance(inv.get("rls"), dict) else {}
    uses = rls.get("policies_using_supabase_functions")
    if is_number(uses) and uses > 0:
        reasons.append(f"{uses} row-level security policies call Supabase functions")
    account = _target(ctx).get("account")
    if isinstance(account, dict) and account.get("shared") is True:
        reasons.append("the AWS account is shared with other teams")
    return reasons


def check_verdict(ctx: Context) -> list[str]:
    """Check 4: typography-first verdict, labelled condition lists, meta line."""
    summary = ctx.section("decision-summary")
    if summary is None:
        return []
    errors: list[str] = []
    verdict = ctx.verdict()
    headlines = [n for n in find_all(summary) if "verdict-headline" in n.classes()]
    if not headlines:
        errors.append('decision-summary needs an element with class "verdict-headline"')
    elif text_of(headlines[0]) != verdict.get("outcome_label"):
        errors.append(
            f'verdict headline "{text_of(headlines[0])}" does not match '
            f'decisions.plan_verdict.outcome_label "{verdict.get("outcome_label")}"'
        )
    for node in walk(ctx.root):
        if node.rendered and any(c.startswith("badge-verdict") for c in node.classes()):
            errors.append("verdict must not use a badge-verdict-* pill; use the verdict-headline text")
            break
    meta = [n for n in find_all(summary) if "verdict-meta" in n.classes()]
    expected_path = PATH_LABELS.get(ctx.decisions().get("path"), "")
    expected_mode = MODE_LABELS.get(ctx.path_mode, "")
    if not meta:
        errors.append('decision-summary needs an element with class "verdict-meta"')
    else:
        meta_text = text_of(meta[0])
        if f"Migration path: {expected_path}" not in meta_text or f"Mode: {expected_mode}" not in meta_text:
            errors.append(
                f'verdict-meta must read "Migration path: {expected_path}" and "Mode: {expected_mode}"'
            )
    h3s = {text_of(h) for h in find_all(summary, "h3")}
    for heading in (CONDITIONS_H3, FLIP_H3):
        if heading not in h3s:
            errors.append(f'decision-summary needs an <h3>{heading}</h3> heading')
    items = _list_items(summary)
    plan_cond, cost_cond, plan_flip, cost_flip = _plan_lists(ctx)
    for label, entries in (
        ("plan condition", plan_cond),
        ("Aurora option condition", cost_cond),
        ("plan would-change item", plan_flip),
        ("Aurora option would-change item", cost_flip),
    ):
        for entry in entries:
            if not _contains_item(items, entry):
                errors.append(f'decision-summary does not list the {label}: "{entry}"')
    outcome = verdict.get("outcome")
    if outcome == "go":
        for reason in _go_blockers(ctx):
            errors.append(f'verdict "go" is not allowed: {reason}')
    pricing = ctx.cost.get("pricing_source") if isinstance(ctx.cost.get("pricing_source"), dict) else {}
    source = ctx.cost.get("source") if isinstance(ctx.cost.get("source"), dict) else {}
    if pricing.get("status") == "estimate" and source.get("current_monthly") is None and outcome != "defer_for_evidence":
        errors.append(
            'pricing is an estimate and the current Supabase cost is unknown, so the verdict must be "defer_for_evidence"'
        )
    if outcome == "go" and (plan_cond or cost_cond):
        errors.append('verdict "go" means no conditions, but conditions are recorded')
    if outcome == "conditional_go" and not (plan_cond or cost_cond):
        errors.append('verdict "conditional_go" needs at least one condition')
    return errors


# --------------------------------------------------------------------------
# Cost anchors and figures
# --------------------------------------------------------------------------


def _options(ctx: Context) -> list[dict]:
    options = ctx.cost.get("options")
    return [o for o in options if isinstance(o, dict)] if isinstance(options, list) else []


def _expected_anchors(ctx: Context) -> dict[str, float | int | None]:
    """Every anchor key the cost file can back, with its JSON value (None = must not be anchored)."""
    cost = ctx.cost
    expected: dict[str, float | int | None] = {}
    recommended = cost.get("recommended") if isinstance(cost.get("recommended"), dict) else {}
    source = cost.get("source") if isinstance(cost.get("source"), dict) else {}
    expected["aurora_monthly_recommended"] = recommended.get("monthly_total")
    expected["supabase_monthly_current"] = source.get("current_monthly")
    for option in _options(ctx):
        key = option.get("key")
        expected[f"option_monthly_{key}"] = option.get("monthly_total")
        expected[f"option_pct_{key}"] = option.get("vs_source_pct")
    components = cost.get("component_comparison")
    for comp in components if isinstance(components, list) else []:
        if isinstance(comp, dict):
            key = comp.get("key")
            expected[f"component_{key}_aurora"] = comp.get("aurora_monthly")
            expected[f"component_{key}_source"] = comp.get("source_monthly")
    replacements = cost.get("replacement_services")
    for item in replacements if isinstance(replacements, list) else []:
        if isinstance(item, dict):
            expected[f"replacement_{item.get('feature')}"] = item.get("monthly")
    return expected


def _anchors(node: Node) -> list[tuple[str, str]]:
    return [
        (n.attrs["data-cost-key"].strip().lower(), text_of(n))
        for n in find_all(node)
        if "data-cost-key" in n.attrs
    ]


def check_cost_anchors(ctx: Context) -> list[str]:
    """Check 5: anchors exist where required and every rendered figure equals the JSON."""
    errors: list[str] = []
    expected = _expected_anchors(ctx)
    for key, text in _anchors(ctx.body):
        if key not in expected:
            errors.append(f'unknown data-cost-key "{key}"')
            continue
        value = expected[key]
        if value is None:
            errors.append(f'data-cost-key "{key}" is rendered but the cost file has no figure for it')
            continue
        if key.startswith("option_pct_"):
            match = PCT_RE.search(text)
            if not match:
                errors.append(f'data-cost-key "{key}" renders no percentage (expected {value}%)')
            elif round_half_up(float(match.group(1).replace("\u2212", "-"))) != round_half_up(float(value)):
                errors.append(
                    f'cost figure mismatch: "{key}" renders {match.group(1)}% but the cost file has {value}%'
                )
            continue
        rendered = money_tokens(text)
        want = canonical_money(value)
        if not rendered:
            errors.append(f'data-cost-key "{key}" renders no dollar amount (expected ${want})')
        elif rendered[0] != want:
            errors.append(
                f'cost figure mismatch: "{key}" renders ${rendered[0]} but the cost file has ${want}'
            )

    costs = ctx.section("exec-costs")
    if costs is None:
        return errors
    in_costs = {key for key, _ in _anchors(costs)}
    required = ["aurora_monthly_recommended"]
    source = ctx.cost.get("source") if isinstance(ctx.cost.get("source"), dict) else {}
    if source.get("current_monthly") is not None:
        required.append("supabase_monthly_current")
    for option in _options(ctx):
        if option.get("applicable") is True and option.get("monthly_total") is not None:
            required.append(f"option_monthly_{option.get('key')}")
    for key in required:
        if key not in in_costs:
            errors.append(f'missing data-cost-key="{key}" anchor inside <section id="exec-costs">')
    if source.get("current_monthly") is None:
        if "supabase_monthly_current" in {k for k, _ in _anchors(ctx.body)}:
            errors.append("current Supabase cost is unknown, so supabase_monthly_current must not be rendered")
        if "unknown" not in fold(text_of(costs)):
            errors.append('current Supabase cost is null, so exec-costs must say the cost is "unknown"')
    errors.extend(_check_cost_rows(ctx, costs))
    return errors


def _row_cells(tr: Node) -> list[Node]:
    return [c for c in tr.children if isinstance(c, Node) and c.tag in ("th", "td") and c.rendered]


def _check_cost_rows(ctx: Context, costs: Node) -> list[str]:
    """Unanchored figures in the option and component rows must still match the JSON."""
    errors: list[str] = []
    rows: dict[str, Node] = {}
    for tr in find_all(costs, "tr"):
        cells = _row_cells(tr)
        if cells:
            rows.setdefault(text_of(cells[0]), tr)
    for option in _options(ctx):
        tr = rows.get(str(option.get("label")))
        if tr is None:
            continue
        notes_cells = _row_cells(tr)
        if option.get("pricing_basis") == "approximate" and not (
            notes_cells and text_of(notes_cells[-1]).strip().startswith("Approximate.")
        ):
            errors.append(
                f'option row "{option.get("label")}" is approximate, so its Notes cell must start with "Approximate." '
                "(case-sensitive)"
            )
        if option.get("applicable") is not True:
            continue
        amounts = set(money_tokens(text_of(tr)))
        for field in ("monthly_compute", "monthly_non_compute", "monthly_total"):
            value = option.get(field)
            if is_number(value) and canonical_money(value) not in amounts:
                errors.append(
                    f'option row "{option.get("label")}" does not show {field} ${canonical_money(value)}'
                )
    components = ctx.cost.get("component_comparison")
    for comp in components if isinstance(components, list) else []:
        if not isinstance(comp, dict):
            continue
        tr = rows.get(str(comp.get("label")))
        if tr is None:
            continue
        amounts = set(money_tokens(text_of(tr)))
        for field in ("source_monthly", "aurora_monthly"):
            value = comp.get(field)
            if is_number(value) and canonical_money(value) not in amounts:
                errors.append(
                    f'component row "{comp.get("label")}" does not show {field} ${canonical_money(value)}'
                )
    return errors


def check_no_unsourced_dollars(ctx: Context) -> list[str]:
    """Check 6: every $ amount in the HTML and the Markdown exists in the cost file."""
    allowed = money_leaves(ctx.cost)
    errors: list[str] = []
    html_text = rendered_text(ctx.body)[0]
    for label, raw in (("HTML", html_text), ("Markdown", ctx.md)):
        text = fold_unicode(raw)
        bad: list[str] = []
        scaled: list[str] = []
        for match in MONEY_RE.finditer(text):
            token = match.group(0).strip()
            if match.group("scale"):
                if token not in scaled:
                    scaled.append(token)
                continue
            try:
                canon = canonical_money(float(match.group(1).replace(",", "")))
            except ValueError:
                continue
            if canon not in allowed and token not in bad:
                bad.append(token)
        for token in bad:
            errors.append(f'{label} shows "{token}", which is not a figure in the cost estimate')
        for token in scaled:
            errors.append(
                f'{label} shows "{token}", a scaled dollar amount; write the full figure from the cost estimate'
            )
        for match in WORD_DOLLARS_RE.finditer(text):
            errors.append(
                f'{label} gives an amount as "{match.group(0)}"; amounts must be written as $N dollars '
                "taken from the cost estimate"
            )
            break
        for match in OTHER_CURRENCY_RE.finditer(text):
            errors.append(f'{label} uses an unsupported currency format "{match.group(0)}"; use $N')
            break
    return errors


def _string_leaves(data: object) -> list[str]:
    """Every string value in a JSON document (iterative, document order not guaranteed)."""
    found: list[str] = []
    stack = [data]
    while stack:
        obj = stack.pop()
        if isinstance(obj, str):
            found.append(obj)
        elif isinstance(obj, dict):
            stack.extend(obj.values())
        elif isinstance(obj, list):
            stack.extend(obj)
    return found


def _percent_allow_list(ctx: Context) -> set[Decimal]:
    """Magnitudes a percentage in the summary or the cost section may show (D-F)."""
    allowed: set[Decimal] = set()
    recommended = ctx.cost.get("recommended") if isinstance(ctx.cost.get("recommended"), dict) else {}
    for value in [o.get("vs_source_pct") for o in _options(ctx)] + [recommended.get("vs_source_pct")]:
        if is_number(value):
            allowed.add(abs(round_half_up(value)))
            allowed.add(abs(Decimal(str(value))))
    for text in _string_leaves(ctx.cost) + _string_leaves(ctx.verdict()):
        for match in PCT_RE.finditer(fold_unicode(text)):
            allowed.add(abs(Decimal(match.group(1).replace("\u2212", "-"))))
    return allowed


def check_percentages(ctx: Context) -> list[str]:
    """Check 6b: a percentage in the summary or cost section comes from the cost file."""
    errors: list[str] = []
    allowed = _percent_allow_list(ctx)
    for sid in ("decision-summary", "exec-costs"):
        seen: set[str] = set()
        for match in PCT_RE.finditer(fold_unicode(ctx.section_text(sid))):
            magnitude = abs(Decimal(match.group(1).replace("\u2212", "-")))
            token = match.group(0).replace(" ", "")
            if magnitude not in allowed and token not in seen:
                seen.add(token)
                errors.append(
                    f'section "{sid}" shows a percentage "{token}" that is not in the cost estimate or the verdict'
                )
    return errors


def check_labels(ctx: Context) -> list[str]:
    """Check 7: estimate labels, pricing source line, option labels, narrative."""
    errors: list[str] = []
    for sid in SECTION_ORDER:
        text = ctx.section_text(sid)
        if MONEY_RE.search(fold_unicode(text)) and "estimated monthly" not in text.casefold():
            errors.append(f'section "{sid}" shows a dollar figure but never says "estimated monthly"')
    costs = ctx.section("exec-costs")
    if costs is None:
        return errors
    text = text_of(costs)
    pricing = ctx.cost.get("pricing_source") if isinstance(ctx.cost.get("pricing_source"), dict) else {}
    label = PRICING_METHOD_LABELS.get(pricing.get("method"), "")
    expected = f"Pricing source: {label}, {pricing.get('status')}, as of {pricing.get('as_of')}"
    if not label or expected not in text:
        errors.append(f'exec-costs must contain the line "{expected}"')
    note = pricing.get("note")
    if _approximate_options(ctx) and isinstance(note, str) and note.strip() and fold(note) not in fold(text):
        errors.append(
            'exec-costs must show pricing_source.note under the "Pricing source:" line; '
            "it names the approximate options"
        )
    if fold(ROUNDING_NOTE) not in fold(text):
        errors.append(f'exec-costs must contain the sentence "{ROUNDING_NOTE}"')
    for option in _options(ctx):
        if str(option.get("label")) not in text:
            errors.append(f'exec-costs does not show the option "{option.get("label")}"')
    recommended = ctx.cost.get("recommended") if isinstance(ctx.cost.get("recommended"), dict) else {}
    rationale = recommended.get("rationale")
    if isinstance(rationale, str) and rationale.strip() and fold(rationale) not in fold(text):
        errors.append("exec-costs does not show the recommendation rationale")
    interpretation = ctx.cost.get("interpretation") if isinstance(ctx.cost.get("interpretation"), dict) else {}
    if interpretation.get("aurora_costs_more") is True:
        items = _list_items(costs)
        for driver in interpretation.get("drivers", []):
            if isinstance(driver, str) and not _contains_item(items, driver):
                errors.append(f'exec-costs does not list the cost driver: "{driver}"')
    if ctx.cost.get("scope") == "database_plus_replacement_services":
        for item in ctx.cost.get("replacement_services", []):
            if isinstance(item, dict) and str(item.get("aws_service")) not in text:
                errors.append(f'exec-costs does not show the replacement service "{item.get("aws_service")}"')
    return errors


def check_currency(ctx: Context) -> list[str]:
    """Check 8: no cents on monthly-scale figures unless a per-unit rate follows."""
    errors: list[str] = []
    text, boundaries = rendered_text(ctx.body)
    seen: set[str] = set()
    for match in CENTS_RE.finditer(text):
        if int(match.group(1).replace(",", "")) < CENTS_MEANINGFUL_BELOW:
            continue
        cutoff = match.end() + 25
        for boundary in boundaries:
            if boundary >= match.end():
                cutoff = min(cutoff, boundary)
                break
        if RATE_SUFFIX_RE.match(text[match.end():cutoff]):
            continue
        token = match.group(0)
        if token not in seen:
            seen.add(token)
            errors.append(
                f'currency formatting: "{token}" shows cents on a monthly-scale figure; '
                "round to a whole dollar (cents only for sub-dollar amounts or per-unit rates)"
            )
    return errors


APPROX_RE = re.compile(r"\bapproximate\b", re.I)


def _approximate_options(ctx: Context) -> list[dict]:
    return [o for o in _options(ctx) if o.get("pricing_basis") == "approximate"]


def check_current_cost_source(ctx: Context) -> list[str]:
    """Check 9b: the plan states where the Supabase figure came from, and what a $0 baseline means."""
    errors: list[str] = []
    costs = ctx.section("exec-costs")
    source = ctx.cost.get("source") if isinstance(ctx.cost.get("source"), dict) else {}
    md_plain = fold(_strip_md(_md_unescape(ctx.md)))
    html_plain = fold(text_of(costs)) if costs is not None else ""
    required: list[tuple[str, str]] = []
    figure_source = source.get("current_monthly_source")
    if figure_source in CURRENT_COST_SOURCE_LINES:
        required.append(("source line", CURRENT_COST_SOURCE_LINES[figure_source]))
    current = source.get("current_monthly")
    if is_number(current) and current == 0:
        required.append(("zero-baseline sentence", ZERO_BASELINE_SENTENCE))
        if is_free_plan(source.get("plan")):
            auto_pause = (ctx.cost.get("target") or {}).get("auto_pause") is True
            required.append(("Free-plan change sentence", FREE_PLAN_CHANGE_SENTENCES["auto_pause" if auto_pause else "always_on"]))
    for label, sentence in required:
        if costs is not None and fold(sentence) not in html_plain:
            errors.append(f'exec-costs must contain the {label}: "{sentence}"')
        if fold(_strip_md(sentence)) not in md_plain:
            errors.append(f'migration-plan.md must contain the {label}: "{sentence}"')
    return errors


def check_cost_consistency(ctx: Context) -> list[str]:
    """Check 9: the cost file agrees with itself."""
    cost = ctx.cost
    errors: list[str] = []
    options_raw = cost.get("options")
    if not isinstance(options_raw, list):
        return ["cost-estimate.json: options must be a list"]
    keys = [o.get("key") if isinstance(o, dict) else None for o in options_raw]
    if len(options_raw) != 6 or len(set(keys)) != 6 or set(keys) != set(OPTION_KEYS):
        errors.append("cost-estimate.json: options must list the six option keys exactly once")
    elif keys != OPTION_KEYS:
        errors.append("cost-estimate.json: options must be in the documented order")
    pricing_status = (cost.get("pricing_source") or {}).get("status") if isinstance(cost.get("pricing_source"), dict) else None
    for option in _options(ctx):
        label = option.get("key")
        basis = option.get("pricing_basis")
        if basis not in PRICING_BASES:
            errors.append(f'cost-estimate.json: option {label} needs pricing_basis "live" or "approximate"')
        else:
            if label in ALWAYS_APPROXIMATE_OPTIONS and basis != "approximate":
                errors.append(
                    f"cost-estimate.json: option {label} must be pricing_basis approximate "
                    "(Database Savings Plan rates are not in the Price List API)"
                )
            if pricing_status == "estimate" and basis != "approximate":
                errors.append(
                    f"cost-estimate.json: option {label} is pricing_basis live but pricing_source.status is estimate; "
                    "every option must be approximate"
                )
        if option.get("applicable") is True:
            comp, non_comp, total = (option.get(k) for k in ("monthly_compute", "monthly_non_compute", "monthly_total"))
            if not all(is_number(v) for v in (comp, non_comp, total)):
                errors.append(f"cost-estimate.json: applicable option {label} needs numeric compute, non-compute and total")
            elif abs((comp + non_comp) - total) > 1:
                errors.append(f"cost-estimate.json: option {label} total is not compute plus non-compute")
        elif option.get("monthly_total") is not None:
            errors.append(f"cost-estimate.json: option {label} is not applicable but has a total")
    recommended = cost.get("recommended") if isinstance(cost.get("recommended"), dict) else {}
    keyed = next((o for o in _options(ctx) if o.get("key") == recommended.get("option_key")), None)
    if keyed is None:
        errors.append("cost-estimate.json: recommended.option_key does not match an option")
    elif recommended.get("monthly_total") != keyed.get("monthly_total"):
        errors.append("cost-estimate.json: recommended.monthly_total differs from the keyed option total")
    source = cost.get("source") if isinstance(cost.get("source"), dict) else {}
    current = source.get("current_monthly")
    status = source.get("current_monthly_status")
    if (status == "unknown") != (current is None):
        errors.append("cost-estimate.json: current_monthly_status is unknown if and only if current_monthly is null")
    figure_source = source.get("current_monthly_source")
    if figure_source in CURRENT_MONTHLY_SOURCES:
        if (figure_source == "unknown") != (current is None):
            errors.append("cost-estimate.json: current_monthly_source is unknown if and only if current_monthly is null")
        if figure_source != "unknown" and status != "provided":
            errors.append("cost-estimate.json: current_monthly_source mcp or user_stated needs current_monthly_status provided")
    if is_number(current) and current == 0:
        if any(o.get("vs_source_pct") is not None for o in _options(ctx)) or recommended.get("vs_source_pct") is not None:
            errors.append("cost-estimate.json: vs_source_pct must be null when current_monthly is 0 (a percentage of zero is undefined)")
        total = recommended.get("monthly_total")
        if is_number(total) and total > 0 and (cost.get("interpretation") or {}).get("aurora_costs_more") is not True:
            errors.append("cost-estimate.json: current_monthly is 0 and the recommended option costs money, so aurora_costs_more must be true")
    if current is None:
        if any(o.get("vs_source_pct") is not None for o in _options(ctx)) or recommended.get("vs_source_pct") is not None:
            errors.append("cost-estimate.json: vs_source_pct must be null when current_monthly is null")
    interpretation = cost.get("interpretation") if isinstance(cost.get("interpretation"), dict) else {}
    if interpretation.get("aurora_costs_more") is True and not interpretation.get("drivers"):
        errors.append("cost-estimate.json: aurora_costs_more is true but drivers is empty")
    if _approximate_options(ctx):
        note = (cost.get("pricing_source") or {}).get("note") if isinstance(cost.get("pricing_source"), dict) else None
        if not (isinstance(note, str) and APPROX_RE.search(note)):
            errors.append(
                "cost-estimate.json: pricing_source.note must say that some options are approximate "
                "when any option has pricing_basis approximate"
            )
    return errors


# --------------------------------------------------------------------------
# Tables
# --------------------------------------------------------------------------


def parse_table(table: Node) -> dict:
    """Headers, body rows (as cell texts), and the caption of one table."""
    caption = ""
    headers: list[str] = []
    rows: list[list[str]] = []
    for child in find_all(table):
        if child.tag == "caption" and not caption:
            caption = text_of(child)
    for tr in find_all(table, "tr"):
        in_head = False
        parent = tr.parent
        while parent is not None and parent is not table:
            if parent.tag == "thead":
                in_head = True
            parent = parent.parent
        cells = [text_of(c) for c in _row_cells(tr)]
        if in_head and not headers:
            headers = cells
        elif not in_head:
            rows.append(cells)
    return {"caption": caption, "headers": headers, "rows": rows}


def tables_with_headers(section: Node, headers: list[str]) -> list[dict]:
    return [t for t in (parse_table(n) for n in find_all(section, "table")) if t["headers"] == headers]


def _md_table_rows(md: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for line in md.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", stripped.strip("|"))]
        if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
            continue
        rows.append([_strip_md(c).replace("\\|", "|") for c in cells])
    return rows


def _strip_md(text: str) -> str:
    return norm(re.sub(r"[`*]|(?<!\w)_|_(?!\w)", "", text))


def check_tables(ctx: Context) -> list[str]:
    """Check 10: the fixed tables have the fixed rows."""
    errors: list[str] = []

    strategy = ctx.section("migration-strategy")
    if strategy is not None:
        found = tables_with_headers(strategy, ["Decision", "Choice", "Justification"])
        md_rows = _md_table_rows(ctx.decision_md)
        md_rows = [r for r in md_rows if r and r[0] != "Decision"]
        if [r[0] for r in md_rows] != DECISION_NAMES:
            errors.append("decision-summary.md must hold the ten decisions in the canonical order")
        if len(found) != 1:
            errors.append('migration-strategy needs one decision table with headers "Decision, Choice, Justification"')
        else:
            rows = found[0]["rows"]
            if len(rows) != 10:
                errors.append(f"decision table must have exactly 10 rows, found {len(rows)}")
            elif [r[0] for r in rows] != DECISION_NAMES:
                errors.append("decision table rows must be in the canonical order: " + ", ".join(DECISION_NAMES))
            else:
                by_name = {r[0]: r for r in md_rows if len(r) >= 3}
                for row in rows:
                    ref = by_name.get(row[0])
                    if ref is None:
                        continue
                    if norm(row[1]) != ref[1] or norm(row[2]) != ref[2]:
                        errors.append(f'decision "{row[0]}" differs from decision-summary.md')

    inventory_section = ctx.section("source-inventory")
    if inventory_section is not None:
        found = tables_with_headers(inventory_section, ["ID", "What", "Result"])
        if len(found) != 1:
            errors.append('source-inventory needs one table with headers "ID, What, Result"')
        else:
            rows = found[0]["rows"]
            if [r[0] for r in rows] != SOURCE_INVENTORY_IDS:
                errors.append("source-inventory table must list D1 to D14 in order")
            unavailable = ctx.inventory.get("unavailable")
            for item in unavailable if isinstance(unavailable, list) else []:
                if not isinstance(item, dict):
                    continue
                row = next((r for r in rows if r and r[0] == item.get("id")), None)
                if row is None or len(row) < 3 or "not collected" not in row[2].casefold():
                    errors.append(f'source-inventory row {item.get("id")} must read "not collected: <reason>"')
                elif isinstance(item.get("reason"), str) and fold(item["reason"]) not in fold(row[2]):
                    errors.append(f'source-inventory row {item.get("id")} does not give the reason from the inventory')

    features = ctx.section("feature-audit")
    if features is not None:
        found = tables_with_headers(features, ["Feature", "Detected", "Your intent", "AWS replacement", "Status"])
        if len(found) != 1:
            errors.append('feature-audit needs one table with headers "Feature, Detected, Your intent, AWS replacement, Status"')
        else:
            rows = found[0]["rows"]
            if [r[0] for r in rows] != FEATURE_ROWS:
                errors.append("feature-audit rows must be: " + ", ".join(FEATURE_ROWS))
            else:
                inv_features = ctx.inventory.get("features") if isinstance(ctx.inventory.get("features"), dict) else {}
                rls = ctx.inventory.get("rls") if isinstance(ctx.inventory.get("rls"), dict) else {}
                for row in rows:
                    key = FEATURE_INVENTORY_KEY.get(row[0])
                    if key is not None:
                        entry = inv_features.get(key)
                        detected = bool(entry.get("detected")) if isinstance(entry, dict) else False
                    else:
                        detected = bool(rls.get("policies")) or bool(rls.get("tables_with_rls"))
                    if row[0] == "Row-Level Security" and _rls_off_count(ctx) > 0 and row[4].casefold() != "decision needed":
                        errors.append('feature-audit "Row-Level Security" Status must be "Decision needed" while public tables have RLS disabled')
                    if row[0] == "Auth" and _auth_decision_needed(ctx) and row[4].casefold() != "decision needed":
                        errors.append(
                            'feature-audit "Auth" Status must be "Decision needed" while Q16 has no answer for Auth '
                            "and the app has no sign-in calls"
                        )
                    if row[1] != ("Yes" if detected else "No"):
                        errors.append(f'feature-audit "{row[0]}" Detected must be {"Yes" if detected else "No"}')
                    elif not detected and row[2].casefold() != "n/a":
                        errors.append(f'feature-audit "{row[0]}" is not detected, so Your intent must be "n/a"')

    risks = ctx.section("exec-risks")
    if risks is not None:
        found = tables_with_headers(risks, RISK_HEADERS)
        if len(found) != 1:
            errors.append('exec-risks needs one table with headers "Risk, Impact, Likelihood, Mitigation"')
        else:
            minimum = MIN_RISK_ROWS.get(ctx.path_mode, 3)
            rows = found[0]["rows"]
            if len(rows) < minimum:
                errors.append(f"exec-risks needs at least {minimum} rows for the {MODE_LABELS.get(ctx.path_mode)}, found {len(rows)}")
            maximum = MAX_RISK_ROWS.get(ctx.path_mode)
            if maximum is not None and len(rows) > maximum:
                errors.append(
                    f"exec-risks has {len(rows)} rows; the {MODE_LABELS.get(ctx.path_mode)} allows at most {maximum}. "
                    "Keep security exposure first, then data-triggered rows, then the generic rows"
                )
            risk_text = fold(text_of(risks))
            if _rls_off_count(ctx) > 0 and RLS_OFF_PHRASE not in risk_text:
                errors.append(
                    f"exec-risks must carry a row that mentions row-level security: {_rls_off_count(ctx)} public "
                    "table(s) have RLS disabled (rls.public_tables_without_rls)"
                )
            # Only the first step of the documented priority order (security exposure, then data-triggered
            # rows, then generic rows) is enforced, and only on the Fast Path where the row cap makes the
            # order matter. The order of data-triggered and generic rows is a judgement call (one row per
            # trigger type, generic rows in the order of the assess guide), so checking it would flag valid
            # plans.
            if (
                ctx.path_mode in RLS_FIRST_MODES
                and _rls_off_count(ctx) > 0
                and RLS_OFF_PHRASE in risk_text
                and rows
                and RLS_OFF_PHRASE not in fold(" ".join(rows[0]))
            ):
                errors.append(
                    "exec-risks must list the row-level security row first on the "
                    f"{MODE_LABELS.get(ctx.path_mode)}: security exposure comes before data-triggered and generic rows"
                )
            for item in ctx.inventory.get("tables_without_pk", []) if isinstance(ctx.inventory.get("tables_without_pk"), list) else []:
                if isinstance(item, dict) and str(item.get("table", "")).casefold() not in risk_text:
                    errors.append(f'exec-risks must name the table without a primary key: {item.get("table")}')
            for ext in ctx.inventory.get("extensions", []) if isinstance(ctx.inventory.get("extensions"), list) else []:
                if isinstance(ext, dict) and ext.get("aurora") not in (None, "compatible") and ext.get("used") is not False:
                    if str(ext.get("name", "")).casefold() not in risk_text:
                        errors.append(f'exec-risks must name the extension that is not clearly compatible: {ext.get("name")}')
    return errors


# --------------------------------------------------------------------------
# Content rules
# --------------------------------------------------------------------------


def _split_at(text: str, boundaries: list[int]) -> list[str]:
    """Cut rendered text at block-element boundaries (a list item is not part of its neighbour)."""
    cuts = sorted({0, len(text), *[b for b in boundaries if 0 <= b <= len(text)]})
    return [text[a:b] for a, b in zip(cuts, cuts[1:]) if text[a:b].strip()]


def _claim_sentences(text: str, soft_wrap: bool) -> list[str]:
    """Sentences, table cells and clauses. A soft-wrapped line continues its sentence."""
    text = fold_unicode(text).replace("\u2019", "'")
    if soft_wrap:
        text = re.sub(r"\n(?=[ \t]*(?:\n|[-*+] |\d+[.)] |#{1,6}\s|\||>))", "\x00", text)
        text = text.replace("\n", " ")
    else:
        text = text.replace("\n", "\x00")
    return [p for p in re.split(r"\x00|(?<=[.!?])\s+|[|;]", text) if p.strip()]


def find_ipv6_claim(text: str, soft_wrap: bool = True) -> bool:
    """True when one sentence names both terms and also carries a limit or a negation.

    The phrase for an IPv6 source ("only" form) describes the Supabase side, so it
    is removed first. A negation counts only after the earlier of the two terms.
    The legacy pattern stays as an extra net for wording that spans a line break.
    """
    for sentence in _claim_sentences(text, soft_wrap):
        sentence = IPV6_ONLY_RE.sub(" ", sentence)
        aurora, ipv6 = AURORA_WORD_RE.search(sentence), IPV6_WORD_RE.search(sentence)
        if not (aurora and ipv6):
            continue
        first = min(aurora.start(), ipv6.start())
        if (
            IPV6_NEGATION_RE.search(sentence, first)
            or IPV6_LIMITATION_RE.search(sentence)
            or IPV6_NO_OUTBOUND_RE.search(sentence)
        ):
            return True
    return BANNED_IPV6_RE.search(text) is not None


def check_content(ctx: Context) -> list[str]:
    """Check 11: wording and vocabulary rules."""
    errors: list[str] = []
    network = fold(ctx.section_text("network-plan"))
    if ctx.section("network-plan") is not None:
        for needle in ("decision 0", "consent", "preliminary"):
            if needle not in network:
                errors.append(f'network-plan must mention "{needle}" (the network assessment is preliminary)')
    page_text, boundaries = rendered_text(ctx.body)
    pieces = _split_at(page_text, boundaries)
    claim_sources = (
        ("report", pieces),
        ("Markdown twin", [ctx.md]),
        ("decision summary", [ctx.decision_md]),
    )
    for label, sources in claim_sources:
        if any(find_ipv6_claim(piece) for piece in sources):
            errors.append(
                f"{label} makes a claim about Aurora and outbound IPv6; point to the "
                "IPv6 and Dual-Stack section of prerequisites-and-connectivity.md instead"
            )
    for label, text in (("report", page_text), ("Markdown twin", ctx.md)):
        if LABOUR_RE.search(text):
            errors.append(f"{label} contains a human-labour estimate; the plan carries no labour cost")
        if SLASH_DATE_RE.search(text):
            errors.append(f"{label} uses a slash date; use ISO dates (YYYY-MM-DD)")
    if _auth_decision_needed(ctx):
        if ctx.section("exec-assumptions") is not None and AUTH_DECISION_PHRASE not in fold(ctx.section_text("exec-assumptions")):
            errors.append(
                'exec-assumptions must carry the open item "Auth: decision needed, no sign-in in the app": '
                "Q16 has no answer for Auth and the app has no sign-in calls"
            )
        pending_text = fold(ctx.section_text("exec-risks") + " " + ctx.section_text("exec-assumptions"))
        if AUTH_PENDING_RE.search(pending_text):
            errors.append(
                "the plan must not list an Auth replacement as not started while Q16 has no answer for Auth "
                "and the app has no sign-in calls; the Auth decision is the open item"
            )
    connectivity = ctx.inventory.get("connectivity") if isinstance(ctx.inventory.get("connectivity"), dict) else {}
    if connectivity.get("ipv6_only") is True:
        both = fold(ctx.section_text("migration-strategy") + " " + ctx.section_text("network-plan"))
        if "dual-stack" not in both:
            errors.append("the source is IPv6-only, so migration-strategy or network-plan must point to the Dual-Stack guidance")
        decisions = ctx.prefs.get("decisions") if isinstance(ctx.prefs.get("decisions"), dict) else {}
        names_route = re.search(r"dms[^.]{0,40}dual-stack|dual-stack[^.]{0,40}dms|ipv4 add-on (?:path|route)", both) is not None
        route = decisions.get("network_route")
        if route is not None and route not in NETWORK_ROUTE_VALUES:
            errors.append("preferences.json: decisions.network_route must be one of " + ", ".join(NETWORK_ROUTE_VALUES))
        if decisions.get("path") == "online-dms" and route in (None, "undecided", "public_dual_stack"):
            needed = PUBLIC_DMS_INSTANCE_SENTENCE if route == "public_dual_stack" else PUBLIC_DMS_INSTANCE_OFFER_SENTENCE
            if fold(needed) not in fold(ctx.section_text("network-plan")):
                errors.append(
                    "the source is IPv6-only and the path is online DMS, so network-plan must say that the DMS "
                    "replication instance will have a public address on Route A and that the user is asked before it "
                    "is created: " + needed
                )
        if decisions.get("path") in NATIVE_REPLICATION_PATHS and not names_route:
            errors.append(
                "the source is IPv6-only and the path uses native replication, so migration-strategy or network-plan "
                "must name the DMS dual-stack route or the IPv4 add-on route"
            )
    if ctx.section("cutover-plan") is not None and "CUTOVER GATE" not in ctx.section_text("cutover-plan"):
        errors.append('cutover-plan must state the "CUTOVER GATE"')
    phases = ctx.section("phases-and-gates")
    if phases is not None:
        lists = find_all(phases, "ol")
        items = [text_of(li) for ol in lists[:1] for li in find_all(ol, "li")]
        if len(lists) != 1 or len(items) != 4 or any(
            not item.startswith(name) for item, name in zip(items, PHASE_NAMES)
        ):
            errors.append("phases-and-gates needs one ordered list of 4 items: " + ", ".join(PHASE_NAMES))
    for sid in NO_DURATION_SECTIONS:
        if DURATION_RE.search(ctx.section_text(sid)):
            errors.append(f'section "{sid}" contains a duration (days, weeks or hours); the plan carries no schedule')
    for sid in NO_INTERNAL_VOCAB_SECTIONS:
        text = ctx.section_text(sid)
        if JSON_FILENAME_RE.search(text) or RESOURCE_ID_RE.search(text):
            errors.append(f'section "{sid}" exposes an artifact file name or a resource ID; name what the reader controls')
    approvals = ctx.section_text("plan-approvals")
    if ctx.section("plan-approvals") is not None and APPROVAL_EXPECTATION_NOTE not in approvals.casefold():
        errors.append('plan-approvals must state that "No AWS resource is created" before the plan is confirmed')
    return errors


def _h3_groups(section: Node) -> dict[str, list[Node]]:
    groups: dict[str, list[Node]] = {}
    current: str | None = None
    for node in find_all(section):
        if node.tag == "h3":
            current = text_of(node)
            groups[current] = []
        elif current is not None:
            groups[current].append(node)
    return groups


def _group_ids(group: list[Node]) -> set[str]:
    ids: set[str] = set()
    for table in (n for n in group if n.tag == "table"):
        for row in parse_table(table)["rows"]:
            if row:
                ids.add(row[0])
    return ids


def _rls_off_count(ctx: Context) -> int:
    rls = ctx.inventory.get("rls") if isinstance(ctx.inventory.get("rls"), dict) else {}
    count = rls.get("public_tables_without_rls")
    return count if isinstance(count, int) and not isinstance(count, bool) else 0


RLS_EXPOSURE_PHRASE = "public key"
RLS_AUTHORIZATION_WORDS = ("application", ("server-side", "server side"))


def _rls_open_item_errors(items: list[str]) -> list[str]:
    """RLS disabled on public tables needs two separate Open items (items are already folded):
    the source stays exposed to anyone holding the public key, and authorization moves into the application."""
    exposure = {i for i, item in enumerate(items) if RLS_EXPOSURE_PHRASE in item and RLS_OFF_PHRASE in item}
    authorization = {
        i for i, item in enumerate(items)
        if RLS_AUTHORIZATION_WORDS[0] in item and any(word in item for word in RLS_AUTHORIZATION_WORDS[1])
    }
    errors: list[str] = []
    if not exposure:
        errors.append(
            "exec-assumptions: public tables have RLS disabled, so Open items needs an item that mentions row-level security "
            "and says the source stays exposed to anyone holding the public key until it is secured or decommissioned"
        )
    if not authorization:
        errors.append(
            "exec-assumptions: public tables have RLS disabled, so Open items needs an item that says that after "
            "cutover authorization must be enforced in the application, server-side"
        )
    if exposure and authorization and not any(e != a for e in exposure for a in authorization):
        errors.append(
            "exec-assumptions: the public-key exposure and the application authorization must be two separate Open items"
        )
    return errors


def check_assumptions(ctx: Context) -> list[str]:
    """Check 12: every defaulted and deferred question is listed."""
    section = ctx.section("exec-assumptions")
    if section is None:
        return []
    errors: list[str] = []
    groups = _h3_groups(section)
    for heading in (ASSUMPTIONS_H3, DEFERRED_H3, OPEN_ITEMS_H3):
        if heading not in groups:
            errors.append(f"exec-assumptions needs an <h3>{heading}</h3> heading")
    meta = ctx.prefs.get("metadata") if isinstance(ctx.prefs.get("metadata"), dict) else {}
    entries = ctx.prefs.get("assumptions") if isinstance(ctx.prefs.get("assumptions"), list) else []
    defaulted = set(meta.get("questions_defaulted", []))
    deferred = set(meta.get("questions_deferred", []))
    for entry in entries:
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            (defaulted if entry.get("status") == "defaulted" else deferred if entry.get("status") == "deferred" else set()).add(entry["id"])
    shown_default = _group_ids(groups.get(ASSUMPTIONS_H3, []))
    shown_deferred = _group_ids(groups.get(DEFERRED_H3, []))
    for qid in sorted(defaulted - shown_default):
        errors.append(f"exec-assumptions: defaulted question {qid} is missing from the Assumptions table")
    for qid in sorted(deferred - shown_deferred):
        errors.append(f"exec-assumptions: deferred question {qid} is missing from the Deferred table")
    if OPEN_ITEMS_H3 in groups and not any(n.tag == "li" for n in groups[OPEN_ITEMS_H3]):
        errors.append("exec-assumptions: the Open items heading needs a list")
    if _rls_off_count(ctx) > 0 and OPEN_ITEMS_H3 in groups:
        items = [fold(text_of(n)) for n in groups[OPEN_ITEMS_H3] if n.tag == "li"]
        if not any(RLS_OFF_PHRASE in item for item in items):
            errors.append(
                "exec-assumptions: public tables have RLS disabled (rls.public_tables_without_rls), "
                "so Open items needs an item that mentions row-level security"
            )
        errors.extend(_rls_open_item_errors(items))
    objects = ctx.inventory.get("objects") if isinstance(ctx.inventory.get("objects"), dict) else {}
    if objects.get("dms_artifacts") and OPEN_ITEMS_H3 in groups:
        items = [fold(text_of(n)) for n in groups[OPEN_ITEMS_H3] if n.tag == "li"]
        if not any("awsdms" in item and "exclud" in item for item in items):
            errors.append(
                "exec-assumptions: source-inventory.json lists awsdms_ tables from an earlier DMS task, "
                "so Open items needs an item that names awsdms and says they are excluded from the copy"
            )
    return errors


TARGET_HEADERS = ["Setting", "Value"]
ENGINE_MINOR_NOTE = "confirmed at mobilize"


def _target_settings(ctx: Context) -> dict[str, str] | None:
    """The Target section's Setting/Value table as {setting: value}, or None when it is absent."""
    section = ctx.section("target-config")
    if section is None:
        return None
    found = tables_with_headers(section, TARGET_HEADERS)
    if len(found) != 1:
        return None
    return {row[0]: row[1] for row in found[0]["rows"] if len(row) >= 2}


def _target(ctx: Context) -> dict:
    prefs = getattr(ctx, "prefs", None)
    value = prefs.get("target") if isinstance(prefs, dict) else None
    return value if isinstance(value, dict) else {}


def check_target_config(ctx: Context) -> list[str]:
    """Check 12b: the Target table agrees with target.* in preferences.json."""
    settings = _target_settings(ctx)
    if settings is None:
        return []
    errors: list[str] = []
    cluster = _target(ctx).get("cluster")
    version = cluster.get("version") if isinstance(cluster, dict) else None
    if isinstance(version, str) and version.strip():
        version = version.strip()
        row = settings.get("Engine version")
        if row is None:
            errors.append('target-config needs an "Engine version" row')
        elif version not in row:
            errors.append(f'target-config "Engine version" must show the version {version} from preferences.json')
        elif "." not in version and ENGINE_MINOR_NOTE not in fold(row):
            errors.append(
                f'target-config "Engine version" shows only the major version {version}, '
                'so the row must say the minor is "confirmed at Mobilize"'
            )
    errors.extend(_account_errors(ctx, settings))
    errors.extend(_existing_resources_errors(ctx, settings))
    return errors


ACCOUNT_ENVIRONMENTS = ("test", "non_production", "production", "unknown")
ACCOUNT_ENV_LABELS = {
    "test": r"\btest\b",
    "non_production": r"\bnon-production\b",
    "production": r"(?<!non-)\bproduction\b",
    "unknown": r"\bunknown\b",
}
ACCOUNT_ROW = "AWS account"
ACCOUNT_ID_RE = re.compile(r"^\d{12}$")
ACKNOWLEDGEMENT_REQUIRED = ("production", "unknown")


def _account_errors(ctx: Context, settings: dict[str, str]) -> list[str]:
    """PF5 account answers: target.account has the right shape and the plan shows it."""
    target = _target(ctx)
    if "account" not in target:
        return []
    account = target["account"]
    if not isinstance(account, dict):
        return ["target.account must be an object with id, environment, shared, and optional acknowledged"]
    errors: list[str] = []
    account_id = account.get("id")
    environment = account.get("environment")
    shared = account.get("shared")
    acknowledged = account.get("acknowledged")
    if not (isinstance(account_id, str) and ACCOUNT_ID_RE.match(account_id)):
        errors.append("target.account.id must be a 12-digit account id")
    if environment not in ACCOUNT_ENVIRONMENTS:
        errors.append(f"target.account.environment must be one of: {', '.join(ACCOUNT_ENVIRONMENTS)}")
    if not isinstance(shared, bool):
        errors.append("target.account.shared must be true or false")
    if "acknowledged" in account and not isinstance(acknowledged, bool):
        errors.append("target.account.acknowledged must be true or false")
    if errors:
        return errors
    if environment in ACKNOWLEDGEMENT_REQUIRED and acknowledged is not True and ctx.mode == "confirmed":
        errors.append(
            f"target.account.environment is {environment}, so target.account.acknowledged must be true "
            "before the plan is confirmed"
        )
    row = settings.get(ACCOUNT_ROW)
    if row is None:
        errors.append(f'target-config needs an "{ACCOUNT_ROW}" row because target.account is recorded')
    else:
        row_text = fold(row)
        if account_id not in row:
            errors.append(f'target-config "{ACCOUNT_ROW}" must show the account id {account_id}')
        if not re.search(ACCOUNT_ENV_LABELS[environment], row_text):
            errors.append(f'target-config "{ACCOUNT_ROW}" must show the environment label for {environment}')
        wanted = "shared with other teams: yes" if shared else "shared with other teams: no"
        if wanted not in row_text:
            errors.append(f'target-config "{ACCOUNT_ROW}" must read "{wanted}"')
        if environment in ACKNOWLEDGEMENT_REQUIRED and acknowledged is True and "acknowledged by you" not in row_text:
            errors.append(f'target-config "{ACCOUNT_ROW}" must say "acknowledged by you"')
    if shared:
        plan_conditions = _plan_lists(ctx)[0]
        if not any("shared" in fold(c) for c in plan_conditions):
            errors.append(
                "decisions.plan_verdict.conditions needs a condition that contains the word \"shared\": "
                "target.account.shared is true"
            )
    return errors


EXISTING_RESOURCE_TYPES = ("cluster", "subnet_group", "dms_instance")
EXISTING_RESOURCES_ROW = "Existing resources found"
PRIOR_MIGRATION_PHRASE = "earlier migration"


def _non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _existing_resources_errors(ctx: Context, settings: dict[str, str]) -> list[str]:
    """PF7 results: target.existing_resources and target.prior_migration_evidence agree with the plan."""
    target = _target(ctx)
    errors: list[str] = []
    resources = target.get("existing_resources")
    evidence = target.get("prior_migration_evidence")
    ids: list[str] = []
    if "existing_resources" in target:
        if not isinstance(resources, list):
            errors.append("target.existing_resources must be a list")
            resources = None
        else:
            for index, item in enumerate(resources):
                if not isinstance(item, dict):
                    errors.append(f"target.existing_resources[{index}] must be an object with type, id, and note")
                    continue
                if item.get("type") not in EXISTING_RESOURCE_TYPES:
                    errors.append(
                        f"target.existing_resources[{index}].type must be one of: {', '.join(EXISTING_RESOURCE_TYPES)}"
                    )
                for key in ("id", "note"):
                    if not _non_empty_str(item.get(key)):
                        errors.append(f"target.existing_resources[{index}].{key} must be a non-empty string")
                if _non_empty_str(item.get("id")):
                    ids.append(item["id"].strip())
    if "prior_migration_evidence" in target and not isinstance(evidence, bool):
        errors.append("target.prior_migration_evidence must be true or false")
        evidence = None
    objects = ctx.inventory.get("objects") if isinstance(ctx.inventory.get("objects"), dict) else {}
    if evidence is False and objects.get("dms_artifacts"):
        errors.append(
            "target.prior_migration_evidence must be true: source-inventory.json lists awsdms_ tables "
            "(objects.dms_artifacts) from an earlier DMS task"
        )
    row = settings.get(EXISTING_RESOURCES_ROW)
    if isinstance(resources, list):
        if row is None:
            errors.append(f'target-config needs an "{EXISTING_RESOURCES_ROW}" row because target.existing_resources is recorded')
        else:
            row_text = fold(row)
            for resource_id in ids:
                if fold(resource_id) not in row_text:
                    errors.append(f'target-config "{EXISTING_RESOURCES_ROW}" must name the recorded resource {resource_id}')
            if not resources and "none found" not in row_text:
                errors.append(f'target-config "{EXISTING_RESOURCES_ROW}" must read "None found" when no resource was recorded')
    if evidence is True and row is not None and PRIOR_MIGRATION_PHRASE not in fold(row):
        errors.append(
            f'target-config "{EXISTING_RESOURCES_ROW}" must say the source or account points to an earlier migration '
            "because target.prior_migration_evidence is true"
        )
    if ids or evidence is True:
        section = ctx.section("exec-assumptions")
        groups = _h3_groups(section) if section is not None else {}
        if OPEN_ITEMS_H3 in groups:
            items = [fold(text_of(n)) for n in groups[OPEN_ITEMS_H3] if n.tag == "li"]
            if ids:
                if not any(all(fold(i) in item for i in ids) for item in items):
                    errors.append(
                        "exec-assumptions: Open items needs one item that names every recorded existing resource "
                        f"({', '.join(ids)}) and asks the user to decide between reusing and creating"
                    )
            elif not any(PRIOR_MIGRATION_PHRASE in item for item in items):
                errors.append(
                    "exec-assumptions: target.prior_migration_evidence is true, so Open items needs an item "
                    "that points to an earlier migration"
                )
    return errors


def check_source_region(ctx: Context) -> list[str]:
    """Check 12c: when the user gave the Supabase project region (Q2), the D10 row shows it."""
    project = ctx.inventory.get("project") if isinstance(ctx.inventory.get("project"), dict) else {}
    region = project.get("region")
    if not isinstance(region, str) or not region.strip() or region.strip().casefold() == "unknown":
        return []
    section = ctx.section("source-inventory")
    if section is None:
        return []
    found = tables_with_headers(section, ["ID", "What", "Result"])
    if len(found) != 1:
        return []
    row = next((r for r in found[0]["rows"] if r and r[0] == "D10"), None)
    if row is None or len(row) < 3 or "not collected" in row[2].casefold():
        return []
    if region.strip().casefold() not in row[2].casefold():
        return [f'source-inventory row D10 must show the project region "{region.strip()}" from source-inventory.json (project.region)']
    return []


AUTO_PAUSE_ASSUMPTION_ID = "Q17"
AUTO_PAUSE_NOTE_WORDS = ("automatic pause", "resume")
AUTO_PAUSE_RATE_KEYS = {"serverless_v2": "acu_hour", "serverless_v2_savings_plan": "acu_hour_savings_plan"}
AUTO_PAUSE_TOLERANCE = 1
HOURS_PER_MONTH_MAX = 744
PRODUCTION_ENVIRONMENT_RE = re.compile(r"(?<!non[-_ ])prod|critical")


def _plain_number(value: float) -> str:
    """160.0 -> "160", 0.5 -> "0.5": how a person writes the number in the Q17 row."""
    return str(int(value)) if float(value).is_integer() else repr(float(value))


def _auto_pause_rows(ctx: Context) -> dict[str, Node]:
    """Rows of the cost section by the text of their first cell."""
    costs = ctx.section("exec-costs")
    rows: dict[str, Node] = {}
    if costs is None:
        return rows
    for tr in find_all(costs, "tr"):
        cells = _row_cells(tr)
        if cells:
            rows.setdefault(text_of(cells[0]), tr)
    return rows


def _auto_pause_q17_value(ctx: Context) -> str | None:
    section = ctx.section("exec-assumptions")
    if section is None:
        return None
    for node in _h3_groups(section).get(ASSUMPTIONS_H3, []):
        if node.tag != "table":
            continue
        for row in parse_table(node)["rows"]:
            if len(row) >= 3 and row[0] == AUTO_PAUSE_ASSUMPTION_ID:
                return row[2]
    return None


def check_auto_pause(ctx: Context) -> list[str]:
    """Check 12d: a plan that prices automatic pause (target.auto_pause true) is internally consistent.

    Nothing is enforced when auto_pause is false or absent: the older figures do not follow one formula.
    """
    target = ctx.cost.get("target") if isinstance(ctx.cost.get("target"), dict) else {}
    if "auto_pause" not in target:
        return []
    flag = target.get("auto_pause")
    if not isinstance(flag, bool):
        return ["cost-estimate.json: target.auto_pause must be true or false"]
    if not flag:
        return []
    errors: list[str] = []
    if target.get("capacity_model") != "serverless_v2":
        errors.append('cost-estimate.json: target.auto_pause needs target.capacity_model "serverless_v2"')
    if not (is_number(target.get("acu_min")) and target["acu_min"] == 0):
        errors.append("cost-estimate.json: target.auto_pause needs target.acu_min 0 (automatic pause is a 0 ACU minimum)")
    cluster = _target(ctx).get("cluster")
    capacity = cluster.get("capacity") if isinstance(cluster, dict) else None
    pref_min = capacity.get("acu_min") if isinstance(capacity, dict) else None
    if is_number(pref_min) and pref_min != 0:
        errors.append("preferences.json: target.cluster.capacity.acu_min must be 0 when cost-estimate.json target.auto_pause is true")
    business = ctx.prefs.get("business") if isinstance(ctx.prefs.get("business"), dict) else {}
    environment = business.get("environment")
    if not isinstance(environment, str) or not environment.strip():
        errors.append("preferences.json: business.environment must name a non-production environment when target.auto_pause is true")
    elif PRODUCTION_ENVIRONMENT_RE.search(fold(environment)):
        errors.append(
            f'target.auto_pause is true but business.environment is "{environment.strip()}"; '
            "automatic pause is for development and staging databases only"
        )
    hours, acu = target.get("awake_hours_per_month"), target.get("awake_acu")
    numbers_ok = True
    for name, value in (("awake_hours_per_month", hours), ("awake_acu", acu)):
        if not is_number(value) or value < 0:
            errors.append(f"cost-estimate.json: target.{name} must be a number (zero or more) when target.auto_pause is true")
            numbers_ok = False
    if numbers_ok and hours > HOURS_PER_MONTH_MAX:
        errors.append(f"cost-estimate.json: target.awake_hours_per_month cannot exceed {HOURS_PER_MONTH_MAX} hours in a month")
        numbers_ok = False
    rates: dict[str, object] = {}
    for rate in ctx.cost.get("unit_rates") if isinstance(ctx.cost.get("unit_rates"), list) else []:
        if isinstance(rate, dict) and isinstance(rate.get("key"), str):
            rates[rate["key"]] = rate.get("rate")
    instances = 2 if target.get("reader_included") is True else 1
    rows = _auto_pause_rows(ctx)
    for option in _options(ctx):
        key = option.get("key")
        if key not in AUTO_PAUSE_RATE_KEYS:
            continue
        rate_key = AUTO_PAUSE_RATE_KEYS[key]
        rate = rates.get(rate_key)
        if not is_number(rate):
            errors.append(f"cost-estimate.json: target.auto_pause needs a numeric unit_rates entry with key {rate_key}")
            continue
        compute = option.get("monthly_compute")
        if option.get("applicable") is True and numbers_ok and is_number(compute):
            expected = hours * acu * rate * instances
            if abs(compute - expected) > AUTO_PAUSE_TOLERANCE:
                errors.append(
                    f"cost-estimate.json: option {key} monthly_compute {compute} must be within $1 of awake hours times "
                    f"awake ACU times {rate_key}{' times 2 instances' if instances == 2 else ''} = {round(expected, 2)}"
                )
    serverless = next((o for o in _options(ctx) if o.get("key") == "serverless_v2"), None)
    tr = rows.get(str(serverless.get("label"))) if serverless else None
    if tr is not None and serverless.get("applicable") is True:
        cells = _row_cells(tr)
        notes = fold(text_of(cells[-1])) if cells else ""
        if not all(word in notes for word in AUTO_PAUSE_NOTE_WORDS):
            errors.append(
                f'option row "{serverless.get("label")}" Notes must say that automatic pause means the first request '
                'after idle waits for a resume (it needs the words "automatic pause" and "resume")'
            )
    q17 = _auto_pause_q17_value(ctx)
    if q17 is None:
        errors.append(
            f"exec-assumptions: target.auto_pause is true, so the Assumptions table needs a {AUTO_PAUSE_ASSUMPTION_ID} row "
            "that shows the awake hours and the awake ACU"
        )
    elif numbers_ok:
        for name, value in (("awake hours", hours), ("awake ACU", acu)):
            if not re.search(rf"(?<![\d.]){re.escape(_plain_number(value))}(?![\d]|\.\d)", q17):
                errors.append(
                    f"exec-assumptions: the {AUTO_PAUSE_ASSUMPTION_ID} row must show the {name} ({_plain_number(value)}) in Value applied"
                )
    plan_cond, cost_cond, _, _ = _plan_lists(ctx)
    mentions = [fold(ctx.section_text("exec-risks"))] + [fold(c) for c in plan_cond + cost_cond]
    if not any("resume" in text for text in mentions):
        errors.append(
            "target.auto_pause is true, so a risk row or a condition must mention the resume wait "
            "(and the retry the application needs)"
        )
    return errors


# --------------------------------------------------------------------------
# Accessibility, self-containment, CSS, footer
# --------------------------------------------------------------------------


def check_accessibility(ctx: Context) -> list[str]:
    """Check 13: semantics a reader and a screen reader depend on, and no external resources."""
    errors: list[str] = []
    root = ctx.root
    html_nodes = find_all(root, "html")
    lang = html_nodes[0].attrs.get("lang", "") if html_nodes else ""
    if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", lang):
        errors.append("<html> must declare a valid lang attribute")
    titles = find_all(root, "title")
    if not titles or text_of(titles[0]) != REPORT_TITLE:
        errors.append(f'<title> must be "{REPORT_TITLE}"')
    h1s = find_all(ctx.body, "h1")
    if len(h1s) != 1:
        errors.append(f"the report must have exactly one <h1>, found {len(h1s)}")
    elif text_of(h1s[0]) != REPORT_TITLE:
        errors.append(f'the <h1> must read "{REPORT_TITLE}"')
    for index, table in enumerate(find_all(ctx.body, "table"), 1):
        if not find_all(table, "caption"):
            errors.append(f"table {index} needs a <caption>")
        for th in find_all(table, "th"):
            if th.attrs.get("scope") not in ("col", "row"):
                errors.append(f'table {index} header cells need scope="col" or scope="row"')
                break
    for index, figure in enumerate(find_all(ctx.body, "figure"), 1):
        if figure.attrs.get("role") != "img":
            errors.append(f'figure {index} needs role="img"')
        if not figure.attrs.get("aria-label", "").strip():
            errors.append(f"figure {index} needs an aria-label")
        if not find_all(figure, "figcaption"):
            errors.append(f"figure {index} needs a <figcaption>")
    previous = 0
    for heading in find_all(ctx.body):
        if re.fullmatch(r"h[1-6]", heading.tag):
            level = int(heading.tag[1])
            if previous == 0 and level != 1:
                errors.append("the first heading must be the <h1>")
            elif level > previous + 1 and previous != 0:
                errors.append(f'heading "{text_of(heading)}" skips from h{previous} to h{level}')
            previous = level
    if any(n.tag == "script" for n in walk(root)):
        errors.append("the report must not contain <script> (no JavaScript)")
    if any(n.tag == "link" for n in walk(root)):
        errors.append("the report must not contain <link> (no external stylesheets or icons)")
    return errors


def _css_text(root: Node) -> str:
    chunks: list[str] = []
    for node in walk(root):
        if node.tag == "style":
            chunks.extend(c for c in node.children if isinstance(c, str))
    return "\n".join(chunks)


# --------------------------------------------------------------------------
# HTML safety: what a reader's browser must never be asked to run or fetch
# --------------------------------------------------------------------------

FORBIDDEN_TAGS = ("iframe", "object", "embed", "applet", "form", "base", "frame", "frameset")
URL_ATTRS = ("href", "src", "action", "formaction", "poster", "data", "xlink:href", "background")
UNSAFE_SCHEMES = ("javascript", "vbscript", "data")
EXTERNAL_URL_RE = re.compile(r"^\s*(?:https?:)?//|://", re.I)
URL_CONTROL_RE = re.compile(r"[\x00-\x20\x7f-\x9f]+")
CSS_URL_RE = re.compile(r"url\(\s*[\"']?\s*([^\"')\s]*)", re.I)
CSS_MOTION_RE = re.compile(r"@keyframes|(?<![\w-])(?:animation|transition)(?:-[a-z-]+)?\s*:", re.I)


def _url_scheme(value: str) -> str:
    match = re.match(r"([a-z][a-z0-9+.-]*):", URL_CONTROL_RE.sub("", value).lower())
    return match.group(1) if match else ""


def _css_issues(css: str) -> list[str]:
    issues: list[str] = []
    loads = bool(re.search(r"@import|image-set\(", css, re.I))
    loads = loads or any(not m.group(1).startswith("#") for m in CSS_URL_RE.finditer(css))
    if loads:
        issues.append("inline CSS must not import or load external resources")
    if CSS_MOTION_RE.search(css):
        issues.append("inline CSS must not animate (no @keyframes, animation or transition)")
    for selector, _ in _css_rules(css):
        if not re.fullmatch(r"[@\w\s.#*:>+~,()\[\]=\"'^$|%-]+", selector):
            shown = " ".join(selector.split())[:60]
            issues.append(
                "inline CSS has a malformed rule (stray text or markup before a selector, "
                f'such as a Markdown fence or prose copied with the CSS): "{shown}"'
            )
            break
    for pattern, found in (
        (r"var\s*\(", "var()"),
        (r":root\b", ":root"),
        (r"(?<![\w-])--[A-Za-z0-9_-]+\s*:", "a --name: declaration"),
    ):
        if re.search(pattern, css, re.I):
            issues.append(
                "inline CSS must use literal colours: CSS custom properties and var() are "
                f"ignored by sandboxed previewers (found {found})"
            )
    return issues


def check_html_safety(ctx: Context) -> list[str]:
    """Check 13b: no handlers, scripts-by-URL, embedded documents, remote loads or sloppy markup."""
    errors: list[str] = []
    seen: set[str] = set()

    def report(message: str) -> None:
        if message not in seen:
            seen.add(message)
            errors.append(message)

    ids: dict[str, int] = {}
    css_chunks = [_css_text(ctx.root)]
    for node in walk(ctx.root):
        tag, attrs = node.tag, node.attrs
        if tag in FORBIDDEN_TAGS:
            report(f"<{tag}> is not allowed in the report")
        if tag == "meta" and "http-equiv" in attrs:
            report("<meta http-equiv> is not allowed in the report (no redirects or policies)")
        if tag == "img" and "alt" not in attrs:
            report("<img> needs an alt attribute (empty for a decorative image)")
        if "id" in attrs:
            ids[attrs["id"]] = ids.get(attrs["id"], 0) + 1
        if "style" in attrs:
            css_chunks.append(attrs["style"])
        if "srcdoc" in attrs:
            report(f"<{tag}> srcdoc embeds a document")
        for name, value in attrs.items():
            if name.startswith("on"):
                report(f'inline event handler "{name}" on <{tag}>; the report carries no script')
            if name in URL_ATTRS and _url_scheme(value) in UNSAFE_SCHEMES:
                report(f"<{tag}> {name} uses a {_url_scheme(value)}: URL")
            if name in URL_ATTRS and name != "href" or (name == "href" and tag != "a"):
                if EXTERNAL_URL_RE.search(value):
                    report(f"<{tag}> loads an external resource through {name}")
            if name == "srcset":
                for candidate in value.split(","):
                    url = candidate.strip().split(" ")[0]
                    if _url_scheme(url) in UNSAFE_SCHEMES:
                        report(f"<{tag}> srcset uses a {_url_scheme(url)}: URL")
                    elif EXTERNAL_URL_RE.search(url):
                        report(f"<{tag}> loads an external resource through srcset")
    for dup in sorted(k for k, n in ids.items() if n > 1):
        report(f'duplicate id "{dup}"')
    for message in _css_issues("\n".join(css_chunks)):
        report(message)

    if ctx.doctype != "doctype html":
        errors.append("the report must start with <!DOCTYPE html>")
    metas = [n for n in find_all(ctx.root, "meta", rendered_only=False) if "charset" in n.attrs]
    if not any(n.attrs["charset"].strip().casefold() == "utf-8" for n in metas):
        errors.append('the report needs <meta charset="UTF-8"> in <head> (the verdict line uses non-ASCII punctuation)')
    for tag, count in sorted(ctx.unclosed.items()):
        errors.append(f"HTML structure: {count} <{tag}> element(s) never closed")
    for tag, count in sorted(ctx.stray_end_tags.items()):
        errors.append(f"HTML structure: stray end tag </{tag}> without a matching start tag ({count}x)")
    return errors


def check_escaping(ctx: Context) -> list[str]:
    """Check 13c: a value taken from the inputs with < or > must be escaped in the HTML (D-G)."""
    errors: list[str] = []
    for name, data in (
        ("source-inventory.json", ctx.inventory),
        ("preferences.json", ctx.prefs),
        ("cost-estimate.json", ctx.cost),
    ):
        for leaf in _string_leaves(data):
            if ("<" in leaf or ">" in leaf) and leaf in ctx.html:
                errors.append(
                    f"{name} holds a value with < or > that appears unescaped in the HTML; "
                    "escape & < > \" ' in every value taken from the inputs"
                )
                break
    return errors


SECTION_GAP_MAX_REM = 2.0
LINK_CONTRAST_MIN = 7.0
TEXT_CONTRAST_MIN = 4.5
HEX_RE = r"#(?:[0-9a-fA-F]{3}){1,2}\b"


def _css_rules(css: str) -> list[tuple[str, str]]:
    """(selector, declarations) pairs in source order, including rules inside @media blocks."""
    clean = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    return [(m.group(1).strip(), m.group(2)) for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", clean)]


def _declarations(body: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for part in body.split(";"):
        if ":" in part:
            name, value = part.split(":", 1)
            out[name.strip().lower()] = value.strip()
    return out


def _rem(value: str) -> float | None:
    match = re.fullmatch(r"(-?\d*\.?\d+)\s*(rem|em|px)?", value.strip())
    if not match:
        return None
    number = float(match.group(1))
    unit = match.group(2)
    if unit == "px":
        return number / 16
    if unit is None and number != 0:
        return None
    return number


def _box_sides(value: str) -> tuple[float, float] | None:
    """(top, bottom) of a 1 to 4 value padding or margin shorthand, in rem."""
    parts = value.split()
    if not 1 <= len(parts) <= 4:
        return None
    sizes = [_rem(p) for p in parts]
    if any(s is None for s in sizes):
        return None
    top = sizes[0]
    bottom = sizes[2] if len(sizes) >= 3 else sizes[0]
    return top, bottom


def _rule_body(css: str, selector: str) -> str:
    match = re.search(rf"(?:^|[}}\s,]){selector}\s*\{{([^}}]*)\}}", css, re.I)
    return match.group(1) if match else ""


def _bodies(css: str, selector: str) -> str:
    return " ; ".join(body for sel, body in _css_rules(css) if sel == selector)


def _section_spacing_issues(css: str) -> list[str]:
    """Gap between one section's content and the next heading, at most 2rem (32px)."""
    padding = (None, None)
    margin_bottom: float | None = None
    issues: list[str] = []
    for selector, body in _css_rules(css):
        if selector != "section":
            continue
        decl = _declarations(body)
        if "padding" in decl:
            padding = _box_sides(decl["padding"]) or (None, None)
        if "padding-top" in decl:
            padding = (_rem(decl["padding-top"]), padding[1])
        if "padding-bottom" in decl:
            padding = (padding[0], _rem(decl["padding-bottom"]))
        if "margin" in decl:
            sides = _box_sides(decl["margin"])
            margin_bottom = sides[1] if sides else None
        if "margin-bottom" in decl:
            margin_bottom = _rem(decl["margin-bottom"])
        if None in padding or margin_bottom is None:
            issues.append("visual contract: section padding and margin must be set in rem or px so the spacing can be checked")
            return issues
        gap = padding[0] + padding[1] + margin_bottom
        if gap > SECTION_GAP_MAX_REM + 1e-9:
            issues.append(
                f"visual contract: the gap between sections is {gap:.2f}rem ({gap * 16:.0f}px); "
                f"keep section padding and margin at or below {SECTION_GAP_MAX_REM:.1f}rem"
            )
    if not any(
        sel == "section > :last-child" and re.search(r"margin-bottom\s*:\s*0\s*(;|$)", body)
        for sel, body in _css_rules(css)
    ):
        issues.append("visual contract: add `section > :last-child { margin-bottom: 0; }` so the last element adds no extra gap")
    return issues


def check_visual_contract(ctx: Context) -> list[str]:
    """Check 14: the inline CSS carries the readability basics."""
    css = _css_text(ctx.root)
    if not css.strip():
        return ["the report needs an inline <style> block"]
    errors: list[str] = []
    if not re.search(r"background\s*:", _rule_body(css, "body")):
        errors.append("visual contract: body must set a page background")
    card = _rule_body(css, "section")
    if not (re.search(r"background\s*:", card) and re.search(r"border\s*:", card) and re.search(r"border-radius\s*:", card)):
        errors.append("visual contract: sections must render as bordered surface cards")
    elif not re.search(rf"(?<![\w-])border\s*:\s*1px\s+solid\s+{HEX_RE}", card, re.I):
        errors.append("visual contract: the section card needs a visible 1px solid border with a literal colour")
    for pattern, label in CSS_CONTRACT:
        if not re.search(pattern, css, re.I | re.S):
            errors.append(f"visual contract: {label}")
    link = _bodies(css, ".toc a")
    if not re.search(rf"(?<![\w-])color\s*:\s*{HEX_RE}", link, re.I):
        errors.append("visual contract: contents links need a literal text colour")
    if not re.search(r"text-decoration\s*:[^;]*\bunderline\b", link, re.I):
        errors.append("visual contract: contents links must be underlined so they read as links")
    if not re.search(r"cursor\s*:\s*pointer", link, re.I):
        errors.append("visual contract: contents links need cursor: pointer")
    if not _bodies(css, ".toc a:hover").strip():
        errors.append("visual contract: contents links need a visible :hover style")
    errors.extend(_section_spacing_issues(css))
    errors.extend(_contrast_issues(css))
    return errors


def _luminance(color: str) -> float:
    digits = color.lstrip("#")
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    channels = [int(digits[i : i + 2], 16) / 255 for i in (0, 2, 4)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def _ratio(first: str, second: str) -> float:
    light, dark = sorted((_luminance(first), _luminance(second)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _first_hex(declarations: str, prop: str) -> str | None:
    pattern = rf"(?<![\w-]){prop}\s*:[^;]*?({HEX_RE})" if prop == "color" else rf"(?<![\w-]){prop}(?:-color)?\s*:[^;]*?({HEX_RE})"
    match = re.search(pattern, declarations, re.I)
    return match.group(1) if match else None


def _contrast_issues(css: str) -> list[str]:
    """Every literal text colour against its own or the page and card background, WCAG AA.

    Ordinary text needs 4.5:1; contents links need 7:1. A rule that sets only a text colour
    is checked against the page background (body) and the card background (section).
    """
    page = _first_hex(_bodies(css, "body"), "background")
    card = _first_hex(_bodies(css, "section"), "background")
    issues: list[str] = []
    seen: set[tuple[str, str, str]] = set()
    for selector, body in _css_rules(css):
        if selector.startswith("@"):
            continue
        fg = _first_hex(body, "color")
        if fg is None:
            continue
        own = _first_hex(body, "background")
        backgrounds = [own] if own else [bg for bg in (page, card) if bg]
        limit = LINK_CONTRAST_MIN if selector.startswith(".toc a") else TEXT_CONTRAST_MIN
        for bg in backgrounds:
            key = (selector, fg, bg)
            if key in seen:
                continue
            seen.add(key)
            ratio = _ratio(fg, bg)
            if ratio < limit:
                issues.append(
                    f"visual contrast: {selector} text {fg} on {bg} is {ratio:.2f}:1, below the {limit:g}:1 minimum"
                )
    return issues


def check_footer(ctx: Context) -> list[str]:
    """Check 15: the draft-for-review footer."""
    footers = find_all(ctx.body, "footer")
    if len(footers) != 1:
        return [f"the report needs exactly one <footer>, found {len(footers)}"]
    text = fold(text_of(footers[0]))
    missing = [p for p in FOOTER_PHRASES if p not in text]
    return [f'footer must say "draft for review; verify figures before sign-off" (missing: {", ".join(missing)})'] if missing else []


# --------------------------------------------------------------------------
# Secrets
# --------------------------------------------------------------------------


def scan_secrets(name: str, text: str) -> list[str]:
    """Pattern names and line numbers only. Never the matched value."""
    errors: list[str] = []

    def line_of(match: "re.Match[str]") -> int:
        return text.count("\n", 0, match.start()) + 1

    for label, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            errors.append(f"possible secret ({label}) in {name} at line {line_of(match)}")
    for match in URI_PASSWORD_RE.finditer(text):
        if URI_PLACEHOLDER_RE.match(match.group(2)):
            continue
        label = "postgres-uri-with-password" if match.group(1).lower().startswith("postgres") else "uri-with-password"
        errors.append(f"possible secret ({label}) in {name} at line {line_of(match)}")
    for match in BARE_AWS_SECRET_RE.finditer(text):
        token = match.group(0)
        if any(c.islower() for c in token) and any(c.isupper() for c in token) and any(c.isdigit() for c in token):
            errors.append(f"possible secret (bare-aws-secret-key-value) in {name} at line {line_of(match)}")
    for match in GENERIC_SECRET_RE.finditer(text):
        value = match.group(2)
        if ENV_REFERENCE_RE.match(value):
            continue
        keyword = match.group(1).lower()
        # The value may run into the closing tag of the element that holds it.
        word = re.split(r"[<&]", value, maxsplit=1)[0].rstrip(".,;:)")
        if keyword in ("secret", "token") and HYPHENATED_WORDS_RE.fullmatch(word):
            continue
        errors.append(f"possible secret (credential-like assignment) in {name} at line {line_of(match)}")
    return errors


def check_secrets(ctx: Context) -> list[str]:
    """Check 16: no credentials in the report, the twin, or the JSON inputs."""
    errors: list[str] = []
    targets = [(ctx.report_path.name, ctx.html), ("migration-plan.md", ctx.md), ("decision-summary.md", ctx.decision_md)]
    for filename in INPUT_FILES.values():
        path = ctx.dir / filename
        if path.is_file():
            targets.append((filename, path.read_text(encoding="utf-8")))
    for name, text in targets:
        errors.extend(scan_secrets(name, text))
    return errors


# --------------------------------------------------------------------------
# Markdown twin
# --------------------------------------------------------------------------

# An HTML tag in the twin. A backslash-escaped "<" and an autolink
# (<name@host>, <https://...>) are Markdown, not markup.
MD_TAG_RE = re.compile(
    r"(?<!\\)<(?![^\s<>@]+@[^\s<>]+>)(?!https?://[^\s<>]+>)[A-Za-z/][^>]*>"
)


# Inline link or image syntax, or a reference definition, that is not backslash-escaped.
MD_LINK_RE = re.compile(r"(?<!\\)\]\(|(?<!\\)!\[|^ {0,3}(?<!\\)\[[^\]\n]+\]:", re.M)
def _md_unescape(text: str) -> str:
    """Undo the backslash escapes of the twin (a backslash before any ASCII punctuation, as in CommonMark)."""
    return re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)


def _md_without_code(md: str) -> str:
    no_fences = re.sub(r"^(```|~~~).*?^\1", "", md, flags=re.S | re.M)
    return re.sub(r"`[^`\n]*`", "", no_fences)


def _md_headings(md: str) -> list[tuple[int, str]]:
    headings: list[tuple[int, str]] = []
    in_fence = False
    for line in md.splitlines():
        if re.match(r"^(```|~~~)", line):
            in_fence = not in_fence
            continue
        match = re.match(r"^(#{1,3})\s+(.*?)\s*#*\s*$", line)
        if not in_fence and match:
            headings.append((len(match.group(1)), _strip_md(_md_unescape(match.group(2)))))
    return headings


def _md_tables(md: str) -> list[dict]:
    """Pipe tables of the twin: headers and body rows as raw cell strings.

    A pipe inside a cell is written \\| and does not split the row. Fenced code is
    skipped. The alignment row is dropped.
    """
    md = re.sub(r"^(```|~~~).*?^\1", "", md, flags=re.S | re.M)
    tables: list[dict] = []
    block: list[list[str]] = []

    def flush() -> None:
        rows = [r for r in block if not all(re.fullmatch(r":?-+:?", c) for c in r)]
        if rows:
            tables.append({"headers": rows[0], "rows": rows[1:]})
        block.clear()

    for line in md.splitlines():
        stripped = line.strip()
        if not stripped.startswith("|"):
            flush()
            continue
        body = stripped[1:]
        if body.endswith("|") and not body.endswith("\\|"):
            body = body[:-1]
        block.append([c.strip() for c in re.split(r"(?<!\\)\|", body)])
    flush()
    return tables


def _cell_key(text: str) -> str:
    return fold(_strip_md(text))


def check_markdown_tables(ctx: Context) -> list[str]:
    """Check 17b: every HTML table has a Markdown twin with the same cell text (defect 5)."""
    errors: list[str] = []
    md_tables = _md_tables(ctx.md)
    html_tables = []
    for node in find_all(ctx.body, "table"):
        parsed = parse_table(node)
        if not parsed["headers"] and parsed["rows"]:
            parsed["headers"], parsed["rows"] = parsed["rows"][0], parsed["rows"][1:]
        html_tables.append(parsed)
    if len(md_tables) != len(html_tables):
        errors.append(
            f"migration-plan.md has {len(md_tables)} tables but the HTML has {len(html_tables)}; "
            "every HTML table needs one Markdown table"
        )
    used: set[int] = set()
    for table in html_tables:
        wanted = [_cell_key(h) for h in table["headers"]]
        name = table["caption"] or ", ".join(table["headers"])
        match = next(
            (i for i, m in enumerate(md_tables)
             if i not in used and [_cell_key(_md_unescape(h)) for h in m["headers"]] == wanted),
            None,
        )
        if match is None:
            errors.append(f'migration-plan.md has no table with the headers of the HTML table "{name}"')
            continue
        used.add(match)
        md_rows = md_tables[match]["rows"]
        if len(md_rows) != len(table["rows"]):
            errors.append(
                f'migration-plan.md table "{name}" row count differs from the HTML: '
                f"HTML {len(table['rows'])} vs Markdown {len(md_rows)}"
            )
            continue
        for r, (html_row, md_row) in enumerate(zip(table["rows"], md_rows), 1):
            width = max(len(html_row), len(md_row))
            for c in range(width):
                h = html_row[c] if c < len(html_row) else ""
                m = md_row[c] if c < len(md_row) else ""
                if _cell_key(h) != _cell_key(_md_unescape(m)):
                    errors.append(
                        f'migration-plan.md table "{name}" row {r} column {c + 1} differs from the HTML: '
                        f'HTML "{norm(h)}" vs Markdown "{norm(_md_unescape(m))}"'
                    )
                    break
            else:
                continue
            break
    return errors


def check_markdown_twin(ctx: Context) -> list[str]:
    """Check 17: the Markdown file says the same thing as the HTML."""
    errors: list[str] = []
    if MD_TAG_RE.search(_md_without_code(ctx.md)):
        errors.append("migration-plan.md must not contain HTML tags")
    if MD_LINK_RE.search(_md_without_code(ctx.md)):
        errors.append(
            "migration-plan.md must not contain Markdown links or images; "
            "backslash-escape [ and ] in values taken from the database or the user"
        )
    html_headings = [
        (int(n.tag[1]), text_of(n)) for n in find_all(ctx.body) if n.tag in ("h1", "h2", "h3")
    ]
    md_headings = _md_headings(ctx.md)
    if html_headings != md_headings:
        errors.append("migration-plan.md headings (#, ##, ###) must match the HTML h1, h2 and h3 text and order")
    html_set = set(money_tokens(rendered_text(ctx.body)[0]))
    md_set = set(money_tokens(ctx.md))
    if html_set != md_set:
        diff = sorted(html_set ^ md_set)
        errors.append(f"migration-plan.md dollar figures differ from the HTML (differing amounts: {', '.join(diff)})")
    md_plain = fold(_strip_md(_md_unescape(ctx.md)))
    needles = [("verdict label", str(ctx.verdict().get("outcome_label", "")))]
    plan_cond, cost_cond, plan_flip, cost_flip = _plan_lists(ctx)
    for entry in [*plan_cond, *cost_cond, *plan_flip, *cost_flip]:
        needles.append(("condition or would-change item", entry))
    for name in DECISION_NAMES:
        needles.append(("decision name", name))
    for label, needle in needles:
        if needle and fold(_strip_md(needle)) not in md_plain:
            errors.append(f'migration-plan.md is missing the {label}: "{needle}"')
    for expected in _approval_lines(ctx):
        if fold(expected) not in md_plain:
            errors.append(f'migration-plan.md is missing the approvals line "{expected}"')
    if "draft for review" not in md_plain:
        errors.append('migration-plan.md must end with the "Draft for review" line')
    return errors


def _approval_lines(ctx: Context) -> list[str]:
    if ctx.mode == "decision":
        return ["Plan confirmed: no (pending your review)", "Approver: not yet recorded"]
    approval = ctx.decisions().get("approval") if isinstance(ctx.decisions().get("approval"), dict) else {}
    return [
        "Plan confirmed: yes",
        f"Approver: {approval.get('approver', '')}",
        f"Confirmed on: {approval.get('confirmed_on', '')}",
    ]


# --------------------------------------------------------------------------
# State
# --------------------------------------------------------------------------


def check_state(ctx: Context) -> list[str]:
    """Check 18: phase state and approvals agree with the mode."""
    errors: list[str] = []
    path = ctx.dir / ".phase-status.json"
    if not path.is_file():
        return [".phase-status.json is missing from the migration directory"]
    try:
        raw = path.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return [".phase-status.json is not valid JSON"]
    if "\x00" in raw:
        return ["input invalid: .phase-status.json contains a NUL byte"]
    try:
        phase = json.loads(raw)
    except (ValueError, RecursionError):
        return [".phase-status.json is not valid JSON"]
    if not isinstance(phase, dict):
        return [".phase-status.json must contain a JSON object"]
    ctx.phase = phase
    if not isinstance(phase.get("phases"), dict):
        errors.append(".phase-status.json: the phases object is missing")
    phases = phase.get("phases") if isinstance(phase.get("phases"), dict) else {}
    current_phase = phase.get("current_phase")
    for name in ("mobilize", "migrate", "modernize"):
        if phases.get(name) not in (None, "pending"):
            errors.append(f"phases.{name} must be pending while the plan is being approved, found {phases.get(name)}")
    run_mode = phase.get("run_mode")
    decisions = ctx.decisions()
    approvals = ctx.section_text("plan-approvals")
    if ctx.mode == "decision":
        if phases.get("assess") == "completed":
            errors.append("decision mode: phases.assess must not be completed before the user confirms")
        elif phases.get("assess") != "in_progress":
            errors.append(f"decision mode: phases.assess must be in_progress, found {phases.get('assess')}")
        if current_phase != "assess":
            errors.append(f"decision mode: current_phase must be assess, found {current_phase}")
        if run_mode not in (None, "decide"):
            errors.append("decision mode: run_mode must be absent or decide")
        if decisions.get("plan_confirmed") is True:
            errors.append("decision mode: decisions.plan_confirmed must not be true")
        if ctx.section("plan-approvals") is not None:
            for line in _approval_lines(ctx):
                if line not in approvals:
                    errors.append(f'decision mode: Approvals must show "{line}"')
    else:
        if decisions.get("plan_confirmed") is not True:
            errors.append("confirmed mode: decisions.plan_confirmed must be true")
        approval = decisions.get("approval") if isinstance(decisions.get("approval"), dict) else {}
        approver = approval.get("approver")
        confirmed_on = approval.get("confirmed_on")
        if not isinstance(approver, str) or not approver.strip():
            errors.append("confirmed mode: decisions.approval.approver must be a non-empty string")
        valid_date = False
        if isinstance(confirmed_on, str) and ISO_DATE_RE.match(confirmed_on):
            try:
                datetime.date.fromisoformat(confirmed_on)
                valid_date = True
            except ValueError:
                valid_date = False
        if not valid_date:
            errors.append("confirmed mode: decisions.approval.confirmed_on must be a YYYY-MM-DD date")
        if run_mode not in (None, "decide", "decide_and_execute"):
            errors.append("confirmed mode: run_mode must be absent, decide or decide_and_execute")
        # The confirmed validation runs before the state advance, so both the
        # before and the after state are accepted, and nothing in between.
        if phases.get("assess") not in ("in_progress", "completed"):
            errors.append(f"confirmed mode: phases.assess must be in_progress or completed, found {phases.get('assess')}")
        if current_phase not in ("assess", "mobilize"):
            errors.append(f"confirmed mode: current_phase must be assess or mobilize, found {current_phase}")
        advanced = (
            phases.get("assess") == "completed",
            run_mode == "decide_and_execute",
            current_phase == "mobilize",
        )
        if len(set(advanced)) != 1:
            errors.append(
                "confirmed mode: phases.assess completed, run_mode decide_and_execute and current_phase mobilize "
                "must be written together (all set or none set)"
            )
        if ctx.section("plan-approvals") is not None:
            for line in _approval_lines(ctx):
                if line not in approvals:
                    errors.append(f'confirmed mode: Approvals must show "{line}"')
    return errors


# --------------------------------------------------------------------------
# Replacement services and the public access exception
# --------------------------------------------------------------------------

REPLACEMENT_FEATURES = ("auth", "storage", "realtime", "edge_functions")


def _auth_decision_needed(ctx: Context) -> bool:
    """Auth detected with users, no sign-in calls in the app, and no answer for Auth in Q16."""
    inv_features = ctx.inventory.get("features") if isinstance(ctx.inventory.get("features"), dict) else {}
    auth = inv_features.get("auth") if isinstance(inv_features.get("auth"), dict) else {}
    users = auth.get("users")
    if auth.get("detected") is not True or isinstance(users, bool) or not isinstance(users, (int, float)) or users <= 0:
        return False
    application = ctx.inventory.get("application") if isinstance(ctx.inventory.get("application"), dict) else {}
    if application.get("uses_supabase_auth_calls") is not False:
        return False
    prefs_features = ctx.prefs.get("features") if isinstance(ctx.prefs.get("features"), dict) else {}
    entry = prefs_features.get("auth") if isinstance(prefs_features.get("auth"), dict) else {}
    intent = entry.get("intent")
    return intent is None or (isinstance(intent, str) and not intent.strip())
def check_replacement_services(ctx: Context) -> list[str]:
    """Check 9b: costed scope and detected features agree (D-D)."""
    errors: list[str] = []
    prefs_cost = ctx.prefs.get("cost") if isinstance(ctx.prefs.get("cost"), dict) else {}
    scope = ctx.cost.get("scope")
    if prefs_cost.get("scope") is not None and prefs_cost.get("scope") != scope:
        errors.append(
            f'preferences.json cost.scope "{prefs_cost.get("scope")}" differs from cost-estimate.json scope "{scope}"'
        )
    if scope != "database_plus_replacement_services":
        return errors
    inv_features = ctx.inventory.get("features") if isinstance(ctx.inventory.get("features"), dict) else {}
    intents = ctx.prefs.get("features") if isinstance(ctx.prefs.get("features"), dict) else {}
    entries = ctx.cost.get("replacement_services")
    costed = {e.get("feature") for e in entries if isinstance(e, dict)} if isinstance(entries, list) else set()
    for key in REPLACEMENT_FEATURES:
        detected = inv_features.get(key)
        if not (isinstance(detected, dict) and detected.get("detected") is True):
            continue
        entry = intents.get(key) if isinstance(intents.get(key), dict) else {}
        intent = entry.get("intent")
        if not isinstance(intent, str) or not intent.strip() or intent.strip().casefold() == "n/a" or "keep" in intent.casefold():
            continue
        if key == "auth" and _auth_decision_needed(ctx):
            continue
        if key not in costed:
            errors.append(
                f'cost-estimate.json replacement_services has no entry for the detected feature "{key}" '
                "although the scope includes replacement services"
            )
    return errors


def check_public_access_exception(ctx: Context) -> list[str]:
    """Check 11b: a recorded public access exception is shown, and not contradicted (D-C)."""
    target = ctx.prefs.get("target") if isinstance(ctx.prefs.get("target"), dict) else {}
    reason = target.get("public_access_exception")
    if not isinstance(reason, str) or not reason.strip():
        return []
    errors: list[str] = []
    section = ctx.section("network-plan")
    if section is not None:
        network = fold(text_of(section))
        if fold(reason) not in network:
            errors.append("public access exception is recorded but not shown in network-plan")
        if "no exception" in network:
            errors.append("network-plan says no exception was requested although a public access exception is recorded")
    if fold(_strip_md(_md_unescape(ctx.md))).find(fold(_strip_md(reason))) < 0:
        errors.append("public access exception is recorded but not shown in migration-plan.md")
    return errors


# --------------------------------------------------------------------------
# Contract constants (the shared artifact lint does not enforce these)
# --------------------------------------------------------------------------

ISO_TIMESTAMP_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)
QUESTION_ID_RE = re.compile(r"^Q[0-9]+$")
SOURCE_ORIGINS = ("user", "extracted", "default")


def _is_iso_date(value: object) -> bool:
    if not isinstance(value, str) or not ISO_DATE_RE.match(value):
        return False
    try:
        datetime.date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _is_iso_timestamp(value: object) -> bool:
    if not isinstance(value, str) or not ISO_TIMESTAMP_RE.match(value):
        return False
    try:
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return False
    return True


def check_contract_constants(ctx: Context) -> list[str]:
    """Check 19: constants, timestamps and enums the artifact lint leaves open."""
    errors: list[str] = []
    cost = ctx.cost
    if cost.get("currency") != "USD":
        errors.append('cost-estimate.json: currency must be "USD"')
    if cost.get("label") != "estimated monthly":
        errors.append('cost-estimate.json: label must be "estimated monthly"')
    for name, data in (("cost-estimate.json", cost), ("source-inventory.json", ctx.inventory)):
        version = data.get("schema_version")
        if type(version) is not int or version != 1:
            errors.append(f"{name}: schema_version must be 1")
        if not _is_iso_timestamp(data.get("generated_at")):
            errors.append(f"{name}: generated_at must be an ISO-8601 timestamp (YYYY-MM-DDThh:mm:ssZ)")
    for name, data in (("cost-estimate.json", cost), ("preferences.json", ctx.prefs)):
        block = data.get("source") if isinstance(data.get("source"), dict) else {}
        if "current_monthly_source" in block and block["current_monthly_source"] not in CURRENT_MONTHLY_SOURCES:
            errors.append(f"{name}: source.current_monthly_source must be one of " + ", ".join(CURRENT_MONTHLY_SOURCES))
    # The two copies must agree. The field is optional, so a file without it is not compared.
    copies = []
    for data in (cost, ctx.prefs):
        block = data.get("source") if isinstance(data.get("source"), dict) else {}
        value = block.get("current_monthly_source")
        copies.append(value if isinstance(value, str) and value in CURRENT_MONTHLY_SOURCES else None)
    if copies[0] is not None and copies[1] is not None and copies[0] != copies[1]:
        errors.append("cost-estimate.json and preferences.json disagree on source.current_monthly_source")
    pricing = cost.get("pricing_source") if isinstance(cost.get("pricing_source"), dict) else {}
    if not _is_iso_date(pricing.get("as_of")):
        errors.append("cost-estimate.json: pricing_source.as_of must be a real YYYY-MM-DD date")
    if ctx.phase is not None and not _is_iso_timestamp(ctx.phase.get("last_updated")):
        errors.append(".phase-status.json: last_updated must be an ISO-8601 timestamp (YYYY-MM-DDThh:mm:ssZ)")
    sources = ctx.prefs.get("sources")
    if sources is not None:
        if not isinstance(sources, dict):
            errors.append("preferences.json: sources must be an object")
        else:
            for key, value in sources.items():
                if not QUESTION_ID_RE.match(str(key)):
                    errors.append(f'preferences.json: sources key "{key}" must look like Q<number>')
                elif value not in SOURCE_ORIGINS:
                    errors.append(
                        f"preferences.json: sources.{key} must be one of " + ", ".join(SOURCE_ORIGINS)
                    )
    return errors


# --------------------------------------------------------------------------
# Driver
# --------------------------------------------------------------------------

CHECKS = [
    check_sections,
    check_toc,
    check_verdict,
    check_cost_anchors,
    check_no_unsourced_dollars,
    check_percentages,
    check_labels,
    check_currency,
    check_cost_consistency,
    check_current_cost_source,
    check_tables,
    check_content,
    check_assumptions,
    check_target_config,
    check_source_region,
    check_auto_pause,
    check_accessibility,
    check_html_safety,
    check_escaping,
    check_visual_contract,
    check_footer,
    check_secrets,
    check_markdown_twin,
    check_markdown_tables,
    check_replacement_services,
    check_public_access_exception,
    check_state,
    check_contract_constants,  # reads ctx.phase, so it runs after check_state
]


def validate(report_path: Path, mode: str, migration_dir: Path) -> list[str]:
    """Run every check. Returns the list of error messages (empty means pass)."""
    ctx = Context(Path(report_path), mode, Path(migration_dir))
    try:
        errors = check_inputs(ctx)
    except Exception as exc:  # noqa: BLE001 - fail closed on malformed input
        return [f"check_inputs: could not evaluate ({type(exc).__name__})"]
    if errors:
        return errors
    try:
        index_sections(ctx)
    except Exception as exc:  # noqa: BLE001 - fail closed on malformed input
        return [f"index_sections: could not parse the report ({type(exc).__name__})"]
    for check in CHECKS:
        try:
            errors.extend(check(ctx))
        except Exception as exc:  # noqa: BLE001 - fail closed on malformed input
            errors.append(f"{check.__name__}: could not evaluate ({type(exc).__name__}: {exc})")
    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate the Supabase migration plan report.")
    parser.add_argument("report", help="path to migration-plan.html")
    parser.add_argument("--mode", required=True, choices=["decision", "confirmed"])
    parser.add_argument("--migration-dir", required=True, help="the $MIGRATION_DIR holding the JSON inputs")
    args = parser.parse_args(argv)
    try:
        errors = validate(Path(args.report), args.mode, Path(args.migration_dir))
    except Exception as exc:  # noqa: BLE001 - last resort: never show a traceback
        errors = [f"internal error ({type(exc).__name__})"]
    if errors:
        print(f"REPORT_FAIL | file={args.report} | errors={len(errors)}", file=sys.stderr)
        for message in errors:
            print(f"  - {message}", file=sys.stderr)
        return 1
    print(f"REPORT_OK | structure=complete | sections={len(SECTION_ORDER)}/{len(SECTION_ORDER)} | mode={args.mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
