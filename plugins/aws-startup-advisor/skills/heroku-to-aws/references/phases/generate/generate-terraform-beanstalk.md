---
_fragment: terraform-beanstalk
_of_phase: generate
_contributes:
  - terraform/beanstalk.tf
  - terraform/pipeline.tf
  - .github/workflows/deploy-eb.yml
  - .github/workflows/deploy-eb-*.yml
  - .github/workflows/promote.yml
---

# Elastic Beanstalk Terraform and deploy artifacts

> Conditional fragment. Load only when `aws-design.json` has a service with
> `aws_service == "Elastic Beanstalk"`. Produces `beanstalk.tf` and the selected EB
> deployment path (GitHub Actions, CodePipeline, or manual).

---

**Route 53 input.** Before generating EB resources, set `has_route53_dns` from the same
condition as `generate-terraform.md`'s output-structure rule: `preferences.json`
`data.dns_strategy == "route53"` and at least one eligible EB/Fargate hostname. It decides
whether the web environments use the ACM certificate from `dns.tf`.

---

## Step 6.5: Generate `beanstalk.tf` and EB deploy artifacts

Skip this step if no services in `aws-design.json` have `aws_service: "Elastic Beanstalk"`.

### CNB apps on Elastic Beanstalk

`app_containerization_method` is resolved per app in `generate-terraform.md` Step 5.5 § "Containerization method per app", and `ecr.tf` is emitted there (it does not depend on this step). For every EB app whose `app_containerization_method` is `"cnb_heroku_builder"`: add the repository-scoped inline ECR pull policy (`eb_ecr_pull_<app_name>`, no account-wide managed policy) to that app's EB instance role (`beanstalk.tf` below) and emit the CNB variant of the deploy workflow for that app — it has no Dockerfile, so its EB source bundle is a `Dockerrun.aws.json` that points at the image in ECR.

Read `preferences.design_constraints.eb_deploy_method.value`; default to `"github_actions"` when the field is absent. Always generate `beanstalk.tf` for EB services, then generate exactly one deploy path:

- `"github_actions"` → generate `$MIGRATION_DIR/.github/workflows/deploy-eb.yml` with one EB app, or one `$MIGRATION_DIR/.github/workflows/deploy-eb-<eb_app_slug>.yml` per EB app with two or more (§ `.github/workflows/deploy-eb.yml`), **and** `$MIGRATION_DIR/.github/workflows/promote.yml` (§ `promote.yml`)
- `"codepipeline"` → generate `$MIGRATION_DIR/terraform/pipeline.tf`. **Not supported for CNB apps**: the pipeline hands the GitHub source artifact straight to Elastic Beanstalk and has no build stage, so a buildpack app would arrive with neither a Dockerfile nor a `Dockerrun.aws.json`. When any EB app resolves to `"cnb_heroku_builder"` and this value is `"codepipeline"`, halt and inform (Clarify Q12d withholds this option for CNB; a stored value means stale preferences) — ask the user to choose `github_actions` or `manual` and rewrite `eb_deploy_method` with `chosen_by: "user"` before continuing.
- `"manual"` → generate neither deploy automation artifact; document CLI deployment in `MIGRATION_GUIDE.md` (`generate-docs.md` Phase 3 has a CNB variant: `pack build --publish` plus one `Dockerrun.aws.json` bundle per process type)

### EB name resolution (run once, before `beanstalk.tf`, the deploy artifacts and `pipeline.tf`)

Every Elastic Beanstalk name comes from this one section; nothing else in this file or in
`generate-docs.md` derives one. Names are fixed at generation time and written as literals.

Collect `eb_apps` = the distinct `heroku_app` values of `aws-design.json` `services[]` entries with
`aws_service: "Elastic Beanstalk"`, sorted. Two modes:

- **Shared names (exactly one EB app).** `<eb_app_suffix>` is empty. The EB application is
  `var.project_name`, each environment is `${var.project_name}-<process_type>`, and the instance
  role and profile are `${var.project_name}-eb-instance` and `${var.project_name}-eb-profile`.
  This is the naming this skill has always produced for one app; nothing changes for it.
- **Per-app names (two or more EB apps).** `<eb_app_suffix>` is `-<eb_app_slug>`. The EB
  application is `${var.project_name}<eb_app_suffix>`, each environment is
  `${var.project_name}<eb_app_suffix>-<process_type>`, and the instance role and profile are
  `${var.project_name}<eb_app_suffix>-eb-instance` and `${var.project_name}<eb_app_suffix>-eb-profile`.
  With the shared form a second app would create a second application, environments and role with
  the same names as the first (Terraform cannot apply them, and a staging and a production app
  would resolve to the same environments), so each app needs its own.

In both modes an environment's name is its application's name, a dash, and the process type.
Deploy artifacts rely on that.

**`<eb_app_slug>`** (per-app mode only). Start from the Heroku app name: lowercase it, replace each
run of characters outside `a-z0-9` with `-`, and trim leading and trailing `-` (use `app` if
nothing is left). Then fit it:

1. An Elastic Beanstalk environment name is at most 40 characters. `room` = 40 − `len(project_name)`
   − 1 − 1 − `len(longest process_type among the EB services of all EB apps)`, where `project_name`
   is the `terraform.tfvars` value. The two `1`s are the dashes before the slug and before the
   process type. If `room` is below 3, halt and tell the user the project name or a process type is
   too long for per-app names and ask for a shorter `project_name`.
2. Truncate the slug to `room` characters and trim a trailing `-`.
3. Compute every app's _natural_ slug (steps above). An app's _environment names_ are
   `<slug>-<process_type>` for each of its own EB process types. Process types may contain dashes, so
   two different slugs can give the same environment name: app `foo` with process `bar-worker` and app
   `foo-bar` with process `worker` both reach `foo-bar-worker`. Walk `eb_apps` in sorted order and
   give each app the natural slug when that slug is not assigned to an earlier app and none of the
   app's environment names equals an environment name of an earlier app. Otherwise rebuild it for
   n = 2, 3, … as the original slug truncated to `room − len(n) − 1` characters (trailing `-`
   trimmed), then `-`, then `n`, and take the first n whose result meets the same two conditions and
   is also not the natural slug of any other app. A rebuilt slug can itself collide (with `room` 6,
   `hell-2` and `hello-2` both rebuild `hello-2` to `hell-2`), so keep incrementing n; if
   `room − len(n) − 1` drops below 1, halt with the message from step 1. The resolved map of app to
   slug is the only source for the application and environment names in `beanstalk.tf`, the deploy
   workflows, `pipeline.tf` and the guide; none of them recomputes a name.

