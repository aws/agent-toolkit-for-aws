> Part 2 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

## Target Environment Setup

### Cluster Provisioning Decisions

Before provisioning, decide:

| Decision | Options | Guidance |
| -------- | ------- | -------- |
| Engine | Aurora PostgreSQL vs RDS PostgreSQL | Aurora for HA, read replicas, cloning; RDS for simpler workloads |
| Capacity model | Provisioned vs Serverless v2 | Serverless v2 for variable workloads; provisioned for steady-state |
| Instance type | Graviton (db.r7g) vs Intel (db.r6i) | Graviton recommended (up to 20% price-performance improvement) |
| Engine version | Newest available minor of the source major version, unless the user pinned one | Read the source major with `SELECT version();`, then pick the minor with `aws rds describe-db-engine-versions --engine aurora-postgresql` (read-only) and confirm it with the user |
| Multi-AZ | Yes / No | Yes for production workloads |
| Storage encryption | Yes (default) | Always enable — cannot be changed after creation |

Use AWS Pricing MCP to compare costs across instance types and capacity models for the target region.

### Provision with the AWS CLI (no Aurora MCP needed)

This recipe creates the target with the AWS CLI alone. The Aurora PostgreSQL MCP server is optional and is not needed here. Run every command with `--profile <profile> --region <region>` (the profile from Q9), and unset stale environment credentials as in `phases/assess/assess-discover.md` PF5.

**Inputs**, and where each comes from:

| Input | Source |
| ----- | ------ |
| `<region>` | `target.region` in `cost-estimate.json` |
| `<app>` (cluster id) | `target.cluster.id` |
| `<database-name>` | the database the application uses on the source |
| `<subnet-group>` and `<vpc-id>` | Decision 0 Step 3 in `phases/mobilize/mobilize.md`, or a PF7 `subnet_group` entry in `target.existing_resources` |
| `<major.minor>` | the engine version rule below |
| `<project-tag>` | the project name, used as the `Project` tag on every resource |
| Capacity | the confirmed plan: `target.acu_min`, `target.acu_max`, `target.auto_pause` |

**Consent before any create call.** Creating resources is a write. List every resource, the cost, the tags and the clean-up, then wait for an explicit yes:

```text
"I will create these resources in <region> on account <account-alias-or-id>:
- a security group <app>-aurora with no inbound rules
- an Aurora PostgreSQL cluster <app> (Serverless v2, encrypted, Data API on)
- a writer instance <app>-writer
- a secret for the administrator password, created and managed by RDS
Estimated monthly cost: $<recommended.monthly_total> from the plan, plus the Secrets Manager secret and Data API request charges.
Every resource is tagged Project=<project-tag>.
To remove them later you run: aws rds delete-db-instance, aws rds delete-db-cluster, aws ec2 delete-security-group.
Shall I go ahead?"
```

**Subnet group.** Reuse the private group found by PF7 or Decision 0, and check it first (read-only):

```bash
aws rds describe-db-subnet-groups --db-subnet-group-name <subnet-group> --query 'DBSubnetGroups[0].[VpcId,Subnets[].SubnetAvailabilityZone.Name]'
```

Run `aws rds create-db-subnet-group` only after the user consented to the subnets and CIDRs in Decision 0 Step 5.

**Engine version.** Use the newest minor of the source major unless the user pinned one. This read-only query lists the minors and whether each supports a 0 ACU minimum:

```bash
aws rds describe-db-engine-versions --engine aurora-postgresql --query "DBEngineVersions[?starts_with(EngineVersion, '<major>.')].[EngineVersion,ServerlessV2FeaturesSupport.MinCapacity,ServerlessV2FeaturesSupport.MaxCapacity]" --output text
```

When this was checked in us-east-1, Aurora PostgreSQL 17.4 to 17.11 all reported a MinCapacity of 0. Run the query again and read the result; do not rely on this sentence. Automatic pause needs a minor that reports 0.

