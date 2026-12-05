'use strict';
// Real sign-in detection for the skill, through the standard AWS credential chain of the AWS SDK for
// JavaScript v3, which ships with the skill (vendor/aws-sdk.js; see vendor/README.md). It finds the same
// profiles, IAM Identity Center sessions, aws login sessions and environment credentials that the AWS CLI,
// SDKs and CDK use, and needs no AWS CLI. For each one it calls STS GetCallerIdentity, which needs no
// permissions, to learn the account.
// Detection runs no program the founder didn't choose: it checks the default profile (AWS_PROFILE's, when it's
// set), whatever kind it is, and other profiles only when no credential_process is in their source chain. Any
// other profile is checked only when the founder picks it from the list (checkProfile()). Reading the profiles'
// names and the account IDs in their settings runs nothing.
// Credentials stay inside this process: nothing here prints, logs, saves or returns them. Results carry
// only account IDs, profile names, and from callerIdentity() the ARN (who the founder is signed in as).
// The AWS CLI is only for signing in: cliStatus() runs aws --version, and openInstaller() opens AWS's
// official installer after the founder agrees, and the installer asks for their password itself. The tests
// replace the aws binary through test_overrides.js. openUrl() opens a web page in the
// founder's default browser after they agree, through the same launcher as the installer.
const { execFile, spawn } = require('node:child_process');
const { testOverride } = require('./test_overrides.js');
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { log, redactKeys } = require('./log.js');
const { withDeadline } = require('./deadline.js');
const { proxyAgents } = require('./proxy_agents.js');

const MIN_LOGIN_VERSION = '2.32.0'; // aws login needs AWS CLI 2.32.0 or later
const CLI_TIMEOUT_MS = 15000;
const MAX_PROFILES = 12; // profiles checked per detection, in a fixed order
const CONCURRENCY = 4; // sign-in checks at a time
const CHECK_TIMEOUT_MS = 10000; // one check: resolving credentials, then GetCallerIdentity
// A check of the profile the founder picked from the list: its own sign-in program may wait for them to sign in or
// approve something.
const PICKED_CHECK_MS = 3 * 60 * 1000;
const DETECT_BUDGET_MS = 25000; // the whole detection; checks not started by then count as timed out
const ENV_PROFILE = '(environment)'; // credentials from environment variables, not a named profile
const DEFAULT_REGION = 'us-east-1';
const DETECTION_VERSION = 4; // detection results saved by an older script are never reused
// The request covers accounts in the AWS commercial Regions only (the "aws" partition): not AWS GovCloud (US)
// ("aws-us-gov"), the AWS China Regions ("aws-cn") or any other partition. A signed-in identity's ARN names its
// partition, so those accounts are never offered.
const COMMERCIAL_PARTITION = 'aws';
// Profile settings that can produce credentials. A profile with none (only a region, say) is skipped.
const CREDENTIAL_KEYS = Object.freeze(['aws_access_key_id', 'credential_process', 'sso_session', 'sso_start_url', 'sso_account_id', 'role_arn', 'credential_source', 'web_identity_token_file', 'login_session']);
// Sections of the shared config file that aren't profiles, as the SDK's loader names them.
const SECTION_PREFIXES = Object.freeze(['sso-session.', 'services.']);
// Environment variables that change which credentials the chain finds. A change to any of them, to the
// shared files or to the sign-in caches makes a saved detection stale.
const CREDENTIAL_ENV = Object.freeze([
  'AWS_PROFILE', 'AWS_DEFAULT_PROFILE', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN', 'AWS_CREDENTIAL_EXPIRATION',
  'AWS_CONFIG_FILE', 'AWS_SHARED_CREDENTIALS_FILE', 'AWS_REGION', 'AWS_DEFAULT_REGION', 'AWS_WEB_IDENTITY_TOKEN_FILE', 'AWS_ROLE_ARN',
  'AWS_ROLE_SESSION_NAME', 'AWS_CONTAINER_CREDENTIALS_FULL_URI', 'AWS_CONTAINER_CREDENTIALS_RELATIVE_URI', 'AWS_CONTAINER_AUTHORIZATION_TOKEN',
  'AWS_LOGIN_CACHE_DIRECTORY', 'AWS_IGNORE_CONFIGURED_ENDPOINT_URLS',
]);
const QUIET = Object.freeze({ trace() {}, debug() {}, info() {}, warn() {}, error() {} }); // the SDK never logs

// What a failed check means. "blocked": the check couldn't reach AWS (a network failure or a timeout, often
// an agent's sandbox), which says nothing about the sign-in. "expired": a session that has expired and
// can't be refreshed. "none": no usable credentials. Anything else is "error".
const NETWORK = /ECONNREFUSED|ECONNRESET|ENOTFOUND|EAI_AGAIN|ENETUNREACH|EHOSTUNREACH|EPIPE|socket hang up|EPERM|EACCES|EROFS|Operation not permitted|Permission denied|Read-only file system/i;
const EXPIRED = /ExpiredToken|RequestExpired|has expired|is expired|Failed to refresh token|Cannot refresh|change in your password|UnauthorizedException|Session token not found or invalid/i;
const SIGNED_OUT = /Failed to load (?:a )?token|could not be found|not found or is invalid|is invalid\. To refresh|Could not resolve credentials|does not contain|was not found|Unable to (?:locate|find)|InvalidClientTokenId|UnrecognizedClient|SignatureDoesNotMatch|AuthFailure|not configured with SSO/i;

