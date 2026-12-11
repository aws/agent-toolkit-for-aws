# Continuous Customization (Multi-Round Fine-Tuning)

Adds a subsequent fine-tuning round on top of an already-customized model. Uses the Model Package ARN from a previous training job as the base model instead of a SageMakerHub model name.

The SDK reads the original hub base model from the package and uses that base model's recipe for the new round's technique, so every round stays on the same base model and the new technique must have a recipe for it.

---

## Continuation Matrix

A continuation loads the previous job's LoRA adapter and trains it further, so continuing has a validated workflow for LoRA jobs only, and only for the technique pairs of the AWS table in [Continuous customization](https://docs.aws.amazon.com/sagemaker/latest/dg/customizing-models-continuous.html). The table may change; the page is the authority.

| Previous technique | New technique |
| --- | --- |
| SFT | SFT, DPO, RLVR, RLAIF, MTRL |
| DPO | DPO, RLVR, RLAIF, SFT |
| RLVR | DPO, RLVR |
| RLAIF | DPO, RLAIF |

Any other pair (for example RLVR → SFT), and any change of technique under a full fine-tune, has no validated workflow in this reference: train the new technique from the base model instead (Section G). MTRL has no validated workflow in this skill.

---

## Prerequisites

| Requirement                                                                  | How to obtain                                                                         |
| ---------------------------------------------------------------------------- | ------------------------------------------------------------------------------------- |
| Training data S3 path for current round                                      | Collect from the conversation context, ask user if not available                      |
| Confirmation that data is in correct format for current finetuning strategy  | From dataset-quality reference or user is sure it's correct                               |
| Fine-tuning technique                                                        | If not available from context, ask which technique for this round: SFT, DPO, RLVR, or RLAIF; the pair with the previous round's technique must be in the Continuation Matrix |
| Previous model package group name                                            | From the prior output, or help the user find it (Section A instructions)              |
| Previous training job name                                                   | Ask user or get from user's account (Section B instructions)                          |
| Reward function for RLVR as a Lambda Evaluator                               | Ask user if they have one, otherwise follow rlvr_reward_function.md to create one     |
| Reward prompt as a RewardPrompt Evaluator and reward model id for RLAIF      | Ask user if they have one, otherwise follow `rlaif_guide.md`                          |

---

## Output Placement

The output format (notebook or script) is the one established earlier in the session. If necessary, the output format guide is in `../../code_output_guide.md`.

The code comes from `code_templates/continuous_customization.py`; Sections A–E below say how to fill each of its cells. Leave out Cell 5 when the round needs no new evaluator, and Cell 3 when `previous_model_package_arn` is already known.

Before writing the cells, summarize the round's settings (previous model package or training job, model package group, technique, dataset, evaluator, hyperparameters) and get the user's approval. Running Cell 8 starts a billed training job; a started job can be stopped, but the time it ran is charged.

- **Notebook mode**: If the user has an existing notebook from the previous round, append these cells under a new markdown header describing the round, e.g., `## DPO Fine-Tuning (Round 2)`. If no prior notebook exists, create a new one with a name reflecting the use case and techniques, e.g., `news-app-sft-to-dpo.ipynb`.
- **Script mode**: Write the round as a new script in the guide's Script Mode format, e.g., `<project-dir>/scripts/02_dpo_finetuning_round2.py`.

---

## Section A: Setup & Credentials

Re-establishes session variables. Required to ensure all variables are defined. Code: Cells 1–2 (Install Dependencies, Setup & Credentials).

### Agent Instructions

1. Set `NEW_TRAINING_DATA_S3` to the user's dataset S3 path for the current round.
2. Set `PREVIOUS_MODEL_PACKAGE_GROUP_NAME`:
   - **If the prior output is available**: Copy the model package group name from it.
   - **If not**: Run `aws sagemaker list-model-package-groups` with these flags:

     ```
     --query 'ModelPackageGroupSummaryList[].{Name:ModelPackageGroupName,Status:ModelPackageGroupStatus,Created:CreationTime}'
     --output table

     ```

     Optionally add `--name-contains <keyword>` to filter by name.

   - **If you can't identify the name from the list**: Ask the user.

---

## Section B: Retrieve Previous Model Package ARN

Looks up the model package ARN from the previous training job. Code: Cell 3 (Retrieve Previous Model Package ARN).

### Agent Instructions

1. **If the conversation or the prior output gives the previous round's training job name** → Set it as `PREVIOUS_TRAINING_JOB_NAME` in Cell 2.
2. **Otherwise** → Run `aws sagemaker list-training-jobs` with these flags:

   ```
   --status-equals Completed
   --query 'TrainingJobSummaries[].{Name:TrainingJobName,Status:TrainingJobStatus,Created:CreationTime}'
   --output table

   ```

   Present the results and let the user pick the correct job.

3. **If the user is unsure and wants to fill it later** → Leave the placeholder `[PREVIOUS_TRAINING_JOB_NAME]` (a training job name such as `sft-customer-support-20260101-120000`) and tell them to replace it before running.

> **Troubleshooting**: If this cell throws `ValidationException: Requested resource not found`, the job name is wrong or the output is connected to a different AWS region than where the job ran. Verify the region with `boto3.Session().region_name`.

---

## Section C: Register New Dataset

Registers the current round's training data as a versioned `DataSet`. Code: Cell 4 (Register New Dataset).

### Agent Instructions

- Set `DATASET_NAME` in Cell 2 to something descriptive of the use case and round, e.g., `"customer-support-chatbot-dpo-round2"` (letters, digits, and hyphens, at most 63 characters).

---

## Section D: Add Evaluators

