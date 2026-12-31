# llm-to-bedrock: Phase A — Assess (host adapter)

`SKILL.md` loads this file for a full migration after Step 1 (and Step 1.5, when it ran). `<SKILL_BASE>`, `$SCRIPTS`, `$HELPERS`, `$BMA_BASE` and `$REPO` are the ones `SKILL.md` defines.

This file is the host adapter between this skill and bedrock-migration-assessment. It owns
what that skill does not know: path resolution under `$BMA_BASE` (and that `$MIGRATION_DIR`
does not resolve there), the rule that this skill writes nothing into the assessment run (no
`owning_skill`, no `initiated_by`), `readiness.py` as the only handshake (A2),
`$BEDROCK_RUN_DIR` and when it is created (A3), and `usage-baseline.json`, whose Step 1.5
figures are held until A3 writes them. Everything about the assessment run itself comes from
`$BMA_BASE/SKILL.md`, which A1 loads.

The **Bedrock security posture** (Guardrails, model-invocation logging + KMS, `bedrock-runtime` VPC
endpoints, data-retention/ZDR, and the EU-AI-Act / NIST-ISO crosswalk) is owned by
bedrock-migration-assessment's Design and Generate, which this phase runs inline from the canonical
`ai/ai-security-core.md` that skill vendors; llm-to-bedrock vendors no copy and designs no posture of
its own. The **guardrail-pinned** IAM policy (the Part 4 `bedrock:GuardrailIdentifier` enforcement) and
the Guardrail resource come from the assessment's Generate — `$BMA_BASE/scripts/generate-ai.py` is the
only caller that passes a `guardrail_arn` to the shared generator. This skill's own
`scripts/iam_policy.py` is the **byte-identical** shared generator, but Execute runs it only as the fix
hint for an IAM denial (`references/execute.md`) with `--target/--region/--account-id`; the CLI has no
guardrail option, so the statements it emits are **unconditioned** and the pin is not re-derived here.

## Phase A — Assess (runs bedrock-migration-assessment's files, inline)

**Do NOT read source code, detect AI SDKs, or ask Clarify questions yourself from scratch.**
This phase reads bedrock-migration-assessment's own instruction files off disk and follows
them exactly as if that skill were running on its own: the same content, the same state file,
the same artifacts. The only difference from invoking it as a separate skill is that there is
no tool call and no turn boundary. Step 1.5 (`references/usage-profile.md`) already checked for an existing usage-API
profile and, when found, computed the figures for the Bedrock cost baseline, held in memory
until "### A3 — Locate Assess output, then establish this skill's own run state" below writes
them to `$BEDROCK_RUN_DIR/usage-baseline.json` once `$BEDROCK_RUN_DIR` exists. Phase A below
still runs fully regardless.

**Path resolution.** bedrock-migration-assessment's files name paths as `<SKILL_BASE>/...`
or as relative references (`references/phases/...`, `references/shared/...`,
`references/vendored/...`, `references/contracts/...`, `scripts/...`). Resolve every one of
them under `$BMA_BASE`: their design checker, for example, is
`$BMA_BASE/scripts/design-ai.py`. `$MIGRATION_DIR` is the one path that does **not** resolve
under `$BMA_BASE`: it is `$REPO/.migration/bma-MMDD-HHMM/`, per that skill's own Definitions.
bedrock-migration-assessment's files are **read-only** here; this phase never edits them.

**The assessment run belongs to bedrock-migration-assessment.** Its rule is "Never write into
a run directory another skill created", and its readiness check returns `not_this_skill` for
any run whose `.phase-status.json` carries `owning_skill`. So this skill never writes
anything into `$MIGRATION_DIR` itself: no `owning_skill`, no `initiated_by`, no other field
and no other file. The only writes there are the ones bedrock-migration-assessment's own
phase files make while you follow them. This skill also never reads that run's
`.phase-status.json` to make its own decisions: whether the run is usable is decided only by
`readiness.py` (A2). This skill's own state lives in `$BEDROCK_RUN_DIR` (A3).

### A1 — Run Discover, Clarify, Design, and Estimate

Tell the user, before starting:

> "I'm now running the Discover → Clarify → Design → Estimate assessment (the same logic
> `bedrock-migration-assessment` uses on its own) to detect your AI workloads and design the
> Bedrock migration. It'll ask you some questions; please answer them."

Then, in order:

1. **Load `$BMA_BASE/SKILL.md`** and follow its Definitions, Input security, "Step 0:
   Resume or start", "Combined mode" and "Readiness for other skills" sections, with
   `<SKILL_BASE>` = `$BMA_BASE`. Those sections own the resume rules, `host-answers.json`,
   `stop_after`, and what each `readiness.py` answer means; this file does not restate them.
   This skill is not a combined-mode host: Combined mode applies only to a run a host skill
   started, and this skill never writes `host-answers.json`.
   **The project root and the code directory for that skill are both `$REPO`** (Step 1's absolute path, including a temp
   clone of a GitHub URL): its Discover takes the scan route against `$REPO`, and its run
   directory lands at `$REPO/.migration/bma-MMDD-HHMM/`, never under the agent's working
   directory.
