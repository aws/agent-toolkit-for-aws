import test from 'node:test';
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { lstat, mkdir, mkdtemp, readFile, symlink, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import vm from 'node:vm';
import { execFile } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { promisify } from 'node:util';
import { buildReviewData, buildReviewPage, renderPage, loadMermaidRuntime, drawDiagrams, mermaidFences, cleanMermaidSource, latestTraceEntry } from '../build-review-page.mjs';
import { copyFile } from 'node:fs/promises';
import { summarizeGrades, validateExport, recordGrades } from '../record-grades.mjs';

const ENV = 'env-test-1';
const SCRIPT = fileURLToPath(new URL('../build-review-page.mjs', import.meta.url));
const run = promisify(execFile);
const TEMPLATE = new URL('../../assets/review-page.html', import.meta.url);
const DIFF = 'diff --git a/app.js b/app.js\n--- a/app.js\n+++ b/app.js\n@@ -1 +1 @@\n-run(input)\n+run(check(input))\n';

const finding = (issueId, verdict, over = {}) => ({ findingId: 'fnd-' + issueId, environmentId: ENV, createdIssueId: issueId, scanRunId: 'scan-1', createdAt: '2026-12-16T00:00:00Z',
  title: 'Finding ' + issueId, summary: 'Summary </script><script>alert(1)</script> & more', filePath: 'app.js', lineNumber: 1, vulnerableCode: 'run(input)',
  relevantInputs: ['query parameter q'], validation: { verdict, rationale: 'Because.', confidence: 0.9, evidence: [{ file: 'app.js', line: 1, snippet: 'run(input)' }] }, ...over });
const record = (issueId, severity) => ({ issueId, name: 'Issue ' + issueId, severity, synopsis: 'Synopsis', summary: 'Fix it', findingIds: ['fnd-' + issueId] });

async function evidence(change = () => {}) {
  const dir = await mkdtemp(join(tmpdir(), 'continuum-review-'));
  await mkdir(join(dir, 'review', 'issues'), { recursive: true });
  await mkdir(join(dir, 'review', 'patches'), { recursive: true });
  await mkdir(join(dir, 'review', 'validation'), { recursive: true });
  await mkdir(join(dir, 'review', 'signals'), { recursive: true });
  await mkdir(join(dir, 'review', 'artifacts'), { recursive: true });
  await mkdir(join(dir, 'review', 'findings'), { recursive: true });
  const input = { schemaVersion: 1, environmentId: ENV, environmentLabel: 'demo', region: 'us-east-1', collectedAt: '2026-12-17T00:00:00Z',
    summary: 'Two issues are open.\n\nOne more was ruled out.', paths: [{ id: 'P1', summary: 'A visitor reaches run().' }],
    issues: [{ issueId: 'iss-a', state: 'open', pathIds: ['P1'], basis: 'code unchanged' }, { issueId: 'iss-b', state: 'open' }, { issueId: 'iss-c', state: 'ruled_out' }],
    diagrams: [{ title: 'Paths', mermaid: 'flowchart TB\n  v["Visitor"] -->|"P1"| app["App"]\n  app -->|"P1: read"| db[("Data")]' }] };
  const files = {
    'review-input.json': input,
    'issues.json': { items: [record('iss-a', 'HIGH'), record('iss-b', 'MEDIUM'), { issueId: 'iss-c' }] },
    'newest-findings.json': [finding('iss-a', 'TRUE_POSITIVE'), finding('iss-b', 'TRUE_POSITIVE'), finding('iss-c', 'FALSE_POSITIVE')],
    'review/issues/iss-c.json': record('iss-c', 'LOW'),
    'review/patches/iss-a.json': { artifactId: 'art-1', artifactType: 'PATCH', body: { patch: { patch: DIFF, patchSha256: createHash('sha256').update(DIFF).digest('hex'), repositoryName: 'demo',
      delivery: { status: 'SUCCEEDED', target: { github: { owner: 'acme', repository: 'demo', pullRequestNumber: 12 } } } } } },
    'review/validation/iss-a.json': { artifactId: 'art-2', artifactType: 'VALIDATION_EVIDENCE', body: { validationEvidence: {
      exploitable: 'EXPLOITABLE', terminalStatus: 'COMPLETED', flowVerdicts: [{ flowId: 'F1', verdict: 'CONFIRMED', confidence: 0.92, evidence: ['app.js:1'] }],
      exploitArtifact: { payload: "q=' OR 1=1", targetUrl: 'http://localhost/search', httpMethod: 'GET', headers: { Accept: '*/*', Authorization: 'Bearer abc', 'X-Api-Key': 'k' }, responseStatus: 200, responseSnippet: '[rows]', effect: 'DATA_LEAKED' },
      perFindingResults: [{ findingId: 'fnd-iss-a', exploitable: 'EXPLOITABLE', reasoningChain: [{ step: 1, claim: 'q reaches run()', source: 'app.js:1', confidence: 0.8 }] }] } } },
    'review/signals/iss-a.json': { artifactId: 'art-3', artifactType: 'EVIDENCE', body: { prevalidationSignals: { signals: [
      { dimension: 'EXPLOITABILITY', signalStrength: 'STRONG', conclusion: 'Proven by request.', exploitability: { verdict: 'EXPLOITABLE', confidenceTier: 'RUNTIME_PROVEN', scriptable: true } },
      { dimension: 'LIKELIHOOD_ASSESSMENT', signalStrength: 'MODERATE', conclusion: 'Reachable anonymously.', computed: { likelihoodBand: 'HIGH', barriers: 1 } }] } } }
  };
  change(files);
  for (const [name, value] of Object.entries(files)) {
    if (value !== undefined) {
      await mkdir(dirname(join(dir, name)), { recursive: true });
      await writeFile(join(dir, name), JSON.stringify(value));
    }
  }
  return dir;
}

function pageLogic(html) {
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const context = vm.createContext({});
  vm.runInContext(script, context);
  return context.reviewLogic;
}

test('the page embeds every scoped issue with unchanged service text, patch and diagram', async () => {
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null, new Date('2026-12-17T12:00:00Z'));
  assert.deepEqual(data.issues.map(i => [i.issueId, i.state, i.severity]), [['iss-a', 'open', 'HIGH'], ['iss-b', 'open', 'MEDIUM'], ['iss-c', 'ruled_out', 'LOW']]);
  assert.equal(data.issues[0].finding.summary, 'Summary </script><script>alert(1)</script> & more');
  assert.equal(data.issues[0].patch.text, undefined, 'the diff is embedded once, in its artifact body');
  assert.equal(data.issues[0].artifacts.find(x => x.artifactType === 'PATCH').body.patch.patch, DIFF);
  assert.equal(JSON.stringify(data).split('run(check(input))').length - 1, 1, 'the diff text appears once in the page data');
  assert.equal(data.issues[1].patch, null);
  assert.equal(data.issueSetHash, createHash('sha256').update('iss-a\niss-b\niss-c').digest('hex'));
  assert.deepEqual(data.scanRunIds, ['scan-1']);
  assert.equal(data.summary, 'Two issues are open.\n\nOne more was ruled out.');
  assert.match(data.diagrams[0].mermaid, /^flowchart TB\n/);
  assert.equal(data.seed, null);
});

test('the written page is private, hash-pinned, network-blocked and cannot be broken out of', async () => {
  const dir = await evidence();
  const out = join(dir, 'review.html');
  const { target } = await buildReviewPage(dir, out, ENV, null);
  assert.equal((await lstat(target)).mode & 0o777, 0o600);
  const html = await readFile(target, 'utf8');
  const csp = html.match(/http-equiv="Content-Security-Policy" content="([^"]+)"/)[1];
  const script = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  const digest = text => `'sha256-${createHash('sha256').update(text).digest('base64')}'`;
  assert.ok(csp.includes(`script-src ${digest(script)};`), 'only the page script is pinned');
  assert.ok(!html.includes('mermaid.min') && !/mermaid\.(?:render|initialize)\(/.test(html), 'the page carries no Mermaid runtime');
  for (const directive of ["default-src 'none'", "connect-src 'none'", "form-action 'none'", "base-uri 'none'"]) assert.ok(csp.includes(directive), directive);
  const embedded = html.match(/<script type="application\/json" id="review-data">([\s\S]*?)<\/script>/)[1];
  assert.ok(!/[<>&\u2028\u2029]/.test(embedded), 'embedded data escapes markup characters');
  assert.equal(JSON.parse(embedded).issues[0].finding.summary, 'Summary </script><script>alert(1)</script> & more');
  assert.equal((html.match(/<script/g) || []).length, 2);
});

test('the page script uses no HTML injection, dynamic code or network APIs', async () => {
  // The SVG namespace URI is an identifier, not a request.
  const template = (await readFile(TEMPLATE, 'utf8')).replaceAll("'http://www.w3.org/2000/svg'", '');
  for (const api of ['innerHTML', 'outerHTML', 'insertAdjacentHTML', 'document.write', 'eval(', 'new Function', 'fetch(', 'XMLHttpRequest', 'WebSocket', 'sendBeacon', 'EventSource', 'importScripts', 'http://', 'https://', "'https:'", "target: '_blank'"]) {
    assert.ok(!template.includes(api), api);
  }
  // The page links to nothing: its only anchors are blob: downloads it creates itself.
  for (const [, rest] of template.matchAll(/href: [^,}]+, ([a-z]+)/g)) assert.equal(rest, 'download');
  assert.equal((template.match(/href: /g) || []).length, (template.match(/href: [^,}]+, download/g) || []).length);
});

test('a link at the output path is refused, never written through', async () => {
  const dir = await evidence();
  const victim = join(dir, 'victim.txt');
  await writeFile(victim, 'keep');
  await symlink(victim, join(dir, 'review.html'));
  await assert.rejects(buildReviewPage(dir, join(dir, 'review.html'), ENV, null), /not a regular file/);
  assert.equal(await readFile(victim, 'utf8'), 'keep');
  assert.ok((await lstat(join(dir, 'review.html'))).isSymbolicLink());
});

