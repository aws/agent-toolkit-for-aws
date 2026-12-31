---
_fragment: artifacts-scripts
_of_phase: generate
_contributes:
  - scripts/01-validate-prerequisites.sh
  - { file: scripts/02-migrate-data.sh, _when: "has_data_migration" }
  - { file: scripts/03-migrate-containers.sh, _when: "has_containers" }
  - { file: scripts/04-migrate-secrets.sh, _when: "has_secrets" }
  - scripts/05-validate-migration.sh
---
# Generate Phase: Migration Script Generation

> Loaded by generate.md after generate-artifacts-infra.md completes (terraform files generated).

**Execute ALL steps in order. Do not skip or optimize.**

## Overview

Transform the migration plan (`generation-infra.json`) into numbered migration scripts for data, container, secrets, and validation tasks.

**Outputs:**

- `scripts/` directory — Numbered migration scripts for data and service migration

## Prerequisites

Read the following artifacts from `$MIGRATION_DIR/`:

- `aws-design.json` (REQUIRED) — AWS architecture design with cluster-level resource mappings
- `generation-infra.json` (REQUIRED) — Migration plan with timeline and service assignments
- `preferences.json` (REQUIRED) — User preferences including target region, sizing, compliance

If any REQUIRED file is missing: **STOP**. Output: "Missing required artifact: [filename]. Complete the prior phase that produces it."

## Step 1: Detect Resource Categories

Scan `aws-design.json` clusters[].resources[] to determine which resource categories exist.
Set boolean flags for downstream script generation:

- **has_databases**: true if ANY resource has `aws_service` containing "RDS", "Aurora", "DynamoDB",
  "ElastiCache", "Redshift" OR `gcp_type` starting with `google_sql_`, `google_firestore_`,
  `google_bigtable_`, `google_redis_` (NOT `google_bigquery_` — BigQuery is specialist-deferred
  and carries no automated data-migration steps; see `has_bigquery`)
- **has_bigquery**: true if ANY resource has `gcp_type` starting with `google_bigquery_`
  OR `aws_service` = "Deferred — specialist engagement"
- **has_storage**: true if ANY resource has `aws_service` = "S3" OR `gcp_type` = `google_storage_bucket`
- **has_containers**: true if ANY resource has `aws_service` containing "Fargate", "ECS", "EKS", or "Elastic Beanstalk"
  OR `gcp_type` starting with `google_cloud_run_`, `google_container_cluster`
- **has_secrets**: true if ANY resource has `aws_service` containing "Secrets Manager"
  OR `gcp_type` starting with `google_secret_manager_`
- **has_data_migration**: has_databases OR has_storage OR has_bigquery (used for script 02)

Report detected categories to user: "Resource categories detected: [list active flags]"

## Output Structure

Scripts 02-04 are generated **only** when the corresponding resource categories are detected:

```
$MIGRATION_DIR/
├── scripts/
│   ├── 01-validate-prerequisites.sh          # Always
│   ├── 02-migrate-data.sh                    # Only if has_data_migration
│   ├── 03-migrate-containers.sh              # Only if has_containers
│   ├── 04-migrate-secrets.sh                 # Only if has_secrets
│   └── 05-validate-migration.sh              # Always (adapts checks)
```

## Step 2: Generate Migration Scripts

### Script Rules

