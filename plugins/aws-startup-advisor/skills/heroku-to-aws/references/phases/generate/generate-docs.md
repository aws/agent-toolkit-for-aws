---
_fragment: docs
_of_phase: generate
_contributes:
  - MIGRATION_GUIDE.md
  - README.md
---

# Generate Phase: Documentation and Script Generation

> Self-contained sub-file for generating migration documentation and database migration scripts.
> Produces `MIGRATION_GUIDE.md`, `README.md`, and database migration scripts in `$MIGRATION_DIR`.
> Only generates procedures for data stores actually present in the design — omits absent types entirely.

**Execute ALL steps in order. Do not skip or optimize.**

---

## Step 0: Detect Data Store Presence

Scan `aws-design.json`.services[] to determine which compute and data store types exist in the design:

| Check                 | Condition                                                                                    | Flag                       |
| --------------------- | -------------------------------------------------------------------------------------------- | -------------------------- |
| Beanstalk present     | Any service with `aws_service == "Elastic Beanstalk"`                                        | `has_beanstalk = true`     |
| Beanstalk web present | Any service with `aws_service == "Elastic Beanstalk"` and `aws_config.process_type == "web"` | `has_beanstalk_web = true` |
| Fargate present       | Any service with `aws_service == "Fargate"` or `aws_service == "ALB"`                        | `has_fargate = true`       |
| Fargate web present   | Any service with `aws_service == "ALB"`, or `aws_service == "Fargate"` and `aws_config.process_type == "web"` (workers alone never count) | `has_fargate_web = true` |
| Standard ALB present  | Any service with `aws_service == "ALB"` (a standard-mode Fargate web formation; a Fargate entry with no `ecs_mode` key is standard and always has one) | `has_alb = true`           |
| Express web present   | Any service with `aws_service == "Fargate"`, `aws_config.process_type == "web"`, and `aws_config.ecs_mode == "express"` (never a CNB app: Design records `standard` with `ecs_mode_reason: "cnb_image"` for those) | `has_express = true`       |
| Blue/green web present | Any service with `aws_service == "Fargate"`, `aws_config.process_type == "web"`, `aws_config.ecs_mode == "standard"`, and `preferences.design_constraints.release_strategy == "blue_green"` | `has_blue_green = true`    |
| EKS present           | Any service with `aws_service == "EKS"` (`design-eks.md` "All-or-Nothing Rule": then no EB or Fargate web service exists) | `has_eks = true`           |
| Postgres present      | Any service with `aws_service` containing `"RDS PostgreSQL"` or `"Aurora PostgreSQL"`        | `has_postgres = true`      |
| Redis present         | Any service with `aws_service` of `"ElastiCache Valkey"` (default) or `"ElastiCache Redis"` — not `ElastiCache Memcached` | `has_redis = true`         |
| Kafka present         | Any service with `aws_service == "Amazon MSK"`                                               | `has_kafka = true`         |
| Private Space present | Any inventory resource with `resource_type == "space"` (`heroku-resource-inventory.json`); `vpc_design.mode` alone is not enough, a `new_vpc` design can still come from an unpeered space | `has_private_space = true` |

Also extract:

