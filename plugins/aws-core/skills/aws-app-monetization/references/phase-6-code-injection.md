# Phase 6: Code & Config Injection

## Contents

- [1. Overview](#1-overview)
- [2. What Gets Injected](#2-what-gets-injected)
- [3. Input](#3-input)
- [4. Generated Code Templates](#4-generated-code-templates)
- [5. Agent Execution Logic](#5-agent-execution-logic)
- [6. Conflict Detection](#6-conflict-detection)
- [7. Principles](#7-principles)
- [8. Framework Adaptations](#8-framework-adaptations)
- [9. Final Wrap-Up (the end of the whole skill run)](#9-final-wrap-up-the-end-of-the-whole-skill-run)

## 1. Overview

> **HTTP-direct path (non-Node app).** If `.monetize/integration` is `http` (a non-JS/TS stack detected in Phase 1), do NOT copy `lib/monetize.ts` or inject any of the JS/TS code below. Instead load **`references/phase-6-http.md`** and follow it: the agent wires the signed REST billing calls (meter, gate, checkout, hosted-UI redirect) into the app's own source, in the app's own language. The rest of this file applies to the **JS/TS path only.**
>
> **The last phase.** Keep going until the code is wired and Step 8's build passes (before the §9 wrap-up). Do not print a status board. See SKILL.md → "No status board".

Code & Config Injection is the final phase. After Phase 5 persists plans + metrics via API, this phase **modifies the developer's codebase** to integrate AWS App Monetization: it copies the skill's helper file [`assets/monetize.ts`](../assets/monetize.ts) into the app as `lib/monetize.ts`, installs its one dependency (the public AWS SDK client `@aws-sdk/client-appmonetization`), and adds usage metering, entitlement enforcement, and two hosted-page redirect routes.

The agent writes files directly to the developer's local codebase AND shows all changes inline in the conversation for review. The developer controls their own git workflow (branch, commit, PR).

**This phase requires LLM reasoning** — the agent must understand the developer's code patterns (how they structure imports, where route handlers live, how they extract userId) and adapt the generated code to match.

### What this phase injects

Three integrations, all working code. **The customer-facing UI is hosted: the app links to two of its own GET routes that redirect to the hosted pricing page and billing portal — do NOT hand-roll a pricing page or a subscription page.**

| Integration | `lib/monetize.ts` helper | Where |
|---|---|---|
| Usage metering | `meter`, `reportAwsCall` | Each billable route (§4.2–4.3) |
| Entitlement enforcement | `checkEntitlement(userId, eventType)` | Top of each billable route (§4.4) |
| Hosted pricing page (plan selection) | `createPricingSession` behind `GET /billing/plans` | redirect route + plain link (§4.5) |
| Hosted billing portal | `createBillingPortalSession` behind `GET /billing/portal` | redirect route + plain link (§4.6) |

Payments, activation, usage, estimated charges, and invoices are all rendered through the hosted pages.

**The hosted pages, not hand-rolled UI.** AWS App Monetization **hosts** the pricing page and the customer billing portal. Your app does not build `/pricing`, `/subscription`, a plans view model, a `/api/subscribe` checkout route, a post-checkout activation-polling page, or a subscription-summary assembly. It exposes two GET routes. Each identifies the user from the app's verified session (401 if there is none), mints a fresh hosted session for that user on every request, and answers **302** to the returned URL with `HOSTED_REDIRECT_HEADERS` (`Cache-Control: no-store`). The UI is a plain link to the route. **The app never writes the hosted URL to a cookie or web storage, and never logs it**: the URL carries a one-time session credential (`#lt=...`) that expires about 10 minutes after the mint.

**Two wire shapes to get right:**

- `checkEntitlement(userId, eventType, quantity = 1)` takes the billable action name as its **second positional argument** and returns `{ decision, reason, planId?, metrics? }` where `decision` is `'ALLOW'` or `'DENY'` and `reason` is an object `{ category, code }`. An unsubscribed user returns `decision: 'DENY'` with `reason.code` `'NO_SUBSCRIPTION'`. Gate on `decision !== 'ALLOW'` — anything other than an explicit `ALLOW` is a denial — and deny with 503 when the call throws (fail closed).
- `createPricingSession(userId, { returnUrl, refreshUrl, sessionDurationSeconds? })` and `createBillingPortalSession(userId, { ... })` both return `{ url, expiresAt? }`, and both **throw unless the returned URL is on the hosted origin** (`https://us-east-2.appmonetization.aws.com`, checked by `isTrustedHostedUrl`), or when `userId`, `returnUrl` or `refreshUrl` is empty, so the route only ever redirects to an AWS App Monetization page. Call them from the redirect routes only; the app does NOT call `createSubscriptionCheckout` directly (subscribe, checkout and plan changes happen on the hosted pricing page).

**Enforcement is meaningful only once users subscribe.** With enforcement on, an unsubscribed user is DENIED every gated action (fail-closed). Tell the developer this so a freshly-integrated app isn't mistaken for broken — ensure a free/entry plan is published and reachable from the hosted pricing page (the `/billing/plans` link) so users can subscribe.

---

## 2. What Gets Injected

| # | File | Type | Purpose | Status |
|---|---|---|---|---|
| 1 | `package.json` | Modified | Add `@aws-sdk/client-appmonetization` (the only dependency of `lib/monetize.ts`) | working |
| 2 | `next.config.js` (Next.js) | Modified | `serverExternalPackages` **only if** the build fails bundling the AWS SDK client (Step 2a) | conditional |
| 3 | `lib/monetize.ts` (or `src/lib/monetize.ts`) | New | Verbatim copy of [`assets/monetize.ts`](../assets/monetize.ts): lazy client, `.env.monetization` loader, metering, entitlement, hosted sessions | working |
| 4 | Each billable AI route | Modified | `reportAwsCall()` after each AWS call it makes (§4.2) | working |
| 5 | Each billable route | Modified | Entitlement gate (`checkEntitlement`) + `meter()` for the action's metric | working |
| 6 | `lib/app-origin.ts` | New | `appOrigin()`: the app's public origin for the hosted pages' return URLs (reads `APP_ORIGIN`; loopback-only Host fallback) | working |
| 7 | `app/billing/plans/route.ts` + `app/billing/portal/route.ts` (Next.js) / two GET routes (Express, section 8) | New | Redirect routes: 401 without a user, otherwise mint a fresh session and 302 to it with `HOSTED_REDIRECT_HEADERS`. **No cookies are written** | working |
| 8 | Nav / account UI | Modified | Plain links to `/billing/plans` ("Pricing"/"Upgrade") and `/billing/portal` ("Manage subscription") | working |
| 8a | `__tests__/billing-routes.test.ts` | New | Vitest smoke test: unauthenticated → 401; authenticated → 302 with `Location` on the region's hosted origin and `Cache-Control: no-store` (section 4.6c) | working |
| 9 | `.env.monetization` | New | Environment configuration | working |
| 10 | IaC file (`*-stack.ts`/`template.yaml`/`*.tf`/`serverless.yml`) | Modified | Add the runtime IAM policy to the app's execution role — **only if the app has IaC**; else hand over the JSON (§4.8) | working |

---

## 3. Input

```typescript
interface CodeInjectionInput {
  appAnalysis: AppAnalysisOutput;           // From Phase 1
  pricingRecommendation: PricingRecommendationOutput;  // From Phase 3 (confirmed)
  configureOutput: ConfigureOutput;         // From Phase 5 (appId, planIds, metrics (metricCode + metricId), adopted, iamPolicy)
}
```

**Source everything you inject from `configureOutput`, which reflects live backend state.** The appId, plan IDs, and — critically — each metric's `eventType` come from Phase 5's output, which read them from the backend. This matters most when Phase 5 **adopted** existing config (`configureOutput.adopted === true`): the developer may have set up their metrics in the console, so the metric's real `eventType` might be `"img_gen"` even though the route is `/api/generate-image`. **Meter with the metric's actual `eventType`, never a name you derive from the route path** — if the injected `meter()` eventType doesn't match a published metric's `eventType`, events are silently dropped and billing breaks with no error. Match `configureOutput.metrics[].eventType` to each billable route and emit exactly that string.

---

## 4. Generated Code Templates

> Every template imports from the app's copy of **`lib/monetize.ts`** (see `references/sdk-reference.md` for each export's signature). The templates import it as a namespace, `import * as monetize from '@/lib/monetize'`, so the calls read `monetize.meter(...)`, `monetize.checkEntitlement(...)`; named imports work the same. The metering call is `meter(userId, eventType, { quantity?, clientToken?, properties? })` — `quantity` defaults to 1, `clientToken` to a fresh UUID (pass a stable one to make a retry count once).
>
> **Identity in these route templates is PSEUDOCODE.** Where a route shows `resolveUserId(req)` (or a `/* the app's identity pattern */` placeholder), that is **not** a real helper — replace it with the app's own Phase 1 identity resolution (`session.user.id`, `auth().userId`, a verified JWT `sub`, an `x-api-key`→customer lookup — see §4.2/§7). **Never trust a raw client-supplied header (`x-user-id`) as identity on a browser-facing route** — it is spoofable; resolve from the verified session/JWT and **401 (fail loud)** if it's missing, never a silent placeholder. `x-user-id` is acceptable only for headless/API apps where a trusted upstream injects it.

### 4.1 The helper file (`lib/monetize.ts`)

Copy [`assets/monetize.ts`](../assets/monetize.ts) **verbatim** into the app as `lib/monetize.ts` (or `src/lib/monetize.ts` when the app keeps its code under `src/`, next to its other `lib` files). **Do not edit the copied file** — no reformatting, no renamed exports, no added options. The app's own code goes in the route files that import it; a later skill run replaces this file with a newer copy, so an edit would be lost.

What it already does, so the app code doesn't repeat it:

- **Lazy construction.** Nothing is read or built until the first call, so importing it never throws during `next build`.
- **Loads `.env.monetization` itself** (no env-loading package or framework support needed). It fills only keys not already set, so real env vars and `.env.local` still win.
- **Calls `us-east-2`, always.** AWS App Monetization runs only in `us-east-2` today, so the region is the file's `REGION` constant and the AWS SDK resolves the endpoint from it. The app needs no region or endpoint setting, and its own `AWS_REGION` (often set for Bedrock or S3 elsewhere) doesn't affect these calls. The constant is deliberate: don't "fix" it to read `AWS_REGION`. An app ARN in another region fails closed.
- **Derives live vs sandbox from `MONETIZATION_APP_ID`** (a bare id or live ARN targets live; a sandbox ARN targets the sandbox) and fails closed on a malformed value. The sandbox/live switch is therefore entirely in the env var (§4.7); the app code is identical either way.
- **Checks every hosted URL** against the region's hosted origin before returning it.
- **Sends each call once, with the AWS SDK's standard retries.** There is no batching or background queue: a paid request makes two or three extra awaited round trips (`checkEntitlement` before the work, `meter` and any `reportAwsCall` after it), and a meter that still fails is logged and lost (see `references/sdk-reference.md`, "Delivery"). Say this to the developer once, in the Phase 6 summary.

It signs with the app's normal AWS credential chain (the execution role in production, the developer's profile locally).

> **Loaded through the AWS MCP `retrieve_skill` tool?** Fetch the file with `retrieve_skill` and `file="assets/monetize.ts"`, and write the returned content unchanged.

### 4.2 AWS usage reporting (for Bedrock/AI routes)

For a route that calls an AWS SDK client (Bedrock, DynamoDB), report each call with `reportAwsCall(userId, client, operation, response)` right after it succeeds, so its cost is attributed to the user. It reads the service (`client.config.serviceId`, e.g. `"Bedrock Runtime"`), the client's region and the response's usage figures itself. The one value you write is `operation`: the command class name, exactly, as a string literal (e.g. `'ConverseCommand'`, `'InvokeModelCommand'`; the server strips the `Command` suffix and lowercases it). Any other string matches no metering config and prices the call at $0. Write it as a literal rather than reading `command.constructor.name`, because bundlers can rename classes.

```typescript
import { NextRequest, NextResponse } from 'next/server';
import { BedrockRuntimeClient, ConverseCommand } from '@aws-sdk/client-bedrock-runtime';
import * as monetize from '@/lib/monetize';

const bedrock = new BedrockRuntimeClient({});

export async function POST(req: NextRequest) {
  // Resolve userId using the app's OWN identity source (from Phase 1's userIdentity.extractionPattern) —
  // e.g. session.user.id, auth().userId, a decoded JWT sub, or an x-api-key→customer lookup.
  const userId = /* the app's identity pattern */;
  // Never fall back to a fixed placeholder like 'demo-user' — that attributes ALL traffic to one identity,
  // so every user shares one quota/subscription. If identity can't be resolved, reject the request (401).
  if (!userId) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });

  // ... entitlement gate (§4.4) ...
  const command = new ConverseCommand(/* ... */);
  const response = await bedrock.send(command);
  // Two independent reports, each with its own try/catch: a failed cost report must never stop the billable
  // meter. The paid work already succeeded, so neither failure fails the response. Fixed-string logs only.
  try {
    await monetize.reportAwsCall(userId, bedrock, 'ConverseCommand', response); // the command class name, as a literal
  } catch {
    console.error('AppMonetization: AWS usage report failed');
  }
  try {
    await monetize.meter(userId, '{{actionName}}'); // the action's billable metric
  } catch {
    console.error('AppMonetization: metering failed');
  }
  // ... use response ...
  return NextResponse.json({ /* ... */ });
}
```

- **Usage figures.** `reportAwsCall` sends the response's numeric fields with snake_case keys, nested fields joined with `.` (`usage.input_tokens`), skipping binary bodies. `InvokeModel` returns its usage inside a binary body, so its report carries the service, operation and region with no token counts.
- **One report per AWS call.** A route that calls the model several times (an agent loop, retries that succeed) reports each successful call.
- **A client a library builds internally** (a framework that owns the Bedrock client and exposes no handle): call `reportAwsUsage(userId, { service, operation, awsRegion, properties })` from the usage the library returns, with the same `service` (`"Bedrock Runtime"`) and `operation` values the underlying client would have.

### 4.3 Discrete Event Metering (non-AI routes)

For a billable action that is not an AWS-SDK call (e.g. a DynamoDB write you want counted), record the event directly, after the work succeeds:

```typescript
import * as monetize from '@/lib/monetize';

await monetize.meter(userId, '{{actionName}}');
```

**A standing resource (Phase 1 §3: a device, a connected account, a hosted site) is metered once per billing month, not per request.** Add a monthly job, in whatever scheduler the app already runs, that sends one event per active resource for its owner, with a `clientToken` built from the resource id and the month so a rerun does not count it twice. Gate the route that adds a resource (§4.4), so a customer at the allowance is asked to upgrade before the new one is created.

```typescript
for (const r of await listActiveResources()) {   // the app's own query
  await monetize.meter(r.userId, '{{actionName}}', { clientToken: `${r.id}-${month}` });  // month: 'YYYY-MM'
}
```

**A season's work done in one sitting (Phase 1 §3, such as a `tax-year package`) is one event per sitting, not one per item.** Send it once, when the sitting's result is produced (for example when the year-end summary is made), with a `clientToken` built from the user and the sitting (`${userId}-${taxYear}`) so a rerun does not count it twice. Check the entitlement (§4.4) on the routes of the sitting as usual; only the event is sent once.

### 4.4 Entitlement Enforcement (in each billable route) — working enforcement

`checkEntitlement` is live. Inject **real** enforcement: before a billable route does its paid work, check the user's entitlement for that action's `eventType` and return 403 + an upgrade pointer when the decision is anything other than `ALLOW`.

**Enforce inside each billable route handler — not in `middleware.ts`.** On Next.js this is the reliable path: `lib/monetize.ts` uses Node APIs (`node:fs`, `node:crypto`) and the AWS SDK client, and Next.js middleware is compiled as a separate bundle for a runtime that lacks them, so importing `lib/monetize.ts` from `middleware.ts` breaks the middleware build. Put the check at the top of each route instead — same logic, and it builds every time.

**Three things to get right:**

1. **`checkEntitlement` is keyed on `eventType`, not the URL path.** Use each route's own billable action name (the Phase 1 `BillableAction.name`) directly — no path→eventType map, no string munging.
2. **Check before the paid work.** Put the gate at the top of the handler, before any Bedrock/AI/storage call, so a denied request costs nothing.
3. **The route names its billable action, never a lookup on the request path.** Name it in the route's handler or in per-route middleware; never pick it from `req.path`, `req.url`, the URL pathname or a path-to-action map in shared middleware, even after normalizing the path, because the framework also sends `/Reservations` and `/reservations/` to the handler and those requests then run free and unmetered.

Add this at the top of each billable route handler, after `userId` is resolved:

```typescript
import * as monetize from '@/lib/monetize';

// Entitlement gate -- runs before any paid work, so a denied request costs nothing.
// MONETIZATION_ENFORCE=false skips the gate (dev/testing: keep premium routes open while
// wiring metering). Default (unset or any value other than 'false') enforces.
if (process.env.MONETIZATION_ENFORCE !== 'false') {
  try {
    const ent = await monetize.checkEntitlement(userId, '{{actionName}}');
    if (ent.decision !== 'ALLOW') {
      // Point the client at the app's own /billing/plans route (section 4.5), which mints a fresh hosted
      // session when the user follows it. Nothing is minted here, so the 403 carries no credential.
      return NextResponse.json(
        { error: ent.reason?.code ?? 'NOT_ENTITLED', decision: 'DENY', upgradeUrl: '/billing/plans' },
        { status: 403 },
      );
    }
  } catch {
    // Fixed-string log; never write the raw error (it can carry credential text; CWE-532).
    console.error('AppMonetization: entitlement check failed, denying request');
    return NextResponse.json({ error: 'BILLING_UNAVAILABLE' }, { status: 503 });
  }
}
// ALLOW proceeds.
```

**Failure rule (same on every path, JS/TS and HTTP-direct): fail closed.** If the entitlement check itself fails (a transport or service error, a timeout), deny the request with a retryable status, never serve it. A fail-open gate leaks paid features silently for as long as the outage lasts, and the developer has no way to bill them afterwards. `NO_SUBSCRIPTION` is a normal `DENY` *decision*, not an error; only transport/service errors reach the `catch` in the gate above, which returns 503 `BILLING_UNAVAILABLE`.

**Do not mint a hosted session at deny time.** The 403 names the app's own `/billing/plans` route; the session is minted only when the user actually follows it, so a client that retries a gated call (or a bot hammering it) causes no `CreateSubscriptionCheckoutSession` traffic.

Fail-open (serve the request when the check errors) is the developer's call, not a default: offer it only if they ask for availability over billing, say that paid features are free for everyone during an outage, and record the choice in `.monetize/` notes. It is the one-line change of logging and continuing in the `catch`.

### 4.4b Client-side DENY handling — navigate the user to `upgradeUrl`

The gate returns **403 + `{ decision, upgradeUrl }`** — it does NOT redirect. A server redirect from an API route does not move the browser tab: a `fetch()`/XHR follows or opaquely swallows the 3xx and the top-level window never navigates. So the **client caller must read the 403 body and navigate itself**, otherwise a denied billable call just surfaces a 403 and the user is stuck with no way to upgrade.

Centralize this in the app's shared fetch wrapper (or add it wherever the app calls its billable routes) so every gated call behaves the same:

```typescript
// Wrap the app's billable-route fetch calls. On a 403 entitlement DENY, send the user to upgradeUrl
// (the app's own /billing/plans route, which redirects to the hosted pricing page; §4.5).
export async function billableFetch(input: RequestInfo | URL, init?: RequestInit): Promise<Response> {
  const res = await fetch(input, init);
  if (res.status === 403) {
    const body = await res.clone().json().catch(() => null);
    if (body?.decision === 'DENY' && body.upgradeUrl) {
      window.location.assign(body.upgradeUrl); // top-level navigation the server redirect can't do
      return res; // caller should stop; navigation is underway
    }
  }
  return res;
}

// Streaming routes ("Step 4: Modify each billable route", item 2): a DENY decided after the stream started arrives as an event, not a 403.
// Call this from the app's stream consumer for every parsed event; it returns true when the stream should stop.
export function handleEntitlementDeny(event: unknown): boolean {
  const e = event as { type?: string; decision?: string; upgradeUrl?: string } | null;
  if (e?.type === 'entitlement' && e.decision === 'DENY' && e.upgradeUrl) {
    window.location.assign(e.upgradeUrl);
    return true;
  }
  return false;
}
```

- **Streamed DENY:** a route that picks the billable action mid-request ("Step 4: Modify each billable route", item 2) cannot send a 403 once streaming has started, so it sends `{ type: 'entitlement', decision: 'DENY', reason: ent.reason?.code, upgradeUrl: '/billing/plans' }` (the code string, not the reason object) as one event in its own stream format (an SSE `data:` line, an NDJSON line, the AI SDK's data part) and ends the stream without doing the paid work. Wire `handleEntitlementDeny` into the place the client already parses those events; `billableFetch` alone never sees a streamed DENY.
- **`window.location.assign` (not a router push):** `/billing/plans` answers with a 302 to an off-origin hosted page, so it needs a real top-level navigation.
- **Guard on `decision === 'DENY'`**, not bare status 403 — the app may return 403 for its own auth reasons; only an entitlement DENY carries `upgradeUrl`.
- This closes the loop with section 4.4: the server names the upgrade route on denial; the client navigates to it. Without this handler the gate blocks correctly but nothing auto-navigates.
- **Branch only on the codes in sdk-reference.md** (the `reason.code` table). `reason` is an object and `reason.code` is the code string; the 403 body carries that code in `error`. Treat any code you do not recognize as its `decision` says -- proceed on ALLOW, block on DENY -- since the service can add reason codes over time.

### 4.5 Pricing page route (`GET /billing/plans`)

The pricing page is **hosted by AWS App Monetization** -- your app does not build it. Your app owns one GET route that sends the signed-in user there. On every request it:

1. answers a prefetch or link preview with **204** and mints nothing (`isPrefetchRequest`);
2. resolves the user from the app's verified session **only -- never from the request** (no query string, body, header, cookie value or path parameter), and answers **401** when there is none. A `userId` taken from `/billing/plans?userId=...` would let anyone open another user's pricing page or billing portal, including their invoices and the cancel button;
3. applies the per-user mint limit (`allowHostedMint`);
4. mints a **fresh** hosted session for that user (`createPricingSession`) -- never a cached or stored URL;
5. answers **302** to the returned URL with `HOSTED_REDIRECT_HEADERS` (`Cache-Control: no-store`, because the URL carries a one-time session credential), or, when it is throttled or the mint fails, **303** back into the app at `BILLING_UNAVAILABLE_PATH`;
6. sets **no cookies** and **never logs the URL** (log a fixed string on failure).

`createPricingSession` already refuses a URL that is not on the region's hosted origin, so the route never redirects anywhere else.

**App-origin resolver (`lib/app-origin.ts`)** -- the return URLs need the app's public origin.

```typescript
// lib/app-origin.ts -- plain module; imported by the two billing routes.
import { headers } from 'next/headers';

/**
 * The app's public origin for the hosted pages' return URLs: the configured APP_ORIGIN
 * (e.g. https://app.example.com), which a deployed app must set. Only a local dev server
 * (localhost / 127.0.0.1 / [::1], and only when NODE_ENV !== 'production') may derive it from the
 * request instead: the Host header is client-controlled, so a deployed app deriving it would let a
 * caller choose where the hosted pages send users back to.
 */
export async function appOrigin(): Promise<string> {
  if (process.env.APP_ORIGIN) return new URL(process.env.APP_ORIGIN).origin; // throws on a malformed value
  const h = await headers();
  const host = h.get('host') ?? '';
  if (process.env.NODE_ENV === 'production' || !/^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(host)) {
    throw new Error('Cannot resolve the app origin: set APP_ORIGIN');
  }
  const proto = h.get('x-forwarded-proto')?.split(',')[0]?.trim() || 'http';
  return `${proto}://${host}`;
}
```

**Route handler (`app/billing/plans/route.ts`, App Router):**

```typescript
import { NextResponse } from 'next/server';
import * as monetize from '@/lib/monetize';
import { appOrigin } from '@/lib/app-origin';

export const dynamic = 'force-dynamic'; // per-user, minted per request: never prerender or cache

const SESSION_SECONDS = 60 * 60 * 8; // match your auth-session length; the service caps it at 86400 (24h)

// Back into the app with a flag, never an error body: this is a full-page navigation (relative Location).
const unavailable = () =>
  new Response(null, { status: 303, headers: { ...monetize.HOSTED_REDIRECT_HEADERS, Location: monetize.BILLING_UNAVAILABLE_PATH } });

export async function GET(req: Request) {
  // A prefetch or link preview is not the user asking for billing: mint nothing.
  if (monetize.isPrefetchRequest((n) => req.headers.get(n))) {
    return new Response(null, { status: 204, headers: monetize.HOSTED_REDIRECT_HEADERS });
  }
  // From the verified session ONLY -- never searchParams, the body, a header or a path parameter.
  const userId = /* the app's identity pattern, e.g. (await auth())?.userId */ '';
  if (!userId) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  if (!monetize.allowHostedMint(userId)) return unavailable();
  try {
    const origin = await appOrigin();
    const { url } = await monetize.createPricingSession(userId, {
      returnUrl: `${origin}/`,                   // plain URL, no checkout=; the URL never proves payment (see below)
      refreshUrl: `${origin}/billing/plans`,     // an expired link comes back here and gets a fresh one
      sessionDurationSeconds: SESSION_SECONDS,
    });
    return NextResponse.redirect(url, { status: 302, headers: monetize.HOSTED_REDIRECT_HEADERS });
  } catch {
    // Fixed-string log -- never the URL or the raw error (CWE-532).
    console.error('AppMonetization: hosted-session mint failed');
    return unavailable();
  }
}
```

- **A failed mint lands back in the app.** The route is a full-page navigation, so it never answers with an error body: a throttled or failed mint 303s to `BILLING_UNAVAILABLE_PATH` (`/?billing=unavailable`). Have the page that renders the nav read `billing=unavailable` and show a one-line "Billing is unavailable right now, try again in a minute" notice. Only the 401 for a signed-out user stays a plain response.

- **One return target per session:** `returnUrl`/`refreshUrl` are bound into the token at mint time. Set `APP_ORIGIN` in the app's environment (its public `https://` origin); `appOrigin()` derives it from the request only on a local dev server (a loopback host, and only when `NODE_ENV !== 'production'`) and otherwise throws "set APP_ORIGIN", because the Host header is client-controlled.
- **Never put `checkout=` on `returnUrl`.** Pass the plain page URL (`${origin}/`), and keep the app's own markers off `checkout` too. What the buyer comes back with depends on the mode. In sandbox (test-mode) subscription checkout, the backend redirects the buyer to `returnUrl` after stripping any app-supplied `checkout`, `checkoutSessionId` and `processorSessionId` params and adding `checkout=success` or `checkout=incomplete` plus `processorSessionId=<id>`, before any `#fragment`. In live mode the buyer lands on `returnUrl` unchanged, with no `checkout` param, and a cancelled live checkout can land there too. On the return page:
  - `checkout=incomplete` present: the checkout failed or was abandoned. Show it as not completed, never as success.
  - Anything else (`checkout=success` or no marker at all): the URL proves nothing. Before showing success or unlocking paid features, call `getSubscription(userId)` server-side, retrying for a few seconds because activation can trail the redirect. The purchase is confirmed only when `subscription.planId === <the plan the buyer checked out for>` (the subscription has no status field). A `null` result (no subscription), a missing or different `planId`, or the target only in `pendingChange` is not confirmed. If it still isn't confirmed after the retries, say the payment is still processing, not that it succeeded.
  - When the buyer chose the plan on the hosted pricing page, the app does not know the target, so render the plan `getSubscription` returns instead of a "you upgraded" message.
- **A GET that mints.** The route mints only for the caller's own session and returns nothing but a redirect, so a cross-site link to it just sends a user to their own pricing page. But a GET is also fetched by things the user never clicked, so the route has three guards, in this order:
  - **Prefetches mint nothing.** `isPrefetchRequest` recognizes browser prefetch and preview requests (`Sec-Purpose`/`Purpose: prefetch`, Safari's `X-Purpose: preview`, `X-Moz: prefetch`) and Next's router prefetch; the route answers them 204. Render the link with `prefetch={false}` (or a plain `<a>`) as well, since a prefetch that sends none of those headers would still mint.
  - **No session, no mint.** Crawlers and chat link-unfurlers fetch without the user's session cookie, so they get the 401 before anything is minted.
  - **Per-user rate limit.** `allowHostedMint(userId)` allows 10 mints a minute per user per server process; past that the route redirects to `BILLING_UNAVAILABLE_PATH`. If the app already has a rate limiter (an edge or API-gateway rule, a Redis limiter), apply it to `/billing/*` as well, keyed on the user.

**Security headers on the billing surfaces.** `HOSTED_REDIRECT_HEADERS` sets only `Cache-Control: no-store`. Add these where the app sets response headers, and show the change:

- **The routes this phase adds** (`/billing/plans`, `/billing/portal`, `POST /v1/billing-sessions`, the admin dashboard in §4.9): `X-Content-Type-Options: nosniff` and `Referrer-Policy: no-referrer` on every response, next to `Cache-Control: no-store`. `no-referrer` also keeps the app's own URLs out of the hosted page's request.
- **The pages that link to them, and the admin dashboard page:**
  - `Strict-Transport-Security: max-age=31536000; includeSubDomains` when the app is served only over HTTPS;
  - clickjacking protection: `Content-Security-Policy: frame-ancestors 'none'` (or `X-Frame-Options: DENY` for older browsers), so the upgrade and manage-subscription links can't be framed;
  - a `Content-Security-Policy` for the page content.
- **Where to set them:** once, in the app's own place for headers (`headers()` in `next.config.js`, Next.js `middleware.ts`, `helmet()` in Express, or the CDN/ALB response-headers policy), not in each route.
- **Never replace a header the app already sets.** An existing CSP stays as it is: add `frame-ancestors` to it only if it has none, and tell the developer in one line rather than rewriting their policy. A CSP that breaks the app is worse than none.
- If the app has no central place for headers and adding one is a bigger change than this phase should make, set the two route headers and list the page headers in the §9 wrap-up as a recommended follow-up.

**Link to it.** Anywhere the app wants a "see plans / upgrade" affordance, use a plain link -- no client component, no `'use client'`:

```tsx
// e.g. app/nav.tsx or the <nav> in app/layout.tsx (stays a server component)
import Link from 'next/link';

<Link href="/billing/plans" prefetch={false}>Upgrade</Link>
// or, outside Next.js: <a href="/billing/plans">Upgrade</a>
```

**Match the app's look.** It is the app's own link, so style it like any other nav entry. Don't rebuild the pricing page to "match": the page is hosted.

**Link it into the app's navigation.** A route nobody can reach is useless. Find how the app exposes navigation (`app/nav.tsx`, `components/Nav*`, `Header*`, a `<nav>` in `layout.tsx`, or a `LINKS` array) and surface **both** links so users can reach plans and their billing portal:

- a **"Pricing"** / "Upgrade" link to `/billing/plans` (§4.5), and
- a **"Manage subscription"** link to `/billing/portal` (§4.6).
- Make the edit **additive** (insert; don't restructure the nav) and show the diff. Both are permanent, always-visible entries -- they don't hide on route or subscription status (the hosted pages handle the unsubscribed/subscribed states themselves). A signed-out user who follows one gets the route's 401; show the links only in the signed-in nav if the app has one.
- If there's no nav component, add them to the root `layout.tsx` header, or note it in the summary so the developer places them.

**API-key products with no end-user login.** The redirect routes assume a browser session. When customers reach the app only with an API key (an infrastructure API, a CLI), add an API-key-authenticated endpoint instead (e.g. `POST /v1/billing-sessions`) that resolves the key to the Phase 1 `userId`, mints the pricing and billing-portal sessions server-side, and returns the two URLs in JSON with `Cache-Control: no-store`; the app's dashboard, CLI or docs open them. Rate-limit it and never return a session for a key that does not resolve.

**AWS WAF in front of public billing endpoints (recommend; don't create).** A public, key-authenticated endpoint such as `POST /v1/billing-sessions`, and the admin dashboard route, are worth a web application firewall as defense in depth, on top of the per-user and per-key limits. When the app is served through CloudFront, an Application Load Balancer or API Gateway, recommend an AWS WAF web ACL with a rate-based rule scoped to these paths and the AWS managed rule groups (the core rule set and known bad inputs). Say it once, in the §9 wrap-up's recommended follow-ups. Don't create a web ACL or change the app's infrastructure in this skill: WAF has its own monthly and per-request charges, which the developer decides on. If the app isn't behind one of those services, skip the recommendation.

**Logging and alarms on the billing surfaces (recommend; don't create).** WAF and headers block some abuse; logs and alarms are how the developer sees the rest. Recommend access logs for `POST /v1/billing-sessions`, the `/billing/*` routes and the admin dashboard (the load balancer's, CloudFront's or API Gateway's access logs where the app has one, otherwise the app's own request log), CloudWatch alarms on spikes of 401, 429 and 5xx responses on those paths, and a CloudTrail trail on the account so changes to plans and seller registration have a record. These logs can hold user ids, client IPs and billing session URLs, so recommend encrypting them at rest with a KMS key (a CloudWatch Logs log group key; SSE-KMS for the trail's log files), keeping request bodies, headers carrying credentials or session tokens, and the developer's business details out of the logged fields, and limiting who can read them. Say it once, in the §9 wrap-up's recommended follow-ups. Don't create log groups, alarms or trails in this skill: they have their own charges, which the developer decides on. Skip it when the app already logs and alarms on those routes.

### 4.6 Billing portal route (`GET /billing/portal`)

The customer billing portal -- current plan, usage, estimated charges, invoices, change/cancel -- is **hosted by AWS App Monetization**. Your app does not build a "My subscription" page. Add the twin of §4.5 at `app/billing/portal/route.ts`, with the same rules and guards (204 for a prefetch, 401 without a user, the per-user mint limit, a fresh session per request, 302 with `HOSTED_REDIRECT_HEADERS`, a failure redirected to `BILLING_UNAVAILABLE_PATH`, no cookies, the URL never logged):

```typescript
import { NextResponse } from 'next/server';
import * as monetize from '@/lib/monetize';
import { appOrigin } from '@/lib/app-origin';

export const dynamic = 'force-dynamic';

const SESSION_SECONDS = 60 * 60 * 8; // match your auth-session length; the service caps it at 86400 (24h)

const unavailable = () =>
  new Response(null, { status: 303, headers: { ...monetize.HOSTED_REDIRECT_HEADERS, Location: monetize.BILLING_UNAVAILABLE_PATH } });

export async function GET(req: Request) {
  if (monetize.isPrefetchRequest((n) => req.headers.get(n))) {
    return new Response(null, { status: 204, headers: monetize.HOSTED_REDIRECT_HEADERS });
  }
  // From the verified session ONLY -- never searchParams, the body, a header or a path parameter.
  const userId = /* the app's identity pattern, e.g. (await auth())?.userId */ '';
  if (!userId) return NextResponse.json({ error: 'Unauthorized' }, { status: 401 });
  if (!monetize.allowHostedMint(userId)) return unavailable();
  try {
    const origin = await appOrigin();
    const { url } = await monetize.createBillingPortalSession(userId, {
      returnUrl: `${origin}/`,
      refreshUrl: `${origin}/billing/portal`,
      sessionDurationSeconds: SESSION_SECONDS,
    });
    return NextResponse.redirect(url, { status: 302, headers: monetize.HOSTED_REDIRECT_HEADERS });
  } catch {
    console.error('AppMonetization: hosted-session mint failed');
    return unavailable();
  }
}
```

Link it from a signed-in area (account menu, settings, a "Manage subscription" nav entry): `<Link href="/billing/portal" prefetch={false}>Manage subscription</Link>`. The hosted portal renders the current plan, per-metric usage, estimated charges, and invoices -- none of which the app computes or renders.

**Cancel and plan changes happen on the hosted portal**, so the app does not need a `cancelSubscription` route or a per-plan checkout route. (`cancelSubscription`, `createSubscriptionCheckout` and `createOneTimeCheckout` remain in `lib/monetize.ts` for apps that deliberately build their own portal -- a hand-rolled subscribe acts on exactly one member of the returned outcome (`paymentRequired` | `paymentNotRequired` | `planSelectionRequired`), **not** a flat `checkoutUrl`; one-time purchases take an `items[]` cart -- see `references/sdk-reference.md` -- but the default hosted path does not use them.)

### 4.6c Route smoke test -- required

What the app owns and must test is the two redirect routes. Generate `__tests__/billing-routes.test.ts` (or the app's test convention). It calls each route's `GET` handler directly under plain Vitest, mocking only the hosted-session calls in `lib/monetize.ts` (the rest of the module, including `isTrustedHostedUrl` and `HOSTED_REDIRECT_HEADERS`, stays real) and the app's identity source. Set `APP_ORIGIN` so `appOrigin()` never reads request headers.

```typescript
import { describe, it, expect, vi, beforeEach } from 'vitest';

// The app's identity source -- mock whatever the routes import for the session (here, an auth() helper).
vi.mock('@/auth', () => ({ auth: vi.fn() }));
vi.mock('@/lib/monetize', async (importOriginal) => ({
  ...(await importOriginal<typeof import('@/lib/monetize')>()),
  createPricingSession: vi.fn().mockResolvedValue({ url: 'https://us-east-2.appmonetization.aws.com/pricing#lt=p' }),
  createBillingPortalSession: vi.fn().mockResolvedValue({ url: 'https://us-east-2.appmonetization.aws.com/billing-portal#lt=b' }),
}));

import { auth } from '@/auth';
import { isTrustedHostedUrl, createPricingSession, createBillingPortalSession, BILLING_UNAVAILABLE_PATH } from '@/lib/monetize';
import { GET as plans } from '@/app/billing/plans/route';
import { GET as portal } from '@/app/billing/portal/route';

const nav = (path: string, headers: Record<string, string> = {}) => new Request(`https://app.example${path}`, { headers });
let n = 0;
const signIn = () => vi.mocked(auth).mockResolvedValue({ userId: `user-${++n}` } as never); // fresh user: own rate-limit bucket

beforeEach(() => {
  vi.clearAllMocks();
  process.env.APP_ORIGIN = 'https://app.example';
});

describe.each([
  ['/billing/plans', plans, createPricingSession],
  ['/billing/portal', portal, createBillingPortalSession],
] as const)('GET %s', (path, GET, mint) => {
  it('answers 401 and mints nothing without a signed-in user', async () => {
    vi.mocked(auth).mockResolvedValue(null as never);
    const res = await GET(nav(path));
    expect(res.status).toBe(401);
    expect(res.headers.get('location')).toBeNull();
    expect(res.headers.get('set-cookie')).toBeNull();
    expect(mint).not.toHaveBeenCalled();
  });

  it('answers 302 to the hosted URL with Cache-Control: no-store for a signed-in user', async () => {
    signIn();
    const res = await GET(nav(path));
    expect(res.status).toBe(302);
    expect(isTrustedHostedUrl(res.headers.get('location') ?? '')).toBe(true);
    expect(res.headers.get('cache-control')).toBe('no-store');
    expect(res.headers.get('set-cookie')).toBeNull();
  });

  it('answers a prefetch with 204 and mints nothing', async () => {
    signIn();
    for (const h of [{ 'sec-purpose': 'prefetch' }, { purpose: 'prefetch' }, { 'next-router-prefetch': '1' }]) {
      expect((await GET(nav(path, h))).status).toBe(204);
    }
    expect(mint).not.toHaveBeenCalled();
  });

  it('sends the browser back into the app when the mint fails', async () => {
    signIn();
    vi.mocked(mint).mockRejectedValueOnce(new Error('boom'));
    const res = await GET(nav(path));
    expect(res.status).toBe(303);
    expect(res.headers.get('location')).toBe(BILLING_UNAVAILABLE_PATH);
  });

  it('stops minting for a user past the per-user limit', async () => {
    signIn();
    const statuses = [];
    for (let i = 0; i < 12; i++) statuses.push((await GET(nav(path))).status);
    expect(statuses.filter((s) => s === 302).length).toBe(10);
    expect(statuses.at(-1)).toBe(303);
  });
});

it('passes https returnUrl/refreshUrl and the session length', async () => {
  signIn();
  await plans(nav('/billing/plans'));
  expect(createPricingSession).toHaveBeenCalledWith(expect.any(String), expect.objectContaining({
    returnUrl: expect.stringMatching(/^https:\/\//),
    refreshUrl: expect.stringMatching(/^https:\/\//),
    sessionDurationSeconds: expect.any(Number),
  }));
});
```

**Assertion checklist (whatever the harness):**

1. **Unauthenticated → 401.** No `Location`, no cookie, and nothing minted.
2. **Authenticated → 302.** `Location` is on the hosted origin (`isTrustedHostedUrl(location)` from `lib/monetize.ts` returns true) and `Cache-Control` is `no-store`.
2a. **Prefetch → 204, nothing minted; failed mint or past the per-user limit → 303 to `BILLING_UNAVAILABLE_PATH`.**
3. **Return URLs passed.** Each mint call carries `returnUrl`, `refreshUrl` and `sessionDurationSeconds`.
4. **No cookie or web-storage writes.** The routes set no `Set-Cookie`, and nothing the recipe generates calls `localStorage.setItem` / `sessionStorage.setItem`.
5. **Grep-negative sanity check -- scoped to the files THIS recipe generates.** The scan runs over `GEN_FILES` only (the recipe's own output), NOT over all of `src app lib`, so an unrelated app cookie like `document.cookie = 'theme=dark'` or an unrelated `jar.set('xsrf', ...)` cannot trip it. The app-wide legacy-name gate in Step 8 catches a legacy cookie or helper left anywhere else in the app. Fail the build on any hit of these four patterns:
   - `document\.cookie\s*=` -- any browser-side cookie write (any name) in the generated files.
   - `\.set\(\s*['"]mai_` -- any `mai_*` cookie write through a `.set(` helper, which catches `cookies().set('mai_...')`, `(await cookies()).set('mai_...')`, and Express `jar.set('mai_...', ...)`.
   - `res\.cookie\(\s*['"]mai_` -- Express `res.cookie('mai_...', ...)` writes.
   - `(local|session)Storage\.setItem` -- any `localStorage.setItem(...)` or `sessionStorage.setItem(...)` call, which stores the value JavaScript-readably in the same way a non-HttpOnly cookie does.
   Any hit is a regression against CWE-522. Example:

   ```bash
   # List the files THIS recipe generated (or modified). Add/remove to match the recipe's output.
   GEN_FILES=(
     # Next.js
     app/billing/plans/route.ts
     app/billing/portal/route.ts
     lib/app-origin.ts
     # Express
     src/lib/app-origin.ts
     src/middleware/entitlement.ts
     src/routes/billing.ts
   )
   # Only scan files that actually exist (the recipe generates one platform's files, not both).
   SCAN=()
   for f in "${GEN_FILES[@]}"; do [[ -f "$f" ]] && SCAN+=("$f"); done
   if (( ${#SCAN[@]} > 0 )) && rg -nE "document\.cookie\s*=|\.set\(\s*['\"]mai_|res\.cookie\(\s*['\"]mai_|(local|session)Storage\.setItem" "${SCAN[@]}" 2>/dev/null; then
     echo "legacy-cookie regression: billing routes must not write cookies or web storage" >&2
     exit 1
   fi
   ```

If the app already has `vitest`, use the version it has installed -- reuse it rather than adding another. Only add `vitest` if it's absent, and then at the exact version `npm install -D --save-exact vitest@5.1.0`, never a range or `latest`. If npm reports a peer-dependency conflict with the app's toolchain (esbuild / vite), don't force it and don't switch to another version: tell the developer and leave the test file for them to run. If the app's `vitest` config does not resolve the `@/` alias, use the relative paths the app's other tests use.
### 4.7 Environment Config (`.env.monetization`)

`lib/monetize.ts` derives live vs sandbox from `MONETIZATION_APP_ID` and rejects a raw `-shadow` id (§4.1, `references/sdk-reference.md`). Write the ARN the developer already chose at Configure (`configureOutput.deployTarget`, Phase 5 section 9b) as the active `MONETIZATION_APP_ID`; the other ARN stays as the commented alternate line. There is no second confirmation here -- the choice was made in Phase 5, and live with unpublished plans charges nobody (publishing is the real money gate, confirmed at publish time in the `/aws-app-monetization live` / `publish` flow). If `deployTarget` is `'live'`, make the live line active and comment the sandbox one; otherwise (the default) sandbox is active and live is the commented alternate.

```
# Sandbox: test the full experience, including checkout, with no real charges.
# Live: real customers, real charges. To switch, swap which line is commented and redeploy.
MONETIZATION_APP_ID={sandboxArn}                   # sandbox
# MONETIZATION_APP_ID={liveArn}                    # live
NEXT_PUBLIC_MONETIZATION_APP_ID={appId}            # bare app id ONLY: Next.js inlines every NEXT_PUBLIC_* value into
                                                     # the browser bundle, so never put the ARN (it embeds the account
                                                     # id) here. Live vs sandbox is the server-side switch on
                                                     # MONETIZATION_APP_ID above; this public id is identical either way.
# No region or endpoint line: lib/monetize.ts calls us-east-2 and the AWS SDK resolves the endpoint.
MONETIZATION_ENFORCE=true                          # entitlement enforcement (§4.4). Set to 'false' to skip the gate
                                                     # while testing metering; unset or any other value enforces.
```

**Commit `.env.monetization` -- do not gitignore it.** It holds no secrets: the app-identity ARNs and the enforcement flag are non-sensitive. Gitignoring it breaks CI that runs your IaC synth from a clean checkout, because the synth reads this file -- so it MUST be committed. If the app already gitignores `.env*`, add a `!.env.monetization` exception so the pattern still ignores real secret env files while committing this one, and show the developer the diff:

```diff
  # .gitignore
  .env*
+ !.env.monetization
```

> **`lib/monetize.ts` loads this file (§4.1) from the process's working directory — no manual copy in local dev.** Real env vars / `.env.local` take precedence, so **in production, set real env vars** rather than relying on this file.
>
> **Three things to get right when running the app:**
>
> - **No region or endpoint to set.** `lib/monetize.ts` calls `us-east-2` and the AWS SDK resolves the endpoint, so don't add `MONETIZATION_REGION`, `MONETIZATION_ENDPOINT` or a region literal anywhere in the app, and don't make it follow the app's `AWS_REGION`.
> - **Real env vars win over this file.** `lib/monetize.ts` loads `.env.monetization`, but only fills keys not already set. In a deployed environment set `MONETIZATION_APP_ID` and `APP_ORIGIN` (the app's public `https://` origin) as real env vars. The deployed role can run in any AWS region; the calls go to `us-east-2` regardless.
> - **`lib/monetize.ts` needs AWS credentials at runtime.** It signs requests with the app's resolved AWS credentials (the execution role in production, or your local credential chain in `npm run dev`). Locally, if you have both a profile and static keys set, the profile takes precedence — make sure whichever one you intend is the one that resolves. The role/user must carry the runtime IAM actions from Phase 5.

### 4.8 Runtime IAM Policy — inject into IaC, else hand over

The app's execution role must be allowed to make the AWS App Monetization runtime calls, or every entitlement/metering/checkout call fails at runtime with `AccessDenied`. Phase 5 built the exact policy and passed it in `configureOutput.iamPolicy` (`{ actions, resources, json }`, with `{arnNamespace}` already substituted -- `resources` is `["*"]` for now, since the service does not yet authorize on the app ARN; see Phase 5 section 9). Deliver it based on what the app has -- **prefer injecting it into the app's own infrastructure-as-code so the developer never copy-pastes into a console:**

**If the app has IaC** (Phase 1's `AppAnalysisOutput` found a `template.yaml`/`*-stack.ts`/`*.tf`/`serverless.yml`/`cdk.json`) → add the policy to the **execution role of the compute that runs the app** (the Lambda function, ECS task, App Runner service, etc. — the role whose credentials `lib/monetize.ts` signs with at runtime). Match the framework and add it **additively** (don't rewrite existing statements); show the diff:

- **AWS CDK (`*-stack.ts`)** — add a statement to the function/task role:

  ```typescript
  myFunction.addToRolePolicy(new iam.PolicyStatement({
    actions: [ /* configureOutput.iamPolicy.actions */ ],
    resources: [ /* configureOutput.iamPolicy.resources -- ["*"] for now (Phase 5 section 9) */ ],
  }));
  ```

- **SAM / CloudFormation (`template.yaml`)** — add a `Policies:` entry under the function's `Properties` (or an `AWS::IAM::Policy` attached to the role):

  ```yaml
  Policies:
    - Statement:
        - Effect: Allow
          Action: [ ...actions ]
          # configureOutput.iamPolicy.resources -- "*" for now (Phase 5 section 9)
          Resource: "*"
  ```

- **Serverless Framework (`serverless.yml`)** — add to `provider.iam.role.statements` (or `provider.iamRoleStatements` on older versions).
- **Terraform (`*.tf`)** — add an `aws_iam_role_policy` (inline) referencing the app's role, or an `aws_iam_policy` + `aws_iam_role_policy_attachment`.

**Pick the right role.** Attach to the role of the compute that actually runs this app — not a random role, and don't create a brand-new role if the app already has an execution role. If you genuinely can't identify which role the app runs under from the IaC, don't guess — fall back to handing over the JSON (below) and say which role it needs to go on.

**If the app has no IaC** (or the execution role isn't identifiable, or the developer manages IAM separately) → present the policy JSON (`configureOutput.iamPolicy.json`) and tell them to attach it to their app's execution role. This is the manual fallback — same policy, just not auto-wired.

> **The runtime `Resource` is `*` for now** (Phase 5 section 9): the service does not yet authorize on the app ARN, so an ARN-scoped resource is denied and the runtime call fails. When ARN-based authorization ships and the resource is scoped to the app ARNs, its region is `us-east-2` (the AWS App Monetization region), not the app's own `AWS_REGION` -- don't rewrite it to match the app.

### 4.9 Developer dashboard (OPTIONAL — offer, don't inject by default)

After the integration is complete, **offer** the developer a lightweight, read-only "how is my monetization doing" page — subscribers per tier and derived MRR. Keep it deliberately minimal (one page, one server route, no charts, no date pickers). **Only inject it if the developer says yes** — it exposes revenue data, so it must not be added silently.

**Three hard rules:**

1. **Admin-gate it.** This page shows *all users'* subscription state and total revenue. It MUST be behind the app's existing auth AND restricted to an operator/admin identity — never reachable by a normal end user. Reuse the app's auth (the Phase 1 `userIdentity` pattern); gate on an explicit admin check (an allowlist of admin user ids / an `isAdmin` claim / an env var like `MONETIZATION_ADMIN_IDS`). If you cannot identify an admin distinction in the app, say so and have the developer confirm who may see it rather than shipping it open.
2. **Grant the one extra IAM action this page needs.** The dashboard calls `ListSubscriptions`, which the base runtime policy (Phase 5 §9) deliberately omits — every other injected call uses per-user `GetSubscription`, so cross-user `ListSubscriptions` is only granted when this optional page is actually added. If you inject the dashboard, **append** `appmonetization:ListSubscriptions` to the policy you deliver in §4.8 (it is NOT in `configureOutput.iamPolicy` from Phase 5 — add it to the `Action` list of the same statement, whose `Resource` stays `"*"` per §4.8, since an app-ARN-scoped grant is denied today); without it the route fails at runtime with `AccessDenied` (502). Because §4.9 (Step 6b) runs before the IAM wiring (Step 7a), fold this in when you inject the policy. If the developer declines the dashboard, leave it out.
3. **Derive the numbers from confirmed API calls only** — do NOT invent a usage/analytics feed. `lib/monetize.ts` wraps neither call, so send them on its client (`monetization()` returns `{ client, app }`; pass `appId: app.appId, scope: app.scope`):
   - `ListSubscriptionsCommand` → `{ items: SubscriptionSummary[] }` (paginate `nextToken`); each item has an optional `planId` and an `effectiveAt`, and **no cancellation field**. An item reflects the user's latest scheduled state: once a cancellation is scheduled its `planId` is absent (and `effectiveAt` is when the cancellation takes effect); a scheduled plan change shows the new `planId`. Count only items that have a `planId`, grouped by `planId`. This is forward-looking MRR: a user who has cancelled drops out at once, even while they finish the paid period.
   - `ListPlansCommand` → `{ plans: Plan[] }` (the published plans for a live app); a plan's flat fee is `plan.definition.subscriptionPrice.amount` — a **decimal dollar string** (e.g. `"19.99"`), not cents.
   - **MRR = Σ (active subscribers per plan × that plan's monthly fee)**. The amount is already dollars (`parseFloat` the decimal string) — no cents→USD conversion. A plan's `definition.billingCycle` is `MONTHLY` or `ANNUAL`: an `ANNUAL` plan's `subscriptionPrice` is charged once a year, so divide it by 12 before summing, or each annual subscriber counts about 12 times. Do the arithmetic with `python3` at generation time only for the example; the injected route computes it in-language at request time.

Do **not** add a per-metric "usage this month" column unless you've confirmed the API actually exposes app-wide usage counts — the subscription/plan calls above do not, and a fabricated column is worse than none.

**Express shape (read-only route):**

```typescript
import { ListPlansCommand, ListSubscriptionsCommand } from "@aws-sdk/client-appmonetization";
import { monetization } from "./lib/monetize";
// GET /monetization/admin — admin-only. Reuse the app's auth + an admin allowlist.
app.get("/monetization/admin", requireAuth, requireAdmin, async (_req, res) => {
  try {
    const { client, app: mai } = monetization();
    const [subsRes, plansRes] = await Promise.all([
      client.send(new ListSubscriptionsCommand({ appId: mai.appId, scope: mai.scope })), // paginate nextToken for large apps
      client.send(new ListPlansCommand({ appId: mai.appId, scope: mai.scope })),
    ]);
    const counts: Record<string, number> = {};
    for (const s of subsRes.items ?? []) {
      // List items carry no cancellation field: a cancelled subscription (scheduled or in effect)
      // has no planId, so count only items with a planId (forward-looking MRR).
      if (s.planId) counts[s.planId] = (counts[s.planId] ?? 0) + 1;
    }
    const rows = (plansRes.plans ?? []).map((p) => {
      // PlanDefinition: base fee is definition.subscriptionPrice.amount, a decimal dollar string ("19.99"),
      // charged once per definition.billingCycle (MONTHLY or ANNUAL). MRR is monthly, so an annual fee counts 1/12.
      const priceUsd = p.definition?.subscriptionPrice?.amount ? parseFloat(p.definition.subscriptionPrice.amount) : 0;
      const monthlyUsd = p.definition?.billingCycle === "ANNUAL" ? priceUsd / 12 : priceUsd;
      const subs = counts[p.planId ?? ""] ?? 0;
      return { plan: p.definition?.name ?? p.planId, cycle: p.definition?.billingCycle, subs, priceUsd, mrr: subs * monthlyUsd };
    });
    const totalMrr = rows.reduce((a, r) => a + r.mrr, 0);
    res.json({ rows, totalMrr });
  } catch {
    // Fixed-string log and a generic body: the raw error can carry request internals or resource ids.
    console.error("AppMonetization: admin dashboard read failed");
    res.status(502).json({ error: "dashboard_unavailable" });
  }
});
```

`requireAdmin` is a small middleware the developer confirms (e.g. checks `req.user` against `MONETIZATION_ADMIN_IDS`). For a Next.js app, the equivalent is an admin-gated route handler at `app/api/monetization/admin/route.ts` returning the same shape, rendered by a plain server component.

---

## 5. Agent Execution Logic

### Step 0: Preflight — is this a fresh integration or is AWS App Monetization already wired in?
Before generating anything, check whether the app already has AWS App Monetization code or other metering in place — the same "don't clobber what's there" discipline Phase 5 applies to the backend. Scan for: an existing `lib/monetize.ts` or an `@aws-app-monetization/sdk` import (an integration made by an earlier skill build), prior `meter`/`putEvent`/`checkEntitlement` calls, an existing `/billing/plans` / `/billing/portal` route or a prior hosted-page launcher (`pricing-session` / `billing-portal-session` routes), a hand-built `/pricing` or `/subscription` page the developer wrote themselves, and other billing/metering (`stripe`, `recordUsage`, a custom `meter(`) — see §6 for the detection table.

- **Fresh** (no AWS App Monetization code, no conflicting metering) → proceed with full injection (Steps 1+).
- **Existing billing from another provider** (Phase 1 `existingBilling`) → follow `existingBillingChoice` from `.monetize/integration.json` (Phase 5 §3: `replace`, `side_by_side` or `plans_only`). With no recorded choice, ask before adding any gate, and write `MONETIZATION_ENFORCE=false` until the developer answers (unset, or any value but `false`, enforces; §4.4): a second gate double-blocks paying customers and two meters can double-charge them. `plans_only` writes `MONETIZATION_ENFORCE=false`; `side_by_side` checks the existing subscription before `checkEntitlement` and meters only users without one.
- **Already wired / something's there** → don't blindly re-inject. Tell the developer what you found, and make only the edits needed to bring the integration in line with the current plans/metrics (add a gate to a newly-billable route, update a metric's `eventType`, add a missing `/billing/plans` link, etc.). Show the diffs. When in doubt about overwriting existing integration code, ask.
  - **An existing `lib/monetize.ts`:** compare its second line, the version marker (`// aws-app-monetization helper vN`), with [`assets/monetize.ts`](../assets/monetize.ts). A copy is outdated when the marker is lower or missing, or when it differs from the asset in any other way. Tell the developer it is outdated, offer to replace it with the current asset, and replace it only if they say yes (a fix to the asset reaches an app only this way). After replacing it, re-check the call sites against `references/sdk-reference.md`, since a newer version can add exports the routes should use.
  - **An app on `@aws-app-monetization/sdk`** (an earlier skill build) is integrated: don't migrate it unasked. Make the needed edits in the style its code already uses. Offer the move to `lib/monetize.ts` once, as an option, and do it only if the developer says yes.

This keeps a re-run of Phase 6 on an already-integrated app safe and additive rather than duplicating files or clobbering hand-edits.

### Step 1: Create branch

```bash
git checkout -b feat/monetization-integration
```

### Step 2: Add the dependency
`lib/monetize.ts` has one dependency, the AWS SDK client for AWS App Monetization. Install it from the app's normal registry; it needs no registry configuration or token:

```bash
npm install --save-exact @aws-sdk/client-appmonetization
```

`--save-exact` records the exact version npm installed in `package.json` (no `^` range), so a later `npm install` can't move the app to a release nobody reviewed. The lockfile pins it too. If the app already depends on `@aws-sdk/client-appmonetization`, keep its version.

That is the only package this path adds (Vitest, if the app lacks a test runner, comes in Step 6a). `lib/monetize.ts` requires **Node.js 24 or later**.

### Step 2a: (Next.js only, and only if the build fails) Mark the client as a server external package
Don't add this by default. If Step 8's build fails because Next.js tried to bundle the AWS SDK client (`Module not found: Can't resolve 'node:os'` / `node:http`, or a webpack error naming `@aws-sdk/*` or `@smithy/*`), add the client to `serverExternalPackages` in `next.config.js` so Next leaves it as a runtime require, then rebuild. This is additive:

```javascript
/** @type {import('next').NextConfig} */
const nextConfig = {
  // ...existing config...
  serverExternalPackages: ['@aws-sdk/client-appmonetization'],
};
module.exports = nextConfig;
```

If the app is on Next.js ≤ 14, the equivalent key is `experimental.serverComponentsExternalPackages`. Skip this step for non-Next.js frameworks (Express, Vite) — they don't bundle server dependencies this way.

### Step 3: Copy `lib/monetize.ts` (§4.1)
Copy [`assets/monetize.ts`](../assets/monetize.ts) verbatim to `lib/monetize.ts` (or `src/lib/monetize.ts` when the app keeps its code under `src/`). **Do not edit the copied file.** If the app's path alias is not `@/` → the app root, adjust the import paths in the files that import it, not the file itself.

### Step 4: Modify each billable route
For each `BillableAction` from Phase 1:

1. Resolve `userId` using the app's identity source from Phase 1 (`userIdentity.extractionPattern` — session/auth/JWT/API-key/tenant). Use that exact pattern; don't invent one, and never fall back to a fixed placeholder (that shares one quota/subscription across all users). If it can't be resolved on a request, reject with 401.
2. **Add the entitlement gate before the paid work** (§4.4), after `userId` is resolved — `checkEntitlement(userId, eventType)` with the action's name; return 403 on any decision other than `ALLOW`. That is the top of the handler when the route is one action. When the route decides which billable action runs mid-request (a chat route where the model picks research, image generation or a tool), the action is not known at the top: put the gate where the choice is made - after the router, tool selection or model call that names the action, and before the call that does the paid work. Find that point by tracing from each billable action's paid call (the image API, the research loop) back up to the first place its name or flag is known. If the gate runs before the route has sent any bytes, return the usual 403 + `{ decision, upgradeUrl }`. If streaming has already started, the status is already 200: send the DENY as one event in the stream's own format carrying the same fields as the 403 body - `{ type: 'entitlement', decision: 'DENY', reason, upgradeUrl: '/billing/plans' }` - then end the stream without doing the paid work, and make the client's stream consumer hand that event to `handleEntitlementDeny` (§4.4b) so the user is still sent to `upgradeUrl`.
3. If it calls an AWS SDK client (Bedrock and other AI/inference calls especially) → call `reportAwsCall()` after each call (§4.2). Add a discrete `meter()` for the action's metric too.
4. Otherwise → add `meter()` at the end of the handler before the response (§4.3).
5. Show the diff.

### Step 5: (No separate middleware file.) Entitlement enforcement lives inside each billable route from Step 4 — see §4.4 for why in-route is the reliable path on Next.js. Do not create a `middleware.ts` that imports `lib/monetize.ts`. Same on Express: no billing middleware before the app's router; attach `requireEntitlement` per route (§8).

### Step 6: Wire the hosted pages (two redirect routes + two links)
The customer-facing pages are **hosted** -- do not hand-roll a pricing page, a subscription page, a plans view-model route, a `/api/subscribe` route, or an activation-polling page. **Never write the hosted URL to a cookie or web storage, and never log it**. Add the two redirect routes and link to them (section 4.5, section 4.6):

1. `lib/app-origin.ts` (section 4.5) -- plain module exporting `appOrigin()` (reads APP_ORIGIN; loopback-only Host fallback), imported by both routes.
2. `app/billing/plans/route.ts` (section 4.5) -- `GET`: 204 for a prefetch; 401 without a user; the per-user mint limit; otherwise `createPricingSession` and a 302 to the returned URL with `HOSTED_REDIRECT_HEADERS`. A throttled or failed mint 303s back to `BILLING_UNAVAILABLE_PATH`, and the app shows a short notice for `?billing=unavailable`. Writes NO cookies. (Express: section 8.)
3. `app/billing/portal/route.ts` (section 4.6) -- the same with `createBillingPortalSession`.
4. **Upgrade step for an existing seller app.** If the app was generated against an earlier skill build that stored hosted URLs in cookies at login, do a one-time cleanup in the SAME changeset:
   - Find every leftover with the app-wide legacy-name scan that Step 8 enforces as a build gate. Run the Step 8 item 5a block; its output lists every leftover.
   - Remove the login hook call (every `setMonetizationSessionCookies(...)` invocation and the function definition) AND the old `lib/monetization-session.ts` cookie writes (the billing routes above never touch cookies).
   - Remove any cookie write to `mai_pricing_url`, `mai_billing_portal_url`, `mai_pricing_url_expires_at` or `mai_billing_portal_url_expires_at` (the `.set(...)` or `res.cookie(...)` call that stores a hosted URL at login) and the matching `clearMonetizationSessionCookies` call at logout.
   - Expire the cookies already in buyers' browsers in the SAME change -- deleting the write does not clear a cookie a signed-in browser still holds (CWE-522). On the login AND logout responses, delete every cookie whose name starts with `mai_`. The new recipe writes no `mai_*` cookie, so this clears only what old builds left. If your app sets its own cookies whose names start with `mai_`, list them and skip them in the loop. Do not write the old cookie names anywhere in your source; Step 8 fails the build if any appear.

     ```ts
     // Next.js App Router (route handler or server action)
     import { cookies } from 'next/headers';
     const LEGACY_PREFIX = 'mai_';
     export async function expireLegacyMonetizationCookies() {
       const jar = await cookies();
       for (const c of jar.getAll()) if (c.name.startsWith(LEGACY_PREFIX)) jar.delete({ name: c.name, path: '/' });
     }
     ```

     ```ts
     // Express (needs cookie-parser so req.cookies is populated)
     const LEGACY_PREFIX = 'mai_';
     export function expireLegacyMonetizationCookies(req, res) {
       for (const n of Object.keys(req.cookies ?? {})) if (n.startsWith(LEGACY_PREFIX)) res.clearCookie(n, { path: '/' });
     }
     ```

     This expiry can be removed after one release: the old cookie's maxAge ended with the one-time hosted link (~10 minutes), so once every signed-in browser has passed through login once no stale cookie remains.
   - Say so in the Step 9 summary.
5. **Link to the routes** -- `<Link href="/billing/plans" prefetch={false}>` and `<Link href="/billing/portal" prefetch={false}>` on Next.js, or plain `<a href>` links elsewhere (section 4.5, section 4.6). No client component and no `'use client'` is needed.
6. **Surface both links in the app's nav** (section 4.5) -- find the nav/header (`app/nav.tsx`, `components/Nav*`, `<nav>` in `layout.tsx`, or a `LINKS` array) and add a "Pricing"/"Upgrade" entry linking to `/billing/plans` and a "Manage subscription" entry linking to `/billing/portal`, additively. Show the diff.

### Step 6a: Generate the route smoke test (section 4.6c) -- REQUIRED

Generate ONE test, `__tests__/billing-routes.test.ts` (per section 4.6c), for the surface the app owns: the two redirect routes. **No DOM tests, no `jsdom`, no RTL** (the hosted pages aren't the app's to test).

1. Mock only the hosted-session calls in `lib/monetize.ts` (keep the rest of the module real) and the app's identity source, and set `APP_ORIGIN`. Do NOT mock the route under test.
2. Assert the section 4.6c checklist: unauthenticated → 401 with nothing minted; authenticated → 302 with `Location` on the region's hosted origin (`isTrustedHostedUrl`) and `Cache-Control: no-store`; the mint call carries `returnUrl`/`refreshUrl`/`sessionDurationSeconds`; no cookie writes.
3. If the app already has `vitest`, use its installed version; only add `vitest` if it's absent, and then pinned exactly: `npm install -D --save-exact vitest@5.1.0` (a bare `npm install -D vitest` pulls whatever is latest). On a peer-dependency conflict, stop and tell the developer rather than forcing it or picking another version. Nothing else.

This test is part of the deliverable -- do not skip it, and if an assertion fails, fix the **route**, not the test.

### Step 6b: (OPTIONAL) Offer the developer dashboard (§4.9)
After the billing UI, **offer** — don't auto-inject — a read-only admin page showing subscribers per tier + derived MRR. Inject it only if the developer accepts, and only behind their auth + an admin gate (§4.9). Keep it to one route + one plain page. Skip silently if they decline.

### Step 7: Append to `.env.monetization` (§4.7) -- app identity + enforcement flag
Write the app identity and the enforcement flag (§4.7). Never add a region or endpoint line: the region is fixed in `lib/monetize.ts`, and the AWS SDK resolves the endpoint.

### Step 7a: Wire the runtime IAM policy (§4.8)

The app's execution role needs the runtime IAM policy from `configureOutput.iamPolicy` (built in Phase 5). **If the app has infrastructure-as-code, inject the policy directly into the IaC as a policy construct** — the developer shouldn't copy-paste JSON into a console. Use the IaC that Phase 1 discovered (`AppAnalysisOutput` — the `template.yaml`/`*-stack.ts`/`*.tf`/`serverless.yml` it found). See §4.8 for the per-framework construct and the fallback. Show the diff like any other edit.

### Step 8: Build & verify the app still compiles (REQUIRED — do not skip)

Injection modified the developer's codebase. Before showing a summary or opening a PR, **prove the app still builds** — never hand back a broken app. Run the app's own toolchain and fix anything the injection broke.

1. **Install dependencies** so imports resolve. `@aws-sdk/client-appmonetization` is declared in `package.json` (Step 2):

   ```bash
   npm install
   ```

2. **Type-check / build** using the app's existing script (detect from `package.json`):
   - Next.js → `npm run build` (or `npx --no-install tsc --noEmit` for a faster type-only check)
   - Express/Node TS → `npm run build` / `npx --no-install tsc --noEmit`
   - React SPA (Vite/CRA) → `npm run build` (or the app's `tsc --noEmit`)
2a. **Verify the runtime config resolves** (a clean build won't — `lib/monetize.ts` is lazy, so a missing `MONETIZATION_APP_ID` only throws on the first request). Run from the app root, where `.env.monetization` lives; adjust the path for `src/lib/monetize.ts`:

   ```bash
   npx --yes tsx@4.23.15 -e "import('./lib/monetize.ts').then(m => m.monetization()).then(({ app }) => console.log('✓ app resolved:', app.scope, app.region)).catch(e => { console.error('✗', e.message); process.exit(1); })"
   ```

   `✗ MONETIZATION_APP_ID is not set` → `.env.monetization` lacks the §4.7 lines, or the command ran outside the app root. Any other `✗` names the env value to fix (a malformed id or ARN, or an ARN region that differs from the endpoint's).
3. **If the build fails, FIX IT before proceeding.** Common injection breakages and fixes:
   - `MONETIZATION_APP_ID is not set` at runtime but the build was clean → the server's working directory has no `.env.monetization` and no real env var is set. A **runtime** config bug, not a build bug: set the env vars (§4.7).
   - `Module not found: Can't resolve 'node:os'` / `node:http` (or a webpack error naming `@aws-sdk/*` or `@smithy/*`) → Next.js is bundling the AWS SDK client. Add `serverExternalPackages: ['@aws-sdk/client-appmonetization']` to `next.config.js` (Step 2a). If this appears specifically in a middleware bundle, the fix is not a config change — `lib/monetize.ts` must not be imported from `middleware.ts`; enforce entitlement in-route instead (§4.4).
   - `Cannot find module '@aws-sdk/client-appmonetization'` → Step 2's install did not run in this package; install it where the server code's `package.json` is.
   - A type error inside `lib/monetize.ts` → the installed client is older than the copy expects; update `@aws-sdk/client-appmonetization` rather than editing the file.
4. **Re-run the build until it passes.** Only a clean build (exit 0) counts as done.
5. **Run the route smoke tests** generated in Step 6a (`npx --no-install vitest run --reporter=verbose` or the app's `npm test`). Every section 4.6c assertion must pass. A failing assertion means the generated route is wrong (dropped field, wrong status, missing header) -- fix the route and re-run; never weaken or delete the test to get to green.
5a. **Legacy-cookie upgrade gate (app-wide legacy-name scan) -- REQUIRED on the upgrade path.** After the Step 6 edits, run this. It fails the build if any legacy session-cookie or helper name survives anywhere in the app, in any language. No file is exempt:

```bash
LEGACY_RE='mai_(pricing|billing_portal)_url|set(Monetization|Pricing|BillingPortal)SessionCookies|clearMonetizationSessionCookies'
command -v rg >/dev/null 2>&1 || { echo "legacy-cookie gate needs ripgrep (rg) on PATH; install it and re-run" >&2; exit 1; }
ROOT=$(git rev-parse --show-toplevel 2>/dev/null || pwd)
git rev-parse --show-toplevel >/dev/null 2>&1 || ls "$ROOT"/package.json "$ROOT"/pyproject.toml "$ROOT"/requirements.txt "$ROOT"/setup.py "$ROOT"/go.mod "$ROOT"/Gemfile "$ROOT"/pom.xml "$ROOT"/build.gradle "$ROOT"/build.gradle.kts "$ROOT"/Cargo.toml "$ROOT"/composer.json "$ROOT"/mix.exs "$ROOT"/build.sbt "$ROOT"/*.csproj 2>/dev/null | grep -q . || { echo "legacy-cookie gate: run it inside the app's repository" >&2; exit 1; }
HITS=$(mktemp); ERR=$(mktemp)
rg -n --no-ignore --hidden --follow -g '!.git' -g '!node_modules' -g '!*.md' -g '!*.mdx' -g '!*.rst' -g '!*.txt' -g '!CHANGELOG*' -e "$LEGACY_RE" "$ROOT" >"$HITS" 2>"$ERR"; RG=$?
if [ "$RG" -gt 1 ] || [ -s "$ERR" ]; then echo "legacy-cookie gate: the scan did not complete; the gate did NOT run" >&2; cat "$ERR" >&2; rm -f "$HITS" "$ERR"; exit 1; fi
if [ -s "$HITS" ]; then echo "legacy-cookie regression: a legacy session-cookie name or helper is still in the app" >&2; cat "$HITS" >&2; rm -f "$HITS" "$ERR"; exit 1; fi
rm -f "$HITS" "$ERR"
```

Run it after the build in item 4 passes, from anywhere inside the app's repository, so build folders hold only code compiled from the cleaned source. It scans the whole repository, including ignored files; no file is exempt. A scan that cannot finish fails the gate: ripgrep reports every error it hits (an unreadable file, a symlink loop) on stderr and exits 2, and the gate fails on either signal.

<!-- markdownlint-disable MD029 -->

6. Report all three results honestly: `✓ build passed` + `✓ runtime config resolves (appId loaded from .env.monetization)` + `✓ N/N smoke tests passed` (with the route/page summary), or the exact error if you could not resolve it — do not claim success on a failing build, unresolved runtime config, or failing tests.
7. **Build complete:** the moment the build passes here, proceed to Step 8a's run-offer and the §9 wrap-up. A passing build is the signal that Inject actually completed.

<!-- markdownlint-enable MD029 -->

> This step is the difference between "the agent wrote some files" and "the agent shipped a working integration." Always build.

### Step 8a: Offer to run the app (ASK first — do not auto-run)

A clean build proves it compiles; **running proves the runtime config resolves against a live server** — it's what surfaces the `MONETIZATION_APP_ID is not set` / startup errors a lazy build can't (§4.1). So after the build passes, **offer** to start it — but don't launch unprompted (it's a long-running dev server on the developer's machine):

> "Build passes and config resolves. Want me to start it (`npm run dev`) so you can check `/billing/plans` redirects to your plans — or will you run it yourself?"

- **Yes** → start the app's own dev command in the background, wait for it to come up, and report the local URL. Watch the startup output: a runtime throw here (e.g. `MONETIZATION_APP_ID is not set`, a missing dep) is a real bug — fix it and rebuild **before** committing, don't hand back a broken app.
- **No** → continue to the summary (Step 9). Either way the developer owns the end-to-end click-through (§9).

### Step 9: Show summary of all changes

```
Changes made:
| File                                  | Change   | Purpose                              |
|---------------------------------------|----------|--------------------------------------|
| package.json                          | Modified | Added @aws-sdk/client-appmonetization |
| lib/monetize.ts                       | Created  | Verbatim copy of the skill's assets/monetize.ts |
| app/api/generate-report/route.ts      | Modified | Entitlement gate + reportAwsCall() + meter() |
| app/api/generate-summary/route.ts     | Modified | Entitlement gate + reportAwsCall() + meter() |
| app/api/save/route.ts                 | Modified | Entitlement gate + meter('save_document') |
| lib/app-origin.ts                     | Created | Plain module exporting appOrigin() (reads APP_ORIGIN; loopback-only Host fallback). Imported by the two billing routes. |
| app/billing/plans/route.ts            | Created | GET: 401 without a user; else mints a pricing session and 302s to it (Cache-Control: no-store). No cookies. |
| app/billing/portal/route.ts           | Created | GET: same, for the billing portal |
| lib/monetization-legacy-cookies.ts | Created | Upgrade path only: deletes every mai_* cookie by prefix; names no legacy cookie. |
| (login/auth callback)                 | Modified | For an existing seller app: remove setMonetizationSessionCookies call; delete mai_pricing_url / mai_billing_portal_url / *_expires_at cookie writes; delete every mai_* cookie on login and logout via lib/monetization-legacy-cookies.ts (legacy recipe). |
| app/nav.tsx (or layout/header)        | Modified | Links to /billing/plans ("Pricing"/"Upgrade") and /billing/portal ("Manage subscription") |
| __tests__/billing-routes.test.ts      | Created | Smoke test: unauthenticated -> 401; authenticated -> 302 to a trusted hosted URL with Cache-Control: no-store; no cookies (section 4.6c) |
| {infra stack file, if IaC present}    | Modified | Added AWS App Monetization runtime IAM policy to the app's execution role (§4.8) |
| .env.monetization                   | Created  | Environment configuration            |
```

> For an **Express** app the two billing routes live in `src/routes/billing.ts` and the links go in the app's own template/pages (section 8). Add a `next.config.js` row only if Step 2a was needed.

Include the build **and smoke-test** results from Step 8 (e.g. "✓ `npm run build` passed — 9 routes compiled · ✓ 3/3 smoke tests passed"). Then ask: "Review these changes. When you're ready, I'll commit and open a PR."

### Step 10: Commit and open PR
Stage only the files you created or modified (never `git add .`):

```bash
git add package.json package-lock.json lib/monetize.ts lib/app-origin.ts \
        app/billing/plans/route.ts app/billing/portal/route.ts \
        .env.monetization __tests__/billing-routes.test.ts
git add next.config.js   # only if Step 2a added serverExternalPackages
git add <the nav/layout file where you added the billing links>
git add <each modified route file>
# Only on the upgrade path, if Step 6 removed the legacy cookie writes and added the expiry lines:
git add lib/monetization-legacy-cookies.ts <the login/auth callback where you deleted the setMonetizationSessionCookies call / mai_* cookie writes and now call expireLegacyMonetizationCookies>
git add <the IaC file, if you added the IAM policy to it>   # e.g. lib/*-stack.ts, template.yaml, *.tf
git commit -m "Add AWS App Monetization billing integration"
gh pr create --title "Add AWS App Monetization billing integration"
```

---

## 6. Conflict Detection

Before modifying any file, check for existing billing/monetization patterns:

| Pattern | Detection | Action |
|---|---|---|
| Existing `stripe` import | grep for `from 'stripe'` | Flag: coexist or replace? |
| Existing metering | grep for `putEvent`/`recordUsage`/`meter(` | Flag: an AWS App Monetization call (`putEvent` from `@aws-app-monetization/sdk`, `meter` from `lib/monetize.ts`) is a prior integration (Step 0); another provider's is existing billing |
| Existing `middleware.ts` | check file exists | Leave it alone — entitlement is enforced in-route (§4.4), not in middleware. Don't import `lib/monetize.ts` from it. |
| Existing `/pricing` page | check route exists | The skill doesn't create one (the hosted page opens via `/billing/plans`). Leave a hand-built `/pricing` alone — just add the link where it fits; don't clobber it. |
| Existing `/subscription` or account page | check route exists | Same — don't clobber a hand-built account page; add the `/billing/portal` link into it (or the nav) rather than replacing it. |
| Existing `/billing/plans` / `/billing/portal` route, or a `pricing-session` / `billing-portal-session` route and launcher from an earlier skill build | grep | A prior hosted-page integration — bring it in line with current plans; don't duplicate the routes. |

---

## 7. Principles

- **Never overwrite silently.** Always show the diff before writing.
- **Match the developer's style.** Quotes, async/await vs `.then()`, import ordering.
- **Be additive.** Add alongside existing code; don't remove it.
- **`lib/monetize.ts` is copied, never edited.** It is the verbatim [`assets/monetize.ts`](../assets/monetize.ts) (§4.1); it constructs its client lazily, so importing it never throws during `next build`. Don't construct an `AppMonetizationClient` at module top level elsewhere either.
- **Always build before declaring done.** Injection isn't complete until the app compiles cleanly with the new code (Step 8). Never open a PR or report success on an unbuilt/broken app.
- **Use the real `lib/monetize.ts` surface** (see `references/sdk-reference.md`): `meter`, `reportAwsCall`, `checkEntitlement`, `createPricingSession`, `createBillingPortalSession`, plus `getSubscription`/`createSubscriptionCheckout`/`createOneTimeCheckout`/`cancelSubscription` for a deliberately hand-rolled UI, and `monetization()` (the client and app identity) for any operation it does not wrap, such as the analytics dashboard's list calls. Honor the shapes exactly — `checkEntitlement(userId, eventType)` takes the action name positionally and returns `{ decision: 'ALLOW' | 'DENY', reason, ... }`; `createPricingSession(userId, { returnUrl, refreshUrl })` and `createBillingPortalSession(userId, { returnUrl, refreshUrl })` both return `{ url, expiresAt? }` with `url` already checked against the trusted hosted origins (mint in the redirect route, then 302).
- **userId extraction:** use the app's existing identity pattern from Phase 1 (`session.user.id`, `auth().userId`, a JWT `sub`, an API-key→customer lookup, or `req.headers.get('x-user-id')` for headless/API apps). Never substitute a fixed placeholder — reject the request (401) if identity is missing.

---

## 8. Framework Adaptations

Section 4 assumes Next.js App Router. For other **JavaScript/TypeScript** frameworks (Express, a React SPA calling a Node backend, etc.), inject the same three integrations (metering + entitlement + the two hosted-page redirect routes) — every one imports the same verbatim `lib/monetize.ts` (`src/lib/monetize.ts` when the app keeps its code under `src/`). Non-JS stacks are out of scope (Phase 1 exits before reaching this phase).

### Express

An Express app gets the same pieces as section 4: metering and the entitlement gate in each billable route, and two GET routes that redirect to the hosted pages, with the same rules as section 4.5 (401 without a user, a fresh session per request, 302 with `HOSTED_REDIRECT_HEADERS`, no cookies, the URL never logged). The UI is plain links in the app's template. (A React SPA served by an Express backend links to the same routes.)

| # | File | Purpose |
|---|---|---|
| 1 | `package.json` | Add `@aws-sdk/client-appmonetization` (Step 2) |
| 2 | `src/lib/monetize.ts` | Verbatim copy of [`assets/monetize.ts`](../assets/monetize.ts) (section 4.1); it loads `.env.monetization` itself |
| 3 | `src/lib/app-origin.ts` | `appOrigin(req)`: the app's public origin for the return URLs (working) |
| 4 | `src/middleware/entitlement.ts` | `requireEntitlement` -- real `checkEntitlement`; on DENY a 403 pointing at `/billing/plans` (working) |
| 5 | `GET /billing/plans`, `GET /billing/portal` (`src/routes/billing.ts`) | Redirect routes: identity from the session (401 if missing), mint, 302 with `HOSTED_REDIRECT_HEADERS`, write no cookies (working) |
| 6 | links | "Upgrade" + "Manage subscription" links in the app's template (working) |
| 7 | `.env.monetization` | Env config |

**Metering (working):** call the helpers directly in each billable handler, after the work succeeds:

```typescript
import * as monetize from '../lib/monetize';

await monetize.meter(userId, 'generate_report');
// and after each AWS call the route makes, as in section 4.2:
// await monetize.reportAwsCall(userId, bedrock, 'ConverseCommand', response);
```

**Entitlement middleware (working):**

```typescript
// src/middleware/entitlement.ts
import { Request, Response, NextFunction } from 'express';
import * as monetize from '../lib/monetize';

// eventType is the billable action name (Phase 1), not a URL path.
export function requireEntitlement(eventType: string) {
  return async (req: Request, res: Response, next: NextFunction) => {
    // PSEUDOCODE -- app's Phase 1 identity (session/JWT middleware); not a raw client header (section 7).
    const userId = resolveUserId(req);
    if (!userId) return res.status(401).json({ error: 'Unauthorized' });
    try {
      const result = await monetize.checkEntitlement(userId, eventType);
      if (result.decision !== 'ALLOW') {
        // Point the client at the app's own /billing/plans route (below); nothing is minted here.
        return res.status(403).json({ error: result.reason?.code ?? 'NOT_ENTITLED', decision: 'DENY', upgradeUrl: '/billing/plans' });
      }
    } catch {
      // Fail closed on a service error (section 4.4 failure rule). Fixed-string log -- the raw error
      // object MUST NOT reach console (CWE-532).
      console.error('AppMonetization: entitlement check failed, denying request');
      return res.status(503).json({ error: 'BILLING_UNAVAILABLE' });
    }
    next();
  };
}
// usage: app.post('/api/generate-report', requireEntitlement('generate_report'), handler)
```

**App origin (`src/lib/app-origin.ts`):**

```typescript
// src/lib/app-origin.ts
import type { Request } from 'express';

/**
 * The app's public origin for the return URLs: the configured APP_ORIGIN (e.g. https://app.example.com),
 * which a deployed app must set. Only a local dev server (localhost / 127.0.0.1 / [::1], and only when
 * NODE_ENV !== 'production') may derive it from req.protocol + Host: the Host header is client-controlled,
 * so deriving it in a deployed app would let a caller choose where the hosted pages send users back to.
 * On a dev host that is not loopback (Cloud Desktop, a LAN IP, a container name, a tunnel), set APP_ORIGIN.
 */
export function appOrigin(req: Request): string {
  if (process.env.APP_ORIGIN) return new URL(process.env.APP_ORIGIN).origin; // throws on a malformed value
  const host = req.get('host') ?? '';
  if (process.env.NODE_ENV === 'production' || !/^(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$/.test(host)) {
    throw new Error('Cannot resolve the app origin: set APP_ORIGIN');
  }
  return `${req.protocol}://${host}`;
}
```

**Redirect routes (`src/routes/billing.ts`, working)** -- the Express equivalent of sections 4.5 and 4.6:

```typescript
// src/routes/billing.ts
import type { Express, Request, Response } from 'express';
import * as monetize from '../lib/monetize';
import { appOrigin } from '../lib/app-origin';

const SESSION_SECONDS = 60 * 60 * 8; // match your auth-session length; the service caps it at 86400 (24h)

/**
 * GET redirect route: identity ONLY from the app's verified session (never the query or a
 * client-supplied header such as x-user-id), 401 without one. Mints a fresh hosted session for the
 * caller alone on every request and 302s to it with Cache-Control: no-store. Writes no cookies and
 * never logs the URL. If the app's only identity is such a header (a headless/API app), skip these
 * routes and use the API-key endpoint in section 4.5 instead.
 */
function hostedRedirect(mint: typeof monetize.createPricingSession, path: string) {
  // Back into the app with a flag, never an error body: this is a full-page navigation.
  const unavailable = (res: Response) => res.set(monetize.HOSTED_REDIRECT_HEADERS).redirect(303, monetize.BILLING_UNAVAILABLE_PATH);
  return async (req: Request, res: Response) => {
    // A prefetch or link preview is not the user asking for billing: mint nothing.
    if (monetize.isPrefetchRequest((n) => req.get(n))) return res.set(monetize.HOSTED_REDIRECT_HEADERS).status(204).end();
    // From the verified session ONLY -- never req.query, req.params, req.body or a header such as
    // x-user-id (use what the auth middleware set, e.g. req.session / req.user).
    const userId = resolveUserId(req); // PSEUDOCODE -- the app's Phase 1 identity, as in requireEntitlement
    if (!userId) return res.status(401).json({ error: 'Unauthorized' });
    if (!monetize.allowHostedMint(userId)) return unavailable(res);
    try {
      const origin = appOrigin(req);
      const { url } = await mint(userId, {
        returnUrl: `${origin}/`,             // no checkout=; confirm with getSubscription, never the URL (section 4.5)
        refreshUrl: `${origin}${path}`,      // an expired link comes back here and gets a fresh one
        sessionDurationSeconds: SESSION_SECONDS,
      });
      res.set(monetize.HOSTED_REDIRECT_HEADERS);
      return res.redirect(302, url);
    } catch {
      // Fixed-string log -- never the URL or the raw error object (CWE-532).
      console.error('AppMonetization: hosted-session mint failed');
      return unavailable(res);
    }
  };
}

// Behind the app's existing session middleware, like any signed-in route:
export function mountBilling(app: Express) {
  app.get('/billing/plans', hostedRedirect(monetize.createPricingSession, '/billing/plans'));
  app.get('/billing/portal', hostedRedirect(monetize.createBillingPortalSession, '/billing/portal'));
}
```

**Links** -- add them into the app's existing template/nav:

```html
<a href="/billing/plans">Upgrade</a>
<a href="/billing/portal">Manage subscription</a>
```

There is no app-side plans list, subscription summary, usage assembly, or activation page in Express either -- the hosted pricing page and hosted billing portal render all of that. The app owns only metering, entitlement, and the two redirect routes.

**Smoke test still applies (section 4.6c / Step 6a).** Test the two routes with `supertest` (or the app's HTTP test helper): without a session → 401 and no `Location`; with one → 302, `Location` passes `isTrustedHostedUrl`, `Cache-Control: no-store`, no `Set-Cookie`. Mock only `createPricingSession` / `createBillingPortalSession` and the app's identity middleware, and run it in Step 8.

---

## 9. Final Wrap-Up (the end of the whole skill run)

This is the last thing the developer sees, so **close out the entire run, not just Phase 6.** Recap what the skill did end-to-end (analyzed → priced → created plans → wired code), then hand them a clear, honest picture: what's live, what they still need to do themselves, and how to verify it works. The developer should leave knowing exactly what's real, what's pending, and that **nothing is confirmed working until they run and test it locally.**

Assemble the message from what actually happened this run (pull real values from Phase 5's `ConfigureOutput` and Phase 6's file list — don't hardcode the example). Cover these parts:

**1. What the skill set up (recap the whole journey):**

```
🎉 {AppName} is monetized!

Here's everything I set up:

On AWS App Monetization (app {appId}, {region}):
  • {N} meters created as drafts — {meter names}
  • {N} plans created as drafts — {tier names + prices} (publish them when you are ready -- see "What to do next" below)
  • Seller registration — {status} (see follow-ups below if not ACTIVE)

In your code (branch {branch}, build ✓ passing):
  • Usage metering on {N} billable actions
  - Hosted pricing page -- a "Pricing"/"Upgrade" link to /billing/plans, which redirects the signed-in
    user to the AWS App Monetization hosted plan-selection page (a fresh session on every visit, no cookies)
  - Hosted customer billing portal -- a "Manage subscription" link to /billing/portal, which redirects to
    the hosted portal: current plan, usage, estimated charges, invoices, change/cancel
  • Entitlement enforcement (in-route) — gated routes return 403 + upgrade pointer when not entitled
  • .env.monetization with your real IDs
  • {Runtime IAM policy — added to your {IaC stack} so your execution role can call AWS App Monetization
     |  Runtime IAM policy — provided for you to attach (no IaC found to wire it into)}
```

**1b. What to do next -- print exactly one, by `configureOutput.deployTarget` and free-plan presence.**

After the recap above, print exactly one of four exclusive closings, by the developer's Configure choice (section 9b): C1 when `deployTarget` is `'sandbox'`; C2 when `deployTarget` is `'live'` and the plans are a mix (at least one free AND at least one paid); C3 when `deployTarget` is `'live'` and every plan is paid; C4 when `deployTarget` is `'live'` and every plan is free. The console link is a **deep link to this app's page** in the app's own region: `https://{region}.console.aws.amazon.com/appmonetization/products/{appId}?region={region}`, where `{appId}` is `configureOutput.appId` and `{region}` is `us-east-2`, the region every AWS App Monetization app is created in (`configureOutput.region`). For a **sandbox** deploy (C1) use `?mode=sandbox&region={region}`. Where a closing points at the **Payments and payouts** tab (the registration step in C2, C3 and C4), use that tab's deep link instead, which inserts `/payments` after `{appId}`: `https://{region}.console.aws.amazon.com/appmonetization/products/{appId}/payments?region={region}`; the plain app link opens on the Plans tab. Never hardcode a region, and do not otherwise alter the URL beyond substituting `{appId}` and `{region}`.

C1 -- deployTarget == 'sandbox':

> Your app is connected to the sandbox. To test it end to end:
>
> 1. Deploy the app.
> 2. Use it like a customer: trigger the actions you're metering, and subscribe to a plan. Use test card 4242 4242 4242 4242, any future expiry, any CVC -- nothing is charged.
> 3. In the AWS console, open your app and switch to Sandbox to see the subscription, and open Analytics for usage and revenue: https://{region}.console.aws.amazon.com/appmonetization/products/{appId}?mode=sandbox&region={region}
> The console's Test button previews your pricing page; the steps above test the real flow.
>
> When everything looks right, go live: tell me '/aws-app-monetization live' and I'll set up your real seller registration (the sandbox one used placeholder details), publish your plans and swap the two lines in .env.monetization. Paid plans can't be published until that registration is complete.

Skip the checkout test if the payout step got the sandbox `409` ("Sandbox mode is not available in this stage", Phase 5 §7): print step 2 as "Use it like a customer: trigger the actions you're metering." without the subscribe and test-card text, and print step 3 without "to see the subscription", since checkout gets the same `409` on that stage and no subscription is made.

Before you print C1 step 2, read `aws appmonetization get-app-payment-registration --region us-east-2 --app-id {appId} --scope sandbox --output json` again in the same turn. `ACTIVE`: print step 2 as written. `ResourceNotFoundException` (404): print it, and add "This uses the shared test seller if this stage has one; I can't check that from here. If checkout is refused (409), this stage has none: set up your test payout account first (Phase 5 §7) and I'll give you the link." `PENDING`: print step 2 without the subscribe and test-card text, and add "Checkout works after you finish the Stripe test setup with the link I gave you." `FAILED`: print it without them and say sandbox checkout is blocked for this app (Phase 5 §7). The sandbox `409` above: as that note says. The read fails or can't run: print it without them and say "I couldn't read the sandbox payment state ({the reason}), so I can't say whether checkout works yet."

C2 -- deployTarget == 'live' and a mix of plans (at least one free AND at least one paid):

> Your app is connected to live. Next:
>
> 1. Deploy the app.
> 2. Publishing is all-or-nothing, and your paid plans need payout registration first: finish the onboarding I started in setup (approval can take up to 72 hours). You can check it on your app's Payments and payouts tab in the console: https://{region}.console.aws.amazon.com/appmonetization/products/{appId}/payments?region={region}
> 3. Once registration is active, publish your plans: press Publish on your app in the console, or tell me 'publish' and I'll do it.

(For C2 and C3 only: if registration is already ACTIVE per the section 3 preflight read, skip the registration step and offer publish now. If this app was linked to the developer's registration on another app in section 7, use **this app's own** `status` from a fresh `GET /apps/{appId}/payment?scope=live`, never {otherAppName}'s: right after a link it's `PENDING`, and the step is finishing this app's payout setup with the link from section 7. If the developer is registered on another app but this app isn't linked (the section 7 other-apps check), replace the registration step with what section 7 told them for that registration's `additionalAppEligibility`, for example: "This app isn't linked to your seller registration on {otherAppName}, so paid plans can't be published to live yet." Never promise when it can be linked, and don't offer to set up a new registration.)

C3 -- deployTarget == 'live' and every plan is paid:

> Your app is connected to live, but customers won't see anything yet: every plan has a price, and paid plans can't be published until payout registration is complete. Next:
>
> 1. Deploy the app.
> 2. Complete payout registration: finish the onboarding I started in setup (approval can take up to 72 hours). You can check it on your app's Payments and payouts tab in the console: https://{region}.console.aws.amazon.com/appmonetization/products/{appId}/payments?region={region}
> 3. Once registration is active, publish your plans: press Publish on your app in the console, or tell me 'publish' and I'll do it.

C4 -- deployTarget == 'live' and every plan is free:

> Your app is connected to live. Next:
>
> 1. Deploy the app.
> 2. Publish your plans: press Publish on your app in the console, or tell me 'publish' and I'll do it. Customers can subscribe as soon as it's published; free plans publish whether or not seller registration is finished.
>
> Finish the seller registration I started in setup before you add a paid plan (approval can take up to 72 hours). You can check it on your app's Payments and payouts tab in the console: https://{region}.console.aws.amazon.com/appmonetization/products/{appId}/payments?region={region}

Registration already ran in Phase 5 section 7 for every app, so no closing asks to set it up. For C2, C3 and C4, word the registration step from this app's live `status` (a fresh `GET /apps/{appId}/payment?scope=live`): `ACTIVE` drops the step (C2/C3 offer publish now); `PENDING` says to finish the onboarding started in setup and never pastes the link again; `404` (the developer chose the console and hasn't saved it yet, or declined) says registration is still to do from the Business profile page, or by asking the skill. C1 never reads or reports live registration status: the live registration happens at go-live.

**1c. Recommended follow-ups -- only the ones that apply, after the closing, at most three bullets.** Print none when nothing applies. Never create infrastructure for them in this run.

- **Security headers not set** (§4.5, "Security headers on the billing surfaces": the app had no central place for headers): name the headers still to add on the pages that link to `/billing/*` and on the admin dashboard.
- **AWS WAF** (§4.5, "AWS WAF in front of public billing endpoints"): when the app is served through CloudFront, an ALB or API Gateway and exposes a key-authenticated billing endpoint or the admin dashboard, recommend a web ACL with a rate-based rule on those paths and the AWS managed core and known-bad-inputs rule groups. Mention that WAF is billed separately.
- **Logging and alarms** (§4.5, "Logging and alarms on the billing surfaces"): unless the app already logs and alarms on its billing routes, recommend access logs for them, CloudWatch alarms on 401/429/5xx spikes, and a CloudTrail trail on the account, with the logs encrypted under a KMS key and no request bodies, credentials or session tokens in them. Mention that these are billed separately.

**2. 🚀 We handle the rest — the always-on service (not a one-time script):**
Make it unmistakable that AWS App Monetization is a *running backend* behind the code you just injected, not a one-shot pricing-recommendation script. Lead with a deploy-ready line, then list what the platform operates for them on an ongoing basis. **Personalize the metering bullet with this app's real billable actions** (from Phase 6's metric list) — don't print the riddle example verbatim.

```
{AppName} is monetization-ready. Deploy {app}, and AWS App Monetization runs the rest for you:

  • Users & Subscriptions — tracks who's subscribed, with real-time subscription-status checks
  • Revenue & Payments — payments processed via Stripe, with real-time revenue monitoring
  • Usage Metering — every {billable action 1}, {action 2}, and {action 3} is ingested and metered automatically
  • Billing & Invoices — usage is rolled up into charges and invoices are issued to your end users each cycle
  • Infrastructure Spend — your AWS costs are tracked alongside revenue in the monetization dashboard
```

Keep it honest: this is what the platform does **once your app is deployed and verified** (see below) — it's the standing service behind the code, not a claim that today's wiring is already live.

**3. ⚠️ Follow-ups only you can do (be explicit — these are NOT done):**

```
Before this actually works end-to-end, you need to:

  1. Local dev works as-is (lib/monetize.ts loads .env.monetization). For your DEPLOYED
     environment, set MONETIZATION_APP_ID and APP_ORIGIN (your app's public https:// origin)
     as real env vars — they take precedence and the file may not ship with your build. No
     region or endpoint is needed: lib/monetize.ts always calls us-east-2, where your
     AWS App Monetization app was created, whatever region your app itself runs in.
  {2. IAM — include the right variant:}
     {If injected into IaC:} Deploy your infrastructure so the IAM policy I added to {the role/
       stack} takes effect — the runtime calls (entitlement, metering, checkout) fail without it.
     {If handed over as JSON (no IaC / role not identifiable):} Attach the IAM policy I gave you
       to your app's execution role — the runtime calls fail without it.
  {3. SELLER REGISTRATION — include this item whenever this app's live registration is not ACTIVE:}
     {deployTarget 'live':} Finish seller onboarding so your paid plans can collect revenue,
     using the onboarding link I gave you in Phase 5 (it shows ACTIVE when done). Paid plans
     can be published to live, and funds settle to you, once onboarding is ACTIVE.
     {deployTarget 'sandbox':} {If a sandbox registration is PENDING: finish the Stripe test
     setup with the link I gave you in Phase 5; sandbox checkout won't work until you do.}
     Your real seller registration comes before you go live: '/aws-app-monetization live' walks you
     through it.
```

List the seller-registration follow-up **whenever this app's live registration isn't `ACTIVE`** (every app registers; for a sandbox deploy that's always, since the live registration happens at go-live) — completing onboarding is what lets a live subscription actually pay out, so it's the follow-up most worth surfacing. Never paste the onboarding URL again here. If its `expiresAt` has passed, offer to get a fresh link (Phase 5 §7 "Get this app's onboarding link"); if that service call isn't available in this stage, say plainly that a new link can't be issued here yet. A linked app (the §7 LINKED case) is no different: its own payouts are what reach `ACTIVE`, so the follow-up is finishing this app's payout setup, never {otherAppName}'s. If the developer is registered on another app and this app isn't linked (the §7 NOT LINKED case), the follow-up is instead the next step §7 gave for that registration's `additionalAppEligibility`: fix the registration from {otherAppName} for `REGISTRATION_FAILED`, or, for `IDENTITY_PENDING`, that the registration can't be shared with this app yet, so paid plans can't be published to live. Never promise when it can be linked.

**4. ✅ Verify it yourself — run and test locally (nothing is proven until you do):**

```
I've made the changes and the build passes, but you should verify the behavior end-to-end
before deploying — I can't run your app for you. Locally:

  1. Start the app (`npm run dev` / your dev command).
  2. Sign in, then click "Upgrade" (the /billing/plans link) → confirm it redirects to the
     hosted pricing page and your live plans render there. Subscribe a test user (free plan
     applies immediately; a paid plan goes through hosted checkout).
  3. Click "Manage subscription" (the /billing/portal link) → confirm it opens the
     hosted billing portal showing your current plan and usage.
  4. Trigger a gated action as a subscribed user → confirm it's ALLOWED.
  5. Trigger the same action as an unsubscribed user → confirm it's DENIED (403).
  6. Confirm usage shows up in the AWS App Monetization dashboard.

Once that all checks out locally, deploy — and re-verify the same flow in your deployed
environment (env vars + IAM role must be set there too).
```

**5. Heads-up (so a correct setup isn't mistaken for broken):**

```
With enforcement on, a brand-new (unsubscribed) user is DENIED every gated action by
design (fail-closed: NO_SUBSCRIPTION). That's correct — just make sure your free/entry
plan is published and reachable via the hosted pricing page (the /billing/plans link) so
users can subscribe. To keep premium
routes open while you test metering only, set MONETIZATION_ENFORCE=false (the §4.4 gate
checks it; unset or any other value enforces).
```

**6. 🧭 Manage it going forward — the AWS Console (print this to the developer):**

```
🏁 {AppName} now has a home in the AWS Console — log into your AWS account (the same
one this app is monetized under) and step into your monetization mission control:

  https://{region}.console.aws.amazon.com/appmonetization/products/{appId}?region={region}

Plans, customers, invoices, payouts — watch the revenue roll in from there. 💸
```

Substitute `{appId}` with `configureOutput.appId`. This deep-links straight to this app's page — plans, customers, invoices, payouts, and analytics. To change a price or add a tier, re-run the skill.

Print the AWS Console link with `{appId}` and `{region}` substituted and otherwise exactly as written. `{region}` is `us-east-2` (`configureOutput.region`); the app lives in that region, so a console link pinned to any other region opens an empty page.

**7. No feedback log.** This run keeps **no `feedback.log`**. Do not create, append to, or surface a `feedback.log`, and do not ask the developer to email one.

**Tone:** celebrate the finish (their app makes money now), but be straight about the boundary — the skill wrote and built the code, and set up the backend, but **the developer owns verifying it runs, finishing seller onboarding, and deploying.** Don't claim it's "working" — claim it's "set up and building; here's how to confirm it works."
