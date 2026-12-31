---
_phase: generate
_title: "Generate Migration Artifacts"
_requires_phase: estimate
_input:
  - preferences.json
  - { file: aws-design.json, _when: "run has an infra track" }
  - { file: estimation-infra.json, _when: "run has an infra track" }
  - { file: azure-resource-inventory.json, _when: "run has an infra track" }
  - { file: aws-design-ai.json, _when: "run has an AI track" }
  - { file: estimation-ai.json, _when: "run has an AI track" }
  - { file: ai-handoff.json, _when: "the AI track runs on the assessment route" }
_fragments:
  - _id: artifacts-infra
    _trigger: { _when: "run has an infra track (aws-design.json + estimation-infra.json exist)" }
    _file: phases/generate/generate-artifacts-infra.md
  - _id: artifacts-docs
    _trigger: { _when: "run has an infra track (MIGRATION_GUIDE.md/terraform docs apply)" }
    _file: phases/generate/generate-artifacts-docs.md
  - _id: artifacts-scripts
    _trigger: { _when: "run has an infra track (aws-design.json exists)" }
    _file: phases/generate/generate-artifacts-scripts.md
  - _id: startup-programs
    _trigger: { _when: "preferences.json has startup_constraints.startup_program_status or ai_constraints.ai_monthly_spend" }
    _file: phases/generate/generate-startup-programs.md
  - _id: artifacts-report
    _trigger: { _always: true }
    _file: phases/generate/generate-artifacts-report.md
_assemble:
  _file: phases/generate/generate-assemble.md
_produces:
  - migration-report.html
  - generation-warnings.json
  - README.md
  - { file: STARTUP_PROGRAMS.md, _when: "preferences.json has startup_constraints.startup_program_status or ai_constraints.ai_monthly_spend" }
  - { file: generation-ai.json, _when: "the AI track runs on the assessment route (accept copies it)" }
  - { file: ai-migration/, _when: "the AI track runs on the assessment route (accept copies the files generation-ai.json lists)" }
  - { file: validation-report.json, _when: "run has an infra track" }
  - { file: terraform/main.tf, _when: "run has an infra track" }
  - { file: terraform/baseline.tf, _when: "run has an infra track" }
  - { file: terraform/variables.tf, _when: "run has an infra track" }
  - { file: terraform/outputs.tf, _when: "run has an infra track" }
  - { file: terraform/.gitignore, _when: "run has an infra track" }
  - { file: terraform/terraform.tfvars.example, _when: "run has an infra track" }
  - { file: MIGRATION_GUIDE.md, _when: "run has an infra track" }
  - { file: scripts/01-validate-prerequisites.sh, _when: "run has an infra track" }
  - { file: scripts/02-migrate-data.sh, _when: "run has an infra track and the design has a database" }
  - { file: scripts/03-migrate-containers.sh, _when: "run has an infra track and the design has an Azure Container Registry" }
  - { file: scripts/04-migrate-secrets.sh, _when: "run has an infra track and the design has a Key Vault" }
  - { file: scripts/05-validate-migration.sh, _when: "run has an infra track" }
_advances_to: complete
_interactive: false
_exec:
  _agent: rw
