# AI handoff to bedrock-migration-assessment

heroku-to-aws does not clarify, design, price, or generate AI workloads itself. When Discover wrote `ai-workload-profile.json`, the bedrock-migration-assessment skill runs those phases in combined mode for every provider the profile names (OpenAI, Anthropic, Google Gemini or Vertex AI, and OpenRouter or another gateway), and `bma-handoff.py` checks its run and copies its artifacts into `$MIGRATION_DIR`. This file says when each heroku-to-aws phase calls the handoff. Run every step in the main window: it runs scripts and relays the assessment's questions.

The **Bedrock security posture** (Guardrails, model-invocation logging + KMS, `bedrock-runtime` VPC endpoints, least-privilege IAM with the `bedrock:GuardrailIdentifier` pin, data-retention/ZDR, and the EU-AI-Act / NIST-ISO crosswalk) is owned and emitted by bedrock-migration-assessment's Design and Generate from the canonical `ai/ai-security-core.md` it vendors; heroku-to-aws applies none of it on its own path and vendors no copy. The guardrail rows and the `ai-migration/` setup steps in this skill's report are the artifacts that handoff copies from the assessment, not posture this skill designs.

## Paths

- `<HEROKU_BASE>` is this skill's own directory, the one that holds the heroku-to-aws `SKILL.md`.
- `HANDOFF` means `python3 "<HEROKU_BASE>/scripts/bma-handoff.py"`.
- `<BMA_BASE>` is the absolute `bma_base` path that `HANDOFF probe` prints. Run the probe once at the start of each phase that uses this file, and use that path, never one you build yourself.
- While you follow a bedrock-migration-assessment file, its `<SKILL_BASE>` is `<BMA_BASE>`, and every relative `references/...` or `scripts/...` path in it resolves under `<BMA_BASE>`, never under `<HEROKU_BASE>`.
- `$BMA_DIR` is the assessment's own run directory, `.migration/<assessment_dir>/` beside `$MIGRATION_DIR`, where `assessment_dir` is the value `host-answers` writes into `$MIGRATION_DIR/ai-handoff.json`. `$MIGRATION_DIR` stays this skill's run directory throughout. A `bma-` directory is not a heroku-to-aws run: the single-run check does not count it and Resume latest never selects it (`INTERPRETER.md` § State discipline).
- Quote every path argument, as the commands below do: a project directory can contain spaces.

## Step 1: Route

Clarify runs this step once, after its infrastructure answers are in `preferences.json`; § Runs without a handoff record and § Records from an earlier version also run it. Run `HANDOFF probe`, then `HANDOFF route "$MIGRATION_DIR"`, and follow the row for the printed `route` and `reason` (`—` when there is no `reason`). Heroku Discover always finds at least one resource, so the infrastructure always moves and no route stops the run for lack of the assessment.

| `route`    | `reason`                | What to do |
| ---------- | ----------------------- | ---------- |
| `no_ai`    | —                       | No AI track in this run. `route` has already removed every copy an earlier handoff made. Skip the rest of this file in every phase. |
| `delegate` | —                       | When the output has `resume`, this profile's handoff is already open: `$BMA_DIR` is `.migration/<resume>/`, so skip Steps 2 and 3 and go to Step 4. Otherwise go to Step 2. |
| `defer`    | `bma_absent`            | Show `message`. The AI workloads are deferred: Design, Estimate, and Generate skip the AI track, and each phase summary says the AI workloads are deferred and why. |
| `defer`    | `user_chose_infra_only` | Show `message`. The AI workloads are deferred at the user's request (`--infra-only`, whatever state the assessment is in, or a skip an earlier version recorded), as for `bma_absent`. |
| `stop`     | `bma_tampered`          | Show `message` and ask whether to continue with the infrastructure only. On yes run `HANDOFF route "$MIGRATION_DIR" --infra-only` and follow its row. Otherwise stop the run; `phases.clarify` stays `"in_progress"`, and resuming after the user reinstalls bedrock-migration-assessment runs this step again. |

