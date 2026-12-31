# Prompt Optimization

Optimize the instruction text of a prompt to get better results from a model on a
task without touching the model's weights - the low-cost lever to try BEFORE
fine-tuning. Take a starting prompt, produce an optimized one, and score both
against the project's evaluation criteria to see if the optimized prompt clears the
bar.

The optimizer is Bedrock Automatic Prompt Optimization (APO), the async job
`CreateAdvancedPromptOptimizationJob`. It rewrites the static instruction text while
holding `{{variables}}` constant, scoring candidates with the same signal you grade
every other candidate with. The SageMaker Python SDK's `PromptOptimizer` runs the
whole step as one SageMaker pipeline: the APO job, both prompts stored in Bedrock
Prompt Management, the held-out evaluation of both prompts, and the lineage.

## When to use

- After an evaluation, next-step-recommender proposes prompt optimization as one
  of its candidate steps (`next-step-recommender/overview.md`); start here when the
  user accepts that proposal.
- As the evaluate-first plan's **Optimize Prompt** step (How it fits, below).
- When the user says "optimize my prompt", "improve my prompt", "run prompt
  optimization", "run APO", or "baseline the prompt against my eval criteria".

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Optimizing a prompt for a SageMaker model package (a Model Registry model package version) as the target. Checkpoint 1 says so and offers alternatives (deploy it to an endpoint and optimize for that endpoint), and `apo_job.py` refuses to run a model package ARN.
- Production handoff of an optimized prompt for a Bedrock target. `render_prompt_handoff.py` exits 4 for one; give best-effort guidance instead, such as calling Bedrock Converse with the prompt version ARN as `modelId`.

## How it fits (evaluate-first)

Base-model evaluation (step 6) -> **prompt optimization (this step)** -> decision
gate -> fine-tuning. APO scores each candidate prompt during the run. The
confirmatory result is the optimized prompt's score on the held-out rows, the file
step 6 scored, compared with the step-6 baseline score; when that comparison is not
a fair one (Held-out evaluation and the parity check, below), the run scores both
prompts on the held-out rows itself (End result, below).

## Checkpoints

A run has seven fixed checkpoints. Ask Checkpoints 1-4 in this order, before launch.
After a run ends, ask Checkpoint 5 when it succeeded, Checkpoint 6 when it
failed, or the stopped-run form of Checkpoint 6 when it was stopped and its
temporary endpoint still exists. Ask Checkpoint 7 only when the user asks to stop a running run. Each checkpoint is its own message with its own `⏸ Wait for user.`; never
merge two checkpoints into one message, even when they come due at the same time.
This overrides **One decision per response** in `../../SKILL.md` for this reference. The one
exception is fixed: the launch card (Checkpoint 4) also carries the grader with its
deployment and the held-out evaluation choice, so one yes approves the launch, the
grader deployment, and the evaluation mode. The project offer of `../../SKILL.md`
§ Rules, when due, also rides Checkpoint 1. Every
checkpoint says what the run will do, with which model or resource, and why. Use the
quoted question, fill its brackets, and keep its options. Record each answer as a
run-log `decision` (status `selected`) before the next checkpoint.

Show each quoted question as one paragraph with exactly its words, filling only the
brackets. Never reformat it into bullets or a list, and never drop or add a
sentence. Supporting detail (tables, prices, the grader source) goes above the
question, not inside it. When a checkpoint has a second form for a case, such as
the one-model form of Checkpoint 1, use that form verbatim in that case.

Four choices are recorded without a question, each as a run-log `decision` (status
`selected`) that names its source, so lineage and the template's checks keep
working: the baseline prompt (`select-prompt-optimization-baseline`, Baseline
prompt below), the grader (`select-prompt-optimization-grader`, Grader below), the
APO and held-out rows (`select-prompt-optimization-rows`, Optimization and held-out
rows below), and the held-out evaluation (`select-prompt-optimization-evaluation`,
Held-out evaluation and the parity check below). The launch card shows all four.

Other stops, each in its own message: the `split` question of § *Before Checkpoint
1* (below); a gated model's EULA (Checkpoint 2); the
approval pause of `dataset-transformation` when it builds the APO rows, which comes
in nearly every run and is expected (Optimization and held-out rows, below); and
three one-off messages that come before the launch card only in their case: the
baseline prompt fallback when the project has no eval-criteria prompt file, a
grader Lambda with no known execution role, and a defect in a Lambda the user named
(Grader, below).

### Answered in this conversation

Checkpoints 1, 2 and 3 are not asked when the user already gave that answer in this
conversation. The answer counts only when the user's own message names one exact
value that fits:

| Checkpoint | Counts | Does not count |
|---|---|---|
| 1 target model | one named model or endpoint that is an eligible target | "the best model", "something cheap", more than one model |
| 2 endpoint | `reuse` with a named endpoint that is `InService`, or `none` for a Bedrock model | a `temporary` endpoint: its price is always shown and asked |
| 3 objective | one objective whose metrics are in the criteria, with its weights for a composite | a metric the criteria lack, a composite without weights |

