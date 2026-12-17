# Generate Phase: 02-migrate-data.sh template

> Loaded by generate-artifacts-scripts.md Step 2 only when `has_database` is true. Step 1's flags and the Script Rules in that file apply here.

**There is no tested replication workflow in this plugin.** The script therefore supports
exactly one mechanism: an **offline copy** of Azure Database for PostgreSQL or MySQL Flexible
Server with all writers frozen. Everything else is a named HOLD.

Select the branch from `preferences.json` `data.db_cutover.value` (never `.default`) and the
engine of the database being migrated:

| `data.db_cutover.value` | Engine | Emit |
| ----------------- | ------ | ---- |
| any value, `null` and absent included | any other engine (Azure SQL, Cosmos DB, Redis, ...) | HOLD `ENGINE_NOT_SUPPORTED` |
| `dump_restore` | PostgreSQL Flexible Server | Offline copy, PostgreSQL blocks |
| `dump_restore` | MySQL Flexible Server | Offline copy, MySQL blocks |
| `dms` | PostgreSQL or MySQL Flexible Server | HOLD `DMS_NOT_IMPLEMENTED` |
| `null`, absent, or any other value | PostgreSQL or MySQL Flexible Server | HOLD `CUTOVER_UNCONFIRMED` |

An unsupported engine is a HOLD whatever `data.db_cutover.value` says, `null` included,
because the runbook's choice does not describe a tested path for it. Clarify marks
`data.db_cutover` N/A when the estate holds no relational database, so a Cosmos DB-only or
Redis-only design has a `null` value that no Decision gate row can clear: it gets
`ENGINE_NOT_SUPPORTED`, never `CUTOVER_UNCONFIRMED`. The script handles one database per run:
the operator sets the host, database and credentials per run. Report every unsupported
database to the assembler as a `warnings[]` entry `{ "code": "ENGINE_NOT_SUPPORTED",
"subject": "<azure_id>", "detail": "<engine> is not handled by scripts/02-migrate-data.sh" }`,
including the database a HOLD names and including an estate whose only databases are
unsupported. When the estate also holds a supported database, emit the supported branch.
Do not write `generation-warnings.json`: only the assembler creates it. Never apply the
PostgreSQL or MySQL blocks to another engine.

When the estate holds both a PostgreSQL and a MySQL Flexible Server, emit the data script for
the engine that appears first in `services[]` order and report the other as a `warnings[]`
entry with `code` `ENGINE_NOT_SUPPORTED`, `subject` its `azure_id` and `detail` "second
engine; run the data script once per database".

## HOLD branches
Emit the preamble and exactly one of these blocks, and nothing that connects to a database.
Dry-run prints the HOLD and exits 0. `--execute` exits 1. In the unsupported-engine block,
replace the example value of `HOLD_ENGINE` with the real Azure resource type. The emitted
HOLD text must contain no angle-bracket placeholder.

```bash
# Data migration (Azure) — HOLD: dms
# data.db_cutover.value is dms. No tested AWS DMS replication workflow exists in this plugin.
HOLD_CODE="DMS_NOT_IMPLEMENTED"
HOLD_REASON="replication is run by the operator in AWS DMS following MIGRATION_GUIDE.md; this script does not start, monitor or verify it"
echo "HOLD[$HOLD_CODE]: $HOLD_REASON" >&2
[ "$DRY_RUN" = true ] || exit 1
```

```bash
# Data migration (Azure) — HOLD: unsupported engine
HOLD_ENGINE="Microsoft.Sql/servers" # Replace with the Azure resource type of the database.
HOLD_CODE="ENGINE_NOT_SUPPORTED"
HOLD_REASON="$HOLD_ENGINE has no tested migration path; a specialist must choose the method (see MIGRATION_GUIDE.md, Not covered by this runbook)"
echo "HOLD[$HOLD_CODE]: $HOLD_REASON" >&2
[ "$DRY_RUN" = true ] || exit 1
```

```bash
# Data migration (Azure) — HOLD: cutover unconfirmed
# data.db_cutover.value is null, absent or not one of dump_restore, dms.
HOLD_CODE="CUTOVER_UNCONFIRMED"
HOLD_REASON="data.db_cutover.value is not confirmed; return to the Decision gate"
echo "HOLD[$HOLD_CODE]: $HOLD_REASON" >&2
[ "$DRY_RUN" = true ] || exit 1
```

## Offline copy (`dump_restore`, PostgreSQL or MySQL)
Emit, in order: the preamble, **one** inputs block (PostgreSQL or MySQL), the shared guard,
the engine's credentials block, the engine's copy block, and the verification gate.

