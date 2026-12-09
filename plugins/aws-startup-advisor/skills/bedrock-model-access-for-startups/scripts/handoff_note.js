'use strict';
// The IDE extension's hand-off note. When the AWS Startup Advisor extension hands a request to the coding agent, it
// writes ~/.aws-startup-advisor/bedrock-handoff.json (on Windows, in the user's profile folder), private to the
// founder:
//   { "entry": "for-you" | "prompts" | "alert", "accountId": "<12 digits>", "createdAt": "<ISO 8601>" }
// so the request records where it started. The skill uses it only when it's less than 30 minutes old, not in the
// future, and for the account the founder confirms, then deletes it. A stale, future or malformed note is deleted;
// one for another account is left alone; one that isn't the founder's own private file is ignored. Without a usable
// note, the request counts as from chat. Nothing here logs or returns the note, only the entry point it gives.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const WINDOWS_ACL = require('./windows_acl.js');

const NOTE = path.join('.aws-startup-advisor', 'bedrock-handoff.json');
const MAX_AGE_MS = 30 * 60 * 1000;
const MAX_BYTES = 4096;
const ENTRY_POINTS = Object.freeze(['for-you', 'prompts', 'alert']);
const ISO_TIME = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?(?:Z|[+-]\d{2}:\d{2})$/;

/**
 * Where the extension writes the note: in the home folder (the user's profile folder on Windows), never the project.
 * @returns {string}
 */
function notePath() {
  return path.join(os.homedir(), NOTE);
}

function remove(file) {
  try {
    fs.unlinkSync(file);
  } catch {
    // already gone, or not ours to remove
  }
}

// Only a regular file of the founder's, small, that nobody else can change: by its mode on macOS and Linux, and by
// its access list on Windows (a note whose access list can't be read isn't trusted).
function trusted(file, stat) {
  if (!stat.isFile() || stat.size > MAX_BYTES) return false;
  if (process.platform === 'win32') return WINDOWS_ACL.othersCanWrite(file) === false;
  return (!process.getuid || stat.uid === process.getuid()) && (stat.mode & 0o022) === 0;
}

/**
 * Reads the hand-off note for the account the founder just confirmed, and deletes it once used.
 * @param {string} accountId the confirmed account
 * @param {number} [now]
 * @returns {{entry: string|null, reason: 'used'|'none'|'untrusted'|'malformed'|'stale'|'other_account'}}
 */
function take(accountId, now = Date.now()) {
  const file = notePath();
  let stat;
  try {
    stat = fs.lstatSync(file); // a link is never followed
  } catch {
    return { entry: null, reason: 'none' };
  }
  if (!trusted(file, stat)) return { entry: null, reason: 'untrusted' };
  let note;
  try {
    note = JSON.parse(fs.readFileSync(file, 'utf8').replace(/^\uFEFF/, '')); // without a Windows editor's BOM
  } catch {
    note = null;
  }
  const valid = note && typeof note === 'object' && !Array.isArray(note) && ENTRY_POINTS.includes(note.entry)
    && typeof note.accountId === 'string' && /^\d{12}$/.test(note.accountId) && typeof note.createdAt === 'string' && ISO_TIME.test(note.createdAt);
  const created = valid ? Date.parse(note.createdAt) : NaN;
  if (!valid || Number.isNaN(created)) {
    remove(file);
    return { entry: null, reason: 'malformed' };
  }
  if (created > now || now - created >= MAX_AGE_MS) {
    remove(file);
    return { entry: null, reason: 'stale' };
  }
  if (note.accountId !== accountId) return { entry: null, reason: 'other_account' };
  remove(file);
  return { entry: note.entry, reason: 'used' };
}

module.exports = { take, notePath, MAX_AGE_MS };