test('an existing page is replaced in place', async () => {
  const dir = await evidence();
  const out = join(dir, 'review.html');
  await writeFile(out, 'old', { mode: 0o644 });
  await buildReviewPage(dir, out, ENV, null);
  assert.match(await readFile(out, 'utf8'), /^<!DOCTYPE html>/);
  assert.equal((await lstat(out)).mode & 0o777, 0o600);
});

test('evidence that disagrees with itself stops the build', async () => {
  const cases = [
    [f => { f['review-input.json'].environmentId = 'env-other'; }, /is for env-other/],
    [f => { f['newest-findings.json'][0].environmentId = 'env-other'; }, /belongs to env-other/],
    [f => { f['review-input.json'].issues.pop(); }, /does not give a state/],
    [f => { f['review-input.json'].issues.push({ issueId: 'iss-z', state: 'open' }); }, /not in issues.json/],
    [f => { f['review-input.json'].issues[1].state = 'mitigated'; }, /does not match the newest finding's verdict TRUE_POSITIVE/],
    [f => { f['review/issues/iss-c.json'] = undefined; }, /no issue record for iss-c/],
    [f => { f['review/patches/iss-a.json'].body.patch.patchSha256 = 'b'.repeat(64); }, /does not match its recorded SHA-256/],
    [f => { f['review-input.json'].diagrams[0].mermaid += '\n  app -->|"P9: other"| db'; }, /unknown path P9/],
    [f => { f['review-input.json'].diagrams[0].mermaid = 'sequenceDiagram\n  a->>b: hi'; }, /flowchart header/],
    [f => { f['review-input.json'].issues[0].pathIds = ['P2']; }, /paths does not describe/],
    [f => { f['issues.json'].nextToken = 'more'; }, /without a nextToken/]
  ];
  for (const [change, reason] of cases) await assert.rejects(buildReviewData(await evidence(change), ENV, null), reason);
  await assert.rejects(buildReviewData(await evidence(), 'env/../x', null), /environment-id/);
});

test('page logic exports grades the recorder accepts, with the same summary', async () => {
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null);
  const logic = pageLogic(renderPage(await readFile(TEMPLATE, 'utf8'), data));
  const [a, b, c] = data.issues;
  let ga = logic.answer(logic.emptyGrade(), a, 'verdict', 'real');
  assert.equal(ga.severity, 'H', 'a real issue starts at Continuum severity');
  assert.equal(ga.patch, null, 'a shown patch waits for an answer');
  ga = logic.answer(logic.answer(ga, a, 'patch', 'fixes'), a, 'severity', 'C');
  let gb = logic.answer(logic.emptyGrade(), b, 'verdict', 'real');
  assert.equal(gb.patch, 'no_patch', 'no patch shown records no_patch');
  gb = logic.answer(gb, b, 'verdict', 'false_positive');
  assert.deepEqual([gb.severity, gb.patch], [null, null], 'a false positive clears severity and patch');
  gb = logic.answer(gb, b, 'falsePositiveReason', 'internal only');
  const grades = { [a.issueId]: ga, [b.issueId]: gb };
  const exported = JSON.parse(JSON.stringify(logic.buildExport(data, grades, new Date('2026-12-17T13:00:00.000Z'))));
  const { entry, warnings } = validateExport(exported);
  assert.deepEqual(warnings, []);
  assert.deepEqual(JSON.parse(JSON.stringify(logic.summarize(data.issues, grades))), summarizeGrades(entry.grades));
  assert.equal(entry.grades.find(g => g.issueId === c.issueId).verdict, null);
  assert.match(logic.exportFileName(ENV, new Date('2026-12-17T13:00:00.000Z')), /^continuum-grades-env-test-1-2026-12-17T13-00-00-000Z\.json$/);
});

test('a rebuilt page starts from the newest recorded grades for issues still present', async () => {
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null);
  const logic = pageLogic(renderPage(await readFile(TEMPLATE, 'utf8'), data));
  const grades = { 'iss-a': logic.answer(logic.answer(logic.emptyGrade(), data.issues[0], 'verdict', 'real'), data.issues[0], 'patch', 'fixes') };
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(logic.buildExport(data, grades, new Date('2026-12-17T13:00:00.000Z'))));
  const trace = join(dir, 'trace');
  await recordGrades(file, trace);
  const later = await evidence(f => { f['review/patches/iss-a.json'] = undefined; });
  const seeded = await buildReviewData(later, ENV, trace);
  assert.equal(seeded.seed.fromEntry, '2026-12-17T13-00-00-000Z.json');
  assert.deepEqual(Object.keys(seeded.seed.grades), ['iss-a']);
  assert.equal(seeded.seed.grades['iss-a'].patch, 'no_patch', 'a patch answer is dropped once the patch is gone');
});

test('the command prints counts and the file link, and fails cleanly on bad input', async () => {
  const dir = await evidence();
  const trace = join(dir, 'trace');
  const { stdout } = await run(process.execPath, [SCRIPT, dir, join(dir, 'review.html'), '--environment-id', ENV, '--trace-dir', trace]);
  assert.match(stdout, /Built the review page for 3 issue\(s\): 2 open, 1 ruled out\./);
  assert.match(stdout, /Patches shown: 1\. Diagrams: 1\./);
  assert.match(stdout, /Open in a browser: file:\/\//);
  await assert.rejects(run(process.execPath, [SCRIPT, dir, join(dir, 'review.html')]), error => /usage:/.test(error.stderr) && error.code === 1);
  await assert.rejects(run(process.execPath, [SCRIPT, dir, join(dir, 'review.html'), '--environment-id', ENV, '--bogus']), error => /Unknown option --bogus/.test(error.stderr));
  await assert.rejects(run(process.execPath, [SCRIPT, dir, join(dir, 'review.html'), '--environment-id', 'env-other']), error => /is for env-test-1, not env-other/.test(error.stderr));
});

test('the command reports when it started from recorded grades', async () => {
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null);
  const logic = pageLogic(renderPage(await readFile(TEMPLATE, 'utf8'), data));
  const grades = { 'iss-b': logic.answer(logic.emptyGrade(), data.issues[1], 'verdict', 'cant_tell') };
  const file = join(dir, 'grades.json');
  await writeFile(file, JSON.stringify(logic.buildExport(data, grades, new Date('2026-12-17T14:00:00.000Z'))));
  const trace = join(dir, 'trace');
  await recordGrades(file, trace);
  const { stdout } = await run(process.execPath, [SCRIPT, dir, join(dir, 'review.html'), '--environment-id', ENV, '--trace-dir', trace]);
  assert.match(stdout, /Started from recorded grades 2026-12-17T14-00-00-000Z\.json \(1 issue\(s\)\)\./);
});

test('oversized or malformed inputs are refused', async () => {
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].schemaVersion = 2; }), ENV, null), /schemaVersion 1/);
  await assert.rejects(buildReviewData(await evidence(f => { f['newest-findings.json'] = {}; }), ENV, null), /list of findings/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].summary = 'x'.repeat(1501); }), ENV, null), /summary must be text/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].summary = ['a list']; }), ENV, null), /summary must be text/);
  for (const [extra, reason] of [
    ['%%{init: {"securityLevel": "loose"}}%%', /configuration directives/],
    ['  click app "https://example.test"', /click handlers/],
    ['  x["<img src=x onerror=alert(1)>"]', /HTML elements/],
    ['  y["javascript:alert(1)"]', /script or data URLs/],
    ['  classDef bad fill:url(#x)', /url\(\) in styles/]
  ]) await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].diagrams[0].mermaid += '\n' + extra; }), ENV, null), reason);
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].diagrams[0].mermaid = 'flowchart TB\n' + 'a-->b\n'.repeat(4000); }), ENV, null), /at most 20000 characters/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].region = 'US EAST'; }), ENV, null), /region is malformed/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review/patches/iss-a.json'] = { artifactType: 'EVIDENCE', body: { raw: 'x' } }; }), ENV, null), /not a PATCH or REMEDIATION_PROPOSAL/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review/issues/iss-c.json'].issueId = 'iss-q'; }), ENV, null), /saved issue record is for iss-q/);
  await assert.rejects(buildReviewData(await evidence(f => { f['issues.json'].items.push({ issueId: 'iss-a' }); }), ENV, null), /repeated issueId/);
  const dir = await evidence();
  await writeFile(join(dir, 'issues.json'), '{oops');
  await assert.rejects(buildReviewData(dir, ENV, null), /not valid JSON/);
});

