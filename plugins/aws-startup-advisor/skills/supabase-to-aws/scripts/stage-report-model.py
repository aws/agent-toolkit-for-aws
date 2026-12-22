#!/usr/bin/env python3
"""Constants shared by the stage report scripts (Mobilize, Migrate, Modernize).

This module holds data only: the stage names, the evidence status words, the
enums of the results files, the section ids and titles of each stage report,
the banned phrases, the footer text and the stage CSS addendum, plus a few pure
helpers (table_matches, evidence_rows, count_statuses). The record helper, the
renderer and the validator import it so they always agree.
Standard library only. Nothing here reads a file, the clock or the network.
"""
from __future__ import annotations
import re

STAGES = ("mobilize", "migrate", "modernize")

RESULTS_FILES = {stage: f"{stage}-results.json" for stage in STAGES}
REPORT_FILES = {stage: (f"{stage}-report.html", f"{stage}-report.md") for stage in STAGES}

SCHEMA_VERSION = 1

# Exactly four evidence status words. They contain spaces, so the artifact shape
# engine cannot enforce them; the stage rule does.
STATUS_VERIFIED = "verified"
STATUS_NOT_VERIFIED_LIVE = "not verified live"
STATUS_NOT_CHECKED = "not checked"
STATUS_FAILED = "failed"
STATUS_WORDS = (STATUS_VERIFIED, STATUS_NOT_VERIFIED_LIVE, STATUS_NOT_CHECKED, STATUS_FAILED)
STATUS_NEEDS_SOURCE = (STATUS_VERIFIED, STATUS_FAILED)
STATUS_NEEDS_REASON = (STATUS_NOT_CHECKED, STATUS_NOT_VERIFIED_LIVE)

EVIDENCE_FIELDS = ("status", "source", "recorded_at", "reason", "detail")

REPLICATION_METHODS = ("offline", "online-native-replication", "online-dms", "hybrid")

# Enum values the shape engine reads from `a|b|c` comments, per stage and key.
# The schema docs must agree with these (tests/test_supabase_stage_contracts.py).
SHAPE_ENUMS = {
    "mobilize": {
        "capacity_model": ("serverless_v2", "provisioned"),
        "label": ("compatible", "unsupported", "needs_review"),
        "label_source": ("docs", "fixed_list", "cluster"),
        "state": ("created", "deleted", "kept", "reused"),
        "kind": ("ipv6", "dms_connection", "control", "network", "other"),
        "object": ("tables", "columns", "indexes", "primary_keys", "unique", "check", "foreign_keys"),
        "outcome": ("ready_for_migrate", "blocked"),
    },
    "migrate": {
        "used": REPLICATION_METHODS,
        "method": REPLICATION_METHODS,
        "scope": ("production", "rehearsal"),
        "conclusion": ("representation_difference", "data_difference", "not_determined"),
        "op": ("insert", "update", "delete"),
        "state": ("done", "pending", "not_applicable"),
        "outcome": ("complete", "not_complete", "rolled_back"),
    },
    "modernize": {
        "state": ("done", "deferred", "pending", "kept", "not_applicable"),
        "kind": ("source", "migration"),
        "outcome": ("complete", "complete_with_deferred", "not_complete", "blocked"),
    },
}

# Enums that are enforced by the stage rule because the shape engine cannot
# carry them (values with spaces, or a key name that is used for two meanings).
RULE_ENUMS = {
    "migrate": {
        "dms_validation": ("Validated", "Mismatched records", "Suspended", "Pending", "not applicable", "not recorded"),
        "stabilization_status": ("not_started", "in_progress", "complete"),
    },
    "modernize": {
        "cost_status": ("measured", "not measured"),
    },
}
RULE_ENUMS["mobilize"] = {"replication_method": REPLICATION_METHODS}

POSITIVE_OUTCOMES = {
    "mobilize": ("ready_for_migrate",),
    "migrate": ("complete",),
    "modernize": ("complete", "complete_with_deferred"),
}

