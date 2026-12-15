# Supported Judge Models

Reference: [Amazon Bedrock LLM-as-Judge Evaluation](https://docs.aws.amazon.com/bedrock/latest/userguide/evaluation-judge.html)

## Policy: present ONLY these score-verified judges

Present only the judge models in the table below. Each one has been proven to
work as a judge by a real evaluation run that produced actual, non-empty scores. **Do NOT surface any other model as a judge** — not models
from the SDK allowlist that have not been tested, not models that are merely
`ACTIVE` in Bedrock, not a model a user names that is not on this list.

Being on the SDK allowlist or `ACTIVE` in Bedrock is **necessary but not
sufficient**: a model can pass both and still return empty/zero scores — that is
exactly the swallowed-failure behavior this list exists to prevent. The only
thing that proves a judge works is a scored run, so the usable set is the tested
set and nothing else.

## Region scope

SageMaker GenAIEvaluation LLM-as-judge runs in the regions on the [SageMaker AI regional
endpoints](https://docs.aws.amazon.com/general/latest/gr/sagemaker.html) page (this can change).
The judges below were **score-verified in us-west-2**. Treat the tested list as proven for
us-west-2 and as a best starting point (not a proven set) in another region on that page.
**Do not present a per-model "supported regions" column** — there is no authoritative per-model
region data, so any such column is a guess.

## Score-verified judge models

Verified by real scored runs in **us-west-2**:

| Model                  | Judge model id                                 | Provider  |
| ---------------------- | ---------------------------------------------- | --------- |
| Amazon Nova Pro        | `us.amazon.nova-pro-v1:0`                      | amazon    |
| Amazon Nova 2 Lite     | `us.amazon.nova-2-lite-v1:0`                   | amazon    |
| Amazon Nova Micro      | `us.amazon.nova-micro-v1:0`                    | amazon    |
| Claude Haiku 4.5       | `us.anthropic.claude-haiku-4-5-20251001-v1:0`  | anthropic |
| Claude Opus 4.5        | `us.anthropic.claude-opus-4-5-20251101-v1:0`   | anthropic |
| Claude Haiku 5.5       | `us.anthropic.claude-haiku-5-5`                | anthropic |
| Claude Sonnet 5.5      | `us.anthropic.claude-sonnet-5-5`               | anthropic |
| Claude Opus 5.5        | `us.anthropic.claude-opus-5-5`                 | anthropic |
| Mistral Large (24.02)  | `mistral.mistral-large-2402-v1:0`              | mistral   |

This list applies to both built-in and custom metrics — the SDK does not
distinguish between them.

## The judge model id is the id the judge is invoked with

The service and the scorer Lambda call the judge with `bedrock:Converse` on the id as given.
A foundation model whose `inferenceTypesSupported` is `INFERENCE_PROFILE` only (every Nova
and Claude model in the table) rejects its bare model id on every row with
`ValidationException: Invocation of model ID <id> with on-demand throughput isn't supported.
Retry your request with the ID or ARN of an inference profile that contains this model.` The
job still ends `Completed` with `_scores.json` `{}`. So the table carries the `us.` cross-region inference profile id for those models, and
the bare id for the one model that supports `ON_DEMAND`. Pass the id from the table
character for character. When the user names a judge by its bare model id, resolve it to the
table row before you fill `[JUDGE_MODEL_ID]`. Which models are `INFERENCE_PROFILE`-only changes
with Bedrock launches: for a judge not in the table, or when a job ends with the on-demand
`ValidationException` above, read
`aws bedrock get-foundation-model --region <region> --model-identifier <bare model id> --query modelDetails.inferenceTypesSupported`
and pass the bare id only when the answer holds `ON_DEMAND`.

The `us.` prefix is the geographic prefix of the US regions (§ Region scope). The judge is invoked
from the job's region, and a `us.` profile is invokable from a US source region alone. For a job in another region,
resolve the profile of the same judge for that region before you fill `[JUDGE_MODEL_ID]`: `aws bedrock list-inference-profiles
--region <region> --type-equals SYSTEM_DEFINED --query "inferenceProfileSummaries[?contains(to_string(models), '<bare model id>')].inferenceProfileId"`.
The query returns the geographic profile of the region and a `global.` profile. Take the geographic one.

**NEVER recommend or suggest a particular model.** Ask the user to choose from the
list; do not recommend one, and leave no option pre-selected. If the user asks for guidance, you may share these general
trade-offs so they can decide:

- Cost vs quality: smaller models are faster and cheaper; larger models produce
  higher-quality judgments.
- Task complexity: simple tasks (QA, classification) may not need the most
  capable model; complex reasoning (math, multi-step) benefits from stronger
  models.

## Do not hardcode this list into generated code

Present the list to the user and pass their chosen model id to the evaluator as
listed. `GenAIEvaluator` sends a bare id through the Region's inference profile
(for example `us.` in us-west-2) when the model needs one. Nothing checks the
judge against an allowlist or its Bedrock lifecycle before the job runs, which
is why only score-verified judges are offered. Do not copy this table into
generated code or treat it as a runtime allowlist; it is the human-facing set of
judges to offer.

## If a completed job returns empty scores

Treat an evaluation that completes but returns empty/zero scores as a **failed**
judge, not a success — surface it to the user and have them pick another model
from the list above. Do not treat "job completed" as proof the judge worked.
Before you blame the judge, read that sample's row in `samples.parquet` under
`ServiceOutput.EvaluationResultsOutputPath` for its error. The on-demand `ValidationException` above means the
job carried a bare model id: rerun it with the id from the table, not with another
judge.
