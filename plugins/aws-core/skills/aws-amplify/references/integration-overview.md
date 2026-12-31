# Integrations Overview

Integrations connect your Amplify Gen 3 application to AWS services by exposing connection details as environment variables. Amplify Gen 3 handles IAM permissions and credential management automatically.

The `integration` subcommand (alias: `integ`) manages integration resources. Both `aws amplifygen3 integration <cmd>` and `aws amplifygen3 integ <cmd>` are equivalent.

## Contents

- [Supported Services](#supported-services)
- [Creating Integrations](#creating-integrations)
- [Connecting and Disconnecting](#connecting-and-disconnecting)
- [Deleting Integrations](#deleting-integrations)
- [Editing Integrations](#editing-integrations)
- [Prefix for Multiple Integrations](#prefix-for-multiple-integrations)
- [Per-Environment Configuration](#per-environment-configuration)
- [Where Integration Variables Are Available](#where-integration-variables-are-available)
- [How It Works Under the Hood](#how-it-works-under-the-hood)

## Supported Services

| Service | Type | Environment Variables |
|---|---|---|
| Amazon Aurora DSQL | `dsql` | `PGHOST`, `PGPORT`, `PGSSLMODE`, `DSQL_REGION`, `PGDATABASE`, `PGUSER`, `DSQL_ADMIN_USER` |
| Amazon S3 | `s3` | `BUCKET_NAME`, `BUCKET_REGION` |
| Amazon Bedrock | `bedrock` | `BEDROCK_REGION`, `BEDROCK_MODEL_ID` (only when created with `--arn`) |
| Any other AWS resource, or a third-party service | `custom` | Customer-supplied — see [integration-custom.md](integration-custom.md) |

`dsql`, `s3`, and `bedrock` are the first-party integrations — see [integration-aws.md](integration-aws.md) for per-service configuration and code, including AI text generation and [streaming a response to the browser](integration-aws.md#streaming-responses) with the AI SDK's `streamText`. The `custom` type covers everything else (any other AWS resource, or a third-party service) — see [integration-custom.md](integration-custom.md). There is no `backend` type, so the CLI can't connect one app to another app's backend; [backend-available.md](backend-available.md) says what to offer instead.

Env var names are assigned by the integration and resolved at deploy time. Always confirm the exact keys for a given integration with `aws amplifygen3 integration get --name <name>` rather than hardcoding them. DSQL uses standard libpq variables (`PG*`) and IAM token authentication — there is no static password; connect through `AuroraDSQLPool`, which mints tokens automatically.

## Creating Integrations

Integrations are top-level resources in your AWS account and Region, so one integration can be connected to environments in several apps. One command registers an existing AWS resource as an integration and connects it: `aws amplifygen3 integration connect <type> --name <name> [--arn <arn>]`. The type as first positional is the creation gate: with it, the CLI creates the integration and connects it; without it, the CLI only wires an integration that already exists.

Amplify Gen 3 does not create the resource — bring one that already exists. Ask the user for its ARN (or bucket name); never invent one. A resource that does not exist yet has to be created outside Amplify Gen 3 first. It must be in the app's AWS account: `connect` refuses a bucket in another account (`Access denied to the S3 bucket. Verify that the bucket is owned by your account ...`), a cluster in another account (`The DSQL cluster must belong to the same account as the integration.`) and a `custom` ARN that names another account (`The target resource must belong to the same account as the integration.`); a `custom` ARN with an empty account field, such as `arn:aws:s3:::bucket`, is accepted.

```bash
# Register an existing DSQL cluster
aws amplifygen3 integration connect dsql --name my_database --arn <your-cluster-arn>

# Register an existing S3 bucket by name (or --arn arn:aws:s3:::your-bucket)
aws amplifygen3 integration connect s3 --name my_storage --id your-bucket

# Register a Bedrock integration (--arn <foundation-model or inference-profile ARN> pins one model, only at creation)
aws amplifygen3 integration connect bedrock --name my_model --app my-app
```

S3 takes `--id` (bucket name) or `--arn` (bucket ARN), not both; DSQL requires `--arn` (cluster ARN) and rejects `--id`. Omitting the resource fails with exit code 252. Bedrock does not accept `--id` and takes an optional `--arn`: a foundation-model or system-defined inference-profile ARN pins that one model, and without it the integration allows every foundation model and inference profile (details in [integration-aws.md](integration-aws.md) "Amazon Bedrock"). The `custom` type takes an optional `--arn` and can be env-var-only — see [integration-custom.md](integration-custom.md).

The output headline names the action taken (`Created` for the typed form, `Connected` for the bare form or a reused name); with `--output json`, the `action` field carries `created|connected`. What the command creates is the integration, not the AWS resource:

```
✓ Created S3 integration 'assets' (arn:aws:s3:::my-bucket)
```

A typed `connect <type>` on a `--name` that already exists reuses that integration and prints `✓ Connected existing <Type> integration '<name>'`. It fails with "already exists" only when the type or the resource differs (exit 248), or when `--prefix`, `--tags` or an env-var flag is passed (exit 252; `integration edit` changes the prefix and variables, and tags can't be changed). The bare form (`connect --name <name>`) connects an existing integration without restating it.

## Connecting and Disconnecting

The typed `connect <type>` form connects on creation (`--env` defaults to `preview`). To connect an existing integration to more environments, use the bare form (no type):

```bash
# Connect an existing integration to a single environment
aws amplifygen3 integration connect --name my_database --env production

# Connect to multiple environments at once (repeat -e; comma lists are rejected)
aws amplifygen3 integ connect --name my_database -e preview -e production

# Disconnect from an environment (one -e per command; run it once per environment)
aws amplifygen3 integ disconnect --name my_database -e preview
```

Bare `connect` is idempotent: re-running it and already-connected environments succeed. Bare `connect` on a name that does not exist fails with "not found"; pass the type to create it. The missing-resource, `not found` and `already exists` errors of `connect`, with their fixes: [troubleshooting-errors.md](troubleshooting-errors.md#integration-connect-errors).

Connections are stored service-side. They take effect on the next deployment to the target environment.

Wire integrations using `aws amplifygen3 integration connect` / `disconnect`. Do not manually edit `amplify.jsonc` to add integrations.

## Deleting Integrations

```bash
# Delete the integration resource, after the user confirms (--yes skips the prompt; required in non-interactive shells)
aws amplifygen3 integration delete --name my_database --yes
```

This deletes the IntegrationConfiguration resource, not the underlying AWS resource (DSQL cluster, S3 bucket, etc.). It is refused while the integration is still connected to an environment: `aws amplifygen3 integration get --name <name>` shows where, and `integration disconnect` removes each connection. Deleting a name that doesn't exist does nothing and exits 0.

## Editing Integrations

Use `integration edit` to update an existing integration's configuration. Pass the change as a flag: with none, `edit` opens a picker at a terminal and fails in an agent or CI session.

```bash
# Rename the variables it passes to the app (PGHOST becomes PRIMARY_PGHOST)
aws amplifygen3 integration edit --name my_database --prefix PRIMARY

# Drop the prefix again (shorthand alias: integ)
aws amplifygen3 integ edit --name my_database --no-prefix
```

For `s3`, `dsql` and `bedrock` the prefix is the only change; a `custom` integration also edits its variables ([integration-custom.md](integration-custom.md) "Lifecycle"). The resource cannot be changed: delete the integration and connect a new one.

## Prefix for Multiple Integrations

When you have multiple integrations of the same type, use `--prefix` on the typed `connect <type>` form (or `integration edit`) to namespace env vars; the bare `connect` does not take `--prefix`:

```bash
aws amplifygen3 integration connect dsql --name primary_db --arn <primary-cluster-arn>
aws amplifygen3 integration connect dsql --name analytics_db --arn <analytics-cluster-arn> --prefix ANALYTICS
```

This produces `PGHOST` for `primary_db` and `ANALYTICS_PGHOST` for `analytics_db`.

Two integrations connected to one environment can't pass the same variable name. Connecting the second one without a prefix fails (exit 255): `✗ <env>: Integration '<name>' defines the environment variable key '<KEY>', which integration '<other>' already defines on this environment.` Give it a prefix with `aws amplifygen3 integration edit --name <name> --prefix <PREFIX>`, then connect it again with the bare form.

## Per-Environment Configuration

An integration binds one resource, so connecting it to both environments gives both the same one:

```bash
aws amplifygen3 integration connect dsql --name my_database --arn <your-cluster-arn> --env preview
aws amplifygen3 integration connect --name my_database --env production   # same cluster in production
```

For different resources per environment (a test database for preview, the real one for production), create one integration per resource and connect each only to its own environment. Leave out `--prefix` on both, so the code reads the same variables everywhere:

```bash
aws amplifygen3 integration connect dsql --name preview_db --arn <preview-cluster-arn> --env preview
aws amplifygen3 integration connect dsql --name production_db --arn <production-cluster-arn> --env production
```

Each deployment captures a snapshot of integration configuration, so rollbacks restore the exact resource bindings active at that point.

## Where Integration Variables Are Available

An integration's variables are merged into the single environment-variable set of every environment it is connected to, and that same set is supplied to **both the build and the runtime**. They are available in:

- The install and build commands — and so to anything the build itself reads
- API routes / Route handlers
- Server components
- Server actions (`"use server"`)
- Loaders and actions (frameworks with data loading)
- Server middleware

They are **not** visible to browser code. First-party integration variables (`s3`, `dsql`, `bedrock`) stay server-side: Amplify Gen 3 assigns their keys, none of which carry a framework public prefix, so they are not inlined into client code. Read one from a client component and you get `undefined`. A `--prefix` can add a public prefix (`--prefix NEXT_PUBLIC` deploys `NEXT_PUBLIC_BUCKET_NAME`), so never give an integration one.

A `custom` integration is the one to surface a client-visible value with, because you choose its keys. A framework inlines the variables carrying its public prefix (`NEXT_PUBLIC_` for Next.js, `VITE_` for Vite, `PUBLIC_` for Astro and SvelteKit), and a public-prefixed key **will** be inlined even when the value is stored as a secret — so never give a secret a public prefix.

## How It Works Under the Hood

Each environment has an IAM execution role; the role the CLI creates carries `PowerUserAccess`. A connected `s3`, `dsql` or `bedrock` integration attaches nothing to that role: it adds least-privilege statements for its resource to each deployment's session policy. In the default `scoped` role-permissions mode that session policy limits the role to those statements and the ones every deployment gets (logs, cache, and the backend's when the app has one); `full` mode exposes the whole role. A session policy can only limit, so a role of your own (`env edit --role-arn`) must itself allow each connected integration's actions on its resource. The session policy limits the app as it runs, not its build: `deploy.install` and `deploy.build` run as the same role with all of its permissions, in `scoped` mode too, so a build script, or an install script in one of the app's packages, can call AWS with them. For example, an S3 integration generates:

```json
{
  "Effect": "Allow",
  "Action": ["s3:DeleteObject", "s3:GetObject", "s3:ListBucket", "s3:PutObject"],
  "Resource": ["arn:aws:s3:::<your-bucket-name>", "arn:aws:s3:::<your-bucket-name>/*"]
}
```

Each integration type has its own set of actions, scoped to its resource: the bucket or the cluster; a Bedrock integration without `--arn` covers every foundation model and inference profile, in any Region. A `custom` integration grants no permissions, and connects only to an environment in `full` role-permissions mode (`aws amplifygen3 env edit --env <env> --role-permissions-mode full`, with the user's go-ahead: see [integration-custom.md](integration-custom.md)).

In `scoped` mode the session policy can be at most 2,048 characters, IAM's limit. A `connect` that would make it longer is refused (exit 255): `Adding this integration would produce a <n>-byte runtime session policy, exceeding the 2048-byte IAM limit.` Disconnect an integration, or switch the environment to `full` mode with the user's go-ahead.

To see the policy a deployment's runtime actually got, run `aws amplifygen3 deployment get --id <id> --output json` and read `SessionPolicy`. It holds the policy the runtime was scoped to (an allow-all document in `full` mode) and is absent when the deployment recorded none; the default view doesn't show it.