PHASE_TITLES = {
    "mobilize": "Supabase to Aurora PostgreSQL Mobilize Report",
    "migrate": "Supabase to Aurora PostgreSQL Migrate Report",
    "modernize": "Supabase to Aurora PostgreSQL Modernize Report",
}

# Section ids are anchors. Titles are fixed constants mirrored in the procedure doc.
SECTION_IDS = {
    "mobilize": ("summary", "decisions", "resources", "connectivity", "schema", "pilot", "incidents", "open-items"),
    "migrate": (
        "summary", "path-timeline", "data-validation", "dms-validation", "cdc-test", "application",
        "cutover", "rollback", "source-cleanup", "incidents", "open-items",
    ),
    "modernize": ("summary", "checklist", "cost", "decommission", "incidents", "open-items"),
}

SECTION_TITLES = {
    "mobilize": {
        "summary": "Summary",
        "decisions": "Decisions",
        "resources": "Resources created",
        "connectivity": "Connectivity checks",
        "schema": "Schema migration",
        "pilot": "Pilot",
        "incidents": "Incidents and recovery",
        "open-items": "Open items",
    },
    "migrate": {
        "summary": "Summary",
        "path-timeline": "Path and timeline",
        "data-validation": "Data validation",
        "dms-validation": "DMS validation",
        "cdc-test": "Change data capture test",
        "application": "Application switch",
        "cutover": "Cutover",
        "rollback": "Rollback",
        "source-cleanup": "Source cleanup",
        "incidents": "Incidents and recovery",
        "open-items": "Open items",
    },
    "modernize": {
        "summary": "Summary",
        "checklist": "Optimization checklist",
        "cost": "Cost review",
        "decommission": "Decommission",
        "incidents": "Incidents and recovery",
        "open-items": "Open items",
    },
}

# Phrases a stage report must never carry. Split literals keep the shipped
# files themselves free of these strings. The IPv6 claim is checked separately
# by find_ipv6_claim in validate-supabase-migration-plan.py.
BANNED_PHRASES = (
    "".join(("Ki", "ro Po", "wer")),
    "".join(("PO", "WER", ".md")),
    "".join(("wan", "chen", "6")),
)

FOOTER_TEXT = "Generated by Supabase to AWS Migration Advisor - evidence recorded during the run; verify before sign-off."

# Stage CSS addendum. The renderer appends it to the plan report CSS. Literal hex
# colours only: no var(), no :root, no custom properties. Every pair meets 4.5:1.
STAGE_CSS_ADDENDUM = """
  .badge-status-verified { background: #dafbe1; color: #116329; }
  .badge-status-not-verified-live { background: #fff8c5; color: #7d4e00; }
  .badge-status-not-checked { background: #eaeef2; color: #424a53; }
  .badge-status-failed { background: #ffebe9; color: #a40e26; }
  code { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 0.85em; background: #f6f8fa; color: #1f2328; padding: 0.1rem 0.3rem; border-radius: 4px; overflow-wrap: anywhere; }
  td code.value, th code.value { white-space: nowrap; overflow-wrap: normal; }
  .nowrap { white-space: nowrap; }
  .report { max-width: 1160px; }
  th, td { padding: 0.3rem 0.45rem; }
  .table-wrap { max-width: 100%; overflow-x: auto; margin: 0.6rem 0 0.7rem; }
  .table-wrap table { margin: 0; }
  .table-wrap:focus-visible { outline: 3px solid #0550ae; outline-offset: 2px; }
"""


# --------------------------------------------------------------------------
# Pure helpers shared by the sections module, the renderer and the validator.
# --------------------------------------------------------------------------


def _dict(value):
    return value if isinstance(value, dict) else {}


def _list(value):
    return value if isinstance(value, list) else []