test('proof, severity signals, exposure route inputs and patch delivery reach the page', async () => {
  const data = await buildReviewData(await evidence(), ENV, null);
  const a = data.issues[0];
  assert.equal(a.validation.exploitable, 'EXPLOITABLE');
  assert.deepEqual(a.validation.flows, [{ flowId: 'F1', verdict: 'CONFIRMED', confidence: 0.92, evidence: ['app.js:1'] }]);
  assert.deepEqual(a.validation.exploit, { effect: 'DATA_LEAKED' }, 'the summary holds only what the exposure route reads');
  const proof = a.artifacts.find(x => x.artifactType === 'VALIDATION_EVIDENCE').body.validationEvidence;
  assert.equal(proof.exploitArtifact.payload, "q=' OR 1=1");
  assert.deepEqual(proof.exploitArtifact.headers, { Accept: '*/*', Authorization: null, 'X-Api-Key': null }, 'credential headers are hidden');
  assert.equal(proof.perFindingResults[0].reasoningChain[0].claim, 'q reaches run()');
  assert.equal(JSON.stringify(data).split("OR 1=1").length - 1, 1, 'the proof text appears once in the page data');
  const sig = a.artifacts.find(x => x.artifactType === 'EVIDENCE').body.prevalidationSignals.signals;
  assert.equal(sig[0].exploitability.confidenceTier, 'RUNTIME_PROVEN');
  assert.equal(sig[1].computed.likelihoodBand, 'HIGH');
  assert.deepEqual(a.finding.relevantInputs, ['query parameter q']);
  assert.deepEqual(a.finding.evidence, [{ file: 'app.js', line: 1, snippet: 'run(input)' }]);
  assert.deepEqual(a.patch.delivery, { status: 'SUCCEEDED', github: { owner: 'acme', repository: 'demo', pullRequestNumber: 12 }, s3: null, updatedAt: null, changeRequest: null });
  assert.equal(data.issues[1].validation, null);
  await assert.rejects(buildReviewData(await evidence(f => { f['review/validation/iss-a.json'] = { body: { raw: 'x' } }; }), ENV, null), /not a VALIDATION_EVIDENCE artifact/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review/signals/iss-a.json'] = { body: {} }; }), ENV, null), /not an EVIDENCE artifact with prevalidationSignals/);
});

test('severity signals reach the page unchanged in the get-code-issue-artifact shape', async () => {
  const like = { dimension: 'LIKELIHOOD_ASSESSMENT', computed: { likelihoodBand: 'HIGH', barriers: 1 }, producerId: 'likelihood-agent-v2',
    preconditions: { reachableFromAttacker: { value: true, basis: 'CODE', reason: 'Public route.', missingInfo: 'Gateway rules.' } },
    confidenceReasoning: { summary: 'All traffic passes the proxy.', factors: ['One route.'] } };
  const impact = { dimension: 'IMPACT_ASSESSMENT', computed: { impactBand: 'HIGH' }, impactDimensions: { attackerGains: { value: 'READ', basis: 'INFERRED' } } };
  const dir = await evidence(f => { f['review/signals/iss-a.json'] = { artifactId: 'art-s', artifactType: 'EVIDENCE', body: { prevalidationSignals: { signals: [like, impact] } } }; });
  const data = await buildReviewData(dir, ENV, null);
  const a = data.issues[0];
  assert.equal(a.signals, undefined, 'no reduced copy of the signals');
  assert.deepEqual(a.artifacts.find(x => x.artifactId === 'art-s').body.prevalidationSignals.signals, [like, impact]);
});
test('new sections appear in rendered HTML: Validation evidence, Risk assessment, Contributing findings', async () => {
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null);
  const html = renderPage(await readFile(TEMPLATE, 'utf8'), data);
  assert.ok(html.includes('Validation evidence'), 'Validation evidence section present');
  assert.ok(html.includes('Risk assessment'), 'Risk assessment section present');
  assert.ok(html.includes('Contributing findings'), 'Contributing findings section present');
  assert.ok(html.includes('Overview'), 'Overview section present');
});

test('patch line comments are kept, replaced, removed and cleared by a false positive', async () => {
  const data = await buildReviewData(await evidence(), ENV, null);
  const logic = pageLogic(renderPage(await readFile(TEMPLATE, 'utf8'), data));
  const [a, b] = data.issues;
  const at = { file: 'app.js', side: 'new', line: 1, code: '+run(check(input))' };
  let g = logic.answer(logic.emptyGrade(), a, 'verdict', 'real');
  g = logic.answer(g, a, 'patchComments', { ...at, text: 'first' });
  g = logic.answer(g, a, 'patchComments', { ...at, text: 'second' });
  g = logic.answer(g, a, 'patchComments', { ...at, side: 'old', code: '-run(input)', text: 'old side' });
  assert.deepEqual(JSON.parse(JSON.stringify(g.patchComments)).map(c => [c.side, c.text]), [['new', 'second'], ['old', 'old side']]);
  g = logic.answer(g, a, 'patchComments', { ...at, text: '' });
  assert.equal(g.patchComments.length, 1, 'empty text removes a comment');
  assert.equal(logic.answer(g, b, 'patchComments', { ...at, text: 'x' }).patchComments.length, 1, 'an issue without a patch takes no new comment');
  const exported = JSON.parse(JSON.stringify(logic.buildExport(data, { [a.issueId]: g }, new Date('2026-12-17T15:00:00.000Z'))));
  const { entry } = validateExport(exported);
  assert.equal(entry.summary.patchComments, 1);
  assert.deepEqual(JSON.parse(JSON.stringify(logic.summarize(data.issues, { [a.issueId]: g }))), entry.summary);
  assert.equal(logic.answer(g, a, 'verdict', 'false_positive').patchComments.length, 0, 'a false positive clears patch comments');
});

test('severityAtPosition returns all 16 expected values from the SEVERITY_MATRIX', async () => {
  const html = await readFile(TEMPLATE, 'utf8');
  const { severityAtPosition } = pageLogic(html);
  // VERY_LOW likelihood — all LOW
  assert.equal(severityAtPosition('VERY_LOW', 'HIGH'),     'LOW');
  assert.equal(severityAtPosition('VERY_LOW', 'MODERATE'), 'LOW');
  assert.equal(severityAtPosition('VERY_LOW', 'LOW'),      'LOW');
  assert.equal(severityAtPosition('VERY_LOW', 'VERY_LOW'), 'LOW');
  // LOW likelihood
  assert.equal(severityAtPosition('LOW', 'HIGH'),     'MEDIUM');
  assert.equal(severityAtPosition('LOW', 'MODERATE'), 'MEDIUM');
  assert.equal(severityAtPosition('LOW', 'LOW'),      'LOW');
  assert.equal(severityAtPosition('LOW', 'VERY_LOW'), 'LOW');
  // MODERATE likelihood
  assert.equal(severityAtPosition('MODERATE', 'HIGH'),     'HIGH');
  assert.equal(severityAtPosition('MODERATE', 'MODERATE'), 'MEDIUM');
  assert.equal(severityAtPosition('MODERATE', 'LOW'),      'MEDIUM');
  assert.equal(severityAtPosition('MODERATE', 'VERY_LOW'), 'LOW');
  // HIGH likelihood
  assert.equal(severityAtPosition('HIGH', 'HIGH'),     'CRITICAL');
  assert.equal(severityAtPosition('HIGH', 'MODERATE'), 'HIGH');
  assert.equal(severityAtPosition('HIGH', 'LOW'),      'MEDIUM');
  assert.equal(severityAtPosition('HIGH', 'VERY_LOW'), 'LOW');
});

const plain = value => JSON.parse(JSON.stringify(value));
const scoringArtifact = (id, signals, producer) => ({ artifact: { artifactId: id, artifactType: 'EVIDENCE', producer: producer ? { agent: producer } : undefined },
  data: { body: { prevalidationSignals: { signals } } } });
const band = (dimension, field, value, producerId) => ({ dimension, computed: { [field]: value }, producerId });

test('the issue lifecycle fields the Overview reads are copied from get-code-issue', async () => {
  const dir = await evidence(files => {
    Object.assign(files['issues.json'].items[0], { issueArn: 'arn:aws:continuum:us-east-1:111122223333:issue/iss-a', status: 'FAILED', phase: 'REMEDIATION',
      statusReason: 'REMEDIATION_FAILED', statusMessage: 'Build broke.', statusUpdatedAt: '2026-12-16T12:30:00Z', createdAt: '2026-12-15T08:00:00Z', confidence: 86,
      patchDelivery: { status: 'FAILED', patchCount: 2, succeededCount: 1, failedCount: 1, failureReasons: ['No access'], skippedReasons: [] } });
    files['issues.json'].items[1].patchDelivery = { status: 'SKIPPED', patchCount: -1 };
  });
  const data = await buildReviewData(dir, ENV, null);
  const [a, b] = data.issues;
  assert.equal(a.issueArn, 'arn:aws:continuum:us-east-1:111122223333:issue/iss-a');
  assert.deepEqual([a.issueStatus, a.phase, a.statusReason, a.statusMessage, a.statusUpdatedAt, a.createdAt, a.confidence],
    ['FAILED', 'REMEDIATION', 'REMEDIATION_FAILED', 'Build broke.', '2026-12-16T12:30:00Z', '2026-12-15T08:00:00Z', 86]);
  assert.deepEqual(a.patchDelivery, { status: 'FAILED', patchCount: 2, succeededCount: 1, failedCount: 1, failureReasons: ['No access'], skippedReasons: [] });
  assert.deepEqual(b.patchDelivery, { status: 'SKIPPED', patchCount: null, succeededCount: null, failedCount: null, failureReasons: [], skippedReasons: [] });
  assert.equal(data.issues[2].patchDelivery, null);
});

test('overviewAssessment reads bands and the console states from non-retired evidence', async () => {
  const { readEvidence, overviewAssessment, overviewBandAssessors } = pageLogic(await readFile(TEMPLATE, 'utf8'));
  const L = band('LIKELIHOOD_ASSESSMENT', 'likelihoodBand', 'HIGH', 'scorer-b');
  const I = band('IMPACT_ASSESSMENT', 'impactBand', 'MODERATE', 'scorer-a');
  const assess = (artifacts, issue) => { const e = readEvidence({ issue, artifacts }); return plain(overviewAssessment(e.scoring, issue, e.complete)); };
  assert.deepEqual(assess([scoringArtifact('a1', [L, I])], { status: 'COMPLETED' }), { likelihood: 'HIGH', impact: 'MODERATE' });
  // A retired producer's evidence is ignored entirely.
  assert.deepEqual(assess([scoringArtifact('a1', [L, I], 'ContinuumEnricher')], { status: 'COMPLETED' }), { state: 'unassessed' });
  assert.deepEqual(assess([], { status: 'IN_PROGRESS', phase: 'PRIORITIZATION' }), { state: 'assessing' });
  assert.deepEqual(assess([], { status: 'IN_PROGRESS', phase: 'VALIDATION' }), { state: 'unavailable' });
  assert.deepEqual(assess([scoringArtifact('a1', [L])], { status: 'COMPLETED' }), { likelihood: 'HIGH', state: 'unavailable' });
  const conflicting = band('LIKELIHOOD_ASSESSMENT', 'likelihoodBand', 'LOW');
  assert.deepEqual(assess([scoringArtifact('a1', [L, I]), scoringArtifact('a2', [conflicting])], { status: 'COMPLETED' }), { state: 'conflicting' });
  // Unrecognized evidence makes the read incomplete, so a missing axis is unavailable rather than unassessed.
  const unknown = { artifact: { artifactId: 'x', artifactType: 'EVIDENCE' }, data: { body: { raw: {} } } };
  assert.deepEqual(assess([unknown], { status: 'COMPLETED' }), { state: 'unavailable' });
  const e = readEvidence({ issue: {}, artifacts: [scoringArtifact('a1', [L, I, band('LIKELIHOOD_ASSESSMENT', 'likelihoodBand', 'HIGH', 'scorer-a')])] });
  assert.deepEqual(plain(overviewBandAssessors(e.scoring, { likelihood: 'HIGH', impact: 'MODERATE' })), { likelihood: ['scorer-a', 'scorer-b'], impact: ['scorer-a'] });
});