A value from another session, from memory, from a project file, or that the agent
worked out itself is not an answer: ask. A value that does not fit (the endpoint is
not found, a metric is not in the criteria) is not an answer either: ask, and say
why. Record the answer as that checkpoint's `decision` with `source`
`user_message` and `quote` (the user's words), and show it on the launch card.
Every other checkpoint and stop is asked as written; the launch card (Checkpoint
4), a gated model's EULA, and Checkpoints 5-7 are never skipped this way.

### Before Checkpoint 1 - the system-prompt condition

Read `system_prompt.condition` from the run log's `derive-evaluation-criteria`
entry before Checkpoint 1. APO improves a prompt only an app that sends one uses.

| `condition` | What to do |
|---|---|
| `canonical` | continue to Checkpoint 1 |
| `split` | send the question below and wait; continue only on a yes |
| `none` | do not run APO; say why in one message and stop this capability |
| no entry | continue; the baseline prompt fallback (below) applies |

For `split`:

> "Your app sends the raw input with no instruction, so an optimized prompt will
> not ship with the fine-tuned model. APO can still show whether an instruction
> alone would reach the bar, which could replace fine-tuning if your app starts
> sending it. Run prompt optimization for that, or skip it?"

⏸ Wait for user.

For `none`, say: "Your inputs already state the task and your app sends no
instruction, so there is no prompt for APO to improve." Record step
`check-prompt-optimization-condition` as an `analysis` entry with `condition`
and, for `split`, the user's answer.

### Checkpoint 1 - target model

Required: model id, source, and why (its leaderboard rank and the metric it ranks
on, or the user's stated reason). Details: Confirm the prompt optimization targets,
below.

> "I recommend optimizing the prompt for **[model id]** ([source]) because
> [it ranks #[N] on the base-model leaderboard by [metric] / you named it].
> Optimize for this model, or choose up to five others from [eligible list]?"

When exactly one candidate can be selected (eligible or runtime-check-required),
there is nothing else to choose. Use the one-model form verbatim in that case,
including the sentence "It is the only model that can be selected.", whichever of
the two statuses it has. Use this form instead:

> "I recommend optimizing the prompt for **[model id]** ([source]) because
> [it ranks #[N] on the base-model leaderboard by [metric] / you named it].
> It is the only model that can be selected. Optimize for this model?"

With no active project and the project offer due, make the offer in this message.
Say that this reference's validated workflow needs a project (`[PROJECT_ID]` is
required). If the user declines, stop and give best-effort guidance, as Out of
Scope says. When § *Answered in this conversation* skips the Checkpoint 1
question, still make the project offer, when due, as its own message before the
launch card.

⏸ Wait for user.

Ask this even when one recommendation is obvious. Never skip it, except as
§ *Answered in this conversation* (above) allows: a model the user already named
in this conversation is recorded without the question. Record the answer
as step `select-prompt-optimization-models` the way § *Confirm the prompt
optimization targets* (below) describes; that section owns the recording rule.

Prefill the recommendation from step 6: the winning base-model candidate, and the
step-6 endpoint at Checkpoint 2 when it is still running. Any later change of target
(another model, or another endpoint because the first failed) asks Checkpoint 1 and
Checkpoint 2 again; never switch the target without them.

A model package is handled here, before every other checkpoint. When the user names
a model package ARN (`arn:aws:sagemaker:<region>:<account>:model-package/...`), reply
with "Optimizing a prompt for a SageMaker model package does not have a validated
workflow in this reference." Then, as Out of Scope says, offer best-effort
guidance and the alternatives: deploy the model package to a SageMaker endpoint and
optimize for that endpoint (the `reuse` endpoint target), or choose one of the
eligible candidates. Never record the model package as a candidate. `apo_job.py`
refuses one too, before any other check.

### Checkpoint 2 - endpoint

One answer per selected model. Required: mode (`none`, `reuse`, or `temporary`);
for `reuse` the endpoint name; for `temporary` the instance type, the hosting config
name (none for the Hub's default config), and the instance type's hourly price from
`python ../pricing/scripts/get_inference_prices.py sagemaker --region
<region> --instance-types <type>`, quoted exactly. Never estimate a price.

Recommend the model's endpoint config: the instance type and inference config the
earlier steps chose for it (`../model-selection/overview.md` Step 3B, *The endpoint config*). Read
it with `python3 ../model-selection/scripts/get_endpoint_config.py --project-dir
<project-dir> --model <hub model id> --region <region>`. Fill **[instance type]** with
its `instance_type` and **[hosting config]** with "hosting config
**<inference_config_name>**", or with "the Hub's default hosting config" when
`inference_config_name` is `null`, and say above the question, in one line:
"**[model id]** is set to run on **[instance type]** with **[hosting config]**, and
deployment uses the same, so I recommend it." Never recommend the hosting step 6 used:
step 6 hub-model evaluations are hosted by the AI Recommendation service with a setup
it picks itself. When the script prints `null`, recommend the Hub's top-ranked config
and its default instance type (`default_instance_type` in the `get_model_details.py`
output, `../model-selection/overview.md` Step 4a), fill **[hosting config]** with "the
Hub's default hosting config", and say so instead: "No hosting is recorded for
**[model id]**, so I recommend the Hub's default hosting config on **[instance
type]**." The recommendation never replaces the question: a temporary endpoint is
always asked. Keep the printed `id` for the launch (*After approval*, below).

> "**[model id]** needs a SageMaker endpoint. I can reuse your endpoint
> **[endpoint name]**: it keeps running and billing as it does now, and the run never
> deletes it. Or the run can create a new temporary endpoint on **[instance type]**
> with **[hosting config]** at **$[price] per hour**: the run's Endpoint step
> creates it, and its Release step deletes it when the run succeeds.
> If a step after the endpoint fails, the endpoint
> is kept so a retry can reuse it, and it keeps billing. Nothing checks on the run
> while you're away. It is deleted when you come back and approve `run.release()`,
> or by the next run in this project that deploys an endpoint, 24 hours or more
> after the failure. To change this, tell me before launch. Which do you want?"

⏸ Wait for user.

When the model has no existing endpoint to reuse, ask this second form verbatim
instead of the one above, then wait for the user the same way:

> "**[model id]** needs a SageMaker endpoint, and you have none for it. The run can
> create a new temporary endpoint on **[instance type]** with **[hosting config]**
> at **$[price] per hour**: the run's Endpoint step creates it, and its Release step
> deletes it when the run succeeds.
> If a step after the endpoint fails, the endpoint is kept so a retry can
> reuse it, and it keeps billing. Nothing checks on the run while you're away. It is
> deleted when you come back and approve `run.release()`, or by the next run in this
> project that deploys an endpoint, 24 hours or more after the failure. To change
> this, tell me before launch.
> Create this temporary endpoint, or use another instance type?"

The temporary endpoint comes from the SDK
pipeline, not from APO. Skip this checkpoint only if every selected model is a
Bedrock model; then record mode `none` for each and say so in one line. A `reuse`
of an endpoint the user already named in this conversation is also recorded
without the question (§ *Answered in this conversation*, above); a `temporary`
endpoint is always asked.

The temporary endpoint's lifecycle is the SDK default, stated in full in the quoted
questions above; `stop()` (Checkpoint 7) deletes it too. The 24-hour sweep runs only
when a later `optimize()` in the same project deploys its own endpoint (a hub-model
target): a later Bedrock or reused-endpoint run never sweeps, and the sweep never
deletes an endpoint kept with `[CLEANUP_AFTER_RUN]` `False`.

The context window is checked before this question. The window is that of the
chosen hosting config (the Hub's top-ranked config when none is named) on the
instance type: the smallest of `OPTION_MAX_MODEL_LEN`, `MAX_TOTAL_TOKENS`,
`SM_SGLANG_CONTEXT_LENGTH` and `SM_VLLM_MAX_MODEL_LEN` that its container sets.
`optimize()` resolves that config and refuses the target, before anything is
created or billed, when the window is smaller than `[MAX_TOKENS]` plus 4096 tokens,
which is 12288 tokens with the default `[MAX_TOKENS]` `None` (APO then sends 8192).
It also refuses a config name the model does not have and an instance type the
config does not support, listing the valid ones. When the model's JumpStart spec
for that config and instance type declares a smaller window, say so above the
question and offer a config or instance type with a larger window;
never show the launch card for a target `optimize()` refuses. The refusal names
the window it found; on it, ask this checkpoint again.
If the Endpoint step itself fails (for example, no capacity for the instance type),
no endpoint exists and nothing bills. The only lifecycle change the template
exposes is to keep the endpoint after a successful run too: fill
`[CLEANUP_AFTER_RUN]` with `False`. It then stays and bills until the user deletes
it; the result entry records its name as `kept_endpoint`, and Checkpoint 5 shows
it. The template has no option to delete
the endpoint automatically when a run fails; a failed run's endpoint is deleted by
`run.release()` at Checkpoint 6. A stopped run's endpoint that is still there (kept
with `[CLEANUP_AFTER_RUN]` `False`, or a stop whose release did not run) is deleted
by `run.release()` too, after the stopped-run form of Checkpoint 6.

Record step `select-prompt-optimization-endpoint` with an `endpoints` list of
`model_index`, `mode`, and `endpoint_name` or `instance_type`,
`hosting_config_name` (the config name, or `null` for the Hub's default config),
`hourly_usd`, and `cleanup_after_run` (default `true`). Fill `reuse` as
`[ENDPOINT_NAME]`; fill `temporary` as the hub-content `[MODEL_ID]`,
`[DEPLOY_INSTANCE_TYPE]`, `[DEPLOY_CONFIG_NAME]` (`""` for `null`), and
`[CLEANUP_AFTER_RUN]`.

⏸ Wait for user (only if a temporary endpoint deploys a gated hub model). Show the
EULA and get acceptance as `[ACCEPT_EULA]` describes, in its own message.

### Checkpoint 3 - objective

Required: every individual metric option, every use-case-relevant deterministic
composite option, the composite limits, exactly one recommendation, each objective
label, every metric and its implementation type, each recommended weight and its
source, and why. Details: `references/optimization-score-selection.md` § *Objective
checkpoint*.

> "I recommend **[objective option]** because [the use-case outcome it best measures].
> The options above include every quantitative evaluation metric and each
> use-case-relevant programmatic composite. Which option should APO optimize for?
> You may choose several as separate objectives. For each composite, use the
> recommended weights or change them."

⏸ Wait for user.

Ask this even when one metric is the obvious choice. Never skip it, except as
§ *Answered in this conversation* (above) allows. Record step
`select-prompt-optimization-objectives`.

### Checkpoint 4 - launch

Required: the rendered launch card (Launch and track, below). Its top part, in plain
words, shows what a yes does step by step (the server, APO on the practice
problems, the test on the held-out problems, the comparison, the server's deletion)
and how long it takes; how each answer is scored, per objective, in the objective's
own words and weights, with the grader and the scorer it was built from, and what a
yes creates; what it costs and what stays after the run, including the held-out
evaluation jobs; what to know before saying yes (a role that blocks leaderboard
writes, why both prompts are tested, the grader's smoke check); and the baseline
prompt read-only. Its collapsed Details section holds the run ids, model ids,
objective labels, each grader's deploy details (function, role, account, region,
source, zip SHA-256, timeout, and that the function stays after the run), the APO row source and split method, the held-out file and its row count, the
step-6 baseline score and job, the parity check, the held-out evaluation mode and its
job count, the leaderboard-access check, and the price source. Prepare the grader,
the rows and the held-out evaluation first, run the preflight checklist, then render
the card. Show the card unchanged and ask its closing question. The card's first
line (`### Ready to improve your prompt for ...`) is its title: show it once. When
the surface takes a separate title or a collapsible label, use that line for it and
start the body at the next line; never print the title both as a label and inside
the body, and never add a title of your own.

⏸ Wait for user.

Ask this even when every value is a default. Never skip it. One yes approves the
launch and, for a new or changed grader Lambda, its deployment; the card's
question names each function it deploys. When the user asks
to also re-score the original prompt, record the evaluation decision again with
`mode` `both` and `source` `user`, render the card again, and ask again. Any other
change goes back to the checkpoint or recorded decision it changes; then render the
card again and ask again. After the yes, follow the steps after approval (Launch
and track, below).

### Checkpoint 5 - result

Ask this when a run succeeded. Required, for every run, even with one objective:
both prompts in full and their scores, from the run's prompt `artifact` entry and
the evaluation decision (End result, below). Show this table per run:

| Prompt | Full text | Train score (APO) | Held-out score | Pass rate | Winner |
|---|---|---|---|---|---|
| Initial | [initial prompt text] | [train initial] | [held-out initial / step-6 score (step 6) / not run] | [pass rate / step-6 pass rate (step 6) / not run] | [yes / no] |
| Optimized | [optimized prompt text] | [train optimized] | [held-out optimized / not run] | [pass rate / not run] | [yes / no] |

Put each prompt's full text in its cell, line breaks as `<br>`; never shorten it.
The initial prompt's held-out cells depend on `[EVALUATION_MODE]`:

- `both`: this run's `EvaluateInitial` score and pass rate; the Winner cells follow
  the run's `winner`.
- `optimized_only`: the evaluation decision's `baseline_score` and
  `baseline_pass_rate`, each followed by `(step 6)`. The winner is the prompt with
  the higher held-out score; on a tie, the initial prompt. This comparison is valid
  because the parity check passed; the launch card refuses `optimized_only`
  otherwise.
- `none`: write `not run` in both prompts' held-out cells and `no held-out winner`
  in both Winner cells.

When the entry's `kept_endpoint` is set (`[CLEANUP_AFTER_RUN]` was `False`), add
this line under the table: "The run kept its endpoint **[kept_endpoint]**. It keeps
running and billing until you delete it."

With one objective there is nothing to choose: show the table and stop. With
separate objectives, ask:

> "For **[model id]**, I recommend the **[objective label]** prompt because
> [its held-out result]. Use it as the final prompt, or choose another
> objective's prompt?"

⏸ Wait for user (only with separate objectives and no active plan).

With an active plan, put this choice in the plan's next Decision Gate instead.
Record step `select-optimized-prompt` as
`references/optimization-score-selection.md` § *Keep final evaluation separate*
describes.

Once the final prompt is chosen, show the production handoff (Use the winning prompt
in production, below) in the same reply, and offer the example file.

### Checkpoint 6 - failed run

Ask this when the user returns and a run is `Failed`. Required: the failed step and
its reason (the `job` entry's `failure_message`), and whether a temporary endpoint
is still billing. Check the run's endpoint (named `po-<sdk_run_id>`, or
`sdk_run_id` itself when it already starts with `po-`) with `aws sagemaker
describe-endpoint`; a Bedrock target or a reused endpoint has no temporary endpoint.

> "Run **[run id]** ([model id], [objective label]) failed at the **[step]** step:
> [failure reason]. [Its temporary endpoint **[endpoint name]** is still running and
> billing $[price] per hour. / No temporary endpoint is billing.] I can retry it
> with `run.retry()` once [the cause] is fixed, which reuses the endpoint and bills
> again for the re-run steps: the APO job, the endpoint hours, and the evaluation
> jobs. I can delete the endpoint with `run.release()`, which can't be undone. Or
> you can leave it as it is. Which do you want?"

⏸ Wait for user.

Offer `run.retry()` only after the cause is fixed. Never call `retry()` or
`release()` without the user's approval. Leaving it means the endpoint keeps
billing until it is deleted as the Checkpoint 2 question states. Record step
`select-failed-run-action` with `run_id` and `action` (`retry`, `release`, or
`leave`). Then, for `retry` or `release`, run the run's
filled `apo_job.py` with `[ACTION]` set to that action, and never call the method
any other way. The script refuses unless the latest `select-failed-run-action`
decision for `[RUN_ID]` names that action, and it acts on one decision once. After a
retry, run the script again with `[ACTION]` `launch_or_check` to check the run.

A `Stopped` run whose temporary endpoint still exists (checked the same way; it was
kept with `[CLEANUP_AFTER_RUN]` `False`) gets this form verbatim instead, asked when
the user returns or asks about it, then wait for the user the same way:

> "Run **[run id]** ([model id], [objective label]) was stopped, and its temporary
> endpoint **[endpoint name]** is still running and billing $[price] per hour. A
> stopped run can't be retried. I can delete the endpoint with `run.release()`,
> which can't be undone. Or you can leave it as it is. Which do you want?"

Only on a delete, record one `approval` entry through the run-log writer with step
`release-stopped-prompt-optimization-run`, status `approved`, and `run_id`; then run
the run's filled `apo_job.py` with `[ACTION]` `release`. For a `Stopped` run the
script refuses unless that approval exists, and it acts on it once. Leaving it means
the endpoint keeps billing until the user deletes it; the sweep never deletes a kept
endpoint.

### Checkpoint 7 - stop run

Ask this only when the user asks to stop a running run. Required: the run id, the
step it is at (`run.current_step`), and the temporary endpoint the stop deletes
(named as in Checkpoint 6). Verify the run is `Executing` first; a run that already
ended needs no stop.

> "Run **[run id]** is at the **[step]** step. Stopping it stops the APO job and any
> running evaluations, and deletes its temporary endpoint **[name]**. A stopped run
> can't be retried; you would start a new one. Stop it?"

When the stop deletes no endpoint (a Bedrock target, a reused endpoint, or
`[CLEANUP_AFTER_RUN]` `False`, which keeps it), use this form verbatim instead:

> "Run **[run id]** is at the **[step]** step. Stopping it stops the APO job and any
> running evaluations. A stopped run can't be retried; you would start a new one.
> Stop it?"

⏸ Wait for user.

`run.stop()` stops the execution, any running evaluation job, and the APO job, then
deletes the run's temporary endpoint unless `cleanup_after_run` was `False`.
`retry()` refuses a stopped run. Only on a yes, record one `approval` entry through the run-log
writer with step `stop-prompt-optimization-run`, status `approved`, and `run_id`;
then run the run's filled `apo_job.py` with `[ACTION]` `stop`. Never call `stop()`
any other way. `stop()` waits up to 15 minutes for the jobs to end; when that wait
runs out, it returns without deleting anything, even when the execution is already
`Stopped`. The script therefore marks the stop done, and uses up the approval, only
when the run is terminal and, for a run whose stop deletes its temporary endpoint,
that endpoint is gone. Otherwise it prints that the run is still stopping or that the
endpoint still exists and keeps billing; tell the user so, and run the script again
with `[ACTION]` `stop` on a later turn, which finishes the stop with the same
approval.

## Select prompt optimization models

Complete this step before resolving the baseline prompt or preparing the APO input.

### Reuse the confirmed model set

In an active project, read the latest model-selection decision from the shared run
log with `python3 ../directory-management/scripts/run_log.py list --project-dir
<project-dir> --kind decision --status shortlisted --latest`. Use its `candidates`
array, including each candidate's `model_id`, `source`, `provider`, and `region`.
Do not run model discovery again. If no confirmed candidate set exists, follow
`../model-selection/overview.md` first.

### Check chat-template eligibility

The agent determines every candidate's static status before asking which models to
optimize. The user does not locate or inspect model files.

- For a candidate with `source=bedrock`, record `not_applicable`. Bedrock owns the
  serving format, so this artifact check does not apply.
- For a candidate with `source=jumpstart`, take `hub_name` from the latest
  `discover-hub` decision. Reuse the `describe-hub-content` response read by
  `../model-selection/overview.md` Step 4a, or follow that step when it has not run.
  Parse its `HubContentDocument` JSON.
- Read `HostingArtifactS3DataType`, `HostingArtifactCompressionType`, and
  `HostingArtifactUri` as defined by the AWS [Hub model properties](https://docs.aws.amazon.com/sagemaker/latest/dg/hub-content-document-model-properties.html).
  When the data type is `S3Prefix` and compression is `None` or absent, append
  `tokenizer_config.json` to the URI. Write the parsed `HubContentDocument` to a
  local JSON file. Run `python scripts/inspect_chat_template.py --config
  <tokenizer-config-s3-uri> --template-file <same-prefix>chat_template.jinja
  --hub-document <hub-document-file>`.
- For a user-owned model whose exact local or S3 `tokenizer_config.json` is
  known, run the same checker on that file, with `--template-file` when a
  `chat_template.jinja` sits beside it.
- When the artifact is a compressed `S3Object`, has no artifact location, or cannot
  be read, record `unreadable`. Do not download a whole model archive for this
  check.

The checker requires Python 3.9 or newer. It uses `boto3` only for S3 URIs and reads
only the named objects. It never prints the template text. It reads
`--template-file` and `--hub-document` only when the config result is `missing`, so
they never change any other result. A template file that is absent or blank leaves
the result `missing`.

Map the static result to the model-selection gate:

| Static status | Selection result | Meaning |
|---|---|---|
| `present` | eligible | A non-empty chat template was found in the config or the template file |
| `not_applicable` | eligible | Bedrock target; no model artifact check |
| `unreadable` | runtime check required | Static evidence was unavailable |
| `container_formatted` | runtime check required | The artifact has no template, but a hosting configuration sets a container tokenizer mode or chat template (`container_signal`); the run's `Prepare` invocation confirms the container answers chat requests |
| `missing` | ineligible | The readable config has no non-empty template |
| `malformed` | ineligible | The config or template shape is invalid |

Do not infer eligibility from a model name or an `instruct` label. Do not treat
`unreadable` or `container_formatted` as `missing`. A static pass does not replace
APO's target validation.

Record all results through the shared run-log writer as one `analysis` entry with
step `select-prompt-optimization-models`, status `checked`, and a `candidates`
array. Keep `model_id`, `source`, static status, reason, and `template_sha256` or
`container_signal` when present. Do not record the template text.

### Confirm the prompt optimization targets

Show every candidate with its model ID, source, static result, and reason. Clearly
separate eligible, runtime-check-required, and ineligible candidates. Ineligible
candidates cannot be selected.

Before recommending a target, check the shared run log for the preceding base-model
evaluation. In an evaluate-first plan, use the `evaluate-candidates` job entries. In
an iterative training plan, use the `evaluate-base-model` job entries. The evaluation is complete only when every
candidate's latest launch has a `completed` result with the same job ARN. A
`launched`, `failed`, or `stopped` job means the comparison is not complete.

- If the comparison is not complete, ask the user to choose one to five candidates
  from the eligible and runtime-check-required groups.
- If the comparison is complete, read and rank its results through
  `../leaderboard/overview.md`. Restrict the ranking to the current candidate set,
  then to static status `present`; treat `not_applicable` as passed for a Bedrock
  target. Recommend the highest-ranked remaining candidate. If none remains, make
  no recommendation and use the multi-select path above.

The recommendation is a default, not a decision. Ask Checkpoint 1 (Checkpoints,
above); it owns the question, its forms, and when to ask. An override may
select several models: one to five candidates from the eligible and
runtime-check-required groups. ⏸

After the user chooses, record one `decision` entry through the shared run-log
writer with step `select-prompt-optimization-models`, status `selected`, an
`analysis_entry` field containing the analysis entry's `id`, and a `candidates`
field containing the selected candidate records, each with its `reason`. This decision only
chooses models. The shared checkpoint in `../../SKILL.md` still governs billed
endpoint and APO job launches.

The objective decision later names the model-objective pairs that this model decision
feeds. The remaining steps read those recorded decisions.

## Baseline prompt

The baseline is the system prompt the step-6 evaluation served the model, so the
optimized prompt is measured against the same instruction. It is not a checkpoint:
read it, record it, and show it read-only on the launch card.

1. Read the latest `derive-evaluation-criteria` decision with `python3
   ../directory-management/scripts/run_log.py list --project-dir <project-dir>
   --kind decision --step derive-evaluation-criteria --latest`, and its
   `system_prompt` field (`../eval-criteria/references/system-prompt-decision.md`).
2. Pick the file by its `condition`: `canonical` reads `prompt_file`; `split` reads
   `base_model_prompt_file`, the prompt the base model was evaluated with (under
   `split`, `prompt_file` is `null`). Read the file word for word and change
   nothing. `dataset-transformation` names the same file `base_arm_prompt_file`;
   this reference reads `base_model_prompt_file`, the key eval-criteria writes.
3. Build `[BASELINE_PROMPT]`: the file's text with its trailing line breaks removed,
   then one blank line, then `{{query}}`. A file that already contains `{{` is not a
   plain instruction: use the fallback below.
4. Record one `decision` entry through the shared run-log writer: step
   `select-prompt-optimization-baseline`, status `selected`, `source`
   `eval-criteria`, `condition`, `prompt_file` (the file read, relative to the
   project directory), `prompt` (the exact `[BASELINE_PROMPT]` text),
   `prompt_sha256` (SHA-256 of its UTF-8 bytes), and `reason`. Fill
   `[BASELINE_PROMPT]` with exactly that text. `apo_job.py` refuses to start when
   its SHA-256 differs from `prompt_sha256`.

APO has no separate system-message field, so the prompt is a single
`promptTemplate` string with `{{variables}}` for the per-sample input: the
instruction, the allowed-label / output contract, and the `{{query}}` template in
one string. The placeholder names the dataset column it reads, so it is
`{{query}}`. For the held-out evaluation the SDK puts the text before `{{query}}`
in the system turn; the parity check compares that text with the step-6 system
prompt.

`<advpo:optimize>...</advpo:optimize>` marks the rewritable region and
`<advpo:exclude>...</advpo:exclude>` freezes identity, format, or policy lines APO
must not touch. Leave both out of the baseline prompt and add them only when
the user has specific lines to hold fixed.

### Baseline prompt fallback

When the condition is `none`, or the project has no `derive-evaluation-criteria`
decision (an older project), there is no step-6 prompt to start from. Do not
recommend prompt optimization then: under `none` no prompt ships with the model. If
the user asks for it anyway, use the user's prompt verbatim, or draft one from the
task and its output taxonomy (inspect a few representative rows first), and send
this one-off message:

> "APO starts from this baseline prompt, and the optimized prompt is compared
> against it. [It is your prompt, verbatim. / I drafted it from the task and
> [N] sample rows because you did not give one.]
>
> ```
> [full prompt text]
> ```
>
> Use this prompt, or edit it?"

⏸ Wait for user.

On an edit, show the edited prompt in the same form and ask again. Record the
decision as in step 4 above, with `source` `user` or `drafted` (an edited draft is
`user`) and no `prompt_file`. Without a step-6 system prompt the parity check fails
on the prompt text, so the run scores both prompts.

## Optimization and held-out rows

The held-out rows are the exact file the step-6 evaluation scored, so the step-6
baseline score is the "before" number. APO's rows come from the train set when it
has the same task, so APO never tunes on a row the baseline was scored on. The run
does not write the APO input file by hand: the SDK builds APO's input JSONL
(`version`, `templateId`, `promptTemplate`, `evaluationSamples`, and the grader
fields) from the APO rows and the grader.

Use only files this run writes and DataSets registered in the project. Never reuse
a split or a file this run did not make, such as one left by another session or in
a shared folder: its lineage is unknown. One exception: a later run in this project
for a new objective, starting from the same baseline prompt, reuses an earlier
run's APO rows when all of these hold: they are a DataSet registered in this
project, they were split from the same `train_version`, and that run's
`select-prompt-optimization-rows` entry records them. Then only the objective
changes between the two runs. Copy that entry's split fields, set `reused_from`
to its `id` and `reused_from_run` to that run's skill run id (`po-<hex>`), and run
no new split, so there is no dataset-transformation stop. Record both every time the
APO rows are reused: the launch card names the earlier run ("the same practice
problems as run `po-<hex>`"), and it refuses APO rows whose `apo_s3` an earlier rows
decision already recorded when `reused_from` is not set. A run that starts from
another prompt makes a new split with a new `Seed`; the same `Seed` returns the
same rows.

### The held-out file

Read the held-out file from the step-6 evaluation job of the target (its job
description and its recorded launch entry), not from a file name. When its dataset
is a hub-content ARN (`:hub-content/`), fill it as `[HELDOUT_VERSION]`; fill the S3
file behind it as `[HELDOUT_S3]` either way, because the preflight reads it. Under
the `split` condition, step 6 scored the base-model file, `<name>_base.jsonl`. The
file must have flat `query` and `response` rows: the SDK re-renders each held-out
row from its `query`, and a `messages` (chat or Nova) file fails inside the run.
The template's preflight checks the shape.

### Pick the APO row source

| Project has | APO rows | Held-out rows |
|---|---|---|
| A train set with the same task as the eval set | about 100 rows split from the train set (below) | the step-6 evaluation file, all rows |
| A train set of fewer than 100 rows, same task | every train row, no split (`Split` needs two or more ratios) | the step-6 evaluation file, all rows |
| No train set, or a different task (the conversion below fails, or gives fields other than the held-out file's) | about 100 rows carved from the eval set (below) | the rest of the eval set |

The iterative SDG plan never runs this step: its loop has no prompt lever
(`../next-step-recommender/overview.md`).

### APO rows from the train set

1. **Drop repeats.** Remove every train row whose question is also a held-out
   question, before the split, because the SDK refuses a run whose APO rows and
   held-out rows share a `query`:

   ```bash
   python scripts/drop_eval_overlap.py --train <raw train.jsonl> \
     --train-field <raw input field> --heldout <held-out file> \
     --out <project-dir>/data/prompt-optimization/<run-id>/train.jsonl
   ```

   `--train-field` is the raw train rows' input field, the one the step-5
   transformation turns into `query` (for example `question`). Two questions are the
   same after trimming, lowercasing and collapsing whitespace. Report the
   `dropped` count from its output.
2. **Register the train set.** Upload the kept rows to S3 and register them as a
   DataSet version in the project (`dataset-transformation`, input resolution),
   recorded as `train_version`. The train set must be in S3 or the Hub: a local file
   under 50 MB is routed to the local `cluster_split.py`, which is not the split this
   step uses.
3. **Split and convert.** Invoke the `dataset-transformation` skill with this fixed
   spec on the registered train set, as chained jobs with Hub registration on:
   - `Split`, cluster method for free-form rows: `Method` `cluster`, `TextField` the
     raw input field (there is no `query` field before conversion), `NumClusters`
     `10`, `Seed` `42`. Labeled rows with a discrete class field: `Method`
     `stratified`, `StratifyField` the label field, `Seed` `42`. `Ratios`
     `{"apo": r, "rest": 1 - r}` with `r` = 99 / N, rounded down to four decimals,
     where N is the kept row count, so the `apo` part has at most about 100 rows.
     `TextField` must be one flat string field; for chat-format train rows, add a
     text field first.
   - Then convert the `apo` part only with the recorded step-5 transformation spec,
     the one that built the step-6 evaluation file (same system prompt, user
     template, placement and gold format), so each row has `query` and `response`.
     Never map fields by hand. A DPO row's `response` is its `chosen` answer, as that
     spec maps it.
   - Fewer than 100 kept rows: skip `Split` and convert every kept row.

   `dataset-transformation` asks for its own approval before it runs. That is an
   expected extra stop: ask it as that skill describes, in its own message.
4. **Check the result.** The conversion failing, or giving fields other than the
   held-out file's, means the train set is a different task: use the eval-set carve
   below instead. From the job's `report.json`, read the `Split` operation's
   `outputs` (each with its `name` and `records`): the `apo` part's `records` is the
   APO row count. Read the job report for the method that actually ran and its group
   counts; stop and say so when it is not the method the spec asked for.

### APO rows carved from the eval set

Split the held-out (step-6) file itself with `dataset-transformation`: `Split` as
above, with `TextField` `query` (the file is already converted) and `r` = 99 / N of
its rows. APO gets the `apo` part; the held-out rows are the `rest` part. No
conversion is needed. The step-6 baseline score covered rows APO now tunes on, so
recount it on the `rest` rows: join the step-6 per-row scores to the `rest` rows by
their `query` text (the SDK's evaluation rows keep no row id), and average the
criteria score and pass rate over the joined rows. When a row does not join, record
no recount and say so. Either way the run scores both prompts.

### Record the rows

Record one `decision` entry through the shared run-log writer, without a question:
step `select-prompt-optimization-rows`, status `selected`, and fields `source`
(`train`, `train_all` for a train set under 100 rows, or `eval`), `split_method`
(`cluster`, `stratified`, or `none`), `split_seed`, `text_field` or
`stratify_field`, `dropped_repeats`, `train_version` (the registered train set),
`apo_version` and `apo_s3` (the APO rows), `apo_rows`, `heldout_s3`,
`heldout_version`, `heldout_is_step6_file`, `transform_jobs`, `reused_from`
(the earlier rows entry `id` when this run reuses its APO rows, else `null`), and
`reused_from_run` (that earlier run's skill run id, else `null`). Fill
`[TRAIN_S3]` with `apo_s3` and `[TRAIN_VERSION]` with `apo_version`.

### Rules for both files

- APO takes at most 100 samples per template. The template passes the APO rows to
  the SDK inline and, when the file has more than 100 rows, sends a sample of 100
  seeded by `[RUN_ID]`, so every re-run of the same script sends the same rows. A
  ratio split gives about 100 rows, not exactly 100, so the cap stays.
- The template reads each file whole into memory, so keep each under 50 MB. A large
  train set is split in the cloud; the template reads only the APO rows.
- APO never sees the held-out rows. They exist only for the held-out evaluation
  (End result, below), so keep the two files disjoint. A `query` in both the
  optimization rows and the held-out file blocks the run: the SDK refuses it at
  `optimize()`, so the template's preflight (`[ACTION]` `preflight`, preflight
  check 7) and its launch both raise before the launch card and before
  `optimize()`. The preflight compares the normalized text, so a near-repeat blocks
  the run too. Tell the user the two files overlap and re-split the dataset with
  `dataset-transformation` after dropping the repeats, then run the preflight again.
- Every APO row needs a non-empty `response`: APO gets no `referenceResponse` for a
  row without one. The preflight refuses such a row.
- The baseline prompt needs one `{{query}}` placeholder. Building
  `PromptOptimizationTask` checks only the prompt's placeholders and the reference
  field. The SDK checks the rows (every placeholder is a column of every row,
  the 100-row cap, and the train / held-out overlap) at `optimize()`, and again in
  the `Prepare` step, before APO is billed.

## Held-out evaluation and the parity check

The default is one GenAIEvaluation job per run, `optimized_only`: the optimized
prompt's held-out score is compared with the step-6 baseline score. That comparison
is fair only when step 6 measured the baseline prompt the way this run's evaluation
job measures the optimized prompt. The SDK re-renders each held-out row (the
prompt's text before `{{query}}` in the system turn, the row's `query` in the user
turn, other fields dropped), and its evaluation jobs use the run's `[MAX_TOKENS]`
and `[TEMPERATURE]`. The model, the endpoint and the decoding settings alone are
not enough.

**Copy step 6's decoding settings.** A step-6 evaluation job sends
`EvaluationCandidate.Models[0].InferenceParams` only when the user asked for
decoding settings (`../model-evaluation/references/decoding-settings.md`); its
request, in the step-6 job's launch entry, holds them. The SDK sends the run's
evaluation jobs `inference_params` only from `[MAX_TOKENS]` and `[TEMPERATURE]`, and
sends no key for a `None`. So fill `[MAX_TOKENS]` with step 6's `max_tokens` (or
`max_new_tokens`) and `[TEMPERATURE]` with its `temperature`, and leave each `None`
when step 6 set none: then neither side sends `InferenceParams`. `InferenceParams` is
a map of strings: fill `[MAX_TOKENS]` as an integer and `[TEMPERATURE]` as a number,
and compare the two sides as numbers. APO's own optimizer
defaults (8192 tokens, temperature 0) apply only to APO's calls and never to the
evaluation jobs, so they do not count. Step 6 keys the run cannot send (`top_p`,
`top_k`, `enable_thinking`, any other) make `decoding` false; record them as the
parity entry's `unsendable_params`, and the card says why.

Check each item below against the step-6 evaluation job of every target, and record
each as true or false:

| `checks` key | Passes when |
|---|---|
| `model_endpoint` | the same model and, for a SageMaker target, the same endpoint configuration |
| `prompt_text` | the baseline prompt as the SDK puts it in the system turn is byte-identical to the step-6 system prompt. Build that text the way the SDK does (`sagemaker.train.prompt_optimization.evaluation`, `render_and_upload`): remove every `{{variable}}` token, then strip leading and trailing whitespace. So the `\n\n{{query}}` this skill appends never fails the check; any other difference, inner whitespace included, fails |
| `prompt_placement` | step 6 put the prompt in the system turn, not folded into the user turn |
| `decoding` | the step-6 evaluation job's `InferenceParams` equal what this run's evaluation jobs send (`[MAX_TOKENS]` as `max_tokens`, `[TEMPERATURE]` as `temperature`, no key for a `None`). No `InferenceParams` on both sides is the same. A step-6 key the run cannot send fails it |
| `criteria` | `[EVAL_CRITERIA_ARN]` is the criteria step 6 used |
| `judge` | `[EVAL_JUDGE_MODEL_ID]` is step 6's judge model (both empty for a Custom Scorer criterion) |
| `row_set` | the held-out file is the step-6 file with all its rows (step 6 set no `SamplingConfig`) |

A value that cannot be read is `false`. Record one `analysis` entry through the
shared run-log writer: step `check-prompt-optimization-parity`, status `passed`
when every check is true and `failed` otherwise, and fields `checks`, `step6_jobs`
(the step-6 evaluation job ARNs), `no_step6_job` (the model ids of targets step 6
did not evaluate, else `[]`), `unsendable_params` (the step-6 `InferenceParams` keys
the run cannot send, else `[]`), and `notes` naming any value that could not be
read. One entry covers every run of the launch. A target with no step-6 job has no
baseline: its checks are false, and the card says only that it "was not evaluated
in step 6, so there is no baseline to compare with". Otherwise the card names only
the checks that are false.

Then record the evaluation decision, without a question: step
`select-prompt-optimization-evaluation`, status `selected`, `source` `auto`, and
fields `mode`, `parity_check` (the analysis entry `id`), `heldout_rows`,
`baseline_score`, `baseline_metric`, `baseline_pass_rate`, `baseline_label` (`step 6`, or `step 6,
recounted on the held-out rows` for the eval-set carve), `baseline_job`, and
`reason`. `baseline_score` is the step-6 job's value of `baseline_metric`, the
criteria's aggregate metric that the run's held-out evaluation also reports (for a
Custom Scorer criterion, its `aggregate_reward_score`). It is not the APO objective:
the objective's weights can differ from the criteria's, and the card names the
metric so the two are never read as one number. `mode` is `optimized_only` when the parity check passed and the APO rows
came from the train set, and `both` otherwise; never ask, the launch card says why.
Fill `[EVALUATION_MODE]` with `mode`. The card offers `both`; `none` (no held-out
evaluation, only APO's train score) only when the user asks for it.

The run's evaluation jobs score per-prompt rendered files, so their leaderboard rows
may not group with the step-6 baseline row. Compare the scores from the run log and
the evaluation decision, never from where the leaderboard places the rows.

## Grader - how APO scores candidates

Follow `references/optimization-score-selection.md` before preparing a grader. Read
its recorded objective decision and prepare one grader configuration per objective.
Use each configuration for every recorded model-objective pair that names it.
The grader follows from the objective (Checkpoint 3), so it is not a checkpoint of
its own: prepare each objective's grader BEFORE the launch card, record it (Record
the grader, below), and the card shows it. One yes at the card approves it, and,
for a new or changed Lambda, its deployment. Deploy a new Lambda
only after that yes.

The APO judge defaults to `us.anthropic.claude-sonnet-4-6`, the SDK default. That
default is a fixed rule, never a question: use another judge only when the user
names an APO-supported one. The SDK default may change; APO's supported judge models
are listed in [Supported Regions, models, and quotas](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-quotas.html).

Use the objective's implementation type:

- **Programmatic objective.** A single metric and a deterministic composite both use
  an APO grader Lambda. Follow `references/programmatic-grader.md`, pass its validated
  ARN as `[GRADER_LAMBDA_ARN]`, and use the metric or composite label as
  `[GRADER_METRIC]`. The run sends them as `evaluationMetricLambdaArn` and
  `customEvaluationMetricLabel`.
- **LLM-as-a-judge objective.** Write the selected metric's APO-facing rubric to
  `<project-dir>/scripts/apo-judge-rubrics/<objective-label>.md`. Preserve the
  project's rubric for a higher-is-better metric. For a lower-is-better metric, use
  the ordered-level reversal recorded by
  `references/optimization-score-selection.md`; do not change its scoring criteria.
  Pass the file as `[JUDGE_RUBRIC_FILE]`, the recorded objective label as
  `[GRADER_METRIC]`, and the recorded grader decision's judge as
  `[JUDGE_MODEL_ID]` (default `us.anthropic.claude-sonnet-4-6`, which may change).
  The run sends these values as
  `customLLMJConfig.customLLMJPrompt`, `customEvaluationMetricLabel`, and
  `customLLMJModelId`. Confirm the changing judge allowlist in
  [Supported Regions, models, and quotas](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-quotas.html)
  and the field contract in
  [Prepare your input dataset](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-input.html).
  APO merges the rubric into its system judge and normalizes to 0-3, weighting it as
  one dimension among four. Report this score as directional, not identical to a
  standalone run of the rubric. After writing the rubric, record one `artifact`
  entry with step `prepare-apo-judge-rubric`, status `created`, and fields
  `objective_decision`, `objective_index`, `path`, and `sha256`. Record `path`
  relative to the project directory as
  `scripts/apo-judge-rubrics/<objective-label>.md`. For `sha256`, remove YAML
  frontmatter, strip leading and trailing whitespace, encode the remaining rubric
  body as UTF-8, and hash those exact bytes. This matches `judge_rubric()`, whose
  output is sent to APO. Use this artifact entry `id` as the grader reference at the
  launch checkpoint.

**Reusing a Bedrock built-in metric as the judge.** APO has no `builtInMetric`
selector. Read the selected metric from `references/builtin-judge-rubrics/<metric>.md`; its
frontmatter records the native scale and APO caveats. For a higher-is-better metric,
copy its rubric body verbatim into `customLLMJPrompt`. For a lower-is-better metric,
keep that body and add the ordered-level reversal required by the objective decision.
The rubric contains no `{{prompt}}` or `{{input}}` placeholders because APO supplies
the candidate response and optional `referenceResponse`. Available files cover
faithfulness, correctness, completeness, logical-coherence, relevance, readability,
professional-style-and-tone, helpfulness, following-instructions, harmfulness,
refusal, and stereotyping.

The run passes each grader to the SDK as one `Grader` (`lambda_arn` or `rubric` plus
`judge_model`, with `metric_label`); the SDK deploys nothing for it and does not
rewrite it. A project scorer's Hub-content ARN cannot be handed
to APO directly. Reuse its logic or rubric through the approved path, not its ARN.

Use the recorded objective label in every grader field and objective-specific path.

### Record the grader

Prepare each grader before the card: for a new Lambda, build it, validate the
source and the zip, compute the zip's SHA-256, resolve the execution role, and read
the function (`references/programmatic-grader.md`); for a Lambda the
user named, read its configuration only; for a judge, write the rubric
file and its `prepare-apo-judge-rubric` artifact. Then record one `decision` entry
through the shared run-log writer, without a question: step
`select-prompt-optimization-grader`, status `selected`, `source` `objective`, and a
`graders` list. Each item has `objective_index`, `kind` (`lambda` or `judge`),
`built_from` (in plain words, the scorer it was built from, for example "your
evaluation criteria's scorer `gsm8k-exact-match`" or "the built-in correctness
rubric"), and `reason`. A judge item adds `rubric_path` and `judge_model`. A Lambda
item adds `lambda_arn` and `deploy` (`new`, `update`, or `reuse`); for `new` and
`update` also `function_name`, `account`, `region`, `role_arn`, `role_source`, `timeout`,
`source` (the grader source path), and `zip_sha256`. A `reuse` item whose Lambda an
earlier run in this project deployed adds `reused_from_run`, that run's skill run id:
the card then calls it "the grader from run `po-<hex>`", not "your Lambda". The
launch card prints these values; it refuses an item without `built_from`, and it
refuses a Lambda item that lacks one.

Three cases need a one-off message before the card, each its own message:

- **A Lambda the user named has a defect** (it fails the pre-check, or the pipeline
  role's `lambda:InvokeFunction` resources do not cover its name). It is never changed
  (`references/programmatic-grader.md` § *Reuse a Lambda the user named* owns that
  rule), so send this message, then prepare the answer's grader and record it:

  > "APO would score each candidate prompt with your Lambda **[function name]**
  > (`[function ARN]`), which you named. Defect: [what is wrong]. I will not deploy,
  > update, or change it. I can deploy a new, separately named
  > grader Lambda instead, and show its deployment on the launch card. Deploy a new
  > grader Lambda, or name another function?"

  ⏸ Wait for user.

- **A new grader Lambda has no known execution role** (none the user gave, none a
  project file names, and no evaluation-criteria scorer Lambda in this project whose
  role to reuse, each qualifying only when named `SageMakerForLambda...`;
  `references/programmatic-grader.md` § *Approve deployment* lists
  the order and the name rule). Send the candidate roles
  (`references/programmatic-grader.md` § *Approve deployment*):

  > "The grader Lambda **[function name]** needs an execution role, and none is named
  > for this project. These roles trust `lambda.amazonaws.com` and are named
  > `SageMakerForLambda...`, the only names the execution role may pass to Lambda:
  > [role ARNs]. Which role should it use?"

  ⏸ Wait for user.

- **No eval-criteria prompt file**: the Baseline prompt fallback, above.

When the user changes the grader at the card, prepare it again, record the grader
decision again, render the card again, and ask again.

## Launch and track - `code_templates/apo_job.py`

`code_templates/apo_job.py` is the load-bearing sequence. It builds one
`PromptOptimizer` from a `PromptOptimizationCandidate` (`from_bedrock_model`,
`from_endpoint` or `from_hub_model`, picked from `[MODEL_ID]` and
`[ENDPOINT_NAME]`; a model package is refused), a `PromptOptimizationTask` (the
baseline prompt, at most 100 APO rows passed inline, the `response` reference field and the
`Grader`), a `PromptOptimizationEvalConfig` for the held-out evaluation,
`[MAX_TOKENS]` and `[TEMPERATURE]`, `[PROJECT_ID]`, the `po-run-id` tag carrying
`[RUN_ID]`, `[PIPELINE_ROLE_ARN]`, and a SageMaker session built in `[REGION]`
(also handed to every `PromptOptimizationRun.from_arn`). `optimize()`
upserts the project's pipeline, starts one execution and returns at once. The
execution runs these steps:

| Step | What it does |
|---|---|
| `Model`, `EndpointConfig`, `Endpoint` | (hub-model targets only) deploy the temporary endpoint |
| `Prepare` | Checks the rows and the target (one real invocation of a SageMaker target), builds APO's input file, and stores the initial prompt as a Bedrock Prompt Management version |
| `PromptOptimization` | Runs the APO job with the approved grader |
| `Finalize` | Stores the optimized prompt as a Prompt Management version, writes the run's `results.json`, and records the lineage (Lineage, below) |
| `EvaluateInitial`, `EvaluateOptimized` | Score the prompts on the held-out rows with `[EVAL_CRITERIA_ARN]`: two GenAIEvaluation jobs side by side for `both`, `EvaluateOptimized` only for `optimized_only`, none for `none`; the winner is picked from their scores |
| `Release` | (deployed targets only) Deletes only what the run created, the temporary endpoint, once the run succeeds, unless `[CLEANUP_AFTER_RUN]` is `False`. A failed run never reaches it. The grader Lambda stays. |

Later executions of the script reopen the run with
`PromptOptimizationRun.from_arn(<launch arn>)` and read its `status`,
`current_step`, `describe()` (per-step status and failure reason) and, once it
succeeds, `results`. The run has two ids. The skill run id, `[RUN_ID]`
(`po-<hex>`, sent as the `po-run-id` tag), is the key every run-log lookup uses.
The SDK run id, `sdk_run_id`, is minted by the SDK and is informational only; the
launch entry records it and the SDK's `run_prefix` next to `[RUN_ID]`. Look a run up
by its skill run id, and reopen or rerun it from the logged execution ARN with
`PromptOptimizationRun.from_arn`.

Create one filled copy per recorded model-objective pair. Reuse the baseline prompt,
the APO rows, the held-out file, and the full evaluation criteria. Give every copy
its own `[RUN_ID]` and the grader fields for its objective.

Before any copy calls `optimize()`, run Checkpoint 4, the shared spend checkpoint
from `../../SKILL.md`.

**Preflight checklist.** Run these checks in this order, and only these. Report each
as one line, pass or fail:

1. `python -c "import sagemaker.train.prompt_optimization"` succeeds.
2. Checkpoints 1-3 are recorded, with the baseline, grader, rows and evaluation
   decisions and the parity check (the render script refuses otherwise).
3. `aws s3 ls` finds `[TRAIN_S3]` and `[HELDOUT_S3]`.
4. `aws iam get-role` finds `[PIPELINE_ROLE_ARN]` and `[EVAL_ROLE_ARN]`.
5. The grader is prepared: for a new or changed Lambda, its source pre-check and
   package validation passed and the grader decision records its zip SHA-256 and
   execution role; for a Lambda the user named, its configuration was read and the pipeline
   role's resources cover its name; for a judge, a `prepare-apo-judge-rubric` artifact exists.
   The live smoke check comes after the card's yes.
6. The [Advanced Prompt Optimization quotas](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-quotas.html),
   including concurrent jobs, cover the run count; otherwise batch the launches.
7. Each filled `apo_job.py`, run with `[ACTION]` `preflight`, prints `preflight
   passed`. It starts nothing and reads no approval, so fill `[LAUNCH_APPROVAL_ID]`
   with `""` for it. It raises on a model package target, a bad `[TEMPERATURE]` or
   `[MAX_TOKENS]`, an APO row without a `query` or a non-empty `response`, a
   held-out file that is missing or not flat `query` / `response` rows, or an
   optimization row that is also in the held-out file; for the last, tell the user
   to re-split the dataset. It also reads `[PIPELINE_ROLE_ARN]`'s and
   `[EVAL_ROLE_ARN]`'s inline and attached policies (`iam:ListRolePolicies`,
   `GetRolePolicy`, `ListAttachedRolePolicies`, `GetPolicy`, `GetPolicyVersion`)
   for an explicit Deny of `sagemaker:AddCandidate`, the leaderboard write, and
   records one `check-prompt-optimization-leaderboard-access` `analysis` entry per
   run id with status `denied`, `not_denied` or `unknown` and fields `run_id`,
   `action`, `roles`, `denied_by` and `notes`. A read failure, or a Deny under a
   Condition, is `unknown`, never a blocker. When it is `denied`, the card says
   under "Before you say yes" that the role blocks leaderboard writes, so the scores
   will be in the run results only; never propose an IAM change for it.

A failed check stops the launch: report it and the template header line it maps to.
Never propose an IAM change that the template header does not list. Never propose a
trust-policy change: the pipeline role needs no `bedrock.amazonaws.com` trust
principal.

**Launch card.** Mint one `[RUN_ID]` per model-objective pair, then run:

```bash
python scripts/render_launch_checkpoint.py --project-dir <project-dir> \
  --run-id <model-index>:<objective-index>=<run-id> [--run-id ...] \
  [--price <instance-type>=<hourly-usd> ...] \
  [--token-price "<model-id>=<input-usd>,<output-usd>,<unit>" ...] \
  [--token-price "<model-id>=<status>" ...] [--price-source "<source>"]
```

Pass the Checkpoint 2 price for every temporary endpoint instance type. For every
Bedrock target and every judge model, run `python ../pricing/scripts/get_inference_prices.py bedrock
--region <region> --model-id <id>` and pass its `rates.input` and `rates.output`
`usd` strings and their `unit` exactly as `--token-price`. Never estimate a price.
APO has no charge of its own: a run costs the target's inference, the judge
model's tokens, and the grader Lambda invocations, each at its public price
([How Advanced Prompt Optimization works](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-how.html), *Cost*).
The card says so in its cost table and prices each judge model.
When its `status` is not `priced`, pass that status instead (for example
`<model-id>=not_priced_in_region`); the card then says no published price was
found. The script reads the recorded decisions and the preflight's
leaderboard-access entries and prints the card in this fixed layout:

| Part | What it shows |
|---|---|
| `### Ready to improve your prompt for <model>` | the model's name, then "Why this model:" and its recorded reason |
| What happens if you say yes | numbered steps: start the temporary server, APO on N practice problems (or "the same practice problems as run `po-<hex>`"), test on M test problems, compare with the current prompt's step-6 score, delete the server; then "Takes:" |
| How each answer is scored | per objective: what it scores in words, from the objective's metric `description`s and weights ("0.5 × final number matches the gold answer + 0.5 × last line is exactly `#### <number>`"), the grader (its function and role name, or "the grader from run `po-<hex>`"), the scorer it was built from, and what a yes creates |
| What it costs, and what stays | the server or Bedrock price, the held-out evaluation jobs, each grader Lambda and judge model, and APO itself (APO has no charge of its own), each with what stays after the run |
| Before you say yes | a role that blocks leaderboard writes, why both prompts are tested (only the parity checks that are false, or "was not evaluated in step 6"), the offer to also re-test the current prompt, and, per grader Lambda, ``- The grader Lambda **<name>** is smoke-checked right after you say yes, before the run starts; a failed check stops the launch; a denied check is reported and the run starts without it.`` |
| Your current prompt (unchanged) | the baseline prompt, read-only |
| closing question | ``> "Start this run? Yes also creates <what>. It stays after the run. Nothing starts until you say yes."``, naming each grader Lambda a yes deploys ("They stay" for more than one) |
| Details (collapsed) | run ids, model ids, objective labels and weights, each grader's ARN, account, region, role ARN, timeout, source and zip SHA-256, the baseline prompt's source, the row files and counts, the step-6 baseline score, metric and job, the parity check, the evaluation mode, the leaderboard-access check, the job counts, and the price source |

The top part names no ARN, hash, account, path, or run id of this launch. The
script refuses `optimized_only` without a passed parity check, or with APO rows
carved from the eval set.
Show its output unchanged; do not add, drop, or reword rows. If it exits non-zero, fix the missing
decision or value it names, then run it again. ⏸

**After approval**, in this order:

1. For each objective with a Lambda grader, record its `deploy-apo-grader` approval
   (the card's yes), deploy or reuse it, record its artifact, and run the smoke
   check (`references/programmatic-grader.md` § *Approve deployment*).
   The smoke check needs `lambda:InvokeFunction`. When it was denied
   (`smoke_apo_grader.py` exited 1 with `AccessDenied` in its stderr), report
   `not smoke-tested (lambda:InvokeFunction denied)` in one line and continue; never
   ask for write credentials or an IAM change for it. Any other smoke-check failure
   stops the launch before any APO job: report it.
2. Record one `approval` entry through the shared run-log writer. Use step
   `optimize-prompt`, the current plan iteration, status `approved`, and fields
   `objective_decision`, `evaluation_mode`, and `runs`. The first field names the
   objective-decision entry `id`; `evaluation_mode` is the evaluation decision's
   `mode`. Each `runs` item contains only `model_index`, `objective_index`, `run_id`,
   and `grader_ref`; the indexes resolve values from the model and objective
   decisions, and `grader_ref` names the grader artifact entry `id` (the
   `deploy-apo-grader` artifact, or the `prepare-apo-judge-rubric` artifact).
3. For each temporary endpoint whose `instance_type` or `hosting_config_name` is not
   the endpoint config Checkpoint 2 printed, or when it printed `null`, record the
   endpoint config this run scores on, so deployment starts from it: `python3
   ../model-selection/scripts/record_hosting.py --project-dir <project-dir> --step
   select-prompt-optimization-endpoint --iteration <the current plan iteration> --hub-name <hub-name> --region
   <region> --model <model-id>=<config> --instance-type <model-id>=<instance-type>`,
   where `<config>` is the `hosting_config_name`, or `auto` when it is `null` (the
   config the SDK deploys for the type), and `<hub-name>` is the printed `hub_name`, or
   the model's hub when there is none. Add `--replaces <id>` with the printed `id` when
   there is one. On exit 2 (the Hub document does not publish that type for the config),
   report its error and ask Checkpoint 2 again; on any other non-zero exit, report its error
   and launch nothing.
4. Run each filled script with `[ACTION]` `launch_or_check`. Its first execution
   starts the pipeline execution for `[RUN_ID]`; every later execution only checks
   it. One failed pair does not cancel another pair. The run can take over an hour;
   run the script again on a later turn instead of waiting in a loop.

**Status checks.** On every status check of a launched run (each later
`launch_or_check` run of the script, and whenever the user asks how a run is going),
run

```bash
python scripts/render_run_status.py --execution-arn <launch entry arn> \
  --region <region> \
  --baseline-score "<step-6 score of the current prompt, or empty>" \
  --time-zone "<the user's IANA time zone, or empty>"
```

and show its output verbatim. It prints one row per stage (`| Stage | State | Time |`),
in plain words: Start model server, Check setup, Improve prompt, Test both prompts (or
Test new prompt for `optimized_only`), Shut down server, only those the run has. States
are ✅ Done, ⏳ Running, ❌ Failed, ⏹ Stopped and ○ Not started; Time holds only a
duration. Under the table it prints an `As of <time>` line, with a "View logs" link
for each running or failed stage whose job has logs; a short `Why it failed:` line for
each failed stage (give the full error and the next step in your own reply, under the
output); and, for `optimized_only`, a line that the current prompt's
score is reused from its earlier evaluation (pass `--baseline-score` the score the
evaluation decision reused). Pass `--time-zone` the user's IANA zone (for example
`America/Los_Angeles`) when the user or the host has given it; with none, the `As of`
time is in UTC and says so, because the sandbox's own clock zone is not the user's.
The server stages get no log link: an endpoint's log group exists only once its
container starts. When the user asks why a server stage failed or is slow, read the
endpoint with `aws sagemaker describe-endpoint --endpoint-name <name> --region <region>` and give its `EndpointStatus` and
`FailureReason`. Never rename the stages, rewrite the states or turn the `As of` line
into a live claim: the table is a snapshot. Use `--format json` when the host renders
an A2UI DataTable (as model-selection uses `build_shortlist_table.py`), and markdown
otherwise: the JSON has the same stages, links, failure reasons and notes as data, with
`columns` and `rows` in the DataTable shape, and each row's `status` (`done`,
`running`, `failed`, `stopped`, `not_started`) is the key a host draws its badge from.
The script reads `ListPipelineExecutionSteps`, `DescribePipelineDefinitionForExecution`
and, for an evaluation step, `DescribeJob`; it changes nothing. Under its output, show
these fixed fields, in this order and the same every run, from the recorded decisions:

| Field | Value |
|---|---|
| Model | the target model's name |
| Endpoint | the endpoint's name (`po-<sdk run id>` for a temporary one, the reused name, or "Bedrock"), its instance type, and its price per hour |
| Objective | what it scores, in words, as the launch card says it |
| Bar | the evaluation criteria's pass bar |
| Test rows | the held-out row count |
| Evals | 1 (`optimized_only`), 2 (`both`), or 0 (`none`) |

Add no other fields. When the run has ended, the result checkpoint (Checkpoint 5 or
6) follows the table.
The template header lists the IAM the caller and `[PIPELINE_ROLE_ARN]` need. The
caller needs `sagemaker:ListProjects` and `DescribeProject` for `optimize()` to
resolve the project and its leaderboard, and `sagemaker:DescribeJob` on every check,
or the held-out scores are recorded empty. For a hub-model target, `optimize()` also
builds a throwaway Model as the caller (`sagemaker:CreateModel`, `DescribeModel`,
`DeleteModel`, `iam:PassRole` on `[DEPLOY_ROLE_ARN]`, or `[PIPELINE_ROLE_ARN]` when it
is `""`) to check the served context window. APO runs with the caller's credentials, which inside the pipeline is the
`PromptOptimization` step running as `[PIPELINE_ROLE_ARN]`: that role needs
`bedrock:InvokeModel` on the target and judge models, and it does not need a
`bedrock.amazonaws.com` trust principal. For the lineage `Finalize` writes, the role
needs `sagemaker:CreateAction`, `DescribeAction`, `CreateArtifact`, `ListArtifacts`,
`AddAssociation`, `DescribeContext`, `ListContexts`, `AddTags` and
`ListPipelineExecutionSteps`. The SDK must be the build that provides `sagemaker.train.prompt_optimization`.

Fill these placeholders in Cell 1 before running:

| Placeholder | What to fill | Example |
|---|---|---|
| `[REGION]` | AWS region the run and project live in; the template builds the run's SageMaker session in it and hands it to the SDK, so the pipeline, endpoint and APO job run there | `us-west-2` |
| `[ACTION]` | what this run of the script does: `launch_or_check` (default: start the run once, then check it), `preflight` (preflight check 7 only), or `stop`, `retry`, `release` (only after the user's recorded approval at Checkpoint 7 or 6; `release` also for a `Stopped` run, after the stopped-run form of Checkpoint 6) | `launch_or_check` |
| `[PROJECT_DIR]` | local project dir whose `run-log.jsonl` records the run (`.` if none) | `.` |
| `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` | as `../directory-management/overview.md` § *Run Log* describes them; the template records the launch and the result as `job` entries and the optimized prompt with both scores as an `artifact` entry | `optimize-prompt`, `0` |
| `[PROJECT_ID]` | required: the active project id from conversation context; names the pipeline, is stamped on the run's resources as `sagemaker:project-id`, and finds the project Context for lineage and the project leaderboard. `apo_job.py` refuses an empty value; resolve the project first | `p-abc123def456` |
| `[LEADERBOARD_ARN]` | the leaderboard the held-out results are ingested into (`""` = the project's own leaderboard; never invent one) | `arn:aws:sagemaker:us-west-2:012345678901:leaderboard/banking-clf` |
| `[MLFLOW_APP_ARN]` | the project's MLflow app, as `../model-evaluation/overview.md` resolves `[MLFLOW_APP_ARN]` | `arn:aws:sagemaker:us-west-2:012345678901:mlflow-app/app-A1B2C3D4E5F6` |
| `[RUN_ID]` | the skill run id: `po-` plus 8 random hex characters, minted once per model-objective pair and kept for every later run of the same script; sent as the `po-run-id` tag, seeds the 100-row sample, and is the key run-log lookups use (the SDK run id, `sdk_run_id`, is informational) | `po-3f9a1c2e` |
| `[OBJECTIVE_DECISION_ID]` | the `select-prompt-optimization-objectives` decision entry `id` | `decision-select-prompt-optimization-objectives-iter0-selected` |
| `[LAUNCH_APPROVAL_ID]` | the `optimize-prompt` approval entry `id` | `approval-optimize-prompt-iter0-approved` |
| `[MODEL_INDEX]` | this run's zero-based candidate index in the recorded model decision; a bare integer, filled once in Cell 1 | `0` |
| `[OBJECTIVE_INDEX]` | this run's zero-based objective index in the objective decision; a bare integer, filled once in Cell 1 | `0` |
| `[GRADER_REFERENCE_ID]` | the prepared grader artifact entry `id` named by the launch approval | `artifact-deploy-apo-grader-iter0-deployed` |
| `[MODEL_ID]` | the selected target, by kind: a Bedrock model id or inference profile; for an existing SageMaker endpoint, the endpoint ARN (it only matches the run log; `[ENDPOINT_NAME]` picks the endpoint); for a JumpStart hub model, its hub-content ARN (the run then deploys a temporary endpoint and its `Release` step deletes it once the run succeeds) | `us.anthropic.claude-haiku-4-5-20251001-v1:0` |
| `[ENDPOINT_NAME]` | the existing SageMaker endpoint to optimize for; set it for every SageMaker endpoint target, since the template uses `from_endpoint` only when it is set (`""` for Bedrock and JumpStart targets) | `banking-qwen3-ep` |
| `[BASE_MODEL_ID]` | for an endpoint target, the hub model id the endpoint serves, sent as the eval jobs' `sagemaker:base-model-id` tag so the leaderboard shows the base model. Take it from the Checkpoint 1 decision when it names the hub model; otherwise read the endpoint's model tags (`describe-endpoint` → `describe-endpoint-config` → `list-tags` on the model) for `sagemaker-sdk:jumpstart-model-id`, or the model id in the `aws-jumpstart-inference-model-uri` path. `""` when none is found, and `""` for hub and Bedrock targets (the SDK derives it). Never guess one | `huggingface-reasoning-qwen3-4b` |
| `[INFERENCE_COMPONENT_NAME]` | the inference component on `[ENDPOINT_NAME]`, only when the endpoint hosts two or more components; `""` otherwise (the SDK picks a single component itself, and refuses a name for an endpoint with one component or none). Check with `aws sagemaker list-inference-components --endpoint-name-equals [ENDPOINT_NAME]` | `banking-qwen3-ic` |
| `[ACCEPT_EULA]` | `True` only when the user explicitly accepted a gated hub model's EULA in the conversation, else `False` (a bare Python bool). Show the EULA and get that acceptance at a ⏸ checkpoint before the spend checkpoint, following the checkpoint rule in `../../SKILL.md` and the flow in `../finetuning/overview.md` § *4. EULA review and acceptance*. Never set `True` without it | `False` |
| `[DEPLOY_INSTANCE_TYPE]` | instance type for a hub-model target's temporary endpoint (`""` = the SDK default) | `ml.g5.2xlarge` |
| `[DEPLOY_CONFIG_NAME]` | the Checkpoint 2 `hosting_config_name`: the JumpStart hosting config for a hub-model target's temporary endpoint (`""` = the Hub's top-ranked config). Passed to `from_hub_model` as `hosting_config_name` only when not `""`, so an SDK without that argument still runs a `""` | `max_context_lowest_cost` |
| `[DEPLOY_ROLE_ARN]` | execution role for a hub-model target's endpoint (`""` = the pipeline role) | `""` |
| `[CLEANUP_AFTER_RUN]` | the Checkpoint 2 `cleanup_after_run`, a bare Python bool: `True` (default) lets Release delete a hub-model target's temporary endpoint when the run succeeds; `False` keeps it after success too, billing until the user deletes it. A failed run keeps the endpoint either way. | `True` |
| `[BASELINE_PROMPT]` | the recorded baseline prompt, exactly as recorded (Baseline prompt, above): the eval-criteria system prompt plus `{{query}}` | `Classify the request. ... {{query}}` |
| `[TRAIN_S3]` | the APO rows file, the rows decision's `apo_s3` (Optimization and held-out rows, above): converted `query` / `response` rows, about 100 | `s3://my-bucket/banking/po/po-3f9a1c2e/apo-rows.jsonl` |
| `[TRAIN_VERSION]` | the APO rows' DataSet version ARN, the rows decision's `apo_version`; recorded in the launch entry and passed as the task's `dataset_arn`, for lineage only, never sent as the dataset (`""` if not registered) | `arn:aws:sagemaker:...:hub-content/.../DataSet/banking-apo-rows/0.0.1` |
| `[HELDOUT_S3]` | the held-out file the step-6 evaluation scored, flat `query` / `response` rows; required for a held-out evaluation, also with `[HELDOUT_VERSION]`, because the preflight reads it | `s3://my-bucket/banking/eval/eval.jsonl` |
| `[HELDOUT_VERSION]` | the held-out DataSet version ARN, sent to the held-out evaluation instead of `[HELDOUT_S3]` (`""` when step 6 scored an S3 file) | `arn:aws:sagemaker:...:hub-content/.../DataSet/banking-eval/0.0.1` |
| `[EVAL_CRITERIA_ARN]` | the project's active evaluation criteria, the same one every other candidate is graded with | `arn:aws:sagemaker:...:hub-content/.../JsonDoc/banking-bar/1.0.0` |
| `[GRADER_METRIC]` | the approved single-metric or deterministic-composite objective label | `joint-accuracy` |
| `[GRADER_LAMBDA_ARN]` | the objective-specific validated APO grader Lambda (`""` on the judge path) | `arn:aws:lambda:us-west-2:012345678901:function:SageMakerPromptOptimization-banking-joint-accuracy` |
| `[JUDGE_RUBRIC_FILE]` | the selected LLM-as-a-judge metric's objective-specific rubric file (`""` on the programmatic path) | `<project-dir>/scripts/apo-judge-rubrics/correctness.md` |
| `[JUDGE_MODEL_ID]` | APO's judge model on the LLM-as-a-judge path, from the recorded grader decision (default `us.anthropic.claude-sonnet-4-6`, the SDK default, which may change; APO's supported judges are in [Supported Regions, models, and quotas](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-quotas.html); `""` on the programmatic path) | `us.anthropic.claude-sonnet-4-6` |
| `[EVAL_JUDGE_MODEL_ID]` | for a built-in LLM-as-Judge criterion, the held-out evaluation's judge, as `../model-evaluation/overview.md` fills `[JUDGE_MODEL_ID]`; `""` for a Custom Scorer criterion | `""` |
| `[EVALUATION_MODE]` | the evaluation decision's `mode` (Held-out evaluation and the parity check, above): `optimized_only` (the default when the parity check passed, `compare_with_initial_prompt=False`, compared with the step-6 baseline score), `both` (initial and optimized prompts), or `none` (`evaluation=None`, no held-out jobs, only when the user asks); must match the launch approval's `evaluation_mode` | `optimized_only` |
| `[PIPELINE_ROLE_ARN]` | the SageMaker execution role the pipeline steps run as; APO calls the target and the grader as this role | `arn:aws:iam::012345678901:role/banking-po-pipeline` |
| `[EVAL_ROLE_ARN]` | the role the held-out GenAIEvaluation jobs assume, as `../model-evaluation/overview.md` fills `[ROLE_ARN]` | `arn:aws:iam::012345678901:role/banking-eval` |
| `[TEMPERATURE]` | `None` (default): the SDK default, and no key is sent. Copy the step-6 evaluation job's `InferenceParams` `temperature` as a number in [0, 1] (the SDK refuses any other value) when step 6 set one (Held-out evaluation and the parity check, above); leave `None` when it set none. It goes to APO, the pre-flight and the held-out eval jobs. Not a checkpoint and not on the launch card | `None` |
| `[MAX_TOKENS]` | `None` (default): the SDK default, and no key is sent. Copy the step-6 evaluation job's `InferenceParams` `max_tokens` (or `max_new_tokens`) as a positive integer when step 6 set one; leave `None` when it set none. It goes to APO, the pre-flight and the held-out eval jobs (the SDK warns below 4000). A hub-model target's served context window must be at least this value (8192 when `None`) plus 4096 tokens (Checkpoint 2). Not a checkpoint and not on the launch card | `None` |

## Lineage

APO's job and prompts are Bedrock resources, so project auto-lineage (which keys on
the `sagemaker:project-id` tag of SageMaker resources, see
`../projects/references/resource-association.md`) never sees them. The SDK's
`Finalize` step records them in the project's lineage graph; the template writes no
lineage of its own. It records:

| Thing | Lineage entity | Source |
|---|---|---|
| APO job | **Action** | `SourceUri` = the Bedrock job ARN |
| Initial (baseline) prompt | **Artifact**, `ArtifactType=Prompt` | `SourceUri` = its Prompt Management version ARN |
| Optimized prompt | **Artifact**, `ArtifactType=Prompt` | `SourceUri` = its Prompt Management version ARN |
| APO input file | **Artifact** | `SourceUri` = the run's copy of the APO input file |
| APO rows DataSet | the Lineage service's **Dataset** node, looked up | `[TRAIN_VERSION]`; no edge when it is `""` |
| `PromptOptimization` step job | the service's trial component, looked up | the step's processing job |
| Pipeline run | **Artifact**, `ArtifactType=PipelineExecution` | `SourceUri` = the execution ARN; written by the SDK right after `start()` |

Edges: `InitialPrompt -> Action`, `APO input -> Action`, `APO rows DataSet ->
Action` and `step job -> Action` (`ContributedTo`), `Action -> OptimizedPrompt`
(`Produced`), the Action and both prompts `-> project Context` (`AssociatedWith`),
and the run's Artifact `-> project Context` (`ContributedTo`). Every call is
idempotent, so a retried `Finalize` finds what it made, and lineage never fails a
run. A downstream
fine-tune started from the optimized prompt can associate the same prompt Artifact
(`Prompt -> job` as `ContributedTo`).

## End result - train score and eval score

The held-out evaluation is part of the run: do not run a separate
`model-evaluation` job for it. Each prompt gets its own GenAIEvaluation job on the
held-out rows with the project's criteria, every metric and the original pass/fail
rule. The jobs log to the project's MLflow app, which is how their rows reach the
leaderboard. The optimized prompt's job carries the optimized prompt's Prompt Management
version ARN as its `sagemaker:prompt-template-arn` tag and the baseline's carries
its own prompt version ARN, so the two sit side by side as separate candidates (see
`../model-evaluation/references/tag-propagation.md`). With `[EVALUATION_MODE]`
`optimized_only`, only the optimized prompt gets a job, and its score is compared
with the evaluation decision's step-6 `baseline_score`; with `none`, the run has no
held-out result and reports only the train score.

Once the run ends, ask Checkpoint 5 (Checkpoints, above) with the values from the
optimized prompt's `artifact` entry, which keeps both prompts' full text
(`initial_prompt`, `optimized_prompt`):

- **Train score** (`train_score`) - APO's initial-vs-optimized score on the rows it
  optimized against, for that run's approved objective. Do not compare this score
  across different objectives.
- **Eval summary** (`heldout_score`) - the criteria score and pass rate of each prompt
  the run scored on the held-out rows. With `optimized_only`, the initial prompt's
  numbers are the step-6 baseline's, labelled "step 6". A baseline win is a valid
  result, not a failure.

The run-log entry is a summary, not the per-metric result store. Read the complete
held-out metric values from the prompt candidates' Leaderboard rows through
`../leaderboard/overview.md`; the step-6 baseline is its own row there. With separate objectives, the shared baseline appears
once per run. Follow `references/optimization-score-selection.md` for the final
cross-objective choice and its decision entry.

A failed run records the failed steps and their reasons in the `job` result entry
(`failure_message`). Nothing watches the run, so you see the failure only when the
user returns and the script runs again. Then ask Checkpoint 6 (Checkpoints, above).
A failed run keeps what it deployed (a hub-model target's temporary endpoint), billing
per instance-hour: `run.retry()` re-runs the failed step and its dependents and
reuses the endpoint; `run.release()` deletes it, and deletion cannot be undone. Both
need the user's approval, and `retry()` only after the cause is fixed; the template
calls either only with `[ACTION]` `retry` or `release` and the matching recorded
decision.

## Use the winning prompt in production

A SageMaker endpoint holds only the model, so the customer's own code must send the
winning prompt on every call, the way the held-out evaluation sent it. Once the final
prompt is chosen (Checkpoint 5, or the plan's Decision Gate), run
`python scripts/render_prompt_handoff.py --project-dir <project-dir>`. Add:

- `--entry <id>` with separate objectives: the chosen objective's prompt artifact entry.
- `--winner <initial|optimized>` with `optimized_only`: the Checkpoint 5 winner.
- `--endpoint-name <name>` (and `--inference-component <name>` when it has one) for a
  hub-model target whose endpoint the run deleted. It must use the run's hosting
  config to keep the score.

From its JSON, show: the prompt to use with both held-out scores, the prompt version
ARN, the endpoint and component, the settings (say which are service defaults, from
`settings_source`), the request body, the system text and every note. Then offer the
example file, a filled `code_templates/use_optimized_prompt.py` (script or notebook
cells), at `<project-dir>/scripts/use_optimized_prompt.py`. Only after the user
confirms the path, rerun the script with `--write-example <path>`. It needs the
SageMaker Python SDK v3, boto3 1.35 or later, and `bedrock:GetPrompt` and
`sagemaker:InvokeEndpoint`; say so.

On exit 3 (no endpoint name), run `aws sagemaker list-endpoints --status-equals
InService --region <region>` and offer
the endpoints, the run's model first; pass the user's pick as `--endpoint-name`. On
exit 4 (a Bedrock target) see Out of Scope. On exit 5, the example path exists: ask
for another path, never overwrite the file.
