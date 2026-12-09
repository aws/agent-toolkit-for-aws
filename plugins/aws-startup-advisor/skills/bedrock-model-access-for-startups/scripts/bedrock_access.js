#!/usr/bin/env node
'use strict';
// bedrock-model-access-for-startups skill.
// Sign-in is real: aws_signin.js finds the founder's signed-in accounts through the standard AWS
// credential chain, with the AWS SDK bundled in vendor/, and returns only account IDs and profile names.
// The AWS CLI is needed only to sign in. Every call to the Startup Advisor API goes through
// startup_advisor_api.js. Usage-data events are built only with consent and are not sent yet (telemetry.js).
// After a "not approved" or "not available" outcome, open-support opens the AWS Support link in the founder's
// default browser, if they want it.
// After approval, the script checks Amazon Bedrock (bedrock_api.js, with the founder's own sign-in) and, before the first-call offer, offers the Claude use case
// step (use-case), when the account still needs Anthropic's one-time use case details. When Bedrock reports that the
// account's payment method can't pay for Claude's AWS Marketplace subscription, the payment message takes the
// first-call offer's place (open-payment, payment-method --check). When a first model call fails, the agent runs
// marketplace (the sign-in can't subscribe in AWS Marketplace), payment-method (the payment method) or call-denied
// (the sign-in isn't allowed to call Bedrock models, or a policy blocks or doesn't allow the call). When Bedrock refuses the sign-in
// the use case step's own operations, the step says which permissions it needs and offers help adding them. The
// founder's answers reach the script only on stdin or through a file the agent writes, never on the command line,
// and are kept in the private state file only until they're submitted or skipped.
// Each call prints one JSON object on stdout (diagnostics go to stderr):
//   state    what happened (SKILL.md's step tables key on it)
//   chat     the exact text to show the founder, from the approved product copy; null means show nothing
//   next     what the agent should do next (never words for the founder)
//   options  reply options, when there are any: offer them with the agent's choice tool, or as a numbered list
//   intro    on signin: the line the agent starts its first reply with
// When the founder's prompt came from the IDE extension, it names the extension's account and this skill; the
// agent passes the account as signin --named <accountId>.
// "Use a different account" lists the other saved profiles (signin --other); the founder picks one
// (signin --profile <name>) or signs in to an account that isn't listed (signin --new).
// Exit codes: 0 for any result, 2 for a command or option the script can't run (state "error"), and 1
// for an unexpected failure (also state "error").
const crypto = require('node:crypto');
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const FLOW = require('./lib/flow-core.js');
const CHAT = require('./lib/chat.js');
const SIGNIN = require('./aws_signin.js');
const API = require('./startup_advisor_api.js');
const BEDROCK = require('./bedrock_api.js');
const TELEMETRY = require('./telemetry.js');
const { testOverride } = require('./test_overrides.js');
const HANDOFF_NOTE = require('./handoff_note.js');
const { privateDir, writePrivate } = require('./private_files.js');
const WINDOWS_ACL = require('./windows_acl.js');
const { log } = require('./log.js');

const MINUTE = 60 * 1000;
// The skill's state lives in its own folder in the home folder: never in ~/.aws (the AWS CLI's) or in
// ~/.aws-startup-advisor (the plugin's, which holds the consent record and which the skill never creates). When an
// agent's sandbox blocks writes there (Codex and some other agents), it goes to the system's temporary folder
// instead. Reads take the newer of the two, so commands run inside and outside the sandbox see the same request.
// The folder and its files are private to the founder (private_files.js).
const HOME_DIR = testOverride('accessHome') || path.join(os.homedir(), '.aws-startup-advisor-bedrock-access');
const TMP_DIR = path.join(os.tmpdir(), 'aws-startup-advisor-bedrock-access');
const STATE_NAME = 'skill-state.json';
// The opt-in check-back after a request is received: one status read every 3 minutes, for at most 30 minutes.
const CHECK_BACK_MS = Object.freeze({ everyMs: 3 * MINUTE, limitMs: 30 * MINUTE });
const DETECTION_TTL_MS = 5 * MINUTE; // a sign-in detection that found accounts is reused this long
const CONFIRM_TTL_MS = 30 * MINUTE; // a confirmation covers one sitting, not later sessions
// A signed request is refused when the machine's clock is more than five minutes off, so a request the service
// accepted for this form can't be dated more than five minutes before the founder first submitted it.
const CLOCK_SKEW_MS = 5 * MINUTE;
// How many times in a row (in one sitting) the sign-in check may fail to reach AWS before the founder is told.
const BLOCKED_LIMIT = 2;
// The confirmation has to be in front of the founder before a request can be submitted. The script can't see the
// chat, but it can see time: a submit that comes sooner than this after the confirmation was produced can't be the
// founder's answer to it (an agent told "just submit it" runs the two commands back to back), so it's refused, and
// the confirmation is returned again.
const CONFIRM_READ_MS = 8000;
// "Not set up yet" is said only while an approval is fresh, and only a few times: after that, or with no approval,
// Bedrock's refusal has another cause, and the founder gets the console route.
const NOT_YET_WINDOW_MS = 60 * MINUTE;
const NOT_YET_TRIES = 3;
const ASK = "Ask with options (your agent's choice tool, or a numbered list)";
// The two confirmations: the founder has to be able to read the text while they choose.
const IN_VIEW = "The founder must be able to read all of chat while they choose: if your choice tool hides the chat while its question is on screen (Cursor's does), use a numbered list in the same message instead.";
const PICKED_CHECK_NEXT = "Checking a profile that isn't checked yet can run that profile's own sign-in program, which may wait for the founder to sign in or approve something: run that command with a timeout of up to 4 minutes.";
const STATUS_NEXT = 'Show chat. When the founder asks for an update, run status.';
const SIGN_IN_NEXT = 'The founder runs the sign-in command (command) in a terminal (in Claude Code they can type ! followed by the command), then run signin again.';
const BLOCKED_NEXT = "The sign-in check couldn't reach AWS (a network failure or a timeout), which usually means your agent runs commands in a sandbox without network access. It says nothing about the sign-in. If it does, ask the founder to approve running this command outside the sandbox (in Codex, request escalated permissions), then run it again; otherwise run it again in a minute. Say nothing about the request.";
const UNREACHABLE_NEXT = "The sign-in check couldn't reach AWS again, so it isn't your sandbox: it's the founder's network (a VPN, a company network or a proxy), or AWS can't be reached from here. Show chat, and stop: don't run it again on your own. When the founder says it's fixed, run the same command again. Say nothing about the request.";
const UNSUPPORTED_NEXT = "Show chat, and stop: nothing can be requested for that account. If the founder wants to use another AWS account, run signin --other, which lists the other saved profiles, or gives the sign-in step for an account that isn't listed.";
// The command ran as another Windows account (runsAsSandboxAccount): nothing was done.
const SANDBOXED_NEXT = "This command did nothing: your sandbox ran it as a separate Windows account, which can't use the founder's AWS sign-in or this skill's saved state. Don't show chat yet, and say nothing about the request. Run the same command again outside the sandbox (in Codex, request escalated permissions for it), and run every command of this skill outside the sandbox from now on. Only if you can't run it outside the sandbox, or the founder doesn't approve that, show chat exactly as written, as your whole reply, and stop: add nothing to it, and don't describe what happened in your own words. Never work around this another way: don't change where the skill saves its state, and don't run aws commands yourself.";
// The status check got no answer at all, for the first time in this sitting: the founder is told nothing yet.
const COULDNT_CHECK_QUIET_NEXT = "Startup Advisor didn't answer (a network failure or a timeout), which usually means your agent runs commands in a sandbox without network access. Nothing is known about the request: say nothing about it. If your agent runs commands in a sandbox, ask the founder to approve running this command outside it; otherwise run it again in a minute.";
// It failed again, or the service answered with something the skill can't use: the founder gets the approved line.
const COULDNT_CHECK_SAID_NEXT = "Startup Advisor gave no answer the skill can use, so nothing is known about the request. Show chat, exactly as written, and add nothing to it: don't guess the request's status or a reason. Then stop: don't run this command again on your own. Run it again when the founder next asks.";
// For the agent, never the founder: which profiles weren't checked, and where the founder finds them.
const TRUNCATED_NEXT = ' Only the first 12 profiles were checked. The others are in the list that "Use a different AWS account" (signin --other) shows; say nothing about that unless the founder asks for an account that isn\'t listed.';
const FORM_SCREENS = Object.freeze(['choose_level', 'confirm', 'submit_error']);
// Where the request started, for usage data and the request record: the extension's For you card, its Prompts item
// or its Explore Bedrock alert, from the extension's hand-off note (handoff_note.js) when the founder confirms that
// note's account, or else chat. --entry sets it too; it's for tests, and SKILL.md doesn't use it.
const ENTRY_POINTS = Object.freeze({ 'for-you': 'FOR_YOU', prompts: 'PROMPTS', alert: 'ALERT', chat: 'CHAT' });
const ACCOUNT_ID = /^\d{12}$/;
// The Claude use case step. A typed answer comes on stdin (a quoted heredoc, with a delimiter that's new for each
// question) or in ANSWER_FILE in the state folder, written by the agent's own file tool and deleted once read.
const ANSWER_FILE = 'use-case-answer.txt';
const ANSWER_LIMIT_BYTES = 64 * 1024; // more than any answer may have (8,192 characters at most)
const STDIN_WAIT_MS = 10000;
const AFTER_PARTS = Object.freeze(['useCase', 'payment']);
const UC_STEPS = Object.freeze(['all', ...CHAT.USE_CASE_ORDER, 'confirm', 'change', 'personal']);
// The pages the skill opens in the founder's browser, after they say yes: only these.
const PAGES = Object.freeze({ support: CHAT.SUPPORT_URL, payment: CHAT.PAYMENT_URL });

// A command the script can't run as given: state "error", exit code 2.
class UsageError extends Error {}

function fresh(saved) {
  const st = Object.assign({
    detected: null, selected: null, confirmedAt: null, form: null,
    named: null, entry: 'chat', pending: null, listed: null,
    after: null, useCase: null, blocked: null, denied: null, offer: null,
    unchecked: null, mine: null,
  }, saved);
  // The help offer last produced, and when ({ question, at, out }): see offer() below.
  const o = st.offer;
  if (o && (typeof o !== 'object' || typeof o.question !== 'string' || !(o.at > 0) || !o.out || typeof o.out !== 'object' || typeof o.out.state !== 'string' || typeof o.out.chat !== 'string')) st.offer = null;
  // The explicit deny Amazon Bedrock last answered one of the use case step's calls with, for the help that follows:
  // { accountId, action, region, policy, resource }, with limit: true when a policy doesn't allow the call and
  // nothing denies it. Replaced by the step's next attempt.
  const d = st.denied;
  if (d && (typeof d !== 'object' || !ACCOUNT_ID.test(d.accountId) || typeof d.action !== 'string' || typeof d.policy !== 'string' || (d.limit !== undefined && d.limit !== true))) st.denied = null;
  if (st.blocked && (typeof st.blocked !== 'object' || !(st.blocked.count > 0) || !(st.blocked.at > 0))) st.blocked = null;
  // Status checks in a row that got no answer ({ count, at }): see couldntCheck() below.
  if (st.unchecked && (typeof st.unchecked !== 'object' || !(st.unchecked.count > 0) || !(st.unchecked.at > 0))) st.unchecked = null;
  // After approval: the steps still to come for an account ({ accountId, origin: approval | own, parts }).
  const a = st.after;
  if (a && (typeof a !== 'object' || !ACCOUNT_ID.test(a.accountId) || !Array.isArray(a.parts) || a.parts.some((p) => !AFTER_PARTS.includes(p)))) st.after = null;
  // The use case answers in progress: kept for one sitting only, then removed.
  const u = st.useCase;
  if (u && (typeof u !== 'object' || !ACCOUNT_ID.test(u.accountId) || !UC_STEPS.includes(u.field) || !u.answers || typeof u.answers !== 'object'
    || !(Date.now() - u.at < CONFIRM_TTL_MS))) st.useCase = null;
  if (st.pending && (typeof st.pending !== 'object' || !['sso', 'login', 'new'].includes(st.pending.kind))) st.pending = null;
  if (st.listed && (typeof st.listed !== 'object' || !Array.isArray(st.listed.profiles))) st.listed = null;
  if (!ENTRY_POINTS[st.entry]) st.entry = 'chat';
  if (st.named && (typeof st.named !== 'object' || !ACCOUNT_ID.test(st.named.accountId))) st.named = null;
  if (st.form && (!FORM_SCREENS.includes(st.form.screen) || (st.form.screen !== 'choose_level' && !API.LEVELS[st.form.level]))) st.form = null;
  return st;
}

// ----- the saved state -----

let stateDir = null; // the folder this process saves to, chosen on the first save

// On Windows a file can't be replaced, read or removed for a moment while another process has it open: another
// command reading the state (the check-back runs alongside the founder's own commands), or antivirus scanning a
// new file. So those steps are tried again for up to 2 seconds there.
const BUSY = Object.freeze(['EPERM', 'EACCES', 'EBUSY']);
const BUSY_RETRY_MS = 2000;

function retryWhileBusy(fn) {
  const until = Date.now() + BUSY_RETRY_MS;
  for (let wait = 10; ; wait = Math.min(wait * 2, 200)) {
    try {
      return fn();
    } catch (err) {
      if (process.platform !== 'win32' || !BUSY.includes(err.code) || Date.now() + wait > until) throw err;
      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)), 0, 0, wait); // a synchronous pause
    }
  }
}

// Whether the skill can keep its state in a folder: it can make the folder private and write in it.
function usable(dir) {
  try {
    privateDir(dir); // fails for a folder that isn't the founder's
    const probe = path.join(dir, `.write-check-${process.pid}`);
    writePrivate(probe, '');
    try {
      retryWhileBusy(() => fs.unlinkSync(probe));
    } catch {
      // the folder is writable; only removing the check file failed
    }
    return true;
  } catch {
    return false; // not writable here (for example, a sandbox)
  }
}

function writableDir() {
  if (stateDir) return stateDir;
  stateDir = [...new Set([HOME_DIR, TMP_DIR])].find(usable) || null;
  if (!stateDir) throw new Error(`The skill can't save its state in ${HOME_DIR} or ${TMP_DIR}.`);
  return stateDir;
}

// On Windows an agent's sandbox can run commands as a separate account (Codex's does: CodexSandboxOffline). That
// account can't use the skill's folder in the founder's home folder, and can't see the founder's AWS sign-ins at
// all. A state kept in the temporary folder for it would be a second state, private to that account: an account the
// founder confirmed there is unknown to the commands that run outside the sandbox (every one that needs the
// network), so a request never got past the account question (as in Codex on Windows). So a command
// that runs as another account and can't use the home folder does nothing, saves nothing, and says to run it outside
// the sandbox. On macOS and Linux a sandbox runs commands as the founder, and the two folders are one state.
function runsAsSandboxAccount() {
  return WINDOWS_ACL.otherAccount() && !usable(HOME_DIR);
}

function sandboxed() {
  return { state: 'sandboxed', chat: CHAT.sandboxedChat(), next: SANDBOXED_NEXT };
}

