"""Beanstalk Cluster is a compute target in heroku-to-aws, priced as the EKS control
plane plus EKS Auto Mode compute. The original guard kept the informational note from
becoming an unpriced target by accident; it is inverted here — once Clarify can resolve a
formation to Cluster, Design, Estimate and Generate must all handle it, so the target can
never be selectable without being designed, priced and emitted.
"""
from __future__ import annotations
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL = PLUGIN_ROOT / "skills" / "heroku-to-aws"
PHASES = SKILL / "references" / "phases"
INTERVIEW = PHASES / "clarify" / "clarify-interview.md"
SHEET = PHASES / "workshop" / "workshop-sheet.md"
ASSEMBLE = PHASES / "clarify" / "clarify-assemble.md"
DESIGN_MAPPING = PHASES / "design" / "design-mapping.md"
COST_ENGINE = PHASES / "estimate" / "estimate-cost-engine.md"

TARGET = "elastic_beanstalk_cluster"


def test_cluster_is_a_compute_target_value_clarify_can_resolve() -> None:
    interview = INTERVIEW.read_text(encoding="utf-8")
    assert f'"{TARGET}"' in interview
    # Offered as a numbered choice, not only described in prose.
    assert "> 2. Beanstalk Cluster" in interview
    # The enums Clarify validates against accept it.
    assemble = ASSEMBLE.read_text(encoding="utf-8")
    assert TARGET in assemble
    # Never the hyphenated spelling: Design resolves on the underscored value only.
    for path in (INTERVIEW, SHEET, ASSEMBLE, DESIGN_MAPPING, COST_ENGINE):
        assert "elastic-beanstalk-cluster" not in path.read_text(encoding="utf-8"), path


def test_a_selectable_cluster_target_is_also_designed_and_priced() -> None:
    """The inverted guard. Clarify offering Cluster without Design and Estimate handling
    it is the failure the original informational-only test existed to prevent: Estimate
    would fall through to the Standard EC2-by-instance-type formula and invent spend."""
    if f'"{TARGET}"' not in INTERVIEW.read_text(encoding="utf-8"):
        return  # target not offered; nothing downstream is required
    design = DESIGN_MAPPING.read_text(encoding="utf-8")
    assert TARGET in design, "Clarify can resolve Cluster but design-mapping.md has no branch"
    # Design turns the target into an aws_service; Estimate keys on that, never on
    # compute_target. So the cost engine is checked against the service name.
    assert '"aws_service": "Beanstalk Cluster"' in design
    cost = COST_ENGINE.read_text(encoding="utf-8")
    assert 'aws_service: "Beanstalk Cluster"' in cost, (
        "Clarify can resolve Cluster but the cost engine cannot price it"
    )
    # Priced on the EKS shape, never the Standard EB shape.
    assert "control_plane_monthly" in cost
    assert "auto_mode" in cost, "Auto Mode compute is the other half of a Cluster line"
    # The Standard lines that must NOT be reused for a Cluster entry.
    cluster_section = cost.split("### Beanstalk Cluster Cost Calculation")[1].split("### Elastic Beanstalk Cost Calculation")[0]
    assert "shared_cluster_key" in cluster_section, "control plane bills per cluster, not per environment"
    assert "free_tier_eligible" in cluster_section
    # The derived ratio must never be presented as a published AWS rate.
    assert "derived, not published" in cluster_section


def test_cluster_environments_carry_the_verified_option_defaults() -> None:
    """Defaults verified against the service's own configuration options, as returned by
    DescribeConfigurationOptions."""
    design = DESIGN_MAPPING.read_text(encoding="utf-8")
    if TARGET not in design:
        return
    for value in (
        '"tier": { "name": "Cluster", "type": "EKS" }',
        # Requests come from the EKS pod sizing, never the service default.
        "eks-pod-sizing.json",
        "req_cpu",
        "assumed_node_type",
        '"arch": "amd64"',
        "load_balancer_type",
        # Required option: never omitted, and None for a non-web formation.
        "ALB for web, None for non-web",
        # The control plane bills per cluster, not per environment.
        "shared_cluster_key",
    ):
        assert value in design, value
    # No sizing table and no instance type: a Cluster environment has neither.
    assert "instance_type" not in design.split("#### Beanstalk Cluster Mapping")[1].split("#### Horizontal")[0]