If necessary, use this section to register the custom RLVR reward function or custom RLAIF reward prompt as an evaluator on SageMaker AI Hub Registry. Code: Cell 5 (Add Evaluator).

### Agent Instructions

- Set `type` to `REWARD_FUNCTION` for RLVR or `REWARD_PROMPT` for RLAIF, and `source` to the path of the reward function (`lambda_function.py`) or the prompt file.
- For RLAIF, also pass `judge_models=[{"InferenceProvider": "Bedrock", "ModelId": "<reward_model_id>"}]` and `output_metrics=[{"Name": "score", "Type": "number"}]`, with the `reward_model_id` Section E passes to `RLAIFTrainer`.
- Replace `[GENERATE A NAME FOR THE EVALUATOR HERE]` with a name in the format Step 9 of `references/rlvr_reward_function.md` gives.

---

## Section E: Configure and Start Training

Runs the next fine-tuning round. The key difference from the first round: `model` receives `previous_model_package_arn` instead of a base model name. Code: Cells 6–8 (Configure Trainer, Hyperparameter Overrides, Start Training); Cell 6 shows SFT.

### Agent Instructions

Choose the trainer class matching the user's technique for this round and pass additional inputs if needed:

| Technique | Import                                                    | Additional Trainer inputs                          |
| --------- | --------------------------------------------------------- | -------------------------------------------------- |
| SFT       | `from sagemaker.train.sft_trainer import SFTTrainer`      |                                                    |
| DPO       | `from sagemaker.train.dpo_trainer import DPOTrainer`      |                                                    |
| RLVR      | `from sagemaker.train.rlvr_trainer import RLVRTrainer`    | `custom_reward_function`; pass `training_dataset=dataset` (the `DataSet` object) or the S3 URI instead of the ARN string, because the trainer reads the first rows of the file to verify the reward before it submits the job |
| RLAIF     | `from sagemaker.train.rlaif_trainer import RLAIFTrainer`  | `reward_prompt`, `reward_model_id`                 |

The template's `PROJECT_ID`, `MLFLOW_APP_ARN` and `MAX_RUNTIME_SECONDS` settings give `step2_trainer` the `sagemaker:project-id` tag, `mlflow_resource_arn` and `stopping_condition`, as in the technique's Configure Trainer cell. Set `PROJECT_ID` by the propagation rule in `../overview.md` § Generate Code, `MLFLOW_APP_ARN` as Section 1.4 of `../overview.md` says, and `MAX_RUNTIME_SECONDS` as Section 1.6 step 3 says (a continuation round is serverless).

**LoRA rank and alpha.** The new round loads the previous round's adapter, so it keeps the `lora_rank` and `lora_alpha` the previous job applied. Cell 3 reads them from the previous job into `PREVIOUS_LORA_RANK` and `PREVIOUS_LORA_ALPHA`, and Cell 7 sets them on the trainer. When Cell 3 is left out, set both in Cell 2 from the previous job's read-back (the `applied` map of `scripts/read_applied_hyperparameters.py`). State them in the round's settings summary.

**Start Training.** Cell 8 starts the job the way the finetuning code templates' Start Training cell does: the run-log writer records the launch and the result, and the training manifest is written under `manifests/`. Fill its run-log placeholders in Cell 2 (`[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]`, `[RUN_LOG_FIELDS]`) as item 3 of Section 1.4 of the finetuning overview says; `WAIT` behaves as it does there (Section 5 of the finetuning overview).

**RLVR KL reference on a LoRA continuation.** The trainer's KL reference is the base model with the adapter disabled, not the init checkpoint, so `kl_loss_coef` anchors the round to the base: a larger coefficient pulls the continuation back toward the base and away from what the parent learned. Knowing that, the agent chooses the coefficient within the hyperparameter spec's range and states it in the round's settings summary. The step-1 KL check reads differently for the same reason (*Step-1 checks*, Section 5 of the finetuning overview).

---

## Section F: Verify Lineage

After the job completes, and before any evaluation of the new package is trusted, confirm that it continued the intended parent:

1. `aws sagemaker describe-training-job --training-job-name <job>`: `ModelPackageConfig.SourceModelPackageArn` equals `previous_model_package_arn`, and `ServerlessJobConfig.CustomizationTechnique` is this round's technique. `scripts/read_applied_hyperparameters.py` reports both under `job`, with the new package as `output_model_package_arn`.
2. `aws sagemaker describe-model-package --model-package-name <new-package-arn>`: `InferenceSpecification.Containers[0].BaseModel.HubContentName` is the base model the first round trained.

Both match: the package continues the parent. Record `init_from_verified: true` through the shared run-log writer (`directory-management/overview.md`, Run Log) on the round's `analysis` / `verified` entry, using the task's step and iteration. Either one differs: record `init_from_verified: false` and an `incident` entry, and never report the candidate as a continuation of the parent.

---

## Section G: When Continuation Fails

Constructing the trainer fails when the package was not fine-tuned from a SageMaker hub model, or when the base model has no recipe for the new technique; a started job can also fail while it loads the parent. A pair outside the Continuation Matrix is not attempted: it restarts from the base model as below. Report the error to the user. Restarting the round from the base model (its hub name as `model`, with a new model package group, as in the finetuning code templates) starts a new billed job that can be stopped but not refunded for the time it ran, so it needs the user's confirmation.

---

## Rules

- ✅ Reuse the same `PREVIOUS_MODEL_PACKAGE_GROUP_NAME` from the first round so all model versions stay grouped together, unless that group must not be written (a shared account, or another owner's group): then register the round in a new group, and verify lineage from the training job (Section F)
- ❌ Do NOT pass `accept_eula` — it only applies to the initial base model download
- ❌ Do NOT re-create an existing `ModelPackageGroup` — the first round's group already exists
