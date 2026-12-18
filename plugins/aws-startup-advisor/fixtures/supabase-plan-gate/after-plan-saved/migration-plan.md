# Supabase to Aurora PostgreSQL Migration Plan

## Migration Plan Summary

Verdict: **Proceed with conditions**

Migration path: Hybrid · Mode: Full Path

Estimated monthly Aurora cost: $97 for the recommended Serverless v2 option, against $55 on Supabase today.

### Conditions

Plan conditions:

- 2 tables have no primary key (audit_log, event_queue), so they are handled offline at cutover
- 1 extension is unsupported on Aurora (pgsodium) and must be replaced or dropped before cutover
- 8 row-level security policies reference Supabase auth functions and must be rewritten

Aurora option conditions:

- Confirm the average ACU use against a representative window of production load before cutover

### What would change this

Plan:

- pgsodium turns out to be unused, which removes the extension condition

Aurora option:

- Steady load makes a 1-year Reserved Instance the cheaper choice

Next step: Confirm to continue to Mobilize, save the plan, or adjust it.

## Source Database Inventory

Source database inventory from automated discovery.

| ID | What | Result |
| -- | ---- | ------ |
| D1 | Supabase project reference | abcdefghijklmnopqrst |
| D2 | PostgreSQL version, size, database name | PostgreSQL 15.6, 4.2 GB, database postgres |
| D3 | Object inventory | 42 tables, 3 views, 11 functions, 87 indexes, 5 triggers, 9 sequences, 9 extensions |
| D4 | Tables without primary keys | 2: public.audit_log, public.event_queue |
| D5 | Data types flagged for DMS limits | ENUM 4, TSVECTOR 1, NUMERIC 6 |
| D6 | Foreign key dependencies | 31 foreign keys |
| D7 | Row-level security | 12 tables with RLS, 18 policies, 8 of them use Supabase auth functions |
| D8 | Supabase feature usage | Auth: 1200 users (email, google). Storage: 3 buckets, 5400 objects. Realtime: not used. Edge Functions: not used. PostgREST or SDK: in use |
| D9 | Connectivity | Reachable over IPv4 and IPv6, not IPv6-only. IPv4 add-on disabled. No network restrictions |
| D10 | Supabase plan and compute size | Pro plan, Small compute, region us-east-1 |
| D11 | Extension compatibility with Aurora | 8 compatible, 1 unsupported (pgsodium) |
| D12 | Active connections | 14 active of 60 maximum |
| D13 | Performance baseline | 4 slow queries, 22% average CPU (from pg_stat_statements) |
| D14 | Application stack | Next.js on Vercel, supabase-js driver, Supavisor pooler |

## Supabase Features and AWS Replacements

Supabase features detected, your intent, and the AWS replacement.

| Feature | Detected | Your intent | AWS replacement | Status |
| ------- | -------- | ----------- | --------------- | ------ |
| Auth | Yes | Amazon Cognito | Amazon Cognito | Not started |
| Storage | Yes | Amazon S3 | Amazon S3 | Not started |
| Realtime | No | n/a | Not needed | Not applicable |
| Edge Functions | No | n/a | Not needed | Not applicable |
| PostgREST/SDK | Yes | Direct PostgreSQL driver | Direct PostgreSQL driver in place of the Supabase SDK | Refactoring required |
| Row-Level Security | Yes | Keep on Aurora | Aurora PostgreSQL row-level security reading a session setting | Policies need a rewrite |

## Migration Path and Strategy

Migration path: **Hybrid**, in Full Path mode. The source is 4.2 GB and near-zero downtime is required. Tables with a primary key use native logical replication. The two tables without a primary key are copied offline at cutover. The Supabase host is reachable over IPv4 and IPv6, so the source is not IPv6-only.

Validation method: row counts plus checksums on a sample of large tables.

### Decision table

The ten migration decisions and why each was made.

| Decision | Choice | Justification |
| -------- | ------ | ------------- |
| Target engine | Aurora Serverless v2 | Load varies through the day, and Serverless v2 follows it without a commitment. Aurora gives Multi-AZ storage replication and a faster failover than a standard PostgreSQL instance. |
| App refactoring scope | SDK refactoring required | The Next.js app reads and writes through the Supabase SDK. Switching to a direct PostgreSQL driver is needed because Aurora does not expose the Supabase API layer. |
| Connectivity method | Aurora Data API | The app runs on Vercel, outside the VPC. The Data API with OIDC keeps Aurora private and avoids static AWS keys. |
| Migration approach | Hybrid | Two tables have no primary key, so they are copied offline at cutover. Tables with primary keys use native replication, and DMS carries only the tables where native replication does not apply. |
| DMS involvement | Specific tables | DMS covers only tables that have a primary key and need it. The two tables without a primary key are copied offline at cutover, and native replication handles the other tables. |
| Instance sizing | Serverless v2 (0.5 to 4 ACU) | Fourteen active connections and a 22 percent average CPU fit a low ACU range. The ceiling leaves headroom for peak traffic. |
| RLS handling | Keep on Aurora | Twelve tables use row-level security. Eight policies call Supabase auth functions and are rewritten to read a session setting instead. |
| Cutover strategy | Rolling deployment | Near-zero downtime is required. The app switches to Aurora through a staged deployment after data is validated. |
| Rollback strategy | Fall forward | A reverse stream keeps the old database in step after cutover, so the app can return to it without losing writes. |
| Cost estimation scope | Database + replacement services | Auth and Storage are in use and are moving to AWS services, so their cost is part of the comparison. |

