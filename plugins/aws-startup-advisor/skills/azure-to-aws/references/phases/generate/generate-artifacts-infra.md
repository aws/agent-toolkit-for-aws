---
_fragment: artifacts-infra
_of_phase: generate
_contributes:
  - terraform/main.tf
  - terraform/baseline.tf
  - terraform/variables.tf
  - terraform/outputs.tf
  - terraform/.gitignore
  - terraform/terraform.tfvars.example
---

# Generate — Terraform Configurations

> **Fragment unit.** See `generate.md` for how it is composed into the phase.

Emits idiomatic replacement Terraform for the designed architecture. Where the
customer supplied IaC, its module structure and naming inform the output — that is
what the _declared intent_ half of discovery was for, and it is why IaC stays a
first-class source even when live discovery is authoritative for state.

Per-domain `.tf` files (compute, data, network, security) are emitted as the design
requires. They are the **open tail**: this fragment lists in `_contributes` only what
it writes unconditionally (the five core files); the domain files are governed by
this prose and the phase's `_assert`s.

Secrets are never inlined. A Key Vault entry becomes a Secrets Manager reference, and
the value stays where it was.

**Execute the steps in order. Do not skip or optimize.**

## Inputs

Read from `$MIGRATION_DIR/`:

- `aws-design.json` (REQUIRED) — `services[]` (per-resource mappings with `aws_service`,
  `aws_config`, `confidence`, `azure_type`; **may be empty** when every discovered resource
  was deferred or skipped — `design.md` allows that, Estimate carries it through, and this
  fragment then emits the core files plus `baseline.tf` only), `clusters[]` (workload
  grouping + tier), `deferred[]`, `target_region`, `cpu_architecture`.
- `preferences.json` (REQUIRED) — `design_constraints`, `data.availability`, licensing,
  identity, environment/region.
- `estimation-infra.json` (REQUIRED) — for the budget limit and the cost-tier README note.
- `azure-resource-inventory.json` (REQUIRED) — source `config` for attribute population and
  the module/naming provenance (`config.tf_module`, `config.tf_address`).

If any REQUIRED file is missing: **STOP** — "Missing required artifact: [filename]."

## Output structure

Generate `$MIGRATION_DIR/terraform/`, emitting only the domain files for domains that
have services in `aws-design.json`:

| File                       | Domain            | Contains                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| -------------------------- | ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `main.tf`                  | core              | provider, S3 backend, data sources, cost-tier header                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `baseline.tf`              | security baseline | Account-wide security baseline: alternate contacts, password policy, S3 public-access block, EBS encryption, Access Analyzer, IMDSv2 default, CloudTrail + S3 log bucket, AWS Budget, GuardDuty, and the remote-state bucket + lock table. Plus Config + Security Hub when `design_constraints.compliance` contains soc2, pci, hipaa, or fedramp. Always emitted, including when the design has no infrastructure clusters. Opting out is the three-step procedure in Step 1.5 § "Opting out of the baseline" — deleting the whole file alone breaks the root. |
| `variables.tf`             | core              | all input variables (types, defaults, placeholder-guard validation)                                                                                                                                                                                                                                                                                                                                                                                                     |
| `outputs.tf`               | core              | key resource outputs + `migration_summary`                                                                                                                                                                                                                                                                                                                                                                                                                              |
| `.gitignore`               | core              | tfstate/tfvars ignores                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `terraform.tfvars.example` | core              | one entry per variable, source-annotated                                                                                                                                                                                                                                                                                                                                                                                                                                |
| `network.tf`               | networking | VPC, subnets, security groups, ALB/NLB, NAT                         |
| `compute.tf`               | compute    | Elastic Beanstalk, ECS/Fargate, EKS, EC2, Lambda (incl. durable)    |
| `data.tf`                  | data       | RDS/Aurora, ElastiCache, DynamoDB                                   |
| `storage.tf`               | storage    | S3, EFS/FSx                                                         |
| `messaging.tf`             | messaging  | SQS, SNS, Kinesis/MSK                                               |
| `security.tf`              | security   | IAM roles, KMS keys, Secrets Manager references                     |
| `compliance.tf`            | compliance posture | Regulated-industry controls driven by the Clarify compliance sub-flow: Config conformance pack, extra Security Hub standards (CIS/NIST), Macie, Inspector, GuardDuty protection plans, CMK/CloudHSM, Backup Vault Lock, VPC endpoints, Network Firewall, WAF managed rules, Shield. Plus, when `design_constraints.vertical` ≠ `general`, the Part 3b vertical controls: the WORM records-retention preset and a separate CloudTrail **data-events** trail (both in `compliance.tf`), the data-minimization lifecycle, and FIPS endpoints — which set `use_fips_endpoint` on the single `main.tf` provider, **not** in `compliance.tf`, so deleting `compliance.tf` does not turn FIPS off. Emitted **only** when `design_constraints.compliance` has a real regime (`soc2`/`pci`/`hipaa`/`fedramp`/`gdpr`/`ccpa`); high-cost controls are commented-out (the WORM preset is emitted **live**). See `references/vendored/compliance/compliance-core.md` Part 4 (Step 1.6). Deletable before `terraform apply`. |
| `compliance-evidence.json` (+ `.csv`) | compliance evidence | Machine-readable attestation artifact: one row per emitted compliance control → the framework clause it serves → the CQ0/CQ answer that drove it → its Terraform resource address, plus the HUMAN-REQUIRED items flagged as not-emitted. Serialization of the report posture; emitted alongside `compliance.tf` (same condition). An auditor deliverable (fills the Audit-Manager gap). Not Terraform — ignored by `terraform apply`. See `references/vendored/compliance/compliance-core.md` Part 8 (Step 1.6). |
| `README.md`                | core       | cost-tier vs Terraform note (one stack, Balanced-aligned)           |

## Step 0: Build the generation manifest

Walk `aws-design.json` `services[]`. Assign each service to a target `.tf` file by
`aws_service` (canonical AWS service on the mapping):

| AWS service (from the mapping)                                   | Target file    |
| ---------------------------------------------------------------- | -------------- |
| VPC, VPC subnet, Security Group, ALB, NLB, NAT Gateway, Route 53 | `network.tf`   |
| Elastic Beanstalk, ECS, Fargate, EKS, EC2, Lambda, AWS Lambda durable functions | `compute.tf`   |
| RDS PostgreSQL, RDS MySQL, Aurora, ElastiCache, DynamoDB         | `data.tf`      |
| S3, EFS, FSx                                                     | `storage.tf`   |
| SQS, SNS, Kinesis, MSK                                           | `messaging.tf` |
| IAM Role, KMS, Secrets Manager, ECR                              | `security.tf`  |

