# Onboard a Training Job the Agent Did Not Launch

Use this when the customer wants to register, evaluate or deploy the output of a SageMaker training
job that the agent did not launch and that has no registered model package yet: a job they ran
themselves, a job with their own script or image, or Hugging Face weights in S3 plus the base model.
The training-jobs row of `../../../SKILL.md` and `../overview.md` § Jobs this skill did not launch
route here, before any plan. No other flow does: a job the agent launched registers itself through
`finetuning` or carries its tags from this skill's templates.

This reference owns the import: the readiness check, registration, the project tags, the lineage
link and the MLflow link. After it, evaluation and deployment use the package as they use any
fine-tuned package.

A job that already has a package the agent registered (the check below finds it) skips to the
evaluation or the deployment with that package.

Run the check first, before a plan or any other reference.
Do not reason about the job's readiness from `describe-training-job` alone: the check is what
reads the output, the base model, the technique and the support for them.

## Rule: metadata and small samples only

Never download, unpack or scan a whole model object. Read the job's metadata, list the output
prefix, and read small files or object headers with ranged reads under a size cap. When that is not
enough to decide, ask the customer. `training-jobs/scripts/onboard_external_training_job_check_readiness.py` follows this rule; do not replace
it with `aws s3 cp`, `aws s3 sync`, `tar` or a full `get-object` of a weights file or archive.

The customer's data is not read at all, before or after the check: `../overview.md` § The customer's data.

## Step 1: Run the readiness check

**Run the script first, for a job and for weights in S3.** The first command you run is
`training-jobs/scripts/onboard_external_training_job_check_readiness.py`, with `--training-job-name`
for a job or `--model-s3-uri` for weights in S3 (both commands below). Run it even when the bucket
may be unreadable or in another account: it reports access itself. Do not list, read, head or copy
the S3 objects yourself before it has run.

The check is read-only and free: run it in the same turn, in REGION (`../../../SKILL.md` *Region*), with
the answers the customer already gave (`--base-model`, `--technique`, `--peft`). Do not ask permission to
run it, and do not answer from the customer's words or the job description alone before it has run.

With a project active, pass its ID, domain ARN and user-profile ARN so the tag check knows what to
look for (`../../projects/overview.md` § *Determining the Active ProjectId*).

```bash
python3 training-jobs/scripts/onboard_external_training_job_check_readiness.py --region <region> \
  --training-job-name <job-name> \
  [--project-id <project-id>] [--domain-arn <domain-arn>] [--user-profile-arn <user-profile-arn>]
```

For weights in S3:

```bash
python3 training-jobs/scripts/onboard_external_training_job_check_readiness.py --region <region> \
  --model-s3-uri <s3://...> --base-model <hub-model-id, or the name the customer gave> \
  [--technique <technique>] [--peft <LORA|FULLRANK>] [--project-id <project-id>]
```

To tell whether a job wrote the output, look for the job that wrote it
(`aws sagemaker search --resource TrainingJob` filtered on `ModelArtifacts.S3ModelArtifacts`, or
the job name in the path, confirmed with `describe-training-job`). If one exists, check that job
instead, and say which job you found. If none does, use the base model, technique and PEFT type (LoRA or full) the
customer gave, and ask for the ones they did not before the check; never infer them from the S3 path or file names. Then pass
`--model-s3-uri <s3://...> --base-model <hub-model-id>` instead of `--training-job-name`.

