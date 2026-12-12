# AI handoff to bedrock-migration-assessment

azure-to-aws does not clarify, design, price, or generate Azure OpenAI, OpenAI, or Anthropic workloads itself. When Discover wrote `ai-workload-profile.json`, the bedrock-migration-assessment skill runs those phases in combined mode, and `bma-handoff.py` checks its run and copies its artifacts into `$MIGRATION_DIR`. Traditional AI services (Azure AI Vision, Document Intelligence, Speech, Language, Translator, Azure Machine Learning) stay on this skill's own rubric, `<AZURE_BASE>/references/design-refs/ai.md`. This file says when each azure-to-aws phase calls the handoff.

## Paths

- `<AZURE_BASE>` is this skill's own directory, the one that holds the azure-to-aws `SKILL.md`.
- `HANDOFF` means `python3 "<AZURE_BASE>/scripts/bma-handoff.py"`.
- `<BMA_BASE>` is the absolute `bma_base` path that `HANDOFF probe` prints. Run the probe once at the start of each phase that uses this file, and use that path, never one you build yourself.
- While you follow a bedrock-migration-assessment file, its `<SKILL_BASE>` is `<BMA_BASE>`, and every relative `references/...` or `scripts/...` path in it resolves under `<BMA_BASE>`, never under `<AZURE_BASE>`.
- `$BMA_DIR` is the assessment's own run directory, `.migration/<assessment_dir>/` beside `$MIGRATION_DIR`, where `assessment_dir` is the value `host-answers` writes into `$MIGRATION_DIR/ai-handoff.json`. `$MIGRATION_DIR` stays this skill's run directory throughout.
- Quote every path argument, as the commands below do: a project directory can contain spaces.

## Step 1: Route

Clarify runs this step once, after its infrastructure questions are written to `preferences.json` (or straight away for an AI-only run); § Runs without a handoff record also runs it. Run `HANDOFF probe`, then `HANDOFF route "$MIGRATION_DIR"`, and follow the row for the printed `route` and `reason` (`—` when there is no `reason`):

| `route`          | `reason`                | What to do |
| ---------------- | ----------------------- | ---------- |
| `no_ai`          | —                       | No AI track in this run. Skip the rest of this file in every phase, except § Generate files from an earlier version. |
| `traditional_ml` | —                       | Show `message`. `summary.ai_source` is `other`, so nothing is handed over and Clarify asks no AI questions. Design and Estimate follow `<AZURE_BASE>/references/design-refs/ai.md` § Write the design and § Write the estimate, and Generate writes no AI migration artifacts. Skip the rest of this file, including § Runs without a handoff record, except § Generate files from an earlier version. |
| `delegate`       | —                       | Go to Step 2. |
| `defer`          | `bma_absent`            | Show `message`. The AI workloads are deferred: Design, Estimate, and Generate skip the AI track, and each phase summary says the AI workloads are deferred and why. |
| `defer`          | `bma_tampered`          | Show `message`. The AI workloads are deferred, as for `bma_absent`. |
| `defer`          | `user_chose_infra_only` | Show `message`. The AI workloads are deferred at the user's request, as for `bma_absent`. |
| `stop`           | `bma_required`          | Show `message` and stop the run; `phases.clarify` stays `"in_progress"`. After the user installs bedrock-migration-assessment, resuming runs this step again. |
| `stop`           | `bma_tampered`          | Show `message`. When infrastructure moves, ask whether to continue with the infrastructure only; on yes run `HANDOFF route "$MIGRATION_DIR" --infra-only` and follow its row. Otherwise stop the run, as for `bma_required`. |

The user can also ask to defer the AI workloads at any point before Step 4 accepts Clarify: run `HANDOFF route "$MIGRATION_DIR" --infra-only` and follow its row. On the `traditional_ml` route the script prints `traditional_ml` again, because nothing is handed over to defer.

## Step 2: Scan and convert

1. Load `<BMA_BASE>/references/phases/discover/discover-app-code.md` and follow it against the same code directory this run's Discover read, under the same secret-file rule. Write the profile it builds to `$MIGRATION_DIR/ai-workload-profile.scan.json`, not to `ai-workload-profile.json`, which stays this skill's own profile. When its detection gate exits without a profile, skip the scan.
2. Run `HANDOFF convert "$MIGRATION_DIR" --scan "$MIGRATION_DIR/ai-workload-profile.scan.json"`, without `--scan` when item 1 wrote nothing. It adds the Azure OpenAI deployments that Terraform, the live `az` capture, or an RDfA report proved, and writes `ai-workload-profile.neutral.json`. Its `not_converted` list names what it left out; entries with reason `traditional_ml` are the traditional AI items Design and Estimate name in their summaries.
3. On `no_ai_sources`, tell the user that nothing the assessment can read proves an AI source, and list `not_converted`. When infrastructure moves, run `HANDOFF route "$MIGRATION_DIR" --infra-only` and follow its row; otherwise stop the run. On any other error, use § Errors.

## Step 3: Start the assessment

