---
name: agents-connect
description: >
  Use when connecting an AgentCore Runtime or Harness to external APIs, MCP
  servers, Lambda tools, or OpenAPI services through Gateway, or controlling
  Gateway tools with Cedar policies. Covers Gateway targets, API keys, OAuth,
  outbound credentials, and policy engines, plus the AWS Marketplace
  connector for finding paid x402 APIs and agents ("AWS Marketplace
  connector", "find paid APIs"). For inbound Runtime auth use
  agents-harden; for private VPC networking use agents-build.
allowed-tools: Read Grep Glob Bash
metadata:
  type: skill
  version: "1.0.0"
  author: aws-agentcore
  requires-cli: ">=1.0.0"
---

# connect

Connect an agent to external tools through AgentCore Gateway and choose outbound authentication for each target.

## When to use

- Connect an external MCP server, Lambda function, OpenAPI service, or another project Runtime.
- Add an API key or OAuth credential provider.
- Restrict tool calls using Cedar policies; load [references/policy.md](references/policy.md).
- Let the agent search AWS Marketplace for paid x402 APIs and agents it can pay for; load [references/aws-marketplace-connector.md](references/aws-marketplace-connector.md).

For an app calling your agent, use [agents-build integration](../agents-build/references/integrate.md). For a new MCP server project, use `agents-get-started`.

## Process

### 1. Check CLI and project

Run `agentcore --version`; require v1.0.0 or later. If the CLI is older, upgrade with `npm install -g @aws/agentcore@latest` and recheck. Read `agentcore/agentcore.json`. Version 2 is the v1 project format. If it is version 1, commit the project, review `agentcore migrate`, then apply the reviewed plan with `agentcore migrate --yes`.

Locate the project Gateway under `agentCoreGateways` and the Runtime or Harness that will call it. Read `agentcore/aws-targets.json` and choose the deployment target before running status or deploy commands. Carry that target through every subsequent command. If there is no project, first create one using `agentcore create --name <ProjectName> --template empty`, or work in the user's existing project. Do not create a second project without preserving their current work.

### 2. Choose a target

| Service | v1 approach |
|---|---|
| External MCP server | `agentcore add gateway-target --gateway <gateway> --name <target> --endpoint https://.../mcp` |
| Runtime in this project | `agentcore add gateway-target --gateway <gateway> --name <target> --runtime <runtime>` |
| Lambda function by ARN | `--target-configuration file://<target>.json` with `targetType: "lambdaFunctionArn"` |
| OpenAPI service | `--target-configuration file://<target>.json` with `targetType: "openApiSchema"` |
| Curated Knowledge Base or web search connector | `agentcore add gateway-connector --gateway <gateway> --name <target> --connector <connector>`; add `--knowledge-base <id>` for a Knowledge Base |
| AWS Marketplace search (paid x402 APIs and agents) | Not a CLI connector shortcut; see [references/aws-marketplace-connector.md](references/aws-marketplace-connector.md) |
| AWS SDK call using the Runtime's role | Call the AWS SDK directly from agent code |

The v1 shortcut uses `--endpoint` or `--runtime`. The v0 `--type`, `--lambda-arn`, `--schema`, and `--tool-schema-file` flags are gone. For full target configuration, include `name`, `targetType`, and the type's required fields in the JSON file. Do not combine `--target-configuration` with shortcut `--name` or `--outbound-auth` flags; authentication goes inside the JSON object in that form. Run `agentcore add gateway-target --help` when adapting a target schema. `agentcore build` validates a target after its referenced credentials have been deployed.

### 3. Create an authenticated Gateway

Gateway's default authorizer is `NONE`. Set inbound auth deliberately when creating it:

```bash
agentcore add gateway --name MyGateway --authorizer-type AWS_IAM
```

For JWT, pass `--authorizer-type CUSTOM_JWT --authorizer-configuration file://authorizer.json`; use the project's `authorizerConfiguration` shape in the v1 schema. The gateway authorizer controls who can call the Gateway. It does not authenticate the Gateway to a target.

To enable tool search, create the Gateway with both `--protocol-type MCP` and `--enable-semantic-search`:

```bash
agentcore add gateway --name MyGateway --authorizer-type AWS_IAM \
  --protocol-type MCP --enable-semantic-search
```

The CLI rejects `--enable-semantic-search` without `--protocol-type MCP`. Merely calling `x_amz_bedrock_agentcore_search` does not enable search.

### 4. Configure outbound authentication

**Public MCP server:**

```bash
agentcore add gateway-target \
  --gateway MyGateway --name WeatherTools \
  --endpoint https://mcp.example.com/mcp --outbound-auth none
```

**OAuth MCP server:** register the client credential, then reference it by name:

```bash
agentcore add credentials oauth \
  --name WeatherOAuth \
  --client-id <client-id> \
  --discovery-url https://auth.example.com/.well-known/openid-configuration \
  --scopes read write \
  --client-secret file://<local-secret-file>
agentcore add gateway-target \
  --gateway MyGateway --name WeatherTools \
  --endpoint https://mcp.example.com/mcp \
  --outbound-auth oauth --credential-name WeatherOAuth \
  --scope read --scope write
```

The CLI rejects inline `--client-secret` and `--api-key` values. Use a local secret file, `-` for stdin, or the matching `--client-secret-reference` / `--api-key-secret-reference` with an existing Secrets Manager secret. Keep local secret files out of git. Check `agentcore add credentials oauth --help` for vendored OAuth configuration.

**API key provider:**

```bash
agentcore add credentials api-key --name MyAPIKey --api-key file://<local-secret-file>
```

For a complete OpenAPI target, put the provider name in `outboundAuth` in its JSON configuration:

```json
{
  "name": "MyAPI",
  "targetType": "openApiSchema",
  "schemaSource": {"inline": {"path": "specs/api.json"}},
  "outboundAuth": {"type": "API_KEY", "credentialName": "MyAPIKey"}
}
```

```bash
agentcore add gateway-target --gateway MyGateway --target-configuration file://my-api-target.json
```

For an existing Lambda, use the complete configuration form:

```json
{
  "name": "MyTools",
  "targetType": "lambdaFunctionArn",
  "lambdaFunctionArn": {
    "lambdaArn": "arn:aws:lambda:us-east-1:123456789012:function:my-tools",
    "toolSchemaFile": "tools.json"
  }
}
```

Do not add `outboundAuth` to a `lambdaFunctionArn` target: the gateway role invokes Lambda through IAM. Scope that role to the intended function.

### 5. Build, deploy, and wire the agent

```bash
# First deployment when aws-targets.json has no entries:
agentcore deploy --region <region>
agentcore status --target default --json

# For an existing target instead, use:
agentcore deploy --target <target>
agentcore status --target <target> --json
```

If the project has no new credential providers, run `agentcore build` before deploying. With a new provider referenced by a Gateway target, the first `agentcore build` can fail because the provider has no deployed ARN yet; `agentcore deploy` provisions the credential before building the stack. Run `agentcore build` after that first deploy.

On the first deploy, the CLI creates the default target using the effective AWS account and region. `--region` does not change an existing target's region. `agentcore status --target <target> --json` reports the deployed Gateway ARN, but not its URL. Take the Gateway ID after `gateway/` in that ARN and run `agentcore gateway get --id <gateway-id> --region <target-region> --json` to read its `gatewayUrl`. The deployed Runtime receives the same value as `AGENTCORE_GATEWAY_<UPPERCASE_NAME>_URL`; check the exact name in its generated README or environment. A Gateway created with `--protocol-type MCP` has a URL that already ends in `/mcp`. The default Gateway (`protocolType: "None"`) has a bare origin: append `/mcp` for an MCP client, or calls return `UnknownOperationException`. In local `agentcore dev`, this deployed URL is absent unless supplied explicitly, so guard for it.

The agent framework still needs MCP client wiring to discover and call the Gateway's tools. For a Strands Runtime calling an `AWS_IAM` Gateway, sign requests with SigV4 through `mcp-proxy-for-aws` (`uv add mcp-proxy-for-aws` in the agent directory):

```python
import os
from mcp_proxy_for_aws.client import aws_iam_streamablehttp_client
from strands.tools.mcp import MCPClient

gateway_url = os.environ.get("AGENTCORE_GATEWAY_MYGATEWAY_URL")
if gateway_url:  # unset under agentcore dev unless added to agentcore/.env.local
    gateway_url = gateway_url.rstrip("/")
    if not gateway_url.endswith("/mcp"):
        gateway_url += "/mcp"  # default protocolType "None" Gateway
    tools.append(MCPClient(lambda: aws_iam_streamablehttp_client(
        endpoint=gateway_url,
        aws_service="bedrock-agentcore",
        aws_region=os.environ.get("AWS_REGION"),
    )))
```

For a `CUSTOM_JWT` Gateway, send the caller's access token as a bearer header instead:

```python
from mcp.client.streamable_http import streamablehttp_client

tools.append(MCPClient(lambda: streamablehttp_client(
    gateway_url, headers={"Authorization": f"Bearer {access_token}"},
)))
```

`tools` is the list the Strands template passes to `Agent(tools=tools)`. To list a default Gateway's tools before wiring the agent, run `agentcore invoke --gateway MyGateway --target <target> --path /mcp --payload '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'`.

A Harness uses a Gateway tool entry in `app/<harness>/harness.yaml`, referencing the deployed Gateway ARN. Its config and a Runtime's MCP client code are different paths; use the one matching the project.

### 6. Verify and troubleshoot

- Inspect `agentcore status --target <target> --json` and `agentcore gateway target list --gateway-id <deployed-gateway-id> --region <target-region> --json` for deployed resources.
- For a Runtime error, use `agentcore logs runtime --name <runtime> --target <target> --since 1h --level error`; for a Harness, use `agentcore logs harness --name <harness> --target <target> --since 1h --level error`.
- Compare the target's `outboundAuth` type and credential name with its provider in `agentcore.json`. A Gateway URL alone does not tell you the outbound auth state.
- For Cedar authorization, load [references/policy.md](references/policy.md).

Direct API calls from agent code are suitable when the service has no Gateway target shape or the AWS SDK already uses the Runtime's IAM role. For API keys and OAuth in code, register providers with `agentcore add credentials api-key` or `oauth`, then use the AgentCore Identity SDK decorators. The deployed Runtime obtains providers through Identity; local development may need `agentcore/.env.local`. Do not place secrets in Runtime environment variables.
