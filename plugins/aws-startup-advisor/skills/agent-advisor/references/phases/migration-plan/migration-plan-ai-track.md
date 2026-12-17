---
_fragment: migration-plan-ai-track
_of_phase: migration-plan
---

# AI track in bedrock-migration-assessment

Loaded by `migration-plan.md` Step 2.6. The AI part of the plan runs in the sibling bedrock-migration-assessment skill in combined mode, with host identifier `AGENT_ADVISOR`. gcp-to-aws runs only for GCP infrastructure. This phase never loads `$GCP_BASE/references/shared/ai-handoff.md`: gcp-to-aws's own copy of this procedure, which this file replaces.

## Paths

- `HANDOFF` means `python3 "$ADVISOR_BASE/scripts/bma-handoff.py"`. It runs the gcp-to-aws handoff script as host `agent-advisor`, so the commands, checks, and artifacts are the ones gcp-to-aws uses; only the `message` of a route that stops for a missing or failing assessment is the advisor's own. It prints `engine_absent` when gcp-to-aws is not installed, and `engine_tampered` when its script fails to load.
- `<BMA_BASE>` is the absolute `bma_base` path that `HANDOFF probe` prints. Use that path, never one you build yourself.
- While you follow a bedrock-migration-assessment file, its `<SKILL_BASE>` is `<BMA_BASE>`, and every relative `references/...` or `scripts/...` path in it resolves under `<BMA_BASE>`, never under `$GCP_BASE` or `$ADVISOR_BASE`.
- `$BMA_DIR` is the assessment's own run directory beside `$MIGRATION_DIR`: the one Step 3 creates in this session, and after `host-answers` has run, `.migration/<assessment_dir>/`, where `assessment_dir` is the value `host-answers` writes into `$MIGRATION_DIR/ai-handoff.json`. `$MIGRATION_DIR` stays the gcp-to-aws run directory.

## Where each step runs

| Step | Runs | `<phase>` |
| ---- | ---- | --------- |
| § Before each phase | At the start of each of Phases B to E, before its gcp-to-aws phase file | none |
| 1 to 3 | Once, right after Phase A (Discover) reached `HANDOFF_OK`, and again when § Before each phase says so | none |
| 4 | Phase B (Clarify), after its infrastructure questions are written | `clarify` |
| 4 | Phase C (Design), where `design.md` runs its AI route | `design` |
| 4 | Phase D (Estimate), where `estimate.md` runs its AI route | `estimate` |
| 4 | Phase E (Generate), where `generate.md` runs its AI route | `generate` |

Wherever a gcp-to-aws phase file says to load `references/shared/ai-handoff.md`, do not load it: run the step above for that phase instead, and run the rest of the phase file as written.

## Before each phase

Each of Phases B to E starts here, before it reads its gcp-to-aws phase file, because that file skips its AI route when the profile is absent or the handoff is `deferred`. Take the first line that matches:

1. `$MIGRATION_DIR/ai-workload-profile.json` does not exist: run Step 1 again; it prints `no_ai`, whose row stops the phase.
2. `ai-handoff.json` does not exist: follow § Runs without a handoff record.
3. `ai-handoff.json` has `status` `deferred`, or `status` `converted` and this session has no `$BMA_DIR` from Step 3 (the run was resumed): run Steps 1 to 3 again.
4. Otherwise, when this session has no `<BMA_BASE>` (the run was resumed), run `HANDOFF probe`; when its `status` is not `present`, run Step 1 again and follow its row instead.

When no line stopped the phase, run the phase file; it reaches its AI route, where Step 4 runs.

## Step 1: Route

Run `HANDOFF probe`, then `HANDOFF route "$MIGRATION_DIR"`, and follow the row for the printed `route` and `reason` (`—` when there is no `reason`). Never pass `--infra-only`: the advisor's plan is built on the AI design.