function checkTimeoutMs() {
  const override = Number(testOverride('signinTimeoutMs'));
  return override > 0 ? override : CHECK_TIMEOUT_MS;
}

function pickedCheckMs() {
  const override = Number(testOverride('pickedCheckMs'));
  return override > 0 ? override : PICKED_CHECK_MS;
}

let sdk = null;

/**
 * The bundled AWS SDK, loaded on first use so commands that don't need it start fast.
 * @returns {object} the exports listed in vendor/README.md
 */
function loadSdk() {
  if (sdk) return sdk;
  // The bundle is pinned, so the SDK's notice about the Node.js versions of its future releases doesn't apply.
  process.env.AWS_SDK_JS_NODE_VERSION_SUPPORT_WARNING_DISABLED = 'true';
  // On Windows the AWS CLI keeps .aws in the user's profile folder (USERPROFILE, as os.homedir() does), but the
  // SDK looks in HOME first when it's set, which Git Bash, MSYS2 or a custom setting can point elsewhere. Use the
  // AWS CLI's folder, so the SDK finds the sign-in that aws login and aws sso login saved.
  if (process.platform === 'win32') process.env.HOME = homeDir();
  // Node.js 18 has no global crypto, and the SDK refreshes aws login sessions with crypto.randomUUID().
  if (!globalThis.crypto) globalThis.crypto = crypto.webcrypto;
  sdk = require('./vendor/aws-sdk.js');
  return sdk;
}

function httpHandler(timeoutMs) {
  // proxyAgents(): through the proxy named in HTTPS_PROXY or HTTP_PROXY when there is one, as the AWS CLI does.
  return new (loadSdk().NodeHttpHandler)(Object.assign({ connectionTimeout: Math.min(3000, timeoutMs), requestTimeout: timeoutMs, throwOnRequestTimeout: true, logger: QUIET }, proxyAgents()));
}

/**
 * The partition an ARN names ("aws", "aws-us-gov", "aws-cn", ...), or null when it isn't an ARN.
 * @param {string|null} arn
 * @returns {string|null}
 */
function partitionOf(arn) {
  const m = /^arn:([a-z0-9-]+):/.exec(arn || '');
  return m ? m[1] : null;
}

/**
 * Whether a signed-in identity is in the AWS commercial Regions. An identity with no ARN counts as commercial:
 * the service checks every signed request anyway.
 * @param {{partition?: string|null}} id identity()'s result
 * @returns {boolean}
 */
function isCommercial(id) {
  return !id.partition || id.partition === COMMERCIAL_PARTITION;
}

function homeDir() {
  return os.homedir();
}

function configFile() {
  return process.env.AWS_CONFIG_FILE || path.join(homeDir(), '.aws', 'config');
}

function credentialsFile() {
  return process.env.AWS_SHARED_CREDENTIALS_FILE || path.join(homeDir(), '.aws', 'credentials');
}

function cacheDirs() {
  return [path.join(homeDir(), '.aws', 'sso', 'cache'), process.env.AWS_LOGIN_CACHE_DIRECTORY || path.join(homeDir(), '.aws', 'login', 'cache')];
}

/**
 * A digest of everything that decides what the credential chain finds: the shared files' and sign-in
 * caches' sizes and times, and the credential environment variables. It is a one-way hash, so it never
 * reveals a credential; it only tells whether a saved detection is still current.
 * @returns {string}
 */
function fingerprint() {
  const hash = crypto.createHash('sha256');
  const files = [configFile(), credentialsFile()];
  for (const dir of cacheDirs()) {
    try {
      for (const name of fs.readdirSync(dir).sort().slice(0, 200)) files.push(path.join(dir, name));
    } catch {
      // no cache folder: nothing to add
    }
  }
  for (const file of files) {
    let stat = 'missing';
    try {
      const s = fs.statSync(file);
      stat = `${s.size}:${s.mtimeMs}`;
    } catch {
      // missing file: "missing" is its state
    }
    hash.update(`${file}\0${stat}\n`);
  }
  const endpoints = Object.keys(process.env).filter((name) => name.startsWith('AWS_ENDPOINT_URL')).sort();
  for (const name of [...CREDENTIAL_ENV, ...endpoints]) hash.update(`${name}\0${process.env[name] || ''}\n`);
  hash.update(`home\0${homeDir()}`);
  return hash.digest('hex');
}

// The SDK's loader reads an unreadable file as empty, which would look like every profile was removed. The
// check opens each file, because on Windows fs.accessSync ignores the file's permissions (its ACL).
function sharedFilesReadable() {
  for (const file of [configFile(), credentialsFile()]) {
    if (!fs.existsSync(file)) continue;
    try {
      fs.closeSync(fs.openSync(file, 'r'));
    } catch {
      return false;
    }
  }
  return true;
}

// Every profile in the shared config and credentials files, merged, or null when a file can't be read.
async function readProfiles() {
  if (!sharedFilesReadable()) return null;
  try {
    return await loadSdk().parseKnownFiles({ ignoreCache: true });
  } catch {
    return null;
  }
}

function profileNames(profiles) {
  return Object.keys(profiles).filter((name) => !SECTION_PREFIXES.some((prefix) => name.startsWith(prefix)));
}

// The profile the credential chain uses when none is named: AWS_PROFILE's, or default.
function defaultProfile() {
  return process.env.AWS_PROFILE || 'default';
}

