---
_fragment: docs-data
_of_phase: generate
_contributes:
  - scripts/migrate-postgres.sh
  - scripts/migrate-redis.sh
---

# Database migration scripts

> Conditional fragment. Load only when `aws-design.json` contains a PostgreSQL,
> Redis/Valkey, or Kafka data store. Writes the database migration scripts only. The
> guide's Phase 2 section is rendered by `generate-docs.md` from
> `phases/generate/generate-docs-phase2-template.md`; this fragment writes no snippet
> for another fragment to consume.

**Execute ALL steps in order. Do not skip or optimize.**

---

## Step 0: Detect data stores

Read `aws-design.json`.services[] and set `has_postgres` when any `aws_service`
contains `RDS PostgreSQL` or `Aurora PostgreSQL`, `has_redis` when any is
`ElastiCache Valkey` or `ElastiCache Redis` (not Memcached), and `has_kafka` when any
is `Amazon MSK`.

For every `{{...}}` placeholder in the scripts below, resolve the value from
`aws-design.json`, `preferences.json`, and `heroku-resource-inventory.json` using
`generate-docs.md`'s Template Variable Resolution rules; never invent one. The scripts
use the source/target connection placeholders (`{{SOURCE_DB_*}}`, `{{TARGET_DB_*}}`,
`{{SOURCE_REDIS_*}}`, `{{TARGET_REDIS_*}}`). The guide's Phase 2 section is rendered
separately by `generate-docs.md` from
`phases/generate/generate-docs-phase2-template.md`.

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

## Step 4: Start the Scripts Through bash

Do not rely on the executable bit: the file-write tool does not set it, and the window that writes these scripts runs no command. Every command that `MIGRATION_GUIDE.md` and `README.md` print starts a script through `bash`, from the migration directory, never as `./scripts/<name>.sh`:

```bash
bash scripts/migrate-postgres.sh   # (if generated); `--verify` is passed the same way
bash scripts/migrate-redis.sh      # (if generated)
```