test('remediationProgress builds the console timeline for each workflow state', async () => {
  const { remediationProgress, multiPatchDeliverySkipped, skippedDeliveryExplanation } = pageLogic(await readFile(TEMPLATE, 'utf8'));
  const steps = snapshot => plain(remediationProgress(snapshot)?.steps?.map(s => [s.header, s.status, s.details ?? null]) ?? null);
  assert.deepEqual(steps({ issue: { status: 'CREATED' }, artifacts: [] }), [
    ['Validation', 'not-started', 'No patch is available. Continuum has not started working on this issue.'],
    ['Prioritization', 'not-started', null], ['Patch generation', 'not-started', null]]);
  assert.deepEqual(steps({ issue: { status: 'IN_PROGRESS', phase: 'REMEDIATION' }, artifacts: [] }), [
    ['Validation', 'success', 'Assessment outcome not reported.'], ['Prioritization', 'success', null], ['Generating patch', 'in-progress', null]]);
  assert.deepEqual(steps({ issue: { status: 'FAILED', statusReason: 'REMEDIATION_FAILED' }, artifacts: [] }), [
    ['Validation', 'success', 'Assessment outcome not reported.'], ['Prioritization', 'success', null], ['Patch generation failed', 'error', null]]);
  assert.deepEqual(steps({ issue: { status: 'COMPLETED' }, artifacts: [] }), [
    ['Validation', 'info', 'Assessment outcome not reported.'], ['Prioritization', 'info', 'Assessment outcome not reported.'], ['No patch generated', 'stopped', null]]);
  const patch = (id, status, extra) => ({ artifact: { artifactId: id, artifactType: 'PATCH' }, data: { body: { patch: { patch: 'diff', delivery: { status, ...extra } } } } });
  // Consistent delivery to an S3 destination collapses the timeline.
  assert.equal(remediationProgress({ issue: { status: 'COMPLETED', patchDelivery: { status: 'SUCCEEDED' } }, artifacts: [patch('p1', 'SUCCEEDED', { target: { s3: {} } })] }), undefined);
  // A GitHub delivery without a pull request number has no link, so the timeline stays.
  assert.deepEqual(steps({ issue: { status: 'COMPLETED', patchDelivery: { status: 'SUCCEEDED' } }, artifacts: [patch('p1', 'SUCCEEDED', { target: { github: { owner: 'o', repository: 'r' } } })] }),
    [['Generated patch', 'success', null], ['Delivered', 'success', null]]);
  const skipped = { issue: { status: 'COMPLETED', summary: 'Do this', patchDelivery: { status: 'SKIPPED', skippedReasons: ['PATCH_CREATION_POLICY_DISABLED'] } },
    artifacts: [patch('p1', 'SKIPPED'), patch('p2', 'SKIPPED')] };
  assert.equal(multiPatchDeliverySkipped(skipped), true);
  assert.equal(skippedDeliveryExplanation(skipped, 'ENABLED'),
    'Automatic patch delivery was turned off. Automatic patch delivery is now on. You can still review and download the available patches.');
  assert.equal(skippedDeliveryExplanation({ issue: {}, artifacts: [] }), 'Continuum did not report why delivery was skipped.');
});

test('status, severity and no-patch labels match the console', async () => {
  const L = pageLogic(await readFile(TEMPLATE, 'utf8'));
  assert.equal(L.issueStatusLabel('CREATED'), 'Created');
  assert.equal(L.issueStatusLabel('CONFIRMED'), 'Pending remediation');
  assert.equal(L.issueStatusLabel('SOME_NEW_STATE'), 'Some new state');
  assert.equal(L.issueStatusLabel(undefined), 'Unknown');
  assert.equal(L.issuePhaseLabel(undefined), undefined);
  assert.equal(L.issueStatusDisplay({ status: 'IN_PROGRESS', phase: 'VALIDATION' }), 'In progress · Validation');
  assert.equal(L.issueStatusDisplay({ status: 'COMPLETED', phase: 'REMEDIATION' }), 'Completed');
  assert.equal(L.severityLabel('HIGH'), 'High');
  assert.equal(L.severityLabel(undefined), 'Unknown');
  assert.equal(L.confidenceLabel({ confidence: 87 }), '87%');
  assert.equal(L.confidenceLabel({ confidence: 120 }), '\u2014');
  assert.equal(L.failureReasonLabel('INTERNAL_ERROR'), 'Internal error');
  assert.equal(L.failureReasonLabel('SOMETHING_ELSE'), 'Something else');
  assert.equal(L.noPatchMessage({ status: 'IN_PROGRESS', phase: 'PRIORITIZATION' }), 'No patch is available while Continuum prioritizes this issue.');
  assert.equal(L.noPatchMessage({ status: 'FAILED', statusReason: 'INTERNAL_ERROR' }),
    'No patch is available. Continuum encountered an internal error while working on this issue.');
  assert.equal(L.noPatchMessage({ status: 'ODD' }), 'No patch was returned. Issue status: ODD.');
  assert.equal(L.noPatchMessage(undefined), 'No patch was returned. The issue status was not reported.');
  assert.equal(L.gitHubPullRequestRef('o', 'r', 7), 'o/r#7');
  assert.equal(L.gitHubPullRequestRef('..', 'r', 7), undefined);
  assert.equal(L.gitHubPullRequestRef('o', 'r', 0), undefined);
  assert.equal(L.formatPatchSize(2048), '2.0 KB');
  assert.equal(L.formatPatchSize(0), '');
  assert.match(L.formatTimestamp(new Date('2026-12-16T12:30:00Z')), /2026/);
  const pr = { status: 'SUCCEEDED', target: { github: { owner: 'o', repository: 'r', pullRequestNumber: 4 } } };
  assert.equal(L.remediationState({ status: 'COMPLETED' }, pr, true).reviewRequest.label, 'Pull request ready · #4 · Delivered');
  assert.equal(L.remediationDeliveryLabel(pr), 'Pull request created');
  assert.equal(L.remediationState({ status: 'COMPLETED' }, { status: 'FAILED' }, false).patch.label, 'Delivery failed');
});

