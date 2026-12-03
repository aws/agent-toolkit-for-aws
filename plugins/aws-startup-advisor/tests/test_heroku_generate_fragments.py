from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
GENERATE = PLUGIN_ROOT / "skills/heroku-to-aws/references/phases/generate"


def _text(name: str) -> str:
    return (GENERATE / name).read_text(encoding="utf-8")


def test_generate_routes_conditional_fragments() -> None:
    phase = _text("generate.md")
    assert "_id: terraform-beanstalk" in phase
    assert "_file: phases/generate/generate-terraform-beanstalk.md" in phase
    assert "_id: terraform-dns" in phase
    assert "_file: phases/generate/generate-terraform-dns.md" in phase
    assert "_id: docs-data" in phase
    assert "_file: phases/generate/generate-docs-data.md" in phase
    # Data must be written before the docs fragment inserts it.
    assert phase.index("_id: docs-data") < phase.index("_id: docs\n")


def test_branch_only_sections_are_out_of_always_loaded_files() -> None:
    terraform = _text("generate-terraform.md")
    docs = _text("generate-docs.md")
    assert "## Step 6.5: Generate `beanstalk.tf`" not in terraform
    assert "## Step 9.5: Generate `dns.tf`" not in terraform
    assert "## Phase 2: Data Migration" not in docs
    assert "### 3A: PostgreSQL Migration Script" not in docs
    assert "## Step 6.5: Generate `beanstalk.tf`" in _text("generate-terraform-beanstalk.md")
    assert "## Step 9.5: Generate `dns.tf`" in _text("generate-terraform-dns.md")
    assert "## Phase 2: Data Migration" in _text("generate-docs-data.md")
    assert "### 3A: PostgreSQL Migration Script" in _text("generate-docs-data.md")


def test_data_section_uses_a_defined_flag_not_an_or_expression() -> None:
    docs = _text("generate-docs.md")
    assert "`has_data_store = true`" in docs
    assert "{{IF has_data_store}}" in docs
    assert "{{IF has_postgres ||" not in docs


def test_conditional_fragments_declare_their_outputs() -> None:
    beanstalk = _text("generate-terraform-beanstalk.md")
    dns = _text("generate-terraform-dns.md")
    data = _text("generate-docs-data.md")
    assert ".github/workflows/deploy-eb-*.yml" in beanstalk
    assert "terraform/beanstalk.tf" in beanstalk
    assert "terraform/dns.tf" in dns
    assert ".generate/data-migration.md" in data
    assert "scripts/migrate-postgres.sh" in data
    assert "scripts/migrate-redis.sh" in data
