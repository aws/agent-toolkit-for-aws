"""Contract tests for the supabase-to-aws fix round.

Section 1 pins the call path of the plugin validator (validate-artifacts.py) so that it works from
the user's project directory. Section 2 pins the one rule for a table without a primary key. Section 3
pins the schema documents that go with the stricter stage gates (the gates themselves are tested in
test_supabase_stage_validator.py).
"""
from __future__ import annotations

import json
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
REFS = SKILL_DIR / "references"
FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-stage-reports"
PLUGIN_VALIDATOR = "<SKILL_BASE>/../../scripts/validate-artifacts.py"


def _ref(rel: str) -> str:
    return (REFS / rel).read_text(encoding="utf-8")


def _skill_text_files() -> list[Path]:
    files = [SKILL_DIR / "SKILL.md"]
    files += sorted(p for p in SKILL_DIR.rglob("*") if p.is_file() and p.suffix in (".md", ".py", ".json") and "__pycache__" not in p.parts)
    return sorted(set(files))


def _between(text: str, start: str, end: str) -> str:
    return text.split(start, 1)[1].split(end, 1)[0]


def _blocks(text: str) -> list[str]:
    return re.findall(r"```bash\n(.*?)\n```", text, re.S)


# ---------------------------------------------------------------------------- 1: validator call path
def test_no_skill_file_calls_the_validator_with_a_bare_scripts_path() -> None:
    bare = re.compile(r"python3\s+\"?scripts/validate-artifacts\.py")
    offenders = [str(p.relative_to(SKILL_DIR)) for p in _skill_text_files() if bare.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_every_mention_of_the_validator_uses_the_skill_base_form() -> None:
    needle = "validate-artifacts.py"
    prefix = "<SKILL_BASE>/../../scripts/"
    seen = 0
    for path in _skill_text_files():
        text = path.read_text(encoding="utf-8")
        start = 0
        while (index := text.find(needle, start)) != -1:
            seen += 1
            assert text[max(0, index - len(prefix)):index] == prefix, (str(path.relative_to(SKILL_DIR)), text[max(0, index - 60):index + 40])
            start = index + len(needle)
    assert seen >= 14, "the pin must see every call site"


def test_the_documented_validator_command_reports_a_rule_violation_from_the_project_directory(tmp_path: Path) -> None:
    section = _between(_ref("phases/mobilize/mobilize.md"), "### Record the DMS decisions", "### Mobilize Decision Summary Template")
    commands = [line for block in _blocks(section) for line in block.splitlines() if "validate-artifacts.py" in line]
    assert len(commands) == 1
    assert commands[0].startswith(f'python3 "{PLUGIN_VALIDATOR}"')
    run = tmp_path / "run"
    shutil.copytree(FIXTURES / "complete-run", run)
    prefs_path = run / "preferences.json"
    prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
    prefs["decisions"]["dms"]["schema_method"] = "B"
    prefs["decisions"]["dms"]["target_prep_mode"] = "DROP_AND_CREATE"
    prefs_path.write_text(json.dumps(prefs, indent=2) + "\n", encoding="utf-8")
    project = tmp_path / "project"
    project.mkdir()
    argv = shlex.split(commands[0].replace("<SKILL_BASE>", str(SKILL_DIR)).replace("<dir>", str(run)))
    assert argv[0] == "python3"
    result = subprocess.run([sys.executable, *argv[1:]], capture_output=True, text=True, cwd=project)
    output = result.stdout + result.stderr
    assert result.returncode != 0, output
    assert "RULE_VIOLATION" in output and "decisions.dms" in output, output


@pytest.mark.parametrize("rel", [
    "phases/mobilize/mobilize.md", "phases/migrate/migrate.md", "phases/modernize/modernize.md", "shared/stage-reports.md",
])
def test_the_optional_validator_step_says_what_to_do_when_the_file_does_not_exist(rel: str) -> None:
    text = _ref(rel)
    assert "When the plugin `scripts/` directory is present" not in text
    assert "when the plugin `scripts/` directory is present" not in text.lower()
    assert "does not exist" in text and "standalone `npx skills add` install" in text


@pytest.mark.parametrize("rel", ["phases/mobilize/mobilize.md", "phases/mobilize/mobilize-replication.md", "phases/migrate/migrate.md"])
def test_the_dms_gate_says_the_validator_may_not_exist_and_to_read_the_rules_by_hand(rel: str) -> None:
    text = _ref(rel)
    assert f"If `{PLUGIN_VALIDATOR}` does not exist" in text
    assert "by reading `preferences.json` yourself and say so in the stage report" in text
    assert "If `scripts/validate-artifacts.py` is not present" not in text


def test_skill_md_says_the_plugin_validator_is_checked_for_existence_not_assumed() -> None:
    head = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")[:2600]
    assert f"`{PLUGIN_VALIDATOR}`" in head
    assert "check that the file exists before you run it" in head


@pytest.mark.parametrize("rel", ["phases/mobilize/mobilize.md", "phases/mobilize/mobilize-replication.md", "shared/behavioral-rules.md"])
def test_only_a_decisions_dms_rule_violation_gates_the_first_dms_command(rel: str) -> None:
    text = _ref(rel)
    assert "names `decisions.dms`" in text
    assert "expected" in text and "not written yet" in text


# ---------------------------------------------------------------------------- 2: table without a primary key
_DMS_FILES = {
    "SKILL.md": SKILL_DIR / "SKILL.md",
    "assess-confirm.md": REFS / "phases/assess/assess-confirm.md",
    "mobilize-replication.md": REFS / "phases/mobilize/mobilize-replication.md",
    "migrate.md": REFS / "phases/migrate/migrate.md",
    "strategy-reference.md": REFS / "shared/strategy-reference.md",
}
_SENDS_TO_DMS = re.compile(
    r"use DMS|DMS for that table|DMS for tables where native replication (?:doesn't work|fails)|best for tables without primary keys",
    re.I,
)


def _sentences(text: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+|\n+", text) if s.strip()]


def _lines_with(text: str, needle: str) -> list[str]:
    return [line for line in text.splitlines() if needle in line]


def _states_the_rule(paragraph: str) -> bool:
    low = paragraph.lower()
    return "offline" in low and ("`replica identity full`" in low or "add a primary key" in low)


@pytest.mark.parametrize("name", sorted(_DMS_FILES))
def test_no_sentence_sends_a_table_without_a_primary_key_to_dms(name: str) -> None:
    text = _DMS_FILES[name].read_text(encoding="utf-8")
    offenders = [s for s in _sentences(text) if re.search(r"primary key|\bPKs?\b", s, re.I) and _SENDS_TO_DMS.search(s)]
    assert offenders == []


def test_strategy_reference_sends_no_table_without_a_primary_key_to_dms() -> None:
    text = _DMS_FILES["strategy-reference.md"].read_text(encoding="utf-8")
    assert "DMS for tables where native replication fails (missing PK" not in text
    assert "**Fallback**: Use DMS for those specific tables" not in text
    rule = _between(text, "### When Native Replication Won't Work", "## Flow Summary: AWS DMS with CDC")
    assert "**Fallback**: for a table without a primary key, add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover" in rule
    line = next(line for line in text.splitlines() if line.startswith("- **DMS instead of native replication**"))
    assert _states_the_rule(line)
    assert "`SELECT rolsuper FROM pg_roles WHERE rolname = current_user;`" in text.split("### Steps", 1)[1].split("### When Native", 1)[0]
def test_skill_md_philosophy_bullet_states_the_no_primary_key_rule() -> None:
    bullet = _lines_with((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8"), "**Three migration paths")
    assert len(bullet) == 1 and _states_the_rule(bullet[0])


def test_assess_confirm_rule_of_thumb_states_the_no_primary_key_rule() -> None:
    line = _lines_with(_DMS_FILES["assess-confirm.md"].read_text(encoding="utf-8"), "**Rule of thumb for online migration**")
    assert len(line) == 1 and _states_the_rule(line[0])


def test_mobilize_replication_dms_intro_states_the_no_primary_key_rule_with_the_documentation() -> None:
    text = _DMS_FILES["mobilize-replication.md"].read_text(encoding="utf-8")
    intro = _between(text, "## AWS DMS Setup (Fallback Path)", "This section holds the only DMS create commands")
    assert _states_the_rule(intro)
    assert "ignores UPDATE and DELETE" in intro
    assert "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Source.PostgreSQL.html" in intro


def test_mobilize_replication_plugin_table_does_not_suggest_a_silent_loss_route() -> None:
    text = _DMS_FILES["mobilize-replication.md"].read_text(encoding="utf-8")
    row = [line for line in text.splitlines() if line.startswith("| `test_decoding` |")]
    assert len(row) == 1
    assert "useful for tables without PKs" not in row[0]
    assert "Captures entire row for UPDATE/DELETE" not in row[0]
    assert _states_the_rule(row[0])


def test_migrate_path_3_intro_states_the_no_primary_key_rule() -> None:
    text = _DMS_FILES["migrate.md"].read_text(encoding="utf-8")
    heading = "## Path 3: Online Migration"
    intro = text.split(heading, 1)[1].split("> **Before you run any command**", 1)[0]
    assert "Best for tables without primary keys" not in intro
    assert _states_the_rule(intro)


def test_migrate_path_2_intro_names_replica_identity_for_a_table_without_a_primary_key() -> None:
    text = _DMS_FILES["migrate.md"].read_text(encoding="utf-8")
    intro = text.split("## Path 2: Online Migration", 1)[1].split("### Step 1", 1)[0]
    assert "`REPLICA IDENTITY FULL`" in intro and "offline" in intro


def test_the_pilot_list_does_not_call_dms_the_fallback_for_a_table_without_a_primary_key() -> None:
    text = _DMS_FILES["mobilize-replication.md"].read_text(encoding="utf-8")
    assert "to test the offline/DMS fallback path" not in text


def test_troubleshooting_and_intake_catalog_agree_with_the_rule() -> None:
    trouble = _lines_with(_ref("shared/troubleshooting.md"), "`No primary key`")
    assert len(trouble) == 1 and "ignores UPDATE and DELETE" in trouble[0] and _states_the_rule(trouble[0])
    row = [line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| Tables without primary keys |")]
    assert len(row) == 1 and _states_the_rule(row[0])
    assert "hybrid or DMS" not in row[0]


# ---------------------------------------------------------------------------- 3: schema documents
def test_schema_docs_show_reason_on_schema_applied_and_on_table_rows() -> None:
    mobilize = _ref("shared/schema-mobilize-results.md")
    applied = mobilize.split('"applied": {', 1)[1].split("},", 1)[0]
    assert '"reason"' in applied
    migrate = _ref("shared/schema-migrate-results.md")
    first_table = migrate.split('"tables": [', 1)[1].split("    },", 1)[0]
    assert '"reason"' in first_table


def test_schema_mobilize_results_names_the_decisions_dms_object_not_a_field_count() -> None:
    text = _ref("shared/schema-mobilize-results.md")
    assert "five decisions.dms fields" not in text
    assert "the decisions.dms object from preferences.json" in text


def test_schema_docs_state_what_the_stricter_gates_need() -> None:
    mobilize = _ref("shared/schema-mobilize-results.md")
    assert "a target database resource" in mobilize and "`schema.applied` is `verified`" in mobilize
    migrate = _ref("shared/schema-migrate-results.md")
    assert "every table row is `verified`" in migrate and "`application.refactor`" in migrate
# ---------------------------------------------------------------------------- 4: application database role and OIDC trust
ROLE_QUESTION = (
    "Will you provide a database role for this app (not the administrator user), "
    "or should I create a least-privilege role with its own secret?"
)
VERCEL_DOC = "shared/feature-mapping-vercel-dms-cost.md"
ROLE_SECTION_HEADING = "### Application database role"
FALLBACK = re.compile(
    r"fall(?:s|ing)? back (?:to|on) .{0,30}(?:postgres\W{0,3}(?:user|admin\w*|role|secret|credentials?)|(?:administrator|admin|managed) (?:user|secret|credentials?))",
    re.I,
)
NEGATED = re.compile(r"\bnever\b", re.I)
def _role_section() -> str:
    return _between(_ref("phases/mobilize/mobilize-target.md"), ROLE_SECTION_HEADING, "\n### ")
def _json_blocks(text: str) -> list[str]:
    return re.findall(r"```json\n(.*?)\n```", text, re.S)
def _trust_policies(text: str) -> list[dict]:
    section = _between(text, "#### Vercel OIDC + AWS Setup", "\n#### ")
    return [json.loads(b) for b in _json_blocks(section) if "AssumeRoleWithWebIdentity" in b]
def test_data_api_guide_does_not_allow_the_administrator_secret() -> None:
    guide = _ref("shared/data-api-app-guide.md")
    assert "the RDS-managed secret works" not in guide
    row = next(line for line in guide.splitlines() if line.startswith("| `AURORA_SECRET_ARN`"))
    for needle in ("application database role", "not the RDS-managed administrator secret", "row-level security policies do not apply"):
        assert needle in row, needle
    section = _between(guide, "### Application Role and Secret", "\n### ")
    assert "never as the `postgres` administrator user" in section
    assert "Mobilize Decision 12" in section and "mobilize-target.md" in section
    assert "administrator secret ARN is not in any policy of the app" in section
def test_other_files_do_not_hand_the_administrator_secret_to_the_app() -> None:
    vercel = _ref(VERCEL_DOC)
    row = next(line for line in vercel.splitlines() if line.startswith("| `AURORA_SECRET_ARN`"))
    assert "application role secret" in row and "never the RDS-managed administrator secret" in row
    assert "containing Aurora credentials" not in vercel
    auth = _ref("shared/auth-comparison.md")
    section = _between(auth, "### `service_role` key", "\n### ")
    assert "Application database role" in section and "NOBYPASSRLS" in section
    assert "never the application's secret" in section
    refactor = next(line for line in _ref("shared/feature-mapping-app-refactor.md").splitlines() if line.startswith("| — | `AURORA_SECRET_ARN`"))
    assert "application role secret" in refactor
    target = _ref("phases/mobilize/mobilize-target.md")
    assert "for the migration and for administration only" in _between(target, "**Administrator password.**", "**Describe before retry.**")
def test_each_oidc_trust_policy_names_one_environment() -> None:
    text = _ref(VERCEL_DOC)
    assert "environment:*" not in text
    policies = _trust_policies(text)
    assert len(policies) == 2
    subs = []
    for policy in policies:
        condition = policy["Statement"][0]["Condition"]
        assert "StringLike" not in condition
        subs.extend(v for k, v in condition["StringEquals"].items() if k.endswith(":sub"))
    assert len(subs) == 2 and not any("*" in s for s in subs)
    assert sorted(s.rsplit(":environment:", 1)[1] for s in subs) == ["preview", "production"]
    assert "environment:production" in text
def test_preview_role_is_separate_and_pointed_at_a_test_cluster() -> None:
    text = _ref(VERCEL_DOC)
    section = _between(text, "**Step 4: Create the roles with trust policies:**", "**Step 5:")
    production, preview = _trust_policies(text)
    assert production["Statement"][0]["Condition"]["StringEquals"]["oidc.vercel.com/<TEAM_SLUG>:sub"].endswith(":environment:production")
    assert preview["Statement"][0]["Condition"]["StringEquals"]["oidc.vercel.com/<TEAM_SLUG>:sub"].endswith(":environment:preview")
    for needle in ("vercel-<test-cluster-id>-data-api-preview", "a test cluster", "When no test cluster exists", "Ask the user",
                   "`environment:preview` is never added to the production role", "Keep one role per environment"):
        assert needle in section, needle
    step6 = _between(text, "**Step 6: Set Vercel environment variables (no secrets):**", "**Verify the Preview variables")
    assert "different role ARNs and different `AURORA_*` values" in step6
    assert "Preview: the preview role ARN" in step6
    guide = _ref("shared/data-api-app-guide.md")
    assert "Production and preview use different role ARNs" in guide and "per Vercel environment" in guide
def test_mobilize_asks_the_role_question_and_records_the_answer() -> None:
    for rel in ("phases/mobilize/mobilize.md", "shared/intake-catalog.md"):
        assert ROLE_QUESTION in _ref(rel), rel
    mobilize = _ref("phases/mobilize/mobilize.md")
    assert "| Decision 12 |" in mobilize
    decision = _between(mobilize, "### Decision 12: Application Database Role", "\n### ")
    for needle in ("least-privilege", "NOBYPASSRLS", "user_provided", "skill_created", "ARN of its secret only", "never the password"):
        assert needle in decision, needle
    catalog = _ref("shared/intake-catalog.md")
    assert "decisions.app_role" in catalog and "user_provided|skill_created" in catalog
    row = next(line for line in catalog.splitlines() if line.startswith("| Q26 |"))
    assert "Deferred" in row and "administrator secret is never the default" in row
    assert "Q13 and Q19 to Q26" in catalog and "Q13 and Q19 to Q26" in _ref("phases/assess/assess-clarify.md")
def test_role_answer_is_part_of_the_published_preferences_contract(tmp_path: Path) -> None:
    def run(variant: dict) -> list[dict]:
        run_dir = tmp_path / f"run-{len(list(tmp_path.iterdir()))}"
        shutil.copytree(FIXTURES / "complete-run", run_dir)
        path = run_dir / "preferences.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        data["decisions"]["app_role"] = variant
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        out = subprocess.run(
            [sys.executable, str(PLUGIN_ROOT / "scripts" / "validate-artifacts.py"), "--run-dir", str(run_dir), "--skill", "supabase-to-aws", "--json"],
            capture_output=True, text=True, cwd=str(PLUGIN_ROOT),
        )
        return [e for e in json.loads(out.stdout)["errors"] if e["artifact"].endswith("preferences.json")]
    assert run({"source": "user_provided", "secret_arn": "arn:aws:secretsmanager:us-east-1:<account-id>:secret:example-AbCdEf"}) == []
    assert run({"source": "skill_created", "secret_arn": None}) == []
    assert [e["code"] for e in run({"source": "administrator", "secret_arn": None})] == ["ENUM_VIOLATION"]
def test_role_recipe_is_least_privilege_and_keeps_the_password_out_of_arguments() -> None:
    section = _role_section()
    for needle in ("LOGIN", "NOSUPERUSER", "NOCREATEDB", "NOCREATEROLE", "NOBYPASSRLS", "GRANT USAGE ON SCHEMA",
                   "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA", "GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA",
                   "get-random-password", "--exclude-punctuation", "file://$WORK_DIR/secret-string", "file://$WORK_DIR/create-role-statement",
                   "Key=Project,Value=<project-tag>", "umask 077", "not the owner of any table", "one statement per call"):
        assert needle in section, needle
    assert "--secret-string \"{" not in section and "get-secret-value" not in section
    for rel in ("phases/mobilize/mobilize-target.md", "shared/data-api-app-guide.md", "phases/mobilize/mobilize.md"):
        for banned in ("GRANT ALL", "ALL PRIVILEGES"):
            assert banned not in _ref(rel).upper(), (rel, banned)
    assert "docs/current/ddl-rowsecurity.html" in section and "docs/current/sql-createrole.html" in section
def test_role_verification_recipe_checks_identity_rls_and_a_write_round_trip() -> None:
    section = _role_section()
    for needle in ("SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user", "pg_policies",
                   "must differ", "begin-transaction", "rollback-transaction", "--transaction-id", "roll the transaction back",
                   "kind `other`", "`not checked`", "owned_tables", "must satisfy the policy", "`SET LOCAL`"):
        assert needle in section, needle
    assert section.index("Verify the role") < section.index("**Record it.**")
def test_role_recipe_records_resources_and_delete_commands_in_the_consent_text() -> None:
    section = _role_section()
    for needle in ("DROP OWNED BY <app>_app", "DROP ROLE <app>_app", "aws secretsmanager delete-secret --secret-id <app>/<app>_app",
                   "\"type\": \"db-role\"", "decisions.app_role", "Shall I go ahead?"):
        assert needle in section, needle
    target = _ref("phases/mobilize/mobilize-target.md")
    consent = _between(target, "**Consent before any create call.**", "**Subnet group.**")
    assert "DROP OWNED BY <app>_app, then DROP ROLE <app>_app" in consent and "delete-secret --secret-id <app>/<app>_app" in consent
    assert "application database role" in _ref("shared/schema-mobilize-results.md") and "`db-role`" in _ref("shared/schema-mobilize-results.md")
    assert "Application database role" in _ref("shared/stage-reports.md")
@pytest.mark.parametrize("rel", ["phases/mobilize/mobilize-target.md", "shared/data-api-app-guide.md"])
def test_permission_problems_name_the_missing_permission_and_never_fall_back_to_postgres(rel: str) -> None:
    text = _ref(rel)
    paragraph = next(line for line in text.splitlines() if line.startswith("**Permission problems.**"))
    for needle in ("name the action that failed and the permission that is missing", "tell the user in one line", "smallest scoped grant",
                   "Announce each `GRANT`", "baseline", "Never fall back to the `postgres` user", "`BYPASSRLS`, a role membership"):
        assert needle in paragraph, needle
def test_no_sentence_tells_the_agent_to_fall_back_to_the_postgres_user() -> None:
    offenders = []
    for path in _skill_text_files():
        if path.suffix != ".md":
            continue
        for sentence in re.split(r"(?<=[.!?])\s+", path.read_text(encoding="utf-8")):
            if FALLBACK.search(sentence) and not NEGATED.search(sentence):
                offenders.append((str(path.relative_to(SKILL_DIR)), sentence[:120]))
    assert offenders == []
    assert "Never fall back to the `postgres` user" in _ref("phases/mobilize/mobilize-target.md")
# ---------------------------------------------------------------------------- 5: neutral route facts, consent, relay, route A items, express gateway
PREREQ = "shared/prerequisites-and-connectivity.md"
RANKING_WORDS = re.compile(r"\b(?:preferred|recommended|default|cheapest|fastest|best|ranked|weighted|simplest)\b", re.I)
PUBLIC_ON_FLAG = re.compile(r"(?<!no-)--publicly-accessible")
FENCED_ANY = re.compile(r"```bash\n(.*?)```", re.S)
CONSENT_SENTENCE = "only after the user has answered yes to the consent text above"
CANONICAL = "Never enable public database access unless the user explicitly requires it with a valid reason"
ROUTE_LABELS = ("Route A", "Route B2", "Route C")
FACTS_ROWS = (
    "Route A: public dual-stack DMS instance",
    "Route B2: private DMS instance plus an EC2 relay",
    "Route C: Supabase IPv4 add-on, NAT gateway, private DMS instance",
    "Native logical replication, direct, private Aurora",
    "Native logical replication, direct, publicly accessible Aurora",
    "Native logical replication via a relay",
    "Offline dump and restore",
)
TESTED_CELLS = {
    "Route A": "Full load and CDC verified in an e2e run (DMS 3.5.4, Dec 2026)",
    "Route B2": "Tested: full load, CDC insert/update/delete with md5 equal, 36 minutes idle (DMS 3.5.4, 2026-12-15)",
    "Route C": "Reported to work by a user [reported]. Route C is the architecture to verify in your own environment",
    "Native logical replication, direct, private Aurora": "timed out on 17.6 and 17.9 (observed, 2026-10 and 2026-12)",
    "Native logical replication, direct, publicly accessible Aurora": "worked, 17.9, 2026-12-16 (observed); the setting can be changed after creation on a VPC cluster (documented in ModifyDBInstance; observed on/off in about 1 minute)",
    "Native logical replication via a relay": "worked (17.9, 2026-12-15)",
    "Offline dump and restore": "documented; no run of this route is recorded in this table",
}
def _facts_section() -> str:
    return _between(_ref(PREREQ), "## Connectivity Routes: Facts", "### Consent before a public setting")
def _relay_block() -> str:
    return _between(_ref(PREREQ), "### Route B2 relay: when to use it", "## DMS Connectivity Prerequisites")
def _facts_table_rows() -> list[list[str]]:
    lines = [line for line in _facts_section().splitlines() if line.startswith("|")]
    return [[cell.strip() for cell in line.strip().strip("|").split(" | ")] for line in lines]
def _ranking_hits(text: str) -> list[str]:
    return sorted({match.group(0).lower() for match in RANKING_WORDS.finditer(text)})
def _md_files() -> list[Path]:
    return sorted(p for p in SKILL_DIR.rglob("*.md"))
def test_the_facts_table_has_one_row_per_route_and_the_columns_the_user_decided() -> None:
    rows = _facts_table_rows()
    header = rows[0]
    assert header == ["Route", "How it reaches the source", "Cost facts", "Speed facts", "Security facts", "Feature support", "Tested"]
    body = rows[2:]
    assert len(body) == len(FACTS_ROWS)
    for row, label in zip(body, FACTS_ROWS):
        assert len(row) == len(header), row[0]
        assert row[0].startswith(label), (row[0], label)
        assert any(tag in " ".join(row) for tag in ("[documented", "[observed", "(observed", "documented;")), row[0]
    assert "The factors are equal; you decide." in _facts_section()
def test_the_tested_column_carries_the_exact_wording_for_each_route() -> None:
    body = _facts_table_rows()[2:]
    for row in body:
        key = next(k for k in TESTED_CELLS if row[0].startswith(k))
        assert TESTED_CELLS[key] in row[6], (row[0], row[6])
    route_c = next(row for row in body if row[0].startswith("Route C"))
    assert "tested" not in route_c[6].lower() and "not proved" not in route_c[6] and "not tested" not in route_c[6]
def test_the_facts_section_and_the_relay_block_use_no_ranking_word() -> None:
    assert _ranking_hits(_facts_section()) == []
    assert _ranking_hits(_relay_block()) == []
    assert _ranking_hits("Route A is the preferred, cheapest and fastest option and the default.") == ["cheapest", "default", "fastest", "preferred"]
def test_ranking_phrases_for_connectivity_routes_are_gone_from_the_skill() -> None:
    for path in _md_files():
        text = path.read_text(encoding="utf-8")
        for phrase in ("(Preferred for Supabase)", "DMS dual-stack mode is the preferred connectivity method", "(cheapest, about $0.01)",
                       "(the simplest online option)", "(preferred, free)", "DMS dual-stack (the preferred option)", "✓ FREE", "(DMS dual-stack mode preferred;",
                       "IPv4 add-on NOT required if VPC supports IPv6", "Only use IPv4 add-on if already enabled"):
            assert phrase not in text, (path.name, phrase)
    prereq = _ref(PREREQ)
    assert "### IPv6 and Dual-Stack Connectivity\n" in prereq
    assert "The tree shows which routes the source allows. It does not choose between them." in prereq
    for rel in ("shared/troubleshooting.md", "shared/report-template.md"):
        assert "IPv6 and Dual-Stack Connectivity" in _ref(rel) and "Dual-Stack Connectivity (Preferred" not in _ref(rel)
    assert "None: the user chooses" in next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| Q22 |"))
    for rel in ("shared/strategy-reference.md", "phases/mobilize/mobilize.md"):
        assert "publicly-accessible, dual-stack) |" not in _ref(rel), rel
        assert "Connectivity Routes: Facts" in _ref(rel), rel
def test_route_a_text_has_no_account_story_and_no_probe_or_rehearsal_claim() -> None:
    banned = (r"31[- ]hours?", r"\b941 ?s\b", r"subscription[^.\n]{0,40}disabled", r"Block Public Access[^.\n]{0,160}\bincident", r"\bincident\b[^.\n]{0,160}Block Public Access",
              r"failed task[^.\n]{0,80}route A", r"route A[^.\n]{0,80}failed task", r"set by an AWS")
    for path in _md_files() + [p for p in (SKILL_DIR / "scripts").glob("*.py")]:
        text = path.read_text(encoding="utf-8")
        for pattern in banned:
            assert not re.search(pattern, text, re.I), (path.name, pattern)
        for line in text.splitlines():
            if re.search(r"\broute A\b", line, re.I) and not line.startswith("|"):
                assert not re.search(r"\b(?:probe|rehearsal)\b", line, re.I), (path.name, line[:120])
    row = next(r for r in _facts_table_rows()[2:] if r[0].startswith("Route A"))
    assert not re.search(r"probe|rehearsal|interrupt|31|incident", " ".join(row), re.I)
def test_every_command_that_enables_public_access_is_preceded_by_the_consent_sentence() -> None:
    checked = 0
    for path in _md_files():
        lines = path.read_text(encoding="utf-8").splitlines()
        text = "\n".join(lines)
        for match in FENCED_ANY.finditer(text):
            body = match.group(1)
            if not (PUBLIC_ON_FLAG.search(body) or re.search(r"PubliclyAccessible=true", body)):
                continue
            first_line = text[: match.start()].count("\n")
            window = "\n".join(lines[max(0, first_line - 12) : first_line])
            assert CONSENT_SENTENCE in window, (path.name, first_line)
            checked += 1
    assert checked >= 2, "the route A command and the native direct command are both gated"
    ungated = "Create it now.\n\n```bash\naws dms create-replication-instance --publicly-accessible\n```\n"
    assert CONSENT_SENTENCE not in ungated and PUBLIC_ON_FLAG.search(ungated)
def test_consent_texts_exist_and_the_canonical_private_sentence_is_unchanged() -> None:
    prereq = _ref(PREREQ)
    consent = _between(prereq, "### Consent before a public setting", "### Route A depends on an internet gateway")
    for needle in ("$0.0372 per hour", "aws dms delete-replication-instance", "no inbound rule", "Other routes:", "yes or no",
                   "PubliclyAccessible=true", "valid reason", "--no-publicly-accessible --apply-immediately", "decisions.network_consent",
                   "target.public_access_exception", "describe-vpc-block-public-access-options", "describe-vpc-block-public-access-exclusions"):
        assert needle in consent, needle
    counts = {"shared/behavioral-rules.md": 1, "phases/assess/assess-analysis.md": 1, "phases/assess/assess-decisions.md": 1,
              "shared/report-template.md": 1, PREREQ: 1}
    for rel, count in counts.items():
        assert _ref(rel).count(CANONICAL) == count, rel
    assert (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").count(CANONICAL) == 3
    assert "Never enable public database access unless the user explicitly requires it with a valid reason." in _ref("shared/behavioral-rules.md")
    mobilize = _ref("phases/mobilize/mobilize-replication.md")
    route_a = _between(mobilize, "**Route A: IPv6-only source, public dual-stack instance.**", "```bash")
    assert CONSENT_SENTENCE in route_a and "VPC Block Public Access" in route_a and "decisions.network_consent" in route_a
def test_the_relay_block_states_when_to_use_it_with_pros_and_cons_and_is_never_a_default() -> None:
    block = _relay_block()
    for needle in ("verify-full", "verify-ca", "patch", "private DNS", "never offered first", "never chosen for the user", "Pros:", "Cons:",
                   "$18.31 more per month than Route A", "13 resources", "inferred and AWS does not state it", "Not tested:"):
        assert needle in block, needle
    for path in _md_files():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"Route B2[^.\n]{0,100}\b(?:default|preferred|recommended)\b", text, re.I), path.name
    tree = _between(_ref(PREREQ), "### DMS Replication Instance — Network Configuration", "**The flag follows the connectivity decision")
    assert "Route B2: private replication instance plus a relay host" in tree
def test_the_relay_recipe_is_a_registered_file_with_the_tested_hardening() -> None:
    recipe = _ref("shared/route-b2-relay-recipe.md")
    for needle in ("--no-associate-public-ip-address", "HttpTokens=required", "no instance profile", "no key pair", "revoke-security-group-egress",
                   "--security-group-rule-ids", "--ipv6-address-count 1", "ssl reply", "Restart=always", "verify-ca", "decisions.network_consent",
                   "same as the subnets in the replication subnet group", "secretsManagerEndpointOverride", "13 resources"):
        assert needle in recipe, needle
    assert "aws dms create-replication-instance" not in recipe
    assert not re.search(r"(?i)\b(?:password|secret_key|aws_access_key)\b\s*[=:]", recipe)
    assert "<source-host>" in recipe
    assert "route-b2-relay-recipe.md" in (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert "`route-b2-relay-recipe.md`" in _ref("shared/README.md")
    mobilize = _ref("phases/mobilize/mobilize-replication.md")
    assert "references/shared/route-b2-relay-recipe.md" in mobilize
    assert len(mobilize.splitlines()) < 760, "Step 3b points to the recipe file and does not copy it"
def test_route_labels_are_one_per_route_across_the_four_files() -> None:
    files = (PREREQ, "phases/mobilize/mobilize-replication.md", "phases/mobilize/mobilize.md", "shared/strategy-reference.md")
    joined = "\n".join(_ref(rel) for rel in files)
    for label in ROUTE_LABELS:
        assert label in joined, label
    for path in _md_files():
        text = path.read_text(encoding="utf-8")
        assert not re.search(r"\b[Rr]oute B\b(?!2)", text), path.name
        assert not re.search(r"\b[Rr]oute (?:A2|B1)\b", text), path.name
def test_troubleshooting_has_the_secret_read_entry_the_resume_paragraph_and_the_two_topology_facts() -> None:
    text = _ref("shared/troubleshooting.md")
    entry = _between(text, "### DMS task failed with `Unable to find Secrets Manager secret` after a long CDC run", "### DMS Endpoint Connection Failures")
    for needle in ("Symptom", "Check in this order", "]E:", "GetSecretValue", "CloudTrail", "describe-vpc-block-public-access-options",
                   "describe-vpc-block-public-access-exclusions", "describe-connections", "test-connection", "What the message can mean", "inferred",
                   "docs.aws.amazon.com/vpc/latest/userguide/security-vpc-bpa-basics.html"):
        assert needle in entry, needle
    assert "ModifyVpcBlockPublicAccessOptions" not in entry and "block-ingress" in entry
    for story in ("curlCode", "SSL SYSCALL", "Observed on DMS 3.5.4 on 2026-12-16", "one retry in resume mode"):
        assert story not in entry, story
    assert "in one run the failure was visible" not in _ref("phases/migrate/migrate.md")
    step1 = next(line for line in _between(text, "### DMS Endpoint Connection Failures", "### DMS table error").splitlines() if line.startswith("1. "))
    for needle in ("internet gateway", "NAT gateway", "egress-only", "Secrets Manager interface endpoint", "Block Public Access"):
        assert needle in step1, needle
    assert "(NAT gateway) since source databases" not in text
    resume = _between(text, "### Resume after an interruption", "## Aurora Data API Errors")
    for needle in ("resume-processing", "wal_status", "`reserved` or `extended`", "`lost`", "max_slot_wal_keep_size", "-1", "The user approved the start",
                   "last stop position", "pg_drop_replication_slot", "docs.aws.amazon.com/dms/latest/APIReference/API_StartReplicationTask.html"):
        assert needle in resume, needle
def test_migrate_monitor_step_sets_a_failure_signal_before_the_task_starts() -> None:
    step = _between(_ref("phases/migrate/migrate.md"), "### Step 3: Monitor DMS Task Progress", "### Step 4: Monitor DMS Validation")
    for needle in ("failure signal before you start the task", "event subscription", "DMS-EVENT-0078", "CDCLatencySource", "ask the user before you create",
                   "delete-event-subscription", "describe-events", "wal_status", "pg_replication_slots"):
        assert needle in step, needle
def test_endpoint_failures_and_public_instance_note_point_to_the_internet_gateway_dependence() -> None:
    prereq = _ref(PREREQ)
    section = _between(prereq, "### Route A depends on an internet gateway", "### Route B2 relay: when to use it")
    for needle in ("block-ingress", "block-bidirectional", "does not state that Route A works or fails", "describe-vpc-block-public-access", "security-vpc-bpa-basics.html"):
        assert needle in section or needle in prereq, needle
    assert "Mobilize reads both settings" in section
def test_the_express_gateway_option_is_opt_in_and_uses_the_verified_field_names_and_wording() -> None:
    text = _ref("phases/mobilize/mobilize-target.md")
    section = _between(text, "### Express configuration with the internet access gateway", "### Check extensions on the cluster")
    for needle in ("InternetAccessGatewayEnabled", "VPCNetworkingEnabled", "cause not identified", "observed on DMS 3.6.1 on 2026-12-16", "explicit, opt-in choice",
                   "never a workaround", "IAM database authentication only", "default subnet group", "Please answer yes or no", "InvalidParameterCombination"):
        assert needle in section, needle
    assert "InternetGatewayEnabled" not in section
    paragraph = next(p for p in section.split("\n\n") if p.startswith("DMS as the writer to a gateway cluster."))
    for banned in ("limitation", "not supported", "TLS 1.2", "psql 14"):
        assert banned not in paragraph, banned
    assert "private traditional cluster or an express cluster with VPC networking" in paragraph
    assert "InternetAccessGatewayEnabled" not in _facts_section() and "express configuration cluster is a target choice" in _facts_section()
NEW_TEXTS = (
    lambda: _between(_ref(PREREQ), "## Connectivity Routes: Facts", "## DMS Connectivity Prerequisites"),
    lambda: _ref("shared/route-b2-relay-recipe.md"),
    lambda: _between(_ref("phases/mobilize/mobilize-target.md"), "### Express configuration with the internet access gateway", "### Check extensions on the cluster"),
    lambda: _between(_ref("shared/troubleshooting.md"), "### DMS task failed with `Unable to find Secrets Manager secret`", "### DMS Endpoint Connection Failures"),
    lambda: _between(_ref("shared/troubleshooting.md"), "### Resume after an interruption", "## Aurora Data API Errors"),
    lambda: _between(_ref("phases/migrate/migrate.md"), "### Step 3: Monitor DMS Task Progress", "### Step 4: Monitor DMS Validation"),
)
def test_new_and_edited_paragraphs_follow_the_language_rules() -> None:
    banned = (r"\bbugs?\b", r"\bcannot\b", r"\bcan't\b", r"AWS limitation", r"\blimitation\b", r"\bcustomers?\b", r"doesn't work", r"we tested and it")
    for getter in NEW_TEXTS:
        text = getter()
        for pattern in banned:
            assert not re.search(pattern, text, re.I), (pattern, text[:60])
        assert not re.search(r"Aurora (?:can|could)(?: not|n't)[^.\n]{0,40}(?:outbound )?IPv6", text, re.I)
        assert not re.search(r"\b\d{12}\b|\b(?:vpc|subnet|nat|igw|eni|rtb|sg|vpce|eigw|ami)-[0-9a-f]{8,}\b", text)
        assert not re.search(r"(?:[0-9a-f]{1,4}:){4,}[0-9a-f]{0,4}", text, re.I)
        assert "wiki" not in text.lower() and "sim-t" not in text.lower() and "amplify_gen_3" not in text.lower()
# ---------------------------------------------------------------------------- 6: native replication SQL and status
# One scanner reads every fenced sql and bash block of the skill and reports file, line and rule for a statement
# that PostgreSQL rejects (checked against the PostgreSQL 17 pages for CREATE PUBLICATION, ALTER PUBLICATION,
# CREATE SUBSCRIPTION and pg_subscription).
FENCE = re.compile(r"^[ \t]*```(?:sql|bash)[ \t]*\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)
SQL_RULES = (
    ("for-all-tables-in-schema", re.compile(r"FOR\s+ALL\s+TABLES\s+IN\s+SCHEMA", re.I)),
    ("set-table-all-in-schema", re.compile(r"SET\s+TABLE\s+ALL\s+IN\s+SCHEMA", re.I)),
    ("subenabled-from-pg_stat_subscription", re.compile(r"\bsubenabled\b.*\bFROM\s+pg_stat_subscription\b", re.I | re.S)),
    ("subslotname-from-pg_stat_subscription", re.compile(r"\bsubslotname\b.*\bFROM\s+pg_stat_subscription\b", re.I | re.S)),
)
SUBSCRIPTION_RULE = "connect-false-with-enabled-true"
PROGRESS_COLUMNS = re.compile(r"\b(?:pid|received_lsn|latest_end_lsn|last_msg_receipt_time)\b.*\bFROM\s+pg_subscription\b", re.I | re.S)
def scan_sql(root: Path) -> list[str]:
    """Return 'file:line: rule' for each known-bad statement in a fenced sql or bash block under root."""
    findings: list[str] = []
    for path in sorted(root.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for block in FENCE.finditer(text):
            body, offset = block.group(1), block.start(1)
            position = 0
            for statement in body.split(";"):
                line = text.count("\n", 0, offset + position) + 1 + statement[: len(statement) - len(statement.lstrip())].count("\n")
                position += len(statement) + 1
                for name, pattern in SQL_RULES:
                    if pattern.search(statement):
                        findings.append(f"{path.relative_to(root)}:{line}: {name}")
                if re.search(r"CREATE\s+SUBSCRIPTION", statement, re.I) and re.search(r"connect\s*=\s*false", statement, re.I) and re.search(r"enabled\s*=\s*true", statement, re.I):
                    findings.append(f"{path.relative_to(root)}:{line}: {SUBSCRIPTION_RULE}")
                if PROGRESS_COLUMNS.search(statement):
                    findings.append(f"{path.relative_to(root)}:{line}: progress-columns-from-pg_subscription")
    return findings
def test_no_fenced_block_in_the_skill_carries_a_known_bad_native_replication_statement() -> None:
    assert scan_sql(SKILL_DIR) == []
def test_the_scanner_flags_each_known_bad_statement_in_a_temp_copy(tmp_path: Path) -> None:
    copy = tmp_path / "skill"
    shutil.copytree(SKILL_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
    assert scan_sql(copy) == [], "the copy must start clean so that every finding below is an injected one"
    target = copy / "references" / "phases" / "mobilize" / "mobilize-replication.md"
    before = target.read_text(encoding="utf-8")
    bad = (
        "\n```sql\nCREATE PUBLICATION p FOR ALL TABLES IN SCHEMA public;\n```\n"
        "\n```sql\nALTER PUBLICATION p SET TABLE ALL IN SCHEMA public;\n```\n"
        "\n```sql\nSELECT subname, subenabled, subslotname\nFROM pg_stat_subscription;\n```\n"
        "\n```sql\nCREATE SUBSCRIPTION s CONNECTION 'host=h' PUBLICATION p WITH (connect = false, enabled = true);\n```\n"
        "\n```sql\nSELECT subname, pid, received_lsn FROM pg_subscription;\n```\n"
    )
    target.write_text(before + bad, encoding="utf-8")
    findings = scan_sql(copy)
    rules = sorted(item.split(": ")[1] for item in findings)
    assert rules == sorted([
        "for-all-tables-in-schema", "set-table-all-in-schema", "subenabled-from-pg_stat_subscription",
        "subslotname-from-pg_stat_subscription", SUBSCRIPTION_RULE, "progress-columns-from-pg_subscription",
    ])
    first_line = before.count("\n") + 1
    for item in findings:
        name, line, _ = item.split(":", 2)
        assert name.endswith("mobilize-replication.md") and int(line) > first_line, item
def test_corrected_statements_are_present_with_their_documentation_links() -> None:
    replication = _ref("phases/mobilize/mobilize-replication.md")
    assert "CREATE PUBLICATION source_to_target FOR TABLES IN SCHEMA public;" in replication
    assert "FROM pg_subscription;" in replication and "FROM pg_stat_subscription;" in replication
    for needle in ("PostgreSQL 15 or later", "superuser", "sql-createpublication.html", "sql-createsubscription.html", "read 2026-12-17"):
        assert needle in replication, needle
    strategy = _ref("shared/strategy-reference.md")
    assert "ALTER PUBLICATION supabase_to_aurora SET TABLES IN SCHEMA public;" in strategy
    assert "sql-alterpublication.html" in strategy and "PostgreSQL 15 or later" in strategy
    migrate = _ref("phases/migrate/migrate.md")
    operations = _ref("shared/database-operations.md")
    for text in (replication, migrate, operations):
        assert re.search(r"SELECT subname, subenabled, subslotname\s+FROM pg_subscription;", text)
        assert re.search(r"SELECT subname, pid, received_lsn, latest_end_lsn, last_msg_receipt_time\s+FROM pg_stat_subscription;", text)
def test_the_subscription_examples_use_sslmode_require_and_say_why() -> None:
    for rel in ("phases/mobilize/mobilize-replication.md", "shared/strategy-reference.md"):
        text = _ref(rel)
        statement = re.search(r"CREATE SUBSCRIPTION \w+\s+CONNECTION '([^']*)'", text)
        assert statement and "sslmode=require" in statement.group(1), rel
        for needle in ("root certificate file ... does not exist", "CERTIFICATE_VERIFY_FAILED", "observed on Aurora PostgreSQL 17.9 on 2026-12-15", "verify-full"):
            assert needle in text or rel == "shared/strategy-reference.md", (rel, needle)
        assert "verify-full" in text and "sslmode=require" in text
    prereq = _ref(PREREQ)
    section = _between(prereq, "#### Subscription connection settings", "#### Relay for a native subscription")
    for needle in ("root certificate file ... does not exist", "sslrootcert=system", "CERTIFICATE_VERIFY_FAILED", "observed on Aurora PostgreSQL 17.9 on 2026-12-15",
                   "encrypts the connection and does not verify the server", "`verify-full` stays the default for client tools"):
        assert needle in section, needle
def test_the_subscribe_bullet_and_the_parameter_bullet_carry_the_observed_notes() -> None:
    prereq = _ref(PREREQ)
    retest = prereq.split("**Re-test the native route**")[1]
    subscribe = next(line for line in retest.splitlines() if line.startswith("- Subscribe:"))
    for needle in ("connect = false and enabled = true are mutually exclusive options", "observed on Aurora PostgreSQL 17.9 on 2026-12-15", "sql-createsubscription.html", "ALTER SUBSCRIPTION <name> ENABLE"):
        assert needle in subscribe, needle
    parameters = next(line for line in retest.splitlines() if line.startswith("- Parameters:"))
    for needle in ("reboot it", "without a separate reboot", "observed on Aurora PostgreSQL 17.9 on 2026-12-15", "Check the current documentation"):
        assert needle in parameters, needle
    bullets = [line for line in retest.split("**Note for EC2")[0].splitlines() if line.startswith("- ")]
    assert 5 <= len(bullets) <= 7
def test_the_mcp_sentence_says_may_be_read_only_and_never_edits_the_configuration() -> None:
    text = _ref("phases/mobilize/mobilize-replication.md")
    assert "The Supabase MCP server (read-only) cannot create publications or slots" not in text
    for needle in ("may be read-only", "`execute_sql` created the schema, role, table and publication", "blocked `DROP` and `DELETE`", "When it is read-only", "never edits the MCP configuration"):
        assert needle in text, needle
STATUS_ROW_NEEDLES = (
    ("Observed, mechanism not documented", "under 10 ms", "restricted to VPC access", "Check the current documentation", "`dblink_connect`", "no reply arriving", "about 130 seconds"),
    ("Verified in one test run", "100 rows matched on md5", "5 inserts, 3 updates and 2 deletes", "`streaming` with 0 bytes lag", "public IPv4 address", "no ingress rules",
     "explicitly requires a publicly accessible instance", "2026-12-16"),
    ("Verified in one test run", "sslmode=require", "21 minutes idle", "single point of failure", "2026-12-15", "Relay for a native subscription"),
)
def test_the_status_table_has_five_rows_and_the_three_native_rows_carry_the_observations() -> None:
    section = _between(_ref(PREREQ), "#### Verification status", "**Test notes")
    rows = [line for line in section.splitlines() if line.startswith("|")][2:]
    assert len(rows) == 5
    for row, needles in zip(rows[2:], STATUS_ROW_NEEDLES):
        for needle in needles:
            assert needle in row, (needle, row[:80])
    assert "Not yet validated" not in section and "Re-test before relying on it" not in section
    notes = _between(_ref(PREREQ), "**Test notes for the native route", "**Re-test the native route**")
    for needle in ("`log_connections = off`", "0.05 seconds", "reverted", "the flow log of the writer's network interface", "dblink_connect", "Lambda function", "17.6 and 17.9"):
        assert needle in notes, needle
def test_the_relay_subsection_and_the_decision_question_exist() -> None:
    prereq = _ref(PREREQ)
    relay = _between(prereq, "#### Relay for a native subscription", "**Test notes")
    for needle in ("t4g.nano", "inbound TCP 5432 from the Aurora security group only", "no public IPv4 address", "keepalives", "socat TCP-LISTEN:5432,fork,reuseaddr", "was not tested",
                   "host=<relay-private-ip>", "sslmode=require", "dblink_connect", "never offered first and never chosen for the user"):
        assert needle in relay, needle
    for text in (prereq, _ref("phases/mobilize/mobilize-replication.md")):
        assert "Does the user require a publicly accessible Aurora instance?" in text
    assert "Route offered: <route>. User chose: <route or undecided>." in prereq
    assert "Route offered: <route>. User chose: <route or undecided>." in _ref("phases/mobilize/mobilize-replication.md")
def test_mobilize_replication_lists_the_agent_behaviour_for_an_ipv6_only_source() -> None:
    text = _ref("phases/mobilize/mobilize-replication.md")
    section = _between(text, "For an IPv6-only source, the agent works through this list", "### Step 5")
    for needle in ("Verification status", "publicly accessible Aurora instance", "after the consent text", "`dblink_connect` control", "Connection timed out",
                   "instead of waiting for the worker's retry", "`sslmode=require`", "`decisions.network_route`", "Aurora stays private by default"):
        assert needle in section, needle
def test_troubleshooting_first_check_runs_dblink_with_hostaddr_and_keeps_the_pinned_heading() -> None:
    text = _ref("shared/troubleshooting.md")
    heading = "### Subscription worker connection to an IPv6-only publisher times out"
    entry = _between(text, heading, "\n## ")
    for needle in ("dblink_connect", "hostaddr=<ipv6>", "ignored `connect_timeout=10`", "--continue-after-timeout", "observed on Aurora PostgreSQL 17.9 on 2026-12-15",
                   "mechanism not documented", "the relay recipe", "publicly accessible writer"):
        assert needle in entry, needle
    assert "not yet validated" not in entry.casefold()
PLAN_SENTENCE = (
    "For an IPv6-only source the online route is DMS in dual-stack mode, DMS over the Supabase IPv4 add-on with a NAT gateway "
    "and a private replication instance (Route C, the architecture; the user verifies it in their own environment), "
    "native replication over the IPv4 add-on path, "
    "native replication through a relay instance you operate, or native replication from a publicly accessible dual-stack Aurora writer when you require that. "
    "A direct subscription from a private dual-stack writer timed out in the tests listed under Verification status in the prerequisites reference."
)
def test_the_plan_network_sentence_is_identical_in_both_scripts_and_the_template() -> None:
    scripts = SKILL_DIR / "scripts"
    for name in ("render-supabase-migration-plan.py", "validate-supabase-migration-plan.py"):
        module = _load_plan_script(name)
        assert module.IPV6_ONLINE_ROUTE_SENTENCE == PLAN_SENTENCE, name
    assert PLAN_SENTENCE in _ref("shared/report-template.md")
    validator = _load_plan_script("validate-supabase-migration-plan.py")
    assert not validator.find_ipv6_claim(PLAN_SENTENCE)
    for path in [*sorted(scripts.glob("*.py")), *_md_files()]:
        assert "is not yet validated" not in path.read_text(encoding="utf-8"), path.name
def _load_plan_script(name: str):
    import importlib.util

    spec = importlib.util.spec_from_file_location(name.replace("-", "_").removesuffix(".py"), SKILL_DIR / "scripts" / name)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
def test_the_four_places_that_list_the_ipv6_only_online_routes_name_dms_route_c() -> None:
    renderer = _load_plan_script("render-supabase-migration-plan.py").IPV6_ONLINE_ROUTE_SENTENCE
    validator = _load_plan_script("validate-supabase-migration-plan.py").IPV6_ONLINE_ROUTE_SENTENCE
    template = next(l for l in _ref("shared/report-template.md").splitlines() if "the online route is DMS in dual-stack mode" in l)
    replication = next(l for l in _ref("phases/mobilize/mobilize-replication.md").splitlines() if "For an IPv6-only source the online routes" in l)
    for where, text in (("renderer", renderer), ("validator", validator), ("report-template.md", template), ("mobilize-replication.md", replication)):
        assert "Route C" in text, where
        assert "DMS over the Supabase IPv4 add-on with a NAT gateway and a private replication instance" in text, where
        assert "the user verifies it in their own environment" in text or "the user verifies in their own environment" in text, where
        assert not re.search(r"\b(?:best|recommended|preferred|default|cheapest|fastest|safest)\b", text, re.I), where
def test_every_file_that_names_the_ipv4_add_on_route_also_names_the_other_native_routes() -> None:
    for rel in ("shared/strategy-reference.md", "phases/mobilize/mobilize-replication.md", "shared/intake-catalog.md", "shared/feature-mapping-platform.md", "shared/behavioral-rules.md"):
        text = _ref(rel)
        assert any("relay" in line and "publicly accessible" in line and ("IPv4 add-on" in line or "Verification status" in line) for line in text.splitlines()), rel
    rules = _ref("shared/behavioral-rules.md")
    assert "Native logical replication applies when the Supabase IPv4 add-on and a NAT gateway provide an IPv4 route. It also applies through the relay or the publicly accessible writer routes" in rules
def test_the_new_native_text_follows_the_language_rules(tmp_path: Path) -> None:
    validator = _load_plan_script("validate-supabase-migration-plan.py")
    texts = (
        _between(_ref(PREREQ), "#### Verification status", "**Note for EC2 bastions"),
        _between(_ref("phases/mobilize/mobilize-replication.md"), "## Native Logical Replication Setup", "## AWS DMS Setup"),
        _between(_ref("shared/strategy-reference.md"), "## Flow Summary: Native Logical Replication", "## Flow Summary: AWS DMS with CDC"),
        _between(_ref("shared/troubleshooting.md"), "### Subscription worker connection to an IPv6-only publisher times out", "## DMS-Specific Errors"),
    )
    banned = (r"\bbugs?\b", r"\bcannot\b", r"\bcan't\b", r"AWS limitation", r"\blimitation\b", r"\bcustomers?\b", r"doesn't work", r"we tested and it", r"\bproblem\b", r"\bbroken\b")
    for text in texts:
        for pattern in banned:
            assert not re.search(pattern, text, re.I), (pattern, text[:60])
        assert not validator.find_ipv6_claim(text)
        assert not re.search(r"Aurora (?:can|could)(?: not|n't)[^.\n]{0,40}(?:outbound )?IPv6", text, re.I)
        assert not re.search(r"\b\d{12}\b|\b(?:vpc|subnet|nat|igw|eni|rtb|sg|vpce|eigw|ami)-[0-9a-f]{8,}\b", text)
        assert not re.search(r"(?:[0-9a-f]{1,4}:){4,}[0-9a-f]{0,4}", text, re.I)
        assert not re.search(r"\b[a-z]{20}\.supabase\.co", text)
        assert "wiki" not in text.lower() and "sim-t" not in text.lower()
    assert _ref("shared/behavioral-rules.md").count(CANONICAL + ".") == 1
# ---------------------------------------------------------------------------- 7: assess defects A-01 to A-17
PLAN_FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate"
PLAN_INPUTS = ("source-inventory.json", "preferences.json", "cost-estimate.json", "decision-summary.md", ".phase-status.json")
def _plan_helper():
    return _load_plan_script("render-supabase-migration-plan.py")
def _plan(tmp_path: Path, fixture: str = "after-plan-saved", mode: str = "decision"):
    helper = _plan_helper()
    d = tmp_path / fixture
    d.mkdir()
    for name in PLAN_INPUTS:
        shutil.copy2(PLAN_FIXTURES / fixture / name, d / name)
    return helper, helper.Plan(d, mode), d
def _skill_md() -> str:
    return (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
def test_a01_the_loading_table_names_the_section_to_read_at_q2_and_q11() -> None:
    row = next(line for line in _skill_md().splitlines() if line.startswith("| Assess A2 (Q2 in Batch 1, Q11 in Batch 2)"))
    assert "assess-cost.md" in row and "Step 1" in row
    assert "assess-decisions.md" in row and "Decision 6" in row
    assert "only" in row.lower()
    budget = _ref("phases/assess/assess.md")
    assert "One exception in A2" in budget and "Decision 6" in budget
def test_a02_decision_4_has_an_ipv6_only_branch_and_the_native_first_rule_has_an_exception() -> None:
    decision = _between(_ref("phases/assess/assess-decisions.md"), "### Decision 4: Migration Approach", "### Decision 5")
    assert "IPv6-only source" in decision and "Connectivity Routes: Facts" in decision
    assert "no route is preselected" in decision
    rule = next(line for line in _ref("shared/behavioral-rules.md").splitlines() if line.startswith("3. **Follow the migration path decision tree"))
    assert "reachable over IPv4" in rule and "IPv6-only" in rule and "the user decides" in rule
    assert "it is the default path." not in rule.replace("when the source is reachable over IPv4, it is the default path.", "")
    analysis = _ref("phases/assess/assess-analysis.md")
    assert "Native logical replication when the source is reachable over IPv4" in analysis
    confirm = _ref("phases/assess/assess-confirm.md")
    assert "when the source is reachable over IPv4, try native PostgreSQL logical replication first" in confirm
def test_a03_a_zero_instance_cluster_is_flagged_only_when_its_name_matches() -> None:
    text = _ref("phases/assess/assess-clarify.md")
    assert "only when its name also matches the application, repository, or project name" in text
def test_a04_the_amplify_check_uses_the_basic_plan_limit_and_asks_no_plan_question() -> None:
    text = _ref("shared/aws-amplify-when-it-fits.md")
    assert "ask which plan" not in text
    assert "Basic plan (the smallest)" in text and "no plan question is asked" in text
def test_a06_size_text_multiplies_gib_by_1024_and_the_doc_asks_for_four_decimals() -> None:
    helper = _plan_helper()
    assert helper.size_text(0.0114) == "12 MB"
    assert helper.size_text(0.0005) == "1 MB"
    assert helper.size_text(0.4) == "0.4 GB"
    assert "at least four decimals for a database under 0.1 GB" in _ref("shared/discovery-queries.md")
def test_a07_data_api_and_secrets_manager_components_are_documented_and_rendered_only_when_present(tmp_path: Path) -> None:
    schema = _ref("shared/schema-cost-estimate.md")
    assert "data_api|secrets_manager" in schema
    cost_step = _ref("phases/assess/assess-cost.md")
    assert "`component_comparison` entry with key `data_api`" in cost_step and "key `secrets_manager`" in cost_step
    helper, plan, _ = _plan(tmp_path)
    def rendered_labels() -> list[str]:
        blocks = helper.build_costs(plan)
        table = next(b for b in blocks if b[0] == "table" and b[2][0] == "Component")
        return [row[0] for row in table[3]]
    without = rendered_labels()
    assert "Data API" not in without and "Secrets Manager" not in without
    plan.cost["component_comparison"] += [
        {"key": "data_api", "label": "Data API", "source_monthly": None, "source_note": "Not used", "aurora_monthly": 2.5, "note": ""},
        {"key": "secrets_manager", "label": "Secrets Manager", "source_monthly": None, "source_note": "Not used", "aurora_monthly": 0.4, "note": ""},
    ]
    with_keys = rendered_labels()
    assert "Data API" in with_keys and "Secrets Manager" in with_keys
def test_a08_the_dms_cost_sentence_is_in_the_template_and_rendered_only_for_online_dms(tmp_path: Path) -> None:
    helper, plan, _ = _plan(tmp_path)
    sentence = helper.DMS_COST_SENTENCE
    assert sentence in _ref("shared/report-template.md")
    def paragraphs() -> list[str]:
        return [b[1] for b in helper.build_costs(plan) if b[0] == "p" and isinstance(b[1], str)]
    plan.prefs["decisions"]["path"] = "offline"
    assert sentence not in paragraphs()
    plan.prefs["decisions"]["path"] = "online-dms"
    assert sentence in paragraphs()
    assert "$" not in sentence
def test_a11_the_ipv6_route_check_is_shown_only_for_offline_and_hybrid_paths(tmp_path: Path) -> None:
    helper, plan, _ = _plan(tmp_path)
    plan.inv["connectivity"]["ipv6_only"] = True
    needle = "Check that the machine that runs the copy has an IPv6 route"
    for path, shown in (("offline", True), ("hybrid", True), ("online-dms", False), ("online-native-replication", False)):
        plan.prefs["decisions"]["path"] = path
        assert any(needle in item for item in helper.open_items(plan)) is shown, path
def test_a12_a_note_with_a_final_period_does_not_double_it_and_the_pause_sentence_appears_once(tmp_path: Path) -> None:
    helper, plan, _ = _plan(tmp_path)
    plan.prefs["target"]["existing_resources"] = [{"type": "cluster", "id": "demo", "note": "Has no instances."}]
    plan.prefs["target"]["prior_migration_evidence"] = True
    text = helper.existing_resources_text(plan)
    assert ".." not in text and "Has no instances. The source holds" in text
    plan.cost["target"]["auto_pause"] = True
    option = {"key": "serverless_v2", "applicable": True, "notes": helper.AUTO_PAUSE_NOTE + " Baseline."}
    assert helper.option_notes(plan, option).count(helper.AUTO_PAUSE_NOTE) == 1
    assert "do not write it in the notes yourself" in _ref("phases/assess/assess-cost.md")
def test_a13_the_branch_and_email_steps_sit_in_a_section_for_both_paths() -> None:
    text = _ref("phases/assess/assess-confirm.md")
    fast = _between(text, "## Fast Path", "## Before touching application code (both paths)")
    both = _between(text, "## Before touching application code (both paths)", "## Cutover gate")
    assert "git config user.email" not in fast and "git checkout -b migration/aurora-refactor" not in fast
    assert "git config user.email" in both and "git checkout -b migration/aurora-refactor" in both
    assert "Full Path and the Fast Path" in both
def test_a14_an_unused_extension_gets_no_risk_row_and_an_absent_flag_keeps_it(tmp_path: Path) -> None:
    helper, plan, _ = _plan(tmp_path)
    def risk_titles() -> list[str]:
        return [row[0] if isinstance(row[0], str) else str(row[0]) for row in helper.risk_rows(plan)]
    flagged = [e for e in plan.inv["extensions"] if e["aurora"] != "compatible"][0]
    assert any("pgsodium" in title for title in risk_titles())
    flagged["used"] = True
    assert any("pgsodium" in title for title in risk_titles())
    flagged["used"] = False
    assert not any("pgsodium" in title for title in risk_titles())
    schema = _ref("shared/schema-source-inventory.md")
    assert '"used": true' in schema and "Absent means unknown" in schema
def test_a14_the_validator_accepts_an_unused_flag_and_rejects_a_non_boolean(tmp_path: Path) -> None:
    helper, _, d = _plan(tmp_path)
    validator = _load_plan_script("validate-supabase-migration-plan.py")
    path = d / "source-inventory.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for ext in data["extensions"]:
        if ext["aurora"] != "compatible":
            ext["used"] = False
    path.write_text(json.dumps(data), encoding="utf-8")
    assert helper.main(["--mode", "decision", "--migration-dir", str(d)]) == 0
    assert validator.validate(d / "migration-plan.html", "decision", d) == []
    for ext in data["extensions"]:
        if "used" in ext:
            ext["used"] = "no"
    path.write_text(json.dumps(data), encoding="utf-8")
    errors = validator.validate(d / "migration-plan.html", "decision", d)
    assert any("extensions[" in e and ".used must be true or false" in e for e in errors)
def test_a15_aurora_data_api_is_a_q16_option_and_a_renderer_replacement(tmp_path: Path) -> None:
    row = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| Q16 |"))
    assert "direct driver, Aurora Data API, API Gateway with Lambda" in row
    helper, plan, _ = _plan(tmp_path)
    plan.prefs["features"]["postgrest"]["intent"] = "aurora_data_api"
    rows = helper.feature_rows(plan)
    postgrest = next(r for r in rows if r[0].startswith("PostgREST"))
    assert "Aurora Data API" in postgrest[2] and "Aurora Data API" in postgrest[3]
def test_a16_awsdms_functions_and_event_triggers_are_discovered_documented_and_shown(tmp_path: Path) -> None:
    queries = _ref("shared/discovery-queries.md")
    assert "'dms_artifact_functions'" in queries and "'dms_artifact_event_triggers'" in queries
    assert "FROM pg_event_trigger WHERE evtname LIKE 'awsdms" in queries
    schema = _ref("shared/schema-source-inventory.md")
    assert '"dms_artifact_functions"' in schema and '"dms_artifact_event_triggers"' in schema
    helper, plan, _ = _plan(tmp_path)
    assert not any("event trigger" in item for item in helper.open_items(plan))
    plan.inv["objects"]["dms_artifact_functions"] = [{"schema": "public", "function": "awsdms_intercept_ddl"}]
    plan.inv["objects"]["dms_artifact_event_triggers"] = [{"name": "awsdms_intercept_ddl"}]
    items = [i for i in helper.open_items(plan) if "event trigger" in i]
    assert len(items) == 1 and "function public.awsdms_intercept_ddl" in items[0] and "event trigger awsdms_intercept_ddl" in items[0]
    cleanup = _ref("phases/migrate/migrate-cutover.md")
    assert "pre-date the run" in cleanup
def test_a17_the_clarify_file_says_which_batch_1_questions_wait_for_the_next_turn() -> None:
    text = _ref("phases/assess/assess-clarify.md")
    assert "Order when Batch 1 has more than 4 open questions" in text
    assert "Q2, Q3, Q4 and Q6 in the first turn after it, and Q7 in the next turn" in text
    assert "limit of 4 questions per turn" in text
# ---------------------------------------------------------------------------- 8: mobilize and migrate defects B-02 to B-14, C-01 to C-05
REPLICATION_MD = "phases/mobilize/mobilize-replication.md"
MOBILIZE_TARGET_MD = "phases/mobilize/mobilize-target.md"
MOBILIZE_MD = "phases/mobilize/mobilize.md"
MIGRATE_MD = "phases/migrate/migrate.md"
CUTOVER_MD = "phases/migrate/migrate-cutover.md"
SMALL_COPY_MD = "phases/migrate/migrate-small-copy.md"
PREREQ_MD = "shared/prerequisites-and-connectivity.md"
PROJECT_TAG = "Key=Project,Value=<project-tag>"
BOOLEAN_PHRASE = ("accepted on the source endpoint, rejected on the aurora-postgresql target endpoint "
                  "as an extra connection attribute (observed on DMS 3.5.4 on 2026-12-15 and 2026-12-16)")
def _fenced_blocks(text: str) -> list[str]:
    return [m.group(2) for m in re.finditer(r"^[ \t]*```(\w*)\n(.*?)^[ \t]*```", text, re.S | re.M)]
def _commands(text: str) -> list[str]:
    """Every logical command line of every fenced block: backslash continuations are joined."""
    commands: list[str] = []
    for body in _fenced_blocks(text):
        current = ""
        for raw in body.splitlines():
            line = raw.strip()
            if current:
                current += " " + line
            else:
                current = line
            if current.endswith("\\"):
                current = current[:-1].rstrip()
                continue
            commands.append(current)
            current = ""
        if current:
            commands.append(current)
    return commands
def _section(text: str, heading: str) -> str:
    """Text from the heading to the next heading of the same or a higher level; a line inside a fenced block is never a heading."""
    start = text.index(heading)
    level = len(heading) - len(heading.lstrip("#"))
    lines = text[start + len(heading):].splitlines(keepends=True)
    out: list[str] = []
    in_fence = False
    for line in lines:
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
        elif not in_fence and re.match(r"#{1,%d} " % level, line):
            break
        out.append(line)
    return heading + "".join(out)
def _aws_statements(text: str) -> list[str]:
    """Every chunk of a fenced block that starts at a line beginning with `aws `, up to the next such line."""
    chunks: list[str] = []
    for body in _fenced_blocks(text):
        chunks += [c for c in re.split(r"(?m)^(?=[ \t]*aws )", body) if c.lstrip().startswith("aws ")]
    return chunks
def test_b02_c02_every_dms_secret_and_role_create_command_carries_the_project_tag() -> None:
    seen = 0
    for rel in (REPLICATION_MD, MIGRATE_MD, MOBILIZE_TARGET_MD, PREREQ_MD):
        text = _ref(rel)
        for command in (c.strip() for c in _aws_statements(text)):
            if re.match(r"(?:aws dms create-|aws secretsmanager create-secret|aws iam create-role)", command):
                seen += 1
                assert PROJECT_TAG in command, (rel, command[:90])
            if command.startswith("aws ec2 create-security-group"):
                seen += 1
                assert "--tag-specifications" in command and "Key=Project,Value=<project-tag>" in command, (rel, command[:90])
        for inline in re.findall(r"`(aws dms create-event-subscription[^`]*)`", text):
            seen += 1
            assert PROJECT_TAG in inline, (rel, inline[:90])
    assert seen >= 13, seen
def test_b03_the_dms_service_roles_are_checked_before_step_2_and_the_recipe_is_documented() -> None:
    text = _ref(REPLICATION_MD)
    step = _section(text, "### Step 1c: Check the Account-Level DMS Roles")
    assert text.index("### Step 1c") < text.index("### Step 2: Create DMS Subnet Group")
    assert "aws iam get-role --role-name dms-vpc-role" in step
    assert "aws iam get-role --role-name dms-cloudwatch-logs-role" in step
    assert "ask before you create it" in step and "delete commands" in step
    recipe = _section(_ref(PREREQ_MD), "### DMS Account-Level IAM Roles")
    for needle in ("security-iam.html#CHAP_Security.APIRole", "read 2026-12-17", "aws iam create-role --role-name dms-vpc-role",
                   "aws iam create-role --role-name dms-cloudwatch-logs-role", "AmazonDMSVPCManagementRole",
                   "AmazonDMSCloudWatchLogsRole", "aws:SourceAccount", "Delete commands"):
        assert needle in recipe, needle
def test_b04_mobilize_names_the_schema_ddl_route_when_pg_dump_cannot_run_and_skill_md_widens_the_condition() -> None:
    export = _section(_ref(MOBILIZE_TARGET_MD), "### Export Schema from Source")
    for needle in ("No `pg_dump` route", "IPv6-only source", "no source password", "`schema-ddl` query", "migrate-small-copy.md",
                   "section 3", "a bastion with IPv6"):
        assert needle in export, needle
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    row = next(line for line in skill.splitlines() if "references/phases/migrate/migrate-small-copy.md" in line and line.startswith("| Migrate"))
    assert "Mobilize also reads section 3" in row and "schema-ddl" in row
def test_b07_the_resume_helper_budget_matches_the_observed_resume_time_and_the_text_says_run_it_again() -> None:
    section = _section(_ref(SMALL_COPY_MD), "## 10. Auto-pause: retry while the cluster resumes")
    waits = [int(n) for n in re.search(r"for wait in ([\d ]+); do", section).group(1).split()]
    assert len(waits) >= 8 and sum(waits) >= 120, waits
    assert f"{sum(waits)} seconds in total" in section
    assert "run the helper again" in section
    assert "run the helper again" in _ref(MOBILIZE_TARGET_MD)
    assert "62 seconds in total" not in section
def test_b08_section_3_ends_by_saying_where_the_foreign_keys_come_from() -> None:
    text = _ref(SMALL_COPY_MD)
    section = _section(text, "## 3. Rebuild the schema from the source catalog")
    assert section.rstrip().endswith("Foreign keys come from the query in section 4 and are applied after the tables.")
def test_b09_the_mobilize_schema_check_uses_the_parity_statement_that_leaves_out_dms_tables() -> None:
    section = _section(_ref(MOBILIZE_TARGET_MD), "### Verify Schema Migration")
    assert "`schema-parity`" in section and "migrate-small-copy.md" in section and "section 9" in section
    assert "awsdms_*" in section and "relkind = 'r'" in section
    assert "information_schema.tables WHERE table_schema = 'public'" not in section
    assert "information_schema.routines" not in section
def test_b11_every_psql_and_pg_restore_example_against_aurora_uses_verify_full() -> None:
    aurora = re.compile(r"-h\s+<(?:target|target-endpoint|aurora-endpoint)>|host=<(?:target|target-endpoint|aurora-endpoint)>|\$TARGET_DATABASE_URL")
    tool = re.compile(r"(?:^|[\s\"'(&;|])(?:psql|pg_restore)\b")
    seen = 0
    for path in sorted(REFS.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for fence in re.finditer(r"^[ \t]*```(\w*)\n(.*?)^[ \t]*```", text, re.S | re.M):
            body = fence.group(2)
            before = text[max(0, fence.start() - 300):fence.start()]
            for command in _commands(f"```\n{body}\n```"):
                if not tool.search(command) or not aurora.search(command):
                    continue
                seen += 1
                where = (path.name, command[:100])
                assert not re.search(r"-h\s+<", command), where
                if "sslmode=require" in command and "fallback" in before:
                    continue  # a labelled short-term fallback, not a default example
                if "$TARGET_DATABASE_URL" in command:
                    assert "sslmode=verify-full" in body and "sslrootcert=" in body, where
                else:
                    assert "sslmode=verify-full" in command and "sslrootcert=" in command, where
    assert seen >= 15, seen
def test_b13_the_source_secret_uses_a_private_file_not_an_argument_and_the_user_creates_it() -> None:
    text = _ref(REPLICATION_MD)
    step = _section(text, "### Step 1: Create Secrets in AWS Secrets Manager")
    code = "\n".join(_fenced_blocks(step))
    assert not re.search(r"--secret-string\s+\"[^\"\n]*\$\{?(?:SOURCE|TARGET)?_?PASS", code)
    assert not re.search(r"--secret-string\s+\"\{", code)
    assert "--secret-string \"file://$f\"" in step and "mktemp" in step and "rm -f \"$f\"" in step
    assert step.index("Console") < step.index("```bash")
    assert "The user creates the source secret" in step and "never receives it" in step
    assert "the user creates the DMS source secret" in _ref(MOBILIZE_MD)
def test_b14_the_boolean_mapping_is_a_target_settings_member_and_the_attribute_text_is_observed_wording() -> None:
    text = _ref(REPLICATION_MD)
    blocks = [b for b in _fenced_blocks(text) if "aws dms create-endpoint" in b]
    assert len(blocks) == 2
    source = next(b for b in blocks if "--endpoint-type source" in b)
    target = next(b for b in blocks if "--endpoint-type target" in b)
    assert "mapBooleanAsBoolean=true" in source
    assert "mapBooleanAsBoolean" not in target and "--extra-connection-attributes" not in target
    assert '"MapBooleanAsBoolean": true' in _section(text, "### Step 5: Create Target Endpoint")
    for rel in (REPLICATION_MD, "shared/feature-mapping-vercel-dms-cost.md", MOBILIZE_MD, "shared/troubleshooting.md"):
        assert BOOLEAN_PHRASE in _ref(rel), rel
    assert "Unsupported value 'mapBooleanAsBoolean' for extra connection attributes" in _ref("shared/troubleshooting.md")
def test_c01_cdc_latency_comes_from_cloudwatch_not_from_replication_task_stats() -> None:
    text = _ref(MIGRATE_MD)
    for command in _commands(text):
        assert not ("describe-replication-tasks" in command and "CDCLatency" in command), command[:100]
    assert not re.search(r"--query[^\n]*ReplicationTaskStats[^\n]*CDC", text)
    command = next(c for c in _commands(text) if c.startswith("aws cloudwatch get-metric-statistics"))
    for needle in ("--namespace AWS/DMS", "--metric-name CDCLatencyTarget", "Name=ReplicationInstanceIdentifier", "Name=ReplicationTaskIdentifier",
                   "--period 60", "--statistics Maximum"):
        assert needle in command, needle
    assert "CDCIncomingChanges" in text and "last part of the task ARN" in text
def test_c03_step_2_waits_for_ready_before_starting_the_task() -> None:
    step = _section(_ref(MIGRATE_MD), "### Step 2: Start the DMS Task")
    assert "describe-replication-tasks" in step and "`ready`" in step and "`creating`" in step
    assert "observed on DMS 3.5.4 on 2026-12-15" in step
    assert step.index("describe-replication-tasks") < step.index("aws dms start-replication-task")
def test_c04_path_3_checks_the_source_before_the_task_and_the_cleanup_removes_only_this_runs_objects() -> None:
    text = _ref(MIGRATE_MD)
    check = _section(text, "### Before Step 1: Check the Source (read-only)")
    assert text.index("### Before Step 1: Check the Source") < text.index("### Step 1: Create DMS Replication Task")
    for needle in ("Verify Source Configuration", "pg_replication_slots", "pg_event_trigger", "awsdms\\_%", "pg_proc",
                   "Tell the user which of these exist", "ask whether to keep them"):
        assert needle in check, needle
    cleanup = _section(_ref(CUTOVER_MD), "### DMS Cleanup on the Source")
    assert "the ones this run created" in cleanup and "Before Step 1: Check the Source" in cleanup
def test_c05_the_cutover_file_has_a_probe_table_recipe_and_makes_no_route_claim() -> None:
    section = _section(_ref(CUTOVER_MD), "### CDC Probe Table")
    for needle in ("public.cdc_probe", "id integer primary key", "boolean", "BOTH sides before the task starts", "full load",
                   "enable row level security", "the user's approval", "drop table public.cdc_probe", "cdc_test.steps"):
        assert needle in section, needle
    assert "route A" not in section and "Route A" not in section
    assert "CDC Probe Table" in _ref("shared/schema-migrate-results.md")
def test_b05_the_dms_pilot_is_the_first_migrate_load_and_no_number_is_invented() -> None:
    mobilize = _ref(MOBILIZE_MD)
    decision = _section(mobilize, "### Decision 9: Pilot Migration Scope")
    assert "first Migrate load on a table subset" in decision and "not in Mobilize" in decision
    assert not re.search(r"many (?:FKs|foreign keys)[^\n]*\b\d+\b", decision)
    assert "first Migrate load on a table subset" in _ref(REPLICATION_MD)
    deferred = _ref(REPLICATION_MD)
    assert "`deferred_to` `migrate`" in deferred and "refuses a `complete` verdict while `pilot` is still deferred" in deferred
    step = _between(_ref("phases/migrate/migrate.md"), "### Step 0: Pilot Load on a Table Subset", "### Step 1: Create DMS Replication Task")
    for needle in ("`deferred_to` `migrate`", "migrate-cutover.md#dms-pilot-load-on-a-table-subset", "still deferred to Migrate"):
        assert needle in step, needle
    load = _between(_ref("phases/migrate/migrate-cutover.md"), "## DMS Pilot Load on a Table Subset", "## Offline Validation (Non-DMS Paths)")
    for needle in ("--migration-type full-load", "dms-pilot-<project-name>", "--stage mobilize --set pilot", '"status":"verified"', "render-stage-report.py",
                   "was not exercised end to end"):
        assert needle in load, needle
    schema = _ref("shared/schema-mobilize-results.md")
    assert '"deferred_to": null' in schema and "A skip that Decision 9 allows carries a `reason` and no `deferred_to`" in schema
    assert "never one row for both" in schema and "`aurora-cluster`, `aurora-instance`, `rds-cluster` or `rds-instance`" in schema
def test_b12_the_bastion_text_says_documented_and_not_tested() -> None:
    assert "documented and not tested in this project" in _ref(MOBILIZE_TARGET_MD)
    assert "documented here and not tested in this project" in _ref(PREREQ_MD)


# ---------------------------------------------------------------------------- 9: SQL statements found by running every statement
# Every fenced sql block of the skill was run on PostgreSQL 17 (a disposable container), on a Supabase project
# (SELECT and SHOW only) and, for the Aurora side, through the Data API in a scratch schema. Statements that failed or
# returned wrong results were fixed. The scanner below reads the fenced blocks, without a database, and flags the
# patterns found by those runs. Each rule has a control test that injects the pattern into a temporary copy of the skill.
SQL_FENCE = re.compile(r"^([ \t]*)```sql[ \t]*\n(.*?)^[ \t]*```[ \t]*$", re.S | re.M)
STATS_VIEW = re.compile(r"\bFROM\s+pg_stat_(?:user|all|sys)_(?:tables|indexes)\b", re.I)
CATALOG_VIEW_WITH_TABLENAME = re.compile(r"\b(?:pg_tables|pg_indexes|pg_policies|pg_publication_tables)\b", re.I)
REGCLASS_CONCAT = (
    re.compile(r"\bpg_(?:total_relation|relation|indexes|table)_size\(\s*\w+\s*\|\|\s*'\.'\s*\|\|", re.I),
    re.compile(r"\(\s*\w+(?:\.\w+)?\s*\|\|\s*'\.'\s*\|\|\s*\w+(?:\.\w+)?\s*\)\s*::\s*regclass", re.I),
    re.compile(r"'ANALYZE VERBOSE '\s*\|\|", re.I),
)
REGCLASS_RESULT = re.compile(r"(?:::\s*regclass|\bto_regclass\([^()]*\))\s+AS\b", re.I)
# a blank line, then a statement keyword at column 0, after a line that does not continue the statement
MISSING_SEMICOLON = re.compile(r"[^\s,(]\s*\n[ \t]*\n+(?:[ \t]*\n)*(?:SELECT|WITH|INSERT|UPDATE|DELETE|CREATE|ALTER|DROP|TRUNCATE)\b(?<!UNION\s)", re.I)


def _strip_sql_comments(sql: str) -> str:
    return re.sub(r"--[^\n]*", "", sql)


def _split_sql(text: str) -> list[tuple[str, int]]:
    """Split at top-level semicolons (quotes, dollar quotes and comments aware). Returns (statement, line offset)."""
    out: list[tuple[str, int]] = []
    buf: list[str] = []
    start = 0
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "'":
            j = i + 1
            while j < n and not (text[j] == "'" and text[j + 1: j + 2] != "'"):
                j += 2 if text[j] == "'" else 1
            buf.append(text[i: j + 1]); i = j + 1; continue
        if c == "$":
            m = re.match(r"\$(?:[A-Za-z_]\w*)?\$", text[i:])
            if m:
                end = text.find(m.group(0), i + len(m.group(0)))
                if end >= 0:
                    buf.append(text[i: end + len(m.group(0))]); i = end + len(m.group(0)); continue
        if text.startswith("--", i):
            j = text.find("\n", i); j = n if j < 0 else j
            buf.append(text[i:j]); i = j; continue
        if c == ";":
            buf.append(";"); out.append(("".join(buf), text.count("\n", 0, start))); buf = []; i += 1; start = i; continue
        buf.append(c); i += 1
    rest = "".join(buf)
    if _strip_sql_comments(rest).strip():
        out.append((rest, text.count("\n", 0, start)))
    return out


def scan_sql_runs(root: Path) -> list[str]:
    """Return 'file:line: rule' for each pattern that failed when the statements were run."""
    findings: list[str] = []
    for path in sorted(root.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        rel = path.relative_to(root)
        for block in SQL_FENCE.finditer(text):
            body = block.group(2)
            base = text.count("\n", 0, block.start(2)) + 1
            truncates = []
            for statement, offset in _split_sql(body):
                code = _strip_sql_comments(statement)
                line = base + offset + statement[: len(statement) - len(statement.lstrip())].count("\n")
                if STATS_VIEW.search(code) and not CATALOG_VIEW_WITH_TABLENAME.search(code) and re.search(r"(?<![.\w])(?<!AS )tablename\b", code, re.I):
                    findings.append(f"{rel}:{line}: stat-view-has-no-tablename-column")
                for pattern in REGCLASS_CONCAT:
                    if pattern.search(code):
                        findings.append(f"{rel}:{line}: unquoted-name-cast-to-regclass")
                        break
                if re.match(r"\s*UPDATE\b", code, re.I) and re.search(r"\bLIMIT\b", code, re.I) and "(SELECT" not in code.upper():
                    findings.append(f"{rel}:{line}: update-has-no-limit-clause")
                if re.match(r"\s*TRUNCATE\b", code, re.I) and "," not in code and not re.search(r"\bCASCADE\b", code, re.I):
                    truncates.append(line)
                if REGCLASS_RESULT.search(code):
                    findings.append(f"{rel}:{line}: regclass-result-column-without-text-cast")
                if MISSING_SEMICOLON.search(code):
                    findings.append(f"{rel}:{line}: missing-semicolon-between-statements")
            if len(truncates) > 1:
                findings.append(f"{rel}:{truncates[0]}: separate-truncate-of-referencing-tables")
    return findings


def _unbalanced(sql: str) -> str | None:
    """Return a reason when quotes, dollar quotes or parentheses do not balance (comments and quoted text ignored)."""
    text = sql
    depth = 0
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if text.startswith("--", i):
            j = text.find("\n", i); i = n if j < 0 else j; continue
        if text.startswith("/*", i):
            j = text.find("*/", i)
            if j < 0:
                return "unterminated block comment"
            i = j + 2; continue
        if c == "'":
            j = i + 1
            while j < n and not (text[j] == "'" and text[j + 1: j + 2] != "'"):
                j += 2 if text[j] == "'" else 1
            if j >= n:
                return "unterminated string"
            i = j + 1; continue
        if c == '"':
            j = text.find('"', i + 1)
            if j < 0:
                return "unterminated quoted identifier"
            i = j + 1; continue
        if c == "$":
            m = re.match(r"\$(?:[A-Za-z_]\w*)?\$", text[i:])
            if m:
                end = text.find(m.group(0), i + len(m.group(0)))
                if end < 0:
                    return "unterminated dollar quote"
                i = end + len(m.group(0)); continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth < 0:
                return "closing parenthesis without an opening one"
        i += 1
    return "unclosed parenthesis" if depth else None


def _unterminated(sql: str) -> bool:
    """A block that uses semicolons must end every statement with one."""
    statements = _split_sql(sql)
    if not statements or ";" not in sql:
        return False
    return not statements[-1][0].rstrip().endswith(";") and bool(_strip_sql_comments(statements[-1][0]).strip())


def _skill_sql_blocks(root: Path) -> list[tuple[str, int, str]]:
    blocks = []
    for path in sorted(root.rglob("*.md")):
        text = path.read_text(encoding="utf-8")
        for m in SQL_FENCE.finditer(text):
            blocks.append((str(path.relative_to(root)), text.count("\n", 0, m.start(2)) + 1, m.group(2)))
    return blocks


def _block_problems(root: Path) -> list[str]:
    """Quotes, dollar quotes and parentheses must balance in every fenced sql block, and a block that uses semicolons ends with one."""
    problems = []
    for rel, line, body in _skill_sql_blocks(root):
        reason = _unbalanced(body)
        if reason:
            problems.append(f"{rel}:{line}: {reason}")
        if _unterminated(body):
            problems.append(f"{rel}:{line}: last statement has no semicolon")
    return problems


def test_the_skill_has_none_of_the_sql_patterns_that_failed_when_every_statement_was_run() -> None:
    assert scan_sql_runs(SKILL_DIR) == []
    assert _block_problems(SKILL_DIR) == []


def test_each_sql_run_rule_flags_its_pattern_in_a_temp_copy_and_only_there(tmp_path: Path) -> None:
    copy = tmp_path / "skill"
    shutil.copytree(SKILL_DIR, copy, ignore=shutil.ignore_patterns("__pycache__"))
    assert scan_sql_runs(copy) == [], "the copy must start clean so that every finding below is an injected one"
    target = copy / "references" / "shared" / "database-operations.md"
    before = target.read_text(encoding="utf-8")
    bad = (
        "\n```sql\nSELECT schemaname, tablename FROM pg_stat_user_tables;\n```\n"
        "\n```sql\nSELECT pg_total_relation_size(schemaname || '.' || relname) FROM pg_stat_user_tables;\n```\n"
        "\n```sql\nSELECT 'ANALYZE VERBOSE ' || schemaname || '.' || relname || ';' FROM pg_stat_user_tables;\n```\n"
        "\n```sql\nUPDATE orders SET amount_new = amount WHERE amount_new IS NULL LIMIT 10;\n```\n"
        "\n```sql\nTRUNCATE TABLE child_table;\nTRUNCATE TABLE parent_table;\n```\n"
        "\n```sql\nSELECT indrelid::regclass AS t FROM pg_index;\n```\n"
        "\n```sql\nSELECT * FROM users WHERE id::text = :id\n\nSELECT * FROM users WHERE id = :id::uuid\n```\n"
    )
    target.write_text(before + bad, encoding="utf-8")
    findings = scan_sql_runs(copy)
    rules = sorted(item.split(": ")[1] for item in findings)
    assert rules == sorted([
        "stat-view-has-no-tablename-column", "unquoted-name-cast-to-regclass", "unquoted-name-cast-to-regclass",
        "update-has-no-limit-clause", "separate-truncate-of-referencing-tables", "missing-semicolon-between-statements",
        "regclass-result-column-without-text-cast",
    ]), rules
    first_line = before.count("\n") + 1
    for item in findings:
        name, line, _ = item.split(":", 2)
        assert name.endswith("database-operations.md") and int(line) > first_line, item
    # the syntax check flags an unbalanced or unterminated block injected into the same copy
    assert _block_problems(copy) == []
    target.write_text(before + "\n```sql\nSELECT (1;\n```\n\n```sql\nSELECT 'a;\n```\n\n```sql\nSELECT 1;\nSELECT 2\n```\n", encoding="utf-8")
    reasons = sorted(item.split(": ", 1)[1] for item in _block_problems(copy))
    assert reasons == ["last statement has no semicolon", "unclosed parenthesis", "unterminated string"], reasons


# ---- pins for each fixed statement (substring present, old string absent)
def test_size_and_inventory_queries_use_relid_or_quoted_names_so_a_mixed_case_table_name_works() -> None:
    for rel in ("phases/assess/assess-analysis.md", "shared/discovery-queries.md"):
        text = _ref(rel)
        assert "pg_size_pretty(SUM(pg_total_relation_size(relid)))" in text, rel
        assert "pg_size_pretty(pg_total_relation_size(relid)) AS size" in text, rel
        assert "|| '.' || tablename" not in text and "|| '.' || relname" not in text, rel
    operations = _ref("shared/database-operations.md")
    assert "pg_total_relation_size(format('%I.%I', schemaname, tablename))" in operations
    assert "ON c.conrelid = t.relid AND c.contype = 'p'" in operations
    assert "SELECT schemaname, relname AS tablename, indexrelname AS indexname, idx_scan," in operations
    modernize = _ref("phases/modernize/modernize.md")
    assert "SELECT format('ANALYZE VERBOSE %I.%I;', schemaname, relname)" in modernize
    assert "'ANALYZE VERBOSE ' ||" not in modernize


def test_the_sequence_reset_generator_covers_serial_and_identity_columns_and_sets_is_called() -> None:
    text = _ref("shared/database-operations.md")
    assert "pg_get_serial_sequence(format('%I.%I', n.nspname, c.relname), a.attname)" in text
    assert "(SELECT max(%I) IS NOT NULL FROM %I.%I)" in text
    assert "column_default LIKE 'nextval%'" not in text


def test_the_shadow_column_batch_uses_a_sub_select_because_update_has_no_limit_clause() -> None:
    text = _ref("shared/aurora-pg-best-practices.md")
    assert "WHERE id IN (SELECT id FROM orders WHERE amount_new IS NULL LIMIT 10000);" in text
    assert "UPDATE has no LIMIT clause" in text
    assert "amount_new IS NULL LIMIT 10000;" not in text.replace("(SELECT id FROM orders WHERE amount_new IS NULL LIMIT 10000);", "")


def test_the_truncate_alternative_lists_every_table_in_one_command_and_gives_the_observation() -> None:
    text = _ref("shared/troubleshooting.md")
    assert "TRUNCATE TABLE child_table, parent_table;" in text
    assert "https://www.postgresql.org/docs/17/sql-truncate.html" in text
    assert "observed on PostgreSQL 17.12 on 2026-12-17" in text
    assert "truncate tables in reverse dependency order" not in text
    assert "Disable FK triggers via parameter group" not in text


def test_the_uuid_cast_options_say_what_the_plan_showed_and_every_statement_ends_with_a_semicolon() -> None:
    troubleshooting = _ref("shared/troubleshooting.md")
    assert "Option B casts the column, so the planner does not use the index on `id`" in troubleshooting
    assert "Option C casts the parameter, so the index stays usable" in troubleshooting
    assert "Options B and C may prevent index scans" not in troubleshooting
    pricing = _ref("shared/feature-mapping-vercel-dms-cost.md")
    assert "SELECT * FROM users WHERE id::text = :id;" in pricing and "SELECT * FROM users WHERE id = :id::uuid;" in pricing
    assert "(preserves index usage)" not in pricing


def test_the_edge_functions_query_is_guarded_and_the_absent_table_is_not_read_as_unused() -> None:
    for rel in ("shared/discovery-queries.md", "shared/feature-mapping-platform.md"):
        text = _ref(rel)
        assert "SELECT to_regclass('supabase_functions.functions')::text AS edge_functions_table;" in text, rel
        assert "did not exist, so a missing table does not show that Edge Functions are unused" in text, rel
        assert "observed on 2026-12-17" in text, rel
    assert "`list_edge_functions`" in _ref("shared/feature-mapping-platform.md")


def test_the_small_copy_schema_statement_skips_views_that_belong_to_an_extension() -> None:
    text = _ref(SMALL_COPY_MD)
    assert "WHERE d.classid = 'pg_class'::regclass AND d.objid = c.oid AND d.deptype = 'e')" in text
    assert "A view that belongs to an installed extension is skipped as well" in text


def test_queries_that_may_go_through_the_data_api_cast_a_regclass_result_to_text() -> None:
    assert "to_regclass('<schema>.awsdms_heartbeat')::text as heartbeat" in _ref(CUTOVER_MD)
    assert "UnsupportedResultException" in _ref(CUTOVER_MD) and "observed through `aws rds-data execute-statement` on Aurora PostgreSQL 17.11 on 2026-12-17" in _ref(CUTOVER_MD)
    assert "SELECT srrelid::regclass::text AS table_name, srsubstate" in _ref(MIGRATE_MD)
    assert "a.indrelid::regclass::text AS table_name" in _ref("shared/database-operations.md")
    for rel in ("shared/discovery-queries.md", "shared/feature-mapping-platform.md"):
        assert "to_regclass('supabase_functions.functions')::text AS edge_functions_table" in _ref(rel), rel


def test_the_small_copy_semicolon_sentence_gives_the_documentation_and_the_observation() -> None:
    text = _ref(SMALL_COPY_MD)
    assert "says not to include one" in text
    assert "was accepted in a test (observed through `aws rds-data` on Aurora PostgreSQL 17.11 on 2026-12-17)" in text
    assert "because the Data API rejects it" not in text


def test_the_publication_text_tells_the_agent_to_check_rolsuper_first() -> None:
    text = _ref(REPLICATION_MD)
    assert "SELECT rolsuper FROM pg_roles WHERE rolname = current_user;" in text
    assert "the role `postgres` was not a superuser" in text and "observed on 2026-12-17" in text
# ---------------------------------------------------------------------------- 9: route C dry run follow-up (FEAT-008)
TROUBLESHOOTING_MD = "shared/troubleshooting.md"
ROUTE_C_ID_PATTERNS = (re.compile(r"\bnat-0"), re.compile(r"\bsubnet-0"), re.compile(r"\bvpce-"), re.compile(r"\bvpc-0"), re.compile(r"\brtb-0"), re.compile(r"(?<![\d-])\d{12}(?![\d-])"))
def test_the_nat_route_check_guards_the_local_route_and_explains_an_empty_result() -> None:
    text = _ref(REPLICATION_MD)
    assert "Routes[?NatGatewayId && starts_with(NatGatewayId, 'nat-')].[DestinationCidrBlock,NatGatewayId]" in text
    assert "Routes[?starts_with(NatGatewayId" not in text
    assert "An empty result means the subnet has no NAT route" in text
def test_the_target_vpc_route_query_prints_the_nat_gateway_id() -> None:
    text = _ref(MOBILIZE_MD)
    assert "[GatewayId,NatGatewayId]" in text and "`nat-` ID" in text
    assert "Routes:Routes[?DestinationCidrBlock=='0.0.0.0/0'].GatewayId}" not in text
def test_the_secrets_manager_endpoint_has_a_create_command_a_dns_lookup_and_a_delete_command() -> None:
    text = _ref(REPLICATION_MD)
    assert "aws ec2 create-vpc-endpoint" in text and "com.amazonaws.<aws-region>.secretsmanager" in text
    assert "--subnet-ids <subnet-id-1> <subnet-id-2>" in text and "--private-dns-enabled" in text
    assert "because the DMS page above says the two sets must be the same" in text
    assert "DnsEntries[0].DnsName" in text and "aws ec2 delete-vpc-endpoints" in text
    assert "CHAP_VPC_Endpoints.html" in text
    assert "a target endpoint without the `secretsManagerEndpointOverride` attribute also connected" in text
    assert "so keep the instruction above" in text
def test_the_subnet_group_placeholders_are_neutral_and_the_nat_checklist_and_quotas_exist() -> None:
    text = _ref(REPLICATION_MD)
    group = _between(text, "aws dms create-replication-subnet-group", "```")
    assert "--subnet-ids <subnet-id-1> <subnet-id-2>" in group and "--tags Key=Project" in group and "<public-subnet-id" not in group
    for needle in ("<subnet-id-1> <subnet-id-2>` are the dual-stack public subnets for route A and the private subnets for route B2 and route C",
                   "The NAT gateway sits in a public subnet whose route table sends the default IPv4 route (the all-addresses destination) to an internet gateway", "It needs an Elastic IP",
                   "aws ec2 wait nat-gateway-available --nat-gateway-ids <nat-gateway-id>", "about 2 minutes", "L-F678F1CE", "VpcLimitExceeded", "internet gateways and Elastic IPs"):
        assert needle in text, needle
def test_the_grant_list_statement_is_the_observed_one_and_the_data_api_resume_is_covered() -> None:
    text = _ref(REPLICATION_MD)
    assert "This grant list has not been run end to end" not in text
    for needle in ("Observed on Aurora PostgreSQL 17.11 on 2026-12-16 through the Data API", "No data load ran through that user", "repeat the `GRANT USAGE, CREATE`",
                   "DatabaseResumingException", "every 20 seconds for up to 2 minutes"):
        assert needle in text, needle
def test_step_6_polls_with_terminal_values_an_interval_a_limit_and_the_failure_message() -> None:
    step = _between(_ref(REPLICATION_MD), "### Step 6: Test Endpoint Connections", "**Editing an endpoint invalidates")
    for needle in ("every 30 seconds, for at most 10 minutes", "`successful` and `failed`", "LastFailureMessage", "sleep 30", "seq 1 20", "[ \"$S\" = \"failed\" ]", "Network is unreachable"):
        assert needle in step, needle
def test_the_orderable_check_removes_duplicates() -> None:
    check = _between(_ref(REPLICATION_MD), "aws dms describe-orderable-replication-instances", "```")
    assert "| sort -u" in check
def test_troubleshooting_names_the_ipv6_only_source_message_without_blaming_the_nat_gateway() -> None:
    section = _between(_ref(TROUBLESHOOTING_MD), "### DMS Endpoint Connection Failures", "### DMS `create-endpoint` fails")
    assert "Network is unreachable" in section and "IPv6 address only" in section
    assert "does not isolate a NAT gateway as the cause" in section and "DMS 3.5.4" in section
def test_route_c_status_is_one_dated_statement_in_every_place_and_never_says_tested_by_us() -> None:
    for rel in (PREREQ, MOBILIZE_MD, REPLICATION_MD):
        text = _ref(rel)
        assert "we have not tested" not in text and "not tested by us" not in text and "we have not run this route" not in text, rel
        assert "stand-in source" in text and "2026-12-16" in text, rel
    cell = next(row for row in _facts_table_rows()[2:] if row[0].startswith("Route C"))[6]
    assert "Dry-run checks on 2026-12-16 with a stand-in source (DMS 3.5.4, Aurora PostgreSQL 17.11) covered the network design and the commands only" in cell
    assert "Step 6 connection tests" in cell and "[reported]" in cell
    for phrase in ("not proved", "not tested", "tested in this project", "no connection to a Supabase host"):
        assert phrase not in cell, phrase
    for rel in (PREREQ, MOBILIZE_MD, REPLICATION_MD):
        assert "no connection to a Supabase host" not in _ref(rel), rel
def test_no_skill_file_carries_a_route_c_dry_run_resource_id() -> None:
    files = [REFS / rel for rel in (PREREQ, MOBILIZE_MD, REPLICATION_MD, TROUBLESHOOTING_MD, "shared/strategy-reference.md")]
    offenders = [(p.name, pattern.pattern) for p in files for pattern in ROUTE_C_ID_PATTERNS if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []
    for p in files[:3]:
        assert "stand-in source" in p.read_text(encoding="utf-8"), p.name
# ---------------------------------------------------------------------------- 10: user decisions (A-09, A-10, B-10, no-primary-key condition)
import importlib.util  # noqa: E402

_PLAN_FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate"
_PLAN_INPUTS = ("source-inventory.json", "preferences.json", "cost-estimate.json", "decision-summary.md", ".phase-status.json")


def _load_script(name: str, filename: str):
    spec = importlib.util.spec_from_file_location(name, SKILL_DIR / "scripts" / filename)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


_render = _load_script("fix_round_plan_renderer", "render-supabase-migration-plan.py")
_check = _load_script("fix_round_plan_validator", "validate-supabase-migration-plan.py")


def _stage_plan(tmp_path: Path, name: str = "case", source: str = "after-plan-saved") -> Path:
    target = tmp_path / name
    target.mkdir()
    for item in _PLAN_INPUTS:
        shutil.copy2(_PLAN_FIXTURES / source / item, target / item)
    return target


def _edit_json(directory: Path, name: str, change) -> None:
    path = directory / name
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def _render_and_validate(directory: Path, mode: str = "decision") -> list[str]:
    assert _render.main(["--mode", mode, "--migration-dir", str(directory)]) == 0
    return _check.validate(directory / "migration-plan.html", mode, directory)


def _auth_state(directory: Path, calls: object, intent: object) -> None:
    _edit_json(directory, "source-inventory.json", lambda d: d["application"].__setitem__("uses_supabase_auth_calls", calls))
    _edit_json(directory, "preferences.json", lambda d: d["features"]["auth"].__setitem__("intent", intent))


AUTH_OPEN_ITEM = "Auth: decision needed, no sign-in in the app."


def test_a09_a_silent_auth_answer_with_no_sign_in_calls_shows_decision_needed_and_plans_no_cognito_work(tmp_path: Path) -> None:
    d = _stage_plan(tmp_path)
    _auth_state(d, False, None)
    assert _render_and_validate(d) == []
    md = (d / "migration-plan.md").read_text(encoding="utf-8")
    assert "| Auth | Yes | Not yet decided | None until you decide (no sign-in in the app) | Decision needed |" in md
    assert AUTH_OPEN_ITEM in md
    assert "Auth replacements not started" not in md and "Plan the Amazon Cognito work" not in md
    assert "The Amazon Cognito replacement has not started" not in md


def test_a09_the_old_state_is_unchanged_when_the_app_has_sign_in_calls_or_the_source_was_not_read(tmp_path: Path) -> None:
    for calls in (True, None):
        d = _stage_plan(tmp_path, f"calls-{calls}")
        _auth_state(d, calls, None)
        assert _render_and_validate(d) == []
        md = (d / "migration-plan.md").read_text(encoding="utf-8")
        assert "| Auth | Yes | Not yet decided | Amazon Cognito | Not started |" in md, calls
        assert AUTH_OPEN_ITEM not in md, calls
        assert "Auth replacements not started" in md or "replacements have not started" in md or "replacement has not started" in md, calls
    silent = _stage_plan(tmp_path, "silent")
    _auth_state(silent, False, None)
    assert _render_and_validate(silent) == []
    assert AUTH_OPEN_ITEM in (silent / "migration-plan.md").read_text(encoding="utf-8")


def test_a09_the_explicit_option_keeps_the_existing_record_and_shows_no_open_decision(tmp_path: Path) -> None:
    d = _stage_plan(tmp_path)
    _auth_state(d, False, "keep_on_supabase")
    assert _render_and_validate(d) == []
    md = (d / "migration-plan.md").read_text(encoding="utf-8")
    assert "| Auth | Yes | Keep on Supabase | None (stays on Supabase) | Out of scope |" in md
    assert AUTH_OPEN_ITEM not in md and "Decision needed |" not in md.split("| Auth |", 1)[1].split("\n", 1)[0]
    silent = _stage_plan(tmp_path, "silent")
    _auth_state(silent, False, None)
    assert _render_and_validate(silent) == []
    assert AUTH_OPEN_ITEM in (silent / "migration-plan.md").read_text(encoding="utf-8")


def test_a09_the_validator_rejects_a_plan_that_still_recommends_cognito_work_in_the_silent_state(tmp_path: Path) -> None:
    d = _stage_plan(tmp_path)
    assert _render_and_validate(d) == []
    _auth_state(d, False, None)
    errors = _check.validate(d / "migration-plan.html", "decision", d)
    joined = "\n".join(errors)
    assert 'feature-audit "Auth" Status must be "Decision needed"' in joined
    assert 'exec-assumptions must carry the open item "Auth: decision needed, no sign-in in the app"' in joined


def test_a09_the_validator_rejects_a_not_started_auth_risk_row_in_the_silent_state(tmp_path: Path) -> None:
    d = _stage_plan(tmp_path)
    _auth_state(d, True, None)
    assert _render_and_validate(d) == []
    _auth_state(d, False, None)
    errors = "\n".join(_check.validate(d / "migration-plan.html", "decision", d))
    assert "must not list an Auth replacement as not started" in errors


def test_a09_the_catalog_and_template_state_the_default_and_the_option() -> None:
    q16 = next(line for line in _ref("shared/intake-catalog.md").splitlines() if line.startswith("| Q16 |"))
    for needle in ('the explicit option "no replacement needed (no sign-in in the app)"', "features.auth.intent` stays null",
                   '"Auth: decision needed, no sign-in in the app"', "lists no Cognito work for Auth"):
        assert needle in q16, needle
    template = _ref("shared/report-template.md")
    for needle in ("None until you decide (no sign-in in the app)", "Auth: decision needed, no sign-in in the app.", 'no "Auth replacements not started" row'):
        assert needle in template, needle
    assert "the Q16 row of the Assumption Sheet carries the same words" in _ref("shared/auth-comparison.md")


def _ipv6_online_dms(directory: Path, route: object = None) -> None:
    _edit_json(directory, "source-inventory.json", lambda d: d["connectivity"].update(ipv4=False, ipv6=True, ipv6_only=True))

    def prefs(d: dict) -> None:
        d["decisions"]["path"] = "online-dms"
        if route is not None:
            d["decisions"]["network_route"] = route

    _edit_json(directory, "preferences.json", prefs)


PUBLIC_INSTANCE = ("the DMS replication instance will have a public address, because it must reach an IPv6-only source. "
                   "You are asked before it is created. Aurora stays private.")


def _network_text(directory: Path) -> str:
    md = (directory / "migration-plan.md").read_text(encoding="utf-8")
    return md.split("## 6.", 1)[1].split("\n## ", 1)[0] if "## 6." in md else md


@pytest.mark.parametrize("route, expected", [
    (None, "If you choose Route A, " + PUBLIC_INSTANCE + " Route B2 (a relay host you operate) and Route C (the IPv4 add-on with a NAT gateway) keep the replication instance private."),
    ("undecided", "If you choose Route A, " + PUBLIC_INSTANCE),
    ("public_dual_stack", "Route A: " + PUBLIC_INSTANCE),
])
def test_a10_the_network_section_carries_the_public_instance_sentence_for_an_ipv6_only_online_dms_plan(tmp_path: Path, route: object, expected: str) -> None:
    d = _stage_plan(tmp_path)
    _ipv6_online_dms(d, route)
    assert _render_and_validate(d) == []
    html = (d / "migration-plan.html").read_text(encoding="utf-8")
    assert expected.replace("&", "&amp;") in html.replace("\n", " ")
    assert expected in (d / "migration-plan.md").read_text(encoding="utf-8").replace("\n", " ")


@pytest.mark.parametrize("route", ["private_relay", "private_nat"])
def test_a10_the_sentence_is_left_out_when_the_user_chose_a_private_route(tmp_path: Path, route: str) -> None:
    d = _stage_plan(tmp_path)
    _ipv6_online_dms(d, route)
    assert _render_and_validate(d) == []
    assert "public address, because it must reach an IPv6-only source" not in (d / "migration-plan.md").read_text(encoding="utf-8")
    offered = _stage_plan(tmp_path, "offered")
    _ipv6_online_dms(offered, "public_dual_stack")
    assert _render_and_validate(offered) == []
    assert "public address, because it must reach an IPv6-only source" in (offered / "migration-plan.md").read_text(encoding="utf-8")


def test_a10_the_sentence_is_left_out_for_other_paths_and_for_sources_that_are_not_ipv6_only(tmp_path: Path) -> None:
    plain = _stage_plan(tmp_path, "plain")
    assert _render_and_validate(plain) == []
    assert "public address, because it must reach" not in (plain / "migration-plan.md").read_text(encoding="utf-8")
    native = _stage_plan(tmp_path, "native")
    _edit_json(native, "source-inventory.json", lambda d: d["connectivity"].update(ipv4=False, ipv6=True, ipv6_only=True))
    _edit_json(native, "preferences.json", lambda d: d["decisions"].update(path="online-native-replication"))
    assert _render_and_validate(native) == []
    assert "public address, because it must reach" not in (native / "migration-plan.md").read_text(encoding="utf-8")
    online = _stage_plan(tmp_path, "online")
    _ipv6_online_dms(online)
    assert _render_and_validate(online) == []
    assert "public address, because it must reach" in (online / "migration-plan.md").read_text(encoding="utf-8")


def test_a10_the_validator_requires_the_sentence_and_rejects_an_unknown_route(tmp_path: Path) -> None:
    d = _stage_plan(tmp_path)
    _ipv6_online_dms(d, "private_relay")
    assert _render_and_validate(d) == []
    _edit_json(d, "preferences.json", lambda x: x["decisions"].update(network_route="public_dual_stack"))
    errors = "\n".join(_check.validate(d / "migration-plan.html", "decision", d))
    assert "network-plan must say that the DMS replication instance will have a public address on Route A" in errors
    _edit_json(d, "preferences.json", lambda x: x["decisions"].update(network_route="somewhere_else"))
    assert "decisions.network_route must be one of" in "\n".join(_check.validate(d / "migration-plan.html", "decision", d))


def test_a10_the_template_and_catalog_document_the_sentence_and_the_key() -> None:
    template = _ref("shared/report-template.md")
    assert "Route A: the DMS replication instance will have a public address, because it must reach an IPv6-only source. You are asked before it is created. Aurora stays private." in template
    assert "If you choose Route A, the DMS replication instance will have a public address" in template
    assert "`decisions.network_route`" in template and "`private_relay` or `private_nat` the sentence is left out" in template
    catalog = _ref("shared/intake-catalog.md")
    assert '"network_route": "public_dual_stack|private_relay|private_nat|undecided"' in catalog
    assert "That sentence does not replace this consent" in _ref("shared/prerequisites-and-connectivity.md")


def test_b10_replication_parameters_are_read_first_and_changed_only_after_the_user_agrees() -> None:
    prereq = _ref("shared/prerequisites-and-connectivity.md")
    section = _between(prereq, "### Replication Parameters (Supabase CLI)", "### Supabase Connection Details")
    for needle in ("Read first, ask second, change last", "slots_in_use", "free disk", "Never restart a live project without the user's agreement",
                   "fewer than the number the migration will use", "plus one spare", "Keep `max_slot_wal_keep_size` below the free disk",
                   "max_replication_slots=<n>", "max_slot_wal_keep_size=<size below the free disk>"):
        assert needle in section, needle
    assert "max_replication_slots=10" not in section and "max_slot_wal_keep_size=4GB" not in section
    replication = _between(_ref("phases/mobilize/mobilize-replication.md"), "### Replication Parameters", "### Verify Source Configuration")
    for needle in ("Show the user the current values before any change", "Never restart a live project without the user's agreement",
                   "Keep `max_slot_wal_keep_size` below the free disk", "fewer than the migration will use plus one spare"):
        assert needle in replication, needle
    assert "max_replication_slots = 10" not in replication and "max_slot_wal_keep_size = 4GB" not in replication


def test_b10_no_supabase_source_block_presents_ten_slots_and_four_gigabytes_as_unconditional() -> None:
    for rel in ("shared/strategy-reference.md", "shared/feature-mapping-platform.md", "shared/prerequisites-and-connectivity.md"):
        text = _ref(rel)
        assert "max_replication_slots=10" not in text, rel
        assert "max_slot_wal_keep_size=4GB" not in text, rel
        assert "Should be 10" not in text, rel
    assert "after the user agrees to the value" in _ref("shared/prerequisites-and-connectivity.md")


def test_the_no_primary_key_condition_no_longer_says_those_tables_use_dms() -> None:
    old = "instead of native replication"
    offenders = [str(p.relative_to(PLUGIN_ROOT)) for root in (PLUGIN_ROOT / "fixtures", PLUGIN_ROOT / "tests" / "data")
                 for p in root.rglob("*") if p.is_file() and p.suffix in (".json", ".md", ".html") and old in p.read_text(encoding="utf-8")]
    assert offenders == []
    prefs = json.loads((_PLAN_FIXTURES / "after-plan-saved" / "preferences.json").read_text(encoding="utf-8"))
    assert "2 tables have no primary key (audit_log, event_queue), so they are handled offline at cutover" in prefs["decisions"]["plan_verdict"]["conditions"]


def test_the_checked_in_plan_pair_and_a_fresh_render_carry_the_reworded_condition(tmp_path: Path) -> None:
    sentence = "2 tables have no primary key (audit_log, event_queue), so they are handled offline at cutover"
    for name in ("migration-plan.md", "migration-plan.html"):
        assert sentence in (_PLAN_FIXTURES / "after-plan-saved" / name).read_text(encoding="utf-8"), name
    d = _stage_plan(tmp_path)
    assert _render_and_validate(d) == []
    assert sentence in (d / "migration-plan.md").read_text(encoding="utf-8")


def test_the_public_flag_text_states_the_documented_fact_and_not_a_claim_about_aws() -> None:
    for rel in ("shared/prerequisites-and-connectivity.md", "phases/mobilize/mobilize-replication.md", "shared/behavioral-rules.md"):
        text = _ref(rel)
        assert "A setting that cannot be changed after creation" not in text, rel
        assert not re.search(r"--publicly-accessible\W+CANNOT be changed", text), rel
        assert "The setting cannot be changed after creation" not in text, rel
        assert "API_ModifyReplicationInstance.html" in text or "lists no PubliclyAccessible" in text, rel
# ---------------------------------------------------------------------------- 11: no table without a primary key goes to DMS in a rendered plan
_NO_PK_TO_DMS = re.compile(r"(?:without a primary key|no primary key)[^.|\n]*\bDMS\b|\bDMS\b[^.|\n]*(?:without a primary key|no primary key)", re.I)
def _conflicting_dms_sentences(text: str) -> list[str]:
    pieces = re.split(r"(?<=[.!?])\s+|\n+|\|", text)
    return [p.strip() for p in pieces if _NO_PK_TO_DMS.search(p) and "offline" not in p.lower() and "not " not in p.lower()]
@pytest.mark.parametrize("path", ["online-dms", "hybrid"])
def test_a_rendered_plan_never_sends_a_table_without_a_primary_key_to_dms(tmp_path: Path, path: str) -> None:
    d = _stage_plan(tmp_path, path)
    _edit_json(d, "preferences.json", lambda x: x["decisions"].update(path=path))
    assert _render_and_validate(d) == []
    md = (d / "migration-plan.md").read_text(encoding="utf-8")
    assert "Carry them with DMS" not in md and "Carry both tables with DMS" not in md
    assert "Add a primary key, migrate these tables offline during cutover, or set REPLICA IDENTITY FULL on low-throughput tables, then compare their row counts after the copy" in md
    assert _conflicting_dms_sentences(md) == []
    if path == "hybrid":
        assert "Tables without a primary key are copied offline at cutover." in md
def test_the_checked_in_hybrid_plan_files_and_decision_fixtures_carry_the_offline_rule() -> None:
    for name in ("migration-plan.md", "migration-plan.html", "decision-summary.md"):
        text = (_PLAN_FIXTURES / "after-plan-saved" / name).read_text(encoding="utf-8")
        assert _conflicting_dms_sentences(text) == [], name
        assert "Carry both tables with DMS" not in text and "so native replication cannot carry them" not in text, name
        assert "copied offline at cutover" in text, name
    offenders = [str(p.relative_to(PLUGIN_ROOT)) for root in (PLUGIN_ROOT / "fixtures", PLUGIN_ROOT / "tests" / "data")
                 for p in root.rglob("preferences.json") if "DMS for the rest" in p.read_text(encoding="utf-8")]
    assert offenders == []
def test_the_renderer_and_the_validator_hold_no_dms_for_no_primary_key_text() -> None:
    for name in ("render-supabase-migration-plan.py", "validate-supabase-migration-plan.py"):
        text = (SKILL_DIR / "scripts" / name).read_text(encoding="utf-8")
        assert "Carry them with DMS" not in text and "and the rest use DMS" not in text, name
# ---------------------------------------------------------------------------- 12: the two leftover no-primary-key places
_ONLINE_DMS_WITH_NO_PK = ("Tables with a primary key are carried by AWS DMS with change data capture. "
                          "Tables without a primary key are copied offline at cutover.")
def _online_dms_plan(tmp_path: Path, tables_without_pk: list | None = None) -> Path:
    d = _stage_plan(tmp_path, "online-dms")
    _edit_json(d, "preferences.json", lambda x: x["decisions"].update(path="online-dms"))
    if tables_without_pk is not None:
        _edit_json(d, "source-inventory.json", lambda x: x.update(tables_without_pk=tables_without_pk))
    return d
def test_an_online_dms_plan_with_tables_without_a_primary_key_says_they_are_copied_offline(tmp_path: Path) -> None:
    d = _online_dms_plan(tmp_path)
    assert _render_and_validate(d) == []
    for name in ("migration-plan.md", "migration-plan.html"):
        text = (d / name).read_text(encoding="utf-8")
        text = re.sub(r"\*\*|</?strong>", "", text)
        assert _ONLINE_DMS_WITH_NO_PK in text, name
        assert "Tables are carried by AWS DMS with change data capture." not in text, name
        assert _conflicting_dms_sentences(text) == [], name
def test_an_online_dms_plan_with_a_primary_key_on_every_table_keeps_the_plain_sentence(tmp_path: Path) -> None:
    d = _online_dms_plan(tmp_path, tables_without_pk=[])
    assert _render_and_validate(d) == []
    md = (d / "migration-plan.md").read_text(encoding="utf-8")
    assert "Every table has a primary key. Tables are carried by AWS DMS with change data capture." in md
    assert "Tables without a primary key are copied offline at cutover." not in md
def test_the_small_copy_path_does_not_send_a_table_without_a_primary_key_to_dms() -> None:
    text = _ref(SMALL_COPY_MD)
    offenders = [s for s in _sentences(text) if re.search(r"primary key", s, re.I) and re.search(r"or DMS\b|use DMS|\bDMS for\b", s)]
    assert offenders == []
    rule = next(line for line in text.splitlines() if line.startswith("- A table without a primary key is out of scope"))
    assert "refuse and use the bastion path, where `pg_dump` and `pg_restore` copy every table while writes are stopped" in rule
    assert "no CDC, so it has no UPDATE or DELETE stream to lose" in rule
    assert "Do not send the table to a DMS CDC task as it is" in rule
    assert "AWS DMS ignores UPDATE and DELETE operations during CDC" in rule
    assert "CHAP_Source.PostgreSQL.html" in rule
    assert "add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover" in rule
    assert "A table without a primary key goes to the bastion path only (section 8)" in text
# ---------------------------------------------------------------------------- 13: the aws-core secret hook note
_SECRET_CMD = "aws secretsmanager get-secret-value"
_HOOK_NOTE_START = "   Note on the `aws-core` secret hook "
_HOOK_POINTER = "If the `aws-core` secret hook denies the command below, follow the note under rule 1 in `references/shared/behavioral-rules.md`."
_SECRET_CMD_FILES = {"shared/aurora-pg-best-practices.md": 1, "shared/prerequisites-and-connectivity.md": 2, "shared/troubleshooting.md": 1,
                     "shared/auth-comparison.md": 1, "phases/mobilize/mobilize-target.md": 2}


def _hook_note() -> str:
    lines = _ref("shared/behavioral-rules.md").splitlines()
    notes = [line for line in lines if line.startswith(_HOOK_NOTE_START)]
    assert len(notes) == 1
    assert lines[lines.index(notes[0]) - 1].startswith("1. **NEVER display passwords or secrets in terminal output.**")
    return notes[0]


def test_the_behavioral_rules_note_names_the_aws_core_hook_the_command_and_what_the_agent_does() -> None:
    note = _hook_note()
    for text in ("when the `aws-core` plugin is installed", "its secret-safety hook denies `" + _SECRET_CMD + "`",
                 "observed on origin/main 2811a318 on 2026-12-18", "plugins/aws-core/hooks.json",
                 "plugins/aws-core/com.anthropic.claude-code/hooks/secret-safety.py", "may therefore be blocked",
                 "ask the user to run the command in their own terminal (the secret value stays out of your context)",
                 "or to approve it according to their hook setup", "Never work around the hook."):
        assert text in note, text
    assert not re.search(r"\bcannot\b|\bbug\b|AWS limitation|customer", note, re.I)


def test_every_place_that_runs_the_command_is_named_in_the_note_and_loaded_after_the_rules_file() -> None:
    note = _hook_note()
    found: dict[str, int] = {}
    for path in _skill_text_files():
        rel = path.relative_to(REFS).as_posix() if REFS in path.parents else path.name
        count = sum(1 for line in path.read_text(encoding="utf-8").splitlines() if _SECRET_CMD in line)
        if count and rel not in ("shared/behavioral-rules.md", SMALL_COPY_MD):
            found[rel] = count
    assert found == _SECRET_CMD_FILES
    for rel in _SECRET_CMD_FILES:
        assert "`" + Path(rel).name + "`" in note, rel
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert re.search(r"\| Always, first \| `references/shared/behavioral-rules\.md` \| Before any phase \|", skill)


def test_the_first_command_in_the_connection_and_the_bastion_steps_carries_the_pointer_and_small_copy_stays_consistent() -> None:
    for rel in ("shared/prerequisites-and-connectivity.md", "phases/mobilize/mobilize-target.md"):
        text = _ref(rel)
        assert text.count(_HOOK_POINTER) == 1, rel
        assert text.index(_HOOK_POINTER) < text.index(_SECRET_CMD), rel
    assert "`migrate-small-copy.md` (section 2) never calls the command" in _hook_note()
    assert "- Never call `" + _SECRET_CMD + "`" in _ref(SMALL_COPY_MD)
