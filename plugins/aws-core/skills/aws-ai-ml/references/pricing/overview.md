# Pricing

Reads on-demand prices from the AWS Price List Query API and turns them into the cost of using or training a model in one region. This is a shared reference with no routing row of its own, for a step that needs a price. Two parts, each with its own reference and script:

- **Inference** ([references/inference-pricing.md](references/inference-pricing.md)): a model Bedrock hosts, billed per input and output token, and a SageMaker real-time endpoint, billed per instance-hour while it runs.
- **Training** ([references/training-pricing.md](references/training-pricing.md)): SageMaker serverless model customization: fine-tuning, evaluation, multi-turn RFT, and data generation.

## Prerequisites

- AWS credentials allowed to call `pricing:GetProducts`, the API that reads every price. To name a Bedrock model its name table does not hold, the inference script also calls `pricing:GetAttributeValues` and `bedrock:GetFoundationModel`. All three are read-only and cost nothing; the two `pricing:` actions have no resource type, so a policy grants them on `"Resource": "*"`.
- Python 3 with boto3. The Price List Query API has no SageMaker Python SDK support, so both scripts call it through boto3. The commands in this reference run from the `aws-ai-ml/references/` directory.
- The region to price: the region the calling skill passes; when it passes none, the region already given in this conversation, then the `region` of the run's `resolve-role-and-bucket` run-log entry, then the AWS CLI's configured region (`aws configure get region`). When none of these gives one, ⏸ ask the user which region they will run in. Prices can differ by region, so price the region the user will run in.

## Choose the part

The agent determines the part from what the user is pricing:

- A Bedrock model, a SageMaker endpoint, or the volume at which one model costs the same on the two routes: read [references/inference-pricing.md](references/inference-pricing.md).
- A fine-tuning job, an evaluation job, or a data generation job: read [references/training-pricing.md](references/training-pricing.md).
- Pricing both fine-tuning and then serving a model: read both. They are separate costs: a model fine-tuned through serverless customization can be served on a SageMaker endpoint, so price the hosting instance types the calling skill gives. Bedrock hosting of a fine-tuned model is not priced here (see Out of Scope).

## Rules

- The prices this reference gives come from a script's output in this session, with their region, unit, and source. The scripts report every rate exactly as the Price List publishes it in `rates` or `rate`, an amount (`usd`, a decimal string) and its unit (`unit`, such as `1K tokens`, `1M tokens`, `Hrs`, or `Hours`); `per_1k_tokens` and the estimates are the only conversions. Show an inference rate in the units of "How to show an inference price" in `references/inference-pricing.md`; name the unit shown and say what a derived figure assumes. When a script reports no price, say that no published price was found.
- Estimates are USD decimal strings, like the rates (`"0.00000049"` per unit, `"3.41"` per job). An estimate shows the volume it assumes (tokens per unit, units per month, dataset tokens and epochs, training hours). Use the volume the calling skill passes. For inference, the units a month are the user's stated traffic, never assumed (`references/inference-pricing.md`); the tokens of one unit may be estimated, and are stated so the user can correct them. For training, otherwise state the assumption so the user can correct it.
- Every cost the user sees is a figure a script computed, copied as it printed it, never arithmetic done in the reply. A cost line shows its rate, its quantity, and their total, each with its unit and all from the script's output (an evaluation job: "$0.000035 per 1K input tokens × 72,000 input tokens = $0.0025"). A fixed charge (an endpoint's instance-hours, a per-job minimum) is a line of its own, never folded into a per-token total. A token count is called measured only when a tokenizer counted it; a count from characters or words is an estimate and is called one.
- Write every price and cost as text, exactly as the script printed it (`"0.000035"`, not `3.5e-05`). A form or card shows it as a string, never in a number or decimal field, which rounds a sub-cent price to 0.
- These are on-demand list prices. Say so when the user asks about their bill: discounts, Savings Plans, and taxes are not in them.
- A script that exits 1 prints the AWS error on stderr. `AccessDeniedException` means the credentials cannot call `pricing:GetProducts`: tell the user that permission is missing. A model entry's `price_name_errors` names a call that failed while the script named the model (`references/inference-pricing.md`, Bedrock Step 3).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Bedrock batch, flex, and priority service tiers, prompt-caching rates, Provisioned Throughput, and reserved capacity
- Bedrock models with no per-token rate, priced only per image, video second, audio minute, or request
- SageMaker Serverless Inference (billed per GB-second of memory), Asynchronous Inference, and Batch Transform
- SageMaker training jobs on dedicated instances, HyperPod, and SageMaker Savings Plans
- Endpoint storage, data transfer, and SageMaker Managed MLflow charges
- Bedrock hosting of a fine-tuned or imported model (a Bedrock custom model or Custom Model Import)
- The user's actual spend to date (AWS Cost Explorer)
- Regions in the AWS China partition. AWS GovCloud (US) prices are published in the commercial Price List, so pricing them needs credentials for the commercial partition