PostgreSQL inputs:

```bash
# Data migration (Azure) — offline copy inputs (PostgreSQL)
DB_ENGINE="postgresql"
SOURCE_HOST="${SOURCE_HOST:-}"   # Flexible Server host name, no port, for example name.postgres.database.azure.com
TARGET_HOST="${TARGET_HOST:-}"   # RDS/Aurora address output, not an endpoint containing :port
SOURCE_PORT="${SOURCE_PORT:-5432}"
TARGET_PORT="${TARGET_PORT:-5432}"
SOURCE_DB_USER="${SOURCE_DB_USER:-}"
TARGET_DB_USER="${TARGET_DB_USER:-}"
DATABASE_NAME="${DATABASE_NAME:-}"   # Exact name; must already exist on the target
```

MySQL inputs:

```bash
# Data migration (Azure) — offline copy inputs (MySQL)
DB_ENGINE="mysql"
SOURCE_HOST="${SOURCE_HOST:-}"   # Flexible Server host name, no port, for example name.mysql.database.azure.com
TARGET_HOST="${TARGET_HOST:-}"   # RDS/Aurora address output, not an endpoint containing :port
SOURCE_PORT="${SOURCE_PORT:-3306}"
TARGET_PORT="${TARGET_PORT:-3306}"
SOURCE_DB_USER="${SOURCE_DB_USER:-}"
TARGET_DB_USER="${TARGET_DB_USER:-}"
DATABASE_NAME="${DATABASE_NAME:-}"   # Exact name; must already exist on the target
```

The shared guard runs before any database connection. It stops on missing inputs (listing
all of them), on missing write-freeze acknowledgements and on a missing verifier. A script
cannot infer that all writers are stopped: `SOURCE_WRITES_FROZEN=yes` and
`TARGET_WRITES_FROZEN=yes` refer to the write-freeze mechanism and evidence in the guide.
`DATA_VERIFIER` is operator-supplied (see the verification gate).

```bash
# Offline-copy guard (shared)
DB_AUTH_DIR=""
DUMP_DIR=""
cleanup() {
  [ -z "$DUMP_DIR" ] || rm -rf "$DUMP_DIR"
  [ -z "$DB_AUTH_DIR" ] || rm -rf "$DB_AUTH_DIR"
}
trap cleanup EXIT
DATA_VERIFIER="${DATA_VERIFIER:-}"
# Dump files can be as large as the database: point DUMP_DIR_BASE at a directory with enough
# free space (the guide says to check it against the database size).
DUMP_DIR_BASE="${DUMP_DIR_BASE:-${TMPDIR:-/tmp}}"
if [ "$DRY_RUN" = false ]; then
  missing=()
  for v in SOURCE_HOST TARGET_HOST SOURCE_DB_USER TARGET_DB_USER DATABASE_NAME SOURCE_DB_PASSWORD TARGET_DB_PASSWORD DATA_VERIFIER; do
    [ -n "${!v:-}" ] || missing+=("$v")
  done
  if [ "${#missing[@]}" -gt 0 ]; then
    echo "Cannot execute — set these first (see MIGRATION_GUIDE.md): ${missing[*]}" >&2
    exit 1
  fi
  if [ "${SOURCE_WRITES_FROZEN:-}" != yes ] || [ "${TARGET_WRITES_FROZEN:-}" != yes ]; then
    echo "HOLD[WRITES_NOT_FROZEN]: freeze all source and target application writers; keep database reads." >&2
    exit 1
  fi
  if [ ! -f "$DATA_VERIFIER" ] || [ ! -x "$DATA_VERIFIER" ]; then
    echo "HOLD[VERIFIER_MISSING]: DATA_VERIFIER must name a reviewed executable data-integrity check." >&2
    exit 1
  fi
  if [ ! -d "$DUMP_DIR_BASE" ] || [ ! -w "$DUMP_DIR_BASE" ]; then
    echo "HOLD[BAD_INPUT]: DUMP_DIR_BASE must be a writable directory." >&2
    exit 1
  fi
  for name in SOURCE_HOST TARGET_HOST; do
    case "${!name}" in
      ""|*[!a-zA-Z0-9._-]*)
        echo "HOLD[BAD_INPUT]: $name must be a DNS name or IPv4 address without :port or a URI." >&2
        exit 1 ;;
    esac
  done
  for name in SOURCE_PORT TARGET_PORT; do
    value="${!name}"
    case "$value" in
      ""|*[!0-9]*) echo "HOLD[BAD_INPUT]: $name must be an integer TCP port." >&2; exit 1 ;;
    esac
    if [ "${#value}" -gt 5 ] || [ "$((10#$value))" -lt 1 ] || [ "$((10#$value))" -gt 65535 ]; then
      echo "HOLD[BAD_INPUT]: $name must be between 1 and 65535." >&2
      exit 1
    fi
    printf -v "$name" '%s' "$((10#$value))"
  done
  if [ "$SOURCE_HOST:$SOURCE_PORT" = "$TARGET_HOST:$TARGET_PORT" ]; then
    echo "HOLD[BAD_INPUT]: source and target must be different servers." >&2
    exit 1
  fi
  # Client tools can read a database name as a connection string or an option.
  case "$DATABASE_NAME" in
    -*|*=*|postgresql://*|postgres://*)
      echo "HOLD[BAD_INPUT]: this database name needs a reviewed explicit-connection variant." >&2
      exit 1 ;;
  esac
  # Credentials files are line-oriented. Reject newlines rather than corrupting them.
  for name in DATABASE_NAME SOURCE_DB_USER TARGET_DB_USER SOURCE_DB_PASSWORD TARGET_DB_PASSWORD; do
    case "${!name}" in
      *$'\n'*|*$'\r'*) echo "HOLD[BAD_INPUT]: multiline $name needs a separately reviewed authentication setup." >&2; exit 1 ;;
    esac
  done
  DB_AUTH_DIR=$(mktemp -d "${TMPDIR:-/tmp}/azure-migration-auth.XXXXXX")
  chmod 700 "$DB_AUTH_DIR"
fi
```

