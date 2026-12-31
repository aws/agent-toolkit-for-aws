# Generate Phase: 02-migrate-data.sh template

> Loaded by generate-artifacts-scripts.md Step 2 only when `has_data_migration` is true. Step 1's flags and the Script Rules in that file apply here.

Based on database and storage resources in `aws-design.json`:

**Script preamble** — emit FIRST, whenever this script is generated (any subsection below
active). The shebang, failure mode, and dry-run plumbing are not gated on any single resource
flag: a BigQuery-only project generates only the deferral notice below, and that script still
has to satisfy Script Quality Rule 1 (`set -euo pipefail`):

```bash
#!/usr/bin/env bash
set -euo pipefail
# Data migration
# Usage: ./02-migrate-data.sh [--execute]

DRY_RUN=true
[ "$#" -le 1 ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
case "${1:-}" in
  "") ;;
  --execute) DRY_RUN=false ;;
  *) echo "Usage: $0 [--execute]" >&2; exit 2 ;;
esac
echo "Mode: $([ "$DRY_RUN" = true ] && echo 'DRY RUN' || echo 'EXECUTE')"
```

**Cloud SQL PostgreSQL to PostgreSQL RDS/Aurora** — include only when both the source
and target engines are explicitly PostgreSQL. `has_databases` alone does not establish
engine compatibility. Unknown engines and other database mappings use the HOLD path below:

Read `preferences.json` → `design_constraints.cutover_strategy` first. If it is `zero-downtime`,
emit the **zero-downtime notice** block below (reason code `zero-downtime-requested`) before the
engine check and before tool selection, for any engine and size band. Then continue with the
normal tool selection: read `design_constraints.db_size.value` to select the migration tool.
For the supported PostgreSQL bands the offline copy is still generated, behind the
`ACCEPT_OFFLINE_DOWNTIME=yes` acknowledgement below:

**Inventory cross-check (before selecting the tool):** If `gcp-resource-inventory.json` has a `google_sql_database_instance` with a disk size (`config.disk_size_gb` or legacy variants), map it to the Q13b band and compare against `db_size.value`. Terraform disk size is **allocated capacity — an upper bound on actual data**, so the comparison is asymmetric:

- **`db_size.value` band is LARGER than the allocated band** — data cannot exceed its allocation, UNLESS the disk can autoresize. Branch on `config.disk_autoresize` (extracted by Discover only when explicitly set in HCL):
  - Explicitly `true` — the allocation is a starting point, not a cap; the disk may have grown since the Terraform was written. Keep the user's answer; no warning. Note it in the script header comment (`# db_size source: user answer [value]; terraform disk_size_gb=[N] is autoresize-enabled, not a cap`).
  - Explicitly `false`, or absent — treat the allocation as the effective bound. Warn and use the allocated band:

  > **Database size inconsistency:** Clarify recorded `db_size: [value]` but Terraform only allocates `disk_size_gb: [N]` ([band]). Using the allocated band for tool selection — say "use my answer instead" if the disk has grown since this Terraform was written (e.g. autoresize is enabled outside this Terraform).

- **`db_size.value` band is SMALLER than the allocated band** — plausible (actual data below allocation is the normal case). Keep the user's answer; no warning.

Record any override in the script header comment (`# db_size source: terraform disk_size_gb=[N] (allocated), overrode preferences value [value]`).

**Runtime size measurement (emit for supported PostgreSQL copy paths only):** Because neither the Q13b answer nor the allocated disk measures actual data, the generated script must measure it before migrating. Emit this block in the shared preamble (after connection variables), tailoring the advisory to the tool the script was generated with:

```bash
# Allocated disk is an upper bound, not a measurement — check actual data size first.
if [ "$DRY_RUN" = false ] && [ -n "$SOURCE_HOST" ] && [ -n "${SOURCE_DB_PASSWORD:-}" ]; then
  ACTUAL_GB=$(PGPASSWORD="$SOURCE_DB_PASSWORD" psql -X --no-password -v ON_ERROR_STOP=1 -h "$SOURCE_HOST" -p "${SOURCE_PORT:-5432}" -U "${SOURCE_DB_USER:-postgres}" -d "$DATABASE_NAME" -At \
    -c "SELECT ceil(pg_database_size(current_database()) / 1024.0^3)")
  echo "Actual database size: ${ACTUAL_GB} GB (this script was generated for the [band] band)"
else
  ACTUAL_GB=""
  echo "SKIP: actual-size check runs in execute mode with source credentials."
fi
```