test('the grid finds compatible cells and outlines them as one region', async () => {
  const { compatibleCells, preliminaryRegionGeometry, severityLandscapeColors } = pageLogic(await readFile(TEMPLATE, 'utf8'));
  const order = ['HIGH', 'MODERATE', 'LOW', 'VERY_LOW'];
  assert.deepEqual(plain(compatibleCells('MODERATE', undefined, 'MEDIUM', order)), [{ likelihood: 'MODERATE', impact: 'MODERATE' }, { likelihood: 'MODERATE', impact: 'LOW' }]);
  assert.deepEqual(plain(compatibleCells(undefined, undefined, 'MEDIUM', order)), []);
  const g = preliminaryRegionGeometry([
    { row: 1, column: 1, left: 10, top: 20, width: 5, height: 5, highlighted: true },
    { row: 2, column: 1, left: 10, top: 25, width: 5, height: 5, highlighted: true },
    { row: 0, column: 0, left: 0, top: 0, width: 5, height: 5, highlighted: false }]);
  assert.deepEqual(plain(g), { left: 10, top: 20, width: 5, height: 10,
    rectangles: [{ row: 1, column: 1, left: 0, top: 0, width: 5, height: 5 }, { row: 2, column: 1, left: 0, top: 5, width: 5, height: 5 }],
    contour: 'M0,0H5 M5,0V5 M0,5V0 M5,5V10 M5,10H0 M0,10V5' });
  assert.equal(preliminaryRegionGeometry([]), undefined);
  // Selected cells keep full-contrast ink; unselected ink is muted toward the fill.
  assert.equal(severityLandscapeColors('HIGH', 'HIGH', true, '#ffffff', 'CRITICAL').color, 'white');
  assert.match(severityLandscapeColors('VERY_LOW', 'VERY_LOW', false, 'rgb(255, 255, 255)', 'CRITICAL').color, /^#[0-9a-f]{6}$/);
});

test('blendOklchCellColor returns expected hex backgroundColor and black/white text color', async () => {
  const html = await readFile(TEMPLATE, 'utf8');
  const { blendOklchCellColor } = pageLogic(html);

  // With retention 1 (fully opaque), result should be derived from the source color
  const opaque = blendOklchCellColor('#be4337', '#ffffff', 1);
  assert.match(opaque.backgroundColor, /^#[0-9a-f]{6}$/, 'backgroundColor is a hex color');
  // color is 'black' or 'white' (contrast text color)
  assert.ok(opaque.color === 'black' || opaque.color === 'white', 'color is black or white');

  // With retention 0 (transparent), result should match background
  const transparent = blendOklchCellColor('#be4337', '#ffffff', 0);
  assert.match(transparent.backgroundColor, /^#[0-9a-f]{6}$/, 'transparent cell has valid hex');

  // Different calls with the same arguments return the same result (deterministic)
  const r1 = blendOklchCellColor('#f5ab37', '#f0f0f0', 0.18);
  const r2 = blendOklchCellColor('#f5ab37', '#f0f0f0', 0.18);
  assert.equal(r1.backgroundColor, r2.backgroundColor, 'blendOklchCellColor is deterministic');
  assert.equal(r1.color, r2.color, 'text color is deterministic');

  // A dark source color on white background at full retention should require light text
  const dark = blendOklchCellColor('#7a1e48', '#ffffff', 1);
  assert.equal(dark.color, 'white', 'dark cell has white text');
});

test('diagrams are drawn when the page is built, in both themes, and the page embeds only the SVG', async () => {
  const { data } = await buildReviewPage(await evidence(), join(await mkdtemp(join(tmpdir(), 'continuum-review-')), 'r.html'), ENV, null);
  const [d] = data.diagrams;
  for (const theme of ['light', 'dark']) {
    assert.match(d.svg[theme], /^<svg[\s>]/, theme);
    assert.ok(d.svg[theme].includes('flowchart-link') && d.svg[theme].includes('edgeLabel'), 'keeps the classes the page styles and wires');
    assert.ok(!/foreignObject|<script|on\w+=/i.test(d.svg[theme]), 'labels are SVG text only');
  }
  assert.notEqual(d.svg.light, d.svg.dark);
  // Without diagrams or fences, Mermaid is never loaded.
  let loaded = false;
  const none = await drawDiagrams({ diagrams: [], issues: [] }, async () => { loaded = true; return {}; });
  assert.deepEqual([loaded, none.textDiagrams], [false, []]);
});

test('a broken exposure-path diagram stops the build with its title, line and column', async () => {
  const broken = f => { f['review-input.json'].diagrams = [{ title: 'Paths', mermaid: 'flowchart TB\n  v["Visitor"] -->|"P1"| app["App"]\n  app -> db' }]; };
  await assert.rejects(buildReviewPage(await evidence(broken), join(await mkdtemp(join(tmpdir(), 'continuum-review-')), 'r.html'), ENV, null),
    /diagrams\[0\] \("Paths"\) could not be drawn: Error at line 3, column 7/);
});

test('diagrams in Continuum text are drawn, and one that cannot be drawn is recorded, not fatal', async () => {
  const fence = 'flowchart LR\n  a["<img src=x onerror=alert(1)>"] --> b';
  const bad = 'flowchart LR\n  a -> b';
  const dir = await evidence(f => {
    delete f['review-input.json'].diagrams;
    f['review/validation/iss-a.json'].body.validationEvidence.sourceAnalysis = { summary: `Walk:\n\`\`\`mermaid\n${fence}\n\`\`\`\nThen:\n~~~mermaid\n${bad}\n~~~` };
  });
  const { data } = await buildReviewPage(dir, join(await mkdtemp(join(tmpdir(), 'continuum-review-')), 'r.html'), ENV, null);
  const good = data.textDiagrams.find(d => d.source === fence), failed = data.textDiagrams.find(d => d.source === bad);
  assert.ok(good.svg.light.includes('&lt;img') && !good.svg.light.includes('<img'), 'an HTML label stays escaped text');
  assert.match(failed.error, /line 2/);
  assert.equal(failed.svg, undefined);
});

test('fences are found the way the page reads Markdown, and directives and clicks are dropped', () => {
  assert.deepEqual(mermaidFences('a\n```mermaid\nflowchart LR\n  x --> y\n```\n```js\nnot()\n```\n~~~ mermaid\nflowchart TB\n~~~'), ['flowchart LR\n  x --> y', 'flowchart TB']);
  assert.deepEqual(mermaidFences('no fences here'), []);
  assert.equal(cleanMermaidSource('%%{init: {}}%%\nflowchart LR\n  click a "x"\n  a --> b'), 'flowchart LR\n  a --> b');
});

test('the vendored Mermaid build must match its recorded SHA-256', async () => {
  const runtime = await loadMermaidRuntime();
  assert.equal(runtime.version, '13.0.0');
  const vendor = await mkdtemp(join(tmpdir(), 'continuum-vendor-'));
  const source = fileURLToPath(new URL('../../assets/vendor/', import.meta.url));
  await copyFile(join(source, 'mermaid.json'), join(vendor, 'mermaid.json'));
  await writeFile(join(vendor, 'mermaid.min.js'), runtime.code + '\n// changed');
  await assert.rejects(loadMermaidRuntime(vendor), /does not match its recorded SHA-256/);
});

test('Overview section renders 3-column layout with Severity, Issue details, Remediation', async () => {
  const dir = await evidence();
  const { target } = await buildReviewPage(dir, join(await mkdtemp(join(tmpdir(), 'continuum-review-')), 'r.html'), ENV, null);
  const html = await readFile(target, 'utf8');
  assert.ok(html.includes('Overview'), 'Overview section present');
  assert.ok(html.includes('ov-row'), '3-column row present');
  assert.ok(html.includes('ov-col'), 'column present');
  assert.ok(html.includes('Issue details'), 'Issue details column present');
  assert.ok(html.includes('Remediation'), 'Remediation column present');
  assert.ok(html.includes('Severity'), 'Severity column heading present');
  assert.ok(html.includes('Processing status') || html.includes('Issue ID'), 'Issue ID or status present');
});

test('risk assessment logic matches the console', async () => {
  const L = pageLogic(await readFile(TEMPLATE, 'utf8'));
  assert.equal(L.ratingStatusType('UNCERTAIN', 'verdict'), 'info');
  assert.equal(L.ratingStatusType('VERY_LOW', 'band'), 'info');
  assert.equal(L.ratingStatusType('HIGH', 'verdict'), undefined);
  assert.equal(L.factorValueLabel('OWN_SCOPE'), "Only the attacker's own scope");
  assert.equal(L.factorValueText({ value: false }), 'No');
  assert.equal(L.factorValueText({ value: 'SOMETHING_NEW' }), 'SOMETHING_NEW');
  assert.equal(L.factorValueText({}), '\u2014');
  assert.equal(L.basisLabel('NO_EVIDENCE_DEFAULT'), 'No evidence, default used');
  assert.equal(L.basisLabel('NEW_BASIS'), 'New basis');
  assert.equal(L.validationTerminalStatusLabel('ODD'), 'Unrecognized run status: ODD');
  assert.equal(L.effectLabel('ODD'), 'Unrecognized effect: ODD');
  assert.deepEqual(plain(L.factorTruncation('Kept text…(truncated 40 chars)')), { text: 'Kept text…', truncated: true, count: 9 });
  // Text that only restates typed facts is dropped; anything unrecognized keeps the whole string.
  const signal = { dimension: 'LIKELIHOOD_ASSESSMENT', computed: { likelihoodBand: 'HIGH', barriers: 1 }, exploitability: { verdict: 'EXPLOITABLE', reachedCrownJewels: true },
    conclusion: 'kind=exploitable; crown_jewels=True', confidenceReasoning: { summary: 'v2 likelihood over 4 preconditions; band=High', factors: ['likelihood=High (1 barrier(s))', 'A real reason.'] } };
  assert.deepEqual(plain(L.scoringNarrative(signal)), { factors: ['A real reason.'] });
  assert.equal(L.scoringNarrative({ ...signal, conclusion: 'kind=exploitable; new clause' }).conclusion, 'kind=exploitable; new clause');
  // Evidence level: unknown when no validation is linked, not established when the run recorded no proof.
  assert.deepEqual(plain(L.exploitabilityPresentation({ confidenceTier: 'BUILD_PROVEN', scriptable: true }).evidenceLevel),
    { label: 'Evidence level', value: 'Build proven', description: 'Proven against a build of your code.' });
  assert.equal(L.exploitabilityPresentation({ confidenceTier: 'BUILD_PROVEN' }, undefined, true).evidenceLevel.description, 'No validation proof was recorded.');
  assert.equal(L.exploitabilityPresentation({}, { terminalStatus: 'COMPLETED' }).evidenceLevel.description, 'This validation run recorded no proof.');
  assert.equal(L.exploitabilityPresentation({}, { terminalStatus: 'COMPLETED', perFindingResults: [{ exploitArtifact: {} }] }).evidenceLevel.value, undefined);
  assert.deepEqual(plain(L.validationTopEffect({ sourceAnalysis: { inferredEffect: 'DATA_LEAKED' } })), { value: 'DATA_LEAKED', inferred: true });
  assert.equal(L.validationTopEffect({ sourceAnalysis: {}, exploitArtifact: {} }), undefined);
  assert.equal(L.userInteractionPrecondition({ victimActionNeeded: { value: true } }).value, true);
  // Signal presentation: shared basis, factor order, and the computed facts a rating panel leaves out.
  const p = L.signalPresentation({ dimension: 'LIKELIHOOD_ASSESSMENT', computed: { likelihoodBand: 'MODERATE', barriers: 2 },
    preconditions: { reachableFromAttacker: { value: true, basis: 'CODE' }, accessLevel: { value: 'NONE', basis: 'CODE' } } });
  assert.deepEqual(plain([p.label, p.assessment, p.recognizedRating, p.bandType, p.sharedBasis, p.presentBases, p.missingBasis]),
    ['Likelihood', 'Moderate', true, 'warning', null, ['CODE'], true]);
  assert.deepEqual(plain(p.factors.map(f => f[0])), ['Reachable from attacker', 'Non-default configuration required', 'Required access', 'User interaction required']);
  assert.deepEqual(plain(p.computedItems), [{ label: 'Exploit barriers', value: '2' }]);
  const other = L.signalPresentation({ dimension: 'NETWORK_EXPOSURE', computed: { impactBand: 'LOW' }, exploitability: { scriptable: false } });
  assert.deepEqual(plain([other.label, other.assessment, other.ratingPanel, other.computedItems, other.exploitItems]),
    ['Network exposure', 'Low', false, [{ label: 'Impact band', value: 'Low' }], [{ label: 'Scriptable', value: 'No' }]]);
});

test('validation evidence logic matches the console', async () => {
  const L = pageLogic(await readFile(TEMPLATE, 'utf8'));
  assert.equal(L.flowVerdictLabel('DENIED'), 'Denied');
  assert.equal(L.flowVerdictLabel('ODD'), 'Unrecognized flow verdict: ODD');
  assert.equal(L.httpMethodLabel('TRACE'), 'Unrecognized HTTP method: TRACE');
  assert.equal(L.validationVerdictLabel('ODD'), 'Unrecognized verdict: ODD');
  assert.equal(L.validationProofLabel({ executedProof: {}, exploitArtifact: {} }), 'Executed proof, HTTP request');
  assert.equal(L.validationProofLabel({ perFindingResults: [{ exploitArtifact: {} }] }), 'Proof available by finding');
  assert.equal(L.referenceProblemLabel('unlisted'), 'A referenced validation result is not in the artifact list.');
  assert.equal(L.formatJsonOutput('{"a":[1,2],"b":{}}'), '{\n  "a": [\n    1,\n    2\n  ],\n  "b": {}\n}');
  assert.equal(L.formatJsonOutput('{"n": 1.0e10}'), '{\n  "n": 1.0e10\n}', 'number spelling kept');
  assert.equal(L.formatJsonOutput('not json'), undefined);
  assert.equal(L.executedProofFileName('iss/1'), 'l2-proof-iss_1.json');
  assert.deepEqual(JSON.parse(L.executedProofDownloadText({ code: { proofCode: [{ content: 'x' }] }, extra: 1 }, 'iss-1', 'env-1')),
    { kind: 'continuum.l2-executed-proof', version: 1, issueId: 'iss-1', environmentId: 'env-1', executedProof: { code: { proofCode: [{ content: 'x' }] }, extra: 1 } });
  const val = (id, evidence) => ({ artifact: { artifactId: id, artifactType: 'VALIDATION_EVIDENCE' }, data: { body: { validationEvidence: evidence } } });
  const signal = id => ({ artifact: { artifactId: 'e', artifactType: 'EVIDENCE' }, data: { body: { prevalidationSignals: { signals: [
    { dimension: 'EXPLOITABILITY', exploitability: { verdict: 'EXPLOITABLE', sourceValidationArtifactId: id } }] } } } });
  const proof = { exploitable: 'EXPLOITABLE', terminalStatus: 'COMPLETED', executedProof: { observedEffect: 'DATA_LEAKED' } };
  // A single linked result shows its proof without repeating the run summary.
  const linked = plain(L.validationSectionModel({ issue: {}, artifacts: [val('v1', proof), signal('v1')] }));
  assert.deepEqual(linked.results.map(r => [r.linked, r.showVerdict, r.showSummary, r.notEstablished, r.body, !!r.executedProof]), [[true, false, false, false, 'view', true]]);
  // An unreferenced result is shown with its summary and marked as not the risk source.
  const unlinked = plain(L.validationSectionModel({ issue: {}, artifacts: [val('v1', proof)] }));
  assert.deepEqual(unlinked.results.map(r => [r.linked, r.showSummary, r.notEstablished]), [[false, true, true]]);
  assert.equal(unlinked.otherResultsNote, false);
  // A verdict that disagrees with the risk signal is called out.
  const disagree = plain(L.validationSectionModel({ issue: {}, artifacts: [val('v1', { ...proof, exploitable: 'NOT_EXPLOITABLE' }), signal('v1')] }));
  assert.equal(disagree.results[0].showVerdict, true);
  // An empty no-source run already explained in Risk assessment is not repeated.
  const empty = { exploitable: 'UNCERTAIN', terminalStatus: 'NO_SOURCE_AVAILABLE' };
  const suppressed = plain(L.validationSectionModel({ issue: {}, artifacts: [val('v1', empty)] }, 'v1'));
  assert.deepEqual([suppressed.suppressedSole, suppressed.results.length], [true, 0]);
  // A reference to an artifact that is not listed is a problem, and other results are labelled as substitutes.
  const missing = plain(L.validationSectionModel({ issue: {}, artifacts: [val('v1', proof), signal('v9')] }));
  assert.deepEqual([missing.selection.problems, missing.otherResultsNote], [['unlisted'], true]);
});

test('remediation section logic matches the console', async () => {
  const L = pageLogic(await readFile(TEMPLATE, 'utf8'));
  const pr = { status: 'SUCCEEDED', target: { github: { owner: 'o', repository: 'r', pullRequestNumber: 3 } } };
  assert.equal(L.remediationNextStep(pr, true), 'Review and merge the linked pull request in GitHub.');
  assert.equal(L.remediationNextStep({ ...pr, changeRequest: { state: 'CLOSED' } }, true),
    'The linked pull request was closed without being merged. Review and apply the patch manually if it is still needed.');
  assert.equal(L.remediationNextStep({ status: 'SKIPPED' }, true), 'Review and apply the patch in your codebase.');
  assert.equal(L.remediationNextStep(undefined, false), undefined);
  assert.equal(L.patchFileName(' my repo/../x ', 'iss-1'), 'my-repo-..-x.patch');
  assert.equal(L.patchFileName('--', 'iss-1'), 'iss-1.patch');
  assert.equal(L.patchFileName(undefined, undefined), 'patch.patch');
  const patch = (status, extra) => ({ artifact: { artifactId: 'p', artifactType: 'PATCH', createdAt: new Date('2026-12-16T10:00:00Z') },
    data: { body: { patch: { patch: 'diff', format: 'GIT_DIFF', sizeBytes: 2048, delivery: { status, ...extra } } } } });
  assert.deepEqual(plain(L.remediationOverallStatus({ issue: { status: 'COMPLETED' }, artifacts: [] })), { type: 'stopped', label: 'Not actioned' });
  assert.deepEqual(plain(L.remediationOverallStatus({ issue: { status: 'COMPLETED', summary: 'Do x' }, artifacts: [] })), { type: 'info', label: 'Summary available' });
  assert.deepEqual(plain(L.remediationOverallStatus({ issue: { status: 'CREATED' }, artifacts: [] })), { type: 'not-started', label: 'Not started' });
  assert.deepEqual(plain(L.remediationOverallStatus({ issue: { status: 'COMPLETED', patchDelivery: { status: 'SKIPPED' } }, artifacts: [patch('SKIPPED')] })), { type: 'info', label: 'Delivery skipped' });
  const header = L.remediationHeader({ issue: { status: 'COMPLETED', patchDelivery: { status: 'SUCCEEDED' } }, artifacts: [patch('SUCCEEDED', { target: { s3: { bucket: 'b', key: 'k' } } })] });
  assert.deepEqual([header.deliveredInPatchHeader, header.helper, header.failedWithoutPatch], [true, 'Review and apply the patch in your codebase.', false]);
  assert.equal(L.remediationHeader({ issue: { status: 'FAILED' }, artifacts: [] }).failedWithoutPatch, true);
  const info = plain(L.patchInformation(patch('SUCCEEDED', { target: { s3: { bucket: 'b', key: 'k', version: 'v1' } } })));
  assert.deepEqual(info.facts.map(f => f.label), ['Created', 'Patch format', 'Patch size', 'Delivery']);
  assert.deepEqual([info.destination, info.objectVersion], [{ copy: 's3://b/k' }, 'v1']);
});

test('contributing findings logic matches the console', async () => {
  const L = pageLogic(await readFile(TEMPLATE, 'utf8'));
  assert.deepEqual([L.findingSeverityLabel(L.findingSeverityId('FATAL')), L.findingSeverityIndicator(4), L.findingSeverityIndicator(0), L.findingSeverityLabel(undefined)],
    ['Fatal', 'error', undefined, '\u2014']);
  assert.equal(L.findingTypeLabel('CUSTOMER_CODE_VULN'), 'Submitted by you');
  assert.equal(L.findingStatusLabel('DISCARDED'), 'Not actionable');
  assert.equal(L.findingStatusLabel('SUBMITTED', { type: 'CUSTOMER_CODE_VULN' }), 'Submitted');
  assert.equal(L.findingTitle({ findingId: 'f1', title: ' ' }), 'f1');
  assert.equal(L.findingDocument({ findingId: 'f1' }), undefined, 'a record without a title is not readable');
  const scanner = L.findingDocument({ title: 'T', cweIds: ['CWE-79', 'CWE-80'], filePath: 'a.js', lineNumber: 3, endLine: 5, mitigation: 'Escape it.' });
  assert.deepEqual(plain(L.findingCwes(scanner)), ['CWE-79', 'CWE-80']);
  assert.equal(L.findingLocationLabel(scanner.vulnerabilities[0].locations[0]), 'a.js:3-5');
  assert.equal(L.findingLocationLabel({ startLine: 2 }), 'Line 2');
  const ocsf = L.findingDocument({ title: 'T', vulnerabilities: [{ cweId: 'CWE-1', additionalCweIds: ['CWE-1', 'CWE-2'] }], resources: [{ uid: 'u1' }, { name: 'svc', uid: 'u2' }] });
  assert.deepEqual(plain([L.findingCwes(ocsf), L.findingResources(ocsf)]), [['CWE-1', 'CWE-2'], ['u1', 'svc']]);
  const rows = L.contributingFindingRows({ findingIds: ['f1', 'f2', 'f1'], findings: [{ findingId: 'f1', title: 'One' }, { findingId: 'f2', missing: true }] });
  assert.deepEqual(plain(rows.map(r => [r.finding.findingId, r.unavailable, !!r.document])), [['f1', false, true], ['f2', true, false]]);
});

test('the risk assessment picks the console state for each kind of evidence', async () => {
  const { riskAssessment } = pageLogic(await readFile(TEMPLATE, 'utf8'));
  const state = (issue, artifacts) => { const r = riskAssessment({ issue, artifacts }); return [r.missingState, r.riskNotAssessed, r.explanation ?? null, r.validationResultsAbsent]; };
  assert.deepEqual(state({ status: 'CREATED' }, []), ['not-assessed-yet', false,
    'This issue is queued or in progress. No assessment has been returned for these dimensions yet. Review Contributing findings below.', true]);
  assert.deepEqual(state({ status: 'COMPLETED' }, []), ['not-assessed', false,
    'Not enough assessment information was returned to assess these dimensions. Review Contributing findings below.', true]);
  const noSource = { artifact: { artifactId: 'v1', artifactType: 'VALIDATION_EVIDENCE' }, data: { body: { validationEvidence: { exploitable: 'UNCERTAIN', terminalStatus: 'NO_SOURCE_AVAILABLE' } } } };
  assert.deepEqual(state({ status: 'COMPLETED' }, [noSource]), ['not-assessed', true, null, false]);
  const unreadable = { artifact: { artifactId: 'e1', artifactType: 'EVIDENCE' }, data: { body: { raw: {} } } };
  assert.equal(state({ status: 'COMPLETED' }, [unreadable])[0], 'unavailable');
});

const PATCH_DIFF = 'diff --git a/x.js b/x.js\n--- a/x.js\n+++ b/x.js\n@@ -1 +1 @@\n-old()\n+new()\n';
const ART_PATCH = { artifactId: 'art-p1', artifactType: 'PATCH', mediaType: 'text/x-diff', producer: { agent: 'patch-agent-v1' }, createdAt: '2026-12-16T10:00:00Z',
  body: { patch: { patch: PATCH_DIFF, patchSha256: createHash('sha256').update(PATCH_DIFF).digest('hex'), repositoryName: 'repo-a', format: 'GIT_DIFF', delivery: { status: 'SKIPPED' } } } };
const ART_PATCH2 = { artifactId: 'art-p2', artifactType: 'PATCH', mediaType: 'text/x-diff', producer: { agent: 'patch-agent-v1' }, createdAt: '2026-12-15T10:00:00Z',
  body: { patch: { patch: PATCH_DIFF, patchSha256: createHash('sha256').update(PATCH_DIFF).digest('hex'), repositoryName: 'repo-b', format: 'GIT_DIFF', delivery: { status: 'FAILED' } } } };
const ART_VAL = { artifactId: 'art-v1', artifactType: 'VALIDATION_EVIDENCE', mediaType: 'application/json', producer: { agent: 'validation-agent-v1' }, createdAt: '2026-12-16T11:00:00Z',
  body: { validationEvidence: { exploitable: 'EXPLOITABLE', terminalStatus: 'COMPLETED', flowVerdicts: [], exploitArtifact: { payload: 'x=1', targetUrl: 'http://localhost/', httpMethod: 'GET', headers: { Accept: '*/*', Authorization: 'Bearer tok', Cookie: 'sid=abc' }, responseStatus: 200, responseSnippet: 'ok', effect: 'DATA_LEAKED' }, perFindingResults: [{ findingId: 'fnd-iss-a', exploitable: 'EXPLOITABLE', reasoningChain: [], exploitArtifact: { payload: 'y', headers: { 'X-Api-Key': 'secret' } } }] } } };
const ART_SIG = { artifactId: 'art-s1', artifactType: 'EVIDENCE', mediaType: 'application/json', producer: { agent: 'prevalidation_issue_enricher' }, createdAt: '2026-12-15T08:00:00Z',
  body: { prevalidationSignals: { signals: [{ dimension: 'EXPLOITABILITY', signalStrength: 'STRONG', conclusion: 'Reached.', exploitability: { verdict: 'EXPLOITABLE', confidenceTier: 'SOURCE_READ', scriptable: false }, producerId: 'prevalidation_issue_enricher' }] } } };
const ART_SIG_RAW = { artifactId: 'art-s2', artifactType: 'EVIDENCE', mediaType: 'application/json', producer: { agent: 'narrative-agent' }, createdAt: '2026-12-15T07:00:00Z',
  body: { raw: 'This issue was identified by static analysis.' } };
const ART_LIST_ISS_A = { items: [
  { artifactId: 'art-p1', artifactType: 'PATCH', producer: { agent: 'patch-agent-v1' }, createdAt: '2026-12-16T10:00:00Z' },
  { artifactId: 'art-p2', artifactType: 'PATCH', producer: { agent: 'patch-agent-v1' }, createdAt: '2026-12-15T10:00:00Z' },
  { artifactId: 'art-v1', artifactType: 'VALIDATION_EVIDENCE', producer: { agent: 'validation-agent-v1' }, createdAt: '2026-12-16T11:00:00Z' },
  { artifactId: 'art-s1', artifactType: 'EVIDENCE', producer: { agent: 'prevalidation_issue_enricher' }, createdAt: '2026-12-15T08:00:00Z' },
  { artifactId: 'art-s2', artifactType: 'EVIDENCE', producer: { agent: 'narrative-agent' }, createdAt: '2026-12-15T07:00:00Z' }
] };

async function evidenceWithArtifacts(extraChange = () => {}) {
  return evidence(files => {
    // Write list and detail files for iss-a
    files['review/artifacts/iss-a/list.json'] = ART_LIST_ISS_A;
    files['review/artifacts/iss-a/art-p1.json'] = ART_PATCH;
    files['review/artifacts/iss-a/art-p2.json'] = ART_PATCH2;
    files['review/artifacts/iss-a/art-v1.json'] = ART_VAL;
    files['review/artifacts/iss-a/art-s1.json'] = ART_SIG;
    files['review/artifacts/iss-a/art-s2.json'] = ART_SIG_RAW;
    // Drop the old per-type files so they cannot interfere
    files['review/patches/iss-a.json'] = undefined;
    files['review/validation/iss-a.json'] = undefined;
    files['review/signals/iss-a.json'] = undefined;
    // Finding detail for iss-a
    files['review/findings/fnd-iss-a.json'] = {
      findingId: 'fnd-iss-a', environmentId: ENV, createdIssueId: 'iss-a',
      type: 'SOFTWARE_VULNERABILITY', title: 'Finding iss-a', severity: 'HIGH',
      source: 'Continuum', sourceFindingId: 'src-1', reportedAt: '2026-12-16T00:00:00Z',
      status: 'CONFIRMED', statusUpdatedAt: '2026-12-16T00:00:00Z', createdAt: '2026-12-16T00:00:00Z',
      summary: 'Summary', filePath: 'app.js', lineNumber: 1, scanRunId: 'scan-1',
      cweIds: ['CWE-200'], validation: { verdict: 'TRUE_POSITIVE', rationale: 'Because.', confidence: 0.9, evidence: [{ file: 'app.js', line: 1, snippet: 'code' }] }
    };
    // Environment record
    files['review/environment.json'] = { environmentId: ENV, name: 'demo', configuration: { codeConfiguration: { environmentConfiguration: { patchCreationPolicy: 'ENABLED' } } } };
    extraChange(files);
  });
}

test('new artifact list drives patch/validation/signals derivation and embeds artifacts+findings+environment', async () => {
  const dir = await evidenceWithArtifacts();
  const data = await buildReviewData(dir, ENV, null);
  const a = data.issues[0];

  // Derivation from artifacts: newest PATCH = art-p1 (2026-12-16 > 2026-12-15)
  assert.equal(a.patch?.repositoryName, 'repo-a', 'newest PATCH artifact chosen');
  // Validation from art-v1
  assert.equal(a.validation?.exploitable, 'EXPLOITABLE');
  // Both EVIDENCE artifacts are embedded as listed; the page decides which it can read
  assert.deepEqual(a.artifacts.filter(x => x.artifactType === 'EVIDENCE').map(x => x.artifactId), ['art-s1', 'art-s2']);

  // artifacts field present, in list order
  assert.ok(Array.isArray(a.artifacts), 'artifacts field present');
  assert.equal(a.artifacts.length, 5);
  assert.equal(a.artifacts[0].artifactId, 'art-p1');
  assert.equal(a.artifacts[0].missing, false);
  assert.equal(a.artifacts[0].body?.patch?.repositoryName, 'repo-a');

  // Credential headers hidden in VALIDATION_EVIDENCE body
  const valArt = a.artifacts.find(x => x.artifactId === 'art-v1');
  assert.ok(valArt, 'validation evidence artifact present');
  const headers = valArt.body.validationEvidence.exploitArtifact.headers;
  assert.equal(headers.Accept, '*/*', 'non-sensitive header kept');
  assert.equal(headers.Authorization, null, 'Authorization hidden');
  assert.equal(headers.Cookie, null, 'Cookie hidden');
  // Per-finding exploit headers hidden too
  const pfHeaders = valArt.body.validationEvidence.perFindingResults[0].exploitArtifact.headers;
  assert.equal(pfHeaders['X-Api-Key'], null, 'X-Api-Key hidden in perFinding exploit');

  // findings field: one entry per findingId
  assert.ok(Array.isArray(a.findings), 'findings field present');
  assert.equal(a.findings.length, 1);
  assert.equal(a.findings[0].findingId, 'fnd-iss-a');
  assert.equal(a.findings[0].type, 'SOFTWARE_VULNERABILITY');
  assert.equal(a.findings[0].missing, undefined, 'found finding has no missing flag');

  // environment top-level
  assert.deepEqual(data.environment, { patchCreationPolicy: 'ENABLED' });

  // issues without an artifact list or saved artifacts embed none; findings list may have missing entries
  const b = data.issues[1];
  assert.deepEqual(b.artifacts, []);
  // iss-b has findingIds but no detail file on disk — shows as missing entry
  assert.ok(Array.isArray(b.findings));
  assert.equal(b.findings[0].findingId, 'fnd-iss-b');
  assert.equal(b.findings[0].missing, true);
});

test('old files still work when no artifact list is present (backward compatibility)', async () => {
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null);
  const a = data.issues[0];
  // Old patch file still used
  assert.equal(a.patch?.repositoryName, 'demo');
  // Old validation file still used
  assert.equal(a.validation?.exploitable, 'EXPLOITABLE');
  // The saved single artifacts stand in for the artifact list
  assert.deepEqual(a.artifacts.map(x => [x.artifactId, x.artifactType, x.missing]), [['art-1', 'PATCH', false], ['art-2', 'VALIDATION_EVIDENCE', false], ['art-3', 'EVIDENCE', false]]);
  assert.equal(a.artifacts[1].body.validationEvidence.exploitArtifact.headers.Authorization, null, 'credential headers are hidden');
  assert.deepEqual(data.issues[1].artifacts, []);
  assert.equal(data.environment, null);
});

test('artifacts list: missing detail file recorded as missing:true, does not block build', async () => {
  const dir = await evidenceWithArtifacts(files => {
    delete files['review/artifacts/iss-a/art-p2.json'];  // art-p2 listed but no detail
  });
  const data = await buildReviewData(dir, ENV, null);
  const a = data.issues[0];
  const p2 = a.artifacts.find(x => x.artifactId === 'art-p2');
  assert.ok(p2, 'art-p2 present in list');
  assert.equal(p2.missing, true, 'listed-but-unread marked missing');
  assert.equal(p2.body, undefined, 'no body when missing');
  // Derivation falls through to art-p1 (still readable)
  assert.equal(a.patch?.repositoryName, 'repo-a');
});

test('unlisted artifact detail file is an error', async () => {
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(files => {
    files['review/artifacts/iss-a/art-extra.json'] = { artifactId: 'art-extra', artifactType: 'PATCH' };
  }), ENV, null), /unlisted artifact art-extra/);
});