// Whether a saved state file is the founder's own: a plain file, in a plain folder, both theirs, and neither one
// that anyone else can change. The temporary folder is shared on Linux, so a file another user left at the same
// path must never be read: everything the script says and does comes from this state. On Windows the profile folder
// is private already, so the home folder's state needs no check. The temporary folder isn't: Codex's Windows sandbox
// lets its own accounts write there, and a file one of them left was read as the founder's. So a
// state file there counts only when nobody else can change it and nobody else owns it.
function trustedState(file) {
  if (process.platform === 'win32') {
    if (path.dirname(file) !== TMP_DIR || TMP_DIR === HOME_DIR) return true;
    return fs.existsSync(file) && WINDOWS_ACL.foundersOwn(file);
  }
  try {
    const f = fs.lstatSync(file);
    const d = fs.lstatSync(path.dirname(file));
    const mine = (s) => !process.getuid || s.uid === process.getuid();
    return f.isFile() && d.isDirectory() && mine(f) && mine(d) && (f.mode & 0o022) === 0 && (d.mode & 0o022) === 0;
  } catch {
    return false;
  }
}

// The newest saved state file, in the home folder or the temporary folder, that is the founder's own.
function newestStateFile() {
  let best = null;
  for (const dir of [...new Set([HOME_DIR, TMP_DIR])]) {
    const file = path.join(dir, STATE_NAME);
    if (!trustedState(file)) continue;
    try {
      const mtime = retryWhileBusy(() => fs.statSync(file).mtimeMs);
      if (!best || mtime > best.mtime) best = { file, mtime };
    } catch {
      // no state file here
    }
  }
  return best ? best.file : null;
}

function load() {
  const file = newestStateFile();
  if (!file) return fresh();
  let saved;
  try {
    saved = JSON.parse(retryWhileBusy(() => fs.readFileSync(file, 'utf8')));
  } catch {
    throw new Error(`The skill's state file is unreadable. Delete ${file}, then run the command again.`);
  }
  const st = fresh(saved);
  // Use case answers left from an earlier sitting are removed from the file now, not at the next change.
  if (saved && saved.useCase && !st.useCase) {
    try {
      save(st);
    } catch {
      // not writable here: they're removed at the next save
    }
  }
  return st;
}

function save(st) {
  const file = path.join(writableDir(), STATE_NAME);
  const tmp = `${file}.${process.pid}.tmp`;
  writePrivate(tmp, JSON.stringify(st, null, 2));
  try {
    retryWhileBusy(() => fs.renameSync(tmp, file)); // atomic, so a concurrent command never reads half a file
  } catch (err) {
    try {
      fs.unlinkSync(tmp);
    } catch {
      // nothing more to clean up
    }
    throw err;
  }
}

// Records a usage-data event (telemetry.js decides whether anything is sent). Never fails a command.
function track(type, fields) {
  TELEMETRY.record(type, fields);
}

function error(message) {
  return { state: 'error', chat: null, error: message, next: 'Fix the command and run it again.' };
}

function knownAccounts(st) {
  return st.detected ? st.detected.accounts : [];
}

function selectedAccount(st) {
  if (!st.selected) return null;
  return knownAccounts(st).find((a) => a.profile === st.selected.profile && a.accountId === st.selected.accountId) || null;
}

// Forgets the chosen account and anything started for it.
function clearSelection(st) {
  Object.assign(st, { selected: null, confirmedAt: null, form: null, pending: null, useCase: null });
}

// ----- sign-in -----

function notSignedIn(expired, extra) {
  const e = extra || {};
  const command = e.command || 'aws login';
  return { state: expired ? 'expired' : 'not_signed_in', chat: CHAT.signInChat(expired, e.ssoProfile, { loginProfile: e.loginProfile }), command, claudeCodeTip: CHAT.claudeCodeTip(command), next: SIGN_IN_NEXT };
}

// The sign-in step for a profile that needs signing in again: IAM Identity Center gets row 1c's step, and a named
// aws login profile gets row 1's step with aws login --profile <name> in the sentence, matching `command`.
function stepFor(target) {
  return {
    ssoProfile: target && target.kind === 'sso' ? target.profile : undefined,
    loginProfile: target && target.kind === 'login' ? target.profile : undefined,
    command: SIGNIN.signInCommand(target),
  };
}

// The sign-in check couldn't reach AWS (a network failure or a timeout). The first time, the founder is told
// nothing: an agent's sandbox is the usual cause, and running the command outside it fixes that. The next time in
// a row, in the same sitting, it's the network, so the founder is told and the agent stops trying on its own.
// The count is saved; a check that reaches AWS clears it (reached()).
function blocked(reason) {
  let count = 1;
  try {
    const st = load();
    count = (st.blocked && Date.now() - st.blocked.at < CONFIRM_TTL_MS ? st.blocked.count : 0) + 1;
    st.blocked = { count, at: Date.now() };
    save(st);
  } catch {
    // the state can't be saved here: this counts as the first time
  }
  if (count < BLOCKED_LIMIT) return { state: 'signin_blocked', chat: null, reason: reason || 'network', next: BLOCKED_NEXT };
  return { state: 'signin_unreachable', chat: CHAT.unreachableChat(), reason: reason || 'network', next: UNREACHABLE_NEXT };
}

// A sign-in check reached AWS: the next one that can't starts counting again.
function reached(st) {
  st.blocked = null;
}

// The founder is signed in only to an account outside the AWS commercial Regions (AWS GovCloud (US), the AWS China
// Regions), or picked a profile that is: the request doesn't cover it.
function unsupportedAccount(unsupported) {
  return { state: 'unsupported_account', chat: CHAT.unsupportedAccountChat(), profiles: unsupported.map((u) => u.profile), next: UNSUPPORTED_NEXT };
}

// The account the founder's prompt named, when the founder hasn't just asked to use a different one.
// Declining holds for one sitting, so the question isn't asked again right after the founder signs in elsewhere.
function namedToAsk(st) {
  const n = st.named;
  if (!n) return null;
  return n.declinedAt && Date.now() - n.declinedAt < CONFIRM_TTL_MS ? null : n.accountId;
}

// The account question, and, for the agent only, which signed-in profiles were left out because their account is
// outside the AWS commercial Regions.
function accountsResult(accounts, named, leftOut) {
  const out = accountsQuestion(accounts, named);
  if (leftOut && leftOut.length) {
    out.leftOut = leftOut.map((u) => u.profile);
    out.next += ` Left out, because the request doesn't cover accounts outside the AWS commercial Regions: ${out.leftOut.map((name) => SIGNIN.shellArg(name)).join(', ')}. Say nothing about that unless the founder asks about one of them; then say exactly: "${CHAT.unsupportedAccountChat()}"`;
  }
  return out;
}

function accountsQuestion(accounts, named) {
  // The prompt named an account (from the extension): when exactly one signed-in profile is for it, confirm
  // that account first. Otherwise (not signed in to it, or several profiles for it), the usual row 1a.
  const matches = named ? accounts.filter((a) => a.accountId === named) : [];
  if (matches.length === 1) {
    return {
      state: 'confirm_named_account', chat: CHAT.namedChat(named), accounts, account: matches[0],
      options: [CHAT.OPTIONS.namedYes, CHAT.OPTIONS.namedOther],
      next: `${ASK}. On "${CHAT.OPTIONS.namedYes}", run select --profile "${matches[0].profile}". On "${CHAT.OPTIONS.namedOther}", run signin --choose, which lists every signed-in account.`,
    };
  }
  if (accounts.length === 1) {
    return {
      state: 'confirm_account', chat: CHAT.confirmOneChat(accounts[0]), accounts,
      options: [CHAT.OPTIONS.useAccount, CHAT.OPTIONS.otherAccount],
      next: `${ASK}. On "${CHAT.OPTIONS.useAccount}", run select --profile "${accounts[0].profile}". On "${CHAT.OPTIONS.otherAccount}", run signin --other.`,
    };
  }
  return {
    state: 'choose_account', chat: CHAT.accountsChat(accounts), accounts,
    options: [...accounts.map(CHAT.accountLabel), CHAT.OPTIONS.otherAccount],
    next: `${ASK}, one option per account, then "${CHAT.OPTIONS.otherAccount}"; if there are more than your choice tool allows, use a numbered list. Run select --profile <the profile they chose>, or signin --other on "${CHAT.OPTIONS.otherAccount}". Never choose for them.`,
  };
}

function cliNeeded(variant) {
  return {
    state: 'cli_needed', variant, chat: CHAT.cliChat(variant),
    options: [variant === 'missing' ? CHAT.OPTIONS.install : CHAT.OPTIONS.update, CHAT.OPTIONS.no],
    next: `${ASK}. On yes, run cli --accept with a command timeout of up to 10 minutes, because it downloads AWS's installer first. On no, run cli --decline.`,
  };
}

function declined(ssoProfile) {
  if (ssoProfile) {
    const command = SIGNIN.signInCommand({ kind: 'sso', profile: ssoProfile });
    return { state: 'sso_offer', chat: CHAT.ssoChat(ssoProfile), command, claudeCodeTip: CHAT.claudeCodeTip(command), next: SIGN_IN_NEXT };
  }
  return { state: 'cannot_continue', chat: CHAT.cantContinueChat(), next: 'Stop. Say nothing more about the request until the founder is signed in.' };
}

// The detection to act on: a recent one when nothing it depends on changed, or a new one. The AWS CLI
// is checked only when nobody is signed in, because then the founder needs it to sign in. first: the profile the
// founder just signed in with, checked right after the default profile, so detection finds it.
async function detection(st, first) {
  const d = !first && SIGNIN.reusable(st.detected, DETECTION_TTL_MS) ? st.detected : await SIGNIN.detect({ first });
  if (d.accounts.length === 0 && d.blocked.length === 0 && !d.cli) return Object.assign({}, d, { cli: await SIGNIN.cliStatus() });
  return d;
}

// A profile that's gone, or now signs in to a different account, is never used silently. An expired or
// failed sign-in keeps the selection and the request.
function forgetChangedSelection(st, d) {
  if (!st.selected || d.profiles === null) return;
  const sel = st.selected;
  const gone = !d.profiles.includes(sel.profile);
  const moved = d.accounts.some((a) => a.profile === sel.profile && a.accountId !== sel.accountId);
  if (gone || moved) clearSelection(st);
}

// ----- the other saved profiles (row 1g), and the one the founder picks (rows 1h and 1i) -----

// The sign-in the founder started from the list: a signed-out profile's step, or a new sign-in for an account that
// isn't listed ({kind: sso | login | new, profile, target, shown}). It holds for one sitting.
function activePending(st) {
  const p = st.pending;
  return p && Date.now() - p.at < CONFIRM_TTL_MS ? p : null;
}

// A listed profile, as the founder picks it: step is the sign-in step it needs (sso or login, for a signed-out IAM
// Identity Center or aws login profile), or null when picking it checks it now; target is the profile that step
// signs in with (a role's source profile, say).
function realEntry(o) {
  const step = ['expired', 'none'].includes(o.checked) && ['sso', 'login'].includes(o.signIn.kind) ? o.signIn.kind : null;
  return { profile: o.profile, accountId: o.accountId, status: o.status, step, target: o.signIn.profile };
}

// Row 1g. signedIn: the founder is signed in to an account here and asked for a different one. The list is saved,
// so the founder's pick can be checked against it.
function profilesResult(st, entries, signedIn) {
  const { profiles, labels, numbered } = CHAT.profileChoices(entries);
  st.listed = { at: Date.now(), profiles };
  const choices = labels.map((label, i) => {
    const profile = profiles[i] ? profiles[i].profile : null;
    return { number: i + 1, label, profile, run: profile ? `signin --profile ${SIGNIN.shellArg(profile)}` : 'signin --new' };
  });
  const commands = `choices maps each one to its command: run the one for the founder's choice (signin --profile <the profile>, or signin --new for "${CHAT.OPTIONS.newSignIn}"). Never choose for them.`;
  const out = {
    state: 'choose_profile', chat: CHAT.profilesChat(entries, signedIn), choices,
    next: numbered
      ? `chat is a numbered list. Show it as it is, and don't offer the choices as options. The founder replies with a number or a profile's name; ${commands} ${PICKED_CHECK_NEXT}`
      : `${ASK}, one option per choice, in order; ${commands} ${PICKED_CHECK_NEXT}`,
  };
  if (!numbered) out.options = labels;
  return out;
}

// Row 1h: the profile the founder picked signs in to this account. It's asked about like any other account.
function checkedResult(account) {
  return {
    state: 'confirm_checked_profile', chat: CHAT.checkedProfileChat(account), account,
    options: [CHAT.OPTIONS.profileYes, CHAT.OPTIONS.profileOther],
    next: `${ASK}. On "${CHAT.OPTIONS.profileYes}", run select --profile ${SIGNIN.shellArg(account.profile)}. On "${CHAT.OPTIONS.profileOther}", run signin --other, which lists the other profiles again.`,
  };
}

// Row 1i: the check of the picked profile found no account.
function checkFailed(profile, reason) {
  const out = {
    state: 'profile_check_failed', chat: CHAT.profileCheckFailedChat(profile), profile,
    next: `Show chat. When the founder says they're done, run signin --check ${SIGNIN.shellArg(profile)}, with a timeout of up to 4 minutes. If they choose another profile, run signin --other, which lists the profiles again.`,
  };
  if (reason) out.reason = reason;
  return out;
}

// The AWS CLI checks (row 1b) come before any sign-in command.
async function cliGate(st) {
  const c = await SIGNIN.cliStatus();
  st.pending.cli = c;
  if (!c.installed) return cliNeeded('missing');
  if (!c.supportsLogin) return cliNeeded('old');
  return null;
}

// The sign-in step for the pending sign-in: row 1c for IAM Identity Center, row 1's expired variant for an aws login
// profile, and row 1 for an account that isn't listed, as a new profile when there's a default one.
function pendingStep(st) {
  const p = st.pending;
  p.shown = true;
  st.detected = null; // the founder is about to sign in: detect again next time
  save(st);
  const step = (state, chat, command) => ({ state, chat, command, claudeCodeTip: CHAT.claudeCodeTip(command), next: SIGN_IN_NEXT });
  if (p.kind === 'sso') return step('sso_offer', CHAT.ssoChat(p.target), SIGNIN.signInCommand({ kind: 'sso', profile: p.target }));
  if (p.kind === 'login') return step('expired', CHAT.signInChat(true, null, { loginProfile: p.target }), CHAT.loginCommand(p.target));
  return step('not_signed_in', CHAT.signInChat(false, null, { newProfile: p.profile }), CHAT.loginCommand(p.profile));
}

async function beginSignIn(st, pending) {
  st.pending = Object.assign({ at: Date.now(), shown: false }, pending);
  const gate = await cliGate(st);
  if (gate) {
    save(st);
    return gate;
  }
  return pendingStep(st);
}

// "Sign in to an account that isn't listed": aws login, saved as a new profile when this machine already has a
// default one, so the founder's other sign-ins don't change.
async function newSignIn(st) {
  const saved = await SIGNIN.savedProfiles();
  const profile = CHAT.newProfileName(saved.names, saved.defaultExists);
  return beginSignIn(st, { kind: 'new', profile, target: profile });
}