The longest environment name is then at most 40 characters, so the instance role
(`<project_name><eb_app_suffix>-eb-instance`, 12 more characters than the environment's prefix)
stays well inside IAM's 64-character limit. Examples, for `project_name = "shop"` unless noted:

| Heroku apps (process types) | `room` | Application | Environment |
| --- | --- | --- | --- |
| `shop-staging` (web, worker) | 28 | `shop-shop-staging` | `shop-shop-staging-web` |
| `shop-production` (web, worker) | 28 | `shop-shop-production` | `shop-shop-production-worker` |
| `acme-platform-production-api-service` (web, scheduler), `project_name = "acme-platform-prod"` | 11 | `acme-platform-prod-acme-platfo` | `acme-platform-prod-acme-platfo-scheduler` (40) |
| `billing-service-eu`, `billing-service-us` (web, scheduler), `project_name = "acme-platform-prod"` | 11 | `…-billing-ser`, `…-billing-s-2` | `…-billing-ser-scheduler`, `…-billing-s-2-scheduler` |

### `beanstalk.tf` — EB Application and Environments

`<eb_app_suffix>` is the value from EB name resolution above: empty with one EB app, `-<eb_app_slug>` with two or more.

```hcl
# Select the latest Elastic Beanstalk Docker platform for Amazon Linux 2023.
# The regex intentionally constrains the lookup to Docker on AL2023 while
# avoiding a hardcoded platform version that can go stale.
data "aws_elastic_beanstalk_solution_stack" "docker" {
  most_recent = true
  name_regex  = "^64bit Amazon Linux 2023 .* running Docker$"
}

resource "aws_elastic_beanstalk_application" "<app_name>" {
  name        = "${var.project_name}<eb_app_suffix>"
  description = "Migrated from Heroku app: <heroku_app>"
}

resource "aws_elastic_beanstalk_environment" "<app_name>_<process_type>" {
  name                = "${var.project_name}<eb_app_suffix>-<process_type>"
  application         = aws_elastic_beanstalk_application.<app_name>.name
  solution_stack_name = data.aws_elastic_beanstalk_solution_stack.docker.name
  tier                = "WebServer"

  setting {
    namespace = "aws:autoscaling:launchconfiguration"
    name      = "InstanceType"
    value     = var.eb_instance_type_<app_name>_<process_type>
  }

  setting {
    namespace = "aws:autoscaling:launchconfiguration"
    name      = "IamInstanceProfile"
    value     = aws_iam_instance_profile.eb_<app_name>.name
  }

  # MinSize cannot be 0: this option accepts 1–10000, so a quiesced environment is NOT
  # expressed here. Phase 6 drains the Auto Scaling group with the ASG API and must not
  # apply this resource while var.writers_quiesced is true — an apply restores MinSize
  # and starts writers again.
  setting {
    namespace = "aws:autoscaling:asg"
    name      = "MinSize"
    value     = var.eb_min_instances_<app_name>_<process_type>
  }

  setting {
    namespace = "aws:autoscaling:asg"
    name      = "MaxSize"
    value     = var.eb_max_instances_<app_name>_<process_type>
  }

  setting {
    namespace = "aws:elasticbeanstalk:environment"
    name      = "EnvironmentType"
    value     = "<LoadBalanced for web, SingleInstance for worker/clock/custom>"
  }

  # {{IF process_type == "web"}}
  setting {
    namespace = "aws:elasticbeanstalk:environment:process:default"
    name      = "HealthCheckPath"
    value     = var.eb_health_check_path_<app_sanitized>_web
  }
  # Always an Application Load Balancer: EB's default is classic, which WAFv2 cannot attach to.
  setting {
    namespace = "aws:elasticbeanstalk:environment"
    name      = "LoadBalancerType"
    value     = "application"
  }
  # {{IF aws_config.scheme == "internal"}}  (an Internal Routing app, design-mapping 3D.1)
  setting {
    namespace = "aws:ec2:vpc"
    name      = "ELBScheme"
    value     = "internal"
  }
  setting {
    namespace = "aws:ec2:vpc"
    name      = "ELBSubnets"
    value     = <comma-separated PRIVATE subnet IDs>
  }
  # {{ENDIF}}
  # {{IF has_route53_dns}}
  # HTTPS on the EB load balancer, using the certificate dns.tf issues. Without this a
  # custom domain pointed at the environment serves plain HTTP only.
  setting {
    namespace = "aws:elbv2:listener:443"
    name      = "ListenerEnabled"
    value     = "true"
  }
  setting {
    namespace = "aws:elbv2:listener:443"
    name      = "Protocol"
    value     = "HTTPS"
  }
  setting {
    namespace = "aws:elbv2:listener:443"
    name      = "SSLCertificateArns"
    value     = aws_acm_certificate_validation.app.certificate_arn
  }
  setting {
    namespace = "aws:elbv2:listener:443"
    name      = "SSLPolicy"
    value     = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  }
  # {{ENDIF}}
  # {{ENDIF}}

  # {{IF process_type != "web"}}
  setting {
    namespace = "aws:elasticbeanstalk:healthreporting:system"
    name      = "SystemType"
    value     = "basic"
  }
  # {{ENDIF}}

  setting {
    namespace = "aws:ec2:vpc"
    name      = "VPCId"
    value     = <vpc_id from vpc_design>
  }

  setting {
    namespace = "aws:ec2:vpc"
    name      = "Subnets"
    value     = <comma-separated subnet IDs>
  }

  setting {
    namespace = "aws:autoscaling:launchconfiguration"
    name      = "SecurityGroups"
    value     = aws_security_group.app.id
  }

  setting {
    namespace = "aws:elasticbeanstalk:command"
    name      = "DeploymentPolicy"
    value     = var.eb_deployment_policy
  }

  # Stream instance logs to CloudWatch Logs so `aws logs tail` works (the
  # `heroku logs --tail` equivalent in MIGRATION_GUIDE.md § Day-to-day commands).
  # The Docker application log lands in
  # /aws/elasticbeanstalk/<environment>/var/log/eb-docker/containers/eb-current-app/stdouterr.log
  setting {
    namespace = "aws:elasticbeanstalk:cloudwatch:logs"
    name      = "StreamLogs"
    value     = "true"
  }

  # RetentionInDays accepts only 1, 3, 5, 7, 14, 30, 60, 90, 120, 150, 180, 365, 400,
  # 545, 731, 1827, 3653. Clarify Q13 allows any integer 1–3653 (including a reused
  # preferences.json), so the generator emits the smallest accepted value that is
  # >= operational.log_retention_days (2 → 3, 45 → 60, 30 → 30; default 30). Never copy
  # the raw preference: an unlisted value fails environment creation/update.
  setting {
    namespace = "aws:elasticbeanstalk:cloudwatch:logs"
    name      = "RetentionInDays"
    value     = "<smallest EB-accepted RetentionInDays >= preferences.json.operational.log_retention_days || 30>"
  }

  # {{IF process_type == "web"}}
  # The one listen port for this web app. Heroku injected PORT; a pack-built (CNB)
  # image does not, so this property is how the process learns it. The CNB deploy
  # workflow's EB_CONTAINER_PORT and Dockerrun ContainerPort carry the same tfvars value.
  setting {
    namespace = "aws:elasticbeanstalk:application:environment"
    name      = "PORT"
    value     = var.eb_application_port_<app_sanitized>_web
  }
  # {{ENDIF}}

  setting {
    namespace = "aws:elasticbeanstalk:application:environment"
    name      = "PROCESS_TYPE"
    value     = "<process_type>"
  }

  # Emit one environmentsecrets setting per sensitive Heroku config var.
  setting {
    namespace = "aws:elasticbeanstalk:application:environmentsecrets"
    name      = "DATABASE_URL"
    value     = "<secret-or-parameter-arn>"
  }
}

# {{IF process_type == "web"}}
# WAF web ACL on the Elastic Beanstalk ALB (tf-best-practices § Internet-facing ALB). Every web
# environment above sets LoadBalancerType = application, and for an ALB the environment reports the
# load balancer's ARN in load_balancers[0], which WAFv2 associates with directly (no lookup by name).
# Use the restricted ACL (Step 5) when this entry carries effective trusted_ip_ranges. Omit the whole
# association when aws_config.scheme == "internal" (an internal load balancer gets no WAF).
# {{IF aws_config.scheme != "internal"}}
resource "aws_wafv2_web_acl_association" "<app_name>_<process_type>" {
  resource_arn = aws_elastic_beanstalk_environment.<app_name>_<process_type>.load_balancers[0]
  web_acl_arn  = aws_wafv2_web_acl.app.arn   # or aws_wafv2_web_acl.app_restricted_<n>.arn
}
# {{ENDIF}}
# {{ENDIF}}

resource "aws_iam_instance_profile" "eb_<app_name>" {
  name = "${var.project_name}<eb_app_suffix>-eb-profile"
  role = aws_iam_role.eb_instance_<app_name>.name
}

resource "aws_iam_role" "eb_instance_<app_name>" {
  name = "${var.project_name}<eb_app_suffix>-eb-instance"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "eb_web_tier_<app_name>" {
  role       = aws_iam_role.eb_instance_<app_name>.name
  policy_arn = "arn:aws:iam::aws:policy/AWSElasticBeanstalkWebTier"
}

# Only when this app's app_containerization_method == "cnb_heroku_builder": the EB
# Docker platform pulls the pack-built image from ECR, so the instance role needs read access
# to this app's repository.
# Do NOT attach the AmazonEC2ContainerRegistryReadOnly managed policy here: it allows image
# reads on Resource "*", so every app's instance role could pull every repository in the
# account. This inline policy scopes the pull actions to this app's repository;
# ecr:GetAuthorizationToken is not resource-scoped and must stay on "*", alone in its
# statement: the Terraform policy check allows that one-action statement and nothing wider.
resource "aws_iam_role_policy" "eb_ecr_pull_<app_name>" {
  name = "${var.project_name}-eb-ecr-pull"
  role = aws_iam_role.eb_instance_<app_name>.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ecr:GetAuthorizationToken"]
        Resource = "*"
      },
      {
        Effect = "Allow"
        Action = [
          "ecr:BatchGetImage",
          "ecr:GetDownloadUrlForLayer",
          "ecr:BatchCheckLayerAvailability"
        ]
        Resource = aws_ecr_repository.<app_name>.arn
      }
    ]
  })
}
# Session Manager access for `aws ssm start-session` (the `heroku run bash` equivalent in
# MIGRATION_GUIDE.md § Day-to-day commands). The environment has no EC2 key pair and no
# :22 ingress, so `eb ssh` cannot reach an instance; AWSElasticBeanstalkWebTier grants no
# ssm:*/ssmmessages:* either. The SSM agent is preinstalled on the AL2023 Docker platform.
# Do NOT attach the AmazonSSMManagedInstanceCore managed policy here: it also allows
# ssm:GetParameter(s) on Resource "*", which would widen the parameter-read boundary that
# eb_read_secrets_<app_name> keeps under parameter/<project>/*. This inline policy carries
# only the actions the agent needs to register and open a session channel.
# Keep the two statements separate. ssm:UpdateInstanceInformation (the agent's heartbeat)
# is authorized against the EC2 instance ARN, so it is scoped to instances in this account
# and Region. Three of the four ssmmessages channel actions have no resource type;
# OpenDataChannel takes the session type. All four stay together on "*", alone in their
# statement, because that is the one statement shape the Terraform policy check exempts:
# Resource "*" is allowed only when the statement lists nothing but those four actions.
resource "aws_iam_role_policy" "eb_ssm_<app_name>" {
  name = "${var.project_name}-eb-session-manager"
  role = aws_iam_role.eb_instance_<app_name>.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["ssm:UpdateInstanceInformation"]
        Resource = "arn:aws:ec2:${var.aws_region}:${data.aws_caller_identity.current.account_id}:instance/*"
      },
      {
        Effect = "Allow"
        Action = [
          "ssmmessages:CreateControlChannel",
          "ssmmessages:CreateDataChannel",
          "ssmmessages:OpenControlChannel",
          "ssmmessages:OpenDataChannel"
        ]
        Resource = "*"
      }
    ]
  })
}

resource "aws_iam_role_policy" "eb_read_secrets_<app_name>" {
  name = "${var.project_name}-eb-read-secrets"
  role = aws_iam_role.eb_instance_<app_name>.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "secretsmanager:GetSecretValue",
        "ssm:GetParameter",
        "ssm:GetParameters"
      ]
      Resource = [
        "arn:aws:secretsmanager:${var.aws_region}:${data.aws_caller_identity.current.account_id}:secret:${var.project_name}/*",
        "arn:aws:ssm:${var.aws_region}:${data.aws_caller_identity.current.account_id}:parameter/${var.project_name}/*"
      ]
    }]
  })
}
```

**Per-environment rules:**

- Web process types: `environment_type = "LoadBalanced"`; EB auto-provisions the ALB.
- Worker/clock/custom process types: `environment_type = "SingleInstance"`; no ALB, no public endpoint, persistent Docker CMD process.
- Do NOT use EB Worker tier. Heroku workers are persistent processes, not SQS consumers.
- Do NOT generate persistent EB environments for `release` process types. Heroku release-phase commands are run-once deployment hooks and must be handled manually or by a deployment hook.
- Use `data.aws_elastic_beanstalk_solution_stack.docker.name`, not a hardcoded platform version.

### `.github/workflows/deploy-eb.yml` — GitHub Actions EB Deploy (Default)

Emit this file when `eb_deploy_method.value` is `"github_actions"` or absent.
**Two variants, chosen per app.** The workflow lives in the app's repository, so each
app gets the variant its `app_containerization_method` (§ "Containerization method per
app") resolves to. `"dockerfile"` → emit the source-bundle workflow below as-is (the app's
own Dockerfile is built by Elastic Beanstalk). `"cnb_heroku_builder"` → emit the CNB
variant in § "CNB variant" instead — same triggers, same OIDC role, but the build step is
`pack build --publish` to ECR and each environment receives a `Dockerrun.aws.json` bundle.
In a `partial` estate the two variants coexist across repositories; never run `pack build`
for an app that has a Dockerfile. The workflow uses GitHub OIDC role assumption, packages the source bundle, creates one EB application version, and updates every generated EB environment of **its own app** (web, worker, clock, custom). In a promote pair (§ `promote.yml`) the staging app's workflow deploys it on every push to `main`, and the production app's workflow runs only when a person starts it, so production receives versions through the approval-gated `promote.yml`. A CNB app is promoted by the explicit-label CNB promote variant (§ "CNB promote variant"), which never reads a label from a staging environment, and the `<eb_deploy_trigger>` rule of § GitHub Actions rules applies to the CNB workflow as well.

**One file per EB app in per-app mode.** With one EB app the file is `.github/workflows/deploy-eb.yml` and `<eb_app_label>` below is empty. With two or more it is `.github/workflows/deploy-eb-<eb_app_slug>.yml` for each EB app, `<eb_app_label>` is a space followed by `(<heroku_app>)`, and every file carries that app's own application and environment names from EB name resolution. A single shared file cannot name two applications, and the second app would otherwise have no workflow at all.

```yaml
name: Deploy Elastic Beanstalk<eb_app_label>

on:
  <eb_deploy_trigger>

permissions:
  id-token: write
  contents: read

env:
  AWS_REGION: <target_region>
  # The EB application's name from EB name resolution (aws_elastic_beanstalk_application.name), not the Heroku app name.
  EB_APPLICATION_NAME: <eb_application_name>
  EB_ENVIRONMENTS: "<space-separated EB environment names of this app from EB name resolution>"

jobs:
  deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}

      - name: Package source bundle
        run: |
          zip -r app.zip . -x '.git/*' 'node_modules/*'

      - name: Create application version
        run: |
          VERSION_LABEL="${GITHUB_SHA}-${GITHUB_RUN_NUMBER}-${GITHUB_RUN_ATTEMPT}"
          BUCKET="$(aws elasticbeanstalk create-storage-location --query S3Bucket --output text)"
          aws s3 cp app.zip "s3://${BUCKET}/${EB_APPLICATION_NAME}/${VERSION_LABEL}.zip"
          aws elasticbeanstalk create-application-version \
            --application-name "${EB_APPLICATION_NAME}" \
            --version-label "${VERSION_LABEL}" \
            --source-bundle "S3Bucket=${BUCKET},S3Key=${EB_APPLICATION_NAME}/${VERSION_LABEL}.zip"
          for ENVIRONMENT in ${EB_ENVIRONMENTS}; do
            aws elasticbeanstalk update-environment \
              --environment-name "${ENVIRONMENT}" \
              --version-label "${VERSION_LABEL}"
          done
```

**GitHub Actions rules:**

- Emit one workflow per EB app, never one per EB environment: one file with one EB app, one `deploy-eb-<eb_app_slug>.yml` per app with two or more.
- `<eb_deploy_trigger>` is `push:` with `branches: [main]`, except for an app that sits at `stage: "production"` in a `pipeline` resource's `config.stages[]`: its trigger is `workflow_dispatch:` only. Without that, a push to `main` would deploy straight to the production application of a staging and production pair, and in per-app mode every app has its own workflow. Production then receives a release when a person runs this workflow, or through the approval-gated `promote.yml` (§ `promote.yml`) when a promote pair resolves.
- `EB_APPLICATION_NAME` and `EB_ENVIRONMENTS` are the names from EB name resolution, written as literals. In per-app mode they are this app's own names, so one app's workflow never touches another app's environments.
- `EB_ENVIRONMENTS` MUST include every generated EB environment for the app, not only the `web` one.
- In a promote pair (§ `promote.yml`) the staging app's own workflow deploys it on every push and the production app's workflow is manual-only; the production app's environments never appear in the staging file. Without a promote pair, `promote.yml` is an approval-gated redeploy of a chosen version to the app's own environments.
- The workflow assumes a GitHub OIDC role through `secrets.AWS_ROLE_ARN`; document the required role setup in `MIGRATION_GUIDE.md`.
- The version label is `${GITHUB_SHA}-${GITHUB_RUN_NUMBER}-${GITHUB_RUN_ATTEMPT}`. GitHub keeps `GITHUB_RUN_NUMBER` on a rerun and increments only `GITHUB_RUN_ATTEMPT`; without the attempt a rerun after a failed `update-environment` would stop at `create-application-version` because the label already exists.
- Do not emit `pipeline.tf` when this method is selected.

#### CNB variant (`containerization_method == "cnb_heroku_builder"`)

```yaml
name: Build with buildpacks and deploy to Elastic Beanstalk<eb_app_label>
on:
  <eb_deploy_trigger>
permissions:
  id-token: write
  contents: read
env:
  AWS_REGION: <target_region>
  # The EB application's name from EB name resolution (aws_elastic_beanstalk_application.name), not the Heroku app name;
  # environment names are "<EB_APPLICATION_NAME>-<process_type>" in both modes.
  EB_APPLICATION_NAME: <eb_application_name>
  ECR_REPOSITORY: <project_name>/<heroku_app>
  # Follows the app's Heroku stack: heroku-22 -> heroku/builder:22 (deprecated upstream), heroku-24 -> heroku/builder:24,
  # heroku-26 or unknown -> heroku/builder:26 (Heroku's recommended builder).
  CNB_BUILDER: heroku/builder:<22|24|26>
  # Every process type with a generated EB environment, from aws-design.json (never release).
  EB_PROCESS_TYPES: "web worker"
  # ContainerPort of every Dockerrun bundle of this app. App with an EB web environment: the exact
  # value of eb_application_port_<app_sanitized>_web in terraform.tfvars (the same port the EB PORT
  # property carries). App with no EB web environment (worker/clock only): the literal 8080 -- that
  # variable is not emitted for it; EB's Docker platform still requires a ContainerPort and nothing listens on it.
  EB_CONTAINER_PORT: "<eb_application_port_<app_sanitized>_web | 8080 when the app has no EB web environment>"
  # Config vars the buildpacks read while building (Containerization Prerequisites in MIGRATION_GUIDE.md),
  # as space-separated NAMES only, e.g. "NPM_TOKEN RAILS_MASTER_KEY". Empty when the app needs none.
  # Heroku shows every config var to the buildpacks at compile time; pack passes only the names listed here.
  BUILD_ENV_NAMES: ""
jobs:
  build-and-deploy:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}
      - uses: aws-actions/amazon-ecr-login@v2
        id: ecr
      - uses: buildpacks/github-actions/setup-pack@v6.2.2
      - name: Build image with Heroku buildpacks (no Dockerfile)
        # One line per name in BUILD_ENV_NAMES, each sourced from a GitHub secret. The value reaches
        # pack through this environment only; it is never written into the script or the command line.
        # Add a block-style `env:` key here only when BUILD_ENV_NAMES is not empty, one line per name
        # (never flow style `env: {}`: the artifact checker rejects it):
        #   env:
        #     NPM_TOKEN: ${{ secrets.NPM_TOKEN }}
        run: |
          IMAGE="${{ steps.ecr.outputs.registry }}/${ECR_REPOSITORY}:${GITHUB_SHA}"
          BUILD_ENV_FLAGS=()
          for NAME in ${BUILD_ENV_NAMES}; do BUILD_ENV_FLAGS+=(--env "${NAME}"); done
          # The repository has immutable tags. A rerun of this commit (for example after a
          # failed deployment) reuses the image it already published instead of failing on
          # ImageTagAlreadyExistsException -- but only when that image is linux/amd64, the
          # architecture Design pinned for CNB apps (builders 24/26 also publish arm64).
          if aws ecr describe-images --repository-name "${ECR_REPOSITORY}" --image-ids "imageTag=${GITHUB_SHA}" > /dev/null 2>&1; then
            ARCHES="$(docker manifest inspect --verbose "${IMAGE}" | jq -r 'if type == "array" then map(.Descriptor.platform.architecture) | join(" ") else .Descriptor.platform.architecture end')"
            case " ${ARCHES} " in
              *" amd64 "*) echo "Reusing existing linux/amd64 image ${IMAGE}" ;;
              *) echo "::error::${IMAGE} exists but is '${ARCHES}', not amd64; delete that tag (aws ecr batch-delete-image) and rerun" ; exit 1 ;;
            esac
          else
            pack build "${IMAGE}" --builder "${CNB_BUILDER}" --platform linux/amd64 --publish "${BUILD_ENV_FLAGS[@]}"
          fi
          echo "IMAGE=${IMAGE}" >> "$GITHUB_ENV"
      - name: Write one Dockerrun bundle per process type
        run: |
          for PROCESS in ${EB_PROCESS_TYPES}; do
            mkdir -p "dockerrun/${PROCESS}"
            cat > "dockerrun/${PROCESS}/Dockerrun.aws.json" <<JSON
          {
            "AWSEBDockerrunVersion": "1",
            "Image": { "Name": "${IMAGE}", "Update": "true" },
            "Ports": [{ "ContainerPort": "${EB_CONTAINER_PORT}" }],
            "Entrypoint": "/cnb/process/${PROCESS}"
          }
          JSON
            zip -q -j "dockerrun/${PROCESS}.zip" "dockerrun/${PROCESS}/Dockerrun.aws.json"
          done
      - name: Create one application version per process type and deploy it
        run: |
          VERSION_BASE="${GITHUB_SHA}-${GITHUB_RUN_NUMBER}-${GITHUB_RUN_ATTEMPT}"
          BUCKET="$(aws elasticbeanstalk create-storage-location --query S3Bucket --output text)"
          for PROCESS in ${EB_PROCESS_TYPES}; do
            aws s3 cp "dockerrun/${PROCESS}.zip" "s3://${BUCKET}/${EB_APPLICATION_NAME}/${VERSION_BASE}-${PROCESS}.zip"
            aws elasticbeanstalk create-application-version \
              --application-name "${EB_APPLICATION_NAME}" \
              --version-label "${VERSION_BASE}-${PROCESS}" \
              --source-bundle "S3Bucket=${BUCKET},S3Key=${EB_APPLICATION_NAME}/${VERSION_BASE}-${PROCESS}.zip"
            aws elasticbeanstalk update-environment \
              --environment-name "${EB_APPLICATION_NAME}-${PROCESS}" \
              --version-label "${VERSION_BASE}-${PROCESS}"
          done
```

**CNB variant rules:**

- Keep the three steps separate and keep the deploy step in exactly this shape. The
  mandatory artifact checker (`validate-migration-artifacts.py --require-eb-workflow`,
  `generate.md`) verifies the step that calls `elasticbeanstalk`: it accepts plain
  `${VAR}` interpolation, the `create-storage-location` lookup, `aws`/`zip`/`echo`
  commands and one `for` loop over a literal list from `env:`, and it rejects heredocs,
  `$(...)`, `${VAR%%=*}`, `cd`, `mkdir`, redirects and assignments inside the loop. The
  Dockerrun heredoc and the `mkdir`/redirect therefore live in their own step that
  never mentions `elasticbeanstalk`. Do not merge the bundle step into the deploy step.
- `EB_APPLICATION_NAME` is this app's EB application name from EB name resolution (`var.project_name`
  with one EB app, `${var.project_name}-<eb_app_slug>` with two or more), so `${EB_APPLICATION_NAME}-${PROCESS}`
  is exactly the environment name `beanstalk.tf` creates. The file name, `<eb_app_label>` and
  `<eb_deploy_trigger>` follow the same one-file-per-EB-app rule as the source-bundle workflow
  (§ GitHub Actions rules), including the manual-only trigger for a production-stage app.
  `EB_PROCESS_TYPES` MUST list every process type with a generated EB environment and
  never `release`.