- Every script defaults to **dry-run mode** — requires `--execute` flag to make changes
- Every script includes a verification step after execution. An inventory listing is not a data-integrity check; a failed or unavailable required check MUST return nonzero and keep cutover on hold.
- Scripts are numbered for execution order
- Scripts use `set -euo pipefail` for safety. Counter updates MUST use `count=$((count + 1))` or an explicit successful return. `((count++))` returns failure when the old count is zero and can abort the first prerequisite check.
- Scripts log all actions to `$MIGRATION_DIR/logs/`
- Preserve supplied environment variables with `${NAME:-}` instead of assigning empty strings over them. Do not print passwords or full database connection URIs.
- Resolve paths from the script's directory. Do not change the caller's working directory and then reuse a relative migration path.
- An ordinary `pg_dump`/`pg_restore` or `pgcopydb copy db` invocation is a single full copy, not CDC or a final delta sync. You MUST generate an offline-copy plan with source and target application writes frozen for the entire copy and verification window, or mark online migration/cutover **HOLD — replication workflow not implemented**. You MUST NOT emit `--final-sync`, invent a replication-lag gate, or promise a second full copy will apply only changes.
- A source write freeze must stop application writes while keeping database reads available. Do not use Cloud SQL `--activation-policy=NEVER` for a write freeze: it stops the instance and prevents the subsequent copy from connecting.
- **Fail fast on unset fill-ins at `--execute`:** every script that reads user-supplied env vars (`SOURCE_HOST`, `TARGET_DB_PASSWORD`, `ALB_DNS`, …) checks them at the top of the execute path and exits listing ALL missing ones at once — never fails midway on the first empty var after work has started. Dry-run mode runs without them (printing which are unset). Pattern (adjust the `for v in …` list to match **this** script's required env vars — it is a template, not a universal constant):

  ```bash
  if [ "$DRY_RUN" = false ]; then
    missing=()
    # Adjust the list below to match this script's required env vars
    for v in SOURCE_HOST TARGET_HOST SOURCE_DB_PASSWORD TARGET_DB_PASSWORD DATABASE_NAME; do
      [ -z "${!v:-}" ] && missing+=("$v")
    done
    if [ ${#missing[@]} -gt 0 ]; then
      echo "Cannot execute — set these first (see MIGRATION_GUIDE.md fill-in checklist): ${missing[*]}"
      exit 1
    fi
  fi
  ```

### 01-validate-prerequisites.sh

You MUST emit the following safe counter/argument structure and specialize the checks to the actual targets. With no argument, check only local tool availability and print the planned read-only cloud checks. `--execute` authorizes those checks; this prerequisite script does not freeze writes, modify infrastructure, or prove every IAM permission.

```bash
#!/usr/bin/env bash
set -euo pipefail
# Prerequisite checks: no cloud calls in the default preview.
DRY_RUN=true
[ "$#" -le 1 ] || { echo "Usage: $0 [--execute]" >&2; exit 2; }
case "${1:-}" in
  "") ;;
  --execute) DRY_RUN=false ;;
  *) echo "Usage: $0 [--execute]" >&2; exit 2 ;;
esac
passed=0
failed=0
check() {
  if "$@"; then
    passed=$((passed + 1))
  else
    failed=$((failed + 1))
    echo "FAILED prerequisite: $1" >&2
  fi
  return 0
}
for tool in aws gcloud terraform jq; do
  check command -v "$tool"
done
if [ "$DRY_RUN" = false ]; then
  check aws sts get-caller-identity
  # Add only read-only target-specific access/connectivity checks here.
else
  echo "DRY RUN: cloud identity, target access and connectivity checks are not run."
fi
printf "Prerequisites: %s passed, %s failed\n" "$passed" "$failed"
[ "$failed" -eq 0 ] || exit 1
```

Verify all prerequisites before migration:

- AWS CLI configured and authenticated
- Required IAM permissions: check the precise read operations used by this plan and list any mutation permissions that remain unverified
- Target VPC and subnets exist (Terraform applied)
- GCP connectivity established (for data transfer)
- Required tools installed (aws, gcloud, terraform, jq)

### 02-migrate-data.sh — IF has_data_migration

**Skip this script entirely if `has_data_migration` is false.**

IF `has_data_migration` is true: load `generate-artifacts-scripts-data.md` and generate this script from it.

### 03-migrate-containers.sh — IF has_containers

**Skip this script entirely if `has_containers` is false.**

IF `has_containers` is true: load `generate-artifacts-scripts-containers.md` and generate this script from it.

### 04-migrate-secrets.sh — IF has_secrets

**Skip this script entirely if `has_secrets` is false.**

IF `has_secrets` is true: load `generate-artifacts-scripts-secrets.md` and generate this script from it.

### 05-validate-migration.sh

Post-migration validation script. **Always generated**, but adapt checks based on which resource
categories were detected in Step 1. Only include validation sections for resources that exist.
Keep ECS/Fargate and EKS checks separate. For each EKS cluster, populate its
`EKS_CLUSTER_NAME` default from the matching design entry when the name is known.
If Terraform computes the name, require that name as an input from the generated
output; do not assume that the project name is the EKS cluster name.
You MUST set the generated `AWS_REGION` default from
`preferences.json` → `design_constraints.target_region.value` and pass it
explicitly to each regional AWS inventory command. The caller's default region
may differ from the migration's target region.

```bash
#!/usr/bin/env bash
set -euo pipefail

# Post-migration validation
# Usage: ./05-validate-migration.sh

SCRIPT_DIR=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
MIGRATION_DIR=$(dirname "$SCRIPT_DIR")
AWS_REGION="${AWS_REGION:-us-east-1}" # Replace the default with the selected target region.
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

# Check Terraform state (always included)
echo "--- Terraform Resources ---"
check terraform -chdir="$MIGRATION_DIR/terraform" state list

# --- Include ONLY if Fargate/ECS present ---
# Check ECS services
echo "--- ECS Services ---"
check aws ecs list-services --region "$AWS_REGION" --cluster "${PROJECT_NAME:-gcp-migration}" --query 'serviceArns' --output table

# --- Include ONLY if EKS present ---
# Set the default to this cluster's aws_config.cluster_name when known.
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

# --- Include ONLY if has_databases ---
# Check RDS instances
echo "--- RDS Instances ---"
check aws rds describe-db-instances --region "$AWS_REGION" --query 'DBInstances[].{ID:DBInstanceIdentifier,Status:DBInstanceStatus,Endpoint:Endpoint.Address}' --output table

# --- Include ONLY if has_storage ---
# Check S3 buckets
echo "--- S3 Buckets ---"
if [ -n "${S3_BUCKET:-}" ]; then
  check aws s3api head-bucket --region "$AWS_REGION" --bucket "$S3_BUCKET"
else
  echo "FAILED: set S3_BUCKET to the generated bucket name." >&2
  failures=$((failures + 1))
fi

# --- Include ONLY if has_secrets ---
# Check secrets
echo "--- Secrets Manager ---"
check aws secretsmanager list-secrets --region "$AWS_REGION" --query 'SecretList[].Name' --output table

if [ "$failures" -gt 0 ]; then
  echo "Inventory checks failed: $failures. Do not proceed to cutover." >&2
  exit 1
fi
echo "Inventory commands succeeded. This does not establish application health or data integrity."
echo "Before cutover, run application-level health checks and compare source/target data."
```

## Step 3: Self-Check

After generating all scripts, verify the following quality rules:

### Script Quality Rules

1. All scripts use `set -euo pipefail`
2. All scripts default to dry-run mode
3. All scripts include verification steps
4. All scripts are numbered for execution order
5. All TODO markers are clearly marked with context
6. PostgreSQL scripts reject unsupported extra arguments (including `--final-sync`), require documented writer freezes and a complete data verifier, and fail closed on missing evidence. `05` inventory output alone never authorizes database cutover.
7. No script prescribes an AWS analytics or warehouse target for BigQuery (no Athena, Redshift, Glue,
   EMR, Lake Formation, or "data lake on S3", and no `bq extract` / export steps) — BigQuery resources
   carry only the specialist-engagement deferral notice, consistent with `no_automated_aws_target: true`

## Phase Completion

Report the list of generated script files to the parent orchestrator. **Do NOT update `.phase-status.json`** — the parent `generate.md` handles phase completion.

Only list scripts that were actually generated (based on Step 1 resource detection flags):

```
Resource categories detected: [list active flags from Step 1]

Generated migration scripts:
- scripts/01-validate-prerequisites.sh
- scripts/02-migrate-data.sh                    # only if has_data_migration
- scripts/03-migrate-containers.sh              # only if has_containers
- scripts/04-migrate-secrets.sh                 # only if has_secrets
- scripts/05-validate-migration.sh

Total: [N] migration scripts
TODO markers: [N] items requiring manual configuration
Skipped scripts: [list any scripts not generated, with reason]
```
