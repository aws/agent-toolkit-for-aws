---
_phase: generate
_title: "Generate Migration Artifacts"
_requires_phase: estimate
_input:
  - preferences.json
  - { file: estimation-infra.json, _when: "estimation-infra.json exists" }
  - { file: estimation-ai.json, _when: "estimation-ai.json exists" }
  - { file: estimation-billing.json, _when: "estimation-billing.json exists" }
  - { file: aws-design.json, _when: "aws-design.json exists" }
  - { file: aws-design-billing.json, _when: "aws-design-billing.json exists" }
  - { file: aws-design-ai.json, _when: "aws-design-ai.json exists" }
  - { file: ai-workload-profile.json, _when: "ai-workload-profile.json exists" }
  - { file: ai-handoff.json, _when: "ai-handoff.json exists" }
  - { file: generation-ai.json, _when: "the main-window AI step copied it before dispatch" }
_fragments:
  - _id: plan-infra
    _trigger: { _when: "estimation-infra.json exists" }
    _file: phases/generate/generate-infra.md
  - _id: plan-billing
    _trigger: { _when: "estimation-billing.json exists" }
    _file: phases/generate/generate-billing.md
  - _id: artifacts-infra
    _trigger: { _when: "estimation-infra.json and aws-design.json exist (plan-infra above writes generation-infra.json first)" }
    _file: phases/generate/generate-artifacts-infra.md
  - _id: artifacts-scripts
    _trigger: { _when: "estimation-infra.json and aws-design.json exist (runs after artifacts-infra)" }
    _file: phases/generate/generate-artifacts-scripts.md
  - _id: startup-programs
    _trigger: { _when: "preferences.json has startup_constraints.startup_program_status or ai_constraints.ai_monthly_spend" }
    _file: phases/generate/generate-startup-programs.md
  - _id: artifacts-billing
    _trigger: { _when: "estimation-billing.json and aws-design-billing.json exist (plan-billing above writes generation-billing.json first)" }
    _file: phases/generate/generate-artifacts-billing.md
_assemble:
  _file: phases/generate/generate-artifacts-docs.md
_produces:
  - { file: generation-infra.json, _when: "estimation-infra.json exists" }
  - { file: generation-ai.json, _when: "ai-workload-profile.json exists and ai-handoff.json has a status other than `deferred`" }
  - { file: ai-migration/, _when: "ai-workload-profile.json exists and ai-handoff.json has a status other than `deferred`" }
  - { file: generation-billing.json, _when: "estimation-billing.json exists" }
  - { file: terraform/, _when: "generation-infra.json and aws-design.json exist" }
  - { file: scripts/, _when: "generation-infra.json and aws-design.json exist" }
  - { file: validation-report.json, _when: "generation-infra.json and aws-design.json exist; the main window writes it after the worker returns, so the worker's self-check skips it" }
  - { file: artifact-validation-status.json, _when: "generation-infra.json and aws-design.json exist; the main window writes it after the worker returns, so the worker's self-check skips it" }
  - { file: terraform/skeleton.tf, _when: "generation-billing.json and aws-design-billing.json exist" }
  - { file: STARTUP_PROGRAMS.md, _when: "preferences.json has startup_constraints.startup_program_status or ai_constraints.ai_monthly_spend" }
  - { file: integration-validation.json, _when: "aws-design.json and ai-workload-profile.json exist and ai-handoff.json does not have status `deferred`; the main window writes it after the worker returns, so the worker's self-check skips it" }
  - { file: migration-report.html, _when: "the HTML Report step's artifact validation passes and the report validator returns REPORT_OK; the report worker writes it at § HTML Report after this worker returns, so this worker's self-check skips it" }
  - MIGRATION_GUIDE.md
  - README.md
_advances_to: complete
_interactive: false
_exec:
  _agent: rw