The user can also ask to defer the AI workloads at any point before Step 4 accepts Clarify: run `HANDOFF route "$MIGRATION_DIR" --infra-only` and follow its row. A later `route` keeps that deferral while the profile is unchanged, so a resumed or repeated Clarify does not start the assessment again. When the user asks to bring the AI workloads back, run `HANDOFF route "$MIGRATION_DIR" --resume-ai` and follow its row. A deferral because the assessment was missing or failed its checks clears by itself once `route` finds it present.

## Step 2: Convert

Run `HANDOFF convert "$MIGRATION_DIR"`. Discover already wrote a provider-neutral profile, so there is nothing to translate and no second code scan: `convert` checks the profile with the assessment's validator and copies it byte for byte to `ai-workload-profile.neutral.json`, the file the assessment reads. It prints the AI sources (`sources`) and gateways (`gateways`) it handed over. It first withdraws the earlier handoff; when AI files that no handoff recorded are still on disk (a damaged record, or files the user edited or added), it stops with `ai_files_unrecorded`, so new results are never mixed with old ones. On an error, use § Errors.

## Step 3: Start the assessment

Load `<BMA_BASE>/SKILL.md` in combined mode, with the host identifier `HEROKU_TO_AWS` and the absolute path of `$MIGRATION_DIR/ai-workload-profile.neutral.json`. It creates `$BMA_DIR`, runs its Discover on that profile (including its usage readers, which ask for their own consent), and returns control here when Discover completes. Do not write into `$BMA_DIR` yourself.

## Step 4: Run one assessment phase

Each heroku-to-aws phase names its `<phase>` in § Phase entry points.

1. Run `HANDOFF host-answers "$MIGRATION_DIR" "$BMA_DIR" --stop-after <phase>`. It passes this run's `global.target_region`, `global.compliance`, and `global.startup_program_status` (Q1, Q2, and Q17, each with how it was answered in `sources`), so the assessment does not ask about region, compliance, or credits again, and it opens the handoff. When this handoff already accepted a later phase and the answers are unchanged, it writes that later phase as `stop_after` and prints it, so the assessment and `accept` re-check the later phase instead of moving back.
2. Resume `<BMA_BASE>/SKILL.md` on `$BMA_DIR`. Its Step 0 combined-run rules pick the phase. Relay its questions to the user and its answers back. It stops after `<phase>` and returns control here.
3. Run `HANDOFF accept "$MIGRATION_DIR" "$BMA_DIR" --through <phase>`. It re-checks the run with the assessment's `readiness.py` and copies the artifacts below into `$MIGRATION_DIR`, with each file's SHA-256 in `ai-handoff.json`. When this handoff already accepted a later phase (a rerun of an earlier heroku-to-aws phase), it re-checks and keeps that later phase's files instead of moving back, and prints the phase it checked as `through`. It also copies each `*-usage-profile.json` the assessment measured; heroku-to-aws Discover writes none, so a same-named file no accept recorded stops it with `destination_changed`.
4. _(PROPOSED, pending sign-off — see the PR.)_ When the assessment's Design or Estimate summary offered the early Bedrock model-access request, record it so the assessment offers it once per run: run `HANDOFF access-offer "$BMA_DIR"`, adding `--started` when the user chose to start the request through `bedrock-model-access-for-startups`. It writes `access_offer` into the `host-answers.json` in `$BMA_DIR`, which the assessment reads on later phases to avoid repeating the offer. `bma-handoff.py` only records the offer; it never requests access itself.

## Phase entry points

| heroku-to-aws phase | `<phase>`  | Runs         | `accept` copies into `$MIGRATION_DIR` |
| ------------------- | ---------- | ------------ | ------------------------------------- |
| Clarify             | `clarify`  | Steps 1 to 4 | the AI answers, merged into `preferences.json` (§ preferences.json after accept) |
| Design              | `design`   | Step 4       | `aws-design-ai.json` |
| Estimate            | `estimate` | Step 4       | `estimation-ai.json` |
| Generate            | `generate` | Step 4       | `generation-ai.json` and every `ai-migration/` file it lists |

