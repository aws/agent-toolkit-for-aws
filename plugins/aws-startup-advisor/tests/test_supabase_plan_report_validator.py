"""Tests for the supabase-to-aws migration plan validator.

Covers the validator script (every check family has at least one failing
mutation), the golden reports, the contract registration, and the agreement
between report-template.md and the validator's constants.

The validator lives in the skill (so a standalone skill install carries it).
The tests live here because only this directory is collected by CI.
Every mutation runs on a copy of a golden fixture, never on the checked-in
files.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
SCRIPT = SKILL_DIR / "scripts" / "validate-supabase-migration-plan.py"
TEMPLATE = SKILL_DIR / "references" / "shared" / "report-template.md"
FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate"
FULL = FIXTURES / "after-plan-saved"
FAST = FIXTURES / "fast-path-confirmed"
FREE = FIXTURES / "free-plan"
GOLDENS = {"full": (FULL, "decision"), "fast": (FAST, "confirmed"), "free": (FREE, "confirmed")}


def _load():
    spec = importlib.util.spec_from_file_location("validate_supabase_plan", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["validate_supabase_plan"] = mod
    spec.loader.exec_module(mod)
    return mod


v = _load()


# --------------------------------------------------------------------------- helpers


def _copy(key: str, tmp_path: Path) -> tuple[Path, str]:
    src, mode = GOLDENS[key]
    dst = tmp_path / key
    shutil.copytree(src, dst)
    return dst, mode


def _run(d: Path, mode: str) -> list[str]:
    return v.validate(d / "migration-plan.html", mode, d)


def _read(p: Path) -> str:
    return p.read_text(encoding="utf-8")


def _write(p: Path, text: str) -> None:
    p.write_text(text, encoding="utf-8")


def html_sub(old: str, new: str):
    def apply(d: Path) -> None:
        p = d / "migration-plan.html"
        t = _read(p)
        assert old in t, f"mutation target not in HTML: {old!r}"
        _write(p, t.replace(old, new, 1))
    return apply


def md_sub(old: str, new: str):
    def apply(d: Path) -> None:
        p = d / "migration-plan.md"
        t = _read(p)
        assert old in t, f"mutation target not in Markdown: {old!r}"
        _write(p, t.replace(old, new, 1))
    return apply


def md_append(text: str):
    def apply(d: Path) -> None:
        p = d / "migration-plan.md"
        _write(p, _read(p) + "\n" + text + "\n")
    return apply


def file_sub(name: str, old: str, new: str):
    def apply(d: Path) -> None:
        p = d / name
        t = _read(p)
        assert old in t, f"mutation target not in {name}: {old!r}"
        _write(p, t.replace(old, new, 1))
    return apply


def _section_span(text: str, sid: str) -> tuple[int, int]:
    m = re.search(rf'<section id="{sid}">.*?</section>', text, re.S)
    assert m, f"section {sid} not found"
    return m.start(), m.end()


def section_sub(sid: str, old: str, new: str, *, all_: bool = False):
    def apply(d: Path) -> None:
        p = d / "migration-plan.html"
        t = _read(p)
        a, b = _section_span(t, sid)
        block = t[a:b]
        assert old in block, f"mutation target not in section {sid}: {old!r}"
        _write(p, t[:a] + block.replace(old, new, -1 if all_ else 1) + t[b:])
    return apply


def line_remove(sid: str, needle: str):
    """Remove the (single-line) element rows of a section that contain `needle`."""
    def apply(d: Path) -> None:
        p = d / "migration-plan.html"
        t = _read(p)
        a, b = _section_span(t, sid)
        lines = t[a:b].split("\n")
        kept = [ln for ln in lines if needle not in ln]
        assert len(kept) < len(lines), f"no line with {needle!r} in {sid}"
        _write(p, t[:a] + "\n".join(kept) + t[b:])
    return apply


def wrap_section(sid: str, before: str, after: str):
    def apply(d: Path) -> None:
        p = d / "migration-plan.html"
        t = _read(p)
        a, b = _section_span(t, sid)
        _write(p, t[:a] + before + t[a:b] + after + t[b:])
    return apply


def json_edit(name: str, fn):
    def apply(d: Path) -> None:
        p = d / name
        data = json.loads(_read(p))
        fn(data)
        _write(p, json.dumps(data, indent=2))
    return apply


def delete_file(name: str):
    def apply(d: Path) -> None:
        (d / name).unlink()
    return apply


def write_file(name: str, text: str):
    def apply(d: Path) -> None:
        _write(d / name, text)
    return apply


def _has(errors: list[str], fragment: str) -> bool:
    return any(fragment.lower() in e.lower() for e in errors)


def ipv6_claim_in_file(path: Path) -> bool:
    """Run find_ipv6_claim the way the validator does: rendered blocks for HTML,
    string values for JSON, hard line breaks for Python, soft-wrapped prose otherwise."""
    text = _read(path)
    if path.suffix == ".html":
        root = v.parse_html(text)
        bodies = v.find_all(root, "body")
        page, bounds = v.rendered_text(bodies[0] if bodies else root)
        return any(v.find_ipv6_claim(p) for p in v._split_at(page, bounds))
    if path.suffix == ".json":
        return any(v.find_ipv6_claim(s) for s in v._string_leaves(json.loads(text)))
    return v.find_ipv6_claim(text, soft_wrap=path.suffix != ".py")


def _option(data: dict, key: str) -> dict:
    return next(o for o in data["options"] if o["key"] == key)


# --------------------------------------------------------------------------- goldens


@pytest.mark.parametrize("key", ["full", "fast"])
def test_goldens_pass_in_their_mode(key, tmp_path):
    d, mode = _copy(key, tmp_path)
    assert _run(d, mode) == []


def test_checked_in_goldens_validate_in_place():
    for src, mode in GOLDENS.values():
        assert v.validate(src / "migration-plan.html", mode, src) == []


def test_goldens_are_self_contained():
    for src, _ in GOLDENS.values():
        html = _read(src / "migration-plan.html")
        assert "http://" not in html and "https://" not in html
        assert "<script" not in html.lower() and "<link" not in html.lower()


def test_golden_markdown_has_no_html():
    for src, _ in GOLDENS.values():
        assert not v.MD_TAG_RE.search(v._md_without_code(_read(src / "migration-plan.md")))


def test_wrong_mode_for_each_golden_is_rejected(tmp_path):
    d, _ = _copy("full", tmp_path)
    assert _has(_run(d, "confirmed"), "plan_confirmed must be true")
    d2, _ = _copy("fast", tmp_path)
    assert _has(_run(d2, "decision"), "phases.assess must not be completed")


def test_decision_mode_accepts_absent_run_mode(tmp_path):
    d, mode = _copy("full", tmp_path)
    json_edit(".phase-status.json", lambda s: s.pop("run_mode"))(d)
    assert _run(d, mode) == []


# --------------------------------------------------------------------------- failing mutations


def _swap_sections(d: Path) -> None:
    p = d / "migration-plan.html"
    t = _read(p)
    a1, b1 = _section_span(t, "source-inventory")
    a2, b2 = _section_span(t, "feature-audit")
    assert b1 < a2
    _write(p, t[:a1] + t[a2:b2] + t[b1:a2] + t[a1:b1] + t[b2:])


def _remove_nav(d: Path) -> None:
    p = d / "migration-plan.html"
    t = _read(p)
    new = re.sub(r'<nav class="toc".*?</nav>\n', "", t, flags=re.S)
    assert new != t
    _write(p, new)


def _move_nav_to_end(d: Path) -> None:
    p = d / "migration-plan.html"
    t = _read(p)
    m = re.search(r'<nav class="toc".*?</nav>\n', t, re.S)
    assert m
    t = t.replace(m.group(0), "")
    _write(p, t.replace("<footer>", m.group(0) + "<footer>", 1))


def _remove_style(d: Path) -> None:
    p = d / "migration-plan.html"
    t = _read(p)
    new = re.sub(r"<style>.*?</style>", "", t, flags=re.S)
    assert new != t
    _write(p, new)


def _drop_first_caption(d: Path) -> None:
    p = d / "migration-plan.html"
    t = _read(p)
    new = re.sub(r"<caption>.*?</caption>", "", t, count=1, flags=re.S)
    assert new != t
    _write(p, new)


def _empty_report(d: Path) -> None:
    _write(d / "migration-plan.html", "")


def _drop_open_items_heading(d: Path) -> None:
    html_sub("<h3>Open items</h3>", "<p>Open items</p>")(d)


# Secrets are built at runtime so the repository never holds a literal secret.
# The AWS documentation placeholder, kept off the dictionary line so a scanner does not pair it with a key-like name.
_BARE_40_CHAR_PLACEHOLDER = "wJalrXUtnFEMI/" + "K7MDENG/" + "bPxRfiCYEXAMPLEKEY"
SECRET_SAMPLES = {
    "aws-access-key-id": "AKIA" + "ABCDEFGHIJKLMNOP",
    "aws-temporary-key-id": "ASIA" + "ABCDEFGHIJKLMNOP",
    "aws-secret-access-key": "aws_secret" + "_access_key",
    "aws-session-token": "aws_session" + "_token",
    "private-key-block": "-----BEGIN " + "RSA PRIVATE KEY-----",
    "postgres-uri-with-password": "postgres" + "ql://app:" + "hunter22xx@db.example.com:5432/postgres",
    "jwt": "eyJ" + "hbGciOiJIUzI1NiJ9" + "." + "eyJzdWIiOiIxMjM0NTY3ODkw" + "." + "abcdefghijk",
    "supabase-secret-key": "sb_" + "secret_" + "abc123def456",
    "credential-like assignment": "pass" + "word = " + "correcthorsebattery",
    # Defect 10: other URI schemes, tokens, a bare key and the service role.
    "uri-with-password": "my" + "sql://app:" + "hunter22xx@db.example.com/app",
    "uri-with-password psycopg": "postgresql" + "+psycopg2://app:" + "hunter22xx@db.example.com/app",
    "github-token": "gh" + "p_" + "abcdefghijklmnopqrstuvwxyz0123456789",
    "slack-token": "xo" + "xb-" + "1234567890-abcdefghijkl",
    "bare-aws-secret-key-value": _BARE_40_CHAR_PLACEHOLDER,
    "credential-like assignment (service role key)": "service" + "_role key: " + "abcdefghijklmnopqrstuvwxyz",
    "credential-like assignment (secret)": "sec" + "ret = " + "abcdefghij12",
    "credential-like assignment (hyphenated password)": "pass" + "word = " + "correct-horse-battery",
}

# Wordings of the banned claim, built from split literals so the repository
# never holds a sentence that asserts it. Nine wordings: two old, seven new.
_AU = "Aur" + "ora"
_V6 = "IP" + "v6"
IPV6_WORDINGS = {
    "cannot-make": f"{_AU} can" + f"not make outbound {_V6} connections.",
    "does-not-support": f"{_AU} does " + f"not support outbound {_V6} connections.",
    "is-not-able": f"{_AU} is not " + f"able to make {_V6} connections out to the internet.",
    "cannot-originate": f"{_AU} can" + f"not originate {_V6} traffic.",
    "outbound-not-possible": f"Outbound {_V6} from {_AU} is not " + "possible.",
    "no-outbound": f"There is no outbound {_V6} on " + f"{_AU}.",
    "cannot-connect-over": f"{_AU} can" + f"not connect outbound over {_V6}.",
    "newline-split": f"{_AU} can" + f"not make\noutbound   {_V6} connections.",
    "confirmed-limitation": f"This is a confirmed limit" + f"ation of {_AU} with {_V6} sources.",
}

BANNED_IPV6 = "Aurora can" + "not make outbound " + "IPv6 connections"

DUAL_STACK_ONLY = "Online migration for an IPv6-only source is covered under Dual-Stack connectivity in the prerequisites reference."
def ipv6_only_with(*sentences: str, path: str | None = None):
    """Mark the source IPv6-only (optionally change the path) and add the sentences to Strategy and the twin."""
    def mutate(d: Path) -> None:
        def inventory(i: dict) -> None:
            i["connectivity"].update(ipv6_only=True)
        json_edit("source-inventory.json", inventory)(d)
        if path is not None:
            json_edit("preferences.json", lambda p: p["decisions"].update(path=path))(d)
        html = "".join(f"<p>{s}</p>" for s in sentences)
        section_sub("migration-strategy", "<h3>Decision table</h3>", f"{html}<h3>Decision table</h3>")(d)
        md_sub("### Decision table", "\n\n".join(sentences) + "\n\n### Decision table")(d)
    return mutate
CASES = [
    # ---- 1. inputs
    ("inputs-missing-markdown", "full", delete_file("migration-plan.md"), "migration-plan.md not found"),
    ("inputs-missing-cost", "full", delete_file("cost-estimate.json"), "cost-estimate.json not found"),
    ("inputs-missing-inventory", "full", delete_file("source-inventory.json"), "source-inventory.json not found"),
    ("inputs-missing-decision-summary", "full", delete_file("decision-summary.md"), "decision-summary.md not found"),
    ("inputs-corrupt-prefs", "full", write_file("preferences.json", "{"), "preferences.json is not valid JSON"),
    ("inputs-empty-report", "full", _empty_report, "input empty"),
    ("inputs-bad-path-mode", "full", json_edit("preferences.json", lambda p: p["decisions"].update(path_mode="sideways")), "path_mode"),
    ("inputs-bad-verdict", "full", json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(outcome="maybe")), "plan_verdict.outcome"),
    # ---- 2. sections
    ("sections-missing", "full", html_sub('<section id="network-plan">', '<section id="network-plan-x">'), 'missing section: <section id="network-plan">'),
    ("sections-duplicate", "full", html_sub('<section id="plan-approvals">', '<section id="exec-risks">'), "duplicate section"),
    ("sections-reordered", "full", _swap_sections, "section order"),
    ("sections-in-template", "full", wrap_section("rollback-plan", "<template>", "</template>"), 'missing section: <section id="rollback-plan">'),
    ("sections-in-comment", "full", wrap_section("rollback-plan", "<!--", "-->"), 'missing section: <section id="rollback-plan">'),
    ("sections-wrong-title", "full", html_sub("<h2>Top Risks</h2>", "<h2>Risks</h2>"), 'must be "Top Risks"'),
    ("sections-numbered-heading", "full", html_sub("<h2>Rollback Plan</h2>", "<h2>Section 9: Rollback Plan</h2>"), '"Section N"'),
    # ---- 3. contents list
    ("toc-missing", "full", _remove_nav, "exactly one <nav"),
    ("toc-misplaced", "full", _move_nav_to_end, "must come before the source-inventory"),
    ("toc-broken-link", "full", html_sub('href="#exec-risks"', 'href="#nowhere"'), "does not resolve"),
    ("toc-missing-link", "full", html_sub('<a href="#cutover-plan">Cutover Plan</a>\n', ""), 'does not link to section "cutover-plan"'),
    # ---- 4. verdict
    ("verdict-wrong-headline", "full", html_sub('<p class="verdict-headline">Proceed with conditions</p>', '<p class="verdict-headline">Proceed</p>'), "does not match"),
    ("verdict-badge", "full", html_sub('class="verdict-headline"', 'class="verdict-headline badge-verdict-go"'), "badge-verdict"),
    ("verdict-missing-condition", "full", line_remove("decision-summary", "pgsodium"), "plan condition"),
    ("verdict-missing-aurora-condition", "full", line_remove("decision-summary", "average ACU use"), "Aurora option condition"),
    ("verdict-missing-flip", "full", line_remove("decision-summary", "pgsodium turns out"), "would-change"),
    ("verdict-missing-h3", "full", html_sub("<h3>Conditions</h3>", "<p>Conditions</p>"), "<h3>Conditions</h3>"),
    ("verdict-wrong-meta", "full", html_sub("Mode: Full Path", "Mode: Fast Path"), "verdict-meta"),
    ("verdict-go-with-conditions", "full", json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(outcome="go")), "means no conditions"),
    ("verdict-conditional-without-conditions", "fast", json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(conditions=[])), "needs at least one condition"),
    # ---- 5. cost anchors
    ("anchors-figure-off-by-one", "full", html_sub('data-cost-key="aurora_monthly_recommended">$97</strong> for', 'data-cost-key="aurora_monthly_recommended">$98</strong> for'), "cost figure mismatch"),
    ("anchors-missing-required", "full", html_sub('<span data-cost-key="option_monthly_serverless_v2">', "<span>"), 'missing data-cost-key="option_monthly_serverless_v2"'),
    ("anchors-hidden-does-not-count", "full", html_sub('<span data-cost-key="option_monthly_provisioned_ri_1yr">', '<span hidden data-cost-key="option_monthly_provisioned_ri_1yr">'), 'missing data-cost-key="option_monthly_provisioned_ri_1yr"'),
    ("anchors-unknown-key", "full", html_sub('data-cost-key="option_pct_serverless_v2"', 'data-cost-key="bogus_key"'), "unknown data-cost-key"),
    ("anchors-pct-mismatch", "full", html_sub('data-cost-key="option_pct_serverless_v2">+76%', 'data-cost-key="option_pct_serverless_v2">+77%'), "cost figure mismatch"),
    ("anchors-no-dollar", "full", html_sub('data-cost-key="option_monthly_serverless_v2">$97', 'data-cost-key="option_monthly_serverless_v2">about ninety'), "renders no dollar amount"),
    ("anchors-current-cost-unknown-but-rendered", "full", json_edit("cost-estimate.json", lambda c: c["source"].update(current_monthly=None, current_monthly_status="unknown")), "supabase_monthly_current"),
    ("anchors-option-row-figure", "full", section_sub("exec-costs", '<td class="num">$106</td><td class="num">$9</td>', '<td class="num">$107</td><td class="num">$9</td>'), "monthly_compute"),
    ("anchors-component-row-figure", "full", section_sub("exec-costs", '<span data-cost-key="component_compute_aurora">$88</span>', '<span>$89</span>'), "aurora_monthly"),
    # ---- 6. unsourced dollars
    ("dollars-html", "full", section_sub("exec-costs", "</ul>", "</ul><p>Savings of $999 estimated monthly.</p>"), "not a figure in the cost estimate"),
    ("dollars-markdown", "full", md_append("Extra spend of $999 each month."), "Markdown shows"),
    # ---- 7. labels
    ("labels-no-estimate-word", "full", html_sub("Estimated monthly Aurora cost:", "Aurora cost:"), '"estimated monthly"'),
    ("labels-pricing-date", "full", html_sub("as of 2026-05-12", "as of 2026-05-13"), "Pricing source:"),
    ("labels-pricing-line-missing", "full", section_sub("exec-costs", "<p>Pricing source: AWS Pricing MCP server, live, as of 2026-05-12</p>", ""), "Pricing source:"),
    ("labels-option-missing", "full", section_sub("exec-costs", "<td>Provisioned On-Demand</td>", "<td>On-Demand</td>"), "does not show the option"),
    ("labels-rationale-missing", "full", section_sub("exec-costs", "No commitment, and capacity follows", "Capacity follows"), "rationale"),
    ("labels-driver-missing", "full", line_remove("exec-costs", "Private networking inside a VPC"), "cost driver"),
    ("labels-replacement-missing", "full", section_sub("exec-costs", "Amazon Cognito", "the identity service"), "replacement service"),
    ("labels-estimate-status-needs-line", "full", json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(status="estimate")), "Pricing source:"),
    # ---- 8. currency
    ("currency-cents", "full", section_sub("exec-costs", '<td class="num">$97</td><td>Database cluster only', '<td class="num">$97.40</td><td>Database cluster only'), "currency formatting"),
    # ---- 9. cost file consistency
    ("cost-total-not-sum", "full", json_edit("cost-estimate.json", lambda c: _option(c, "serverless_v2").update(monthly_total=100)), "not compute plus non-compute"),
    ("cost-recommended-differs", "full", json_edit("cost-estimate.json", lambda c: c["recommended"].update(monthly_total=98)), "differs from the keyed option"),
    ("cost-duplicate-option", "full", json_edit("cost-estimate.json", lambda c: c["options"][1].update(key=c["options"][0]["key"])), "six option keys"),
    ("cost-option-order", "full", json_edit("cost-estimate.json", lambda c: c["options"].insert(0, c["options"].pop(1))), "documented order"),
    ("cost-unknown-status-mismatch", "full", json_edit("cost-estimate.json", lambda c: c["source"].update(current_monthly_status="unknown")), "if and only if"),
    ("cost-pct-with-null-current", "fast", json_edit("cost-estimate.json", lambda c: _option(c, "serverless_v2").update(vs_source_pct=5)), "vs_source_pct must be null"),
    ("cost-costs-more-without-drivers", "fast", json_edit("cost-estimate.json", lambda c: c["interpretation"].update(aurora_costs_more=True)), "drivers is empty"),
    ("dms-artifact-open-item-missing", "full", html_sub("<li>1 table named awsdms_heartbeat was left by an earlier DMS task and is excluded from the copy and from the table counts.</li>\n", ""), "names awsdms"),
    ("dms-artifact-open-item-without-exclusion", "full", html_sub("is excluded from the copy and from the table counts.</li>", "was seen.</li>"), "names awsdms"),
    ("dms-artifact-added-to-fast-golden", "fast", json_edit("source-inventory.json", lambda i: i["objects"].update(dms_artifacts=[{"schema": "public", "table": "awsdms_heartbeat"}])), "names awsdms"),
    ("pricing-basis-missing", "full", json_edit("cost-estimate.json", lambda c: _option(c, "serverless_v2").pop("pricing_basis")), 'needs pricing_basis "live" or "approximate"'),
    ("pricing-basis-invalid", "full", json_edit("cost-estimate.json", lambda c: _option(c, "serverless_v2").update(pricing_basis="exact")), 'needs pricing_basis "live" or "approximate"'),
    ("savings-plan-marked-live", "full", json_edit("cost-estimate.json", lambda c: _option(c, "db_savings_plan_1yr").update(pricing_basis="live")), "must be pricing_basis approximate"),
    ("serverless-savings-plan-marked-live", "fast", json_edit("cost-estimate.json", lambda c: _option(c, "serverless_v2_savings_plan").update(pricing_basis="live")), "must be pricing_basis approximate"),
    ("estimate-status-with-live-basis", "full", json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(status="estimate")), "every option must be approximate"),
    ("approximate-without-label", "full", html_sub("<td>Approximate. Savings Plan rates are published maximum discounts, not live prices.</td>", "<td></td>"), "its Notes cell must start with"),
    ("approximate-label-not-at-start", "full", html_sub("<td>Approximate. Savings Plan rates are published maximum discounts, not live prices.</td>", "<td>Savings Plan rates are published maximum discounts, not live prices. Approximate.</td>"), "must start with"),
    ("approximate-label-lowercase", "full", html_sub("<td>Approximate. Savings Plan rates are published maximum discounts, not live prices.</td>", "<td>approximate. Savings Plan rates are published maximum discounts, not live prices.</td>"), "must start with"),
    ("approximate-label-without-period", "full", html_sub("<td>Approximate. Savings Plan rates are published maximum discounts, not live prices.</td>", "<td>Approximate Savings Plan rates are published maximum discounts, not live prices.</td>"), "must start with"),
    ("rounding-note-missing-full", "full", html_sub(" Each figure is rounded separately, so the parts may not add up to the total.", ""), "rounded separately"),
    ("rounding-note-missing-fast", "fast", html_sub(" Each figure is rounded separately, so the parts may not add up to the total.", ""), "rounded separately"),
    ("rounding-note-reworded", "full", html_sub("Each figure is rounded separately, so the parts may not add up to the total.", "Figures are rounded."), "rounded separately"),
    ("approximate-without-label-markdown-twin", "full", md_sub("| Approximate. Savings Plan rates are published maximum discounts, not live prices. |", "| Savings Plan rates are published maximum discounts, not live prices. |"), "Approximate"),
    ("approximate-pricing-note-missing-in-cost-file", "full", json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(note="Illustrative figures for a golden fixture.")), "pricing_source.note must say"),
    ("approximate-pricing-note-not-rendered", "full", html_sub("<p>Illustrative figures for a golden fixture. The two Savings Plan options are approximate: they use the maximum published discounts, not live prices.</p>\n", ""), "must show pricing_source.note"),
    ("cost-inapplicable-with-total", "full", json_edit("cost-estimate.json", lambda c: _option(c, "provisioned_ri_3yr").update(monthly_total=50)), "not applicable but has a total"),
    # ---- 10. tables
    ("tables-decision-cell", "full", html_sub("<td>Cutover strategy</td><td>Rolling deployment</td>", "<td>Cutover strategy</td><td>Big bang</td>"), "differs from decision-summary.md"),
    ("tables-decision-row-removed", "full", line_remove("migration-strategy", "<td>Rollback strategy</td>"), "exactly 10 rows"),
    ("tables-decision-name", "full", html_sub("<td>Instance sizing</td>", "<td>Sizing</td>"), "canonical order"),
    ("tables-decision-summary-md", "full", file_sub("decision-summary.md", "| Target engine |", "| Engine |"), "ten decisions"),
    ("tables-inventory-row-removed", "full", line_remove("source-inventory", "<td>D14</td>"), "D1 to D14"),
    ("tables-inventory-unavailable", "fast", html_sub("not collected: pg_stat_statements is not enabled", "none"), "not collected"),
    ("tables-inventory-unavailable-reason", "fast", html_sub("not collected: pg_stat_statements is not enabled", "not collected: unavailable"), "reason from the inventory"),
    ("tables-feature-detected", "full", html_sub("<td>Auth</td><td>Yes</td>", "<td>Auth</td><td>No</td>"), "Detected must be Yes"),
    ("tables-feature-intent", "fast", html_sub("<td>Auth</td><td>No</td><td>n/a</td>", "<td>Auth</td><td>No</td><td>Cognito</td>"), 'must be "n/a"'),
    ("tables-feature-rows", "full", line_remove("feature-audit", "<td>Realtime</td>"), "feature-audit rows"),
    ("tables-risk-header", "full", html_sub('<th scope="col">Likelihood</th>', '<th scope="col">Probability</th>'), "exec-risks needs one table"),
    ("tables-risk-names-missing-table", "full", section_sub("exec-risks", "audit_log", "tbl_one", all_=True), "audit_log"),
    ("tables-risk-names-missing-extension", "full", section_sub("exec-risks", "pgsodium", "an extension", all_=True), "pgsodium"),
    # ---- 11. content
    ("content-no-decision-0", "full", section_sub("network-plan", "Decision 0", "step zero"), "decision 0"),
    ("content-no-consent", "full", section_sub("network-plan", "consent", "approval"), "consent"),
    ("content-ipv6-claim", "full", section_sub("network-plan", "</ul>", f"</ul><p>{BANNED_IPV6}.</p>"), "outbound IPv6"),
    ("content-ipv6-claim-markdown", "full", md_append(BANNED_IPV6 + "."), "outbound IPv6"),
    ("content-week-in-phases", "full", section_sub("phases-and-gates", "Entry: none.", "Entry: none, Week 3."), "duration"),
    ("content-days-in-summary", "full", html_sub("Confirm to continue to Mobilize", "Confirm within 3 days to continue to Mobilize"), "duration"),
    ("content-fte", "full", section_sub("rollback-plan", "Fall forward</strong>.", "Fall forward</strong> and needs 2 FTE."), "labour"),
    ("content-no-cutover-gate", "full", section_sub("cutover-plan", "CUTOVER GATE:", "Gate:"), "CUTOVER GATE"),
    ("content-json-name-in-risks", "full", section_sub("exec-risks", "Use CDC and validation", "Use CDC from cost-estimate.json and validation"), "artifact file name"),
    ("content-resource-id-in-costs", "full", section_sub("exec-costs", "<h3>Recommended option</h3>", "<h3>Recommended option</h3><p>See aws_rds_cluster.main.</p>"), "resource ID"),
    ("content-slash-date", "full", section_sub("network-plan", "</ul>", "</ul><p>Checked on 05/12/2026.</p>"), "slash date"),
    ("content-three-phases", "full", line_remove("phases-and-gates", "<strong>Modernize.</strong>"), "ordered list of 4 items"),
    ("content-ipv6-only-no-dual-stack", "full", json_edit("source-inventory.json", lambda i: i["connectivity"].update(ipv6_only=True)), "Dual-Stack"),
    ("content-ipv6-only-native-no-route", "full", ipv6_only_with(DUAL_STACK_ONLY), "DMS dual-stack route or the IPv4 add-on route"),
    ("content-no-approval-note", "full", section_sub("plan-approvals", "No AWS resource is created", "Nothing is created"), "No AWS resource is created"),
    # ---- 12. assumptions
    ("assumptions-defaulted-missing", "full", line_remove("exec-assumptions", "<td>Q17</td>"), "defaulted question Q17"),
    ("assumptions-deferred-missing", "full", line_remove("exec-assumptions", "<td>Q25</td>"), "deferred question Q25"),
    ("assumptions-open-items", "full", _drop_open_items_heading, "Open items"),
    # ---- 13. accessibility and self-containment
    ("a11y-th-scope", "full", html_sub('<th scope="col">ID</th>', "<th>ID</th>"), "scope="),
    ("a11y-caption", "full", _drop_first_caption, "<caption>"),
    ("a11y-second-h1", "full", html_sub("<footer>", "<h1>Another title</h1><footer>"), "exactly one <h1>"),
    ("a11y-script", "full", html_sub("</body>", "<script>var x = 1;</script></body>"), "<script>"),
    ("a11y-external-stylesheet", "full", html_sub("</head>", '<link rel="stylesheet" href="https://example.com/a.css"></head>'), "<link>"),
    ("a11y-external-image", "full", html_sub("<footer>", '<img src="https://example.com/x.png" alt=""><footer>'), "external resource"),
    ("a11y-css-import", "full", html_sub("<style>", '<style>@import url("x.css");'), "external resources"),
    ("a11y-lang", "full", html_sub('<html lang="en">', "<html>"), "lang"),
    ("a11y-heading-skip", "full", html_sub("<h3>Decision table</h3>", "<h4>Decision table</h4>"), "skips"),
    ("a11y-figure", "full", html_sub("<footer>", "<figure><figcaption>Chart</figcaption></figure><footer>"), 'role="img"'),
    ("a11y-title", "full", html_sub("<title>Supabase to Aurora PostgreSQL Migration Plan</title>", "<title>Plan</title>"), "<title>"),
    # ---- 14. visual contract
    ("visual-print", "full", html_sub("@media print {", "@media screen {"), "print styling"),
    ("visual-focus", "full", html_sub("a:focus-visible, summary:focus-visible {", "a:hover, summary:hover {"), "keyboard focus"),
    ("visual-mobile", "full", html_sub("@media (max-width: 700px) {", "@media (max-width: 900px) {"), "700px"),
    ("visual-no-style", "full", _remove_style, "inline <style>"),
    ("visual-section-card", "full", html_sub("border-radius: 8px;\n    padding: 0.75rem 1.25rem;", "padding: 0.75rem 1.25rem;"), "bordered surface cards"),
    ("visual-section-border-not-literal", "full", html_sub("border: 1px solid #afb8c1; border-radius: 8px;\n    padding: 0.75rem 1.25rem;", "border: 1px dotted #afb8c1; border-radius: 8px;\n    padding: 0.75rem 1.25rem;"), "visible 1px solid border"),
    ("css-stray-prose-before-rule", "full", html_sub("<style>\n", "<style>` block. Copy this block as is.\n```html\n<style>\n"), "malformed rule"),
    ("css-root-custom-property", "full", html_sub("<style>", "<style>:root{--x:#fff}"), "found :root"),
    ("css-custom-property-declaration", "full", html_sub("<style>", "<style>.x{--brand:#fff}"), "found a --name: declaration"),
    ("css-var-function", "full", html_sub("</style>", "p{color:var(--x)}</style>"), "found var()"),
    ("toc-no-contents-label", "full", html_sub('<p class="toc-title">Contents</p>\n', ""), 'needs a visible "Contents" label'),
    ("toc-link-not-underlined", "full", html_sub("text-decoration: underline; text-underline-offset", "text-decoration: none; text-underline-offset"), "must be underlined"),
    ("toc-link-no-pointer", "full", html_sub("cursor: pointer; }", "}"), "cursor: pointer"),
    ("toc-link-no-colour", "full", html_sub("color: #0550ae; text-decoration: underline", "text-decoration: underline"), "literal text colour"),
    ("toc-link-no-hover", "full", html_sub(".toc a:hover {", ".toc a:active {"), ":hover style"),
    ("toc-link-low-contrast", "full", html_sub("color: #0550ae; text-decoration: underline", "color: #4d8fd6; text-decoration: underline"), "visual contrast: .toc a text #4d8fd6"),
    ("section-gap-too-large", "full", html_sub("padding: 0.75rem 1.25rem; margin: 0 0 0.35rem;", "padding: 1.25rem 1.5rem; margin: 0 0 1rem;"), "gap between sections"),
    ("section-gap-too-large-on-mobile", "full", html_sub("section { padding: 0.75rem 0.9rem; }", "section { padding: 1.2rem 0.9rem; }"), "gap between sections"),
    ("section-last-child-reset-missing", "full", html_sub("section > :last-child { margin-bottom: 0; }", "section > :first-child { margin-top: 0; }"), "section > :last-child"),
    # ---- 15. footer
    ("footer-wording", "full", html_sub("draft for review; verify figures before sign-off", "final"), "footer"),
    # ---- 17. Markdown twin
    ("twin-html-tag", "full", md_append("<div>raw html</div>"), "must not contain HTML tags"),
    ("twin-heading-drift", "full", md_sub("## Top Risks", "## Risks"), "headings"),
    ("twin-figure-drift", "full", md_sub("$97 for the recommended", "$96 for the recommended"), "dollar figures differ"),
    ("twin-missing-approval-line", "full", md_sub("Approver: not yet recorded", "Approver pending"), "approvals line"),
    ("twin-missing-decision-name", "full", md_sub("| Cost estimation scope |", "| Scope |"), "decision name"),
    ("twin-missing-verdict", "full", md_sub("**Proceed with conditions**", "**Go**"), "verdict label"),
    ("twin-missing-condition", "full", md_sub("- 1 extension is unsupported on Aurora (pgsodium) and must be replaced or dropped before cutover\n", ""), "condition or would-change"),
    ("twin-footer", "full", md_sub("_Draft for review; verify figures before sign-off._", "_Done._"), "Draft for review"),
    # ---- 18. state by mode
    ("state-mobilize-started", "full", json_edit(".phase-status.json", lambda s: s["phases"].update(mobilize="in_progress")), "phases.mobilize must be pending"),
    ("state-assess-completed-in-decision", "full", json_edit(".phase-status.json", lambda s: s["phases"].update(assess="completed")), "phases.assess must not be completed"),
    ("state-run-mode-in-decision", "full", json_edit(".phase-status.json", lambda s: s.update(run_mode="decide_and_execute")), "run_mode must be absent or decide"),
    ("state-confirmed-in-decision", "full", json_edit("preferences.json", lambda p: p["decisions"].update(plan_confirmed=True)), "plan_confirmed must not be true"),
    ("state-approvals-text-in-decision", "full", section_sub("plan-approvals", "Plan confirmed: no (pending your review)", "Plan confirmed: yes"), "Approvals must show"),
    ("state-missing-phase-file", "full", delete_file(".phase-status.json"), ".phase-status.json is missing"),
    ("state-corrupt-phase-file", "full", write_file(".phase-status.json", "["), ".phase-status.json is not valid JSON"),
    ("state-unstamped-approvals", "fast", html_sub("Plan confirmed: yes", "Plan confirmed: no (pending your review)"), 'Approvals must show "Plan confirmed: yes"'),
    ("state-missing-approver-in-html", "fast", html_sub("Approver: Platform lead", "Approver: someone"), "Approver: Platform lead"),
    ("state-not-confirmed-in-confirmed", "fast", json_edit("preferences.json", lambda p: p["decisions"].update(plan_confirmed=False)), "plan_confirmed must be true"),
    ("state-empty-approver", "fast", json_edit("preferences.json", lambda p: p["decisions"]["approval"].update(approver="")), "approver must be a non-empty"),
    ("state-bad-approval-date", "fast", json_edit("preferences.json", lambda p: p["decisions"]["approval"].update(confirmed_on="12/05/2026")), "YYYY-MM-DD"),
    ("state-impossible-approval-date", "fast", json_edit("preferences.json", lambda p: p["decisions"]["approval"].update(confirmed_on="2026-13-45")), "YYYY-MM-DD"),
    ("state-bad-run-mode-confirmed", "fast", json_edit(".phase-status.json", lambda s: s.update(run_mode="fast_path")), "run_mode must be absent"),
    ("state-migrate-started-in-confirmed", "fast", json_edit(".phase-status.json", lambda s: s["phases"].update(migrate="completed")), "phases.migrate must be pending"),
    # ---- 19. contract constants (defect 12 / D-J: the artifact lint leaves these open)
    ("const-cost-currency", "full", json_edit("cost-estimate.json", lambda c: c.update(currency="EUR")), 'currency must be "USD"'),
    ("const-cost-label", "full", json_edit("cost-estimate.json", lambda c: c.update(label="monthly")), 'label must be "estimated monthly"'),
    ("const-cost-schema-version", "full", json_edit("cost-estimate.json", lambda c: c.update(schema_version=2)), "cost-estimate.json: schema_version must be 1"),
    ("const-cost-schema-version-bool", "full", json_edit("cost-estimate.json", lambda c: c.update(schema_version=True)), "cost-estimate.json: schema_version must be 1"),
    ("const-inventory-schema-version", "full", json_edit("source-inventory.json", lambda i: i.update(schema_version="1")), "source-inventory.json: schema_version must be 1"),
    ("const-cost-generated-at", "full", json_edit("cost-estimate.json", lambda c: c.update(generated_at="yesterday")), "cost-estimate.json: generated_at must be an ISO-8601"),
    ("const-cost-generated-at-impossible", "full", json_edit("cost-estimate.json", lambda c: c.update(generated_at="2026-13-45T10:00:00Z")), "cost-estimate.json: generated_at must be an ISO-8601"),
    ("const-inventory-generated-at", "full", json_edit("source-inventory.json", lambda i: i.update(generated_at="2026-05-12")), "source-inventory.json: generated_at must be an ISO-8601"),
    ("const-phase-last-updated", "full", json_edit(".phase-status.json", lambda s: s.update(last_updated="now")), ".phase-status.json: last_updated must be an ISO-8601"),
    ("const-as-of-impossible-date", "full", json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(as_of="2026-02-30")), "as_of must be a real YYYY-MM-DD"),
    ("const-sources-bad-key", "full", json_edit("preferences.json", lambda p: p["sources"].update(Quick="user")), 'sources key "Quick"'),
    ("const-sources-bad-value", "full", json_edit("preferences.json", lambda p: p["sources"].update(Q2="guess")), "sources.Q2 must be one of"),
    # ---- input types the later checks index into (defect 12)
    ("types-unavailable-string", "full", json_edit("source-inventory.json", lambda i: i.update(unavailable="x")), "unavailable must be a list of objects"),
    ("types-unavailable-entry-id", "fast", json_edit("source-inventory.json", lambda i: i["unavailable"].append({"id": 7})), "unavailable must be a list of objects"),
    ("types-assumption-id-integer", "full", json_edit("preferences.json", lambda p: p["assumptions"].append({"id": 5, "status": "defaulted"})), "assumptions must be a list of objects with a string id"),
    ("types-questions-defaulted-string", "full", json_edit("preferences.json", lambda p: p["metadata"].update(questions_defaulted="Q1")), "metadata.questions_defaulted must be a list of strings"),
    ("types-questions-deferred-nested", "full", json_edit("preferences.json", lambda p: p["metadata"].update(questions_deferred=[["Q1"]])), "metadata.questions_deferred must be a list of strings"),
    ("types-no-pk-entries-null", "full", json_edit("source-inventory.json", lambda i: i.update(tables_without_pk=[None, {"table": None}])), "tables_without_pk must be a list of objects"),
    ("types-aurora-source-unknown", "full", json_edit("source-inventory.json", lambda i: i["extensions"][0].update(aurora_source="guess")), "extensions[0].aurora_source must be one of docs, fixed_list, cluster"),
    ("types-aurora-doc-checked-version-empty", "full", json_edit("source-inventory.json", lambda i: i["extensions"][0].update(aurora_doc_checked_version=" ")), "extensions[0].aurora_doc_checked_version must be a non-empty string"),
    ("types-aurora-doc-checked-version-number", "full", json_edit("source-inventory.json", lambda i: i["extensions"][0].update(aurora_doc_checked_version=17.7)), "extensions[0].aurora_doc_checked_version must be a non-empty string"),
    ("types-nul-byte-in-markdown", "full", md_append("note\x00note"), "contains a NUL byte"),
    ("types-nul-byte-in-report", "full", html_sub("<footer>", "<p>x\x00y</p><footer>"), "contains a NUL byte"),
    ("types-nul-byte-in-phase-file", "full", write_file(".phase-status.json", '{"migration_id": "a\x00b"}'), ".phase-status.json"),
]


# ---- V2: wording, rounding, unsourced numbers and secrets (defects 3, 8, 9, 10)


def _exec_costs_p(text: str):
    """Add an HTML-only paragraph at the end of the first list of the cost section."""
    return section_sub("exec-costs", "</ul>", f"</ul><p>{text}</p>")


def _phases_note(text: str):
    return section_sub("phases-and-gates", "Entry: none.", f"Entry: none, {text}")


CASES += [
    (f"ipv6-{name}-html", "full", section_sub("network-plan", "</ul>", f"</ul><p>{sentence}</p>"), "outbound IPv6")
    for name, sentence in IPV6_WORDINGS.items()
] + [
    (f"ipv6-{name}-markdown", "full", md_append(sentence), "outbound IPv6")
    for name, sentence in IPV6_WORDINGS.items()
] + [
    ("ipv6-claim-in-decision-summary-md", "full", file_sub("decision-summary.md", "| Target engine |", f"{IPV6_WORDINGS['does-not-support']}\n\n| Target engine |"), "outbound IPv6"),
    ("ipv6-claim-inside-md-code-span", "full", md_append("`" + IPV6_WORDINGS["cannot-make"].rstrip(".") + "`"), "outbound IPv6"),
    # ---- money: scaled, spelled out, other currencies (defect 10)
    ("money-scaled-k-html", "full", _exec_costs_p("Estimated monthly total $97k."), "scaled dollar"),
    ("money-scaled-million-markdown", "full", md_append("Estimated monthly total $1.2 million."), "scaled dollar"),
    ("money-spelled-dollars-html", "full", _exec_costs_p("Estimated monthly savings could reach 4000 dollars."), "dollars"),
    ("money-usd-suffix-html", "full", _exec_costs_p("Estimated monthly cost 4000 USD."), "dollars"),
    ("money-usd-suffix-markdown", "full", md_append("Estimated monthly cost 4000 USD."), "dollars"),
    ("money-fullwidth-dollar", "full", _exec_costs_p("Estimated monthly \uff04999."), "not a figure in the cost estimate"),
    ("money-euro-sign-html", "full", _exec_costs_p("Estimated monthly \u20ac999."), "unsupported currency"),
    ("money-euro-sign-markdown", "full", md_append("Estimated monthly \u20ac999."), "unsupported currency"),
    ("money-us-prefix-unsourced", "full", _exec_costs_p("Estimated monthly US$999."), "not a figure in the cost estimate"),
    # ---- percentages (D-F)
    ("pct-unsourced-exec-costs", "full", _exec_costs_p("Estimated monthly: Aurora is 41% cheaper."), "percentage"),
    ("pct-unsourced-decision-summary", "full", section_sub("decision-summary", "<h3>Conditions</h3>", "<p>Estimated monthly savings of 41%.</p><h3>Conditions</h3>"), "percentage"),
    ("pct-fullwidth-sign", "full", _exec_costs_p("Estimated monthly: 41\uff05 cheaper."), "percentage"),
    # ---- durations and labour (D-I)
    ("duration-spelled-out-summary", "full", section_sub("decision-summary", "<h3>Conditions</h3>", "<p>Confirm within two weeks.</p><h3>Conditions</h3>"), "duration"),
    ("duration-per-week-phases", "full", _phases_note("one session per week."), "duration"),
    ("duration-weekly-phases", "full", _phases_note("reviewed weekly."), "duration"),
    ("duration-daily-phases", "full", _phases_note("checked daily."), "duration"),
    ("duration-a-month-phases", "full", _phases_note("about a month."), "duration"),
    ("duration-number-word-hours", "full", _phases_note("a few hours."), "duration"),
    ("duration-hyphenated-days", "full", _phases_note("a 7-day window."), "duration"),
    ("duration-months-digits", "full", _phases_note("3 months."), "duration"),
    ("duration-sprints", "full", _phases_note("two sprints."), "duration"),
    ("labour-man-days", "full", section_sub("rollback-plan", "Fall forward</strong>.", "Fall forward</strong> and needs 10 man-days."), "labour"),
    ("labour-developer-weeks", "full", section_sub("rollback-plan", "Fall forward</strong>.", "Fall forward</strong> and needs about 3 developer-weeks."), "labour"),
    ("labour-hourly-rate", "full", section_sub("rollback-plan", "Fall forward</strong>.", "Fall forward</strong> with a consultant at 150 per hour."), "labour"),
    ("labour-developer-days-markdown", "full", md_append("Needs 4 developer-days of effort."), "labour"),
    # ---- secrets that stay rejected next to the new exemptions (defect 9)
    ("secret-uri-with-password-html", "full", html_sub("<footer>", "<p>postgres://u:hunter22xx@h</p><footer>"), "possible secret (postgres-uri-with-password)"),
    ("secret-redis-uri-html", "full", html_sub("<footer>", "<p>redis://cache:hunter22xx@cache.example.com:6379/0</p><footer>"), "possible secret (uri-with-password)"),
    ("secret-escaped-placeholder-lookalike", "full", html_sub("<footer>", "<p>postgres://postgres:&lt;pw&gt;x@db.example.com/postgres</p><footer>"), "possible secret (postgres-uri-with-password)"),
    # ---- Markdown tag rule keeps rejecting real tags (defect 9)
    ("twin-unescaped-bold-tag", "full", md_append("Name <b>x</b> here."), "must not contain HTML tags"),
    ("twin-autolink-lookalike-tag", "full", md_append("See <a href=x>link</a>."), "must not contain HTML tags"),
]

# Each mutation below is legitimate input and must produce no error at all.
EVIL_NAME = "<img src=x onerror=alert(1)>"


def _rename_pk_less_table(raw: str, html_text: str, md_text: str):
    """Rename audit_log everywhere: inventory, verdict text, HTML and Markdown."""
    def apply(d: Path) -> None:
        def inventory(i: dict) -> None:
            i["tables_without_pk"][0]["table"] = raw

        def prefs(p: dict) -> None:
            conds = p["decisions"]["plan_verdict"]["conditions"]
            p["decisions"]["plan_verdict"]["conditions"] = [c.replace("audit_log", raw) for c in conds]

        json_edit("source-inventory.json", inventory)(d)
        json_edit("preferences.json", prefs)(d)
        for name, text in (("migration-plan.html", html_text), ("migration-plan.md", md_text)):
            p = d / name
            _write(p, _read(p).replace("audit_log", text))
    return apply


def _approver(raw: str, html_text: str, md_text: str):
    def apply(d: Path) -> None:
        json_edit("preferences.json", lambda p: p["decisions"]["approval"].update(approver=raw))(d)
        html_sub("Approver: Platform lead", f"Approver: {html_text}")(d)
        md_sub("Approver: Platform lead", f"Approver: {md_text}")(d)
    return apply


def _both(*mutations):
    def apply(d: Path) -> None:
        for m in mutations:
            m(d)
    return apply


def _footer_and_twin(text: str):
    return _both(html_sub("<footer>", f"<p>{text}</p><footer>"), md_append(text))


def _availability_driver(d: Path) -> None:
    json_edit("cost-estimate.json", lambda c: c["interpretation"]["drivers"].append("Availability target of 99.99% across two zones"))(d)
    section_sub("exec-costs", "<li>Private networking inside a VPC</li>", "<li>Private networking inside a VPC</li><li>Availability target of 99.99% across two zones</li>")(d)


ACCEPT_CASES = [
    ("lang-uppercase", "full", html_sub('<html lang="en">', '<html lang="EN">')),
    ("lang-script-and-region", "full", html_sub('<html lang="en">', '<html lang="en-Latn-US">')),
    ("uri-env-reference", "full", _footer_and_twin("DATABASE_URL=postgres://postgres:${DB_PASSWORD}@db.example.com:5432/postgres")),
    ("uri-bracket-placeholder", "full", _footer_and_twin("postgres://postgres:[YOUR-PASSWORD]@db.example.com:5432/postgres")),
    ("uri-escaped-angle-placeholder-html", "full", html_sub("<footer>", "<p>postgres://postgres:&lt;password&gt;@db.example.com/postgres</p><footer>")),
    ("uri-without-password", "full", _footer_and_twin("postgres://postgres@db.example.com:5432/postgres")),
    ("secret-name-prose", "full", _footer_and_twin("Database credentials are stored in Secrets Manager. Secret: aurora-orders-credentials")),
    ("token-prose", "full", _footer_and_twin("Auth token: short-lived credentials from OIDC")),
    ("api-key-prose", "full", _footer_and_twin("API key: required for the Pricing API")),
    ("forty-hex-commit-hash", "full", _footer_and_twin("Built from commit a2c1f0e9d8b7c6a5f4e3d2c1b0a9f8e7d6c5b4a3")),
    ("table-named-price-dollar-500", "full", _rename_pk_less_table("price$500", "price$500", "price$500")),
    ("table-name-with-pipe", "full", _rename_pk_less_table("a|b", "a|b", "a\\|b")),
    ("table-name-escaped-evil", "full", _rename_pk_less_table(EVIL_NAME, "&lt;img src=x onerror=alert(1)&gt;", "\\<img src=x onerror=alert(1)>")),
    ("approver-email-autolink", "fast", _approver("Jane <jane@example.com>", "Jane &lt;jane@example.com&gt;", "Jane <jane@example.com>")),
    ("approver-with-ampersand", "fast", _approver("Ops & Platform", "Ops &amp; Platform", "Ops & Platform")),
    ("sourced-dollar-prose", "full", _footer_and_twin("Estimated monthly cost is $97 per month.")),
    ("unit-rate-is-not-hourly-labour", "full", _footer_and_twin("Estimated monthly rate $0.12/ACU-hr is a unit price.")),
    ("percent-stored-in-cost-file", "full", _availability_driver),
    ("quarter-label-is-not-a-duration", "full", section_sub("decision-summary", "<h3>Conditions</h3>", "<p>Target completion by Q3.</p><h3>Conditions</h3>")),
    ("monthly-is-not-a-duration", "full", _phases_note("billed monthly, estimated monthly.")),
    ("per-month-is-not-a-duration", "full", _phases_note("at $97 per month, estimated monthly.")),
    ("template-wording-about-the-claim", "full", _footer_and_twin(f"Make no claim about {_AU} and outbound {_V6}.")),
    ("dual-stack-pointer-sentence", "full", _footer_and_twin(f"{_AU} stays private. The source is {_V6}-only, see Dual-Stack connectivity.")),
    ("source-description-with-negation", "full", _footer_and_twin(f"The source is {_V6}-only, so it is not reachable from IPv4-only hosts, and {_AU} is the target.")),
    ("html-comment-with-the-claim", "full", html_sub("<footer>", f"<!-- {IPV6_WORDINGS['cannot-make']} --><footer>")),
]


@pytest.mark.parametrize("name,sentence", sorted(IPV6_WORDINGS.items()))
def test_find_ipv6_claim_rejects_every_wording(name, sentence):
    assert v.find_ipv6_claim(sentence), name
    assert v.find_ipv6_claim(f"Intro line.\n\n- {sentence}\n"), name


@pytest.mark.parametrize(
    "sentence",
    [
        f"Make no claim about {_AU} and outbound {_V6}.",
        f"Online migration for an {_V6}-only source is covered under Dual-Stack connectivity in the prerequisites reference.",
        f"{_AU} stays private. The source is {_V6}-only, see Dual-Stack connectivity.",
        f"The source is {_V6}-only, so it is not reachable from IPv4-only hosts. {_AU} is the target.",
        f"| {_V6} limitation | {_AU} target access |",
        f"{_AU} supports dual-stack endpoints for inbound {_V6} clients.",
        f"<!-- {IPV6_WORDINGS['cannot-make']} -->",
    ],
)
def test_find_ipv6_claim_accepts_neutral_wording(sentence):
    if sentence.startswith("<!--"):
        root = v.parse_html(f"<body>{sentence}<p>ok</p></body>")
        assert not v.find_ipv6_claim(v.rendered_text(root)[0])
    else:
        assert not v.find_ipv6_claim(sentence)


def test_find_ipv6_claim_keeps_neighbouring_list_items_apart():
    # Two list items are two sentences: the negation in the second must not leak into the first.
    root = v.parse_html(f"<body><ul><li>{_AU} stays private</li><li>The {_V6} source is not reachable from IPv4</li></ul></body>")
    page, bounds = v.rendered_text(root)
    assert not any(v.find_ipv6_claim(p) for p in v._split_at(page, bounds))


def test_legacy_banned_pattern_attribute_still_exists_and_matches():
    assert v.BANNED_IPV6_RE.search(IPV6_WORDINGS["cannot-make"])
    assert v.BANNED_IPV6_RE.search(IPV6_WORDINGS["newline-split"])


def test_validator_script_carries_no_ipv6_claim_line_by_line():
    # Hard line breaks: the script is code, not wrapped prose.
    assert not v.find_ipv6_claim(_read(SCRIPT), soft_wrap=False)


# ---- V2: half-up rounding end to end (defect 8)


def _half_up_total(rendered_total: str, rendered_compute: str):
    def apply(d: Path) -> None:
        def cost(c: dict) -> None:
            _option(c, "serverless_v2").update(monthly_compute=89.5, monthly_total=98.5)
            c["recommended"]["monthly_total"] = 98.5

        json_edit("cost-estimate.json", cost)(d)
        for name in ("migration-plan.html", "migration-plan.md"):
            p = d / name
            text = _read(p).replace("$97", rendered_total)
            text = text.replace("Serverless v2</td><td>None</td><td class=\"num\">$88</td>", f"Serverless v2</td><td>None</td><td class=\"num\">{rendered_compute}</td>")
            text = text.replace("| Serverless v2 | None | $88 |", f"| Serverless v2 | None | {rendered_compute} |")
            _write(p, text)
    return apply


def test_half_up_total_renders_as_99_and_passes(tmp_path):
    d, mode = _copy("full", tmp_path)
    _half_up_total("$99", "$90")(d)
    assert _run(d, mode) == []


def test_half_even_total_renders_as_98_and_fails(tmp_path):
    d, mode = _copy("full", tmp_path)
    _half_up_total("$98", "$90")(d)
    errors = _run(d, mode)
    assert _has(errors, "cost figure mismatch") and _has(errors, "$98")


def _half_up_percent(rendered: str):
    def apply(d: Path) -> None:
        def cost(c: dict) -> None:
            _option(c, "serverless_v2").update(vs_source_pct=76.5)
            c["recommended"]["vs_source_pct"] = 76.5

        json_edit("cost-estimate.json", cost)(d)
        for name in ("migration-plan.html", "migration-plan.md"):
            p = d / name
            _write(p, _read(p).replace("+76%", rendered))
    return apply


def test_half_up_percent_renders_as_77_and_passes(tmp_path):
    d, mode = _copy("full", tmp_path)
    _half_up_percent("+77%")(d)
    assert _run(d, mode) == []


def test_percent_76_5_rendered_as_76_fails(tmp_path):
    d, mode = _copy("full", tmp_path)
    _half_up_percent("+76%")(d)
    assert _has(_run(d, mode), "cost figure mismatch")


@pytest.mark.parametrize("bad", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_numbers_in_cost_file_are_invalid_json(bad, tmp_path):
    d, mode = _copy("full", tmp_path)
    file_sub("cost-estimate.json", '"monthly_total": 97', f'"monthly_total": {bad}')(d)
    assert _has(_run(d, mode), "cost-estimate.json is not valid JSON")


# ---- V3: HTML safety and Markdown twin parity (defects 4 and 5)


def md_line_remove(needle: str):
    def apply(d: Path) -> None:
        p = d / "migration-plan.md"
        lines = _read(p).split("\n")
        kept = [ln for ln in lines if needle not in ln]
        assert len(kept) < len(lines), f"no Markdown line with {needle!r}"
        _write(p, "\n".join(kept))
    return apply


def md_table_remove(header_cell: str):
    """Delete the whole pipe table whose lines contain `header_cell`."""
    def apply(d: Path) -> None:
        p = d / "migration-plan.md"
        lines = _read(p).split("\n")
        hit = next(i for i, ln in enumerate(lines) if ln.startswith("|") and header_cell in ln)
        start = hit
        while start > 0 and lines[start - 1].startswith("|"):
            start -= 1
        end = hit
        while end + 1 < len(lines) and lines[end + 1].startswith("|"):
            end += 1
        _write(p, "\n".join(lines[:start] + lines[end + 1:]))
    return apply


def _before_footer(markup: str):
    return html_sub("<footer>", markup + "<footer>")


CASES += [
    # ---- attributes, tags and URLs
    ("safety-inline-event-handler", "full", _before_footer('<p onclick="alert(1)">hi</p>'), "inline event handler"),
    ("safety-img-onerror", "full", _before_footer('<img src="x.png" onerror="alert(1)" alt="">'), "inline event handler"),
    ("safety-javascript-href", "full", _before_footer('<a href="javascript:alert(1)">x</a>'), "javascript: URL"),
    ("safety-javascript-href-with-tab", "full", _before_footer('<a href="java&#9;script:alert(1)">x</a>'), "javascript: URL"),
    ("safety-vbscript-href", "full", _before_footer('<a href="VBScript:msgbox(1)">x</a>'), "vbscript: URL"),
    ("safety-data-url-image", "full", _before_footer('<img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=" alt="">'), "data: URL"),
    ("safety-data-url-anchor", "full", _before_footer('<a href="data:text/html,x">x</a>'), "data: URL"),
    ("safety-iframe", "full", _before_footer('<iframe src="https://evil.example"></iframe>'), "<iframe>"),
    ("safety-iframe-srcdoc", "full", _before_footer('<iframe srcdoc="<script>alert(1)</script>"></iframe>'), "srcdoc"),
    ("safety-object-data", "full", _before_footer('<object data="https://evil.example/a.swf"></object>'), "<object>"),
    ("safety-embed", "full", _before_footer('<embed src="x.swf">'), "<embed>"),
    ("safety-form-action", "full", _before_footer('<form action="https://evil.example/post"><input name="a"></form>'), "<form>"),
    ("safety-base-href", "full", html_sub("<title>", '<base href="https://evil.example/"><title>'), "<base>"),
    ("safety-meta-refresh", "full", html_sub("<title>", '<meta http-equiv="refresh" content="0;url=https://evil.example"><title>'), "<meta http-equiv>"),
    ("safety-external-image", "full", _before_footer('<img src="https://example.com/x.png" alt="">'), "external resource through src"),
    ("safety-external-srcset", "full", _before_footer('<img src="x.png" srcset="https://evil.example/x.png 2x" alt="x">'), "external resource through srcset"),
    ("safety-external-poster", "full", _before_footer('<video poster="//evil.example/p.png"></video>'), "external resource through poster"),
    ("safety-external-svg-use", "full", _before_footer('<svg><use href="https://evil.example/s.svg#a"/></svg>'), "external resource through href"),
    ("safety-img-without-alt", "full", _before_footer('<img src="x.png">'), "needs an alt"),
    # ---- CSS
    ("safety-css-url-external", "full", html_sub("<style>", "<style>body{background:url(https://evil.example/a.png)}"), "external resources"),
    ("safety-css-url-protocol-relative", "full", html_sub("<style>", "<style>body{background:url(//evil.example/a.png)}"), "external resources"),
    ("safety-css-url-relative-file", "full", html_sub("<style>", '<style>body{background:url("bg.png")}'), "external resources"),
    ("safety-css-image-set", "full", html_sub("<style>", "<style>body{background:image-set(x 1x)}"), "external resources"),
    ("safety-style-attribute-external", "full", _before_footer('<div style="background:url(https://evil.example/a.png)">x</div>'), "external resources"),
    ("safety-css-keyframes", "full", html_sub("</style>", "@keyframes spin{to{opacity:0}}</style>"), "animate"),
    ("safety-css-animation", "full", html_sub("</style>", "h1{animation:spin 1s infinite}</style>"), "animate"),
    ("safety-css-transition-attribute", "full", _before_footer('<p style="transition: all 1s">x</p>'), "animate"),
    ("css-var-in-style-attribute", "full", _before_footer('<p style="color:var(--x)">x</p>'), "found var()"),
    # ---- structure
    ("structure-duplicate-id", "full", html_sub('<nav class="toc" id="toc"', '<nav class="toc" id="decision-summary"'), 'duplicate id "decision-summary"'),
    ("structure-unclosed-table", "full", html_sub("</table>", "", ), "<table> element(s) never closed"),
    ("structure-unclosed-section", "full", html_sub("</section>", ""), "never closed"),
    ("structure-unclosed-div", "full", html_sub("<footer>", "<div><footer>"), "<div> element(s) never closed"),
    ("structure-stray-end-tags", "full", html_sub("</footer>", "</footer></div></div></div>"), "stray end tag </div>"),
    ("structure-missing-doctype", "full", html_sub("<!DOCTYPE html>", ""), "DOCTYPE"),
    ("structure-old-doctype", "full", html_sub("<!DOCTYPE html>", '<!DOCTYPE html PUBLIC "-//W3C//DTD HTML 4.01//EN">'), "DOCTYPE"),
    ("structure-missing-charset", "full", html_sub('<meta charset="UTF-8">', ""), "charset"),
    ("structure-wrong-charset", "full", html_sub('<meta charset="UTF-8">', '<meta charset="ISO-8859-1">'), "charset"),
    # ---- hidden content does not count as rendered
    ("hidden-section-display-none", "full", html_sub('<section id="rollback-plan">', '<section id="rollback-plan" style="display: none">'), 'missing section: <section id="rollback-plan">'),
    ("hidden-section-visibility", "full", html_sub('<section id="rollback-plan">', '<section id="rollback-plan" style="visibility:hidden">'), 'missing section: <section id="rollback-plan">'),
    ("hidden-section-aria-hidden", "full", html_sub('<section id="rollback-plan">', '<section id="rollback-plan" aria-hidden="true">'), 'missing section: <section id="rollback-plan">'),
    ("hidden-section-inside-aria-hidden-parent", "full", wrap_section("rollback-plan", '<div aria-hidden="true">', "</div>"), 'missing section: <section id="rollback-plan">'),
    ("hidden-anchor-by-style-does-not-count", "full", html_sub('<span data-cost-key="option_monthly_provisioned_ri_1yr">', '<span style="display:none" data-cost-key="option_monthly_provisioned_ri_1yr">'), 'missing data-cost-key="option_monthly_provisioned_ri_1yr"'),
    # ---- contrast (WCAG AA, 4.5:1)
    ("contrast-muted-text-too-light", "full", html_sub(".verdict-meta { color: #59636e;", ".verdict-meta { color: #dddddd;"), "visual contrast: .verdict-meta text #dddddd"),
    ("contrast-body-text-too-light", "full", html_sub("margin: 0; background: #f6f8fa; color: #1f2328;", "margin: 0; background: #f6f8fa; color: #f0f0f0;"), "visual contrast: body text #f0f0f0"),
    # ---- escaping of values taken from the inputs (D-G)
    ("escape-raw-table-name-in-html", "full", _rename_pk_less_table(EVIL_NAME, EVIL_NAME, "\\<img src=x onerror=alert(1)>"), "unescaped in the HTML"),
    ("escape-raw-approver-in-html", "fast", _approver("Jane <b>x</b>", "Jane <b>x</b>", "Jane \\<b>x\\</b>"), "unescaped in the HTML"),
    # ---- Markdown twin: tables carry the same cell text (defect 5)
    ("table-cell-drift-realtime", "full", md_sub("| Realtime | No | n/a |", "| Realtime | Yes | n/a |"), 'column 2 differs from the HTML: HTML "No" vs Markdown "Yes"'),
    ("table-cell-drift-inventory-size", "full", md_sub("PostgreSQL 15.6, 4.2 GB, database postgres |", "PostgreSQL 15.6, 400 GB, database postgres |"), "row 2 column 3 differs from the HTML"),
    ("table-cell-drift-risk-mitigation", "full", md_sub("migrate both tables offline during cutover", "Ignore both tables"), "differs from the HTML"),
    ("table-row-removed", "full", md_line_remove("| Realtime | No |"), "row count differs from the HTML"),
    ("table-removed", "full", md_table_remove("| Risk | Impact |"), "tables but the HTML has"),
    ("table-header-renamed", "full", md_sub("| Risk | Impact | Likelihood | Mitigation |", "| Risk | Effect | Likelihood | Mitigation |"), "no table with the headers"),
    ("table-extra-markdown-table", "full", md_append("| A | B |\n| --- | --- |\n| 1 | 2 |"), "tables but the HTML has"),
    ("table-unescaped-pipe-in-cell", "full", _rename_pk_less_table("a|b", "a|b", "a|b"), "differs from the HTML"),
]

ACCEPT_CASES += [
    ("img-with-empty-alt-and-no-source", "full", _before_footer('<img alt="">')),
    ("img-with-alt-text-and-relative-source", "full", _before_footer('<img src="figure.png" alt="Figure one">')),
    ("normal-https-anchor", "full", _before_footer('<a href="https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/">Aurora guide</a>')),
    ("in-page-anchor", "full", _before_footer('<a href="#exec-risks">Risks</a>')),
    ("benign-style-attribute", "full", _before_footer('<span style="color: #1f2328; font-weight: 600">x</span>')),
    ("css-url-fragment-reference", "full", html_sub("</style>", "svg { fill: url(#grad); }</style>")),
    ("data-attributes-are-not-url-attributes", "full", _before_footer('<span data-note="https://example.com is only text">x</span>')),
    ("attribute-starting-with-o-but-not-on", "full", _before_footer("<details open><summary>More</summary><p>x</p></details>")),
    ("closed-optional-elements-are-fine", "full", _before_footer("<ul><li>one<li>two</ul>")),
    ("escaped-angle-brackets-in-text", "full", _before_footer("<p>5 &lt; 6 and 7 &gt; 6</p>")),
    ("section-displayed-with-block-style", "full", html_sub('<section id="rollback-plan">', '<section id="rollback-plan" style="display: block">')),
    ("table-name-pipe-round-trip-in-markdown-table", "full", _rename_pk_less_table("a|b", "a|b", "a\\|b")),
    ("markdown-cell-uses-code-span-and-bold", "full", md_sub("| Realtime | No | n/a |", "| **Realtime** | `No` | n/a |")),
]


# ---- V4: verdict, replacement services, state and the public access exception (defects 11, 7)

EXCEPTION_REASON = "Vendor tool needs direct access"
NO_EXCEPTION_LI = "<li>Aurora stays private. Public database access stays off, and no exception has been requested.</li>"
NO_EXCEPTION_MD = "- Aurora stays private. Public database access stays off, and no exception has been requested."


def _set_exception(d: Path) -> None:
    json_edit("preferences.json", lambda p: p["target"].update(public_access_exception=EXCEPTION_REASON))(d)


def _render_exception(d: Path) -> None:
    """Replace the 'no exception' sentence with the rendering the template asks for."""
    _set_exception(d)
    html_sub(NO_EXCEPTION_LI, f"<li>Public access exception (required by you): {EXCEPTION_REASON}</li>")(d)
    md_sub(NO_EXCEPTION_MD, f"- Public access exception (required by you): {EXCEPTION_REASON}")(d)


def _phase(**changes):
    def edit(s: dict) -> None:
        for key, value in changes.items():
            if key == "assess":
                s["phases"]["assess"] = value
            elif value is None:
                s.pop(key, None)
            else:
                s[key] = value
    return json_edit(".phase-status.json", edit)


RLS_RISK_HTML = '<tr><td>Row-level security is disabled on 8 tables that the public API key can reach</td><td><span class="badge badge-impact-high">High</span></td><td><span class="badge badge-like-medium">Medium</span></td><td>Enable row-level security with policies, or move access behind the application layer</td></tr>\n'
RLS_RISK_MD = "| Row-level security is disabled on 8 tables that the public API key can reach | High | Medium | Enable row-level security with policies, or move access behind the application layer |\n"
RLS_EXPOSURE = "Row-level security is disabled on 8 public tables, so the source stays exposed to anyone holding the public key until it is secured or decommissioned. Enabling RLS without policies blocks all access, so the remediation SQL is yours to run."
RLS_AUTHORIZATION = "After cutover the application stops using the public key, so authorization has to be enforced in the application, server-side, because Aurora is reached with IAM through the Data API."
EXTRA_RISK_HTML = '<tr><td>Extra generic risk</td><td><span class="badge badge-impact-low">Low</span></td><td><span class="badge badge-like-low">Low</span></td><td>Review it</td></tr>\n'
EXTRA_RISK_MD = "| Extra generic risk | Low | Low | Review it |\n"
RLS_ROW_HTML = "<tr><td>Row-Level Security</td><td>No</td><td>n/a</td><td>Not needed</td><td>Not applicable</td></tr>"
RLS_ROW_MD = "| Row-Level Security | No | n/a | Not needed | Not applicable |"


def _rls_off(*, risk: bool = True, open_item: bool = True, status: bool = True, extra_rows: int = 0, field: bool = True, first: bool = True, exposure: bool = True, authorization: bool = True):
    """Fast golden with RLS disabled on 8 public tables, rendered (or not) in every place the plan must show it.

    The RLS risk row goes first (the documented priority order) unless first=False, which appends it after the generic rows.
    """

    def apply(d: Path) -> None:
        if field:
            json_edit("source-inventory.json", lambda i: i["rls"].update(public_tables_without_rls=8))(d)
        html, md = d / "migration-plan.html", d / "migration-plan.md"
        h, m = _read(html), _read(md)
        rls_html, rls_md = (RLS_RISK_HTML, RLS_RISK_MD) if risk else ("", "")
        rows_html = (EXTRA_RISK_HTML * extra_rows) + ("" if first else rls_html)
        rows_md = (EXTRA_RISK_MD * extra_rows) + ("" if first else rls_md)
        end_html = '</tbody></table>\n</section>\n<section id="rollback-plan">'
        assert end_html in h
        h = h.replace(end_html, rows_html + end_html, 1)
        last_md_row = "| Application connection failures | High | Low | Test the connection string in staging, use Secrets Manager |\n"
        assert last_md_row in m
        m = m.replace(last_md_row, last_md_row + rows_md, 1)
        if first:
            start = h.index('<section id="exec-risks">')
            body = h.index("<tbody>\n", start) + len("<tbody>\n")
            h = h[:body] + rls_html + h[body:]
            first_md_row = "| Data loss during migration |"
            assert first_md_row in m
            m = m.replace(first_md_row, rls_md + first_md_row, 1)
        if open_item:
            items = [(RLS_EXPOSURE, exposure), (RLS_AUTHORIZATION, authorization)]
            open_html = "".join(f"<li>{text}</li>\n" for text, keep in items if keep)
            open_md = "".join(f"- {text}\n" for text, keep in items if keep)
            h = h.replace("<li>No other open items.</li>\n", open_html + "<li>No other open items.</li>\n", 1)
            m = m.replace("- No other open items.\n", open_md + "- No other open items.\n", 1)
        if status:
            assert RLS_ROW_HTML in h and RLS_ROW_MD in m
            h = h.replace(RLS_ROW_HTML, RLS_ROW_HTML.replace("Not applicable", "Decision needed"), 1)
            m = m.replace(RLS_ROW_MD, RLS_ROW_MD.replace("Not applicable", "Decision needed"), 1)
        _write(html, h)
        _write(md, m)

    return apply


def _all_options_approximate(d: Path) -> None:
    """Mark every option approximate in the JSON and label its Notes cell in the HTML and Markdown."""
    labels = []

    def edit(cost: dict) -> None:
        for option in cost["options"]:
            option["pricing_basis"] = "approximate"
            labels.append(option["label"])

    json_edit("cost-estimate.json", edit)(d)
    html = _read(d / "migration-plan.html")
    for label in labels:
        pat = re.compile(rf"(<tr><td>{re.escape(label)}</td>.*?<td>)((?!Approximate)[^<]*)(</td></tr>)")
        html = pat.sub(lambda m: m.group(1) + "Approximate. " + m.group(2) + m.group(3), html, count=1)
    _write(d / "migration-plan.html", html)
    md = _read(d / "migration-plan.md")
    for label in labels:
        pat = re.compile(rf"^(\| {re.escape(label)} \|.*\| )((?!Approximate)[^|]*?)\s*\|$", re.M)
        md = pat.sub(lambda m: m.group(1) + ("Approximate. " + m.group(2)).strip() + " |", md, count=1)
    _write(d / "migration-plan.md", md)


def _fast_estimate_defer(d: Path) -> None:
    """Fast golden turned into an estimate-priced plan with the matching verdict and pricing line."""
    json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(status="estimate"))(d)
    _all_options_approximate(d)
    json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(outcome="defer_for_evidence"))(d)
    html_sub("Pricing source: AWS Pricing MCP server, live, as of", "Pricing source: AWS Pricing MCP server, estimate, as of")(d)


CASES += [
    # ---- derived verdict (D-E): the fast golden is "go", so each fact below must block it
    ("verdict-go-with-pk-less-table", "fast", json_edit("source-inventory.json", lambda i: i.update(tables_without_pk=[{"schema": "public", "table": "audit_log"}])), 'verdict "go" is not allowed: 1 table(s) have no primary key'),
    ("verdict-go-with-needs-review-extension", "fast", json_edit("source-inventory.json", lambda i: i["extensions"].append({"name": "pgsodium", "version": "3.1", "aurora": "needs_review"})), 'verdict "go" is not allowed: 1 extension(s)'),
    ("verdict-go-with-unsupported-extension", "fast", json_edit("source-inventory.json", lambda i: i["extensions"].append({"name": "plv8", "version": "3.1", "aurora": "unsupported"})), 'verdict "go" is not allowed'),
    ("verdict-go-ipv6-only", "fast", json_edit("source-inventory.json", lambda i: i["connectivity"].update(ipv6_only=True)), 'verdict "go" is not allowed: the source is IPv6-only'),
    ("verdict-go-rls-supabase-functions", "fast", json_edit("source-inventory.json", lambda i: i["rls"].update(policies_using_supabase_functions=8)), 'verdict "go" is not allowed: 8 row-level security policies'),
    ("verdict-estimate-pricing-unknown-cost", "fast", json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(status="estimate")), '"defer_for_evidence"'),
    ("verdict-conditional-go-estimate-unknown-cost", "fast", _both(json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(status="estimate")), json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(outcome="conditional_go", conditions=["Live pricing at cutover differs materially from this estimate"]))), '"defer_for_evidence"'),
    # ---- RLS disabled on public tables and the Fast Path risk cap
    ("rls-off-risk-missing", "fast", _rls_off(risk=False), "must carry a row that mentions row-level security"),
    ("rls-off-open-item-missing", "fast", _rls_off(open_item=False), "Open items needs an item that mentions row-level security"),
    ("rls-off-status-not-decision-needed", "fast", _rls_off(status=False), 'Status must be "Decision needed"'),
    ("rls-off-risk-not-first-fails", "fast", _rls_off(first=False), "row-level security row first"),
    # ---- RLS disabled: the two post-cutover open items (item 5)
    ("rls-off-exposure-item-missing", "fast", _rls_off(exposure=False), "stays exposed to anyone holding the public key"),
    ("rls-off-authorization-item-missing", "fast", _rls_off(authorization=False), "authorization must be enforced in the application, server-side"),
    ("rls-off-authorization-item-not-server-side", "fast", _both(_rls_off(), html_sub("in the application, server-side, because", "in the application, because"), md_sub("in the application, server-side, because", "in the application, because")), "authorization must be enforced in the application, server-side"),
    ("rls-off-exposure-item-without-public-key", "fast", _both(_rls_off(), html_sub("anyone holding the public key until", "anyone with the project URL until"), md_sub("anyone holding the public key until", "anyone with the project URL until")), "stays exposed to anyone holding the public key"),
    ("rls-off-exposure-and-authorization-in-one-item", "fast", _both(_rls_off(open_item=False), html_sub("<li>No other open items.</li>\n", f"<li>{RLS_EXPOSURE} {RLS_AUTHORIZATION}</li>\n<li>No other open items.</li>\n"), md_sub("- No other open items.\n", f"- {RLS_EXPOSURE} {RLS_AUTHORIZATION}\n- No other open items.\n")), "must be two separate Open items"),
    ("fast-path-five-risk-rows-fails", "fast", _rls_off(extra_rows=1), "allows at most 4"),
    ("fast-path-six-risk-rows-fails", "fast", _rls_off(extra_rows=2), "allows at most 4"),
    # ---- replacement services and cost scope (D-D)
    ("replacement-missing-edge-functions", "full", _both(json_edit("source-inventory.json", lambda i: i["features"]["edge_functions"].update(detected=True, functions=2)), json_edit("preferences.json", lambda p: p["features"]["edge_functions"].update(detected=True, intent="lambda"))), 'replacement_services has no entry for the detected feature "edge_functions"'),
    ("replacement-missing-auth-entry", "full", json_edit("cost-estimate.json", lambda c: c["replacement_services"].pop(0)), 'replacement_services has no entry for the detected feature "auth"'),
    ("cost-scope-prefs-differs-from-estimate", "full", json_edit("preferences.json", lambda p: p["cost"].update(scope="database_only")), "differs from cost-estimate.json scope"),
    # ---- state by mode (D-B)
    ("state-current-phase-mobilize-in-decision", "full", _phase(current_phase="mobilize"), "decision mode: current_phase must be assess"),
    ("state-assess-pending-in-decision", "full", _phase(assess="pending"), "decision mode: phases.assess must be in_progress"),
    ("state-missing-phases-object", "full", json_edit(".phase-status.json", lambda s: s.pop("phases")), "phases object is missing"),
    ("state-confirmed-current-phase-migrate", "fast", _phase(current_phase="migrate"), "current_phase must be assess or mobilize"),
    ("state-confirmed-assess-pending", "fast", _phase(assess="pending"), "phases.assess must be in_progress or completed"),
    ("state-confirmed-completed-but-current-phase-assess", "fast", _phase(current_phase="assess"), "must be written together"),
    ("state-confirmed-s3b-run-mode-set-assess-not-completed", "fast", _phase(assess="in_progress"), "must be written together"),
    ("state-confirmed-s3b-only-current-phase-moved", "fast", _phase(assess="in_progress", run_mode="decide"), "must be written together"),
    # ---- public access exception (D-C)
    ("public-exception-recorded-but-not-rendered", "full", _set_exception, "public access exception is recorded but not shown in network-plan"),
    ("public-exception-not-in-markdown", "full", _both(_set_exception, html_sub(NO_EXCEPTION_LI, f"<li>Public access exception (required by you): {EXCEPTION_REASON}</li>")), "not shown in migration-plan.md"),
    ("public-exception-contradicts-no-exception-sentence", "full", _both(_set_exception, html_sub(NO_EXCEPTION_LI, f"{NO_EXCEPTION_LI}<li>Public access exception (required by you): {EXCEPTION_REASON}</li>"), md_sub(NO_EXCEPTION_MD, f"{NO_EXCEPTION_MD}\n- Public access exception (required by you): {EXCEPTION_REASON}")), "says no exception was requested"),
    ("public-exception-wrong-type", "full", json_edit("preferences.json", lambda p: p["target"].update(public_access_exception=True)), "public_access_exception must be a string or null"),
]

ACCEPT_CASES += [
    ("verdict-defer-for-evidence-with-triggers", "fast", _both(_fast_estimate_defer, json_edit("source-inventory.json", lambda i: i["rls"].update(policies_using_supabase_functions=8)))),
    ("verdict-defer-for-evidence-estimate-unknown-cost", "fast", _fast_estimate_defer),
    ("fast-path-four-risk-rows-passes", "fast", _rls_off(risk=False, open_item=False, status=False, extra_rows=1, field=False)),
    ("rls-off-rendered-everywhere-and-verdict-stays-go", "fast", _rls_off()),
    ("rls-off-authorization-names-the-connection-method-not-the-data-api", "fast", _both(_rls_off(), html_sub("because Aurora is reached with IAM through the Data API", "because Aurora is reached over a direct connection inside the VPC"), md_sub("because Aurora is reached with IAM through the Data API", "because Aurora is reached over a direct connection inside the VPC"))),
    ("rls-count-is-not-derived-from-tables-with-rls", "fast", json_edit("source-inventory.json", lambda i: i["rls"].update(tables_with_rls=0))),
    ("rls-count-zero-needs-no-rls-open-items", "fast", json_edit("source-inventory.json", lambda i: i["rls"].update(public_tables_without_rls=0, tables_with_rls=0))),
    ("aurora-source-docs-with-checked-version", "fast", json_edit("source-inventory.json", lambda i: i["extensions"][0].update(aurora_source="docs", aurora_doc_checked_version="15.6"))),
    ("aurora-source-fixed-list", "fast", json_edit("source-inventory.json", lambda i: i["extensions"][0].update(aurora_source="fixed_list"))),
    ("aurora-source-cluster", "fast", json_edit("source-inventory.json", lambda i: i["extensions"][0].update(aurora_source="cluster"))),
    ("confirmed-before-the-state-advance", "fast", _phase(assess="in_progress", current_phase="assess", run_mode="decide")),
    ("confirmed-before-the-state-advance-run-mode-absent", "fast", _phase(assess="in_progress", current_phase="assess", run_mode=None)),
    ("public-exception-rendered-in-html-and-markdown", "full", _render_exception),
    ("public-exception-reason-needs-escaping", "full", _both(
        json_edit("preferences.json", lambda p: p["target"].update(public_access_exception="Tool <X> & co needs access")),
        html_sub(NO_EXCEPTION_LI, "<li>Public access exception (required by you): Tool &lt;X&gt; &amp; co needs access</li>"),
        md_sub(NO_EXCEPTION_MD, "- Public access exception (required by you): Tool \\<X> & co needs access"),
    )),
]


def _bare_ctx(cost: dict, prefs: dict, inventory: dict):
    ctx = v.Context(Path("migration-plan.html"), "decision", Path("."))
    ctx.cost, ctx.prefs, ctx.inventory = cost, prefs, inventory
    return ctx


@pytest.mark.parametrize(
    "intent,scope,entries",
    [
        ("keep_on_supabase", "database_plus_replacement_services", []),
        ("n/a", "database_plus_replacement_services", []),
        ("", "database_plus_replacement_services", []),
        (None, "database_plus_replacement_services", []),
        ("cognito", "database_only", []),
        ("cognito", "database_plus_replacement_services", [{"feature": "auth"}]),
    ],
)
def test_replacement_entries_are_only_required_when_scope_and_intent_ask_for_them(intent, scope, entries):
    ctx = _bare_ctx(
        {"scope": scope, "replacement_services": entries},
        {"features": {"auth": {"intent": intent}}, "cost": {"scope": scope}},
        {"features": {"auth": {"detected": True}}},
    )
    assert v.check_replacement_services(ctx) == []


def test_replacement_entry_is_required_for_each_costed_feature():
    ctx = _bare_ctx(
        {"scope": "database_plus_replacement_services", "replacement_services": []},
        {"features": {"storage": {"intent": "s3"}}, "cost": {"scope": None}},
        {"features": {"storage": {"detected": True}, "auth": {"detected": False}}},
    )
    assert any('"storage"' in e for e in v.check_replacement_services(ctx))


def test_go_blockers_are_listed_for_each_trigger_and_empty_for_a_clean_inventory():
    clean = {"tables_without_pk": [], "extensions": [{"name": "plpgsql", "aurora": "compatible"}], "connectivity": {"ipv6_only": False}, "rls": {"policies_using_supabase_functions": 0}}
    assert v._go_blockers(_bare_ctx({}, {}, clean)) == []
    dirty = {"tables_without_pk": [{"table": "t"}], "extensions": [{"name": "x", "aurora": "needs_review"}], "connectivity": {"ipv6_only": True}, "rls": {"policies_using_supabase_functions": 2}}
    assert len(v._go_blockers(_bare_ctx({}, {}, dirty))) == 4


ENGINE_ROW_HTML = "<tr><td>Engine version</td><td>Aurora PostgreSQL 15 (newest available minor, confirmed at Mobilize)</td></tr>"
ENGINE_ROW_MD = "| Engine version | Aurora PostgreSQL 15 (newest available minor, confirmed at Mobilize) |"
D10_FAST_HTML = "Plan unknown, compute unknown, region us-east-1"


def _engine_row(html_cell: str, md_cell: str):
    return _both(
        html_sub(ENGINE_ROW_HTML, f"<tr><td>Engine version</td><td>{html_cell}</td></tr>"),
        md_sub(ENGINE_ROW_MD, f"| Engine version | {md_cell} |"),
    )


def _engine_pinned(d: Path) -> None:
    json_edit("preferences.json", lambda p: p["target"]["cluster"].update(version="15.6"))(d)
    _engine_row("Aurora PostgreSQL 15.6 (pinned by you)", "Aurora PostgreSQL 15.6 (pinned by you)")(d)


CASES += [
    # ---- engine version rule (item 8) and project region (item 9)
    ("engine-version-row-missing-mobilize-note-fails", "full", _engine_row("Aurora PostgreSQL 15", "Aurora PostgreSQL 15"), 'must say the minor is "confirmed at Mobilize"'),
    ("engine-version-row-missing-mobilize-note-fast-fails", "fast", _engine_row("Aurora PostgreSQL 15", "Aurora PostgreSQL 15"), 'must say the minor is "confirmed at Mobilize"'),
    ("engine-version-row-shows-another-version-fails", "full", _engine_row("Aurora PostgreSQL 17 (newest available minor, confirmed at Mobilize)", "Aurora PostgreSQL 17 (newest available minor, confirmed at Mobilize)"), "must show the version 15"),
    ("engine-version-row-absent-fails", "full", _both(line_remove("target-config", "<td>Engine version</td>"), md_sub(ENGINE_ROW_MD + "\n", "")), 'needs an "Engine version" row'),
    ("engine-version-pinned-row-without-version-fails", "full", _both(json_edit("preferences.json", lambda p: p["target"]["cluster"].update(version="15.6")), _engine_row("Aurora PostgreSQL 15 (pinned by you)", "Aurora PostgreSQL 15 (pinned by you)")), "must show the version 15.6"),
    ("d10-row-missing-region-fails", "fast", _both(html_sub(D10_FAST_HTML, "Plan unknown, compute unknown"), md_sub(D10_FAST_HTML, "Plan unknown, compute unknown")), "row D10 must show the project region"),
    ("d10-row-wrong-region-fails", "full", _both(html_sub("region us-east-1", "region eu-west-1"), md_sub("region us-east-1", "region eu-west-1")), "row D10 must show the project region"),
]
ACCEPT_CASES += [
    ("engine-version-pinned-minor-with-pinned-note", "full", _engine_pinned),
    ("project-region-absent-d10-without-region", "fast", _both(json_edit("source-inventory.json", lambda i: i["project"].pop("region")), html_sub(D10_FAST_HTML, "Plan unknown, compute unknown"), md_sub(D10_FAST_HTML, "Plan unknown, compute unknown"))),
    ("project-region-unknown-d10-without-region", "fast", _both(json_edit("source-inventory.json", lambda i: i["project"].update(region="unknown")), html_sub(D10_FAST_HTML, "Plan unknown, compute unknown"), md_sub(D10_FAST_HTML, "Plan unknown, compute unknown"))),
    ("project-region-free-text-shown-as-given", "fast", _both(json_edit("source-inventory.json", lambda i: i["project"].update(region="East US (North Virginia)")), html_sub(D10_FAST_HTML, "Plan unknown, compute unknown, region East US (North Virginia)"), md_sub(D10_FAST_HTML, "Plan unknown, compute unknown, region East US (North Virginia)"))),
]
FAST_NOTE = "Named after this app and has no instance, so it may be left over from an earlier attempt."
FAST_ROW_HTML = f"<tr><td>Existing resources found</td><td>cluster inventory-svc-aurora-old: {FAST_NOTE}</td></tr>"
FAST_ROW_MD = f"| Existing resources found | cluster inventory-svc-aurora-old: {FAST_NOTE} |"
FAST_OPEN = (
    "Decide whether to reuse the existing cluster inventory-svc-aurora-old or create a new one. "
    "Its contents are unknown to this plan, so restoring into it could collide with them."
)
FAST_OPEN_HTML = f"<li>{FAST_OPEN}</li>"
FAST_OPEN_MD = f"- {FAST_OPEN}"
FULL_EVIDENCE = (
    "The source holds awsdms tables or the account holds DMS resources named after this app, "
    "which points to an earlier migration of this database."
)
FULL_OPEN = (
    "The source holds awsdms tables, which points to an earlier migration of this database. "
    "Check the account for resources it left behind before creating a new cluster."
)


def _drop(old: str):
    """Remove a whole line (with its newline) from the HTML and, when `old` is a Markdown line, from the twin."""
    def apply(d: Path) -> None:
        for name in ("migration-plan.html", "migration-plan.md"):
            p = d / name
            t = _read(p)
            lines = t.split("\n")
            kept = [ln for ln in lines if ln != old]
            if len(kept) < len(lines):
                _write(p, "\n".join(kept))
    return apply


def _fast_without_existing_resources(d: Path) -> None:
    json_edit("preferences.json", lambda p: (p["target"].pop("existing_resources"), p["target"].pop("prior_migration_evidence")))(d)
    _both(_drop(FAST_ROW_HTML), _drop(FAST_ROW_MD), _drop(FAST_OPEN_HTML), _drop(FAST_OPEN_MD))(d)


def _fast_skipped(d: Path) -> None:
    """PF7 skipped: the fields are absent and the row says Not checked."""
    _fast_without_existing_resources(d)
    html_sub("<tr><td>Cluster</td><td>New cluster named inventory-svc-aurora</td></tr>", "<tr><td>Cluster</td><td>New cluster named inventory-svc-aurora</td></tr>\n<tr><td>Existing resources found</td><td>Not checked: the AWS CLI profile could not be used.</td></tr>")(d)
    md_sub("| Cluster | New cluster named inventory-svc-aurora |", "| Cluster | New cluster named inventory-svc-aurora |\n| Existing resources found | Not checked: the AWS CLI profile could not be used. |")(d)


def _fast_empty_list(d: Path) -> None:
    json_edit("preferences.json", lambda p: p["target"].update(existing_resources=[]))(d)
    _both(
        html_sub(FAST_ROW_HTML, "<tr><td>Existing resources found</td><td>None found</td></tr>"),
        md_sub(FAST_ROW_MD, "| Existing resources found | None found |"),
        _drop(FAST_OPEN_HTML),
        _drop(FAST_OPEN_MD),
    )(d)


def _fast_two_resources(d: Path) -> None:
    extra = {"type": "dms_instance", "id": "inventory-svc-dms", "note": "Named after this app and available."}
    json_edit("preferences.json", lambda p: p["target"]["existing_resources"].append(extra))(d)
    _both(
        html_sub(FAST_ROW_HTML, FAST_ROW_HTML.replace("</td></tr>", "; dms_instance inventory-svc-dms: Named after this app and available.</td></tr>")),
        md_sub(FAST_ROW_MD, FAST_ROW_MD[:-2] + "; dms_instance inventory-svc-dms: Named after this app and available. |"),
        html_sub(FAST_OPEN_HTML, FAST_OPEN_HTML.replace("inventory-svc-aurora-old or", "inventory-svc-aurora-old (and the DMS instance inventory-svc-dms) or")),
        md_sub(FAST_OPEN_MD, FAST_OPEN_MD.replace("inventory-svc-aurora-old or", "inventory-svc-aurora-old (and the DMS instance inventory-svc-dms) or")),
    )(d)


def _fast_dms_artifacts_with_evidence_false(d: Path) -> None:
    json_edit("source-inventory.json", lambda i: i["objects"].update(dms_artifacts=[{"schema": "public", "table": "awsdms_heartbeat"}]))(d)


CASES += [
    # ---- existing AWS resources and prior migration evidence (item 1, PF7)
    ("existing-resources-row-missing-fails", "fast", _both(line_remove("target-config", "Existing resources found"), _drop(FAST_ROW_MD)), 'needs an "Existing resources found" row'),
    ("existing-resources-id-missing-from-row-fails", "fast", _both(html_sub("cluster inventory-svc-aurora-old: Named", "cluster another-cluster: Named"), md_sub("cluster inventory-svc-aurora-old: Named", "cluster another-cluster: Named")), "must name the recorded resource inventory-svc-aurora-old"),
    ("existing-resources-open-item-missing-fails", "fast", _both(_drop(FAST_OPEN_HTML), _drop(FAST_OPEN_MD)), "Open items needs one item that names every recorded existing resource"),
    ("existing-resources-bad-type-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["existing_resources"][0].update(type="vpc")), "existing_resources[0].type must be one of"),
    ("existing-resources-empty-id-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["existing_resources"][0].update(id="")), "existing_resources[0].id must be a non-empty string"),
    ("existing-resources-missing-note-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["existing_resources"][0].pop("note")), "existing_resources[0].note must be a non-empty string"),
    ("existing-resources-not-a-list-fails", "fast", json_edit("preferences.json", lambda p: p["target"].update(existing_resources={"id": "x"})), "existing_resources must be a list"),
    ("existing-resources-item-not-an-object-fails", "fast", json_edit("preferences.json", lambda p: p["target"].update(existing_resources=["inventory-svc-aurora-old"])), "existing_resources[0] must be an object"),
    ("prior-migration-evidence-not-boolean-fails", "fast", json_edit("preferences.json", lambda p: p["target"].update(prior_migration_evidence="yes")), "prior_migration_evidence must be true or false"),
    ("prior-migration-evidence-false-with-dms-artifacts-fails", "fast", _fast_dms_artifacts_with_evidence_false, "prior_migration_evidence must be true"),
    ("prior-migration-evidence-row-sentence-missing-fails", "full", _both(html_sub(f"None found. {FULL_EVIDENCE}", "None found"), md_sub(f"None found. {FULL_EVIDENCE}", "None found")), "points to an earlier migration"),
    ("prior-migration-evidence-open-item-missing-fails", "full", _both(_drop(f"<li>{FULL_OPEN}</li>"), _drop(f"- {FULL_OPEN}")), "needs an item that points to an earlier migration"),
    ("existing-resources-empty-list-row-not-none-found-fails", "full", _both(html_sub(f"None found. {FULL_EVIDENCE}", f"Nothing. {FULL_EVIDENCE}"), md_sub(f"None found. {FULL_EVIDENCE}", f"Nothing. {FULL_EVIDENCE}")), 'must read "None found"'),
]
ACCEPT_CASES += [
    ("existing-resources-fields-absent", "fast", _fast_without_existing_resources),
    ("existing-resources-pf7-skipped-not-checked-row", "fast", _fast_skipped),
    ("existing-resources-empty-list-none-found", "fast", _fast_empty_list),
    ("existing-resources-two-resources-both-named", "fast", _fast_two_resources),
]
ACCOUNT_CONDITION = "The AWS account is shared with other teams, so confirm that new resources cannot collide with theirs"
ACCOUNT_ROW_FAST = "111122223333, non-production, shared with other teams: yes"
ACCOUNT_ROW_FULL = "111122223333, production, shared with other teams: no, acknowledged by you"
ACCOUNT_LABELS = {"test": "test", "non_production": "non-production", "production": "production", "unknown": "unknown"}


def _fast_as_go(d: Path) -> None:
    """The Fast golden carries a shared account, so its verdict is Proceed with conditions. Turn it back into
    an unshared account with the verdict Proceed, for the tests that need a clean "go" baseline."""
    def edit(p: dict) -> None:
        p["target"]["account"]["shared"] = False
        p["decisions"]["plan_verdict"].update(outcome="go", outcome_label="Proceed", conditions=[])
    json_edit("preferences.json", edit)(d)
    _both(
        html_sub('<p class="verdict-headline">Proceed with conditions</p>', '<p class="verdict-headline">Proceed</p>'),
        html_sub(
            f'<p class="list-label">Plan conditions</p>\n<ul>\n<li>{ACCOUNT_CONDITION}</li>\n</ul>\n<p class="list-label">Aurora option conditions</p>\n<p>No conditions apply.</p>\n',
            "<p>No conditions apply.</p>\n",
        ),
        html_sub(ACCOUNT_ROW_FAST, "111122223333, non-production, shared with other teams: no"),
        md_sub("Verdict: **Proceed with conditions**", "Verdict: **Proceed**"),
        md_sub(f"Plan conditions:\n\n- {ACCOUNT_CONDITION}\n\nAurora option conditions:\n\nNo conditions apply.\n", "No conditions apply.\n"),
        md_sub(ACCOUNT_ROW_FAST, "111122223333, non-production, shared with other teams: no"),
    )(d)


GO_BASELINE_CASES = {
    "verdict-go-with-pk-less-table",
    "verdict-go-with-needs-review-extension",
    "verdict-go-with-unsupported-extension",
    "verdict-go-ipv6-only",
    "verdict-go-rls-supabase-functions",
}
CASES = [(cid, key, _both(_fast_as_go, mutate) if cid in GO_BASELINE_CASES else mutate, frag) for cid, key, mutate, frag in CASES]


def _account_row(old_row: str, new_row: str):
    return _both(html_sub(old_row, new_row), md_sub(old_row, new_row))


def _fast_account(environment: str, *, shared: bool = True, acknowledged=None):
    """Fast golden with the account answers and the matching Section 5 row."""
    row = f"111122223333, {ACCOUNT_LABELS[environment]}, shared with other teams: {'yes' if shared else 'no'}"
    if acknowledged and environment in ("production", "unknown"):
        row += ", acknowledged by you"

    def edit(p: dict) -> None:
        account = {"id": "111122223333", "environment": environment, "shared": shared}
        if acknowledged is not None:
            account["acknowledged"] = acknowledged
        p["target"]["account"] = account

    return _both(json_edit("preferences.json", edit), _account_row(ACCOUNT_ROW_FAST, row))


def _fast_without_account(d: Path) -> None:
    json_edit("preferences.json", lambda p: p["target"].pop("account"))(d)
    _both(_drop(f"<tr><td>AWS account</td><td>{ACCOUNT_ROW_FAST}</td></tr>"), _drop(f"| AWS account | {ACCOUNT_ROW_FAST} |"))(d)


CASES += [
    # ---- AWS account safety (item 2, PF5)
    ("account-row-missing-fails", "fast", _both(line_remove("target-config", "<td>AWS account</td>"), _drop(f"| AWS account | {ACCOUNT_ROW_FAST} |")), 'needs an "AWS account" row'),
    ("account-row-missing-id-fails", "fast", _account_row(ACCOUNT_ROW_FAST, "999999999999, non-production, shared with other teams: yes"), "must show the account id 111122223333"),
    ("account-row-wrong-environment-label-fails", "fast", _account_row(ACCOUNT_ROW_FAST, "111122223333, production, shared with other teams: yes"), "must show the environment label for non_production"),
    ("account-row-shared-mismatch-fails", "fast", _account_row(ACCOUNT_ROW_FAST, "111122223333, non-production, shared with other teams: no"), 'must read "shared with other teams: yes"'),
    ("account-row-acknowledged-phrase-missing-fails", "full", _account_row(ACCOUNT_ROW_FULL, "111122223333, production, shared with other teams: no"), 'must say "acknowledged by you"'),
    ("account-shared-without-shared-condition-fails", "fast", _both(json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(conditions=["Confirm that new resources cannot collide with theirs"])), html_sub(ACCOUNT_CONDITION, "Confirm that new resources cannot collide with theirs"), md_sub(ACCOUNT_CONDITION, "Confirm that new resources cannot collide with theirs")), 'needs a condition that contains the word "shared"'),
    ("account-shared-blocks-go-fails", "fast", json_edit("preferences.json", lambda p: p["decisions"]["plan_verdict"].update(outcome="go")), 'verdict "go" is not allowed: the AWS account is shared with other teams'),
    ("account-production-confirmed-without-acknowledgement-fails", "fast", _fast_account("production"), "target.account.acknowledged must be true before the plan is confirmed"),
    ("account-unknown-confirmed-with-acknowledged-false-fails", "fast", _fast_account("unknown", acknowledged=False), "target.account.acknowledged must be true before the plan is confirmed"),
    ("account-bad-environment-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["account"].update(environment="staging")), "target.account.environment must be one of"),
    ("account-bad-id-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["account"].update(id="1234")), "target.account.id must be a 12-digit account id"),
    ("account-id-not-a-string-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["account"].update(id=111122223333)), "target.account.id must be a 12-digit account id"),
    ("account-shared-not-boolean-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["account"].update(shared="yes")), "target.account.shared must be true or false"),
    ("account-acknowledged-not-boolean-fails", "fast", json_edit("preferences.json", lambda p: p["target"]["account"].update(acknowledged="yes")), "target.account.acknowledged must be true or false"),
    ("account-not-an-object-fails", "fast", json_edit("preferences.json", lambda p: p["target"].update(account="111122223333")), "target.account must be an object"),
]
ACCEPT_CASES += [
    ("account-absent", "fast", _fast_without_account),
    ("account-environment-test-shared", "fast", _fast_account("test")),
    ("account-environment-non-production-not-shared", "fast", _fast_account("non_production", shared=False)),
    ("account-environment-production-acknowledged", "fast", _fast_account("production", acknowledged=True)),
    ("account-environment-unknown-acknowledged", "fast", _fast_account("unknown", acknowledged=True)),
    ("account-production-in-decision-mode-without-acknowledgement", "full", _both(json_edit("preferences.json", lambda p: p["target"]["account"].pop("acknowledged")), _account_row(ACCOUNT_ROW_FULL, "111122223333, production, shared with other teams: no"))),
]

# ---- automatic pause (item 6). The Fast golden prices two Serverless v2 instances at 74 and 62 dollars of compute.
# 308 awake hours at 1 ACU, at 0.12 and 0.10 per ACU-hour, gives 73.92 and 61.60 for two instances, so the
# rendered figures stay as they are and only the auto-pause inputs change.
AP_CONDITION = "The paused database takes about 15 seconds to resume, so the application must retry the first request after idle"
AP_NOTE = "Automatic pause: the first request after idle waits for a resume."
AP_Q17 = "308 awake hours per month at 1 ACU"
AP_Q17_HTML_OLD = "<td>Derived from the connection count</td>"
AP_Q17_MD_OLD = "| Q17 | Workload shape | Derived from the connection count | Sets the Serverless v2 ACU range |"
AP_NO_COND_HTML = '<p class="list-label">Aurora option conditions</p>\n<p>No conditions apply.</p>\n'
AP_NO_COND_MD = "Aurora option conditions:\n\nNo conditions apply.\n"
AP_RISK_HTML = '<tr><td>Resume wait after idle: the first request after a pause fails unless the application retries</td><td><span class="badge badge-impact-medium">Medium</span></td><td><span class="badge badge-like-high">High</span></td><td>Retry the request while the database resumes</td></tr>\n'
AP_RISK_MD = "| Resume wait after idle: the first request after a pause fails unless the application retries | Medium | High | Retry the request while the database resumes |\n"


def _fast_auto_pause(*, note: bool = True, q17: bool = True, condition: str | None = "recommended", risk_row: bool = False):
    """Fast golden turned into a development database priced with automatic pause, rendered everywhere the
    plan must show it. Each flag leaves one place out so a test can break it."""

    def cost_edit(c: dict) -> None:
        c["target"].update(auto_pause=True, awake_hours_per_month=308, awake_acu=1, acu_min=0)
        c["unit_rates"].append({"key": "acu_hour_savings_plan", "label": "Serverless v2 ACU-hour with Savings Plan", "rate": 0.1, "unit": "ACU-hr"})
        if note:
            _option(c, "serverless_v2")["notes"] = AP_NOTE
        if condition == "recommended":
            c["recommended"]["conditions"] = [AP_CONDITION]

    def prefs_edit(p: dict) -> None:
        p["business"]["environment"] = "development"
        p["target"]["cluster"]["capacity"]["acu_min"] = 0
        if q17:
            next(a for a in p["assumptions"] if a["id"] == "Q17")["value"] = AP_Q17
        if condition == "plan":
            p["decisions"]["plan_verdict"]["conditions"].append(AP_CONDITION)

    def apply(d: Path) -> None:
        json_edit("cost-estimate.json", cost_edit)(d)
        json_edit("preferences.json", prefs_edit)(d)
        steps = [
            html_sub("<td>Serverless v2, 0.5 to 2 ACU, on Graviton</td>", "<td>Serverless v2, 0 to 2 ACU, on Graviton</td>"),
            md_sub("| Capacity | Serverless v2, 0.5 to 2 ACU, on Graviton |", "| Capacity | Serverless v2, 0 to 2 ACU, on Graviton |"),
        ]
        if note:
            steps += [
                html_sub('<td class="num">Unknown</td><td>Recommended</td></tr>', f'<td class="num">Unknown</td><td>Recommended. {AP_NOTE}</td></tr>'),
                md_sub("| $78 | Unknown | Recommended |", f"| $78 | Unknown | Recommended. {AP_NOTE} |"),
            ]
        if q17:
            steps += [html_sub(AP_Q17_HTML_OLD, f"<td>{AP_Q17}</td>"), md_sub(AP_Q17_MD_OLD, AP_Q17_MD_OLD.replace("Derived from the connection count", AP_Q17))]
        if condition == "recommended":
            steps += [
                html_sub(AP_NO_COND_HTML, f'<p class="list-label">Aurora option conditions</p>\n<ul>\n<li>{AP_CONDITION}</li>\n</ul>\n'),
                md_sub(AP_NO_COND_MD, f"Aurora option conditions:\n\n- {AP_CONDITION}\n"),
            ]
        if condition == "plan":
            steps += [
                html_sub(f"<li>{ACCOUNT_CONDITION}</li>\n", f"<li>{ACCOUNT_CONDITION}</li>\n<li>{AP_CONDITION}</li>\n"),
                md_sub(f"- {ACCOUNT_CONDITION}\n", f"- {ACCOUNT_CONDITION}\n- {AP_CONDITION}\n"),
            ]
        for step in steps:
            step(d)
        if risk_row:
            html, md = d / "migration-plan.html", d / "migration-plan.md"
            h, m = _read(html), _read(md)
            end_html = '</tbody></table>\n</section>\n<section id="rollback-plan">'
            last_md_row = "| Application connection failures | High | Low | Test the connection string in staging, use Secrets Manager |\n"
            assert end_html in h and last_md_row in m
            _write(html, h.replace(end_html, AP_RISK_HTML + end_html, 1))
            _write(md, m.replace(last_md_row, last_md_row + AP_RISK_MD, 1))

    return apply


def _ap_cost(fn):
    return _both(_fast_auto_pause(), json_edit("cost-estimate.json", fn))


def _ap_prefs(fn):
    return _both(_fast_auto_pause(), json_edit("preferences.json", fn))


def _ap_rate(key: str, **changes):
    def edit(c: dict) -> None:
        next(r for r in c["unit_rates"] if r["key"] == key).update(changes)
    return _ap_cost(edit)


CASES += [
    # ---- automatic pause (item 6)
    ("auto-pause-compute-off-by-more-than-a-dollar-fails", "fast", _ap_cost(lambda c: c["target"].update(awake_hours_per_month=400)), "serverless_v2 monthly_compute 74 must be within $1"),
    ("auto-pause-savings-plan-compute-off-fails", "fast", _ap_rate("acu_hour_savings_plan", rate=0.2), "serverless_v2_savings_plan monthly_compute 62 must be within $1"),
    ("auto-pause-acu-min-half-fails", "fast", _ap_cost(lambda c: c["target"].update(acu_min=0.5)), "needs target.acu_min 0"),
    ("auto-pause-acu-min-missing-fails", "fast", _ap_cost(lambda c: c["target"].update(acu_min=None)), "needs target.acu_min 0"),
    ("auto-pause-preferences-acu-min-half-fails", "fast", _ap_prefs(lambda p: p["target"]["cluster"]["capacity"].update(acu_min=0.5)), "capacity.acu_min must be 0"),
    ("auto-pause-provisioned-model-fails", "fast", _ap_cost(lambda c: c["target"].update(capacity_model="provisioned")), 'target.capacity_model "serverless_v2"'),
    ("auto-pause-production-environment-fails", "fast", _ap_prefs(lambda p: p["business"].update(environment="production")), "development and staging databases only"),
    ("auto-pause-business-critical-environment-fails", "fast", _ap_prefs(lambda p: p["business"].update(environment="business-critical")), "development and staging databases only"),
    ("auto-pause-environment-missing-fails", "fast", _ap_prefs(lambda p: p["business"].update(environment=None)), "must name a non-production environment"),
    ("auto-pause-awake-hours-null-fails", "fast", _ap_cost(lambda c: c["target"].update(awake_hours_per_month=None)), "target.awake_hours_per_month must be a number"),
    ("auto-pause-awake-acu-null-fails", "fast", _ap_cost(lambda c: c["target"].update(awake_acu=None)), "target.awake_acu must be a number"),
    ("auto-pause-awake-hours-text-fails", "fast", _ap_cost(lambda c: c["target"].update(awake_hours_per_month="160")), "target.awake_hours_per_month must be a number"),
    ("auto-pause-awake-hours-above-a-month-fails", "fast", _ap_cost(lambda c: c["target"].update(awake_hours_per_month=800)), "cannot exceed 744 hours"),
    ("auto-pause-unit-rate-acu-hour-missing-fails", "fast", _ap_cost(lambda c: c.update(unit_rates=[r for r in c["unit_rates"] if r["key"] != "acu_hour"])), "unit_rates entry with key acu_hour"),
    ("auto-pause-unit-rate-savings-plan-missing-fails", "fast", _ap_cost(lambda c: c.update(unit_rates=[r for r in c["unit_rates"] if r["key"] != "acu_hour_savings_plan"])), "unit_rates entry with key acu_hour_savings_plan"),
    ("auto-pause-flag-not-boolean-fails", "fast", _ap_cost(lambda c: c["target"].update(auto_pause="yes")), "target.auto_pause must be true or false"),
    ("auto-pause-note-missing-fails", "fast", _fast_auto_pause(note=False), "automatic pause means the first request after idle waits for a resume"),
    ("auto-pause-note-without-automatic-pause-words-fails", "fast", _both(_fast_auto_pause(), _both(html_sub(f"Recommended. {AP_NOTE}", "Recommended. The database resumes."), md_sub(f"Recommended. {AP_NOTE}", "Recommended. The database resumes."))), "automatic pause means the first request after idle waits for a resume"),
    ("auto-pause-q17-row-missing-fails", "fast", _both(_fast_auto_pause(), line_remove("exec-assumptions", "<td>Q17</td>"), _drop(AP_Q17_MD_OLD.replace("Derived from the connection count", AP_Q17))), "needs a Q17 row"),
    ("auto-pause-q17-row-without-awake-hours-fails", "fast", _fast_auto_pause(q17=False), "Q17 row must show the awake hours (308)"),
    ("auto-pause-q17-row-without-awake-acu-fails", "fast", _both(_fast_auto_pause(q17=False), html_sub(AP_Q17_HTML_OLD, "<td>308 awake hours per month</td>"), md_sub(AP_Q17_MD_OLD, AP_Q17_MD_OLD.replace("Derived from the connection count", "308 awake hours per month"))), "Q17 row must show the awake ACU (1)"),
    ("auto-pause-resume-risk-or-condition-missing-fails", "fast", _fast_auto_pause(condition=None), "must mention the resume wait"),
]
ACCEPT_CASES += [
    ("auto-pause-priced-for-a-development-database", "fast", _fast_auto_pause()),
    ("auto-pause-resume-wait-as-a-plan-condition", "fast", _fast_auto_pause(condition="plan")),
    ("auto-pause-resume-wait-as-a-risk-row", "fast", _fast_auto_pause(condition=None, risk_row=True)),
    ("auto-pause-environment-staging", "fast", _ap_prefs(lambda p: p["business"].update(environment="staging"))),
    ("auto-pause-environment-non-production", "fast", _ap_prefs(lambda p: p["business"].update(environment="non_production"))),
    ("auto-pause-fields-absent-from-the-cost-file", "fast", json_edit("cost-estimate.json", lambda c: [c["target"].pop(k) for k in ("auto_pause", "awake_hours_per_month", "awake_acu")])),
    ("auto-pause-false-ignores-the-awake-fields", "fast", json_edit("cost-estimate.json", lambda c: c["target"].update(auto_pause=False, awake_hours_per_month=None, awake_acu=0.5))),
]
@pytest.mark.parametrize("case_id,key,mutate", ACCEPT_CASES, ids=[c[0] for c in ACCEPT_CASES])
def test_validator_accepts_legitimate_input(case_id, key, mutate, tmp_path):
    d, mode = _copy(key, tmp_path)
    mutate(d)
    assert _run(d, mode) == [], case_id


def test_parse_html_records_doctype_and_structure_issues():
    builder = v.parse_html_checked("<!doctype HTML><html><body><div><table><tr><td>x</div></p></body></html>")
    assert builder.doctype == "doctype html"
    assert builder.unclosed == {"table": 1}
    assert builder.stray_end_tags == {"p": 1}


def test_node_hidden_covers_aria_hidden_and_inline_style():
    root = v.parse_html(
        '<body><div aria-hidden="true"><section id="a"></section></div>'
        '<section id="b" style="Display : None"></section>'
        '<section id="c" style="visibility: hidden"></section><section id="d"></section></body>'
    )
    assert [n.attrs["id"] for n in v.find_all(root, "section")] == ["d"]


def test_md_tables_split_on_unescaped_pipes_only_and_skip_fences():
    md = "intro\n\n| a | b\\|c |\n| :--- | ---: |\n| 1 | 2 |\n\n```\n| x | y |\n| - | - |\n```\n"
    tables = v._md_tables(md)
    assert tables == [{"headers": ["a", "b\\|c"], "rows": [["1", "2"]]}]


def test_contrast_helper_matches_known_wcag_ratios():
    assert v._contrast_issues("body{color:#000000;background:#ffffff}") == []
    assert v._contrast_issues(".x{color:#777777;background:#ffffff}") != []  # 4.48:1
    assert v._contrast_issues(".x{color:#767676;background:#ffffff}") == []  # 4.54:1
    # a text-only rule is checked against the page and card backgrounds
    assert v._contrast_issues("body{background:#f6f8fa} section{background:#fff} .m{color:#777777}") != []
    assert v._contrast_issues("body{background:#f6f8fa} section{background:#fff} .m{color:#59636e}") == []
    # contents links need 7:1; border-color must not be read as a text colour
    assert v._contrast_issues("body{background:#fff} .toc a{color:#0969da}") != []  # 5.1:1
    assert v._contrast_issues("body{background:#fff} .toc a{color:#0550ae}") == []
    assert v._contrast_issues("body{background:#fff} .x{border-color:#eeeeee}") == []


def test_twin_comparison_reports_only_the_first_mismatch_per_table(tmp_path):
    d, mode = _copy("full", tmp_path)
    md_sub("| Realtime | No | n/a |", "| Realtime | Yes | maybe |")(d)
    errors = [e for e in _run(d, mode) if "differs from the HTML" in e]
    assert len(errors) == 1, errors


@pytest.mark.parametrize("case_id,key,mutate,fragment", CASES, ids=[c[0] for c in CASES])
def test_validator_rejects_mutation(case_id, key, mutate, fragment, tmp_path):
    d, mode = _copy(key, tmp_path)
    mutate(d)
    errors = _run(d, mode)
    assert errors, f"{case_id}: validator accepted a broken report"
    assert _has(errors, fragment), f"{case_id}: expected {fragment!r} in {errors}"


@pytest.mark.parametrize("target", ["html", "markdown", "json"])
@pytest.mark.parametrize("label,secret", sorted(SECRET_SAMPLES.items()))
def test_validator_rejects_secrets_without_echoing_them(label, secret, target, tmp_path):
    d, mode = _copy("full", tmp_path)
    if target == "html":
        html_sub("<footer>", f"<p>{secret}</p><footer>")(d)
    elif target == "markdown":
        md_append(secret)(d)
    else:
        json_edit("cost-estimate.json", lambda c: c["pricing_source"].update(note=secret))(d)
    errors = _run(d, mode)
    assert _has(errors, "possible secret")
    assert _has(errors, label.split()[0])
    assert not any(secret in e for e in errors), "the matched value must never be echoed"


def test_environment_variable_references_are_not_secrets(tmp_path):
    d, mode = _copy("full", tmp_path)
    md_append("password = $DATABASE_PASSWORD")(d)
    html_sub("<footer>", "<p>password = $DATABASE_PASSWORD</p><footer>")(d)
    assert not _has(_run(d, mode), "possible secret")


# --------------------------------------------------------------------------- Fast Path vs Full Path risk rule


def _trim_fast_risks(d: Path) -> None:
    line_remove("exec-risks", "Extended downtime")(d)
    line_remove("exec-risks", "Application connection failures")(d)


def test_one_risk_row_passes_on_fast_path(tmp_path):
    d, mode = _copy("fast", tmp_path)
    _trim_fast_risks(d)
    md_p = d / "migration-plan.md"
    text = _read(md_p)
    text = "\n".join(
        ln for ln in text.split("\n") if "Extended downtime" not in ln and "Application connection failures" not in ln
    )
    _write(md_p, text)
    assert _run(d, mode) == []


def test_one_risk_row_fails_on_full_path(tmp_path):
    d, mode = _copy("fast", tmp_path)
    _trim_fast_risks(d)
    json_edit("preferences.json", lambda p: p["decisions"].update(path_mode="full_path"))(d)
    assert _has(_run(d, mode), "exec-risks needs at least 3 rows")


def test_full_path_with_two_risk_rows_fails(tmp_path):
    d, mode = _copy("full", tmp_path)
    for needle in ("Extended downtime", "Performance degradation", "Application connection", "Replication lag", "pgsodium", "8 row-level", "replacements not started"):
        line_remove("exec-risks", needle)(d)
    assert _has(_run(d, mode), "at least 3 rows")


def test_ipv6_only_source_passes_when_dual_stack_guidance_is_named(tmp_path):
    # The full golden uses the hybrid path, which needs the online route sentence as well.
    d, mode = _copy("full", tmp_path)
    ipv6_only_with(DUAL_STACK_ONLY, v.IPV6_ONLINE_ROUTE_SENTENCE)(d)
    assert _run(d, mode) == []
def test_ipv6_only_native_path_with_only_the_route_names_passes(tmp_path):
    d, mode = _copy("full", tmp_path)
    ipv6_only_with(DUAL_STACK_ONLY, "The online route is DMS in dual-stack mode.")(d)
    assert _run(d, mode) == []
def test_ipv6_only_native_path_without_the_route_names_is_rejected(tmp_path):
    d, mode = _copy("full", tmp_path)
    ipv6_only_with(DUAL_STACK_ONLY)(d)
    assert _has(_run(d, mode), "must name the DMS dual-stack route or the IPv4 add-on route")
def test_ipv6_only_offline_path_needs_no_route_sentence(tmp_path):
    d, mode = _copy("full", tmp_path)
    ipv6_only_with(DUAL_STACK_ONLY, path="offline")(d)
    errors = _run(d, mode)
    assert not _has(errors, "must name the DMS dual-stack route or the IPv4 add-on route")
def test_route_sentence_is_neutral_wording():
    assert not v.find_ipv6_claim(v.IPV6_ONLINE_ROUTE_SENTENCE)
# --------------------------------------------------------------------------- unit tests


def test_canonical_money_rounds_monthly_and_keeps_small_cents():
    assert v.canonical_money(112.9) == "113"
    assert v.canonical_money(97) == "97"
    assert v.canonical_money(0.12) == "0.12"
    assert v.canonical_money(0) == "0.00"
    assert v.canonical_money(1.999) == "2"


def test_canonical_money_rounds_half_up_not_half_even():
    # Defect 8: the old int(round()) gave 98, 1234 and 2 for these.
    assert v.canonical_money(98.5) == "99"
    assert v.canonical_money(1234.5) == "1235"
    assert v.canonical_money(2.5) == "3"
    assert v.canonical_money(0.125) == "0.13"
    assert v.canonical_money(0.135) == "0.14"
    assert str(v.round_half_up(76.5)) == "77"
    assert str(v.round_half_up(-76.5)) == "-77"


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True])
def test_round_half_up_rejects_non_finite_and_bool(bad):
    with pytest.raises(ValueError):
        v.round_half_up(bad)


def test_html_parser_ignores_comments_templates_and_hidden():
    root = v.parse_html(
        '<body><!-- <section id="a"> --><template><section id="b"></section></template>'
        '<div hidden><section id="c"></section></div><section id="d"></section></body>'
    )
    ids = [n.attrs["id"] for n in v.find_all(root, "section")]
    assert ids == ["d"]


def test_missing_migration_directory_is_an_error(tmp_path):
    errors = v.validate(tmp_path / "x.html", "decision", tmp_path / "nope")
    assert _has(errors, "does not exist")


# --------------------------------------------------------------------------- CLI


def _cli(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run(  # nosec B603 - fixed interpreter and script path, no shell
        [sys.executable, str(SCRIPT), *args], capture_output=True, text=True, cwd=PLUGIN_ROOT
    )


@pytest.mark.parametrize("key", ["full", "fast"])
def test_cli_prints_report_ok_for_goldens(key):
    src, mode = GOLDENS[key]
    r = _cli(str(src / "migration-plan.html"), "--mode", mode, "--migration-dir", str(src))
    assert r.returncode == 0, r.stderr
    assert r.stdout.strip() == f"REPORT_OK | structure=complete | sections=13/13 | mode={mode}"


def test_cli_requires_migration_dir_and_mode():
    html = str(FULL / "migration-plan.html")
    r = _cli(html, "--mode", "decision")
    assert r.returncode == 2 and "--migration-dir" in r.stderr
    r = _cli(html, "--migration-dir", str(FULL))
    assert r.returncode == 2 and "--mode" in r.stderr
    r = _cli(html, "--mode", "full", "--migration-dir", str(FULL))
    assert r.returncode == 2


def test_cli_reports_failures_on_stderr(tmp_path):
    d, mode = _copy("full", tmp_path)
    html_sub("<h2>Top Risks</h2>", "<h2>Risks</h2>")(d)
    r = _cli(str(d / "migration-plan.html"), "--mode", mode, "--migration-dir", str(d))
    assert r.returncode == 1
    assert r.stdout == ""
    assert r.stderr.startswith("REPORT_FAIL | file=")
    assert "  - section" in r.stderr


# --------------------------------------------------------------------------- crash probes (defect 12)


def _deep_nest(tag: str, depth: int):
    """Open `depth` elements and never close them, plus a wrong <title> so the
    run must still fail after the deep tree was parsed and every check ran."""
    def apply(d: Path) -> None:
        html_sub("<footer>", f"<{tag}>" * depth + "<footer>")(d)
        html_sub("<title>Supabase to Aurora PostgreSQL Migration Plan</title>", "<title>Plan</title>")(d)
    return apply


def _deep_json(d: Path) -> None:
    _write(d / "preferences.json", "[" * 100000 + "]" * 100000)


# (id, golden, mutation, fragment that must appear in stderr)
CRASH_PROBES = [
    ("deep-div-3000", "full", _deep_nest("div", 3000), "<title>"),
    ("deep-span-200000", "full", _deep_nest("span", 200000), "<title>"),
    ("deep-json-100000", "full", _deep_json, "preferences.json is not valid JSON"),
    ("nul-bytes-in-report", "full", html_sub("<footer>", "<p>x\x00y</p><footer>"), "NUL byte"),
    ("unavailable-is-a-string", "full", json_edit("source-inventory.json", lambda i: i.update(unavailable="x")), "unavailable must be a list"),
    ("assumption-id-is-an-integer", "full", json_edit("preferences.json", lambda p: p["assumptions"].append({"id": 5, "status": "defaulted"})), "string id"),
]


@pytest.mark.parametrize("probe_id,key,mutate,fragment", CRASH_PROBES, ids=[p[0] for p in CRASH_PROBES])
def test_crash_probe_fails_closed_without_a_traceback(probe_id, key, mutate, fragment, tmp_path):
    d, mode = _copy(key, tmp_path)
    mutate(d)
    r = _cli(str(d / "migration-plan.html"), "--mode", mode, "--migration-dir", str(d))
    assert r.returncode == 1, f"{probe_id}: {r.stderr[:300]}"
    assert r.stdout == ""
    assert r.stderr.startswith("REPORT_FAIL | file="), r.stderr[:200]
    assert "Traceback" not in r.stderr
    assert fragment in r.stderr, f"{probe_id}: {fragment!r} not in {r.stderr[:400]}"


def test_main_never_shows_a_traceback_for_an_unexpected_exception(tmp_path, monkeypatch, capsys):
    d, mode = _copy("full", tmp_path)

    def boom(*_args, **_kwargs):
        raise RuntimeError("synthetic")

    monkeypatch.setattr(v, "validate", boom)
    rc = v.main([str(d / "migration-plan.html"), "--mode", mode, "--migration-dir", str(d)])
    err = capsys.readouterr().err
    assert rc == 1
    assert err.startswith("REPORT_FAIL | file=")
    assert "internal error (RuntimeError)" in err and "Traceback" not in err


def test_walk_and_rendered_text_survive_very_deep_nesting():
    root = v.parse_html("<body>" + "<div>" * 50000 + "deep text" + "</div>" * 50000 + "</body>")
    assert len(list(v.walk(root))) == 50001
    assert "deep text" in v.rendered_text(root)[0]


# --------------------------------------------------------------------------- registration


def test_fixture_prefix_and_contract_entries_are_registered():
    manifest = json.loads(_read(PLUGIN_ROOT / "scripts" / "artifact-contracts.json"))
    assert manifest["fixture_prefixes"]["supabase-"] == "supabase-to-aws"
    entries = manifest["skills"]["supabase-to-aws"]
    assert set(entries) == {
        "source-inventory.json", "preferences.json", "cost-estimate.json",
        "mobilize-results.json", "migrate-results.json", "modernize-results.json",
    }
    for name, entry in entries.items():
        assert (PLUGIN_ROOT / entry["shape"]).is_file(), f"{name} shape file missing"
        assert entry["root_heading"] == name


def test_baseline_has_no_supabase_entries():
    baseline = _read(PLUGIN_ROOT / "scripts" / "artifact-contracts-baseline.json")
    assert "supabase" not in baseline.lower()


def _artifacts_cli(*args: str) -> dict:
    r = subprocess.run(  # nosec B603 - fixed interpreter and script path, no shell
        [sys.executable, str(PLUGIN_ROOT / "scripts" / "validate-artifacts.py"), *args],
        capture_output=True,
        text=True,
        cwd=PLUGIN_ROOT,
    )
    assert r.returncode == 0, r.stdout + r.stderr
    return json.loads(r.stdout)


def test_fixture_corpus_passes_artifact_lint_without_baselining_supabase():
    report = _artifacts_cli("--fixtures", "--json")
    assert report["errors"] == []
    assert not [b for b in report["baselined"] if "supabase" in b["artifact"]]


@pytest.mark.parametrize("key", ["full", "fast"])
def test_goldens_pass_run_dir_lint(key):
    src, _ = GOLDENS[key]
    report = _artifacts_cli("--run-dir", str(src), "--skill", "supabase-to-aws", "--no-baseline", "--json")
    assert report["errors"] == []


# --------------------------------------------------------------------------- template and validator agree


def _template() -> str:
    return _read(TEMPLATE)


def test_template_lists_the_same_sections_and_titles_as_the_validator():
    rows = re.findall(r"^\|\s*(\d+)\s*\|\s*`([a-z-]+)`\s*\|\s*([^|]+?)\s*\|", _template(), re.M)
    assert [r[1] for r in rows] == v.SECTION_ORDER
    assert [int(r[0]) for r in rows] == list(range(1, 14))
    assert {r[1]: r[2] for r in rows} == v.SECTION_TITLES


def test_template_names_the_same_vocabulary_as_the_validator():
    text = _template()
    for name in v.DECISION_NAMES:
        assert f"`{name}`" in text, name
    for anchor in v.COST_ANCHOR_NAMES:
        assert anchor in text, anchor
    for label in v.PRICING_METHOD_LABELS.values():
        assert label in text, label
    for path, label in v.PATH_LABELS.items():
        assert f"`{path}` {label}" in text, path
    for phrase in (v.REPORT_TITLE, *v.FEATURE_ROWS, *v.PHASE_NAMES, v.CONDITIONS_H3, v.FLIP_H3, v.ASSUMPTIONS_H3, v.DEFERRED_H3, v.OPEN_ITEMS_H3):
        assert phrase in text, phrase
    assert "--mode decision" in text and "--mode confirmed" in text and "--migration-dir" in text
    assert "<SKILL_BASE>/scripts/validate-supabase-migration-plan.py" in text
    for header in (v.RISK_HEADERS, ["Decision", "Choice", "Justification"], ["ID", "What", "Result"]):
        for word in header:
            assert f"`{word}`" in text, word


def test_template_decision_name_set_matches_golden_summaries():
    for src, _ in GOLDENS.values():
        rows = [r for r in v._md_table_rows(_read(src / "decision-summary.md")) if r and r[0] != "Decision"]
        assert [r[0] for r in rows] == v.DECISION_NAMES


def _style_block(html: str) -> str:
    m = re.search(r"<style>.*?</style>", html, re.S)
    assert m
    return m.group(0)


def test_template_css_equals_the_golden_css():
    m = re.search(r"```html\n(<style>.*?</style>)\n```", _template(), re.S)
    assert m, "template must carry the CSS block"
    for src, _ in GOLDENS.values():
        assert _style_block(_read(src / "migration-plan.html")) == m.group(1)


def _template_css() -> str:
    m = re.search(r"```html\n(<style>.*?</style>)\n```", _template(), re.S)
    assert m
    return m.group(1)


def test_template_css_has_no_custom_properties_or_var():
    blocks = [_template_css()] + [_style_block(_read(src / "migration-plan.html")) for src, _ in GOLDENS.values()]
    for css in blocks:
        assert "var(" not in css
        assert ":root" not in css
        assert not re.search(r"(?<![\w-])--[A-Za-z0-9_-]+\s*:", css)
    assert v._css_issues(re.sub(r"</?style>", "", _template_css())) == []


def test_css_validator_message_names_the_previewer_problem():
    issues = v._css_issues(":root{--a:#fff} p{color:var(--a)}")
    assert len(issues) == 3
    assert all("literal colours" in i and "sandboxed previewers" in i for i in issues)


def test_toc_link_rule_has_colour_underline_cursor_hover_and_contrast():
    css = _template_css()
    link = v._bodies(css, ".toc a")
    assert re.search(r"(?<![\w-])color:\s*(#[0-9a-f]{6})", link)
    assert "text-decoration: underline" in link
    assert "cursor: pointer" in link
    assert v._bodies(css, ".toc a:hover").strip()
    colour = re.search(r"(?<![\w-])color:\s*(#[0-9a-f]{6})", link).group(1)
    for background in ("#ffffff", "#f6f8fa"):
        assert v._ratio(colour, background) >= 7.0, background
    assert re.search(r'<p class="toc-title">Contents</p>', _template())


def test_section_spacing_within_limit():
    css = _template_css()
    assert v._section_spacing_issues(css) == []
    section = v._declarations(v._bodies(css, "section"))
    top, bottom = v._box_sides(section["padding"])
    margin_bottom = v._box_sides(section["margin"])[1]
    assert top + bottom + margin_bottom <= 2.0
    assert re.fullmatch(r"1px solid #[0-9a-f]{6}", section["border"])
    assert "margin-bottom: 0" in v._bodies(css, "section > :last-child")
    # the mobile override must not widen the gap
    assert v._section_spacing_issues(css.replace("section { padding: 0.75rem 0.9rem; }", "section { padding: 1.3rem 0.9rem; }"))


def test_all_template_text_pairs_meet_aa():
    assert v._contrast_issues(_template_css()) == []


def test_template_and_goldens_state_the_feature_status_wording():
    assert "Never write `Not needed` in a Status cell" in _template()


def test_template_documents_literal_colours_only():
    text = _template()
    assert "literal colours only" in text.lower()
    assert "sandboxed previewers" in text


def test_template_documents_the_footer_and_twin_footer():
    text = _template()
    assert "Generated by Supabase to AWS Migration Advisor - draft for review; verify figures before sign-off." in text
    assert "_Draft for review; verify figures before sign-off._" in text
    assert len(text.splitlines()) <= 450


def test_cost_schema_defines_the_anchors_the_validator_requires():
    schema = _read(SKILL_DIR / "references" / "shared" / "schema-cost-estimate.md")
    for anchor in v.COST_ANCHOR_NAMES:
        assert anchor in schema, anchor
    for key in v.OPTION_KEYS:
        assert key in schema, key


def test_template_and_script_are_registered_in_the_skill_entry_point():
    skill = _read(SKILL_DIR / "SKILL.md")
    assert "report-template.md" in skill
    assert "validate-supabase-migration-plan.py" in skill
    assert (SKILL_DIR / "scripts" / "validate-supabase-migration-plan.py").is_file()
    shared = _read(SKILL_DIR / "references" / "shared" / "README.md")
    assert "report-template.md" in shared and "validate-supabase-migration-plan.py" in shared
    fixtures = _read(PLUGIN_ROOT / "fixtures" / "README.md")
    assert "supabase-plan-gate/" in fixtures


# --------------------------------------------------------------------------- Assess wiring

ASSESS = SKILL_DIR / "references" / "phases" / "assess"
CONFIRM = ASSESS / "assess-confirm.md"


def _option_block(letter: str, next_letter: str) -> str:
    text = _read(CONFIRM)
    start = text.index(f"**{letter}:")
    end = text.index(f"**{next_letter}:", start)
    return text[start:end]


def test_assess_confirm_wires_the_validator_and_the_gate():
    confirm = _read(CONFIRM)
    assert "validate-supabase-migration-plan.py" in confirm
    assert "--mode decision" in confirm
    assert "--mode confirmed" in confirm
    assert "--migration-dir" in confirm
    assert "migration-plan.html" in confirm and "migration-plan.md" in confirm
    assert "REPORT_FAIL" in confirm and "REPORT_OK" in confirm
    for label in (
        "[A] Confirm and continue to Mobilize",
        "[B] Save the plan and stop here",
        "[C] Adjust",
    ):
        assert label in confirm, label
    for token in ("run_mode", "decide", "decide_and_execute", "plan_confirmed", "plan_verdict"):
        assert token in confirm, token
    assert "Does this look correct? Ready to proceed?" in confirm
    assert "Only after the user confirms should you begin execution" in confirm


def test_plan_is_written_and_validated_before_the_question_is_asked():
    confirm = _read(CONFIRM)
    assert confirm.index("## Step 3: Write the plan pack") < confirm.index("Does this look correct? Ready to proceed?")
    assert confirm.index("--mode decision") < confirm.index("Does this look correct? Ready to proceed?")


def test_option_a_validates_before_advancing_state():
    block = _option_block("A", "B")
    assert block.index("--mode confirmed") < block.index('run_mode: "decide_and_execute"')
    assert block.index("--mode confirmed") < block.index('phases.assess: "completed"')
    assert 'current_phase: "mobilize"' in block
    assert "approver" in block and "confirmed_on" in block


def test_option_b_sets_state_and_does_nothing_else():
    block = _option_block("B", "C")
    assert 'run_mode: "decide"' in block
    assert 'current_phase: "assess"' in block
    assert 'phases.assess: "in_progress"' in block
    assert "pending" in block
    assert "Nothing is created on AWS" in block
    assert "no application code" in block
    assert "continue the migration" in block
    for banned in ("terraform", "git checkout", "git config", "git push"):
        assert banned not in block, banned
    assert not re.search(r"\baws\s+[a-z0-9-]+", block), "Option B must not run an AWS CLI command"


def test_option_c_regenerates_and_clears_run_mode():
    block = _read(CONFIRM)
    block = block[block.index("**C:") : block.index("### Resume rule")]
    assert "--mode decision" in block
    assert "run_mode" in block and "overwrite" in block


def test_resume_rule_is_documented_in_assess_confirm_assess_and_skill():
    confirm = _read(CONFIRM)
    rule = confirm[confirm.index("### Resume rule") :]
    assert "run_mode" in rule and "decide" in rule and "do not redo A1 to A4" in rule
    assess = _read(ASSESS / "assess.md")
    assert "HARD GATE" in assess
    assert "decide_and_execute" in assess and "do not redo A1 to A4" in assess
    assert "fast_path or full_path" not in assess
    skill = _read(SKILL_DIR / "SKILL.md")
    assert "Resume rule" in skill and "`run_mode` `decide`" in skill


def test_assess_orchestrator_names_the_new_outputs():
    assess = _read(ASSESS / "assess.md")
    for token in ("cost-estimate.json", "migration-plan.html", "migration-plan.md", "report-template.md", "migration_id", "last_updated"):
        assert token in assess, token


def test_assess_cost_writes_cost_estimate_json():
    cost = _read(ASSESS / "assess-cost.md")
    assert "Step 4b" in cost
    assert cost.count("cost-estimate.json") >= 3
    assert "schema-cost-estimate.md" in cost
    assert "null" in cost and "unknown" in cost
    # Pricing guidance is untouched.
    assert "Query 1: Provisioned on-demand compute" in cost
    assert "Provisioned 1-Year RI (No Upfront)" in cost


def test_run_mode_option_b_is_defined_in_readme_and_catalog():
    for name in ("README.md", "intake-catalog.md"):
        text = _read(SKILL_DIR / "references" / "shared" / name)
        assert "`decide`: [B]" in text, name
        assert "`decide_and_execute`: [A]" in text, name


def test_assess_confirm_keeps_the_existing_gates():
    confirm = _read(CONFIRM)
    for token in (
        "CUTOVER GATE",
        "migration/aurora-refactor",
        "git config user.email",
        "Cost interpretation rule",
        "Security rule enforced here",
        "Online Migration from IPv6-Only Supabase Sources",
    ):
        assert token in confirm, token
    assert "Aurora cannot make outbound IPv6" not in confirm


# --------------------------------------------------------------------------- shipped-file hygiene


NEW_SHIPPED_FILES = [
    SCRIPT,
    TEMPLATE,
    *sorted(p for p in FIXTURES.rglob("*") if p.is_file()),
]
BANNED_CASE_SENSITIVE = [
    r"\bHeroku\b",
    r"\bGCP\b",
    r"\bAzure\b",
    r"the Power\b",
    r"POWER\.md",
    r"Kiro Power",
]
SOURCE_OWNER_HANDLE_SHA256 = "b06b8cf751a739872526d97ae8f1a109a9a2d4ac6f25a87b0bcd36216e4cdbb3"
BANNED_ANY_CASE = [r"\bmaster\b", r"\bslave\b", r"whitelist", r"blacklist"]


@pytest.mark.parametrize("path", NEW_SHIPPED_FILES, ids=[p.name for p in NEW_SHIPPED_FILES])
def test_new_shipped_files_are_clean(path):
    text = _read(path)
    for pattern in BANNED_CASE_SENSITIVE:
        assert not re.search(pattern, text), f"{path.name}: {pattern}"
    for pattern in BANNED_ANY_CASE:
        assert not re.search(pattern, text, re.I), f"{path.name}: {pattern}"
    for token in set(re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{3,}", text)):
        assert hashlib.sha256(token.lower().encode()).hexdigest() != SOURCE_OWNER_HANDLE_SHA256, path.name
    assert not re.search(r"cannot\s+(?:make\s+)?outbound\s+IPv6", text, re.I), path.name
    assert not v.BANNED_IPV6_RE.search(text), path.name
    assert not ipv6_claim_in_file(path), f"{path.name}: sentence-level IPv6 claim"
    for label, pattern in v.SECRET_PATTERNS:
        assert not pattern.search(text), f"{path.name}: {label}"


def test_validator_script_stays_stdlib_only():
    text = _read(SCRIPT)
    imports = set(re.findall(r"^(?:from|import)\s+([A-Za-z_][\w]*)", text, re.M))
    allowed = {
        "__future__", "argparse", "datetime", "decimal", "html", "json", "math", "pathlib", "re", "sys",
        "unicodedata",
    }
    assert imports <= allowed, imports


def test_full_golden_has_no_spelled_out_duration():
    for name in ("cost-estimate.json", "migration-plan.html", "migration-plan.md"):
        assert "two weeks" not in _read(FULL / name).lower(), name



def test_cost_schema_documents_pricing_basis() -> None:
    schema = _read(SKILL_DIR / "references" / "shared" / "schema-cost-estimate.md")
    assert '"pricing_basis": "live|approximate"' in schema
    assert "REQUIRED" in schema.split('"pricing_basis"')[1].split("\n")[0]
    cost = _read(SKILL_DIR / "references" / "phases" / "assess" / "assess-cost.md")
    assert "Pricing basis per option" in cost and "Approximate." in cost
    assert "pricing_basis" in _template()


def test_goldens_carry_pricing_basis_on_every_option() -> None:
    for src, _ in GOLDENS.values():
        options = json.loads(_read(src / "cost-estimate.json"))["options"]
        assert [o["pricing_basis"] for o in options if o["key"].endswith("savings_plan_1yr") or o["key"] == "serverless_v2_savings_plan"] == ["approximate", "approximate"]
        assert all(o["pricing_basis"] in ("live", "approximate") for o in options)


def test_rls_off_alone_is_not_a_go_blocker() -> None:
    ctx = type("Ctx", (), {})()
    ctx.inventory = {"rls": {"public_tables_without_rls": 8, "policies": 0, "policies_using_supabase_functions": 0}}
    assert v._go_blockers(ctx) == []
    assert v._rls_off_count(ctx) == 8
    ctx.inventory = {"rls": {"public_tables_without_rls": True}}
    assert v._rls_off_count(ctx) == 0


def test_fast_path_risk_cap_and_rls_trigger_are_documented_in_the_template() -> None:
    text = _template()
    assert v.MAX_RISK_ROWS == {"fast_path": 4}
    assert "At most four rows" in text
    assert "security exposure first" in text
    assert "generic data-loss row is kept" in text
    assert "`Decision needed`" in text
    assert "not a `go` blocker" in text
    analysis = _read(SKILL_DIR / "references" / "phases" / "assess" / "assess-analysis.md")
    assert "row-level security disabled on tables exposed through the public API key" in analysis
    assert "security exposure first" in analysis


@pytest.mark.parametrize("value,text", [(160, "160"), (160.0, "160"), (0.5, "0.5"), (308, "308"), (1, "1"), (2.5, "2.5")])
def test_auto_pause_numbers_are_written_the_way_a_person_writes_them(value, text) -> None:
    assert v._plain_number(value) == text


def test_auto_pause_documented_defaults_price_one_instance_at_9_60_and_6_40(tmp_path) -> None:
    """The documented default (160 awake hours at 0.5 ACU, one instance, ACU rate 0.12) is 9.60 per month.
    Only the formula is judged here: the rendered figures of the golden are not rebuilt."""
    d, mode = _copy("fast", tmp_path)
    _fast_auto_pause()(d)

    def defaults(c: dict) -> None:
        c["target"].update(awake_hours_per_month=160, awake_acu=0.5, reader_included=False)
        next(r for r in c["unit_rates"] if r["key"] == "acu_hour_savings_plan").update(rate=0.08)
        _option(c, "serverless_v2")["monthly_compute"] = 9.6
        _option(c, "serverless_v2_savings_plan")["monthly_compute"] = 6.4

    json_edit("cost-estimate.json", defaults)(d)
    assert not _has(_run(d, mode), "must be within $1")
    json_edit("cost-estimate.json", lambda c: _option(c, "serverless_v2").update(monthly_compute=11))(d)
    assert _has(_run(d, mode), "serverless_v2 monthly_compute 11 must be within $1")


def test_auto_pause_check_is_in_the_validator_checks_list() -> None:
    assert v.check_auto_pause in v.CHECKS
    assert v.CHECKS.index(v.check_auto_pause) < v.CHECKS.index(v.check_state)


def test_non_pause_compute_formula_is_not_enforced() -> None:
    """The Fast golden's Serverless v2 compute (74) is not 0.5 ACU times 730 hours times 0.12 times two instances
    (87.6), so the validator must not enforce the old formula. The Full golden happens to fit it."""
    for key, expected_fits in (("full", True), ("fast", False)):
        src = GOLDENS[key][0]
        cost = json.loads(_read(src / "cost-estimate.json"))
        target = cost["target"]
        rate = next(r["rate"] for r in cost["unit_rates"] if r["key"] == "acu_hour")
        formula = target["acu_min"] * 730 * rate * (2 if target["reader_included"] else 1)
        compute = _option(cost, "serverless_v2")["monthly_compute"]
        assert (abs(compute - formula) <= 1) is expected_fits, key


# --------------------------------------------------------------------------- current Supabase plan and monthly cost
def _html_p(sentence: str) -> str:
    return f"<p>{sentence}</p>"


def _drop_cost_source(d: Path) -> None:
    """Remove current_monthly_source from both JSON files and its source line from the plan."""
    json_edit("cost-estimate.json", lambda c: c["source"].pop("current_monthly_source", None))(d)
    json_edit("preferences.json", lambda p: p["source"].pop("current_monthly_source", None))(d)
    for line in v.CURRENT_COST_SOURCE_LINES.values():
        html = _read(d / "migration-plan.html")
        if _html_p(line) in html:
            html_sub(_html_p(line) + "\n", "")(d)
            md_sub(line + "\n\n", "")(d)


def test_free_golden_validates_and_states_the_zero_baseline():
    html = _read(FREE / "migration-plan.html")
    md = _read(FREE / "migration-plan.md")
    assert v.validate(FREE / "migration-plan.html", "confirmed", FREE) == []
    cost = json.loads(_read(FREE / "cost-estimate.json"))
    assert cost["source"]["plan"] == "Free" and cost["source"]["current_monthly"] == 0
    assert cost["source"]["current_monthly_source"] == "mcp"
    assert cost["interpretation"]["aurora_costs_more"] is True
    for text in (html, md):
        assert v.ZERO_BASELINE_SENTENCE in text
        assert v.FREE_PLAN_CHANGE_SENTENCES["always_on"] in text
        assert v.CURRENT_COST_SOURCE_LINES["mcp"] in text
        assert "Adds cost" in text
    assert "%" not in md
    narrative = " ".join([cost["recommended"]["rationale"], *cost["interpretation"]["drivers"]]).casefold()
    assert "saving" not in narrative and "cheaper" not in narrative


@pytest.mark.parametrize("key", ["full", "fast", "free"])
def test_current_monthly_source_is_optional(key, tmp_path):
    d, mode = _copy(key, tmp_path)
    _drop_cost_source(d)
    assert "current_monthly_source" not in _read(d / "cost-estimate.json")
    assert _run(d, mode) == []


def test_free_plan_with_auto_pause_needs_the_other_change_sentence(tmp_path):
    d, mode = _copy("free", tmp_path)

    def cost(c: dict) -> None:
        c["target"].update(auto_pause=True, awake_hours_per_month=308, awake_acu=1, acu_min=0)
        c["unit_rates"].append({"key": "acu_hour_savings_plan", "label": "Serverless v2 ACU-hour with Savings Plan", "rate": 0.1, "unit": "ACU-hr"})

    json_edit("cost-estimate.json", cost)(d)
    json_edit("preferences.json", lambda p: (p["business"].update(environment="development"), p["target"]["cluster"]["capacity"].update(acu_min=0)))(d)
    assert _has(_run(d, mode), "Free-plan change sentence")
    html_sub(_html_p(v.FREE_PLAN_CHANGE_SENTENCES["always_on"]), _html_p(v.FREE_PLAN_CHANGE_SENTENCES["auto_pause"]))(d)
    md_sub(v.FREE_PLAN_CHANGE_SENTENCES["always_on"], v.FREE_PLAN_CHANGE_SENTENCES["auto_pause"])(d)
    assert not _has(_run(d, mode), "Free-plan change sentence")


def test_paid_plan_stated_at_zero_still_gets_the_zero_baseline_sentence_only(tmp_path):
    d, mode = _copy("free", tmp_path)
    json_edit("cost-estimate.json", lambda c: c["source"].update(plan="Pro", current_monthly_source="user_stated"))(d)
    json_edit("preferences.json", lambda p: p["source"].update(current_monthly_source="user_stated"))(d)
    html_sub(_html_p(v.CURRENT_COST_SOURCE_LINES["mcp"]), _html_p(v.CURRENT_COST_SOURCE_LINES["user_stated"]))(d)
    md_sub(v.CURRENT_COST_SOURCE_LINES["mcp"], v.CURRENT_COST_SOURCE_LINES["user_stated"])(d)
    html_sub(_html_p(v.FREE_PLAN_CHANGE_SENTENCES["always_on"]) + "\n", "")(d)
    md_sub(v.FREE_PLAN_CHANGE_SENTENCES["always_on"] + "\n\n", "")(d)
    assert _run(d, mode) == []


FREE_PLAN_SPELLINGS = ["Free", "free", "  FREE ", "Free tier", "free plan", "Free  Plan"]
NOT_FREE_PLAN_SPELLINGS = ["Pro", "Team", "Freelance", "Free trial", "Pro (free credit)", None, ""]


@pytest.mark.parametrize("plan", FREE_PLAN_SPELLINGS)
def test_is_free_plan_accepts_the_free_spellings(plan):
    assert v.is_free_plan(plan) is True


@pytest.mark.parametrize("plan", NOT_FREE_PLAN_SPELLINGS + [0, ["Free"], {"plan": "Free"}])
def test_is_free_plan_rejects_other_plans_and_non_strings(plan):
    assert v.is_free_plan(plan) is False


@pytest.mark.parametrize("plan", FREE_PLAN_SPELLINGS)
def test_each_free_spelling_requires_the_free_change_sentence_at_zero_baseline(plan, tmp_path):
    d, mode = _copy("free", tmp_path)
    json_edit("cost-estimate.json", lambda c: c["source"].update(plan=plan))(d)
    assert _run(d, mode) == []
    html_sub(_html_p(v.FREE_PLAN_CHANGE_SENTENCES["always_on"]) + "\n", "")(d)
    md_sub(v.FREE_PLAN_CHANGE_SENTENCES["always_on"] + "\n\n", "")(d)
    assert _has(_run(d, mode), "Free-plan change sentence")


@pytest.mark.parametrize("plan", [p for p in NOT_FREE_PLAN_SPELLINGS if isinstance(p, str) and p])
def test_other_plan_names_at_zero_baseline_do_not_require_the_free_change_sentence(plan, tmp_path):
    d, mode = _copy("free", tmp_path)
    json_edit("cost-estimate.json", lambda c: c["source"].update(plan=plan))(d)
    html_sub(_html_p(v.FREE_PLAN_CHANGE_SENTENCES["always_on"]) + "\n", "")(d)
    md_sub(v.FREE_PLAN_CHANGE_SENTENCES["always_on"] + "\n\n", "")(d)
    assert not _has(_run(d, mode), "Free-plan change sentence")


def _cost(fn):
    return json_edit("cost-estimate.json", fn)


def _prefs(fn):
    return json_edit("preferences.json", fn)


def _both(*fns):
    def apply(d: Path) -> None:
        for fn in fns:
            fn(d)
    return apply


SOURCE_ONE_OF = "must be one of mcp, user_stated, unknown"
IFF = "current_monthly_source is unknown if and only if"
SOURCE_MISMATCH = "cost-estimate.json and preferences.json disagree on source.current_monthly_source"
SOURCE_CASES = [
    ("source-invalid-cost-file", "free", _cost(lambda c: c["source"].update(current_monthly_source="dashboard")), "cost-estimate.json: source.current_monthly_source " + SOURCE_ONE_OF),
    ("source-invalid-preferences", "free", _prefs(lambda p: p["source"].update(current_monthly_source="dashboard")), "preferences.json: source.current_monthly_source " + SOURCE_ONE_OF),
    ("source-mismatch-mcp-vs-user-stated", "free", _prefs(lambda p: p["source"].update(current_monthly_source="user_stated")), SOURCE_MISMATCH),
    ("source-mismatch-user-stated-vs-unknown", "full", _prefs(lambda p: p["source"].update(current_monthly_source="unknown")), SOURCE_MISMATCH),
    ("source-empty-string", "full", _cost(lambda c: c["source"].update(current_monthly_source="")), SOURCE_ONE_OF),
    ("source-null-value", "full", _cost(lambda c: c["source"].update(current_monthly_source=None)), SOURCE_ONE_OF),
    ("source-unknown-with-a-number", "full", _cost(lambda c: c["source"].update(current_monthly_source="unknown")), IFF),
    ("source-mcp-with-null-figure", "fast", _cost(lambda c: c["source"].update(current_monthly_source="mcp")), IFF),
    ("source-user-stated-with-null-figure", "fast", _cost(lambda c: c["source"].update(current_monthly_source="user_stated")), IFF),
    ("source-mcp-with-status-unknown", "full", _cost(lambda c: c["source"].update(current_monthly_source="mcp", current_monthly_status="unknown")), "needs current_monthly_status provided"),
    ("free-percentage-on-an-option", "free", _cost(lambda c: c["options"][0].update(vs_source_pct=12)), "must be null when current_monthly is 0"),
    ("free-percentage-on-recommended", "free", _cost(lambda c: c["recommended"].update(vs_source_pct=12)), "must be null when current_monthly is 0"),
    ("free-aurora-costs-more-false", "free", _cost(lambda c: c["interpretation"].update(aurora_costs_more=False)), "aurora_costs_more must be true"),
    ("free-aurora-costs-more-null", "free", _cost(lambda c: c["interpretation"].update(aurora_costs_more=None)), "aurora_costs_more must be true"),
    ("free-missing-source-line-html", "free", html_sub(_html_p(v.CURRENT_COST_SOURCE_LINES["mcp"]) + "\n", ""), "exec-costs must contain the source line"),
    ("free-missing-source-line-twin", "free", md_sub(v.CURRENT_COST_SOURCE_LINES["mcp"] + "\n\n", ""), "migration-plan.md must contain the source line"),
    ("free-wrong-source-line", "free", _cost(lambda c: c["source"].update(current_monthly_source="user_stated")), "exec-costs must contain the source line"),
    ("free-missing-zero-sentence-html", "free", html_sub(_html_p(v.ZERO_BASELINE_SENTENCE) + "\n", ""), "exec-costs must contain the zero-baseline sentence"),
    ("free-missing-zero-sentence-twin", "free", md_sub(v.ZERO_BASELINE_SENTENCE + "\n\n", ""), "migration-plan.md must contain the zero-baseline sentence"),
    ("free-missing-change-sentence-html", "free", html_sub(_html_p(v.FREE_PLAN_CHANGE_SENTENCES["always_on"]) + "\n", ""), "exec-costs must contain the Free-plan change sentence"),
    ("free-missing-change-sentence-twin", "free", md_sub(v.FREE_PLAN_CHANGE_SENTENCES["always_on"] + "\n\n", ""), "migration-plan.md must contain the Free-plan change sentence"),
    ("user-stated-missing-source-line-html", "full", html_sub(_html_p(v.CURRENT_COST_SOURCE_LINES["user_stated"]) + "\n", ""), "exec-costs must contain the source line"),
    ("user-stated-missing-source-line-twin", "full", md_sub(v.CURRENT_COST_SOURCE_LINES["user_stated"] + "\n\n", ""), "migration-plan.md must contain the source line"),
    ("unknown-missing-source-line-html", "fast", html_sub(_html_p(v.CURRENT_COST_SOURCE_LINES["unknown"]) + "\n", ""), "exec-costs must contain the source line"),
    ("unknown-missing-source-line-twin", "fast", md_sub(v.CURRENT_COST_SOURCE_LINES["unknown"] + "\n\n", ""), "migration-plan.md must contain the source line"),
]


@pytest.mark.parametrize("case_id,key,mutate,fragment", SOURCE_CASES, ids=[c[0] for c in SOURCE_CASES])
def test_validator_rejects_a_bad_current_cost_source(case_id, key, mutate, fragment, tmp_path):
    d, mode = _copy(key, tmp_path)
    mutate(d)
    errors = _run(d, mode)
    assert errors, f"{case_id}: validator accepted a broken report"
    assert _has(errors, fragment), f"{case_id}: expected {fragment!r} in {errors}"


@pytest.mark.parametrize("key", ["full", "fast", "free"])
def test_equal_current_monthly_source_in_both_files_is_accepted(key, tmp_path):
    d, mode = _copy(key, tmp_path)
    cost = json.loads(_read(d / "cost-estimate.json"))["source"]["current_monthly_source"]
    prefs = json.loads(_read(d / "preferences.json"))["source"]["current_monthly_source"]
    assert cost == prefs
    assert not _has(_run(d, mode), "disagree on source.current_monthly_source")
    assert _run(d, mode) == []


@pytest.mark.parametrize("key", ["full", "fast", "free"])
def test_source_missing_from_preferences_is_not_compared(key, tmp_path):
    d, mode = _copy(key, tmp_path)
    json_edit("preferences.json", lambda p: p["source"].pop("current_monthly_source", None))(d)
    assert _run(d, mode) == []


@pytest.mark.parametrize("key", ["full", "fast", "free"])
def test_source_missing_from_the_cost_file_is_not_compared(key, tmp_path):
    d, mode = _copy(key, tmp_path)
    json_edit("cost-estimate.json", lambda c: c["source"].pop("current_monthly_source", None))(d)
    errors = _run(d, mode)
    assert not _has(errors, "disagree on source.current_monthly_source")


def test_an_invalid_value_in_one_file_reports_the_enum_error_not_a_mismatch(tmp_path):
    d, mode = _copy("free", tmp_path)
    json_edit("preferences.json", lambda p: p["source"].update(current_monthly_source="dashboard"))(d)
    errors = _run(d, mode)
    assert _has(errors, "preferences.json: source.current_monthly_source " + SOURCE_ONE_OF)
    assert not _has(errors, "disagree on source.current_monthly_source")


def test_zero_baseline_with_a_paid_recommendation_must_not_claim_savings_percentages(tmp_path):
    d, mode = _copy("free", tmp_path)
    html_sub("Adds cost", "-100%")(d)
    errors = _run(d, mode)
    assert errors


def test_shipped_cost_sentences_are_neutral_and_carry_no_plan_price():
    for sentence in [v.ZERO_BASELINE_SENTENCE, *v.FREE_PLAN_CHANGE_SENTENCES.values(), *v.CURRENT_COST_SOURCE_LINES.values()]:
        assert not v.find_ipv6_claim(sentence)
        assert not re.search(r"\b(?:Pro|Team|Enterprise)\b[^.\n|]{0,30}\$\s?\d", sentence)
        assert not re.findall(r"\$\s?[1-9]", sentence), sentence
        assert not v.LABOUR_RE.search(sentence)
    assert "not a saving" in v.FREE_PLAN_CHANGE_SENTENCES["always_on"] and "not a saving" in v.FREE_PLAN_CHANGE_SENTENCES["auto_pause"]
    assert "stays available all the time" in v.FREE_PLAN_CHANGE_SENTENCES["always_on"]
    assert "always-on" not in v.FREE_PLAN_CHANGE_SENTENCES["auto_pause"].casefold()
    assert "pauses when idle" in v.FREE_PLAN_CHANGE_SENTENCES["auto_pause"]
