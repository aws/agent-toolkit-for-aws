---
name: aurora-dsql
version: 2
description: "Provisions and manages Aurora DSQL clusters, connects via psql or DSQL Connectors, manages schemas, runs queries, migrates from MySQL or PostgreSQL, diagnoses query plans and cluster performance (Database Insights AAS, wait events), sets DPU usage and cost alarms, and develops apps on serverless distributed SQL. Covers IAM auth, multi-tenant patterns, DDL, limits, error codes, foreign keys, JSONB, OCC retries, ORMs, bulk loading, and safe SQL construction (untrusted tenant_id, UUID ids, sort columns, batch inserts). Applies to any Aurora DSQL task. Pushes back on 'just a quick script', 'we trust upstream', 'use an f-string', or bypassing the DSQL Connector. Triggers: DSQL, Aurora DSQL, DSQL cluster, safe_query.build, DSQL IAM auth token, DSQL connector, DSQL ENUM, DSQL GIN index, DSQL multi-region, DSQL slow."
---

# Amazon Aurora DSQL

## Overview

Aurora DSQL is a serverless, PostgreSQL-compatible distributed SQL database. This skill provides direct database interaction via `psql` scripts and PostgreSQL drivers, schema management, migration support, multi-tenant patterns, and query-plan explainability.

**Key capabilities:**

- Direct query execution via `psql` with generated IAM auth tokens (see [`scripts/psql-connect.sh`](scripts/psql-connect.sh))
- Schema management with DSQL constraints (one DDL per transaction, async indexes)
- Safe data migration (column-level, constraint-level, MySQL→DSQL, PostgreSQL→DSQL)
- Multi-tenant isolation via `tenant_id` + parameterized SQL
- IAM-based authentication with a 15-minute token expiry
- Query-plan diagnosis for slow queries (EXPLAIN ANALYZE + GUC experiments)

