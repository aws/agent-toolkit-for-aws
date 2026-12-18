# Stage reports (Mobilize, Migrate, Modernize)

Assess writes a plan report before anything is created. The three execution phases write a report each, from evidence recorded while the phase runs. This file is the procedure: load it at the start of Mobilize, Migrate and Modernize, and again at each phase's final step. The shape of each results file is in `schema-mobilize-results.md`, `schema-migrate-results.md` and `schema-modernize-results.md`. Load a schema doc only when writing that results file.

Each report is a pair, rendered from the results JSON by a helper, never written by hand:

| Stage | Results file | Report pair |
| ----- | ------------ | ----------- |
| mobilize | `mobilize-results.json` | `mobilize-report.html` and `mobilize-report.md` |
| migrate | `migrate-results.json` | `migrate-report.html` and `migrate-report.md` |
| modernize | `modernize-results.json` | `modernize-report.html` and `modernize-report.md` |

All files live in `$MIGRATION_DIR`. The HTML is the shareable report. The Markdown twin has the same headings, tables and figures for pasting into chat, issues or docs.

## Status words

Every evidence row carries exactly one of four status words. No other word is accepted.

| Status | Meaning | Required fields |
| ------ | ------- | --------------- |
| `verified` | A result was recorded for this step | `source` (the command or API call that produced it), `recorded_at` (ISO 8601 UTC) |
| `failed` | The step ran and the result was bad | `source`, `recorded_at` |
| `not checked` | The step was skipped or does not apply | `reason` |
| `not verified live` | The step is documented but was not run in this session | `reason` |

A row that was skipped is never left empty: the report shows the `not checked` badge and the reason. Never mark a step `verified` without a recorded result.

## Evidence rule

Record at the moment of each step, never reconstruct at the end. A crash, a context reset or a new chat must not lose evidence. After a step that produces evidence (a resource created, a check run, a table compared, a task state read, a cutover step done), run the record helper once, then continue.

The helper writes the results file atomically, creates it from a skeleton when it is missing, refreshes `generated_at`, and stamps `recorded_at` on `verified` and `failed` rows (not on `not checked` or `not verified live` rows, which carry a `reason`, and not on incident rows, which carry `at`). It rejects secret-like keys and values with exit 2 and writes nothing.

```bash
python3 "<SKILL_BASE>/scripts/record-stage-result.py" --migration-dir "$MIGRATION_DIR" --stage mobilize --append resources '{"type":"aurora-cluster","name":"example-cluster","purpose":"Migration target","state":"created","status":"verified","source":"aws rds describe-db-clusters"}'
python3 "<SKILL_BASE>/scripts/record-stage-result.py" --migration-dir "$MIGRATION_DIR" --stage migrate --upsert tables name '{"name":"app_table_1","source_count":3,"target_count":3,"status":"verified","source":"count and md5 query on both sides"}'
```

A lock file `.<stage>-results.json.lock` is held for the few milliseconds of a write. The helper takes over a lock older than 30 seconds, left by a killed process. If a call is still rejected with "held by another writer" and no other run is recording, delete the named lock file and call again.

Operations: `--set PATH JSON` replaces a value, `--append PATH JSON` adds an array row, `--upsert PATH FIELD JSON` replaces the array row whose FIELD matches or appends. The `-file` variants (`--set-file`, `--append-file`, `--upsert-file`) read the value from a JSON file for large rows. PATH uses dotted keys and array indexes, for example `resources[0].state`.

## Record points

Run the helper right after each of these steps. The key is the path in the results file.

| Stage | Step | Key |
| ----- | ---- | --- |
| mobilize | Decision 0 consent and network facts | `decisions.network_consent`, `connectivity_checks` |
| mobilize | Cluster, subnets, security group created | `resources`, `decisions.target` |
| mobilize | Extension check | `decisions.extensions`, `decisions.extension_check` |
| mobilize | Record the DMS decisions, or the replication method | `decisions.replication` |
| mobilize | Schema applied and verified | `schema.applied`, `schema.parity`, `schema.skipped` |
| mobilize | DMS resources and connection tests | `resources`, `connectivity_checks` |
| mobilize | Application database role, its secret and its checks | `resources`, `connectivity_checks` (and `decisions.app_role` in `preferences.json`) |
| mobilize | Pilot | `pilot` |
| migrate | Path chosen | `path` |
| migrate | Load, CDC catch-up and counts | `tables`, `timeline`, `counts_method` |
| migrate | DMS validation state and decoded failures | `tables[].dms_validation`, `tables[].decoded` |
| migrate | CDC test (insert, update, delete) | `cdc_test` |
| migrate | Refactor and preview test | `application` |
| migrate | Each cutover step | `cutover.steps` |
| migrate | Rollback plan and rehearsal | `rollback` |
| migrate | Stabilization window | `stabilization` |
| migrate | Source cleanup items | `source_cleanup` |
| modernize | Each optimization that changes something | `checklist` |
| modernize | Cost re-evaluation | `cost` |
| modernize | Each decommission step | `decommission` |
| any | Anything that went wrong and how it was recovered | `incidents` |
| any | Anything left for later | `open_items` |

Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

## Recording times

The helper has no timer. Read the clock yourself, before the long step and again when it ends, and write the values as explicit fields:

```bash
date -u +%Y-%m-%dT%H:%M:%SZ
python3 "<SKILL_BASE>/scripts/record-stage-result.py" --migration-dir "$MIGRATION_DIR" --stage migrate --append timeline.events '{"label":"Full load","at":"2026-05-12T12:20:00Z","seconds":1200,"note":"Started 2026-05-12T12:00:00Z"}'
```

