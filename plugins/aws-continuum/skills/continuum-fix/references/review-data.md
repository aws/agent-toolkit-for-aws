# Review page data

The build script reads these files under the reports directory (normally `.continuum/reports/`). All are private evidence: mode 0600, directories 0700, outside Git.

| File | Written by | Content |
| --- | --- | --- |
| `issues.json` | status | `{ "items": [...] }`: the scoped issues, full records for Open flaws and `{ "issueId" }` references for the rest. |
| `newest-findings.json` | status | List of `get-code-finding` responses, the newest per issue. The page uses the one whose `createdIssueId` is the issue. |
| `review/issues/<issue-id>.json` | review | Unchanged `get-code-issue` response, for issues that `issues.json` holds only as a reference. |
| `review/artifacts/<issue-id>/list.json` | review | Merged pages of `list-code-issue-artifacts` as `{ "items": [...] }` without `nextToken`. When present, the build derives patch, validation and signals from the artifact bodies instead of the old per-type files. |
| `review/artifacts/<issue-id>/<artifact-id>.json` | review | Unchanged `get-code-issue-artifact` response for each listed artifact (all types). |
| `review/findings/<finding-id>.json` | review | Unchanged `get-code-finding` response for each `findingId` in the issue record. |
| `review/environment.json` | review | Unchanged `get-environment` response. The page reads `patchCreationPolicy` from it. |
| `review/patches/<issue-id>.json` | review (legacy) | Unchanged `get-code-issue-artifact` response for the issue's newest `PATCH` (or `REMEDIATION_PROPOSAL`) artifact. Used only when `review/artifacts/<issue-id>/list.json` is absent. |
| `review/validation/<issue-id>.json` | review (legacy) | Unchanged `get-code-issue-artifact` response for the newest `VALIDATION_EVIDENCE` artifact. Used only when `review/artifacts/<issue-id>/list.json` is absent. |
| `review/signals/<issue-id>.json` | review (legacy) | Unchanged `get-code-issue-artifact` response for the newest `EVIDENCE` artifact whose body holds `prevalidationSignals`. Used only when `review/artifacts/<issue-id>/list.json` is absent. |
| `review-input.json` | review | The agent's classification and overview, below. |

## review-input.json

```json
{
  "schemaVersion": 1,
  "environmentId": "env-…",
  "environmentLabel": "safe display name, optional",
  "region": "us-east-1",
  "collectedAt": "2026-12-17T20:05:00Z",
  "summary": "Five issues are open: one critical, two high and two medium. The most serious lets anyone change shared feature flags without signing in, so start there.",
  "paths": [{ "id": "P1", "summary": "A visitor reads shipping addresses from frontend spans." }],
  "issues": [{ "issueId": "…", "state": "open", "pathIds": ["P1"], "basis": "code unchanged" }],
  "diagrams": [{
    "title": "Storefront and telemetry disclosure",
    "mermaid": "flowchart TB\n  visitor[\"Visitor or browser\"]\n  telemetry[(\"Telemetry viewers\")]\n  visitor -->|\"P1: disclosure\"| telemetry"
  }]
}
```

