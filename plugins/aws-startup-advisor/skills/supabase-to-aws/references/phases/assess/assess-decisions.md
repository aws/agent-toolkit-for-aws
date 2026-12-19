> Part 1 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

# Assess Phase — PostgreSQL Migration

## Overview

The Assess phase discovers the current source database environment, evaluates compatibility with the target PostgreSQL instance (RDS or Aurora PostgreSQL), identifies platform-specific features requiring replacement, and determines the optimal migration approach.

## Migration Context

- Source: PostgreSQL databases hosted on 3rd-party platforms (Supabase, Neon, on-premises, etc.)
- Target: AWS RDS PostgreSQL or Amazon Aurora PostgreSQL
- Approach: Database-focused migration with application connection update or refactoring as needed
- Focus: Discover the source environment, assess compatibility, and select the migration strategy

## Outline

1. [Migration Decision Tree](#migration-decision-tree)
2. [Source Database Discovery](assess-analysis.md#source-database-discovery)
3. [Schema Compatibility Assessment](assess-analysis.md#schema-compatibility-assessment)
4. [Migration Approach Recommendation](assess-analysis.md#migration-approach-recommendation)
5. [Application-Database Mapping](assess-analysis.md#application-database-mapping)
6. [Performance Baseline & Sizing](assess-analysis.md#performance-baseline--sizing)
7. [Network & Security Assessment](assess-analysis.md#network--security-assessment)
8. [Deployment Platform Assessment](assess-analysis.md#deployment-platform-assessment)
9. [Parallel Execution Planning](assess-analysis.md#parallel-execution-planning)
10. [DMS Resource Planning](assess-analysis.md#dms-resource-planning)
11. [Risk Assessment](assess-analysis.md#risk-assessment)
12. [Cost Analysis (Pre-Migration)](assess-cost.md#cost-analysis-pre-migration)

## Migration Decision Tree

Use this decision tree to guide the key decisions during the Assess phase. Each decision feeds into subsequent ones — work through them in order.

### Decision 1: Target Engine — RDS PostgreSQL vs Aurora PostgreSQL

```
Is the database < 10 GB with simple, predictable workload?
├── YES → RDS PostgreSQL (lower cost for small, steady workloads)
└── NO
    ├── Is the workload highly variable or unpredictable?
    │   └── YES → Aurora Serverless v2 (auto-scales 0–256 ACU)
    └── NO
        ├── Need built-in HA with typically < 60s failover (often < 30s with replicas)?
        │   └── YES → Aurora PostgreSQL (storage-level replication, up to 15 read replicas)
        └── NO → Aurora PostgreSQL (recommended default for production migrations)
```

Default recommendation: Aurora PostgreSQL — better scalability, faster failover, storage auto-scaling.

Target engine version: the newest available minor of the source's PostgreSQL major version, unless the user pins one. State the major in the Target engine row (for example "Aurora PostgreSQL 17"); the minor is confirmed at Mobilize with `aws rds describe-db-engine-versions --engine aurora-postgresql` (read-only).

**This skill targets Aurora PostgreSQL.** When the tree ends at RDS PostgreSQL (database under 10 GB, simple and predictable workload), tell the user so before continuing. Explain the trade-off using only facts in this skill: RDS PostgreSQL is the lower-cost fit for a small, steady workload, while Aurora adds faster failover and storage auto-scaling. State plainly that this skill provisions Aurora, and that the six-option cost comparison prices Aurora only, so the plan shows no RDS figure. Do not invent RDS prices and do not add an RDS option to the comparison. If the user continues with Aurora, their choice of Aurora is the override of the RDS PostgreSQL recommendation. Record it that way in the Target engine justification, for example: "Aurora PostgreSQL, chosen by you over the RDS PostgreSQL recommendation for a database under 10 GB. This plan prices Aurora only."

### Decision 2: Application Refactoring Scope

```
Does the application use a platform-specific SDK (e.g., Supabase JS)?
├── YES → SDK refactoring required
│   ├── Does the app use the SDK for data access (CRUD queries)?
│   │   └── YES → Replace SDK with standard PostgreSQL driver (pg, Prisma, Drizzle, etc.)
│   ├── Does the app use platform auth (e.g., Supabase Auth)?
│   │   └── YES → Replace with Amazon Cognito, Auth0, or custom JWT
│   ├── Does the app use platform storage (e.g., Supabase Storage)?
│   │   └── YES → Replace with Amazon S3
│   └── Does the app use platform realtime (e.g., Supabase Realtime)?
│       └── YES → Replace with AWS AppSync or WebSocket API Gateway
└── NO → Connection string update only (minimal application changes)
```

### Decision 3: Deployment Platform Connectivity

```
Where is the application hosted? (plan and feature facts below are documented as of 2026-12-11; check the platform's current page and the user's own plan)
├── EC2 / ECS / EKS / Lambda (in VPC) → Direct private connection to Aurora ✓
├── AWS Amplify → Private VPC resources through a network connector ✓ (Pro and Pro Plus plans, not Basic)
├── Amplify Hosting (older product) → AWS lists private VPC resources as not available; use Aurora Data API
├── Vercel Enterprise → Secure Compute (bought from Vercel) with VPC peering or PrivateLink
├── Vercel Pro → AWS PrivateLink only through Vercel's paid Advanced Networking, and Aurora must sit behind a PrivateLink endpoint service. Default: Aurora Data API with OIDC
├── Vercel Free → no private path is listed on Vercel's PrivateLink page. Aurora Data API with OIDC
├── Netlify, Railway, Render → not confirmed. The Netlify and Railway pages read document static outbound IPs for allowlisting, not a private path into the user's AWS VPC. The Netlify page also says Netlify can configure a custom VPC for Functions on request and does not say that VPC reaches the user's AWS VPC. Render documents AWS PrivateLink to resources in the user's own AWS VPC, such as Aurora, on a Pro workspace or higher (https://render.com/docs/private-link, page read 2026-12-11), so read it and the user's plan before you answer. Aurora Data API if the platform can sign requests with short-lived AWS credentials
│   ├── Option A (preferred for these platforms): Use Aurora Data API (HTTPS, no VPC needed)
│   ├── Option B: The user considers moving hosting to AWS Amplify or ECS/Fargate (outside this skill)
│   └── Option C: The platform's own paid private-connectivity feature, only where its documentation names AWS PrivateLink or VPC peering
└── On-premises / self-hosted → VPN or Direct Connect to AWS VPC
```

If the user's platform or plan is not listed, or may have changed, look up that platform's current documentation before you say whether it can reach a private Aurora, cite the page, and otherwise answer "not confirmed" (research rule: `references/phases/assess/assess-analysis.md` § Deployment Platform Assessment).
Never enable public database access unless the user explicitly requires it with a valid reason. If the platform cannot reach private Aurora, use Data API. Moving hosting to AWS Amplify or ECS/Fargate is a separate decision for the user and is outside this skill.

### Decision 4: Migration Approach

```
Is downtime acceptable during migration?
├── YES (maintenance window OK)
│   └── Database size?
│       ├── < 100 GB → Offline (pg_dump/pg_restore) — simplest, most reliable
│       └── ≥ 100 GB → Offline is possible but slow; consider online for shorter window
└── NO (zero or near-zero downtime required)
    └── Do ALL tables have primary keys?
        ├── YES → Is the source reachable over IPv4 (`dig A` returns an address)?
        │   ├── NO (IPv6-only source) → The routes in `references/shared/prerequisites-and-connectivity.md` § Connectivity Routes: Facts: DMS in dual-stack mode, DMS over the IPv4 add-on and a NAT gateway (Route C), native replication over the IPv4 add-on, native replication through a relay, native replication from a publicly accessible writer. Show the facts, the user decides, no route is preselected
        │   └── YES → Native logical replication (preferred) or DMS with CDC
        │       ├── Need built-in row-by-row validation? → DMS with CDC + validation
        │       ├── Source supports logical replication? → Native logical replication (lower latency)
        │       └── Source doesn't support logical replication? → DMS with CDC
        └── NO (some tables lack PKs)
            └── Hybrid approach:
                ├── Tables WITH PKs → Native replication or DMS CDC
                └── Tables WITHOUT PKs → Offline (pg_dump per table) during cutover window
```

### Decision 5: DMS Involvement

```
Is DMS part of the migration strategy? (from Decision 4)
├── YES — DMS for full migration (full load + CDC)
│   └── Plan DMS resources: replication instance, endpoints, task, subnet group
├── YES — DMS for validation only (data migrated via native replication or pg_dump)
│   └── Create DMS validation-only task (TargetTablePrepMode: DO_NOTHING)
├── YES — DMS for specific tables only (hybrid approach)
│   └── Create DMS task with table-mapping rules for the subset of tables
└── NO — Not using DMS
    └── Plan offline validation: row counts, checksums, sample comparisons
```

### Decision 6: Instance Sizing

```
Is the workload pattern predictable and steady?
├── YES → Provisioned instance
│   ├── CPU avg < 30% on source → Start one size smaller, monitor and adjust
│   ├── CPU avg 30–60% → Match equivalent vCPU count
│   └── CPU avg > 60% → Size up; consider Graviton (db.r7g) for better price-performance
└── NO (variable, spiky, or unpredictable)
    └── Aurora Serverless v2 (auto-scales 0–256 ACU)
        └── Set min ACU based on baseline load, max ACU based on peak
```

### Decision 7: RLS Policy Handling

```
Does the source database use Row-Level Security (RLS)?
├── NO → No action needed
└── YES
    ├── Is the application moving to direct PostgreSQL connections?
    │   └── YES → Keep RLS on Aurora (natively supported) — migrate policies as-is
    └── Is the application using Aurora Data API or an API layer?
        └── YES → Consider moving authorization to the application/API layer
            └── RLS on Aurora still works but may be redundant if the API enforces access control
```

### Decision 8: Cutover Strategy

```
Was an online migration approach selected? (from Decision 4)
├── YES (CDC is running)
│   ├── Can you do a rolling deployment? (preview/staging → promote to production)
│   │   └── YES → Rolling cutover (Option A in Migrate phase) — lowest risk
│   └── NO → Merge-and-deploy cutover (Option B in Migrate phase)
└── NO (offline migration)
    └── Schedule maintenance window
        ├── Stop writes → dump → restore → switch connection → verify
        └── Window size depends on database size (estimate from pg_dump timing)
```

### Decision 9: Rollback Strategy

```
Is this a production-critical database? (Q3 `production` or `business-critical` is YES, `development` or `staging` is NO)
├── YES
│   ├── Can you provision a fall-forward replica (A')? → Strategy 2: Fall Forward (recommended)
│   ├── Is the system multi-tenant / partitioned? → Strategy 3: Dual Write
│   └── Neither practical? → Strategy 4: DMS Bidirectional Replication
└── NO (dev/staging/non-critical)
    └── Strategy 1: Basic Fallback (revert connection string, accept post-cutover data loss)
```

### Decision 10: Cost Estimation Scope

```
Does the source platform bundle non-database features (auth, storage, realtime, functions)?
├── NO (database only) → Compare database costs only
│   └── Source compute + storage vs Aurora compute + storage + I/O + backup
└── YES (bundled platform features)
    ├── Are you replacing those features with AWS services?
    │   ├── YES → Include replacement service costs in the comparison
    │   │   └── Auth → Cognito, Storage → S3, Realtime → AppSync, Functions → Lambda
    │   └── NO (keeping some on the source platform or using third-party)
    │       └── Include only the services you're moving to AWS
    └── Cost comparison must show:
        ├── Current total platform cost (all-in)
        ├── Aurora database cost (compute + storage + I/O + backup + transfer)
        ├── AWS replacement service costs (if applicable)
        └── Net savings or increase with notes on RI/Graviton/Serverless v2 potential
```

Default: database only. Detected replacement services are listed as not started unless the user opts in to costing them.
Use the AWS Pricing MCP server to query actual pricing — do NOT estimate from memory.

### Decision Summary Template

After working through the decisions above, document the results:

| Decision | Choice | Justification |
| -------- | ------ | ------------- |
| Target engine | Aurora PostgreSQL / Aurora Serverless v2, source major version (newest available minor, confirmed at Mobilize; when Decision 1 recommended RDS PostgreSQL, the user's choice of Aurora is the override of that recommendation, see Decision 1) | |
| App refactoring scope | Connection string only / SDK refactoring required | |
| Connectivity method | Direct VPC / Aurora Data API / VPN | |
| Migration approach | Offline / Native replication / DMS CDC / Hybrid | |
| DMS involvement | Full migration / Validation only / Specific tables / None | |
| Instance sizing | Provisioned (instance type) / Serverless v2 (min–max ACU) | |
| RLS handling | Keep on Aurora / Move to application layer / N/A | |
| Cutover strategy | Rolling deployment / Merge and deploy / Maintenance window | |
| Rollback strategy | Basic fallback / Fall forward / Dual write / Bidirectional | |
| Cost estimation scope | Database only / Database + replacement services | |

End the `Justification` cell of the `Migration approach` row with the one-line Amplify record from `references/shared/aws-amplify-when-it-fits.md` ("Record in the plan"): `Another route offered: none.` when the pointer was not shown, or the line with the user's choice when it was.

Present this summary to the customer for review before proceeding to the Mobilize phase.
