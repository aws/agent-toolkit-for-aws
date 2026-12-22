"""Contract tests for the supabase-to-aws skill.

The skill is prose, so these checks pin the structure that other files and the
user-facing gates depend on: frontmatter, the files the entry point lists, the
intake catalog IDs, and the gates that must not be silently deleted.
"""
from __future__ import annotations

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
SKILL_MD = SKILL_DIR / "SKILL.md"
REFS = SKILL_DIR / "references"
CATALOG = REFS / "shared" / "intake-catalog.md"
REAL_PROJECT_REF_SHA256 = "8699f0e4b539e0190441802bbc24cfae52ac91c244939ae9d1eb0dd997ce547c"

EXPECTED_FILES = [
    "phases/assess/assess.md",
    "phases/assess/assess-discover.md",
    "phases/assess/assess-clarify.md",
    "phases/assess/assess-decisions.md",
    "phases/assess/assess-analysis.md",
    "phases/assess/assess-cost.md",
    "phases/assess/assess-confirm.md",
    "phases/mobilize/mobilize.md",
    "phases/mobilize/mobilize-target.md",
    "phases/mobilize/mobilize-replication.md",
    "phases/migrate/migrate.md",
    "phases/migrate/migrate-small-copy.md",
    "phases/migrate/migrate-cutover.md",
    "phases/modernize/modernize.md",
    "shared/README.md",
    "shared/behavioral-rules.md",
    "shared/intake-catalog.md",
    "shared/schema-source-inventory.md",
    "shared/schema-cost-estimate.md",
    "shared/schema-mobilize-results.md",
    "shared/schema-migrate-results.md",
    "shared/schema-modernize-results.md",
    "shared/stage-reports.md",
    "shared/report-template.md",
    "shared/discovery-queries.md",
    "shared/migration-drivers.md",
    "shared/strategy-reference.md",
    "shared/prerequisites-and-connectivity.md",
    "shared/route-b2-relay-recipe.md",
    "shared/feature-mapping-platform.md",
    "shared/feature-mapping-app-refactor.md",
    "shared/data-api-app-guide.md",
    "shared/feature-mapping-vercel-dms-cost.md",
    "shared/auth-comparison.md",
    "shared/aws-amplify-when-it-fits.md",
    "shared/aurora-capabilities.md",
    "shared/aurora-pg-best-practices.md",
    "shared/database-operations.md",
    "shared/migration-overview.md",
    "shared/troubleshooting.md",
]

# Names from the source migration guide that must not survive in the ported text.
# No file is exempt: the shipped skill carries no old-name to new-path map.
STALE_TOKENS = [
    r"0[1-4]-(assess|mobilize|migrate|modernize)-phase",
    r"supabase-migration-(feature-mapping|strategy-reference)",
    r"supabase-prerequisites-and-connectivity",
    r"auth-comparison-supabase-vs-aurora",
    r"aurora-capabilities-reference",
    r"database-operations-reference",
    r"postgresql-migration-overview",
    r"agent-behavioral-rules",
    r"readSteering",
    r"POWER\.md",
]


def _frontmatter(text: str) -> dict[str, str]:
    m = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert m, "SKILL.md must start with a YAML frontmatter block"
    out: dict[str, str] = {}
    for line in m.group(1).split("\n"):
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip().strip('"')
    return out


def test_frontmatter_matches_directory_and_limits() -> None:
    fm = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
    assert set(fm) == {"name", "description"}
    assert fm["name"] == SKILL_DIR.name == "supabase-to-aws"
    assert 20 <= len(fm["description"]) <= 1024


def test_expected_files_exist_and_are_listed_in_skill_md() -> None:
    skill = SKILL_MD.read_text(encoding="utf-8")
    for rel in EXPECTED_FILES:
        assert (REFS / rel).is_file(), f"missing {rel}"
        assert Path(rel).name in skill, f"SKILL.md 'Files in This Skill' omits {rel}"


def test_no_file_exceeds_context_budget() -> None:
    for f in SKILL_DIR.rglob("*.md"):
        lines = len(f.read_text(encoding="utf-8").splitlines())
        assert lines <= 800, f"{f.relative_to(SKILL_DIR)} has {lines} lines (budget ~800)"


def test_no_stale_power_names() -> None:
    pattern = re.compile("|".join(STALE_TOKENS))
    for f in SKILL_DIR.rglob("*.md"):
        hit = pattern.search(f.read_text(encoding="utf-8"))
        assert not hit, f"{f.relative_to(SKILL_DIR)} still contains {hit.group(0)!r}"


def _catalog_rows(prefix: str) -> list[list[str]]:
    rows = []
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        m = re.match(rf"^\| ({prefix}\d+) \|(.*)\|\s*$", line)
        if m:
            rows.append([m.group(1)] + [c.strip() for c in m.group(2).split("|")])
    return rows


def test_catalog_ids_are_unique_contiguous_and_cite_an_origin() -> None:
    for prefix, count in (("PF", 7), ("D", 14), ("Q", 26)):
        rows = _catalog_rows(prefix)
        ids = [r[0] for r in rows]
        assert ids == [f"{prefix}{i}" for i in range(1, count + 1)], f"{prefix} ids drifted: {ids}"
        for r in rows:
            assert r[-1], f"{r[0]} has no Origin"


def test_every_discovery_id_has_a_section_in_discovery_queries() -> None:
    text = (REFS / "shared" / "discovery-queries.md").read_text(encoding="utf-8")
    for i in range(1, 15):
        assert re.search(rf"^## D{i}:", text, re.M), f"discovery-queries.md lacks a D{i} section"


def test_intake_asks_region_existing_cluster_and_target_proposal() -> None:
    q = {r[0]: r[1] for r in _catalog_rows("Q")}
    assert "region" in q["Q8"].lower()
    assert "profile" in q["Q9"].lower()
    assert "existing aurora cluster" in q["Q10"].lower()
    assert "database name" in q["Q11"].lower() and "postgres" in q["Q11"]


def test_aws_profile_question_is_always_asked_with_a_default() -> None:
    rows = {r[0]: r for r in _catalog_rows("Q")}
    q9 = rows["Q9"]
    # columns: id, question, asked when, batch, default, origin
    assert q9[2].lower().startswith("always"), "Q9 must be asked unconditionally"
    assert q9[3] == "2"
    assert "default" in q9[4].lower()
    clarify = (REFS / "phases" / "assess" / "assess-clarify.md").read_text(encoding="utf-8")
    assert "Q9, always asked" in clarify
    assert "Q5 (confirmation), Q8, Q9, Q10" in clarify


def test_gates_are_present() -> None:
    skill = SKILL_MD.read_text(encoding="utf-8")
    confirm = (REFS / "phases" / "assess" / "assess-confirm.md").read_text(encoding="utf-8")
    assess = (REFS / "phases" / "assess" / "assess.md").read_text(encoding="utf-8")
    assert "Intake is mandatory" in skill
    assert "HARD GATE" in assess
    assert "CUTOVER GATE" in confirm
    assert "Does this look correct? Ready to proceed?" in confirm
    assert "migration/aurora-refactor" in confirm
    assert "git config user.email" in confirm
    assert "Cost interpretation rule" in confirm
    for option in ("On-Demand", "1yr RI", "3yr RI", "DB Savings Plan", "Serverless v2"):
        assert option in confirm


def test_plan_gate_is_wired_into_assess_confirm() -> None:
    confirm = (REFS / "phases" / "assess" / "assess-confirm.md").read_text(encoding="utf-8")
    for token in (
        "migration-plan.html",
        "migration-plan.md",
        "[A]",
        "[B]",
        "[C]",
        "Save the plan",
        "Adjust",
        "decide_and_execute",
    ):
        assert token in confirm, token


def test_scripts_dir_listed() -> None:
    skill = SKILL_MD.read_text(encoding="utf-8")
    shared_readme = _ref("shared/README.md")
    for name in (
        "validate-supabase-migration-plan.py",
        "render-supabase-migration-plan.py",
        "record-stage-result.py",
        "render-stage-report.py",
        "stage-report-sections.py",
        "stage-report-model.py",
        "validate-stage-report.py",
    ):
        script = SKILL_DIR / "scripts" / name
        assert script.is_file(), name
        assert script.name in skill, name
        assert f"`scripts/{name}`" in shared_readme, name
    assert sorted(p.name for p in (SKILL_DIR / "scripts").glob("*.py")) == [
        "record-stage-result.py",
        "render-stage-report.py",
        "render-supabase-migration-plan.py",
        "stage-report-model.py",
        "stage-report-sections.py",
        "validate-stage-report.py",
        "validate-supabase-migration-plan.py",
    ]


def test_render_helper_runs_before_the_validator_in_assess_confirm() -> None:
    confirm = _ref("phases/assess/assess-confirm.md")
    render = 'python3 "<SKILL_BASE>/scripts/render-supabase-migration-plan.py" --mode decision --migration-dir "$MIGRATION_DIR"'
    validate = "validate-supabase-migration-plan.py"
    assert render in confirm
    assert confirm.index(render) < confirm.index(validate)
    # Step 3 item 4 keeps the by-hand fallback, and [A] item 3 renders again in confirmed mode.
    assert "write both files by hand" in confirm
    assert "`--mode confirmed` (or write the files by hand if it is unavailable)" in confirm
    template = _ref("shared/report-template.md")
    assert "render-supabase-migration-plan.py" in template
    assert "hand-written route stays the fallback" in template


def _run_mode_definitions(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert "`decide`" in text and "`decide_and_execute`" in text, path.name
    assert "`decide`: [B]. The plan is saved and the user stopped at the gate." in text, path.name
    assert "`decide_and_execute`: [A]." in text, path.name


def test_shared_readme_defines_run_mode_values() -> None:
    _run_mode_definitions(REFS / "shared" / "README.md")


def test_intake_catalog_defines_run_mode_values() -> None:
    _run_mode_definitions(CATALOG)


def test_old_run_mode_values_are_gone() -> None:
    for f in SKILL_DIR.rglob("*.md"):
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"run_mode[^\n]{0,40}(fast_path|full_path)", text), f.name


def _shipped_text_files() -> list[Path]:
    files = [p for p in SKILL_DIR.rglob("*") if p.is_file() and p.suffix in {".md", ".py", ".json", ".html"}]
    for fixture_dir in (PLUGIN_ROOT / "fixtures").glob("supabase-*"):
        files += [p for p in fixture_dir.rglob("*") if p.is_file() and p.suffix in {".md", ".json", ".html"}]
    return files


BANNED_EVERYWHERE = [r"the Power\b", r"POWER\.md", r"Kiro Power"]
SOURCE_OWNER_HANDLE_SHA256 = "b06b8cf751a739872526d97ae8f1a109a9a2d4ac6f25a87b0bcd36216e4cdbb3"
BANNED_SIBLING_NAMES = [r"\bHeroku\b", r"\bGCP\b", r"\bAzure\b"]


def test_shipped_files_name_no_source_repo_or_sibling_guidance() -> None:
    for f in _shipped_text_files():
        for line in f.read_text(encoding="utf-8").splitlines():
            for pattern in BANNED_EVERYWHERE:
                assert not re.search(pattern, line), f"{f.name}: {pattern}"
            for token in re.findall(r"[A-Za-z0-9][A-Za-z0-9_-]{3,}", line):
                assert hashlib.sha256(token.lower().encode()).hexdigest() != SOURCE_OWNER_HANDLE_SHA256, f.name
            if f == SKILL_MD and line.startswith("description:"):
                continue  # the one-line routing hint in the description
            for pattern in BANNED_SIBLING_NAMES:
                assert not re.search(pattern, line), f"{f.name}: {pattern}"


def test_shipped_files_use_inclusive_language() -> None:
    allowed = re.compile(
        r"MasterUsername|MasterUserSecret|--master-username|--manage-master-user-password|--master-user-password"
    )
    for f in _shipped_text_files():
        text = allowed.sub("", f.read_text(encoding="utf-8"))
        assert not re.search(r"\b(?:master|slave)s?\b|whitelist|blacklist", text, re.I), f.name


def _load_validator():
    spec = importlib.util.spec_from_file_location(
        "validate_supabase_plan_for_contracts", SKILL_DIR / "scripts" / "validate-supabase-migration-plan.py"
    )
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# Files that may still carry the claim. USER DECISION PENDING: the Outbound IPv6
# section of prerequisites-and-connectivity.md is being rewritten by the owner,
# so it is the single exemption. Do not add files here; tune find_ipv6_claim.
IPV6_CLAIM_EXEMPT = {"prerequisites-and-connectivity.md"}


def _has_ipv6_claim(validator, path: Path) -> bool:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".html":
        root = validator.parse_html(text)
        bodies = validator.find_all(root, "body")
        page, bounds = validator.rendered_text(bodies[0] if bodies else root)
        return any(validator.find_ipv6_claim(p) for p in validator._split_at(page, bounds))
    if path.suffix == ".json":
        return any(validator.find_ipv6_claim(s) for s in validator._string_leaves(json.loads(text)))
    return validator.find_ipv6_claim(text, soft_wrap=path.suffix != ".py")


def test_new_content_has_no_outbound_ipv6_claim() -> None:
    validator = _load_validator()
    files = [
        p
        for p in SKILL_DIR.rglob("*")
        if p.is_file() and p.suffix in {".md", ".py"} and "__pycache__" not in p.parts
    ]
    for fixture_dir in (PLUGIN_ROOT / "fixtures").glob("supabase-*"):
        files += [p for p in fixture_dir.rglob("*") if p.is_file()]
    assert len(files) > 30, "the scan must cover the whole skill and both fixtures"
    for f in files:
        if f.name in IPV6_CLAIM_EXEMPT:
            continue
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"cannot\s+(?:make\s+)?outbound\s+IPv6", text, re.I), f.name
        assert not _has_ipv6_claim(validator, f), f"{f.relative_to(PLUGIN_ROOT)}: sentence-level IPv6 claim"
    assert IPV6_CLAIM_EXEMPT == {"prerequisites-and-connectivity.md"}


def test_skill_description_not_grown() -> None:
    fm = _frontmatter(SKILL_MD.read_text(encoding="utf-8"))
    assert len(fm["description"]) <= 1020


def test_context_loading_lists_the_plan_references() -> None:
    skill = SKILL_MD.read_text(encoding="utf-8")
    table = skill[skill.index("## Context Loading Rules") : skill.index("## Execution")]
    assert "report-template.md" in table
    assert "schema-cost-estimate.md" in table and "schema-source-inventory.md" in table


def test_never_asks_for_static_aws_keys() -> None:
    rules = (REFS / "shared" / "behavioral-rules.md").read_text(encoding="utf-8")
    assert "NEVER ask for AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY" in rules
    assert "OIDC" in rules


def _step3_block() -> str:
    text = (REFS / "phases" / "assess" / "assess-confirm.md").read_text(encoding="utf-8")
    return text[text.index("## Step 3") : text.index("## Step 4")]


def test_step3_writes_path_before_render() -> None:
    block = _step3_block()
    assert "decisions.path" in block
    assert block.index("decisions.path_mode") < block.index("Render the plan")


def test_option_a_documents_reset_and_resume_resets() -> None:
    confirm = (REFS / "phases" / "assess" / "assess-confirm.md").read_text(encoding="utf-8")
    option_a = confirm[confirm.index("**A: Confirm") : confirm.index("**B: Save")]
    assert "Reset rule" in option_a and "plan_confirmed" in option_a
    resume = confirm[confirm.index("### Resume rule") : confirm.index("## Full Path")]
    assert "phases.assess" in resume and "reset" in resume
    assert "one edit" in option_a


def test_gate_names_use_brackets_in_gate_files() -> None:
    for path in (REFS / "shared" / "README.md", CATALOG):
        text = path.read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.lstrip("- ").startswith(("`decide`", "`decide_and_execute`")):
                assert "Option A" not in line and "Option B" not in line, (path.name, line)
    confirm = (REFS / "phases" / "assess" / "assess-confirm.md").read_text(encoding="utf-8")
    assert "[A] Confirm" in confirm and "[B] Save" in confirm


def test_step4_recap_has_unknown_rule_and_json_source() -> None:
    confirm = (REFS / "phases" / "assess" / "assess-confirm.md").read_text(encoding="utf-8")
    assert "Current Supabase cost: unknown" in confirm
    assert "copied from `cost-estimate.json`" in confirm and "rounded half up" in confirm


def test_gitignore_content_is_specified_consistently() -> None:
    for path in (SKILL_MD, REFS / "phases" / "assess" / "assess.md", REFS / "shared" / "README.md"):
        text = path.read_text(encoding="utf-8")
        assert "single line `*`" in text or "A single line, `*`" in text, path.name


CANONICAL_PUBLIC_ACCESS = (
    "Never enable public database access unless the user explicitly requires it with a valid reason."
)
FIXTURE_ROOT = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate"


def test_private_aurora_wording_is_identical() -> None:
    canon = CANONICAL_PUBLIC_ACCESS.casefold()
    skill = SKILL_MD.read_text(encoding="utf-8").casefold()
    assert skill.count(canon) >= 3
    for rel in (
        "shared/behavioral-rules.md",
        "phases/assess/assess-decisions.md",
        "shared/report-template.md",
    ):
        assert canon in (REFS / rel).read_text(encoding="utf-8").casefold(), rel
    for path in SKILL_DIR.rglob("*.md"):
        text = path.read_text(encoding="utf-8").casefold()
        assert "never recommend public database access" not in text, path.name
        assert "public access**: never" not in text, path.name


