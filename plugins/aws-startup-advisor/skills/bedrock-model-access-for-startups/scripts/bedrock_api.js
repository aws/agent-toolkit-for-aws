'use strict';
// Amazon Bedrock's control plane, as the skill calls it after approval, with the founder's own sign-in: Anthropic's
// one-time use case details (the Claude use case step) and a current Claude model's availability (which also says
// when the model's AWS Marketplace subscription failed for the account's payment method). Every Bedrock call goes
// through this module.
//
// Where it calls (bedrock_access.js's bedrockRegions): always `region` (us-east-1), because the use case details count
// once per account across the commercial Regions, and the model's AWS Marketplace agreement is the account's too;
// and, when `profileRegion` is on and the chosen profile names another region, there as well. An opt-in Region
// needs its own submission, and an organization can deny calls outside its own Regions, so the step is done when
// either accepts. A profile's region with no Amazon Bedrock just fails there and is ignored.
//
// Operations (SigV4, signing name "bedrock"):
//   getUseCase()          GetUseCaseForModelAccess: GET /use-case-for-model-access. 200 { formData } when the account
//                         (or its organization's management account) submitted one; ResourceNotFoundException when
//                         not. Needs bedrock:GetUseCaseForModelAccess. The answer's formData is never read or kept.
//   getAvailability()     GetFoundationModelAvailability: GET /foundation-model-availability/{modelId}, for
//                         claudeModelId. agreementAvailability.status is AVAILABLE, PENDING, NOT_AVAILABLE or ERROR, and
//                         on ERROR its errorMessage is AWS Marketplace's "<reason code>:<reason>" (INVALID_PAYMENT_INSTRUMENT
//                         for the payment method: payment below). authorizationStatus is AUTHORIZED, or NOT_AUTHORIZED when
//                         Bedrock holds the model back from the account; it says nothing about the sign-in's permissions.
//                         Needs bedrock:GetFoundationModelAvailability.
//   putUseCase(form)      PutUseCaseForModelAccess: POST /use-case-for-model-access with { formData: base64(JSON) },
//                         the JSON having exactly companyName, companyWebsite, intendedUsers, industryOption,
//                         otherIndustryOption and useCases. Needs bedrock:PutUseCaseForModelAccess. Bedrock doesn't check
//                         the payment method here: the model's AWS Marketplace subscription, which follows, does.
// Each resolves, never rejects, to { ok: true, ... } or { ok: false, error }, with error one of:
//   permission        AccessDeniedException: the sign-in lacks the permission. When the message says a policy's Deny
//                     caused it ("... with an explicit deny in a service control policy"), the result also has
//                     blocked: { action, region, policy, resource } (EXPLICIT_DENY below): no added permission
//                     overrides that, so the skill tells the founder a policy blocks the call. When it says a
//                     policy that sets the most a sign-in can do doesn't allow the call ("... because no service
//                     control policy allows the ... action"; POLICY_LIMIT below), blocked also has limit: true,
//                     and its policy is the kind as IAM words it ("service control policy").
//   personal_details  ValidationException on putUseCase from Bedrock's personal-details detection ("We detected
//                     personally identifiable information (...) in your responses."; PERSONAL_DETAILS below)
//   not_authorized    ValidationException on putUseCase: "Your account is not authorized to perform this action.
//                     Please create a support case ..." (Bedrock holds the operation back from the account)
//   (any other ValidationException is other: the skill checks the form's fields and lengths itself)
//   throttled, network, expired, not_signed_in, other   as in startup_advisor_api.js
// Throttling, 5xx and network failures are retried with backoff and full jitter. Failures are logged with the
// operation, HTTP status, error type and request ID only: never a message, a form or an answer.
const { testOverride } = require('./test_overrides.js');
const SHARED = require('./startup_advisor_api.js');
const { log } = require('./log.js');
const { withDeadline } = require('./deadline.js');

