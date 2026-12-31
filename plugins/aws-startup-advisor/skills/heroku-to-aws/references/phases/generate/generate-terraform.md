---
_fragment: terraform
_of_phase: generate
_contributes:
  - terraform/main.tf
  - terraform/baseline.tf
  - terraform/variables.tf
  - terraform/outputs.tf
  - terraform/security.tf
---

# Generate Phase: Terraform Configuration Generation

**Execute ALL steps in order. Do not skip or optimize.**

## Overview

Transform `aws-design.json` into review-ready Terraform HCL configurations. Produces the
core `terraform/` directory in `$MIGRATION_DIR/`. Elastic Beanstalk resources and deploy
artifacts are emitted by `generate-terraform-beanstalk.md` when EB is present; Route 53
cutover resources are emitted by `generate-terraform-dns.md` when eligible. Elastic
Beanstalk configurations require customer-supplied application port and health check path
values before `terraform plan` can succeed.

Load `generate-design-flags.md` before Step 1. It defines the flags and derived lists the
steps below name.

## Output Structure

Generate `$MIGRATION_DIR/terraform/` with the following file organization. Only emit domain files that have resources in `aws-design.json`:

| File           | Domain     | Contains                                                                                                                               |
| -------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `main.tf`      | core       | Provider config, backend, data sources                                                                                                 |
| `baseline.tf`  | security   | Account-wide security baseline (contacts, CloudTrail, GuardDuty, budget, IMDSv2 default; compliance-conditional Config + Security Hub) |
| `compliance.tf`| security   | Deeper regulated-industry posture above `baseline.tf` (Config conformance pack, Macie, Inspector, GuardDuty protection plans, Backup Vault Lock, VPC interface endpoints, Security Hub CIS/NIST standard — regime-dependent); plus, when `design_constraints.vertical` ≠ `general`, the Part 3b vertical controls: the WORM records-retention preset and a separate CloudTrail **data-events** trail (both in `compliance.tf`), the data-minimization lifecycle, and FIPS endpoints — which set `use_fips_endpoint` on the single `main.tf` provider, **not** in `compliance.tf`, so deleting `compliance.tf` does not turn FIPS off. Emitted only for a `soc2`/`pci`/`hipaa`/`fedramp` regime; the WORM preset is emitted **live** (Step 1.6) |
| `compliance-evidence.json` (+ `.csv`) | security | Machine-readable attestation artifact: one row per emitted compliance control → the framework clause it serves → the CQ0/CQ answer that drove it → its Terraform resource address, plus the HUMAN-REQUIRED items flagged as not-emitted. Serialization of the report posture; emitted alongside `compliance.tf` (same condition, Step 1.6). An auditor deliverable. Not Terraform — ignored by `terraform apply` |
| `variables.tf` | core       | All input variables with types and defaults                                                                                            |
| `outputs.tf`   | core       | Resource outputs and migration summary                                                                                                 |
| `vpc.tf`       | networking | VPC, subnets, route tables, internet gateway, NAT, peering                                                                             |
| `compute.tf`   | compute    | ECS cluster, Fargate task definitions, services, ALBs                                                                                  |
| `beanstalk.tf` | compute    | Elastic Beanstalk applications and environments                                                                                        |
| `ecr.tf`       | compute    | One ECR repository per app built with Cloud Native Buildpacks (Fargate or Elastic Beanstalk)                                          |
| `pipeline.tf`  | deploy     | Optional CodePipeline source-to-EB deploy path                                                                                         |
| `database.tf`  | database   | RDS/Aurora instances, parameter groups, RDS Proxy                                                                                      |
| `cache.tf`     | cache      | ElastiCache replication groups, subnet groups                                                                                          |
| `messaging.tf` | messaging  | MSK clusters, configurations                                                                                                           |
| `dns.tf`       | dns        | Route 53 records for every custom domain (each routed to its own app's EB/Fargate web endpoint in its own zone), ACM certificate with DNS validation, weighted Heroku↔AWS cutover (only when `data.dns_strategy == "route53"` and an EB/Fargate web service exists) |
| `security.tf`  | security   | Security groups, IAM roles/policies                                                                                                    |

**File emission rules:**

- `main.tf`, `baseline.tf`, `variables.tf`, `outputs.tf` — ALWAYS emitted (`baseline.tf` is workload-independent; opting out takes two steps — delete the file AND remove its three contact variables — documented in MIGRATION_GUIDE.md Phase 1)
- `compliance.tf` — Emitted only when `preferences.global.compliance` contains `soc2`, `pci`, `hipaa`, or `fedramp` (Step 1.6); the deeper regulated-industry posture above the baseline, deletable before `apply` as a costed opt-out (MIGRATION_GUIDE.md Phase 1)
- `compliance-evidence.json` and `compliance-evidence.csv` — Emitted alongside `compliance.tf` (same condition, Step 1.6), per `references/vendored/compliance/compliance-core.md` Part 8. Not Terraform; ignored by `terraform apply`
- `vpc.tf` — Emitted when `vpc_design` is present in `aws-design.json` (either existing or new VPC)
- `compute.tf` — Emitted when `aws_service` contains "Fargate" or "ALB" entries
**Beanstalk Cluster and the data-store security groups.** A Cluster environment's replicas
run on nodes Elastic Beanstalk creates, and the service exposes no pod or node
security-group option — the only `security-groups` option is on the ALB. So a rule naming
`aws_security_group.app` never admits them. For every data store the design emits (RDS,
Aurora, ElastiCache, MSK) add a second ingress rule on each of its ports (6379 for ElastiCache, 9094 and 9092 for MSK) whose `cidr_blocks`
are the CIDRs of the subnets recorded in the Cluster entries' `aws_config.subnets`.
Terraform creates those subnets on the `new_vpc` path and reads them on `existing_vpc`, so
the range resolves at apply time without knowing anything about the environment. Without
this rule the replicas start, pass no probe, and fail to reach the database with no
generated error to read.

- `beanstalk.tf` — Emitted when `aws_service` contains "Elastic Beanstalk" entries
- `ecr.tf` — Emitted when at least one app resolves to the CNB containerization method (Step 5.5 § "Containerization method per app") **or** has a Beanstalk Cluster service (CI builds its images, whatever the method), AND `preferences.operational.container_registry` is `"ecr"` or absent (one repository per such app; see Step 5.5 § `ecr.tf`). Independent of the compute target: an all-Fargate plan with CNB apps gets it too. Never emitted for `container_registry: "external"`.
- `.github/workflows/deploy-eb.yml` (one EB app) or `.github/workflows/deploy-eb-<eb_app_slug>.yml`, one per EB app with Standard formations (two or more EB apps; § EB name resolution) — Emitted when `aws_service` contains "Elastic Beanstalk" entries and `preferences.design_constraints.eb_deploy_method.value` is `"github_actions"` or absent (default)
- `.github/workflows/promote.yml` — Emitted alongside the deploy workflow (same condition; both are required for `github_actions`). The Heroku `pipelines:promote` equivalent: redeploys an existing application version to the production environments behind a GitHub environment approval (see § `promote.yml`)
- `pipeline.tf` — Emitted only when `aws_service` contains "Elastic Beanstalk" entries and `preferences.design_constraints.eb_deploy_method.value` is `"codepipeline"`
- `database.tf` — Emitted when `aws_service` contains "RDS" or "Aurora" entries
- `cache.tf` — Emitted when `aws_service` contains "ElastiCache" entries
- `messaging.tf` — Emitted when `aws_service` contains "MSK" entries
- `dns.tf` — Emitted when `preferences.data.dns_strategy == "route53"` (Clarify Q10 writes it under `data`, not `global` — `clarify-assemble.md`) AND at least one inventory `resource_type: "domain"` hostname resolves to an Elastic Beanstalk or Fargate web service (`generate-design-flags.md` `eligible_hostnames[]`). Owns the ACM certificate too, so `compute.tf` / `beanstalk.tf` reference it instead of `var.acm_certificate_arn` (see Step 6 here and `generate-terraform-beanstalk.md`). When `dns_strategy` is anything other than `"route53"`, no custom domain was discovered, or the design is EKS (no EB/Fargate web service exists — `design-eks.md` "All-or-Nothing Rule"), no `dns.tf` is written and the guide's cutover section gives manual record instructions.
  Set `has_route53_dns` from this same condition before Step 6; the separate
  `generate-terraform-dns.md` fragment only emits the file. The non-emission duties
  (stale `dns.tf` reconciliation and unroutable-hostname warnings) are in Step 10.
- `security.tf` — ALWAYS emitted (security groups required for all deployments)

**Service-to-file routing:**

| AWS Service in `aws-design.json`   | Target File                                                                                                     |
| ---------------------------------- | --------------------------------------------------------------------------------------------------------------- |
| Fargate, ALB                       | `compute.tf`                                                                                                    |
| Elastic Beanstalk                  | `beanstalk.tf`; plus `.github/workflows/deploy-eb.yml` (or one `deploy-eb-<eb_app_slug>.yml` per app with Standard formations when there are two or more EB apps) and `promote.yml` for `github_actions`, or `pipeline.tf` for `codepipeline` |
| Beanstalk Cluster                  | `generate-terraform-beanstalk-cluster.md`: no Terraform for the environment — the three IAM roles are a documented prerequisite and arrive as `variables.tf` ARNs; plus `.github/workflows/deploy-eb-cluster.yml`, or one `deploy-eb-cluster-<eb_app_slug>.yml` per Cluster app when the design has two or more Beanstalk apps across both modes. **No `beanstalk.tf` and no Cluster environment in Terraform** — the AWS provider cannot express a Cluster environment, so the environment is created by the official GitHub Action. `codepipeline` is not offered for Cluster |
| RDS PostgreSQL, Aurora PostgreSQL  | `database.tf`                                                                                                   |
| ElastiCache Valkey (or ElastiCache Redis when `aws_config.engine` is `redis`) | `cache.tf` |
| Amazon MSK                         | `messaging.tf`                                                                                                  |
| VPC, Subnet, Route Table, IGW, NAT | `vpc.tf`                                                                                                        |
| Security Group, IAM Role/Policy    | `security.tf`                                                                                                   |
| CloudWatch Logs                    | `compute.tf`                                                                                                    |
| Route 53 + ACM (from `preferences.data.dns_strategy == "route53"` and inventory `domain` resources whose app has an EB or Fargate web service — not an `aws-design.json` service) | `dns.tf` |

**Unmapped services:** If `aws-design.json` contains a `service_id` with an `aws_service` value that has no Terraform resource mapping in this file (e.g., CloudWatch + X-Ray composite, Amazon SES, Amazon SNS), **skip** that resource and record a warning in `generation-warnings.json` (which is ALWAYS written — see Step 10 — with an empty `warnings` array when nothing is skipped). Do NOT halt generation.

---

## Step 0: Apply AWS authoring posture (before writing any `.tf`)

**Before generating any Terraform, invoke the `tf-best-practices` skill for its authoring posture** — it is the single source of truth for "what good AWS Terraform looks like." Treat it as a **black box**: pass the caller context below and emit Terraform that satisfies every rule it returns. Do **not** reach into its files or re-specify its rules here — it evolves independently.

> Invoke the **`tf-best-practices`** skill, telling it you are **about to author `terraform/`** (the pre-generation context).

**Pass the caller context** (heroku-to-aws supplies these; the skill reads none of our artifacts):

- **`compliance`** — the normalized compliance array (see Step 1.5 item 0 for the scalar/absent/`"none"`/`"unknown"` normalization). Empty ⇒ no compliance-conditional hardening.
- **`aws_config` values** — instance classes, CPU/memory, storage, engine versions from each service's `aws_config` in `aws-design.json`. The posture constrains the shape, not the numbers.

The Elastic Beanstalk / Fargate / RDS / ElastiCache / MSK wiring in the steps below is heroku-to-aws's source glue (value population + EB `setting` blocks); the _security posture_ on those resources is owned by the skill. Following the posture makes the Step 12 policy gate pass by construction.

---

## Step 1: Generate `main.tf`

```hcl
# Heroku-to-AWS Migration — Terraform Configuration
#
# Generated by the heroku-to-aws migration skill.
# This configuration implements the architecture designed in aws-design.json.
#
# Apply sequence:
#   1. terraform init
#   2. terraform plan -out=tfplan
#   3. terraform apply tfplan

terraform {
  required_version = ">= 1.5.0"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.80"   # "~> 6.71" when any Fargate entry has aws_config.ecs_mode == "express" (aws_ecs_express_gateway_service needs 6.23.0+, cpu_architecture 6.71.0+)
    }
  }
}

provider "aws" {
  region = var.aws_region

  default_tags {
    tags = {
      Project     = var.project_name
      Environment = var.environment
      ManagedBy   = "terraform"
      MigrationId = var.migration_id
      Source      = "heroku-to-aws"
    }
  }
}

data "aws_caller_identity" "current" {}
data "aws_region" "current" {}
data "aws_availability_zones" "available" {
  state = "available"
}
```

**Customization rules:**

- `region` value: Use `var.aws_region` (populated from `preferences.json.global.target_region`)
- `MigrationId` tag: Use the migration run ID from `.phase-status.json`
- **FIPS endpoints (govtech vertical only).** When `preferences.design_constraints.vertical` is `govtech` **and** a real regime fires `compliance.tf` (Step 1.6) **and** `global.target_region` is a Region that has FIPS endpoints, add `use_fips_endpoint = true` to **this single `provider "aws"` block** — the one Part 3b control that edits `main.tf` rather than adding to `compliance.tf`. Do **not** emit a second `provider "aws"` block in `compliance.tf` (a duplicate provider configuration fails `terraform validate`). **Region gate (required):** AWS publishes FIPS 140-3 endpoints only for **US (`us-east-1`, `us-east-2`, `us-west-1`, `us-west-2`), Canada (`ca-central-1`, `ca-west-1`) and GovCloud (`us-gov-east-1`, `us-gov-west-1`)** Regions ([AWS FIPS](https://aws.amazon.com/compliance/fips/)). In any other Region (Q1 offers `eu-west-1`, `eu-central-1`, `ap-southeast-1`, `ap-northeast-1`, or "other"), `use_fips_endpoint = true` makes the provider call a `*-fips` hostname that does not exist, so `plan`/`apply` fails even though `validate` passes. When `target_region` is **not** in that list, **do not emit the setting**; instead add a `compliance.tf` header note and a `generation-warnings.json` entry that FIPS endpoints were requested by the govtech vertical but are unavailable in `<target_region>`, and that the user must choose a FIPS-enabled Region to use them. Because the edit lives in `main.tf`, deleting `compliance.tf` does not turn FIPS off; the runbook notes this. Omit it for every other vertical.

---

## Step 1.5: Generate `baseline.tf`

Always emitted. The baseline applies account-wide security controls that should be in place on any new AWS account. Users who do not want the baseline delete `terraform/baseline.tf` AND remove its three contact email variables from `variables.tf`/tfvars (they have no defaults, so plan fails on them even unreferenced) — MIGRATION_GUIDE.md Phase 1 documents both steps. It is workload-independent: emit it regardless of which services `aws-design.json` contains.

0. **Normalize compliance.** Read `preferences.json.global.compliance`. It is a scalar string (`"none"`, `"soc2"`, `"hipaa"`, `"pci"`) or, when the user specified multiple frameworks in Clarify Q2 option E, an array of strings. Normalize to an array: absent, `"none"`, or `"unknown"` → `[]` (an absent or unconfirmed answer is not a framework); scalar → single-element array; array → lowercase as-is, dropping any `"none"`/`"unknown"` entries. Every reference to `compliance` below means this normalized array.

1. **Compute retention.** Compute `cloudtrail_retention_days` from the normalized `compliance` array using this mapping, taking `max()` across all declared values (use 90 if the array is empty):
   - `[]` → 90
   - `soc2` → 365
   - `pci` → 365
   - `hipaa` → 2190
   - `fedramp` → 1095
   - `gdpr` → 365
   - unrecognized value → 365 (conservative), and note the unrecognized framework in the `baseline.tf` file-header comment (item 3) — do NOT add it to `generation-warnings.json`, whose entries are service-shaped and feed the every-service-accounted-for gate

2. **Compute budget limit.** Read `estimation-infra.json.projected_costs.aws_monthly_balanced` (the Balanced-tier monthly total — the same key this skill's Estimate postconditions assert is a positive number). Compute `budget_limit = max(50, ceil(aws_monthly_balanced * 1.2))`. If `estimation-infra.json` is missing or the key is unreadable, use `50` and emit an inline comment noting that the projection was unavailable.

3. **Choose file-header variant.** If `compliance` contains any of `soc2`, `pci`, `hipaa`, `fedramp`, emit the compliance-expansion header. Otherwise emit the base header. Both variants include a two-sentence provenance note stating per-unit rates in the cost-disclosure comments were verified against the AWS Pricing API for us-east-1 on 2026-05-04. Substitute the resolved `cloudtrail_retention_days` value into the header. When item 1 encountered an unrecognized compliance value, append one header line naming it and the conservative 365-day retention applied (e.g. `# Unrecognized compliance framework "iso27001" — applied conservative 365-day CloudTrail retention`).

4. **Emit `baseline.tf`** starting with the file-header comment block and a `locals` block containing the resolved `cloudtrail_retention_days` integer:

   ```hcl
   locals {
     cloudtrail_retention_days = <N>
   }
   ```

5. **Append the always-on resources**, in this order. Provider `default_tags` (Step 1) supply the standard tags; each baseline resource additionally carries `tags = { Component = "security-baseline" }` where the resource type supports tags:
   - `aws_account_alternate_contact.operations` (ACCT.01; `alternate_contact_type = "OPERATIONS"`, `email_address = var.operations_email` — fill-once variable, see Step 2. `name`, `title`, and `phone_number` are ALSO required by this resource type: pin `name = "Operations Contact"`, `title = "Operations"`, and the placeholder `phone_number = "+1-555-0100"` with an inline comment telling the user to update the phone number post-apply — see the golden HCL below)
   - `aws_account_alternate_contact.billing` (ACCT.01; `alternate_contact_type = "BILLING"`, `email_address = var.billing_email`; pinned `name = "Billing Contact"`, `title = "Billing"`, same placeholder phone pattern)
   - `aws_account_alternate_contact.security` (ACCT.01; `alternate_contact_type = "SECURITY"`, `email_address = var.security_email`; pinned `name = "Security Contact"`, `title = "Security"`, same placeholder phone pattern)
   - `aws_iam_account_password_policy.baseline` (ACCT.06; `minimum_password_length = 14`, `password_reuse_prevention = 24`, `max_password_age = 90`, all four character-class requirements `true`, `hard_expiry = false`)
   - `aws_s3_account_public_access_block.baseline` (ACCT.08; all four flags `true`)
   - `aws_ebs_encryption_by_default.baseline` (defense-in-depth; `enabled = true`)
   - `aws_accessanalyzer_analyzer.baseline` (ACCT.11; `type = "ACCOUNT"`)
   - `aws_ec2_instance_metadata_defaults.baseline` (defense-in-depth; `http_tokens = "required"`, `http_put_response_hop_limit = 2`)
   - `aws_cloudtrail.baseline` (ACCT.07; `name = "${var.project_name}-baseline"` — MUST match the `aws:SourceArn` in the bucket policy exactly, see the golden HCL; multi-region, management events only, `enable_log_file_validation = true`, `depends_on = [aws_s3_bucket_policy.cloudtrail_logs]` — CloudTrail validates the bucket policy at create time)
   - `aws_s3_bucket.cloudtrail_logs` plus `aws_s3_bucket_public_access_block`, `aws_s3_bucket_server_side_encryption_configuration`, `aws_s3_bucket_versioning`, `aws_s3_bucket_lifecycle_configuration` (transitions driven by `local.cloudtrail_retention_days` per item 7), and `aws_s3_bucket_policy` restricting the CloudTrail service principal by `aws:SourceArn`
   - `aws_budgets_budget.monthly_spend` (ACCT.10; `limit_amount = "<budget_limit>"` from item 2; three `notification` blocks at 50/80/100% `ACTUAL`; `subscriber_email_addresses = [var.billing_email]` — same fill-once variable as the alternate contact, entered exactly once in tfvars)
   - `aws_guardduty_detector.baseline` (defense-in-depth; `enable = true`, `finding_publishing_frequency = "FIFTEEN_MINUTES"`)

6. **If `compliance` contains any of `soc2`, `pci`, `hipaa`, `fedramp`, append the compliance-conditional section**, wrapped in `########## Compliance-Conditional ##########` / `########## End Compliance-Conditional ##########` dividers:
   - `aws_iam_role.config` (trust policy for `config.amazonaws.com` — see the golden HCL below) + `aws_iam_role_policy_attachment` for the managed policy `arn:aws:iam::aws:policy/service-role/AWS_ConfigRole` (note the underscore — `AWSConfigRole` without it is a different, deprecated policy name and fails apply)
   - `aws_config_configuration_recorder.baseline` with `recording_group { all_supported = true, include_global_resource_types = true }`
   - `aws_config_delivery_channel.baseline` pointing at the Config S3 bucket
   - `aws_config_configuration_recorder_status.baseline` with `is_enabled = true`
   - `aws_s3_bucket.config_logs` plus PAB, SSE, versioning, lifecycle (same `local.cloudtrail_retention_days`), and a bucket policy allowing the `config.amazonaws.com` service principal
   - `aws_s3_bucket.s3_access_logs` — a dedicated S3 server-access-log sink — plus PAB, SSE-S3 (`aws_s3_bucket_server_side_encryption_configuration` with `sse_algorithm = "AES256"` — **not** `aws:kms`: S3 server access logging requires the destination bucket to use SSE-S3, and a KMS-encrypted destination can reject the log-delivery writes), no Object Lock default retention, versioning, lifecycle (same `local.cloudtrail_retention_days`), and a bucket policy granting `logging.s3.amazonaws.com` `s3:PutObject` scoped by `aws:SourceAccount = data.aws_caller_identity.current.account_id`. The sink is itself exempt from access logging (it is the log target); the policy gate's `compliance_s3_access_logging` rule accepts this because per-bucket coverage is authoring-only.
   - `aws_s3_bucket_logging.cloudtrail_logs` and `aws_s3_bucket_logging.config_logs` — each with `target_bucket = aws_s3_bucket.s3_access_logs.id` and a distinct `target_prefix`, so every baseline bucket this stack creates (CloudTrail, Config) is logged, matching the posture's "every bucket the stack creates". Do **not** add a remote-state logging block: heroku uses local Terraform state (Step 1's `main.tf` has no backend block and no generate step creates a remote-state bucket), so there is no state bucket to log and such a block would reference an undeclared bucket and fail `terraform validate`. (gcp and azure do emit a remote-state bucket, so their baseline specs log it too.) **Required:** a regulated run (`pci`/`hipaa`/`fedramp`) whose only buckets are these account-baseline buckets — e.g. a dyno + Postgres design with no application bucket — would otherwise emit `aws_s3_bucket` with no access logging anywhere and fail the `compliance_s3_access_logging` gate on output that followed every instruction. On heroku a failure after the fix budget fails the completion gate closed, so emitting these keeps the regulated baseline-only stack `POLICY_OK`.
   - `aws_securityhub_account.baseline`
   - `aws_securityhub_standards_subscription.fsbp` (always emitted in this section)
   - `aws_securityhub_standards_subscription.pci_dss` (only if `compliance` contains `pci`)

   Do NOT emit an NIST 800-53 standards subscription, even if `compliance` contains `hipaa` or `fedramp`. Security Hub does not provide a HIPAA-specific standard; FedRAMP attestation is out-of-band.

7. **Lifecycle rule adjustment.** Omit the `STANDARD_IA` transition block when the resolved retention is less than 90 days. Omit the `GLACIER` transition block when retention is less than 365 days. Both rules apply to both the CloudTrail log bucket and (when emitted) the Config log bucket.

8. **Attach inline HCL comments**:
   - On each `aws_account_alternate_contact.*`: a comment pointing at the tfvars fill-once variable (`# set var.operations_email in terraform.tfvars — plan fails until you do`) and noting the phone number is a placeholder to update post-apply.
   - On `aws_cloudtrail.baseline`: a collision warning for users who already have a trail in the region.
   - On `aws_budgets_budget.monthly_spend`: the limit-rationale comment (`max(50, ceil(aws_monthly_balanced * 1.2))`; $50 floor prevents alert noise; users may edit `limit_amount` directly post-apply).
   - On `aws_guardduty_detector.baseline`: a cost disclosure noting the 30-day free trial and ~$2–25/mo post-trial.
   - On `aws_config_configuration_recorder.baseline`: a cost disclosure ($0.003/CI continuous; $0.012/daily-CI as an opt-in for cost-sensitive users).
   - On `aws_securityhub_account.baseline`: a cost disclosure noting the 30-day free trial and ~$1–15/mo post-trial.
   - On every defense-in-depth resource (EBS encryption, IMDSv2 account default, GuardDuty, Config, Security Hub): the literal token `defense-in-depth` in the inline comment.

**Golden HCL for the shapes agents get wrong.** The resource lists above name types; the shapes below have required arguments, policy documents, or cross-resource name/ordering couplings that must not be improvised. Match them exactly (identifiers/region values may vary, but the trail name and the `aws:SourceArn` conditions must agree):

```hcl
# Alternate contact — all four of name / title / email_address / phone_number are REQUIRED
resource "aws_account_alternate_contact" "operations" {
  alternate_contact_type = "OPERATIONS"
  name                   = "Operations Contact"
  title                  = "Operations"
  email_address          = var.operations_email
  phone_number           = "+1-555-0100" # placeholder — update post-apply with a real number
}

# CloudTrail log bucket policy — service principal scoped by SourceArn
data "aws_iam_policy_document" "cloudtrail_logs" {
  statement {
    sid       = "AWSCloudTrailAclCheck"
    effect    = "Allow"
    actions   = ["s3:GetBucketAcl"]
    resources = [aws_s3_bucket.cloudtrail_logs.arn]
    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = ["arn:aws:cloudtrail:${var.aws_region}:${data.aws_caller_identity.current.account_id}:trail/${var.project_name}-baseline"]
    }
  }
  statement {
    sid       = "AWSCloudTrailWrite"
    effect    = "Allow"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.cloudtrail_logs.arn}/AWSLogs/${data.aws_caller_identity.current.account_id}/*"]
    principals {
      type        = "Service"
      identifiers = ["cloudtrail.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "s3:x-amz-acl"
      values   = ["bucket-owner-full-control"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceArn"
      values   = ["arn:aws:cloudtrail:${var.aws_region}:${data.aws_caller_identity.current.account_id}:trail/${var.project_name}-baseline"]
    }
  }
}

# The policy document must be ATTACHED, and the trail name must match the
# SourceArn above exactly — CloudTrail validates the bucket policy at create
# time, so the trail depends_on the attachment.
resource "aws_s3_bucket_policy" "cloudtrail_logs" {
  bucket = aws_s3_bucket.cloudtrail_logs.id
  policy = data.aws_iam_policy_document.cloudtrail_logs.json
}

resource "aws_cloudtrail" "baseline" {
  # Trail already in this region? See the collision warning in item 8.
  name                          = "${var.project_name}-baseline" # MUST match the SourceArn conditions above
  s3_bucket_name                = aws_s3_bucket.cloudtrail_logs.id
  is_multi_region_trail         = true
  enable_log_file_validation    = true
  include_global_service_events = true

  depends_on = [aws_s3_bucket_policy.cloudtrail_logs]
}

# Config role — trust policy + the CURRENT managed policy name (underscore)
resource "aws_iam_role" "config" {
  name = "${var.project_name}-config-role"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "config.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "config" {
  role       = aws_iam_role.config.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AWS_ConfigRole"
}

# Lifecycle configuration — every rule needs a filter (or prefix) block
resource "aws_s3_bucket_lifecycle_configuration" "cloudtrail_logs" {
  bucket = aws_s3_bucket.cloudtrail_logs.id
  rule {
    id     = "retention"
    status = "Enabled"
    filter {} # applies to the whole bucket
    expiration {
      days = local.cloudtrail_retention_days
    }
    # STANDARD_IA / GLACIER transition blocks per item 7's thresholds
  }
}
```

**EKS launch-template rider (runs in the eks-generate fragment, not here):** when the design routes compute to EKS with self-managed node groups, the `aws_launch_template` emitted by `generate-eks.md` receives IMDSv2 enforcement unconditionally:

```hcl
metadata_options {
  http_tokens                 = "required"
  http_put_response_hop_limit = 1
  http_endpoint               = "enabled"
  instance_metadata_tags      = "disabled"
}
```

Fargate and Elastic Beanstalk do not emit launch templates in this skill and are unaffected (no synthetic launch template is created). Hop limit `1` here is intentionally different from the account-level default `2` in `aws_ec2_instance_metadata_defaults.baseline` — strict on templates the plugin owns, permissive at the account default. `instance_metadata_tags` is `disabled` on this template because EC2 fails a launch whose instance tag keys contain `/` when tags are exposed through IMDS, and the node template carries the required `kubernetes.io/cluster/<name>` tag; nodeadm reads its NodeConfig from user data, so nothing on the node needs tags from IMDS.

**Emission conditions**:

- Emit `baseline.tf` for every design, including EB-only, Fargate-only, and EKS designs. The baseline is workload-independent.
- Do NOT probe for existing account resources (CloudTrail trails, Config recorders, Security Hub enrollment). Collision risk is surfaced by the inline comments listed in item 8.

---

## Step 1.6: Generate `compliance.tf` (regulated estates only)

Emit `terraform/compliance.tf` **only** when `preferences.global.compliance` contains a deep-posture regime — `soc2`, `pci`, `hipaa`, or `fedramp`. `none`, `unknown`, or a list that is only `gdpr`/`ccpa` emits no file: this is the same gate Step 1.5 item 6, the Estimate compliance posture, and Clarify CQ1–CQ4 use (`gdpr`/`ccpa` alone change only the baseline retention resolved above). This is the regulated-industry posture **above** the account baseline — `baseline.tf` keeps the account-wide Config recorder, Security Hub account + FSBP, and GuardDuty detector; `compliance.tf` adds the regime's deeper controls and never re-declares a baseline resource.

Build it per Part 4 of `references/vendored/compliance/compliance-core.md`, driven by the regime and the CQ1–CQ4 answers (`global.data_classification`, `global.key_management`, `global.audit_log_retention_years`, `global.network_isolation`). Open with a file-header comment naming the regime(s) and the "delete this file before `apply` as a costed opt-out" note, then emit the triggered controls:

- `aws_kms_key.stack` (rotation enabled, alias `alias/${local.name_prefix}-stack`, key policy with an explicit account-root statement; output `kms_key_arn`) — when `global.key_management` is `cmk` or `hsm` (compliance-core Part 3 row 6/7; `hsm` still gets this key, backed by the CloudHSM custom key store below — it does not replace it). `generate-terraform-database.md` and `generate-terraform-cache.md` set `kms_key_id = aws_kms_key.stack.arn` on the RDS/Aurora storage and ElastiCache resources they emit when this key exists; without it those resources keep AWS-managed encryption and no `kms_key_id` argument.
- `aws_config_conformance_pack` — built on the baseline Config recorder (do not re-declare the recorder, its delivery channel, or its S3 bucket) and `depends_on = [aws_config_configuration_recorder_status.baseline]`, so a single `apply` cannot create the pack before the recorder it needs is running (AWS rejects that ordering).
- `aws_macie2_account` — when `global.data_classification` contains `pii`, `phi`, or `cardholder` (compliance-core Part 3 row 3; `other_regulated` alone does not trigger Macie).
- `aws_inspector2_enabler` for the account's in-use resource types (EC2, ECR, Lambda).
- `aws_guardduty_detector_feature` protection plans on the baseline detector (reference it by id; do not re-declare the detector).
- An `aws_backup_vault` with a compliance-mode `aws_backup_vault_lock_configuration` (WORM) when `global.audit_log_retention_years` ≥ 3, or `compliance` contains `hipaa` or `fedramp` regardless of the retention value (compliance-core Part 3 row 8).
- S3 Object Lock (compliance mode) on the CloudTrail and Config log buckets `baseline.tf` emits, when `global.audit_log_retention_years` ≥ 1 and `compliance` contains `pci`, `hipaa`, or `fedramp` (compliance-core Part 3 row 9).
- `aws_vpc_endpoint` interface endpoints for the in-use AWS services when `global.network_isolation` is `private_preferred` or `no_public`.
- `aws_securityhub_standards_subscription`, additive to the baseline's FSBP (and, for `pci`, PCI DSS) subscriptions: CIS AWS Foundations Benchmark for `soc2`, NIST SP 800-53 Rev 5 for `fedramp` (compliance-core Part 3 row 2). `hipaa` gets no additional standard here — Security Hub has none; the Config conformance pack (row 1) covers it.
- **High-cost opt-in — emit commented out** (excluded from the estimate total, listed "Available, not enabled"): CloudHSM (when `global.key_management` is `hsm`), Network Firewall (for `pci`/`fedramp` with `no_public`), and Shield Advanced.

Any WAF web ACL is referenced from its own resource, never duplicated here.

### Vertical controls (`design_constraints.vertical` ≠ `general`)

Read `preferences.design_constraints.vertical`. When it is not `general` **and** a real regime
is present (so `compliance.tf` is being emitted), add the triggered Part 3b **EMITTABLE**
controls additively into the same `compliance.tf`, per `references/vendored/compliance/compliance-core.md`
Part 3b, its **WORM retention preset**, and Part 4 item 6. `vertical: general` adds nothing.

- **WORM retention preset** (fintech, healthcare) on the records/transaction/audit buckets —
  `aws_s3_bucket` with `object_lock_enabled = true` + `aws_s3_bucket_object_lock_configuration`
  (`mode = "COMPLIANCE"`, `years = var.records_retention_years` = `max(CQ3, 6)` for fintech /
  the resolved CQ3 for healthcare, never hard-coded). Emit it **LIVE** (not commented-out), with
  the irreversibility caution and the two WORM variables shown in compliance-core.md Part 3b.
  Declare both WORM variables (`records_bucket_name`, `records_retention_years`) in `variables.tf`
  per that block — `records_retention_years` with **no default** — and write them into
  `terraform.tfvars.example` (`generate-terraform-finish.md` Step 11: `records_bucket_name` as a
  `TODO` placeholder, `records_retention_years` uncommented at the per-vertical floor — fintech
  `max(CQ3, 6)`, e.g. `6`; healthcare the resolved CQ3, never raised to 6), so `terraform validate`
  passes and the lock is never applied implicitly. **Opt-out note:** because both variables live in
  `variables.tf` with no default, deleting `compliance.tf` (the costed opt-out) requires **also
  removing these two variables** from `variables.tf`/tfvars — the same two-step opt-out
  `baseline.tf`'s contact variables use — or `terraform plan -input=false` fails with "No value for
  required variable `records_retention_years`" even though nothing references it. MIGRATION_GUIDE.md
  Phase 1 documents both steps, alongside the confirm-before-lock gate.
- **CloudTrail data events** (fintech, healthcare) on the records buckets — emit a **separate,
  data-events-only** `aws_cloudtrail` in `compliance.tf` (`include_management_events = false`, with
  S3 data-event selectors scoped to the records buckets). Give it its **own dedicated log bucket in
  `compliance.tf`** — an `aws_s3_bucket` (e.g. `records_trail_logs`) with PAB, SSE, versioning, and
  an `aws_s3_bucket_policy` allowing `cloudtrail.amazonaws.com` scoped by `aws:SourceArn` to the
  trail ARN **built as a literal from the fixed trail name** —
  `arn:aws:cloudtrail:${var.aws_region}:${data.aws_caller_identity.current.account_id}:trail/${var.project_name}-records`,
  never `aws_cloudtrail.<name>.arn` (referencing the trail resource makes the policy depend on the
  trail, and the trail's own `depends_on` the policy then cycles in `terraform validate`). Give the
  trail `depends_on = [aws_s3_bucket_policy.records_trail_logs]` so the policy exists before
  CloudTrail validates it, and set its `s3_bucket_name` to this bucket. Do **not** reuse
  `aws_s3_bucket.cloudtrail_logs` from `baseline.tf` (its policy is scoped to the baseline trail
  only, and pointing a second trail at it both fails at apply and makes `compliance.tf` depend on
  `baseline.tf`), and do **not** add selectors to the management-events `aws_cloudtrail.baseline`
  trail — a resource may be declared once, and a selector referencing the records bucket would break
  `terraform validate` the moment a user deletes `compliance.tf`.
- **FIPS endpoints** (govtech) — set `use_fips_endpoint = true` on **the single `provider "aws"`
  block in `main.tf`** (Step 1), gated on the vertical/regime **and** on `target_region` having FIPS
  endpoints (US / Canada / GovCloud only — see the Step 1 FIPS Region gate). In a non-FIPS Region,
  emit **nothing** for FIPS and record the unavailability in the `compliance.tf` header note and
  `generation-warnings.json`, so a `plan`/`apply` against a non-existent `*-fips` hostname cannot
  happen. Do **not** emit a second `provider "aws"` in `compliance.tf` — a duplicate provider
  configuration fails `terraform validate`. This is the one Part 3b control that edits `main.tf`
  rather than adding to `compliance.tf`; the runbook notes that a user deleting `compliance.tf`
  keeps FIPS on.
- **Data-minimization lifecycle** (edtech) — a short S3 lifecycle `expiration` on minors'-data
  buckets, emitted **commented-out** (an `expiration` deletes objects): a `# UNCOMMENT TO ENABLE —
  DELETES OBJECTS` header, a `MIGRATION_GUIDE.md` confirm step, and an expiration-days variable with
  no default (compliance-core.md Part 4 item 6). The minors'-PII Bedrock guardrail is
  **report/runbook guidance**, not an automatic emission; see compliance-core.md Part 3b edtech.
- **HUMAN-REQUIRED** Part 3b items emit **nothing** — they are flagged in the report/runbook only.

**Evidence artifact.** Whenever `compliance.tf` is emitted, also write
`$MIGRATION_DIR/terraform/compliance-evidence.json` and `compliance-evidence.csv` per
compliance-core.md **Part 8** — one row per emitted control → framework clause → driving CQ0/CQ
answer → Terraform resource address, plus the HUMAN-REQUIRED items as `emitted: false`. Include the
Part 3b (vertical) rows when `vertical ≠ general`. For a control driven by a CQ1–CQ4 value, take the
`driven_by` attribution from `preferences.json`: when that CQ ID is listed in
`metadata.vertical_biased_defaults`, the value was raised by the vertical, so write `driven_by` as a
vertical-raised default (e.g. `CQ3 audit_log_retention_years = 6 (vertical:fintech default)`) to
match the report's Vertical posture block; otherwise it is a plain user answer or regime default
(`sources.<CQ>`). Every `emitted: true` row's `terraform_resource` must name a resource
`compliance.tf`/`baseline.tf` actually contains. These two files are not Terraform and are ignored
by `terraform apply`.

---

## Step 2: Generate `variables.tf`

**Always include these global variables:**

```hcl
variable "aws_region" {
  description = "AWS region for all resources"
  type        = string
  default     = "<preferences.json.global.target_region>"
}

variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
  default     = "<heroku_app_name or migration_id>"
}

variable "environment" {
  description = "Environment name (e.g., production, staging)"
  type        = string
  default     = "<preferences.json.global.environment_naming>"
}

variable "migration_id" {
  description = "Migration run identifier"
  type        = string
  default     = "<migration_id from .phase-status.json>"
}

variable "writers_quiesced" {
  description = "Phase 6 sets this true in terraform.tfvars before any apply during failback or rollback, and leaves it true until the next intentional handoff. Fargate desired_count becomes 0. Elastic Beanstalk cannot represent 0 instances (aws:autoscaling:asg MinSize is 1-10000); the guide drains that Auto Scaling group directly and does not apply the Beanstalk environment while this is true."
  type        = bool
  default     = false
}
```

**Baseline contact variables (always include — `baseline.tf` depends on them):** the three fill-once contact emails referenced by `baseline.tf`'s alternate contacts and budget alerts. They intentionally have no `default` — `terraform plan` must fail until the customer supplies real values — and each carries a `validation` block rejecting placeholder tokens, so a copied-through `TODO-ops@example.com` fails loudly at `terraform plan` instead of silently becoming the account's security contact:

```hcl
variable "operations_email" {
  description = "Operations contact for AWS account alternate contacts (MIGRATION_GUIDE.md Phase 1)"
  type        = string

  validation {
    condition     = !strcontains(var.operations_email, "TODO") && !strcontains(var.operations_email, "example.com") && strcontains(var.operations_email, "@")
    error_message = "Set operations_email in terraform.tfvars to a real inbox (see MIGRATION_GUIDE.md Phase 1, Security baseline contacts)."
  }
}

variable "billing_email" {
  description = "Billing contact + budget alert recipient (MIGRATION_GUIDE.md Phase 1)"
  type        = string

  validation {
    condition     = !strcontains(var.billing_email, "TODO") && !strcontains(var.billing_email, "example.com") && strcontains(var.billing_email, "@")
    error_message = "Set billing_email in terraform.tfvars to a real inbox (see MIGRATION_GUIDE.md Phase 1, Security baseline contacts)."
  }
}

variable "security_email" {
  description = "Security contact for AWS account alternate contacts (MIGRATION_GUIDE.md Phase 1)"
  type        = string

  validation {
    condition     = !strcontains(var.security_email, "TODO") && !strcontains(var.security_email, "example.com") && strcontains(var.security_email, "@")
    error_message = "Set security_email in terraform.tfvars to a real inbox (see MIGRATION_GUIDE.md Phase 1, Security baseline contacts)."
  }
}
```

**Per-service variables** — Extract from `aws-design.json` `aws_config` for each designed service. Include:

- Compute: `container_image_*` (one per Fargate service of a Dockerfile app), `image_tag_*` (one per Fargate app whose `app_containerization_method` is `"cnb_heroku_builder"`, Step 5.5 — see below), `desired_count_*`, EB `instance_type_*`, `min_instances_*`, `max_instances_*`
- Database: `db_instance_class`, `db_storage_gb`, `db_engine_version`, `db_multi_az`
- Cache: `cache_node_type`, `cache_engine_version`, `cache_multi_az`
- Messaging: `msk_broker_instance_type`, `msk_broker_count`, `msk_storage_gb`
- Network: `vpc_id` (when referencing existing), `subnet_ids` (when referencing existing), `vpc_cidr` (when creating new)

**Elastic Beanstalk web runtime inputs** — For each service where `aws_service ==
"Elastic Beanstalk"` and `aws_config.process_type == "web"`, sanitize the app name
by replacing `-` with `_`, then emit that app's two variables below. Do not emit
these variables for non-web Elastic Beanstalk services. The variables intentionally
have no `default`: the generator has no evidence for either application-specific
value, and `terraform plan -input=false` must fail with Terraform's
required-variable diagnostic until the customer supplies both values.

```hcl
variable "eb_application_port_<app_sanitized>_web" {
  description = "Exact port value the <heroku_app> Elastic Beanstalk web process listens on"
  type        = string

  validation {
    condition = (
      can(regex("^[1-9][0-9]{0,4}$", var.eb_application_port_<app_sanitized>_web)) &&
      try(tonumber(var.eb_application_port_<app_sanitized>_web) <= 65535, false)
    )
    error_message = "Elastic Beanstalk application port must be an integer from 1 through 65535."
  }
}

variable "eb_health_check_path_<app_sanitized>_web" {
  description = "Exact HTTP health check path for the <heroku_app> Elastic Beanstalk web environment"
  type        = string

  validation {
    condition = (
      startswith(var.eb_health_check_path_<app_sanitized>_web, "/") &&
      length(var.eb_health_check_path_<app_sanitized>_web) <= 1024
    )
    error_message = "Elastic Beanstalk health check path must start with / and contain at most 1024 characters."
  }
}
```

Preserve both customer values exactly. Reference each variable directly from the
corresponding app's Elastic Beanstalk setting. Validate but do not trim, normalize,
convert, or replace either value, and do not derive a fallback from the source
repository.

**CNB image tag (Fargate apps built with buildpacks)** — For each app with a Fargate
service whose `app_containerization_method` is `"cnb_heroku_builder"` (Step 5.5), emit one
`image_tag_<app_sanitized>` variable instead of `container_image_*` variables. The
repository URL comes from `aws_ecr_repository.<app_name>` in `compute.tf`; a `variable`
block cannot reference a resource, so only the tag is an input. The tag is the commit SHA
the build published (`pack build … --publish`, `MIGRATION_GUIDE.md` Phase 3).

**First deployment (two-phase variable).** The same root creates the repository the image
is published to, so no image can exist before the first `terraform apply`. The variable
therefore defaults to `""` ("not published yet") instead of having no default: with the
empty value, `compute.tf` (Step 6) registers the task definition against the documented
bootstrap tag `bootstrap` (never pulled) and the ECS service runs with `desired_count = 0`.
The order `MIGRATION_GUIDE.md` documents is (a) Phase 1 `terraform apply` with the tag
unset — creates `aws_ecr_repository.<app_name>` and the service at zero tasks; (b) Phase 3
`pack build --publish` to that repository; (c) set `image_tag_<app_sanitized>` to the
published SHA in `terraform.tfvars` and `terraform apply` again — the service scales to
its designed count. Never set the tag before the image exists.

```hcl
variable "image_tag_<app_sanitized>" {
  description = "Tag of the <heroku_app> image in aws_ecr_repository.<app_name> (the commit SHA pack published). Leave empty for the first apply: the repository is created and the service starts with desired_count 0; set it after MIGRATION_GUIDE.md Phase 3 publishes the image, then apply again."
  type        = string
  default     = ""

  validation {
    condition     = var.image_tag_<app_sanitized> == "" || can(regex("^[A-Za-z0-9_.-]{1,128}$", var.image_tag_<app_sanitized>))
    error_message = "image_tag must be empty (image not published yet) or a valid ECR image tag (1-128 characters: letters, digits, _ . -)."
  }
}
```

**Naming convention:** `<resource_type>_<heroku_app>_<attribute>` (sanitize app names: replace `-` with `_`).

Use `aws_config` values from `aws-design.json` as defaults. Add Heroku source as comment:

```hcl
variable "fargate_cpu_my_web_app_web" {
  description = "Fargate CPU units for my-web-app web process"
  type        = number
  default     = 512
  # Heroku source: standard-2x dyno
}
```

---

## Step 3: Generate `outputs.tf`

```hcl
output "migration_summary" {
  description = "Summary of migrated Heroku resources"
  value = {
    source_platform   = "heroku"
    target_region     = var.aws_region
    migration_id      = var.migration_id
    services_migrated = <count of services in aws-design.json>
  }
}
```

Add per-service outputs for connection information:

```hcl
# Compute outputs — one per web app, suffixed with <app_sanitized>.
# Fargate web outputs: emit once per `alb:{heroku_app}:web` service.
# {{IF has_waf}}  (aws_wafv2_web_acl.app emitted in Step 5)
output "waf_web_acl_arn" {
  description = "Shared WAF web ACL. Express Mode ALBs are associated by hand after the first apply (README, generation-warnings.json express_alb_no_waf)."
  value       = aws_wafv2_web_acl.app.arn
}
# {{ENDIF}}

# {{IF vpc_design.mode != "existing_vpc"}}
output "nat_gateway_public_ips" {
  description = "Stable egress IPs. Hand these to every party that allowlists the Heroku space's outbound IPs (MIGRATION_GUIDE.md § Network Requirements)."
  value       = [aws_eip.nat.public_ip]
}
# {{ENDIF}}

output "alb_dns_name_<app_sanitized>" {
  description = "ALB DNS name for <heroku_app>'s Fargate web traffic"
  value       = aws_lb.<app_sanitized>_web.dns_name
}

# EB web outputs: emit once per `eb:{heroku_app}:web` service, only when a web process exists. Worker-only apps have no public EB CNAME.
output "eb_environment_url_<app_sanitized>" {
  description = "Elastic Beanstalk web environment CNAME for <heroku_app>"
  value       = aws_elastic_beanstalk_environment.<app_sanitized>_web.cname
}

# Database outputs
output "rds_endpoint" {
  description = "RDS PostgreSQL endpoint"
  value       = aws_db_instance.postgres.endpoint
  sensitive   = true
}

output "rds_proxy_endpoint" {
  description = "RDS Proxy endpoint for connection pooling"
  value       = aws_db_proxy.postgres.endpoint
  sensitive   = true
}

# Cache outputs
output "elasticache_endpoint" {
  description = "ElastiCache primary endpoint (Valkey by default)"
  value       = aws_elasticache_replication_group.redis.primary_endpoint_address
  sensitive   = true
}

# Messaging outputs
output "msk_bootstrap_brokers" {
  description = "MSK bootstrap broker connection string"
  value       = aws_msk_cluster.kafka.bootstrap_brokers_tls
  sensitive   = true
}

# {{IF has_route53_dns}}
# DNS outputs
output "dns_cutover" {
  description = "Per hostname: the Heroku app it belongs to, the zone it lives in, the AWS endpoint it cuts over to, and where Route 53 currently sends traffic"
  value = {
    for h in local.custom_domains : h => {
      heroku_app    = local.aws_targets[h].heroku_app
      zone_id       = var.hosted_zone_ids[h]
      aws_target    = local.aws_targets[h].name
      aws_weight    = var.cutover_weight
      heroku_weight = 100 - var.cutover_weight
      apex          = local.is_apex[h]
    }
  }
}
# {{ENDIF}}
```

Only emit outputs for services present in `aws-design.json`. Mark connection strings as `sensitive = true`.

Compute outputs are per web app and reference the Step 6 / `generate-terraform-beanstalk.md` resource names (`aws_lb.<app_sanitized>_web`, `aws_elastic_beanstalk_environment.<app_sanitized>_web`) — never a shared `alb_dns_name` / `eb_environment_url`, so a production/staging pair gets two distinct outputs and `generate-design-flags.md` `dns_hostnames[].output_name` names each hostname's own.

---

## Step 4: Generate `vpc.tf`

Read `aws-design.json.vpc_design.mode` to determine which path to follow.

When `vpc_design.mode == "existing_vpc"`, load `generate-terraform-vpc-existing.md` and follow its Path A.

When `vpc_design.mode == "new_vpc"`, load `generate-terraform-vpc-new.md` and follow its Path B.

**VPC rules:**

- Always use at least 2 subnets across separate AZs (per Requirement 9.4)
- Public subnets host ALBs; private subnets host Fargate, databases, caches, and messaging. The one exception is an ECS Express Mode web formation (`ecs_mode == "express"`), whose tasks sit in the public subnets because Express Mode derives the internet-facing ALB scheme from them (Step 6 Express Mode rules)
- Single NAT gateway for cost optimization (user can expand for HA post-apply); the NAT cost comment and the S3 gateway endpoint are always emitted (tf-best-practices § Networking rules 3–4)

---

## Step 5: Generate `security.tf`

Generate security groups based on `aws-design.json.vpc_design.security_groups` and the services present. When the design has an internet-facing ALB entry, an Elastic Beanstalk web environment (LoadBalanced), or an ECS Express web formation (so the operator has an ACL to associate by hand; see the Express Mode rules), `security.tf` also holds `aws_wafv2_web_acl.app`, copied from the reference HCL in tf-best-practices § Internet-facing ALB (three AWS managed rule groups, `scope = "REGIONAL"`, default action allow, cost comment included); the association lives next to the ALB in `compute.tf` (Step 6) or next to the Elastic Beanstalk web environment in `beanstalk.tf` (`generate-terraform-beanstalk.md`). An internal ALB entry (`scheme: internal`) gets no WAF association. Set `has_waf = true` whenever this paragraph emits the shared ACL; Step 3 reads it.

**Trusted IP Ranges (one ACL and one input per policy).** First normalize each entry's `aws_config.trusted_ip_ranges` (ALB entries and Elastic Beanstalk web entries alike) **per address family**: drop every `/0` entry (`0.0.0.0/0`, `::/0`; Heroku's defaults) and keep the rest. A list is **unrestricted** only when it contained `0.0.0.0/0`, because the load balancers this pack generates are IPv4-only, so `::/0` admits nothing on AWS and must not loosen the IPv4 allowlist: `["192.0.2.0/26", "::/0"]` is a restricted list whose IPv4 set holds `192.0.2.0/26`; `["0.0.0.0/0"]` and `["0.0.0.0/0", "::/0"]` are unrestricted. A restricted list whose IPv4 side is empty after normalization blocks every IPv4 client, which is what Heroku did; say so in the README. Whenever the inventory has a `space` entry (`has_private_space`), declare `variable "trusted_ip_ranges"` (`list(string)`, default `[]`, validated as CIDRs and rejecting any `/0` prefix) so the operator sees where ranges go even when none apply. For each **distinct** restricted normalized list across the entries, numbered `<n>` in encounter order, declare its own input `variable "trusted_ip_ranges_<n>"` (same type and validation, default = that list, seeded into `terraform.tfvars.example`) and emit `aws_wafv2_web_acl.app_restricted_<n>` with up to two IP sets: `aws_wafv2_ip_set.trusted_<n>_v4` (`ip_address_version = "IPV4"`, the IPv4 CIDRs of `var.trusted_ip_ranges_<n>`) and `aws_wafv2_ip_set.trusted_<n>_v6` (`"IPV6"`, the IPv6 CIDRs), each emitted only when its list is non-empty, since one IP set cannot mix versions and WAF rejects `/0`. The ACL has the same three managed rule groups, default action **allow**, plus a priority-0 rule `block-outside-trusted-ranges` with `action { block {} }` whose statement is `not_statement { or_statement { ... } }` over the `ip_set_reference_statement`s of the IP sets that exist (a single `ip_set_reference_statement` when only one does). A block at priority 0 is terminating only for untrusted sources, so allowlisted requests still pass through the managed rule groups; never use a priority-0 allow, which would skip them. Associate each ALB (Step 6) and each EB web environment (`generate-terraform-beanstalk.md`) with the ACL for its own list; entries with no effective ranges stay on `aws_wafv2_web_acl.app`. Two spaces with different lists get two inputs and two ACLs; one ACL never merges lists or blocks an unrestricted app. When no entry carries an effective list, only `variable "trusted_ip_ranges"` and the shared ACL are emitted; a value supplied later in `terraform.tfvars` then needs a re-run of Generate to produce the restricted ACL, and the README says so.

### Private Space Migration (restricted inbound rules)

When the source inventory contains Private Space resources, generate security groups that restrict inbound traffic to declared dependency CIDRs/ports only:

```hcl
# Security Groups — Restricted inbound for Private Space migration
# Only declared dependency CIDRs and ports are permitted inbound.

resource "aws_security_group" "app" {
  name_prefix = "${var.project_name}-${var.environment}-app-"
  vpc_id      = <vpc_id_reference>
  description = "Security group for migrated Heroku app (Private Space)"

  # Inbound: Only declared dependencies
  dynamic "ingress" {
    for_each = var.app_ingress_rules
    content {
      from_port   = ingress.value.port
      to_port     = ingress.value.port
      protocol    = ingress.value.protocol
      cidr_blocks = [ingress.value.cidr]
      description = ingress.value.description
    }
  }

  # Outbound: Allow all (required for Fargate tasks to pull images, etc.)
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound traffic"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-app-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

variable "app_ingress_rules" {
  description = "Ingress rules for application security group (from Private Space dependencies)"
  type = list(object({
    port        = number
    protocol    = string
    cidr        = string
    description = string
  }))
  default = [
    # Populated from aws-design.json vpc_design.security_groups[].inbound_rules
    # Example:
    # { port = 443, protocol = "tcp", cidr = "0.0.0.0/0", description = "HTTPS from internet" },
    # { port = 5432, protocol = "tcp", cidr = "10.0.0.0/16", description = "PostgreSQL from VPC" }
  ]
}
```

### Standard Migration (no Private Space)

When no Private Space is involved, generate standard security groups:

```hcl
# ALB Security Group
resource "aws_security_group" "alb" {
  name_prefix = "${var.project_name}-${var.environment}-alb-"
  vpc_id      = <vpc_id_reference>
  description = "Security group for Application Load Balancer"

  ingress {
    from_port   = 443
    to_port     = 443
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "HTTPS from internet"
  }

  ingress {
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "HTTP from internet (redirects to HTTPS)"
  }

  # {{IF has_blue_green}}  (any standard-mode Fargate web entry with release_strategy == "blue_green")
  # Inline on purpose: this group owns its rules inline, and the provider documents that mixing
  # inline rules with standalone aws_security_group_rule on one group produces conflicting plans.
  ingress {
    from_port   = 8443
    to_port     = 8443
    protocol    = "tcp"
    cidr_blocks = var.codedeploy_test_cidrs
    description = "CodeDeploy blue/green test listener"
  }
  # {{ENDIF}}

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-alb-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

# Application Security Group
resource "aws_security_group" "app" {
  name_prefix = "${var.project_name}-${var.environment}-app-"
  vpc_id      = <vpc_id_reference>
  description = "Security group for migrated application compute"

  # {{IF has_fargate}}
  ingress {
    from_port       = 0
    to_port         = 65535
    protocol        = "tcp"
    security_groups = [aws_security_group.alb.id]
    description     = "Traffic from Terraform-managed ALB (Fargate path only)"
  }
  # {{ENDIF}}
  # {{IF has_express}}  (any Fargate entry with aws_config.ecs_mode == "express")
  ingress {
    from_port   = 8080
    to_port     = 8080
    protocol    = "tcp"
    cidr_blocks = [aws_vpc.main.cidr_block]
    description = "Container port from the Express Mode-managed ALB (lives in this VPC)"
  }
  # {{ENDIF}}
  # For EB-only designs, omit ingress here. EB manages load balancer-to-instance ingress;
  # SingleInstance non-web environments do not need inbound traffic.

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-app-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

# Database Security Group
resource "aws_security_group" "database" {
  name_prefix = "${var.project_name}-${var.environment}-db-"
  vpc_id      = <vpc_id_reference>
  description = "Security group for RDS/Aurora databases"

  ingress {
    from_port       = 5432
    to_port         = 5432
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
    description     = "PostgreSQL from application compute"
  }

  # {{IF has_beanstalk_cluster}}
  # Beanstalk Cluster replicas are not in aws_security_group.app: Elastic Beanstalk
  # creates the EKS nodes and exposes no option for a pod or node security group, so
  # the only group this skill can name is the ALB's. Admit the node subnets by CIDR
  # instead — Terraform owns those subnets, so the range is known at apply time.
  ingress {
    from_port   = 5432
    to_port     = 5432
    protocol    = "tcp"
    cidr_blocks = [for s in <the Cluster environment's subnets> : s.cidr_block]
    description = "PostgreSQL from Beanstalk Cluster node subnets"
  }
  # {{ENDIF}}

  # {{IF migration_approach == "interim_cutover_data_first"}}
  # INTERIM ONLY — Heroku app still on Heroku, reaching this database.
  # Bounded allowlist, never 0.0.0.0/0. Populate interim_heroku_ingress_cidrs in
  # terraform.tfvars from MIGRATION_GUIDE.md "Interim Database Exposure" Step 2:
  # Private Space peering CIDRs, Private Space stable outbound IPs, or a
  # static-egress proxy add-on's IPs. Empty (the default) emits no rule.
  # Reset to [] and delete this block only after the Phase 6 rollback window (72 h at
  # cutover_weight = 100) — MIGRATION_GUIDE.md "Interim Database Exposure" Step 4 / Phase 7.
  # Never at cutover: after the Phase 2 database handoff Heroku dynos reach the primary over
  # this path, and a rollback depends on it.
  dynamic "ingress" {
    for_each = length(var.interim_heroku_ingress_cidrs) > 0 ? [1] : []
    content {
      from_port   = 5432
      to_port     = 5432
      protocol    = "tcp"
      cidr_blocks = var.interim_heroku_ingress_cidrs
      description = "INTERIM: PostgreSQL from Heroku static egress — remove after the rollback window"
    }
  }
  # {{ENDIF}}

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-db-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

# Cache Security Group
resource "aws_security_group" "cache" {
  name_prefix = "${var.project_name}-${var.environment}-cache-"
  vpc_id      = <vpc_id_reference>
  description = "Security group for ElastiCache"

  ingress {
    from_port       = 6379
    to_port         = 6379
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
    description     = "Redis from application compute"
  }

  # {{IF has_beanstalk_cluster}}
  # Beanstalk Cluster replicas are not in aws_security_group.app (see the database group).
  ingress {
    from_port   = 6379
    to_port     = 6379
    protocol    = "tcp"
    cidr_blocks = [for s in <the Cluster environment's subnets> : s.cidr_block]
    description = "Redis from Beanstalk Cluster node subnets"
  }
  # {{ENDIF}}

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-cache-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

# Messaging Security Group (MSK)
resource "aws_security_group" "messaging" {
  name_prefix = "${var.project_name}-${var.environment}-msk-"
  vpc_id      = <vpc_id_reference>
  description = "Security group for Amazon MSK"

  ingress {
    from_port       = 9094
    to_port         = 9094
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
    description     = "Kafka TLS from application compute"
  }

  # {{IF has_beanstalk_cluster}}
  # Beanstalk Cluster replicas are not in aws_security_group.app (see the database group).
  ingress {
    from_port   = 9094
    to_port     = 9094
    protocol    = "tcp"
    cidr_blocks = [for s in <the Cluster environment's subnets> : s.cidr_block]
    description = "Kafka TLS from Beanstalk Cluster node subnets"
  }
  # {{ENDIF}}

  ingress {
    from_port       = 9092
    to_port         = 9092
    protocol        = "tcp"
    security_groups = [aws_security_group.app.id]
    description     = "Kafka plaintext from application compute"
  }

  # {{IF has_beanstalk_cluster}}
  # Beanstalk Cluster replicas are not in aws_security_group.app (see the database group).
  ingress {
    from_port   = 9092
    to_port     = 9092
    protocol    = "tcp"
    cidr_blocks = [for s in <the Cluster environment's subnets> : s.cidr_block]
    description = "Kafka plaintext from Beanstalk Cluster node subnets"
  }
  # {{ENDIF}}

  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Allow all outbound"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-msk-sg"
  }

  lifecycle {
    create_before_destroy = true
  }
}

# {{IF migration_approach == "interim_cutover_data_first"}}
variable "interim_heroku_ingress_cidrs" {
  description = "INTERIM ONLY: bounded allowlist for the Heroku app's egress addresses while it still runs on Heroku — /32 host addresses on Paths B and C, or the Private Space CIDRs on Path A. Empty (default) emits no interim ingress rule. See MIGRATION_GUIDE.md 'Interim Database Exposure' Step 2."
  type        = list(string)
  default     = []

  validation {
    condition     = !contains(var.interim_heroku_ingress_cidrs, "0.0.0.0/0")
    error_message = "interim_heroku_ingress_cidrs must be a bounded allowlist of specific addresses; 0.0.0.0/0 is not permitted for a database port."
  }

  # Rejecting only the literal 0.0.0.0/0 would still admit an equivalent split
  # (0.0.0.0/1 + 128.0.0.0/1, and so on down to /7), so constrain the SHAPE: every
  # entry must be a well-formed CIDR with a prefix of /8 or longer. That admits
  # everything the guide prescribes — /32 host addresses and Private Space ranges,
  # up to a whole RFC 1918 10.0.0.0/8 — while no combination of permitted entries
  # can cover the internet without hundreds of lines.
  validation {
    condition = alltrue([
      for cidr in var.interim_heroku_ingress_cidrs :
      can(cidrnetmask(cidr)) && can(regex("/(8|9|[12][0-9]|3[0-2])$", cidr))
    ])
    error_message = "Each entry in interim_heroku_ingress_cidrs must be a valid IPv4 CIDR with a prefix of /8 or longer; broader prefixes cover too much of the internet for a database port."
  }
}
# {{ENDIF}}
```

**Security group rules:**

- Only emit security groups for services present in `aws-design.json`
- App SG allows traffic from Terraform-managed ALB SG for the Fargate path. For EB web environments, EB manages the load balancer security group and instance ingress rule; SingleInstance non-web environments do not need inbound traffic.
- Database/Cache/MSK SGs allow traffic from the app SG only
- ALB SG allows 80 and 443 from 0.0.0.0/0
- All SGs allow all outbound (compute needs ECR/source bundle access, package downloads, and service connectivity)
- When `migration_approach == "interim_cutover_data_first"`, the database SG additionally emits one gated `dynamic "ingress"` for the Heroku app's egress addresses. It is a bounded CIDR allowlist driven by `interim_heroku_ingress_cidrs`, defaults to emitting nothing, and must never contain `0.0.0.0/0` — the variable's `validation` block enforces this.

### IAM Roles

Generate ECS task execution and task roles:

```hcl
# ECS Task Execution Role
resource "aws_iam_role" "ecs_execution" {
  name = "${var.project_name}-${var.environment}-ecs-execution"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "ecs-tasks.amazonaws.com"
      }
    }]
  })

  tags = {
    Name = "${var.project_name}-${var.environment}-ecs-execution"
  }
}

resource "aws_iam_role_policy_attachment" "ecs_execution" {
  role       = aws_iam_role.ecs_execution.name
  policy_arn = "arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy"
}

# ECS Task Role (application permissions)
resource "aws_iam_role" "ecs_task" {
  name = "${var.project_name}-${var.environment}-ecs-task"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "ecs-tasks.amazonaws.com"
      }
    }]
  })

  tags = {
    Name = "${var.project_name}-${var.environment}-ecs-task"
  }
}

# ECS Exec (the `heroku run bash` equivalent) opens an SSM channel from the task.
resource "aws_iam_role_policy" "ecs_task_exec" {
  name = "${var.project_name}-${var.environment}-ecs-exec"
  role = aws_iam_role.ecs_task.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "ssmmessages:CreateControlChannel",
        "ssmmessages:CreateDataChannel",
        "ssmmessages:OpenControlChannel",
        "ssmmessages:OpenDataChannel"
      ]
      Resource = "*"
    }]
  })
}
```

---

## Step 5.5: Resolve the containerization method per app and generate `ecr.tf`

Run this step for every compute target (Fargate, Elastic Beanstalk, or both). It does not
depend on `generate-terraform-beanstalk.md`, so an all-Fargate plan with CNB apps still gets its `ecr.tf`. Step 6
(`compute.tf`) and `generate-terraform-beanstalk.md` (`beanstalk.tf`, deploy workflow) both consume
`app_containerization_method`.

### Containerization method per app

Read `preferences.operational.containerization_method` (default `"dockerfile"` when absent — preferences written before this field existed carry no value). Resolve the method **per app**, never once for the estate:

- `apps[].stack == "container"` **or** the app's `app_name` is listed in `preferences.operational.dockerfile_apps[]` (Clarify Q12b follow-up for a `partial` estate: the apps whose repository already has a Dockerfile, including apps that still run a Heroku buildpack stack today) → `app_containerization_method = "dockerfile"`. The app already ships a Dockerfile; keep it. Its workflow runs `docker build`, its Fargate build steps use `docker build`/`docker push`, and nothing from the CNB path is emitted for it.
- `containerization_status == "containerized"` → every app resolves to `"dockerfile"` (even if a stale preference file carries `cnb_heroku_builder`).
- Any other app (buildpack stack `heroku-22`, `heroku-24`, `heroku-26`, unknown, and not in `dockerfile_apps`) → `app_containerization_method = containerization_method`.

`dockerfile_apps` is the user's confirmed per-app Dockerfile status; `apps[].stack` is a source fact about what Heroku runs today. An app can run on `heroku-24` while its team has already prepared a Dockerfile for the migration — only `dockerfile_apps` captures that, so never infer Dockerfile status from the stack alone. Treat a `partial` estate whose preferences carry no `dockerfile_apps` (written before the field existed) as "container-stack apps only" and tell the user so in the generation summary so they can re-run Clarify if other apps already have Dockerfiles.

In a `partial` estate this is what makes the choice honest: `cnb_heroku_builder` applies to the buildpack apps only, and the apps that already have a Dockerfile are left alone. Set `has_cnb_app = true` when any app resolves to `"cnb_heroku_builder"` (the same flag `generate-design-flags.md` derives), and for each EB app record whether it resolves to CNB — Q12d, the Clarify checklist and `pipeline.tf` all apply the CodePipeline restriction only to EB apps that actually resolve to `"cnb_heroku_builder"`, never to the estate-level method.

The CNB path publishes to and pulls from ECR only; when `preferences.operational.container_registry` is `"external"` and any app resolves to CNB, **halt and inform**: Clarify Q12 rejects that combination, so this is a stale or hand-edited preferences file — ask the user to re-run Clarify or set `container_registry` to `"ecr"`. Do not emit `ecr.tf`, an ECR login step or an ECR pull policy for an external registry.

**Architecture.** Design keeps CNB apps on `x86_64` (`design-mapping.md` § "CPU
architecture resolution", warning `cnb_architecture_x86`), so `aws-design.json` carries
x86 instance types and `cpu_architecture: "X86_64"` for their formations, and every image
published for them must be `linux/amd64`. `heroku/builder:22` is published for
`linux/amd64` only, but `heroku/builder:24` and `:26` are multi-architecture (amd64 and
arm64): without `--platform`, `pack` builds for the Docker host's own architecture, so a
developer on an ARM machine (Apple silicon, Graviton) would publish an `arm64` image to
the x86 target — and the immutable-tag reuse check would then keep that image forever.
Therefore every `pack build` that publishes (the workflow and the manual/Fargate guide
snippets) passes `--platform linux/amd64`, and before an existing tag is reused its
architecture is verified (`aws ecr batch-get-image` → manifest → `architecture`
`amd64`; a mismatch stops with a clear error naming the tag so the image can be deleted
and rebuilt). Cross-architecture builds are not supported by the Cloud Native Buildpacks
project: on a host that cannot run `linux/amd64` containers the flagged build fails
instead of publishing the wrong architecture — the guide says to stop and build from an
x86 host or CI (`ubuntu-latest` is amd64) rather than drop the flag. Never emit
`runtime_platform { cpu_architecture = "ARM64" }` or a Graviton instance type for a CNB
app, whatever `preferences.workshop.cpu_architecture` says.

### `ecr.tf` — Image repositories (CNB apps, and apps with a Beanstalk Cluster service; `container_registry` `"ecr"`)

One repository per CNB Heroku app (not per process type: every process type runs the same
image with a different entrypoint), and one per app with a Beanstalk Cluster service, whatever
its containerization method: Beanstalk does not build a Cluster image, so CI pushes one image
per process type to that repository under distinct tags. Emit alongside `compute.tf` and/or
`beanstalk.tf`, whichever the app's formations land on. An app that resolves to `"dockerfile"`
and has no Cluster service gets no repository here (it keeps whatever registry it uses today).
Skip the file when no app qualifies.

When `container_registry` is `"external"` and any app has a Cluster service, **halt and inform**:
the Cluster workflow and guide push to ECR only, so ask the user to choose another compute target
for it or set `container_registry` to `"ecr"`.

```hcl
resource "aws_ecr_repository" "<app_name>" {
  name                 = "${var.project_name}/<heroku_app>"
  image_tag_mutability = "IMMUTABLE"
  image_scanning_configuration {
    scan_on_push = true
  }
}

resource "aws_ecr_lifecycle_policy" "<app_name>" {
  repository = aws_ecr_repository.<app_name>.name
  policy = jsonencode({
    rules = [{
      rulePriority = 1
      description  = "keep the last 30 images"
      selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 30 }
      action       = { type = "expire" }
    }]
  })
}

output "ecr_repository_url_<app_name>" {
  value = aws_ecr_repository.<app_name>.repository_url
}
```

For an app with a Cluster service, `countNumber` is 30 times its number of Cluster process types, so
the last 30 runs stay available for rollback.

**Selecting the process type.** A pack-built image's entrypoint is its default process
(`/cnb/process/web`); anything passed as the container _command_ becomes an argument to
that process, it does not pick another one. A process type is selected by overriding the
entrypoint with `/cnb/process/<process_type>` (the [CNB process contract](https://buildpacks.io/docs/for-app-developers/how-to/build-outputs/specify-launch-process/)). Apply this everywhere the image runs:

- Elastic Beanstalk: `Dockerrun.aws.json` `"Entrypoint": "/cnb/process/<process_type>"` and no `Command` (the CNB workflow in `generate-terraform-beanstalk.md` writes this).
- Fargate (Step 6): the task definition for a CNB app sets `image` to `"${aws_ecr_repository.<app_name>.repository_url}:${var.image_tag_<app_sanitized>}"` (a Terraform variable cannot reference a resource, so the repository URL is composed in `compute.tf` and only the tag is an input), adds `entryPoint = ["/cnb/process/<process_type>"]`, leaves `command` unset, and for the `web` container adds `environment = [{ name = "PORT", value = "8080" }]` so the process listens on the port the existing `portMappings` expose.
- EKS (`generate-eks.md`): the Deployment `image` for a CNB app is the repository from `ecr.tf` with the placeholder tag `bootstrap`, and the EKS guide publishes the image and substitutes the commit tag before `kubectl apply`. When a Deployment runs the same CNB image, set the container's `command: ["/cnb/process/<process_type>"]` — Kubernetes `command` overrides the image entrypoint — and set `PORT` to the containerPort for web.
- Local: `docker run --rm --entrypoint /cnb/process/worker <image>`.

---

## Steps 6 to 12: in separate fragment files

The remaining Terraform steps are not in this file. Each is in a fragment file of its own:

- Step 6 (`compute.tf`) is in `generate-terraform-fargate.md`.
- Step 7 (`database.tf`) is in `generate-terraform-database.md`.
- Step 8 (`cache.tf`) is in `generate-terraform-cache.md`.
- Step 9 (`messaging.tf`) is in `generate-terraform-messaging.md`.
- Steps 10 to 12 (warnings, `.gitignore` and `terraform.tfvars.example`, validation) are in
  `generate-terraform-finish.md`.

`generate.md` runs each of the Step 6 to 9 files as a fragment only when its service is in
`aws-design.json`. `generate-terraform-finish.md` runs on every design after them.
