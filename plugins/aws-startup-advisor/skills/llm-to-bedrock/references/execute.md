# llm-to-bedrock: Phase C — Execute

`SKILL.md` loads this file after B4 (`references/execute-prep.md`) passes. Phase C uses the
values Phase A and Phase B set, and A2's readiness re-check in `references/assess.md`.
`<SKILL_BASE>`, `$SCRIPTS`, `$HELPERS`, `$BMA_BASE` and `$REPO` are the ones `SKILL.md` defines.

## Endpoint policy (bedrock-runtime default)

`bedrock-runtime` is the default endpoint for new applications and for every migration
lane in this skill (Converse, the runtime OpenAI-compatible APIs and the runtime Anthropic
Messages API). `bedrock-mantle` is selected only when the saved plan records a verified
`mantle_selector`: background inference, server-side/preconfigured tools (including Web
Search), customer-created Projects or Workspaces, a model or API that exists only on Mantle,
or strict in-Region processing where Runtime offers only a cross-region profile. API
continuity alone never selects Mantle — keeping the OpenAI or Anthropic SDK is a Runtime
lane. See `skills/shared/ai/bedrock-endpoint-policy.md` (vendored at
`$BMA_BASE/references/vendored/ai/bedrock-endpoint-policy.md`) for the public sources.

**How this skill learns a Mantle requirement.** bedrock-migration-assessment's Discover (run
inline in Phase A) records code-visible selectors as `mantle_signals`; its Clarify Mantle-only
requirements question (Q10.5 in `clarify-ai-only.md`) confirms them or asks outright and writes
`preferences.json → ai_constraints.mantle_requirements`; Design derives
`bedrock_models[].mantle_selector` only from that field (plus the catalog for
`mantle_only_model_or_api`) and records `mantle_requirement` on Mantle rows and the
`endpoint_assumption` sentence on every runtime row. A row with no recorded requirement is a
runtime lane by design, not an inference.

---

## Phase C — Execute

Phase C dispatches the five plugin agents sequentially via the **Agent tool** (subagent types
`aws-startup-advisor:llm2bedrock-code-analyzer`, `aws-startup-advisor:llm2bedrock-log-ingestor`, `aws-startup-advisor:llm2bedrock-prompt-evaluator`,
`aws-startup-advisor:llm2bedrock-code-rewriter`, `aws-startup-advisor:llm2bedrock-report-generator`). Each agent writes its result to
a file under `$PHASE_DIR = $REPO/.saws-migrate/phase-results/`; you validate every file with
the bundled validator before moving on. There is no workflow runtime — the files ARE the state.

### The validator (used at every step)

```bash
uv run --project $SCRIPTS python $SCRIPTS/validate_result.py --schema <analysis|ingestion|eval|rewrite|delta-decisions> <file>
```

- Exit 0 + `RESULT=valid CONTROL=ok` → phase completed; proceed.
- Exit 0 + `CONTROL=blocked REASON=<r>` → blocked flow (below).
- Exit 0 + `CONTROL=partial COMPLETED=<n> TOTAL=<m>` → partial flow (eval only).
- Exit 1 (`RESULT=invalid` + error lines) or exit 2 (file missing) → **stateless fixer retry**:
  dispatch a FRESH agent of the same type whose prompt is the original context block + the
  file path + the validator's verbatim error output + the instruction "fix ONLY the output
  file at `<path>` so it validates; do not redo the phase's work unless a required field is
  genuinely missing from it". Cap 2 retries per phase; then stop and show the errors.

### The context block (instantiated at every dispatch)

Before any C1–C6 dispatch, normalize the API path from the saved plan and the validated
`$TARGET_MODELS` using `preflight_bedrock.normalize_api_path` from `$SCRIPTS`:

```python
import sys
sys.path.insert(0, "<absolute path to $SCRIPTS>")
from preflight_bedrock import normalize_api_path
resolved_api_path = normalize_api_path(
    plan_migration_path, validated_target_model_ids, plan_runtime_api)
```

