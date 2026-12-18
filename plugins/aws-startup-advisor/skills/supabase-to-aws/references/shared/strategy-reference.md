# Migration Strategy Reference — Supabase to Aurora PostgreSQL

Quick-reference guide for migration approach selection, validation strategy, step-by-step flow summaries, and cutover planning. Use this as a decision-making companion alongside the detailed phase files (01–04).

## Migration Context Template

Capture these details before starting any migration:

```
Source:      Supabase (<plan>) — <project-ref> — PG <version> — <size>
Target:      Aurora PostgreSQL <version> — <cluster-id> — <region>
Database:    <database-name>
Path:        <offline | native-replication | dms | hybrid>
Supabase Features: <RLS | Auth | Storage | Realtime | Edge Functions | PostgREST>
Validation:  <spot-check | checksums | dms-online>
Application: <framework> on <hosting>
```

## Approach Comparison

| Approach | Best For | Downtime | Tools |
| -------- | -------- | -------- | ----- |
| pg_dump/pg_restore | < 100 GB, simple schemas, non-production | Hours (full downtime) | pg_dump, pg_restore |
| Native Logical Replication (preferred) | Production, zero-downtime, tables with PKs | Minutes (cutover only) | Built-in PG 10+ logical replication |
| AWS DMS with CDC (fallback) | Tables where native replication fails, need validation | Minutes (cutover only) | AWS DMS (serverless), Secrets Manager |
| Hybrid (native + DMS + offline) | Mixed schemas, some tables without PKs | Minutes (cutover) + brief window for PK-less tables | All of the above |

## Approach Decision Tree

```
Is downtime acceptable?
├── YES → Offline (pg_dump/pg_restore)
│         Simple, reliable, works for any schema
│         Best for: < 100 GB or non-production
│
└── NO → Online (CDC) required
          │
          Do all tables have primary keys?
          ├── YES → Try Native Logical Replication first
          │         If any table fails → use DMS for that table (hybrid)
          │
          └── NO → Hybrid approach:
                   ├── Tables WITH PKs → Native Replication or DMS
                   └── Tables WITHOUT PKs → Offline (pg_dump per table)
```

**Rule of thumb for online migration path selection (connectivity facts are in `references/shared/prerequisites-and-connectivity.md` → "Connectivity Routes: Facts"; the user chooses the route):**

- **Source has IPv4** (A record resolves) → Native PostgreSQL logical replication applies, and so does DMS with CDC on a private instance behind a NAT gateway (Route C, `--no-publicly-accessible`). Present the facts of both and record the user's choice. See "DMS Replication Instance — Network Configuration"
- **Source is IPv6-only** (only AAAA record) → The routes that apply are DMS with CDC in dual-stack mode with a public instance (Route A, `--network-type DUAL`, after the user agrees to the public address), DMS with a private instance and a relay (Route B2), native replication through a relay or from a publicly accessible writer, and Route C after the IPv4 add-on is on. Steps: `references/shared/prerequisites-and-connectivity.md` → "Online Migration from IPv6-Only Supabase Sources"
- **DMS instead of native replication**: DMS for tables that have a primary key and where native replication does not apply (unsupported type) or where built-in validation is needed. A table without a primary key is not sent to DMS CDC as it is: add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover

**IPv6-only sources (e.g., Supabase without IPv4 add-on):** The routes, with cost, speed, security and feature facts and the tested status of each, are in `references/shared/prerequisites-and-connectivity.md` → "Connectivity Routes: Facts". The agent shows that table, the factors are equal, and the user decides. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status in "Online Migration from IPv6-Only Supabase Sources". Cost figures for `dms.t3.small` and their arithmetic are in the facts table and in `references/phases/mobilize/mobilize.md` Decision 0, Step 4. Prices change, so query the pricing tools and check Supabase's current pricing before you quote one.

## Validation Strategy by Database Size

```
Database size?
├── < 10 GB   → Offline: row counts + spot checks on 5–10 key tables
├── 10–100 GB → Offline: row counts + sample MD5 checksums on all tables
└── > 100 GB  → DMS online validation (continuous, row-by-row)
                 Writes failures to an awsdms_validation_failures table on the target
                 (how to read it: migrate.md Path 3 Step 4)
                 Monitor via CloudWatch metrics
```

## Flow Summary: Offline (pg_dump/pg_restore)

1. Put application in maintenance mode — stop writes
2. Export from Supabase:

   ```bash
   pg_dump -h db.<project-ref>.supabase.co -U postgres -d postgres \
     -N auth -N storage -N realtime -N supabase_functions -N extensions \
     --no-owner --no-acl -F c -f supabase_dump.backup
   ```

3. Transfer dump to Aurora-accessible host (EC2 bastion, S3, EFS)
4. Restore to Aurora:

   ```bash
   pg_restore --no-owner --no-acl \
     -d "host=<aurora-endpoint> port=5432 dbname=<database-name> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" \
     -j 4 supabase_dump.backup
   ```

