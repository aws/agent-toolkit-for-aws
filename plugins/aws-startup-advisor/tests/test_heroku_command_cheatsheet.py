"""Text contract: the heroku-to-aws MIGRATION_GUIDE "Day-to-day commands" section.

Pins the review corrections on the command cheat sheet so a later edit cannot quietly
reintroduce them:
- the section renders regardless of `deferred_addons` (it sits before that guard);
- Elastic Beanstalk log tailing names a streamed group with the full
  `.../eb-current-app/stdouterr.log` suffix and `beanstalk.tf` enables `StreamLogs`;
- interactive shells use `/bin/sh` (the Alpine Dockerfile patterns ship no bash);
- config rows follow the backing store (Secrets Manager / SSM / plain property) instead of
  an invented `/<app>/KEY` parameter path or `<app>/DATABASE_URL` secret;
- per-process rows are rendered from the design and web/ALB-only rows are guarded;
- the backup row branches RDS vs Aurora and both database rows need `has_postgres`;
- `open` uses the configured HTTPS hostname or the protocol the endpoint serves.
"""

from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
GENERATE = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "phases" / "generate"
DOCS = "\n".join(
    (GENERATE / name).read_text(encoding="utf-8")
    for name in (
        "generate-design-flags.md",
        "generate-docs.md",
        "generate-docs-prereq-cnb-template.md",
        "generate-docs-dns-route53-template.md",
        "generate-docs-deploy-beanstalk-template.md",
        "generate-docs-deploy-fargate-template.md",
        "generate-docs-rollback-database-template.md",
        "generate-docs-data.md",
        "generate-docs-phase2-template.md",
    )
)
TERRAFORM = "\n".join(
    (GENERATE / name).read_text(encoding="utf-8")
    for name in (
        "generate-terraform.md",
        "generate-terraform-vpc-existing.md",
        "generate-terraform-vpc-new.md",
        "generate-terraform-fargate.md",
        "generate-terraform-database.md",
        "generate-terraform-cache.md",
        "generate-terraform-messaging.md",
        "generate-terraform-finish.md",
        "generate-terraform-beanstalk.md",
        "generate-terraform-dns.md",
    )
)

HEADING = "## Day-to-day commands: Heroku → AWS"
DEFERRED_GUARD = "{{IF deferred_addons.length > 0}}"


def _section() -> str:
    start = DOCS.index(HEADING)
    end = DOCS.index("## Manual Migration Items", start)
    return DOCS[start:end]


def test_section_is_outside_the_deferred_addons_guard() -> None:
    section = _section()
    # The guard that wraps Manual Migration Items opens after the cheat sheet body,
    # and no deferred guard opens between the Decommission section and the heading.
    decommission = DOCS.index("## Decommission Heroku Resources")
    heading = DOCS.index(HEADING)
    assert DEFERRED_GUARD not in DOCS[decommission:heading]
    assert section.rstrip().endswith("---")
    assert DEFERRED_GUARD in section
    assert section.index(DEFERRED_GUARD) > section.index("{{IF has_fargate}}")


def test_eb_log_tail_targets_streamed_stdouterr_group() -> None:
    section = _section()
    assert (
        "/aws/elasticbeanstalk/{{proc.environment_name}}/var/log/eb-docker/containers/"
        "eb-current-app/stdouterr.log --follow"
    ) in section
    eb_env = TERRAFORM[TERRAFORM.index('resource "aws_elastic_beanstalk_environment"'):]
    eb_env = eb_env[: eb_env.index("resource \"aws_iam_instance_profile\"")]
    assert 'namespace = "aws:elasticbeanstalk:cloudwatch:logs"' in eb_env
    assert re.search(r'name\s+= "StreamLogs"\s+value\s+= "true"', eb_env)
    assert 'name      = "RetentionInDays"' in eb_env


def test_interactive_shell_uses_sh_not_bash() -> None:
    section = _section()
    assert "--command /bin/sh" in section
    assert "docker exec -it $(sudo docker ps -q) /bin/sh" in section
    assert "--command bash" not in section
    assert "docker ps -q) bash" not in section