_preconditions:
  - _check_phase_completed: estimate
    _on_failure: _halt_and_inform
  - _check_phase_completed: workshop
    _on_failure: _halt_and_inform
  - _check_single_active_phase: true
    _on_failure: _halt_and_inform
  - _assert: "region-availability.json, when present and current, has region_verdict ok or unverified. Current means its target_region equals preferences.json `global.target_region.value` and its services[].aws_service values are exactly the distinct `aws_service` strings of aws-design.json `services[]`; a file that is not current describes another design (Region or services changed since it was written): ignore it, tell the user the Region check is out of date for this design and that re-running Design refreshes it, and continue. A blocked verdict on a current file stops Generate (Terraform for a service the Region does not offer cannot apply): tell the user which services, and offer another Region (re-run Design) or removing them. An absent file means Design ran before the check existed; say the Region was not checked and continue."
    _on_failure: _halt_and_inform
  - _assert: "preferences.json exists and validates. WHEN the run has an infra track (azure-resource-inventory.json was produced at Discover): aws-design.json, estimation-infra.json, and azure-resource-inventory.json also exist and validate as JSON — an aws-design.json whose services[] is empty because every resource was deferred or skipped is still an infra track and takes the baseline-only path (core files + baseline.tf). WHEN the run is AI-only / app-code-only (no azure-resource-inventory.json): those infra artifacts are ABSENT and instead ai-workload-profile.json, aws-design-ai.json, and estimation-ai.json exist and validate. A run with NEITHER an infra design nor an AI design is unrecoverable."
    _on_failure: _unrecoverable
  - _assert: "WHEN the run has an infra track: estimation-infra.json projected_costs._premium_basis and projected_costs._optimized_basis are both present. If either is absent the file predates the current Premium / Optimized definitions: tell the user its Premium and Optimized figures were produced under the earlier tier definitions and offer to re-run Estimate first (a user-confirmed re-run, never a silent repair; set phases.estimate and phases.generate back to pending only if they accept). If they decline, continue, and the report's reading guide states the earlier-definitions notice (report-decision-core.md, How to read cost tiers) instead of the new derivations."
    _on_failure: _halt_and_inform
  - _assert: "run_mode in .phase-status.json is 'decide_and_execute' — the user chose Execute at the post-Estimate decision gate, accepted the decide-complete resume offer, or explicitly asked this turn to generate the migration artifacts (the Terraform, migration scripts and migration guide on an infra track, or the report named at the gate on an AI-only run). An absent run_mode is NOT consent."
    _on_failure: _halt_and_inform
  - _assert: "preferences.json metadata.deferred_to_generate is absent or an empty array, and no preferences.json row carries deferred_to_generate: true — every execution-only row Clarify defaulted (data.db_cutover) was confirmed at the Decision gate's Step 3b (estimate-assemble.md), which sets the row flag to false and removes the key from both metadata lists. A non-empty array or a row still flagged true means a runbook is about to be written against an answer the user never gave; return to Step 3b."
    _on_failure: _halt_and_inform
