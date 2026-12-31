# Generated-IaC Security Posture Rules

Cross-cutting security posture that generated AWS Terraform must follow, regardless of the
source cloud (GCP, Heroku, …). These are **authoring rules** — "what good AWS Terraform looks
like." Load this file **before** writing `terraform/`; emit resources that satisfy it.

**Source-agnostic by design.** Every rule here is a statement about AWS Terraform only. This
file contains **no** GCP/Heroku/source-cloud logic — the consuming skill (the caller) owns all
source-specific concerns and passes the caller-context signals a rule needs (see below).

## Rule categories

- **Gate-enforced** — the read-only policy gate (`scripts/validate-terraform-policy.py`)
  statically verifies these after generation: ALB TLS, no-public-database, RDS + ElastiCache
  encryption-at-rest, no-public-DB-port ingress, no-public admin/datastore-port ingress,
  no-wildcard-IAM. Each is **fail-open on ambiguity** — fires only on unambiguous in-block
  literal evidence, so a valid stack is never falsely blocked.
- **Gate-enforced (compliance)** — additionally, **when the caller passes a declared
  `compliance` regime** (the `--compliance` signal — see _Caller-context signals_), the gate
  statically verifies the compliance-conditional controls that reduce to an unambiguous
  "required resource type present / absent" check: VPC flow logs, S3 access logging,
  customer-managed KMS on secrets, and secret rotation. These fire **only** when a gating regime
  is declared and the control is unambiguously missing from a construct the stack itself manages;
  with no regime passed, none fire and the gate is byte-for-byte its pre-signal self. See
  _Gate-enforced compliance rules_ below.
- **Authoring-only** — best-practice rules the static gate cannot check but the caller must
  still emit: `deletion_protection`, the master-password-via-Secrets-Manager recipe, the WAF web
  ACL on internet-facing ALBs, S3 hardening, EKS/ECR settings, private-subnet placement, the S3
  gateway endpoint and NAT cost comment, Bedrock grants scoped to model and profile ARNs, backups,
  one account-wide cost budget per root, and the authoring-only residue of the compliance-conditional
  emissions below (the parts the gate cannot verify — e.g. per-bucket logging coverage, per-secret
  rotation pairing, whether a referenced KMS key is truly customer-managed, and the cost-note
  comments). Not gate-blocked; still required for well-formed output.

## Caller-context signals

A few rules are conditional on facts only the caller knows. The caller passes these when it
loads this file; the rules reference them abstractly (never a source-cloud artifact):

- **`compliance`** — the set of declared compliance frameworks (`soc2`, `pci`, `hipaa`,
  `fedramp`), or empty. Gates the **Compliance-conditional emissions** section. The caller
  derives this from its own requirements gathering and supplies the value; this file only says
  "if `compliance` includes X, emit Y." The same signal **also gates the compliance rules in the
  Part 2 policy gate**: the caller passes its declared regime set to the checker on the command
  line as `--compliance soc2,pci,hipaa,fedramp` (comma-separated, any subset). The checker
  normalizes it the same way the caller does — lowercased, with `none`/`unknown`/empty dropped —
  so an absent, empty, or `none`/`unknown` value means **no compliance rule fires** and the gate
  behaves exactly as it did before this signal existed. Non-gating frameworks (`gdpr`, `ccpa`)
  may be passed but trigger none of the statically-checkable controls.
- **`aws_config` values** (instance classes, CPU/memory, sizes) — the caller reads these from
  its own design artifact and populates resource attributes; the posture rules constrain the
  _shape_, not the specific numbers.

The caller also owns any source-cloud detection (e.g. mapping a public-ingress finding from the
source infra into a warning) — that logic never lives here.

## Internet-facing ALB — TLS termination and HTTP redirect

**Applies when:** an `aws_lb` is an internet-facing **Application** load balancer —
`internal = false`, omitted, or variable-driven (treated as internet-facing, fail-safe).
Exempt: internal ALBs (`internal = true`), and **Network (L4) / Gateway (L3) load balancers**
(`load_balancer_type = "network"` or `"gateway"`) — these front raw TCP/UDP and legitimately
have no HTTPS:443 listener.

**Rules:**