PostgreSQL credentials (a libpq password file; passwords never reach arguments or logs):

```bash
# Offline copy credentials (PostgreSQL)
if [ "$DRY_RUN" = false ]; then
  export PGSSLMODE="${PGSSLMODE:-require}"
  case "$PGSSLMODE" in
    require|verify-ca|verify-full) ;;
    *) echo "HOLD[BAD_INPUT]: PGSSLMODE must require TLS (require, verify-ca or verify-full)." >&2; exit 1 ;;
  esac
  unset PGPASSWORD # A caller's global password must not override the password file.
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
  export PGPASSFILE="$DB_AUTH_DIR/pgpass"
  (umask 077
    {
      printf '%s:%s:%s:%s:%s\n' "$(pass_field "$SOURCE_HOST")" "$SOURCE_PORT" "$(pass_field "$DATABASE_NAME")" "$(pass_field "$SOURCE_DB_USER")" "$(pass_field "$SOURCE_DB_PASSWORD")"
      printf '%s:%s:%s:%s:%s\n' "$(pass_field "$TARGET_HOST")" "$TARGET_PORT" "$(pass_field "$DATABASE_NAME")" "$(pass_field "$TARGET_DB_USER")" "$(pass_field "$TARGET_DB_PASSWORD")"
    } > "$PGPASSFILE"
  )
fi
```

MySQL credentials (a client option file per side; values double-quoted and escaped):

```bash
# Offline copy credentials (MySQL)
if [ "$DRY_RUN" = false ]; then
  cnf_value() {
    local value="$1" char i
    printf '"'
    for ((i = 0; i < ${#value}; i = i + 1)); do
      char="${value:i:1}"
      case "$char" in
        "\\"|'"') printf '\\%s' "$char" ;;
        *) printf '%s' "$char" ;;
      esac
    done
    printf '"'
  }
  write_cnf() { # file host port user password
    (umask 077
      {
        printf '[client]\n'
        printf 'host=%s\n' "$(cnf_value "$2")"
        printf 'port=%s\n' "$3"
        printf 'user=%s\n' "$(cnf_value "$4")"
        printf 'password=%s\n' "$(cnf_value "$5")"
        printf 'ssl-mode=REQUIRED\n'
      } > "$1"
    )
  }
  SOURCE_CNF="$DB_AUTH_DIR/source.cnf"
  TARGET_CNF="$DB_AUTH_DIR/target.cnf"
  write_cnf "$SOURCE_CNF" "$SOURCE_HOST" "$SOURCE_PORT" "$SOURCE_DB_USER" "$SOURCE_DB_PASSWORD"
  write_cnf "$TARGET_CNF" "$TARGET_HOST" "$TARGET_PORT" "$TARGET_DB_USER" "$TARGET_DB_PASSWORD"
  export MYSQL_SOURCE_DEFAULTS_FILE="$SOURCE_CNF" MYSQL_TARGET_DEFAULTS_FILE="$TARGET_CNF"
fi
```