Follow it with ONE tool-appropriate advisory branch:

- pgcopydb script: `if [ -n "$ACTUAL_GB" ] && [ "$ACTUAL_GB" -lt 10 ]; then echo "NOTE: actual data is under 10 GB — plain pg_dump/pg_restore would be simpler (no pgcopydb install). Consider regenerating."; fi`
- pg_dump script: `if [ -n "$ACTUAL_GB" ] && [ "$ACTUAL_GB" -ge 10 ]; then echo "WARNING: actual data is ${ACTUAL_GB} GB — pg_dump may exceed your maintenance window above 10 GB. Regenerate with pgcopydb before proceeding."; exit 1; fi` (hard stop: undersized tooling is the dangerous direction; oversized is merely inconvenient. The query runs only in execute mode; the first dry run is offline. The operator must fill in the connection inputs before `--execute`)

- `"<10GB"` → use **pg_dump/pg_restore**
- `"10-100GB"` or `"100-500GB"` → use **pgcopydb** (parallel single copy; this template does not configure CDC)
- `">500GB"` → **HOLD** for a reviewed migration workflow (DMS full-load + CDC may be appropriate, but this template does not implement it)
- `"unknown"` → **HOLD** until actual data size and the permitted maintenance window are verified

Generate the script with conditional branches based on `db_size`:

```bash
# Cloud SQL → RDS data migration
# Tool selection based on database size (preferences.json design_constraints.db_size.value):
# <10GB: pg_dump/pg_restore
# 10-500GB: pgcopydb (parallel single copy; benchmark the maintenance window)
# >500GB: HOLD for a separately reviewed migration workflow
# unknown: HOLD until actual size and the permitted maintenance window are verified
# Note: band comes from Q13b / allocated disk (an upper bound) — the preamble below
# measures ACTUAL data size and warns (or stops) if this tool choice doesn't fit it.

echo "=== Database Migration: Cloud SQL → RDS ==="

SOURCE_HOST="${SOURCE_HOST:-}" # Cloud SQL DNS hostname or IPv4 address, WITHOUT a port
TARGET_HOST="${TARGET_HOST:-}" # Matching RDS address output (not endpoint containing :port)
SOURCE_PORT="${SOURCE_PORT:-5432}"
TARGET_PORT="${TARGET_PORT:-5432}"
SOURCE_DB_USER="${SOURCE_DB_USER:-postgres}"
TARGET_DB_USER="${TARGET_DB_USER:-postgres}"
DATABASE_NAME="${DATABASE_NAME:-}" # Exact database name; must exist on the target
```

You MUST emit this execution guard after the missing-input check and before any database
connection. It implements a bounded offline copy. Acknowledgements must refer to the
write-freeze mechanism and evidence in the guide; a script cannot infer that all writers
are stopped. Generate `verify-database-integrity.sh` only if the discovered schema permits
a complete, tested verifier. Otherwise require an operator-supplied `DATA_VERIFIER` and
leave execution/cutover on HOLD until it exists. The verifier MUST independently compare
source and target table inventories, exact row counts, deterministic content checksums,
and required sequence/application invariants; mismatch, missing coverage or query failure
MUST return nonzero. Equal row counts alone do not establish equal data.

**Generation readiness gate:** before presenting the scripts as executable, inspect the
actual verifier file, run it with mismatch and query-failure fixtures, and record the
covered tables, checksum strategy and invariant coverage. An executable bit, a zero exit
code from an echo/no-op, or an operator assertion is not verification. If this evidence is
unavailable, keep the `DATA_VERIFIER` requirement unresolved, explicitly label data
migration **unfinished / HOLD** in the guide, README, HTML report and generation plan,
and do not claim the stack is ready to migrate or cut over. Generating documentation or
passing an artifact inventory check does not satisfy this gate.

