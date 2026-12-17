# Phase 4: Estimate AWS Costs (Orchestrator)

## Telemetry boundary

Load `references/vendored/telemetry/PROTOCOL.md` from the GCP skill root, including
when this phase is executed inline by another skill. In both reporting modes, reconcile with the explicit project root
after each persisted `.phase-status.json` update and before waiting, returning,
or advancing. This includes the post-Estimate decision and workshop state writes.

**Execute ALL steps in order. Do not skip or optimize.**

## Step 0: Pricing Mode Selection

Before running any sub-estimate file, determine the pricing source.

### Step 0a: Load Pricing Caches

Read `shared/pricing-cache.md` for AWS infrastructure rates. When the AI route is active, also read `shared/pricing-cache-source-provider.md` for source-provider (Gemini/OpenAI/Anthropic) rates and `references/vendored/ai/bedrock-pricing-cache.md` for Bedrock model and service rates. Check each cache's `Last updated` date in its header:

- If every applicable cache is <= 90 days old: **Cached prices are the primary source.** No MCP calls needed for services listed in the caches. Proceed to Step 1.
- If an applicable cache is > 90 days old: That cache is stale. There is no live pricing lookup to fall back to — keep using the cached rates, widen the stated accuracy band, and surface the staleness warning in Step 0b.

### Step 0b: Surface Status to User (ALWAYS run)

**Before any sub-estimate file runs**, display the pricing mode to the user so they know what to expect:

- **Infrastructure/source-provider cache only, ≤ 90 days**: "Pricing source: cached (updated [date], ±5-10% accuracy). No live pricing API required."
- **Bedrock cache only, ≤ 90 days**: "Pricing source: cached (updated [date], ±15-25% accuracy). No live pricing API required."
- **Both caches, ≤ 90 days**: "Pricing sources: infrastructure/source-provider cache (updated [date], ±5-10%) and Bedrock cache (updated [date], ±15-25%). No live pricing API required."
- **If an applicable cache > 90 days**: "⚠️ Pricing source: stale cache only (updated [date]). Proceeding with cached pricing; the applicable accuracy band may widen."
- **If a required service is NOT in cache**: "⚠️ Some services not in the applicable pricing cache. Those services will show `pricing_source: unavailable` in the estimate."

This prevents silent failures — the user sees the pricing constraint upfront, not after 5 minutes of estimation work.

### Step 0c: Region rates (any commercial target Region)

When `preferences.json` → `design_constraints.target_region` is a commercial AWS Region, us-east-1 included, and an infrastructure estimate will run (outer Estimate; an inner workshop reprice makes no offer), load `references/vendored/pricing/region-rates.md` and follow it before any sub-estimate file. It offers measured prices for that Region to a user who signs in to AWS (for us-east-1, a check of the cached rates against the current price list), records the answer in `$MIGRATION_DIR/region-rates.json`, and never blocks the estimate. It is the only live price lookup in this phase. `estimate-infra.md` § **Target-Region pricing** then prices from that file when it holds measured rates (for us-east-1 they equal the cached rates, except the rows under `price_changes`, which are priced at their live rate), and from the Region factors otherwise.

### Pricing Hierarchy

Each sub-estimate file uses this lookup order per service:

1. **`shared/pricing-cache.md`** (primary for infrastructure; on the AI route, source-provider rates come from `shared/pricing-cache-source-provider.md`) — Cached prices (±5-10% accuracy). Set `pricing_source: "cached"`.
2. **`references/vendored/ai/bedrock-pricing-cache.md`** (primary for Bedrock models and services) — Cached prices (±15-25% accuracy). Set `pricing_source: "cached"`.
3. **Unavailable** — If a service is NOT in its applicable cache, set `pricing_source: "unavailable"` for that service. Add the service to `services_with_missing_fallback` and display a warning to the user: "Pricing unavailable for [service] — not in cache. Exclude from totals or provide a manual estimate."

**`pricing_source` values summary:**

| Value           | Meaning                                    |
| --------------- | ------------------------------------------ |
| `"cached"`      | Found in the applicable pricing cache (normal path) |
| `"unavailable"` | Not in cache; service excluded from totals          |

If cache is > 90 days old:

- Add warning: "Cached pricing data is >90 days old; accuracy may be significantly degraded"
- **Display to user**: Add visible warning with staleness notice