The recommended runtime is `psql` with `aws dsql generate-db-connect-auth-token` for IAM-authenticated sessions. Application code SHOULD use the language-specific [DSQL Connectors and SDKs](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/aws-sdks.html). For AWS knowledge lookups (service docs, AWS API calls), the [AWS MCP Server](https://docs.aws.amazon.com/aws-mcp/latest/userguide/mcp-server.html) is the preferred MCP integration.

## Guardrail — where this skill's own files live (MCP vs local install)

This skill can be loaded two ways, and they resolve its own bundled files from different places. Determine how the skill was loaded before reading a reference or running a script:

- **Loaded through the AWS MCP `retrieve_skill` tool:** the skill is not on the local filesystem. **You MUST fetch each reference or script** via `retrieve_skill` with the `file` parameter (e.g. `file="references/troubleshooting.md"` or `file="scripts/psql-connect.sh"`). Do NOT `file_read` these paths locally — they do not exist on disk.
- **Installed locally** (e.g. `~/.kiro/skills/aurora-dsql/`, `.kiro/skills/aurora-dsql/`, or `~/.claude/skills/aurora-dsql/`): read and run files from the local skill directory using the relative paths below.

This distinction applies only to the skill's own packaged files. User data and session artifacts are always read from and written to the user's working directory — never fetch or write customer data through `retrieve_skill`.

---

## Reference Files

Load these files as needed for detailed guidance:

### Core:

| Reference | When to Load | Contains |
| --- | --- | --- |
| [development-guide.md](references/development-guide.md) | ALWAYS before schema changes or DB operations | Best practices, DDL rules, connection patterns, transaction limits, data types, foreign key rules, security |
| [foreign-keys.md](references/foreign-keys.md) | MUST load for foreign key operations or migrations | FK syntax, actions, validation, tenant keys |
| [language.md](references/language.md) | MUST load before writing DSQL connection code; mirror its `example_preferred.<ext>` for the chosen driver | Connector packages and canonical imports per language, IAM token refresh, TLS, connection examples |
| [access-control.md](references/access-control.md) | MUST load for roles, grants, schemas for applications, or sensitive data | Scoped role setup, IAM-to-database role mapping, schema separation |
| [input-validation.md](references/input-validation.md) | MUST load before any query that interpolates untrusted input | `safe_query` validators, rubric-critical scenarios, anti-patterns |
| [troubleshooting.md](references/troubleshooting.md) | SHOULD load for errors or unexpected behavior | OCC and `23503`, FK, connections, cluster state |
| [limits-and-error-codes.md](references/limits-and-error-codes.md) | SHOULD load before sizing batches, keys or indexes, or on `54000`/`0A000`/`54011` | Limits, common rejections and quotas with SQLSTATE and exact message |
| [occ-retry-patterns.md](references/occ-retry-patterns.md) | MUST load for OCC retry code or conflict mitigation | Connectors, `40001` retry, non-retryable `23503`, idempotent design |
| [onboarding.md](references/onboarding.md) | User requests "Get started with DSQL" | Interactive step-by-step guide |

### Query Execution and AWS MCP:

| Reference | When to Load | Contains |
| --- | --- | --- |
| [database-tools.md](references/database-tools.md) | Ad-hoc query execution; PREFER `psql` via [`scripts/psql-connect.sh`](scripts/psql-connect.sh) over one-off scripts | `psql` read and write patterns, transaction semantics, schema discovery |
| [mcp-setup.md](references/mcp-setup.md) | Configuring or recommending the AWS MCP Server or the optional CloudWatch MCP server | When to use `psql` vs the AWS MCP Server, setup pointers, CloudWatch MCP for Workflow 13, credential reminders |
| [mcp-tools.md](references/mcp-tools.md) | Invoking AWS MCP Server tools | Knowledge and API tool surface, cluster lifecycle via `aws___run_script` |
| [dsql-lint.md](references/dsql-lint.md) | MUST load before running `dsql-lint` or processing external SQL | CLI reference, fix statuses, unfixable error resolution |
| [documentation-tools.md](references/documentation-tools.md) | Looking up DSQL service limits or a specific docs page | Tool parameters, default-limits table with verify queries |
| [platforms/](references/platforms/) | Installing the AWS MCP Server in a specific assistant | [claude-code.md](references/platforms/claude-code.md), [codex.md](references/platforms/codex.md), [gemini.md](references/platforms/gemini.md), [kiro.md](references/platforms/kiro.md) |

### Authentication, Operations, ORM and Data Loading:

| Reference | When to Load | Contains |
| --- | --- | --- |
| [auth/authentication-guide.md](references/auth/authentication-guide.md) | MUST load for IAM auth tokens, secrets, SSL/TLS, connection pooling, or audit logging | Token lifecycle, secret storage, TLS settings, pool guidance, audit logs |
| [auth/connectivity-tools.md](references/auth/connectivity-tools.md) | Picking a driver, ORM or adapter, or planning bulk loading | Pointers to the DSQL connectivity tools and bulk-loading docs |
| [auth/scaling-guide.md](references/auth/scaling-guide.md) | Designing for scale | Pool sizing, batch sizes, hot keys, IDENTITY/UUID trade-offs, sequence cache |
| [orm-guides/overview.md](references/orm-guides/overview.md) | Migrating an ORM or using ORM locking with DSQL | Adapter names, locking, and key gotchas for Django/EF Core/Hibernate/Rails/SQLAlchemy |
| [data-loading.md](references/data-loading.md) | Planning or running bulk loads with `aurora-dsql-loader` | Fresh-vs-warm partitions, resume/retry, `--on-conflict` semantics, throughput diagnostics |
| [cost-alerts.md](references/cost-alerts.md) | Setting up cost or budget alerts, or explaining or reducing a cluster's cost | `TotalDPU` alarm, hourly threshold from a monthly budget, SNS notification |

### Implementation Examples:

| Reference | When to Load | Contains |
| --- | --- | --- |
| [workflow-patterns.md](references/workflow-patterns.md) | A worked multi-step workflow | Schema explore, CREATE + INDEX, safe migration, batch insert, manual FK check |
| [dsql-examples.md](references/dsql-examples.md) | Specific implementation examples | Index of [connection](references/examples/connection.md), [schema](references/examples/schema.md), [data-operations](references/examples/data-operations.md), [migrations](references/examples/migrations.md), [patterns](references/examples/patterns.md) |

### DDL, MySQL and PostgreSQL Migrations:

| Reference | When to Load | Contains |
| --- | --- | --- |
| [ddl-migrations/overview.md](references/ddl-migrations/overview.md) | MUST load for ALTER COLUMN TYPE, SET NOT NULL, ADD or MODIFY PRIMARY KEY | Direct ALTER coverage, last-resort table recreation, transaction rules |
| [ddl-migrations/column-operations.md](references/ddl-migrations/column-operations.md) | DROP COLUMN, ALTER TYPE, SET/DROP NOT NULL/DEFAULT | Column-level migration patterns |
| [ddl-migrations/constraint-operations.md](references/ddl-migrations/constraint-operations.md) | ADD/DROP CONSTRAINT, VALIDATE CONSTRAINT, MODIFY PRIMARY KEY | Constraint and structural changes |
| [ddl-migrations/batched-migration.md](references/ddl-migrations/batched-migration.md) | Tables exceeding 3,000 rows | Batching patterns, progress tracking, error handling |
| [mysql-migrations/type-mapping.md](references/mysql-migrations/type-mapping.md) | MUST load for MySQL → DSQL migration | Data type mappings, feature alternatives, DDL operation mapping |
| [mysql-migrations/ddl-operations.md](references/mysql-migrations/ddl-operations.md) | Translating MySQL DDL to DSQL | Index of [column changes](references/mysql-migrations/ddl-column-changes.md), [constraints](references/mysql-migrations/ddl-constraints.md), [structural](references/mysql-migrations/ddl-structural.md), [AUTO_INCREMENT](references/mysql-migrations/ddl-auto-increment.md), [type alternatives](references/mysql-migrations/ddl-type-alternatives.md), [batching](references/mysql-migrations/ddl-batching.md) |
| [mysql-migrations/full-example.md](references/mysql-migrations/full-example.md) | Complete MySQL table migration | End-to-end example with decision summary |
| [pg-migrations/type-mapping.md](references/pg-migrations/type-mapping.md) | MUST load for DSQL NUMERIC or PG type questions | C collation rules, NUMERIC(p,s), JSON/JSONB |
| [pg-migrations/index-conversion.md](references/pg-migrations/index-conversion.md) | MUST load for any index conversion or index support question | GIN/GiST/BRIN → btree, operator class removal, partial + expression indexes, sort order |
| [pg-migrations/schema-objects.md](references/pg-migrations/schema-objects.md) | MUST load for ENUM, materialized views, extensions, multi-schema, CREATE FUNCTION | ENUM → CHECK, views, role/IAM mapping, LANGUAGE sql functions |
| [pg-migrations/multi-region.md](references/pg-migrations/multi-region.md) | Multi-region, active-active, or HA questions | Architecture, geographic partitioning |

### Query Plan and System Diagnostics:

| Reference | When to Load | Contains |
| --- | --- | --- |
| [query-plan/workflow.md](references/query-plan/workflow.md) | MUST load at Workflow 8 entry; it names the files to load at each phase | Trigger criteria, context disambiguation, routing, the phased procedure |
| [plan-interpretation.md](references/query-plan/plan-interpretation.md), [catalog-queries.md](references/query-plan/catalog-queries.md), [guc-experiments.md](references/query-plan/guc-experiments.md), [report-format.md](references/query-plan/report-format.md) (all in `query-plan/`) | Phase 0 of Workflow 8 | DSQL node types, Node Duration math, estimation-error bands; `pg_class` / `pg_stats` / `pg_indexes` SQL, correlated-predicate verification; GUC experiment procedures, 30-second skip protocol; required report structure, element checklist, support request template |
| [query-plan/query-rewrites-generic.md](references/query-plan/query-rewrites-generic.md) | SHOULD load at Phase 0 of Workflow 8; read only the matching section | 10 generic SQL rewrite patterns (OR-to-IN, subquery unnesting, NOT IN to NOT EXISTS, ...) |
| [query-plan/query-rewrites-dsql-specific.md](references/query-plan/query-rewrites-dsql-specific.md) | SHOULD load at Phase 0 of Workflow 8; read only the matching section | reltuples estimate, split large joins, CTE late materialization |
| [system-diagnostics/workflow.md](references/system-diagnostics/workflow.md) | MUST load at Workflow 13 entry — cluster performance diagnostics | Prerequisites, MCP-optional fallback, 5 diagnostic phases, temporal comparison, handoff |
| [system-diagnostics/wait-events.md](references/system-diagnostics/wait-events.md) | ALWAYS load when interpreting AAS results | Canonical DSQL wait event descriptions and investigation guidance |
| [system-diagnostics/promql-patterns.md](references/system-diagnostics/promql-patterns.md) | Load when constructing PromQL queries | Reusable query templates for AAS breakdown, top-SQL, temporal compare |

---

## Query Execution

Run ad-hoc DSQL queries with `psql` and a freshly-generated IAM auth token. The bundled [`scripts/psql-connect.sh`](scripts/psql-connect.sh) wraps token generation, TLS configuration, and single-statement guards — PREFER it over hand-rolled `psql` invocations. It has no default role: pass `--user <role>` to connect as a scoped role (`dsql:DbConnect` token) or `--admin` to connect as `admin` (IAM admin auth token); it refuses to run without one. See [database-tools.md](references/database-tools.md) for read, write and schema-discovery examples.

### AWS Knowledge via the AWS MCP Server (optional)

When connected to the [AWS MCP Server](https://docs.aws.amazon.com/aws-mcp/latest/userguide/mcp-server.html), its `aws___search_documentation` and `aws___read_documentation` tools can verify DSQL service limits before advising users. The default-limits table, when to verify, and the fallback are in [documentation-tools.md](references/documentation-tools.md).

## CLI Scripts Available

Bash scripts in [scripts/](scripts/) for cluster management — [`create-cluster.sh`](scripts/create-cluster.sh), [`list-clusters.sh`](scripts/list-clusters.sh), [`cluster-info.sh`](scripts/cluster-info.sh), [`delete-cluster.sh`](scripts/delete-cluster.sh) — and [`psql-connect.sh`](scripts/psql-connect.sh) for connections, plus [`tenant_query.py`](scripts/tenant_query.py). **ALWAYS** prefer `scripts/create-cluster.sh` for cluster creation. See [references/scripts-guide.md](references/scripts-guide.md) for usage. For bulk data loading, see [Loading data into Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/loading-data.html).

---

## Quick Start

1. **Explore:** list tables and columns with `./scripts/psql-connect.sh --cluster <id> --user <role> --command "..."` (`--admin` until a scoped role exists) against `information_schema` — see [database-tools.md](references/database-tools.md).
2. **Query:** use `psql-connect.sh` (or the language connector in app code) for SELECT queries. **MUST** include `tenant_id` in WHERE for multi-tenant apps. **MUST** build SQL with `safe_query.build()` — see [input-validation.md](references/input-validation.md).
3. **Schema changes:** use `./scripts/psql-connect.sh --admin` (or the language connector with the IAM admin auth token). One DDL per transaction; `CREATE INDEX ASYNC` in a separate statement. Use `dsql-lint` to validate first. `ALTER COLUMN TYPE`, `SET NOT NULL`, or adding or dropping a primary key → Table Recreation Pattern (Workflow 6).
4. **Bulk load data:** use `aurora-dsql-loader` for CSV/TSV/Parquet — load [data-loading.md](references/data-loading.md) for details. Check the inferred schema on a sample load first.

---

## Performance Routing

When the user reports a performance problem, use this table to select the correct workflow:

| User signal | Route to |
| --- | --- |
| General performance complaint, "cluster is slow", "something changed", latency regression, no specific query identified | **Workflow 13** (System Diagnostics) — observe via CloudWatch first |
| Specific query or query_id to investigate, "explain this plan", "why is this query slow" | **Workflow 8** (Query Plan Explainability) — direct EXPLAIN analysis |
| OCC conflicts, commit errors, retry storms | **Workflow 13** (System Diagnostics) — confirm via CW metrics before investigating |
| "Where is compute time spent" | **Workflow 13** (System Diagnostics) — identify top contributors first |

**Rule:** When in doubt, start with Workflow 13. It identifies specific queries to investigate and routes to Workflow 8 with context.

## Common Tasks

### Workflow 0: Verify Dependencies

Check for required tools and warn the user if any are missing.

**Constraints:**

- You MUST verify the tools in the [scripts-guide.md](references/scripts-guide.md) prerequisites are available before proceeding: `psql`/libpq 16 or later (on 14–15, pass `--ca-file <CA file>` to `psql-connect.sh`) and the AWS CLI v2 IAM auth token commands
- You SHOULD also confirm the AWS MCP Server is available when the user's decision depends on a precise service limit; if absent, use the defaults in [documentation-tools.md](references/documentation-tools.md) and note that limits should be verified against DSQL documentation
- You MUST inform the user about any missing tools with a clear message
- You MUST ask if the user wants to proceed despite missing tools
- You MUST use the scoped (non-admin) IAM auth token for read-only diagnostics whenever the user has a scoped role configured; reserve the IAM admin auth token for cluster setup, role grants, and DDL
- For cluster lifecycle (create / inspect / delete), see [Workflow 0a](#workflow-0a-cluster-lifecycle)
- Before writing application code, ALSO verify the language-specific DSQL Connector per [Workflow 0b](#workflow-0b-verify-language-connector)

### Workflow 0a: Cluster Lifecycle

**SHOULD** use the bundled scripts for cluster create, inspect and delete — they issue atomic `aws dsql` CLI calls and process outputs; see [scripts-guide.md](references/scripts-guide.md). In MCP-only environments (no shell access), make the equivalent calls through the AWS MCP Server's `aws___run_script` tool (`call_boto3`) — the payloads and the readiness polling are in [mcp-tools.md](references/mcp-tools.md). Before a delete (`delete-cluster.sh --force` or `DeleteCluster`), **MUST** get explicit user confirmation that names the cluster id, and **MUST NOT** disable deletion protection without the user's confirmation. Keep deletion protection on at create unless the user explicitly asks to turn it off — a test or temporary cluster is not such a request.

### Workflow 0b: Verify Language Connector

Before writing application code, **MUST** verify the language-specific DSQL Connector is installed per [language.md](references/language.md), which lists the install line for each language and what to do when no Connector exists for the runtime. Bare drivers fail at the first 15-minute token expiry.
For a setup or how-to question, **SHOULD** answer before asking anything: the default Connector and driver from language.md, the short-lived IAM auth tokens the Connector generates per connection (15 minutes by default), and `sslmode=verify-full`, stating the assumptions (an existing cluster, the `admin` role until a scoped role exists).

---

### Workflow 1: Create Multi-Tenant Schema

MUST load [workflow-patterns.md](references/workflow-patterns.md) (Pattern 2: Create Table with Index) for step-by-step DDL sequencing and async index creation, then verify the schema with Pattern 1 (Explore Schema). Key rules: `tenant_id` in all tables, composite tenant FKs for tenant-owned parents and ordinary FKs for shared parents ([foreign-keys.md](references/foreign-keys.md)), `CREATE INDEX ASYNC` only, one DDL per transaction, arrays serialized into one column (`JSONB` preferred) — see [development-guide.md](references/development-guide.md). Write out the complete DDL first, even when no cluster is connected; ask which cluster to target, and get the user's confirmation, only before executing it. Tenant foreign keys do not replace `tenant_id` in every query's WHERE clause (Workflow 4).

### Workflow 2: Safe Data Migration

MUST load [workflow-patterns.md](references/workflow-patterns.md) (Pattern 3: Safe Data Migration) for the add-column → batch-populate → verify → index sequence. For tables exceeding 3,000 rows, also load [ddl-migrations/batched-migration.md](references/ddl-migrations/batched-migration.md). Key rules: one DDL per transaction (DSQL rejects more with `multiple ddl statements not supported in a transaction`), add column first, apply DEFAULT via separate UPDATE, batch under 3,000 rows per transaction, and resume failed batches by filtering `WHERE new_column IS NULL`. MUST validate every DDL with `dsql-lint` before executing — see [dsql-lint.md](references/dsql-lint.md); DML does not require linting.

### Workflow 3: Foreign Key Constraints

**MUST** load and follow [foreign-keys.md](references/foreign-keys.md) before creating, altering, dropping, or migrating foreign keys. For a relationship no foreign key covers, use [workflow-patterns.md](references/workflow-patterns.md) (Pattern 5: Application-Layer Foreign Key Check), building all SQL with `safe_query.build()` — see Workflow 4a.

### Workflow 4: Query with Tenant Isolation

1. **MUST** authorize the caller against the tenant — format validation does not establish authorization
2. **MUST** build SQL with [`safe_query.build()`](scripts/safe_query.py) — use `allow()`/`regex()` for values (emits `'v'`), `ident()` for table/column names (emits `"v"`). See [input-validation.md](references/input-validation.md)
3. **MUST** include `tenant_id` in the WHERE clause; reject cross-tenant access at the application layer

### Workflow 4a: Rubric-Critical — Building SQL with User Input

Whenever constructing SQL for `psql -c "..."` (or any equivalent ad-hoc query path) with any value that is not a developer-controlled literal — tenant IDs, entity IDs, sort columns, directions, status enums, free-text descriptions, request params — you MUST use [`safe_query.build()`](scripts/safe_query.py). The `psql -c` flag takes raw SQL strings; it does NOT accept bound parameters. When using a Postgres driver (psycopg, pgx, etc.) in application code, prefer the driver's native parameter binding; `safe_query` is the canonical fallback whenever you must build a raw SQL string. Validation via `safe_query` is the primary defense for raw-SQL paths.

**MUST** load [input-validation.md](references/input-validation.md) before writing any query that interpolates untrusted input. It is canonical for the validator selection table, the required imports, the five rubric-critical scenarios with worked code (untrusted `tenant_id`, batch INSERT, write paths, dynamic ORDER BY, and rejecting "just use an f-string"), and the anti-patterns the rubric fails.

### Workflow 5: Set Up Scoped Database Roles

MUST load [access-control.md](references/access-control.md) for role setup, IAM mapping, and schema permissions.

### Workflow 6: Table Recreation DDL Migration

DSQL does NOT support direct `ALTER COLUMN TYPE`, `ALTER COLUMN SET NOT NULL`, `ADD PRIMARY KEY`, or `MODIFY PRIMARY KEY` (which includes `DROP CONSTRAINT` on a primary key). For these, **MUST** load [ddl-migrations/overview.md](references/ddl-migrations/overview.md) first, then [column-operations.md](references/ddl-migrations/column-operations.md) or [constraint-operations.md](references/ddl-migrations/constraint-operations.md), and [batched-migration.md](references/ddl-migrations/batched-migration.md) for tables exceeding 3,000 rows, and present a user-approved table-recreation plan: it is destructive and requires user confirmation at each step.

`DROP COLUMN`, `SET`/`DROP DEFAULT`, `DROP NOT NULL`, adding a `CHECK` or `FOREIGN KEY` constraint `NOT VALID`, `UNIQUE USING INDEX`, `VALIDATE CONSTRAINT`, and `DROP CONSTRAINT` for a foreign key, `UNIQUE` or `CHECK` all run **in place** and do NOT need this pattern — see [ddl-migrations/overview.md](references/ddl-migrations/overview.md) and [foreign-keys.md](references/foreign-keys.md).

### Workflow 7: MySQL to DSQL Schema Migration

MUST load [mysql-migrations/type-mapping.md](references/mysql-migrations/type-mapping.md) for type mappings and feature alternatives. For DDL translation details load [mysql-migrations/ddl-operations.md](references/mysql-migrations/ddl-operations.md). For an end-to-end example load [mysql-migrations/full-example.md](references/mysql-migrations/full-example.md).

### Workflow 8: Query Plan Explainability

Explains why the DSQL optimizer chose a particular plan. Triggered by slow queries, high DPU, unexpected Full Scans, or plans the user doesn't understand. A structured Markdown diagnostic report is the required deliverable — run the workflow end-to-end before answering.

MUST load [query-plan/workflow.md](references/query-plan/workflow.md) at entry — it defines trigger criteria, context disambiguation, routing, and the phased workflow (Phase 0–4): capture the plan (plain `EXPLAIN` first for expensive or slow queries, then `EXPLAIN ANALYZE VERBOSE`), gather catalog evidence, run the conditional GUC experiments, then report. It specifies which reference files to load at each phase.

**Safety.** Plan capture is read-only: use the scoped (non-admin) IAM auth token when a scoped role is configured, rewrite DML to SELECT, and MUST NOT run `EXPLAIN ANALYZE` on INSERT, UPDATE, or DELETE (it executes the statement).

### Workflow 9: Validate and Migrate to DSQL

MUST load [dsql-lint.md](references/dsql-lint.md) before running `dsql-lint`. Run `uvx dsql-lint --format json --fix -` on the source SQL to validate and auto-convert. For MySQL-origin SQL, MUST cross-check against [mysql-migrations/type-mapping.md](references/mysql-migrations/type-mapping.md) even when lint returns clean. On `parse_error`, fall back to manual conversion then re-lint.

### Workflow 10: Full PostgreSQL → DSQL Schema Migration

MUST load [pg-migrations/type-mapping.md](references/pg-migrations/type-mapping.md), [pg-migrations/index-conversion.md](references/pg-migrations/index-conversion.md), [pg-migrations/schema-objects.md](references/pg-migrations/schema-objects.md), and [foreign-keys.md](references/foreign-keys.md). Run `uvx dsql-lint --format json --fix -` first for mechanical fixes (see [dsql-lint.md](references/dsql-lint.md)), preserve foreign-key relationships, translate unsupported source syntax or options, then apply semantic conversions from the pg-migrations references for unfixable diagnostics and patterns the linter cannot handle. Re-lint the final output before deploying, then run each DDL in its own transaction. If `dsql-lint` is unavailable, follow the Troubleshooting entry below and apply the rules stated in those references by hand.

### Workflow 11: Bulk Data Loading

Use `aurora-dsql-loader` for CSV, TSV, or Parquet loads. MUST load [data-loading.md](references/data-loading.md) before planning, running or resuming a load, and before advising on throughput or diagnosing slow loads. The loader is not bundled with this skill — install it per [Loading data into Aurora DSQL](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/loading-data.html). `--on-conflict` defaults to `do-nothing`, which silently skips duplicate keys; SHOULD pass `--on-conflict error` on the first run.

### Workflow 12: ORM Migration and Locking (Django/EF Core/Hibernate/Rails/SQLAlchemy)

Load [orm-guides/overview.md](references/orm-guides/overview.md) for adapter names, locking guidance, and framework-specific gotchas.

### Workflow 13: System Diagnostics (CloudWatch Database Insights)

Diagnose cluster performance by querying `db.active_sessions.avg` via PromQL. Detects temporal anomalies in wait event distribution, identifies regressed queries, and routes to Workflow 8 for per-query investigation. MUST load [system-diagnostics/workflow.md](references/system-diagnostics/workflow.md) at entry — it defines prerequisites, 5 diagnostic phases, temporal baselines, and the routing to Workflow 8 for identified queries.

The CloudWatch MCP server is optional: with it the agent runs the PromQL itself; without it, the commit and OCC check uses `aws cloudwatch get-metric-data` and the user runs the PromQL in CloudWatch Query Studio or reads Database Insights. Setup and region requirements: [mcp-setup.md](references/mcp-setup.md).

---

## Security Considerations

This section consolidates key security controls. For detailed guidance, see the linked reference files.

1. **IAM auth token expiry:** IAM auth tokens expire after 15 minutes. Always generate fresh tokens per connection or implement periodic refresh. **Never persist tokens to disk** — keep them in memory only and discard after use. See [authentication-guide.md](references/auth/authentication-guide.md).
2. **Scoped Roles Over Admin:** Use scoped database roles with `dsql:DbConnect` for all application connections. Reserve the `admin` role strictly for initial cluster setup (creating roles, granting permissions). Revoke `dsql:DbConnectAdmin` from setup IAM roles once scoped roles are established. See [access-control.md](references/access-control.md).
3. **Encryption in Transit:** SSL/TLS is enforced server-side. Use `sslmode=verify-full` (default in `psql-connect.sh` and most DSQL connectors, but not the Python connector — there pass `sslmode="verify-full"` plus `sslrootcert=<Amazon Root CA file path>`, not `system`; see [language.md](references/language.md)) to validate the server certificate against DSQL's CA, preventing MITM attacks. **MUST NOT** lower `sslmode` to `require` or skip verification; when the client has no trusted CA bundle, point `sslrootcert` (or `psql-connect.sh --ca-file`) at a file with the Amazon Root CAs — see [troubleshooting.md](references/troubleshooting.md).
4. **Encryption at Rest:** Aurora DSQL encrypts all data at rest using AWS-managed keys by default. No additional configuration is required; verify encryption status in cluster properties when compliance frameworks require attestation.
5. **Audit Logging via CloudTrail:** Enable CloudTrail logging for DSQL API calls, plus data events for connection attempts (off by default), to monitor cluster configuration changes and failed authentication attempts. Configure CloudWatch alarms for suspicious activity. Enable encryption on CloudWatch Log Groups used for DSQL monitoring using a KMS key to protect potentially sensitive query metadata. See [authentication-guide.md](references/auth/authentication-guide.md).
6. **Write Paths Demand Strict Validation:** Mutating SQL (UPDATE, DELETE, DDL) issued from scripts, cron jobs, or admin tools is the highest-stakes injection surface. Every write path **MUST** route through `safe_query.build()` (or the driver's native parameter binding when using a Postgres driver in application code).
7. **Input Validation Is the Primary Defense:** `safe_query.build()` is the primary defense against SQL injection on raw-SQL paths. Every value from untrusted input — tenant IDs, entity IDs, sort columns, free text — **MUST** pass through a validator (`allow`, `regex`, `ident`, `keyword`, `integer`, `literal`). Do not use f-strings, `.format()`, or concatenation. See [input-validation.md](references/input-validation.md).
8. **Multi-Tenant Isolation as a Hard Contract:** When the workload uses tenant scoping (Workflow 4), `tenant_id` **MUST** appear in the WHERE clause of every read and write touching tenant-owned tables, and the application **MUST** authorize the caller against that `tenant_id` before issuing the query — format validation alone does not establish authorization. Omitting `tenant_id` from a WHERE clause, or scoping to a tenant value the caller has not been authorized for, is a cross-tenant data exposure. This boundary is enforced by the skill, not by DSQL — verify every data-access path scopes to the authenticated tenant before deployment. See [access-control.md](references/access-control.md) and Workflow 4.

---

## Troubleshooting

- **AWS MCP Server returns no results:** Use the default limits in [documentation-tools.md](references/documentation-tools.md) and note that limits should be verified against [DSQL documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/).
- **OCC serialization error (`40001`):** Retry with backoff, and keep `(OC001)` in the loop too — see [occ-retry-patterns.md](references/occ-retry-patterns.md).
- **`dsql-lint` unavailable:** See the Error Handling section of [dsql-lint.md](references/dsql-lint.md). Do not silently skip validation — inform the user and require explicit confirmation before proceeding with manual rules from [development-guide.md](references/development-guide.md).
- **Foreign key violation (`23503`):** Correct the relationship or referential action; **MUST NOT** send it through the `40001` retry loop — see [troubleshooting.md](references/troubleshooting.md).
- **CloudWatch MCP server missing or its tools not callable (Workflow 13):** Do not guess AAS values — use the CLI and console fallback in [system-diagnostics/workflow.md](references/system-diagnostics/workflow.md); if the server was enabled mid-session, restart the session.
- **Transaction exceeds limits:** Split batches under 3,000 rows and 10 MiB; size is checked at `COMMIT` — see [limits-and-error-codes.md](references/limits-and-error-codes.md) to size them and [batched-migration.md](references/ddl-migrations/batched-migration.md) for the pattern.
- **Authentication fails on new connections after working earlier:** the token expired; open connections are unaffected. Generate a fresh token per connection, or use the Connector — see [authentication-guide.md](references/auth/authentication-guide.md). See [troubleshooting.md](references/troubleshooting.md) for other issues.

---

## Additional Resources

- [Aurora DSQL Documentation](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/)
- [DSQL Connectors, Drivers, and ORM Samples (official)](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/aws-sdks.html)
- [PostgreSQL Compatibility](https://docs.aws.amazon.com/aurora-dsql/latest/userguide/working-with-postgresql-compatibility.html)
- [CloudFormation Resource](https://docs.aws.amazon.com/AWSCloudFormation/latest/UserGuide/aws-resource-dsql-cluster.html)

## Handoff from aws-database-selection

This skill can be invoked directly, or it can be entered from the `aws-database-selection` parent skill after that skill has run a requirements interview and produced a `requirements.json` artifact. When you see a backtick-wrapped path matching `aws_dbs_requirements/*/requirements.json` in recent conversation, follow the entry protocol in `aws-database-selection/references/handoff-contract.md`:

1. Read the artifact using `file_read`.
2. Validate it against `aws-database-selection/references/workload-primary-artifact.schema.json`. If malformed or unreadable, tell the user and proceed without it.
3. Acknowledge what's relevant in one or two **bold** sentences, citing high-level facts from the artifact (dominant shapes, hard constraints, migration context) — do not parrot the entire artifact back.
4. Scope-check: this skill is scoped to Aurora DSQL schema, query plans, IAM auth, multi-tenant patterns, MySQL-to-DSQL and PostgreSQL-to-DSQL migration. If the artifact's `workload_primaries.dominant_shapes` or `migration_context` don't match that scope, emit weak backpressure per the handoff contract: suggest `amazon-aurora` for Aurora PostgreSQL / MySQL, `rds-oss` for RDS engines, or go back to `aws-database-selection` if multi-region strong SQL consistency isn't required, then ask the user whether to go back or proceed anyway. Do not silently misuse the artifact.
5. Proceed with this skill's native workflow, citing artifact paths as evidence when recommendations are grounded in the requirements.

All user-facing output from this skill follows the markdown-primitives-only formatting convention in the handoff contract: bold labels, backticks for paths and enum values, bullet lists for alternatives, no ASCII art or box-drawing characters.