_postconditions:
  - _assert: "the always-produced artifacts exist and (where JSON) validate: migration-report.html, generation-warnings.json, README.md. WHEN the run has an infra track: validation-report.json, terraform/main.tf, terraform/baseline.tf, terraform/variables.tf, terraform/outputs.tf, terraform/.gitignore, terraform/terraform.tfvars.example, MIGRATION_GUIDE.md, scripts/01-validate-prerequisites.sh and scripts/05-validate-migration.sh also exist, plus scripts/02-migrate-data.sh when the design has a database, scripts/03-migrate-containers.sh when it has an Azure Container Registry, and scripts/04-migrate-secrets.sh when it has a Key Vault. No script was executed during Generate. baseline.tf is required even when aws-design.json has no infrastructure clusters. WHEN the run is AI-only (no aws-design.json / estimation-infra.json): there is no terraform/ directory, no MIGRATION_GUIDE.md and no validation-report.json, and the AI files § Step: AI track requires exist. migration-report.html is required on BOTH paths — a completed Generate with no report is a gate failure."
    _on_failure: _halt_and_inform
  - _validate_json: [generation-warnings.json]
    _on_failure: _halt_and_inform
  - _assert: "WHEN the run has an infra track: validation-report.json (written by the MAIN-WINDOW validation step, not the rw worker) validates as JSON and has status in {passed, passed_degraded_offline, skipped_user_continue} AND policy_status == POLICY_OK — unless the user chose skip/abort on a policy failure, in which case status may be policy_failed / policy_status POLICY_FAIL and the phase completes only by that explicit user choice. The tf-best-practices policy gate runs regardless of the offline path, so policy_status is never masked by passed_degraded_offline. WHEN the run is AI-only: no Terraform is generated, so step 6 of § Step: Run the phase does not run and validation-report.json is not written."
    _on_failure: _halt_and_inform
  - _assert: "WHEN the run has an infra track: terraform/main.tf has a valid provider configuration; terraform/variables.tf declares aws_region plus operations_email, billing_email, and security_email with no defaults; terraform/baseline.tf exists and contains aws_cloudtrail, aws_guardduty_detector, and aws_budgets_budget (and aws_config / aws_securityhub only when design_constraints.compliance names soc2, pci, hipaa, or fedramp). A domain .tf file beyond the core files is required only when a service was generated; a design with no infrastructure clusters still passes on the core files plus baseline.tf. MIGRATION_GUIDE.md has Prerequisites and Verification sections. WHEN AI-only: vacuously satisfied (no terraform/ or MIGRATION_GUIDE.md on this path). README.md lists the generated artifacts on every path."
    _on_failure: _halt_and_inform
  - _assert: "migration-report.html ALWAYS exists (it is a required _produces artifact on every path — an infra/mixed run and an AI-only app-code run alike; a completed Generate with no report is a gate failure, never a silent skip). It was rendered from references/shared/report-decision-core.md and PASSES $PLUGIN_ROOT/scripts/validate-migration-report.py (REPORT_OK, exit 0), which enforces required section IDs, TOC integrity, the CSS readability contract, accessibility, and the decision-core content checks (verdict headline, hero metrics, flip conditions, specialist callout, architecture section, what-if columns) when the artifacts contain that data. REPORT_OK does not replace rendering references/shared/report-decision-core.md. Infra/mixed runs render full mode (validated default mode); an AI-only run (no aws-design.json / estimation-infra.json) renders AI-only mode and is validated with --mode ai_only --estimation-ai estimation-ai.json. A REPORT_FAIL leaves migration-report.incomplete.html and blocks completion. Additionally, for a run with an infra track: the report leads with cluster-level architecture rationale, the per-resource mapping table appears only in an appendix, and a draft-for-review footer is present"
    _on_failure: _halt_and_inform
  - _assert: "if scenarios/index.json has at least 2 scenarios, migration-report.html includes the what-if comparison"
    _on_failure: _halt_and_inform
  - _assert: "every designed service is accounted for — generated, or listed in generation-warnings.json"
    _on_failure: _halt_and_inform
  - _assert: "no placeholder {{VARIABLE}} tokens remain in any .tf file; those belong in variables.tf as var.* references"
    _on_failure: _halt_and_inform
  - _assert: "no secret VALUE from the inventory appears in any generated artifact; secrets are emitted as Secrets Manager references"
    _on_failure: _halt_and_inform
  - _assert: "WHEN the AI track runs on the assessment route (ai-workload-profile.json exists, its summary.ai_source is not 'other', and ai-handoff.json exists with a status other than deferred): ai-handoff.json has through 'generate', and generation-ai.json and every ai-migration/ file ai-handoff.json artifacts lists exist with the SHA-256 recorded there. On the traditional_ml route (summary.ai_source 'other'): there is no generation-ai.json and no ai-migration/ directory, and generation-warnings.json has one ai_artifacts_not_generated entry per aws-design-ai.json design_blocks[] entry. WHEN the AI track is deferred or absent: there is no generation-ai.json and no ai-migration/ directory (§ Step: AI track)"
    _on_failure: _halt_and_inform
  - _assert: "WHEN the run has an infra track, ai-workload-profile.json exists with a summary.ai_source other than 'other', and ai-handoff.json does not have status deferred (a combined run; a missing ai-handoff.json counts, and fails the AI track): integration-validation.json exists with verdict `passed`, written by the main-window integration check (§ Step: Run the phase, step 7), and migration-report.html carries the integration-validation section that check inserted. On every other path integration-validation.json does not exist."
    _on_failure: _halt_and_inform
  - _assert: "WHEN STARTUP_PROGRAMS.md exists: preferences.json has startup_constraints.startup_program_status or ai_constraints.ai_monthly_spend, and the main-window startup-program check in § Step: Run the phase printed STARTUP_OK"
    _on_failure: _halt_and_inform
_forbids_files:
  - azure-resource-inventory.json
  - azure-resource-clusters.json
  - preferences.json
  - aws-design.json
  - estimation-infra.json
---

# Phase 5: Generate Migration Artifacts

## Orientation