def test_public_access_exception_is_in_contract_and_fixtures() -> None:
    catalog = CATALOG.read_text(encoding="utf-8")
    block = catalog[catalog.index('"target": {') : catalog.index('"application": {')]
    assert '"public_access_exception": null' in block
    assert "`target.public_access_exception`" in catalog
    for name in ("after-plan-saved", "fast-path-confirmed"):
        prefs = json.loads((FIXTURE_ROOT / name / "preferences.json").read_text(encoding="utf-8"))
        assert "public_access_exception" in prefs["target"], name
        assert prefs["target"]["public_access_exception"] is None, name


def _catalog_row(qid: str) -> str:
    for line in CATALOG.read_text(encoding="utf-8").splitlines():
        if line.startswith(f"| {qid} |"):
            return line
    raise AssertionError(qid)


def test_q12_and_q16_defaults_agree() -> None:
    for qid in ("Q12", "Q16"):
        default = _catalog_row(qid).split("|")[5].strip()
        assert default.lower().startswith("database"), (qid, default)
        assert "not started" in default or "Database only" in default, (qid, default)
        assert not default.startswith("Database plus replacement services"), qid


def _outside_fences(text: str) -> str:
    return re.sub(r"```.*?```", "", text, flags=re.S)


def test_template_qualifies_decision_numbers() -> None:
    pattern = re.compile(r"(?<!Assess )(?<!Mobilize )Decision [0-9]")
    template = _outside_fences((REFS / "shared" / "report-template.md").read_text(encoding="utf-8"))
    assert not pattern.search(template)
    for name in ("after-plan-saved", "fast-path-confirmed"):
        for fname in ("migration-plan.html", "migration-plan.md"):
            text = (FIXTURE_ROOT / name / fname).read_text(encoding="utf-8")
            assert not pattern.search(text), (name, fname)


def test_d13_queries_do_not_select_query_text() -> None:
    for rel in ("shared/discovery-queries.md", "phases/assess/assess-analysis.md"):
        text = (REFS / rel).read_text(encoding="utf-8")
        blocks = [b for b in re.findall(r"```sql\n(.*?)```", text, re.S) if "pg_stat_statements" in b]
        assert blocks, rel
        for block in blocks:
            assert not re.search(r"^\s*SELECT\s+query\b", block, re.M | re.I), rel
            assert "queryid" in block, rel


def test_catalog_has_no_x_id_class() -> None:
    text = CATALOG.read_text(encoding="utf-8")
    assert "(X)" not in text
    assert not re.search(r"\|\s*X\d+\s*\|", text)


def test_a5_load_stays_within_budget() -> None:
    total = sum(
        len((REFS / rel).read_text(encoding="utf-8").splitlines())
        for rel in ("phases/assess/assess-confirm.md", "shared/report-template.md", "shared/intake-catalog.md")
    )
    assert total <= 800, total
    assert "on top of SKILL.md" in SKILL_MD.read_text(encoding="utf-8")



def test_template_prose_has_no_bare_dollar_signs() -> None:
    """A bare `$` outside code spans pairs up as inline math in markdownlint and
    swallows the backticks between two dollars (MD038). Keep dollars in code."""
    template = _outside_fences((REFS / "shared" / "report-template.md").read_text(encoding="utf-8"))
    for number, line in enumerate(template.splitlines(), 1):
        prose = re.sub(r"`[^`]*`", "", line)
        assert "$" not in prose, f"report-template.md prose line {number} has a bare $: {line[:80]}"


def test_agent_never_edits_mcp_configuration() -> None:
    """The agent shows the Supabase MCP entry and asks the user to apply it.
    It must not be told to edit MCP configuration itself."""
    discover = (REFS / "phases" / "assess" / "assess-discover.md").read_text(encoding="utf-8")
    prereq = (REFS / "shared" / "prerequisites-and-connectivity.md").read_text(encoding="utf-8")
    rules = (REFS / "shared" / "behavioral-rules.md").read_text(encoding="utf-8")
    assert "Never edit MCP configuration yourself" in discover
    assert "Never edit MCP configuration files for the user" in rules
    assert "The agent does not edit MCP configuration" in prereq
    for name, text in (("assess-discover.md", discover), ("prerequisites-and-connectivity.md", prereq)):
        assert "fix it yourself" not in text.lower(), name
        assert "the agent fixes this automatically" not in text.lower(), name
        assert "Edit your host's user-level MCP configuration file" not in text, name
    # PF2 covers the not-registered case and keeps the entry read-only and project-scoped.
    assert "Not registered" in discover
    assert "read_only=true" in prereq and "project_ref=<project-ref>" in prereq
    # No real project reference ships in the skill.
    # The reference is matched by hash so the test file does not carry it either.
    for f in SKILL_DIR.rglob("*.md"):
        for token in set(re.findall(r"(?<![a-z0-9])[a-z]{20}(?![a-z0-9])", f.read_text(encoding="utf-8"))):
            assert hashlib.sha256(token.encode()).hexdigest() != REAL_PROJECT_REF_SHA256, f.name


def _ref(rel: str) -> str:
    return (REFS / rel).read_text(encoding="utf-8")


def test_d3_uses_exact_row_counts_and_warns_about_estimates() -> None:
    queries = _ref("shared/discovery-queries.md")
    analysis = _ref("phases/assess/assess-analysis.md")
    assert "count(*)" in queries and "query_to_xml" in queries
    assert "unreliable until a table is analyzed" in queries
    assert "0 rows even when it is full" in queries
    assert "ANALYZE" in queries and "read-only" in queries
    assert "exact counts" in analysis and "n_live_tup" in analysis
    assert "exact row counts" in _ref("shared/intake-catalog.md") or "exact row counts" in _ref("shared/schema-source-inventory.md")


def test_dms_leftover_tables_are_detected_and_excluded() -> None:
    queries = _ref("shared/discovery-queries.md")
    assert "awsdms_" in queries and "DMS leftovers" in queries
    assert "dms_artifacts" in _ref("shared/schema-source-inventory.md")
    assert "--exclude-table='*.awsdms_*'" in _ref("phases/migrate/migrate.md")
    assert "--exclude-table='*.awsdms_*'" in _ref("phases/mobilize/mobilize-target.md")
    assert "awsdms_" in _ref("phases/assess/assess-analysis.md")


def test_fast_path_asks_q2_and_q3_and_never_defaults_environment_silently() -> None:
    clarify = _ref("phases/assess/assess-clarify.md")
    catalog = _ref("shared/intake-catalog.md")
    assert "Q2 (only when D10 cannot supply the plan and current cost" in clarify
    assert "Q3 (environment" in clarify
    assert "Never apply it silently" in clarify
    assert "A Fast Path asks 5 to 8" in catalog
    q3 = next(line for line in catalog.splitlines() if line.startswith("| Q3 |"))
    assert "Never applied silently" in q3 and "Fast Path" in q3
    q2 = next(line for line in catalog.splitlines() if line.startswith("| Q2 |"))
    assert "Fast Path" in q2 and "Unknown" in q2


def test_ipv6_only_source_without_local_ipv6_route_has_explicit_options() -> None:
    q20 = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| Q20 |"))
    assert "IPv6-only" in q20 and "EC2 bastion with IPv6 and SSM" in q20 and "Data API" in q20
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    assert "curl -6" in prereq and "nc -6 -zv -w 5" in prereq
    for rel in ("phases/assess/assess-confirm.md", "phases/migrate/migrate.md"):
        text = _ref(rel)
        assert "IPv6-only" in text and "bastion" in text and "Data API" in text, rel


def test_decision_1_states_the_skill_targets_aurora() -> None:
    decisions = _ref("phases/assess/assess-decisions.md")
    assert "This skill targets Aurora PostgreSQL" in decisions
    assert "prices Aurora only" in decisions
    assert "Do not invent RDS prices" in decisions
    assert "override" in decisions
    assert "prices Aurora only" in _ref("shared/report-template.md")
    # No RDS option is added to the six-option comparison.
    assert "RDS PostgreSQL" not in _ref("shared/schema-cost-estimate.md").split("options")[0]


def test_cost_notes_must_not_quote_unstored_dollar_amounts() -> None:
    schema = _ref("shared/schema-cost-estimate.md")
    assert "must also exist as a figure in this file" in schema
    assert "unit_rates[]" in schema
    assert "avoid quoting rates" in schema
    assert "Dollar amounts in text" in _ref("phases/assess/assess-cost.md")


def test_pf5_handles_environment_credentials_that_shadow_the_profile() -> None:
    discover = _ref("phases/assess/assess-discover.md")
    assert "env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN" in discover
    assert "Never print a value" in discover
    assert "env -u" in _ref("shared/intake-catalog.md")


def test_non_production_serverless_prices_automatic_pause() -> None:
    """Deliberate contract change (item 6). It replaces the earlier rule that kept the 0.5 ACU minimum in every
    non-production figure: development and staging databases are now priced with automatic pause (0 ACU
    minimum, awake hours only), and production keeps the 0.5 ACU times 730 hours figure."""
    cost = _ref("phases/assess/assess-cost.md")
    for phrase in (
        "target.auto_pause",
        "awake hours per month times awake ACU times the ACU rate",
        "160 awake hours per month at 0.5 ACU",
        "visible assumption Q17",
        "0.5 ACU minimum times 730 hours",
        "would_flip_if",
        "acu_hour_savings_plan",
        "RDS Proxy",
    ):
        assert phrase in cost, phrase
    assert "the first request after idle waits for a resume" in cost
    assert "exactly six options" in cost.lower() or "all six options" in cost
    schema = _ref("shared/schema-cost-estimate.md")
    for field in ('"auto_pause"', '"awake_hours_per_month"', '"awake_acu"'):
        line = next(ln for ln in schema.splitlines() if field in ln)
        assert "OPTIONAL" in line, field
    for key in ("acu_hour", "acu_hour_savings_plan"):
        assert key in schema, key
    template = _ref("shared/report-template.md")
    assert "the first request after idle waits for a resume" in template
    assert "Q17" in template and "resume" in template
    guidance = _ref("shared/feature-mapping-vercel-dms-cost.md")
    assert "DatabaseResumingException" in guidance
    assert "the application must retry" in guidance
    auto_pause_page = "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html"
    resume_error_page = "https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_ExecuteStatement.html"
    assert auto_pause_page in guidance and auto_pause_page in cost
    assert resume_error_page in guidance


def test_auto_pause_fields_are_optional_in_the_published_contract() -> None:
    schema = _ref("shared/schema-cost-estimate.md")
    assert "are OPTIONAL, so earlier files stay valid" in schema
    assert "are needed when auto_pause is true" in schema
    # The artifact linter reads any JSONC comment that says REQUIRED as a required key, so the three new
    # target keys must not say it, or a run written before item 6 would fail MISSING_REQUIRED.
    for field in ('"auto_pause"', '"awake_hours_per_month"', '"awake_acu"'):
        line = next(ln for ln in schema.splitlines() if field in ln and "//" in ln)
        assert "REQUIRED" not in line.split("//", 1)[1].upper(), field


def test_assess_cost_still_lists_exactly_six_options() -> None:
    cost = _ref("phases/assess/assess-cost.md")
    assert "**Six options.** `options` holds all six options of the Step 3 summary table" in cost
    for key in ("provisioned_on_demand", "serverless_v2_savings_plan"):
        assert key in _ref("shared/schema-cost-estimate.md")


def test_inventory_schema_documents_dms_artifacts_and_template_requires_the_open_item() -> None:
    schema = _ref("shared/schema-source-inventory.md")
    assert '"dms_artifacts"' in schema and "OPTIONAL" in schema.split('"dms_artifacts"')[1].split("\n")[0]
    assert "awsdms_heartbeat" in schema
    template = _ref("shared/report-template.md")
    assert "objects.dms_artifacts" in template and "excluded from the copy" in template


def test_rls_off_trigger_is_in_discovery_and_the_inventory_schema() -> None:
    schema = _ref("shared/schema-source-inventory.md")
    assert '"public_tables_without_rls"' in schema and "OPTIONAL" in schema.split('"public_tables_without_rls"')[1].split("\n")[0]
    queries = _ref("shared/discovery-queries.md")
    assert "NOT c.relrowsecurity" in queries and "public_tables_without_rls" in queries
    assert "get_advisors" in queries
    discover = _ref("phases/assess/assess-discover.md")
    assert "Security advisories" in discover and "critical finding" in discover
    assert "security advisory" in _ref("shared/intake-catalog.md")
# Files where `n_live_tup` may appear because they explain why it is unreliable.
_N_LIVE_TUP_WARNING_FILES = {"shared/discovery-queries.md", "phases/assess/assess-analysis.md", "shared/intake-catalog.md"}


def test_no_skill_file_uses_n_live_tup_as_a_validation_row_count() -> None:
    offenders = []
    for path in sorted(REFS.rglob("*.md")):
        rel = path.relative_to(REFS).as_posix()
        if rel in _N_LIVE_TUP_WARNING_FILES:
            continue
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "n_live_tup" not in line:
                continue
            # Allowed: bloat ratios (dead tuples) and a column explicitly aliased as an estimate.
            if "n_dead_tup" in line or "estimated_rows" in line:
                continue
            offenders.append(f"{rel}:{number}")
    assert not offenders, f"n_live_tup used as a row count outside the warning files: {offenders}"


def test_validation_queries_compare_exact_counts_on_both_sides() -> None:
    for rel in ("phases/migrate/migrate.md", "phases/migrate/migrate-cutover.md", "phases/mobilize/mobilize-replication.md"):
        text = _ref(rel)
        assert "exact_rows" in text and "count(*)" in text, rel
        assert "run on both source and target" in text.lower(), rel
        assert "not valid for validation" in text, rel
    assert "not valid for validation" in _ref("shared/database-operations.md")


CONSOLIDATED_MARKER = "-- Consolidated discovery query (D2 to D8, D11, D12)."
OPTIONAL_SUPABASE_RELATIONS = ("auth.users", "auth.identities", "storage.objects", "storage.buckets",
                               "realtime.subscription", "supabase_functions.functions")


def _consolidated_query() -> str:
    text = _ref("shared/discovery-queries.md")
    blocks = [b for b in re.findall(r"```sql\n(.*?)```", text, re.S) if b.startswith(CONSOLIDATED_MARKER)]
    assert len(blocks) == 1, "discovery-queries.md must carry exactly one consolidated statement"
    return blocks[0]


def _strip_sql_literals(sql: str) -> str:
    """Remove comments, single-quoted strings and dollar-quoted strings; what is left is code the parser sees."""
    sql = re.sub(r"--[^\n]*", "", sql)
    sql = re.sub(r"\$q\$.*?\$q\$", "''", sql, flags=re.S)
    return re.sub(r"'(?:[^']|'')*'", "''", sql)


def _schema_exclusion_names() -> list[str]:
    table = _ref("shared/feature-mapping-platform.md").split("## Supabase Schema Exclusions")[1].split("When using `pg_dump`")[0]
    names = []
    for row in table.splitlines():
        if row.startswith("| `"):
            names.extend(re.findall(r"`([^`]+)`", row.split("|")[1]))
    return [n for n in names if n != "public"]


def test_supabase_schema_exclusion_list_is_complete_and_shared_by_both_d3_queries() -> None:
    names = _schema_exclusion_names()
    for required in ("net", "cron", "pgbouncer", "extensions", "graphql", "graphql_public", "vault", "realtime",
                     "storage", "auth", "supabase_migrations", "supabase_functions", "pgsodium"):
        assert required in names, required
    for rel in ("shared/discovery-queries.md", "phases/assess/assess-analysis.md"):
        text = _ref(rel)
        start = text.index("-- Exact row counts for the application tables")
        query = text[start:text.index("ORDER BY table_schema, table_name;", start)]
        for name in names:
            assert f"'{name}'" in query, f"{rel} D3 query does not exclude {name}"
    dump = _ref("shared/feature-mapping-platform.md").split("pg_dump -h")[1].split("-F c")[0]
    for name in names:
        assert f"-N {name}" in dump, name
    assert "Supabase Schema Exclusions" in _ref("shared/discovery-queries.md")
    # The consolidated query carries the same list, defined once.
    consolidated = _consolidated_query()
    excluded_cte = consolidated[consolidated.index("excluded(schema_name)"):consolidated.index("app_ns AS")]
    for name in names + ["pg_catalog", "information_schema"]:
        assert f"('{name}')" in excluded_cte, f"consolidated query does not exclude {name}"
    assert consolidated.count("('pg_catalog')") == 1, "the exclusion list must be defined once"
    assert len(re.findall(r"\('auth'\)", consolidated)) == 1, "the exclusion list must be defined once"


def test_pf5_lists_only_the_credential_variables_that_override_the_profile() -> None:
    discover = _ref("phases/assess/assess-discover.md")
    assert "grep -E '^AWS_'" not in discover
    assert "^(AWS_ACCESS_KEY_ID|AWS_SECRET_ACCESS_KEY|AWS_SESSION_TOKEN|AWS_PROFILE)$" in discover
    assert "cut -d= -f1" in discover and "Never print a value" in discover


def test_target_engine_override_wording_names_the_users_choice_of_aurora() -> None:
    decisions = _ref("phases/assess/assess-decisions.md")
    assert "an RDS PostgreSQL recommendation is shown as the user's override" not in decisions
    assert "the user's choice of Aurora is the override of that recommendation" in decisions
    assert "choice of Aurora is the override of the RDS PostgreSQL recommendation" in _ref("shared/report-template.md")


