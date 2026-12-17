---
_fragment: artifacts-scripts
_of_phase: generate
_contributes:
  - scripts/01-validate-prerequisites.sh
  - { file: scripts/02-migrate-data.sh, _when: "has_database" }
  - { file: scripts/03-migrate-containers.sh, _when: "has_containers" }
  - { file: scripts/04-migrate-secrets.sh, _when: "has_secrets" }
  - scripts/05-validate-migration.sh
---
# Generate — Migration Scripts
> **Fragment unit.** See `generate.md` for how it is composed into the phase.

Transform `aws-design.json` and `preferences.json` into numbered migration scripts for
prerequisites, data, container images, secrets and validation. **Generate writes these files
and nothing more: no script runs during Generate**, and none of them is run for the user. The
operator reads `MIGRATION_GUIDE.md`, previews each script in its default dry-run mode, and
decides when to pass `--execute`.

This fragment mirrors gcp-to-aws's `generate-artifacts-scripts.md` safety rails. Azure
sources differ (Azure Database for PostgreSQL/MySQL Flexible Server, Azure Container
Registry, Key Vault), so the blocks below are Azure-specific and are exercised by
`tests/test_azure_script_templates.py` with stubbed tools.

**Execute the steps in order.**

## Inputs
Read from `$MIGRATION_DIR/`: `aws-design.json` (`services[]` with `azure_type`,
`aws_service`) and `preferences.json`. If either is missing, **STOP** and report "Missing
required artifact: [filename]".

Read the confirmed cutover choice from `data.db_cutover.value` and the target region from
`design_constraints.target_region.value`. Never read `data.db_cutover.default`: that field
holds `dump_restore` even when the user chose `dms`. A `null` or absent `value` means the
choice is unconfirmed (`CUTOVER_UNCONFIRMED`).

## Step 1: Detect resource categories
Scan `aws-design.json` `services[]` (skip `deferred[]` entries, which carry no AWS target).
Source-side flags come from `azure_type`:

- **has_database**: any of `Microsoft.DBforPostgreSQL/flexibleServers`,
  `Microsoft.DBforMySQL/flexibleServers`, the retired Single Server types
  (`Microsoft.DBforPostgreSQL/servers`, `Microsoft.DBforMySQL/servers`), `Microsoft.Sql/*`,
  `Microsoft.DocumentDB/*`, `Microsoft.Cache/Redis`, or any other database type.
- **has_containers**: `Microsoft.ContainerRegistry/registries`.
- **has_secrets**: `Microsoft.KeyVault/vaults`.

Inventory-section flags for `05` come from `aws_service`: **ECS** ("Fargate" or "ECS"),
**EKS**, **Elastic Beanstalk**, **Lambda** (also "AWS Lambda durable functions"), **RDS** ("RDS" or "Aurora"), **ECR**
(has_containers), **S3** (equals "S3"), **Secrets Manager**. A false flag omits its section.

Report: "Resource categories detected: [list active flags]".

## Output structure

```text
$MIGRATION_DIR/scripts/
├── 01-validate-prerequisites.sh   # Always
├── 02-migrate-data.sh             # Only if has_database
├── 03-migrate-containers.sh       # Only if has_containers
├── 04-migrate-secrets.sh          # Only if has_secrets
└── 05-validate-migration.sh       # Always (adapts checks)
```

## Step 2: Script rules

- Every script that changes anything defaults to **dry-run**. Only `--execute` may change
  anything. Dry-run makes no cloud call, reads no secret value, and creates no file or
  directory. `05-validate-migration.sh` only reads: it takes no argument, never writes, and
  exits **2** on any argument.
- For every other script, an unknown argument (an empty string included), or more than one
  argument, exits **2** before any work.
- Every script uses `set -euo pipefail`. Every script that handles a password or a secret
  (02, 03, 04) turns tracing off right after it with `set +x`, so a caller's
  `SHELLOPTS=xtrace` cannot print a password.
- Scripts 03 and 04 read space-separated lists (`IMAGE_LIST`, `SECRET_NAMES`) and turn
  globbing off with `set -f`, so a `*` in a list is never expanded to file names. Counters use `count=$((count + 1))`, never
  `((count++))`.
- Every `--execute` run logs its actions under `$MIGRATION_DIR/logs/`. Dry-run prints only.
- Resolve paths from the script's own directory; never rely on the caller's working
  directory.
- **List ALL missing inputs at `--execute`.** Each script checks every env var it needs in
  one pass at the top of the execute path and exits 1 listing all missing names at once,
  before any cloud call. Dry-run runs without them.
- Never print a secret. Preserve supplied env vars with `${NAME:-}`. Passwords never go on a
  command line, in a URI, or into a log. Database passwords reach the client tools only
  through a restricted credentials file (`mktemp`, directory `chmod 700`, file `chmod 600`,
  removed on exit).
- A copy is verified before cutover. An inventory listing is not a data-integrity check, and
  a failed or unavailable required check returns nonzero.
