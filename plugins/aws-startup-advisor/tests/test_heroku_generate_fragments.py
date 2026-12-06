from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
GENERATE = PLUGIN_ROOT / "skills/heroku-to-aws/references/phases/generate"
MANIFEST = PLUGIN_ROOT / "skills/heroku-to-aws/references/phase-load-manifest.json"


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
    terraform = _text("generate-terraform-finish.md")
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


# The Terraform steps that left generate-terraform.md: each heading and one rule per section, keyed by the file
# that now holds it. A step is loaded only when its file is, so a pin must be in that file and not in the core.
MOVED_TERRAFORM_PINS = {
    "fargate-step6-heading": ("generate-terraform-fargate.md", "## Step 6: Generate `compute.tf`"),
    "fargate-ecs-mode-normalize": ("generate-terraform-fargate.md", "**Normalize `aws_config.ecs_mode` first.**"),
    "fargate-express-heading": ("generate-terraform-fargate.md", "### Express Mode web services"),
    "fargate-express-never-cnb": ("generate-terraform-fargate.md", "**Express Mode never receives a CNB app.**"),
    "fargate-alb-heading": (
        "generate-terraform-fargate.md",
        "### Application Load Balancer (standard-mode web process types only)",
    ),
    "database-step7-heading": ("generate-terraform-database.md", "## Step 7: Generate `database.tf`"),
    "database-rds-windows": ("generate-terraform-database.md", "### Resolve RDS windows before writing resources"),
    "database-rds-proxy": ("generate-terraform-database.md", "### RDS Proxy (when `aws_config.rds_proxy == true`)"),
    "database-secrets-manager": ("generate-terraform-database.md", "Credentials stored in Secrets Manager (not inline)"),
    "cache-step8-heading": ("generate-terraform-cache.md", "## Step 8: Generate `cache.tf`"),
    "cache-memcached-warning": ("generate-terraform-cache.md", "`ElastiCache Memcached` stays a no-Terraform warning"),
    "messaging-step9-heading": ("generate-terraform-messaging.md", "## Step 9: Generate `messaging.tf`"),
    "messaging-replication-factor": (
        "generate-terraform-messaging.md",
        "`replication_factor` and partition counts preserved from source plan topology",
    ),
    "finish-step10-heading": ("generate-terraform-finish.md", "## Step 10: Handle Unmapped Resources and Warnings"),
    "finish-dns-duties-heading": ("generate-terraform-finish.md", "### DNS non-emission duties (always loaded)"),
    "finish-stale-dns-tf": ("generate-terraform-finish.md", "A previous `dns.tf` is not left in place"),
    "finish-step12-heading": ("generate-terraform-finish.md", "## Step 12: Validate Generated Configuration"),
    "finish-defer-policy-check": (
        "generate-terraform-finish.md",
        "**Defer the authoritative Terraform policy check to the assembler.**",
    ),
    "vpc-existing-path-a-heading": ("generate-terraform-vpc-existing.md", "### Path A: Existing VPC"),
    "vpc-existing-no-new-vpc": ("generate-terraform-vpc-existing.md", "Do NOT create new VPC resources."),
    "vpc-new-path-b-heading": ("generate-terraform-vpc-new.md", "### Path B: New VPC"),
    # The core's VPC rules also say "S3 gateway endpoint", so the pin is the comment on the resource itself.
    "vpc-new-s3-gateway-endpoint": ("generate-terraform-vpc-new.md", "# S3 gateway endpoint — free;"),
}


@pytest.mark.parametrize("pin_id", sorted(MOVED_TERRAFORM_PINS))
def test_moved_terraform_text_is_in_its_own_file_and_not_in_the_core(pin_id: str) -> None:
    name, pin = MOVED_TERRAFORM_PINS[pin_id]
    assert pin in _text(name)
    assert pin not in _text("generate-terraform.md")


def _fragments() -> list[tuple[str, str, str]]:
    """(`_id`, `_trigger`, `_file`) of every entry in generate.md's `_fragments`, in file order."""
    phase = _text("generate.md")
    front = phase[4 : phase.index("\n---", 4)]
    return re.findall(r"_id: (\S+)\n\s+_trigger: (.+)\n\s+_file: (\S+)", front)


