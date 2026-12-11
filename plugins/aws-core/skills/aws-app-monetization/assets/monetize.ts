// lib/monetize.ts -- AWS App Monetization helpers for this app.
// aws-app-monetization helper v1
//
// Added by the aws-app-monetization skill, which keeps it up to date: do not edit this copy. Put app code in
// the files that import it; a later skill run compares the version line above and replaces an outdated copy.
// Its only dependency is the AWS SDK client `@aws-sdk/client-appmonetization`; it signs with the app's
// normal AWS credential chain (the execution role in production, your profile locally).
//
// Configuration, read from the environment, then from `.env.monetization` when not already set:
//   MONETIZATION_APP_ID    the app: a bare app id or its live ARN (live), or the sandbox ARN (sandbox).
// The region is fixed (REGION below) and the AWS SDK resolves the endpoint from it, so there is no region or
// endpoint setting. The app's own AWS_REGION does not affect where these calls go.
//
// Construction is lazy (first call), so importing this file never throws during `next build`.
//
// Each helper is one awaited request with the AWS SDK's standard retries: there is no batching, and an
// event that still fails is not queued -- it throws, and the caller decides whether to log it.

import { randomUUID } from 'node:crypto';
import { readFileSync } from 'node:fs';
import {
  AppMonetizationClient,
  CancelSubscriptionCommand,
  CreateBillingPortalSessionCommand,
  CreateOneTimeCheckoutSessionCommand,
  CreateSubscriptionCheckoutSessionCommand,
  GetEntitlementDecisionCommand,
  GetSubscriptionCommand,
  PutAwsServiceEventCommand,
  PutEventCommand,
  type CancelSubscriptionCommandOutput,
  type CheckoutItem,
  type CheckoutOutcome,
  type GetEntitlementDecisionCommandOutput,
  type GetSubscriptionCommandOutput,
  type RequestScope,
} from '@aws-sdk/client-appmonetization';

// AWS App Monetization runs only in us-east-2 today, so the region is fixed here on purpose (not read from
// AWS_REGION, which names the region of the app's other AWS services). A new region ships as helper v2.
export const REGION = 'us-east-2';

/** The only origin a hosted pricing page or billing portal URL may have. */
export const HOSTED_ORIGIN = `https://${REGION}.appmonetization.aws.com`;

// arn:{partition}:appmonetization:{region}:{account}:apps/{appId}[/sandbox] (legacy: monetization, app/).
const APP_ARN = /^arn:[a-z0-9-]+:(?:app)?monetization:([a-z0-9-]+):\d{12}:apps?\/([A-Za-z0-9_-]{1,57})(\/sandbox)?$/;
const APP_ID = /^[A-Za-z0-9_-]{1,57}$/;

/**
 * True only for an absolute https URL with no userinfo, already in canonical form, on HOSTED_ORIGIN. The
 * canonical-form check means the string checked here is exactly the URL the browser navigates to. Never throws.
 */
export function isTrustedHostedUrl(value: string): boolean {
  let parsed: URL;
  try { parsed = new URL(value); } catch { return false; }
  if (parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.href !== value) return false;
  return parsed.origin === HOSTED_ORIGIN;
}

/**
 * Headers for the 302 that sends the browser to a freshly minted hosted URL. The URL carries a one-time session
 * credential, so the response must never be cached.
 */
export const HOSTED_REDIRECT_HEADERS: Readonly<Record<string, string>> = Object.freeze({ 'Cache-Control': 'no-store' });

/**
 * Where a billing redirect route sends the browser when it cannot mint (rate limited, or the mint failed): back
 * into the app, with a flag the app can show as a short "billing is unavailable, try again" notice. The routes
 * are full-page navigations, so an error body would leave the user on a raw error page.
 */
export const BILLING_UNAVAILABLE_PATH = '/?billing=unavailable';

/**
 * True when the request is a browser or framework prefetch rather than a navigation the user made. A billing
 * route answers these with 204 and mints nothing. Pass a header getter, e.g. `(n) => req.headers.get(n)`.
 */
export function isPrefetchRequest(header: (name: string) => string | null | undefined): boolean {
  const has = (name: string, word: string) => (header(name) ?? '').toLowerCase().split(/[;,\s]+/).includes(word);
  return has('sec-purpose', 'prefetch') || has('purpose', 'prefetch') || has('x-purpose', 'preview')
    || has('x-moz', 'prefetch') || !!header('next-router-prefetch');
}

const MINT_LIMIT = 10; // hosted sessions per user per window, per server process
const MINT_WINDOW_MS = 60_000;
const mints = new Map<string, number[]>();

