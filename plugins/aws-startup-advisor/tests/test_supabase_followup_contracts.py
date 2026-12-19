"""Contract tests for the follow-up fixes to the supabase-to-aws skill.
Section C pins the extension label rule. Sections B and A follow the IPv6 verification status and the
current Supabase plan and monthly cost.
"""
from __future__ import annotations
import importlib.util
import json
import re
from pathlib import Path
PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
REFS = SKILL_DIR / "references"
FIXTURES = PLUGIN_ROOT / "fixtures"
def _ref(rel: str) -> str:
    return (REFS / rel).read_text(encoding="utf-8")
# ---------------------------------------------------------------------------- C: extension labels
# Keep in step with SUPABASE_ONLY_EXTENSIONS in test_supabase_to_aws_contracts.py.
SUPABASE_ONLY = ("supabase_vault", "pg_graphql", "pgsodium", "pg_net", "pg_jsonschema", "pgjwt")
def _label_violations(inventory: dict) -> list[str]:
    """Supabase-only extensions that a documentation or cluster check labelled anything but unsupported."""
    return [
        e["name"]
        for e in inventory.get("extensions", [])
        if e.get("name") in SUPABASE_ONLY and e.get("aurora_source") in ("docs", "cluster") and e.get("aurora") != "unsupported"
    ]
def test_assess_rule_labels_supabase_only_extensions_unsupported() -> None:
    audit = _ref("phases/assess/assess-analysis.md").split("### Extensions Audit")[1].split("\n### ")[0]
    assert "is `unsupported` when it is one of the Supabase-only extensions below, and `needs_review` otherwise" in audit
    assert "Each one gets `unsupported`" in audit
    for name in SUPABASE_ONLY:
        assert f"`{name}`" in audit, name
def test_no_golden_labels_a_checked_supabase_only_extension_needs_review() -> None:
    inventories = [
        p for top in ("supabase-plan-gate", "supabase-e2e-scenario") for p in (FIXTURES / top).rglob("source-inventory.json")
    ]
    checked = 0
    for path in inventories:
        inventory = json.loads(path.read_text(encoding="utf-8"))
        checked += sum(
            1
            for e in inventory.get("extensions", [])
            if e.get("name") in SUPABASE_ONLY and e.get("aurora_source") in ("docs", "cluster")
        )
        assert _label_violations(inventory) == [], str(path.relative_to(PLUGIN_ROOT))
    assert checked >= 2, "the pin must see at least the pgsodium and supabase_vault entries"
def test_pin_catches_a_needs_review_label() -> None:
    path = FIXTURES / "supabase-plan-gate" / "after-plan-saved" / "source-inventory.json"
    inventory = json.loads(path.read_text(encoding="utf-8"))
    assert _label_violations(inventory) == []
    for e in inventory["extensions"]:
        if e["name"] == "pgsodium":
            e["aurora"] = "needs_review"
    assert _label_violations(inventory) == ["pgsodium"]
# ---------------------------------------------------------------------------- B: IPv6 verification status
def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
def _validator():
    return _load("validate_supabase_followup", SKILL_DIR / "scripts" / "validate-supabase-migration-plan.py")
def _helper():
    return _load("render_supabase_followup", SKILL_DIR / "scripts" / "render-supabase-migration-plan.py")
IPV6_SECTION_HEADING = "### Online Migration from IPv6-Only Supabase Sources"
def _ipv6_section() -> str:
    text = _ref("shared/prerequisites-and-connectivity.md")
    assert IPV6_SECTION_HEADING in text
    return text.split(IPV6_SECTION_HEADING)[1].split("\n## ")[0].split("\n### ")[0]
def _troubleshooting_entry() -> str:
    text = _ref("shared/troubleshooting.md")
    heading = "### Subscription worker connection to an IPv6-only publisher times out"
    assert heading in text
    return text.split(heading)[1].split("\n## ")[0].split("\n### ")[0]
def _status_rows(section: str) -> list[str]:
    block = section.split("#### Verification status")[1].split("\n**")[0]
    rows = [line for line in block.splitlines() if line.startswith("|")]
    return rows[2:]  # header and separator
