# Managed Agent Alternatives (awareness, not actively recommended)

Surface these as awareness with tradeoffs when the user is committed to a single provider.

## Claude Managed Agents for Amazon Bedrock (Claude-committed)

- Now in preview on Amazon Bedrock in 14 AWS Regions; built and tuned by Anthropic, run as a
  managed service on Bedrock ([AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/12/claude-managed-agents-amazon-bedrock-preview/)).
- Runs inside the customer's AWS environment: agent data is encrypted at rest, tools and code
  run in the customer's account, access is controlled with IAM, and activity is traced with
  CloudTrail and CloudWatch. Same terms as Anthropic models on Bedrock ([AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/12/claude-managed-agents-amazon-bedrock-preview/)).
- No additional charge; the customer pays for the Claude models and AWS resources used.
- Tradeoffs: preview status (no GA commitments, features and Regions can change); built for
  Claude, and the agent loop is managed by Anthropic rather than code the team owns, so check
  model choice and portability needs before relying on it.
- If the customer needs a GA runtime, multi-model, code export, AgentCore governance
  (Policy, Registry, Gateway), or multi-agent A2A → AgentCore wins.

## Bedrock Managed Agents (OpenAI-committed)

- Now officially announced in preview (Sep 2026) in `us-east-1`, `us-west-2`, and `us-east-2` ([AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/09/bedrock-managed-agents-preview/)).
- Built on a customized OpenAI Agents API, AWS-native, with IAM roles per agent, durable sessions, MCP tool support, and CloudTrail logging of supported API activity ([AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/09/bedrock-managed-agents-preview/)).
- The announcement describes human approval before consequential actions; enforce authorization and any required human review in the application or tool implementation ([security guide](https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai-security.html)).
- During preview, there is no additional charge for BMA beyond underlying AWS resources; pricing may change at general availability. Model inference and example-stack resources, including NAT gateways, still incur charges ([AWS announcement](https://aws.amazon.com/about-aws/whats-new/2026/09/bedrock-managed-agents-preview/), [user guide](https://docs.aws.amazon.com/bedrock/latest/userguide/bedrock-managed-agents-openai.html)).
- If the customer needs model flexibility, governance, or code export → AgentCore wins.

## Rule

Multi-provider or undecided → AgentCore (only option supporting all models natively, no lock-in).
