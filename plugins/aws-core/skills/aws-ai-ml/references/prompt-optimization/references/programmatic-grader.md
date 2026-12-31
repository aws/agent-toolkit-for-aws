# Programmatic APO grader

Use this path only after `references/optimization-score-selection.md` selects one
programmatic metric or a deterministic composite. The APO grader embeds only the
pure logic needed for that approved objective.

AWS documentation calls the deployed Lambda a Custom Lambda evaluator. This
reference uses three terms consistently:

- **project scorer**: the project's original scoring logic;
- **component metric**: one programmatic metric used by the objective;
- **APO grader**: the separate Lambda that embeds the approved objective for APO.

The APO grader must embed the required project scorer logic. It must not call another
Lambda.

Before generating or changing an APO grader, read the
[Custom Lambda evaluator requirements](https://docs.aws.amazon.com/bedrock/latest/userguide/advanced-prompt-optimization-evaluation.html#advanced-prompt-optimization-evaluation-lambda).
Treat that section and APO's validation response as authoritative.

## Build the APO grader

1. Take `<objective-label>` from the recorded objective decision. Write the filled
   `code_templates/apo_grader_lambda.py` template to
   `<project-dir>/scripts/apo-graders/<objective-label>/lambda_function.py`:
   - in script mode, write the file directly;
   - in notebook mode, emit and run a
     `%%writefile <project-dir>/scripts/apo-graders/<objective-label>/lambda_function.py`
     cell containing the filled template, so the user can edit it before validation.
2. For one metric, replace the marked `score_one` body with that metric's pure
   per-sample scoring logic.
3. For a deterministic composite:
   - add one named pure helper in the marked component-helper region for each metric;
   - make each helper return its approved higher-is-better normalized value;
   - call those helpers from `score_one` and pass their values and approved weights
     to `weighted_score` in the same order;
   - keep the weights as numeric literals in the generated source.
4. Check the objective's set-level aggregation. Keep the default `aggregate_scores`
   body only when it is the arithmetic mean of the returned per-sample scores.
   Otherwise replace its marked body with the exact approved aggregate. For a
   composite, calculate each component's set-level aggregate, apply that component's
   approved normalization, then pass the normalized aggregates and the same weights
   to `weighted_score`.
5. Keep every component and aggregate deterministic. They must not call a model,
   another Lambda, the network, a clock, or a random-number source.
6. Replace the `compute_score` docstring with the objective's meaning. For a
   composite, name every component, normalization, and weight.
7. Run the source, package, response, and score-meaning checks below.

The template owns `weighted_score`, the handler, both response modes, and zero-score
failure behavior. The project-specific edit owns the component helpers, `score_one`,
the metric docstring, and `aggregate_scores` when the objective is not the sample
mean. Do not change `_score_result`, `weighted_score`, or the handler.

## Required contract

The deployment zip contains only `lambda_function.py`. Configure its handler as
`lambda_function.lambda_handler`. The source must be UTF-8 Python no larger than
1 MiB. Set the Lambda timeout to no more than 900 seconds.

The grader defines `compute_score(preds, golds, **kwargs)`. APO passes only
`preds` and `golds` positionally. Any additional positional or keyword-only
parameter must have a default; any additional required parameter fails the
pre-check.

The public APO contract invokes the handler with predictions and optional
references:

`{"preds":["output"],"golds":["reference"]}`

The template treats a missing `mode` as `batch`. It also accepts the APO worker's extended batch context:

`{"mode":"batch","preds":["output"],"golds":["reference"],"kwargs":{"context":{"prompts":["prompt"]}}}`

Batch mode returns the approved objective's set-level aggregate and one score per
prediction:

`{"score":0.5,"scores":[0.5]}`

`score` is not always the arithmetic mean. It must use the same aggregation as
the approved single metric or deterministic composite. `scores` contains the
matching per-sample objective values.

APO can also request per-sample fallback with the same fields:

`{"mode":"per_sample","preds":["output"],"golds":["reference"],"kwargs":{"context":{"prompts":["prompt"]}}}`

The response is one object per prediction:

`[{"score":0.5}]`

If the dataset omits `referenceResponse`, `golds` can be absent or empty. Keep
`golds` in the template for one reusable adapter. Let `score_one` ignore it when
the metric needs no reference.

The grader must return zero scores instead of raising. Prefer continuous scores
when the project scorer supports them. Scores need not be between 0 and 1.

## Source pre-check

Keep all project scorer logic in `lambda_function.py`. The pre-check enforces a
conservative subset of APO's import and call rules. It also rejects indirect
call targets, where the target is an expression instead of a named function or
method, and double-underscore access.

APO's direct-call rule collects function, class, and import names from every
scope in the source. The pre-check mirrors that scope-insensitive scan. Calls to
a nested helper or nested imported name are allowed when Python can resolve the
name in that scope.

A callable held only in a variable, parameter, loop, or comprehension has no
validated path. Rewrite it as a named function or method.

The pre-check is stricter than APO for indirect call targets. It rejects
immediately-invoked lambdas, subscripted callables, and callables returned by
factories. These forms can hide dynamic-call escapes. Rewrite them as named
top-level functions or methods before deployment.

The import allowlist is an import-level check. It does not prove that every
method in an allowed package avoids AWS, network, file, or process access.
Review the copied project scorer for those operations. Do not use a library
method that loads models, data, files, or remote content at runtime.

Blocked call names apply to direct calls and methods. Do not work around a
rejected call. Rewrite the project scorer using accepted imports and calls while
preserving its score meaning.

An allowed third-party import must exist in the Lambda runtime or an attached
Lambda layer. Do not add dependency source files to the grader zip. The deployed
smoke calls must prove every import resolves.

This check is a pre-check, not APO's validation. If APO rejects a grader that the
pre-check accepted, report APO's message verbatim and stop. Do not edit
`scripts/validate_apo_grader.py` during a customer run. A disagreement between
the pre-check and APO is a skill bug to report.

If required logic, data, or dependencies cannot pass, report that the project
scorer has no validated programmatic APO path. Follow
`references/optimization-score-selection.md` for the no-mapping rule; do not
silently substitute a judge.

## Validate before deployment

Set these path variables in the agent's plan:

- `<skill-dir>`: this `prompt-optimization` capability directory;
- `<project-dir>`: the user's active project directory;
- `<objective-label>`: the recorded objective label.

Run these commands in the terminal for script mode or notebook shell cells for
notebook mode. They can run from any directory because all paths are explicit.

Validate the generated source:

`python <skill-dir>/scripts/validate_apo_grader.py <project-dir>/scripts/apo-graders/<objective-label>/lambda_function.py`

Package only the grader file:

`zip -j <project-dir>/scripts/apo-graders/<objective-label>/apo-grader.zip <project-dir>/scripts/apo-graders/<objective-label>/lambda_function.py`

Validate the final deployment zip:

`python <skill-dir>/scripts/validate_apo_grader.py <project-dir>/scripts/apo-graders/<objective-label>/apo-grader.zip`

Before deployment, write
`<project-dir>/scripts/apo-graders/<objective-label>/smoke-cases.json`. In script
mode, write it directly. In notebook mode, emit and run a `%%writefile` cell so the
user can edit it before deployment. The JSON object contains `cases`; each case
contains `pred`. `gold` is optional, but it must appear on every case or on none;
mixed cases are rejected. Use one or more synthetic or non-sensitive cases because
the deployed smoke check sends them to Lambda.

Run local contract tests with good, partial, bad, malformed, empty, `null`, and
length-mismatched inputs. Score the same valid inputs twice and require identical
results. Confirm the approved objective behaves as intended and both response modes
work. For a composite, test each component's per-sample and set-level normalization,
the approved weights, and both final weighted values. Confirm missing `golds` works
when the objective needs no reference. These local tests validate score meaning. The
deployed smoke check below validates the Lambda runtime and interface; it does not
require exact scores for chosen samples.

## Reuse a Lambda the user named

When the user names an existing Lambda to use as the grader, reuse it: no build, no
deployment. Read it with `aws lambda get-function-configuration`, run the source pre-check on
its code when you can read it, and check its name as below. Record it in the grader decision with
`deploy` `reuse` (`../overview.md` § *Record the grader*); the launch card
(Checkpoint 4 in `../overview.md`) shows it.

Never update or redeploy a Lambda the user named for reuse. This includes
`aws lambda update-function-code`, `update-function-configuration` and tag
changes. Its
name must also be covered by `[PIPELINE_ROLE_ARN]`'s `lambda:InvokeFunction` and
`lambda:GetFunction` resources (§ *Approve deployment*, below), because
APO calls it as that role and the smoke check runs as the agent's own role. A name
outside them is a defect. If it has a defect (it fails the pre-check or the smoke
check, or the pipeline role's resources do not cover its name), report the defect in the one-off defect message
(`../overview.md` § *Record the grader*) instead of the launch card, and offer a
new separately named Lambda as the alternative. Never fix the user's
function in place.

After the launch card's yes, record the `deploy-apo-grader` approval with `deploy`
`reuse`, record the `deploy-apo-grader` artifact (below), then run the smoke check
and record its outcome (below), which names that artifact. This is the same
order as a new or changed Lambda.

## Approve deployment

Do the preparation steps in this section BEFORE the launch card (Checkpoint 4 in
`../overview.md`), so the card can show the deployment details. One yes there
approves the grader, the deployment, and the launch together. Deploy and
smoke-check only after that yes.

Use one Lambda function per objective. For an earlier `deploy-apo-grader` artifact,
resolve its `deployment_approval` entry and compare that entry's
`objective_decision` and `objective_index`. Reuse the function only for the same
objective. Otherwise the agent determines a unique function name from the project
and objective labels and includes it in this checkpoint. The name starts with
`SageMakerPromptOptimization-` (for example
`SageMakerPromptOptimization-<project>-<objective label>`, at most 64 characters;
shorten the labels, never the prefix): APO calls the grader as
`[PIPELINE_ROLE_ARN]`, and the SageMaker AI execution-role policies grant every
Lambda action the grader needs on `function:SageMakerPromptOptimization*` only
(create, invoke and read on names containing `SageMaker`; code update, version
and tag changes on that prefix). Read that role's
`lambda:InvokeFunction` resources; when they name another pattern, follow it, and
when no pattern covers any name, say so in the launch card as a blocker rather than
launching. Do not update a function recorded for another objective,
or a function the user named for reuse.

The function carries these tags from creation, and only these keys:
`sagemaker:prompt-optimization-managed` = `true` (the execution-role policy
requires it on the request when the function is created and on the function
for every later code update or tag change),
`sagemaker:project-id` = the project id, and optionally
`sagemaker:prompt-optimization-objective` = the objective label. Any other key
(the policy admits only `sagemaker:prompt-optimization-*` and
`sagemaker:project-id`) makes the create fail, and a function created without
the marker tag cannot be updated later.

Calculate the SHA-256 of `apo-grader.zip` after package validation. Resolve the
Lambda execution role before preparing the approval summary. When
updating a function, take its role from `get-function-configuration`. When
creating a function, the role must trust `lambda.amazonaws.com` and its name must
start with `SageMakerForLambda` (`role/SageMakerForLambda...` or
`role/service-role/SageMakerForLambda...`): the SageMaker AI execution-role policies
pass no other role to Lambda, so `create-function` with any other role is denied.
Use the first qualifying role found in this order, and state its source on the
launch card without asking: (1) a Lambda role ARN the user already provided in this
conversation, (2) one a project file names, (3) the execution role of this project's
evaluation-criteria scorer Lambda (the criteria's evaluator; read it with
`get-function-configuration`). Only when none qualifies, run
`aws iam list-roles --query "Roles[?starts_with(RoleName, 'SageMakerForLambda') && contains(to_string(AssumeRolePolicyDocument), 'lambda.amazonaws.com')].Arn" --output text`, show the candidates in the one-off role message (`../overview.md` § *Record the grader*), and ask the user to choose. Creating or changing a role is a separate approved action; do not hide it inside grader deployment.

Before creating or updating the Lambda, inspect an existing function with
`aws lambda get-function-configuration --function-name <grader-arn> --region <region>`.
Read its tags with
`aws lambda list-tags --resource <grader-arn> --region <region>`: a function
recorded by an earlier `deploy-apo-grader` artifact is updated only when its tags
include `sagemaker:prompt-optimization-managed` = `true`; otherwise it is not this
feature's function, so treat it like a Lambda the user named (never update
or re-tag it) and deploy a new, separately named function.

The function needs no resource policy. APO invokes the grader with the pipeline
role's own permissions (`lambda:InvokeFunction` and `lambda:GetFunction`, which
the execution-role policies grant on `SageMakerPromptOptimization*` names), not
as the `bedrock.amazonaws.com` service principal, and the execution-role policy
grants no `lambda:AddPermission`. Do not add, replace or read a resource policy on
the grader; an existing resource-policy statement is inert, so leave it.

