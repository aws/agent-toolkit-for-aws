"""Tests for the supabase-to-aws render helper (scripts/render-supabase-migration-plan.py).

The helper renders migration-plan.html and migration-plan.md from the Assess artifacts. The validator
stays the gate, so most tests render a set of inputs into a temporary directory and require
`REPORT_OK` from the validator in the matching mode. Every test works on copies; the checked-in
fixtures and the optional local sample are never written.
"""
from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
HELPER = SKILL_DIR / "scripts" / "render-supabase-migration-plan.py"
VALIDATOR = SKILL_DIR / "scripts" / "validate-supabase-migration-plan.py"
TEMPLATE = SKILL_DIR / "references" / "shared" / "report-template.md"
FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate"
FULL = FIXTURES / "after-plan-saved"
FAST = FIXTURES / "fast-path-confirmed"
FREE = FIXTURES / "free-plan"
# Optional: a local copy of a real run directory. The regression test below runs only when
# SUPABASE_PLAN_SAMPLE_DIR points at it.
_SAMPLE_DIR = os.environ.get("SUPABASE_PLAN_SAMPLE_DIR", "")
SAMPLE = Path(_SAMPLE_DIR) if _SAMPLE_DIR else None
INPUTS = (
    "source-inventory.json",
    "preferences.json",
    "cost-estimate.json",
    "decision-summary.md",
    ".phase-status.json",
)
OUTPUTS = ("migration-plan.html", "migration-plan.md")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


helper = _load("render_supabase_plan_helper", HELPER)
v = _load("validate_supabase_plan_for_render", VALIDATOR)


# --------------------------------------------------------------------------- helpers