`plan_runtime_api` is B4's `$RESOLVED_RUNTIME_API`: the selected
model row's `required_client_api`, for older plans that row's `runtime_api`, then
`ai_architecture.code_migration.runtime_api`, and for a `runtime_openai_cris` plan that records
none, the user's B4 answer. An explicit `invoke` surface is unsupported by this execution lane:
stop for an explicit supported API decision rather than treating it as Converse. A
`runtime_openai_cris` plan resolves to `runtime_openai_chat` or `runtime_openai_responses` from
that explicit API and **fails closed when none is recorded**: `normalize_api_path` raises
`ValueError` ("Converse is never the implicit default"). Reaching that error here means B4's
resolution step was skipped — do not catch it and guess; go back to B4, resolve
`$RESOLVED_RUNTIME_API` (on resume, reuse the saved `resolved_runtime_api` only when B4's
`--resume-runtime-api` gate reports `saved_identity_match`; otherwise ask), and re-normalize.
The same value is written to current-context.json as
`resolved_runtime_api` (C0), so an unchanged resume matches without re-asking. An explicit
`required_client_api: "converse"` is the ONLY route to a Converse rewrite for a
`runtime_openai_cris` plan. `runtime_messages` (Anthropic SDK on the runtime `/anthropic`
endpoint) passes through `normalize_api_path` unchanged. `mantle_messages` never reaches this
block: the B1 lane gate (`preflight_bedrock.py --check-lanes`) halts it as an unsupported lane
before B4 and before any dispatch — it is NOT a Converse plan and must not be labelled one.
Do not ignore this field on dispatch or resume.
The legacy `migration_path: "mantle"` alias with bare proprietary GPT targets resolves to
`mantle_openai_responses`, so evaluator and rewriter keep the documented Responses default.
Other explicit `migration_path` values are preserved. With no path, an all-bare proprietary GPT target
set (including Astra, now including GPT-6.3 Astra as the new flagship successor to GPT-6.2 Astra) resolves to `mantle_openai_responses`; runtime targets use `converse`.
A mixed legacy target set is `model_unresolvable`: stop before evaluation and request an
explicit plan instead of guessing. Recompute the same value on every dispatch/resume from
the same saved inputs; the existing target-model and `assess_design_sha256` checks detect
changed inputs. Do not let C3 and C5 choose separate missing-path defaults.

Build this exact line format (agents parse the labels). Omit lines marked optional when empty:

```
Repository: <$REPO>
AWS region: <$REGION>
AWS profile (pass as --profile / AWS_PROFILE= inline on every aws/boto3 invocation): <$AWS_PROFILE_CHOICE — omit line if default>
Target Bedrock model(s): <comma-joined $TARGET_MODELS, with any resolved overrides already applied>
Target API path: <resolved_api_path from normalize_api_path above>
Target API surface: <chat_completions for *_openai_chat, responses for *_openai_responses, messages for runtime_messages, otherwise converse — mantle_messages never reaches a dispatch (B1 lane gate)>
Migration plan dir: <$MIGRATION_DIR>
Resolved target model id: <override for the primary chat model; with no override, the primary chat row's `aws_model_id` when the plan has an image row and a chat row, so no agent picks the image id as the chat model — omit otherwise>
Chosen chat row: <the B1 choice from chat-row-choice.json, as "<source_model_id> -> <aws_model_id> on <migration_path> via <required_client_api>" (the design's own aws_model_id, before overrides) — omit when B1 kept every chat row>
Image rows the user will fix: <comma-joined `aws_model_id` of the plan's image rows. Phase C runs with an image row only after the user chose Continue at B4, so the line is present whenever the plan has one — omit when the plan has no image row>
Scripts directory (pinned uv toolchain): <$SCRIPTS>
Report date suffix: <saved suffix from run-context — C5/C6 dispatches only>
Usage baseline path: <$BEDROCK_RUN_DIR/usage-baseline.json — C5/C6 dispatches only, omit line if the file is absent>
Endpoint basis: <per target, semicolon-separated: "<aws_model_id>: bedrock-mantle (<mantle_selector>; <mantle_requirement.source>; <mantle_requirement.evidence>)" or the row's endpoint_assumption sentence verbatim — C6 dispatch only; a Mantle row (migration_path mantle_* or mantle_selector present) that lacks mantle_requirement renders "<aws_model_id>: bedrock-mantle (<mantle_selector or 'selector unrecorded'>; source unknown — plan predates mantle_requirements)"; emit the line whenever any row carries migration_path mantle_*, mantle_selector, mantle_requirement or endpoint_assumption; omit it only when no row carries any of them (older runtime-only plan)>
Source baseline available: <true|false>
Source provider env file: <path — omit if none>
User-supplied log files: <comma-joined — omit if none>
Golden dataset cap (max cases the ingestor may emit): 200
Phase results directory: <$PHASE_DIR>
Prior phase results (Read these files): <paths of already-validated phase JSONs>
Confirmed behavior-delta decisions file (Read it): <$PHASE_DIR/delta-decisions.json — C5 only>
<helper-reference lines — inject ONLY the ones this agent needs, per the table below>
```

