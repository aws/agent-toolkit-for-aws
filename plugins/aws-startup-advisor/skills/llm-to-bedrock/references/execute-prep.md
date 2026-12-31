# llm-to-bedrock: Phase B — Execute Prep

`SKILL.md` loads this file after A3 (`references/assess.md`) completes. Access-only mode loads it
too, for B2 and B4 only. `<SKILL_BASE>`, `$SCRIPTS`, `$HELPERS`, `$BMA_BASE` and `$REPO` are the ones `SKILL.md` defines.

## Phase B — Execute Prep

### B1 — Read Assess outputs

Run A2's readiness re-check first (same command, hashes compared with
`$BEDROCK_RUN_DIR/assessment-readiness.json`). Then read the three artifacts at the paths
readiness printed. These are bedrock-migration-assessment's shapes
(`$BMA_BASE/references/contracts/aws-design-ai.schema.json`,
`$BMA_BASE/references/contracts/ai-workload-profile.schema.json`,
`$BMA_BASE/references/shared/schema-preferences.md`, and `ROW_KEYS` in
`$BMA_BASE/scripts/design-ai.py`).

Read `$MIGRATION_DIR/aws-design-ai.json` and extract:

- `ai_architecture.bedrock_models[]` → array of `{source_model_id, aws_model_id,
  migration_path, required_client_api, mantle_selector, mantle_requirement,
  endpoint_assumption}`. Every row carries `source_model_id`, `aws_model_id`,
  `migration_path` and `required_client_api` (`design-ai.py` checks each pair against
  `PATH_CLIENT_APIS`); `mantle_selector` and `mantle_requirement` sit on Mantle rows and
  `endpoint_assumption` on runtime rows. Keep all three for the C6 `Endpoint basis:` line,
  and keep `migration_path` / `mantle_selector` so a Mantle row is reported as Mantle. An
  older plan may name the source `source_model` instead of `source_model_id`: read
  `source_model_id`, else `source_model`. Below, "the row's source model" means that value.
- **Row role.** bedrock-migration-assessment rows have no `use_case`. A row is an embedding
  or image row only when `migration_path` is `direct` AND `required_client_api` is `invoke`
  (Design gives embedding and image targets exactly that pair; `gpt-oss` rows may also use
  `invoke`, so the API alone does not decide). Cross-check `capabilities_matched[]`: an
  embedding or image row lists `embedding` or `image_generation`. When the two signals
  disagree (a `direct`/`invoke` row without either capability, or either capability on
  another path), stop and AskUserQuestion which role the row has. Every other row is a chat
  row. An older plan's `use_case`, when present, still names the role.
- **Choosing the chat row for this rewrite.** Design can emit several chat rows for one
  source model, for example `openai.gpt-5.5` on `mantle_openai_responses` for a Web Search
  workload and `us.openai.gpt-5.5` on `runtime_openai_cris` / `chat_completions` for the
  rest. Never take "the first chat row".
  - If every chat row has the same `migration_path` and `required_client_api`, use them all;
    the first one is the primary chat row.
  - Otherwise **stop and AskUserQuestion** before B2. List every chat row with its
    `source_model_id`, `aws_model_id`, `migration_path`, `required_client_api`,
    `endpoint_assumption`, and `mantle_requirement.workload_id` when present, and ask which
    row this rewrite uses. Rows equal in `aws_model_id`, `migration_path` and
    `required_client_api` are one option (list their workloads together), since either pick
    keeps both. The chosen row is the primary chat row. Drop every other chat row
    for the same source model that differs from it in `aws_model_id`, `migration_path` or
    `required_client_api` from everything below (a row that matches it on all three differs
    only in `mantle_requirement`, targets the same model on the same API, and stays); chat rows for other source models stay
    as secondaries on their own API. Record the choice in
    `$BEDROCK_RUN_DIR/chat-row-choice.json` as `{"assess_design_sha256": ...,
    "source_model_id": ..., "aws_model_id": ..., "migration_path": ...,
    "required_client_api": ...}`. On a resume, reuse it only when its `assess_design_sha256`
    equals the current readiness hash of `aws-design-ai.json`; otherwise ask again. Pass the
    choice to every agent on the context block's `Chosen chat row:` line. Rows for one source
    model can share `required_client_api` and differ only in path (a Projects workload on
    `mantle_openai_chat` and the rest on `runtime_openai_cris`, both `chat_completions`), or
    share the path and differ only in API (`runtime_openai_cris` keeps the source's API, so one
    model can have a `responses` row and a `chat_completions` row there). So the agents match
    the row by `aws_model_id`, `migration_path` and `required_client_api` together, never by
    one of them alone.
  - The rows kept here are "the plan's rows" for B4, the context block, C0 and C5: one chat
    row identity (`aws_model_id`, `migration_path`, `required_client_api`) per source model,
    plus every embedding or image row. Rows that share that identity and differ only in
    `mantle_requirement` all stay, and each one's selector is passed on.