// The profiles that can hold credentials, in the files' order. A profile with none (only a region, say) is left out.
function signInNames(profiles) {
  return profileNames(profiles).filter((name) => CREDENTIAL_KEYS.some((key) => typeof profiles[name][key] === 'string'));
}

/**
 * Whether checking a profile can run a program: a credential_process in the profile or anywhere in its source
 * chain (source_profile, as the SDK follows it for role_arn). It errs on the side of yes: a credential_process
 * counts even where the SDK would use other settings first.
 * @returns {boolean}
 */
function runsProgram(profiles, name) {
  const seen = new Set();
  for (let current = name; profiles && profiles[current] && !seen.has(current); current = profiles[current].source_profile) {
    seen.add(current);
    if (typeof profiles[current].credential_process === 'string') return true;
    if (typeof profiles[current].source_profile !== 'string') break;
  }
  return false;
}

/**
 * The account ID a profile's own settings name, with no check: the account in role_arn, sso_account_id, or the
 * account in login_session, which aws login sets to the signed-in identity's ARN. null when none names one.
 * @returns {string|null}
 */
function configAccount(p) {
  if (!p) return null;
  if (typeof p.role_arn === 'string') {
    const m = /^arn:aws[\w-]*:iam::(\d{12}):role\//.exec(p.role_arn.trim());
    return m ? m[1] : null; // the role decides the account, whatever else the profile says
  }
  if (typeof p.sso_account_id === 'string' && /^\d{12}$/.test(p.sso_account_id.trim())) return p.sso_account_id.trim();
  if (typeof p.login_session === 'string') {
    const m = /^arn:aws[\w-]*:(?:iam|sts)::(\d{12}):\S+$/.exec(p.login_session.trim());
    return m ? m[1] : null;
  }
  return null;
}

// The profiles detection checks, in a fixed order, at most 12: the default profile (whatever kind it is), then
// `first` (the profile the founder just signed in with, when there is one), then every other profile that runs no
// program, in the files' order. Returns them and whether any that runs no program was left out.
function checkOrder(profiles, names, first) {
  const lead = [...new Set([defaultProfile(), first])].filter((name) => name && names.includes(name));
  const rest = names.filter((name) => !lead.includes(name) && !runsProgram(profiles, name));
  const all = [...lead, ...rest];
  return { toCheck: all.slice(0, MAX_PROFILES), truncated: all.length > MAX_PROFILES };
}

/**
 * Which credentials the environment provides, in the credential chain's order, or null.
 * @returns {'keys'|'web_identity'|'container'|null}
 */
function environmentSource() {
  const env = process.env;
  if (env.AWS_ACCESS_KEY_ID) return 'keys';
  if (env.AWS_WEB_IDENTITY_TOKEN_FILE && env.AWS_ROLE_ARN) return 'web_identity';
  if (env.AWS_CONTAINER_CREDENTIALS_FULL_URI || env.AWS_CONTAINER_CREDENTIALS_RELATIVE_URI) return 'container';
  return null;
}

/**
 * How to sign in again for a profile: the profile in its role chain that holds an IAM Identity Center or
 * aws login session, if any.
 * @returns {{kind: 'sso'|'login'|'other', profile: string}}
 */
function signInTarget(profiles, name) {
  const seen = new Set();
  let current = name;
  while (profiles && profiles[current] && !seen.has(current)) {
    seen.add(current);
    const p = profiles[current];
    if (typeof p.login_session === 'string') return { kind: 'login', profile: current };
    if (typeof p.sso_session === 'string' || typeof p.sso_start_url === 'string') return { kind: 'sso', profile: current };
    if (typeof p.source_profile !== 'string') break;
    current = p.source_profile;
  }
  return { kind: 'other', profile: name };
}

function shellArg(value) {
  return /^[\w.@-]+$/.test(value) ? value : `"${String(value).replace(/(["\\$`])/g, '\\$1')}"`;
}

/**
 * The command the founder runs to sign in again for a sign-in target (null: no profile in particular).
 * @param {{kind: string, profile: string}|null} target
 * @returns {string}
 */
function signInCommand(target) {
  if (target && target.kind === 'sso') return `aws sso login --profile ${shellArg(target.profile)}`;
  if (target && target.kind === 'login' && target.profile !== 'default') return `aws login --profile ${shellArg(target.profile)}`;
  return 'aws login';
}

function environmentProvider(clientConfig) {
  const s = loadSdk();
  switch (environmentSource()) {
    case 'keys': return s.fromEnv();
    case 'web_identity': return s.fromTokenFile({ clientConfig });
    case 'container': return s.fromHttp({ timeout: 2000, maxRetries: 1 });
    default: return async () => { throw new Error('Unable to locate credentials in the environment'); };
  }
}

function providerFor(profile, clientConfig) {
  return profile === ENV_PROFILE ? environmentProvider(clientConfig) : loadSdk().fromIni({ profile, clientConfig });
}

function regionFor(profiles, profile) {
  const own = profile !== ENV_PROFILE && profiles && profiles[profile] ? profiles[profile].region : undefined;
  return own || process.env.AWS_REGION || process.env.AWS_DEFAULT_REGION || DEFAULT_REGION;
}

/**
 * The region a profile's settings name (or AWS_REGION, AWS_DEFAULT_REGION), else us-east-1: where the skill calls
 * the profile's own AWS services (Amazon Bedrock's control plane, after approval).
 * @param {string} profile a profile name, or ENV_PROFILE
 * @returns {Promise<string>}
 */