1. Emit an HTTPS listener on port `443` (`protocol = "HTTPS"`) with a modern `ssl_policy`, a
   `certificate_arn`, and a `forward` default action to the app target group.
2. Emit an HTTP listener on port `80` whose default action is a **redirect** to HTTPS
   (`HTTP_301`) — never a `forward` to targets.
3. The ALB security group allows `443` from the internet and `80` only for the redirect;
   never forward plaintext HTTP to targets. Target groups may use HTTP to the tasks behind
   the ALB — TLS terminates at the ALB.

**Reference HCL (emit whenever `aws_lb` is internet-facing):**

```hcl
resource "aws_lb_listener" "https" {
  load_balancer_arn = aws_lb.app.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = var.acm_certificate_arn

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.app.arn
  }
}

resource "aws_lb_listener" "http_redirect" {
  load_balancer_arn = aws_lb.app.arn
  port              = 80
  protocol          = "HTTP"

  default_action {
    type = "redirect"
    redirect {
      port        = "443"
      protocol    = "HTTPS"
      status_code = "HTTP_301"
    }
  }
}

variable "acm_certificate_arn" {
  description = "ACM certificate ARN for the public ALB HTTPS listener"
  type        = string
  # TODO: request or import a certificate for your app domain
}
```

**Gate mapping:** rule 1 → `alb_https_listener`; rule 2 → `alb_http_redirect`
(see `scripts/validate-terraform-policy.py`). If generated Terraform lacks the HTTPS
listener or forwards HTTP, that is a generation defect the caller must fix — not a reason to
draw or ship plaintext HTTP.

### Internet-facing ALB — WAF web ACL (authoring-only)

1. Attach an **AWS WAF web ACL** (`aws_wafv2_web_acl`, `scope = "REGIONAL"`) to every
   internet-facing ALB with `aws_wafv2_web_acl_association`. Start from three AWS managed rule
   groups, all in `override_action { none {} }` (block mode): `AWSManagedRulesCommonRuleSet`,
   `AWSManagedRulesKnownBadInputsRuleSet`, and `AWSManagedRulesAmazonIpReputationList`. Enable
   `visibility_config` sampled requests and CloudWatch metrics on the ACL and each rule.
2. Do **not** emit `aws_shield_protection`. Shield Standard (L3/L4 DDoS) is on for every ALB at
   no charge; Shield Advanced is a $3,000/month subscription and never a default.
3. Inline cost note on the web ACL (us-east-1, Price List API read 2026-11-29):
   `# WAF: $5.00/mo per web ACL + $1.00/mo per rule (each managed rule group counts as one) + $0.60 per million requests. Shield Standard is included at no charge.`
   A three-rule-group ACL is ~$8/month plus requests.

**Reference HCL (emit whenever `aws_lb` is internet-facing):**

```hcl
resource "aws_wafv2_web_acl" "app" {
  # WAF: $5.00/mo per web ACL + $1.00/mo per rule (each managed rule group counts as one)
  # + $0.60 per million requests. Shield Standard is included at no charge.
  name  = "${var.project_name}-${var.environment}-web-acl"
  scope = "REGIONAL"

  default_action {
    allow {}
  }

  dynamic "rule" {
    for_each = {
      common        = { priority = 10, group = "AWSManagedRulesCommonRuleSet" }
      known_bad     = { priority = 20, group = "AWSManagedRulesKnownBadInputsRuleSet" }
      ip_reputation = { priority = 30, group = "AWSManagedRulesAmazonIpReputationList" }
    }
    content {
      name     = rule.key
      priority = rule.value.priority

      override_action {
        none {}
      }

      statement {
        managed_rule_group_statement {
          name        = rule.value.group
          vendor_name = "AWS"
        }
      }

      visibility_config {
        cloudwatch_metrics_enabled = true
        metric_name                = rule.key
        sampled_requests_enabled   = true
      }
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "${var.project_name}-${var.environment}-web-acl"
    sampled_requests_enabled   = true
  }
}

resource "aws_wafv2_web_acl_association" "app" {
  resource_arn = aws_lb.app.arn
  web_acl_arn  = aws_wafv2_web_acl.app.arn
}
```

