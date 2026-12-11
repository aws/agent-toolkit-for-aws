#!/usr/bin/env python3
"""Section builders for the stage reports (Mobilize, Migrate, Modernize).

build_sections(stage, results, ctx) returns [(section_id, [blocks])] for the stage.
Blocks are the plan report block kinds: ("verdict", text) ("meta", text) ("p", inline)
("h3", text) ("label", text) ("ul", [inline]) ("ol", [inline]) ("table", caption,
headers, rows, num columns) ("box", css extra, label, inline).
Inline parts are str, ("b", text), ("status", label) and ("code", text). Escaping
happens in the renderer; nothing here writes HTML or Markdown.

ctx holds read-only side data, all optional: inventory, preferences, phase, cost
(the parsed source-inventory.json, preferences.json, .phase-status.json and
cost-estimate.json). Same inputs, same blocks: no clock, no network.
Standard library only.
"""
from __future__ import annotations

import importlib.util
import sys
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _sibling(module_name: str, filename: str):
    module = sys.modules.get(module_name)
    if module is None:
        spec = importlib.util.spec_from_file_location(module_name, HERE / filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    return module


M = _sibling("stage_report_model", "stage-report-model.py")
P = _sibling("render_supabase_migration_plan", "render-supabase-migration-plan.py")
ws, dig, as_dict, as_list, is_number = P.ws, P.dig, P.as_dict, P.as_list, P.is_number
text_or, humanize, plain_number, PATH_LABELS = P.text_or, P.humanize, P.plain_number, P.PATH_LABELS
round_half_up = P.round_half_up

NOT_RECORDED = "Not recorded"
NO_RESULT = "No result recorded."
COST_HEADER = "Estimated monthly cost (USD)"
DMS_PATHS = ("online-dms", "hybrid")

VERDICT_LABELS = {
    "mobilize": {"ready_for_migrate": "Ready for Migrate", "blocked": "Blocked"},
    "migrate": {
        "complete": "Cutover complete",
        "not_complete": "Cutover not complete",
        "rolled_back": "Rolled back",
    },
    "modernize": {
        "complete": "Complete", "complete_with_deferred": "Complete with deferred items",
        "not_complete": "Not complete", "blocked": "Blocked",
    },
}
NEXT_STEPS = {
    "mobilize": {
        "ready_for_migrate": "Migrate is next.",
        "blocked": "Resolve the failed and open items before Migrate.",
    },
    "migrate": {
        "complete": "Modernize is next.",
        "not_complete": "Finish the remaining cutover steps and re-check the data.",
        "rolled_back": "Review the incidents and the rollback evidence before another attempt.",
    },
    "modernize": {
        "complete": "The migration is closed out.",
        "complete_with_deferred": "Complete the deferred items when their reasons clear.",
        "not_complete": "Finish the open checklist and decommission items.",
        "blocked": "Resolve the failed items.",
    },
}


# --------------------------------------------------------------------------
# Small builders
# --------------------------------------------------------------------------


def S(word: str) -> tuple:
    return ("status", word)


def C(text: object) -> tuple:
    return ("code", ws(text))


def plain(value: object, fallback: str = NOT_RECORDED) -> str:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return plain_number(value)
    return text_or(value, fallback)


def usd(value: object) -> str:
    """Dollars to the cent when the figure has cents, whole dollars otherwise. No rounding away of cents."""
    if isinstance(value, Decimal):
        amount = value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    elif is_number(value):
        amount = round_half_up(value, 2)
    else:
        return "Unknown"
    if amount == amount.to_integral_value():
        return "$" + str(int(amount))
    return ("-$" if amount < 0 else "$") + format(abs(amount), "f")


def value_cell(value: object) -> object:
    """A recorded value, or the plain words 'Not recorded' for an absent one."""
    if value is None or value == "" or value == []:
        return NOT_RECORDED
    if isinstance(value, list):
        return ", ".join(plain(v) for v in value)
    if isinstance(value, bool):
        return "yes" if value else "no"
    return plain(value)


def code_cell(value: object) -> object:
    text = text_or(value)
    return [C(text)] if text else NOT_RECORDED


def number_cell(value: object) -> str:
    return plain_number(value) if is_number(value) else NOT_RECORDED


def status_word(row: object) -> str:
    status = as_dict(row).get("status")
    return status if isinstance(status, str) and status in M.STATUS_WORDS else M.STATUS_NOT_CHECKED


def join_parts(segments: list, sep: str = " · ") -> list:
    out: list = []
    for index, segment in enumerate(segments):
        if index:
            out.append(sep)
        out.extend(segment)
    return out


def evidence_cell(row: object, bare: bool = False) -> list:
    """The status badge and the evidence text of one evidence-bearing row.

    bare=True shows only the badge when the row has no evidence text (incident rows
    carry a status but no source, because the incident text is the evidence).
    """
    r = as_dict(row)
    segments: list = []
    if text_or(r.get("source")):
        segments.append(["Source: ", C(r["source"])])
    if text_or(r.get("recorded_at")):
        segments.append(["Recorded " + ws(r["recorded_at"])])
    if text_or(r.get("reason")):
        segments.append(["Reason: " + ws(r["reason"])])
    if text_or(r.get("detail")):
        segments.append([ws(r["detail"])])
    if not segments:
        if bare:
            return [S(status_word(r))]
        segments.append([NO_RESULT])
    return [S(status_word(r)), " · "] + join_parts(segments)


def table(caption: str, headers: list, rows: list, nums: tuple = ()) -> tuple:
    return ("table", caption, headers, rows, nums)


def empty_table(caption: str, item: str, reason: object = None) -> tuple:
    """One Not checked row instead of an empty list, so no cell is ever empty."""
    return table(caption, ["Item", "Evidence"], [[item, [S(M.STATUS_NOT_CHECKED), " · Reason: " + plain(reason, NO_RESULT)]]])


def facts(caption: str, rows: list) -> tuple:
    return table(caption, ["Setting", "Value"], rows)


def rows_or_empty(caption: str, item: str, headers: list, rows: list, nums: tuple = (), reason: object = None) -> tuple:
    return table(caption, headers, rows, nums) if rows else empty_table(caption, item, reason)


# --------------------------------------------------------------------------
# Sections every stage shares
# --------------------------------------------------------------------------


def build_summary(stage: str, results: dict, ctx: dict) -> list:
    verdict = as_dict(results.get("verdict"))
    outcome = text_or(verdict.get("outcome"), "unknown")
    label = VERDICT_LABELS[stage].get(outcome, humanize(outcome))
    positive = outcome in M.POSITIVE_OUTCOMES[stage]
    counts = M.count_statuses(stage, results)
    rows = [
        ["Project", plain(results.get("project"))],
        ["Run ID", plain(results.get("run_id"))],
        ["Phase", stage.capitalize()],
        ["Generated at", plain(results.get("generated_at"))],
        ["Recorded times", "When each result was written to the results file"],
        ["Verdict", label],
        ["Open items", str(len(as_list(results.get("open_items"))))],
    ]
    if stage == "migrate":
        tables = [t for t in as_list(results.get("tables")) if isinstance(t, dict)]
        rows.append(["Tables matching", str(sum(1 for t in tables if M.table_matches(t))) + " of " + str(len(tables))])
        count_only = sum(1 for t in tables if M.table_state(t) == "counts only")
        if count_only:
            rows.append(["Tables compared by count only", str(count_only)])
    reason = text_or(verdict.get("reason"), NO_RESULT)
    next_step = NEXT_STEPS[stage].get(outcome, "Review the open items.")
    exploratory = sum(
        1 for c in as_list(results.get("connectivity_checks"))
        if isinstance(c, dict) and c.get("required") is False and c.get("status") == M.STATUS_FAILED
    )
    if stage == "mobilize" and exploratory:
        next_step += (
            " " + str(exploratory) + (" failed check is" if exploratory == 1 else " failed checks are")
            + " exploratory: it tried a route the plan does not use."
        )
    return [
        ("verdict", label),
        ("meta", reason),
        table("Report details", ["Field", "Value"], rows),
        table(
            "Evidence by status", ["Status", "Rows"],
            [[[S(word)], str(counts[word])] for word in M.STATUS_WORDS], (1,),
        ),
        ("box", "" if positive else " verdict-warning", "Next step:", next_step),
    ]


def build_incidents(stage: str, results: dict, ctx: dict) -> list:
    rows = []
    for item in as_list(results.get("incidents")):
        item = as_dict(item)
        rows.append([plain(item.get("at")), plain(item.get("what")), plain(item.get("recovery")), evidence_cell(item, bare=True)])
    if not rows:
        return [("p", "No incidents were recorded.")]
    return [table("Incidents", ["At", "What happened", "Recovery", "Evidence"], rows)]


def build_open_items(stage: str, results: dict, ctx: dict) -> list:
    items = [plain(i) for i in as_list(results.get("open_items")) if text_or(i)]
    return [("ul", items)] if items else [("p", "No open items were recorded.")]


# --------------------------------------------------------------------------
# Mobilize
# --------------------------------------------------------------------------

TABLE_STATES = {"match": "match", "no match": "no match", "counts only": "counts match, md5 not recorded"}
KIND_LABELS = {"ipv6": "IPv6", "dms_connection": "DMS connection", "control": "Control", "network": "Network", "other": "Other"}
LABEL_SOURCES = {"docs": "Aurora documentation", "fixed_list": "Fixed list", "cluster": "Target cluster"}


def dms_rows(replication: dict) -> list:
    """Data-driven: one row per recorded DMS field, so new fields extend the rows and not the code."""
    method = text_or(replication.get("method"))
    dms = replication.get("dms")
    if not isinstance(dms, dict) or not dms:
        return [["DMS settings", "Not applicable: the migration path is " + (method or "not recorded")]]
    rows = []
    for key, value in dms.items():
        if key == "reasons" and isinstance(value, dict):
            rows += [["DMS reason: " + humanize(k), plain(v)] for k, v in value.items()]
        elif not isinstance(value, (dict, list)):
            rows.append(["DMS " + humanize(key).lower(), plain(value)])
    return rows


def yes_no(value: object) -> str:
    return "yes" if value is True else ("no" if value is False else NOT_RECORDED)


def optional_target_rows(target: dict) -> list:
    """Rows for the optional cluster settings; a setting that was not recorded adds no row."""
    rows = []
    for key, label in (("data_api", "Data API"), ("encrypted", "Encrypted")):
        if key in target:
            rows.append([label, yes_no(target.get(key))])
    if "backup_retention_days" in target:
        rows.append(["Backup retention (days)", number_cell(target.get("backup_retention_days"))])
    if "admin_credentials_managed" in target:
        rows.append(["Admin credentials", "Managed in Secrets Manager" if target.get("admin_credentials_managed") is True else "Not managed in Secrets Manager"])
    for key, label in (("subnet_group", "Subnet group"), ("vpc_id", "VPC"), ("network_type", "Network type"), ("parameter_group", "Parameter group")):
        if key in target:
            rows.append([label, plain(target.get(key))])
    return rows


def build_decisions(stage: str, results: dict, ctx: dict) -> list:
    decisions = as_dict(results.get("decisions"))
    consent = as_dict(decisions.get("network_consent"))
    target = as_dict(decisions.get("target"))
    replication = as_dict(decisions.get("replication"))
    method = text_or(replication.get("method"))
    pause = target.get("auto_pause")
    target_rows = [
        ["Engine", plain(target.get("engine"))],
        ["Engine version", plain(target.get("engine_version"))],
        ["Region", plain(target.get("region"))],
        ["Capacity model", humanize(text_or(target.get("capacity_model"), NOT_RECORDED))],
        ["Minimum ACU", number_cell(target.get("min_acu"))],
        ["Maximum ACU", number_cell(target.get("max_acu"))],
        ["Automatic pause", "yes" if pause is True else ("no" if pause is False else NOT_RECORDED)],
        ["Pause after (seconds)", number_cell(target.get("auto_pause_seconds"))],
        ["Instance class", plain(target.get("instance_class"))],
    ]
    target_rows += optional_target_rows(target)
    extension_rows = []
    for ext in as_list(decisions.get("extensions")):
        ext = as_dict(ext)
        extension_rows.append([
            plain(ext.get("name")), humanize(plain(ext.get("label"))),
            LABEL_SOURCES.get(ext.get("label_source"), plain(ext.get("label_source"))),
            plain(ext.get("decision")), plain(ext.get("note"), "None"),
        ])
    replication_rows = [
        ["Method", PATH_LABELS.get(method, plain(method))],
        ["Reason", plain(replication.get("reason"))],
    ] + dms_rows(replication)
    blocks = [
        table("Network consent (Decision 0)", ["Decision", "Summary", "Evidence"],
              [["Network consent", plain(consent.get("summary")), evidence_cell(consent)]]),
        facts("Target database", target_rows),
        rows_or_empty(
            "Extension decisions", "Extension decisions",
            ["Extension", "Label", "Label source", "Decision", "Note"], extension_rows,
        ),
    ]
    check = as_dict(decisions.get("extension_check"))
    if check:
        blocks.append(facts("Extension check", [
            ["Extensions listed by the cluster", number_cell(check.get("rows_checked"))],
            ["Installed on the cluster", value_cell(as_list(check.get("installed")))],
            ["Evidence", evidence_cell(check)],
        ]))
    blocks.append(facts("Replication method", replication_rows))
    return blocks


def build_resources(stage: str, results: dict, ctx: dict) -> list:
    rows, delete_rows, costs = [], [], []
    for res in as_list(results.get("resources")):
        res = as_dict(res)
        cost = res.get("monthly_cost_usd")
        if is_number(cost):
            costs.append(cost)
        rows.append([
            plain(res.get("type")), plain(res.get("name")), plain(res.get("purpose")),
            humanize(plain(res.get("state"))),
            usd(cost) if is_number(cost) else NOT_RECORDED, plain(res.get("cost_basis")),
            evidence_cell(res),
        ])
        # Only a resource that still exists and has an ARN or a command can be deleted with one.
        if res.get("state") in ("created", "kept") and (text_or(res.get("arn")) or text_or(res.get("delete_command"))):
            delete_rows.append([plain(res.get("name")), code_cell(res.get("arn")), code_cell(res.get("delete_command"))])
    blocks: list = [("p", "Costs are estimated monthly figures in US dollars, not billed amounts.")]
    blocks.append(rows_or_empty(
        "Resources created, with estimated monthly cost", "Resources created",
        ["Type", "Name", "Purpose", "State", COST_HEADER, "Cost basis", "Evidence"], rows, (4,),
    ))
    if costs:
        total = sum((round_half_up(c, 2) for c in costs), round_half_up(0, 2))
        blocks.append(table(
            "Total of the resources with a recorded cost", ["Measure", COST_HEADER],
            [["Resources with a recorded cost (" + str(len(costs)) + " of " + str(len(rows)) + ")", usd(total)]], (1,),
        ))
    if delete_rows:
        blocks.append(table("How to delete each resource", ["Resource", "ARN", "Delete command"], delete_rows))
        missing = len([r for r in as_list(results.get("resources")) if isinstance(r, dict) and r.get("state") in ("created", "kept")]) - len(delete_rows)
        if missing > 0:
            blocks.append(("p", str(missing) + (" resource has" if missing == 1 else " resources have") + " no delete command recorded."))
    elif rows:
        blocks.append(("p", "No delete commands were recorded for the " + str(len(rows)) + " resources."))
    return blocks


def build_connectivity(stage: str, results: dict, ctx: dict) -> list:
    rows = []
    for check in as_list(results.get("connectivity_checks")):
        check = as_dict(check)
        kind = text_or(check.get("kind"))
        label = KIND_LABELS.get(kind) or humanize(kind or NOT_RECORDED)
        rows.append([plain(check.get("name")), label + (" (exploratory)" if check.get("required") is False else ""), evidence_cell(check)])
    return [rows_or_empty("Connectivity checks", "Connectivity checks", ["Check", "Kind", "Evidence"], rows)]


def build_schema(stage: str, results: dict, ctx: dict) -> list:
    schema = as_dict(results.get("schema"))
    parity = []
    for row in as_list(schema.get("parity")):
        row = as_dict(row)
        src, tgt = row.get("source"), row.get("target")
        same = is_number(src) and is_number(tgt) and src == tgt
        parity.append([
            humanize(plain(row.get("object"))), number_cell(src), number_cell(tgt), "match" if same else "no match",
        ])
    skipped = [
        [plain(as_dict(s).get("item")), plain(as_dict(s).get("reason"))] for s in as_list(schema.get("skipped"))
    ]
    blocks: list = [
        table("Schema applied", ["Method", "Evidence"], [[plain(schema.get("method")), evidence_cell(schema.get("applied"))]]),
        rows_or_empty("Object parity", "Parity counts", ["Object", "Source", "Target", "Match"], parity, (1, 2)),
    ]
    note = text_or(schema.get("parity_difference_note"))
    if note:
        blocks.append(("p", "Documented difference: " + note))
    if skipped:
        blocks.append(table("Skipped items", ["Item", "Reason"], skipped))
    else:
        blocks.append(("p", "No skipped items were recorded."))
    return blocks


def build_pilot(stage: str, results: dict, ctx: dict) -> list:
    pilot = as_dict(results.get("pilot"))
    if pilot.get("ran") is not True:
        return [empty_table("Pilot", "Pilot", pilot.get("reason") or "The pilot was not run.")]
    row = [
        plain(pilot.get("scope")), value_cell(as_list(pilot.get("tables"))),
        number_cell(pilot.get("duration_seconds")), evidence_cell(pilot),
    ]
    return [table("Pilot", ["Scope", "Tables", "Duration (seconds)", "Evidence"], [row], (2,))]


# --------------------------------------------------------------------------
# Migrate
# --------------------------------------------------------------------------


def build_path_timeline(stage: str, results: dict, ctx: dict) -> list:
    path = as_dict(results.get("path"))
    timeline = as_dict(results.get("timeline"))
    used = text_or(path.get("used"))
    lag = timeline.get("cdc_lag_seconds_at_cutover")
    rows = [
        ["Path", PATH_LABELS.get(used, plain(used))],
        ["Reason", plain(path.get("reason"))],
    ]
    if path.get("target_database"):
        rows.append(["Target database", plain(path.get("target_database"))])
    rehearsal = as_dict(path.get("rehearsal"))
    if rehearsal:
        method = text_or(rehearsal.get("method"))
        rows.append([
            "Rehearsal",
            PATH_LABELS.get(method, plain(method)) + " on " + plain(rehearsal.get("database")) + ": " + plain(rehearsal.get("note"), "no note"),
        ])
    rows += [
        ["Started at", value_cell(timeline.get("started_at"))],
        ["Load finished at", value_cell(timeline.get("load_finished_at"))],
        ["Change lag at cutover (seconds)", value_cell(lag)],
        ["Cutover at", value_cell(timeline.get("cutover_at"))],
    ]
    events = []
    for ev in as_list(timeline.get("events")):
        ev = as_dict(ev)
        events.append([plain(ev.get("label")), plain(ev.get("at")), number_cell(ev.get("seconds")), plain(ev.get("note"), "None")])
    return [
        facts("Path and recorded times", rows),
        rows_or_empty("Timing of the run", "Timing events", ["Event", "At", "Duration (seconds)", "Note"], events, (2,)),
    ]


def build_data_validation(stage: str, results: dict, ctx: dict) -> list:
    rows = []
    for t in as_list(results.get("tables")):
        t = as_dict(t)
        rows.append([
            plain(t.get("name")), number_cell(t.get("source_count")), number_cell(t.get("target_count")),
            code_cell(t.get("source_md5")), code_cell(t.get("target_md5")),
            TABLE_STATES[M.table_state(t)], plain(t.get("dms_validation")), evidence_cell(t),
        ])
    blocks: list = []
    method = text_or(results.get("counts_method"))
    blocks.append(("p", "Counts method: " + method if method else [S(M.STATUS_NOT_CHECKED), " Counts method not recorded."]))
    lengths = [len(t[k]) for t in as_list(results.get("tables")) if isinstance(t, dict) for k in ("source_md5", "target_md5")
               if isinstance(t.get(k), str) and t.get(k)]
    if lengths and min(lengths) < 32:
        blocks.append(("p", "Some md5 values are prefixes of the full hash (shortest: " + str(min(lengths)) + " characters), as recorded."))
    inv_tables = dig(ctx, "inventory", "objects", "tables")
    if is_number(inv_tables):
        blocks.append(("p", "Tables in the source inventory: " + plain_number(inv_tables) + "."))
    note = text_or(results.get("counts_difference_note"))
    if note:
        blocks.append(("p", "Documented difference: " + note))
    blocks.append(rows_or_empty(
        "Row counts and md5 per table", "Data validation",
        ["Table", "Source rows", "Target rows", "Source md5", "Target md5", "Match", "DMS validation", "Evidence"],
        rows, (1, 2),
    ))
    return blocks


def build_dms_validation(stage: str, results: dict, ctx: dict) -> list:
    tables = [as_dict(t) for t in as_list(results.get("tables"))]
    used = text_or(dig(results, "path", "used"))
    if not any(t.get("dms_validation") not in (None, "", "not applicable", "not recorded") for t in tables):
        return [table("DMS validation", ["Item", "Result"],
                      [["DMS validation", "Not applicable: the migration path is " + (used or "not recorded")]])]
    rows, decoded_rows = [], []
    for t in tables:
        raw_state = t.get("dms_validation")
        state = "Not recorded" if raw_state == "not recorded" else plain(raw_state)
        decoded = t.get("decoded")
        if isinstance(decoded, dict):
            conclusion = humanize(plain(decoded.get("conclusion")))
            decoded_rows.append([
                plain(t.get("name")), code_cell(decoded.get("control_query")), plain(decoded.get("source_lookup")),
                plain(decoded.get("target_lookup")), conclusion, number_cell(decoded.get("failed_rows")),
                value_cell(as_list(decoded.get("columns"))), plain(decoded.get("note"), "None"),
            ])
        elif state in ("Mismatched records", "Suspended"):
            conclusion = [S(M.STATUS_NOT_CHECKED), " Not decoded"]
        elif raw_state == "not recorded":
            conclusion = NOT_RECORDED
        else:
            conclusion = "No decoding needed"
        rows.append([plain(t.get("name")), state, conclusion])
    blocks = [table("DMS validation state per table", ["Table", "DMS validation", "Decoded conclusion"], rows)]
    if decoded_rows:
        blocks.append(table(
            "Decoded validation differences",
            ["Table", "Control query", "Source lookup", "Target lookup", "Conclusion", "Failed rows", "Columns", "Note"],
            decoded_rows, (5,),
        ))
    return blocks


def build_cdc_test(stage: str, results: dict, ctx: dict) -> list:
    cdc = as_dict(results.get("cdc_test"))
    if not cdc:
        return [empty_table("Change data capture test", "Change data capture test")]
    rows = [["Round trip", evidence_cell(cdc)]]
    for step in as_list(cdc.get("steps")):
        step = as_dict(step)
        rows.append([humanize(plain(step.get("op"))), evidence_cell(step)])
    return [table("Change data capture test", ["Step", "Evidence"], rows)]


def build_application(stage: str, results: dict, ctx: dict) -> list:
    app = as_dict(results.get("application"))
    preview = as_dict(app.get("preview"))
    rows = [
        ["Branch", value_cell(app.get("branch"))],
        ["Preview deployment name", value_cell(preview.get("url_name"))],
        ["Pages read", value_cell(preview.get("read_pages"))],
        ["Write actions", value_cell(preview.get("write_actions"))],
        ["Database role used", value_cell(preview.get("role_used"))],
    ]
    checks = [["Application refactor", evidence_cell(app.get("refactor"))]]
    if "status" in preview:
        checks.append(["Preview deployment", evidence_cell(preview)])
    checks.append(["Constraint error test", evidence_cell(preview.get("constraint_error"))])
    return [facts("Application and preview", rows), table("Application checks", ["Check", "Evidence"], checks)]


def build_cutover(stage: str, results: dict, ctx: dict) -> list:
    steps = [as_dict(s) for s in as_list(dig(results, "cutover", "steps"))]
    scoped = any(s.get("scope") == "rehearsal" for s in steps)
    rows = []
    for i, s in enumerate(steps, 1):
        row = [str(i), plain(s.get("step"))]
        if scoped:
            row.append("Rehearsal" if s.get("scope") == "rehearsal" else "Production")
        rows.append(row + [humanize(plain(s.get("state"))), evidence_cell(s)])
    blocks: list = []
    if steps:
        def verified(group: list) -> str:
            return str(sum(1 for s in group if status_word(s) == M.STATUS_VERIFIED)) + " of " + str(len(group))
        if scoped:
            practice = [s for s in steps if s.get("scope") == "rehearsal"]
            live = [s for s in steps if s.get("scope") != "rehearsal"]
            text = "Production cutover steps verified: " + verified(live) + ". Rehearsal steps verified: " + verified(practice) + "."
        else:
            text = "Cutover steps verified: " + verified(steps) + "."
        blocks.append(("p", text))
    headers = ["No.", "Step", "Scope", "State", "Evidence"] if scoped else ["No.", "Step", "State", "Evidence"]
    blocks.append(rows_or_empty("Cutover steps", "Cutover steps", headers, rows, (0,)))
    return blocks


def build_rollback(stage: str, results: dict, ctx: dict) -> list:
    rollback = as_dict(results.get("rollback"))
    stab = as_dict(results.get("stabilization"))
    rehearsed = rollback.get("rehearsed")
    return [
        facts("Rollback plan", [
            ["Plan", plain(rollback.get("plan"))],
            ["Rehearsed", "yes" if rehearsed is True else ("no" if rehearsed is False else NOT_RECORDED)],
        ]),
        table("Rollback rehearsal", ["Check", "Evidence"], [["Rehearsal", evidence_cell(rollback.get("rehearsal"))]]),
        facts("Stabilization window", [
            ["Status", humanize(plain(stab.get("status")))],
            ["Period (days)", number_cell(stab.get("period_days"))],
            ["Ends on", value_cell(stab.get("ends_on"))],
        ]),
    ]


def build_source_cleanup(stage: str, results: dict, ctx: dict) -> list:
    rows = []
    for item in as_list(results.get("source_cleanup")):
        item = as_dict(item)
        rows.append([plain(item.get("item")), plain(item.get("name")), humanize(plain(item.get("state"))), evidence_cell(item)])
    return [rows_or_empty("Source cleanup checklist", "Source cleanup", ["Item", "Name", "State", "Evidence"], rows)]


# --------------------------------------------------------------------------
# Modernize
# --------------------------------------------------------------------------


def build_checklist(stage: str, results: dict, ctx: dict) -> list:
    rows = []
    for item in as_list(results.get("checklist")):
        item = as_dict(item)
        state = text_or(item.get("state"))
        if state == "deferred":
            change = "Reason deferred: " + plain(item.get("deferred_reason"), "none recorded")
        else:
            change = plain(item.get("changed"), "No change recorded")
        rows.append([plain(item.get("label") or item.get("item")), humanize(plain(state)), change, evidence_cell(item)])
    return [rows_or_empty("Post-migration checklist", "Checklist", ["Item", "State", "Change or deferral", "Evidence"], rows)]


def cost_difference(plan_value: object, observed: object) -> str:
    if not (is_number(plan_value) and is_number(observed)):
        return "Not available until a bill period is measured"
    diff = observed - plan_value
    amount = usd(abs(diff))
    if amount == "$0":
        return "Same as the plan estimate"
    return amount + (" above" if diff > 0 else " below") + " the plan estimate"


def build_cost(stage: str, results: dict, ctx: dict) -> list:
    cost = as_dict(results.get("cost"))
    plan_value, observed = cost.get("plan_estimate_monthly_usd"), cost.get("observed_monthly_usd")
    basis = " ".join(x for x in (text_or(cost.get("observed_source")), text_or(cost.get("observed_period"))) if x)
    rows = [
        ["Plan estimate", usd(plan_value) if is_number(plan_value) else NOT_RECORDED, "cost-estimate.json recommended option"],
        ["Observed", usd(observed) if is_number(observed) else "not measured", basis or "No bill period read yet"],
        ["Difference", cost_difference(plan_value, observed), "Observed minus plan estimate"],
    ]
    return [
        ("p", "Figures are estimated monthly costs in US dollars. Observed cost stays \"not measured\" until a bill period is read."),
        table("Plan estimate and observed cost", ["Measure", COST_HEADER, "Basis"], rows, (1,)),
    ]


def build_decommission(stage: str, results: dict, ctx: dict) -> list:
    rows, commands, deferred = [], [], False
    for item in as_list(results.get("decommission")):
        item = as_dict(item)
        state = text_or(item.get("state"))
        detail = "Reason deferred: " + plain(item.get("deferred_reason"), "none recorded") if state == "deferred" else "None"
        rows.append([plain(item.get("resource")), humanize(plain(item.get("kind"))), humanize(plain(state)), detail, evidence_cell(item)])
        deferred = deferred or state == "deferred"
        if text_or(item.get("delete_command")):
            commands.append([plain(item.get("resource")), code_cell(item.get("delete_command"))])
    headers = ["Resource", "Kind", "State", "Detail", "Evidence"]
    if not deferred:
        # The Detail column only carries deferral reasons; without one it would repeat "None" on every row.
        headers.remove("Detail")
        rows = [row[:3] + row[4:] for row in rows]
    blocks = [rows_or_empty("Decommission list", "Decommission", headers, rows)]
    if commands:
        blocks.append(table("Delete commands (run only after you confirm)", ["Resource", "Delete command"], commands))
        missing = len(rows) - len(commands)
        if missing > 0:
            blocks.append(("p", str(missing) + (" item has" if missing == 1 else " items have") + " no delete command recorded."))
    elif rows:
        blocks.append(("p", "No delete commands were recorded for the " + str(len(rows)) + " items."))
    return blocks


BUILDERS = {
    "summary": build_summary,
    "incidents": build_incidents,
    "open-items": build_open_items,
    "decisions": build_decisions,
    "resources": build_resources,
    "connectivity": build_connectivity,
    "schema": build_schema,
    "pilot": build_pilot,
    "path-timeline": build_path_timeline,
    "data-validation": build_data_validation,
    "dms-validation": build_dms_validation,
    "cdc-test": build_cdc_test,
    "application": build_application,
    "cutover": build_cutover,
    "rollback": build_rollback,
    "source-cleanup": build_source_cleanup,
    "checklist": build_checklist,
    "cost": build_cost,
    "decommission": build_decommission,
}


def build_sections(stage: str, results: dict, ctx: dict | None = None) -> list:
    """[(section_id, blocks)] in the stage's fixed order."""
    if stage not in M.STAGES:
        raise ValueError("unknown stage: " + str(stage))
    results = as_dict(results)
    ctx = as_dict(ctx)
    return [(sid, BUILDERS[sid](stage, results, ctx)) for sid in M.SECTION_IDS[stage]]
