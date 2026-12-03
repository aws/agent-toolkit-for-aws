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


def test_no_fragment_consumes_another_fragments_output() -> None:
    docs = _text("generate-docs.md")
    data = _text("generate-docs-data.md")
    # The Phase 2 section is rendered by docs from a conditional reference
    # template; the data fragment writes scripts only. No temp handoff file.
    assert ".generate/" not in docs
    assert ".generate/" not in data
    assert "generate-docs-phase2-template.md" in docs
    assert "generate-docs-phase2-template.md" in data


def test_branch_only_sections_are_out_of_always_loaded_files() -> None:
    terraform = _text("generate-terraform.md")
    docs = _text("generate-docs.md")
    assert "## Step 6.5: Generate `beanstalk.tf`" not in terraform
    assert "## Step 9.5: Generate `dns.tf`" not in terraform
    assert "## Phase 2: Data Migration" not in docs
    assert "### 3A: PostgreSQL Migration Script" not in docs
    assert "## Step 6.5: Generate `beanstalk.tf`" in _text("generate-terraform-beanstalk.md")
    assert "## Step 9.5: Generate `dns.tf`" in _text("generate-terraform-dns.md")
    assert "## Phase 2: Data Migration" in _text("generate-docs-phase2-template.md")
    assert "### 3A: PostgreSQL Migration Script" in _text("generate-docs-data.md")


def test_dns_non_emission_duties_stay_always_loaded() -> None:
    terraform = _text("generate-terraform.md")
    dns = _text("generate-terraform-dns.md")
    # The dns fragment is skipped for external DNS, EKS, and all-unroutable
    # designs, so the duties that apply in those cases must live in the
    # always-loaded terraform fragment.
    assert "A previous `dns.tf` is not left in place" in terraform
    assert "no Elastic Beanstalk or Fargate web service for heroku_app" in terraform
    assert "A previous `dns.tf` is not left in place" not in dns
    assert "no Elastic Beanstalk or Fargate web service for heroku_app" not in dns


def test_phase2_template_is_a_conditional_knowledge_entry() -> None:
    phase = _text("generate.md")
    knowledge = phase.split("_knowledge:", 1)[1].split("_fragments:", 1)[0]
    assert "references/phases/generate/generate-docs-phase2-template.md" in knowledge
    assert "_when:" in knowledge
    assert (PLUGIN_ROOT / "skills/heroku-to-aws/references/phases/generate/generate-docs-phase2-template.md").is_file()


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
    assert "scripts/migrate-postgres.sh" in data
    assert "scripts/migrate-redis.sh" in data
    assert ".generate/" not in data
