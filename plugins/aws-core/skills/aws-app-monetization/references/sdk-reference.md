# `lib/monetize.ts` Reference

## Contents

- [The file and its dependency](#the-file-and-its-dependency)
- [Configuration (environment)](#configuration-environment)
- [App identity: bare id, live ARN, or sandbox ARN](#app-identity-bare-id-live-arn-or-sandbox-arn)
- [Exports](#exports)
- [Hosted URLs and trusted origins](#hosted-urls-and-trusted-origins)
- [Delivery: one request per call](#delivery-one-request-per-call)
- [Errors](#errors)
- [Wire shapes](#wire-shapes)

This is the surface the skill generates JS/TS code against: the helper file the skill ships as [assets/monetize.ts](../assets/monetize.ts), copied verbatim into the app as `lib/monetize.ts` (phase-6 §4.1). Group its exports by what they do in the monetization flow: **metering** (report usage), **entitlement** (gate paid actions), **hosted pages** (pricing page and billing portal), and **subscriptions** (for an app that builds its own UI).

> **Publishing is developer-owned.** `lib/monetize.ts` has no publish or archive helper — making plans/metrics live (the app-level publish step) is the developer's action, not a runtime step.

## The file and its dependency

- **Dependency:** `@aws-sdk/client-appmonetization` (the AWS SDK for JavaScript v3 client for AWS App Monetization), and nothing else. Install it with `npm install --save-exact @aws-sdk/client-appmonetization`, so `package.json` records the exact version installed.
- **Runtime:** Node.js 24+, server-side only (it imports `node:fs` and `node:crypto`). Next.js 15+ App Router route handlers, Express, or any Node server. Never import it from browser code or from Next.js `middleware.ts`.
- **Credentials:** the client signs with the app's normal AWS credential chain (the execution role in production, the developer's profile locally). The role needs the runtime IAM actions from Phase 5 §9.
- **Lazy:** nothing is read or constructed until the first call, so importing it never throws during `next build`. The first call reads the configuration and builds one client for the process.
- **Do not edit the copy.** App code goes in the files that import it. The file's second line is a version marker (`// aws-app-monetization helper v1`); the Phase 6 preflight compares it with the skill's asset and offers to replace an outdated copy, since a fix to the asset reaches an app only that way.

## Configuration (environment)

Read from the process environment first; any key not already set is filled from `.env.monetization` in the process's working directory (`KEY=value` lines, `#` comments, optional `export`, optional quotes).

| Variable | Required | Meaning |
|---|---|---|
| `MONETIZATION_APP_ID` | yes | The app: a bare app id or its live ARN (live), or its sandbox ARN (sandbox). See below. |

**The region is fixed at `us-east-2`.** AWS App Monetization runs only in `us-east-2` today, so `lib/monetize.ts` exports `REGION = 'us-east-2'`, builds its client with `new AppMonetizationClient({ region: REGION })`, and lets the AWS SDK resolve the endpoint from it. There is no region or endpoint setting, and the app's own `AWS_REGION` (often set for Bedrock or S3 in another region) does not affect where these calls go. The deployed role can run in any region. A second region will ship as a new version of the helper (the version marker makes the skill offer it).

## App identity: bare id, live ARN, or sandbox ARN

`MONETIZATION_APP_ID` takes one identifier in three forms, and `lib/monetize.ts` derives which app -- and whether it is the sandbox -- from that single value (`parseAppIdentity`):

- Bare app id (e.g. `<your-app-id>`, 1-57 of `A-Z a-z 0-9 _ -`) -- the app's live data. The classic Phase 5 CreateApp form.
- Live app ARN -- `arn:{partition}:appmonetization:{region}:{account}:apps/{appId}`. The same live app, written in full. The legacy singular `app/{appId}` form is also accepted.
- Sandbox ARN -- the live ARN with `/sandbox` appended. Every metering, entitlement, and checkout call then runs against the app's sandbox -- fake money, isolated counters -- fully separate from the app's live usage, bills, and subscribers. Nothing else in the caller's code changes.

Each request carries the app id and a `scope` (`live` or `sandbox`) taken from that value. Two rules it enforces, failing closed (it throws rather than guessing):

- An ARN must be in `REGION` -- `arn:aws:appmonetization:{region}:{account}:apps/{appId}/sandbox` with `{region}` = `us-east-2`; an ARN in any other region throws rather than calling the wrong region.
- The internal `-shadow` id is never a valid input -- an id or ARN ending in `-shadow` is rejected. A developer only handles the bare id or an ARN; the service maps the sandbox scope to its internal twin server-side.

The skill's sandbox mode sets exactly this value: `MONETIZATION_APP_ID` holds the sandbox ARN instead of the live one (see `references/sandbox-mode.md`).

## Exports

Every helper takes the end user's id (`userId`) from the app's verified session as its first argument, never from the request body or a client header.

| Export | Signature | Notes |
|--------|-----------|-------|
| **meter** | `(userId, eventType, options?: { quantity?, clientToken?, properties? }) → Promise<void>` | Records one billable action (`PutEvent`). Call after the work succeeds. `eventType` equals a published metric's `eventType`. `quantity` (number or string) defaults to 1; `clientToken` defaults to a fresh UUID, so pass a stable one to make a retry count once; `properties` is `Record<string,string>`. Sends immediately (no batching). |
| **reportAwsCall** | `(userId, awsClient, operation, response) → Promise<void>` | **Use this to attribute an AWS SDK call's cost.** Pass the v3 client that made the call, the command class name as a literal (e.g. `'ConverseCommand'`), and the call's response. It reads `service` from `awsClient.config.serviceId` (e.g. `"Bedrock Runtime"`) and `awsRegion` from the client's region, and sends the response's numeric fields, snake_cased and dot-joined (`usage.input_tokens`), as `properties` -- the same values the old SDK's `instrumentClient` sent. It reads plain objects only, the top level and two nested levels (so a key has at most three segments, `a.b.c`), and skips arrays, which in AWS SDK responses hold payload such as an embedding vector, not usage counters. If a service reports its usage only inside a list, send it with `reportAwsUsage` and explicit `properties` instead. The operation is the one string to get right: the server canonicalizes it with the service into the metering key, so a wrong name matches no metering config and prices $0. See phase-6 §4.2. |
| **reportAwsUsage** | `(userId, { service, operation, quantity?, awsRegion?, properties? }) → Promise<void>` | The raw `PutAwsServiceEvent` behind `reportAwsCall`, for usage that did not come from an AWS SDK v3 call. Prefer `reportAwsCall`. |
| **checkEntitlement** | `(userId, eventType, quantity = 1) → Promise<{ decision, reason, planId?, metrics? }>` | `GetEntitlementDecision`. `decision` is `'ALLOW'` or `'DENY'`; `reason` is an object `{ category, code }`, so branch on `reason.code`. A user with no subscription returns `decision: 'DENY'` with `reason.code` `'NO_SUBSCRIPTION'` — enforcement is fail-closed by default. Gate on `decision !== 'ALLOW'`, and deny (503) when the call throws. `eventType` is the second **positional** argument. |
| **createPricingSession** | `(userId, { returnUrl, refreshUrl, sessionDurationSeconds? }) → Promise<{ url, expiresAt? }>` | **Hosted pricing page (plan selection).** A subscription checkout session with no plan, so the hosted page lets the user choose. `url` is the hosted pricing URL, already checked with `isTrustedHostedUrl`; it throws when no URL comes back or the URL is not trusted. `expiresAt` (a `Date`) is the one-time link's expiry, about 10 minutes after the mint. Backs `GET /billing/plans` (phase-6 §4.5). |
| **createBillingPortalSession** | `(userId, { returnUrl, refreshUrl, sessionDurationSeconds? }) → Promise<{ url, expiresAt? }>` | **Hosted customer billing portal** (current plan, usage, estimated charges, invoices, change/cancel — all rendered on the hosted portal). Same contract and URL check as `createPricingSession`. Backs `GET /billing/portal` (phase-6 §4.6). |
| **HOSTED_REDIRECT_HEADERS** | `{ 'Cache-Control': 'no-store' }` | Headers for the 302 to a freshly minted hosted URL. The URL carries a one-time session credential, so the response must never be cached. |
| **isTrustedHostedUrl** | `(value: string) → boolean` | True only for an absolute `https` URL with no userinfo, already in canonical form, whose origin is `HOSTED_ORIGIN`. Never throws, and needs no configuration. |
| **isPrefetchRequest** | `(header: (name) → string \| null \| undefined) → boolean` | True for a browser or framework prefetch or link preview (`Sec-Purpose`/`Purpose: prefetch`, `X-Purpose: preview`, `X-Moz: prefetch`, `Next-Router-Prefetch`). The billing routes answer these 204 and mint nothing. |
| **allowHostedMint** | `(userId, now?) → boolean` | Per-user limit on hosted-session mints: 10 a minute. The billing routes call it before minting and redirect to `BILLING_UNAVAILABLE_PATH` when it returns false. The counts are per process, so on serverless hosts (Lambda, Vercel) each instance counts on its own and the limit barely applies: also rate-limit `/billing/*` with the app's own limiter. |
| **BILLING_UNAVAILABLE_PATH** | `'/?billing=unavailable'` | Where a billing route sends the browser when it cannot mint, so a failure lands back in the app (which shows a short notice) instead of on an error page. |
| **REGION** / **HOSTED_ORIGIN** | `'us-east-2'` / `'https://us-east-2.appmonetization.aws.com'` | The fixed region, and the only origin a hosted pricing page or billing portal URL may have. |
| **createSubscriptionCheckout** | `(userId, planId, { returnUrl, refreshUrl, sessionDurationSeconds? }) → Promise<CheckoutOutcome>` | **Subscribe or change plan — payment-first**, for an app that builds its own pricing UI. Pass the target `planId` whether it's a first-time subscribe, an upgrade, or a downgrade; the result has exactly one member set: **`paymentRequired`** (redirect to `paymentRequired.checkoutUrl`; the new plan activates after they pay); **`paymentNotRequired`** (applied with nothing to charge: a free plan, a $0-due change with a card on file, a scheduled downgrade, or re-selecting the current plan = no-op); **`planSelectionRequired`** (redirect to `planSelectionRequired.pricingUrl`, which is checked against `HOSTED_ORIGIN` like `createPricingSession`'s URL; it throws if off-origin). There is no flat top-level `checkoutUrl`. The return URL is not proof of payment: confirm with `getSubscription`. |
| **createOneTimeCheckout** | `(userId, items: CheckoutItem[], returnUrl) → Promise<{ url, expiresAt?, checkoutSessionId? }>` | **One-time (non-subscription) purchase.** `items` is a cart, each `{ oneTimePriceId, quantity }`. Redirect the user to `url` to pay. On return the URL is not proof: sandbox (test-mode) one-time returns carry `checkout=success\|processing` (show at most a neutral "processing" state), live returns carry no marker; confirm the purchase with `checkEntitlement` before granting it. |
| **getSubscription** | `(userId) → Promise<{ subscription, pendingChange?, currentPeriodEndsAt? } \| null>` | `null` when the user has no subscription (the service's `ResourceNotFoundException` is caught). `pendingChange` is a future-dated scheduled change (a downgrade not yet in effect, or a scheduled cancellation, which has no `planId`); `currentPeriodEndsAt` (optional) is when the current period ends. |
| **cancelSubscription** | `(userId) → Promise<{ subscription, cancellationEffectiveAt }>` | Cancels at the end of the current billing period (deferred, not immediate). **Detect the cancellation via `cancellationEffectiveAt`**, **NOT** by `planId == null`. It reads the subscription first and sends its latest effective instant as the request's `effectiveAt` (an optimistic-concurrency guard), retrying up to twice on a `ConflictException`. Throws when the user has no active subscription. |
| **monetization** | `() → { client: AppMonetizationClient, app: { appId, scope, region } }` | The underlying client and app identity, for any operation not wrapped above. Send commands from `@aws-sdk/client-appmonetization` with `appId: app.appId, scope: app.scope`, e.g. `ListPlansCommand`, `ListSubscriptionsCommand`, `GetSubscriptionHistoryCommand`, `GetAppInfraCostSummaryCommand` (phase-6 §4.9 uses the two list calls). |
| **parseAppIdentity** | `(value) → { appId, scope, region }` | The `MONETIZATION_APP_ID` parser above; exported for tests and tooling. |

> **Subscribing is payment-first.** There is no direct "subscribe(userId, planId)" that writes a subscription record. To put a user on a plan, call `createSubscriptionCheckout` and act on the outcome. For a one-time purchase, call `createOneTimeCheckout`. To end a subscription, call `cancelSubscription` and read `cancellationEffectiveAt`.
>
> **Hosted pages (the default UI path — Phase 6).** For the customer-facing surfaces, use the hosted pages rather than building your own: `createPricingSession` → the hosted **pricing page**, and `createBillingPortalSession` → the hosted **billing portal**. Your app mints the session in a GET route and 302s to it; AWS App Monetization owns and renders the page. Use `createSubscriptionCheckout` / `getSubscription` / `checkEntitlement` directly only when the developer explicitly wants their own in-app pricing/portal UI.

## Hosted URLs and trusted origins

A hosted URL (`#lt=...` in its fragment) is a one-time session credential for that user, valid about 10 minutes. Mint a fresh one per use; never cache, store, log, or put it in a cookie or web storage (CWE-522). The two hosted-session helpers refuse any URL whose origin is not exactly `HOSTED_ORIGIN` (`https://us-east-2.appmonetization.aws.com`), and an empty `userId`, `returnUrl` or `refreshUrl`, so a route that 302s to their result can only send the browser to an AWS App Monetization page. There is no list and no setting that widens it.

## Delivery: one request per call

Each helper is one awaited request, with the AWS SDK client's standard retries (throttling and 5xx). Compared with the earlier `@aws-app-monetization/sdk`, there is no batching, no `flush()`, no `onEventsDropped` callback and no background queue:

- A paid request makes two or three extra awaited round trips: `checkEntitlement` before the work, then `meter` (and `reportAwsCall` for each AWS call) after it.
- A `meter` that still fails after the client's retries is lost: it throws, the route logs a fixed string, and that unit is not billed. Pass a stable `clientToken` if the app retries a meter itself, so the retry counts once.

## Errors

- **Configuration errors** (thrown by the first call, as plain `Error`s with a message naming the setting): `MONETIZATION_APP_ID is not set (see .env.monetization)`, `MONETIZATION_APP_ID is not a valid app id` / `... valid app ARN`, an ARN outside `us-east-2`, and (from the session helpers) `userId is required` / `returnUrl and refreshUrl are required`.
- **Hosted-URL errors** (plain `Error`): no URL returned, or a URL not on a trusted origin. Treat them like a failed mint (502 from the route).
- **Service exceptions** (from `@aws-sdk/client-appmonetization`, matched by `name`): `ValidationException`, `ResourceNotFoundException`, `ConflictException`, `ThrottlingException`, `ServiceQuotaExceededException`, `AccessDeniedException`, `InternalServerException`. `getSubscription` turns `ResourceNotFoundException` into `null`; every other helper lets them propagate. An `AccessDeniedException` at runtime usually means the execution role lacks the runtime IAM policy (phase-6 §4.8).

Log these with a fixed string, never the raw error object (it can carry request text; CWE-532).

## Wire shapes

These are the `@aws-sdk/client-appmonetization` shapes the helpers return or accept.

```typescript
interface Plan {                 // ListPlansCommand → { plans: Plan[] }
  appId: string;
  planId: string;                // the server-minted plan id
  definition: PlanDefinition;    // read everything from here (no top-level name/status/version/sortOrder/defaultPlan)
  stage?: 'DRAFT' | 'PUBLISHED';
  createdAt: string;
  updatedAt: string;
}

interface PlanDefinition {
  name: string;                  // plan display name
  description?: string;          // shown to buyers on the hosted pricing page
  subscriptionPrice: Price;      // single flat recurring base fee
  billingCycle: 'MONTHLY' | 'ANNUAL';
  includedQuotas: Record<string, AppQuotaConfig>;  // keyed by metric id (metricId)
}

interface Price {
  currencyCode: string;          // 'USD'
  amount: string;                // DECIMAL DOLLARS as a string, e.g. '9.99' — NOT cents
}

// Each includedQuotas value is a union: exactly one of `flat` or `tiered`.
interface AppQuotaConfig {
  flat?: AppQuota;          // flat allowance + optional overage policy
  tiered?: AppTieredQuota;  // the metric's price itself is a tier ladder
}

interface AppQuota {
  includedQuantity: number;      // units included before over-quota handling applies
  // Over-quota handling. NO_OVERAGE_THROTTLE blocks past the quota; APPLY_FIXED_OVERAGE charges a flat rate.
  // The generated client type still declares APPLY_TIERED_OVERAGE and an AppQuota.tieredOverage field, but the
  // service refuses them ("tiered overage is not supported") -- never
  // send them; price a metric by the quota's `tiered` arm (AppTieredQuota) instead.
  overagePolicy?: 'NO_OVERAGE_THROTTLE' | 'APPLY_FIXED_OVERAGE';
  overagePrice?: Price;          // APPLY_FIXED_OVERAGE — flat per-unit rate (decimal-$ string, not cents)
}

// The `tiered` arm — the metric's PRICE itself is a tier ladder (bands price the
// charged units from the first one, not an overage past a flat allowance).
interface AppTieredQuota {
  includedQuantity: number;      // free allowance; MAY be 0 (tier-priced from the first charged unit)
  tieredPrice: {
    semantics: 'GRADUATED' | 'VOLUME';
    tiers: Array<{ firstUnit: number; lastUnit?: number; unitPrice: Price }>;  // final band omits lastUnit
  };
}

// checkEntitlement → Pick<GetEntitlementDecisionCommandOutput, 'decision' | 'reason' | 'planId' | 'metrics'>
interface EntitlementResult {
  decision: 'ALLOW' | 'DENY';
  reason: { category: 'CAPABILITY' | 'USAGE' | 'SYSTEM'; code: string }; // branch on reason.code (table below)
  planId?: string;          // the user's current plan, when subscribed
  metrics?: EntitlementMetric[]; // per-metric usage/quota detail
}

interface EntitlementMetric {
  metricId: string;
  usedQuantity: number;      // usage so far this period
  includedQuantity: number;  // the plan's allowance for the metric
  remainingQuantity: number; // allowance left
}

// createSubscriptionCheckout → CheckoutOutcome; exactly one member is set
type CheckoutOutcome =
  | { paymentRequired: CheckoutRedirect }
  | { paymentNotRequired: SubscriptionChange }
  | { planSelectionRequired: PlanSelectionRedirect };

interface CheckoutRedirect {
  checkoutUrl: string;      // redirect the user here to pay
  expiresAt: Date;
}

interface SubscriptionChange {
  effectiveAt: Date;        // when the change takes effect (later than now for a scheduled downgrade);
                            // read the resulting plan with getSubscription
}

interface PlanSelectionRedirect {
  pricingUrl: string;       // hosted plan-selection page
  expiresAt?: Date;
}

interface CheckoutItem {
  oneTimePriceId: string;  // the one-time price to buy
  quantity?: number;          // 1-40, defaults to 1
}

interface Subscription {             // also the shape of each ListSubscriptions item (SubscriptionSummary)
  appId: string;
  userId: string;
  planId?: string;                   // optional; absent when the record has no plan (a cancellation)
  effectiveAt: Date;                 // when this subscription state takes effect
  billingAnchorDate: Date;
  billingCycle?: 'ONE_TIME' | 'MONTHLY' | 'ANNUAL';
  // No cancellation field: a cancellation shows up as cancelSubscription's cancellationEffectiveAt,
  // as a pendingChange without a planId, or (on list items) as an absent planId.
}

interface CancelSubscriptionResult {
  subscription: Subscription;        // the still-active subscription
  cancellationEffectiveAt: Date;     // when the cancellation takes effect (end of current period)
}

interface PendingChange {
  planId?: string;          // absent for a scheduled cancellation
  planName?: string;        // the target plan's display name; absent for a scheduled cancellation
  effectiveAt: Date;        // when the scheduled change takes effect
}

interface GetSubscriptionResult {    // getSubscription returns this, or null
  subscription: Subscription;
  pendingChange?: PendingChange;   // a future-dated scheduled change, if any
  currentPeriodEndsAt?: Date;      // when the current billing period ends
}
```

`reason.code` values from `checkEntitlement` and the action the app should take (`reason` is an object; never compare `reason` itself to a string):

| reason.code | decision | what the app should do |
|---|---|---|
| ALLOWED | ALLOW | proceed |
| WITHIN_QUOTA | ALLOW | proceed |
| NO_QUOTA_RESTRICTION | ALLOW | proceed |
| OVERAGE_ACCRUING | ALLOW | proceed; this unit is billed as overage |
| SERVICE_DEGRADED | ALLOW | proceed; optionally apply your own stricter rule for costly actions |
| PAYMENT_PAST_DUE | ALLOW | proceed; show an "update payment method" prompt |
| COVERED_BY_PURCHASED_UNITS | ALLOW | proceed; a prepaid usage-pack unit is consumed |
| NO_SUBSCRIPTION | DENY | send the user to the pricing page |
| SUBSCRIPTION_INACTIVE | DENY | send the user to the pricing page |
| SUBSCRIPTION_SUSPENDED | DENY | send the user to the billing portal to pay |
| CAPABILITY_NOT_INCLUDED | DENY | show an upgrade prompt |
| QUOTA_EXCEEDED | DENY | upgrade or wait for the period reset |
| OUT_OF_UNITS | DENY | offer a usage pack |

**Money:** a plan's `subscriptionPrice.amount` is a **decimal-dollar string** (`'9.99'`), not cents — render it directly. Divide by 100 only where a field is explicitly documented as cents.