def test_eb_shell_uses_ssm_session_not_eb_ssh() -> None:
    # The generated environment has no EC2 key pair and no :22 ingress, so `eb ssh`
    # cannot work; the shell goes through Session Manager and beanstalk.tf grants it.
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    assert "`eb ssh {{EB_RUN_ENVIRONMENT}}`" not in eb
    assert "`eb ssh` as above" not in eb
    assert (
        "aws ssm start-session --target $(aws elasticbeanstalk describe-environment-resources"
        " --environment-name {{EB_RUN_ENVIRONMENT}} --query 'EnvironmentResources.Instances[0].Id'"
    ) in eb
    assert "`eb ssh` does not work here" in eb
    beanstalk = TERRAFORM[TERRAFORM.index('resource "aws_iam_role" "eb_instance_<app_name>"'):]
    beanstalk = beanstalk[: beanstalk.index("**Per-environment rules:**")]
    # AmazonSSMManagedInstanceCore allows ssm:GetParameter(s) on "*", which would widen
    # the project-prefixed parameter read; the role gets an inline policy instead.
    assert "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore" not in re.sub(
        r"(?m)^#.*$", "", beanstalk
    )
    assert "AmazonSSMManagedInstanceCore" not in eb
    ssm = beanstalk[beanstalk.index('resource "aws_iam_role_policy" "eb_ssm_<app_name>"'):]
    ssm = ssm[: ssm.index("\n}\n")]
    actions = set(re.findall(r'"((?:ssm|ssmmessages|ec2messages):[A-Za-z*]+)"', ssm))
    assert actions == {
        "ssm:UpdateInstanceInformation",
        "ssmmessages:CreateControlChannel",
        "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel",
    }
    # Composed role: every attachment/inline grant of ssm:GetParameter(s) is project-scoped.
    assert "GetParameter" not in ssm
    read = beanstalk[beanstalk.index('resource "aws_iam_role_policy" "eb_read_secrets_<app_name>"'):]
    assert ":parameter/${var.project_name}/*" in read
    # The only managed policy on the role is the web tier. The CNB image pull is an inline,
    # repository-scoped policy: AmazonEC2ContainerRegistryReadOnly reads every repository.
    assert re.findall(r'policy_arn\s+= "([^"]+)"', beanstalk) == [
        "arn:aws:iam::aws:policy/AWSElasticBeanstalkWebTier",
    ]
    assert "AmazonEC2ContainerRegistryReadOnly" not in re.sub(r"(?m)^#.*$", "", beanstalk)
    ecr = beanstalk[beanstalk.index('resource "aws_iam_role_policy" "eb_ecr_pull_<app_name>"'):]
    ecr = ecr[: ecr.index("\n}\n")]
    statements = re.findall(r'Action\s*=\s*\[([^\]]*)\]\s*Resource\s*=\s*([^\n]+)', ecr)
    scoped = {tuple(re.findall(r'"(ecr:[A-Za-z]+)"', actions)): resource.strip() for actions, resource in statements}
    assert scoped == {
        ("ecr:GetAuthorizationToken",): '"*"',
        ("ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"): "aws_ecr_repository.<app_name>.arn",
    }
    assert "reads on Resource \"*\"" in beanstalk[: beanstalk.index('resource "aws_iam_role_policy" "eb_ecr_pull_<app_name>"')], (
        "the template must explain why the managed ECR policy is not used"
    )


def test_config_rows_follow_the_backing_store() -> None:
    section = _section()
    assert "/{{app_name}}/KEY" not in section
    assert "{{app_name}}/DATABASE_URL" not in section
    for store in (
        "aws:elasticbeanstalk:application:environmentsecrets",
        "aws secretsmanager get-secret-value --secret-id <secret-arn>",
        "aws secretsmanager put-secret-value --secret-id <secret-arn>",
        "aws ssm get-parameter --name <parameter-name> --with-decryption",
        "aws ssm put-parameter --name <parameter-name>",
        "Namespace=aws:elasticbeanstalk:application:environment,OptionName=KEY",
        "containerDefinitions[0].[environment,secrets]",
    ):
        assert store in section, store