_preconditions:
  - _assert: "Read `$MIGRATION_DIR/.phase-status.json`. If missing, invalid, or `phases.clarify` is not exactly `\"completed\"`: **STOP**. Output: \"Phase 2 (Clarify) not completed or phase state is missing/invalid. Complete Clarify before Generate.\""
    _on_failure: _halt_and_inform
  - _assert: "Read `$MIGRATION_DIR/preferences.json`. If missing: **STOP**. Output: \"Phase 2 (Clarify) not completed. Run Phase 2 first.\""
    _on_failure: _halt_and_inform
  - _assert: "When `$MIGRATION_DIR/region-availability.json` exists, check that it is current: its `target_region` equals `preferences.json` `design_constraints.target_region.value` and its `services[].aws_service` values are exactly the distinct `aws_service` strings of `aws-design.json` `services[]`. If it is not current it describes another design: ignore it, tell the user the Region check is out of date for this design and that re-running Design refreshes it, and continue. If it is current and its `region_verdict` is `blocked`: **STOP**. Output: \"Design found services that are not available in `<target_region>`: `<blocked_services>`. Choose another Region (re-run Design) or remove them from the design.\" A verdict of `unverified` does not stop Generate. A missing file means Design ran before the check existed: say the Region was not checked and continue."
    _on_failure: _halt_and_inform
  - _assert: "Check which estimation artifacts exist in `$MIGRATION_DIR/`: `estimation-infra.json` (infrastructure estimation), `estimation-ai.json` (AI workload estimation), `estimation-billing.json` (billing-only estimation). If **none** of these estimation artifacts exist: **STOP**. Output: \"No estimation artifacts found. Run Phase 4 (Estimate) first.\""
    _on_failure: _halt_and_inform
  - _assert: "**Tier-basis check.** When `estimation-infra.json` exists, confirm `projected_costs._premium_basis` and `projected_costs._optimized_basis` are both present. If either is absent the file predates the current Premium / Optimized definitions: tell the user its Premium and Optimized figures were produced under the earlier tier definitions and offer to re-run Phase 4 (Estimate) first (user-confirmed per `shared/handoff-gates.md`; set `phases.estimate` and `phases.generate` back to `\"pending\"` only if they accept). If they decline, continue, and the report's reading guide states the earlier-definitions notice (`report-decision-core.md`, How to read cost tiers) instead of the new derivations."
    _on_failure: _halt_and_inform
  - _assert: "**Compliance-estimate staleness guard.** When `estimation-infra.json` exists, read `preferences.json` → `design_constraints.compliance.value` (absent / `none` / `unknown` → treat as no gating framework declared) and check whether it contains any of `soc2`, `pci`, `hipaa`, `fedramp` — the same gating set `generate-artifacts-infra.md` uses to decide whether `baseline.tf` emits the Config + Security Hub compliance controls. If it does, `estimation-infra.json` → `projected_costs.breakdown` MUST already contain a `security_baseline_compliance` entry (added whenever Estimate ran with the compliance answer correctly read). If that entry is **missing** — a run whose Estimate saw an empty/absent compliance value even though Clarify recorded a gating framework, most likely because Estimate ran before the `design_constraints.compliance.value` reader fix — the budget and report totals downstream would **understate**: Generate would still correctly emit the compliance controls in `baseline.tf` (it reads the same field, already correct), but their cost would be silently absent from `aws_budgets_budget.limit_amount` and every report cost table. **STOP.** Emit `GATE_FAIL | phase=generate | field=estimation-infra.json.projected_costs.breakdown.security_baseline_compliance | reason=stale_downstream`. Tell the user: \"Your declared compliance requirement ([frameworks]) will add AWS Config and Security Hub controls to the generated Terraform, but the cost estimate on file was computed before that requirement was applied — it's missing that line item, so your budget and report totals would understate the real cost. Re-run Phase 4 (Estimate) to refresh it, then come back to Generate.\" **Do NOT** patch `estimation-infra.json` to add the missing entry, and do NOT proceed to Stage 1 — per `shared/handoff-gates.md`'s re-entry protocol, this is a user-confirmed re-run, not a silent repair. If the user confirms, set `phases.estimate` (and `phases.generate`, if not already `\"pending\"`) back to `\"pending\"` before re-running Estimate."
    _on_failure: _halt_and_inform
