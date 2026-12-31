# Environments

Every app starts with `preview` and `production`; most commands that take `-e` default to `preview`. `env edit --git-branch` replaces the tracked set, a trigger needs a tracked branch, a PR deploys when its source branch (not its target) is tracked, and `env get --env <env> --output json` shows them.

You can add more (e.g., `staging`, `qa`). Each environment is an isolated deployment target with its own:

- **URL** — e.g. `preview-<id>--<app-name>.amplify.app` and `<app-name>.amplify.app`
- **Integrations** — different databases, buckets, or AI models per environment
- **Environment variables and secrets** — separate configuration for each stage
- **IAM role** — controls which AWS resources it can access
- **Backend data** — for an app with a backend, its own databases (branches), each with its own sign-in users and backend URL ([backend environments](backend-environments.md))

Most commands that take `-e`/`--env` default to `preview`: `deploy`, `deployment get`/`promote`/`disable`/`abort`/`authorize`, `rollback`, `env get`/`edit`/`delete`, `var`, `cache`, `logs`, `logs-config`, `access-control enable`/`edit`, `integration connect`, `domain add`, and for a backend `backend publishable-key list|get|revoke`/`seed`/`gen-types`, `branch list|get|delete`, the top-level `db` commands and `migration list`. Target another environment with `-e <env>` (e.g. `aws amplifygen3 deploy -e production`). A deployment id needs its own environment's `-e`: another environment's fails with exit 249 (`logs get -d` instead warns and reads that environment's logs). Exceptions include: `deployment list` covers every environment; `access-control get` without `-e`, and `access-control edit` with a provider flag (`--type`, `--clear`), act on the identity provider; `access-control disable` and `integration disconnect` require `-e`, and `network connect`/`disconnect` ask for it (under `CI`, pass it); `domain edit -e <env>` moves a domain to that environment and has no default; `domain get`/`list`/`remove`/`verify` take no `-e`.

## Environment commands

```bash
# List all environments
aws amplifygen3 env list

# Get details for an environment
aws amplifygen3 env get --env production

# Create a new environment
aws amplifygen3 env create --name staging

# Create one that deploys pushes to matching branches
aws amplifygen3 env create --name qa --git-branch main --git-branch "release/*"

# Edit environment settings (e.g., set IAM role)
aws amplifygen3 env edit --role-arn arn:aws:iam::123456789012:role/MyRole --env production

# Turn skew protection off (enable turns it back on)
aws amplifygen3 env edit --skew-protection disable --env qa

# Delete a non-built-in environment (after the user confirms)
aws amplifygen3 env delete --env staging --yes
```

Skew protection keeps a visitor on the deployment their page loaded from, so a new deployment doesn't break open pages. `env edit --skew-protection enable|disable --env <env>` turns it on or off; `env get --env <env> --output json` shows it under `Web.SkewProtectionConfig.Status`. `--skew-cookie-max-age <seconds>` (0 to 604800; `CookieMaxAgeSeconds` there) sets how long a visitor stays on that deployment. The service rejects the first `enable` on an environment with no stored value unless the same command passes it.

Built-in environments (`production`, `preview`) cannot be renamed or deleted. To change a name, delete and recreate it.

`env edit` also sets `--auto-promote` ([rollback](deployment-rollback.md) "Deploy Without Promoting"), `--rollout` ([gradual deployment](gradual-deployment.md)) and branch tracking (below).

## Branch tracking

Each environment independently tracks the git branches it deploys from, which drives automatic deploys (pushes and pull requests) and needs the app connected to a repository first ([Git connection](core-git.md)). Connecting sets production and preview; `env create --git-branch` sets a new environment's branches, with push deploys on and pull requests off; `env edit --git-branch` changes any environment's.

```bash
# Track a branch
aws amplifygen3 env edit --git-branch main --env preview

# Track several — REPLACES the current set
aws amplifygen3 env edit --git-branch main --git-branch "release/*" --env preview

# Deploy automatically when a push lands on a tracked branch
aws amplifygen3 env edit --deploy-on-push enable --env preview

# Build a preview for each same-repo PR whose source branch is tracked
aws amplifygen3 env edit --deploy-on-pull-request enable --env preview

# Also allow PRs from forks (each commit still needs `deployment authorize`)
aws amplifygen3 env edit --deploy-on-fork-pull-request enable --env preview

# Stop tracking any branch (disables every trigger)
aws amplifygen3 env edit --git-branch "" --env preview
```

| Flag | Values |
|---|---|
| `--git-branch` | Repeatable, up to 50 patterns of at most 256 characters: a branch name (letters, digits, `-`, `_`, `.`, `/`), optionally ending in `*` (a prefix match that crosses `/`: `feat/*` matches `feat/a/b`; matching is case-sensitive), or `!<pattern>` to exclude. No other glob syntax (`**`, `?`, `[...]`, `{a,b}`) is accepted, and `production` refuses a pattern with `*`. `""` clears all tracked branches. |
| `--deploy-on-push` | `enable` \| `disable` |
| `--deploy-on-pull-request` | `enable` \| `disable` (same-repository PRs) |
| `--deploy-on-fork-pull-request` | `enable` \| `disable` (PRs opened from forks) |

- **`--git-branch` replaces rather than appends.** Pass the full list every time; a single value silently drops the others.
- **Triggers need a tracked branch.** Enabling one on an environment that tracks nothing fails with exit 248 and changes nothing. Set `--git-branch` in the same command. Turning one off there (`--deploy-on-* disable`) needs nothing: no trigger is on while no branch is tracked.
- **Turning a trigger on deploys nothing by itself.** Pushes made while it was off are not replayed, and re-running an Amplify Gen 3 check on GitHub starts nothing: the next push to a tracked branch deploys, or `aws amplifygen3 deploy` uploads the local files.
- **`--git-branch ""` cannot be combined with any trigger.** Clearing the branches removes the triggers too: a later `--git-branch <pattern>` on its own turns none back on, so pass the triggers with it (`--git-branch main --deploy-on-push enable`).
- **Read them back.** The text `aws amplifygen3 env get` shows `Git branches:` (the patterns, or `None`) and `Deploy on push:`, `Deploy on PR:`, `Deploy on fork PR:` (`Enabled` or `Disabled`). To parse them: `env get --env <env> --output json`, `SourceConfig.GitSource` (`BranchMatchPatterns`, `DeploymentTriggerEvents`: `PUSH`, `PULL_REQUEST`, `FORK_PULL_REQUEST`), absent when it tracks no branch. Use `aws amplifygen3 app get` to confirm the repository and production branch.
- **Fork PRs need both PR triggers plus `deployment authorize` per commit, and no backend.** See [PR deployments](pull-request-deployments.md) "How It Works" and "Fork Repository Authorization".
- **A PR deploys when its source branch is tracked, not its target,** so a PR from `feat/a` into `main` needs `feat/*` or `*` here, and `main` alone builds none. With both triggers on, each commit on that PR starts two deployments (a push and a PR deployment); keep one trigger on. See [PR deployments](pull-request-deployments.md) "Push and PR triggers on one environment".
- **With auto-promote on, every tracked branch and PR deployment becomes the leader**, so the environment URL serves whichever deployed last. To hold it on one branch, give PR previews their own environment. See [PR deployments](pull-request-deployments.md) "Keep the environment URL on one branch".
- **The errors these flags print** (no repository, no tracked branch, the 50-pattern and 256-character limits), with its fix: [troubleshooting-git.md](troubleshooting-git.md).
