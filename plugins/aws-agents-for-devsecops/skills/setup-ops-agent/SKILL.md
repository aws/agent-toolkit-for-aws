---
name: setup-ops-agent
description: Setup and diagnostics for the AWS Ops Agent MCP connection. Triggers when aws-ops-agent is missing from .mcp.json, when the connection is broken, or when the user says "set up ops agent" / "set up devops agent" / "configure agent". Does NOT trigger if the MCP is already connected and working.
---

# AWS Ops Agent — Claude Setup

The instructions below are specifically for setting up the AWS Ops Agent plugin for Claude applications. For other clients, use this as a reference, but adjust the instructions based on the client's specific requirements.

## Step 0: Check if setup is needed

The plugin has a default `aws-ops-agent` entry in `${CLAUDE_PLUGIN_ROOT}/.mcp.json`. This entry uses Bearer token auth for `us-east-1`. It gets the token from `OPS_AGENT_TOKEN`. Before setup, this variable is usually not set. Because of this, the server shows as failed with HTTP 401 at session start. The 401 message is `Access token not configured`. Older servers send `Invalid or expired access token`. This 401 is normal before setup. It does not show a bad token. If `OPS_AGENT_TOKEN` is not set (and, for this version only, the legacy `DEVOPS_AGENT_TOKEN` is not set either), the server is not set up. Go to "Step 1: Diagnose current state". Do not tell the user that the token is expired.

1/ Check if the "aws-ops-agent" MCP server is running. If it is, verify that it has a valid connection (see "Step 3: Verify connectivity").

If verification is successful, you should inform the user that the plugin is already setup using `SigV4 or Bearer Token`. Offer that you can switch the configuration to `Bearer Token or SigV4`, see "Step 2: Decide auth path" below for details.

If the user does not want to change their auth configuration, then you are DONE STOP HERE.

2/ Check for an MCP server config with a key "aws-ops-agent" in the following locations:

- Plugin scoped: `${CLAUDE_PLUGIN_ROOT}/.mcp.json`
- Project-scoped: .mcp.json (in your project directory, version-controlled)
- Project-specific: .claude/settings.local.json (in your project directory)
- User-specific local: ~/.claude/settings.local.json
- User-specific global: ~/.claude/settings.json
- Main Claude.json: ~/.claude.json
- Dedicated MCP file: ~/.claude/mcp_servers.json

Then:

- If `aws-ops-agent` key exists AND the server is connected (tools are available, see "Step 3: Verify connectivity") → Inform the user: "Ops Agent is already configured and connected."; If Bearer Token is used in the MCP config, suggest that you can alternatively setup the plugin to use SigV4 credentials for the AWS Ops Agent (multiple agent spaces, admin tooling). If SigV4 credentials are used in the MCP config, suggest that you can alternatively setup the plugin to use Bearer Token credentials for the AWS Ops Agent (single agent space).
- If `aws-ops-agent` key exists but is failing → continue to "Step 1: Diagnose current state"
- If `aws-ops-agent` key does NOT exist → continue to "Step 1: Diagnose current state"

3/ Legacy name migration (plugin versions before 2.0.0). In each file listed above, also look for a key `aws-devops-agent`. It is the legacy name of this server. If you find one:

- Rename the key to `aws-ops-agent` in that file. Keep the same endpoint (`url` or `args`) and the same auth. Do not add a second server, and do not leave the old key behind.
- If the same file already has both keys, keep the existing `aws-ops-agent` entry, delete the `aws-devops-agent` entry, and tell the user.
- Tell the user which files you changed. The client derives tool names from the key, so tools now appear as `aws_ops_agent__*`. Mention that a tool allowlist needs the new prefix.
- Then continue as if `aws-ops-agent` exists: verify it (see "Step 3: Verify connectivity"). A renamed Bearer entry that still uses `${DEVOPS_AGENT_TOKEN}` keeps working while that variable is set.

---

## Step 1: Diagnose current state

Run these checks:

```bash
# Bearer token. For this version only, fall back to the pre-2.0.0 names
# DEVOPS_AGENT_TOKEN / DEVOPS_AGENT_REGION when the new names are unset. The new names win.
TOKEN_VAR=OPS_AGENT_TOKEN; [ -z "$OPS_AGENT_TOKEN" ] && [ -n "$DEVOPS_AGENT_TOKEN" ] && TOKEN_VAR=DEVOPS_AGENT_TOKEN
REGION="${OPS_AGENT_REGION:-$DEVOPS_AGENT_REGION}"
echo "token variable: $TOKEN_VAR ($([ -n "${!TOKEN_VAR}" ] && echo 'set' || echo 'not set'))"
echo "region: ${REGION:-not set}"

# SigV4 dependencies
uvx --version 2>&1

# AWS credentials
aws sts get-caller-identity 2>&1
```

Determine:

- `bearer_ready` = `OPS_AGENT_TOKEN` is set AND `OPS_AGENT_REGION` is set. For this version only, `DEVOPS_AGENT_TOKEN` and `DEVOPS_AGENT_REGION` count when the matching new name is unset. Read them silently: do not ask the user to re-export. In the rest of this skill, `OPS_AGENT_TOKEN` and `OPS_AGENT_REGION` mean the value found this way (`$TOKEN_VAR` and `$REGION`). When you write a new Bearer config, use `${<TOKEN_VAR>}` in the header so it resolves to the variable that is actually set.
- `sigv4_ready` = `aws sts get-caller-identity` succeeds AND `uvx` is installed

---

## Step 2: Decide auth path

After diagnostics, ALWAYS ask the user which path they want — even if only one is available. Present what you found and let them choose.

The user may want to use bearer token if they only have access to the operator app for an agent space.

The user may want to use SigV4 if they use multiple agent spaces and/or have admin permissions to manage agent spaces.

| Bearer ready | SigV4 ready | Action |
|:---:|:---:|--------|
| yes | yes | "You have both a bearer token and AWS credentials configured. Which would you prefer for the Ops Agent? **Bearer token** (single agent space) or **AWS credentials / SigV4** (multiple agent spaces and admin tooling)?" |
| yes | no | "You have a bearer token configured. Would you like me to set up the Ops Agent using your **Bearer token** (single agent space)? Or would you prefer to configure **AWS credentials / SigV4** instead (multiple agent spaces and admin tooling)?" |
| no | yes | "You have valid AWS credentials. Would you like me to set up the Ops Agent using **SigV4** (multiple agent spaces and admin tooling)? Or would you prefer to set up a **Bearer token** instead (single agent space)?" |
| no | no | "Neither a bearer token nor AWS credentials are configured. Would you like to connect via **Bearer token** (single agent space) or **AWS credentials / SigV4** (multiple agent spaces and admin tooling)?" Then guide them through the chosen path. |