// Checks the picked profile now. In the real sign-in this can run its own sign-in program.
async function checkPicked(st, entry) {
  const id = await SIGNIN.checkProfile(entry.profile);
  log('debug', 'signin.picked', { status: id.status, reason: id.reason });
  if (id.status === 'ok' && !SIGNIN.isCommercial(id)) return unsupportedAccount([{ profile: entry.profile }]);
  if (id.status === 'ok') {
    const st2 = load(); // reload: the check can take minutes
    reached(st2);
    // A current detection (it runs no program), with this account added, so the next steps see it as signed in.
    if (!SIGNIN.reusable(st2.detected, DETECTION_TTL_MS)) st2.detected = await detection(st2);
    const account = { accountId: id.accountId, profile: entry.profile };
    const d = st2.detected;
    st2.detected = Object.assign({}, d, { accounts: [...d.accounts.filter((a) => a.profile !== entry.profile), account], others: d.others.filter((o) => o.profile !== entry.profile) });
    save(st2);
    return checkedResult(account);
  }
  if (id.status === 'blocked' && id.reason === 'network') return blocked(id.reason);
  // It turned out to need its IAM Identity Center or aws login sign-in.
  if (['expired', 'none'].includes(id.status) && ['sso', 'login'].includes(id.signIn.kind)) {
    return beginSignIn(st, { kind: id.signIn.kind, profile: entry.profile, target: id.signIn.profile });
  }
  return checkFailed(entry.profile, id.status === 'blocked' ? id.reason : undefined);
}

function listedEntry(st, profile) {
  if (!profile) return { bad: error('Use signin --profile <name> or signin --check <name>, with a profile from the list.') };
  const entry = st.listed && st.listed.profiles.find((p) => p.profile === profile);
  return entry ? { entry } : { bad: error(`"${profile}" isn't in the list of profiles. Run signin --other to list them.`) };
}

// The founder picked a profile from the list (signin --profile), or wants it checked again (signin --check).
async function pickProfile(st, profile, recheck) {
  const { entry, bad } = listedEntry(st, profile);
  if (bad) return bad;
  clearSelection(st);
  if (!recheck && entry.step) return beginSignIn(st, { kind: entry.step, profile: entry.profile, target: entry.target });
  save(st);
  if (!recheck && entry.status === 'failed') return checkFailed(entry.profile); // the founder can fix it, then say they're done
  return checkPicked(st, entry);
}

// "Use a different account": the other saved profiles, or, with none, the sign-in step for an account that isn't
// listed.
async function otherAccount(st) {
  clearSelection(st);
  if (st.named) st.named.declinedAt = Date.now();
  save(st);
  const d = await detection(st);
  const st2 = load();
  st2.detected = d;
  if (d.blocked.length > 0 && d.accounts.length === 0) {
    save(st2);
    return blocked(d.blocked[0].reason);
  }
  reached(st2);
  if (d.others.length) {
    const out = profilesResult(st2, d.others.map(realEntry), d.accounts.length > 0);
    save(st2);
    return out;
  }
  return newSignIn(st2);
}

async function realSignin(st) {
  const p = activePending(st);
  if (p && !p.shown) { // the AWS CLI step came first; now the sign-in step
    const gate = await cliGate(st);
    if (gate) {
      save(st);
      return gate;
    }
    return pendingStep(st);
  }
  const d = await detection(st, p ? p.profile || undefined : undefined);
  const st2 = load(); // reload to avoid losing updates made by another process during detection
  st2.detected = d;
  st2.pending = null;
  forgetChangedSelection(st2, d);
  if (d.accounts.length > 0 || d.blocked.length === 0) reached(st2);
  save(st2);
  // The founder signed in with the profile they picked: confirm it (row 1h).
  const picked = p && p.kind !== 'new' ? d.accounts.find((a) => a.profile === p.profile) : null;
  if (picked) return checkedResult(picked);
  // ...unless its account is one the request doesn't cover.
  if (p && d.unsupported.some((u) => u.profile === p.profile)) return unsupportedAccount(d.unsupported.filter((u) => u.profile === p.profile));
  if (d.accounts.length > 0) {
    const out = accountsResult(d.accounts, namedToAsk(st2), d.unsupported);
    if (d.truncated) out.next += TRUNCATED_NEXT;
    return out;
  }
  // A check that couldn't reach AWS says nothing about the sign-in: say so, rather than asking to sign in.
  if (d.blocked.length > 0) return blocked(d.blocked[0].reason);
  // Signed in, but only to accounts outside the AWS commercial Regions: say so, rather than asking to sign in.
  if (d.unsupported.length > 0) return unsupportedAccount(d.unsupported);
  // Nobody is signed in, and profiles other than the default one are saved: let the founder choose (row 1g).
  if (d.others.some((o) => o.profile !== d.defaultProfile)) {
    const out = profilesResult(st2, d.others.map(realEntry), false);
    save(st2);
    return out;
  }
  if (!d.cli.installed) return cliNeeded('missing');
  if (!d.cli.supportsLogin) return cliNeeded('old');
  return notSignedIn(d.expired.length > 0, stepFor(d.signIn));
}

const SIGNIN_RESULTS = Object.freeze({
  confirm_account: 'SIGNED_IN', choose_account: 'SIGNED_IN', confirm_named_account: 'SIGNED_IN', confirm_checked_profile: 'SIGNED_IN',
  not_signed_in: 'NOT_SIGNED_IN', sso_offer: 'NOT_SIGNED_IN', choose_profile: 'NOT_SIGNED_IN',
  expired: 'EXPIRED', cli_needed: 'AWS_CLI_NEEDED', cannot_continue: 'AWS_CLI_NEEDED', signin_blocked: 'COULDNT_CHECK', signin_unreachable: 'COULDNT_CHECK',
});

// Records what the founder's prompt named: the extension's account and entry point (signin --named and
// --entry), or nothing when the founder asked in chat. --choose keeps them, and lists every account.
function namedFrom(st, options) {
  if (options.choose) {
    if (st.named) st.named.declinedAt = Date.now();
    return null;
  }
  if (options.entry !== undefined && !options.named) return error('Use --entry only with --named <the account ID in the founder\'s prompt>.');
  if (options.named !== undefined && !ACCOUNT_ID.test(options.named)) return error('Use --named <the 12-digit account ID in the founder\'s prompt>.');
  if (options.entry !== undefined && (!ENTRY_POINTS[options.entry] || options.entry === 'chat')) return error('Use --entry for-you, --entry prompts or --entry alert.');
  const same = st.named && st.named.accountId === options.named;
  st.named = options.named ? { accountId: options.named, declinedAt: same ? st.named.declinedAt || null : null } : null;
  st.entry = options.named ? options.entry || 'chat' : 'chat';
  return null;
}

// Every signin result carries the intro; the agent starts its first reply with it. --other, --profile, --check and
// --new answer the founder's choices, so they never start a conversation and have no intro.
async function signin(st, options) {
  const modes = ['other', 'choose', 'profile', 'check', 'new'].filter((m) => options[m] !== undefined && options[m] !== false);
  if (modes.length > 1) return error(`Use only one of signin --${modes.join(', --')}.`);
  if (options.other) return otherAccount(st);
  if (options.profile !== undefined) return pickProfile(st, options.profile, false);
  if (options.check !== undefined) return pickProfile(st, options.check, true);
  if (options.new) {
    clearSelection(st);
    return newSignIn(st);
  }
  const bad = namedFrom(st, options);
  if (bad) return bad;
  save(st);
  const out = await realSignin(st);
  const result = SIGNIN_RESULTS[out.state];
  if (result) track('SIGN_IN_CHECKED', result === 'SIGNED_IN' ? { result, accountCount: TELEMETRY.accountBucket(out.accounts ? out.accounts.length : 1) } : { result });
  return Object.assign({ state: out.state, intro: CHAT.introChat() }, out);
}

// Opens AWS's installer for the founder, who already agreed (row 1b), on macOS and Windows; otherwise gives the
// command to run. c: the AWS CLI's status.
async function openCliInstaller(c) {
  const opened = await SIGNIN.openInstaller();
  if (opened.opened) {
    return {
      state: 'installer_opened', chat: CHAT.installerChat(),
      next: "When the founder says it's done, run signin again. If signin still says the AWS CLI is missing, the agent may need to be restarted from a new terminal window to see it.",
    };
  }
  const kind = c.installed ? 'update' : 'install';
  const command = SIGNIN.installCommand(kind);
  const downloaded = opened.file ? ` The installer was downloaded to ${opened.file}; the founder can also double-click it.` : '';
  const sandbox = opened.reason === 'download' ? " If your agent runs commands in a sandbox without network access, the download may have been blocked: you can ask to run cli --accept outside the sandbox instead." : '';
  const where = process.platform === 'win32'
    ? 'It needs administrator rights, so have the founder run it in PowerShell or Command Prompt.'
    : 'It needs administrator rights (sudo and their password), so have the founder run it in their own terminal window.';
  const verified = process.platform === 'linux'
    ? " It checks AWS's signature on the download with gpg before it installs anything, and stops if gpg isn't installed or the check fails. If it stopped, nothing was installed: the founder can install gpg (GnuPG) with their package manager and run it again. Never suggest installing without the check."
    : '';
  return {
    state: 'cli_install', chat: command ? CHAT.installerChat(command) : null, command, reason: opened.reason,
    next: command
      ? `The founder runs the command in chat. ${where}${verified} When it finishes, run signin again.${downloaded}${sandbox}`
      : 'Point the founder to https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html. Then run signin again.',
  };
}

async function cli(st, accept) {
  // A sign-in the founder started from the profile list, waiting for the AWS CLI.
  const p = activePending(st);
  if (p && !p.shown) {
    const c = p.cli || await SIGNIN.cliStatus();
    if (c.installed && c.supportsLogin) return error('No AWS CLI step is pending. Run signin.');
    if (accept) return openCliInstaller(c);
    if (p.kind === 'sso' && c.installed && c.major >= 2) return pendingStep(st); // aws sso login works without the update
    st.pending = null;
    save(st);
    return declined(null);
  }
  let d = st.detected && st.detected.cli ? st.detected : await detection(st); // what signin just found
  if (d.accounts.length === 0 && !d.cli) d = Object.assign({}, d, { cli: await SIGNIN.cliStatus() }); // after a check that couldn't reach AWS
  if (d.accounts.length > 0 || (d.cli.installed && d.cli.supportsLogin)) return error('No AWS CLI step is pending. Run signin.');
  if (!accept) return declined(d.cli.installed && d.cli.major >= 2 && d.ssoProfiles.length > 0 ? d.ssoProfiles[0] : null);
  return openCliInstaller(d.cli);
}

// The founder picks a profile; the account is the one GetCallerIdentity found for it, never an argument.
function select(st, profile) {
  if (!profile) return error('Use select --profile <name>.');
  const account = knownAccounts(st).find((a) => a.profile === profile);
  if (!account) return error(`No signed-in account has the profile "${profile}". Run signin to see the accounts.`);
  const sel = st.selected;
  if (!sel || sel.profile !== profile || sel.accountId !== account.accountId) {
    st.form = null;
    st.useCase = null; // answers belong to the account they were given for
  }
  st.selected = { profile, accountId: account.accountId };
  st.confirmedAt = Date.now();
  st.pending = null;
  // The extension's hand-off note says where this request started, if it's fresh and for this account.
  if (st.entry === 'chat') {
    const note = HANDOFF_NOTE.take(account.accountId);
    if (note.entry) st.entry = note.entry;
  }
  // A request was waiting for the founder's yes when the sign-in had to be renewed (it expired at submit): the same
  // confirmation comes back, so they aren't asked for the level again.
  const waiting = st.form && st.form.screen === 'confirm' && st.form.shownAt && Date.now() - st.form.shownAt < CONFIRM_TTL_MS;
  if (waiting) st.form.shownAt = Date.now();
  save(st);
  if (waiting) return confirmation(st, `The founder is signed in again, and their request was waiting for their yes. ${ASK}. Run submit only after "${CHAT.OPTIONS.submit}"; otherwise run cancel. ${IN_VIEW}`);
  const next = 'Run start when the founder wants to request access, or status when they asked about a request.';
  // The prompt named the extension's account, and the founder picked another: warn before continuing.
  if (st.named && st.named.accountId !== account.accountId) {
    return { state: 'different_account', chat: CHAT.driftChat(), account, next: `Show chat: it's a warning, not a question, so don't wait for a reply. Then: ${next}` };
  }
  return { state: 'signed_in', chat: null, account, next };
}

function requireSignIn(st) {
  if (selectedAccount(st)) return null;
  return { state: 'sign_in_first', chat: null, next: 'Run signin first. Say nothing about the request until the founder is signed in.' };
}

function isConfirmed(st) {
  return st.confirmedAt != null && Date.now() - st.confirmedAt < CONFIRM_TTL_MS;
}

function requireConfirmedSignIn(st) {
  if (selectedAccount(st) && isConfirmed(st)) return null;
  return { state: 'sign_in_first', chat: null, next: 'Run signin and have the founder confirm the account, then run start.' };
}

// Right before submitting: the chosen profile must still sign in, to the account the founder confirmed.
// The request's account is this signed identity's; nothing the agent passes can change it.
async function verifySignIn(st) {
  const sel = st.selected;
  const id = await SIGNIN.verify(sel.profile, sel.accountId);
  if (id.status === 'ok') return { ok: true, accountId: id.accountId };
  st.detected = null; // what signin found no longer holds: detect again next time
  if (id.status === 'mismatch') {
    clearSelection(st);
    save(st);
    return { ok: false, out: { state: 'sign_in_first', chat: null, next: 'The chosen profile now signs in to a different AWS account, so nothing was submitted. Run signin so the founder confirms the account again, then start.' } };
  }
  save(st);
  if (id.status === 'blocked') return { ok: false, out: blocked(id.reason) };
  const out = notSignedIn(id.status === 'expired', stepFor(id.signIn));
  out.next = `Nothing was submitted. ${SIGN_IN_NEXT}`;
  return { ok: false, out };
}

// ----- the request, through the Startup Advisor API -----

function apiFor(st) {
  const config = API.loadConfig();
  const classify = SIGNIN.classify;
  const credentials = SIGNIN.credentialsFor(st.selected.profile, { region: config.region, timeoutMs: config.timeoutMs });
  return API.createClient({ config, credentials, sdk: SIGNIN.loadSdk(), classify });
}

async function callApi(st, fn) {
  const api = apiFor(st);
  try {
    return await fn(api);
  } finally {
    api.close();
  }
}

// What a row's {placeholders} are filled from: the signed account, and the chosen level or the request.
function view(accountId, extra) {
  return Object.assign({ accountId, level: null, request: null }, extra);
}

function rowResult(state, row, snapshot, extra) {
  return Object.assign({ state, chat: CHAT.rowChat(row, snapshot).chat }, extra);
}

const APPROVED_ROWS = Object.freeze(['10', '11']);