def test_config_set_splits_existing_key_from_new_key() -> None:
    # A new key is a silent no-op on both targets unless Terraform binds it: EB injects
    # only `environmentsecrets` names and its role reads only the project prefix; the
    # Fargate task definition has no secrets block and the execution role no SSM/Secrets
    # Manager read. Both tables say so and route the new key through the IAM-scoped prefix.
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    fargate = section[section.index("{{IF has_fargate}}"):section.index(DEFERRED_GUARD)]
    for table in (eb, fargate):
        assert "`heroku config:set KEY=value -a {{app_name}}` (existing key)" in table
        assert "`heroku config:set NEW_KEY=value -a {{app_name}}` (new key)" in table
        assert "silent no-op" in table
        assert "aws ssm put-parameter --name /{{PROJECT_NAME}}/NEW_KEY" in table
        assert "aws secretsmanager create-secret --name {{PROJECT_NAME}}/NEW_KEY" in table
        assert "then `terraform apply`" in table
    assert "reads only `parameter/{{PROJECT_NAME}}/*` and `secret:{{PROJECT_NAME}}/*`" in eb
    assert "the generated task definition has no `secrets` block" in fargate
    assert "`AmazonECSTaskExecutionRolePolicy`, which grants no `ssm:GetParameters`" in fargate
    assert "grant `aws_iam_role.ecs_execution`" in fargate
    # The intro no longer implies ecs.tf emits a secrets[] list.
    assert "the generated task\ndefinition emits none" in section
    # The eb_read_secrets policy really is prefix-scoped (the reason for the split).
    assert (
        "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}"
        ":parameter/${var.project_name}/*"
    ) in TERRAFORM
    # And the Fargate task definition template really has no secrets block.
    task_def = TERRAFORM[TERRAFORM.index('resource "aws_ecs_task_definition"'):]
    task_def = task_def[: task_def.index("**Task definition rules:**")]
    assert "secrets" not in task_def


def test_eb_rows_use_the_application_name_and_basic_health() -> None:
    # aws_elastic_beanstalk_application.name is var.project_name, not the Heroku app
    # name; describe-environment-health needs enhanced health, which is not enabled.
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    assert "--application-name {{app_name}}" not in eb
    # config, ps, releases, and the rollback row, which has one command per variant: a single
    # shared label for Dockerfile apps and one label per process type for CNB apps.
    assert eb.count("--application-name {{EB_APPLICATION}}") == 5
    assert "aws elasticbeanstalk describe-environment-health " not in eb
    assert (
        "aws elasticbeanstalk describe-environments --application-name {{EB_APPLICATION}}"
        " --query 'Environments[].[EnvironmentName,Status,Health]' --output table"
    ) in eb
    assert "| `{{EB_APPLICATION}}` | `name` of the generated `aws_elastic_beanstalk_application`" in DOCS


def test_scale_rows_warn_about_terraform_drift_and_writers_quiesced() -> None:
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    fargate = section[section.index("{{IF has_fargate}}"):section.index(DEFERRED_GUARD)]
    assert "`terraform apply` reverts this" in eb and "`terraform apply` reverts this" in fargate
    assert "edit `eb_min_instances_*` / `eb_max_instances_*` in `terraform/terraform.tfvars`" in eb
    assert "edit `desired_count_*` in `terraform/terraform.tfvars`" in fargate
    for table in (eb, fargate):
        assert table.count("Never scale or restart while `writers_quiesced = true`") == 1
        assert table.count("(not while `writers_quiesced = true`)") == 1


def test_pg_psql_reads_the_generated_db_credentials_secret() -> None:
    section = _section()
    assert "TARGET_DB_PASSWORD" not in section
    assert "stored for `DATABASE_URL`" not in section
    assert section.count(
        "aws secretsmanager get-secret-value --secret-id {{DB_CREDENTIALS_SECRET}}"
        " --query SecretString --output text"
    ) == 2
    # The advertised session shell is /bin/sh; `<<<` is a bash/zsh here-string that
    # dash rejects ("Syntax error: redirection unexpected"), so no row may use it.
    assert "<<<" not in section
    assert section.count("""jq -rn --argjson c "$creds" '$c.username, $c.password'""") == 2
    assert section.count(
        'psql "postgres://<username>@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}'
        '?sslmode=verify-full'
    ) == 2
    assert (
        "| `{{DB_CREDENTIALS_SECRET}}` | `name` of the generated"
        " `aws_secretsmanager_secret.db_credentials` (`${var.project_name}-${var.environment}/db-credentials`"
    ) in DOCS
    assert 'name = "${var.project_name}-${var.environment}/db-credentials"' in TERRAFORM


def test_fargate_rollback_is_by_digest() -> None:
    section = _section()
    fargate = section[section.index("{{IF has_fargate}}"):section.index(DEFERRED_GUARD)]
    assert "previous image tag" not in fargate
    assert "[imageDigest,imageTags[0],imagePushedAt]" in fargate
    assert (
        "set each `container_image_<app>_<process_type>` in `terraform/terraform.tfvars` to"
        " `{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}@<digest>`,"
        " then `terraform apply`"
    ) in fargate


def test_closing_paragraph_does_not_depend_on_another_report_section() -> None:
    section = _section()
    assert "Developer workflow" not in section
    assert "`heroku pipelines:promote` (not generated;" in section