PostgreSQL copy:

```bash
# Offline copy (PostgreSQL): pg_dump, then pg_restore
if [ "$DRY_RUN" = true ]; then
  log "[DRY RUN] Would dump $DATABASE_NAME from the Azure server with pg_dump and restore it into the AWS target with pg_restore."
else
  DUMP_DIR=$(mktemp -d "$DUMP_DIR_BASE/azure-migration-dump.XXXXXX")
  chmod 700 "$DUMP_DIR"
  DUMP_FILE="$DUMP_DIR/database.dump"
  log "Dumping $DATABASE_NAME from $SOURCE_HOST"
  pg_dump --no-password -h "$SOURCE_HOST" -p "$SOURCE_PORT" -U "$SOURCE_DB_USER" -d "$DATABASE_NAME" --no-owner --no-acl -Fc -f "$DUMP_FILE"
  log "Restoring $DATABASE_NAME into $TARGET_HOST"
  pg_restore --no-password --exit-on-error --no-owner --no-acl -h "$TARGET_HOST" -p "$TARGET_PORT" -U "$TARGET_DB_USER" -d "$DATABASE_NAME" -Fc "$DUMP_FILE"
fi
```

MySQL copy:

```bash
# Offline copy (MySQL): mysqldump, then mysql
if [ "$DRY_RUN" = true ]; then
  log "[DRY RUN] Would dump $DATABASE_NAME from the Azure server with mysqldump and load it into the AWS target with mysql."
else
  DUMP_DIR=$(mktemp -d "$DUMP_DIR_BASE/azure-migration-dump.XXXXXX")
  chmod 700 "$DUMP_DIR"
  DUMP_FILE="$DUMP_DIR/database.sql"
  log "Dumping $DATABASE_NAME from $SOURCE_HOST"
  mysqldump --defaults-extra-file="$SOURCE_CNF" --single-transaction --routines --triggers --events "$DATABASE_NAME" > "$DUMP_FILE"
  log "Loading $DATABASE_NAME into $TARGET_HOST"
  mysql --defaults-extra-file="$TARGET_CNF" "$DATABASE_NAME" < "$DUMP_FILE"
fi
```

**Verification gate.** Emit after the copy. `DATA_VERIFIER` must compare source and target
table inventories, exact row counts, deterministic content checksums and the required
sequence or application invariants, and must return nonzero on a mismatch, missing coverage
or query failure. It receives `--engine`, `--source-host`, `--source-port`,
`--source-user`, `--target-host`, `--target-port`, `--target-user` and `--database`, and
finds credentials through `PGPASSFILE` (PostgreSQL) or `MYSQL_SOURCE_DEFAULTS_FILE` and
`MYSQL_TARGET_DEFAULTS_FILE` (MySQL). Never replace it with an echo, a TODO, an inventory
listing or a row-count-only check. Do not emit a verifier unless the schema permits a
complete one; otherwise label data migration **unfinished / HOLD: awaiting a reviewed
verifier** in the guide, README and report.

```bash
# Data-integrity gate: required before either side's writers or cutover are enabled.
if [ "$DRY_RUN" = true ]; then
  echo "DRY RUN: the copy is offline; a reviewed data verifier is required before execution."
else
  if ! "$DATA_VERIFIER" --engine "$DB_ENGINE" \
      --source-host "$SOURCE_HOST" --source-port "$SOURCE_PORT" --source-user "$SOURCE_DB_USER" \
      --target-host "$TARGET_HOST" --target-port "$TARGET_PORT" --target-user "$TARGET_DB_USER" \
      --database "$DATABASE_NAME"; then
    echo "HOLD[VERIFICATION_FAILED]: keep writers frozen and do not cut over." >&2
    exit 1
  fi
  log "Offline copy and data verification passed. Cutover still needs the guide's release gates."
fi
```

The copy dumps one database. It does not dump roles or grants (`--no-owner --no-acl`). The
PostgreSQL dump does include `CREATE EXTENSION` for each of the database's non-system
extensions (`pg_dump` without `-e` dumps them), and `pg_restore --exit-on-error` stops at one
the target engine version cannot create. The operator creates the roles the application needs
and confirms before the window that every extension in use is available on the target engine
version, removing or replacing one that is not (the guide says so).

A single full copy is not change data capture and not a delta sync. Never emit a
`--final-sync`-style flag, a lag gate or a claim that a second copy applies only changes.
Do not use `az postgres flexible-server stop` or `az mysql flexible-server stop` as a write
freeze: it stops reads too and prevents the copy from connecting.