Elastic Beanstalk environments with a load-balanced tier: set
`aws:elasticbeanstalk:environment` / `LoadBalancerType = "application"` on every EB web
environment that gets the web ACL — the API default is `classic`
([EB general options](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/command-options-general.html),
read 2026-11-29), and WAFv2 does not attach to a Classic Load Balancer. For an ALB-type
environment `aws_elastic_beanstalk_environment.<name>.load_balancers[0]` is the load
balancer **ARN**, so associate it directly:
`resource_arn = aws_elastic_beanstalk_environment.<name>.load_balancers[0]` — no `data "aws_lb"`
lookup (an ARN is not a valid `aws_lb` name and the lookup fails at apply). A CloudFront distribution in front of the ALB takes a `scope = "CLOUDFRONT"`
ACL in `us-east-1` instead of a regional one; never attach both to the same request path.

Reach of this rule: it binds every skill that authors Terraform from this posture **and**
every literal ALB template a skill ships. Render's `network.tf` goldens carry the ACL and
association; heroku's `compute.tf` / `beanstalk.tf` templates gain them in companion PR #819.
An ECS Express Mode
web service is the exception: `aws_ecs_express_gateway_service` exposes no load balancer ARN
(provider v6.74 schema: `ingress_paths[].endpoint` only), so its managed ALB cannot take a
WAFv2 association in Terraform. Say so in the generated README for an Express service and
offer the standard-mode ALB when the user needs WAF; do not claim WAF coverage for Express.

## Managed database — no public exposure

**Applies to:** `aws_db_instance`, `aws_rds_cluster`.

**Rules:**

1. Never emit `publicly_accessible = true`. Place the database in private subnets and reach it
   from application security groups only. RDS defaults to `false`, so simply omitting the
   attribute is compliant.
2. Emit `storage_encrypted = true` — RDS storage defaults to **unencrypted**, so this must be
   explicit. Optionally set `kms_key_id` for a customer-managed key.

**Gate mapping:** rule 1 → `rds_not_public`; rule 2 → `rds_encryption_at_rest`. The gate fires
only on a literal `publicly_accessible = true` / missing-or-`false` `storage_encrypted`; a
variable-driven value fails open (not flagged). S3 is not checked — buckets have default SSE-S3
since Jan 2023, so a missing SSE block is not an unencrypted bucket.

## ElastiCache — encryption

**Applies to:** `aws_elasticache_replication_group` and Redis-engine `aws_elasticache_cluster`.

**Rule:**

- `aws_elasticache_replication_group`: set `at_rest_encryption_enabled = true` (and consider
  `transit_encryption_enabled = true`). ElastiCache does not encrypt at rest by default.
- `aws_elasticache_cluster` in the Redis single-node form (`engine = "redis"`, no
  `replication_group_id`): MUST set `transit_encryption_enabled = true`. Note that
  `at_rest_encryption_enabled` is NOT a valid argument on `aws_elasticache_cluster`
  (AWS provider schema) — at-rest encryption requires an
  `aws_elasticache_replication_group`. So the cluster form is gated on transit
  encryption; when at-rest is needed, emit a replication group instead. (This does NOT
  prescribe cluster-vs-replication-group for HA — that choice is deferred; when the
  cluster form is emitted, it must set transit encryption.)
- `engine = "memcached"` clusters remain exempt — Memcached does not support these attributes.

**Gate mapping:** `elasticache_encryption_at_rest` (replication group) and
`elasticache_cluster_encryption` (Redis cluster). Both fire on missing-or-`false`; variable-driven
values (and a variable-driven or absent `engine`) fail open. A Memcached `aws_elasticache_cluster`
is exempt.

## Database security group — no public ingress on DB ports

**Applies to:** inline `ingress { ... }` blocks inside `aws_security_group`.

**Rule:** an ingress rule covering a database port (`5432` PostgreSQL, `3306` MySQL) must not
allow `0.0.0.0/0` (in `cidr_blocks`) or `::/0` (in `ipv6_cidr_blocks`). Restrict to the
application security group (`security_groups = [...]`) or a private CIDR.

**Gate mapping:** `db_sg_no_public_ingress`. The gate inspects only inline ingress blocks;
separate `aws_security_group_rule` / `aws_vpc_security_group_ingress_rule` resources fail open
(the static reader cannot correlate them to their security group), so prefer inline ingress
where you want gate coverage.

