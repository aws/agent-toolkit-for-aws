---
name: agents-build
description: >
  Use to extend an existing agent project with memory, app integration,
  VPC, multi-agent, migration, model, browser, code interpreter,
  payments, or resource removal. Triggers: "add memory",
  "remember across sessions", "call agent from app", "invoke agent from
  code", "agent auth", "streaming", "VPC", "VPC
  connectivity", "can't reach from VPC", "multi-agent",
  "A2A", "A2A auth", "orchestrator not delegating", "specialist not
  called", "migrate Bedrock Agent", "migration issue", "change model",
  "browser tool", "code
  interpreter", "delete agent", "agentcore remove",
  "cross-account memory",
  "add payments to my agent", "wire payments plugin",
  "x402 or MPP payments", "pay with AWS Billing",
  "accept payments with Amazon Pay, Stripe, or PayPal",
  "checkout with buyer approval".
  External APIs via Gateway: use agents-connect. New project:
  use agents-get-started. CLI/dev-server errors: use agents-debug.
  Runtime x402/MPP payments: use agents-pay. Migration-specific Strands vs
  LangGraph routes here.
allowed-tools: Read Grep Glob Bash
metadata:
  type: skill
  version: "1.0.0"
  author: aws-agentcore
  requires-cli: ">=1.0.0"
---

# build

Add capabilities to your AgentCore agent project.

## When to use

- Adding cross-session memory to your agent
- Calling your deployed agent from a web app, mobile app, or backend service
- Configuring VPC networking for private resources (RDS, internal APIs)
- Building multi-agent systems with orchestrator/specialist patterns
- Migrating an existing Bedrock Agent to AgentCore
- Adding the Browser tool so the agent can navigate websites
- Adding the Code Interpreter so the agent can execute code in a sandbox
- Adding AgentCore Payments so the agent can pay for x402- or MPP-protected APIs, tools, or content, from a stablecoin wallet or with AWS Billing
- Accepting payments from buyers through the agent with Amazon Pay, Stripe, or PayPal (agentic e-commerce)
- Removing individual resources from your project

Do NOT use for:

- Connecting to external tools/APIs via Gateway (OpenAPI specs, Lambda, MCP servers, credentials, policies) → use `agents-connect`
- Scaffolding a new project → use `agents-get-started`
- Deploying or tearing down a deployment → use `agents-deploy`

## Input

`$ARGUMENTS` can be:

- A capability: "memory", "integrate", "vpc", "multi-agent", "migrate", "browser", "code-interpreter", "payments", "teardown"
- A description of what they want: "remember user preferences", "call from React app", "scrape a website", "run pandas in the agent", "delete my agent", "clean up resources"
- Empty — the skill will determine the workflow from context

## Process

### Step 0: Verify CLI version

Run `agentcore --version`. This skill requires v1.0.0 or later; the payments references need v1.4.0 or later.

If older, offer `npm install -g @aws/agentcore@latest` (or `agentcore update`), then verify the new version. For a v0 project (`"version": 1`), commit current work, run `agentcore migrate` to review its plan, and apply the reviewed plan with `agentcore migrate --yes` before following v1 instructions.

### Step 1: Read project context

Read `agentcore/agentcore.json` to understand the current project — its `runtimes`, `harnesses`, `memories`, and other resources. For a Harness, read `app/<harness>/harness.yaml` too.

If `agentcore/agentcore.json` is not found:

1. **Check if the developer is in the wrong directory.** Look for `agentcore/agentcore.json` in parent directories (up to 3 levels). If found, tell them: "Found an AgentCore project at `<path>`. Are you working in that project?"
2. **If no project exists anywhere nearby**, ask what capability they wanted to add. Then offer two paths:
   - "I can walk you through creating a project first and then adding CAPABILITY — want to do that?" (run the get-started flow inline, then continue with the build workflow)
   - "If you already have a project elsewhere, `cd` into it and try again."

Do not just say "go use agents-get-started" and stop — that loses the developer's context about what they actually wanted to do.

### Step 2: Determine the workflow

**Important disambiguation** — before routing to a build reference, check if the prompt is actually a connect or debug concern:

- If the phrase mentions external APIs, Lambda functions, OpenAPI specs, gateways, credentials, MCP servers, or policies → this is `agents-connect`, not build
- If the developer says something is broken (wrong answers, errors, tool failures) → this is `agents-debug`, not build
- Build is for **adding new capabilities** to a working project, not fixing broken ones

Based on the developer's prompt and `$ARGUMENTS`, load the appropriate reference:

| Developer intent | Reference to load |
|---|---|
| Add memory, remember things, user preferences, cross-session | [`references/memory.md`](references/memory.md) |
| Call agent from app, invoke from code, streaming, SDK client, agent URL, execute shell in session | [`references/integrate.md`](references/integrate.md) |
| VPC, private network, RDS, internal API, subnet, security group | [`references/vpc.md`](references/vpc.md) |
| Multi-agent, orchestrator, specialist, A2A, delegation, agent handoff | [`references/multi-agent.md`](references/multi-agent.md) |
| Custom headers from caller to agent, header allowlist, tenant ID/correlation ID/trace propagation | [`references/request-headers.md`](references/request-headers.md) |
| Migrate Bedrock Agent, import agent, move to AgentCore | [`references/migrate.md`](references/migrate.md) |
| Browser tool, web navigation, form filling, scraping, Nova Act, Playwright, live view | [`references/browser.md`](references/browser.md) |
| Code Interpreter, execute code, sandbox, run Python/JS/TS, data analysis in agent, pandas | [`references/code-interpreter.md`](references/code-interpreter.md) |
| Agent pays: x402 or MPP content, 402 Payment Required, Machine Payments Protocol, WWW-Authenticate: Payment, microtransactions, paid API/tool, stablecoin wallet, Coinbase, Stripe Privy, AWS Billing, AWS Marketplace seller, payment manager/connector | [`references/payments/microtransactions.md`](references/payments/microtransactions.md) |
| Buyers pay: accept payments, checkout, sell, merchant, Amazon Pay, PayPal, Stripe card payments, payment intent, buyer approval, agentic e-commerce | [`references/payments/agentic-commerce.md`](references/payments/agentic-commerce.md) |
| Remove one resource from the project | [`references/teardown.md`](references/teardown.md) |
| Tear down a deployed target, clean up, destroy, start fresh | `agents-deploy` teardown workflow |
| Change model, switch model, use Haiku/Sonnet/Nova, different model | Inline — see "Changing the model" below |

If the developer asks about the difference between local dev and deployed (e.g., "why does my memory work after deploy but not locally?"), load [`references/local-vs-deployed.md`](references/local-vs-deployed.md) alongside the specific workflow reference.

Read the matching file into context and follow its Process section step by step — do not summarize.

If the intent is ambiguous, ask the developer which capability they want to add. For payments, if it's unclear whether the agent pays or buyers pay ("add payments", or "Stripe" alone), load [`references/payments/microtransactions.md`](references/payments/microtransactions.md) — its Step 0a asks one question and routes.

### Changing the model

For a Strands Runtime, the model is configured in `app/<RuntimeName>/model/load.py` (the `agent-python-strands` template uses `app/agent/model/load.py`). To change it:

1. Open `app/<RuntimeName>/model/load.py` and read its current `model_id`. That is the scaffolded default for this project; it can change between CLI versions.
2. Choose an available model or inference profile for the target region, then change the `model_id` parameter in the `BedrockModel()` constructor. Check `aws bedrock list-inference-profiles --region <target-region>` for current profile IDs.

```python
# Example: switch to Haiku
return BedrockModel(model_id="global.anthropic.claude-haiku-5-5")

# Example: switch to Nova Lite
return BedrockModel(model_id="us.amazon.nova-lite-v1:0")
```

These IDs are examples; use the profile ID and region available to your account. Cross-region inference profile prefixes (`us.`, `eu.`, `apac.`, `global.`) control where inference runs. Not all models support all prefixes — check the Bedrock inference profiles docs.

After changing the model:

- Verify the model is enabled in your region: AWS Console → Amazon Bedrock → Model access
- For cross-region profiles, enable in all destination regions
- If using `agents-harden`, update the IAM policy to scope to the new model ARN
- Run `agentcore dev` to test locally, then `agentcore deploy` to update the deployed agent

For a Bedrock Harness, edit `app/<HarnessName>/harness.yaml` instead, under `model.bedrockModelConfig.modelId`, then run `agentcore build` and `agentcore deploy`. Other Harness model providers use their corresponding model configuration block. A Runtime model is configured in code.

### Pre-flight: validate any `--name` before generating the CLI command

Check `agentcore add <resource> --help` and the v1 schema for the selected resource's name rules. Resource names differ from project names; do not apply one rule to every resource.

Note: `agentcore create --name` (the project name) has a **stricter 23-char limit** and does not allow underscores. That's covered in `agents-get-started`; if you see the developer re-running create, flag the 23-char limit specifically.

## Output

Depends on the workflow — see the loaded reference for specific outputs.

## Quality criteria

- The correct reference was loaded based on the developer's intent
- All output follows the loaded reference's quality criteria
- Cross-references to other skills (agents-connect, agents-deploy) are included where relevant
