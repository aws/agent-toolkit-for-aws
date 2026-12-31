'use strict';
// Windows has no file modes, so the skill keeps its files private with the folder's access list: full control for
// the founder, SYSTEM and Administrators only, inherited by everything in the folder, and nothing inherited from the
// folder above (a folder outside the profile folder otherwise inherits access for every signed-in user). It runs
// Windows' own whoami.exe and icacls.exe from System32, by full path, and reads access lists in SDDL, which doesn't
// change with the system's language.
const fs = require('node:fs');
const os = require('node:os');
const path = require('node:path');
const { spawnSync } = require('node:child_process');

const SYSTEM = 'S-1-5-18';
const ADMINISTRATORS = 'S-1-5-32-544';
const BROAD = Object.freeze(['S-1-1-0', 'S-1-5-11', 'S-1-5-32-545']); // Everyone, Authenticated Users, Users
// SDDL's short names for the accounts an access list can name.
const SHORT = Object.freeze({ SY: SYSTEM, BA: ADMINISTRATORS, WD: 'S-1-1-0', AU: 'S-1-5-11', BU: 'S-1-5-32-545', CO: 'S-1-3-0', OW: 'S-1-3-4', IU: 'S-1-5-4', NU: 'S-1-5-2', AN: 'S-1-5-7', BG: 'S-1-5-32-546', PU: 'S-1-5-32-547', LS: 'S-1-5-19', NS: 'S-1-5-20' });
// Rights that let someone change a file or its access: SDDL's letters, and the same bits as a hex mask.
const WRITE_LETTERS = Object.freeze(['GA', 'GW', 'FA', 'FW', 'WD', 'WO', 'SD', 'DC', 'WP', 'CC']);
const WRITE_BITS = 0x2 | 0x4 | 0x10 | 0x100 | 0x10000 | 0x40000 | 0x80000 | 0x10000000 | 0x40000000; // write data, append, write attributes and extended attributes, delete, change access or owner, generic all or write
const RUN = Object.freeze({ encoding: 'utf8', windowsHide: true, timeout: 10000 });

function system32(exe) {
  return path.join(process.env.SystemRoot || process.env.windir || 'C:\\Windows', 'System32', exe);
}

let founder; // the founder's SID, looked up once per run
/**
 * The founder's account SID, from whoami.exe; null when it can't run (for example, in a sandbox).
 * @returns {string|null}
 */
function userSid() {
  if (founder === undefined) {
    const r = spawnSync(system32('whoami.exe'), ['/user', '/fo', 'csv', '/nh'], RUN);
    const m = !r.error && r.status === 0 && /"(S-1-[\d-]+)"\s*$/m.exec(r.stdout || '');
    founder = m ? m[1] : null;
  }
  return founder;
}

/**
 * Whether a process runs as a Windows account other than the one whose profile and environment it was given. An
 * agent's sandbox can do that: Codex's runs commands as its own sandbox accounts, which have no profile
 * (os.userInfo() fails there), while USERNAME and USERPROFILE still name the founder. Pure, so it's tested on every
 * system.
 * @param {{userInfoFails: boolean, name: string|null, envName: string|undefined}} facts name is os.userInfo()'s
 * @returns {boolean} false when it can't be told
 */
function isOtherAccount({ userInfoFails, name, envName }) {
  if (userInfoFails) return true; // an account with no profile of its own
  if (!name || !envName) return false;
  return name.toLowerCase() !== envName.toLowerCase();
}

/**
 * Whether this process runs as another Windows account than the founder's (see isOtherAccount). Such an account can't
 * use the founder's home folder or see their AWS sign-ins. Always false on macOS and Linux, where a sandbox runs
 * commands as the founder.
 * @returns {boolean}
 */
function otherAccount() {
  if (process.platform !== 'win32') return false;
  let name = null;
  let userInfoFails = false;
  try {
    name = os.userInfo().username;
  } catch {
    userInfoFails = true;
  }
  return isOtherAccount({ userInfoFails, name, envName: process.env.USERNAME });
}

/**
 * Makes a folder private to the founder (with SYSTEM and Administrators), and everything in it, through inheritance.
 * When Windows' tools can't run here, the folder keeps the access it inherits (the profile folder's, by default).
 * @param {string} dir an existing folder
 * @throws {Error} when icacls refuses, for example for a folder that isn't the founder's
 */
function makePrivate(dir) {
  const sid = userSid();
  if (!sid) return;
  const grants = [sid, SYSTEM, ADMINISTRATORS].map((s) => `*${s}:(OI)(CI)F`);
  const r = spawnSync(system32('icacls.exe'), [dir, '/inheritance:r', '/grant:r', ...grants, '/remove:g', ...BROAD.map((s) => `*${s}`), '/Q'], RUN);
  if (r.error) return;
  if (r.status !== 0) throw new Error(`Couldn't make ${dir} private.`);
}