async function profileRegion(profile) {
  return regionFor(profile === ENV_PROFILE ? null : await readProfiles(), profile);
}

function describeError(err, depth = 0) {
  if (!err || depth > 3) return '';
  const own = [err.name, err.code, err.message].filter(Boolean).join(' ');
  return `${own} ${describeError(err.cause, depth + 1)}`;
}

/**
 * What an SDK error means for sign-in. Never returns the error itself, which can name files or ARNs.
 * @param {Error} err
 * @returns {{status: 'blocked'|'expired'|'none'|'error', reason?: 'timeout'|'network'}}
 */
function classify(err) {
  const text = describeError(err);
  if (err && (err.name === 'TimeoutError' || err.name === 'AbortError')) return { status: 'blocked', reason: 'timeout' };
  if (/ETIMEDOUT|TimeoutError/.test(text)) return { status: 'blocked', reason: 'timeout' };
  if (NETWORK.test(text)) return { status: 'blocked', reason: 'network' };
  if (EXPIRED.test(text)) return { status: 'expired' };
  if (SIGNED_OUT.test(text)) return { status: 'none' };
  return { status: 'error' };
}

// One sign-in check: resolve the profile's credentials with the SDK's own providers, then GetCallerIdentity. Each
// request has timeoutMs; the whole check, with any sign-in program, has deadlineMs.
async function identity(profile, profiles, timeoutMs, deadlineMs = timeoutMs) {
  const s = loadSdk();
  const handler = httpHandler(timeoutMs);
  const clientConfig = { requestHandler: handler, logger: QUIET };
  const client = new s.STSClient({ region: regionFor(profiles, profile), credentials: providerFor(profile, clientConfig), requestHandler: handler, logger: QUIET, maxAttempts: 2 });
  try {
    const out = await withDeadline((abortSignal) => client.send(new s.GetCallerIdentityCommand({}), { abortSignal }), deadlineMs, 'The sign-in check');
    if (!/^\d{12}$/.test(String(out.Account))) return { status: 'error' };
    const arn = typeof out.Arn === 'string' ? redactKeys(out.Arn) : null;
    return { status: 'ok', accountId: out.Account, arn, partition: partitionOf(arn) };
  } catch (err) {
    return classify(err);
  } finally {
    client.destroy();
  }
}

/**
 * Runs fn on every item, at most `limit` at a time, keeping the items' order in the results.
 * @template T, R
 * @param {T[]} items
 * @param {number} limit
 * @param {(item: T) => Promise<R>} fn
 * @returns {Promise<R[]>}
 */
async function withConcurrency(items, limit, fn) {
  const results = new Array(items.length);
  let next = 0;
  async function worker() {
    while (next < items.length) {
      const i = next++;
      results[i] = await fn(items[i]);
    }
  }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker));
  return results;
}

/**
 * Finds the accounts the founder is signed in to on this machine. Checks at most 12 profiles (checkOrder(): the
 * default profile, then options.first, then those that run no program) and environment credentials, four at a
 * time, each with a 10-second limit. It never runs a program of a profile that isn't the default one, except
 * options.first, the profile the founder picked and just signed in with.
 * @param {{first?: string}} [options]
 * @returns {Promise<object>} accounts [{accountId, profile}], expired [profile], blocked [{profile, reason}],
 *   ssoProfiles, signIn (the first profile to sign in again, or null), targets (each checked profile's
 *   sign-in target, from signInTarget()), others (every other profile that can hold credentials, from
 *   otherProfiles()), defaultProfile, profiles (every profile name, or null when the files couldn't be read),
 *   truncated, fingerprint, checkedAt, version, and cli (null: the AWS CLI is checked only when nobody is
 *   signed in)
 */
async function detect(options = {}) {
  const profiles = await readProfiles();
  const names = profiles ? signInNames(profiles) : [];
  const { toCheck, truncated } = checkOrder(profiles, names, options.first);
  if (environmentSource()) toCheck.push(ENV_PROFILE);
  const deadline = Date.now() + DETECT_BUDGET_MS;
  const checks = await withConcurrency(toCheck, CONCURRENCY, async (profile) => {
    const left = deadline - Date.now();
    const id = left > 0 ? await identity(profile, profiles, Math.min(checkTimeoutMs(), left)) : { status: 'blocked', reason: 'timeout' };
    log('debug', 'signin.check', { profile, status: id.status, reason: id.reason });
    return { profile, id, target: signInTarget(profiles, profile) };
  });
  const needSignIn = [...checks.filter((c) => c.id.status === 'expired'), ...checks.filter((c) => c.id.status === 'none' && c.target.kind !== 'other')];
  return {
    version: DETECTION_VERSION,
    checkedAt: Date.now(),
    fingerprint: fingerprint(),
    profiles: profiles === null ? null : [...profileNames(profiles), ...(environmentSource() ? [ENV_PROFILE] : [])],
    others: otherProfiles(profiles, names, checks),
    defaultProfile: defaultProfile(),
    truncated,
    accounts: checks.filter((c) => c.id.status === 'ok' && isCommercial(c.id)).map((c) => ({ accountId: c.id.accountId, profile: c.profile })),
    // Signed in, but outside the AWS commercial Regions: never offered, and never listed with the other profiles.
    unsupported: checks.filter((c) => c.id.status === 'ok' && !isCommercial(c.id)).map((c) => ({ profile: c.profile, partition: c.id.partition })),
    expired: checks.filter((c) => c.id.status === 'expired').map((c) => c.profile),
    blocked: checks.filter((c) => c.id.status === 'blocked').map((c) => ({ profile: c.profile, reason: c.id.reason })),
    ssoProfiles: [...new Set(checks.filter((c) => c.target.kind === 'sso').map((c) => c.target.profile))],
    signIn: needSignIn.length ? needSignIn[0].target : null,
    targets: Object.fromEntries(checks.map((c) => [c.profile, c.target])),
    cli: null,
  };
}

