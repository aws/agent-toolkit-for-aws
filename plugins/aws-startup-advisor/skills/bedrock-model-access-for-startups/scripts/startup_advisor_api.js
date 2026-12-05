'use strict';
// The Startup Advisor API, as the skill calls it. Every call to the service goes through this module, signed with
// SigV4 by the bundled AWS SDK, with the credentials of the account the founder confirmed. The service takes the
// account from that signature: no call ever sends an account ID.
//
// The service (Smithy RPC v2 CBOR: every call is POST <servicePath><OperationName> with a CBOR map as its body):
//   StartBenefitRedemption  { clientToken, request: { increasedBedrockAccess: { accessLevel } } }
//                           answers { id, arn, benefitName, request, createdAt }: the new request, with no status.
//   GetBenefitRedemption    { id } answers the request with status, statusDetails.<status>.reason, request,
//                           createdAt and updatedAt (dates in seconds).
//   ListBenefitRedemptions  { benefitName, maxResults, nextToken } answers { benefitRedemptions, nextToken }: every
//                           request the account ever made, in no useful order, with a status and no reason.
// What the skill has to work out itself (lib/redemptions.js has the rules, shared with the IDE extension):
//   - which request is the account's request. The service accepts a second request and rejects it shortly after
//     ("another review in progress"), so the newest one may be that copy: it is never shown as the account's.
//   - the row an open request shows. The service says only "in review", so "received", the nudge at 30 minutes and
//     the reminder on day 7 are timed from the date the request was submitted, and a request still open 11 days
//     after that date shows "couldn't finish" and no longer blocks a new one.
// A repeated start is not recognized by its token: every start that gets through creates a request. So a start is
// retried only when the service says it was throttled (nothing was created), and after any other failure the
// caller looks for a created request before it tells the founder anything.
//
// Every call names the client in the standard User-Agent header: aws-startup-advisor-skill/<SKILL_VERSION>,
// SKILL.md's metadata.version, and nothing else.
//   startRequest({ level, entryPoint, clientToken })   level: "all" | "standard". entryPoint is the caller's own
//                            record of where the request started (usage data): the service has no member for it.
//   getStatus(known)         the account's request. known: { id, createdAt } of the request this machine started,
//                            when it has one, which is read directly while it is still the open one.
// Both resolve, never reject, to
//   { ok: true, request: null | { id, level, submittedAt (ms), row, open, resolvedAt (ms, once it ended) }, attempts }
//   { ok: false, error, attempts }, with error one of:
//     permission     access denied, and the text names a startups: action: the identity lacks the permission
//                    (the skill shows the missing-permission text and offers help)
//     not_available  access denied with no such text: the service isn't taking these calls (it is switched off,
//                    or this account isn't let in). The "not available right now" text.
//     throttled      429 or a throttling error type, still failing after the retries (start: row 4)
//     already_open   409 ConflictException: the account already has an open request (row 5)
//     network        no answer: connection failure or timeout (start: row 4; status: "couldn't check")
//     expired        the signing credentials have expired (the expired sign-in state)
//     not_signed_in  no usable credentials (the not-signed-in state)
//     update_required  the service refuses this version of the skill (the update-required text)
//     unavailable    a 5xx (start: row 4; status: "couldn't check")
//     other          anything else, including an answer of the wrong shape or a status this version doesn't know
//                    (start: row 15; status: "couldn't check"). Logged to stderr with the operation, HTTP status,
//                    error type and request ID only, and never shown raw.
// Reads are retried on throttling, 5xx and network failures with exponential backoff and full jitter, waiting at
// least as long as the service's own hint, up to retry.attempts calls; each call has a timeoutMs limit.
const { testOverride } = require('./test_overrides.js');
const crypto = require('node:crypto');
const CBOR = require('./cbor.js');
const REDEMPTIONS = require('./lib/redemptions.js');
const { log } = require('./log.js');
const { withDeadline } = require('./deadline.js');
const { proxyAgents } = require('./proxy_agents.js');

// The access level in the skill's own records (usage data), and as the service names it.
const LEVELS = Object.freeze({ all: 'ALL', standard: 'STANDARD' });
const WIRE_LEVELS = Object.freeze({ all: 'FULL_ACCESS', standard: 'STANDARD_ACCESS' });
const BENEFIT_NAME = 'increasedbedrockaccess';
const ENTRY_POINTS = Object.freeze(['FOR_YOU', 'PROMPTS', 'ALERT', 'CHAT']);
// The skill's version, which must equal SKILL.md's metadata.version, and the User-Agent every call sends.
const SKILL_VERSION = '0.1.0';
const CLIENT = `aws-startup-advisor-skill/${SKILL_VERSION}`;
const CLIENT_TOKEN = /^[\w-]{1,64}$/; // a UUID, as the skill makes them
const OPERATIONS = Object.freeze(['startRequest', 'getRequest', 'listRequests']);