5. Run `ANALYZE VERBOSE;`
6. Validate row counts (source vs target)
7. Proceed to cutover

## Flow Summary: Native Logical Replication (Preferred Online Path)

### Prerequisites

- Supabase instance XL or greater
- External connectivity: for online migration from IPv6-only Supabase, the routes are DMS in dual-stack mode (Route A, Route B2) or DMS over the Supabase IPv4 add-on and a NAT gateway (Route C) (`references/shared/prerequisites-and-connectivity.md` → "Online Migration from IPv6-Only Supabase Sources"). Native replication runs over IPv4 with the Supabase IPv4 add-on and a NAT gateway, or through the relay or the publicly accessible writer routes listed under Verification status in the same file.
- Replication parameters checked first and changed only with the user's agreement (`references/shared/prerequisites-and-connectivity.md` → "Replication Parameters (Supabase CLI)"): read the current values, change a restart-required value only when free slots or senders are short, and keep `max_slot_wal_keep_size` below the free disk.

### Steps

1. **On Supabase** — Create publication and replication slot (`FOR TABLES IN SCHEMA` and `SET TABLES IN SCHEMA` need PostgreSQL 15 or later on the publisher and a superuser. Read `SELECT rolsuper FROM pg_roles WHERE rolname = current_user;` first, and use `CREATE PUBLICATION supabase_to_aurora FOR TABLE public.<table>, ...` when it returns false (the role `postgres` was not a superuser on PostgreSQL 17.6 on Supabase, observed on 2026-12-17; `references/phases/mobilize/mobilize-replication.md` has the full steps). [ALTER PUBLICATION](https://www.postgresql.org/docs/17/sql-alterpublication.html), read 2026-12-17):

   ```sql
   CREATE PUBLICATION supabase_to_aurora;
   ALTER PUBLICATION supabase_to_aurora SET TABLES IN SCHEMA public;
   SELECT pg_create_logical_replication_slot('supabase_to_aurora_slot', 'pgoutput');
   ```

2. **On Aurora** — Create subscription (the examples use `sslmode=require` as a short-term fallback because `verify-full` and `sslrootcert=system` failed against the Supabase certificate on a subscription, observed on Aurora PostgreSQL 17.9 on 2026-12-15; check the current documentation for certificate options. `verify-full` stays the default for client tools):

   ```sql
   CREATE SUBSCRIPTION supabase_sub
   CONNECTION 'host=db.<ref>.supabase.co user=postgres password=<pw> dbname=postgres sslmode=require'
   PUBLICATION supabase_to_aurora
   WITH (copy_data = true, create_slot = false, slot_name = 'supabase_to_aurora_slot');
   ```

3. Monitor initial data copy and replication lag
4. Wait for lag < 1 MB before cutover
5. Proceed to cutover

### When Native Replication Won't Work

- Tables without primary keys, unless `REPLICA IDENTITY FULL` is set on the publisher (PostgreSQL rejects UPDATE and DELETE on a published table that has no replica identity; <https://www.postgresql.org/docs/current/logical-replication-publication.html>, read on 2026-12-17)
- Unsupported data types for logical replication
- DDL changes (not replicated)
- **Fallback**: for a table without a primary key, add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover. For an unsupported data type, DMS can carry that table if it has a primary key

## Flow Summary: AWS DMS with CDC (Fallback Online Path)

### Supabase-Specific DMS Configuration

- Source endpoint: use `postgres` user
- Plugin: `test_decoding` (NOT pglogical — Supabase doesn't support pglogical)
- Extra connection attributes (source endpoint): `pluginName=test_decoding;heartbeatEnable=true;heartbeatFrequency=5;mapBooleanAsBoolean=true`. The target endpoint gets `MapBooleanAsBoolean` in its settings JSON instead (mobilize-replication.md, Step 5)
- Increase `wal_sender_timeout` via Supabase CLI before starting

### Steps

1. Create Secrets Manager entries for source and target credentials
2. Create DMS subnet group, replication instance, and endpoints
3. Test endpoint connections
4. Create replication task with `full-load-and-cdc` migration type
5. Enable `ValidationSettings.EnableValidation = true` for online validation
6. Start the task and monitor via CloudWatch:
   - `CDCLatencySource`, `CDCLatencyTarget`, `CDCIncomingChanges`
   - `ValidationSucceededRecordCount`, `ValidationFailedOverallCount`
7. Wait for CDC lag < 5 seconds and all tables validated
8. Proceed to cutover

### Key DMS Limitations (PostgreSQL Source)

- Tables MUST have primary key for CDC DELETE/UPDATE
- TRUNCATE not supported in CDC
- ENUM types migrate as STRING(64) — create native ENUM types on target first if needed
- INET maps to STRING(50), MACADDR to STRING(18), TSVECTOR to CLOB, TSQUERY to CLOB — all lose native type semantics
- NUMERIC without precision defaults to NUMERIC(28,6)
- Large transactions may cause DMS to spill cached changes from memory to disk, increasing replication instance storage usage

## Flow Summary: Hybrid Approach

For databases with mixed requirements:

| Table Category | Migration Path |
| -------------- | -------------- |
| Tables with PKs, standard types | Native logical replication (preferred) |
| Tables with PKs needing validation | DMS with CDC + validation |
| Tables without PKs | Offline (pg_dump per table during brief maintenance window) |

**Execution order**:

1. Start native replication for the primary table set
2. Start DMS for tables needing validation or where native replication failed
3. After both are caught up, take a brief window for PK-less tables (pg_dump/pg_restore per table)
4. Proceed to cutover

## Post-Load Steps (All Approaches)

After data load completes — regardless of migration path:

1. Create indexes on target (if deferred during load for performance)
2. Create triggers on target (if deferred)
3. Gather statistics: `ANALYZE VERBOSE;`
4. Validate row counts and object counts between source and target
5. Verify enum types and custom types are present on target
6. Verify functions and stored procedures are in place
7. Test application read and write operations

## Connection Configuration Patterns

### Pattern 1: Environment Variables (PG* vars)

```env
PGHOST=<aurora-cluster-endpoint>
PGPORT=5432
PGDATABASE=<database-name>
PGUSER=<username>
PGPASSWORD=<password-from-secrets-manager>
PGSSLMODE=verify-full
PGSSLROOTCERT=<path-to-global-bundle.pem>
```

### Pattern 2: DATABASE_URL (Single Connection String)

```env
DATABASE_URL=postgresql://<username>:<password>@<aurora-endpoint>:5432/<database-name>?sslmode=verify-full&sslrootcert=<path-to-global-bundle.pem>
```

`<path-to-global-bundle.pem>` is the RDS CA bundle. The download, and `sslmode=require` as a short-term fallback only, are in `references/shared/prerequisites-and-connectivity.md` → "TLS to Aurora: `verify-full` is the default". The Aurora Data API needs neither.

### Pattern 3: MCP Server Connection (agent with MCP servers)

Connect at runtime via Aurora PostgreSQL MCP:

```
region: "<aws-region>"
database_type: "APG"
connection_method: "pgwire"
db_endpoint: "<aurora-endpoint>"
port: 5432
database: "<database-name>"
```

Uses AWS Secrets Manager for credentials — no password in config.

## Cutover Checklist

### Pre-Cutover

- [ ] Replication lag near zero (native: < 1 MB, DMS: CDCLatencyTarget < 5s)
- [ ] Row counts match between source and target
- [ ] DMS validation passed (if applicable)
- [ ] Application maintenance window scheduled
- [ ] Rollback plan documented

### Cutover Execution

1. Stop application writes (maintenance mode)
2. Wait for replication to fully drain
3. Final row count comparison
4. **Reset sequences on Aurora** (native replication does NOT replicate sequences):

   ```sql
   SELECT setval('public.<table>_id_seq', (SELECT MAX(id) FROM public.<table>));
   ```

5. Update application connection config to Aurora endpoint:

   ```
   DATABASE_URL=postgresql://postgres:<pw>@<aurora-endpoint>:5432/<db>?sslmode=verify-full&sslrootcert=<path-to-global-bundle.pem>
   ```

6. Restart application
7. Verify application health (logs, read/write ops, critical flows)

### Post-Cutover

- [ ] Monitor for 24–48 hours (error rates, latency, connections, CPU/memory)
- [ ] Stop replication after confirming everything works:
  - Aurora: `DROP SUBSCRIPTION supabase_sub;`
  - Supabase: `DROP PUBLICATION supabase_to_aurora;` and `SELECT pg_drop_replication_slot('supabase_to_aurora_slot');`
  - DMS: stop and delete replication task
- [ ] Confirm no orphaned replication slots on Supabase
- [ ] Run `ANALYZE VERBOSE;` on Aurora

## Data Validation Checklist (Post-Migration)

After migration, verify all of the following:

- [ ] Table counts match between Supabase source and Aurora target
- [ ] Row counts match for each table
- [ ] Enum types and custom types are present on target
- [ ] Indexes are created and being used (`pg_stat_user_indexes`)
- [ ] Triggers and functions are in place
- [ ] Sequences are reset to correct values (native replication does NOT replicate sequences)
- [ ] RLS policies are applied (if migrated)
- [ ] Application can read and write successfully
- [ ] No orphaned replication slots on Supabase (`pg_replication_slots`)

For Supabase schema exclusions and internal roles to remove, see `references/shared/feature-mapping-platform.md` → "Supabase Schema Exclusions".