test('environment.json mismatch is rejected', async () => {
  await assert.rejects(buildReviewData(await evidence(files => {
    files['review/environment.json'] = { environmentId: 'env-other', name: 'x' };
  }), ENV, null), /review\/environment\.json is for env-other/);
});

test('finding mismatch in findingId or environmentId is rejected', async () => {
  await assert.rejects(buildReviewData(await evidence(files => {
    files['review/findings/fnd-iss-a.json'] = { findingId: 'fnd-other', environmentId: ENV };
  }), ENV, null), /has findingId fnd-other, expected fnd-iss-a/);
  await assert.rejects(buildReviewData(await evidence(files => {
    files['review/findings/fnd-iss-a.json'] = { findingId: 'fnd-iss-a', environmentId: 'env-other' };
  }), ENV, null), /belongs to env-other/);
});

test('finding missing from disk yields {findingId, missing:true} in findings array', async () => {
  // fnd-iss-a not on disk → missing entry
  const dir = await evidence();
  const data = await buildReviewData(dir, ENV, null);
  const a = data.issues[0];
  assert.ok(Array.isArray(a.findings));
  assert.equal(a.findings.length, 1);
  assert.equal(a.findings[0].findingId, 'fnd-iss-a');
  assert.equal(a.findings[0].missing, true);
});