def test_ipv6_verification_status_table_is_present() -> None:
    section = _ipv6_section()
    assert "#### Verification status" in section
    rows = _status_rows(section)
    assert len(rows) == 5
    header = [line for line in section.split("#### Verification status")[1].splitlines() if line.startswith("|")][0]
    for column in ("Route", "Status", "Evidence", "Checked", "Before you rely on it"):
        assert column in header, column
    # row 0: full load verified in a test run with the corrected settings (not a CDC claim)
    assert "DMS dual-stack, full load" in rows[0]
    assert "corrected settings" in rows[0] and "Full load only" in rows[0]
    assert "CDC verified" not in rows[0]
    # row 1: CDC apply stays "Verified by the user"; the latest test run did not cover it
    assert "DMS CDC apply" in rows[1] and "Verified by the user" in rows[1]
    assert "did not cover CDC" in rows[1]
    # row 2: a direct subscription from a private writer timed out; the mechanism is not documented
    lowered = rows[2].casefold()
    for phrase in ("native logical replication", "ipv6-only publisher", "17.6", "17.9", "timed out", "mechanism not documented"):
        assert phrase in lowered, phrase
    assert "not yet validated" not in lowered and "re-test before relying on it" not in lowered
    # row 3: a publicly accessible writer, verified in one test run; row 4: the relay
    lowered = rows[3].casefold()
    for phrase in ("publicly accessible", "verified in one test run", "17.9"):
        assert phrase in lowered, phrase
    lowered = rows[4].casefold()
    for phrase in ("relay", "verified in one test run", "17.9", "sslmode=require"):
        assert phrase in lowered, phrase
def test_ipv6_retest_steps_are_seven_bullets_or_fewer() -> None:
    section = _ipv6_section()
    block = section.split("**Re-test the native route**")[1]
    bullets = [line for line in block.splitlines() if line.startswith("- ")]
    assert 5 <= len(bullets) <= 7
    joined = "\n".join(bullets)
    for needle in (
        "DUAL", "rds.logical_replication", "reboot", "connect = false", "ALTER SUBSCRIPTION", "ENABLE",
        "dblink", "hostaddr", "mutually exclusive",
        "describe-db-log-files", "download-db-log-file-portion", "control",
        # the slot is created on the source before ENABLE, and everything is cleaned up afterwards
        "pg_create_logical_replication_slot", "pgoutput", "pg_drop_replication_slot", "DROP PUBLICATION", "DROP ROLE",
        "ALTER SUBSCRIPTION <name> DISABLE", "slot_name = NONE",
        "DROP SUBSCRIPTION",
    ):
        assert needle in joined, needle
    # order: the slot is created before the subscription is enabled, cleanup comes last
    assert joined.index("pg_create_logical_replication_slot") < joined.index("ALTER SUBSCRIPTION")
    assert bullets[-1].startswith("- Clean up")
BANNED_WORDS = re.compile(r"\b(bug|issue|problem|limitation|known defect|broken)\b", re.I)
BANNED_PHRASES = re.compile(
    r"does not support|doesn't support|cannot make|can't make|unable to make|cannot connect outbound|Aurora does not support IPv6", re.I
)
def test_ipv6_section_has_no_banned_claims() -> None:
    validator = _validator()
    for label, text in (("section", _ipv6_section()), ("troubleshooting", _troubleshooting_entry())):
        assert not BANNED_WORDS.search(text), label
        assert not BANNED_PHRASES.search(text), label
        assert not validator.find_ipv6_claim(text), label
    assert "Aurora PostgreSQL supports IPv6" in _ipv6_section()
def test_ipv6_section_has_no_real_identifiers() -> None:
    for text in (_ipv6_section(), _troubleshooting_entry()):
        assert not re.search(r"[0-9a-f]{1,4}(?::[0-9a-f]{0,4}){3,}", text, re.I)
        assert not re.search(r"(?<!\d)\d{12}(?!\d)", text)
        assert "arn:aws" not in text
        assert not re.search(r"\b[a-z]{20}\.supabase\.co", text)
        assert not re.search(r"\b(?:vpc|subnet|sg|eigw|igw)-[0-9a-f]{8,}", text)
