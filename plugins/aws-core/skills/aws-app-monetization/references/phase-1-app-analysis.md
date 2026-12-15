# Phase 1: App Analysis

## Contents

- [1. Project Discovery](#1-project-discovery)
- [2. IaC Discovery](#2-iac-discovery)
- [3. What to charge for, and how](#3-what-to-charge-for-and-how)
- [4. Resource Cost Categories](#4-resource-cost-categories)
- [5. Hand off to the recommendation (no findings dump)](#5-hand-off-to-the-recommendation-no-findings-dump)
- [6. Output Model (what recommendation and the optional cost check expect)](#6-output-model-what-recommendation-and-the-optional-cost-check-expect)
- [7. Name Format](#7-name-format)

You're reading the developer's code to identify **what to charge for** — the app's **billable actions** — and to confirm a stable per-user identity. That's the whole analysis.

**Do not build an AWS resource inventory here, and do not present a findings dump.** The resource inventory (every AWS service the app uses) is needed only for *costing*, so it is deferred to the **optional cost check (Phase 2)** and built there — and only if the developer asks to solidify the recommendation. What the developer sees is the recommendation, not a raw analysis table.

> **No status board.** Do NOT print a status board or phase checklist; convey progress in prose.

This skill applies to any customer-facing application with paid end-user actions — a React/Next.js frontend, a Node/Express backend, an image generator, a chatbot, a document processor, a data/analytics API, and so on, in **any language**. The examples below use generic action names (`generate_report`, `generate_summary`, `save_document`) purely to illustrate the pattern; derive the real actions from the developer's own code, whatever the app does and whatever language it is in.

**First, detect the stack — this forks the integration path (Phase 6), not whether the skill runs.** Decide by the language of the server code that handles the billable requests, not by which manifests exist: find the backend's entry point and its route handlers (where the paid work starts), and take their language. A `package.json` alone does not decide it - a Python or Go backend often ships frontend packages with their own `package.json` (Khoj has four under its web UI), and those never run the billable routes. When the routes are split across languages, the path follows the backend that runs the billable work; say which one you picked and why.

- **JavaScript/TypeScript** (billable routes in Node/Next.js/Express code, so a `package.json` at that backend's root) → the **JS/TS path**. Phase 6 copies the skill's `lib/monetize.ts` helper file into the app and installs its one dependency, the public `@aws-sdk/client-appmonetization` client.
- **Any other stack** (billable routes in Python/FastAPI, Go, Java, Ruby, etc. — e.g. `pyproject.toml`, `requirements.txt`, `go.mod`, `pom.xml` at the backend's root, whatever frontend `package.json` files sit beside it) → the **HTTP-direct path**. Do NOT stop. The *goals* of the analysis below — find the billable actions and the per-user identity — are the same, but the discovery **mechanics in §1 are written for JS/TS and do not apply verbatim**: translate them to the app's language (see "Non-JS discovery" in §1). Phase 5 then authors plans/metrics the same signed-REST way; Phase 6 loads `references/phase-6-http.md` and the agent wires the signed billing calls into the app's own source in its own language. Set the integration marker so the later phases fork: write the single token `http` (just that word, no `key=value`) into the app's `.monetize/integration` file (create `.monetize/` if absent) — Phase 5 §1b and Phase 6 read the file and check whether its contents are `http`. (Tell the developer the HTTP path is a real integration; the difference from the JS/TS path is that their code makes the signed calls directly instead of through a ready-made helper file.)

---

## 1. Project Discovery

Read the project to determine framework, platform, routes, and AWS services used.

### Framework Detection

Read `package.json`. Identify the framework:

| Indicator | Framework |
|---|---|
| `next` in dependencies | Next.js |
| `express` in dependencies | Express |
| `react` (no `next`) | React SPA (Vite/CRA) |
| `cdk.json` present | CDK app |
| `amplify.json` or `amplify/` present | Amplify |
| `vercel.json` present | Vercel |

### Route Discovery

Based on framework, find the files that handle user requests:

- **Next.js (App Router)**: `app/**/route.ts`
- **Next.js (Pages)**: `pages/api/**/*.ts`
- **Express**: Files containing `.get(`, `.post(`, `.put(`, `.delete(`
- **React SPA**: the client calls a JS/TS backend — find the backend routes (Express/Next API) it calls
- **Generic (JS/TS)**: Files in `routes/`, `handlers/`, `controllers/`, `api/`

**Narrow by content signal before reading — don't eyeball "the top N relevant files".** On a small app you can read every handler; on a large one (50+ files) picking "the most relevant 15-20" by name is non-deterministic and can silently miss a billable route (a missed metered action = lost revenue), and two runs may disagree. Instead, filter deterministically first, then read only what matches:

1. **Grep the handler set for the billable signal** — an `@aws-sdk/` import or client construction, **or a call to an external paid service** (a third-party API the developer pays per call) — using your environment's search tool (or `grep -rl "@aws-sdk/" <handler dirs>`, plus the app's own dependencies for third-party service clients). This is the set of files that can actually incur cost; a handler that makes no paid call, AWS or third-party, is not billable.
2. **Read the matched files** (plus any they import their AWS calls from — a shared `lib/aws.ts`/`services/` module often holds the actual SDK calls, so follow the import). Ignore the rest.
3. If the matched set is still large, that's real signal (a broad app), not noise — read them all rather than sampling; missing one drops an action.

For each matched file, identify the AWS SDK clients used (e.g., `@aws-sdk/client-bedrock-runtime`, `@aws-sdk/client-dynamodb`) and which route calls them — **only insofar as needed to classify which actions are billable** (which routes make a paid call). This is not the full service inventory: enumerating every service and its cost dimensions is deferred to the optional cost check (Phase 2, §2/§4). This scales to any repo size and gives the same result every run.

**Non-JS discovery (HTTP-direct path).** The framework table, route-file layouts, and the `@aws-sdk/` grep above are JS/TS-specific — apply the SAME method with the app's own equivalents:

- **Manifest / framework:** read the app's dependency manifest instead of `package.json` — `pyproject.toml`/`requirements.txt` (Python), `go.mod` (Go), `pom.xml`/`build.gradle` (Java), `Gemfile` (Ruby) — and detect its web framework there (FastAPI/Flask/Django, Gin/Echo, Spring, Rails, etc.).
- **Route discovery:** map routes the way that framework declares them — decorators (`@app.get`, `@router.post`), annotations (`@GetMapping`), or the router DSL (`r.GET`, Rails `routes.rb`) — the analogue of the Next.js/Express layouts.
- **Billable signal:** grep for the app's AWS SDK and paid-service clients, NOT `@aws-sdk/` — `boto3`/`botocore` (Python), `aws-sdk-go`/`aws-sdk-go-v2` (Go), `software.amazon.awssdk`/`com.amazonaws` (Java), `aws-sdk` gem (Ruby), plus third-party paid clients (Anthropic, Stripe, Twilio). Same goal: the set of handlers that can incur cost.

The goals and the deterministic filter-then-read discipline are unchanged; only the file names and import tokens differ.

**Rate lookups are NOT part of the analysis.** The AWS resource/service inventory and its rate lookups belong to the **optional cost check (Phase 2)** and run only if the developer asks to solidify the recommendation — do not fire them here. The analysis ends at the billable actions + the per-user identity; the service list is discovered later, in the cost check, from the same backend read.

**Keep billable actions backed by non-AWS paid services, and note their vendors.** Keep each action as a `BillableAction` and carry the candidate vendor names in `thirdPartyVendors` (e.g. Anthropic API, Stripe, Convex, Twilio). This is discovery only: amounts remain unknown, with no developer prompt or cost API write here. Phase 3 §1.0 names these vendors when it asks the developer about non-AWS costs up front; Phase 2 §2b refines the amounts if the optional cost check runs.

### User Identity Discovery (do this before analyzing billable actions)

Monetization is **per-user**: every entitlement check, usage meter, quota, and subscription is keyed on a stable `userId`. So the app must have a way to identify *who* each request is from. Before going further, determine how a billable request resolves the caller's identity. Look for:

- **Auth/session**: `session.user.id` (NextAuth/Auth.js), `auth().userId` (Clerk), a decoded JWT `sub`, Cognito claims, `req.user` (Passport/Express middleware).
- **Per-customer API key**: an `Authorization: Bearer`/`x-api-key` header mapped to a customer/account record.
- **A stable tenant/account/org ID** carried on the request (B2B multi-tenant apps).
- **An explicit user header** the caller sets (`x-user-id`) — common in headless/API apps and demos.

Classify the result:

- **Identity found** → record the source (how a route gets `userId`) and carry it forward. Phase 6 wires entitlement/metering/subscribe to this exact pattern.
- **No stable per-user identity** → **this is a gate, not a warning.** Explain to the developer, in your own words, that monetization charges and gates per user, so the app needs a stable way to identify each paying user (a login/session, a per-customer API key, or a tenant/account ID); you don't see one, so they'll need to add one or point you to where the user identity comes from before continuing. Do NOT proceed to price and configure an app you can't actually meter — a fixed placeholder like `demo-user` would attribute *all* traffic to one identity, so every user would share one quota and one subscription. Surface this now, before any backend config, rather than discovering it at code injection.

**Self-hosted and anonymous modes map every request to one user.** Many open-source apps have a mode with no accounts: a constant team or user id when auth is off (Firecrawl's `team_id: "bypass"` for self-hosting, Khoj's `--anonymous-mode`, a `DEFAULT_USER`). That id is not a per-user identity. Record the mode and its switch, and carry the real identity (the hosted, multi-user path) forward. In Phase 6, gate and meter only the multi-user path; when the single-user mode is on, skip the gate and the metering (the operator runs the app for themselves and pays nobody), and never meter the constant id. Tell the developer which switch turns billing off.

A brand-new/greenfield app may legitimately not have auth yet — that's fine to flag as "add auth first," it just has to happen before the integration is meaningful.

### Existing billing (check before anything is enforced)

Check whether the app already charges its own customers. Search the backend for a billing provider or a home-grown one: `stripe` / `@stripe/`, Paddle, Lemon Squeezy, Chargebee, Recurly, Lago, Orb, Metronome, Autumn (`useautumn`, `autumn-js`), RevenueCat; checkout or webhook routes (`/webhook`, `checkout.session`, `customer.subscription`); a credits or plan table with checks on it (`credits_remaining`, `plan ==`, `is_subscribed`, `subscription_status`). For each hit, record `existingBilling`: the vendor, what it gates (which routes, which plan names and quotas), any free tier it gives, and where the check sits.

If the app already bills, say so with the recommendation, before Phase 5, and ask which way to go:

- **Replace**: AWS App Monetization takes over the gates and checkout on the routes it meters. Existing subscribers are not moved by this skill; the developer migrates or grandfathers them.
- **Side by side**: keep the current billing for existing customers and gate with AWS App Monetization only users who have no existing subscription. The Phase 6 gate then checks the existing plan first.
- **Plans only, no enforcement**: configure plans and metering, keep enforcement off (`MONETIZATION_ENFORCE=false`; unset enforces) until the developer switches over.

Until the developer chooses, do not turn enforcement on: a second gate on a route that is already gated blocks paying customers twice, and metering both systems can charge them twice. Also compare the recommended menu with what the app gives away today. An Enterprise recommendation has no Free plan, so it would remove an existing free tier (Firecrawl's free credits); name that and offer to keep one ("add a free tier").

---

## 2. IaC Discovery

> **Cost-check only — skip in the analysis.** §2 and §4 build the AWS resource inventory, which is needed only for costing. Run them during the **optional cost check (Phase 2)**, not the analysis.

Find infrastructure-as-code files. **Use your environment's file-search tool (Glob/Grep or equivalent)** for this — it's read-only and typically pre-approved, so it costs no permission prompt. Match names like `template.yaml`/`template.yml`, `*.tf`, `*-stack.ts`, `serverless.yml`, `cdk.json`, excluding `node_modules`.

If no such tool is available, the equivalent bash is:

```bash
find {repoPath} \( -name "template.yaml" -o -name "template.yml" -o -name "*.tf" -o -name "*-stack.ts" -o -name "serverless.yml" -o -name "cdk.json" \) \
  ! -path "*/node_modules/*"
```

Parse them deterministically:

| CloudFormation Type | Service | Operations |
|---|---|---|
| `AWS::DynamoDB::Table` | dynamodb | PutItem, GetItem, Query, DeleteItem |
| `AWS::S3::Bucket` | s3 | PutObject, GetObject, DeleteObject |
| `AWS::Lambda::Function` | lambda | Invoke |
| `AWS::Serverless::Function` | lambda | Invoke |
| `AWS::SQS::Queue` | sqs | SendMessage, ReceiveMessage |
| `AWS::SNS::Topic` | sns | Publish |
| `AWS::RDS::DBInstance` | rds | Query |
| `AWS::ElastiCache::CacheCluster` | elasticache | GET, SET |
| `AWS::EC2::NatGateway` | nat | (fixed cost) |

Also check IAM policies in the template for `bedrock:InvokeModel`, `textract:*`, etc.

---

## 3. What to charge for, and how

Decide this on **two independent axes** — don't collapse them into cost alone:

1. **Buyer value** — would a user pay to do this, or pay to do *more* of it? Differentiators and "aha" actions have value; plumbing the user never sees does not, however much it costs to run.
2. **Cost** — the per-request cost decides *how* you charge (metered vs. covered by the base fee) and is the cost basis the margin is computed against. It does **not** decide *whether* something is on the paid menu.

Cost-only classification is the classic error, and it goes wrong in two directions: it gives away a cheap-but-valuable feature for free, and it puts a metered charge on the pricing page for an expensive-but-invisible background job. Cross both axes and route each action into the slot the rest of the pipeline **already has** — you are picking `type`, or deciding the action isn't a `BillableAction` at all:

| | **High buyer value** | **Low buyer value** |
|---|---|---|
| **High cost** | **Meter it** → `BillableAction`, `type: "consumable"`. Becomes a `BillableMetric` (Phase 3) → `CreateMetric` + a `USAGE_BASED` price (AI/LLM inference, image/video gen, file processing). | **Fold into the fixed-cost baseline** → **NOT a `BillableAction`.** Record it as an `InfraResource` (`costCategory: always-on`/`occasional`, §4); its cost is covered by the plan's `FLAT_FEE` base fee, computed in Phase 2's baseline and Phase 3's cost-cover price. **No metric, no per-unit line.** (nightly reindex, user-triggered batch jobs) |
| **Low cost** | **Charge for it** → `BillableAction`. It belongs on the paid menu even though it's cheap to run — cheap ≠ free to the user (export to PDF, premium template, an integration, advanced analytics). | **Make free** → not a `BillableAction` at all (DB reads, auth/session, health checks, static assets). |

Most AI actions are top-left (meter). The two cells cost-only gets wrong are the off-diagonal ones — watch for them:

- **Low cost + high value** → **still charge for it.** Don't reflexively make it free just because it's cheap to run — this is the most common money-left-on-the-table mistake.
- **High cost + low value** → **don't meter it.** It's an `InfraResource` covered by the fixed-cost baseline, not a metered `BillableAction` — otherwise the pricing page shows a per-use charge for something the user never invokes.

**How a low-cost/high-value action is charged for (today):** it's still a `BillableAction`, and it's carried onto the paid tiers the same way any other billable action is — `type: "capability"` (a feature the tier grants) if the user either has it or doesn't, or `type: "consumable"` (metered) if they do it a countable number of times. The value axis decides that it's **on the paid menu**; `type` and cost decide the mechanics. Note that gating a `capability` per-tier is expressed through the tier's pricing in Phase 3 — there is no separate "allowlist" configuration step, so keep such an action `consumable` (metered) only if it passes the meter test below, and `capability` if tier-level access is enough.

**Meter only what a customer expects to pay more for.** The Recommendation API meters every action it is sent: a subscription gets a monthly allowance near a typical customer's month and a per-use charge past it, and Free gets a few uses. So an action is a `consumable` only when using it more costs you more, or when buyers in the category expect to pay per use (an AI generation, a transcribed minute, a rendered video, an API call, a sent message, a GB stored or delivered). Two kinds of action are never metered:

- **Ordinary use of the app**: what people open the app to do again and again, at about a cent or less per user per month. Planning a day, adding a task or calendar event, writing a note or a post, creating a mind map or an email alias, a basic photo edit, a search, viewing a budget, a tracked workday, a ride or workout in a subscription service, an editing session. Customers expect it unlimited, and a cap charges the most regular users for using the app as intended. It is what the plan sells, not a unit of it. If you can only count an action by inventing a unit ("session", "planned day", "active day"), it is ordinary use.
- **Something the plan already covers**: when the app's own pages or code say a plan covers all of something (every device in a household, unlimited sites, unlimited aliases), that thing is not a unit.

Then route the app:

- **Some actions have a real per-use cost** (AI or GPU work, a paid vendor call, storage or bandwidth that grows with use): meter only those. Ordinary use stays unlimited on every plan: leave it out of `billableActions` and record an assumption ("adding tasks: unlimited on every plan, not metered").
- **No action has a real per-use cost** (a to-do list, a calendar, a notes app, a blog host, a desktop editor, a habit or training plan): the app sells access. Keep ordinary use as the one action, because it carries the value (minutes or money saved per use), count it at its real monthly frequency, and propose a flat subscription (Phase 3 §1.1 "Access apps").

**Standing resources are counted per month.** When the customer pays for something they keep rather than something they do (a monitored device, a connected bank account, a hosted site, a DNS zone, a community member), the unit is the resource held for a month. Name the unit after the resource (`device`, `site`), not after an event ("site published"), set the typical count to how many a typical customer keeps, and the unit cost to the monthly cost of keeping one. Phase 6 meters one event per active resource per billing month (§4.3 there). Apply the "already covers" test first: a household plan that covers every device has no device unit.

**A season's work done in one sitting is one action.** When a customer does all of it at once, less than once a month (a tax year's documents, a moving checklist, a wedding plan), the unit is the sitting (`tax-year package`), not each item in it. Phase 3 P-USE says how to send it, and Phase 6 meters one event per sitting.

**Judgment calls flow as assumptions — don't stop to ask.** Pick the sensible default and record a one-line assumption; it surfaces in the inputs table under the recommendation (or its details): RAG retrieval → meter it (`consumable`) if it drives real per-query cost *and* the user values richer answers, else free; user-triggered background jobs → fixed-cost baseline (`InfraResource`), not a per-request `BillableAction`. The developer corrects any of these there.

The two `type` values a `BillableAction` can take:

- **capability**: Boolean feature the user has or doesn't — granted by the tier the user is on (e.g., "export to PDF", "advanced analytics")
- **consumable**: Countable action metered N times — becomes a `BillableMetric` (e.g., "generate a report", "upload a document")

---

**Units are countable things, never "per 1,000".** Name each action's unit as one thing a user counts (`page`, `minute`, `image`), and meter each request with its count (`quantity: "37"` for 37 pages; a whole-number string, never a fraction such as `"0.037"`). When the market prices per 1,000 (pages, tokens, requests), keep the unit at one and convert the price: $1.50 per 1,000 pages is $0.0015 per page. A unit named "1,000 pages" reads as "50 1,000 pages" in the plans and needs fractional quantities, which the metering API takes as counts.

**Each action has its own unit.** Two actions with the same unit read the same in the plans ("150 queries, 40 queries"), so nobody can tell which allowance is which. Name the unit after what one use of that action is (`chat reply` and `web search`, not `query` twice). `recommend.py` rejects two actions with the same unit and names both.

## 4. Resource Cost Categories

> **Cost-check only — skip in the analysis** (builds the resource inventory; runs during the optional cost check, Phase 2).

Every resource fits one of three categories:

| Category | Example | What it means for pricing |
|---|---|---|
| **per-request** | Bedrock inference, Lambda invocation, DynamoDB write | Scales linearly with users. This drives per-unit pricing. |
| **always-on** | DynamoDB table storage, CloudFront, Amplify hosting, Cognito user pool | Fixed monthly cost regardless of usage. Must be covered by the fixed-cost baseline. |
| **occasional** | S3 storage growth, data transfer spikes, scheduled jobs | Grows with usage but not linearly. Usually negligible for pricing. |

---

## 5. Hand off to the recommendation (no findings dump)

Do **not** present a resource-inventory table or a billable-actions table. The analysis is **internal**: you now know the app's **billable actions** and how it **identifies users** — carry those straight into the recommendation, where what's being charged for is expressed as plans and metrics. The developer sees the *recommendation*, not a raw analysis dump.

**User identity is the one gate.** If you found no stable per-user identity, **stop here** and ask the developer to add one (or point you at it) before continuing — monetization is per-user and can't be metered without it. (One of the few real hard stops.)

**Region:** assume `us-east-1` unless the code clearly indicates another (an explicit `region:`, an `AWS_REGION`, a hardcoded endpoint); record it as an assumption to surface *with the recommendation*. Region only matters if the optional cost check runs.

**The AWS resource inventory is deferred — do NOT build it here.** Enumerating services (§2 IaC Discovery, §4 Resource Cost Categories) and any rate lookups belong to the **optional cost check (Phase 2)**, which runs only if the developer asks to solidify the recommendation. Building it now is wasted work if they decline.

**Three labels to carry as placeholders:** the **customer segment** (Consumer / Prosumer / Enterprise, from who pays: identity, org and seat signals — Phase 3 §1.0 asks the developer up front and your signal is offered only as a hint; see Phase 3 Section 2a), the **app type** (`infrastructure` / `daily_workflow` / `periodic_workflow` / `point_utility` / `creative` / `api_wrapper`, from how the routes are used - see Phase 3 Section 2b) and the **value kind** (`productivity` / `experiential`: first check whether one use saves its users time or money compared with what they would do without the app (a coach, a class, planning by hand); if it does, `productivity`; only when nothing is saved and people pay for the enjoyment itself, `experiential` - see Phase 3 §1.1 Value kind). Record the code signal behind each so the recommendation can say where the first pass came from. Also note for each billable action your estimate of a typical user's monthly count and the **minutes one use saves** compared with doing it by hand (P-PRV, Phase 3 §1.1a; none for an experiential app), or the money it saves when the app gives part of what a paid person or service gives (P-MONEY "Help apps"), plus what users do today without the app (by hand, how many hours a month - the `outside_options` entry) and whether the code shows distinct kinds of buyer (solo vs team signals, per-workspace limits, admin roles - the P-SEG customer types). These become the engine's primitives; the developer confirms them in the assumptions table under the first price, never in a separate question.

**Then flow straight into the recommendation** — don't stop for a "does this look right?" here. The recommendation itself is the review (see Phase 3).

> **The only hard stop before the recommendation** (everything else flows on assumptions): **no stable per-user identity** — can't meter. A non-JS stack is not a stop; it forks to the HTTP-direct path. Neither is a "looks good?" checkpoint.

---

## 6. Output Model (what recommendation and the optional cost check expect)

Add to the analysis output (v2): at the top level `appTypePlaceholder: { value: "<app_type>", signal: "<what in the code suggested it>" }`, `valueKind: { value: "productivity" | "experiential", signal: string }`, `customerTypeSignals: string[]` and `byHandToday: { description: string; hoursPerMonth: number } | null`; and on each billable action `typicalUsagePerUserMonth: number` and `minutesSaved: number` (or `moneySaved: number` for an action valued as money saved). Each estimate carries a one-phrase basis. All of them are in the interfaces below; Phase 3 reads them as its starting inputs.

```typescript
interface AppAnalysisOutput {
  appName: string;
  framework: string;                     // "nextjs", "express", "vite-react", "node", etc. (JS/TS only)
  platform: string;                      // "amplify", "vercel", "aws", "unknown"
  awsRegion: string;                     // "us-east-1" — assumed (default) unless code/IaC indicates otherwise; surfaced as an assumption with the recommendation

  userIdentity: {
    found: boolean;                      // false ⇒ gate: cannot monetize until the app can identify a user
    source: string;                      // how a route resolves userId: "session.user.id", "auth().userId",
                                         // "jwt.sub", "x-user-id header", "x-api-key → customer", "tenant id", etc.
    extractionPattern: string;           // the exact code pattern Phase 6 should use to read userId in a route
  };

  billableActions: BillableAction[];
  thirdPartyVendors: string[];           // candidate vendor names; [] means none detected, not no costs

  // v2 value signals, read by Phase 3 as starting inputs.
  appTypePlaceholder: { value: string; signal: string };   // signal: what in the code suggested it
  valueKind: { value: "productivity" | "experiential"; signal: string };
  customerTypeSignals: string[];         // who the users look like, each with a one-phrase basis
  byHandToday: { description: string; hoursPerMonth: number; basis: string } | null;  // what users do without the app

  // DEFERRED — do NOT populate during analysis (§5). The AWS resource inventory is needed only
  // for costing, so it is built in the OPTIONAL cost check (Phase 2), and only if the developer
  // asks to solidify the recommendation. Omit it from the Phase 1 output; Phase 2 produces it if
  // and when it runs. (See the InfraResource interface below for its shape when the cost check builds it.)
  resourceInventory?: InfraResource[];

  // Assumptions this phase made instead of stopping to ask (region, which actions are
  // billable vs free, RAG/background-job judgment calls). Carried forward and shown to the
  // developer in the inputs table under the recommendation (or its details), where they can correct any
  // of them. Phases 2 and 3 append to this list.
  assumptions: Assumption[];
}

interface Assumption {
  field: string;        // what it's about, e.g. "region", "generate_report billable", "RAG retrieval"
  value: string;        // what you assumed, e.g. "us-east-1", "billable", "left free"
  basis: string;        // why — "default", "inferred from cdk stack region", "no per-request cost", etc.
}

interface BillableAction {
  name: string;                          // ^[a-z][a-z0-9_]*$ — becomes metering eventType
  type: "capability" | "consumable";
  routePath: string;                     // "/api/generate-report"
  description: string;                   // "Generate a report using Bedrock Sonnet"
  awsServices: string[];                 // ["bedrock", "lambda"]
  billingUnit: "per_request" | "access-gated";  // "per_request" for a metered consumable; "access-gated" for a capability (tier grants access, not per-invocation billing)
  relativeVolume: "high" | "medium" | "low";
  // v2 per-action value estimates, read by Phase 3 (each with a one-phrase basis):
  typicalUsagePerUserMonth: number;      // uses of this action by a typical user in a month
  typicalUsageBasis: string;
  minutesSaved?: number;                 // time one use saves; set this OR moneySaved, not both
  moneySaved?: number;                   // money one use saves, for an action valued as money saved
  minutesSavedBasis: string;             // the basis for whichever of minutesSaved / moneySaved is set
}

interface InfraResource {
  // Produced by the OPTIONAL cost check (Phase 2) when it runs — NOT during Phase 1 analysis (§5).
  // Documented here so Phase 2 knows the shape to build.
  service: string;                       // "bedrock", "dynamodb", "lambda", "amplify-hosting"
  resourceId?: string;                   // model ID, table name, etc.
  costCategory: "per-request" | "always-on" | "occasional";
  costDriver: string;                    // "tokens", "wcu+rcu", "invocations+gb-sec", "storage-gb"
  usedByActions: string[];               // which BillableAction.name values use this resource
  // Service-specific config (only include fields that affect pricing):
  modelId?: string;                      // Bedrock: "anthropic.claude-3-haiku-20240307"
  memoryMb?: number;                     // Lambda: 512
  capacityMode?: "on-demand" | "provisioned";  // DynamoDB
}
```

---

## 7. Name Format

`BillableAction.name` MUST match the pattern `^[a-z][a-z0-9_]*$`

Examples: `generate_report`, `send_message`, `process_document`, `run_query`, `upload_file`

This name becomes the metric's `eventType` in the Metering Config API and the `eventType` passed to `meter()` in `lib/monetize.ts` (or sent in `PutEvent` on the HTTP-direct path).