_postconditions:
  # Stage 1 route gates (fail closed)
  - _assert: "If `estimation-infra.json` exists -> require `generation-infra.json`"
    _on_failure: _halt_and_inform
  - _assert: "If `ai-workload-profile.json` exists and `ai-handoff.json` exists and is not `deferred` -> require `generation-ai.json`, and `ai-handoff.json` with `through` `generate`"
    _on_failure: _halt_and_inform
  - _assert: "If `estimation-infra.json` exists -> `generation-infra.json` passes `generate-infra.md` § Output Validation Checklist"
    _on_failure: _halt_and_inform
  - _assert: "If `estimation-billing.json` exists -> require `generation-billing.json`"
    _on_failure: _halt_and_inform
  - _assert: "If `estimation-billing.json` exists -> `generation-billing.json` passes `generate-billing.md` § Output Validation Checklist"
    _on_failure: _halt_and_inform
  # Stage 2 route gates (fail closed)
  - _assert: "If infra artifact route is active (`generation-infra.json` AND `aws-design.json`) -> require `terraform/`, `scripts/`, and `validation-report.json`. Run `python3 \"$PLUGIN_ROOT/skills/tf-best-practices/scripts/validate-terraform-report.py\" \"$MIGRATION_DIR/validation-report.json\"` and require exit 0. This verifies the complete v2 record, including its permitted completion status and `POLICY_OK`; a partial report with only those two fields is insufficient. A skipped or aborted policy failure does not authorize infrastructure completion."
    _on_failure: _halt_and_inform
  - _assert: "If infra artifact route is active -> `generate-artifacts-infra.md` § Phase Completion's artifact output gate holds, including `terraform/baseline.tf`"
    _on_failure: _halt_and_inform
  - _assert: "For that same infra route, require `artifact-validation-status.json` to be valid JSON with `artifact_status` exactly `ARTIFACTS_OK`. Missing, failed, or unexecuted checks block completion."
    _on_failure: _halt_and_inform
  - _assert: "If AI route is active (`generation-ai.json` AND `aws-design-ai.json`) -> require every `ai-migration/` file `ai-handoff.json` lists under `artifacts`, each matching its SHA-256"
    _on_failure: _halt_and_inform
  - _assert: "If billing artifact route is active (`generation-billing.json` AND `aws-design-billing.json`) -> require `terraform/skeleton.tf`"
    _on_failure: _halt_and_inform
  - _assert: "If `aws-design.json` and `ai-workload-profile.json` exist and `ai-handoff.json` does not have `status` `deferred` (a combined run; a missing `ai-handoff.json` counts, and fails the AI track) -> require `integration-validation.json` with verdict `passed`, written by § Integration Check. Otherwise require that `integration-validation.json` does not exist."
    _on_failure: _halt_and_inform
  # Documentation gate (always)
  - _assert: "Require `MIGRATION_GUIDE.md` and `README.md`"
    _on_failure: _halt_and_inform
---
# Phase 5: Generate Migration Artifacts (Orchestrator)

## Telemetry boundary (MAIN WINDOW)

Load `references/vendored/telemetry/PROTOCOL.md` from the GCP skill root, including
when this phase is executed inline by another skill. In `cli` mode, reconcile
after each persisted `.phase-status.json` update and before waiting, returning,
or advancing, including the final completion write. In `hook` mode, leave
reporting to the configured hooks.

> **CONSENT GUARD (check before Step 1):** This phase runs only by explicit
> opt-in. If `.phase-status.json` → `run_mode` is not `"decide_and_execute"`:
> when this turn's user message is an explicit Execute request ("generate the
> Terraform", "create the migration scripts", gate choice C), set
> `run_mode: "decide_and_execute"` (read-merge-write) and proceed; otherwise
> STOP — do not generate anything — and re-present the Decision gate (or the
> decide-complete resume offer) from `estimate.md` / `SKILL.md`.

**Execute ALL steps in order. Do not skip or optimize.**

## Overview

The Generate phase has **2 mandatory stages** that run sequentially:

1. **Stage 1: Migration Planning** — Produces execution plans (JSON) from estimation + design artifacts
2. **Stage 2: Artifact Generation** — Produces deployable code (Terraform, scripts, adapters, docs) from plans + designs