- The image is built once per push and shared by every process type; only the
  `Entrypoint` differs per environment. Never build per environment. The tag is the
  commit SHA in an `IMMUTABLE` repository, so the build step first checks
  `aws ecr describe-images` and reuses an existing image for that commit; a rerun of a
  failed deployment never republishes. The same `${IMAGE}` string is written into every
  bundle of the run.
- Version labels are `${GITHUB_SHA}-${GITHUB_RUN_NUMBER}-${GITHUB_RUN_ATTEMPT}-${PROCESS}`.
  GitHub keeps `GITHUB_RUN_NUMBER` unchanged on a rerun and increments only
  `GITHUB_RUN_ATTEMPT`; Elastic Beanstalk rejects `create-application-version` for an
  existing label, so without the attempt a rerun after a failed `update-environment`
  would stop before retrying the environment update. Keep the attempt in the label (the
  Dockerfile variant does the same).
- Every publishing `pack build` passes `--platform linux/amd64`. Design pins CNB apps to
  x86_64 (`generate-terraform.md` Step 5.5 § "Architecture"); `heroku/builder:24` and `:26` are multi-arch, so
  without the flag `pack` would build for the host's architecture. Reusing an existing tag
  is gated on its architecture: `docker manifest inspect --verbose` (after
  `amazon-ecr-login`) must report `amd64`, otherwise the step fails with an error naming
  the tag to delete; never reuse an image of another architecture. `ubuntu-latest` is
  amd64, so the flagged build succeeds there; a host that cannot run amd64 containers fails
  the build instead of publishing an arm64 image.
