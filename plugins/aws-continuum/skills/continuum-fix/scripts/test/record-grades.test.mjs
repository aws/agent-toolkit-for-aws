import test from 'node:test';
import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { lstat, mkdir, mkdtemp, readdir, readFile, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { entryFileName, recordGrades, summarizeGrades, validateExport, validateGrade } from '../record-grades.mjs';

const script = fileURLToPath(new URL('../record-grades.mjs', import.meta.url));
const run = promisify(execFile);

const grade = (over = {}) => ({ issueId: 'iss-1', findingIds: ['fnd-1'], continuumState: 'open', continuumSeverity: 'HIGH', patchShown: true,
  verdict: 'real', severity: 'H', patch: 'fixes', falsePositiveReason: '', note: '', patchComments: [], ...over });
const exported = (over = {}) => ({ schemaVersion: 1, environmentId: 'env-1', scanRunIds: ['scan-1'], bakedAt: '2026-12-17T10:00:00.000Z',
  exportedAt: '2026-12-17T11:22:33.444Z', issueSetHash: 'a'.repeat(64), grades: [grade()], ...over });

test('a valid export is kept field for field and its summary is recomputed', () => {
  const { entry, warnings } = validateExport({ ...exported(), extra: 'dropped', summary: { total: 99 } });
  assert.equal(entry.extra, undefined);
  assert.deepEqual(entry.grades, [grade()]);
  assert.equal(entry.summary.total, 1);
  assert.equal(entry.summary.patchesFix, 1);
  assert.equal(warnings.length, 1);
});

test('the summary counts severity direction and patches only for issues graded real', () => {
  const s = summarizeGrades([
    grade({ issueId: 'a', severity: 'C' }),
    grade({ issueId: 'b', severity: 'M', patch: 'does_not_fix' }),
    grade({ issueId: 'c', severity: 'H', patchShown: false, patch: 'no_patch' }),
    grade({ issueId: 'd', verdict: 'false_positive', severity: null, patch: null, falsePositiveReason: 'test data' }),
    grade({ issueId: 'e', verdict: 'cant_tell' }),
    grade({ issueId: 'f', verdict: null, severity: null, patch: null })
  ]);
  assert.deepEqual(s, { total: 6, graded: 5, ungraded: 1, real: 3, falsePositive: 1, cantTell: 1,
    severityAgreed: 1, severityHigher: 1, severityLower: 1, patchesShown: 2, patchesFix: 1, patchesDoNotFix: 1, patchComments: 0 });
});

test('inconsistent or malformed grades are rejected with the reason', () => {
  const cases = [
    [grade({ verdict: 'false_positive', severity: 'H', patch: null }), /no severity or patch/],
    [grade({ falsePositiveReason: 'why' }), /only a false positive/],
    [grade({ patch: 'no_patch' }), /contradicts a shown patch/],
    [grade({ patchShown: false }), /needs a shown patch/],
    [grade({ verdict: 'maybe' }), /verdict must be/],
    [grade({ severity: 'X' }), /severity must be/],
    [grade({ note: 'x'.repeat(4001) }), /note must be text/],
    [grade({ issueId: '../escape' }), /issueId/],
    [grade({ continuumState: 'closed' }), /continuumState/],
    [grade({ patchComments: [{ file: 'a.js', line: 0, side: 'new', code: '', text: 'x' }] }), /positive line number/],
    [grade({ patchComments: [{ file: 'a.js', line: 3, side: 'middle', code: '', text: 'x' }] }), /old or new/],
    [grade({ patchComments: [{ file: 'a.js', line: 3, side: 'new', code: '', text: '  ' }] }), /non-empty comment/],
    [grade({ patchShown: false, patch: 'no_patch', patchComments: [{ file: 'a.js', line: 3, side: 'new', code: '', text: 'x' }] }), /need a shown patch/],
    [grade({ patchComments: 'nope' }), /patchComments must be a list/]
  ];
  for (const [bad, reason] of cases) assert.throws(() => validateGrade(bad), reason);
});

test('export-level problems are rejected', () => {
  assert.throws(() => validateExport(exported({ schemaVersion: 2 })), /schemaVersion/);
  assert.throws(() => validateExport(exported({ environmentId: 'env/../x' })), /environmentId/);
  assert.throws(() => validateExport(exported({ environmentId: ['env-1'] })), /environmentId/);
  assert.throws(() => validateExport(exported({ issueSetHash: ['a'.repeat(64)] })), /issueSetHash/);
  assert.throws(() => validateExport(exported({ scanRunIds: [['scan-1']] })), /scanRunIds/);
  assert.throws(() => validateExport(exported({ grades: [grade({ issueId: ['iss-1'] })] })), /issueId/);
  assert.throws(() => validateExport(exported({ issueSetHash: 'nothex' })), /issueSetHash/);
  assert.throws(() => validateExport(exported({ exportedAt: 'yesterday' })), /exportedAt/);
  assert.throws(() => validateExport(exported({ grades: [grade(), grade()] })), /appears twice/);
  assert.throws(() => validateExport([]), /JSON object/);
});

test('recording writes one private, append-only entry per export', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'continuum-record-'));
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(exported()));
  const trace = join(dir, 'trace');
  const { target, record } = await recordGrades(file, trace, new Date('2026-12-17T12:00:00Z'));
  assert.equal(target, join(trace, 'reviews', 'env-1', entryFileName('2026-12-17T11:22:33.444Z')));
  assert.equal((await lstat(target)).mode & 0o777, 0o600);
  for (const d of [trace, join(trace, 'reviews'), join(trace, 'reviews', 'env-1')]) assert.equal((await lstat(d)).mode & 0o777, 0o700);
  assert.equal(record.recordedAt, '2026-12-17T12:00:00.000Z');
  assert.equal(record.sourceFile, 'grades.json');
  const before = await readFile(target, 'utf8');
  await assert.rejects(recordGrades(file, trace), /already exists/);
  assert.equal(await readFile(target, 'utf8'), before);
  await writeFile(file, JSON.stringify(exported({ exportedAt: '2026-12-18T09:00:00.000Z' })));
  await recordGrades(file, trace);
  assert.equal((await readdir(join(trace, 'reviews', 'env-1'))).length, 2);
});