Both stages must complete for the phase to succeed.

## Execution model (MAIN WINDOW)

Load `references/vendored/dsl/INTERPRETER.md` and run this file's frontmatter per its § `_exec` (How to dispatch, with the context block `Skill: gcp-to-aws` and `Phase file: references/phases/generate/generate.md`) and its § Gate protocol.
The worker runs the `_fragments` in list order, each whose `_trigger` holds, and then the `_assemble` file. The Stage 1 plan fragments come first in that list. **MUST proceed only after Stage 1 completes.**
Every step below marked `(MAIN WINDOW)` stays in this window: the `rw` worker has no shell, cannot prompt the user and cannot write `.phase-status.json`.
On a host with no sub-agent tool, run the same order inline.

## Step: Run the phase

### Entry gate (MAIN WINDOW)

Apply the CONSENT GUARD above, then evaluate `_preconditions` (frontmatter) in order. Each one that fails STOPs the phase before dispatch, with the output its text names.

### Stage 1 dirty-state (MAIN WINDOW)

**Dirty-state tracking**: Before producing any Stage 1 outputs, set `dirty_state` in `.phase-status.json`:

```json
"dirty_state": {
  "phase": "generate",
  "stage": "stage_1_planning",
  "started_at": "<ISO 8601 UTC>",
  "partial_outputs": [],
  "missing_outputs": ["generation-infra.json", "generation-ai.json", "generation-billing.json"]
}
```

Trim `missing_outputs` to only the artifacts expected for the active routes. Update `partial_outputs` and `missing_outputs` after each sub-file completes.

The main window writes this block before the AI step, because the `rw` worker cannot write `.phase-status.json`. It updates both lists after the AI step, and again from the files on disk when the worker returns.

### AI Migration Plan and Artifacts (MAIN WINDOW, before dispatch)