- `BUILD_ENV_NAMES` lists the config vars the buildpacks need **while building**. Heroku
  shows every config var to the buildpacks at compile time; `pack` passes none unless
  `--env NAME` names it. The generator cannot know which ones matter (the inventory holds
  config var **keys**, never values), so it writes `""` and the guide's Containerization
  Prerequisites tell the user which to add: private registry tokens (`NPM_TOKEN`,
  `BUNDLE_GEMS__*`, `PIP_EXTRA_INDEX_URL`) and the keys an asset-compilation step reads
  (`RAILS_MASTER_KEY`, `SECRET_KEY_BASE`). For each name, add one line to the build step's
  `env:` (`NAME: ${{ secrets.NAME }}`) and the name to `BUILD_ENV_NAMES`. The value is
  never interpolated into the `run:` script, a `pack` argument or a log line: `--env NAME`
  (no `=value`) reads it from the step's environment. Anything a buildpack bakes into the
  image is readable from the image, so a build-time secret must never be one the running
  app should not hold.
- `EB_CONTAINER_PORT` is the Dockerrun `ContainerPort` of every bundle of the app. For
  an app with an EB web environment it is the value of
  `eb_application_port_<app_sanitized>_web` in `terraform.tfvars` — the only port the
  web app has: the EB `PORT` property (`beanstalk.tf`), the Dockerrun `ContainerPort` and
  the host proxy all use it; never write a different literal for such an app. For an app
  with **no** EB web environment (worker/clock/custom only) that variable is not emitted
  (Step 2), so write the literal `8080`: EB's Docker platform requires a `ContainerPort`
  and no process listens on it. Worker/clock/custom environments of a web app receive the
  web port for the same reason. Never emit the unresolved
  `eb_application_port_*` placeholder.