- Every script ends the execute path with a verification step that reports failure through
  its exit code.

Use this preamble at the top of each script (set the log name and usage line per script):

```bash
#!/usr/bin/env bash
set -euo pipefail
set +x # A caller's SHELLOPTS=xtrace must not print passwords or secrets.
# Script preamble (shared rules)
# Usage: ./NN-name.sh [--execute]
DRY_RUN=true
[ "$#" -le 1 ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
if [ "$#" -eq 1 ]; then # An empty string is an argument too: only --execute is accepted.
  [ "$1" = "--execute" ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
  DRY_RUN=false
fi
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MIGRATION_DIR=$(dirname "$SCRIPT_DIR")
LOG_FILE="$MIGRATION_DIR/logs/NN-name.log"
log() {
  printf '%s\n' "$*"
  if [ "$DRY_RUN" = false ]; then
    printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$*" >> "$LOG_FILE"
  fi
}
if [ "$DRY_RUN" = false ]; then
  mkdir -p "$MIGRATION_DIR/logs"
fi
echo "Mode: $([ "$DRY_RUN" = true ] && echo 'DRY RUN' || echo 'EXECUTE')"
```

The blocks below show the preamble once; each emitted script starts with it.

### 01-validate-prerequisites.sh (always)
With no argument, check only local tool availability and print the planned read-only cloud
checks. `--execute` authorizes those checks. This script freezes nothing and does not prove
every permission.

```bash
#!/usr/bin/env bash
set -euo pipefail
# Prerequisite checks: no cloud calls in the default preview.
DRY_RUN=true
[ "$#" -le 1 ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
if [ "$#" -eq 1 ]; then # An empty string is an argument too: only --execute is accepted.
  [ "$1" = "--execute" ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
  DRY_RUN=false
fi
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MIGRATION_DIR=$(dirname "$SCRIPT_DIR")
LOG_FILE="$MIGRATION_DIR/logs/01-validate-prerequisites.log"
if [ "$DRY_RUN" = false ]; then
  mkdir -p "$MIGRATION_DIR/logs"
fi
passed=0
failed=0
check() {
  if "$@" >/dev/null 2>&1; then
    passed=$((passed + 1))
  else
    failed=$((failed + 1))
    echo "FAILED prerequisite: $*" >&2
  fi
  return 0
}
# Keep the tool list to the tools the emitted scripts actually call.
for tool in aws terraform; do
  check command -v "$tool"
done
# Per-engine and per-script tools: emit only the lines for scripts that were generated.
# 02 PostgreSQL:  check command -v pg_dump;   check command -v pg_restore
# 02 MySQL:       check command -v mysqldump; check command -v mysql
# 03 containers:  check command -v docker
# 03 or 04:       check command -v az
if [ "$DRY_RUN" = false ]; then
  check aws sts get-caller-identity
  # 03 or 04:     check az account show
  # Add only read-only, target-specific access checks here.
else
  echo "DRY RUN: AWS identity, Azure sign-in and connectivity checks are not run."
fi
printf "Prerequisites: %s passed, %s failed\n" "$passed" "$failed"
if [ "$DRY_RUN" = false ]; then
  printf '%s prerequisites: %s passed, %s failed\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$passed" "$failed" >> "$LOG_FILE"
fi
[ "$failed" -eq 0 ] || exit 1
```

Uncomment only the per-engine lines for scripts that were generated, and delete the rest.
Uncomment the two `az` lines only when script 03 or 04 was generated. Do not add a tool that
no emitted script calls.

### 02-migrate-data.sh — IF has_database

**Skip this script entirely if `has_database` is false.**

IF `has_database` is true: load `generate-artifacts-scripts-data.md` and generate this script from it.

### 03-migrate-containers.sh — IF has_containers

**Skip this script entirely if `has_containers` is false.**

IF `has_containers` is true: load `generate-artifacts-scripts-containers.md` and generate this script from it.

### 04-migrate-secrets.sh — IF has_secrets

**Skip this script entirely if `has_secrets` is false.**

IF `has_secrets` is true: load `generate-artifacts-scripts-secrets.md` and generate this script from it.

### 05-validate-migration.sh (always)
Inventory checks only. Include only the sections whose Step 1 flag is true; omit the rest
(do not comment them out). Set the `AWS_REGION` default from `design_constraints.target_region.value`
and pass `--region "$AWS_REGION"` to every regional command, because the caller's default
region may differ. Names that Terraform computes (ECS cluster, EKS cluster, S3 bucket) are
required inputs read from `terraform output`; never guess them from the project name. When the
name is known from `aws_config` at generation time, set it as the variable's default.