**1. Security group with no inbound rules.** The Data API is reached over HTTPS, so the cluster needs none. Add port 5432 rules only for an application host in the VPC, native replication, or DMS.

```bash
aws ec2 create-security-group --group-name <app>-aurora --description "Aurora <app>: no inbound rules, Data API access only" --vpc-id <vpc-id> --tag-specifications 'ResourceType=security-group,Tags=[{Key=Name,Value=<app>-aurora},{Key=Project,Value=<project-tag>}]'
```

**2. Cluster.** Serverless v2 with automatic pause, an RDS-managed administrator password, the Data API on at creation, and encryption:

```bash
aws rds create-db-cluster --db-cluster-identifier <app> --engine aurora-postgresql --engine-version <major.minor> \
  --serverless-v2-scaling-configuration MinCapacity=0,MaxCapacity=<target.acu_max>,SecondsUntilAutoPause=600 \
  --master-username postgres --manage-master-user-password --db-subnet-group-name <subnet-group> \
  --vpc-security-group-ids <sg-id> --storage-encrypted --backup-retention-period 7 --enable-http-endpoint \
  --tags Key=Project,Value=<project-tag>
```

**3. Writer instance.** The cluster is available within seconds. The writer takes about 4 minutes (creating, configuring-enhanced-monitoring, available):

```bash
aws rds create-db-instance --db-instance-identifier <app>-writer --db-cluster-identifier <app> --engine aurora-postgresql --db-instance-class db.serverless --no-publicly-accessible
aws rds wait db-instance-available --db-instance-identifier <app>-writer
```

**4. Verify.** The instance status is `available`, the Data API is on, the scaling configuration matches the plan, and the managed secret exists:

```bash
aws rds describe-db-instances --db-instance-identifier <app>-writer --query 'DBInstances[0].DBInstanceStatus'
aws rds describe-db-clusters --db-cluster-identifier <app> --query 'DBClusters[0].[Status,HttpEndpointEnabled,ServerlessV2ScalingConfiguration,MasterUserSecret.SecretArn]'
```

For a cluster that already exists, turn the Data API on with `aws rds enable-http-endpoint --resource-arn <cluster-arn>`. This is a write, so it needs consent too.

**Capacity defaults.** Use the confirmed plan. The ceiling is always `target.acu_max`; propose 2 only when the plan has no `acu_max`. When the user has not chosen otherwise:

| Case | Scaling flag |
| ---- | ------------ |
| Non-production, `target.auto_pause` true | `MinCapacity=0,MaxCapacity=<target.acu_max>,SecondsUntilAutoPause=600` |
| Production, or `auto_pause` false | `MinCapacity=0.5,MaxCapacity=<target.acu_max>` |
| Provisioned model | No scaling flag; pass `--db-instance-class <class>` on the instance call instead of `db.serverless` |

The pause delay is 600 seconds because the minimum is 300 seconds and a shorter delay pauses the cluster between short test runs. The awake hours in the plan do not depend on it. With a minimum of 0, the first request after a pause gets a resume error and must retry (`shared/troubleshooting.md` § DatabaseResumingException).

**Administrator password.** RDS creates and rotates the secret (`rds!cluster-...`) because of `--manage-master-user-password`. Never print or paste its value. Pass its ARN by reference, read with `aws rds describe-db-clusters --db-cluster-identifier <app> --query 'DBClusters[0].MasterUserSecret.SecretArn' --output text`. The hand-made secret with a secure password prompt stays as the alternative: see `phases/mobilize/mobilize-replication.md` § Step 1: Create Secrets in AWS Secrets Manager.

**Describe before retry.** A create call in this shell can return exit -1 with no output although it succeeded. After any create or enable call that gives no clear answer, run the matching `describe-*` command first, and call create again only if the resource is absent.

**Tags.** Every resource the agent creates carries `Project=<project-tag>`. RDS tags the managed secret itself, so the agent does not tag it.

