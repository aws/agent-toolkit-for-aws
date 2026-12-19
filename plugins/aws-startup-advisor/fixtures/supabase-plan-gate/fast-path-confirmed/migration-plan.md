# Supabase to Aurora PostgreSQL Migration Plan

## Migration Plan Summary

Verdict: **Proceed with conditions**

Migration path: Offline · Mode: Fast Path

Estimated monthly Aurora cost: $78 for the recommended Serverless v2 option. Current Supabase cost unknown, so a saving or an increase cannot be stated.

### Conditions

Plan conditions:

- The AWS account is shared with other teams, so confirm that new resources cannot collide with theirs

Aurora option conditions:

No conditions apply.

### What would change this

Plan:

- Live pricing at cutover differs materially from this estimate

Aurora option:

- Steady load makes a 1-year Reserved Instance the cheaper choice

Next step: Plan confirmed. Mobilize is next.

## Source Database Inventory

Source database inventory from automated discovery.

| ID | What | Result |
| -- | ---- | ------ |
| D1 | Supabase project reference | tsrqponmlkjihgfedcba |
| D2 | PostgreSQL version, size, database name | PostgreSQL 15.6, 0.4 GB, database postgres |
| D3 | Object inventory | 8 tables, 0 views, 2 functions, 14 indexes, 1 trigger, 3 sequences, 3 extensions |
| D4 | Tables without primary keys | None |
| D5 | Data types flagged for DMS limits | NUMERIC 2 |
| D6 | Foreign key dependencies | 5 foreign keys |
| D7 | Row-level security | No tables use RLS |
| D8 | Supabase feature usage | No Auth, Storage, Realtime, Edge Functions, or PostgREST use detected |
| D9 | Connectivity | Reachable over IPv4 and IPv6, not IPv6-only. IPv4 add-on status unknown |
| D10 | Supabase plan and compute size | Plan unknown, compute unknown, region us-east-1 |
| D11 | Extension compatibility with Aurora | 3 compatible |
| D12 | Active connections | 3 active of 60 maximum |
| D13 | Performance baseline | not collected: pg_stat_statements is not enabled |
| D14 | Application stack | Express on ECS Fargate, pg driver, PgBouncer pooler |

## Supabase Features and AWS Replacements

No Supabase platform features are in use, so there is nothing to replace.

Supabase features detected, your intent, and the AWS replacement.

| Feature | Detected | Your intent | AWS replacement | Status |
| ------- | -------- | ----------- | --------------- | ------ |
| Auth | No | n/a | Not needed | Not applicable |
| Storage | No | n/a | Not needed | Not applicable |
| Realtime | No | n/a | Not needed | Not applicable |
| Edge Functions | No | n/a | Not needed | Not applicable |
| PostgREST/SDK | No | n/a | Not needed | Not applicable |
| Row-Level Security | No | n/a | Not needed | Not applicable |

## Migration Path and Strategy

Migration path: **Offline**, in Fast Path mode. The source is 0.4 GB and brief downtime is acceptable, so a dump and restore is the simplest path. The Supabase host is reachable over IPv4 and IPv6, so the source is not IPv6-only.

Validation method: row counts on every table.

### Decision table

The ten migration decisions and why each was made.

| Decision | Choice | Justification |
| -------- | ------ | ------------- |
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

Proposed Aurora PostgreSQL cluster settings.

| Setting | Value |
| ------- | ----- |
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

## Network and Connectivity Plan (Preliminary)

This section is preliminary. Aurora stays private and is reached over the VPC, with inbound port 5432 only from the application security group and SSL enforced.

Mobilize Decision 0 verifies subnets and CIDRs with your consent before anything is created.

## Estimated Monthly Cost Comparison

Every figure is an estimated monthly cost in USD for us-east-1. Aurora option totals cover the database cluster only, and no replacement services are in scope. Each figure is rounded separately, so the parts may not add up to the total.

Pricing source: AWS Pricing MCP server, live, as of 2026-05-12

Illustrative figures for a golden fixture. The two Savings Plan options are approximate: they use the maximum published discounts, not live prices.

Current Supabase cost is unknown; savings or increase cannot be stated.

Source of the Supabase figure: unknown.

### Source versus recommended Aurora option

Estimated monthly cost: Supabase today versus the recommended Aurora option, by component.

| Component | Supabase today | Aurora (Serverless v2) | Notes |
| --------- | -------------: | ---------------------: | ----- |
| Compute | Unknown | $74 | Aurora uses two instances for Multi-AZ |
| Storage | Unknown | $0 | |
| I/O | Unknown | $1 | |
| Backup | Unknown | $0 | Seven-day retention on Aurora |
| Data transfer | Unknown | $3 | |
| Total | Unknown | $78 | Database cluster only |

