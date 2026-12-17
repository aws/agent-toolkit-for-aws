# Report: migration-report.html

Writes `$MIGRATION_DIR/migration-report.html`, a single self-contained HTML report for a run this skill started on its own. `scripts/report-ai.py` renders the whole document from the checked artifacts: do not write or edit the HTML yourself, and do not add narrative to it. Costs and the recommendation come from `estimation-ai.json`, the model mapping, workloads and design risks from `aws-design-ai.json`, and the answers from `preferences.json`. When Generate completed, the plan, its key risks and the file list come from `generation-ai.json` and `ai-migration/`. Every string from those files is HTML-escaped.

The report also carries a **Bedrock model access** section (a go-live gate): when the Access check (§ Checks in `SKILL.md`) has been run against this exact design (its `access-readiness.json` carries a `design_sha256` equal to this run's `aws-design-ai.json`), it shows each model's reachability from that file; when it has not, or the result is for an earlier or different design (a design change since the last check, or a `--map` result, which carries no design), the section tells the reader that model access is unconfirmed and must be verified before cutover, and never implies a model is reachable from a result that belongs to an earlier or different design. (Its founder-facing wording is a proposal pending sign-off; the whole report is already a draft for review.) Validate a report rendered here with `scripts/validate-migration-report.py --mode ai_only --profile bedrock`, the profile that requires this section.

The report is not a phase and does not gate anything. If a step below fails, the phase that called it stays `completed`: tell the user the report was not written, quote the `error` and `detail` (from `check`, each `errors[]` entry), and carry on. `readiness.py` never lists the report, so no other skill reads or copies it.

Never in a combined run (`initiated_by` in `.phase-status.json`, or `host-answers.json` in the run directory): there the host skill writes the report. `plan`, `write` and `check` each refuse such a run with `combined_run` and write nothing. `host-section` (below) writes no report of its own: it puts the AI blocks (the appendix tables, the AI migration risks group and the AI glossary terms) into the host's report.

## Step 1: Plan

```bash
python3 <SKILL_BASE>/scripts/report-ai.py plan $MIGRATION_DIR
```

It checks the run through Estimate, and through Generate when `phases.generate` is `completed`, then prints the inputs with their SHA-256, the sections, and the existing report's `state`, `sha256` and `current`:

| `state`     | Meaning                                                              | Step 2                                                                         |
| ----------- | -------------------------------------------------------------------- | ------------------------------------------------------------------------------ |
| `absent`    | No report yet                                                        | `write` with no hash                                                           |
| `unchanged` | This skill wrote the file and nobody changed it since                 | When `current` is true, nothing to do. Otherwise `write --expected-sha256 <sha256>` |
| `edited`    | Someone changed the file after this skill wrote it, or another tool wrote it | Ask: "migration-report.html was changed outside this skill. Replace it with a fresh report?" On yes, `write --expected-sha256 <sha256>`. On no, leave it and say the report was not updated |

## Step 2: Write

```bash
python3 <SKILL_BASE>/scripts/report-ai.py write $MIGRATION_DIR [--expected-sha256 <sha256 from plan>]
```

Pass `--expected-sha256` whenever the file exists, with the exact value `plan` printed. The script renders the document, then replaces the file in one step only when its current bytes still have that hash. Every refusal leaves the run directory unchanged.

## Step 3: Check

```bash
python3 <SKILL_BASE>/scripts/report-ai.py check $MIGRATION_DIR
```

It renders the report again from the current artifacts and compares bytes. `"ok": true` means the file is exactly what this skill would write now. Then tell the user, in one line, where the report is and that it is a draft for review.

## Host reports: the AI blocks

```bash
python3 <SKILL_BASE>/scripts/report-ai.py host-section <the host's $MIGRATION_DIR> [--decision]
```

The host skill's main window runs this after its report worker returns and before its report validators. The script renders the same model mapping, cost and workload tables as the standalone report's `appendix-ai` from the host directory's `aws-design-ai.json` and `estimation-ai.json`, and puts them into the host's `migration-report.html` as one block under the `appendix-ai` heading. It adds the section when the report has none, and a contents link before the `appendix-artifacts` entry when the contents list has none; it skips markup inside HTML comments. `contents_link` in the output is `false` only when the contents list has no `appendix-artifacts` entry to put the link before. Running it again replaces an old block and nothing outside it. The block records its own SHA-256 and that of both files, and the plugin's report validator fails a report whose block is missing, edited or rendered from other files, or whose contents list has an `appendix-artifacts` entry and no link to `appendix-ai`. Never write or edit the block by hand.

The same command writes two more blocks, each as the last thing in a section the host wrote, after the host's own content:

| Block | Section | What it holds | Hashes it records |
| ----- | ------- | ------------- | ----------------- |
| AI migration risks | `exec-risks` | An "AI migration risks" heading, a line saying the risks are unranked, and the same risk list as the standalone report's `exec-risks`, without the capability-catalog gaps. It reads `aws-design-ai.json`, and `generation-ai.json` only when `ai-handoff.json` records it | Its body, `aws-design-ai.json`, and `generation-ai.json` or `none` |
| AI glossary | `appendix-glossary` | An "AI terms used in this report" table with the standalone glossary's definitions, for each term that appears in the report's visible text (the other two blocks included, this block excluded) and that no row of the host's own glossary defines. With no such term the block is empty | Its body, and the rest of the report |

A report without one of these sections gets no block of that kind (`no_section` in the output) and no error. The glossary block records the SHA-256 of the report without that block, so any later change to the report puts it out of date: run the command again after every change, before the validator. The validator fails a block that is missing from a section the report has, repeated, outside or not last in its section, edited, or out of date.
The host's validator also reads the blocks' text with its readability and executive-vocabulary checks. When one of those failure lines is caused by words inside a block, the words come from `aws-design-ai.json` or `generation-ai.json`. Do not edit the block: the next run puts the words back. Reword the sentence in the assessment run (redo the phase that wrote that file), run the host's handoff accept step again, then run this command again.

With `--decision` the command writes only the AI migration risks block, into `decision-report.html`. The host's main window runs it at its Decision gate, after it writes that report and before it validates it. Generate has not run then, so the list holds the design's risks.

The output adds `blocks`: for `risks` and `glossary`, a `state` of `written` or `no_section`, the `block_sha256`, and for `glossary` the `terms` it defined. With `--decision` the output has no `block_sha256` and no `contents_link` of its own.

| `state`       | Meaning                                                                                              |
| ------------- | ---------------------------------------------------------------------------------------------------- |
| `inserted`    | The report had no block of any kind; it has them now                                                 |
| `replaced`    | The report had at least one block and differs from what the files give now; the blocks were replaced |
| `unchanged`   | The report already holds exactly these blocks; nothing was written                                   |
| `no_ai_track` | No `ai-handoff.json`, a `deferred` one, or neither AI file: there is no block to write, nothing was written |

## Errors

| Code                                                    | Where             | What to do                                                                 |
| ------------------------------------------------------- | ----------------- | -------------------------------------------------------------------------- |
| `combined_run`                                          | all               | Nothing: the host skill writes the report for a combined run                |
| `phase_incomplete`, `estimate_invalid`, `generate_invalid`, `design_invalid`, `preferences_invalid`, `profile_invalid`, `artifact_missing`, `artifact_unreadable`, and the other `readiness.py` reasons | all | The run is not complete or an artifact fails its check. Resume the run at the phase Step 0 picks; the report is written when that phase completes |
| `catalog_invalid`, `host_not_supported`                 | all               | Resuming cannot help: this skill's capability catalog is damaged, or the run was started by a host skill this release does not support. Quote `detail` and tell the user to update or reinstall the plugin |
| `artifact_changed`                                      | all               | An artifact changed while the report was rendered. Run the command again   |
| `report_render_failed`                                  | all               | An artifact passed its phase check but has a shape the report cannot read; nothing was written. Quote `detail`, which names the section and the files it reads, and redo the phase that wrote that file (Clarify for `preferences.json`, Design, Estimate or Generate for their own file), then run Step 1 again |
| `report_target_invalid`                                 | all               | `migration-report.html` is a symlink, a directory or another non-regular file. Ask the user to move it away, then run Step 1 again |
| `report_unreadable`                                     | plan, write, check | The file exists but cannot be read (for example its permissions). Ask the user to fix its permissions or move it away, then run Step 1 again |
| `report_exists`                                         | write             | The file exists and no hash was passed. Run Step 1 and follow its row      |
| `report_hash_mismatch`                                  | write             | The file changed since `plan` read it. Run Step 1 again                    |
| `report_hash_unexpected`                                | write             | A hash was passed but there is no file. Run Step 1 again                   |
| `report_write_failed`                                   | write             | The file could not be written (disk full, permissions). Quote `detail`; the old report, if any, is unchanged |
| `report_not_found`                                      | check             | Run Step 2                                                                 |
| `report_section_missing`, `report_section_duplicate`, `report_toc_broken`, `report_edited` | check | The file was changed after it was written. Run Step 1; it reports `edited` |
| `report_stale`                                          | check             | An input changed after the report was written. Run Steps 1 and 2 again     |
| `handoff_unreadable`                                    | host-section      | `ai-handoff.json` cannot be read or is not a JSON object. Run the host's handoff step again, then the command again |
| `artifact_missing`, `artifact_unreadable`, `artifact_changed` | host-section | `aws-design-ai.json`, `estimation-ai.json`, or a `generation-ai.json` that `ai-handoff.json` records is absent, unreadable, or not the copy `ai-handoff.json` recorded. Run the host's handoff accept step again, then the command again |
| `report_not_found`, `report_target_invalid`, `report_unreadable` | host-section | The host's report is absent or cannot be read as a regular UTF-8 file. The host writes its report first; then run the command again |
| `report_section_duplicate`, `report_block_malformed`     | host-section      | The host's report has more than one `appendix-ai`, `exec-risks` or `appendix-glossary` section, or holds a block of one kind with no closing tag inside its section (`detail` names the kind); nothing was written. The host rewrites its report with one section, or the block's remains are removed by hand, then run the command again |
| `report_render_failed`                                  | host-section      | An AI file has a shape the tables or the risk list cannot read; nothing was written. Quote `detail` and redo the assessment phase that wrote that file |
| `report_hash_mismatch`, `report_write_failed`           | host-section      | The report changed while the block was being written, or could not be written. The report is unchanged; run the command again |
