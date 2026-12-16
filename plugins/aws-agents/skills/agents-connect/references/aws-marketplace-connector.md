# AWS Marketplace connector

Give your agent a way to find paid APIs and agents in AWS Marketplace at run time. You add a Gateway target that uses the built-in AWS Marketplace connector. The gateway then exposes three read-only MCP tools, and your agent goes from a plain-language search to a callable endpoint and its x402 payment details. You don't write a Lambda function, an MCP server, or the tool schemas.

| Tool | What it returns |
|---|---|
| `SearchListings` | Ranked AWS Marketplace listings that accept x402. Each one has a `listingId` and a `productId`. |
| `GetListing` | Detail about one listing: description, categories, pricing, reviews, and offers. Optional. |
| `ListFulfillmentOptions` | A product's callable endpoint URL, how it authorizes calls, and its payment protocols. |

The connector only finds sellers. To pay one, the agent uses AgentCore Payments. See [Step 5](#step-5-pay-for-what-the-agent-finds).

Source: [AWS Marketplace as Connector Target](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-connector-aws-marketplace.html) and [Add a Connector target with AWS Marketplace](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-add-target-api-target-config.html#gateway-add-target-api-connector-aws-marketplace).

## When to use

- The agent should find a third-party API or agent for a task, such as web search or data enrichment, and pay for it per request
- You don't want to hard-code each paid integration
- The developer asks which paid APIs their agent can use, or how to connect the agent to AWS Marketplace

## Step 1: Check the prerequisites

- **A gateway.** Use the project's gateway, or create one (see [Create an authenticated Gateway](../SKILL.md#3-create-an-authenticated-gateway)). The connector works in every commercial AWS Region where AgentCore Gateway is available, but not in the China Regions.
- **The CLI can't add this target.** `agentcore add gateway-connector` (through at least AgentCore CLI 1.7) offers only the `bedrock-knowledge-bases` and `web-search` connectors. Create the gateway with the CLI if you like (`agentcore add gateway --name <name> --authorizer-type AWS_IAM`, then `agentcore deploy --target <target>`), and add the target with the AWS CLI or boto3 as shown in Step 3.
- **A Region for payments.** AgentCore Payments is available in fewer Regions than Gateway. If the agent will pay for what it finds, pick a Region where both are available, or set the payment manager's Region explicitly in the payment code (Step 5).

## Step 2: Let the gateway's service role call AWS Marketplace

The gateway calls AWS Marketplace with its service role. Find the role:

```bash
aws bedrock-agentcore-control get-gateway --gateway-identifier <GATEWAY_ID> \
  --query roleArn --output text --region <REGION>
```

For a project gateway, `agentcore status --target <target> --json` lists the gateway's `arn`. The gateway ID is the last part of the ARN, after `gateway/`.

Add this inline policy to the role. Remove the actions for any operation you don't expose. Catalog ARNs have no Region or account ID.

```bash
aws iam put-role-policy --role-name <GATEWAY_ROLE_NAME> --policy-name AwsMarketplaceConnector \
  --policy-document '{
    "Version": "2012-10-17",
    "Statement": [{
      "Sid": "AwsMarketplaceDiscovery",
      "Effect": "Allow",
      "Action": [
        "aws-marketplace:SearchListings",
        "aws-marketplace:GetListing",
        "aws-marketplace:ListFulfillmentOptions"
      ],
      "Resource": [
        "arn:aws:aws-marketplace:::catalog/AWSMarketplace/listing/*",
        "arn:aws:aws-marketplace:::catalog/AWSMarketplace/product/*"
      ]
    }]
  }'
```

The role's trust policy must allow `bedrock-agentcore.amazonaws.com`, as for any gateway service role. A role that the AgentCore CLI created already does.

## Step 3: Add the target

List each operation you want as a tool in `configurations`. Each entry needs an empty `parameterValues` object, because the connector has no parameters to pin. Include all three for the full search-to-endpoint flow. `GetListing` is optional. Pin `version` to keep the tool schemas stable. If you omit it, the target uses the connector's current default version.

```bash
aws bedrock-agentcore-control create-gateway-target \
  --gateway-identifier <GATEWAY_ID> \
  --name marketplace \
  --target-configuration '{
    "mcp": {
      "connector": {
        "source": {"connectorId": "aws-marketplace", "version": "1.0.0"},
        "configurations": [
          {"name": "SearchListings", "parameterValues": {}},
          {"name": "GetListing", "parameterValues": {}},
          {"name": "ListFulfillmentOptions", "parameterValues": {}}
        ]
      }
    }
  }' \
  --credential-provider-configurations '[{"credentialProviderType": "GATEWAY_IAM_ROLE"}]' \
  --region <REGION>
```

The boto3 call is `create_gateway_target` on the `bedrock-agentcore-control` client, with the same `targetConfiguration` and `credentialProviderConfigurations`.

To let the agent sort search results, add `sortBy` and `sortOrder` to the `SearchListings` entry's `parameterOverrides` with `visible` set to `true`. To change the exposed operations later, call `update-gateway-target` with the new `configurations` list.

**A target you add this way isn't in the AgentCore CLI project.** `agentcore deploy` leaves it and the inline policy alone. Before you remove the gateway or tear the project down, delete the target (`delete-gateway-target`) and the inline policy (`delete-role-policy`) yourself, then remove the project's resources.

## Step 4: Verify the tools

Poll until the target is `READY`:

```bash
aws bedrock-agentcore-control get-gateway-target --gateway-identifier <GATEWAY_ID> \
  --target-id <TARGET_ID> --query status --output text --region <REGION>
```

Then `tools/list` on the gateway's MCP endpoint returns one tool per configured operation, named `<target-name>___<operation>`: `marketplace___SearchListings`, `marketplace___GetListing`, and `marketplace___ListFulfillmentOptions`. The MCP endpoint is the gateway URL ending in `/mcp`. A gateway created with `--protocol-type MCP` returns a `gatewayUrl` that already ends in `/mcp`; for the default gateway (`protocolType` `None`), append it. Don't append it twice: `/mcp/mcp` fails. Connect the agent to the gateway as in [Build, deploy, and wire the agent](../SKILL.md#5-build-deploy-and-wire-the-agent). A gateway with `AWS_IAM` inbound auth needs SigV4-signed requests for the `bedrock-agentcore` service. An AgentCore harness attaches the gateway as an `agentcore_gateway` tool, and its execution role needs `bedrock-agentcore:InvokeGateway` on the gateway ARN.

A quick check from the agent's MCP client:

```json
{"jsonrpc": "2.0", "id": 1, "method": "tools/call",
 "params": {"name": "marketplace___SearchListings", "arguments": {"searchText": "web search API", "maxResults": 5}}}
```

Each result's `content[0].text` is the AWS Marketplace response as a JSON string. When a call fails, `isError` is `true` and `text` describes the error.

## Step 5: Pay for what the agent finds

The agent's flow is:

1. `SearchListings` with what it needs. It reads `listingSummaries[].listingName`, `shortDescription`, and `publisher.displayName`, and takes the `productId` from `listingSummaries[].associatedEntities[].product.productId`.
2. Optionally, `GetListing` with the `listingId` for more detail.
3. `ListFulfillmentOptions` with the `productId`. Each `fulfillmentOptions[].apiFulfillmentOption` has `endpoints[].endpointUrl`, `endpoints[].authorizationTypes` (`PAYMENT_TOKEN`), `endpoints[].estimatedCostDescription`, `endpoints[].schemas[].schemaUrl` (an OpenAPI document, when the seller provides one), and the seller's `usageInstructions`. Read the instructions: they say which paths take `GET` query parameters and which take a `POST` JSON body.
4. Call the endpoint. An unpaid request answers `402 Payment Required` with an x402 version 2 quote whose `accepts` entry has `network` `aws:base`, `asset` `iso4217:USD`, and the price as a decimal `amount` such as `"0.001"`. The agent pays with AgentCore Payments and sends the same request again with the payment token.

Most sellers are plain HTTPS APIs. If `endpoints[].integrationProtocols` lists `MCP` or `A2A`, the endpoint is an MCP server or an agent; follow the seller's instructions for it.

For step 4, use the **agents-build** skill's [AWS Billing path](../../agents-build/references/payments/microtransactions.md#aws-billing-path). With an AWS Billing connector, the charges go on the AWS bill of the account that owns the payment manager, so there's no wallet to fund. Its `x402_fetch` tool (`scripts/payments/process_payment_tool.py`) pays the quote and retries the request. For a path that takes a JSON body, the agent passes `method="POST"` and `json_body`, and the same body goes with the paid retry. A payment session's spending limit caps what the agent can spend.

Tell the developer before the agent pays for anything: the search tools are free, but each paid call spends real money from the payment session, up to its limit.

Create the payment client in the payment manager's Region, not the agent's default Region. The `x402_fetch` tool takes the Region from the manager ARN in `PAYMENT_MANAGER_ARN`; payment code you write yourself must set it explicitly. A client in a Region without AgentCore Payments fails to pay.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| A tool call returns `Access denied. The execution role needs aws-marketplace:SearchListings, ...` | The gateway's service role is missing the Step 2 policy, or the policy leaves out that operation's action. |
| `tools/list` doesn't show a tool | The operation isn't in the target's `configurations`, or the target isn't `READY` yet. |
| `agentcore add gateway-connector` fails with `expected one of "bedrock-knowledge-bases"\|"web-search"` | The CLI doesn't support this connector. Add the target with the AWS CLI or boto3 (Step 3). |
| `tools/list` returns `UnknownOperationException` | The request went to the gateway URL without `/mcp`. |
| `tools/list` returns HTTP 400 `Http operation is not supported for gateway protocol type MCP` | `/mcp` was appended to a URL that already ends in `/mcp`. Use the `gatewayUrl` as is. |
| Search works, but the payment fails with a Region or resource error | The payment client is in a different Region from the payment manager. Set the payment manager's Region explicitly. |
| Removing the project leaves the gateway role or target behind | Delete the target and the inline policy first (Step 3). |
