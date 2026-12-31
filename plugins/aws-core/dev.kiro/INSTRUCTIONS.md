# AWS Core

This power helps you build, deploy, and operate applications on AWS.

## What it provides

- The AWS MCP Server (`aws-mcp`), with tools such as `aws___search_documentation`,
  `aws___retrieve_skill`, and `aws___call_aws`. Prefer it over the local AWS CLI
  for AWS interactions.
- Skills for infrastructure as code (CDK, CloudFormation), serverless, containers,
  databases, IAM, Amazon Bedrock, observability, messaging, AWS SDKs, cost, and
  Well-Architected reviews. Load the skill that matches the task.
- The `aws-agent-rules` steering file with standing rules for AWS work. Read it
  before starting an AWS task.

## Where to start

For any AWS task, call `aws___search_documentation` with topic `agent_skills`
and load the matching skill with `aws___retrieve_skill`, or use the bundled
skill of the same name.
