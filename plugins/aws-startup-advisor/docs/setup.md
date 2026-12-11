# Setup

Prerequisites, AWS credentials, and the MCP server the aws-startup-advisor skills use. Installation is in the [README](../README.md#install).

## MCP Servers

| # | Server | Description |
| - | --------- | ----------------------------------------------------------- |
| 1 | `aws-mcp` | AWS API access, documentation search, regional availability, and skill retrieval via [AWS MCP Server](https://docs.aws.amazon.com/aws-mcp/latest/userguide/what-is-mcp-server.html) |

`aws-mcp` is a single stdio server. The plugin ships two launch configurations for it: [`.mcp.json`](../.mcp.json), read by Claude Code and referenced by the Codex, Cursor, and Devin manifests, runs `uvx --from git+https://github.com/aws/mcp-proxy-for-aws@<commit> mcp-proxy-for-aws` at the commit pinned there; [`mcp.json`](../mcp.json), the Agent Plugins configuration, runs `uvx mcp-proxy-for-aws-cli==<version>` at the PyPI version pinned there. The skills use it for `aws___search_documentation` and `aws___read_documentation` (current AWS documentation), `aws___get_regional_availability` and `aws___list_regions` (service availability per region), `aws___call_aws` (authenticated AWS API calls), `aws___run_script` (sandboxed Python), and `aws___retrieve_skill` and `aws___recommend` (on-demand guidance). No other MCP server is required: in particular, `render-to-aws` neither configures nor invokes a Render MCP server and uses only its consented file, CLI, and GET-only REST discovery boundaries.

## Supported Environments

### Using the plugin in your local compute

In your local environment, configure AWS credentials and set your target region to get started.

#### Prerequisites

- An AWS account
- Local AWS credentials and config
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (for the MCP server and the locked `render-to-aws` Python tools; an unfinished Render Discover halts before capture without it, later phases on a run with completed Discover output do not need it except Generate's Blueprint semantic revalidation and final report validation, and ambient Python never replaces it)
- Python 3.12 (required by the locked `render-to-aws` script project; other bundled validators require Python 3)
- Git (the `llm-to-bedrock` flow delivers its rewrite on a branch)
- The Heroku CLI, authenticated, only if you want live discovery in `heroku-to-aws`
- `psql` or the Supabase CLI, only if you want connection-string discovery in `supabase-to-aws` (the Supabase MCP and the Aurora PostgreSQL MCP are optional)
- Render CLI 2.35.x (verified at 2.35.0; any patch release of that minor is accepted, another minor or major is refused), authenticated by a user-supplied `RENDER_API_KEY` or an existing saved CLI token, only if you want consented live discovery or Blueprint semantic validation in `render-to-aws`; the skill never starts browser login. Prefer an early-access workspace-scoped API key with read access only to the selected discovery resources. Saved CLI tokens and unscoped API keys remain supported fallbacks; secret-value and write access are never required.
- The Azure CLI, authenticated, only if you want live discovery in `azure-to-aws`
- The [gcloud CLI](https://cloud.google.com/sdk/docs/install), authenticated, only if you want live discovery in `gcp-to-aws`
- Terraform, only if you want to run `fmt`, `init`, or `validate` over generated Terraform

#### Authentication and Authorization

Configure AWS credentials using one of the following methods:

- **AWS CLI** — Run [`aws configure`](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-quickstart.html) (IAM credentials) or [`aws sso login`](https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html) (IAM Identity Center)
- **Environment variables** — Set `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, and `AWS_SESSION_TOKEN`. See [Configuring environment variables](https://docs.aws.amazon.com/cli/v1/userguide/cli-configure-envvars.html) for details.

Documentation search, regional availability lookups, and the reference-content skills need no AWS credentials. Credentials are needed when a skill inspects or provisions resources in your account. The relevant IAM action namespaces are:

- `sts` - Caller identity and account context checks
- `bedrock`, `bedrock-runtime` - Model availability and prompt evaluation for the Bedrock migration flow
- `bedrock-mantle` - Calls to the Bedrock Mantle endpoint (Projects, Workspaces and other Mantle-only features, and a few Mantle-only models). It is a separate IAM service prefix, so a `bedrock:*` grant does not cover it; the Bedrock migration flow only needs it when a plan uses a Mantle path
- `bedrock-websearch` - Bedrock Web Search tool calls, only when a plan uses Web Search. It is a separate prefix from both `bedrock` and `bedrock-mantle`, so a custom policy limited to those two can authorize inference while the tool's permission checks fail. Grant `InvokeSearch` and `InvokeFetch`, and add `ExternalWebAccess` only if you enable retrieval from the live web. AWS managed policies may already include these actions
- `ec2`, `rds`, `s3` - Read-only discovery of existing compute, database, and storage resources
- `pricing` - Reading public AWS prices (`pricing:GetProducts`) for a migration estimate whose target Region is not us-east-1, only if you choose to sign in when the skill offers it
- `iam` - Reviewing roles and policies referenced by a design or security baseline
- `cloudformation` - Inspecting and deploying generated infrastructure

Start with read-only credentials for discovery, advice, and estimation, and scope write permissions to the resources your workload actually uses.

#### Configuration

- Set `AWS_DEFAULT_REGION` to your preferred AWS region (e.g., `us-east-1`). See [Configuring environment variables](https://docs.aws.amazon.com/cli/v1/userguide/cli-configure-envvars.html) for details.
