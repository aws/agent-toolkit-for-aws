# What Each Command Prints

The text each `aws amplifygen3` command prints when it works, the check that confirms each step, and `help` for a flag this skill lacks. Run commands without prompts, and parse `--output json` when you read a result ([agent-workflows.md](agent-workflows.md#command-output-parsing)); the JSON shapes are in [cli-json-output.md](cli-json-output.md).

## Contents

- [Output by Command](#output-by-command)
  - [aws amplifygen3 deploy](#aws-amplifygen3-deploy)
  - [aws amplifygen3 create](#aws-amplifygen3-create)
  - [aws amplifygen3 integration connect](#aws-amplifygen3-integration-connect)
  - [aws amplifygen3 app edit --git](#aws-amplifygen3-app-edit---git)
  - [aws amplifygen3 env edit --git-branch](#aws-amplifygen3-env-edit---git-branch)
  - [aws amplifygen3 app edit --firewall-web-acl](#aws-amplifygen3-app-edit---firewall-web-acl)
  - [aws amplifygen3 app edit --backend add](#aws-amplifygen3-app-edit---backend-add)
  - [aws amplifygen3 domain add / verify](#aws-amplifygen3-domain-add--verify)
  - [aws amplifygen3 access-control enable / edit / disable](#aws-amplifygen3-access-control-enable--edit--disable)
  - [aws amplifygen3 backend publishable-key list|get|revoke](#aws-amplifygen3-backend-publishable-key-listgetrevoke)
  - [aws amplifygen3 local ...](#aws-amplifygen3-local-)
  - [List commands](#list-commands)
- [Verification Patterns](#verification-patterns)
- [Using CLI Help](#using-cli-help)

## Output by Command

### aws amplifygen3 deploy

Prints the deployment ID, the site URL (`Visit:`) and the console URL (`Monitor:`) as soon as the deployment is created, then waits for it to finish (pass `--no-wait` to exit after creation). Give the user all three:

```
Deploying to App "<app-name>"
DeploymentID rn1o6fcq0v created in Environment preview!
  Visit:    https://preview-<id>--<app-name>.amplify.app/
  Monitor:  <console URL>
  → Queued...
  → In progress...
  ✓ Built in 1m 04s
  ✓ Deployed in 12s
  ✓ Deployment succeeded! (1m 21s)
```

Each finished step leaves a line with its own time, and the last line gives the deployment's (detail: [deployment-deploy.md](deployment-deploy.md)). On the first deploy into an environment, `Visit:` reads `URL Pending` and the URL is printed again once the deployment succeeds. That first time it also prints, on stderr: `A new URL can take up to a minute to reach every edge location, so the first visitors may see intermittent errors. No action is needed.`

The first line names the app the deploy targets. With no `amplify.jsonc` and no `--app`, the name comes from `package.json` or the directory name, and an agent session exits `252` with `APP_NAME_NOT_CONFIRMED` before anything is created or uploaded, which usually means the wrong folder. Run it from the folder that holds `amplify.jsonc`; if there is none, ask the user which app it is, then pass `--app <name>` or run `create` first. Add `--yes` only after the user confirms the name the error shows.

Key fields: deployment ID (e.g. `rn1o6fcq0v`), the site URL (`Visit:`) and the console URL (`Monitor:`). Always take the site URL from this output rather than constructing it (the domain shape varies); the patterns are in [domains.md](domains.md) "The default `amplify.app` domain".

### aws amplifygen3 create

On success, writes `amplify.jsonc` to the app root. Confirm by checking it exists. App state (name, region) is tracked server-side, not in a local directory. A `.amplify/` directory is not created by `create`; it is build output (see [getting-started.md](getting-started.md) "Framework Adapters"). When the `deploy` block builds into `.amplify`, `create` adds `/.amplify/` to the `.gitignore` beside `amplify.jsonc` and prints `Added /.amplify/ to <path> (build output).` With `--output json` it prints one document naming the app and its config file, and this summary, adapter steps included, goes to stderr ([cli-json-output.md](cli-json-output.md#create-env-create-var-set-var-unset-var-upload-var-download)).

`create`, `local init` and a `deploy` that creates the app end with a tip, `Using an AI coding agent? Install the Amplify Gen 3 skill ...`, and an `npx skills add ...` command (on stderr when the command prints JSON). It is for an agent that has no Amplify Gen 3 skill: with this skill loaded, don't run it.

### aws amplifygen3 integration connect

The headline names the action (`Created` or `Connected`); with `--output json` the `action` field carries `created|connected`. Then run `aws amplifygen3 integration get --name <name>` to discover the exact env var keys; never hardcode them. Typed vs bare form and per-type flags: [integration-overview.md](integration-overview.md) "Creating Integrations".

### aws amplifygen3 app edit --git

The confirmation lists the app's git settings, then the environments the command moved. A successful connect or change:

```
✓ App updated:
  - git: https://gitlab.com/acme/my-app
  - branch: develop (the repository's default branch)
  - git-owner: acme
✓ Environment branches updated:
  - production: develop
  - preview: every branch except develop
```

The `git-owner` bullet appears only for GitLab repositories. The note after the branch appears only when `--git-branch` was not passed and the CLI chose it; tell the user which branch production now deploys. Removal (`--git ""`) lists every environment it stopped tracking branches. Tell the user that no environment deploys on a push or pull request any more, rather than summarizing it as a field change:

```
✓ App updated:
  - git: (removed — reverted to local-asset deploys)
    Git integration removed. Deploys now use local assets, and pushes to the repository no longer deploy.
✓ Environment branches cleared:
  - production: no longer tracks any branch
  - preview: no longer tracks any branch
```

If an environment can't be updated after the app was, the command exits non-zero and prints what finishes the change: the `env edit` commands after a connect or change, or `aws amplifygen3 app edit --app <app> --git ""` again after a removal. Run what it prints.

### aws amplifygen3 env edit --git-branch

Success prints a settings summary keyed by flag name: `git-branch`, `deploy-on-push`, `deploy-on-pull-request`, `deploy-on-fork-pull-request`. Cleared branches render as `(cleared)`. With `--output json` the same keys are under `Changes` ([cli-json-output.md](cli-json-output.md#app-edit-env-edit-logs-config-edit)), and a cleared `git-branch` is `[]`. The summary lists only the settings you asked to change, not the values carried forward internally. To read the tracked branches and triggers back, use `aws amplifygen3 env get --env <env> --output json` (`SourceConfig.GitSource`).

Enabling a trigger on an environment that tracks no branch fails with exit 248 and writes nothing:

```
Environment 'preview' does not track any branch, so the deploy triggers have nothing to act on. No settings were changed.
```

Do not retry the same command: add `--git-branch <pattern>` and run it again, as the hint prints (`--git-branch main --deploy-on-push enable`). Turning a trigger off there (`--deploy-on-push disable`, or `disable` on another `--deploy-on-*` flag) exits 0 and changes nothing:

```
Environment 'preview' does not track any branch, so --deploy-on-push is already off. Nothing to do.
```

### aws amplifygen3 app edit --firewall-web-acl

Associates a custom WAF Web ACL, or clears it with `""`. `aws amplifygen3 app get` reads the result back under `Security`: `Firewall ARN` and `Firewall status` when set, `Firewall: Secured by default` when cleared. Clearing reverts to the managed firewall — the app is never left unprotected. Detail: [firewall.md](firewall.md).

### aws amplifygen3 app edit --backend add

Creates the backend in the cloud, without a deployment:

```
✓ App updated:
  - backend: added
    The backend is being created. Run 'aws amplifygen3 app get' to check its status.
```

`app get` shows `Backend.Status` `CREATING` until it is `READY`. The stderr note says no local file changed: `amplify.jsonc` still needs its `backend` block (`local backend add`). On an app that already has a backend it prints `already has a backend, so there is nothing to add.` and exits 0. Detail: [backend-add.md](backend-add.md).

### aws amplifygen3 domain add / verify

`domain add` reports the domain, the environment it attached to and its status. In `route53` mode it creates the DNS records itself; in `manual` and `ns-delegation` mode it prints the records to add at the provider (or the `domain get <domain>` command that prints them once they are ready). Give those records to the user verbatim; the domain stays unverified until they resolve. `domain verify --watch` blocks until the domain is live; a `10` exit while watching is "still verifying", not a failure (pass `--timeout` so it waits for the outcome). Confirm the end state with `aws amplifygen3 domain get <domain>`. Detail: [domains.md](domains.md).

### aws amplifygen3 access-control enable / edit / disable

One line per environment (`✓` done, `✗` failed with the reason, `…` still provisioning), and the exit code is the verdict: `0` all done, `10` accepted and still provisioning (not failed), an error code if any environment failed. What `--watch` and `disable` print: [access-control.md](access-control.md) "Confirming a change".

### aws amplifygen3 backend publishable-key list|get|revoke

Each environment's backend branch has its own key, which deployments inject; `deploy --create-publishable-key` mints another and moves this deployment and every later one onto it, while the old key keeps working. `publishable-key list` shows the environment's keys without their values, `get --id <apiKeyId>` prints one (the key a deployment injected too), and `revoke --id <apiKeyId>` disables one for good, after the user's go-ahead (`--yes` in an agent session). `list` marks the key the active deployment injects `[deployed]` (`"Deployed": true` with `--output json`; `null`, with a warning, when it could not check). `revoke` refuses that key without `--allow-deployed-key`, even with `--yes`, because revoking it breaks the deployed app until the next deployment, which injects a new key. The key gives the `anon` role and is meant for client code. Anyone holding it can also sign up, so grants and RLS for both `anon` and `authenticated` decide what it reaches. A deployed app already carries one as `AMPLIFY_BACKEND_PUBLISHABLE_KEY`. Detail: [backend-auth-keys.md](backend-auth-keys.md#keys-for-a-deployed-backend).

### aws amplifygen3 local ...

The `local` commands print JSON whenever stdout is not a terminal (piped, in CI, run by an agent) or `--output json` is passed, and human text otherwise. `--query` filters the whole `{"ok", "data", "next_steps"}` document, so its path starts at `data` (`local status --output text --query data.endpoint` prints the endpoint alone), and with it the progress lines go to stderr. `local backend user` is the exception: like `backend user`, it prints text when piped, unless given `--output json`. Check the exit code first: 0 is success; on a failure the error, with its `kind` and `resolution`, is on stderr, and its code is 252 (a bad argument or a missing `--yes`), 253 (the environment, such as no project, Docker or Finch not running, or `not_running`) or 255 (anything else); a `local run` whose dev server exits non-zero exits with its code ([Exit Codes](logs.md#exit-codes)). A `local run` with a web app keeps running with its dev server and never exits: start it in the background and wait for the dev server's ready line ([backend-local-run.md](backend-local-run.md)). Progress lines say `"ok": true` too, with their text as `"info"` (or a `"warning"`), so on a failure the last stdout line can still read `"ok": true`, and the error `{"ok": false, "error": {"kind": ..., "message": ..., "resolution": ...}}` is on stderr: act on `kind` and `resolution` (a failing migration fails `local run` with `migration_failed`, exit 255). Only with exit 0 is the last stdout line the result `{"ok": true, "data": {...}, "next_steps": [...]}`; read the `warning` lines too. `local reset` and `local destroy` without `--yes` fail with `confirmation_required` (exit 252) where they can't ask, and delete nothing. Detail: [backend-local-commands.md](backend-local-commands.md#scripting-json-output-and-exit-codes).

### List commands

An empty list prints a sentence in place of the table and exits 0, with the command that adds one on the next line: `No apps found in this account and region.` (`app list`), `No integrations found in this account and region.`, `No environments in app '<app>'.`, `No domains for app '<app>'.`, and `No deployments in app '<app>'.` (`in environment '<env>' of app '<app>'` with `-e`). `var list` writes its `No variables set for environment '<env>'.` on stderr, so stdout stays `KEY=VALUE` lines and is empty when redirected to a file. `--output json` keeps the shape: `{"apps": []}`, `{"Variables": []}`. `deployment list`'s columns are `DEPLOYMENT ID`, `ENVIRONMENT`, `STATUS`, `CREATED AT` and `URL`.

## Verification Patterns

After each action, confirm success:

| Action | Verification |
|---|---|
| `aws amplifygen3 create` | `amplify.jsonc` exists in the app root |
| `aws amplifygen3 deploy` | Output contains the site URL (`Visit:`) and the console URL (`Monitor:`); before telling the user it's ready, open the site URL ([Before You Hand Off](agent-workflows.md#before-you-hand-off)) |
| `aws amplifygen3 integration connect <type> --name X` | `aws amplifygen3 integration get --name X` returns env var keys |
| `aws amplifygen3 integration connect --name X` | `aws amplifygen3 integration get --name X` shows env in connections |
| `aws amplifygen3 domain add` | `aws amplifygen3 domain get <domain>` shows status |
| `aws amplifygen3 domain verify --watch --timeout <t>` | Exit 0 with `active`: the domain is live. Exit 255 means it failed (`error`) or `<t>` ran out first (`Timed out waiting for <domain> to verify.`) |
| `aws amplifygen3 domain edit <domain> -e <env>` | `aws amplifygen3 domain get <domain>` shows the new environment |
| `aws amplifygen3 deploy -e production` | Output prints `DeploymentID <id> created in Environment production!`, then the `Visit:` and `Monitor:` lines |
| `aws amplifygen3 env create --name <env>` | Output prints `✓ Created environment '<env>' in app '<app>'` (with `--git-branch`, then `Tracks branches: <patterns>`), then `To deploy to it:` with `aws amplifygen3 deploy -e <env>` on the next line |
| `aws amplifygen3 app edit --git` | `aws amplifygen3 app get` shows `Repository:` and `Branch:` rows; output ends with `✓ Environment branches updated:` |
| `aws amplifygen3 app edit --git ""` | `aws amplifygen3 app get` shows no `Repository:` or `Branch:` rows; `env get --env <env> --output json` has no `SourceConfig` |
| `aws amplifygen3 env edit --git-branch` | `aws amplifygen3 env get --env <env> --output json` shows `SourceConfig.GitSource` (`BranchMatchPatterns`, `DeploymentTriggerEvents`); the text `env get` shows them as `Git branches:` and the `Deploy on ...:` lines |
| `aws amplifygen3 app edit --firewall-web-acl` | `aws amplifygen3 app get` shows `Firewall ARN` and `Firewall status` under `Security` (or `Firewall: Secured by default` after `""`); a success is accepted-and-queued, propagation to endpoints is asynchronous |
| `aws amplifygen3 access-control edit --type <team\|oidc>` (no `--env`) | `aws amplifygen3 access-control get` shows the provider with `Status: ACTIVE` |
| `aws amplifygen3 access-control enable --env <env>` | A `✓ <env>` line with exit 0, or `aws amplifygen3 access-control get --env <env>` shows `Status: ENABLED`; exit 10 means still provisioning, not failed |
| `aws amplifygen3 access-control edit --env <env>` | `aws amplifygen3 access-control get --env <env>` shows the new scope, rule and conditions; exit 10 means still provisioning, not failed, so poll `get --env` until `Status: ENABLED` shows the new values |
| `aws amplifygen3 access-control disable --env <env>` | The command alone does not wait for the removal; check `aws amplifygen3 access-control list`, or pass `--watch` (exit 10 means still in progress) |
| Edit `amplify.jsonc` `backend.auth`, then `aws amplifygen3 local run` | It prints `amplify.jsonc changed, restarting the local backend...` then `Local backend is running with the updated config` (`config_changed` in JSON), and `aws amplifygen3 local status` shows auth healthy. `Local backend is already running` means it saw no change |
| Sign-up, then sign-in (`/auth/sign-up/email`, `/auth/sign-in/email`) | `GET /auth/token` with the session cookie returns a `token` |
| `aws amplifygen3 backend publishable-key get --id <apiKeyId>` | The indented value two lines below `Publishable key <id> (status: ...)`; `ApiKey` with `--output json` |
| `aws amplifygen3 backend publishable-key revoke --id <apiKeyId> --yes` | A check mark, then `Revoked key <id> (status: INACTIVE)`, exit 0 (`Status` with `--output json`), and `publishable-key list` shows it `INACTIVE`. Exit `252` with `Nothing was revoked.` means the key is the live deployment's, and nothing changed |

`aws amplifygen3 env get` shows the environment URL, the active deployment's ID and status, and a Settings block: `Rollout:` (`Instant`, or the `--rollout` preset name), `Auto-promote:` (`Enabled` or `Disabled`), `Permissions:` (`Scoped` or `Full`), `Git branches:` (the patterns, or `None`), `Deploy on push:`, `Deploy on PR:` and `Deploy on fork PR:` (`Enabled` or `Disabled`), then, once each is configured, `Firewall logs:` and `Database logs:`. To parse a setting, read it from `env get --env <env> --output json` (`Web.EnvironmentAliasConfig.RoutingMode` for auto-promote, `SourceConfig.GitSource` for branches and triggers).

## Using CLI Help

When the skill reference files don't cover a specific flag or subcommand, use the built-in `help` subcommand (`--help` shows the same page).

```bash
# Top-level: lists all available subcommands
aws amplifygen3 help

# Per-subcommand: shows flags, arguments, and usage
aws amplifygen3 deploy help
aws amplifygen3 integration connect help
aws amplifygen3 integration connect dsql help
aws amplifygen3 logs get help
```

Use help as a fallback for:

- Confirming flag syntax before running a command you're unsure about, or after a command fails on an unrecognized flag
- Discovering flags added in newer CLI versions and not in this skill
- Checking integration types and per-type flags (e.g., `aws amplifygen3 integration connect s3 help`)

Help output reflects the installed CLI version. If a flag documented in this skill isn't available, the AWS CLI may need an update to the latest version.