2. **Pick the run.** When `$REPO/.migration/` already has `bma-*` run directories, list them
   and ask the user whether to resume one or start fresh. On a resumed llm-to-bedrock
   migration (a `$REPO/.migration/.bedrock-bma-<id>/` already exists), offer `bma-<id>` first,
   since that is the assessment this migration already consumed. A resumed run is the one the
   user names, and that skill's Step 0 rules decide where it resumes. Otherwise its Discover
   creates a new `$REPO/.migration/bma-MMDD-HHMM/`. Set `$MIGRATION_DIR` to that directory. A
   run directory made by another skill (a gcp-to-aws or azure-to-aws assessment, for example)
   is not reused: say so, and run Assess again here.
3. **Skip a finished assessment.** When the chosen run already exists, run A2's readiness
   command on it first. On `ready: true`, do not load that skill's phases: go straight to A2.
   Any other answer continues with step 4.
4. **Read and execute** that skill's Steps 1 to 4 exactly as written: Discover
   (`$BMA_BASE/references/phases/discover/discover.md`), Clarify
   (`$BMA_BASE/references/phases/clarify/clarify-ai-only.md`), Design
   (`$BMA_BASE/references/phases/design/design-ai.md`), and Estimate
   (`$BMA_BASE/references/phases/estimate/estimate-ai.md`), including each step's own
   `.phase-status.json` updates. Discover's Step 2c offers the OpenAI, Anthropic and
   OpenRouter usage readers when they apply; accepting any of them gives Estimate real spend
   and token volumes without manual exports.
5. **Stop after Estimate.** bedrock-migration-assessment stops after Estimate on its own:
   show its summary, then continue to A2. Do not load phase files from any other skill.

If a phase file's own check fails (for example `$BMA_BASE/scripts/design-ai.py check` or
`$BMA_BASE/scripts/estimate-ai.py check`), stop and show the user exactly what it reported. Do not
patch an artifact to force a check to pass.

After Design, bedrock-migration-assessment's four measured checks are available to run on the
user's own AWS account and prompts, each answering a question Assess cannot: quota
(`$BMA_BASE/references/checks/quota-check.md`), features
(`$BMA_BASE/references/checks/features-check.md`), latency
(`$BMA_BASE/references/checks/latency-check.md`) and quality
(`$BMA_BASE/references/checks/quality-check.md`); `$BMA_BASE/SKILL.md` § Checks lists them. They
are optional and run only when the user asks. The quota check is the authoritative answer to
whether the account's Bedrock quota covers the measured traffic — the B4 preflight's RPM figure
only paces the eval — so offer it when the user asks about limits or before cutover.

### A2 — Confirm Assess is complete (readiness handshake)

Run bedrock-migration-assessment's readiness script as its SKILL.md section "Readiness for
other skills" requires. The absolute `$BMA_BASE` path makes the command work from any
directory (the script loads its siblings relative to its own file):

```bash
python3 "$BMA_BASE/scripts/readiness.py" "$MIGRATION_DIR" --through estimate
```

- **Exit 0, `"ready": true`** → continue to A3. Keep the printed `migration_id`, `run_id`,
  and every `artifacts.<file>.path` and `artifacts.<file>.sha256` (for
  `ai-workload-profile.json`, `preferences.json`, `aws-design-ai.json`, and
  `estimation-ai.json`). Phase B reads only those printed paths. When Step 1.5 did not run
  before Phase A and `$MIGRATION_DIR` now holds an `anthropic-`, `openai-` or
  `openrouter-usage-profile.json`, load `references/usage-profile.md` and follow its
  "Standalone invocation" adjustment before A3.
- **Exit 1, `"ready": false`** (any `reason`: `run_not_found`, `status_not_found`,
  `status_unreadable`, `status_invalid`, `not_this_skill`, `catalog_invalid`,
  `host_not_supported`, `phase_incomplete`,
  `artifact_missing`, `artifact_unreadable`, `profile_invalid`, `preferences_invalid`,
  `host_answers_invalid`, `host_answers_mismatch`, `design_invalid`, `estimate_invalid`, or
  `generate_invalid` and `combined_run`, which only `--through generate` returns) → **stop.**
  Show the user the `reason` and `detail`, and tell them to resume the run with
  bedrock-migration-assessment (name `$MIGRATION_DIR`), then ask me to migrate again. On
  `host_answers_invalid`, follow the `host_answers_invalid` exception in `$BMA_BASE/SKILL.md` § Readiness for other skills instead. Do not repair the run or its state file
  yourself, and do not continue to Phase B.
