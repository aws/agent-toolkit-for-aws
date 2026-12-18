> Part 1 of 2 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

# Migrate Phase — PostgreSQL Migration

## Overview

The Migrate phase executes the data migration from the source PostgreSQL database to the target (Aurora or RDS PostgreSQL) using the approach selected during Assess and validated during Mobilize. This phase covers three migration paths: offline (pg_dump/pg_restore), online native logical replication, and online DMS with CDC. It also covers hybrid approaches, cutover procedures, and rollback planning.

## Migration Context

- Source: PostgreSQL databases hosted on 3rd-party platforms (Supabase, Neon, on-premises, etc.)
- Target: AWS RDS PostgreSQL or Amazon Aurora PostgreSQL
- Approach: Database-focused migration with application connection update or refactoring as needed
- Focus: Execute the migration, validate data integrity, cut over the application, and handle rollback if needed

## Outline

1. [Migrate Decision Tree](#migrate-decision-tree)
2. [Migration Wave Planning](#migration-wave-planning)
3. [Pre-Migration Checklist](#pre-migration-checklist)
4. [Path 1: Offline Migration (pg_dump/pg_restore)](#path-1-offline-migration-pg_dumppg_restore)
5. [Path 2: Online Migration — Native Logical Replication](#path-2-online-migration--native-logical-replication)
6. [Path 3: Online Migration — AWS DMS with CDC](#path-3-online-migration--aws-dms-with-cdc)
7. Path 4: Hybrid Migration (no dedicated Path 4 section exists in the source playbook; see `references/shared/strategy-reference.md` → "Flow Summary: Hybrid Approach")
8. [Application Code Refactoring & Testing](migrate-cutover.md#application-code-refactoring--testing)
9. [Cutover Procedure](migrate-cutover.md#cutover-procedure)
10. [Rollback Procedure](migrate-cutover.md#rollback-procedure)
11. [Offline Validation (Non-DMS Paths)](migrate-cutover.md#offline-validation-non-dms-paths)
12. [Post-Migration Activities](migrate-cutover.md#post-migration-activities)
13. [Common Challenges & Solutions](migrate-cutover.md#common-challenges--solutions)
14. [Final Step: Migrate Report](#final-step-migrate-report)

## Migrate Decision Tree

Use this decision tree to confirm and refine the decisions made during Assess and Mobilize. Each decision maps to a specific section in this phase — work through them in order before starting execution.

### Decision 1: Wave Planning Needed?

```
Are you migrating multiple databases?
├── YES → Organize into waves (see Migration Wave Planning)
│   ├── Wave 0: Proof of concept (1 non-prod database)
│   ├── Wave 1: Non-production environments
│   ├── Wave 2: Non-critical production
│   ├── Wave 3: Business-critical production
│   └── Wave 4: Complex/large databases
└── NO (single database) → Skip wave planning, proceed to Pre-Migration Checklist
```

### Decision 2: Migration Execution Path (Confirm Assess Decision)

```
Which migration approach was selected during Assess?
├── Offline (pg_dump/pg_restore) → Path 1
│   ├── Database < 100 GB? → Custom format, single-threaded or low parallelism (-j 4)
│   └── Database ≥ 100 GB? → Directory format with parallel jobs (-j 8+)
├── Native logical replication → Path 2
│   └── Was replication set up during Mobilize?
│       ├── YES → Verify it's running, proceed to monitor catch-up
│       └── NO → Set up now (follow Mobilize replication setup steps)
├── DMS with CDC → Path 3
│   └── Were DMS resources provisioned during Mobilize?
│       ├── YES → Check that `decisions.dms` is recorded and valid (Path 3 "Before you run any command"),
│       │         then create and start the replication task
│       └── NO → Provision DMS resources first (replication instance, endpoints)
└── Hybrid → Path 4
    └── Assign each table category to its migration method (see Path 4 strategy table)
```

Record in `migrate-results.json` under `path` (`references/shared/stage-reports.md` § Record points).

### Decision 3: pg_dump Format (Offline Path Only)

```
Using offline migration (Path 1)?
├── NO → Skip this decision
└── YES
    ├── Database < 10 GB → Custom format (-F c), single restore job
    ├── Database 10–100 GB → Custom format (-F c), parallel restore (-j 4)
    └── Database > 100 GB → Directory format (-F d), parallel dump and restore (-j 8+)
```

### Decision 4: Application Refactoring Timing

```
Does the application require code refactoring? (from Assess Decision 2)
├── NO (connection string update only) → Skip to Cutover Procedure
└── YES (SDK refactoring required)
    ├── Was the migration branch created during Mobilize?
    │   ├── YES → Finalize refactoring, deploy to preview/staging, test against Aurora
    │   └── NO → Create migration branch now, then refactor
    └── When to merge the migration branch?
        ├── BEFORE cutover → Only if using merge-and-deploy cutover (Option B)
        └── AFTER cutover → If using rolling deployment cutover (Option A, recommended)
```

### Decision 5: Cutover Strategy

```
Which cutover approach fits your deployment platform?
├── Platform supports preview/branch deployments (Vercel, Netlify, Amplify)?
│   └── YES → Option A: Rolling deployment (recommended)
│       └── Deploy migration branch to preview → verify → promote to production → merge to main
├── Standard CI/CD pipeline (merge triggers deploy)?
│   └── YES → Option B: Merge and deploy
│       └── Merge migration branch to main → deploy → verify
└── No application code changes needed (connection string only)?
    └── YES → Option C: Connection string update
        └── Update DATABASE_URL / env vars / Secrets Manager → restart app → verify
```

### Decision 6: Maintenance Window Approach

```
Is the migration online (CDC running)?
├── YES → Minimal maintenance window needed (just for final catch-up + switch)
│   ├── Can you use a feature flag to stop writes? → Feature flag (fastest, no user-visible downtime)
│   ├── Can you split traffic? → Traffic splitting (gradual cutover)
│   └── Neither? → Full maintenance mode during final catch-up + switch
└── NO (offline migration)
    └── Full maintenance mode required for entire dump/restore cycle
        └── Estimate window from Mobilize pilot timing (pg_dump + transfer + pg_restore + validation)
```

### Decision 7: Rollback Strategy (Confirm Assess Decision)

```
Which rollback strategy was selected during Assess?
├── Strategy 1: Basic Fallback → Revert connection to source (post-cutover writes lost)
│   └── Appropriate if: non-critical database, cutover window is short, few writes expected
├── Strategy 2: Fall Forward (recommended for production) → Roll forward to replica A'
│   └── Is the B → A' replication task set up and tested?
│       ├── YES → Ready for cutover
│       └── NO → Set up B → A' DMS task before proceeding to cutover
├── Strategy 3: Dual Write → App writes to both source and Aurora
│   └── Is dual-write code implemented and tested?
│       ├── YES → Ready for cutover
│       └── NO → Implement dual-write logic before cutover
└── Strategy 4: DMS Bidirectional Replication → B ↔ A sync after cutover
    └── Is the reverse replication (B → A) task configured?
        ├── YES → Ready for cutover
        └── NO → Configure and test B → test-A replication before cutover
```

### Decision 8: Validation Approach

```
Which validation method applies?
├── Using DMS for migration (Path 3)?
│   └── YES → DMS in-task validation (EnableValidation: true)
│       └── Monitor the awsdms_validation_failures table on target (Step 4)
├── Using native replication or pg_dump (Path 1 or 2)?
│   └── Database size?
│       ├── < 10 GB → Row counts + spot-check sample rows
│       ├── 10–100 GB → Row counts + sample checksums on key tables
│       └── > 100 GB → DMS validation-only task (TargetTablePrepMode: DO_NOTHING)
└── Hybrid (Path 4)?
    └── Use DMS validation for DMS-migrated tables + row counts for others
```

### Decision 9: Replication Cleanup Timing

```
Is CDC replication running (native or DMS)?
├── NO (offline migration) → No cleanup needed, skip this decision
└── YES
    ├── When to stop replication?
    │   └── ONLY after: lag = 0, maintenance mode active, final validation passed
    ├── Native replication cleanup order:
    │   1. Disable subscription on target
    │   2. Drop subscription on target
    │   3. Drop publication on source
    │   4. Drop replication slot on source (if not auto-dropped)
    └── DMS cleanup order:
        1. Stop DMS replication task
        2. Delete DMS task (after stabilization period)
        3. Delete DMS endpoints and replication instance (after all tasks deleted)
        4. The user drops the replication slot and the awsdms_ helper tables on the source
           (steps and read-only checks: migrate-cutover.md "DMS Cleanup on the Source")
```

### Decision 10: Post-Cutover Monitoring Duration

```
How critical is the database?
├── Non-production → 24 hours of active monitoring
├── Production (non-critical) → 48 hours of active monitoring
├── Production (business-critical) → 72 hours of active monitoring + 2 weeks of elevated alerting
└── All environments:
    ├── Keep source database accessible for rollback during monitoring period
    ├── Do NOT decommission source until stabilization period complete (2–4 weeks)
    └── Monitor: error rates, latency (P50/P95/P99), CPU, memory, connections, I/O
```

### Migrate Decision Summary Template

After working through the decisions above, document the results:

| Decision | Choice | Notes |
| -------- | ------ | ----- |
| Wave planning | Single database / Wave N of M | |
| Execution path | Path 1 (offline) / Path 2 (native replication) / Path 3 (DMS CDC) / Path 4 (hybrid) | |
| pg_dump format | Custom (-F c) / Directory (-F d) / N/A | Parallel jobs: |
| App refactoring timing | Before cutover / After cutover / N/A (connection string only) | Branch name: |
| Cutover strategy | Option A (rolling) / Option B (merge-and-deploy) / Option C (connection string) | |
| Maintenance window | Feature flag / Traffic splitting / Full maintenance mode | Estimated duration: |
| Rollback strategy | Strategy 1 (basic) / Strategy 2 (fall forward) / Strategy 3 (dual write) / Strategy 4 (bidirectional) | |
| Validation approach | DMS in-task / Row counts + checksums / DMS validation-only task | |
| Replication cleanup | After cutover verification / After stabilization period | |
| Monitoring duration | 24h / 48h / 72h + 2 weeks elevated | Source decommission date: |

## Migration Wave Planning

For multi-database migrations, organize databases into waves to manage risk and team capacity.

### Wave Grouping Strategy

- Group databases by application criticality and interdependencies
- Consider database size and complexity (small/simple databases first)
- Account for application dependencies — databases that serve the same application should migrate together
- Schedule based on business impact windows (avoid peak traffic periods)
- Typical wave size: 5–15 databases

### Wave Prioritization

1. **Wave 0 — Proof of concept**: One non-production database to validate the migration path end-to-end
2. **Wave 1 — Non-production environments**: Dev, test, and staging databases
3. **Wave 2 — Non-critical production**: Internal tools, low-traffic applications
4. **Wave 3 — Business-critical production**: Customer-facing applications, high-traffic databases
5. **Wave 4 — Complex/large databases**: Databases requiring extended migration windows or hybrid approaches

### Wave Execution Cadence

- Run waves sequentially — complete one wave (including stabilization) before starting the next
- Allow 1–2 weeks between waves for lessons learned and process refinement
- Each wave follows the full migration lifecycle: pre-migration → execution → validation → cutover → stabilization
- Update the migration runbook after each wave with actual timings, issues, and resolutions

### Single-Database Migrations

For single-database migrations, wave planning is not needed — proceed directly to the Pre-Migration Checklist.

## Pre-Migration Checklist

**Prerequisites from Mobilize phase** (must be complete before starting — see `references/phases/mobilize/mobilize-replication.md` checklist):

- [ ] Aurora cluster provisioned and healthy (with correct parameter group)
- [ ] Schema migrated to target and verified (object counts match)
- [ ] ENUM types created on target (if applicable)
- [ ] DMS infrastructure ready: replication instance + endpoints with tested connections (if using DMS)
- [ ] `decisions.dms` recorded in `preferences.json` and valid (if using DMS): `python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir <dir> --skill supabase-to-aws`
- [ ] Native replication configured and active (if using native path)
- [ ] Source replication parameters configured (max_replication_slots, max_wal_senders, etc.)
- [ ] Security groups allow connectivity between source, DMS, and target
- [ ] Migration branch created (`migration/aurora-refactor`), or created at the start of Migrate on the Fast Path (it is created after plan confirmation, before any code change)

**Migrate phase readiness:**

- [ ] Application maintenance window scheduled (if offline migration)
- [ ] Rollback plan documented and reviewed
- [ ] Monitoring dashboards configured (CloudWatch, pg_stat_replication)
- [ ] Read `references/shared/feature-mapping-app-refactor.md` → "Application Code Refactoring" and `references/shared/feature-mapping-vercel-dms-cost.md` → "Vercel + Aurora Connectivity" (if refactoring needed)

## Path 1: Offline Migration (pg_dump/pg_restore)

Best for databases < 100 GB or when downtime is acceptable.

### Execution Method Decision

Before starting, determine which execution method is available:

- **EC2 bastion or CloudShell available** → use `pg_dump`/`pg_restore` (Steps 1–5 below). If no bastion exists yet, provision one per `references/shared/prerequisites-and-connectivity.md` → "EC2 Bastion Setup".
- **IPv6-only source**: first test IPv6 from this machine (`curl -6 -sS -m 5 -o /dev/null https://ipv6.google.com`; see `references/shared/prerequisites-and-connectivity.md` § Online Migration from IPv6-Only Supabase Sources, step 0). If it fails, a local `pg_dump` cannot reach the source. Use (a) an EC2 bastion with IPv6 and SSM, or (b) for a very small database, the small-database copy below.
- **No shell access** (agent running locally, no bastion provisioned) → use the small-database copy below.
- **Small-database copy** (the offline path through the Supabase connection and the Aurora Data API): follow `references/phases/migrate/migrate-small-copy.md`. It applies only when the application data is at most 50 MB and at most 20,000 rows in total, every table has a primary key, and writes are stopped. It rebuilds the schema from the source catalog, loads tables in foreign key order with idempotent typed inserts, resets sequences, and validates exact counts and checksums on both sides. For anything larger, provision a bastion or use DMS.

### Step 1: Put Application in Maintenance Mode

Stop writes to the source database:

- Enable application maintenance mode
- Or redirect traffic to a static page
- Verify no active connections are writing:

```sql
-- On source: check active connections
SELECT pid, usename, application_name, state, query_start, query
FROM pg_stat_activity
WHERE datname = current_database() AND state != 'idle'
ORDER BY query_start;
```

### Step 2: Export from Source

```bash
# Full dump in custom format (supports parallel restore)
pg_dump -h <source-host> -U <source-user> -d <source-database> \
  --no-owner --no-acl \
  --exclude-table='*.awsdms_*' \
  -F c -f source_dump.backup

# Record the dump size and time for the runbook
ls -lh source_dump.backup
```

Exclude platform-specific schemas as identified in the Mobilize phase (add `-N <schema>` flags). Exclude DMS leftover tables too (`--exclude-table='*.awsdms_*'`, shown above): they come from earlier DMS tasks, not from the application, and do not belong on Aurora. Keep them out of the row-count comparison in Step 5.

For very large databases, use directory format with parallel jobs:

```bash
pg_dump -h <source-host> -U <source-user> -d <source-database> \
  --no-owner --no-acl \
  -F d -j 4 -f source_dump_dir/
```

### Step 3: Transfer Dump to Target-Accessible Host

If restoring from an EC2 bastion:

```bash
# Transfer via SSM (if dump was created locally)
aws ssm start-session --target <ec2-instance-id>
# Then use scp, S3, or EFS to move the dump file
```

### Step 4: Restore to Target

Every `psql` and `pg_restore` example against Aurora in this file uses the conninfo of "TLS to Aurora" in `references/shared/prerequisites-and-connectivity.md` (`sslmode=verify-full`, `sslrootcert=global-bundle.pem`; download the bundle first).

```bash
# Drop and recreate public schema (clean slate)
psql "host=<target-endpoint> port=5432 dbname=<database-name> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" \
  -c "DROP SCHEMA public CASCADE; CREATE SCHEMA public;"

# Restore with parallel jobs
pg_restore --no-owner --no-acl \
  -d "host=<target-endpoint> port=5432 dbname=<database-name> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" \
  -j 4 source_dump.backup
```

For directory format:

```bash
pg_restore --no-owner --no-acl \
  -d "host=<target-endpoint> port=5432 dbname=<database-name> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" \
  -j 4 source_dump_dir/
```

### Step 5: Post-Restore Validation

```sql
-- Gather fresh statistics
ANALYZE VERBOSE;

-- Exact row counts (read-only, one count(*) per table). Run on both source and target, then compare per table.
SELECT table_schema, table_name,
  (xpath('/row/c/text()',
         query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text::bigint AS exact_rows
FROM information_schema.tables
WHERE table_type = 'BASE TABLE' AND table_schema = 'public'
  AND table_name NOT LIKE 'awsdms\_%'
ORDER BY table_schema, table_name;

-- Object count comparison
SELECT 'tables' AS type, COUNT(*) FROM information_schema.tables WHERE table_schema = 'public'
UNION ALL
SELECT 'indexes', COUNT(*) FROM pg_indexes WHERE schemaname = 'public'
UNION ALL
SELECT 'sequences', COUNT(*) FROM information_schema.sequences WHERE sequence_schema = 'public';
```

Row-count estimates from the statistics views are not valid for validation: a table that was never analyzed reports 0 even when it is full. Compare exact counts only.

The post-copy checklist applies to every offline path: exact counts, checksums, `ANALYZE`, schema parity, extensions, sequences, then triggers. The commands are in `phases/migrate/migrate-small-copy.md` § Post-copy checklist.
Record in `migrate-results.json` under `tables`, `timeline` and `counts_method` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### Step 6: Proceed to Cutover

**Before proceeding**: confirm application refactoring is complete and tested against Aurora on a preview/staging deployment. See the [Cutover Procedure](migrate-cutover.md#cutover-procedure) section below.

## Path 2: Online Migration — Native Logical Replication

Best for zero-downtime migration when all tables have primary keys. A table without one needs `REPLICA IDENTITY FULL` on the source for UPDATE and DELETE to replicate, or an offline move at cutover.

### Step 1: Verify Replication is Active

If replication was set up during Mobilize, verify it's running:

```sql
-- On source: check replication status
SELECT pid, usename, application_name, client_addr, state,
  sent_lsn, write_lsn, flush_lsn, replay_lsn,
  pg_wal_lsn_diff(sent_lsn, replay_lsn) AS replication_lag_bytes
FROM pg_stat_replication;

-- On target: check subscription status
SELECT subname, subenabled, subslotname
FROM pg_subscription;

-- On target: progress of the subscription workers
SELECT subname, pid, received_lsn, latest_end_lsn, last_msg_receipt_time
FROM pg_stat_subscription;
```

If replication was not yet started, follow the setup steps from the Mobilize phase.

### Step 2: Add Tables to Publication

If not all tables were added during Mobilize:

```sql
-- On source: add remaining tables
ALTER PUBLICATION source_to_target ADD TABLE public.new_table1, public.new_table2;
```

On the target, refresh the subscription to pick up new tables:

```sql
ALTER SUBSCRIPTION migration_sub REFRESH PUBLICATION;
```

### Step 3: Monitor Initial Data Copy

When `copy_data = true`, the subscription first copies all existing data before streaming changes. Monitor progress:

```sql
-- On target: check copy state per table (i = initialize, d = copying, f = copy finished, s = synchronized, r = ready)
SELECT srrelid::regclass::text AS table_name, srsubstate
FROM pg_subscription_rel
ORDER BY 1;

-- On source: check replication slot lag
SELECT slot_name, active,
  pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn) AS lag_bytes,
  pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), confirmed_flush_lsn)) AS lag_pretty
FROM pg_replication_slots
WHERE slot_name = 'migration_slot';
```

When every table shows `r`, the initial copy is done. Compare exact row counts at cutover ([Row Count Validation](migrate-cutover.md#row-count-validation)).

### Step 4: Wait for Replication to Catch Up

Before cutover, replication lag must be near zero:

```sql
-- On source: check lag is minimal
SELECT pid, application_name,
  pg_wal_lsn_diff(sent_lsn, replay_lsn) AS lag_bytes,
  pg_size_pretty(pg_wal_lsn_diff(sent_lsn, replay_lsn)) AS lag_pretty
FROM pg_stat_replication;
```

Target: lag < 1 MB before proceeding to cutover.
Record in `migrate-results.json` under `tables`, `timeline` and `counts_method` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### Step 5: Proceed to Cutover

**Before proceeding**: confirm application refactoring is complete and tested against Aurora on a preview/staging deployment. See the [Cutover Procedure](migrate-cutover.md#cutover-procedure) section below.

## Path 3: Online Migration — AWS DMS with CDC

Best when built-in validation is needed, or as a fallback when native replication does not work for the data. A table without a primary key is not sent to DMS CDC as it is: add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover. See `references/phases/mobilize/mobilize-replication.md` § AWS DMS Setup (Fallback Path) and `migrate-cutover.md` § Tables Without Primary Keys.

> **Before you run any command**
>
> These four Mobilize decisions must be recorded in `preferences.json` under `decisions.dms`:
>
> - Decision 1, schema method (`schema_method`)
> - Decision 4, plugin (`plugin`)
> - Decision 5, target table prep mode (`target_prep_mode`)
> - Decision 6, foreign key bypass (`fk_bypass`)
>
> If any of them is not recorded, stop and apply the Mobilize decisions first (`references/phases/mobilize/mobilize.md`, Decisions 1, 4, 5 and 6, then "Record the DMS decisions"). Do not create the replication task until `decisions.dms` is recorded and valid: `python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir <dir> --skill supabase-to-aws`
>
> The four rules: `decisions.dms` holds all four values and a reason for each; Method B needs `DO_NOTHING`; a source with foreign keys needs a bypass (`fk_bypass` is not `none`); DMS automatic table creation (Method A) takes `DROP_AND_CREATE`, or `TRUNCATE_BEFORE_LOAD` for tables that no foreign key references, and not `DO_NOTHING`. AWS documents that DMS supports basic schema migration, including the creation of tables and primary keys, and that it does not automatically create secondary indexes, foreign keys, user accounts and so on ([Best practices for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.html), read 2026-12-18). The skill rule: a source with foreign keys goes to Method B (Decision 1), and the validator rejects Method A when `source-inventory.json` lists foreign keys. If `<SKILL_BASE>/../../scripts/validate-artifacts.py` does not exist (a standalone install carries only the skill directory), check these four rules by reading `preferences.json` yourself and say so in the stage report.

### Before Step 1: Check the Source (read-only)

Path 3 can start on a source that an earlier DMS run touched. Before the task exists, run these read-only checks. The agent does not write to the source.

1. Run the Verify Source Configuration query (`references/phases/mobilize/mobilize-replication.md` § Verify Source Configuration). `wal_level` must be `logical`, and the free slots and senders must cover the tasks you will run plus one.
2. List what an earlier DMS run left behind:

   ```sql
   select slot_name, plugin, active from pg_replication_slots;
   select evtname from pg_event_trigger where evtname like 'awsdms\_%';
   select n.nspname, c.relname from pg_class c join pg_namespace n on n.oid = c.relnamespace where c.relkind = 'r' and c.relname like 'awsdms\_%';
   select n.nspname, p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace where p.proname like 'awsdms\_%';
   ```

3. Tell the user which of these exist before the run and ask whether to keep them. An event trigger such as `awsdms_intercept_ddl` fires on every DDL statement on the source, including statements on a project the user also uses for other work. Note what pre-dates the run, because the cleanup in `migrate-cutover.md` removes only the objects this run created.

### Step 0: Pilot Load on a Table Subset

Read `pilot` in `mobilize-results.json`. When it is `ran` false with `deferred_to` `migrate`, run the pilot load before Step 1: follow [DMS Pilot Load on a Table Subset](migrate-cutover.md#dms-pilot-load-on-a-table-subset) and record `pilot` as `verified`. When it is a Decision 9 skip (`ran` false, no `deferred_to`) or already `verified`, go to Step 1. The pilot is enforced here: the Migrate validator refuses a `complete` verdict on a DMS path while `pilot` is still deferred to Migrate, and when `mobilize-results.json` is missing or not valid JSON.

### Step 1: Create DMS Replication Task

Fill `<target-prep-mode>` from `decisions.dms.target_prep_mode` ([Decision 5](../mobilize/mobilize.md#decision-5-dms-target-table-preparation-mode)). Preloaded schema (Method B): `DO_NOTHING`, and the target tables must be empty. Method A: `DROP_AND_CREATE` (or `TRUNCATE_BEFORE_LOAD` for tables that no foreign key references, Decision 5). Never write `TRUNCATE_BEFORE_LOAD` here for a preloaded schema: it fails on tables that foreign keys reference.

```bash
aws dms create-replication-task \
  --replication-task-identifier dms-task-<project-name> \
  --source-endpoint-arn <source-endpoint-arn> \
  --target-endpoint-arn <target-endpoint-arn> \
  --replication-instance-arn <replication-instance-arn> \
  --migration-type full-load-and-cdc \
  --table-mappings '{
    "rules": [{
      "rule-type": "selection",
      "rule-id": "1",
      "rule-name": "select-public-tables",
      "object-locator": {
        "schema-name": "public",
        "table-name": "%"
      },
      "rule-action": "include"
    }, {
      "rule-type": "selection",
      "rule-id": "2",
      "rule-name": "exclude-dms-helper-tables",
      "object-locator": {
        "schema-name": "public",
        "table-name": "awsdms_%"
      },
      "rule-action": "exclude"
    }]
  }' \
  --replication-task-settings '{
    "TargetMetadata": {
      "TargetSchema": "public",
      "SupportLobs": true,
      "LobChunkSize": 64,
      "LimitedSizeLobMode": true,
      "LobMaxSize": 32768
    },
    "FullLoadSettings": {
      "TargetTablePrepMode": "<target-prep-mode>",
      "CreatePkAfterFullLoad": false,
      "MaxFullLoadSubTasks": 4
    },
    "ErrorBehavior": {
      "TableErrorPolicy": "SUSPEND_TABLE"
    },
    "ChangeProcessingTuning": {
      "BatchApplyTimeoutMin": 1
    },
    "ValidationSettings": {
      "EnableValidation": true,
      "ThreadCount": 5,
      "PartitionSize": 10000,
      "FailureMaxCount": 10000,
      "TableFailureMaxCount": 1000,
      "ValidationQueryCdcDelaySeconds": 0
    },
    "Logging": {
      "EnableLogging": true,
      "LogComponents": [{
        "Id": "TRANSFORMATION",
        "Severity": "LOGGER_SEVERITY_DEFAULT"
      }, {
        "Id": "SOURCE_UNLOAD",
        "Severity": "LOGGER_SEVERITY_DEFAULT"
      }, {
        "Id": "TARGET_LOAD",
        "Severity": "LOGGER_SEVERITY_DEFAULT"
      }]
    }
  }' \
  --tags Key=Project,Value=<project-tag> \
  --region <aws-region>
```

The second selection rule keeps DMS helper tables left in the source (`awsdms_heartbeat`, `awsdms_ddl_audit`) out of the task, because they come from DMS and not from the application. In a selection rule `%` matches zero or more characters and `_` matches a single character ([wildcards](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Tasks.CustomizingTasks.TableMapping.SelectionTransformation.Wildcards.html)), so `awsdms_%` also matches a name such as `awsdmsX1`. This exclude rule was not exercised on a live task.

### Step 2: Start the DMS Task

Wait until the task is `ready`. A new task stays `creating` for about 30 seconds (observed on DMS 3.5.4 on 2026-12-15: `creating` three times at 10 second intervals, then `ready`), and the DMS task status page lists `Ready` as the status that follows `Creating` ([Task status](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Monitoring.html#CHAP_Tasks.Status), read 2026-12-17). Starting while the task is `creating` failed with an invalid-state error. Poll `describe-replication-tasks` every 10 seconds until `Status` is `ready`, then start the task:

```bash
aws dms describe-replication-tasks --filters Name=replication-task-arn,Values=<task-arn> --query "ReplicationTasks[0].Status" --output text --region <aws-region>
aws dms start-replication-task \
  --replication-task-arn <task-arn> \
  --start-replication-task-type start-replication \
  --region <aws-region>
```

`start-replication` is the type for the first run. After a failed or partial run, do not start the task again as is. Follow [Reload after a failed or partial run](../../shared/troubleshooting.md#reload-after-a-failed-or-partial-run) and use `reload-target` at the end of those steps. If you changed an endpoint, run `test-connection` again first (see [Mobilize Step 6](../mobilize/mobilize-replication.md#step-6-test-endpoint-connections)).

### Step 3: Monitor DMS Task Progress

```bash
# Check task status
aws dms describe-replication-tasks \
  --filters Name=replication-task-arn,Values=<task-arn> \
  --query 'ReplicationTasks[0].{Status:Status,Progress:ReplicationTaskStats}' \
  --region <aws-region>

# Check table statistics
aws dms describe-table-statistics \
  --replication-task-arn <task-arn> \
  --region <aws-region>
```

CloudWatch metrics to monitor:

- `CDCLatencySource` — lag at the source
- `CDCLatencyTarget` — lag at the target
- `CDCIncomingChanges` — pending changes
- `FullLoadThroughputRowsSource` — rows/second during full load

For a task that stays in CDC for hours or days, set up a failure signal before you start the task. A task can fail with nobody watching. Without a signal, the failure shows when someone reads `describe-events` or the console. Two options:

- A DMS event subscription for the `failure` category of the task (event `DMS-EVENT-0078`, "The replication task has failed", listed in [AWS DMS event categories and event messages](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Events.html), read 2026-12-17; the page recommends EventBridge notifications for DMS 3.4.5 and later). It creates resources, so ask the user before you create the event subscription or the SNS topic, and print the delete commands with the consent text. Create it with `aws dms create-event-subscription --subscription-name <name> --sns-topic-arn <sns-topic-arn> --source-type replication-task --source-ids <task-id> --event-categories failure --enabled --tags Key=Project,Value=<project-tag> --region <aws-region>`. Delete it with `aws dms delete-event-subscription --subscription-name <name> --region <aws-region>`.
- A CloudWatch alarm on `CDCLatencySource` above a threshold the user states.

When the task is not `running`, read the slot on the source next to the task status (`active`, `wal_status` and `safe_wal_size` in `pg_replication_slots`; the query is in [Resume after an interruption](../../shared/troubleshooting.md#resume-after-an-interruption)). To read when and why a task changed state, run `aws dms describe-events --source-type replication-task --source-identifier <task-id> --region <aws-region>`.

While the task runs, the replication slot and the `awsdms_` helper tables exist on the source. DMS creates them, not the agent. See [Mobilize Step 4b](../mobilize/mobilize-replication.md#step-4b-what-dms-writes-to-the-source) for what they are and [DMS Cleanup on the Source](migrate-cutover.md#dms-cleanup-on-the-source) for removing them. When a table shows `Table error`, follow [DMS table error: exitwhy 1 / check target database logs](../../shared/troubleshooting.md#dms-table-error-exitwhy-1--check-target-database-logs) and read the target database log yourself.

### Step 4: Monitor DMS Validation

```bash
# Check validation status per table
aws dms describe-table-statistics \
  --replication-task-arn <task-arn> \
  --query 'TableStatistics[*].{Table:TableName,State:ValidationState,Pending:ValidationPendingRecords,Failed:ValidationFailedRecords,Suspended:ValidationSuspendedRecords}' \
  --region <aws-region>
```

When a table shows `Mismatched records` (or `Suspended records`), read the validation failures table on the target yourself as the first step, before you offer the user any explanation. The procedure below is the single place for the queries. The decoding steps are in [DMS validation: Mismatched records](../../shared/troubleshooting.md#dms-validation-mismatched-records).

1. Find the schema of the control tables. It is a task setting (`ControlTablesSettings.ControlSchema`). When it is empty, DMS uses the engine default, which is `public` for a PostgreSQL target ([Control table task settings](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Tasks.CustomizingTasks.TaskSettings.ControlTable.html), read 2026-10). Do not hard-code it:

   ```bash
   aws dms describe-replication-tasks --filters Name=replication-task-arn,Values=<task-arn> --query "ReplicationTasks[0].ReplicationTaskSettings" --output text --region <aws-region>
   ```

   The output is a JSON string. Read `ControlTablesSettings.ControlSchema` from it. If you cannot tell, look the tables up by name:

   ```sql
   SELECT table_schema, table_name FROM information_schema.tables WHERE table_name LIKE 'awsdms%' ORDER BY 1, 2;
   ```

2. Pick the failures table by engine version. From replication engine 3.6.1 DMS creates `awsdms_validation_failures_v2` on a PostgreSQL target, shared by all tasks that have validation on; before that it creates `awsdms_validation_failures_v1`. Look for `_v2` first, then `_v1`, in the lookup above. Use the name you find in place of `<failures-table>` in the queries below. Never drop or truncate a `_v2` table ([DMS data validation](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html), read 2026-10).

3. Read the rows. The column names are uppercase and must be quoted. `<control-schema>` is `public` unless the task sets another one, and `<failures-table>` is `awsdms_validation_failures_v2` or `awsdms_validation_failures_v1`, whichever step 2 found:

   ```sql
   SELECT "TASK_NAME", "TABLE_OWNER", "TABLE_NAME", "FAILURE_TIME", "KEY_TYPE", "KEY", "FAILURE_TYPE", "DETAILS"
   FROM <control-schema>.<failures-table> ORDER BY "FAILURE_TIME" DESC LIMIT 50;
   ```

4. Rows from an earlier run stay in this table: `reload-target` and truncating the data tables do not clear it. Tell the loads apart with a grouped summary, then compare the minutes with the start time of the current load:

   ```sql
   SELECT "TABLE_NAME", "FAILURE_TYPE", date_trunc('minute', "FAILURE_TIME") AS minute, count(*)
   FROM <control-schema>.<failures-table>
   GROUP BY "TABLE_NAME", "FAILURE_TYPE", date_trunc('minute', "FAILURE_TIME") ORDER BY minute DESC;
   ```

   Before a reload, filter by `"FAILURE_TIME"` when you read it, or delete only this task's rows with `DELETE FROM <control-schema>.<failures-table> WHERE "TASK_NAME" = '<task-external-id>'` (truncate a `_v1` table only when no other task validates against the same target; never a `_v2` table; see [Reload after a failed or partial run](../../shared/troubleshooting.md#reload-after-a-failed-or-partial-run)).

5. For errors while DMS applies CDC changes, read the second control table, which has `"TASK_NAME"`, `"TABLE_OWNER"`, `"TABLE_NAME"`, `"ERROR_TIME"`, `"STATEMENT"` and `"ERROR"`:

   ```sql
   SELECT "TASK_NAME", "TABLE_OWNER", "TABLE_NAME", "ERROR_TIME", "STATEMENT", "ERROR"
   FROM <control-schema>.awsdms_apply_exceptions ORDER BY "ERROR_TIME" DESC LIMIT 50;
   ```

`ControlSchema` is optional. Set it in the task settings (`"ControlTablesSettings": {"ControlSchema": "<control-schema>"}`) only if the user wants the control tables kept out of the application schema. The example task leaves it unset, so the default applies.

By default DMS suspends validation after 10,000 failed records (`FailureMaxCount`, documented as of 2026-12-11 on the [data validation task settings](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Tasks.CustomizingTasks.TaskSettings.DataValidation.html) page; check the current page). Resolve failures and restart validation if needed.
Record in `migrate-results.json` under `tables` (with `tables[].dms_validation` and `tables[].decoded`) and `timeline` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

If a table shows `Mismatched records`, do not act on the mismatch alone. Decode it with the key lookup and cross-check with independent counts and checksums: [DMS validation: Mismatched records](../../shared/troubleshooting.md#dms-validation-mismatched-records). For a boolean column see also [DMS validation mismatch on boolean columns](../../shared/troubleshooting.md#dms-validation-mismatch-on-boolean-columns) and [DMS Validation Mismatch on Boolean Columns](migrate-cutover.md#dms-validation-mismatch-on-boolean-columns).

### Step 5: Wait for CDC to Catch Up

Before cutover, ensure CDC lag is minimal:

- `CDCLatencyTarget` < 5 seconds (a CloudWatch metric; the command is under Monitoring Multiple Paths)
- `CDCIncomingChanges` = 0 or near 0
- All tables show `ValidationState = Validated`, or a mismatch is explained by equal independent checksums ([boolean columns](migrate-cutover.md#dms-validation-mismatch-on-boolean-columns))

Record in `migrate-results.json` under `tables`, `timeline` and `cdc_test` (the insert, update and delete round trip) (`references/shared/stage-reports.md` § Record points).

### Step 6: Proceed to Cutover

**Before proceeding**: confirm application refactoring is complete and the refactored app has been tested against Aurora on a preview/staging deployment. CDC lag being near-zero is necessary but not sufficient — do NOT announce cutover readiness until the app is also ready.

See the [Cutover Procedure](migrate-cutover.md#cutover-procedure) section below.

Best for mixed schemas where some tables suit native replication and others need DMS or offline migration.

### Strategy by Table Category

| Category | Migration Method | Reason |
| -------- | --------------- | ------ |
| Tables with PKs, standard types | Native logical replication | Preferred, lowest latency |
| Tables with PKs, needing validation | DMS with CDC + validation | Built-in row-by-row validation |
| Tables without PKs | Offline (pg_dump/pg_restore per table) | CDC requires PKs for UPDATE/DELETE |
| Large reference/lookup tables | Offline (pg_dump/pg_restore per table) | Static data, no CDC needed |
| Tables with unsupported types for DMS | Native logical replication or offline | DMS doesn't handle INET, TSVECTOR, etc. |

### Execution Order

1. **Migrate static/reference tables offline first** — these rarely change and can be loaded before cutover
2. **Start native logical replication** for the primary table set (tables with PKs, standard types)
3. **Start DMS tasks** for tables needing validation or where native replication failed
4. **Wait for all CDC streams to catch up** — replication lag near zero on all paths
5. **Migrate PK-less tables offline** during the maintenance window (just before cutover)
6. **Proceed to cutover** once all paths are synchronized

### Monitoring Multiple Paths

Monitor all active replication paths simultaneously:

```sql
-- Native replication lag (on source)
SELECT pid, application_name,
  pg_wal_lsn_diff(sent_lsn, replay_lsn) AS lag_bytes,
  pg_size_pretty(pg_wal_lsn_diff(sent_lsn, replay_lsn)) AS lag_pretty
FROM pg_stat_replication;
```

DMS CDC lag is a CloudWatch metric. `describe-replication-tasks` does not return it: on a running full-load-and-cdc task the former query on `ReplicationTaskStats` returned `{"CDCLatency": null, "Incoming": null}` (observed on DMS 3.5.4 on 2026-12-15), and the `ReplicationTaskStats` example in the DMS monitoring page lists only load progress members ([Monitoring AWS DMS tasks](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Monitoring.html), read 2026-12-17). The metrics `CDCLatencyTarget` and `CDCIncomingChanges` are in the `AWS/DMS` namespace with the dimensions `ReplicationInstanceIdentifier` and `ReplicationTaskIdentifier`. The task identifier that matched was the task's resource id, the last part of the task ARN (observed).

```bash
# DMS CDC lag (CloudWatch); run the same command with --metric-name CDCIncomingChanges for pending changes
aws cloudwatch get-metric-statistics --namespace AWS/DMS --metric-name CDCLatencyTarget \
  --dimensions Name=ReplicationInstanceIdentifier,Value=<replication-instance-id> Name=ReplicationTaskIdentifier,Value=<task-resource-id> \
  --start-time <start-time> --end-time <end-time> --period 60 --statistics Maximum --region <aws-region>
```

All paths must show near-zero lag before proceeding to cutover.

## Final Step: Migrate Report

Load `references/shared/stage-reports.md`. Evidence is recorded after each step with `record-stage-result.py`, not at the end. Write the file shape from `references/shared/schema-migrate-results.md` only when you first create `migrate-results.json`.

Set `verdict.outcome` to `complete`, `not_complete` or `rolled_back`, with a reason. Then render and validate the report pair:

```bash
python3 "<SKILL_BASE>/scripts/render-stage-report.py" --stage migrate --migration-dir "$MIGRATION_DIR"
python3 "<SKILL_BASE>/scripts/validate-stage-report.py" --stage migrate --migration-dir "$MIGRATION_DIR"
```

Also run `python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir "$MIGRATION_DIR" --skill supabase-to-aws`. When that file does not exist (a standalone `npx skills add` install carries only the skill directory), say so in the stage report; read the four DMS rules listed in `references/phases/mobilize/mobilize.md` § Record the DMS decisions by hand.

Set `phases.migrate` to `completed` only after `migrate-results.json` is written, `migrate-report.html` and `migrate-report.md` are rendered and validated, and the user has seen the report summary.

Resume rule: if `migrate-report.html` exists while `phases.migrate` is `in_progress`, run the validator again and show the gate again.

A `not_complete` or `rolled_back` verdict does not allow `completed`. Pending source cleanup rows stay visible in the report and do not block a `complete` verdict, and neither do `incidents` rows. Any other `failed` row blocks a `complete` verdict: use `not_complete`, or fix it and record the recovery. An offline or native replication run still writes this report: the DMS validation and CDC rows read "Not applicable", and skipped checks carry the `not checked` status with a reason.