const DEFAULT_CONFIG = Object.freeze({
  backend: 'http',
  endpoint: 'https://startups.us-east-1.api.aws/',
  region: 'us-east-1',
  signingName: 'startups',
  // Whether startRequest sends clientToken. The service accepts it and doesn't use it yet.
  sendClientToken: true,
  timeoutMs: 10000,
  retry: Object.freeze({ attempts: 3, baseDelayMs: 200, maxDelayMs: 2000 }),
  // Every operation is POST <servicePath><name>.
  servicePath: '/service/Startups/operation/',
  operations: Object.freeze({ startRequest: 'StartBenefitRedemption', getRequest: 'GetBenefitRedemption', listRequests: 'ListBenefitRedemptions' }),
  // The name of a request's ID in the get operation's input, tried in this order: the service is moving from the
  // second name to the first.
  idMembers: Object.freeze(['id', 'benefitRedemptionId']),
  // Reading the list: the page size, and how many pages and requests one status check reads at most.
  list: Object.freeze({ pageSize: 50, maxPages: 20, maxFetches: 8 }),
});

const ACCESS_DENIED = new Set(['AccessDeniedException', 'AccessDenied', 'UnauthorizedOperation']);
const THROTTLING = new Set(['ThrottlingException', 'Throttling', 'TooManyRequestsException', 'RequestLimitExceeded', 'SlowDown']);
const EXPIRED_TOKEN = new Set(['ExpiredTokenException', 'ExpiredToken', 'RequestExpired']);
const BAD_CREDENTIALS = new Set(['UnrecognizedClientException', 'InvalidClientTokenId', 'MissingAuthenticationTokenException']);
const LOOPBACK = new Set(['127.0.0.1', 'localhost', '[::1]']);
// The service's error for a retired version of the skill.
const CLIENT_REFUSED = new Set(['ClientVersionNotSupportedException', 'ClientVersionNotSupported']);

function merge(base, override) {
  const out = Object.assign({}, base);
  for (const [key, value] of Object.entries(override || {})) {
    if (key === '__proto__' || key === 'constructor' || key === 'prototype') continue;
    out[key] = value && typeof value === 'object' && !Array.isArray(value) && base[key] && typeof base[key] === 'object' ? merge(base[key], value) : value;
  }
  return out;
}

function invalid(message) {
  return new Error(`Startup Advisor API config: ${message}`);
}

function validate(config) {
  if (config.backend !== 'http') throw invalid('backend must be "http"');
  let url;
  try {
    url = new URL(config.endpoint);
  } catch {
    throw invalid('endpoint must be a URL');
  }
  // Signed requests go over HTTPS; plain HTTP is allowed only to this machine, for tests.
  if (url.protocol !== 'https:' && !(url.protocol === 'http:' && LOOPBACK.has(url.hostname))) throw invalid('endpoint must use https');
  for (const key of ['region', 'signingName']) if (typeof config[key] !== 'string' || !config[key]) throw invalid(`${key} is required`);
  if (typeof config.sendClientToken !== 'boolean') throw invalid('sendClientToken must be true or false');
  if (!(config.timeoutMs > 0)) throw invalid('timeoutMs must be positive');
  const r = config.retry;
  if (!(Number.isInteger(r.attempts) && r.attempts >= 1 && r.attempts <= 5) || !(r.baseDelayMs >= 0) || !(r.maxDelayMs >= r.baseDelayMs)) throw invalid('retry needs attempts 1 to 5 and 0 <= baseDelayMs <= maxDelayMs');
  if (typeof config.servicePath !== 'string' || !config.servicePath.startsWith('/') || !config.servicePath.endsWith('/')) throw invalid('servicePath must start and end with /');
  for (const op of OPERATIONS) {
    if (typeof config.operations[op] !== 'string' || !/^[A-Za-z]\w*$/.test(config.operations[op])) throw invalid(`operations.${op} must be the operation's name`);
  }
  if (!Array.isArray(config.idMembers) || !config.idMembers.length || config.idMembers.some((m) => typeof m !== 'string' || !m)) throw invalid('idMembers must list at least one member name');
  const l = config.list;
  if (!l || !(Number.isInteger(l.pageSize) && l.pageSize >= 1 && l.pageSize <= 50) || !(Number.isInteger(l.maxPages) && l.maxPages >= 1) || !(Number.isInteger(l.maxFetches) && l.maxFetches >= 1)) throw invalid('list needs pageSize 1 to 50, maxPages and maxFetches');
  return config;
}