REPEATED_IPV6_GUIDANCE = (
    "phases/assess/assess-clarify.md",
    "phases/assess/assess-confirm.md",
    "phases/assess/assess-analysis.md",
    "phases/mobilize/mobilize.md",
    "phases/mobilize/mobilize-replication.md",
    "shared/strategy-reference.md",
    "shared/migration-overview.md",
    "shared/feature-mapping-platform.md",
    "shared/intake-catalog.md",
    "shared/troubleshooting.md",
)
def test_repeated_ipv6_guidance_points_to_verification_status() -> None:
    for rel in REPEATED_IPV6_GUIDANCE:
        text = _ref(rel)
        assert "Verification status" in text, rel
        assert "dual-stack" in text.casefold(), rel
        assert "IPv4 add-on" in text, rel
def test_plan_recommendation_names_dms_or_add_on_for_ipv6_only_native_paths() -> None:
    helper, validator = _helper(), _validator()
    assert helper.IPV6_ONLINE_ROUTE_SENTENCE == validator.IPV6_ONLINE_ROUTE_SENTENCE
    assert helper.NATIVE_REPLICATION_PATHS == validator.NATIVE_REPLICATION_PATHS == ("online-native-replication", "hybrid")
    assert helper.IPV6_ONLINE_ROUTE_SENTENCE in _ref("shared/report-template.md")
    sentence = helper.IPV6_ONLINE_ROUTE_SENTENCE
    assert "DMS in dual-stack mode" in sentence and "IPv4 add-on" in sentence and "timed out in the tests" in sentence
    assert "relay" in sentence and "publicly accessible" in sentence and "not yet validated" not in sentence
    assert not BANNED_WORDS.search(sentence) and not BANNED_PHRASES.search(sentence)
    assert not validator.find_ipv6_claim(sentence)
# ---------------------------------------------------------------------------- A: current Supabase plan and monthly cost
DATE_RE = re.compile(r"20\d\d-\d\d-\d\d")
Q2_QUESTION = (
    "I could not read your Supabase plan from here. Which plan is the project on (Free, Pro, Team or Enterprise), "
    "and what do you pay per month in total? The Billing page of your organization in the Supabase dashboard shows both. "
    '"Unknown" is fine.'
)
def _skill_md_files() -> list[Path]:
    return [SKILL_DIR / "SKILL.md", *sorted(REFS.rglob("*.md"))]
def _d10_bullet() -> str:
    text = _ref("phases/assess/assess-discover.md")
    return text.split("- Plan and monthly cost (D10).")[1].split("\n- Application stack")[0]
def test_discover_detects_the_plan_before_asking() -> None:
    bullet = _d10_bullet()
    for needle in (
        "get_organization", "list_projects", "get_project", "project_ref", "read-only",
        "scoped to one project", "cannot read the plan", "Never call `get_cost`",
        "Do not edit the MCP configuration", "do not suggest removing `project_ref`",
        "current_monthly_source", "`mcp`", "`user_stated`", "assess-cost.md",
    ):
        assert needle in bullet, needle
    assert DATE_RE.search(bullet), "the documentation check date must be stated next to the MCP facts"
    # detection comes first, the question last
    assert bullet.index("get_organization") < bullet.index("ask the one short question")
def test_mcp_plan_subsection_states_what_is_exposed_and_the_date() -> None:
    text = _ref("shared/prerequisites-and-connectivity.md")
    heading = "#### What the Supabase MCP can tell the skill about the plan"
    assert heading in text
    block = text.split(heading)[1].split("\n#### ")[0]
    for needle in ("get_organization", "project_ref", "get_cost", "No tool returns a monthly bill", "supabase.com/docs/guides/getting-started/mcp"):
        assert needle in block, needle
    assert DATE_RE.search(block)
def test_get_cost_is_only_described_as_not_a_bill() -> None:
    seen = 0
    for path in _skill_md_files():
        for line in path.read_text(encoding="utf-8").splitlines():
            if "get_cost" in line and not path.name.startswith("test_"):
                seen += 1
                assert any(p in line for p in ("Never call", "not the bill", "monthly bill")), f"{path.name}: {line[:100]}"
    assert seen >= 2