/**
 * The profiles that can hold credentials and aren't signed in, with what's known about each without running
 * anything more: the account ID in its settings, and its check, if detection checked it.
 * status: signed_out (checked, and its sign-in failed), not_checked (never checked: it runs a program, or it's past
 * the 12 checks; or its check couldn't reach AWS), or failed (checked and failed, with no account in its settings).
 * @returns {Array<{profile: string, accountId: string|null, status: string, checked: string|null, signIn: object}>}
 */
function otherProfiles(profiles, names, checks) {
  const byName = new Map(checks.map((c) => [c.profile, c]));
  return names.filter((name) => !(byName.has(name) && byName.get(name).id.status === 'ok')).map((name) => {
    const c = byName.get(name);
    const checked = c && c.id.status !== 'blocked' ? c.id.status : null;
    const accountId = configAccount(profiles[name]);
    const status = !checked ? 'not_checked' : accountId ? 'signed_out' : 'failed';
    return { profile: name, accountId, status, checked, signIn: signInTarget(profiles, name) };
  });
}

/**
 * Every saved profile's name (any section in the shared files, with or without settings), and whether the default
 * profile, or AWS_PROFILE's, is one of them. A file that can't be read counts as having a default profile, so a new
 * sign-in never changes one by mistake.
 * @returns {Promise<{names: Set<string>, defaultExists: boolean}>}
 */
async function savedProfiles() {
  const profiles = await readProfiles();
  if (!profiles) return { names: new Set(), defaultExists: true };
  const names = new Set(profileNames(profiles));
  return { names, defaultExists: names.has('default') || names.has(defaultProfile()) };
}

/**
 * Whether a saved detection can be reused instead of checking again: it's recent, nothing it depends on
 * changed, it found at least one account, and no check failed to reach AWS. A result with no accounts is
 * never reused, because the founder is about to sign in.
 * @param {object|null} d a detection saved in the state file
 * @param {number} maxAgeMs
 * @returns {boolean}
 */
function reusable(d, maxAgeMs) {
  return !!d && d.version === DETECTION_VERSION && Date.now() - d.checkedAt < maxAgeMs
    && d.accounts.length > 0 && d.blocked.length === 0 && d.fingerprint === fingerprint();
}

// The command callerIdentity() is the SDK form of, as the founder would type it.
function identityCommand(profile) {
  return profile === ENV_PROFILE ? 'aws sts get-caller-identity' : `aws sts get-caller-identity --profile ${shellArg(profile)}`;
}

/**
 * Who the founder is signed in as with this profile, from STS GetCallerIdentity through the bundled SDK. Only for a
 * profile the founder chose; a profile whose credentials come from a program gets the picked profile's 3 minutes.
 * @param {string} profile a profile name, or ENV_PROFILE
 * @param {number} [deadlineMs] the whole check's limit
 * @returns {Promise<{status: string, accountId?: string, arn?: string, reason?: string, command: string, signIn: object}>}
 */
async function callerIdentity(profile, deadlineMs) {
  const profiles = profile === ENV_PROFILE ? null : await readProfiles();
  // The founder chose this profile. If its credentials come from a program, the program may wait for them.
  const deadline = deadlineMs || (runsProgram(profiles, profile) ? pickedCheckMs() : checkTimeoutMs());
  const id = await identity(profile, profiles, checkTimeoutMs(), deadline);
  return Object.assign({ command: identityCommand(profile), signIn: signInTarget(profiles, profile) }, id);
}

/**
 * Checks the one profile the founder picked from the list, now. It may run the profile's own sign-in program
 * (credential_process), which may ask the founder to sign in or approve something, so the whole check has 3 minutes.
 * @param {string} profile
 * @returns {Promise<object>} callerIdentity()'s result
 */
function checkProfile(profile) {
  return callerIdentity(profile, pickedCheckMs());
}

/**
 * Confirms, right before a request is submitted, that the profile still signs in to the confirmed
 * account. The account for a request always comes from this signed identity, never from a parameter.
 * @param {string} profile
 * @param {string} accountId the account the founder confirmed
 * @returns {Promise<object>} callerIdentity()'s result, or {status: 'mismatch'} for another account
 */
async function verify(profile, accountId) {
  const id = await callerIdentity(profile);
  if (id.status === 'ok' && (id.accountId !== accountId || !isCommercial(id))) return { status: 'mismatch', command: id.command, signIn: id.signIn };
  return id;
}

/**
 * Credentials for signing an API call as this profile, through the SDK's own providers. They're resolved
 * when first used and again near their expiry, and never leave the process.
 * @param {string} profile
 * @param {{region: string, timeoutMs: number}} options
 * @returns {{provider: () => Promise<object>, close: () => void}}
 */