- Collect all `aws_model_id` values into `$TARGET_MODELS` (array). Keep the role AND the
  `required_client_api` of each row: B4 passes every row to preflight as its own
  `<aws_model_id>=<required_client_api>` pair, so a Claude Messages primary and a GPT Chat or Nova
  Converse secondary are each probed on their own API (embedding rows are always probed via
  InvokeModel; pass `invoke` for them). The evaluator's quality scoring only applies to chat
  models; embedding targets get format/dimension validation only.
- **Lane gate (before B2, B4 and every Phase C dispatch).** Run

  ```bash
  uv run --project $SCRIPTS python $SCRIPTS/preflight_bedrock.py --check-lanes $MIGRATION_DIR/aws-design-ai.json
  ```

  Exit 1 with `reason: unsupported_lane` means a row's `migration_path` is `mantle_messages` —
  the deferred **Mantle Messages** execution lane (Anthropic SDK on
  `https://bedrock-mantle.{region}.api.aws/anthropic`), which Design records only for the
  `workspaces` mantle selector. This skill has no preflight, evaluation or rewrite route for that
  lane: STOP here. Show the user the result's `lane`, `mantle_selector` and `failing_models`,
  say the lane is not yet supported by llm-to-bedrock, and offer to re-run Design without the
  Workspaces requirement so the row takes the supported `runtime_messages` route. Do NOT run B4
  against the bare Claude id, do NOT dispatch C1–C6, and do NOT generate IAM for it
  (`iam_policy.py --migration-path mantle_messages` refuses with the same `unsupported_lane`
  reason). Exit 0 (`lanes_supported`) → continue.

Read `$MIGRATION_DIR/ai-workload-profile.json` and extract:

- `ai_sources[].provider` (with `ai_sources[].source_service`, e.g. `openai_api` or
  `azure_openai`) → the source provider. When the profile lists more than one provider, the
  source provider is the provider of the `ai_sources[]` entry whose `models[]` contains the
  primary chat row's source model; when none does, ask the user which provider the app calls.
  The profile has no `summary.ai_source`; an older profile that has one may still be read as
  a fallback. A gateway such as OpenRouter is in `gateways[]`, not `ai_sources[]`.

Read `$MIGRATION_DIR/preferences.json` and extract:

- `design_constraints.target_region.value` → `$REGION` (default `us-east-1` if absent). Every
  constraint is an object with `value`, `chosen_by`, `prompt` and `design_consequence`; an
  older file that stores a bare string there is read as the value itself.

**Validation:** If `aws-design-ai.json` has no `ai_architecture.bedrock_models[]` array, or the
array is empty, STOP: "Assess output incomplete — model mapping missing."

### B2 — AWS identity confirmation

```bash
aws sts get-caller-identity 2>&1
```

**If the command fails** (no credentials, expired SSO token): show the error and tell the user
to run `aws configure` or `aws sso login` (suggest typing `! aws sso login` to run it in this
session), then re-run B2. Do not proceed without a confirmed identity.

On success, show Account, Arn, UserId via **AskUserQuestion**:
"This AWS identity will be used for Bedrock calls. Is this correct?"

Options:

- **Yes, use this identity** → proceed
- **Use a different AWS profile** → ask which profile, record it as `$AWS_PROFILE_CHOICE`,
  re-run B2 as `aws sts get-caller-identity --profile $AWS_PROFILE_CHOICE`, and re-confirm.
  **Do NOT rely on exporting `AWS_PROFILE`** — env vars do not persist across Bash tool calls
  or into workflow subagents (see B3). Instead pass the choice explicitly everywhere:
  `--profile` on every aws CLI call, and prepend `AWS_PROFILE=$AWS_PROFILE_CHOICE` inline on
  the B4 preflight command and inside the workflow args (`awsProfile` field) so subagents can
  do the same.

