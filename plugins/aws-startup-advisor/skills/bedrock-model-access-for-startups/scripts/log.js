'use strict';
// Diagnostic logs for the skill's scripts: one JSON object per line on stderr, so stdout stays a single
// JSON result for the agent. Errors are always logged; debug lines only with BEDROCK_DEBUG=1. Callers
// pass only safe fields (states, operation names, HTTP statuses, error types, request IDs), never
// credentials, and anything that looks like an AWS access key ID is redacted as a last guard.

const ACCESS_KEY = /\b(?:AKIA|ASIA|AROA|AIDA)[A-Z0-9]{8,}\b/g;

/**
 * Replaces anything shaped like an AWS access key ID with [redacted].
 * @param {string} text
 * @returns {string}
 */
function redactKeys(text) {
  return String(text).replace(ACCESS_KEY, '[redacted]');
}

function debugOn() {
  return process.env.BEDROCK_DEBUG === '1';
}

/**
 * Writes one log line to stderr. Never throws.
 * @param {'error'|'debug'} level debug lines appear only with BEDROCK_DEBUG=1
 * @param {string} event what happened, such as "signin.check"
 * @param {object} [fields] safe values only
 */
function log(level, event, fields) {
  if (level === 'debug' && !debugOn()) return;
  try {
    process.stderr.write(`${redactKeys(JSON.stringify(Object.assign({ level, event }, fields)))}\n`);
  } catch {
    // a closed stderr must never fail a command
  }
}

module.exports = { log, debugOn, redactKeys };