The launch card shows, from the grader decision:

- the objective label, component metrics, normalizations, and weights;
- the grader source path and deployment zip SHA-256;
- AWS account, region, function name, execution role and its source, and timeout;
- whether the function is new or an existing function will change;
- that Lambda invocations are billed;
- that the function remains until removed.

If the user changes the grader, build and validate it again, record the grader
decision again, and show the new values in a new launch card. Never deploy before
that yes.

Deleting a newly created function reverses the change. Restoring an existing
function requires its prior code and config.

The user approves the deployment at the launch card
(Checkpoint 4 in `../overview.md`), in the same yes as the launch. ⏸

After approval, record one `approval` entry through the shared run-log writer. Use
step `deploy-apo-grader`, the current plan iteration, status `approved`, and fields
`objective_decision`,
`objective_index`, `deploy` (`new`, `update`, or `reuse`), `source`, `zip_sha256`,
and `function_name`. For `reuse`, `source` and `zip_sha256` are
`null`; skip the create and update steps below.
The first field names the objective-decision entry `id`; the source path is relative
to the project. Then create or update the Lambda. A new function is created with
`aws lambda create-function --function-name <function-name> --runtime python3.12 --role <role-arn> --handler lambda_function.lambda_handler --zip-file fileb://<project-dir>/scripts/apo-graders/<objective-label>/apo-grader.zip --timeout <timeout> --tags sagemaker:prompt-optimization-managed=true,sagemaker:project-id=<project-id> --region <region>`
(the tags above). An existing function of this feature is updated with
`aws lambda update-function-code --function-name <grader-arn> --zip-file fileb://<project-dir>/scripts/apo-graders/<objective-label>/apo-grader.zip --region <region>`.