- `deferred_addons[]` — entries from `aws-design.json`.deferred[]
- `all_services[]` — full list of designed services for README generation
- `target_region` — from `preferences.json`.global.target_region (default: `us-east-1`)
- `heroku_apps[]` — list of unique app names from design services
- `space_name` — `config.space_name` of the first `resource_type == "space"` inventory resource (only meaningful when `has_private_space`; with several spaces, render the Private Space checklist once per space)
- `express_app_names` — comma-separated `heroku_app` of every service that satisfies the Express-web-present row (only meaningful when `has_express`)
- `beanstalk_web_apps[]` — unique app names from Elastic Beanstalk web services, plus each name sanitized by replacing `-` with `_`
- `eb_processes[]` — per app, one entry per Elastic Beanstalk service in `aws-design.json`.services[]: `{ heroku_app, process_type, environment_name }` where `environment_name` is the generated environment name from `generate-terraform.md` § EB name resolution: `${project_name}-<process_type>` with one EB app, `${project_name}-<eb_app_slug>-<process_type>` with two or more (the same names `EB_ENVIRONMENT_NAMES` lists). `app_has_eb_web` is true when that app's `web` formation is among them.
- `fargate_processes[]` — per app, one entry per Fargate service in `aws-design.json`.services[]: `{ heroku_app, process_type, service_name, log_group }` where `service_name` is the generated service and task family name `<cluster>-<process_type>`, the container name is `<process_type>`, and `log_group` is `/ecs/<cluster>/<process_type>`. `app_has_fargate_web` is true when that app's `web` formation is among them (an `ALB` service exists). A web app whose `worker` formation was routed to Fargate by the Horizontal Non-Web Capacity Guard (`design-mapping.md`) has `app_has_eb_web = true`, `app_has_fargate_web = false`, and a `fargate_processes[]` entry only for `worker`.
- `postgres_engine` — `"aurora"` when the Postgres service's `aws_service == "Aurora PostgreSQL"`, else `"rds"` (only meaningful when `has_postgres`)
- `migration_approach` — from `preferences.json`.global.migration_approach (`"full_cutover"` or `"interim_cutover_data_first"`)
- `migration_method` — from `preferences.json`.data.migration_method (`"pg_dump_restore"`, `"dms"`, `"bucardo"`, `"wal_g"`)
- `containerization_status` — from `preferences.json`.operational.containerization_status (`"containerized"`, `"buildpack_only"`, `"partial"`)
- `containerization_method` — from `preferences.json`.operational.containerization_method; **default `"dockerfile"` when absent** (preferences written before the containerization-method question (Q12f) existed have no field — the same fallback `generate-terraform.md` Step 5.5 applies, so the Dockerfile branches below still render for them). `"cnb_heroku_builder"` or `"dockerfile"`.
- `app_containerization_method` — per app, resolved as in `generate-terraform.md` Step 5.5 § "Containerization method per app": `"dockerfile"` when the app's inventory `stack` is `"container"` **or** its name is in `preferences.json`.operational.dockerfile_apps (the Q12b follow-up: apps that already have a Dockerfile, whatever stack they run on today), or when `containerization_status` is `"containerized"`; otherwise `containerization_method`. `has_cnb_app = true` when any app resolves to `"cnb_heroku_builder"`; `has_dockerfile_app = true` when any app resolves to `"dockerfile"`. Per-app blocks (`{{app_name}}` sections) test `app_containerization_method`; estate-level sections test these two flags.
- `cnb_builder_tag` — per app: `22` for stack `heroku-22`, `24` for `heroku-24`, otherwise `26`
- `target_exit_date` — from `preferences.json`.global.target_exit_date (ISO date or null)
- `dns_strategy` — from `preferences.json`.data.dns_strategy (Clarify Q10 writes it inside the `"data"` block — `clarify-assemble.md`; there is no `global.dns_strategy`). `"route53"` or `"external"`; treat any other or missing value (e.g. a legacy `"manual_cutover"`) as `"external"`.
- `custom_domains[]` — every `resource_type == "domain"` resource's `config.hostname` from `heroku-resource-inventory.json` (deduplicated).
- `dns_hostnames[]` — one entry per `custom_domains[]` hostname, preserving the associations the inventory and design already carry: `{ hostname, heroku_app, app_sanitized, target_kind, output_name }`. `heroku_app` is the domain resource's `heroku_app` (the `{app_name}` segment of `domain:{app_name}:{hostname}`); `app_sanitized` replaces `-` with `_`. `target_kind` is resolved from that app's **web** formation in `aws-design.json`.services[] — not from any worker: `alb:{heroku_app}:web` present → `"alb"` (`output_name: "alb_dns_name_<app_sanitized>"`); else `fargate:{heroku_app}:web` present with `aws_config.ecs_mode == "express"` → `"express"` (`output_name: "<app_sanitized>_web_endpoint"` — the AWS-provided HTTPS endpoint `generate-terraform.md` Step 6 emits for the `aws_ecs_express_gateway_service`; an Express web formation has no `alb:` entry, so without this branch it would be misread as `"none"`); else `eb:{heroku_app}:web` present → `"eb"` (`output_name: "eb_environment_url_<app_sanitized>"` — the per-app output Step 3 of `generate-terraform.md` actually emits; there is no `eb_environment_cname`); else `eks:{heroku_app}:web` present → `"eks"` (`output_name: null` — the endpoint is the Kubernetes Service's `EXTERNAL-IP`, known only after Phase 3); else `"none"` (worker-only app, or its formations were deferred).
- `eligible_hostnames[]` — the `dns_hostnames[]` entries with `target_kind` `"alb"` or `"eb"`: the only hostnames `dns.tf` can route. `has_route53_dns = true` when `dns_strategy == "route53"` AND `eligible_hostnames` is non-empty — the same condition under which `generate-terraform.md` Step 9.5 emits `dns.tf`. An EKS design therefore always has `has_route53_dns = false`, and so does an all-Express design (Design forces `standard` when `dns_strategy == "route53"`, so `"express"` only occurs with external DNS). Entries with `target_kind` `"express"`, `"eks"`, or `"none"` are rendered only in the manual DNS branch (and `generate-terraform.md` Step 9.5 records them in `generation-warnings.json`). Whether a hostname is a zone apex is not known at generation time (it depends on the zone the user supplies), so `dns.tf` decides it at plan time and the guide covers the apex unconditionally inside the Route 53 branch.

---

## Step 1: Generate `MIGRATION_GUIDE.md`

Write the migration guide to `$MIGRATION_DIR/MIGRATION_GUIDE.md` using the template below.

**Critical rules:**

- Include a data migration procedure section ONLY for data store types where the corresponding flag is `true`.
- OMIT the entire section (heading and content) for data store types NOT present in the design.
- Include deferred add-ons as manual migration items if any exist.
- Use connection parameter placeholders (never real credentials).

### Template: MIGRATION_GUIDE.md

````markdown
# Migration Guide: Heroku to AWS

This guide provides step-by-step instructions for migrating your Heroku application(s) to AWS.

## Table of Contents

- [Prerequisites](#prerequisites)
- [Phase 1: Infrastructure Provisioning](#phase-1-infrastructure-provisioning)
- [Phase 2: Data Migration](#phase-2-data-migration)
- [Phase 3: Application Deployment](#phase-3-application-deployment)
- [Phase 4: Verification](#phase-4-verification)
- [Phase 5: Cutover](#phase-5-cutover)
- [Phase 6: Rollback](#phase-6-rollback)
- [Decommission Heroku](#decommission-heroku-resources)
- [Day-to-day commands: Heroku → AWS](#day-to-day-commands-heroku--aws)
  {{IF deferred_addons.length > 0}}
- [Manual Migration Items](#manual-migration-items)
  {{ENDIF}}

---

## Prerequisites

Before beginning the migration, ensure the following are in place:

### Pre-migration: root user security

These controls come from the AWS Startup Security Baseline (docs.aws.amazon.com/prescriptive-guidance/latest/aws-startup-security-baseline/). `baseline.tf` cannot set them; complete them in the console before anyone runs `terraform apply`.

- [ ] Signed in as root once to enable root MFA (ACCT.05) and create the first administrative access
- [ ] Root used only for tasks that require root credentials, such as account recovery; credentials in a password manager; any root access keys deleted (ACCT.02)
- [ ] Day-to-day access planned through IAM Identity Center with group-based permission sets and short-lived credentials (ACCT.03, ACCT.04, ACCT.13); this plan does not create them

### AWS Account Setup

- [ ] AWS account with appropriate IAM permissions for resource creation
- [ ] AWS CLI installed and configured (`aws configure`)
- [ ] Terraform >= 1.5.0 installed
- [ ] Target region selected: `{{target_region}}`

### Heroku Access

- [ ] Heroku CLI installed and authenticated (`heroku auth:whoami`)
- [ ] Access to source application(s): {{heroku_apps_comma_separated}}
      {{IF has_postgres}}
- [ ] Database credentials for Heroku Postgres (retrieve via `heroku pg:credentials:url -a <app>`)
      {{ENDIF}}
      {{IF has_redis}}
- [ ] Redis connection URL from Heroku (retrieve via `heroku redis:credentials -a <app>`)
      {{ENDIF}}
      {{IF has_kafka}}
- [ ] Kafka connection details from Heroku (retrieve via `heroku kafka:info -a <app>`)
      {{ENDIF}}

### Network Requirements

- [ ] VPC and subnet configuration confirmed (see `terraform/` directory)
- [ ] Security group rules reviewed for appropriate access
- [ ] DNS records identified for cutover
      {{IF has_private_space}}
- [ ] Stable outbound IPs replaced: run `heroku spaces:info --space {{space_name}}` for the current "Outbound IPs", hand the new egress IPs to every party that allowlists them, and get confirmation before the DNS cutover. New-VPC designs: the NAT gateway Elastic IP(s) from `terraform output nat_gateway_public_ips`. Peered designs (`vpc_design.mode: existing_vpc`): the existing VPC's NAT or egress IPs, which this pack does not create; keep the Heroku IPs allowlisted until rollback is ruled out
- [ ] Trusted IP Ranges carried over: `heroku spaces:trusted-ips --space {{space_name}}` lists them. A list containing `0.0.0.0/0` (Heroku's default) means unrestricted and produces no restricted ACL; `::/0` on its own is dropped because the AWS load balancers are IPv4-only, so an IPv4 allowlist next to it is still enforced. For a real list, Discover copied it into the design and Generate declared `trusted_ip_ranges_<n>` in `variables.tf` and emitted a restricted WAF web ACL (priority-0 block outside the IPv4/IPv6 IP sets) for every ALB and Elastic Beanstalk web environment in that space; confirm each `trusted_ip_ranges_<n>` in `terraform.tfvars` matches the current Heroku list before `apply`. If the design carried no effective ranges, only the empty `trusted_ip_ranges` variable exists; adding ranges later means re-running Generate, not only editing `terraform.tfvars`
- [ ] Internal Routing apps (`apps[].internal_routing == true`) got an internal load balancer (`scheme: internal`: an internal ALB for Fargate, `ELBScheme = internal` for Elastic Beanstalk; no public listener, no WAF); confirm each one is reachable only from inside the VPC after cutover. VPN connections (`heroku spaces:vpn:connections --space {{space_name}}`) are listed in `aws-design.json` `warnings[]` as `private_space_vpn_not_designed` and are deferred (design-mapping 3D.1); each must have an owner before the Heroku space is deleted
      {{ENDIF}}

### Application Preparation

{{IF has_beanstalk}}

{{IF has_cnb_app}}
- [ ] `pack` CLI installed locally for the first manual build (CI installs it itself); `pack build` of each buildpack app succeeds with the Heroku builder
- [ ] Config vars the buildpacks need at build time are identified (private registry tokens, `RAILS_MASTER_KEY` / `SECRET_KEY_BASE` for asset compilation) and passed to `pack build` by name with `--env NAME`; see Containerization Prerequisites: Cloud Native Buildpacks
- [ ] Publishing builds run on a host that can build `linux/amd64` images (an x86 machine or CI's `ubuntu-latest`); every publishing `pack build` passes `--platform linux/amd64` because the AWS compute for these apps is x86_64
- [ ] `EB_CONTAINER_PORT` in each buildpack app's `deploy-eb.yml` equals that app's `eb_application_port_<app_sanitized>_web` in `terraform.tfvars` (apps with an EB web environment), or is `8080` (worker-only apps, which have no such variable)
{{ENDIF}}
{{IF has_dockerfile_app}}
- [ ] Source bundle contains a Dockerfile at the repository root for Elastic Beanstalk Docker deployment (every app that already ships one, plus every buildpack app when the containerization method is `dockerfile`)
{{ENDIF}}
      {{ENDIF}}
      {{IF has_beanstalk_web}}
- [ ] Application listen port identified for every Beanstalk web app's `eb_application_port_<app_sanitized>_web` input
- [ ] HTTP health check path identified for every Beanstalk web app's `eb_health_check_path_<app_sanitized>_web` input
      {{ENDIF}}
      {{IF has_fargate}}
- [ ] Application Docker image built and pushed to ECR (or container registry) — Dockerfile apps only; a buildpack (CNB) app's image is published in Phase 3, after Phase 1 has created its repository (leave `image_tag_<app_sanitized>` unset until then)
      {{ENDIF}}
- [ ] Environment variables documented and mapped to AWS Secrets Manager / Parameter Store
- [ ] Health check endpoints identified for each web service

{{IF has_cnb_app}}

### Containerization Prerequisites: Cloud Native Buildpacks (no Dockerfile)

Your buildpack apps are built by Heroku buildpacks today. On AWS they run as container
images, built by the **same buildpacks** through the `pack` CLI and the Heroku builder
image. Nothing about the application changes: same `Procfile`, same dependency files, same
build output. Apps that already ship a Dockerfile (Heroku `container` stack) are not
affected: they keep their Dockerfile and their `docker build` path.

**One-time local check (per buildpack app):**

```bash
# Install pack: https://buildpacks.io/docs/for-platform-operators/how-to/integrate-ci/pack/
pack build {{app_name}}:local --builder heroku/builder:{{cnb_builder_tag}}   # 22 / 24 / 26 to match the app's Heroku stack; 26 is Heroku's recommended builder
docker run --rm -e PORT=8080 -p 8080:8080 {{app_name}}:local                      # the default process: `web`
docker run --rm --entrypoint /cnb/process/worker {{app_name}}:local               # any other Procfile process type
```

This local check builds for your machine's architecture (`heroku/builder:24` and `:26`
are published for both amd64 and arm64; `:22` is amd64 only). The AWS compute for these
apps is x86_64, so every build that **publishes** to ECR (Phase 3 and the deploy workflow)
passes `--platform linux/amd64`. Cross-architecture builds are not supported by
Cloud Native Buildpacks: on an ARM machine that cannot run amd64 containers the flagged
build fails — stop and publish from an x86 machine or from CI (`ubuntu-latest` is amd64)
instead of dropping the flag.

**How process types map:** the image's entrypoint is its default process, `web`. Another
Procfile entry (`worker`, `scheduler`, …) is selected by overriding the **entrypoint** with
`/cnb/process/<process_type>`; a bare container _command_ does not select a process, it is
passed as an argument to `web`. Elastic Beanstalk environments get it through
`Dockerrun.aws.json` `Entrypoint`; ECS task definitions through
`entryPoint = ["/cnb/process/<process_type>"]`; Kubernetes Deployments through `command:`.

**Key differences from Heroku:**

- `PORT` is not injected by the platform. Each web app has exactly one listen port: on
  Elastic Beanstalk it is `eb_application_port_<app_sanitized>_web` (set as the EB `PORT`
  property and as `EB_CONTAINER_PORT`/`ContainerPort` in the deploy workflow); on Fargate
  the task definition sets `PORT=8080` and maps 8080. A worker-only Elastic Beanstalk app
  has no such variable; its bundles carry `ContainerPort` `8080` because the EB Docker
  platform requires one, and nothing listens on it.
- The `release` process type is not run automatically before a deploy; the generated
  workflow does not yet include a release step — run it as a one-off task before cutover
  (see Phase 4) until a release job is added to your pipeline.
- **Build-time config vars.** On Heroku the buildpacks see the app's config vars while they
  compile. `pack` sees none unless you pass them with `--env NAME`, so an app whose build reads
  a private registry token (`NPM_TOKEN`, `BUNDLE_GEMS__*`, `PIP_EXTRA_INDEX_URL`) or whose asset
  compilation reads `RAILS_MASTER_KEY` / `SECRET_KEY_BASE` fails to build, or builds a different
  image, until you list them. Check `heroku config -a {{app_name}}` for those names. Pass **names
  only** (`--env NPM_TOKEN`): `pack` then reads the value from the shell environment, so it
  never appears on the command line or in a log. In CI, add each name to `BUILD_ENV_NAMES` in
  `deploy-eb.yml` and source it from a GitHub secret in the build step's `env:`. Whatever a
  buildpack bakes into the image is readable from the image, so pass only values the running app
  may hold.
- Custom buildpack URLs (`heroku buildpacks:add https://…`) are not known to the Heroku
  builder. For those apps pass `--buildpack <url>` to `pack build`, or fall back to a
  Dockerfile for that app only.
- Images are immutable and tagged by commit; rollbacks redeploy an earlier tag instead of
  `heroku rollback`.

{{ENDIF}}
{{IF containerization_method == "dockerfile" AND (containerization_status == "buildpack_only" OR containerization_status == "partial")}}
<!-- containerization_method is "dockerfile" here also when preferences.json has no such field (legacy preferences) -->

### Containerization Prerequisites

Your application currently uses Heroku buildpacks and does not have a Dockerfile. You'll need to create one for AWS compute deployment.

**Common Procfile → Dockerfile patterns:**

- **Node.js** (heroku/nodejs buildpack): `FROM node:20-alpine`, `COPY package*.json ./`, `RUN npm ci --omit=dev`, `COPY . .`, `CMD ["node", "server.js"]`
- **Python** (heroku/python buildpack): `FROM python:3.12-slim`, `COPY requirements.txt .`, `RUN pip install --no-cache-dir -r requirements.txt`, `COPY . .`, `CMD ["gunicorn", "app:app", "--bind", "0.0.0.0:$PORT"]`
- **Ruby** (heroku/ruby buildpack): `FROM ruby:3.3-slim`, `COPY Gemfile* ./`, `RUN bundle install --without development test`, `COPY . .`, `CMD ["bundle", "exec", "puma", "-C", "config/puma.rb"]`
- **Go** (heroku/go buildpack): `FROM golang:1.22 AS build`, `COPY . .`, `RUN go build -o app .`, `FROM alpine`, `COPY --from=build /app .`, `CMD ["./app"]`
- **Java** (heroku/java buildpack): `FROM eclipse-temurin:21-jre`, `COPY target/*.jar app.jar`, `CMD ["java", "-jar", "app.jar"]`

**Key differences from Heroku:**

- Heroku injects `PORT` automatically; set it explicitly in your task definition or Dockerfile `ENV`
- Heroku buildpacks handle dependencies; Docker requires explicit `COPY` + install steps
- Heroku's slug size limit (500 MB) does not apply — but keep images small for faster deploys

For detailed guidance, see your Procfile process types and match each to a Dockerfile `CMD`.
{{ENDIF}}

{{IF migration_approach == "interim_cutover_data_first"}}

### ⚠️ Platform Risk Advisory

> **Heroku is in sustaining engineering mode.** Salesforce has moved Heroku to stability-and-support-only — no new feature investment, enterprise contracts no longer sold to new customers.
>
> Your selected migration approach (database first, app stays on Heroku temporarily) is a **bounded interim phase**. Target exit date: **{{target_exit_date}}**.
>
> Hybrid operation should be limited to weeks, not quarters. Plan your compute migration promptly after data migration completes.
> {{ENDIF}}

---

## Phase 1: Infrastructure Provisioning

Apply the generated Terraform configurations to create AWS resources:

The `terraform/` directory includes `baseline.tf`, an account-wide security
baseline (account alternate contacts, IAM password policy, S3 account public
access block, EBS default encryption, IAM Access Analyzer, IMDSv2 account
default, CloudTrail with its log bucket, a monthly AWS Budget with alerts, and
GuardDuty — plus AWS Config and Security Hub when compliance frameworks were
declared).

**Security baseline contacts.** Before `terraform plan` can succeed, set the
three baseline contact variables in `terraform/terraform.tfvars` to real
inboxes:

```hcl
operations_email = "ops@yourcompany.com"
billing_email    = "billing@yourcompany.com"   # also receives budget alerts
security_email   = "security@yourcompany.com"
```

The alternate-contact phone numbers ship as placeholders — update them in
`baseline.tf` (or post-apply) with real numbers.

To skip the security baseline entirely, do BOTH of the following before
`terraform plan` (the contact variables have no defaults, so deleting only the
file still leaves plan failing on three unused required variables):

1. Delete `terraform/baseline.tf`.
2. Remove (or comment out) the `operations_email`, `billing_email`, and
   `security_email` variable blocks in `terraform/variables.tf`, and their
   entries in `terraform.tfvars` / `terraform.tfvars.example`.

To skip only the compliance-conditional section (Config + Security Hub),
delete the block between `########## Compliance-Conditional ##########` and
`########## End Compliance-Conditional ##########` in `baseline.tf`. If your
AWS account already has a CloudTrail trail, a Config recorder, or Security Hub
enabled, review the collision-warning comments in `baseline.tf` before apply.

{{IF has_beanstalk_web}}

Each Elastic Beanstalk web configuration is not ready to plan until you provide
that app's two runtime settings. Add one pair per Beanstalk web app to
`terraform/terraform.tfvars`, replacing `<app_sanitized>` with the app name after
replacing `-` with `_`:

```hcl
eb_application_port_<app_sanitized>_web  = "<the port this application's web process listens on>"
eb_health_check_path_<app_sanitized>_web = "<the HTTP path that returns a successful health response>"
```

These variables have no defaults. If any required assignment is absent,
`terraform plan -input=false` stops with Terraform's "No value for required variable"
diagnostic naming the missing customer input. Do not continue to apply until both
values are set for every Beanstalk web app. Worker-only Beanstalk apps do not need
these web runtime inputs.

{{ENDIF}}

{{IF has_cnb_app AND has_fargate}}

**First deployment of buildpack (CNB) apps on Fargate.** `terraform/ecr.tf` creates the
repository each buildpack app publishes to, so no image can exist before this first apply.
Do **not** set `image_tag_<app_sanitized>` yet (it defaults to `""`): with the tag unset
the apply creates the repository and the ECS service with `desired_count = 0`, and the task
definition points at the never-pulled placeholder tag `bootstrap`. The order is:

1. Phase 1 (this step): `terraform apply` with `image_tag_<app_sanitized>` unset → repository and
   zero-task service exist.
2. Phase 3 § "Build and Push Container Image": `pack build … --platform linux/amd64 --publish`
   into that repository, tagged with the commit SHA.
3. Phase 3: set `image_tag_<app_sanitized> = "<that SHA>"` in `terraform.tfvars` and
   `terraform apply` again → the service scales to its designed count.

Never set the tag before the image exists; `terraform plan -input=false` accepts both
the empty default and a published tag, and rejects anything that is not a valid ECR tag.

{{ENDIF}}

{{IF has_route53_dns}}

### DNS preparation (Route 53) — before the first apply

`terraform/dns.tf` does two things in the Phase 1 apply that only work if Route 53 is already **authoritative** for every zone in `hosted_zone_ids`: it writes ACM validation records and then waits for them to resolve from the public internet (the apply blocks until they do), and it creates a weighted record pair per hostname — which Route 53 refuses to create next to an existing simple record of the same name and type. Finish this subsection for every hostname below before running `terraform apply`, and do not switch any traffic yet: every record you create here still points at Heroku.

| hostname | Heroku app | AWS endpoint after Phase 1 | `terraform output` |
| --- | --- | --- | --- |

<!-- markdownlint-disable MD055 MD056 -->

{{FOR host IN eligible_hostnames}}
| `{{host.hostname}}` | `{{host.heroku_app}}` | {{IF host.target_kind == "alb"}}ALB DNS name{{ELSE}}Elastic Beanstalk environment CNAME{{ENDIF}} | `{{host.output_name}}` |
{{ENDFOR}}

<!-- markdownlint-enable MD055 MD056 -->

**1. Find out who is authoritative for each zone.** For the zone of each hostname (`example.com` for `www.example.com`):

```bash
dig +short NS example.com                                  # what the internet believes
aws route53 get-hosted-zone --id <ZONE_ID> \
  --query DelegationSet.NameServers --output text             # what Route 53 would answer with
```

If the two sets match, Route 53 is authoritative — continue with step 2. If they do not match, the zone is served by another provider: do step 3 first. This check uses `dig` and the Route 53 API only. Do not run Terraform yet.

**Initialize and fill required inputs before any `terraform import`.** `terraform import` refuses to run in a directory that has not been initialized, and a required variable with no default stops it too. Do this before step 2 and before step 3, and do not apply yet. Run every block in this section from the migration directory. Each Terraform command is a subshell, so the shell is still in the migration directory when the next block runs.

```bash
( cd terraform && terraform init )
```

Fill every required assignment in `terraform/terraform.tfvars` (the contact emails, each Elastic Beanstalk web port and health path when those variables exist, and — once step 2 or 3 has produced them — `hosted_zone_ids`, `heroku_dns_targets`, and `heroku_apex_ips` for apex names). Leave `cutover_weight` at 0.

**2. Route 53 is authoritative — convert any existing record for the hostname.** `aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> --query "ResourceRecordSets[?Name=='www.example.com.']"`:

- No record → nothing to do; `dns.tf` creates both weighted members.
- A simple CNAME to the Heroku DNS target → convert it to the weighted `heroku` member in **one atomic change** (delete + create in the same ChangeBatch, so the hostname never goes unanswered), then import it so Terraform manages it instead of trying to create a duplicate:

  ```bash
  cat > convert-www.json <<'EOF'
  { "Changes": [
    { "Action": "DELETE", "ResourceRecordSet": { "Name": "www.example.com", "Type": "CNAME", "TTL": 300,
        "ResourceRecords": [ { "Value": "whispering-willow-1234.herokudns.com" } ] } },
    { "Action": "CREATE", "ResourceRecordSet": { "Name": "www.example.com", "Type": "CNAME", "TTL": 60,
        "SetIdentifier": "heroku", "Weight": 100,
        "ResourceRecords": [ { "Value": "whispering-willow-1234.herokudns.com" } ] } }
  ] }
  EOF
  aws route53 change-resource-record-sets --hosted-zone-id <ZONE_ID> --change-batch file://convert-www.json
  ( cd terraform && terraform import 'aws_route53_record.heroku["www.example.com"]' <ZONE_ID>_www.example.com_CNAME_heroku )
  ```

  Use the record's current TTL and value in the `DELETE` half (they must match exactly). For an apex hostname the existing record is an `A` record: convert it the same way with `"Type": "A"` and the current IP list, and import as `aws_route53_record.apex_heroku["example.com"]` with id `<ZONE_ID>_example.com_A_heroku`.
- Anything else (an ALIAS to another AWS resource, a record pointing somewhere other than Heroku) → stop and decide what that record is for before continuing; `dns.tf` will not overwrite it.

**3. Another provider is authoritative — adopt the zone into Route 53 first.** Certificate validation and the weighted canaries cannot work until Route 53 answers for the zone, so the move happens **before** Phase 1, not after cutover:

1. Create the hosted zone (`aws route53 create-hosted-zone --name example.com --caller-reference $(date +%s)`) and put its id in `hosted_zone_ids` for every hostname under it.
2. Replicate every record from the current provider into the zone (MX, TXT/SPF/DKIM, other CNAMEs — everything), **except** the custom hostnames from the table above: create those directly in weighted `heroku` form (the `CREATE` half of the ChangeBatch in step 2) and import them. Lower the TTL of the hostnames to 60 at the old provider while you do this.
3. Verify the new zone answers correctly before delegating: `dig @<one of the Route 53 name servers> www.example.com` and the same for MX/TXT.
4. Switch the NS records at your registrar to the four Route 53 name servers. Wait for the old NS TTL (often 24–48 hours), then confirm `dig +short NS example.com` returns only Route 53 servers.
5. Only now continue to the `terraform plan` / `terraform apply` block below. Init and the required inputs are already done; do not import before that init.

If you cannot move the zone before cutover, do not run `dns.tf` against a non-authoritative zone: re-run Clarify with `dns_strategy: external` and use the manual cutover path instead.

**4. Apex hostnames (a hostname that equals its zone name, e.g. `example.com`).** Route 53 cannot CNAME or ALIAS an apex to Heroku, so `dns.tf` keeps the apex on Heroku with a weighted `A` record holding the addresses Heroku's DNS target resolves to right now, paired with a weighted ALIAS to AWS. Both members exist at every weight, so the apex moves with `cutover_weight` like every other hostname and always has an authoritative answer. Fill `heroku_apex_ips` in `terraform.tfvars`:

```bash
dig +short A <heroku DNS target of the apex>     # e.g. 2 addresses — paste them into heroku_apex_ips["example.com"]
```

Heroku publishes no stable inbound IP addresses, so pinned addresses are a **bounded stopgap**, not a steady state: re-run the `dig` and update `heroku_apex_ips` immediately before every weight change in Phase 5 and before any rollback in Phase 6, keep the cutover window short, and prefer `www.` as the canonical hostname (with the apex redirecting to it) for the duration.

{{ENDIF}}

```bash
( cd terraform && terraform init && terraform plan -out=tfplan && terraform apply tfplan )
```
````

Verify all resources are created successfully:

```bash
( cd terraform && terraform output )
```

Record the output values — they are needed for data migration and application deployment.

---

## Phase 2: Data Migration

{{IF has_postgres}}

### PostgreSQL Migration (Heroku Postgres → RDS/Aurora)

**Strategy:** Use `pg_dump` / `pg_restore` for a full database migration with minimal downtime.

#### Pre-Migration Steps

1. Enable maintenance mode on Heroku to prevent writes during migration:

   ```bash
   heroku maintenance:on -a {{app_name}}
   ```

2. Verify source database size and estimate transfer time:

   ```bash
   heroku pg:info -a {{app_name}}
   ```

#### Execute Migration

Run the database migration script:

```bash
./scripts/migrate-postgres.sh
```

Or execute manually. First read both passwords into shell variables, one block at a time — `read -s`
takes the terminal, so a block pasted with commands after it stops at the prompt in a shell without
bracketed paste (bash before 5.1, including macOS `/bin/bash`). Passwords are never typed into a
command (shell history) or filled into this file. Source: `heroku pg:credentials:url -a {{app_name}}`;
target: `db_password` in terraform/terraform.tfvars (with RDS Proxy, also the `password` field of
`{{DB_CREDENTIALS_SECRET}}`). The variables last for this shell session; `unset` them when done.

```bash
printf 'Heroku Postgres password: '; read -rs SOURCE_DB_PASSWORD; echo
```

```bash
printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
```

Then run the export and import:

```bash
# Export from Heroku Postgres
PGPASSWORD="$SOURCE_DB_PASSWORD" pg_dump \
  -h {{SOURCE_DB_HOST}} \
  -p {{SOURCE_DB_PORT}} \
  -U {{SOURCE_DB_USER}} \
  -d {{SOURCE_DB_NAME}} \
  -Fc \
  --no-owner \
  --no-acl \
  --verbose \
  > heroku_backup.dump

# Import to AWS RDS/Aurora
PGPASSWORD="$TARGET_DB_PASSWORD" pg_restore \
  -h {{TARGET_DB_HOST}} \
  -p {{TARGET_DB_PORT}} \
  -U {{TARGET_DB_USER}} \
  -d {{TARGET_DB_NAME}} \
  --no-owner \
  --no-acl \
  --verbose \
  heroku_backup.dump
```

#### Post-Migration Verification

```bash
# Read-only: compares per-table row counts on both sides and exits non-zero on any difference.
# Runs only psql — never pg_dump or pg_restore — so it is safe at any point, including after cutover.
./scripts/migrate-postgres.sh --verify
```

Or compare by hand. Read the password first (its own block, for the paste reason above), then query:

```bash
printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
```

```bash
# Connect to target and verify row counts
PGPASSWORD="$TARGET_DB_PASSWORD" psql \
  -h {{TARGET_DB_HOST}} \
  -p {{TARGET_DB_PORT}} \
  -U {{TARGET_DB_USER}} \
  -d {{TARGET_DB_NAME}} \
  -c "SELECT schemaname, relname, n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC;"
```

Compare row counts between source and target to confirm data integrity. `n_live_tup` is a planner estimate: when the script lists a differing table, confirm with `SELECT count(*)` on that table on both sides. The comparison is only meaningful while no writer is active on either database (before the database handoff, or after quiescing writers for a failback).

{{IF migration_approach == "interim_cutover_data_first"}}

#### Interim Database Exposure (TLS Prerequisite, Then a Scoped Allowlist)

During the interim period your Heroku app connects to the AWS database. Work through the steps below **in the order given** — Step 1 is a prerequisite gate that must pass before any network path is opened in Step 2. The database stays private by default; Step 2 is about picking the narrowest path that works for your Heroku runtime.

> **⚠️ Never open port 5432 to `0.0.0.0/0`.** TLS protects the traffic, not the listener — a world-reachable database port is still exposed to internet-wide port scanning, credential stuffing, and protocol-level exploitation, and Heroku's "dynamic dyno IPs" are not a reason to accept it. Every path below ends in a **bounded, enumerated allowlist**.

##### Step 1 (prerequisite) — Enforce TLS and prove it is in effect

Complete every part of Step 1 and pass its verification gate before touching Step 2.

1. **Require TLS on the database.** The generated Terraform already sets `rds.force_ssl = 1` for this database, so `terraform apply` puts it in place — there is no console step and no way to skip it. Where the parameter lives, and whether it needs a reboot, depends on the engine:

   - **RDS for PostgreSQL** — set in the instance-level `aws_db_parameter_group`. The parameter is **static**, so reboot the instance once so it takes effect:

     ```bash
     aws rds reboot-db-instance --db-instance-identifier <db_identifier>
     ```

   - **Aurora PostgreSQL** — set in the cluster-level `aws_rds_cluster_parameter_group` (a cluster parameter, so an instance-level group cannot carry it). The parameter is **dynamic** here, so no reboot is needed and `reboot-db-instance` does not apply to a cluster. `terraform apply` is sufficient.

   > Defaults differ by engine, which is why the generated Terraform always sets this explicitly rather than relying on them. **RDS for PostgreSQL:** `rds.force_ssl` defaults to `1` (on) on major version 15 and later; on 14 and earlier the default is `0` (off). **Aurora PostgreSQL:** the default is `0` (**off**) on version 16 and older, and `1` (on) only from version 17 — so on the Aurora version this guide pins, TLS is _not_ enforced by default.

   Either way, do not treat this as done because the code exists — step 4 below is the gate that proves it.

2. **Ship the RDS CA bundle with your Heroku app** so the client can verify the server certificate:

   ```bash
   curl -o config/rds-ca-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem
   git add config/rds-ca-bundle.pem && git commit -m "Add RDS CA bundle" && git push heroku main
   ```

3. **Prepare the AWS connection string with full certificate verification** (`verify-full`, not `require` — `require` encrypts but does not authenticate the server). This is the value the database handoff (Heroku CLI Cutover Sequence, step 5 below) will set; do **not** set it yet — the network path from Step 2 does not exist, and `DATABASE_URL` is still an add-on attachment value that `heroku config:set` refuses to overwrite:

   ```bash
   # Used in the handoff (step 5 of the cutover sequence), after Step 2's path is open. The handoff
   # reads the password into $TARGET_DB_PASSWORD with `read -s`, so it is never typed into shell history:
   # postgres://{{TARGET_DB_USER}}:${TARGET_DB_PASSWORD}@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=verify-full&sslrootcert=config/rds-ca-bundle.pem
   ```

4. **Verification gate.** From a host that can already reach the database (for example the workstation or bastion you ran `pg_restore` from), confirm enforcement is real rather than assumed:

   ```bash
   # (a) pg_hba rules must be hostssl, not host
   psql "$ADMIN_DATABASE_URL" -c "SELECT type, database, auth_method FROM pg_hba_file_rules;"

   # (b) a plaintext connection must be REJECTED
   psql "postgres://{{TARGET_DB_USER}}@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=disable"
   # Expected: FATAL: no pg_hba.conf entry for host "...", user "...", database "...", SSL off
   ```

   If (a) shows `host` instead of `hostssl`, or (b) succeeds, **stop here** — `rds.force_ssl` is not in effect (most often a missed reboot or a parameter group that was never attached). Do not open any network path until both checks pass.

##### Step 2 — Choose the narrowest connectivity path

Determine your runtime first: `heroku spaces:info --space <space_name>` succeeds only if the app runs in a Private Space; otherwise the app is on the Common Runtime. Then take the **first** path that applies.

**Path A — Private Space peered to your AWS VPC (preferred: no public exposure at all).**
Available on **Cedar**-generation Private Spaces. Private Space Peering establishes a private network connection between your dynos and an AWS VPC you control that does not traverse the public internet, so the database stays `Not publicly accessible` in private subnets.

```bash
heroku spaces:peering:info <space_name>          # Heroku-side account/VPC/CIDRs
# then request peering FROM your AWS account, and accept it on the Heroku side:
aws ec2 create-vpc-peering-connection --vpc-id <your_vpc_id> \
  --peer-vpc-id <heroku_vpc_id> --peer-owner-id <heroku_account_id>
heroku spaces:peerings:accept <pcx_id> --space <space_name>
```

Requirements and consequences:

- Your VPC must use an RFC 1918 CIDR that does not overlap the Private Space CIDRs (default `10.0.0.0/16`, `10.1.0.0/16`, `172.17.0.0/16`); check with `heroku spaces:peering:info` before requesting.
- Add a route for the Space CIDR to the route tables of the subnets holding the database.
- **Allowlist:** the Space's dyno CIDRs from `heroku spaces:peering:info` (e.g. `10.0.128.0/20`, `10.0.144.0/20`) — private ranges, a handful of entries.
- VPC peering is **not** available for **Fir**-generation Private Spaces. If your space is Fir, use Path B.

**Path B — Private Space stable outbound IPs (no peering available).**
Every Private Space, Cedar or Fir, egresses through a NAT gateway from "a small, stable list of IP addresses dedicated to the space." List them and allowlist those `/32`s:

```bash
heroku spaces:info --space <space_name>   # read the "Outbound IPs" line
```

**Allowlist:** each outbound IP as a `/32` (typically 4 addresses).

**Path C — Common Runtime plus a static-egress add-on.**
Common Runtime dynos have no controllable egress address — Heroku states you cannot control the originating IP address of outbound dyno requests, so there is no set of dyno IPs to allowlist. Do **not** compensate by widening the allowlist. Instead route the database connection through a SOCKS5 proxy add-on that owns static IPs, then allowlist the proxy:

- **QuotaGuard Static** — `heroku addons:create quotaguardstatic`. Provides a load-balanced pair of static IPs and a SOCKS5 tunnel (QGTunnel) that carries arbitrary TCP, PostgreSQL included, without application code changes.
- **Fixie Socks** — `heroku addons:create fixie-socks`. A standard SOCKS V5 proxy giving static outbound IPs for database and other TCP traffic; `fixie-wrench` forwards a local port for runtimes with no native SOCKS5 support.

Read the add-on's own dashboard for its current IP list — the addresses are per-plan and can change when you change plans.

**Allowlist:** the proxy's static IPs as `/32`s (typically 2).

Paths B and C send traffic over the public internet, so they additionally require the database to be publicly accessible **and** its DB subnet group to sit in subnets with an internet gateway route. The generated Terraform places the database in private subnets, so a Path B/C interim period means moving the DB subnet group as well — one more reason to prefer Path A and to keep the interim period short.

**There is no fourth path.** If you cannot enumerate a bounded allowlist by any of the routes above, the data-first interim approach is not viable for your setup: switch to `full_cutover` and migrate the database and application in one window instead.

##### Step 3 — Apply the allowlist in Terraform, never by hand in the console

Make every interim change in the generated Terraform and commit it, not through the RDS or EC2 console:

- A console edit is invisible to code review, so nobody sees that a database port was opened.
- A console edit is silently reverted by the next `terraform apply`, so the exposure exists only in the running account and never in Git — you cannot audit when it opened or whether it closed.

In `terraform/terraform.tfvars`, set the interim variables the generator emits, then plan and apply:

```hcl
interim_heroku_ingress_cidrs = ["203.0.113.10/32", "203.0.113.11/32"] # from Step 2
interim_db_public_access     = false                                  # true only on Path B or C
```

```bash
terraform plan -out=tfplan   # review the single added ingress rule before applying
terraform apply tfplan
```

Both variables default to closed (`[]` and `false`). `interim_heroku_ingress_cidrs = []` emits no ingress rule at all, and the variable rejects `0.0.0.0/0`.

##### Step 4 — Close the interim path after the rollback window

Not at cutover. From the database handoff (step 5 of the cutover sequence below) until Heroku is decommissioned, Heroku dynos reach the AWS database over this path — and a Phase 6 rollback puts Heroku back in front of customers **using that same path**. Closing it at `cutover_weight = 100` would make the rollback you are keeping Heroku alive for impossible. Do this only once the application has run on AWS at `cutover_weight = 100` for the full Phase 6 rollback window (72 hours) and you have decided not to roll back (Phase 7 lists it as the first lockdown item):

1. Reset both variables to their defaults (`interim_heroku_ingress_cidrs = []`, `interim_db_public_access = false`), then `terraform apply`. Confirm the plan removes the ingress rule.
2. Delete the interim variables and the gated ingress block from the Terraform, and remove the static-egress add-on if you provisioned one for Path C.
3. Tear down the peering connection if you used Path A: `heroku spaces:peerings:destroy <pcx_id> --space <space_name>`.
4. Confirm the application reaches the database over private VPC networking only, and that the database reports `Not publicly accessible`.
   {{ENDIF}}

{{IF migration_method == "dms"}}

#### Alternative: AWS DMS Bulk Migration

For databases over ~10GB, AWS DMS can provide a faster migration with less downtime:

⚠️ **Important limitation:** AWS DMS **cannot** perform continuous replication (CDC) with Heroku Postgres. Heroku does not grant the `REPLICATION` role required for logical replication slots. DMS is for **one-time bulk data migration** with a final cutover window only.

**DMS Setup Steps:**

1. Create a DMS replication instance (publicly accessible, same VPC as target RDS)
2. Create source endpoint pointing to Heroku Postgres (SSL mode: require)
3. Create target endpoint pointing to your AWS RDS/Aurora instance
4. Copy schema first: `pg_dump --schema-only` from Heroku → `pg_restore` to target
5. Create migration task with:
   - Migration type: "Migrate existing data" (NOT "Replicate data changes")
   - Target table prep mode: "Do nothing" (schema already copied)
   - LOB mode: "Full LOB mode"
6. Enable pre-migration assessment and review results
7. Start the migration task
8. After completion, perform final cutover using the Heroku CLI sequence below
   {{ENDIF}}

{{IF migration_method == "bucardo"}}

#### Alternative: Bucardo (Near-Zero Downtime)

For near-zero downtime migration using trigger-based replication:

**Requirements:**

- Dedicated EC2 instance (Ubuntu 20.04+) to run Bucardo
- PostgreSQL client matching source version
- Ability to create triggers on Heroku database
- Primary keys on all source tables

**Setup overview:** Bucardo performs an initial full copy, then switches to delta-push mode for continuous replication until cutover. See the detailed Bucardo setup procedure in your migration reference documentation.

**Note:** Bucardo does not support LOB migration. Stored functions/procedures must be migrated separately via `pg_dump --schema-only`.
{{ENDIF}}

{{IF migration_method == "wal_g"}}

#### Alternative: WAL-G (Minimal Downtime for Large Databases)

For large databases requiring minimal downtime via WAL-based replication:

**Requirements:**

- Dedicated EC2 instance for WAL-G processing
- S3 bucket for WAL archive storage
- Network access between Heroku Postgres and your AWS infrastructure

**Setup overview:** WAL-G captures write-ahead logs from the source database and replays them on the target, allowing continuous catch-up with minimal final cutover window. See the detailed WAL-G setup procedure in your migration reference documentation.
{{ENDIF}}

#### Heroku CLI Cutover Sequence

Regardless of migration method, the final data copy follows this sequence. Step 5 is the **database handoff** — the moment the AWS database becomes the primary for every writer. Whether that step happens here depends on your migration approach, and everything in Phase 5 and Phase 6 about "where the data is" follows from it.

```bash
# 1. Stop every writer before the final export, and keep them stopped until
#    cancellation or a finished database failback. maintenance:on does not stop
#    worker dynos, clock processes, or Scheduler one-offs, and under full cutover
#    those processes still write to Heroku Postgres after AWS becomes primary.
#    Record the formation and the Scheduler jobs first: the data-first handoff
#    and a cancellation both restore them.
heroku ps:scale -a {{app_name}} | tee heroku-formation-before-cutover.txt
heroku maintenance:on -a {{app_name}}
heroku ps:scale -a {{app_name}}    # print the types, then scale each one to 0
heroku ps:scale web=0 -a {{app_name}}   # repeat once per printed type: worker=0, clock=0, ...
heroku ps -a {{app_name}}          # must list no web, worker, clock, or run dynos
# If the Scheduler add-on is installed, write down each job, then turn every job off.

# 2. Final backup (safety net) — only after `heroku ps` shows no dynos
heroku pg:backups:capture -a {{app_name}}

# 3. If using pg_dump: run final migration now
# If using DMS/Bucardo/WAL-G: wait for final sync, then stop replication

# 4. Verify data in target database (read-only; imports nothing)
./scripts/migrate-postgres.sh --verify
```

{{IF migration_approach == "interim_cutover_data_first"}}

Before step 5, read the AWS database password into a shell variable. Run this block on its own: `read -s`
takes the terminal, so pasted together with the commands below it would stop the handoff between
`addons:detach` and `config:set` in a shell without bracketed paste (bash before 5.1, including
macOS `/bin/bash`). The value is `db_password` in terraform/terraform.tfvars (with RDS Proxy, also
the `password` field of `{{DB_CREDENTIALS_SECRET}}`).

```bash
printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
```

```bash
# 5. DATABASE HANDOFF — Heroku dynos switch to the AWS database over the interim path
#    (Interim Database Exposure Step 2 must be open and Step 1's gate must have passed).
#    DATABASE_URL is an add-on attachment value: `heroku config:set DATABASE_URL=…` fails with
#    "Cannot overwrite attachment values DATABASE_URL" until the attachment is detached.
#    Heroku also refuses to detach an add-on's LAST attachment ("Cannot destroy last attachment to
#    billing app"), so give the add-on a second name first: it keeps that name (and its data) as
#    HEROKU_POSTGRESQL_LEGACY_URL through the rollback window, and the detach removes only the
#    DATABASE name — DATABASE_URL becomes a plain config var that `config:set` can write.
heroku addons -a {{app_name}}                 # record the Heroku Postgres add-on name, e.g. postgresql-rectangular-1234 — you need it to fail back
heroku addons:attach <heroku-postgres-addon-name> --as HEROKU_POSTGRESQL_LEGACY -a {{app_name}}   # second attachment, so the next line is allowed
heroku addons:detach DATABASE -a {{app_name}} # removes the DATABASE name only; the add-on stays attached as HEROKU_POSTGRESQL_LEGACY with its data
#    The password comes from the $TARGET_DB_PASSWORD you read above, so it is not typed here (shell
#    history) and not filled into this file. `config:set` echoes every value it set, so its stdout goes
#    to /dev/null; a non-zero exit still shows, and step 7 checks the masked value.
heroku config:set DATABASE_URL="postgres://{{TARGET_DB_USER}}:${TARGET_DB_PASSWORD}@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=verify-full&sslrootcert=config/rds-ca-bundle.pem" -a {{app_name}} >/dev/null
unset TARGET_DB_PASSWORD

# 6. Restore the formation and Scheduler jobs recorded in step 1. Confirm the web
#    dynos are up and the health path answers, then disable maintenance.
#    From here Heroku dynos write to the AWS database.
heroku ps:scale <web=N worker=N ... from heroku-formation-before-cutover.txt> -a {{app_name}}
heroku ps -a {{app_name}}    # web must be up, at the recorded quantity
curl -fsS -o /dev/null -w '%{http_code}\n' "https://{{app_name}}.herokuapp.com{{health_check_path}}"
heroku maintenance:off -a {{app_name}}

# 7. Verify application is working with new database (the sed masks the credentials; the value
#    `config:get` prints is the full URL, password included)
heroku config:get DATABASE_URL -a {{app_name}} | sed -E 's#://[^@]*@#://<credentials>@#'   # must show {{TARGET_DB_HOST}}
```

**From this point the AWS database is the single primary** for Heroku dynos and, once deployed, for AWS compute. Heroku Postgres is a frozen pre-handoff snapshot that stays attached to the app as `HEROKU_POSTGRESQL_LEGACY` (`HEROKU_POSTGRESQL_LEGACY_URL`): keep the add-on (do not `addons:destroy` or `addons:detach HEROKU_POSTGRESQL_LEGACY` it) through the Phase 6 rollback window — it is the target of a database failback — and keep the interim path open for the same period (Interim Database Exposure Step 4). Because every writer shares one database, the Phase 5 weighted canary is safe and a DNS rollback at any weight moves no data.

{{ELSE}}

**Full cutover: Heroku is never repointed at AWS.** You chose to migrate the database and the application together in one maintenance window (Clarify Q6b), and the generated Terraform opens no network path from Heroku to the AWS database — so there is no step 5/6 here. Heroku stays in maintenance mode on Heroku Postgres (its data is now your rollback snapshot), the AWS application is configured with the AWS database, and Phase 5 moves traffic in a single step. Workers, clock processes, and Scheduler stay at the step 1 stop until you cancel this window or finish a database failback: `heroku maintenance:off` does not restore them, and leaving them running writes to the old Heroku Postgres after AWS is primary. Run steps 1–4 at the **start** of the maintenance window, immediately before Phase 5. To cancel before Phase 5 completes, scale back to `heroku-formation-before-cutover.txt`, re-enable the Scheduler jobs you wrote down, confirm web answers, then `heroku maintenance:off -a {{app_name}}`. That reopens Heroku on Heroku Postgres with no data moved, and steps 1–4 must be repeated at the start of the real window because Heroku Postgres will have received writes since this export.

{{ENDIF}}

**After decommission only (Phase 7, once the rollback window has closed):**

```bash
# Destroy Heroku Postgres — only after Phase 6's 72-hour window with no trigger fired
# heroku addons:destroy <heroku-postgres-addon-name> -a {{app_name}}
```

{{ENDIF}}
{{IF has_redis}}

### Redis Migration (Heroku Redis → ElastiCache Valkey)

**Strategy:** Export Redis data using `DUMP`/`RESTORE` or `redis-cli --rdb` depending on dataset size. ElastiCache Valkey accepts Redis OSS RDB files and `redis-cli`/Redis client libraries unchanged.

#### Pre-Migration Steps

1. Check current Redis memory usage and key count:

   ```bash
   heroku redis:info -a {{app_name}}
   ```

2. Determine migration approach:
   - **Small dataset (< 1 GB):** Use key-by-key `DUMP`/`RESTORE`
   - **Large dataset (≥ 1 GB):** Use RDB snapshot transfer

#### Execute Migration (Small Dataset)

```bash
./scripts/migrate-redis.sh
```

Or execute manually using `redis-cli`:

```bash
# Connect to source and dump keys
redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
  -a "{{SOURCE_REDIS_PASSWORD}}" --tls \
  --scan --pattern '*' | while read key; do
    redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
      -a "{{SOURCE_REDIS_PASSWORD}}" --tls \
      DUMP "$key" | redis-cli -h {{TARGET_REDIS_HOST}} -p {{TARGET_REDIS_PORT}} \
      -a "{{TARGET_REDIS_PASSWORD}}" --tls \
      RESTORE "$key" 0 -
done
```

#### Execute Migration (Large Dataset)

```bash
# Generate RDB snapshot from source
redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
  -a "{{SOURCE_REDIS_PASSWORD}}" --tls \
  --rdb heroku_redis.rdb

# Import to ElastiCache (use S3 as intermediary)
aws s3 cp heroku_redis.rdb s3://{{MIGRATION_BUCKET}}/redis/heroku_redis.rdb
# Then use ElastiCache seed-from-S3 or restore from backup
```

#### Post-Migration Verification

```bash
# Compare key counts
echo "Source keys:" && redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
  -a "{{SOURCE_REDIS_PASSWORD}}" --tls DBSIZE
echo "Target keys:" && redis-cli -h {{TARGET_REDIS_HOST}} -p {{TARGET_REDIS_PORT}} \
  -a "{{TARGET_REDIS_PASSWORD}}" --tls DBSIZE
```

{{ENDIF}}
{{IF has_kafka}}

### Kafka Migration (Heroku Kafka → Amazon MSK)

**Strategy:** Use MirrorMaker 2 or topic recreation with producer replay for migration.

#### Pre-Migration Steps

1. Document current topic configuration:

   ```bash
   heroku kafka:topics -a {{app_name}}
   ```

2. Record consumer group offsets for replay:

   ```bash
   heroku kafka:consumer-groups -a {{app_name}}
   ```

#### Execute Migration

##### Option A: Topic Recreation (recommended for most cases)

1. Create topics on MSK matching source configuration:

   ```bash
   # For each topic, create with matching partitions and replication
   aws kafka create-topic \
     --cluster-arn {{MSK_CLUSTER_ARN}} \
     --topic-name {{TOPIC_NAME}} \
     --partitions {{PARTITION_COUNT}} \
     --replication-factor {{REPLICATION_FACTOR}}
   ```

2. Configure producers to write to MSK endpoint.

3. Replay historical data if needed using consumer offset reset.

##### Option B: MirrorMaker 2 (for zero-downtime with large backlogs)

```bash
# Configure MirrorMaker 2 to replicate from Heroku Kafka to MSK
# mm2.properties template:
clusters = source, target
source.bootstrap.servers = {{SOURCE_KAFKA_BROKERS}}
target.bootstrap.servers = {{TARGET_MSK_BROKERS}}
source->target.enabled = true
source->target.topics = .*
```

#### Post-Migration Verification

```bash
# Verify topic list on MSK
aws kafka list-topics --cluster-arn {{MSK_CLUSTER_ARN}}

# Verify message counts per topic/partition
kafka-consumer-groups.sh --bootstrap-server {{TARGET_MSK_BROKERS}} \
  --describe --all-groups
```

{{ENDIF}}

---

## Phase 3: Application Deployment

{{IF has_beanstalk}}

### Deploy to Elastic Beanstalk

{{IF app_containerization_method == "cnb_heroku_builder"}}
The generated EB path for this app builds its image with Heroku buildpacks (`pack build --publish` to ECR) and deploys one `Dockerrun.aws.json` bundle per process type; the bundle's `Entrypoint` (`/cnb/process/<process_type>`) selects the process. GitHub Actions is the default deploy mechanism; CodePipeline is not available for buildpack apps (it ships the source tree straight to Elastic Beanstalk without a build stage).
{{ELSE}}
The generated EB path deploys a source bundle containing your Dockerfile. GitHub Actions is the default deploy mechanism; CodePipeline is available only when selected during Clarify.
{{ENDIF}}

{{IF eb_deploy_method == "github_actions"}}

### GitHub Actions Deploy (Default)

{{IF app_containerization_method == "cnb_heroku_builder"}}
The generated `.github/workflows/deploy-eb.yml` workflow (with two or more Elastic Beanstalk apps, one `.github/workflows/deploy-eb-<eb_app_slug>.yml` per app) uses GitHub OIDC role assumption, builds the image with `pack` and the Heroku builder for `linux/amd64` (the architecture of the generated compute), publishes it to ECR tagged with the commit SHA (reusing the image when a rerun finds that tag already published and verified as `amd64`; a tag of another architecture fails the run and names the tag to delete), writes one `Dockerrun.aws.json` bundle per process type, creates one Elastic Beanstalk application version per bundle (label `<sha>-<run number>-<run attempt>-<process>`, so a rerun after a failed environment update gets a fresh label), and updates each generated EB environment of its app. An app that is the production side of a Heroku pipeline has a manually run workflow only, so a push to `main` cannot reach production; its approved releases come through `promote.yml` (see below). Keep `EB_CONTAINER_PORT` in the workflow equal to `eb_application_port_{{app_sanitized}}_web` in `terraform.tfvars` when this app has an EB web environment: it is the port the EB `PORT` property and the Dockerrun `ContainerPort` both carry. A worker-only app has no such variable and uses `8080` (EB's Docker platform requires a `ContainerPort`; nothing listens on it).

Before first run, create or provide a GitHub OIDC IAM role with permissions to call `elasticbeanstalk create-storage-location`, `elasticbeanstalk create-application-version`, `elasticbeanstalk update-environment`, and upload the bundles to the EB storage bucket. Because this app's image is built by `pack` and pushed to ECR, the same role also needs two ECR statements:

- `ecr:GetAuthorizationToken` with `"Resource": "*"` — this action is not resource-scoped, so a statement that names the repository ARN fails with AccessDenied at `amazon-ecr-login`.
- On the app's repository ARN (`arn:aws:ecr:{{target_region}}:{{AWS_ACCOUNT_ID}}:repository/{{project_name}}/{{app_name}}`, the repository `terraform/ecr.tf` creates): `ecr:DescribeImages`, `ecr:BatchGetImage`, `ecr:BatchCheckLayerAvailability`, `ecr:InitiateLayerUpload`, `ecr:UploadLayerPart`, `ecr:CompleteLayerUpload`, `ecr:PutImage`.

Store the role ARN as the repository secret `AWS_ROLE_ARN`.
{{ELSE}}
The generated `.github/workflows/deploy-eb.yml` workflow (with two or more Elastic Beanstalk apps, one `.github/workflows/deploy-eb-<eb_app_slug>.yml` per app) uses GitHub OIDC role assumption, packages the source bundle, creates an Elastic Beanstalk application version, and updates each generated EB environment of its app. An app that is the production side of a Heroku pipeline has a manually run workflow only, so a push to `main` cannot reach production; its approved releases come through `promote.yml` (see below).

Before first run, create or provide a GitHub OIDC IAM role with permissions to call `elasticbeanstalk create-storage-location`, `elasticbeanstalk create-application-version`, `elasticbeanstalk update-environment`, and upload the source bundle to the EB storage bucket. Store the role ARN as the repository secret `AWS_ROLE_ARN`.
{{ENDIF}}

### Promote to Production (`heroku pipelines:promote` equivalent)

{{IF promote_pair}}
Your Heroku pipeline `{{pipeline_name}}` maps staging `{{STAGING_APP_NAME}}` → production
`{{app_name}}`. The staging app's deploy workflow deploys every push to `main` to the staging environments
only (`{{STAGING_EB_ENVIRONMENT_NAMES}}`); this app's own deploy workflow runs only when you start it. Production receives versions only through the
generated `.github/workflows/promote.yml`: it reads the version label running on
`{{STAGING_EB_ENVIRONMENT}}`, registers that same source bundle in the production
application, and updates `{{EB_ENVIRONMENT_NAMES}}`. Elastic Beanstalk builds the
Dockerfile in that bundle on the production instances, so promote redeploys the exact
source version tested on staging; the image itself is rebuilt unless you switch to the
image-based (`Dockerrun.aws.json`) bundle variant.
{{ELSE}}
This app has no generated staging source: it is in no Heroku pipeline, its pipeline
partner was not migrated, or the two apps do not share one repository. This app's deploy workflow deploys every push to `main` to this app's
environments (`{{EB_ENVIRONMENT_NAMES}}`). The generated `.github/workflows/promote.yml`
is an approval-gated redeploy of a version label you choose to those same environments:
use it for controlled releases and rollbacks, with `version_label` always filled in.
{{ENDIF}}
{{IF app_containerization_method == "cnb_heroku_builder"}}
This app is built with buildpacks, so its deploys register one version label per process
type (`<base>-web`, `<base>-worker`, …) and each environment must run its own. Promote
therefore takes the **base label** (the `<base>` part, shown in the deploy run's version
labels) and updates every production environment with its own `<base>-<process_type>`
label; it does not read staging for you. Never give one label to every environment: the
`-web` version starts the web process wherever it is applied.
{{ENDIF}}

Promote is a manual run (**Actions → Promote to production → Run workflow**) and waits
for approval. One-time setup, in the GitHub repository:

1. **Prerequisite: required reviewers must be available.** On GitHub Free, Pro and Team,
   required reviewers on an environment work only in public repositories; a private
   repository needs GitHub Enterprise (see
   [Managing environments for deployment](https://docs.github.com/en/actions/managing-workflow-runs-and-deployments/managing-deployments/managing-environments-for-deployment)).
   A job that names `environment: production` does not wait for anyone unless that
   protection is actually enabled.
2. **Settings → Environments → New environment → `production`**, then add the people who
   may approve as _Required reviewers_. Confirm the rule is saved before the first run.
   Do not enable the production path (`promote.yml`) until the protection is in place.
3. Add the production environment subject to the IAM role trust policy. A job with
   `environment: production` presents the OIDC subject
   `repo:<org>/<repo>:environment:production` instead of `repo:<org>/<repo>:ref:refs/heads/main`,
   so a role trusted only for `main` rejects `promote.yml`. List both exact subjects
   (no wildcard) and keep the audience condition:

   ```json
   {
     "Effect": "Allow",
     "Principal": {
       "Federated": "arn:aws:iam::<account-id>:oidc-provider/token.actions.githubusercontent.com"
     },
     "Action": "sts:AssumeRoleWithWebIdentity",
     "Condition": {
       "StringEquals": {
         "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
         "token.actions.githubusercontent.com:sub": [
           "repo:<org>/<repo>:ref:refs/heads/main",
           "repo:<org>/<repo>:environment:production"
         ]
       }
     }
   }
   ```

   If the repository customizes its OIDC subject claim template, use the subject format
   it actually emits.
4. The OIDC role also needs the read-only `elasticbeanstalk:DescribeEnvironments` and
   `elasticbeanstalk:DescribeApplicationVersions`.

If required reviewers are unavailable (for example a private repository on Free, Pro or
Team), do not rely on the `production` environment as a gate. Release manually instead:
run the production deploy `workflow_dispatch` only from a protected branch or tag whose
branch protection requires a reviewed pull request, or put a manual approval stage in
CodePipeline before the production deploy.

Rollback is the same workflow with the previous version label typed into the
`version_label` input (letters, digits, `.`, `_`, `-`; up to 100 characters).

{{ENDIF}}
{{IF eb_deploy_method == "codepipeline"}}

### CodePipeline Deploy

The generated `terraform/pipeline.tf` creates an AWS-managed CodePipeline path from GitHub to Elastic Beanstalk. Complete the one-time GitHub connection authorization in the AWS console before expecting push-triggered deployments to run.

{{ENDIF}}
{{IF eb_deploy_method == "manual"}}

### Manual EB CLI Deploy

No automated deploy artifact was generated. Package and deploy manually:

{{IF app_containerization_method == "cnb_heroku_builder"}}

```bash
# 1. Build with Heroku buildpacks (no Dockerfile) for linux/amd64 (the generated compute is
#    x86_64; builders 24/26 would otherwise build for this machine's architecture) and publish
#    to ECR, tagged by commit. The repository has immutable tags: reuse the commit's image when
#    it is already published AND is amd64; stop if it is another architecture. Run this on an
#    x86 machine or in CI: cross-architecture buildpack builds are not supported.
IMAGE="{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{project_name}}/{{app_name}}:$(git rev-parse HEAD)"
aws ecr get-login-password --region {{target_region}} | docker login --username AWS --password-stdin {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com
if aws ecr describe-images --repository-name {{project_name}}/{{app_name}} --image-ids "imageTag=$(git rev-parse HEAD)" --region {{target_region}} > /dev/null 2>&1; then
  ARCHES="$(docker manifest inspect --verbose "${IMAGE}" | jq -r 'if type == "array" then map(.Descriptor.platform.architecture) | join(" ") else .Descriptor.platform.architecture end')"
  case " ${ARCHES} " in
    *" amd64 "*) echo "Reusing existing linux/amd64 image ${IMAGE}" ;;
    *) echo "${IMAGE} exists but is '${ARCHES}', not amd64: delete the tag (aws ecr batch-delete-image) and rebuild" >&2; exit 1 ;;
  esac
else
  # BUILD_ENV_FLAGS: one `--env NAME` per build-time config var (names only, values come from your
  # shell environment), e.g. BUILD_ENV_FLAGS=(--env NPM_TOKEN --env RAILS_MASTER_KEY); empty when none.
  BUILD_ENV_FLAGS=()
  pack build "${IMAGE}" --builder heroku/builder:{{cnb_builder_tag}} --platform linux/amd64 --publish "${BUILD_ENV_FLAGS[@]}"
fi

# 2. One Dockerrun.aws.json bundle per process type; the Entrypoint selects the process.
#    EB_CONTAINER_PORT: the value of eb_application_port_{{app_sanitized}}_web in terraform.tfvars when
#    this app has an EB web environment; the literal 8080 for a worker-only app (no such variable;
#    EB's Docker platform still requires a ContainerPort and nothing listens on it).
EB_CONTAINER_PORT="<eb_application_port_{{app_sanitized}}_web | 8080 when the app has no EB web environment>"
VERSION_BASE="v$(date +%Y%m%d%H%M%S)"
BUCKET="$(aws elasticbeanstalk create-storage-location --query S3Bucket --output text --region {{target_region}})"
for PROCESS in {{EB_PROCESS_TYPES}}; do          # e.g. web worker — never release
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
  aws s3 cp "dockerrun/${PROCESS}.zip" "s3://${BUCKET}/{{EB_APPLICATION}}/${VERSION_BASE}-${PROCESS}.zip" --region {{target_region}}
  aws elasticbeanstalk create-application-version \
    --application-name {{EB_APPLICATION}} \
    --version-label "${VERSION_BASE}-${PROCESS}" \
    --source-bundle "S3Bucket=${BUCKET},S3Key={{EB_APPLICATION}}/${VERSION_BASE}-${PROCESS}.zip" \
    --region {{target_region}}
  aws elasticbeanstalk update-environment \
    --environment-name "{{EB_APPLICATION}}-${PROCESS}" \
    --version-label "${VERSION_BASE}-${PROCESS}" \
    --region {{target_region}}
done
```

{{ELSE}}

```bash
VERSION_LABEL="v$(date +%Y%m%d%H%M%S)"
BUCKET="$(aws elasticbeanstalk create-storage-location --query S3Bucket --output text --region {{target_region}})"
zip -r app.zip . -x '.git/*' 'node_modules/*'
aws s3 cp app.zip "s3://${BUCKET}/{{EB_APPLICATION}}/${VERSION_LABEL}.zip" --region {{target_region}}
aws elasticbeanstalk create-application-version \
  --application-name {{EB_APPLICATION}} \
  --version-label "${VERSION_LABEL}" \
  --source-bundle "S3Bucket=${BUCKET},S3Key={{EB_APPLICATION}}/${VERSION_LABEL}.zip" \
  --region {{target_region}}
for ENVIRONMENT in {{EB_ENVIRONMENT_NAMES}}; do
  aws elasticbeanstalk update-environment \
    --environment-name "${ENVIRONMENT}" \
    --version-label "${VERSION_LABEL}" \
    --region {{target_region}}
done
```

{{ENDIF}}
{{ENDIF}}

### EB Config Var Migration

Export all Heroku config vars and import sensitive values to AWS Secrets Manager or SSM Parameter Store. Reference secrets in EB via the `environmentsecrets` namespace configured in `beanstalk.tf`; set non-sensitive config directly as EB environment properties.

{{ENDIF}}
{{IF has_fargate}}

### Build and Push Container Image

```bash
{{IF app_containerization_method == "cnb_heroku_builder"}}
# Build with Heroku buildpacks (no Dockerfile) for linux/amd64 — the generated Fargate tasks are
# x86_64 and builders 24/26 would otherwise build for this machine's architecture — and publish
# straight to ECR, tagged by commit. Run this on an x86 machine or in CI (cross-architecture
# buildpack builds are not supported). The repository (terraform/ecr.tf) exists since the Phase 1
# apply, which ran with image_tag_{{app_sanitized}} unset and the service at desired_count 0.
# Immutable tags: a commit that is already published is reused only when it is amd64.
IMAGE="{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{project_name}}/{{app_name}}:{{git_sha}}"
aws ecr get-login-password --region {{target_region}} | docker login --username AWS --password-stdin {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com
if aws ecr describe-images --repository-name {{project_name}}/{{app_name}} --image-ids imageTag={{git_sha}} --region {{target_region}} > /dev/null 2>&1; then
  ARCHES="$(docker manifest inspect --verbose "${IMAGE}" | jq -r 'if type == "array" then map(.Descriptor.platform.architecture) | join(" ") else .Descriptor.platform.architecture end')"
  case " ${ARCHES} " in
    *" amd64 "*) echo "Reusing existing linux/amd64 image ${IMAGE}" ;;
    *) echo "${IMAGE} exists but is '${ARCHES}', not amd64: delete the tag (aws ecr batch-delete-image) and rebuild" >&2; exit 1 ;;
  esac
else
  # BUILD_ENV_FLAGS: one `--env NAME` per build-time config var (names only, values come from your
  # shell environment), e.g. BUILD_ENV_FLAGS=(--env NPM_TOKEN --env RAILS_MASTER_KEY); empty when none.
  BUILD_ENV_FLAGS=()
  pack build "${IMAGE}" --builder heroku/builder:{{cnb_builder_tag}} --platform linux/amd64 --publish "${BUILD_ENV_FLAGS[@]}"
fi
# The task definition selects the process type with entryPoint = ["/cnb/process/<process_type>"]
# and sets PORT=8080 on the web container. Its image is the repository from terraform/ecr.tf
# plus this tag. Now that the image exists, set image_tag_{{app_sanitized}} = "{{git_sha}}" in
# terraform.tfvars and run `terraform apply`: the service leaves desired_count 0 and starts
# its designed number of tasks (Phase 1 § "First deployment of buildpack (CNB) apps on Fargate").
{{ELSE}}
# Build Docker image
docker build -t {{app_name}}:latest .

# Tag for ECR
docker tag {{app_name}}:latest {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}:latest

# Push to ECR
aws ecr get-login-password --region {{target_region}} | docker login --username AWS --password-stdin {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com
docker push {{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}:latest
{{ENDIF}}
```

### Deploy to Fargate
The Terraform configuration creates ECS services automatically. How an image update reaches a service depends on the shape Design chose for it (`aws-design.json` → `aws_config.ecs_mode`, and `preferences.design_constraints.release_strategy`); render only the branches the design uses.

**Standard ECS service, rolling or canary release (`ecs_mode: "standard"`, `release_strategy` absent or `canary`):** the service uses the ECS deployment controller. For a buildpack (CNB) app the deployment is the `terraform apply` that sets `image_tag_{{app_sanitized}}` (above); for a Dockerfile app, force a new deployment after pushing the image:

Promote (run the image that is deployed on staging in production, no rebuild): take the
image digest from one running staging task. ECS reports the digest of the image the task
actually pulled, so this is immune to the family's latest `ACTIVE` revision and to a
`:latest` tag that moved in the registry after staging started. Do not resolve the
digest from the registry tag (`aws ecr describe-images --image-ids imageTag=...` reads
what the tag points to now, which may not be what staging runs).

The selected task must have `lastStatus` `RUNNING` (a `PENDING` task has no digest yet)
and its container must report a `sha256:` digest. Read the status, the task definition
and the digest from that same `describe-tasks` response, never from a separate
`describe-services` call: during a rollout, tasks of one service can run different
definitions. If any check fails, stop. Wait and retry until the staging deployment has
settled, or report that the running image identity is unavailable or ambiguous (for
example several tasks on different digests). Never continue with an empty digest.

```bash
STAGING_TASK="$(aws ecs list-tasks --cluster <staging cluster> --service-name <staging service>   --desired-status RUNNING --query 'taskArns[0]' --output text)"
read -r STAGING_STATUS STAGING_TASK_DEF STAGING_DIGEST < <(aws ecs describe-tasks   --cluster <staging cluster> --tasks "${STAGING_TASK}" --output text   --query 'tasks[0].[lastStatus,taskDefinitionArn,containers[?name==`<process>`]|[0].imageDigest]')
if [ "${STAGING_STATUS}" != "RUNNING" ] || ! [[ "${STAGING_DIGEST}" =~ ^sha256:[0-9a-f]{64}$ ]]; then
  echo "Staging task ${STAGING_TASK} is not RUNNING with a sha256 image digest" \
    "(status=${STAGING_STATUS}, digest=${STAGING_DIGEST}). Wait and retry, or report the" \
    "running image identity as unavailable." >&2
  exit 1
fi
```

`STAGING_TASK_DEF` identifies the staging revision for the promotion record only. Do not
copy its container definition into production: staging and production usually differ in
environment variables, secrets and log groups. Start from the PRODUCTION service's
current task definition and change only the image of the one container to the verified
staging digest (`image = <repository>@${STAGING_DIGEST}`). Everything else
(environment, secrets, log configuration, CPU, memory, roles) stays as production has it:

```bash
PROD_TASK_DEF="$(aws ecs describe-services --cluster <prod cluster> --services <prod service> \
  --query 'services[0].taskDefinition' --output text)"
aws ecs describe-task-definition --task-definition "${PROD_TASK_DEF}" --query taskDefinition --output json \
  | jq --arg name "<process>" --arg image "<repository>@${STAGING_DIGEST}" \
    'del(.taskDefinitionArn, .revision, .status, .requiresAttributes, .compatibilities, .registeredAt, .registeredBy) | .containerDefinitions |= map(if .name == $name then .image = $image else . end)' \
  > prod-task-definition.json
NEW_REVISION="$(aws ecs register-task-definition --cli-input-json file://prod-task-definition.json \
  --query taskDefinition.taskDefinitionArn --output text)"
aws ecs update-service --cluster <prod cluster> --service <prod service> --task-definition "${NEW_REVISION}"
```

A generated workflow for this is not yet emitted (the Elastic Beanstalk one is,
`promote.yml`).

```bash
aws ecs update-service \
  --cluster {{app_name}}-cluster \
  --service {{app_name}}-<process_type> \
  --force-new-deployment \
  --region {{target_region}}
```

Repeat per formation (`-web`, `-worker`, …); the service names are the standard `aws_ecs_service` names from `generate-terraform.md` Step 6.

{{IF has_blue_green}}
**Standard ECS service, blue/green release (`release_strategy == "blue_green"`, web formations only):** the service is emitted with `deployment_controller { type = "CODE_DEPLOY" }` and `ignore_changes = [task_definition, load_balancer]`, so neither `terraform apply` nor `update-service --force-new-deployment` ships a new image — `update-service` is rejected for a CodeDeploy-controlled service. Register a new task definition revision and start a CodeDeploy deployment with an AppSpec, one per blue/green web app:

```bash
# 1. New task definition revision pointing at the pushed image
TD_ARN=$(aws ecs describe-services --cluster {{app_name}}-cluster --service {{app_name}}-<app_sanitized>-web \
  --region {{target_region}} --query 'services[0].taskDefinition' --output text)
aws ecs describe-task-definition --task-definition "$TD_ARN" --region {{target_region}} \
  --query 'taskDefinition' > td.json
# Replace the image, drop the read-only fields, register
jq --arg img "{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}:latest" \
  '.containerDefinitions[0].image = $img
   | del(.taskDefinitionArn, .revision, .status, .requiresAttributes, .compatibilities, .registeredAt, .registeredBy)' \
  td.json > td-new.json
NEW_TD=$(aws ecs register-task-definition --cli-input-json file://td-new.json --region {{target_region}} \
  --query 'taskDefinition.taskDefinitionArn' --output text)

# 2. AppSpec for CodeDeploy (ECS compute platform)
cat > appspec.yaml <<EOF
version: 0.0
Resources:
  - TargetService:
      Type: AWS::ECS::Service
      Properties:
        TaskDefinition: "$NEW_TD"
        LoadBalancerInfo:
          ContainerName: "<container name from the task definition>"
          ContainerPort: 8080
EOF

# 3. Deploy — CodeDeploy shifts traffic blue -> green on the 443 listener after the 8443 test listener passes
aws deploy create-deployment \
  --application-name {{app_name}}-<app_sanitized>-web \
  --deployment-group-name {{app_name}}-<app_sanitized>-web \
  --revision "revisionType=AppSpecContent,appSpecContent={content=$(jq -Rs . < appspec.yaml)}" \
  --region {{target_region}}
```

The CodeDeploy application and deployment group names are the per-app names `generate-terraform.md` emits (`${project_name}-${environment}-<app_sanitized>-web`). The test listener on 8443 admits only `var.codedeploy_test_cidrs`; run the deployment from an address in that list (or set `terraform.tfvars` `codedeploy_test_cidrs` to the CI egress CIDR first).
{{ENDIF}}

{{IF has_express}}
**ECS Express Mode service (`ecs_mode: "express"`):** Express Mode owns the deployment (canary). Push the image to the tag the service references and force a new deployment the same way as the rolling branch, using the Express service name `{{app_name}}-<app_sanitized>-web`; the service ARN is in the `<app_sanitized>_web_service_arn` output.
{{ENDIF}}

### Fargate Config Var Migration

Export all Heroku config vars and import to AWS Secrets Manager / Parameter Store, then reference them in your ECS task definition.

### ECS Express Mode (web dynos on Fargate)

Web formations routed to Fargate with `aws_config.ecs_mode: "express"` (never a CNB app, whose image comes from its own ECR repository and a tag variable that Express Mode cannot reference; those get a standard ECS service and ALB) are emitted as `aws_ecs_express_gateway_service` (see `generate-terraform.md` Step 6): AWS provisions the ALB, HTTPS listener and certificate, auto scaling, and logs, and exposes an AWS-provided HTTPS endpoint (`<app>_web_endpoint` output). Workers, Route 53-cutover designs, oversized tasks, and non-canary release strategies use the standard ECS/Fargate Terraform. Express Mode is a shape of the Fargate override, not a replacement for the Elastic Beanstalk default without explicit user choice.

{{ENDIF}}

## Phase 4: Verification

### Health Checks

{{IF has_beanstalk}}

- [ ] Application responds on EB environment URL: `http://{{EB_ENVIRONMENT_URL}}/`
      {{IF has_beanstalk_web}}
- [ ] Each customer-supplied `eb_health_check_path_<app_sanitized>_web` returns a successful response on its app's EB environment URL
      {{ENDIF}}
      {{ENDIF}}
      {{IF has_alb}}
- [ ] Application responds on ALB endpoint: `https://{{ALB_DNS_NAME}}/`
- [ ] Health check endpoint returns 200: `https://{{ALB_DNS_NAME}}/health`
      {{ENDIF}}
      {{IF has_express}}
- [ ] Each Express Mode web app responds on its AWS-provided endpoint: `curl -fsS -o /dev/null -w '%{http_code}' "$(terraform -chdir=terraform output -raw <app_sanitized>_web_endpoint)/"` (one line per Express app). The output is already a full `https://…` URL (`ingress_paths[0].endpoint`), so never prefix it with another `https://`; there is no `ALB_DNS_NAME` for these — Express Mode owns the ALB
- [ ] Health check path returns 200 on that same URL with the generated `health_check_path` appended once. The output is already `https://…`; do not add another scheme
      {{ENDIF}}
      {{IF has_postgres}}
- [ ] Database connectivity confirmed (application can read/write)
- [ ] Row counts match source database
      {{ENDIF}}
      {{IF has_redis}}
- [ ] Redis connectivity confirmed (application can read/write cache)
- [ ] Key counts match source Redis
      {{ENDIF}}
      {{IF has_kafka}}
- [ ] Kafka producers sending to MSK successfully
- [ ] Kafka consumers receiving from MSK successfully
- [ ] Topic/partition configuration matches source
      {{ENDIF}}

### Functional Tests

- [ ] Run application test suite against AWS deployment
- [ ] Verify critical user flows end-to-end
- [ ] Check log output in CloudWatch Logs

### Performance Baseline

- [ ] Response time within acceptable range (compare to Heroku baseline)
- [ ] No error rate increase in CloudWatch metrics
- [ ] Resource utilization (CPU/memory) within expected bounds

---

## Phase 5: Cutover

**Do not start this phase until every Phase 4 check passes.** Cutover is the only step that touches customer traffic; everything before it is reversible by deleting AWS resources, and everything after it is reversible by the steps in Phase 6.

### Before you move any traffic

- [ ] Phase 4 checklist green on the AWS deployment at its direct endpoint — for every hostname in the table below, the endpoint of **its own** app
- [ ] TTL on every custom-domain record at your **current** DNS provider lowered to 60 seconds **at least 24 hours ago** (resolvers cache the old TTL until it expires)
- [ ] You know your Heroku DNS targets: `heroku domains -a <app>` → "DNS Target" column, for every app in the table
{{IF has_route53_dns}}
- [ ] Phase 1 § "DNS preparation (Route 53)" is complete: `dig +short NS <zone>` returns Route 53 name servers for every zone in `hosted_zone_ids`, and `terraform plan` shows no changes to `aws_route53_record.heroku` / `aws_route53_record.apex_heroku`
{{ENDIF}}
{{IF has_postgres}}
{{IF migration_approach == "interim_cutover_data_first"}}
- [ ] The database handoff is done: `heroku config:get DATABASE_URL -a {{app_name}}` (piped through the credential-masking `sed` from cutover step 7) shows the AWS host, and the interim path (`interim_heroku_ingress_cidrs`) is open — Heroku and AWS share the AWS database, so a weighted canary cannot split writes
{{ENDIF}}
{{IF migration_approach == "full_cutover"}}
- [ ] Heroku is in maintenance mode and the Phase 2 export/import (cutover sequence steps 1–4) completed **after** `maintenance:on`, inside this maintenance window — Heroku Postgres is your rollback snapshot for data
{{ENDIF}}
{{ENDIF}}

Each hostname has its own target; a hostname is never pointed at another app's endpoint:

| hostname | Heroku app | AWS endpoint | `terraform output` |
| --- | --- | --- | --- |

<!-- markdownlint-disable MD055 MD056 -->

{{FOR host IN dns_hostnames}}
| `{{host.hostname}}` | `{{host.heroku_app}}` | {{IF host.target_kind == "alb"}}ALB DNS name{{ENDIF}}{{IF host.target_kind == "eb"}}Elastic Beanstalk environment CNAME{{ENDIF}}{{IF host.target_kind == "express"}}ECS Express Mode endpoint host (the hostname part of the `https://…` output){{ENDIF}}{{IF host.target_kind == "eks"}}Service `EXTERNAL-IP` hostname from `kubectl get svc -n {{host.heroku_app}} web` (exists only after Phase 3){{ENDIF}}{{IF host.target_kind == "none"}}none — `{{host.heroku_app}}` has no web process; this hostname is not routed{{ENDIF}} | {{IF host.output_name}}`{{host.output_name}}`{{ELSE}}—{{ENDIF}} |
{{ENDFOR}}

<!-- markdownlint-enable MD055 MD056 -->

{{IF has_route53_dns}}

### DNS Cutover (Route 53, weighted)

`terraform/dns.tf` created, for each hostname in the table, two weighted records with the same name: one to Heroku, one to that hostname's own AWS endpoint (`terraform output dns_cutover` lists hostname → `heroku_app` → `aws_target` → `zone_id`). `cutover_weight` is the share of traffic AWS receives.

Every step below is the same two actions: edit the `cutover_weight` line in `terraform/terraform.tfvars`, then run a plain apply. Never pass `-var cutover_weight=…` instead — Terraform re-reads `terraform.tfvars` on every apply, so a one-command override is silently undone by the next ordinary apply (for example the one that fixes an AWS-side bug after a rollback).

{{IF migration_approach == "interim_cutover_data_first"}}

Cutover is three applies; rollback is one. {{IF has_postgres}}The canary is safe because Heroku dynos and AWS compute write to the same AWS database since the Phase 2 handoff.{{ELSE}}There is no database to split across the two shares.{{ENDIF}}

1. **Canary — 10 %:**

   ```bash
   cd terraform/
   sed -i.bak 's/^cutover_weight *=.*/cutover_weight = 10/' terraform.tfvars
   terraform apply -input=false
   ```

   Watch for 15–30 minutes: CloudWatch 5xx rate on the ALB/EB target group, application error tracker, `heroku logs --tail -a {{app_name}}` for the 90 % still on Heroku. Confirm sessions, logins, and any webhook callbacks work for the AWS share.
2. **Half — 50 %:** set `cutover_weight = 50` in `terraform.tfvars`, `terraform apply -input=false`. Watch for at least one full business cycle (an hour of peak traffic, or a batch window if you have one).
3. **All — 100 %:** set `cutover_weight = 100` in `terraform.tfvars`, `terraform apply -input=false`. Because the value is in the file, any later apply keeps 100.

{{ELSE}}

Cutover is **one** apply; rollback is one. There is no 10 % / 50 % canary under full cutover. {{IF has_postgres}}Heroku is in maintenance mode on Heroku Postgres while the AWS application uses the AWS database, so a split share would send part of your users to a maintenance page and, if Heroku were reopened, write to two different databases at once. {{ENDIF}}Move everything in one step{{IF has_postgres}}, inside the maintenance window that Phase 2 opened{{ENDIF}}:

1. **All — 100 %:**

   ```bash
   cd terraform/
   sed -i.bak 's/^cutover_weight *=.*/cutover_weight = 100/' terraform.tfvars
   terraform apply -input=false
   ```

   Watch for 15–30 minutes: CloudWatch 5xx rate on the ALB/EB target group, application error tracker, sessions, logins, webhook callbacks. Heroku stays in maintenance mode — it is your rollback target, not a traffic share.

{{ENDIF}}

**Apex hostnames** (a hostname that equals its zone name) move with the same `cutover_weight` as everything else: `dns.tf` holds a weighted `A` record with Heroku's current addresses and a weighted ALIAS to AWS, so there is nothing to delegate or copy at 100 % and nothing to re-create on rollback (`terraform output dns_cutover` shows `apex = true` for them). Before **each** step above, re-resolve the apex's Heroku addresses (`dig +short A <heroku DNS target>`) and update `heroku_apex_ips` in `terraform.tfvars` if they changed — Heroku's inbound addresses are not stable (Phase 1 § DNS preparation, step 4). Test weighted cutover on `www.` first.

**Verify each step:** `dig +short <hostname>` from two networks, for every hostname in the table, should return that hostname's own AWS target in roughly the weighted proportion; `terraform output dns_cutover` shows the live weights and targets.

{{ELSE}}

### DNS Cutover (your current DNS provider)

No `dns.tf` was generated ({{IF custom_domains is empty}}no custom domain was discovered{{ELSE}}{{IF has_eks}}the design runs on EKS, whose web endpoint exists only after the Phase 3 deploy{{ELSE}}{{IF dns_strategy == "route53"}}no custom hostname maps to an Elastic Beanstalk or Fargate web service{{ELSE}}you chose to keep your DNS provider{{ENDIF}}{{ENDIF}}{{ENDIF}}). Cut over by editing records at your provider:

1. For each hostname, change the record from its Heroku DNS target to **its own app's** AWS endpoint from the table above — one line per hostname, never the same target for two apps:

   ```text
   {{FOR host IN dns_hostnames}}
   {{IF host.target_kind == "alb"}}{{host.hostname}}  CNAME  <terraform output {{host.output_name}}>          (was: <heroku DNS target>){{ENDIF}}
   {{IF host.target_kind == "eb"}}{{host.hostname}}  CNAME  <terraform output {{host.output_name}}>          (was: <heroku DNS target>){{ENDIF}}
   {{IF host.target_kind == "express"}}{{host.hostname}}  CNAME  <host of terraform output {{host.output_name}}>   (was: <heroku DNS target>) — after the listener step below{{ENDIF}}
   {{IF host.target_kind == "eks"}}{{host.hostname}}  CNAME  <EXTERNAL-IP hostname of Service web in namespace {{host.heroku_app}}>  (was: <heroku DNS target>){{ENDIF}}
   {{IF host.target_kind == "none"}}{{host.hostname}}  — not routed: {{host.heroku_app}} has no web process on AWS; decide what should answer for it before cutover{{ENDIF}}
   {{ENDFOR}}
   ```

   {{IF has_express}}
   An ECS Express Mode ALB routes by **host header**, so a CNAME alone returns the ALB's default 404 for your hostname. Before changing the record for each `express` hostname, follow [Adding a custom domain to your service](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-advanced-customization.html#express-service-add-custom-domain): request an ACM certificate for the hostname and validate it at your DNS provider; in the ECS console open the Express service → **Resources** → listener rule, add the hostname as an **OR** host-header value next to the AWS-provided one; add the certificate to the ALB's HTTPS listener (**Certificates** tab). Then set the CNAME to the host part of `terraform output -raw <app_sanitized>_web_endpoint` (strip `https://`). Verify before and after: `curl -fsS --connect-to '<hostname>:443:<endpoint-host>:443' -o /dev/null -w '%{http_code}' https://<hostname>`. Express Mode does not overwrite these listener edits on later `terraform apply` runs.
   {{ENDIF}}
   {{IF has_eks}}
   The EKS Service address is known only after Phase 3 (`kubectl get svc -n <app> web -o jsonpath='{.status.loadBalancer.ingress[0].hostname}'`), so this step cannot run before the deploy. The generated Service already declares port 80 and port 443, both targeting 8080, with `service.beta.kubernetes.io/aws-load-balancer-ssl-ports: "443"`. Before any DNS change, request an ACM certificate for these hostnames, validate it at your DNS provider, set `service.beta.kubernetes.io/aws-load-balancer-ssl-cert` to that ARN on `kubernetes/<app>-web-service.yaml`, and apply the Service. Confirm the load balancer has a listener on 443 (`aws elbv2 describe-listeners --load-balancer-arn <arn>`). Then request the application hostname, and connect that request to the load balancer, so SNI and certificate validation use the name on the certificate: `curl -fsS --connect-to '<hostname>:443:<load-balancer-hostname>:443' -o /dev/null -w '%{http_code}' https://<hostname>`. A request to `https://<load-balancer-hostname>` fails hostname validation even when the certificate is valid for the application domain. The certificate annotation does not create a listener; without port 443 there is nothing for HTTPS to land on.
   {{ENDIF}}
   Apex hostnames cannot be CNAMEs: use your provider's ALIAS/ANAME record type, or move the zone to Route 53 (re-run Clarify with `dns_strategy: route53` to get `dns.tf`{{IF has_eks}} — not available for an EKS design{{ENDIF}}).
2. {{IF migration_approach == "interim_cutover_data_first"}}If your provider supports weighted or percentage routing, use it the same way as the Route 53 path (10 % → 50 % → 100 %){{IF has_postgres}} — safe, because Heroku and AWS share the AWS database since the Phase 2 handoff{{ENDIF}}. If not, this is an all-at-once switch: do it at your lowest-traffic hour and keep the Heroku record value written down.{{ELSE}}Switch every hostname in one step{{IF has_postgres}}, inside the maintenance window Phase 2 opened{{ENDIF}} — do not use weighted or percentage routing{{IF has_postgres}}: Heroku is in maintenance mode on Heroku Postgres and the AWS application writes to the AWS database, so a split share would show a maintenance page to part of your users or, with Heroku reopened, write to two databases{{ENDIF}}. Keep the Heroku record values written down for rollback.{{ENDIF}}
3. Watch `dig` from two networks until resolvers have moved (TTL 60 means ~2 minutes after propagation), then run the Phase 4 checks at the custom domain.
4. Restore TTLs to your normal value after the Phase 6 rollback window closes.

{{ENDIF}}

### After cutover

- [ ] Phase 4 checklist green again, now at the custom domain over HTTPS
- [ ] Heroku dyno load approaches zero (`heroku ps -a {{app_name}}`, request logs)
- [ ] Leave Heroku **running** for the rollback window below — do not scale to zero yet

---

## Phase 6: Rollback

Rollback is cheap only while Heroku is still running. This section is the reason Decommission comes last.

### Rollback window

Keep every Heroku dyno and add-on{{IF has_postgres}} (Heroku Postgres included — it is the failback target) and the pre-cutover database export{{ENDIF}} for **at least 72 hours** after reaching 100 % on AWS{{IF has_postgres}}{{IF migration_approach == "interim_cutover_data_first"}}, and keep the interim Heroku→AWS database path open for the same period{{ENDIF}}{{ENDIF}}. Nothing in Phase 7 (decommission) is reversible.

### Triggers — roll back when any of these holds after cutover

| Signal | Threshold | Where to look |
| --- | --- | --- |
| `{{health_check_path}}` on the custom domain | non-200 for > 2 minutes | ALB/EB target health, `curl -I https://{{app_domain}}{{health_check_path}}` |
| 5xx rate | > 2× the Heroku baseline for 10 minutes | CloudWatch `HTTPCode_Target_5XX_Count` vs Heroku's last week of `heroku logs` |
| p95 latency | > 1.5× Heroku baseline for 15 minutes | CloudWatch `TargetResponseTime` |
| A Phase 4 functional check fails on the custom domain | any | your test suite |
<!-- markdownlint-disable MD055 MD056 -->
{{IF has_postgres}}
| Per-table row counts differ between Heroku Postgres and the AWS database | any table (only meaningful while no writer is active on either side: before the handoff, or after quiescing for a failback) | `scripts/migrate-postgres.sh --verify` — read-only, runs `psql` only; exits 1 and lists the differing tables |
{{ENDIF}}
<!-- markdownlint-enable MD055 MD056 -->

### Rollback by phase — what it costs and how long it takes

{{IF has_postgres}}
The "Data at risk" column depends on one fact: **where the primary database is**. {{IF migration_approach == "interim_cutover_data_first"}}Under data-first migration the primary moves to AWS at the Phase 2 database handoff (cutover sequence step 5) and every writer — Heroku dynos and AWS compute — shares it from then on; after the handoff the AWS database is never a disposable copy.{{ELSE}}Under full cutover the primary is Heroku Postgres until the single Phase 5 flip, and the AWS database from then on; Heroku Postgres is a frozen snapshot from the moment `maintenance:on` ran.{{ENDIF}}
{{ELSE}}
This design has no PostgreSQL database. Rollback is the DNS revert below and, when you also want AWS compute stopped, scaling those services to 0. There is no database handoff and no `pg_dump`, `pg_restore`, or `migrate-postgres.sh` step.
{{ENDIF}}

| You are in… | Rollback action | Data at risk | RTO |
| --- | --- | --- | --- |
| Phase 1, before any weighted Heroku record exists in Route 53 | `terraform destroy` | none — Heroku DNS is still answered by the previous provider | minutes |
<!-- markdownlint-disable MD055 MD056 -->
{{IF has_route53_dns}}
| Phase 1, after DNS preparation (Route 53 is authoritative, weight still 0) | **Preserve the Heroku answers, then destroy the rest** (below). An unqualified `terraform destroy` deletes the weighted records that are answering for Heroku. | none if those records are preserved first | minutes |
{{ENDIF}}
{{IF has_postgres}}
| Phase 2, before the database handoff (data copied, Heroku still on Heroku Postgres) | Ignore or drop the AWS copy; `heroku maintenance:off -a {{app_name}}` if it was on | none — Heroku Postgres is still the primary | minutes |
{{ENDIF}}
{{IF migration_approach == "interim_cutover_data_first"}}
{{IF has_postgres}}
| Phase 2, after the database handoff (Heroku dynos on the AWS database) | **Database failback** (below) — the AWS database is now the primary; never drop it | writes since the handoff unless failed back | failback time (dump + restore) |
| Phase 3 (deployed, no traffic) | Scale AWS services to 0 or leave idle; Heroku keeps using the AWS database | none | none |
| Phase 5 at 10 % / 50 % | **DNS back to Heroku** (below) | none — both shares wrote to the same AWS database | TTL (60 s) + resolver drain ≈ 5 min |
| Phase 5 at 100 % | **DNS back to Heroku** (below) | none — Heroku dynos still use the AWS database through the interim path | ≈ 5 min |
| Any time you must also leave the AWS database (cost, incident, decision to stay on Heroku) | **Database failback** (below), then DNS back to Heroku | none if writers were quiesced first | failback time |
{{ELSE}}
| Phase 3 (deployed, no traffic) | Scale AWS services to 0 or leave idle | none | none |
| Phase 5 at 10 % / 50 % / 100 % | **DNS back to Heroku** (below) | none | TTL (60 s) + resolver drain ≈ 5 min |
{{ENDIF}}
{{ELSE}}
{{IF has_postgres}}
| Phase 3 (deployed, no traffic) | Scale AWS services to 0 or leave idle | none | none |
| Phase 5 at 100 % | **Database failback** (below), then **DNS back to Heroku**, then `heroku maintenance:off -a {{app_name}}` | every write made on AWS since the flip, unless failed back | failback time + ≈ 5 min DNS |
{{ELSE}}
| Phase 3 (deployed, no traffic) | Scale AWS services to 0 or leave idle | none | none |
| Phase 5 at 100 % | **DNS back to Heroku** (below), then `heroku maintenance:off -a {{app_name}}` | none — there is no database to fail back | ≈ 5 min DNS |
{{ENDIF}}
{{ENDIF}}
<!-- markdownlint-enable MD055 MD056 -->
| After decommission | **No rollback** — rebuild Heroku from scratch | all Heroku-side state | hours–days |

{{IF has_route53_dns}}

### Phase 1 rollback after Route 53 adoption

Use this only when the weighted Heroku records already exist. `dns.tf` does not create the hosted zone (`hosted_zone_ids` is an input), but those records are the live answers while Route 53 is authoritative. An unqualified `terraform destroy` deletes them, including the apex, and every hostname goes dark.

```bash
# Run from the migration directory. The subshell keeps the shell there.
( cd terraform
  # cutover_weight is still 0, so heroku and apex_heroku are the answers in service.
  # Drop both from state so destroy leaves them in the zone. Skip an address that is absent.
  terraform state list | grep -E 'aws_route53_record\.(heroku|apex_heroku)\[' | while read -r addr; do
    terraform state rm "$addr"
  done
  terraform destroy -input=false
)
```

Confirm every hostname still answers for Heroku before you stop: `dig +short <hostname>` for each CNAME, and `dig +short A <apex>` for each apex. The AWS-weighted members may be gone; the Heroku members stay in the zone.

{{ENDIF}}

### DNS back to Heroku

{{IF has_route53_dns}}

```bash
# Run from the migration directory.
( cd terraform
  sed -i.bak 's/^cutover_weight *=.*/cutover_weight = 0/' terraform.tfvars   # persist first — see below
  grep '^cutover_weight' terraform.tfvars                                      # expect: cutover_weight = 0
  terraform apply -input=false
)
```

Edit the file, do not pass `-var cutover_weight=0`: Phase 5 wrote `cutover_weight = 100` into `terraform.tfvars`, and Terraform re-reads that file on every apply. A `-var` override rolls traffic back for exactly one apply; the next ordinary `terraform apply` — typically the one you run minutes later to fix the AWS-side cause — would read 100 from the file and send all traffic back to AWS, skipping the restart below. With the value persisted, every later apply keeps traffic on Heroku until you deliberately raise it again.

That single apply returns every hostname — apex included — to Heroku: both weighted members stay in the zone (the AWS record at weight 0), so nothing is deleted, Route 53 keeps answering authoritatively for the apex, and rolling forward later is the same edit with a higher number. Before the apply, re-resolve the apex's Heroku addresses (`dig +short A <heroku DNS target>`) and update `heroku_apex_ips` in `terraform.tfvars` if they moved; the `heroku` apex member is only as good as those addresses.

{{IF has_beanstalk}}
Do not use this plain apply during a database failback while Elastic Beanstalk is in the design. That procedure sets `writers_quiesced = true` and moves the weights with `aws route53 change-resource-record-sets`. `aws_route53_record.aws` reads the environment CNAME, so `-target` on the records still plans `aws_elastic_beanstalk_environment`, and applying it restores a non-zero size. Do not apply a saved plan that changes that environment. The weight still lives only in `terraform.tfvars`.
{{ENDIF}}

{{ELSE}}

At your DNS provider, set each hostname back to its Heroku DNS target (the value you wrote down before cutover; `heroku domains -a {{app_name}}` shows it). With TTL 60 the change takes effect within about two minutes.

{{ENDIF}}

{{IF has_postgres}}

{{IF migration_approach == "full_cutover"}}
Do **not** run `heroku maintenance:off` before the database failback below has finished: reopening Heroku on a Heroku Postgres that is missing the AWS-side writes discards them silently.
{{ENDIF}}

### Where the primary database is, and how to fail it back

{{IF migration_approach == "interim_cutover_data_first"}}

Since the Phase 2 database handoff, the **AWS database is the single primary**: Heroku dynos reach it over the interim path and AWS compute reaches it inside the VPC. Heroku Postgres is a frozen snapshot from before the handoff. Consequences:

- A DNS rollback at any weight moves no data and needs no database work — both shares were writing to the same database.
- Never drop the AWS database as "the copy": after the handoff it is the live primary, and dropping it deletes every write since the handoff.
- Keep the interim path open (`interim_heroku_ingress_cidrs`, `interim_db_public_access`) and the Heroku Postgres add-on attached-but-idle until the rollback window closes (Interim Database Exposure Step 4; Phase 7). Closing the path is what makes a rollback impossible.

You only need the **database failback** below if you decide to leave the AWS database as well (not just AWS compute).

{{ELSE}}

Until the Phase 5 flip the primary is Heroku Postgres, frozen under `maintenance:on` since Phase 2. After the flip the **AWS database is the primary** and Heroku Postgres is missing every write made since. Rolling DNS back without the failback below silently discards those writes. There is no "accept the gap" shortcut here: either fail the database back, or keep traffic on AWS.

{{ENDIF}}

**Database failback — a full replacement, never a delta merge.** Loading only table data into a database that already holds rows is not a synchronisation: it duplicates or collides on every table that both sides touched. Stop every writer, confirm nothing is still writing, take a complete copy of the current primary, and replace the Heroku side. Heroku Postgres will not accept dropping the database. A restore that only drops objects present in the dump leaves behind a table that exists on Heroku but was removed on AWS, so reset the schema first and stop if restore fails.

1. **Quiesce every writer, and leave them stopped across later applies.** Nothing may write to either database until step 6. `heroku maintenance:on` does not stop worker dynos or Heroku Scheduler one-offs.

   ```bash
   heroku maintenance:on -a {{app_name}}
   # Record the formation, then scale every process type that line prints. Step 6 restores it.
   # A missing type makes ps:scale fail.
   heroku ps:scale -a {{app_name}} | tee heroku-formation-before-failback.txt
   heroku ps:scale web=0 -a {{app_name}}      # repeat once per printed type: worker=0, clock=0, ...
   heroku ps -a {{app_name}}                  # must list no web, worker, clock, or run dynos
   ```

   If the app has the Heroku Scheduler add-on, write down each job's command and schedule, then open it (`heroku addons:open scheduler -a {{app_name}}`) and turn every job off. Step 6 turns those jobs back on. A Scheduler one-off writes during the dump, and `maintenance:on` does not stop it.

   Run the rest of this step from the migration directory. `set -e` stops the block on the first failing command. `kubernetes/` is a sibling of `terraform/`, so the EKS edits stay outside the Terraform subshell.

   ```bash
   set -euo pipefail
   # Persist before any apply. Fargate desired_count is `var.writers_quiesced ? 0 : <formation quantity>`,
   # and an Express Mode service's scaling_target.min_task_count is `var.writers_quiesced ? 0 : …`,
   # so a later apply keeps those services at 0.
   # Leave this true until the next intentional handoff.
   # The assignment is in terraform.tfvars.example for every design, including external DNS and EKS.
   sed -i.bak 's/^writers_quiesced *=.*/writers_quiesced = true/' terraform/terraform.tfvars
   grep -q '^writers_quiesced *= *true$' terraform/terraform.tfvars
   {{IF has_fargate}}
   {{IF has_beanstalk}}
   # A full apply would also restore the Beanstalk environment. Target only ECS services —
   # standard (aws_ecs_service) and Express Mode (aws_ecs_express_gateway_service) alike.
   # The pipe would hide `targets` in a subshell, so read it with process substitution.
   ( cd terraform
     targets=()
     while read -r addr; do
       targets+=("-target=$addr")
     done < <(terraform state list | grep -E '^aws_ecs(_express_gateway)?_service\.')
     if [ "${#targets[@]}" -eq 0 ]; then
       echo "No aws_ecs_service / aws_ecs_express_gateway_service in state — do not apply; a full apply would start Beanstalk writers" >&2
       exit 1
     fi
     terraform apply -input=false "${targets[@]}"
   )
   {{ELSE}}
   ( cd terraform && terraform apply -input=false )
   {{ENDIF}}
   {{IF has_express}}
   # Express Mode: the apply above sets min_task_count to 0 and (wait_for_steady_state = true) returns
   # once the service is steady — but confirm the stop and suspend Application Auto Scaling for the
   # whole handoff, so neither a still-draining task nor a scale-out can write after the check.
   # Express scaling is an Application Auto Scaling scalable target on ecs:service:DesiredCount
   # (https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html, "Application scaling target defaults").
   # One block per Express web app:
   SVC_ARN=$(terraform -chdir=terraform output -raw <app_sanitized>_web_service_arn)
   CLUSTER=$(echo "$SVC_ARN" | cut -d/ -f2); SVC=$(echo "$SVC_ARN" | cut -d/ -f3)
   aws application-autoscaling register-scalable-target --service-namespace ecs \
     --scalable-dimension ecs:service:DesiredCount --resource-id "service/$CLUSTER/$SVC" \
     --suspended-state DynamicScalingInSuspended=true,DynamicScalingOutSuspended=true,ScheduledScalingSuspended=true \
     --region {{target_region}}
   until [ "$(aws ecs describe-services --cluster "$CLUSTER" --services "$SVC" --region {{target_region}} \
     --query 'services[0].[runningCount,pendingCount]' --output text | tr -s '\t' '+' )" = "0+0" ]; do sleep 10; done
   # Step 6 (or the next intentional handoff) re-registers the target with every *Suspended=false.
   {{ENDIF}}
   {{ENDIF}}
   {{IF has_beanstalk}}
   # MinSize cannot be 0 through `elasticbeanstalk update-environment` (the option accepts 1–10000).
   # Drain the environment's Auto Scaling group directly. Do not apply
   # aws_elastic_beanstalk_environment again until the next intentional handoff.
   ENV_ID=$(aws elasticbeanstalk describe-environments --environment-names <env> --region {{target_region}} \
     --query 'Environments[0].EnvironmentId' --output text)
   ASG=$(aws elasticbeanstalk describe-environment-resources --environment-id "$ENV_ID" --region {{target_region}} \
     --query 'EnvironmentResources.AutoScalingGroups[0].Name' --output text)
   aws autoscaling update-auto-scaling-group --auto-scaling-group-name "$ASG" \
     --min-size 0 --max-size 0 --desired-capacity 0 --region {{target_region}}
   test "$(aws autoscaling describe-auto-scaling-groups --auto-scaling-group-names "$ASG" --region {{target_region}} \
     --query 'AutoScalingGroups[0].DesiredCapacity' --output text)" = "0"
   # Repeat for every Elastic Beanstalk environment, workers included. Do not dump until this is 0.
   {{ENDIF}}
   {{IF has_eks}}
   # `kubectl scale` is undone by the next `kubectl apply` of the generated Deployment.
   # Write replicas: 0 into each Deployment file, then apply those files.
   # The files are kubernetes/ next to terraform/, not terraform/kubernetes/.
   sed -i.bak 's/^  replicas:.*/  replicas: 0/' kubernetes/*-deployment.yaml
   kubectl apply -f kubernetes/
   kubectl get deploy -A    # every app Deployment must show 0/0
   {{ENDIF}}
   ```

   Read both passwords into shell variables, each block on its own (`read -s` takes the terminal; a shell without bracketed paste stops a pasted block at it). Steps 1–3 run in this shell; step 3 `unset`s them.

   ```bash
   printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
   ```

   ```bash
   printf 'Heroku Postgres password: '; read -rs SOURCE_DB_PASSWORD; echo
   ```

   Confirm the AWS database has no application session before the dump, including idle ones. A draining task whose connection is `idle` can still issue a write after a check that skips that state. Repeat until the query returns zero rows. `rdsadmin` is the only excluded role.

   ```bash
   PGPASSWORD="$TARGET_DB_PASSWORD" psql -h {{TARGET_DB_HOST}} -p {{TARGET_DB_PORT}} \
     -U {{TARGET_DB_USER}} -d {{TARGET_DB_NAME}} -v ON_ERROR_STOP=1 -c \
     "SELECT pid, usename, application_name, state FROM pg_stat_activity WHERE pid <> pg_backend_pid() AND backend_type = 'client backend' AND usename IS DISTINCT FROM 'rdsadmin';"
   ```

2. **Dump the current primary (the AWS database) completely.** Do not dump while the query above still returns rows.

   ```bash
   PGPASSWORD="$TARGET_DB_PASSWORD" pg_dump -h {{TARGET_DB_HOST}} -p {{TARGET_DB_PORT}} -U {{TARGET_DB_USER}} -d {{TARGET_DB_NAME}} -Fc --no-owner --no-acl -f aws_failback_$(date +%Y%m%d_%H%M%S).dump
   ```

3. **Replace the contents of Heroku Postgres.** Dropping the database is not available. Reset `public`, then restore, and stop on the first error. Do not continue to DNS or `maintenance:off` if either command exits non-zero — a table that existed only on Heroku would otherwise survive next to the restored copy.

   ```bash
   PGPASSWORD="$SOURCE_DB_PASSWORD" psql -h {{SOURCE_DB_HOST}} -p {{SOURCE_DB_PORT}} \
     -U {{SOURCE_DB_USER}} -d {{SOURCE_DB_NAME}} -v ON_ERROR_STOP=1 \
     -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"
   PGPASSWORD="$SOURCE_DB_PASSWORD" pg_restore -h {{SOURCE_DB_HOST}} -p {{SOURCE_DB_PORT}} \
     -U {{SOURCE_DB_USER}} -d {{SOURCE_DB_NAME}} --exit-on-error --no-owner --no-acl aws_failback_*.dump
   unset SOURCE_DB_PASSWORD TARGET_DB_PASSWORD
   ```

4. **Verify, read-only:** `./scripts/migrate-postgres.sh --verify` — both sides are quiesced, so the per-table counts must match exactly. A non-zero exit stops the procedure.
{{IF migration_approach == "interim_cutover_data_first"}}
5. **Re-attach Heroku Postgres as `DATABASE`** so `DATABASE_URL` points back at it (use the add-on name you recorded at the handoff; it is still attached as `HEROKU_POSTGRESQL_LEGACY`). Remove the plain `DATABASE_URL` config var first so the attachment can own that name again:

   ```bash
   heroku config:unset DATABASE_URL -a {{app_name}}
   heroku addons:attach <heroku-postgres-addon-name> --as DATABASE -a {{app_name}}
   heroku config:get DATABASE_URL -a {{app_name}} | sed -E 's#://[^@]*@#://<credentials>@#'   # must show a Heroku Postgres host
   # Optional, once DATABASE is attached again (never before — it would be the last attachment):
   # heroku addons:detach HEROKU_POSTGRESQL_LEGACY -a {{app_name}}
   ```

{{ELSE}}
5. Heroku was never repointed: `DATABASE_URL` still names Heroku Postgres. Nothing to re-attach.
{{ENDIF}}
6. **Restore the Heroku formation recorded in step 1, confirm web is ready, send DNS back to Heroku, then — and only then — `heroku maintenance:off`.** Leave `writers_quiesced = true` on AWS until the next intentional handoff.{{IF has_express}} Leave each Express service's Application Auto Scaling target suspended as well; the next intentional handoff re-registers it with `DynamicScalingInSuspended=false,DynamicScalingOutSuspended=false,ScheduledScalingSuspended=false` after `writers_quiesced` goes back to `false`.{{ENDIF}} Turn the Scheduler jobs step 1 wrote down back on. Scale back to `heroku-formation-before-failback.txt`. `heroku ps` must show the web dynos at that quantity, and the health path must answer, before maintenance comes off.

   ```bash
   heroku ps:scale <web=N worker=N ... from heroku-formation-before-failback.txt> -a {{app_name}}
   heroku ps -a {{app_name}}    # web is up at the recorded quantity
   curl -fsS -o /dev/null -w '%{http_code}\n' "https://{{app_name}}.herokuapp.com{{health_check_path}}"
   ```

   {{IF has_route53_dns}}
   {{IF has_beanstalk}}
   Persist `cutover_weight = 0` in `terraform/terraform.tfvars`. Do not `terraform apply -target` the Route 53 records: `aws_route53_record.aws` reads `aws_elastic_beanstalk_environment.*.cname`, so that plan includes the environment whenever one is pending, and applying it starts writers. Change only the weights, with the Route 53 API, then refuse a saved plan that touches the environment:

   ```bash
   set -euo pipefail
   sed -i.bak 's/^cutover_weight *=.*/cutover_weight = 0/' terraform/terraform.tfvars
   grep -q '^cutover_weight *= *0$' terraform/terraform.tfvars
   # List the weighted sets, then UPSERT each one with the same name, type, TTL, and
   # records. Set Weight to 0 on the AWS member and 100 on the Heroku member.
   aws route53 list-resource-record-sets --hosted-zone-id <ZONE_ID> \
     --query "ResourceRecordSets[?SetIdentifier!=null]"
   aws route53 change-resource-record-sets --hosted-zone-id <ZONE_ID> --change-batch file://failback-weights.json
   ( cd terraform && terraform plan -out=failback.tfplan )
   # Do not apply when the plan changes aws_elastic_beanstalk_environment.
   ( cd terraform && terraform show failback.tfplan ) | grep -q 'aws_elastic_beanstalk_environment' \
     && { echo "Plan changes the Beanstalk environment — do not apply it" >&2; exit 1; }
   ```

   {{ELSE}}
   Persist `cutover_weight = 0` in `terraform/terraform.tfvars` and run the plain apply in "DNS back to Heroku". Fargate stays at 0 because `writers_quiesced` is still true.
   {{ENDIF}}
   {{ELSE}}
   At your DNS provider, set each hostname back to its Heroku DNS target. Do not run a full `terraform apply` of an Elastic Beanstalk environment while `writers_quiesced` is true.
   {{ENDIF}}

   Only after DNS answers for Heroku and the health check above succeeded:

   ```bash
   heroku maintenance:off -a {{app_name}}
   ```

{{ENDIF}}

### After a rollback

- Keep AWS resources provisioned; fix the cause{{IF has_route53_dns}} (`terraform.tfvars` still says `cutover_weight = 0`, so a later apply keeps traffic on Heroku){{ENDIF}}{{IF has_postgres}}. If the failback set `writers_quiesced = true`, leave it true until the next intentional handoff{{IF has_beanstalk}}, and do not apply `aws_elastic_beanstalk_environment` while it is true{{ENDIF}}{{ENDIF}}; re-run Phase 4 at the direct endpoint; restart Phase 5 {{IF has_route53_dns}}by editing `terraform.tfvars` again{{ELSE}}at your DNS provider{{ENDIF}} — {{IF has_postgres}}{{IF migration_approach == "interim_cutover_data_first"}}from 10 % (if you also failed the database back, redo the Phase 2 handoff first: the AWS database is stale){{ELSE}}a fresh maintenance window, Phase 2 steps 1–4 again (Heroku Postgres has new writes), then the single 100 % step{{ENDIF}}{{ELSE}}from the same cutover step you rolled back{{ENDIF}}.
- Record what tripped and what you changed in `ROLLBACK-NOTES.md` next to this guide — the next cutover attempt should start from that.

---

## Phase 7: Decommission Heroku

### Post-Migration Lockdown

Once your application is fully running on AWS (no longer connecting from Heroku):

- [ ] **Disable public access on RDS/Aurora:** Confirm the database reports "Not publicly accessible"
- [ ] **Restrict security groups:** Ensure no `0.0.0.0/0` inbound rules remain; allow only VPC-internal traffic on database ports
- [ ] **Verify backups:** Confirm automated backups are enabled with appropriate retention
- [ ] **Confirm private connectivity:** Application connects to the database via private VPC networking (not public endpoint)

{{IF migration_approach == "interim_cutover_data_first"}}

- [ ] **Close the interim access path in Terraform — only now, after the 72-hour rollback window:** reset `interim_heroku_ingress_cidrs = []` and `interim_db_public_access = false`, `terraform apply`, then delete the interim ingress block — full procedure in "Interim Database Exposure" Step 4 above. Heroku dynos used this path to reach the AWS database (the primary since the Phase 2 handoff); closing it earlier would have made a Phase 6 rollback impossible

{{ENDIF}}

### Decommission Heroku Resources

Only after the Phase 6 rollback window (72 hours at 100 % on AWS with no trigger fired):

1. Scale Heroku dynos to 0:

   ```bash
   heroku ps:scale web=0 worker=0 -a {{app_name}}
   ```

2. Disable Heroku maintenance mode (if still on):

   ```bash
   heroku maintenance:off -a {{app_name}}
   ```

3. Remove add-ons and delete app when confident:

   ```bash
   heroku addons:destroy --confirm {{app_name}} <addon_name>
   heroku apps:destroy --confirm {{app_name}}
   ```

---

## Day-to-day commands: Heroku → AWS

What your developers type every week, and what it becomes. Every row is the same
capability with a different command; nothing here needs to be built. Names are filled
in for `{{app_name}}` — repeat per app, and render each table only for the compute
target that runs one of this app's process types.

Three rows depend on where Phase 3 put each config var. `config:set` on the wrong store
changes a value the application never reads, so check the reference first: in
`terraform/beanstalk.tf` the `aws:elasticbeanstalk:application:environmentsecrets`
settings (one per sensitive var, value = the Secrets Manager secret ARN or the SSM
parameter ARN) and the `aws:elasticbeanstalk:application:environment` settings (plain
values); in `terraform/compute.tf` the container definition's `environment[]` (plain values)
and any `secrets[]` entries (`valueFrom` ARN) you added in Phase 3 — the generated task
definition emits none. `<secret-arn>` and `<parameter-name>` below are those identifiers.
A key that no setting or `secrets[]` entry references is never read, whatever its value,
so adding a key is a Terraform change, not a CLI call. The Elastic Beanstalk instance role
reads only `secret:{{PROJECT_NAME}}/*` and `parameter/{{PROJECT_NAME}}/*`, so new secrets
and parameters go under that prefix.

{{IF has_beanstalk}}

Elastic Beanstalk runs one environment per process type:{{FOR proc IN eb_processes}} `{{proc.process_type}}` → `{{proc.environment_name}}`;{{ENDFOR}} app-wide actions (restart, config change, rollback) run once per environment, so they loop over `{{EB_ENVIRONMENT_NAMES}}`.

<!-- markdownlint-disable MD055 MD056 -->

| Heroku | AWS (Elastic Beanstalk) |
| --- | --- |
{{FOR proc IN eb_processes}}
| `heroku logs --tail --dyno {{proc.process_type}} -a {{app_name}}` | `aws logs tail /aws/elasticbeanstalk/{{proc.environment_name}}/var/log/eb-docker/containers/eb-current-app/stdouterr.log --follow` (`beanstalk.tf` streams this group with `aws:elasticbeanstalk:cloudwatch:logs` `StreamLogs=true`) |
{{ENDFOR}}
| `heroku run bash -a {{app_name}}` | `aws ssm start-session --target $(aws elasticbeanstalk describe-environment-resources --environment-name {{EB_RUN_ENVIRONMENT}} --query 'EnvironmentResources.Instances[0].Id' --output text)` then `sudo docker exec -it $(sudo docker ps -q) /bin/sh` (needs the Session Manager plugin locally; `beanstalk.tf` gives the instance role an inline Session Manager policy limited to `ssm:UpdateInstanceInformation` and the four `ssmmessages` channel actions, so it adds no parameter reads). `eb ssh` does not work here: the environment has no EC2 key pair and no :22 ingress. Use `/bin/sh`: the Alpine image patterns in Phase 1 (`node:20-alpine`, `alpine`) have no `bash`; `bash` works only when your Dockerfile installs it |
| `heroku run rake db:migrate -a {{app_name}}` (one-off task) | The same `aws ssm start-session` as above, then `sudo docker exec $(sudo docker ps -q) <command>`; for repeatable jobs prefer a scheduled EventBridge target or an ECS one-off task |
| `heroku config -a {{app_name}}` | Plain values: `aws elasticbeanstalk describe-configuration-settings --application-name {{EB_APPLICATION}} --environment-name {{EB_RUN_ENVIRONMENT}} --query "ConfigurationSettings[0].OptionSettings[?Namespace=='aws:elasticbeanstalk:application:environment'].[OptionName,Value]" --output table`. Secret references: the same query with `environmentsecrets` lists `KEY` → ARN; resolve each with the `config:get` row |
| `heroku config:get KEY -a {{app_name}}` | Plain value: the `heroku config` query filtered with `?OptionName=='KEY'`. Secrets Manager: `aws secretsmanager get-secret-value --secret-id <secret-arn> --query SecretString --output text`. SSM: `aws ssm get-parameter --name <parameter-name> --with-decryption --query Parameter.Value --output text` |
| `heroku config:set KEY=value -a {{app_name}}` (existing key) | Plain value: edit the `aws:elasticbeanstalk:application:environment` setting in `terraform/beanstalk.tf` and `terraform apply` (EB restarts the app; a CLI `update-environment --option-settings Namespace=aws:elasticbeanstalk:application:environment,OptionName=KEY,Value='value'` works too, but the next apply reverts it). Secrets Manager: `aws secretsmanager put-secret-value --secret-id <secret-arn> --secret-string 'value'`. SSM: `aws ssm put-parameter --name <parameter-name> --type SecureString --value 'value' --overwrite`. After either store changes, refetch: `for env in {{EB_ENVIRONMENT_NAMES}}; do aws elasticbeanstalk restart-app-server --environment-name $env; done` (EB reads secrets only at bootstrap and on restart/update) |
| `heroku config:set NEW_KEY=value -a {{app_name}}` (new key) | A `put-parameter` or `create-secret` alone is a silent no-op: EB injects only the keys named in `environmentsecrets`, and the instance role reads only `parameter/{{PROJECT_NAME}}/*` and `secret:{{PROJECT_NAME}}/*`. Plain value: add an `aws:elasticbeanstalk:application:environment` setting for `NEW_KEY` in `terraform/beanstalk.tf`, then `terraform apply`. Secret: `aws ssm put-parameter --name /{{PROJECT_NAME}}/NEW_KEY --type SecureString --value 'value'` (or `aws secretsmanager create-secret --name {{PROJECT_NAME}}/NEW_KEY --secret-string 'value'`), add an `aws:elasticbeanstalk:application:environmentsecrets` setting `NEW_KEY` = that ARN in `terraform/beanstalk.tf`, then `terraform apply` |
| `heroku ps -a {{app_name}}` | `aws elasticbeanstalk describe-environments --application-name {{EB_APPLICATION}} --query 'Environments[].[EnvironmentName,Status,Health]' --output table` (`describe-environment-health` needs enhanced health reporting; the generated environments use the default basic `SystemType`) |
{{FOR proc IN eb_processes}}
| `heroku ps:scale {{proc.process_type}}=3 -a {{app_name}}` | {{IF proc.process_type == "web"}}`aws elasticbeanstalk update-environment --environment-name {{proc.environment_name}} --option-settings Namespace=aws:autoscaling:asg,OptionName=MinSize,Value=3 Namespace=aws:autoscaling:asg,OptionName=MaxSize,Value=3` — temporary: MinSize/MaxSize are Terraform-managed, so the next `terraform apply` reverts this. For a persistent change edit `eb_min_instances_*` / `eb_max_instances_*` in `terraform/terraform.tfvars` and apply. Never scale or restart while `writers_quiesced = true` (Phase 6 drained this environment on purpose){{ELSE}}not applicable: `{{proc.environment_name}}` is a SingleInstance environment (one `{{proc.process_type}}` process). A count above 1 is what Design routes to Fargate; change the formation and re-run Design rather than scaling here{{ENDIF}} |
{{ENDFOR}}
| `heroku restart -a {{app_name}}` | `for env in {{EB_ENVIRONMENT_NAMES}}; do aws elasticbeanstalk restart-app-server --environment-name $env; done` (not while `writers_quiesced = true`) |
| `heroku releases -a {{app_name}}` | `aws elasticbeanstalk describe-application-versions --application-name {{EB_APPLICATION}} --query 'ApplicationVersions[].[VersionLabel,DateCreated]' --output table`{{IF app_containerization_method == "cnb_heroku_builder"}} Each deploy registers one label per process type, `<base>-<process_type>` (for example `<base>-web` and `<base>-worker`), so the shared `<base>` is what identifies one release{{ENDIF}} |
| `heroku rollback -a {{app_name}}` | {{IF app_containerization_method == "cnb_heroku_builder"}}Each environment runs its own process, so each needs its own label: take the previous `<base>` from the `releases` row, then `for proc in {{EB_PROCESS_TYPES}}; do aws elasticbeanstalk update-environment --application-name {{EB_APPLICATION}} --environment-name {{EB_APPLICATION}}-$proc --version-label <previous base>-$proc; done`. Never give one label to every environment: the `-web` bundle starts `/cnb/process/web` in whatever environment receives it, so a worker or clock environment would run the web process{{ELSE}}`for env in {{EB_ENVIRONMENT_NAMES}}; do aws elasticbeanstalk update-environment --application-name {{EB_APPLICATION}} --environment-name $env --version-label <previous label>; done`{{ENDIF}} |
{{IF app_has_eb_web}}
| `heroku maintenance:on -a {{app_name}}` | `beanstalk.tf` sets `LoadBalancerType=application` on every web environment (the EB default is a Classic Load Balancer, which has no listener actions and no WAF; the type is settable only at creation). EB leaves its default HTTP listener on 80 forwarding to the app next to the HTTPS listener on 443, so switch **every** forwarding listener, not one. Find the load balancer: for an ALB-type environment `describe-environment-resources` reports the load balancer's **ARN** in the `Name` field, so use it directly: `lb_arn=$(aws elasticbeanstalk describe-environment-resources --environment-name {{EB_RUN_ENVIRONMENT}} --query 'EnvironmentResources.LoadBalancers[0].Name' --output text)`. `maintenance:on` saves each forwarding listener's actions, then replaces them: `for l in $(aws elbv2 describe-listeners --load-balancer-arn "$lb_arn" --query "Listeners[?DefaultActions[0].Type=='forward'].ListenerArn" --output text); do aws elbv2 describe-listeners --listener-arns "$l" --query 'Listeners[0].DefaultActions' > "maint-$(basename "$l").json"; aws elbv2 modify-listener --listener-arn "$l" --default-actions Type=fixed-response,FixedResponseConfig='{StatusCode=503,ContentType=text/plain,MessageBody="Maintenance"}'; done`. `maintenance:off` restores each from its saved file: `for l in $(aws elbv2 describe-listeners --load-balancer-arn "$lb_arn" --query "Listeners[?DefaultActions[0].Type=='fixed-response'].ListenerArn" --output text); do f="maint-$(basename "$l").json"; [ -f "$f" ] && aws elbv2 modify-listener --listener-arn "$l" --default-actions "file://$f"; done` (keep the `maint-*.json` files until then; a listener that redirects is left alone) |
{{ENDIF}}
{{IF has_postgres}}
| `heroku pg:psql -a {{app_name}}` | Two hosts: the session role cannot read the secret (the EB instance role reads only `secret:{{PROJECT_NAME}}/*`, and `{{DB_CREDENTIALS_SECRET}}` sits outside that prefix), so read it on your workstation with your own AWS CLI credentials: `creds=$(aws secretsmanager get-secret-value --secret-id {{DB_CREDENTIALS_SECRET}} --query SecretString --output text)` then `jq -rn --argjson c "$creds" '$c.username, $c.password'`. Then from a host inside the VPC (the `run bash` SSM session above), first fetch the RDS CA bundle onto that host (the Heroku-side copy from the data-first TLS step is not there, and full cutover never makes one): `curl -fsSo /tmp/rds-global-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem` (install `curl` or fetch it elsewhere and copy it in if the image lacks it), then `psql "postgres://<username>@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=verify-full&sslrootcert=/tmp/rds-global-bundle.pem"` and type the password at the prompt (it never enters the session's shell history). `{{DB_CREDENTIALS_SECRET}}` holds JSON `{username,password}` and is the only secret Terraform creates (with RDS Proxy); without RDS Proxy there is no secret to read: the same pair is `db_username` / `db_password` in `terraform/terraform.tfvars`. `{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}` is the database endpoint from `terraform output` (`rds_endpoint`, or the Aurora cluster writer endpoint) |
| `heroku pg:info` / `pg:backups:capture` | {{IF postgres_engine == "aurora"}}`aws rds describe-db-clusters --db-cluster-identifier {{DB_CLUSTER_IDENTIFIER}}` / `aws rds create-db-cluster-snapshot --db-cluster-identifier {{DB_CLUSTER_IDENTIFIER}} --db-cluster-snapshot-identifier manual-$(date +%Y%m%d)` (Aurora snapshots are cluster-level; `create-db-snapshot` does not apply){{ELSE}}`aws rds describe-db-instances --db-instance-identifier {{DB_INSTANCE_IDENTIFIER}}` / `aws rds create-db-snapshot --db-instance-identifier {{DB_INSTANCE_IDENTIFIER}} --db-snapshot-identifier manual-$(date +%Y%m%d)`{{ENDIF}} |
{{ENDIF}}
| `heroku addons -a {{app_name}}` | `terraform state list` in `terraform/` — every former add-on is a resource there |
{{IF app_has_eb_web}}
| `heroku open -a {{app_name}}` | {{IF has_route53_dns}}`open https://{{APP_HTTPS_HOSTNAME}}` — the HTTPS listener in `beanstalk.tf` carries the certificate for your custom domains, not for the EB CNAME, so `https://{{EB_ENVIRONMENT_URL}}` fails certificate verification{{ELSE}}`open http://{{EB_ENVIRONMENT_URL}}` — the generated environment serves plain HTTP (no HTTPS listener is emitted without Route 53 DNS); after cutover, `open https://{{APP_HTTPS_HOSTNAME}}` through your own TLS termination{{ENDIF}} |
{{ENDIF}}

<!-- markdownlint-enable MD055 MD056 -->

{{ENDIF}}
{{IF has_fargate}}

Fargate runs one service per process type:{{FOR proc IN fargate_processes}} `{{proc.process_type}}` → service and task family `{{proc.service_name}}`, container `{{proc.process_type}}`, log group `{{proc.log_group}}`;{{ENDFOR}} app-wide actions (restart, config change, rollback) loop over `{{FARGATE_SERVICE_NAMES}}`.

<!-- markdownlint-disable MD055 MD056 -->

| Heroku | AWS (ECS Fargate) |
| --- | --- |
{{FOR proc IN fargate_processes}}
| `heroku logs --tail --dyno {{proc.process_type}} -a {{app_name}}` | `aws logs tail {{proc.log_group}} --follow` |
{{ENDFOR}}
| `heroku run bash -a {{app_name}}` | `aws ecs execute-command --cluster {{ECS_CLUSTER}} --task $(aws ecs list-tasks --cluster {{ECS_CLUSTER}} --service-name {{FARGATE_RUN_SERVICE}} --query 'taskArns[0]' --output text) --container {{FARGATE_RUN_PROCESS}} --interactive --command /bin/sh` (ECS Exec is enabled on the generated services; needs the Session Manager plugin locally). Use `/bin/sh`: the Alpine image patterns in Phase 1 have no `bash`; `bash` works only when your Dockerfile installs it |
| `heroku run rake db:migrate -a {{app_name}}` (one-off task) | `aws ecs run-task --cluster {{ECS_CLUSTER}} --launch-type FARGATE --task-definition {{FARGATE_RUN_SERVICE}} --network-configuration "awsvpcConfiguration={subnets=[...],securityGroups=[...]}" --overrides '{"containerOverrides":[{"name":"{{FARGATE_RUN_PROCESS}}","command":["rake","db:migrate"]}]}'` |
| `heroku config -a {{app_name}}` | `aws ecs describe-task-definition --task-definition {{FARGATE_RUN_SERVICE}} --query 'taskDefinition.containerDefinitions[0].[environment,secrets]'` — `environment` holds plain values, `secrets` holds `KEY` → `valueFrom` ARN; resolve each with the `config:get` row |
| `heroku config:get KEY -a {{app_name}}` | Plain value: in the `environment` list above. Secrets Manager: `aws secretsmanager get-secret-value --secret-id <secret-arn> --query SecretString --output text`. SSM: `aws ssm get-parameter --name <parameter-name> --with-decryption --query Parameter.Value --output text` |
| `heroku config:set KEY=value -a {{app_name}}` (existing key) | Plain value: edit the `environment` entry in `terraform/compute.tf` and `terraform apply` (a new task revision rolls out). Secrets Manager: `aws secretsmanager put-secret-value --secret-id <secret-arn> --secret-string 'value'`. SSM: `aws ssm put-parameter --name <parameter-name> --type SecureString --value 'value' --overwrite`. After either store changes: `for svc in {{FARGATE_SERVICE_NAMES}}; do aws ecs update-service --cluster {{ECS_CLUSTER}} --service $svc --force-new-deployment; done` (tasks read secrets at start) |
| `heroku config:set NEW_KEY=value -a {{app_name}}` (new key) | A `put-parameter` or `create-secret` alone is a silent no-op: the generated task definition has no `secrets` block and the execution role carries only `AmazonECSTaskExecutionRolePolicy`, which grants no `ssm:GetParameters` / `secretsmanager:GetSecretValue`, so nothing reads the new value. Plain value: add an `environment` entry for `NEW_KEY` in `terraform/compute.tf`, then `terraform apply`. Secret: `aws ssm put-parameter --name /{{PROJECT_NAME}}/NEW_KEY --type SecureString --value 'value'` (or `aws secretsmanager create-secret --name {{PROJECT_NAME}}/NEW_KEY --secret-string 'value'`), add `secrets = [{ name = "NEW_KEY", valueFrom = "<arn>" }]` to the container definition in `terraform/compute.tf`, grant `aws_iam_role.ecs_execution` (`terraform/security.tf`) `ssm:GetParameters` / `secretsmanager:GetSecretValue` on that ARN (plus `kms:Decrypt` on the key when it is customer managed), then `terraform apply` |
| `heroku ps -a {{app_name}}` | `aws ecs describe-services --cluster {{ECS_CLUSTER}} --services {{FARGATE_SERVICE_NAMES}} --query 'services[].[serviceName,runningCount,desiredCount]' --output table` |
{{FOR proc IN fargate_processes}}
| `heroku ps:scale {{proc.process_type}}=3 -a {{app_name}}` | `aws ecs update-service --cluster {{ECS_CLUSTER}} --service {{proc.service_name}} --desired-count 3` — temporary: `desired_count` is Terraform-managed, so the next `terraform apply` reverts this. For a persistent change edit `desired_count_*` in `terraform/terraform.tfvars` (or the service's `desired_count` in `terraform/compute.tf`) and apply. Never scale or restart while `writers_quiesced = true` (the service is pinned to 0 on purpose; an apply with the flag set brings it back to 0) |
{{ENDFOR}}
| `heroku restart -a {{app_name}}` | `for svc in {{FARGATE_SERVICE_NAMES}}; do aws ecs update-service --cluster {{ECS_CLUSTER}} --service $svc --force-new-deployment; done` (not while `writers_quiesced = true`) |
| `heroku releases -a {{app_name}}` | {{IF app_containerization_method == "cnb_heroku_builder"}}`aws ecr describe-images --repository-name {{project_name}}/{{app_name}} --query 'sort_by(imageDetails,&imagePushedAt)[].[imageTags[0],imageDigest,imagePushedAt]' --output table` — Phase 3 publishes every build under its immutable commit-SHA tag, so the tag identifies a release{{ELSE}}`aws ecr describe-images --repository-name {{app_name}} --query 'sort_by(imageDetails,&imagePushedAt)[].[imageDigest,imageTags[0],imagePushedAt]' --output table` — Phase 3 pushes every build as `:latest` and redeploys with `--force-new-deployment`, so the digest, not the tag, identifies a release{{ENDIF}} |
| `heroku rollback -a {{app_name}}` | {{IF app_containerization_method == "cnb_heroku_builder"}}Tags are immutable commit SHAs, so rollback is a tag change: pick the previous tag from the `releases` row, set `image_tag_{{app_sanitized}} = "<previous tag>"` in `terraform/terraform.tfvars` (a buildpack app has no `container_image_*` variable), then `terraform apply` (a new task revision rolls out to every service in `{{FARGATE_SERVICE_NAMES}}`). Roll forward by setting the variable to the newer tag and applying again. Never set a tag that is not in the repository: the service would fail to start{{ELSE}}There is no previous tag to point at (every push overwrote `:latest`, and the task revision never changed). Roll back by digest: pick the previous `imageDigest` from the `releases` row, set each `container_image_<app>_<process_type>` in `terraform/terraform.tfvars` to `{{AWS_ACCOUNT_ID}}.dkr.ecr.{{target_region}}.amazonaws.com/{{app_name}}@<digest>`, then `terraform apply` (a new task revision rolls out to every service in `{{FARGATE_SERVICE_NAMES}}`). To roll forward again, set the variables back to `:latest` and apply, or move to immutable per-commit tags so `rollback` becomes a tag change{{ENDIF}} |
{{IF app_has_fargate_web}}
| `heroku maintenance:on -a {{app_name}}` | Point the ALB HTTPS listener at a fixed 503 response: `aws elbv2 modify-listener --listener-arn <listener-arn> --default-actions Type=fixed-response,FixedResponseConfig='{StatusCode=503,ContentType=text/plain,MessageBody="Maintenance"}'`; `maintenance:off` = restore the forward action. The listener is `aws_lb_listener.https` in `terraform/compute.tf` (`terraform state show aws_lb_listener.https`) |
{{ENDIF}}
{{IF has_postgres}}
| `heroku pg:psql -a {{app_name}}` | Two hosts: the session role cannot read the secret (the task role carries only the `ssmmessages` channel actions, and the execution role only `AmazonECSTaskExecutionRolePolicy`), so read it on your workstation with your own AWS CLI credentials: `creds=$(aws secretsmanager get-secret-value --secret-id {{DB_CREDENTIALS_SECRET}} --query SecretString --output text)` then `jq -rn --argjson c "$creds" '$c.username, $c.password'`. Then from a host inside the VPC (bastion, SSM session, or the `run bash` `ecs execute-command` above when the image ships `psql`), first fetch the RDS CA bundle onto that host (the Heroku-side copy from the data-first TLS step is not there, and full cutover never makes one): `curl -fsSo /tmp/rds-global-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem` (install `curl` or fetch it elsewhere and copy it in if the image lacks it), then `psql "postgres://<username>@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=verify-full&sslrootcert=/tmp/rds-global-bundle.pem"` and type the password at the prompt (it never enters the session's shell history). `{{DB_CREDENTIALS_SECRET}}` holds JSON `{username,password}` and is the only secret Terraform creates (with RDS Proxy); without RDS Proxy there is no secret to read: the same pair is `db_username` / `db_password` in `terraform/terraform.tfvars`. `{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}` is the database endpoint from `terraform output` (`rds_endpoint`, or the Aurora cluster writer endpoint) |
| `heroku pg:info` / `pg:backups:capture` | {{IF postgres_engine == "aurora"}}`aws rds describe-db-clusters --db-cluster-identifier {{DB_CLUSTER_IDENTIFIER}}` / `aws rds create-db-cluster-snapshot --db-cluster-identifier {{DB_CLUSTER_IDENTIFIER}} --db-cluster-snapshot-identifier manual-$(date +%Y%m%d)` (Aurora snapshots are cluster-level; `create-db-snapshot` does not apply){{ELSE}}`aws rds describe-db-instances --db-instance-identifier {{DB_INSTANCE_IDENTIFIER}}` / `aws rds create-db-snapshot --db-instance-identifier {{DB_INSTANCE_IDENTIFIER}} --db-snapshot-identifier manual-$(date +%Y%m%d)`{{ENDIF}} |
{{ENDIF}}
| `heroku addons -a {{app_name}}` | `terraform state list` in `terraform/` — every former add-on is a resource there |
{{IF app_has_fargate_web}}
| `heroku open -a {{app_name}}` | `open https://{{APP_HTTPS_HOSTNAME}}` — the ALB certificate (`dns.tf` or `var.acm_certificate_arn`) covers your custom domains, not the ALB DNS name, so `https://{{ALB_DNS_NAME}}` fails certificate verification; before DNS cutover test with `curl -sk -H "Host: {{APP_HTTPS_HOSTNAME}}" https://{{ALB_DNS_NAME}}/` |
{{ENDIF}}

<!-- markdownlint-enable MD055 MD056 -->

{{ENDIF}}

Two things have no one-line equivalent and are covered elsewhere: `git push heroku main`
(Phase 3 — the generated deploy workflow) and `heroku pipelines:promote` (not generated;
promotion between environments is a step you add to the Phase 3 deploy workflow — see the
migration report). Wrapping the rows above in
a `bin/` directory of short shell scripts named after the Heroku commands is a common
first platform-team task; the commands are stable enough to copy as-is.

{{IF deferred_addons.length > 0}}

---

## Manual Migration Items

The following add-ons could not be automatically mapped to AWS equivalents and require manual migration:

| Add-On | Plan | Provider | Reason | Recommendation |
| ------ | ---- | -------- | ------ | -------------- |

<!-- markdownlint-disable MD055 MD056 -->

{{FOR addon IN deferred_addons}}
| {{addon.addon_name}} | {{addon.addon_plan}} | {{addon.provider}} | {{addon.reason}} | {{addon.recommendation}} |
{{ENDFOR}}

<!-- markdownlint-enable MD055 MD056 -->

### Action Required

For each deferred add-on above:

1. Identify the equivalent AWS service or third-party replacement
2. Provision the replacement service manually
3. Migrate data/configuration from the Heroku add-on
4. Update application configuration to use the new service endpoint
5. Verify functionality before decommissioning the Heroku add-on

{{ENDIF}}

````
### Template Variable Resolution

Replace template variables using these sources:

| Variable | Source |
|----------|--------|
| `{{target_region}}` | `preferences.json` → `global.target_region` |
| `{{app_name}}` | First app from `heroku-resource-inventory.json`.apps[] (repeat per-app for multi-app) |
| `{{heroku_apps_comma_separated}}` | All app names from design services, comma-separated |
| `{{migration_approach}}` | `preferences.json` → `global.migration_approach` |
| `{{migration_method}}` | `preferences.json` → `data.migration_method` |
| `{{containerization_status}}` | `preferences.json` → `operational.containerization_status` |
| `{{containerization_method}}` | `preferences.json` → `operational.containerization_method`, `"dockerfile"` when absent |
| `{{EB_PROCESS_TYPES}}` | Space-separated process types with a generated EB environment for the app (never `release`); environment names are `{{EB_APPLICATION}}-<process_type>` |
| `{{project_name}}` | `var.project_name` from `terraform.tfvars` — the EB application name and the ECR repository prefix |
| `{{app_sanitized}}` | `{{app_name}}` with `-` replaced by `_` (the per-app Terraform variable suffix) |
| `{{cnb_builder_tag}}` | Step 0 `cnb_builder_tag` for the app (`22`, `24` or `26`) |
| `{{git_sha}}` | Placeholder — the commit being deployed (`git rev-parse HEAD`) |
| `{{target_exit_date}}` | `preferences.json` → `global.target_exit_date` (or "not set") |
| `{{SOURCE_DB_*}}` | Placeholder — user fills from `heroku pg:credentials:url` output |
| `{{TARGET_DB_*}}` | Placeholder — user fills from Terraform output |
| `{{SOURCE_REDIS_*}}` | Placeholder — user fills from `heroku redis:credentials` output |
| `{{TARGET_REDIS_*}}` | Placeholder — user fills from Terraform output |
| `{{SOURCE_KAFKA_*}}` | Placeholder — user fills from `heroku kafka:info` output |
| `{{TARGET_MSK_*}}` | Placeholder — user fills from Terraform output |
| `{{AWS_ACCOUNT_ID}}` | Placeholder — user fills with their AWS account ID |
| `{{ALB_DNS_NAME}}` | Placeholder — user fills from Terraform output (`alb_dns_name_<app_sanitized>`); rendered only when `has_alb` (a standard-mode Fargate web formation). Express Mode web apps use the `<app_sanitized>_web_endpoint` output instead |
| `{{EB_ENVIRONMENT_URL}}` | Elastic Beanstalk web environment CNAME output |
| `{{EB_ENVIRONMENT_NAMES}}` | Space-separated generated Elastic Beanstalk environment names for all EB process types |
| `{{PROJECT_NAME}}` | The `project_name` value written to `terraform/terraform.tfvars` (`var.project_name`); the EB instance role reads only `secret:<project_name>/*` and `parameter/<project_name>/*`, so new secrets and parameters go under this prefix |
| `{{EB_APPLICATION}}` | `name` of the generated `aws_elastic_beanstalk_application`, never the Heroku app name: `var.project_name` with one EB app, `var.project_name-<eb_app_slug>` with two or more (`generate-terraform.md` § EB name resolution) |
| `{{DB_CREDENTIALS_SECRET}}` | `name` of the generated `aws_secretsmanager_secret.db_credentials` (`${var.project_name}-${var.environment}/db-credentials`, JSON `{username,password}`); emitted with RDS Proxy |
| `{{FOR proc IN eb_processes}}` / `{{FOR proc IN fargate_processes}}` | Step 0 `eb_processes[]` / `fargate_processes[]` for the app being rendered — one table row per process type (`proc.process_type`, `proc.environment_name` / `proc.service_name`, `proc.log_group`) |
| `{{EB_RUN_ENVIRONMENT}}` | The EB environment where `heroku run` / `config` equivalents land: the app's `web` environment (its `eb_processes[]` entry's `environment_name`) when `app_has_eb_web`, else the app's first `eb_processes[]` entry |
| `{{ECS_CLUSTER}}` | `${var.project_name}-${var.environment}` — the generated ECS cluster name; service names and log groups are `<cluster>-<process_type>` and `/ecs/<cluster>/<process_type>` |
| `{{FARGATE_SERVICE_NAMES}}` | Space-separated `service_name` of every `fargate_processes[]` entry for the app |
| `{{FARGATE_RUN_SERVICE}}` / `{{FARGATE_RUN_PROCESS}}` | The service/task family and container (`process_type`) where `heroku run` / `config` equivalents land: the app's `web` entry when `app_has_fargate_web`, else its first `fargate_processes[]` entry |
| `{{DB_INSTANCE_IDENTIFIER}}` | `identifier` of the generated `aws_db_instance` (`${var.project_name}-${var.environment}-postgres`); used when `postgres_engine == "rds"` |
| `{{DB_CLUSTER_IDENTIFIER}}` | `cluster_identifier` of the generated `aws_rds_cluster` (`${var.project_name}-${var.environment}-aurora`); used when `postgres_engine == "aurora"` |
| `{{promote_pair}}` / `{{pipeline_name}}` / `{{STAGING_APP_NAME}}` | Resolved as in generate-terraform.md § `promote.yml`: true only when this app sits at `stage: "production"` in a `pipeline` resource AND the app at `stage: "staging"` (else `"development"`) in it has Elastic Beanstalk services in `aws-design.json` AND the staging and production sides resolve to different generated EB application and environment names (always true with two or more EB apps, because EB name resolution gives each app its own); that pipeline's name; that staging app |
| `{{STAGING_EB_ENVIRONMENT}}` / `{{STAGING_EB_ENVIRONMENT_NAMES}}` | Promote pair only: one generated EB environment of the staging app (`web` if present, else the first; a worker-only app has no web environment) and all of its generated EB environment names |
| `{{MSK_CLUSTER_ARN}}` | Placeholder — user fills from Terraform output |
| `{{MIGRATION_BUCKET}}` | Placeholder — user creates an S3 bucket for migration artifacts |
| `{{app_domain}}` | First hostname in `custom_domains[]` when the inventory has `domain` resources; otherwise a placeholder the user fills |
| `{{APP_HTTPS_HOSTNAME}}` | Per app: `hostname` of the first `dns_hostnames[]` entry whose `heroku_app` is the app being rendered (the `open` rows of "Day-to-day commands"); `<your-custom-domain>` placeholder when that app has no `domain` resource. Never `{{app_domain}}`, which is the first global hostname and may belong to another app |
| `{{custom_domains}}` | Comma-separated `custom_domains[]` (inventory `domain` resources' `config.hostname`) |
| `{{FOR host IN dns_hostnames}}` / `{{FOR host IN eligible_hostnames}}` | Step 0 `dns_hostnames[]` / `eligible_hostnames[]`; `host.hostname`, `host.heroku_app`, `host.target_kind` (`alb` / `express` / `eb` / `eks` / `none`), `host.output_name` (`alb_dns_name_<app_sanitized>` / `<app_sanitized>_web_endpoint` / `eb_environment_url_<app_sanitized>` / null) — one table row or record line per hostname, each with its own app's endpoint |
| `{{health_check_path}}` | `eb_health_check_path_<app_sanitized>_web` for the first Beanstalk web app; `/` for a Fargate web service (the ALB target group default) — the same path Phase 4 checks |

### Conditional Section Rules

**Strict enforcement — no empty sections:**

- Phase 1 renders "DNS preparation (Route 53) — before the first apply" exactly when `has_route53_dns`. Inside that section the order is fixed: authority check (`dig` / `get-hosted-zone`, no Terraform), then `terraform init` and filling required inputs, then existing-record conversion and `terraform import`, then zone adoption, then the apex `heroku_apex_ips` paragraph. The `terraform plan` / `terraform apply` block comes after the section. No Route 53 write is instructed before the authority check. It lists every `eligible_hostnames[]` entry.
- Phase 5 renders exactly ONE of its two DNS subsections: "DNS Cutover (Route 53, weighted)" when `has_route53_dns`, else "DNS Cutover (your current DNS provider)". Never both, never neither. The per-hostname table under "Before you move any traffic" always renders one row per `dns_hostnames[]` entry with that hostname's own app and endpoint; the manual branch renders one record line per entry (EKS and `none` entries get their own wording), and the EKS TLS note renders only when `has_eks`.
- Phase 2 "Heroku CLI Cutover Sequence" renders steps 1–4 always, and step 1 records the formation, scales every printed process type to 0, and turns Scheduler off before the export. Steps 5–7 (the database handoff, in this order: `heroku addons` → `addons:attach <add-on> --as HEROKU_POSTGRESQL_LEGACY` → `addons:detach DATABASE` → `config:set DATABASE_URL` → restore the recorded formation → confirm web answers → `maintenance:off`; no step ever detaches an add-on's last attachment) render only for `interim_cutover_data_first`, and the "Full cutover: Heroku is never repointed at AWS" paragraph only for `full_cutover`. That paragraph keeps the step 1 stop until cancellation or a finished failback. Never both.
- Phase 5 renders the 10 % → 50 % → 100 % ladder (Route 53 branch) / weighted-provider option (manual branch) only for `interim_cutover_data_first`; for `full_cutover` it renders the single 100 % step. The "different databases" reason and the "Before you move any traffic" database-state item render only when `has_postgres`.
- Phase 6 Rollback is ALWAYS rendered. "DNS back to Heroku" renders the `terraform.tfvars` edit + plain apply when `has_route53_dns`, else the provider-side revert to the Heroku DNS targets. When `has_postgres` is false the Rollback section contains no `pg_dump`, `pg_restore`, or `migrate-postgres.sh` command and no database-handoff row. When `has_postgres` is true, "Where the primary database is, and how to fail it back" renders the data-first or `full_cutover` intro per `migration_approach`, never both, followed by the database failback: quiesce every writer (Heroku maintenance plus every process type at 0 and Scheduler off, with the formation and jobs written down; Fargate through `writers_quiesced` in `terraform/terraform.tfvars`, which the example always emits, so a later apply stays at 0; Elastic Beanstalk through the Auto Scaling group, never `MinSize=0` on `update-environment`, and later applies do not apply `aws_elastic_beanstalk_environment`; EKS by writing `replicas: 0` into `kubernetes/*-deployment.yaml` from the migration directory and applying it), confirm `pg_stat_activity` has no application writer, `DROP SCHEMA public CASCADE` then `pg_restore --exit-on-error` (not `--clean --if-exists`), and stop when restore fails. Step 5 re-attaches Heroku Postgres only for data-first. Step 6 restores the recorded Heroku formation and Scheduler jobs, checks web readiness, moves DNS, and only then runs `maintenance:off`. When Elastic Beanstalk is in the design that DNS move is `aws route53 change-resource-record-sets`, and a saved plan that changes `aws_elastic_beanstalk_environment` is not applied. The rollback-by-phase table renders the approach-specific rows per `migration_approach`, and the Phase 1 Route 53 row tells the operator to `terraform state rm` the Heroku weighted records (apex and non-apex) before `terraform destroy`. The row-count trigger row renders only when `has_postgres`. Nowhere does the guide instruct dropping the AWS database after the database handoff, and no `pg_dump --data-only` "reverse sync" appears.
- When `generation-ai.json` exists (the AI track ran in this run), Phase 5 Cutover (`## Phase 5: Cutover`) states that the AI switch stays at `<rollback_plan.flag_name>=<rollback_plan.default_value>` until the Phase 4 checklist passes at the custom domain, and only then moves AI traffic by the `generation-ai.json` `migration_plan.phases`; Phase 6 Rollback (`## Phase 6: Rollback`) gives `<rollback_plan.flag_name>=<rollback_plan.default_value>` as the AI rollback step. Both values come from `generation-ai.json` and are written literally (for example `AI_PROVIDER=source`); `integration-validation.py` checks each section for that text. `integration-validation.py` reads only lines under a markdown heading: a bold item does not count, and a heading whose title names both rollback and cutover counts as Rollback only.

- If `has_postgres == false`: Omit the entire "PostgreSQL Migration" subsection under Phase 2 (heading + content)
- If `has_redis == false`: Omit the entire "Redis Migration" subsection under Phase 2 (heading + content)
- If `has_kafka == false`: Omit the entire "Kafka Migration" subsection under Phase 2 (heading + content)
- If ALL data store flags are false: Omit the entire "Phase 2: Data Migration" section and its Table of Contents entry
- If `deferred_addons.length == 0`: Omit the entire "Manual Migration Items" section and its Table of Contents entry
- "Day-to-day commands: Heroku → AWS" is ALWAYS rendered (it sits outside the `deferred_addons` guard) and renders exactly the per-target tables for which the app has an `eb_processes[]` / `fargate_processes[]` entry. Inside each table: one `logs --tail` and one `ps:scale` row per process type; the `maintenance:on` and `open` rows render only when that target runs the app's `web` process (`app_has_eb_web` / `app_has_fargate_web`), so a worker-only app and the EB-web + Fargate-worker split get no ALB or `open` row on the worker target; the `pg:psql` and `pg:info` rows render only when `has_postgres`, with the Aurora cluster-snapshot branch when `postgres_engine == "aurora"`; the `open` row uses `https://{{APP_HTTPS_HOSTNAME}}` (the rendered app's own `dns_hostnames[]` hostname, never the global first hostname) when a custom hostname is configured (`has_route53_dns`, or always for an ALB) and `http://{{EB_ENVIRONMENT_URL}}` for a default Elastic Beanstalk environment, which has no HTTPS listener; the Elastic Beanstalk `maintenance:on` row always renders the ELBv2 fixed-response procedure (the ALB ARN that `describe-environment-resources` reports → listeners), because `beanstalk.tf` sets `LoadBalancerType=application` on every web environment.
- Verification section (Phase 4) checkboxes: Only include data-store-specific checks for present data stores

---

## Step 2: Generate `README.md`

Write the README to `$MIGRATION_DIR/README.md` listing all generated artifacts.

### Template: README.md

```markdown
# Heroku-to-AWS Migration Artifacts

Generated by the heroku-to-aws migration skill on {{generation_timestamp}}.

## Overview

This directory contains all artifacts needed to migrate your Heroku application(s) to AWS.

**Source:** {{heroku_apps_comma_separated}} (Heroku)
**Target:** AWS ({{target_region}})
**Estimated Monthly Cost:** ${{estimated_monthly_total}} USD

---

## Artifact Files

| File | Purpose |
|------|---------|
| `terraform/` | Terraform configurations for all AWS infrastructure |
| `terraform/main.tf` | Provider configuration and module declarations |
| `terraform/baseline.tf` | Account-wide security baseline (contacts, CloudTrail, GuardDuty, budget alerts; Config + Security Hub when compliance declared). Opt-out steps in MIGRATION_GUIDE.md Phase 1 |
| `terraform/variables.tf` | Input variables (region, VPC, naming, baseline contact emails) |
| `terraform/outputs.tf` | Output values (endpoints, ARNs, DNS names) |
{{IF has_beanstalk}}
| `terraform/beanstalk.tf` | Elastic Beanstalk applications and environments |
{{IF eb_deploy_method == "github_actions"}}
| `.github/workflows/deploy-eb.yml` (or one `deploy-eb-<eb_app_slug>.yml` per EB app when the design has two or more) | GitHub Actions deploy workflow, one variant per app (buildpack image build via `pack` plus Dockerrun bundles for CNB apps; source bundle for apps with a Dockerfile) |
| `.github/workflows/promote.yml` | Approval-gated promote of a running version to production (`heroku pipelines:promote` equivalent) |
{{ENDIF}}
{{IF eb_deploy_method == "codepipeline"}}
| `terraform/pipeline.tf` | Optional CodePipeline source-to-EB deploy path |
{{ENDIF}}
{{ENDIF}}
{{IF has_cnb_app}}
| `terraform/ecr.tf` | One ECR repository per buildpack app for the pack-built images |
{{ENDIF}}
{{IF has_fargate}}
| `terraform/ecs.tf` | ECS/Fargate task definitions and services |
| `terraform/alb.tf` | Application Load Balancer configuration |
{{ENDIF}}
{{IF has_postgres}}
| `terraform/rds.tf` | RDS/Aurora PostgreSQL database configuration |
{{ENDIF}}
{{IF has_redis}}
| `terraform/elasticache.tf` | ElastiCache Valkey cluster configuration |
{{ENDIF}}
{{IF has_kafka}}
| `terraform/msk.tf` | Amazon MSK Kafka cluster configuration |
{{ENDIF}}
| `terraform/vpc.tf` | VPC, subnets, and networking configuration |
| `terraform/security-groups.tf` | Security group rules |
| `MIGRATION_GUIDE.md` | Step-by-step migration procedure |
| `README.md` | This file — artifact listing and quick start |
| `migration-report.html` | Stakeholder summary (costs + optional what-if scenarios); draft for review |
| `validation-report.json` | Terraform validation + policy-gate verdict (`status`, `policy_status`); reviewed at the completion gate |
{{IF has_postgres}}
| `scripts/migrate-postgres.sh` | PostgreSQL data migration script |
{{ENDIF}}
{{IF has_redis}}
| `scripts/migrate-redis.sh` | Redis data migration script |
{{ENDIF}}
{{IF generation_warnings_exist}}
| `generation-warnings.json` | Resources that could not be generated |
{{ENDIF}}
| `.phase-status.json` | Migration phase tracking (internal) |
| `heroku-resource-inventory.json` | Discovered Heroku resources (input) |
| `preferences.json` | Migration preferences (input) |
| `aws-design.json` | Designed AWS architecture (input) |
| `estimation-infra.json` | Cost estimates (input) |
| `scenarios/` | Optional what-if workshop snapshots (baseline + priced variants; see skill workshop docs) |

{{IF has_express}}
> **Express Mode ALBs carry no WAF.** ECS Express Mode provisions and manages the load balancer for `{{express_app_names}}`, so this pack cannot attach `aws_wafv2_web_acl.app` to it (see `generation-warnings.json`, `express_alb_no_waf`). After the first `terraform apply`, associate the ACL yourself: `aws wafv2 associate-web-acl --web-acl-arn "$(terraform output -raw waf_web_acl_arn)" --resource-arn <Express ALB ARN from the ECS console>`.
{{ENDIF}}

> **SA tip:** After Estimate (before or instead of regenerating), you can re-enter
> what-if workshop mode to change region, HA, compute target, or Graviton
> preference and compare up to 5 scenarios without re-discovery. Generated
> `migration-report.html` includes the scenario comparison when variants exist.

---

## Quick Start

### 1. Review the Migration Guide

Read `MIGRATION_GUIDE.md` for the complete migration procedure including prerequisites, data migration steps, and verification.

### 2. Configure Variables

Edit `terraform/variables.tf` or create a `terraform.tfvars` file:

```hcl
aws_region     = "{{target_region}}"
environment    = "{{environment_name}}"
# Add VPC, subnet, and other variables as needed
{{IF has_beanstalk_web}}
# Required customer inputs; repeat once per Beanstalk web app.
eb_application_port_<app_sanitized>_web  = "<application listen port>"
eb_health_check_path_<app_sanitized>_web = "<HTTP health check path>"
{{ENDIF}}
````

{{IF has_beanstalk_web}}

The generated per-app Elastic Beanstalk web variables have no defaults. A
non-interactive plan fails and identifies any missing or invalid value.

{{ENDIF}}

### 3. Apply Terraform

```bash
cd terraform/

# Initialize providers and modules
terraform init

# Preview changes
terraform plan -out=tfplan

# Apply infrastructure
terraform apply tfplan

# Record outputs for data migration
terraform output > ../terraform-outputs.txt
```

### 4. Migrate Data

{{IF has_postgres}}

```bash
# Migrate PostgreSQL database
./scripts/migrate-postgres.sh
```

{{ENDIF}}
{{IF has_redis}}

```bash
# Migrate Redis data
./scripts/migrate-redis.sh
```

{{ENDIF}}

### 5. Deploy Application

{{IF has_beanstalk}}
Deploy through the selected Elastic Beanstalk deploy method from `MIGRATION_GUIDE.md` Phase 3. The default is the generated GitHub Actions workflow.
{{ENDIF}}
{{IF has_fargate}}
Build and push your container image, then update ECS services. See `MIGRATION_GUIDE.md` Phase 3 for details.
{{ENDIF}}

### 6. Verify and Cutover

Follow the verification checklist in `MIGRATION_GUIDE.md` Phase 4, then perform DNS cutover per Phase 5.

---

## Important Notes

- **Placeholders:** Connection strings and credentials use `{{PLACEHOLDER}}` format. Replace with actual values from Heroku credentials and Terraform outputs.
- **Order matters:** Apply Terraform BEFORE running data migration scripts. The target infrastructure must exist first.
- **Backup:** Always verify backups exist before performing destructive operations on Heroku.
- **Parallel run:** Recommended 48–72 hours of parallel running before decommissioning Heroku.
  {{IF deferred_addons.length > 0}}
- **Manual items:** {{deferred_addons.length}} add-on(s) require manual migration. See "Manual Migration Items" in `MIGRATION_GUIDE.md`.
  {{ENDIF}}

````
### Template Variable Resolution

| Variable | Source |
|----------|--------|
| `{{generation_timestamp}}` | Current ISO 8601 timestamp |
| `{{heroku_apps_comma_separated}}` | All app names from design services |
| `{{target_region}}` | `preferences.json` → `global.target_region` |
| `{{estimated_monthly_total}}` | `estimation-infra.json` → total projected monthly cost |
| `{{environment_name}}` | `preferences.json` → `global.environment_naming` |
| `{{deferred_addons.length}}` | Count of entries in `aws-design.json`.deferred[] |

### Conditional Section Rules

- `has_beanstalk`: True if any service in design has `aws_service == "Elastic Beanstalk"`
- `eb_deploy_method`: `preferences.design_constraints.eb_deploy_method.value`; default to `"github_actions"` when absent and `has_beanstalk` is true
- `containerization_method`: `preferences.operational.containerization_method`; default to `"dockerfile"` when absent. `app_containerization_method`, `has_cnb_app`, `has_dockerfile_app`: see Step 0 variables
- `has_fargate`: True if any service in design has `aws_service == "Fargate"`
- `has_postgres`: True if any service has `aws_service` containing `"RDS PostgreSQL"` or `"Aurora PostgreSQL"`
- `has_redis`: True if any service has `aws_service == "ElastiCache Valkey"` or `"ElastiCache Redis"` (Memcached is a different protocol and gets no Redis script)
- `has_kafka`: True if any service has `aws_service == "Amazon MSK"`
- `generation_warnings_exist`: True if `generation-warnings.json` has a NON-EMPTY `warnings` array (the file is always written, so test its contents, not its existence)

---

## Step 3: Generate Database Migration Scripts

Generate migration scripts ONLY for data stores present in the design. Place scripts in `$MIGRATION_DIR/scripts/`.

### 3A: PostgreSQL Migration Script

**Trigger:** `has_postgres == true`

Write to `$MIGRATION_DIR/scripts/migrate-postgres.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# PostgreSQL Migration Script
# Migrates data from Heroku Postgres to AWS RDS/Aurora PostgreSQL
#
# Prerequisites:
#   - pg_dump and pg_restore installed (PostgreSQL client tools; psql alone for --verify)
#   - Network access to both source and target databases
#   - Source and target credentials configured below
#
# Usage:
#   1. Fill in connection parameters below
#   2. Run: chmod +x migrate-postgres.sh && ./migrate-postgres.sh
#
# Modes:
#   ./migrate-postgres.sh           full migration: pg_dump source -> pg_restore target -> verify
#   ./migrate-postgres.sh --verify  READ-ONLY: compares per-table row counts on both sides with psql
#                                   only. Never runs pg_dump or pg_restore, so it is safe after the
#                                   database handoff and after cutover. Exits 1 on any difference.
#                                   Meaningful only while no writer is active on either database.
###############################################################################

# ─── Source Connection (Heroku Postgres) ─────────────────────────────────────
# Retrieve via: heroku pg:credentials:url -a <app_name>
SOURCE_DB_HOST="{{SOURCE_DB_HOST}}"
SOURCE_DB_PORT="{{SOURCE_DB_PORT}}"
SOURCE_DB_USER="{{SOURCE_DB_USER}}"
SOURCE_DB_PASSWORD="{{SOURCE_DB_PASSWORD}}"
SOURCE_DB_NAME="{{SOURCE_DB_NAME}}"

# ─── Target Connection (AWS RDS/Aurora) ──────────────────────────────────────
# Retrieve via: terraform output (after terraform apply)
TARGET_DB_HOST="{{TARGET_DB_HOST}}"
TARGET_DB_PORT="{{TARGET_DB_PORT}}"
TARGET_DB_USER="{{TARGET_DB_USER}}"
TARGET_DB_PASSWORD="{{TARGET_DB_PASSWORD}}"
TARGET_DB_NAME="{{TARGET_DB_NAME}}"

# ─── Configuration ───────────────────────────────────────────────────────────
BACKUP_FILE="heroku_postgres_backup_$(date +%Y%m%d_%H%M%S).dump"
LOG_FILE="postgres_migration_$(date +%Y%m%d_%H%M%S).log"

# ─── Functions ───────────────────────────────────────────────────────────────
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

usage() {
  cat >&2 <<USAGE
Usage: $0            full migration (pg_dump source -> pg_restore target -> verify)
       $0 --verify   read-only per-table row-count comparison (psql only; never imports)
USAGE
}

check_prerequisites() {
  log "Checking prerequisites..."
  if [ "$MODE" = "migrate" ]; then
    command -v pg_dump >/dev/null 2>&1 || { log "ERROR: pg_dump not found"; exit 1; }
    command -v pg_restore >/dev/null 2>&1 || { log "ERROR: pg_restore not found"; exit 1; }
  fi
  command -v psql >/dev/null 2>&1 || { log "ERROR: psql not found"; exit 1; }
  log "Prerequisites OK"
}

test_source_connection() {
  log "Testing source database connection..."
  PGPASSWORD="$SOURCE_DB_PASSWORD" psql -X \
    -h "$SOURCE_DB_HOST" -p "$SOURCE_DB_PORT" \
    -U "$SOURCE_DB_USER" -d "$SOURCE_DB_NAME" \
    -c "SELECT 1;" >/dev/null 2>&1 || { log "ERROR: Cannot connect to source database"; exit 1; }
  log "Source connection OK"
}

test_target_connection() {
  log "Testing target database connection..."
  PGPASSWORD="$TARGET_DB_PASSWORD" psql -X \
    -h "$TARGET_DB_HOST" -p "$TARGET_DB_PORT" \
    -U "$TARGET_DB_USER" -d "$TARGET_DB_NAME" \
    -c "SELECT 1;" >/dev/null 2>&1 || { log "ERROR: Cannot connect to target database"; exit 1; }
  log "Target connection OK"
}

export_source() {
  log "Exporting source database to $BACKUP_FILE..."
  PGPASSWORD="$SOURCE_DB_PASSWORD" pg_dump \
    -h "$SOURCE_DB_HOST" \
    -p "$SOURCE_DB_PORT" \
    -U "$SOURCE_DB_USER" \
    -d "$SOURCE_DB_NAME" \
    -Fc \
    --no-owner \
    --no-acl \
    --verbose \
    -f "$BACKUP_FILE" 2>>"$LOG_FILE"
  log "Export complete: $(du -h "$BACKUP_FILE" | cut -f1)"
}

import_target() {
  log "Importing to target database..."
  PGPASSWORD="$TARGET_DB_PASSWORD" pg_restore \
    -h "$TARGET_DB_HOST" \
    -p "$TARGET_DB_PORT" \
    -U "$TARGET_DB_USER" \
    -d "$TARGET_DB_NAME" \
    --no-owner \
    --no-acl \
    --verbose \
    "$BACKUP_FILE" 2>>"$LOG_FILE"
  log "Import complete"
}

# Read-only. Per-table because the guide's rollback trigger is "any table differs"; a matching
# grand total can hide one table that gained rows while another lost them.
# n_live_tup is a planner estimate — confirm a listed table with SELECT count(*) on both sides.
PER_TABLE_SQL="SELECT schemaname || '.' || relname, n_live_tup FROM pg_stat_user_tables ORDER BY 1;"

# psql status is checked explicitly. verify_migration is invoked from `if`, which disables
# set -e for the whole function, so a failing count query would otherwise leave an empty
# string, diff equal, and a false success.
psql_tables() {
  local label="$1" host="$2" port="$3" user="$4" pass="$5" db="$6" out
  if ! out=$(PGPASSWORD="$pass" psql -X \
      -h "$host" -p "$port" -U "$user" -d "$db" \
      -At -v ON_ERROR_STOP=1 -c "$PER_TABLE_SQL"); then
    # stderr: this function's stdout is captured by the caller, so a log on stdout
    # would be swallowed and the failure would look like an empty result.
    log "ERROR: $label count query failed — not comparing empty output" >&2
    return 1
  fi
  printf '%s\n' "$out"
}

verify_migration() {
  log "Verifying migration (read-only: per-table row counts via psql)..."

  SOURCE_TABLES=$(psql_tables source \
    "$SOURCE_DB_HOST" "$SOURCE_DB_PORT" "$SOURCE_DB_USER" "$SOURCE_DB_PASSWORD" "$SOURCE_DB_NAME") || return 1
  TARGET_TABLES=$(psql_tables target \
    "$TARGET_DB_HOST" "$TARGET_DB_PORT" "$TARGET_DB_USER" "$TARGET_DB_PASSWORD" "$TARGET_DB_NAME") || return 1

  SOURCE_COUNT=$(printf '%s\n' "$SOURCE_TABLES" | awk -F'|' '{ s += $2 } END { print s + 0 }')
  TARGET_COUNT=$(printf '%s\n' "$TARGET_TABLES" | awk -F'|' '{ s += $2 } END { print s + 0 }')

  log "Source row count: $SOURCE_COUNT ($(printf '%s\n' "$SOURCE_TABLES" | grep -c . || true) tables)"
  log "Target row count: $TARGET_COUNT ($(printf '%s\n' "$TARGET_TABLES" | grep -c . || true) tables)"

  local diff_status
  DIFF_OUTPUT=$(diff <(printf '%s\n' "$SOURCE_TABLES") <(printf '%s\n' "$TARGET_TABLES")) && diff_status=0 || diff_status=$?
  if [ "$diff_status" -eq 2 ]; then
    log "ERROR: diff itself failed — not treating that as a match or a mismatch"
    return 1
  fi

  if [ "$diff_status" -eq 0 ]; then
    log "✓ Every table matches (n_live_tup estimate) — migration verified"
    return 0
  fi

  log "⚠ Per-table row counts differ (< source, > target; schema.table|n_live_tup):"
  printf '%s\n' "$DIFF_OUTPUT" | grep -E '^[<>]' | tee -a "$LOG_FILE"
  log "  n_live_tup is an estimate: confirm each listed table with SELECT count(*) on both sides."
  log "  A difference is expected while any writer is active on either database."
  return 1
}

# ─── Main ────────────────────────────────────────────────────────────────────
main() {
  MODE="migrate"
  case "${1:-}" in
    "")        MODE="migrate" ;;
    --verify)  MODE="verify" ;;
    -h|--help) usage; exit 0 ;;
    *)         log "ERROR: unknown argument '$1'"; usage; exit 2 ;;
  esac

  if [ "$MODE" = "verify" ]; then
    # READ-ONLY path: psql queries only. Never calls export_source or import_target.
    log "=== PostgreSQL Verification Started (read-only) ==="
    check_prerequisites
    test_source_connection
    test_target_connection
    if verify_migration; then
      log "=== PostgreSQL Verification Complete ==="
      log "Log file: $LOG_FILE"
      exit 0
    fi
    log "=== PostgreSQL Verification FAILED ==="
    log "Log file: $LOG_FILE"
    exit 1
  fi

  log "=== PostgreSQL Migration Started ==="
  check_prerequisites
  test_source_connection
  test_target_connection
  export_source
  import_target
  verify_migration || log "  Review the differing tables above before relying on the target."
  log "=== PostgreSQL Migration Complete ==="
  log "Backup file: $BACKUP_FILE"
  log "Log file: $LOG_FILE"
}

main "$@"
````

### 3B: Redis Migration Script

**Trigger:** `has_redis == true`

Write to `$MIGRATION_DIR/scripts/migrate-redis.sh`:

```bash
#!/usr/bin/env bash
set -euo pipefail

###############################################################################
# Redis Migration Script
# Migrates data from Heroku Redis to AWS ElastiCache (Valkey, Redis OSS-compatible)
#
# Prerequisites:
#   - redis-cli installed (Redis client tools)
#   - Network access to both source and target Redis instances
#   - TLS support enabled in redis-cli (if source/target use TLS)
#
# Usage:
#   1. Fill in connection parameters below
#   2. Run: chmod +x migrate-redis.sh && ./migrate-redis.sh
###############################################################################

# ─── Source Connection (Heroku Redis) ────────────────────────────────────────
# Retrieve via: heroku redis:credentials -a <app_name>
SOURCE_REDIS_HOST="{{SOURCE_REDIS_HOST}}"
SOURCE_REDIS_PORT="{{SOURCE_REDIS_PORT}}"
SOURCE_REDIS_PASSWORD="{{SOURCE_REDIS_PASSWORD}}"
SOURCE_REDIS_TLS="true"

# ─── Target Connection (AWS ElastiCache) ─────────────────────────────────────
# Retrieve via: terraform output (after terraform apply)
TARGET_REDIS_HOST="{{TARGET_REDIS_HOST}}"
TARGET_REDIS_PORT="{{TARGET_REDIS_PORT}}"
TARGET_REDIS_PASSWORD="{{TARGET_REDIS_PASSWORD}}"
TARGET_REDIS_TLS="true"

# ─── Configuration ───────────────────────────────────────────────────────────
LOG_FILE="redis_migration_$(date +%Y%m%d_%H%M%S).log"
BATCH_SIZE=100

# ─── Functions ───────────────────────────────────────────────────────────────
log() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG_FILE"; }

source_cli() {
  local tls_flag=""
  [ "$SOURCE_REDIS_TLS" == "true" ] && tls_flag="--tls"
  redis-cli -h "$SOURCE_REDIS_HOST" -p "$SOURCE_REDIS_PORT" \
    -a "$SOURCE_REDIS_PASSWORD" $tls_flag "$@"
}

target_cli() {
  local tls_flag=""
  [ "$TARGET_REDIS_TLS" == "true" ] && tls_flag="--tls"
  redis-cli -h "$TARGET_REDIS_HOST" -p "$TARGET_REDIS_PORT" \
    -a "$TARGET_REDIS_PASSWORD" $tls_flag "$@"
}

check_prerequisites() {
  log "Checking prerequisites..."
  command -v redis-cli >/dev/null 2>&1 || { log "ERROR: redis-cli not found"; exit 1; }
  log "Prerequisites OK"
}

test_connections() {
  log "Testing source connection..."
  source_cli PING >/dev/null 2>&1 || { log "ERROR: Cannot connect to source Redis"; exit 1; }
  log "Source connection OK"

  log "Testing target connection..."
  target_cli PING >/dev/null 2>&1 || { log "ERROR: Cannot connect to target Redis"; exit 1; }
  log "Target connection OK"
}

get_source_info() {
  local dbsize
  dbsize=$(source_cli DBSIZE | awk '{print $NF}')
  log "Source database size: $dbsize keys"
  echo "$dbsize"
}

migrate_keys() {
  local total_keys migrated=0 failed=0
  total_keys=$(get_source_info)

  log "Starting key migration ($total_keys keys)..."

  source_cli --scan --pattern '*' | while IFS= read -r key; do
    # Get TTL
    local ttl
    ttl=$(source_cli TTL "$key")
    [ "$ttl" -lt 0 ] && ttl=0

    # Dump and restore
    local dump
    dump=$(source_cli DUMP "$key")

    if [ -n "$dump" ] && [ "$dump" != "" ]; then
      if target_cli RESTORE "$key" "$((ttl * 1000))" "$dump" REPLACE >/dev/null 2>&1; then
        migrated=$((migrated + 1))
      else
        failed=$((failed + 1))
        log "WARN: Failed to restore key: $key"
      fi
    fi

    # Progress report every BATCH_SIZE keys
    if [ $(( (migrated + failed) % BATCH_SIZE )) -eq 0 ]; then
      log "Progress: $((migrated + failed))/$total_keys (migrated=$migrated, failed=$failed)"
    fi
  done

  log "Migration complete: migrated=$migrated, failed=$failed"
}

verify_migration() {
  log "Verifying migration..."

  local source_count target_count
  source_count=$(source_cli DBSIZE | awk '{print $NF}')
  target_count=$(target_cli DBSIZE | awk '{print $NF}')

  log "Source key count: $source_count"
  log "Target key count: $target_count"

  if [ "$source_count" == "$target_count" ]; then
    log "✓ Key counts match — migration verified"
  else
    log "⚠ Key count mismatch (source=$source_count, target=$target_count)"
    log "  Possible causes: expired keys during migration, or failed restores above."
  fi
}

# ─── Main ────────────────────────────────────────────────────────────────────
main() {
  log "=== Redis Migration Started ==="
  check_prerequisites
  test_connections
  migrate_keys
  verify_migration
  log "=== Redis Migration Complete ==="
  log "Log file: $LOG_FILE"
}

main "$@"
```

### 3C: No Kafka Migration Script

Kafka migration does NOT generate a standalone script because MirrorMaker 2 configuration is environment-specific and requires running infrastructure. The `MIGRATION_GUIDE.md` provides the procedure and configuration templates instead.

---

## Step 4: Set Script Permissions

After writing scripts, ensure they are executable:

```bash
chmod +x $MIGRATION_DIR/scripts/migrate-postgres.sh  # (if generated)
chmod +x $MIGRATION_DIR/scripts/migrate-redis.sh     # (if generated)
```

---

## Step 5: Validate Generated Documentation

Verify all generated files:

1. **MIGRATION_GUIDE.md** exists and:
   - Contains "Prerequisites" section
   - Contains "Phase 1: Infrastructure Provisioning" section
   - If `has_postgres`: Contains "PostgreSQL Migration" subsection
   - If `has_redis`: Contains "Redis Migration" subsection
   - If `has_kafka`: Contains "Kafka Migration" subsection
   - If NOT `has_postgres`: Does NOT contain "PostgreSQL Migration" subsection
   - If NOT `has_redis`: Does NOT contain "Redis Migration" subsection
   - If NOT `has_kafka`: Does NOT contain "Kafka Migration" subsection
   - If `has_postgres`: Contains "Heroku CLI Cutover Sequence" subsection; the database handoff (`addons:attach … --as HEROKU_POSTGRESQL_LEGACY` → `addons:detach DATABASE` → `config:set DATABASE_URL`, in that order) renders only for `interim_cutover_data_first`; no step runs `heroku config:set DATABASE_URL` while the add-on is still attached as `DATABASE`, and no step detaches an add-on's last attachment (the failback re-attaches `--as DATABASE` after `config:unset DATABASE_URL`)
   - If `has_postgres`: Phase 2 "Post-Migration Verification" and the Phase 6 trigger table use `scripts/migrate-postgres.sh --verify`, and `scripts/migrate-postgres.sh` has a `--verify` mode that never invokes `pg_dump` or `pg_restore` (stub-run it: only `psql` appears in the call log)
   - If `has_postgres`: Phase 6 "Where the primary database is, and how to fail it back" states which database is primary after the database handoff, never instructs dropping the AWS database as a copy once it is primary, and gives the failback as quiesce every writer (including Scheduler and a persisted `writers_quiesced` / ASG drain / EKS `replicas: 0` from the migration directory) → confirm no application session → full `pg_dump` → `DROP SCHEMA public CASCADE` → `pg_restore --exit-on-error` → `--verify` → (data-first) `addons:attach … --as DATABASE` → restore the recorded formation and confirm web answers → DNS → `maintenance:off`, stopping when restore fails; no `pg_restore --clean --if-exists` and no `pg_dump --data-only` reverse-sync appears
   - If NOT `has_postgres`: Phase 6 contains no `pg_dump`, `pg_restore`, or `migrate-postgres.sh` command
   - If `migration_approach == "interim_cutover_data_first"`: "Interim Database Exposure" Step 4 closes the path after the Phase 6 rollback window, not at cutover, and Phase 7 lists it as a lockdown item
   - If `migration_method == "dms"`: Contains DMS limitation warning about CDC/continuous replication
   - If `migration_approach == "interim_cutover_data_first"`: Contains "Interim Database Exposure" section whose Step 1 is the TLS prerequisite gate and whose Step 2 offers only bounded-allowlist connectivity paths
   - If `migration_approach == "interim_cutover_data_first"`: Contains "Platform Risk Advisory" section
   - Does NOT instruct opening a database port (5432) to `0.0.0.0/0` anywhere — interim access must be a scoped CIDR allowlist applied through Terraform
   - If `containerization_status != "containerized"`: Contains a "Containerization Prerequisites" section — the Dockerfile one when `containerization_method` is `"dockerfile"` (including the legacy case where `preferences.json` has no `containerization_method`), the "Containerization Prerequisites: Cloud Native Buildpacks (no Dockerfile)" one when any app resolves to `"cnb_heroku_builder"`; both when a `partial` estate has apps on each path
   - If `has_cnb_app`: no `docker run … <image> <process_type>` or `Command`/`command = ["<process_type>"]` form anywhere — process types are selected with `--entrypoint` / `Entrypoint` / `entryPoint` `/cnb/process/<process_type>`; and no literal `PORT=8080` for an Elastic Beanstalk web app (its port is `eb_application_port_<app>_web`)
   - Contains "Post-Migration Lockdown" section
   - Contains "Config Var Migration" section
   - If `has_beanstalk_web`: Explains that each web app's `eb_application_port_<app>_web` and `eb_health_check_path_<app>_web` are required before planning
   - If `has_beanstalk`: Contains selected EB deploy method instructions and the EB DNS cutover target, and emits no CodePipeline artifact unless `eb_deploy_method` is `"codepipeline"`
   - If `has_route53_dns`: Phase 1 contains "DNS preparation (Route 53)" with this order: authority check, then `terraform init` and required inputs, then existing-record conversion + `terraform import`, then zone adoption, then `heroku_apex_ips`, and only then the plan/apply block. No Route 53 write is instructed before the authority check. The Phase 1 rollback after adoption runs `terraform state rm` on `aws_route53_record.heroku` and `aws_route53_record.apex_heroku` before `terraform destroy`
   - Phase 5 lists every `dns_hostnames[]` hostname with its own Heroku app and its own AWS endpoint/output name (`alb_dns_name_<app_sanitized>`, `<app_sanitized>_web_endpoint` for an Express Mode web app, or `eb_environment_url_<app_sanitized>`; never a shared `alb_dns_name`/`eb_environment_url`, never `eb_environment_cname`); no two apps share a target. If `has_express`: an Express web app is never rendered as `target_kind "none"`, Phase 4 checks its `<app_sanitized>_web_endpoint` rather than `ALB_DNS_NAME`, and the manual branch carries the listener host-header + certificate step before the CNAME. If `has_eks`: the manual branch names the Kubernetes Service `EXTERNAL-IP` as the target, and the Service ships with port 443 (`targetPort` 8080) plus `aws-load-balancer-ssl-ports: "443"`, with an apply-and-verify step (`describe-listeners` on 443) before any DNS change
   - Every `cutover_weight` change in Phases 5 and 6 edits `terraform.tfvars` and never passes `-var cutover_weight`. The apply is plain, except the Phase 6 database-failback DNS move when Elastic Beanstalk is in the design: that move is `aws route53 change-resource-record-sets`, and a saved plan that changes `aws_elastic_beanstalk_environment` is not applied
   - Does NOT hard-code a health check path for Elastic Beanstalk verification; use the applicable per-app `eb_health_check_path_<app>_web` instead
   - Contains "Verification" section with data-store-appropriate checks
   - If `deferred_addons.length > 0`: Contains "Manual Migration Items" section

2. **README.md** exists and:
   - Lists all artifact files present in `$MIGRATION_DIR`
   - Includes terraform apply command sequence
   - References correct target region
   - Includes estimated monthly cost

3. **Scripts** (if generated):
   - `scripts/migrate-postgres.sh` exists if `has_postgres`
   - `scripts/migrate-redis.sh` exists if `has_redis`
   - Scripts contain connection parameter placeholders (not real credentials)
   - Scripts are executable (`chmod +x` applied)

---

## Error Handling

| Error                          | Behavior                                        | Impact                                 |
| ------------------------------ | ----------------------------------------------- | -------------------------------------- |
| Template variable unresolvable | Use placeholder with `{{VARIABLE_NAME}}` format | User fills manually                    |
| No data stores in design       | Omit Phase 2 entirely from guide                | Valid — compute-only migration         |
| No deferred add-ons            | Omit Manual Migration Items section             | Valid — all add-ons mapped             |
| All three data stores absent   | MIGRATION_GUIDE still generated (compute-only)  | Valid migration path                   |
| Script write failure           | Log warning, continue with remaining files      | Parent captures in generation-warnings |