def test_rounding_sentence_is_required_in_the_cost_section() -> None:
    sentence = "Each figure is rounded separately, so the parts may not add up to the total."
    assert sentence in _ref("shared/report-template.md")
    for golden in ("after-plan-saved", "fast-path-confirmed"):
        for name in ("migration-plan.html", "migration-plan.md"):
            assert sentence in (FIXTURE_ROOT / golden / name).read_text(encoding="utf-8"), (golden, name)


OLD_ENGINE_WORDING = [
    "match the source version",
    "matches the source PostgreSQL version",
    "match source)",
    "Match or exceed source PG version",
]


def test_engine_version_rule_replaces_match_the_source_version() -> None:
    for f in SKILL_DIR.rglob("*.md"):
        text = f.read_text(encoding="utf-8")
        for phrase in OLD_ENGINE_WORDING:
            assert phrase not in text, f"{f.relative_to(SKILL_DIR)} still says {phrase!r}"
    skill = SKILL_MD.read_text(encoding="utf-8")
    for text in (
        skill,
        _ref("phases/assess/assess-clarify.md"),
        _ref("shared/intake-catalog.md"),
        _ref("shared/report-template.md"),
        _ref("phases/mobilize/mobilize-target.md"),
    ):
        assert "newest available minor" in text.casefold()
    assert "newest available minor" in _ref("phases/assess/assess-decisions.md")
    assert "describe-db-engine-versions" in _ref("phases/assess/assess-clarify.md")
    assert "describe-db-engine-versions --engine aurora-postgresql" in _ref("phases/mobilize/mobilize-target.md")
    assert "confirmed at Mobilize" in _ref("shared/report-template.md")
    assert "confirmed at Mobilize" in _ref("shared/intake-catalog.md")


def test_goldens_show_the_engine_major_and_the_mobilize_note() -> None:
    for golden in ("after-plan-saved", "fast-path-confirmed"):
        prefs = json.loads((FIXTURE_ROOT / golden / "preferences.json").read_text(encoding="utf-8"))
        assert "." not in prefs["target"]["cluster"]["version"], golden
        for name in ("migration-plan.html", "migration-plan.md"):
            text = (FIXTURE_ROOT / golden / name).read_text(encoding="utf-8")
            assert "newest available minor, confirmed at Mobilize" in text, (golden, name)


def test_q2_asks_the_supabase_project_region() -> None:
    q2 = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| Q2 |"))
    assert "project region" in q2 and "dashboard" in q2 and "`unknown` allowed" in q2
    d10 = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| D10 |"))
    assert "region" in d10 and "Q2" in d10 and "`project.region`" in d10
    clarify = _ref("phases/assess/assess-clarify.md")
    assert "Supabase project region" in clarify and "`unknown` is accepted" in clarify
    assert "OPTIONAL" in next(
        line for line in _ref("shared/schema-source-inventory.md").splitlines() if '"region": "us-east-1"' in line
    )
    assert "`D10` Result shows the region" in _ref("shared/report-template.md")


def _gate_vocabulary_rows() -> dict[str, str]:
    text = _ref("phases/assess/assess-confirm.md")
    start = text.index("**What counts as a choice.**")
    end = text.index("### Choice handling")
    rows = {}
    for line in text[start:end].splitlines():
        m = re.match(r"^\| (\[[ABC]\]) \| (.*) \|$", line)
        if m:
            rows[m.group(1)] = m.group(2)
    return rows


def test_gate_choice_vocabulary_is_defined() -> None:
    rows = _gate_vocabulary_rows()
    assert set(rows) == {"[A]", "[B]", "[C]"}
    for word in ("`A`", "`confirm`", "`confirm and continue`", "`continue to Mobilize`"):
        assert word in rows["[A]"], word
    for word in ("`B`", "`save`", "`save and stop`", "`done for now`"):
        assert word in rows["[B]"], word
    for word in ("`C`", "`adjust`", "naming something to change"):
        assert word in rows["[C]"], word
    confirm = _ref("phases/assess/assess-confirm.md")
    assert "Anything else is not a choice" in confirm
    for example in ('"Proceed"', '"ok"', '"next stage"', '"go ahead"'):
        assert example in confirm, example
    assert "restate the three options in one line and ask, once" in confirm
    assert "keep the gate open, change no state, and end the turn" in confirm
    # the table sits between the gate block and the choice handling, and [A] is still the only way to advance
    assert confirm.index("Does this look correct? Ready to proceed?") < confirm.index("**What counts as a choice.**") < confirm.index("### Choice handling")


def test_approver_is_asked_before_stamping() -> None:
    confirm = _ref("phases/assess/assess-confirm.md")
    assert "Always ask for the approver name before stamping [A]" in confirm
    assert "only if the user declines" in confirm
    assert "Take a name or role the user types, and record" not in confirm
    block = confirm[confirm.index("**A: Confirm and continue to Mobilize.**") : confirm.index("**B: Save the plan")]
    assert block.index("Always ask for the approver name") < block.index("decisions.plan_confirmed: true")


def test_validation_checklist_covers_the_gate_reply_and_the_approver() -> None:
    catalog = _ref("shared/intake-catalog.md")
    assert "The gate reply was one of the defined choices" in catalog
    assert "An ambiguous reply changed no state" in catalog
    assert "The approver was asked for before the confirmation was stamped" in catalog
    assert "last seven items" in _ref("phases/assess/assess-clarify.md")


def _batch2_text() -> str:
    clarify = _ref("phases/assess/assess-clarify.md")
    return clarify[clarify.index("**Batch 2: Target**") : clarify.index("**Batch 3: Application**")]


def test_pf7_is_registered_runs_after_q8_before_q10() -> None:
    pf = {r[0]: r for r in _catalog_rows("PF")}
    assert list(pf) == [f"PF{i}" for i in range(1, 8)]
    row = " ".join(pf["PF7"])
    assert "Existing AWS resources" in row and "read-only" in row
    assert "after Q8 and before Q10" in row
    assert "assess-clarify.md" in row and "Skip with a recorded note" in row
    catalog = _ref("shared/intake-catalog.md")
    assert "PF7 is the exception" in catalog and "after Q8 and before Q10" in catalog
    q10 = next(line for line in catalog.splitlines() if line.startswith("| Q10 |"))
    assert "existing Aurora cluster" in q10 and "PF7 findings" in q10 and "Fast Path" in q10 and "Create new" in q10
    assert "PF7 ran after Q8 and before Q10" in catalog
    assert "PF7" in _ref("phases/assess/assess-discover.md") and "PF7" in _ref("phases/assess/assess.md")
    assert "PF2 to PF6" in _ref("phases/assess/assess.md")


PF7_COMMAND_STEMS = [
    "aws rds describe-db-clusters",
    "aws rds describe-db-subnet-groups",
    "aws dms describe-replication-instances",
]


def test_pf7_commands_are_read_only_and_trimmed() -> None:
    batch2 = _batch2_text()
    block = batch2[batch2.index("```bash") : batch2.index("```", batch2.index("```bash") + 7)]
    lines = [ln.strip() for ln in block.splitlines() if ln.strip().startswith("env ")]
    assert len(lines) == 3
    for line, stem in zip(lines, PF7_COMMAND_STEMS):
        assert line.startswith("env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN " + stem), line
        assert "--profile <profile> --region <region>" in line
        assert "--query '" in line
        assert "--output" not in line
    assert "DBClusters[?Engine==`aurora-postgresql`]" in block
    assert "instances:length(DBClusterMembers)" in block
    assert "ReplicationSubnetGroup.VpcId" in block
    for forbidden in ("get-secret-value", "create-", "delete-", "modify-", "start-", "stop-", "reboot-"):
        assert forbidden not in block, forbidden
    assert "Never fetch secrets, endpoints, or full descriptions" in batch2


def test_batch2_order_is_q8_pf7_then_q9_q10_q11() -> None:
    batch2 = _batch2_text()
    positions = [batch2.index(token) for token in ("**Q8: region.**", "**PF7:", "**Q9, Q10, Q11 together", "**Q9, always asked:**", "**Q10, always asked, on the Fast Path too:**", "**Propose with reasoning** (Q11)")]
    assert positions == sorted(positions)
    assert "Order: Q8, then PF7, then Q9, Q10, and Q11 with the PF7 findings shown, then Q12." in batch2
    assert "Ask nothing else in that turn, because PF7 needs the region." in batch2
    assert "run PF7 again with it" in batch2
    assert "never recorded" in batch2 and "An empty list is a valid result" in batch2
    assert "Flag a cluster whose `instances` is 0" in batch2
    assert "ignore case, treat hyphen and underscore alike" in batch2


def test_fast_path_still_asks_q10() -> None:
    clarify = _ref("phases/assess/assess-clarify.md")
    fast = clarify[clarify.index("If the user accepts, set `metadata.clarify_mode`") :]
    fast = fast[: fast.index("\n")]
    assert "Q5 (confirmation), Q8, Q9, Q10 (with PF7" in fast and "its findings shown before Q10" in fast
    assert "**Q10, always asked, on the Fast Path too:**" in clarify
    catalog = _ref("shared/intake-catalog.md")
    assert "Q10 after PF7" in catalog and "Always, on the Fast Path too" in catalog


def test_awsdms_tables_count_as_prior_migration_evidence() -> None:
    batch2 = _batch2_text()
    assert "`objects.dms_artifacts`" in batch2 and "a DMS instance named after the application" in batch2
    assert "`target.prior_migration_evidence` to true" in batch2
    catalog = _ref("shared/intake-catalog.md")
    note = next(line for line in catalog.splitlines() if line.startswith("- `target.prior_migration_evidence`"))
    assert "objects.dms_artifacts" in note and "DMS instance named after the application" in note


def test_existing_resources_fields_are_optional_in_the_contract_and_rendered_by_the_template() -> None:
    catalog = _ref("shared/intake-catalog.md")
    for key in ('"existing_resources": [', '"prior_migration_evidence": false'):
        line = next(ln for ln in catalog.splitlines() if key in ln)
        assert "OPTIONAL" in line, key
    assert '"type": "cluster|subnet_group|dms_instance"' in catalog
    template = _ref("shared/report-template.md")
    assert "`Existing resources found`" in template and "`None found`" in template and "`Not checked: the existing-resources check (PF7) did not run.`" in template
    assert "earlier migration of this database" in template
    assert "decide between reusing and creating" in template
    for golden in ("after-plan-saved", "fast-path-confirmed"):
        prefs = json.loads((FIXTURE_ROOT / golden / "preferences.json").read_text(encoding="utf-8"))
        assert isinstance(prefs["target"]["existing_resources"], list)
        assert isinstance(prefs["target"]["prior_migration_evidence"], bool)
        for name in ("migration-plan.html", "migration-plan.md"):
            assert "Existing resources found" in (FIXTURE_ROOT / golden / name).read_text(encoding="utf-8"), (golden, name)
    full = json.loads((FIXTURE_ROOT / "after-plan-saved" / "preferences.json").read_text(encoding="utf-8"))
    fast = json.loads((FIXTURE_ROOT / "fast-path-confirmed" / "preferences.json").read_text(encoding="utf-8"))
    assert full["target"]["existing_resources"] == [] and full["target"]["prior_migration_evidence"] is True
    assert len(fast["target"]["existing_resources"]) == 1 and fast["target"]["prior_migration_evidence"] is False


def _pf5_text() -> str:
    discover = _ref("phases/assess/assess-discover.md")
    return discover[discover.index("5. **PF5: Identity.**") : discover.index("6. **PF6: Source write mode.**")]


def test_pf5_asks_test_vs_production_and_shared_account() -> None:
    pf5 = _pf5_text()
    assert "is this a test or non-production account, and do other teams share it?" in pf5
    assert "number of VPCs, Aurora and RDS clusters, and running DMS replication instances" in pf5
    assert "`target.account`" in pf5 and "`test`, `non_production`, `production`, or `unknown`" in pf5
    row = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| PF5 |"))
    assert "test or non-production account" in row and "other teams share it" in row
    assert "`production` or `unknown` account stops AWS-side work" in row
    # the region is only known after Q8, so the evidence runs with PF7
    assert "together with PF7" in pf5


def test_production_or_unknown_account_requires_acknowledgement_before_mobilize() -> None:
    pf5 = _pf5_text()
    assert "stop AWS-side work (Supabase-side Assess may continue)" in pf5
    assert "recommend a least-privilege role" in pf5
    assert "do not go on to Mobilize until the user explicitly acknowledges the risk" in pf5
    assert "`target.account.acknowledged: true`" in pf5
    confirm = _ref("phases/assess/assess-confirm.md")
    block = confirm[confirm.index("**A: Confirm and continue to Mobilize.**") : confirm.index("**B: Save the plan")]
    assert "`production` or `unknown`" in block and "`acknowledged` is not true" in block
    assert "treat the reply as [B]" in block
    assert block.index("`acknowledged` is not true") < block.index("decisions.plan_confirmed: true")
    mobilize = _ref("phases/mobilize/mobilize.md")
    decision0 = mobilize[mobilize.index("### Decision 0: Network Assessment") : mobilize.index("**Step 1: Detect source connectivity:**")]
    assert "**Step 0: Check the AWS account.**" in decision0
    assert "`production` or `unknown` and `acknowledged` is not true, stop" in decision0
    catalog = _ref("shared/intake-catalog.md")
    assert "a `production` or `unknown` account has `acknowledged: true` before Mobilize" in catalog
    assert "No Mobilize without `acknowledged: true`" in catalog


def test_account_evidence_commands_are_read_only() -> None:
    pf5 = _pf5_text()
    block = pf5[pf5.index("```bash") : pf5.index("```", pf5.index("```bash") + 7)]
    lines = [ln.strip() for ln in block.splitlines() if ln.strip().startswith("env ")]
    assert len(lines) == 3
    stems = ["aws ec2 describe-vpcs", "aws rds describe-db-clusters", "aws dms describe-replication-instances"]
    for line, stem in zip(lines, stems):
        assert line.startswith("env -u AWS_ACCESS_KEY_ID -u AWS_SECRET_ACCESS_KEY -u AWS_SESSION_TOKEN " + stem), line
        assert "--profile <profile> --region <region>" in line
        assert "--query 'length(" in line
    assert "ReplicationInstanceStatus==`available`" in lines[2]
    for forbidden in ("get-secret-value", "create-", "delete-", "modify-", "start-", "stop-", "reboot-"):
        assert forbidden not in block, forbidden


def test_account_fields_are_optional_in_the_contract_and_rendered_by_the_template() -> None:
    catalog = _ref("shared/intake-catalog.md")
    account_line = next(ln for ln in catalog.splitlines() if '"account": {' in ln)
    assert "OPTIONAL" in account_line
    assert '"environment": "test|non_production|production|unknown"' in catalog
    acknowledged = next(ln for ln in catalog.splitlines() if '"acknowledged": false' in ln)
    assert "OPTIONAL" in acknowledged
    template = _ref("shared/report-template.md")
    assert "`AWS account`" in template and "shared with other teams: yes|no" in template and "acknowledged by you" in template
    assert "`target.account.shared` is true" in template
    assert "contains the word `shared`" in template
    for golden in ("after-plan-saved", "fast-path-confirmed"):
        prefs = json.loads((FIXTURE_ROOT / golden / "preferences.json").read_text(encoding="utf-8"))
        assert prefs["target"]["account"]["id"] == "111122223333", golden
        for name in ("migration-plan.html", "migration-plan.md"):
            assert "<td>AWS account</td>" in (FIXTURE_ROOT / golden / name).read_text(encoding="utf-8") or "| AWS account |" in (FIXTURE_ROOT / golden / name).read_text(encoding="utf-8")
    fast = json.loads((FIXTURE_ROOT / "fast-path-confirmed" / "preferences.json").read_text(encoding="utf-8"))
    assert fast["target"]["account"]["shared"] is True
    assert fast["decisions"]["plan_verdict"]["outcome"] == "conditional_go"
    assert fast["decisions"]["plan_verdict"]["outcome_label"] == "Proceed with conditions"
    full = json.loads((FIXTURE_ROOT / "after-plan-saved" / "preferences.json").read_text(encoding="utf-8"))
    assert full["target"]["account"]["environment"] == "production" and full["target"]["account"]["acknowledged"] is True


def test_rls_disabled_remediation_sql_is_shown_never_run() -> None:
    discover = _ref("phases/assess/assess-discover.md")
    queries = _ref("shared/discovery-queries.md")
    page = "https://supabase.github.io/splinter/0013_rls_disabled_in_public/"
    for name, text in (("assess-discover.md", discover), ("discovery-queries.md", queries)):
        assert "rls_disabled_in_public" in text, name
        assert "enable row level security" in text, name
        assert "SQL the user runs themselves" in text, name
        assert "never auto-apply" in text.lower(), name
        assert "enabling RLS without policies blocks all access" in text, name
        assert page in text, name


def test_post_cutover_open_items_are_in_the_template() -> None:
    template = _ref("shared/report-template.md")
    section12 = next(line for line in template.splitlines() if line.startswith("- **12. Assumptions.**"))
    for phrase in (
        "rls.public_tables_without_rls",
        "two separate items",
        "exposed to anyone holding the public key until it is secured or decommissioned",
        "mentions row-level security",
        "enforced in the application, server-side",
        "Aurora is reached with IAM through the Data API",
        "Connectivity method",
        "never derived from `tables_with_rls`",
    ):
        assert phrase in section12, phrase
    assert "two items" in _ref("shared/report-template.md")
    assert "two open items" in _ref("shared/schema-source-inventory.md")