Re-run `get-function-configuration` and verify the handler and timeout.

Record one `artifact` entry through the shared run-log writer. Use step
`deploy-apo-grader`, the current plan iteration, status `deployed` (also for a
reused function: it means ready for APO), the function ARN
as `arn`, and field
`deployment_approval`. That field names the approval entry `id`. Use this artifact
entry `id` as the grader reference at the APO launch checkpoint.

Run
`python <skill-dir>/scripts/smoke_apo_grader.py --function <grader-arn> --cases <project-dir>/scripts/apo-graders/<objective-label>/smoke-cases.json --region <region>`.
The script requires `boto3` and `lambda:InvokeFunction`; it invokes the function
but does not create or change AWS resources. Its client waits up to 905 seconds
for the 900-second Lambda limit and disables SDK retries so a timed-out invoke
is not sent twice.

The smoke check is a live grader call and needs `lambda:InvokeFunction` on the
function. The script exits 1 for every failure, so the exit code alone does not
show a denial. The call was denied only when the script exits 1 and its stderr
contains `AccessDenied` (for example
`ERROR: Lambda invocation failed: AccessDeniedException`).
If that call is denied, report the denial in one line and continue to the
launch. Never ask for write credentials or an IAM change for it.

It must complete every check:

1. Both synchronous invocations return HTTP 200 without `FunctionError`.
2. Batch and per-sample payloads are valid JSON with the required shapes.
3. Batch `score` and every per-sample score are finite numbers.
4. Every prediction has one score in each mode.
5. No top-level or per-sample `error` field is present.
6. Batch and per-sample scores agree for every case.

