---
name: aws-sdk-usage
description: "Writes and reviews application code that calls AWS services through the AWS SDK for Java 2.x, the AWS SDK for Python (Boto3), the AWS SDK for JavaScript v3, or the AWS SDK for Swift. Covers dependencies and HTTP clients, credential and region resolution (including SDK use of `aws login` profiles), retries and timeouts, pagination, waiters, error handling, streaming, S3 transfers and presigned URLs, and the high-level DynamoDB clients, including SDK code for one service such as DynamoDB or Kinesis. Applies when code imports software.amazon.awssdk, boto3, botocore, @aws-sdk/client-* or @aws-sdk/lib-*, or Swift modules such as AWSS3, or when a user asks how to call, configure, or debug an AWS API from Java, Python, JavaScript, TypeScript, or Swift. For any Java SDK 1.x to 2.x migration, including a single class, use aws-transform. Not for infrastructure as code (aws-cdk), DynamoDB data modeling (amazon-dynamodb), Bedrock model invocation (amazon-bedrock), or pointing an SDK at AWS Emulator (aws-emulator)."
metadata:
  version: "1"
---

# AWS SDK Usage

## Overview

Guidance for writing and reviewing application code that calls AWS services through the AWS SDK for Java 2.x, the AWS SDK for Python (Boto3), the AWS SDK for JavaScript v3, or the AWS SDK for Swift. The reference files hold only the facts that coding agents tend to get wrong; for everything else, use general SDK knowledge and confirm API details against current AWS documentation. SDK version floors in the reference files come from the SDK changelogs; confirm them when precision matters.

**Works best with** the [AWS MCP server](https://docs.aws.amazon.com/aws-mcp/), which is recommended for sandboxed command execution and audit logging. All guidance also works without it, with standard AWS CLI access.

## Step 1: Identify the language and SDK

| Signal in the code or build files | SDK |
|---|---|
| `software.amazon.awssdk` imports, or `software.amazon.awssdk` dependencies in `pom.xml`, `build.gradle`, or `build.gradle.kts` | Java 2.x |
| `com.amazonaws` service imports, or `com.amazonaws:aws-java-sdk-*` dependencies | Java 1.x (see below) |
| `boto3` or `botocore` imports | Python (Boto3) |
| `@aws-sdk/client-*` or `@aws-sdk/lib-*` imports or `package.json` dependencies | JavaScript v3 |
| Swift modules such as `AWSS3`, or `aws-sdk-swift` in `Package.swift` | Swift |

**Java 1.x:** For any Java SDK 1.x to 2.x migration, including a single class, use the `aws-transform` skill. The `com.amazonaws:aws-lambda-java-*` libraries (for example `aws-lambda-java-core`) are Lambda runtime libraries, not SDK 1.x.

**No existing code (a new project):** use the language the user names. If they don't name one, ask.

## Step 2: Read the references for the SDK

**Java 2.x:** read [`references/java/overview.md`](references/java/overview.md) before writing or changing SDK code. It lists the Java reference files by topic.

**Python (Boto3):** read [`references/python/overview.md`](references/python/overview.md) before writing or changing SDK code. It lists the Python reference files by topic.

**JavaScript v3:** read [`references/javascript/overview.md`](references/javascript/overview.md) before writing or changing SDK code. It lists the JavaScript reference files by topic.

**Swift:** read [`references/swift/overview.md`](references/swift/overview.md) before writing or changing SDK code. It lists the Swift reference files by topic.

## Security considerations

- Never hardcode access keys, secret keys, or session tokens in code, configuration, or tests. Get credentials from a credentials provider: the SDK's default chain, or one the application configures, such as a profile or an assumed role.
- Grant the application's IAM role only the actions and resources the code calls.
- Keep TLS on: use `http://` endpoints only for local testing.
- Never log secrets or credentials.

## Guardrail: where this skill's own files live (MCP vs local install)

This skill can be loaded two ways, and they resolve the skill's own bundled files from different places. Determine how the skill was loaded before reading a reference or running a script:

- **Loaded through the AWS MCP `retrieve_skill` tool:** The skill is not installed on the local filesystem. You MUST fetch each reference or script via `retrieve_skill` with the `file` parameter (e.g. `file="references/java/overview.md"` or `file="references/java/startup.md"`), and run the script from the returned content. Do NOT `file_read` these paths locally; they do not exist on disk.
- **Installed locally** (e.g. `.kiro/skills/aws-sdk-usage/` or `~/.claude/skills/aws-sdk-usage/`): Read and run files from the local skill directory using relative paths.

This distinction applies only to the skill's own packaged files. User data and session artifacts are always read from and written to the user's working directory. Never fetch or write customer data through `retrieve_skill`.