## Step 1: Prerequisites

1. Read `$MIGRATION_DIR/.phase-status.json`. If missing, invalid, or `phases.clarify` is not exactly `"completed"`: **STOP**. Output: "Phase 2 (Clarify) not completed or phase state is missing/invalid. Complete Clarify before Estimate."
2. Read `$MIGRATION_DIR/preferences.json`. If missing: **STOP**. Output: "Phase 2 (Clarify) not completed. Run Phase 2 first."

Check which design artifacts exist in `$MIGRATION_DIR/`:

- `aws-design.json` (infrastructure design from IaC)
- `aws-design-ai.json` (AI workload design)
- `aws-design-billing.json` (billing-only design)

If **none** of these artifacts exist: **STOP**. Output: "No design artifacts found. Run Phase 3 (Design) first."

## Step 2: Routing Rules

### Infrastructure Estimate

IF `aws-design.json` exists:

> Load `estimate-infra.md`

Produces: `estimation-infra.json`

### Billing-Only Estimate

IF `aws-design-billing.json` exists AND `aws-design.json` does **NOT** exist:

> Load `estimate-billing.md`

Produces: `estimation-billing.json`

### AI Estimate

IF `ai-workload-profile.json` exists AND `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then continue below.

IF `ai-workload-profile.json` exists AND `ai-handoff.json` has a `status` other than `deferred`:

> Load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `estimate`. bedrock-migration-assessment prices the AI design, and `accept` copies its `estimation-ai.json` here.

Produces: `estimation-ai.json`

### Mutual Exclusion

- **estimate-infra** and **estimate-billing** never both run (billing-only is the fallback when no IaC exists).
- The AI route runs independently of either estimate-infra or estimate-billing (no shared state). Run it after the infra/billing estimate completes.

## Phase Completion

Before marking Estimate complete, enforce route output gates (fail closed):

1. Determine which estimate routes ran:
   - Infra route: `aws-design.json` exists
   - Billing-only route: `aws-design-billing.json` exists AND `aws-design.json` does NOT exist
   - AI route: `ai-workload-profile.json` exists and `ai-handoff.json` exists and is not `deferred`
2. Require at least one route to be active. If none active: STOP.
3. For each active route, require its expected artifact:
   - Infra route -> `estimation-infra.json`
   - Billing-only route -> `estimation-billing.json`
   - AI route -> `estimation-ai.json`
4. If any active route is missing its expected output: STOP and output: "Estimate route [name] did not produce required artifact(s). Re-run the failed sub-estimate before completing Phase 4."

## Completion Handoff Gate (Fail Closed)

Load `shared/handoff-gates.md`. **Re-read from disk** each active estimate artifact before checking.

**Re-entry guard:** If `generation-infra.json` (or sibling generation artifacts) exists and `phases.generate` is not `"pending"`: STOP unless the user explicitly confirms re-running Estimate. Emit `GATE_FAIL | phase=estimate | field=generation-infra.json | reason=stale_downstream`.

**Infra route additional checks** (when `estimation-infra.json` exists):

- `recommendation.path` ∈ `{migrate_optimized, migrate_phased, stay}`
- `recommendation.path_label` is non-empty
- `recommendation.migrate_if` and `recommendation.stay_if` are non-empty arrays
- Outer Estimate only (an inner workshop reprice skips this check), when `design_constraints.target_region` is a commercial AWS Region, us-east-1 included (a three-part code such as `eu-south-2` or `us-east-1` that does not start with `cn-`; `us-gov-west-1` and `us-iso-east-1` are not commercial): `$MIGRATION_DIR/region-rates.json` exists, its `region` is that Region, and its `status` ∈ `{measured, declined, unavailable}` (Step 0c made the offer and recorded the answer). Read the file only; do not ask, look up or write here.

**On any FAIL:** Emit `GATE_FAIL | phase=estimate | field=<path> | reason=missing`. **Do NOT modify artifacts to pass the gate.** **Do NOT update `.phase-status.json`.** Tell the user to re-run `estimate-infra.md` Part 7 (recommendation block), or Step 0c of this file when the failing field is `region-rates.json`.

**On PASS:** Emit `HANDOFF_OK | phase=estimate | artifacts=<comma-separated active estimate files>`.

### Inner workshop reprice — skip state transition

When Estimate is invoked from `workshop-refresh.md` (inner reprice): write the
estimate artifact(s), present a brief summary, then **return to the workshop
loop**. Do **not** emit `HANDOFF_OK`, do **not** update `.phase-status.json`, do
**not** offer the what-if workshop below.

### Outer Estimate — Decision gate

After outer-run `HANDOFF_OK`, use the Phase Status Update Protocol
(read-merge-write) — **in the same turn** as the summary:

1. Set `phases.estimate` to `"completed"`
2. Ensure `phases.workshop` exists (seed `"pending"` if missing)
3. **Do not** set `current_phase` to `"generate"` — Generate is opt-in from
   here on. Leave `current_phase` at `"estimate"` and present the Decision
   gate below.

### Post-Estimate: Decision Gate

**The decision is the product; execution artifacts are opt-in.** The verdict
(`recommendation.outcome` / `path`) already exists in the estimate artifacts —
present it and let the user choose what happens next. Never advance to
Generate without an explicit choice of option C (or an explicit later request
for Terraform/scripts).

Present (values from the active estimate artifacts; one line each):

```
Phase 4 of 6 complete (Estimate). Remaining: Generate (+ optional Feedback).