## Target Aurora Configuration

Proposed Aurora PostgreSQL cluster settings.

| Setting | Value |
| ------- | ----- |
| Region | us-east-1 |
| AWS account | 111122223333, production, shared with other teams: no, acknowledged by you |
| Cluster | New cluster named orders-app-aurora |
| Existing resources found | None found. The source holds awsdms tables or the account holds DMS resources named after this app, which points to an earlier migration of this database. |
| Engine version | Aurora PostgreSQL 15 (newest available minor, confirmed at Mobilize) |
| Database name | postgres |
| Capacity | Serverless v2, 0.5 to 4 ACU, on Graviton |
| Availability | Multi-AZ with a reader instance |
| Encryption | Enabled |
| Backup retention | 7 days |
| Access from outside the VPC | Aurora Data API with OIDC, because the app runs on Vercel |

## Network and Connectivity Plan (Preliminary)

This section is preliminary. It records what Assess learned. Mobilize Decision 0 verifies subnets and CIDRs with your consent before anything is created.

- Aurora stays private. Public database access stays off, and no exception has been requested.
- Connectivity method (Assess Decision 3): Aurora Data API with OIDC.
- Source reachability: the Supabase host is reachable over IPv4 and IPv6 and is not IPv6-only. The IPv4 add-on is disabled.
- Security group intent: inbound port 5432 only from the application security group.
- SSL is enforced on every connection.

## Estimated Monthly Cost Comparison

Every figure is an estimated monthly cost in USD for us-east-1. Aurora option totals cover the database cluster only. Replacement services are listed separately. Each figure is rounded separately, so the parts may not add up to the total.

Pricing source: AWS Pricing MCP server, live, as of 2026-05-12

Illustrative figures for a golden fixture. The two Savings Plan options are approximate: they use the maximum published discounts, not live prices.

Supabase today: $55 estimated monthly, as you provided.

Source of the Supabase figure: stated by you.

### Source versus recommended Aurora option

Estimated monthly cost: Supabase today versus the recommended Aurora option, by component.

| Component | Supabase today | Aurora (Serverless v2) | Notes |
| --------- | -------------: | ---------------------: | ----- |
| Compute | $45 | $88 | Pro plan, Small compute, IPv4 add-on. Aurora uses two instances for Multi-AZ |
| Storage | Included in plan | $1 | |
| I/O | Included in plan | $3 | |
| Backup | $10 | $1 | Point-in-time recovery add-on on Supabase. Seven-day retention on Aurora |
| Data transfer | Included in plan | $4 | |
| Total | $55 | $97 | Database cluster only |

### Aurora pricing options

Estimated monthly cost: Aurora pricing options, database cluster only.

| Option | Commitment | Compute | Other | Total | Versus Supabase today | Notes |
| ------ | ---------- | ------: | ----: | ----: | --------------------: | ----- |
| Provisioned On-Demand | None | $106 | $9 | $115 | +109% | |
| Provisioned 1-year Reserved Instance | 1 year | $71 | $9 | $80 | +45% | |
| Provisioned 3-year Reserved Instance | 3 years | n/a | n/a | Not applicable | n/a | Not offered: commitment tolerance in Q12 is 1 year at most. |
| Database Savings Plan 1-year | 1 year | $80 | $9 | $89 | +62% | Approximate. Savings Plan rates are published maximum discounts, not live prices. |
| Serverless v2 | None | $88 | $9 | $97 | +76% | Recommended |
| Serverless v2 with Savings Plan | 1 year | $72 | $9 | $81 | +47% | Approximate. Savings Plan rates are published maximum discounts, not live prices. |

Unit rate: Serverless v2 ACU-hour $0.12/ACU-hr.

### Recommended option

Recommended: Serverless v2 at $97 estimated monthly, which is +76% versus Supabase today. Confidence: medium.

Rationale: No commitment, and capacity follows the load seen in the connection and performance baseline.

### Why Aurora costs more

The recommended option costs more than the current Supabase bill. These are the capabilities that account for the difference:

- Multi-AZ availability with a standby instance in a second Availability Zone
- Private networking inside a VPC
- Native integration with other AWS services

### Replacement services

Estimated monthly cost: replacement services, separate from the database cluster.

| Supabase feature | AWS service | Estimated monthly | Status |
| ---------------- | ----------- | ----------------: | ------ |
| Supabase Auth | Amazon Cognito | $15 | Estimated |
| Supabase Storage | Amazon S3 | $5 | Estimated |