**After provisioning.** Continue with Check extensions on the cluster below, then Post-Provisioning Configuration, then the schema steps.
Record in `mobilize-results.json` under `resources` and `decisions.target` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### Check extensions on the cluster

Assess labels each extension from the AWS documentation (or from the fixed fallback list when no documentation tool was available). Once the cluster is available, and before any copy or schema step, ask the target which extensions it can install. Reading the catalog changes nothing. The target result overrides the documentation.

Data API form (use the `data_api` helper from `phases/migrate/migrate-small-copy.md` section 10 in place of `aws rds-data`, so a `DatabaseResumingException` is retried while the cluster resumes). The rows come back in `formattedRecords`:

```bash
aws rds-data execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "SELECT name, default_version, installed_version FROM pg_available_extensions ORDER BY name" --format-records-as JSON
```

When the Data API is off, run the same query with `psql`. Hold the connection string in an environment variable and never echo it:

```bash
psql "$TARGET_DATABASE_URL" -c "SELECT name, default_version, installed_version FROM pg_available_extensions ORDER BY name;"
```

Compare the `name` column with every entry of `extensions[]` in `source-inventory.json`:

| Assess label | On the cluster | What to do |
| ------------ | -------------- | ---------- |
| `compatible` | Listed | Keep it. Set `aurora_source` to `cluster`. |
| `compatible` | Missing | Stop the copy for that extension. Relabel it `unsupported`, set `aurora_source` to `cluster`, tell the user, and ask what to do: drop the usage, use a replacement, or choose another target. |
| `unsupported` or `needs_review` | Listed | Report it as a finding. Ask before adding it. Relabel it `compatible` only after the user agrees. |
| `unsupported` or `needs_review` | Missing | Confirm `unsupported` and set `aurora_source` to `cluster`. |

Write the result back to `source-inventory.json`: the `aurora` label and `"aurora_source": "cluster"` for every extension that was compared. An entry still waiting for the user's answer keeps its old `aurora_source`. Any difference from the Assess labels goes into the migration report. If the check cannot run (the cluster does not answer, or neither the Data API nor `psql` works), stop and ask. Do not fall back to the Assess labels.
Record in `mobilize-results.json` under `decisions.extensions` (`references/shared/stage-reports.md` § Record points).

### Post-Provisioning Configuration

After the cluster is available, configure the parameter group:

```sql
-- Recommended parameter group settings
-- rds.logical_replication = 1   (if Aurora will also act as a replication source later)
-- max_replication_slots = 10
-- max_wal_senders = 10
-- shared_preload_libraries = 'pg_stat_statements'
```

Install the extensions the schema needs, and only those that passed the check in Check extensions on the cluster (`aurora` is `compatible` and `aurora_source` is `cluster`), plus `pg_stat_statements` for tuning. Do not create `pgcrypto` or `uuid-ossp` unless the schema or the application uses them:

```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
-- One line per extension that passed the cluster check and that the schema uses:
-- CREATE EXTENSION IF NOT EXISTS "<extension>";
```

Extension availability is decided by the cluster check above, not by a documentation search at this point.

### Security Group Configuration

A target reached only through the Data API needs no inbound rule (see Provision with the AWS CLI above). Otherwise the target security group must allow inbound TCP 5432 from:

- Application hosts (EC2, ECS, Lambda VPC)
- Source database IP range (for native logical replication)
- DMS replication instance subnet (if using DMS)

Record in `mobilize-results.json` under `resources` (`references/shared/stage-reports.md` § Record points).

## Schema Migration

### Export Schema from Source

Export the schema from the source database, excluding platform-specific schemas:

```bash
pg_dump -h <source-host> -U <source-user> -d <source-database> \
  --schema-only \
  --no-owner --no-acl \
  -F p -f schema.sql
```

Add `--exclude-table='*.awsdms_*'` to leave out tables created by earlier DMS tasks (names start with `awsdms_`). Add `-N <schema>` flags to exclude platform-specific schemas. Common exclusions by platform:

| Source Platform | Schemas to Exclude (`-N` flags) |
| --------------- | ------------------------------- |
| Supabase | `auth`, `storage`, `realtime`, `extensions`, `supabase_functions` |
| Neon | `neon` (if present) |
| On-premises | Any custom internal/admin schemas |

Example with Supabase exclusions:

```bash
pg_dump -h <source-host> -U <source-user> -d <source-database> \
  --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F p -f schema.sql
```

### Review and Apply Schema

Review `schema.sql` before applying — remove any platform-specific references, functions, or triggers that won't work on the target.

**Executing DDL against a private Aurora cluster** — Aurora is in a private VPC, so you need a method to reach it:

| Method | When to Use | How |
| ------ | ----------- | --- |
| **Aurora Data API** (recommended for agent) | Default — agent runs DDL directly, no VPC needed. Works with private subnets. | `aws rds-data execute-statement` — use transactions for multi-statement. Enable with `aws rds enable-http-endpoint --resource-arn <arn>` |
| **EC2 bastion + SSM** (recommended for large schemas) | Scripts exceeding Data API's 45-second timeout or needing `psql -f` | Agent provisions t4g.nano, runs psql -f schema.sql via SSM, terminates after |
| **RDS Console integrated CloudShell** (recommended for manual) | When user prefers manual control | RDS Console → select cluster → Connect → integrated CloudShell with pre-configured connection |
| **CloudShell VPC environment** (manual alternative) | When RDS console CloudShell is unavailable | CloudShell → "+" → Create VPC environment in Aurora's VPC/subnet |

**Agent decision logic for Method B execution:**

1. For simple DDL (individual statements, < 45s each): use Data API directly (`aws rds-data execute-statement`). Use transactions for multi-statement sequences.
2. For large schema files or complex scripts: use EC2 bastion + SSM (full psql, no timeout limits).
3. If user prefers manual: direct them to RDS Console → select Aurora cluster → Connect button → integrated CloudShell.

**EC2 bastion approach (automated):**

```bash
# Agent provisions a t4g.nano in Aurora's VPC, uploads schema.sql via SSM, runs psql:
aws ssm send-command \
  --instance-ids <bastion-instance-id> \
  --document-name "AWS-RunShellScript" \
  --parameters commands='["export PGPASSWORD=$(aws secretsmanager get-secret-value --secret-id <rds-secret-id> --region <region> --query SecretString --output text | python3 -c \"import sys,json; print(json.load(sys.stdin)[\\\"password\\\"])\") && psql -h <target-endpoint> -U postgres -d <database-name> -f /tmp/schema.sql"]'
```

**CloudShell approach (manual):**

```bash
# In RDS Console integrated CloudShell or CloudShell VPC environment:
export PGPASSWORD=$(aws secretsmanager get-secret-value \
  --secret-id '<rds-secret-id>' --region <region> \
  --query SecretString --output text | python3 -c "import sys,json; print(json.load(sys.stdin)['password'])")

psql -h <target-endpoint> -U postgres -d <database-name> -f schema.sql
```

### Verify Schema Migration

```sql
-- On target: count objects and compare with source
SELECT 'tables' AS type, COUNT(*) FROM information_schema.tables WHERE table_schema = 'public'
UNION ALL
SELECT 'indexes', COUNT(*) FROM pg_indexes WHERE schemaname = 'public'
UNION ALL
SELECT 'functions', COUNT(*) FROM information_schema.routines WHERE routine_schema = 'public'
UNION ALL
SELECT 'triggers', COUNT(*) FROM information_schema.triggers WHERE trigger_schema = 'public'
UNION ALL
SELECT 'sequences', COUNT(*) FROM information_schema.sequences WHERE sequence_schema = 'public';
```

Run the same query on the source (excluding platform-specific schemas) and compare counts.
Record in `mobilize-results.json` under `schema.applied`, `schema.parity` and `schema.skipped` (`references/shared/stage-reports.md` § Record points).

