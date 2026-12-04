'use strict';
// Usage-data events for the skill, under the AWS Startup Advisor plugin's consent rules
// (scripts/telemetry: consent/record.py and metric_emission/client.py):
// - The only consent record is ~/.aws-startup-advisor/plugin-telemetry.json. An event is built only when
//   its consentStatus is ACCEPTED with a valid installId; a missing, unreadable or invalid record, or
//   OPT_OUT, means nothing is built. The skill never asks for consent and never writes the record.
// - Events carry only fixed values: never account IDs, profile names, ARNs or credentials. An event with
//   any other field or value is dropped.
// - Recording never fails a command.
// Nothing is sent or written yet: PluginTelemetryEvent has no bedrockModelAccess member, and the usage-data
// notice does not list these events. sendToService() is where the send goes once both exist.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { log } = require('./log.js');

const CONSENT_FILE = path.join('.aws-startup-advisor', 'plugin-telemetry.json');
const UUID = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
// client.py's host markers, in its order: the first one set wins; an unknown host is OTHER.
const HOST_MARKERS = Object.freeze([
  ['CURSOR_VERSION', 'CURSOR'], ['CURSOR_PROJECT_DIR', 'CURSOR'], ['CURSOR_TRACE_ID', 'CURSOR'], ['CODEX_SANDBOX', 'CODEX'],
  ['KIRO_IDE', 'KIRO'], ['CURSOR_AGENT', 'CURSOR'], ['CLAUDECODE', 'CLAUDE_CODE'], ['CLAUDE_CODE_ENTRYPOINT', 'CLAUDE_CODE'],
]);

const ANSWER = Object.freeze(['YES', 'NO']);
const LEVEL = Object.freeze(['ALL', 'STANDARD']);
// Where the request started: the extension's For you card, Prompts item or Explore Bedrock
// alert (handed off to chat), or chat itself.
const ENTRY_POINT = Object.freeze(['FOR_YOU', 'PROMPTS', 'ALERT', 'CHAT']);
const ROWS = Object.freeze(['1', '1a', '1b', '1c', '1d', '1e', '1f', '2', '4', '5', '5a', '6', '7', '8', '9', '10', '11', '12', '13', '14', '15']);
// The defined events, the fields each one has, and every value a field may take.
const EVENTS = Object.freeze({
  REQUEST_STARTED: { name: 'Request started', fields: { entryPoint: ENTRY_POINT } },
  SIGN_IN_CHECKED: {
    name: 'Sign-in checked',
    fields: { result: ['SIGNED_IN', 'NOT_SIGNED_IN', 'EXPIRED', 'AWS_CLI_NEEDED', 'COULDNT_CHECK'], accountCount: ['1', '2_TO_5', '6_OR_MORE'] },
    optional: ['accountCount'],
  },
  LEVEL_CHOSEN: { name: 'Level chosen', fields: { level: LEVEL } },
  SUBMITTED: { name: 'Submitted', fields: { level: LEVEL, entryPoint: ENTRY_POINT } },
  COULDNT_SUBMIT: { name: "Couldn't submit", fields: { reason: ['MISSING_PERMISSION', 'THROTTLED', 'ALREADY_OPEN', 'NETWORK', 'OTHER'] } },
  STATUS_VIEWED: { name: 'Status viewed', fields: { row: ROWS } },
  CHECK_BACK_ANSWERED: { name: 'Check-back answered', fields: { answer: ANSWER } },
  PERMISSION_HELP_ANSWERED: { name: 'Permission help answered', fields: { answer: ANSWER } },
  // After approval: the hand-off to llm-to-bedrock, or the Claude use case submitted or skipped (never the answers).
  NEXT_STEP_TAKEN: { name: 'Next step taken', fields: { step: ['LLM_TO_BEDROCK', 'CLAUDE_USE_CASE_SUBMITTED', 'CLAUDE_USE_CASE_SKIPPED'] } },
});