```bash
# Offline-copy guard and password-free connection arguments.
# Default verifier path resolves from this script, not the caller's directory.
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
DATA_VERIFIER="${DATA_VERIFIER:-$SCRIPT_DIR/verify-database-integrity.sh}"
if [ "$DRY_RUN" = false ]; then
  if [ "${SOURCE_WRITES_FROZEN:-}" != yes ] || [ "${TARGET_WRITES_FROZEN:-}" != yes ]; then
    echo "HOLD: freeze all source and target application writers; preserve database reads." >&2
    exit 1
  fi
  if [ ! -f "$DATA_VERIFIER" ] || [ ! -x "$DATA_VERIFIER" ]; then
    echo "HOLD: DATA_VERIFIER must name a reviewed executable data-integrity check." >&2
    exit 1
  fi
  for name in SOURCE_HOST TARGET_HOST; do
    value="${!name}"
    case "$value" in
      ""|*[!a-zA-Z0-9._-]*)
        echo "HOLD: $name must be a DNS hostname or IPv4 address without :port or a URI." >&2
        exit 1 ;;
    esac
  done
  for name in SOURCE_PORT TARGET_PORT; do
    value="${!name}"
    case "$value" in
      ""|*[!0-9]*) echo "HOLD: $name must be an integer TCP port." >&2; exit 1 ;;
    esac
    if [ "${#value}" -gt 5 ] || [ "$((10#$value))" -lt 1 ] || [ "$((10#$value))" -gt 65535 ]; then
      echo "HOLD: $name must be between 1 and 65535." >&2
      exit 1
    fi
    printf -v "$name" '%s' "$((10#$value))"
  done
  if [ "$SOURCE_HOST:$SOURCE_PORT:$DATABASE_NAME" = "$TARGET_HOST:$TARGET_PORT:$DATABASE_NAME" ]; then
    echo "HOLD: source and target must be different databases." >&2
    exit 1
  fi
  # psql/pg_dump treat a -d value containing '=' or a URI prefix as a connection string.
  case "$DATABASE_NAME" in
    *=*|postgresql://*|postgres://*)
      echo "HOLD: this database name needs a reviewed explicit-connection variant." >&2
      exit 1 ;;
  esac
  # libpq password files are line-oriented. Reject unsupported newlines rather than corrupting them.
  for name in DATABASE_NAME SOURCE_DB_USER TARGET_DB_USER SOURCE_DB_PASSWORD TARGET_DB_PASSWORD; do
    value="${!name}"
    case "$value" in
      *$'\n'*|*$'\r'*) echo "HOLD: multiline $name needs a separately reviewed authentication setup." >&2; exit 1 ;;
    esac
  done
  export PGSSLMODE="${PGSSLMODE:-require}"
  case "$PGSSLMODE" in
    require|verify-ca|verify-full) ;;
    *) echo "HOLD: PGSSLMODE must require TLS (require, verify-ca or verify-full)." >&2; exit 1 ;;
  esac
  unset PGPASSWORD # A caller's global password must not override the per-host password file.
  # Quote libpq keyword values; passwords never enter command-line arguments or logged URIs.
  conn_value() {
    local value="$1" char i
    printf "'"
    for ((i = 0; i < ${#value}; i = i + 1)); do
      char="${value:i:1}"
      case "$char" in
        "\\"|"'") printf '\\%s' "$char" ;;
        *) printf '%s' "$char" ;;
      esac
    done
    printf "'"
  }
  pass_field() {
    local value="$1" char i
    for ((i = 0; i < ${#value}; i = i + 1)); do
      char="${value:i:1}"
      case "$char" in
        "\\"|":") printf '\\%s' "$char" ;;
        *) printf '%s' "$char" ;;
      esac
    done
  }
  SOURCE_CONNINFO="host=$(conn_value "$SOURCE_HOST") port=$SOURCE_PORT user=$(conn_value "$SOURCE_DB_USER") dbname=$(conn_value "$DATABASE_NAME") sslmode=$(conn_value "$PGSSLMODE")"
  TARGET_CONNINFO="host=$(conn_value "$TARGET_HOST") port=$TARGET_PORT user=$(conn_value "$TARGET_DB_USER") dbname=$(conn_value "$DATABASE_NAME") sslmode=$(conn_value "$PGSSLMODE")"
  DB_AUTH_DIR=$(mktemp -d "${TMPDIR:-/tmp}/gcp-migration-auth.XXXXXX")
  chmod 700 "$DB_AUTH_DIR"
  export PGPASSFILE="$DB_AUTH_DIR/pgpass"
  trap 'rm -rf "$DB_AUTH_DIR"' EXIT
  (umask 077
    {
      printf '%s:%s:%s:%s:%s\n' "$(pass_field "$SOURCE_HOST")" "$SOURCE_PORT" "$(pass_field "$DATABASE_NAME")" "$(pass_field "$SOURCE_DB_USER")" "$(pass_field "$SOURCE_DB_PASSWORD")"
      printf '%s:%s:%s:%s:%s\n' "$(pass_field "$TARGET_HOST")" "$TARGET_PORT" "$(pass_field "$DATABASE_NAME")" "$(pass_field "$TARGET_DB_USER")" "$(pass_field "$TARGET_DB_PASSWORD")"
    } > "$PGPASSFILE"
  )
fi
```

