"""Contract tests for the DMS setup text of the supabase-to-aws skill.

The DMS create commands live once, in mobilize-replication.md under "AWS DMS Setup (Fallback Path)".
These tests pin the shape of that section (secrets, IAM role, security group, instance, endpoints,
connection tests, timing table) and that no other skill file carries a diverging copy of a command.

Each test names the item of the DMS path fixes it pins. Negative controls at the end show that the
checkers flag the defects they exist for.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
REFS = SKILL_DIR / "references"
REPLICATION = "phases/mobilize/mobilize-replication.md"

FENCE = re.compile(r"```(\w*)\n(.*?)```", re.S)
PLACEHOLDER = re.compile(r"<[^<>\n]+>")


def _ref(rel: str) -> str:
    return (REFS / rel).read_text(encoding="utf-8")


def _all_ref_files() -> list[Path]:
    return sorted(REFS.rglob("*.md"))


def _dms_setup() -> str:
    """From the DMS Setup heading to the Pilot Migration heading (includes DMS Validation Setup)."""
    text = _ref(REPLICATION)
    assert "## AWS DMS Setup (Fallback Path)" in text
    return text.split("## AWS DMS Setup (Fallback Path)")[1].split("\n## Pilot Migration")[0]


def _setup_only() -> str:
    return _dms_setup().split("\n## DMS Validation Setup")[0]


def _blocks(text: str) -> list[tuple[str, str]]:
    return [(m.group(1), m.group(2)) for m in FENCE.finditer(text)]


def _all_blocks() -> list[tuple[Path, str, str]]:
    out = []
    for path in _all_ref_files():
        for lang, body in _blocks(path.read_text(encoding="utf-8")):
            out.append((path, lang, body))
    return out


def _create_endpoint_blocks() -> list[tuple[Path, str]]:
    return [(p, b) for p, _l, b in _all_blocks() if "aws dms create-endpoint" in b]


def _step(text: str, heading: str) -> str:
    assert heading in text, heading
    return text.split(heading)[1].split("\n### ")[0].split("\n## ")[0]


# ------------------------------------------------------------------ item 1: one instance command
def _instance_blocks() -> list[tuple[Path, str]]:
    return [(p, b) for p, _l, b in _all_blocks() if "aws dms create-replication-instance" in b]


def _route_a_and_b() -> tuple[str, str]:
    hits = _instance_blocks()
    assert len(hits) == 2, [str(p.relative_to(REFS)) for p, _ in hits]
    assert all(path == REFS / REPLICATION for path, _ in hits)
    route_a = [b for _p, b in hits if "--no-publicly-accessible" not in b]
    route_b = [b for _p, b in hits if "--no-publicly-accessible" in b]
    assert len(route_a) == 1 and len(route_b) == 1
    return route_a[0], route_b[0]


def test_two_replication_instance_commands_one_per_route_and_the_live_proven_one_is_unchanged() -> None:
    """Route A (IPv6-only source) is the public recipe. Route C (IPv4-reachable source, NAT gateway) is the private one. Route B2 reuses the route C command with --network-type DUAL and has no command of its own."""
    route_a, route_b = _route_a_and_b()
    assert "--network-type DUAL" in route_a and "--publicly-accessible" in route_a
    assert "--no-publicly-accessible" in route_b and "--network-type" not in route_b
    assert "--publicly-accessible" not in route_b
    for block in (route_a, route_b):
        assert "--no-multi-az" in block and "--vpc-security-group-ids" in block
        assert "--allocated-storage" in block and "--replication-subnet-group-identifier" in block
        assert "--replication-instance-class <instance-class>" in block and "--engine-version <engine-version>" in block
        assert "delete-replication-instance" in block


def test_the_two_instance_commands_differ_only_in_the_access_and_network_lines() -> None:
    """No drift: after the access and network flags are dropped the two commands are the same text."""
    route_a, route_b = _route_a_and_b()

    def core(block: str) -> list[str]:
        return [
            line for line in block.splitlines()
            if "publicly-accessible" not in line and "--network-type" not in line and not line.lstrip().startswith("#")
        ]

    assert core(route_a) == core(route_b)


def test_every_instance_command_names_one_public_access_flag() -> None:
    """The API default is a public instance, so a command without a flag would expose the instance silently."""
    for _path, block in _instance_blocks():
        flags = re.findall(r"--(?:no-)?publicly-accessible", block)
        assert len(flags) == 1, flags


def test_no_lowercase_network_type_dual_remains() -> None:
    for path in _all_ref_files():
        assert not re.search(r"--network-type dual\b", path.read_text(encoding="utf-8")), path.name


def test_prerequisites_points_to_the_dms_setup_instead_of_copying_the_command() -> None:
    text = _ref("shared/prerequisites-and-connectivity.md")
    assert "mobilize-replication.md" in text and "Step 3b" in text
    assert "aws dms create-replication-instance" not in text
    assert "modify-replication-instance" in text and "--network-type DUAL" in text
    assert "lists no PubliclyAccessible\n  parameter" in text and "treat --publicly-accessible as fixed when the instance" in text


# ------------------------------------------------------------------ item 2: sizing
def test_instance_class_is_a_placeholder_and_the_sizing_table_names_the_sample() -> None:
    step = _step(_setup_only(), "### Step 3b: Create DMS Replication Instance")
    assert "--replication-instance-class <instance-class>" in step
    assert "describe-orderable-replication-instances" in step
    assert "--engine-version <engine-version>" in step
    table = [line for line in step.splitlines() if line.startswith("|")]
    assert len(table) >= 4
    assert "`dms.t3.small`" in "\n".join(table)
    assert "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.Types.html" in step
    assert "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.SizingReplicationInstance.html" in step


def test_rejected_class_is_named_once_and_no_stale_sample_class_remains() -> None:
    lines = []
    for path in _all_ref_files():
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "dms.t3.micro" in line or "dms.r5.large" in line:
                lines.append((path.name, number, line))
    assert len(lines) == 1, lines
    assert "Invalid ReplicationInstance class" in lines[0][2]
    assert lines[0][0] == "mobilize-replication.md"


def test_consent_example_uses_placeholders() -> None:
    rules = _ref("shared/behavioral-rules.md")
    assert "<instance-class>, <gb> GB storage" in rules
    assert "mobilize-replication.md" in rules.split("create all resources with correct settings")[1].split("\n\n")[0]


def test_cost_figures_follow_the_sample_class_and_cite_the_price_list() -> None:
    mobilize = _ref("phases/mobilize/mobilize.md")
    assert "The DMS cost is compute only: `dms.t3.small`" in mobilize
    assert "pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSDatabaseMigrationSvc" in mobilize
    assert "0.0372" in mobilize and "https://aws.amazon.com/dms/pricing/" in mobilize
    # the cost table moved into the one neutral facts table in prerequisites-and-connectivity.md
    strategy = _ref("shared/strategy-reference.md")
    facts = _ref("shared/prerequisites-and-connectivity.md").split("## Connectivity Routes: Facts")[1].split("### Consent before a public setting")[0]
    assert "$0.0372 per hour, about $27.16 per month" in facts and "Connectivity Routes: Facts" in mobilize and "Connectivity Routes: Facts" in strategy
    assert "~$3" not in mobilize and "~$3" not in strategy


# ------------------------------------------------------------------ item 3: security group
def test_security_group_recipe_is_present() -> None:
    step = _step(_setup_only(), "### Step 3a: Create the Security Group for the Replication Instance")
    for needle in (
        "create-security-group", "authorize-security-group-ingress", "--source-group", "5432", "no inbound",
        "--group-id <aurora-sg-id>", "describe-security-groups", "IpPermissionsEgress",
        "https://docs.aws.amazon.com/vpc/latest/userguide/security-group-rules.html",
    ):
        assert needle in step, needle


# ------------------------------------------------------------------ item 4: secrets
def test_secrets_recipe_explains_the_secret_format_and_the_rotation_caveat() -> None:
    step = _step(_setup_only(), "### Step 1: Create Secrets in AWS Secrets Manager")
    for needle in (
        "SecretsManagerSecretId", "SecretsManagerAccessRoleArn", "InvalidParameterCombinationException",
        "InvalidParameterValueException", "--database-name", "MasterUserSecret", "rotat",
        "`username`, `password`, `host` and `port`", "dedicated migration user", "read -s",
        "GRANT SET ON PARAMETER session_replication_role",
    ):
        assert needle in step, needle
    assert "security_iam_secretsmanager.html" in step
    assert "never from chat" in step
    assert "No data load ran through that user" in step


def test_no_create_endpoint_block_carries_plaintext_credentials_or_secrets_flags() -> None:
    blocks = _create_endpoint_blocks()
    assert len(blocks) == 2, [str(p.relative_to(REFS)) for p, _ in blocks]
    for path, block in blocks:
        for flag in ("--password", "--server-name", "--username", "--port"):
            assert flag not in block, (path.name, flag)
        assert "--secrets-manager-secret-id" not in block and "--secrets-manager-access-role-arn" not in block
        assert "--postgre-sql-settings file://" in block, path.name
        assert "--database-name" in block and "--ssl-mode require" in block
        if "--endpoint-type source" in block:
            assert "mapBooleanAsBoolean=true" in block
        else:
            assert "mapBooleanAsBoolean" not in block


def test_secrets_flags_are_never_shown_as_a_working_command() -> None:
    for path, lang, body in _all_blocks():
        if lang == "bash":
            assert "--secrets-manager-secret-id" not in body, path.name


def test_cluster_managed_secret_cannot_be_the_endpoint_secret() -> None:
    text = _ref("shared/prerequisites-and-connectivity.md")
    block = text.split("### DMS Endpoint SSL Configuration")[1].split("### DMS FK Handling")[0]
    assert "cannot be passed as `SecretsManagerSecretId`" in block
    assert "Step 1" in block and "mobilize-replication.md" in block
    assert "file://" in block


# ------------------------------------------------------------------ item 5: IAM role
def test_iam_role_recipe() -> None:
    step = _step(_setup_only(), "### Step 1b: Create the IAM Role That Lets DMS Read the Secrets")
    for needle in (
        "aws iam create-role", "put-role-policy", "dms.<region>.amazonaws.com", "dms.amazonaws.com",
        "secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret", "exactly the two secrets",
        "kms:Decrypt", "customer-managed", "secretsManagerEndpointOverride", "iam:PassRole",
        "delete-role-policy", "delete-role ",
    ):
        assert needle in step, needle
    assert "The AWS documentation names only the regional principal" in step
    assert "security_iam_secretsmanager.html" in step


def test_dms_setup_has_no_real_identifiers() -> None:
    text = _dms_setup()
    assert not re.search(r"(?<!\d)\d{12}(?!\d)", text)
    assert "arn:aws" not in text
    assert not re.search(r"(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])", text)
    assert not re.search(r"\b[a-z]{20}\.supabase\.co", text)
    assert not re.search(r"\b(?:vpc|subnet|sg|igw|eigw)-[0-9a-f]{8,}", text)


# ------------------------------------------------------------------ item 6: JSON settings files
def test_every_json_block_parses_and_the_target_settings_carry_the_bypass() -> None:
    blocks = [body for lang, body in _blocks(_dms_setup()) if lang == "json"]
    assert len(blocks) >= 5
    parsed = [json.loads(PLACEHOLDER.sub("x", body)) for body in blocks]
    target = [p for p in parsed if "AfterConnectScript" in p]
    assert len(target) == 1
    assert target[0]["AfterConnectScript"] == "SET session_replication_role = 'replica';"
    assert target[0]["SecretsManagerSecretId"] and target[0]["SecretsManagerAccessRoleArn"]
    source = [p for p in parsed if set(p) == {"SecretsManagerSecretId", "SecretsManagerAccessRoleArn"}]
    assert len(source) == 1


def test_target_endpoint_explains_the_shorthand_failure_and_when_to_omit_the_script() -> None:
    step = _step(_setup_only(), "### Step 5: Create Target Endpoint")
    for needle in (
        "Expected: ',', received: '''", "file://", "decisions.dms.fk_bypass", "after_connect_script", "Decision 6",
        "--engine-name aurora-postgresql", "--engine-name postgres",
    ):
        assert needle in step, needle
    assert "target-settings.json" in step and "source-settings.json" in _step(_setup_only(), "### Step 4: Create Source Endpoint")


# ------------------------------------------------------------------ item 7: plugin spelling
def test_both_plugin_spellings_are_explained_with_where_each_is_valid() -> None:
    text = _setup_only()
    block = text.split("**Plugin spelling.**")[1].split("\n### ")[0]
    for needle in ("pluginName=test_decoding", "test-decoding", "PluginName", "extra connection attribute", "PostgreSQLSettings", "one, not both"):
        assert needle in block.casefold() or needle in block, needle
    step4 = _step(text, "### Step 4: Create Source Endpoint")
    assert 'pluginName=<plugin>' in step4


# ------------------------------------------------------------------ item 11 (setup side): what DMS writes
def test_source_side_objects_and_the_slot_are_disclosed_before_the_task_exists() -> None:
    step = _step(_setup_only(), "### Step 4b: What DMS Writes to the Source")
    for needle in (
        "awsdms_heartbeat", "awsdms_ddl_audit", "awsdms_intercept_ddl", "replication slot", "WAL",
        "migrate-cutover.md", "consent", "does not create, drop or edit",
    ):
        assert needle in step, needle
    assert "CHAP_Source.PostgreSQL.html" in step


# ------------------------------------------------------------------ item 12: verified validation settings
def test_validation_setup_uses_the_verified_delay() -> None:
    text = _dms_setup().split("\n## DMS Validation Setup")[1]
    blocks = [json.loads(body) for lang, body in _blocks(text) if lang == "json"]
    assert blocks[0]["ValidationSettings"]["ValidationQueryCdcDelaySeconds"] == 0
    assert blocks[0]["ValidationSettings"]["EnableValidation"] is True
    assert "Raise it" in text and "180" in text
    assert "TaskSettings.DataValidation.html" in text


# ------------------------------------------------------------------ item 15: re-test after modify-endpoint
def test_connection_test_is_repeated_after_modify_endpoint() -> None:
    text = _setup_only()
    step6 = _step(text, "### Step 6: Test Endpoint Connections")
    for needle in ("modify-endpoint", "InvalidResourceStateFault", "test-connection", "`successful`", "describe-connections"):
        assert needle in step6, needle
    # a one-line reminder under the source and the target endpoint steps
    for heading in ("### Step 4: Create Source Endpoint", "### Step 5: Create Target Endpoint"):
        step = _step(text, heading)
        assert "modify-endpoint" in step and "Step 6" in step, heading
    assert "secrets role first" in step6


# ------------------------------------------------------------------ item 17: what to expect
def test_what_to_expect_table_is_marked_as_observed_on_one_run() -> None:
    text = _setup_only()
    block = text.split("### What to expect (observed on one run)")[1]
    intro = block.split("|")[0]
    assert "observed" in intro and "not guarantees" in intro
    assert "30 seconds or more" in intro and "never in a tight loop" in intro
    rows = [line for line in block.splitlines() if line.startswith("|")]
    joined = "\n".join(rows)
    for needle in ("10 minutes", "1 to 2 minutes", "`stopped`", "`modifying`", "stopped task", "Pending validation", "Pending records", "7 minutes", "180"):
        assert needle in joined, needle
    assert len(rows) == 6  # header, separator, four facts
    assert "guarantee" not in joined.casefold()


# ------------------------------------------------------------------ item 13: feature mapping keeps only pointers
def test_feature_mapping_points_to_the_steps_and_drops_the_invalid_examples() -> None:
    text = _ref("shared/feature-mapping-vercel-dms-cost.md")
    section = text.split("## Supabase DMS Configuration")[1].split("## Supabase Cost Comparison")[0]
    assert "aws dms create-endpoint" not in section
    assert "ChangeProcessingTuning" not in section and "HeartbeatSchema" not in section
    assert "Step 1b" in section and "Step 4b" in section and "mobilize-replication.md" in section
    assert "not valid top-level flags" in section
    assert "pluginName=test_decoding" in section


# ------------------------------------------------------------------ size budget
def test_mobilize_replication_stays_under_the_split_trigger() -> None:
    lines = len(_ref(REPLICATION).splitlines())
    assert lines < 760, lines


# ------------------------------------------------------------------ negative controls
def test_control_a_second_instance_command_is_counted() -> None:
    doc = "```bash\naws dms create-replication-instance \\\n  --network-type dual\n```\n"
    hits = [b for _l, b in _blocks(doc) if "aws dms create-replication-instance" in b]
    assert len(hits) == 1
    assert re.search(r"--network-type dual\b", doc)


def test_control_plaintext_endpoint_flags_are_detected() -> None:
    bad = "```bash\naws dms create-endpoint \\\n  --server-name host \\\n  --password x\n```\n"
    (_l, body), = _blocks(bad)
    assert "--server-name" in body and "--password" in body
    assert "--postgre-sql-settings file://" not in body


def test_control_invalid_json_is_detected() -> None:
    try:
        json.loads(PLACEHOLDER.sub("x", '{"a": <b>,}'))
    except json.JSONDecodeError:
        return
    raise AssertionError("an invalid block must fail to parse")


# =================================================================== FEAT-003: decision chain, gate, recovery, cleanup
MIGRATE = "phases/migrate/migrate.md"
MOBILIZE = "phases/mobilize/mobilize.md"
CUTOVER = "phases/migrate/migrate-cutover.md"
TROUBLESHOOTING = "shared/troubleshooting.md"
VALIDATOR_COMMAND = 'python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir <dir> --skill supabase-to-aws'
PREP_MODE = re.compile(r'"TargetTablePrepMode"\s*:\s*"([^"]*)"')


def _between(text: str, start: str, end: str | None = None) -> str:
    assert start in text, start
    tail = text.split(start, 1)[1]
    return tail.split(end, 1)[0] if end and end in tail else tail


def _path3() -> str:
    return _between(_ref(MIGRATE), "\n## Path 3: Online Migration", "\n## ")


def _after_heading(text: str, heading: str, lines: int = 30) -> str:
    assert heading in text, heading
    return "\n".join(text.split(heading, 1)[1].splitlines()[:lines])


def _prep_mode_problems(blocks: list[tuple[str, str]]) -> list[str]:
    """8b(iii): a data-loading create-replication-task block needs a placeholder or DO_NOTHING.

    TRUNCATE_BEFORE_LOAD is never allowed as a literal. A validate-only task may keep a literal.
    """
    problems = []
    for label, body in blocks:
        if "create-replication-task" not in body or "validate-only" in body:
            continue
        values = PREP_MODE.findall(body)
        if not values:
            problems.append(f"{label}: no TargetTablePrepMode")
        for value in values:
            if PLACEHOLDER.fullmatch(value) or value == "DO_NOTHING":
                continue
            problems.append(f"{label}: literal TargetTablePrepMode {value}")
    return problems


def _target_endpoint_problems(section: str) -> list[str]:
    """8b(iii): the target endpoint step must carry AfterConnectScript (Decision 6) in a block."""
    blocks = _blocks(section)
    if not any("aws dms create-endpoint" in b and "--endpoint-type target" in b for _l, b in blocks):
        return ["no target create-endpoint command"]
    if not any("AfterConnectScript" in b for _l, b in blocks):
        return ["target endpoint step has no AfterConnectScript block"]
    return []


# ------------------------------------------------------------------ 8b(i): Decision 5 is one tree
def test_decision_5_is_one_tree_with_the_rule_stated_once() -> None:
    section = _between(_ref(MOBILIZE), "### Decision 5: DMS Target Table Preparation Mode", "### Decision 6")
    for needle in ("Method B", "DO_NOTHING", "must be empty", "DROP_AND_CREATE", "TRUNCATE", "CASCADE",
                   "session_replication_role", "cannot truncate a table referenced in a foreign key constraint",
                   "decisions.dms.target_prep_mode"):
        assert needle in section, needle
    for line in section.splitlines():
        if "TRUNCATE_BEFORE_LOAD" in line:
            assert re.search(r"fails|only for tables that no foreign key references|Do not use", line), line
    assert not any("default, safe for first load" in p.read_text(encoding="utf-8") for p in _all_ref_files())


def test_other_files_link_decision_5_instead_of_restating() -> None:
    for rel in (TROUBLESHOOTING, MIGRATE, CUTOVER):
        assert "Decision 5" in _ref(rel), rel
    mobilize = _ref(MOBILIZE)
    assert "(rule and reasons: Decision 5)" in mobilize
    assert "(the prep mode rule is stated once, in Decision 5)" in _between(mobilize, "### Decision 6", "### Decision 7")


# ------------------------------------------------------------------ 8b(ii) + 8b(iii): gate boxes
def test_both_dms_entry_points_start_with_the_before_you_run_any_command_box() -> None:
    for rel, heading in ((REPLICATION, "## AWS DMS Setup (Fallback Path)"), (MIGRATE, "## Path 3: Online Migration")):
        head = _after_heading(_ref(rel), heading)
        for needle in ("Before you run any command", "Decision 1", "Decision 4", "Decision 5", "Decision 6",
                       "decisions.dms", "stop", VALIDATOR_COMMAND, "standalone install",
                       "by reading `preferences.json` yourself"):
            assert needle in head, (rel, needle)


def test_migrate_says_not_to_create_the_task_before_decisions_dms_is_valid() -> None:
    migrate = _ref(MIGRATE)
    sentence = "Do not create the replication task until `decisions.dms` is recorded and valid"
    assert sentence in _path3()
    assert VALIDATOR_COMMAND in _path3()
    pre = _between(migrate, "## Pre-Migration Checklist", "\n## Path 1")
    assert "- [ ] `decisions.dms` recorded" in pre and VALIDATOR_COMMAND in pre
    decision2 = _between(migrate, "### Decision 2:", "### Decision 3")
    assert "decisions.dms" in decision2


# ------------------------------------------------------------------ 8b(iv): record step, SKILL.md, behavioral rule
def test_mobilize_has_the_record_step() -> None:
    mobilize = _ref(MOBILIZE)
    heading = "### Record the DMS decisions (required when DMS is part of the migration)"
    section = _between(mobilize, heading, "### Mobilize Decision Summary Template")
    for key in ("schema_method", "plugin", "target_prep_mode", "fk_bypass", "reasons", VALIDATOR_COMMAND,
                "RULE_VIOLATION", "Fast Path", "does not write"):
        assert key in section, key
    json_block = [b for lang, b in _blocks(section) if lang == "json"][0]
    parsed = json.loads("{" + json_block + "}")
    assert set(parsed["dms"]) == {"schema_method", "plugin", "target_prep_mode", "fk_bypass", "reasons"}
    assert "Record the DMS decisions" in _between(mobilize, "## Quick Navigation", "## Mobilize Decision Tree")
    assert "Recorded in `preferences.json`" in mobilize


def test_skill_and_behavioral_rules_require_the_record_before_any_dms_command() -> None:
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    items = re.findall(r"^(\d+)\. ", _between(skill, "## Non-negotiables", "\n---"), re.M)
    assert [int(i) for i in items] == list(range(1, len(items) + 1))
    block = _between(skill, "## Non-negotiables", "\n---")
    assert any("decisions.dms" in line for line in block.splitlines() if line.startswith("11. "))
    assert "DMS CDC itself writes two helper tables" in skill
    rule = [l for l in _ref("shared/behavioral-rules.md").splitlines() if l.startswith("10. **When DMS is needed")][0]
    assert "decisions.dms" in rule and "valid" in rule


# ------------------------------------------------------------------ 8 + 12: the Path 3 template
def test_path3_template_uses_the_placeholder_and_the_verified_settings() -> None:
    path3 = _path3()
    step1 = _between(path3, "### Step 1: Create DMS Replication Task", "### Step 2")
    assert "<target-prep-mode>" in step1 and "Decision 5" in step1
    assert "DO_NOTHING" in step1 and "DROP_AND_CREATE" in step1
    settings = re.search(r"--replication-task-settings '(\{.*?\n  \})' \\", step1, re.S)
    assert settings
    parsed = json.loads(PLACEHOLDER.sub("x", settings.group(1)))
    assert parsed["FullLoadSettings"]["TargetTablePrepMode"] == "x"
    assert parsed["FullLoadSettings"]["MaxFullLoadSubTasks"] == 4
    assert parsed["ErrorBehavior"]["TableErrorPolicy"] == "SUSPEND_TABLE"
    assert parsed["ChangeProcessingTuning"]["BatchApplyTimeoutMin"] == 1
    assert parsed["TargetMetadata"]["LimitedSizeLobMode"] is True and parsed["TargetMetadata"]["LobMaxSize"] == 32768
    assert parsed["ValidationSettings"]["EnableValidation"] is True
    assert parsed["ValidationSettings"]["ValidationQueryCdcDelaySeconds"] == 0
    # the Validation Setup JSON agrees on the delay
    setup = _dms_setup().split("\n## DMS Validation Setup")[1]
    assert json.loads(_blocks(setup)[0][1])["ValidationSettings"]["ValidationQueryCdcDelaySeconds"] == 0


def test_path3_mapping_excludes_the_dms_helper_tables() -> None:
    step1 = _between(_path3(), "### Step 1: Create DMS Replication Task", "### Step 2")
    mapping = re.search(r"--table-mappings '(\{.*?\n  \})' \\", step1, re.S)
    assert mapping
    rules = json.loads(mapping.group(1))["rules"]
    excludes = [r for r in rules if r["rule-action"] == "exclude"]
    assert len(excludes) == 1 and excludes[0]["object-locator"]["table-name"] == "awsdms_%"
    assert any(r["rule-action"] == "include" for r in rules)
    step2 = _between(_path3(), "### Step 2: Start the DMS Task", "### Step 3")
    assert "start-replication" in step2 and "reload-target" in step2 and "test-connection" in step2
    step3 = _between(_path3(), "### Step 3: Monitor DMS Task Progress", "### Step 4")
    assert "replication slot" in step3 and "awsdms_" in step3


# ------------------------------------------------------------------ 8b(iii): contract checker with negative controls
def test_no_executable_task_block_carries_a_literal_prep_mode_other_than_do_nothing() -> None:
    blocks = [(str(p.relative_to(REFS)), b) for p, _l, b in _all_blocks()]
    task_blocks = [(label, b) for label, b in blocks if "create-replication-task" in b]
    assert len(task_blocks) == 2  # Path 3 template and the validate-only task
    assert _prep_mode_problems(blocks) == []
    assert sum(1 for _label, b in task_blocks if "<target-prep-mode>" in b) == 1
    assert sum(1 for _label, b in task_blocks if "validate-only" in b) == 1


def test_target_endpoint_step_carries_the_foreign_key_bypass() -> None:
    section = _step(_setup_only(), "### Step 5: Create Target Endpoint")
    assert _target_endpoint_problems(section) == []
    assert "Decision 6" in section


def test_control_truncate_before_load_in_the_path3_block_is_flagged() -> None:
    step1 = _between(_path3(), "### Step 1: Create DMS Replication Task", "### Step 2")
    block = [b for _l, b in _blocks(step1) if "create-replication-task" in b][0]
    assert _prep_mode_problems([("path3", block)]) == []
    bad = block.replace("<target-prep-mode>", "TRUNCATE_BEFORE_LOAD")
    assert bad != block and _prep_mode_problems([("path3", bad)]) == ["path3: literal TargetTablePrepMode TRUNCATE_BEFORE_LOAD"]
    missing = PREP_MODE.sub('"X": "y"', block)
    assert _prep_mode_problems([("path3", missing)]) == ["path3: no TargetTablePrepMode"]


def test_control_validate_only_literal_is_allowed() -> None:
    doc = '```bash\naws dms create-replication-task --replication-task-identifier dms-validate-only-x\n"TargetTablePrepMode": "TRUNCATE_BEFORE_LOAD"\n```\n'
    assert _prep_mode_problems([("v", _blocks(doc)[0][1])]) == []


def test_control_target_endpoint_without_after_connect_script_is_flagged() -> None:
    section = _step(_setup_only(), "### Step 5: Create Target Endpoint")
    stripped = re.sub(r'\s*"AfterConnectScript":[^\n]*', "", section)
    assert stripped != section
    assert _target_endpoint_problems(stripped) == ["target endpoint step has no AfterConnectScript block"]
    assert _target_endpoint_problems("no blocks here") == ["no target create-endpoint command"]


# ------------------------------------------------------------------ item 9: partial data after a failed first run
def test_fk_entry_explains_partial_data_and_the_recovery_order() -> None:
    text = _between(_ref(TROUBLESHOOTING), "### DMS Full Load + CDC Foreign Key Handling", "### DMS Truncate/Drop Cascade")
    assert "Decision 5" in text.split("**Root Cause**")[0]
    start = text.index("A failed first run leaves partial data")
    tail = text[start:]
    positions = [tail.index(n) for n in ("partial", "stop the task", "TRUNCATE", "CASCADE", "reload-target", "verify exact counts")]
    assert positions == sorted(positions)
    assert "must be empty" in text and "duplicate key" in text


# ------------------------------------------------------------------ item 10: exitwhy 1 and the target database log
def test_exitwhy_entry_gives_the_agent_procedure_and_the_cause_map() -> None:
    text = _ref(TROUBLESHOOTING)
    entry = _between(text, "### DMS table error: exitwhy 1 / check target database logs", "\n### ")
    for needle in ("exitwhy 1", "]E:", "]W:", "dms-tasks-", "describe-db-log-files", "--filename-contains error/postgresql",
                   "download-db-log-file-portion", "--starting-token 0", "ERROR:", "DETAIL:", "duplicate key", "TRUNCATE",
                   "foreign key", "CloudWatch", "/aws/rds/cluster/<cluster-id>/postgresql", "yourself", "Do not ask the user"):
        assert needle in entry, needle
    assert text.index("### DMS table error: exitwhy 1") < text.index("### DMS Full Load + CDC Foreign Key Handling")
    assert "docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.CloudWatch.html" in entry
    assert not any("/aws/dms/tasks/" in p.read_text(encoding="utf-8") for p in _all_ref_files())
    assert "dms-tasks-<replication-instance-id>" in _ref(CUTOVER)


# ------------------------------------------------------------------ items 14, 16, 18: validation and reload
def test_reload_recipe_lists_the_seven_actions_in_order() -> None:
    recipe = _between(_ref(TROUBLESHOOTING), "### Reload after a failed or partial run", "\n## ")
    needles = ("`stopped`", "modify-replication-task", "CASCADE", "test-connection", "reload-target", "Table completed", "checksums")
    positions = [recipe.index(n) for n in needles]
    assert positions == sorted(positions)
    for needle in ("count", "is 0", "successful", "awsdms_validation_failures_v1", "\"FAILURE_TIME\"", "InvalidResourceStateFault"):
        assert needle in recipe, needle
    assert "CDC insert, update and delete counters were not exercised" in recipe
    assert "claims that CDC was verified" in recipe


def test_validation_failures_query_uses_quoted_uppercase_names() -> None:
    step4 = _between(_path3(), "### Step 4: Monitor DMS Validation", "### Step 5")
    assert 'ORDER BY "FAILURE_TIME" DESC LIMIT 50;' in step4
    assert 'SELECT "TASK_NAME", "TABLE_OWNER", "TABLE_NAME", "FAILURE_TIME", "KEY_TYPE", "KEY", "FAILURE_TYPE", "DETAILS"' in step4
    assert "do not clear it" in step4
    assert "dms-validation-mismatch-on-boolean-columns" in step4
    for path in _all_ref_files():
        assert not re.search(r"\bfailure_time\b", path.read_text(encoding="utf-8")), path
    assert "dms-validation-mismatch-on-boolean-columns" in _between(_path3(), "### Step 5", "### Step 6")


def test_failures_table_procedure_reads_the_control_schema_and_both_table_versions() -> None:
    step4 = _between(_path3(), "### Step 4: Monitor DMS Validation", "### Step 5")
    for needle in ("ControlTablesSettings.ControlSchema", "ReplicationTaskSettings", "<control-schema>", "`public`",
                   "information_schema.tables", "LIKE 'awsdms%'", "awsdms_validation_failures_v2", "awsdms_validation_failures_v1",
                   "3.6.1", "`_v2` first", "Never drop or truncate", "awsdms_apply_exceptions", '"ERROR_TIME"', '"STATEMENT"',
                   "date_trunc('minute', \"FAILURE_TIME\")", 'GROUP BY "TABLE_NAME", "FAILURE_TYPE"', "yourself",
                   "before you offer the user any explanation", "`ControlSchema` is optional"):
        assert needle in step4, needle
    assert step4.index("`_v2` first") < step4.index("awsdms_apply_exceptions")
    # the schema is never hard-coded into the queries
    assert "public.awsdms_validation_failures" not in step4
    assert "awsdms_control." not in step4


def test_other_places_point_to_the_one_failures_procedure() -> None:
    assert "migrate.md#step-4-monitor-dms-validation" in _between(_ref(REPLICATION), "## DMS Validation Setup", "CloudWatch metrics")
    assert "migrate.md Path 3 Step 4" in _ref("shared/strategy-reference.md")
    assert "migrate.md#step-4-monitor-dms-validation" in _ref(CUTOVER)
    for rel in (REPLICATION, "shared/strategy-reference.md", CUTOVER):
        assert "public.awsdms_validation_failures" not in _ref(rel), rel


def test_mismatched_records_entry_teaches_the_decoding_through_the_key() -> None:
    entry = _between(_ref(TROUBLESHOOTING), "### DMS validation: Mismatched records", "\n### ")
    for needle in ("yourself", "before you give the user any explanation", "RECORD_DIFF", "MISSING_SOURCE", "MISSING_TARGET",
                   "TABLE_WARNING", "JSON formatted string", "\"KEY\"::json->'key'", "md5(t::text)", "does not say which",
                   "Equal hashes", "representation", "data loss", "stop", "post-copy checklist", "repost.aws/knowledge-center",
                   "character sets and collations", "Do not hard-code the schema"):
        assert needle in entry, needle
    assert entry.index('"KEY"::json') < entry.index("Equal hashes") < entry.index("data loss")
    boolean = _between(_ref(TROUBLESHOOTING), "### DMS validation mismatch on boolean columns", "\n### ")
    assert "the same value in two representations" in boolean
    assert "dms-validation-mismatched-records" in boolean
    assert "(untested)" in boolean


def test_boolean_mismatch_sections_state_the_observation_the_cross_check_and_what_is_not_claimed() -> None:
    sections = {
        TROUBLESHOOTING: _between(_ref(TROUBLESHOOTING), "### DMS validation mismatch on boolean columns", "\n### "),
        CUTOVER: _between(_ref(CUTOVER), "### DMS Validation Mismatch on Boolean Columns", "\n### "),
    }
    for rel, section in sections.items():
        for needle in ("RECORD_DIFF", "\\u0001", "'<null>'", "md5", "was not determined", "migrate-small-copy.md",
                       "Equal checksums", "not claimed to be a DMS defect"):
            assert needle in section, (rel, needle)
        assert "Do not skip validation" in section or "Keep validation on" in section, rel
        for sentence in re.split(r"(?<=[.!?])\s", section):
            if re.search(r"DMS (?:bug|defect)", sentence):
                assert "not claimed" in sentence, sentence
    assert "Never act on a validation mismatch alone" in sections[TROUBLESHOOTING]
    assert "boolean columns" in _between(_ref(CUTOVER), "### Pre-Cutover Validation", "### Reset Sequences")
    for rel in (TROUBLESHOOTING, CUTOVER, MIGRATE):
        text = _ref(rel)
        assert not re.search(r"CDC (?:apply )?(?:was )?verified in the (?:new|latest) run", text), rel


# ------------------------------------------------------------------ item 11 (cleanup) and the Assess inventory audit
def test_cutover_cleans_up_the_slot_and_the_helper_tables_with_a_read_only_check() -> None:
    cutover = _ref(CUTOVER)
    section = _between(cutover, "### DMS Cleanup on the Source", "\n## ")
    for needle in ("pg_replication_slots", "pg_drop_replication_slot", "awsdms_heartbeat", "awsdms_ddl_audit", "to_regclass",
                   "information_schema.tables", "delete-replication-task", "The user runs", "Ask first"):
        assert needle in section, needle
    assert "select slot_name, active from pg_replication_slots;" in section
    # the event trigger and function go before the audit table they write to; the schema is a placeholder
    drops = [section.index(n) for n in ("drop event trigger if exists awsdms_intercept_ddl;",
                                        "drop function if exists <schema>.awsdms_intercept_ddl();",
                                        "drop table if exists <schema>.awsdms_heartbeat, <schema>.awsdms_ddl_audit;")]
    assert drops == sorted(drops)
    for needle in ("HeartbeatSchema", "DdlArtifactsSchema", "Do not drop the schema itself", "pg_event_trigger", "CHAP_Source.PostgreSQL.html"):
        assert needle in section, needle
    assert "public.awsdms" not in section
    assert "DMS Cleanup on the Source" in _between(cutover, "**Step 3: Stop replication:**", "**Step 4")
    assert "DMS Cleanup on the Source" in _between(cutover, "### Source Decommissioning", "## Common Challenges")
    assert "awsdms_" in _between(cutover, "**Step 4: Reset sequences on target:**", "**Step 5")
    assert "DMS Cleanup on the Source" in _between(_ref(MIGRATE), "### Decision 9:", "### Decision 10")
    fk = _between(cutover, "### Foreign Key Handling for DMS Full Load", "### DMS Log Analysis")
    assert "Two approaches" not in fk and "apply together" in fk and "Decision 5" in fk and "Decision 6" in fk


def test_discovery_count_queries_exclude_the_dms_helper_tables() -> None:
    text = _ref("shared/discovery-queries.md")
    for heading, end in (("## D3: Object inventory", "## D4"), ("## D4:", "## D5"), ("## D5:", "## D6"), ("## D6:", "## D7")):
        assert "awsdms\\_%" in _between(text, heading, end), heading
    assert "awsdms\\_%" in _between(text, "## Consolidated query", "## D1")


# ------------------------------------------------------------------ size budget for every touched file
def test_touched_files_stay_under_the_context_budget() -> None:
    for rel in (REPLICATION, MOBILIZE, MIGRATE, TROUBLESHOOTING, CUTOVER):
        assert len(_ref(rel).splitlines()) < 760, rel
    assert len((SKILL_DIR / "SKILL.md").read_text(encoding="utf-8").splitlines()) < 800


# ------------------------------------------------------------------ item 21: Vercel OIDC setup follows the current Vercel docs
def test_vercel_oidc_setup_covers_both_issuer_modes_and_reads_providers_first() -> None:
    text = _ref("shared/feature-mapping-vercel-dms-cost.md")
    section = _between(text, "#### Vercel OIDC + AWS Setup", "\n#### ")
    for needle in ("Team", "Global", "https://oidc.vercel.com/<TEAM_SLUG>", "https://vercel.com/<TEAM_SLUG>", "AWS_ROLE_ARN",
                   "AWS_REGION", "pin this explicitly", "list-open-id-connect-providers", "Do not create a duplicate",
                   "only if it is missing", "Do NOT infer", "oidc.vercel.com/<TEAM_SLUG>:aud", "oidc.vercel.com:aud",
                   "vercel.com/docs/oidc/aws", "dedicated to this cluster", "audience"):
        assert needle in section, needle
    assert section.index("list-open-id-connect-providers") < section.index("create-open-id-connect-provider")
    # the older urn form is mentioned only as a legacy form, never as the only form
    assert "urn:vercel:project" in section and "documented form" in section
    assert 'oidc.vercel.com:aud": "urn:vercel:project' not in section
    assert "vercel-aurora-data-api" not in text


# ------------------------------------------------------------------ review fixes: CDC evidence, failures table, exclude rule, Vercel preview
def test_cutover_rehearsal_is_an_observation_and_does_not_claim_cdc_verified() -> None:
    section = _between(_ref(CUTOVER), "### Cutover Rehearsal on a DMS-Loaded Target", "\n## ")
    assert "verified" not in section.casefold()
    for needle in ("on one run", "does not change the status", "resume-processing", "out-of-memory"):
        assert needle in section, needle
    status = _ref("shared/prerequisites-and-connectivity.md")
    row = [r for r in status.splitlines() if r.startswith("| DMS CDC apply")][0]
    assert "did not cover CDC" in row and "does not change this status" in row
    assert "not a verification" in _between(_ref(TROUBLESHOOTING), "**What this recipe does not show.**", "\n## ")


def test_failures_queries_use_the_failures_table_placeholder() -> None:
    step4 = _between(_path3(), "### Step 4: Monitor DMS Validation", "### Step 5")
    assert step4.count("<control-schema>.<failures-table>") == 3
    assert "<control-schema>.awsdms_validation_failures_v1" not in step4
    # Cleanup is task-scoped; truncating a _v1 table is only safe when no other task validates on the target.
    assert "WHERE \"TASK_NAME\" = '<task-external-id>'" in step4
    assert "no other task validates against the same target" in step4
    troubleshooting = _ref("shared/troubleshooting.md")
    assert "WHERE \"TASK_NAME\" = '<task-external-id>'" in troubleshooting
    assert "no other task validates against the same target database" in troubleshooting


def test_exclude_rule_is_explained_with_the_wildcard_behaviour() -> None:
    step1 = _between(_path3(), "### Step 1:", "### Step 2")
    for needle in ("keeps DMS helper tables", "matches zero or more characters", "matches a single character", "not exercised on a live task"):
        assert needle in step1, needle


def test_trust_principal_wording_matches_the_documented_principal() -> None:
    rules = _ref("shared/behavioral-rules.md")
    assert "must include both" not in rules
    assert "the AWS documentation gives" in rules


def test_vercel_preview_cli_findings_are_recorded_once_and_linked() -> None:
    text = _ref("shared/feature-mapping-vercel-dms-cost.md")
    app_heading = "#### Application Code — Aurora Data API Client with OIDC"
    assert app_heading in text.splitlines(), "app-code heading must be on its own line"
    section = _between(text, "#### Preview Deployment with the Vercel CLI", app_heading)
    assert app_heading not in section
    item7 = next(line for line in section.splitlines() if line.startswith("7. "))
    assert "Aurora Data API Client" not in item7
    for needle in ("--git-branch", "not found in the connected Git repository", "vercel redeploy", "--environment", "vercel env ls",
                   "VERCEL_OIDC_TOKEN", ".env.local", "vercel curl", "AssumeRoleWithWebIdentity", "environment:preview", "observed on one run"):
        assert needle in section, needle
    assert "preview-deployment-with-the-vercel-cli" in _between(_ref(CUTOVER), "### Step 2: Deploy Migration Branch", "### Step 3")
