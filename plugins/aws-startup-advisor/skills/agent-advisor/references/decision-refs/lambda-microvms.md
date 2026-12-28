# Lambda MicroVMs — Service Card

## One-liner

Firecracker microVM compute with full process-level suspend/resume, up to
16 vCPU / 32 GB, multi-port / gRPC, near-instant snapshot start. A compute
primitive, not an agent platform.

## Best for

Long interactive sessions with idle periods (suspend preserves memory + processes),
heavy non-GPU compute (>8 vCPU, above the AgentCore microVMs V2 cap), multi-port / gRPC / per-session URL workloads,
sub-second cold starts.

Against Nitro Sandboxes (ECS Managed Instances tasks, EKS pods, or EC2 with Firecracker):
both give a VM boundary per workload. Lambda MicroVMs manages the instances and
networking; Nitro Sandboxes run on instances you own, which buys instance-type choice,
bin-packing, Capacity Reservations, and a confidential mode with attestation.

## Hard limits (verify via MCP — volatile)

- Session cap: 8h (max 28,800s) — same as AgentCore microVMs; AgentCore's
  Instances compute type goes to 14 days, MicroVMs has no equivalent
- Max compute: up to 16 vCPU / 32 GB
- Launch rate: RunMicrovm 5 TPS, NOT adjustable (hard scaling weakness)
- Account memory cap: ~1,024 GB in select regions
- FedRAMP: unknown (verify)

## Lifecycle

Hooks: /ready, /launch, /resume, /suspend, /terminate. Hook failure/timeout terminates the VM.

## Six dimensions

- Identity: bring-your-own (JWE tokens, port-scoped)
- Observability: you instrument (no built-in OTEL)
- Guardrails: bring-your-own
- Scaling: 5 TPS launch (hard cap); memory-bound concurrency
- Tool/Gateway: not an agent platform; pair with AgentCore Gateway if needed
- Protocols: HTTP/2, WebSocket, gRPC, SSE; per-MicroVM URL

## Tradeoffs

Not agent-purpose-built (no /invocations contract, no built-in services). 5 TPS
launch cap is the decisive weakness for high-volume platforms.

## Shared file storage

Lambda MicroVMs can mount Amazon S3 Files or Amazon EFS file systems without configuring VPC access, as long as the MicroVM and the file system are in the same AWS Region. Outside-VPC access is off by default and limited to the IAM roles and users you grant permission to. Both services support this at no additional charge in all AWS Regions where they are available. [AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/11/amazon-s3-files-mount-agents-outside-vpc/)

## Serving & security notes

Entry: ARM64 handler packaging by default (x86 images are supported, except in Hong Kong, Malaysia, Thailand and Spain; [announcement](https://aws.amazon.com/about-aws/whats-new/2026/11/aws-lambda-microvms-x86-architecture/)) + lifecycle hooks (/ready, /launch, /resume, /suspend, /terminate); event-source wiring as needed. IAM: execution role with `bedrock:InvokeModel` (model-bearing units only — a model-less unit omits it) + service-specific permissions. Networking: per-MicroVM URL over TLS; public service endpoints OR private connectivity via AWS PrivateLink VPC Endpoints (for MicroVM control-plane API calls and per-MicroVM HTTP endpoint connections), available in all regions where Lambda MicroVMs is available.

For workloads that require control over encryption keys, specify an AWS KMS customer managed key when creating the MicroVM image or running the MicroVM. Lambda uses the key to encrypt the MicroVM image, the image's environment variables, and the payload passed to the MicroVM run hook. Customer managed key support is limited to the Regions listed in the announcement, so confirm the deployment Region before relying on it. The key must be a symmetric KMS key in the image's Region, referenced by key ARN or alias ARN. Lambda MicroVMs uses no KMS grants, so the key policy must allow the principal that creates images, the principal that runs MicroVMs and the Lambda service principal to use the key; otherwise the request fails ([encryption guide](https://docs.aws.amazon.com/lambda/latest/dg/microvms-encryption.html)). [AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/11/lambda-microvms-customer-managed-keys/)
