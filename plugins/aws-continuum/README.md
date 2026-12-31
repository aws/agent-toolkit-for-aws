# AWS Continuum plugin

The AWS Continuum plugin helps a coding agent set up Continuum for a repository, explain the application's security state, and prepare fixes for confirmed issues. It shows how issues connect to the parts of the application and groups related fixes for review. The developer stays in control of every AWS change and every pull request.

## Install

You need AWS CLI 2.38.5 or newer, Git, and Node.js 20 or newer. Connecting an Amazon EKS cluster also needs kubectl. Configure an AWS CLI profile with valid credentials and permission to use AWS Continuum before setup.

### Claude Code

```text
/plugin marketplace add aws/agent-toolkit-for-aws
/plugin install aws-continuum@agent-toolkit-for-aws
/reload-plugins
```

### Codex

In your terminal:

```text
codex plugin marketplace add aws/agent-toolkit-for-aws
```

Then launch Codex, run `/plugins`, and install **aws-continuum** from the `agent-toolkit-for-aws` marketplace.

### Cursor

Open **Settings → Plugins → Team Marketplaces → Add Marketplace → Import from Repo**, enter `aws/agent-toolkit-for-aws`, then install **aws-continuum** from the Plugins panel.

### Devin

```text
devin plugins install aws/agent-toolkit-for-aws#plugins/aws-continuum
```

This adds the plugin to your personal plugins. Add `--local` to install it only on this machine.

### Kiro

Kiro installs this plugin as a power. In Kiro CLI, clone the repository and install the plugin directory:

```text
git clone --depth 1 https://github.com/aws/agent-toolkit-for-aws.git
kiro-cli powers install agent-toolkit-for-aws/plugins/aws-continuum
```

Kiro copies the directory when it installs. To update, run `git -C agent-toolkit-for-aws pull` and then the same `kiro-cli powers install` command, which updates the installed power in place. `kiro-cli powers uninstall aws-continuum` removes it. In the Kiro IDE, open **Powers → Add Custom Power → Import power from a repository URL** and enter `https://github.com/aws/agent-toolkit-for-aws/tree/main/plugins/aws-continuum`.

If your agent restricts which skills it may use, allow `continuum-setup`, `continuum-status` and `continuum-fix`, or switch to Kiro's default agent.

## Use it

Ask in ordinary language or use the matching command. Kiro has no plugin commands, so ask in ordinary language there:

- Say **“Set up Continuum for this repo”** or run `/aws-continuum:setup`.
- Say **“Where do we stand?”** or run `/aws-continuum:status`.
- Say **“Fix the issues”** or run `/aws-continuum:fix`. Say **“Let me grade the findings”** at any point to open a review page for grading the issues.

The plugin uses skills, native `aws continuum` commands, and the repository's own checks. It runs no MCP server. Status writes `.continuum/reports/security-report.md` as self-contained GitHub-flavoured Markdown. A small offline source checker repeats multi-location code-presence checks, and a setup script generates the integration role's random external ID and trust policy. When you ask, fixing builds `.continuum/reports/review.html`, one offline page where you grade every issue: is it real, how severe is it for you, and would the proposed patch fix it. Its diagrams are drawn when the page is built, with a pinned copy of Mermaid, so a broken diagram is caught before you see the page and the page carries only finished SVG. The page allows only its own script and blocks every network request. Its export is recorded in a private review history under `~/.continuum-plugin/reviews/`. These scripts do not acquire AWS data or execute application code. A fresh install needs no `npm install`, and Docker is not required by the plugin.

## What it will and won't do

- It shows every AWS change and waits for your approval before making it.
- It never merges code.
- It creates pull requests only when you ask, and it creates drafts only.
- It uses only public AWS APIs under the shared safety prelude: it confirms the AWS identity and scope before reads, and, before any write, checks that it signs as the account the developer confirmed and asks for exact consent.
- With your approval, setup can add AWS context from a Continuum collector in each account where your code runs and associate it with the environment. A collector in another account needs that account's AWS CLI profile, which you name and confirm.
- It can connect the Amazon EKS clusters your code runs on with the read-only access the AWS Continuum guide describes, which never includes Secrets or writes. You create the Kubernetes reader role in the AWS Continuum console. It changes a cluster's authentication mode only when the cluster uses `CONFIG_MAP`, and says first that this change cannot be undone.
- It starts no scan itself. A new environment normally starts its own first scan, and fixing may suggest one later scan for the developer to start.
- It can use a host-supported background agent to wait for work; it does not create a watcher or notification service.

Read the detailed [safety rules](SAFETY.md) before using the plugin with an AWS account.

## Known limits

- Native reads, quota checks, report checks and plan safeguards are skill instructions, not enforcement by a local service. Confirm the actual commands and recorded evidence.
- Combined testing uses repository-owned checks. The plugin provides no execution isolation; rely only on isolation the target repository's reviewed harness proves.
- In Codex, a finished background scan does not wake the conversation. Ask **“did the scan finish?”** to receive its result.
- An environment supports at most [10 repositories across all integrations](https://docs.aws.amazon.com/continuum/latest/userguide/quotas.html), unless AWS has granted your account a higher quota.
- An account can have one collector per Region, and a collector serves only environments in its own Region.
- GitHub integrations support GitHub.com only, not GitHub Enterprise Server. For code hosted there, setup uses the S3 archive path.
- Plugin versions 1.0.1 and earlier uploaded each publish into a `v<N>/` folder under the code prefix. The documented layout puts each ZIP directly under the prefix. Setup does not write to a prefix that holds version folders; it offers to move the environment to a new prefix in one approved plan.
