#!/usr/bin/env node
// Record a downloaded Continuum review export in the developer's private review history.
// Usage: node record-grades.mjs <grades.json> [--trace-dir <dir>]
// Validates the export, recomputes its summary, and writes one new owner-only (0600) file to
// <trace-dir>/reviews/<environment-id>/<exportedAt>.json, never replacing an existing entry.
// <trace-dir> defaults to $CONTINUUM_PLUGIN_DATA or ~/.continuum-plugin. No network or AWS access.
import { chmod, lstat, mkdir, readFile, writeFile } from 'node:fs/promises';
import { homedir } from 'node:os';
import { basename, join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

export const ID_RE = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;
// Every pattern check on saved or downloaded JSON goes through this: RegExp.test alone would turn a number
// or an array into text and let it pass.
export const matches = (pattern, value) => typeof value === 'string' && pattern.test(value);
export const isId = value => matches(ID_RE, value);
export const VERDICTS = ['real', 'false_positive', 'cant_tell'];
export const SEVERITIES = ['C', 'H', 'M', 'L'];
export const PATCH_ANSWERS = ['fixes', 'does_not_fix', 'no_patch'];
export const STATES = ['open', 'probably_fixed', 'needs_review', 'mitigated', 'ruled_out'];
export const CONTINUUM_SEVERITIES = ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW'];
const SEVERITY_LETTER = { CRITICAL: 'C', HIGH: 'H', MEDIUM: 'M', LOW: 'L' };
const SEVERITY_RANK = { C: 4, H: 3, M: 2, L: 1 };
const MAX_TEXT = 4000;
const MAX_GRADES = 5000;
const MAX_PATCH_COMMENTS = 200;
export const PATCH_SIDES = ['old', 'new'];
export const MAX_EXPORT_BYTES = 8 * 1024 * 1024;

export function defaultTraceDir(env = process.env) {
  return env.CONTINUUM_PLUGIN_DATA || join(homedir(), '.continuum-plugin');
}

const isText = (value, max = MAX_TEXT) => typeof value === 'string' && value.length <= max;
const isUtc = value => typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?Z$/.test(value) && !Number.isNaN(Date.parse(value));

// Validate one grade. Returns the grade with only known fields, or throws naming the issue.
export function validateGrade(grade, where = 'grade') {
  const fail = message => { throw new Error(`${where}: ${message}`); };
  if (!grade || typeof grade !== 'object' || Array.isArray(grade)) fail('must be an object');
  if (!isId(grade.issueId)) fail('issueId is missing or malformed');
  if (!Array.isArray(grade.findingIds) || grade.findingIds.length > 1000 || !grade.findingIds.every(isId)) fail('findingIds must be a list of finding IDs');
  if (!STATES.includes(grade.continuumState)) fail(`continuumState must be one of ${STATES.join(', ')}`);
  if (grade.continuumSeverity !== null && !CONTINUUM_SEVERITIES.includes(grade.continuumSeverity)) fail('continuumSeverity is not a Continuum severity');
  if (typeof grade.patchShown !== 'boolean') fail('patchShown must be true or false');
  if (grade.verdict !== null && !VERDICTS.includes(grade.verdict)) fail(`verdict must be null or one of ${VERDICTS.join(', ')}`);
  if (grade.severity !== null && !SEVERITIES.includes(grade.severity)) fail('severity must be null or C, H, M or L');
  if (grade.patch !== null && !PATCH_ANSWERS.includes(grade.patch)) fail(`patch must be null or one of ${PATCH_ANSWERS.join(', ')}`);
  if (!isText(grade.falsePositiveReason)) fail(`falsePositiveReason must be text of at most ${MAX_TEXT} characters`);
  if (!isText(grade.note)) fail(`note must be text of at most ${MAX_TEXT} characters`);
  if (grade.verdict === 'false_positive' && (grade.severity !== null || grade.patch !== null)) fail('a false positive carries no severity or patch answer');
  if (grade.verdict !== 'false_positive' && grade.falsePositiveReason !== '') fail('only a false positive carries a reason');
  if (grade.patch === 'no_patch' && grade.patchShown) fail('"no_patch" contradicts a shown patch');
  if ((grade.patch === 'fixes' || grade.patch === 'does_not_fix') && !grade.patchShown) fail('a patch answer needs a shown patch');
  const patchComments = grade.patchComments ?? [];
  if (!Array.isArray(patchComments) || patchComments.length > MAX_PATCH_COMMENTS) fail(`patchComments must be a list of at most ${MAX_PATCH_COMMENTS} comments`);
  if (patchComments.length && (!grade.patchShown || grade.verdict === 'false_positive')) fail('patch comments need a shown patch and an issue not marked false positive');
  const comments = patchComments.map((c, i) => {
    const at = `patchComments[${i}]`;
    if (!c || typeof c !== 'object') fail(`${at} must be an object`);
    if (!isText(c.file, 1024) || !c.file) fail(`${at}.file must name the patched file`);
    if (!Number.isInteger(c.line) || c.line < 1) fail(`${at}.line must be a positive line number`);
    if (!PATCH_SIDES.includes(c.side)) fail(`${at}.side must be old or new`);
    if (!isText(c.code, 500)) fail(`${at}.code must be text of at most 500 characters`);
    if (!isText(c.text) || !c.text.trim()) fail(`${at}.text must be a non-empty comment of at most ${MAX_TEXT} characters`);
    return { file: c.file, line: c.line, side: c.side, code: c.code, text: c.text };
  });
  const { issueId, findingIds, continuumState, continuumSeverity, patchShown, verdict, severity, patch, falsePositiveReason, note } = grade;
  return { issueId, findingIds, continuumState, continuumSeverity, patchShown, verdict, severity, patch, falsePositiveReason, note, patchComments: comments };
}

// The scorecard summary. Severity and patch counts cover issues graded real.
// Mirrors summarize() in assets/review-page.html; a parity test keeps them equal.
export function summarizeGrades(grades) {
  const s = { total: grades.length, graded: 0, ungraded: 0, real: 0, falsePositive: 0, cantTell: 0,
    severityAgreed: 0, severityHigher: 0, severityLower: 0, patchesShown: 0, patchesFix: 0, patchesDoNotFix: 0, patchComments: 0 };
  for (const g of grades) {
    s.patchComments += (g.patchComments || []).length;
    if (!g.verdict) { s.ungraded++; continue; }
    s.graded++;
    if (g.verdict === 'false_positive') { s.falsePositive++; continue; }
    if (g.verdict === 'cant_tell') { s.cantTell++; continue; }
    s.real++;
    const theirs = SEVERITY_LETTER[g.continuumSeverity];
    if (g.severity && theirs) {
      if (g.severity === theirs) s.severityAgreed++;
      else if (SEVERITY_RANK[g.severity] > SEVERITY_RANK[theirs]) s.severityHigher++;
      else s.severityLower++;
    }
    if (g.patchShown) {
      s.patchesShown++;
      if (g.patch === 'fixes') s.patchesFix++;
      if (g.patch === 'does_not_fix') s.patchesDoNotFix++;
    }
  }
  return s;
}

// Validate a whole export. Unknown top-level fields are dropped; the summary is recomputed.
export function validateExport(input) {
  const fail = message => { throw new Error(message); };
  if (!input || typeof input !== 'object' || Array.isArray(input)) fail('The grades file must contain a JSON object.');
  if (input.schemaVersion !== 1) fail('Unsupported grades file: schemaVersion must be 1.');
  if (!isId(input.environmentId)) fail('environmentId is missing or malformed.');
  if (!matches(/^[a-f0-9]{64}$/, input.issueSetHash)) fail('issueSetHash must be 64 lowercase hex characters.');
  if (!isUtc(input.exportedAt)) fail('exportedAt must be a UTC timestamp such as 2026-12-17T21:30:05.123Z.');
  if (!isUtc(input.bakedAt)) fail('bakedAt must be a UTC timestamp.');
  if (!Array.isArray(input.scanRunIds) || input.scanRunIds.length > 1000 || !input.scanRunIds.every(isId)) fail('scanRunIds must be a list of scan run IDs.');
  if (!Array.isArray(input.grades) || input.grades.length > MAX_GRADES) fail(`grades must be a list of at most ${MAX_GRADES} entries.`);
  const seen = new Set();
  const grades = input.grades.map((grade, i) => {
    const clean = validateGrade(grade, `grades[${i}]`);
    if (seen.has(clean.issueId)) fail(`grades[${i}]: issue ${clean.issueId} appears twice.`);
    seen.add(clean.issueId);
    return clean;
  });
  const summary = summarizeGrades(grades);
  const warnings = [];
  if (input.summary && JSON.stringify(input.summary) !== JSON.stringify(summary)) warnings.push('The summary in the file did not match its grades; the recomputed summary was recorded.');
  const { environmentId, issueSetHash, exportedAt, bakedAt, scanRunIds } = input;
  return { entry: { schemaVersion: 1, environmentId, scanRunIds, bakedAt, exportedAt, issueSetHash, grades, summary }, warnings };
}

async function refuseSymlink(path) {
  const info = await lstat(path).catch(error => { if (error.code === 'ENOENT') return null; throw error; });
  if (info && info.isSymbolicLink()) throw new Error(`Refusing to use ${path}: it is a symbolic link.`);
  if (info && !info.isDirectory()) throw new Error(`Refusing to use ${path}: it is not a directory.`);
}

export function entryFileName(exportedAt) {
  return exportedAt.replace(/:/g, '-').replace(/\./g, '-') + '.json';
}

export async function recordGrades(gradesPath, traceDir, now = new Date()) {
  const info = await lstat(gradesPath);
  if (!info.isFile()) throw new Error(`${gradesPath} is not a regular file.`);
  if (info.size > MAX_EXPORT_BYTES) throw new Error(`${gradesPath} is larger than ${MAX_EXPORT_BYTES} bytes.`);
  let parsed;
  try { parsed = JSON.parse(await readFile(gradesPath, 'utf8')); } catch { throw new Error(`${gradesPath} is not valid JSON.`); }
  const { entry, warnings } = validateExport(parsed);
  const root = resolve(traceDir);
  const reviews = join(root, 'reviews');
  const dir = join(reviews, entry.environmentId);
  // The data root may be nested under folders that do not exist yet; the review folders are created one level each.
  await refuseSymlink(root);
  await mkdir(root, { recursive: true, mode: 0o700 });
  for (const path of [reviews, dir]) {
    await refuseSymlink(path);
    await mkdir(path, { mode: 0o700 }).catch(error => { if (error.code !== 'EEXIST') throw error; });
  }
  // mkdir sets the mode only on a folder it creates. The two review folders belong to this script, so they are
  // made private even if they already existed; the data root may be a folder the developer chose and is left as is.
  for (const path of [reviews, dir]) await chmod(path, 0o700);
  const target = join(dir, entryFileName(entry.exportedAt));
  const record = { ...entry, recordedAt: now.toISOString(), sourceFile: basename(gradesPath) };
  // 'wx' fails if anything exists at the path, including a symlink: entries are append-only.
  try { await writeFile(target, JSON.stringify(record, null, 2) + '\n', { mode: 0o600, flag: 'wx' }); }
  catch (error) { if (error.code === 'EEXIST') throw new Error(`An entry for this export already exists: ${target}`); throw error; }
  return { target, record, warnings };
}

export function describe(summary) {
  const pct = (n, d) => d ? `${n} of ${d} (${Math.round(100 * n / d)}%)` : 'none';
  return [
    `Graded: ${pct(summary.graded, summary.total)}`,
    `Real: ${summary.real} · False positive: ${summary.falsePositive} · Can't tell yet: ${summary.cantTell}`,
    `Kept Continuum's severity: ${pct(summary.severityAgreed, summary.real)} (more severe ${summary.severityHigher}, less severe ${summary.severityLower})`,
    `Patches that would fix it: ${pct(summary.patchesFix, summary.patchesShown)}`
  ];
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    const args = process.argv.slice(2);
    let traceDir = defaultTraceDir();
    const positional = [];
    for (let i = 0; i < args.length; i++) {
      if (args[i] === '--trace-dir' && args[i + 1]) traceDir = args[++i];
      else if (args[i].startsWith('-')) throw new Error(`Unknown option ${args[i]}`);
      else positional.push(args[i]);
    }
    if (positional.length !== 1) throw new Error('usage: record-grades.mjs <grades.json> [--trace-dir <dir>]');
    const { target, record, warnings } = await recordGrades(positional[0], traceDir);
    for (const warning of warnings) console.error('warning: ' + warning);
    console.log(`Recorded ${record.environmentId} grades exported ${record.exportedAt}`);
    for (const line of describe(record.summary)) console.log(line);
    console.log(`Trace entry: ${target}`);
  } catch (error) { console.error('error: ' + error.message); process.exitCode = 1; }
}