def test_cluster_note_still_names_the_fit_and_isolation_limits() -> None:
    text = INTERVIEW.read_text(encoding="utf-8")
    note = text[text.index("**Beanstalk Cluster facts:**"):text.index("#### Q12d")]
    # The note documents a real target now; it must not claim the opposite.
    for stale in ("informational only", "not a `compute_target` value",
                  "does not\ngenerate, price or deploy it",
                  "prices Standard (EC2) environments only"):
        assert stale not in note, stale
    # The environment count is unchanged by Cluster; only the footprint shrinks.
    assert "shares the cluster, not the environments" in note
    for point in ("can mean two\n  clusters", "NAT", "Local disk is lost", "match the environment's `arch`"):
        assert point in note or point.replace("match", "must match") in note, point
    assert "Terraform generation" in note


GENERATE = PHASES / "generate"


def test_cluster_replicas_are_admitted_to_the_data_stores() -> None:
    """Cluster replicas are not in aws_security_group.app, so the data-store groups
    need a CIDR rule for the node subnets or the replicas cannot reach the database."""
    tf = (GENERATE / "generate-terraform.md").read_text(encoding="utf-8")
    assert "Beanstalk Cluster node subnets" in tf
    assert "cidr_blocks = [for s in" in tf
    # One rule per data-store port, not just the database: the postcondition names all four
    # stores, so a generator that covers only RDS makes every Cluster + Redis/Kafka design halt.
    for group, ports in (("database", (5432,)), ("cache", (6379,)), ("messaging", (9094, 9092))):
        block = tf.split(f'resource "aws_security_group" "{group}"', 1)[1].split("\nresource ", 1)[0]
        assert "{{IF has_beanstalk_cluster}}" in block, group
        for port in ports:
            assert f"from_port   = {port}" in block.split("has_beanstalk_cluster", 1)[1], (group, port)
    gen = (GENERATE / "generate.md").read_text(encoding="utf-8")
    assert "CIDRs of the Cluster entries' subnets" in gen


def test_a_cluster_web_hostname_never_resolves_to_none() -> None:
    """A Cluster web entry's service_id is ebcluster:{app}:web; without its own branch
    the chain fell through to "none" and the guide said the app had no web process."""
    flags = (GENERATE / "generate-design-flags.md").read_text(encoding="utf-8")
    docs = (GENERATE / "generate-docs.md").read_text(encoding="utf-8")
    chain = next(l for l in flags.splitlines() if l.startswith("- `dns_hostnames[]`"))
    assert '`ebcluster:{heroku_app}:web` present → `"ebcluster"`' in chain
    # Its branch must come before the chain's terminal fallback.
    assert chain.index('"ebcluster"') < chain.rindex('else `"none"`')
    assert 'target_kind == "ebcluster"' in docs
    # dns.tf cannot route it: Terraform never sees the Cluster environment's CNAME.
    eligible = next(l for l in flags.splitlines() if l.startswith("- `eligible_hostnames[]`"))
    assert "ebcluster" not in eligible


def test_a_large_replica_is_priced_on_a_node_it_fits() -> None:
    """A performance-l replica requests 14336Mi; an m6i.large has 7680Mi allocatable, so
    pricing it there prices a node it cannot run on. Node type follows the EKS
    largest-pod-class-wins rule, and Estimate takes it from the design."""
    import json
    sizing = json.loads((PLUGIN_ROOT / "skills/heroku-to-aws/knowledge/design/eks-pod-sizing.json").read_text())
    assert sizing["rows"]["performance-l"]["node_type"] == "m6i.4xlarge"
    flat = " ".join(DESIGN_MAPPING.read_text(encoding="utf-8").split())
    assert "largest-pod-class-wins" in flat and "lands on `m6i.4xlarge`, not `m6i.large`" in flat
    cost = " ".join(COST_ENGINE.read_text(encoding="utf-8").split())
    assert "aws_config.assumed_node_type" in cost
    assert "Do not re-derive the type here" in cost


def test_the_cluster_deploy_step_passes_the_region_the_action_requires() -> None:
    """aws-actions/aws-elasticbeanstalk-deploy declares aws-region as required; the value
    given to configure-aws-credentials does not satisfy it."""
    frag = (GENERATE / "generate-terraform-beanstalk-cluster.md").read_text(encoding="utf-8")
    step = frag.split("aws-actions/aws-elasticbeanstalk-deploy@v1", 1)[1].split("option-settings", 1)[0]
    assert "aws-region:" in step