This bounded template supports DNS/IPv4 inputs. For IPv6, different source/target database
names, database names interpreted by `psql -d` as connection strings, IAM database
authentication, or a required client-certificate setup, generate and
test the explicit connection variant before allowing execute. Do not guess by splitting
an endpoint string on `:`. Set per-connection CA verification when the environment supplies
it; do not weaken an existing TLS requirement to make the copy succeed.

Then emit ONE of the following tool-specific blocks based on `db_size`:

**If `db_size` is `"<10GB"`** — emit pg_dump block:

```bash
# Tool: pg_dump/pg_restore (database < 10GB)
if [ "$DRY_RUN" = true ]; then
  echo "[DRY RUN] Would export from Cloud SQL using pg_dump: $DATABASE_NAME"
  echo "[DRY RUN] Would import to RDS using pg_restore: $TARGET_HOST"
else
  echo "Exporting from Cloud SQL with pg_dump..."
  DUMP_FILE=$(mktemp "${TMPDIR:-/tmp}/gcp-migration.XXXXXX")
  chmod 600 "$DUMP_FILE"
  trap 'rm -f "${DUMP_FILE:-}"; if [ -n "${DB_AUTH_DIR:-}" ]; then rm -rf "$DB_AUTH_DIR"; fi' EXIT
  pg_dump --no-password \
    -h "$SOURCE_HOST" -p "${SOURCE_PORT:-5432}" -U "${SOURCE_DB_USER:-postgres}" -d "$DATABASE_NAME" \
    -Fc -f "$DUMP_FILE"
  echo "Importing to RDS with pg_restore..."
  pg_restore --no-password --exit-on-error \
    -h "$TARGET_HOST" -p "${TARGET_PORT:-5432}" -U "${TARGET_DB_USER:-postgres}" -d "$DATABASE_NAME" \
    -Fc "$DUMP_FILE"
  rm -f "$DUMP_FILE"
fi
```

**If `db_size` is `"10-100GB"` or `"100-500GB"`** — emit pgcopydb block:

```bash
# Tool: pgcopydb (database 10GB–500GB — parallel offline copy)
# Requires: pgcopydb installed; source/target writers frozen throughout copy and verification
# See: https://pgcopydb.readthedocs.io/
if [ "$DRY_RUN" = true ]; then
  echo "[DRY RUN] Would copy database using pgcopydb: $DATABASE_NAME"
  echo "[DRY RUN] Source: $SOURCE_HOST → Target: $TARGET_HOST"
else
  echo "Copying database with pgcopydb (parallel)..."
  pgcopydb copy db \
    --source "$SOURCE_CONNINFO" \
    --target "$TARGET_CONNINFO" \
    --table-jobs 4 \
    --index-jobs 4
fi
```