function requestResult(snapshot) {
  const r = snapshot.request;
  const out = { chat: CHAT.statusChat(r.row, snapshot).chat, open: r.open };
  if (r.open) return Object.assign({ state: 'in_review' }, out, { next: STATUS_NEXT });
  if (APPROVED_ROWS.includes(r.row)) throw new Error('Rows 10 and 11 go through approvedResult');
  if (r.row === '13' || r.row === '15') {
    return Object.assign({
      state: 'resolved', options: [CHAT.OPTIONS.startNew, CHAT.OPTIONS.no],
      next: `${ASK}. On "${CHAT.OPTIONS.startNew}", run signin and have the founder confirm the account, then run start. On "${CHAT.OPTIONS.no}", stop.`,
    }, out);
  }
  if (r.row === '3') return Object.assign({ state: 'resolved', next: 'Stop. Say nothing more: the text already says to try again later.' }, out);
  if (CHAT.SUPPORT_ROWS.includes(r.row)) { // chat ends with the offer to open AWS Support; its link is in chat
    return Object.assign({
      state: 'resolved', options: [CHAT.OPTIONS.openSupport, CHAT.OPTIONS.noSupport],
      next: `${ASK}. On "${CHAT.OPTIONS.openSupport}", run open-support. On "${CHAT.OPTIONS.noSupport}", stop. Give no reasons; the text already says where to go with questions.`,
    }, out);
  }
  return Object.assign({ state: 'resolved', next: 'Stop. Give no reasons; the text already says where to go with questions.' }, out);
}

// After rows 12 and 14, on "Yes, open it": opens the AWS Support link in the founder's default browser. There's
// nothing to show: the link is already in chat.
async function openSupport() {
  const url = PAGES.support;
  const opened = await SIGNIN.openUrl(url);
  if (opened.opened) return { state: 'support_opened', chat: CHAT.supportOpenedChat(), url, next: 'Show chat, and say nothing more.' };
  return {
    state: 'support_not_opened', chat: null, url, reason: opened.reason,
    next: `The browser didn't open. In your own words, give the founder the link to copy (there's no approved text for it): ${url}`,
  };
}

// ----- after approval: Amazon Bedrock's checks, the Claude use case, the payment method, the AWS Marketplace permission -----

// Runs fn with the Bedrock clients for the chosen account, as [main, own]: main calls the config's region
// (us-east-1), and own, when there is one, the chosen profile's own region (bedrock_api.js says why both). Each is
// signed with the chosen profile's credentials.
async function withBedrock(st, fn) {
  const config = BEDROCK.loadConfig();
  const classify = SIGNIN.classify;
  const clients = [];
  try {
    const profile = st.selected.profile;
    const own = await SIGNIN.profileRegion(profile);
    const regions = config.profileRegion && BEDROCK.isRegion(own) && own !== config.region ? [config.region, own] : [config.region];
    for (const region of regions) {
      // The profile's credentials are found in its own region, as before, wherever the call goes.
      const credentials = SIGNIN.credentialsFor(profile, { region: BEDROCK.isRegion(own) ? own : config.region, timeoutMs: config.timeoutMs });
      clients.push(BEDROCK.createClient({ config, region, credentials, sdk: SIGNIN.loadSdk(), classify }));
    }
    return await fn(clients);
  } finally {
    for (const api of clients) api.close();
  }
}

const hasUseCase = (c) => (c.useCase.ok && c.useCase.found) || (c.availability.ok && c.availability.agreement === 'AVAILABLE');

// One answer from the two regions' checks, in the shape of one region's.
// - The profile's own region says the details are missing there and the model isn't available there: the step is
//   needed (an opt-in Region keeps its own details, whatever the main region has).
// - The main region has the details and the profile's own region says they're missing: the answer says so in
//   missingHere. What the real service did in an opt-in Region, for an account with the details everywhere else: "You have not filled out the request form", the Claude model's agreement AVAILABLE, and a call to the
//   model through the Region's inference profile answered. So an available model there works, the usual rule holds
//   (the step isn't offered after approval), and missingHere only lets the founder do the step when they ask for it
//   (use-case start), in case a call of another kind does fail for missing details.
// - The main region couldn't be asked (its calls are denied, say) and the profile's own region has the details: the
//   step isn't needed.
// - The main region couldn't be asked at all and the profile's own region answered something: that region decides.
// - Otherwise the main region decides. One check that can't run still offers the step; when neither check ran in
//   either region, nothing is known, and the step isn't offered (lib/chat.js, afterApprovalSteps).
// A check that fails in the profile's own region alone changes nothing: that region may have no Amazon Bedrock.
// A payment problem reported by either counts.
function combineChecks(main, own) {
  if (!own) return main;
  const answered = (c) => c.useCase.ok || c.availability.ok;
  const missingHere = own.useCase.ok && !own.useCase.found && main.useCase.ok && main.useCase.found;
  let chosen = main;
  if (missingHere || (own.useCase.ok && !own.useCase.found && !hasUseCase(own))) chosen = own;
  else if (!main.useCase.ok && hasUseCase(own)) chosen = own;
  else if (!answered(main) && answered(own)) chosen = own; // so "nothing is known" means neither region answered
  const payment = [chosen, main, own].find((c) => c.availability.ok && c.availability.payment);
  return { useCase: chosen.useCase, availability: payment && payment !== chosen ? payment.availability : chosen.availability, missingHere };
}

// Which steps apply when the founder asks for the use case step on its own: lib/chat.js's rule, and the step itself
// when the main region has the details and the profile's own region says they're missing there, even if the model
// reads as available. It's never offered for that reason alone (see combineChecks).
function stepsFor(checks) {
  const steps = CHAT.afterApprovalSteps(checks.useCase, checks.availability);
  return checks.missingHere ? Object.assign({}, steps, { useCase: true }) : steps;
}

// The two read-only checks: whether the use case details were submitted (by this account or its organization), and
// the Claude model's availability. A check that can't run counts as failed; when neither could run, the step isn't
// offered, because a submission would fail the same way.
async function bedrockChecks(st) {
  const one = async (api) => ({ useCase: await api.getUseCase(), availability: await api.getAvailability() });
  try {
    return await withBedrock(st, async ([main, own]) => combineChecks(await one(main), own ? await one(own) : null));
  } catch (err) {
    log('debug', 'bedrock.checks_failed', { error: err instanceof UsageError ? 'usage' : 'other' });
    return { useCase: { ok: false, error: 'other' }, availability: { ok: false, error: 'other' } };
  }
}

// The Claude model's availability now, from the regions' answers: a payment problem first, then "ready", then
// whichever region could be asked.
async function availabilityNow(st) {
  return withBedrock(st, async (clients) => {
    const all = [];
    for (const api of clients) all.push(await api.getAvailability());
    return all.find((a) => a.ok && a.payment) || all.find((a) => CHAT.claudeReady(a)) || all.find((a) => a.ok) || all[0];
  });
}

// Refusals that are about the form or the account, so another region would answer the same.
const SAME_ANYWHERE = Object.freeze(['personal_details', 'not_authorized', 'expired', 'not_signed_in']);

// Submits the founder's answers: in the main region, then in the chosen profile's own region when that's another
// one and it doesn't have the details yet (an opt-in Region, or one of an organization that denies the main
// region). It's submitted when either accepts.
async function putUseCase(st, form) {
  return withBedrock(st, async ([main, own]) => {
    const first = await main.putUseCase(form);
    if (!own || SAME_ANYWHERE.includes(first.error)) return first;
    const there = await own.getUseCase();
    if (there.ok && there.found) return first;
    const second = await own.putUseCase(form);
    if (first.ok || (!second.ok && !SAME_ANYWHERE.includes(second.error))) return first;
    return second;
  });
}

function afterFor(st, accountId) {
  return st.after && st.after.accountId === accountId ? st.after : null;
}

// What comes next after approval: the first step still to come, or, when the founder is looking at the outcome (not
// a use case step they asked for on its own), the first-call offer.
function nextPart(st) {
  const a = st.after;
  if (a && a.parts.length) return a.parts[0];
  if (a && a.firstCall) return null; // the founder already answered the first-call offer
  return !a || a.origin === 'approval' ? 'firstCall' : null;
}

function dropPart(st, part) {
  if (st.after) st.after.parts = st.after.parts.filter((p) => p !== part);
}

const PART_NEXT = Object.freeze({
  useCase: `${ASK}. On "${CHAT.OPTIONS.useCaseYes}", run use-case start. On "${CHAT.OPTIONS.useCaseSkip}", run use-case skip.`,
  payment: `${ASK}. On "${CHAT.OPTIONS.openPayment}", run open-payment. On "${CHAT.OPTIONS.noPayment}", say exactly: "${CHAT.paymentWaitingChat()}" When the founder says they've added a payment method, run payment-method --check.`,
  firstCall: `${ASK}. Run answer first-call yes (or no) to record the answer, so the offer isn't made again. On "${CHAT.OPTIONS.yes}", then hand off to the llm-to-bedrock skill to make a first Bedrock call from this project. On "${CHAT.OPTIONS.no}", stop.`,
});
const OFFERS = Object.freeze({ useCase: 'claude_use_case', payment: 'payment_method', firstCall: 'first_call' });

// text, then the next step's question, as one message. offer names that question.
function withNextPart(st, base, text) {
  const part = nextPart(st);
  const { chat, options } = CHAT.thenPart(text, part);
  const out = Object.assign({}, base, { chat, offer: part ? OFFERS[part] : null });
  if (options) out.options = options;
  out.next = part ? PART_NEXT[part] : 'Say nothing more.';
  return out;
}

// Rows 10 and 11: the row, then the first step after approval that applies. Bedrock is checked once per account;
// later views go on from where the founder is.
async function approvedResult(st, snapshot) {
  const r = snapshot.request;
  const accountId = snapshot.accountId;
  let after = afterFor(st, accountId);
  if (!after) {
    const checks = await bedrockChecks(st);
    const steps = CHAT.afterApprovalSteps(checks.useCase, checks.availability);
    after = { accountId, origin: 'approval', parts: AFTER_PARTS.filter((p) => steps[p]), approvedAt: Date.now() };
  }
  after.origin = 'approval';
  st.after = after;
  save(st);
  const text = CHAT.rowChat(r.row, snapshot).text;
  return withNextPart(st, { state: 'resolved', open: false }, text);
}

// Any outcome as chat shows it, with the steps after approval for rows 10 and 11.
async function outcomeResult(st, snapshot) {
  return snapshot.request && APPROVED_ROWS.includes(snapshot.request.row) ? approvedResult(st, snapshot) : requestResult(snapshot);
}

function activeUseCase(st) {
  const uc = st.useCase;
  const sel = st.selected;
  return uc && sel && uc.accountId === sel.accountId && Date.now() - uc.at < CONFIRM_TTL_MS ? uc : null;
}

function answerFile() {
  return path.join(writableDir(), ANSWER_FILE);
}

function removeAnswerFile() {
  const file = answerFile();
  try {
    fs.unlinkSync(file);
  } catch {
    try {
      if (fs.lstatSync(file).isSymbolicLink()) fs.rmdirSync(file); // a link to a folder on Windows: removes the link only
    } catch {
      // none to remove
    }
  }
}

function typedNext(field, delimiter, file) {
  return [
    "Show chat as the question, and wait for the founder's reply. Pass the reply exactly as they wrote it: their own words, never changed, completed or made up by you. Never put it on the command line itself, in quotes, or in an echo or printf command.",
    `In bash or zsh (macOS, Linux, Git Bash on Windows), send it on stdin with this quoted heredoc, which the shell never expands, using this delimiter exactly: use-case answer ${field} <<'${delimiter}' then a new line, the reply, a new line, and ${delimiter} on its own line.`,
    `In PowerShell or Command Prompt, or if you can't use a heredoc, write the reply to ${file} with your own file-writing tool (not a shell command), then run use-case answer ${field} --from-file. The script deletes the file once it reads it, so create it as a new file for each answer; never edit an earlier one.`,
  ].join(' ');
}

// One question of the use case step. A typed answer gets a delimiter that's new for each question, so no reply can
// end the heredoc early.
function questionResult(field, extra) {
  const q = CHAT.useCaseQuestion(field);
  const out = Object.assign({ state: 'use_case_question', field, chat: q.chat }, extra);
  if (q.typed) {
    removeAnswerFile();
    const delimiter = `ANSWER_${crypto.randomBytes(8).toString('hex')}`;
    const file = answerFile();
    out.answer = { delimiter, file };
    out.next = typedNext(field, delimiter, file);
  } else if (q.options) {
    out.options = q.options;
    out.next = `${ASK}. Then run use-case answer ${field} --option <the number of their choice, in order: ${q.options.map((o, i) => `${i + 1} for "${o}"`).join(', ')}>.`;
  } else {
    out.choices = q.choices;
    out.next = `chat is a numbered list. Show it as it is, and don't offer the choices as options. The founder replies with a number or a choice's words; run use-case answer ${field} --option <its number>. If the reply isn't one of the choices, show chat again.`;
  }
  return out;
}

// The five questions at once: one form in agents whose question tool shows several typed fields at once, otherwise
// the combined question in chat. Either way the answers come back as numbered lines, on stdin or through the file.
function allResult() {
  removeAnswerFile();
  const delimiter = `ANSWER_${crypto.randomBytes(8).toString('hex')}`;
  const file = answerFile();
  return {
    state: 'use_case_all', field: 'all', chat: CHAT.useCaseAllChat(), form: CHAT.useCaseFormSpec(), answer: { delimiter, file },
    next: [
      "If your question tool can show several fields in one form, including fields the founder types in (GitHub Copilot in VS Code's ask_user can), ask with form and show no chat: form's title word for word as the form's message, and each field's label word for word as its title (with its choices as the options), adding no descriptions or words of your own. Otherwise show chat as it is, and wait for the founder's reply.",
      'Then pass the answers exactly as the founder wrote them, never changed, completed or made up by you: their reply as it is, or, from the form, five lines in this order: 1. company, 2. website, 3. who will use it (the choice), 4. industry (the choice), 5. use case.',
      `In bash or zsh, send them on stdin with this quoted heredoc, using this delimiter exactly: use-case answer all <<'${delimiter}' then a new line, the answers, a new line, and ${delimiter} on its own line.`,
      `In PowerShell or Command Prompt, or if you can't use a heredoc, write them to ${file} with your own file-writing tool (not a shell command), as a new file, then run use-case answer all --from-file.`,
    ].join(' '),
  };
}

function tooLongResult(field) {
  const max = CHAT.USE_CASE_FIELDS[field].max;
  return Object.assign(questionResult(field), { chat: CHAT.useCaseTooLong(max), tooLong: true, max });
}

// The use case confirmation: what will be sent, and the question. Each time it's produced, the wait before it can be
// answered starts (useCaseSubmit), as for the request's confirmation.
function confirmResult(st, uc, refused) {
  uc.shownAt = Date.now();
  save(st);
  const rest = `Run use-case submit only after "${CHAT.OPTIONS.useCaseSubmit}". On "${CHAT.OPTIONS.useCaseChange}", run use-case change. On "${CHAT.OPTIONS.useCaseSkip}", run use-case skip. ${IN_VIEW}`;
  return {
    state: 'use_case_confirm', chat: CHAT.useCaseConfirmChat(uc.accountId, uc.answers),
    options: [CHAT.OPTIONS.useCaseSubmit, CHAT.OPTIONS.useCaseChange, CHAT.OPTIONS.useCaseSkip],
    next: refused
      ? `Nothing was submitted: the confirmation was produced a moment ago, so the founder can't have read it and said "${CHAT.OPTIONS.useCaseSubmit}". Their answers to the questions are not that yes, and neither is anything they said before it was shown. Show chat now, ${ASK.charAt(0).toLowerCase()}${ASK.slice(1)}, and wait for their reply. ${rest}`
      : `${ASK}. ${rest}`,
  };
}