test('review folders that already exist with looser permissions are made private', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'continuum-record-'));
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(exported()));
  const trace = join(dir, 'trace');
  await mkdir(join(trace, 'reviews', 'env-1'), { recursive: true, mode: 0o755 });
  await recordGrades(file, trace, new Date('2026-12-17T12:00:00Z'));
  for (const d of [join(trace, 'reviews'), join(trace, 'reviews', 'env-1')]) assert.equal((await lstat(d)).mode & 0o777, 0o700, d);
});

test('a data root whose parent folders do not exist yet is created', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'continuum-record-'));
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(exported()));
  const { target } = await recordGrades(file, join(dir, 'not', 'yet', 'there'), new Date('2026-12-17T12:00:00Z'));
  assert.equal((await lstat(target)).mode & 0o777, 0o600);
});

test('recording refuses links and invalid files and writes nothing', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'continuum-record-'));
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(exported()));
  const elsewhere = join(dir, 'elsewhere');
  await mkdir(elsewhere);
  await symlink(elsewhere, join(dir, 'linked-trace'));
  await assert.rejects(recordGrades(file, join(dir, 'linked-trace')), /symbolic link/);
  assert.deepEqual(await readdir(elsewhere), []);
  await symlink(file, join(dir, 'linked.json'));
  await assert.rejects(recordGrades(join(dir, 'linked.json'), join(dir, 'trace')), /not a regular file/);
  await writeFile(file, '{not json');
  await assert.rejects(recordGrades(file, join(dir, 'trace')), /not valid JSON/);
  await assert.rejects(lstat(join(dir, 'trace', 'reviews', 'env-1')));
});

test('the command prints the recorded summary and fails cleanly on bad input', async () => {
  const dir = await mkdtemp(join(tmpdir(), 'continuum-record-'));
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(exported()));
  const { stdout } = await run(process.execPath, [script, file, '--trace-dir', join(dir, 'trace')]);
  assert.match(stdout, /Graded: 1 of 1/);
  assert.match(stdout, /Trace entry: /);
  await writeFile(file, JSON.stringify(exported({ schemaVersion: 3, exportedAt: '2026-12-19T00:00:00.000Z' })));
  await assert.rejects(run(process.execPath, [script, file, '--trace-dir', join(dir, 'trace')]), error => /schemaVersion/.test(error.stderr) && error.code === 1);
});

test('patch line comments are kept and counted', () => {
  const comment = { file: 'app.js', line: 4, side: 'new', code: '+run(check(input))', text: 'check() also needs a length limit', extra: 'dropped' };
  const { entry } = validateExport(exported({ grades: [grade({ patchComments: [comment] })] }));
  assert.deepEqual(entry.grades[0].patchComments, [{ file: 'app.js', line: 4, side: 'new', code: '+run(check(input))', text: 'check() also needs a length limit' }]);
  assert.equal(entry.summary.patchComments, 1);
  const { entry: older } = validateExport(exported({ grades: [Object.fromEntries(Object.entries(grade()).filter(([k]) => k !== 'patchComments'))] }));
  assert.deepEqual(older.grades[0].patchComments, [], 'an export without comments is accepted');
});
