# Migration Plan Report Template

How Assess step A5 renders the migration plan the user reads before anything is created on AWS. The plan is one shareable HTML file and one Markdown twin with the same content. Load this file only when writing or revising the plan. It is not loaded in any other phase.

The render helper `scripts/render-supabase-migration-plan.py` renders both files from the inputs below and reads the CSS from this file. The hand-written route stays the fallback when Python or the script is unavailable. The helper does not replace the validator.

The plan is a draft for review. It draws only on Assess data. It never reads from AWS, never changes the source, and never creates a resource.

## Inputs

| Artifact in `$MIGRATION_DIR` | Used for |
| ---------------------------- | -------- |
| `source-inventory.json` | Sections 2, 3 (detected), 6 (D9), 8 (instantiated risks). Shape in `schema-source-inventory.md` |
| `preferences.json` | Sections 1 (verdict), 3 (intent), 4, 5, 12 (`assumptions[]`), 13 (`decisions.approval`). Shape in `intake-catalog.md` |
| `cost-estimate.json` | Every dollar figure in sections 1 and 7. Shape and anchors in `schema-cost-estimate.md` |
| `decision-summary.md` | The ten-row decision table in section 4, word for word |
| `.phase-status.json` | Read by the validator to check state matches the mode |

Always render fresh and overwrite `migration-plan.html` and `migration-plan.md`. Never patch an earlier file and never write a `-v2` copy.

## Trust Rules