/**
 * The allow entries of a file's or folder's access list, from its SDDL: [{ sid, rights }].
 * @param {string} sddl for example D:PAI(A;OICI;FA;;;SY)(A;ID;0x1301bf;;;AU)
 * @returns {{sid: string, rights: string}[]}
 */
function allowEntries(sddl) {
  const dacl = /D:[A-Z]*((?:\([^)]*\))*)/.exec(sddl || '');
  if (!dacl) return [];
  return [...dacl[1].matchAll(/\(([^)]*)\)/g)]
    .map((m) => m[1].split(';'))
    .filter((f) => f[0] === 'A' && f.length >= 6)
    .map((f) => ({ sid: SHORT[f[5]] || f[5], rights: f[2] }));
}

function canWrite(rights) {
  if (/^0x[0-9a-f]+$/i.test(rights)) return (parseInt(rights, 16) & WRITE_BITS) !== 0;
  for (let i = 0; i < rights.length; i += 2) if (WRITE_LETTERS.includes(rights.slice(i, i + 2))) return true;
  return false;
}

/**
 * A file's or folder's access list in SDDL, through icacls /save; null when it can't be read.
 * @param {string} file
 * @returns {string|null}
 */
function sddlOf(file) {
  const out = path.join(os.tmpdir(), `.acl-${process.pid}-${Date.now()}.txt`);
  try {
    const r = spawnSync(system32('icacls.exe'), [file, '/save', out, '/Q'], RUN);
    if (r.error || r.status !== 0) return null;
    return fs.readFileSync(out).toString('utf16le');
  } catch {
    return null;
  } finally {
    try {
      fs.unlinkSync(out);
    } catch {
      // nothing saved
    }
  }
}

/**
 * Whether anyone but the founder, SYSTEM and Administrators can change the file: true, false, or null when it can't be
 * told (Windows' tools can't run here).
 * @param {string} file
 * @returns {boolean|null}
 */
function othersCanWrite(file) {
  const sid = userSid();
  const sddl = sid && sddlOf(file);
  if (!sddl) return null;
  const trusted = new Set([sid, SYSTEM, ADMINISTRATORS]);
  return allowEntries(sddl).some((e) => !trusted.has(e.sid) && canWrite(e.rights));
}

/**
 * The SID of a file's owner, from PowerShell's Get-Acl (icacls doesn't give the owner). The path goes in through
 * the environment, never the command text.
 * @param {string} file
 * @returns {string|null|undefined} null when Windows names no owner for it; undefined when PowerShell can't be
 *   started here
 */
function ownerSid(file) {
  const powershell = path.join(process.env.SystemRoot || process.env.windir || 'C:\\Windows', 'System32', 'WindowsPowerShell', 'v1.0', 'powershell.exe');
  const command = '(Get-Acl -LiteralPath $env:BEDROCK_ACCESS_OWNER_OF).GetOwner([System.Security.Principal.SecurityIdentifier]).Value';
  const r = spawnSync(powershell, ['-NoProfile', '-NonInteractive', '-Command', command], Object.assign({}, RUN, { env: Object.assign({}, process.env, { BEDROCK_ACCESS_OWNER_OF: file }) }));
  if (r.error) return undefined;
  const m = r.status === 0 && /^(S-1-[\d-]+)\s*$/m.exec(r.stdout || '');
  return m ? m[1] : null;
}

/**
 * Whether a file's owner is the founder, or Windows itself: an elevated founder's new files belong to
 * Administrators. Pure, so it's tested on every system.
 * @param {string|null} owner the owner's SID
 * @param {string} me the founder's SID
 * @returns {boolean}
 */
function trustedOwner(owner, me) {
  return !!owner && (owner === me || owner === SYSTEM || owner === ADMINISTRATORS);
}

/**
 * Whether a file in a folder other accounts can reach is the founder's own: nobody else can change it, and nobody
 * else owns it (an owner can always give themselves access again). For the state in the temporary folder, where
 * Codex's Windows sandbox lets its own accounts write.
 * @param {string} file
 * @returns {boolean} true when it can't be told because Windows' tools can't run here, as some sandboxes have it:
 *   nothing was checked there before either
 */
function foundersOwn(file) {
  const me = userSid();
  if (!me) return true;
  if (othersCanWrite(file) !== false) return false; // someone else can change it, or its access list can't be read
  const owner = ownerSid(file);
  return owner === undefined || trustedOwner(owner, me); // no PowerShell here: the access list is all there is
}

module.exports = { SYSTEM, ADMINISTRATORS, userSid, makePrivate, allowEntries, canWrite, sddlOf, othersCanWrite, isOtherAccount, otherAccount, ownerSid, trustedOwner, foundersOwn };