def test_q2_question_text_and_unknown_is_accepted() -> None:
    cost = _ref("phases/assess/assess-cost.md")
    step1 = cost.split("### Step 1")[1].split("### Step 2")[0]
    assert Q2_QUESTION in step1
    assert "Billing" in step1 and '"Unknown"' in step1 and "ask one short question" in step1
    assert "Never invent or estimate a plan price" in step1
    assert "assess-cost.md" in _ref("phases/assess/assess-clarify.md")
def test_schema_and_catalog_document_the_field_and_its_rules() -> None:
    schema = _ref("shared/schema-cost-estimate.md")
    assert '"current_monthly_source": "mcp|user_stated|unknown"' in schema
    for needle in (
        "is `unknown` if and only if `current_monthly` is null",
        "`mcp` and `user_stated` need a number and `current_monthly_status` `provided`",
        "When `current_monthly` is `0`, every `vs_source_pct` is null",
        "OPTIONAL",
    ):
        assert needle in schema, needle
    assert '"current_monthly_source": "mcp|user_stated|unknown"' in _ref("shared/intake-catalog.md")
    assert "current_monthly_source" in _ref("shared/intake-catalog.md").split("## Validation checklist")[1]
def test_confirm_recap_shows_the_source_and_the_free_plan_increase() -> None:
    confirm = _ref("phases/assess/assess-confirm.md")
    assert "<mcp | stated by you | unknown>" in confirm
    assert "increase of $N per month (the Supabase plan is Free, so no percentage)" in confirm
    assert "never calls it a saving" in confirm
    assert "Current Supabase cost: unknown" in confirm  # earlier rule stays
def test_template_documents_the_cost_sentences_and_stays_free_of_plan_prices() -> None:
    helper, validator = _helper(), _validator()
    template = _ref("shared/report-template.md")
    assert helper.CURRENT_COST_SOURCE_LINES == validator.CURRENT_COST_SOURCE_LINES
    assert helper.ZERO_BASELINE_SENTENCE == validator.ZERO_BASELINE_SENTENCE
    assert helper.FREE_PLAN_CHANGE_SENTENCES == validator.FREE_PLAN_CHANGE_SENTENCES
    for sentence in (helper.ZERO_BASELINE_SENTENCE, *helper.CURRENT_COST_SOURCE_LINES.values(), *helper.FREE_PLAN_CHANGE_SENTENCES.values()):
        assert sentence in template
PLAN_PRICE_RE = re.compile(r"\b(?:Pro|Team|Enterprise)\b[^.\n|]{0,30}\$\s?\d")
def test_no_skill_file_hardcodes_a_supabase_plan_price() -> None:
    for path in _skill_md_files():
        text = path.read_text(encoding="utf-8")
        match = PLAN_PRICE_RE.search(text)
        assert match is None, f"{path.name}: {match.group(0) if match else ''}"
    for sentence in (_helper().ZERO_BASELINE_SENTENCE, *_helper().FREE_PLAN_CHANGE_SENTENCES.values()):
        assert not PLAN_PRICE_RE.search(sentence)
FREE_PLAN_SAMPLES = [
    "Free", "free", "  FREE ", "Free tier", "free plan", "Free  Plan", "\tFree\nplan",
    "Pro", "Team", "Enterprise", "Freelance", "Free trial", "Pro (free credit)", "freeplan", "Free plan 2", "", "   ",
    None, 0, 1, True, ["Free"], {"plan": "Free"},
]
def test_free_plan_detection_agrees_between_helper_and_validator() -> None:
    helper, validator = _helper(), _validator()
    assert helper.FREE_PLAN_NAMES == validator.FREE_PLAN_NAMES == frozenset({"free", "free tier", "free plan"})
    for sample in FREE_PLAN_SAMPLES:
        assert helper.is_free_plan(sample) == validator.is_free_plan(sample), repr(sample)
    assert [s for s in FREE_PLAN_SAMPLES if helper.is_free_plan(s)] == [
        "Free", "free", "  FREE ", "Free tier", "free plan", "Free  Plan", "\tFree\nplan",
    ]
def test_schema_cost_estimate_documents_the_free_plan_spellings() -> None:
    text = _ref("shared/schema-cost-estimate.md")
    assert "`Free tier` and `Free plan`" in text
    assert "`Freelance`, `Free trial`" in text
    assert "`is_free_plan`" in text