Rules:

- **A service with `aws_service: "Deferred — specialist engagement"` is NOT generated.**
  It is carried to `generation-warnings.json` by the assembler and named in the guide.
  Optionally add `terraform/README-DEFERRED.md` with a one-line checklist.
- **A skipped service (config source / observability) emits no resource** — its
  contribution was already folded into its parent (see the App Service Plan fan-in rule).
- **`baseline.tf` is not a service mapping.** Emit it even when every service is skipped
  or deferred and `clusters[]` is empty. Core files plus `baseline.tf` are a complete
  generate in that case; do not invent a domain file to satisfy a file count.
- Every generated service must be accounted for as one element of the assembler's
  `generated[]` array (`{ azure_id, azure_type, aws_service, target_file }`, per
  `generate-assemble.md`); the assembler enforces this.

## Step 1: main.tf

- **Header comment block** (before `terraform {`): state that (1) this directory
  implements the **single** architecture in `aws-design.json`; (2) the report's
  Premium / Balanced / Optimized figures are **three pricing scenarios** on the same
  map from `estimation-infra.json`, not three stacks; (3) this Terraform is aligned
  with the **Balanced** scenario; (4) Premium/Optimized require editing the IaC.
- `terraform` block: `required_version >= 1.5.0`, `hashicorp/aws ~> 5.80` (**`~> 6.71` when any Fargate entry is `ecs_mode: "express"`** — see § Fargate services: Express Mode vs standard; **also `~> 6.71` when any entry is `AWS Lambda durable functions`**, see § Lambda durable functions), and an
  **active** (not commented-out) S3 backend block (bucket/key/region/dynamodb_table
  with `# TODO` substitution comments). The state bucket and lock table are created by
  the delimited **Remote State** section of `baseline.tf` (`aws_s3_bucket.tfstate`,
  `aws_dynamodb_table.tfstate_lock`). README documents the two-step `init -backend=false`
  bootstrap that targets those resources, and the baseline opt-out procedure (Step 1.5
  § "Opting out of the baseline"), which keeps that section.
- `provider "aws"`: `region = var.aws_region`, `default_tags` with Project,
  Environment, ManagedBy, MigrationId.
- Data sources: `aws_caller_identity`, `aws_region`, `aws_availability_zones`,
  `aws_partition` (`data "aws_partition" "current" {}` — every AWS-managed policy ARN is
  built from `data.aws_partition.current.partition`, never a literal `arn:aws:`, so a
  `fedramp` design that targets GovCloud resolves to `arn:aws-us-gov:`).

## Step 1.5: Generate baseline.tf

Always emitted, including when `aws-design.json` has no infrastructure clusters and no
generatable services. The baseline is workload-independent account controls. It is not
driven by `clusters[]`. Users who do not want it follow § "Opting out of the baseline"
below — deleting the file alone is not a complete opt-out, because the file also owns the
remote-state producers and the three contact variables have no defaults. Do not probe for
an existing trail, Config recorder, or Security Hub enrollment; collision risk is an
inline comment.

This is the same account file `gcp-to-aws` emits. Read compliance from Azure's field,
`preferences.json` → `design_constraints.compliance`, not from a root `compliance` key.
If the value is an object, use its `value` array. Normalize `[]`, absent, and `["none"]`
as no frameworks. `["unknown"]` does not add Config or Security Hub.

1. **Compute retention.** Take `max()` across declared frameworks (90 if none apply):
   absent / `[]` / `none` → 90; `soc2` → 365; `pci` → 365; `hipaa` → 2190;
   `fedramp` → 1095; `gdpr` → 365.