- **Any other exit code, or output that is not one JSON object** → **stop** and show the
  user the command's output. Do not treat it as ready.

**Re-check before every later re-read.** Whenever this skill reads one of those artifacts
again after A2 (B1, B4's `--design` argument, C0's `assess_design_sha256`, **before each
C1 to C6 dispatch**, since every agent reads `Migration plan dir:`, or any step of a resumed
session), run the same readiness command first and compare each printed `sha256`
with the one recorded in `$BEDROCK_RUN_DIR/assessment-readiness.json` (A3). A non-ready
answer stops as above. A changed hash means the assessment changed since this skill recorded
it: tell the user which file changed, overwrite `assessment-readiness.json` with the new
answer, and let C0's run-context check invalidate the dependent phase results.

### A3 — Locate Assess output, then establish this skill's own run state

**Use the SAME `$MIGRATION_DIR` that A1 resolved and A2 confirmed. Do NOT re-select a
directory here.** Re-running a "newest directory" lookup (`ls -td "$REPO/.migration"/*/ |
head -1`) at this point can select a DIFFERENT, newer run than the one A2 just verified, for
example a sibling run whose Design is still in progress. B1 would then read that sibling's
unfinished model map, with no error raised. If `$MIGRATION_DIR` is somehow unset here, that
is a bug in this phase's own state tracking: stop and report it rather than guessing a
directory.

A2's readiness answer already proved that all of these exist and pass their checks (Phase B
reads the first three):

- `aws-design-ai.json` (model mapping and architecture)
- `ai-workload-profile.json` (detected workloads)
- `preferences.json` (user preferences from Clarify)
- `estimation-ai.json` (the Bedrock cost estimate)

**Establish this skill's own run state** (read-merge-write). This skill keeps a thin
run-state file of its own, separate from the assessment run, so the AI migration appears in
the usage funnel under its own name. It declares its own state shape (phases `assess`,
`execute`); the shared DSL's read-merge-write rule applies. Never touch the assessment run's
files here (see Phase A).

1. Set `$BEDROCK_RUN_DIR` = `$REPO/.migration/.bedrock-<id>/`, where `<id>` is the basename
   of `$MIGRATION_DIR` (e.g. `.migration/.bedrock-bma-0910-1100/`). The leading dot keeps it
   out of the `ls -td "$REPO/.migration"/*/` lookup above and out of Step 1.5's `bma-*` glob,
   so it can never be mistaken for the assessment run directory; keying it to the assessment
   run means a resumed migration reuses it. `$BEDROCK_RUN_DIR` also holds
   `usage-baseline.json` when Step 1.5 (or Phase A's own fresh Discover capture) found an
   existing usage-API profile, written in step 3 below once this directory exists (see
   Step 1.5's "New artifact" section in `references/usage-profile.md` for the schema).
   - If `$BEDROCK_RUN_DIR/.phase-status.json` already exists, this migration is being
     resumed: keep the file (including its `run_id`) and continue.
   - Otherwise create the directory and write `.phase-status.json`:

     ```json
     {
       "migration_id": ".bedrock-<id>",
       "last_updated": "<ISO 8601 now>",
       "current_phase": "execute",
       "run_id": "<fresh UUID from uuidgen>",
       "owning_skill": "LLM_TO_BEDROCK",
       "phases": { "assess": "completed", "execute": "in_progress" }
     }
     ```

   The `assess`/`execute` phase names are not in the telemetry API model yet, so only the
   run-level events (`RUN_STARTED`, `RUN_COMPLETED`) leave the machine for this run. This run
   is the only telemetry attribution for the migration: bedrock-migration-assessment sends no
   telemetry and its run carries no `owning_skill`.

2. **Record the assessment this migration consumed.** Write A2's readiness JSON, exactly as
   printed, to `$BEDROCK_RUN_DIR/assessment-readiness.json`. It carries the assessment's
   `migration_id`, `run_id`, and each artifact's `path` and `sha256`. When the file already
   exists (a resumed migration) and a `migration_id`, `run_id` or `sha256` differs, tell the
   user what changed before overwriting it.

3. **Write `usage-baseline.json`, now that `$BEDROCK_RUN_DIR` exists.** If Step 1.5 (or
   Phase A's own fresh Discover capture, per Step 1.5's "Standalone invocation" note) held
   computed figures in step 7, write them to `$BEDROCK_RUN_DIR/usage-baseline.json` now,
   using the schema in Step 1.5's "New artifact" section in `references/usage-profile.md`. If no figures were held
   (zero matches in Step 1.5, and no fresh profile from Phase A's Discover either), skip this
   write entirely — `usage-baseline.json`'s absence is itself the "no baseline" signal
   `llm2bedrock-report-generator.md` §6.3 checks for.

4. After creating or validating the resumed Bedrock run, reconcile with the
   explicit project root per `references/vendored/telemetry/PROTOCOL.md` in both
   reporting modes.