IF `ai-workload-profile.json` exists AND `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then continue below.

IF `ai-workload-profile.json` exists AND `ai-handoff.json` has a `status` other than `deferred`:

> Load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `generate`. bedrock-migration-assessment writes the AI migration plan and its artifacts, and `accept` copies `generation-ai.json` and every `ai-migration/` file it lists here. This skill does not write AI artifacts of its own.

Produces: `generation-ai.json`, `ai-migration/`

### Dispatch (worker)

Dispatch the worker per § Execution model. It runs the fragments `plan-infra`, `plan-billing`, `artifacts-infra`, `artifacts-scripts`, `startup-programs` and `artifacts-billing`, each when its `_trigger` holds, and then the docs assembler, `generate-artifacts-docs.md`. The worker writes files only: it runs no command, prompts no one and does not touch `.phase-status.json`. The worker skips the Telemetry boundary and Execution model sections: it loads only its fragments, the files they load, and the docs assembler.
Each fragment's and the assembler's own `Completion Handoff Gate` / `Phase Completion` artifact gate is fragment work: the worker runs it, and a failure ends the worker with `WORKER_BLOCKED` (these are not the phase `_postconditions` it skips). Four `_produces` outputs are written after this worker returns, three by the main window and `migration-report.html` by the report worker: `validation-report.json` (§ Terraform validation), `artifact-validation-status.json` (§ Final infrastructure artifact checks), `integration-validation.json` (§ Integration Check) and `migration-report.html` (§ HTML Report). The worker's `_produces` self-check and every fragment and assembler gate do not require them, and their absence is not a `WORKER_BLOCKED` reason; the phase `_postconditions` still require them once those steps have run.
When it returns `WORKER_BLOCKED`, do NOT advance: go to Phase Completion, emit `GATE_FAIL | phase=generate | field=<the reason the worker named> | reason=missing`, and STOP even if every `_postconditions` existence check passes.

### Stage 2 dirty-state (MAIN WINDOW, after the worker returns)

**Dirty-state tracking**: Before producing any Stage 2 outputs, update `dirty_state` in `.phase-status.json`:

```json
"dirty_state": {
  "phase": "generate",
  "stage": "stage_2_artifacts",
  "started_at": "<ISO 8601 UTC>",
  "partial_outputs": ["generation-infra.json"],
  "missing_outputs": ["terraform/", "scripts/", "MIGRATION_GUIDE.md", "README.md"]
}
```

Carry forward `partial_outputs` from Stage 1. Trim `missing_outputs` to only the artifacts expected for the active routes plus mandatory docs. Update after each sub-file completes.

The main window writes this block once the worker returns, with `partial_outputs` and `missing_outputs` taken from the files on disk, and updates both lists after each step below that writes an output.

### Terraform validation (MAIN WINDOW, after the worker returns)

When the infrastructure artifact route is active (`generation-infra.json` AND `aws-design.json`):

After the worker returns, validate `$MIGRATION_DIR/terraform` and write
`$MIGRATION_DIR/validation-report.json`.

**Invoke the `tf-best-practices` skill for the post-writing validation context** — tell it the
`terraform/` directory has been written and pass `$MIGRATION_DIR/terraform` as the target dir.
Also pass the **declared compliance regime set** as the validation-context `compliance` signal —
the same normalized array from `generate-artifacts-infra.md` Step 1.5 item 0 (`preferences.json`
→ `design_constraints.compliance.value`, lowercased, `none`/`unknown`/absent dropped) that the
Step 3.0 authoring posture used — so the skill forwards it to the policy gate as
`--compliance <tokens>` and the gate verifies the compliance-conditional controls Step 3.0 emitted.
When that set is empty, pass nothing: the gate invocation is then unchanged.
Treat it as a **black box**: follow the validation protocol and policy verdict it returns (exit
codes, `violations[]` shape). Do **not** reach into its internal files — it evolves
independently.

> The authoring posture was already applied at `generate-artifacts-infra.md` **Step 3.0**, so the generated Terraform should
> pass by construction; this step re-verifies the statically checkable subset and produces the
> machine-readable verdict.

This phase is the **caller** in that protocol. `tf-best-practices` is a read-only verdict
producer — it reports whether the Terraform passes. This phase owns everything the skill does
NOT: pass `$MIGRATION_DIR/terraform` as the target dir, run the fmt/init/validate stages, apply
the fix-and-retry edits to the reported `violations[]` sites (budget 3), run the retry/skip/abort
prompt, and write `validation-report.json`.

Caller responsibilities specific to this phase (not owned by the skill):

- Record the skill's policy verdict into `validation-report.json` as `policy_status`
  (+ `policy_violations` on failure). The verdict is recorded independently of the fmt/init/
  validate outcome, so a policy failure is never masked by `passed_degraded_offline`.
- An unresolved `POLICY_FAIL` that the user does not `skip`/`abort` sets top-level
  `status: "policy_failed"` and blocks Phase Completion (see below).

After writing the report, run its deterministic record validator:

```bash
python3 "$PLUGIN_ROOT/skills/tf-best-practices/scripts/validate-terraform-report.py" \
  "$MIGRATION_DIR/validation-report.json"
