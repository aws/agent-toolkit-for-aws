#!/usr/bin/env node
// Build the self-contained Continuum review page from evidence already saved on disk.
// Usage: node build-review-page.mjs <reports-dir> <out.html> --environment-id <id> [--trace-dir <dir>]
// Reads review-input.json, issues.json, newest-findings.json,
// review/{issues,patches,validation,signals,artifacts,findings}/<issue-id>.json and review/environment.json
// under <reports-dir>, and the newest recorded grades under <trace-dir>/reviews/<environment-id>/.
// Service text is copied unchanged and rendered by the page as text. Writes <out.html> owner-only (0600).
// No network, AWS or repository code access.
import { createHash, randomBytes } from 'node:crypto';
import { lstat, readdir, readFile, rename, unlink, writeFile } from 'node:fs/promises';
import { basename, dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import vm from 'node:vm';
import { isId, matches, STATES, CONTINUUM_SEVERITIES, defaultTraceDir, validateGrade } from './record-grades.mjs';

const TEMPLATE = fileURLToPath(new URL('../assets/review-page.html', import.meta.url));
const MAX_INPUT_BYTES = 64 * 1024 * 1024;
const MAX_PATCH_BYTES = 5 * 1024 * 1024;
const MAX_TOTAL_PATCH_BYTES = 20 * 1024 * 1024;
const MAX_ISSUES = 5000;
// One saved get-code-issue-artifact file, from the artifact list or a single saved file alike. Twice the patch
// limit, so the largest patch the page accepts still fits once JSON escapes its newlines and quotes.
const MAX_ARTIFACT_BYTES = 2 * MAX_PATCH_BYTES;
const MAX_FINDING_BYTES = 512 * 1024;
const MAX_ARTIFACTS_PER_ISSUE = 200;
const MAX_TOTAL_EMBEDDED_BYTES = 25 * 1024 * 1024;
const PATH_ID = /^P\d{1,4}$/;
// Which Continuum validation verdict each reported state requires.
const STATE_VERDICTS = { open: ['TRUE_POSITIVE'], probably_fixed: ['TRUE_POSITIVE'], mitigated: ['BENIGN_TRUE_POSITIVE'], ruled_out: ['FALSE_POSITIVE'], needs_review: ['NEEDS_REVIEW', undefined] };

class InputError extends Error {}
const fail = message => { throw new InputError(message); };
const text = (value, max, where) => {
  if (value === undefined || value === null) return null;
  if (typeof value !== 'string' || value.length > max) fail(`${where} must be text of at most ${max} characters.`);
  return value;
};
const strings = (value, maxItems, maxLength, where) => {
  if (value === undefined || value === null) return [];
  if (!Array.isArray(value) || value.length > maxItems || !value.every(v => typeof v === 'string' && v.length <= maxLength)) fail(`${where} must be a list of at most ${maxItems} short strings.`);
  return value;
};

async function readJson(path, { optional = false, maxBytes = MAX_INPUT_BYTES } = {}) {
  const info = await lstat(path).catch(error => { if (error.code === 'ENOENT') return null; throw error; });
  if (!info) { if (optional) return undefined; fail(`Missing ${path}.`); }
  if (!info.isFile()) fail(`Refusing to read ${path}: it is not a regular file.`);
  if (info.size > maxBytes) fail(`${path} is larger than ${maxBytes} bytes.`);
  try { return JSON.parse(await readFile(path, 'utf8')); } catch { fail(`${path} is not valid JSON.`); }
}
// Every file named after a Continuum ID is reached through here, so an ID can never name a path outside
// its folder. IDs come from saved service responses and are untrusted.
function idFile(dir, id, what) {
  if (!isId(id)) fail(`${what} ${JSON.stringify(id)} is missing or malformed.`);
  return join(dir, `${id}.json`);
}

// Every saved artifact file is read with the same size limit, whichever folder it came from.
function readArtifact(path) {
  return readJson(path, { optional: true, maxBytes: MAX_ARTIFACT_BYTES });
}

// Diagrams are Mermaid flowcharts, the same text the status report writes. Mermaid renders
// them in the page with securityLevel 'strict'; these checks keep the input to plain flowcharts.
const MERMAID_HEADER = /^\s*(?:flowchart|graph)\s+(?:TB|TD|BT|RL|LR)\s*$/;
const MERMAID_REFUSED = [
  [/^\s*%%\{/m, 'configuration directives (%%{ … }%%)'],
  [/^\s*click\s/m, 'click handlers'],
  // A scheme only at the start of a word, and data: only in URL form (data:text/html,… data:,… data:;base64,…),
  // so prose such as "User metadata: PII" or "Data: users" stays allowed.
  [/\b(?:javascript|vbscript):|\bdata:(?:[\w.+-]+\/[\w.+-]+)?[;,]/i, 'script or data URLs'],
  [/<\s*\/?\s*(?:script|iframe|object|embed|img|a|style|foreignObject)\b/i, 'HTML elements'],
  [/^\s*(?:classDef|style|linkStyle)\b[^\n]*url\s*\(/im, 'url() in styles']
];
export function validateMermaid(source, where) {
  if (typeof source !== 'string' || !source.trim() || source.length > 20000) fail(`${where} must be Mermaid flowchart text of at most 20000 characters.`);
  const first = source.split('\n').find(line => line.trim() && !line.trim().startsWith('%%'));
  if (!MERMAID_HEADER.test(first || '')) fail(`${where} must start with a flowchart header such as "flowchart TB".`);
  for (const [pattern, what] of MERMAID_REFUSED) if (pattern.test(source)) fail(`${where} must not contain ${what}.`);
  return source;
}
export function validateDiagrams(diagrams, knownPaths) {
  if (diagrams === undefined) return [];
  if (!Array.isArray(diagrams) || diagrams.length > 8) fail('diagrams must be a list of at most 8 diagrams.');
  return diagrams.map((d, i) => {
    const where = `diagrams[${i}]`;
    if (!d || typeof d !== 'object') fail(`${where} must be an object.`);
    const title = text(d.title, 120, `${where}.title`) || fail(`${where}.title is required.`);
    const mermaid = validateMermaid(d.mermaid, `${where}.mermaid`);
    // Path IDs in edge labels (|P1, P2: …|) drive the page's filter; each must be a described path.
    for (const label of mermaid.match(/\|[^|\n]*\|/g) || []) {
      for (const p of label.match(/\bP\d{1,4}\b/g) || []) if (knownPaths.size && !knownPaths.has(p)) fail(`${where}.mermaid names unknown path ${p}.`);
    }
    return { title, mermaid };
  });
}

// The pinned, unmodified Mermaid build shipped beside the template. Its SHA-256 must match the
// provenance record, so a changed file is refused rather than run.
const MERMAID_DIR = fileURLToPath(new URL('../assets/vendor/', import.meta.url));
export async function loadMermaidRuntime(dir = MERMAID_DIR) {
  const provenance = JSON.parse(await readFile(join(dir, 'mermaid.json'), 'utf8'));
  const code = await readFile(join(dir, provenance.file), 'utf8');
  const sha = createHash('sha256').update(code, 'utf8').digest('hex');
  if (sha !== provenance.fileSha256) throw new Error(`The vendored Mermaid build does not match its recorded SHA-256 (${provenance.fileSha256}).`);
  return { code, version: provenance.version };
}

// Mermaid draws every diagram while the page is built, in a bare vm context with no DOM, so the page
// carries finished SVG and no renderer. 'strict' escapes labels and disables click handlers; labels are
// SVG text, never HTML. Each diagram is drawn once per page theme.
const MERMAID_THEMES = { light: 'neutral', dark: 'dark' };
const MAX_TEXT_DIAGRAMS = 200;
// Mermaid's own logging is dropped; render errors still reach the build as exceptions.
const ignore = () => {};
const quiet = { log: ignore, info: ignore, warn: ignore, error: ignore, debug: ignore, trace: ignore };
export async function loadMermaid(dir = MERMAID_DIR) {
  const { code } = await loadMermaidRuntime(dir);
  const context = vm.createContext({ console: quiet, setTimeout, clearTimeout, queueMicrotask, structuredClone, TextEncoder, TextDecoder, URL, performance });
  context.globalThis = context;
  vm.runInContext(code, context, { filename: 'mermaid.min.js' });
  const mermaid = context.mermaid?.default || context.mermaid;
  if (!mermaid || typeof mermaid.render !== 'function') throw new Error('The vendored Mermaid build did not load.');
  let seq = 0;
  return async source => {
    const svg = {};
    for (const [name, theme] of Object.entries(MERMAID_THEMES)) {
      mermaid.initialize({ startOnLoad: false, securityLevel: 'strict', htmlLabels: false, theme,
        fontFamily: 'system-ui, -apple-system, "Segoe UI", sans-serif', flowchart: { htmlLabels: false, useMaxWidth: false, curve: 'basis' } });
      svg[name] = (await mermaid.render(`mmd-${++seq}`, source)).svg;
    }
    return svg;
  };
}
// Directives and click lines are dropped before drawing, as the page always did.
export function cleanMermaidSource(source) {
  return String(source).split('\n').filter(line => !/^\s*%%\{/.test(line) && !/^\s*click\s/.test(line)).join('\n');
}
// The ```mermaid fences in a Markdown string, found the way the page's Markdown reader finds them.
export function mermaidFences(markdown) {
  const lines = String(markdown).replace(/\r\n?/g, '\n').split('\n'), fences = [];
  for (let i = 0; i < lines.length; i++) {
    const open = /^\s*(```|~~~)\s*([\w-]*)\s*$/.exec(lines[i]);
    if (!open) continue;
    const body = [];
    for (i++; i < lines.length && !new RegExp('^\\s*' + open[1] + '\\s*$').test(lines[i]); i++) body.push(lines[i]);
    if (open[2] === 'mermaid') fences.push(body.join('\n'));
  }
  return fences;
}
function textsIn(value, out = []) {
  if (typeof value === 'string') { if (value.includes('mermaid')) out.push(value); }
  else if (Array.isArray(value)) value.forEach(v => textsIn(v, out));
  else if (value && typeof value === 'object') Object.values(value).forEach(v => textsIn(v, out));
  return out;
}
// Failure policy: an exposure-path diagram is the agent's own input, so a diagram Mermaid cannot draw stops the
// build with its title and Mermaid's line and column. A diagram inside Continuum's text cannot be fixed by the
// agent; it is recorded with its error and the page shows its source instead.
export async function drawDiagrams(data, draw = null) {
  const sources = new Set();
  for (const issue of data.issues) for (const text of textsIn(issue)) for (const fence of mermaidFences(text)) sources.add(fence);
  if (!data.diagrams.length && !sources.size) return { ...data, textDiagrams: [] };
  draw = draw || await loadMermaid();
  const diagrams = [];
  for (const [i, d] of data.diagrams.entries()) {
    try { diagrams.push({ ...d, svg: await draw(cleanMermaidSource(d.mermaid)) }); }
    catch (error) { fail(`review-input.json diagrams[${i}] ("${d.title}") could not be drawn: ${String(error?.message || error).split('\n')[0]}`); }
  }
  const textDiagrams = [];
  for (const source of [...sources].slice(0, MAX_TEXT_DIAGRAMS)) {
    if (source.length > 20000) { textDiagrams.push({ source, error: 'The diagram is longer than 20000 characters.' }); continue; }
    try { textDiagrams.push({ source, svg: await draw(cleanMermaidSource(source)) }); }
    catch (error) { textDiagrams.push({ source, error: String(error?.message || error).split('\n')[0] }); }
  }
  return { ...data, diagrams, textDiagrams };
}

function pickFinding(findings, issueId) {
  const linked = findings.filter(f => f && f.createdIssueId === issueId);
  linked.sort((a, b) => String(b.createdAt || b.reportedAt || '').localeCompare(String(a.createdAt || a.reportedAt || '')) || String(a.findingId).localeCompare(String(b.findingId)));
  return linked[0] || null;
}

function findingView(f) {
  if (!f) return null;
  const v = f.validation || {};
  return {
    findingId: f.findingId, title: f.title ?? null, summary: f.summary ?? null, detailedDescription: f.detailedDescription ?? null,
    filePath: f.filePath ?? null, lineNumber: Number.isInteger(f.lineNumber) ? f.lineNumber : null, endLine: Number.isInteger(f.endLine) ? f.endLine : null,
    vulnerableCode: f.vulnerableCode ?? null, cweIds: Array.isArray(f.cweIds) ? f.cweIds.map(String) : [],
    verdict: v.verdict ?? null, rationale: v.rationale ?? null, severityAdjustment: v.severityAdjustment ?? null,
    preconditions: Array.isArray(v.preconditions) ? v.preconditions.map(String) : [], mitigatingControls: Array.isArray(v.mitigatingControls) ? v.mitigatingControls.map(String) : [],
    mitigation: f.mitigation ?? null, stepsToReproduce: Array.isArray(f.stepsToReproduce) ? f.stepsToReproduce.map(String) : [], scanRunId: f.scanRunId ?? null,
    relevantInputs: Array.isArray(f.relevantInputs) ? f.relevantInputs.map(String) : [],
    validationConfidence: typeof v.confidence === 'number' ? v.confidence : null,
    evidence: Array.isArray(v.evidence) ? v.evidence.slice(0, 50).map(e => ({ file: e?.file ?? null, line: Number.isInteger(e?.line) ? e.line : null, snippet: e?.snippet ?? null })) : [],
    mitreTechniques: Array.isArray(f.mitreTechniques) ? f.mitreTechniques.map(String) : []
  };
}

// Header values that usually carry credentials are hidden; the header name stays.
const SENSITIVE_HEADER = /authorization|cookie|token|secret|api[-_]?key|session|password|credential/i;
const num = value => (typeof value === 'number' && Number.isFinite(value) ? value : null);
const str = value => (typeof value === 'string' ? value : null);
const flowsView = flows => (Array.isArray(flows) ? flows.slice(0, 50).map(f => ({ flowId: str(f?.flowId), verdict: str(f?.verdict), confidence: num(f?.confidence), evidence: Array.isArray(f?.evidence) ? f.evidence.slice(0, 20).map(String) : [] })) : []);

// The validation agent's proof, from the issue's newest VALIDATION_EVIDENCE artifact.
// `file` names the saved file the artifact came from, for error messages.
export function validationView(artifact, issueId, file = `review/validation/${issueId}.json`) {
  if (artifact === undefined) return null;
  const body = artifact?.body?.validationEvidence;
  if (!body || typeof body !== 'object') fail(`${file} is not a VALIDATION_EVIDENCE artifact with a validationEvidence body.`);
  // Only what the exposure route reads. The proof itself stays in the embedded artifact body, once.
  const effect = value => (value && typeof value === 'object' ? value : {});
  return {
    artifactId: str(artifact.artifactId), exploitable: str(body.exploitable), terminalStatus: str(body.terminalStatus), flows: flowsView(body.flowVerdicts),
    exploit: body.exploitArtifact ? { effect: str(effect(body.exploitArtifact).effect) } : null,
    executedProof: body.executedProof ? { observedEffect: str(effect(body.executedProof).observedEffect) } : null,
    sourceAnalysis: body.sourceAnalysis ? { inferredEffect: str(effect(body.sourceAnalysis).inferredEffect) } : null
  };
}

// A saved severity-signals file must be the EVIDENCE artifact that carries them; the page reads its body unchanged.
function checkSignals(artifact, issueId) {
  if (artifact !== undefined && !Array.isArray(artifact?.body?.prevalidationSignals?.signals))
    fail(`review/signals/${issueId}.json is not an EVIDENCE artifact with prevalidationSignals.`);
}

// Credential header values hidden in artifact bodies.
function scrubArtifactExploit(exploit) {
  if (!exploit || typeof exploit !== 'object') return exploit;
  const headers = exploit.headers && typeof exploit.headers === 'object'
    ? Object.fromEntries(Object.entries(exploit.headers).map(([n, v]) => [n, SENSITIVE_HEADER.test(n) ? null : v]))
    : exploit.headers;
  return { ...exploit, headers };
}
function sanitizeArtifactBody(body, artifactType) {
  if (artifactType !== 'VALIDATION_EVIDENCE' || !body || typeof body !== 'object') return body;
  const ve = body.validationEvidence;
  if (!ve || typeof ve !== 'object') return body;
  return {
    ...body,
    validationEvidence: {
      ...ve,
      exploitArtifact: scrubArtifactExploit(ve.exploitArtifact),
      perFindingResults: Array.isArray(ve.perFindingResults)
        ? ve.perFindingResults.map(r => r && typeof r === 'object' ? { ...r, exploitArtifact: scrubArtifactExploit(r.exploitArtifact) } : r)
        : ve.perFindingResults
    }
  };
}

// Pick the newest artifact of given types (PATCH before REMEDIATION_PROPOSAL), returning the detail record.
function newestArtifactDetail(listItems, detailsMap, ...types) {
  for (const type of types) {
    const sorted = listItems
      .filter(a => a.artifactType === type)
      .sort((a, b) => String(b.createdAt || '').localeCompare(String(a.createdAt || '')) || String(a.artifactId || '').localeCompare(String(b.artifactId || '')));
    for (const item of sorted) {
      const detail = detailsMap.get(item.artifactId);
      if (detail !== undefined) return detail;
    }
  }
  return undefined;
}

// The issue-level patch delivery rollup (IssuePatchDelivery), copied field by field.
function issuePatchDelivery(d) {
  if (!d || typeof d !== 'object') return null;
  const count = value => (Number.isInteger(value) && value >= 0 ? value : null);
  const reasons = list => (Array.isArray(list) ? list.slice(0, 50).map(String) : []);
  return { status: str(d.status), patchCount: count(d.patchCount), succeededCount: count(d.succeededCount), failedCount: count(d.failedCount),
    failureReasons: reasons(d.failureReasons), skippedReasons: reasons(d.skippedReasons) };
}

function deliveryView(delivery) {
  if (!delivery || typeof delivery !== 'object') return null;
  const gh = delivery.target?.github, s3 = delivery.target?.s3;
  return { status: str(delivery.status), github: gh ? { owner: str(gh.owner), repository: str(gh.repository), pullRequestNumber: Number.isInteger(gh.pullRequestNumber) ? gh.pullRequestNumber : null } : null,
    s3: s3 ? { bucket: str(s3.bucket), key: str(s3.key) } : null, updatedAt: str(delivery.updatedAt),
    changeRequest: delivery.changeRequest && typeof delivery.changeRequest === 'object' ? { state: str(delivery.changeRequest.state) } : null };
}

export function patchView(artifact, issueId, file = `review/patches/${issueId}.json`) {
  if (artifact === undefined) return null;
  const body = artifact?.body || {};
  const source = body.patch || body.remediationProposal;
  if (!source || typeof source.patch !== 'string') fail(`${file} is not a PATCH or REMEDIATION_PROPOSAL artifact with a patch body.`);
  const bytes = Buffer.byteLength(source.patch, 'utf8');
  if (bytes > MAX_PATCH_BYTES) fail(`The patch for ${issueId} is larger than ${MAX_PATCH_BYTES} bytes.`);
  const sha256 = createHash('sha256').update(source.patch, 'utf8').digest('hex');
  if (source.patchSha256 && source.patchSha256 !== sha256) fail(`The patch for ${issueId} does not match its recorded SHA-256.`);
  // The diff itself stays only in the embedded artifact body, where the page reads it; this is its summary.
  return { sha256, bytes, artifactId: artifact.artifactId ?? null, repositoryName: source.repositoryName ?? null, format: source.format ?? null,
    filename: source.filename ?? null, delivery: deliveryView(source.delivery) };
}

export async function latestTraceEntry(traceDir, environmentId) {
  const dir = join(resolve(traceDir), 'reviews', environmentId);
  const info = await lstat(dir).catch(() => null);
  if (!info || !info.isDirectory()) return null;
  const names = (await readdir(dir)).filter(name => /^\d{4}-\d{2}-\d{2}T[\d-]+Z\.json$/.test(name)).sort();
  for (const name of names.reverse()) {
    const entry = await readJson(join(dir, name), { optional: true }).catch(() => undefined);
    if (entry && entry.schemaVersion === 1 && entry.environmentId === environmentId && Array.isArray(entry.grades)) return { name, entry };
  }
  return null;
}

// Earlier grades for issues still in this page, so a fresh browser starts where the developer left off.
function seedFrom(latest, issues) {
  if (!latest) return null;
  const present = new Map(issues.map(issue => [issue.issueId, issue]));
  const grades = {};
  for (const raw of latest.entry.grades) {
    let g;
    try { g = validateGrade(raw); } catch { continue; }
    const issue = present.get(g.issueId);
    if (!issue || !g.verdict) continue;
    // A patch that appeared or disappeared since then invalidates the earlier patch answer.
    let patch = g.patch;
    if (issue.patch && patch === 'no_patch') patch = null;
    if (!issue.patch && (patch === 'fixes' || patch === 'does_not_fix')) patch = 'no_patch';
    grades[g.issueId] = { verdict: g.verdict, severity: g.severity, patch, falsePositiveReason: g.falsePositiveReason, note: g.note, patchComments: issue.patch ? g.patchComments : [] };
  }
  return Object.keys(grades).length ? { fromEntry: latest.name, recordedAt: latest.entry.recordedAt ?? latest.entry.exportedAt ?? null, grades } : null;
}

export async function buildReviewData(reportsDir, environmentId, traceDir, now = new Date()) {
  if (!isId(environmentId)) fail('--environment-id is missing or malformed.');
  const root = resolve(reportsDir);
  const input = await readJson(join(root, 'review-input.json'));
  const inventory = await readJson(join(root, 'issues.json'));
  const findings = await readJson(join(root, 'newest-findings.json'));
  if (input?.schemaVersion !== 1) fail('review-input.json must have schemaVersion 1.');
  if (input.environmentId !== environmentId) fail(`review-input.json is for ${input.environmentId}, not ${environmentId}.`);
  if (!Array.isArray(inventory?.items) || inventory.nextToken) fail('issues.json must hold the scoped issues in items, without a nextToken.');
  if (!Array.isArray(findings)) fail('newest-findings.json must be a list of findings.');
  for (const f of findings) if (f?.environmentId && f.environmentId !== environmentId) fail(`Finding ${f.findingId} belongs to ${f.environmentId}, not ${environmentId}.`);

  // Optional environment record (get-environment response).
  const envRaw = await readJson(join(root, 'review', 'environment.json'), { optional: true });
  if (envRaw !== undefined && envRaw.environmentId && envRaw.environmentId !== environmentId)
    fail(`review/environment.json is for ${envRaw.environmentId}, not ${environmentId}.`);
  const environment = envRaw !== undefined
    ? { patchCreationPolicy: envRaw?.configuration?.codeConfiguration?.environmentConfiguration?.patchCreationPolicy ?? null }
    : null;

  if (input.paths !== undefined && (!Array.isArray(input.paths) || input.paths.length > 200)) fail('paths must be a list of at most 200 paths.');
  const paths = (input.paths ?? []).map((p, i) => {
    if (!matches(PATH_ID, p?.id)) fail(`paths[${i}].id must look like P1.`);
    return { id: p.id, summary: text(p.summary, 300, `paths[${i}].summary`) };
  });
  const knownPaths = new Set(paths.map(p => p.id));
  const scoped = new Map();
  for (const item of inventory.items) {
    if (!isId(item?.issueId) || scoped.has(item.issueId)) fail('issues.json has a missing, malformed or repeated issueId.');
    scoped.set(item.issueId, item);
  }
  if (!Array.isArray(input.issues) || input.issues.length > MAX_ISSUES) fail(`review-input.json issues must list at most ${MAX_ISSUES} issues.`);
  const listed = new Set();
  let patchBytes = 0;
  let embeddedBytes = 0;
  const issues = [];
  for (const [i, entry] of input.issues.entries()) {
    const where = `review-input.json issues[${i}]`;
    if (!scoped.has(entry?.issueId)) fail(`${where}: ${entry?.issueId} is not in issues.json.`);
    if (listed.has(entry.issueId)) fail(`${where}: ${entry.issueId} is listed twice.`);
    listed.add(entry.issueId);
    if (!STATES.includes(entry.state)) fail(`${where}.state must be one of ${STATES.join(', ')}.`);
    const pathIds = strings(entry.pathIds, 50, 8, `${where}.pathIds`);
    for (const p of pathIds) if (!knownPaths.has(p)) fail(`${where}.pathIds has ${p}, which paths does not describe.`);
    const fetched = await readJson(idFile(join(root, 'review', 'issues'), entry.issueId, `${where}: issue ID`), { optional: true });
    const record = fetched ?? (scoped.get(entry.issueId).severity || scoped.get(entry.issueId).name ? scoped.get(entry.issueId) : null);
    if (!record) fail(`${where}: no issue record for ${entry.issueId}. Save its get-code-issue response as review/issues/${entry.issueId}.json.`);
    if (record.issueId !== entry.issueId) fail(`${where}: the saved issue record is for ${record.issueId}.`);
    if (record.severity !== undefined && !CONTINUUM_SEVERITIES.includes(record.severity)) fail(`${where}: unexpected severity ${record.severity}.`);
    const finding = pickFinding(findings, entry.issueId);
    const verdict = finding?.validation?.verdict;
    if (finding && !STATE_VERDICTS[entry.state].includes(verdict)) fail(`${where}: state ${entry.state} does not match the newest finding's verdict ${verdict ?? 'none'}.`);

    // --- Artifacts: read list + detail files if present ---
    const listPath = join(root, 'review', 'artifacts', entry.issueId, 'list.json');
    const artifactsList = await readJson(listPath, { optional: true });
    let artifactsEmbedded = null;
    let detailsMap = null;

    if (artifactsList !== undefined) {
      if (!Array.isArray(artifactsList?.items) || artifactsList.nextToken)
        fail(`review/artifacts/${entry.issueId}/list.json must hold items without a nextToken.`);
      if (artifactsList.items.length > MAX_ARTIFACTS_PER_ISSUE)
        fail(`review/artifacts/${entry.issueId}/list.json has more than ${MAX_ARTIFACTS_PER_ISSUE} items.`);
      const listedIds = new Set();
      for (const [idx, item] of artifactsList.items.entries()) {
        if (!isId(item?.artifactId))
          fail(`review/artifacts/${entry.issueId}/list.json items[${idx}].artifactId is missing or malformed.`);
        if (listedIds.has(item.artifactId))
          fail(`review/artifacts/${entry.issueId}/list.json has repeated artifactId ${item.artifactId}.`);
        listedIds.add(item.artifactId);
      }
      // Reject detail files for unlisted artifacts.
      const artifactDir = join(root, 'review', 'artifacts', entry.issueId);
      const dirStat = await lstat(artifactDir).catch(() => null);
      if (dirStat && !dirStat.isDirectory()) fail(`review/artifacts/${entry.issueId} is not a directory.`);
      if (dirStat) {
        for (const name of await readdir(artifactDir)) {
          if (name === 'list.json' || !name.endsWith('.json')) continue;
          const stem = name.slice(0, -5);
          if (!listedIds.has(stem)) fail(`review/artifacts/${entry.issueId}/${name} is a detail file for unlisted artifact ${stem}.`);
        }
      }
      // Read detail files.
      detailsMap = new Map();
      for (const item of artifactsList.items) {
        const detailPath = idFile(join(root, 'review', 'artifacts', entry.issueId), item.artifactId, `review/artifacts/${entry.issueId}/list.json artifact ID`);
        const detail = await readArtifact(detailPath);
        if (detail === undefined) continue;
        if (detail.artifactId !== item.artifactId)
          fail(`review/artifacts/${entry.issueId}/${item.artifactId}.json has artifactId ${detail.artifactId}, expected ${item.artifactId}.`);
        embeddedBytes += Buffer.byteLength(JSON.stringify(detail), 'utf8');
        if (embeddedBytes > MAX_TOTAL_EMBEDDED_BYTES) fail(`New embedded data exceeds ${MAX_TOTAL_EMBEDDED_BYTES} bytes; build the page for fewer issues.`);
        detailsMap.set(item.artifactId, detail);
      }
      // Build per-issue artifacts field (list order; missing:true when detail not read).
      artifactsEmbedded = artifactsList.items.map(item => {
        const detail = detailsMap.get(item.artifactId);
        const base = { artifactId: str(item.artifactId), artifactType: str(item.artifactType), producer: item.producer ? { agent: str(item.producer?.agent) } : null, createdAt: str(item.createdAt) };
        if (!detail) return { ...base, missing: true };
        return { ...base, mediaType: str(detail.mediaType), body: sanitizeArtifactBody(detail.body, detail.artifactType), missing: false };
      });
    }

    // Derive patch/validation/signals from artifacts list when available, else fall back to old files.
    const useArtifacts = artifactsList !== undefined;
    const legacy = useArtifacts ? null : {
      patch: await readArtifact(idFile(join(root, 'review', 'patches'), entry.issueId, `${where}: issue ID`)),
      validation: await readArtifact(idFile(join(root, 'review', 'validation'), entry.issueId, `${where}: issue ID`)),
      signals: await readArtifact(idFile(join(root, 'review', 'signals'), entry.issueId, `${where}: issue ID`))
    };
    // Errors name the file each artifact was read from.
    const listedFile = detail => detail && `review/artifacts/${entry.issueId}/${detail.artifactId}.json`;
    const patchDetail = useArtifacts ? newestArtifactDetail(artifactsList.items, detailsMap, 'PATCH', 'REMEDIATION_PROPOSAL') : legacy.patch;
    const validationDetail = useArtifacts ? newestArtifactDetail(artifactsList.items, detailsMap, 'VALIDATION_EVIDENCE') : legacy.validation;
    const patch = patchView(patchDetail, entry.issueId, useArtifacts ? listedFile(patchDetail) : undefined);
    const validation = validationView(validationDetail, entry.issueId, useArtifacts ? listedFile(validationDetail) : undefined);
    if (!useArtifacts) checkSignals(legacy.signals, entry.issueId);
    // Without an artifact list, the single saved artifacts stand in for it, so the page reads one shape.
    if (!useArtifacts) {
      artifactsEmbedded = [legacy.patch, legacy.validation, legacy.signals].filter(Boolean).map(detail => {
        embeddedBytes += Buffer.byteLength(JSON.stringify(detail), 'utf8');
        if (embeddedBytes > MAX_TOTAL_EMBEDDED_BYTES) fail(`New embedded data exceeds ${MAX_TOTAL_EMBEDDED_BYTES} bytes; build the page for fewer issues.`);
        return { artifactId: str(detail.artifactId), artifactType: str(detail.artifactType), producer: detail.producer ? { agent: str(detail.producer?.agent) } : null,
          createdAt: str(detail.createdAt), mediaType: str(detail.mediaType), body: sanitizeArtifactBody(detail.body, detail.artifactType), missing: false };
      });
    }

    patchBytes += patch?.bytes ?? 0;
    if (patchBytes > MAX_TOTAL_PATCH_BYTES) fail(`Patches add up to more than ${MAX_TOTAL_PATCH_BYTES} bytes; build the page for fewer issues.`);

    // --- Findings: the get-code-finding response for each findingId ---
    const rawFindingIds = Array.isArray(record.findingIds) ? record.findingIds : (finding ? [finding.findingId] : []);
    const findingDetails = [];
    for (const fid of rawFindingIds) {
      const fpath = idFile(join(root, 'review', 'findings'), fid, `${where}: finding ID`);
      const fdata = await readJson(fpath, { optional: true, maxBytes: MAX_FINDING_BYTES });
      if (fdata === undefined) { findingDetails.push({ findingId: fid, missing: true }); continue; }
      if (fdata.findingId !== fid) fail(`review/findings/${fid}.json has findingId ${fdata.findingId}, expected ${fid}.`);
      if (fdata.environmentId && fdata.environmentId !== environmentId) fail(`review/findings/${fid}.json belongs to ${fdata.environmentId}, not ${environmentId}.`);
      embeddedBytes += Buffer.byteLength(JSON.stringify(fdata), 'utf8');
      if (embeddedBytes > MAX_TOTAL_EMBEDDED_BYTES) fail(`New embedded data exceeds ${MAX_TOTAL_EMBEDDED_BYTES} bytes; build the page for fewer issues.`);
      // The get-code-finding response is embedded unchanged, like the artifacts.
      findingDetails.push(fdata);
    }

    issues.push({
      issueId: entry.issueId, state: entry.state, pathIds, basis: text(entry.basis, 80, `${where}.basis`),
      name: record.name ?? null, severity: record.severity ?? null, synopsis: record.synopsis ?? null, severityReasoning: record.severityReasoning ?? null,
      remediationSummary: record.summary ?? null, issueStatus: record.status ?? null,
      // Lifecycle fields the console's Overview reads (GetCodeIssue output), copied as received.
      issueArn: str(record.issueArn), phase: str(record.phase), statusReason: str(record.statusReason), statusMessage: str(record.statusMessage),
      statusUpdatedAt: str(record.statusUpdatedAt), createdAt: str(record.createdAt), confidence: num(record.confidence),
      patchDelivery: issuePatchDelivery(record.patchDelivery),
      findingIds: rawFindingIds,
      finding: findingView(finding), patch, validation,
      artifacts: artifactsEmbedded,
      findings: findingDetails
    });
  }
  const missing = [...scoped.keys()].filter(id => !listed.has(id));
  if (missing.length) fail(`review-input.json does not give a state for ${missing.length} issue(s) in issues.json, starting with ${missing[0]}.`);
  const ids = issues.map(issue => issue.issueId).sort();
  const latest = traceDir ? await latestTraceEntry(traceDir, environmentId) : null;
  return {
    schemaVersion: 1,
    environmentId,
    environmentLabel: text(input.environmentLabel, 120, 'environmentLabel'),
    region: input.region === undefined ? null : (matches(/^[a-z0-9-]{1,32}$/, input.region) ? input.region : fail('region is malformed.')),
    collectedAt: text(input.collectedAt, 40, 'collectedAt'),
    bakedAt: now.toISOString(),
    issueSetHash: createHash('sha256').update(ids.join('\n')).digest('hex'),
    scanRunIds: [...new Set(issues.map(issue => issue.finding?.scanRunId).filter(Boolean))].sort(),
    // A short prose overview; blank lines separate paragraphs.
    summary: text(input.summary, 1500, 'summary'),
    paths,
    diagrams: validateDiagrams(input.diagrams, knownPaths),
    environment,
    issues,
    seed: seedFrom(latest, issues)
  };
}

// The page's CSP allows only its own inline script, pinned by hash, and blocks every network request.
export function renderPage(template, data) {
  const scripts = [...template.matchAll(/<script>([\s\S]*?)<\/script>/g)];
  if (scripts.length !== 1) throw new Error('The template must contain exactly one executable script.');
  const hash = createHash('sha256').update(scripts[0][1], 'utf8').digest('base64');
  const json = JSON.stringify(data).replace(/</g, '\\u003c').replace(/>/g, '\\u003e').replace(/&/g, '\\u0026').replace(/\u2028/g, '\\u2028').replace(/\u2029/g, '\\u2029');
  const parts = template.split('__CONTINUUM_REVIEW_DATA__');
  if (parts.length !== 2 || !template.includes("'__SCRIPT_SHA256__'")) throw new Error('The template placeholders are missing or repeated.');
  return parts[0].replace("'__SCRIPT_SHA256__'", `'sha256-${hash}'`) + json + parts[1];
}

async function writePrivate(path, content) {
  const dirInfo = await lstat(dirname(path));
  if (dirInfo.isSymbolicLink() || !dirInfo.isDirectory()) throw new Error(`Refusing to write into ${dirname(path)}: it is not a plain directory.`);
  const existing = await lstat(path).catch(error => { if (error.code === 'ENOENT') return null; throw error; });
  if (existing && !existing.isFile()) throw new Error(`Refusing to replace ${path}: it is not a regular file.`);
  // Write beside the target and rename: rename replaces the entry, so a link at the target is never written through.
  const temporary = join(dirname(path), `.${basename(path)}.${randomBytes(8).toString('hex')}.tmp`);
  await writeFile(temporary, content, { mode: 0o600, flag: 'wx' });
  try { await rename(temporary, path); } catch (error) { await unlink(temporary).catch(() => {}); throw error; }
}

export async function buildReviewPage(reportsDir, outPath, environmentId, traceDir) {
  const data = await drawDiagrams(await buildReviewData(reportsDir, environmentId, traceDir));
  const page = renderPage(await readFile(TEMPLATE, 'utf8'), data);
  const target = resolve(outPath);
  await writePrivate(target, page);
  return { target, data };
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    const args = process.argv.slice(2);
    let environmentId = null, traceDir = defaultTraceDir();
    const positional = [];
    for (let i = 0; i < args.length; i++) {
      if (args[i] === '--environment-id' && args[i + 1]) environmentId = args[++i];
      else if (args[i] === '--trace-dir' && args[i + 1]) traceDir = args[++i];
      else if (args[i].startsWith('-')) throw new Error(`Unknown option ${args[i]}`);
      else positional.push(args[i]);
    }
    if (positional.length !== 2 || !environmentId) throw new Error('usage: build-review-page.mjs <reports-dir> <out.html> --environment-id <id> [--trace-dir <dir>]');
    const { target, data } = await buildReviewPage(positional[0], positional[1], environmentId, traceDir);
    const counts = Object.fromEntries(STATES.map(state => [state, data.issues.filter(issue => issue.state === state).length]));
    console.log(`Built the review page for ${data.issues.length} issue(s): ${STATES.filter(s => counts[s]).map(s => `${counts[s]} ${s.replace('_', ' ')}`).join(', ')}.`);
    console.log(`Patches shown: ${data.issues.filter(issue => issue.patch).length}. Diagrams: ${data.diagrams.length}.`);
    if (data.seed) console.log(`Started from recorded grades ${data.seed.fromEntry} (${Object.keys(data.seed.grades).length} issue(s)).`);
    console.log(`Open in a browser: ${pathToFileURL(target).href}`);
  } catch (error) { console.error('error: ' + error.message); process.exitCode = 1; }
}