// ----- a help offer waits for the founder -----
// The four offers of help with a permission (the request's own, AWS Marketplace, the Claude use case step's, and a
// refused model call) end in a question for the founder. In a real agent (Codex) the agent answered one
// itself: it ran call-denied, then answer model-call yes and permission-help in the same turn, so the approved
// message was never shown and the founder was never asked. So the script remembers when it produced an offer, and
// a yes, or the help itself, that comes sooner than a person could have read the offer does nothing and returns
// the offer again, as a submit does right after a confirmation. The wait starts again at each refusal.
const HELP_OFFER = Object.freeze({ request: 'permission-help', marketplace: 'marketplace', 'use-case': 'use-case-permission', 'model-call': 'model-call' });
function offer(st, question, out) {
  st.offer = { question, at: Date.now(), out };
  save(st);
  return out;
}
// The offer again, when its yes or its help comes too soon; null when the founder has had time, or none was made.
function offerHeld(st, question) {
  const o = st.offer;
  if (!o || o.question !== question) return null;
  if (Date.now() - o.at >= confirmReadMs()) {
    st.offer = null;
    save(st);
    return null;
  }
  o.at = Date.now();
  save(st);
  return Object.assign({}, o.out, { held: true, next: `Nothing was done: this was only just shown, so the founder can't have read it and answered yet. Show chat, ask with options, and wait for their reply; never answer for them. Then: ${o.out.next}` });
}

// Bedrock refused the sign-in one of the step's operations (AccessDeniedException): which permissions the step needs,
// and an offer to help add them. kept: it was the submission that was refused, and the answers are kept to send
// again once the permissions are there (for the 30 minutes a confirmation lasts). deny: the refusal was a policy's
// explicit deny (bedrock_api.js's blocked), which no added permission overrides: the message says a policy blocks
// the call, and the deny is kept for the help that follows (permission-help --use-case). With deny.limit, nothing
// denies the call and a policy that sets the most a sign-in can do doesn't allow it: the message says that instead.
function useCasePermissionNeeded(st, kept, deny) {
  st.denied = deny ? Object.assign({ accountId: selectedAccount(st).accountId }, deny) : null;
  save(st);
  const yes = `On "${CHAT.OPTIONS.yes}", run answer use-case-permission yes, then permission-help --use-case, and follow its next.`;
  const limited = !!(deny && deny.limit);
  const why = limited
    ? "Amazon Bedrock refused this sign-in (AccessDeniedException): nothing denies the call, and a policy that sets the most this sign-in can do doesn't allow it, so no added permission changes that."
    : deny
      ? 'Amazon Bedrock refused this sign-in with an explicit deny (AccessDeniedException): a policy blocks the call, and no added permission overrides it.'
      : 'Amazon Bedrock refused this sign-in (AccessDeniedException).';
  const fixed = deny ? 'the policy was changed' : 'the permissions were added';
  return offer(st, 'use-case-permission', {
    state: 'use_case_permission_needed', chat: CHAT.useCasePermissionChat(limited ? 'limited' : !!deny), options: [CHAT.OPTIONS.yes, CHAT.OPTIONS.no], kept, blocked: !!deny,
    next: kept
      ? `Nothing was submitted: ${why} The founder's answers are kept. ${ASK}. ${yes} On "${CHAT.OPTIONS.no}", run use-case skip. When the founder says ${fixed}, run use-case submit again (the same answers); never run it again before they say so.`
      : `${why} The step can't be done from here yet, and no question was asked. ${ASK}. ${yes} On "${CHAT.OPTIONS.no}", run answer use-case-permission no. When the founder says ${fixed}, run use-case start again.`,
  });
}

// Bedrock hasn't caught up with the approval yet: the message, with "Try again" and "Skip for now".
function notYetResult(next) {
  return { state: 'use_case_not_yet', chat: CHAT.useCaseOutcome('notYet'), options: [CHAT.OPTIONS.useCaseRetry, CHAT.OPTIONS.useCaseSkip], next };
}

// The step ends (submitted, failed or skipped): the answers are removed, then the next step's question follows.
function finishUseCase(st, state, text, extra) {
  st.useCase = null;
  st.denied = null;
  dropPart(st, 'useCase');
  save(st);
  removeAnswerFile();
  return withNextPart(st, Object.assign({ state }, extra), text);
}

// Reads a typed answer: from the answer file (deleted once read), or from stdin. null when it's over the limit.
async function readAnswer(fromFile) {
  if (fromFile) {
    const file = answerFile();
    let stat;
    try {
      stat = fs.lstatSync(file);
    } catch {
      throw new UsageError(`There's no answer file. Write the founder's reply to ${file} with your own file-writing tool, then run the command again.`);
    }
    try {
      if (!stat.isFile()) throw new UsageError('The answer file must be a plain file, not a link or a folder. Write it again with your file-writing tool.');
      if (process.platform !== 'win32' && process.getuid && stat.uid !== process.getuid()) throw new UsageError("The answer file belongs to someone else, so it wasn't read. Write it again with your file-writing tool.");
      if (stat.size > ANSWER_LIMIT_BYTES) return null;
      return decode(fs.readFileSync(file));
    } finally {
      removeAnswerFile();
    }
  }
  if (process.stdin.isTTY) throw new UsageError("Send the founder's reply on stdin (a quoted heredoc), or use --from-file.");
  return new Promise((resolve, reject) => {
    const chunks = [];
    let size = 0;
    let over = false;
    const timer = setTimeout(() => {
      process.stdin.destroy();
      reject(new UsageError("No reply arrived on stdin. Send it with the quoted heredoc, or use --from-file."));
    }, STDIN_WAIT_MS);
    process.stdin.on('data', (chunk) => {
      size += chunk.length;
      if (size > ANSWER_LIMIT_BYTES) over = true;
      else chunks.push(chunk);
    });
    process.stdin.on('end', () => {
      clearTimeout(timer);
      resolve(over ? null : decode(Buffer.concat(chunks)));
    });
    process.stdin.on('error', (err) => {
      clearTimeout(timer);
      reject(err);
    });
  });
}

function decode(buffer) {
  return new TextDecoder('utf-8').decode(buffer).replace(/^\uFEFF/, ''); // a BOM, as Windows editors write
}

// use-case start: on "Yes, describe my use case", or on its own when the founder asks for it later. On its own, it
// checks Bedrock first, and asks nothing when the account doesn't need it.
async function useCaseStart(st) {
  const gate = requireSignIn(st);
  if (gate) return gate;
  const accountId = selectedAccount(st).accountId;
  const after = afterFor(st, accountId);
  if (!after || after.parts[0] !== 'useCase') {
    const checks = await bedrockChecks(st);
    const steps = stepsFor(checks);
    // Amazon Bedrock couldn't be asked at all: the founder asked for the step, and it can't be done from here. When
    // Bedrock refused the sign-in (AccessDeniedException), they're told which permissions it needs and offered help
    // adding them. Otherwise (Bedrock couldn't be reached) they get the console route. Either way now, not after
    // five questions.
    const refused = [checks.useCase, checks.availability].filter((c) => c && c.error === 'permission');
    if (steps.unknown && refused.length) return useCasePermissionNeeded(st, false, (refused.find((c) => c.blocked) || {}).blocked);
    if (steps.unknown) {
      return {
        state: 'use_case_failed', chat: CHAT.useCaseOutcome('failed'), reason: 'unavailable', offer: null,
        next: "Amazon Bedrock couldn't be reached from here, so the step can't be done in chat. Show chat, and say nothing more.",
      };
    }
    if (!steps.useCase) return { state: 'use_case_not_needed', chat: CHAT.useCaseNotNeededChat(), next: 'Say nothing more.' };
    const kept = after ? after.parts.filter((p) => p !== 'useCase') : [];
    st.after = { accountId, origin: 'own', parts: ['useCase', ...new Set([...kept, ...(steps.payment ? ['payment'] : [])])], approvedAt: after ? after.approvedAt : undefined };
  }
  st.useCase = { accountId, answers: {}, field: 'all', at: Date.now() };
  save(st);
  return allResult();
}

// The next step once some answers are in: the first question still without one (asked on its own; a choice the
// founder answered in words the script couldn't match comes with those words, for the agent to match), or the
// confirmation.
function nextQuestion(st, uc, unmatched, problems) {
  const next = CHAT.nextUseCaseField(uc.answers);
  uc.field = next || 'confirm';
  uc.at = Date.now();
  save(st);
  if (!next) return confirmResult(st, uc);
  if (problems[next] === 'long') return tooLongResult(next);
  const out = questionResult(next, problems[next] ? { reason: problems[next] } : {});
  if (unmatched[next] !== undefined) {
    const numbers = CHAT.USE_CASE_FIELDS[next].choices.map((c, i) => `${i + 1} for "${c}"`).join(', ');
    out.said = unmatched[next];
    out.next = `The founder already answered this question in their own words, in said. If they clearly mean one of the choices (${numbers}), run use-case answer ${next} --option <its number> without asking again. If not, ${out.next.charAt(0).toLowerCase()}${out.next.slice(1)}`;
  }
  return out;
}

// use-case answer all: the five answers at once, split by the script (CHAT.parseAllAnswers). A reply it can't split
// starts the questions one at a time.
async function useCaseAnswerAll(st, uc, options) {
  if (options.option !== undefined) return error("The answers are the founder's own words: send them on stdin, or use --from-file.");
  const text = await readAnswer(options.fromFile);
  const parsed = text === null ? { readable: true, answers: {}, unmatched: {}, problems: { useCases: 'long' } } : CHAT.parseAllAnswers(text);
  if (!parsed.readable) {
    uc.answers = {};
    uc.field = CHAT.USE_CASE_ORDER[0];
    uc.at = Date.now();
    save(st);
    return questionResult(uc.field);
  }
  uc.answers = Object.assign({}, parsed.answers);
  return nextQuestion(st, uc, parsed.unmatched, parsed.problems);
}

async function useCaseAnswer(st, field, options) {
  const gate = requireSignIn(st);
  if (gate) return gate;
  const uc = activeUseCase(st);
  if (!uc || !(uc.field === 'all' || CHAT.USE_CASE_ORDER.includes(uc.field))) return error('No use case question is waiting for an answer. Run use-case start.');
  if (field !== uc.field) return error(`The question waiting for an answer is ${uc.field}: run use-case answer ${uc.field}.`);
  if (field === 'all') return useCaseAnswerAll(st, uc, options);
  const spec = CHAT.USE_CASE_FIELDS[field];
  if (spec.choices) {
    const n = Number(options.option);
    if (options.fromFile || !Number.isInteger(n) || n < 1 || n > spec.choices.length) return error(`Use use-case answer ${field} --option <1 to ${spec.choices.length}>.`);
    uc.answers[field] = n - 1;
  } else {
    if (options.option !== undefined) return error(`${field} is the founder's own words: send them on stdin, or use --from-file.`);
    const text = await readAnswer(options.fromFile);
    const checked = text === null ? { ok: false, reason: 'long' } : CHAT.checkUseCaseAnswer(field, text);
    uc.at = Date.now();
    if (!checked.ok) {
      save(st);
      return checked.reason === 'long' ? tooLongResult(field) : questionResult(field, { reason: checked.reason });
    }
    uc.answers[field] = checked.value;
  }
  uc.at = Date.now();
  const next = CHAT.nextUseCaseField(uc.answers);
  uc.field = next || 'confirm';
  save(st);
  return next ? questionResult(next) : confirmResult(st, uc);
}

// use-case change: which answer to change (changeWhich), then, with --option, that question again.
function useCaseChange(st, option) {
  const gate = requireSignIn(st);
  if (gate) return gate;
  const uc = activeUseCase(st);
  if (!uc || !['confirm', 'personal', 'change'].includes(uc.field)) return error('Nothing to change. Run use-case start.');
  uc.at = Date.now();
  if (option === undefined) {
    uc.field = 'change';
    save(st);
    return {
      state: 'use_case_change', chat: CHAT.useCaseChangeChat(), options: [...CHAT.OPTIONS.useCaseLines],
      next: `${ASK}. Then run use-case change --option <the number of their choice, in order: ${CHAT.OPTIONS.useCaseLines.map((o, i) => `${i + 1} for "${o}"`).join(', ')}>.`,
    };
  }
  const n = Number(option);
  if (!Number.isInteger(n) || n < 1 || n > CHAT.CHANGE_FIELDS.length) return error(`Use use-case change --option <1 to ${CHAT.CHANGE_FIELDS.length}>.`);
  const field = CHAT.CHANGE_FIELDS[n - 1];
  uc.answers = CHAT.withoutAnswer(uc.answers, field);
  uc.field = field;
  save(st);
  return questionResult(field);
}