**If `cutover_strategy` is `zero-downtime`** (any engine, any `db_size`) — emit this notice
block right after the preamble (and after the `# Cloud SQL → RDS data migration` variable block
when that block is emitted), before the engine check, the connection setup and any tool block.
It prints to stderr only and never changes the exit code. The user asked for no downtime, and
this template performs an offline copy with writers frozen at most. No tested replication
workflow exists here, so do not emit DMS, logical replication or pgcopydb CDC commands, and do
not describe one as working. The message MUST keep the reason code `zero-downtime-requested`.
Emit only the prerequisite lines for the source engine (the PostgreSQL group or the MySQL
group). Emit the `Prerequisites` header, an engine group, the network-path line and the
`Offline copy` line only for a PostgreSQL or MySQL source, the two engines AWS DMS reads from
Cloud SQL. For Firestore, or any other source AWS DMS cannot read (Firestore is not Cloud SQL
and is not a DMS source), emit only the first `HOLD [zero-downtime-requested]` line: no
prerequisite lines, and no pointer to an online route that does not exist. The facts come from AWS DMS documentation; the Cloud SQL flag names must be confirmed in
current Google Cloud documentation, and the notice says so. Only when `cutover_strategy` is
`zero-downtime`, also add these two comment lines under the first line of the
`# Cloud SQL → RDS data migration` variable block (omit them otherwise, so the generic output
stays unchanged): `# cutover_strategy zero-downtime: prints the HOLD [zero-downtime-requested] notice; the offline copy below`
and `# (<=500GB PostgreSQL) needs ACCEPT_OFFLINE_DOWNTIME=yes on --execute (no replication workflow is generated)`.

```bash
# Zero-downtime requested: no tested replication workflow exists in this template.
echo "HOLD [zero-downtime-requested]: zero-downtime cutover was requested, but no tested replication workflow exists; online replication is not generated." >&2
# PostgreSQL or MySQL source only: omit the rest of this block for Firestore or any other source engine.
echo "Prerequisites for a future online migration (from AWS DMS documentation; confirm Cloud SQL flag names in current Google Cloud documentation):" >&2
# PostgreSQL source: emit these lines only for a PostgreSQL source.
echo "  - Logical decoding on: set the cloudsql.logical_decoding flag to on (this is how Cloud SQL enables wal_level=logical; wal_level is not set directly)" >&2
echo "  - max_replication_slots at least the number of concurrent DMS tasks, and max_wal_senders above 1 and enough for them" >&2
echo "  - Changing these flags restarts the Cloud SQL instance (a brief outage)" >&2
echo "  - A role with the REPLICATION attribute (with the pglogical plugin the role must also be cloudsqlsuperuser)" >&2
echo "  - Every table needs a primary key or replica identity, or DMS ignores UPDATE and DELETE for it; partition operations are not replicated" >&2
# MySQL source: emit these lines only for a MySQL source.
echo "  - Binary logging on (Cloud SQL enables it with automated backups plus point-in-time recovery), binlog_format ROW, binlog_row_image FULL" >&2
echo "  - Binary log retention of at least 1 day (binlog_expire_logs_seconds 86400 or more), long enough to cover the full load and catch-up" >&2
echo "  - binlog_checksum NONE only for DMS 3.4.7 or earlier" >&2
echo "  - A user with REPLICATION CLIENT, REPLICATION SLAVE and SELECT (the DMS MySQL source requirements)" >&2
echo "  - Also listed for DMS homogeneous data migrations; confirm which your task type needs: RELOAD, LOCK TABLES, SHOW VIEW, EVENT, TRIGGER (and BACKUP_ADMIN on MySQL 8.0+)" >&2
# Both PostgreSQL and MySQL (not Firestore or any other source):
echo "  - A network path from the AWS DMS replication instance to Cloud SQL (authorized network or private connectivity)" >&2
echo "Offline copy: where this plan generates one (PostgreSQL up to 500GB), --execute needs ACCEPT_OFFLINE_DOWNTIME=yes. Downtime grows with database size, and application writers stay frozen for the whole copy and verification window." >&2
```