def test_a_cluster_only_guide_names_the_oidc_deploy_role() -> None:
    """The workflow assumes secrets.AWS_ROLE_ARN. The Standard deploy template documents it
    but is gated on has_beanstalk, so a Cluster-only design needs its own statement."""
    frag = (GENERATE / "generate-terraform-beanstalk-cluster.md").read_text(encoding="utf-8")
    assert "AWS_ROLE_ARN" in frag.split("## The GitHub OIDC deploy role", 1)[1].split("\n## ", 1)[0]
    gen = (GENERATE / "generate.md").read_text(encoding="utf-8")
    assert "GitHub OIDC deploy role (secret AWS_ROLE_ARN)" in gen


def test_the_postcondition_never_names_a_data_store_the_generator_skips() -> None:
    """generate.md halts when a Cluster design lacks the node-subnet rule on any store it
    names. Every store it names must therefore have that rule in generate-terraform.md, or the
    halt fires on designs the generator was never able to satisfy."""
    import re
    gen = (GENERATE / "generate.md").read_text(encoding="utf-8")
    tf = (GENERATE / "generate-terraform.md").read_text(encoding="utf-8")
    line = next(l for l in gen.splitlines() if "every generated data-store security group" in l)
    named = re.search(r"\((RDS[^)]*)\)", line).group(1)
    group_for = {"RDS": "database", "Aurora": "database", "ElastiCache": "cache", "MSK": "messaging"}
    for store in (s.strip() for s in named.split(",")):
        group = group_for[store]
        block = tf.split(f'resource "aws_security_group" "{group}"', 1)[1].split("\nresource ", 1)[0]
        assert "has_beanstalk_cluster" in block, f"{store}: named by the postcondition, skipped by the generator"


CLUSTER_FRAGMENT = GENERATE / "generate-terraform-beanstalk-cluster.md"
SKILL_MD = SKILL / "SKILL.md"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_matrix_entries_get_distinct_version_labels_and_stay_serial() -> None:
    """The action fails on an existing label unless reuse is on, and its default label is the
    commit SHA, so every matrix entry after the first would fail."""
    frag = CLUSTER_FRAGMENT.read_text(encoding="utf-8")
    assert "version-label: ${{ env.VERSION }}" in frag
    version = next(l for l in frag.splitlines() if l.strip().startswith("VERSION:"))
    for part in ("github.sha", "github.run_number", "github.run_attempt", "matrix.process"):
        assert part in version, part
    assert "max-parallel: 1" in frag, "parallel first-time creates race on the cluster"
    # Reuse stays at the action's default (off); the fragment must never switch it on.
    assert "use-existing-application-version-if-available" not in frag.split("```yaml", 1)[1].split("```", 1)[0]


def test_a_cluster_cnb_build_installs_pack_and_passes_build_time_env() -> None:
    frag = CLUSTER_FRAGMENT.read_text(encoding="utf-8")
    assert "buildpacks/github-actions/setup-pack@v6.2.2" in frag
    assert "BUILD_ENV_NAMES" in frag and "--default-process" in frag
    assert "--platform linux/amd64" in frag


def test_the_cluster_cli_path_builds_from_prebuilt_images_only() -> None:
    """ImageConfiguration.Build has no process field, so the CLI path never uses it and never
    sets PORT beside service-port."""
    cli = CLUSTER_FRAGMENT.read_text(encoding="utf-8").split("## Beanstalk Cluster, manual CLI path", 1)[1].split("\n## ", 1)[0]
    flat = " ".join(cli.split())
    assert "Source={Uri=" in flat
    assert "Build={" not in flat and "image-build-role" not in flat.lower()
    assert "do not also set `PORT`" in flat
    assert "that formation's own" in flat, "cpu, memory and replicas differ per formation"


def test_the_cluster_web_port_has_one_producer_and_no_terraform_input() -> None:
    frag = CLUSTER_FRAGMENT.read_text(encoding="utf-8")
    assert "EB_CLUSTER_WEB_PORT" in frag
    assert "eb_application_port" not in frag
    flags = _flat(GENERATE / "generate-design-flags.md")
    row = flags.split("| Beanstalk web present |", 1)[1].split("| `has_beanstalk_web = true`", 1)[0]
    assert 'aws_service == "Elastic Beanstalk"' in row, "wrong cell: this is the condition column"
    assert "Beanstalk Cluster" not in row.split("(Standard only", 1)[0], "has_beanstalk_web drives the Standard-only Terraform port input"
    assert "eb_application_port" not in _flat(DESIGN_MAPPING).split("Beanstalk Cluster Mapping", 1)[1].split("Cluster sharing", 1)[0]


