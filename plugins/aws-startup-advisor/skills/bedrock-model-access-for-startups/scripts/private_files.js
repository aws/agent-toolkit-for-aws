'use strict';
// The skill's local files are private to the founder: its state folder is 0700 and every file it writes there
// (the saved state, its temporary write file, the answer file and the usage-data file) is 0600, whatever the umask,
// including a folder or file an older version created with the default modes. Windows has no such modes: there the
// folder's access list is the founder's, SYSTEM's and Administrators' only, and everything in it inherits that
// (windows_acl.js), including files an older version left there.
const fs = require('node:fs');
const WINDOWS_ACL = require('./windows_acl.js');

const PRIVATE = process.platform !== 'win32';
const DIR_MODE = 0o700;
const FILE_MODE = 0o600;

/**
 * Creates the folder if it's missing, and makes it private. Throws if it can't, for example when the folder
 * belongs to another user, so that the caller doesn't use it.
 * @param {string} dir
 */
function privateDir(dir) {
  if (!PRIVATE) {
    fs.mkdirSync(dir, { recursive: true });
    WINDOWS_ACL.makePrivate(dir);
    return;
  }
  fs.mkdirSync(dir, { recursive: true, mode: DIR_MODE });
  // The folder must be the founder's own: in the shared temporary folder, a path another user made first (a folder,
  // or a link to one of the founder's) is never used or changed.
  const mine = (s) => !process.getuid || s.uid === process.getuid();
  if (!mine(fs.lstatSync(dir)) || !mine(fs.statSync(dir)) || !fs.statSync(dir).isDirectory()) throw new Error(`${dir} isn't the founder's own folder.`);
  fs.chmodSync(dir, DIR_MODE);
}

/**
 * Writes or appends text to a file only the founder can read.
 * @param {string} file
 * @param {string} text
 * @param {'w'|'a'} [flag] 'w' replaces the file's contents, 'a' appends
 */
function writePrivate(file, text, flag = 'w') {
  if (!PRIVATE) {
    fs.writeFileSync(file, text, { flag });
    return;
  }
  const fd = fs.openSync(file, flag, FILE_MODE);
  try {
    fs.fchmodSync(fd, FILE_MODE); // before writing: an existing file keeps its old mode otherwise
    fs.writeFileSync(fd, text);
  } finally {
    fs.closeSync(fd);
  }
}

module.exports = { PRIVATE, DIR_MODE, FILE_MODE, privateDir, writePrivate };
