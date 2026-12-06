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


# The MIGRATION_GUIDE.md sections that left generate-docs.md: flag, template, and the `_when` generate.md declares
# for it (the flag's definition in generate-docs.md Step 0). The docs fragment reads a template only when its flag
# is true, so a section's text must be in its template and not in generate-docs.md.
GUIDE_TEMPLATES = {
    "has_cnb_app": (
        "generate-docs-prereq-cnb-template.md",
        "any app's app_containerization_method resolves to 'cnb_heroku_builder', where an app resolves to "
        "'dockerfile' when its heroku-resource-inventory.json stack is 'container' or its name is in "
        "preferences.json operational.dockerfile_apps, or when preferences.json operational.containerization_status "
        "is 'containerized', and otherwise to preferences.json operational.containerization_method (default "
        "'dockerfile' when absent) (has_cnb_app)",
    ),
    "has_route53_dns": (
        "generate-docs-dns-route53-template.md",
        "preferences.json data.dns_strategy == 'route53' AND eligible_hostnames is non-empty, where "
        "eligible_hostnames are the dns_hostnames[] entries with target_kind 'alb' or 'eb' (has_route53_dns)",
    ),
    "has_beanstalk": (
        "generate-docs-deploy-beanstalk-template.md",
        "aws-design.json has a service with aws_service == 'Elastic Beanstalk' (has_beanstalk)",
    ),
    "has_fargate": (
        "generate-docs-deploy-fargate-template.md",
        "aws-design.json has a service with aws_service == 'Fargate' or aws_service == 'ALB' (has_fargate)",
    ),
    "has_postgres": (
        "generate-docs-rollback-database-template.md",
        "aws-design.json has a service with aws_service containing 'RDS PostgreSQL' or 'Aurora PostgreSQL' "
        "(has_postgres)",
    ),
}

# Each moved heading and one rule from the same section, keyed by the template that now holds it.
MOVED_GUIDE_PINS = {
    "cnb-heading": (
        "generate-docs-prereq-cnb-template.md",
        "### Containerization Prerequisites: Cloud Native Buildpacks (no Dockerfile)",
    ),
    "cnb-same-buildpacks": (
        "generate-docs-prereq-cnb-template.md",
        "built by the **same buildpacks** through the `pack` CLI and the Heroku builder",
    ),
    "route53-heading": (
        "generate-docs-dns-route53-template.md",
        "### DNS preparation (Route 53) — before the first apply",
    ),
    "route53-pinned-ips-are-a-stopgap": (
        "generate-docs-dns-route53-template.md",
        "pinned addresses are a **bounded stopgap**, not a steady state",
    ),
    "beanstalk-deploy-heading": ("generate-docs-deploy-beanstalk-template.md", "### Deploy to Elastic Beanstalk"),
    "beanstalk-one-bundle-per-process": (
        "generate-docs-deploy-beanstalk-template.md",
        "deploys one `Dockerrun.aws.json` bundle per process type",
    ),
    "beanstalk-config-heading": ("generate-docs-deploy-beanstalk-template.md", "### EB Config Var Migration"),
    "beanstalk-environmentsecrets": (
        "generate-docs-deploy-beanstalk-template.md",
        "Reference secrets in EB via the `environmentsecrets` namespace configured in `beanstalk.tf`",
    ),
    "fargate-build-heading": ("generate-docs-deploy-fargate-template.md", "### Build and Push Container Image"),
    "fargate-build-for-amd64": (
        "generate-docs-deploy-fargate-template.md",
        "# Build with Heroku buildpacks (no Dockerfile) for linux/amd64 — the generated Fargate tasks are",
    ),
    "fargate-deploy-heading": ("generate-docs-deploy-fargate-template.md", "### Deploy to Fargate"),
    "fargate-deploy-by-design-shape": (
        "generate-docs-deploy-fargate-template.md",
        "How an image update reaches a service depends on the shape Design chose for it",
    ),
    "fargate-express-heading": (
        "generate-docs-deploy-fargate-template.md",
        "### ECS Express Mode (web dynos on Fargate)",
    ),
    "fargate-express-resource": (
        "generate-docs-deploy-fargate-template.md",
        "are emitted as `aws_ecs_express_gateway_service`",
    ),
    "database-heading": (
        "generate-docs-rollback-database-template.md",
        "### Where the primary database is, and how to fail it back",
    ),
    "database-never-drop-the-primary": (
        "generate-docs-rollback-database-template.md",
        'Never drop the AWS database as "the copy": after the handoff it is the live primary',
    ),
}


