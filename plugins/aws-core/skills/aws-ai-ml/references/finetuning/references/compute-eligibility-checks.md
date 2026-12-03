# Eligibility Checks

Each check below fills one field of the facts file that `scripts/choose_compute.py` reads. The script owns the order, the short-circuit on the first unmet requirement, and the result check. Gather every fact before running it. The facts file is one JSON object; `scripts/choose_compute.py` documents every key.

Requirements are written as what the job needs. A check that does not hold names the requirement and why.

## Facts about the request

| Fact | Where it comes from |
|---|---|
| `byo` | True when the request brings its own script, image or container. A Hub model with a technique is false. |
| `longest_row_tokens`, `longest_row_source`, `longest_row_estimate` | The figure from `references/compute-row-length.md`, where it came from (`customer` or `estimate`), and the estimate's output when there is one. |
| `serverful.recipe_length_is_ceiling` | True when the run is part of the full customization flow (use case, model, fine-tune, evaluate, deploy): the recipe's sequence length is the most the job uses. False when the customer only trains with a Hub recipe on a training job: the recipe's length is a default the job may raise. |
| `customer.compute_requirements` | The training plan or other compute the request names (not an instance type), each as one short phrase. A plan the customer owns but did not ask for is not a requirement. |
| `customer.requested_instance_types` | The instance types the request names as where to run it ("on an ml.g5.2xlarge", "I want it on ml.p4d.24xlarge"), else empty. The script lists only these and, when they pass every check, skips the options screen. |
| `customer.explicit_serverful` | True when the request asks for serverful compute or a training job without naming a type ("run it on my own instances", "on my own training capacity", "not serverless"). A stated liking ("I'd rather", "I prefer instances I control") is `wants_fixed_instances`, not this. |
| `customer.requested_nodes` | The node count the request names, else null. |
| `customer.starts_from_model_package` | True when the starting model is a model package or its ARN (a further round on a fine-tuned model), else false. |
| `customer.hpo_requested`, `customer.hpo_signal` | Decide this before any other serverful lookup, from the request, `PLAN.md` and the conversation. True when the customer asks to search for hyperparameter values, and `hpo_signal` names the first trigger that holds: H1, find, optimize, tune or search values without listing them. H2, a search method (grid, random, Bayesian, Hyperband), a trial budget, an objective across trials, early stopping, a parallel-trials limit or a warm start. H3, continuing an existing sweep. H4, the plan's recipe carries `hpo: true` or an HPO step. H5, an AWS automatic model tuning job to run or extend. False when the customer gives the values to run, even for several runs (a pipeline sweep), asks only which value to use, or tunes by hand or overrides values on one run. |
| `customer.wants_fixed_instances`, `customer.wants_node_control` | True when the customer says they prefer instances they control or control over node count and parallelism, without naming an instance type, plan or node count. These two are recommendation signals, not requirements. |

## Serverless checks

