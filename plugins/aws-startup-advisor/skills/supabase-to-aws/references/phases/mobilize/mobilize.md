> Part 1 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

# Mobilize Phase — PostgreSQL Migration

## Overview

The Mobilize phase provisions the target PostgreSQL environment (Aurora or RDS), migrates the schema, configures the source database for replication, sets up the chosen migration tooling (native logical replication and/or AWS DMS), and runs a pilot migration to validate the approach before full execution.

## Migration Context

- Source: PostgreSQL databases hosted on 3rd-party platforms (Supabase, Neon, on-premises, etc.)
- Target: AWS RDS PostgreSQL or Amazon Aurora PostgreSQL
- Approach: Database-focused migration with application connection update or refactoring as needed
- Focus: Provision the target, migrate the schema, configure replication, and validate with a pilot
- Source secret: the user creates the DMS source secret in Secrets Manager. It holds the source password, which the agent never receives (`mobilize-replication.md` Step 1)

## Outline

1. [Mobilize Decision Tree](#mobilize-decision-tree)
2. [Target Environment Setup](mobilize-target.md#target-environment-setup)
3. [Schema Migration](mobilize-target.md#schema-migration)
4. [ENUM Types (DMS Requirement)](mobilize-replication.md#enum-types-dms-requirement)
5. [Source Database Configuration](mobilize-replication.md#source-database-configuration)
6. [Native Logical Replication Setup](mobilize-replication.md#native-logical-replication-setup)
7. [AWS DMS Setup (Fallback Path)](mobilize-replication.md#aws-dms-setup-fallback-path)
8. [DMS Validation Setup](mobilize-replication.md#dms-validation-setup)
9. [Pilot Migration](mobilize-replication.md#pilot-migration)
10. [Final Step: Mobilize Report](#final-step-mobilize-report)

## Quick Navigation

| Decision | Summary |
| -------- | ------- |
| Decision 0 | Network assessment — MANDATORY before provisioning any resource |
| Decision 1 | Schema migration method (DMS auto-create vs pre-create vs pg_dump) |
| Decision 2 | Schema export scenario (simple, ENUM-aware, partitioned, complex) |
| Decision 3 | Replication path setup (native / DMS / hybrid / offline) |
| Decision 4 | DMS logical decoding plugin (test_decoding vs pglogical) |
| Decision 5 | DMS target table preparation mode |
| Decision 6 | Foreign key handling for DMS full load |
| Decision 7 | Index and constraint creation timing |
| Decision 8 | Trigger handling during DMS migration |
| Decision 9 | Pilot migration scope |
| Decision 10 | DMS validation strategy |
| Decision 11 | Sequence handling |
| Decision 12 | Application database role (not the administrator user) |
| Record the DMS decisions | Write `decisions.dms` and validate it before any DMS command |
| Final Step | Render and validate the Mobilize report before the phase is completed |

## Mobilize Decision Tree

Use this decision tree to guide the key decisions during the Mobilize phase. These decisions build on the Assess phase outcomes and determine how the target environment, schema, replication, and pilot are configured.

### Decision 0: Network Assessment (MANDATORY before provisioning)

**CRITICAL**: Complete this assessment BEFORE creating Aurora, DMS, or any VPC resources. Provisioning without this assessment leads to delete/recreate cycles.

**Step 0: Check the AWS account.** Read `target.account` in `preferences.json`. If `environment` is `production` or `unknown` and `acknowledged` is not true, stop: ask the user to acknowledge working in that account, recommend a least-privilege role, and record `target.account.acknowledged: true`. Do not create or change anything until it is true. If `shared` is true, check that new resource names cannot collide with other teams' resources.

**Step 1: Detect source connectivity:**

```bash
# Check if source has IPv4 (A record)
dig A db.<project-ref>.supabase.co +short
# Check if source has IPv6 (AAAA record)
dig AAAA db.<project-ref>.supabase.co +short
```

Result determines online migration path:

- **IPv4 available** → Native logical replication (CREATE PUBLICATION + CREATE SUBSCRIPTION, Aurora connecting outbound through a NAT gateway to Supabase's IPv4 address) and DMS with CDC apply. If DMS is used, the replication instance is private (`--no-publicly-accessible`) in subnets with a NAT route (Route C), an AWS-documented option; a dry run on 2026-12-16 with a stand-in source checked its network design and commands, and the user verifies it with the Step 6 connection tests (`references/shared/prerequisites-and-connectivity.md` § DMS Replication Instance — Network Configuration). Show the facts and record the user's choice.
- **IPv6 only** → Online: DMS with CDC on a public dual-stack instance after the user agrees to the public address and its reason (Route A), DMS on a private instance with a relay host (Route B2), Route C (DMS with CDC over the Supabase IPv4 add-on and a NAT gateway, private replication instance; this is the architecture, and the user verifies it in their own environment), native replication through a relay or from a publicly accessible writer, or native replication once the IPv4 add-on and NAT provide an IPv4 route. Offline: pg_dump via bastion. The facts and the tested status of each route: `references/shared/prerequisites-and-connectivity.md` § Connectivity Routes: Facts. Steps: § Online Migration from IPv6-Only Supabase Sources. The user chooses; the agent records the choice.
Also check: Supabase network restrictions (API call), Supabase IPv4 add-on status.

**Step 2: Assess target VPC:**

```bash
# List all subnets with CIDRs, AZs, IPv6 status
aws ec2 describe-subnets --filters "Name=vpc-id,Values=<vpc-id>" \
  --query "Subnets[*].{SubnetId:SubnetId,AZ:AvailabilityZone,Cidr:CidrBlock,Ipv6:Ipv6CidrBlockAssociationSet[0].Ipv6CidrBlock}"

# Check route tables for each subnet (identify private vs public)
aws ec2 describe-route-tables --filters "Name=vpc-id,Values=<vpc-id>" \
  --query "RouteTables[*].{RTId:RouteTableId,DefaultRoute:Routes[?DestinationCidrBlock=='0.0.0.0/0'].[GatewayId,NatGatewayId]}"
# A `nat-` ID in the second position means the default route targets a NAT gateway; an `igw-` ID in the first means an internet gateway

# Check for NAT gateways
aws ec2 describe-nat-gateways --filter "Name=vpc-id,Values=<vpc-id>" "Name=state,Values=available"

# Check existing resources in each subnet
aws ec2 describe-network-interfaces --filters "Name=subnet-id,Values=<subnet-id>" \
  --query "length(NetworkInterfaces)"
```

**Step 3: Determine Aurora subnet placement:**

```
Are there existing private subnets (no IGW route) in 2+ AZs with no conflicting resources?
├── YES → Use them for Aurora DB subnet group
└── NO
    ├── Are there subnets with only migration-related resources that can be converted?
    │   └── YES → Convert to private (change route table)
    └── NO → Create new private subnets
        ├── Calculate available CIDR blocks (see Subnet CIDR Calculation below)
        ├── Need minimum 2 subnets in different AZs
        └── Present proposed CIDRs to user for approval
```

**Step 4: Determine migration connectivity path:**

For an IPv6-only source the routes are DMS in dual-stack mode (Route A, Route B2), Route C (DMS with CDC over the Supabase IPv4 add-on and a NAT gateway, private replication instance; this is the architecture, and the user verifies it in their own environment), native replication over the IPv4 add-on path or through a relay or a publicly accessible writer, and an offline dump. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status in `references/shared/prerequisites-and-connectivity.md`.
Present the facts table "Connectivity Routes: Facts" in `references/shared/prerequisites-and-connectivity.md` to the user. It has one row per route, with cost, speed, security and feature facts and a tested column. The factors are equal; the user decides, and the choice is recorded in the plan and in `decisions.network_consent`. Do not rank the routes or pick one for the user.
The DMS cost is compute only: `dms.t3.small`, Single-AZ, 168 hours at the US East (N. Virginia) on-demand rate in the [AWS DMS price list](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSDatabaseMigrationSvc/current/index.json) (published 2026-09-11, 0.0372 USD per hour, so about $6.25 per week). Rates differ by Region and instance class. Check the live [AWS DMS pricing page](https://aws.amazon.com/dms/pricing/) before quoting a figure to the user. The IPv4 add-on and NAT gateway figures are not confirmed against current pricing: check Supabase's pricing page and the AWS NAT gateway pricing before you quote them.

**Step 5: Present networking plan to user:**

Before provisioning, present:

- Proposed subnets (existing or new, with CIDRs)
- Proposed route tables and gateways
- Migration approach with cost
- Cluster capacity exactly as in the confirmed plan (`cost-estimate.json` `target.acu_min`, `target.acu_max` and `target.auto_pause`). Do not offer a different minimum unless the user changes it. If facts changed after confirmation, the `plan_confirmed` reset rule in `phases/assess/assess-confirm.md` applies
- Get explicit user approval
Record in `mobilize-results.json` under `decisions.network_consent` and `connectivity_checks` (`references/shared/stage-reports.md` § Record points).

### Subnet CIDR Calculation

Before creating subnets, ALWAYS:

```bash
# 1. List all existing subnet CIDRs
aws ec2 describe-subnets --filters "Name=vpc-id,Values=<vpc-id>" \
  --query "Subnets[*].CidrBlock" --output text

# 2. Identify VPC CIDR range
aws ec2 describe-vpcs --vpc-ids <vpc-id> --query "Vpcs[0].CidrBlock"

# 3. Calculate available ranges (avoid overlap with ANY existing subnet)
# For a /16 VPC (e.g., 172.31.0.0/16) with existing /20 subnets:
# Existing: 172.31.0.0/20, 172.31.16.0/20, 172.31.32.0/20, 172.31.48.0/20, 172.31.64.0/20, 172.31.80.0/20
# Available for /28: 172.31.96.0/28, 172.31.96.16/28, etc. (verify each doesn't conflict)

# 4. Present to user: "I'll create subnet-a (X.X.X.X/28 in AZ-a) and subnet-b (Y.Y.Y.Y/28 in AZ-b)"
# 5. Only create after user approval
```

NEVER create subnets without verifying CIDR availability first. CIDR conflicts require delete/recreate which wastes time.

### DMS Creation Checklist (Generic)

For the complete DMS creation steps with exact settings (secrets, IAM role, subnet group, security group, replication instance, endpoints), see `references/phases/mobilize/mobilize-replication.md` → "AWS DMS Setup (Fallback Path)". The connectivity rules are in `references/shared/prerequisites-and-connectivity.md` → "DMS Connectivity Prerequisites".

### Decision 1: Schema Migration Method

First, decide HOW to get the schema onto Aurora. Then decide the scenario based on schema complexity.

```
Is DMS part of the migration? (from Assess phase)
├── YES (DMS full-load or full-load-and-cdc)
│   ├── Is the schema simple? (no FKs, no CHECK constraints, no custom ENUM/domain types,
│   │   no partitions, no triggers — ONLY columns and PKs that DMS creates)
│   │   └── YES → Method A: Let DMS create tables automatically
│   │       Use TargetTablePrepMode: DROP_AND_CREATE (rule and the TRUNCATE_BEFORE_LOAD exception: Decision 5)
│   │       DMS creates tables with columns and PKs during full load
│   │       ★ Simplest — no separate schema migration step, no additional objects to manage
│   │
│   └── NO (schema has FKs, CHECK constraints, triggers, indexes, or other objects
│       beyond what DMS creates) → Method B: Pre-create schema, DMS uses DO_NOTHING
│       Export: pg_dump --schema-only from source (exclude platform schemas)
│       Import: Use one of the execution methods below (Data API, CloudShell, or EC2 bastion)
│       Then configure DMS task with TargetTablePrepMode: DO_NOTHING (rule and reasons: Decision 5)
│       Handle additional objects based on database size and type:
│       │
│       ├── Secondary indexes:
│       │   ├── Small DB (< 10 GB): Keep indexes during full load (overhead negligible,
│       │   │   full load completes in seconds/minutes regardless)
│       │   └── Large DB (≥ 10 GB): Defer indexes — create at StopTaskCachedChangesNotApplied
│       │       (speeds up full load, indexes then speed up CDC apply)
│       │
│       ├── Foreign keys:
│       │   ├── Preferred: Use AfterConnectScript: "SET session_replication_role = 'replica';"
│       │   │   on the DMS target endpoint (bypasses FK checks during full load AND CDC)
│       │   │   FKs can be added at ANY time since the DMS session bypasses them —
│       │   │   they only enforce on direct app connections after cutover
│       │   └── Fallback (if AfterConnectScript is not applicable):
│       │       Add FK constraints at StopTaskCachedChangesApplied (target is consistent)
│       │       See Decision 6 reference for details
│       │
│       ├── Triggers:
│       │   ├── Do NOT create triggers before or during migration
│       │   ├── AfterConnectScript bypasses triggers during both full load AND CDC
│       │   │   (confirmed by testing — see Decision 8 reference)
│       │   └── Create triggers ONLY after migration cutover when app writes directly to Aurora
│       │
│       ├── CHECK constraints:
│       │   └── Add at StopTaskCachedChangesApplied (target is consistent, data satisfies checks)
│       │       Or add at any time if using AfterConnectScript (DMS session bypasses checks)
│       │
│       ├── Partitioned tables:
│       │   └── Create partitioned table structure on target BEFORE DMS full load
│       │       (parent table + child partitions with correct bounds)
│       │       DMS inserts into the parent table; PostgreSQL partition routing
│       │       automatically places rows in the correct partition
│       │       Reference: https://aws.amazon.com/blogs/database/migrate-to-native-partitioned-tables-in-postgresql-10-using-aws-database-migration-service/
│       │
│       ├── Default values (e.g., DEFAULT gen_random_uuid()):
│       │   └── Include in pre-created schema — DMS inserts explicit values so defaults
│       │       don't conflict, but defaults are needed post-migration for app inserts
│       │
│       └── Sequences:
│           └── Include in pre-created schema — reset values at cutover (Decision 11)
│
└── NO (offline pg_dump/pg_restore only)
    └── Method C: Schema migrated as part of pg_dump/pg_restore
        pg_dump exports schema + data together; pg_restore applies both
        No separate schema migration step needed
```

**Execution methods for Method B** (when you need to run DDL against private Aurora):

| Method | Ease | Reliability | Cost | When to Use |
| ------ | ---- | ----------- | ---- | ----------- |
| **EC2 bastion + SSM** (recommended for automation) | High (agent provisions and runs via SSM) | Highest (full psql, scriptable) | ~$0.01/hr (t4g.nano) | Default for seamless automation without user intervention |
| **CloudShell VPC environment** (recommended for manual) | Medium (user opens console) | Highest (full psql) | Free | When user prefers manual control or cost is a concern |
| **Aurora Data API** (recommended for agent) | High (agent runs directly, no VPC needed) | High (works from anywhere, private subnets included) | Priced per million requests in 32 KB units: query the Pricing tool for the current rate. Free tier documented as of 2026-12-11: 1M requests/month for the first year (check the current page) | DDL, verification queries, and schema operations from outside VPC. Must use transactions for multi-statement sequences. |

**Aurora Data API notes:**

- Works with private Aurora clusters — calls go through AWS control plane (HTTPS), not VPC networking
- Does NOT support multi-statement queries in a single call. Use transactions: `begin-transaction` → multiple `execute-statement` → `commit-transaction`
- 45-second execution timeout per statement
- 1 MiB response size limit
- Enable with: `aws rds enable-http-endpoint --resource-arn <cluster-arn> --region <region>` (NOT `modify-db-cluster`)
- For operations exceeding these limits, use CloudShell or EC2 bastion + SSM

**Aurora PostgreSQL MCP server** — uses Data API (`rdsapi` connection method) or pgwire. Same cost as Data API when using `rdsapi`. Subject to injection filters that block `CREATE FUNCTION` with `$$`, `DROP TABLE/DATABASE/SCHEMA`, and multi-statement queries.

**Agent decision logic:**

1. If DMS is being used AND schema has ONLY columns and PKs (no FKs, no CHECK, no triggers, no indexes): use Method A (DMS creates tables). Simplest path.
2. If DMS is being used AND schema has any additional objects: use Method B (pre-create schema via Data API or CloudShell, DMS uses DO_NOTHING). Handle additional objects per Decision 1 tree above.
3. If no DMS (offline migration): use Method C (pg_dump/pg_restore handles everything).
4. Skip tables named `awsdms_*` when exporting or pre-creating the schema: they are leftovers from earlier DMS tasks (`--exclude-table='*.awsdms_*'` for `pg_dump`).
5. For running DDL against private Aurora: prefer Data API (works from anywhere, no VPC needed) or CloudShell (free). Use EC2 bastion for complex scripts that exceed Data API's 45-second timeout.

### Decision 2: Schema Export Scenario (for Method B only)

If using Method B (pre-create schema), choose the export/import approach based on schema characteristics. This decision is about HOW to get the DDL onto the target — object timing (indexes, FKs, triggers) is handled by Decision 1.

```
Does the schema have ENUM types or custom domains?
├── NO
│   ├── Does the schema have partitioned tables?
│   │   ├── NO → Scenario A: Simple schema (single pg_dump --schema-only + apply via Data API or psql)
│   │   └── YES → Scenario C: Create partitioned structure on target first (see Scenario C details below)
└── YES → Scenario B: ENUM/domain-aware schema migration
    ├── Try Scenario A first (pg_dump usually orders types correctly)
    └── If type errors → Extract types first, apply types, then apply full schema
```

Is the schema very complex with many interdependencies?

- YES → Scenario E: TOC reordering (pg_restore --use-list) for full control over object creation order

### Decision 3: Replication Path Setup

```
What migration approach was selected in the Assess phase?
├── Offline (pg_dump/pg_restore)
│   └── No replication setup needed — skip to Pilot Migration
├── Native logical replication
│   └── Set up publication + replication slot on source, subscription on target
│       └── Does the source platform support logical replication?
│           ├── YES → Proceed with native replication setup
│           └── NO → Fall back to DMS with CDC
├── DMS with CDC
│   └── Set up DMS replication instance, endpoints, and task
│       └── Proceed to Decision 3 (plugin choice)
└── Hybrid (native + DMS)
    ├── Tables WITH PKs and standard types → Native logical replication
    ├── Tables needing validation → DMS with CDC + validation
    └── Tables WITHOUT PKs → Offline (pg_dump per table at cutover)
```

### Decision 4: DMS Logical Decoding Plugin

```
Is DMS part of the migration? (from Assess Decision 5)
├── NO → Skip (not applicable)
└── YES
    ├── Is the pglogical extension available on the source?
    │   ├── NO (Supabase, Neon, most managed platforms)
    │   │   └── Use test_decoding (built into PostgreSQL, no extension needed)
    │   └── YES (RDS, Aurora, on-premises)
    │       ├── Are ALL source tables included in CDC?
    │       │   ├── YES → test_decoding is fine (no filtering advantage from pglogical)
    │       │   └── NO (only a subset of tables in CDC)
    │       │       └── Use pglogical (filters non-CDC tables at slot level, reduces WAL overhead)
    │       └── Unsure → test_decoding (safe default, always available)
    └── Set extra-connection-attributes on the source endpoint: pluginName=<choice>;heartbeatEnable=true;heartbeatFrequency=5;mapBooleanAsBoolean=true
        (mapBooleanAsBoolean: accepted on the source endpoint, rejected on the aurora-postgresql target endpoint as an extra connection attribute (observed on DMS 3.5.4 on 2026-12-15 and 2026-12-16); the target endpoint gets MapBooleanAsBoolean in its settings JSON)
```

### Decision 5: DMS Target Table Preparation Mode

This is the single statement of the rule. Other files link here. The value is recorded in `decisions.dms.target_prep_mode` (see "Record the DMS decisions" below).

```
Is DMS part of the migration?
├── NO → Skip
└── YES
    ├── Is this a reload after a failed or partial run?
    │   └── YES → Stop the task, TRUNCATE ... CASCADE every task table on the target,
    │            then DO_NOTHING (recovery steps: references/shared/troubleshooting.md,
    │            "Reload after a failed or partial run")
    ├── Did the skill preload the schema on the target (Method B: FKs, CHECKs, indexes, triggers)?
    │   └── YES → DO_NOTHING, and the target tables must be empty before the task starts
    │       ├── TRUNCATE_BEFORE_LOAD fails on tables that foreign keys reference, even on an
    │       │   empty target and even with session_replication_role = 'replica'
    │       │   (DMS log: "cannot truncate a table referenced in a foreign key constraint")
    │       ├── Do not use TRUNCATE_BEFORE_LOAD for a preloaded schema
    │       └── DO_NOTHING keeps whatever rows are there: a non-empty target gives duplicate key errors
    └── Does DMS create the tables (Method A)?
        └── YES → DROP_AND_CREATE
            ├── TRUNCATE_BEFORE_LOAD only for tables that no foreign key references
            ├── DO_NOTHING is not used for Method A: the tables do not exist yet
            └── DMS creates tables and primary keys; add secondary indexes, foreign keys and other objects after the load ([Best practices for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.html), read 2026-12-18)
```

Decision 6 (foreign key bypass) is separate and applies together with `DO_NOTHING` for a preloaded schema.

### Decision 6: Foreign Key Handling for DMS Full Load (Reference)

**This section provides detailed guidance for FK handling. Decision 1 references this for the fallback case when `AfterConnectScript` is not applicable. The bypass applies together with `DO_NOTHING` for a preloaded schema (the prep mode rule is stated once, in Decision 5). Record the choice in `decisions.dms.fk_bypass`.**

**CRITICAL — MUST be configured BEFORE starting the DMS task. Failure to handle FKs causes `Table error` on child tables during full load because DMS loads tables in parallel and child rows may arrive before parent rows exist.**

```
Does the target schema have foreign keys?
├── NO → No special handling needed
└── YES
    ├── Option A (STRONGLY recommended): session_replication_role = 'replica' via DMS target endpoint ECA
    │   ├── Add to target endpoint PostgreSQLSettings when CREATING the endpoint:
    │   │   "AfterConnectScript": "SET session_replication_role = 'replica';"
    │   ├── Bypasses FK checks, triggers, and rules during the DMS session
    │   ├── No need to drop/recreate FKs — simplest and safest approach
    │   ├── Works during both full load AND CDC phases
    │   └── After migration cutover: modify endpoint to remove AfterConnectScript
    └── Option B (NOT recommended for CDC): Manually drop FKs before load, re-add after
        ├── Fragile — dropping FKs on a live DB with CDC is complex and error-prone
        ├── Generate drop/re-add scripts from pg_constraint
        ├── Drop FKs → run DMS full load → re-add FKs
        └── Only use if session_replication_role is not available
```

**Implementation — add AfterConnectScript to target endpoint JSON:**

```json
{
  "EndpointIdentifier": "dms-ep-target-<name>",
  "EndpointType": "target",
  "EngineName": "postgres",
  "DatabaseName": "<database>",
  "SslMode": "require",
  "PostgreSQLSettings": {
    "SecretsManagerSecretId": "<target-secret-arn>",
    "SecretsManagerAccessRoleArn": "<dms-role-arn>",
    "AfterConnectScript": "SET session_replication_role = 'replica';"
  }
}
```

Note: `ALTER SYSTEM` is not allowed on RDS/Aurora — use the parameter group for `session_replication_role` if you need it cluster-wide. The DMS ECA approach is session-scoped and preferred.

### Decision 7: Index and Constraint Creation Timing (Reference)

**This section provides detailed guidance for the two-stop approach. Decision 1 references this for large databases (≥ 10 GB) where deferring indexes improves full load performance.**

DMS `full-load-and-cdc` tasks accumulate CDC changes in a cache while the full load runs. The `StopTaskCachedChanges*` settings control what happens after full load completes:

- **`StopTaskCachedChangesNotApplied = true`** — Task stops BEFORE applying cached CDC changes. Target has full-load data only (**not transactionally consistent** with source). Use this window to add **secondary indexes** — they speed up the subsequent CDC apply phase.
- **`StopTaskCachedChangesApplied = true`** — Task stops AFTER applying all cached CDC changes. Target is **transactionally consistent** at a clean boundary. Use this window to add **foreign keys** and **CHECK constraints**.

```
Are you using DMS for full load?
├── NO (pg_dump/pg_restore handles indexes automatically) → No decision needed
└── YES
    ├── Recommended: Two-stop approach for optimal performance and consistency
    │   ├── Set StopTaskCachedChangesNotApplied = true in task settings
    │   ├── Full load completes → task stops (target NOT consistent yet)
    │   ├── ACTION: Add secondary indexes now (speeds up CDC apply)
    │   ├── Resume task → DMS applies cached changes + continues CDC
    │   ├── CDC catches up (lag → 0), ready for cutover
    │   ├── Stop task with StopTaskCachedChangesApplied or cdc-stop-position commit_time
    │   ├── Target is now CONSISTENT at a transaction boundary
    │   └── ACTION: Add foreign keys and CHECK constraints now
    ├── Alternative: Single-stop approach (simpler, slightly slower CDC apply)
    │   ├── Set StopTaskCachedChangesApplied = true only
    │   ├── Full load + cached changes applied → task stops (target consistent)
    │   ├── ACTION: Add secondary indexes, FKs, and CHECK constraints together
    │   └── Resume task → CDC continues (indexes already in place)
    └── Simplest: No stop (Don't stop)
        ├── Task runs straight through full load → cached changes → CDC
        ├── Add indexes, FKs, and constraints while CDC is running
        └── Acceptable for small databases where full load is fast
```

**Do NOT add triggers at either stop point** — triggers should only be created after migration cutover (see Decision 8).

**Reference**: [Achieve transaction consistency with DMS](https://aws.amazon.com/blogs/database/achieve-transaction-consistency-on-your-target-database-when-using-multiple-tasks-with-aws-dms-replication/) — especially important when using multiple DMS tasks; use `cdc-stop-position commit_time` to stop all tasks at the same source transaction point.

### Decision 8: Trigger Handling (Reference)

**This section provides detailed guidance for trigger behavior during DMS migration. Decision 1 references this — triggers should only be created after cutover.**

**Key distinction**: The behavior of triggers during DMS migration depends on HOW `session_replication_role = 'replica'` is set:

- **Via Aurora cluster parameter group** (global): Bypasses triggers for ALL sessions on the cluster, including CDC apply. Triggers will NOT fire during CDC. Only use this if you want triggers completely disabled cluster-wide.
- **Via DMS target endpoint `AfterConnectScript`** (session-scoped): Bypasses triggers and FKs during the DMS session only. Per AWS documentation, this "has AWS DMS bypass foreign keys and user triggers to reduce the time it takes to bulk load data." During CDC phase, DMS applies changes through the same session, so triggers are also bypassed during CDC.

**IMPORTANT**: If triggers exist on the target and you want them to fire during CDC (e.g., audit triggers that should log replicated changes), do NOT use `session_replication_role = 'replica'` — instead, manually drop FKs before full load and re-add them after. However, this is rarely desired because triggers firing on replicated changes typically duplicate effects that already happened on the source.

```
Does the target schema have triggers (from schema migration)?
├── NO → No action needed
└── YES
    ├── Are triggers for audit logging or side effects?
    │   └── Do you want them to fire on replicated CDC changes?
    │       ├── NO (typical) → session_replication_role = 'replica' handles this
    │       │   Triggers are bypassed during both full load AND CDC
    │       │   Re-enable triggers ONLY after cutover (remove AfterConnectScript or
    │       │   reset parameter group), when the app writes directly to Aurora
    │       └── YES (rare) → Do NOT use session_replication_role = 'replica'
    │           Use manual FK drop/re-add instead, and keep triggers active
    │           WARNING: This may cause duplicate effects if the trigger's action
    │           already occurred on the source
    ├── Are triggers for data integrity (e.g., computed columns)?
    │   └── Same logic as above — if the source trigger already computed the value,
    │       the replicated row already has the correct value. Firing the trigger
    │       again on the target is redundant (or harmful if it overwrites with a
    │       different computation). Keep triggers bypassed during migration.
    └── Are triggers for replication or platform-specific features?
        └── Remove them entirely (they belong to the source platform, not the target)
```

**When to re-enable triggers**: ONLY after migration cutover is complete and the application is writing directly to Aurora. At that point:

1. Remove `AfterConnectScript` from the DMS target endpoint (if DMS is still running for rollback)
2. Or reset the cluster parameter group `session_replication_role` back to default
3. Verify triggers fire correctly on new application writes

### Decision 9: Pilot Migration Scope

```
Is this a multi-database migration (10+ databases)?
├── YES → Run a full pilot migration on one non-production database
└── NO
    ├── Is the team experienced with PostgreSQL replication / DMS?
    │   ├── YES
    │   │   ├── Is the database small (< 10 GB) and simple?
    │   │   │   └── YES → Skip pilot, proceed to full migration
    │   │   └── NO → Run a table-level pilot (3–5 representative tables)
    │   └── NO → Run a table-level pilot (3–5 representative tables)
    └── Is the schema complex (partitions, many FKs, custom types)?
        └── YES → Run a table-level pilot regardless of team experience
```

The pilot for a DMS path is the first Migrate load on a table subset: the replication task is created in Migrate (`references/phases/migrate/migrate.md` Path 3), not in Mobilize. The pilot is enforced at Migrate: a `complete` Migrate verdict on a DMS path needs `pilot` recorded as `verified`. The number of foreign keys that counts as "many" is not set in this skill; ask the user for the number that matters for the schema.

### Decision 10: DMS Validation Strategy

```
Is DMS part of the migration?
├── NO → Use offline validation (row counts, checksums, sample comparisons)
│   └── See references/phases/migrate/migrate-cutover.md "Offline Validation" section
└── YES
    ├── Is DMS performing the full load + CDC?
    │   └── YES → Enable validation in the DMS task settings
    │       └── EnableValidation: true, ThreadCount: 5, FailureMaxCount: 10000
    ├── Is DMS used only for specific tables (hybrid)?
    │   └── YES → Enable validation on the DMS task for those tables
    │       └── Use offline validation for tables migrated via native replication or pg_dump
    └── Is DMS not migrating data but you want row-by-row validation?
        └── Create a DMS validation-only task (TargetTablePrepMode: DO_NOTHING)
            └── Best for databases > 100 GB migrated via native replication
```

### Decision 11: Sequence Handling

```
Are you using DMS or native logical replication?
├── NO (pg_dump/pg_restore) → Sequences are included in the dump — no action needed
└── YES (DMS or native replication do NOT replicate sequences)
    ├── When to reset sequences?
    │   ├── Option A: After full load, before cutover (recommended)
    │   │   └── Query source for current values, setval() on target
    │   └── Option B: During cutover window (just before switching the app)
    │       └── More accurate but adds time to the cutover window
    └── How to reset?
        └── SELECT setval(pg_get_serial_sequence('<table>', '<column>'), (SELECT MAX(<column>) FROM <table>));
```

### Decision 12: Application Database Role

The app never gets the `postgres` administrator secret that RDS manages for the cluster. That user owns the restored tables, and a table owner normally bypasses row-level security, so policies would not apply to an app that connects as the administrator. The administrator secret is for the migration and for administration only. Ask this question before the consent for the create calls (`mobilize-target.md` § Provision with the AWS CLI), so the consent text can list the role and its secret.

Ask it when the app reaches Aurora through the Data API (the Q18 default for a serverless platform) or connects directly with a driver. Skip it, and record nothing, when no application connects to the new cluster in this run. The exact question:

```text
"Will you provide a database role for this app (not the administrator user), or should I create a least-privilege role with its own secret?"
```

| Answer | What happens |
| ------ | ------------ |
| The user provides a role | Ask for the ARN of its secret only, never the password and never in chat. Check the role with the verification in `mobilize-target.md` § Application database role. Record `decisions.app_role` with `source` `user_provided` and the secret ARN |
| The skill creates a role, or the user gives no answer | Create a least-privilege role (`LOGIN`, `NOSUPERUSER`, `NOCREATEDB`, `NOCREATEROLE`, `NOBYPASSRLS`, not the table owner) with its own secret, grant it only what the app needs, and verify it, as in `mobilize-target.md` § Application database role. Record `decisions.app_role` with `source` `skill_created` and, once the secret exists, its ARN |

The role question is not a standing permission to use the administrator user. When the role lacks a permission, follow the permission rule in `mobilize-target.md` § Application database role: name the missing permission, add the smallest scoped grant (announced first), and ask before anything wider. The skill never falls back to the administrator secret. Record the role, the secret and the verification in `mobilize-results.json` as described there.

### Record the DMS decisions (required when DMS is part of the migration)

Run this step once Decisions 1, 4, 5 and 6 are made and before any DMS command. It is required when `decisions.path` is `online-dms` or `hybrid`. The Fast Path (offline, Decisions 1 to 11 skipped) does not write `decisions.dms`.

Write the four decisions and one short user-visible reason for each into `preferences.json` under `decisions.dms` (shape: `references/shared/intake-catalog.md`):

```json
"dms": {
  "schema_method": "B",
  "plugin": "test_decoding",
  "target_prep_mode": "DO_NOTHING",
  "fk_bypass": "after_connect_script",
  "reasons": {
    "schema_method": "The schema has foreign keys, so it is created first with pg_dump.",
    "plugin": "test_decoding is built in on the source and needs no extension.",
    "target_prep_mode": "The tables already exist and are empty, so DMS must not truncate or drop them.",
    "fk_bypass": "The target endpoint runs session_replication_role = replica so tables load in any order."
  }
}
```

Then validate the run directory from the project directory and fix every `RULE_VIOLATION` that names `decisions.dms` before you run any DMS command:

```bash
python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir <dir> --skill supabase-to-aws
```

Check that the file exists first; never assume a plugin-root `scripts/` directory. Before the first render, the output also lists required-key errors for the Mobilize results that are not written yet (`decisions.target`, `schema`, `pilot`, `verdict`, `decisions.replication`). Those errors are expected at this point and do not block the first DMS command. Only a `RULE_VIOLATION` line that names `decisions.dms` blocks it.

The rules in plain words: Method B needs `DO_NOTHING`; a source with foreign keys needs a bypass (`fk_bypass` is not `none`); DMS automatic table creation (Method A) takes `DROP_AND_CREATE`, or `TRUNCATE_BEFORE_LOAD` for tables that no foreign key references, and not `DO_NOTHING`. AWS documents that DMS supports basic schema migration, including the creation of tables and primary keys, and that it does not automatically create secondary indexes, foreign keys, user accounts and so on ([Best practices for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.html), read 2026-12-18). The skill rule: a source with foreign keys goes to Method B (Decision 1), and the validator rejects Method A when `source-inventory.json` lists foreign keys; every reason is a non-empty sentence. If `<SKILL_BASE>/../../scripts/validate-artifacts.py` does not exist (a standalone `npx skills add` install carries only the skill directory), check these rules by reading `preferences.json` yourself and say so in the stage report.
Record in `mobilize-results.json` under `decisions.replication` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### Mobilize Decision Summary Template

| Decision | Choice | Notes |
| -------- | ------ | ----- |
| Schema migration method | Method A (DMS creates tables) / Method B (pre-create via EC2 bastion+SSM or CloudShell) / Method C (pg_dump/pg_restore) | |
| Schema migration scenario (if Method B) | A / B / C / D / E | |
| Replication path | Native / DMS / Hybrid / Offline only | |
| DMS plugin | test_decoding / pglogical / N/A | |
| Target table prep mode | DO_NOTHING (preloaded schema, empty target) / DROP_AND_CREATE, or TRUNCATE_BEFORE_LOAD for tables no foreign key references (Method A) / N/A (see Decision 5) | |
| FK handling | session_replication_role / Manual drop-add / N/A | |
| Recorded in `preferences.json` | `decisions.dms` written and validated | Required before any DMS command |
| Index timing | Two-stop (indexes at NotApplied, FKs at Applied) / Single-stop / No stop / N/A | |
| Trigger handling | Bypassed via session_replication_role (re-enable after cutover) / Remove / N/A | |
| Pilot scope | Full database pilot / Table-level pilot / Skip | |
| Validation strategy | DMS in-task / DMS validation-only / Offline / N/A | |
| Sequence reset timing | After full load / During cutover / N/A | |
| Application database role | Provided by the user / Created by the skill (least-privilege, own secret) / N/A | Recorded in `decisions.app_role` |

## Final Step: Mobilize Report

Load `references/shared/stage-reports.md`. Evidence is recorded after each step with `record-stage-result.py`, not at the end. Write the file shape from `references/shared/schema-mobilize-results.md` only when you first create `mobilize-results.json`.

Set `verdict.outcome` to `ready_for_migrate` or `blocked`, with a reason. Then render and validate the report pair:

```bash
python3 "<SKILL_BASE>/scripts/render-stage-report.py" --stage mobilize --migration-dir "$MIGRATION_DIR"
python3 "<SKILL_BASE>/scripts/validate-stage-report.py" --stage mobilize --migration-dir "$MIGRATION_DIR"
```

Also run `python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir "$MIGRATION_DIR" --skill supabase-to-aws`. When that file does not exist (a standalone `npx skills add` install carries only the skill directory), read the four DMS rules listed under "Record the DMS decisions" by hand and say so in the stage report.

Set `phases.mobilize` to `completed` only after `mobilize-results.json` is written, `mobilize-report.html` and `mobilize-report.md` are rendered and validated, and the user has seen the report summary.

Resume rule: if `mobilize-report.html` exists while `phases.mobilize` is `in_progress`, run the validator again and show the gate again.

A `blocked` verdict does not allow `completed`. A Fast Path or offline run still writes this report: the replication and DMS rows read "Not applicable", and skipped checks carry the `not checked` status with a reason.
