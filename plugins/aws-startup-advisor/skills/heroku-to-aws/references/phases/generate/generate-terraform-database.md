---
_fragment: terraform-database
_of_phase: generate
_contributes:
  - terraform/database.tf
---

# Database Terraform (`database.tf`)

> Conditional fragment. Load only when `aws-design.json` has a service with
> `aws_service` containing "RDS" or "Aurora". Produces `database.tf`. It holds Step 7
> of the Terraform steps and runs after `generate-terraform.md` (Steps 0 to 5.5) and
> the Step 6 fragment when the design has one.

---

## Step 7: Generate `database.tf`

For each service in `aws-design.json` where `aws_service` is "RDS PostgreSQL" or "Aurora PostgreSQL":

### Resolve RDS windows before writing resources

The main-window Decision gate runs `rds_windows.py` from the installed
`tf-best-practices` skill against the confirmed preferences before dispatch.
This worker MUST read its saved `$MIGRATION_DIR/rds-windows.json` and use
those values for both RDS and Aurora. Do not execute the helper here: the
worker shell remains scoped to the Terraform policy checker.

A daily backup range and a weekly maintenance range have different formats
and MUST NOT both be populated from the same maintenance preference.

The helper preserves explicit UTC ranges, rejects invalid or overlapping
windows, and fills absent windows with deterministic non-overlapping
30-minute windows. `global.backup_window`, when supplied, must use
`hh:mm-hh:mm`; an explicit `global.maintenance_window` must use
`ddd:hh:mm-ddd:hh:mm`. Existing maintenance choices with `day` and `hour_utc`
select the first permitted day (Tuesday for Tuesday-Thursday, Saturday for
Saturday-Sunday). `"flexible"` or an absent maintenance preference defaults
to Sunday 04:00-04:30 UTC; an absent backup preference prefers 03:00-03:30 UTC
and moves only when needed to avoid maintenance. These defaults are not a
customer-specific off-peak recommendation.

If the saved result is missing or invalid, you MUST stop database generation
and return to the main-window Decision gate to resolve it. You MUST NOT
silently change an explicit window or continue with unvalidated placeholders.

### DB Subnet Group (always needed for database services)

```hcl
resource "aws_db_subnet_group" "main" {
  name       = "${var.project_name}-${var.environment}-db-subnet"
  subnet_ids = <private_subnet_references>

  tags = {
    Name = "${var.project_name}-${var.environment}-db-subnet"
  }
}
```

**Normalize `aws_config.engine_version` first** (RDS and Aurora PostgreSQL). A design saved before Design took the version from the source database carries the literal `"15"` for every database, and the decide-complete resume path reuses it without re-running Design. For each entry, read the source add-on's `config.pg_version` from `heroku-resource-inventory.json` (the entry's `source_resource_id` is its `resource_id`) and take the integer before the first `.`. When the saved `engine_version` is lower than that major, use the source major instead, for `engine_version`, for `family = "postgres<major_version>"` below and for `family = "aurora-postgresql<major_version>"` in the Aurora block, and append an entry to `generation-warnings.json` (Step 10) with the entry's `service_id`, the reason "Saved design targeted PostgreSQL {saved}; the source database runs {major}. Generated {major}." and the recommendation "Confirm the target version before applying." Only ever raise the version: a saved version equal to or above the source major is used as saved, so a design that already passed Estimate keeps its other decisions, and an entry whose add-on has no captured `pg_version` is left exactly as saved. Never error on the older value.
### RDS PostgreSQL (when `aws_service == "RDS PostgreSQL"`)