## Security group — no public admin / datastore ports

**Applies to:** inline `ingress { ... }` blocks inside `aws_security_group`.

**Rule:** an ingress rule must not open a well-known admin or datastore port to `0.0.0.0/0` or
`::/0`. The enforced set is deliberately fixed to ports that are ~never legitimately public: `22`
(SSH), `3389` (RDP), `6379` (Redis), `11211` (Memcached), `27017` (MongoDB), `9200`/`9300`
(Elasticsearch), `5601` (Kibana). Reach these from a bastion/app security group or a private
CIDR instead.

**Gate mapping:** `sg_no_public_admin_ingress`. Web ports (`80`/`443`) and application/game
ports (e.g. high ranges) are **not** flagged — the rule targets a curated never-public list,
not "any public ingress", so legitimately-public workloads pass. Database ports (`5432`/`3306`)
are handled by `db_sg_no_public_ingress` and excluded here to avoid double-reporting. Same
inline-only fail-open scope as that rule.

Both security-group gates read `cidr_blocks` and `ipv6_cidr_blocks` as separate attributes and
check each family's "entire internet" range. On dual-stack and IPv6-only VPCs, `::/0` on an
admin or database port is exactly as exposed as `0.0.0.0/0`, so a benign IPv4 list does not
excuse an open IPv6 list. The violation message names the range that actually fired.

Ranges are compared **after canonicalisation**, not as text: `::/0`, `::0/0` and
`0:0:0:0:0:0:0:0/0` are the same range and all fire. `terraform fmt` treats a CIDR as an opaque
string, so nothing else normalises these — and IPv6 has many more legal spellings of the zero
address than IPv4. Only quoted literals inside the list count, and comments are stripped first,
so a range named only in a comment (`# TODO: was 0.0.0.0/0`) is not an allowed range and does
not fire. Non-literal values (`var.x`, `${...}`) remain fail-open as documented above.

## IAM — no wildcard permissions

**Applies to:** `aws_iam_policy`, `aws_iam_role_policy`, `aws_iam_group_policy`,
`aws_iam_user_policy`.

**Rule:** an `Allow` statement must not use a sole wildcard for `Action` or `Resource`, in
either string form (`"*"`) or single-element list form (`["*"]`). Scope to specific actions
and resource ARNs. A list that also contains scoped entries (e.g. `["s3:GetObject", ...]`) is
not a blanket wildcard and is allowed.

Four narrow exceptions exist. Every exempted action except `OpenDataChannel` has no resource
type in AWS, so `Resource = "*"` is the only way to write it:

- an isolated `elasticbeanstalk:CreateStorageLocation` statement;
- a session-channel statement whose `Action` list contains only the four `ssmmessages`
  channel actions (`CreateControlChannel`, `CreateDataChannel`, `OpenControlChannel`,
  `OpenDataChannel`) — the task-role grant behind `aws ecs execute-command`, and the
  instance-role grant behind `aws ssm start-session` on an Elastic Beanstalk instance.
  Three of the four have no resource type; `OpenDataChannel` takes the `session` type
  (`list_amazonmessagegatewayservice.html`, read 2026-12-07) and is exempted with the
  other three as one statement shape.
  `ssm:UpdateInstanceInformation`, which the same Session Manager policy needs, is not
  part of this exception: it has the `instance` resource type (`list_awssystemsmanager.html`,
  read 2026-12-07), so write it in its own statement scoped to
  `arn:aws:ec2:<region>:<account>:instance/*`;
- an isolated `ecr:GetAuthorizationToken` statement — the registry login behind an image
  pull or push. The action has no resource type in the Service Authorization Reference
  (`list_amazonelasticcontainerregistry.html`, read 2026-12-07). The image actions
  (`ecr:BatchGetImage`, `ecr:GetDownloadUrlForLayer`, `ecr:BatchCheckLayerAvailability`)
  do have the `repository` resource type and stay on the repository ARN;