@pytest.mark.parametrize("pin_id", sorted(MOVED_GUIDE_PINS))
def test_moved_guide_text_is_in_its_own_template_and_not_in_the_docs_fragment(pin_id: str) -> None:
    name, pin = MOVED_GUIDE_PINS[pin_id]
    assert pin in _text(name)
    assert pin not in _text("generate-docs.md")
    for other, _ in GUIDE_TEMPLATES.values():
        if other != name:
            assert pin not in _text(other), f"{other} also holds the text of {name}"


@pytest.mark.parametrize("flag", sorted(GUIDE_TEMPLATES))
def test_docs_fragment_renders_each_guide_template_only_inside_its_flag(flag: str) -> None:
    name = GUIDE_TEMPLATES[flag][0]
    docs = _text("generate-docs.md")
    lines = docs.splitlines()
    pointer = [
        f"[Render `phases/generate/{name}` here, resolving its",
        "conditional blocks and placeholders, then remove this instruction from the rendered",
        "guide.]",
    ]
    assert lines.count(pointer[0]) == 1
    at = lines.index(pointer[0])
    # The pointer is the whole body of the flag's block, so the template is never rendered outside it.
    assert lines[at - 1 : at + 4] == [f"{{{{IF {flag}}}}}", *pointer, "{{ENDIF}}"]
    # Step 1 tells the fragment to read the template, and the sentence starts with the condition.
    rules = docs.split("**Critical rules:**", 1)[1].split("### Template: MIGRATION_GUIDE.md", 1)[0]
    reads = [line for line in rules.splitlines() if f"`phases/generate/{name}`" in line]
    assert len(reads) == 1
    assert reads[0].startswith(f"- When `{flag}` is true, read `phases/generate/{name}` ")
    assert docs.count(name) == 2, f"{name} must be named only in its Step 1 rule and its pointer"


def _conditional_knowledge() -> dict[str, str]:
    """`file` -> `_when` of every `_knowledge` entry in generate.md that has a `_when`."""
    knowledge = _text("generate.md").split("_knowledge:", 1)[1].split("_fragments:", 1)[0]
    return dict(re.findall(r'- \{ file: (\S+), _when: "(.+)" \}', knowledge))


@pytest.mark.parametrize("flag", sorted(GUIDE_TEMPLATES))
def test_guide_template_is_a_conditional_knowledge_entry(flag: str) -> None:
    name, when = GUIDE_TEMPLATES[flag]
    declared = _conditional_knowledge()[f"references/phases/generate/{name}"]
    assert declared == when + "; rendered into MIGRATION_GUIDE.md by the docs fragment"
    assert (GENERATE / name).is_file()


# Every `_knowledge` file with a `_when`, and the manifest route that measures it. A file read only for some
# designs must not count against every run, and must still be measured somewhere.
CONDITIONAL_KNOWLEDGE_ROUTES = {
    "generate-docs-phase2-template.md": "generate: docs phase2 template",
    "generate-docs-prereq-cnb-template.md": "generate: docs prereq-cnb template",
    "generate-docs-dns-route53-template.md": "generate: docs dns-route53 template",
    "generate-docs-deploy-beanstalk-template.md": "generate: docs deploy-beanstalk template",
    "generate-docs-deploy-fargate-template.md": "generate: docs deploy-fargate template",
    "generate-docs-rollback-database-template.md": "generate: docs rollback-database template",
    "generate-terraform-vpc-existing.md": "generate: terraform vpc-existing step file",
    "generate-terraform-vpc-new.md": "generate: terraform vpc-new step file",
}


def test_every_conditional_knowledge_file_is_in_the_route_table() -> None:
    declared = sorted(file for file in _conditional_knowledge() if file.endswith(".md"))
    assert declared == sorted(f"references/phases/generate/{name}" for name in CONDITIONAL_KNOWLEDGE_ROUTES)


@pytest.mark.parametrize("name", sorted(CONDITIONAL_KNOWLEDGE_ROUTES))
def test_conditional_knowledge_file_is_off_the_always_on_route_and_has_its_own(name: str) -> None:
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    rel = f"references/phases/generate/{name}"
    assert rel not in routes["generate (always-on)"]["files"]
    assert routes[CONDITIONAL_KNOWLEDGE_ROUTES[name]] == {
        "orchestrator": "references/phases/generate/generate.md",
        "files": [rel],
    }
