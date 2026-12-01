# CLI JSON Output

What `--output json` prints for the commands an agent reads, so a result is parsed with `jq` or `--query` rather than read off the text view. When to reach for it, and how to run commands without prompts: [agent-workflows.md](agent-workflows.md#command-output-parsing).

## Contents

- [How It Works](#how-it-works)
- [deploy](#deploy)
- [create, env create, var set, var unset, var upload, var download](#create-env-create-var-set-var-unset-var-upload-var-download)
- [app edit, env edit, logs-config edit](#app-edit-env-edit-logs-config-edit)
- [app list, app get](#app-list-app-get)
- [env list, env get](#env-list-env-get)
- [deployment list, deployment get](#deployment-list-deployment-get)
- [var list, var get](#var-list-var-get)
- [integration list](#integration-list)
- [domain list, domain get, domain edit, domain verify](#domain-list-domain-get-domain-edit-domain-verify)
- [cache purge, cache revalidate](#cache-purge-cache-revalidate)
- [telemetry enable, disable](#telemetry-enable-disable)
- [access-control get, list, enable, disable](#access-control-get-list-enable-disable)
- [migration list](#migration-list)
- [backend user list, get](#backend-user-list-get)

## How It Works

- `--output json` (or any `--query`) turns a command below into one JSON document on stdout. `--query` takes a JMESPath expression: `aws amplifygen3 app list --output json --query 'apps[].AppName'` prints the app names as a JSON array.
- Only the flag switches it: with `AWS_DEFAULT_OUTPUT=json` alone the command keeps its text view.
- Under `--output` or `--query`, prompts, menus, progress (such as `Waiting for IAM role to become available...`) and notes go to stderr, so stdout holds only the document and pipes to `jq` as is. A command that changes nothing (an interactive edit with nothing picked) still prints a document.
- The `local` commands (except `local backend user`) print their own document, `{"ok": true, "data": {...}, "next_steps": [...]}`, so a `--query` on them starts at `data`: `aws amplifygen3 local status --output text --query data.endpoint`. Their JSON, errors and exit codes: [backend-local-commands.md](backend-local-commands.md#scripting-json-output-and-exit-codes).
- An error stays text on stderr. Add `--cli-error-format json` to get `{"Code", "Message"}` there instead, plus `Hint`, `Retryable`, `DeploymentId` and `RequestId` when the CLI knows them, and act on the exit code first: `249` not found, `252` a refused prompt or a missing flag.
- Keys are the service's (`AppName`, `DeploymentId`) except the wrapper keys and the fields the CLI adds, noted per command. An optional field that is unset is left out. Timestamps (`CreatedAt`, `UpdatedAt`, ...) are ISO 8601 strings with a UTC offset; the examples below leave them out.

## deploy

`deploy --output json` prints its progress on stderr and one document on stdout: the deployment as `deployment get --id <id> --output json` shows it, plus `Readiness` (the backend's status and each URL checked, with `Status` `SERVING`, `REFUSED` or `NOT_SERVING`). With `--no-wait` it is the created deployment. A failed `deploy`'s JSON error also carries `DeploymentId` and `RequestId`.

## create, env create, var set, var unset, var upload, var download

Under `--output json` (or `--query`), these print one document:

- `create`: `{"AppName", "AppArn", "Environments": ["preview", "production"], "ConfigFile", "ConfigFileStatus"}`, plus `GitRepository` and `ProductionBranch` for an app created with `--git`. `ConfigFileStatus` is `created`, `updated` or `unchanged`, for the `amplify.jsonc` it wrote. The text summary still prints, on stderr, because it carries the framework adapter steps left to do by hand; read them there. `app get` has the rest.
- `env create`: `{"AppName", "EnvironmentName", "EnvironmentArn"}`; `env get` has the rest.
- `var set`: `{"AppName", "Key", "Type", "Scope", "Comment", "Environments": [{"EnvironmentName", "Status", "Error"}]}`, never the value (`Scope` and `Comment` only when passed; `Status` `SUCCEEDED`, `FAILED` or `IN_PROGRESS`, and `Error` for each environment that did not succeed). The exit code still says whether it worked.
- `var unset`: `{"AppName", "Key", "Environments": [{"EnvironmentName", "Status", "Error"}]}`, with `Status` and `Error` as for `var set`. With one environment, a key that is not set there is an error on stderr and prints no document.
- `var upload`: `{"AppName", "EnvironmentName", "File", "Uploaded": [{"Key", "Type"}], "Skipped": [{"Key", "IntegrationName"}]}`, never a value. With `-e` repeated it is `{"AppName", "File", "Environments": [...]}`, one entry per environment with `Status`, `Error` as for `var set`, `Skipped`, and `Uploaded` where it succeeded; every environment is read before any is written. Its question about which variables are secret goes to stderr; in an agent session, answer it with `--secrets`.
- `var download`: `{"AppName", "EnvironmentName", "File", "Keys": [...]}`, the keys written to the file and never a value (secrets are written empty, as in the text view).

## app edit, env edit, logs-config edit

Under `--output json` (or `--query`), each prints one document of what it sent instead of its summary, keyed by option name as the summary is:

- `app edit`: `{"AppName", "Changes": {...}}`, with `install-command`, `build-command`, `output-dir`, `root-dir`, `git`, `git-branch`, `git-owner`, `backend` (`add` or `remove`) and `firewall-web-acl` as set. `""` is a cleared value, as on the command line. `git-branch` is there when the CLI chose the production branch for you too. The confirmation lines and the environments it moved go to stderr.
- `env edit` and `logs-config edit`: `{"AppName", "EnvironmentName", "Changes": {...}}`, for example `{"auto-promote": "disable", "access-log-cwl-sampling-rate": 25}`. Rates are numbers and `git-branch` is a list. `logs-config edit` lists the 5% `access-log-cwl-sampling-rate` it sets on its own too.

`Changes` is `{}` when the edit sent nothing, as `--backend remove` on an app with no backend. The document says what was sent, not the result: read it back with `app get`, `env get --output json` or `logs-config get`.

```json
{"AppName": "shop-web", "EnvironmentName": "staging",
 "Changes": {"auto-promote": "disable", "access-log-cwl-sampling-rate": 25}}
```

## app list, app get

`app list`: `{"apps": [...]}`, each with `AppName`, `AppArn`, `CreatedAt` and `UpdatedAt`.

`app get`: four keys.

- `App`: the app's record, with `AppName`, `AppArn`, and `Web.BuildConfig` holding `InstallCommand`, `BuildCommand` and `OutputDirectory`.
- `Backend`: `null` for an app without a backend; on such an app `backend publishable-key list` exits `249` (`No branch found for environment 'preview' of app '<app>': the app has no backend, ...`). Otherwise `{"Status", "DatabaseUsage"}`: `DatabaseUsage.MonthlyBackendCapacityUnitHours` is the backend capacity unit hours (BCU-hours) all of the backend's databases used this UTC calendar month, `0` when they used none, and `DatabaseUsage.LastUsedAt` is their last use. `DatabaseUsage` is absent when the service could not read the BCU-hours; that is not `0`. `App.Backend` carries the same `DatabaseUsage`. `branch get --output json` carries one branch's `Backend.DatabaseUsage`: its own `MonthlyBackendCapacityUnitHours` (absent on its own when the service has no per-branch figure), `StorageBytes`, `Connections`, `LastUsedAt` and `SampledAt`.
- `Security`: `{"Firewall": "Secured by default"}` for the managed firewall.
- `Environments`: `[{"name", "type", "url"}]`, in lower case; `url` is `"-"` until the environment's first deploy. On an app with a backend each entry also has `applied_backend_config`, shaped as `env get`'s `AppliedBackendConfig`.

```json
{
  "App": {"AppName": "shop-web", "AppArn": "arn:aws:amplifygen3:us-east-1:111122223333:app/shop-web",
          "Web": {"BuildConfig": {"InstallCommand": "npm install", "BuildCommand": "npm run build", "OutputDirectory": "dist"}}},
  "Backend": null,
  "Security": {"Firewall": "Secured by default"},
  "Environments": [{"name": "preview", "type": "PREVIEW", "url": "https://preview-ab12--shop-web.amplify.app"},
                   {"name": "production", "type": "PRODUCTION", "url": "-"}]
}
```

## env list, env get

`env list`: `{"environments": [...]}`, each with `EnvironmentName`, `EnvironmentArn`, `Type` (`PRODUCTION`, `PREVIEW` or `CUSTOM`), `Web` (its access-log settings) and `Url`, the leader URL (`""` before the first deploy).

`env get`: the environment's record plus three keys the CLI adds, `Url` (`"-"` before the first deploy), `ActiveDeployment` (`{"DeploymentId", "Status"}`, or `null` before the first deploy) and `AppliedBackendConfig` (`{"BranchName", "Database", "Auth"}`, the settings the serving deployment's backend branch runs, or `null` without one). It also has `EnvironmentRoleArn`, `EnvironmentRolePermissionMode` (`SCOPED` on a new environment) and `GradualRolloutConfig.PresetConfig.Preset` (`ALL_AT_ONCE`, the `instant` rollout).

```json
{
  "AppName": "shop-web", "EnvironmentName": "preview", "Type": "PREVIEW",
  "EnvironmentRoleArn": "arn:aws:iam::111122223333:role/Amplify-shop-web-preview-role-1a2b3c4d",
  "EnvironmentRolePermissionMode": "SCOPED",
  "GradualRolloutConfig": {"PresetConfig": {"Preset": "ALL_AT_ONCE"}},
  "Web": {"EnvironmentAliasConfig": {"RoutingMode": "AUTO_ROUTE_TO_LATEST"},
          "SkewProtectionConfig": {"Status": "ENABLED", "CookieMaxAgeSeconds": 86400}},
  "Url": "https://preview-ab12--shop-web.amplify.app",
  "ActiveDeployment": {"DeploymentId": "k3x9w2q7mz", "Status": "SUCCEEDED"}
}
```

## deployment list, deployment get

`deployment list`: `{"deployments": [...]}`, each with `DeploymentId`, `EnvironmentName`, `Status` (`SUCCEEDED` once it is live), `DomainName` (that deployment's own URL, with `https://` once it has `SUCCEEDED`; before that it can be a bare host or absent), `SourceConfig` (`ManualUploadSource` for an upload from the CLI), `CreatedAt`, `StartedAt`, `EndedAt`, and `Active` (`true` on the deployment its environment serves now; absent for an environment whose alias the CLI could not read, which it names in a warning on stderr).

`deployment get`: the same fields, plus:

- `Aliases`: the URLs routed to it; the entry with `"Type": "ENVIRONMENT"` is the environment's leader URL, with its `RoutingConfig` weights.
- `SessionPolicy`: the runtime's IAM policy, as a JSON string.
- `"Active": false` when `deployment get` without `--id` found no deployment routed in the environment and shows its newest instead.

With `--watch`, the JSON is printed once the deployment settles, and `Watching the deployment...` goes to stderr.

```json
{
  "DeploymentId": "k3x9w2q7mz", "EnvironmentName": "preview", "Status": "SUCCEEDED",
  "DomainName": "https://k3x9w2q7mz--shop-web.amplify.app",
  "SourceConfig": {"ManualUploadSource": {"SourceUploadId": "<id>", "SourceType": "PREBUILT_ARTIFACT"}},
  "Aliases": [{"AliasName": "preview", "Type": "ENVIRONMENT", "Url": "https://preview-ab12--shop-web.amplify.app",
               "RoutingConfig": [{"DeploymentId": "k3x9w2q7mz", "Weight": 100}]}],
  "SessionPolicy": "{\"Version\":\"2012-10-17\",\"Statement\":[...]}"
}
```

## var list, var get

`var list`: `{"Variables": [...]}`; `{"Variables": []}` for an environment with none. Only the variables you set are listed; `var list --all` adds the ones connected integrations provide, each with `SourceIntegrationName` (in the text view, a trailing `# integration: <name>`), and without `--all` stderr says how many it left out. `var get <KEY>` on a key that is not set exits `249`.

## integration list

`integration list`: `{"integrations": [...]}`; `{"integrations": []}` when the account has none.

## domain list, domain get, domain edit, domain verify

`domain list`: `{"domains": [...], "defaultDomains": [...]}`. Each `defaultDomains` entry is `{"DomainName", "EnvironmentName", "Url"}`, for an environment that has been deployed; the key is left out until one has been, and with `--all-apps`. `domain get <domain>` on a domain the app does not have exits `249`.

```json
{"domains": [],
 "defaultDomains": [{"DomainName": "preview-ab12--shop-web.amplify.app", "EnvironmentName": "preview",
                     "Url": "https://preview-ab12--shop-web.amplify.app"}]}
```

`domain edit`: `{"DomainName", "AppName", "Routing", "DomainStatus", "DnsRecords"}`. `Routing` is what was sent, shaped as `domain get` shows it; `DnsRecords` is left out when the read-back after the update failed or had none. Its menu and prompts, without a routing flag, go to stderr.

`domain verify`: `{"DomainName", "AppName", "Status"}`, plus `DomainStatus`, `StatusReasonCode` and `StatusMessage` when the service sent them. `Status` is the word the text view ends with (`active`, `verifying`, `deleting`, `error`, or `removed` under `--watch`), and the exit code is the text view's: act on it first. With `--watch` the document is printed once, at the end.

## cache purge, cache revalidate

`{"AppName", "EnvironmentName", "DeploymentId", "CacheTags"}`, plus `ExpirationPeriodSeconds` when `revalidate` passed `--expiration-period`: the request that was submitted. The service only accepts it, so the document says what was asked for, not that an entry was dropped ([isr-cache.md](isr-cache.md)).

## telemetry enable, disable

`{"Enabled": true}` or `{"Enabled": false}`, the setting stored in `~/.aws/amplify/telemetry.json`. When `AWS_AMPLIFY_TELEMETRY` or `AWS_CLI_SESSION_ID_DISABLED` overrides it, the note saying so stays on stderr.

## access-control get, list, enable, disable

`access-control get` (no `--env`): `{"IdentityProvider": ..., "AccessControls": [...]}`; `{"IdentityProvider": null, "AccessControls": []}` until an identity provider is configured. `access-control get --env <env>` on an environment without access control exits `249`.

`access-control list`: a bare JSON array, no wrapper key; `[]` when no environment has access control.

`access-control enable` and `disable`: `{"AppName", "Environments": [{"EnvironmentName", "Status", "Error"}]}`, one entry per `--env`, in place of the summary and the per-environment lines. `Status` is `SUCCEEDED`, `FAILED` or `IN_PROGRESS`, with `Error` for each environment that did not succeed. `IN_PROGRESS` means accepted and still provisioning, as after a `--watch` the agent cap stopped, and the exit code is then `10`. `access-control edit --env` has no document: it prints its per-environment lines under `--output json` too, so read the result back with `access-control get --env <env>` ([access-control.md](access-control.md#confirming-a-change)). `env delete`, `var unset`, `domain remove` and `deployment abort` print one document too.

```json
{"AppName": "shop-web",
 "Environments": [{"EnvironmentName": "preview", "Status": "SUCCEEDED"},
                  {"EnvironmentName": "staging", "Status": "FAILED",
                   "Error": "Access control is already enabled on environment 'staging'. Use 'aws amplifygen3 access-control edit --env staging' to modify its scope, rule, or conditions."}]}
```

## migration list

`migration list`: `{"app", "environment", "migrations", "applied", "pending", "latestMigration", "backendStatus"}`; on an app without a backend `applied` is `[]`, every file in `migrations/` is `pending`, and `latestMigration` and `backendStatus` are `null`. What the command compares: [backend-migrations-applied.md](backend-migrations-applied.md).

## backend user list, get

`backend user list` and `local backend user list`: `{"Items": [...], "Total": <n>}`, one item per user; `get`, `create` and `edit` print one user, `{"Id", "Email", "Name", "EmailVerified", "CreatedAt", "UpdatedAt", ...}`. There is no `{"ok", "data"}` wrapper, unlike the other `local` commands. Without `--output` or `--query` they print text, even when piped ([backend-auth-users.md](backend-auth-users.md)).
