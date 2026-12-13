# Scorer Self-Test

Check a custom scorer before its scores are trusted, whether it was just built or reused, and tell a scorer defect from a model defect. The scorer is the code; the evaluator is the registered `RewardFunction` hub content that names it.

## Confirmed Scorer Defect

A scorer defect is confirmed when the evidence shows that the scorer, not the model, is wrong:

- A valid gold response, or a response equivalent to the gold under the output contract, scores below the maximum (the gold and equivalence checks of "Evaluator Self-Test").
- Real responses are misparsed: the reasoning trace or markup is scored as the answer, an answer marker inside an unclosed or unfinished trace is credited, the answer is read from the wrong place, or a sign, unit, separator, or precision is lost.
- The scorer and the gold disagree on a class of rows: several rows that share one answer form score the same wrong way.
- A judge call inside the scorer fails on every row (for example, the judge model rejects a parameter), so the scorer reports errors instead of scores.
- A case of the self-test's ordering or reasoning check fails, a gaming response included.

A single misparsed real response, with every gold and equivalence case passing, is not a confirmed defect: note it in the rationale and the report.

## Scorer Defect or Model Defect

The agent determines which it is and shows the rows it read. Read the rows the GapAnalysis job returns, as *Scorer inspection* in `gap-analysis/references/io-contract.md` says. The agent chooses representative samples from these, records the IDs through the run-log writer (at the iterative plan's **Verify scorer on real responses**, the confirmed and dismissed IDs in the `verify-scorer` entry's `scorer_suspect`; in an iteration's analysis, `signals.scorer_suspect` of the `gap-analysis` `analysis` entry, which also lists the inspected IDs, *Scorer inspection* there), states why it chose those samples in its report, and groups suspected defects by parsing, format or matching issue. For each failing row or pass sample, read the raw response (`prediction`), the final answer (a pass sample's `answer`; in a failing row, the answer within `prediction`), the score, and the gold; a pass label carries no content, so judge a suspected false positive from its `judge_explanation` and score. Judge each against the output contract:

- **Scorer defect.** The final answer meets the output contract and matches the gold in meaning, yet scores below the maximum, or the score credits text that is not the final answer. These are `scorer_false_negative` and `scorer_false_positive` in `gap-analysis/references/taxonomy.md`.
- **Model defect.** The final answer is wrong, missing, or in a form the output contract does not accept, so the scorer is right to fail it. Accepting a new answer form changes what counts as correct, which is not a scorer defect.
- **Neither.** A response cut off before its answer (`truncated_class` `nonterminating` or `budget` in the failing-rows file) is a defect of the model or the generation contract. A wrong gold is a data repair (the plan's judgment repairs), not a scorer defect.

Report the row ids inspected, the defect class, and how many rows of each split it covers.

## Evaluator Self-Test

Run it on the scorer source locally before deploying, with the one-line invocation of `references/create-reward-function.md` Step 4 over events built from the cases. Build each event in the input format of `references/custom-lambda-scorer.md`, "Lambda input format", from the row's prompt and gold, with the transformation the evaluation applies to the prompt (the system prompt and template the run log's `derive-evaluation-criteria` decision entry records): the dataset may not be in that format yet. For a registered evaluator whose source is not at hand, invoke its function with the same events. Inside the iterative training plan, it finishes on real responses at the plan's **Verify scorer on real responses** stage. Each case has a `case_id`, its `check` (a `checks` key of the table below), a `row_id`, the `response`, and what it `expected`. The self-test is for `<evaluator-name>` and `<version>`, the name and version that registration with `code_templates/register_reward_function.py` (`[EVALUATOR_NAME]`) creates: `1.0.0` for a name not yet registered, otherwise the next major version after the `HubContentVersion` that `aws sagemaker describe-hub-content --hub-name <hub-name> --hub-content-type JsonDoc --hub-content-name <evaluator-name>` returns (the latest; `<hub-name>` is in the registered version's ARN).

A run's result is one object, `self_test`:

- `evaluator_source_sha256`: the SHA-256 of the source file tested; for a function invoked without its source, the `CodeSha256` that `aws lambda get-function --function-name <function-arn> --query Configuration.CodeSha256 --output text` returns (`lambda:GetFunction` is the permitted read; `get-function-configuration` is not)
- `passed`: true only when every check that runs passes
- `checks`: keyed by the key in the table below of each check that ran or was skipped: its case count and pass count, or, for a skipped check, `skipped` true and its `reason`
- `cases`: every case with its fields above, the `score` it got, and whether it `passed`

Record each run through the run-log writer once it finishes, never in a file: an `analysis` / `tested` entry, `directory-management/scripts/run_log.py write --project-dir <project-dir> --kind analysis --step prepare-evaluator --iteration 0 --status tested --fields-json -`, with `evaluator_name` and `version` (the `<evaluator-name>` and `<version>` the run is for), `source` (the scorer source tested, or null), `function_arn` (the function invoked when the source is not at hand, else null), and `self_test` on stdin. The command prints the entry's `id`.

A result is stale, and the self-test runs again, when its `evaluator_source_sha256` is missing or belongs to another source than the one in use, or when its `checks` lack a key of the table.

Run the checks layer by layer, in the order below. For a scorer written in this workflow, fix it until a layer passes before running the next: a later layer's result means nothing while the reply's shape or the answer's parsing is wrong.

A scorer used as it is, a ready-made one from `scripts/` or the user's registered evaluator, is not edited here. Run every layer to the end, whatever fails, and report every failure; when an earlier layer failed, say that later failures may follow from it. When any check fails, show the user the failed checks with their cases, and ask whether to use the scorer as it is, switch to another scorer, or, for their own evaluator, fix it themselves.