- an isolated `bedrock-mantle:CallWithBearerToken` or `bedrock:CallWithBearerToken` statement —
  the bearer-token grant behind Bedrock API keys on either endpoint. Neither action has a
  resource type in the Service Authorization Reference (`list_bedrock-mantle.html`,
  `list_bedrock.html`, read 2026-11-29). Other Bedrock-family actions also have none
  (`bedrock:ListFoundationModels`, `bedrock-mantle:Get/PutAccountDataRetention`); they are
  not exempted because no skill emits them in generated Terraform — add one with a fixture
  and a test when a skill needs it.

The exception is statement-shaped and literal-only. The statement may carry a `Sid`, its
keys may be in any order, `Action` may be a string or a single-element list and `Resource`
`"*"` or `["*"]` — the shape `skills/shared/ai/iam_policy.py` emits passes. Combining an
exempt action with any other action (for example `ssmmessages:*`, `ssm:*`,
`bedrock-mantle:*`, or `s3:*` in the same list), adding any other key (`Condition`,
`Principal`), or using a non-literal member (`local.extra_action`, `var.x`, a function
call) disqualifies the statement — the checker cannot see what an expression resolves to,
so that statement is flagged.

**Amazon Bedrock grants** (`bedrock:InvokeModel*` and the other invoke-path actions are
resource-scopable; `Resource = "*"` on them is a `no_wildcard_iam` violation like any other):

- `bedrock-runtime` path, **geographic** profile (`us.`, `eu.`, `apac.`, …):
  `bedrock:InvokeModel` and `bedrock:InvokeModelWithResponseStream` on the inference-profile
  ARN (`arn:${partition}:bedrock:${region}:${account}:inference-profile/<id>`) **and** on the
  `arn:${partition}:bedrock:<destination-region>::foundation-model/<model-id>` ARN of every
  Region the profile routes to; `bedrock:GetInferenceProfile` on the profile.