const DEFAULT_CONFIG = Object.freeze({
  backend: 'http',
  endpoint: null, // null: https://bedrock.<region>.amazonaws.com
  region: 'us-east-1', // where every call goes
  profileRegion: true, // also call the chosen profile's own region, when it's a different one
  signingName: 'bedrock',
  // A current Claude model that still needs the use case details. Update it before this model is retired.
  claudeModelId: 'anthropic.claude-sonnet-4-6',
  timeoutMs: 10000,
  retry: Object.freeze({ attempts: 3, baseDelayMs: 200, maxDelayMs: 2000 }),
  operations: Object.freeze({
    getUseCase: Object.freeze({ name: 'GetUseCaseForModelAccess', method: 'GET', path: '/use-case-for-model-access' }),
    getAvailability: Object.freeze({ name: 'GetFoundationModelAvailability', method: 'GET', path: '/foundation-model-availability/{modelId}' }),
    putUseCase: Object.freeze({ name: 'PutUseCaseForModelAccess', method: 'POST', path: '/use-case-for-model-access' }),
  }),
});
const OPERATIONS = Object.freeze(Object.keys(DEFAULT_CONFIG.operations));
const AGREEMENT = Object.freeze(['AVAILABLE', 'PENDING', 'NOT_AVAILABLE', 'ERROR']);
const AUTHORIZATION = Object.freeze(['AUTHORIZED', 'NOT_AUTHORIZED']);
const FORM_FIELDS = Object.freeze(['companyName', 'companyWebsite', 'intendedUsers', 'industryOption', 'otherIndustryOption', 'useCases']);
// The AWS Marketplace reason code Bedrock reports when the account's payment method can't pay for the model's
// subscription: in agreementAvailability.errorMessage ("INVALID_PAYMENT_INSTRUMENT:A valid payment instrument must be
// provided."), and in a first model call's "Model access is denied due to INVALID_PAYMENT_INSTRUMENT:..."
const PAYMENT_PROBLEM = /\b(INVALID|MISSING)_PAYMENT_INSTRUMENT\b/;
// Bedrock's personal-details rejection, and its account hold on PutUseCaseForModelAccess.
const PERSONAL_DETAILS = /personally identifiable information/i;
const NOT_AUTHORIZED = /^Your account is not authorized to perform this action/i;
const MODEL_ID = /^[\w.:-]{1,256}$/;
// A region's name, as it goes into the endpoint's host name: us-east-1, ap-southeast-3, me-central-1.
const REGION = /^[a-z]{2}(?:-[a-z]+)+-\d{1,2}$/;

/**
 * Whether a value is a region's name. A profile's region setting is the founder's own text, and it becomes part of
 * a host name, so anything else is never called.
 * @param {*} value
 * @returns {boolean}
 */
function isRegion(value) {
  return typeof value === 'string' && REGION.test(value);
}

function invalid(message) {
  return new Error(`Amazon Bedrock API config: ${message}`);
}

function validate(config) {
  if (config.backend !== 'http') throw invalid('backend must be "http"');
  if (config.endpoint !== null) {
    let url;
    try {
      url = new URL(config.endpoint);
    } catch {
      throw invalid('endpoint must be a URL, or null');
    }
    // Signed requests go over HTTPS; plain HTTP is allowed only to this machine, for tests.
    if (url.protocol !== 'https:' && !(url.protocol === 'http:' && SHARED.LOOPBACK.has(url.hostname))) throw invalid('endpoint must use https');
  }
  if (!isRegion(config.region)) throw invalid('region must be a region name');
  if (typeof config.profileRegion !== 'boolean') throw invalid('profileRegion must be true or false');
  if (typeof config.signingName !== 'string' || !config.signingName) throw invalid('signingName is required');
  if (typeof config.claudeModelId !== 'string' || !MODEL_ID.test(config.claudeModelId)) throw invalid('claudeModelId must be a model ID');
  if (!(config.timeoutMs > 0)) throw invalid('timeoutMs must be positive');
  const r = config.retry;
  if (!(Number.isInteger(r.attempts) && r.attempts >= 1 && r.attempts <= 5) || !(r.baseDelayMs >= 0) || !(r.maxDelayMs >= r.baseDelayMs)) throw invalid('retry needs attempts 1 to 5 and 0 <= baseDelayMs <= maxDelayMs');
  for (const op of OPERATIONS) {
    const o = config.operations[op];
    if (!o || typeof o.name !== 'string' || !/^(GET|POST|PUT)$/.test(o.method) || typeof o.path !== 'string' || !o.path.startsWith('/')) throw invalid(`operations.${op} needs a name, a method and a path`);
  }
  return config;
}

/**
 * The Bedrock client's config: DEFAULT_CONFIG, with the tests' values merged over it (test_overrides.js), which
 * they use to reach a stand-in endpoint.
 * @returns {object}
 * @throws {Error} when the config is invalid
 */
function loadConfig() {
  return validate(SHARED.merge(DEFAULT_CONFIG, testOverride('controlPlaneApi') || {}));
}

/**
 * The endpoint for a region: the config's, or Bedrock's own.
 * @returns {string}
 */
function endpointFor(config, region) {
  return config.endpoint || `https://bedrock.${region}.amazonaws.com`;
}

/**
 * The request body PutUseCaseForModelAccess takes: { formData: base64 of the form's JSON, in UTF-8 }.
 * @param {object} form exactly FORM_FIELDS, each a string
 * @returns {{formData: string}}
 * @throws {TypeError} for any other field, or a value that isn't a string
 */