| `route`    | `reason`       | What to do |
| ---------- | -------------- | ---------- |
| `no_ai`    | —              | Show `message`. The advisor's plan is built on the AI design, and no AI workload was discovered, so this phase cannot build one: stop, and follow `migration-plan.md` § Failure handling. |
| `delegate` | —              | Go to Step 2. |
| `defer`    | `bma_absent`   | Show `message` and stop; `phases.migration_plan` stays `"in_progress"`. After the user installs bedrock-migration-assessment, re-entering this phase runs Step 1 again. |
| `stop`     | `bma_required` | Show `message` and stop, as for `bma_absent`. |
| `stop`     | `bma_tampered` | Show `message` and stop, as for `bma_absent`. |

## Step 2: Scan and convert

1. Load `<BMA_BASE>/references/phases/discover/discover-app-code.md` and follow it against `$REPO`, under the same secret-file rule. Write the profile it builds to `$MIGRATION_DIR/ai-workload-profile.scan.json`, not to `ai-workload-profile.json`. When its detection gate exits without a profile, skip the scan.
2. Run `HANDOFF convert "$MIGRATION_DIR" --scan "$MIGRATION_DIR/ai-workload-profile.scan.json"`, without `--scan` when step 1 wrote nothing. It writes `ai-workload-profile.neutral.json`.
3. On `no_ai_sources`, tell the user that nothing the assessment can read proves an AI source, list `not_converted`, and stop. On any other error, use § Errors.

## Step 3: Start the assessment

Load `<BMA_BASE>/SKILL.md` in combined mode, with the host identifier `AGENT_ADVISOR` and the absolute path of `$MIGRATION_DIR/ai-workload-profile.neutral.json`. It creates `$BMA_DIR`, runs its Discover on that profile (including its usage readers, which ask for their own consent), and returns control here when Discover completes. Do not write into `$BMA_DIR` yourself.

## Step 4: Run one assessment phase

1. Run `HANDOFF host-answers "$MIGRATION_DIR" "$BMA_DIR" --stop-after <phase>`. It passes this run's `target_region` and `compliance` answers when infrastructure moves, and opens the handoff.
2. Resume `<BMA_BASE>/SKILL.md` on `$BMA_DIR`. Relay its questions to the user and the answers back; present the injected region and any other value from `migration-plan-injection.json` as the pre-selected answer. It stops after `<phase>` and returns control here.
3. Run `HANDOFF accept "$MIGRATION_DIR" "$BMA_DIR" --through <phase>`. It re-checks the run with the assessment's `readiness.py` and copies the artifacts into `$MIGRATION_DIR`, with each file's SHA-256 in `ai-handoff.json`.

`accept` copies, per phase: the AI answers merged into `preferences.json` (`clarify`), `aws-design-ai.json` (`design`), `estimation-ai.json` (`estimate`), and `generation-ai.json` with every `ai-migration/` file it lists (`generate`). Run Step 4 for `generate` only after the user confirmed Gate 1, which reaching this phase means.

## Runs without a handoff record

A run that has `ai-workload-profile.json` but no `ai-handoff.json` was interrupted before Step 2 finished, or was started by an earlier version of gcp-to-aws that wrote its own AI files. Before the phase goes on:

1. List the AI files present in `$MIGRATION_DIR`: `aws-design-ai.json`, `estimation-ai.json`, `generation-ai.json`, and `ai-migration/`. When there are any, tell the user that the AI workloads now run in bedrock-migration-assessment, that these files are removed so they are not mixed with its results, and that the infrastructure results stay; suggest copying `ai-migration/` first. Ask them to confirm; when they do not, stop the phase and keep `phases.migration_plan` `"in_progress"`.
2. Run Step 1 and follow its row, except that on `delegate` you go on with item 3 here instead of Step 2. When it stops, stop and keep the listed files.
3. Delete the listed files. They are not copies `accept` recorded, so no command removes them.
4. Run Steps 2 and 3, then go on with the phase file; Step 4 runs at its AI route. The assessment runs the earlier phases it still needs, and `accept` copies their files.

## Errors

Every command prints `{"ok": false, "error": ..., "detail": ...}` on failure. Quote `detail` and follow the row:

| `error` | What to do |
| ------- | ---------- |
| `engine_absent` | gcp-to-aws is not installed. Migration Plan Step -1 resolves this before any command runs; if it appears later, set `migration_plan_unavailable` as Step -1 does. |
| `engine_tampered` | gcp-to-aws is installed but its `bma-handoff.py` failed to load. Show `detail`, ask the user to reinstall gcp-to-aws from the same plugin as agent-advisor, and stop; `phases.migration_plan` stays `"in_progress"`. |
| `bma_absent` | bedrock-migration-assessment was removed after Step 1. Run Step 1 again. |
| `bma_tampered` | The assessment skill or its run failed a check. Say its results cannot be used, and run Step 1 again. |
| `assessment_not_ready` | The assessment run has not finished `<phase>` (see `reason`). Resume it as in Step 4.2, then accept again. When `reason` is `host_answers_invalid`, run Step 4.1 again instead. When `reason` is `host_not_supported` or `catalog_invalid`, resuming cannot help: quote `detail`, tell the user to update or reinstall the plugin so both skills come from the same release, and stop. |
| `assessment_profile_mismatch` | `$BMA_DIR` holds another profile. Run Steps 2 to 4 again with a new assessment run. |
| `profile_changed` | Discover changed `ai-workload-profile.json`. Run Steps 1 to 4 again with a new assessment run. |
| `infrastructure_changed` | Whether infrastructure moves changed since convert. Run Steps 1 to 4 again with a new assessment run. |
| `handoff_not_open` | Convert or host-answers did not run. Go back to Step 2, or to Step 4.1. |
| `handoff_mismatch` | When `detail` says the run was not started by agent-advisor (for example gcp-to-aws started it before this release), run Steps 2 to 4 again with a new assessment run. Otherwise `$BMA_DIR` is not the run this handoff opened: use the `assessment_dir` in `ai-handoff.json`. |
| `handoff_unreadable` | `ai-handoff.json` is damaged. Run Step 1 again; it withdraws the old handoff. |
| `host_answers_stale` | The region or compliance answer changed after the handoff. Run Step 4 again from 4.1 with `<phase>` `clarify`, then run Step 4 again for the phase that raised the error. |
| `accept_regressed` | This handoff already accepted a later phase. Accept that phase or a later one. |
| `preferences_missing` | The infrastructure questions in Phase B are not written yet. Finish them, then run Step 4.1 again. |
| `preferences_unreadable` | `preferences.json` has a field of the wrong type. Run Phase B again. |
| `inventory_unreadable`, `billing_unreadable`, `legacy_unreadable`, `legacy_invalid` | `gcp-resource-inventory.json`, `billing-profile.json`, or `ai-workload-profile.json` cannot be read or has no `models[]`. Run Phase A again. |
| `scan_unreadable` | The scan file cannot be read. Run Step 2.1 again. |
| `host_answers_unreadable` | The `host-answers.json` in `$BMA_DIR` is damaged. Run Step 4.1 again. |
| `scan_invalid` | The assessment's validator rejected the scan. Fix the scan from its findings and run Step 2.1 again. |
| `convert_invalid` | The converted profile was rejected. Stop and quote `detail`; this is a defect in the handoff. |
| `convert_conflict` | A gateway in the scan already routes to Vertex AI, so the Vertex AI models proved by Terraform or Cloud Monitoring cannot be added safely. Stop and suggest running bedrock-migration-assessment on its own for this code. |
| `no_ai_sources` | See Step 2.3. |
| `unsafe_destination` | A path under `$MIGRATION_DIR`, or the `host-answers.json` in `$BMA_DIR`, is a symbolic link or not a regular file. Ask the user to remove it, then run the command again. |
| `destination_changed` | The user edited an `ai-migration/` file since the last accept. Ask the user to copy the named file elsewhere and remove it, then accept again. |
| `filesystem_error` | A read or write failed (permissions, a full disk, a missing directory). Tell the user the file and the system error from `detail`, and run the same command again once they have fixed it. |