def test_per_process_rows_and_web_only_guards() -> None:
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    fargate = section[section.index("{{IF has_fargate}}"):section.index(DEFERRED_GUARD)]
    assert eb.count("{{FOR proc IN eb_processes}}") == 3
    assert fargate.count("{{FOR proc IN fargate_processes}}") == 3
    # No hardcoded web service/task family: the Fargate target may run only a worker.
    assert "{{ECS_CLUSTER}}-web" not in fargate
    assert "--container web" not in fargate
    for table, flag in ((eb, "app_has_eb_web"), (fargate, "app_has_fargate_web")):
        guarded = re.findall(r"\{\{IF " + flag + r"\}\}\n(.*?)\n\{\{ENDIF\}\}", table, re.DOTALL)
        assert len(guarded) == 2, (flag, guarded)
        assert any("maintenance:on" in g for g in guarded)
        assert any("heroku open" in g for g in guarded)
    assert "--services {{FARGATE_SERVICE_NAMES}}" in fargate
    assert "for env in {{EB_ENVIRONMENT_NAMES}}; do aws elasticbeanstalk restart-app-server" in eb


def test_backup_row_branches_rds_and_aurora_behind_has_postgres() -> None:
    section = _section()
    postgres_blocks = re.findall(
        r"\{\{IF has_postgres\}\}\n(.*?)\n\{\{ENDIF\}\}", section, re.DOTALL
    )
    assert len(postgres_blocks) == 2
    for block in postgres_blocks:
        assert "pg:psql" in block and "pg:backups:capture" in block
        assert '{{IF postgres_engine == "aurora"}}' in block
        assert (
            "aws rds create-db-cluster-snapshot --db-cluster-identifier {{DB_CLUSTER_IDENTIFIER}}"
            " --db-cluster-snapshot-identifier" in block
        )
        assert "aws rds create-db-snapshot --db-instance-identifier {{DB_INSTANCE_IDENTIFIER}}" in block
    # No database command leaks outside the guards.
    unguarded = re.sub(r"\{\{IF has_postgres\}\}.*?\{\{ENDIF\}\}", "", section, flags=re.DOTALL)
    assert "aws rds " not in unguarded
    assert "psql " not in unguarded


def test_open_row_uses_configured_protocol_and_hostname() -> None:
    section = _section()
    assert "open https://{{EB_ENVIRONMENT_URL}}" not in section
    assert "open https://{{ALB_DNS_NAME}}" not in section
    assert "{{IF has_route53_dns}}`open https://{{APP_HTTPS_HOSTNAME}}`" in section
    assert "{{ELSE}}`open http://{{EB_ENVIRONMENT_URL}}`" in section
    assert "`open https://{{APP_HTTPS_HOSTNAME}}` — the ALB certificate" in section


def test_step0_and_variable_table_define_the_new_inputs() -> None:
    for token in (
        "- `eb_processes[]`",
        "- `fargate_processes[]`",
        "- `postgres_engine`",
        "| `{{EB_RUN_ENVIRONMENT}}` |",
        "| `{{FARGATE_SERVICE_NAMES}}` |",
        "| `{{FARGATE_RUN_SERVICE}}` / `{{FARGATE_RUN_PROCESS}}` |",
        "| `{{DB_INSTANCE_IDENTIFIER}}` |",
        "| `{{DB_CLUSTER_IDENTIFIER}}` |",
        "| `{{PROJECT_NAME}}` |",
        "| `{{EB_APPLICATION}}` |",
        "| `{{DB_CREDENTIALS_SECRET}}` |",
        "| `{{APP_HTTPS_HOSTNAME}}` |",
        '- "Day-to-day commands: Heroku → AWS" is ALWAYS rendered',
    ):
        assert token in DOCS, token
    assert "EB_WEB_ENVIRONMENT" not in DOCS


def _emitted_terraform_files() -> set[str]:
    # The file inventory table at the top of generate-terraform.md is the list of
    # files Step 1..9.5 actually write; every `terraform/<x>.tf` the guide points
    # an operator at must be one of them (Fargate resources live in compute.tf —
    # there is no ecs.tf or alb.tf).
    inventory = TERRAFORM[: TERRAFORM.index("## Step 0:")]
    files = set(re.findall(r"^\| `([a-z_]+\.tf)`\s+\|", inventory, re.MULTILINE))
    assert {"compute.tf", "beanstalk.tf", "security.tf", "dns.tf"} <= files, files
    return files