/**
 * Per-user limit on hosted-session mints (10 a minute). Call it in each billing route after the user is
 * resolved and before minting; when it returns false, redirect to BILLING_UNAVAILABLE_PATH. A GET route can be
 * fetched by things the user never clicked, so it needs a tighter bound than a button did.
 *
 * The counts live in this process's memory. On serverless hosts (Lambda, Vercel) each instance counts on its
 * own, so the limit barely applies there: also rate-limit /billing/* with the app's own limiter.
 */
export function allowHostedMint(userId: string, now: number = Date.now()): boolean {
  const recent = (mints.get(userId) ?? []).filter((t) => now - t < MINT_WINDOW_MS);
  if (recent.length >= MINT_LIMIT) { mints.set(userId, recent); return false; }
  recent.push(now);
  mints.set(userId, recent);
  if (mints.size > 10_000) for (const [k, v] of mints) if (!v.some((t) => now - t < MINT_WINDOW_MS)) mints.delete(k);
  return true;
}

export interface AppIdentity {
  appId: string;
  scope: RequestScope;
  region: string;
}

let state: { client: AppMonetizationClient; app: AppIdentity } | undefined;

/** Fills unset keys from `.env.monetization` in the working directory (KEY=value, `#` comments). */
function loadEnvFile(path = '.env.monetization'): void {
  let text: string;
  try {
    text = readFileSync(path, 'utf8');
  } catch {
    return; // no file: real env vars only
  }
  for (const raw of text.split(/\r?\n/)) {
    const m = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(raw);
    if (!m || process.env[m[1]] !== undefined) continue;
    let value = m[2].trim();
    const quoted = /^(['"])(.*)\1$/.exec(value);
    value = quoted ? quoted[2] : value.replace(/\s+#.*$/, '');
    process.env[m[1]] = value;
  }
}

/**
 * Parses MONETIZATION_APP_ID. Fails closed: a malformed value, or an ARN outside REGION, throws instead of
 * calling the wrong place.
 */
export function parseAppIdentity(value: string): AppIdentity {
  if (!value) throw new Error('MONETIZATION_APP_ID is not set (see .env.monetization)');
  if (value.startsWith('arn:')) {
    const m = APP_ARN.exec(value);
    if (!m) throw new Error('MONETIZATION_APP_ID is not a valid app ARN');
    if (m[1] !== REGION) throw new Error(`MONETIZATION_APP_ID is in ${m[1]}; AWS App Monetization apps are in ${REGION}`);
    if (m[2].endsWith('-shadow')) throw new Error('MONETIZATION_APP_ID is not a valid app id');
    return { appId: m[2], scope: m[3] ? 'sandbox' : 'live', region: REGION };
  }
  if (!APP_ID.test(value) || value.endsWith('-shadow')) throw new Error('MONETIZATION_APP_ID is not a valid app id');
  return { appId: value, scope: 'live', region: REGION };
}

function connect(): { client: AppMonetizationClient; app: AppIdentity } {
  if (state) return state;
  loadEnvFile();
  const app = parseAppIdentity(process.env.MONETIZATION_APP_ID ?? '');
  state = { client: new AppMonetizationClient({ region: REGION }), app }; // the SDK resolves the endpoint
  return state;
}

function requireSessionArgs(userId: string, urls: { returnUrl: string; refreshUrl: string }): void {
  if (!userId) throw new Error('userId is required');
  if (!urls.returnUrl || !urls.refreshUrl) throw new Error('returnUrl and refreshUrl are required');
}

/** The underlying SDK client and app identity, for any operation not wrapped below. */
export function monetization(): { client: AppMonetizationClient; app: AppIdentity } {
  return connect();
}

/** Records one billable action (or `quantity` of them) for a user. Call after the work succeeds. */
export async function meter(
  userId: string,
  eventType: string,
  options: { quantity?: number | string; clientToken?: string; properties?: Record<string, string> } = {},
): Promise<void> {
  const { client, app } = connect();
  await client.send(new PutEventCommand({
    appId: app.appId, scope: app.scope, userId, eventType,
    quantity: String(options.quantity ?? 1),
    timestamp: new Date(),
    clientToken: options.clientToken ?? randomUUID(), // pass a stable token to make a retry count once
    properties: options.properties,
  }));
}

/** Reports AWS usage (e.g. Bedrock tokens) the app incurred for a user, so its cost is attributed. */
export async function reportAwsUsage(
  userId: string,
  usage: { service: string; operation: string; quantity?: number | string; awsRegion?: string; properties?: Record<string, string> },
): Promise<void> {
  const { client, app } = connect();
  await client.send(new PutAwsServiceEventCommand({
    appId: app.appId, scope: app.scope, userId,
    service: usage.service, operation: usage.operation,
    quantity: usage.quantity === undefined ? undefined : String(usage.quantity),
    awsRegion: usage.awsRegion, properties: usage.properties,
    timestamp: new Date(), clientToken: randomUUID(),
  }));
}

/**
 * Reports one AWS SDK call the app made for a user, so its cost is attributed. Pass the client that made the
 * call, the command class name as a literal (e.g. 'ConverseCommand'), and the call's response: the service,
 * region and usage figures (token counts and other numeric fields) are read from them, as the old SDK's
 * instrumentation did.
 */
export async function reportAwsCall(
  userId: string,
  awsClient: { config: { serviceId?: string; region?: string | (() => Promise<string>) } },
  operation: string,
  response: unknown,
): Promise<void> {
  const { serviceId, region } = awsClient.config;
  if (!serviceId) throw new Error('reportAwsCall needs an AWS SDK v3 client (config.serviceId is missing)');
  const awsRegion = typeof region === 'function' ? await region() : region;
  await reportAwsUsage(userId, { service: serviceId, operation, awsRegion, properties: numericFields(response) });
}

const PROPERTY_KEY = /^[a-z][a-z0-9_.]*$/;

/**
 * Numeric fields of a modeled response, as snake_case dotted keys (usage.input_tokens). It reads the top level
 * and two nested levels, so a key has at most three segments (a.b.c), the same as the old SDK's instrumentClient.
 * Only plain objects are read. Arrays are skipped on purpose: in AWS SDK responses they hold payload (an
 * embedding vector, result items), not usage counters, and reading them would send one property per element.
 * Usage that a response carries only inside a list goes through reportAwsUsage with explicit properties.
 */
function numericFields(obj: unknown, prefix = '', out: Record<string, string> = {}, depth = 0): Record<string, string> {
  if (depth > 2 || obj === null || typeof obj !== 'object') return out;
  if (Array.isArray(obj)) return out; // payload, not usage (see above)
  const proto = Object.getPrototypeOf(obj);
  if (proto !== Object.prototype && proto !== null) return out; // skip binary bodies, streams, Dates
  for (const [key, value] of Object.entries(obj as Record<string, unknown>)) {
    if (key.startsWith('$') || key.startsWith('_')) continue;
    const snake = key.replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2').replace(/([a-z0-9])([A-Z])/g, '$1_$2').toLowerCase();
    const name = prefix ? `${prefix}.${snake}` : snake;
    if (typeof value === 'number' && Number.isFinite(value)) {
      if (PROPERTY_KEY.test(name)) out[name] = String(value);
    } else {
      numericFields(value, name, out, depth + 1);
    }
  }
  return out;
}

/**
 * Asks whether the user may perform the action now. Gate on `decision !== 'ALLOW'`. A user with no
 * subscription is a normal DENY (reason NO_SUBSCRIPTION). A thrown error means the check itself failed:
 * deny the request (fail closed) rather than serve it.
 */
export async function checkEntitlement(
  userId: string,
  eventType: string,
  quantity: number | string = 1,
): Promise<Pick<GetEntitlementDecisionCommandOutput, 'decision' | 'reason' | 'planId' | 'metrics'>> {
  const { client, app } = connect();
  const { decision, reason, planId, metrics } = await client.send(new GetEntitlementDecisionCommand({
    appId: app.appId, scope: app.scope, userId, eventType, quantity: String(quantity),
  }));
  return { decision, reason, planId, metrics };
}

interface SessionUrls { returnUrl: string; refreshUrl: string; sessionDurationSeconds?: number }

// Hosted URLs carry a one-time session credential: mint a fresh one per use, never cache, store or log it.
// Both helpers below refuse a URL that is not on HOSTED_ORIGIN (isTrustedHostedUrl), and an empty userId,
// returnUrl or refreshUrl.

/** Hosted pricing page (plan selection). Returns `{ url, expiresAt }`. */
export async function createPricingSession(userId: string, urls: SessionUrls): Promise<{ url: string; expiresAt?: Date }> {
  requireSessionArgs(userId, urls);
  const { client, app } = connect();
  const { outcome } = await client.send(new CreateSubscriptionCheckoutSessionCommand({
    appId: app.appId, scope: app.scope, userId, ...urls, clientToken: randomUUID(), // no planId: plan selection
  }));
  const selection = outcome?.planSelectionRequired;
  if (!selection?.pricingUrl) throw new Error('No hosted pricing URL was returned');
  if (!isTrustedHostedUrl(selection.pricingUrl)) throw new Error('The hosted pricing URL is not on a trusted origin');
  return { url: selection.pricingUrl, expiresAt: selection.expiresAt };
}

/** Hosted billing portal (current plan, usage, invoices, change or cancel). Returns `{ url, expiresAt }`. */
export async function createBillingPortalSession(userId: string, urls: SessionUrls): Promise<{ url: string; expiresAt?: Date }> {
  requireSessionArgs(userId, urls);
  const { client, app } = connect();
  const out = await client.send(new CreateBillingPortalSessionCommand({
    appId: app.appId, scope: app.scope, userId, ...urls, clientToken: randomUUID(),
  }));
  if (!out.billingPortalUrl) throw new Error('No billing portal URL was returned');
  if (!isTrustedHostedUrl(out.billingPortalUrl)) throw new Error('The billing portal URL is not on a trusted origin');
  return { url: out.billingPortalUrl, expiresAt: out.expiresAt };
}

/**
 * Subscribes the user to `planId`, or changes their plan. Act on exactly one member of the result:
 * `paymentRequired.checkoutUrl` (redirect), `paymentNotRequired` (applied, nothing to charge), or
 * `planSelectionRequired.pricingUrl` (redirect). The return URL is not proof of payment: confirm with
 * `getSubscription` before unlocking anything.
 */
export async function createSubscriptionCheckout(userId: string, planId: string, urls: SessionUrls): Promise<CheckoutOutcome> {
  const { client, app } = connect();
  const { outcome } = await client.send(new CreateSubscriptionCheckoutSessionCommand({
    appId: app.appId, scope: app.scope, userId, planId, ...urls, clientToken: randomUUID(),
  }));
  if (!outcome) throw new Error('No checkout outcome was returned');
  // The pricing URL is the hosted pricing page, so it gets the same origin check as createPricingSession.
  // paymentRequired.checkoutUrl is the payment processor's page, which is not on HOSTED_ORIGIN.
  const pricingUrl = outcome.planSelectionRequired?.pricingUrl;
  if (pricingUrl !== undefined && !isTrustedHostedUrl(pricingUrl)) {
    throw new Error('The hosted pricing URL is not on a trusted origin');
  }
  return outcome;
}

/** One-time purchase checkout. Redirect to `url`; confirm the purchase with `checkEntitlement`. */
export async function createOneTimeCheckout(
  userId: string,
  items: CheckoutItem[],
  returnUrl: string,
): Promise<{ url: string; expiresAt?: Date; checkoutSessionId?: string }> {
  const { client, app } = connect();
  const out = await client.send(new CreateOneTimeCheckoutSessionCommand({
    appId: app.appId, scope: app.scope, userId, items, returnUrl, clientToken: randomUUID(),
  }));
  if (!out.checkoutUrl) throw new Error('No checkout URL was returned');
  return { url: out.checkoutUrl, expiresAt: out.expiresAt, checkoutSessionId: out.checkoutSessionId };
}

/** The user's subscription, or `null` when they have none. */
export async function getSubscription(userId: string): Promise<GetSubscriptionCommandOutput | null> {
  const { client, app } = connect();
  try {
    return await client.send(new GetSubscriptionCommand({ appId: app.appId, scope: app.scope, userId }));
  } catch (e) {
    if ((e as { name?: string })?.name === 'ResourceNotFoundException') return null;
    throw e;
  }
}

/**
 * Cancels at the end of the current period. Read `cancellationEffectiveAt` for when it takes effect.
 * The service rejects a stale request, so this sends the latest change it read and retries on conflict.
 */
export async function cancelSubscription(userId: string): Promise<CancelSubscriptionCommandOutput> {
  const { client, app } = connect();
  for (let attempt = 0; ; attempt++) {
    const current = await getSubscription(userId);
    if (!current?.subscription?.planId) throw new Error('The user has no active subscription to cancel');
    const effectiveAt = current.pendingChange?.effectiveAt ?? current.subscription.effectiveAt;
    try {
      return await client.send(new CancelSubscriptionCommand({ appId: app.appId, scope: app.scope, userId, effectiveAt }));
    } catch (e) {
      if ((e as { name?: string })?.name !== 'ConflictException' || attempt >= 2) throw e;
      await new Promise((r) => setTimeout(r, 100 + Math.random() * 200));
    }
  }
}