test('artifact list nextToken is rejected', async () => {
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(files => {
    files['review/artifacts/iss-a/list.json'] = { items: [], nextToken: 'more' };
  }), ENV, null), /without a nextToken/);
});

test('artifact list with duplicate artifactId is rejected', async () => {
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(files => {
    files['review/artifacts/iss-a/list.json'] = { items: [
      { artifactId: 'art-p1', artifactType: 'PATCH', createdAt: '2026-12-16T10:00:00Z' },
      { artifactId: 'art-p1', artifactType: 'PATCH', createdAt: '2026-12-15T10:00:00Z' }
    ] };
  }), ENV, null), /repeated artifactId art-p1/);
});

test('artifact detail artifactId mismatch is rejected', async () => {
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(files => {
    files['review/artifacts/iss-a/art-p1.json'] = { ...ART_PATCH, artifactId: 'art-wrong' };
  }), ENV, null), /has artifactId art-wrong, expected art-p1/);
});

test('new artifacts beat old individual files for derivation when both are present', async () => {
  // Keep old files AND add new artifacts list; artifacts list must win
  const dir = await evidence(files => {
    files['review/artifacts/iss-a/list.json'] = { items: [
      { artifactId: 'art-p1', artifactType: 'PATCH', producer: { agent: 'patch-agent-v1' }, createdAt: '2026-12-16T10:00:00Z' }
    ] };
    // New patch has different repositoryName than the old file (which has 'demo')
    files['review/artifacts/iss-a/art-p1.json'] = { ...ART_PATCH, body: { patch: { ...ART_PATCH.body.patch, repositoryName: 'from-artifacts' } } };
  });
  const data = await buildReviewData(dir, ENV, null);
  assert.equal(data.issues[0].patch?.repositoryName, 'from-artifacts', 'artifact list wins over old file');
});


