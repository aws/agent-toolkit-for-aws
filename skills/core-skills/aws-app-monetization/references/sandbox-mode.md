# Sandbox mode -- test an integrated app against its sandbox

## Contents

- [1. Preconditions](#1-preconditions)
- [2. Resolve the target identity](#2-resolve-the-target-identity)
- [3. Make the switch (one line)](#3-make-the-switch-one-line)
- [3b. Optional: set up sandbox payouts](#3b-optional-set-up-sandbox-payouts)
- [4. Verify](#4-verify)
- [5. Going live and publishing](#5-going-live-and-publishing)

Every monetization app has two faces: its live identity, and a sandbox identity that is the same identity with `/sandbox` on the end. Sandbox mode lets a developer whose app is already integrated run everything against the sandbox -- real metering, real entitlement checks, real checkout -- while usage, bills, and subscribers stay completely separate from live. Nothing about how the app behaves changes; only where its monetization calls land.

You reach this flow from the Front Door fast path: `/aws-app-monetization sandbox` (or the developer asking to test in / switch to the sandbox) points an integrated app at its sandbox, and `/aws-app-monetization live` publishes the app's plans and points it back to the live app (a bare `publish` publishes without switching the ARN). These skip Phases 1-6: there is no pricing to recommend and no code to write here -- only an env change and, for publish or go-live, one control-plane call.

## 1. Preconditions

Two things MUST be true before you switch anything.

- **The app is already integrated.** Run the same silent, credential-free checks the Front Door uses: look for the helper file `lib/monetize.ts` (or an `@aws-app-monetization/sdk` import or `package.json` dependency from an earlier skill build), calls like `meter(` / `putEvent(` / `checkEntitlement(`, or an `.env.monetization` file with `MONETIZATION_APP_ID`. If none of that is present, the app has not been set up yet, so there is nothing to re-point. Stop and offer the normal setup flow (the Front Door welcome); come back to sandbox mode once the app is integrated.
- **The app's code understands ARN identities.** Sandbox mode works by handing the app an ARN in `MONETIZATION_APP_ID`. `lib/monetize.ts` derives the sandbox from the ARN and rejects a raw `-shadow` id (`references/sdk-reference.md`, "App identity"), so a JS/TS app with `lib/monetize.ts` is ready. An app integrated by an earlier skill build through `@aws-app-monetization/sdk` needs an SDK build that parses ARNs; an older one treats the whole ARN as a bare app id and the request is rejected. If you can't confirm it does, stop and offer to move the app to `lib/monetize.ts` (phase-6 Step 0) rather than leaving the developer on a confusing failure. An HTTP-direct app must send the ARN's app id and `scope=sandbox` itself; check its code does before switching.

## 2. Resolve the target identity

The identity lives in `MONETIZATION_APP_ID` (in `.env.monetization`, or a real env var / `.env.local` that overrides it). Read the app's current value, or use the `appArn` the developer handed you.

For `/aws-app-monetization sandbox`, work out the sandbox ARN:

- Current value is a **sandbox ARN** already (ends in `/sandbox`) -- the app is already in sandbox mode; confirm, offer section 3b if this app's sandbox has no payout setup yet, and stop.
- Current value is a **live ARN** (`arn:{partition}:appmonetization:{region}:{account}:apps/{appId}`) -- append `/sandbox`. If it is the legacy singular form (`...:app/{appId}`), replace it with the service's own `app.arn` (from `get-app --app-id {appId}`) before appending: current service builds only accept the plural `apps/` form, and `app.arn` always carries the form the service accepts.
- Current value is a **bare app id** -- get the live ARN first, then append `/sandbox`. Prefer the service's own value: `app.arn` from `get-app --app-id {appId}`. If that carries no `arn`, build `arn:aws:appmonetization:{region}:{account}:apps/{appId}`. The partition is `aws`; the region is `us-east-2`; the account comes from the developer's AWS credentials (`aws sts get-caller-identity`) or from an ARN they provide. That region MUST be `us-east-2`, because `lib/monetize.ts` calls only `us-east-2` and rejects an ARN in any other region. `AWS_REGION` plays no part.
- Anything else -- an ARN for a different AWS service, or a malformed string -- stop and ask for a monetization app ARN (or the app's id).

For `/aws-app-monetization live`, resolve the live identity the same way, in reverse:

- Current value is a **live ARN** or a **bare app id** already (no `/sandbox`) -- the app is already pointed at live, so there is no ARN to change. Do not stop here: the plans may still be unpublished, so go to section 5 to publish (this is the bare `publish` case -- publish only, no ARN swap).
- Current value is a **sandbox ARN** (ends in `/sandbox`) -- remove the `/sandbox` segment to get the live ARN (or use the bare app id). If it is the legacy singular form (`...:app/{appId}/sandbox`), use the service's own `app.arn` (from `get-app --app-id {appId}`) as the live ARN instead.
- Anything else -- an ARN for a different AWS service, or a malformed string -- stop and ask for a monetization app ARN (or the app's id); do not blindly strip `/sandbox` from an unrelated value.

Never construct or pass the internal `-shadow` id; `lib/monetize.ts` rejects it. A developer only ever handles the bare id or an ARN, and the service maps `/sandbox` to its internal twin server-side.

## 3. Make the switch (one line)

The whole integration reads the app's identity from one place: `MONETIZATION_APP_ID`, loaded by the `lib/monetize.ts` accessor (phase-6 sections 4.1 and 4.7). So the switch is a one-line edit to `.env.monetization`:

```
- MONETIZATION_APP_ID=arn:aws:appmonetization:<region>:<account>:apps/<your-app-id>
+ MONETIZATION_APP_ID=arn:aws:appmonetization:<region>:<account>:apps/<your-app-id>/sandbox
```

Leave `NEXT_PUBLIC_MONETIZATION_APP_ID` as the bare app id if the file carries it -- only the server-side `MONETIZATION_APP_ID` switches between the live and sandbox ARNs. A `NEXT_PUBLIC_*` value is inlined into the browser bundle, so it must never carry the ARN (which embeds the account id); the bare id is identical for live and sandbox anyway. Show the developer this one-line diff so they can see exactly what moved.

No source files change. The accessor reads the identity from the environment at runtime, so every metering hook, entitlement gate, pricing-session mint, and checkout call already flows through that one value; point it at the sandbox ARN and every server-side monetization call follows. Browser surfaces are unaffected: `NEXT_PUBLIC_MONETIZATION_APP_ID` stays the bare app id (identical for live and sandbox), so nothing inlined into the client bundle changes. Redeploy (or restart `npm run dev`) so the new value loads.

## 3b. Optional: set up sandbox payouts

Without this step, an app with no sandbox payout setup checks out against a shared test seller, if the stage has one. The payment read can't show whether it has one, so don't say checkout works until a test checkout succeeds. (On a stage without sandbox mode, the service refuses sandbox calls with a `409` "Sandbox mode is not available in this stage".) Setting up sandbox payouts gives the developer their own test Stripe account, so test payments go to an account that's theirs alone. It's test data only: nothing in it carries over to live, and live payouts are a separate, full Stripe setup later. **It's one-way:** once this app's sandbox has its own payout setup, sandbox checkout always uses that account and never goes back to the shared test seller, even before onboarding is finished. **Until the test account is `ACTIVE`, sandbox checkout for this app doesn't work**, so the developer should finish onboarding right after starting it (it takes about a minute). Each app's sandbox gets its own sandbox registration; that's intended (sandbox registrations aren't shared across apps).

**Check first.** Read the sandbox's payment state: `get-app-payment-registration --app-id {appId} --scope sandbox`.

- **`ACTIVE`** -- already set up. Say *"No link needed: your test payout account is already set up."* and go to section 4.
- **`PENDING`** -- set up but onboarding isn't finished. Tell them plainly that sandbox checkout for this app won't work until they finish it (it can't go back to the shared test seller), and get a fresh link (below, "Create or resume").
- **`FAILED`** -- tell them plainly that the test payout account failed onboarding, and that sandbox checkout for this app stays blocked until it's fixed; there's no way to undo it from here. Don't create a second registration, and never suggest a different address or country to get around it.
- **`409 ConflictException` with the message "Sandbox mode is not available in this stage"** -- this stage has no sandbox payments. Say *"No link: this stage has no sandbox payments, so a test payout account and sandbox checkout aren't available here."* Don't offer sandbox payouts again in this run, leave checkout out of section 4 and of the Phase 6 closing C1 step 2, and drop "to see the subscription" from C1 step 3 (see the C1 sandbox `409` note; metering and entitlement checks still work), and go to section 4.
- **`404`** -- not set up. Offer it once:

> "Want your own test payout account for the sandbox? It's for testing only: nothing in it carries over to live, and you'll set up live payouts separately before real customers pay you. You can skip this and keep testing checkout with the shared test seller. If you set it up, this app's sandbox checkout uses your test account from then on, and won't work until you finish the short Stripe step (about a minute)."

On "no" or "later", say *"No link: using the shared test seller."* and go to section 4. Don't ask again in this run.

**Fill in the seller details without asking for them.** A new registration needs a legal name, a business address, a business type and a contact email. Don't invent these, and don't run the Phase 5 §7 interview here:

1. Read `get-app-payment-registration --app-id {appId} --scope live` for this app. If that is a `404`, check the developer's other apps the way Phase 5 §7 "Check the developer's other apps" does (`list-apps`, then each app's `get-app-payment-registration --app-id {otherAppId} --scope live`) and use the registration §7 would pick. These are reads only.
2. **A live registration exists** -> reuse its `legalName`, `developerAddress`, `businessType` and `email` (or its `supportEmail` if `email` is absent). Send `taxRegistrationNumber` only if it's there and `businessType` is `REGISTERED_BUSINESS`. If any of these is missing from the read, ask for just the missing ones; for a `REGISTERED_BUSINESS` with no tax ID in the read, send `businessType: "INDIVIDUAL"` instead. Tell the developer in one line which registration you copied from.
3. **No live registration anywhere** -> ask only for the legal name, the address and a contact email, and send `businessType: "INDIVIDUAL"` so no tax ID is needed. Don't ask for tax registrations, invoice preferences or a logo; they don't apply to a sandbox.
4. If any read fails with something other than `404` (403, 429, 5xx), say so and ask for the legal name, address and contact email instead of guessing, and send `businessType: "INDIVIDUAL"` as in step 3.

**Create or resume.** Send the details with `scope` `sandbox` and the app's own `returnUrl` / `refreshUrl` (as in Phase 5 §7):

```bash
python3 <skill-dir>/scripts/register_seller.py create <<'EOF'
{
  "appId": "{appId}",
  "scope": "sandbox",
  "legalName": "...",
  "developerAddress": { ... },
  "businessType": "INDIVIDUAL",
  "email": "{contact email}",
  "returnUrl": "{where Stripe lands on success}",
  "refreshUrl": "{where Stripe lands if the link expires}"
}
EOF
```

The details go on the script's stdin, never on a command line or into a file you write (Phase 5 §7, "The seller's business details never go on a command line").

- **`409 ConflictException` with the message "Sandbox mode is not available in this stage"** -- nothing was created. Say the same "No link: this stage has no sandbox payments ..." line as on the read. Don't retry, don't resend with other details, don't offer sandbox payouts again in this run, leave checkout out of section 4 and of the Phase 6 closing C1 step 2, and drop "to see the subscription" from C1 step 3 (see the C1 sandbox `409` note; metering and entitlement checks still work), and go to section 4.
- **`400`** -- the message names the field that's missing or invalid. Ask the developer for that field once and resend. Don't guess a value.
- **`5xx` or no response** -- re-read `get-app-payment-registration --app-id {appId} --scope sandbox`. If it's now `200`, use the resume call below; if it's still `404`, send the same body once more (it's safe to repeat).

For a `PENDING` sandbox registration, send the same call with only `appId`, `scope` (`sandbox`), `returnUrl` and `refreshUrl` (no business details; the script refuses a body without `appId` and `scope`): the service returns a fresh link that picks up where the developer left off. If that call returns the `409` "Sandbox mode is not available in this stage", handle it as above. Any other `409 ConflictException` (or a `400`) means this stage doesn't re-issue links yet; say so, don't retry, and don't resend it with the seller details to get around it.

Hand over `registrationUrl` once, with one line: *"Finish this now: sandbox checkout for this app won't work until you do. This is a test account only; live payouts are a separate, full setup later."* Never repeat the link or store it.

**Never** write with `scope=live` (no POST or PATCH) from this section; the only live calls are the reads in step 1. Never let a sandbox setup stand in for live payouts: publishing a paid plan still needs the live registration (section 5).

## 4. Verify

Confirm the switch took hold: run one metering call, or exercise the app's own flow by hitting a billable route, and check the result comes back ACCEPTED. To test checkout end to end, start one from the app itself (its pricing page or upgrade button), running locally against the sandbox. Skip the checkout test if the payout step got the sandbox `409` (section 3b): checkout gets the same `409` on that stage. If the developer set up sandbox payouts in section 3b and the sandbox payment state isn't `ACTIVE` yet, sandbox checkout won't work: have them finish onboarding first (section 3b gives a fresh link); if it's `FAILED`, sandbox checkout is blocked (section 3b).

You can also report the sandbox's own state directly, without touching the app, by running the Phase 5 §3 preflight reads against the sandbox face (`--scope sandbox`, and no `--stage`):

```bash
echo "== app"; aws appmonetization get-app --region us-east-2 --app-id {appId} --output json 2>&1; \
echo "== plans"; aws appmonetization list-plans --region us-east-2 --app-id {appId} --scope sandbox --output json 2>&1; \
echo "== metrics"; aws appmonetization list-metrics --region us-east-2 --app-id {appId} --scope sandbox --output json 2>&1; \
echo "== subscriptions"; aws appmonetization list-subscriptions --region us-east-2 --app-id {appId} --scope sandbox --output json 2>&1; \
echo "== payment"; aws appmonetization get-app-payment-registration --region us-east-2 --app-id {appId} --scope sandbox --output json 2>&1
```

This is the ONE place the reads carry `--scope sandbox` (Configure reads live). The four scope-carrying reads -- plans, metrics, subscriptions, payment -- then report the sandbox twin's state instead of live, while `get-app` stays unscoped.

`scope` is required on every read listed in `references/api-contracts.md` and on the payment-registration ops. `--scope live` reads the published offering, so the six definition reads (ListPlans, GetPlan, ListMetrics, GetMetric, ListOneTimePrices, GetOneTimePrice) also take `stage` -- send `--stage DRAFT` to read the authored draft, as the Phase 5 preflight does on its plans and metrics reads. `--scope sandbox` reads the draft already; `--scope sandbox --stage PUBLISHED` is 400. Read the five results: the sandbox's plans and metrics mirror the live app's, its subscriptions and payment state are the sandbox's own. A `404` on `payment` means the developer skipped sandbox payouts (section 3b), which is fine: sandbox checkout then uses the shared test seller. A `409` with the message "Sandbox mode is not available in this stage" on the four scoped reads (plans, metrics, subscriptions and payment all get it) means this stage has no sandbox mode (section 3b).

Sandbox usage is fully isolated from live. Events, entitlement decisions, and any checkout you run in sandbox mode land in the sandbox only; they never touch the app's live usage counters, live bills, or live subscribers. Test as freely as you like -- nothing here reaches a real customer or a real invoice.

## 5. Going live and publishing

`/aws-app-monetization live` and `publish` are human-gated actions, not automatic ones. Publishing makes the app's draft plans visible to customers; switching the app to live points its `MONETIZATION_APP_ID` at the live ARN so real customers pay real money. `/aws-app-monetization live` does both -- publish, then swap the ARN; a bare `publish` (on an app already pointed at the live ARN) publishes only. Confirm once before either. For `/aws-app-monetization live` (publish, then switch the app to live):

> "Publishing makes your plans visible to customers, and switching your app to live means real customers pay real money. Reply 'yes, go live' to continue."

For a bare `publish` (the app is already pointed at live, so nothing switches):

> "Publishing makes your plans visible to customers so they can subscribe and pay. Reply 'yes, go live' to continue."

On anything other than an affirmative "yes, go live", leave the plans unpublished (and, for `/aws-app-monetization live`, the app on its sandbox).

Once confirmed:

0. **Make sure the app has a live seller registration** (`/aws-app-monetization live` from the sandbox especially: Configure's sandbox branch set up only a test account with placeholder details). Read `get-app-payment-registration --app-id {appId} --scope live`. On a `404`, run Phase 5 section 7 from "Live branch: check first" -- the other-apps check, linking, and the skill-or-console choice for real details -- before publishing; never copy the sandbox placeholder details into it. On a `200`, go on. A free-only app still registers here, but its publish isn't blocked on onboarding.

1. **Publish the draft** with `PublishDraft` -- one atomic call that publishes all of the app's draft plans and metrics to live at once (there is no per-plan publish):

   ```bash
   aws appmonetization publish-draft --region us-east-2 --app-id {appId}
   ```

   - **On a `409 ConflictException` (the seller gate):** a priced plan cannot publish until the app's payout (seller) registration is `ACTIVE`. Relay the server's message in plain English -- the app has a paid plan and has not finished payout registration, so finish onboarding, then publish -- and offer to run the seller-registration step (phase-5-configure.md section 7), which sets up or links the registration and hands over the onboarding URL. Do not swap the ARN; the app stays on its current identity until publishing succeeds.
   - **On success:** the plans are live.

2. **Switch the app to live** (skip this step if `MONETIZATION_APP_ID` is already the live ARN, e.g. a bare `publish`): set `MONETIZATION_APP_ID` to the live ARN -- the same identity with `/sandbox` removed (or the bare app id) -- a one-line edit to `.env.monetization`; nothing else changes. Then tell the developer:

   > "Published. Your app is live -- redeploy to pick up the change."

For a bare `publish` on an app that is already live, do step 1 only and skip the ARN swap.
