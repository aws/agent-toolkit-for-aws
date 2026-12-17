# Phase 6 (HTTP-direct) — wire billing into a non-JavaScript app

Use this reference **only** when the app is not JavaScript/TypeScript (`.monetize/integration` is `http`, set in Phase 1). For a JS/TS app, use `references/phase-6-code-injection.md` instead — it copies the skill's `lib/monetize.ts` helper file into the app.

> **The last phase.** Keep going until the app's billing calls are wired and a smoke check passes. Do not print a status board. See SKILL.md → "No status board".

## What this phase does

The app has no AWS App Monetization SDK for its language, so instead of injecting a package you give the agent the **language-neutral endpoint contract** and it writes the integration glue **in the app's own language** (Python, Go, Java, Ruby, etc.), matching the app's existing code patterns (how it structures HTTP clients, where middleware/handlers live, how it extracts the user identity).

This is a real integration, not a stub. The difference from the JS/TS path is that the app's code makes the signed REST calls directly instead of through the ready-made `lib/monetize.ts` helper file, so it reports AWS-service usage and handles retries itself. Say this to the developer once; don't re-raise it.

## Connection (already resolved in Phase 5 §1b)

The connection is fixed; don't re-derive it:

- **The region is fixed at `us-east-2`**, as in the JS/TS path's `lib/monetize.ts`: AWS App Monetization runs only there today. The app's code holds it as one named constant with that justification beside it (e.g. `REGION = "us-east-2"  # AWS App Monetization runs only in us-east-2 today`, the same name `lib/monetize.ts` uses), and the endpoint is `https://appmonetization.us-east-2.api.aws`. Never read it from `AWS_REGION` or an env file: the app's `AWS_REGION` names where its other AWS services run. `.env.monetization` carries only the app identity (§4.7 of `references/phase-6-code-injection.md`).
- **The signing name and ARN namespace** are both `appmonetization`.

The app signs every runtime call with **SigV4**: service = `appmonetization`, region = `us-east-2`, always. Use the language's AWS SDK signer (for example botocore's `SigV4Auth` in Python, `aws-sigv4` in Rust, the AWS SDK for Go's `v4.Signer`) rather than hand-writing the signing steps. Credentials come from the app's own execution role at runtime (the IAM actions it needs are in Phase 5 §8 / `references/api-contracts.md`); the deployed role may run in any region.

## The three runtime calls the app must make itself

All are JSON-over-HTTPS, SigV4-signed. The per-call request/response shapes are given inline below; for the field-level semantics behind each one, `references/sdk-reference.md` documents the SDK methods that wrap these same ops (`references/api-contracts.md` → "Runtime operations" is IAM-actions-only and defers the shapes to the SDK). The essentials:

### 1. Meter usage — `PutEvent`
`POST {endpoint}/apps/{appId}/events?scope={scope}`
Call it after each billable action. Body: `{ "userId", "eventType", "quantity"?, "clientToken"?, "timestamp"?, "properties"? }`.

- `scope` is a **required query param** (`live` or `sandbox`) — see "Scope" below. Records the event against the app's live face or its sandbox twin.
- `eventType` must match a published metric's `eventType`.
- **`quantity` is a string** (default `"1"`).
- Generate `clientToken` (idempotency) and `timestamp` if you omit them — a missing `clientToken` can silently drop the meter.
- **A standing resource** (Phase 1 §3: a device, a connected account, a hosted site) is metered once per billing month by a monthly job that sends one event per active resource for its owner, with `clientToken` = the resource id plus the month, so a rerun does not count it twice. Gate the request that adds a resource.
- **A season's work done in one sitting** (Phase 1 §3, such as a `tax-year package`) is one event per sitting, sent once when the sitting's result is produced, with `clientToken` = the user plus the sitting (for example the tax year), not one event per item.
- **No SDK batching here** — each call is a direct signed request. If the app is a short-lived/serverless handler, make the call before the handler returns (there is no buffer to flush, but there is also nothing batching for you).

