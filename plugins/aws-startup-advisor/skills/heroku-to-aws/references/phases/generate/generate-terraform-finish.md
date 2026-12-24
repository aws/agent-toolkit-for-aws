---
_fragment: terraform-finish
_of_phase: generate
_contributes:
  - terraform/.gitignore
  - terraform/terraform.tfvars.example
  - generation-warnings.json
---

# Terraform warnings, ignore file, example variables and validation

> Always-on fragment. It holds Steps 10 to 12 of the Terraform steps and runs on every
> design, after `generate-terraform.md` (Steps 0 to 5.5) and after whichever of the
> Step 6 to 9 fragments the design has (`generate-terraform-fargate.md`,
> `generate-terraform-database.md`, `generate-terraform-cache.md`,
> `generate-terraform-messaging.md`). Produces `.gitignore`,
> `terraform.tfvars.example` and `generation-warnings.json`.

---

## Step 10: Handle Unmapped Resources and Warnings

**Always write `$MIGRATION_DIR/generation-warnings.json`** — it is a mandatory
artifact of this phase (part of generate's `_produces` floor), a manifest that
records whatever could NOT be generated. Write it even when nothing was skipped:
in that case the `warnings` array is EMPTY (`"warnings": []`). A consumer can then
rely on the file always existing rather than testing for its absence.

For any `service_id` in `aws-design.json` whose `aws_service` does not have a
Terraform resource mapping defined in Steps 4–9 above:

1. **Skip** the resource — do NOT generate Terraform for it
2. **Append** the skip as an entry in `generation-warnings.json`'s `warnings` array

If every service mapped successfully, still write the file with an empty
`warnings` array.

### `generation-warnings.json` Schema

```json
{
  "generated_at": "<ISO 8601 timestamp>",
  "migration_id": "<migration_id>",
  "warnings": [
    {
      "service_id": "<service_id from aws-design.json>",
      "aws_service": "<aws_service value>",
      "heroku_app": "<heroku_app>",
      "source_resource_id": "<source_resource_id>",
      "reason": "No Terraform resource mapping available for <aws_service>",
      "recommendation": "Configure this service manually in the AWS Console or add a custom Terraform module"
    }
  ],
  "total_warnings": <count>,
  "total_services_generated": <count of successfully generated services>,
  "total_services_skipped": <count of skipped services>
}
```

**Warning scenarios that produce entries:**

- CloudWatch Logs mapped from Papertrail (no standalone Terraform needed — integrated into `compute.tf` log configuration)
- CloudWatch + X-Ray composite mappings (Scout APM, New Relic)
- Amazon SES (SendGrid mapping)
- Amazon SNS (Twilio mapping)
- Amazon EventBridge Scheduler (Heroku Scheduler mapping)
- A resumed design whose saved PostgreSQL `engine_version` was raised to the source major (see the normalize rule before the RDS block)
- ElastiCache Memcached (Memcachier mapping)
- Amazon MQ (CloudAMQP mapping)
- Amazon OpenSearch (Bonsai Elasticsearch mapping)
- S3 + CloudFront composite (Cloudinary mapping)
- ECS Express Mode web formation placed in public subnets for an internet-facing ALB (Step 6 Express Mode rules — `recommendation`: "Documented Express Mode topology; keep tasks private by selecting a standard ECS service if this is not acceptable")
- Standard web formation whose `release_strategy` is `canary` (Express Mode ruled out by `ecs_mode_reason`) or a worker under `blue_green` — deploys with a rolling update (Step 6 Service rules)
- A custom hostname whose app has no EB/Fargate web formation (`target_kind` `ebcluster`, `eks` or `none`) — left out of `dns.tf`; the guide's manual DNS branch covers it (see § DNS non-emission duties below)

**Exception:** If `aws_service == "CloudWatch Logs"` and it maps from a logging add-on (Papertrail, Rollbar, Sentry), the log group is already emitted in `compute.tf` Step 6. Do NOT log a warning for this case.

### DNS non-emission duties (always loaded)

`generate-terraform-dns.md` loads only when `preferences.data.dns_strategy == "route53"`
and at least one hostname is eligible for `dns.tf`. The two duties below apply in the
opposite cases — a same-directory rerun that leaves Route 53, an EKS design, or a
design with no eligible hostname — so they live in this always-loaded fragment.

**A previous `dns.tf` is not left in place.** A same-directory rerun that leaves Route 53 (external DNS, or an EKS design) keeps the last execution pack. Skipping emission does not remove `terraform/dns.tf`, and `generate.md` requires that file to be absent. Before the read-only gate:

1. If `terraform/dns.tf` does not exist, continue.
2. If it exists, stop. Do not delete it. Show the user the file and ask whether they edited it after the previous generation.
3. When they edited it, they reconcile those edits into the manual DNS path in the guide, then remove `terraform/dns.tf` themselves. The generator does not delete an edited file.
4. When they confirm it is the unmodified previous generation and this run should not own DNS, they remove `terraform/dns.tf`. The generator still does not delete it.
5. Run the gate only after the file is absent. The absence check stays; a leftover file is still `GATE_FAIL`.

**Unroutable hostnames are warned.** `generate-design-flags.md` classifies every
`dns_hostnames[]` entry. Entries whose app has no EB/Fargate web formation
(`target_kind` `eks` or `none`) are left out of `dns.tf`; append each to
`generation-warnings.json` using the schema above with
`service_id: "domain:<app>:<hostname>"`, `aws_service: "Route 53"`, reason
`"no Elastic Beanstalk or Fargate web service for heroku_app <app>"`, and
recommendation `"create this record manually — MIGRATION_GUIDE.md Phase 5 manual DNS
branch"`. This applies to every design, including EKS and all-unroutable designs where
the DNS fragment never loads.

---

## Step 11: Generate `.gitignore` and `terraform.tfvars.example`

### `$MIGRATION_DIR/terraform/.gitignore`

```
# Terraform state and providers
.terraform/
*.tfstate
*.tfstate.backup
.terraform.lock.hcl

# Variable values (may contain secrets)
terraform.tfvars
*.auto.tfvars
!terraform.tfvars.example

# Crash logs
crash.log
crash.*.log

# Plan files
*.tfplan
```

### `$MIGRATION_DIR/terraform/terraform.tfvars.example`

```hcl
# Copy this file to terraform.tfvars and fill in values before running terraform plan.
# Do NOT commit terraform.tfvars to source control — it may contain sensitive values.

aws_region   = "<target_region>"
project_name = "<project_name>"
environment  = "<environment>"
migration_id = "<migration_id>"

# Security baseline contacts (always required — plan fails until all three are real inboxes)
operations_email = "TODO-ops@example.com"      # AWS account operations alternate contact
billing_email    = "TODO-billing@example.com"  # billing alternate contact + budget alert recipient
security_email   = "TODO-security@example.com" # security alternate contact

# false until Phase 6. true keeps Fargate desired_count at 0 across later applies.
# Always present, including when dns.tf is not generated: the failback edit
# `sed`s this line, and a missing line leaves the variable at its default false.
# Leave it true until the next intentional handoff. Elastic Beanstalk still cannot store
# 0 instances; while this is true, do not apply aws_elastic_beanstalk_environment.
writers_quiesced = false

# Database credentials (required if RDS/Aurora is in the design)
# db_username = "app_user"
# db_password = "CHANGE_ME"

# WORM records retention — emit these two lines ONLY when compliance.tf emitted the
# fintech/healthcare WORM preset (generate-terraform.md Step 1.6). records_retention_years is
# REQUIRED by that run (variables.tf declares it with no default), so write it UNCOMMENTED with
# the per-vertical floor: fintech max(resolved CQ3, 6) — the SEC 17a-4 / FINRA 4511 minimum of 6;
# healthcare the resolved CQ3 (never raised to 6). Confirm both with your compliance owner BEFORE
# the first apply — a COMPLIANCE-mode Object Lock is irreversible (MIGRATION_GUIDE.md § Activating
# the compliance posture). Omit both lines entirely when no WORM preset was emitted. When the preset
# WAS emitted, write BOTH lines UNCOMMENTED (as shown) — both variables are REQUIRED (no default in
# variables.tf), so a commented sample would fail `terraform plan -input=false` with "No value for
# required variable". records_bucket_name is a TODO placeholder to replace before the first apply.
records_bucket_name      = "TODO-set-your-records-bucket-name"  # WORM records/transaction/audit bucket — replace before apply
records_retention_years  = 6                                    # fintech: max(CQ3, 6); healthcare: resolved CQ3

# {{IF has_route53_dns}}
# DNS (dns.tf) — required. One entry PER HOSTNAME in each map (hostnames may live in different
# zones and belong to different Heroku apps). Zone ids: `aws route53 list-hosted-zones-by-name
# --dns-name <zone>` — the zone must already be authoritative (MIGRATION_GUIDE.md Phase 1 § DNS
# preparation). Heroku DNS targets: `heroku domains -a <app>` ("DNS Target" column). Apex IPs:
# `dig +short A <heroku DNS target>`, re-resolved before every weight change.
# hosted_zone_ids = {
#   "www.example.com"   = "Z0123456789ABCDEFGHIJ"
#   "example.com"       = "Z0123456789ABCDEFGHIJ"
#   "admin.example.org" = "Z0987654321JIHGFEDCBA"
# }
# heroku_dns_targets = {
#   "www.example.com"   = "whispering-willow-1234.herokudns.com"
#   "admin.example.org" = "quiet-meadow-5678.herokudns.com"
# }
# heroku_apex_ips = {                       # only for hostnames that equal their zone name
#   "example.com" = ["203.0.113.10", "203.0.113.11"]
# }
# cutover_weight is deliberately NOT commented out: this line is the single source of truth for
# where traffic goes. MIGRATION_GUIDE.md Phase 5 raises it 10 → 50 → 100 by editing it here and
# running a plain `terraform apply`; Phase 6 rollback sets it back to 0 the same way. Never pass
# it as `-var` — the next apply re-reads this file and would silently undo the override.
cutover_weight = 0
# {{ELSE}}
# ACM certificate (required if ALB is in the design)
# acm_certificate_arn = "arn:aws:acm:<region>:<account_id>:certificate/<cert-id>"
# {{ENDIF}}

# Container images (one per Fargate service of an app that ships a Dockerfile)
# container_image_<app>_<process_type> = "<account_id>.dkr.ecr.<region>.amazonaws.com/<repo>:<tag>"
# {{IF has_cnb_app}}
# Image tag (one per Fargate app built with Cloud Native Buildpacks; the repository is
# aws_ecr_repository.<app> from ecr.tf). Leave unset (default "") for the Phase 1 apply —
# the repository does not exist yet and the service starts at desired_count 0. Set it to the
# commit SHA that `pack build --publish` tagged in Phase 3, then apply again.
# image_tag_<app_sanitized> = "<git sha>"
# {{ENDIF}}

# {{IF has_beanstalk_web}}
# Elastic Beanstalk web runtime settings (one required pair per web app; no defaults).
# Repeat these assignments for every Elastic Beanstalk web app, replacing
# <app_sanitized> with its hyphen-to-underscore app name. Leaving any assignment
# absent makes `terraform plan -input=false` stop with a required-variable diagnostic.
# eb_application_port_<app_sanitized>_web  = <quoted application listen port>
# eb_health_check_path_<app_sanitized>_web = <quoted HTTP health check path>
# {{ENDIF}}

# Elastic Beanstalk CodePipeline deploy (only when eb_deploy_method = "codepipeline")
# github_connection_arn = "arn:aws:codestar-connections:<region>:<account_id>:connection/<id>"
# github_repo           = "owner/repository"
# github_branch         = "main"

# Existing VPC (only if Private Space peering is detected)
# existing_vpc_id     = "vpc-0123456789abcdef0"
# existing_subnet_ids = ["subnet-aaa", "subnet-bbb"]

# {{IF migration_approach == "interim_cutover_data_first"}}
# Interim Heroku -> RDS access. Bounded allowlist only, never 0.0.0.0/0.
# Source the addresses per MIGRATION_GUIDE.md "Interim Database Exposure" Step 2,
# then reset both to their defaults after the Phase 6 rollback window (Interim Database
# Exposure Step 4), not at cutover.
# interim_heroku_ingress_cidrs = ["203.0.113.10/32", "203.0.113.11/32"]
# interim_db_public_access     = false
# {{ENDIF}}
```

---

## Step 12: Validate Generated Configuration

After all files are written:

1. **Syntax check**: Verify all `.tf` files are syntactically valid HCL
2. **Reference integrity**: Ensure all `resource` references resolve to declared resources within the same configuration
3. **Variable completeness**: Every `var.*` reference has a corresponding `variable` block in `variables.tf`
4. **Output references**: Every `output` references a declared resource attribute
5. **Tag consistency**: Every resource has the default tags (applied via provider `default_tags`)
6. **Security baseline**: `baseline.tf` exists and contains the full always-on resource list from Step 1.5 (three `aws_account_alternate_contact`, password policy, S3 account PAB, EBS default encryption, Access Analyzer, IMDSv2 account default, CloudTrail + log bucket, budget, GuardDuty); its `locals.cloudtrail_retention_days` is a positive integer; the compliance-conditional section is present exactly when the normalized `compliance` array contains soc2/pci/hipaa/fedramp; the three contact email variables are declared without defaults and with placeholder-rejecting validation blocks
7. **Elastic Beanstalk web runtime inputs**: For every EB web service, verify its per-app `eb_application_port_<app>_web` and `eb_health_check_path_<app>_web` variables are declared without defaults, include the required validation blocks, and are referenced directly by that app's `PORT` and `HealthCheckPath` settings. Verify non-web EB services do not require these variables. Do not report an EB web configuration as ready to plan until the customer has supplied both values for every web app.

8. **Defer the authoritative Terraform policy check to the assembler.** Author
   `terraform/` to satisfy the Step 0 posture, but do not write
   `validation-report.json` here. The assembler runs after every fragment,
   including conditional `eks-generate`, and owns the checker, retry loop, and
   canonical v2 report (see `generate-assemble.md` Step 3).

> Scope note: `validate-terraform-policy.py` inspects standalone `aws_lb_listener` blocks. An
> Elastic Beanstalk **LoadBalanced** environment's ALB is provisioned by EB from
> `aws_elastic_beanstalk_environment` `setting` blocks, which the static checker does not read —
> so a pure-EB design passes the ALB rules vacuously (there is no standalone listener to inspect).
> That is a known limitation, not a bypass: EB TLS/listener posture is authoring-only here.

When this fragment's files are written, control returns to `generate.md`. After all
other fragments finish, `generate-assemble.md` validates the final Terraform
directory and runs the phase completion handoff gate per its `_postconditions`.