This check proves the deployed Lambda can score through both APO interfaces. It
does not require an exact score for any smoke case and does not replace the
local metric tests or the final held-out evaluation. Any other non-zero exit (a
failed check, a throttle, a timeout, or another AWS error, all without
`AccessDenied` in stderr) stops before creating the APO job: report its error.
For a reused function, report the defect and offer a new, separately named Lambda
in the one-off defect message; never fix the user's function.
Pass the Lambda ARN as `[GRADER_LAMBDA_ARN]` in `code_templates/apo_job.py` only
after every check passes, or after a denied smoke call was reported in one line
before the launch.

Record the smoke check's outcome as one `analysis` entry through the shared run-log
writer: step `smoke-apo-grader`, the current plan iteration, status `passed` (every
check passed) or `not_run` (the smoke call was denied), and fields
`objective_decision`, `objective_index`, `grader_artifact` (the `deploy-apo-grader`
artifact entry `id`), and, for `not_run`, `reason` (`lambda:InvokeFunction denied`).
Record `not_run` only for that denial. The smoke check runs after the launch card,
so the card states that it will run; `../overview.md` § *Launch and track* gives the
order of the steps after approval.

The role the APO job runs as, `[PIPELINE_ROLE_ARN]`, needs `lambda:GetFunction`
and `lambda:InvokeFunction` for the APO grader. APO reads its source and invokes
it synchronously while scoring, with that role's own permissions: the function
needs no resource policy for Bedrock.