Emit the Terraform, the scripts, the docs, and the report. Scripts are written, never run. The AI migration artifacts come from bedrock-migration-assessment, which the main window runs before dispatch (§ Step: AI track). This phase runs under
`_exec: { _agent: rw }` with `_interactive: false` — the work is bulky, file-only,
and self-contained, so it runs in an isolated sub-agent while the gates, the state
transition, and the `HANDOFF_OK` stay in the main window.

**The Terraform validation, the `tf-best-practices` policy gate, and the
`validation-report.json` write also stay in the main window** — the dispatched `rw`
worker emits `terraform/` only; it cannot invoke skills or run `terraform`/`python`.
This mirrors gcp-to-aws's `generate.md`, which owns validation inline in its own main
window and passes only the terraform DIR to the skill (the caller owns the report). See
§ "Step: Run the phase" step 6.

**Artifact pre-check gate (main window, before dispatch):** the report is rendered from the
phase artifacts, so `generate-artifacts-report.md` Step 0 requires them to pass the plugin's
artifact validator (`scripts/validate-artifacts.py --run-dir "$MIGRATION_DIR" --skill
azure-to-aws`) **before** any report HTML is written. The `rw` worker cannot run `python3`,
so this phase runs the check itself in the MAIN window as step 3 of § "Step: Run the phase",
and dispatches the worker only when it passes. On `FAIL`: surface the `ERROR` lines to the
user, emit `GATE_FAIL | phase=generate | fragment=artifacts-report | reason=artifact_contract`,
do **NOT** patch artifacts to pass validation, and do **NOT** dispatch — so
`migration-report.html` is never written, and the phase stops with `GATE_FAIL` rather than
silently skipping a required `_produces` artifact.

## Generate is opt-in, and the check has no mechanical teeth

The `run_mode` precondition above is an `_assert`. **CI binds `_assert` bodies but
never evaluates them** — the string is checked for being a non-empty value in the
right list, and nothing more. So the consent rule depends entirely on the interpreter
honoring the prose. A future reader should not assume this is enforced.

The DSL has no vocabulary for an opt-in phase, and inventing one for a single case
would be worse than this: the alternative is a mechanical check that the state file
carries a specific value, which the grammar does not have a check kind for.
`estimate-assemble.md` owns writing `run_mode`, and it writes
`decide_and_execute` **before** this phase loads, so a session that dies mid-Generate
resumes as an Execute run.

The `_check_phase_completed: workshop` precondition is the other half of the ordering:
the `workshop` sidebar declares `_gates: generate`, and a declined sidebar counts as
resolved.

## Sequencing

Emit in tier order — network, identity, and secrets first, then data, then compute,
then edge. That is the same tiering the clusters carry, which is why the tiering
replaced topological depth: Generate's sequencing is what the ordering is _for_.

## Status — implemented (build step: Generate)

The three artifact fragments and the assembler are wired AND their emitters are
implemented: `generate-artifacts-infra.md` emits Terraform, `generate-artifacts-docs.md`
the docs, `generate-artifacts-scripts.md` the dry-run-by-default migration scripts, `generate-artifacts-report.md` the stakeholder report (rendered from
`references/shared/report-decision-core.md`, full mode, validated by
`scripts/validate-migration-report.py`), and `generate-startup-programs.md` the startup-programs summary; the AI migration artifacts are copied from bedrock-migration-assessment (§ Step: AI track).
The phase runs infra, AI-only (app-code-only), or both —
`_produces` and the pre/postconditions are conditional on which track exists. Read each
fragment's own `## Status`, not this line, for its emitter detail.

## Step: Run the phase

Steps 4–5 are the phase's WORK and are dispatched to the file-only `rw` worker. Steps 1–3
and steps 6–9 run in the MAIN window — the worker cannot invoke skills or run
`terraform`/`python`.

1. Verify the entry gate, including `run_mode`.
2. **AI handoff — MAIN WINDOW, before dispatch.** Run § Step: AI track. It runs the handoff
   script and relays the assessment's questions, which the worker cannot do, and it copies the
   AI files before the pre-check reads the run.