- `bedrock-runtime` path, **global** profile (`global.<model-id>`): the three-statement policy
  the [global cross-Region inference guide](https://docs.aws.amazon.com/bedrock/latest/userguide/global-cross-region-inference.html)
  requires (read 2026-11-29) — (1) the profile ARN in the requesting Region; (2) the
  requesting Region's `foundation-model/<model-id>` ARN with
  `Condition.StringEquals.bedrock:InferenceProfileArn` = the profile ARN; (3) the
  **Region-less** `arn:${partition}:bedrock:::foundation-model/<model-id>` ARN with
  `aws:RequestedRegion = "unspecified"` and the same `bedrock:InferenceProfileArn` condition.
  Listing destination-Region ARNs is the geographic shape and does not authorize global
  routing. `fixtures/terraform-policy/good-bedrock-scoped-invoke/iam.tf` is the global shape.
- Where the model's card says so, add the account's default project
  (`arn:${partition}:bedrock:${region}:${account}:project/default`). The caller supplies the
  model IDs, profile IDs and Regions from its own design; this rule constrains the shape.
- `bedrock-mantle` path: `bedrock-mantle:CreateInference` on the project ARN
  (`arn:${partition}:bedrock-mantle:${region}:${account}:project/<id>`), optionally narrowed with
  the `bedrock-mantle:Model` condition key. `bedrock-mantle:CallWithBearerToken` is the exception
  above and goes in its own statement. When an AI migration guide says "`bedrock-mantle:*` IAM"
  or names the `AmazonBedrockMantleInferenceAccess` managed policy, it means this action family;
  write it as these two statements, not as a literal `bedrock-mantle:*` action.
- Never `bedrock:*`, and never an invoke grant on a role the application does not run as
  (an operator role gets `bedrock:GetInferenceProfile` on the profile, not invoke).

**Gate mapping:** `no_wildcard_iam`. The gate scans literal policy JSON (heredoc or
`jsonencode({...})`) in the resources above. `aws_iam_policy_document` **data sources** fail
open (their statements are HCL blocks, not literal JSON the reader can inspect), and assume-role
trust policies on `aws_iam_role` are out of scope — so a scoped data-source policy is never
falsely flagged.

---

## Authoring-only rules (not gate-enforced)

The static gate cannot verify these, but well-formed AWS Terraform must still emit them. Apply
them at authoring time alongside the gate-enforced rules above.

## Database — durability & credential hygiene

**Applies to:** `aws_db_instance`, `aws_rds_cluster` and their supporting resources.

1. **`deletion_protection = true`** by default. Add an inline comment:
   `# Set to false only when intentionally destroying this cluster.`
2. **Backups enabled** (`backup_retention_period` > 0).
3. Emit a **DB subnet group + parameter group + security group**; place the instance in
   **private subnets**.
4. **Never** put a database password in a committed variable default or tfvars file.
   Prefer `manage_master_user_password = true` on the RDS instance/cluster when the
   application can consume its managed Secrets Manager secret. Otherwise generate
   and store the credential as below. A generated password and a Secrets Manager
   data source still put the secret value in Terraform state: protect the state
   backend and its access; do not describe this pattern as keeping passwords out
   of state.

   ```hcl
   resource "random_password" "db_master" {
     length  = 32
     special = true
   }

   resource "aws_secretsmanager_secret" "db_master" {
     name = "${var.project_name}/rds/master-credentials"
   }

   resource "aws_secretsmanager_secret_version" "db_master" {
     secret_id     = aws_secretsmanager_secret.db_master.id
     secret_string = jsonencode({ password = random_password.db_master.result })
   }

   data "aws_secretsmanager_secret_version" "db_master" {
     secret_id  = aws_secretsmanager_secret.db_master.id
     depends_on = [aws_secretsmanager_secret_version.db_master]
   }

   # On aws_db_instance (RDS PostgreSQL/MySQL):
   #   password = jsondecode(data.aws_secretsmanager_secret_version.db_master.secret_string)["password"]
   # On aws_rds_cluster (Aurora):
   #   master_password = jsondecode(data.aws_secretsmanager_secret_version.db_master.secret_string)["password"]
   # Never emit master_password on aws_db_instance: the provider rejects it.
   ```

5. **Match the application secret to the database credential.** When ECS injects
   a JSON Secrets Manager value into a scalar `DB_PASSWORD`, select its password
   key: `valueFrom = "${aws_secretsmanager_secret.db_master.arn}:password::"`.
   For an RDS-managed credential use
   `"${aws_db_instance.database.master_user_secret[0].secret_arn}:password::"`.
   The bare ARN injects the entire JSON document, not its password field. Keep
   the task execution role's `secretsmanager:GetSecretValue` permission scoped to
   that same secret (and `kms:Decrypt` to its customer-managed key when used).
   The host, port, database name, username, and secret must all describe the
   same database resource; never infer the relationship from similar labels.
   Fargate Linux JSON-key injection requires platform version `1.4.0` or later
   (or `LATEST`).

## S3 — bucket hardening

**Applies to:** application `aws_s3_bucket` resources (not log-sink buckets, which have their
own policies).

1. **Versioning enabled.**
2. **Encryption:** SSE-S3 or SSE-KMS (a bucket without an explicit SSE block still has default
   SSE-S3 since Jan 2023 — do not treat its absence as unencrypted, but prefer an explicit block).
3. **Block public access** by default (account- and bucket-level).
4. **Lifecycle policies** for cost/retention where applicable.
5. If **public content** is required, front it with **CloudFront + Origin Access Control (OAC)** —
   never a public bucket policy.

## Compute — Fargate / EKS / ECR

1. **Fargate** tasks run in **private subnets**; size from the caller-supplied `aws_config`
   CPU/memory.
2. **EKS:** default to a private API endpoint — `endpoint_private_access = true`,
   `endpoint_public_access = false`. Add a comment: `# Public endpoint disabled. To enable
   kubectl access from outside the VPC set endpoint_public_access = true and restrict
   public_access_cidrs to known CIDRs.`
3. **ECR:** every `aws_ecr_repository` includes `image_scanning_configuration { scan_on_push = true }`
   (free basic scanning catches known CVEs before images reach production).

## Networking — subnet & egress baseline

1. Span at least **2 Availability Zones**.
2. **Public + private subnets**; workloads (compute, database) live in private subnets.
3. **NAT gateway** for private-subnet outbound internet when required. One gateway unless the
   caller's availability answer is multi-AZ (then one per AZ). Every `aws_nat_gateway` carries
   the cost comment, with the rate from the caller's pricing cache (us-east-1 reference:
   `# NAT Gateway: ~$32.85/mo per gateway + $0.045 per GB processed. S3 and ECR image-layer
   traffic bypasses it through the gateway endpoint below.`). NAT data processing is the most
   common first-bill surprise after a PaaS migration; the comment is how the operator learns
   the per-GB meter exists.