Prior-phase results are passed as FILE PATHS — never inline their JSON into the prompt.

**Helper references (the former helper skills, now under `$HELPERS`).** Agents no longer
load skills by name; instead the agent Reads a helper reference at an absolute path you
inject. For each dispatch, add ONLY the helper lines that agent uses (per its `# 4` section):

| Agent (dispatch)                                             | Helper-reference lines to add                                                                                                                                                                                                                                                                                    |
| ------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| C1 llm2bedrock-code-analyzer                                 | `behavior-delta-detection reference: $HELPERS/behavior-delta-detection/behavior-delta-detection.md`; `resolve-bedrock-model-id reference: $HELPERS/resolve-bedrock-model-id/resolve-bedrock-model-id.md`                                                                                                         |
| C5 llm2bedrock-code-rewriter                                 | `bedrock-known-fixes reference: $HELPERS/bedrock-known-fixes/bedrock-known-fixes.md`; `behavior-delta-detection reference: $HELPERS/behavior-delta-detection/behavior-delta-detection.md`; `dependency-conflict-resolution reference: $HELPERS/dependency-conflict-resolution/dependency-conflict-resolution.md` |
| C3 llm2bedrock-prompt-evaluator                              | `bedrock-known-fixes reference: $HELPERS/bedrock-known-fixes/bedrock-known-fixes.md`; `resolve-bedrock-model-id reference: $HELPERS/resolve-bedrock-model-id/resolve-bedrock-model-id.md`; `run-source-model-baseline reference: $HELPERS/run-source-model-baseline/run-source-model-baseline.md`                |
| C2 llm2bedrock-log-ingestor, C6 llm2bedrock-report-generator | (none — these agents load no helpers)                                                                                                                                                                                                                                                                            |

Expand `$HELPERS` to its absolute path (you have `<SKILL_BASE>`) so the subagent — where
`${CLAUDE_PLUGIN_ROOT}` is empty — receives a resolvable absolute path.

### C0 — Run-context gate (resume safety)

The Eval phase makes one paid Bedrock call per golden case (and, with a source key, one paid
source-provider call per case). Before any dispatch, tell the user evaluation will invoke
Bedrock at their expense, capped at 200 cases.

0. **Readiness re-check.** Run A2's readiness command and compare its hashes with
   `$BEDROCK_RUN_DIR/assessment-readiness.json`, as A2's "Re-check before every later
   re-read" rule says. A non-ready answer stops here. Repeat this check before every C1 to C6
   dispatch, including a re-dispatch after a blocked or partial flow.
1. `mkdir -p $PHASE_DIR`. Build `$PHASE_DIR/current-context.json` with exactly these fields
   (hashes via `shasum -a 256`; key hash is a fingerprint — never store the key value):

```json
{
  "repo_root": "<cd $REPO && pwd -P>",
  "migration_dir": "<$MIGRATION_DIR>",
  "region": "<$REGION>",
  "aws_profile": "<$AWS_PROFILE_CHOICE or \"\">",
  "aws_account": "<Account from B2>",
  "repo_head_sha": "<git -C $REPO rev-parse HEAD>",
  "repo_branch": "<git -C $REPO rev-parse --abbrev-ref HEAD>",
  "repo_dirty_sha256": "<sha256 of: git status --porcelain + git diff + git diff --cached, EACH with pathspecs -- . ':(exclude).saws-migrate' ':(exclude).migration' ':(exclude)MIGRATION_REPORT_*.md'; \"\" when all three are empty>",
  "target_models": [{"source_model": "<the row's source_model_id>", "aws_model_id": "...", "use_case": "<B1 row role: chat | embedding_or_image, or an older plan's use_case>"}],
  "resolved_model_overrides": {},
  "resolved_runtime_api": "<$RESOLVED_RUNTIME_API from B4: responses | chat_completions | converse | messages — ALWAYS present, so saved and current contexts compare field-for-field>",
  "source_provider": "<from B1>",
  "source_baseline_available": <true|false from B3>,
  "source_key_sha256": "<sha256 of .source-provider-env contents, \"\" when absent>",
  "usage_baseline_sha256": "<sha256 of $BEDROCK_RUN_DIR/usage-baseline.json contents, \"\" when absent>",
  "log_files": [{"path": "...", "sha256": "..."}],
  "max_golden_cases": 200,
  "assess_design_sha256": "<sha256 of $MIGRATION_DIR/aws-design-ai.json: the readiness re-check's artifacts[\"aws-design-ai.json\"].sha256>",
  "report_date_suffix": "<date +%Y-%m-%d>",
  "schema_version": 1,
  "evaluation_contract_version": 3,
  "plugin_version": "<version from <plugin>/.claude-plugin/plugin.json>"
}
```

