> Part 2 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

## Source Database Discovery

### Database Inventory

Connect to the source database and run these discovery queries:

```sql
-- Database size
SELECT pg_size_pretty(pg_database_size(current_database())) AS db_size;

-- PostgreSQL version
SELECT version();

-- Table count and sizes by schema
SELECT schemaname, COUNT(*) AS table_count,
  pg_size_pretty(SUM(pg_total_relation_size(relid))) AS total_size
FROM pg_stat_user_tables
GROUP BY schemaname
ORDER BY SUM(pg_total_relation_size(relid)) DESC;

-- Table inventory with sizes and ESTIMATED row counts (n_live_tup is 0 until a table is analyzed)
SELECT schemaname, relname, n_live_tup AS estimated_rows,
  pg_size_pretty(pg_total_relation_size(relid)) AS size
FROM pg_stat_user_tables
ORDER BY pg_total_relation_size(relid) DESC;

-- Exact row counts for the application tables (read-only, one count(*) per table)
SELECT table_schema, table_name,
  (xpath('/row/c/text()',
         query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text::bigint AS exact_rows
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND table_schema NOT IN ('pg_catalog', 'information_schema', 'auth', 'storage', 'realtime',
                           'extensions', 'supabase_functions', 'supabase_migrations', 'graphql',
                           'graphql_public', 'vault', 'pgsodium', 'pgsodium_masks', 'net', 'cron',
                           'pgbouncer', '_realtime', '_analytics', '_supavisor', 'pgtle')
  AND table_name NOT LIKE 'awsdms\_%'
ORDER BY table_schema, table_name;

-- Tables WITHOUT primary keys (critical for CDC planning)
SELECT t.schemaname, t.relname
FROM pg_stat_user_tables t
LEFT JOIN pg_indexes i ON t.schemaname = i.schemaname AND t.relname = i.tablename
  AND i.indexname LIKE '%_pkey'
WHERE i.indexname IS NULL
ORDER BY t.schemaname, t.relname;
```

Report the exact counts. `n_live_tup` and the MCP `list_tables` row estimates read 0 until a table is analyzed, so never use them as the row count and never run `ANALYZE` during discovery (it is a write). Tables named `awsdms_*` come from earlier DMS tasks: list them separately (`references/shared/discovery-queries.md` § D3) and exclude them from the application table counts and from the copy.

### Extensions Audit

```sql
-- Installed extensions
SELECT extname, extversion FROM pg_extension ORDER BY extname;
```

Label each extension `compatible`, `unsupported` or `needs_review` for the target Aurora PostgreSQL version, and record which check decided the label (`aurora_source`). **Required when documentation tools are available** (the bundled `aws___search_documentation` and `aws___read_documentation`, or a web fetch):

1. Take the target engine major and minor from `target.cluster.version`, or the source major when no version is pinned.
2. Open the Aurora PostgreSQL release notes page, "Extensions supported for Amazon Aurora PostgreSQL": `https://docs.aws.amazon.com/AmazonRDS/latest/AuroraPostgreSQLReleaseNotes/AuroraPostgreSQL.Extensions.html`. It has one section per major version, one column per minor release, and one row per extension.
3. In the section for the target major, read the column for the target minor. With no pinned minor, use the newest column. If the pinned minor has no column, use the nearest older column and say so.
4. Match each `extname` to a row by name, case-insensitive, and ignore a trailing parenthetical such as `(contrib-spi)`. A few rows use a different name than `pg_extension`: `pgvector` is `vector`, `pgAudit` is `pgaudit`, `PostGIS` is `postgis`. Any non-blank cell other than `NA` or a dash (a version, `Yes`, `ICU module`) means the extension is listed: label it `compatible`. A blank cell, `NA` or a dash means it is not listed for that minor. An extension that is not listed is `unsupported` when it is one of the Supabase-only extensions below, and `needs_review` otherwise. The page lists supported extensions only, so write "not listed", never "documented as unsupported".
5. Record `aurora_source` as `docs` and `aurora_doc_checked_version` as the minor column you used, for example `17.7`.
6. Read the User Guide page "Working with extensions and foreign data wrappers" for install notes, the `rds.allowed_extensions` parameter, `pg_tle` (Trusted Language Extensions) and `shared_preload_libraries`: `https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/Appendix.PostgreSQL.CommonDBATasks.html`. The User Guide page `https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Extensions.html` only points to the release notes page.

