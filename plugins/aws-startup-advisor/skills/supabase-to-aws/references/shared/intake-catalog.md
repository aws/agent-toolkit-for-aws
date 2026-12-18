# Intake catalog

Single source for the Assess intake: preflight checks (PF), auto-discovery (D), questions (Q), defaults, the `preferences.json` shape, and the validation checklist. The flow that uses it is `phases/assess/assess-clarify.md`. The discovery steps are `phases/assess/assess-discover.md`.

Every intake item is one of: a preflight check (PF), something the agent discovers itself (D), or a question asked in intake (Q). Nothing is dropped. The last column of each table (See) points to the file and section in this skill that holds the detail.

IDs are stable. Never renumber. If an item is added, give it the next free ID.

## Preflight checks (PF)

Run PF1 to PF6 at Assess step A1 before discovery. PF7 is the exception: it needs the region from Q8, so it runs in A2 Batch 2 after Q8 and before Q10. A failed check is never a hard stop unless noted. Every optional tool has a fallback, and an unavailable tool never blocks the skill.

| ID | Check | If it fails | See |
| -- | ----- | ----------- | ------ |
| PF1 | Load `references/shared/behavioral-rules.md` before anything else | None. Mandatory | `behavioral-rules.md` |
| PF2 | Supabase source access. Check for Supabase MCP tools and call `list_tables`. If the server is missing or returns the wrong project, show the user the entry to copy and ask them to apply it and sign in (`references/shared/prerequisites-and-connectivity.md` § Supabase MCP Server and § Wrong Project Connected). The agent never edits MCP configuration. Read-only by default | `psql` or the Supabase CLI with a connection string from an environment variable, or the user runs the SQL in `references/shared/discovery-queries.md` and pastes back results | `assess-discover.md` § Step 1: Preflight (PF1 to PF6) |
| PF3 | Aurora and AWS target access: Aurora PostgreSQL MCP `get_database_connection_info`, or AWS CLI and the RDS Data API. The profile itself is confirmed in Q9 (always asked); on a profile error, correct it there | AWS CLI and RDS Data API | `assess-discover.md` § Step 1: Preflight (PF1 to PF6) |
| PF4 | Documentation and pricing tools. Documentation: bundled `aws-mcp` (`aws___search_documentation`, `aws___read_documentation`). Pricing: the optional AWS Pricing MCP, else `aws___call_aws` against the AWS Price List API | Published rate tables, labelled "estimate" | `SKILL.md` § MCP Servers and Prerequisites; `assess-cost.md` |
| PF5 | `aws sts get-caller-identity` to confirm identity, account, and whether the credentials are production or admin. Also ask whether the account is a test or non-production account and whether other teams share it, and offer read-only counts of VPCs, clusters, and running DMS instances. A `production` or `unknown` account stops AWS-side work until the user acknowledges the risk (`target.account.acknowledged`) | Ask the user to authenticate (profile or SSO), never for keys. If `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, or `AWS_SESSION_TOKEN` is set in the shell it overrides the profile (list only those names and `AWS_PROFILE`, never other `AWS_*` variables): run AWS CLI commands with those variables unset (`env -u`) and tell the user, never printing a value | `assess-discover.md` § Step 1: Preflight (PF1 to PF6); `behavioral-rules.md` |
| PF6 | Source write mode: note whether the Supabase connection is read-only, and list the manual source-side commands that will be needed later (publication, slot, CLI parameters) | n/a | `prerequisites-and-connectivity.md` § Write Access Verification |
| PF7 | Existing AWS resources in the chosen region (read-only): Aurora PostgreSQL clusters, DB subnet groups, and DMS replication instances, run after Q8 and before Q10 with the profile PF5 succeeded with. Flags name matches, clusters with no instance, and evidence of an earlier migration | Skip with a recorded note when the AWS CLI is unavailable or the profile fails. Q10 is then asked without findings | `assess-clarify.md` § Step 4 (Batch 2) |

## Auto-discovery (D)

Run immediately after PF. Never ask the user for something that can be queried. SQL and commands are in `references/shared/discovery-queries.md`.

| ID | Discovers | See |
| -- | --------- | ------ |
| D1 | Supabase project reference or URL (Q1 only if absent) | `assess-clarify.md` § Step 4 (Batch 1) |
| D2 | PostgreSQL version, database size, database name | `assess-analysis.md` § Database Inventory |
| D3 | Object inventory: tables, exact row counts (`count(*)`, never `n_live_tup` alone), views, functions, indexes, triggers, sequences, extensions. Tables named `awsdms_*` are DMS leftovers: listed separately and excluded from the application counts and the copy | `discovery-queries.md` § D3; `assess-analysis.md` § Database Inventory, Object Inventory |
| D4 | Tables without primary keys | `assess-analysis.md` § Database Inventory |
| D5 | Data types flagged for DMS limits (ENUM, INET, MACADDR, TSVECTOR, TSQUERY, NUMERIC, ARRAY) | `assess-analysis.md` § Data Type Compatibility |
| D6 | Foreign key dependencies | `assess-analysis.md` § Foreign Key Dependencies |
| D7 | RLS policies, the ones that reference `auth.uid()` or `auth.jwt()`, and `public` tables with RLS disabled (exposed through the public API key). A critical Supabase security advisory from the MCP is surfaced to the user | `assess-analysis.md` § RLS Policies Assessment; `feature-mapping-platform.md` § Supabase Feature Audit Queries |
| D8 | Supabase feature usage: Auth users and providers, Storage buckets and objects, Realtime subscriptions, Edge Functions | `feature-mapping-platform.md` § Supabase Feature Audit Queries |
| D9 | Connectivity: `dig A` and `dig AAAA` for the database host, network restrictions, IPv4 add-on status | `mobilize.md` § Decision 0 |
| D10 | Supabase plan, compute size, connection limits. Detect the plan first with the account tools when the MCP session exposes them (read-only, `phases/assess/assess-discover.md`), else Q2. The Supabase project region comes from Q2, as the user states it, and is recorded in `project.region` | `assess-cost.md` § Step 1; `prerequisites-and-connectivity.md` |
| D11 | Extension classification against Aurora (AWS documentation at Assess, fixed list only as a fallback) | `assess-analysis.md` § Extensions Audit; fallback list in `feature-mapping-platform.md` § Supabase Extension Compatibility with Aurora PostgreSQL |
| D12 | Active connections by application and role | `assess-analysis.md` § Application-Database Mapping |
| D13 | Performance baseline: `pg_stat_statements` top queries, sizes, row counts | `assess-analysis.md` § Performance Baseline & Sizing |
| D14 | Application stack from the workspace: framework, hosting, Supabase SDK use, driver or ORM, pooler | `assess-clarify.md` § Step 4 (Batch 3); `feature-mapping-app-refactor.md` § When This Applies |

## Extraction rules

Answer from what is already known before asking. An explicit fact is "Detected". A suggestion is a "Proposed default" and appears as an Assumed row on the Assumption Sheet.

| Signal | Result |
| ------ | ------ |
| Vercel URL or `vercel.json` | Hosting is Vercel (Detected). Framework is likely Next.js (Proposed default, confirm) |
| `@supabase/supabase-js` or `@supabase/ssr` in `package.json` | SDK refactoring needed (Detected). Connection method is `@supabase/supabase-js` |
| App on Vercel and uses Supabase | Connection method is almost certainly `@supabase/supabase-js` (Proposed default) |
| `auth.users` has no rows, or the `auth` schema is absent | Auth not in use (Detected). Skip the Auth part of Q16 |
| Same for `storage`, `realtime`, `supabase_functions` | That feature is not in use (Detected). Skip it in Q16 |
| `dig AAAA` returns an address and `dig A` returns none | IPv6-only source (Detected). Show the route facts and ask the user to choose the online route (`prerequisites-and-connectivity.md` § Connectivity Routes: Facts). See `references/shared/prerequisites-and-connectivity.md` § Online Migration from IPv6-Only Supabase Sources |
| MCP account tools return plan `free` | Plan is Free (Detected). Current cost is 0, source `mcp`, and Q2 is answered for the plan and cost. The project region is still asked |
| Database under 1 GB | Fast Path candidate (rule: under 1 GB and brief downtime acceptable; Q5 confirms downtime) |
| Database 1 GB or over, or zero downtime required | Full Path |
| Tables without primary keys | Not sent to DMS CDC as they are: add a primary key or set `REPLICA IDENTITY FULL` first, or move those tables offline at cutover (hybrid; see `strategy-reference.md`) |

Never infer compliance (Q6) or the target region (Q8). Those are always asked.

## Question catalog (Q)

"Batch" is the progressive batch in which the question is asked (at most 4 questions per turn). "Deferred" means the question is asked at the phase that uses it, not in intake. "Default" is what is recorded when the user says "use defaults for the rest".

| ID | Question | Asked when | Batch | Default if skipped | See |
| -- | -------- | ---------- | ----- | ------------------ | ------ |
| Q1 | Supabase project URL or reference | Not in the user's message or the MCP | 1 | None. Required | `assess-clarify.md` § Step 4 (Batch 1) |
| Q2 | Supabase plan, compute size, paid add-ons (IPv4, PITR, replicas), number of databases or projects, current monthly cost, and the Supabase project region as the user knows it from the dashboard (free text, optional, `unknown` allowed) | Plan from the MCP only when account tools exist; the amount is never in the MCP or billing context. One short question with the exact text in `assess-cost.md` Step 1, and the source of the figure is recorded. Also asked on the Fast Path, because it is the cost baseline. "Unknown" is an accepted answer | 1 | Plan unknown, current cost shown as "unknown" and flagged | `assess-cost.md` § Step 1; `prerequisites-and-connectivity.md` |
| Q3 | Environment and criticality: development, staging, production, or business-critical. Multiple databases (wave planning)? | Always, on the Fast Path too, because it drives Decision 9 (rollback). Offer an inferred suggestion when the project or repository name says `dev`, `test`, `staging`, or `prod` | 1 | Production, single database, applied only as a visible, flagged assumption when the user declines to answer. Never applied silently, on any path | `assess-decisions.md` Decision 9; `migrate.md` Decisions 1 and 10 |
| Q4 | Why migrate: pick all that apply (compliance, connection limits, single-region or HA, VPC isolation, cost, operational control, AWS integration, other). See `references/shared/migration-drivers.md` | Always (one multi-select) | 1 | None recorded. The cost interpretation rule in `assess-confirm.md` then uses all drivers | `migration-drivers.md`; `assess-confirm.md` (cost interpretation rule) |
| Q5 | Downtime tolerance: zero or near-zero, or a maintenance window (how long) | Always | 1 | Brief downtime accepted only if the database is under 1 GB, otherwise near-zero (the Fast Path and Full Path rule) | `assess-confirm.md` § Step 1; `assess-decisions.md` Decisions 4 and 8 |
| Q6 | Compliance and data residency (HIPAA, PCI-DSS, SOC 2, FedRAMP, regional) | Always. Never silently "none" | 1 | "None stated", recorded as a default and shown on the Assumption Sheet | `assess-analysis.md` § Network & Security Assessment |
| Q7 | Availability and DR posture (Multi-AZ, replica, cross-region) | Always | 1 | Multi-AZ for production, single instance otherwise | `mobilize-target.md` Cluster Provisioning Decisions; `modernize.md` Decision 6 |
| Q8 | Target AWS region ("Which AWS region would you like to use for Aurora?") and confirm the choice | Always | 2 | None. Must be asked | `assess-clarify.md` § Step 4 (Batch 2) |
| Q9 | AWS CLI profile or credential method (never access keys). The profile needs Secrets Manager and RDS access. Offer the active profile as the default and let the user accept it or name another | Always (offered with a default, never skipped silently) | 2 | The profile PF3 and PF5 succeeded with (`AWS_PROFILE`), else the `default` profile | `assess-clarify.md` § Step 4 (Batch 2) |
| Q10 | Use an existing Aurora cluster (name it; give the cluster identifier and secret) or create a new one. The PF7 findings are shown first | Always, on the Fast Path too | 2 | Create new | `assess-clarify.md` § Step 4 (Batch 2) |
| Q11 | Approve or adjust the target configuration proposal: cluster identifier (from the app or project name), database name (default `postgres`), engine version (newest available minor of the source major version unless the user pins one; confirmed at Mobilize), capacity model (Serverless v2 vs provisioned, thresholds in `assess-decisions.md` Decision 6), Multi-AZ, ACU range, encryption, backup retention. Aurora stays private; a user who explicitly requires public access gives a reason, recorded in `target.public_access_exception` | Always. Shown as a proposal with reasoning. The user only deviates | 2 | Accept the proposal | `assess-clarify.md` § Step 4 (Batch 2); `mobilize-target.md` Cluster Provisioning Decisions; `assess-decisions.md` Decisions 1 and 6 |
| Q12 | Cost scope and commitment tolerance: database only, or database plus replacement services. Open to 1-year or 3-year Reserved Instances or a Database Savings Plan? | Always | 2 | Database only (`database_only`). Detected replacement services are listed as not started unless you opt in to costing them. Compare all six options | `assess-decisions.md` Decision 10; `assess-cost.md` Steps 2 to 4 |
| Q13 | Target VPC: use an existing VPC and subnets, or create them (consent to CIDRs) | Only if volunteered. Otherwise decided in Mobilize Decision 0 | Deferred | Assessed in Mobilize | `mobilize.md` Decision 0 |
| Q14 | Hosting platform and plan: Vercel Free, Pro, or Enterprise, Netlify, Amplify, EC2, ECS, Lambda in or outside a VPC, Railway, Render, on-premises | Not inferred from the workspace | 3 | The inferred value | `assess-clarify.md` § Step 4 (Batch 3); `assess-decisions.md` Decision 3; `assess-analysis.md` § Deployment Platform Assessment |
| Q15 | Framework, driver or ORM, connection method (`@supabase/supabase-js` vs `DATABASE_URL`), pooler (Supavisor or PgBouncer), EC2 instance ID (only if the app is on EC2) | Not inferred from D14 | 3 | The inferred value | `assess-clarify.md` § Step 4 (Batch 3) |
| Q16 | For each Supabase feature detected in D8, replacement intent. Auth: Cognito, Auth0, custom JWT, or keep on Supabase. When `auth.users` has rows and `application.uses_supabase_auth_calls` is false, the Auth question lists the explicit option "no replacement needed (no sign-in in the app)" (`auth-comparison.md` rule 8). A silent answer for Auth in that state is not a default to Cognito: `features.auth.intent` stays null, the Assumption Sheet row for Q16 reads "Auth: decision needed, no sign-in in the app", and the plan lists no Cognito work for Auth. Storage: S3 or keep. Realtime: AppSync, WebSocket API, or keep. Edge Functions: Lambda or keep. PostgREST or SDK: direct driver, Aurora Data API, API Gateway with Lambda, or PostgREST on Fargate. RLS: keep on Aurora or move to the app layer. One grouped question. Undetected features are skipped | Per detected feature | 3 | Database-only migration. Replacements are listed as "not started", except Auth when it has users and the app has no sign-in calls: that row reads "Decision needed" | `assess-decisions.md` Decisions 2 and 7; `auth-comparison.md`; `feature-mapping-platform.md` (not while Q16 is open) |
| Q17 | Workload shape: read/write mix, batch jobs, cron or workers, direct-SQL consumers (BI, admin tools), peak concurrency, growth | Not derivable from D12 and D13 | 3 | Derived from D12 and D13 | `assess-analysis.md` § Application-Database Mapping, Performance Baseline & Sizing |
| Q18 | Serverless-platform specifics (Vercel, Netlify, similar): OIDC available and enabled? (Vercel's page, last updated 2026-08-28, documents it for AWS on all plans; for another platform, or to confirm Vercel's current plans, check its own current page) Data API acceptable given its 45 second limit? Preview deployments available? Is the git author email a public address? | Hosting is a serverless platform outside the VPC | 3 | Data API with OIDC | `assess-confirm.md` § Fast Path and § Security rule enforced here; `assess-decisions.md` Decision 3 |
| Q19 | Migration path: confirm the recommended path or override. An override follows the "present the recommended approach first" rule in `behavioral-rules.md` | After D1 to D14 and Q5 are known | Deferred to the gate (A5) | The recommended path | `assess-confirm.md` § Step 1; `behavioral-rules.md` Phase Execution rules 2 and 3 |
| Q20 | Execution method for DDL and dumps: shell available? Bastion, CloudShell, or Data API. For an IPv6-only source, first test IPv6 from this machine (`curl -6`); with no IPv6 route the offline copy cannot run from here | Mobilize or Migrate | Deferred | Data API for small databases, bastion with SSM for automation. IPv6-only source and no local IPv6 route: (a) EC2 bastion with IPv6 and SSM, or (b) for a very small database (at most 50 MB and 20,000 rows), read through the Supabase connection (the MCP, read-only) and write through the Aurora Data API | `mobilize.md` Decision 1; `migrate.md` Path 1 Execution Method Decision; `migrate-small-copy.md` |
| Q21 | Source-side write actions: can the user run publication, slot, and CLI `postgres-config` commands? Is the Supabase CLI installed? Is a restart acceptable? | Online path only | Deferred | The agent provides exact commands and the user confirms | `prerequisites-and-connectivity.md` § Operations Requiring Manual User Action |
| Q22 | Online connectivity: the route facts table is shown (DMS dual-stack with a public instance or with a relay, IPv4 add-on with NAT (DMS as Route C, or native replication), native replication through a relay or from a publicly accessible writer, or bastion `pg_dump`) and the user chooses. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status in `prerequisites-and-connectivity.md`; the relay and publicly accessible routes are listed there too | Online path, once the IPv4 or IPv6 result is known | Deferred | None: the user chooses from the facts (`prerequisites-and-connectivity.md` § Connectivity Routes: Facts) | `mobilize.md` Decision 0 Step 4; `prerequisites-and-connectivity.md` |
| Q23 | Team experience with PostgreSQL replication and DMS (sets pilot scope) | Mobilize Decision 9 | Deferred | Table-level pilot | `mobilize.md` Decision 9 |
| Q24 | Cutover strategy, maintenance-window approach, rollback strategy (1 basic, 2 fall-forward, 3 dual-write, 4 bidirectional), validation approach, replication cleanup timing, post-cutover monitoring duration, source decommission window | Migrate gate | Deferred | The default stated in each decision | `assess-decisions.md` Decisions 8 and 9; `migrate.md` Decisions 4 to 10 |
| Q25 | Modernize priorities: performance, HA, cost, security. Graviton, pooling, read replicas, DR, autovacuum, monitoring depth | Modernize gate | Deferred | All, in the order listed in `modernize.md` | `modernize.md` Decisions 1 to 10 |
| Q26 | Application database role: "Will you provide a database role for this app (not the administrator user), or should I create a least-privilege role with its own secret?" The user gives the ARN of the role's secret, never the password | Mobilize Decision 12, when the app reaches Aurora through the Data API or connects directly with a driver | Deferred | The skill creates a least-privilege role with its own secret (`skill_created`). The `postgres` administrator secret is never the default | `mobilize.md` Decision 12; `mobilize-target.md` § Application database role |

Count control: a typical Full Path asks about 9 to 14 questions across 3 batches after extraction. A Fast Path asks 5 to 8 (Q2 only when D10 cannot supply the plan and cost, Q3, Q5 confirmation, Q8, Q9, Q10 after PF7, the Q11 approval, and Q16 only if a feature was detected). Q13 and Q19 to Q26 are never asked in intake. Q19 is asked at the confirmation gate.

## Decisions the agent makes from rules (not asked)

Recorded under `decisions.*` in `preferences.json` and shown at the confirmation gate. The user may override any of them, and the override is recorded.

- Schema migration method and scenario (Mobilize Decisions 1 and 2)
- Replication path (Mobilize Decision 3)
- DMS logical decoding plugin (Mobilize Decision 4)
- DMS target table preparation mode (Mobilize Decision 5)
- Foreign key handling (Mobilize Decision 6)
- Index and constraint timing (Mobilize Decision 7)
- Trigger handling (Mobilize Decision 8)
- Validation strategy (Mobilize Decision 10)
- Sequence handling (Mobilize Decision 11)
- `pg_dump` format (Migrate Decision 3)
- Aurora instance sizing (Assess Decision 6)

The four DMS decisions (schema method, plugin, target table preparation mode, foreign key handling) are recorded together under `decisions.dms`.

## `preferences.json`

Written to `$MIGRATION_DIR` at the end of A2. A3 and A5 add `decisions.*` and `approval` to the same file. It never contains secrets: store environment variable names, never values. This block is the published contract that `<SKILL_BASE>/../../scripts/validate-artifacts.py` checks real runs against.

**Convention**: Values shown as `X|Y` indicate allowed alternatives. Use exactly one value per field, not the literal pipe character. A key such as `"<QID>"` or `"..."` stands for any number of keys of that kind.

```jsonc
{
  "metadata": {                                          // REQUIRED
    "clarify_mode": "fast_path|full",
    "questions_asked": ["..."],
    "questions_defaulted": ["..."],
    "questions_skipped_extracted": ["..."],
    "questions_deferred": ["..."],
    "inventory_clarifications": { "...": "..." }
  },
  "sources": { "<QID>": "user|extracted|default" },     // REQUIRED
  "source": {
    "plan": null,
    "compute_size": null,
    "current_monthly": null,
    "current_monthly_source": "mcp|user_stated|unknown",   // OPTIONAL. Same value as in cost-estimate.json
    "...": "..."
  },
  "business": {
    "drivers": ["..."],
    "environment": null,
    "downtime": null,
    "compliance": ["..."],
    "availability": null
  },
  "target": {
    "region": null,
    "profile": null,
    "cluster": {
      "mode": "new|existing",
      "id": null,
      "db_name": "postgres",
      "version": null,                 // string. The major (for example "17") unless the user pinned a minor (for example "17.6")
      "capacity": { "...": "..." },
      "multi_az": null,
      "encryption": true,
      "backup_days": null
    },
    "vpc": { "...": "..." },
    "account": {                       // OPTIONAL. Answers from PF5
      "id": "111122223333",            // 12-digit account id from sts get-caller-identity
      "environment": "test|non_production|production|unknown",
      "shared": false,                 // boolean. True when other teams use the account
      "acknowledged": false            // OPTIONAL boolean. Meaningful only for production and unknown. True once the user accepted the risk
    },
    "existing_resources": [            // OPTIONAL. Only the resources PF7 flagged, plus any the user picks for Q10. An empty list is valid
      { "type": "cluster|subnet_group|dms_instance", "id": "...", "note": "..." }
    ],
    "prior_migration_evidence": false, // OPTIONAL boolean. True when objects.dms_artifacts is not empty or a DMS instance is named after the app
    "public_access_exception": null    // string or null. Reason text when the user explicitly requires public access, never secrets
  },
  "application": {
    "hosting": null,
    "platform_plan": null,
    "framework": null,
    "driver": null,
    "pooler": null
  },
  "features": {
    "auth": { "detected": false, "intent": null },
    "storage": { "detected": false, "intent": null },
    "realtime": { "detected": false, "intent": null },
    "edge_functions": { "detected": false, "intent": null },
    "postgrest": { "detected": false, "intent": null },
    "rls": { "detected": false, "intent": null }
  },
  "cost": {
    "scope": null,
    "commitment_tolerance": null,
    "replacement_services": null
  },
  "execution": { "...": "..." },
  "decisions": {
    "path": "offline|online-native-replication|online-dms|hybrid",
    "path_mode": "fast_path|full_path",
    "plan_verdict": {
      "outcome": "go|conditional_go|defer_for_evidence",
      "outcome_label": "Proceed with conditions",
      "conditions": ["..."],
      "would_flip_if": ["..."]
    },
    "plan_confirmed": false,
    "approval": {
      "approver": null,
      "confirmed_on": null
    },
    "dms": {                                             // OPTIONAL. See the field notes for when it is needed
      "schema_method": "A|B",                            // REQUIRED. Mobilize Decision 1
      "plugin": "test_decoding|pglogical",               // REQUIRED. Mobilize Decision 4
      "target_prep_mode": "DO_NOTHING|DROP_AND_CREATE|TRUNCATE_BEFORE_LOAD",  // REQUIRED. Mobilize Decision 5
      "fk_bypass": "after_connect_script|manual_drop|none",  // REQUIRED. Mobilize Decision 6
      "reasons": {                                       // REQUIRED. One short sentence per decision, shown to the user
        "schema_method": "...",
        "plugin": "...",
        "target_prep_mode": "...",
        "fk_bypass": "..."
      }
    },
    "network_route": "public_dual_stack|private_relay|private_nat|undecided",  // OPTIONAL. The online route the user chose for an IPv6-only source on the online-dms path. Absent means undecided. Written at Assess only when the user states a route; Mobilize Decision 0 asks otherwise
    "app_role": {                                        // OPTIONAL. Mobilize Decision 12, written only when an app connects to the new cluster
      "source": "user_provided|skill_created",           // REQUIRED when app_role is present
      "secret_arn": null                                 // The ARN of the role's secret, or null until the secret exists. Never a password or a secret value
    },
    "<decision_key>": "..."
  },
  "assumptions": [                                       // REQUIRED. Written at A2 Step 6
    {
      "id": "Q5",
      "label": "Downtime tolerance",
      "value": "Brief downtime accepted",
      "consequence": "Offline path is eligible",
      "status": "defaulted|deferred",
      "asked_at": "now"                                  // when status is deferred, the phase that asks it
    }
  ]
}
```

- `metadata.clarify_mode` is `fast_path` or `full`.
- `sources.<QID>` is `user`, `extracted`, or `default`. An answer the user volunteers for a question that is not asked (for example Q4, Q6, or Q7 on the Fast Path) is recorded with `sources.<QID>` `user` and the QID in `questions_asked`.
- Every Q in the active set appears in exactly one of `questions_asked`, `questions_defaulted`, `questions_skipped_extracted`, `questions_deferred`.
- `execution` holds the deferred answers (Q13, Q20 to Q25) when they are asked in later phases.
- `decisions.network_route` is optional. `public_dual_stack` is Route A (a DMS instance with a public address), `private_relay` is Route B2, `private_nat` is Route C, `undecided` or an absent key means the user has not chosen. For an IPv6-only source on the `online-dms` path the plan Network section carries one required sentence about the public address of the DMS replication instance, except when the route is `private_relay` or `private_nat` (`report-template.md` section 6). The key is optional, so earlier files stay valid.
- `decisions.app_role` records the answer to Q26 (Mobilize Decision 12). `source` is `user_provided` (the user gave the ARN of the secret of their role) or `skill_created` (the skill creates a least-privilege role with its own secret). `secret_arn` holds the ARN only, never a password or a secret value. The key is optional, so earlier files stay valid.
- `decisions.<decision_key>` holds each agent-made decision listed under "Decisions the agent makes from rules", keyed by a short snake_case name.
- `decisions.dms` records the four DMS decisions together: `schema_method` (Mobilize Decision 1, `A` or `B`), `plugin` (Decision 4), `target_prep_mode` (Decision 5) and `fk_bypass` (Decision 6). `reasons` holds one short user-visible sentence for each. It is written at the end of the Mobilize decision pass. Assess does not write it, and no line is added to the end-of-Assess checklist. It is optional when `decisions.path` is `offline` or `online-native-replication`. It is required at Mobilize and Migrate when the path is `online-dms` or `hybrid`. When it is present it is always checked, whatever the path.
- `<SKILL_BASE>/../../scripts/validate-artifacts.py` enforces three cross-field rules on `decisions.dms` (error code `RULE_VIOLATION`). First, schema method `B` (the schema was created before DMS runs) needs `target_prep_mode` `DO_NOTHING`. Second, when `source-inventory.json` lists foreign keys, `fk_bypass` must not be `none`. Third, a DMS path with Mobilize started and no `decisions.dms` is rejected. Two further rules follow from Decision 1: method `A` cannot be combined with foreign keys, and method `A` cannot use `DO_NOTHING`. Every reason must be a non-empty string.
- `decisions.path` is the migration path from Q19, and `decisions.path_mode` is `fast_path` when the Fast Path applies, otherwise `full_path`. The mode is stored here, never in `.phase-status.json`. Both are written at A5 Step 3, before the plan is rendered, and rewritten only if the path changes ([C]).
- `target.cluster.version` holds the PostgreSQL major of the source (for example `"17"`) or a version the user pinned (for example `"17.6"`). A value without a dot means "newest available minor, confirmed at Mobilize" with `aws rds describe-db-engine-versions --engine aurora-postgresql`, and the plan says so.
- `target.account` records the PF5 account answers. `environment` is what the user said, not a guess; `unknown` is a valid answer and is treated like `production`. `shared` is true when other teams use the account. `acknowledged` is true only after the user explicitly accepted working in a `production` or `unknown` account. No Mobilize without `acknowledged: true` for those two values. A shared account adds a plan condition (see `report-template.md` Verdict Rules).
- `target.existing_resources` records what PF7 found in the target region that matters: a resource named after the application, a cluster with no instance, a DMS instance named after the application, or a resource the user picked for Q10. `type` is `cluster`, `subnet_group`, or `dms_instance`, `id` is the identifier, and `note` is a short plain sentence with no secrets. Unrelated resources in the account are never recorded. It is omitted when PF7 was skipped, and the plan row then reads `Not checked`. It is `[]` when nothing was flagged.
- `target.prior_migration_evidence` is true when `objects.dms_artifacts` in `source-inventory.json` is not empty or PF7 found a DMS instance named after the application. It means an earlier migration of this database may have left resources or data behind.
- `target.public_access_exception` is `null` unless the user explicitly requires public database access. Then it holds their reason as plain text (never secrets), and the plan shows it in the network section.
- `decisions.plan_verdict` is set when the plan is written. `outcome` is `go` (no conditions), `conditional_go` (at least one condition), or `defer_for_evidence` (pricing not live and current cost unknown, or a required answer unresolved). `conditions` and `would_flip_if` are lists of short sentences.
- `decisions.plan_confirmed` is `false` until the user confirms the plan. On confirmation it becomes `true` and `decisions.approval` records who confirmed (`approver`) and the date (`confirmed_on`, `YYYY-MM-DD`).
- `assumptions[]` lists every answer that came from a default and every deferred question, taken from the Assumption Sheet and the Deferred rows of the Question catalog. `consequence` states what the answer decides, using the Default column and the decision it feeds. Never invent a consequence.

### `.phase-status.json` `run_mode`

`run_mode` is the plan-gate state in `.phase-status.json`. It takes the shared values and has three states:

- Absent: the plan gate has not been reached, or the user chose to adjust the answers.
- `decide`: [B]. The plan is saved and the user stopped at the gate. `current_phase` stays `assess`, `phases.assess` stays `in_progress`, and Mobilize, Migrate, and Modernize stay `pending`.
- `decide_and_execute`: [A]. The user confirmed the plan, `phases.assess` is `completed`, and execution may start.

`decisions.path_mode` (above) records Fast Path or Full Path. `run_mode` never does.

## Validation checklist (end of Assess)

All items must pass before the confirmation gate in `phases/assess/assess-confirm.md` closes.

- [ ] Every question in the active set is recorded in exactly one metadata list
- [ ] No required field is unset: Q1 (project reference) and Q8 (`target.region`)
- [ ] Q3 (environment) is recorded as asked, extracted, or a visible assumption. It was never defaulted to Production silently, including on the Fast Path
- [ ] `business.compliance` is set. It is never silently empty
- [ ] The current Supabase cost is recorded with its source (`current_monthly_source`), or recorded as unknown
- [ ] The cost analysis is present with the six options (or the reason it could not be produced is documented) before the plan summary is shown
- [ ] `decisions.path` and `decisions.path_mode` were written before the plan was rendered
- [ ] The plan files were written and validated before the confirmation question was asked
- [ ] The plan summary was printed with the template in `phases/assess/assess-confirm.md` and every field populated
- [ ] `target.account` is recorded; a `production` or `unknown` account has `acknowledged: true` before Mobilize
- [ ] PF7 ran after Q8 and before Q10, and its results are recorded (an empty list is a valid result), or the skip is noted
- [ ] The gate reply was one of the defined choices (see "What counts as a choice" in `phases/assess/assess-confirm.md`). An ambiguous reply changed no state
- [ ] The approver was asked for before the confirmation was stamped (`user` only if the user declined)
- [ ] The user explicitly confirmed the plan, and the confirmation is recorded
- [ ] `.phase-status.json` advanced only after that confirmation, in one edit (`run_mode`, `phases.assess`, `current_phase`, `last_updated`)
- [ ] If [A] failed validation or was interrupted, `decisions.plan_confirmed` was reset to false and the approval fields to null before the gate was shown again
- [ ] If the user chose to save the plan and stop ([B]), `.phase-status.json` has `run_mode` set to `decide` and no phase advanced
