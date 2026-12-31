# Fallback Instance Types

Step 4c of the main workflow (`../overview.md`): the instance types that back up the chosen type of a new endpoint. A
step named here without a file is a step of the main workflow.

**Reserved capacity first.** For a new JumpStart endpoint, run `reserved-capacity.md` before
choosing fallbacks. When Step 0B already ran it for this hand-off, use that outcome (the reservation the user kept,
or on-demand capacity) and do not run it again. When it records a reservation, skip the rest of this step
(`reserved-capacity.md` Step 3 says why).

Fallback instance types (at most 4) apply to a new endpoint of these kinds:

- JumpStart, without `DEPLOY_INSTANCE_TYPE`
- fine-tuned OSS `single-model`, with `new` and without `INSTANCE_OVERRIDE`
- fine-tuned OSS `multi-adapter` from a LoRA model (_How to check if a model was LoRA or FFT fine-tuned_ in
  `../overview.md`), with `new` and without `INSTANCE_OVERRIDE`
- fine-tuned Nova

SageMaker provisions each instance on the first type, in priority order, that it can provision
([instance pools](https://docs.aws.amazon.com/sagemaker/latest/dg/realtime-endpoints-heterogeneous.html)), serves each
type with the hosting configuration published for it, and spreads requests across the types it provisions.

Cell 2's `INSTANCE_PROVISION_TIMEOUT_SECONDS` (1200 by default, 300 to 3600) sets the variant's
`VariantInstanceProvisionTimeoutInSeconds`: how long SageMaker keeps trying for capacity across the pools before the
deployment fails, not counting model download or container startup. 1200 is the starting value AWS gives for large GPU
instance types ([instance fallback](https://aws.amazon.com/blogs/machine-learning/capacity-aware-inference-automatic-instance-fallback-for-sagemaker-ai-endpoints/)).

Pools are set only when this deployment creates the endpoint, never on `add` or `replace`. A full fine-tune (FFT) on a
Multi-Adapter Endpoint gets no fallbacks (`FALLBACK_INSTANCE_TYPES = []`): the SDK builds the per-type component
specifications only for a LoRA model. On a Multi-Adapter Endpoint every type in the pool runs one container, so each
fallback must meet both of these, and the SDK raises `ValueError` in Cell 4 otherwise:

- **GPU count:** the chosen type's count. Read each type's count with
  `aws ec2 describe-instance-types --instance-types <instance-type> --query "InstanceTypes[0].GpuInfo.Gpus[0].Count"`
  (`<instance-type>` without the `ml.` prefix), never from the instance name, because names do not encode it
  consistently across families (`g6e.12xlarge` has 4, `g6e.48xlarge` and `p5.48xlarge` have 8). A type for which this
  returns `None` has no `GpuInfo` (Neuron types such as `trn1` and `inf2`) and is not a candidate.
- **Container:** the `DeploymentArgs.ImageUri` and `DeploymentArgs.Environment` of its configuration from
  `list_deployment_configs()` (Step 2 of `deploy-oss-sagemaker.md`) equal the chosen type's.
  `list_hosting_configs.py` does not print either, so read them from `list_deployment_configs()` in Python.

- **Candidates:** for JumpStart, the hand-off's `instance_type` and `fallback_instance_types` other than the chosen
  type; for OSS, each instance type of the other
  selectable configurations in Step 2 of `deploy-oss-sagemaker.md` that only one configuration lists, and
  none when another configuration also lists the chosen type; for Nova, the variant's other listed types in Step 2 of
  `deploy-nova-sagemaker.md`.
- **Quota:** before the order, Step 4d reads the quota headroom of the chosen type and every candidate. It removes a
  candidate that does not fit.
- **Order:** price the chosen type and every candidate in one run of the SageMaker endpoint part of
  `pricing/references/inference-pricing.md` for the deploy region, never invent a price, and drop a candidate it
  reports `not_priced_in_region` for. Recommend at most 4 of the cheapest, ordered with the chosen type by ascending
  hourly `rate`; when Step 0B ran the AI Recommendation Job and recommended the chosen type, keep it first and order only the
  others. When pricing cannot be read, or reports no price for the chosen type, say so, keep the chosen type
  first, and order the others in the fallback order Step 5A of
  `model-selection/references/select-for-deployment.md` defines (GPU count, then instance generation). On a
  Multi-Adapter Endpoint the candidates share one GPU count, so the instance generation alone orders them.
- **Tradeoff:** for each type other than the chosen one, state its tradeoff against the chosen type: its GPU count and
  model, its hourly price and that it bills at that rate while it serves, and, as Step 2 of the OSS or Nova reference
  gives them, its tensor-parallel degree and rough throughput (OSS) or context length and concurrency (Nova).
- **Confirmation:** the user confirms the types, or drops any but the chosen one, in the pathway's configuration
  summary. The first remaining type is priority 1: Cell 2 sets it as the instance type (for OSS, Cell 3 applies its
  configuration), and the others, in order, are the fallbacks.
- **While it deploys:** when the deploy cell starts with fallback types, tell the user what SageMaker tries: the types
  in priority order, for at most `INSTANCE_PROVISION_TIMEOUT_SECONDS` in total. Say that a capacity failure on each
  type leads to the other ways forward (`capacity-error.md`).
- **Retry:** a retry on another instance type or configuration applies this step again for it, without the types that
  failed.
