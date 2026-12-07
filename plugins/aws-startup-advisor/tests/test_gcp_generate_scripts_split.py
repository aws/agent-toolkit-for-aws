"""gcp-to-aws loads the 02, 03 and 04 migration-script templates only when Step 1 detects their category.

Each template sits in its own file, loaded from one `IF <flag> is true` line in
`generate-artifacts-scripts.md`. These tests read each file directly, so a rule that moved with a
template cannot be dropped from the new file without a failure here, and the core file cannot
quietly take a template back or lose the parts every infra run needs.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import gcp_scripts_source as src  # noqa: E402

# flag -> (script heading in the core file, rules that moved into the flag's file)
MOVED = {
    "has_data_migration": ("### 02-migrate-data.sh — IF has_data_migration", (
        "# Tool: pgcopydb",
        "# Tool: pg_dump/pg_restore (database < 10GB)",
        "ACCEPT_OFFLINE_DOWNTIME",
        "# Zero-downtime requested: no tested replication workflow exists in this template.",
        "**Generation readiness gate:**",
        "# No BigQuery migration steps are generated here by design.",
        "# >500GB: HOLD for a separately reviewed migration workflow",
        '`"unknown"` → **HOLD**',
        "# Data-integrity gate: required before either side's writers or cutover are enabled.",
        "# Non-PostgreSQL data migration is not implemented by this template.",
    )),
    "has_containers": ("### 03-migrate-containers.sh — IF has_containers", (
        "- **Shared preamble** — **always emit**",
        "ECR image migration",
        "No ECR push. One deploy per App Engine service → EB env.",
        "# Include the next two lines only if the ECR section was emitted:",
        "# Include the next two lines only if the EB section was emitted:",
    )),
    "has_secrets": ("### 04-migrate-secrets.sh — IF has_secrets", (
        "Migrate secrets from GCP Secret Manager to AWS Secrets Manager:",
        "# Secrets migration: GCP Secret Manager → AWS Secrets Manager",
        "# Usage: ./04-migrate-secrets.sh [--execute]",
        "gcloud secrets",
        "aws secretsmanager list-secrets --query 'SecretList[].Name' --output table",
    )),
}

CORE_KEEPS = (
    "## Step 1: Detect Resource Categories",
    "- **has_data_migration**: has_databases OR has_storage OR has_bigquery (used for script 02)",
    "### Script Rules",
    "- **Fail fast on unset fill-ins at `--execute`:**",
    "missing=()",
    "### 01-validate-prerequisites.sh",
    "### 05-validate-migration.sh",
    "## Step 3: Self-Check",
    "1. All scripts use `set -euo pipefail`",
    "2. All scripts default to dry-run mode",
    "3. All scripts include verification steps",
    "4. All scripts are numbered for execution order",
    "5. All TODO markers are clearly marked with context",
    "6. PostgreSQL scripts reject unsupported extra arguments (including `--final-sync`)",
    "7. No script prescribes an AWS analytics or warehouse target for BigQuery",
    "## Phase Completion",
)


@pytest.mark.parametrize("flag", sorted(MOVED))
def test_each_script_file_holds_the_rules_that_moved_into_it(flag: str) -> None:
    text = src.SUB_FILES[flag].read_text(encoding="utf-8")
    core = src.CORE.read_text(encoding="utf-8")
    for rule in MOVED[flag][1]:
        assert rule in text, f"{src.SUB_FILES[flag].name} lost: {rule}"
        assert rule not in core, f"{src.CORE.name} took back: {rule}"
    lines = text.split("\n")
    assert lines[0].startswith("# ") and not text.startswith("---"), "a sub-file is plain text, not a DSL fragment"
    assert lines[2] == (f"> Loaded by generate-artifacts-scripts.md Step 2 only when `{flag}` is true. "
                        "Step 1's flags and the Script Rules in that file apply here.")


@pytest.mark.parametrize("flag", sorted(MOVED))
def test_core_loads_each_script_file_from_one_conditional_line_under_its_heading(flag: str) -> None:
    core = src.CORE.read_text(encoding="utf-8")
    heading = MOVED[flag][0]
    expected = (f"{heading}\n\n**Skip this script entirely if `{flag}` is false.**\n\n{src.pointer(flag)}")
    assert core.count(expected) == 1, f"{heading}: the heading, Skip line and load line must sit together, once"
    pointer = src.pointer(flag)
    assert pointer.startswith("IF ") and f"`{flag}`" in pointer and f"`{src.SUB_FILES[flag].name}`" in pointer
    assert core.count(src.SUB_FILES[flag].name) == 1, "a second mention could read as an unconditional load"


def test_core_keeps_what_every_infra_run_needs() -> None:
    core = src.CORE.read_text(encoding="utf-8")
    for rule in CORE_KEEPS:
        assert rule in core, rule
    order = [core.index(h) for h in ("### 01-validate-prerequisites.sh", MOVED["has_data_migration"][0],
                                     MOVED["has_containers"][0], MOVED["has_secrets"][0],
                                     "### 05-validate-migration.sh", "## Step 3: Self-Check")]
    assert order == sorted(order), "scripts 02 to 04 must load between 01 and 05, in number order"
    assert core.count("```bash") == 3, "the core holds the Script Rules pattern and scripts 01 and 05 only"


def test_split_files_read_back_as_one_text_in_script_order() -> None:
    text = src.read_text()
    for flag in MOVED:
        assert src.pointer(flag) not in text
        assert all(rule in text for rule in MOVED[flag][1]), flag
    marks = [text.index(m) for m in ("### 01-validate-prerequisites.sh", "# Tool: pgcopydb", "ECR image migration",
                                     "# Usage: ./04-migrate-secrets.sh [--execute]", "### 05-validate-migration.sh")]
    assert marks == sorted(marks)
