# Eval Dataset Construction Contracts

The files a construction run writes and binds, the rows its jobs exchange, the run-log entries it records, the files it hands over and the tokens its stops use.

## Project Layout

Every path in this table is inside the project directory, `<project-dir>/`. A bound file is never rewritten: a fix is a new file under a new name, bound by a new entry.

| Path | Holds | Written by |
|---|---|---|
| `<project-dir>/specs/PLAN.md` | the task list, with one block per revision | the agent (S0) |
| `<project-dir>/specs/contract_c<k>.md`, `<project-dir>/specs/recipes_c<k>.md` | contract version k and its recipes ([Contract Files](#contract-files)) | the agent (S4); a change is `_c<k+1>` |
| `<project-dir>/specs/dq_spec_c<k>.md`, `<project-dir>/specs/dq_config_c<k>.json` | the run's one DQ spec (row and aggregate criteria) and its metric and PII views (§ *The Judge* of `references/dq-judging.md`) | the agent (S4) |
| `<project-dir>/specs/sdg_bootstrap_c<k>.md` | the spec of an R4 bootstrap sample | the agent |
| `<project-dir>/specs/drafts/` | the contract draft S0 writes (`contract.md`, [Contract Files](#contract-files)), and the inputs a run drafts when it stops without account use | the agent (S0) |
| `<project-dir>/code/job_code_c<k>.py`, `<project-dir>/code/job_code_c<k>_v<m>.py` | the run module of contract version k, and its fixes | the agent |
| `<project-dir>/code/handover_<for_mode>_c<k>.py` | one hand-over module per mode, `<for_mode>` `freeze` or `partial` | the agent |
| `<project-dir>/code/<module>.lint.json` | the lint report of each module | the saved stdout of the lint ([overview.md](../overview.md#checking-job-code)) |
| `<project-dir>/jobs/<job-name>/` | an SDG or hand-over job's `launch.py` (a hand-over job is filed under its input DataSet's name), `params.json` and `inputs.json` (the input listing); every job's downloaded `output/` and `job.log` | the agent; `inputs.json` is saved `aws s3api list-objects-v2` output |
| `<project-dir>/scripts/byo_spec_job_<job-name>.py` | each DQ job's template copy | the agent, as § *Step 4S: Skill-caller lane — submit, then wait or hand back* of `dataset-quality/references/bring-your-own-spec.md` says |
| `<project-dir>/staging/sha256.txt`, `<project-dir>/staging/listing.json` (`sha256_<n>.txt`, `listing_<n>.json` for the n-th `stage-sources`), `<project-dir>/staging/recheck_<n>.txt` | the hash list of every local input and staged output, the upload listing, the n-th reuse's re-check | the saved output of the hash commands of § *Staging* of `references/sdg-recipes.md` and of `aws s3api list-objects-v2` |
| `<project-dir>/staging/public/<source>/` | the files of each public source, downloaded at its pinned version under their published paths | `curl` (§ *Staging* of `references/sdg-recipes.md`) |
| `<project-dir>/staging/<converter>.py`, `<project-dir>/staging/sources/<role>/` | a staging converter; the converted files S1 stages from the sources of each role | the agent; the converters and the hash command of § *Staging* of `references/sdg-recipes.md` |
| `<project-dir>/freeze/<file>` | the downloaded hand-over files, each under its local name ([Hand-over Files](#hand-over-files)) | `aws s3 cp` |
| `<project-dir>/run-log.jsonl` | every record | `directory-management/scripts/run_log.py` only |

**Bound paths.** A source outside the project keeps its `../` path in the hash list.

**S3 layout.** Under the run's `s3_output_prefix` (`<prefix>`): sources by role in `<prefix>/sources/<role>/` and `<prefix>/sealed/<role>/` (held-out files only after `freeze-contracts`); a setup job's input and output in `<prefix>/setup/<job-name>/input/` and `.../output/`; a loop job's in `<prefix>/r<N>/<job-name>/input/` and `.../output/`; a hand-over job's input copy in `<prefix>/r<N>/<hand-over input name>/input/` (a DQ file only; R9's output is registered where R9 wrote it) and its output in `<prefix>/r<N>/<hand-over input name>/output/`; uploaded code in `<prefix>/code/<module stem>/`; DQ spec files in `<prefix>/specs/`.

## Names

Every name is slugged (lowercase letters, digits and hyphens) and at most 63 characters, a hand-over input name at most 47. A name that would be longer is cut in its `<project>` part, from the end of that part until it fits; the suffix from `-r<N>` or `-a<t>` on is never cut, so each attempt keeps its own name. In a name, `<N>` is the revision, `<i>` the index of an R11 table or shard, 0 in every other SDG name and `<t>` the attempt. In an SDG name, the segment after the project slug is the recipe id (`r1`...`r10`, `r11`, `r11c`, `r11b`), never a revision. Every `<n>` is an ordinal counted from 1: `recheck_<n>` the n-th recheck output, `sha256_<n>` and `listing_<n>` the n-th hash list and listing, `converter_<n>` the n-th converter and `<project>-v<n>` the first free n (the Registered dataset row below), and the contract version is `c<k>`, not `<n>`.

| Resource | Name |
|---|---|
| SDG job and its DataSet (`DatasetName` = the job name) | `<project>-<recipe>-r<N>-<mode>-p<i>-a<t>`: `<recipe>` `r1`...`r10`, and for R11 `r11` (a reduce job), `r11c` (the join in plan mode, the census) or `r11b` (the join as the build); `<mode>` `j` (judge sample), `s` (sample), `b` (bootstrap sample) or `f` (full or zero-LLM job); `p<i>` R11's table or shard index, else `p0` |
| DQ job | `<project>-dqd-a<t>` (the derivation of the judge, and its re-derivation and resubmits), `<project>-dq-r<N>-a<t>` (the revision's judge job); the taxonomy job's `JOB_BASE_NAME` `<project>-tax-a<t>`, to which the SDK adds the job's own suffix, and its input DataSet `<project>-tax-in-a<t>` |
| Hand-over input DataSet | `<project>-h-<for_mode>-r<N>-a<t>`, `<for_mode>` `freeze` or `partial`; the DT template builds the job name from its first 47 characters and a `-byoc-<timestamp>` suffix, so the whole name stays in the job name |
| Hand-over output DataSet | `<project>-<local name>`, `<local name>` the name of a file of [Hand-over Files](#hand-over-files) without `.jsonl`: the module writes each file as `<project>-<local name>.jsonl`, and a job that writes several registers each as a DataSet named by its file's stem, `_` written `-` (§ *Direct BYOC path* of `dataset-transformation/references/api-execution-flow.md`), so no other project's DataSet gets a version; a name that would be longer is cut in its `<project>` part as above, never in `-<local name>` |
| Registered dataset | `<project>-v1`, or, when a lookup after S1's SDK setup (`DataSet.get(name=...)`, as the import template's own name check) finds it taken, the first free `<project>-v<n>`, because `DataSet.create` adds a version to a taken name; the template stops on a name taken since |

`t` is 1 plus the number of earlier launch entries whose job name has the same stem (the name up to `-a<t>`), so a rerun of a launch whose entry was lost reproduces the name. A job's name is its launch entry's `job_name`, or, for a hand-over and the DQ taxonomy job, whose templates write no `job_name`, the last part of that job's ARN. SDG and DQ launch entries also carry `t` as `attempt`.

A job that does more than one recipe's work is named, recorded and classed by its primary recipe: `r10` for render-and-combine, `r2` for the merged read job, `r4` for a mixed job. Its launch entry's `recipe` and `job_class` are that recipe's; `recipes` is defined in § *The Run Module* of `references/sdg-recipes.md`.

## Rows

### The canonical row

Every frozen and candidate row has exactly the keys `id`, `dataset`, `split`, `prompt`, `completion`, `references` and `metadata`.

- **`id`**: `sha256(<seed>:<unit key>)` in hex, minted by the job that first builds the row.
- **`dataset`**: the dataset's name, the same on every row.
- **`split`**: one of the contract's split names.
- **`prompt`**: the complete model input. A string; a chat list `[{role, content}]` (`system`, `user` or `assistant`; a tool result is a `user` turn named for the tool; an assistant turn may carry `tool_calls` with `content: ""`); or `{messages, tools}`, a chat list and the tools it offers.
- **`completion`**: the expected answer, a string or any JSON value; null in a prompt-only row.
- **`references`**: the accepted answers, `[completion]` for one answer, `[]` in a prompt-only row.
- **`metadata`**: `source_ids`, required and non-empty: the ids of the source records the row is built from (a record's own id, or the path of a file that is one record), the one it is about first; a synthetic row's are the seed or anchor records it was generated from; `origin` (`source` or `synthetic`); `synthetic` (`{models, anchors}`, exactly when `origin` is `synthetic`); `strata` (`{field: value}`); `dq` and `pii`, stamped only by hand-over code, and `pending` on a pending row of `candidate.jsonl` ([Hand-over Files](#hand-over-files)); any field the contract names (a thread id, an as-of time, label facts a row criterion recomputes).

The rule *Pinned keys* ([overview.md](../overview.md#rules)) names which of these keys are pinned.

### Working rows

Every job between the first build and the hand-over reads and writes working rows: the canonical keys plus flat helper columns, which the hand-over strips.

| Column | Value |
|---|---|
| `prompt_text` | the prompt as one string (a chat prompt's contents joined by newlines); `""` on an `x_failed` row; always a string |
| `x_row_sha` | sha256 of the row's canonical keys, serialized with sorted keys |
| `x_group` | the split group key (a repository, a user, a document) |
| `x_stratum` | the row's stratum; a joint cell joins its fields' values with a vertical bar |
| `x_origin` | `source` or `synthetic` |
| `x_cell` | the ledger cell id the row was built for |
| `x_row_type` | an R9 column: `row`, or `excluded` with `x_reason`, written from the ledger, whose exclusions include each row a reject verdict rejected (`x_reason` `rejected`); no build row carries it, and excluded rows never reach the DQ job |
| `x_pending` | null when the row's answer qualifies in the loop, else why it waits (review, a label no verifier confirmed) |
| `x_failed` | true or false on every build, combine and R11-join row: true on a cell that has no usable row |
| `x_reason` | an R9 column: why a row is excluded, written from the ledger (`rejected` for a row a reject verdict rejected); in `excluded.jsonl` the hand-over also writes `over_target` for a row its trim to the size left out ([Hand-over Files](#hand-over-files)) |
| `x_cell_n` | the revision's selected cell count, from `params.json` `candidate_cells` (the judge sample's cell count on the judge sample) |
| `x_wordset` | the sha256 of the sorted distinct words of a prompt under five words, normalized by the run module's helper; null otherwise |

### Collect columns

R9 (§ *R9 Collect judged rows* of `references/sdg-recipes.md`) writes one row per distinct `id`, with these columns. The `dq_*` names are those of the revision's DQ job's `record_level/evaluated_data.jsonl` (§ *Row-level columns (spec-driven)* of `dataset-quality/references/output-schema.md` and § *Row columns* of `dataset-quality/references/deduplication/references/operators.md`).

| Column | From | Note |
|---|---|---|
| the canonical keys, `prompt_text`, `x_row_sha`, `x_group`, `x_stratum`, `x_origin`, `x_cell`, `x_cell_n`, `x_wordset`, `x_pending` | the judged row | as the build wrote them |
| `x_row_type`, `x_reason` | the ledger | `row`, or `excluded` with its reason |
| `x_failed` | R9 | true for a ledger cell with no judged row, or a null-content one; else as the build wrote it |
| every `dq_*` column | the DQ job | as the job wrote it, `reason` texts dropped |

The criteria's `reason` texts stay in the DQ job's output, which holds the original rows with any PII; R9 does not carry them on.

## Contract Files

The agent writes them in S4 from the S0 draft (`<project-dir>/specs/drafts/contract.md`: S0 writes it from the request, and the first `return-partial` written before S4 binds it as `draft_contract`, so a resumed session reads it there and no step rewrites it), the user's G1 answer (the `approve-plan` entry's `words`) and what the census found; G2 binds them; a changed one is a new contract version `_c<k+1>`.

**`<project-dir>/specs/contract_c<k>.md`**, with these sections:

- **Example**: what one example is (one trace, one window from an alert, one conversation path, one document), and the unit key its `id` hashes.
- **Sources**: each file or prefix with its role: `eval_source`, `seed`, `reference`, `record_of_truth`, `protected`, `training`, `benchmark`, `held_out` or `discovery`. The sealed roles are `record_of_truth`, `protected`, `training`, `benchmark` and `held_out`. A public source also names its URL, the version it was downloaded at and its license; the user chooses how the set uses its rows, which sets its role: rows the set copies with their published answers (`record_of_truth`, so those answers qualify as a source: [Qualification](#qualification)), records that still need answers (`eval_source`), examples for generated rows (`seed`, when `synthetic_policy` allows generation), or rows the set must not match (`protected`). Its rows may be in the training data of the models the set will score: tell the user when they choose, and the closing entry's `limitations` states it ([Stops and Tokens](#stops-and-tokens)).
- **Rows**: the prompt rule and the answer rule, the inner shape of `prompt` and `completion`, and what is copied verbatim. A public source's native fields rarely match the canonical row, and the mapping is specific to each source: S0 reads a handful of its records to settle how each native field becomes `prompt` and `completion`, and records that mapping here instead of assuming a fixed shape.
- **Splits**: the names, the policy (`partition`, `group` with its key, `temporal` with its time field, or `random`) and the seed.
- **Target**: size, strata, floors per stratum and joint cell, caps, mix weights, the language shares when it states any, the near-duplicate threshold (a Jaccard similarity, the value `fuzzy_dedup` runs at, default 0.7), the maximum duplicate rate (the most that the `duplicate_rate` of `exact_dedup` and that of `fuzzy_dedup` may each reach, default 0.05), the headroom and the minimum size.
  - **Headroom:** the share of cells a revision selects beyond the size, so that the rows the judge fails can leave the set without leaving it short; default 5%. No stratum's quota is raised past its cap, and the failed-rows criterion allows the greater of `x_cell_n` minus the size and the size times the headroom rounded down (the latter on the judge sample, whose `x_cell_n` is under the size), so the cells R4 plans for a generated stratum's drop rate do not fail the criterion; the hand-over trims to the size. A later revision's top-up scales by the failure rate the revision before it measured (§ *R7 Re-entry plan* of `references/sdg-recipes.md`).
  - **Minimum size:** the fewest rows the set may freeze with when it cannot reach the size; default the size itself (§ *Construction Decision* of `planning/references/eval-dataset-construction-plan.md`).
- **Policies**: `synthetic_policy` in the user's words (what `forbid` means: rule *Synthetic means model-written content* of [overview.md](../overview.md#rules)), and `pii_policy` (no scan, or a full scan of its text columns in the DQ job, which a candidate over the service's full-scan limit cannot get; what happens to a flagged row; and that flagged-row exclusion covers scanned rows only).
- **Qualification**: per row group, how its answers qualify ([Qualification](#qualification)).
- **Hand-over**: the export formats and the other optional files of [Hand-over Files](#hand-over-files) the user asked for.

**`<project-dir>/specs/recipes_c<k>.md`**: per row group, the recipe, its `job_class`, route (code, or spec bootstrap), mode, the model roles it uses (`generation`, `verification`; the model IDs are those of `construction-parameters`), expected `NumSamples`, and every planned job with its inputs. Each job's `params.json` is derived from it (§ *The Run Module* of `references/sdg-recipes.md`).

## Qualification

A row's answer qualifies only through one of these, never through the agent's own reading:

| Method | Qualifies |
|---|---|
| Source | an answer copied from a record of truth, or computed by the contract's rule in job code (R3, R11); a row whose answer was copied from a record of truth is a job output, not the sealed file, so the DQ job may judge it with `llm!` criteria |
| Verification model | a generated answer or row, when the job's verification model (not its generation model) confirms it in `verify_sample` (R4, R6 in LLM mode) |
| Judge | a row whose `code!` row criterion, or `llm!` row criterion judged by a model that did not generate it, passes |
| Jury | a row auto-labeling auto-accepts at the cutoff its labeling job certifies on the held-out gold (`auto-labeling/overview.md`), only with a human-labeled seed or the user's explicit opt-out (`auto-labeling/references/cold-start.md`); its jury excludes the generation and judge models, and auto-labeling's `JURY_MODELS` names that list |
| People | a verdict file from human review (F1) |

A row whose answer has none of these yet is pending, with the reason in `x_pending` (rule *Pending rows never freeze*). A held-out label a model wrote qualifies only inside its labeling job (a verification model other than the labeling model), by auto-labeling's jury, or by people; until then its row is pending. A published label that looks wrong, such as one S0 reads in a public source, is shown to the user at G1, under Decision 3 of § *Gates* of `planning/references/eval-dataset-construction-plan.md`, for them to decide; the agent's own reading never changes it.

## Run-Log Catalog

Every entry is written by the agent with `run_log.py write`, unless its row names the template that writes it; `--bind key=PATH` binds a file as the *Binding a file* bullet of § *Run Log* of `directory-management/overview.md` says. Contract steps are the run's milestones; child steps hold the rest. An entry's `iteration` is its revision: setup, census, judge-sample, derivation and G2 entries carry 0, as does r0.

- **One file per binding, bound once.** An SDG job's result entry binds its downloaded `output/output_samples.jsonl` (`output`), `report.json` (`report`) and `job.log` (`log`), and carries no `requested` or `produced`, which the SDG overview's *Record each job in the run log* adds, because the bound `report.json` holds the counts. A DQ output's `aggregate/quality_report.json` and `spec_eval/judge_code.py` are bound by the first entry that relies on them. A later entry that relies on a bound file names the entry that binds it and binds nothing again (rule *Entries bind and name*).
- **Keys from names.** A key built from a name (`export_<format>`, `sidecar_<format>`, `split_<name>`, `draft_<name>`, `converter_<n>`) uses its slug: lowercase, every character outside `[a-z0-9_]` becomes `_` (`export_bedrock_model_eval_v1`). A key never holds a dot or a hyphen.
- **Approvals.** Every approval carries `source` (`ask`) and `basis`. An approval the user gives in this conversation has status `approved`, `basis` `answer` and the user's reply quoted in `words`. Every gate the go-ahead records is a waived approval: `--kind approval --status waived`, `basis` `go-ahead` and `go_ahead_entry`, the `id` of the one entry that holds the go-ahead's words: the `approve-plan` entry when G1 was asked (its `words`), else the S0 `construction-parameters` entry (its `go_ahead`); a waived approval quotes no words.
- **Gates.** When each gate is asked and when the go-ahead may record it: § *Gates* of `planning/references/eval-dataset-construction-plan.md`.
- **Entries name entries** by `id` (`job_entries`, `score_entry`, `approval_entry`), as rule *Entries bind and name* says. Any step may also write an `incident` / `recorded` entry for anything that cost a job or a dataset and did not go to plan: `stage`, `symptom`, `evidence` (a failed job's `FailureReason`, verbatim), `arn` (the failed job's), `cause` (null until known, never a placeholder) and `fix`.

| Type | `step` | `kind` / `status` | Fields | `--bind` keys |
|---|---|---|---|---|
| child | `approve-plan` | `approval` / `approved` or `waived` | `gate` (`plan`), `plan_name`, `plan` (`eval-dataset-construction-plan`), `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived) | — |
| child | `construction-parameters` | `parameters` / `recorded` | `s3_output_prefix`, `execution_role`, `project`, `max_revisions`, `models` (`{generation, verification, judge}`; `judge` the judge model of § *Running a DQ Job* of `references/dq-judging.md`), `budgets` (`{job_ceiling, sample_limit, llm_cell_cap}`), `autonomy`, `go_ahead`; a change is a new entry that holds only the changed fields, and each field is read from the newest entry that holds it | — |
| child | `stage-sources` | `artifact` / `created` | `roles` (`{role: [paths]}`), `commands` (every staging command, in order, the `.txt` keys of file types SDG does not accept included; the bound hash list holds the sha256 of each staged file) | `local_sha256`, `listing`, `converter_<n>` |
| contract | `profile-sources` | `analysis` / `completed` | `job_entries` (the R1 result entry, or the merged read job's, which binds the profile, report and log) | — |
| child | `census-sources` | `analysis` / `completed` | `job_entries` (the result entries of the census jobs, which bind their outputs, reports and logs, or the merged read job's, the one `profile-sources` names) | — |
| child | `construction-code` | `artifact` / `created` | `code_s3_prefix`, `recipe_scope` (the recipes that run it), written before the code's first upload | `code`, `lint` |
| child | `construction-job` | `job` / `launched`, then `completed`, `failed` or `stopped` | SDG launch: `job_name`, `recipe`, `job_class` (the recipe's, from the recipe table of [overview.md](../overview.md#recipes): `probe`, `plan`, `reduce`, `processor`, `induction`, `discovery`, `assignment`, `seed_check`, `collect` or `combine`), `mode`, `part` (R11 only), `attempt`, `route` (`code`), `spec` (the code S3 prefix), `models` (`none` for a zero-LLM job), `code_entry` | `params`, `inputs` |
| child | `construction-job` | `job` / `launched`, then `completed`, `failed` or `stopped` | SDG result: `dataset_arn` (the job's own versioned DatasetArn), `output_s3_uri` | `output`, `report`, `log`, and `failed` (`job_metadata/failed_indices.json`) when the file exists |
| child | `construction-job` | `job` / `launched`, then `completed`, `failed` or `stopped` | DQ jobs: written by `dataset-quality/code_templates/byo_spec_job.py`, with `recipe` (`dq`), `job_class` (`judge`), `phase` (`derive` or `judge`, written on the launch entry; no `part`), `attempt` and `approval_entry` (the G1 or G2 approval the job runs under, or a re-pin's `approve-deviation`) as its run-log fields; DQ result: `dataset_arn` (the evaluated input DataSet) and `metadata_s3_uri`, as the template writes them | — |
| child | `construction-job` | `job` / `launched`, then `completed`, `failed` or `stopped` | the DQ taxonomy job: written by `dataset-quality/references/taxonomy/code_templates/taxonomy.py` with that template's fields only (`dataset_arn`; `output_root` on its result) | — |
| child | `auto-label` | `job` / `launched`, then `completed`, `failed` or `stopped` | the labeling round's job entries and the one artifact entry that names them, written by `auto-labeling/code_templates/labeling_round.py` (F1); `qualify-answers` names them | — |
| child | `construction-synthetic` | `job` / `launched`, then `completed`, `failed` or `stopped` | as for `construction-job`, R4 only (`job_class` `generator`; `route` `code` or `spec-bootstrap`); a full job adds `sample_entry`; a bootstrap full job's `code_entry` is its `approve-synthetic-generation` entry | as for `construction-job` |
| child | `construction-handover-code` | `artifact` / `created` | `outputs` (the file names the module writes, `<project>-<local name>.jsonl`), `for_mode` (`freeze` or `partial`), `dataset_name` (the input DataSet's run-scoped name) | `code`, `lint` |
| child | `construction-handover` | `job` / `launched`, then `completed`, `failed` or `stopped` | launch: `job_name`, `input_dataset_arns`, `output_s3_uri`; result: `outputs` (each output's S3 path and DataSet ARN), and on `failed` the job's `FailureReason` | — |
| child | `approve-llm-job` | `approval` / `approved` or `waived` | `gate` (`discovery`), `sample_entry` (a list of both samples when one gate approves R5 and R6; none for the DQ taxonomy job, which has no sample), `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived) | — |
| child | `approve-llm-job` | `approval` / `approved` or `waived` | `gate` (`seed check`), `sample_entry`, `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived) | — |
| child | `approve-llm-job` | `approval` / `approved` or `waived` | `gate` (`held-out labeling`), `sample_entry` (none on the approval asked before the sample), `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived) | — |
| child | `approve-synthetic-generation` | `approval` / `approved` or `waived` | `gate` (`synthetic generation`), `sample_entry`, `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived); on a bootstrap also `bootstrap` (true) and `verifier_adjusted` (false) | on a bootstrap: `code_gen`, `code_ver` |
| child | `approve-dq-code` | `approval` / `approved` or `waived` | `gate` (`dq code`), `derivation_entry`, `code_artifact_s3_uri` (the derivation's `spec_eval/` folder), `criteria_checked` (the row and aggregate criterion ids the agent checked against the spec, each one matching), `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived) | `judge_code`, `quality_report` (the derivation's `aggregate/quality_report.json`) |
| child | `approve-construction` | `approval` / `approved` or `waived` | `gate` (`construction`), `pii_path` (`scan`, `deviation` or `not_required`), `decision`, `source`, `basis`, `words` (approved) or `go_ahead_entry` (waived) | `contract`, `dq_spec`, `dq_config`, `recipes` |
| contract | `freeze-contracts` | `artifact` / `frozen` or `reused` | `approval_entry`, `judge_entry` (the `approve-dq-code` entry); reused: `reused_entry`, `verified_entries` | reused: `recheck` |
| contract | `construct-candidate` | `artifact` / `completed` | `job_entries` (the result entries of each build or combine job, which bind its rows), `execution` (`job`) | — |
| contract | `score-candidate` | `score` / `completed` | `job_entries` (the DQ judge job's result entry), `execution` (`job`) | `quality_report` |
| contract | `construction-decision` | `decision` / `qualify`, `refine` or `partial` | `score_entry`, `cites` (criterion ids), `reason` | — |
| contract | `qualify-answers` | `artifact` / `completed` | `job_entries`, `execution` (`job` or `people`) | `verdicts` |
| child | `approve-deviation` | `approval` / `approved` | `deviation`, `applies_to` (the step or gate), `words` (the user's words, verbatim), `source`, `basis` (`answer`) | — |
| child | `construction-register` | `artifact` / `registered` | `dataset_arn`, `s3_uri`, `for_step` (`freeze-dataset`) | — |
| contract | `freeze-dataset` | `artifact` / `frozen` | `outcome` (`frozen`), `register_entry`, `decision_entry`, `approval_entry`, `job_entries` (the hand-over jobs), `deviations` (entry ids), `limitations` | `dataset`, `excluded`, `export_<format>`, `sidecar_<format>`, `split_<name>` |
| contract | `return-partial` | `incident` / `recorded` | `outcome` (`partial` or `blocked`), `unmet_requirements`, `resume_point`, `pending_job_entries`, `limitations`; `census_entry` on a blocked census stop | `candidate`, `review_packet`, `draft_<name>` |

## Hand-over Files

One hand-over job per mode writes every file of that mode, and the files are downloaded to `<project-dir>/freeze/` under the local names below. The modes are `freeze`, which always writes `frozen.jsonl`, and `partial`, which writes `candidate.jsonl`; the other files go with the mode the table gives.

| Local file | Rows | Mode, when |
|---|---|---|
| `frozen.jsonl` | canonical rows only, `metadata.source_ids` as built; `metadata.dq` from the `dq_*` columns (verdicts and values, the judge job's name, the pinned `code_version_hash` given in the module's constants); `metadata.pii` (types, never values); helper columns and label facts stripped; excluded, DQ-failed (`dq_spec_eval_pass` false), pending and `x_failed` rows removed, then trimmed to the Target's size | freeze, always |
| `candidate.jsonl` | canonical rows; pending rows kept, with `metadata.pending` the reason | partial |
| `review_packet.jsonl` | the pending rows, each with the model that produced its answer and `metadata.pii` (types, never values) | partial with review pending |
| `excluded.jsonl` | the ledger's exclusions, each with its ledger reason in `x_reason`, the DQ-failed rows other than `x_failed` ones, each with the ids of its failed criteria (`dq_spec_eval_failed_criteria`), and the rows the trim to the size left out, with `x_reason` `over_target`; no PII text | freeze, when the contract asks |
| `export_bedrock_model_eval_v1.jsonl` | `{prompt, referenceResponse?}` per frozen row | freeze, when asked |
| `export_openai_chat_v1.jsonl` | `{messages, tools?}` per frozen row | freeze, when asked |
| `sidecar_<format>.jsonl` | `{line, id, split}` per export line, `line` counted from 1 in that export file | freeze, with each export |
| `split_<name>.jsonl` | the frozen rows of one split | freeze, when asked |

**The module** is one `transform_dataset(inputs, output_dir)` that reads its one input (below) and:

- keeps the last copy of each `id`, and drops, from every file but `excluded.jsonl`, the rows of `x_row_type` `excluded`, the `x_failed` rows, the pending rows (kept in `candidate.jsonl` and `review_packet.jsonl` only) and the rows whose `dq_spec_eval_pass` is false; a null verdict is not a failure and the row stays. A row with no `x_row_type` is a `row`;
- in freeze mode, keeps each stratum within its cap and, when more rows remain than the Target's size, keeps the size: first, per stratum, at most that stratum's quota in the final revision's plan summary row (given in the module's constants); then, while fewer rows than the size are kept, the remaining rows, skipping a stratum at its cap. Within each step it takes rows whose `dq_spec_eval_pass` is true before null-verdict rows, each in `id` order. The rows left out are written to `excluded.jsonl`, when it is written, with `x_reason` `over_target`. Floors and the report's other aggregate values were measured on the candidate the frozen file is drawn from (§ *Where Each Gate Is Checked* of `references/dq-judging.md`);
- writes every file of its mode into `output_dir` as `<project>-<local name>.jsonl` ([Names](#names)), an empty one too, and returns `{"outputs": <every path>, ...}`;
- strips each helper column and each judge reason text, so no key of any frozen, export, sidecar or split row is or contains `reason` (`x_reason` in `excluded.jsonl`, the ledger's reason or `over_target`, is its one reason field);
- stamps `metadata.dq` with the same helpers in every module: the verdicts, the metric values, the pass flag, the failed and errored criterion ids, and the `id` of each exact- and near-duplicate representative, taken from the dedup columns; and stamps `metadata.pii` from the `dq_pii_*` columns: the flagged types (never values), `[]` when none, and null on a row whose PII columns are null or absent, which no scan covered.

**The DT job.** The job is a script-mode copy of `dataset-transformation/code_templates/api_byoc.py` (the direct BYOC path; no CodeGen), with the `NOTEBOOK_ONLY` cells left out. Its Cell 4 uploads the hand-over module and registers a fresh input DataSet per job with `DataSet.create`, before the job, because DT does not read the SDG-native DataSet, whose source is a folder. Both SDK calls take the run's execution role through the template's `ROLE_ARN`, as § *Service Facts* of `references/sdg-recipes.md` and § *Execution role preflight (do BEFORE submitting the transform)* of `dataset-transformation/references/api-execution-flow.md` say. Fill it with:

- `[PROJECT_DIR]` the project directory, after the mode's `code/handover_<for_mode>_c<k>.py` is copied byte for byte to `scripts/transformer.py` (the path the template reads), and `USER_TRANSFORMATION_CODE_S3_URI` its S3 key under `<prefix>/code/<module stem>/` (the S3 layout above);
- `INPUT_DATASET_ARN` `""`, and `INPUT_S3_URI` the S3 URI of the module's one input. That is the final DQ job's `record_level/evaluated_data.jsonl`, copied S3 to S3 into `<prefix>/r<N>/<hand-over input name>/input/` first (the template registers a DataSet from that one file, § *Direct BYOC path* of `dataset-transformation/references/api-execution-flow.md`); or, for a freeze whose contract asks `excluded.jsonl`, the `output/output_samples.jsonl` of the job of § *R9 Collect judged rows* of `references/sdg-recipes.md`, run in hand-over mode first, which carries the ledger's exclusions ([Collect columns](#collect-columns));
- `DATASET_NAME` the hand-over input name of [Names](#names), and `OUTPUT_S3_URI` its `.../output/` prefix of the S3 layout in [Project Layout](#project-layout);
- `ROLE_ARN` the run's execution role ARN.

The template writes no run-log entry: the agent records the job's `construction-handover` launch and result entries with `run_log.py write --kind job`, as § *Run-Log Catalog* says, the launch as soon as Cell 6 prints the job ARN. The job runs in the background; collect it by setting `JOB_ARN` and running Cell 7 with `WAIT` `True`.

**The output.** A job that writes one file (a freeze with `frozen.jsonl` only, a partial with `candidate.jsonl` only) publishes it as `dataset.jsonl`, whatever name the module wrote, and the run downloads it under the mode's one local name. A job that writes several publishes each in a folder of its own, with no `dataset.jsonl` (§ *Direct BYOC path* of `dataset-transformation/references/api-execution-flow.md`). Take the S3 path and DataSet ARN of each from the job's response or `aws sagemaker describe-job --job-name <dt-job-name> --job-category DataTransformation --region <region>` and its `_response.json`, never from a name; for several files, match each entry by the name the module wrote, `<project>-<local name>.jsonl`, at the end of its `s3Uri`, because the entries come in the order of the file stems. Download each file to `<project-dir>/freeze/` under its local name (the written name less its project prefix) and count its lines against its entry's `stats.outputRecords`. A count that differs is a fault of the module: fix it and resubmit once; a job beyond that one resubmit is the user's `approve-deviation` ⏸, billed as § *Resubmits* of `references/sdg-recipes.md` says. A job that fails on its input's size is resubmitted over an input that R9 narrows in hand-over mode, when that input is within SDG's per-file input limit; otherwise R9's launch stops the run blocked with `capability:input-size` (§ *Job Inputs* of `references/sdg-recipes.md`).

## Stops and Tokens

**`unmet_requirements`** holds reserved tokens, or, on a blocked stop that asks the user, the question itself:

| Token | Meaning |
|---|---|
| `human_review_pending` | pending rows wait for people or auto-labeling's at-scale step |
| `floor_unmet:<criterion id>` | a floor the sources cannot meet within the contract (generation forbidden, or fill exhausted); `floor_unmet:size` when the count of check 5 of § *Construction Decision* of `planning/references/eval-dataset-construction-plan.md` is under the Target's minimum size (`size` there names that check, not a criterion) |
| `capability:<name>` | the run lacks something it needs: `capability:input-size` (a file an SDG job would read is over the service's per-file input limit, or a public download or local conversion is over the local size ceiling of § *Staging* of `references/sdg-recipes.md`: outcome `blocked`), `capability:dq-judge` (a derivation or a judge job whose budget is spent, or a judge job that did not run the pinned code though the candidate carries every column of the judge sample: outcome `blocked`), `capability:code-execution` (an answer needs SQL or code run: outcome `partial`) |
| `unavailable:<name>` | a service or account the run cannot use: `unavailable:sagemaker-account` (the request declines account use: outcome `blocked`), `unavailable:judge-model` (the judge model of § *Running a DQ Job* of `references/dq-judging.md` is not enabled for Amazon Bedrock in the account and region: outcome `blocked`), `unavailable:job-limit` (the account's limit of jobs running at once is still reached after the relaunch rounds of § *A Full Job Limit* of `references/sdg-recipes.md`: outcome `blocked`), and `unavailable:pii-detection` (next row) |
| `unavailable:pii-detection` | the service refuses the PII view, or a judge job fails on the PII full-scan limit; the outcome depends on the job: at the S5 derivation's CreateJob, for a scan the contract requires (a G2 stop), outcome `blocked`; at a judge job after G2, outcome `partial` (§ *The PII path* of `references/dq-judging.md`) |

**`resume_point`** is the catalog step the run continues at, which depends on why the run stopped:

| Resume point | When |
|---|---|
| `stage-sources` | no account use yet (a request that declines it, `unavailable:sagemaker-account`, or a conflict the request shows), or a source that cannot be staged: a public source whose download fails, or a file over the service's per-file input limit (`capability:input-size`) |
| `freeze-contracts` | a conflict in the data, or a changed source |
| `approve-plan` | the plan was not approved (the go-ahead could not record G1), a decision of G1 with no default that an unattended run cannot ask, whose question the stop carries, or a judge model the user's G1 answer does not confirm (`unavailable:judge-model`) |
| `approve-construction` | a G2 the go-ahead could not record, among them one for a required PII scan the derivation's CreateJob refused (`unavailable:pii-detection`) |
| `approve-llm-job`, `approve-synthetic-generation`, `approve-deviation` | a gate the go-ahead could not record |
| `approve-deviation` | more revisions once `max_revisions` is reached (the *More revisions* bullet of § *Construction Decision* of `planning/references/eval-dataset-construction-plan.md`) |
| `approve-dq-code` | a gate the go-ahead could not record, a derivation whose budget is spent (`capability:dq-judge`), a judge job that did not run the pinned code though no column is missing (`capability:dq-judge`), or a derivation that failed because the judge model is unavailable (`unavailable:judge-model`) |
| `construction-job`, `construction-synthetic` | an earlier job's output over the service's per-file input limit, which the job to launch would read (`capability:input-size`), once the limit allows it, or a launch the account's job limit keeps refusing (`unavailable:job-limit`): the step that job's launch entry is written at |
| `construct-candidate` | a `refine` decision the response ended after, or build jobs started and not collected |
| `score-candidate` | a judge job whose budget is spent (`capability:dq-judge`), or that failed because the judge model is unavailable (`unavailable:judge-model`) |
| `qualify-answers` | review pending (`human_review_pending`) |

**`limitations`** lists, one short statement each, what the dataset does not meet or what was not checked (a PII scan that did not run, or a sampled one, as § *The PII path* of `references/dq-judging.md` says; short prompts compared only with short prompts; a family whose answers stay pending; rows copied from a public source, which the models the set scores may have trained on), so the reply and the registered dataset carry the same caveats.