Dependency check. For each extension that is not `compatible`, find out whether an application object depends on it, with the member-object and `pg_depend` steps in `references/shared/aws-amplify-when-it-fits.md` § Extensions in condition 3, and record `used` (true or false) on the extension. The plan raises the extension risk row only for an extension whose `used` is true or absent.

The Supabase-only extensions are `supabase_vault`, `pg_graphql`, `pgsodium`, `pg_net`, `pg_jsonschema` and `pgjwt`. None of them is listed on the release notes page. Each one gets `unsupported` and a replacement note from `references/shared/feature-mapping-platform.md` § Supabase Extension Compatibility with Aurora PostgreSQL.

Fallback only: when no documentation tool is available, use the fixed list in that same section. Set `aurora_source` to `fixed_list`. A name on the list is `compatible`. Any name that is not on the list is `needs_review`, never `compatible`. The report must then say that the AWS documentation was not checked. This list is not a second source of truth: the cluster is checked again at Mobilize (`phases/mobilize/mobilize-target.md` § Check extensions on the cluster) and the target result overrides these labels.

### Platform-Specific Feature Assessment

Identify features tied to the source platform that need replacement on AWS. Common examples:

| Source Platform | Feature | AWS Replacement |
| --------------- | ------- | --------------- |
| Supabase | Auth (`auth.*` schema) | Amazon Cognito, Auth0, custom JWT |
| Supabase | Storage (`storage.*` schema) | Amazon S3 |
| Supabase | Realtime subscriptions | AWS AppSync, WebSocket API Gateway |
| Supabase | Edge Functions | AWS Lambda, Lambda@Edge |
| Supabase | PostgREST API | API Gateway + Lambda, direct DB connection |
| Neon | Branching | Aurora cloning, snapshots |
| Neon | Autoscaling to zero | Aurora Serverless v2 (scales to 0 ACU with automatic pause for non-production, 0.5 ACU minimum otherwise; see `assess-cost.md`) |
| On-premises | Custom HA/failover | Aurora built-in HA, Multi-AZ |

For each platform-specific feature in use, document:

1. What the feature does
2. Whether the application depends on it
3. The recommended AWS replacement
4. Migration effort estimate

## Schema Compatibility Assessment

### Object Inventory

```sql
-- Complete object count (adjust excluded schemas for your source platform)
SELECT 'tables' AS object_type, COUNT(*) FROM information_schema.tables
  WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
UNION ALL
SELECT 'views', COUNT(*) FROM information_schema.views
  WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
UNION ALL
SELECT 'functions', COUNT(*) FROM information_schema.routines
  WHERE routine_schema NOT IN ('pg_catalog', 'information_schema')
UNION ALL
SELECT 'indexes', COUNT(*) FROM pg_indexes
  WHERE schemaname NOT IN ('pg_catalog', 'information_schema')
UNION ALL
SELECT 'triggers', COUNT(*) FROM information_schema.triggers
  WHERE trigger_schema NOT IN ('pg_catalog', 'information_schema')
UNION ALL
SELECT 'sequences', COUNT(*) FROM information_schema.sequences
  WHERE sequence_schema NOT IN ('pg_catalog', 'information_schema');
```

### Data Type Compatibility

```sql
-- Data types in use (check for DMS-incompatible types)
SELECT DISTINCT data_type, udt_name
FROM information_schema.columns
WHERE table_schema NOT IN ('pg_catalog', 'information_schema')
ORDER BY data_type;
```

Flag these types for DMS limitations:

- ENUM — DMS maps to STRING(64); create ENUM type manually on target if native ENUM is needed
- INET, MACADDR — DMS converts to STRING/CLOB (loses native type semantics)
- TSVECTOR, TSQUERY — DMS converts to STRING/CLOB (loses full-text search functionality)
- NUMERIC without precision — DMS defaults to NUMERIC(28,6)
- ARRAY columns — require primary key for DMS CDC

### Foreign Key Dependencies

```sql
SELECT tc.table_schema, tc.table_name, kcu.column_name,
  ccu.table_schema AS foreign_table_schema, ccu.table_name AS foreign_table_name
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu ON tc.constraint_name = kcu.constraint_name
JOIN information_schema.constraint_column_usage ccu ON ccu.constraint_name = tc.constraint_name
WHERE tc.constraint_type = 'FOREIGN KEY'
ORDER BY tc.table_schema, tc.table_name;
```