function credentialsFor(profile, { region, timeoutMs }) {
  const handler = httpHandler(timeoutMs);
  const base = providerFor(profile, { requestHandler: handler, logger: QUIET });
  const callerClientConfig = { region: async () => region, requestHandler: handler, logger: QUIET };
  let current = null;
  const provider = async () => {
    const fresh = current && (!current.expiration || current.expiration.getTime() - Date.now() > 5 * 60 * 1000);
    if (!fresh) current = await base({ callerClientConfig });
    return current;
  };
  return { provider, close: () => handler.destroy() };
}

// ----- running programs on Windows -----
// For a program named without a folder, Node.js on Windows looks in the current folder before PATH, and the
// current folder is the founder's project, so a file there named like the program would run instead. It also
// finds only .exe and .com files, and runs .cmd and .bat files (pip installs the AWS CLI as aws.cmd) only
// through cmd.exe. So on Windows the skill finds programs itself, in PATH only, as cmd.exe does with PATHEXT,
// and runs Windows' own programs from its System32 folder.

// An environment variable, by its name in any case, as Windows reads them.
function envValue(env, name) {
  const key = Object.keys(env).find((k) => k.toUpperCase() === name);
  return key === undefined ? undefined : env[key];
}

/**
 * A program in Windows' System32 folder, by its full path.
 * @param {string} name such as cmd.exe
 * @returns {string}
 */
function systemProgram(name, env = process.env) {
  return path.win32.join(envValue(env, 'SYSTEMROOT') || 'C:\\Windows', 'System32', name);
}

function isFile(file) {
  try {
    return fs.statSync(file).isFile();
  } catch {
    return false;
  }
}

// The kinds of program Windows starts: directly, or through cmd.exe.
const RUNNABLE = Object.freeze(['.com', '.exe', '.bat', '.cmd']);

/**
 * The file a program name runs on Windows, as cmd.exe finds it, but never in the current folder: a name with
 * a folder in that folder, otherwise in each PATH folder; the name as given when it ends in .exe, .com, .cmd
 * or .bat, otherwise with each of those extensions that PATHEXT lists, in its order.
 * @param {string} name such as aws, or a path
 * @returns {string|null} null when there's no such program
 */
function findWindowsProgram(name, env = process.env) {
  const exts = (envValue(env, 'PATHEXT') || '.COM;.EXE;.BAT;.CMD').split(';').map((e) => e.trim().toLowerCase()).filter((e) => RUNNABLE.includes(e));
  const names = RUNNABLE.includes(path.win32.extname(name).toLowerCase()) ? [name] : exts.map((e) => name + e);
  if (/[\\/]/.test(name)) return names.find(isFile) || null;
  const dirs = (envValue(env, 'PATH') || '').split(';').map((d) => d.trim().replace(/^"(.*)"$/, '$1')).filter(Boolean);
  for (const dir of dirs) {
    const hit = names.map((n) => path.join(dir, n)).find(isFile);
    if (hit) return hit;
  }
  return null;
}

// Arguments cmd.exe passes on as written.
const PLAIN_ARG = /^[\w.:/=@-]+$/;

/**
 * How to run a program, as [file, args, options] for execFile: the program as given, except on Windows, where
 * it's the file findWindowsProgram() found, through cmd.exe for a .cmd or .bat file.
 * @returns {Array|null} null when there's no such program, or it can't be run safely
 */