/**
 * The API client's config: DEFAULT_CONFIG, with the tests' values merged over it (test_overrides.js), which
 * they use to reach a stand-in service.
 * @returns {object}
 * @throws {Error} when the config is invalid
 */
function loadConfig() {
  return validate(merge(DEFAULT_CONFIG, testOverride('startupAdvisorApi') || {}));
}

// "com.amazonaws.startups#ThrottlingException" or "ThrottlingException:http://…" → "ThrottlingException".
function errorTypeName(value) {
  if (typeof value !== 'string' || !value) return null;
  return value.split(':')[0].split('#').pop();
}

// An "access denied" for a missing permission names the action, in AWS's usual wording, whatever kind of policy
// refused it. The service's own refusals (it is switched off, or the account isn't let in) say "Access denied" and
// nothing else.
const DENIED_ACTION = /is not authorized to perform: startups:/i;
const HINT_LIMIT_MS = 5000; // the longest wait the service's own retry hint is given

/**
 * What one answer means. Exported for the tests.
 * @param {{status: number, errorType?: string, body?: object}} response
 * @returns {{ok: true, body: object}|{ok: false, error: string, retryable: boolean, retryAfterMs?: number}}
 */
function interpret(response) {
  const body = response.body && typeof response.body === 'object' ? response.body : {};
  const type = errorTypeName(response.errorType) || errorTypeName(body.__type || body.code);
  const status = response.status;
  if (status >= 200 && status < 300 && !type) return { ok: true, body };
  if (CLIENT_REFUSED.has(type) || (status === 426 && !type)) return { ok: false, error: 'update_required', retryable: false };
  if (ACCESS_DENIED.has(type) || (status === 403 && !type)) {
    return { ok: false, error: DENIED_ACTION.test(typeof body.message === 'string' ? body.message : '') ? 'permission' : 'not_available', retryable: false };
  }
  if (THROTTLING.has(type) || status === 429) {
    const hint = Number(body.retryAfterSeconds);
    return Object.assign({ ok: false, error: 'throttled', retryable: true }, hint > 0 ? { retryAfterMs: Math.min(hint * 1000, HINT_LIMIT_MS) } : {});
  }
  if (type === 'ConflictException' || status === 409) return { ok: false, error: 'already_open', retryable: false };
  if (type === 'ResourceNotFoundException' || status === 404) return { ok: false, error: 'not_found', retryable: false };
  if (EXPIRED_TOKEN.has(type)) return { ok: false, error: 'expired', retryable: false };
  if (BAD_CREDENTIALS.has(type)) return { ok: false, error: 'not_signed_in', retryable: false };
  return status >= 500 ? { ok: false, error: 'unavailable', retryable: true } : { ok: false, error: 'other', retryable: false, status };
}

// A call that threw: the network, a timeout, or credentials the SDK couldn't resolve.
function interpretFailure(err, classify) {
  const c = classify(err);
  if (c.status === 'blocked') return { ok: false, error: 'network', retryable: true };
  if (c.status === 'expired') return { ok: false, error: 'expired', retryable: false };
  if (c.status === 'none') return { ok: false, error: 'not_signed_in', retryable: false };
  return { ok: false, error: 'other', retryable: false };
}

/**
 * How long to wait before retry number `attempt` (1 for the first retry): full jitter on capped
 * exponential backoff.
 * @returns {number} milliseconds
 */
function backoffMs(retry, attempt, random = Math.random) {
  return Math.floor(random() * Math.min(retry.maxDelayMs, retry.baseDelayMs * 2 ** (attempt - 1)));
}

function joinPath(base, path) {
  return `${base.replace(/\/+$/, '')}${path}`;
}

function parseJson(text) {
  try {
    return text ? JSON.parse(text) : {};
  } catch {
    return {};
  }
}