```hcl
# RDS PostgreSQL — <heroku_app>
# Heroku source: heroku-postgresql:<plan>
resource "aws_db_instance" "<app_sanitized>_postgres" {
  identifier     = "${var.project_name}-${var.environment}-postgres"
  engine         = "postgres"
  engine_version = "<aws_config.engine_version>"
  instance_class = "<aws_config.instance_class>"

  allocated_storage     = <aws_config.storage_gb>
  max_allocated_storage = <aws_config.storage_gb * 2>
  storage_type          = "gp3"
  storage_encrypted     = true
  # {{IF compliance.tf emits aws_kms_key.stack}}
  kms_key_id = aws_kms_key.stack.arn
  # {{ENDIF}}

  db_name  = var.db_name
  username = var.db_username
  password = var.db_password

  multi_az               = <aws_config.multi_az>
  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.database.id]

  # {{IF migration_approach == "interim_cutover_data_first"}}
  # INTERIM ONLY — defaults to false (private). Only Paths B and C in
  # MIGRATION_GUIDE.md "Interim Database Exposure" Step 2 need this true, and
  # they also require the DB subnet group to sit in internet-gateway-routed
  # subnets. Path A (Private Space VPC peering) keeps this false.
  publicly_accessible = var.interim_db_public_access
  # {{ENDIF}}

  backup_retention_period = 7
  backup_window           = "<rds-windows.json.backup_window>"
  maintenance_window      = "<rds-windows.json.maintenance_window>"

  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.project_name}-${var.environment}-postgres-final"

  parameter_group_name = aws_db_parameter_group.<app_sanitized>_postgres.name

  tags = {
    Name      = "${var.project_name}-${var.environment}-postgres"
    HerokuApp = "<heroku_app>"
  }
}

# {{IF aws_config.read_replicas > 0}}
# Read replicas — one per Heroku follower collapsed onto this database (Design 2B-F).
# A Multi-AZ standby cannot serve reads; these can. Same class as the primary.
resource "aws_db_instance" "<app_sanitized>_postgres_replica" {
  count               = <aws_config.read_replicas>
  identifier          = "${var.project_name}-${var.environment}-postgres-replica-${count.index + 1}"
  replicate_source_db = aws_db_instance.<app_sanitized>_postgres.identifier
  instance_class      = "<aws_config.instance_class>"
  storage_encrypted   = true
  publicly_accessible = false
  vpc_security_group_ids = [aws_security_group.database.id]
  skip_final_snapshot    = true
  tags = {
    Name      = "${var.project_name}-${var.environment}-postgres-replica-${count.index + 1}"
    HerokuApp = "<heroku_app>"
    Role      = "read-replica"
  }
}

output "postgres_replica_endpoints_<app_sanitized>" {
  value = aws_db_instance.<app_sanitized>_postgres_replica[*].endpoint
}
# {{ENDIF}}

resource "aws_db_parameter_group" "<app_sanitized>_postgres" {
  name   = "${var.project_name}-${var.environment}-postgres-params"
  family = "postgres<major_version>" # <major_version> is the integer part of aws_config.engine_version

  parameter {
    name  = "log_connections"
    value = "1"
  }

  parameter {
    name  = "log_disconnections"
    value = "1"
  }

  # {{IF migration_approach == "interim_cutover_data_first"}}
  # Prerequisite for interim Heroku access: reject any non-TLS connection.
  # Static parameter — takes effect on the next instance reboot.
  parameter {
    name         = "rds.force_ssl"
    value        = "1"
    apply_method = "pending-reboot"
  }
  # {{ENDIF}}

  tags = {
    Name = "${var.project_name}-${var.environment}-postgres-params"
  }
}

variable "db_name" {
  description = "PostgreSQL database name"
  type        = string
  default     = "app"
}

variable "db_username" {
  description = "PostgreSQL master username"
  type        = string
  sensitive   = true
}

variable "db_password" {
  description = "PostgreSQL master password"
  type        = string
  sensitive   = true
}

# {{IF migration_approach == "interim_cutover_data_first"}}
variable "interim_db_public_access" {
  description = "INTERIM ONLY: expose the database on a public endpoint while the app still runs on Heroku. Leave false unless MIGRATION_GUIDE.md 'Interim Database Exposure' Step 2 Path B or C applies. Reset to false after the Phase 6 rollback window (MIGRATION_GUIDE.md 'Interim Database Exposure' Step 4), never at cutover."
  type        = bool
  default     = false
}
# {{ENDIF}}
```

### Aurora PostgreSQL (when `aws_service == "Aurora PostgreSQL"`)