## Top Risks

Top migration risks with impact, likelihood, and mitigation.

| Risk | Impact | Likelihood | Mitigation |
| ---- | ------ | ---------- | ---------- |
| Data loss during migration | Critical | Low | Use CDC and validation, keep the source intact until verified |
| Extended downtime | High | Medium | Use online migration (native replication or DMS CDC) |
| Performance degradation on target | Medium | Medium | Baseline the source, right-size the target, tune after migration |
| Application connection failures | High | Low | Test connection strings in staging, use Secrets Manager |
| Replication lag during cutover | Medium | Medium | Monitor lag, schedule cutover during a low-traffic window |
| Tables without a primary key (audit_log, event_queue) | High | High | Add a primary key, migrate both tables offline during cutover, or set REPLICA IDENTITY FULL on low-throughput tables, then compare their row counts after the copy |
| Extension pgsodium is unsupported on Aurora | High | High | Confirm whether pgsodium is used, then replace or drop it before cutover |
| 8 row-level security policies call Supabase auth functions | High | High | Rewrite the policies to read a session setting and test them against Aurora in staging |
| Auth and Storage replacements not started | Medium | Medium | Plan the Amazon Cognito and Amazon S3 work alongside the database migration |

## Rollback Plan

Strategy (Assess Decision 9): **Fall forward**. It suits a production database, because the application returns to a replica of the source that holds every transaction written to Aurora after cutover.

### Data-loss risk

No transactions written to Aurora after cutover are lost, because the replica receives them through a reverse stream.

### Set up before cutover

1. Create a replica of the source database.
2. Set up a DMS replication task from Aurora to that replica.
3. Test the Aurora-to-replica stream thoroughly.
4. At cutover, stop replication from the source to Aurora and keep the Aurora-to-replica stream running.

### Rollback steps

1. Stop all DMS replication tasks.
2. Point the application to the replica.
3. Verify the application works against the replica.
4. The replica becomes the new source of truth.

The Supabase source stays in place until the stabilization period ends.

## Cutover Plan

Strategy (Assess Decision 8): **Rolling deployment**. The application switches to Aurora through a staged deployment after the data is validated.

1. Confirm replication lag is near zero and row counts match between source and target.
2. Stop application writes so replication can drain.
3. Run a final row count comparison.
4. Reset sequences on Aurora, because native replication does not copy sequences.
5. Update the application connection configuration to the Aurora endpoint through a staged deployment.
6. Verify application health: logs, read and write operations, and critical flows.

**CUTOVER GATE:** Do not announce "ready for cutover" until both are true: data replication or copy is complete and validated, and application refactoring is complete and tested against Aurora on a preview or staging deployment.

## Phases and Gates

1. **Assess.** Entry: none. Exit: intake complete, cost analysis done, and you explicitly confirmed this plan.
2. **Mobilize.** Entry: Assess completed. The Mobilize Decision 0 network assessment comes first. Exit: infrastructure ready, connections tested, and the migration approach validated.
3. **Migrate.** Entry: Mobilize completed. Exit: data migrated and validated, application switched to Aurora, and source decommissioned. The CUTOVER GATE must pass first.
4. **Modernize.** Entry: Migrate completed. Exit: optimization, high availability and disaster recovery, and cost review done.

## Assumptions and Open Items

### Assumptions

Answers that were defaulted, with what each one decides.

| ID | Assumption | Value applied | What it decides |
| -- | ---------- | ------------- | --------------- |
| Q7 | Availability and DR posture | Multi-AZ for production | The cluster is created with a second instance in another Availability Zone |
| Q17 | Workload shape | Derived from connection and performance baseline | Sets the Serverless v2 ACU range |

### Deferred to later phases

Questions that are asked in a later phase.

| ID | Question | Asked at |
| -- | -------- | -------- |
| Q13 | Target VPC and subnets | Mobilize Decision 0 |
| Q20 | Execution method for DDL and dumps | Mobilize Decision 1 |
| Q21 | Source-side write actions | Mobilize |
| Q22 | Online connectivity | Mobilize Decision 0 |
| Q23 | Team experience with replication and DMS | Mobilize Decision 9 |
| Q24 | Cutover, rollback, and decommission details | Migrate gate |
| Q25 | Modernize priorities | Modernize gate |

### Open items

- The three plan conditions in the summary stay open until each is resolved or accepted.
- The Amazon Cognito and Amazon S3 replacements are planned and have not started.
- 1 table named awsdms_heartbeat was left by an earlier DMS task and is excluded from the copy and from the table counts.
- The source holds awsdms tables, which points to an earlier migration of this database. Check the account for resources it left behind before creating a new cluster.

## Approvals

No AWS resource is created and no application code changes before the plan is confirmed.

Plan confirmed: no (pending your review)

Approver: not yet recorded

_Draft for review; verify figures before sign-off._