function putBody(form) {
  const keys = Object.keys(form || {});
  if (keys.length !== FORM_FIELDS.length || !FORM_FIELDS.every((k) => keys.includes(k) && typeof form[k] === 'string')) {
    throw new TypeError(`putUseCase takes exactly ${FORM_FIELDS.join(', ')}, as strings`);
  }
  const json = JSON.stringify(Object.fromEntries(FORM_FIELDS.map((k) => [k, form[k]])));
  return { formData: Buffer.from(json, 'utf8').toString('base64') };
}

// IAM's wording when a policy's Deny statement refused the call (IAM User Guide, "Troubleshoot access denied error
// messages"): "User: <arn> is not authorized to perform: <action> on resource: <arn> with an explicit deny in a
// <type> policy[: <policy ARN>]". Only the kind of policy, the policy's ARN and the resource's ARN are read, each
// limited to what such a value can hold; the message itself is never kept or logged. A service that words its
// refusal another way is treated as a missing permission, as before. Amazon Bedrock words it this way (for an
// identity-based policy's Deny): GetUseCaseForModelAccess and PutUseCaseForModelAccess name no
// resource ("... is not authorized to perform: bedrock:GetUseCaseForModelAccess with an explicit deny in an
// identity-based policy"), and GetFoundationModelAvailability names the model ("... on resource:
// arn:aws:bedrock:us-east-1::foundation-model/<model ID> with an explicit deny in an identity-based policy"). IAM
// refuses the submission before Bedrock checks the form: one sent with no form got this answer, not a
// ValidationException. A service control policy's Deny (for a member account of an
// organization) is worded the same for all three, with the policy's ARN added: "... with an explicit deny in a
// service control policy: arn:aws:organizations::<account>:policy/o-<id>/service_control_policy/p-<id>".
const EXPLICIT_DENY = /with an explicit deny in (an identity-based policy|a service control policy|a resource control policy|a permissions boundary|a session policy|a VPC endpoint policy|a resource-based policy)(?:: (arn:[\w:/+=,.@*-]{1,512}))?/i;
const DENIED_RESOURCE = /on resource: (arn:[\w:/+=,.@*-]{1,512})/;
// IAM's wording when nothing denies the call and a policy that sets the most a sign-in can do doesn't allow it (the
// same guide): "... is not authorized to perform: <action> [on resource: <arn>] because no <type> policy allows the
// <action> action", for a service control policy, a permissions boundary, a session policy or a VPC endpoint
// policy. No permission added to the sign-in changes that either. The same words about an identity-based policy
// are the ordinary missing permission, and about a resource-based policy they aren't read: both stay as before.
// Seen from the real service for a permissions boundary and a session policy, on the use case calls and on
// a model call: Bedrock words it as the guide does ("... because no permissions boundary allows the
// bedrock:GetUseCaseForModelAccess action"). For a service control policy and a VPC endpoint policy it is the
// guide's wording.
const POLICY_LIMIT = /because no (service control policy|permissions boundary|session policy|VPC endpoint policy) allows the [\w:*-]{1,128} action/i;
const kindOf = (text) => text.toLowerCase().replace('vpc', 'VPC');
// What a refusal says about the policy behind it: { policy, resource } for an explicit deny, the same with
// limit: true for a policy that doesn't allow the call, or null (a missing permission, or other wording).
function explicitDeny(message) {
  const resource = DENIED_RESOURCE.exec(message);
  const m = EXPLICIT_DENY.exec(message);
  if (m) return { policy: m[2] ? `${kindOf(m[1])} (${m[2]})` : kindOf(m[1]), resource: resource ? resource[1] : null };
  const limit = POLICY_LIMIT.exec(message);
  if (limit) return { policy: kindOf(limit[1]), resource: resource ? resource[1] : null, limit: true };
  return null;
}

function messageOf(body) {
  if (!body || typeof body !== 'object') return '';
  const m = body.message || body.Message;
  return typeof m === 'string' ? m : '';
}

/**
 * What one response means, for one operation. Exported for the tests.
 * @param {string} key one of OPERATIONS
 * @param {{status: number, errorType?: string, body?: object}} response
 * @returns {object} { ok: true, ... } or { ok: false, error, retryable }
 */