### RLS Policies Assessment

```sql
-- All RLS policies
SELECT schemaname, tablename, policyname, permissive, roles, cmd, qual, with_check
FROM pg_policies ORDER BY schemaname, tablename;

-- Tables with RLS enabled
SELECT schemaname, tablename, rowsecurity
FROM pg_tables WHERE rowsecurity = true ORDER BY schemaname, tablename;
```

Decision: Keep RLS on the target (Aurora/RDS supports RLS natively) or move to application layer.

## Migration Approach Recommendation

Based on assessment results, recommend:

1. **Database size < 100 GB, downtime OK**: Offline (pg_dump/pg_restore)
2. **Production, zero-downtime needed, all tables have PKs**: Native logical replication when the source is reachable over IPv4. For an IPv6-only source, the routes in `references/shared/prerequisites-and-connectivity.md` § Connectivity Routes: Facts (DMS in dual-stack mode, DMS over the IPv4 add-on and a NAT gateway (Route C), native over the IPv4 add-on, native through a relay, native from a publicly accessible writer); the user decides
3. **Production, some tables lack PKs**: Hybrid (native replication + offline for PK-less tables)
4. **Need built-in validation for large DB**: DMS with CDC and validation enabled
5. **Mixed requirements**: Hybrid (native replication for most, DMS for specific tables)

### Source Platform Considerations

| Source Platform | Logical Replication Support | DMS Plugin | Notes |
| --------------- | --------------------------- | ---------- | ----- |
| Supabase | Yes (XL+ instance, DMS dual-stack or IPv4 add-on; IPv6-only source: see Verification status in `references/shared/prerequisites-and-connectivity.md`) | `test_decoding` | pglogical not available |
| Neon | Yes (Pro/Scale plans) | `test_decoding` | pglogical availability varies by plan |
| RDS PostgreSQL | Yes (enable `rds.logical_replication`) | `test_decoding` or `pglogical` | pglogical available (9.6+) |
| Aurora PostgreSQL | Yes (enable `rds.logical_replication`) | `test_decoding` or `pglogical` | pglogical available (2.6+) |
| On-premises | Yes (configure `wal_level=logical`) | `test_decoding` or `pglogical` | pglogical available via extension install |

## Application-Database Mapping

Document how applications connect to the source database:

- Map all applications and services to their database connections
- Document connection strings and authentication methods (password, certificate, IAM)
- Identify connection pooling configurations (PgBouncer, built-in pooler, application-level)
- Review read/write workload distribution (read-heavy, write-heavy, balanced)
- Identify batch jobs, cron tasks, and background workers that access the database
- Document any direct SQL access (admin tools, reporting queries, data pipelines)

```sql
-- Active connections by application
SELECT usename, application_name, client_addr, COUNT(*) AS connections,
  COUNT(*) FILTER (WHERE state = 'active') AS active,
  COUNT(*) FILTER (WHERE state = 'idle') AS idle
FROM pg_stat_activity
WHERE datname = current_database()
GROUP BY usename, application_name, client_addr
ORDER BY connections DESC;
```

## Performance Baseline & Sizing

Collect performance metrics to establish a baseline and size the target instance:

### Metrics to Collect

- CPU utilization (average and peak)
- Memory usage
- IOPS (read and write)
- Active connections (average and peak)
- Storage size and growth rate
- Transaction throughput (TPS)

### Slow Query Analysis

```sql
-- Enable pg_stat_statements if not already active
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

-- Top 20 queries by total execution time
SELECT queryid, calls, total_exec_time, mean_exec_time, rows,
  shared_blks_hit, shared_blks_read
FROM pg_stat_statements
ORDER BY total_exec_time DESC
LIMIT 20;

-- Queries with high average execution time (potential optimization targets)
SELECT queryid, calls, mean_exec_time, rows
FROM pg_stat_statements
WHERE calls > 10
ORDER BY mean_exec_time DESC
LIMIT 20;
```

Query text is not selected: utility statements are not normalised and can contain literal values. The baseline uses ids, call counts, timings, and rows only.

### Instance Sizing Guidance