| Check | Needs | How to verify | Fact |
|---|---|---|---|
| S0 own code | A Hub model and a customization technique | `byo` is false | `byo` |
| S1 region | A region where serverless customization runs | Compare the job's region with `../planning/references/region-availability.md` | `serverless.region_ok` |
| S2 offered | The model and technique are offered by serverless customization | The technique is in the output of `../finetuning-technique/scripts/get_recipes.py <model> SageMakerPublicHub`, and the model passed `model-selection`'s customization filter | `serverless.offered` |
| S3 length | The longest row fits the serverless maximum for the model and technique | Read the maximum for the model's row and the technique and training type's column in the [sequence-length table](https://docs.aws.amazon.com/sagemaker/latest/dg/customizing-models-sequence-lengths.html). A `*4K` entry is 4096 tokens. A dash means serverless does not offer that combination, so S2 is false. `K` is 1024. | `serverless.max_sequence_tokens` |
| S5 settings | Every setting the customer asks for is a parameter of the serverless recipe | Match each requested setting against the names in `list_hyperparameters(model_name, technique, training_type)` (`overview.md` Section 1.2.1). List the settings that do not appear. | `serverless.unsupported_settings` |
| S6 compute | Service-managed compute meets the customer's compute needs | `customer.compute_requirements` and `customer.requested_instance_types` are empty, `customer.explicit_serverful` is false, and `customer.requested_nodes` is null | the four `customer` fields |

`serverless.config` is the serverless config as `finetuning` builds it (model, technique, training type, hyperparameters). Fill it for the pick only if serverless is eligible.

S4, the training dataset's size, is a recommendation signal, not a requirement. The script computes row-epochs (the training rows × 0.9, the share serverless trains on, × the job's epochs) and adds `row_count` to `signals` when they reach the technique's value, so serverful is recommended when both options are eligible. The values live only in `ROW_EPOCH_THRESHOLDS` in `scripts/choose_compute.py`; the prepared config reports the one that applied as `row_count_threshold` (technique, threshold, epochs, row-epochs).

Fill `technique` and, when the customer or the serverless config sets them, `epochs`; otherwise the script uses the default epochs. A technique with no threshold gets no S4 signal. Do not apply a threshold yourself, even with every figure given; `scripts/choose_compute.py` applies it, and you read `row_count_threshold` from the prepared config. It never makes either option ineligible.

Fill `dataset_rows` with the training rows (the training partition after any split) and `dataset_rows_source` with where the number came from. Do not read or count the dataset yourself (`references/compute-row-length.md`):

- `customer`: the count the customer gave.
- `dq_report`: the row count (`total_samples`) in the dataset-quality `aggregate/quality_report.json` for this data, the same report the row length comes from; it stays valid as an upper bound after a step that only drops rows.
- null when neither is available: the signal does not fire, and say the row count is unknown.

## Serverful checks

| Check | Needs | How to verify | Fact |
|---|---|---|---|
| H search | The job is a training run with fixed hyperparameter values | `customer.hpo_requested` is false. When it is true, serverful is not eligible, because this reference has no validated workflow for a serverful hyperparameter search: skip F1 to P3 and their lookups. | `customer.hpo_requested` |
| F0 start | The job starts from a Hub base model, not a model package | `customer.starts_from_model_package` is false. When it is true, serverful is not eligible: the reason is that this reference has no validated workflow for starting a serverful job from a model package. Offer no way to continue from the package on serverful compute, in any form: not running it anyway, not the customer's own training script that loads the package, and not best-effort code. For serverful, offer only a fine-tune of the base model, or stopping. Serverless, when it is eligible, is still offered: it continues from the package. | `customer.starts_from_model_package` |
| F1 region | SageMaker training jobs run in the region | Step F2's read of the Hub document succeeds in the job's region. A region error from that call makes F1 false. Any other error is reported, not treated as F1. | `serverful.region_ok` |
| F2 recipe | The model has a Hub recipe for the technique and training type | List the recipes with the SDK: `AWS_REGION=<region> python -c 'import json; from sagemaker.train import <Trainer>; print(json.dumps(<Trainer>.list_serverful_recipes("<model>", training_type="<LORA or FULL>")))'`, where `<Trainer>` is `SFTTrainer`, `DPOTrainer`, `RLVRTrainer` or `RLAIFTrainer` for the technique, and keep the output. Each entry carries `name`, `family`, `technique`, `training_type`, `sequence_length_tokens`, `supported_instance_types` and `instance_count`, the fields the script reads. A model with no recipe for the technique and training type gets an empty list, and F2 fails. | `serverful.recipes` |
| F3 length | The longest row fits the recipe's sequence length, when that length is the ceiling | The script compares `longest_row_tokens` with each recipe's `sequence_length_tokens` and keeps the recipes that fit. When `serverful.recipe_length_is_ceiling` is false, a recipe that is too short stays, and the prepared config says the job raises the length. Say the recipe's length is its default, not a limit of serverful training. | `serverful.recipe_length_is_ceiling` |
| F4 nodes | The job fits the node count the recipe was tested with | The script compares `customer.requested_nodes` with each recipe's `instance_count`. | none (script) |

