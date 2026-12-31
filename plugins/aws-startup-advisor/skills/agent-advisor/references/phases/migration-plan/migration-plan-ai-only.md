---
_fragment: migration-plan-ai-only
_of_phase: migration-plan
---

# AI-only migration plan without gcp-to-aws

Loaded by `migration-plan.md` Step -1 when gcp-to-aws is not installed and `scope` found no Google Cloud infrastructure in `$REPO`. The plan covers the AI workloads only. They run in the sibling bedrock-migration-assessment skill in combined mode with host identifier `AGENT_ADVISOR`, exactly as in `migration-plan-ai-track.md`, but through this skill's own commands. Never read a gcp-to-aws file while following this file, and never load `migration-plan-gcp-constraints.md` or `migration-plan-ai-track.md`.

## Paths

- `HANDOFF` means `python3 "$ADVISOR_BASE/scripts/bma-handoff.py"`. Its `scope` and `ai-only` commands are this skill's own (`scripts/bma_ai_only.py`) and work without gcp-to-aws.
- `<BMA_BASE>` is the absolute `bma_base` path that `HANDOFF ai-only probe` prints. While you follow a bedrock-migration-assessment file, its `<SKILL_BASE>` and every relative `references/...` or `scripts/...` path in it resolve under `<BMA_BASE>`.
- `$MIGRATION_DIR` is this plan's directory (Step 1). `$BMA_DIR` is the assessment's own run directory, `$REPO/.migration/<assessment_dir>/`, where `assessment_dir` is the value `HANDOFF ai-only host-answers` records in `$MIGRATION_DIR/ai-handoff.json`.

## Step 1: State and directory

Run `migration-plan.md` Step 0, then its Step 1 with two changes: write no provider `.phase-status.json` envelope, and skip its bullet for an AI-only plan directory, which applies only on the gcp-to-aws path. A first entry needs an empty `$MIGRATION_DIR`. On re-entry the directory holds `ai-handoff.json` with `mode` `ai_only` and the files this file writes (`migration-plan-injection.json`, the scan, the neutral profile, and the copies `accept` makes); a `.phase-status.json` (a gcp-to-aws plan started while gcp-to-aws was installed) or another skill's handoff record means the directory is not this plan's: leave it untouched, choose an unused directory as that Step 1 does for a first entry, rewrite `migration_plan_ctx` with it, and continue there. `ai-only open` refuses such a directory with `directory_in_use`. Then run `migration-plan.md` Step 2 (the injection context) and tell the user:

> "I'm now generating the AI part of the migration plan, with the AI workloads designed and priced by the Bedrock migration assessment. gcp-to-aws, which plans Google Cloud infrastructure, is not installed, and I found no Google Cloud infrastructure in the repository, so this plan covers the AI workloads only. If the app does run on Google Cloud, install gcp-to-aws and run the migration plan again; it starts a new plan directory and leaves this one as it is."

## Step 2: Probe

Run `HANDOFF ai-only probe`. On `status` `absent`, tell the user that bedrock-migration-assessment designs the AI workloads and is not installed, ask them to install it from the same plugin as agent-advisor, and stop with `phases.migration_plan` `"in_progress"`. On `tampered`, say its results cannot be trusted, ask them to reinstall it, and stop the same way.

## Step 3: Scan and open the handoff

1. Load `<BMA_BASE>/references/phases/discover/discover-app-code.md` and follow it against `$REPO`, under the same secret-file rule. Write the profile it builds to `$MIGRATION_DIR/ai-workload-profile.scan.json`. When its detection gate exits without a profile, no AI workload was found: tell the user the plan is built on the AI design, so this phase cannot build one, and follow `migration-plan.md` § Failure handling.
2. Run `HANDOFF ai-only open "$MIGRATION_DIR" --scan "$MIGRATION_DIR/ai-workload-profile.scan.json"`. It checks the scan with the assessment's validator, writes `ai-workload-profile.neutral.json`, and opens `ai-handoff.json`. Running it again withdraws the files an earlier accept copied.

## Step 4: Start the assessment

Load `<BMA_BASE>/SKILL.md` in combined mode, with the host identifier `AGENT_ADVISOR` and the absolute path of `$MIGRATION_DIR/ai-workload-profile.neutral.json`. It creates `$BMA_DIR`, runs its Discover on that profile, and returns control here. Do not write into `$BMA_DIR` yourself.