The script prints `found` (base model, technique, PEFT type and recipe family, each with where it
was read), `weights`, `package`, `stops` and one entry in `checks` per requirement, with status
`ok`, `fix`, `ask` or `notify`: `fix` is a change the agent makes after approval, `ask` a question for
the customer, and `notify` a requirement the agent cannot fix. It reads the base model, technique and PEFT type from the job's tags, its hyperparameters,
its JumpStart model channel and, for a 1P recipe, the recipe (`training_config.yaml` in the output,
else the job's `recipe` channel), and maps a Hugging Face ID to its `SageMakerPublicHub` model ID.
What those do not name, it reads from a model package already registered for the job (`package`:
the base model on `Containers[0].BaseModel`, the `customization_technique` and `peft` metadata), so
a job registered in an earlier turn or session needs no answer again. `base_model_technique` is
`ask` only when none of these names them. `stops` lists the `notify` rows that make a later step
(register, evaluate or deploy) unlikely to work with the agent's own steps. After the customer answers an `ask`, re-run the check with
their answers (`--base-model <hub-model-id, or the name they gave>`, `--technique`, `--peft`, `--mlflow-app-arn` or `--no-mlflow-app`) before anything else.

## Step 2: Report what was found, then the gaps

**No output, nothing to import.** When the check reports `job_output` (the job failed, was
stopped or is still running, and has no model output, including a job whose output location holds
nothing), say in one or two sentences that the job is <status>, with the failure reason the check
gives (`source.failure_reason`) for a failed job, and that it has no usable output, so there is
nothing to import, register, evaluate or deploy. Then stop. Ask no questions (base model, technique,
MLflow, project) and offer no import, no registration, no "try to import it anyway", no placeholder
package and no next steps; the rest of this step does not apply. When the customer asks why the job
failed, that is `../overview.md` § Diagnose an existing job. A job that did not complete but has
output gets a `job_status` notify row: say its status and reason with the other gaps.

For a job with output, the reply surfaces these, in this order of importance. The layout (headings,
lists, exact wording) is yours to choose, except for the repeated go-ahead in Step 2b; the rules
below are about what it says.

1. **What the job already meets**, with where each fact was read: the output location, the weights
   format, the base model, technique and PEFT type (for example "base model from the job's
   training settings"), and every other row that is `ok`.
2. **What does not match or could not be confirmed**, in plain words: the requirement, what the job
   has, and for a `notify` what may not work as a result. Say "may not work", never "blocked",
   "stopped" or "can't register": missing information is a question, not a block.
3. **The questions the customer must answer**, asked as one set: base model, technique, PEFT type, the MLflow app (or that none was) and the job's run ID, and the project, whichever are
   open. For the app, list the MLflow apps (`aws sagemaker list-mlflow-apps --region <region>`,
   read-only) and offer them as candidates; ask for its ARN openly only when the list is empty.
   These fill in the package and its lineage. Accept the base model exactly as the customer names
   it, whatever it is (a model outside the SageMaker Hub is fine for a job the agent did not launch). Do
   not ask for a size, a variant or a catalog match, do not compare it with other models, and do not
   guess one from the weights. If they can't answer, they can go ahead with what you have (item 5).
4. **The fixes that need the customer's yes:** the project tags and the link to the project, the
   link to the job's MLflow run (Step 4) when `mlflow_run` is a `fix`, and, when
   `account_region_access` is a `fix`, the copy into the project's bucket with the transfer and
   storage charges its row names. A fix runs only after the customer confirms.
5. **That they can go ahead with what is known (try to import it anyway)**, always when any gap is
   listed on a job with output (any `notify`, any unanswered `ask`, an output that is unreadable),
   and as an option where the interface has options. Choosing it is the customer's decision: Step
   2b. Leave it out only when every row is `ok`. This includes a reply whose only open item is one
   question (for example the MLflow app, on a job that is otherwise importable) and an S3 output
   with no job (for example a compressed archive).

The facts the job meets come before the gaps. The reply's first sentence is the first fact the job
meets (for example its output location and region). Nothing comes before it: no sentence about
having checked the job, no summary of what is missing, no verdict such as "it isn't ready", nothing
about what you have or have not done yet ("I haven't changed anything yet", "I haven't registered,
tagged or deployed anything yet")
and no "it can't be imported until ...". Say nothing about the commands you ran. Use the active project. When none
is known, list the account's projects (`aws sagemaker list-projects --region <region>`, read-only)
and offer them as candidates; ask an open question only when the list is empty.

Keep the customer text to requirements and facts. Do not add:

- how-to advice or ways forward ("re-run the job with ...", "unpack it yourself", "grant access"),
  a "Next time" setup, "I can also ..." offers, or suggestions such as a package group name, a list
  of likely project names, or the nearest catalog model. Give those only when the customer asks what
  they can do (*When the customer asks what they can do*, below). When no project is active, offer the
  projects `aws sagemaker list-projects` returns, and ask openly only when it returns none.
- how the agent works inside: that it reads, opens or unpacks files, what registration accepts, recipes,
  hosting configurations, the SageMaker Hub, trial components, the readiness script, its flags or its
  `stops` list. Say what the job needs, not how the agent checks it.
- what the customer could do about a gap: for output the agent can't read, say that it can't be read and
  what may not work, and do not tell them to grant access, change a bucket policy or copy the output;
  for a compressed archive, do not tell them to re-run or unpack it. These belong to *When the customer
  asks what they can do*.
- an offer to create an empty MLflow run. With no MLflow app and no run, the model package still
  registers, but there is no run, no training metrics and no Experiments row for the model: say that
  once, and ask whether to go ahead.
- a placeholder or stand-in package, or a package without weights.

⏸ Wait for the customer. Apply no fix and register nothing before they confirm or choose "Try to import
it anyway".

What each check means (for you, not wording for the customer):

| Check | `fix` / `ask` | `notify` |
| --- | --- | --- |
| `weights_format` | | A compressed `model.tar.gz`, or output that is not Hugging Face format: registration, evaluation and deployment may not work (`stops` lists them for the archive). State the requirement (uncompressed Hugging Face weights: config, safetensors, tokenizer) and what the job has |
| `supported_model` | | A base model the agent has no deployment settings for (any model outside the SageMaker Hub, or a technique and PEFT type with no Hub recipe): it registers under the name given, and when deploying the customer chooses the instance type and container, best effort. Not a stop. A technique other than `SFT`, `DPO`, `RLVR`, `RLAIF` (for example continued pre-training) is in `stops` for registering, evaluating and deploying |
| `base_model_technique` | `ask`: base model (any name), technique, PEFT type. Step 3 records them on the package | |
| `account_region_access` | `fix`: copy the output into the project's bucket in the project's region with a server-side copy (`aws s3 cp --recursive s3://<src>/ s3://<dst>/`, both remote; nothing passes through this machine). Before the copy, tell the customer it adds cross-region transfer charges and a second stored copy of the weights. Then re-run the check on the copy | The project's execution role can't read the output, or the bucket is in another account: evaluation and deployment may not work until it can (`stops`) |
| `project_tags` | `fix`: add the project, domain and user-profile tags to the job (`aws sagemaker add-tags`), then associate the job with the project explicitly. A finished job emits no more events, so the tag alone never associates it: follow `../../projects/references/resource-association.md` § *Manual Association*; the job's lineage entity is its trial component, `<job-name>-aws-training-job`. To undo, `aws sagemaker delete-tags --resource-arn <job-arn> --tag-keys <keys>` removes the tags | A tag for another project: ask which project the job belongs to |
| `mlflow_run` | `ask`: nothing on the job names an MLflow app (its `SageMaker.Mlflow*` hyperparameters, `MLFLOW_*` environment variables, its recipe's `mlflow` block, its trial component). First list the MLflow apps (`aws sagemaker list-mlflow-apps --region <region>`, read-only) and offer them as candidates, and ask which one the job logged to, or whether none was; ask for the ARN openly only when the list is empty. Ask for the job's run ID too. Then re-run with `--mlflow-app-arn <arn>`, or `--no-mlflow-app` when the customer says none was. `fix`: an app is known: link the job's run, found or asked for as Step 4 says, and write the run's IDs onto the trial component. Never create a run | No MLflow app was associated (`--no-mlflow-app`): no run, no training metrics and no Experiments row for the model; registering, evaluating and deploying are not affected (`stops`: `metrics`). Say this once with the gaps and ask whether to go ahead. Offer no run of any kind |
| `architecture` | | Not a single causal-LM head (for example a custom head): state the requirement and its consequence plainly, not as a "may": evaluating it (and so the leaderboard) and deploying it need the customer's own inference image, best effort, and the standard evaluation will not run on it as it is. It can still be registered (`stops`) |
| `deploy_weights` | `fix`: only a LoRA adapter: register it so it deploys on its base model (Step 3, `--peft LORA`) | Neither merged weights nor an adapter: deployment may not work (`stops`) |

## Step 2b: Bridge the job to the project, and "try to import it anyway"

Bridging is the project tags (`project_tags` fix) and the explicit association with the project
(`../../projects/references/resource-association.md` § *Manual Association*), plus the MLflow link
(Step 4) when an app is known. Attempt it in two cases, and only these:

1. **The job is known to be importable:** the check has no `stops` row and no unanswered `ask`
   (after the customer's answers). One line of confirmation from the customer is enough, then bridge
   and go on to Step 3.
2. **The customer says go ahead after a warning:** they choose "Try to import it anyway" or write the
   same in their own words ("try to import anyways", "go ahead", "do it anyway"), possibly more than
   once. That is their decision. Do not refuse it, do not repeat the warning or the requirements, and
   do not ask them to fix anything first. Attempt, in this order, and report each result in one line
   as it happens:
   1. The project tags and the association.
   2. The registration (Step 3) with what you have. If the base model, technique or PEFT type is
      missing, ask for it in one question, and nothing else: do not add that you won't guess, and
      do not infer it from names or paths.
      Run the script as it is. If it refuses (for example an archive instead of an output folder),
      report that result plainly after trying: "Registration did not go through: <the script's
      reason>". Do not work around it.
   3. The MLflow link (Step 4), only when an MLflow app is known and the registration in item 2
      returned a package ARN: the link needs it.
   4. A short report: what worked, what did not, and what is still missing. If the customer repeats
      the go-ahead, do the next step not yet attempted. When registration still lacks facts, or
      nothing is left to attempt, the whole reply is two plain lines, "Done:" with what was
      attempted and its result, then "Still needed:" with the missing facts. For example:

      Done: tagged the job and checked the output location; the output is a compressed archive.
      Still needed: the base model, technique and LoRA or full, to register it.

      No sentence before or after them, no warning about what may happen next, and no reason why
      registration was not attempted. No how-to unless they ask. Never write "I can't", "I won't"
      or "blocked".

When neither case holds, bridge nothing: no tags, no association, no run.

## When the customer asks what they can do

Only when the customer asks ("what can I do about it?", "how do I fix this?"), give the options for
each gap that is still open:

- A compressed archive: re-run the job with output uncompressed (`CompressionType` NONE), or extract
  the archive into an S3 prefix themselves and give that prefix. This reference has no validated
  workflow for unpacking an archive.
- Output the role can't read: grant the project's execution role read access to the output, or copy
  the output into the project's account (an S3 prefix they give you).
- A model outside the SageMaker Hub, or no Hub recipe: nothing to fix. Deploying needs their instance
  type and container choice.
- No MLflow app: nothing to fix for this job. For their next job, the setup below.
- Output that is not Hugging Face format: re-save it as Hugging Face weights, or try to import it
  anyway.

For the next job, so it needs none of these fixes, the job needs, at launch:

- The project, domain and user-profile tags on the job when it is created.
- An MLflow run created first in the project's app, with its IDs passed as the hyperparameters
  `SageMaker.MlflowResourceArn`, `SageMaker.MlflowExperimentId`, `SageMaker.MlflowExperimentName`,
  `SageMaker.MlflowRunId` and `SageMaker.MlflowRunName`.
- Training code that logs params and per-step metrics to that run ID, with `mlflow` and
  `sagemaker-mlflow` in the image and the tracking URI set to the app ARN.
- Uncompressed Hugging Face format output (`CompressionType` NONE).

## Step 3: Register the output

When the base model, technique and PEFT type are known (found or answered), show the registration
request and register it after the customer confirms (or, for "try to import it anyway", Step 2b).
Pass `--base-model` as the check's `found.base_model.value` after the customer's answers: the check
maps a Hugging Face ID to its SageMaker Hub model ID, and a name with a slash registers with no
recipe, so deployment has no hosting configuration.

```bash
python3 training-jobs/scripts/onboard_external_training_job_register_output.py --region <region> \
  --model-s3-uri <ModelArtifacts.S3ModelArtifacts, or the copied prefix> \
  --model-package-group <group> --base-model <found.base_model.value from the check> \
  --technique <SFT|DPO|RLVR|RLAIF> --peft <LORA|FULLRANK> [--recipe-family <verl|llmft>] \
  [--weights merged|adapter] [--training-job-name <job-name>] [--project-id <project-id>]
```

**Which layout to register.** Deployment chooses its path from the package, not from the `peft`
metadata: a package with `IsCheckpoint` true and a `BaseModel.RecipeName` that contains `lora`
deploys as a Multi-Adapter endpoint (base model plus the adapter), and one with `IsCheckpoint` false
deploys the merged weights as a single-model endpoint. Pick `--weights` from the check's `weights`
and `found` output:

| The job's output | Base model | `--weights` | Registered as |
|---|---|---|---|
| Merged weights (`checkpoints/hf_merged/`, or weights at the root) | any | `merged` (default) | `IsCheckpoint` false, `S3Uri` the `model/` prefix; deploys single-model |
| A LoRA adapter (`checkpoints/hf/`) and no merged weights | a SageMaker Hub model with a `lora` recipe | `adapter` | `IsCheckpoint` true, `S3Uri` the parent of `model/`, a `lora` recipe; deploys as Multi-Adapter |
| A LoRA adapter and no merged weights | not a Hub model, or no `lora` recipe | do not register the adapter layout | it cannot deploy and the SDK reads it as non-LoRA; register `merged` when merged weights exist, else say this reference has no validated workflow for deploying an adapter without merged weights, and ask how to proceed |

When an output has both, register `merged` unless the customer asks for a Multi-Adapter endpoint and
the base model is a Hub model with a `lora` recipe. `--weights adapter` needs `--peft LORA` and a
`--model-s3-uri` ending in `/model`.

Run it once without `--apply`: it prints the request, which picks the Hub recipe for the base model
that matches the technique and PEFT type. Any base model name is accepted: a name that is not a
SageMaker Hub model, or a Hub model with no matching recipe, registers without a recipe under its
sanitized name (the name as given is kept in the package metadata), and the output carries a `note`
saying deployment then has no hosting configuration to read. Show the package group, the base model
as the customer gave it, the recorded technique and PEFT type, and that the group and package can be
removed later (`aws sagemaker delete-model-package --model-package-name <package-arn>`, then
`aws sagemaker delete-model-package-group --model-package-group-name <group>`), and ask the customer to
confirm. Do not show a list of other models as guesses.

⏸ Wait for the customer.

Run it again with `--apply`. It creates the package group when it is missing, tagged with the
project, and a `Logged` package whose metadata records `customization_technique` and `peft`
(deployment reads the layout, above).
The group's project tag associates the package with the project. Exit 4 means no single recipe
was picked, and the printed `error` says why. When `candidates` lists recipes (several families
fit, or the named recipe or family has none while another family does), show them and ask the
customer to choose one (`--recipe-name`). When `candidates` is empty (`--weights adapter` with no
`lora` recipe), there is nothing to choose: register `--weights merged` instead, or ask how to
proceed when the output has no merged weights.

## Step 4: Link an MLflow run

The job has already run, so do not create a run: a run made now holds no metrics. Link the run the
job logged to, when there is one.

**Find the run.** Use the app and run ID the check found (`mlflow_run` `fix` names them). Without a
run ID, look in that app for a run tagged `sagemaker:training-job-name` = `<job-name>`
(`mlflow.search_runs(search_all_experiments=True, filter_string="tags.\`sagemaker:training-job-name\` = '<job-name>'")`).
Otherwise, with no app known, list the MLflow apps (`aws sagemaker list-mlflow-apps --region <region>`, read-only), offer them as candidates and ask which one the job logged to; ask for the app ARN openly only when the list is empty. Ask for the run ID the job logged to. When the only run found is one created after the job ended (no metrics), say so, look for the job's own run (its recipe's`mlflow` block, its hyperparameters), and do not recommend deleting a run or give a setup for future jobs unless the customer asks. ⏸ When the customer has
no run, there is no MLflow link: say the model will not show in Experiments and has no training
metrics, and that registering, evaluating and deploying are not affected. Go to Step 5.

**Link it.** The script needs `mlflow` and `sagemaker-mlflow` in the environment. Run it with the same
`--base-model` as Step 3, so the run and the package record the same base model:

```bash
python3 training-jobs/scripts/onboard_external_training_job_link_run.py --region <region> \
  --mlflow-app-arn <app arn> --run-id <run id> --training-job-name <job-name> \
  --technique <technique> --base-model <found.base_model.value, as in Step 3> \
  --model-package-arn <versioned package ARN from Step 3> [--project-id <project-id>]
```

It reads the run with MLflow (its experiment ID and name, and its run name), tags it with the
model's type, base model and package, and writes the five `SageMaker.Mlflow*` parameters onto the
job's trial component (`<job-name>-aws-training-job`). The Experiments tab finds a job's run from
those parameters, or from the job's `MlflowDetails`; it does not search runs by tag. It adds the
parameters and changes nothing else on the job; the customer's confirmation of the `mlflow_run` fix in
Step 2 covers it. When a parameter of the same name already holds another value, it changes nothing
and exits 2 with the values it found: show them to the customer. To undo the link,
`aws sagemaker update-trial-component --trial-component-name <job-name>-aws-training-job
--parameters-to-remove <the five keys>` removes the parameters, and `MlflowClient().delete_tag(<run id>, <key>)`
removes each run tag it added.

Then re-run the readiness check: `mlflow_run` reads `ok` once the component carries the run ID.
Tell the customer the model now shows in Experiments with its type and base model. If the update is
refused, say the run exists but the job is not linked, so the model does not show in Experiments.

## Step 5: Continue

Hand the package ARN to the skill the customer asked for: `../../model-evaluation/overview.md` to
evaluate it, `../../model-deployment/overview.md` to deploy it. Say it in the reply: "Evaluate and
deploy from model package `<package ARN>`." The model is already trained, so a plan, if one is
needed, starts here, at evaluation or deployment. From here on, use the package ARN, not the
training job name: the job's own `OutputModelPackageArn` stays empty, so a deployment built from the
job finds no package.

<!-- markdownlint-disable-file MD033 -->