```

A nonzero result blocks completion. Correct the report to reflect the actual
commands and outcomes, and fix/recheck any failed Terraform stage; never invent
a successful check to satisfy the report schema. A skipped or failed Terraform
validation is not a successful infrastructure validation.

Report the result in these lines:

```
- validation-report.json (status: <validation_status>)
Validation: <validation_status> (attempts=<N>, errors_fixed=<N>)
```

### Integration Check (MAIN WINDOW, after documentation and before the HTML report)

AFTER generate-artifacts-docs.md completes, run:

```bash
python3 "$PLUGIN_ROOT/scripts/integration-validation.py" write "$MIGRATION_DIR" --host gcp-to-aws
```

It prints JSON whose `mode` says whether this is a combined run (`combined`: an infrastructure design, an AI profile and an AI handoff that is not `deferred`). Only a combined run gets `integration-validation.json` (contract: the plugin's `integration-validation.schema.json`); for every other mode the script writes nothing and removes a stale file. Branch on the exit code:

- `0`: continue.
- `1` (verdict `failed`): show the user each `failures[]` entry's `file` and `fix`, continue to the HTML report so it shows the failed check, and let Phase Completion fail. Do **NOT** edit the AI copies or the file to pass; each `fix` names the step to run again.
- any other code: show `error` and `message`; the check did not run, so Phase Completion fails on a combined run.

### HTML Report (MAIN WINDOW, after the Terraform validation step)

AFTER generate-artifacts-docs.md completes:

> Load `generate-report.md` and run its steps in order.

Produces: `migration-report.html`

**Report rules load at this step.** `generate-artifacts-report.md` and the report contract it loads are read only in the report worker's window, which `generate-report.md` Step B dispatches, and not earlier. `references/phase-load-manifest.json` counts them on `generate: report worker`. This window pays for `generate-report.md`, `shared/validate-artifacts.md` and `shared/validate-migration-report.md`, which the always-on route counts.

**Validation gate:** Report generation runs `shared/validate-artifacts.md` first. If validation emits `GATE_FAIL`: log the failure to the user, **do not write** `migration-report.html`, and continue with § Final infrastructure artifact checks (report is optional output; validation failure is not a silent skip). Do **NOT** patch artifacts to pass validation.

After writing `migration-report.html`, run `python3 "$PLUGIN_ROOT/scripts/integration-validation.py" report "$MIGRATION_DIR"`, which inserts, replaces or removes the integration check section (`references/vendored/report/report-integration-validation.md`; never write that section by hand). Then run `shared/validate-migration-report.md` (automated script). `REPORT_OK` means the decision-core content checks passed, not that the section IDs alone were present — the HTML must still have been rendered from `references/shared/report-decision-core.md`. Branch on the shell exit code per that doc's table — `0` (`REPORT_OK`), `1` (`REPORT_FAIL`: remove or rename incomplete HTML and warn the user — do not present a stub report as complete), or anything else (validator did not run, e.g. `python3` missing — tell the user validation was skipped, do not treat it as pass or fail).

**Where the report checks run.** A second `rw` worker writes the report and nothing else, and every command stays in this window. The report reads `validation-report.json`: the report worker is dispatched from this step, after § Terraform validation wrote that file. The step's three commands run here: the startup-program check (`validate-artifacts.md` check 16) before the dispatch, and the report validator and the open-in-browser step after the report worker returns. The report's rendering rules and inputs are unchanged. This step runs both report checks itself and does not rely on the report worker's status line: artifact validation (`shared/validate-artifacts.md`, `generate-report.md` Step A, before the dispatch and before any HTML is written) and the report validator (`$PLUGIN_ROOT/scripts/validate-migration-report.py`, per `shared/validate-migration-report.md`, `generate-report.md` Step C, after `migration-report.html` is written).

### Final infrastructure artifact checks (MAIN WINDOW)

When the infrastructure artifact route is active, run the shared read-only
checker after all Terraform, script, and documentation producers finish:

```bash
python3 "$PLUGIN_ROOT/skills/tf-best-practices/scripts/validate-migration-artifacts.py" \
  "$MIGRATION_DIR" --json "$MIGRATION_DIR/artifact-validation-status.json"