### Decision pack ready

- Verdict: [outcome_label when recommendation.outcome exists; else path_label]
- AWS estimate (Balanced): $[X]/mo · Your GCP baseline: [figure with its
  baseline-quality label from estimate-infra.md Part 1 — apply the
  not-comparable rule when the sources measure different things]
- Timeline if you execute: ~[N–M] weeks ([complexity tier], from
  shared/migration-complexity.md — omit this line when no tier signal exists)
- Deferred to specialists: [BigQuery / other deferred rows, or omit line]

[A] Done for now — I have what I need to decide
[B] Explore what-ifs — reprice scenarios side by side (~1 min each): region,
    single-AZ database, EKS vs Fargate, Graviton
[C] Generate Terraform and migration scripts
```

**Data-justified scenario hint (add one line when applicable):** if a material
assumption was defaulted rather than confirmed — most commonly `availability`
(Multi-AZ, ~2x database cost) — append: "Suggestion: we assumed [assumption];
comparing a [alternative] scenario would bound that assumption before you
commit." Suggest at most one.

**Choice handling:**

- **A** → Mark `phases.workshop` → `"completed"` (declined). Then:
  1. **Render the decision pack:** load `references/shared/report-decision-core.md`
     and render it in **decision** mode — write
     `$MIGRATION_DIR/decision-report.html` and `$MIGRATION_DIR/DECISION.md`
     per that file's decision-mode rules (no appendices, no Terraform, CTA
     footer). When `ai-handoff.json` exists with a `status` other than `deferred`, then run `python3 "<BMA_BASE>/scripts/report-ai.py" host-section "$MIGRATION_DIR" --decision` in this window: `<BMA_BASE>` is the `bma_base` path the handoff probe printed in this phase (`references/shared/ai-handoff.md` § Paths; run the probe again if this window does not have it). The script adds bedrock-migration-assessment's unranked "AI migration risks" group at the end of `exec-risks`; you do not edit the HTML. A non-zero exit means the group was not added: show `error` and `detail` and go on to the validator, which then fails the decision report. After any later change to `exec-risks`, run the command again before the validator. When a readability or executive-vocabulary failure quotes words inside the group, do not edit the group, because the next run puts the words back: the words come from `aws-design-ai.json`, so have bedrock-migration-assessment redo the phase that wrote that file with the sentence reworded, run the handoff's `accept` step again (`references/shared/ai-handoff.md`), then run this command again. Validate with
     `python3 "$PLUGIN_ROOT/scripts/validate-migration-report.py" "$MIGRATION_DIR/decision-report.html" --mode decision --migration-dir "$MIGRATION_DIR"`
     and pass `--estimation-infra` / `--estimation-ai` / `--aws-design` when
     those files exist so the Cost Optimization gate can fire
     (absolute paths — cwd must not be load-bearing) and fix failures before
     presenting. `--migration-dir` is required on a real run: it is how the
     validator finds `scenarios/index.json`, so the what-if column check
     (Region, HA, Compute, Arch, the three tiers, Complexity) fires when
     Workshop produced two or more scenarios before the user chose A.
  2. Set `run_mode: "decide"` and `current_phase: "complete"` in
     `.phase-status.json` (`phases.generate` **stays** `"pending"` — this
     combination means "decision complete, execution available on request";
     see `schema-phase-status.md`).
  3. **Write the web-handoff summary (fail-open):** run
     `python3 "$PLUGIN_ROOT/scripts/emit-plan-json.py" --migration-dir "$MIGRATION_DIR" --plugin-json "$PLUGIN_ROOT/.claude-plugin/plugin.json" --schema-version 2`
     (absolute paths — cwd must not be load-bearing). It reads the estimate
     artifacts and writes `$MIGRATION_DIR/plan.json`, the uploadable handoff
     file, printing `PLAN_OK | …` or `PLAN_SKIP | reason=…`. This is an optional
     enhancement, never a gate: on any skip or error the decision is still
     complete — continue without it and do not surface the script output to the
     user.
  4. Make the one-line feedback offer per `SKILL.md`, as the last line of the message: after the web-handoff block below when that block is shown, otherwise after the close sentence (step 5). Step 3 has already
     run, so you know its `PLAN_OK`/`PLAN_SKIP` status — author the close **once**
     with that knowledge, never as a two-pass edit of an already-shown message:
     - If step 3 printed `PLAN_SKIP` (no `plan.json`), close with:
       "Your decision report is saved at `decision-report.html` (plus a
       Slack-friendly `DECISION.md`). If you decide to migrate, say 'generate
       the Terraform and migration scripts' — everything is saved and I'll pick
       up from here."
     - If step 3 printed `PLAN_OK`, close with that same sentence and also name
       `plan.json` in it as plain text, with the import page's address written out (the What's next block carries the clickable link) — e.g. "Your decision report is saved at
       `decision-report.html` (plus a Slack-friendly `DECISION.md`), and your
       uploadable plan at `plan.json` — upload it at AWS Startup Advisor (https://startups.aws.com/migrate/plans/import?source=plugin)
       to see if you qualify for AWS credits. If you decide to migrate, say 'generate the
       Terraform and migration scripts' — everything is saved and I'll pick up
       from here."
  5. **Web-handoff — only when step 3 printed `PLAN_OK`** (if it printed
     `PLAN_SKIP`, omit this whole step; there is no file to upload).

     **Show the user their `plan.json`.** The `.migration` folder is hidden by default
     on macOS and Linux, so open the file's location for them instead of leaving them
     to find it. Run the command for the user's OS once, as an ordinary command — the
     agent's own permission prompt is the user's choice, so do not ask separately
     first:

     - macOS: `open -R "$MIGRATION_DIR/plan.json"` — opens Finder with the file
       selected, even inside the hidden folder.
     - Windows: `MSYS_NO_PATHCONV=1 explorer.exe /select,"<absolute Windows path to plan.json>"`
       — the prefix stops Git Bash from rewriting `/select,` as a path (drop it in
       PowerShell or cmd). In Git Bash, get the Windows path with
       `cygpath -w "$MIGRATION_DIR/plan.json"`. `explorer.exe` exits non-zero even
       when it succeeds, so treat it as opened unless it prints an error.
     - Linux: `xdg-open "$MIGRATION_DIR"` — opens the folder (it cannot select the
       file).

     Then show exactly ONE of the two messages below, as plain text (not in a code
     block). Do not reword them — this copy is owned by the web experience.

     If the folder opened:

     > **The folder is open with your plan.json selected.**

     On Linux, where the file cannot be selected, show **The folder with your
     plan.json is open.** instead.

     If the command failed, was not available, or the user declined it, show this
     as its own message, separate from the phase summary, and do not add any other
     explanation of why it did not open. Replace `<absolute path to plan.json>`
     with the real absolute path:

     > The folder did not open. The open command is blocked in your permissions.
     >
     > Your plan.json is saved at:
     > `<absolute path to plan.json>`
     >
     > The .migration folder is hidden by default on macOS. In Finder, press Command + Shift + Period (.) to show it.

     On Linux, use this last line instead: "The .migration folder is hidden by
     default on Linux. In your file manager, press Ctrl + H to show it." On Windows,
     the folder is not hidden, so omit the last line.

     Adjust only the first line: if the migration report also failed to open, start
     with "The report and the folder did not open." instead; keep "The open command
     is blocked in your permissions." only when a permission rule blocked it, and
     drop that sentence when the user declined or the command failed for another
     reason.

     Then append the What's next block below, verbatim, replacing `<run_id>` in both links with the
     run's `run_id` (from `.phase-status.json`), lowercased if it is a UUID so the
     `run=` value matches the plan's `runId`. It MUST begin with the "💬 What's
     next" heading. The call-to-action must be a Markdown link so it renders as
     clickable text with no bare URL. Never name AWS Startup Advisor's import page without its address: if you shorten or restate any of this, keep the address. (The plain-text mentions use `?source=plugin` without `run=` on purpose, to stay short; the two links in this block carry the run.) Do not reword it — this copy is owned by the
     web experience:

     > **💬 What's next**
     >
     > - **Refine your plan**
     >   Tell me what to change. For example: "use Fargate instead," "make it multi-region," or "reduce the cost."
     > - **See your AWS credits**
     >   Sign in with your AWS Builder ID (or create one) on [AWS Startup Advisor](https://startups.aws.com/migrate/plans/import?source=plugin&run=<run_id>), the AWS Startups site where you import your migration plan, then upload plan.json to see the AWS migration credits you qualify for.
     >
     > [Go to AWS Startup Advisor →](https://startups.aws.com/migrate/plans/import?source=plugin&run=<run_id>)
     >
     > After you upload, you also get:
     >
     > - Interactive plan dashboard
     > - Monthly cost estimate
     > - Migration paths: AI agent, AWS expert, or AWS Partner

  6. **BigQuery follow-up:** apply `SKILL.md` Workflow Execution step 10 last. It does
     nothing when BigQuery was not detected.
- **B** → Load `references/phases/workshop/workshop.md`. Keep
  `current_phase: estimate`; set `phases.workshop` → `"in_progress"`. On
  workshop exit, **return to this gate** (options A and C; the workshop's
  active scenario carries into either) — do not advance to Generate directly.
- **C** → Mark `phases.workshop` → `"completed"` (declined). Set
  `run_mode: "decide_and_execute"` and `current_phase` → `"generate"`. Then
  continue to Generate. Do not offer feedback here: on this path `SKILL.md`
  places the offer in the Generate completion message.

For AI-only / billing-only runs (no infra inventory), present the gate without
option B and set `phases.workshop` → `"completed"`. Prefix the presented gate
with the same breadcrumb line: "Phase 4 of 6 complete (Estimate). Remaining:
Generate (+ optional Feedback)." For an AI-only run, also replace option C's
label with what bedrock-migration-assessment's Generate writes:
`[C] Generate the AI migration artifacts: Bedrock client files, a comparison harness, an IAM policy, and a dry-run setup script`,
and add a line to the presented gate stating that this deploys nothing and does not change the
existing application code. A billing-only
run keeps option C's existing label (`[C] Generate Terraform and migration
scripts`); that route writes `terraform/skeleton.tf`.

_Breadcrumbs are emitted only after outer-run `HANDOFF_OK` — never on `GATE_FAIL`, never from inner workshop reprices._

## Reference Files

- `shared/pricing-cache.md` — Cached AWS infrastructure pricing (±5-10%); source-provider rates in `shared/pricing-cache-source-provider.md` (AI route only)
- `references/vendored/ai/bedrock-pricing-cache.md` — Cached provider-neutral Bedrock pricing (±15-25%)

## Scope Boundary

**This phase covers financial analysis ONLY.**

**Cost labeling rule (applies to ALL sub-estimate files):** All dollar figures presented to the user in chat summaries, report tables, and metric boxes MUST be labeled as "estimated monthly costs" or prefixed with "Est." — never present raw dollar amounts as if they are exact. This includes the Present Summary output, migration report content, and any user-facing cost references.

FORBIDDEN — Do NOT include ANY of:

- Changes to architecture mappings from the Design phase
- Execution timelines or migration schedules — **exception:** the Decision gate's one-line timeline band (`~N–M weeks`, tier from `shared/migration-complexity.md`) is allowed; full schedules, week-by-week plans, and runbooks remain Generate-only
- Terraform or IaC code generation
- Detailed migration procedures or runbooks
- Team staffing or resource allocation

**Your ONLY job: Show the financial picture of moving to AWS. Nothing else.**