## Step 5: Run each assessment phase

For `<phase>` `clarify`, `design`, `estimate`, then `generate`:

1. Run `HANDOFF ai-only host-answers "$MIGRATION_DIR" "$BMA_DIR" --stop-after <phase>`.
2. Resume `<BMA_BASE>/SKILL.md` on `$BMA_DIR`. Relay its questions to the user and the answers back; present the injected region and any other value from `migration-plan-injection.json` as the pre-selected answer. It stops after `<phase>`.
3. Run `HANDOFF ai-only accept "$MIGRATION_DIR" "$BMA_DIR" --through <phase>`. It re-checks the run with the assessment's `readiness.py` and copies its artifacts into `$MIGRATION_DIR`, with each file's SHA-256 in `ai-handoff.json`.

After the `design` accept, run `migration-plan.md` Phase C's unit correlation and Step 3.5 on `$MIGRATION_DIR/aws-design-ai.json`; they read the same files on this plan.

## Step 6: Finish

Run `migration-plan.md` Step 5, Step 5.5 and Step 6. Skip Step 5.6: there is no `migration-report.html`. Instead of gcp-to-aws Generate's summary, show the assessment's Generate summary, and say once more that the plan covers the AI workloads only.

## Resume

On re-entry, when `$MIGRATION_DIR/ai-handoff.json` has `mode` `ai_only`: run Step 2. When the record has no `assessment_dir`, run Steps 3 and 4 again. Otherwise set `$BMA_DIR` from it. When `through` is `generate`, run Step 6; otherwise run Step 5 from the phase after `through` (from `clarify` when it has none).

## Errors

Every command except `ai-only probe` (Step 2 handles its `status`) prints `{"ok": false, "error": ..., "detail": ...}` on failure. Quote `detail` and follow the row:

| `error` | What to do |
| ------- | ---------- |
| `bma_absent`, `bma_tampered` | Follow Step 2's rows. |
| `scan_unreadable`, `scan_invalid` | The scan cannot be read or was rejected. Fix it from the findings and run Step 3 again. |
| `handoff_not_open`, `handoff_unreadable` | Run Step 3 again, then Steps 4 and 5. A record that cannot be parsed is replaced only when the directory holds nothing but this plan's injection, scan and neutral profile; otherwise `open` prints `directory_in_use`. |
| `directory_in_use` | `$MIGRATION_DIR` holds another skill's handoff. Choose an unused plan directory as Step 1 does, record it in `migration_plan_ctx`, and start again from Step 1 in that directory, so the injection context is written there before the scan. |
| `handoff_mismatch` | `$BMA_DIR` is not the run this handoff opened, or another skill started it. Use the `assessment_dir` in `ai-handoff.json`, or run Steps 3 to 5 again with a new assessment run. |
| `assessment_profile_mismatch` | `$BMA_DIR` holds another profile. Run Steps 3 to 5 again with a new assessment run. |
| `assessment_not_ready` | The assessment run has not finished `<phase>` (see `reason`). Resume it as in Step 5.2, then accept again. When `reason` is `host_answers_invalid`, run Step 5.1 again instead. When `reason` is `host_not_supported` or `catalog_invalid`, resuming cannot help: tell the user to update or reinstall the plugin so both skills come from the same release, and stop. |
| `destination_changed` | A file in `$MIGRATION_DIR` was edited, or left by an earlier run, since the last accept. Ask the user to copy it elsewhere and remove it, then accept again. |
| `accept_regressed` | This handoff already accepted a later phase. Accept that phase or a later one. |
| `unsafe_destination` | A path under `$MIGRATION_DIR`, or the `host-answers.json` in `$BMA_DIR`, is a symbolic link or not a regular file. Ask the user to remove it, then run the command again. |
| `filesystem_error` | A read or write failed. Tell the user the file and the system error from `detail`, and run the same command again once they have fixed it. |
| `ai_only_tampered` | This skill's `scripts/bma_ai_only.py` is missing or fails to load. Ask the user to reinstall agent-advisor, and stop with `phases.migration_plan` `"in_progress"`. |
| `usage` | The command line was malformed. Run the command exactly as this file writes it. |