test('a trace folder with no usable entry for this environment starts from no grades', async () => {
  const trace = await mkdtemp(join(tmpdir(), 'continuum-trace-'));
  await mkdir(join(trace, 'reviews', ENV), { recursive: true });
  await writeFile(join(trace, 'reviews', ENV, '2026-12-17T00-00-00-000Z.json'), JSON.stringify({ schemaVersion: 1, environmentId: 'env-other', grades: [] }));
  await writeFile(join(trace, 'reviews', ENV, '2026-12-16T00-00-00-000Z.json'), 'not json');
  assert.equal(await latestTraceEntry(trace, ENV), null);
});

test('artifact files share one size limit that admits the largest accepted patch', async () => {
  // A 3 MiB patch is within the patch limit and must load from the artifact list.
  const big = 'diff --git a/x.js b/x.js\n--- a/x.js\n+++ b/x.js\n@@ -1 +1 @@\n-old()\n+' + 'n'.repeat(3 * 1024 * 1024) + '\n';
  const dir = await evidenceWithArtifacts(f => {
    f['review/artifacts/iss-a/art-p1.json'] = { ...ART_PATCH, body: { patch: { ...ART_PATCH.body.patch, patch: big, patchSha256: undefined } } };
  });
  const data = await buildReviewData(dir, ENV, null);
  assert.equal(data.issues[0].patch.bytes, Buffer.byteLength(big, 'utf8'));
  // Past the artifact limit, both the artifact-list file and a single saved file are refused the same way.
  const huge = { artifactId: 'art-p1', artifactType: 'PATCH', body: { raw: 'x'.repeat(10 * 1024 * 1024 + 1) } };
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(f => { f['review/artifacts/iss-a/art-p1.json'] = huge; }), ENV, null), /art-p1\.json is larger than 10485760 bytes/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review/patches/iss-a.json'] = huge; }), ENV, null), /iss-a\.json is larger than 10485760 bytes/);
});

test('pattern-checked fields must be strings, not numbers or arrays that read like one', async () => {
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].region = ['us-east-1']; }), ENV, null), /region is malformed/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].paths[0].id = ['P1']; }), ENV, null), /paths\[0\]\.id must look like P1/);
  await assert.rejects(buildReviewData(await evidence(f => { f['issues.json'].items[1].issueId = 12345; }), ENV, null), /missing, malformed or repeated issueId/);
});

test('a finding ID that could name a path outside review/findings is refused', async () => {
  for (const bad of ['../../review-input', 'fnd/../x', 42]) {
    await assert.rejects(buildReviewData(await evidence(f => { f['issues.json'].items[0].findingIds = [bad]; }), ENV, null), /finding ID .* is missing or malformed/);
  }
});

test('a malformed artifact body is reported against the file it was read from', async () => {
  const bad = f => { f['review/artifacts/iss-a/art-p1.json'] = { ...ART_PATCH, body: { raw: 'not a patch' } }; f['review/artifacts/iss-a/art-p2.json'] = undefined;
    f['review/artifacts/iss-a/list.json'] = { items: ART_LIST_ISS_A.items.filter(x => x.artifactId !== 'art-p2') }; };
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(bad), ENV, null), /review\/artifacts\/iss-a\/art-p1\.json is not a PATCH/);
  await assert.rejects(buildReviewData(await evidenceWithArtifacts(f => { f['review/artifacts/iss-a/art-v1.json'] = { ...ART_VAL, body: { raw: 'x' } }; }), ENV, null),
    /review\/artifacts\/iss-a\/art-v1\.json is not a VALIDATION_EVIDENCE/);
  await assert.rejects(buildReviewData(await evidence(f => { f['review/patches/iss-a.json'] = { body: { raw: 'x' } }; }), ENV, null), /review\/patches\/iss-a\.json is not a PATCH/);
});

test('diagram labels may say "data:" in prose, but script and data URLs are refused', async () => {
  const graph = label => ({ title: 'Paths', mermaid: `flowchart TB\n  v["Visitor"] -->|"P1"| y["${label}"]` });
  for (const ok of ['User metadata: PII', 'Data: users and orders', 'Stores data: names']) {
    const data = await buildReviewData(await evidence(f => { f['review-input.json'].diagrams = [graph(ok)]; }), ENV, null);
    assert.equal(data.diagrams.length, 1, ok);
  }
  for (const bad of ['data:text/html,<b>', 'data:,hi', 'data:;base64,aGk=', 'JavaScript:alert(1)', 'vbscript:x']) {
    await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].diagrams = [graph(bad)]; }), ENV, null), /script or data URLs|HTML elements/, bad);
  }
});

test('paths must be a list', async () => {
  for (const paths of [{ id: 'P1' }, 'P1', Array.from({ length: 201 }, (_, i) => ({ id: `P${i + 1}`, summary: 'x' }))]) {
    await assert.rejects(buildReviewData(await evidence(f => { f['review-input.json'].paths = paths; }), ENV, null), /paths must be a list of at most 200 paths/);
  }
});