async function useCaseSubmit(st) {
  const gate = requireSignIn(st);
  if (gate) return gate;
  const uc = activeUseCase(st);
  if (!uc || uc.field !== 'confirm') return error('Nothing to submit. Run use-case start, and submit only after the founder confirms.');
  // The founder can't have answered a confirmation that was only just produced, so a submit that comes straight
  // after it isn't their "Submit": it's the agent going ahead (Kiro's command line once took the founder's
  // answers, sent a second time, as the yes). Nothing is sent; the confirmation comes back, and the wait starts
  // again, as for the request's confirmation. After "not set up yet" the founder has already said yes to it, and
  // the wait below applies instead.
  if (!(uc.notYet > 0) && Date.now() - (uc.shownAt || 0) < confirmReadMs()) return confirmResult(st, uc, true);
  // "Not set up yet" was only just produced: a submit that follows it at once can't be the founder's "Try again".
  // An agent that tries again on its own hides the message and uses up the few tries in seconds, which ends at the
  // console route. So nothing is sent, no try is counted, and the same message comes back (as for the confirmation).
  if (uc.notYet > 0 && Date.now() - (uc.notYetAt || 0) < confirmReadMs()) {
    uc.notYetAt = Date.now();
    save(st);
    return notYetResult(`Nothing was sent: this message was produced a moment ago, so the founder can't have read it and chosen "${CHAT.OPTIONS.useCaseRetry}". Show chat now, ${ASK.charAt(0).toLowerCase()}${ASK.slice(1)}, and wait for their reply. Run use-case submit again only after "${CHAT.OPTIONS.useCaseRetry}"; on "${CHAT.OPTIONS.useCaseSkip}", run use-case skip.`);
  }
  const verified = await verifySignIn(st);
  const KEPT = ' The answers are kept: once the founder has signed in and confirmed the same account, run use-case submit again.';
  if (!verified.ok) return Object.assign(verified.out, { next: `${verified.out.next}${activeUseCase(st) ? KEPT : ''}` });
  const put = await putUseCase(st, CHAT.useCaseForm(uc.answers)); // no account: the signature carries it
  if (put.ok) {
    // Bedrock doesn't check the payment method on the submission itself: the model's AWS Marketplace subscription
    // does. On the real service that subscription is made by the account's next call to the model, not by
    // the submission, and calls started working about 4 minutes after it. So for a founder who hasn't called the
    // model yet, the availability check can't say "ready" here, and the outcome is the pending line.
    const availability = await availabilityNow(st);
    track('NEXT_STEP_TAKEN', { step: 'CLAUDE_USE_CASE_SUBMITTED' });
    if (availability.ok && availability.payment) {
      if (!afterFor(st, verified.accountId)) st.after = { accountId: verified.accountId, origin: 'own', parts: [] };
      st.after.parts = ['payment', ...st.after.parts.filter((p) => p !== 'payment')];
      return finishUseCase(st, 'use_case_submitted', null, { outcome: 'payment' });
    }
    const kind = CHAT.claudeReady(availability) ? 'done' : 'pending';
    return finishUseCase(st, 'use_case_submitted', CHAT.useCaseOutcome(kind, verified.accountId), { outcome: kind });
  }
  if (put.error === 'personal_details') {
    uc.field = 'personal';
    uc.at = Date.now();
    save(st);
    return {
      state: 'use_case_personal_details', chat: CHAT.useCaseOutcome('personalDetails'), options: [CHAT.OPTIONS.useCaseChange, CHAT.OPTIONS.useCaseSkip],
      next: `${ASK}. On "${CHAT.OPTIONS.useCaseChange}", run use-case change. On "${CHAT.OPTIONS.useCaseSkip}", run use-case skip. Never change an answer yourself.`,
    };
  }
  if (put.error === 'not_authorized') {
    // Bedrock holds the operation back from the account. Right after an approval, that means the approval hasn't
    // reached Bedrock yet, so the answers are kept to send again. With no recent approval for this account, or after
    // a few tries, it has another cause (the account wasn't approved, its payment method, where it's registered),
    // and "try again" would never work: the founder gets the console route, with no reason given.
    const seen = afterFor(st, verified.accountId);
    const recent = !!(seen && seen.approvedAt && Date.now() - seen.approvedAt < NOT_YET_WINDOW_MS);
    uc.notYet = (uc.notYet || 0) + 1;
    if (!recent || uc.notYet > NOT_YET_TRIES) return finishUseCase(st, 'use_case_failed', CHAT.useCaseOutcome('failed'), { reason: put.error });
    uc.at = Date.now();
    uc.notYetAt = Date.now();
    save(st);
    return notYetResult(`${ASK}, and wait for the founder's reply: never try again on your own. On "${CHAT.OPTIONS.useCaseRetry}", run use-case submit again (the same answers). On "${CHAT.OPTIONS.useCaseSkip}", run use-case skip.`);
  }
  if (put.error === 'expired' || put.error === 'not_signed_in') return Object.assign(signInAgain(st, put.error), { next: `${SIGN_IN_NEXT}${KEPT}` });
  // The sign-in may check and not submit (AWS's AmazonBedrockLimitedAccess policy alone allows that much): the
  // answers are kept, and the founder is told which permissions the step needs.
  if (put.error === 'permission') {
    uc.at = Date.now();
    save(st);
    return useCasePermissionNeeded(st, true, put.blocked);
  }
  return finishUseCase(st, 'use_case_failed', CHAT.useCaseOutcome('failed'), { reason: put.error });
}

function useCaseSkip(st) {
  const gate = requireSignIn(st);
  if (gate) return gate;
  const after = afterFor(st, selectedAccount(st).accountId);
  if (!activeUseCase(st) && !(after && after.parts[0] === 'useCase')) return error('Nothing to skip.');
  track('NEXT_STEP_TAKEN', { step: 'CLAUDE_USE_CASE_SKIPPED' });
  return finishUseCase(st, 'use_case_skipped', CHAT.useCaseOutcome('skipped'));
}

const USE_CASE_USAGE = 'Use use-case start, use-case answer all|<question> (the reply on stdin, or --from-file; --option <n> for a choice), use-case change [--option <n>], use-case submit or use-case skip.';

function useCase(st, args, options) {
  const [sub, field] = args;
  switch (sub) {
    case 'start': return useCaseStart(st);
    case 'answer': return CHAT.USE_CASE_FIELDS[field] || field === 'all' ? useCaseAnswer(st, field, options) : error(USE_CASE_USAGE);
    case 'change': return useCaseChange(st, options.option);
    case 'submit': return useCaseSubmit(st);
    case 'skip': return useCaseSkip(st);
    default: return error(USE_CASE_USAGE);
  }
}

// models mythos|glm|daybreak: the founder asked by name for a model this request can't grant. Each one has its own
// approval program, so the reply points at the AWS page that carries that program's requirements.
function cyberModel(name) {
  const chat = CHAT.cyberReply(name);
  if (!chat) return error(`Use models ${CHAT.CYBER_NAMES.join('|')}.`);
  return { state: 'models_approved_separately', chat, next: 'Relay that, then carry on with whatever the founder was doing.' };
}

// say <topic>: the founder said or asked something the steps don't cover. The agent never answers in its own words:
// it shows one of these lines, then goes on with the step the founder was on.
function say(topic) {
  const chat = CHAT.offScriptChat(topic);
  if (!chat) return error(`Use say ${CHAT.OFF_SCRIPT_TOPICS.join('|')}.`);
  return { state: 'said', chat, next: 'Show chat, exactly as written, and add nothing to it. Then carry on with the step the founder was on: if a question was waiting for their answer, it still is.' };
}

// marketplace: a first model call failed because the founder's sign-in can't subscribe to the model in AWS
// Marketplace ("... not authorized to perform the required AWS Marketplace actions ..."). Bedrock checks this only at
// that first call, so there's no way to know sooner.
function marketplacePermission(st) {
  return offer(st, 'marketplace', {
    state: 'marketplace_permission_needed', chat: CHAT.marketplaceChat(), options: [CHAT.OPTIONS.marketplaceYes, CHAT.OPTIONS.marketplaceNo],
    next: `${ASK}. On "${CHAT.OPTIONS.marketplaceYes}", run answer marketplace yes, then permission-help --marketplace, and follow its next. On "${CHAT.OPTIONS.marketplaceNo}", run answer marketplace no.`,
  });
}

// answer marketplace yes|no: the founder's answer to the AWS Marketplace message.
function answerMarketplace(reply) {
  track('PERMISSION_HELP_ANSWERED', { answer: reply.toUpperCase() });
  if (reply === 'yes') return { state: 'answered', chat: null, next: 'Run permission-help --marketplace now and follow its next.' };
  return { state: 'answered', chat: null, next: 'Say nothing more.' };
}

// answer use-case-permission yes|no and answer model-call yes|no: the founder's answer to those two messages.
function answerPermissionOffer(flag, reply) {
  track('PERMISSION_HELP_ANSWERED', { answer: reply.toUpperCase() });
  if (reply === 'yes') return { state: 'answered', chat: null, next: `Run permission-help ${flag} now and follow its next.` };
  return { state: 'answered', chat: null, next: 'Say nothing more.' };
}

// call-denied: a model call failed because the founder's sign-in isn't allowed to call Bedrock models ("... is not
// authorized to perform: bedrock:InvokeModel ..."; Converse uses that permission too, and the streaming calls use
// bedrock:InvokeModelWithResponseStream). --explicit-deny: the message says "with an explicit deny", so a policy
// blocks the call and no added permission overrides it. --policy-limit: the message says "because no ... policy
// allows" and names a service control policy, a permissions boundary, a session policy or a VPC endpoint policy, so
// a policy that sets the most the sign-in can do doesn't allow the call (refused: true for the first, 'limited' for
// the second). IAM refuses these calls before Bedrock looks at the account's model access, so the message says
// nothing about that access.
const NO_WAY_AROUND = "Never work around the refusal: don't try another profile, other credentials, another account or an API key unless the founder asks for that themselves.";
function modelCallDenied(st, refused) {
  const flag = `--model-call${refused === 'limited' ? ' --policy-limit' : refused ? ' --explicit-deny' : ''}`;
  return offer(st, 'model-call', {
    state: refused === 'limited' ? 'model_call_limited' : refused ? 'model_call_blocked' : 'model_call_permission_needed', chat: CHAT.modelCallChat(refused), options: [CHAT.OPTIONS.yes, CHAT.OPTIONS.no],
    next: `${ASK}. On "${CHAT.OPTIONS.yes}", run answer model-call yes, then permission-help ${flag}, and follow its next. On "${CHAT.OPTIONS.no}", run answer model-call no. ${NO_WAY_AROUND}`,
  });
}

// payment-method: a first model call failed because the account's payment method can't pay for the model's AWS
// Marketplace subscription ("Model access is denied due to INVALID_PAYMENT_INSTRUMENT ..."). The same message as
// after approval.
function paymentMethodNeeded() {
  return {
    state: 'payment_method_needed', chat: CHAT.paymentChat(), options: [CHAT.OPTIONS.openPayment, CHAT.OPTIONS.noPayment],
    next: `${ASK}. On "${CHAT.OPTIONS.openPayment}", run open-payment. On "${CHAT.OPTIONS.noPayment}", say exactly: "${CHAT.paymentWaitingChat()}" When the founder says they've added a payment method, run payment-method --check.`,
  };
}

// payment-method --check, after the founder says they've added a payment method: the model's availability again.
// After approval (the payment message took the first-call offer's place), it says whether Claude works now, then
// offers the first call; after a failed model call, the agent makes the call again.
async function paymentMethod(st, check) {
  if (!check) return paymentMethodNeeded();
  const gate = requireSignIn(st);
  if (gate) return gate;
  const accountId = selectedAccount(st).accountId;
  let availability;
  try {
    availability = await availabilityNow(st);
  } catch (err) {
    if (err instanceof UsageError) throw err;
    availability = { ok: false };
  }
  const after = afterFor(st, accountId);
  if (after && after.parts.includes('payment')) {
    if (!CHAT.claudeReady(availability)) {
      return {
        state: 'payment_method_checked', ready: false, chat: CHAT.useCaseOutcome('pending'),
        next: 'Say nothing more. If the founder asks again later, run payment-method --check.',
      };
    }
    dropPart(st, 'payment');
    save(st);
    return withNextPart(st, { state: 'payment_method_checked', ready: true }, CHAT.useCaseOutcome('done', accountId));
  }
  return {
    state: 'payment_method_checked', chat: null, ready: CHAT.claudeReady(availability),
    next: 'Say nothing about this check. Run the model call that failed again. If it fails again with the same payment-method error, run payment-method again.',
  };
}

// open-payment: opens Payment preferences in the founder's default browser, after they said yes.
async function openPayment() {
  const url = PAGES.payment;
  const opened = await SIGNIN.openUrl(url);
  const after = `Show chat, and add nothing to it. When the founder says they've added a payment method, run payment-method --check. If they reply with anything else first (such as "ok"), say exactly: "${CHAT.paymentWaitingChat()}"`;
  if (opened.opened) return { state: 'payment_opened', chat: CHAT.paymentOpenedChat(), url, next: after };
  return { state: 'payment_not_opened', chat: CHAT.paymentNotOpenedChat(), url, reason: opened.reason, next: after };
}

function missingPermission(st) {
  const out = {
    state: 'missing_permission', chat: CHAT.permissionChat(), options: [CHAT.OPTIONS.yes, CHAT.OPTIONS.no],
    next: `Nothing was submitted. ${ASK}. On "${CHAT.OPTIONS.yes}", run permission-help and follow its next. On "${CHAT.OPTIONS.no}", stop. Either way, first run answer permission-help yes (or no) to record the answer.`,
  };
  return offer(st, 'permission-help', out);
}

// A status check that got no usable answer, so nothing is known about the request. No answer at all (a network
// failure or a timeout) is usually an agent's sandbox: the first time the founder is told nothing, and the agent
// runs the command again, outside the sandbox if it has one. The next time in a row, in the same sitting, the
// founder gets the approved line and the agent stops trying on its own, as with the sign-in check (blocked()).
// When the service did answer, but with nothing the skill can use (throttled or down after the retries, or a
// response outside the contract, such as a status this version doesn't know), it isn't the sandbox: the founder
// gets the line at once. A check that gets an answer clears the count (readStatus()).
function couldntCheck(st, error, starting) {
  let count = BLOCKED_LIMIT;
  if (error === 'network') {
    count = (st.unchecked && Date.now() - st.unchecked.at < CONFIRM_TTL_MS ? st.unchecked.count : 0) + 1;
    st.unchecked = { count, at: Date.now() };
    try {
      save(st);
    } catch {
      // the state can't be saved here: the next failure counts as the first again
    }
  }
  if (count < BLOCKED_LIMIT) return { state: 'couldnt_check', chat: null, next: COULDNT_CHECK_QUIET_NEXT };
  return { state: 'couldnt_check', chat: CHAT.couldntCheckChat(starting), next: COULDNT_CHECK_SAID_NEXT };
}

// The request this machine started for the chosen account, if it did: its ID lets the status read go straight to it.
function mineFor(st) {
  const sel = st.selected;
  return st.mine && sel && st.mine.accountId === sel.accountId ? st.mine : undefined;
}

// The status read: the account's request (the open one, or else the latest). An answer clears the count of checks
// that got none.
async function readStatus(st) {
  const result = await callApi(st, (api) => api.getStatus(mineFor(st)));
  if (result.ok && st.unchecked) {
    st.unchecked = null;
    save(st);
  }
  return result;
}

// The service said the credentials no longer work: sign in again, with the step for the chosen profile.
function signInAgain(st, error) {
  const targets = st.detected && st.detected.targets;
  const target = targets && st.selected ? targets[st.selected.profile] : null;
  st.detected = null;
  save(st);
  return notSignedIn(error === 'expired', stepFor(target));
}

// A failed status read: at start, or when the founder asks for the status.
// The service refused this client or version: nothing was sent for review.
function updateRequired() {
  return { state: 'update_required', chat: CHAT.updateRequiredChat(), next: "Nothing was submitted. Show chat, and say nothing more. Don't update the skills yourself unless the founder asks you to." };
}

// The service refused the call without naming a permission: it is switched off, or it isn't letting this account
// in. Nothing was sent for review, and nothing is known about a request. The founder gets the approved line.
function notAvailable(st) {
  return { state: 'not_available', chat: CHAT.rowChat('3', view(selectedAccount(st).accountId)).chat, next: 'Nothing was submitted. Show chat, and say nothing more. Don\'t try again on your own, and don\'t suggest adding a permission: this isn\'t a missing permission.' };
}

// starting: the founder was starting a request (the read that checks for an open one), so the line says so.
function statusFailure(st, error, starting) {
  if (error === 'update_required') return updateRequired();
  if (error === 'not_available') return notAvailable(st);
  if (error === 'permission') return missingPermission(st);
  if (error === 'expired' || error === 'not_signed_in') return signInAgain(st, error);
  return couldntCheck(st, error, starting);
}

const COULDNT_SUBMIT = Object.freeze({ permission: 'MISSING_PERMISSION', throttled: 'THROTTLED', already_open: 'ALREADY_OPEN', network: 'NETWORK' });
// Failed submissions after which a request may exist all the same.
const MAY_HAVE_SUBMITTED = Object.freeze(['network', 'throttled', 'unavailable', 'other', 'already_open']);
// Failed submissions the founder can try again (row 4): the service throttled, didn't answer, or is down.
const ROW_4 = Object.freeze(['throttled', 'network', 'unavailable']);