def test_every_cluster_app_gets_an_ecr_repository_and_external_registries_are_refused() -> None:
    tf = _flat(GENERATE / "generate-terraform.md")
    assert "or** has a Beanstalk Cluster service" in tf
    assert "Cluster workflow and guide push to ECR only" in tf
    interview = _flat(INTERVIEW)
    assert "**Validate (Cluster):**" in interview and "Never store `external` alongside a Cluster formation" in interview


def test_names_are_resolved_over_both_beanstalk_modes() -> None:
    """A Standard app and a Cluster app resolved separately both became `${project_name}`."""
    std = _flat(GENERATE / "generate-terraform-beanstalk.md")
    assert '`aws_service: "Elastic Beanstalk"` **or** `"Beanstalk Cluster"`' in std
    assert "Standard and Cluster services of all EB apps" in std
    assert "Read that section even when the design has no Standard service" in _flat(CLUSTER_FRAGMENT)


def test_restricted_trusted_ip_ranges_never_reach_a_cluster_web_alb() -> None:
    """The WAF ACL is the only place Trusted IP ranges are enforced; a dropped control is
    refused, not disclosed."""
    interview = _flat(INTERVIEW)
    assert '"value": "elastic_beanstalk", "reason": "Trusted IP ranges are enforced by the web ACL' in interview
    design = _flat(DESIGN_MAPPING).split("Beanstalk Cluster Mapping", 1)[1]
    assert "Restricted Trusted IP ranges are never dropped" in design
    assert "not enforced" not in design


def test_secrets_and_application_role_are_emitted_only_with_secrets() -> None:
    flat = _flat(CLUSTER_FRAGMENT)
    assert "**only** when this formation's `aws_config.secrets` is non-empty" in flat
    assert "emit neither the file, the output nor any `application-role` or `secrets` option" in flat


def test_skill_md_and_clarify_agree_on_what_recommends_cluster() -> None:
    """SKILL.md once said container-stack apps and scaled workers should get Cluster while
    Clarify steps 3 and 4b send them to Fargate; the generated guide quoted the contradiction."""
    skill = _flat(SKILL_MD)
    assert "Two signals recommend Beanstalk **Cluster**" not in skill
    assert "Beanstalk **Cluster** is not recommended automatically yet" in skill
    interview = _flat(INTERVIEW)
    assert "recommend `ecs-fargate` for that formation" in interview


def test_the_oidc_postcondition_applies_only_when_a_workflow_is_generated() -> None:
    gen = _flat(GENERATE / "generate.md")
    line = gen.split("if Beanstalk Cluster is in the design:", 1)[1]
    assert "(c) if preferences.design_constraints.eb_deploy_method.value is github_actions" in line
    assert "(d) if manual, no workflow is required" in line
    assert "**only** when a workflow is generated" in _flat(CLUSTER_FRAGMENT)


def test_the_cluster_cpu_lookup_reads_dyno_type() -> None:
    assert "`config.dyno_type`" in _flat(DESIGN_MAPPING).split("Beanstalk Cluster Mapping", 1)[1]


def test_the_artifact_checker_accepts_the_cluster_workflow_alone_and_beside_a_standard_one() -> None:
    """The checker once recognised only the third-party EB action, so every Cluster workflow
    failed eb_deploy_missing and a mixed design halted at the Generate gate."""
    import subprocess, sys, tempfile
    checker = PLUGIN_ROOT / "skills/tf-best-practices/scripts/validate-migration-artifacts.py"
    cluster = """name: c
on:
  workflow_dispatch:
permissions:
  id-token: write
  contents: read
jobs:
  deploy:
    runs-on: ubuntu-latest
    strategy:
      max-parallel: 1
      matrix:
        include:
          - process: web
            environment: shop-web
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: us-east-1
      - uses: aws-actions/aws-elasticbeanstalk-deploy@v1
        with:
          aws-region: us-east-1
          application-name: shop
          environment-name: ${{ matrix.environment }}
          version-label: ${{ github.sha }}-${{ matrix.process }}
          image-uri: 123456789012.dkr.ecr.us-east-1.amazonaws.com/shop:${{ github.sha }}
"""
    standard = cluster.replace("aws-actions/aws-elasticbeanstalk-deploy@v1", "einaregilsson/beanstalk-deploy@v22")
    for files in ({"deploy-eb-cluster.yml": cluster},
                  {"deploy-eb-cluster-a.yml": cluster, "deploy-eb-b.yml": standard}):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "terraform").mkdir()
            (root / "terraform" / "main.tf").write_text("terraform {\n}\n")
            (root / ".github" / "workflows").mkdir(parents=True)
            for name, text in files.items():
                (root / ".github" / "workflows" / name).write_text(text)
            out = subprocess.run([sys.executable, str(checker), str(root), "--require-eb-workflow"],
                                 capture_output=True, text=True)
            assert "eb_deploy_missing" not in out.stdout + out.stderr, (files.keys(), out.stdout)