Load `<BMA_BASE>/SKILL.md` in combined mode, with the host identifier `AZURE_TO_AWS` and the absolute path of `$MIGRATION_DIR/ai-workload-profile.neutral.json`. It creates `$BMA_DIR`, runs its Discover on that profile (including its usage readers, which ask for their own consent), and returns control here when Discover completes. Do not write into `$BMA_DIR` yourself.

## Step 4: Run one assessment phase

Each azure-to-aws phase names its `<phase>` in § Phase entry points.

1. Run `HANDOFF host-answers "$MIGRATION_DIR" "$BMA_DIR" --stop-after <phase>`. It passes this run's `target_region` and `compliance` answers and opens the handoff.
2. Resume `<BMA_BASE>/SKILL.md` on `$BMA_DIR`. Its Step 0 combined-run rules pick the phase. Relay its questions to the user and its answers back. It stops after `<phase>` and returns control here.
3. Run `HANDOFF accept "$MIGRATION_DIR" "$BMA_DIR" --through <phase>`. It re-checks the run with the assessment's `readiness.py` and copies the artifacts below into `$MIGRATION_DIR`, with each file's SHA-256 in `ai-handoff.json`. It also copies each `*-usage-profile.json` the assessment measured, unless this run's Discover already wrote one with that name.
4. _(PROPOSED, pending sign-off — see the PR.)_ When the assessment's Design or Estimate summary offered the early Bedrock model-access request, record it so the assessment offers it once per run: run `HANDOFF access-offer "$BMA_DIR"`, adding `--started` when the user chose to start the request through `bedrock-model-access-for-startups`. It writes `access_offer` into the `host-answers.json` in `$BMA_DIR`, which the assessment reads on later phases to avoid repeating the offer. `bma-handoff.py` only records the offer; it never requests access itself.

## Phase entry points

| azure-to-aws phase | `<phase>`  | Runs         | `accept` copies into `$MIGRATION_DIR` |
| ------------------ | ---------- | ------------ | ------------------------------------- |
| Clarify            | `clarify`  | Steps 1 to 4 | the AI answers, merged into `preferences.json` (`ai_constraints`, startup answers) |
| Design             | `design`   | Step 4       | `aws-design-ai.json` |
| Estimate           | `estimate` | Step 4       | `estimation-ai.json` |
| Generate           | `generate` | Step 4       | `generation-ai.json` and every `ai-migration/` file it lists |

Design, Estimate, and Generate run Step 4 only when `ai-handoff.json` has a `status` other than `deferred`; with a deferred one, they skip the AI track. When `ai-workload-profile.json` exists, its `summary.ai_source` is not `other`, and `ai-handoff.json` does not exist, they follow § Runs without a handoff record first. Generate also follows § Generate files from an earlier version before its AI track, on every route. Generate is opt-in in this skill (`generate.md` needs `run_mode` `decide_and_execute`), so reaching its Step 4 means the user chose to generate; only then write `stop_after` `generate`, which is what lets the assessment run its own Generate.

## Checks

After Design, the assessment offers four measured checks an agent can run on the user's own AWS account and prompts, each answering one question the design itself cannot: quota, features, latency and quality. They are listed, with the guide for each, in the assessment's own `<BMA_BASE>/SKILL.md` § Checks. Offer them once `accept` has copied `aws-design-ai.json`, run each in the main window as its guide says, and fold a measured result into the phase summary where it bears on a decision. They are optional and run only when the user asks; the features, latency and quality checks call a model and show their cost before any call. A check never changes `.phase-status.json` or `ai-handoff.json`.

## Runs without a handoff record

A run whose `ai-workload-profile.json` has a `summary.ai_source` other than `other` but which has no `ai-handoff.json` was started by an earlier version of this skill, which wrote its own AI files, or its handoff was withdrawn and not opened again. (With `other`, the run is on the `traditional_ml` route, which never writes a handoff record, and this section does not apply.) Before the phase that sent you here goes on:

1. List the AI files this skill wrote that are present: `aws-design-ai.json`, `estimation-ai.json`, `generation-ai.json`, and `ai-migration/`. When there are any, tell the user that the AI workloads now run in bedrock-migration-assessment, that these files are removed so they are not mixed with its results, and that the infrastructure results stay; suggest copying `ai-migration/` first. Ask them to confirm. When they do not, stop the phase and say that it continues once they confirm.
2. Run Step 1. When it stops the run, stop and keep the listed files.
3. Delete the listed files. They are not copies `accept` recorded, so `route` does not remove them.
4. When Step 1 deferred the AI workloads, the phase skips the AI track. Otherwise run Steps 2 to 4 with `<phase>` `clarify`, as Clarify does, then return to the phase that sent you here. Its own Step 4 has the assessment run the earlier phases it still needs, and `accept` copies their files.

## Generate files from an earlier version

