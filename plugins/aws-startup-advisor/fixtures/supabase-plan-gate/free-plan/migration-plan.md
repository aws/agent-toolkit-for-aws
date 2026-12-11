# Supabase to Aurora PostgreSQL Migration Plan

## Migration Plan Summary

Verdict: **Proceed with conditions**

Migration path: Offline · Mode: Fast Path

Estimated monthly Aurora cost: $78 for the recommended Serverless v2 option, against $0 on Supabase today, so this migration adds cost.

### Conditions

Plan conditions

- The AWS account is shared with other teams, so confirm that new resources cannot collide with theirs

Aurora option conditions

No conditions apply.

### What would change this

Plan

- Live pricing at cutover differs materially from this estimate

Aurora option

- Steady load makes a 1-year Reserved Instance the cheaper choice

Next step: Plan confirmed. Mobilize is next.

## Source Database Inventory

Table: Source database inventory from automated discovery

| ID | What | Result |
| --- | --- | --- |
| D1 | Supabase project reference | tsrqponmlkjihgfedcba |
| D2 | PostgreSQL version, size, database name | PostgreSQL 15.6, 0.4 GB, database postgres |
| D3 | Object inventory | 8 tables, 0 views, 2 functions, 14 indexes, 1 trigger, 3 sequences, 3 extensions |
| D4 | Tables without primary keys | None |
| D5 | Data types flagged for DMS limits | NUMERIC 2 |
| D6 | Foreign key dependencies | 5 foreign keys |
| D7 | Row-level security | No tables with RLS enabled and no policies |
| D8 | Supabase feature usage | Auth: not used. Storage: not used. Realtime: not used. Edge Functions: not used. PostgREST or SDK: not used |
| D9 | Connectivity | Reachable over IPv4 and IPv6, not IPv6-only. IPv4 add-on unknown. Network restrictions: unknown |
| D10 | Supabase plan and compute size | Free plan, compute size unknown, region us-east-1 |
| D11 | Extension compatibility with Aurora | 3 compatible |
| D12 | Active connections | 3 active of 60 maximum |
| D13 | Performance baseline | not collected: pg_stat_statements is not enabled |
| D14 | Application stack | Express on ECS Fargate, pg driver, PgBouncer pooler |

## Supabase Features and AWS Replacements

Table: Supabase features detected, your intent, and the AWS replacement

| Feature | Detected | Your intent | AWS replacement | Status |
| --- | --- | --- | --- | --- |
| Auth | No | n/a | Not needed | Not applicable |
| Storage | No | n/a | Not needed | Not applicable |
| Realtime | No | n/a | Not needed | Not applicable |
| Edge Functions | No | n/a | Not needed | Not applicable |
| PostgREST/SDK | No | n/a | Not needed | Not applicable |
| Row-Level Security | No | n/a | Not needed | Not applicable |

## Migration Path and Strategy

Migration path: **Offline**, in Fast Path mode. The source is 0.4 GB and brief downtime is acceptable. Every table has a primary key. Data moves with a dump and restore, so no replication task is needed. The Supabase host is reachable over IPv4 and IPv6, so the source is not IPv6-only.

Validation method: row counts on every table.

### Decision table

Table: The ten migration decisions and why each was made

| Decision | Choice | Justification |
| --- | --- | --- |
| Target engine | Aurora Serverless v2 | The database is small and lightly used, so capacity can scale down when idle. Aurora also provides Multi-AZ storage replication. |
| App refactoring scope | Connection string only | The Express service already uses the pg driver with a connection string. Only the host and credentials change. |
| Connectivity method | Direct VPC | The service runs on ECS Fargate inside the VPC, so it reaches Aurora over private subnets. |
| Migration approach | Offline | The database is under 1 GB and brief downtime is acceptable, so a dump and restore is the simplest path. |
| DMS involvement | None | An offline dump and restore needs no replication task. |
| Instance sizing | Serverless v2 (0.5 to 2 ACU) | Three active connections fit the lowest capacity range. The ceiling covers occasional bursts. |
| RLS handling | N/A | No tables use row-level security. |
| Cutover strategy | Maintenance window | Writes stop, the dump is restored, the service is repointed, and traffic resumes. |
| Rollback strategy | Basic fallback | The original database stays untouched, so the service can point back to it if validation fails. |
| Cost estimation scope | Database only | No Supabase platform features are in use, so no replacement services are needed. |