def test_terraform_file_references_match_the_emitted_inventory() -> None:
    section = _section()
    referenced = set(re.findall(r"`terraform/([a-z_]+\.tf)`", section))
    assert referenced, "the cheat sheet should point at generated Terraform files"
    unknown = referenced - _emitted_terraform_files()
    assert not unknown, unknown
    for bare in re.findall(r"`([a-z_]+\.tf)`", section):
        assert bare in _emitted_terraform_files(), bare
    assert "ecs.tf" not in section and "alb.tf" not in section
    assert "`aws_lb_listener.https` in `terraform/compute.tf`" in section
    assert "grant `aws_iam_role.ecs_execution` (`terraform/security.tf`)" in section


def test_pg_psql_credential_path_is_the_operator_not_the_session_role() -> None:
    # Neither generated session role can read `<project>-<env>/db-credentials`: the
    # EB instance role is scoped to `secret:<project>/*`, and the ECS task role has
    # only the ssmmessages channel actions. The rows therefore read the secret on
    # the operator's workstation and only the DSN (password at the prompt) enters
    # the session. The no-RDS-Proxy fallback stays explicit.
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    fargate = section[section.index("{{IF has_fargate}}"):section.index(DEFERRED_GUARD)]
    for table in (eb, fargate):
        assert "read it on your workstation with your own AWS CLI credentials" in table
        assert "type the password at the prompt" in table
        assert "without RDS Proxy there is no secret to read" in table
        assert "PGPASSWORD=" not in table
    assert "the EB instance role reads only `secret:{{PROJECT_NAME}}/*`" in eb
    assert "the task role carries only the `ssmmessages` channel actions" in fargate
    # Those two claims are true of the templates.
    eb_policy = TERRAFORM[TERRAFORM.index('resource "aws_iam_role_policy" "eb_read_secrets_<app_name>"'):]
    eb_policy = eb_policy[: eb_policy.index("\n}\n")]
    assert ":secret:${var.project_name}/*" in eb_policy
    assert "db-credentials" not in eb_policy
    task_exec = TERRAFORM[TERRAFORM.index('resource "aws_iam_role_policy" "ecs_task_exec"'):]
    task_exec = task_exec[: task_exec.index("\n}\n")]
    assert "secretsmanager" not in task_exec
    # Every shell line the rows propose parses under a POSIX sh (dash when present).
    import shutil
    import subprocess  # nosec B404 — test-only, inputs are literals from the guide

    sh = shutil.which("dash") or shutil.which("sh")
    script = "\n".join(
        [
            'creds=$(printf %s \'{"username":"u","password":"p"}\')',
            """jq -rn --argjson c "$creds" '$c.username, $c.password'""",
            'lb_arn=$(printf %s "arn:aws:elasticloadbalancing:us-east-1:123456789012:loadbalancer/app/awseb-x/abc")',
            'printf %s "$lb_arn"',
        ]
    )
    for cmd in ("creds=", "jq -rn --argjson", "lb_arn=$("):
        assert cmd in section, cmd
    result = subprocess.run([sh, "-n"], input=script, text=True, capture_output=True)  # nosec B603
    assert result.returncode == 0, result.stderr


def test_eb_maintenance_row_uses_the_alb_arn_eb_reports() -> None:
    # Every EB web environment is ALB-type (beanstalk.tf sets LoadBalancerType=application
    # unconditionally; the classic default has no listener actions and no WAF). For an ALB,
    # describe-environment-resources reports the load balancer's ARN in the Name field, so
    # the row uses it directly instead of resolving a "name" that is not one.
    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    row = [line for line in eb.splitlines() if line.startswith("| `heroku maintenance:on")]
    assert len(row) == 1
    row = row[0]
    assert "{{IF has_route53_dns}}" not in row and "{{ELSE}}" not in row, "the row no longer branches; every EB web environment is ALB-type"
    assert "`beanstalk.tf` sets `LoadBalancerType=application` on every web environment" in row
    assert "reports the load balancer's **ARN** in the `Name` field" in row
    arn = row.index("lb_arn=$(aws elasticbeanstalk describe-environment-resources")
    listeners = row.index("aws elbv2 describe-listeners --load-balancer-arn \"$lb_arn\"")
    assert arn < listeners
    assert "describe-load-balancers --names" not in row, "an ARN is not a valid --names value"
    # Every forwarding listener is switched (EB keeps HTTP:80 forwarding next to the
    # generated HTTPS:443 listener), saved before replacement and restored afterwards.
    assert "**every** forwarding listener" in row
    assert row.count("Listeners[?DefaultActions[0].Type=='forward'].ListenerArn") == 1
    assert "maint-$(basename \"$l\").json" in row
    assert row.index("> \"maint-") < row.index("aws elbv2 modify-listener --listener-arn \"$l\" --default-actions Type=fixed-response")
    assert "Type=='fixed-response'].ListenerArn" in row
    assert "--default-actions \"file://$f\"" in row
    # The template really does set LoadBalancerType for every web environment, outside the Route 53 block.
    eb_env = TERRAFORM[TERRAFORM.index('resource "aws_elastic_beanstalk_environment"'):]
    eb_env = eb_env[: eb_env.index('resource "aws_iam_instance_profile"')]
    assert eb_env.count('name      = "LoadBalancerType"') == 1
    lbt = eb_env.index('name      = "LoadBalancerType"')
    assert lbt < eb_env.index("# {{IF has_route53_dns}}"), "LoadBalancerType must not be gated on Route 53 DNS"


