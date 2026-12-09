# AWS Lambda (standard) — Service Card

## One-liner

Event-driven functions, scale to zero, cheapest for short stateless tasks.

## Best for

Seconds-long, stateless, event-driven agent tasks (single tool call, classification).

## Hard limits

- Execution timeout: 30 minutes for on-demand Event Functions (synchronous, asynchronous and
  event source mapping invocations alike) in commercial Regions (raised from 15 minutes in 2026-11,
  [announcement](https://aws.amazon.com/about-aws/whats-new/2026/11/aws-lambda-30-minute-ondemand-event-functions/)).
  Anything longer per invocation eliminates plain Lambda.
- Compute: up to 10,240 MB of memory (about 6 vCPU) per function. `compute_tier: medium`
  (more than 6 vCPU or 10 GB, up to 8 vCPU / 32 GB), `heavy_non_gpu` and `gpu` all eliminate
  plain Lambda.

## Six dimensions

- Identity: IAM
- Observability: CloudWatch
- Guardrails: bring-your-own + Bedrock Guardrails
- Scaling: automatic, scale to zero
- Tool/Gateway: AgentCore services available as add-ons
- Protocols: invoke / function URL

## Tradeoffs

30-minute hard cap; no long sessions, no cross-session memory without external state.
Hands off to the source-platform migration skill (`gcp-to-aws` or `heroku-to-aws`) for compute-layer config.

## Lambda Managed Instances (variant, not scored)

Lambda Managed Instances (LMI) run Lambda functions on EC2 instances in the user's account
while AWS handles provisioning, patching and scaling. Scoring treats a Lambda win as plain
Lambda; mention LMI as a variant in the recommendation only when one of these holds:

- Steady, hot traffic where per-invocation pricing adds up: LMI bills EC2 capacity (Savings
  Plans and Reserved Instances apply) and runs several requests per execution environment.
- Asynchronous or event-source-mapping jobs that need more than 30 minutes: LMI allows up to
  90 minutes for those ([announcement](https://aws.amazon.com/about-aws/whats-new/2026/09/aws-lambda-90-minute-function/)),
  while synchronous calls get 30 minutes
  ([announcement](https://aws.amazon.com/about-aws/whats-new/2026/11/aws-lambda-30-minute-ondemand-event-functions/)).
- GPU inference on a Lambda programming model.

LMI can scale execution environments to zero when idle (`MinExecutionEnvironments = 0`,
[announcement](https://aws.amazon.com/about-aws/whats-new/2026/11/aws-lambda-managed-instances-scale-to-zero/)),
but scaling back up provisions capacity, so spiky, latency-sensitive traffic still fits
on-demand Lambda better. LMI does not change the session limits: an interactive agent session
longer than 30 minutes still goes to AgentCore, Lambda MicroVMs or a container runtime. Do not
quote LMI prices; point to [AWS Lambda pricing](https://aws.amazon.com/lambda/pricing/).

## Serving & security notes

Entry: handler function invoked via invoke API or function URL; event-source wiring as needed. IAM: execution role with `bedrock:InvokeModel` (model-bearing units only — a model-less unit omits it) + service-specific permissions. Networking: public service endpoints over TLS; VPC endpoints only if policy demands.