### Aurora pricing options

Estimated monthly cost: Aurora pricing options, database cluster only.

| Option | Commitment | Compute | Other | Total | Versus Supabase today | Notes |
| ------ | ---------- | ------: | ----: | ----: | --------------------: | ----- |
| Provisioned On-Demand | None | $106 | $4 | $110 | Unknown | |
| Provisioned 1-year Reserved Instance | 1 year | $71 | $4 | $75 | Unknown | |
| Provisioned 3-year Reserved Instance | 3 years | $49 | $4 | $53 | Unknown | |
| Database Savings Plan 1-year | 1 year | $80 | $4 | $84 | Unknown | Approximate. Savings Plan rates are published maximum discounts, not live prices. |
| Serverless v2 | None | $74 | $4 | $78 | Unknown | Recommended |
| Serverless v2 with Savings Plan | 1 year | $62 | $4 | $66 | Unknown | Approximate. Savings Plan rates are published maximum discounts, not live prices. |

Unit rate: Serverless v2 ACU-hour $0.12/ACU-hr.

### Recommended option

Recommended: Serverless v2 at $78 estimated monthly. Confidence: medium.

Rationale: No commitment, and capacity scales down when the small database is idle.

## Top Risks

Top migration risks with impact, likelihood, and mitigation.

| Risk | Impact | Likelihood | Mitigation |
| ---- | ------ | ---------- | ---------- |
| Data loss during migration | Critical | Low | Keep the source intact until row counts are verified |
| Extended downtime | High | Medium | Run the restore in a planned maintenance window and rehearse it first |
| Application connection failures | High | Low | Test the connection string in staging, use Secrets Manager |

## Rollback Plan

Strategy (Assess Decision 9): **Basic fallback**. The original database stays untouched, so the service points back to it if validation fails. Transactions written to Aurora after cutover would be lost, which is acceptable for a short stay on Aurora with few writes.

The Supabase source stays in place until the stabilization period ends.

## Cutover Plan

Strategy (Assess Decision 8): **Maintenance window**.

1. Stop application writes.
2. Restore the dump to Aurora and compare row counts.
3. Repoint the service to the Aurora endpoint.
4. Resume traffic and verify application health.

**CUTOVER GATE:** Do not announce "ready for cutover" until both are true: data replication or copy is complete and validated, and application refactoring is complete and tested against Aurora on a preview or staging deployment.

## Phases and Gates

1. **Assess.** Entry: none. Exit: you confirmed this plan.
2. **Mobilize.** Entry: Assess completed. The Mobilize Decision 0 network assessment comes first. Exit: infrastructure ready and connections tested.
3. **Migrate.** Entry: Mobilize completed. Exit: data validated and the service switched to Aurora. The CUTOVER GATE must pass first.
4. **Modernize.** Entry: Migrate completed. Exit: optimization and review done.

## Assumptions and Open Items

### Assumptions

Answers that were defaulted, with what each one decides.

| ID | Assumption | Value applied | What it decides |
| -- | ---------- | ------------- | --------------- |
| Q2 | Supabase plan and current monthly cost | Unknown | Savings or increase against the current bill cannot be stated |
| Q3 | Environment and criticality | Production, single database | Multi-AZ is proposed for the cluster |
| Q4 | Migration drivers | None recorded | Cost interpretation weighs all drivers equally |
| Q6 | Compliance and data residency | None stated | No compliance-driven controls are added to the plan |
| Q7 | Availability and DR posture | Multi-AZ for production | The cluster is created with a second instance in another Availability Zone |
| Q12 | Cost scope and commitment tolerance | Compare all six options | The cost comparison includes commitment options |
| Q17 | Workload shape | Derived from the connection count | Sets the Serverless v2 ACU range |

### Deferred to later phases

Questions that are asked in a later phase.

| ID | Question | Asked at |
| -- | -------- | -------- |
| Q13 | Target VPC and subnets | Mobilize Decision 0 |
| Q20 | Execution method for DDL and dumps | Mobilize Decision 1 |
| Q24 | Cutover, rollback, and decommission details | Migrate gate |
| Q25 | Modernize priorities | Modernize gate |

### Open items

- The current Supabase cost is unknown, so the plan cannot state a saving or an increase.
- Decide whether to reuse the existing cluster inventory-svc-aurora-old or create a new one. Its contents are unknown to this plan, so restoring into it could collide with them.
- No other open items.

## Approvals

No AWS resource is created and no application code changes before the plan is confirmed.

Plan confirmed: yes

Approver: Platform lead

Confirmed on: 2026-05-12

_Draft for review; verify figures before sign-off._