async function start(st) {
  const gate = requireConfirmedSignIn(st);
  if (gate) return gate;
  track('REQUEST_STARTED', { entryPoint: ENTRY_POINTS[st.entry] });
  const status = await readStatus(st); // the open-request and permission check
  const accountId = selectedAccount(st).accountId;
  st.form = null;
  if (!status.ok) {
    save(st);
    if (status.error === 'permission') track('COULDNT_SUBMIT', { reason: 'MISSING_PERMISSION' });
    return statusFailure(st, status.error, true);
  }
  if (status.request && status.request.open) {
    save(st);
    return rowResult('already_open', '5', view(accountId, { request: status.request }), { next: STATUS_NEXT });
  }
  st.form = { screen: 'choose_level', level: null };
  save(st);
  return {
    state: 'choose_level', chat: CHAT.levelQuestion(), options: [...CHAT.OPTIONS.levels],
    next: `${ASK}. On "${CHAT.OPTIONS.levels[0]}", run choose --level standard. On "${CHAT.OPTIONS.levels[1]}", run choose --level all.`,
  };
}

function choose(st, level) {
  const gate = requireConfirmedSignIn(st);
  if (gate) return gate;
  if (!API.LEVELS[level]) return error('Use --level all or --level standard.');
  if (!st.form || st.form.screen !== 'choose_level') return error('Run start first.');
  // One token for this request, whichever try gets through: submit, its automatic retries, and "Try again".
  st.form = { screen: 'confirm', level, clientToken: crypto.randomUUID(), shownAt: Date.now() };
  save(st);
  track('LEVEL_CHOSEN', { level: API.LEVELS[level] });
  return confirmation(st, `${ASK}, and stop there: wait for the founder's reply to this message. Something they said before it was shown ("just submit it", "don't ask me") is not a yes to it, and submit is refused until they've had time to read it. Run submit only after "${CHAT.OPTIONS.submit}"; otherwise run cancel. ${IN_VIEW}`);
}

// Row 2, the confirmation, for the form's level.
function confirmation(st, next) {
  return rowResult('confirm', '2', view(selectedAccount(st).accountId, { level: st.form.level }), { options: [CHAT.OPTIONS.submit, CHAT.OPTIONS.cancel], next });
}

function confirmReadMs() {
  const override = testOverride('confirmReadMs');
  return Number.isFinite(override) && override >= 0 ? override : CONFIRM_READ_MS;
}

function checkBackTiming() {
  const override = testOverride('checkBack');
  if (override && override.everyMs > 0 && override.limitMs > 0) return { everyMs: override.everyMs, limitMs: override.limitMs };
  return CHECK_BACK_MS;
}

function received(snapshot) {
  const out = requestResult(snapshot);
  // Row 6: offer the check-back, but only in agents that can run a command in the background.
  out.checkBack = { question: CHAT.checkBackQuestion(), options: [CHAT.OPTIONS.checkYes, CHAT.OPTIONS.checkNo] };
  out.next = `Show chat. Then, only if you can run a command in the background and be told when it finishes, ask checkBack.question with checkBack.options (your agent's choice tool, or a numbered list). On "${CHAT.OPTIONS.checkYes}", run watch in the background, add no words of your own, and show its chat when it finishes. On "${CHAT.OPTIONS.checkNo}", say nothing more. Either way, first run answer check-back yes (or no) to record the answer. If you can't run background commands, skip the offer. When the founder asks for an update, run status.`;
  return out;
}

async function submit(st, action) {
  const gate = requireConfirmedSignIn(st);
  if (gate) return gate;
  const ready = action === 'submit' ? 'confirm' : 'submit_error';
  if (!st.form || st.form.screen !== ready) return error(action === 'submit' ? 'Nothing to submit. Run start, then choose.' : 'Nothing to retry.');
  // The founder can't have answered a confirmation that was only just produced: show it, and wait for their yes.
  if (action === 'submit' && Date.now() - (st.form.shownAt || 0) < confirmReadMs()) {
    st.form.shownAt = Date.now();
    save(st);
    return confirmation(st, `Nothing was submitted: the confirmation was produced a moment ago, so the founder can't have read it and said yes to it. Something they said before it was shown ("just submit it", "don't ask me") is not that yes. Show chat now, ${ASK.charAt(0).toLowerCase()}${ASK.slice(1)}, and wait for their reply. Run submit only after "${CHAT.OPTIONS.submit}"; otherwise run cancel. ${IN_VIEW}`);
  }
  const verified = await verifySignIn(st);
  if (!verified.ok) return verified.out;
  const level = st.form.level;
  if (!st.form.clientToken) st.form.clientToken = crypto.randomUUID();
  if (!st.form.attemptedAt) st.form.attemptedAt = Date.now(); // when the founder first submitted this form
  const { clientToken, attemptedAt } = st.form;
  save(st);
  const submitted = (request) => {
    Object.assign(st, { form: null, confirmedAt: null, mine: request.id ? { accountId: verified.accountId, id: request.id, createdAt: request.submittedAt, level: request.level } : null });
    save(st);
    track('SUBMITTED', { level: API.LEVELS[level], entryPoint: ENTRY_POINTS[st.entry] });
    return received(view(verified.accountId, { request }));
  };
  // A request submitted since the founder first submitted this form is theirs.
  const theirs = (r) => !!r && r.open && r.submittedAt >= attemptedAt - CLOCK_SKEW_MS && r.submittedAt <= Date.now() + CLOCK_SKEW_MS;
  // "Try again" after a submission that failed: the service doesn't recognize a submission it has seen before, so
  // sending it again would make a second request if the first one got through after all. So the status is read
  // first: a request submitted since the founder first submitted is theirs, and a new one is started only when the
  // service has none.
  let result = null;
  let status = null;
  if (action === 'retry') {
    status = await readStatus(st);
    if (status.ok && theirs(status.request)) return submitted(status.request);
    if (status.ok && status.request && status.request.open) result = { ok: false, error: 'already_open' };
    else if (!status.ok && ROW_4.includes(status.error)) result = { ok: false, error: status.error }; // still no answer: row 4 again
    else if (!status.ok) return statusFailure(st, status.error, true);
  }
  if (!result) result = await callApi(st, (api) => api.startRequest({ level, entryPoint: ENTRY_POINTS[st.entry], clientToken })); // no account: the signature carries it
  if (result.ok) return submitted(result.request);
  if (result.error === 'expired' || result.error === 'not_signed_in') return signInAgain(st, result.error);
  // The call failed, but the request may exist: its answer can be lost on the way back. So the status is read once
  // before the founder is told it wasn't submitted. A request submitted since the founder first submitted this form
  // is theirs: they see "Request received". An older one is someone else's (row 5, below).
  if (!status && MAY_HAVE_SUBMITTED.includes(result.error)) {
    status = await readStatus(st);
    if (status.ok && theirs(status.request)) return submitted(status.request);
  }
  track('COULDNT_SUBMIT', { reason: COULDNT_SUBMIT[result.error] || 'OTHER' });
  if (ROW_4.includes(result.error)) { // throttled, no answer, or the service is down: nothing was submitted, try again
    st.form = { screen: 'submit_error', level, clientToken, attemptedAt }; // "Try again" is the same request
    save(st);
    return rowResult('submit_error', '4', view(verified.accountId), {
      reason: result.error,
      options: [CHAT.OPTIONS.tryAgain, CHAT.OPTIONS.cancel],
      next: `${ASK}. On "${CHAT.OPTIONS.tryAgain}", run retry; otherwise run cancel.`,
    });
  }
  st.form = null;
  save(st);
  if (result.error === 'update_required') return updateRequired();
  if (result.error === 'not_available') return notAvailable(st);
  if (result.error === 'permission') return missingPermission(st);
  if (result.error === 'already_open') {
    if (!status || !status.ok || !status.request) return couldntCheck(st, status && !status.ok ? status.error : 'other');
    return rowResult('already_open', '5', view(verified.accountId, { request: status.request }), { next: STATUS_NEXT });
  }
  return rowResult('submit_failed', '15', view(verified.accountId), {
    options: [CHAT.OPTIONS.startNew, CHAT.OPTIONS.no],
    next: `Nothing was submitted. ${ASK}. On "${CHAT.OPTIONS.startNew}", run signin and have the founder confirm the account, then run start. On "${CHAT.OPTIONS.no}", stop.`,
  });
}

function cancel(st) {
  if (!st.form) return error('Nothing to cancel.');
  st.form = null;
  save(st);
  return { state: 'cancelled', chat: null, next: 'Nothing was submitted. Say nothing more unless the founder asks.' };
}

async function statusResult(st, result) {
  const accountId = selectedAccount(st).accountId;
  if (!result.request) {
    // Row 5a (chat only).
    track('STATUS_VIEWED', { row: '5a' });
    return {
      state: 'no_request', chat: CHAT.rowChat('5a', view(accountId)).chat, options: [CHAT.OPTIONS.yes, CHAT.OPTIONS.no],
      next: `${ASK}. On "${CHAT.OPTIONS.yes}", run start (if it returns sign_in_first, run signin so the founder confirms the account, then start). On "${CHAT.OPTIONS.no}", stop.`,
    };
  }
  track('STATUS_VIEWED', { row: result.request.row });
  return outcomeResult(st, view(accountId, { request: result.request }));
}

async function status(st) {
  const gate = requireSignIn(st);
  if (gate) return gate;
  const result = await readStatus(st);
  return result.ok ? statusResult(st, result) : statusFailure(st, result.error);
}

const TRANSIENT = Object.freeze(['network', 'throttled', 'unavailable', 'other']);

// The check-back: reads the status every 3 minutes for up to 30 minutes, and finishes as soon as the
// founder-visible status changes to one the extension would alert on (so not row 6 to row 7). The agent
// runs it in the background and shows its chat when it finishes. A read that fails for a moment is
// tried again at the next check.
async function watch() {
  let st = load();
  const gate = requireSignIn(st);
  if (gate) return gate;
  const first = await readStatus(st);
  if (!first.ok) return statusFailure(st, first.error);
  if (!first.request || !first.request.open) return statusResult(st, first);
  const timing = checkBackTiming();
  const from = first.request.row;
  let last = first.request;
  const started = Date.now();
  for (;;) {
    const left = timing.limitMs - (Date.now() - started);
    if (left <= 0) break;
    await new Promise((resolve) => setTimeout(resolve, Math.min(timing.everyMs, left)));
    st = load();
    if (requireSignIn(st)) return { state: 'check_back_stopped', chat: null, next: 'The chosen account changed, so the check stopped. Say nothing. When the founder asks for an update, run signin, then status.' };
    const now = await readStatus(st);
    if (!now.ok && TRANSIENT.includes(now.error)) continue;
    if (!now.ok) return statusFailure(st, now.error);
    if (!now.request) return { state: 'check_back_stopped', chat: null, next: 'The request is no longer found, so the check stopped. Say nothing.' };
    last = now.request;
    if (last.row !== from && FLOW.ALERT_ROWS.includes(last.row)) {
      track('STATUS_VIEWED', { row: last.row });
      return Object.assign(await outcomeResult(st, view(selectedAccount(st).accountId, { request: last })), { changed: true });
    }
  }
  return { state: 'check_back_stopped', chat: CHAT.checkBackStopped(), next: STATUS_NEXT };
}

// The missing-permission help (on yes, the skill follows the fix prompt's steps). It runs the
// fix prompt's first step, STS GetCallerIdentity (what aws sts get-caller-identity calls), through the
// bundled SDK, and says what kind of identity it is.
const FIXES = Object.freeze({
  identity_center: (w, p) => `They sign in through IAM Identity Center with the ${w.permissionSet} permission set, so the fix belongs in that permission set. If this project manages it as infrastructure as code, show the change there; otherwise give them message, to send to whoever manages IAM Identity Center.`,
  role: (w, p) => `They use the IAM role ${w.role}. If this project defines that role as infrastructure as code, show the change that allows ${p}; otherwise give them message, to send to their AWS admin.`,
  iam_user: (w, p) => `They're the IAM user ${w.user}. If this project defines that user or its group as infrastructure as code, show the change that allows ${p}; otherwise give them message, to send to their AWS admin.`,
  root: (w, p) => `They're signed in as the account's root user, which has every IAM permission, so an AWS Organizations policy may be blocking ${p}. Give them message, to send to whoever manages their organization.`,
  unknown: (w, p) => `Work out from the ARN how IAM is managed here. If this project defines that identity as infrastructure as code, show the change that allows ${p}; otherwise give them message, to send to their AWS admin.`,
});
// message is the approved text (lib/copy.js, ADMIN_MESSAGE), filled in by the script: the agent never writes its own.
const MESSAGE_RULE = 'message is the approved text for the founder to send: show it exactly as it is, in a block they can copy, and never write a message of your own or change its words.';
const BLOCKED_MESSAGE_RULE = 'message is the approved text for the founder to send: fill its three bracketed parts and change nothing else, show it in a block they can copy, and never write a message of your own.';

// What each kind of help is for, said to the agent after "The founder said yes to help adding ...". The permissions,
// the policy statement that allows them, the other kinds a sign-in needs to use Bedrock models and the message for
// whoever manages IAM are lib/chat.js's (permissionsFor, policyStatement, otherKinds, adminMessage), so the browser
// chats show the same.
const MARKETPLACE_WHY = "These are AWS Marketplace permissions: with them, the founder's own first call to a model such as Claude subscribes the account, and after that anyone in the account can use it. Someone who already has them can also make that first call once instead.";
const USE_CASE_WHY = "These are the Amazon Bedrock permissions the Claude use case step uses: two to check whether the account still needs Anthropic's use case details, and one to submit them. Someone who already has them can also submit the details once in the Amazon Bedrock console instead. AWS's managed policy AmazonBedrockLimitedAccess includes the two that check and not bedrock:PutUseCaseForModelAccess (as of August 2026), so a sign-in with only that policy can check and can't submit. If the sign-in turns out to have all three already, a policy with an explicit deny (often an organization's service control policy) is blocking Amazon Bedrock: say that whoever manages that policy has to change it.";
const MODEL_CALL_WHY = 'These let the sign-in call models: Converse and InvokeModel need bedrock:InvokeModel, and their streaming forms need bedrock:InvokeModelWithResponseStream. The policy statement covers every model and the account\'s inference profiles; their admin may narrow it to the models they use, or attach AWS\'s managed policy AmazonBedrockLimitedAccess, which allows both. Bedrock\'s error says what refused the call after "because no": an identity-based policy is the usual case, and the fix here applies. If it names a service control policy, a permissions boundary, a session policy or a VPC endpoint policy instead, this help is the wrong one: run call-denied --policy-limit and start again from its chat.';
const HELP_WHY = Object.freeze({ request: '', marketplace: MARKETPLACE_WHY, 'use-case': USE_CASE_WHY, 'model-call': MODEL_CALL_WHY });
const ALSO_FOR = Object.freeze({
  'model-call': 'to call Bedrock models',
  marketplace: "so the account's first call to a model such as Claude can subscribe it in AWS Marketplace",
  'use-case': "only for Claude models earlier than Claude Opus 4.7: to check and submit Anthropic's one-time use case details",
});

