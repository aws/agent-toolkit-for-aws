#!/usr/bin/env python3
"""Validate a stage report (Mobilize, Migrate or Modernize): the results JSON and the report pair.

Usage:
  python3 validate-stage-report.py --stage mobilize|migrate|modernize --migration-dir DIR [--results-only]

Two layers, both stdlib only:
  validate_results(stage, run_dir)  the results JSON and its cross-artifact checks
                                    (evidence rules, preferences.json, source-inventory.json,
                                    cost-estimate.json, .phase-status.json, secrets, identifiers).
  validate_report(stage, run_dir)   the HTML and Markdown pair: byte equality with a fresh render
                                    of the results JSON, then independent HTML and Markdown checks.

The default (strict) run needs the results JSON and both report files; --results-only checks the
JSON alone. Prints REPORT_OK on stdout (exit 0) or REPORT_FAIL plus one bullet per error on stderr
(exit 1). It never prints a traceback and never prints a matched secret value.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
SKILL_BASE = HERE.parent


def _sibling(module_name: str, filename: str):
    module = sys.modules.get(module_name)
    if module is None:
        spec = importlib.util.spec_from_file_location(module_name, HERE / filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    return module


M = _sibling("stage_report_model", "stage-report-model.py")
V = _sibling("validate_supabase_migration_plan", "validate-supabase-migration-plan.py")
R = _sibling("render_stage_report", "render-stage-report.py")

PROG = "validate-stage-report"
ARN_RE = re.compile(r"arn:aws[a-z-]*:[^\s\"'<>]*")
ACCOUNT_ID_RE = re.compile(r"(?<![0-9A-Za-z])\d{12}(?![0-9A-Za-z])")
NUMBER_RE = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")
KEY_RE = re.compile(M.SECRET_KEY_RE, re.IGNORECASE)
SAFE_KEY_RE = re.compile(r"[A-Za-z0-9_-]{1,48}")
STATUS_LIST = ", ".join(M.STATUS_WORDS)
MD5_RE = re.compile(r"[0-9a-fA-F]{8,32}")
ROLLBACK_STEP_RE = re.compile(r"roll\s?back|back to the source|application back", re.I)
# A word that starts with connect, smoke or health. "disconnect" and "reconnect" do not start a connection test.
CONNECTION_STEP_RE = re.compile(r"(?<![A-Za-z])(?:connect|smoke|health)", re.I)
# Resource types that count as the target database. Parameter groups, subnet groups, roles and secrets never do.
TARGET_DATABASE_TYPES = frozenset({"aurora-cluster", "aurora-instance", "rds-cluster", "rds-instance"})
DMS_METHODS = ("online-dms", "hybrid")
RECORDED_STATUSES = (M.STATUS_VERIFIED, M.STATUS_NOT_VERIFIED_LIVE)


# --------------------------------------------------------------------------
# Small helpers
# --------------------------------------------------------------------------


def _show(value: object) -> str:
    """Free text for a message. Text that trips the secret scan is never repeated."""
    text = " ".join(str(value).split())
    if V.scan_secrets("value", M.mask_secret_arn_names(text)):
        return "<redacted>"
    return text if len(text) <= 80 else text[:77] + "..."


def _seg(key: object) -> str:
    text = str(key)
    return text if SAFE_KEY_RE.fullmatch(text) and not V.scan_secrets("key", text) else "<key>"


def _text(value: object) -> str:
    return value.strip() if isinstance(value, str) else ""


def _dict(value: object) -> dict:
    return value if isinstance(value, dict) else {}


def _list(value: object) -> list:
    return value if isinstance(value, list) else []


def _paths(root: object) -> dict:
    """id(dict) -> dotted path, for the rows the evidence rules point at."""
    out: dict = {}
    stack = [(root, "")]
    while stack:
        node, path = stack.pop()
        if isinstance(node, dict):
            out[id(node)] = path or "$"
            for key, value in node.items():
                stack.append((value, (path + "." if path else "") + _seg(key)))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                stack.append((value, path + "[" + str(index) + "]"))
    return out


def _leaves(root: object):
    """(path, is_key, text) for every key name and every string value."""
    stack = [(root, "")]
    while stack:
        node, path = stack.pop()
        if isinstance(node, dict):
            for key, value in node.items():
                here = (path + "." if path else "") + _seg(key)
                yield (path or "$", True, str(key))
                stack.append((value, here))
        elif isinstance(node, list):
            for index, value in enumerate(node):
                stack.append((value, path + "[" + str(index) + "]"))
        elif isinstance(node, str):
            yield (path or "$", False, node)


def _read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


# --------------------------------------------------------------------------
# Results JSON: checks
# --------------------------------------------------------------------------


def _check_basics(stage: str, r: dict, side: dict, name: str, paths: dict) -> list:
    errors = []
    if r.get("schema_version") != M.SCHEMA_VERSION:
        errors.append(name + ": schema_version must be " + str(M.SCHEMA_VERSION))
    if r.get("stage") != stage:
        errors.append(name + ": stage must be " + stage)
    run_id, migration_id = r.get("run_id"), _dict(side.get("phase")).get("migration_id")
    if not _text(run_id):
        errors.append(name + ": run_id is required")
    elif isinstance(migration_id, str) and migration_id and run_id != migration_id:
        errors.append(name + ": run_id differs from migration_id in .phase-status.json")
    if not _text(r.get("project")):
        errors.append(name + ": project is required")
    if not V._is_iso_timestamp(r.get("generated_at")):
        errors.append(name + ": generated_at must be an ISO 8601 timestamp such as 2026-05-12T11:00:00Z")
    verdict = _dict(r.get("verdict"))
    outcomes = M.SHAPE_ENUMS[stage]["outcome"]
    if verdict.get("outcome") not in outcomes:
        errors.append(name + ": verdict.outcome must be one of " + ", ".join(outcomes))
    if not _text(verdict.get("reason")):
        errors.append(name + ": verdict.reason is required")
    for key in ("incidents", "open_items"):
        if not isinstance(r.get(key), list):
            errors.append(name + ": " + key + " must be a list (empty when there is nothing to report)")
    return errors


def _check_evidence(stage: str, r: dict, side: dict, name: str, paths: dict) -> list:
    errors = []
    incidents = {id(x) for x in _list(r.get("incidents")) if isinstance(x, dict)}
    for row in M.evidence_rows(stage, r):
        where = paths.get(id(row), "row")
        status = row.get("status")
        if not isinstance(status, str) or status not in M.STATUS_WORDS:
            errors.append(name + ": " + where + " needs a status, one of: " + STATUS_LIST)
            continue
        # An incident row is its own evidence: the what and recovery text.
        if status in M.STATUS_NEEDS_SOURCE and id(row) not in incidents:
            if not _text(row.get("source")):
                errors.append(name + ": " + where + " is " + status + " but has no source (the command or call that produced the result)")
            if not _text(row.get("recorded_at")):
                errors.append(name + ": " + where + " is " + status + " but has no recorded_at")
        if status in M.STATUS_NEEDS_REASON and not _text(row.get("reason")):
            errors.append(name + ": " + where + " is " + status + " but has no reason")
        stamp = row.get("recorded_at")
        if stamp not in (None, "") and not V._is_iso_timestamp(stamp):
            errors.append(name + ": " + where + " recorded_at is not an ISO 8601 timestamp")
    return errors


def _check_vocabulary(stage: str, r: dict, side: dict, name: str, paths: dict) -> list:
    """Dates, labour estimates, banned phrases and the IPv6 claim, over every string value."""
    errors = []
    seen = set()
    checks = (
        (lambda t: V.SLASH_DATE_RE.search(t), "holds a slash date; use ISO 8601 (2026-05-12)"),
        (lambda t: V.LABOUR_RE.search(t), "holds a labour or staffing estimate, which reports never carry"),
        (lambda t: any(p.lower() in t.lower() for p in M.BANNED_PHRASES), "holds a phrase that must not appear in a report"),
        (lambda t: V.find_ipv6_claim(t), "makes a claim about IPv6 support that the skill does not make"),
    )
    for path, is_key, text in _leaves(r):
        if is_key:
            continue
        for test, message in checks:
            if (path, message) not in seen and test(text):
                seen.add((path, message))
                errors.append(name + ": " + path + " " + message)
    stamps = [("timeline." + k, _dict(r.get("timeline")).get(k)) for k in ("started_at", "load_finished_at", "cutover_at")]
    stamps += [("incidents[" + str(i) + "].at", _dict(x).get("at")) for i, x in enumerate(_list(r.get("incidents")))]
    for path, value in stamps:
        if value not in (None, "") and not V._is_iso_timestamp(value):
            errors.append(name + ": " + path + " must be an ISO 8601 timestamp")
    ends_on = _dict(r.get("stabilization")).get("ends_on")
    if ends_on not in (None, "") and not V._is_iso_date(ends_on):
        errors.append(name + ": stabilization.ends_on must be an ISO 8601 date such as 2026-05-19")
    return errors


def _check_secrets(stage: str, r: dict, side: dict, name: str, paths: dict, text: str = "") -> list:
    errors = list(V.scan_secrets(name, M.mask_secret_arn_names(text)))
    reported = set()
    for path, is_key, key in _leaves(r):
        if is_key:
            match = KEY_RE.search(key)
            if match and (path, match.group(0).lower()) not in reported:
                reported.add((path, match.group(0).lower()))
                errors.append(
                    name + ": " + path + " has a key named like a credential (" + match.group(0).lower()
                    + "); results files never record secrets, so remove the key"
                )
    account = _text(_dict(_dict(_dict(side.get("preferences")).get("target")).get("account")).get("id"))
    for path, is_key, value in _leaves(r):
        if is_key:
            continue
        for match in ACCOUNT_ID_RE.finditer(ARN_RE.sub(" ", value)):
            if match.group(0) != account:
                errors.append(name + ": " + path + " holds a bare 12-digit number (an AWS account id?); write account ids only inside ARNs")
                break
    return errors


def _is_target_resource(row: dict) -> bool:
    """A resource row for the target database (Aurora cluster or RDS instance), not a DMS or network resource."""
    kind = _text(row.get("type")).lower().replace("_", "-").replace(" ", "-")
    return kind in TARGET_DATABASE_TYPES
def _dms_test_sides(r: dict) -> set:
    """Which DMS endpoints ('source', 'target') have a required, verified dms_connection check."""
    sides = set()
    for check in _list(r.get("connectivity_checks")):
        check = _dict(check)
        if check.get("kind") != "dms_connection" or check.get("required") is False or check.get("status") != M.STATUS_VERIFIED:
            continue
        label = (_text(check.get("name")) + " " + _text(check.get("detail"))).lower()
        found = [side for side in ("source", "target") if re.search(r"\b" + side + r"\b", label)]
        # A row that names both endpoints proves neither: one row, one side.
        if len(found) == 1:
            sides.add(found[0])
    return sides
def _pilot_state(pilot: dict) -> str:
    """verified, skipped (Decision 9), deferred (to the first Migrate load on a table subset) or missing."""
    if pilot.get("status") == M.STATUS_VERIFIED:
        return "verified"
    if pilot.get("ran") is False and pilot.get("status") == M.STATUS_NOT_CHECKED and _text(pilot.get("reason")):
        return "deferred" if pilot.get("deferred_to") == "migrate" else "skipped"
    return "missing"
# Decision 9 (mobilize.md) allows a pilot skip only for a small database: under 10 GB.
PILOT_SKIP_MAX_GB = 10
DEFERRAL_REASON = re.compile(r"first\s+migrate\s+load\s+on\s+a\s+table\s+subset", re.I)
def _pilot_skip_errors(pilot: dict, inventory: dict, name: str) -> list:
    """A pilot recorded as a Decision 9 skip: the reason must not be the deferral sentence, and the source must be small."""
    errors = []
    if DEFERRAL_REASON.search(_text(pilot.get("reason"))):
        errors.append(name + ": pilot reason is the deferral sentence but deferred_to is not migrate: record deferred_to migrate, or give the Decision 9 reason for the skip")
        return errors
    size = _dict(inventory.get("database")).get("size_gb")
    known = isinstance(size, (int, float)) and not isinstance(size, bool)
    if not known:
        errors.append(name + ": a Decision 9 pilot skip needs database.size_gb in source-inventory.json, to check the source is under " + str(PILOT_SKIP_MAX_GB) + " GB")
    elif size >= PILOT_SKIP_MAX_GB:
        errors.append(name + ": a Decision 9 pilot skip applies only to a database under " + str(PILOT_SKIP_MAX_GB) + " GB; source-inventory.json records " + str(size) + " GB, so run the pilot load or defer it to Migrate")
    return errors
def _check_ready_evidence(r: dict, method: object, name: str, inventory: dict = None) -> list:
    """What ready_for_migrate needs besides consent and no failed row: target, schema and, for DMS, endpoint tests and pilot."""
    errors = []
    target = _dict(_dict(r.get("decisions")).get("target"))
    if not _text(target.get("engine")):
        errors.append(name + ": ready_for_migrate needs decisions.target with the engine of the target database")
    resources = [x for x in _list(r.get("resources")) if isinstance(x, dict)]
    if not any(_is_target_resource(x) and x.get("state") in ("created", "reused", "kept") and x.get("status") == M.STATUS_VERIFIED for x in resources):
        errors.append(name + ": ready_for_migrate needs a verified target database row in resources (state created, reused or kept)")
    if _dict(_dict(r.get("schema")).get("applied")).get("status") != M.STATUS_VERIFIED:
        errors.append(name + ": ready_for_migrate needs schema.applied verified")
    if method in DMS_METHODS:
        for side in ("source", "target"):
            if side not in _dms_test_sides(r):
                errors.append(name + ": ready_for_migrate on a DMS path needs a verified DMS " + side + " endpoint test (a connectivity_checks row of kind dms_connection that is required and verified)")
        pilot_state = _pilot_state(_dict(r.get("pilot")))
        if pilot_state == "missing":
            errors.append(name + ": ready_for_migrate on a DMS path needs pilot verified, a Decision 9 skip (pilot.ran false, status not checked, a reason), or the pilot deferred to Migrate (the same, with pilot.deferred_to migrate)")
        elif pilot_state == "skipped":
            errors.extend(_pilot_skip_errors(_dict(r.get("pilot")), _dict(inventory), name))
    return errors
def _check_mobilize(r: dict, side: dict, name: str, paths: dict) -> list:
    errors = []
    prefs = _dict(side.get("preferences"))
    inventory = _dict(side.get("inventory"))
    decisions = _dict(prefs.get("decisions"))
    replication = _dict(_dict(r.get("decisions")).get("replication"))
    method = replication.get("method")
    if method not in M.RULE_ENUMS["mobilize"]["replication_method"]:
        errors.append(name + ": decisions.replication.method must be one of " + ", ".join(M.REPLICATION_METHODS))
    elif isinstance(decisions.get("path"), str) and method != decisions["path"]:
        errors.append(name + ": decisions.replication.method differs from decisions.path in preferences.json")
    recorded, expected = replication.get("dms"), decisions.get("dms")
    if method in ("online-dms", "hybrid") and not isinstance(recorded, dict):
        errors.append(name + ": decisions.replication.dms is required when the method is online-dms or hybrid")
    elif prefs and (isinstance(recorded, dict) or isinstance(expected, dict)) and recorded != expected:
        if isinstance(recorded, dict) and isinstance(expected, dict):
            keys = sorted(k for k in set(recorded) | set(expected) if recorded.get(k) != expected.get(k))
            detail = " (differs in: " + ", ".join(_seg(k) for k in keys) + ")"
        else:
            detail = ""
        errors.append(name + ": decisions.replication.dms differs from decisions.dms in preferences.json" + detail)
    schema = _dict(r.get("schema"))
    skipped = " ".join(_text(_dict(x).get("item")).lower().replace("_", " ") for x in _list(schema.get("skipped")))
    note = _text(schema.get("parity_difference_note"))
    expected_tables = _dict(inventory.get("objects")).get("tables")
    ready = _dict(r.get("verdict")).get("outcome") == "ready_for_migrate"
    for index, row in enumerate(_list(schema.get("parity"))):
        row = _dict(row)
        label = "schema.parity[" + str(index) + "]"
        if row.get("object") == "tables" and isinstance(expected_tables, int) and row.get("source") != expected_tables and not note:
            errors.append(name + ": " + label + " counts " + _show(row.get("source")) + " source tables but source-inventory.json lists " + str(expected_tables) + "; fix the count or explain it in parity_difference_note")
        if ready and row.get("source") != row.get("target"):
            if str(row.get("object", "")).replace("_", " ") not in skipped:
                errors.append(name + ": " + label + " (" + _show(row.get("object")) + ") differs between source and target and no skipped item covers it")
    exploratory = set()
    for index, check in enumerate(_list(r.get("connectivity_checks"))):
        required = _dict(check).get("required")
        if required is not None and not isinstance(required, bool):
            errors.append(name + ": connectivity_checks[" + str(index) + "].required must be true or false")
        elif required is False:
            exploratory.add(id(check))
    if ready:
        if _dict(_dict(r.get("decisions")).get("network_consent")).get("status") != M.STATUS_VERIFIED:
            errors.append(name + ": ready_for_migrate needs decisions.network_consent verified")
        errors.extend(_check_ready_evidence(r, method, name, inventory))
        for row in M.evidence_rows("mobilize", r):
            if row.get("status") == M.STATUS_FAILED and id(row) not in exploratory:
                errors.append(name + ": ready_for_migrate but " + paths.get(id(row), "a row") + " is failed")
    return errors


def _check_migrate(r: dict, side: dict, name: str, paths: dict) -> list:
    errors = []
    tables = [t for t in _list(r.get("tables")) if isinstance(t, dict)]
    expected = _dict(_dict(side.get("inventory")).get("objects")).get("tables")
    if isinstance(expected, int) and len(tables) != expected and not _text(r.get("counts_difference_note")):
        errors.append(name + ": tables lists " + str(len(tables)) + " tables but source-inventory.json lists " + str(expected) + "; fix the list or explain it in counts_difference_note")
    complete = _dict(r.get("verdict")).get("outcome") == "complete"
    allowed = M.RULE_ENUMS["migrate"]["dms_validation"]
    for table in tables:
        where = paths.get(id(table), "tables[?]") + " (" + _show(table.get("name")) + ")"
        validation = table.get("dms_validation")
        decoded = table.get("decoded")
        if validation not in allowed:
            errors.append(name + ": " + where + " dms_validation must be one of " + ", ".join(allowed))
        for key in ("source_md5", "target_md5"):
            value = table.get(key)
            if value not in (None, "") and not (isinstance(value, str) and MD5_RE.fullmatch(value)):
                errors.append(name + ": " + where + " " + key + " must be 8 to 32 hexadecimal characters (a full md5 or a prefix of it)")
        if validation in ("Mismatched records", "Suspended"):
            conclusion = _dict(decoded).get("conclusion")
            if conclusion not in M.SHAPE_ENUMS["migrate"]["conclusion"]:
                errors.append(name + ": " + where + " has DMS validation " + validation + " but no decoded conclusion; run the control query and record decoded.conclusion")
            elif complete and conclusion != "representation_difference":
                errors.append(name + ": " + where + " is decoded as " + conclusion + ", so the verdict cannot be complete")
        if complete and not M.table_matches(table):
            errors.append(name + ": " + where + " does not match (source and target counts and md5 must be equal), so the verdict cannot be complete")
        if complete and table.get("status") != M.STATUS_VERIFIED:
            errors.append(name + ": " + where + " is " + _show(table.get("status")) + ", so the verdict cannot be complete; every table row needs status verified")
    if complete:
        if not tables:
            errors.append(name + ": a complete verdict needs the tables list")
        steps = M.production_steps(r)
        if not steps:
            errors.append(name + ": a complete verdict needs cutover.steps")
        for step in steps:
            if step.get("status") != M.STATUS_VERIFIED:
                errors.append(name + ": cutover step " + _show(step.get("step")) + " is not verified, so the verdict cannot be complete")
        used = _dict(r.get("path")).get("used")
        mobilize = side.get("mobilize_results")
        if used in DMS_METHODS and not isinstance(mobilize, dict):
            errors.append(name + ": a complete verdict on a DMS path needs " + M.RESULTS_FILES["mobilize"] + " in the run folder as valid JSON, to check the pilot; the pilot is enforced at Migrate, so a missing or unreadable file is an error")
        elif used in DMS_METHODS and _pilot_state(_dict(mobilize.get("pilot"))) == "deferred":
            errors.append(name + ": a complete verdict on a DMS path needs the pilot load recorded: pilot in " + M.RESULTS_FILES["mobilize"] + " is still deferred to Migrate; run the pilot subset load (Path 3) and record pilot verified")
        app = _dict(r.get("application"))
        if _dict(app.get("refactor")).get("status") not in RECORDED_STATUSES:
            errors.append(name + ": a complete verdict needs application.refactor recorded as verified or not verified live with a reason")
        preview = _dict(app.get("preview"))
        preview_recorded = preview.get("status") in RECORDED_STATUSES or _dict(preview.get("constraint_error")).get("status") in RECORDED_STATUSES
        connection_step = any(s.get("status") == M.STATUS_VERIFIED and CONNECTION_STEP_RE.search(_text(s.get("step"))) for s in steps)
        if not preview_recorded and not connection_step:
            errors.append(name + ": a complete verdict needs application.preview recorded as verified or not verified live, or a verified connection test in cutover.steps")
        if _dict(r.get("stabilization")).get("status") not in M.RULE_ENUMS["migrate"]["stabilization_status"]:
            errors.append(name + ": a complete verdict needs stabilization.status (" + ", ".join(M.RULE_ENUMS["migrate"]["stabilization_status"]) + ")")
        # source_cleanup and incidents rows are exempt: a failed cleanup item or a recovered incident can stand next to a complete cutover.
        exempt = {id(x) for key in ("source_cleanup", "incidents") for x in _list(r.get(key))}
        for row in M.evidence_rows("migrate", r):
            if row.get("status") == M.STATUS_FAILED and id(row) not in exempt:
                errors.append(name + ": " + paths.get(id(row), "a row") + " is failed, so the verdict cannot be complete; use not_complete, or fix it and record the recovery")
    if _dict(r.get("verdict")).get("outcome") == "rolled_back":
        rollback = _dict(r.get("rollback"))
        steps = [s for s in _list(_dict(r.get("cutover")).get("steps")) if isinstance(s, dict)]
        verified = _dict(rollback.get("rehearsal")).get("status") == M.STATUS_VERIFIED or any(
            s.get("status") == M.STATUS_VERIFIED and ROLLBACK_STEP_RE.search(_text(s.get("step"))) for s in steps
        )
        if not verified:
            errors.append(name + ": a rolled_back verdict needs a verified rollback step or rollback.rehearsal verified")
    return errors


def _check_modernize(r: dict, side: dict, name: str, paths: dict) -> list:
    errors = []
    cost = _dict(r.get("cost"))
    plan = _dict(_dict(side.get("cost")).get("recommended")).get("monthly_total")
    estimate = cost.get("plan_estimate_monthly_usd")
    if V.is_number(plan) and estimate != plan:
        errors.append(name + ": cost.plan_estimate_monthly_usd (" + _show(estimate) + ") differs from recommended.monthly_total in cost-estimate.json (" + str(plan) + ")")
    status, observed = cost.get("status"), cost.get("observed_monthly_usd")
    if status not in M.RULE_ENUMS["modernize"]["cost_status"]:
        errors.append(name + ": cost.status must be one of " + ", ".join(M.RULE_ENUMS["modernize"]["cost_status"]))
    elif observed is None and status != "not measured":
        errors.append(name + ": cost.observed_monthly_usd is null, so cost.status must be not measured")
    elif observed is not None and status != "measured":
        errors.append(name + ": cost.observed_monthly_usd is recorded, so cost.status must be measured")
    if _dict(r.get("verdict")).get("outcome") in M.POSITIVE_OUTCOMES["modernize"]:
        for key in ("checklist", "decommission"):
            for index, row in enumerate(_list(r.get(key))):
                row = _dict(row)
                where = key + "[" + str(index) + "] (" + _show(row.get("item") or row.get("resource")) + ")"
                if row.get("status") == M.STATUS_FAILED:
                    errors.append(name + ": " + where + " is failed, so the verdict cannot be complete")
                if row.get("state") == "pending":
                    errors.append(name + ": " + where + " is still pending, so the verdict cannot be complete; finish it or defer it with a deferred_reason")
                if row.get("state") == "deferred" and not _text(row.get("deferred_reason")):
                    errors.append(name + ": " + where + " is deferred but has no deferred_reason")
    return errors


def _check_phase(stage: str, r: dict, side: dict, name: str, paths: dict) -> list:
    phases = _dict(_dict(side.get("phase")).get("phases"))
    outcome = _dict(r.get("verdict")).get("outcome")
    if phases.get(stage) == "completed" and outcome not in M.POSITIVE_OUTCOMES[stage]:
        return [
            name + ": .phase-status.json marks " + stage + " completed but the verdict is " + _show(outcome)
            + "; a completed phase needs " + " or ".join(M.POSITIVE_OUTCOMES[stage])
        ]
    return []


STAGE_CHECKS = {"mobilize": _check_mobilize, "migrate": _check_migrate, "modernize": _check_modernize}


def validate_results(stage: str, run_dir) -> list:
    """Errors for <stage>-results.json and its cross-artifact checks. Empty means pass."""
    if stage not in M.STAGES:
        return ["unknown stage; use one of " + ", ".join(M.STAGES)]
    run_dir = Path(run_dir)
    name = M.RESULTS_FILES[stage]
    path = run_dir / name
    try:
        text = _read_text(path)
    except OSError:
        return [name + " is missing in " + str(run_dir) + "; record the stage results first (record-stage-result.py)"]
    except UnicodeDecodeError:
        return [name + " is not valid UTF-8"]
    try:
        results = json.loads(text)
    except (ValueError, RecursionError) as exc:
        return [name + " is not valid JSON (" + type(exc).__name__ + ")"]
    if not isinstance(results, dict):
        return [name + " must hold a JSON object"]
    side = R.read_side_files(run_dir)
    if stage == "migrate":
        try:
            earlier = json.loads(_read_text(run_dir / M.RESULTS_FILES["mobilize"]))
        except (OSError, ValueError, RecursionError):
            earlier = None
        if isinstance(earlier, dict):
            side["mobilize_results"] = earlier
    paths = _paths(results)
    errors: list = []
    checks = [
        _check_basics, _check_evidence, _check_vocabulary,
        lambda *a: _check_secrets(*a, text=text),
        lambda s, *a: STAGE_CHECKS[s](*a),
        _check_phase,
    ]
    for check in checks:
        try:
            errors.extend(check(stage, results, side, name, paths))
        except Exception as exc:  # noqa: BLE001 - fail closed on malformed input
            errors.append(name + ": a check could not evaluate (" + type(exc).__name__ + "); the file has an unexpected shape")
    return errors


# --------------------------------------------------------------------------
# Report pair: checks
# --------------------------------------------------------------------------


def _numbers(text: str) -> Counter:
    return Counter(NUMBER_RE.findall(text))


def _html_checks(stage: str, html_text: str, name: str) -> tuple:
    """(errors, parsed body) for the HTML file."""
    errors: list = []
    builder = V.parse_html_checked(html_text)
    root = builder.root
    bodies = V.find_all(root, "body")
    body = bodies[0] if bodies else root
    ctx = SimpleNamespace(
        root=root, body=body, html=html_text, doctype=builder.doctype,
        unclosed=builder.unclosed, stray_end_tags=builder.stray_end_tags,
    )
    for check in (V.check_html_safety, V.check_visual_contract):
        errors.extend(name + ": " + m for m in check(ctx))
    title = M.PHASE_TITLES[stage]
    html_nodes = V.find_all(root, "html")
    if not re.fullmatch(r"[A-Za-z]{2,3}(?:-[A-Za-z0-9]{2,8})*", html_nodes[0].attrs.get("lang", "") if html_nodes else ""):
        errors.append(name + ": <html> must declare a valid lang attribute")
    titles = V.find_all(root, "title")
    if len(titles) != 1 or V.text_of(titles[0]) != title:
        errors.append(name + ': there must be exactly one <title>, and it must read "' + title + '"')
    h1s = V.find_all(body, "h1")
    if len(h1s) != 1 or V.text_of(h1s[0]) != title:
        errors.append(name + ': there must be exactly one <h1>, and it must read "' + title + '"')
    for tag in ("script", "link"):
        if any(n.tag == tag for n in V.walk(root)):
            errors.append(name + ": the report must not contain <" + tag + ">")
    previous = 0
    for heading in V.find_all(body):
        if re.fullmatch(r"h[1-6]", heading.tag):
            level = int(heading.tag[1])
            if previous and level > previous + 1:
                errors.append(name + ": heading skips from h" + str(previous) + " to h" + str(level))
            previous = level
    for index, table in enumerate(V.find_all(body, "table"), 1):
        if not V.find_all(table, "caption"):
            errors.append(name + ": table " + str(index) + " needs a <caption>")
        if any(th.attrs.get("scope") not in ("col", "row") for th in V.find_all(table, "th")):
            errors.append(name + ": table " + str(index) + ' header cells need scope="col" or scope="row"')
    sections = V.find_all(body, "section")
    ids = [s.attrs.get("id", "") for s in sections]
    expected = list(M.SECTION_IDS[stage])
    if ids != expected:
        missing = [i for i in expected if i not in ids]
        detail = " (missing: " + ", ".join(missing) + ")" if missing else ""
        errors.append(name + ": sections must be " + ", ".join(expected) + " in that order" + detail)
    for section in sections:
        sid = section.attrs.get("id", "")
        headings = V.find_all(section, "h2")
        want = M.SECTION_TITLES[stage].get(sid)
        if want is not None and (len(headings) != 1 or V.text_of(headings[0]) != want):
            errors.append(name + ': section "' + _seg(sid) + '" needs an <h2> that reads "' + want + '"')
    navs = [n for n in V.find_all(body, "nav") if n.attrs.get("id") == "toc"]
    if len(navs) != 1:
        errors.append(name + ": the report needs one nav with id toc")
    else:
        hrefs = [a.attrs.get("href", "") for a in V.find_all(navs[0], "a")]
        for href in hrefs:
            if not href.startswith("#") or href[1:] not in ids:
                errors.append(name + ": a contents link does not point at a section (" + _show(href) + ")")
        if [h[1:] for h in hrefs if h.startswith("#")] != ids:
            errors.append(name + ": the contents must link every section, in order")
    footers = V.find_all(body, "footer")
    if len(footers) != 1 or V.text_of(footers[0]) != M.FOOTER_TEXT:
        errors.append(name + ": the report needs one footer with the standard text")
    allowed = {"badge-status-" + re.sub(r"[^a-z0-9]+", "-", w).strip("-") for w in M.STATUS_WORDS}
    for span in V.find_all(body, "span"):
        for cls in span.classes():
            if cls.startswith("badge-status-") and cls not in allowed:
                errors.append(name + ": a status badge uses a word outside the four status words")
    return errors, body


def _markdown_checks(html_body, md: str, name: str, html_name: str) -> list:
    errors: list = []
    plain = V._md_without_code(md)
    if V.MD_TAG_RE.search(plain):
        errors.append(name + ": must not contain HTML tags")
    if V.MD_LINK_RE.search(plain):
        errors.append(name + ": must not contain Markdown links or images; backslash-escape [ and ] in recorded values")
    html_headings = [(int(n.tag[1]), V.text_of(n)) for n in V.find_all(html_body) if n.tag in ("h1", "h2", "h3")]
    if html_headings != V._md_headings(md):
        errors.append(name + ": headings (#, ##, ###) must match the h1, h2 and h3 text and order of " + html_name)
    md_tables = V._md_tables(md)
    html_tables = []
    for node in V.find_all(html_body, "table"):
        parsed = V.parse_table(node)
        html_tables.append(parsed)
    if len(md_tables) != len(html_tables):
        errors.append(name + ": has " + str(len(md_tables)) + " tables but " + html_name + " has " + str(len(html_tables)))
    else:
        for index, (table, twin) in enumerate(zip(html_tables, md_tables), 1):
            label = '"' + table["caption"] + '"'
            if [V._cell_key(h) for h in table["headers"]] != [V._cell_key(V._md_unescape(h)) for h in twin["headers"]]:
                errors.append(name + ": table " + label + " headers differ from " + html_name)
            elif len(table["rows"]) != len(twin["rows"]):
                errors.append(name + ": table " + label + " row count differs from " + html_name)
            else:
                for r, (a, b) in enumerate(zip(table["rows"], twin["rows"]), 1):
                    cells = [c for c in range(max(len(a), len(b))) if (V._cell_key(a[c]) if c < len(a) else "") != (V._cell_key(V._md_unescape(b[c])) if c < len(b) else "")]
                    if cells:
                        errors.append(name + ": table " + label + " row " + str(r) + " column " + str(cells[0] + 1) + " differs from " + html_name)
                        break
    flat = re.sub(r"(?m)^\d+\.\s", "", md)
    md_numbers = _numbers(V._strip_md(V._md_unescape(flat)))
    html_numbers = _numbers(V.rendered_text(html_body)[0])
    if md_numbers != html_numbers:
        diff = sorted((md_numbers - html_numbers) + (html_numbers - md_numbers))[:5]
        errors.append(name + ": figures differ from " + html_name + " (for example " + ", ".join(diff) + ")")
    return errors


def _text_checks(texts: dict, html_name: str, md_name: str, body) -> list:
    """Secrets on the raw files; wording on what a reader sees (the HTML text and the Markdown)."""
    errors: list = []
    page_text, boundaries = V.rendered_text(body)
    readable = {html_name: V._split_at(page_text, boundaries), md_name: [texts[md_name]]}
    for name, text in texts.items():
        errors.extend(V.scan_secrets(name, M.mask_secret_arn_names(text)))
    for name, pieces in readable.items():
        whole = "\n".join(pieces)
        if any(p.lower() in whole.lower() for p in M.BANNED_PHRASES):
            errors.append(name + ": holds a phrase that must not appear in a report")
        if any(V.find_ipv6_claim(piece) for piece in pieces):
            errors.append(name + ": makes a claim about IPv6 support that the skill does not make")
        if V.LABOUR_RE.search(whole):
            errors.append(name + ": holds a labour or staffing estimate, which reports never carry")
        if V.SLASH_DATE_RE.search(whole):
            errors.append(name + ": uses a slash date; use ISO 8601 (2026-05-12)")
    return errors


def validate_report(stage: str, run_dir, skill_base=None) -> list:
    """Errors for the report pair of one stage. Empty means pass."""
    if stage not in M.STAGES:
        return ["unknown stage; use one of " + ", ".join(M.STAGES)]
    run_dir = Path(run_dir)
    skill_base = Path(skill_base) if skill_base else SKILL_BASE
    html_name, md_name = M.REPORT_FILES[stage]
    texts: dict = {}
    errors: list = []
    for fname in (html_name, md_name):
        try:
            texts[fname] = _read_text(run_dir / fname)
        except OSError:
            errors.append(fname + " is missing in " + str(run_dir) + "; run render-stage-report.py")
        except UnicodeDecodeError:
            errors.append(fname + " is not valid UTF-8")
    if errors:
        return errors
    try:
        fresh_html, fresh_md, _ = R.render(stage, run_dir, skill_base)
    except R.RenderError as exc:
        errors.append("cannot render " + M.RESULTS_FILES[stage] + " to compare with the report: " + str(exc))
    except Exception as exc:  # noqa: BLE001 - malformed results must not crash the gate
        errors.append("cannot render " + M.RESULTS_FILES[stage] + " to compare with the report (" + type(exc).__name__ + ")")
    else:
        for fname, fresh in ((html_name, fresh_html), (md_name, fresh_md)):
            if texts[fname] != fresh:
                errors.append(
                    fname + " differs from a fresh render of " + M.RESULTS_FILES[stage]
                    + "; do not edit reports by hand, re-run render-stage-report.py"
                )
    try:
        html_errors, body = _html_checks(stage, texts[html_name], html_name)
        errors.extend(html_errors)
        errors.extend(_markdown_checks(body, texts[md_name], md_name, html_name))
        errors.extend(_text_checks(texts, html_name, md_name, body))
    except Exception as exc:  # noqa: BLE001 - fail closed
        errors.append("the report pair could not be checked (" + type(exc).__name__ + ")")
    return errors


def validate(stage: str, run_dir, results_only: bool = False) -> list:
    errors = validate_results(stage, run_dir)
    if not results_only:
        errors.extend(validate_report(stage, run_dir))
    return errors


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a Supabase migration stage report.")
    parser.add_argument("--stage", required=True, choices=list(M.STAGES))
    parser.add_argument("--migration-dir", required=True, help="the migration directory that holds <stage>-results.json")
    parser.add_argument("--results-only", action="store_true", help="check the results JSON only, not the report files")
    args = parser.parse_args(argv)
    try:
        if not Path(args.migration_dir).is_dir():
            errors = ["migration directory " + args.migration_dir + " does not exist"]
        else:
            errors = validate(args.stage, args.migration_dir, args.results_only)
    except Exception as exc:  # noqa: BLE001 - last resort: never show a traceback
        errors = ["internal error (" + type(exc).__name__ + ")"]
    if errors:
        print("REPORT_FAIL | stage=" + args.stage + " | errors=" + str(len(errors)), file=sys.stderr)
        for message in errors:
            print("  - " + message, file=sys.stderr)
        return 1
    mode = "results-only" if args.results_only else "strict"
    total = len(M.SECTION_IDS[args.stage])
    print("REPORT_OK | stage=" + args.stage + " | mode=" + mode + " | sections=" + ("n/a" if args.results_only else str(total) + "/" + str(total)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
