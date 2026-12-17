# Custom Integration

The `custom` type connects a service Amplify Gen 3 has no first-party integration for. It covers two shapes with the same command:

- **A third-party service** reached over HTTPS — for example Supabase or NeonDB (managed Postgres), Clerk or Auth0 (auth), Stripe (payments). There is no AWS resource, so the integration carries only the environment variables you supply. Amplify Gen 3 does not model these services — nothing about a named provider is special-cased, so any HTTPS service follows the same pattern.
- **Another AWS resource** you already own, identified by `--arn` (SQS queue, SNS topic, EventBridge bus, …).

Custom integrations carry their own environment variables and secrets, which you can reuse across apps and environments. An API key or other credential the app reads at runtime needs none of this: `aws amplifygen3 var set <KEY> --secret` stores it in an environment with no mode change ([core-var.md](core-var.md)). Use a custom integration when the user wants one, when several apps or environments share the service's values, or for an AWS resource; connecting one needs `full` role-permissions mode (below).

## Contents

- [Configuration](#configuration): the two quick starts, `full` mode, [role first when the service is known up front](#service-known-up-front-role-first-then-the-app), connect flags
- [Adding a third-party service](#adding-a-third-party-service)
- [Secrets](#secrets)
- [Lifecycle](#lifecycle)
- [Troubleshooting](#troubleshooting)

## Configuration

### Quick start: a third-party service (no AWS resource)

```bash
# Values for the secret keys are read from a dotenv file, not the command line.
# Keep it outside the app's folder and its repository (deploy uploads the folder), and delete it after.
secrets=$(mktemp)
printf 'SERVICE_API_KEY=%s\n' "$SERVICE_API_KEY" > "$secrets"   # the value from the environment, never typed into the command

aws amplifygen3 integration connect custom --name my_service \
  --integ-env-var SERVICE_URL=https://api.example.com \
  --integ-secret-env-var SERVICE_API_KEY \
  --integ-secret-env-file "$secrets"
rm -f "$secrets"
```

A `custom` integration connects only to an environment in `full` role-permissions mode, with or without `--arn`: on a `scoped` environment (the default) the typed `connect` still creates the integration, then fails with `✗ preview: Integration type 'custom' does not support scoped permissions and cannot be connected to an environment whose role permission mode is SCOPED.` In `full` mode the app can use every permission of the environment's IAM role (the role Amplify Gen 3 creates has the AWS managed `PowerUserAccess` policy; `aws amplifygen3 env edit --role-arn` gives the environment your own role instead), so get the user's go-ahead before `aws amplifygen3 env edit --env preview --role-permissions-mode full`, then connect again with the bare form. The CLI sends the environment's current role with the switch. `full` stays on until `--role-permissions-mode scoped` switches it back, which is refused while a `custom` integration is connected to the environment (disconnect it first) and reaches only later deployments ([what-not-to-do.md](what-not-to-do.md)). `var set --secret` needs no mode change.

`--arn` is omitted, so there is no backing resource: `aws amplifygen3 integration get --name my_service` prints no `ARN:` line. Connect more environments with the bare form — see [integration-overview.md](integration-overview.md) "Connecting and Disconnecting".

### Quick start: another AWS resource by ARN

If the app does not exist yet, start with [its role](#service-known-up-front-role-first-then-the-app) instead: then `full` mode never exposes a `PowerUserAccess` role. Amplify Gen 3 does not create the resource — bring one that already exists. If it does not exist yet, help the user create it with the plain AWS CLI first (`aws sqs create-queue`, `aws sns create-topic`, `aws dynamodb create-table`, …), then pass its ARN:

```bash
aws amplifygen3 integration connect custom --name orders_queue \
  --arn arn:aws:sqs:us-east-1:123456789012:orders \
  --integ-env-var QUEUE_URL=https://sqs.us-east-1.amazonaws.com/123456789012/orders \
  -e preview
```

The ARN is recorded for reference only and grants the app no access. As for every custom integration, **the environment must be in `full` role-permissions mode**, and the app then reaches the resource through the environment role's own permissions (get the user's go-ahead first, as above):

```bash
aws amplifygen3 env edit --env preview --role-permissions-mode full
```

### Service known up front: role first, then the app

Only when the user says, before the app exists, that it will call an AWS service with no typed integration (`aws amplifygen3 integration connect help` lists the typed ones). Such a service connects as a `custom` integration, which needs the environment in `full` role-permissions mode. The default order ends in a flip: create scoped, watch the custom connect fail, switch to `full`, where a CLI-created role exposes `PowerUserAccess`. Known up front, invert it: write a least-privilege role first, create the app in full mode, and the app never holds a permission the user didn't write. Full mode still needs the user's go-ahead. On this role it exposes only the statements below.

**Trust policy.** One role per environment, like the roles the CLI creates. It trusts the Amplify Gen 3 service principal, `amplifygen3.amazonaws.com`, for this account's app and one environment (`aws:SourceAccount`, `aws:SourceArn`). Show the user this document, since `create-role` below reads it from `trust.json`. The ARNs come from the app name, so pick the name now.

```json
{"Version": "2012-10-17", "Statement": [{
  "Effect": "Allow",
  "Principal": {"Service": "amplifygen3.amazonaws.com"},
  "Action": "sts:AssumeRole",
  "Condition": {"StringEquals": {
    "aws:SourceAccount": "<account>",
    "aws:SourceArn": "arn:aws:amplifygen3:<region>:<account>:app/<app>/environment/<env>"
  }}
}]}
```

**Permissions.** Every app needs the build log statements: the role writes each deployment's build log. An app with server code also needs the environment's `runtime-logs.local` group, which holds middleware output too, and the cache pair, which the framework adapters call for `revalidateTag` and on-demand revalidation. Build and runtime logging stop without their statements. Add the target service's own statements on top, scoped to its resource ARN, such as the one table or queue.

```json
{"Version": "2012-10-17", "Statement": [
  {"Sid": "PushLogs", "Effect": "Allow",
   "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
   "Resource": [
     "arn:aws:logs:<region>:<account>:log-group:/aws/amplifygen3/<app>/build:log-stream:*",
     "arn:aws:logs:<region>:<account>:log-group:/aws/amplifygen3/<app>/<env>/runtime-logs.local:log-stream:*"]},
  {"Sid": "CreateLogGroups", "Effect": "Allow",
   "Action": "logs:CreateLogGroup",
   "Resource": [
     "arn:aws:logs:<region>:<account>:log-group:/aws/amplifygen3/<app>/build:*",
     "arn:aws:logs:<region>:<account>:log-group:/aws/amplifygen3/<app>/<env>/runtime-logs.local:*"]},
  {"Sid": "CacheInvalidation", "Effect": "Allow",
   "Action": ["amplifygen3:StartCacheRevalidation", "amplifygen3:ResetCache"],
   "Resource": "arn:aws:amplifygen3:<region>:<account>:app/<app>/environment/<env>/deployment/*"}
]}
```

An app with a backend needs two more: `amplifygen3:Connect` (deployed server code reaching the backend) and `signin:CreateOAuth2Token` (its database tokens).

```json
{"Version": "2012-10-17", "Statement": [
  {"Sid": "BackendConnect", "Effect": "Allow", "Action": "amplifygen3:Connect",
   "Resource": "arn:aws:amplifygen3:<region>:<account>:app/<app>/environment/<env>/branch/*",
   "Condition": {"StringEquals": {"aws:ResourceAccount": "<account>"}}},
  {"Sid": "BackendDatabaseToken", "Effect": "Allow", "Action": "signin:CreateOAuth2Token",
   "Resource": "arn:aws:signin:<region>:<account>:service-principal/amplifygen3.amazonaws.com"}
]}
```

**Then roles, app, attach, connect.** Fill in `<env>` once per environment and create a role for each:

```bash
aws iam create-role --role-name my-app-preview-amplify --assume-role-policy-document file://trust.json   # the trust policy above
aws iam put-role-policy --role-name my-app-preview-amplify --policy-name baseline --policy-document file://perms.json   # the baseline + the service's statements
# the same two commands for production, with <env> = production

aws amplifygen3 create --name my-app --role-permissions-mode full
aws amplifygen3 env edit --role-arn arn:aws:iam::<account>:role/my-app-preview-amplify --env preview
aws amplifygen3 env edit --role-arn arn:aws:iam::<account>:role/my-app-production-amplify --env production
aws amplifygen3 integration connect custom --name orders --arn <resource-arn>
```

The connect succeeds first try. `create` still makes its `PowerUserAccess` roles. They sit unused once every environment has your role (`EnvironmentRoleArn` in `aws amplifygen3 env get -e <env> --output json`), and `app delete` does not remove them: it deletes only the role each environment uses, and keeps a role it did not create ([core-app.md](core-app.md)). With the user's go-ahead, delete them by hand: `aws iam detach-role-policy --role-name <role> --policy-arn arn:aws:iam::aws:policy/PowerUserAccess`, then `aws iam delete-role --role-name <role>`. Role edits apply out-of-band: they reach running deployments and don't roll back with one. A deploy stuck in `IAM role still propagating; retrying` until the CLI gives up ("still propagating to STS after 6 attempts. This is usually transient") is transient only right after the role was created or swapped. When it persists, the service cannot assume the role: fix the trust policy (principal, account, environment ARN), not the app.

### Connect flags (`connect custom`)

| Flag | Notes |
|---|---|
| `--name` | Required. Unique in the account and Region. |
| `--arn` | **Optional** for this type. Full ARN of any AWS resource. Omit it for a service with no AWS resource. |
| `--integ-env-var KEY=VALUE` | Plaintext variable. Repeatable. The value can't be empty: `KEY=` fails before anything is changed (exit 252, `Value for environment variable 'KEY' cannot be empty.`). To remove a variable, use `aws amplifygen3 integration edit --name <name> --integ-env-var-unset KEY`. |
| `--integ-secret-env-var KEY` | Key only, repeatable. The value comes from `--integ-secret-env-file`. Stored `SENSITIVE`. |
| `--integ-secret-env-file` | Dotenv file (`KEY=VALUE` per line, `#` comments, quoted values). Read **only** for the keys named by `--integ-secret-env-var`; every other key is ignored, so a project `.env` can be passed safely. It must be a regular file: a pipe (`<(...)`, or `/dev/stdin` after `\|`) is refused (`--integ-secret-env-file not found: /dev/fd/63.`). |
| `--prefix` | Uppercase snake_case prefix on every variable this integration deploys. Must accompany the env-var flags; a prefix alone has nothing to rename for this type. Typed form only. |
| `--tags` | `key=value,key=value` on the integration configuration. Typed form only. |
| `--env` | Optional. Defaults to `preview`. Repeat `-e`/`--env` for several environments; comma-separated lists are rejected. |

`--id` is **not accepted** for `custom` — a bare id carries no service, region, or account, so there is no way to build an ARN from it. Pass `--arn` instead.

## Adding a third-party service

When a custom integration is the choice (see the top of this file):

1. **Determine the environment variables the service's SDK reads.** Take them from the provider's own SDK documentation — endpoint/URL, API key or token, project or region identifiers (for example, Supabase's SDK reads a project URL and API keys; Clerk's reads a publishable and a secret key). You may need to open the provider's console to obtain the values.
2. **Create the custom integration** with `aws amplifygen3 integration connect custom`, passing non-sensitive values with `--integ-env-var` and naming every credential with `--integ-secret-env-var` plus a `--integ-secret-env-file` that holds its value. A connection URL that embeds a password (as most Postgres URLs, `postgres://user:password@host/db`, do) is a credential too.
3. **Connect it to each environment** that needs it with `aws amplifygen3 integration connect`. Each one must be in `full` role-permissions mode (see the quick start above), so get the user's go-ahead before switching it.
4. **Install the provider's SDK and read the variables at runtime** — server-side only.

```typescript
// Server-side only: API route, server component, server action, or loader.
const client = createServiceClient({
  url: process.env.SERVICE_URL!,
  apiKey: process.env.SERVICE_API_KEY!,
})
```

## Secrets

Secret values are never typed on the command line: `--integ-secret-env-var` names the key and the value is read from the dotenv file, so it stays out of shell history. Stored values are marked `SENSITIVE` and are never returned in plaintext — `integration get` shows the key with its value masked as `******** (SENSITIVE)`. To rotate a secret, re-run `integration edit` with the same key and an updated file.

## Lifecycle

```bash
# Change, add, or remove variables (unmentioned variables are left untouched)
aws amplifygen3 integ edit --name my_service --integ-env-var SERVICE_URL=https://api2.example.com
aws amplifygen3 integ edit --name my_service --integ-env-var-unset LEGACY_FLAG
aws amplifygen3 integ edit --name my_service --prefix BILLING     # rename the whole set
aws amplifygen3 integ edit --name my_service --no-prefix          # drop the prefix

# Disconnect from an environment, then delete the integration (after the user confirms)
aws amplifygen3 integ disconnect --name my_service -e preview
aws amplifygen3 integ delete --name my_service --yes   # --yes skips the confirmation prompt; required in non-interactive shells
```

Edits take effect on the next deployment to a connected environment. The resource ARN cannot be edited — delete and recreate the integration to point it at a different ARN.

## Troubleshooting

- **`Integration 'X' not found`** / **`Integration 'X' already exists, ...`**: [troubleshooting-errors.md](troubleshooting-errors.md#integration-connect-errors).
- **`✗ <env>: Integration type 'custom' does not support scoped permissions and cannot be connected to an environment whose role permission mode is SCOPED`** (exit 255, after `✗ Created Custom integration '<name>', but could not connect it to any environment`, with `(<arn>)` after the name when `--arn` was passed): every custom integration, ARN or not, needs the environment in `full` mode. With the user's go-ahead, `aws amplifygen3 env edit --env <env> --role-permissions-mode full`, then `aws amplifygen3 integration connect --name <name> -e <env>`; the integration already exists, so don't re-run the typed form. The note printed after it (`integration '<name>' was created but is not connected to any environment`) gives that connect command, and `integ delete` to remove the integration instead.
- **`Invalid AWS resource ARN`** — `--arn` must be shaped `arn:<partition>:<service>:<region>:<account>:<resource>`. Region and account may be empty (`arn:aws:s3:::bucket`), the rest may not.
- **`--integ-secret-env-var requires --integ-secret-env-file`** / **`Secret env var 'X' has no value`** — name the key *and* include it in the dotenv file.
- **`--integ-secret-env-file is read only for the keys named via --integ-secret-env-var`** — a file on its own does nothing; name the secret keys, and pass plaintext values with `--integ-env-var`.
- **Variables missing at runtime** — confirm the integration is connected to that environment (`aws amplifygen3 integration get --name <name>`) and redeploy.
