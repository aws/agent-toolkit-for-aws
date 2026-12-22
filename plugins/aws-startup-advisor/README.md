# aws-startup-advisor

## Overview

AWS Startup Advisor puts an [AWS Startups](https://aws.amazon.com/startups/) Solutions Architect in your coding assistant. It recommends the smallest architecture that fits your stage, credits, and team, then can scaffold it, migrate you from Azure, Google Cloud, Heroku, Render, or Supabase (database), move your model calls to Amazon Bedrock, and investigate production incidents. It also answers your AWS Activate credits eligibility questions and finds startup offers you can use.

Ask it things like:

- "We're pre-seed with two engineers. What should our AWS architecture look like?"
- "Migrate us off Google Cloud and tell me what it costs."
- "Which runtime should this agent use?"
- "Our API started returning 502s after the last deploy."

Recommendations are framed in run-rate and credit burn, migrations show a cost estimate before anything is generated, and a skill asks for your approval before it makes any change to your AWS account.

## Install

Three ways to install, and they do not include the same things: a plugin install carries the skills, the plugin's scripts and the `aws-mcp` server; a skills-only install carries the skills alone; the IDE extension adds alerts and prompts and does not bundle the skills. Pick the one that matches your tool; the [getting-started guide](https://docs.aws.amazon.com/startupadvisor/latest/userguide/getting-started.html) has the full steps for each.

**Claude Code** (plugin: skills plus the `aws-mcp` server). Anthropic's official marketplace is already in Claude Code and auto-updates:

```
/plugin install aws-startup-advisor@claude-plugins-official
```

If you get `Plugin not found`, run `/plugin marketplace update claude-plugins-official` first. To get a release before it reaches the official marketplace, install from this repository's marketplace instead (one marketplace, not both), then enable auto-update for `agent-toolkit-for-aws` under **Marketplaces** in `/plugin` or run `/plugin marketplace update agent-toolkit-for-aws` from time to time:

```
/plugin marketplace add aws/agent-toolkit-for-aws
/plugin install aws-startup-advisor@agent-toolkit-for-aws
/reload-plugins
```

**VS Code, Cursor, Kiro** (IDE extension: alerts and prompts, plus a button for the skills-only install below; it does not bundle the skills). Search for **AWS Startup Advisor** in the Extensions view, or from the command line:

```sh
code --install-extension AmazonWebServices.aws-startup-advisor     # VS Code (Visual Studio Marketplace)
cursor --install-extension amazonwebservices.aws-startup-advisor   # Cursor (Open VSX)
kiro --install-extension amazonwebservices.aws-startup-advisor     # Kiro (Open VSX)
```

Sign in with IAM Identity Center, an AWS CLI profile, or access keys; a read-only profile is enough, the extension never writes to your account. Listings: [Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=AmazonWebServices.aws-startup-advisor), [Open VSX](https://open-vsx.org/extension/amazonwebservices/aws-startup-advisor).

**Codex, Devin, fx, GitHub Copilot and other agents.** Codex and Devin install the whole plugin. Codex: `codex plugin marketplace add aws/agent-toolkit-for-aws`, then `/plugins` and install **aws-startup-advisor**. Devin: `devin plugins install aws/agent-toolkit-for-aws#plugins/aws-startup-advisor`. fx, GitHub Copilot and other agents get the skills only: point the skills CLI at this plugin's `skills/` tree (the repository's top-level `skills/` tree does not contain these skills):

```sh
npx skills add aws/agent-toolkit-for-aws/plugins/aws-startup-advisor/skills --skill '*'
```

Install all 21 skills together rather than a subset. The skills call each other at run time, and a partial install stops at the first missing piece:

| If you install | You also need | Otherwise |
| --- | --- | --- |
| `llm-to-bedrock` | `bedrock-migration-assessment` | Assess stops at Step 0; only access-only mode works |
| `azure-to-aws`, `gcp-to-aws`, `heroku-to-aws`, `render-to-aws` | `tf-best-practices`, and the plugin's top-level `scripts/` | Generate cannot pass its Terraform policy gate or validate the migration report; `heroku-to-aws` and `render-to-aws` fail closed |
| any migration skill, for the AI workloads it finds | `bedrock-migration-assessment` | The AI track is deferred and you are told once |
| `agent-advisor`, for its migration-plan step | `gcp-to-aws` | Migration plan reports `not_applicable`; runtime advice and POCs still work |
| `monetize-for-startups` | `aws-app-monetization` (owned by the AWS App Monetization team, shipped in `aws-core`; not copied into this plugin) | The skill uses an installed copy first, otherwise the AWS MCP Server catalog with the `aws-mcp` server connected; without either, it stops at the hand-off and tells you |

A skills-only install (`npx skills add`) carries the `skills/` tree but not the top-level `scripts/` or the `aws-mcp` server, so the four migration skills cannot complete a report from it. The Claude Code, Codex and Devin plugin installs include both and support complete migration reports. The IDE extension's skills button runs the skills-only install, so choose one of those three plugin installs when you need a report. Standalone installs are a snapshot: run `npx skills update` to pick up new versions. To add the hand-off target for `monetize-for-startups` on a skills-only host: `npx skills add aws/agent-toolkit-for-aws/skills --skill aws-app-monetization`. Prerequisites and AWS credentials are in [Setup](docs/setup.md).

## Skills

One line per skill. The [skill reference](docs/skills.md) has what each one reads and writes, its boundaries, and more example prompts.

### Plan and build

| Skill | What it does | Try |
| --- | --- | --- |
| [`architect-for-startups`](skills/architect-for-startups/SKILL.md) | Stage-aware AWS architecture advice tuned to team size, runway, and credits; reviews, no code changes | "Review our architecture before Series A diligence" |
| [`start-building-for-startups`](skills/start-building-for-startups/SKILL.md) | Guided discovery, then writes an AWS scaffold and implementation into your project | "Scaffold an AWS project for a multi-tenant SaaS MVP" |
| [`agent-advisor`](skills/agent-advisor/SKILL.md) | Picks a runtime for AI agents (AgentCore, ECS, EKS, Lambda), plans their migration, builds a runnable POC | "Which runtime should I use for my agent?" |
| [`tf-best-practices`](skills/tf-best-practices/SKILL.md) | Terraform authoring rules and a read-only policy gate over generated Terraform | used by the migration skills |

### Migrate to AWS

The first four run the same six phases (discover, clarify, design, estimate, generate, feedback), price the same three cost tiers, and generate artifacts only after you accept the estimate. `supabase-to-aws` moves a Supabase database only, in four phases (assess, mobilize, migrate, modernize), and leaves web hosting where it is.

| Skill | What it does | Try |
| --- | --- | --- |
| [`azure-to-aws`](skills/azure-to-aws/SKILL.md) | Azure to AWS from Terraform, a read-only `az` capture, an RDfA report, and application code | "Move our Azure estate to AWS and map AKS onto EKS" |
| [`gcp-to-aws`](skills/gcp-to-aws/SKILL.md) | Google Cloud to AWS from Terraform, a read-only `gcloud` capture, application code, and billing exports | "We want to move from GCP. What would this cost on AWS?" |
| [`heroku-to-aws`](skills/heroku-to-aws/SKILL.md) | Heroku to AWS with deterministic add-on mapping and an optional what-if repricing workshop | "Migrate us off Heroku to AWS" |
| [`render-to-aws`](skills/render-to-aws/SKILL.md) | Render to AWS from `render.yaml`, consented CLI and REST discovery, and billing files | "Migrate our Render Blueprint and live services to AWS" |
| [`supabase-to-aws`](skills/supabase-to-aws/SKILL.md) | Supabase PostgreSQL to Amazon Aurora PostgreSQL, with read-only discovery and your confirmation of the plan before any AWS resource is created | "Migrate my Supabase database to Aurora PostgreSQL" |

### Move AI to Bedrock

| Skill | What it does | Try |
| --- | --- | --- |
| [`bedrock-migration-assessment`](skills/bedrock-migration-assessment/SKILL.md) | Finds your OpenAI, Anthropic, Gemini, and OpenRouter calls, designs a Bedrock target per workload, and prices it; never edits code | "Which Bedrock model is closest to what we use today?" |
| [`llm-to-bedrock`](skills/llm-to-bedrock/SKILL.md) | Rewrites the call sites to Bedrock, evaluates quality, and delivers a git branch; needs `bedrock-migration-assessment` alongside it | "Migrate our OpenAI calls to Bedrock" |
| [`bedrock-model-access-for-startups`](skills/bedrock-model-access-for-startups/SKILL.md) | Requests Amazon Bedrock model access for your AWS account from the coding agent; submits only after you say yes, then reports the request's status | "Request Bedrock model access for our account" |
| [`claude-apps-to-bedrock`](skills/claude-apps-to-bedrock/SKILL.md) | Moves Claude Desktop and Claude Code from Anthropic direct to Claude on Bedrock, for one user or a managed fleet | "Point our team's Claude Code at Bedrock" |
| [`self-hosted-llm-batch-inference`](skills/self-hosted-llm-batch-inference/SKILL.md) | Recurring offline inference for a self-hosted 1B to 8B model on one Spot GPU with AWS Batch and vLLM | "Run nightly batch inference over our corpus on Spot GPUs" |

### Operate and control cost

| Skill | What it does | Try |
| --- | --- | --- |
| [`operate-on-aws`](skills/operate-on-aws/SKILL.md) | Incident investigation, root cause, and PR readiness with AWS Ops Agent; cost and access disclosed before setup | "Our API has returned 502s since the last deploy. What broke?" |
| [`monetize-for-startups`](skills/monetize-for-startups/SKILL.md) | Decides when and how a founder should start charging users, then hands off to `aws-app-monetization`; suggests no price itself | "We want to start charging our beta users" |
| [`cost-regression-check`](skills/cost-regression-check/SKILL.md) | Prices each infrastructure PR before apply: the fixed monthly floor it adds and the cost per unit of usage | "What will this Terraform PR add to our monthly bill?" |

### Startup programs and reference

| Skill | What it does | Try |
| --- | --- | --- |
| [`knowledge-base-for-startups`](skills/knowledge-base-for-startups/SKILL.md) | AWS Activate FAQ, credits, programs, partner offers, sample architectures, learn articles | "Am I eligible for AWS Activate credits?" |
| [`prompt-library-for-startups`](skills/prompt-library-for-startups/SKILL.md) | AWS-curated copy-paste prompts and downloadable agents | "Give me a prompt to set up a security baseline" |
| [`prefill-aws-activate-credits-application`](skills/prefill-aws-activate-credits-application/SKILL.md) | Interviews a founder and stages an Activate credits application for them to sign in and submit | "Help me apply for Activate credits" |
| [`contextual-offers-for-startups`](skills/contextual-offers-for-startups/SKILL.md) | Appends at most one relevant Activate partner offer after another skill's output is final; never invoked directly | — |

The reference skills answer from bundled content and cannot look up account-specific state such as your credits balance or application status.

## MCP server

The plugin declares one MCP server, `aws-mcp` ([AWS MCP Server](https://docs.aws.amazon.com/aws-mcp/latest/userguide/what-is-mcp-server.html)), for current AWS documentation, regional availability, and authenticated AWS API calls. Some skills have reduced functionality without it: pricing comes from a bundled cache, the documentation and regional-availability lookups that go through the server are skipped, and `monetize-for-startups` needs either the server or an installed `aws-app-monetization` skill to complete its hand-off. Launch configuration and credentials are in [Setup](docs/setup.md).

## Documentation

- [Skill reference](docs/skills.md): each skill in depth, with boundaries and example prompts.
- [Setup](docs/setup.md): prerequisites, AWS credentials and IAM namespaces, MCP server configuration.
- [Development](docs/development.md): running the plugin's checks and independently accepting a migration run.

## Customizing Skills for Your Organization

The skills follow AWS best practices and are fully customizable. Fork the repository and modify any `SKILL.md` to reflect your organization's standards, naming conventions, approved services, or internal tooling. Workspace-level skills take precedence over global skills, so teams can maintain their own versions without affecting other users.

## Related Resources

- [AWS for Startups](https://aws.amazon.com/startups/)
- [AWS Activate](https://aws.amazon.com/activate/)
- [Amazon Bedrock User Guide](https://docs.aws.amazon.com/bedrock/latest/userguide/what-is-bedrock.html)
- [Amazon Bedrock AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/what-is-bedrock-agentcore.html)
- [AWS Pricing Calculator](https://calculator.aws/)
- [Agent Toolkit for AWS](https://github.com/aws/agent-toolkit-for-aws)

## License

This project is licensed under the Apache 2.0 License.