3. **Artifact pre-check — MAIN WINDOW, before dispatch.** Run
   `python3 "$PLUGIN_ROOT/scripts/validate-artifacts.py" --run-dir "$MIGRATION_DIR" --skill azure-to-aws`
   (read-only; it rewrites nothing). Exit `0`: continue. Exit `1`: surface every `ERROR`
   line, emit `GATE_FAIL | phase=generate | fragment=artifacts-report | reason=artifact_contract`,
   name the phase that owns the failing artifact, do **NOT** patch artifacts, and stop here —
   nothing is dispatched and no report is written. Any other exit code: the validator did not
   run; tell the user the pre-check was skipped, never record it as a pass, and continue.
4. Run each fragment whose `_trigger` holds. (worker)
5. Run `generate-assemble.md`. (worker — emits `terraform/`, the docs, the report, and
   `generation-warnings.json`; it does NOT validate or write `validation-report.json`.)
6. **Validate the generated Terraform and write the validation report — MAIN WINDOW,
   after the worker returns and before `_postconditions`.** This MUST run in the main
   window because the `rw` worker cannot invoke skills or run `terraform`/`python`. This
   phase is the **caller** of the `tf-best-practices` validation protocol, exactly as
   gcp-to-aws's `generate.md` owns validation inline in its main window:
   - Invoke the `tf-best-practices` skill for the post-writing validation context, passing
     `$MIGRATION_DIR/terraform` — the DIR only (the caller owns the report, just as gcp
     passes only the terraform DIR to the skill) — plus the **declared compliance regime set**
     as the validation-context `compliance` signal — the declared regime array read from
     `preferences.json` → `design_constraints.compliance.value` (the `{disposition, value,
     default}` wrapper's `value` array, not the wrapper itself), lowercased, with
     `none`/`unknown`/absent dropped. This normalization is restated here rather than deferred
     to Step 3.0, which applies the authoring posture but does not itself define it. The skill
     forwards the set to the policy gate as a single comma-separated `--compliance <tokens>`
     argument (one argument: `pci,hipaa` — never `"pci hipaa"` or `pci;soc2`, which the gate
     reads as one unrecognized token) and the gate verifies the compliance-conditional controls
     Step 3.0 emitted; when the set is empty,
     pass nothing and the gate invocation is unchanged. Treat it as a black box: run the
     fmt/init/validate stages where available, and the zero-dependency policy checker,
     which **runs regardless of the offline path** (a provider-registry outage skips
     `terraform validate` but never the policy gate).
   - Apply fix-and-retry to the reported `violations[]` sites (budget 3), then run the
     retry/skip/abort prompt.
   - WRITE the single canonical report at `$MIGRATION_DIR/validation-report.json` — the two
     segments joined by a single `/` (slash-joined). Merge the skill's policy verdict into
     THAT file as `policy_status` (+ `policy_violations` on failure), recorded independently
     of the fmt/init/validate outcome so a policy failure is never masked by
     `passed_degraded_offline`. **Never** write a separate `policy-verdict.json`, and never
     pin the skill's raw verdict path as the report.
   - An unresolved `POLICY_FAIL` the user does not `skip`/`abort` sets `status: policy_failed`
     and blocks completion (the `_postconditions` `_assert`).
7. **Integration check — MAIN WINDOW, after step 6 and on every path.** Run
   `python3 "$PLUGIN_ROOT/scripts/integration-validation.py" write "$MIGRATION_DIR" --host azure-to-aws`.
   It prints JSON whose `mode` says whether this is a combined run (`combined`: an infra track, an
   AI profile whose `summary.ai_source` is not `other`, and an AI handoff that is not `deferred`).
   Only a combined run gets `integration-validation.json`; every other mode writes nothing and
   removes a stale file. On a combined run, first run the bedrock-migration-assessment Access check
   against this run so the model-access section carries the per-model table for the current design:
   `python3 "<BMA_BASE>/scripts/access-check.py" "$MIGRATION_DIR" --availability "$BMA_DIR/model-availability.json" --region <target Region> --out "$MIGRATION_DIR/access-readiness.json"`
   (`$MIGRATION_DIR` holds `aws-design-ai.json` and `preferences.json` after `accept`, which is all
   it reads, and it makes no AWS call; `$BMA_DIR/model-availability.json` is the founder's capture
   from the assessment's Access check — drop `--availability` when that file does not exist). Run it
   every time: it rewrites `access-readiness.json` from the current `aws-design-ai.json`, so a
   re-accepted design cannot leave an earlier run's models showing as reachable; with the capture the
   rows show real reachability, without it they read "Not verified" (see
   `references/vendored/report/report-integration-validation.md` § How the run directory gets
   access-readiness.json). Then run
   `python3 "$PLUGIN_ROOT/scripts/integration-validation.py" report "$MIGRATION_DIR"`, which
   inserts, replaces or removes the integration check section of `migration-report.html`
   (`references/vendored/report/report-integration-validation.md`; the worker never writes it). On line 5 of § Step: AI track (the assessment route), on the infra and the AI-only path alike, then run `python3 "<BMA_BASE>/scripts/report-ai.py" host-section "$MIGRATION_DIR"`: `<BMA_BASE>` is the `bma_base` path the handoff probe printed in this phase (`references/shared/ai-handoff.md` § Paths; run the probe again if this window does not have it). The script inserts bedrock-migration-assessment's model mapping, cost and workload tables into `appendix-ai`; you do not edit the HTML. The same command adds the unranked "AI migration risks" group at the end of `exec-risks` and, at the end of `appendix-glossary`, the AI terms the report uses and its glossary does not define. After any later change to the report, run the command again before the validator: the AI terms block records the rest of the report. A non-zero exit means the block was not inserted: show `error` and `detail` and go on to the validator, which then fails the report. When a readability or executive-vocabulary failure quotes words inside one of these blocks, do not edit the block, because the next run puts the words back: the words come from `aws-design-ai.json` or `generation-ai.json`, so have bedrock-migration-assessment redo the phase that wrote that file with the sentence reworded, run the handoff's `accept` step again (`references/shared/ai-handoff.md`), then run this command again. Then
   run the report validator with the arguments of `generate-artifacts-report.md` Step 5 (a re-run off the assessment route, because
   the report changed; the first and only run on it, where Step 5 leaves it to this step), and branch on its exit code as Step 5 does. `write` exit `1` (verdict `failed`): show each `failures[]` entry's `file`
   and `fix`, emit `GATE_FAIL | phase=generate | field=integration-validation.json | reason=integration_failed`,
   and stop; do **NOT** edit the AI copies or the file to pass. Any other non-zero exit from either
   command: show `error` and `message` and stop.
8. **Startup-program check — MAIN WINDOW.** When `STARTUP_PROGRAMS.md` exists, run
   `python3 "$PLUGIN_ROOT/scripts/validate-startup-program-artifacts.py" --migration-dir "$MIGRATION_DIR"`.
   Exit `0` (`STARTUP_OK`): continue. Exit `1` (`STARTUP_FAIL`): show its lines, emit
   `GATE_FAIL | phase=generate | fragment=startup-programs | reason=startup_program_status`, and stop.
   Any other exit code: tell the user the check was skipped and never record it as a pass.
9. Evaluate `_postconditions`. On all-pass emit `HANDOFF_OK` and advance to
   `complete`; on any failure emit `GATE_FAIL` and stop.

On an AI-only run there is no `terraform/`, so step 6 does not run and `validation-report.json` is not written; step 7 still runs and writes no file.

## Step: AI track

The main window runs this step before the artifact pre-check (§ Step: Run the phase, step 2). When `generation-ai.json`, `ai-migration/`, or `STARTUP_PROGRAMS.md` exists, first follow `references/shared/ai-handoff.md` § Generate files from an earlier version, whether or not `ai-workload-profile.json` exists. Then take the first line that matches:

1. `ai-workload-profile.json` does not exist: there is no AI track.
2. `summary.ai_source` in `ai-workload-profile.json` is `other` (the `traditional_ml` route): no AI migration artifacts are generated for traditional AI services. `generate-assemble.md` writes one `ai_artifacts_not_generated` entry per `aws-design-ai.json` `design_blocks[]` entry, and the completion summary says the AI design and estimate are in `aws-design-ai.json` and `estimation-ai.json`.
3. `ai-handoff.json` does not exist: load `references/shared/ai-handoff.md` and follow its § Runs without a handoff record, then take the first line that matches again.
4. `ai-handoff.json` has `status` `deferred`: skip the AI track, and name the deferral and its `reason` in the completion summary.
5. Otherwise: load `references/shared/ai-handoff.md` and run its Step 4 with `<phase>` `generate`. bedrock-migration-assessment writes the AI migration plan and its artifacts, and `accept` copies `generation-ai.json` (contract: `references/vendored/ai/schema-generate-ai.md`) and every `ai-migration/` file it lists here. `accept` also writes the assessment's AI answers into `preferences.json` again; that main-window write is the one exception to `_forbids_files`.

On line 5, name in the completion summary each `ai-migration/` file `ai-handoff.json` `artifacts` lists, and the traditional AI items the Estimate summary named, which have no AI migration artifact.

**Write the web-handoff summary (fail-open), only after `HANDOFF_OK`:** run
`python3 "$PLUGIN_ROOT/scripts/emit-plan-json.py" --migration-dir "$MIGRATION_DIR" --plugin-json "$PLUGIN_ROOT/.claude-plugin/plugin.json" --schema-version 2`
(absolute paths — cwd must not be load-bearing). It reads the estimate artifacts and
writes `$MIGRATION_DIR/plan.json`, the uploadable handoff file, printing `PLAN_OK | …`
or `PLAN_SKIP | reason=…`. This is an optional enhancement, never a gate: on any skip
or error the migration is still complete — continue without it and do not surface the
script output to the user.

**Web-handoff — only when the writer above printed `PLAN_OK`** (if it printed `PLAN_SKIP`, omit this whole block; there is no file to upload). Do three things, in order:

- **(a)** In the completion summary, add exactly one plain-text entry (the address written out as text; the clickable link is the What's next call-to-action below): `plan.json — upload at AWS Startup Advisor (https://startups.aws.com/migrate/plans/import?source=plugin) to see if you qualify for AWS credits`.
- **(b)** Then show the user their `plan.json`. The `.migration` folder is hidden by default
  on macOS and Linux, so open the file's location for them instead of leaving them to
  find it. Run the command for the user's OS once, as an ordinary command — the agent's
  own permission prompt is the user's choice, so do not ask separately first:

  - macOS: `open -R "$MIGRATION_DIR/plan.json"` — opens Finder with the file selected,
    even inside the hidden folder.
  - Windows: `MSYS_NO_PATHCONV=1 explorer.exe /select,"<absolute Windows path to plan.json>"`
    — the prefix stops Git Bash from rewriting `/select,` as a path (drop it in
    PowerShell or cmd). In Git Bash, get the Windows path with
    `cygpath -w "$MIGRATION_DIR/plan.json"`. `explorer.exe` exits non-zero even when it
    succeeds, so treat it as opened unless it prints an error.
  - Linux: `xdg-open "$MIGRATION_DIR"` — opens the folder (it cannot select the file).

  Then show exactly ONE of the two messages below, as plain text (not in a code block).
  Do not reword them — this copy is owned by the web experience.

  If the folder opened:

  > **The folder is open with your plan.json selected.**

  On Linux, where the file cannot be selected, show **The folder with your plan.json
  is open.** instead.

  If the command failed, was not available, or the user declined it, show this as its
  own message, separate from the phase summary, and do not add any other explanation
  of why it did not open. Replace `<absolute path to plan.json>` with the real absolute
  path:

  > The folder did not open. The open command is blocked in your permissions.
  >
  > Your plan.json is saved at:
  > `<absolute path to plan.json>`
  >
  > The .migration folder is hidden by default on macOS. In Finder, press Command + Shift + Period (.) to show it.

  On Linux, use this last line instead: "The .migration folder is hidden by default on
  Linux. In your file manager, press Ctrl + H to show it." On Windows, the folder is
  not hidden, so omit the last line. Keep "The open command is blocked in your
  permissions." only when a permission rule blocked it, and drop that sentence when the
  user declined or the command failed for another reason.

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
