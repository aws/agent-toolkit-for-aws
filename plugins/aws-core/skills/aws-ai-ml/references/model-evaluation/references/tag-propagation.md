# Evaluation Tag Propagation

Read this reference before generating an evaluation job. Apply the following tags when the corresponding project, leaderboard, customization or prompt value is active.

## Project Tag Propagation

Before every code-generation pass, including a rewrite after a validation error, scan the conversation context for an active SageMaker `ProjectId` (established via `CreateProject` / `DescribeProject` earlier in the session, or loaded from the `PLAN.md` header by `directory-management` at session start). If a `ProjectId` is active, fill `[PROJECT_ID]` with it, so the template reads `PROJECT_ID = "<active-ProjectId>"`. Fill it with `""` if no project is active: the `if PROJECT_ID:` guard then adds no tag. Read `../../projects/references/resource-association.md` § *Tag key casing* before writing the tag: it gives the key shape each API surface accepts.

This applies to `../code_templates/genai_evaluation_sdk.py`, which carries the
`[PROJECT_ID]` placeholder in Cell 1. Cell 2 passes it to the evaluator as
`tags=[{"Key": "sagemaker:project-id", "Value": <ProjectId>}]`, alongside the
leaderboard tag, so it rides on the `CreateJob` request.

## Leaderboard ARN Tag Propagation

A leaderboard ARN auto-ingests an evaluation's results into a SageMaker Customer
Leaderboard. It is carried on the `GenAIEvaluation` `CreateJob` request as
the `sagemaker:leaderboard-arn` resource tag; SageMaker reads it off the
request's tags and forwards it as the job's internal `LeaderboardArn`, which the
backend stamps as the `mlflow.sagemaker.leaderboard.arn` run tag for
auto-ingestion. It is optional: leave it unset for an eval that is not tied to a
leaderboard, and never invent an ARN.

**Source the ARN from the active project.** When a SageMaker Project is active,
the leaderboard already exists — a standard project always provisions one (or
carries a BYO ARN) — so resolve its `LeaderboardArn` in this order:

1. **Context.** If the active project's `LeaderboardArn` is already in
   conversation context (established via `CreateProject` / `DescribeProject`
   earlier in the session, or loaded from the `PLAN.md` header by
   `directory-management` at session start), use it directly — do not re-ask.
2. **DescribeProject.** If a project is active but its `LeaderboardArn` is not in
   context, call `DescribeProject` and read `LeaderboardArn` from
   `ProjectConfigDetails`. See `../../projects/references/project-lifecycle.md` §
   *Describe Project* for the exact call, and § *PLAN.md Header Management* for the
   persisted header field.

Fill the `[LEADERBOARD_ARN]` placeholder in
`../code_templates/genai_evaluation_sdk.py` with the ARN, or leave it `""`. When set,
Cell 2 passes it to the evaluator as `tags=[{"Key": "sagemaker:leaderboard-arn",
"Value": <ARN>}]`, which the SDK forwards on the CreateJob request. It never goes
into the JobConfigDocument: that schema rejects unknown top-level properties.

## Customization Technique Tag Propagation

The customization technique labels a **fine-tuned model package** candidate on
the leaderboard with how it was trained — `SFT`, `DPO`, `RLVR`, or `RLAIF`. It is
carried on the `GenAIEvaluation` `CreateJob` request as the
`sagemaker:customization-technique` resource tag; SageMaker maps a recognized
value to the job's internal `CustomizationTechnique` and **silently drops an
unrecognized one**, so the tag must carry a real technique or nothing. It is
optional and applies to one candidate form only:

- **Fill it only for a fine-tuned model package candidate**
  (`[INPUT_MODEL_PACKAGE_ARN]` set). A base model, a JumpStart base model, a
  deployed endpoint, and a Bedrock model were never customized, so leave
  `[CUSTOMIZATION_TECHNIQUE]` as `""` for them.