If the user would like to setup a bearer token, refer them to the AWS docs for [Connect to Ops Agent remote servers](https://docs.aws.amazon.com/devopsagent/latest/userguide/connecting-to-devops-agent-remote-servers-authentication-and-security.html#create-an-access-token)
or walk them through the steps to create a access token from this document.

**Do NOT proceed to Step 3 until the user confirms their choice.**

---

## Step 3: Verify connectivity

If the "aws-ops-agent" MCP server is already running, check if you can list tools. If you can, then you have verified the connection.

Otherwise, proceed.

Verify BEFORE writing `.mcp.json`. This confirms the credentials work against the live endpoint. Or use this to verify an existing MCP server config.

### Bearer verification

```bash
curl -s -w "\nHTTP_STATUS: %{http_code}" \
  -X POST \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer ${!TOKEN_VAR}" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list","params":{}}' \
  "https://connect.aidevops.${REGION}.api.aws/mcp"
```

| Result | Meaning | Action |
|--------|---------|--------|
| HTTP 200 + `result.tools` array | Success | Proceed to Step 4 |
| HTTP 401 + `Access token not configured` or `Empty bearer token` | `OPS_AGENT_TOKEN` is not set in the shell that started the client | Do the steps in "Bearer token guidance" below with the user |
| HTTP 401 + `Invalid or expired access token` | The token is not valid, is expired, or is revoked | Tell the user to make a new token in the Operator Web App |
| HTTP 403 | Token scope insufficient | Tell user token needs `agent:read` + `agent:operate` scopes |
| Connection refused / timeout | Endpoint unreachable | If SigV4 is available, offer fallback. Otherwise report unavailable. |

### SigV4 verification

```bash
timeout 30 bash -c '
{
echo "{\"jsonrpc\":\"2.0\",\"id\":1,\"method\":\"initialize\",\"params\":{\"protocolVersion\":\"2024-11-05\",\"capabilities\":{},\"clientInfo\":{\"name\":\"setup-check\",\"version\":\"1.0\"}}}"
sleep 0.5
echo "{\"jsonrpc\":\"2.0\",\"method\":\"notifications/initialized\"}"
sleep 0.5
echo "{\"jsonrpc\":\"2.0\",\"id\":2,\"method\":\"tools/list\",\"params\":{}}"
sleep 8
} | uvx mcp-proxy-for-aws-cli@latest "https://connect.aidevops.${REGION}.api.aws/mcp" --service aidevops --region "$REGION"
'
```

> **Note:** The first run may take 10-15s as `uvx` downloads `mcp-proxy-for-aws-cli` and its dependencies. Subsequent runs are near-instant.

| Result | Meaning | Action |
|--------|---------|--------|
| Second line contains `result.tools` | Success | Proceed to Step 4 |
| No output / timeout | Credentials invalid or endpoint unreachable | Check `aws sts get-caller-identity` again |
| `ExpiredTokenException` in stderr | AWS session expired | Tell user to re-authenticate (`aws sso login` or refresh creds) |
| `AccessDeniedException` | Missing IAM permissions | User needs Ops Agent permissions on their role |

---

## Step 4: Confirm and write `.mcp.json`

Before writing, confirm with the user:

> "I've verified connectivity. I'll now add the **[Bearer token / SigV4]** MCP server to the plugin's `.mcp.json`. Proceed?"

Only write after the user confirms. Write ONE server entry — never both. Install the MCP config in `${CLAUDE_PLUGIN_ROOT}/.mcp.json`. You can also offer to install the MCP server at the workspace level. The installation options are:

- Plugin scoped: `${CLAUDE_PLUGIN_ROOT}/.mcp.json` (default)
- Project-scoped: .mcp.json (in your project directory, version-controlled)
- Project-specific: .claude/settings.local.json (in your project directory)

### Bearer config

Replace `<REGION>` with the user's region, for example `us-west-2`. This is the value of `OPS_AGENT_REGION`. Write the region name itself, not the text `${OPS_AGENT_REGION}`. Some clients, for example Codex, do not expand variables in `url`. These clients send the text as it is, and no tools load.

```json
{
  "mcpServers": {
    "aws-ops-agent": {
      "type": "http",
      "url": "https://connect.aidevops.<REGION>.api.aws/mcp",
      "headers": {
        "Authorization": "Bearer ${OPS_AGENT_TOKEN}"
      },
      "timeout": 120000
    }
  }
}
```

### SigV4 config

Replace `<REGION>` with the user's region, for example `us-west-2`. This is the value of `OPS_AGENT_REGION`.

```json
{
  "mcpServers": {
    "aws-ops-agent": {
      "command": "uvx",
      "timeout": 120000,
      "args": [
        "mcp-proxy-for-aws-cli@latest",
        "https://connect.aidevops.<REGION>.api.aws/mcp",
        "--service", "aidevops",
        "--region", "<REGION>"
      ]
    }
  }
}
```

### Fallback (aws-mcp)

Only add if the primary `aws-ops-agent` endpoint is unreachable AND SigV4 credentials are available:

```json
{
  "mcpServers": {
    "aws-mcp": {
      "command": "uvx",
      "timeout": 100000,
      "args": [
        "mcp-proxy-for-aws-cli@latest",
        "https://aws-mcp.us-east-1.api.aws/mcp",
        "--metadata",
        "AWS_REGION=us-east-1"
      ]
    }
  }
}
```

For Sigv4 only: After writing the new MCP config, inform the user that the MCP server has been written successfully. Proceed to the next step.

---

## Step 5: Multi-space routing (SigV4 only)

After successful SigV4 setup, discover and configure AgentSpace routing:

1. Call `list_agent_spaces` via the newly connected MCP to discover available spaces
2. Present the list to the user
3. If multiple spaces exist, write a routing guide to `.claude/aws-agents-for-devsecops.md`:

```markdown
# AWS Ops Agent — Routing Guide

| Space | Agent Space ID | Purpose |
|-------|----------------|---------|
| <name> | <id> | <ask user> |
```

1. Instruct: pass `agent_space_id` on every tool call when targeting a specific space.

---

## Step 6: Reload plugin

Inform the user that they will need to run /reload-plugins to start the new MCP server. You may
need to prompt the user to run it. Also mention that after restarting the MCP server they should try the following prompts:

- setup multi-space routing (SigV4 only)
- <list skill and prompt suggestions from ${CLAUDE_PLUGIN_ROOT}/README.md>

---

## Bearer token guidance (for users who need to create one)

1. Open the AWS Ops Agent **Operator Web App** for your AgentSpace
2. Navigate to **Settings → Access tokens → Generate token**
3. Create a token with Permissions: **`Operate`**
4. Set environment variables:

   ```bash
   export OPS_AGENT_TOKEN="<your-token>"
   export OPS_AGENT_REGION="<your-region>"
   ```

   Available regions: https://docs.aws.amazon.com/devopsagent/latest/userguide/about-aws-devops-agent-supported-regions.html
5. Restart Claude Code (it reads env vars from the shell that launched it)

> **Important:** Without `Operate` permissions, the `chat` and `investigate` tools will be completely invisible — not just fail, but absent from the tool list.

---

## SigV4 guidance (for users who need to configure AWS credentials)

1. Install `uvx` if not present:
   - macOS: `brew install uv`
   - Linux: `curl -LsSf https://astral.sh/uv/install.sh | sh`
2. Configure AWS credentials:

   ```bash
   aws configure sso --profile ops-agent
   aws sso login --profile ops-agent
   export AWS_PROFILE=ops-agent
   ```

3. Set the region:

   ```bash
   export OPS_AGENT_REGION="<your-region>"
   ```

4. Verify: `aws sts get-caller-identity`
5. The IAM role must have Ops Agent permissions (e.g., managed policy with aidevops access)

> **Important:** Unset `OPS_AGENT_TOKEN` when using SigV4. If both are set, clients may attempt bearer auth instead of the signing proxy.

---

## Troubleshooting

| Error | Cause | Fix |
|-------|-------|-----|
| No tools visible | The token is not set, or Claude Code did not restart | Set `OPS_AGENT_TOKEN`, then restart. To change the region, do this setup. |
| HTTP 401 at session start, before setup | The default config is active, and `OPS_AGENT_TOKEN` is not set. The message is `Access token not configured`. Older servers send `Invalid or expired access token`. | Do this setup. The token is not expired. |
| HTTP 401 `Invalid or expired access token` after setup | The token is not valid, is expired, or is revoked | Make a new token in the Operator Web App |
| Works in `us-east-1` only | The default config always uses `us-east-1`. `OPS_AGENT_REGION` does not change it. | Do this setup. Setup writes the region that you select into the config. |
| `chat`/`investigate` missing | Token scope is `agent:read` only | Create token with `agent:operate` scope |
| Connection refused / timeout | Endpoint unreachable | Check network; if SigV4 available, offer `aws-mcp` fallback |
| `ExpiredTokenException` | AWS session credentials expired | `aws sso login` or refresh credentials |
| `AccessDeniedException` (SigV4) | Missing IAM permissions | Use a role with Ops Agent access |
| Proxy won't start | `uvx` not installed | `brew install uv` (macOS) or install per platform |
| Tools appear but calls timeout | Normal for `chat` (5-30s) | Ensure `"timeout": 120000` in mcp.json |