For the supported PostgreSQL bands (`"<10GB"`, `"10-100GB"`, `"100-500GB"`) with
`cutover_strategy` `zero-downtime`, also emit this acknowledgement immediately after the
missing-input check and before the execution guard. In the same script, add `ACCEPT_OFFLINE_DOWNTIME`
to the missing-input list so the user sees every missing input in one message; the loop line then
reads `for v in SOURCE_HOST TARGET_HOST SOURCE_DB_PASSWORD TARGET_DB_PASSWORD DATABASE_NAME ACCEPT_OFFLINE_DOWNTIME; do`
(adjusted to that script's own variable list, with `ACCEPT_OFFLINE_DOWNTIME` appended). Dry-run is unaffected and exits 0.

```bash
# Offline-downtime acknowledgement: zero-downtime was requested, only an offline copy is generated.
if [ "$DRY_RUN" = false ] && [ "${ACCEPT_OFFLINE_DOWNTIME:-}" != yes ]; then
  echo "HOLD [zero-downtime-requested]: set ACCEPT_OFFLINE_DOWNTIME=yes to accept an offline copy with downtime; no online replication is generated." >&2
  exit 1
fi
```

**If `db_size` is `">500GB"` or `"unknown"`** — emit a hold, not an
unimplemented replication workflow. Emit only the argument-parser preamble and the HOLD
block for these bands; do not emit connection setup, measurement or a copy block.
A specialist may produce a separate reviewed DMS
full-load + CDC plan with source privileges, replication configuration, readiness checks,
lag measurement, cutover and rollback. This template does not provide those operations.
When `cutover_strategy` is `zero-downtime`, the notice block above is also emitted without its
first `HOLD [zero-downtime-requested]` line (the HOLD below carries the code once), and this
HOLD message begins `HOLD [zero-downtime-requested]:` instead of `HOLD:` (same text otherwise).

```bash
# Large/unknown database: migration requires a separately reviewed workflow.
echo "HOLD: size and migration-window requirements need a reviewed data migration plan." >&2
[ "$DRY_RUN" = true ] || exit 1
```

For an implemented PostgreSQL copy, append the mandatory verification gate below. The
verifier receives password-free libpq connection strings and the temporary `PGPASSFILE`.
You MUST NOT replace it with an echo, TODO, inventory listing, or row-count-only success.

```bash
# Data-integrity gate: required before either side's writers or cutover are enabled.
if [ "$DRY_RUN" = true ]; then
  echo "DRY RUN: copy is offline; a complete data verifier is required before execution."
else
  if ! "$DATA_VERIFIER" --source "$SOURCE_CONNINFO" --target "$TARGET_CONNINFO"; then
    echo "HOLD: data verification failed. Keep writers frozen and do not cut over." >&2
    exit 1
  fi
  echo "Offline copy and data verification passed. Cutover still requires the guide's release gates."
fi
```

**BigQuery — specialist-deferred (no automated AWS target)** — include only if `has_bigquery`:

Design marked every `google_bigquery_*` resource as **`Deferred — specialist engagement`** with
`no_automated_aws_target: true` (see `references/phases/design/design-infra.md` → BigQuery specialist gate).
Therefore **do not** generate BigQuery export, copy, or load steps, and **do not** name an AWS analytics or
warehouse target (no Athena, Redshift, Glue, EMR, Lake Formation, or a prescribed "data lake on S3").
Emit only the deferral comment block below, followed by the `echo` lines in
`references/shared/bq-assess-next-step.md` → Migration script lines:

```bash
# BigQuery — AWS target deliberately NOT selected
# This plugin does not choose an AWS analytics or warehouse target for BigQuery
# (no Athena/Redshift/Glue/EMR recommendation, and no prescribed data lake on S3).
# Engage your AWS account team and/or a data analytics migration partner before
# data warehouse, lake, SQL analytics, or BI cutover planning — query patterns,
# data volumes, ETL/ELT, and downstream consumers must be assessed by specialists.
# No BigQuery migration steps are generated here by design.
```

**Other database targets (including Firestore → DynamoDB)** — include when detected,
and do not apply the PostgreSQL template to an incompatible source or target. No generic
data adapter is implemented by this fragment; preserve a migration hold. When
`cutover_strategy` is `zero-downtime`, the notice block above (with the MySQL lines for a MySQL
source, and without its first `HOLD [zero-downtime-requested]` line; for a Firestore or other
non-DMS source, the HOLD line alone and no prerequisite lines) is also emitted and this message begins `HOLD [zero-downtime-requested]:` instead of `HOLD:`:

```bash
# Non-PostgreSQL data migration is not implemented by this template.
echo "HOLD: generate and verify a source/target-specific data migration adapter." >&2
[ "$DRY_RUN" = true ] || exit 1
```