```

This checker adds bounded cross-file checks, including literal RDS backup and
maintenance-window conflicts. It does not replace Terraform validation or the
`POLICY_OK` requirement, and it does not execute migration scripts. The
Heroku-specific `--require-postgres-script` flag does not apply to this route:
GCP uses its own migration-script naming and execution contract.

Only exit `0` with `artifact_status: "ARTIFACTS_OK"` permits the completion
check. On exit `1` or `2`, surface the findings/error and stop with `GATE_FAIL`;
a missing checker or unsupported shape is not a pass. The checker output is
already the report; do not rewrite it as a success summary.

### Startup-program check (MAIN WINDOW)

When `STARTUP_PROGRAMS.md` exists: after writing, run `scripts/validate-startup-program-artifacts.py` with `--migration-dir $MIGRATION_DIR` (see `validate-artifacts.md` check 16)

## Phase Completion

Load `shared/handoff-gates.md`. **Re-read from disk** before checking.

Verify both stages are complete: evaluate `_postconditions` (frontmatter).

If any active route is missing expected outputs: Emit `GATE_FAIL | phase=generate | field=<artifact> | reason=missing`. **Do NOT modify artifacts.** STOP — do not mark phase complete.

**On PASS:** Emit `HANDOFF_OK | phase=generate | artifacts=<key files verified>`.

After `HANDOFF_OK`, use the Phase Status Update Protocol (read-merge-write) to update `.phase-status.json` — **in the same turn** as the summary below:

- Set `phases.generate` to `"completed"`
- Set `current_phase` to `"complete"`

**Write the web-handoff summary (fail-open):** run
`python3 "$PLUGIN_ROOT/scripts/emit-plan-json.py" --migration-dir "$MIGRATION_DIR" --plugin-json "$PLUGIN_ROOT/.claude-plugin/plugin.json" --schema-version 2`
(absolute paths — cwd must not be load-bearing). It reads the estimate artifacts and writes `$MIGRATION_DIR/plan.json`, the uploadable handoff file, printing `PLAN_OK | …` or `PLAN_SKIP | reason=…`. This is an optional enhancement, never a gate: on any skip or error the migration is still complete — continue without it and do not surface the script output to the user. When it printed `PLAN_OK`, present the web-handoff block described after the Output section below.

## Summary

**Use structured completion reporting** in the shape below. Present final summary to user:

```
Phase 5 (Generate) complete.

✓ Produced:
  - generation-infra.json: [X]-week migration plan
  - terraform/: [N] files (list key files)
  - scripts/: [N] files
  - MIGRATION_GUIDE.md: [N] sections
  - README.md: artifact catalog + quick start
  - migration-report.html: executive summary
  - migration-report.pdf: PDF version [or "skipped — no converter available"]

⊘ Skipped (not applicable):
  - [artifact]: [reason]

⚠ Skipped (non-blocking failure):
  - migration-report.html: [failure reason]  ← only if report generation failed