/**
 * The account-count bucket: 1, 2 to 5, or 6 or more.
 * @param {number} n accounts found (at least 1)
 * @returns {string}
 */
function accountBucket(n) {
  if (n <= 1) return '1';
  return n <= 5 ? '2_TO_5' : '6_OR_MORE';
}

/**
 * The consent record, read the way record.py reads it: fail closed.
 * @returns {{installId: string}|null} null unless consentStatus is ACCEPTED with a valid installId
 */
function acceptedConsent() {
  try {
    const raw = fs.readFileSync(path.join(os.homedir(), CONSENT_FILE), 'utf8').replace(/^\uFEFF/, ''); // a Windows editor's BOM
    const record = JSON.parse(raw);
    if (!record || typeof record !== 'object' || Array.isArray(record)) return null;
    if (record.consentStatus !== 'ACCEPTED' || typeof record.installId !== 'string' || !UUID.test(record.installId)) return null;
    return { installId: record.installId };
  } catch {
    return null;
  }
}

function source() {
  const hit = HOST_MARKERS.find(([name]) => (process.env[name] || '').trim());
  return hit ? hit[1] : 'OTHER';
}

// The plugin's version, when the skill is installed inside the AWS Startup Advisor plugin
// (<plugin>/skills/bedrock-model-access-for-startups/scripts); null otherwise, and then nothing may be sent.
function pluginVersion(scriptsDir = __dirname) {
  const skillDir = path.dirname(scriptsDir);
  if (path.basename(path.dirname(skillDir)) !== 'skills') return null;
  const root = path.dirname(path.dirname(skillDir));
  for (const manifest of [path.join(root, '.claude-plugin', 'plugin.json'), path.join(root, '.cursor-plugin', 'plugin.json'), path.join(root, 'plugin.json')]) {
    try {
      const version = JSON.parse(fs.readFileSync(manifest, 'utf8')).version;
      if (typeof version === 'string' && version.trim()) return version.trim();
    } catch {
      // no manifest here: try the next
    }
  }
  return null;
}

// The event object, or null when anything in it isn't one of the defined events and values.
function eventObject(type, fields) {
  const spec = EVENTS[type];
  if (!spec) return null;
  const given = Object.keys(fields || {});
  if (given.some((key) => !spec.fields[key])) return null;
  const event = { eventName: type };
  for (const [key, allowed] of Object.entries(spec.fields)) {
    if (fields[key] === undefined && (spec.optional || []).includes(key)) continue;
    if (!allowed.includes(fields[key])) return null;
    event[key] = fields[key];
  }
  return event;
}

/**
 * The send, once PluginTelemetryEvent has a bedrockModelAccess member and the usage-data notice lists these
 * events: POST the payload the way client.py's post_event does (consent re-checked, a 3-second timeout, fire
 * and forget, never failing the command), and only when installId and pluginVersion are both set.
 * @param {object} _payload
 * @returns {boolean} whether the service accepted it
 */
function sendToService(_payload) {
  return false;
}

/**
 * Builds one usage-data event, if the founder accepted usage data, and hands it to sendToService. Never throws.
 * @param {string} type one of EVENTS' keys
 * @param {object} [fields] the event's fields, from its EVENTS entry
 * @returns {boolean} whether the event was sent
 */
function record(type, fields = {}) {
  try {
    const consent = acceptedConsent();
    if (!consent) return false;
    const event = eventObject(type, fields);
    if (!event) {
      log('debug', 'telemetry.dropped', { eventName: String(type) });
      return false;
    }
    return sendToService({ installId: consent.installId, source: source(), pluginVersion: pluginVersion(), occurredAt: Date.now(), pluginTelemetryEvent: { bedrockModelAccess: event } });
  } catch {
    return false;
  }
}

module.exports = { EVENTS, record, accountBucket, acceptedConsent, pluginVersion, sendToService };