// Sends signed HTTPS requests to the real service.
function httpTransport(config, credentials, sdk) {
  const url = new URL(config.endpoint);
  const handler = new sdk.NodeHttpHandler(Object.assign({ connectionTimeout: Math.min(3000, config.timeoutMs), requestTimeout: config.timeoutMs, throwOnRequestTimeout: true }, proxyAgents()));
  const signer = new sdk.SignatureV4({ credentials: credentials.provider, region: config.region, service: config.signingName, sha256: sdk.Sha256 });
  return {
    async send(op, body, abortSignal) {
      const payload = body === null ? undefined : JSON.stringify(body);
      const headers = Object.assign({ host: url.host, accept: 'application/json' }, payload ? { 'content-type': 'application/json' } : {}, op.headers);
      const request = new sdk.HttpRequest({
        protocol: url.protocol, hostname: url.hostname, port: url.port ? Number(url.port) : undefined,
        method: op.method, path: joinPath(url.pathname, op.path), headers, body: payload,
      });
      const signed = await signer.sign(request);
      const { response } = await handler.handle(signed, { abortSignal });
      const text = Buffer.from(await sdk.streamCollector(response.body)).toString('utf8');
      return { status: response.statusCode, errorType: response.headers['x-amzn-errortype'], requestId: response.headers['x-amzn-requestid'], body: parseJson(text) };
    },
    close() {
      handler.destroy();
      credentials.close();
    },
  };
}

// Sends signed HTTPS requests to the real Startup Advisor service, in its own format: each operation is a POST to
// <servicePath><name> with a CBOR map as its body, and the answer is a CBOR map, an error's type under "__type".
function rpcTransport(config, credentials, sdk) {
  const url = new URL(config.endpoint);
  const handler = new sdk.NodeHttpHandler(Object.assign({ connectionTimeout: Math.min(3000, config.timeoutMs), requestTimeout: config.timeoutMs, throwOnRequestTimeout: true }, proxyAgents()));
  const signer = new sdk.SignatureV4({ credentials: credentials.provider, region: config.region, service: config.signingName, sha256: sdk.Sha256 });
  return {
    async send(key, input, headers, abortSignal) {
      const payload = CBOR.encode(input || {});
      const request = new sdk.HttpRequest({
        protocol: url.protocol, hostname: url.hostname, port: url.port ? Number(url.port) : undefined, method: 'POST',
        path: joinPath(url.pathname, `${config.servicePath}${config.operations[key]}`),
        headers: Object.assign({ host: url.host, 'smithy-protocol': 'rpc-v2-cbor', accept: 'application/cbor', 'content-type': 'application/cbor', 'content-length': String(payload.length) }, headers),
        body: payload,
      });
      const signed = await signer.sign(request);
      const { response } = await handler.handle(signed, { abortSignal });
      const bytes = Buffer.from(await sdk.streamCollector(response.body));
      // Only an answer in the service's own format is read. Anything else (a proxy's page, say) has no body here.
      let body = null;
      if (response.headers['smithy-protocol'] === 'rpc-v2-cbor' || /cbor/i.test(response.headers['content-type'] || '')) {
        try {
          body = bytes.length ? CBOR.decode(bytes) : {};
        } catch {
          body = null;
        }
      }
      const date = Date.parse(response.headers.date);
      return {
        status: response.statusCode, errorType: response.headers['x-amzn-errortype'], requestId: response.headers['x-amzn-requestid'],
        body, unreadable: body === null || typeof body !== 'object', now: Number.isFinite(date) ? date : Date.now(),
      };
    },
    close() {
      handler.destroy();
      credentials.close();
    },
  };
}

// A request the service has only just created can be missing from its reads for a moment.
const JUST_CREATED_MS = 60 * 1000;

/**
 * The API client for one command.
 * @param {object} options
 * @param {object} options.config loadConfig()'s result
 * @param {{provider: Function, close: Function}} options.credentials the confirmed account's credentials, from aws_signin.credentialsFor()
 * @param {object} options.sdk the bundled AWS SDK
 * @param {(err: Error) => object} options.classify aws_signin.classify, for errors thrown by the SDK
 * @param {(ms: number) => Promise<void>} [options.sleep] for the tests
 * @returns {{startRequest: Function, getStatus: Function, close: Function}}
 */