| Source Metric | Target Sizing Consideration |
| ------------- | --------------------------- |
| CPU avg < 30% | Start one size smaller, monitor |
| CPU avg 30–60% | Match equivalent vCPU count |
| CPU avg > 60% | Size up or consider Graviton (db.r7g) for better price-performance |
| Memory < 4 GB used | db.r7g.large (16 GB) |
| Memory 4–16 GB used | db.r7g.xlarge (32 GB) |
| Memory > 16 GB used | db.r7g.2xlarge+ (64 GB+) |
| Variable/unpredictable load | Aurora Serverless v2 (0–256 ACU) |

Use AWS Pricing MCP to compare instance costs for the target region.

## Network & Security Assessment

- Plan VPC connectivity from application hosts to Aurora/RDS
- Design security groups: allow inbound TCP 5432 only from application security group(s)
- **Never enable public database access unless the user explicitly requires it with a valid reason.** Use private endpoints, VPC, security groups, and bastion hosts or SSM. If the deployment platform cannot connect to a private Aurora instance, recommend the Aurora Data API or a platform-specific private connectivity option. Moving hosting to AWS compute, such as AWS Amplify or ECS/Fargate, is the user's decision and is outside this skill
- Assess encryption requirements:
  - In-transit: SSL/TLS (enforce via `rds.force_ssl = 1` parameter)
  - At-rest: KMS encryption (enabled by default on Aurora)
- Document compliance requirements (HIPAA, PCI-DSS, SOC 2) that affect database configuration
- If using DMS: plan subnet group placement with access to both source (internet/VPN) and target (private)

## Deployment Platform Assessment

Evaluate whether the application's hosting platform can connect to a private Aurora instance. This is critical because Aurora should NOT have a public endpoint. This skill assesses connectivity only. It does not change where the app is hosted, and a hosting change is outside this skill.
**Research before answering.** The table is a snapshot, documented as of 2026-12-11 on the pages cited in it, and platform plans and private-network options change. If the user's platform or plan is not listed, or the row may have changed, look up that platform's current documentation (the web search or page-fetch tool and the AWS documentation tools that the host provides) before you say whether it can reach a private Aurora. Cite the page and the date you read it, and tell the user to check their own plan. If you cannot find or fetch the page, write "not confirmed" and point the user to the platform's documentation. Do not guess. This does not change the rule that Aurora stays private.

