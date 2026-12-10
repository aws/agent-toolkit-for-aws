# Changelog

Changes to the `aws-agents-for-devsecops` plugin that can change how it behaves for a user. Read this when a skill or command stops working as it used to.

## 2.1.0

### Upgrade path from 1.x and 2.0.0

- `setup-ops-agent` treats an existing `aws-devops-agent` MCP server key as the legacy name. In every config file it checks, it renames the key to `aws-ops-agent`, keeps the same endpoint and auth, and never adds a second server.
- For this version only, `setup-ops-agent` reads `DEVOPS_AGENT_TOKEN` and `DEVOPS_AGENT_REGION` when `OPS_AGENT_TOKEN` or `OPS_AGENT_REGION` is unset. The new names win. The fallback is silent and will be removed in a later version, so export the new names.
- `aws-startup-advisor` registers `aws-ops-agent` too, and renames a legacy `aws-devops-agent` entry instead of adding a second server.

### Skills now use the Ops Agent's memories

The Ops Agent keeps [memories](https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-devops-agent-memories-index.html) — facts it has learned or been told about your AgentSpace — and reads the relevant ones on its own during `chat` and `investigate`. The skills now guide the model to work with them. There is no new tool and no configuration change; memories are read server-side and written through `chat`.

- `chatting-with-aws-ops-agent` gained a "Using the agent's memories" section: **recall** what the agent already knows, and **remember** a fact by telling the agent in natural language ("Remember that…"). The skill saves a fact only after the user confirms it and agrees to save it.
- `investigating-incidents-with-aws-ops-agent` notes that a specific `title` helps the agent find the relevant memories, and adds a step to offer to persist a confirmed root cause as a memory so a later investigation of the same alarm has that context.
- `coordinating-multi-space-ops-agent` clarifies that a space's stored knowledge (its skills and its memories) is scoped to one AgentSpace: you bridge spaces by quoting one space's answer into another's call rather than expecting shared memory.
- The README documents that the remote server has no memory tool and points to the memories and Asset API docs.

## 2.0.0

### Rebrand "AWS DevOps Agent" to "AWS Ops Agent"

The DevOps Agent is now called the **AWS Ops Agent**. The display name and the plugin's local identifiers were renamed; the top-level plugin name `aws-agents-for-devsecops` is unchanged.

**Breaking change — update your configuration before upgrading:**

- Command and skill names were renamed to drop "devops": `setup-devops-agent` → `setup-ops-agent`, `chatting-with-aws-devops-agent` → `chatting-with-aws-ops-agent`, `investigating-incidents-with-aws-devops-agent` → `investigating-incidents-with-aws-ops-agent`, and `coordinating-multi-space-devops-agent` → `coordinating-multi-space-ops-agent`. The old names no longer exist, so update any saved prompts or documentation that invoke them (for example `/aws-agents-for-devsecops:setup-devops-agent` is now `/aws-agents-for-devsecops:setup-ops-agent`).
- Environment variables were renamed: `DEVOPS_AGENT_TOKEN` → `OPS_AGENT_TOKEN` and `DEVOPS_AGENT_REGION` → `OPS_AGENT_REGION`. Export the new names (the old names are no longer read).
- The `.mcp.json` MCP server key was renamed `aws-devops-agent` → `aws-ops-agent`. Because a client derives the tool-name prefix from the server key, the tools now surface as `aws_ops_agent__*` instead of `aws_devops_agent__*`. If you maintain a tool allowlist (for example `permissions.allow` in Claude Code settings), allow the new `aws_ops_agent__*` names.

**Other changes:**

- The AWS Ops Agent service endpoint, the IAM policy name `AIDevOpsAgentFullAccess`, and the AWS documentation URLs are unchanged — the service your calls reach is the same; only this plugin's names changed.

## 1.2.1

### Clear help for the HTTP 401 before setup

Before setup, the default `aws-devops-agent` entry sends `Bearer ${DEVOPS_AGENT_TOKEN}`. The token is not set, so the server sends HTTP 401. The 401 message was `Invalid or expired access token`. This message did not tell the user to do setup.

- The `setup-devops-agent` skill now starts setup if a 401 occurs and `DEVOPS_AGENT_TOKEN` is not set. Before this change, the skill told the user to make a new token.
- The README tells the user to do setup before first use. It also tells the user that the 401 is normal until setup is complete.
- Setup now writes the region name into the Bearer `url`. Before this change, setup wrote `${DEVOPS_AGENT_REGION}` in the `url`. Some clients, for example Codex, send this text as it is.
- The server will send `Access token not configured` for a placeholder token. The skill identifies the old message and the new message.

## 1.2.0

### Release readiness review is now code change risk analysis

The `analyzing-release-readiness` skill and the `/aws-agents-for-devsecops:release-readiness` command call the code change risk analysis tools on the AWS DevOps Agent MCP server.

| Old tool | New tool |
|---|---|
| `create_release_readiness_review` | `create_code_change_risk_analysis` |
| none | `list_code_change_risk_analyses` |
| `cancel_release_readiness_review` | `cancel_code_change_risk_analysis` |
| `get_release_readiness_report` | `get_code_change_risk_analysis_report` |

- The old tools still exist on the server and do the same thing, so older copies of the plugin keep working.
- The server picks the task type (`CODE_CHANGE_RISK_ANALYSIS` or `RELEASE_READINESS_REVIEW`). `list_code_change_risk_analyses` returns reviews of both types.
- The aws-mcp fallback creates `CODE_CHANGE_RISK_ANALYSIS` tasks.
- Report files are saved as `code-change-risk-analysis-<timestamp>.md`, and the local flow pushes `feat/code-change-risk-analysis` and `feat/code-change-risk-analysis-fix` branches.
- The skill and command names did not change.

**If the skill falls back to aws-mcp, or prompts for every call:** a tool allowlist (for example `permissions.allow` in Claude Code settings) or an MCP client that connected before the server update may only know the old tool names. Allow the new tool names and restart the session.

### Review depth

The skill and command send `review_depth` instead of `skip_automated_testing` when starting an analysis.

| `review_depth` | Meaning | Older equivalent |
|---|---|---|
| `static-analysis` | Static analysis only | `skip_automated_testing=true` |
| `verification-testing` | Static analysis plus automated testing | `skip_automated_testing=false` |

- The skill still asks the user whether they want a quick or a full analysis. Only the parameter changed.
- Automated testing runs only on repositories where it is enabled in the agent space. `verification-testing` can't turn it on elsewhere.
- The aws-mcp fallback writes `metadata.reviewDepth` together with the matching `metadata.skipAutomatedTesting`.
- The server still accepts `skip_automated_testing`.

**If `create_code_change_risk_analysis` rejects `review_depth`:** the server doesn't support it yet. Retry with `skip_automated_testing` (`true` for static analysis only).
