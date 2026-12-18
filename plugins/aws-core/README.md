# aws-core

The primary plugin for the Agent Toolkit for AWS. This plugin gives your AI coding agent the AWS MCP Server configuration and a curated set of agent skills — everything it needs to build, deploy, and manage applications on AWS.

## Install

### Claude Code

```
/plugin install aws-core@claude-plugins-official
/reload-plugins
```

### Codex

In your terminal:

```
codex plugin marketplace add aws/agent-toolkit-for-aws
```

Then launch Codex and run `/plugins` to browse and install the **aws-core** plugin.

### Kiro

Install it from [kiro.dev/powers](https://kiro.dev/powers/#aws-core). Or, in the Kiro IDE, open the **Powers** panel, choose **Add power from GitHub**, and enter:

```
https://github.com/aws/agent-toolkit-for-aws/tree/main/plugins/aws-core
```

The power adds the AWS MCP Server, the skills, the AWS agent rules as steering, and a secret-safety hook (Kiro CLI 3.9.0 or later).

## What's included

### AWS MCP Server

This plugin configures the [AWS MCP Server](https://docs.aws.amazon.com/agent-toolkit/latest/userguide/understanding-mcp-server-tools.html), a managed server that gives your agent:

- Real-time AWS documentation search through `search_documentation` (no authentication required)
- On-demand skill discovery and retrieval through `retrieve_skill` (no authentication required)
- Authenticated access to any of the 300+ AWS services through `call_aws`
- Sandboxed Python script execution through `run_script`

### Skills

This plugin includes the following default skills:

| Skill | Description |
|-------|-------------|
| billing-and-cost-management | Analyze, monitor, and optimize AWS costs |
| aws-sdk-js-v3-usage | Best practices for the AWS SDK for JavaScript v3 |
| aws-sdk-python-usage | Best practices for the AWS SDK for Python (boto3) |
| aws-sdk-swift-usage | Best practices for the AWS SDK for Swift |
| aws-serverless | Build serverless applications on AWS |
| bedrock | Build with Amazon Bedrock foundation models |
| cdk | Define and manage AWS infrastructure with CDK and CloudFormation |
| cloudformation | CloudFormation deployment, validation, and troubleshooting |
| observability | Monitor applications with CloudWatch |
| containers | Run containerized workloads on AWS |
| storage | Store and manage data with AWS storage services |
| aws-cdk-blocks | Start an app with AWS CDK Blocks (formerly AWS Blocks), or add it to an existing project |
| aws-amplify | Deploy and host websites and web apps with AWS Amplify, with a backend, sign-in and data |
| aws-emulator | Run AWS service APIs locally with AWS Emulator and check whether an app works on it |
| aws-database | Route any AWS database task to the right service and skill |
| aws-well-architected-review | Review a workload against the Well-Architected Framework across all six pillars |
| aws-investigation | Investigate an AWS account from evidence: deployed artifacts, multi-service logs, and data |
| aws-app-monetization | Set up pricing, plans, metering and billing for an app with paying end users using AWS App Monetization |

### Rules files

Recommended AWS rules files are available separately in the [`rules/`](../../rules/) directory of this repository.

## Documentation

- [User guide](https://docs.aws.amazon.com/agent-toolkit/latest/userguide/)
- [AWS MCP Server tools reference](https://docs.aws.amazon.com/agent-toolkit/latest/userguide/understanding-mcp-server-tools.html)