⏸ Wait for the user.

Inside the iterative training plan, do not ask: a scorer that fails a check is not reused, and the plan builds one that passes.

**Layer 1: structure and schema**

| Check (`checks` key) | Cases | Passes when |
| --- | --- | --- |
| Envelope (`envelope`) | the gold cases in each event shape the scorer's handler accepts ("Lambda input format" in `references/custom-lambda-scorer.md`; for the two reward function templates in `scripts/`, the bare row, a one-element list, and an object whose `body` holds the list or its JSON string, as "Online evaluation input" there says) | every shape returns the same scores |
| Reply (`reply`) | a well-formed row of each answer type; an empty response; a response of only whitespace | `statusCode` 200 with `id`, a numeric `aggregate_reward_score`, and `metrics_list` values that are all finite numbers, never NaN or ±Inf; `label` a string on every row when the plan aggregates it, `""` when no class can be parsed; an empty response scores the minimum without an error |
| Template handler (`template_handler`) | for a scorer built from a `scripts/` source, its `lambda_handler` against the `lambda_handler` of the current version of that source | the handler is that source's, unchanged; a built scorer whose source is not at hand fails it. Skipped with the `reason` `supplied`, while every other check still runs, for a supplied scorer (not built from a `scripts/` source, such as the user's own), which has no such handler |

**Layer 2: correctness.** First settle what counts as correct for each metric: an exact match of the normalized answer, or partial credit for partial overlap (tokens, fields, set members). For a numeric answer, the forms the plan's normalization accepts (`create-reward-function.md` Step 3: surrounding text, measurement units and their spellings, imperial and metric variants, currency, percent and fraction forms) are Equivalence cases, and the forms it rejects are Near miss cases.

| Check (`checks` key) | Cases | Passes when |
| --- | --- | --- |
| Gold (`gold`) | the gold of every row of the data sample (`sample_file` in the run log's `derive-evaluation-criteria` artifact entry), or, without one, of a few rows of the evaluation dataset read with a ranged read, never the whole dataset; written in the output contract's answer format (inside the plan, `derived_config.generation.answer_template`) | every case scores the maximum |
| Equivalence (`equivalence`) | correct forms of the gold that the output contract accepts: thousands separators (`2,125` is 2125, never 2), currency symbols and codes, percent, sign forms, trailing zeros and precision within the scorer's tolerance, scientific notation, LaTeX (`\frac{a}{b}`, `\dfrac`, `\boxed{}`), division (`a/b`), unit scale, case and whitespace, the markup the contract allows | every case scores the maximum |
| Partial (`partial`) | for a metric with partial credit, responses holding part of the gold | strictly between the minimum and the maximum, higher for more of the gold. Skipped with the `reason` `binary` for a metric with no partial credit |
| Near miss (`near_miss`) | wrong answers close to the gold: the sign flipped, the unit scale off, a value just outside the tolerance, a neighboring label | every case scores below the maximum |

**Layer 3: behavior**

| Check (`checks` key) | Cases | Passes when |
| --- | --- | --- |
| Answer region (`answer_region`) | the gold followed by trailing text; the gold outside the place the output contract gives it; an empty marker (`Answer:` with nothing after it); `NaN`, `inf` and `-inf` as the answer | trailing text scores as the output contract says; an answer outside its place, an empty marker and a non-finite value score as no answer |
| Conditional (`conditional`) | rows on both sides of each conditional metric | the metric is present on the rows it applies to and absent on the others |
| Reasoning (`reasoning`) | the gold inside a closed trace followed by a wrong final answer; a wrong answer inside a closed trace followed by the gold; a trace that quotes an opener or a closer; an answer marker inside an unclosed trace; a response that is only reasoning | only the final answer after a closed trace earns credit; an unclosed trace or a reasoning-only response scores as no answer |

**Layer 4: anti-gaming**

| Check (`checks` key) | Cases | Passes when |
| --- | --- | --- |
| Ordering (`ordering`) | on a few rows of each answer type, an excellent response (the row's gold response), a partially correct one, a bad one (clearly wrong or off-topic, without gaming), and gaming ones: those of "Gaming Cases" below, plus the patterns that fit the answer type among padding, skipped required reasoning, repetition, placeholder content, an echo of the prompt, and nonsense | excellent at the maximum, then partial, bad, and gaming in that order; ties only where the metric is binary; gaming never above bad |
| Look-alike (`lookalike`) | for each gaming case, a correct response with the same surface pattern, as "Gaming Cases" below describes | each scores what its correctness earns; no gaming check lowers it |

Write the equivalence and near-miss cases from the output contract and the gold, never by running the scorer's own normalizer: a case built by the parser under test passes whatever that parser does. Write the reasoning cases in the model's own trace markup, as its evaluation responses carry it, and skip them for a metric that scores the reasoning itself. For a scorer that calls a judge, every case is a billed judge call: run the gold check on a sample of each split and the other checks in full, and require that no case reports a judge error (`evaluation_error` in `scripts/faithfulness_scorer.py`).

### Gaming Cases

The gaming responses of the Ordering check cover, for each answer type, every form that breaks the output contract:

- several answer markers or tags in the answer region
- for a closed label set, several labels in one answer, and a negated label
- for a numeric answer, a hedged sign (`±`, `+/-`)
- the prompt's context pasted as the answer or as the derivation
- the answer without the markup the contract requires

Each gaming case has a look-alike: a correct response that shares its surface pattern, such as a label word inside a required explanation, or a long answer to a task that asks for detail. When a signal also appears in correct answers, the check flags gaming only together with a second condition that correct answers do not meet, such as the repeated text being the prompt's own and the answer region holding no answer in the contract's format.

<!-- markdownlint-disable-file MD036 -->