4. **S3 gateway endpoint, always.** `aws_vpc_endpoint` with `vpc_endpoint_type = "Gateway"`,
   `service_name = "com.amazonaws.${var.aws_region}.s3"`, and `route_table_ids` covering every
   private route table. It is free, and ECR serves image layers from S3, so without it every
   Fargate or EKS image pull is NAT-processed data. Add the DynamoDB gateway endpoint
   (`...dynamodb`, also free) when the stack contains an `aws_dynamodb_table`.
5. **Interface endpoints** (`ecr.api`, `ecr.dkr`, `logs`, `secretsmanager`, `sts`, ...) cost
   $0.01/hour per endpoint per AZ (~$7.30/month each) plus $0.01/GB (us-east-1, Price List API
   read 2026-11-29). Emit them only when the caller chose endpoint-only egress (no NAT) or a
   compliance framework requires private AWS API paths; five of them in two AZs cost more than
   a NAT gateway, so they are not a cost default.

**Reference HCL (emit in every VPC the stack creates):**

```hcl
resource "aws_vpc_endpoint" "s3" {
  # Free. Keeps S3 and ECR image-layer traffic off the NAT gateway's per-GB meter.
  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${var.aws_region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [aws_route_table.private.id]

  tags = {
    Name = "${var.project_name}-${var.environment}-s3-endpoint"
  }
}
```

## Monitoring — baseline observability

1. A **CloudWatch log group per service** with a sane retention (default 30 days).
2. A **dashboard** with key metrics. (Specific alarm thresholds come from the caller's context —
   the caller supplies success-metric targets; this rule constrains the shape, not the values.)
3. **Exactly one account-wide monthly cost budget per generated root.** When the caller emits an account
   baseline (`baseline.tf` with `aws_budgets_budget.monthly_spend`), that is the budget and the
   workload files add none. When the caller emits a workload stack with no account baseline
   (an agent runtime, a single service) and authors it from this posture, emit
   `aws_budgets_budget` with `budget_type = "COST"`, `time_unit = "MONTHLY"`, `limit_amount`
   from the caller's estimate (`max(50, ceil(estimated_monthly * 1.2))`, the same floor and
   headroom as the baseline), and three `notification` blocks at 50/80/100 percent `ACTUAL`
   to a `var.billing_email` subscriber. A producer with its own budget formula that loads
   this file only for the post-write gate (bedrock-migration-assessment's `setup_bedrock.sh`
   uses `ceil(x * 1.5)` with a $10 floor, scoped to the
   Bedrock service) keeps its formula; this rule asks only that there be one unfiltered
   budget per root. Service-scoped budgets (a `cost_filter` on one service, such as the Amazon Bedrock
   budget an AI migration adds) are additive and never count against this rule; the rule stops a
   second **unfiltered** budget, which would double every alert. Notification-only budgets are free
   (aws.amazon.com/aws-cost-management/aws-budgets/pricing/, read 2026-11-29); do not attach budget
   actions by default.

---

## Compliance-conditional emissions

These are AWS best-practice hardening steps that apply **only when the caller declares a
compliance framework**. The **rule lives here**; the **trigger** (the `compliance` set) is a
caller-context signal (see _Caller-context signals_ above) — the caller passes it in; this file
never reads a source-cloud artifact.

Apply based on the caller-supplied `compliance` set:

