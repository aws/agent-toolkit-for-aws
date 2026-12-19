> Part 2 of 2 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

## Application Code Refactoring & Testing

**MANDATORY CHECKPOINT — Before modifying any application code:**

1. Create a migration branch: `git checkout -b migration/aurora-refactor`
2. Read `references/shared/feature-mapping-app-refactor.md` → "Application Code Refactoring" and `references/shared/feature-mapping-vercel-dms-cost.md` → "Vercel + Aurora Connectivity" sections for the correct driver choice and patterns
3. Only then begin modifying files on the migration branch

This section applies if the Assess phase identified that the application requires code refactoring (platform SDK → standard PostgreSQL driver). If the app only needs a connection string update, skip to the [Cutover Procedure](#cutover-procedure).

Read `references/shared/feature-mapping-app-refactor.md` → "Application Code Refactoring — Supabase SDK to Direct PostgreSQL Connection" (driver selection, pattern mapping table, server actions refactoring pattern) and → "Vercel + Aurora Connectivity" (OIDC setup, Data API client implementation).

### Step 1: Finalize Refactoring on Migration Branch

1. Ensure the migration branch (e.g., `aurora-migration`) is up to date with main
2. The agent reads the existing application code to understand the data layer
3. The agent generates refactored code replacing platform SDK calls with standard PostgreSQL queries:
   - Replace SDK client initialization with a PostgreSQL connection pool
   - Convert all read queries (selects, filters, joins) to SQL or ORM equivalents
   - Convert all write operations (inserts, updates, deletes) to SQL or ORM equivalents
   - Update error handling for PostgreSQL-specific error codes
   - Remove platform SDK dependencies from package.json / requirements.txt
4. The user reviews the generated code before accepting

For detailed refactoring guidance, patterns, and examples, refer to the platform-specific reference file (e.g., `references/shared/feature-mapping-platform.md`).

### Step 2: Deploy Migration Branch to Preview/Staging

Deploy the refactored branch to a non-production environment pointing at Aurora:

- **Vercel/Netlify**: Push the branch. These platforms usually create a preview deployment from it, but that depends on the project settings and plan, so check the platform's current documentation and confirm in its dashboard. Set Aurora env vars (e.g., `DATABASE_URL`) on the preview deployment only. On Vercel, push the branch before you add branch-scoped variables, then trigger a new build so the values take effect ([Preview Deployment with the Vercel CLI](../../shared/feature-mapping-vercel-dms-cost.md#preview-deployment-with-the-vercel-cli-observed-on-one-run-cli-6500)).
- **EC2/ECS**: Deploy to a staging environment with Aurora connection string in env vars.
- **Lambda**: Deploy a separate stack with Aurora connection string.

Production continues running against the old database on the main branch — no impact.

### Step 3: Test the Refactored Application

- Verify all CRUD operations work against Aurora
- Test edge cases: empty results, large datasets, concurrent writes
- Verify error handling (connection failures, constraint violations)
- Run any existing automated tests against the preview deployment
- Perform manual smoke testing of critical user flows
- Compare behavior with the production app to confirm parity
- Check application logs for unexpected errors or warnings

**Do NOT merge to main until data migration and validation are complete and cutover is ready.**
Record in `migrate-results.json` under `application` (`references/shared/stage-reports.md` § Record points).

## Cutover Procedure

**MANDATORY GATE — Do NOT proceed to cutover unless ALL of the following are true:**

If the application requires code refactoring (Supabase SDK → direct PostgreSQL):

- [ ] Migration branch (`migration/aurora-refactor`) exists with refactored code
- [ ] Refactored app deployed to preview/staging environment pointing at Aurora
- [ ] All CRUD operations verified working against Aurora on preview deployment
- [ ] Application logs show no errors on preview deployment

If the application only needs a connection string update:

- [ ] New connection string tested locally or on staging against Aurora

**Do NOT announce "ready for cutover" until the app refactoring and preview testing above are complete.** Data replication being ready is necessary but not sufficient.

### Pre-Cutover Validation

Before starting the cutover window:

- [ ] All replication paths show lag < 1 MB (native) or < 5 seconds (DMS)
- [ ] DMS validation shows all tables as `Validated`, or a mismatch is explained by equal independent checksums ([boolean columns](#dms-validation-mismatch-on-boolean-columns)) (if using DMS)
- [ ] Row counts match between source and target for key tables
- [ ] Rollback strategy selected and infrastructure provisioned (e.g., fall forward replica A' if using Strategy 2)
- [ ] Application maintenance page or feature flag is ready
- [ ] Rollback plan is documented and reviewed
- [ ] Team is available for the cutover window

Record in `migrate-results.json` under `cutover.steps` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### Reset Sequences on Target

Native logical replication does not replicate sequence values. Generate reset commands before cutover (run these on the target, see `references/shared/database-operations.md` → "Reset Sequences After Migration" for the full query):

### Cutover Steps

Execute these steps in order during the maintenance window:

**Step 1: Enable application maintenance mode:**

Stop all writes to the source database. Redirect users to a maintenance page or enable a feature flag.

**Step 2: Wait for final replication catch-up:**

```sql
-- Native replication: confirm lag is zero
SELECT pid, application_name,
  pg_wal_lsn_diff(sent_lsn, replay_lsn) AS lag_bytes
FROM pg_stat_replication;
```

For DMS, confirm `CDCLatencyTarget` = 0 and `CDCIncomingChanges` = 0.

**Step 3: Stop replication:**

For native logical replication:

```sql
-- On target: disable subscription
ALTER SUBSCRIPTION migration_sub DISABLE;

-- On target: drop subscription
DROP SUBSCRIPTION migration_sub;

-- On source: drop publication
DROP PUBLICATION source_to_target;

-- On source: drop replication slot (if not auto-dropped)
SELECT pg_drop_replication_slot('migration_slot');
```

For DMS:

```bash
aws dms stop-replication-task \
  --replication-task-arn <task-arn> \
  --region <aws-region>
```

Wait until `describe-replication-tasks` shows `stopped` (about 1 to 2 minutes in observed runs) before you point the application at the target, so the application and DMS never write the target at the same time. After the stabilization period, delete the task and remove the slot and helper tables from the source: [DMS Cleanup on the Source](#dms-cleanup-on-the-source).

**Step 4: Reset sequences on target:**

Run the sequence reset commands generated above. Leave out sequences that belong to DMS helper tables (names starting `awsdms_`, for example the ones behind `awsdms_heartbeat` and `awsdms_ddl_audit`): they are not application sequences.

**Step 5: Run final validation:**

```sql
-- Exact row counts (read-only, one count(*) per table). Run on both source and target, then compare per table.
SELECT table_schema, table_name,
  (xpath('/row/c/text()',
         query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text::bigint AS exact_rows
FROM information_schema.tables
WHERE table_type = 'BASE TABLE' AND table_schema = 'public'
  AND table_name NOT LIKE 'awsdms\_%'
ORDER BY table_schema, table_name;
```

Row-count estimates from the statistics views are not valid for validation: a table that was never analyzed reports 0 even when it is full. Compare exact counts only. Differences should be zero or explainable (e.g., platform-specific tables excluded from migration).

**Step 6: Gather fresh statistics on target:**

```sql
ANALYZE VERBOSE;
```

**Step 7: Switch application to Aurora:**

Execute the cutover strategy chosen in Decision 5:

**Option A: Rolling deployment** — promote the migration branch preview deployment to production. Assign production domain to the preview URL or use traffic splitting. Once healthy, merge to main:

```bash
git checkout main
git merge aurora-migration
```

**Option B: Merge and deploy** — merge migration branch to main, triggering a production deploy:

```bash
git checkout main
git merge aurora-migration
```

**Option C: Connection string only** — update DATABASE_URL / Secrets Manager entry to point at Aurora writer endpoint. Restart app.

**Step 8: Verify application is working:**

- Test critical application flows (login, read, write, search)
- Monitor error rates and latency
- Check database connections are established
- Verify no errors in application logs

After each cutover step, record it in `migrate-results.json` under `cutover.steps` (`references/shared/stage-reports.md` § Record points).

### Post-Cutover Monitoring

For post-cutover monitoring metrics, see `references/shared/strategy-reference.md` → "Post-Cutover" checklist.
Record in `migrate-results.json` under `stabilization` (`references/shared/stage-reports.md` § Record points).

## Rollback Procedure

Choose a rollback strategy based on your migration complexity and risk tolerance. These strategies are based on [AWS guidance for rolling back from a migration with DMS](https://aws.amazon.com/blogs/database/rolling-back-from-a-migration-with-aws-dms/).

### Strategy 1: Basic Fallback (Simplest)

Point the application back to the original source database. Any transactions written to Aurora after cutover are lost.

Appropriate when:

- The application was on Aurora for a very short time (minutes)
- Few or no write transactions occurred on Aurora post-cutover
- You can tolerate losing transactions written to Aurora after cutover
- The source database is still intact and accessible

Steps:

1. Revert the application to the source database:
   - **If rolling deployment (Option A)**: Re-promote the original production deployment, or revert the domain assignment
   - **If merge and deploy (Option B)**: Revert the merge commit on main (`git revert -m 1 <merge-commit>`) and redeploy
   - **If connection string only (Option C)**: Revert the connection string to the source endpoint
2. Disable maintenance mode
3. Verify the application is working against the source
4. Investigate the issue before attempting cutover again

### Strategy 2: Fall Forward (Recommended for Production)

Instead of rolling back to the original source (A), roll forward to a replica of the source (A') that has been kept in sync with Aurora (B) via a reverse replication stream: A → B → A'.

This is the preferred strategy because A' contains all transactions written to Aurora after cutover — no data loss.

Setup (before cutover):

1. Create a replica of the source database (A') on RDS/Aurora or EC2
2. Set up a DMS replication task from Aurora (B) to A': `B → A'`
3. Test the B → A' replication stream thoroughly before cutover
4. At cutover, stop the A → B replication but keep B → A' running

```
Before cutover:  Source (A) --DMS--> Aurora (B) --DMS--> Replica (A')
After cutover:   App --> Aurora (B) --DMS--> Replica (A')
Rollback:        App --> Replica (A')  [all DMS tasks stopped]
```

Rollback steps:

1. Stop all DMS replication tasks
2. Point the application to A' (which has all data including post-cutover transactions)
3. Verify the application is working against A'
4. A' becomes the new source of truth

This approach requires provisioning A' and the B → A' replication task before cutover, but provides the safest rollback path.

### Strategy 3: Dual Write (For Phased or Partitioned Migrations)

Modify the application to write to both the source and Aurora simultaneously. Rollback is straightforward — stop writing to Aurora.

Appropriate when:

- Migrating a multi-tenant system one tenant at a time
- Data is partitioned and you want to migrate incrementally
- Other strategies don't fit your architecture

Trade-offs:

- Requires application code changes to support dual writes
- More complex to implement and test
- Adds latency to write operations
- Must handle write failures to one target gracefully (e.g., async writes to the secondary)

```
During migration:  App --writes--> Source (A) + Aurora (B)
                   DMS keeps B in sync until dual write is enabled
Rollback:          App stops writing to B, continues with A only
```

### Strategy 4: DMS Bidirectional Replication (When Fall Forward Is Not Possible)

Use DMS bidirectional replication to keep the source and Aurora in sync in both directions after cutover. Rollback means pointing back to the source, which has been kept up to date.

Appropriate when:

- Creating a fall forward replica (A') is not practical
- The source database is part of a complex multi-writer or interdependent system

Caution:

- The reverse replication stream (B → A) cannot be fully tested until after cutover
- To mitigate this risk, create a test copy of the source and validate the B → test-A replication task before cutover
- Bidirectional replication requires loop-back prevention (DMS handles this)

```
After cutover:  App --> Aurora (B) --DMS bidirectional--> Source (A)
Rollback:       App --> Source (A)  [DMS tasks stopped, B deprecated]
```

### Choosing a Rollback Strategy

| Strategy | Data Loss Risk | Complexity | Best For |
| -------- | ------------- | ---------- | -------- |
| Basic fallback | High (post-cutover writes lost) | Low | Quick rollback within minutes, few writes |
| Fall forward | None | Medium | Production migrations (recommended) |
| Dual write | None | High | Phased/partitioned migrations |
| Bidirectional replication | None (if working) | High | Complex interdependent systems |

For most single-database migrations, start with basic fallback as the minimum plan and implement fall forward if the database is production-critical.
Record in `migrate-results.json` under `rollback` (`references/shared/stage-reports.md` § Record points).

## DMS Pilot Load on a Table Subset

Run this before `migrate.md` Path 3, Step 1, when `pilot` in `mobilize-results.json` is deferred to Migrate.

1. Pick 3 to 5 tables with the selection list in `references/phases/mobilize/mobilize-replication.md` § Pilot Table Selection. Ask the user to agree to the list.
2. Create a separate pilot task with the Step 1 command, `--migration-type full-load`, and one selection rule per pilot table (`rule-action` `include`, `table-name` set to that table) instead of the `%` rule. Give it its own `--replication-task-identifier` (`dms-pilot-<project-name>`). Ask for the user's consent before the create call and print the delete command with it: `aws dms delete-replication-task --replication-task-arn <pilot-task-arn> --region <aws-region>`. After the create call, record the task as a resource with that delete command:

   ```bash
   python3 "<SKILL_BASE>/scripts/record-stage-result.py" --migration-dir "$MIGRATION_DIR" --stage mobilize --append resources '{"type":"dms-replication-task","name":"dms-pilot-<project-name>","purpose":"Pilot load on a table subset","delete_command":"aws dms delete-replication-task --replication-task-arn <pilot-task-arn> --region <aws-region>","state":"created","status":"verified","source":"aws dms describe-replication-tasks"}'
   ```

3. Start the pilot task as in Step 2 and wait for the full load to finish. Compare exact row counts for each pilot table on both databases with the queries in `mobilize-replication.md` § Pilot Validation Queries. Write down the load duration for the window estimate in Decision 6.
4. Empty the pilot tables on the target before the full task when `decisions.dms.target_prep_mode` is `DO_NOTHING`, because that mode needs empty target tables. Use one statement that lists every pilot table, because separate `TRUNCATE` commands fail on a table that a foreign key references (Decision 5 in `mobilize.md`): `TRUNCATE TABLE <schema>.<pilot_table_1>, <schema>.<pilot_table_2> CASCADE;`. `CASCADE` also empties any table that references a pilot table; those tables hold no rows at this point. Ask the user before you run it and before you delete the pilot task, then update the pilot task resource to `deleted` once it is removed. This pilot sequence is documented here and was not exercised end to end in the runs behind this skill.
5. Record the result with the real scope, tables and duration (the values below are examples), and render the Mobilize report again:

   ```bash
   python3 "<SKILL_BASE>/scripts/record-stage-result.py" --migration-dir "$MIGRATION_DIR" --stage mobilize --set pilot '{"ran":true,"scope":"Pilot subset, full load","tables":["app_table_1"],"duration_seconds":42,"status":"verified","source":"DMS task statistics and row counts on both databases"}'
   python3 "<SKILL_BASE>/scripts/render-stage-report.py" --stage mobilize --migration-dir "$MIGRATION_DIR"
   ```

   When a pilot table does not match, record the pilot as `failed` with the detail, stop, and fix the cause before Step 1.

## Offline Validation (Non-DMS Paths)

For migrations using pg_dump/pg_restore or native logical replication (which don't have built-in validation), use these validation approaches.

### Validation Strategy by Database Size

| Database Size | Validation Approach |
| ------------- | ------------------- |
| < 10 GB | Row counts + spot-check sample rows |
| 10–100 GB | Row counts + sample checksums on key tables |
| > 100 GB | DMS validation-only task (continuous, row-by-row) |

### Row Count Validation

Run on both source and target, then compare per table:

```sql
-- Exact row counts (read-only, one count(*) per table). Run on both source and target, then compare per table.
SELECT table_schema, table_name,
  (xpath('/row/c/text()',
         query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text::bigint AS exact_rows
FROM information_schema.tables
WHERE table_type = 'BASE TABLE' AND table_schema = 'public'
  AND table_name NOT LIKE 'awsdms\_%'
ORDER BY table_schema, table_name;
```

Row-count estimates from the statistics views are not valid for validation: a table that was never analyzed reports 0 even when it is full. Compare exact counts only. If `query_to_xml` is not allowed, run `SELECT count(*) FROM public.<table>` once for each table on both sides.

### Sample Checksum Validation

For medium-sized databases, compare checksums on a sample of rows:

```sql
-- Checksum a sample of rows from a table (run on both source and target)
SELECT md5(string_agg(t::text, ',' ORDER BY <primary_key_column>))
FROM (
  SELECT * FROM public.<table_name>
  ORDER BY <primary_key_column>
  LIMIT 1000
) t;
```

Replace `<primary_key_column>` and `<table_name>` for each table being validated.

### DMS Validation-Only Task

For large databases (> 100 GB), create a DMS task that only validates — no data migration:

```bash
aws dms create-replication-task \
  --replication-task-identifier dms-validate-only-<project-name> \
  --source-endpoint-arn <source-endpoint-arn> \
  --target-endpoint-arn <target-endpoint-arn> \
  --replication-instance-arn <replication-instance-arn> \
  --migration-type full-load \
  --table-mappings '{
    "rules": [{
      "rule-type": "selection",
      "rule-id": "1",
      "rule-name": "select-public-tables",
      "object-locator": { "schema-name": "public", "table-name": "%" },
      "rule-action": "include"
    }]
  }' \
  --replication-task-settings '{
    "FullLoadSettings": {
      "TargetTablePrepMode": "DO_NOTHING"
    },
    "ValidationSettings": {
      "EnableValidation": true,
      "ThreadCount": 5,
      "PartitionSize": 10000,
      "FailureMaxCount": 10000
    }
  }' \
  --region <aws-region>
```

Key settings:

- `TargetTablePrepMode: DO_NOTHING` — don't modify target data, just validate
- `EnableValidation: true` — run row-by-row comparison
- Check results in the validation failures table on the target (query and caveats: [migrate.md Path 3 Step 4](migrate.md#step-4-monitor-dms-validation))

## Deliverables

- Data migration completed via chosen path (offline, native replication, DMS, or hybrid)
- Data validation completed (row counts, checksums, or DMS validation)
- Refactored application code tested against Aurora in preview/staging (if platform SDK refactoring was needed)
- Application cutover completed — pointing to target database
- Refactored application code merged to main (if platform SDK refactoring was needed)
- Post-cutover monitoring active for 24–48 hours
- Rollback procedure documented and tested
- Migration runbook updated with actual timings and any issues encountered
- Source database decommissioning plan (after stabilization period)

## Post-Migration Activities

### Immediate (0–7 Days)

- Hypercare support: dedicated team monitoring for issues
- Monitor error rates, latency, CPU, memory, connections, I/O
- Performance tuning: identify and fix slow queries on the new target
- Resolve any data discrepancies found during monitoring
- Validate backup and restore procedures on Aurora
- Test failover scenarios (manual failover to read replica and back)
- Update operational documentation with Aurora-specific procedures

### Short-Term (1–4 Weeks)

- Right-size Aurora instance based on actual production metrics
- Optimize parameter groups (shared_buffers, work_mem, effective_cache_size)
- Implement read replicas if read-heavy workload warrants it
- Configure RDS Proxy if connection pooling is needed
- Fine-tune monitoring thresholds and alerting rules
- Conduct lessons-learned session with the migration team
- Archive migration artifacts (runbooks, validation reports, DMS logs)

### Source Decommissioning

After the stabilization period (typically 2–4 weeks of stable operation on Aurora):

- Verify no applications are still connecting to the source database
- Confirm no orphaned replication slots on the source (`SELECT * FROM pg_replication_slots;`)
- Stop and delete DMS replication tasks and resources, then remove the slot and the `awsdms_` helper tables from the source ([DMS Cleanup on the Source](#dms-cleanup-on-the-source))
- Take a final backup/snapshot of the source database for archival
- Decommission the source database instance
- Update architecture diagrams and CMDB records

### DMS Cleanup on the Source

DMS writes helper objects to the source and holds a replication slot while the task exists ([Mobilize Step 4b](../mobilize/mobilize-replication.md#step-4b-what-dms-writes-to-the-source)). Remove the ones this run created after the stabilization period, in this order. Anything the pre-start check in `migrate.md` (Path 3, "Before Step 1: Check the Source") found on the source before the task existed stays, unless the user agrees to drop it:

1. Stop the task and wait for `stopped`, then delete it (`aws dms delete-replication-task --replication-task-arn <task-arn>`). When the pilot load ran, also delete the pilot task `dms-pilot-<project-name>` (the delete command is in its `resources` row) if it still exists. Ask first.
2. Find the slot with a read-only query. `active` is false once the task is stopped:

   ```sql
   select slot_name, active from pg_replication_slots;
   ```

3. The user runs the source-side commands (the agent does not write to the source). Use the slot name from step 2 and the schema the helper objects live in. `<schema>` is the value of `HeartbeatSchema` and `DdlArtifactsSchema` on the source endpoint, and `public` when they are not set. Drop the event trigger before the audit table it writes to, in the order the [DMS documentation for removing its artifacts from a PostgreSQL source](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Source.PostgreSQL.html) gives:

   ```sql
   select pg_drop_replication_slot('<slot>');
   drop event trigger if exists awsdms_intercept_ddl;
   drop function if exists <schema>.awsdms_intercept_ddl();
   drop table if exists <schema>.awsdms_heartbeat, <schema>.awsdms_ddl_audit;
   ```

   Objects that `objects.dms_artifacts`, `objects.dms_artifact_functions` or `objects.dms_artifact_event_triggers` in `source-inventory.json` list were on the source before this run. Drop them only when the user agrees, and say that they pre-date the run.
   If the audit table is dropped while the event trigger still exists, DDL on the source fails (on a Supabase project that includes the platform's own migrations) until the trigger is dropped. Do not drop the schema itself: it can hold application tables. Check what is left with `select evtname from pg_event_trigger where evtname like 'awsdms\_%';` and `select n.nspname, p.proname from pg_proc p join pg_namespace n on n.oid = p.pronamespace where p.proname like 'awsdms\_%';`, and drop anything they return in the same order (trigger, function, table).
4. Verify with read-only queries: `pg_replication_slots` no longer lists the task's slot, the event trigger is gone, and no `awsdms_` tables remain:

   ```sql
   select to_regclass('<schema>.awsdms_heartbeat')::text as heartbeat, to_regclass('<schema>.awsdms_ddl_audit')::text as ddl_audit;
   select table_schema, table_name from information_schema.tables where table_name like 'awsdms\_%';
   select evtname from pg_event_trigger where evtname like 'awsdms\_%';
   ```

   The Data API returned `UnsupportedResultException` for a `regclass` column (observed through `aws rds-data execute-statement` on Aurora PostgreSQL 17.11 on 2026-12-17), so the first statement casts it to text. Do the same in any other query you send through the Data API.

   Both `to_regclass` values are null and the second and third queries return no rows.

Do this before you decommission the source. An unused slot keeps WAL on the source.
Record each item in `migrate-results.json` under `source_cleanup` (`references/shared/stage-reports.md` § Record points).

## Common Challenges & Solutions

### High Replication Lag

- Increase DMS replication instance size (or use DMS Serverless with higher DCU)
- Optimize long-running transactions on the source (large transactions generate more WAL)
- Batch large data changes into smaller transactions
- For native replication: check `max_wal_senders` and network throughput

### Tables Without Primary Keys

- CDC performance is severely degraded for tables without a primary key. DMS can replicate UPDATEs/DELETEs if `REPLICA IDENTITY FULL` is set on the table, but this generates significantly more WAL and is not recommended for high-throughput tables
- Preferred solutions: (1) add a primary key, (2) migrate these tables offline during cutover (pg_dump/pg_restore per table), or (3) set `REPLICA IDENTITY FULL` only for low-throughput tables
- Long-term: add primary keys or unique constraints to these tables post-migration

### ENUM Types Not Migrating (DMS)

- DMS does not migrate PostgreSQL ENUM types
- Solution: create ENUM types manually on the target before starting the DMS task
- Extract ENUMs from source: `SELECT typname, enumlabel FROM pg_enum JOIN pg_type ON pg_enum.enumtypid = pg_type.oid ORDER BY typname, enumsortorder;`

### Performance Differences After Migration

- Run `ANALYZE VERBOSE;` to ensure the query planner has fresh statistics
- Compare execution plans (`EXPLAIN ANALYZE`) for key queries between source and target
- Adjust Aurora parameter group settings (work_mem, effective_cache_size, random_page_cost)
- Check for missing indexes (queries that were fast on source but slow on target)

### SSL/TLS Certificate Issues

- Aurora PostgreSQL 17 and later enforce SSL by default (`rds.force_ssl` is 1). On 16 and older it defaults to 0, so set it to 1
- Download the RDS CA certificate bundle and update application connection strings to `sslmode=verify-full` with `sslrootcert` set to the bundle path (`references/shared/prerequisites-and-connectivity.md` → "TLS to Aurora: `verify-full` is the default")
- `sslmode=require` is a short-term fallback only: it encrypts and does not verify the server. Record it and switch before the stabilization period ends

### Extension Compatibility

- Verify all source extensions are available on Aurora/RDS before migration
- Use AWS Knowledge MCP `search_documentation` to check extension support
- If an extension is not available, find an alternative or implement the functionality in the application layer

### Foreign Key Handling for DMS Full Load

DMS loads each table one at a time during full load, but table order is not guaranteed. Foreign key constraints can cause failures if child rows arrive before parent rows. For a schema that was preloaded on the target, two settings apply together ([Decision 5](../mobilize/mobilize.md#decision-5-dms-target-table-preparation-mode) for the prep mode, [Decision 6](../mobilize/mobilize.md#decision-6-foreign-key-handling-for-dms-full-load-reference) for the bypass):

1. **Set `session_replication_role = 'replica'`** on the target (via DMS endpoint ECA `AfterConnectScript` or directly on Aurora) to deactivate FK checks and user triggers during the DMS session. When set via `AfterConnectScript`, this applies to both full load and CDC phases within the DMS session. Remove the `AfterConnectScript` only after migration cutover is complete and the application is writing directly to Aurora. See `references/phases/mobilize/mobilize.md` → Decision 8 for trigger timing details.
2. **Set `TargetTablePrepMode: DO_NOTHING`** in the DMS task, on an empty target, to avoid DROP/TRUNCATE failures caused by PostgreSQL's FK failsafe mechanism.

For reload scenarios where `TRUNCATE` or `DROP` fails due to FK dependencies, use `TRUNCATE ... CASCADE` — but you MUST reload ALL cascaded tables, not just the one you truncated.

See `references/shared/troubleshooting.md` → "DMS Full Load + CDC Foreign Key Handling" and "DMS Truncate/Drop Cascade for Reload Scenarios" for detailed resolution steps, verification queries, and the full procedure.

### DMS Log Analysis

DMS task logs are in CloudWatch under the log group `dms-tasks-<replication-instance-id>` (stream `dms-task-<task-external-id>`). Key log signatures:

- `]E:` — Error messages (critical, usually cause task failure)
- `]W:` — Warning messages (data issues, task continues)
- `]I:` — Informational (normal operation)

Quick error search:

```bash
aws logs filter-log-events \
  --log-group-name dms-tasks-<replication-instance-id> \
  --filter-pattern "]E:" \
  --region <region> \
  --query "events[*].message" --output text
```

When the message says `Please check target database logs for more information`, read the Aurora PostgreSQL error log yourself: see `references/shared/troubleshooting.md` → "DMS table error: exitwhy 1 / check target database logs". Aurora logs appear in CloudWatch Logs under `/aws/rds/cluster/<cluster-id>/postgresql` only when the `postgresql` log export is on.

See `references/shared/troubleshooting.md` → "Reading DMS Task Logs" for the full troubleshooting workflow, common error patterns, and resolution steps.

### DMS Validation Mismatch on Boolean Columns

Observed on one run: with validation on, a table with a boolean column ended as `Mismatched records` while the data was identical. The failure rows were `RECORD_DIFF`. Decoded through the key, `"DETAILS"` held the same value in two representations: `'\u0001'` against `'1'` where the target value was true, and `'<null>'` against `'0'` where it was false (a NUL byte prints as `<null>`). The `md5(t::text)` of every failed key was identical on both sides, and exact row counts and `md5(string_agg(x::text, ',' ORDER BY pk))` checksums were equal on every table, with the session time zone set to UTC on both sides. A task built by hand earlier showed the same.

Rules:

1. Never act on a validation mismatch alone. Read the failures table first and decode it with the key lookup: [DMS validation: Mismatched records](../../shared/troubleshooting.md#dms-validation-mismatched-records). The queries are in [migrate.md Path 3 Step 4](migrate.md#step-4-monitor-dms-validation).
2. Fetch the failed rows by `"KEY"` on both sides with an independent query (`md5(t::text)` per row), and run the counts-and-checksums comparison from the post-copy checklist in `migrate-small-copy.md`. Equal checksums are the deciding evidence. Do not rely on the order of the two entries in `"DETAILS"`: the AWS page does not say which entry is the source.
3. If only the representation differs and the checksums match, record it as a validation representation difference and continue. If values differ, treat it as data loss and stop.
4. Keep validation on. Do not suppress it.

Not claimed: the cause of the representation difference inside DMS was not determined, moving the settings between the extra connection attribute string and `PostgreSQLSettings` did not change the outcome, and this is not claimed to be a DMS defect. The same entry for troubleshooting: `references/shared/troubleshooting.md` → "DMS validation mismatch on boolean columns".

### CDC Probe Table

A CDC round trip needs rows the application does not use. Use a probe table that exists on both sides before the task starts:

1. Names and columns. `public.cdc_probe` with `id integer primary key`, `flag boolean not null default false` and `note text`. The primary key is needed so that UPDATE and DELETE apply on a DMS CDC task ([PostgreSQL source](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Source.PostgreSQL.html), read 2026-12-17). The boolean column also exercises the boolean mapping. Do not start the name with `awsdms_`: the task and the parity checks leave those names out.
2. Create it on BOTH sides before the task starts, so it is part of the full load and of the task selection. With a preloaded target (Method B, `DO_NOTHING`) a table that exists only on the source is not created on the target, and a table created on the source after the task started is a DDL change that the task has to capture.

   ```sql
   create table public.cdc_probe (id integer primary key, flag boolean not null default false, note text);
   alter table public.cdc_probe enable row level security;
   ```

3. Row level security is on and no policy exists, so the API roles of a Supabase `public` table get no access to the probe table. The table owner ignores row security unless `FORCE ROW LEVEL SECURITY` is set ([PostgreSQL: Row security policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), read 2026-12-17), so the DMS user is not blocked.
4. The source write needs the user's approval, because the agent does not write to the source. Show the three statements (`insert`, `update ... set flag = not flag`, `delete`), let the user run them one at a time, read the target after each one, and record the three steps under `cdc_test.steps` (`references/shared/schema-migrate-results.md`).
5. At the end, drop the table on both sides with the user's approval (`drop table public.cdc_probe;`), after the cutover steps that need it.
6. Not claimed: this recipe is not recorded as verified end to end. Record `cdc_test` as `verified` only when the three operations ran in the user's own run. Otherwise record `not verified live` with the reason.

### Cutover Rehearsal on a DMS-Loaded Target (observed on one run)

A rehearsal on a DMS-loaded target completed every step below on one run. It is an observation, not a guarantee, and it does not change the status in the [route status table](../../shared/prerequisites-and-connectivity.md): the full-load test behind that table did not cover CDC, and the CDC step here is not recorded there as a verification.

1. CDC round trip on the source: inserts, then updates, then deletes on a probe row set. Updates arrived only after `resume-processing`, because the task had stopped once with an out-of-memory `FATAL_ERROR` at its first CDC events (the instance had about 1 GB free memory; the cause was not determined). Check the task status before you conclude that CDC applied nothing.
2. Counts and `md5` checksums were equal on all tables between source and target after the probe rows were deleted.
3. Sequence check: the only sequences in the source `public` schema belonged to DMS helper tables, and the application tables used uuid keys, so the reset was a no-op. Exclude `awsdms_` sequences from the reset list.
4. Stop the DMS task (it stayed `stopping` for about 1 minute) before pointing the application at the target.
5. Switch: change one environment variable (the database name) and restart. Read pages returned the same sizes as before, writes passed, a CHECK constraint violation came back as an error, and counts and checksums were unchanged afterwards.
6. Rollback: point the application back at the original database and restart. Reads returned the expected pages.

Pitfall: a verification script must read the same database the application writes to. A script fixed on another database reported a false failure while the application had written a row to the new database, and that row then needed a manual delete.

Record a rehearsal in `migrate-results.json` under `cdc_test`, `cutover.steps` and `rollback` (`references/shared/stage-reports.md` § Record points).

Not covered by the rehearsal: a real write stop on the source, the stabilization period, merging the migration branch, a DNS or domain switch, and any hosted deployment.

## Success Criteria

- All tables migrated with zero data loss
- Row counts and object counts match between source and target
- Application functionality validated (including refactored code if applicable)
- Performance meets or exceeds source baseline (P50, P95, P99 latency)
- Downtime within the approved maintenance window
- No critical errors in application logs for 24–48 hours post-cutover
- Monitoring and alerting operational on the target
- Rollback plan tested (even if not executed)

## Timeline

- Single database (< 100 GB): 1–2 weeks (including validation and stabilization)
- Single database (100 GB–1 TB): 2–4 weeks
- Multi-database portfolio: 8–24 weeks (using wave-based approach)

## Best Practices

- Always use private connectivity — no public database endpoints
- Test the full migration path in a non-production environment first
- Validate data integrity at every step (after full load, during CDC, after cutover)
- Keep replication lag under 5 seconds (DMS) or 1 MB (native) before cutover
- Use AWS Secrets Manager for all database credentials
- Enable SSL/TLS for all connections
- Monitor replication continuously — don't start cutover without confirming lag is near zero
- Have the rollback plan ready and rehearsed before cutover
- Document everything: timings, issues, resolutions, deviations from the runbook
- Communicate proactively with stakeholders before, during, and after cutover