def test_open_hostname_is_the_rendered_apps_own_dns_hostname() -> None:
    # `app_domain` is the FIRST global custom domain; the tables render per app, so
    # a prod/stage pair with two hostnames would send both `open` rows to prod.
    section = _section()
    assert "{{app_domain}}" not in section
    assert section.count("open https://{{APP_HTTPS_HOSTNAME}}") == 3
    definition = [l for l in DOCS.splitlines() if l.startswith("| `{{APP_HTTPS_HOSTNAME}}` |")][0]
    assert "first `dns_hostnames[]` entry whose `heroku_app` is the app being rendered" in definition
    assert "`<your-custom-domain>` placeholder when that app has no `domain` resource" in definition
    assert "Never `{{app_domain}}`" in definition

    # Resolution rule as the variable table states it, exercised on two apps.
    def resolve(app: str, dns_hostnames: list[dict[str, str]]) -> str:
        for host in dns_hostnames:
            if host["heroku_app"] == app:
                return host["hostname"]
        return "<your-custom-domain>"

    hosts = [
        {"hostname": "prod.example.com", "heroku_app": "prod-app"},
        {"hostname": "stage.example.com", "heroku_app": "stage-app"},
    ]
    assert resolve("prod-app", hosts) == "prod.example.com"
    assert resolve("stage-app", hosts) == "stage.example.com"
    assert resolve("worker-only-app", hosts) == "<your-custom-domain>"


EB_RETENTION_IN_DAYS = (
    1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400, 545, 731, 1827, 3653,
)


def _eb_retention(requested: int) -> int:
    return min(v for v in EB_RETENTION_IN_DAYS if v >= requested)


def test_eb_retention_is_mapped_to_the_accepted_domain() -> None:
    # Clarify Q13 accepts any integer 1–3653; EB RetentionInDays accepts a discrete
    # list. The template documents the exact list and the round-up rule, Q13 tells
    # the user, and the assemble checklist validates reused preferences too.
    eb_env = TERRAFORM[TERRAFORM.index('resource "aws_elastic_beanstalk_environment"'):]
    eb_env = eb_env[: eb_env.index('resource "aws_iam_instance_profile"')]
    comment = eb_env[eb_env.index("# RetentionInDays accepts only"):eb_env.index('name      = "RetentionInDays"')]
    documented = tuple(int(n) for n in re.findall(r"\b\d+\b", comment.split("Clarify Q13")[0]))
    assert documented == EB_RETENTION_IN_DAYS
    assert "smallest accepted value that is\n  # >= operational.log_retention_days" in comment
    assert "(2 → 3, 45 → 60, 30 → 30; default 30)" in comment
    assert 'value     = "<preferences.json.operational.log_retention_days || 30>"' not in eb_env
    assert (
        'value     = "<smallest EB-accepted RetentionInDays >= '
        'preferences.json.operational.log_retention_days || 30>"'
    ) in eb_env
    assert _eb_retention(2) == 3
    assert _eb_retention(45) == 60
    assert _eb_retention(30) == 30
    assert _eb_retention(3653) == 3653
    for standard in (7, 14, 30, 90, 365):
        assert _eb_retention(standard) == standard
    clarify = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "references" / "phases" / "clarify"
    interview = (clarify / "clarify-interview.md").read_text(encoding="utf-8")
    assemble = (clarify / "clarify-assemble.md").read_text(encoding="utf-8")
    assert "smallest accepted value that is >= the\npreference (2 → 3, 45 → 60)" in interview
    assert "`operational.log_retention_days`, when present (fresh or reused preferences alike), is an integer 1–3653" in assemble