## Target Aurora Configuration

Table: Proposed Aurora PostgreSQL cluster settings

| Setting | Value |
| --- | --- |
| Region | us-east-1 |
| AWS account | 111122223333, non-production, shared with other teams: yes |
| Cluster | New cluster named inventory-svc-aurora |
| Existing resources found | cluster inventory-svc-aurora-old: Named after this app and has no instance, so it may be left over from an earlier attempt. |
| Engine version | Aurora PostgreSQL 15 (newest available minor, confirmed at Mobilize) |
| Database name | postgres |
| Capacity | Serverless v2, 0.5 to 2 ACU, on Graviton |
| Availability | Multi-AZ with a reader instance |
| Encryption | Enabled |
| Backup retention | 7 days |
| Access from outside the VPC | Not used. Connectivity method: Direct VPC |

## Network and Connectivity Plan (Preliminary)

This section is preliminary. It records what Assess learned. Mobilize Decision 0 verifies subnets and CIDRs with your consent before anything is created.

- Aurora stays private. Public database access stays off, and no exception has been requested.
- Connectivity method (Assess Decision 3): Direct VPC. The service runs on ECS Fargate inside the VPC, so it reaches Aurora over private subnets.
- Inbound port 5432 is allowed only from the application security group, and SSL is enforced on every connection.

## Estimated Monthly Cost Comparison

Every figure is an estimated monthly cost in USD for us-east-1. Aurora option totals cover the database cluster only. Each figure is rounded separately, so the parts may not add up to the total.

Pricing source: AWS Pricing MCP server, live, as of 2026-05-12

Illustrative figures for a golden fixture. The two Savings Plan options are approximate: they use the maximum published discounts, not live prices.

Supabase today: $0 estimated monthly, as read through the Supabase MCP.

Source of the Supabase figure: the plan read through the Supabase MCP.

Supabase today is $0 per month, so this migration adds cost. It does not save money.

A Free project has no automatic backups or point-in-time recovery and is paused after one week of inactivity (Supabase pricing page, checked 2026-10-21). Aurora keeps automated backups with point-in-time restore for the retention period you choose, and the cluster stays available all the time. That is a change in what you get, not a saving.

### Source versus recommended Aurora option

Table: Estimated monthly cost: Supabase today versus the recommended Aurora option, by component

| Component | Supabase today | Aurora (Serverless v2) | Notes |
| --- | --- | --- | --- |
| Compute | $0 | $74 | Free plan. Serverless v2, two instances for Multi-AZ |
| Storage | $0 | $0 | Free plan |
| I/O | $0 | $1.00 | Free plan |
| Backup | $0 | $0 | Free plan. Seven-day retention |
| Data transfer | $0 | $3 | Free plan |
| Total | $0 | $78 | Database cluster only |

### Aurora pricing options

Table: Estimated monthly cost: Aurora pricing options, database cluster only

| Option | Commitment | Compute | Other | Total | Versus Supabase today | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| Provisioned On-Demand | None | $106 | $4 | $110 | Adds cost |  |
| Provisioned 1-year Reserved Instance | 1 year | $71 | $4 | $75 | Adds cost |  |
| Provisioned 3-year Reserved Instance | 3 years | $49 | $4 | $53 | Adds cost |  |
| Database Savings Plan 1-year | 1 year | $80 | $4 | $84 | Adds cost | Approximate. Savings Plan rates are published maximum discounts, not live prices. |
| Serverless v2 | None | $74 | $4 | $78 | Adds cost | Recommended |
| Serverless v2 with Savings Plan | 1 year | $62 | $4 | $66 | Adds cost | Approximate. Savings Plan rates are published maximum discounts, not live prices. |

Unit rate: Serverless v2 ACU-hour $0.12/ACU-hr.

### Recommended option