| Hosting Platform | Private Aurora Connectivity | Action Required |
| ---------------- | --------------------------- | --------------- |
| EC2 / ECS / EKS (in VPC) | Yes — direct private connection | Configure security group to allow inbound from app SG |
| AWS Lambda (in VPC) | Yes — direct private connection | Configure Lambda VPC settings, consider RDS Proxy for connection pooling |
| AWS Lambda (no VPC) | Via Aurora Data API (HTTPS) | Enable Data API on Aurora cluster; queries must complete in < 45 seconds |
| AWS Amplify | Yes, on the Pro and Pro Plus plans (not on Basic), documented as of 2026-12-11. It connects to private VPC resources through a network connector (https://docs.aws.amazon.com/amplify/latest/userguide/customize-your-app-vpc.html, plans: https://docs.aws.amazon.com/amplify/latest/userguide/pricing.html) | None in this skill. If the app already runs on AWS Amplify, the user sets up the connector |
| Amplify Hosting (older product) | No: AWS listed private VPC resources as not available on 2026-12-11 (https://docs.aws.amazon.com/amplify/latest/userguide/amplify-gen3-vs-amplify-hosting.html) | Use Aurora Data API |
| Vercel (Free/Pro) | Not by default. Vercel's page (last updated 2026-09-15, read 2026-12-11) documents AWS PrivateLink for a Pro project only through its paid Advanced Networking feature (https://vercel.com/docs/networking/privatelink) | Use Aurora Data API. A hosting change to AWS compute is the user's decision, outside this skill. Vercel Enterprise offers Secure Compute with PrivateLink |
| Vercel (Enterprise) | Yes, via Secure Compute / PrivateLink (Vercel's Secure Compute page, last updated 2026-09-23, read 2026-12-11: https://vercel.com/docs/networking/secure-compute) | Configure Vercel Secure Compute with AWS PrivateLink |
| Netlify | Not confirmed as a private path into a VPC. Netlify's Private Connectivity page (read 2026-12-11) documents static IP addresses to allowlist, as an add-on to Enterprise plans, and says Netlify can configure a custom virtual private cloud (VPC) for Functions on request. It does not document a private path into the user's AWS VPC (https://docs.netlify.com/manage/security/private-connectivity/) | Check Netlify's current documentation for private connectivity and for short-lived AWS credentials, then use the Aurora Data API if it fits. A hosting change to AWS compute is the user's decision, outside this skill |
| Railway / Render | Not confirmed. Varies, so read the platform's current documentation for VPC support | If no VPC support, use Aurora Data API |
| On-premises / self-hosted | Via VPN or Direct Connect | Configure Site-to-Site VPN or AWS Direct Connect |

If the hosting platform cannot connect to private Aurora:

1. **Preferred**: Use Aurora Data API (HTTPS-based, no VPC needed, < 45s query limit)
2. **Alternative, outside this skill**: the user may consider moving hosting to AWS Amplify or ECS/Fargate. This skill does not plan or perform that move
3. **Enterprise option**: Use platform-specific private connectivity (e.g., Vercel Secure Compute)

Document the connectivity decision in the migration plan — it affects application refactoring scope.

## Parallel Execution Planning

Identify migration steps that can run concurrently to reduce total migration time. This is especially important for larger databases or tight migration windows.

### Steps That Can Run in Parallel

| Step A | Step B (can run concurrently) | Notes |
| ------ | ----------------------------- | ----- |
| Aurora cluster provisioning | Schema export from source (`pg_dump --schema-only`) | Schema export doesn't depend on target existing |
| Aurora cluster provisioning | DMS replication instance creation | Both are independent AWS resource provisioning |
| Schema migration to Aurora | DMS subnet group + endpoint creation | Endpoints need the cluster, but subnet group doesn't |
| DMS source endpoint creation | DMS target endpoint creation | Independent resources |
| Application code refactoring | Database migration (full load + CDC) | Code changes don't affect data migration |
| Application code refactoring | Monitoring/alerting setup on Aurora | Independent workstreams |
| DMS full load running | Application testing in staging (against Aurora) | Test with data that's already loaded |

### Steps That MUST Be Sequential

| Step | Must Complete Before |
| ---- | -------------------- |
| Schema migration to Aurora | DMS task creation (DMS needs target schema) |
| ENUM types created on Aurora | DMS full load start (DMS doesn't create ENUMs) |
| DMS full load complete | DMS CDC validation start |
| CDC replication lag near zero | Application cutover |
| Application cutover | Source decommissioning |

### Recommended Parallel Execution Timeline

```
Day 1:  [Aurora provisioning] + [Schema export] + [DMS instance creation]
Day 2:  [Schema import to Aurora] + [DMS endpoints] + [App refactoring starts]
Day 3:  [DMS task creation + full load] + [App refactoring continues]
Day 4+: [CDC running + validation] + [App testing against Aurora]
Cutover: [Stop writes → verify lag → switch connection → verify app]
```

Adjust based on database size and team capacity. For databases > 500 GB, full load may take multiple days — start it as early as possible.

## DMS Resource Planning

For DMS and Aurora resource naming conventions, see `references/shared/migration-overview.md` → "DMS Naming Convention".

## Risk Assessment

Identify and document migration risks:

| Risk | Likelihood | Impact | Mitigation |
| ---- | ---------- | ------ | ---------- |
| Data loss during migration | Low | Critical | Use CDC + validation, keep source intact until verified |
| Extended downtime | Medium | High | Use online migration (native replication or DMS CDC) |
| Performance degradation on target | Medium | Medium | Baseline source, right-size target, tune after migration |
| Extension incompatibility | Low | Medium | Audit extensions early, verify on target, find alternatives |
| Application connection failures | Low | High | Test connection strings in staging, use Secrets Manager |
| Replication lag during cutover | Medium | Medium | Monitor lag, schedule cutover during low-traffic window |

These six rows are the generic set. Add a row when the data triggers it, naming the facts: row-level security disabled on tables exposed through the public API key (a security exposure: impact high, likelihood high; mitigation: enable RLS with policies, or move access behind the application layer), each table without a primary key, each extension that is not compatible and is used (an extension whose `used` flag is false is left out; an absent flag counts as used), RLS policies that call Supabase functions, replacement services not started, and an unknown current cost. When the report limits the number of rows (Fast Path, four rows), keep them in this order: security exposure first, then the data-triggered rows, then the generic rows in the order of the table above.