def test_maintenance_loops_cover_two_forwarding_listeners() -> None:
    # Run the row's save/replace/restore loops against a fake `aws` with an HTTP:80 and
    # an HTTPS:443 forwarding listener: both end up replaced, then both restored.
    import os
    import shutil
    import subprocess  # nosec B404 — test-only, inputs are literals from the guide
    import tempfile

    section = _section()
    eb = section[section.index("{{IF has_beanstalk}}"):section.index("{{IF has_fargate}}")]
    row = [line for line in eb.splitlines() if line.startswith("| `heroku maintenance:on")][0]
    cmds = re.findall(r"`(for l in [^`]+)`", row)
    assert len(cmds) == 2
    sh = shutil.which("dash") or shutil.which("sh")
    fake = r"""#!/bin/sh
state="$FAKE_STATE"
case "$*" in
  *"--load-balancer-arn"*"forward"*) cat "$state/forward" ;;
  *"--load-balancer-arn"*"fixed-response"*) cat "$state/fixed" ;;
  *"--listener-arns"*) echo '[{"Type":"forward","TargetGroupArn":"tg"}]' ;;
  *modify-listener*) echo "$*" >> "$state/modified" ;;
esac
"""
    with tempfile.TemporaryDirectory() as tmp:
        bindir = os.path.join(tmp, "bin")
        os.mkdir(bindir)
        with open(os.path.join(bindir, "aws"), "w") as fh:
            fh.write(fake)
        os.chmod(os.path.join(bindir, "aws"), 0o755)
        arns = "arn:x:listener/app/lb/1/80 arn:x:listener/app/lb/1/443"
        for name, text in (("forward", arns), ("fixed", arns)):
            with open(os.path.join(tmp, name), "w") as fh:
                fh.write(text)
        env = {**os.environ, "PATH": bindir + os.pathsep + os.environ["PATH"], "FAKE_STATE": tmp}
        for cmd in cmds:
            run = subprocess.run(  # nosec B603
                [sh, "-c", 'lb_arn=arn:x:lb; ' + cmd], cwd=tmp, env=env, text=True, capture_output=True
            )
            assert run.returncode == 0, run.stderr
        modified = open(os.path.join(tmp, "modified")).read().splitlines()
        assert len(modified) == 4
        assert sum("fixed-response" in m for m in modified) == 2
        assert sum("file://maint-80.json" in m for m in modified) == 1
        assert sum("file://maint-443.json" in m for m in modified) == 1


def test_pg_psql_rows_provision_the_ca_bundle_on_the_psql_host() -> None:
    # Full cutover never downloads config/rds-ca-bundle.pem (that step lives inside the
    # data-first TLS guard and writes to the Heroku checkout), so the rows fetch the
    # bundle onto the host that runs psql and point sslrootcert at that explicit path.
    section = _section()
    rows = [line for line in section.splitlines() if line.startswith("| `heroku pg:psql")]
    assert len(rows) == 2
    for row in rows:
        fetch = row.index(
            "curl -fsSo /tmp/rds-global-bundle.pem "
            "https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem"
        )
        assert fetch < row.index("psql \"postgres://")
        assert "sslmode=verify-full&sslrootcert=/tmp/rds-global-bundle.pem" in row
        assert "config/rds-ca-bundle.pem" not in row
        assert "type the password at the prompt" in row
        assert "interim_cutover_data_first" not in row
    # The only producer of config/rds-ca-bundle.pem is inside the data-first guard.
    producer = DOCS.index("curl -o config/rds-ca-bundle.pem")
    guard = DOCS.rindex('{{IF migration_approach == "interim_cutover_data_first"}}', 0, producer)
    assert "{{ENDIF}}" not in DOCS[guard:producer]


def _row(section: str, command: str) -> str:
    """The single table row whose Heroku column starts with `command`."""
    rows = [line for line in section.splitlines() if line.startswith(f"| `{command}")]
    assert len(rows) >= 1, command
    return rows[0]


def _rows(section: str, command: str) -> list[str]:
    return [line for line in section.splitlines() if line.startswith(f"| `{command}")]


CNB_GUARD = '{{IF app_containerization_method == "cnb_heroku_builder"}}'