## Preference list inputs

| Step | What it builds | How to gather it | Fact |
|---|---|---|---|
| P1 candidates | Each recipe's instance types and the count each needs | The recipe's `supported_instance_types` come from the F2 output. For recipe sizing, read the recipe template (`SmtjRecipeTemplateS3Uri` in the Hub document) and set the GPUs per node the recipe is sized for to its `trainer.devices` (not times `trainer.num_nodes`; the node count stays the recipe's tested count). For each instance type in the candidates, read its GPU count with `aws ec2 describe-instance-types --region <region> --instance-types <type without the ml. prefix> --query 'InstanceTypes[].GpuInfo.Gpus[].Count'`. Leave the sizing out when the template does not name them. The script uses the recipe's tested count, and drops an instance type with fewer GPUs than the recipe's per-node figure: it never offers more, smaller instances to reach the recipe's GPUs. | `serverful.recipe_gpus_per_node`, `serverful.gpus_per_instance` |
| P1 named off-list types | An instance type the request names that a verl recipe does not list, which `scripts/choose_compute.py` adds for a verl recipe only | Add the GPU count of each such type with quota above 0 in `capacity.quotas` to `serverful.gpus_per_instance`. It is listed only when the recipe's `serverful.recipe_gpus_per_node` is set too and the type's GPU count covers it, at the recipe's tested node count, never as more, smaller instances. A type the request does not name is never added. | `serverful.gpus_per_instance` |
| P2 plans, P3 quota | Training plans and training-job quota | Run `python scripts/list_serverful_capacity.py --region <region> > <project-dir>/manifests/capacity.json`. It reads `ListTrainingPlans` (Active and Scheduled) and every page of the "for training job usage" quotas (it follows `NextToken` and retries a throttled page with backoff), and prints the facts under `capacity`; use that file as `capacity` in the facts. Do not read the quotas with a raw `aws service-quotas list-service-quotas` call, and never keep only its first page. When the script reports that it cannot find credentials, save the CLI output instead, with `AWS_RETRY_MODE=adaptive AWS_MAX_ATTEMPTS=10`, without `--max-items`, `--page-size` or `--no-paginate`: `aws sagemaker list-training-plans --region <region>` to `<project-dir>/manifests/training-plans.json` and `aws service-quotas list-service-quotas --service-code sagemaker --region <region>` to `<project-dir>/manifests/quotas.json`, then run the script with `--plans-file` and `--quotas-file` on them (it refuses a quotas file that carries a `NextToken`). `scripts/choose_compute.py` then keeps the Active plans that target training jobs, whose instance type is a candidate and that have enough free instances. A Scheduled plan has not started: it never backs an entry, picks the recipe or makes serverful the recommendation, and it appears only in `serverful.scheduled_plan_notice` when it could hold one of the chosen recipe's types. Running jobs' use of the quota is not subtracted. | `capacity` |

When `list-training-plans` is denied, usually because the role lacks `sagemaker:ListTrainingPlans`, tell the customer and continue with quota only: save `{"TrainingPlanSummaries": []}` as the plans file. Whenever the capacity output carries a `plans_error`, tell the customer the training plans could not be read, with that line, before showing any option. `references/compute-prepared-config.md` says how the list is built from these facts.

For a request that brings its own script or image, set `byo` to true, skip F2 to F4, and put the instance types the customer named in `serverful.byo_instances` as `{"instance_type", "instance_count"}` entries. `serverful.region_ok` and `serverful.recipes` may be left out: the script counts an unset `region_ok` as available for such a job, and set it to false only when F1 shows training jobs are not offered in the region.