def _sql_literals(sql: str) -> list[str]:
    sql = re.sub(r"--[^\n]*", "", sql)
    found = re.findall(r"\$q\$(.*?)\$q\$", sql, re.S)
    sql = re.sub(r"\$q\$.*?\$q\$", "''", sql, flags=re.S)
    return found + [m.replace("''", "'") for m in re.findall(r"'((?:[^']|'')*)'", sql)]


def test_consolidated_query_exists_and_guards_optional_schemas() -> None:
    sql = _consolidated_query()
    code = _strip_sql_literals(sql)
    # One statement, a plain SELECT through a WITH, and nothing that writes or changes state.
    assert code.strip().upper().startswith("WITH ") and code.strip().endswith(";")
    assert code.count(";") == 1, "the consolidated query must be a single statement"
    forbidden = r"\b(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|GRANT|REVOKE|TRUNCATE|ANALYZE|VACUUM|COPY|INTO|SET|CALL|DO)\b"
    assert not re.search(forbidden, code, re.I), re.search(forbidden, code, re.I).group(0)
    # Exact per-table counts use query_to_xml, as in D3.
    assert "query_to_xml(format('select count(*) as c from %I.%I'" in sql
    assert "n_live_tup" not in sql
    # Optional Supabase relations: never named outside a string literal (a plain reference fails at parse time)
    # and every one is behind a to_regclass guard.
    for rel in OPTIONAL_SUPABASE_RELATIONS:
        assert rel not in code, f"{rel} is referenced outside a string literal"
        assert f"to_regclass('{rel}')" in sql, f"{rel} has no to_regclass guard"
        assert any(f" from {rel}" in lit and lit.lower().startswith("select ") for lit in _sql_literals(sql)
                   if "to_regclass" not in lit), f"{rel} is never read through query_to_xml"
    # Every dynamic read is a SELECT passed to query_to_xml and sits in a CASE behind its guard.
    assert sql.count("query_to_xml(") >= 1 + len(OPTIONAL_SUPABASE_RELATIONS)
    assert sql.count("WHEN to_regclass(") >= len(OPTIONAL_SUPABASE_RELATIONS)
    for lit in _sql_literals(sql):
        if lit in OPTIONAL_SUPABASE_RELATIONS:
            continue  # the argument of a to_regclass guard
        if any(rel in lit for rel in OPTIONAL_SUPABASE_RELATIONS):
            assert lit.lower().startswith("select "), lit
    # awsdms_ tables are kept out of the application counts and listed separately.
    assert "NOT LIKE 'awsdms\\_%'" in sql and "dms_artifacts" in sql
    # An empty string has no text node: the provider list must tolerate it (found on a live project).
    assert "COALESCE((xpath(" in sql


def test_consolidated_query_output_keys_table_maps_every_key() -> None:
    text = _ref("shared/discovery-queries.md")
    sql = _consolidated_query()
    table = text.split("**Output keys.**")[1].split("\n\n")[1]
    keys = set(re.findall(r"`(d\d+(?:\.[a-z_]+)?)`", table))
    inventory = _ref("shared/schema-source-inventory.md")
    for top in re.findall(r"^  '(d\d+)'", sql, re.M):
        assert any(k == top or k.startswith(top + ".") for k in keys), f"output keys table omits {top}"
    for key in keys:
        leaf = key.split(".")[-1]
        assert f"'{leaf}'" in sql or leaf == key, f"{key} is not a key of the query output"
    fields = set(re.findall(r"`((?:[a-z_]+\.)+[a-z_]+|tables_without_pk|type_flags|extensions)`", table))
    for field in fields:
        if field.startswith("d"):
            continue
        assert f'"{field.split(".")[-1]}"' in inventory, f"{field} is not a source-inventory.json field"
    for item in ("D2", "D3", "D4", "D5", "D6", "D7", "D8", "D11", "D12"):
        assert item in table, item


def test_assess_discover_uses_the_consolidated_query_first() -> None:
    discover = _ref("phases/assess/assess-discover.md")
    step2 = discover.split("## Step 2")[1].split("## Step 3")[0]
    assert "Use the consolidated query first" in step2
    assert "Consolidated query (D2 to D8, D11, D12)" in step2
    assert "one `execute_sql` call" in step2 and "psql -t -A" in step2
    assert "fall back to the per-item queries" in step2
    assert "still read-only" in step2
    assert step2.index("Use the consolidated query first") < step2.index("- PostgreSQL version,")
    queries = _ref("shared/discovery-queries.md")
    assert "use the per-item queries in D2 to D12 below" in queries
    for i in (2, 3, 4, 5, 6, 7, 8, 12):
        assert re.search(rf"^## D{i}:", queries, re.M), f"per-item fallback D{i} is missing"


def test_storage_size_queries_sum_a_number_not_text() -> None:
    for path in REFS.rglob("*.md"):
        assert not re.search(r"SUM\(metadata->>", path.read_text(encoding="utf-8")), (
            f"{path.relative_to(REFS)} sums text (sum(text) does not exist); cast the value inside the SUM")


SMALL_COPY = "phases/migrate/migrate-small-copy.md"
SMALL_COPY_BLOCKS = ("eligibility", "schema-ddl", "load-order-and-foreign-keys", "insert-and-read", "sequence-reset", "validation", "schema-parity")


def _small_copy_sql_blocks() -> dict[str, str]:
    found = {}
    for block in re.findall(r"```sql\n(.*?)```", _ref(SMALL_COPY), re.S):
        m = re.match(r"-- small-copy: ([a-z-]+)\n", block)
        if m:
            found[m.group(1)] = block
    return found


def test_small_copy_file_exists_is_registered_and_within_budget() -> None:
    path = REFS / SMALL_COPY
    assert path.is_file()
    assert len(path.read_text(encoding="utf-8").splitlines()) < 800
    assert SMALL_COPY in EXPECTED_FILES
    skill = SKILL_MD.read_text(encoding="utf-8")
    assert re.search(r"├── migrate-small-copy\.md\s+# Small-database offline copy", skill), "file tree entry missing"
    rule = next(line for line in skill.splitlines() if line.startswith("| Migrate | `references/phases/migrate/migrate-small-copy.md`"))
    assert "IPv6-only" in rule and "no shell" in rule and "50 MB" in rule and "20,000 rows" in rule
    assert "`migrate/migrate-small-copy.md`" in _ref("shared/README.md")
    assert _ref(SMALL_COPY).startswith("> Part of the migrate phase")
    assert "(../../shared/README.md)" in _ref(SMALL_COPY).splitlines()[0]


def test_small_copy_states_thresholds_and_idempotence() -> None:
    text = _ref(SMALL_COPY)
    for phrase in ("at most 50 MB", "52,428,800", "at most 20,000", "ON CONFLICT", "DO NOTHING", "awsdms_", "typeHint",
                   "batch-execute-statement", "DatabaseResumingException", "Not yet verified live", "Verified locally",
                   "OVERRIDING SYSTEM VALUE", "after_load", "count(*)", "checksum", "pg_stat_user_tables", "not valid for validation"):
        assert phrase in text, phrase
    assert "A table without a primary key is out of scope" in text
    assert "is repeated safely" in text or "repeated safely" in text
    assert "never the row estimate in `pg_stat_user_tables`" in text
    # the six typeHint values of the Data API are all in the mapping table, and timestamps are sent as text with a cast
    for hint in ("`DATE`", "`DECIMAL`", "`JSON`", "`TIME`", "`TIMESTAMP`", "`UUID`"):
        assert hint in text, hint
    assert "timestamps go as text and the cast restores the exact value" in text
    # triggers must not exist while rows load
    assert "Triggers are `after_load` on purpose" in text


def test_small_copy_never_prints_secrets() -> None:
    text = _ref(SMALL_COPY)
    assert "--secret-arn" in text and "by reference" in text
    for line in text.splitlines():
        if "get-secret-value" in line:
            assert "Never call" in line, line
    assert "never echoed" in text and "Never call `aws secretsmanager get-secret-value`" in text
    # no connection string or secret value is ever written into the document
    assert not re.search(r"postgres(ql)?://[^\s`<]*:[^\s`<@]+@", text)
    assert not re.search(r"AKIA[0-9A-Z]{16}", text)


def test_small_copy_cites_the_data_api_limits() -> None:
    text = _ref(SMALL_COPY)
    for url in (
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-operations.html",
        "https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_BatchExecuteStatement.html",
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-timeouts.html",
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.limitations.html",
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.troubleshooting.html",
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html",
        "https://docs.aws.amazon.com/rdsdataservice/latest/APIReference/API_ExecuteStatement.html",
    ):
        assert url in text, url
    for phrase in ("4 MiB", "1 MiB", "45 seconds", "65,536", "at most 500 rows", "one statement per call",
                   "Array parameters are not supported", "no trailing semicolon"):
        assert phrase in text, phrase


def test_small_copy_sql_blocks_are_labelled_and_read_only() -> None:
    blocks = _small_copy_sql_blocks()
    assert set(blocks) == set(SMALL_COPY_BLOCKS), sorted(blocks)
    forbidden = r"\b(INSERT|UPDATE|DELETE|CREATE|DROP|ALTER|GRANT|REVOKE|TRUNCATE|ANALYZE|VACUUM|COPY|INTO|CALL|DO)\b"
    for name, sql in blocks.items():
        code = _strip_sql_literals(sql)
        assert code.count(";") == 1 and code.strip().endswith(";"), f"{name} must be a single statement"
        assert not re.search(forbidden, code, re.I), f"{name}: {re.search(forbidden, code, re.I).group(0)}"
        assert "n_live_tup" not in sql, name
    # generated statements never end with a semicolon (the Data API rejects it) and DMS leftovers are excluded
    ddl = blocks["schema-ddl"]
    assert ddl.count("NOT LIKE 'awsdms\\_%'") >= 1 and "'after_load'" in ddl and "'before_load'" in ddl
    assert "ARRAY['public']" in ddl
    # extensions: only an allowlist is created, never "every installed extension"
    assert "AS extensions" in ddl and "e.extname = ANY (cfg.extensions)" in ddl
    assert "FROM pg_extension e WHERE e.extname <> 'plpgsql'" not in ddl
    assert "ext_prefix" in ddl and "regexp_replace(pg_get_expr" in ddl
    prose = _ref(SMALL_COPY)
    for name in ("supabase_vault", "pg_graphql", "pgsodium", "pg_net"):
        assert f"`{name}`" in prose, name
    for phrase in ("`aurora` value is `compatible`", "never created", "Extension schema."):
        assert phrase in prose, phrase
    assert "{offset}" in blocks["insert-and-read"] and "ON CONFLICT (%s) DO NOTHING" in blocks["insert-and-read"]
    assert "CAST(:%s AS %s)" in blocks["insert-and-read"] and "::%s" not in blocks["insert-and-read"]
    assert "md5(t::text)" in blocks["validation"] and "count(*)" in blocks["validation"]
    assert "'skipped'" in blocks["load-order-and-foreign-keys"] and "self-reference" in blocks["load-order-and-foreign-keys"]


def test_small_copy_retry_helper_retries_only_on_the_resume_error(tmp_path) -> None:
    import os
    import shutil
    import stat
    import subprocess
    bash = shutil.which("bash")
    if bash is None:
        return
    helper = next(b for b in re.findall(r"```bash\n(.*?)```", _ref(SMALL_COPY), re.S) if b.startswith("data_api()"))
    stub = tmp_path / "aws"
    stub.write_text(
        "#!/bin/bash\n"
        'n=$(cat "$STUB_STATE" 2>/dev/null || echo 0); n=$((n+1)); echo $n > "$STUB_STATE"\n'
        'case "$STUB_MODE" in\n'
        '  resume2) if [ "$n" -le 2 ]; then echo "An error occurred (DatabaseResumingException)" >&2; exit 254; fi; echo ok;;\n'
        '  always) echo "An error occurred (DatabaseResumingException)" >&2; exit 254;;\n'
        '  other) echo "An error occurred (BadRequestException)" >&2; exit 254;;\n'
        "esac\n",
        encoding="utf-8",
    )
    stub.chmod(stub.stat().st_mode | stat.S_IXUSR)
    for mode, want_rc, want_calls in (("resume2", 0, 3), ("always", 1, 8), ("other", 1, 1)):
        state = tmp_path / f"state-{mode}"
        env = dict(os.environ, PATH=f"{tmp_path}{os.pathsep}{os.environ['PATH']}", STUB_MODE=mode, STUB_STATE=str(state))
        script = helper + "\nsleep() { :; }\ndata_api execute-statement --sql 'SELECT 1'\n"
        result = subprocess.run([bash, "-c", script], env=env, capture_output=True, text=True, timeout=30)
        calls = int(state.read_text().strip())
        assert (result.returncode, calls) == (want_rc, want_calls), (mode, result.returncode, calls, result.stderr)


def test_migrate_md_points_to_small_copy() -> None:
    migrate = _ref("phases/migrate/migrate.md")
    section = migrate.split("### Execution Method Decision")[1].split("### Step 1")[0]
    assert "references/phases/migrate/migrate-small-copy.md" in section
    assert "MCP Data Copy" not in migrate and "< 10K rows per table" not in migrate
    assert "at most 50 MB" in section and "20,000 rows" in section
    assert "migrate-small-copy.md" in _ref("phases/assess/assess-confirm.md")
    q20 = next(r for r in _catalog_rows("Q") if r[0] == "Q20")
    assert "migrate-small-copy.md" in " ".join(q20) and "50 MB" in " ".join(q20)


HOST_NAMES = [r"\bKiro\b", r"\bCursor\b", r"\bCodex\b", r"\bClaude Code\b"]


def _host_notes_section() -> str:
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    return prereq.split("#### Host notes")[1].split("#### Wrong Project Connected")[0]


def test_host_notes_table_names_four_hosts_and_exercised_only_on_kiro() -> None:
    section = _host_notes_section()
    rows = {r.split("|")[1].strip(): r for r in section.splitlines() if r.startswith("| ") and "---" not in r}
    for host in ("Kiro", "Claude Code", "Codex", "Cursor"):
        row = rows[host]
        assert re.search(r"\]\(https://[^)]+\)", row), f"{host}: no cited URL"
        assert "Verified" in row or "Unverified" in row, f"{host}: no status"
    assert "exercised only on Kiro so far" in section
    assert "claim that it was tested on the other hosts" in section
    assert "Host notes" in SKILL_MD.read_text(encoding="utf-8")


def test_no_shipped_skill_file_hardcodes_a_host_outside_the_allowed_places() -> None:
    host_notes = _host_notes_section()
    for f in SKILL_DIR.rglob("*"):
        if not f.is_file() or f.suffix not in {".md", ".py", ".json"}:
            continue
        text = f.read_text(encoding="utf-8")
        if f.name == "prerequisites-and-connectivity.md":
            text = text.replace(host_notes, "")
        for line in text.splitlines():
            if f == SKILL_MD and "source=ide-startupAdvisor-" in line:
                continue  # the Contextual offers host list stays
            for pattern in HOST_NAMES:
                assert not re.search(pattern, line), f"{f.relative_to(SKILL_DIR)}: {pattern}"
            assert "autoApprove" not in line, f"{f.relative_to(SKILL_DIR)}: autoApprove"


def test_generic_mcp_entry_has_no_host_only_fields() -> None:
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    blocks = re.findall(r"```json\n(.*?)```", prereq, re.S)
    entries = {}
    for block in blocks:
        data = json.loads(block)
        entries.update(data)
    assert "supabase" in entries and "awslabs.postgres-mcp-server" in entries
    assert set(entries["supabase"]) == {"type", "url"}
    for name, entry in entries.items():
        assert "disabled" not in entry and "autoApprove" not in entry, name
    assert "autoApprove" not in _host_notes_section().split("| Claude Code |")[1]


RECIPE_HEADING = "### Provision with the AWS CLI (no Aurora MCP needed)"


def _recipe_section() -> str:
    target = _ref("phases/mobilize/mobilize-target.md")
    assert RECIPE_HEADING in target
    return target.split(RECIPE_HEADING)[1].split("### Post-Provisioning Configuration")[0]


def test_mobilize_target_has_the_cli_provisioning_recipe() -> None:
    target = _ref("phases/mobilize/mobilize-target.md")
    assert target.index("### Cluster Provisioning Decisions") < target.index(RECIPE_HEADING)
    assert target.index(RECIPE_HEADING) < target.index("### Post-Provisioning Configuration")
    recipe = _recipe_section()
    for token in (
        "create-security-group",
        "create-db-cluster",
        "create-db-instance",
        "describe-db-clusters",
        "describe-db-engine-versions",
        "--serverless-v2-scaling-configuration",
        "--manage-master-user-password",
        "--enable-http-endpoint",
        "--storage-encrypted",
        "SecondsUntilAutoPause=600",
        "aws rds enable-http-endpoint",
        "ServerlessV2FeaturesSupport",
        "HttpEndpointEnabled",
        "MasterUserSecret.SecretArn",
        "MinCapacity=0.5",
        "no inbound rules",
        "Estimated monthly cost",
        "recommended.monthly_total",
        "aws rds wait db-instance-available",
        "Project=<project-tag>",
    ):
        assert token in recipe, token
    # the ceiling comes from the confirmed plan; 2 is only a proposal when the plan has no acu_max
    assert "MinCapacity=0,MaxCapacity=<target.acu_max>,SecondsUntilAutoPause=600" in recipe
    assert "MaxCapacity=2" not in recipe and "propose 2 only when the plan has no `acu_max`" in recipe
    assert "describe before retry" in recipe.lower()
    assert "Aurora PostgreSQL MCP server is optional" in recipe
    assert "get-secret-value" not in recipe
    assert not re.search(r"\b\d{12}\b", recipe), "no account id in the recipe"
    assert not re.search(r"arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d+", recipe), "no literal ARN in the recipe"


