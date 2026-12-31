# AWS App Monetization API Contracts

## Contents

- [App Management](#app-management)
- [Plan Management](#plan-management)
- [One-Time Prices (usage packs — non-recurring purchases)](#one-time-prices-usage-packs--non-recurring-purchases)
- [Metering Configuration](#metering-configuration)
- [App Payment Registration (seller onboarding)](#app-payment-registration-seller-onboarding)
- [Third-Party (non-AWS) Cost Management](#third-party-non-aws-cost-management)
- [Infrastructure Cost Tracking (optional)](#infrastructure-cost-tracking-optional)
- [Analytics (reads — POST)](#analytics-reads--post)
- [Runtime operations (made by the SDK — see `references/sdk-reference.md`)](#runtime-operations-made-by-the-sdk--see-referencessdk-referencemd)
- [IAM Actions](#iam-actions)
- [GetPlanRecommendation (Recommendation API)](#getplanrecommendation-recommendation-api)

Protocol: JSON over HTTPS (REST) | Auth: SigV4, signing name `appmonetization`, region `us-east-2` | Called through the AWS CLI: `aws appmonetization <operation-in-kebab-case> --region us-east-2 ...` (for example CreateApp is `create-app`, GetAppPaymentRegistration is `get-app-payment-registration`). In `--cli-input-json`, path and query parameters (`appId`, `planId`, `scope`, `stage`) are members next to the body members; the AWS CLI rejects a member the operation does not define before anything is sent.

> **Scope of this file: the control-plane API the skill calls directly** (through `aws appmonetization`) during **Phase 5 (Configure)** — creating apps, plans, metrics, third-party costs, and the app's payment registration. Third-party costs may also be read while collecting inputs in Phase 2 or Phase 4.
>
> **HARD RULE -- publishing is a separate, explicit step, never part of Configure.** Making an app's draft plans and metrics *live* is the app-level `PublishDraft` step (`POST /apps/{appId}/publish`, no body -- all plans and metrics atomically). The Configure phase below authors DRAFT plans and metrics only and never publishes inline; publishing happens later on an explicit developer action -- the skill's `/aws-app-monetization live` / `publish` command (see `references/sandbox-mode.md` section 5), or the developer's Publish button in the console. There is no per-plan or per-metric publish, and no archive-to-publish; a priced plan cannot publish until the app's seller registration is `ACTIVE`.
>
> The **runtime** operations an integrated app performs (recording usage, checking entitlement, subscribing via checkout, reading/cancelling a subscription, reading analytics) are made by the **AWS App Monetization SDK**, not signed by the skill directly. Those are documented as SDK methods in `references/sdk-reference.md` — the runtime IAM **actions** they need are listed at the bottom of this file (for the Phase 5 §8 policy), but their request/response shapes live with the SDK.
>
> The IAM action prefix and ARN service segment are `appmonetization`.
>
> **Scope selector.** These control-plane reads and the payment-registration ops take an optional `scope` query parameter -- `live` (the app itself) or `sandbox` (its sandbox twin). Configure authors on the live app, so its writes and adopt-vs-create reads carry `scope` `live`; to report an app's sandbox state instead, the same reads carry `scope` `sandbox` (see `references/sandbox-mode.md`). It applies to GetPlan, ListPlans, GetMetric, ListMetrics, GetOneTimePrice, ListOneTimePrices, and Create/Get/UpdateAppPaymentRegistration (shown inline below), and to the preflight subscriptions read (ListSubscriptions) -- which has no operation table here because the subscription runtime ops are SDK-mediated (see below), but the skill reads it directly during Phase 5 preflight. GetThirdPartyCost, ListThirdPartyCosts, PutThirdPartyCost and DeleteThirdPartyCost address the live app and take no `scope`. CreateApp, ListApps and the plan/metric create, update, and archive ops do not take `scope`; GetApp, UpdateApp and DeleteApp take an optional one. Send `scope` on every read listed above; a current service build treats it as optional (default `live`), a newer build requires it (a missing `scope` is 400), so always send it. The six definition reads (GetPlan, ListPlans, GetMetric, ListMetrics, GetOneTimePrice, ListOneTimePrices) also take an optional `stage` (`DRAFT` or `PUBLISHED`): `scope=live` with no `stage` reads the PUBLISHED offering, which is empty before the first publish, so these reads send `stage=DRAFT` to read the authored draft. `scope=sandbox` reads the draft; `scope=sandbox&stage=PUBLISHED` is 400. `stage` does not apply to the data-plane reads (third-party costs, subscriptions) or to the payment-registration ops. The four analytics reads (`POST /apps/{appId}/analytics/subscription|usage|revenue|infra-cost`) take `scope` as well, with no `stage`.

## App Management

An **app** is the top-level resource; plans, metrics, subscriptions, and events all hang off an `appId`. Phase 5 creates an app with `CreateApp` when the developer doesn't have one, validates a provided appId with `GetApp`, and can list existing apps with `ListApps` (e.g. to recover from an app-limit error by reusing one).

### Operations

| Operation | Method | Body | Response |
|---|---|---|---|
| CreateApp | POST `/apps` | `{ "name": "string", "description": "string (optional)", "clientToken": "string (optional)" }` | `{ "app": App }` (status=ACTIVE) |
| GetApp | GET `/apps/{appId}` | — | `{ "app": App }` |
| ListApps | GET `/apps` | — | `{ "apps": App[], "nextToken"? }` |
| UpdateApp | PUT `/apps/{appId}` | `{ "name"?, "description"? }` | `{ "app": App }` |
| DeleteApp | DELETE `/apps/{appId}` | — | `{ "appId", "status" }` |

- **`clientToken`** on `CreateApp` (and on CreateMetric, CreatePlan and CreateOneTimePrice) is an idempotency token. The AWS CLI fills one in for each run of the command, so its own retries of that one call never create a second resource; running the command again sends a new token and can. After an uncertain failure, read back before creating again; on a `409`, follow Phase 5 §5. There is no `appKey`.

### App Response

```json
{
  "appId": "UUID",
  "name": "string",
  "description": "string",
  "status": "ACTIVE | DELETED",
  "createdAt": "ISO-8601",
  "arn": "arn:aws:appmonetization:us-east-2:{accountId}:apps/{appId}"
}
```

- The AWS CLI prints only the members the service model defines, so a response carries exactly these.
- **GetApp** returning `404` means the appId doesn't exist under these credentials/region — surface it, don't silently create a new app.
- **ListApps** returns every app the calling credentials own in the account/region. It has exactly three sanctioned uses: (1) recovering from a `ServiceQuotaExceededException` with `quotaCode` `L-6B19F54D` (apps per account) at CreateApp, (2) the seller-registration check in Phase 5 §7, which reads `get-app-payment-registration` on the developer's other apps so it never creates a second registration, and (3) the read-back `configure_plans.py` makes after a `CreateApp` whose outcome is unknown (a 5xx, a transport failure, or a success with no id), which matches only the exact name it just sent on an app created during that call. It is **never** a way to resolve or discover the appId for this run: do not call it to find "this app", and never adopt an app because its name matches — the appId comes only from the app's own config or the developer (Phase 5 §3 Step A). Paginate with `nextToken` if present.
- Match apps by **appId only**, never by name, and never DISCOVER one by name — two apps (often different developers') can share a name, so a name match binds you to the wrong app's live money config.
- **DeleteApp** hard-deletes and is guarded: the app must be `ACTIVE` with no non-archived plans/metrics. It does not check for active subscribers — don't delete an app with live subscriptions.

## Plan Management

A plan is created by sending its **`PlanDefinition`** as `{ "definition": ... }`; the service **mints the `planId`** and returns it (the request body carries no plan code). There is no per-plan status, version, or sort order — a plan is simply its definition, and whether it is live is governed by the app-level publish step (`PublishDraft`, see the hard rule above).

### PlanDefinition (the `definition`)

```json
{
  "name": "string (1-128 chars, required) — the plan display name",
  "description": "string (optional) - shown to buyers on the hosted pricing page",
  "subscriptionPrice": {
    "currencyCode": "USD",
    "amount": "decimal string (e.g. \"9.99\") — dollars, NOT cents"
  },
  "billingCycle": "MONTHLY | ANNUAL",
  "includedQuotas": {
    "<metricId>": {
      "// NOTE": "each value is an AppQuotaConfig UNION — exactly ONE of flat or tiered is set",

      "flat": {
        "includedQuantity": "long — units included before over-quota handling applies",
        "overagePolicy": "NO_OVERAGE_THROTTLE | APPLY_FIXED_OVERAGE (optional; default NO_OVERAGE_THROTTLE = block)",
        "overagePrice": { "currencyCode": "USD", "amount": "decimal string (e.g. \"0.03\")" }
      },

      "// OR (mutually exclusive with flat)": "a first-class TIERED-PRICED grant",
      "tiered": {
        "includedQuantity": "long — FREE allowance, separable from the price ladder; may be 0 (tier-priced from the first unit)",
        "tieredPrice": {
          "semantics": "GRADUATED | VOLUME",
          "tiers": [
            { "firstUnit": "long", "lastUnit": "long (omit on the final band = unbounded top)", "unitPrice": { "currencyCode": "USD", "amount": "decimal string" } }
          ]
        }
      }
    }
  }
}
```

**Rules:**

- **`subscriptionPrice` is a single `Price`** — one flat recurring base fee. `amount` is a **decimal-dollar string** (`"9.99"`), **not** integer cents. Convert from cents by moving the decimal point two places left.
- **Per-metric pricing/quotas live in `includedQuotas`**, keyed by the metric's **id** (`metricId`, as CreateMetric returned it; one entry per metric). Each value is an **`AppQuotaConfig` union — exactly one of `flat` or `tiered`** (never both; the union enforces the exclusivity at the type level, so there is no mode discriminator field):
  - **`flat`** (an `AppQuota`) — the common shape: `includedQuantity` (the quota) plus an **`overagePolicy`** for usage past it: `NO_OVERAGE_THROTTLE` (the default — **block**, entitlement returns `QUOTA_EXCEEDED`) or `APPLY_FIXED_OVERAGE` (**charge** one flat per-unit rate via `overagePrice`). A `NO_OVERAGE_THROTTLE` quota is checked against a usage count that can lag by about 20 seconds, so a user who acts several times within about 20 seconds near the limit can go a few units past it; those units are not charged. If an action must never pass its limit, check usage in your app as well.
  - **`tiered`** (an `AppTieredQuota`) — **first-class tiered pricing**: the metric's *price itself* is a tier ladder (`tieredPrice.tiers[]`, `GRADUATED` or `VOLUME` semantics, bands contiguous from the first charged unit with the final band omitting `lastUnit`). Here `includedQuantity` is a **free allowance that is separable from the price** and **may be `0`** (the metric is tier-priced from the very first unit). A `tiered` grant carries **no** `overagePolicy`/`overagePrice` — it is priced by its ladder.
  - All money amounts (`overagePrice.amount`, every `tieredPrice.tiers[].unitPrice.amount`) are **decimal-dollar strings**, never cents. Usage, flat-overage, first-class-tiered, hybrid and multi-metric shapes are all expressed through `includedQuotas` — there is **no `prices[]` array, no `usageBasedConfig`/`unitAmount`, no top-level `currency`, and no `capabilities`/`capabilityMode`** on a plan.
- **`billingCycle`** is `MONTHLY` or `ANNUAL`. It is the same `BillingCycle` enum subscriptions and the plan-change quote use, which also has `ONE_TIME`; a plan does **not** take `ONE_TIME` (rejected with `ValidationException` / 400). A one-time (non-recurring) charge is **not** a plan at all — it is a separate seller-authored **one-time price** resource (see "One-Time Prices" below), bought at runtime through one-time checkout rather than a subscription.
- **The default plan is server-computed at publish** — the plan whose every price is zero (a `"0.00"` subscription fee and no overage price and no tier band above $0.00); the request carries no client-set default field.
- **Plan order comes from price; a plan carries no upgrade or downgrade list and no `sortOrder`.** Within one billing cycle, moving to a pricier plan is an upgrade (applies at once, prorated) and moving to a cheaper one is a downgrade (applies at the end of the paid period). A buyer can also move between billing cycles: monthly to annual is always an upgrade that applies at once, prorated (the unused part of the month is credited against the annual fee); annual to monthly is always a downgrade that applies at the end of the paid year. `configure_plans.py` refuses a spec plan that still carries `eligibleUpgradePlanIds` or `eligibleDowngradePlanIds`, before any write.
- **The response's `planId` is the server-minted plan id.** The skill keeps its own client plan code — `^[a-zA-Z][a-zA-Z0-9_]{0,63}$` (starts with a letter, no hyphens) — only to key the plan in a `configure_plans.py` spec and its `planIds` report; it is not sent in the request.

### Operations

| Operation | Method | Body | Response |
|---|---|---|---|
| CreatePlan | POST `/apps/{appId}/plans` | `{ "definition": PlanDefinition, "clientToken"?, "tags"? }` (the service mints `planId`) | Plan |
| UpdatePlan | PUT `/apps/{appId}/plans/{planId}` | `{ "definition": PlanDefinition }` | Plan |
| ArchivePlan | POST `/apps/{appId}/plans/{planId}/archive` | `{}` | `{ "appId", "planId" }` |
| GetPlan | GET `/apps/{appId}/plans/{planId}?scope=live&stage=DRAFT` | — | Plan |
| ListPlans | GET `/apps/{appId}/plans?scope=live&stage=DRAFT` | — | `{ "plans": Plan[], "nextToken"? }` |

> **Publishing is `PublishDraft`, an app-level atomic op.** Making an app's draft plans and metrics live is a single call -- `PublishDraft` (`POST /apps/{appId}/publish`, no body) -- which publishes the whole draft (all plans and metrics) atomically to live. There is no per-plan or per-metric publish operation, and no archive-to-publish. A priced plan is refused with a `ConflictException` until the app's seller registration is `ACTIVE`; a free-only draft publishes without it. The Configure phase authors drafts only; publishing is the separate `/aws-app-monetization live` / `publish` step (see `references/sandbox-mode.md` section 5) or the developer's console Publish.
>
> **`CreatePlan` optional fields:** `clientToken` (idempotency) and `tags` (resource tags). There is no `metadata` member: the AWS CLI refuses one before sending.

### Plan Response

```json
{
  "appId": "string",
  "planId": "code — the server-minted plan id",
  "definition": PlanDefinition,
  "stage": "DRAFT | PUBLISHED",
  "createdAt": "ISO-8601",
  "updatedAt": "ISO-8601",
  "arn": "string"
}
```

- The Plan entity carries **no top-level `name`, `status`, `version`, `sortOrder`, or `defaultPlan`** — these have been removed. Read everything from **`plan.definition.*`**: the display name is `plan.definition.name`.

## One-Time Prices (usage packs — non-recurring purchases)

A **one-time price** (a *usage pack*) is a seller-authored, non-subscription product: a buyer pays **once** and receives prepaid capacity for one metric. It is a first-class control-plane resource alongside plans and metrics — authored the same signed-REST way (Phase 5), published by the same app-level `PublishDraft` (drafts until then), and **bought at runtime** through the SDK's `createOneTimeCheckoutSession` (see `references/sdk-reference.md`). It is distinct from a plan: a plan is a recurring subscription (`billingCycle`), a one-time price charges once and grants `capacity` units of one metric, `metricId`.

Its identity — `oneTimePriceId` — is **server-minted** (like `planId`; the caller does not supply it), matching `^[A-Za-z0-9_-]+$` (1–64 chars). The minted `oneTimePriceId` is returned on create and used as the resource id in later reads/updates/deletes.

### OneTimePriceDefinition (the `definition`)

```json
{
  "name": "string (1-128, required) — the pack display name buyers see",
  "price": {
    "currencyCode": "USD",
    "amount": "decimal string (e.g. \"4.99\") — dollars, NOT cents — the one-time charge"
  },
  "metricId": "string (required) - the metric this pack adds capacity to (its Metric.metricId)",
  "capacity": "long (required) - prepaid units of that metric granted per pack"
}
```

- **`price.amount` is a decimal-dollar string** (`"4.99"`), never cents — same money rule as a plan.
- **A pack grants exactly one metric.** `metricId` must be the id of a metric that already exists (created or adopted). To top up two metrics, author two packs.

### Operations

| Operation | Method | Body | Response |
|---|---|---|---|
| CreateOneTimePrice | POST `/apps/{appId}/one-time-price` | `{ "definition": OneTimePriceDefinition, "clientToken"? }` | `{ "oneTimePrice": OneTimePrice }` |
| GetOneTimePrice | GET `/apps/{appId}/one-time-price/{oneTimePriceId}?scope=live&stage=DRAFT` | — | `{ "oneTimePrice": OneTimePrice }` |
| ListOneTimePrices | GET `/apps/{appId}/one-time-price?scope=live&stage=DRAFT` | — (paginated `maxResults`/`nextToken`) | `{ "oneTimePrices": OneTimePrice[], "nextToken"? }` |
| UpdateOneTimePrice | PUT `/apps/{appId}/one-time-price/{oneTimePriceId}` | `{ "definition": OneTimePriceDefinition, "clientToken"? }` | `{ "oneTimePrice": OneTimePrice }` |
| DeleteOneTimePrice | DELETE `/apps/{appId}/one-time-price/{oneTimePriceId}` | — | 200 (empty) |

- The **author** ops (CreateOneTimePrice, UpdateOneTimePrice, DeleteOneTimePrice) take **no `scope` selector** -- authoring always addresses the live app (the sandbox's packs are materialized from the draft, like plans). The **reads** (GetOneTimePrice, ListOneTimePrices) are definition reads, so they carry `scope` and `stage` like the plan/metric reads: `scope=live&stage=DRAFT` reads the authored draft (`scope=live` alone reads the published offering). A pack is a **DRAFT** until the app-level `PublishDraft` promotes it; there is no per-pack publish.
- A one-time price with a positive `price` makes the app a **paid** offering for seller-registration purposes — the same `PublishDraft` gate that blocks a paid plan without an `ACTIVE` seller registration applies.

### OneTimePrice (response projection)

```json
{
  "arn": "string (optional) — arn:...:apps/{appId}/one-time-price/{oneTimePriceId}",
  "appId": "string",
  "oneTimePriceId": "string — the server-minted id",
  "definition": OneTimePriceDefinition
}
```

## Metering Configuration

A metric is addressed by its **`metricId`**, which the service mints on CreateMetric (32 lowercase hex). The request body carries **no** `metricCode` — the skill keeps a `metricCode` only as its own stable key, to key a plan's quotas and to match the metric on read-back; it is not a wire field. Take the id from the response (`metric.metricId`, or `metric.metricCode` on a build that echoes one). Never use the `arn` as the id. Reads, edits and archive address the metric by that id.

### CreateMetric Request

```json
{
  "name": "string (1-128, alphanumeric + underscore + hyphen + space)",
  "description": "string (max 512)",
  "eventType": "string (pattern ^[a-z][a-z0-9_]*$, length 1-64) — the putEvent eventType this metric aggregates",
  "unitName": "string (pattern ^[a-z][a-z0-9_]*$, length 1-64)",
  "definition": {
    "filters": [{ "field": "string", "operator": "EQUALS|NOT_EQUALS|IN|NOT_IN", "values": ["string"] }],
    "function": "SUM | COUNT | MAX",
    "functionField": "string (required if function=SUM or MAX)",
    "groupBy": [],                                  // 0-5 event fields; the skill and console send []
    "period": "MONTHLY"
  }
}
```

> **The returned id (`metricId`, or `metricCode` on a build that returns one) is the metric's identity** — it is the key `includedQuotas` references from a plan's `PlanDefinition`. `period` has one value, `MONTHLY`: a metric's totals reset with the plan's billing period.

### Operations

| Operation | Method | Body | Response |
|---|---|---|---|
| CreateMetric | POST `/apps/{appId}/metrics` | CreateMetric body (plus optional `clientToken`, `tags`) | `{ "metric": Metric }` |
| GetMetric | GET `/apps/{appId}/metrics/{metricId}?scope=live&stage=DRAFT` | — | `{ "metric": Metric }` |
| UpdateMetric | PUT `/apps/{appId}/metrics/{metricId}` | CreateMetric body | `{ "metric": Metric }` (name/desc/unitName editable; `definition` immutable once the metric is live) |
| ArchiveMetric | POST `/apps/{appId}/metrics/{metricId}/archive` | `{}` | `{ "metric": Metric }` |
| ListMetrics | GET `/apps/{appId}/metrics?scope=live&stage=DRAFT` | — | `{ "metrics": Metric[], "nextToken"? }` |

> There is **no `PublishMetric`** -- making a metric live is the app-level `PublishDraft` step (see the hard rule above; it publishes all plans and metrics atomically), not a per-metric op. `ArchiveMetric` is addressed by `{metricId}`.

### Metric Response

```json
{
  "appId": "string",
  "metricId": "string — the metric's id (the service mints it; a build that returns metricCode instead is tolerated)",
  "arn": "string — the metric's ARN (not an id; do not address the metric by it)",
  "name": "string",
  "description": "string",
  "eventType": "string",
  "unitName": "string",
  "definition": MetricDefinition,
  "createdAt": "ISO-8601",
  "updatedAt": "ISO-8601"
}
```

- The Metric entity carries **no `status`, `sqlRepresentation`, `version`, `publishedAt`, or `archivedAt`** — these have been removed. The id is `metricId` (or `metricCode` on a build that returns one). `MetricDefinition` is unchanged (filters / function / functionField / groupBy / period).

## App Payment Registration (seller onboarding)

Before funds from a paid subscription can **settle** to the developer, they must be registered as a merchant and complete onboarding. This is a one-time, app-level (control-plane) setup — distinct from an end user subscribing. Registration governs **publishing paid plans and settlement**: a priced plan can't be published to live, and a live paid checkout is refused, until this app's registration is `ACTIVE`. Sandbox checkout doesn't need it. Registration status is one of:

- **`PENDING`** — the registration link is created but the developer hasn't completed KYB/onboarding yet. Funds don't settle until they finish.
- **`ACTIVE`** — onboarding is complete; funds settle to the developer.
- **`FAILED`** — the registration failed; the developer must take action (re-register / fix details). Surface this so they fix it.

Reaching `ACTIVE` is what enables publishing paid plans and settlement.

`CreateAppPaymentRegistration` submits the developer's business/tax details and returns a **hosted onboarding URL**. The developer opens that URL and completes payment onboarding with the payment provider (identity/bank verification); the registration only flips to `ACTIVE` after they finish. The agent can create the registration and hand over the URL, but a human has to complete the hosted form — it can't be automated.

### Operations

| Operation | Method | Body | Response |
|---|---|---|---|
| CreateAppPaymentRegistration | POST `/apps/{appId}/payment?scope=live` | CreateAppPaymentRegistration body | `{ "registrationUrl", "expiresAt" }` (201) |
| GetAppPaymentRegistration | GET `/apps/{appId}/payment?scope=live` | — | `{ "appPaymentRegistration": AppPaymentRegistration }` |
| UpdateAppPaymentRegistration | PATCH `/apps/{appId}/payment?scope=live` | partial CreateAppPaymentRegistration body (an edit), or `{ "paymentRegistrationId" }` alone (a link) | `{ "appPaymentRegistration": AppPaymentRegistration }` |

### CreateAppPaymentRegistration Request

```json
{
  "legalName": "string (required for a new registration, 1-255) — the developer/business legal name",
  "developerAddress": {
    "street1": "string (required, 1-255)",
    "street2": "string (optional, 1-255)",
    "city": "string (required, 1-100)",
    "state": "string (required)",
    "postalCode": "string (required)",
    "country": "ISO-3166 alpha-2 (required, e.g. 'US')"
  },
  "taxRegistrationNumber": "string — the main tax ID (KYC); required for REGISTERED_BUSINESS, optional for INDIVIDUAL",
  "businessType": "INDIVIDUAL | REGISTERED_BUSINESS (required for a new registration)",
  "email": "email — the seller's contact email for AWS communications; a new registration needs email or supportEmail (falls back to supportEmail)",
  "displayName": "string (optional, 1-255) — the name buyers see on invoices, if different from legalName",
  "supportEmail": "email (optional) — shown in the invoice footer",
  "supportPhone": "string (optional, 1-32) — shown on invoices",
  "invoiceLogo": "base64 PNG or JPEG, at most 100 KiB of image (optional, write-only) — send it in a separate PATCH via a body file; see Phase 5 §7 'The invoice logo'",
  "taxRegistrations": [
    { "countryCode": "ISO-3166 alpha-2 (required)", "state": "string (required for US and CA)", "collectionType": "string (required; derived, never asked: 'state_sales_tax' for US, 'standard' elsewhere)" }
  ],
  "returnUrl": "url (required) — where onboarding lands on success",
  "refreshUrl": "url (required) — where onboarding lands if the session expires",
  "clientToken": "idempotency token (optional)"
}
```

`registrationUrl` in the response is the hosted onboarding page the developer must open and complete; `expiresAt` is when that URL stops working. Hand it over once, right after the call, and never store or repeat it. On an app that already has a registration (including one just linked), Create creates nothing: sent with only `returnUrl` and `refreshUrl`, it issues a fresh link for **that app's own** payout account, resuming where the developer left off. Business details sent on such a call are not applied, except that a `developerAddress.country` different from the registration's creates a new registration and moves the app to it, so never send one there. In a stage whose service predates this, or for a registration that predates shared registrations (no `paymentRegistrationId`), the call returns `409 ConflictException` or a `400` for the missing legal fields: no fresh link is available for it.

### AppPaymentRegistration (GET / Update response)

```json
{
  "appId": "string",
  "status": "PENDING | ACTIVE | FAILED — this app's own payout status (each app has its own payment-provider account)",
  "paymentRegistrationId": "string (optional; [a-z0-9]{1,64}, opaque, never parse it) — the registration this app is bound to; absent for a registration that predates shared registrations",
  "paymentRegistrationStatus": "PENDING | ACTIVE | FAILED (present exactly when paymentRegistrationId is) — today the same value as status (this app's own); never read it as another app's status",
  "additionalAppEligibility": "ELIGIBLE | IDENTITY_PENDING | REGISTRATION_FAILED (present exactly when paymentRegistrationId is) — whether another app may link to this registration",
  "legalName": "string",
  "developerAddress": DeveloperAddress,
  "taxRegistrationNumber": "string (absent for an INDIVIDUAL without one)",
  "businessType": "INDIVIDUAL | REGISTERED_BUSINESS",
  "email": "email (optional)",
  "displayName": "string (optional)",
  "supportEmail": "email (optional)",
  "supportPhone": "string (optional)",
  "taxRegistrations": "[TaxRegistration] (optional)",
  "createdAt": "ISO-8601",
  "updatedAt": "ISO-8601"
}
```

- **Check status with `GetAppPaymentRegistration`** — `status` is this app's own: `ACTIVE` = onboarding complete, funds settle; `PENDING` = registration exists but KYB not finished (funds don't settle yet); `FAILED` = registration failed, developer must act; `404` = no registration at all. Status governs publishing paid plans and settlement; a live paid checkout is refused until this app's status is `ACTIVE` (sandbox checkout is not).
- **`UpdateAppPaymentRegistration` is PATCH semantics**: omitted top-level fields are left unchanged; supplying a sub-structure (e.g. `developerAddress`) replaces it entirely. Status is not settable through this operation. For an app bound to a registration, an edit applies to that registration and so to every app bound to it.
- **Linking an app to an existing registration** is `UpdateAppPaymentRegistration` on the app being linked, with a body of only `{ "paymentRegistrationId": "<id read from an app already bound to it>" }`. It creates no registration and asks no business details: the linked app shares the registration's legal entity and tax registrations. It does not share payouts: the linked app gets its own payment-provider account and starts `PENDING`, so get its onboarding link with Create on that app (above) right after the link. It can't be combined with legal-detail, contact, tax or invoice-preference members (`ValidationException`); send those in a separate PATCH after the link. Sending the id the app already holds succeeds without a change. The registration must be owned by the caller and in the same mode (`scope=live` to `scope=live`): another account's or an unknown id is `404`, a live/sandbox mismatch is `400` naming `paymentRegistrationId`. The linked app starts with the registration's display name, support email and support phone, and no logo.
- **`additionalAppEligibility`** governs a second or later app (a registration with no app can always take its first): `ELIGIBLE` = a further app may link, whatever the other apps' onboarding state; `IDENTITY_PENDING` = the registration can't be shared yet (a registration set up before sharing may stay single-app); `REGISTRATION_FAILED` = the first app's onboarding failed, so no app may link. Treat any other value like `IDENTITY_PENDING`. A refused link is `409 ConflictException` whose message ends with the same value in parentheses, e.g. `(IDENTITY_PENDING)`.
- **The invoice logo is write-only.** No response returns `invoiceLogo`; a `200` on the PATCH that carried it is the only confirmation. There is no tax-calculation setting: AWS calculates tax for every seller at GA.
- **`TaxRegistration` carries only `countryCode`, `state` and `collectionType` today.** A list sent on Create or Update replaces the stored list, so an update sends every entry being kept. There is no field yet for a per-registration tax ID, a county or city, or a registration type; those arrive with the Identity integration. Until this contract lists them, the Phase 5 §7 tax loop doesn't ask for them.
- These fields carry sensitive/KYC data (legal name, tax id, address, support phone) — handle them as the developer's private business information.

## Third-Party (non-AWS) Cost Management

A **third-party cost** is a seller-declared **flat MONTHLY** charge for a non-AWS dependency (e.g. Vercel, Stripe, Convex) — no proration, no usage scaling, no per-user attribution. It stands until the developer updates or removes it. Currency is **USD-only** today. The skill writes these once at config time (Phase 5 §6b); they are **not** a runtime/SDK call and are never wired into the app.

### Operations

| Operation | Method | Body | Response |
|---|---|---|---|
| PutThirdPartyCost | POST `/apps/{appId}/third-party-cost` (200) | `{ "costId"?, "label", "amount", "frequency"?, "currency"?, "description"?, "effectiveFrom"?, "effectiveTo"?, "clientToken"? }` | `{ "item": ThirdPartyCostItem }` |
| GetThirdPartyCost | GET `/apps/{appId}/third-party-cost/{costId}` (200) | — | `{ "item": ThirdPartyCostItem }` |
| ListThirdPartyCosts | GET `/apps/{appId}/third-party-cost` (200) | — (paginated `maxResults`/`nextToken`) | `{ "items": ThirdPartyCostItem[], "nextToken"? }` |
| DeleteThirdPartyCost | DELETE `/apps/{appId}/third-party-cost/{costId}` (204) | — | 204 No Content |

- **`PutThirdPartyCost` is upsert:** omit `costId` to **create** a new cost; supply an existing `costId` to **update it in place**. Use the opaque `costId` returned by the API (`^[0-9a-z]{1,64}$`) for updates and deletes. Labels need not be unique: when matching by trimmed, case-insensitive label returns multiple costs, ask the developer which `costId` to use (see Phase 5's third-party cost section).
- **`amount` is a decimal-dollar string** (e.g. `"12.50"`), not cents, charged once per `frequency`. `frequency` defaults to `MONTHLY`, the only value today. `label` is 1–128 chars; `description` is optional (maximum 512 character). `currency` defaults to `USD` when omitted (only USD supported today).
- **`effectiveFrom` / `effectiveTo` are optional `YYYY-MM` months** (`effectiveFrom` must not be after `effectiveTo`). They are stored and echoed on the item, but no cost total applies them yet, so they do not change the margin; the skill does not set them.
- **`ListThirdPartyCosts` returns no total** — the response is just `{ items, nextToken }` (no `totalMonthlyCost`, `appId`, or response-level `currency`). Compute a total by **summing the items' `amount` client-side in integer cents** across all pages (no proration).

### ThirdPartyCostItem

```json
{
  "appId": "string",
  "costId": "string — server-assigned opaque id (^[0-9a-z]{1,64}$)",
  "label": "string (1-128) — human-readable, e.g. \"Anthropic API\"",
  "amount": "decimal string (e.g. \"1200.00\") — dollars per frequency, NOT cents",
  "frequency": "MONTHLY",
  "currency": "USD",
  "description": "string (optional, ≤512)",
  "effectiveFrom": "YYYY-MM (optional)",
  "effectiveTo": "YYYY-MM (optional)",
  "createdAt": "ISO-8601",
  "updatedAt": "ISO-8601"
}
```

## Infrastructure Cost Tracking (optional)

| Operation | Method | Body |
|---|---|---|
| UpdateCostTrackingConfiguration | PUT `/apps/{appId}/cost-tracking` | `{ configuration: { enabled: { crossAccountRoleArn, accountId, externalId, resourceArns? } } }` |

Optionally lets AWS App Monetization read the app's AWS infrastructure spend via a cross-account role, for margin reporting. Not required for plans, metrics, metering, entitlement, or subscriptions — the skill estimates cost via the AWS MCP Server (Phase 2), not this API. The infrastructure-cost **read** is an analytics endpoint (see below).

## Analytics (reads — POST)

Analytics reads (formerly a mix of list operations and `GET` summaries) are now unified as **POST** operations under `/apps/{appId}/analytics/`:

| Operation | Method |
|---|---|
| Subscription analytics | POST `/apps/{appId}/analytics/subscription` |
| Usage analytics | POST `/apps/{appId}/analytics/usage` |
| Revenue analytics | POST `/apps/{appId}/analytics/revenue` |
| Infrastructure-cost analytics | POST `/apps/{appId}/analytics/infra-cost` |

- **Each operation has its own dimension enum** for its optional `groupBy` (one value) and `filterBy` (a map from that enum to allowed values): subscription `STATUS` (default) / `PLAN`; usage `METRIC` (default) / `USER` / `TIME`; revenue `PLAN`; infra cost `SERVICE` (default) / `USER` / `TIME`. With `groupBy: TIME` each group is one UTC day; there is no granularity to choose. Grouping usage by `USER` also requires a `USER` filter.
- **Usage and infra cost take a required window `startedAt` / `endedAt`** (timestamps; `startedAt` inclusive, `endedAt` exclusive; at most 720 hours; `endedAt` not in the future). Infra cost also requires `costType` (`ESTIMATE` | `ACTUAL`). Revenue takes an optional `period` (`YYYY-MM`, default the current month); each revenue group carries `subscriptionRevenue`, `usageRevenue`, and `totalRevenue`. Infra-cost groups are `{ key, cost }`.
- There is no combined analytics-summary operation; call the four operations separately.
- Each analytics read takes a `scope` query param (`live` or `sandbox`) like the other reads: the SDK sends the client's scope, so an HTTP-direct caller must send it (a missing `scope` is 400 on a newer build). Analytics reads take no `stage`.
- The SDK's infrastructure-cost read is **`getAppInfraCostSummary`** (renamed from `getAppCostSummary`) and is backed by `POST /apps/{appId}/analytics/infra-cost`.
- The old `ListAppCosts*` / `List*Usage` list operations and `GET /collector-config` have been **removed** — use the POST analytics endpoints above.

## Runtime operations (made by the SDK — see `references/sdk-reference.md`)

The operations an integrated app performs at runtime — **usage/service-event ingestion, entitlement checks, checkout/subscribe, reading/cancelling a subscription, and analytics reads** — are invoked through the AWS App Monetization SDK, not signed directly by this skill. Their method signatures and wire shapes are in `references/sdk-reference.md`. In brief:

- **Subscribing is payment-first**: the app calls `createSubscriptionCheckoutSession(userId, planId, { returnUrl, refreshUrl })`; the response is `{ outcome: CheckoutOutcome }` — a union of `paymentRequired` (redirect to the checkout URL), `paymentNotRequired` (the change applied immediately), or `planSelectionRequired` (redirect to the hosted pricing page). There is no direct "write a subscription" call from the app. `returnUrl` must not carry `checkout=`. In sandbox (test-mode) checkout the backend strips app-supplied `checkout`, `checkoutSessionId` and `processorSessionId` params and adds `checkout=success|incomplete&processorSessionId=<id>` (before any `#fragment`); in live mode the buyer returns to `returnUrl` unchanged, and a cancelled live checkout can too. `checkout=incomplete` is a failed or abandoned checkout; otherwise the URL proves nothing, so confirm with `getSubscription` (current `planId` equals the plan checked out for) before showing success.
- **One-time purchases** go through `createOneTimeCheckoutSession(userId, { items })` (a cart of `items[]`) at `POST /apps/{appId}/users/{userId}/one-time-checkout-sessions`. Sandbox (test-mode) one-time returns carry `checkout=success|processing` (show at most a neutral "processing" state); live returns carry no marker. Confirm with `checkEntitlement`, never the URL.
- **`cancelSubscription`** returns a `CancelSubscriptionResult` — detect a scheduled cancellation via **`cancellationEffectiveAt`** (not by `planId == null`). `getSubscription` reads current state (+ any `pendingChange`).
- **Metering** is `PutEvent` (discrete; `meter` in `lib/monetize.ts`) and `PutAwsServiceEvent` (AWS service usage; `reportAwsCall`); `eventType` must equal a published metric's `eventType`.
- **Entitlement** is `checkEntitlement(userId, eventType, quantity = 1)` → `{ decision: 'ALLOW' | 'DENY', reason: { category, code }, ... }`; a user with no subscription resolves to `DENY` with `reason.code` `NO_SUBSCRIPTION`.

The IAM **actions** these need at runtime are in the policy below (Phase 5 §8 presents them).

## IAM Actions

The IAM action name matches the operation name (e.g. `PutEvent` → `appmonetization:PutEvent`). App operations act on the app resource (ARN below), but the runtime policy's `Resource` is `*` for now: the service does not yet authorize on the app ARN, so an ARN-scoped grant is denied (Phase 5 §9). `GetPlanRecommendation` is account-scoped: it runs before any app exists, so its `Resource` is `*`.

**Recommendation time — Phase 3 signs this with the developer's credentials, before any app exists:**

| Action | Resource |
|---|---|
| `appmonetization:GetPlanRecommendation` | `*` |

The developer's identity must be allowed it explicitly; without it the call returns HTTP 403 `AccessDeniedException` and `recommend.py` prints this statement to add to that identity's IAM policy:

```json
{ "Effect": "Allow", "Action": "appmonetization:GetPlanRecommendation", "Resource": "*" }
```

**Configuration-time — the skill signs these in Phase 5:**

| Action |
|---|
| `appmonetization:CreateApp`, `appmonetization:GetApp`, `appmonetization:ListApps`, `appmonetization:UpdateApp`, `appmonetization:DeleteApp` |
| `appmonetization:CreatePlan`, `appmonetization:UpdatePlan`, `appmonetization:GetPlan`, `appmonetization:ListPlans` |
| `appmonetization:CreateOneTimePrice`, `appmonetization:UpdateOneTimePrice`, `appmonetization:GetOneTimePrice`, `appmonetization:ListOneTimePrices`, `appmonetization:DeleteOneTimePrice` |
| `appmonetization:CreateMetric`, `appmonetization:UpdateMetric`, `appmonetization:ArchiveMetric`, `appmonetization:GetMetric`, `appmonetization:ListMetrics` |
| `appmonetization:CreateAppPaymentRegistration`, `appmonetization:GetAppPaymentRegistration`, `appmonetization:UpdateAppPaymentRegistration` |
| `appmonetization:ListSubscriptions` (the Phase 5 preflight subscriptions read) |
| `appmonetization:PutThirdPartyCost`, `appmonetization:GetThirdPartyCost`, `appmonetization:ListThirdPartyCosts`, `appmonetization:DeleteThirdPartyCost` |

> Publish is developer-owned (app-level) and out of skill scope — the skill's Phase 5 policy does **not** include any publish/archive-to-publish plan/metric action.

**Cost check, edit path only — Phase 2 reads this with the developer's credentials:**

| Action | Used by |
|---|---|
| `appmonetization:GetAppInfraCostSummary` | the attributed per-app AWS cost of an app that is already deployed with cost tracking on (Phase 2 §0, "Current Actual Spend"); never called by the integrated app, so it is not in the runtime policy |

**Runtime — the integrated app's execution role needs these (Phase 6 code calls them via the SDK):**

| Action | Used by |
|---|---|
| `appmonetization:PutEvent` | usage metering (`meter`) |
| `appmonetization:PutAwsServiceEvent` | AWS-service metering (`reportAwsCall`) |
| `appmonetization:GetEntitlementDecision` | entitlement checks (`checkEntitlement`) |
| `appmonetization:ListPlans` | called only by the optional developer dashboard (`ListPlansCommand` through `monetization()`, phase-6 §4.9); the hosted pricing page needs no app call. It is in the base runtime policy (`configureOutput.iamPolicy`, Phase 5 §9) for every app, so injecting the dashboard adds nothing for it |
| `appmonetization:ListSubscriptions` | at runtime, the optional developer dashboard only (`ListSubscriptionsCommand` through `monetization()`, phase-6 §4.9); not in the base runtime policy (`configureOutput.iamPolicy`), so add it to the app's role only when the dashboard is injected. The developer's identity needs it regardless, for the Phase 5 preflight (Configuration-time above) |
| `appmonetization:CreateSubscriptionCheckoutSession` | subscribe / change plan (payment-first checkout) |
| `appmonetization:CreateOneTimeCheckoutSession` | one-time purchases (cart checkout) |
| `appmonetization:CreateBillingPortalSession` | customer billing portal (`createBillingPortalSession`) |
| `appmonetization:CancelSubscription` | cancel a subscription |
| `appmonetization:GetSubscription` | read current subscription |

Resource ARN: `arn:aws:appmonetization:{region}:{accountId}:apps/{appId}` (plural `apps/`; current service builds reject the legacy singular `app/` form) -- the `{region}` is `us-east-2`, the control-plane region (Phase 5 §1), never the app's own `AWS_REGION`. The runtime policy uses `Resource: "*"` until the service authorizes on this ARN (Phase 5 §9); scope it to the app ARNs then.

> The IAM action prefix and ARN segment are `appmonetization`.

## GetPlanRecommendation (Recommendation API)

Phase 3 stage 3.3 calls this operation through `scripts/recommend.py` with the developer-reviewed `inputs.json` and receives the recommendation (rendered text and JSON) and the plans it evaluated, all describing the same menu. Repeating a request gives the same answer unless the service has been updated in between, so a retry is safe. If the API is unavailable, the call fails and Phase 3 fails closed (offer a retry, never price by hand).

| Operation | Method | Body | Response |
|---|---|---|---|
| GetPlanRecommendation | POST `/plan-recommendation` (200) | GetPlanRecommendationRequest (request v2, below) | GetPlanRecommendationResponse |

Sent with the AWS CLI like every control-plane call (`aws appmonetization get-plan-recommendation --region us-east-2`). `recommend.py` builds the request from `inputs.json` as follows (the `context.*` members are where each input came from and the notes: they change no price, plan, verdict or confidence label, only the wording of the summary and details); a `null` field is left out (the default applies). Required: `segment`, `appType`, `actions`; otherwise the API names the missing field. A Price is `{ "currencyCode": "USD", "amount": "19.00" }` (decimal-dollar string, at least two places).

**Request and response shapes (flat names, grouped request).** The request groups related members into one-level groups (`costs`, `alternatives`, `market`, `planOptions`, `context`), and takes the cost of doing it by hand in dollars per month. `recommend.py` first maps `inputs.json` to the flat member names (the `inputs.json` table below), then sends the grouped request built from them (the table below):

- Response: it always returns `summary` and `details`. The response is grouped too (a top-level `costs` object); `recommend.py` moves its members back to the flat names before saving `.monetize/recommendation.json`, so `recommendation.json`, `plans.spec.json` and every phase doc use the flat names.
- Errors: the AWS CLI prints the error code and message. A message may name a grouped path (`costs.source`, `alternatives.comparables[0].url`); the tables here map each to its flat name and the `inputs.json` field.

| Flat request member | Grouped request member | Conversion (grouped body) |
|---|---|---|
| `costSource`, `fixedMonthlyCost`, `margins` | `costs.source`, `costs.fixedMonthlyCost`, `costs.margins` | — |
| `costComplete`, `context.nonAwsCostsConfirmed` | `costs.unknown` (0-10 names, 1-100 characters each) | `cost_complete` true: `[]` when `non_aws_costs_confirmed` is true, else left out (complete, unconfirmed). `cost_complete` false, or left out while costs are checked (the flat API reads that as incomplete): one item: "AWS rates (cost check not run yet)" when `cost_source` is `estimate` (the cost check has not run, so the AWS rates are the unknown, not the developer's non-AWS answer), otherwise "other costs not counted yet" (the `non_aws_costs_note` is not used: it names costs already counted). Left out when `cost_complete` is left out and no cost check ran (`NONE`) |
| `comparablesOptIn`, `comparables` | `alternatives.comparablesOptIn`, `alternatives.comparables` | `comparablesOptIn`: true → `OPTED_IN`, false → `OPTED_OUT` (the grouped member is an enum); `comparables` as given. `recommend.py` refuses any other `comparables_opt_in` value before sending |
| `outsideOptions[]`: `name`, `effortHours`, `quality`, `features` | `alternatives.outsideOptions[]`: `name`, `monthlyCost`, `quality`, `features` | `monthlyCost` = `effort_hrs` × `hourly_rate` (dollars per month by hand), or `monthly_cost` as given (no rate needed; the only form an experiential app can send). The grouped body sends only that cost, so the API never sees the rate; `recommend.py` refuses an `hourly_rate` outside 0.01-10000 (the flat API's range) that prices an outside option before sending |
| `actions[]`: `minutesSaved`, `moneySaved`, `valuePerUse`; `hourlyRate`, `valueShare` | the same | as given, no conversion. One of `minutes_saved`, `money_saved` or `prv` per action, on every action or on none; `recommend.py` refuses two on one action before sending. The API requires `hourlyRate` with `minutesSaved` and names it when it is missing. `hourlyRate` values time saved only: the grouped body carries it only when an action has `minutesSaved`. `valueShare` goes only when an action's value (`minutesSaved`, `moneySaved` or `valuePerUse`) is above 0, and then when an action has `minutesSaved` (0 counts) or an outside option costs something (its `monthlyCost` is above 0): the engine weighs each outside option's `monthlyCost` at the value share, while with no value above 0 it has no value estimate and counts an outside option in full. The API rejects either one otherwise; the flat body keeps both as given. Without `value_share` the engine uses its fallback share. With usable comparables the recommended price uses 0.5 instead, but `value_share` still sets the price from the app's value alone that the confidence and the texts compare with |
| `actions[].moneySaved` | the same | an endpoint that takes only the flat request has no `moneySaved`, so when an action has `money_saved` such an endpoint is not sent the flat body, and `recommend.py` says to use `minutes_saved` or `prv` for now |
| `context.minutesSavedBasis`, `context.valueShareBasis` | `context.valueBasis` (1-256 characters) | the two basis notes, joined by "; " when both are given |
| `expectedUsers`, `customerSegments` | `market.expectedUsers`, `market.customerTypes` | a customer type's `featureWeights` go only when a comparable or an outside option is scored by features (they weigh the features comparison); the API rejects them otherwise, and the flat body keeps them as given |
| `measuredConversion`: `payingUsers`, `users` | `market.measuredConversion`: `payingUsers`, `users` | — |
| `assumptionOverrides`: `CHECKOUT_DROP_OFF_FREE`, `_FLAT`, `_PER_USE`, `_TIERED` | `market.checkoutDropOff`: `freePlan`, `flat`, `perUse`, `tiered` | each override's value under its member; a member left out is the engine's benchmark. `VALUE_SPREAD` and `seed` have no grouped member: `recommend.py` refuses them before sending |
| `pricingModelPreference`, `planPrices` | `planOptions.` + the same name | — |
| `freeTier`, `maxTier`, `annualPlans`, `creditPacks` | `planOptions.freeTierInclusion`, `planOptions.maxTierInclusion`, `planOptions.annualPlanInclusion`, `planOptions.creditPackInclusion` | as given. The API rejects `freeTierInclusion`, `maxTierInclusion` or `annualPlanInclusion` INCLUDE with a PER_USE or PER_USE_SPLIT `pricingModelPreference` (no Free, Max or Annual plan on a per-use price), and `freeTierInclusion` INCLUDE with FLAT (a Free plan makes a flat price tiered; TIERED asks for one); `recommend.py` refuses the same choices with that `pricing_model_pref` (`free_tier`, `max_tier` or `annual_opt_in` true with `PER_USE` or `PER_USE_SPLIT`; `free_tier` true with `FLAT`) before sending, so the agent asks the developer which one they want |
| `features`: `ours`, `weights` | `features`: `appScores`, `weights` | `appScores` is the flat `ours`. The API takes `features` only when a comparable or an outside option is scored by `features`, so the grouped body carries it only then (the flat body keeps it as given) |
| `context.publishedPrice` | `planOptions.publishedPrice` | — (in `planOptions` because it can set the price: see `published_price` below) |
| `appName`, `segment`, `appType`, `actions` (`name`, `unit`, `unitCost`, `typicalMonthlyUsage`), `context` (`nonAwsCostsNote`, `expectedUsersBasis`, `usageSources`, `customerTypeDescriptions`) | the same, top level in both | — |
| `valueKind` (`PRODUCTIVITY` / `EXPERIENTIAL`) | `valueKind`, top level, right after `appType` | as is, when the flat body has it. The flat body has it only for an experiential app (`value_kind: "experiential"`), so both bodies carry `EXPERIENTIAL` then and neither carries it otherwise. The API rejects `EXPERIENTIAL` with any `minutesSaved`, `moneySaved`, `valuePerUse`, `hourlyRate` or `valueShare`; `recommend.py` refuses `value_kind: "experiential"` with any of them before sending |

The grouped request has 13 top-level members: `appName`, `segment`, `appType`, `valueKind`, `actions`, `hourlyRate`, `valueShare`, `features`, `costs`, `alternatives`, `market`, `planOptions` and `context`. Only `segment`, `appType` and `actions` are required.

| Flat response member | Grouped response member |
|---|---|
| `costStatus`, `costCoverStatus`, `costCover`, `breakEven`, `impliedMargin` | `costs.status`, `costs.coverStatus`, `costs.coverPrices`, `costs.breakEven`, `costs.impliedMargin` |
| `comparablesUsed`, `comparablesDropped` | `alternatives.` + the same name |
| `preferenceOutcome`, `freeTier`, `maxTier`, `evaluatedPlanPrices` | `planOptions.` + the same name; the grouped `maxTier` has no `profitGain` or `upgradeShare` |
| `modelComparison`, `frictionAlternative` | `analysis.` + the same name |
| `sensitivity`, `betterPrices` | none: the grouped response leaves them out |
| `closeCall`, `frictionSensitive` | `analysis.pricingModelCaveats` (a list, `[]` when none applies): `closeCall` is true when it has `CLOSE_CALL`, `frictionSensitive` when it has `CHECKOUT_DROP_OFF`; `recommendation.json` keeps the two flat members |
| `engineVersion`, `priorsVersion`, `seed`, `simulatedCustomers`, `populationDescription` | none: the grouped response has no `simulation` group. It has `recommendationVersion` instead (top level, before `summary`), an opaque id of the engine and benchmark data behind the answer, kept under that name in `recommendation.json` |
| shares (`modelComparison[].paidShare`, `evaluatedPlanPrices[].paidShare`), modeled margins (`modelComparison[].margin`, `impliedMargin`), modeled counts (`breakEven.*.payers`, `freeTier.freeUsers`) | the same members, shares and margins at 2 decimal places and counts as whole numbers (the flat response leaves them unrounded) |
| `summary`, `details` | the same, always returned |
| `pricingModel`, `recommendedPrice`, `recommendedPriceRange`, `unitPrices`, `plans`, `creditPacks`, `verdict`, `confidence`, `confidenceReason`, `basis` | the same, top level in both |

The flat mapping from `inputs.json` (the flat body; the grouped body is converted from it as in the table above):

| `inputs.json` field | Request member | Conversion |
|---|---|---|
| `app`, `segment` | `appName`, `segment` | — |
| `app_type`, `cost_source` | `appType`, `costSource` | upper case (`daily_workflow` → `DAILY_WORKFLOW`) |
| `value_kind` | `valueKind` | `experiential` → `EXPERIENTIAL`; `productivity` (the API default) is not sent |
| `actions[]`: `name`, `unit`, `unit_cost`, `typical_usage`, `minutes_saved`, `money_saved`, `prv` | `actions[]`: `name`, `unit`, `unitCost`, `typicalMonthlyUsage`, `minutesSaved`, `moneySaved`, `valuePerUse` | one value basis per action |
| `actions[].usage_source` | `context.usageSources` (action name → `ESTIMATE` / `MEASURED`) | upper case |
| `hourly_rate`, `value_share` | `hourlyRate`, `valueShare` | — |
| `minutes_saved_basis`, `value_share_basis`, `expected_users_basis` | `context.minutesSavedBasis`, `context.valueShareBasis`, `context.expectedUsersBasis` | — |
| `customer_segments[]`: `name`, `share`, `usage_multiplier`, `value_per_use_multiplier`, `usage_spread`, `feature_weights` | `customerSegments[]` (1-3): `name`, `share`, `usageMultiplier`, `valuePerUseMultiplier`, `usageSpread`, `featureWeights` | `usageSpread` upper case |
| `customer_segments[].who` | `context.customerTypeDescriptions` (customer type name → one line) | — |
| `features`: `ours`, `weights` | `features`: `ours`, `weights` | feature maps as given |
| `outside_options[]` (≤ 5): `name`, `effort_hrs` or `monthly_cost`, `quality`, `features` | `outsideOptions[]`: `name`, `effortHours` or `monthlyCost`, `quality`, `features` | `mechanism: "diy"` is implied and not sent; any other mechanism is refused; `recommend.py` refuses an entry with both `effort_hrs` and `monthly_cost` |
| `fixed_monthly_cost`, `cost_complete` | `fixedMonthlyCost`, `costComplete` | — |
| `non_aws_costs_note`, `non_aws_costs_confirmed` | `context.nonAwsCostsNote`, `context.nonAwsCostsConfirmed` | — |
| `expected_users`, `margins`, `comparables_opt_in` | `expectedUsers`, `margins`, `comparablesOptIn` | — |
| `comparables[]`: `name`, `url`, `mechanism`, `price`, `cap`, `quality`, `features` | `comparables[]`: the same names | `mechanism` upper case; `price` → Price |
| `comparables[]`: `included`, `overage` (paid_sub only: the plan's allowance in this app's unit, and the price per unit past it) | `comparables[]`: `includedUnits`, `overageRate` | numbers |
| `pricing_model_pref` | `pricingModelPreference` | — |
| `free_tier`, `max_tier`, `annual_opt_in`, `credit_pack` | `freeTier`, `maxTier`, `annualPlans`, `creditPacks` | true → `INCLUDE`, false → `EXCLUDE`, null → left out (the engine decides; an annual plan is added with a subscription, no credit pack) |
| `published_price` (`2.99`, dollars) | `context.publishedPrice` | → Price. Dollars, at most two decimals (`2.99` is $2.99, `299` is $299). Shown for comparison only, except when no action has a value basis and no comparables are used: then the API prices at it (raised to cost to serve at the lowest margin named) |
| `measured_conversion`: `paying_users`, `users` | `measuredConversion`: `payingUsers`, `users` | — |
| `plan_prices` (`{"Pro": 7.99}`, `{"Pay as you go": {"headshot_set": 29}}`) | `planPrices` (`[{ "planCode": "pro", "price": Price }]`, `[{ "planCode": "pay_as_you_go", "actionName": "headshot_set", "price": Price }]`) | plan name → `pro` / `max` / `pay_as_you_go`; `Pay as you go` takes one rate for every charged action (a pooled per-use recommendation only) or one action's rate (`{action: rate}`, one action per call; the other actions keep their recommended rates). Whole cents, per use at least 0.01. The API rejects a plan the recommendation does not have, and a `max` price at or below Pro's |
| `kept_prices` (same shape as `plan_prices`) | `planPrices` | skill-only name: the prices the developer keeps are sent as `planPrices`, and `recommend.py` writes `plans.spec.json` from the plans rebuilt at them (below). Never sent together with `plan_prices` |
| `prior_overrides`: `friction.free`, `friction.per_use`, `friction.tiered`, `friction.flat` | `assumptionOverrides` (≤ 5) `[{ "name", "value" }]`: `CHECKOUT_DROP_OFF_FREE`, `_PER_USE`, `_TIERED`, `_FLAT` | — |

`sources` is skill-only and not sent: who gave each answer. `recommend.py` sends `free_tier`, `max_tier`, `annual_opt_in` or `pricing_model_pref` only when `sources` marks it `"developer"`, because the API labels each one it receives "Your answer" (Phase 3 §1.1); an `inputs.json` with no `sources` at all (written before it existed) is sent as before. `plan_names` is skill-only and not sent (Phase 3 §2e: `recommend.py` shows the summary and details in those names and sets them as the display names in the Phase 5 spec; `plan_prices` / `kept_prices` may name a plan either way). `comparables[].listed_pricing` (a short summary of the vendor's listed price, "$72/year (annual only), 75 credits/day"; one plain-text line, checked before the run) is skill-only and not sent either: `recommend.py` adds it to the printed competitors table as a "Listed price (vendor page, unverified)" column after the app name, matched by name ("-" for a comparable without one), and `recommendation.json` keeps the API's text as returned. Any other field (including the v1 `value`, `diy`, `archetype_weights`, `actions[].weight`, `comparables[].overlap`, `team_size` / `team_size_basis` (there is no Team or per-seat plan), `diminishing` / `access_premium` at either level (set by `app_type` on the server)) has no member: `recommend.py` names it and sends nothing. Any other `prior_overrides` path (the seed and the value spread included) has no member: `recommend.py` names each and sends nothing. `customer_segments_basis`, `segment_confirmed`, `segment_hint`, `pricing_model_pref_confirmed` and `actions[].minutes_saved_low` / `minutes_saved_high` are accepted in `inputs.json` but not sent (`LOCAL_ONLY` in `recommend.py`): they change no price, plan, verdict or confidence label. The service words `segment` and `pricingModelPreference` as the developer's answers, so while either is still the agent's own proposal the agent says so (Phase 3 §2a, §1.1 "Access apps").

Response members the skill uses, by their flat names as saved in `recommendation.json` (the others, such as `pricingModel`, `verdict`, `recommendedPrice`, `breakEven`, `costCover` and `evaluatedPlanPrices`, carry the numbers `summary` and `details` render):

| Member | Meaning |
|---|---|
| `summary` | the rendered recommendation with its inputs table; print verbatim |
| `details` | the details block (Phase 3 §1.4); print verbatim, only when asked |
| `plans[]` | `{ planCode, name, billingCycle (MONTHLY \| ANNUAL), price, includedQuotas[{ actionName, includedQuantity, overagePolicy, overagePrice? }], upgradePlanCodes, downgradePlanCodes }`; `recommend.py` writes them to `.monetize/plans.spec.json` as PlanDefinitions for Phase 5 §4 (`billingCycle` MONTHLY \| ANNUAL as returned). The spec carries no upgrade or downgrade list: `upgradePlanCodes` / `downgradePlanCodes` are not written, because plan order comes from price and a buyer can move between monthly and annual (PlanDefinition rules above). Overage is uncapped: the spec carries no cap. An unlimited Pro or Max is `NO_OVERAGE_THROTTLE` with `includedQuantity` 1,000,000,000 (12,000,000,000 on the Annual plan), a number no customer reaches: no overage price and no cap |
| `creditPacks[]` | `{ name, actionName, quantity, price }`; written to `plans.spec.json` as `oneTimePrices` for Phase 5 §6a. Empty next to an unlimited Pro, even with `creditPacks` INCLUDE |
| `evaluatedPlanPrices[]` | one per `planPrices` item: `{ planCode, price, monthlyProfit, paidShare, verdict, plans[], creditPacks[] }`. `plans` and `creditPacks` are the recommended plans rebuilt at that price by the same rules (a Pro price sets Pro's overage, the Annual plan and the packs; a rate sets that action's rate and pack; the price itself is never changed), in the shape of the top-level ones. A Pro price is evaluated with Max as recommended, or re-priced or left out when Max would sit too close to it; a Max price with the request's Pro price, if any. With `kept_prices`, `recommend.py` writes `plans.spec.json` from the item for Max when Max is kept, else Pro, else Pay as you go. The summary's what-if line says when Max was re-priced or left out, and warns when a rate is below what one use costs or a Max price is below what its heaviest user costs |
| `costCoverStatus` | `MODELED` (the modeled price covers cost to serve), `COVERED` (the price was raised to cover cost and re-evaluated on the same customers), `ARITHMETIC` (no price covers cost; the shown price is the arithmetic break-even and the verdict is `NOT_MONETIZABLE`) or, on a grouped answer, `NOT_CHECKED` (costs were not checked, `costStatus` NOT_CHECKED: nothing is said about covering cost; a flat answer says `MODELED` there) |
| `recommendationVersion` (grouped) or `priorsVersion`, `engineVersion` (flat) | the engine and benchmark data the answer came from, for support; it changes when either changes |

Errors: `ValidationException` (400) has a `message` and a `fieldList` of `{ name, message }` naming each invalid request member (flat or grouped path, see above); fix that `inputs.json` field and call again. `ThrottlingException` (429) and `InternalServerException` (500): retry the call (it is safe); if it keeps failing, Phase 3 fails closed. Never price by hand.

Contract: the GetPlanRecommendation request and response above, flat (contractVersion 1) and grouped (contractVersion 2); the API accepts both.