Also confirm region: "Bedrock region will be `$REGION`. OK or override?"

### B3 — Source API key (optional)

First, create the artifact directory and make it self-ignoring IMMEDIATELY — before any key
exists, so the secret is never sitting in an unignored working tree (even if the user aborts
before the rewriter runs):

```bash
mkdir -p "$REPO/.saws-migrate" && printf '*\n' > "$REPO/.saws-migrate/.gitignore"
```

Determine `$KEY_ENV_VAR` from B1's source provider (this is the env-var name the baseline
skill's parser expects — a bare key without the `NAME=` prefix will NOT be parsed):

- `openai` → `OPENAI_API_KEY`
- `anthropic` → `ANTHROPIC_API_KEY`
- `google` / `gemini` → `GEMINI_API_KEY`

These names hold only for the direct APIs (`source_service` `openai_api`, `anthropic_api`,
`gemini_api`). When B1's `source_service` is `azure_openai` or `vertex_ai`, do not assume
`OPENAI_API_KEY` or `GEMINI_API_KEY`: ask the user which credentials the source app uses, and
offer **Skip** if none of the key forms below fits.

**The key must never enter this conversation (HARD RULE).** Do not ask the user to paste the
key in chat, and never echo, cat, or interpolate its VALUE into any command, question, or
output — the agent only ever handles the file path. If the user pastes a key into the chat
unprompted, do not use it: tell them it is now part of the transcript, recommend rotating it,
and continue with one of the paths below.