def _stage(src: Path, tmp_path: Path, name: str) -> Path:
    """Only the five inputs, never the checked-in plan files."""
    dst = tmp_path / name
    dst.mkdir()
    for item in INPUTS:
        shutil.copy2(src / item, dst / item)
    return dst


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _json_edit(d: Path, name: str, fn) -> None:
    path = d / name
    data = json.loads(_read(path))
    fn(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _text_edit(d: Path, name: str, old: str, new: str) -> None:
    path = d / name
    text = _read(path)
    assert old in text, f"edit target not in {name}: {old!r}"
    path.write_text(text.replace(old, new, 1), encoding="utf-8")


def _render(d: Path, mode: str, capsys=None) -> int:
    code = helper.main(["--mode", mode, "--migration-dir", str(d)])
    if capsys is not None:
        capsys.readouterr()
    return code


def _validate(d: Path, mode: str) -> list[str]:
    return v.validate(d / "migration-plan.html", mode, d)


def _render_ok(d: Path, mode: str, capsys=None) -> tuple[str, str]:
    assert _render(d, mode, capsys) == 0
    assert _validate(d, mode) == []
    return _read(d / "migration-plan.html"), _read(d / "migration-plan.md")


def _section(html_text: str, sid: str) -> str:
    match = re.search(rf'<section id="{sid}">.*?</section>', html_text, re.S)
    assert match, sid
    return match.group(0)


def _fingerprints(d: Path) -> dict[str, str]:
    return {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(d.iterdir())}


# --------------------------------------------------------------------------- goldens and sample


@pytest.mark.parametrize("src, mode", [(FULL, "decision"), (FAST, "confirmed")])
def test_golden_inputs_render_to_report_ok(src: Path, mode: str, tmp_path: Path, capsys) -> None:
    d = _stage(src, tmp_path, "case")
    assert helper.main(["--mode", mode, "--migration-dir", str(d)]) == 0
    out = capsys.readouterr().out
    assert out.startswith("RENDERED ") and out.count("\n") == 1
    assert _validate(d, mode) == []


def test_golden_pair_covers_both_paths_and_both_modes(tmp_path: Path, capsys) -> None:
    full_html, full_md = _render_ok(_stage(FULL, tmp_path, "full"), "decision", capsys)
    fast_html, fast_md = _render_ok(_stage(FAST, tmp_path, "fast"), "confirmed", capsys)
    assert "Plan confirmed: no (pending your review)" in full_html and "Approver: not yet recorded" in full_html
    assert "Plan confirmed: yes" in fast_html and "Approver: Platform lead" in fast_html
    assert "Confirmed on: 2026-05-12" in fast_md
    assert "Mode: Full Path" in full_html and "Mode: Fast Path" in fast_html
    assert "Next step: Confirm to continue to Mobilize" in full_md
    assert "Next step: Plan confirmed. Mobilize is next." in fast_md


@pytest.mark.skipif(SAMPLE is None or not SAMPLE.is_dir(), reason="set SUPABASE_PLAN_SAMPLE_DIR to a local copy of a run directory to run this test")
def test_regression_copy_inputs_render_to_report_ok(tmp_path: Path, capsys) -> None:
    d = _stage(SAMPLE, tmp_path, "regression")
    # The copy was taken while Mobilize ran. The plan is validated at the moment it is approved, when
    # Mobilize is still pending, so only that state value is reset in this temporary copy.
    _json_edit(d, ".phase-status.json", lambda p: p["phases"].update(mobilize="pending"))
    html_text, md_text = _render_ok(d, "confirmed", capsys)
    assert "IPv6-only" in html_text
    for sid in ("migration-strategy", "network-plan"):
        assert "Dual-Stack" in _section(html_text, sid), sid
    rows = re.findall(r"<tr><td>", _section(html_text, "exec-risks"))
    assert 1 <= len(rows) <= 4
    first = re.search(r"<tbody>\s*<tr><td>(.*?)</td>", _section(html_text, "exec-risks"), re.S).group(1)
    assert "row-level security" in first.casefold()
    assert "Fast Path" in md_text


def test_inputs_are_not_modified(tmp_path: Path, capsys) -> None:
    d = _stage(FULL, tmp_path, "case")
    before = {name: hashlib.sha256((d / name).read_bytes()).hexdigest() for name in INPUTS}
    assert _render(d, "decision", capsys) == 0
    after = {name: hashlib.sha256((d / name).read_bytes()).hexdigest() for name in INPUTS}
    assert before == after
    assert sorted(p.name for p in d.iterdir()) == sorted(INPUTS + OUTPUTS)


# --------------------------------------------------------------------------- hostile values

SCRIPT_TAG = "<script>alert(1)</script>"
HOSTILE = SCRIPT_TAG + 'a|b`tick`&amp;"q" \'s\''


def _hostile(d: Path, payload: str = HOSTILE) -> None:
    def inventory(p: dict) -> None:
        p["project"]["ref"] = "ref" + payload
        if p.get("tables_without_pk"):
            p["tables_without_pk"][0]["table"] = "t1" + payload
        p["objects"]["dms_artifacts"] = [{"schema": "public", "table": "awsdms_" + payload}]
        bad = [e for e in p["extensions"] if e["aurora"] != "compatible"]
        if bad:
            bad[0]["name"] = "ext" + payload
        p["application"].update(framework="fw" + payload, hosting="host" + payload, driver="drv" + payload, pooler="pool" + payload)

    def prefs(p: dict) -> None:
        p["target"]["cluster"]["id"] = "cl" + payload
        p["assumptions"][0]["label"] = "label" + payload
        p["assumptions"][0]["value"] = "value" + payload
        p["features"]["auth"]["intent"] = "intent" + payload
        p["target"]["prior_migration_evidence"] = True

    _json_edit(d, "source-inventory.json", inventory)
    _json_edit(d, "preferences.json", prefs)
    path = d / "decision-summary.md"
    lines = _read(path).splitlines()
    for index, line in enumerate(lines):
        if line.startswith("| Target engine |"):
            lines[index] = line.rstrip(" |") + " Uses <b>bold</b> and `code` and a\\|b. |"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


@pytest.mark.parametrize("src, mode", [(FULL, "decision"), (FAST, "confirmed")])
def test_hostile_values_are_escaped_and_still_validate(src: Path, mode: str, tmp_path: Path, capsys) -> None:
    d = _stage(src, tmp_path, "case")
    _hostile(d)
    html_text, md_text = _render_ok(d, mode, capsys)
    assert SCRIPT_TAG not in html_text and "<script" not in html_text.casefold()
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert "&amp;amp;" in html_text and "&quot;q&quot;" in html_text and "&lt;b&gt;bold&lt;/b&gt;" in html_text
    # Markdown: no HTML tag outside code, the pipe and the backticks are escaped inside the cells.
    assert re.search(r"(?<!\\)<[A-Za-z/]", md_text) is None
    assert "a\\|b" in md_text and "\\`tick\\`" in md_text
    assert "<b>" not in md_text.replace("\\<b>", "")


# Markdown syntax that a database or user value must never turn into: a live link, an image that fetches a remote URL
# when the file is previewed, emphasis, an entity, a heading, a list item.
MD_PAYLOAD = "[click](javascript:alert(1)) ![x](http://evil/p.png) *bold* __u__ _em_ &amp; &#35; # not-a-heading"


@pytest.mark.parametrize("src, mode", [(FULL, "decision"), (FAST, "confirmed")])
def test_markdown_syntax_in_values_stays_literal_in_the_twin(src: Path, mode: str, tmp_path: Path, capsys) -> None:
    d = _stage(src, tmp_path, "case")
    _hostile(d, MD_PAYLOAD)
    html_text, md_text = _render_ok(d, mode, capsys)
    assert "[click](javascript:alert(1))" in html_text and 'href="javascript' not in html_text and "<img" not in html_text
    # no link, image, emphasis or entity survives as Markdown syntax (every one is backslash-escaped)
    assert re.search(r"(?<!\\)\]\(", md_text) is None and re.search(r"(?<!\\)!\[", md_text) is None
    assert re.search(r"(?<![\\*])\*[^*\s]", md_text) is None, "an unescaped asterisk opens emphasis"
    body = md_text.replace(helper.FOOTER_MD, "").replace("\\_", "")
    assert re.search(r"(?<![A-Za-z0-9])_|_(?![A-Za-z0-9])", body) is None, "an unescaped underscore can open emphasis"
    assert "\\[click\\]" in md_text and "\\!\\[x\\]" in md_text and "\\*bold\\*" in md_text
    assert "\\&amp;" in md_text and "\\&#35;" in md_text
    # a value that starts a paragraph or a list item cannot become a heading or a list marker
    assert helper.md_escape("# title") == "\\# title" and helper.md_escape("- item") == "\\- item"
    assert helper.md_escape("1. item") == "1\\. item" and helper.md_escape("> quote") == "\\> quote"
    assert helper.md_escape("snake_case_name") == "snake_case_name"
    assert helper.md_escape("a\\b") == "a\\\\b"


def test_validator_rejects_an_unescaped_link_or_image_in_the_twin(tmp_path: Path, capsys) -> None:
    d = _stage(FULL, tmp_path, "case")
    assert _render(d, "decision", capsys) == 0
    plan = d / "migration-plan.md"
    original = plan.read_text(encoding="utf-8")
    for payload in ("[click](http://evil/x)", "![x](http://evil/p.png)"):
        plan.write_text(original + "\n" + payload + "\n", encoding="utf-8")
        errors = _validate(d, "decision")
        assert any("Markdown links or images" in e for e in errors), (payload, errors)
    plan.write_text(original, encoding="utf-8")
    assert _validate(d, "decision") == []


# --------------------------------------------------------------------------- narrative follows the data


def _fast_with(tmp_path: Path, edits) -> Path:
    d = _stage(FAST, tmp_path, "case")
    edits(d)
    return d


def test_rls_disabled_adds_risk_row_and_the_two_open_items(tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        _json_edit(d, "source-inventory.json", lambda p: p["rls"].update(public_tables_without_rls=3))

    html_text, _ = _render_ok(_fast_with(tmp_path, edits), "confirmed", capsys)
    risks = _section(html_text, "exec-risks")
    assert "row-level security" in re.search(r"<tbody>\s*<tr><td>(.*?)</td>", risks, re.S).group(1).casefold()
    items = re.findall(r"<li>(.*?)</li>", _section(html_text, "exec-assumptions"), re.S)
    assert any("public key" in i and "row-level security" in i for i in items)
    assert any("server-side" in i and "application" in i for i in items)
    assert "Decision needed" in _section(html_text, "feature-audit")


def test_auto_pause_adds_q17_row_note_and_resume_risk(tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        def cost(c: dict) -> None:
            c["target"].update(auto_pause=True, awake_hours_per_month=308, awake_acu=1, acu_min=0)
            c["unit_rates"].append({"key": "acu_hour_savings_plan", "label": "Serverless v2 ACU-hour with Savings Plan", "rate": 0.1, "unit": "ACU-hr"})

        def prefs(p: dict) -> None:
            p["business"]["environment"] = "development"
            p["target"]["cluster"]["capacity"]["acu_min"] = 0

        _json_edit(d, "cost-estimate.json", cost)
        _json_edit(d, "preferences.json", prefs)

    html_text, md_text = _render_ok(_fast_with(tmp_path, edits), "confirmed", capsys)
    assert "308 awake hours per month at 1 ACU" in _section(html_text, "exec-assumptions")
    assert "Automatic pause: the first request after idle waits for a resume." in _section(html_text, "exec-costs")
    assert "resume" in _section(html_text, "exec-risks").casefold()
    assert "$0.10/ACU-hr" in md_text and "0 to 2 ACU" in md_text
    assert len(re.findall(r"<tr><td>", _section(html_text, "exec-risks"))) <= 4


def test_account_and_existing_resources_rows(tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        def prefs(p: dict) -> None:
            p["target"]["account"].update(environment="production", shared=False, acknowledged=True)
            p["target"]["prior_migration_evidence"] = True
            p["decisions"]["plan_verdict"]["conditions"] = ["Confirm the cutover window with the application owners"]

        _json_edit(d, "preferences.json", prefs)
        _json_edit(d, "source-inventory.json", lambda p: p["objects"].update(dms_artifacts=[{"schema": "public", "table": "awsdms_heartbeat"}]))

    html_text, _ = _render_ok(_fast_with(tmp_path, edits), "confirmed", capsys)
    target = _section(html_text, "target-config")
    assert "111122223333, production, shared with other teams: no, acknowledged by you" in target
    assert "inventory-svc-aurora-old" in target and "earlier migration" in target
    items = re.findall(r"<li>(.*?)</li>", _section(html_text, "exec-assumptions"), re.S)
    assert any("inventory-svc-aurora-old" in i for i in items)
    assert any("awsdms" in i and "excluded" in i for i in items)


NOT_CHECKED = "Not checked: the existing-resources check (PF7) did not run."
EARLIER_MIGRATION = "points to an earlier migration of this database"
E2E_SCENARIO = FIXTURES.parent / "supabase-e2e-scenario" / "vercel-dev-prior-migration"


def _without_pf7(p: dict) -> None:
    p["target"].pop("existing_resources", None)
    p["target"].pop("prior_migration_evidence", None)


def test_pf7_skipped_renders_the_not_checked_row(tmp_path: Path, capsys) -> None:
    d = _fast_with(tmp_path, lambda d: _json_edit(d, "preferences.json", _without_pf7))
    html_text, md_text = _render_ok(d, "confirmed", capsys)
    target = _section(html_text, "target-config")
    assert "Existing resources found" in target and NOT_CHECKED in target
    assert "| Existing resources found | " + NOT_CHECKED + " |" in md_text
    assert EARLIER_MIGRATION not in target
    assert "Existing resources were found" not in _section(html_text, "exec-assumptions")


def test_pf7_skipped_with_prior_migration_evidence_keeps_the_sentence(tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        def prefs(p: dict) -> None:
            _without_pf7(p)
            p["target"]["prior_migration_evidence"] = True

        _json_edit(d, "preferences.json", prefs)
        _json_edit(d, "source-inventory.json", lambda p: p["objects"].update(dms_artifacts=[{"schema": "public", "table": "awsdms_heartbeat"}]))

    html_text, _ = _render_ok(_fast_with(tmp_path, edits), "confirmed", capsys)
    target = _section(html_text, "target-config")
    assert NOT_CHECKED in target and EARLIER_MIGRATION in target
    assert "Existing resources were found" not in _section(html_text, "exec-assumptions")


def test_existing_resources_list_still_renders_as_before(tmp_path: Path, capsys) -> None:
    full_html, _ = _render_ok(_stage(FULL, tmp_path, "full"), "decision", capsys)
    fast_html, _ = _render_ok(_stage(FAST, tmp_path, "fast"), "confirmed", capsys)
    full_target, fast_target = _section(full_html, "target-config"), _section(fast_html, "target-config")
    assert "<td>Existing resources found</td><td>None found. " in full_target and NOT_CHECKED not in full_target
    assert "<td>Existing resources found</td><td>" in fast_target and NOT_CHECKED not in fast_target
    assert "inventory-svc-aurora-old" in fast_target


NO_INBOUND = "The Data API is reached over HTTPS, so the cluster needs no inbound rule."
SG_PHRASES = ("only from the application security group",)


def test_data_api_plan_says_no_inbound_rule(tmp_path: Path, capsys) -> None:
    d = _stage(E2E_SCENARIO, tmp_path, "e2e")
    html_text, md_text = _render_ok(d, "decision", capsys)
    network = _section(html_text, "network-plan")
    assert NO_INBOUND in network and "SSL is enforced on every connection." in network
    assert "opened only for an application host in the VPC, native replication, or DMS" in network
    for phrase in SG_PHRASES:
        assert phrase not in network and phrase not in md_text
    full_html, _ = _render_ok(_stage(FULL, tmp_path, "full"), "decision", capsys)
    full_network = _section(full_html, "network-plan")
    assert NO_INBOUND in full_network and SG_PHRASES[0] not in full_network
    assert "SSL is enforced on every connection." in full_network


def test_vpc_plan_keeps_the_security_group_sentence(tmp_path: Path, capsys) -> None:
    html_text, md_text = _render_ok(_stage(FAST, tmp_path, "fast"), "confirmed", capsys)
    network = _section(html_text, "network-plan")
    assert "Inbound port 5432 is allowed only from the application security group, and SSL is enforced on every connection." in network
    assert NO_INBOUND not in network and NO_INBOUND not in md_text


@pytest.mark.parametrize(
    ("source", "version", "sentence"),
    [
        ("docs", "17.6", "Labels are from the AWS documentation for Aurora PostgreSQL 17.6 and are checked again on the cluster at Mobilize."),
        ("fixed_list", None, "Labels come from a fixed list. The AWS documentation was not checked. The cluster is checked at Mobilize."),
        ("cluster", None, "Labels were confirmed on the cluster."),
    ],
)
def test_d11_row_says_which_source_decided_the_labels(source: str, version: str | None, sentence: str, tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        def inventory(p: dict) -> None:
            for ext in p["extensions"]:
                ext["aurora_source"] = source
                if version:
                    ext["aurora_doc_checked_version"] = version

        _json_edit(d, "source-inventory.json", inventory)

    html_text, md_text = _render_ok(_fast_with(tmp_path, edits), "confirmed", capsys)
    assert "3 compatible. " + sentence in _section(html_text, "source-inventory")
    assert "3 compatible. " + sentence in md_text


@pytest.mark.parametrize(
    "labels, expected",
    [
        ({"pgsodium": "unsupported"}, "8 compatible, 1 unsupported (pgsodium)"),
        ({"pgsodium": "needs_review"}, "8 compatible, 1 needs review (pgsodium)"),
        (
            {"pgsodium": "unsupported", "pgcrypto": "needs_review"},
            "7 compatible, 1 unsupported (pgsodium), 1 needs review (pgcrypto)",
        ),
        (
            {"pgsodium": "unsupported", "pgcrypto": "unsupported", "pg_trgm": "needs_review", "citext": "needs_review"},
            "5 compatible, 2 unsupported (pgcrypto, pgsodium), 2 need review (pg_trgm, citext)",
        ),
    ],
)
def test_d11_row_groups_extensions_by_label(labels: dict, expected: str, tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        def inventory(p: dict) -> None:
            for ext in p["extensions"]:
                if ext["name"] in labels:
                    ext["aurora"] = labels[ext["name"]]
                elif ext["name"] != "pgsodium":
                    ext["aurora"] = "compatible"

        _json_edit(d, "source-inventory.json", inventory)

    d = _stage(FULL, tmp_path, "case")
    edits(d)
    present = {e["name"] for e in json.loads(_read(d / "source-inventory.json"))["extensions"]}
    assert set(labels) <= present, set(labels) - present
    html_text, md_text = _render_ok(d, "decision", capsys)
    assert expected in _section(html_text, "source-inventory")
    assert expected in md_text
    if "unsupported" not in expected:
        assert "unsupported (" not in md_text.split("| D11 |")[1].split("\n")[0]
    if "needs review" not in expected and "need review" not in expected:
        assert "review (" not in md_text.split("| D11 |")[1].split("\n")[0]


def test_d11_row_is_unchanged_when_no_entry_has_a_source(tmp_path: Path, capsys) -> None:
    html_text, md_text = _render_ok(_fast_with(tmp_path, lambda d: None), "confirmed", capsys)
    inventory = _section(html_text, "source-inventory")
    assert "<td>3 compatible</td>" in inventory
    assert "| D11 | Extension compatibility with Aurora | 3 compatible |" in md_text
    assert "Labels " not in inventory


def test_pinned_minor_and_provisioned_capacity(tmp_path: Path, capsys) -> None:
    def edits(d: Path) -> None:
        def prefs(p: dict) -> None:
            p["target"]["cluster"]["version"] = "15.6"
            p["target"]["cluster"]["capacity"] = {"model": "provisioned", "instance_class": "db.r6g.large"}
            p["target"]["cluster"]["multi_az"] = False

        _json_edit(d, "preferences.json", prefs)

    html_text, _ = _render_ok(_fast_with(tmp_path, edits), "confirmed", capsys)
    target = _section(html_text, "target-config")
    assert "Aurora PostgreSQL 15.6 (pinned by you)" in target
    assert "Provisioned, db.r6g.large" in target and "Single instance, no standby" in target


@pytest.mark.parametrize(
    "old, new, phrase",
    [
        ("| Rollback strategy | Basic fallback |", "| Rollback strategy | Fall forward |", "reverse stream"),
        ("| Rollback strategy | Basic fallback |", "| Rollback strategy | Dual write |", "keeps writing to the source"),
        ("| Rollback strategy | Basic fallback |", "| Rollback strategy | Bidirectional replication |", "bidirectional stream"),
        ("| Rollback strategy | Basic fallback |", "| Rollback strategy | Hot standby promotion |", "Hot standby promotion"),
        ("| Cutover strategy | Maintenance window |", "| Cutover strategy | Rolling deployment |", "Promote the migration branch"),
        ("| Cutover strategy | Maintenance window |", "| Cutover strategy | Merge and deploy |", "triggers a production deploy"),
        ("| Cutover strategy | Maintenance window |", "| Cutover strategy | Connection string only |", "writer endpoint"),
        ("| Cutover strategy | Maintenance window |", "| Cutover strategy | Blue/green switch |", "(Blue/green switch)"),
    ],
)
def test_rollback_and_cutover_text_follow_the_stored_choice(old: str, new: str, phrase: str, tmp_path: Path, capsys) -> None:
    d = _fast_with(tmp_path, lambda d: _text_edit(d, "decision-summary.md", old, new))
    html_text, _ = _render_ok(d, "confirmed", capsys)
    section = "rollback-plan" if "Rollback" in new else "cutover-plan"
    assert phrase.casefold() in _section(html_text, section).casefold()
    assert new.split("|")[2].strip() in _section(html_text, section)


def test_online_path_cutover_has_the_replication_steps(tmp_path: Path, capsys) -> None:
    html_text, _ = _render_ok(_stage(FULL, tmp_path, "case"), "decision", capsys)
    cutover = _section(html_text, "cutover-plan")
    assert "replication lag is near zero" in cutover and "CUTOVER GATE" in cutover
    assert "Set up before cutover" in _section(html_text, "rollback-plan")


def test_unknown_current_cost_is_stated_not_anchored(tmp_path: Path, capsys) -> None:
    html_text, _ = _render_ok(_stage(FAST, tmp_path, "case"), "confirmed", capsys)
    costs = _section(html_text, "exec-costs")
    assert "Current Supabase cost is unknown" in costs and "supabase_monthly_current" not in html_text
    assert "Cannot be stated" in costs


# --------------------------------------------------------------------------- determinism and the CLI


def test_output_is_deterministic(tmp_path: Path, capsys) -> None:
    first = _stage(FULL, tmp_path, "one")
    second = _stage(FULL, tmp_path, "two")
    assert _render(first, "decision", capsys) == 0 and _render(second, "decision", capsys) == 0
    once = {name: (first / name).read_bytes() for name in OUTPUTS}
    assert once == {name: (second / name).read_bytes() for name in OUTPUTS}
    assert _render(first, "decision", capsys) == 0
    assert once == {name: (first / name).read_bytes() for name in OUTPUTS}
    assert not re.search(r"\b\d{2}:\d{2}:\d{2}\b", once["migration-plan.html"].decode("utf-8"))


def test_command_line_runs_as_a_program(tmp_path: Path) -> None:
    d = _stage(FAST, tmp_path, "case")
    done = subprocess.run(
        [sys.executable, str(HELPER), "--mode", "confirmed", "--migration-dir", str(d)],
        capture_output=True, text=True, check=False,
    )
    assert done.returncode == 0 and done.stdout.startswith("RENDERED ") and done.stderr == ""
    assert _validate(d, "confirmed") == []
    missing = subprocess.run(
        [sys.executable, str(HELPER), "--mode", "decision", "--migration-dir", str(tmp_path / "nope")],
        capture_output=True, text=True, check=False,
    )
    assert missing.returncode == 1 and missing.stdout == "" and len(missing.stderr.strip().splitlines()) == 1


@pytest.mark.parametrize("name", INPUTS)
def test_missing_input_exits_1_and_writes_nothing(name: str, tmp_path: Path, capsys) -> None:
    d = _stage(FULL, tmp_path, "case")
    (d / name).unlink()
    before = sorted(p.name for p in d.iterdir())
    assert helper.main(["--mode", "decision", "--migration-dir", str(d)]) == 1
    captured = capsys.readouterr()
    assert captured.out == "" and name in captured.err and len(captured.err.strip().splitlines()) == 1
    assert sorted(p.name for p in d.iterdir()) == before


def test_failure_leaves_existing_plan_files_untouched(tmp_path: Path, capsys) -> None:
    d = _stage(FULL, tmp_path, "case")
    for out in OUTPUTS:
        (d / out).write_text("earlier version\n", encoding="utf-8")
    (d / "cost-estimate.json").unlink()
    assert _render(d, "decision", capsys) == 1
    assert all(_read(d / out) == "earlier version\n" for out in OUTPUTS)
    assert sorted(p.name for p in d.iterdir()) == sorted(
        [n for n in INPUTS if n != "cost-estimate.json"] + list(OUTPUTS)
    )


@pytest.mark.parametrize(
    "mutate, reason",
    [
        (lambda d: (d / "preferences.json").write_text("{", encoding="utf-8"), "not valid JSON"),
        (lambda d: (d / "cost-estimate.json").write_text("[]", encoding="utf-8"), "JSON object"),
        (lambda d: _json_edit(d, "preferences.json", lambda p: p["decisions"].update(path="sideways")), "decisions.path"),
        (lambda d: _json_edit(d, "preferences.json", lambda p: p["metadata"]["questions_deferred"].append("Q99")), "Q99"),
        (lambda d: _text_edit(d, "decision-summary.md", "| Rollback strategy |", "| Rollback plan |"), "ten decisions"),
        (
            lambda d: _json_edit(d, "cost-estimate.json", lambda c: c["source"].update(current_monthly_source="dashboard")),
            "current_monthly_source must be one of mcp, user_stated, unknown",
        ),
    ],
)
def test_invalid_input_exits_1_with_one_line(mutate, reason: str, tmp_path: Path, capsys) -> None:
    d = _stage(FULL, tmp_path, "case")
    mutate(d)
    assert helper.main(["--mode", "decision", "--migration-dir", str(d)]) == 1
    err = capsys.readouterr().err
    assert reason in err and len(err.strip().splitlines()) == 1
    assert not any((d / out).exists() for out in OUTPUTS)


def test_confirmed_mode_needs_a_stamped_approval(tmp_path: Path, capsys) -> None:
    d = _stage(FULL, tmp_path, "case")
    assert helper.main(["--mode", "confirmed", "--migration-dir", str(d)]) == 1
    assert "plan_confirmed" in capsys.readouterr().err
    assert not any((d / out).exists() for out in OUTPUTS)
    _json_edit(d, "preferences.json", lambda p: p["decisions"].update(plan_confirmed=True, approval={"approver": "Ada", "confirmed_on": "2026-13-45"}))
    assert helper.main(["--mode", "confirmed", "--migration-dir", str(d)]) == 1
    assert "confirmed_on" in capsys.readouterr().err


# --------------------------------------------------------------------------- CSS from the template


def _skill_with_template(tmp_path: Path, template: str) -> Path:
    base = tmp_path / "skill"
    (base / "references" / "shared").mkdir(parents=True)
    (base / "references" / "shared" / "report-template.md").write_text(template, encoding="utf-8")
    return base


def test_css_comes_from_the_fenced_block_not_a_prose_mention(tmp_path: Path) -> None:
    template = (
        "Intro that mentions a <style>prose-rule { color: red; }</style> element in a sentence.\n\n"
        "```html\n<p>an html block without a style element</p>\n```\n\n"
        "```html\n<style>\n  body { color: #111111; }\n</style>\n```\n\n"
        "```html\n<style>\n  body { color: #222222; }\n</style>\n```\n"
    )
    css = helper.extract_css(_skill_with_template(tmp_path, template))
    assert css == "<style>\n  body { color: #111111; }\n</style>"
    assert "prose-rule" not in css


def test_the_shipped_template_yields_the_checked_css() -> None:
    css = helper.extract_css(SKILL_DIR)
    assert css.startswith("<style>") and css.endswith("</style>")
    for forbidden in ("var(", ":root"):
        assert forbidden not in css
    assert v._css_issues(re.sub(r"</?style>", "", css)) == []


@pytest.mark.parametrize(
    "block, label",
    [
        ("<style>\n  body { color: var(--ink); }\n</style>", "var()"),
        ("<style>\n  :root { --ink: #111111; }\n  body { color: #111111; }\n</style>", ":root"),
        ("<style>\n  body { --ink: #111111; }\n</style>", "custom property"),
    ],
)
def test_css_with_custom_properties_is_refused(block: str, label: str, tmp_path: Path, capsys) -> None:
    base = _skill_with_template(tmp_path, "```html\n" + block + "\n```\n")
    with pytest.raises(helper.RenderError, match="CSS"):
        helper.extract_css(base)
    d = _stage(FULL, tmp_path, "case")
    assert helper.main(["--mode", "decision", "--migration-dir", str(d), "--skill-base", str(base)]) == 1
    assert "CSS" in capsys.readouterr().err
    assert not any((d / out).exists() for out in OUTPUTS)


def test_template_without_a_style_block_or_file_is_refused(tmp_path: Path, capsys) -> None:
    base = _skill_with_template(tmp_path, "Only prose that mentions a <style> element.\n\n```html\n<p>x</p>\n```\n")
    d = _stage(FULL, tmp_path, "case")
    assert helper.main(["--mode", "decision", "--migration-dir", str(d), "--skill-base", str(base)]) == 1
    assert "no fenced html block" in capsys.readouterr().err
    empty = tmp_path / "empty"
    empty.mkdir()
    assert helper.main(["--mode", "decision", "--migration-dir", str(d), "--skill-base", str(empty)]) == 1
    assert "template missing" in capsys.readouterr().err
    assert not any((d / out).exists() for out in OUTPUTS)


# --------------------------------------------------------------------------- the script itself


def test_script_uses_only_the_standard_library_and_no_process_or_network_calls() -> None:
    tree = ast.parse(_read(HELPER))
    imported: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            imported.add(node.module.split(".")[0])
    assert imported, "the script imports nothing, which is not plausible"
    assert imported <= set(sys.stdlib_module_names), sorted(imported - set(sys.stdlib_module_names))
    banned = {"subprocess", "socket", "ssl", "http", "urllib", "ftplib", "smtplib", "asyncio", "multiprocessing", "ctypes"}
    assert not imported & banned, sorted(imported & banned)
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in {"system", "popen", "urlopen", "Popen"}:
            pytest.fail(f"process or network call: {node.attr}")
    text = _read(HELPER)
    assert text.startswith("#!/usr/bin/env python3")
    assert "from __future__ import annotations" in text


def test_script_is_not_hard_coded_to_a_project() -> None:
    text = _read(HELPER)
    for needle in (
        "example-app", "orders-app", "inventory-svc", "todo-app",
        "abcdefghijklmnopqrst", "tsrqponmlkjihgfedcba", "pgsodium", "supabase_vault", "audit_log", "event_queue",
        "awsdms_heartbeat", "111122223333",
    ):
        assert needle not in text, needle
    # A Supabase project reference is 20 lowercase letters. None may be written into the script.
    assert re.search(r"\b[a-z]{20}\b", text) is None


def test_script_has_no_backslash_inside_an_f_string_expression() -> None:
    """Python before 3.12 rejects a backslash in a replacement field, and the throwaway renderer used one."""
    tree = ast.parse(_read(HELPER))
    for node in ast.walk(tree):
        if isinstance(node, ast.JoinedStr):
            for part in node.values:
                if isinstance(part, ast.FormattedValue):
                    assert "\\" not in ast.unparse(part.value)


# --------------------------------------------------------------------------- agreement with the validator and the template


def test_titles_sections_and_decision_names_agree_with_the_validator() -> None:
    assert helper.REPORT_TITLE == v.REPORT_TITLE
    assert helper.SECTION_ORDER == v.SECTION_ORDER
    assert helper.SECTION_TITLES == v.SECTION_TITLES
    assert helper.DECISION_NAMES == v.DECISION_NAMES
    assert helper.FEATURE_ROWS == v.FEATURE_ROWS
    assert {k: helper.FEATURE_KEYS[k] for k in v.FEATURE_INVENTORY_KEY} == v.FEATURE_INVENTORY_KEY
    assert helper.PATH_LABELS == v.PATH_LABELS
    assert helper.MODE_LABELS == v.MODE_LABELS
    assert helper.PRICING_METHOD_LABELS == v.PRICING_METHOD_LABELS
    assert helper.RISK_HEADERS == v.RISK_HEADERS
    assert helper.MAX_RISK_ROWS == v.MAX_RISK_ROWS
    assert helper.ROUNDING_NOTE == v.ROUNDING_NOTE
    assert helper.AUTO_PAUSE_ASSUMPTION_ID == v.AUTO_PAUSE_ASSUMPTION_ID
    footer = helper.FOOTER_TEXT.casefold()
    assert all(phrase in footer for phrase in v.FOOTER_PHRASES)
    assert v.APPROVAL_EXPECTATION_NOTE in helper.APPROVAL_NOTE.casefold()
    assert v.ENGINE_MINOR_NOTE in helper.ENGINE_MINOR_NOTE.casefold()
    assert v.PRIOR_MIGRATION_PHRASE in helper.PRIOR_MIGRATION_SENTENCE
    assert all(word in helper.AUTO_PAUSE_NOTE.casefold() for word in v.AUTO_PAUSE_NOTE_WORDS)
    assert helper.ACCOUNT_LABELS.keys() == set(v.ACCOUNT_ENVIRONMENTS)
    assert helper.REPLACEMENT_FEATURES == v.REPLACEMENT_FEATURES


def test_template_and_helper_agree_on_titles_decisions_and_labels() -> None:
    template = _read(TEMPLATE)
    for sid in helper.SECTION_ORDER:
        assert f"`{sid}` | {helper.SECTION_TITLES[sid]} |" in template, sid
    for name in helper.DECISION_NAMES:
        assert f"`{name}`" in template, name
    for label in helper.PATH_LABELS.values():
        assert label in template, label
    assert helper.FOOTER_TEXT in template and helper.FOOTER_MD in template
    assert helper.ROUNDING_NOTE in template and helper.APPROVAL_NOTE in template
    assert helper.DUAL_STACK_SENTENCE.count("Dual-Stack") == 1 and "Dual-Stack" in template
    assert helper.IPV6_ONLINE_ROUTE_SENTENCE in template
    assert helper.IPV6_ONLINE_ROUTE_SENTENCE == v.IPV6_ONLINE_ROUTE_SENTENCE
    assert helper.NATIVE_REPLICATION_PATHS == v.NATIVE_REPLICATION_PATHS


def _ipv6_only_case(tmp_path: Path, path: str | None = None, ipv6_only: bool = True) -> Path:
    d = _stage(FULL, tmp_path, "case")
    _json_edit(d, "source-inventory.json", lambda i: i["connectivity"].update(ipv6_only=ipv6_only))
    if path is not None:
        _json_edit(d, "preferences.json", lambda p: p["decisions"].update(path=path))
    return d
@pytest.mark.parametrize("path", ["hybrid", "online-native-replication"])
def test_ipv6_only_native_paths_state_the_online_route_in_strategy_and_network(path: str, tmp_path: Path, capsys) -> None:
    html_text, md_text = _render_ok(_ipv6_only_case(tmp_path, path), "decision", capsys)
    for sid in ("migration-strategy", "network-plan"):
        section = _section(html_text, sid)
        assert section.count(helper.IPV6_ONLINE_ROUTE_SENTENCE) == 1, sid
        assert helper.DUAL_STACK_SENTENCE in section, sid
    assert md_text.count(helper.IPV6_ONLINE_ROUTE_SENTENCE) == 2
def test_ipv6_only_offline_path_has_no_online_route_sentence(tmp_path: Path, capsys) -> None:
    html_text, md_text = _render_ok(_ipv6_only_case(tmp_path, "offline"), "decision", capsys)
    assert helper.IPV6_ONLINE_ROUTE_SENTENCE not in html_text and helper.IPV6_ONLINE_ROUTE_SENTENCE not in md_text
    assert helper.DUAL_STACK_SENTENCE in md_text
def test_source_with_ipv4_has_no_online_route_sentence(tmp_path: Path, capsys) -> None:
    html_text, md_text = _render_ok(_ipv6_only_case(tmp_path, ipv6_only=False), "decision", capsys)
    assert helper.IPV6_ONLINE_ROUTE_SENTENCE not in html_text and helper.IPV6_ONLINE_ROUTE_SENTENCE not in md_text
    assert helper.DUAL_STACK_SENTENCE not in md_text
# --------------------------------------------------------------------------- current Supabase plan and monthly cost
def _cost_edit(tmp_path: Path, fn, src: Path = FULL) -> Path:
    d = _stage(src, tmp_path, "case")
    _json_edit(d, "cost-estimate.json", fn)
    return d


def test_free_plan_inputs_render_the_checked_in_golden(tmp_path: Path, capsys) -> None:
    d = _stage(FREE, tmp_path, "case")
    html_text, md_text = _render_ok(d, "confirmed", capsys)
    assert html_text == _read(FREE / "migration-plan.html") and md_text == _read(FREE / "migration-plan.md")
    for text in (html_text, md_text):
        assert helper.CURRENT_COST_SOURCE_LINES["mcp"] in text
        assert helper.ZERO_BASELINE_SENTENCE in text
        assert helper.FREE_PLAN_CHANGE_SENTENCES["always_on"] in text
        assert helper.FREE_PLAN_CHANGE_SENTENCES["auto_pause"] not in text
        assert "on Supabase today, so this migration adds cost." in text
        assert "as read through the Supabase MCP" in text
        assert "Adds cost" in text
    assert "against $0 on Supabase today, so this migration adds cost." in md_text
    assert "%" not in _section(html_text, "exec-costs") and "%" not in md_text


def test_free_plan_with_auto_pause_uses_the_other_variant(tmp_path: Path, capsys) -> None:
    d = _stage(FREE, tmp_path, "case")

    def cost(c: dict) -> None:
        c["target"].update(auto_pause=True, awake_hours_per_month=308, awake_acu=1, acu_min=0)
        c["unit_rates"].append({"key": "acu_hour_savings_plan", "label": "Serverless v2 ACU-hour with Savings Plan", "rate": 0.1, "unit": "ACU-hr"})

    def prefs(p: dict) -> None:
        p["business"]["environment"] = "development"
        p["target"]["cluster"]["capacity"]["acu_min"] = 0

    _json_edit(d, "cost-estimate.json", cost)
    _json_edit(d, "preferences.json", prefs)
    _, md_text = _render_ok(d, "confirmed", capsys)
    assert helper.FREE_PLAN_CHANGE_SENTENCES["auto_pause"] in md_text
    assert helper.FREE_PLAN_CHANGE_SENTENCES["always_on"] not in md_text


@pytest.mark.parametrize(
    "value, src",
    [("user_stated", FULL), ("unknown", FAST)],
)
def test_each_source_value_renders_its_line(value: str, src: Path, tmp_path: Path, capsys) -> None:
    d = _stage(src, tmp_path, "case")
    _json_edit(d, "cost-estimate.json", lambda c: c["source"].update(current_monthly_source=value))
    html_text, md_text = _render_ok(d, "decision" if src == FULL else "confirmed", capsys)
    line = helper.CURRENT_COST_SOURCE_LINES[value]
    assert line in _section(html_text, "exec-costs") and line in md_text
    assert md_text.count("Source of the Supabase figure:") == 1


def test_absent_source_renders_no_source_line_and_keeps_the_old_tail(tmp_path: Path, capsys) -> None:
    d = _cost_edit(tmp_path, lambda c: c["source"].pop("current_monthly_source", None))
    html_text, md_text = _render_ok(d, "decision", capsys)
    assert "Source of the Supabase figure" not in html_text and "Source of the Supabase figure" not in md_text
    assert "Supabase today: $55 estimated monthly, as you provided." in md_text
    assert "so this migration adds cost" not in md_text


def test_source_mcp_with_a_paid_plan_renders_no_free_paragraph(tmp_path: Path, capsys) -> None:
    def edit(c: dict) -> None:
        c["source"].update(plan="Pro", current_monthly_source="mcp")

    d = _cost_edit(tmp_path, edit)
    _json_edit(d, "preferences.json", lambda p: p["source"].update(current_monthly_source="mcp"))
    html_text, md_text = _render_ok(d, "decision", capsys)
    assert helper.CURRENT_COST_SOURCE_LINES["mcp"] in md_text
    assert "as read through the Supabase MCP" in md_text
    assert "Free project" not in md_text and helper.ZERO_BASELINE_SENTENCE not in md_text


def test_cost_sentences_are_shared_by_helper_validator_and_template() -> None:
    template = _read(TEMPLATE)
    assert helper.CURRENT_MONTHLY_SOURCES == v.CURRENT_MONTHLY_SOURCES == ("mcp", "user_stated", "unknown")
    assert helper.CURRENT_COST_SOURCE_LINES == v.CURRENT_COST_SOURCE_LINES
    assert helper.ZERO_BASELINE_SENTENCE == v.ZERO_BASELINE_SENTENCE
    assert helper.FREE_PLAN_CHANGE_SENTENCES == v.FREE_PLAN_CHANGE_SENTENCES
    for sentence in [helper.ZERO_BASELINE_SENTENCE, *helper.CURRENT_COST_SOURCE_LINES.values(), *helper.FREE_PLAN_CHANGE_SENTENCES.values()]:
        assert sentence in template, sentence


def test_rendered_headings_match_the_template_order(tmp_path: Path, capsys) -> None:
    html_text, md_text = _render_ok(_stage(FULL, tmp_path, "case"), "decision", capsys)
    h2 = re.findall(r"<h2>(.*?)</h2>", html_text)
    assert h2 == [helper.SECTION_TITLES[s] for s in helper.SECTION_ORDER]
    assert re.findall(r"^## (.*)$", md_text, re.M) == h2
    assert [sid for sid in re.findall(r'<section id="([^"]+)">', html_text)] == helper.SECTION_ORDER
    decision_rows = re.findall(r"<tr><td>(" + "|".join(re.escape(n) for n in helper.DECISION_NAMES) + r")</td>", html_text)
    assert decision_rows == helper.DECISION_NAMES
# --------------------------------------------------------------------------- Free plan spellings
FREE_PLAN_SPELLINGS = ["Free", "free", "  FREE ", "Free tier", "free plan", "Free  Plan"]
NOT_FREE_PLAN_SPELLINGS = ["Pro", "Team", "Freelance", "Free trial", "Pro (free credit)", None, ""]
@pytest.mark.parametrize("plan", FREE_PLAN_SPELLINGS)
def test_is_free_plan_accepts_the_free_spellings(plan) -> None:
    assert helper.is_free_plan(plan) is True
@pytest.mark.parametrize("plan", NOT_FREE_PLAN_SPELLINGS + [0, ["Free"], {"plan": "Free"}])
def test_is_free_plan_rejects_other_plans_and_non_strings(plan) -> None:
    assert helper.is_free_plan(plan) is False
@pytest.mark.parametrize("plan", FREE_PLAN_SPELLINGS)
def test_each_free_spelling_renders_the_free_paragraph_at_zero_baseline(plan: str, tmp_path: Path, capsys) -> None:
    d = _stage(FREE, tmp_path, "case")
    _json_edit(d, "cost-estimate.json", lambda c: c["source"].update(plan=plan))
    html_text, md_text = _render_ok(d, "confirmed", capsys)
    assert helper.FREE_PLAN_CHANGE_SENTENCES["always_on"] in html_text
    assert helper.FREE_PLAN_CHANGE_SENTENCES["always_on"] in md_text
@pytest.mark.parametrize("plan", [p for p in NOT_FREE_PLAN_SPELLINGS if isinstance(p, str) and p])
def test_other_plan_names_at_zero_baseline_render_no_free_paragraph(plan: str, tmp_path: Path, capsys) -> None:
    d = _stage(FREE, tmp_path, "case")
    _json_edit(d, "cost-estimate.json", lambda c: c["source"].update(plan=plan))
    html_text, md_text = _render_ok(d, "confirmed", capsys)
    assert helper.ZERO_BASELINE_SENTENCE in md_text
    assert "Free project has no automatic backups" not in html_text
    assert "Free project has no automatic backups" not in md_text