### 2. Gate access — `GetEntitlementDecision` (POST)
`POST {endpoint}/apps/{appId}/entitlements/check`
Body: `{ "userId", "eventType", "scope", "quantity", "properties"? }`. Send the **same** `eventType`, `quantity` and `properties` you will send on the `PutEvent` for this action. `quantity` is a **required decimal string** (e.g. `"12.5"`, the same value and type as `PutEvent`'s `quantity`). The check then computes each metric's increase the same way metering does -- it applies the metric's filter to the properties, counts `1` for a COUNT metric, and uses the summed/maxed field value for a SUM or MAX metric -- and returns `DENY` when current usage is already at or above the limit, or when current usage plus that increase would exceed it (R3: a metric with `used >= limit` denies), so a user near the limit is stopped before a large or filtered action is counted. `properties` is optional: when it is omitted or `{}` the check cannot tell whether a filter matches, so filtered metrics gate on `quantity` (fail-closed); send the event's `properties` to get filter-aware decisions.
Call it at the top of each gated action. `userId`, `eventType`, `scope` and `quantity` are required (see "Scope" below). Response: `{ "decision": "ALLOW" | "DENY", "reason": { "category", "code" }, "planId"?, "metrics"? }`; branch on `reason.code` (the codes are in `references/sdk-reference.md`). Name the billable action in each gated handler, never through a lookup on the request path (phase-6-code-injection.md §4.4 item 3).

- **Fail closed.** Deny access unless the response is exactly `decision == "ALLOW"`. Treat `DENY`, a non-2xx status, a timeout, or any parse error as **deny** — never fail open (a fail-open gate leaks paid features silently). This is the same rule as the SDK path (Phase 6 §4.4); fail-open is only a developer's explicit choice. A user with no subscription resolves to `DENY` / `NO_SUBSCRIPTION`.

### 3. Subscribe / change plan — `CreateSubscriptionCheckoutSession` (payment-first)
`POST {endpoint}/apps/{appId}/users/{userId}/checkout-sessions?scope={scope}`
Body: `{ "planId"?, "returnUrl", "refreshUrl", "clientToken"? }`. Response is `{ "outcome": <union> }` with exactly one member:

- `paymentRequired` → redirect the browser to `outcome.paymentRequired.checkoutUrl`.
- `paymentNotRequired` → the change already applied (free upgrade, $0 due, scheduled downgrade); read `outcome.paymentNotRequired.effectiveAt`; no redirect.
- `planSelectionRequired` → redirect to `outcome.planSelectionRequired.pricingUrl`. **This is also how you open the hosted pricing page**: call this op with `planId` **omitted** and redirect to the returned `pricingUrl`.
- **`scope` matters here too** — pass the same `?scope=` you send on metering/gating (see "Scope"). A `/sandbox`-pointed app that omits it would mint a **live** checkout session (real subscription/payment) while metering against its sandbox — a split-brain. Omitting `scope` resolves to `live` at the boundary, so a sandbox app MUST send `?scope=sandbox`.

- **`returnUrl` never carries `checkout=`** — pass the plain page URL. What comes back depends on the mode. In sandbox (test-mode) checkout the backend strips any app-supplied `checkout`, `checkoutSessionId` and `processorSessionId` params and adds `checkout=success` or `checkout=incomplete` plus `processorSessionId=<id>` (before any `#fragment`). In live mode the buyer lands on `returnUrl` unchanged, with no `checkout` param, and a cancelled live checkout can land there too. So `checkout=incomplete` means the checkout failed or was abandoned: never show it as success. In every other case the URL proves nothing: before showing success or unlocking paid features, read the subscription server-side (`GetSubscription`, the op the SDK's `getSubscription` wraps), retrying for a few seconds, and treat it as confirmed only when its current `planId` equals the plan the buyer checked out for (not just a `pendingChange`).

There is **no** direct "write a subscription" call — always go through checkout and act on the `outcome` union.

## Customer-facing UI — hosted, zero UI code

Do **not** hand-roll a pricing page or billing portal. The pages are AWS App Monetization hosted SPAs; the app just mints a session server-side and redirects (a 302 in any language):

- **Pricing page:** call `CreateSubscriptionCheckoutSession` (call 3 above, same `?scope=`) with `planId` **omitted** → the `planSelectionRequired.pricingUrl` in the response → redirect. There is no separate "pricing session" endpoint; the no-`planId` checkout call *is* the pricing-page mint.
- **Billing portal:** `POST {endpoint}/apps/{appId}/users/{userId}/billing-portal-sessions?scope={scope}` — Body: `{ "returnUrl", "refreshUrl", "sessionDurationSeconds"?, "clientToken"? }` (`returnUrl` and `refreshUrl` are **required** — an empty body is a 400) → `{ "billingPortalUrl" }` → redirect. Carry the same `?scope=` as the other calls: a sandbox app must send `?scope=sandbox` or it opens the **live** portal.
- **Never store the hosted URL** in a cookie, response header, or web storage (CWE-522): the URL fragment is the buyer's session credential and any script on the page could read a non-HttpOnly copy. Mint it server-side and redirect; never persist it.
- **Upgrade path:** an app built on an earlier skill version that cached the hosted URL MUST delete any `mai_pricing_url` / `mai_billing_portal_url` / `*_expires_at` cookie write in the same change and delete every `mai_*` cookie on login and logout. If the gate fires, delete the write and, on your login and logout responses, delete every cookie whose name starts with `mai_`.

This is a big win for the HTTP path: the entire buyer-facing surface (plan cards, checkout, invoices, change/cancel) is delivered by AWS App Monetization, so a non-JS app needs zero UI code — just mint the session and redirect.

## Money and identity rules (language-independent)

- **Money is a decimal-dollar string** (`"9.99"`), never integer cents. Event `quantity` is also a string.
- **Identity gate:** the app must key every call on a **stable per-user identity** (the same `userId` for metering, gating, and checkout). This is the Phase 1 identity requirement — it does not change for the HTTP path.
- **Scope** (all four runtime calls — `PutEvent`, `GetEntitlementDecision`, `CreateSubscriptionCheckoutSession`, `CreateBillingPortalSession`): a `scope` value selecting which face of the app the call lands on — `live` (real usage, bills, subscribers) or `sandbox` (the isolated test twin). Three of the four carry it as a `?scope=` **query param**; `GetEntitlementDecision` is a `POST` with a JSON body, so it carries `scope` as a **body member** (section 2), not a query param. Derive it once from the app's own identity, don't hardcode it. `MONETIZATION_APP_ID` may be a **bare app id**, a **live ARN** (`arn:{partition}:appmonetization:{region}:{account}:apps/{appId}`; the legacy singular `app/{appId}` form is still accepted by the SDK), or a **sandbox ARN** (that live ARN with `/sandbox` appended) — the same three forms the SDK accepts. From it, derive two things separately:
  - **`{appId}` in the path is the bare id** (`^[A-Za-z0-9_-]+$`) — never the full ARN. If `MONETIZATION_APP_ID` is an ARN, parse out the id after `apps/` (or after `app/` in the legacy singular form) and use only that bare id in every `/apps/{appId}/...` path. Embedding a raw ARN in the path segment is malformed and 404s.
  - **`scope` = `sandbox` when the identity is a sandbox ARN (ends in `/sandbox`), else `live`.** This mirrors the SDK, which derives sandbox-vs-live from the same `/sandbox` suffix and puts the resulting scope on the wire for **every** call it makes (metering, gating, checkout, portal); the hand-writing app has no SDK, so it must set the scope itself on all four calls — `?scope=` on `PutEvent`, checkout and billing-portal, and the `scope` **body member** on `GetEntitlementDecision`. Send the matching scope on every call so a sandbox-pointed app meters, gates, checks out, and opens its portal against its sandbox — never a split-brain where it gates against sandbox but takes live payments. On `PutEvent` (query param) and `GetEntitlementDecision` (body member) scope is **required** — a missing or invalid `scope` is a 400 at the boundary. On checkout/billing-portal it is **optional and resolves to `live`** when omitted, which is exactly why a sandbox app MUST set it explicitly there too.

- **`scope` and `stage` on the control-plane reads.** `scope` is required on every read listed in `references/api-contracts.md` and on the payment-registration ops; a current build treats it as optional (default `live`), a newer build requires it (a missing `scope` is 400). `scope=live` reads the published offering, so the six definition reads (ListPlans, GetPlan, ListMetrics, GetMetric, ListOneTimePrices, GetOneTimePrice) also take `stage` -- send `stage=DRAFT` to read the authored draft. `scope=sandbox` reads the draft already; `scope=sandbox&stage=PUBLISHED` is 400.

## Smoke check before wrap-up

After wiring, confirm the integration actually works end-to-end (not just that the code compiles):

1. A signed `PutEvent` for a real `userId`/`eventType` returns 2xx.
2. A `GetEntitlementDecision` for a user with no subscription returns `decision: "DENY"` (proves the gate is fail-closed, not fail-open).
3. Any price the app displays renders as dollars, not cents.
4. The legacy-cookie upgrade gate prints nothing. Run the same app-wide legacy-name scan the SDK recipe uses in Step 8 (it is language-independent) from the app's package root; any output is a leftover legacy cookie or helper that must be removed:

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

Run it after the app builds, from anywhere inside the app's repository, so build folders hold only code compiled from the cleaned source. It scans the whole repository, including ignored files; no file is exempt. A scan that cannot finish fails the gate: ripgrep reports every error it hits (an unreadable file, a symlink loop) on stderr and exits 2, and the gate fails on either signal.

If any check fails, fix the glue before the §9 wrap-up. Then proceed to wrap-up.