```hcl
# Aurora PostgreSQL — <heroku_app>
# Heroku source: heroku-postgresql:<plan> (multi-az-ha/multi-region availability)
resource "aws_rds_cluster" "<app_sanitized>_aurora" {
  cluster_identifier = "${var.project_name}-${var.environment}-aurora"
  engine             = "aurora-postgresql"
  engine_version     = "<aws_config.engine_version>"

  database_name   = var.db_name
  master_username = var.db_username
  master_password = var.db_password

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.database.id]

  backup_retention_period      = 7
  preferred_backup_window      = "<rds-windows.json.backup_window>"
  preferred_maintenance_window = "<rds-windows.json.maintenance_window>"
  storage_encrypted            = true
  # {{IF compliance.tf emits aws_kms_key.stack}}
  kms_key_id = aws_kms_key.stack.arn
  # {{ENDIF}}

  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.project_name}-${var.environment}-aurora-final"

  # {{IF migration_approach == "interim_cutover_data_first"}}
  # Prerequisite for interim Heroku access: reject any non-TLS connection.
  # On Aurora, rds.force_ssl is a CLUSTER-level parameter, so it needs its own
  # aws_rds_cluster_parameter_group — attaching the instance-level
  # aws_db_parameter_group used by the RDS branch does not work here.
  db_cluster_parameter_group_name = aws_rds_cluster_parameter_group.<app_sanitized>_aurora.name
  # {{ENDIF}}

  tags = {
    Name      = "${var.project_name}-${var.environment}-aurora"
    HerokuApp = "<heroku_app>"
  }
}

# {{IF migration_approach == "interim_cutover_data_first"}}
# INTERIM ONLY — enforces TLS on the cluster for the duration of the interim
# window. Aurora PostgreSQL 16 and older default rds.force_ssl to 0 (OFF), unlike
# RDS for PostgreSQL 15+ which defaults to 1, so on this branch the parameter must
# be set explicitly or the database accepts plaintext connections.
# In a cluster parameter group this parameter is DYNAMIC: no apply_method and no
# reboot are required, which is why this block has neither.
resource "aws_rds_cluster_parameter_group" "<app_sanitized>_aurora" {
  name   = "${var.project_name}-${var.environment}-aurora-cluster-params"
  family = "aurora-postgresql<major_version>" # <major_version> is the integer part of aws_config.engine_version

  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-aurora-cluster-params"
  }
}
# {{ENDIF}}

resource "aws_rds_cluster_instance" "<app_sanitized>_aurora" {
  # writer + readers. One reader always; each additional Heroku follower collapsed onto this
  # database (aws_config.read_replicas, Design 2B-F) adds a reader.
  count              = <1 + max(1, aws_config.read_replicas)>
  identifier         = "${var.project_name}-${var.environment}-aurora-${count.index + 1}"
  cluster_identifier = aws_rds_cluster.<app_sanitized>_aurora.id
  instance_class     = "<aws_config.instance_class>"
  engine             = aws_rds_cluster.<app_sanitized>_aurora.engine
  engine_version     = aws_rds_cluster.<app_sanitized>_aurora.engine_version

  # {{IF migration_approach == "interim_cutover_data_first"}}
  # INTERIM ONLY — defaults to false (private). On Aurora, public access is an
  # INSTANCE-level attribute, so it belongs here rather than on aws_rds_cluster.
  # Only Paths B and C in MIGRATION_GUIDE.md "Interim Database Exposure" Step 2
  # need this true, and they also require the DB subnet group to sit in
  # internet-gateway-routed subnets. Path A (Private Space VPC peering) keeps it
  # false.
  publicly_accessible = var.interim_db_public_access
  # {{ENDIF}}

  tags = {
    Name = "${var.project_name}-${var.environment}-aurora-${count.index + 1}"
  }
}
```

### RDS Proxy (when `aws_config.rds_proxy == true`)