- `setup-pack` is pinned to a full release tag (`v6.2.2`, verified to contain
  `setup-pack/action.yml`). The repository does not publish moving major tags such as
  `@v5` or `@v6`; a workflow referencing one fails at checkout. When bumping, check
  `gh api repos/buildpacks/github-actions/tags` and that the file exists at the new tag.
- `CNB_BUILDER` follows the app's Heroku stack (`apps[].stack`): `heroku-22` →
  `heroku/builder:22` (deprecated upstream — note it in `MIGRATION_GUIDE.md`), `heroku-24` →
  `heroku/builder:24`, `heroku-26` or unknown/EOL stacks → `heroku/builder:26` (Heroku's
  recommended builder; source github.com/heroku/cnb-builder-images). All three ship
  .NET, Go, Java, Node.js, PHP, Python, Ruby and Scala buildpacks. Do not emit Fir builders.
- The OIDC role needs two ECR statements in addition to the Elastic Beanstalk
  permissions, and `MIGRATION_GUIDE.md` Phase 3 documents them with the role setup:
  - `ecr:GetAuthorizationToken` on `"Resource": "*"` — the action is not
    resource-scoped; a repository ARN in that statement makes `amazon-ecr-login` fail
    with AccessDenied.
  - On the app's repository ARN (`aws_ecr_repository.<app_name>.arn`):
    `ecr:DescribeImages`, `ecr:BatchGetImage`, `ecr:BatchCheckLayerAvailability`,
    `ecr:InitiateLayerUpload`, `ecr:UploadLayerPart`, `ecr:CompleteLayerUpload`,
    `ecr:PutImage`. `pack build --publish` reads the existing manifest
    (`BatchGetImage`) before it writes layers; `describe-images` is the rerun check.
