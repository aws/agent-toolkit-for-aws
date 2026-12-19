> Part 3 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

## Cost Analysis (Pre-Migration)

**MANDATORY**: The agent MUST complete a cost analysis before finishing the Assess phase. Do NOT skip this section. Use the AWS Pricing MCP server to query actual pricing and present a filled-in comparison table to the user.

### Step 1: Gather Source Platform Costs

Use the D10 result from `phases/assess/assess-discover.md` first. If it read the plan and the plan is Free, there is no question: `current_monthly` is 0 and `current_monthly_source` is `mcp`. Otherwise ask one short question:

> I could not read your Supabase plan from here. Which plan is the project on (Free, Pro, Team or Enterprise), and what do you pay per month in total? The Billing page of your organization in the Supabase dashboard shows both. "Unknown" is fine.

Accept "unknown" without pressure. Record `source.plan`, `current_monthly`, `current_monthly_status` and `current_monthly_source` (`user_stated` when the user answered, `unknown` when not). Never invent or estimate a plan price, and never take a price from memory or from the pricing page as the user's bill, because add-ons and usage change the amount. Also note any add-ons the user mentions (compute upgrades, point-in-time recovery, IPv4) and the number of databases.

### Step 2: Query Multiple Aurora Pricing Options via MCP

Use the AWS Pricing MCP server to query pricing for MULTIPLE Aurora options so the user can compare. Run ALL of these queries (skip options that don't apply):

```
Query 1: Provisioned on-demand compute
→ "Aurora PostgreSQL <instance-type> on-demand pricing <region>"
   Example: "Aurora PostgreSQL db.r7g.large on-demand pricing us-east-1"

Query 2: Provisioned 1-year Reserved Instance
→ "Aurora PostgreSQL <instance-type> reserved instance 1 year pricing <region>"

Query 3: Provisioned 3-year Reserved Instance
→ "Aurora PostgreSQL <instance-type> reserved instance 3 year pricing <region>"

Query 4: Aurora Serverless v2 ACU pricing
→ "Aurora Serverless v2 PostgreSQL ACU pricing <region>"

Query 5: DB Savings Plan pricing (applies to both provisioned and Serverless v2)
→ "Aurora PostgreSQL savings plan pricing <region>"
   Note: DB Savings Plans offer 1-year or 3-year commitments with flexible instance changes

Query 6: Storage and I/O pricing (same across all compute options)
→ "Aurora PostgreSQL storage I/O pricing <region>"

Query 7: RDS Proxy pricing (if connection pooling is needed)
→ "RDS Proxy pricing <region>"

Query 8: Data API pricing (if Data API is the connectivity method — e.g., Vercel, Lambda without a VPC, or another platform that uses the Data API)
→ Use AWS Pricing MCP: `get_pricing` with service_code="AmazonRDS", region=<region>,
   filters=[{"Field": "usagetype", "Type": "CONTAINS", "Value": "Data-API-Usage"}]
   The response includes tiered per-request rates (up to 1B and above 1B requests/month)
   Note: payloads metered in 32 KB increments (a 64 KB payload = 2 requests)
   Note: free tier of 1 million requests/month for the first year, documented as of 2026-12-11 (not reflected in API response). Check the current Aurora pricing page before you quote it
   Also requires AWS Secrets Manager — query its pricing separately (Query 9)

Query 9: Secrets Manager pricing (required if using Data API or storing DB credentials)
→ Use AWS Pricing MCP: `get_pricing` with service_code="AWSSecretsManager", region=<region>
   The response includes per-secret monthly fee and per-API-call fee
```

### Step 3: Build Multi-Option Cost Comparison

Calculate the estimated monthly cost for EACH Aurora pricing option. Present all options in a single comparison table so the user can evaluate trade-offs.

**Compute cost per option** (writer instance, 730 hours/month):

| Pricing Option | Hourly Rate | Monthly Compute (Writer) | Commitment | Savings vs On-Demand |
| -------------- | ----------- | ------------------------ | ---------- | -------------------- |
| Provisioned On-Demand | $ (from Query 1) | $ × 730 hrs | None | Baseline |
| Provisioned 1-Year RI (No Upfront) | $ (from Query 2) | $ | 1 year | Up to ~30% (depends on instance class) |
| Provisioned 1-Year RI (All Upfront) | $ (from Query 2) | $ | 1 year | Higher than No Upfront (depends on instance class) |
| Provisioned 3-Year RI (Partial Upfront) | $ (from Query 3) | $ | 3 years | Up to ~60% (depends on instance class) |
| Provisioned 3-Year RI (All Upfront) | $ (from Query 3) | $ | 3 years | Up to ~63% (depends on instance class) |
| DB Savings Plan (1-Year, provisioned) | $ (from Query 5) | $ | 1 year | Up to ~20% (approximate — varies by instance type and region) |
| DB Savings Plan (1-Year, Serverless v2) | $ (from Query 5) | $ | 1 year | Up to ~35% (approximate — varies by instance type and region) |
| Serverless v2 (baseline) | $ per ACU-hr (from Query 4) | min ACU × $ × 730 hrs, or awake hrs × awake ACU × $ with automatic pause | None | Variable |
| Serverless v2 + DB Savings Plan (1-Year) | $ per ACU-hr (from Query 5) | min ACU × $ × 730 hrs, or awake hrs × awake ACU × $ with automatic pause | 1 year | Up to ~35% on ACU |

**Note**: DB Savings Plans are 1-year commitments only (no 3-year option). They are not available via the Pricing API — the agent should note this when querying pricing. Savings Plan percentages are approximate maximums from AWS published rates. Reserved Instance savings percentages are AWS-published maximums from [Amazon RDS Reserved Instances](https://aws.amazon.com/rds/reserved-instances/) — actual savings depend on the instance class, region, and payment option (No Upfront, Partial Upfront, All Upfront).

**Total monthly cost per option** (add storage, I/O, backup, transfer — these are the same across all options):

| Component | Cost | Notes |
| --------- | ---- | ----- |
| Storage | $ per GB-month × database size GB (query via MCP) | Same for all options |
| I/O | $ per million I/O × estimated million I/Os (query via MCP) | Same for all options |
| Backup storage | Free up to cluster size; $ per GB beyond (query via MCP) | Same for all options |
| RDS Proxy (if needed) | vCPU hourly rate × 730 hours | Optional, same for all |
| Data API (if connectivity method; its own `component_comparison` entry with key `data_api`) | Query via Pricing MCP: service_code="AmazonRDS", filter usagetype CONTAINS "Data-API-Usage" × estimated requests | Required for Vercel, Lambda without a VPC, or another platform that uses the Data API; check the free tier allowance (documented as of 2026-12-11: 1M requests/month for the first year; check the current page) |
| Secrets Manager (if using Data API or Secrets Manager for credentials; its own `component_comparison` entry with key `secrets_manager`) | Query via Pricing MCP: service_code="AWSSecretsManager" (per-secret/month + per-API-call) | Required for Data API; also recommended for DB credential management |
| Data transfer | Estimate based on egress patterns | Same for all options |

**Final multi-option summary table** (present this to the user):

| Pricing Option | Monthly Compute | Monthly Non-Compute | Total Monthly | Commitment | Notes |
| -------------- | --------------- | ------------------- | ------------- | ---------- | ----- |
| Provisioned On-Demand | $ | $ | $ | None | Flexible, no commitment |
| Provisioned 1-Year RI | $ | $ | $ | 1 year | Best for steady production |
| Provisioned 3-Year RI | $ | $ | $ | 3 years | Maximum savings, long lock-in |
| Provisioned DB Savings Plan (1yr) | $ | $ | $ | 1 year | Flexible across instance types |
| Serverless v2 | $ | $ | $ | None | Best for variable/dev workloads |
| Serverless v2 + DB Savings Plan | $ | $ | $ | 1 year | Variable workload with savings |

If HA is required, add a reader instance row (same pricing model applies to the reader).

**Non-production Serverless v2 and automatic pause.** For a development or staging database (Q3), price the two Serverless v2 options with automatic pause: a 0 ACU minimum, so an idle instance pauses and compute is billed only for the hours it is awake. Set `target.auto_pause` to true in the `target` of `cost-estimate.json` (`preferences.json` rejects that key) and `target.cluster.capacity.acu_min` to 0, then compute the writer figure as awake hours per month times awake ACU times the ACU rate (times the instance count when a reader is included). The Savings Plan option uses the discounted rate. Default assumption: 160 awake hours per month at 0.5 ACU, shown to the user as the visible assumption Q17 (workload shape) in the plan; replace it when the user gives real hours. Worked example with the `0.12` ACU-hour rate: 160 times 0.5 times 0.12 is `$9.60` per month for one instance. For production or business-critical databases, or when the user cannot accept a resume wait, set `auto_pause` to false and keep the 0.5 ACU minimum times 730 hours.

Automatic pause rules, from [Scaling to Zero ACUs with automatic pause and resume](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/aurora-serverless-v2-auto-pause.html):

- The engine must be Aurora PostgreSQL 16.3, 15.7, 14.12, 13.15 or later. Mobilize picks the newest available minor, and every 17.x version that `aws rds describe-db-engine-versions` lists reports `MinCapacity` 0 for Serverless v2.
- Pausing waits for idle: no user connection may be open for the idle interval (5 minutes to 1 day, default 5 minutes). An associated RDS Proxy keeps connections open, so do not price a proxy together with automatic pause.
- Resume takes about 15 seconds, and 30 seconds or more after more than a day paused. The first request after idle waits for it. With the Data API the application must retry (`feature-mapping-vercel-dms-cost.md` § Automatic Pause and the Data API).
- Storage and every other charge that is not tied to the instance continue while it is paused.

### Step 4: Present Source vs Aurora Comparison

Present the source platform cost alongside the RECOMMENDED Aurora option AND the full option range:

| Cost Component | Source Platform (current) | Aurora — Recommended Option |
| -------------- | ------------------------ | --------------------------- |
| Compute | $ (from you or the plan) | $ (recommended option from Step 3) |
| Storage | $ (from user) | $ (calculated) |
| I/O | Included / $ | $ (estimated) |
| Backup | Included / $ | $ (estimated) |
| Connection pooling | Included / $ | $ (RDS Proxy, if needed) |
| Data transfer | Included / $ | $ (estimated) |
| **Total monthly** | **$** | **$** |

Then add: "I compared 6 pricing options for Aurora. Here's the range:"

| Option | Monthly Total | vs Source Platform |
| ------ | ------------- | ------------------ |
| Provisioned On-Demand | $ | +/- X% |
| Provisioned 1-Year RI | $ | +/- X% |
| Provisioned 3-Year RI | $ | +/- X% |
| DB Savings Plan (1-Year) | $ | +/- X% |
| Serverless v2 | $ | +/- X% |
| Serverless v2 + Savings Plan | $ | +/- X% |

Include notes on:

- Which option is recommended and why (based on workload pattern, commitment tolerance, budget)
- DB Savings Plans vs Reserved Instances: Savings Plans offer flexibility to change instance types/sizes; RIs are locked to a specific instance type but may offer slightly deeper discounts
- Serverless v2 trade-off: lower cost at low utilization, potentially higher cost at sustained high utilization
- Graviton savings (~20% vs Intel) if not already using Graviton instances

If the source platform includes managed features beyond the database (auth, storage, realtime, etc.), note that those replacement costs are estimated separately in the platform-specific reference file (e.g., `references/shared/feature-mapping-platform.md`).

### Step 4b: Write cost-estimate.json

Save the result of Steps 1 to 4 as `$MIGRATION_DIR/cost-estimate.json`, using the shape in `references/shared/schema-cost-estimate.md`. The plan report in A5 takes every dollar figure from this file, so write it from the queried prices, never from memory. Contains no secrets.

- **Six options.** `options` holds all six options of the Step 3 summary table, in that order. An option that does not apply stays in the list with `applicable: false`, null totals, and the reason in `notes`.
- **Recommended option.** `recommended` names one option key, repeats that option's `monthly_total`, and carries the rationale, a confidence level, `conditions` (what must hold for the choice to be right), and `would_flip_if` (what would change the choice). Both lists may be empty.
- **Unknown current cost.** If the user does not know the current Supabase cost, set `source.current_monthly` to `null`, `source.current_monthly_status` to `unknown` and `source.current_monthly_source` to `unknown`, and set every `vs_source_pct` to `null`. Do not guess a source figure.
- **Source of the figure.** Write `source.current_monthly_source` (`mcp`, `user_stated` or `unknown`) and the same value under `source` in `preferences.json`. The plan states it in the Costs section.
- **Free plan or $0 baseline.** When `source.current_monthly` is 0, set every `vs_source_pct` to `null` and `interpretation.aurora_costs_more` to `true`, with drivers from `references/shared/aurora-capabilities.md`. Never present the result as a saving: the plan says the migration adds cost, and for a Free plan that backups, point-in-time restore and availability are a change in what the user gets.
- **Pricing basis per option.** Set `pricing_basis` on every option: `live` when its rates came from the pricing queries, `approximate` when they did not. The two Savings Plan options are `approximate` unless live rates exist, because Database Savings Plan rates are not in the Price List API. Start the `notes` of an approximate option with `Approximate.`, and write `pricing_source.note` so it says which options are approximate and why (published maximum discounts, not live prices). `pricing_source.status` stays `live` when only those options are approximate. If live pricing was unavailable, status is `estimate` and every option is `approximate`.
- **Pricing source.** Record `pricing_source.method` (`aws_pricing_mcp`, `price_list_api`, or `published_rates`), `status` (`live`, or `estimate` when live pricing was unavailable), and `as_of` (`YYYY-MM-DD`).
- **Interpretation.** Set `interpretation.aurora_costs_more` (null when the current cost is unknown). When it is true, list the drivers from `references/shared/aurora-capabilities.md`, weighted by Q4, in `interpretation.drivers`.
- **Dollar amounts in text.** `notes`, `note`, `rationale`, `conditions`, `would_flip_if`, and `drivers` are rendered into the plan, and the validator rejects any dollar amount in them that is not a figure stored in `cost-estimate.json`. To quote a rate, add it to `unit_rates[]`. Better, keep rates out of the text and refer to the figure by name.
- **Auto-pause.** For a non-production Serverless v2 recommendation, write `target.auto_pause`, `target.awake_hours_per_month` and `target.awake_acu`, store the ACU rates as `unit_rates[]` entries `acu_hour` and `acu_hour_savings_plan`, and price `serverless_v2` and `serverless_v2_savings_plan` as awake hours times awake ACU times the matching rate. The renderer adds the sentence that the first request after idle waits for a resume to the `serverless_v2` notes, so do not write it in the notes yourself. Add a `recommended.conditions` entry (or a plan condition) that names the resume wait and the retry the application needs. Write it without a duration (no seconds, hours, or days): these lists are copied into plan sections that the validator rejects durations in. In `recommended.would_flip_if`, say that a workload that cannot wait for a resume needs `auto_pause` false and the 0.5 ACU minimum.
- **Consistency.** Each applicable option's `monthly_total` equals `monthly_compute` plus `monthly_non_compute` (within $1), and `recommended.monthly_total` equals the keyed option's total. The validator in A5 rejects a file that breaks these rules.

### Step 5: User Confirmation

Present the cost analysis and ask: "Does this cost estimate look reasonable? Any questions before we proceed?"

The cost analysis is a key deliverable of the Assess phase — do not skip it even if the user doesn't explicitly ask for it.

## Deliverables

- Source database inventory (tables, sizes, row counts, extensions, types)
- Application-to-database dependency map
- Performance baseline report (CPU, memory, IOPS, connections, slow queries)
- Platform-specific feature dependency map
- Extension compatibility matrix
- Tables without primary keys (CDC impact)
- Data type compatibility flags
- RLS policy inventory and migration decision
- Network and security architecture plan
- DMS resource naming plan (if using DMS)
- Recommended migration approach with justification
- Preliminary cost comparison (source platform vs Aurora/RDS), saved as `$MIGRATION_DIR/cost-estimate.json` (Step 4b)
- Migration plan report, saved as `$MIGRATION_DIR/migration-plan.html` and `$MIGRATION_DIR/migration-plan.md` (written in A5, `phases/assess/assess-confirm.md`)
- Risk assessment and mitigation plan

## Success Criteria

- Complete database inventory documented with sizes and object counts
- Performance baselines established for key metrics
- All compatibility issues identified and documented
- Network connectivity plan validated (security groups, VPC, private endpoints)
- Cost analysis shows clear comparison between source and target
- Migration approach selected with justification
- Risks identified with mitigation plans
- Stakeholder approval to proceed to Mobilize phase

## Timeline

Typically 1–3 weeks for a single database, 3–6 weeks for a multi-database portfolio.

## Next Steps

Proceed to the Mobilize phase to provision the target environment, migrate the schema, set up replication, and execute a pilot migration.