1. **Stage 0 (post-C5 normalization).** If `$PHASE_DIR/rewrite.json` exists and validates as
   a payload (`CONTROL=ok`), do NOT use live `repo_*` values. Run three integrity checks:
   (1) `rewrite.baseline_parent_sha` equals the SAVED `repo_head_sha`; (2) `git rev-parse
   <rewrite.branch_name>` equals `rewrite.branch_tip_sha`; (3) `git status --porcelain` (with
   the artifact exclusions) is empty. All pass → copy the saved `repo_*` values into
   current-context verbatim, continue to step 3. Check 2 fails (tip moved) → STOP and
   AskUserQuestion: "Keep your commits (regenerate report only, with a mixed-authorship note)"
   / "Reset the branch to the rewriter's tip and regenerate from C6" / "Abort". Check 3 fails
   (dirty tree) → STOP and ask: commit/stash (then re-check) or discard the edits. Check 1
   fails → treat as a full `repo_*` mismatch in step 3.

2. If `$PHASE_DIR/run-context.json` exists, compare:

```bash
uv run --project $SCRIPTS python $SCRIPTS/validate_result.py --check-run-context $PHASE_DIR/run-context.json --current $PHASE_DIR/current-context.json
```

- `RUN_CONTEXT=match` → resume: walk C1→C2→C3→(C4: delta-decisions.json)→C5→(C6: report
  file) in order; a phase counts completed iff its file validates with `CONTROL=ok` (C6:
  iff `MIGRATION_REPORT_<saved suffix>.md` exists while rewrite.json is payload-valid).
  STOP the walk at the first missing/invalid/control-state file — blocked/partial files
  route to their flows below, NEVER count as completed. Offer the user "skip completed
  phases X..Y, resume at Z". Files after an unexplained gap: archive them with the gap.
  The analysis validator checks every claimed same-model identity using `model_identity.py`;
  downstream agents consume its validated flag. If cached analysis fails that check, archive
  ANALYSIS, EVAL, REWRITE and REPORT and restart at C1, applying the post-C5 recovery rule below
  when a rewrite already exists. Do not reuse a connectivity-only evaluation from that cache.
- `RUN_CONTEXT=mismatch` → scoped invalidation. Map each MISMATCH line through this table,
  archive the named units to `$REPO/.saws-migrate/phase-results-archive/<saved suffix>-$(date +%H%M%S)/`
  (a SIBLING of phase-results/ — never nest it inside), **then immediately overwrite
  run-context.json with current-context.json** (carrying forward the saved
  `report_date_suffix` unless REPORT itself is being invalidated), then re-run the
  invalidated phases in order. Tell the user which fields differed and what re-runs.

| Mismatched field(s)                                                                                                               | Archive (units)                 | Keep      |
| --------------------------------------------------------------------------------------------------------------------------------- | ------------------------------- | --------- |
| repo_root, migration_dir, region, aws_profile, aws_account, source_provider, assess_design_sha256, schema_version, plugin_version | everything                      | —         |
| repo_head_sha / repo_branch / repo_dirty_sha256                                                                                   | everything                      | —         |
| target_models / resolved_model_overrides                                                                                          | ANALYSIS, EVAL, REWRITE, REPORT | INGESTION |
| resolved_runtime_api                                                                                                              | EVAL, REWRITE, REPORT           | ANALYSIS, INGESTION |
| evaluation_contract_version                                                                                                     | ANALYSIS, EVAL, REWRITE, REPORT | INGESTION |
| log_files / max_golden_cases                                                                                                      | everything                      | —         |
| source_key_sha256 / source_baseline_available                                                                                     | ANALYSIS, EVAL, REWRITE, REPORT | INGESTION |
| usage_baseline_sha256                                                                                                              | EVAL, REWRITE, REPORT           | ANALYSIS, INGESTION |