- A model package has no technique field, so **resolve it; never guess**. If it
  cannot be resolved, leave the tag `""` — the evaluation still runs, the
  leaderboard candidate is just unlabeled.

**Resolve the technique from the package's training job.** A
serverless model-customization job records it in structured fields, so this is
reliable:

1. Find the training job that produced the package. The package does not name it,
   so search by its output package ARN:

   ```bash
   PKG=[INPUT_MODEL_PACKAGE_ARN]
   aws sagemaker search --region [REGION] --resource TrainingJob \
     --search-expression "{\"Filters\":[{\"Name\":\"OutputModelPackageArn\",\"Operator\":\"Equals\",\"Value\":\"$PKG\"}]}" \
     --query 'Results[].TrainingJob.[TrainingJobName,ServerlessJobConfig.CustomizationTechnique,ServerlessJobConfig.Peft]' --output text
   ```

2. Or read it directly off the job once you have its name:

   ```bash
   aws sagemaker describe-training-job --region [REGION] \
     --training-job-name <training-job-name> \
     --query '{technique:ServerlessJobConfig.CustomizationTechnique,peft:ServerlessJobConfig.Peft}'
   ```

   `ServerlessJobConfig.CustomizationTechnique` is one of `SFT`, `DPO`, `RLVR`,
   `RLAIF` — the exact set the tag accepts, so pass it through unchanged.

When the training job cannot be found (for example a package not produced by
SageMaker model customization), the technique cannot be resolved — leave the tag
`""` rather than guessing.

Fill the `[CUSTOMIZATION_TECHNIQUE]` placeholder in
`../code_templates/genai_evaluation_sdk.py` with the resolved value, or leave it `""`.
When set, Cell 2 appends it to the evaluator's `tags=` as
`{"Key": "sagemaker:customization-technique", "Value": <technique>}` — the same
CreateJob-request transport the leaderboard tag uses, never the JobConfigDocument.

## Prompt Template ARN Tag Propagation

An evaluation that scores a model under a specific prompt template carries that
template on the `GenAIEvaluation` `CreateJob` request as the
`sagemaker:prompt-template-arn` resource tag. SageMaker reads it off the
request's tags and forwards it as the job's internal `PromptTemplateArn`; the
backend stamps it as the `mlflow.sagemaker.leaderboard.subject.prompt_template_arn`
run tag, and auto-ingestion records it on the leaderboard candidate. The
candidate's identity includes it: the same model, dataset and criteria evaluated
under two prompt templates are two candidates, so a baseline prompt and its
optimized successor appear side by side on the leaderboard, and the candidate
table's *Prompt template* column shows the ARN's trailing segment.

**Source the ARN from the prompt-optimization run's run-log entry.** When this eval
follows a `prompt-optimization` run (an eval of the optimized prompt), list that
run's artifact entries (`run_log.py list --project-dir <project-dir> --kind artifact --step <po-step>`,
`../../directory-management/overview.md` § *Run Log*) and fill
`[PROMPT_TEMPLATE_ARN]` with the `optimized_prompt_uri` of its prompt `artifact`
entry: the optimized prompt's Prompt Management version ARN
(`arn:aws:bedrock:<region>:<account>:prompt/<id>:<version>`). The leaderboard's
*Prompt template* column shows that prompt and links to it, and the PO run's own
eval of the optimized prompt carries the same value, so both evals land on one
candidate. Do not use the APO job ARN: it names a job, not a prompt; the job stays
linked to the prompt through its lineage Action. The run-log entry is the handoff;
do not reconstruct the ARN from a prompt name. Leave `""` for an eval that is not
tied to an optimized prompt (a baseline prompt that lives only in the project's
spec file has no ARN), and never invent an ARN.

Cell 2 appends the tag to the same `tags=` list as the leaderboard tag. The value
must be a full account-scoped ARN: the backend treats this tag as leaderboard
metadata and drops a malformed value without failing the job, so the template
refuses a bare job id or prompt name locally rather than submitting a job that
silently loses the tag. The eval manifest records the value as
`prompt_template_arn`.