```hcl
# RDS Proxy — Connection pooling replacement for Heroku connection pooling
resource "aws_db_proxy" "<app_sanitized>_postgres" {
  name                   = "${var.project_name}-${var.environment}-proxy"
  debug_logging          = false
  engine_family          = "POSTGRESQL"
  idle_client_timeout    = 1800
  require_tls            = true
  role_arn               = aws_iam_role.rds_proxy.arn
  vpc_security_group_ids = [aws_security_group.database.id]
  vpc_subnet_ids         = <private_subnet_references>

  auth {
    auth_scheme = "SECRETS"
    iam_auth    = "DISABLED"
    secret_arn  = aws_secretsmanager_secret.db_credentials.arn
  }

  tags = {
    Name      = "${var.project_name}-${var.environment}-proxy"
    HerokuApp = "<heroku_app>"
  }
}

resource "aws_db_proxy_default_target_group" "<app_sanitized>_postgres" {
  db_proxy_name = aws_db_proxy.<app_sanitized>_postgres.name

  connection_pool_config {
    max_connections_percent = 100
  }
}

resource "aws_db_proxy_target" "<app_sanitized>_postgres" {
  db_proxy_name          = aws_db_proxy.<app_sanitized>_postgres.name
  target_group_name      = aws_db_proxy_default_target_group.<app_sanitized>_postgres.name
  db_instance_identifier = aws_db_instance.<app_sanitized>_postgres.identifier
}

# Secrets Manager for RDS Proxy authentication
resource "aws_secretsmanager_secret" "db_credentials" {
  name = "${var.project_name}-${var.environment}/db-credentials"

  tags = {
    Name = "${var.project_name}-${var.environment}-db-credentials"
  }
}

resource "aws_secretsmanager_secret_version" "db_credentials" {
  secret_id = aws_secretsmanager_secret.db_credentials.id
  secret_string = jsonencode({
    username = var.db_username
    password = var.db_password
  })
}

# IAM Role for RDS Proxy
resource "aws_iam_role" "rds_proxy" {
  name = "${var.project_name}-${var.environment}-rds-proxy"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Action = "sts:AssumeRole"
      Effect = "Allow"
      Principal = {
        Service = "rds.amazonaws.com"
      }
    }]
  })

  tags = {
    Name = "${var.project_name}-${var.environment}-rds-proxy-role"
  }
}

resource "aws_iam_role_policy" "rds_proxy_secrets" {
  name = "secrets-access"
  role = aws_iam_role.rds_proxy.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect = "Allow"
      Action = [
        "secretsmanager:GetSecretValue",
        "secretsmanager:DescribeSecret"
      ]
      Resource = [aws_secretsmanager_secret.db_credentials.arn]
    }]
  })
}
```

**Database rules:**

- Storage encrypted by default (`storage_encrypted = true`); `kms_key_id = aws_kms_key.stack.arn` is added when `generate-terraform.md` Step 1.6 emits that key (`global.key_management` is `cmk` or `hsm`) — otherwise AWS-managed encryption applies and the argument is omitted. A same-Region read replica inherits the primary's key automatically and never sets this argument itself.
- Final snapshot enabled (`skip_final_snapshot = false`)
- `max_allocated_storage` set to 2× initial for auto-scaling headroom
- Aurora always has 2 instances (writer + reader) for HA
- RDS Proxy emitted ONLY when `aws_config.rds_proxy == true` (connection pooling was enabled on source)
- Credentials stored in Secrets Manager (not inline)

**Compliance-conditional.** Step 0's authoring posture requires these, and the policy gate checks
them, so the emitted `aws_secretsmanager_secret.db_credentials` must carry them by construction — a
template copied as-is would otherwise fail `compliance_secret_rotation` (and, for
`pci`/`hipaa`/`fedramp`, `compliance_customer_managed_kms`). The two controls have **different
regime gates** — do not fold them under one `pci`/`hipaa`/`fedramp` condition:

- **Rotation companion — when `global.compliance` contains `soc2`, `pci`, `hipaa`, or `fedramp`.**
  Emit `aws_secretsmanager_secret_rotation.db_credentials` with
  `secret_id = aws_secretsmanager_secret.db_credentials.id` and a `rotation_rules { automatically_after_days = 30 }`,
  wired to a rotation Lambda (`rotation_lambda_arn`). `compliance_secret_rotation` gates on `soc2`
  as well as pci/hipaa/fedramp, so a **soc2-only** run must emit it too — gating this on
  pci/hipaa/fedramp alone leaves a soc2 run failing the gate.
- **Customer-managed KMS on the secret — when `global.compliance` contains `pci`, `hipaa`, or
  `fedramp`.** Set `kms_key_id` on `aws_secretsmanager_secret.db_credentials` to a **declared**
  customer-managed key. When Step 1.6 emitted `aws_kms_key.stack` (`global.key_management` is `cmk`
  or `hsm`), reference `aws_kms_key.stack.arn`. When it did **not** (`key_management = aws_managed`,
  the default), emit a dedicated `aws_kms_key.db_credentials` here and reference its `.arn` — never
  reference `aws_kms_key.stack` unconditionally, or an `aws_managed` run fails `terraform validate`
  with "Reference to undeclared resource". Without a CMK the secret falls back to the AWS-managed
  `aws/secretsmanager` key, which these regimes do not accept (`compliance_customer_managed_kms`).

With no gating regime declared, emit neither — the secret above is unchanged.