def test_the_report_gives_cluster_its_own_developer_workflow_statuses() -> None:
    """Without Cluster rows the report worker applied the Standard EB statuses to a Cluster app."""
    report = (GENERATE / "generate-report.md").read_text(encoding="utf-8")
    for row in ("| Push to deploy     | Beanstalk Cluster + `github_actions`",
                "| Push to deploy     | Beanstalk Cluster + `manual`",
                "| Config vars        | Beanstalk Cluster",
                "| One-off commands   | Beanstalk Cluster",
                "| Log tailing        | Beanstalk Cluster"):
        assert row in report, row
    assert "Beanstalk Cluster apps (no promote workflow is generated" in report


def test_the_cluster_disk_warning_has_text() -> None:
    design = _flat(DESIGN_MAPPING).split("Beanstalk Cluster Mapping", 1)[1].split("Horizontal Non-Web", 1)[0]
    assert "append the existing local-disk warning" not in design
    assert "replicas lose local disk on restart" in design


def test_standard_workflows_are_one_per_standard_app_not_per_beanstalk_app() -> None:
    std = _flat(GENERATE / "generate-terraform-beanstalk.md")
    # Keyed per formation: an app with both modes gets both workflows, and the Standard
    # workflow never sends a source bundle to a Cluster environment.
    assert "so an app with both modes gets both" in std
    assert "never a Cluster environment" in std
    report = _flat(GENERATE / "generate-report.md")
    assert "**EB** means Beanstalk Standard; a Beanstalk Cluster app takes only the rows that name Beanstalk Cluster" in report
    assert "**Build** for Beanstalk Cluster apps (no generated one-off path)" in report


def test_no_skill_file_says_cluster_cannot_be_deployed() -> None:
    for path in SKILL.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        for stale in ("does not yet generate a deployable", "does not generate a deployable Cluster", "has not yet been deployed end to end"):
            assert stale not in text, (path, stale)


def test_a_dockerfile_worker_with_no_start_command_is_asked_for_or_refused() -> None:
    """Without a command its Cluster image runs the default process, usually the web server."""
    interview = _flat(INTERVIEW)
    assert "`design_constraints.cluster_process_commands[\\\"<app>:<process>\\\"]`" in interview or \
        'design_constraints.cluster_process_commands["<app>:<process>"]' in interview
    assert "cluster_process_commands" in (PHASES / "clarify" / "clarify-assemble.md").read_text(encoding="utf-8")
    design = _flat(DESIGN_MAPPING).split("Beanstalk Cluster Mapping", 1)[1]
    assert "cluster_process_commands" in design and "Generate refuses that formation" in design
    frag = _flat(CLUSTER_FRAGMENT)
    assert "for a non-web formation of a Dockerfile app, **halt and inform**" in frag
    assert "push the base image unchanged for that formation" not in frag


def test_the_cluster_web_alb_health_check_path_has_an_input() -> None:
    """The ALB health check defaults to `/`; an app whose `/` redirects fails it."""
    frag = _flat(CLUSTER_FRAGMENT)
    assert "`aws:elasticbeanstalk:eks:alb` / `healthcheck-path`" in frag
    assert "EB_CLUSTER_HEALTHCHECK_PATH" in frag and "HEALTHCHECK_PATH" in frag.split("manual CLI path", 1)[1]
    assert '"alb_healthcheck_path": "<web only: generate_time>"' in DESIGN_MAPPING.read_text(encoding="utf-8")
    assert "EB_CLUSTER_HEALTHCHECK_PATH" in (GENERATE / "generate-docs.md").read_text(encoding="utf-8")
