# Template Placeholders

Replace every required token before presenting generated code as runnable.

## Shared Placeholders

| Placeholder                           | Expected format                                                                              | Example                                                                                       |
| ------------------------------------- | -------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `[SAGEMAKER_TRAIN_INSTALL_SPEC]`      | Exact compatible `sagemaker-train` version from PyPI (1.25.0 or later)                       | `sagemaker-train==1.25.0`                                                                     |
| `[REGION]`                            | AWS Region shared by the session resources                                                   | `us-west-2`                                                                                   |
| `[BASE_MODEL_ARN]`                    | SageMaker Hub content ARN for a model                                                        | `arn:aws:sagemaker:us-west-2:123456789012:hub-content/SageMakerPublicHub/Model/example/1.0.0` |
| `[ROLE_ARN]`                          | IAM execution-role ARN                                                                       | `arn:aws:iam::123456789012:role/SageMakerExecutionRole`                                       |
| `[MODEL_PACKAGE_GROUP_ARN]`           | Model-package-group ARN used for checkpoints                                                 | `arn:aws:sagemaker:us-west-2:123456789012:model-package-group/example-training`               |
| `[OUTPUT_S3_PATH]`                    | S3 prefix in the same Region                                                                 | `s3://example-sagemaker-bucket/training-sessions/output/`                                     |
| `[DATASET_PATH]`                      | Validated local, S3, or supported dataset path for the chosen workflow                       | `/home/user/project/data/train.jsonl`                                                         |
| `[TRAINING_SESSION_NAME]`             | Unique 1-63 character alphanumeric-or-hyphen session name accepted by SageMaker              | `support-assistant-sft-001`                                                                   |
| `[PROJECT_DIR]`                       | Absolute project-directory path                                                              | `/home/user/support-assistant`                                                                |
| `[MODEL_LICENSE_ACCEPTED]`            | Python boolean literal; `True` only after explicit acceptance and access confirmation        | `True`                                                                                        |
| `[TRAINING_SESSIONS_ACCESS_VERIFIED]` | Python boolean literal; `True` only after account access is verified from an approved source | `True`                                                                                        |
| `[TRAINING_SESSIONS_REGION_VERIFIED]` | Python boolean literal; `True` only after Region/model/technique availability is verified    | `True`                                                                                        |
| `[RUN_ENTRYPOINT]`                    | Mode-specific execution statement                                                            | `await run_notebook_mode()` for notebooks; `run_script_mode()` for scripts                    |

## Custom RL Placeholders

| Placeholder                 | Expected format                                                            | Example                                              |
| --------------------------- | -------------------------------------------------------------------------- | ---------------------------------------------------- |
| `[BASE_MODEL_NAME]`         | Model name used by the cookbook's prompt-template selection                | `openai/gpt-oss-20b`                                 |
| `[CHAT_TEMPLATE]`           | One supported template selector                                            | `auto`                                               |
| `[VALIDATION_DATASET_PATH]` | Held-out JSONL or Parquet dataset evaluated by the user reward environment | `/home/user/support-assistant/data/validation.jsonl` |

## SFT Resume Placeholders

| Placeholder        | Expected format                                              | Example                                                                   |
| ------------------ | ------------------------------------------------------------ | ------------------------------------------------------------------------- |
| `[SOURCE_RUN_DIR]` | Absolute path of the source run folder under `PROJECT_DIR`   | `/home/user/support-assistant/training-sessions/support-sft-001`          |

`[TRAINING_SESSION_NAME]` is the new session's name and must differ from the source's.

## Resolution Rules

- Discover values from conversation context and project files before asking.
- Validate that every ARN and S3 location agrees with `[REGION]`.
- Never copy the example account number or resource names into generated code.
- Do not guess the Training Sessions SDK version. If the exact released install spec is unavailable, leave execution blocked and explain that the SDK distribution must be resolved.
- After rendering, scan the complete artifact for `\[[A-Z][A-Z0-9_]*\]`. Any remaining required match blocks execution.
- Paid execution also requires `TRAINING_SESSIONS_LIVE_APPROVED=YES` in the runtime environment. Do not bake this value into the generated artifact; set it only immediately after explicit execution confirmation. The canonical templates consume the value before the first paid call, so retries and additional sessions require a new confirmation and token. Every new run must use a unique session name and an atomically created run folder; an existing folder blocks execution rather than mixing artifacts.