```bash
#!/usr/bin/env bash
set -euo pipefail
# Post-migration validation
# Usage: ./05-validate-migration.sh   (reads only; takes no argument)
[ "$#" -eq 0 ] || { echo "Usage: $0" >&2; exit 2; }
SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MIGRATION_DIR=$(dirname "$SCRIPT_DIR")
AWS_REGION="${AWS_REGION:-us-east-1}" # Replace the default with design_constraints.target_region.value.
failures=0
check() {
  if "$@"; then
    return 0
  else
    echo "FAILED: $1 $2" >&2
    failures=$((failures + 1))
  fi
}
echo "=== Migration Inventory Checks ==="
echo "--- Terraform Resources ---"
check terraform -chdir="$MIGRATION_DIR/terraform" state list

# --- Include ONLY if ECS present ---
ECS_CLUSTER_NAME="${ECS_CLUSTER_NAME:-}"
echo "--- ECS Services ---"
if [ -n "$ECS_CLUSTER_NAME" ]; then
  check aws ecs list-services --region "$AWS_REGION" --cluster "$ECS_CLUSTER_NAME" --query 'serviceArns' --output table
else
  echo "FAILED: set ECS_CLUSTER_NAME to the generated cluster name." >&2
  failures=$((failures + 1))
fi

# --- Include ONLY if EKS present ---
EKS_CLUSTER_NAME="${EKS_CLUSTER_NAME:-}"
echo "--- EKS Cluster ---"
if [ -n "$EKS_CLUSTER_NAME" ]; then
  check aws eks describe-cluster --region "$AWS_REGION" --name "$EKS_CLUSTER_NAME" --query 'cluster.{Name:name,Status:status}' --output table
else
  echo "FAILED: set EKS_CLUSTER_NAME to the generated cluster name." >&2
  failures=$((failures + 1))
fi

# --- Include ONLY if Elastic Beanstalk present ---
echo "--- Elastic Beanstalk Environments ---"
check aws elasticbeanstalk describe-environments --region "$AWS_REGION" --query 'Environments[].{Env:EnvironmentName,Status:Status,Health:Health}' --output table

# --- Include ONLY if Lambda present ---
echo "--- Lambda Functions ---"
check aws lambda list-functions --region "$AWS_REGION" --query 'Functions[].{Name:FunctionName,State:State}' --output table

# --- Include ONLY if RDS present ---
echo "--- RDS Instances ---"
check aws rds describe-db-instances --region "$AWS_REGION" --query 'DBInstances[].{ID:DBInstanceIdentifier,Status:DBInstanceStatus,Endpoint:Endpoint.Address}' --output table

# --- Include ONLY if ECR present ---
echo "--- ECR Repositories ---"
check aws ecr describe-repositories --region "$AWS_REGION" --query 'repositories[].repositoryName' --output table

# --- Include ONLY if S3 present ---
echo "--- S3 Buckets ---"
if [ -n "${S3_BUCKET:-}" ]; then
  check aws s3api head-bucket --region "$AWS_REGION" --bucket "$S3_BUCKET"
else
  echo "FAILED: set S3_BUCKET to the generated bucket name." >&2
  failures=$((failures + 1))
fi

# --- Include ONLY if Secrets Manager present ---
echo "--- Secrets Manager ---"
check aws secretsmanager list-secrets --region "$AWS_REGION" --query 'SecretList[].Name' --output table

if [ "$failures" -gt 0 ]; then
  echo "Inventory checks failed: $failures. Do not proceed to cutover." >&2
  exit 1
fi
echo "Inventory commands succeeded. This does not establish application health or data integrity."
echo "Before cutover, run application-level health checks and compare source/target data."
```

## Step 3: Self-check

1. Every script uses `set -euo pipefail`. Every script except 05 defaults to dry-run and
   exits 2 on an unknown argument; 05 exits 2 on any argument. Every script that takes
   inputs lists all missing inputs at `--execute`.
2. No script prints a secret or a connection URI with a password, and dry-run reads no
   secret value.
3. The data script emits one offline-copy path for PostgreSQL or MySQL, or a named HOLD
   (`DMS_NOT_IMPLEMENTED`, `ENGINE_NOT_SUPPORTED`, `CUTOVER_UNCONFIRMED`). It never claims
   replication, a lag gate or a delta sync.
4. No script was run. Generate writes the files and stops.

## Phase completion
Report the files generated, using only categories detected in Step 1:

```text
Resource categories detected: [list]
Generated migration scripts:
- scripts/01-validate-prerequisites.sh
- scripts/02-migrate-data.sh            # only if has_database (state the branch or HOLD code)
- scripts/03-migrate-containers.sh      # only if has_containers
- scripts/04-migrate-secrets.sh         # only if has_secrets
- scripts/05-validate-migration.sh
```

Do not update `.phase-status.json`; `generate.md` owns phase completion.

## Status — implemented (build step: Generate)
Implemented, mirroring gcp-to-aws's `generate-artifacts-scripts.md`. The data script has an
offline copy for PostgreSQL and MySQL Flexible Server and named HOLDs for `dms`, unsupported
engines and an unconfirmed cutover. **No replication workflow is implemented or tested.**