Design, Estimate, and Generate run Step 4 only when `ai-handoff.json` has a `status` other than `deferred`; with a deferred one, they skip the AI track. When `ai-workload-profile.json` exists and `ai-handoff.json` does not, they follow § Runs without a handoff record first; when `ai-handoff.json` has no `infrastructure_moves` field, they follow § Records from an earlier version first. With no AI track or a deferred one, they follow § AI files no handoff recorded when AI files are still on disk. Generate is opt-in in this skill (`generate.md` needs `run_mode` `decide_and_execute`), so reaching its Step 4 means the user chose to generate; only then write `stop_after` `generate`, which is what lets the assessment run its own Generate.

## Checks

After Design, the assessment offers four measured checks an agent can run on the user's own AWS account and prompts, each answering one question the design itself cannot: quota, features, latency and quality. They are listed, with the guide for each, in the assessment's own `<BMA_BASE>/SKILL.md` § Checks. Offer them once `accept` has copied `aws-design-ai.json`, run each in the main window as its guide says, and fold a measured result into the phase summary where it bears on a decision. They are optional and run only when the user asks; the features, latency and quality checks call a model and show their cost before any call. A check never changes `.phase-status.json` or `ai-handoff.json`.

## Runs without a handoff record

A run whose `ai-workload-profile.json` exists but which has no `ai-handoff.json` either reached Clarify before this handoff existed and the user never started the assessment, or its handoff was withdrawn and not opened again. heroku-to-aws never wrote AI design, estimate, or generate files of its own, so there is nothing to remove. Before the phase that sent you here goes on, run Step 1. When it deferred the AI workloads, the phase skips the AI track. Otherwise run Steps 2 to 4 with `<phase>` `clarify`, as Clarify does, then return to the phase that sent you here. Its own Step 4 has the assessment run the earlier phases it still needs, and `accept` copies their files.

## Records from an earlier version

An earlier version of this skill wrote `ai-handoff.json` with `profile_digest`, `assessment_dir`, and a `status` of `in_progress`, `assessment_completed`, or `skipped`, and no `infrastructure_moves` field. It ran the assessment on its own, outside combined mode, and wrote `ai-track.json` beside the profile. When a phase finds such a record, run Step 1 before it goes on. `route` deletes `ai-track.json` and retires the record:

- A `skipped` record for the same profile becomes a deferral with reason `user_chose_infra_only`, because the user already chose to continue without the AI track. The phase skips the AI track.
- Any other record is withdrawn, and `route` prints `delegate`. Run Steps 2 to 4 with `<phase>` `clarify`, as in § Runs without a handoff record. Tell the user that the AI workloads now run inside this migration, so their answers and results are part of this report.

The earlier standalone `bma-` run directory and its own report are left as it is; nothing here reads or deletes them.

## AI files no handoff recorded

Design, Estimate, and Generate come here when the run has no AI track or a deferred one but AI files are still in `$MIGRATION_DIR`, and Step 2 comes here on `ai_files_unrecorded`. `route` removes only the copies `ai-handoff.json` recorded and that still match their SHA-256, so what is left was edited by the user, added by hand, or copied by a handoff whose record was damaged. The report treats these files as an AI track (`appendix-ai`, `exec-tco`, and the Bedrock guardrail rows), so they cannot stay.

1. List each of these that exists: `aws-design-ai.json`, `estimation-ai.json`, `generation-ai.json`, every file under `ai-migration/`, and every `*-usage-profile.json` (heroku-to-aws Discover writes none, so each came from a handoff).
2. Tell the user that these files are not part of this run's AI results and are removed so the report does not mix them in; suggest copying `ai-migration/` and any file they edited first. Ask them to confirm. When they do not, stop the phase and say that it continues once they confirm or move every listed file out of `$MIGRATION_DIR`.
3. Delete the listed files, and `ai-migration/` when nothing is left in it.

## preferences.json after accept

`accept --through clarify` merges the assessment's answers into this skill's `preferences.json` and keeps every heroku-to-aws field as it was. The wrappers have the shape of the assessment's preferences schema (its `references/shared/schema-preferences.md`); `metadata.ai_preferences_source` records what the merge replaced, so withdrawing the handoff restores it. Heroku's own `global.startup_program_status` stays the field this skill's report reads.