- Private Heroku buildpacks (custom `BUILDPACK_URL`s) are not resolved by the Heroku
  builder; list them in `MIGRATION_GUIDE.md` as needing `--buildpack` flags or a
  Dockerfile for that app.

### `.github/workflows/promote.yml` — Promote an existing version to production

Heroku's `pipelines:promote` moves the slug that is already running on staging to
production. Elastic Beanstalk's unit is the application version with its S3 source
bundle, so promote is: take the version label running on the staging environment,
register that same version (same bundle) in the production EB application, update the
production environments. With the default `deploy-eb.yml` the bundle is application
source with a Dockerfile, which Elastic Beanstalk builds on the production instances:
promote redeploys the exact source version that was tested on staging, not a prebuilt
image. Only the image-based variant (a `Dockerrun.aws.json` bundle pointing at an
immutable image reference, see the CNB rule below) gives a no-rebuild guarantee. The
approval click lives in a GitHub **environment** named `production` with required
reviewers, which the customer creates once in the repository settings.

**Resolve the two sides against the generated EB services before emitting:**

- `PRODUCTION_APP` = this app's generated EB application name;
  `PRODUCTION_ENVIRONMENTS` = every generated EB environment of this app (the services
  in `aws-design.json` with `aws_service: "Elastic Beanstalk"` and this `heroku_app`),
  same rule as `EB_ENVIRONMENTS` in `deploy-eb.yml`.
- A **promote pair** exists when this app sits at `stage: "production"` in a `pipeline`
  resource's `stages[]`, the app at `stage: "staging"` in that pipeline (or
  `"development"` when there is no staging stage) is itself in `aws-design.json` with
  Elastic Beanstalk services, the two apps share the repository, **and the two sides
  resolve to different generated names** (see "Distinct names" below). Then
  `STAGING_APP` = that app's generated EB application name and `STAGING_ENVIRONMENT` =
  any one of its generated EB environments: prefer its `web` environment, otherwise the
  first one (a worker-only app has no web environment; every environment of an app
  receives the same version label from `deploy-eb.yml`, so any of them identifies the
  running version). In a promote pair the staging app's own deploy workflow
  (§ GitHub Actions rules) deploys it on push, and production receives versions only through this file.
- **Distinct names.** A pair needs `STAGING_APP != PRODUCTION_APP` and no staging
  environment name equal to a production environment name. With one EB app there is no
  second app, so no pair exists. With two or more, EB name resolution (above) gives every
  app its own application, environments and roles and halts rather than emit two
  environments with one name, so the two sides of a pipeline always resolve to
  different generated names and `STAGING_APP`, `STAGING_ENVIRONMENT`, `PRODUCTION_APP` and
  `PRODUCTION_ENVIRONMENTS` all come from that one map. Before that resolution existed, two
  apps in a design shared `var.project_name` as their application name and the same
  environments, so a push to staging would have deployed to production and `promote.yml`
  would have promoted production onto itself; the per-app names are what rule that out.
- Otherwise there is **no generated staging source**: the app is in no pipeline, its
  pipeline partner was not migrated (pipeline membership alone does not supply an EB
  source), the two apps do not share the repository, or the app is itself at the
  staging/development stage. Emit the fallback
  variant: `version_label` is `required: true`, the two `{{IF promote_pair}}` steps are
  omitted, and promote is an approval-gated redeploy of the chosen version label to the
  app's own environments. Pushes to `main` still deploy to those environments through
  `deploy-eb.yml`. Say both things in the generated file's comment and in
  `MIGRATION_GUIDE.md`.

