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


def test_phase2_template_is_read_only_when_a_data_store_is_present() -> None:
    rules = _text("generate-docs.md").split("**Critical rules:**", 1)[1].split("### Template: MIGRATION_GUIDE.md", 1)[0]
    assert (
        "- When `has_data_store` is true, read `phases/generate/generate-docs-phase2-template.md` (a conditional "
        "reference template, not another fragment's output) and render it in place of the Phase 2 placeholder below"
    ) in " ".join(rules.split())
    assert "When `has_data_store` is false, omit Phase 2 entirely." in " ".join(rules.split())
    assert (PLUGIN_ROOT / "skills/heroku-to-aws/references/phases/generate/generate-docs-phase2-template.md").is_file()


def test_data_section_uses_a_defined_flag_not_an_or_expression() -> None:
    docs = _text("generate-docs.md")
    # The flag's definition moved with the rest of Step 0 into the file both worker windows load.
    assert "`has_data_store = true`" in _text("generate-design-flags.md")
    assert "`has_data_store = true`" not in docs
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
    "finish-step11-heading": (
        "generate-terraform-finish.md",
        "## Step 11: Generate `.gitignore` and `terraform.tfvars.example`",
    ),
    "finish-step11-writers-quiesced-always-present": (
        "generate-terraform-finish.md",
        "# Always present, including when dns.tf is not generated: the failback edit",
    ),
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
    # when all of them were one file. The guide and the report are not in the list: the guide worker and the report
    # worker write them (see the guide worker and report worker tests at the end of this file).
    assert [fragment_id for fragment_id, _, _ in _fragments()] == [
        "terraform",
        "terraform-fargate",
        "terraform-database",
        "terraform-cache",
        "terraform-messaging",
        "terraform-finish",
        "terraform-beanstalk",
        "terraform-beanstalk-cluster",
        "terraform-dns",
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


# The MIGRATION_GUIDE.md sections that left generate-docs.md: flag and template. generate-design-flags.md defines
# each flag. generate-docs.md reads a template only when its flag is true, so a section's text must be in its
# template and not in generate-docs.md. Both files are loaded in the guide worker window, not the Generate worker's.
GUIDE_TEMPLATES = {
    "has_cnb_app": "generate-docs-prereq-cnb-template.md",
    "has_route53_dns": "generate-docs-dns-route53-template.md",
    "has_beanstalk": "generate-docs-deploy-beanstalk-template.md",
    "has_fargate": "generate-docs-deploy-fargate-template.md",
    "has_postgres": "generate-docs-rollback-database-template.md",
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
    for other in GUIDE_TEMPLATES.values():
        if other != name:
            assert pin not in _text(other), f"{other} also holds the text of {name}"


@pytest.mark.parametrize("flag", sorted(GUIDE_TEMPLATES))
def test_docs_fragment_renders_each_guide_template_only_inside_its_flag(flag: str) -> None:
    name = GUIDE_TEMPLATES[flag]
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
def test_guide_template_flag_is_defined_in_the_flags_file_and_the_template_is_not_generate_worker_knowledge(
    flag: str,
) -> None:
    name = GUIDE_TEMPLATES[flag]
    assert f"`{flag} = true`" in _text("generate-design-flags.md")
    # A `_knowledge` entry is loaded by the worker that runs generate.md, which is the Generate worker.
    assert name not in _text("generate.md")
    assert (GENERATE / name).is_file()


# Every `_knowledge` file with a `_when`, and the manifest route that measures it. A file read only for some
# designs must not count against every run, and must still be measured somewhere.
CONDITIONAL_KNOWLEDGE_ROUTES = {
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


# A `_when` trigger is prose the worker evaluates. A fragment that is skipped by mistake leaves no file, and
# "generated or listed in generation-warnings.json" would accept the warning Step 10 writes for it. So every
# conditional fragment that owns a terraform/*.tf file has that file in a `_postconditions` existence assert.
CONDITIONAL_TERRAFORM_OUTPUTS = {
    "terraform-fargate": "terraform/compute.tf",
    "terraform-database": "terraform/database.tf",
    "terraform-cache": "terraform/cache.tf",
    "terraform-messaging": "terraform/messaging.tf",
    "terraform-beanstalk": "terraform/beanstalk.tf",
    # No Terraform for the environment itself: no released provider can express a
    # Cluster environment, so the workflow is this fragment's gated output.
    "terraform-beanstalk-cluster": ".github/workflows/deploy-eb-cluster.yml",
    "terraform-dns": "terraform/dns.tf",
    "eks-generate": "terraform/eks.tf",
}
STEP_FILE_GATE = (
    "  - _assert: \"if aws-design.json has a service whose aws_service is 'Fargate' or 'ALB', terraform/compute.tf "
    "exists; if one contains 'RDS PostgreSQL' or 'Aurora PostgreSQL', terraform/database.tf exists; if one is "
    "'ElastiCache Valkey' or 'ElastiCache Redis', terraform/cache.tf exists; if one is 'Amazon MSK', "
    "terraform/messaging.tf exists. A generation-warnings.json entry does not stand in for any of these files.\"\n"
    "    _on_failure: _halt_and_inform\n"
)
ASSEMBLER_STEP_FILE_CHECKS = (
    '- If any service has `aws_service: "Fargate"` or `aws_service: "ALB"` → `terraform/compute.tf` must exist',
    '- If any service has an `aws_service` containing `"RDS PostgreSQL"` or `"Aurora PostgreSQL"` → '
    "`terraform/database.tf` must exist",
    '- If any service has `aws_service: "ElastiCache Valkey"` or `aws_service: "ElastiCache Redis"` → '
    "`terraform/cache.tf` must exist",
    '- If any service has `aws_service: "Amazon MSK"` → `terraform/messaging.tf` must exist',
    "- A `generation-warnings.json` entry does not stand in for `compute.tf`, `database.tf`, `cache.tf` or "
    "`messaging.tf`",
)


def _postcondition_asserts() -> list[str]:
    phase = _text("generate.md")
    front = phase[4 : phase.index("\n---", 4)]
    block = front.split("\n_postconditions:\n", 1)[1].split("\n_forbids_files:", 1)[0]
    return re.findall(r'(?m)^  - _assert: "(.*)"$', block)


def test_every_conditional_terraform_fragment_is_in_the_output_table() -> None:
    conditional = {
        fid
        for fid, trigger, _file in _fragments()
        if "_when" in trigger and (fid.startswith("terraform") or fid == "eks-generate")
    }
    assert conditional == set(CONDITIONAL_TERRAFORM_OUTPUTS)


@pytest.mark.parametrize("fragment_id", sorted(CONDITIONAL_TERRAFORM_OUTPUTS))
def test_conditional_terraform_fragment_output_has_an_existence_gate(fragment_id: str) -> None:
    output = CONDITIONAL_TERRAFORM_OUTPUTS[fragment_id]
    assert any(f"{output} exists" in assertion for assertion in _postcondition_asserts())


def test_step_file_gate_is_a_halting_postcondition_that_a_warning_cannot_satisfy() -> None:
    assert STEP_FILE_GATE in _text("generate.md")


@pytest.mark.parametrize("check", ASSEMBLER_STEP_FILE_CHECKS)
def test_assembler_cross_checks_each_step_file(check: str) -> None:
    checks = _text("generate-assemble.md").split("**Cross-reference checks:**", 1)[1].split("\n**", 1)[0]
    assert check in checks.splitlines()


# The report is written in a third worker window. generate.md keeps the dispatch in the main window, the phase
# file that worker gets is generate-report-worker.md, and every check stays in generate.md's Finish Generate section.
GUIDE_WORKER_HEADING = "## Guide worker (main window, after the Generate worker returns)"
REPORT_WORKER_HEADING = "## Report worker (main window, after the guide worker returns)"
FINISH_HEADING = "## Finish Generate in the main window"
AI_TRACK_HEADING = "## Step: AI track"
REPORT_WORKER_BRIEF = "generate-report-worker.md"


def _frontmatter(name: str = "generate.md") -> str:
    text = _text(name)
    return text[4 : text.index("\n---", 4)]


def _prose(text: str) -> str:
    """`text` with blockquote markers dropped and every whitespace run collapsed, so a wrapped sentence matches."""
    return " ".join(re.sub(r"(?m)^\s*>\s?", "", text).split())


def _report_worker_section() -> str:
    return _text("generate.md").split(REPORT_WORKER_HEADING, 1)[1].split(FINISH_HEADING, 1)[0]


def _finish_generate_section() -> str:
    return _text("generate.md").split(FINISH_HEADING, 1)[1].split(AI_TRACK_HEADING, 1)[0]


def test_report_is_not_a_fragment_of_the_generate_worker() -> None:
    front = _frontmatter()
    assert "_id: report" not in front
    assert all("generate-report" not in file for _, _, file in _fragments())
    # Terraform still needs the scoped shell for the policy checker, so the Generate worker's tier does not change.
    assert "\n_exec:\n  _agent: rwx\n" in front


def test_generate_worker_self_check_skips_the_report_and_the_gate_still_requires_it() -> None:
    lines = _frontmatter().splitlines()
    assert (
        '  - { file: migration-report.html, _when: "every run; the report worker writes it after this worker returns '
        "(§ Report worker), so this worker's self-check skips it\" }"
    ) in lines
    assert "  - migration-report.html" not in lines
    gate = _frontmatter().split("_postconditions:\n", 1)[1].splitlines()[0]
    assert gate.startswith("  - _check_file_exists: [") and " migration-report.html," in gate


def test_report_worker_is_dispatched_right_before_finish_generate_with_its_phase_file() -> None:
    phase = _text("generate.md")
    assert phase.count(REPORT_WORKER_HEADING) == 1
    # The last h2 before Finish Generate, so the report exists when the checks run.
    assert phase[: phase.index(FINISH_HEADING)].rsplit("\n## ", 1)[1].startswith("Report worker (main window")
    section = _report_worker_section()
    blocks = re.findall(r"^```\n(.*?)^```$", section, flags=re.S | re.M)
    assert len(blocks) == 1
    assert blocks[0].splitlines() == [
        "Skill: heroku-to-aws",
        "Skill root: <absolute path to the skill directory>",
        "Phase: generate",
        f"Phase file: references/phases/generate/{REPORT_WORKER_BRIEF}",
        "Migration dir: <the absolute $MIGRATION_DIR>",
        "Input artifacts (Read these): <comma-joined paths of this phase's _input artifacts already on disk>",
    ]
    assert (GENERATE / REPORT_WORKER_BRIEF).is_file()
    assert (PLUGIN_ROOT / "agents/generic-phase-worker-rw.md").is_file()


REPORT_WORKER_RULES = {
    "dispatch-only-after-worker-done": (
        "Only when the Generate worker and the guide worker both returned `WORKER_DONE`, dispatch "
        "`aws-startup-advisor:generic-phase-worker-rw` per `INTERPRETER.md` § How to dispatch, with this context "
        "block:"
    ),
    # The main window fills the block from what it holds; it never opens the report rules to list their inputs.
    "other-report-inputs-come-from-the-migration-dir": (
        "The other files that `generate-report.md` § Inputs names (`MIGRATION_GUIDE.md`, `scenarios/`, the AI "
        "artifacts) are in the migration directory, and the report worker takes them from there."
    ),
    "main-window-does-not-open-the-report-rules": (
        "The main window does not open `generate-report.md` to fill this block."
    ),
    "blocked-or-missing-report-is-not-stamped": (
        "- When any of the three workers returns `WORKER_BLOCKED`, or `MIGRATION_GUIDE.md`, `README.md` or "
        "`migration-report.html` is absent afterwards, Generate does not advance (`INTERPRETER.md` § How to "
        'dispatch: "Do NOT advance"). A `MIGRATION_GUIDE.md`, `README.md`, `migration-report.html` or '
        "`report-validation-status.json` left by an earlier Generate run does not count: write "
        '`report-validation-status.json` as `{"report_status": "not_run"}`. Still run "Finish Generate" steps 0 and '
        "1, so `integration-validation.json` and `artifact-validation-status.json` are from this run, and skip steps "
        "2 and 3. Then run the gate, which fails closed on the `not_run` stamp."
    ),
    # A lost report is recovered by the report worker alone: re-running the earlier workers re-authors terraform/
    # and the guide.
    "recovery-redispatches-only-the-report-worker": (
        "- Recovery when only the report worker failed (the Generate worker and the guide worker returned "
        '`WORKER_DONE`): dispatch the report worker again with the same context block, then run "Finish Generate" '
        "steps 0 to 3 and the gate. Do not re-run the Generate worker or the guide worker for a missing report: they "
        "re-author `terraform/` and `MIGRATION_GUIDE.md`."
    ),
    "inline-on-a-host-without-sub-agents": (
        "- When the host has no sub-agent tool, run `generate-report-worker.md` inline at this step (it loads "
        '`generate-report.md`), after the guide work and before "Finish Generate".'
    ),
    "generate-worker-skips-the-section": "The Generate worker skips this section: a worker never dispatches.",
    "report-worker-runs-no-command": "The report worker writes `migration-report.html` and runs no command.",
    "report-has-its-own-window": (
        "`migration-report.html` is written in a third worker window, so the report rules do not share a window "
        "with the Terraform rules or the guide rules."
    ),
}


@pytest.mark.parametrize("rule_id", sorted(REPORT_WORKER_RULES))
def test_report_worker_section_states_rule(rule_id: str) -> None:
    assert REPORT_WORKER_RULES[rule_id] in _prose(_report_worker_section())


FINISH_GENERATE_SCRIPTS = (
    "integration-validation.py",
    "validate-migration-artifacts.py",
    "validate-migration-report.py",
    "validate-heroku-migration-report.py",
)


@pytest.mark.parametrize("script", FINISH_GENERATE_SCRIPTS)
def test_finish_generate_still_runs_every_check_in_the_main_window(script: str) -> None:
    commands = [line.strip() for line in _finish_generate_section().splitlines() if line.strip().startswith("python3 ")]
    assert any(f'/{script}"' in command for command in commands)
    # The dispatch section hands the report worker no command.
    assert script not in _report_worker_section()
    assert "python3" not in _report_worker_section()


def test_report_worker_brief_loads_the_report_rules_and_no_other_file() -> None:
    brief = _text(REPORT_WORKER_BRIEF)
    assert not brief.startswith("---"), "the brief has no frontmatter: no fragments, assembler or gates"
    assert "Load `generate-report.md` and follow every step." in brief.splitlines()
    assert set(re.findall(r"`([^`\s]+\.md)`", brief)) == {"generate-report.md", "generate.md"}
    assert "no fragments to trigger, no assembler to run and no gates to evaluate" in _prose(brief)


FORBIDDEN_FILES = ("heroku-resource-inventory.json", "preferences.json", "aws-design.json", "estimation-infra.json")


def test_forbidden_files_are_the_ones_generate_declares() -> None:
    declared = _frontmatter().split("_forbids_files:\n", 1)[1].splitlines()
    assert declared == [f"  - {name}" for name in FORBIDDEN_FILES]


@pytest.mark.parametrize("name", FORBIDDEN_FILES)
def test_report_worker_brief_names_each_forbidden_file(name: str) -> None:
    scope = _prose(_text(REPORT_WORKER_BRIEF).split("## Scope\n", 1)[1].split("\n## ", 1)[0])
    assert "`generate.md`'s Scope Boundary and `_forbids_files` still apply in this window:" in scope
    assert f"`{name}`" in scope.split("- Do not write ", 1)[1].split(" - ", 1)[0]


def test_report_worker_brief_writes_only_the_report() -> None:
    assert "- The only file this worker writes is `migration-report.html`." in _text(REPORT_WORKER_BRIEF).splitlines()


REPORT_WORKER_BRIEF_RULES = {
    "policy-verdict-is-already-on-disk": (
        "`validation-report.json` is already on disk when this worker runs: the Generate worker's assembler wrote it."
    ),
    "policy-verdict-is-listed-in-the-pack": (
        "List it among the pack files in Appendix E, as `generate-report.md` § Parameters says."
    ),
    "policy-verdict-is-not-read": (
        "Do not read it: the report states no Terraform status, and the completion gate checks the verdict."
    ),
    "no-command": "This worker runs no command.",
    "validators-run-in-the-main-window": (
        "The integration check and both report validators run in the main window after this worker returns."
    ),
    "self-check-is-the-report-step-3-list": "The self-check is the in-fragment list in `generate-report.md` Step 3.",
    "worker-done-line": "- `WORKER_DONE | phase=generate | artifacts=migration-report.html`",
    "worker-blocked-line": "- `WORKER_BLOCKED | phase=generate | reason=<short reason>`",
}


@pytest.mark.parametrize("rule_id", sorted(REPORT_WORKER_BRIEF_RULES))
def test_report_worker_brief_states_rule(rule_id: str) -> None:
    assert REPORT_WORKER_BRIEF_RULES[rule_id] in _prose(_text(REPORT_WORKER_BRIEF))


@pytest.mark.parametrize(
    "banned",
    ("python3", "$PLUGIN_ROOT/", "<SKILL_BASE>", *FINISH_GENERATE_SCRIPTS),
    ids=("python3", "plugin-root", "skill-base", *FINISH_GENERATE_SCRIPTS),
)
def test_report_worker_brief_names_no_command(banned: str) -> None:
    assert banned not in _text(REPORT_WORKER_BRIEF)


def test_report_rules_still_leave_validation_to_the_main_window() -> None:
    report = _text("generate-report.md")
    assert "**Blocking validation runs in the MAIN window, not here.**" in report


WRITTEN_AFTER = "Written after this report by the completion step: "


def test_the_report_lists_the_policy_verdict_as_a_pack_file_not_a_later_output() -> None:
    """validation-report.json exists when the report worker runs, so the report must not call it a later output."""
    report = _text("generate-report.md")
    assert "`generation-warnings.json`, and `validation-report.json` when present" in report
    assert WRITTEN_AFTER + "`heroku-estate.xlsx`, `plan.json` (when their writers succeed)" in report
    assert "runs before `validation-report.json` exists" not in report
    assert "`validation-report.json` exists when the report is written" in report
    for chunk in report.split(WRITTEN_AFTER)[1:]:
        assert "validation-report.json" not in chunk.split('"', 1)[0]


@pytest.mark.parametrize("fixture", ["heroku-generate", "heroku-ai-combined"])
def test_the_fixture_reports_list_the_policy_verdict_as_a_pack_file(fixture: str) -> None:
    html = (PLUGIN_ROOT / "fixtures" / fixture / "after-generate" / "migration-report.html").read_text(encoding="utf-8")
    later = html.split(WRITTEN_AFTER, 1)[1].split("</p>", 1)[0]
    assert "validation-report.json" not in later and "heroku-estate.xlsx" in later and "plan.json" in later
    assert "<li><code>validation-report.json</code>" in html.split(WRITTEN_AFTER, 1)[0]


REPORT_ROUTE = "generate: report worker window (every run)"
REPORT_ROUTE_FILES = [
    f"references/phases/generate/{REPORT_WORKER_BRIEF}",
    "references/phases/generate/generate-report.md",
    "references/vendored/report/report-appendix-skeleton.md",
]


def test_report_files_are_measured_in_the_report_window_and_not_in_the_generate_worker_window() -> None:
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    for rel in REPORT_ROUTE_FILES:
        assert rel not in routes["generate (always-on)"]["files"]
    assert routes[REPORT_ROUTE] == {
        "orchestrator": "references/phases/generate/generate.md",
        "files": REPORT_ROUTE_FILES,
    }


def test_assembler_does_not_wait_for_the_report() -> None:
    assemble = _text("generate-assemble.md")
    reads = _frontmatter("generate-assemble.md").split("_reads:\n", 1)[1].split("_produces:", 1)[0]
    assert "report" not in reads
    intro = assemble.split("# Generate — Validate and Assemble", 1)[1].split("## Step 3:", 1)[0]
    assert "generate-report.md" not in intro
    assert (
        "`migration-report.html` is written after this assembler returns, by the report worker (`generate.md` § "
        "Report worker), and is not required here."
    ) in _prose(intro)


# The always-on route is not a whole window: Design guarantees one of the two VPC modes, so every run also loads
# one VPC step file. The manifest says so next to the route, with the two line counts.
VPC_STEP_FILES = {"generate-terraform-vpc-existing.md": 34, "generate-terraform-vpc-new.md": 137}


def test_manifest_says_the_always_on_route_leaves_out_the_one_vpc_file_every_run_loads() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert (
        "The always-on Generate route is the part of the `rwx` worker window that every design loads: generate.md, "
        "the `_always` fragments and the assembler. Every run also loads exactly one of the two VPC step files (34 or "
        "137 lines); they have their own routes because the tool does not evaluate `_when`."
    ) in manifest["_what_this_is"]
    assert "is the `rwx` worker window:" not in manifest["_what_this_is"]
    for name, lines in VPC_STEP_FILES.items():
        assert len(_text(name).splitlines()) == lines
        assert f"references/phases/generate/{name}" not in manifest["routes"]["generate (always-on)"]["files"]


# ---- The design flags: one file that both the Generate worker window and the guide worker window load. ----

FLAGS_FILE = "generate-design-flags.md"
DESIGN_FLAG_PINS = {
    "has_fargate": '| Fargate present       | Any service with `aws_service == "Fargate"` or `aws_service == "ALB"`',
    "has_express": "| `has_express = true`       |",
    "has_eks": "| `has_eks = true`           |",
    "has_postgres": "| `has_postgres = true`      |",
    "has_data_store": "| Any data store present | Any of the Postgres, Redis, or Kafka conditions above",
    "has_private_space": "| Private Space present | Any inventory resource with `resource_type == \"space\"`",
    "also-extract": "Also extract:",
    "eb_processes": "- `eb_processes[]` — per app, one entry per Elastic Beanstalk service",
    "fargate_processes": "- `fargate_processes[]` — per app, one entry per Fargate service",
    "app_containerization_method": "- `app_containerization_method` — per app, resolved as in `generate-terraform.md` Step 5.5",
    "has_cnb_app": "`has_cnb_app = true` when any app resolves to `\"cnb_heroku_builder\"`",
    "dns_strategy": "- `dns_strategy` — from `preferences.json`.data.dns_strategy",
    "dns_hostnames": "- `dns_hostnames[]` — one entry per `custom_domains[]` hostname",
    "target_kind-from-the-web-formation": "`target_kind` is resolved from that app's **web** formation",
    "eligible_hostnames": '- `eligible_hostnames[]` — the `dns_hostnames[]` entries with `target_kind` `"alb"` or `"eb"`',
    "has_route53_dns": '`has_route53_dns = true` when `dns_strategy == "route53"` AND `eligible_hostnames` is non-empty',
}


@pytest.mark.parametrize("pin_id", sorted(DESIGN_FLAG_PINS))
def test_design_flag_is_defined_in_the_flags_file_and_not_in_the_guide_file(pin_id: str) -> None:
    pin = DESIGN_FLAG_PINS[pin_id]
    assert pin in _text(FLAGS_FILE)
    assert pin not in _text("generate-docs.md")


# Every definition that moved from generate-docs.md Step 0, by name and in order, so a deleted table row or list item
# fails here even when no other test reads that definition.
DESIGN_FLAG_TABLE_FLAGS = [
    "has_beanstalk",
    "has_beanstalk_cluster",
    "has_beanstalk_web",
    "has_fargate",
    "has_fargate_web",
    "has_alb",
    "has_express",
    "has_blue_green",
    "has_eks",
    "has_postgres",
    "has_redis",
    "has_kafka",
    "has_data_store",
    "has_private_space",
]
DESIGN_FLAG_EXTRACTED_NAMES = [
    "deferred_addons[]",
    "all_services[]",
    "target_region",
    "heroku_apps[]",
    "space_name",
    "express_app_names",
    "beanstalk_web_apps[]",
    "eb_processes[]",
    "fargate_processes[]",
    "postgres_engine",
    "migration_approach",
    "migration_method",
    "containerization_status",
    "containerization_method",
    "app_containerization_method",
    "cnb_builder_tag",
    "target_exit_date",
    "dns_strategy",
    "custom_domains[]",
    "dns_hostnames[]",
    "eligible_hostnames[]",
]


def test_flags_file_defines_every_flag_and_extracted_name_that_moved() -> None:
    body = _text(FLAGS_FILE).split("\n---\n", 1)[1]
    table, extracted = body.split("\nAlso extract:\n", 1)
    assert table.strip().startswith(
        "Scan `aws-design.json`.services[] to determine which compute and data store types exist in the design:"
    )
    assert re.findall(r"(?m)^\|.*\| `(\w+) = true`\s*\|$", table) == DESIGN_FLAG_TABLE_FLAGS
    assert re.findall(r"(?m)^- `([^`]+)` — ", extracted) == DESIGN_FLAG_EXTRACTED_NAMES
    assert [line for line in extracted.splitlines() if line and not line.startswith("- `")] == []


def test_flags_file_has_no_frontmatter_and_names_no_other_file_to_load() -> None:
    flags = _text(FLAGS_FILE)
    assert not flags.startswith("---"), "the flags file is not a fragment: nothing triggers it"
    header = flags.split("\n---\n", 1)[0]
    assert "Shared by two windows: the Generate worker's and the guide worker's." in _prose(header)
    assert "It writes no file." in _prose(header)


def test_terraform_core_loads_the_flags_file_before_step_1() -> None:
    core = _text("generate-terraform.md")
    overview = core.split("## Overview\n", 1)[1].split("\n## ", 1)[0]
    assert "Load `generate-design-flags.md` before Step 1." in _prose(overview)
    assert core.index("Load `generate-design-flags.md` before Step 1.") < core.index("## Step 0:")


def test_guide_file_step_0_points_at_the_flags_file() -> None:
    docs = _text("generate-docs.md")
    step_0 = docs.split("## Step 0: Detect Data Store Presence\n", 1)[1].split("\n---\n", 1)[0]
    assert _prose(step_0).startswith(
        "Load `generate-design-flags.md` and resolve every flag and derived list it defines."
    )


TERRAFORM_FILES_THAT_CITE_THE_FLAGS = {
    "generate-terraform.md": 4,  # the load sentence and three citations
    "generate-terraform-dns.md": 2,
    "generate-terraform-finish.md": 1,
}


@pytest.mark.parametrize("name", sorted(TERRAFORM_FILES_THAT_CITE_THE_FLAGS))
def test_terraform_file_cites_the_flags_file_for_what_step_0_defined(name: str) -> None:
    assert _text(name).count("`generate-design-flags.md`") == TERRAFORM_FILES_THAT_CITE_THE_FLAGS[name]


def test_no_generate_worker_file_cites_step_0_of_the_guide_file() -> None:
    # generate-docs.md is not in the Generate worker window, so a definition cited from there would be unreadable.
    for path in sorted(GENERATE.glob("generate-terraform*.md")) + [GENERATE / "generate-eks.md"]:
        assert "`generate-docs.md` Step 0" not in path.read_text(encoding="utf-8"), path.name


# ---- The guide worker: MIGRATION_GUIDE.md, README.md and the migration scripts are written in a second window. ----

GUIDE_WORKER_BRIEF = "generate-guide-worker.md"
GUIDE_WINDOW_FILES = ("generate-docs.md", "generate-docs-data.md", "generate-docs-eks-template.md", GUIDE_WORKER_BRIEF)
EKS_TEMPLATE = "generate-docs-eks-template.md"


def _guide_worker_section() -> str:
    return _text("generate.md").split(GUIDE_WORKER_HEADING, 1)[1].split(REPORT_WORKER_HEADING, 1)[0]


def _brief_section(heading: str) -> str:
    return _text(GUIDE_WORKER_BRIEF).split(f"## {heading}\n", 1)[1].split("\n## ", 1)[0]


def test_guide_files_are_not_fragments_or_knowledge_of_the_generate_worker() -> None:
    front = _frontmatter()
    assert "_id: docs" not in front
    assert "generate-docs" not in front
    assert all("generate-docs" not in file for _, _, file in _fragments())
    assert sorted(_conditional_knowledge()) == [
        "references/phases/generate/generate-terraform-vpc-existing.md",
        "references/phases/generate/generate-terraform-vpc-new.md",
    ]
    # Terraform still needs the scoped shell for the policy checker, so the Generate worker's tier does not change.
    assert "\n_exec:\n  _agent: rwx\n" in front


@pytest.mark.parametrize("name", ("MIGRATION_GUIDE.md", "README.md"))
def test_generate_worker_self_check_skips_the_guide_files_and_the_gate_still_requires_them(name: str) -> None:
    lines = _frontmatter().splitlines()
    assert (
        f'  - {{ file: {name}, _when: "every run; the guide worker writes it after this worker returns '
        "(§ Guide worker), so this worker's self-check skips it\" }"
    ) in lines
    assert f"  - {name}" not in lines
    gate = _frontmatter().split("_postconditions:\n", 1)[1].splitlines()[0]
    assert gate.startswith("  - _check_file_exists: [") and f" {name}," in gate


GUIDE_GATE_ASSERTS = (
    "MIGRATION_GUIDE.md has Prerequisites, Verification, Cutover, and Rollback sections, in that order",
    "README.md lists the artifacts",
    "if Postgres is in the design, scripts/migrate-postgres.sh exists; if Redis is in the design, "
    "scripts/migrate-redis.sh exists",
)


@pytest.mark.parametrize("text", GUIDE_GATE_ASSERTS)
def test_main_window_gate_still_re_reads_what_the_guide_worker_wrote(text: str) -> None:
    assert any(text in assertion for assertion in _postcondition_asserts())


def test_guide_worker_is_dispatched_right_before_the_report_worker_with_its_phase_file() -> None:
    phase = _text("generate.md")
    assert phase.count(GUIDE_WORKER_HEADING) == 1
    # The last h2 before Report worker, so the guide exists when the report worker reads it.
    assert phase[: phase.index(REPORT_WORKER_HEADING)].rsplit("\n## ", 1)[1].startswith("Guide worker (main window")
    blocks = re.findall(r"^```\n(.*?)^```$", _guide_worker_section(), flags=re.S | re.M)
    assert len(blocks) == 1
    assert blocks[0].splitlines() == [
        "Skill: heroku-to-aws",
        "Skill root: <absolute path to the skill directory>",
        "Phase: generate",
        f"Phase file: references/phases/generate/{GUIDE_WORKER_BRIEF}",
        "Migration dir: <the absolute $MIGRATION_DIR>",
        "Input artifacts (Read these): <comma-joined paths of this phase's _input artifacts already on disk>, "
        "<the absolute path of generation-warnings.json>",
    ]
    assert (GENERATE / GUIDE_WORKER_BRIEF).is_file()
    assert (PLUGIN_ROOT / "agents/generic-phase-worker-rw.md").is_file()


GUIDE_WORKER_RULES = {
    "guide-has-its-own-window": (
        "`MIGRATION_GUIDE.md`, `README.md` and the database migration scripts are written in a second worker window, "
        "so the guide rules do not share a window with the Terraform rules."
    ),
    "generate-worker-skips-the-section": "The Generate worker skips this section: a worker never dispatches.",
    "dispatch-only-after-worker-done": (
        "Only when the Generate worker returned `WORKER_DONE`, dispatch `aws-startup-advisor:generic-phase-worker-rw` "
        "per `INTERPRETER.md` § How to dispatch, with this context block:"
    ),
    "after-generate-because-of-warnings-and-files": (
        "The guide worker runs after the Generate worker because it reads `generation-warnings.json` and lists in "
        "`README.md` the files that are on disk."
    ),
    "before-report-because-the-report-needs-the-guide": (
        "It runs before the report worker because `generate-report.md` § Inputs requires `MIGRATION_GUIDE.md`."
    ),
    "main-window-does-not-open-the-guide-rules": (
        "The main window does not open `generate-docs.md` to fill this block."
    ),
    "guide-worker-outputs": (
        "The guide worker writes `MIGRATION_GUIDE.md`, `README.md` and, for the designs that have them, "
        "`scripts/migrate-postgres.sh` and `scripts/migrate-redis.sh`."
    ),
    "guide-worker-runs-no-command": 'It runs no command. Every check stays in "Finish Generate" below.',
    "blocked-generate-worker-stops-the-guide-worker": (
        "- When the Generate worker returned `WORKER_BLOCKED`, do not dispatch the guide worker."
    ),
    "blocked-or-missing-guide-stops-the-report-worker": (
        "When the guide worker returns `WORKER_BLOCKED`, or `MIGRATION_GUIDE.md` or `README.md` is absent "
        "afterwards, do not dispatch the report worker."
    ),
    "blocked-run-is-stamped-not-run": (
        "In both cases Generate does not advance: follow the first rule of § Report worker (the `not_run` stamp, "
        '"Finish Generate" steps 0 and 1, then the gate).'
    ),
    "a-guide-from-an-earlier-run-does-not-count": (
        "A `MIGRATION_GUIDE.md` or `README.md` left by an earlier Generate run does not count."
    ),
    "recovery-redispatches-the-guide-worker-then-the-report-worker": (
        "- Recovery when only the guide worker failed (the Generate worker returned `WORKER_DONE`): dispatch the "
        'guide worker again with the same context block, then the report worker, then run "Finish Generate" steps 0 '
        "to 3 and the gate. Do not re-run the Generate worker for a missing guide: it re-authors `terraform/`."
    ),
    "inline-on-a-host-without-sub-agents": (
        "- When the host has no sub-agent tool, run `generate-guide-worker.md` inline at this step (it loads "
        "`generate-docs.md`), after the Generate work and before the report."
    ),
}


@pytest.mark.parametrize("rule_id", sorted(GUIDE_WORKER_RULES))
def test_guide_worker_section_states_rule(rule_id: str) -> None:
    assert GUIDE_WORKER_RULES[rule_id] in _prose(_guide_worker_section())


def test_guide_worker_section_hands_the_worker_no_command() -> None:
    section = _guide_worker_section()
    for banned in ("python3", "$PLUGIN_ROOT/", "<SKILL_BASE>", "chmod", *FINISH_GENERATE_SCRIPTS):
        assert banned not in section


def test_the_first_report_worker_rule_is_the_not_run_stamp_the_guide_section_points_at() -> None:
    first = _prose(_report_worker_section().split("\n- ", 2)[1])
    assert first.startswith("When any of the three workers returns `WORKER_BLOCKED`")
    assert '`{"report_status": "not_run"}`' in first
    assert "which fails closed on the `not_run` stamp." in first


GENERATE_ORIENTATION_RULES = {
    "fragments-are-terraform-and-eks": (
        "Composed of the terraform fragments + an EKS-generate fragment + one cross-artifact validator assembler"
    ),
    "guide-and-report-are-not-fragments": (
        "The guide and the report are not among these fragments: a second worker, the guide worker, writes "
        "`MIGRATION_GUIDE.md`, `README.md` and the database migration scripts after the Generate worker returns (§ "
        "Guide worker), and a third worker, the report worker, writes `migration-report.html` after the guide worker "
        "returns (§ Report worker)."
    ),
    "no-worker-can-run-the-main-window-checks": (
        "the dispatched Generate worker's shell is scoped to the policy checker only, and the guide worker (§ Guide "
        "worker) and the report worker (§ Report worker) have no shell (none of the three can run either script), so "
        'those checks are part of _finishing_ the artifacts and happen in the "Finish Generate" step below, after '
        "all three workers return."
    ),
}


@pytest.mark.parametrize("rule_id", sorted(GENERATE_ORIENTATION_RULES))
def test_generate_orientation_describes_three_workers(rule_id: str) -> None:
    intro = _text("generate.md").split("## Orientation", 1)[1].split(GUIDE_WORKER_HEADING, 1)[0]
    assert GENERATE_ORIENTATION_RULES[rule_id] in _prose(intro)


def test_guide_worker_brief_has_no_frontmatter_and_names_only_the_files_it_loads() -> None:
    brief = _text(GUIDE_WORKER_BRIEF)
    assert not brief.startswith("---"), "the brief has no frontmatter: no fragments, assembler or gates"
    assert "no fragments to trigger, no assembler to run and no gates to evaluate" in _prose(brief)
    assert set(re.findall(r"`([^`\s]+\.md)`", brief)) == {
        "generate.md",
        "generate-design-flags.md",
        "generate-docs-data.md",
        "generate-docs.md",
        "generate-docs-eks-template.md",
        "MIGRATION_GUIDE.md",
        "README.md",
    }


def test_guide_worker_brief_loads_its_files_in_order_each_behind_its_condition() -> None:
    steps = [" ".join(step.split()) for step in re.split(r"\n(?=\d+\. )", _brief_section("What to do")) if step[:1].isdigit()]
    assert steps[:3] == [
        "1. Load `generate-design-flags.md` and resolve every flag and derived list it defines.",
        "2. When `has_data_store` is true, load `generate-docs-data.md` and follow every step (its Step 4 is a rule "
        "for the commands the guide prints, not a command to run).",
        "3. Load `generate-docs.md` and follow every step.",
    ]
    assert steps[3].startswith(
        "4. When `has_eks` is true, load `generate-docs-eks-template.md` and add its sections to `MIGRATION_GUIDE.md` "
        "where that file says."
    )
    assert len(steps) == 4


@pytest.mark.parametrize("name", FORBIDDEN_FILES)
def test_guide_worker_brief_names_each_forbidden_file(name: str) -> None:
    scope = _prose(_brief_section("Scope"))
    assert "`generate.md`'s Scope Boundary and `_forbids_files` still apply in this window:" in scope
    assert f"`{name}`" in scope.split("- Do not write ", 1)[1].split(" - ", 1)[0]


GUIDE_WORKER_BRIEF_RULES = {
    "writes-only-the-guide-files": (
        "- The only files this worker writes are `MIGRATION_GUIDE.md`, `README.md`, `scripts/migrate-postgres.sh` "
        "and `scripts/migrate-redis.sh`."
    ),
    "writes-nothing-the-generate-worker-owns": (
        "- Write nothing under `terraform/`, `kubernetes/` or `.github/`, and do not edit "
        "`generation-warnings.json` or `validation-report.json`: the Generate worker wrote them."
    ),
    "generate-worker-output-is-on-disk": (
        "The Generate worker returned before this worker was dispatched, so `terraform/`, "
        "`generation-warnings.json`, `validation-report.json` and, for the designs that have them, `kubernetes/` "
        "and `.github/workflows/` are in the migration directory."
    ),
    "reads-the-warnings-file": (
        "- Read `generation-warnings.json` where `generate-docs.md` asks whether warnings exist."
    ),
    "readme-lists-what-is-on-disk": "- List in `README.md` the files that exist in the migration directory.",
    "names-come-from-the-rules-not-the-tf-files": (
        "- Do not parse the `.tf` files for names, with the two exceptions below: `generate-design-flags.md` and "
        "`generate-docs.md` give the rule for every name the guide prints except `<eb_app_slug>` and the promote "
        "pair."
    ),
    "project-name-and-environment-come-from-the-tfvars-example": (
        "- Where `generate-docs.md` or a template takes `project_name` or `environment` from `terraform.tfvars` or "
        "`var.*`, read the value from `terraform/terraform.tfvars.example`, the file the Generate worker wrote "
        "(`terraform.tfvars` does not exist until the user copies it)."
    ),
    "promote-pair-is-not-resolved-from-the-pipeline-alone": (
        "- Do not resolve `promote_pair` from the pipeline alone. `generate-docs.md` cites § `promote.yml` for the "
        "rest of the rule; that section is in a file this worker does not load, and the Generate worker already "
        "applied it."
    ),
    "promote-pair-is-read-from-promote-yml": (
        "`promote_pair` is true only when `.github/workflows/promote.yml` exists, the app's generated application "
        "name is that file's `PRODUCTION_APP` and the file has a `STAGING_APP` entry."
    ),
    "staging-names-are-read-from-promote-yml": (
        "Then read the staging application name from `STAGING_APP` and one staging environment name from "
        "`STAGING_ENVIRONMENT`."
    ),
    "promote-pair-is-false-otherwise": "In every other case `promote_pair` is false.",
    "verify-check-is-done-by-reading-the-script": (
        "Do the `--verify` check of `generate-docs.md` Step 5 by reading `scripts/migrate-postgres.sh`, not by "
        "running it: confirm that its `--verify` mode has no `pg_dump` or `pg_restore` call."
    ),
    "stub-run-does-not-block": "Do not block on the stub run that line names.",
    "unwritable-script-blocks": (
        "A script this worker cannot write is a `WORKER_BLOCKED` reason: this worker does not edit "
        "`generation-warnings.json`, so the failure has no other channel."
    ),
    "eb-slug-is-not-computed-in-this-window": (
        "- When the design has two or more Elastic Beanstalk apps, do not compute `<eb_app_slug>`. The rule those "
        "two files cite as § EB name resolution is in a file this worker does not load, and the Generate worker "
        "already resolved it."
    ),
    "eb-names-are-read-from-beanstalk-tf": (
        "Read each app's names from `terraform/beanstalk.tf`: the `aws_elastic_beanstalk_application` whose "
        "`description` is `Migrated from Heroku app: <heroku_app>` holds that app's application name in `name`, "
        "and each `aws_elastic_beanstalk_environment` whose `application` refers to it holds one environment name "
        "in `name`."
    ),
    "eb-names-are-printed-as-written": (
        "Replace `${var.project_name}` with that `project_name` value and print the rest of each name as written, "
        "never recomputed."
    ),
    "one-eb-app-has-no-slug": "With one Elastic Beanstalk app the names have no slug.",
    "no-command": "This worker runs no command, so the scripts it writes do not have the executable bit, and no later "
                  "step of Generate sets it.",
    "scripts-are-started-through-bash": (
        "In `MIGRATION_GUIDE.md` and `README.md`, start each script as `bash scripts/<name>.sh` (with `--verify` where "
        "a template has it), never as `./scripts/<name>.sh`: `generate-docs-data.md` Step 4 and `generate-docs.md` "
        "Step 5."
    ),
    "self-check-is-the-guide-step-5-list": (
        "The self-check is the list in `generate-docs.md` Step 5, plus these two cross-checks:"
    ),
    "worker-done-line": "- `WORKER_DONE | phase=generate | artifacts=MIGRATION_GUIDE.md,README.md`",
    "worker-blocked-line": "- `WORKER_BLOCKED | phase=generate | reason=<short reason>`",
}


@pytest.mark.parametrize("rule_id", sorted(GUIDE_WORKER_BRIEF_RULES))
def test_guide_worker_brief_states_rule(rule_id: str) -> None:
    assert GUIDE_WORKER_BRIEF_RULES[rule_id] in _prose(_text(GUIDE_WORKER_BRIEF))


# What the brief's Elastic Beanstalk name rule relies on: the slug rule is only in the Terraform file, which the guide
# window does not load, and beanstalk.tf carries the description, name and application lines the brief reads.
def test_eb_slug_rule_is_only_in_the_terraform_file_and_beanstalk_tf_carries_what_the_brief_reads() -> None:
    beanstalk = _text("generate-terraform-beanstalk.md")
    assert "**`<eb_app_slug>`** (per-app mode only)." in beanstalk
    for name in (*GUIDE_WINDOW_FILES, "generate-design-flags.md", *GUIDE_TEMPLATES.values()):
        assert "**`<eb_app_slug>`**" not in _text(name), name
    assert 'name        = "${var.project_name}<eb_app_suffix>"' in beanstalk
    assert 'description = "Migrated from Heroku app: <heroku_app>"' in beanstalk
    assert 'name                = "${var.project_name}<eb_app_suffix>-<process_type>"' in beanstalk
    assert "application         = aws_elastic_beanstalk_application.<app_name>.name" in beanstalk


# The brief reads project_name from the file the Generate worker writes. terraform.tfvars is the user's copy, which
# does not exist when the guide worker runs.
def test_project_name_the_brief_reads_is_in_the_tfvars_example_the_generate_worker_writes() -> None:
    finish = _text("generate-terraform-finish.md")
    example = finish.split("### `$MIGRATION_DIR/terraform/terraform.tfvars.example`", 1)[1]
    assert 'project_name = "<project_name>"' in example
    assert 'environment  = "<environment>"' in example
    assert "- terraform/terraform.tfvars.example" in _frontmatter()
    assert "`terraform/terraform.tfvars`" not in _text(GUIDE_WORKER_BRIEF)


# What the brief's promote pair rule relies on: the two conditions the guide file does not restate are only in the
# Terraform file, and the promote.yml the Generate worker emits shows the outcome. The pair variant has STAGING_APP,
# the fallback variant drops it, and the buildpack variant never has it.
def test_promote_yml_carries_the_promote_pair_outcome_the_brief_reads() -> None:
    beanstalk = _text("generate-terraform-beanstalk.md")
    for name in (*GUIDE_WINDOW_FILES, "generate-design-flags.md", *GUIDE_TEMPLATES.values()):
        assert "share the repository" not in _text(name), name
        assert "is false for these apps even where a pair would resolve" not in _text(name), name
    assert "the two apps share the repository" in _prose(beanstalk)
    assert "- `{{IF promote_pair}}` is false for these apps even where a pair would resolve" in beanstalk
    default, cnb = beanstalk.split("#### CNB promote variant", 1)
    pair_yaml = default.split("**promote.yml rules:**", 1)[0]
    assert "  STAGING_APP: <staging app's generated EB application name>\n" in pair_yaml
    assert "  STAGING_ENVIRONMENT: <one generated EB environment of the staging app, web if present>\n" in pair_yaml
    assert "  PRODUCTION_APP: <this app's generated EB application name>\n" in pair_yaml
    assert (
        "in the fallback variant drop the `STAGING_APP` and `STAGING_ENVIRONMENT` entries as well."
        in _prose(default.split("**promote.yml rules:**", 1)[1])
    )
    cnb_yaml = cnb.split("```yaml\n", 1)[1].split("\n```", 1)[0]
    assert "  PRODUCTION_APP: <this app's generated EB application name>\n" in cnb_yaml
    assert "STAGING_APP" not in cnb_yaml


# Guide duties that generate-terraform-beanstalk.md states for MIGRATION_GUIDE.md. The Generate worker holds that
# file but writes no guide, so each duty is also a rendering rule of the Beanstalk deploy template, which the guide
# worker reads on a Beanstalk design. The second string is the sentence in the Terraform file.
BEANSTALK_GUIDE_DUTIES = {
    "heroku-22-builder-deprecation-note": (
        "- When a buildpack app's `cnb_builder_tag` is `22`, its builder is `heroku/builder:22`, which is deprecated "
        "upstream: note it in `MIGRATION_GUIDE.md`.",
        "`heroku/builder:22` (deprecated upstream — note it in `MIGRATION_GUIDE.md`)",
    ),
    "promote-path-for-codepipeline-and-manual": (
        '- The `"codepipeline"` and `"manual"` deploy methods have no `.github/workflows/promote.yml`. The generated '
        "`pipeline.tf` has `Source` and `Deploy` stages only; a CodePipeline promotion approval action is not "
        "generated yet, so document the CLI promote path in `MIGRATION_GUIDE.md` for those methods.",
        "action is not generated yet, so document the CLI promote path in `MIGRATION_GUIDE.md` for those methods.",
    ),
}


@pytest.mark.parametrize("duty_id", sorted(BEANSTALK_GUIDE_DUTIES))
def test_beanstalk_guide_duty_is_a_rendering_rule_of_the_template_the_guide_worker_reads(duty_id: str) -> None:
    rule, terraform_sentence = BEANSTALK_GUIDE_DUTIES[duty_id]
    template = _text(GUIDE_TEMPLATES["has_beanstalk"])
    rules = template.split("## Rendering rules\n", 1)[1].split("````markdown", 1)[0]
    assert rule in _prose(rules)
    assert terraform_sentence in _prose(_text("generate-terraform-beanstalk.md"))


# The two assembler cross-checks that read the guide worker's files. The assembler runs before those files exist,
# so the checks moved word for word into the brief's self-check.
MOVED_SELF_CHECKS = (
    "- `README.md` references all files that actually exist",
    "- `MIGRATION_GUIDE.md` data migration sections match design content (no empty sections)",
)


@pytest.mark.parametrize("check", MOVED_SELF_CHECKS)
def test_guide_cross_check_is_in_the_brief_and_not_in_the_assembler(check: str) -> None:
    assert check in _brief_section("Self-check and return").splitlines()
    assert check not in _text("generate-assemble.md")


def test_a_script_header_that_runs_the_script_directly_sets_the_executable_bit_first() -> None:
    data = _text("generate-docs-data.md")
    assert "#   2. Run: chmod +x migrate-postgres.sh && ./migrate-postgres.sh" in data
    assert "#   2. Run: chmod +x migrate-redis.sh && ./migrate-redis.sh" in data


SCRIPT_COMMANDS = {
    "generate-docs.md": ["bash scripts/migrate-postgres.sh", "bash scripts/migrate-redis.sh"],
    "generate-docs-phase2-template.md": ["bash scripts/migrate-postgres.sh", "bash scripts/migrate-postgres.sh --verify",
                                         "bash scripts/migrate-postgres.sh --verify", "bash scripts/migrate-redis.sh"],
    "generate-docs-rollback-database-template.md": ["bash scripts/migrate-postgres.sh --verify"],
}


def _script_commands(text: str) -> list[str]:
    """Every start of a migration script in a guide or README template, in order, as the user would type it."""
    return [" ".join(m.split()) for m in re.findall(r"(?:bash |\./)scripts/migrate-[a-z]+\.sh(?: --verify)?", text)]


@pytest.mark.parametrize("name", sorted(SCRIPT_COMMANDS))
def test_the_guide_and_readme_start_the_migration_scripts_through_bash(name: str) -> None:
    """No window of Generate sets the executable bit, so `./scripts/migrate-*.sh` would fail with Permission denied."""
    assert _script_commands(_text(name)) == SCRIPT_COMMANDS[name]


def test_the_readme_quick_start_applies_terraform_in_a_subshell_so_step_four_runs_from_the_migration_directory() -> None:
    """A bare `cd terraform/` leaves a one-shell reader in terraform/, where `bash scripts/migrate-*.sh` does not exist."""
    steps = _text("generate-docs.md").split("### 3. Apply Terraform", 1)[1].split("### 4. Migrate Data", 1)[0]
    block = steps.split("```bash", 1)[1].split("```", 1)[0].splitlines()
    assert "(" in block and ")" in block
    assert block.index("(") < next(i for i, line in enumerate(block) if line.strip() == "cd terraform/") < block.index(")")
    assert [line for line in block if line.startswith("cd ")] == []
    assert "terraform output > ../terraform-outputs.txt" in steps
def test_no_generate_file_starts_a_migration_script_directly_or_runs_chmod() -> None:
    for path in sorted(GENERATE.glob("*.md")):
        text = path.read_text(encoding="utf-8")
        assert "./scripts/migrate-" not in text, path.name
        # the only chmod left is the one in each script's own header, which sets the bit before running the script directly
        chmod_lines = [line for line in text.splitlines() if "chmod" in line]
        if path.name == "generate-docs-data.md":
            assert chmod_lines == ["#   2. Run: chmod +x migrate-postgres.sh && ./migrate-postgres.sh",
                                   "#   2. Run: chmod +x migrate-redis.sh && ./migrate-redis.sh"]
        else:
            assert chmod_lines == [], path.name


def test_the_bash_rule_is_stated_where_the_scripts_are_written_and_in_the_self_check() -> None:
    step_4 = _prose(_text("generate-docs-data.md").split("## Step 4: Start the Scripts Through bash", 1)[1])
    assert ("Do not rely on the executable bit: the file-write tool does not set it, and the window that writes these "
            "scripts runs no command.") in step_4
    assert ("Every command that `MIGRATION_GUIDE.md` and `README.md` print starts a script through `bash`, from the "
            "migration directory, never as `./scripts/<name>.sh`") in step_4
    docs = _prose(_text("generate-docs.md"))
    assert ("- Every command in `MIGRATION_GUIDE.md` and `README.md` starts a script as `bash scripts/<name>.sh`, never "
            "as `./scripts/<name>.sh` (the scripts are written without the executable bit)") in docs
    assert "Scripts are executable" not in docs
    # generate.md still gives the main window no chmod either, so the rule cannot depend on one
    assert "chmod" not in _text("generate.md")


@pytest.mark.parametrize(
    "banned",
    ("python3", "$PLUGIN_ROOT/", "<SKILL_BASE>", *FINISH_GENERATE_SCRIPTS),
    ids=("python3", "plugin-root", "skill-base", *FINISH_GENERATE_SCRIPTS),
)
def test_guide_worker_brief_names_no_command_to_run(banned: str) -> None:
    assert banned not in _text(GUIDE_WORKER_BRIEF)


def test_assembler_does_not_wait_for_the_guide() -> None:
    assemble = _text("generate-assemble.md")
    reads = _frontmatter("generate-assemble.md").split("_reads:\n", 1)[1].split("_produces:", 1)[0]
    assert "docs" not in reads
    intro = assemble.split("# Generate — Validate and Assemble", 1)[1].split("## Step 3:", 1)[0]
    assert "generate-docs" not in intro
    assert (
        "`MIGRATION_GUIDE.md`, `README.md` and the database migration scripts are written after this assembler "
        "returns, by the guide worker (`generate.md` § Guide worker), and are not required here."
    ) in _prose(intro)
    step_3 = assemble.split("## Step 3: Validate Complete Artifact Set", 1)[1].split("**Cross-reference checks:**", 1)[0]
    assert (
        "The two checks that read `README.md` and `MIGRATION_GUIDE.md` run in the guide worker's self-check "
        "(`generate-guide-worker.md`), because those files do not exist yet when this assembler runs:"
    ) in _prose(step_3)
    checks = assemble.split("**Cross-reference checks:**", 1)[1].split("\n**", 1)[0]
    assert "README.md" not in checks and "MIGRATION_GUIDE.md" not in checks
    outputs = assemble.split("## Output Files", 1)[1].split("\n## ", 1)[0]
    assert (
        "`MIGRATION_GUIDE.md` and `README.md` are written by the guide worker after this assembler returns "
        "(`generate.md` § Guide worker)."
    ) in _prose(outputs)
    assert "are also written by the guide worker, governed by `generate-docs-data.md` Step 0/Step 3;" in _prose(outputs)


# The EKS sections of MIGRATION_GUIDE.md. At the time the eks-generate fragment runs there is no guide yet, so the
# sections are a guide template the guide worker renders when `has_eks`.
EKS_GUIDE_PINS = {
    "section-heading": "### 3. MIGRATION_GUIDE.md — EKS Sections",
    "placement": "Add these sections after Prerequisites, before Data Migration:",
    "cluster-setup": "## EKS Cluster Setup",
    "deploy-workloads": "## Deploy Workloads to EKS",
    "pod-access": "## Configure Pod-to-Service Access",
    "omit-without-eks": "**Omit all EKS sections** when the design contains only Fargate-only compute (no EKS services).",
    "post-deployment-heading": "### Post-Deployment Enhancements (recommended but not generated)",
    "post-deployment-probes": "> - Add **liveness and readiness probes** to each Deployment.",
    "port-443-before-dns": "# must print 443 before MIGRATION_GUIDE.md Phase 5 changes any DNS record",
    "pod-access-only-with-data-stores": (
        "> Include this section ONLY when EKS services coexist with data stores (RDS, ElastiCache, MSK)."
    ),
    "post-deployment-placement": 'Include this note at the end of the "Deploy Workloads to EKS" section:',
    "cnb-image-before-apply": (
        "Do not `kubectl apply` a CNB Deployment while it still points at `:bootstrap`: the pod would sit in "
        "`ImagePullBackOff`."
    ),
    "tls-before-dns-cutover": "5. Turn on TLS before any DNS cutover.",
}


@pytest.mark.parametrize("pin_id", sorted(EKS_GUIDE_PINS))
def test_eks_guide_text_is_in_its_template(pin_id: str) -> None:
    assert EKS_GUIDE_PINS[pin_id] in _text(EKS_TEMPLATE)


@pytest.mark.parametrize("pin_id", sorted(set(EKS_GUIDE_PINS) - {"section-heading"}))
def test_eks_guide_text_is_not_in_the_eks_fragment(pin_id: str) -> None:
    assert EKS_GUIDE_PINS[pin_id] not in _text("generate-eks.md")


def test_eks_fragment_points_at_the_guide_worker_for_the_guide_sections() -> None:
    eks = _text("generate-eks.md")
    pointer = eks.split("### 3. MIGRATION_GUIDE.md — EKS Sections\n", 1)[1].split("\n---\n", 1)[0]
    assert _prose(pointer) == (
        "This fragment does not write them. The guide worker renders them from `generate-docs-eks-template.md` "
        "after the Generate worker returns (`generate.md` § Guide worker)."
    )
    assert "MIGRATION_GUIDE.md" not in _frontmatter("generate-eks.md")
    assert "## Terraform Validation" in eks and "## Helm Provider Requirement" in eks


def test_eks_template_has_no_frontmatter_and_says_which_window_renders_it() -> None:
    template = _text(EKS_TEMPLATE)
    assert not template.startswith("---")
    header = _prose(template.split("\n---\n", 1)[0])
    assert "The guide worker renders this file into `MIGRATION_GUIDE.md` when `has_eks` is true" in header
    assert "`generate-eks.md` writes `terraform/eks.tf` and `kubernetes/` only." in header


def test_only_the_brief_names_the_eks_template_as_a_file_to_load() -> None:
    for path in sorted(GENERATE.glob("*.md")):
        if path.name in (GUIDE_WORKER_BRIEF, EKS_TEMPLATE, "generate-eks.md"):
            continue
        assert EKS_TEMPLATE not in path.read_text(encoding="utf-8"), path.name


# Every file the guide window may load, and the manifest route that measures it. None is on the Generate worker's
# always-on route, and the flags file is on both window routes because both windows load it.
GUIDE_ROUTE = "generate: guide worker window (every run)"
GUIDE_ROUTE_FILES = [
    f"references/phases/generate/{GUIDE_WORKER_BRIEF}",
    f"references/phases/generate/{FLAGS_FILE}",
    "references/phases/generate/generate-docs.md",
]
GUIDE_CONDITIONAL_ROUTES = {
    "generate-docs-data.md": "generate: docs-data file (guide worker)",
    "generate-docs-phase2-template.md": "generate: docs phase2 template",
    "generate-docs-prereq-cnb-template.md": "generate: docs prereq-cnb template",
    "generate-docs-dns-route53-template.md": "generate: docs dns-route53 template",
    "generate-docs-deploy-beanstalk-template.md": "generate: docs deploy-beanstalk template",
    "generate-docs-deploy-fargate-template.md": "generate: docs deploy-fargate template",
    "generate-docs-rollback-database-template.md": "generate: docs rollback-database template",
    EKS_TEMPLATE: "generate: docs eks template",
}


def test_guide_files_are_measured_in_the_guide_window_and_not_in_the_generate_worker_window() -> None:
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    always_on = routes["generate (always-on)"]["files"]
    assert always_on == [
        "references/phases/generate/generate.md",
        f"references/phases/generate/{FLAGS_FILE}",
        "references/phases/generate/generate-terraform.md",
        "references/phases/generate/generate-terraform-finish.md",
        "references/phases/generate/generate-assemble.md",
    ]
    assert routes[GUIDE_ROUTE] == {
        "orchestrator": "references/phases/generate/generate.md",
        "files": GUIDE_ROUTE_FILES,
    }
    assert "generate: docs-data fragment" not in routes


def test_every_guide_file_on_disk_has_a_route() -> None:
    on_disk = {path.name for path in GENERATE.glob("generate-docs*.md")} | {GUIDE_WORKER_BRIEF}
    assert on_disk == set(GUIDE_CONDITIONAL_ROUTES) | {"generate-docs.md", GUIDE_WORKER_BRIEF}


@pytest.mark.parametrize("name", sorted(GUIDE_CONDITIONAL_ROUTES))
def test_conditional_guide_file_is_off_both_window_routes_and_has_its_own(name: str) -> None:
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    rel = f"references/phases/generate/{name}"
    assert rel not in routes["generate (always-on)"]["files"]
    assert rel not in routes[GUIDE_ROUTE]["files"]
    assert routes[GUIDE_CONDITIONAL_ROUTES[name]] == {
        "orchestrator": "references/phases/generate/generate.md",
        "files": [rel],
    }


def test_manifest_describes_the_guide_and_report_windows() -> None:
    what = json.loads(MANIFEST.read_text(encoding="utf-8"))["_what_this_is"]
    assert (
        "The guide route and the report route are a second and a third `rw` worker window that every Generate run "
        "dispatches one after the other, so each is always loaded but never in the same window as the Terraform "
        "files or as each other."
    ) in what
    assert (
        "generate-design-flags.md is loaded in both the `rwx` window and the guide window and is counted on both "
        "routes."
    ) in what
    assert (
        "The guide window also loads generate-docs-data.md, the six guide templates and the EKS guide template only "
        "for the designs that have the matching feature; each has its own route."
    ) in what
