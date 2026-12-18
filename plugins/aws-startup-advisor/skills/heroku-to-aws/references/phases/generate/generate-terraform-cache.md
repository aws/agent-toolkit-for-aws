---
_fragment: terraform-cache
_of_phase: generate
_contributes:
  - terraform/cache.tf
---

# Cache Terraform (`cache.tf`)

> Conditional fragment. Load only when `aws-design.json` has a service with
> `aws_service` containing "ElastiCache". Produces `cache.tf`. It holds Step 8 of the
> Terraform steps and runs after `generate-terraform.md` (Steps 0 to 5.5) and the
> Step 6 and Step 7 fragments when the design has them.

---

## Step 8: Generate `cache.tf`

For each service in `aws-design.json` where `aws_service` is "ElastiCache Valkey" (default) or "ElastiCache Redis" (only when Design recorded `aws_config.engine: "redis"`); `ElastiCache Memcached` stays a no-Terraform warning:

```hcl
# ElastiCache <Valkey|Redis> — <heroku_app>
# Heroku source: heroku-redis:<plan>

resource "aws_elasticache_subnet_group" "main" {
  name       = "${var.project_name}-${var.environment}-cache-subnet"
  subnet_ids = <private_subnet_references>

  tags = {
    Name = "${var.project_name}-${var.environment}-cache-subnet"
  }
}

resource "aws_elasticache_replication_group" "<app_sanitized>_redis" {
  replication_group_id = "${var.project_name}-${var.environment}-redis"
  description          = "Cache for ${var.project_name} (migrated from Heroku Redis / Key-Value Store)"

  engine               = "<aws_config.engine>" # "valkey" by default
  engine_version       = "<aws_config.engine_version>"
  node_type            = "<aws_config.node_type>"
  num_cache_clusters   = <2 if multi_az else 1>
  port                 = 6379

  # High Availability
  automatic_failover_enabled = <aws_config.automatic_failover>
  multi_az_enabled           = <aws_config.multi_az>

  # Encryption
  at_rest_encryption_enabled = true
  transit_encryption_enabled = <aws_config.transit_encryption>
  # {{IF compliance.tf emits aws_kms_key.stack}}
  kms_key_id = aws_kms_key.stack.arn
  # {{ENDIF}}

  # Network
  subnet_group_name  = aws_elasticache_subnet_group.main.name
  security_group_ids = [aws_security_group.cache.id]

  # Maintenance
  maintenance_window       = "<preferences.json.global.maintenance_window formatted>"
  snapshot_retention_limit = 7
  snapshot_window          = "03:00-05:00"

  # Parameter group
  parameter_group_name = aws_elasticache_parameter_group.<app_sanitized>_redis.name

  tags = {
    Name      = "${var.project_name}-${var.environment}-redis"
    HerokuApp = "<heroku_app>"
  }
}

resource "aws_elasticache_parameter_group" "<app_sanitized>_redis" {
  name   = "${var.project_name}-${var.environment}-redis-params"
  family = "<engine><major_version>" # valkey7, valkey8; redis7 only when engine is redis

  parameter {
    name  = "maxmemory-policy"
    value = "volatile-lru"
  }

  tags = {
    Name = "${var.project_name}-${var.environment}-redis-params"
  }
}
```

**ElastiCache rules:**

- `automatic_failover_enabled` and `multi_az_enabled`: Set to `true` if and only if source Heroku Redis has HA enabled (`aws_config.automatic_failover == true`)
- `transit_encryption_enabled`: Set to `true` if and only if source has encryption-in-transit (`aws_config.transit_encryption == true`)
- `at_rest_encryption_enabled`: Always `true` (security best practice); `kms_key_id = aws_kms_key.stack.arn` is added when `generate-terraform.md` Step 1.6 emits that key (`global.key_management` is `cmk` or `hsm`) — otherwise AWS-managed encryption applies and the argument is omitted.
- `num_cache_clusters`: 2 when Multi-AZ enabled, 1 when single-AZ
- `engine`: From `aws_config.engine` — `valkey` by default (Redis OSS-compatible, 20% cheaper, Database-SP-eligible); `redis` only when Design recorded that exception. **Legacy resume:** a saved `aws-design.json` written before this field existed has no `engine`; derive it from the label before applying any rule — `"ElastiCache Redis"` → `engine = "redis"` and keep its `engine_version` (e.g. `7.0`) and `redis<major>` family unchanged; `"ElastiCache Valkey"` → `valkey`. Never drop the cache or switch engines on a design that already passed Estimate; note the derivation in `generation-infra.json`
- `engine_version`: From `aws_config.engine_version` (a Valkey version such as `7.2` when the engine is Valkey)
- `family`: `<engine><major>` — `valkey7` for Valkey 7.2, `valkey8` for 8.x, `redis7` for Redis OSS 7.x
- `node_type`: From `aws_config.node_type` (mapped from Redis Plan Table)