First check whether the key is already present in the shell environment (each Bash call
initializes from the user's profile, so a profile-exported key is visible to every call).
POSIX-safe — `printenv` works in bash and zsh alike (`${!VAR}` indirection is bash-only and
zsh errors on it). This prints presence only, never the value:

```bash
[ -n "$(printenv "$KEY_ENV_VAR")" ] && echo ENV_KEY_PRESENT || echo ENV_KEY_ABSENT
```

**AskUserQuestion:** "Do you have an API key for the source model (e.g. OpenAI key for GPT-5.5)?
Providing it enables side-by-side quality comparison. Without it, evaluation uses absolute scoring only."

Options (offer the first only on `ENV_KEY_PRESENT`):

- **Use the `$KEY_ENV_VAR` already in my environment** → materialize env var to file in one
  command — the value never appears in the transcript:

  ```bash
  printf '%s=%s\n' "$KEY_ENV_VAR" "$(printenv "$KEY_ENV_VAR")" > "$REPO/.saws-migrate/.source-provider-env" && chmod 600 "$REPO/.saws-migrate/.source-provider-env"
  ```

  Then run the format check below and set `sourceBaselineAvailable = true`,
  `sourceKeyRef = "$REPO/.saws-migrate/.source-provider-env"`.
- **I'll write it to a file myself** → give the user this command to run in THEIR OWN terminal
  (not through the agent; in Claude Code an `!` prefix runs it in-session) — `read -rs` collects
  the key without echoing it:

  ```bash
  read -rs k && printf '%s=%s\n' "<KEY_ENV_VAR>" "$k" > "<REPO>/.saws-migrate/.source-provider-env" && chmod 600 "<REPO>/.saws-migrate/.source-provider-env" && unset k
  ```

  Substitute the literal env-var name and repo path when presenting it (those are not secrets).
  Then run the format check below and set the same flags as above.
- **Skip** → `sourceBaselineAvailable = false`, `sourceKeyRef = ""`.

Whichever path wrote the file, verify the format (never prints the key; catches a value
written without the `NAME=` prefix, which the baseline parser would silently miss):

```bash
grep -qE '^(OPENAI|ANTHROPIC|GEMINI)_API_KEY=.+' "$REPO/.saws-migrate/.source-provider-env" && echo KEY_FORMAT_OK || echo KEY_FORMAT_BAD
```

On `KEY_FORMAT_BAD`, have the same path that wrote the file rewrite it (do not echo its
contents).

(`.saws-migrate/` is already self-ignoring from the first command above; the rewriter
re-asserts this before any commit as a second layer.)

**IMPORTANT:** The file is the handoff mechanism — do NOT rely on `export` to carry the key
into later steps. Shell state set in one Bash call does not persist into other calls or into
workflow subagents; only a profile-exported variable (the `ENV_KEY_PRESENT` path above) is
reliably visible, and even that must be materialized to the file for the baseline runner.

### B4 — Bedrock preflight

**Resolve the primary row's API first (`$RESOLVED_RUNTIME_API`).** The primary chat row's
`required_client_api` (older plans: that row's `runtime_api`, then
`ai_architecture.code_migration.runtime_api`) is the API B4, the context block and C0 all use.
When the plan records one, `$RESOLVED_RUNTIME_API` is that value. When a `runtime_openai_cris`
plan records none, check the saved answer's identity BEFORE reusing it — the saved
`resolved_runtime_api` in `$REPO/.saws-migrate/phase-results/run-context.json` (C0's
`$PHASE_DIR`) belongs to the design it was given for, and C0's `assess_design_sha256`
comparison runs only AFTER these probes:

```bash
uv run --project $SCRIPTS python $SCRIPTS/preflight_bedrock.py --resume-runtime-api $PHASE_DIR/run-context.json --design $MIGRATION_DIR/aws-design-ai.json
```

Exit 0 (`reason: saved_identity_match`) means the saved answer exists AND the saved
`assess_design_sha256` equals the current design's sha256 AND the saved `target_models`
(source model, `aws_model_id`) pairs equal the current `bedrock_models[]` rows: set
`$RESOLVED_RUNTIME_API` to the printed `resolved_runtime_api` and reuse it without asking.
Exit 1 (`no_saved_context`, `no_saved_runtime_api`, or `saved_identity_mismatch` with the
differing fields) means the design, source model or target changed since the answer was
recorded: do NOT read the saved value — AskUserQuestion "Which API does the source app call:
Responses or Chat Completions?" now, before any probe, and set `$RESOLVED_RUNTIME_API` to the
answer (C0 later archives the stale units per its table). A cached `messages` answer must never
send a new GPT row to the Anthropic endpoint, and a stale `responses` answer must never override
a Chat Completions source. Other paths that
record no API resolve from the path itself: `runtime_messages` → `messages`;
`mantle_openai_chat` → `chat_completions`; `mantle` / `mantle_openai_responses` → `responses`
(a bare GPT id is probed on the Mantle Responses API either way); `converse` / `direct` /
`gpt-oss` → `converse`. `$RESOLVED_RUNTIME_API` is therefore always one of `responses`,
`chat_completions`, `converse`, `messages`. Never fall back to Converse by omission — a
`runtime_openai_cris` row without an API is resolved here, not guessed.

```bash
uv run --project $SCRIPTS python $SCRIPTS/preflight_bedrock.py --region $REGION --target <aws_model_id>=<that row's required_client_api> [--target ... one per bedrock_models[] row] --dataset-size 200
```

(`--dataset-size 200` matches the golden-dataset cap, so the quota warning reflects the worst case. Prefix with `AWS_PROFILE=$AWS_PROFILE_CHOICE` if B2 chose a non-default profile.)

Each `--target` pair carries ITS OWN row's API, so a mixed plan is probed correctly: the
primary row gets `$RESOLVED_RUNTIME_API`; a secondary row gets its own `required_client_api`
(`messages` → Anthropic SDK against the runtime `/anthropic` endpoint; `responses` /
`chat_completions` → the runtime OpenAI-compatible APIs; `converse` → Converse); an embedding
or image row gets `invoke`. An image row is not invoked, because Bedrock bills each generated
image: preflight reads the model's Region, output type and lifecycle with `GetFoundationModel`
and passes with `reason: image_unprobed`. A row whose API is missing or unknown makes preflight fail closed
(`reason: unknown_runtime_api`, nothing probed) — resolve that row's API in the saved plan,
do not substitute Converse. The legacy single-API form
`--models <comma-separated $TARGET_MODELS> --runtime-api $RESOLVED_RUNTIME_API` is still
accepted for a plan with exactly one chat row and no secondary targets.

Parse the JSON output. On failure the TOP LEVEL carries `reason`/`detail` (lifted from the
first failing model) plus `failing_models` (all failing ids); per-model verdicts are in `models[]`:

- `ok == false` + `reason: credentials` → show the detail (configure/refresh credentials), stop; user re-runs after fixing.
- `ok == false` + `reason: model_access` → model access not enabled in the Bedrock console (NOT an IAM problem): point the user at the console Model access page for the failing models, stop; re-run B4 after they enable it.
- `ok == false` + `reason: authz` → IAM denies inference. For a Converse/InvokeModel target the action to grant is `bedrock:InvokeModel`; for a bare proprietary GPT target (GPT-5.x or `openai.gpt-6-astra`) it is the `bedrock-mantle:*` set (see B4a). The `detail` names which. Tell the user the action to grant; stop.
- `ok == false` + `reason: mantle_deps_missing` → the pinned scripts environment lacks `openai` / `aws-bedrock-token-generator`, so a mantle-only target could not be probed at all. This is an environment fault, not a Bedrock verdict: tell the user to re-sync (`uv sync --project $SCRIPTS`) and stop. Do NOT proceed — access was never verified.
- `ok == false` + `reason: openai_deps_missing` → the selected runtime Chat/Responses API could not be probed because its SDK is missing. Re-sync the same scripts environment and stop; do not substitute Converse.
- `ok == false` + `reason: messages_deps_missing` → the selected runtime Anthropic Messages API could not be probed because `anthropic` / `aws-bedrock-token-generator` is missing from the pinned scripts environment. Re-sync (`uv sync --project $SCRIPTS`) and stop; do not substitute Converse — access was never verified.
- `ok == false` + `reason: model_unavailable` → Read the `resolve-bedrock-model-id` reference at `$HELPERS/resolve-bedrock-model-id/resolve-bedrock-model-id.md` and follow its procedure with each ID from `failing_models` + region. AskUserQuestion with the candidates: "Use `<candidate>` (cross-region inference profile)" / "Paste a different model ID" / "Abort". On a choice, replace the ID in `$TARGET_MODELS` and re-run B4.
- `ok == false` + `reason: unknown_runtime_api` → a `--target` row's API was missing or not one of `converse` / `responses` / `chat_completions` / `messages` (`invoke` for embedding and image rows). Nothing was probed. Resolve that row's `required_client_api` (the B4 resolution step above for the primary row; the saved plan for a secondary row) and re-run B4; never guess Converse.
- `ok == false` + `reason: image_model_unavailable` → an image row's target is not offered in `$REGION`. The model-id helper resolves inference profiles, so do not use it for this row. Show the detail and AskUserQuestion: "Run the migration in a Region that serves this image model (the design's `regional_warnings[]` names the nearest)" / "Run bedrock-migration-assessment Design again and choose another image model" / "Abort". Stop; re-run B4 after the choice. Do not drop the row from the plan.
- `ok == false` + `reason: image_model_not_active` → Bedrock does not report an image row's target as `ACTIVE` (the row carries `lifecycle_status`), and new migrations target Active models. Show the detail and AskUserQuestion: "Run bedrock-migration-assessment Design again and choose an Active image model" / "Continue with `<aws_model_id>` although Bedrock reports it as `<lifecycle_status>`" / "Abort". Only on "Continue", re-run B4 with `--accept-image-lifecycle <aws_model_id>` added; never add that flag without this answer. On the other two answers, stop.
- A passing image row carries `reason: image_unprobed`, and `lifecycle_warning` when the user accepted a model that is not `ACTIVE`. Show both: model access and `bedrock:InvokeModel` for that model were not verified. Then, before Phase C, tell the user what Phase C does with an image-generation call: llm-to-bedrock does not migrate or evaluate it, and does not keep it working either. The rewrite removes the source SDK from the dependencies, or points the client that call shares at Bedrock, so an image call on that SDK breaks on the migration branch until the user migrates it to the image row's Bedrock model or restores a source client for it by hand. Where the rewrite removes the source SDK, the rewriter replaces the image call with an explicit not-migrated error, so the rest of that file still loads; the final report lists each such call. AskUserQuestion: "Continue, and I will fix the image call on the migration branch myself" / "Abort", and stop on "Abort". On "Continue", Phase C's context block carries the image rows on its `Image rows the user will fix:` line (`execute.md`). When the plan's only rows are image rows, Phase C has nothing to migrate: say so and stop without asking.
- `ok == false` + any other `reason` → show `detail` and stop.
- `ok == true` → proceed. Surface any `quota_warning`, and any model whose `reason` is
  `embedding_unprobed` (embedding family the preflight can't probe — remind the user to confirm
  model access in the console).

For the supported Opus 5.5 in-region routes (eu-west-2 and ap-northeast-2), retain the validated bare ID in
`$TARGET_MODELS`, C0's saved/current contexts and C1's source→target pairs. The mandatory
resolver has a matching Step 0 catalog path; neither initial analysis nor a resume should
replace this target with a cross-region profile merely because a profile listing lacks it.