```yaml
name: Promote to production
on:
  workflow_dispatch:
    inputs:
      version_label:
        # {{IF promote_pair}} required: false, default "" — empty takes the version
        # running on staging. {{ELSE}} required: true — there is no generated staging
        # source, so the label is always explicit. {{ENDIF}}
        description: "Application version label to promote (empty: the version running on staging)"
        required: false
        default: ""
permissions:
  id-token: write
  contents: read
env:
  AWS_REGION: <target_region>
  STAGING_APP: <staging app's generated EB application name>
  STAGING_ENVIRONMENT: <one generated EB environment of the staging app, web if present>
  PRODUCTION_APP: <this app's generated EB application name>
  PRODUCTION_ENVIRONMENTS: "<space-separated generated EB environment names for this app>"
jobs:
  promote:
    runs-on: ubuntu-latest
    # Approval gate: create a GitHub environment named `production` with required
    # reviewers (Settings -> Environments). The job waits here until someone approves.
    environment: production
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}
      # {{IF promote_pair}}
      - name: Read the version running on staging
        id: staging
        if: inputs.version_label == ''
        run: |
          STAGING_LABEL="$(aws elasticbeanstalk describe-environments --environment-names "${STAGING_ENVIRONMENT}" --query 'Environments[0].VersionLabel' --output text)"
          echo "label=${STAGING_LABEL}" >> "$GITHUB_OUTPUT"
      # {{ENDIF}}
      - name: Check the version label
        # The dispatch input is bound as data through `env`, never interpolated into
        # the script, so a label such as release-$BUILD is kept as typed.
        env:
          REQUESTED_LABEL: ${{ inputs.version_label }}
          # {{IF promote_pair}}
          STAGING_LABEL: ${{ steps.staging.outputs.label }}
          # {{ENDIF}}
        run: |
          LABEL="${REQUESTED_LABEL:-${STAGING_LABEL}}"
          if [ "${LABEL}" = "None" ] || ! [[ "${LABEL}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$ ]]; then
            echo "::error::No promotable version label: pass version_label (1-100 characters: letters, digits, . _ -)."
            exit 1
          fi
          echo "Promoting ${LABEL} to ${PRODUCTION_APP}"
          echo "LABEL=${LABEL}" >> "$GITHUB_ENV"
      # {{IF promote_pair}}
      - name: Check whether production already has this version
        id: production_version
        run: |
          EXISTING="$(aws elasticbeanstalk describe-application-versions --application-name "${PRODUCTION_APP}" --version-labels "${LABEL}" --query 'ApplicationVersions[].VersionLabel' --output text)"
          echo "existing=${EXISTING}" >> "$GITHUB_OUTPUT"
      - name: Register the staging version in the production application
        # Same S3 source bundle; skipped on rollback and re-runs, when the version
        # already exists in the production application.
        if: steps.production_version.outputs.existing == ''
        env:
          PROMOTED_BY: ${{ github.actor }}
        run: |
          BUNDLE="$(aws elasticbeanstalk describe-application-versions --application-name "${STAGING_APP}" --version-labels "${LABEL}" --query 'ApplicationVersions[0].SourceBundle' --output json)"
          aws elasticbeanstalk create-application-version --application-name "${PRODUCTION_APP}" --version-label "${LABEL}" --source-bundle "${BUNDLE}" --description "Promoted from ${STAGING_APP} by ${PROMOTED_BY}"
      # {{ENDIF}}
      - name: Update production environments
        run: |
          for ENVIRONMENT in ${PRODUCTION_ENVIRONMENTS}; do
            aws elasticbeanstalk update-environment --environment-name "${ENVIRONMENT}" --version-label "${LABEL}"
          done
          echo "Rollback: re-run this workflow with the previous version label."
```

**promote.yml rules:**

- Resolve the `{{IF promote_pair}}` blocks, the `version_label` `required`/`default`
  pair and the `STAGING_LABEL` binding at emit time; in the fallback variant drop the
  `STAGING_APP` and `STAGING_ENVIRONMENT` entries as well. Emitted YAML contains no
  `{{...}}` markers.
- The generated-artifact checker (`validate-migration-artifacts.py
  --require-eb-workflow`, run by Finish Generate) verifies every workflow under
  `.github/workflows/`. Keep the emitted shell in the shapes above: one direct command
  per line, plain `${VAR}` interpolation, a `NAME="$(aws elasticbeanstalk describe-...)"`
  lookup per assignment, `echo "name=${VAR}" >> "$GITHUB_OUTPUT"`/`"$GITHUB_ENV"` to
  publish, and GitHub `if:` expressions instead of shell conditionals in any step that
  calls `aws elasticbeanstalk`. The label check is the only step with shell control flow
  and it does not call Elastic Beanstalk.
- Dispatch inputs and other GitHub expressions enter scripts only through step `env:`
  bindings (`REQUESTED_LABEL`, `PROMOTED_BY`), never as `${{ ... }}` inside `run:`.
  The label check rejects empty, `None` and any label outside
  `^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$` before writing `GITHUB_ENV`.
- Same OIDC role as `deploy-eb.yml`; it additionally needs
  `elasticbeanstalk:DescribeEnvironments` and `elasticbeanstalk:DescribeApplicationVersions`
  (both read-only). In a promote pair the source bundle stays in the staging
  application's S3 location and the production application version points at it; this
  works when both applications share the account's EB storage bucket, which is the
  default.
- The default source-bundle `promote.yml` above is for Dockerfile apps: every environment
  of the app receives the same version label, so one label identifies the release. A
  buildpack (CNB) app does not work that way. Its `deploy-eb.yml` registers one version
  label per process type, `<base>-<process_type>`, and each bundle's `Dockerrun.aws.json`
  has `Entrypoint: /cnb/process/<process_type>`. Reading one label from a staging
  environment and applying it to every production environment would start the `web`
  process in the worker and clock environments (or the reverse). A CNB app therefore uses
  the **CNB promote variant** below, which promotes the shared `<base>` and gives each
  production environment its own `<base>-<process_type>` label. The bundles point at an
  immutable image reference, so production runs the image that was built, with no rebuild.
- Fargate services are not promoted by this file; the guide's Phase 3 gives the CLI
  equivalent (read the `imageDigest` of a running staging task with
  `aws ecs describe-tasks`, register a production task definition pinned to that digest,
  update the service; the registry tag is never resolved). A generated
  workflow for Fargate is not emitted yet.
- `"codepipeline"` and `"manual"` deploy methods do not emit this file. The generated
  `pipeline.tf` has `Source` and `Deploy` stages only; a CodePipeline promotion approval
  action is not generated yet, so document the CLI promote path in `MIGRATION_GUIDE.md`
  for those methods.

#### CNB promote variant (`containerization_method == "cnb_heroku_builder"`)

Use this instead of the file above for a buildpack app, whether or not a promote pair
resolves. It never reads a label from a staging environment automatically: a staging
environment carries one `<base>-<process_type>` label and the base cannot be recovered
from it with the plain-interpolation shell the artifact checker accepts. The release is
named explicitly by its **base label** (the `VERSION_BASE` that `deploy-eb.yml` builds as
`${GITHUB_SHA}-${GITHUB_RUN_NUMBER}-${GITHUB_RUN_ATTEMPT}`). Promote then updates every
production environment with its own `<base>-<process_type>` label. Each of those versions
must already exist in `PRODUCTION_APP`: a deploy to the app registers them, and the staging
registration step of the default file is not part of this variant.