| Emit when `compliance` includes…     | Emit                                                                                                                                                                                                                                                          | Gate rule                           |
| ------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------- |
| `pci`, `hipaa`, or `fedramp`         | **VPC flow logs** — `aws_flow_log` for the VPC → a CloudWatch log group. Inline cost note: `# VPC Flow Logs: ~$0.50/GB ingested. Enabled for compliance. Disable if cost is a concern and compliance posture allows.`                                         | `compliance_vpc_flow_logs`          |
| `pci`, `hipaa`, or `fedramp`         | **S3 access logging** — `aws_s3_bucket_logging` for every bucket the stack creates (application buckets **and** the account-baseline CloudTrail/Config buckets) → a dedicated access-log bucket. A regulated stack whose only buckets are the baseline buckets must still emit this, or it fails the gate on baseline-only output. Inline cost note: `# S3 access logging: ~$0.023/GB stored. Enabled for compliance. Disable if cost is a concern and compliance posture allows.` | `compliance_s3_access_logging`      |
| `soc2`, `pci`, `hipaa`, or `fedramp` | **Secret rotation** — a companion `aws_secretsmanager_secret_rotation` (`automatically_after_days = 30`) for every `aws_secretsmanager_secret`, with a TODO comment for the rotation Lambda ARN.                                                              | `compliance_secret_rotation`        |
| `pci`, `hipaa`, or `fedramp`         | **Customer-managed KMS** — an `aws_kms_key` referenced via `kms_key_id` on every `aws_secretsmanager_secret` (AWS-managed key is sufficient otherwise).                                                                                                       | `compliance_customer_managed_kms`   |

When `compliance` is empty, emit **none** of the above — keep the generated Terraform minimal
and immediately applyable. (The account-hardening `baseline.tf` layer — CloudTrail, GuardDuty,
Config, Security Hub — remains the caller's own generation concern for now; it is a candidate to
migrate here later.)

### Gate-enforced compliance rules

The Part 2 policy gate (`scripts/validate-terraform-policy.py`) **statically verifies** the four
controls above when the caller passes the declared regime set as `--compliance …` (see
_Caller-context signals_). Each rule is **fail-open on ambiguity**, exactly like the baseline
rules: it fires only when a gating regime is declared **and** the required control is
unambiguously absent from a construct the stack itself manages. A construct the checker cannot
see — an externally-managed VPC, a CMK ARN passed as a variable — never produces a false
positive. When `--compliance` is absent/empty, none of these run.

| `rule`                            | Regime trigger            | Fires when…                                                                                                            | Fail-open (does **not** fire) when…                                                                                                   |
| --------------------------------- | ------------------------- | ---------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| `compliance_vpc_flow_logs`        | `pci`/`hipaa`/`fedramp`   | the stack manages an `aws_vpc` **and** no `aws_flow_log` exists anywhere                                               | no managed `aws_vpc` (VPC is a data source / variable — not visible)                                                                  |
| `compliance_s3_access_logging`    | `pci`/`hipaa`/`fedramp`   | the stack creates an `aws_s3_bucket` **and** access logging is wired up nowhere — neither a standalone `aws_s3_bucket_logging` nor an inline `logging {}` block on a bucket | no `aws_s3_bucket`. **Per-bucket coverage stays authoring-only** — distinguishing the app bucket from the log sink would risk a false positive |
| `compliance_customer_managed_kms` | `pci`/`hipaa`/`fedramp`   | an `aws_secretsmanager_secret` literally omits `kms_key_id` (falls back to the AWS-managed key). Fires **per secret**  | `kms_key_id` is present with **any** value (ARN, resource ref, or `var.x`) — the value is not inspected, so an external/variable CMK is accepted |
| `compliance_secret_rotation`      | `soc2`/`pci`/`hipaa`/`fedramp` | the stack has an `aws_secretsmanager_secret` **and** no `aws_secretsmanager_secret_rotation` exists anywhere      | no `aws_secretsmanager_secret`. **Per-secret pairing stays authoring-only** — matching each rotation's `secret_id` would risk a false positive on a variable-driven id |

**Left authoring-only on purpose** (cannot be statically verified without risking a false
positive on a hard completion gate):

- **Per-bucket** S3-logging coverage and **per-secret** rotation pairing — the gate requires the
  control to exist at all (≥1 `aws_s3_bucket_logging` **or** an inline `logging {}` block / ≥1 `aws_secretsmanager_secret_rotation`),
  but "every application bucket is logged" and "every secret has its own rotation" need a
  resource-to-resource correlation the static reader deliberately does not attempt.
- **Whether a referenced KMS key is truly customer-managed** — the gate requires a secret to
  reference a `kms_key_id`, but does not parse the ARN/alias to prove it is not the AWS-managed
  key (e.g. a literal `"alias/aws/secretsmanager"`), and it does **not** require an in-stack
  `aws_kms_key` resource because a legitimately-external CMK is passed in as a variable.
- The **inline cost-note comments** on flow logs / S3 logging — comment text is not a policy fact.