```json
{
  "metadata": {
    "ai_preferences_source": {
      "assessment_dir": "<bma-MMDD-HHMM>",
      "sha256": "<hex digest of the assessment's preferences.json>",
      "startup_keys": ["<startup_constraints keys the merge wrote>"],
      "startup_before": {"<key>": "<the value each of those keys had before the merge>"},
      "startup_absent": true,
      "ai_constraints_before": {"<key>": "<ai_constraints as it was before the first merge>"}
    }
  },
  "ai_constraints": {
    "<key>": {"value": "<answer or default>", "chosen_by": "user|default|extracted|derived", "prompt": "<question text>", "design_consequence": "<one line>", "question_id": "<Qn>", "source": "<provenance>"}
  },
  "startup_constraints": {
    "<key>": {"value": "<answer or default>", "chosen_by": "user|default|extracted|derived", "prompt": "<question text>", "design_consequence": "<one line>", "question_id": "<Qn>", "source": "<provenance>"}
  }
}
```

`startup_absent` is present only when `preferences.json` had no `startup_constraints` before the first merge, and `ai_constraints_before` only when it had `ai_constraints`.

## Errors

Every command prints `{"ok": false, "error": ..., "detail": ...}` on failure. Quote `detail` and follow the row:

| `error` | What to do |
| ------- | ---------- |
| `bma_absent` | bedrock-migration-assessment was removed after Step 1. Run Step 1 again. |
| `bma_tampered` | The assessment skill or its run failed a check. Say its results cannot be used, and run Step 1 again. |
| `assessment_not_ready` | The assessment run has not finished `<phase>` (see `reason`). Resume it as in Step 4.2, then accept again. When `reason` is `host_answers_invalid`, only this skill can fix it: run Step 4.1 again instead. When `reason` is `host_not_supported` or `catalog_invalid`, resuming cannot help: quote `detail`, tell the user to update or reinstall the plugin so both skills come from the same release, and stop. |
| `assessment_profile_mismatch` | `$BMA_DIR` holds another profile. Run Steps 2 to 4 again with a new assessment run. |
| `profile_changed` | Discover changed `ai-workload-profile.json`. Run Steps 1 to 4 again with a new assessment run. |
| `profile_unreadable` | `ai-workload-profile.json` cannot be read. Run Discover again. |
| `profile_invalid` | The assessment's validator rejected `ai-workload-profile.json`. Run Discover again; its AI profile step validates the file before writing it. |
| `handoff_not_open` | Convert or host-answers did not run, or `ai-handoff.json` came from an earlier version. Go back to Step 1 (§ Records from an earlier version), Step 2, or Step 4.1, as `detail` says. |
| `handoff_mismatch` | `$BMA_DIR` is not the run this handoff opened, or another skill started it. Use the `assessment_dir` in `ai-handoff.json`, or run Steps 2 to 4 again. |
| `handoff_unreadable` | `ai-handoff.json` is damaged. Run Step 1 again; it withdraws the old handoff. |
| `host_answers_stale` | The region, compliance, or credits answer changed after the handoff, for example after a workshop scenario changed the region. Run Step 4 again from Step 4.1 with `<phase>` `clarify`, then the current phase's Step 4. |
| `host_answers_unreadable` | The `host-answers.json` in `$BMA_DIR` is damaged. Run Step 4.1 again. |
| `preferences_missing` | The handoff ran before Clarify wrote `preferences.json`. Finish the infrastructure questions first. |
| `preferences_unreadable` | `preferences.json` has a field of the wrong type, or a region, compliance, or credits answer without its `sources` entry. Run Clarify again. |
| `unsafe_destination` | A path under `$MIGRATION_DIR` or `$BMA_DIR` is a symbolic link or not a regular file. Ask the user to remove it, then run the command again. |
| `destination_changed` | The user edited a copied file since the last accept (or a file with that name is in `$MIGRATION_DIR` that no accept recorded), and the new one differs. Ask the user to copy the named file elsewhere and remove it, then accept again. |
| `ai_files_unrecorded` | AI files from an earlier or damaged handoff are still in `$MIGRATION_DIR` (`files`). Follow § AI files no handoff recorded, then run Step 2 again. |
| `filesystem_error` | A read or write failed (permissions, a full disk, a missing directory). Tell the user the file and the system error from `detail`, and run the same command again once they have fixed it. |