- `environmentId` must equal `--environment-id` and every finding's `environmentId`.
- `issues` lists every issue in `issues.json` exactly once. `state` is one of `open`, `probably_fixed`, `needs_review`, `mitigated`, `ruled_out`, and must agree with the newest finding's verdict: TRUE_POSITIVE for `open` and `probably_fixed`, BENIGN_TRUE_POSITIVE for `mitigated`, FALSE_POSITIVE for `ruled_out`, NEEDS_REVIEW or none for `needs_review`.
- `pathIds` must be listed in `paths`. `basis` is at most 80 characters.
- `summary`: prose in full sentences, at most 1500 characters; a blank line starts a new paragraph. `paths`: at most 200, each an `id` such as `P1` and a `summary` of at most 300 characters.
- `diagrams`: at most 8, each a `title` (at most 120 characters) and `mermaid` flowchart text (at most 20000 characters) that starts with `flowchart` or `graph` and a direction. `%%{…}%%` directives, `click` lines, HTML elements, `javascript:`/`data:` URLs and `url()` in styles are refused. Every `P<n>` inside an edge label must be listed in `paths`. The build draws each diagram, and every ```mermaid fence in Continuum's text, with the bundled Mermaid build at `securityLevel: 'strict'`, once for each page theme. A diagram here that Mermaid cannot draw stops the build with its title, line and column; a fence in Continuum's text that cannot be drawn is shown as its source.

## Grades export and review history

**Review & export → Download grades** saves `continuum-grades-<environment-id>-<time>.json`. `record-grades.mjs` validates it and writes `${CONTINUUM_PLUGIN_DATA:-$HOME/.continuum-plugin}/reviews/<environment-id>/<exportedAt>.json`, adding `recordedAt` and `sourceFile`. Entries are append-only.

```json
{
  "schemaVersion": 1,
  "environmentId": "env-…",
  "scanRunIds": ["…"],
  "bakedAt": "UTC time the page was built",
  "exportedAt": "UTC time of the download",
  "issueSetHash": "SHA-256 of the sorted issue IDs, one per line",
  "grades": [{
    "issueId": "…", "findingIds": ["…"], "continuumState": "open", "continuumSeverity": "HIGH", "patchShown": true,
    "verdict": "real | false_positive | cant_tell | null",
    "severity": "C | H | M | L | null",
    "patch": "fixes | does_not_fix | no_patch | null",
    "falsePositiveReason": "", "note": "",
    "patchComments": [{ "file": "src/app.js", "side": "new", "line": 49, "code": "+run(check(input))", "text": "check() also needs a length limit" }]
  }],
  "summary": { "total": 9, "graded": 2, "ungraded": 7, "real": 1, "falsePositive": 1, "cantTell": 0, "severityAgreed": 1, "severityHigher": 0, "severityLower": 0, "patchesShown": 1, "patchesFix": 1, "patchesDoNotFix": 0, "patchComments": 1 }
}
```

- `verdict: null` is ungraded. A false positive has no `severity` or `patch` and may have `falsePositiveReason`; other verdicts have an empty reason.
- `patch` is `no_patch` exactly when no patch was shown; `fixes` and `does_not_fix` need a shown patch.
- Severity and patch counts in `summary` cover issues graded `real`. The recorder recomputes `summary` from `grades`.
- `patchComments` are the reviewer's comments on lines of the proposed patch: `side` is `old` (a removed or unchanged line before the change) or `new`, `line` is that side's line number, and `code` is the line as shown. At most 200 per issue, only for an issue with a shown patch that is not graded false positive. Exports without the field are accepted.
- Text fields are at most 4000 characters.

## issue.artifacts array

One element per item in `review/artifacts/<issue-id>/list.json`, in list order. Without a list, the saved single artifacts (`review/patches`, `review/validation`, `review/signals`) stand in for it, in that order; an issue with neither has an empty array. Bodies are embedded unchanged, except that credential header values in `VALIDATION_EVIDENCE` exploit bodies are set to `null`.

| Field | Type | Notes |
| --- | --- | --- |
| `artifactId` | string | Artifact ID |
| `artifactType` | string | `PATCH`, `REMEDIATION_PROPOSAL`, `VALIDATION_EVIDENCE`, `EVIDENCE`, etc. |
| `producer.agent` | string\|null | Producer agent name |
| `createdAt` | string\|null | ISO timestamp |
| `mediaType` | string\|null | MIME type (absent when `missing: true`) |
| `body` | object\|null | Full artifact body, credential headers scrubbed (absent when `missing: true`) |
| `missing` | boolean | `true` when listed but no detail file was read |

## issue.findings array

One element per `findingId` in the issue record: the `get-code-finding` response (`GetCodeFindingOutput`) unchanged, or `{ "findingId", "missing": true }` when `review/findings/<finding-id>.json` was not on disk. The Contributing findings table reads `title`, `severity`, `vulnerabilities` (or `cweIds`, `filePath`, `lineNumber`, `vulnerableCode`, `mitigation` for scanner findings), `resources`, `status`, `type`, `productName`, `source`, `reportedAt`, `stepsToReproduce` and `validation`.

## environment (top-level)

`null` when `review/environment.json` is absent.

| Field | Type | Notes |
| --- | --- | --- |
| `patchCreationPolicy` | string\|null | `ENABLED` or `DISABLED`; from `configuration.codeConfiguration.environmentConfiguration.patchCreationPolicy` |

## issue.validation sub-structure

Used by the Exposure route. Derived from the newest `VALIDATION_EVIDENCE` artifact (from `review/artifacts/<issue-id>/list.json` when present, else `review/validation/<issue-id>.json`). It holds only the fields below; the proof itself is in the artifact body in `issue.artifacts`, embedded once.

| Field | Type | Notes |
| --- | --- | --- |
| `exploitable` | string | `EXPLOITABLE`, `NOT_EXPLOITABLE`, `UNCERTAIN` |
| `terminalStatus` | string | `COMPLETED`, `FAILED`, `NO_SOURCE_AVAILABLE`, `PARTIAL` |
| `flows` | object[] | Each has `flowId`, `verdict`, `confidence`, `evidence[]` |
| `exploit` | object\|null | `effect` |
| `executedProof` | object\|null | `observedEffect` |
| `sourceAnalysis` | object\|null | `inferredEffect` |
