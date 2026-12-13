# Logs

`aws amplifygen3 logs` reads the CloudWatch logs Amplify Gen 3 writes for an app. Sampling is configured in a separate group, `logs-config`:

- **`logs get`** — retrieve and tail log events. Read-only. (`logs edit` is the same command as `logs-config edit`.)
- **`logs-config get`** — show an environment's access-log and firewall-log sampling rates, and its database-log delivery to CloudWatch and S3.
- **`logs-config edit`** — set access-log, firewall-log and database-log sampling rates on an environment (a rate of 0 turns that delivery off), and pick the S3 bucket each log type is delivered to.

`get` is the default subcommand, so `aws amplifygen3 logs --follow` is the same as `aws amplifygen3 logs get --follow`.

To debug a deployed app, start at [debugging.md](debugging.md): which log answers which symptom, every field, and how lines link up. This file is the commands and flags.

Retrieval reads **CloudWatch only**. Logs delivered to Amazon S3 go to a bucket in your account ([Delivering logs to S3](logs-config.md#delivering-logs-to-s3)): read those with `aws s3`, not `logs get`.

## Contents

- [CLI Commands](#cli-commands)
- [Log Types](#log-types)
- [Deployment Scope](#deployment-scope)
- [Time Range](#time-range)
- [Filtering](#filtering)
- [Follow Mode](#follow-mode)
- [Output](#output)
- [Reading Access and Database Lines](#reading-access-and-database-lines)
- [Sampling Notices](#sampling-notices)
- [Configuring Log Sampling (`logs-config`)](#configuring-log-sampling-logs-config)
- [Flag Reference: `logs get`](#flag-reference-logs-get)
- [App Resolution](#app-resolution)
- [Exit Codes](#exit-codes)
- [Common Scenarios](#common-scenarios)

## CLI Commands

```bash
# Runtime logs for preview (all defaults)
aws amplifygen3 logs get

# Filter server-side, tail live
aws amplifygen3 logs get --filter "ERROR" -f

# Widen the window
aws amplifygen3 logs get --since 24h -e production

# HTTP access logs
aws amplifygen3 logs get --log-type access -e production

# Full build output for a specific deployment
aws amplifygen3 logs get --log-type build -d lq30ykfxm1 -e production

# WAF (firewall) request logs
aws amplifygen3 logs get --log-type firewall -e production

# Build log of the deployment serving traffic now (not the newest build)
aws amplifygen3 logs get --log-type build --active -e production

# Target an app by name from outside its directory
aws amplifygen3 logs get -a my-app -e production

# Configure access-log sampling
aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 100 -e production
```

`logs get` accepts four short aliases, matching the rest of the Amplify Gen 3 command tree: `-e` for `--env`, `-a` for `--app`, `-d` for `--deployment-id`, and `-f` for `--follow`. Every other option is long form only.

## Log Types

`--log-type` selects the stream. Default is `runtime`.

| `--log-type` | What it shows | Scope | Sampled |
|---|---|---|---|
| `runtime` (default) | Application stdout/stderr from the environment's deployments | Environment | No — always 100% |
| `access` | HTTP request/response entries: the site's (`surface` `web`) and the backend's `/rest` and `/auth` calls (`surface` `backend`) ([fields](debugging-access-log.md#access-log-web-lines)) | Environment | Yes — 5% on `production`; **off on `preview` until you enable it** |
| `deployment` (alias `build`) | One deployment's whole log: its migration lines (prefixed `[migrate]`) for an app with a backend, then its build output. A `--prebuilt` deployment has none (`logs get` says it skipped the server-side build) | Deployment | No |
| `firewall` | WAF Secured-by-default request logs | Environment | Yes, when configured; may be blocked-requests-only |
| `database` | The app's backend database (Postgres) logs: errors, slow statements, DDL ([fields](debugging-database-log.md#database-log)) | Environment (one deployment with `-d`; one branch with `--branch-arn`) | Yes: 100% unless `--database-log-cwl-sampling-rate` sets less; on by default for every environment of an app with a backend |

You never pass a log group name: the CLI derives it from the app, environment and log type.

**Logs are read from the Region the command runs in: `--region`, else `AWS_REGION` or `AWS_DEFAULT_REGION`, else your profile's.** With none set, it exits **252** with `No AWS region is configured.` From a region other than the app's, `logs get` answers `App with name '<name>' not found`; in a Region where Amplify has no endpoint, `Amplify is not available in the <region> Region.` (exit 244). The one exception is `firewall` while its CloudWatch delivery is on: the CLI reads the log group, and its region, from the environment's firewall log settings. `logs get` also calls the service in that Region, so run it in the app's Region.

## Deployment Scope

Three mutually exclusive flags decide which deployment's logs you get:

| Flag | Behavior |
|---|---|
| `--latest` | The most recently **created** deployment for `--env`. This is the default when no scope flag is given. |
| `--active` | The deployment(s) serving traffic: the environment's leader, plus the canary during a gradual rollout. |
| `-d, --deployment-id <id>` | One specific deployment, verified to exist first. |

Passing more than one fails with exit code 252:

```text
--latest, --active, and --deployment-id are mutually exclusive. Provide at most one.
```

`--latest` and `--active` differ in a way that matters: a failed build never becomes active, and during a gradual rollout the newest deployment is only taking a slice of traffic. Use `--latest` (or `--deployment-id`) to investigate a build.

**The scope flags select a deployment for `build` logs**, which keep one stream per deployment, **and `-d` also for `database` logs**: with `-d <id>`, `database` reads only that deployment's migration lines (from its start to 2 minutes after it ends). Every other log type is read from the environment's log group by time window, whichever scope flag you pass; pick the environment with `-e`.

### Split traffic

When `--active` resolves to several deployments (during a gradual rollout), the runtime, access, firewall and database logs are still read once for the whole environment: each line shows once, with no deployment prefix, and nothing in it says which deployment served a request. `build` reads only the first of them; pick the other with `-d`.

### Environment mismatch

If the resolved deployment belongs to a different environment than `--env`, the command warns and keeps going using the deployment's real environment:

```text
Warning: Deployment lq30ykfxm1 belongs to environment production, not preview. Showing logs for production.
```

This is non-fatal by design — the deployment id you asked for wins over the environment you typed.

## Time Range

| Flag | Default | Accepts |
|---|---|---|
| `--start-time` | 1 hour ago | `now`, `yesterday`, `N <unit> ago` (`3 hours ago`, `30 minutes ago`), ISO-8601 (`2026-04-30T12:00:00Z`) |
| `--end-time` | `now` | Same formats as `--start-time` |
| `--since` | — | Compact duration matching `^\d+\s*[smhdw]$` — `45s`, `30m`, `3h`, `7d`, `1w` |

- `--since <dur>` is shorthand for a relative start: it sets `startTime = now - dur` and leaves `--end-time` alone.
- `--since` and `--start-time` are **mutually exclusive**; providing both fails with exit code 252 (`--since and --start-time are mutually exclusive. Provide at most one.`).
- `--start-time` must be strictly before `--end-time`, otherwise `--start-time must be before --end-time.` (exit code 252).
- The two parsers differ: `--start-time` spells units out (`3 hours ago`), `--since` uses single letters (`3h`). `--since 3 hours ago` is not valid.

**`--log-type build` ignores the 1-hour default.** With no `--since`/`--start-time`, the build window starts at the epoch so you get the complete build stream. Pass `--since`/`--start-time` only if you want to narrow it.

## Filtering

`--filter` is passed straight through to CloudWatch as `filterPattern`, so filtering happens server-side — it reduces what is transferred, not just what is displayed. It follows CloudWatch Logs filter-pattern syntax, not grep syntax, and terms are case-sensitive.

```bash
aws amplifygen3 logs get --filter "ERROR"
aws amplifygen3 logs get --filter "?ERROR ?WARN"        # matches either term
aws amplifygen3 logs get --log-type access --filter "500"
```

A runtime, access or firewall read that finds no lines says so on stderr and exits 0: with `--filter`, `No runtime lines for environment '<env>' matched the filter '<pattern>' from <start> to <end>. Try a broader filter, or widen the window with --since.`; without, `No runtime lines for environment '<env>' in this time window. Widen the window with --since.` (the log type's name in place of `runtime`). `--follow` prints no such note while it waits.

Put a term that contains `-` in double quotes inside the pattern: `--filter '"request-password-reset"'`. Unquoted, CloudWatch reads each `-` as "without", so `request-password-reset` matches lines with `request` and without `password` or `reset`. A JSON pattern on access and database lines (`--filter '{ $.path = "/auth/request-password-reset" }'`) avoids it.

### One backend branch

An environment can have several backend branches ([backend-environments.md](backend-environments.md)), and `-e <env>` reads the `database` lines of all of them. Every backend `access` line and every `database` line carries `branch`, the branch's name: `--filter '{ $.branch = "<name>" }'` keeps one branch's lines of either type. `--branch-arn <arn>` keeps the lines of the branch the ARN names (`arn:aws:amplifygen3:<region>:<account>:app/<app>/environment/<env>/branch/<name>`): `aws amplifygen3 branch get --name <branch> -e <env>` shows it on its `ARN:` line, and `branch list --output json` gives each branch's `BranchArn`. The ARN names the app and environment, so leave out `-a` and `-e`: `-e` is ignored without a warning, and a different `-a` gets a warning and the ARN's app is used. `-d`, `--active` and `--latest` select a deployment, never a branch. The flag combines with `--filter` and `--follow`, and with `-d <id>` it shows that deployment's migration lines on that branch. It needs `--log-type database`: another log type, or an ARN that is not a branch ARN, exits `252` ([Exit Codes](#exit-codes)); a branch the environment doesn't have, or one that reports no database (one being created or deleted, or paused for its own storage limit; a branch paused with its idle backend still reports it), exits `249`.

```bash
aws amplifygen3 logs get --log-type database --branch-arn <arn> --since 6h
```

## Follow Mode

`--follow` prints the normal fetch, then keeps printing new lines as they arrive. Each check re-reads from 15 seconds before the newest line it printed, so a line that reaches CloudWatch late is still printed unless its timestamp is more than 15 seconds older than that line. Before concluding that something was not logged, run a one-shot `aws amplifygen3 logs get --since <dur>` covering that time, at least 3 minutes after it.

- Ctrl+C stops the tail, prints `Cancelled.` to stderr, and exits **130**.
- **In CI or an agent session the tail stops after 60 seconds, 2 minutes for `database` logs** (exit 0), announced on stderr before it starts and again when it fires. Pass `--timeout <dur>` (`30s`, `5m`, `1h`) to set the limit yourself; an explicit `--timeout` applies at a terminal too.

### Following a build

`--log-type build --follow` exits on its own (exit 0) once the deployment reaches `SUCCEEDED`, `FAILED`, `CANCELLED` or `EXPIRED`, after printing its last lines. At a terminal it stops after 30 minutes; the 60-second CI and agent limit above applies too. Stopping early still exits 0 and says on stderr that the build is still running. Tailing a build that already finished prints the full log and exits.

`-d <id> --log-type database --follow` keeps reading that deployment's database lines until 2 minutes after it ends, then exits 0; at a terminal it stops after 30 minutes, and in CI or an agent session after 2 minutes.

## Output

Log messages are written to **stdout verbatim** — no timestamps prepended, no colorization, no JSON parsing, no reformatting. Each event is followed by a newline and flushed immediately so `--follow` output appears live. Piping to `grep`, `jq`, or a file needs no cleanup step.

Nothing is added to a line, with `--active` across several deployments too. `-d <id> --log-type build` ends with one line on stderr saying how the deployment ended (`Deployment <id> FAILED (<reason code>): <reason>`).

All warnings, sampling notices, and errors go to **stderr**, keeping stdout clean for piping; a command piped to `grep` still shows them. Check sampling notices first when output looks incomplete.

## Reading Access and Database Lines

`access`, `database` and `firewall` lines are JSON, and `logs get` prints each as stored: filter on a field with `--filter '{ $.<field> = "<value>" }'` ([Filtering](#filtering)). Every log type's fields, what each means, and how to follow one request from its web line to its backend and database lines: [debugging.md](debugging.md#correlate-lines-across-logs).

A schema change made outside migrations (`db query` or another `db` command) is a `LOG` line `statement: alter table ...` or `statement: create policy ...` with `user_name` `amplify_admin`. `--filter ERROR` hides it; to find what changed and when, filter on the user over a longer window:

```bash
aws amplifygen3 logs get --log-type database -e production --since 7d \
  --filter '{ $.user_name = "amplify_admin" }'
```

## Sampling Notices

`access`, `firewall` and `database` lines can be sampled, but `logs get` prints a sampling notice only for `access` and `firewall`: check a `database` rate below 100 with `logs-config get`. `runtime` and `build` are never sampled and never print a notice.

### Access logs

**`production` delivers access logs to CloudWatch at a 5% sampling rate by default. `preview` and a custom environment deliver nothing until you turn it on.** This catches people out: `aws amplifygen3 logs get --log-type access` against `preview` returns zero events on a perfectly healthy app, because there is no CloudWatch delivery to read from, not because the app served no traffic.

Enable it on `preview` before expecting any output:

```bash
# Turn on CloudWatch access-log delivery for preview
aws amplifygen3 env edit --access-log-cwl-sampling-rate 100 --env preview

# Then read the logs
aws amplifygen3 logs get --log-type access -e preview
```

Any non-zero rate enables delivery; `0` turns it off again. Only requests served *after* the change are captured — enabling delivery does not backfill traffic that was never logged. `aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate <rate> -e preview` does the same thing if you prefer the focused subcommand.

The backend's rate-limited auth routes (sign-in, sign-up, a password change or reset request, the verification email, magic link, email OTP, two-factor) are the exception to sampling: at any rate above 0, every one of their lines is kept.

A changed rate applies within about a second of the command returning to the web requests the app answered, and within about a minute to those the CDN answered from its cache; a request is sampled at the rate in effect when it finishes. On backend lines it takes up to about 3 minutes. Reproduce the call after that, and once more if its line is missing.

Once a rate is in play, the notices printed to stderr are:

| Configured delivery | Behavior |
|---|---|
| Delivery disabled | Warning: new logs are not being delivered; historical logs from before it was disabled may still appear. Command continues, exit 0. |
| `0` | Warning: new logs are not being delivered to CloudWatch; historical logs from before the change may still appear. Command continues, exit 0. |
| `1`–`99` | `Note: Access logs are sampled at {rate}% — results may not reflect all traffic.` Command continues. |
| `100`, or no rate configured | Silent. |

The 0% case still fetches. A 0% rate stops new delivery, it does not erase what was already written.

When no access or firewall logs exist because CloudWatch delivery is off (never configured, disabled or 0%), `logs get` says so: `No access logs exist for environment '<env>'. Their delivery to CloudWatch is off (...)`, with the `logs-config edit` command that turns it on; only requests served after that are logged. Otherwise an empty result (`No access lines for environment '<env>' in this time window.`) is not proof that delivery is on: treat an empty `preview` result as "not enabled yet" and check the configured rates with `aws amplifygen3 logs-config get -e preview`. If a rate is already set there and traffic served since still logs nothing, don't enable it again: report it ([troubleshooting.md](troubleshooting.md#reporting-issues)).

### Firewall logs

Firewall sampling follows the same rules — disabled/0% warning, 1–99% partial notice, silence when no rate is configured. Separately, when the WAF config delivers blocked requests only, a note says so, because allowed requests will be missing from the output entirely. Setting the firewall rates, for CloudWatch and for S3, and the scope: [logs-config.md](logs-config.md#firewall-log-delivery).

If access-log output looks thinner than the traffic you expect, check the environment's configured rate before assuming logs are broken.

## Configuring Log Sampling (`logs-config`)

Every `logs-config get` and `logs-config edit` flag (the access, firewall and database rates for CloudWatch and S3, `--firewall-log-scope`), when the CloudWatch access-log rate is defaulted to 5, and delivering logs to S3: [logs-config.md](logs-config.md). To read more lines while you debug, raise a rate with `logs-config edit` and set it back afterwards: a higher rate adds log volume.

## Flag Reference: `logs get`

| Option | Default | Description |
|---|---|---|
| `-e, --env <name>` | `preview` | Environment to read logs from. |
| `--log-type <type>` | `runtime` | One of `runtime`, `access`, `deployment` (alias `build`), `firewall`, `database`. |
| `--start-time <expr>` | 1 hour ago | Start of the window. Natural language or ISO-8601. |
| `--since <dur>` | — | Relative start shorthand (`30m`, `3h`, `7d`). Excludes `--start-time`. |
| `--end-time <expr>` | `now` | End of the window. |
| `--filter <pattern>` | — | CloudWatch filter pattern, applied server-side. |
| `-f, --follow` | off | Tail after the initial fetch. |
| `--timeout <dur>` | none at a terminal (30m for `deployment`, and for `database` with `-d`); 60s in CI or an agent session (2m for `database`) | Stop following after this long (`30s`, `5m`, `1h`). `--follow` only. |
| `--latest` | on | Most recently created deployment. |
| `--active` | off | Deployment(s) currently serving traffic. |
| `-d, --deployment-id <id>` | — | A specific deployment. |
| `--branch-arn <arn>` | — | Only this branch's lines. Requires `--log-type database`. The app and environment come from the ARN, and `--env` is ignored. |
| `-a, --app <name>` | resolved | App name override. |

`logs get` has **no `--config` flag** — it always reads `amplify.jsonc` from the current directory. `logs-config get` and `logs-config edit` do accept `-c/--config` to point at a different path.

## App Resolution

`logs get` and `logs-config` resolve the app name the same way, first match wins:

1. `-a/--app` if supplied.
2. The `name` field in `amplify.jsonc`. `logs get` always looks in the current directory; `logs-config` honors `-c/--config`.
3. The `name` field in `package.json` in the current directory. An `@scope/` prefix is stripped, so `@org/my-app` resolves to `my-app`.
4. The current directory's basename.

Step 4 always produces something, so resolution never fails with a "could not resolve app" error — it silently guesses the directory name. From the wrong directory that surfaces later as a confusing `App with name '<dirname>' not found` (exit 249) rather than as a resolution error. `No deployments found for app '<app>' in environment '<env>'.` means the app and environment exist but have no deployment. **Pass `-a` whenever you are not in the app directory**, including from CI:

```bash
aws amplifygen3 logs get -a my-app -e production --filter "ERROR"
```

Because `--app` is checked first, `-a` also skips reading `amplify.jsonc` altogether. That is the workaround when the config file is malformed — otherwise step 2 raises and the command exits 253:

```text
amplify.jsonc contains invalid JSON: <parser detail>
```

## Exit Codes

| Code | Meaning |
|---|---|
| `0` | Success |
| `10` | Still in progress: a state, not a failure |
| `11` | Being deleted: a state, not a failure |
| `130` | Interrupted (Ctrl+C) |
| `243` | No response received: the outcome is unknown, and the request may already have taken effect |
| `244` | The service could not be reached: the request was not delivered, so a retry is safe |
| `245` | The service failed internally |
| `246` | Throttled: a retry after a delay may succeed |
| `247` | A quota is reached: a retry does not help |
| `248` | Conflict: the resource exists, or its state refuses the request |
| `249` | Not found |
| `250` | Not authorized: authenticated, but denied |
| `251` | The service rejected the request (validation) |
| `252` | Bad command line or parameter value: the CLI never called the service. Also a missing `--yes` where the command can't ask (under `CI=true`, which the CLI sets in an agent session it recognizes unless `CI` is set; for a `local` command, also when stdout is not a terminal): nothing was changed |
| `253` | Configuration or credentials (a malformed `amplify.jsonc` too), or a `local` command's environment, such as no project, Docker or Finch not running, or no local stack (`not_running`) |
| `254` | Another service error |
| `255` | Anything else |

A `local` command's error also names its `kind`. `local run` exits with its dev server's own non-zero code, and `db connect` and `local db connect` with psql's: [backend-local-commands.md](backend-local-commands.md#scripting-json-output-and-exit-codes).

For `logs`: a missing deployment, an environment with no deployments, or `--active` before the first deploy exits `249`; an unparseable `--since`, `--start-time`, `--end-time` or `--timeout` exits `252`, and so does `--branch-arn` with a `--log-type` other than `database` (`--branch-arn requires --log-type database.`) or with a value that is not a branch ARN (`--branch-arn "<arn>" is not a branch ARN. ...`); CloudWatch throttling gets 5 attempts (1, 2, 4 and 8 s waits between them), then exits `244` (the CLI reports it as a network error, not as `246`); wait before retrying.

## Common Scenarios

### Debug a runtime error users are hitting right now

```bash
# Runtime logs cover the whole environment, whichever deployment served the request: pick it with -e
aws amplifygen3 logs get --filter "ERROR" -e production
aws amplifygen3 logs get --follow -e production
```

Runtime lines are what the app's server code prints. For an app with a backend, a page that shows only a generic error can have failed on a backend call the code did not log, and then the runtime log has nothing: read the failed backend calls next, whose `error_reason` says why ([Read the failed backend calls](#read-the-failed-backend-calls)).

### Read the full build log after a failed deploy

A failed `aws amplifygen3 deploy` prints the deployment's `StatusReason`, capped at 1000 characters (a longer one keeps its first line and its end, with `…` between them), and then tells you the exact command for the full log:

```bash
aws amplifygen3 logs get --log-type deployment --deployment-id <id> --app <app> --env production
```

A failed deployment's `deployment get` (text output, not `--output json`) shows its `Reason code` and `Reason` and ends with the same command. Run it as printed: it stays correct after later deploys move the "latest" pointer. For an app with a backend it also shows a `Migrations` block (the migration step's status and the applied and skipped migration names); the migration lines themselves (`[migrate]`) are in the log the command prints. The long forms are equivalent to `-d <id> -a <app> -e production`. Do not use `--active` here: a failed build never becomes active, so it shows the previous working deployment. See [Deployment Scope](#deployment-scope).

### Watch a build finish without re-running the deploy

```bash
aws amplifygen3 logs get --log-type build -d <id> --follow -e production
```

Exits on its own once the deployment reaches a terminal state.

### Investigate a bad canary during a gradual rollout

See [gradual-deployment.md](gradual-deployment.md) "Investigating a Bad Canary".

### Find one backend request

Every backend response carries an `x-request-id` header (the SDK puts it on a failed call's `error.requestId`), and the call's `access` line always has it as `request_id`. Its `trace_id`, the correlation id, holds the same value unless the app's server code forwarded a page id ([below](#find-every-backend-call-of-one-page)). Filter on `request_id`, with a time window that covers the call:

```bash
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.request_id = "<x-request-id>" }'
```

Backend lines are sampled like the app's own ([Access logs](#access-logs)), so no line means the call was outside the window (widen `--since`, or give `--start-time`/`--end-time` around it) or was not kept: raise the CloudWatch access-log rate, allow a few minutes, and reproduce the call. For the database side of the same call, read `--log-type database` for the same `branch` over the same minute and match by `sql_state_code` ([debugging.md](debugging.md#correlate-lines-across-logs)).

### Find every backend call of one page

A server-rendered page's backend calls share one `trace_id` when its server code sends the page request's `x-amz-cf-id` header (the page's CloudFront id, also the page response's `x-amz-cf-id`) as `x-amplify-trace-id` on its backend client:

```ts
const pageId = (await headers()).get('x-amz-cf-id')   // next/headers
const backend = createClient(url, key, { global: { headers: pageId ? { 'x-amplify-trace-id': pageId } : {} } })
```

```bash
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.trace_id = "<page cf id>" }'
```

The lines are that render's backend calls, and the page's own `web` line has the id as its `request_id`. Without the header, match a page's web line to its backend lines by time and `user_agent` `node`. No lines means the server code did not send the header, the window missed the render, or the page was not kept: a page's calls are kept or dropped together, so check the header, then raise the rate, allow a few minutes, and load the page again. A call sent without the header, or with only `x-amz-trace-id`, has `trace_id` equal to its own `request_id`.

### Read the failed backend calls

```bash
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.surface = "backend" && $.status_code >= 400 }'
```

Each line's `error_reason` says why it failed ([Reading Access and Database Lines](#reading-access-and-database-lines)). No lines can mean sampling ([Sampling Notices](#sampling-notices)).

### A user says sign-in or sign-up fails

Read the failing call's `access` line before the auth settings `env get` shows: the line says why this call failed, the settings only what is configured. Sign-in and sign-up lines are kept at any rate above 0 ([Access logs](#access-logs)), so sampling does not hide them.

```bash
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.path = "/auth/sign-in/email" && $.auth_event = "sign_in" && $.auth_result = "failure" }'
```

`error_reason` names the cause (`EMAIL_NOT_VERIFIED` on a 403 for an unverified address). For a sign-up, filter `auth_event = "sign_up"` on `/auth/sign-up/email`.

### A signed-in user's page gets the anonymous answer

When the `/rest` lines behind a signed-in user's page read `auth_method` `apikey` and `auth_role` `anon`, the code that makes those calls, usually server code, sends the publishable key alone and does not forward the user's session, so the backend answers as `anon`. Trust the line: fix that code to send the user's session ([backend-sdk-auth.md](backend-sdk-auth.md#server-side-session-createserverauth)) rather than reproducing it locally first.

### Every backend call is refused with the publishable key

When the app's `access` lines read `auth_method` `apikey` and `auth_result` `failure` on every call, the backend refuses the key the app sends: a local key (`hpk_v1.local`), another environment's or branch's key, a revoked one, or none (a missing or empty key). A revoked key's line names it by id in `auth_api_key_id`, the id `backend publishable-key list` shows; for the others no field says which key, so compare the key the app sends (`aws amplifygen3 var list --all -e production`, the app's env files) with the environment's: `aws amplifygen3 backend publishable-key list -e production` marks the live deployment's key `[deployed]` and shows whether it is `ACTIVE` ([backend-auth-keys.md](backend-auth-keys.md#keys-for-a-deployed-backend)). Send `AMPLIFY_BACKEND_PUBLISHABLE_KEY`, which every deployment injects; the next deployment replaces a revoked deployed key.

### Signed-in users are signed out, or suddenly see no data

A `401` on `/rest` with `auth_method` `bearer` and `error_reason` `invalid_token` means the user's JWT expired (it lasts 15 minutes) or is invalid; the two read the same. After one, the SDK re-reads the session, and if it is gone, later calls go out as `anon` (`auth_role` `anon`) and get what `anon` may read: often `200` with `rows_returned` `0`, or `401` `42501` where `anon` has no grant. So a kept `invalid_token` 401, or `anon` lines where `bearer` was expected, points at the session's lifetime or how the app keeps it: server code that holds the JWT itself gets a new one from `GET /auth/token` with the session cookie ([backend-auth-signin.md](backend-auth-signin.md)). `/rest` lines are sampled: raise the access-log rate, allow a few minutes, and reproduce.

```bash
aws amplifygen3 logs get --log-type access -e production --since 1h \
  --filter '{ $.status_code = 401 && $.auth_method = "bearer" }'
```

### Correlate a traffic spike or a wave of 500s

```bash
aws amplifygen3 logs get --log-type access --since 6h -e production
aws amplifygen3 logs get --log-type access --filter "500" --since 6h -e production
```

Production samples at 5% by default. For volume, read the request and error counts in [metrics.md](metrics.md), which count every request; to read more lines, raise the rate, then re-run once new traffic has been served:

```bash
aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 100 -e production
```

### Investigate blocked traffic

```bash
aws amplifygen3 logs get --log-type firewall --since 24h -e production
```

If nothing comes back, or the CLI says `No firewall logs exist for environment '<env>' yet`, check whether WAF CloudWatch delivery is enabled at all (when it is off, the CLI says `Their delivery to CloudWatch is off` instead): with no firewall rate set there are no firewall logs to read, however much the firewall blocked:

```bash
aws amplifygen3 logs-config get -e production
aws amplifygen3 logs-config edit --firewall-log-cwl-sampling-rate 100 -e production
```

A 403 in the access logs is not always a firewall block. The CloudFront edge (before the firewall, for example a `GET` with a body), the compute front end, the backend and the app's own code also answer 403. To find which one, see [firewall.md](firewall.md#a-403-in-the-access-logs-with-no-block-in-the-firewall-logs).

### Find why a deploy's migration failed

A SQL error in `StatusReason` (`deploy`, or the `Reason` line of `aws amplifygen3 deployment get --id <deployment-id>`) ends with `filter on deployment_id "<id>"`. That deployment's database lines hold the full error. The `STATEMENT` line after it quotes the whole migration file (it runs as one query), so the failing line is the one `StatusReason` names:

```bash
aws amplifygen3 logs get --log-type database -d <id> -e production
```

A `migration stack validation failed` reason means no SQL ran, so there are no database lines for it. If `logs get` says the database logs' delivery to CloudWatch is off, run the `aws amplifygen3 logs-config edit -e production --database-log-cwl-sampling-rate <rate>` command it prints, with a rate from 1 to 100 (only lines written after that arrive); when delivery is on, `... yet.` means the lines have not arrived: they usually take about 15 seconds, sometimes over a minute, so read again within 2 minutes. `StatusReason` still names the failure: the file, the error and its SQLSTATE, and the line when Postgres reports one (an internal `XX` error names only the file).

### Stream build logs during a deploy instead of after

```bash
aws amplifygen3 deploy --logs
```

Same stream `--log-type build` reads, shown live. See [deployment-deploy.md](deployment-deploy.md).