```yaml
name: Promote to production
on:
  workflow_dispatch:
    inputs:
      version_label:
        description: "Release to promote: the base label deploy-eb.yml registered, without the per-process suffix"
        required: true
permissions:
  id-token: write
  contents: read
env:
  AWS_REGION: <target_region>
  PRODUCTION_APP: <this app's generated EB application name>
  # Every process type with a generated EB environment, from aws-design.json (never release).
  # Each environment is named PRODUCTION_APP-PROCESS and runs the version named BASE-PROCESS.
  EB_PROCESS_TYPES: "web worker"
jobs:
  promote:
    runs-on: ubuntu-latest
    # Approval gate: create a GitHub environment named `production` with required
    # reviewers (Settings -> Environments). The job waits here until someone approves.
    environment: production
    steps:
      - uses: aws-actions/configure-aws-credentials@v4
        with:
          role-to-assume: ${{ secrets.AWS_ROLE_ARN }}
          aws-region: ${{ env.AWS_REGION }}
      - name: Check the release label
        env:
          REQUESTED_LABEL: ${{ inputs.version_label }}
        run: |
          LABEL="${REQUESTED_LABEL}"
          if ! [[ "${LABEL}" =~ ^[A-Za-z0-9][A-Za-z0-9._-]{0,79}$ ]]; then
            echo "::error::Pass the release base label (1-80 characters: letters, digits, . _ -)."
            exit 1
          fi
          echo "Promoting ${LABEL} to ${PRODUCTION_APP}"
          echo "LABEL=${LABEL}" >> "$GITHUB_ENV"
      - name: Update production environments
        run: |
          for PROCESS in ${EB_PROCESS_TYPES}; do
            aws elasticbeanstalk update-environment --environment-name "${PRODUCTION_APP}-${PROCESS}" --version-label "${LABEL}-${PROCESS}"
          done
          echo "Rollback: re-run this workflow with the previous base label."
```

**CNB promote rules:**

- `EB_PROCESS_TYPES` MUST list every process type with a generated EB environment for the
  app, the same list `deploy-eb.yml` uses, so no environment keeps the old release.
- The label is capped at 80 characters because Elastic Beanstalk limits a version label to
  100 and `-<process_type>` is appended.
- `{{IF promote_pair}}` is false for these apps even where a pair would resolve: say in
  the generated file's comment and in `MIGRATION_GUIDE.md` that promote takes the base
  label from the deploy run and does not read staging. Automatic pairing needs a per-process
  reader of the staging labels, which this variant does not have.
- The environment name `${PRODUCTION_APP}-${PROCESS}` is the name `beanstalk.tf` creates
  (`"${var.project_name}<eb_app_suffix>-<process_type>"` in an application named `"${var.project_name}<eb_app_suffix>"`, § EB name resolution).

### `pipeline.tf` — CodePipeline GitHub Source to EB Deploy (Optional)

Emit this file only when `eb_deploy_method.value` is `"codepipeline"` and every EB app's
`app_containerization_method` is `"dockerfile"`. The pipeline deploys `source_output`
unchanged, so it cannot serve a CNB app (no Dockerfile, no `Dockerrun.aws.json` in the
source tree); § "Containerization method per app" halts on that combination.

```hcl
resource "aws_codepipeline" "<app_name>_deploy" {
  name     = "${var.project_name}<eb_app_suffix>-deploy"
  role_arn = aws_iam_role.codepipeline_<app_name>.arn

  artifact_store {
    location = aws_s3_bucket.pipeline_artifacts_<app_name>.bucket
    type     = "S3"
  }

  stage {
    name = "Source"
    action {
      name             = "Source"
      category         = "Source"
      owner            = "AWS"
      provider         = "CodeStarSourceConnection"
      version          = "1"
      output_artifacts = ["source_output"]

      configuration = {
        ConnectionArn    = var.github_connection_arn
        FullRepositoryId = var.github_repo
        BranchName       = var.github_branch
      }
    }
  }

  stage {
    name = "Deploy"

    # Emit one action per generated EB environment for this app (web, worker, clock, custom).
    action {
      name            = "Deploy_<process_type>"
      category        = "Deploy"
      owner           = "AWS"
      provider        = "ElasticBeanstalk"
      input_artifacts = ["source_output"]
      version         = "1"
      run_order       = 1

      configuration = {
        ApplicationName = aws_elastic_beanstalk_application.<app_name>.name
        EnvironmentName = aws_elastic_beanstalk_environment.<app_name>_<process_type>.name
      }
    }
  }
}

resource "aws_s3_bucket" "pipeline_artifacts_<app_name>" {
  bucket_prefix = "${var.project_name}-artifacts-"
  force_destroy = true
}

resource "aws_s3_bucket_versioning" "pipeline_artifacts_<app_name>" {
  bucket = aws_s3_bucket.pipeline_artifacts_<app_name>.id
  versioning_configuration {
    status = "Enabled"
  }
}

resource "aws_iam_role" "codepipeline_<app_name>" {
  name = "${var.project_name}<eb_app_suffix>-codepipeline"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = { Service = "codepipeline.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "codepipeline_policy_<app_name>" {
  name = "${var.project_name}<eb_app_suffix>-codepipeline-policy"
  role = aws_iam_role.codepipeline_<app_name>.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect = "Allow"
        Action = [
          "codestar-connections:UseConnection",
          "codeconnections:UseConnection"
        ]
        Resource = var.github_connection_arn
      },
      {
        Effect = "Allow"
        Action = [
          "s3:GetObject",
          "s3:GetObjectVersion",
          "s3:PutObject",
          "s3:ListBucket",
          "s3:GetBucketVersioning"
        ]
        Resource = [
          aws_s3_bucket.pipeline_artifacts_<app_name>.arn,
          "${aws_s3_bucket.pipeline_artifacts_<app_name>.arn}/*"
        ]
      },
      {
        Effect = "Allow"
        Action = [
          "elasticbeanstalk:CreateApplicationVersion",
          "elasticbeanstalk:DescribeApplications",
          "elasticbeanstalk:DescribeApplicationVersions",
          "elasticbeanstalk:DescribeEnvironments",
          "elasticbeanstalk:UpdateEnvironment"
        ]
        Resource = [
          "arn:aws:elasticbeanstalk:${var.aws_region}:${data.aws_caller_identity.current.account_id}:application/${aws_elastic_beanstalk_application.<app_name>.name}",
          "arn:aws:elasticbeanstalk:${var.aws_region}:${data.aws_caller_identity.current.account_id}:applicationversion/${aws_elastic_beanstalk_application.<app_name>.name}/*",
          "arn:aws:elasticbeanstalk:${var.aws_region}:${data.aws_caller_identity.current.account_id}:environment/${aws_elastic_beanstalk_application.<app_name>.name}/*"
        ]
      },
      {
        # AWS does not support resource-level permissions for this action.
        Effect   = "Allow"
        Action   = "elasticbeanstalk:CreateStorageLocation"
        Resource = "*"
      }
    ]
  })
}
```

**CodePipeline rules:**

- CodePipeline is an explicit override, not the EB default.
- Emit one Deploy action per generated EB environment for the app; do not update only the web environment.
- The CodeConnections GitHub connection still requires one-time authorization in the AWS console.

---
