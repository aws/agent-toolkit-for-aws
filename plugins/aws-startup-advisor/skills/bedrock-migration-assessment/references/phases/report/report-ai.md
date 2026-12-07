# Report: migration-report.html

Writes `$MIGRATION_DIR/migration-report.html`, a single self-contained HTML report for a run this skill started on its own. `scripts/report-ai.py` renders the whole document from the checked artifacts: do not write or edit the HTML yourself, and do not add narrative to it. Costs and the recommendation come from `estimation-ai.json`, the model mapping, workloads and design risks from `aws-design-ai.json`, and the answers from `preferences.json`. When Generate completed, the plan, its key risks and the file list come from `generation-ai.json` and `ai-migration/`. Every string from those files is HTML-escaped.

The report is not a phase and does not gate anything. If a step below fails, the phase that called it stays `completed`: tell the user the report was not written, quote the `error` and `detail` (from `check`, each `errors[]` entry), and carry on. `readiness.py` never lists the report, so no other skill reads or copies it.

Never in a combined run (`initiated_by` in `.phase-status.json`, or `host-answers.json` in the run directory): there the host skill writes the report. `plan`, `write` and `check` each refuse such a run with `combined_run` and write nothing. `host-section` (below) writes only the AI appendix block, into the host's report.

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

## Host reports: the AI appendix block

```bash
python3 <SKILL_BASE>/scripts/report-ai.py host-section <the host's $MIGRATION_DIR>
```

The host skill's main window runs this after its report worker returns and before its report validators. The script renders the same model mapping, cost and workload tables as the standalone report's `appendix-ai` from the host directory's `aws-design-ai.json` and `estimation-ai.json`, and puts them into the host's `migration-report.html` as one block under the `appendix-ai` heading. It adds the section when the report has none, and a contents link before the `appendix-artifacts` entry when the contents list has none; it skips markup inside HTML comments. `contents_link` in the output is `false` only when the contents list has no `appendix-artifacts` entry to put the link before. Running it again replaces an old block and nothing outside it. The block records its own SHA-256 and that of both files, and the plugin's report validator fails a report whose block is missing, edited or rendered from other files, or whose contents list has an `appendix-artifacts` entry and no link to `appendix-ai`. Never write or edit the block by hand.

| `state`       | Meaning                                                                                              |
| ------------- | ---------------------------------------------------------------------------------------------------- |
| `inserted`    | The report had no block; it has one now                                                              |
| `replaced`    | The report had a block that differs from what the files give now; it was replaced                    |
| `unchanged`   | The report already holds exactly this block; nothing was written                                     |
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
| `artifact_missing`, `artifact_unreadable`, `artifact_changed` | host-section | One of the two AI files is absent, unreadable, or not the copy `ai-handoff.json` recorded. Run the host's handoff accept step again, then the command again |
| `report_not_found`, `report_target_invalid`, `report_unreadable` | host-section | The host's report is absent or cannot be read as a regular UTF-8 file. The host writes its report first; then run the command again |
| `report_section_duplicate`, `report_block_malformed`     | host-section      | The host's report has more than one `appendix-ai` section, or holds a block with no closing tag inside its section; nothing was written. The host rewrites its report with one section, or the block's remains are removed by hand, then run the command again |
| `report_render_failed`                                  | host-section      | An AI file has a shape the tables cannot read; nothing was written. Quote `detail` and redo the assessment phase that wrote that file |
| `report_hash_mismatch`, `report_write_failed`           | host-section      | The report changed while the block was being written, or could not be written. The report is unchanged; run the command again |