function programFor(name, args, platform = process.platform, env = process.env) {
  if (platform !== 'win32') return [name, args, {}];
  const file = findWindowsProgram(name, env);
  if (!file) return null;
  if (!/\.(cmd|bat)$/i.test(file)) return [file, args, {}];
  // cmd.exe /s /c "<line>" runs the line as written: the file is quoted, and anything cmd.exe would expand is refused.
  if (/["%!]/.test(file) || !args.every((a) => PLAIN_ARG.test(a))) return null;
  return [systemProgram('cmd.exe', env), ['/d', '/s', '/c', `""${file}" ${args.join(' ')}"`], { windowsVerbatimArguments: true }];
}

// ----- the AWS CLI, only for signing in -----

function runAws(bin, args) {
  const env = Object.assign({}, process.env, { AWS_PAGER: '', AWS_CLI_AUTO_PROMPT: 'off' });
  const program = programFor(bin, args);
  if (!program) return Promise.resolve({ ok: false, missing: true, stdout: '', stderr: '' });
  const [file, fileArgs, options] = program;
  return new Promise((resolve) => {
    const child = execFile(file, fileArgs, Object.assign({ timeout: CLI_TIMEOUT_MS, env, windowsHide: true }, options), (err, stdout, stderr) => {
      resolve({ ok: !err, missing: !!(err && err.code === 'ENOENT'), stdout: String(stdout || ''), stderr: String(stderr || '') });
    });
    if (child.stdin) child.stdin.end();
  });
}

// Where AWS's Windows installer puts the AWS CLI. A coding agent started before a fresh install
// keeps its old PATH, so look there too rather than offering the install again.
function windowsDefaultAws() {
  return path.join(process.env.ProgramFiles || 'C:\\Program Files', 'Amazon', 'AWSCLIV2', 'aws.exe');
}

async function aws(args) {
  const fakeAws = testOverride('awsCli');
  if (fakeAws) return runAws(fakeAws, args);
  const r = await runAws('aws', args);
  if (r.missing && process.platform === 'win32' && fs.existsSync(windowsDefaultAws())) return runAws(windowsDefaultAws(), args);
  return r;
}

function parseVersion(text) {
  const m = /aws-cli\/(\d+)\.(\d+)\.(\d+)/.exec(text);
  return m ? m.slice(1).map(Number) : null;
}

function atLeast(version, minimum) {
  const min = minimum.split('.').map(Number);
  for (let i = 0; i < 3; i++) {
    if (version[i] !== min[i]) return version[i] > min[i];
  }
  return true;
}

/**
 * Whether the AWS CLI is installed, and recent enough for aws login. Only signing in needs it.
 * @returns {Promise<{installed: boolean, version: string|null, major: number|null, supportsLogin: boolean}>}
 */
async function cliStatus() {
  const r = await aws(['--version']);
  if (r.missing) return { installed: false, version: null, major: null, supportsLogin: false };
  const version = parseVersion(r.stdout + r.stderr); // AWS CLI v1 prints its version to stderr
  return { installed: true, version: version ? version.join('.') : null, major: version ? version[0] : null, supportsLogin: !!version && atLeast(version, MIN_LOGIN_VERSION) };
}

/**
 * What kind of AWS identity an ARN names, so the agent can give the right fix for how IAM is managed:
 * an IAM Identity Center permission set, an IAM role, an IAM user or the root user.
 * @param {string|null} arn
 * @returns {object}
 */
function describeIdentity(arn) {
  const m = /^arn:aws[\w-]*:(?:sts|iam)::(\d{12}):(.+)$/.exec(arn || '');
  if (!m) return { kind: 'unknown' };
  const [, accountId, resource] = m;
  if (resource === 'root') return { kind: 'root', accountId };
  const user = /^user\/(?:.*\/)?([^/]+)$/.exec(resource);
  if (user) return { kind: 'iam_user', accountId, user: user[1] };
  const role = /^assumed-role\/([^/]+)\/(.+)$/.exec(resource);
  if (role) {
    const sso = /^AWSReservedSSO_(.+)_[0-9a-f]{16}$/.exec(role[1]);
    return sso ? { kind: 'identity_center', accountId, permissionSet: sso[1], role: role[1] } : { kind: 'role', accountId, role: role[1] };
  }
  return { kind: 'unknown', accountId };
}

// The AWS CLI team's PGP public key, which signs the AWS CLI's Linux installers, and its fingerprint, both from
// the install guide's "Verifying the integrity of your downloaded zip file" steps (vendor/README.md).
const AWS_CLI_KEY_FILE = path.join(__dirname, 'vendor', 'aws-cli-public-key.asc');
const AWS_CLI_KEY_FINGERPRINT = 'FB5DB77FD5C118B80511ADA8A6310ACC4672475C'; // gitleaks:allow (a public PGP key fingerprint)
// What the command prints when it stops. Each goes inside double quotes in the shell, so neither may contain
// ", $, `, \ or !.
const NO_GPG = "Nothing was installed: checking AWS's signature on the AWS CLI installer needs gpg (GnuPG). Install it with your package manager (the gnupg or gnupg2 package), then run this command again.";
const BAD_SIGNATURE = "Nothing was installed: the downloaded AWS CLI installer didn't pass the check of AWS's signature.";

// Quotes a path for a POSIX shell.
function shellQuote(text) {
  return `'${String(text).replace(/'/g, "'\\''")}'`;
}

/**
 * The official commands from the AWS CLI install guide
 * (https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html). On Linux the command follows
 * the guide's steps to verify the download: it fetches the installer's .sig too, imports AWS's key (shipped in
 * vendor/) into a new GnuPG home inside its temporary folder, so the founder's own keyring is never touched, and
 * installs only when gpg reports a good signature from that key's fingerprint. It stops, installing nothing, if
 * gpg isn't installed, a download fails or the signature doesn't verify. It's several lines, run together in one
 * subshell with set -e; every line but the last ends with ";", so it still runs if the lines are joined into one.
 * AWS's macOS and Windows installers are signed too, and the operating system's installer checks them.
 * @returns {string|null} null means "point the founder to the guide"
 */
function installCommand(kind, platform = process.platform, arch = process.arch) {
  if (platform === 'darwin') return '(cd "$(mktemp -d)" && curl "https://awscli.amazonaws.com/AWSCLIV2.pkg" -o "AWSCLIV2.pkg" && sudo installer -pkg AWSCLIV2.pkg -target /)';
  if (platform === 'win32') return 'msiexec.exe /i https://awscli.amazonaws.com/AWSCLIV2.msi';
  if (platform === 'linux') {
    const url = `https://awscli.amazonaws.com/awscli-exe-linux-${arch === 'arm64' ? 'aarch64' : 'x86_64'}.zip`;
    const install = kind === 'update'
      ? ['unzip -o awscliv2.zip', 'sudo ./aws/install --bin-dir /usr/local/bin --install-dir /usr/local/aws-cli --update']
      : ['unzip awscliv2.zip', 'sudo ./aws/install'];
    return `${[
      '(set -e',
      `command -v gpg >/dev/null 2>&1 || { echo "${NO_GPG}" >&2; exit 1; }`,
      'cd "$(mktemp -d)"',
      `curl -f "${url}" -o "awscliv2.zip"`,
      `curl -f "${url}.sig" -o "awscliv2.sig"`,
      'mkdir -m 700 gnupg',
      // Importing a key starts a gpg-agent for that GnuPG home (GnuPG 2.1 and later): stop it however this ends.
      "trap 'gpgconf --homedir gnupg --kill gpg-agent >/dev/null 2>&1 || true' EXIT",
      `gpg --homedir gnupg --batch --quiet --import ${shellQuote(AWS_CLI_KEY_FILE)}`,
      `gpg --homedir gnupg --batch --quiet --status-file gpg-status --verify awscliv2.sig awscliv2.zip 2>/dev/null && grep -q '^\\[GNUPG:\\] VALIDSIG .* ${AWS_CLI_KEY_FINGERPRINT}$' gpg-status || { echo "${BAD_SIGNATURE}" >&2; exit 1; }`,
      ...install,
    ].join(';\n  ')})`;
  }
  return null;
}

// Opens AWS's official installer for the founder, after they've agreed. On macOS it downloads the
// signed package to a new temporary folder and opens it in Installer; on Windows it starts the MSI
// installer. Either way the installer window asks for the founder's password, so the agent never
// handles it. Linux installs need sudo in a terminal, so there the founder runs installCommand().
// The tests replace the launcher with a Node.js script that records the launch (test_overrides.js). With a fake
// AWS CLI and no fake launcher, nothing is launched, so a test can never open a real installer.
const PKG_URL = 'https://awscli.amazonaws.com/AWSCLIV2.pkg';
const MSI_URL = 'https://awscli.amazonaws.com/AWSCLIV2.msi';
const DOWNLOAD_TIMEOUT_MS = 5 * 60 * 1000;

function launch(file, args, options) {
  const fake = testOverride('installerLauncher');
  if (!fake) return [file, args, options];
  // The fake runs with this Node.js (Windows can't run a script file directly) and gets the program and its
  // arguments exactly, so it can record them; it's never cmd.exe, so nothing is passed verbatim, and no window opens.
  const fakeOptions = Object.assign({}, options, { windowsHide: true });
  delete fakeOptions.windowsVerbatimArguments;
  return [process.execPath, [fake, file, ...args], fakeOptions];
}

function runToEnd(file, args, timeout, options) {
  return new Promise((resolve) => {
    const child = execFile(...launch(file, args, Object.assign({ timeout }, options)), (err) => resolve(!err));
    if (child.stdin) child.stdin.end();
  });
}

// Starts a program without waiting for it, for installers that stay open until the founder finishes.
function startDetached(file, args) {
  return new Promise((resolve) => {
    const child = spawn(...launch(file, args, { detached: true, stdio: 'ignore' }));
    child.once('error', () => resolve(false));
    child.once('spawn', () => { child.unref(); resolve(true); });
  });
}

/**
 * Opens AWS's official AWS CLI installer, after the founder said yes.
 * @returns {Promise<{opened: boolean, reason?: string, file?: string}>}
 */
async function openInstaller(platform = process.platform) {
  if (testOverride('awsCli') && !testOverride('installerLauncher')) return { opened: false, reason: 'test' };
  if (platform === 'darwin') {
    const pkg = path.join(fs.mkdtempSync(path.join(os.tmpdir(), 'aws-cli-installer-')), 'AWSCLIV2.pkg');
    if (!(await runToEnd('curl', ['-fsSL', '--proto', '=https', '-o', pkg, PKG_URL], DOWNLOAD_TIMEOUT_MS))) return { opened: false, reason: 'download' };
    return (await runToEnd('open', [pkg], CLI_TIMEOUT_MS)) ? { opened: true, file: pkg } : { opened: false, reason: 'open', file: pkg };
  }
  if (platform === 'win32') {
    return (await startDetached(systemProgram('msiexec.exe'), ['/i', MSI_URL])) ? { opened: true } : { opened: false, reason: 'open' };
  }
  return { opened: false, reason: 'unsupported' };
}

// The system's opener for a web page: open on macOS, start "" on Windows (a command of System32's cmd.exe, quoted
// for cmd.exe the way Node.js quotes a shell command) and xdg-open on Linux and other systems.
function urlOpener(url, platform) {
  if (platform === 'darwin') return ['open', [url]];
  if (platform === 'win32') return [systemProgram('cmd.exe'), ['/d', '/s', '/c', `"start "" "${url}""`], { windowsVerbatimArguments: true }];
  return ['xdg-open', [url]];
}

// An https:// address with none of the characters cmd.exe or a shell would treat specially.
const SAFE_URL = /^https:\/\/[\w\-.~:/?#[\]@!$'()*+,;=]+$/;

/**
 * Opens an https:// page in the founder's default browser, after they said yes. Like openInstaller, it never
 * launches anything during tests without a fake launcher.
 * @returns {Promise<{opened: boolean, reason?: string}>}
 */
async function openUrl(url, platform = process.platform) {
  if (!SAFE_URL.test(url)) return { opened: false, reason: 'invalid' };
  if (testOverride('awsCli') && !testOverride('installerLauncher')) return { opened: false, reason: 'test' };
  const [file, args, options] = urlOpener(url, platform);
  return (await runToEnd(file, args, CLI_TIMEOUT_MS, options)) ? { opened: true } : { opened: false, reason: 'open' };
}

module.exports = {
  loadSdk, detect, reusable, fingerprint, callerIdentity, checkProfile, verify, credentialsFor, classify, signInCommand, cliStatus,
  describeIdentity, installCommand, openInstaller, openUrl, systemProgram, findWindowsProgram, programFor, savedProfiles, runsProgram, configAccount,
  shellArg, profileRegion, partitionOf, isCommercial, COMMERCIAL_PARTITION, MIN_LOGIN_VERSION, ENV_PROFILE, MAX_PROFILES, PICKED_CHECK_MS, AWS_CLI_KEY_FILE, AWS_CLI_KEY_FINGERPRINT,
};