### Method A: Let DMS Create Tables (Recommended for Simple Schemas)

When using DMS with a simple schema (no CHECK constraints, no custom ENUM types, no partitions, no triggers), let DMS create the tables automatically during full load. This is the easiest and most reliable path — no separate schema migration step, no need to connect to private Aurora for DDL.

**How it works:**

1. Set `TargetTablePrepMode: DROP_AND_CREATE` in the DMS task settings
2. DMS creates tables with columns and primary keys during full load
3. No additional schema objects to manage — Method A is only for schemas with columns and PKs

**What DMS creates automatically:**

- Tables with correct column names and data types
- Primary key constraints

**What DMS does NOT create:**

- Secondary indexes, CHECK constraints, UNIQUE constraints, foreign keys, triggers, defaults, sequences
- If your schema needs ANY of these → use Method B instead (see Decision 1)

**When NOT to use Method A** (use Method B instead):

- Schema has ANY foreign keys, CHECK constraints, or UNIQUE constraints (DMS doesn't create these)
- Schema has ENUM types or custom domains (DMS maps ENUMs to VARCHAR)
- Schema has partitioned tables (must pre-create partition structure — see Scenario C)
- Schema has secondary indexes you want to preserve (DMS only creates PKs)
- You need column defaults (e.g., `DEFAULT gen_random_uuid()`) — DMS doesn't preserve these
- Schema has triggers (create only after cutover — see Decision 8 Reference)

### Schema Migration Scenarios (Method B — Pre-Create Schema)

Schema migration complexity varies. Use the appropriate approach based on your schema characteristics:

**Scenario A: Simple schema — no partitions, no custom types, no complex dependencies:**

Single `pg_dump --schema-only` export and `psql -f` import. This is the default path.

```bash
pg_dump -h <source> -U postgres -d <db> --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F p -f schema.sql
psql -h <target> -U postgres -d <db> -f schema.sql
```

**Scenario B: Schema with ENUM types or custom domains:**

ENUM types and custom domains must exist before tables that reference them. If `pg_dump` orders them correctly (it usually does), Scenario A works. If not:

```bash
# Step 1: Extract and create types first
pg_dump -h <source> -U postgres -d <db> --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F p -f schema.sql

# Step 2: Extract just the type definitions
grep -E "^CREATE TYPE" schema.sql > types.sql
psql -h <target> -U postgres -d <db> -f types.sql

# Step 3: Apply full schema (types already exist, will get "already exists" notices — safe to ignore)
psql -h <target> -U postgres -d <db> -f schema.sql
```

**Scenario C: Schema with partitioned tables:**

**Preferred approach: Create partitioned table structure on target first, then let DMS + PostgreSQL partition routing handle data placement.**

DMS (version 2.4.3+) supports migrating to native PostgreSQL partitioned tables. When the partitioned table structure exists on the target, DMS inserts into the parent table and PostgreSQL's partition routing automatically places rows in the correct child partition. No special DMS configuration is needed.

Steps:

1. Export partition DDL from source (parent table + child partitions with bounds)
2. Create the partitioned structure on the target (parent + all partitions)
3. Create indexes on each partition (not the parent)
4. Run DMS with `TargetTablePrepMode: DO_NOTHING` — DMS inserts into the parent, PG routes to partitions

```sql
-- List partitioned tables and their partitions (run on source to discover structure)
SELECT parent.relname AS parent_table, child.relname AS partition_name
FROM pg_inherits
JOIN pg_class parent ON pg_inherits.inhparent = parent.oid
JOIN pg_class child ON pg_inherits.inhrelid = child.oid
WHERE parent.relkind = 'p'
ORDER BY parent.relname, child.relname;

-- Example: Create partitioned table on target
CREATE TABLE partition_schema.my_table (
  id bigint NOT NULL,
  data text,
  created_at timestamptz NOT NULL
) PARTITION BY RANGE (created_at);

-- Create partitions with correct bounds
CREATE TABLE partition_schema.my_table_2024 PARTITION OF partition_schema.my_table
  FOR VALUES FROM ('2024-01-01') TO ('2025-01-01');
CREATE TABLE partition_schema.my_table_2025 PARTITION OF partition_schema.my_table
  FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');

-- Create indexes on each partition
CREATE INDEX ON partition_schema.my_table_2024 (id);
CREATE INDEX ON partition_schema.my_table_2025 (id);
```

Reference: [Migrate to native partitioned tables in PostgreSQL 10 using AWS DMS](https://aws.amazon.com/blogs/database/migrate-to-native-partitioned-tables-in-postgresql-10-using-aws-database-migration-service/)

Alternative approaches (less preferred):

- **pg_dump per partitioned table**: If downtime is acceptable, use `pg_dump -t <table>` for each partitioned table instead of DMS.

**Scenario D: Schema with foreign keys and DMS full load:**

**Preferred approach**: Include FKs in the pre-created schema and use `AfterConnectScript: "SET session_replication_role = 'replica';"` on the DMS target endpoint. This bypasses FK checks during both full load and CDC — no need to drop/recreate FKs. See Decision 1 (Foreign keys section) and Decision 6 (Reference) for details.

**Fallback** (only if `AfterConnectScript` is not applicable): Manually drop FKs before full load, re-add after at `StopTaskCachedChangesApplied`:

```bash
# Generate drop FK script
psql -h <target> -U postgres -d <db> -c "
  SELECT 'ALTER TABLE ' || conrelid::regclass || ' DROP CONSTRAINT ' || conname || ';'
  FROM pg_constraint WHERE contype = 'f';" -t -o drop_fks.sql

# Generate re-add FK script (save for after load)
psql -h <target> -U postgres -d <db> -c "
  SELECT 'ALTER TABLE ' || conrelid::regclass || ' ADD CONSTRAINT ' || conname || ' ' || pg_get_constraintdef(oid) || ';'
  FROM pg_constraint WHERE contype = 'f';" -t -o add_fks.sql

# Drop FKs → run DMS full load → stop at StopTaskCachedChangesApplied → re-add FKs
psql -h <target> -U postgres -d <db> -f drop_fks.sql
# ... DMS full load runs ...
psql -h <target> -U postgres -d <db> -f add_fks.sql
```

**Scenario E: Large schema with many dependencies — use pg_restore TOC reordering:**

For complex schemas where object creation order matters:

```bash
# Step 1: Export in custom format
pg_dump -h <source> -U postgres -d <db> --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F c -f schema.backup

# Step 2: Generate table of contents (TOC)
pg_restore --list schema.backup > toc.list

# Step 3: Edit toc.list to reorder objects (move types before tables, tables before FKs, etc.)
# Lines starting with ; are comments. Reorder or remove lines as needed.

# Step 4: Restore using the reordered TOC
pg_restore --no-owner --no-acl --use-list=toc.list -h <target> -U postgres -d <db> schema.backup
```

This gives full control over object creation order and is the most flexible approach for complex schemas.

### Migration Branch for Application Refactoring

Before starting application code refactoring (e.g., replacing Supabase SDK with direct PostgreSQL), create a dedicated migration branch:

```bash
git checkout -b migration/aurora-refactor
```

This keeps migration changes isolated from ongoing feature development and allows:

- Easy rollback if the migration is delayed
- Parallel development on the main branch
- Clean PR/CR review of all migration-related code changes
- Testing the refactored app against Aurora without affecting the main branch

**The actual refactoring work is done during the Migrate phase** — see `references/phases/migrate/migrate-cutover.md` → "Application Code Refactoring & Testing" for the full workflow. During Mobilize, only create the branch and optionally plan the refactoring approach by reading `references/shared/feature-mapping-app-refactor.md` → "Application Code Refactoring".