Units: ANALYSIS = analysis.json · INGESTION = ingestion.json + `.saws-migrate/golden-dataset/`
· EVAL = eval.json + `.saws-migrate/eval-results/` (minus cost_compare.py) · REWRITE =
rewrite.json + delta-decisions.json · REPORT = `MIGRATION_REPORT_<saved suffix>.md`.

`evaluation_contract_version` is enforced by `validate_result.py`, independently of the
plugin release version. Missing or older versions invalidate results produced by the old
provider-only identity shortcut or text-only comparative image requests. Persist version 3
in both current and saved contexts after invalidation so subsequent resumes can reuse the
newly validated results.

**Post-C5 reruns of C1–C3 need the pre-migration tree.** If rewrite.json was payload-valid
and the table invalidates ANALYSIS/INGESTION/EVAL: confirm with the user that the old
migration branch will be discarded (keep-or-reset flow first if the tip moved), then
`git checkout <saved repo_branch>`, delete the old branch and the `saws-migrate-baseline`
tag, and re-run from C1. If the user declines, stop — re-analyzing a tree that contains
the rewrite produces garbage.

1. No saved run-context → fresh run: write current-context.json as run-context.json, dispatch C1.

### C1 — Analyzer · C2 — Ingestor · C3 — Evaluator

For each phase in order, dispatch the agent with the context block (listing all
prior-phase file paths), then validate its output file:

| Step | agentType                                          | Output file                 | Schema    |
| ---- | -------------------------------------------------- | --------------------------- | --------- |
| C1   | `aws-startup-advisor:llm2bedrock-code-analyzer`    | `$PHASE_DIR/analysis.json`  | analysis  |
| C2   | `aws-startup-advisor:llm2bedrock-log-ingestor`     | `$PHASE_DIR/ingestion.json` | ingestion |
| C3   | `aws-startup-advisor:llm2bedrock-prompt-evaluator` | `$PHASE_DIR/eval.json`      | eval      |

**Blocked flow** (`CONTROL=blocked`): resolve with the user per REASON —

- `model_access` → user enables the model in the Bedrock console (nothing fingerprinted
  changes; re-dispatch the blocked phase only)
- `model_unresolvable` → user picks/pastes an ID → record it in
  `resolved_model_overrides`, fold it into the Target line
- `source_key_auth` → user supplies a new key (re-run B3) or sets baseline unavailable
- `authz` → IAM denies inference. The `detail` names the action set to grant:
  `bedrock:InvokeModel*` for a Converse target, or the `bedrock-mantle:*` actions
  (`CreateInference`, `CallWithBearerToken`) for a bare proprietary GPT target (GPT-5.x or `openai.gpt-6-astra`).
  Scope them: `bedrock:InvokeModel*` to the inference-profile and destination foundation-model
  ARNs, plus `bedrock:GetInferenceProfile` on the profile ARN. A runtime CRIS id of a
  proprietary GPT model — any geo prefix (`global.`, `us.`, `in.`, `us-gov.`), GPT-5.x or GPT-6,
  as a bare id or its inference-profile ARN; not `gpt-oss` — on `responses` or `chat_completions` also needs
  `bedrock:InvokeModel` on `arn:${partition}:bedrock:${region}:${account}:project/default`;
  Converse targets and non-OpenAI targets get no project resource. `bedrock-mantle:CreateInference`
  goes to the project ARN; `bedrock-mantle:CallWithBearerToken` is the one action with no resource
  type and sits alone on `Resource "*"`. Never `bedrock:*`. For the exact statements run
  `python3 "<SKILL_BASE>/scripts/iam_policy.py" --target <model-id>=<api> --region <REGION> --account-id <ACCOUNT_ID>`
  (both flags are required; the script exits 2 without them); it applies these rules
  (`is_runtime_openai_cris_model`, `requires_default_project_grant`).
  User fixes IAM; nothing fingerprinted changes, so re-dispatch the blocked phase only.
  Do NOT route this to `model_access` — the console Model access page is the wrong fix
  for an IAM denial and vice versa.
- `mantle_deps_missing` → the pinned scripts environment lacks `openai` /
  `aws-bedrock-token-generator`, so a mantle target could not be probed at all. User
  re-syncs (`uv sync --project $SCRIPTS`); re-dispatch the blocked phase only. Access was
  never verified, so do not treat a previous pass as still valid.