def _count(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def table_matches(row) -> bool:
    """True when both counts and both md5 values are recorded and equal. Never stored."""
    row = _dict(row)
    source, target = row.get("source_count"), row.get("target_count")
    source_md5, target_md5 = row.get("source_md5"), row.get("target_md5")
    return (
        _count(source) and _count(target) and source == target
        and isinstance(source_md5, str) and bool(source_md5) and source_md5 == target_md5
    )


def production_steps(results) -> list:
    """Cutover steps that act on production; a step with scope `rehearsal` is a practice run."""
    steps = [s for s in _list(_dict(_dict(results).get("cutover")).get("steps")) if isinstance(s, dict)]
    return [s for s in steps if s.get("scope") != "rehearsal"]


def table_state(row) -> str:
    """'match', 'no match' or 'counts only' (equal counts, no md5 recorded on one or both sides). Never stored."""
    row = _dict(row)
    if table_matches(row):
        return "match"
    source, target = row.get("source_count"), row.get("target_count")
    source_md5, target_md5 = row.get("source_md5"), row.get("target_md5")
    missing = not (isinstance(source_md5, str) and source_md5 and isinstance(target_md5, str) and target_md5)
    if missing and _count(source) and _count(target) and source == target:
        return "counts only"
    return "no match"


# A Secrets Manager ARN ends in "secret:<name>-<suffix>". The word "secret" there
# names the secret and holds no value, so the secret scan must not read the name
# as a credential. Only the name after "secret:" in a full ARN is masked.
_SECRET_ARN_NAME_RE = re.compile(r"(arn:aws[a-z-]*:secretsmanager:[a-z0-9-]*:\d{12}:secret:)[^\s\"',]+")
def mask_secret_arn_names(text: str) -> str:
    """Replace the name part of Secrets Manager ARNs with a placeholder before a secret scan."""
    return _SECRET_ARN_NAME_RE.sub(r"\1<name>", text)
def evidence_rows(stage: str, results) -> list:
    """Every evidence-bearing row of a results file, in report order."""
    r = _dict(results)
    rows: list = []

    def add(value) -> None:
        if isinstance(value, dict):
            rows.append(value)

    if stage == "mobilize":
        add(_dict(r.get("decisions")).get("network_consent"))
        add(_dict(_dict(r.get("decisions")).get("extension_check")) if "status" in _dict(_dict(r.get("decisions")).get("extension_check")) else None)
        rows += [x for x in _list(r.get("resources")) if isinstance(x, dict)]
        rows += [x for x in _list(r.get("connectivity_checks")) if isinstance(x, dict)]
        add(_dict(r.get("schema")).get("applied"))
        add(r.get("pilot"))
    elif stage == "migrate":
        rows += [x for x in _list(r.get("tables")) if isinstance(x, dict)]
        cdc = _dict(r.get("cdc_test"))
        add(cdc)
        rows += [x for x in _list(cdc.get("steps")) if isinstance(x, dict)]
        app = _dict(r.get("application"))
        add(app.get("refactor"))
        preview = _dict(app.get("preview"))
        add(preview if "status" in preview else None)
        add(preview.get("constraint_error"))
        rows += [x for x in _list(_dict(r.get("cutover")).get("steps")) if isinstance(x, dict)]
        add(_dict(r.get("rollback")).get("rehearsal"))
        rows += [x for x in _list(r.get("source_cleanup")) if isinstance(x, dict)]
    elif stage == "modernize":
        rows += [x for x in _list(r.get("checklist")) if isinstance(x, dict)]
        rows += [x for x in _list(r.get("decommission")) if isinstance(x, dict)]
    rows += [x for x in _list(r.get("incidents")) if isinstance(x, dict)]
    return rows


def count_statuses(stage: str, results) -> dict:
    """Rows per status word. A row without a valid status word counts as not checked."""
    counts = {word: 0 for word in STATUS_WORDS}
    for row in evidence_rows(stage, results):
        status = row.get("status")
        counts[status if isinstance(status, str) and status in counts else STATUS_NOT_CHECKED] += 1
    return counts

# Key names (lower case) that must never appear in a results file.
SECRET_KEY_RE = r"password|passwd|secret|token|connection[_-]?string|dsn|api[_-]?key"