Recommended: Serverless v2 at $78 estimated monthly. Confidence: medium.

Rationale: No commitment, and capacity scales down when the small database is idle.

### Why Aurora costs more

The recommended option costs more than the current Supabase bill. These are the capabilities that account for the difference:

- Multi-AZ storage replication across Availability Zones with automatic failover
- Automated backups with point-in-time restore for the retention period you choose
- A managed cluster that stays available and does not pause after inactivity

## Top Risks

Table: Top migration risks with impact, likelihood, and mitigation

| Risk | Impact | Likelihood | Mitigation |
| --- | --- | --- | --- |
| Data loss during migration | Critical | Low | Keep the source intact until exact row counts match on Aurora |
| Extended downtime | High | Medium | Rehearse the dump and restore, and schedule the maintenance window for a low-traffic period |
| Performance degradation on target | Medium | Medium | Baseline the source, right-size the target, tune after migration |
| Extension incompatibility | Medium | Low | Audit extensions early, verify on target, find alternatives |

## Rollback Plan

Strategy (Assess Decision 9): **Basic fallback**. The original database stays untouched, so the service can point back to it if validation fails.

Any transactions written to Aurora after cutover are lost.

1. Revert the application to the source database.
2. Disable maintenance mode.
3. Verify the application works against the source database.
4. Investigate the issue before attempting cutover again.

The Supabase source stays in place until the stabilization period ends.

## Cutover Plan

Strategy (Assess Decision 8): **Maintenance window**. Writes stop, the dump is restored, the service is repointed, and traffic resumes.

1. Stop application writes (maintenance mode).
2. Run the final copy and compare exact row counts between Supabase and Aurora.
3. Reset sequences on Aurora.
4. Update the application connection configuration to the Aurora endpoint and redeploy.
5. Verify application health: logs, read and write operations, and critical flows.

CUTOVER GATE: Do not announce "ready for cutover" until both are true: data replication or copy is complete and validated, and application refactoring is complete and tested against Aurora on a preview or staging deployment.

## Phases and Gates

1. **Assess.** Entry: none. Exit: plan validated and confirmed by you.
2. **Mobilize.** Entry: Assess completed. The Mobilize Decision 0 network assessment comes first. Exit: target ready and reachable.
3. **Migrate.** Entry: Mobilize completed. Exit: data migrated and validated, application switched to Aurora, and source decommissioned. The CUTOVER GATE must pass first.
4. **Modernize.** Entry: Migrate completed. Exit: optimization and cost review done.

## Assumptions and Open Items

### Assumptions

Table: Answers that were defaulted, with what each one decides

| ID | Assumption | Value applied | What it decides |
| --- | --- | --- | --- |
| Q3 | Environment and criticality | Production, single database | Multi-AZ is proposed for the cluster |
| Q4 | Migration drivers | None recorded | Cost interpretation weighs all drivers equally |
| Q6 | Compliance and data residency | None stated | No compliance-driven controls are added to the plan |
| Q7 | Availability and DR posture | Multi-AZ for production | The cluster is created with a second instance in another Availability Zone |
| Q12 | Cost scope and commitment tolerance | Compare all six options | The cost comparison includes commitment options |
| Q17 | Workload shape | Derived from the connection count | Sets the Serverless v2 ACU range |

### Deferred to later phases

Table: Questions that are asked in a later phase

| ID | Question | Asked at |
| --- | --- | --- |
| Q13 | Target VPC and subnets | Mobilize Decision 0 |
| Q20 | Execution method for DDL and dumps | Mobilize Decision 1 |
| Q24 | Cutover, rollback, and decommission details | Migrate gate |
| Q25 | Modernize priorities | Modernize gate |

### Open items

- The plan condition in the summary stays open until it is resolved or accepted.
- Existing resources were found in the target account (cluster inventory-svc-aurora-old). Decide whether to reuse them or create new ones: restoring into an existing cluster can collide with contents this plan does not know.

## Approvals

No AWS resource is created and no application code changes before the plan is confirmed.

Plan confirmed: yes

Approver: Platform lead

Confirmed on: 2026-05-12

_Draft for review; verify figures before sign-off._