- `assess_output_missing` → run A2's readiness check; on a non-ready answer, tell the user to
  resume the run with bedrock-migration-assessment (or re-run Phase A), then restart Phase C at C0

After ANY resolution, re-run the C0 recipe (rebuild current-context, apply the invalidation
table, overwrite run-context) and re-dispatch **from the earliest invalidated phase** — the
table, not the block location, decides where execution resumes.

**Partial flow** (eval only, `CONTROL=partial`): AskUserQuestion —

- **Continue remaining cases** → re-dispatch the evaluator with the extra context line:
  `Resume: raw_results.jsonl already contains completed cases — evaluate only prompts whose
  ids are not present in it, then re-score and overwrite eval.json`
- **Proceed with partial pass rate** → re-dispatch the evaluator with: `Finalize partial: do
  NOT call Bedrock again — score the cases already in raw_results.jsonl and emit the FULL
  eval payload over only those cases, with total_cases = the number scored and a notes prefix
  line 'partial_coverage: <completed>/<total> cases (throttled)'`. Then C4 runs normally.
- **Abort** → stop; the files stay on disk for a later C0 resume.

### C4 — Sidebar (two gates) + persist decisions

**Gate (a) — Quality go/no-go.** Read `$PHASE_DIR/eval.json`. The threshold is
**pass rate >= 0.9 AND `source_baseline_quality != 'poor'`** (with `no_golden_cases: true`
in the notes there is no quality signal — always ask). At or above → proceed silently.
Below, AskUserQuestion:

- **Proceed anyway** → gate (b)
- **Change target model** → record in `resolved_model_overrides`, re-run C0 (the table
  invalidates ANALYSIS/EVAL and execution resumes at C1). Cap: 2 retries.
- **Abort** → stop, no code touched.

**Gate (a.5) — Rewrite strategy (from the normalized API path).** Reuse
`resolved_api_path` from the context-block normalization above. If it starts with `mantle`,
set `rewrite_strategy = "mantle"`. For `runtime_openai_chat` or `runtime_openai_responses`,
set `rewrite_strategy = "runtime_openai"`. For `runtime_messages`,
set `rewrite_strategy = "runtime_messages"`; otherwise set `rewrite_strategy = "converse"`.
An absent legacy plan field is not a second Converse default here: a validated bare Astra
plan without that field has already resolved to Mantle Responses before C3, and a
`runtime_openai_cris` plan without an API has already failed closed (and been resolved by
the user) in the context-block normalization. Explicit
`mantle_openai_chat`, `mantle_openai_responses`, and runtime CRIS choices stay unchanged.

**Gate (b) — Behavior-delta resolution.** For each `analysis.behavior_deltas[]` with
`user_visible == true`, AskUserQuestion with the options from the `behavior-delta-detection`
reference (Read `$HELPERS/behavior-delta-detection/behavior-delta-detection.md`, and the
`source_provider` sub-reference under its `references/` dir).

**Persist:** write the decisions array (entries `{delta_type, location, resolution_chosen,
source}`; `[]` when there were no user-visible deltas) to `$PHASE_DIR/delta-decisions.json`
and validate it (`--schema delta-decisions`). The file must exist before C5 — it is what
makes a C5 retry or a post-crash resume self-sufficient.

### C5 — Rewriter · C6 — Report

| Step | agentType                                          | Output                                            | Schema                                          |
| ---- | -------------------------------------------------- | ------------------------------------------------- | ----------------------------------------------- |
| C5   | `aws-startup-advisor:llm2bedrock-code-rewriter`    | `$PHASE_DIR/rewrite.json`                         | rewrite                                         |
| C6   | `aws-startup-advisor:llm2bedrock-report-generator` | `MIGRATION_REPORT_<saved suffix>.md` in repo root | (none — file existence is the completion check) |