def test_eb_rollback_gives_each_cnb_environment_its_own_process_label() -> None:
    # The CNB deploy registers `<base>-<process_type>` per environment, and each bundle's Entrypoint is
    # /cnb/process/<process_type>. One label on every environment would start the web process in the
    # worker and clock environments (or the reverse).
    rollback = next(r for r in _rows(_section(), "heroku rollback -a {{app_name}}") if "elasticbeanstalk" in r)
    assert CNB_GUARD in rollback
    cnb, dockerfile = rollback.split("{{ELSE}}", 1)
    assert "for proc in {{EB_PROCESS_TYPES}}" in cnb
    assert "--environment-name {{EB_APPLICATION}}-$proc" in cnb
    assert "--environment-name {{project_name}}-$proc" not in cnb, "a per-app EB environment name starts with the EB application name, not var.project_name"
    assert '--version-label <previous base>-$proc' in cnb
    assert "<previous label>" not in cnb
    # Dockerfile apps keep the single shared label
    assert "for env in {{EB_ENVIRONMENT_NAMES}}" in dockerfile and "--version-label <previous label>" in dockerfile
    # the label scheme the row relies on is the one the generated workflow writes
    assert '--version-label "${VERSION_BASE}-${PROCESS}"' in TERRAFORM


def test_eb_releases_row_explains_the_per_process_labels_for_cnb() -> None:
    releases = next(r for r in _rows(_section(), "heroku releases -a {{app_name}}") if "describe-application-versions" in r)
    assert CNB_GUARD in releases and "<base>-<process_type>" in releases


def test_fargate_cnb_rollback_is_a_tag_change_on_image_tag_not_container_image() -> None:
    # A buildpack app's repository is <project_name>/<heroku_app>, its tags are immutable commit SHAs,
    # and its Terraform input is image_tag_<app_sanitized>; it has no container_image_* variable.
    rollback = next(r for r in _rows(_section(), "heroku rollback -a {{app_name}}") if "ecs" in r or "image_tag" in r or "digest" in r)
    assert CNB_GUARD in rollback
    cnb, dockerfile = rollback.split("{{ELSE}}", 1)
    assert 'image_tag_{{app_sanitized}} = "<previous tag>"' in cnb
    assert "container_image_" not in cnb.replace("no `container_image_*` variable", "")
    assert "latest" not in cnb
    # Dockerfile apps keep the by-digest flow
    assert "container_image_<app>_<process_type>" in dockerfile and "@<digest>" in dockerfile
    releases = next(r for r in _rows(_section(), "heroku releases -a {{app_name}}") if "ecr describe-images" in r)
    cnb_rel = releases.split("{{ELSE}}", 1)[0]
    assert "--repository-name {{project_name}}/{{app_name}}" in cnb_rel and "commit-SHA tag" in cnb_rel
    assert "`:latest`" not in cnb_rel
    # the variable and repository the row names are the ones generate-terraform.md defines
    assert "image_tag_<app_sanitized>" in TERRAFORM and 'name                 = "${var.project_name}/<heroku_app>"' in TERRAFORM


def test_cnb_builds_pass_build_time_config_vars_by_name_only() -> None:
    # Heroku shows every config var to the buildpacks at compile time; `pack` sees only `--env NAME`.
    workflow = TERRAFORM.split("#### CNB variant", 1)[1].split("```yaml\n", 1)[1].split("\n```", 1)[0]
    assert 'BUILD_ENV_NAMES: ""' in workflow
    build = workflow.split("- name: Build image with Heroku buildpacks (no Dockerfile)", 1)[1].split("- name: Write one Dockerrun", 1)[0]
    assert '(--env "${NAME}")' in build or '--env "${NAME}"' in build
    assert '--publish "${BUILD_ENV_FLAGS[@]}"' in build
    # names only: no value is ever placed in the script or on the pack command line
    assert "--env NAME=" not in build and "--env \"${NAME}=" not in build
    assert "secrets." in build  # shown as the only source of a value, in the step's env: block comment
    docs = DOCS
    for line in (l for l in docs.splitlines() if l.lstrip().startswith("pack build") and "--publish" in l):
        assert 'BUILD_ENV_FLAGS[@]' in line, line
    assert "Build-time config vars" in docs and "heroku config -a {{app_name}}" in docs


def test_pack_build_snippets_declare_build_env_flags_before_use() -> None:
    # An undeclared array makes "${BUILD_ENV_FLAGS[@]}" fail under zsh (and `set -u` bash).
    root = Path(__file__).resolve().parent.parent / "skills" / "heroku-to-aws"
    checked = 0
    for path in root.rglob("*.md"):
        lines = path.read_text().splitlines()
        for i, line in enumerate(lines):
            if "pack build" not in line or "BUILD_ENV_FLAGS[@]" not in line or not line.lstrip().startswith("pack build"):
                continue
            start = i
            while start > 0 and not lines[start - 1].startswith("```"):
                start -= 1
            checked += 1
            assert any(l.strip() == "BUILD_ENV_FLAGS=()" for l in lines[start:i]), f"{path.name}:{i + 1}"
    assert checked >= 3