function interpret(key, response) {
  const body = response.body || {};
  const type = SHARED.errorTypeName(response.errorType) || SHARED.errorTypeName(body.__type || body.code);
  const status = response.status;
  if (status >= 200 && status < 300 && !type) {
    if (key === 'getUseCase') return { ok: true, found: typeof body.formData === 'string' && body.formData.length > 0 };
    if (key === 'getAvailability') {
      const a = body.agreementAvailability || {};
      const agreement = a.status;
      if (!AGREEMENT.includes(agreement)) return { ok: false, error: 'other', retryable: false };
      const payment = (agreement === 'ERROR' || agreement === 'NOT_AVAILABLE') && typeof a.errorMessage === 'string' && PAYMENT_PROBLEM.test(a.errorMessage);
      return { ok: true, agreement, authorization: AUTHORIZATION.includes(body.authorizationStatus) ? body.authorizationStatus : null, payment };
    }
    return { ok: true };
  }
  if (key === 'getUseCase' && (type === 'ResourceNotFoundException' || (status === 404 && !type))) return { ok: true, found: false };
  if (SHARED.ACCESS_DENIED.has(type) || (status === 403 && !type)) {
    const blocked = explicitDeny(messageOf(body));
    return blocked ? { ok: false, error: 'permission', retryable: false, blocked } : { ok: false, error: 'permission', retryable: false };
  }
  if (key === 'putUseCase' && type === 'ValidationException') {
    const message = messageOf(body);
    const error = PERSONAL_DETAILS.test(message) ? 'personal_details' : NOT_AUTHORIZED.test(message) ? 'not_authorized' : 'other';
    return { ok: false, error, retryable: false };
  }
  if (SHARED.THROTTLING.has(type) || status === 429) return { ok: false, error: 'throttled', retryable: true };
  if (SHARED.EXPIRED_TOKEN.has(type)) return { ok: false, error: 'expired', retryable: false };
  if (SHARED.BAD_CREDENTIALS.has(type)) return { ok: false, error: 'not_signed_in', retryable: false };
  return { ok: false, error: 'other', retryable: status >= 500 };
}

/**
 * The Bedrock client for one command.
 * @param {object} options
 * @param {object} options.config loadConfig()'s result
 * @param {string} options.region where to call (the config's region, or the chosen profile's)
 * @param {{provider: Function, close: Function}} options.credentials the chosen profile's credentials
 * @param {object} options.sdk the bundled AWS SDK
 * @param {(err: Error) => object} options.classify aws_signin.classify
 * @param {(ms: number) => Promise<void>} [options.sleep] for the tests
 * @returns {{getUseCase: Function, getAvailability: Function, putUseCase: Function, close: Function}}
 */
function createClient({ config, region, credentials, sdk, classify, sleep = (ms) => new Promise((r) => setTimeout(r, ms)) }) {
  const transport = SHARED.httpTransport(Object.assign({}, config, { endpoint: endpointFor(config, region), region }), credentials, sdk);

  async function call(key, body) {
    const base = config.operations[key];
    const op = Object.assign({ key, headers: {} }, base, { path: base.path.replace('{modelId}', encodeURIComponent(config.claudeModelId)) });
    for (let attempt = 1; ; attempt++) {
      let outcome;
      let response = {};
      try {
        response = await withDeadline((signal) => transport.send(op, body, signal), config.timeoutMs, 'The Amazon Bedrock API call');
        outcome = interpret(key, response);
      } catch (err) {
        outcome = SHARED.interpretFailure(err, classify);
      }
      if (outcome.ok) {
        delete outcome.retryable;
        return Object.assign(outcome, { attempts: attempt });
      }
      const last = !outcome.retryable || attempt >= config.retry.attempts;
      const fields = { operation: op.name, attempt, error: outcome.error, status: response.status, errorType: SHARED.errorTypeName(response.errorType), requestId: response.requestId };
      if (last && outcome.error === 'other') log('error', 'bedrock_api.failed', fields);
      else log('debug', 'bedrock_api.failed', fields);
      // An explicit deny, or a policy that doesn't allow the call, goes on with which call it was and where, for the
      // message to whoever manages the policy.
      if (last && outcome.blocked) return { ok: false, error: outcome.error, attempts: attempt, blocked: Object.assign({ action: `bedrock:${op.name}`, region }, outcome.blocked) };
      if (last) return { ok: false, error: outcome.error, attempts: attempt };
      await sleep(SHARED.backoffMs(config.retry, attempt));
    }
  }

  return {
    /** Whether the signed account (or its organization) already submitted the use case details. */
    getUseCase: () => call('getUseCase', null),
    /** The Claude model's availability for the account: { agreement, authorization, payment }. */
    getAvailability: () => call('getAvailability', null),
    /**
     * Submits the founder's answers for the signed account. The account comes from the signature.
     * @param {object} form exactly FORM_FIELDS
     */
    putUseCase: (form) => call('putUseCase', putBody(form)),
    close() {
      transport.close();
    },
  };
}

module.exports = { DEFAULT_CONFIG, OPERATIONS, FORM_FIELDS, AGREEMENT, PAYMENT_PROBLEM, PERSONAL_DETAILS, loadConfig, endpointFor, putBody, interpret, createClient, isRegion };