function createClient({ config, credentials, sdk, classify, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) }) {
  const transport = rpcTransport(config, credentials, sdk);
  const headers = Object.freeze({ 'user-agent': CLIENT }); // on every call: only the skill and its version
  let idMember = 0; // which of config.idMembers the service takes

  // One operation, with its retries. retrySafe: which failures may be tried again without a second effect.
  async function call(key, input, retrySafe) {
    const name = config.operations[key];
    for (let attempt = 1; ; attempt++) {
      let outcome;
      let response = {};
      try {
        response = await withDeadline((signal) => transport.send(key, input, headers, signal), config.timeoutMs, 'The Startup Advisor API call');
        outcome = response.unreadable ? { ok: false, error: response.status >= 500 ? 'unavailable' : 'other', retryable: response.status >= 500, status: response.status } : interpret(response);
      } catch (err) {
        outcome = interpretFailure(err, classify);
      }
      if (outcome.ok) return { ok: true, body: outcome.body, now: Number.isFinite(response.now) ? response.now : Date.now(), attempts: attempt };
      const last = !outcome.retryable || !retrySafe.includes(outcome.error) || attempt >= config.retry.attempts;
      const fields = { operation: name, attempt, error: outcome.error, status: response.status, errorType: errorTypeName(response.errorType || (response.body && response.body.__type)), requestId: response.requestId };
      if (last && (outcome.error === 'other' || outcome.error === 'unavailable')) log('error', 'startup_advisor_api.failed', fields);
      else log('debug', 'startup_advisor_api.failed', fields);
      if (last) return { ok: false, error: outcome.error, status: outcome.status, attempts: attempt };
      await sleep(Math.max(backoffMs(config.retry, attempt), outcome.retryAfterMs || 0));
    }
  }
  const READ = ['throttled', 'unavailable', 'network'];
  // A start is tried again only when the service throttled it: then nothing was created. After any other failure a
  // request may exist, and a second start would create a second one.
  const START = ['throttled'];

  // One request by its ID. The ID's member name is tried under each of config.idMembers: an answer that says the
  // input was wrong (a 400 of no known kind) moves on to the next name, once.
  async function getRequest(id) {
    let attempts = 0;
    for (;;) {
      const result = await call('getRequest', { [config.idMembers[idMember]]: id }, READ);
      attempts += result.attempts;
      if (!result.ok && result.error === 'other' && result.status === 400 && idMember + 1 < config.idMembers.length) {
        idMember += 1;
        continue;
      }
      if (!result.ok) return { ok: false, error: result.error, attempts };
      try {
        return { ok: true, request: REDEMPTIONS.normalize(result.body), now: result.now, attempts };
      } catch {
        return { ok: false, error: 'other', attempts };
      }
    }
  }

  // Every request the account has, as the list gives them: a status and dates, no reason.
  async function listRequests() {
    const all = [];
    let attempts = 0;
    let now = null;
    let nextToken;
    for (let page = 0; page < config.list.maxPages; page++) {
      const result = await call('listRequests', { benefitName: BENEFIT_NAME, maxResults: config.list.pageSize, nextToken }, READ);
      attempts += result.attempts;
      if (!result.ok) return { ok: false, error: result.error, attempts };
      now = result.now;
      const items = result.body.benefitRedemptions;
      if (!Array.isArray(items)) return { ok: false, error: 'other', attempts };
      try {
        for (const item of items) all.push(REDEMPTIONS.normalize(item));
      } catch {
        return { ok: false, error: 'other', attempts };
      }
      nextToken = result.body.nextToken;
      if (typeof nextToken !== 'string' || !nextToken) return { ok: true, requests: all, now, attempts }; // the last page: no token (an empty one reads the same)
    }
    return { ok: false, error: 'other', attempts }; // more pages than one check reads: nothing is guessed from a part
  }

  // The request this machine started, read directly while it is still the open one. null: look at the whole list
  // (it ended, it turned out to be a copy of another request, or the service doesn't have it).
  async function known(mine) {
    const got = await getRequest(mine.id);
    if (got.ok) {
      const r = got.request;
      return REDEMPTIONS.isLive(r, got.now) ? { ok: true, request: REDEMPTIONS.view(r, got.now), attempts: got.attempts } : { next: true, attempts: got.attempts };
    }
    if (got.error !== 'not_found') return { ok: false, error: got.error, attempts: got.attempts };
    // Created a moment ago, and not readable yet: it is the open request, as the start said.
    const createdAt = Number(mine.createdAt);
    if (Number.isFinite(createdAt) && Math.abs(Date.now() - createdAt) < JUST_CREATED_MS && LEVELS[mine.level]) {
      return { ok: true, request: { id: mine.id, level: mine.level, submittedAt: createdAt, row: '6', open: true }, attempts: got.attempts };
    }
    return { next: true, attempts: got.attempts };
  }

  return {
    /**
     * Starts a request for the signed account (StartBenefitRedemption).
     * clientToken names one founder's one request: the same token goes with every try of it. The service accepts it
     * and doesn't use it yet, so the skill doesn't rely on it: a start is retried here only when it was throttled,
     * and after any other failure the caller reads the status before it tells the founder anything.
     * @param {{level: 'all'|'standard', entryPoint?: string, clientToken?: string}} input the account comes from the
     *   signature. entryPoint is checked and not sent: the service has no member for it (the caller records it).
     */
    startRequest(input) {
      const keys = Object.keys(input || {});
      const entryPoint = (input || {}).entryPoint === undefined ? 'CHAT' : input.entryPoint;
      const clientToken = (input || {}).clientToken === undefined ? crypto.randomUUID() : input.clientToken;
      if (!keys.includes('level') || keys.some((k) => !['level', 'entryPoint', 'clientToken'].includes(k)) || !LEVELS[input.level]
        || !ENTRY_POINTS.includes(entryPoint) || typeof clientToken !== 'string' || !CLIENT_TOKEN.test(clientToken)) {
        throw new TypeError('startRequest takes only { level: "all" | "standard", entryPoint, clientToken }; the account comes from the signed request');
      }
      const body = { request: { increasedBedrockAccess: { accessLevel: WIRE_LEVELS[input.level] } } };
      if (config.sendClientToken) body.clientToken = clientToken;
      return (async () => {
        const result = await call('startRequest', body, START);
        if (!result.ok) return { ok: false, error: result.error === 'not_found' ? 'other' : result.error, attempts: result.attempts };
        // The answer has the new request's ID and date, and no status: it is open, and "received".
        const made = result.body;
        const id = made.id !== undefined ? made.id : made.benefitRedemptionId;
        const submittedAt = REDEMPTIONS.toMs(made.createdAt);
        if (typeof id !== 'string' || !id || !Number.isFinite(submittedAt)) {
          log('error', 'startup_advisor_api.failed', { operation: config.operations.startRequest, attempt: result.attempts, error: 'other' });
          return { ok: false, error: 'other', attempts: result.attempts };
        }
        return { ok: true, request: { id, level: input.level, submittedAt, row: '6', open: true }, attempts: result.attempts };
      })();
    },
    /**
     * The account's request: the open one, or else the latest (lib/redemptions.js has the rules).
     * @param {{id: string, createdAt: number, level: string}} [mine] the request this machine started, if any
     */
    async getStatus(mine) {
      let attempts = 0;
      if (mine && typeof mine.id === 'string' && mine.id) {
        const direct = await known(mine);
        attempts += direct.attempts;
        if (!direct.next) return Object.assign({}, direct, { attempts });
      }
      const listed = await listRequests();
      attempts += listed.attempts;
      if (!listed.ok) return { ok: false, error: listed.error === 'not_found' ? 'other' : listed.error, attempts };
      // The list has no reasons, so each candidate is read in turn: the first that isn't a copy of another request
      // is the account's request.
      let copy = null;
      let fetched = 0;
      for (const candidate of REDEMPTIONS.candidates(listed.requests, listed.now)) {
        if (fetched >= config.list.maxFetches) return { ok: false, error: 'other', attempts };
        fetched += 1;
        const got = await getRequest(candidate.id);
        attempts += got.attempts;
        if (!got.ok && got.error === 'not_found') continue; // gone since the list was read
        if (!got.ok) return { ok: false, error: got.error, attempts };
        let shown;
        try {
          shown = REDEMPTIONS.view(got.request, got.now);
        } catch {
          return { ok: false, error: 'other', attempts }; // a reason this version doesn't know: nothing is guessed
        }
        if (shown) return { ok: true, request: shown, attempts };
        if (!copy) copy = { request: got.request, now: got.now };
      }
      // Only copies: the service says a review is in progress, so the newest copy stands in for it.
      return { ok: true, request: copy ? REDEMPTIONS.standIn(copy.request, copy.now) : null, attempts };
    },
    close() {
      transport.close();
    },
  };
}

// The JSON transport, the retries and the error names are shared with bedrock_api.js, the skill's other signed client.
module.exports = {
  DEFAULT_CONFIG, LEVELS, WIRE_LEVELS, BENEFIT_NAME, ENTRY_POINTS, SKILL_VERSION, CLIENT, CLIENT_REFUSED, loadConfig, createClient, interpret, backoffMs,
  httpTransport, rpcTransport, interpretFailure, errorTypeName, merge, ACCESS_DENIED, THROTTLING, EXPIRED_TOKEN, BAD_CREDENTIALS, LOOPBACK,
};