// An explicit deny: a policy blocks the call, and an allow never overrides it. The help is finding which policy it
// is and writing the request to whoever manages it.
const EXPLICIT_DENY_HELP = `Bedrock's error says where the deny is: after "with an explicit deny in", it names the kind of policy (an identity-based policy, a service control policy, a resource control policy, a permissions boundary, a session policy or a VPC endpoint policy) and sometimes the policy's ARN. Tell the founder which it is, in plain words. An explicit deny always wins over an allow, so no added permission helps: the fix is a change to that policy by whoever manages it. If this project defines the policy as infrastructure as code, show the change there; otherwise give them message, to send to whoever manages that policy. In message, replace [policy] with what the error says after "with an explicit deny in" (for example "a service control policy", and the policy's ARN if the error gives one), [action] with the action after "is not authorized to perform:", and [resource] with the ARN after "on resource:". A service control policy often limits which Regions an organization may use: if the call went to a Region the organization doesn't allow, say so, and that calling the model in an allowed Region may be the answer, which is the founder's choice. ${NO_WAY_AROUND}`;

// A policy that sets the most a sign-in can do doesn't allow the call, and nothing denies it: the help is the same
// as for an explicit deny, and the change is an allow in that policy.
const POLICY_LIMIT_HELP = `Bedrock's error says which kind of policy doesn't allow the call: after "because no", it names it (a service control policy, a permissions boundary, a session policy or a VPC endpoint policy). Tell the founder which it is, in plain words. That kind of policy sets the most a sign-in can do, so no permission added to the sign-in helps: the fix is to allow the call in that policy, by whoever manages it. If this project defines the policy as infrastructure as code, show the change there; otherwise give them message, to send to whoever manages that policy. In message, replace [policy] with the kind of policy as the error words it after "because no" (for example "service control policy"), [action] with the action after "is not authorized to perform:", and [resource] with the ARN after "on resource:". ${NO_WAY_AROUND}`;

// permission-help: for the request's own permission; --marketplace, --use-case and --model-call for the others;
// --model-call --explicit-deny when a policy blocks the call, and --model-call --policy-limit when one doesn't allow
// it (refused: true or 'limited').
async function permissionHelp(st, kind, refused, named) {
  const gate = named ? null : requireSignIn(st);
  if (gate) return gate;
  const held = named ? null : offerHeld(st, HELP_OFFER[kind]); // the help straight after its offer: the founder wasn't asked
  if (held) return held;
  const account = named || selectedAccount(st);
  const permission = CHAT.permissionsFor(kind).join(', ');
  const id = await SIGNIN.callerIdentity(account.profile);
  if (id.status === 'blocked') return blocked(id.reason);
  if (id.status === 'expired' || id.status === 'none') return Object.assign(notSignedIn(id.status === 'expired', stepFor(id.signIn)), { next: `${SIGN_IN_NEXT} Then run permission-help again.` });
  if (id.status !== 'ok') return error(`${id.command} failed. Run signin, then permission-help again.`);
  const who = SIGNIN.describeIdentity(id.arn);
  const identity = Object.assign({ accountId: id.accountId, arn: id.arn }, who);
  const signedInAs = { who, accountId: id.accountId, arn: id.arn };
  const called = `Called STS GetCallerIdentity (what ${id.command} runs; read-only): the result is in identity.`;
  const rules = 'Only run read-only commands, and never change IAM yourself. The rest of this help is in your own words: only message is approved text.';
  let out;
  const denied = kind === 'use-case' && st.denied && st.denied.accountId === id.accountId ? st.denied : null;
  if (denied && denied.limit) {
    // The skill's own call was refused because a policy that sets the most a sign-in can do doesn't allow it: it read
    // which call, where and which kind of policy, so the message for whoever manages the policy is complete.
    out = {
      state: 'permission_help', chat: null, command: id.command, identity, policyLimit: true,
      blocked: { action: denied.action, policy: denied.policy, resource: denied.resource || null, region: denied.region || null, limit: true },
      message: CHAT.blockedAdminMessage(signedInAs, denied),
      next: `The founder said yes to help with the policy that doesn't allow the skill's call to Amazon Bedrock. ${called} Amazon Bedrock refused ${denied.action} because no ${denied.policy} allows it: tell the founder which kind of policy that is, in plain words. That kind of policy sets the most a sign-in can do, and nothing denies the call, so no permission added to the sign-in helps: the fix is to allow the call in that policy, by whoever manages it. If this project defines the policy as infrastructure as code, show the change there; otherwise give them message, to send to whoever manages that policy. ${NO_WAY_AROUND} ${MESSAGE_RULE} ${rules} Nothing was submitted.`,
    };
  } else if (denied) {
    // The skill's own call was refused with an explicit deny: it read which call, where and in which kind of policy,
    // so the message for whoever manages the policy is complete.
    const where = denied.region ? ` The call went to ${denied.region}: if this is a service control policy that limits which Regions the organization may use, say so, and that the founder can ask which Region is allowed.` : '';
    out = {
      state: 'permission_help', chat: null, command: id.command, identity, explicitDeny: true,
      blocked: { action: denied.action, policy: denied.policy, resource: denied.resource || null, region: denied.region || null },
      message: CHAT.blockedAdminMessage(signedInAs, denied),
      next: `The founder said yes to help with the policy that blocks the skill's call to Amazon Bedrock. ${called} Amazon Bedrock refused ${denied.action} with an explicit deny in ${denied.policy}: tell the founder which kind of policy that is, in plain words. An explicit deny always wins over an allow, so no added permission helps: the fix is a change to that policy by whoever manages it. If this project defines the policy as infrastructure as code, show the change there; otherwise give them message, to send to whoever manages that policy.${where} ${NO_WAY_AROUND} ${MESSAGE_RULE} ${rules} Nothing was submitted.`,
    };
  } else if (kind === 'model-call' && refused === 'limited') {
    out = {
      state: 'permission_help', chat: null, command: id.command, identity, policyLimit: true, message: CHAT.blockedAdminMessage(signedInAs, null, true),
      next: `The founder said yes to help with the policy that doesn't allow their call to Amazon Bedrock. ${called} ${POLICY_LIMIT_HELP} ${BLOCKED_MESSAGE_RULE} ${rules}`,
    };
  } else if (kind === 'model-call' && refused) {
    out = {
      state: 'permission_help', chat: null, command: id.command, identity, explicitDeny: true, message: CHAT.blockedAdminMessage(signedInAs),
      next: `The founder said yes to help with the policy that blocks their call to Amazon Bedrock. ${called} ${EXPLICIT_DENY_HELP} ${BLOCKED_MESSAGE_RULE} ${rules}`,
    };
  } else {
    // The other permissions a sign-in needs to use Bedrock models from here, so the founder can ask for all of them
    // once. Root has every IAM permission, so its message asks about an organization's policy and names no others.
    const also = who.kind === 'root' ? [] : CHAT.otherKinds(kind).map((other) => ({ permissions: CHAT.permissionsFor(other), for: ALSO_FOR[other], policy: CHAT.policyStatement(other, id.accountId) }));
    const others = also.length
      ? " The list in also has the other permissions a sign-in needs to use Bedrock models, with what each is for. Whether this sign-in has them isn't known, so never say they're missing: say which they are, and offer to ask for them in the same message in case they are, so the founder asks once. If the founder wants that, show messageWithOthers in place of message."
      : '';
    out = {
      state: 'permission_help', chat: null, command: id.command, identity, permission, policy: CHAT.policyStatement(kind, id.accountId), message: CHAT.adminMessage(kind, signedInAs),
      next: `The founder said yes to help adding ${permission}.${HELP_WHY[kind] ? ` ${HELP_WHY[kind]}` : ''} ${called} ${FIXES[who.kind](who, permission)} To check for infrastructure as code, look in this project for AWS CDK, CloudFormation, Terraform or similar files, with read-only commands; a change there uses the same actions and resources as policy. ${MESSAGE_RULE}${others} ${rules} Nothing was submitted.`,
    };
    if (also.length) Object.assign(out, { also, messageWithOthers: CHAT.adminMessage(kind, signedInAs, true) });
  }
  return out;
}

// permission-help --named <account ID>: the extension card's fix prompt names the extension's account. The script
// matches it to a signed-in profile itself, as signin --named does, so the agent never chooses an account (in real
// agents, two of five ran select for the founder when it was left to them). When exactly one signed-in
// profile is for that account, the help is for that profile's identity: nothing is selected, and no request is
// started. Otherwise the answer is the sign-in step's, and the help follows once the founder has confirmed an account.
async function permissionHelpNamed(st, named) {
  const found = await signin(st, { named });
  if (found.state === 'confirm_named_account') return permissionHelp(st, 'request', false, found.account);
  if (found.state !== 'error') found.next = `${found.next} The founder asked for help adding a permission: once they've confirmed an account (select), run permission-help.`;
  return found;
}

// The founder's answer to the check-back, missing-permission and first-call offers. A "no" ends the step: the agent
// has nothing approved to add, so it's told not to sum up the request in its own words.
const STOP = 'Stop here. Add no words of your own about the request, the account or what happens next.';
const ANSWERS = Object.freeze({
  'check-back': { yes: 'Run watch in the background now, and add no words of your own.', no: 'Show chat, and say nothing more.' },
  'permission-help': { yes: 'Run permission-help now and follow its next.', no: STOP },
  'first-call': { yes: 'Hand off to the llm-to-bedrock skill to make a first Bedrock call from this project.', no: STOP },
});

function answer(st, question, reply) {
  if (reply === 'yes' && Object.values(HELP_OFFER).includes(question)) {
    const held = offerHeld(st, question); // the offer was only just produced: the founder hasn't answered it
    if (held) return held;
  }
  if (question === 'marketplace' && ['yes', 'no'].includes(reply)) return answerMarketplace(reply);
  if (question === 'use-case-permission' && ['yes', 'no'].includes(reply)) return answerPermissionOffer('--use-case', reply);
  // The help for a blocked call needs --explicit-deny or --policy-limit again: the agent has it from call-denied's next.
  if (question === 'model-call' && ['yes', 'no'].includes(reply)) return answerPermissionOffer('--model-call (with --explicit-deny or --policy-limit if call-denied had it)', reply);
  if (!ANSWERS[question] || !['yes', 'no'].includes(reply)) return error('Use answer check-back|permission-help|first-call|marketplace|use-case-permission|model-call yes|no.');
  if (question === 'check-back') track('CHECK_BACK_ANSWERED', { answer: reply.toUpperCase() });
  if (question === 'permission-help') track('PERMISSION_HELP_ANSWERED', { answer: reply.toUpperCase() });
  if (question === 'first-call' && reply === 'yes') track('NEXT_STEP_TAKEN', { step: 'LLM_TO_BEDROCK' });
  if (question === 'first-call' && st.after) {
    st.after.firstCall = reply; // asked once: a later status shows the outcome without the offer
    save(st);
  }
  const chat = question === 'check-back' && reply === 'no' ? CHAT.checkBackDeclined() : null;
  return { state: 'answered', chat, next: ANSWERS[question][reply] };
}

const USAGE = 'Usage: bedrock_access.js signin | cli | select | start | choose | submit | retry | cancel | status | watch | permission-help | open-support | use-case | payment-method | open-payment | marketplace | call-denied | models | say | answer';

async function main(argv) {
  if (runsAsSandboxAccount()) return sandboxed(); // before anything is read, checked or saved
  const [command, ...rest] = argv;
  const option = (name) => { const i = rest.indexOf(`--${name}`); return i >= 0 ? rest[i + 1] : undefined; };
  const flag = (name) => rest.includes(`--${name}`);
  // The account is always the one the founder's credentials sign in to (STS GetCallerIdentity), and the
  // service checks the same on every signed request. No command takes one.
  if (flag('account') || rest.some((arg) => arg.startsWith('--account='))) {
    return error('No command takes an account: the account is the one the chosen profile signs in to. Use select --profile <name>.');
  }
  const st = load();
  switch (command) {
    case 'signin': {
      const named = (name) => (flag(name) ? option(name) || '' : undefined); // a choice of profile: --profile <name>, --check <name>
      return signin(st, { other: flag('other'), choose: flag('choose'), new: flag('new'), profile: named('profile'), check: named('check'), named: option('named'), entry: option('entry') });
    }
    case 'cli': return flag('accept') || flag('decline') ? cli(st, flag('accept')) : error('Use cli --accept or cli --decline.');
    case 'select': return select(st, option('profile'));
    case 'start': return start(st);
    case 'choose': return choose(st, option('level'));
    case 'submit': return submit(st, 'submit');
    case 'retry': return submit(st, 'retry');
    case 'cancel': return cancel(st);
    case 'status': return status(st);
    case 'watch': return watch();
    case 'permission-help': {
      const kinds = ['marketplace', 'use-case', 'model-call'].filter((name) => flag(name));
      const refusal = [flag('explicit-deny'), flag('policy-limit')].filter(Boolean).length;
      if (kinds.length > 1 || refusal > 1 || (refusal && kinds[0] !== 'model-call') || (flag('named') && kinds.length)) return error('Use permission-help [--named <account ID>], permission-help --marketplace, permission-help --use-case or permission-help --model-call [--explicit-deny | --policy-limit].');
      if (flag('named')) return permissionHelpNamed(st, option('named') || '');
      return permissionHelp(st, kinds[0] || 'request', flag('policy-limit') ? 'limited' : flag('explicit-deny'));
    }
    case 'open-support': return openSupport();
    case 'use-case': return useCase(st, rest, { option: flag('option') ? option('option') || '' : undefined, fromFile: flag('from-file') });
    case 'payment-method': return paymentMethod(st, flag('check'));
    case 'marketplace': return marketplacePermission(st);
    case 'call-denied':
      if (flag('explicit-deny') && flag('policy-limit')) return error('Use call-denied, call-denied --explicit-deny or call-denied --policy-limit.');
      return modelCallDenied(st, flag('policy-limit') ? 'limited' : flag('explicit-deny'));
    case 'models': return cyberModel(rest[0]);
    case 'say': return say(rest[0]);
    case 'open-payment': return openPayment();
    case 'answer': return answer(st, rest[0], rest[1]);
    default: return error(USAGE);
  }
}

function print(out, code) {
  if (stateDir === TMP_DIR && TMP_DIR !== HOME_DIR) out.savedIn = TMP_DIR; // the home folder wasn't writable (often a sandbox)
  process.exitCode = code;
  process.stdout.write(`${JSON.stringify(out, null, 2)}\n`, () => {
    // Nothing a command started (a stalled credential_process, say) may keep it running after its answer.
    setTimeout(() => process.exit(code), 50).unref();
  });
}

if (require.main === module) {
  main(process.argv.slice(2))
    .then((out) => print(out, out.state === 'error' ? 2 : 0))
    .catch((err) => {
      if (err instanceof UsageError) return print(error(err.message), 2);
      return print({ state: 'error', chat: null, error: err.message, next: 'Fix the problem above and run the command again.' }, 1);
    });
}

module.exports = { CHECK_BACK_MS };