- Every dollar figure comes from `cost-estimate.json`. Never type a figure from memory or from chat. If the file is missing, return to A4 and write it.
- Monthly figures are whole dollars, rounded half up (`98.5` shows as `$99`, `2.5` as `$3`). Cents appear only below `$2` or on a per-unit rate such as `$0.12/ACU-hr`. Write dollars as `$N`; no other currency format, no scale suffixes such as `k`, and no amount spelled out in words.
- Say "estimated monthly" in every section that shows a dollar figure.
- Show the pricing source in the cost section as `Pricing source: <method label>, <status>, as of <YYYY-MM-DD>`. Method labels: `AWS Pricing MCP server`, `AWS Price List API`, `Published AWS rates`. When the status is `estimate`, live pricing was unavailable and every figure is an estimate. When any option is `approximate`, show `pricing_source.note` in its own paragraph directly under that line; it names the approximate options.
- No secrets: no keys, tokens, passwords, connection strings with credentials, or row data. The validator rejects them in the plan, the twin, and the JSON inputs.
- Executive sections (`decision-summary`, `exec-costs`, `exec-risks`) name what the reader controls. No `*.json` file names and no `aws_*` resource IDs.
- No durations and no schedule in `decision-summary` and `phases-and-gates`: no days, weeks, or hours (digits or spelled out), and no "Week N". No human-labour cost anywhere (no engineer-hours, person-weeks, FTE, or labour rates).
- Make no claim about Aurora and outbound IPv6. For an IPv6-only Supabase source, point to `prerequisites-and-connectivity.md` § IPv6 and Dual-Stack Connectivity for the online migration route.
- Escape every value taken from the database, the workspace, or the user before it goes into the HTML: `&`, `<`, `>`, `"`, and `'` become entities. In the Markdown twin, put a backslash before `\`, backticks, `<`, `*`, `[`, `]`, a `!` that precedes `[`, an `_` that is not between two letters or digits, and an `&` that starts an entity, so a value never becomes a link, an image, emphasis, or an entity. Escape `|` the same way inside table cells. The validator rejects an unescaped link or image in the twin.
- No inline event handlers, no `javascript:` or `data:` URLs, no `iframe`, `object`, `embed`, `form`, `base`, or `meta http-equiv`.
- Headings use plain titles. No "Section N" labels. Dates are ISO (`YYYY-MM-DD`). Every status has a text label, so color is never the only signal. Real sequences use ordered lists.

## Sections

Thirteen sections, always all present, in this order. The `<h2>` text and the Markdown `##` text must match the title column exactly. The page has one `<h1>` (and the Markdown one `#`): `Supabase to Aurora PostgreSQL Migration Plan`.

| # | Section ID | `<h2>` title | Source | Fast Path |
| - | ---------- | ------------ | ------ | --------- |
| 1 | `decision-summary` | Migration Plan Summary | `decisions.plan_verdict`, `cost-estimate.json` | Same |
| 2 | `source-inventory` | Source Database Inventory | `source-inventory.json`, D1 to D14 labels from `intake-catalog.md`. The D11 result says which source decided the extension labels (`aurora_source`): Assess labels are documentation-based and are checked again on the cluster at Mobilize | Keep 14 rows, one-line results |
| 3 | `feature-audit` | Supabase Features and AWS Replacements | detected from `source-inventory.json`, intent from `preferences.json` | Keep the six rows |
| 4 | `migration-strategy` | Migration Path and Strategy | `decisions.path`, `decision-summary.md` | Same (ten rows) |
| 5 | `target-config` | Target Aurora Configuration | `preferences.json` `target.*`, Assess Decision 6 and 3 | Same |
| 6 | `network-plan` | Network and Connectivity Plan (Preliminary) | Assess Decision 3, D9, `behavioral-rules.md` | Two or three lines |
| 7 | `exec-costs` | Estimated Monthly Cost Comparison | `cost-estimate.json` | Same |
| 8 | `exec-risks` | Top Risks | `assess-analysis.md` § Risk Assessment plus instantiated rows | At most four rows |
| 9 | `rollback-plan` | Rollback Plan | Assess Decision 9, `migrate-cutover.md` § Rollback Procedure | Two or three lines |
| 10 | `cutover-plan` | Cutover Plan | Assess Decision 8, `strategy-reference.md` § Cutover Checklist | Short sequence, gate sentence stays |
| 11 | `phases-and-gates` | Phases and Gates | `SKILL.md` § Execution | Same four items, shortened |
| 12 | `exec-assumptions` | Assumptions and Open Items | `preferences.assumptions[]`, `metadata.*` | Same |
| 13 | `plan-approvals` | Approvals | `decisions.plan_confirmed`, `decisions.approval` | Same |

### Per-section rules

- **1. Summary.** Order: `<p class="verdict-headline">` with `plan_verdict.outcome_label` (typography only, never a `badge-verdict-*` pill); `<p class="verdict-meta">Migration path: <path label> · Mode: <Full Path or Fast Path></p>`; one cost sentence holding `aurora_monthly_recommended` and, when known, `supabase_monthly_current` (otherwise "Current Supabase cost unknown"; when `supabase_monthly_current` is 0 the sentence ends `, against $0 on Supabase today, so this migration adds cost.`); `<h3>Conditions</h3>`; `<h3>What would change this</h3>`; the next-step line. Under each `<h3>` show plan-level entries and Aurora-option entries as separate lists, each with a `<p class="list-label">`. When a list is empty, say "No conditions apply." Every entry of `plan_verdict.conditions`, `recommended.conditions`, `plan_verdict.would_flip_if` and `recommended.would_flip_if` appears as a list item. Next-step line: decision mode "Confirm to continue to Mobilize, save the plan, or adjust it."; confirmed mode "Plan confirmed. Mobilize is next." Path labels: `offline` Offline, `online-native-replication` Online (native replication), `online-dms` Online (DMS), `hybrid` Hybrid.
- **2. Inventory.** Table headers `ID`, `What`, `Result`, rows `D1` to `D14` in order. An item in `unavailable[]` reads `not collected: <reason>` with the reason from the inventory. The `D10` Result shows the region when `project.region` is set and is not `unknown` (for example `region us-east-1`); the region comes from Q2.
- **3. Features.** Table headers `Feature`, `Detected`, `Your intent`, `AWS replacement`, `Status`. Rows in order: Auth, Storage, Realtime, Edge Functions, PostgREST/SDK, Row-Level Security. `Detected` is `Yes` or `No` and must match the inventory (Row-Level Security: any policy or table with RLS). Not detected means intent `n/a`. Replacement names come from `feature-mapping-platform.md` and `auth-comparison.md`. Status wording: when `rls.public_tables_without_rls` is above 0, the Row-Level Security row Status is `Decision needed` even if no policy was detected. Otherwise an undetected feature gets `Not applicable`; intent "keep on Supabase" gets `Out of scope`; a replacement that has not started gets `Not started`. When Auth is detected with users, `application.uses_supabase_auth_calls` is false and `features.auth.intent` is null (Q16 has no answer for Auth), the Auth row reads intent `Not yet decided`, replacement `None until you decide (no sign-in in the app)` and Status `Decision needed`; the plan lists no Cognito work for it. Never write `Not needed` in a Status cell.
- **4. Strategy.** A paragraph with the path, size, downtime tolerance, primary-key status and the IPv4 or IPv6 result, then the validation method, then `<h3>Decision table</h3>` with headers `Decision`, `Choice`, `Justification` and the ten rows copied from `decision-summary.md`. The decision names, in order:
  `Target engine`, `App refactoring scope`, `Connectivity method`, `Migration approach`, `DMS involvement`, `Instance sizing`, `RLS handling`, `Cutover strategy`, `Rollback strategy`, `Cost estimation scope`.
  When Assess Decision 1 recommended RDS PostgreSQL and the user chose Aurora, the user's choice of Aurora is the override of the RDS PostgreSQL recommendation, and the `Target engine` justification carries the wording from `assess-decisions.md` § Assess Decision 1 ("chosen by you over the RDS PostgreSQL recommendation ... This plan prices Aurora only."). Do not add an RDS option or an RDS figure.
  If the source is IPv6-only (`connectivity.ipv6_only`), add a sentence that online migration for an IPv6-only source is covered under "Dual-Stack" in `prerequisites-and-connectivity.md`.
  When the path is `online-native-replication` or `hybrid`, add the next paragraph as well, in the Strategy and in the Network section: "For an IPv6-only source the online route is DMS in dual-stack mode, DMS over the Supabase IPv4 add-on with a NAT gateway and a private replication instance (Route C, the architecture; the user verifies it in their own environment), native replication over the IPv4 add-on path, native replication through a relay instance you operate, or native replication from a publicly accessible dual-stack Aurora writer when you require that. A direct subscription from a private dual-stack writer timed out in the tests listed under Verification status in the prerequisites reference."
- **5. Target.** Table `Setting`, `Value`: region, cluster, engine version, database name, capacity, availability, encryption, backup retention, and Data API with OIDC when the application runs outside the VPC. The `Engine version` row reads `Aurora PostgreSQL <major> (newest available minor, confirmed at Mobilize)` when `target.cluster.version` is a major only (no dot), and `Aurora PostgreSQL <x.y> (pinned by you)` when the user pinned a minor. The plan never states a minor the user did not pin: the minor is chosen at Mobilize from `aws rds describe-db-engine-versions --engine aurora-postgresql`. When `target.account` is recorded, add the row `AWS account` after `Region`: `<id>, <environment label>, shared with other teams: yes|no`, followed by `, acknowledged by you` when the environment is `production` or `unknown` and `acknowledged` is true. Environment labels: `test`, `non-production`, `production`, `unknown`. When `target` is recorded, add the row `Existing resources found` after `Cluster`: each recorded resource as `<type> <id>: <note>` separated by semicolons, or `None found` for an empty list. When `target.existing_resources` is absent (PF7 was skipped), the helper writes the fixed sentence `Not checked: the existing-resources check (PF7) did not run.` When `target.prior_migration_evidence` is true, the row ends with the sentence "The source holds awsdms tables or the account holds DMS resources named after this app, which points to an earlier migration of this database."
- **6. Network.** Must say the section is preliminary and contain the sentence "Mobilize Decision 0 verifies subnets and CIDRs with your consent before anything is created." State that Aurora stays private: Never enable public database access unless the user explicitly requires it with a valid reason. When `target.public_access_exception` is null, keep the sentence "Public database access stays off, and no exception has been requested." When it is set, render `Public access exception (required by you): <reason>` (HTML-escaped) in this section and in the Markdown twin, and do not also say that no exception was requested. State the Assess Decision 3 method, the D9 result, and SSL enforced. For an IPv6-only source on a native replication or hybrid path, also add the IPv6-only online route sentence from the Strategy bullet. For an IPv6-only source on the `online-dms` path, also add one of two sentences, chosen by `decisions.network_route` (optional: `public_dual_stack`, `private_relay`, `private_nat` or `undecided`; absent means `undecided`). With `public_dual_stack`: "Route A: the DMS replication instance will have a public address, because it must reach an IPv6-only source. You are asked before it is created. Aurora stays private." With `undecided`: "If you choose Route A, the DMS replication instance will have a public address, because it must reach an IPv6-only source. You are asked before it is created. Aurora stays private. Route B2 (a relay host you operate) and Route C (the IPv4 add-on with a NAT gateway) keep the replication instance private." With `private_relay` or `private_nat` the sentence is left out. When the connectivity method is not the Data API, also state inbound port 5432 only from the application security group. For the Data API, say the target needs no inbound rule (port 5432 is opened only for an application host in the VPC, native replication, or DMS) and that Mobilize creates the security group without inbound rules. No AWS reads.
- **7. Costs.** See Cost Rendering. When the migration path is `online-dms`, add the sentence "The AWS DMS replication instance is not part of these figures. It is priced at Mobilize from the AWS Price List and runs only while the migration runs." after the unit rate line.
- **8. Risks.** Table headers `Risk`, `Impact`, `Likelihood`, `Mitigation`. Start from the six rows of `assess-analysis.md` § Risk Assessment, then add a row only when the data triggers it, naming the facts: row-level security disabled on tables exposed through the public API key (`rls.public_tables_without_rls` above 0, a security exposure), each table without a primary key, each extension that is not `compatible` and is used (`used` true or absent in `source-inventory.json`), the count of RLS policies that call Supabase functions, replacement services not started, an unknown current cost. At least three rows on the Full Path; on the Fast Path at least one and at most four. Choose rows in this priority order: security exposure first (RLS disabled on public tables), then data-triggered rows (one row per trigger type), then the generic rows in the order of `assess-analysis.md` § Risk Assessment, so the generic data-loss row is kept whenever there is room. On the Fast Path the validator checks that the row-level security row comes first when RLS is disabled on public tables; it does not check the order of the other rows. When RLS is disabled on public tables, Open items also carries two items that mention row-level security and the application (see Section 12). When `cost-estimate.json` `target.auto_pause` is true, the resume wait is a risk: add a row that names the resume wait and the retry the application needs, or record it as a condition in `recommended.conditions` or `plan_verdict.conditions` (use the condition on the Fast Path when the four-row cap leaves no room). The validator accepts either, and requires the word `resume` in it. Impact and likelihood carry a text label; a `badge` class only decorates it.
- **9. Rollback.** The Assess Decision 9 strategy by name, when it applies, the data-loss risk, what must exist before cutover, the steps, and that the source stays until the stabilization period ends. Use only what `migrate-cutover.md` documents. No invented thresholds and no durations.
- **10. Cutover.** The Assess Decision 8 strategy, the write-stop and verify sequence as an ordered list, and the sentence that starts with the words `CUTOVER GATE` (from `assess-confirm.md`): data validated and the refactored application tested against Aurora on a preview or staging deployment. A maintenance window the user stated may be quoted.
- **11. Phases.** One `<ol>` of exactly four items that start with Assess, Mobilize, Migrate, Modernize, each with "Entry:" and "Exit:" from `SKILL.md` § Execution. The Mobilize item says the Mobilize Decision 0 network assessment comes first. The Migrate item names the CUTOVER GATE.
- **12. Assumptions.** Three `<h3>` blocks: `Assumptions` (table `ID`, `Assumption`, `Value applied`, `What it decides` for status `defaulted`), `Deferred to later phases` (table `ID`, `Question`, `Asked at` for status `deferred`), and `Open items` (a list). Every ID in `metadata.questions_defaulted` and `metadata.questions_deferred` appears. When `cost-estimate.json` `target.auto_pause` is true, the Assumptions table always has the row `Q17` (workload shape) and its `Value applied` shows the awake hours per month and the awake ACU behind the Serverless v2 compute figure, for example "160 awake hours per month at 0.5 ACU". When `objects.dms_artifacts` is not empty, Open items carries an item that names `awsdms` and says those tables are excluded from the copy and from the table counts, for example "1 table named awsdms_heartbeat was left by an earlier DMS task and is excluded from the copy and from the table counts." When `target.existing_resources` is not empty or `target.prior_migration_evidence` is true, Open items carries an item that names every recorded `id` and tells the user to decide between reusing and creating (restoring into an existing cluster can collide with contents this plan does not know). With evidence and no recorded `id`, the item says the source points to an earlier migration and asks the user to check for resources it left in the account before creating a new cluster. When Auth is in the state described under Features (users, no sign-in calls, no Q16 answer), Open items carries the item "Auth: decision needed, no sign-in in the app. The Supabase project has users, and the app source has no Supabase Auth calls. No Amazon Cognito work is planned until you answer the Auth part of Q16.", and the Risks table has no "Auth replacements not started" row. When `rls.public_tables_without_rls` is above 0, Open items carries two separate items. The exposure item says the source stays exposed to anyone holding the public key until it is secured or decommissioned, and mentions row-level security; it may say that enabling RLS without policies blocks all access, and that the remediation SQL is the user's to run. The authorization item says that after cutover the application stops using the public key, so authorization has to be enforced in the application, server-side, because Aurora is reached with IAM through the Data API. When the connectivity method is not the Data API, replace the last clause with the connection method from `Connectivity method`. The count is read from `rls.public_tables_without_rls` only, never derived from `tables_with_rls`.
- **13. Approvals.** First line: "No AWS resource is created and no application code changes before the plan is confirmed." Decision mode: `Plan confirmed: no (pending your review)` and `Approver: not yet recorded`. Confirmed mode: `Plan confirmed: yes`, `Approver: <decisions.approval.approver>`, `Confirmed on: <decisions.approval.confirmed_on>`.

The contents list, `<nav class="toc" id="toc" aria-label="Table of contents">`, sits after the summary. Its first child is `<p class="toc-title">Contents</p>`, followed by one underlined, blue link to each of the thirteen sections. The footer reads `Generated by Supabase to AWS Migration Advisor - draft for review; verify figures before sign-off.` The Markdown twin ends with `_Draft for review; verify figures before sign-off._`.

## Verdict Rules

`decisions.plan_verdict` is set before rendering, from Assess data only:

- `go`: no plan condition and no Aurora-option condition. It is derived from the data: `go` is not allowed when any table lacks a primary key, any extension is not `compatible` on Aurora, the source is IPv6-only, any RLS policy calls Supabase functions, or `target.account.shared` is true.
- `conditional_go`: at least one condition. Typical triggers are the same five facts, or a feature replacement not yet decided. When `target.account.shared` is true, one plan condition is a short sentence that contains the word `shared`, for example "The AWS account is shared with other teams, so confirm that new resources cannot collide with theirs." An unknown current cost alone does not block. Row-level security disabled on public tables is a risk row and two open items (see Section 12). It does not change the verdict by itself and is not a `go` blocker.
- `defer_for_evidence`: pricing is not live and the current cost is unknown, or a required answer is unresolved. Required when the pricing status is `estimate` and `source.current_monthly` is null. Render the next-step box with the `verdict-warning` class.

`outcome_label` is `Proceed`, `Proceed with conditions`, or `Defer until evidence is gathered`. Write `conditions[]` and `would_flip_if[]` as short sentences a manager can act on.

## Cost Rendering

Anchors tie a rendered figure to `cost-estimate.json`. Wrap the figure in an element with `data-cost-key`. The names are defined in `schema-cost-estimate.md`; the plan uses these:

- `aurora_monthly_recommended`: required in `exec-costs` (and in the summary).
- `supabase_monthly_current`: required in `exec-costs` when `current_monthly` is not null. Never rendered when it is null.
- `option_monthly_<option key>`: required for every applicable option, in `exec-costs`.
- `option_pct_<option key>`: optional, a signed whole percent such as `+76%`. Never rendered when null.
- `component_<key>_aurora` and `component_<key>_source`: optional, one per numeric cell of the component table.
- `replacement_<feature>`: optional, one per replacement-service row.

`exec-costs` holds, in order: a line saying every figure is an estimated monthly cost, followed by the sentence "Each figure is rounded separately, so the parts may not add up to the total." (Compute plus Other can differ from Total by under a dollar; the validator requires the sentence); the `Pricing source:` line; the current-cost line (`Supabase today: $N estimated monthly, as you provided.`, with "as read through the Supabase MCP." when `source.current_monthly_source` is `mcp`; or "Current Supabase cost is unknown; savings or increase cannot be stated."); then, when `source.current_monthly_source` is present, the source line below; then these blocks.

Source line, one per value of `source.current_monthly_source` (written in the Costs section and in the Markdown twin; the helper and the validator hold the same text):

- `mcp`: "Source of the Supabase figure: the plan read through the Supabase MCP."
- `user_stated`: "Source of the Supabase figure: stated by you."
- `unknown`: "Source of the Supabase figure: unknown."

Zero baseline. When `source.current_monthly` is 0 (a Free plan, or any plan the user states at zero), add this paragraph after the source line and never claim savings: `Supabase today is $0 per month, so this migration adds cost. It does not save money.` The options table shows `Adds cost` in `Versus Supabase today`, no percentage appears, and `Why Aurora costs more` lists the drivers. When `source.plan` is Free as well, add one more paragraph that says what changes. Its text depends on `target.auto_pause`. The date in it is the day the Free-plan facts were read from the Supabase pricing page, and the text states no plan price.

- `target.auto_pause` false or absent: `A Free project has no automatic backups or point-in-time recovery and is paused after one week of inactivity (Supabase pricing page, checked 2026-10-21). Aurora keeps automated backups with point-in-time restore for the retention period you choose, and the cluster stays available all the time. That is a change in what you get, not a saving.`
- `target.auto_pause` true: `A Free project has no automatic backups or point-in-time recovery and is paused after one week of inactivity (Supabase pricing page, checked 2026-10-21). Aurora keeps automated backups with point-in-time restore for the retention period you choose. This cluster pauses when idle and resumes on the next request, which is a shorter pause than a week and ends by itself. That is a change in what you get, not a saving.`

Blocks:

1. `<h3>Source versus recommended Aurora option</h3>`: table `Component`, `Supabase today`, `Aurora (<option label>)`, `Notes`; one row per `component_comparison` entry using its `label`; a `Total` row. Caption starts `Estimated monthly cost:`. A null source figure reads "Included in plan" or "Unknown".
2. `<h3>Aurora pricing options</h3>`: table `Option`, `Commitment`, `Compute`, `Other`, `Total`, `Versus Supabase today`, `Notes`; all six options in the stored order, first cell equal to the option `label`. Compute, Other and Total show the three stored figures. A non-applicable option shows "Not applicable" and its reason in Notes. Mark the recommended row "Recommended" in Notes. The Notes cell of an option whose `pricing_basis` is `approximate` starts with `Approximate.` A unit rate from `unit_rates[]` may follow as one line. When `target.auto_pause` is true, the Notes cell of the `Serverless v2` row says that automatic pause means the first request after idle waits for a resume, for example "Automatic pause: the first request after idle waits for a resume." The Section 12 Q17 row (see Assumptions) shows the awake hours and ACU behind the Compute figure.
3. `<h3>Recommended option</h3>`: the recommended option, the anchored total, confidence, and `Rationale:` followed by `recommended.rationale` unchanged.
4. `<h3>Why Aurora costs more</h3>`: only when `interpretation.aurora_costs_more` is true. One list item per `drivers[]` entry.
5. `<h3>Replacement services</h3>`: only when `scope` is `database_plus_replacement_services` (Q12 default is `database_only`; `preferences.json` `cost.scope` equals the file's `scope`). Then every detected feature whose intent is not `n/a` or keep-on-Supabase has an entry. Table `Supabase feature`, `AWS service`, `Estimated monthly`, `Status`. Option totals are database-only; replacement services are listed on their own.

Round when rendering (`97.4` shows as `$97`). The validator compares both the rendered figure and the stored figure after the same rounding. Any dollar amount that is not a figure in `cost-estimate.json` fails the check, so do not add sums or differences that the file does not hold.

## CSS and HTML Skeleton

Self-contained: one inline `<style>` block, no JavaScript, no external stylesheet, font, image, or script, no animation. Text contrast is at least 4.5:1 (links 7:1). Use literal colours only. No CSS custom properties, no `var()`, no `:root`: sandboxed previewers ignore them, and the borders, link colour, and cards disappear. Section gaps stay at or below 2rem. Copy this block as is. The render helper reads it, so it must stay the first fenced `html` block of this file that holds a `<style>` element.

```html
<style>
  * { box-sizing: border-box; }
  body {
    margin: 0; background: #f6f8fa; color: #1f2328;
    font: 15px -apple-system, BlinkMacSystemFont, "Segoe UI", Helvetica, Arial, sans-serif;
    line-height: 1.5;
  }
  .report { max-width: 1040px; margin: 0 auto; padding: 2rem 1.5rem 4rem; }
  h1 { font-size: 1.85rem; margin-bottom: 0.25rem; border-bottom: 3px solid #ff9900; padding-bottom: 0.5rem; }
  h2 { font-size: 1.3rem; margin: 0 0 0.5rem; border-bottom: 1px solid #afb8c1; padding-bottom: 0.4rem; }
  h3 { font-size: 1.05rem; margin: 0.9rem 0 0.35rem; color: #424a53; }
  p, ul, ol { margin: 0.4rem 0 0.7rem; }
  section {
    background: #ffffff; border: 1px solid #afb8c1; border-radius: 8px;
    padding: 0.75rem 1.25rem; margin: 0 0 0.35rem; scroll-margin-top: 1rem;
  }
  section > :last-child { margin-bottom: 0; }
  .verdict-headline {
    display: inline-block; margin: 0.35rem 0 0.1rem; padding-bottom: 0.15rem;
    border-bottom: 3px solid #0d7377; font-size: 2rem; font-weight: 700;
    letter-spacing: -0.02em;
  }
  .verdict-meta { color: #59636e; font-size: 0.92rem; margin: 0.2rem 0 0.6rem; }
  .verdict {
    background: #dafbe1; border: 1px solid #4ac26b; border-left: 4px solid #1a7f37;
    border-radius: 6px; padding: 0.7rem 1rem; margin: 0.7rem 0;
  }
  .verdict-warning { background: #fff8c5; border-color: #d4a72c; border-left-color: #9a6700; }
  .list-label { font-weight: 600; margin-bottom: 0.15rem; }
  table { width: 100%; border-collapse: collapse; margin: 0.6rem 0 0.7rem; background: #fff; font-size: 0.88rem; }
  caption { text-align: left; font-weight: 600; padding: 0.3rem 0; color: #424a53; }
  th, td { border: 1px solid #afb8c1; padding: 0.4rem 0.65rem; text-align: left; vertical-align: top; }
  th { background: #f6f8fa; font-weight: 600; }
  tbody tr:nth-child(even) td { background: #fafbfc; }
  td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
  .badge { display: inline-block; padding: 0.15rem 0.6rem; border-radius: 2rem; font-size: 0.78rem; font-weight: 600; }
  .badge-impact-critical { background: #fce8e6; color: #a1171a; }
  .badge-impact-high { background: #fef7e0; color: #8a4600; }
  .badge-impact-medium { background: #fef7e0; color: #6f4e00; }
  .badge-impact-low { background: #f1f3f4; color: #454c54; }
  .badge-like-high { background: #fef7e0; color: #8a4600; }
  .badge-like-medium { background: #fef7e0; color: #6f4e00; }
  .badge-like-low { background: #f1f3f4; color: #454c54; }
  .toc {
    background: #ffffff; border: 1px solid #afb8c1; border-radius: 8px;
    padding: 0.7rem 1.25rem; margin: 0 0 0.4rem;
  }
  .toc-title { margin: 0 0 0.3rem; font-size: 0.95rem; font-weight: 700; color: #1f2328; }
  .toc a { display: inline-block; margin: 0.15rem 0.9rem 0.15rem 0; color: #0550ae; text-decoration: underline; text-underline-offset: 0.15em; cursor: pointer; }
  .toc a:hover { color: #033d8a; text-decoration-thickness: 2px; }
  a:focus-visible, summary:focus-visible { outline: 3px solid #0550ae; outline-offset: 2px; border-radius: 2px; }
  footer { text-align: center; color: #59636e; font-size: 0.8rem; margin-top: 1.5rem; padding-top: 0.8rem; border-top: 1px solid #afb8c1; }
  @media (max-width: 700px) {
    .report { padding: 1rem 0.75rem 2rem; }
    section { padding: 0.75rem 0.9rem; }
    .toc a { display: block; }
    table { display: block; overflow-x: auto; }
  }
  @media print {
    body { background: #fff; }
    .report { max-width: none; padding: 0; }
    section, tr { break-inside: avoid; }
  }
</style>
```

Page skeleton. Square brackets mark values to fill in. Repeat the section pattern for sections 2 to 13.

```html
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Supabase to Aurora PostgreSQL Migration Plan</title>
<style>/* the block above */</style>
</head>
<body>
<div class="report">
<h1>Supabase to Aurora PostgreSQL Migration Plan</h1>
<section id="decision-summary">
<h2>Migration Plan Summary</h2>
<p class="verdict-headline">[outcome_label]</p>
<p class="verdict-meta">Migration path: [path label] · Mode: [Full Path or Fast Path]</p>
<p>Estimated monthly Aurora cost: <strong data-cost-key="aurora_monthly_recommended">[$N]</strong> ... </p>
<h3>Conditions</h3>
<p class="list-label">Plan conditions</p>
<ul><li>[plan_verdict.conditions entry]</li></ul>
<h3>What would change this</h3>
<p class="list-label">Plan</p>
<ul><li>[plan_verdict.would_flip_if entry]</li></ul>
<div class="verdict"><strong>Next step:</strong> [next-step line]</div>
</section>
<nav class="toc" id="toc" aria-label="Table of contents">
<p class="toc-title">Contents</p>
<a href="#decision-summary">Migration Plan Summary</a>
<!-- one link per section, same titles -->
</nav>
<section id="exec-costs">
<h2>Estimated Monthly Cost Comparison</h2>
<p>Pricing source: [method label], [live or estimate], as of [YYYY-MM-DD]</p>
<h3>Aurora pricing options</h3>
<table><caption>Estimated monthly cost: Aurora pricing options, database cluster only</caption>
<thead><tr><th scope="col">Option</th><th scope="col">Commitment</th><th scope="col" class="num">Compute</th><th scope="col" class="num">Other</th><th scope="col" class="num">Total</th><th scope="col" class="num">Versus Supabase today</th><th scope="col">Notes</th></tr></thead>
<tbody>
<tr><td>[option label]</td><td>[commitment]</td><td class="num">[$N]</td><td class="num">[$N]</td><td class="num"><span data-cost-key="option_monthly_[option key]">[$N]</span></td><td class="num"><span data-cost-key="option_pct_[option key]">[+N%]</span></td><td>[notes]</td></tr>
</tbody></table>
</section>
<footer>Generated by Supabase to AWS Migration Advisor - draft for review; verify figures before sign-off.</footer>
</div>
</body>
</html>
```

Table rules: every table has a `<caption>`, a `<thead>`, and `scope="col"` (or `scope="row"`) on every `<th>`. Headings never skip a level (`h1`, `h2`, `h3`). A `<figure>`, if used, carries `role="img"`, an `aria-label`, and a `<figcaption>`.

## Markdown Twin

`migration-plan.md` is for pasting into chat, tickets, and documents.

- No HTML tags outside inline code.
- Write the verdict as `Verdict: **<outcome_label>**` and the next step as `Next step: <line>`. Do not use a paragraph that is only bold or italic text for anything except the closing footer line.
- `#`, `##`, and `###` headings equal the HTML `<h1>`, `<h2>`, and `<h3>` text, in the same order.
- The same tables as pipe tables with the same cell text, blank lines around every table and list.
- The same set of dollar figures as the HTML. Keep a space before each dollar sign so chat tools do not read two figures as a formula.
- The verdict label, every condition and would-change item, the ten decision names, the approvals lines, and the footer line appear.
- Both files use the same data. Do not summarize the Markdown differently.

## Validate

Run the validator after rendering, with absolute paths. `<SKILL_BASE>` is the directory that holds this skill's `SKILL.md`.

```bash
python3 "<SKILL_BASE>/scripts/validate-supabase-migration-plan.py" "$MIGRATION_DIR/migration-plan.html" --mode decision --migration-dir "$MIGRATION_DIR"
python3 "<SKILL_BASE>/scripts/validate-supabase-migration-plan.py" "$MIGRATION_DIR/migration-plan.html" --mode confirmed --migration-dir "$MIGRATION_DIR"
```

- `--mode decision` is for the draft shown at the confirmation gate, and for a plan the user saved without confirming. Approvals are pending, `current_phase` is `assess`, `phases.assess` is `in_progress`, and `run_mode` is absent or `decide`.
- `--mode confirmed` is for the re-rendered plan after the user confirmed. Approvals are stamped from `decisions.approval`. It runs before the state advance, so it accepts `phases.assess` as `in_progress` or `completed` (never `pending`) and `current_phase` as `assess` or `mobilize`. `phases.assess` `completed`, `run_mode` `decide_and_execute`, and `current_phase` `mobilize` go together.
- Both flags are required. A missing input file is a failure, not a skip.
- Success prints `REPORT_OK | structure=complete | sections=13/13 | mode=<mode>`. Failure prints `REPORT_FAIL`, with one bullet per problem.

The checks cover: inputs, the thirteen sections and their order, the contents list, the verdict, cost anchors and figures, estimate labels and the pricing line, currency format, cost-file consistency, the fixed tables, wording rules, assumptions, HTML safety and escaping, self-containment, the inline CSS (literal colours only, no custom properties or `var()`, link style, section spacing) and its contrast, the footer, secrets, the Markdown twin and its table cells, replacement services, a recorded public access exception, the contract constants, and state by mode.

Do not present the plan, and do not ask the confirmation question, until the validator prints `REPORT_OK`. On `REPORT_FAIL`, fix the rendered files or the JSON they came from, then run it again. Never weaken the validator, and never edit a number that is not in `cost-estimate.json`.