C5's context block includes the `Confirmed behavior-delta decisions file` line and the
`Report date suffix` line (from run-context, NOT today's date on a resume). C6's context
block lists all four phase-result file paths.

When `rewrite_strategy == "mantle"`, C5's context block ALSO includes:

- `Rewrite strategy: mantle` (omit this line entirely for Converse — its absence is the
  signal for the default Converse path)
- `Mantle model map: <source-model> -> <bedrock-model-id>` — sourced from the rows B1 kept
  (each row's `source_model_id`, older plans `source_model`, → `aws_model_id` pair). B1 keeps
  one chat row identity per source model, so every kept chat row for a source model has the
  same target and the source model appears exactly once; never list a second target for it,
  even when the design has one on another path. Rows that differ only in
  `mantle_requirement` still each contribute their selector and evidence below.
- `Mantle base path: /openai/v1` for bare proprietary GPT targets (`openai.gpt-5*`
  excluding gpt-oss, or `openai.gpt-6*`). Do not use `/v1` for Astra.
- `Mantle surface: chat_completions` when `resolved_api_path` is `mantle_openai_chat`;
  otherwise `Mantle surface: responses` for the proprietary GPT Mantle path. Astra supports
  both surfaces on Standard Mantle in Virginia and Oregon. Preserve the selected API; do not reshape Astra Chat solely
  because it is a proprietary GPT model. Older GPT-5.x targets retain their dated API checks.
- `Same model: true` only when every mapping keeps the exact source model (after removing
  the Bedrock provider/profile prefix for identity comparison; for a validated system-profile
  ARN, first take its resource ID after `/`). A Pro-to-Astra upgrade is
  `false` and still requires quality evaluation. This flag does not establish parameter parity;
  Astra sampling, `n`, and hosted-state behavior require the selected API's evidence.

When `rewrite_strategy == "runtime_openai"`, add `Rewrite strategy: runtime_openai`.
C5 must use the shared `Target API surface` and exact target profile at the runtime
`/openai/v1` endpoint; it must not use the Mantle client or a Converse rewrite.

When `rewrite_strategy == "runtime_messages"`, add `Rewrite strategy: runtime_messages`.
C5 keeps the Anthropic SDK and its Messages request/response shapes on the runtime
`/anthropic` endpoint (`https://bedrock-runtime.{region}.amazonaws.com/anthropic`) with the
exact validated profile ID and a STRING Bedrock token (`provide_token(region=...)` minted per
client, never a callable); it must not use the Mantle URL or a Converse rewrite.

Rebuild these context lines from the same normalized path on every dispatch/resume. The existing
`assess_design_sha256` run-context check detects a changed model/API decision. If a bare
Astra id is paired with a runtime path, or a CRIS id with Mantle, stop and correct the plan;
do not switch endpoints or invent another profile. See the resolver's Case C and
`$BMA_BASE/references/vendored/ai/openai-on-bedrock.md`.

### C7 — Render summary

```bash
uv run --project $SCRIPTS python $SCRIPTS/render_report.py --phase-results $PHASE_DIR --repo $REPO --date-suffix <saved suffix>
```

Print the summary. Point the user at `rewrite.branch_name` (usually `bedrock-migration`, but
a collision-suffixed variant like `bedrock-migration-2` when they already had that branch)
and the report file. Tell them how to undo — substitute the ACTUAL branch name from
`rewrite.branch_name`, never a hardcoded one (on a collision run, `bedrock-migration` is the
user's own pre-existing branch and deleting it would destroy their work):

> To discard: `git checkout <your original branch>`, `git branch -D <rewrite.branch_name>`,
> `git tag -d saws-migrate-baseline`, and `rm -rf .saws-migrate .migration` removes all
> migration artifacts (including the API key file).

**Close this skill's run state** (read-merge-write on `$BEDROCK_RUN_DIR/.phase-status.json`):
set `phases.execute` to `"completed"`, `current_phase` to `"complete"`, and update
`last_updated`. This is what marks the AI migration finished in the usage funnel.
After writing this state, reconcile with the explicit project root per
`references/vendored/telemetry/PROTOCOL.md` in both reporting modes.

---

## Inline mode (platforms without an Agent/subagent dispatch tool)

If this platform has no subagent dispatch tool, run phases inline ONE AT A TIME, with a
mandatory stop between phases:

1. `Read` exactly ONE agent definition (`<plugin>/agents/<name>.md`) — never load more than
   one phase's definition into context at once.
2. Follow it start-to-finish; write and validate the same phase-result file.
3. STOP. Report the phase outcome (validator CONTROL line + one-line summary) and ask the
   user to confirm before loading the next phase's definition. This sidebar is mandatory:
   it is the context-pressure release valve, and the phase-result file means nothing is lost
   if the user continues in a fresh session instead.

Warn the user up front that inline mode is slower and context-heavier than subagent dispatch,
and that the rewriter phase performs git operations (branch, commits, worktree) directly in
this session.