- Migrate: `timeline.started_at`, `timeline.load_finished_at` and `timeline.cutover_at` hold the load and cutover times (ISO 8601 UTC). Every other timed step is a `timeline.events` row: `at` is the finish, `seconds` the whole-second duration, and `note` carries the start.
- Mobilize: `pilot.duration_seconds` holds the pilot duration. For a resource that took long to create, put the start, finish and duration in its `detail`.
- Label a time that comes from logs after the fact as observed. Never estimate: when no clock reading exists, leave the key out and the report shows Not recorded.

## Recording conventions

- A resource that existed before the run and is only referred to gets `state` `reused`; one that stays on purpose gets `kept`. Neither is shown as created.
- A route that was tried and is not used (a native replication test next to a DMS or offline path) is a connectivity check with `required: false`. It keeps the status it earned, so a failed test stays `failed` and does not block `ready_for_migrate`.
- A rehearsal that ran next to the chosen path (for example a DMS task on a test database while the data moved another way) is named in `path.target_database` and `path.rehearsal`. Its cutover steps carry `scope` `rehearsal` and are counted apart from the production steps.
- A hash is recorded as captured. A prefix of 8 to 32 hexadecimal characters is allowed and the report says so. Never pad it. Leave both hash keys out when none was taken.
- A DMS validation state that was not read is `not recorded`, never `Validated`.
- A time that is not known is left out or `null`. Never write a time you did not observe.
- A Modernize run that has not finished, with nothing failed, is `not_complete`. Use `blocked` only when a required item failed.
- The optional cluster settings under `decisions.target` and the extension count under `decisions.extension_check` are recorded when they were read, and left out otherwise.

## Final step: render, validate, show

1. Check that the verdict in the results file matches what happened (`verdict.outcome` and `verdict.reason`).
2. Render the pair:

   ```bash
   python3 "<SKILL_BASE>/scripts/render-stage-report.py" --stage <stage> --migration-dir "$MIGRATION_DIR"
   ```

3. Validate it. Add `--results-only` to check the results file before the pair exists:

   ```bash
   python3 "<SKILL_BASE>/scripts/validate-stage-report.py" --stage <stage> --migration-dir "$MIGRATION_DIR"
   ```

4. Also run the plugin validator, after you check that `<SKILL_BASE>/../../scripts/validate-artifacts.py` exists:

   ```bash
   python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir "$MIGRATION_DIR" --skill supabase-to-aws
   ```

   When that file does not exist (a standalone `npx skills add` install carries only the skill directory), say so in the stage report and read the four DMS rules by hand (`references/phases/mobilize/mobilize.md` § Record the DMS decisions).

5. Show the user the printed SUMMARY (verdict, counts by status, open items, file paths). Fix every validator error first: edit the results through the helper and render again, never edit a report file.

Exit gate: Set `phases.<stage>` to `completed` only after `<stage>-results.json` is written, `<stage>-report.html` and `<stage>-report.md` are rendered and validated, and the user has seen the report summary.

Resume rule: if `<stage>-report.html` exists while `phases.<stage>` is `in_progress`, run the validator again and show the gate again.

A stage report with a verdict of `blocked`, `not_complete` or `rolled_back` does not allow `completed`. Fix the cause or tell the user what is open.

## Sections per stage

Section ids are the anchors of the contents list. Titles are fixed.

mobilize:

| Id | Title |
| -- | ----- |
| `summary` | Summary |
| `decisions` | Decisions |
| `resources` | Resources created |
| `connectivity` | Connectivity checks |
| `schema` | Schema migration |
| `pilot` | Pilot |
| `incidents` | Incidents and recovery |
| `open-items` | Open items |

migrate:

| Id | Title |
| -- | ----- |
| `summary` | Summary |
| `path-timeline` | Path and timeline |
| `data-validation` | Data validation |
| `dms-validation` | DMS validation |
| `cdc-test` | Change data capture test |
| `application` | Application switch |
| `cutover` | Cutover |
| `rollback` | Rollback |
| `source-cleanup` | Source cleanup |
| `incidents` | Incidents and recovery |
| `open-items` | Open items |

modernize:

| Id | Title |
| -- | ----- |
| `summary` | Summary |
| `checklist` | Optimization checklist |
| `cost` | Cost review |
| `decommission` | Decommission |
| `incidents` | Incidents and recovery |
| `open-items` | Open items |

The Match column of the Migrate data table is computed from the recorded counts and checksums, never stored. Dollar figures appear only under the header "Estimated monthly cost (USD)".

## Fast Path and offline runs

A Fast Path or offline run still writes the Mobilize and Migrate reports. The DMS settings and DMS validation sections that do not apply render one row, "Not applicable: the migration path is `<path>`", driven by `decisions.replication.method` and `path.used`. Record the method even when no replication is set up. The CDC test section does not render that row, and `validate-stage-report.py` rejects a missing `cdc_test` row. On a path without CDC, record `cdc_test` with status `not checked`, a `reason`, and empty `steps`. Modernize may be skipped only when the user declines the phase, in which case `phases.modernize` stays `pending`.

## What is never recorded

Passwords, tokens, access keys, connection strings, DSNs, database URLs with credentials, and row data. Record the Secrets Manager name or ARN instead of a value. ARNs and resource names are allowed. A bare 12-digit account id is accepted only inside an ARN or when it is the target account in `preferences.json`. Dates are ISO 8601. The reports state no human-labour estimates.