def test_provisioning_recipe_commands_use_known_cli_parameters() -> None:
    import shutil
    import subprocess

    aws = shutil.which("aws")
    if aws is None:
        return  # the AWS CLI is not installed; the flag check needs its skeleton
    recipe = _recipe_section()
    commands = {
        ("rds", "create-db-cluster"): None,
        ("rds", "create-db-instance"): None,
        ("ec2", "create-security-group"): None,
    }
    for block in re.findall(r"```bash\n(.*?)```", recipe, re.S):
        joined = block.replace("\\\n", " ")
        for line in joined.splitlines():
            m = re.match(r"aws (\w+) ([\w-]+) (.*)", line.strip())
            if not m or (m.group(1), m.group(2)) not in commands:
                continue
            flags = re.findall(r"(?:^|\s)--([a-z0-9-]+)", m.group(3))
            commands[(m.group(1), m.group(2))] = flags
    for (service, command), flags in commands.items():
        assert flags, f"{service} {command} is missing from the recipe"
        result = subprocess.run(
            [aws, service, command, "--generate-cli-skeleton", "input"],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            return  # this CLI cannot print the skeleton; nothing to compare against
        known = {k.lower() for k in json.loads(result.stdout)}
        for flag in flags:
            name = flag[3:] if flag.startswith("no-") else flag
            assert name.replace("-", "") in known, f"aws {service} {command}: unknown flag --{flag}"


def test_fast_path_points_to_the_recipe() -> None:
    confirm = _ref("phases/assess/assess-confirm.md")
    fast = confirm.split("## Fast Path")[1]
    assert "Provision with the AWS CLI" in fast
    assert "needs no inbound rule" in fast
    for token in ("application host in the VPC", "native replication", "DMS"):
        assert token in fast, token
    small = _ref("phases/migrate/migrate-small-copy.md")
    target_row = next(line for line in small.splitlines() if line.startswith("| Target |"))
    assert "Provision with the AWS CLI" in target_row
    assert "--enable-http-endpoint" in target_row and "aws rds enable-http-endpoint" in target_row


def test_mobilize_decision_0_uses_the_confirmed_capacity() -> None:
    mobilize = _ref("phases/mobilize/mobilize.md")
    step5 = mobilize.split("**Step 5: Present networking plan to user:**")[1].split("### Subnet CIDR Calculation")[0]
    for token in ("cost-estimate.json", "target.acu_min", "target.acu_max", "target.auto_pause", "plan_confirmed"):
        assert token in step5, token
    assert "Do not offer a different minimum" in step5


def test_aurora_mcp_is_optional_and_never_mandatory() -> None:
    for f in SKILL_DIR.rglob("*.md"):
        text = f.read_text(encoding="utf-8")
        assert "MANDATORY PREREQUISITE" not in text, f.name
        assert "Do NOT proceed with provisioning until" not in text, f.name
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    section = prereq.split("### Aurora PostgreSQL MCP Server")[1].split("## Connectivity Verification Checklist")[0]
    for token in (
        "optional",
        "get_database_connection_info",
        "never blocks",
        "Provision with the AWS CLI",
        "the agent never edits MCP configuration",
    ):
        assert token in section, token
    checklist = prereq.split("## Connectivity Verification Checklist")[1]
    line = next(x for x in checklist.splitlines() if "Aurora PostgreSQL MCP server" in x)
    assert line.startswith("- [ ] If the Aurora PostgreSQL MCP server is registered:"), line


def test_auto_pause_text_agrees_across_files() -> None:
    trouble = _ref("shared/troubleshooting.md")
    entry = trouble.split("### DatabaseResumingException / first request after idle is slow")[1].split("\n## ")[0]
    for token in ("DatabaseResumingException", "about 10 seconds", "about 15 seconds", "10 idle minutes", "MinCapacity=0.5"):
        assert token in entry, token
    assert "data-api-app-guide.md" in entry and "migrate-small-copy.md" in entry
    assert "scales to 0.5 ACU minimum" not in _ref("phases/assess/assess-analysis.md")
    assert "0 ACU with automatic pause" in _ref("phases/assess/assess-analysis.md")
    assert "SecondsUntilAutoPause=600" in _recipe_section()
    guide = REFS / "shared" / "data-api-app-guide.md"
    if guide.exists():  # created in a later step; once it exists the retry numbers must match
        text = guide.read_text(encoding="utf-8")
        assert "8 attempts" in text and "2 s" in text and "about 10 seconds" in text


DATA_API_GUIDE = "shared/data-api-app-guide.md"
# Optional: a local copy of the app the Data API guide was tested with. The next test runs only when
# SUPABASE_TESTED_APP_DIR points at it.
_TESTED_APP_DIR = os.environ.get("SUPABASE_TESTED_APP_DIR", "")
TESTED_APP = Path(_TESTED_APP_DIR) if _TESTED_APP_DIR else None


def test_data_api_guide_is_registered_and_within_budget() -> None:
    assert DATA_API_GUIDE in EXPECTED_FILES
    guide = _ref(DATA_API_GUIDE)
    assert len(guide.splitlines()) < 800
    assert guide.splitlines()[0].startswith("> Part of the app refactor (Migrate).")
    assert "[shared/README.md](README.md)" in guide.splitlines()[0]
    skill = SKILL_MD.read_text(encoding="utf-8")
    assert "data-api-app-guide.md" in skill.split("## Execution")[0]
    rows = [x for x in skill.splitlines() if x.startswith("| Migrate |") and "references/shared/data-api-app-guide.md" in x]
    assert len(rows) == 1 and "connectivity method is the Aurora Data API" in rows[0]
    assert "├── data-api-app-guide.md" in skill
    assert "`data-api-app-guide.md`" in _ref("shared/README.md")


def test_data_api_guide_covers_the_tested_patterns() -> None:
    guide = _ref(DATA_API_GUIDE)
    for token in (
        "DatabaseResumingException",
        "json_agg",
        "uuid(",
        "json(",
        "formatRecordsAs",
        ":name",
        "AWS_REGION",
        "AURORA_CLUSTER_ARN",
        "AURORA_SECRET_ARN",
        "AURORA_DATABASE",
        "AWS_ROLE_ARN",
        "pnpm",
        "stale",
        "force-dynamic",
        "$ACTION_ID_",
        "server-reference-manifest.json",
        "tsc --noEmit",
        "transactions",
        "1 MB",
        "Realtime",
        "@aws-sdk/client-rds-data",
        "@vercel/oidc-aws-credentials-provider",
        "@supabase/ssr",
        "8 attempts",
        "about 50 s",
        "migrate-small-copy.md",
    ):
        assert token in guide, token


@pytest.mark.skipif(TESTED_APP is None or not TESTED_APP.is_dir(), reason="set SUPABASE_TESTED_APP_DIR to a local copy of the tested app to run this test")
def test_data_api_guide_snippets_match_the_tested_files() -> None:
    sources = [(TESTED_APP / rel).read_text(encoding="utf-8") for rel in ("lib/db.ts", "lib/data.ts", "app/actions.ts")]
    blocks = re.findall(r"^```typescript\n(.*?)^```$", _ref(DATA_API_GUIDE), flags=re.S | re.M)
    assert len(blocks) >= 8
    for block in blocks:
        snippet = block.rstrip("\n")
        assert any(snippet in source for source in sources), snippet.splitlines()[0]
    # Each tested function the guide names is quoted.
    joined = "\n".join(blocks)
    for name in ("getProjects", "getProject", "getTasks", "messageOf", "createProject", "deleteProject", "updateTaskStatus"):
        assert f"function {name}(" in joined, name


def test_data_api_guide_names_no_real_identifiers() -> None:
    guide = _ref(DATA_API_GUIDE)
    assert not re.search(r"(?<!\d)\d{12}(?!\d)", guide)
    assert not re.search(r"arn:aws[a-z-]*:[a-z0-9-]*:[a-z0-9-]*:\d{12}:", guide)
    assert not re.search(r"\bAKIA[0-9A-Z]{12,}", guide)
    assert "aws_secret_access_key" not in guide.lower()
    for token in set(re.findall(r"(?<![a-z0-9])[a-z]{20}(?![a-z0-9])", guide)):
        assert hashlib.sha256(token.encode()).hexdigest() != REAL_PROJECT_REF_SHA256


def test_refactor_guide_points_to_the_data_api_guide() -> None:
    refactor = _ref("shared/feature-mapping-app-refactor.md")
    assert "### Aurora Data API client for Next.js server code" in refactor
    section = refactor.split("### Aurora Data API client for Next.js server code")[1].split("\n### ")[0]
    assert "[data-api-app-guide.md](data-api-app-guide.md)" in section
    assert "`pg` driver only" in section and "`$1`" in section
    assert "supersede" in section
    assert "data-api-app-guide.md" in _ref("shared/feature-mapping-vercel-dms-cost.md")


# ---- extension labels from two sources, and the post-copy checklist

RELEASE_NOTES_URL = "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html"
USER_GUIDE_POINTER_URL = "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Extensions.html"
USER_GUIDE_EXTENSIONS_URL = "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Appendix.PostgreSQL.CommonDBATasks.html"
SUPABASE_ONLY_EXTENSIONS = ("supabase_vault", "pg_graphql", "pgsodium", "pg_net", "pg_jsonschema", "pgjwt")
FALLBACK_EXTENSIONS = (
    "pgcrypto", "uuid-ossp", "pg_stat_statements", "postgis", "pg_trgm", "btree_gist", "btree_gin", "hstore",
    "citext", "intarray", "ltree", "tablefunc", "unaccent", "fuzzystrmatch", "pg_buffercache", "vector", "pgaudit",
)


def _extensions_audit() -> str:
    return _ref("phases/assess/assess-analysis.md").split("### Extensions Audit")[1].split("\n### ")[0]


def test_assess_names_the_documentation_check_and_the_aws_page() -> None:
    audit = _extensions_audit()
    for url in (RELEASE_NOTES_URL, USER_GUIDE_POINTER_URL, USER_GUIDE_EXTENSIONS_URL):
        assert url in audit, url
    for phrase in (
        "Extensions supported for Amazon Aurora PostgreSQL",
        "Working with extensions and foreign data wrappers",
        "aurora_source",
        "aurora_doc_checked_version",
        "Required when documentation tools are available",
        "aws___search_documentation",
        "aws___read_documentation",
        "not listed",
        "rds.allowed_extensions",
        "pg_tle",
        "SELECT extname, extversion FROM pg_extension ORDER BY extname;",
    ):
        assert phrase in audit, phrase
    for name in SUPABASE_ONLY_EXTENSIONS:
        assert f"`{name}`" in audit, name
    # names on the page differ from pg_extension.extname, and the cell is not always a version
    for phrase in ("case-insensitive", "`pgvector` is `vector`", "`pgAudit` is `pgaudit`", "`PostGIS` is `postgis`",
                   "(contrib-spi)", "`Yes`", "`ICU module`", "Any non-blank cell other than `NA` or a dash"):
        assert phrase in audit, phrase
    # the page lists supported extensions only: the skill must not claim it documents unsupported ones
    assert 'never "documented as unsupported"' in audit
    shape = _ref("shared/schema-source-inventory.md")
    assert '"aurora_source": "docs|fixed_list|cluster"' in shape and '"aurora_doc_checked_version": "17.7"' in shape
    assert "overrides" in shape or "`cluster` is written by Mobilize and overrides the other two" in shape


def test_fixed_list_is_only_a_fallback() -> None:
    audit = _extensions_audit()
    # one list only: the audit has no inline copy of the compatible names
    assert "pg_trgm, btree_gist" not in audit and "pgcrypto, uuid-ossp" not in audit
    for phrase in ("Fallback only", "`fixed_list`", "`needs_review`, never `compatible`", "the AWS documentation was not checked"):
        assert phrase in audit, phrase
    platform = _ref("shared/feature-mapping-platform.md")
    section = platform.split("## Supabase Extension Compatibility with Aurora PostgreSQL")[1].split("\n## ")[0]
    for phrase in ("fixed fallback list", "`needs_review`, never `compatible`", "overrides this table and the documentation"):
        assert phrase in section, phrase
    rows = {m.group(1): m.group(2) for m in re.finditer(r"^\| `([^`]+)` \| ([^|]+) \|", section, re.M)}
    for name in FALLBACK_EXTENSIONS:
        assert rows.get(name, "").startswith("Yes"), name
    for name in SUPABASE_ONLY_EXTENSIONS:
        assert rows.get(name, "").startswith("No"), name
    assert "Extensions Audit" in _ref("shared/discovery-queries.md").split("## D11: Extension classification")[1].split("\n## ")[0]
    d11 = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| D11 |"))
    assert "Extensions Audit" in d11 and "fallback" in d11
    report = _ref("shared/report-template.md")
    assert "which source decided the extension labels" in report and "checked again on the cluster at Mobilize" in report


CLUSTER_EXTENSION_QUERY = "SELECT name, default_version, installed_version FROM pg_available_extensions ORDER BY name"


def test_mobilize_checks_pg_available_extensions_and_the_target_overrides_the_docs() -> None:
    target = _ref("phases/mobilize/mobilize-target.md")
    heading = "### Check extensions on the cluster"
    assert target.index(RECIPE_HEADING) < target.index(heading) < target.index("### Post-Provisioning Configuration")
    section = target.split(heading)[1].split("\n### ")[0]
    assert f'--sql "{CLUSTER_EXTENSION_QUERY}" --format-records-as JSON' in section
    assert f'-c "{CLUSTER_EXTENSION_QUERY};"' in section
    assert "aws rds-data execute-statement" in section and "psql" in section
    assert "DatabaseResumingException" in section and "migrate-small-copy.md" in section
    for phrase in ("The target result overrides the documentation", "unsupported", "needs_review", "aurora_source", "`cluster`",
                   "source-inventory.json", "Do not fall back to the Assess labels"):
        assert phrase in section, phrase
    # the four rules, one table row each
    rows = [line for line in section.splitlines() if line.startswith("| `")]
    assert len(rows) == 4, rows
    assert any("Listed" in r and "Keep it" in r for r in rows)
    assert any("Missing" in r and "Stop the copy for that extension" in r and "ask" in r for r in rows)
    assert any("Listed" in r and "Ask before adding it" in r for r in rows)
    assert any("Missing" in r and "Confirm `unsupported`" in r for r in rows)
    # extensions are no longer created unconditionally, and the documentation lookup moved to Assess
    post = target.split("### Post-Provisioning Configuration")[1].split("\n### ")[0]
    assert "CREATE EXTENSION IF NOT EXISTS pgcrypto" not in post and 'CREATE EXTENSION IF NOT EXISTS "uuid-ossp"' not in post
    assert "CREATE EXTENSION IF NOT EXISTS pg_stat_statements" in post
    assert "search_documentation" not in post and "Check extensions on the cluster" in post
    assert "only those that passed the target check, `aurora_source` is `cluster`" in _ref("phases/mobilize/mobilize-replication.md")


def test_copy_uses_only_labels_that_passed_the_target_check() -> None:
    small = _ref(SMALL_COPY)
    section = small.split("## 3. Rebuild the schema from the source catalog")[1].split("\n## 4.")[0]
    step0 = section.split("Run the query below on the source")[0]
    assert "**Step 0. Confirm the extension labels on the cluster.**" in step0
    for phrase in ("phases/mobilize/mobilize-target.md", "Check extensions on the cluster", "overrides the documentation",
                   "`aurora_source` set to `cluster`", "If the check has not run, run it now", "If it cannot run, stop and ask"):
        assert phrase in step0, phrase
    # the one-line Data API call sits in Step 0, so this file alone is enough to run the check
    assert "data_api execute-statement" in step0 and CLUSTER_EXTENSION_QUERY in step0
    assert "whose `aurora` value is `compatible` and whose `aurora_source` is `cluster`" in section
    # commit 8f80f6b: the query text keeps its allowlist behavior and does not read the new field
    ddl = _small_copy_sql_blocks()["schema-ddl"]
    assert "e.extname = ANY (cfg.extensions)" in ddl and "aurora_source" not in ddl


def test_small_copy_post_copy_checklist_is_ordered() -> None:
    small = _ref(SMALL_COPY)
    assert "### Post-copy checklist" in small
    section = small.split("### Post-copy checklist")[1].split("\n## ")[0]
    markers = ["count(*)", "md5", "SHOW timezone", "ANALYZE", "schema-parity", "pg_stat_statements", "gen_random_uuid",
               "PostgreSQL 13", "sequence-reset", "after_load"]
    positions = [section.index(m) for m in markers]
    assert positions == sorted(positions), dict(zip(markers, positions))
    numbered = re.findall(r"^(\d)\. \*\*([^*]+)\*\*", section, re.M)
    assert [n for n, _ in numbered] == ["1", "2", "3", "4", "5", "6", "7"], numbered
    assert [title.rstrip(".") for _, title in numbered] == [
        "Exact row counts", "Checksums", "ANALYZE", "Schema parity", "Extensions", "Sequences", "Triggers last"]
    for phrase in ("left 0 analyzed tables", "pg_stat_user_tables", "last_analyze", "last_autoanalyze", '--sql "ANALYZE"',
                   "built in on PostgreSQL 13 and later", "repeat steps 1 and 2", "(`aurora_source` is `cluster`)"):
        assert phrase in section, phrase
    # the live run's checksum form is named next to the generated one; both compare row text
    assert "md5(string_agg(x::text, ',' ORDER BY pk))" in small and "md5(string_agg(md5(t::text)" in small
    # section 11 and 12 follow the checklist and the live run
    assert "post-copy checklist in section 9" in small and "the source that decided it" in small
    assert "Verified live once, on a small database" in small and "about 10 seconds later" in small and "14.8 seconds" in small
    for heading in ("Verified locally", "Not yet verified live"):
        assert heading in small, heading


def test_schema_parity_query_excludes_dms_leftovers() -> None:
    sql = _small_copy_sql_blocks()["schema-parity"]
    for token in ("awsdms", "contype", "pg_indexes", "information_schema.columns"):
        assert token in sql, token
    # every count reads from the table list `t`, which excludes awsdms_ tables, and the constraints join to it
    assert sql.count("c.relname NOT LIKE 'awsdms\\_%'") == 1
    assert "(SELECT count(*) FROM t) AS tables" in sql
    assert sql.count("JOIN t ON") == 6
    for kind, alias in (("p", "primary_keys"), ("u", "unique_constraints"), ("c", "check_constraints"), ("f", "foreign_keys")):
        assert f"WHERE k.contype = '{kind}') AS {alias}" in sql, alias
    assert "JOIN t ON t.oid = k.conrelid" in sql
    assert "ANALYZE" not in sql.upper()


def test_migrate_md_and_fast_path_point_to_the_post_copy_checklist() -> None:
    step5 = _ref("phases/migrate/migrate.md").split("### Step 5: Post-Restore Validation")[1].split("### Step 6")[0]
    assert "applies to every offline path" in step5
    assert "phases/migrate/migrate-small-copy.md` § Post-copy checklist" in step5
    fast = _ref("phases/assess/assess-confirm.md").split("## Fast Path")[1]
    assert "post-copy checklist" in fast and "migrate-small-copy.md" in fast
    # the Assess-end Validation checklist in the intake catalog is a gate for the end of Assess: it stays as it was
    assert "Post-copy checklist" not in _ref("shared/intake-catalog.md")


def test_amplify_pointer_is_information_only() -> None:
    text = _ref("shared/aws-amplify-when-it-fits.md")
    assert "https://docs.aws.amazon.com/amplify/latest/userguide/welcome.html" in text
    for phrase in ("never the default", "Never start an Amplify migration", "continue the migration as planned"):
        assert phrase in text, phrase
    assert "aws-amplify-when-it-fits.md" in SKILL_MD.read_text(encoding="utf-8")
    # the network connector needs a paid plan, and the pointer text matches condition 2 (Auth or the SDK)
    assert "Pro and Pro Plus" in text and "Supabase Auth or the Supabase SDK" in text
    for rel in ("phases/assess/assess-analysis.md", "phases/assess/assess-decisions.md"):
        assert "Pro and Pro Plus" in _ref(rel), rel
    # condition 1 carries the framework versions as a dated snapshot of the compare page, with the frameworks page link
    cond1 = next(line for line in text.splitlines() if line.startswith("| 1 | The app is a web app on a framework"))
    assert "Framework versions" in cond1 and "Next.js 15.5.15 and later (16.2 and later is recommended)" in cond1 and "snapshot from the page read 2026-12-11" in cond1
    assert "https://docs.aws.amazon.com/amplify/latest/userguide/frameworks.html" in cond1
    assert "If a condition fails or cannot be read, do not show the pointer" in text
    # the engine is named PostgreSQL 17, and the Aurora question gets only what the pages say
    assert "Name the engine as PostgreSQL 17, as the Amplify pages do" in text and "Aurora PostgreSQL 17 release notes" in text
    assert "Amazon Aurora DSQL, which the pages list as a separate integration" in text and "Name the engine as PostgreSQL, as" not in text
    # condition 3 counts extensions that an application object uses, and an answer about Amplify is not the pointer
    assert "### Extensions in condition 3" in text and "Supabase extensions that no object uses do not count" in text
    assert "An answer to a question the user asks about AWS Amplify is not the pointer" in text
def test_end_to_end_run_fixes_stay_documented() -> None:
    """Facts found by the live Supabase-to-Aurora run: each one was wrong or missing in the skill text before."""
    discovery = _ref("shared/discovery-queries.md")
    assert "Set `features.<feature>.detected` in `source-inventory.json` from the counts" in discovery
    assert discovery.count("NOT LIKE 'awsdms\\_%'") >= 3
    ddl = _small_copy_sql_blocks()["schema-ddl"]
    assert "s.relname NOT LIKE 'awsdms\\_%'" in ddl and ddl.count("p.proname NOT LIKE 'awsdms\\_%'") == 2
    vercel = _ref("shared/feature-mapping-vercel-dms-cost.md")
    assert "all three environments" not in vercel and "**Preview** environment first" in vercel
    assert "record `cdc_test` with status `not checked`" in _ref("shared/stage-reports.md")
    # a new assessment next to an earlier run asks once before a run directory is created
    skill = SKILL_MD.read_text(encoding="utf-8")
    assert "Resume `<migration_id>` or start a new run?" in skill and "leave the earlier run directory untouched" in skill
    # users in auth.users with no sign-in code in the app
    auth = _ref("shared/auth-comparison.md")
    assert "users exist, no sign-in code in the app" in auth and "no replacement needed (no sign-in in the app)" in auth
    assert "keep_on_supabase" in auth
    rule8 = next(line for line in auth.splitlines() if line.startswith("8. "))
    # choosing a service moves the users and adds no sign-in screens; the AWS pages describe pages the app invokes or redirects to
    assert "It does not add sign-in screens or session handling to the app" in rule8
    assert "the app still needs a link or redirect to them" in rule8
    assert "https://docs.aws.amazon.com/cognito/latest/developerguide/cognito-user-pools-managed-login.html" in rule8
    assert "https://docs.aws.amazon.com/amplify/latest/userguide/backend-auth.html" in rule8
    # one value for two meanings: write exactly `keep_on_supabase`, say which meaning in decision-summary.md, and say auth.users is not copied
    assert "Write exactly `keep_on_supabase`" in rule8 and "a value such as `no_replacement_needed` renders as a pending Cognito replacement" in rule8 and "any other spelling renders" not in rule8 and "In `decision-summary.md` say which meaning applies" in rule8
    assert "`auth.users` is not copied to Aurora" in rule8
    # the loading pointers do not send the agent to the Cognito file while Q16 is open (keeps the Q16 step under the 800-line budget)
    assert "Not `feature-mapping-platform.md` while Q16 is open" in skill
    assert "(not while Q16 is open; rule 8 says when)" in auth and "`feature-mapping-platform.md` (not while Q16 is open)" in _ref("shared/intake-catalog.md")
    # several earlier runs: one question that lists them, newest first, never pre-picked
    assert "name each in that one question with its `current_phase`, newest `last_updated` first (at most 5, then say how many more), and do not pick one for the user" in skill
    # sign-in use is recorded in the inventory as an optional field
    assert '"uses_supabase_auth_calls"' in _ref("shared/schema-source-inventory.md") and "OPTIONAL, boolean or null" in _ref("shared/schema-source-inventory.md")
    assert "`application.uses_supabase_auth_calls`" in _ref("shared/discovery-queries.md").split("## D14")[1] and "`application.uses_supabase_auth_calls`" in rule8
def test_auth_path_run_fixes_stay_documented() -> None:
    """Facts found by the live Auth-path run (users are real, Cognito chosen): each one was wrong or missing in the skill text before."""
    platform = _ref("shared/feature-mapping-platform.md")
    auth = platform.split("### Migration Steps (Cognito)")[1].split("### RLS Policy Updates")[0]
    # Cognito imports bcrypt hashes by CSV, so "passwords cannot be migrated directly" is wrong
    assert "cannot be migrated directly" not in auth
    assert "--password-hashing-algorithm BCRYPT" in auth and "USER_PASSWORD_AUTH" in auth
    assert "treat it as sensitive data" in auth
    # the export carries what the import needs, and the user decides about deleted, banned, and anonymous rows
    for token in ("email_confirmed_at", "raw_app_meta_data->>'provider'", "banned_until", "deleted_at", "is_anonymous"):
        assert token in auth, token
    # Cognito sets `sub` and the creation date, so the Supabase id and date need custom attributes
    assert "custom:supabase_user_id" in auth and "Cognito sets `sub` and the user creation date itself" in auth
    # the migrate-user trigger only runs for a user that is not in the pool yet
    assert "only for a user that does not exist in the pool yet" in auth
    assert "same constraint" not in _ref("shared/aws-amplify-when-it-fits.md")
    assert "Passwords do not move between sign-in services" not in _ref("shared/aws-amplify-when-it-fits.md")
    assert "Passwords do not move into the AWS Amplify backend as hashes" in _ref("shared/aws-amplify-when-it-fits.md")
    # rule 8 needs the sign-in scan and the file load
    assert "Sign-in use:" in _ref("shared/discovery-queries.md").split("## D14")[1]
    clarify = _ref("phases/assess/assess-clarify.md")
    assert "If D8 detected Auth, Storage, or Realtime" in clarify and "If the app uses Supabase Auth, Storage, or Realtime, read" not in clarify
    assert "already chose a new run at the Cold start question" in clarify.split("## Step 1: Prior-run check")[1].split("\n## ")[0]
    # the project-scoped Supabase MCP has no `list_projects`, and PF6 says how to tell write access
    d1 = _ref("shared/discovery-queries.md").split("## D1: Project reference")[1].split("\n## ")[0]
    assert "get_project_url" in d1
    pf6 = next(line for line in _ref("phases/assess/assess-discover.md").splitlines() if "PF6: Source write mode" in line)
    assert "`apply_migration`" in pf6 and "SELECT statements only" in pf6
    # Decision 9 uses the Q3 words
    assert "Q3 `production` or `business-critical` is YES" in _ref("phases/assess/assess-decisions.md")
    # condition 3: a `pg_depend` query on the extension itself returns nothing
    assert "`deptype = 'e'`" in _ref("shared/aws-amplify-when-it-fits.md")


def test_auth_user_migration_needs_explicit_confirmation() -> None:
    """The user confirms the user-migration plan before any export or Cognito resource exists."""
    platform = _ref("shared/feature-mapping-platform.md")
    section = platform.split("### Migration Steps (Cognito)")[1].split("### RLS Policy Updates")[0]
    before_steps = section.split("\n1. Export user data")[0]
    for phrase in (
        "Before any user export, hash export, user pool or app client creation, import job, or Lambda deployment",
        "wait for explicit confirmation",
        "Without it, export and create nothing",
        "how many users are in scope",
        "the password route (hash import, reset on first sign-in, migrate-user Lambda, or reset emails)",
        "banned, no usable hash such as an empty or malformed hash or a bcrypt cost of 14 or above (the import tool page documents a maximum of 12, and a test accepted cost 13), OAuth-only, unconfirmed email",
        "public client without secret",
        "the agent's own queries on the Supabase side stay read-only (the migrate-user Lambda route is the exception: each password check is a real Supabase sign-in that creates a session and updates `last_sign_in_at`)",
        "password hashes are never shown in chat or written to the repo",
    ):
        assert phrase in before_steps, phrase
    rule8 = next(line for line in _ref("shared/auth-comparison.md").splitlines() if line.startswith("8. "))
    # the plan and the yes come when the user asks to move the users, after Assess is completed; Q16 records only the choice
    assert "wait for explicit confirmation before any user export or Cognito resource" not in rule8
    assert "record the choice and do not export or create anything" in rule8
    assert "The user-migration plan and its confirmation come when the user asks to move the users, after Assess is completed" in rule8
    when_runs = before_steps.split("Confirm the user migration first.")[0]
    for phrase in (
        "When this runs: Assess records only the choice",
        "not before `phases.assess` is `completed`",
        "means nothing is exported or created: revise the plan and ask again, or stop and leave `features.auth.intent` as it is",
        "The yes is not stored",
        "If the session is resumed, show the plan again",
    ):
        assert phrase in when_runs, phrase
    # no new field, phase, or pointer line for this
    assert "user_migration_confirmed" not in platform and "user_migration_confirmed" not in _ref("shared/intake-catalog.md")
    assert "Cognito" not in _ref("phases/migrate/migrate.md") and "Cognito" not in _ref("phases/migrate/migrate-cutover.md")


def test_amplify_claims_match_what_was_proven_or_documented() -> None:
    """Claims audit: each sentence below was wrong, too absolute, or unsupported before (a live test or a public AWS page backs the new wording)."""
    text = _ref("shared/aws-amplify-when-it-fits.md")
    # a test project had only pg_stat_statements and supabase_vault installed, so the other three are named only where installed
    assert "`pg_graphql`, `pg_net`, or `pgsodium` where the project has them installed" in text
    assert "Default Supabase extensions" not in text
    # the extension's own OID has no dependents of type n or a, but it does have member rows of type e
    assert "`deptype` `n` or `a` rows that point at the extension's own OID returns nothing" in text
    # a hash given as the password is stored as the literal password, and a passwordHash field is ignored
    assert "Never pass a bcrypt hash to the backend as the password" in text
    assert "is ignored without an error and leaves the user with no password" in text
    assert "each user sets a password through password reset" not in text
    # the data API page states the 1,000 row cap and the exact count rule
    assert "at most 1,000 rows" in text and "refuses planned and estimated counts" in text and "a capped number of rows" not in text
    # no storage service is an inference from the three parts the pages list
    assert "The AWS pages describe the backend as three parts" in text and "It has no storage service" not in text


def test_hosting_and_source_claims_are_not_stated_as_unverified_facts() -> None:
    """Claims audit: Netlify OIDC, Vercel Pro reachability, the network connector setup, and the read-only MCP claim had no support as written."""
    assert "for Vercel and Netlify is the Aurora Data API with OIDC" not in SKILL_MD.read_text(encoding="utf-8")
    assert "which for Vercel is the Aurora Data API with OIDC" in SKILL_MD.read_text(encoding="utf-8")
    analysis = _ref("phases/assess/assess-analysis.md")
    vercel_row = next(line for line in analysis.splitlines() if line.startswith("| Vercel (Free/Pro) |"))
    netlify_row = next(line for line in analysis.splitlines() if line.startswith("| Netlify |"))
    assert "Not by default" in vercel_row and "https://vercel.com/docs/networking/privatelink" in vercel_row
    assert "https://vercel.com/docs/connectivity/privatelink" not in analysis
    assert "cannot reach private Aurora" not in vercel_row and "cannot reach private Aurora" not in netlify_row
    assert "Not confirmed" in netlify_row
    # every Vercel and Netlify line says what the platform pages say (Pro: PrivateLink only through paid Advanced Networking; Netlify, Railway, Render: not confirmed)
    decisions = _ref("phases/assess/assess-decisions.md")
    assert "Cannot reach private Aurora" not in decisions and "Vercel Free/Pro, Netlify" not in decisions
    assert "Vercel Pro → AWS PrivateLink only through Vercel's paid Advanced Networking" in decisions
    assert "Vercel Free → no private path is listed on Vercel's PrivateLink page" in decisions
    assert "Netlify, Railway, Render → not confirmed" in decisions
    # Render's own page documents PrivateLink to resources in the user's VPC, so the line must not say that no pages document one
    assert "Render documents AWS PrivateLink to resources in the user's own AWS VPC, such as Aurora, on a Pro workspace or higher (https://render.com/docs/private-link, page read 2026-12-11)" in decisions
    assert "The pages read document static outbound IPs" not in decisions
    assert "does not document a private path into the user's AWS VPC" in netlify_row
    # the Netlify page also offers a custom VPC for Functions on request; the skill says so without claiming it reaches the user's AWS VPC
    assert "says Netlify can configure a custom virtual private cloud (VPC) for Functions on request" in netlify_row
    assert "The Netlify page also says Netlify can configure a custom VPC for Functions on request and does not say that VPC reaches the user's AWS VPC" in decisions
    assert "a VPC shared with other Vercel users (Vercel page)" in _ref("shared/feature-mapping-vercel-dms-cost.md") and "other Vercel customers" not in _ref("shared/feature-mapping-vercel-dms-cost.md")
    troubleshooting = _ref("shared/troubleshooting.md")
    assert "requires Vercel Enterprise" not in troubleshooting and "Most secure but" not in troubleshooting
    assert "https://vercel.com/docs/networking/privatelink" in troubleshooting and "Advanced Networking" in troubleshooting
    assert "Vercel free/pro" not in _ref("shared/aurora-pg-best-practices.md")
    assert "Advanced Networking" in _ref("shared/aurora-pg-best-practices.md")
    assert "| Vercel Advanced Networking + PrivateLink |" in _ref("shared/feature-mapping-vercel-dms-cost.md")
    for name in ("shared/behavioral-rules.md", "shared/feature-mapping-vercel-dms-cost.md", "phases/assess/assess-cost.md", "shared/intake-catalog.md"):
        assert "Vercel/Netlify" not in _ref(name), name
    assert "(Vercel, Netlify, Amplify)" not in _ref("shared/behavioral-rules.md") and "(Vercel, Netlify, Amplify)" not in SKILL_MD.read_text(encoding="utf-8")
    assert "OIDC available and enabled?" in _ref("shared/intake-catalog.md")
    vercel = _ref("shared/feature-mapping-vercel-dms-cost.md")
    assert "The AWS page says that when the app has an AWS Amplify backend" in vercel
    assert "must not contain an `aws:SourceAccount` condition" in vercel
    pf6 = next(line for line in _ref("phases/assess/assess-discover.md").splitlines() if "PF6: Source write mode" in line)
    assert "Note whether the Supabase connection can write" in pf6 and "judge by the tools the connection lists" in pf6
    assert "A read-only connection exposes no write tool" not in pf6
    assert "does not say whether the write tools listed above are hidden" in pf6 and "does not say which tools it hides" not in pf6
    assert "SELECT statements only" in pf6
    # the page-only claim names its page
    assert "https://supabase.com/docs/guides/getting-started/mcp" in pf6


def test_cognito_import_text_matches_the_live_import_results() -> None:
    """Claims audit: each sentence below was contradicted or left incomplete by a live Cognito import test."""
    platform = _ref("shared/feature-mapping-platform.md")
    auth = platform.split("### Migration Steps (Cognito)")[1].split("### RLS Policy Updates")[0]
    # the export says whether a user has a password; provider is only the first provider
    assert "(encrypted_password IS NOT NULL AND encrypted_password <> '') AS has_password" in auth
    assert "Users whose `provider` is not `email` have no password" not in auth
    assert "Decide from `has_password`, not from `provider`" in auth
    # a banned user is imported enabled
    assert "`admin-disable-user`" in auth and "has no ban field" in auth
    # unverified rows are rejected by the CSV import
    assert "rejects a row whose email is not verified" in auth
    # custom attributes can be added to an existing pool
    assert "when the user pool is created" not in auth
    assert "can be added to an existing pool but cannot be removed afterwards" in auth
    # cost limit: documented 12, cost 13 accepted and 14 rejected in a test
    assert "cost factor up to 12" not in auth
    assert "AWS documents a maximum bcrypt cost factor of 12" in auth and "accepted cost 13 and rejected cost 14 and above" in auth
    assert "cognito/latest/developerguide/cognito-user-pools-using-import-tool.html" in auth
    assert "a cost above the limit" not in auth and "a cost above the documented 12" not in auth
    assert "a bcrypt cost of 14 or above fails for that user" in auth
    # page-only claims name their page
    assert "https://supabase.com/docs/guides/auth/users" in auth
    # the quota page moved: limits.html answers 301 to quotas.html, so the skill links quotas.html
    assert "cognito/latest/developerguide/quotas.html" in auth and "cognito/latest/developerguide/limits.html" not in auth
    # a user with no password cannot use the migrate-user Lambda, which checks the password against Supabase
    assert "Option A, or Option C in step 3. Option B checks the password against Supabase" in auth
    # SRP, empty hashes, job status
    assert "SRP is not available before a user's first password sign-in" in auth and "InvalidParameterException" in auth
    assert "creates the user as `RESET_REQUIRED`" in auth
    assert "A CSV where every `password_hash` is empty fails" in auth
    assert "`ImportedUsers`, `SkippedUsers`, `FailedUsers`" in auth and "a re-run skips users that already exist" in auth
    # unconfirmed users are skipped by default and listed in the plan; importing them as verified is the user's call, with the consequence stated
    assert "Users whose `email_confirmed_at` is null are skipped by default and listed in the plan" in auth
    assert "an address nobody confirmed is marked verified in Cognito" in auth
    assert "needs a password for each user that you do not have from a hash" in auth
    assert "`phone_number_verified` true if the pool auto-verifies phone" in auth
    # the export query selects phone_confirmed_at, so the agent can tell which phones are confirmed
    assert "phone, phone_confirmed_at," in auth and "A user whose `phone_confirmed_at` is not null" in auth
    assert "Ask the user whether to import those users as verified" not in auth
    # attributed edges: a banned_until in the past is not a ban, and linking a federated user is documented by AWS
    assert "banned (`banned_until` in the future)" in auth
    assert "`AdminLinkProviderForUser` before that sign-in, in a planned task or a pre sign-up Lambda trigger" in auth
    assert "cognito-user-pools-identity-federation-consolidate-users.html" in auth
    # Option C limits
    option_c = next(line for line in auth.splitlines() if "Option C:" in line)
    assert "verified email" in option_c and "50 emails per day" in option_c and "Amazon SES" in option_c


FACTS_RULE_HOST_WORDS = ("kiro", "claude", "cursor", "codex", "copilot", "windsurf", "vs code", "vscode", "gemini", "chatgpt", "openai", "anthropic", "cline", "zed")


def _between(text: str, start: str, end: str) -> str:
    assert text.count(start) == 1, start
    after = text.split(start, 1)[1]
    return after.split(end, 1)[0] if end in after else after


def test_facts_that_change_rule_is_defined_once_and_pointed_to() -> None:
    """Part 2: third-party facts are stated as documented on a date, researched when unsure, and never guessed."""
    rules = _ref("shared/behavioral-rules.md")
    section = _between(rules, "## Facts That Change", "\n## ")
    for phrase in (
        "Plan limits, quotas, prices, Regions, framework versions, extension lists, feature availability, and private-network options of Amplify, Vercel, Netlify, Cognito, Supabase, Aurora, and DMS",
        "documented as of [date read or page date]",
        "name the page",
        "tell the user to check their own plan and the current documentation before relying on it",
        "Do not present it as permanent, and do not make it vague.",
        "the user's platform or plan is not in a table of this skill, research it yourself before you answer",
        "the web search or page-fetch tool and the AWS documentation tools that the host provides",
        "Cite the page you read and the date you read it",
        "say \"not confirmed\", point the user to the documentation, and do not guess",
        "are not softened and carry no date",
    ):
        assert phrase in section, phrase
    # host-neutral: the rule names no host and no product for the search tool
    lowered = section.lower()
    for name in FACTS_RULE_HOST_WORDS:
        assert not re.search(rf"\b{re.escape(name)}\b", lowered), name
    assert "mcp" not in lowered.replace("the mcp rules", "")
    # the entry point carries one short pointer bullet
    skill = SKILL_MD.read_text(encoding="utf-8")
    bullet = next(line for line in skill.splitlines() if line.startswith("- **Facts that change**"))
    assert "references/shared/behavioral-rules.md` § Facts That Change" in bullet
    assert "not confirmed" in bullet
    assert "tell the user to check their own plan and the current documentation" in bullet
    for name in FACTS_RULE_HOST_WORDS:
        assert not re.search(rf"\b{re.escape(name)}\b", bullet.lower()), name
    assert skill.count("## Philosophy") == 1 and skill.index("## Philosophy") < skill.index(bullet) < skill.index("## Definitions")
    # pages the agent fetches while researching are untrusted data too
    assert "DMS or CloudWatch log text, and fetched web pages and search results." in skill


def test_facts_that_change_does_not_soften_safety_rules_gates_or_procedures() -> None:
    canonical = "Never enable public database access unless the user explicitly requires it with a valid reason."
    skill = SKILL_MD.read_text(encoding="utf-8")
    assert skill.count(canonical) == 3
    for rel in ("shared/behavioral-rules.md", "phases/assess/assess-analysis.md", "phases/assess/assess-decisions.md"):
        assert _ref(rel).count(canonical) == 1, rel
    # a safety line carries no date and no "not confirmed"
    for text in (skill, _ref("shared/behavioral-rules.md"), _ref("phases/assess/assess-analysis.md"), _ref("phases/assess/assess-decisions.md")):
        for line in text.splitlines():
            if canonical in line:
                assert "documented as of" not in line and "not confirmed" not in line.lower(), line[:120]
    rules = _ref("shared/behavioral-rules.md")
    assert "3. **NEVER ask for AWS_ACCESS_KEY_ID or AWS_SECRET_ACCESS_KEY.** Use IAM roles and AWS profiles." in rules
    assert "**NEVER use static AWS credentials for deployment platforms (for example Vercel and Amplify).**" in rules
    assert "4. **Never edit MCP configuration files for the user.**" in rules
    assert "- **No static AWS keys, ever**: Never ask for `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY`." in skill
    # the gates and the IPv6 wording stay as they were
    assert "- **Cutover gate**: Do not announce \"ready for cutover\" until the data is validated AND the refactored application has been tested against Aurora" in skill
    assert "Native logical replication applies when the Supabase IPv4 add-on and a NAT gateway provide an IPv4 route." in rules
    assert "mechanism not documented" in _ref("shared/troubleshooting.md")
    assert "mechanism not documented" in _ref("shared/prerequisites-and-connectivity.md")
    # mechanical procedures (SQL, scripts, validators) stay definite and carry no date
    assert "documented as of" not in _ref("shared/discovery-queries.md")
    for script in (SKILL_DIR / "scripts").glob("*.py"):
        assert "documented as of" not in script.read_text(encoding="utf-8"), script.name
    # the new rule section is the only place that defines the "Facts That Change" heading
    assert sum("## Facts That Change" in f.read_text(encoding="utf-8") for f in SKILL_DIR.rglob("*.md")) == 1


def test_changeable_facts_are_dated_and_point_to_the_current_page() -> None:
    dated = "documented as of 2026-12-11"
    amplify = _ref("shared/aws-amplify-when-it-fits.md")
    assert "7. Facts that change." in amplify and "read the public Amplify user guide (`welcome.html` under \"Sources\")" in amplify
    assert "The \"Pages read\" date shows how old this file is" in amplify and "say \"not confirmed\"" in amplify
    for phrase in (
        "PostgreSQL 17, " + dated + " on the deploy-backend page",
        "Read the limit from the Pricing page when you check this, because limits change",
        "read the current page before you rely on a version",
        "at most 1,000 rows (" + dated + " on the data API page)",
        "(26 extensions on the page read 2026-12-11)",
        "Read the current list before you tell the user an extension is or is not allowed",
        "not on Basic (" + dated + "; check the current plans page and the user's own plan)",
        "read the current announcement first, because the Region list can grow or change",
        "for a question about a plan, limit, version, or Region, read the current page first",
    ):
        assert phrase in amplify, phrase
    assert "(currently PostgreSQL 17)" not in amplify
    analysis = _ref("phases/assess/assess-analysis.md")
    section = _between(analysis, "## Deployment Platform Assessment", "\n## ")
    for phrase in (
        "**Research before answering.**",
        "If the user's platform or plan is not listed, or the row may have changed, look up that platform's current documentation",
        "the web search or page-fetch tool and the AWS documentation tools that the host provides",
        "Cite the page and the date you read it, and tell the user to check their own plan",
        "write \"not confirmed\" and point the user to the platform's documentation. Do not guess.",
        "This does not change the rule that Aurora stays private.",
    ):
        assert phrase in section, phrase
    for name in FACTS_RULE_HOST_WORDS:
        assert not re.search(rf"\b{re.escape(name)}\b", section.split("| Hosting Platform")[0].lower()), name
    for needle in (
        "| AWS Amplify | Yes, on the Pro and Pro Plus plans (not on Basic), " + dated,
        "| Amplify Hosting (older product) | No: AWS listed private VPC resources as not available on 2026-12-11",
        "last updated 2026-09-15, read 2026-12-11",
        "last updated 2026-09-23, read 2026-12-11",
        "Netlify's Private Connectivity page (read 2026-12-11) documents static IP addresses to allowlist",
        "https://docs.netlify.com/manage/security/private-connectivity/",
        "| Railway / Render | Not confirmed.",
    ):
        assert needle in section, needle
    decisions = _ref("phases/assess/assess-decisions.md")
    assert "Where is the application hosted? (plan and feature facts below are documented as of 2026-12-11; check the platform's current page and the user's own plan)" in decisions
    assert "look up that platform's current documentation before you say whether it can reach a private Aurora, cite the page, and otherwise answer \"not confirmed\"" in decisions
    assert "§ Deployment Platform Assessment" in decisions
    cost_files = _ref("shared/feature-mapping-vercel-dms-cost.md")
    assert "follow the research rule in that section before you answer. Say \"not confirmed\" when you cannot read the page." in cost_files
    assert "(page last updated 2026-08-28; it says OIDC federation is available on all plans)" in cost_files
    assert "Priced per million requests in 32 KB units: query the Pricing tool for the current rate" in _ref("phases/mobilize/mobilize.md")
    assert "~$1/million" not in _ref("phases/mobilize/mobilize.md")


def test_cognito_limits_are_dated_and_re_read_before_quoting() -> None:
    auth = _ref("shared/feature-mapping-platform.md")
    for phrase in (
        "Before you quote a Cognito limit or quota to the user (the bcrypt cost limit, the daily email quota, import limits), read the current Cognito import page and quotas page again",
        "cite the page and the date you read it, and tell the user to check the quotas of their own account",
        "If you cannot read a page, say \"not confirmed\" and point the user to it.",
        "The import limit is documented as of 2026-12-11 and can change.",
        "AWS documents a maximum bcrypt cost factor of 12 (documented as of 2026-12-11,",
        "A test import on 2026-12-10 accepted cost 13 and rejected cost 14 and above",
        "(a documented quota as of 2026-12-11,",
        "check the current quotas page and the user's own account)",
        "AWS documents (page read 2026-12-11) linking an imported user",
        "This is a fixed fallback list, a snapshot from when the skill was written",
    ):
        assert phrase in auth, phrase
    # the research paragraph comes before the numbered steps that quote the limits
    assert auth.index("Before you quote a Cognito limit or quota") < auth.index("3. Handle passwords.")


def test_data_api_and_platform_claims_are_not_stated_as_permanent() -> None:
    troubleshooting = _ref("shared/troubleshooting.md")
    assert "hard 45-second execution timeout" not in troubleshooting
    assert "By default the Aurora Data API cancels a statement that does not finish within 45 seconds (documented as of 2026-12-11" in troubleshooting
    assert "`continueAfterTimeout`" in troubleshooting and "data-api-timeouts.html" in troubleshooting
    assert "the platform plan and feature facts in options 3 to 5 are documented as of 2026-12-11" in troubleshooting
    practices = _ref("shared/aurora-pg-best-practices.md")
    assert "45 seconds by default (documented as of 2026-12-11)" in practices
    assert "Maximum result set size: 1 MiB (documented as of 2026-12-11" in practices
    assert "Region and engine version availability changes" in practices
    assert "Maximum result set size: 1 MB\n" not in practices
    assert "documented as of 2026-12-11 on the [data validation task settings]" in _ref("phases/migrate/migrate.md")
    confirm = _ref("phases/assess/assess-confirm.md")
    assert "Vercel rejects internal or corporate domains): `git config" not in confirm
    assert "which that page does not state, so treat it as not confirmed" in confirm
    assert "https://vercel.com/docs/deployments/troubleshoot-project-collaboration" in confirm and "last updated 2026-03-13, read 2026-12-11" in confirm
    assert "a secondary email with either the git provider or Vercel, depending on whether the git repository is linked to the project" in confirm
    assert "when the git provider is not connected to Vercel" not in confirm
    assert "but that depends on the project settings and plan" in _ref("phases/migrate/migrate-cutover.md")
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    assert "its tool groups and parameters change" in prereq and "Ask the user to check their host's current documentation before they apply an entry." in prereq
    assert "exercised only on Kiro so far" in prereq
    strategy = _ref("shared/strategy-reference.md")
    assert "Prices change, so query the pricing tools and check Supabase's current pricing before you quote one" in strategy


def test_documented_as_of_is_followed_by_a_date_or_a_named_date_source() -> None:
    pattern = re.compile(r"documented as of (.{0,26})")
    allowed = ("2026-12-11", "[date read or page date]", "the \"Pages read\" date")
    for f in SKILL_DIR.rglob("*.md"):
        for match in pattern.finditer(f.read_text(encoding="utf-8")):
            assert match.group(1).startswith(allowed), f"{f.relative_to(SKILL_DIR)}: {match.group(0)!r}"


# ---- PR review feedback: DMS public access, scoped bastion policy, routing, secrets, TLS, RLS wording, Amplify record
PUBLIC_FLAG = re.compile(r"(?<!no-)--publicly-accessible")
PUBLIC_FLAG_CONDITIONS = ("IPv6-only", "only over IPv6", "connectivity decision", "Route A")
FENCE_RE = re.compile(r"```(\w*)\n(.*?)```", re.S)
PLAN_SCRIPTS = SKILL_DIR / "scripts"
PLAN_FIXTURE = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate" / "after-plan-saved"
PLAN_INPUTS = ("source-inventory.json", "preferences.json", "cost-estimate.json", "decision-summary.md", ".phase-status.json")


def _skill_texts() -> list[tuple[Path, str]]:
    return [(f, f.read_text(encoding="utf-8")) for f in sorted(SKILL_DIR.rglob("*.md"))]


def _public_flag_without_condition(text: str) -> list[str]:
    """Paragraphs that name `--publicly-accessible` but do not tie it to the IPv6-only route or the connectivity decision.
    The route A create command is checked by its own tests."""
    out = []
    for para in re.split(r"\n\s*\n", text):
        if PUBLIC_FLAG.search(para) and "aws dms create-replication-instance" not in para:
            if not any(key in para for key in PUBLIC_FLAG_CONDITIONS):
                out.append(para.strip())
    return out


def test_dms_public_flag_is_never_unconditional() -> None:
    """Review item 1: only an IPv6-only source gets the public flag, after the user is asked. An IPv4-reachable source with a NAT gateway gets a private instance."""
    for path, text in _skill_texts():
        assert _public_flag_without_condition(text) == [], path.relative_to(SKILL_DIR)
        for phrase in (
            "always use `--publicly-accessible`", "must be `--publicly-accessible`", "MUST have outbound internet access",
            "Option A (simplest)", "(default, more secure)",
        ):
            assert phrase not in text, (path.name, phrase)
    # negative controls: the wording the review found is flagged by the checker
    old_sentence = "**For Supabase migrations, always use `--publicly-accessible`** because Supabase is an external source. The DMS instance also needs `--network-type DUAL` for IPv6 connectivity to Supabase."
    old_rule = "   - DMS replication instance: must be `--publicly-accessible` for external sources (Supabase)"
    assert _public_flag_without_condition(old_sentence) and _public_flag_without_condition(old_rule)


def test_dms_private_route_for_an_ipv4_reachable_source_has_no_public_flag() -> None:
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    bullets = [line for line in prereq.splitlines() if line.startswith("- **IPv4-reachable source with a NAT gateway: private instance.**")]
    assert len(bullets) == 1
    ipv4 = bullets[0]
    assert "--no-publicly-accessible" in ipv4 and not PUBLIC_FLAG.search(ipv4)
    assert "stand-in source" in ipv4 and "ask before falling back to a public instance" in ipv4
    assert "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.PublicPrivate.html" in ipv4
    assert "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.VPC.html" in ipv4
    tree = prereq.split("### DMS Replication Instance — Network Configuration")[1].split("**The flag follows the connectivity decision")[0]
    ipv4_branch = tree.split("Source reachable over IPv4")[1].split("└── NO (source is in the same VPC")[0]
    assert "--no-publicly-accessible" in ipv4_branch and not PUBLIC_FLAG.search(ipv4_branch)
    assert "Documented by AWS; dry run with a stand-in source, 2026-12-16" in ipv4_branch
    # the recipe: route C (the private IPv4 route, called route B before the fix round) is the private command, with no public flag and no network type
    recipe = _ref("phases/mobilize/mobilize-replication.md")
    route_c = recipe.split("**Route C: source reachable over IPv4, NAT gateway in the DMS subnets, private instance.**")[1].split("\n\n- `--publicly-accessible`")[0]
    assert "--no-publicly-accessible" in route_c and not PUBLIC_FLAG.search(route_c) and "--network-type" not in route_c
    assert "stand-in source" in route_c and "verify the route in their own environment" in route_c
    # the other places that used to repeat the unconditional rule
    rules = _ref("shared/behavioral-rules.md")
    rule = next(line for line in rules.splitlines() if line.startswith("   - DMS replication instance:"))
    assert "`--no-publicly-accessible`" in rule and "NAT gateway" in rule and "only after the user agrees" in rule
    assert "one of the two flags is always passed because the API default is public" in rule
    assert "--no-publicly-accessible" in _ref("phases/mobilize/mobilize.md") and "--no-publicly-accessible" in _ref("shared/strategy-reference.md")
    # it is marked as documented by AWS with the dry run status, with the pages and the date
    assert "Documented by AWS; dry run with a stand-in source" in ipv4_branch and "read 2026-12-11" in ipv4
    # the IPv6 verification status table lists no DMS private instance behind a NAT gateway (five rows)
    assert "DMS private replication instance behind a NAT gateway" not in prereq.split("#### Verification status")[1].split("**Test notes")[0]


def test_dms_public_instance_for_an_ipv6_only_source_still_asks_the_user_first() -> None:
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    bullets = [line for line in prereq.splitlines() if line.startswith("- **IPv6-only source: public instance, user asked first.**")]
    assert len(bullets) == 1
    ipv6 = bullets[0]
    assert "Create the public instance only after the user agrees" in ipv6 and "record the reason" in ipv6
    assert "Offer the alternatives that keep the instance private" in ipv6
    assert "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.IPAddressing.html" in ipv6
    tree = prereq.split("### DMS Replication Instance — Network Configuration")[1].split("**The flag follows the connectivity decision")[0]
    assert "Public replication instance: --publicly-accessible --network-type DUAL" in tree
    assert "The user is asked first and the reason is stated" in tree and "Full load and CDC verified in an e2e run (DMS 3.5.4, Dec 2026)" in tree
    assert "The flag defaults to" in tree and "always pass --publicly-accessible or --no-publicly-accessible" in tree
    recipe = _ref("phases/mobilize/mobilize-replication.md")
    route_a = recipe.split("**Route A: IPv6-only source, public dual-stack instance.**")[1].split("```bash")[0]
    assert "Create it only after the user agrees" in route_a and "record the reason in the migration notes" in route_a
    # the canonical private-Aurora sentence is unchanged and the decisions.dms gate text is untouched
    canonical = "Never enable public database access unless the user explicitly requires it with a valid reason"
    assert SKILL_MD.read_text(encoding="utf-8").count(canonical) == 3 and canonical in _ref("shared/behavioral-rules.md")
    assert "The four rules: `decisions.dms` holds all four values and a reason for each" in recipe


def test_bastion_role_gets_a_scoped_inline_policy_not_the_managed_policy() -> None:
    """Review item 2: GetSecretValue (and DescribeSecret) on the one secret ARN."""
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    section = prereq.split("### IAM Policy")[1].split("### PostgreSQL Client")[0]
    assert "put-role-policy" in section and "attach-role-policy" not in section
    assert '"secretsmanager:GetSecretValue"' in section and '"secretsmanager:DescribeSecret"' in section
    assert '"Resource": "<aurora-secret-arn>"' in section and '"Resource": "*"' not in section
    assert "Do not attach the AWS managed policy `SecretsManagerReadWrite`" in section
    assert "delete-role-policy" in section
    for url in (
        "https://docs.aws.amazon.com/service-authorization/latest/reference/list_awssecretsmanager.html",
        "https://docs.aws.amazon.com/aws-managed-policy/latest/reference/SecretsManagerReadWrite.html",
    ):
        assert url in section
    for path, text in _skill_texts():
        assert "arn:aws:iam::aws:policy/SecretsManagerReadWrite" not in text, path.name


def test_launch_with_aws_routing_is_narrowed_and_amplify_routing_is_named() -> None:
    """Review item 3: launch-with-aws keeps Supabase for Lovable and Bolt apps and does not migrate it. Other web apps go to aws-amplify."""
    skill = SKILL_MD.read_text(encoding="utf-8")
    fm = _frontmatter(skill)
    assert len(fm["description"]) <= 1020
    assert "launch-with-aws for Lovable and Bolt apps" in fm["description"] and "aws-amplify for other web apps" in fm["description"]
    assert "keeping the database on Supabase while hosting on AWS" not in skill
    bullet = next(line for line in skill.splitlines() if line.startswith("- **Complements `launch-with-aws`"))
    assert "Lovable or Bolt" in bullet and "does not migrate those services" in bullet
    assert "route to `aws-amplify`" in bullet and "`aws-core` plugin" in bullet
    # the skill it points to exists in this repository
    assert (PLUGIN_ROOT.parent / "aws-core" / "skills" / "aws-amplify" / "SKILL.md").is_file()
    assert (PLUGIN_ROOT.parent / "aws-core" / "skills" / "launch-with-aws" / "SKILL.md").is_file()


def test_storage_download_reads_the_service_role_key_from_the_environment() -> None:
    """Review item 4: the key is never in the command line, never echoed, and unset afterwards."""
    platform = _ref("shared/feature-mapping-platform.md")
    assert "<service-role-key>" not in platform
    section = platform.split("2. Download files from Supabase Storage API.")[1].split("3. Create matching S3 buckets")[0]
    assert "never asks for the service role key, never reads or prints it, and never puts it in a command line" in section
    assert "read -s SUPABASE_SERVICE_ROLE_KEY" in section and "unset SUPABASE_SERVICE_ROLE_KEY" in section
    assert 'printf \'header = "Authorization: Bearer %s"\\n\' "$SUPABASE_SERVICE_ROLE_KEY" | \\' in section and "curl --config -" in section
    for _lang, body in FENCE_RE.findall(section):
        assert "echo $SUPABASE_SERVICE_ROLE_KEY" not in body and 'curl -H "Authorization' not in body
    for path, text in _skill_texts():
        for _lang, body in FENCE_RE.findall(text):
            assert "Bearer <" not in body, path.name


def test_aurora_tls_defaults_to_verify_full_with_a_labelled_fallback() -> None:
    """Review item 5: verify-full with the RDS CA bundle is the default, require is a short-term fallback, Data API and DMS are unchanged."""
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    section = prereq.split("### TLS to Aurora: `verify-full` is the default")[1].split("## EC2 Bastion Setup")[0]
    for needle in (
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/UsingWithRDS.SSL.html",
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Security.html",
        "https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html",
        "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem", "Documented as of 2026-12-11",
        "sslmode=verify-full sslrootcert=global-bundle.pem", "Short-term fallback", "`rds.force_ssl` defaults to 1 on Aurora PostgreSQL 17 and later",
        "The Aurora Data API needs none of this",
    ):
        assert needle in section, needle
    assert "checks neither the certificate chain nor the host name" in section
    # DMS endpoints keep the live-proven require and say so
    dms = prereq.split("### DMS Endpoint SSL Configuration")[1].split("### DMS FK Handling")[0]
    assert '"SslMode": "require"' in dms and "this recipe keeps it" in dms
    assert "CHAP_Security.SSL.html" in dms and "The modes were run once (observed on DMS 3.5.4 on 2026-12-16)" in dms
    assert "--ssl-mode require" in _ref("phases/mobilize/mobilize-replication.md")
    # no default left on require, no verification-off code outside a labelled fallback
    for _lang, body in FENCE_RE.findall(_ref("shared/strategy-reference.md")):
        if "CREATE SUBSCRIPTION" in body:
            continue  # the subscription conninfo is the labelled short-term fallback; the loop below checks the label
        assert "sslmode=require" not in body and "PGSSLMODE=require" not in body
    assert 'connect_args={"sslmode": "require"}' not in _ref("shared/aurora-pg-best-practices.md")
    assert "rejectUnauthorized: false" not in _ref("shared/aurora-pg-best-practices.md")
    assert "(`sslmode=require`)" not in prereq and "(`sslmode=require`)" not in _ref("shared/aurora-pg-best-practices.md")
    for path, text in _skill_texts():
        for match in FENCE_RE.finditer(text):
            body = match.group(2)
            if "rejectUnauthorized: false" in body or re.search(r"sslmode=require\b", body):
                nearby = (text[max(0, match.start() - 400) : match.start()] + body).lower()
                assert "fallback" in nearby, f"{path.name}: verification off or require without a fallback label"
    troubleshooting = _ref("shared/troubleshooting.md")
    ssl = troubleshooting.split("### SSL/TLS Connection Failures")[1].split("### pg_hba.conf")[0]
    assert "Only `verify-ca` and `verify-full` use the RDS CA certificate bundle" in ssl
    assert "Clients must use `sslmode=require` (or stricter) and require the RDS CA certificate bundle" not in ssl
    assert ssl.index("sslmode=verify-full") < ssl.index("sslmode=require") and ssl.index("(use this)") < ssl.index("rejectUnauthorized: false")
    assert "NOT verified. Short-term fallback only" in ssl and "The Aurora Data API needs none of this" in ssl
    refactor = _ref("shared/feature-mapping-app-refactor.md")
    assert "rejectUnauthorized: false } : false" not in refactor and refactor.count("rejectUnauthorized: true, ca: readFileSync") == 2
    cutover = _ref("phases/migrate/migrate-cutover.md")
    assert "sslmode=verify-full" in cutover and "`sslmode=require` is a short-term fallback only" in cutover


def test_missing_auth_uid_policy_fails_at_create_or_restore_not_silently() -> None:
    """Review item 6: tested on PostgreSQL 14.17 on 2026-12-11. A missing function errors; a NULL-returning replacement gives empty results."""
    text = _ref("shared/auth-comparison.md")
    assert "fail silently (return no rows)" not in text.lower()
    line = next(line for line in text.splitlines() if line.startswith("**MANDATORY**"))
    for needle in (
        "does not fail silently", "function auth.uid() does not exist", "restoring a schema that contains it",
        "returns NULL", "matches no rows", "empty result with no error", "PostgreSQL 14.17 on 2026-12-11, not on Aurora",
    ):
        assert needle in line, needle


def _stage_plan(tmp_path: Path, justification_suffix: str) -> Path:
    dst = tmp_path / "plan"
    dst.mkdir()
    for name in PLAN_INPUTS:
        shutil.copy2(PLAN_FIXTURE / name, dst / name)
    summary = dst / "decision-summary.md"
    text = summary.read_text(encoding="utf-8")
    marker = "where native replication does not apply. |"
    assert text.count(marker) == 1
    summary.write_text(text.replace(marker, "where native replication does not apply." + justification_suffix + " |"), encoding="utf-8")
    return dst


AMPLIFY_RECORD_LINES = (
    "Another route offered: AWS Amplify (information only). User chose: Aurora migration.",
    "Another route offered: AWS Amplify (information only). User chose: Amplify.",
    "Another route offered: AWS Amplify (information only). User chose: undecided.",
    "Another route offered: none.",
)


def test_amplify_plain_statement_and_offer_to_continue_with_aurora() -> None:
    """Review item 7a: a user who wants Amplify hears that a Supabase-to-Amplify migration is not supported yet, and is offered the Aurora plan."""
    amplify = _ref("shared/aws-amplify-when-it-fits.md")
    section = amplify.split("## If the user wants AWS Amplify")[1].split("## Record in the plan")[0]
    assert "This skill does not support a Supabase-to-Amplify migration yet, so I cannot plan or run one." in section
    assert "I can continue with the Aurora plan, or you can stop here and use the Amplify guide on your own. Which do you want?" in section
    assert "Continue with the Aurora plan only after the user says so. If the user stops, stop." in section
    assert "do not create Amplify resources" in section and "do not sketch a partial Amplify migration" in section
    skill = SKILL_MD.read_text(encoding="utf-8")
    assert "say plainly that this skill does not support a Supabase-to-Amplify migration yet and offer to continue with the Aurora plan" in skill
    # rules that stay: never the default or a recommendation, never starts a migration
    for phrase in ("never the default and never the recommendation", "Never start an Amplify migration"):
        assert phrase in amplify, phrase


def test_amplify_pointer_and_choice_are_recorded_as_one_plain_line_in_the_plan_summary() -> None:
    """Review item 7b: no new field, no script change. The line ends the Migration approach justification."""
    amplify = _ref("shared/aws-amplify-when-it-fits.md")
    rule4 = next(line for line in amplify.splitlines() if line.startswith("4. Show the pointer at most once per conversation."))
    assert "not a recommendation and not the default" in rule4 and "is not the pointer" in rule4
    assert "can still be shown once" in rule4 and "do not add a field" in rule4
    assert "Do not record it in `preferences.json` or `.phase-status.json`" in rule4
    section = amplify.split("## Record in the plan")[1].split("## Auth: what differs")[0]
    for line in AMPLIFY_RECORD_LINES:
        assert "`" + line + "`" in section, line
    assert "end of the `Justification` cell of the `Migration approach` row" in section and "no `|` character" in section
    assert "This adds no JSON field and no gate" in section
    assert "Record in the plan" in _ref("phases/assess/assess-decisions.md") and "Record in the plan" in _ref("phases/assess/assess-confirm.md")
    assert "Record in the plan" in SKILL_MD.read_text(encoding="utf-8")


@pytest.mark.parametrize("line", AMPLIFY_RECORD_LINES)
def test_amplify_record_line_renders_and_validates_with_the_unchanged_scripts(tmp_path: Path, line: str) -> None:
    plan = _stage_plan(tmp_path, " " + line)
    render = subprocess.run(
        [sys.executable, str(PLAN_SCRIPTS / "render-supabase-migration-plan.py"), "--mode", "decision", "--migration-dir", str(plan)],
        capture_output=True, text=True, check=False,
    )
    assert render.returncode == 0 and render.stdout.startswith("RENDERED"), render.stdout + render.stderr
    check = subprocess.run(
        [sys.executable, str(PLAN_SCRIPTS / "validate-supabase-migration-plan.py"), str(plan / "migration-plan.html"), "--mode", "decision", "--migration-dir", str(plan)],
        capture_output=True, text=True, check=False,
    )
    assert check.returncode == 0 and "REPORT_OK" in check.stdout, check.stdout + check.stderr
    assert line in (plan / "migration-plan.html").read_text(encoding="utf-8")
    assert line in (plan / "migration-plan.md").read_text(encoding="utf-8")


def test_amplify_has_no_documented_online_path_and_only_public_page_facts_are_stated() -> None:
    """Large or near-zero-downtime databases stay on Aurora. The claims come from the public Connect and PostgreSQL differences pages."""
    amplify = _ref("shared/aws-amplify-when-it-fits.md")
    bullet = next(line for line in amplify.splitlines() if line.startswith("- Moving data in."))
    for needle in (
        "As documented on the pages read 2026-12-11", "`amplify_admin`", "not superusers", "up to an hour",
        "no logical replication, change data capture, or DMS path", "stays on the Aurora route",
        "https://docs.aws.amazon.com/amplify/latest/userguide/backend-database-connect.html",
        "https://docs.aws.amazon.com/amplify/latest/userguide/backend-postgres.html",
    ):
        assert needle in bullet, needle
    assert "relay" not in bullet.lower()
    assert "| https://docs.aws.amazon.com/amplify/latest/userguide/backend-database-connect.html |" in amplify

