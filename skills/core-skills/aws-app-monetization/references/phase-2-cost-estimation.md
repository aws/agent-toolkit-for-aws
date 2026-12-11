# Phase 2: Cost Estimation (optional — solidify the recommendation)

## Contents

- [0. Current Actual Spend (existing apps)](#0-current-actual-spend-existing-apps)
- [1. Get Pricing Data](#1-get-pricing-data)
- [2. Baseline Infrastructure Cost](#2-baseline-infrastructure-cost)
- [2b. Third-Party (non-AWS) Costs](#2b-third-party-non-aws-costs)
- [3. Compute Per-Action Costs](#3-compute-per-action-costs)
- [3b. Usage Volume Assumption](#3b-usage-volume-assumption)
- [4. Present Results](#4-present-results)
- [5. Handle Missing Prices](#5-handle-missing-prices)
- [6. Confidence Assessment](#6-confidence-assessment)
- [7. Output Model (what Phase 3 expects from you)](#7-output-model-what-phase-3-expects-from-you)

**This phase is opt-in.** Usually the recommendation (based on app value + comparable market pricing) is already on the table and was already presented as the review; run this only when the developer accepts the offer to *solidify* it with real AWS costs (or on an edit where cost may have changed). The developer can also say yes up front (Phase 3 §1.0, question 5): then this phase runs before the first recommendation, and its costs go into that first call. If they decline, Phase 4 collects third-party costs during review before approval and Configure. When this phase runs, collect those inputs here (§2b), use them in the estimate, and carry them into Phase 4 for confirmation.

When it does run, you have the **billable actions + per-user identity** from the analysis, but **not** an AWS resource inventory — that was deferred. **Build it now, here:** run Phase 1's §2 (IaC Discovery) + §4 (Resource Cost Categories) to enumerate the services, then price them. Compute what it costs to run the app, re-derive margins, and hand the numbers back to the recommendation — then **re-present the cost-calibrated recommendation for approval** (this is the only case a second approval pass happens). When the developer said yes up front, there is no earlier recommendation: hand the costs to Phase 3 for its first call and present that result as the review.

> **No status board.** If rates fell back to estimates, say "estimated" in your prose. Do not print a status board.

Margin = revenue − **cost**, so the cost number is half the monetization decision. Every cost line is classified on two axes, and the arithmetic depends on getting both right:

| | **Fixed** (billed monthly, regardless of users) | **Variable** (billed per unit of a billable action) |
|---|---|---|
| **AWS** | always-on resources (§2): RDS/ElastiCache hours, NAT, ALB, hosting baseline, storage | per-request dimensions (§3): Bedrock tokens, Lambda requests + duration, DynamoDB RRU/WRU |
| **Third-party** | flat vendor fees (§2b): a vendor plan, seat licence, hosting plan | per-unit vendor rates (§2b): per call, per token, per message, attached to the action that incurs them |

- `fixedMonthlyCost` = AWS fixed + third-party fixed. It is spread over **paying** users, so the share per user depends on scale (§4).
- `unit_cost[action]` = AWS per-unit cost + third-party per-unit cost for that action. This is the marginal cost: it sets what a tier's included quota costs you, and the Recommendation API uses it with the target margin to set the overage rate for any quota that charges past it. Never work that rate out yourself.

A variable vendor cost recorded as fixed is the most common error here: it overstates cost per user at small scale, understates it as the app grows, and leaves the vendor out of the overage rate entirely. When the app is live, get the attributed AWS actuals first (§0) and use the bottom-up estimate to fill gaps and as a cross-check.

---

## 0. Current Actual Spend (existing apps)

If the app is **already deployed *and* has monetization cost-tracking enabled**, its real per-app AWS cost is available from `getAppInfraCostSummary()`'s **attributed** bucket — use it. That attributed number is scoped to *this* app (per-user attribution), not an account-wide total. It is the AWS component of the margin calculation; add declared third-party costs separately. Actual AWS spend is ground truth for that component; a bottom-up AWS estimate is only a proxy for it.

Don't ask whether the app is deployed — **infer it** from what you already have (stack outputs, a real deployed endpoint in config, `costTracking` already enabled). Two cases:

- **Deployed + already monetized with `costTracking` enabled (the edit path):** read the attributed infra cost — `getAppInfraCostSummary({ startedAt?, endedAt?, costType? })`, whose `total` is the app's cost over the `[startedAt, endedAt)` window (at most 720 hours, defaulting to the last 720 hours; see `references/sdk-reference.md`) — and use it as the actuals denominator. Record "costs from attributed cost-summary actuals" as the assumption for Phase 4. **Only reachable when the Front Door code check found existing monetization + an `appId` — never attempted for an app the code check flagged as not-yet-monetized (there's no `appId` or `costTracking` to call against).**
- **Everything else (pre-launch, no creds, or deployed without cost-tracking):** skip to §1 and build the cost bottom-up. Mark confidence accordingly. This is the common case when first adding monetization — an app that isn't monetized yet has no per-app attribution, so there are no per-app actuals to read. Record "pre-launch / no per-app actuals — estimate" as the assumption.

> **Why not Cost Explorer?** CE is account+region+service level — it *cannot* isolate one app. On any shared or multi-app account (including a developer's personal account with unrelated resources) CE returns the whole account's spend, which overstates this app's cost and produces a misleadingly pessimistic margin. The skill therefore does **not** pull CE; the per-app attributed bucket from `getAppInfraCostSummary()` is the only actuals source, and the bottom-up estimate (which is per-app by construction) covers everything else.

Discipline:

- Use the attributed cost **exactly as returned** — do NOT prorate, divide by users again (it's already per-user attributed), or adjust.
- It lags ~24–48h and reflects recent spend, not per-action cost.

**Reconcile AWS costs only:** compare `actualMonthlySpend` with the independent bottom-up AWS estimate from §1–§3 at observed volume, before substituting actuals into the pricing baseline. Exclude vendors on both axes: the AWS fixed subtotal is `fixedMonthlyCost − thirdPartyMonthlyCost`, and the AWS variable subtotal uses each action's AWS components only (not its `third-party:` components). Never compare AWS actuals with a combined AWS-plus-vendor total. If the AWS figures diverge by more than ~2×, fix the estimate's assumptions (token counts, volumes, missed services) before recommending pricing. Agreement raises AWS-cost confidence to HIGH; changing a vendor amount must not change this reconciliation.

---

## 1. Get Pricing Data

Cost = **formula** (how billing is computed: dimensions, tiering, rounding, free tiers) × **rate** (the dollar amount per unit).

### 1.0. Rates — the AWS Price List API (PRIMARY)

**Pull AWS credentials first.** The rate lookups are `aws pricing get-products` calls against the AWS Price List API, so the cost check is where the skill first needs credentials (the recommendation before it needed none). Resolve them before the lookups: check `aws sts get-caller-identity`; if it doesn't resolve or there are multiple profiles, ask which to use (or let them paste keys), then activate + verify in one command so it's a single prompt: `unset AWS_PROFILE && eval "$(aws configure export-credentials --profile <chosen> --format env)" && aws sts get-caller-identity`. If the developer has no creds and won't provide them, drop to the no-creds estimate path below and mark confidence LOW.

Get each per-unit **rate** from the AWS Price List API. Phase 1 did **not** build a resource inventory (it's deferred here), so **build the service list now** by reading the backend — run Phase 1's §2 (IaC Discovery) + §4 (Resource Cost Categories) to enumerate the AWS services this app uses (its `@aws-sdk/` imports), then look them all up in **one parallel batch** — see the batching rules below.

**Pick your source based on what's available.** The rates come from the AWS Price List API whenever the developer has credentials; the AWS MCP Server only changes how the call is made:

- **Credentials + AWS MCP Server connected** → run the lookups through it: `call_aws → aws pricing get-products` for rates, `aws___search_documentation` for formulas. Recommended, because it adds sandboxed execution and audit logging.
- **Credentials, no AWS MCP Server** → run the same `aws pricing get-products` lookups with the AWS CLI in a shell (the batch below). The rates are the same Price List API rates, so the result is just as accurate; do not fall back to estimates. Formulas come from the service's public AWS pricing page (§1a).
- **No credentials** (the developer has none and won't provide them) → estimate rates from the best source available (the AWS pricing pages, the app's own docs/config, your knowledge of current AWS pricing). **Tell the developer the figures are approximate and that AWS credentials would give Price List API rates**, and mark confidence LOW.

The method is the same in every case (formula × rate); only where you read the numbers changes. Never invent or hardcode a rate or formula from memory as if authoritative — if no source has it, mark the action "cost unavailable" and ask the developer. Never let a `None`/zero rate reach the math (a silently-zero rate reads as "this costs nothing" and inflates the apparent margin — the most dangerous error for a pricing decision).

**Issue every lookup in ONE parallel batch — never as a sequential chain.** The `get-products` rate lookups (one per service, §1b) and the formula lookups (§1a) are all independent of each other. Fire them together and collect the results; only the final arithmetic (§3) waits on all of them. **Target 1–2 tool calls for the whole cost phase, not one per rate.**

**Fire the batch as soon as you've enumerated the service list at the start of this cost check — then parallelize.** The cost check is optional and runs only after the recommendation and the developer's opt-in, so the lookups do **not** happen during Analyze. Once the developer accepts and you've read the backend to enumerate the services (above), you have everything the rate lookups need — the per-action volumes, identity pattern, and buyer-value classification change the cost *arithmetic*, never *which rates you need*. So enumerate, then immediately launch the whole batch and run the arithmetic once it returns; don't serialize one rate lookup at a time.

With the AWS MCP Server, issue the `call_aws` invocations as concurrent tool calls in a single message. Without it, run the AWS CLI: background each call into a temp dir and `wait` — **one** shell call for the whole batch. The Price List API is served from a few regional endpoints only (listed under "AWS Price List" in the AWS General Reference), not from every region. Send every call to one of them, `--region us-east-1` below, whatever region the app runs in; the app's region goes in the `regionCode` filter. If that endpoint refuses the call, check the General Reference for the current endpoints rather than guessing another region:

```bash
D=$(mktemp -d /tmp/rates.XXXXXX)
aws pricing get-products --service-code AmazonBedrockFoundationModels \
  --filters "Type=TERM_MATCH,Field=servicename,Value=<live display name> (Amazon Bedrock Edition)" \
            "Type=TERM_MATCH,Field=regionCode,Value=<app region>" \
  --region us-east-1 --output json > "$D/bedrock.json" 2>&1 &   # --region: the Price List endpoint, never the app's region
aws pricing get-products --service-code AWSLambda      ... > "$D/lambda.json" 2>&1 &
aws pricing get-products --service-code AmazonDynamoDB ... > "$D/ddb.json"    2>&1 &
wait
```

Then parse every file and run the phase's arithmetic in the **same** call (§3's one-`python3` rule) — the batch and the math are one tool call, not two.

**Resolve filter vocabulary up front, never by trial and error.** A wrong `servicename`/`group`/`usagetype` returns **zero rows, not an error**, so guessing degenerates into a silent retry loop (guess → empty → re-guess → `get-attribute-values` → re-query) that can burn five round-trips on a single rate. Two ways to prevent it, either is fine:

1. **Vocabulary first** — one parallel batch of `get-attribute-values` for every service+attribute you'll filter on, *then* one parallel batch of `get-products`. Two batches, zero retries.
2. **Fetch broad, filter in code** (usually better) — query each service with only `regionCode` (plus `--max-results 100`), then select rows by predicate over the returned `PriceList`:

   ```python
   BR_OUT = pick('bedrock.json', lambda ut,*_: ut.endswith('_OutputTokenCount-Units'))
   DDB_W  = pick('ddb.json',     lambda ut,*_: ut.endswith('WriteRequestUnits'))
   ```

   Endswith-style predicates survive the region prefixes (`USE1-`, `USE1-MP:USE1_`) that exact-match filters trip over.

Either way: **assert on empty.** Collect unresolved rates into a `MISSING` list and fail loudly rather than letting a `None` reach the math — a silently-zero rate reads as "this costs nothing" and inflates the apparent margin, the most dangerous error for a pricing decision. Print each resolved rate beside the `usagetype` it came from so provenance is visible by eye (this is also how a geo-vs-`_Global` Bedrock mix-up gets caught).

### 1a. Formula — what drives the cost

For each service, get its billing formula from the service's **AWS pricing documentation** — via the AWS MCP Server's `aws___search_documentation` for `"AWS <service> pricing"` (e.g. `"Amazon Bedrock pricing input output tokens"`, `"DynamoDB on-demand pricing"`) then `aws___read_documentation` on the page, or from the best source available to you when the MCP server isn't connected. Either way the goal is the same: know what to multiply, where tiers break, what rounds up, and which free-tier thresholds apply.

**Do NOT invent billing formulas.** Read the formula from the service's pricing documentation and use it as written. This is what prevents the most common costing error: guessing tiering or rounding.

**Enumerate EVERY dimension — this is how you avoid under-counting.** A resource almost never bills on one line. Build a **checklist** of the service's billable dimensions from its pricing page: a service costs the sum of *all* its applicable dimensions, not just the headline one. Examples of lines that are easy to miss:

- Lambda → requests **+** duration (GB-seconds) **+** ephemeral storage **+** provisioned concurrency (if set)
- RDS → instance hours **+** allocated storage **+** provisioned IOPS **+** backup storage **+** Multi-AZ multiplier
- DynamoDB on-demand → write units **+** read units **+** stored-data GB **+** streams (if enabled)
- OpenSearch → instance hours **+** EBS storage **+** (UltraWarm / instant snapshots if set)

Missing a dimension silently under-reports cost and inflates the apparent margin — the most dangerous error for a pricing decision. When the docs list several sub-products (e.g. DynamoDB on-demand vs. provisioned), read the one that matches the app's actual configuration.

**Bedrock / foundation models:** bill **input and output tokens separately** (output is priced up to ~5× input, so a single combined token count is wrong), plus `cache_read` / `cache_write` if present. Prompt caching and batch inference lower effective cost, so a plain `tokens × rate` estimate is an upper bound. Get the rates from the Price List API (see §1c "Bedrock rate lookup"); Bedrock token rates are in the Price List API under two service codes.

### 1b. Rate — the dollar amount per unit

For each dimension in the formula, get the current rate. Try in order:

1. **`aws pricing get-products`** (whenever credentials are present) — structured live rates from the AWS Price List API. Most accurate: exact per-unit prices, not prose. Run it through the AWS MCP Server's `call_aws` when it is connected, otherwise with the AWS CLI in a shell; the command and the result are the same. Example:

   ```bash
   aws pricing get-products --service-code AmazonS3 \
     --filters "Type=TERM_MATCH,Field=regionCode,Value=<app region>" ... --region us-east-1
   ```

   The response has a `PriceList` array of JSON strings — parse each and read the on-demand `priceDimensions` for the per-unit `pricePerUnit.USD`.
2. **Estimated rate from another source** — only when there are no credentials, find the per-unit rate from the best source available to you (AWS pricing documentation, the app's own config, or your knowledge of current AWS pricing). This is the credential-free path; the rate is approximate — flag it.
3. If still unknown, flag it as **"cost unavailable"** and ask the developer for the cost per unit. Never present a hardcoded rate as authoritative.

The pricing docs (§1a) give the formula structure; the Price List API (or your best estimate) gives the per-unit number. Together: HIGH-confidence estimates when using the Price List API, approximate otherwise.

### 1c. Bedrock rate lookup (the two-service-code split)

Bedrock is usually the dominant cost driver. Its rates are in the Price List API — split across **two** service codes with different filter attributes (get this wrong and you read zero rows). Without credentials, estimate the same rates from the best source available (input/output tokens are always priced separately — flag as approximate). Via `aws pricing get-products` (through `call_aws` or the AWS CLI):

- **Anthropic Claude** → `--service-code AmazonBedrockFoundationModels`, filters `Type=TERM_MATCH,Field=servicename,Value=<Model> (Amazon Bedrock Edition)` and `Type=TERM_MATCH,Field=regionCode,Value=<region>` (e.g. `"Claude Sonnet 4.6 (Amazon Bedrock Edition)"`). These token rows are **per 1M tokens** — do NOT multiply.

  ```bash
  aws pricing get-products --service-code AmazonBedrockFoundationModels \
    --filters "Type=TERM_MATCH,Field=servicename,Value=Claude Sonnet 4.6 (Amazon Bedrock Edition)" \
              "Type=TERM_MATCH,Field=regionCode,Value=<app region>" --region us-east-1
  ```

- **Non-Anthropic** (Nova, Llama, Titan, …) → `--service-code AmazonBedrock`, filters `Type=TERM_MATCH,Field=model,Value=<Console Display Name>` and `regionCode` (e.g. `"Nova Lite"`). These rows are **per 1K tokens** — multiply by 1000 for per-1M.

Parse `PriceList` and read the `usagetype` rows for input / output / cache-read / cache-write. Cross-region inference (CRIS) has two tiers: **geo** (model ids prefixed `us.`/`eu.`/`apac.`) → rows WITHOUT `_Global`; **global** (`global.` prefix) → the `_Global` rows.

Rules (these prevent the most damaging pricing errors):

- **Never apply one model's rate to another.** Nova/Llama are far cheaper than Claude; defaulting to Claude rates massively over-reports.
- If the filter returns nothing, the `servicename`/`model` value is wrong — run `aws pricing get-attribute-values --service-code <code> --attribute-name <servicename|model>` (`servicename` for Claude, `model` for others), pick the console display name (never the model-id), then re-query.
- **If the API genuinely has no rate** (a just-launched / preview / non-GA model): do NOT guess and do NOT borrow another model's rate. Report the action's Bedrock cost as "unavailable — not yet in AWS pricing data," keep it out of the dollar total, and say so.

---

## 2. Baseline Infrastructure Cost

The **baseline** is the monthly cost to keep the app running with zero users — the fixed-cost baseline every subscription tier must cover.

- **If you have attributed actuals (§0):** the baseline is the always-on portion of that real spend (RDS/ElastiCache/OpenSearch hours, NAT Gateway, ALB, Fargate tasks, etc. — the lines that bill regardless of traffic). Read it from the cost-summary; don't re-estimate it.
- **If pre-launch / no creds:** estimate bottom-up from Phase 1's always-on resources, priced via the rate sources in §1b (`aws pricing get-products` first). Categories to check:
  - **Always-on data stores**: RDS, ElastiCache, OpenSearch, DynamoDB storage
  - **Compute baseline**: ECS Fargate tasks, EC2 instances, Amplify/Vercel hosting
  - **Networking**: ALB, NAT Gateway, API Gateway base
  - **Observability**: CloudWatch Logs ingestion, Route 53
  - Price each of these via `aws pricing get-products` for the service; if the API can't price a line, flag it "cost unavailable" rather than guessing.

**Add implicit sub-components the code/IaC won't name.** Some billed lines are created automatically by a resource and never appear as an SDK import or an explicit IaC entry — a stack-decomposition tool surfaces these, so here you must add them by hand:

- **EBS root + data volumes** for every EC2/ECS-on-EC2/RDS instance (GB-month, plus provisioned IOPS/throughput if set)
- **Public IPv4 address** for every public instance/NAT/ALB, billed per address-hour (price it via `aws pricing get-products --service-code AmazonVPC`)
- **Inter-AZ data transfer** for any Multi-AZ or cross-AZ chatty workload (RDS replicas, cross-AZ ECS↔RDS)
- **EBS snapshots / RDS automated backups** (GB-month) when retention is on
- **KMS** key + per-request charges if encryption is enabled

For a **pre-launch** app these are the lines most often missed; missing them is why naive estimates run low. State each one you added and why.

**Bound the effort on a line that cannot move the decision.** Enumerating every dimension (§1a) is about *completeness*, not about spending equal effort on each. Before chasing a rate, ask what the line can plausibly total: if the honest ceiling is under ~1% of monthly cost at the modeled volume, give it **one** lookup attempt — if that misses, assume a bounded value, record it as an assumption for Phase 4, and move on. Never let a rounding-error line cost multiple round-trips.

Common cases, and the assumption to record:

- **DynamoDB storage for a handful of small tables** (KV/session/metadata rows) — one lookup of the storage rate and the free-tier allowance (`aws pricing get-products --service-code AmazonDynamoDB`, and the DynamoDB pricing page for the free tier). If the tables are far below the allowance, assume **$0.00** and note "under the free tier; revisit as tables grow."
- **CloudWatch Logs on a low-traffic app** — one lookup of the ingestion and storage rates (`--service-code AmazonCloudWatch`), times a bounded log volume you state as an assumption, rather than modeling log volume per invocation.
- **Small always-on lines** (Route 53 hosted zone, a KMS key, an idle SQS queue) — one lookup of the line's flat monthly rate; if it misses, record the line as an assumption to confirm in Phase 4, not a figure from memory.

This is a **bounding** rule, not a licence to skip cost. It never applies to the dominant cost driver, to anything per-request that scales with users, or to a line you have no ceiling for — those get resolved properly, and "cost unavailable" (§5) remains the honest answer when a real driver can't be priced. The failure mode it prevents: spending five lookups to discover a line is $0.00 while the number that actually decides the pricing (Bedrock tokens) got one.

**A long-running server app has a hosting baseline even with no IaC and no deployment yet — do NOT report $0 fixed cost for it.** This is the single most misleading gap: an Express/Node (or any always-on process) app that Phase 1 found with no IaC has *nothing discovered* to price, so a naive baseline computes to $0 — but the developer is monetizing, which means they **will deploy**, and a long-running server needs always-on compute to serve requests. Surface the deployment hosting baseline as an explicit fixed cost, flagged as a **deployment-model assumption** for Phase 4:

- **Always-on server** (the smallest EC2 instance or ECS Fargate task that can run the app), billed every hour regardless of traffic — this is the realistic default for an Express/Node app. Price it with `aws pricing get-products` (`--service-code AmazonEC2` or `AmazonECS`) for the size you assume, times the hours in a month, and name the size you assumed.
- **Serverless (Lambda + API Gateway):** billed per request and per compute time, so no fixed compute charge at zero traffic — only if the app is (or will be re-architected to be) request-driven, which a plain Express server is not without changes.
- **Running locally / not deployed:** no hosting cost — but say this is only true until they deploy.

Pick the always-on figure as the default fixed-cost baseline for a server app (note the serverless alternative), record the deployment model as an assumption, and let Phase 4 correct it. Reporting "$0 fixed, no infrastructure cost" for an app that must run on a server is the error this prevents — the cost is deferred to deployment, not absent.

**This cost estimate prices AWS services, so the hosting-baseline options above are AWS (EC2, Fargate, Lambda, Amplify) — the natural default when you're already costing AWS.** But be accurate about coupling: monetization itself (plans, checkout, metering, entitlement) authenticates with AWS **credentials**, not AWS **hosting**, so the developer *can* host off-AWS and still monetize. If the app runs (or will run) on another cloud, the AWS cost math here doesn't apply to their infra — ask them for their own infra cost, or mark the fixed-cost baseline "developer-provided / unavailable," and still carry the per-action + pricing logic forward on whatever cost basis they give. Don't tell a developer they must host on AWS to use AWS App Monetization, and don't abandon the monetization task if they raise another cloud.

---

## 2b. Third-Party (non-AWS) Costs

**Ask the non-AWS cost question by category, even when the cost check is skipped:** *"Any costs outside AWS? AI/API providers · hosting, database or infra outside AWS · payment or other per-unit fees · overhead you want counted (flat per month) · none."* Pre-fill the vendors Phase 1 detected. These flow into the pricing engine as `fixed_monthly_cost` (flat amounts), each action's `unit_cost` (per-unit rates), `cost_complete: false` while any amount is unknown, and the `non_aws_costs_note` shown on the assumptions line (Phase 3 Section 1.1). Unknown is never zero.

**Collect third-party costs here when the optional cost check runs.** Every vendor cost is either **fixed** (a flat monthly amount) or **variable** (a per-unit rate incurred by one of the billable actions). Ask for both before finalizing the estimate. Use the developer's inputs; AWS pricing data and public vendor prices do not establish what they pay. If Phase 2 is skipped, Phase 4 uses the collection rules below during review. These steps collect inputs only; Phase 5 §6b saves them after approval.

- **Start with candidate vendors and existing inputs.** Use Phase 1's `thirdPartyVendors` and any answers already supplied. When an appId and working credentials are already available, seed from `ListThirdPartyCosts` (`aws appmonetization list-third-party-costs --region us-east-2 --app-id {appId} --output json`, every page: Phase 5 §6b shows the loop). Use the appId from the app's config or the developer, never `ListApps`. Check each read's exit status; discard partial results on failure and disclose that stored costs could not be verified. Skip this read when appId/credentials are unavailable; that case does not prevent collecting developer inputs. Phase 5 still reads current stored costs before writing. A stored row carries only an `amount` with `frequency: MONTHLY` (the only frequency today); treat it as fixed unless the developer says it is per-unit.
- **Combine candidates with stored rows carefully.** Match trimmed, case-insensitive labels (`"Anthropic API"` and `"anthropic api "`). Retain stored `costId`s. Different spellings such as `"Anthropic"` and `"Anthropic API"` require developer confirmation before treating them as the same cost; multiple stored matches also require disambiguation. Keep the developer's chosen labels.
- **Ask once for the list, and for each vendor whether it is fixed or per-unit.** For example: "I found {vendors}. For each, give me either a flat monthly amount or a per-unit rate and the action it applies to. You can reply `Anthropic API = 0.012 per generate_report`, `Stripe = 450` (flat), `Convex = 25`; use `0` for a vendor that is free, `skip` to leave a vendor out of this estimate, or `none` if you have no third-party costs." A vendor that bills per API call, per token, per message, per minute, or per document is **variable** and belongs on an action, even if the developer first quotes you a monthly bill. If they quote a monthly bill for a variable vendor, ask for last month's volume on that action and derive the per-unit rate (`monthly / units`, `python3`, decimal arithmetic); if they cannot attribute it, keep it fixed, flag it in `warnings[]` as "held flat; cost per user is overstated at small scale and understated as usage grows", and leave it out of the overage rate. Ask about other costs even when the scan found no vendors. Reuse previous answers on repeat passes and ask only about missing or changed inputs. Record explicit zero as `"0.00"`; keep unanswered amounts unknown. `skip` excludes a vendor from this estimate without deleting stored costs; an explicit request to remove a stored vendor is carried to Phase 5 for deletion after approval.
- **For a non-USD answer, convert it to USD and say so** (SKILL.md → Pricing guardrails). In the same message, show the original amount, the rate, its source and date, and the USD figure ("€40/month ≈ $46.50/month at 1.1625 (ECB, 2026-11-10); tell me if your bill differs"), then use the USD figure. Keep the original amount and rate in `non_aws_costs_note` ("Mistral = €40/mo at 1.1625 = $46.50") and in the entry's `description`, and set `priceSource: "estimated"` on a per-unit component. `non_aws_costs_confirmed` stays true: the developer did answer. If the developer corrects the USD figure, use theirs.
- **Per-token rates need the action's token quantity.** Attach them to the action's component list with the same input/output token quantities used for the AWS components (§3): `unitPrice × quantityPerRequest`, both directions when the vendor bills them separately.
- **Use fixed amounts once in the estimate.** Sum included fixed entries into `thirdPartyMonthlyCost`, add them to `fixedMonthlyCost` and the matching `fixedCostBreakdown` lines (`"third-party: <label>"`), and keep `thirdPartyCostBreakdown` as the reporting subset. When distinct included costs share a label, sum them under that label in **both** reporting maps; keep their separate entries and `costId`s in `thirdPartyCostInputs` for updates. Sum money in integer cents or `Decimal`; `sum(fixedCostBreakdown)` must agree with `fixedMonthlyCost` to 1¢.
- **Use per-unit rates in the per-action cost.** Add each variable vendor as a component of its action (`service: "third-party: <label>"`, `priceSource: "developer-provided"`), so it is inside `totalPerUnit`, the included-quota cost, the overage rate, and `costByService`. Its monthly total at the assumed volume (§3b) is `unitPrice × units/user/month × users` and appears in the variable block of §4, never in `fixedMonthlyCost`. For persistence, set the entry's `monthlyAmount` to that total at the **expected** paying-user count (§4) and say so in the entry's `description`; the API stores a flat monthly `amount` only.
- **Carry the answers into review.** Populate `thirdPartyCostInputs` (the shared shape in Phase 4's Output Model) with `costType`, amounts or rates, and include/unknown/skip/remove decisions. Set `collected` only after the developer responds to the collection prompt, including an explicit "none"; a scan or stored-cost read alone is not collection. Pass it through Phase 3 unchanged. Phase 4 displays these inputs for confirmation or edits without asking for the entire list again. Show the AWS/third-party split and list excluded or unknown vendors in `warnings[]` and beside the margins; unknown is not a free vendor.

---

## 3. Compute Per-Action Costs

For each billable action, compute cost per invocation by summing across every AWS service it calls **and every per-unit vendor attached to it (§2b)**:

```
actionCost = Σ_aws (unitPrice × estimatedUnitsPerInvocation) + Σ_vendor (unitPrice × estimatedUnitsPerInvocation)
```

This is `unit_cost[action]` for Phase 3: the included-quota cost, the overage rate, and the per-user variable cost all derive from it. An action whose dominant cost is a vendor (an OpenAI call behind a Lambda) is still a variable-cost action; its AWS components may be a rounding error.

**MUST use `python3 -c` for all arithmetic.** Do NOT compute costs mentally. Example:

```bash
python3 -c "
input_cost = 0.00000025 * 200   # Haiku input: 200 tokens
output_cost = 0.00000125 * 600  # Haiku output: 600 tokens
lambda_cost = 0.0000002 + (0.0000000083 * 500)  # 1 req + 500ms at 512MB
vendor_cost = 0.004             # third-party: Deepgram, developer-provided per request
total = input_cost + output_cost + lambda_cost + vendor_cost
print(f'generate_report: \${total:.6f}/request')
print(f'  bedrock_input:  \${input_cost:.6f}')
print(f'  bedrock_output: \${output_cost:.6f}')
print(f'  lambda:         \${lambda_cost:.6f}')
print(f'  third-party: Deepgram: \${vendor_cost:.6f}')
"
```

For units-per-invocation defaults, first read the app's own code (a route that sets `max_tokens`, a fixed prompt, a known page count gives you the real number — always prefer that). When the code doesn't reveal the quantity, fall back to these **Estimation Heuristics** — *quantity* defaults (units per invocation), NOT rates; rates always come live from §1b:

   | Service + Context | Estimated units per invocation |
   |---|---|
   | Bedrock LLM — generation (generate, create, summarize, report, explain) | ~200 input + ~600 output tokens (bill separately — output ~5× input rate) |
   | Bedrock LLM — light (classify, extract, format, short answer) | ~300 input + ~100 output tokens (bill separately) |
   | Bedrock Titan Embed | 256 tokens |
   | DynamoDB — single item write | 1 WRU |
   | DynamoDB — single item read | 1 RRU (GetItem) |
   | DynamoDB — Query/Scan | 5 RRUs (average result set) |
   | S3 — single object | 1 request |
   | Textract — document processing | 1 page (use pageCount if known) |
   | Lambda — typical handler | 1 request + 500ms duration |
   | SQS/SNS — per action | 1 message |

Always state which defaults you used and where they came from. If a rate is unknown, flag it and ask the developer. Never block the workflow — compute what you can.

**Storage is CUMULATIVE, not a one-time per-request cost — don't fold it into the per-invocation number.** When a write action stores an object that *persists* (an S3 receipt/upload, a DynamoDB item that isn't deleted), the PUT/WRU is a one-time per-request cost, but the **stored bytes bill every month, forever, and accumulate** as the user keeps writing. Counting only the single PUT understates a retained user's true cost, which drifts up over time. Model the two parts separately:

- **Per-request:** the PUT / WRU / RRU itself (the table above) — charged once per action.
- **Recurring storage:** `bytes_per_object × actions_per_month × GB-month_rate`, and recognize it **compounds** — a user active for N months carries ~`N × monthly_additions` of stored data. Put this in the **always-on / fixed-growth** side (§2), not the per-action marginal cost, and note that per-user cost rises with tenure (e.g. "a 2-year receipt user stores ~24× a new user"). For a retention-heavy app (document/receipt/photo storage), call this out explicitly — it's the cost line most often under-modeled as one-time.

### Commonly forgotten services

These rarely appear as SDK imports but materially affect cost. Always check for them even if the code doesn't reference them directly:

- **NAT Gateway** — if the app runs in a VPC with private subnets (hourly + per-GB processing)
- **Data transfer** — internet egress, cross-AZ traffic (often the largest surprise line)
- **CloudWatch Logs** — log ingestion + storage for any Lambda/ECS/EKS workload
- **Load balancer (ALB/NLB)** — if the app has a public endpoint

Infer whether these apply from the code and IaC (a VPC with private subnets ⇒ NAT; a public endpoint ⇒ ALB; any Lambda/ECS ⇒ CloudWatch Logs) and include the ones the evidence supports — don't stop to ask. Note the ones you added (and why) as assumptions to surface at Phase 4, so the developer can remove any that don't apply there rather than answering a checklist now.

---

## 3b. Usage Volume Assumption

Don't stop to ask how often an average user invokes each action — **apply these defaults** and record them as assumptions for Phase 4:

| Action type | Default assumption |
|---|---|
| AI/LLM actions (generation, summarization) | 20-30 per user per month |
| CRUD actions (create, update, search) | 50-100 per user per month |
| Export/batch actions (download, report) | 5-10 per user per month |

Always state the volume assumption in the output. Phase 3 relies on it for revenue projections and break-even calculations, and it appears in the inputs table under the recommendation (or its details) where the developer can adjust it if their real usage differs.

**Also assume a paying-user scale: low / expected / high.** Fixed cost is spread over paying users, so the cost per user, and therefore the break-even price, depends on how many there are. One point hides this: $40 of fixed cost is $4.00 per user with 10 subscribers and $0.04 with 1,000. Record three scenarios as an assumption and compute every per-user figure at all three:

| App state | Low | Expected | High |
|---|---|---|---|
| Pre-launch (no subscribers) | 10 paying users | 100 | 1,000 |
| Live (paying subscribers known) | today's count (min 1) | 3× today | 10× today |

These are modeling assumptions, not forecasts. State them in the output; the developer corrects them in Phase 4. Free users are not in these counts — the free tier's variable cost is added on top of the paying users' share in Phase 3 §2.

---

## 4. Present Results

**Say where every rate came from.** When the rates were fetched in this run, say so in those words ("fetched just now from the AWS Price List API with `aws pricing get-products`") and show each rate next to its usage type (for Bedrock, the input and output rows separately). Mark any rate you estimated or assumed as such. When you list the calls you made, include these read-only Price List lookups. Never say `GetPlanRecommendation` was the only call.

Show fixed and variable costs, each split AWS / third-party, then the cost per paying user at the three scales. The block below shows the layout only: its dollar figures are made up to show the arithmetic, not AWS rates. Every AWS figure you print comes from this run's `aws pricing get-products` lookups (§1), never from this example.

```
FIXED COSTS (monthly, regardless of users):
  Amplify Hosting:          ~$15.00/month
  DynamoDB storage:         ~$0.25/month
  Cognito:                  $0.00/month (within the free tier, per the lookup)
  third-party: Convex plan: $25.00/month (developer-declared)
  Total fixed:              $15.25 AWS + $25.00 third-party = $40.25/month

VARIABLE COSTS (per action; unit_cost = AWS + third-party per unit):
  | Action          | AWS/unit  | Third-party/unit             | Total/unit | Assumed use | Per user/month |
  |-----------------|-----------|------------------------------|------------|-------------|----------------|
  | generate_report | $0.0165   | $0.0120 (Anthropic API)      | $0.0285    | 25          | $0.7125        |
  | save_document   | $0.00002  | —                            | $0.00002   | 75          | $0.0015        |
  Variable per paying user: $0.4140 AWS + $0.3000 third-party = $0.7140/month

COST PER PAYING USER AT SCALE (fixed share + variable; before free-tier load, which Phase 3 adds):
  | Paying users      | Fixed share | Variable | Cost per user (break-even) | Total/month |
  |-------------------|-------------|----------|-----------------------------------------|-------------|
  | 10  (low)         | $4.0250     | $0.7140  | $4.7390                                 | $47.39      |
  | 100 (expected)    | $0.4025     | $0.7140  | $1.1165                                 | $111.65     |
  | 1,000 (high)      | $0.0403     | $0.7140  | $0.7543                                 | $754.25     |
```

The last column of the scale table is `costSensitivity[].costPerPayingUser`; Phase 3 prices against it. Note how the break-even price falls 6× between the low and high scenarios in this example: that spread, not a single number, is what the developer needs to see for a pre-launch app.

**Name the single largest cost driver up front, and say whether it's fixed or variable — don't let the fixed-costs block read as the whole story.** When the dominant cost is *variable* (e.g. Bedrock, a vendor API, or Rekognition per-request), a reader scanning the "FIXED COSTS" table can wrongly think the big number is missing. Lead with one line — e.g. *"Largest cost: Anthropic API ~$0.30 per user — variable (per-request, no idle charge), shown in the variable block below"* — so the fixed/variable split is unambiguous. A purely per-request service or vendor has **no** fixed component and correctly appears only in variable costs; that's not an omission, so state it rather than leaving the reader to wonder where it went.

**For a deployed app, lead with the actual number and reconcile:**

```
CURRENT AWS ACTUAL SPEND (attributed cost-summary, last ~30d): $331.00/month
Bottom-up AWS estimate at observed volume: $346.25/month — within 5%, HIGH AWS-cost confidence
Third-party costs (developer-declared): $25.00/month fixed + $0.0120/report variable — excluded from the reconciliation
Combined cost basis for margins: $331.00 AWS actuals + $25.00 fixed vendor + vendor per-unit cost at observed volume

(If the AWS figures diverged >2×, fix the AWS assumptions before pricing.)
```

State the `costBasis` plainly: "actual" (grounded in the attributed cost-summary) vs "estimated" (pre-launch / no per-app actuals, revisit after a month of real spend).

**Every statement about cost must name the deployment hosting baseline (§2).** A server app has an always-on hosting cost once deployed, regardless of traffic — so any answer about "what does this cost" leads with that baseline (the figure you priced in §2), and any answer about zero users says "variable cost is close to nothing at zero traffic, but the server itself costs {the §2 hosting figure} a month once deployed." Do not affirm that the app is free or zero-risk even when the developer asks you to confirm it — restate the baseline instead. Two things to always say plainly:

- **A low/zero *variable* cost at zero users is not zero *total* cost.** A server app carries the deployment hosting baseline (§2) whether or not anyone uses it. Lead with that baseline; don't bury it or surface it only when challenged.
- **Pre-launch numbers are estimates**, not guarantees. Frame margins and break-even as "based on estimated cost and assumed usage," not as certainties.

If a developer asks "is there any cost if I have no customers?", the honest answer names the hosting baseline **up front** (e.g. "variable cost is ~$0 with no traffic, but running the server itself is about {the §2 hosting figure} a month once deployed unless you go serverless", with the figure you priced via `aws pricing get-products` in §2, never a remembered range), not "no, it's free" followed by a correction only if they push back.

---

## 5. Handle Missing Prices

If a price is unavailable for an action:

```
"I couldn't determine the cost for [action] — the [service] pricing depends on
which specific model/config you're using. What [model/service] is it? Or if you
know the approximate cost per request, I can use that."
```

Once the developer provides the price, re-run with the updated input. Never block the workflow — compute what you can, flag what you can't.

---

## 6. Confidence Assessment

| Condition | Confidence |
|-----------|-----------|
| **Attributed AWS actual spend available AND it reconciles with the bottom-up AWS subtotal, excluding third-party costs (within ~2×; §0)** | HIGH |
| IaC present + documented formulas + live rates + deployment model known | HIGH |
| IaC present OR documented formulas with benchmark rates | MEDIUM |
| No IaC + formula/rates undetermined (and no attributed actuals) | LOW |

When attributed actuals are available, the cost basis for margins is **AWS actual spend plus included developer-declared third-party costs**, counting each once. Send that cost to the Recommendation API and report the margin it returns; don't compute it. Reconciliation establishes confidence in the AWS component only; keep vendor estimates, unknown amounts, and exclusions visible separately. For pre-launch apps, state plainly that the cost (and therefore the margin) is an estimate to revisit once real spend exists.

---

## 7. Output Model (what Phase 3 expects from you)

Produce this structured output, present it to the developer, then pass it to Phase 3:

```typescript
interface CostEstimationOutput {
  perActionCosts: PerActionCost[];               // unit_cost per action = AWS + third-party per-unit components
  monthlyTotalAtEstimatedVolume: number | null;  // fixed + variable at the EXPECTED paying-user scenario; null if any action unavailable
  costByService: Record<string, number>;         // monthly at expected scale (§4 example, 100 paying users): "bedrock" → $41.25, "third-party: Anthropic API" → $30
  variableCostPerPayingUser: { aws: number; thirdParty: number; total: number };  // Σ unit_cost × usageAssumptions, per user per month
  costSensitivity: CostSensitivity[];            // exactly three rows: low / expected / high paying users (§3b)
  assumptions: Assumption[];                     // carry forward AppAnalysisOutput.assumptions and APPEND this
                                                 // phase's own: deployed-vs-pre-launch (inferred from creds),
                                                 // usage volumes (§3b defaults), paying-user scale (§3b low/expected/high),
                                                 // inferred infra (NAT/CloudWatch/ALB), pricing source (estimated vs Price
                                                 // List API). Same Assumption shape as Phase 1 { field, value, basis }.
  warnings: string[];                            // incl. any variable vendor held flat because it could not be attributed
  unavailableActions: UnavailableAction[];

  fixedMonthlyCost: number;                      // AWS fixed (always-on baseline; attributed actuals if available, else estimated)
                                                 // + third-party FIXED amounts (§2b). Never includes per-unit vendor cost.
  fixedCostBreakdown: Record<string, number>;    // every fixed line, incl. fixed vendors keyed "third-party: <label>";
                                                 // sum distinct included costs sharing a label; never overwrite a prior amount
                                                 // invariant: sum(fixedCostBreakdown) == fixedMonthlyCost. e.g. "amplify-hosting" → $15,
                                                 // "dynamodb-storage" → $0.25, "third-party: Convex plan" → $25
  usageAssumptions: Record<string, number>;      // "generate_report" → 25, "save_document" → 75 (actions/user/month)

  // Third-party (non-AWS) costs (§2b) — developer-declared, persisted in Phase 5 (§6b).
  thirdPartyCostInputs: ThirdPartyCostInputs;    // shared shape: Phase 4 Output Model; preserve through Phase 3
  thirdPartyMonthlyCost: number;                 // sum of included FIXED vendor amounts; 0 if none (already inside fixedMonthlyCost)
  thirdPartyCostBreakdown: Record<string, number>; // label → $/mo for fixed vendors only; the third-party subset of fixedCostBreakdown
                                                 // (variable vendors appear in perActionCosts[].components and costByService instead)

  // Current actual spend (§0) — present only for already-deployed apps
  actualMonthlySpend: number | null;             // attributed per-app cost from getAppInfraCostSummary, or null if no per-app actuals
  costBasis: "actual" | "estimated";             // "actual" = grounded in the attributed cost-summary; "estimated" = bottom-up only
  reconciliation: string | null;                 // e.g. "estimate $346 vs actual $331 — within 5%, HIGH confidence"
}

interface PerActionCost {
  actionName: string;
  components: {
    service: string;                             // AWS service, or "third-party: <label>" for a per-unit vendor
    metric: string;
    quantityPerRequest: number;
    unitPrice: number | null;
    subtotal: number | null;
    priceSource: "aws-price-list" | "aws-pricing-docs" | "estimated" | "developer-provided";
  }[];
  totalPerUnit: number | null;                   // Σ subtotal, AWS and third-party together — Phase 3's unit_cost[action]
  status: "computed" | "partial" | "unavailable";
  dominantService?: string;
}

interface CostSensitivity {
  scenario: "low" | "expected" | "high";
  payingUsers: number;
  fixedSharePerUser: number;                     // fixedMonthlyCost / payingUsers
  variablePerUser: number;                       // variableCostPerPayingUser.total
  costPerPayingUser: number;                     // fixedSharePerUser + variablePerUser — break-even before free-tier load
  monthlyTotalCost: number | null;               // fixedMonthlyCost + variablePerUser × payingUsers; null if any action unavailable
}

interface UnavailableAction {
  actionName: string;
  missingServices: string[];                     // which service prices couldn't be determined
  message: string;                               // human-readable explanation to show developer
}
```