2. **Compute budget limit.** Read `estimation-infra.json` → `projected_costs.aws_monthly_balanced`
   (the Balanced total this skill's Estimate asserts). `budget_limit = max(50, ceil(aws_monthly_balanced * 1.2))`.
   If the file or key is missing, use `50` and say so in an inline comment. That
   limit is a floor on the priced workload. Estimate does not roll CloudTrail log
   storage, GuardDuty, or Config and Security Hub into `aws_monthly_balanced`, so
   the budget is not a price of those controls.
3. **Header.** If compliance contains `soc2`, `pci`, `hipaa`, or `fedramp`, emit the
   compliance-expansion header. Otherwise emit the base header. Both name the resolved
   `cloudtrail_retention_days` and note that per-unit rates in the cost comments were
   verified against the AWS Pricing API for us-east-1 on 2026-05-04.
4. **Start the file** with that header and:

   ```hcl
   locals {
     cloudtrail_retention_days = <N>
     baseline_tags = {
       Project     = var.project_name
       Environment = var.environment
       ManagedBy   = "terraform"
       MigrationId = var.migration_id
       Component   = "security-baseline"
     }
   }
   ```

5. **Always-on resources**, in this order. Tag each with `local.baseline_tags` where the
   type supports tags. `aws_account_alternate_contact` requires `name`, `title`, and
   `phone_number` as well as the email: pin the name and title, and set
   `phone_number = "+1-555-0100"` with a comment to replace it after apply.
   - `aws_account_alternate_contact.operations` (ACCT.01; `email_address = var.operations_email`)
   - `aws_account_alternate_contact.billing` (ACCT.01; `email_address = var.billing_email`)
   - `aws_account_alternate_contact.security` (ACCT.01; `email_address = var.security_email`)
   - `aws_iam_account_password_policy.baseline` (ACCT.06; length 14, reuse prevention 24,
     max age 90, all four character classes, `hard_expiry = false`)
   - `aws_s3_account_public_access_block.baseline` (ACCT.08; all four flags `true`)
   - `aws_ebs_encryption_by_default.baseline` (defense-in-depth; `enabled = true`)
   - `aws_accessanalyzer_analyzer.baseline` (ACCT.11; `type = "ACCOUNT"`)
   - `aws_ec2_instance_metadata_defaults.baseline` (defense-in-depth; `http_tokens = "required"`,
     `http_put_response_hop_limit = 2`)
   - `aws_cloudtrail.baseline` (ACCT.07; name `${var.project_name}-baseline`, which must
     match the bucket policy `aws:SourceArn`; multi-region; management events only;
     `enable_log_file_validation = true`; `depends_on` the bucket policy)
   - `aws_s3_bucket.cloudtrail_logs` plus public-access block, SSE, versioning, lifecycle
     (expiration `local.cloudtrail_retention_days`), and a bucket policy restricting
     `cloudtrail.amazonaws.com` by `aws:SourceArn`
   - `aws_budgets_budget.monthly_spend` (ACCT.10; `limit_amount` from item 2; notifications
     at 50/80/100% ACTUAL to `var.billing_email`)
   - `aws_guardduty_detector.baseline` (defense-in-depth; `enable = true`;
     `finding_publishing_frequency = "FIFTEEN_MINUTES"`)
6. **Compliance-conditional**, only when compliance contains `soc2`, `pci`, `hipaa`, or
   `fedramp`, emitted directly after the always-on resources and **before** the Remote
   State section (item 7), wrapped in `########## Compliance-Conditional ##########` /
   `########## End Compliance-Conditional ##########`:
   - `aws_iam_role.config` trusted by `config.amazonaws.com`, plus an
     `aws_iam_role_policy_attachment` whose `policy_arn` is derived from the target
     partition, never hard-coded:
     `"arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AWS_ConfigRole"`
     (the `data "aws_partition" "current"` source is emitted in `main.tf`, Step 1). This
     resolves to `arn:aws:…` in commercial regions and `arn:aws-us-gov:…` in GovCloud —
     required for `fedramp`, whose region choice lands in GovCloud, where a literal
     `arn:aws:` ARN cannot be attached. Same pattern as the GCP emitter. The underscore in
     `AWS_ConfigRole` is required; `AWSConfigRole` is a deprecated name and fails apply.
   - `aws_config_configuration_recorder.baseline` with `all_supported = true` and
     `include_global_resource_types = true`
   - `aws_config_delivery_channel.baseline` and `aws_config_configuration_recorder_status.baseline`
   - `aws_s3_bucket.config_logs` plus public-access block, SSE, versioning, lifecycle, and a
     bucket policy for `config.amazonaws.com`
   - `aws_s3_bucket.s3_access_logs` — a dedicated S3 server-access-log sink — plus public-access
     block, SSE-S3 (`aws_s3_bucket_server_side_encryption_configuration` with
     `sse_algorithm = "AES256"` — **not** `aws:kms`: S3 server access logging requires the
     destination bucket to use SSE-S3, and a KMS-encrypted destination can reject the
     log-delivery writes), no Object Lock default retention, versioning, lifecycle, and a bucket
     policy granting `logging.s3.amazonaws.com`
     `s3:PutObject` scoped by `aws:SourceAccount = data.aws_caller_identity.current.account_id`.
     The sink is itself exempt from access logging (it is the log target); the policy gate's
     `compliance_s3_access_logging` rule accepts this because per-bucket coverage is authoring-only.
   - `aws_s3_bucket_logging.cloudtrail_logs`, `aws_s3_bucket_logging.config_logs`, and
     `aws_s3_bucket_logging.tfstate` — each with
     `target_bucket = aws_s3_bucket.s3_access_logs.id` and a distinct `target_prefix`, so every
     baseline bucket (CloudTrail, Config, remote state) is logged, matching the posture's "every
     bucket the stack creates".
     **Required:** a regulated run (`pci`/`hipaa`/`fedramp`) whose only buckets are these
     account-baseline buckets would otherwise emit `aws_s3_bucket` with no access logging anywhere
     and fail the `compliance_s3_access_logging` gate on output that followed every instruction.
     Emitting these keeps the regulated baseline-only stack `POLICY_OK`.
   - `aws_securityhub_account.baseline`
   - `aws_securityhub_standards_subscription.fsbp` always in this section
   - `aws_securityhub_standards_subscription.pci_dss` only when compliance contains `pci`
   - Do not emit a NIST 800-53 subscription, including for `hipaa` or `fedramp`
7. **Remote state**, always the **final** section of the file — after the always-on
   resources and after the compliance-conditional section when one was emitted (same
   resources GCP puts in this file; do not also emit them in `security.tf`), wrapped in
   `########## Remote State — keep this section when opting out of the baseline ##########` /
   `########## End Remote State ##########`:
   `aws_s3_bucket.tfstate`, versioning, SSE (`aws:kms`), public-access block, and
   `aws_dynamodb_table.tfstate_lock` (`PAY_PER_REQUEST`, hash key `LockID`). Bucket name
   `${var.project_name}-${var.environment}-tfstate-${data.aws_caller_identity.current.account_id}`.
   Lock table name `${var.project_name}-${var.environment}-tfstate-lock`. Tag with a
   literal `{ Component = "terraform-state" }` (the provider `default_tags` supply the
   rest) — **not** `local.baseline_tags`, no `local.cloudtrail_retention_days`, and no
   `var.*_email` reference, so the section stands alone once everything outside the two
   markers is removed. Nothing follows `########## End Remote State ##########`.
8. **Lifecycle.** Omit the `STANDARD_IA` transition when retention is under 90 days. Omit
   `GLACIER` when retention is under 365 days. Apply both rules to the CloudTrail bucket
   and, when emitted, the Config bucket.
9. **Comments.** Each alternate contact points at its tfvars variable. CloudTrail warns
   about an existing trail. The budget states `max(50, ceil(aws_monthly_balanced * 1.2))`.
   GuardDuty notes the 30-day trial and about $2–25/month after. Config notes
   $0.003 per configuration item. Security Hub notes the 30-day trial and about $1–15/month
   after. Every defense-in-depth resource (EBS encryption, IMDSv2, GuardDuty, Config,
   Security Hub) includes the literal token `defense-in-depth`.
10. **Launch templates** (Step 3, not in this file): every `aws_launch_template` for
    ECS-EC2, EKS nodes, or EC2 sets `http_tokens = "required"` and
    `http_put_response_hop_limit = 1`. Fargate and Lambda get no synthetic launch template.

`gdpr` changes retention only. It does not add Config or Security Hub. An empty compliance
value emits none of the `aws_config_*` or `aws_securityhub_*` resources.

### Opting out of the baseline

The opt-out is an operator action on the emitted root, after Generate and before
`terraform apply`. It has three steps, and all three are needed — the first alone leaves a
root that does not plan:

1. **In `terraform/baseline.tf`, delete everything outside the
   `########## Remote State` / `########## End Remote State` markers** — the header, the
   `locals` block, the always-on resources, and the whole
   `########## Compliance-Conditional` … `########## End Compliance-Conditional` section
   when present (its Config bucket lifecycle reads `local.cloudtrail_retention_days`, so
   leaving it behind without the `locals` block does not plan, and leaving it behind at all
   is not an opt-out). Keep only the Remote State section: `main.tf`'s active S3 backend
   and the README bootstrap both depend on `aws_s3_bucket.tfstate` and
   `aws_dynamodb_table.tfstate_lock`, and nothing else declares them. Deleting the whole
   file removes the backend's producers.
2. **Remove `operations_email`, `billing_email`, and `security_email`** from
   `variables.tf` and their rows from `terraform.tfvars.example`. They have no defaults,
   so left in place `terraform plan` fails on them even though nothing references them;
   they are referenced only from `baseline.tf`, so removing them leaves no dangling
   `var.*`.
3. **Leave `main.tf`, `variables.tf`'s other inputs, and the domain files untouched.**
   `data.aws_partition.current` stays in `main.tf` whether or not Config is emitted.

Write this procedure, as three numbered steps, into `terraform/README.md` next to the
bootstrap section; `generate-artifacts-docs.md` points the runbook's Prerequisites at it.
The emitter keeps the procedure valid by construction: the Remote State section is
self-contained and is always the last section of the file, after the compliance-conditional
section when one exists (items 6–7), and the three contact variables are referenced only
inside `baseline.tf` (Step 2) — never from `security.tf`, a domain file, or an output.

## Step 1.6: Generate compliance.tf (regulated posture)

Emit **only** when `preferences.json` → `design_constraints.compliance` contains a real regime
(`soc2`/`pci`/`hipaa`/`fedramp`/`gdpr`/`ccpa`). For `[]`/`["none"]`/`["unknown"]`, do **not**
create the file. Load `references/vendored/compliance/compliance-core.md` and emit `compliance.tf`
per its **Part 4**:

- One capability per that file's Part 3 row whose trigger holds, read from `preferences.json` →
  `design_constraints` (`compliance`, `data_classification`, `key_management`,
  `audit_log_retention_years`, `network_isolation`). The CQ keys are absent on a run whose Clarify
  predates the follow-up sub-flow — fall back to that file's Part 2 per-regime defaults and note it.
- **Do not duplicate `baseline.tf`.** The management-events CloudTrail, GuardDuty (detector), the
  Config recorder, and the FSBP/PCI Security Hub subscription stay in the Step 1.5
  compliance-conditional section (items 6–7) — except the Part 3b data-events-only trail this step
  emits separately in `compliance.tf` (vertical controls below). `compliance.tf` adds the Config
  conformance pack, the CIS/NIST standards, Macie, Inspector, the GuardDuty feature toggles,
  CMK/CloudHSM, Backup Vault Lock, VPC endpoints, Network Firewall, WAF managed rules, and Shield —
  each only when triggered.
- Wrap the body in `########## Compliance Posture ##########` /
  `########## End Compliance Posture ##########`.
- Emit high-cost controls (CloudHSM, Network Firewall, Shield Advanced) **commented-out** with a
  `# UNCOMMENT TO ENABLE — <cost>` header, so no startup silently provisions a $284–3,000/mo
  resource. Carry the `defense-in-depth` token and a cost-disclosure comment on every control, the
  same convention `baseline.tf` uses.
- **Vertical controls (`design_constraints.vertical` ≠ `general`).** Read `vertical` from
  `preferences.json` and emit the triggered Part 3b **EMITTABLE** controls additively into the same
  `compliance.tf` (compliance-core.md Part 4 item 6):
  - **WORM retention preset** (fintech, healthcare) on the records/transaction/audit buckets —
    `aws_s3_bucket` with `object_lock_enabled = true` + `aws_s3_bucket_object_lock_configuration`
    (`mode = "COMPLIANCE"`, `years` = `max(CQ3, 6)` for fintech / the resolved CQ3 for healthcare,
    never hard-coded). Emit it **LIVE** (not commented-out), with the irreversibility caution and the
    `records_retention_years` variable shown in compliance-core.md Part 3b. Declare both WORM
    variables (`records_bucket_name`, `records_retention_years`) in `variables.tf` per that block —
    `records_retention_years` with **no default** — and write the per-vertical value into
    `terraform.tfvars.example` (fintech the `max(CQ3, 6)` floor, e.g. `6`; healthcare the resolved
    CQ3, never raised to 6), so `terraform validate` passes and the lock is never applied implicitly.
    The runbook (`MIGRATION_GUIDE.md`) carries the confirm-before-lock gate.
  - **CloudTrail data events** (fintech, healthcare) on the records buckets — emit a **separate,
    data-events-only** `aws_cloudtrail` in `compliance.tf` (`include_management_events = false`,
    with the S3 data-event selectors scoped to the records buckets). Give it its **own dedicated
    log bucket in `compliance.tf`** — an `aws_s3_bucket` (e.g. `records_trail_logs`) with PAB, SSE,
    versioning, and an `aws_s3_bucket_policy` allowing `cloudtrail.amazonaws.com` scoped by
    `aws:SourceArn` to the trail ARN **built as a literal from the fixed trail name** —
    `arn:${data.aws_partition.current.partition}:cloudtrail:${var.aws_region}:${data.aws_caller_identity.current.account_id}:trail/<name>`,
    never `aws_cloudtrail.<name>.arn` (referencing the trail resource makes the policy depend on the
    trail, and the trail's own `depends_on` the policy then cycles in `terraform validate`). Give the
    trail `depends_on = [aws_s3_bucket_policy.records_trail_logs]` so the policy exists before
    CloudTrail validates it (else `InsufficientS3BucketPolicyException` at apply), and set the trail's
    `s3_bucket_name` to this bucket. Do **not** reuse `aws_s3_bucket.cloudtrail_logs` from `baseline.tf`
    (Step 1.5 item 5): its policy is scoped by `aws:SourceArn` to the baseline trail
    (`aws_cloudtrail.baseline`) only, and pointing a second trail at it both fails at apply and makes
    `compliance.tf` depend on `baseline.tf`. A dedicated bucket keeps `compliance.tf` self-contained
    and deletable. Do **not**
    add selectors to the baseline trail (management-events only): a resource may be declared once, and
    a selector referencing the records bucket would break `terraform validate` the moment a user
    deletes `compliance.tf`.
  - **FIPS endpoints** (govtech) — set `use_fips_endpoint = true` **conditionally on the single
    `provider "aws"` block in `main.tf`** (Step 1), gated on the vertical/regime **and only when
    `var.aws_region` is a Region that offers FIPS endpoints**. AWS publishes FIPS 140-2/3 endpoints
    only for US (`us-east-1`, `us-east-2`, `us-west-1`, `us-west-2`), Canada (`ca-central-1`,
    `ca-west-1`) and GovCloud (`us-gov-east-1`, `us-gov-west-1`); in any other Region,
    `use_fips_endpoint = true` points the provider at a `*-fips` hostname that does not exist, so
    `plan`/`apply` fails even though `validate` passes. This is azure's FIPS Region gate, consistent
    with the shared FIPS Region rule in `references/vendored/compliance/compliance-core.md` Part 4
    item 6. In a non-FIPS Region, emit **nothing** for FIPS: do not touch the provider block, record
    the unavailability in the `compliance.tf` header note, and **report a `warnings[]` entry**
    `{ code: "fips_region_unavailable", subject: <target Region>, detail }` **to the assembler** (the
    `detail` states FIPS endpoints were requested by the govtech vertical but are unavailable there and
    the user must choose a US / Canada / GovCloud Region to use them). This fragment does **not** write
    `generation-warnings.json` itself — the assembler is its single creator and writes the entry as
    given, the same handoff the scripts fragment uses for `ENGINE_NOT_SUPPORTED` (see
    `generate-assemble.md` Step 1). A Region-skipped FIPS is recorded `emitted: false` with a `reason`
    naming the non-FIPS Region in `compliance-evidence.json` (evidence-row shape below), matching the
    warning, so the evidence file and the report agree it was not applied. Do **not** emit a second `provider "aws"` in
    `compliance.tf` — a duplicate provider configuration fails `terraform validate`. This is the one
    Part 3b control that edits `main.tf` rather than adding to `compliance.tf`; note it in the runbook
    so a user deleting `compliance.tf` knows FIPS stays on (when it was emitted).
  - **Data-minimization lifecycle** (edtech) — a short S3 lifecycle `expiration` on minors'-data
    buckets, emitted **commented-out** (an `expiration` deletes objects): a `# UNCOMMENT TO ENABLE
    — DELETES OBJECTS` header, a `MIGRATION_GUIDE.md` confirm step, and an expiration-days variable
    with no default (compliance-core.md Part 4 item 6). The minors'-PII Bedrock guardrail is
    **report/runbook guidance**, not an automatic emission: the AI handoff carries only
    `target_region` and `compliance` (not `vertical`/`data_classification`), so the PII guardrail
    block (ai-security-core.md row 2) fires on its own only when a real regime drives it — for
    pure-edtech with no regime, the report flags enabling it as a manual step. See
    compliance-core.md Part 3b edtech.
  - **HUMAN-REQUIRED** Part 3b items emit **nothing** — they are flagged in the report/runbook only.
- **Evidence artifact.** Whenever `compliance.tf` is emitted, also write
  `$MIGRATION_DIR/terraform/compliance-evidence.json` and `compliance-evidence.csv` per
  compliance-core.md **Part 8** — one row per emitted control → framework clause → driving
  CQ0/CQ answer → Terraform resource address, plus the HUMAN-REQUIRED items as `emitted: false`.
  Include Part 3b (vertical) rows when `vertical ≠ general`. A govtech FIPS control **skipped because
  the target Region has no FIPS endpoints** — azure's FIPS Region gate, mirroring the shared rule in
  compliance-core.md Part 4 item 6 — is likewise recorded as an **environmental-skip `controls[]`
  row**: `layer: "vertical"`, `terraform_resource: null`, `emitted: false`, and a non-null `reason`
  naming the non-FIPS Region (distinct from `human_required[]`, which is work the tool structurally
  cannot do). The `reason` field is azure's own addition to the evidence row here, pending the shared
  Part 8 formalizing it (and the matching `reason` CSV column) in #998; until then the CSV view keeps
  its six-column shape and the skip's reason lives in the JSON evidence. It matches the
  `generation-warnings.json` entry (code `fips_region_unavailable`), so the evidence file and the
  report agree it was not applied. Every `emitted: true` row's
  `terraform_resource` must name a resource `compliance.tf`/`baseline.tf` actually contains.
- `compliance.tf` is workload-independent account/posture configuration with no remote-state or
  root dependency, so it is freely deletable before `terraform apply` (unlike `baseline.tf`, which
  takes the Step 1.5 opt-out procedure). `compliance-evidence.json`/`.csv` are not Terraform and
  are ignored by `terraform apply`.

## Step 2: variables.tf + tfvars.example + .gitignore

- **Global vars (always):** `aws_region` (from `preferences.json` target region),
  `project_name`, `environment`, `migration_id`, and the fill-once contacts
  `operations_email`, `billing_email`, `security_email` (`type = string`, **no default**).
  Put all three in `terraform.tfvars.example` with `example.com` placeholders so the
  placeholder guard below rejects them at plan. Reference the three **only from
  `baseline.tf`** (alternate contacts, budget subscriber) — never from a domain file or an
  output — so the opt-out in Step 1.5 can remove them without leaving a dangling `var.*`.
- **Per-service vars:** extract configurable values from each service's `aws_config`
  (instance classes, sizes, engine versions, capacities). Infer types; use `aws_config`
  values as defaults; deduplicate shared vars. Annotate each with its Azure source as a
  comment, e.g. `# Azure source: Standard_D2s_v3 (Microsoft.DBforPostgreSQL/flexibleServers)`.
- **Placeholder guards (REQUIRED):** every variable that ships a placeholder in
  `terraform.tfvars.example` and whose value cannot be inferred MUST carry a `validation`
  block rejecting the placeholder token (`TODO`, `ACCOUNT_ID`, `<`, `example.com`), so the
  failure happens loudly at `terraform plan` with a message naming the tfvars key. This is
  the azure-specific fill-once set: any DB admin credential is a Secrets Manager reference,
  never a variable default.
- Emit `terraform.tfvars.example` (one line per variable, source-annotated, descriptive
  placeholders — never empty) and `.gitignore` (`terraform.tfvars`, `*.tfvars`,
  `!terraform.tfvars.example`, `.terraform/`, `*.tfstate*`).

## Step 3: Per-domain .tf files

### Step 3.0 — Apply AWS authoring posture (before writing)

**Before generating any `.tf`, invoke the `tf-best-practices` skill** for its authoring
posture — it is the single source of truth for "what good AWS Terraform looks like."
Treat it as a **black box**: tell it you are about to author `terraform/` (the
authoring/pre-generation context), pass the caller context below, and emit Terraform
that satisfies whatever posture it returns. Do NOT reach into its files.

Caller context to pass:

- **`compliance`** — `preferences.json` → `design_constraints.compliance` (array; may be
  empty/absent). `[]`, absent, and `["none"]` ⇒ no compliance-conditional hardening.
  `["unknown"]` ⇒ same catalog as none, plus the report caveat. Named frameworks ⇒
  hardening from `tf-best-practices`.
- **`aws_config` values** — instance classes, CPU/memory, storage, engine versions per
  service. The posture constrains shape, not numbers.

### Step 3.1 — azure-source glue (NOT AWS posture)

For each domain with services in the manifest, populate resource attributes from
`aws_config` and apply these azure-specific rules the skill cannot own:

- **Confidence comments:** `confidence: inferred` → `# Tailored to your setup — verify
  (JSON confidence: inferred)`; `deterministic` → optional `# Standard pairing`.
- **CPU architecture:** read `aws-design.json` `cpu_architecture` (azure default is
  **x86_64**, not Graviton — Windows/.NET fleets). `cpu_architecture` governs **COMPUTE
  ONLY** (ECS/Lambda/EC2/EKS/Elastic Beanstalk). Emit x86 instance/compute classes and, on
  compute, an inline note citing the x86 rationale. Only emit ARM64 (`arm64` Lambda,
  `ARM64` ECS `runtime_platform`, Graviton instance types) when the design explicitly set
  Graviton as an optimization.
  - **Managed DB/cache default to Graviton regardless of `cpu_architecture`; the x86 opt-out
    does NOT propagate to database/cache.** Emit the exact Graviton class the design/estimate
    chose (e.g. `db.m6g.large`, `cache.t4g.*`) so generate == estimate == design — never
    rewrite a managed RDS/Aurora/ElastiCache class to x86 because the fleet opted out. This is
    the shared graviton limitation (Graviton on managed DB/cache has no compatibility risk, so
    the opt-out is a consistency choice that stops at compute), matching gcp.
- **App Service Plan fan-in (critical):** one `Microsoft.Web/serverfarms` maps to ONE
  compute target (one `aws_elastic_beanstalk_environment` or one Fargate service), sized
  from the PLAN's SKU + instance count — NOT one per web app. Each `Microsoft.Web/sites`
  folded into the plan contributes its runtime + app settings to that single target's
  configuration; it emits **no** compute resource of its own. Never multiply compute by
  the app count. (This is why the fan-in fold happened in Design; honor it here.)
- **Secrets:** a Key Vault secret becomes an `aws_secretsmanager_secret` +
  `aws_secretsmanager_secret_version` whose value is a placeholder/`var` reference or a
  `# fill in Secrets Manager` note — **never** the source secret value. The Secrets Manager
  secret `name` equals the Key Vault secret name. Every
  `aws_secretsmanager_secret_version` carries `lifecycle { ignore_changes = [secret_string] }`,
  so the value that `scripts/04-migrate-secrets.sh` writes is not reset by a later apply. A Key Vault _key_
  becomes a `aws_kms_key`. App settings that referenced a Key Vault secret reference the
  Secrets Manager ARN.
- **Storage:** a Blob Storage container/account becomes an `aws_s3_bucket` emitted per the
  skill's posture. **Every** emitted `aws_s3_bucket` gets a matching
  `aws_s3_bucket_versioning` set to `Enabled`, PLUS server-side encryption
  (`aws_s3_bucket_server_side_encryption_configuration`) and an
  `aws_s3_bucket_public_access_block` (all four flags `true`) — and CloudFront/OAC for a
  public bucket, compliance-conditional access logging. Never emit a bare `aws_s3_bucket`
  without its versioning/SSE/public-access-block companions. Populate bucket names/lifecycle
  from design.
- **Availability:** read `preferences.json` `data.availability`. `multi-az-ha` /
  `multi-region` → Aurora (or Multi-AZ RDS) per the design; `single-az` → single-AZ RDS.
  Do not upgrade beyond what the design chose.
- **Elastic Beanstalk** (App Service → EB): emit one `aws_elastic_beanstalk_application`
  and one `aws_elastic_beanstalk_environment`, resolving `solution_stack_name` with a
  `data "aws_elastic_beanstalk_solution_stack"` source (do not paste a human-readable
  platform label). Emit the EB instance profile it references (`aws_iam_role` +
  `aws_iam_instance_profile` + an `aws_iam_role_policy_attachment` whose `policy_arn` is
  `"arn:${data.aws_partition.current.partition}:iam::aws:policy/AWSElasticBeanstalkWebTier"`
  — partition-derived like the Config role in Step 1.5, never a literal `arn:aws:`, so a
  `fedramp` App Service design resolves to `arn:aws-us-gov:`). Emit `setting` blocks for
  IamInstanceProfile, SecurityGroups, InstanceType, EnvironmentType, VPCId/Subnets, and
  (LoadBalanced) `LoadBalancerType = application`.
- **Networking:** emit VPC/subnets/SGs from the design; wire an ALB only if the design has
  a public edge (App Gateway / Front Door / public LB). **Do not double-count** an ALB the
  EB environment already provisions — the double-balancer trap.
- **Tag every resource:** Project, Environment, ManagedBy, MigrationId.

## Step 4: outputs.tf

Output identifiers for key resources (VPC ID, DB endpoint, EB env URL, EKS cluster name),
a **`secret_names`** output when the design has Key Vault secrets (each Secrets Manager secret
is named exactly as its Key Vault secret, so the map sends each name to itself and one name
serves `scripts/04-migrate-secrets.sh` on both sides), plus a **`migration_summary`** object with at least: `aws_region`, `environment`,
`migration_id`, `service_count` (resources actually emitted in this `terraform/`),
`accounted_count` (= `generation-warnings.json.accounted`: generated + deferred +
skipped/folded — the SAME figure the report body states, so the Terraform summary, the
report body, and `generation-warnings.json` all agree), `aligned_with_estimate_tier` =
`"balanced"`, `cost_scenarios_modeled_in_terraform` = `"design_baseline_only"`.
Description on every output.

## Step 5: Self-check

- [ ] No default-VPC references; all resources use the created VPC.
- [ ] No secret VALUE from the inventory in any `.tf`; secrets are Secrets Manager refs.
- [ ] No leftover `{{VARIABLE}}` tokens; user-supplied values are `var.*` with validation.
- [ ] Every variable has `type` + `description`; every output has `description`.
- [ ] Region from `var.aws_region`, never hardcoded.
- [ ] Exactly ONE compute target per App Service Plan (fan-in honored).
- [ ] Every `aws_s3_bucket` has a matching `aws_s3_bucket_versioning` (Enabled), SSE, and
      public-access-block resource — no bare bucket.
- [ ] `terraform/README.md` exists with the cost-tier vs Terraform note.
- [ ] `main.tf` begins with the Balanced-alignment header block.
- [ ] `baseline.tf` exists even when `aws-design.json` has no infrastructure clusters.
- [ ] `baseline.tf` contains `aws_account_alternate_contact` for OPERATIONS, BILLING, and
      SECURITY, plus `aws_iam_account_password_policy`, `aws_s3_account_public_access_block`,
      `aws_ebs_encryption_by_default`, `aws_cloudtrail`, `aws_guardduty_detector`,
      `aws_accessanalyzer_analyzer`, `aws_ec2_instance_metadata_defaults`,
      `aws_budgets_budget`, `aws_s3_bucket.tfstate`, and `aws_dynamodb_table.tfstate_lock`.
- [ ] `cloudtrail_retention_days` is a positive integer, and the CloudTrail log lifecycle
      expiration equals `local.cloudtrail_retention_days`.
- [ ] `aws_budgets_budget.monthly_spend.limit_amount` equals
      `max(50, ceil(projected_costs.aws_monthly_balanced * 1.2))` as a string.
- [ ] When compliance contains soc2, pci, hipaa, or fedramp, `baseline.tf` contains the
      Config recorder, delivery channel, recorder status, Security Hub account, and the
      FSBP standards subscription. PCI adds the PCI DSS subscription. No `nist-800-53`
      subscription. Empty compliance, `none`, or only `gdpr` emits no `aws_config_*` or
      `aws_securityhub_*` resources.
- [ ] `baseline.tf` does not contain invented control IDs (`ACCT.IAM`, `ACCT.S3`,
      `ACCT.EBS`, `ACCT.CT`, `ACCT.GD`, `ACCT.CFG`, `ACCT.SH`, `WKLD.EC2.01`) and does not
      mention Trusted Advisor.
- [ ] The state bucket and lock table are not also declared in `security.tf`.
- [ ] The opt-out holds by construction: `baseline.tf`'s remote-state resources sit inside
      the `########## Remote State` / `########## End Remote State` markers, that section is
      the last thing in the file (the `########## End Compliance-Conditional ##########`
      marker, when present, precedes `########## Remote State`; nothing follows
      `########## End Remote State ##########`), and the section references neither
      `local.baseline_tags`, `local.cloudtrail_retention_days`, nor any `var.*_email`;
      `var.operations_email`,
      `var.billing_email`, and `var.security_email` appear in no file other than
      `baseline.tf` (and their declarations in `variables.tf`); `terraform/README.md`
      carries the three-step opt-out next to the bootstrap section.
- [ ] `main.tf` declares `data "aws_partition" "current"`, and no `.tf` file contains a
      literal `arn:aws:` for an AWS-managed policy — the Config role attachment reads
      `arn:${data.aws_partition.current.partition}:iam::aws:policy/service-role/AWS_ConfigRole`
      and the Elastic Beanstalk instance-profile attachment, when emitted, reads
      `arn:${data.aws_partition.current.partition}:iam::aws:policy/AWSElasticBeanstalkWebTier`.
- [ ] When `aws-design.json` `services[]` is empty (every resource deferred or skipped), the
      output is the core files plus `baseline.tf`, `aws_budgets_budget.monthly_spend` is
      `"50"` (Balanced total is 0), and no domain file was invented.

## Step 6: Validation is the orchestrator's job (main window) — NOT this worker

This fragment (and the whole Generate phase WORK) runs in the file-only `rw` worker,
which cannot invoke skills or run `terraform`/`python`. So this worker emits `terraform/`
**only**: it does NOT invoke the `tf-best-practices` policy gate, does NOT pin any verdict
path, and does NOT write `validation-report.json`. The orchestrator (`generate.md`, main
window) owns Terraform validation, the policy gate, and the single canonical
`$MIGRATION_DIR/validation-report.json` write after the worker returns — passing only the
terraform DIR to the skill and merging the policy verdict into the report as
`policy_status`. See `generate.md` § "Step: Run the phase" step 6.

## Phase completion

Report generated files to the parent orchestrator. **Do NOT update `.phase-status.json`**
— `generate.md` handles phase completion. The assembler proves nothing was dropped.

## Status — implemented (build step: Generate)

Emitters implemented, following gcp-to-aws's `generate-artifacts-infra.md` structure
adapted to azure artifacts: generation manifest, main/variables/outputs core files with
placeholder-guard validation, `baseline.tf` (always, including a design with no
infrastructure clusters or an empty `services[]`; partition-derived Config policy ARN; a
self-contained Remote State section and a three-step opt-out that leaves a usable root),
per-domain files via `aws_config`, App Service Plan fan-in,
Secrets Manager references, x86 default, and the `tf-best-practices` authoring hand-off
(Step 3.0). Post-write validation, the policy gate, and the `validation-report.json` write
now live in the orchestrator (`generate.md`, main window), not this worker fragment — the
`rw` worker cannot invoke skills or run terraform/python. The `tf-best-practices`
invocation is by contract; verify it is installed alongside this skill.

## Fargate services: Express Mode vs standard

Branch on each Fargate entry's `aws_config.ecs_mode` (set by Design per `design-refs/compute.md` § 7). **Normalize first:** a Fargate entry with no `ecs_mode` key (a design saved before the field existed) is `"standard"` — never an error, never `"express"` — so its task definition, service, and ALB are emitted exactly as before.

- **`"express"`** — emit one `aws_ecs_express_gateway_service` (provider 6.23.0+, `cpu_architecture` 6.71.0+) in place of the task definition + `aws_ecs_service` + ALB/target group/listener set: `cluster`, `execution_role_arn`, a new `infrastructure_role_arn` (one IAM role per design, emitted once and shared by every Express service; trusts `ecs.amazonaws.com`; managed policy `arn:aws:iam::aws:policy/service-role/AmazonECSInfrastructureRoleforExpressGatewayServices` — ALB, target groups, security groups, ACM, Application Auto Scaling), a `service_name` that includes the sanitized service name (two Express services in one cluster must not request the same ECS service name), `wait_for_steady_state = true`, `cpu` / `memory` (256–4096 / 512–8192), `cpu_architecture`, `primary_container { image, container_port, aws_logs_configuration, environment, secret }`, `network_configuration { subnets, security_groups }`, `scaling_target` from the Container Apps `minReplicas` / `maxReplicas`, `health_check_path`. **Subnets follow `aws_config.placement`** ([Express Mode network defaults](https://docs.aws.amazon.com/AmazonECS/latest/developerguide/express-service-work.html#express-service-network-defaults)): `"public_subnets"` (`ingress.external: true`) → the public subnets, which make Express Mode provision an internet-facing ALB and assign task public IPs; `"private_subnets"` (internal ingress) → the private subnets, which give an internal ALB. A public Express service in private subnets would be unreachable, so the public-subnet placement is the one accepted deviation from the `tf-best-practices` private-subnet rule; record it in `generation-warnings.json` (`"<service> — ECS Express Mode places tasks in public subnets to provision an internet-facing ALB"`) and in `terraform/README.md`. Output `ingress_paths[0].endpoint`. No separate ALB for the service (Express shares one ALB per VPC and scheme, up to 25 services). Add `depends_on` to the infrastructure role's policy attachment.
- **`"standard"`** — the existing task definition + `aws_ecs_service` with ALB (`http_service`), NLB (`tcp_or_grpc_passthrough`), or none (`worker`), with the deployment strategy emitted explicitly from `release_strategy` — the provider defaults to controller `ECS` with a rolling update, so a non-rolling choice must be written, not assumed: `rolling` → no `deployment_controller` block (ECS rolling update); `blue_green` on a load-balanced shape (`compute_shape == "http_service"` or `tcp_or_grpc_passthrough`; CodeDeploy's ECS blue/green needs a target-group pair behind a listener) → `deployment_controller { type = "CODE_DEPLOY" }`, `lifecycle { ignore_changes = [task_definition, load_balancer] }`, a second (green) target group, a test listener, an `aws_codedeploy_app` (`compute_platform = "ECS"`) and `aws_codedeploy_deployment_group` (`deployment_type = "BLUE_GREEN"`, `deployment_option = "WITH_TRAFFIC_CONTROL"`, `target_group_pair_info` with both target groups) with a role attached to `AWSCodeDeployRoleForECS` — never a silent rolling deployment; per-service AWS names (`-<service_sanitized>-tg-green`, CodeDeploy app/group) so two services in one `project_name`/`environment` never request the same name, with the CodeDeploy role emitted once per design; `blue_green` on a `worker` (no inbound load balancer, so no target-group pair or test listener can exist) → rolling update with **no** CodeDeploy resources **plus** a `generation-warnings.json` entry `"<service> is a worker with no load balancer; CodeDeploy blue/green needs a target-group pair, so this service deploys with an ECS rolling update"`, repeated in `terraform/README.md`; `canary` on a standard service (Express Mode ruled out by `ecs_mode_reason`) → rolling update **plus** a `generation-warnings.json` entry `"<service> requested canary releases; Express Mode was not selected (<ecs_mode_reason>), so the standard ECS service deploys with a rolling update"`, repeated in `terraform/README.md`.

**Provider pin when any Fargate entry has `aws_config.ecs_mode: "express"`:** the `terraform` block must pin `hashicorp/aws ~> 6.71` (`aws_ecs_express_gateway_service` exists from provider 6.23.0, its `cpu_architecture` argument from 6.71.0; the current release is 6.72.0). A `~> 5.80` pin can never select a 6.x provider, so `terraform init` would not find the resource. Designs with no Express entry and no durable functions entry (§ Lambda durable functions) keep the skill's standard pin.

Record `ecs_mode` per service in `generation-infra.json`.

## Lambda durable functions

For each entry whose `aws_service` is `AWS Lambda durable functions` (set by Design per
`design-refs/compute.md` § 8), emit an `aws_lambda_function` per durable app, with these
settings for every function in `aws_config.durable_app_azure_ids`:

- `runtime` from `aws_config.runtime`, which must be a managed runtime that supports
  durable functions: `nodejs22.x`, `nodejs24.x`, `python3.13`, `python3.14`, `java17`,
  `java21`, `java25`, `dotnet8`, or `dotnet10` (AWS Lambda Developer Guide, supported runtimes
  for durable functions). A source version below the list's floor gets the lowest listed
  runtime for its language and a `# TODO` to upgrade the app.

- A `durable_config` block with `execution_timeout` from
  `aws_config.durable_config.execution_timeout_seconds` and `retention_period` from
  `retention_period_days`. When the timeout is `null`, emit a
  `durable_execution_timeout_seconds` variable with no default and a `# TODO` naming the
  longest orchestration run time (maximum 31622400, one year). Durable execution can only
  be enabled when the function is created, never added to an existing function.
- The AWS managed policy `arn:aws:iam::aws:policy/service-role/AWSLambdaBasicDurableExecutionRolePolicy`
  attached to the function's execution role. It grants the checkpoint permissions.
- `publish = true` and an `aws_lambda_alias`. Durable functions are invoked by a
  qualified ARN (version or alias), so every trigger and output uses the alias ARN, not
  the unqualified function ARN.

Functions on the same plan that are not in `durable_app_azure_ids` stay plain functions.

**Provider pin:** `durable_config` on `aws_lambda_function` needs provider 6.25.0 or later,
so any durable entry pins `hashicorp/aws ~> 6.71`. That is deliberately the same pin as
Express Mode, so a design never needs two 6.x floors. Designs with neither keep the
skill's standard pin.

The orchestration code itself is not generated. The migration guide covers the port
(`generate-artifacts-docs.md` § Durable Functions apps).

Record `durable: true` per durable function in `generation-infra.json`.