A run can hold `generation-ai.json` or `ai-migration/` files that this run's handoff did not copy: an earlier version of this skill's Generate wrote them (it wrote `ai-migration/` first, so an interrupted run can hold only that folder), or someone added them by hand. That Generate also wrote `STARTUP_PROGRAMS.md`, which this skill now writes only when `preferences.json` has a startup-program or AI-spend answer. `accept` records every file it copies in `ai-handoff.json` `artifacts`; a run with no `ai-handoff.json` has no recorded files. Generate runs this section whenever `generation-ai.json`, `ai-migration/`, or `STARTUP_PROGRAMS.md` exists, on every route, including a run with no `ai-workload-profile.json`, `traditional_ml`, and a deferred handoff:

1. List `generation-ai.json` when it exists and `artifacts` does not list it, every file under `ai-migration/` that `artifacts` does not list, and `STARTUP_PROGRAMS.md` when `preferences.json` has neither `startup_constraints.startup_program_status` nor `ai_constraints.ai_monthly_spend` (Generate will not rewrite it). When the list is empty, skip the rest of this section.
2. Tell the user that these files did not come from this run's bedrock-migration-assessment handoff and are removed so they are not mixed with its results; suggest copying `ai-migration/` first. Ask them to confirm. When they do not, stop the phase and say that it continues once they confirm or move every listed file out of `$MIGRATION_DIR` (the root-level `generation-ai.json` and `STARTUP_PROGRAMS.md` as well as the `ai-migration/` files).
3. Delete the listed files, and `ai-migration/` when nothing is left in it.

## Errors

Every command prints `{"ok": false, "error": ..., "detail": ...}` on failure. Quote `detail` and follow the row:

| `error` | What to do |
| ------- | ---------- |
| `bma_absent` | bedrock-migration-assessment was removed after Step 1. Run Step 1 again. |
| `bma_tampered` | The assessment skill or its run failed a check. Say its results cannot be used, and run Step 1 again. |
| `assessment_not_ready` | The assessment run has not finished `<phase>` (see `reason`). Resume it as in Step 4.2, then accept again. When `reason` is `host_answers_invalid`, only this skill can fix it: run Step 4.1 again instead. When `reason` is `host_not_supported` or `catalog_invalid`, resuming cannot help: quote `detail`, tell the user to update or reinstall the plugin so both skills come from the same release, and stop. |
| `assessment_profile_mismatch` | `$BMA_DIR` holds another profile. Run Steps 2 to 4 again with a new assessment run. |
| `profile_changed` | Discover changed `ai-workload-profile.json`. Run Steps 1 to 4 again with a new assessment run. |
| `infrastructure_changed` | Whether infrastructure moves changed since convert. Run Steps 1 to 4 again with a new assessment run. |
| `handoff_not_open` | Convert or host-answers did not run. Go back to Step 2, or to Step 4.1. |
| `handoff_mismatch` | `$BMA_DIR` is not the run this handoff opened, or another skill started it. Use the `assessment_dir` in `ai-handoff.json`, or run Steps 2 to 4 again. |
| `handoff_unreadable` | `ai-handoff.json` is damaged. Run Step 1 again; it withdraws the old handoff. |
| `host_answers_stale` | The region or compliance answer changed after the handoff. Run Step 4 again from 4.1 with `<phase>` `clarify`. |
| `host_answers_unreadable` | The `host-answers.json` in `$BMA_DIR` is damaged. Run Step 4.1 again. |
| `accept_regressed` | This handoff already accepted a later phase. Accept that phase or a later one. |
| `preferences_missing` | An infrastructure run reached the handoff before Clarify wrote `preferences.json`. Finish the infrastructure questions first. |
| `preferences_unreadable` | `preferences.json` has a field of the wrong type. Run Clarify again. |
| `inventory_unreadable` | `azure-resource-inventory.json` cannot be read. Run Discover again. |
| `legacy_unreadable` | `ai-workload-profile.json` cannot be read. Run Discover again. |
| `legacy_invalid` | `ai-workload-profile.json` has no `models[]` array, or its `infrastructure` is not an array. Run Discover again. |
| `scan_unreadable` | The scan file cannot be read. Run Step 2 again. |
| `scan_invalid` | The assessment's validator rejected the scan. Fix the scan from its findings and run Step 2.2 again. |
| `convert_invalid` | The converted profile was rejected. Stop and quote `detail`; this is a defect in the handoff. |
| `convert_conflict` | A gateway in the scan already routes to OpenAI or Azure OpenAI, so the Azure OpenAI deployments that Terraform, live capture, or RDfA proved cannot be added without guessing which upstream serves them. Ask the user which way to go: when infrastructure moves, defer the AI workloads with `HANDOFF route "$MIGRATION_DIR" --infra-only` and continue; or stop this run and use bedrock-migration-assessment on its own for this code, which assesses the gateway from the code alone. |
| `no_ai_sources` | See Step 2.3. |
| `unsafe_destination` | A path under `$MIGRATION_DIR` is a symbolic link or not a regular file. Ask the user to remove it, then run the command again. |
| `destination_changed` | The user edited a copied file since the last accept, and the new one differs. Ask the user to copy the named file elsewhere and remove it, then accept again. |
| `filesystem_error` | A read or write failed (permissions, a full disk, a missing directory). Tell the user the file and the system error from `detail`, and run the same command again once they have fixed it. |