def test_fragment_order_keeps_the_terraform_steps_in_step_order() -> None:
    # Steps 6 to 9 run between the core (Steps 0 to 5.5) and the finish fragment (Steps 10 to 12), as they did
    # when all of them were one file.
    assert [fragment_id for fragment_id, _, _ in _fragments()] == [
        "terraform",
        "terraform-fargate",
        "terraform-database",
        "terraform-cache",
        "terraform-messaging",
        "terraform-finish",
        "terraform-beanstalk",
        "terraform-dns",
        "docs-data",
        "docs",
        "report",
        "eks-generate",
    ]


TERRAFORM_STEP_FRAGMENTS = {
    "terraform-fargate": (
        "{ _when: \"aws-design.json has a service with aws_service containing 'Fargate' OR aws_service == 'ALB'\" }",
        "phases/generate/generate-terraform-fargate.md",
    ),
    "terraform-database": (
        "{ _when: \"aws-design.json has a service with aws_service containing 'RDS' or 'Aurora'\" }",
        "phases/generate/generate-terraform-database.md",
    ),
    "terraform-cache": (
        "{ _when: \"aws-design.json has a service with aws_service containing 'ElastiCache'\" }",
        "phases/generate/generate-terraform-cache.md",
    ),
    "terraform-messaging": (
        "{ _when: \"aws-design.json has a service with aws_service containing 'MSK'\" }",
        "phases/generate/generate-terraform-messaging.md",
    ),
    # Steps 10 to 12 hold the warnings manifest and the DNS non-emission duties, so they run on every design.
    "terraform-finish": ("{ _always: true }", "phases/generate/generate-terraform-finish.md"),
}


@pytest.mark.parametrize("fragment_id", sorted(TERRAFORM_STEP_FRAGMENTS))
def test_terraform_step_fragment_has_its_trigger(fragment_id: str) -> None:
    declared = {fid: (trigger, file) for fid, trigger, file in _fragments()}
    assert declared[fragment_id] == TERRAFORM_STEP_FRAGMENTS[fragment_id]


@pytest.mark.parametrize(
    "name",
    [
        "generate-terraform-fargate.md",
        "generate-terraform-database.md",
        "generate-terraform-cache.md",
        "generate-terraform-messaging.md",
        "generate-terraform-finish.md",
    ],
)
def test_terraform_core_points_at_each_step_fragment(name: str) -> None:
    pointer = _text("generate-terraform.md").split("## Steps 6 to 12: in separate fragment files", 1)[1]
    assert f"`{name}`" in pointer


@pytest.mark.parametrize(
    ("mode", "name", "path"),
    [
        ("existing_vpc", "generate-terraform-vpc-existing.md", "Path A"),
        ("new_vpc", "generate-terraform-vpc-new.md", "Path B"),
    ],
    ids=["existing_vpc", "new_vpc"],
)
def test_step_4_loads_each_vpc_path_only_behind_its_mode(mode: str, name: str, path: str) -> None:
    core = _text("generate-terraform.md")
    step_4 = core.split("## Step 4: Generate `vpc.tf`", 1)[1].split("## Step 5:", 1)[0]
    # The whole line, so the sentence starts with the condition and the load cannot read as always-on.
    assert f'When `vpc_design.mode == "{mode}"`, load `{name}` and follow its {path}.' in step_4.splitlines()
    assert core.count(name) == 1, f"{name} must be named only in its conditional sentence"


CONDITIONAL_TERRAFORM_ROUTES = {
    "generate-terraform-fargate.md": "generate: terraform-fargate fragment",
    "generate-terraform-database.md": "generate: terraform-database fragment",
    "generate-terraform-cache.md": "generate: terraform-cache fragment",
    "generate-terraform-messaging.md": "generate: terraform-messaging fragment",
    "generate-terraform-vpc-existing.md": "generate: terraform vpc-existing step file",
    "generate-terraform-vpc-new.md": "generate: terraform vpc-new step file",
}


@pytest.mark.parametrize("name", sorted(CONDITIONAL_TERRAFORM_ROUTES))
def test_conditional_terraform_file_is_off_the_always_on_route_and_has_its_own(name: str) -> None:
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    rel = f"references/phases/generate/{name}"
    assert rel not in routes["generate (always-on)"]["files"]
    assert routes[CONDITIONAL_TERRAFORM_ROUTES[name]] == {
        "orchestrator": "references/phases/generate/generate.md",
        "files": [rel],
    }