```

After the structured block, include:

1. **Plans generated** — List all `generation-*.json` files produced
2. **Artifacts generated** — List all directories and files created (terraform/, scripts/, ai-migration/, MIGRATION_GUIDE.md, README.md). Include `migration-report.html` only if it exists.
3. **Validation status** — If `$MIGRATION_DIR/validation-report.json` exists, report its actual `status` and `policy_status`. For `passed_degraded_offline`, describe the recorded `terraform init` network failure and the skipped validation. For `skipped_user_continue`, describe the actual failed or unavailable check and the user's choice. A broken CLI shim is not a registry outage. State that Terraform validation remains unverified until the skipped checks run successfully. The policy gate must report `POLICY_OK` before infrastructure Generate completes (see § Terraform validation above).
4. **Key timelines** — Highlight migration timeline from the generation plans
5. **Key risks** — Highlight top risks from the generation plans
6. **TODO markers** — Note any TODO markers in generated artifacts that require manual attention
7. **Next steps** — Recommend reviewing generated artifacts, customizing TODO sections, and beginning migration execution

Output to user:

- If `migration-report.html` exists: "Phase 5 of 6 complete (Generate). All required phases of the GCP-to-AWS migration analysis are complete. Your migration report is ready at $MIGRATION_DIR/migration-report.html." If `phases.feedback` is `"pending"`, make the one-line feedback offer from `SKILL.md` (Feedback sidebar, After Generate) the last line of the completion message, after the web-handoff block below when that block is shown.
- If `migration-report.html` is missing: "Phase 5 of 6 complete (Generate). All required phases of the GCP-to-AWS migration analysis are complete. Markdown documentation is available at $MIGRATION_DIR/MIGRATION_GUIDE.md and $MIGRATION_DIR/README.md. (HTML report generation is optional and non-blocking.)" If `phases.feedback` is `"pending"`, make the one-line feedback offer from `SKILL.md` (Feedback sidebar, After Generate) the last line of the completion message, after the web-handoff block below when that block is shown.

**Web-handoff — only when the writer above printed `PLAN_OK`** (if it printed `PLAN_SKIP`, omit this whole block; there is no file to upload). Do three things, in order:

- **(a)** In the `✓ Produced` list in the Summary above, add exactly one entry as **plain text** — that list renders inside a code block, where Markdown links do not work, so write the address out as text here (the clickable link is the What's next call-to-action below): `plan.json — upload at AWS Startup Advisor (https://startups.aws.com/migrate/plans/import?source=plugin) to see if you qualify for AWS credits`. Keep every existing entry on its own line; do not merge, collapse, or re-wrap them.
- **(b)** Then show the user their `plan.json`. The `.migration` folder is hidden by default
  on macOS and Linux, so open the file's location for them instead of leaving them
  to find it. Run the command for the user's OS once, as an ordinary command — the
  agent's own permission prompt is the user's choice, so do not ask separately
  first:

  - macOS: `open -R "$MIGRATION_DIR/plan.json"` — opens Finder with the file
    selected, even inside the hidden folder.
  - Windows: `MSYS_NO_PATHCONV=1 explorer.exe /select,"<absolute Windows path to plan.json>"`
    — the prefix stops Git Bash from rewriting `/select,` as a path (drop it in
    PowerShell or cmd). In Git Bash, get the Windows path with
    `cygpath -w "$MIGRATION_DIR/plan.json"`. `explorer.exe` exits non-zero even
    when it succeeds, so treat it as opened unless it prints an error.
  - Linux: `xdg-open "$MIGRATION_DIR"` — opens the folder (it cannot select the
    file).

  Then show exactly ONE of the two messages below, as plain text (not in a code
  block). Do not reword them — this copy is owned by the web experience.

  If the folder opened:

  > **The folder is open with your plan.json selected.**

  On Linux, where the file cannot be selected, show **The folder with your
  plan.json is open.** instead.

  If the command failed, was not available, or the user declined it, show this
  as its own message, separate from the phase summary, and do not add any other
  explanation of why it did not open. Replace `<absolute path to plan.json>`
  with the real absolute path:

  > The folder did not open. The open command is blocked in your permissions.
  >
  > Your plan.json is saved at:
  > `<absolute path to plan.json>`
  >
  > The .migration folder is hidden by default on macOS. In Finder, press Command + Shift + Period (.) to show it.

  On Linux, use this last line instead: "The .migration folder is hidden by
  default on Linux. In your file manager, press Ctrl + H to show it." On Windows,
  the folder is not hidden, so omit the last line.

  Adjust only the first line: if the migration report also failed to open, start
  with "The report and the folder did not open." instead; keep "The open command
  is blocked in your permissions." only when a permission rule blocked it, and
  drop that sentence when the user declined or the command failed for another
  reason.

- **(c)** Then append the What's next block below, verbatim, replacing `<run_id>` in both links with the run's `run_id` (from `.phase-status.json`), lowercased if it is a UUID so the `run=` value matches the plan's `runId`. It MUST begin with the "💬 What's next" heading. The call-to-action must be a Markdown link so it renders as clickable text with no bare URL. Never name AWS Startup Advisor's import page without its address: if you shorten or restate any of this, keep the address. (The plain-text mentions use `?source=plugin` without `run=` on purpose, to stay short; the two links in this block carry the run.) Do not reword it — this copy is owned by the web experience:

> **💬 What's next**
>
> - **Refine your plan**
>   Tell me what to change. For example: "use Fargate instead," "make it multi-region," or "reduce the cost."
> - **See your AWS credits**
>   Sign in with your AWS Builder ID (or create one) on [AWS Startup Advisor](https://startups.aws.com/migrate/plans/import?source=plugin&run=<run_id>), the AWS Startups site where you import your migration plan, then upload plan.json to see the AWS migration credits you qualify for.
>
> [Go to AWS Startup Advisor →](https://startups.aws.com/migrate/plans/import?source=plugin&run=<run_id>)
>
> After you upload, you also get:
>
> - Interactive plan dashboard
> - Monthly cost estimate
> - Migration paths: AI agent, AWS expert, or AWS Partner

**BigQuery follow-up:** after the summary and the web-handoff block (when shown), apply `SKILL.md` Workflow Execution step 10 last. It does nothing when BigQuery was not detected.

_Breadcrumbs are emitted only after outer-run `HANDOFF_OK` — never on `GATE_FAIL`, never from inner workshop reprices._
