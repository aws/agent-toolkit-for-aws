# Serverful launch

The rules for a fine-tune whose `compute_choice.path` is `serverful` (`references/compute-selection.md`). `overview.md` points here from Section 0, Section 1.3 and Section 5. A training job (the request named a recipe or the instance) runs from the technique's template and creates no model package; a compute decision runs as the pipeline in `references/serverful-pipeline.md` (`overview.md` Section 0, Which serverful path). This file covers the trainer, the summary, the launch and what to report.

## The instance list

- **The list is final.** The template reads `compute_choice.serverful.instance_preferences` from the saved config, as given. Do not look the instance types up in the Hub document's `SupportedInstanceTypes`, and do not question, drop or swap an entry because that document omits it: compute selection already judged each entry and labels one that is outside the recipe's tested list (an instance type the customer named under a verl recipe). If the SDK rejects the list when the trainer is built (for example no recipe supports an instance), show the customer the exact error and send them back to compute selection. Never edit the list yourself.
- **Recipe families differ.** A verl recipe accepts any instance type: its `SupportedInstanceTypes` is the list it was tested on, not a limit. An LLMFT recipe takes only its listed types, and the SDK checks that when the trainer is built. An entry labelled not on the recipe's tested list is used as given: say the label once and do not refuse, drop or swap it.

## What the run leaves behind (tell the customer before approval)

The trainer runs the Hub recipe on a classic training job. A training job run from the technique's template leaves the training job, its MLflow run, the model package group the template creates (with no package in it) and the run-log entries below. A compute decision runs inside the pipeline (train, register with `base_model`, link lineage, and evaluate when an evaluation follows) and leaves all of the following:

- A training job tagged with the project, domain and user-profile tags (§ Tags and MLflow). The service adds none of them on a serverful job.
- An MLflow run in the project's MLflow app, tagged `run_type` (the technique in lowercase, for example `sft`) and `base_model` (the base model's Hub name), then `model_package_arn` once the package exists. The run is what the Experiments tab lists. The SDK links the job to the run through the `SageMaker.Mlflow*` hyperparameters but does not create it, so the template creates the run and its first two tags before the trainer is built, in the experiment named after the model package group. A serverful job therefore needs an MLflow app.
- The model package group, named by the `MODEL_PACKAGE_GROUP_NAME` rule in `overview.md` Section 1.4, created when it is missing and tagged `sagemaker:project-id`.
- A `Logged` model package in the model package group, with `BaseModel` set, `customization_technique` and `peft` in its metadata, and lineage linked to the project, so `model-evaluation`, `model-deployment` and the leaderboard consume it as they consume a serverless package.
- A dataset record in the SageMaker AI registry, named after the model package group and created with the approved execution role. Only the technique's template creates it; the pipeline reads the training file from S3.
- `job` entries in the run log: one when the job launches, one when it completes, fails or stops.

## Hyperparameters

- **The recipe's values run.** The job runs the Hub recipe in `compute_choice.serverful.recipe`, whose own values can differ from the serverless spec that `list_hyperparameters()` returns: a spec batch size of 32 can sit beside a recipe whose batch size is 64 and does not allow 32. Read the recipe's options with `<Trainer>.get_serverful_hyperparameters(model, recipe_name=<recipe>)` (`overview.md` Section 1.2.1). Its defaults are the values the job runs for anything the customer does not set, and its limits are the ones the trainer validates against.
- **The summary's numbers.** List each value the summary names (epochs, batch size, learning rate, lengths, LoRA settings, warmup), one number each: the customer's value from `HYPERPARAMETERS`, else the option's `default`. Count the optimizer steps (`overview.md` Section 1.6) with that batch size. A fixed recipe value that is not an option (for example `trainer.n_gpus_per_node`) comes from `trainer.get_resolved_recipe()`, only when the summary needs it. Never use `OVERRIDES` here: a nested value in it did not reach the recipe in testing, so put every value in `HYPERPARAMETERS`.
- **After launch** there is no second check. Read the job with `aws sagemaker describe-training-job --training-job-name <name>` for status and instance. `read_applied_hyperparameters.py` does not apply: a serverful job's `HyperParameters` carries no recipe values.

## The summary

Show the instance preference list in order, each with its count, from the prepared config, the storage volume size (`VOLUME_SIZE_GB` in the template), and what the run leaves behind (above). Cost wording follows `references/compute-prepared-config.md` § Presenting serverful, and no plan-cost information is shown. When the config carries a `quota_notice`, show it, and say the launch is expected to be rejected until the quota is raised. When it carries `serverful.scheduled_plan_notice`, show its `text` as one information-only line: no offer to wait for that plan and no move of the job to it. Only an Active plan backs an entry; never add the Scheduled plan's ARN yourself. If the customer wants that plan once it is Active, rerun compute selection. When a hyperparameter search was requested earlier in the conversation, the summary includes one plain line saying this job runs once with the values shown and has no hyperparameter search (check H in `references/compute-eligibility-checks.md`).

## Tags and MLflow

In the same pass as `overview.md` Section 1.3 step 5:

- Replace `SERVERFUL_SCOPE_TAGS = []` with the project's `sagemaker:domain-arn` and `sagemaker:user-profile-arn` tags, read with `aws sagemaker list-tags --resource-arn <project-arn>` (`../projects/references/resource-association.md`). The project tag itself comes from `PROJECT_ID`. A tag the project does not carry is left out; outside a project the list stays empty.
- Serverful MLflow logging needs a project or a named app. With neither, list the apps with `aws sagemaker list-mlflow-apps --region <region>` and offer them as candidates (`../manage-mlflow/references/app-discovery-workflow.md`) before the job starts; ask open-ended only when the list is empty.

## Launch and completion

- **Launch fails for quota or capacity.** Follow `references/compute-prepared-config.md` § At launch. A retry is a new training job, approved like any resubmission (`overview.md` Section 5, Stopping and resubmitting). Record the failed launch as a `failed` `job` entry.
- **A row is longer than the job's length setting.** Follow `references/compute-prepared-config.md` § At launch.
- **Instance the job runs on.** After the launch and in every status report, give the instance the job runs on, read as `references/compute-prepared-config.md` § At launch says. While the job has not been placed, say so and read it again at the next check.
- **Status, package, MLflow tag and run log.** Run `scripts/finish_serverful_run.py` (`references/serverful-pipeline.md` § Close out) for every status check and when the execution ends. It reports the instance, sets the run's `model_package_arn` tag from the register step, and writes the result `job` entry once, keyed by the same ARN as the launch entry (the pipeline execution ARN), with `training_job_arn`, `selected_instance_type`, `selected_instance_count` and `model_package_arn`. When the run log is not in your folder, give the exact command in your reply for the customer to run, and say why you did not run it. Name the launch entry's `id` in the plan step in `PLAN.md`, so a resumed session finds the job.
