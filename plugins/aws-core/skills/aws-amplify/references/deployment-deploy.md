# How Deployment Works

`deploy` (default `preview`; `-e production` after the user confirms) uploads the working tree minus `node_modules`, `.git` and ignored paths, builds on the build service and waits.

When you run `aws amplifygen3 deploy`:

1. The CLI reads `amplify.jsonc` for app configuration
2. Source code is packaged: `node_modules`, `.git` and the configured `deploy.output_directory` (unless it is named `public`) are always left out, and so is every path matched by a `.gitignore` or `.amplifyignore` file, at any directory level, except a backend app's `email-templates/` beside `amplify.jsonc`, which is always sent. A symbolic link to a file outside the upload directory is left out with a warning; `deploy --follow-symlinks` uploads that file under the link's name, which publishes it at the deployment URL, so use it only for links the user trusts. Links to missing or excluded files are always left out, also with a warning; links to directories are left out with no warning
3. Files are uploaded to Amplify Gen 3's build service
4. Amplify Gen 3 runs your `deploy.install` and `deploy.build` commands server-side
5. The built application is deployed to the target environment
6. The CLI prints the site URL (`Visit:`) and the console URL (`Monitor:`): give the user both, and keep `Monitor:` when you filter the output

```text
$ aws amplifygen3 deploy
→ Uploading files
✓ Files uploaded in 2.4s

DeploymentID lq30ykfxm1 created in Environment preview!
  Visit:    https://preview-<id>--<app-name>.amplify.app/
  Monitor:  <console URL>
  → Queued...
  → In progress...
  ✓ Built in 1m 04s
  ✓ Deployed in 12s
  ✓ Deployment succeeded! (1m 21s)
```

As each step the service reports finishes, `deploy` leaves a line with the step's own time (`Built`, `Migrations applied` with the count applied, or `No migrations to apply`, `Deployed`), and the last line gives the whole deployment's time. At a terminal, the `Queued...` and `In progress...` lines are a spinner naming the running step (`Building...`, `Applying migrations...`, `Deploying...`) with its clock; a pipe, CI or an agent shell gets the plain lines.

`deploy` waits for the deployment to finish (up to 30 minutes) and exits non-zero if it fails. Its own output is the check: run `deployment get` only after `deploy` stops waiting or fails. Pass `--no-wait` to exit as soon as the deployment is created (it prints the `deployment get --id <id> --watch` command that waits for the result), or `--logs` to stream the build output while it waits.

Once the deployment succeeds, an app with a backend gets a line saying whether the backend is `READY` and which migrations it applied; then `deploy` checks for up to a minute that the `Visit:` URL (and the backend's `/health`) answers (`<url> answers 200`, or `<url> did not answer within 60s (last: HTTP 404)` when it got only a status of 400 or more, or nothing within 5 s, at each try), where a 401 or 403 counts as an answer refused by access control or a firewall rule. The check only reports: the exit code is the deployment's. After `did not answer`, don't tell the user the site works: read the app's logs (the `logs get` command that line names) first. A failed `deploy` prints `Deployment ID: <id>` first. When a service call failed, it also prints `Request ID: <id>` last (`No deployment was created. Request ID: <id>` when none was created); a failed build has no request ID. Quote both in a support case, once the user says yes ([Reporting Issues](troubleshooting.md#reporting-issues)).

Deployments of one environment from one source run one at a time: all uploads from `deploy` count as one source, and each git branch as another. Different sources don't wait for each other: an upload and a push to a tracked branch can build at the same time, and with auto-promote on, the one that finishes last goes live. When several from one source are waiting, only the newest runs: the older ones end `CANCELLED` with reason `COLLAPSED` ("A newer commit was pushed to the same branch while this deployment was queued.", uploads included), and their `deploy` exits non-zero. Several agents or terminals deploying to one environment keep only the last upload; give each its own environment.

Two ends of `deploy`'s wait leave the deployment running: `Deployment timed out after 30 minutes.` and, after a throttled status check, `Failed to get deployment: Too Many Requests`. Neither is a failed deployment: read the outcome with `aws amplifygen3 deployment get --id <id> -e <env>` before deploying again: a new deploy from the same source only waits behind it (above).

`deploy` warns that a new URL can take up to a minute to reach every edge location, so its first visitors may see intermittent errors; an error in that first minute is not a failed deployment. For a few seconds after a deployment goes live, and after a promote, rollback or abort, requests to the environment URL can alternate between the old and the new deployment.

If an environment's URL drops out of the console or the `deploy` output during a deployment, that is display only: the environment keeps serving its active deployment at the same URL (`aws amplifygen3 env get --env <env>` shows it). `deploy`'s `Visit:` line reads `URL Pending` when the environment has no URL yet or the CLI could not look it up; the URL is printed once the deployment succeeds.

## Standard Deployment

```bash
aws amplifygen3 deploy                  # preview (default)
aws amplifygen3 deploy -e production    # after the user confirms
aws amplifygen3 deploy -e staging       # any other environment
aws amplifygen3 deploy --logs           # stream the build log while waiting
```

For an app with a backend, a CLI deploy outside `production` runs against the environment's `source-upload` branch; `--branch-arn` names another existing branch ([branches](backend-environments.md)).

### Pre-deploy checklist

Before deploying, verify:

1. **Local build passes** (recommended, not required) — Run `npm run build` to catch errors before uploading. The build service runs `deploy.install` and `deploy.build` (the adapter) itself, so neither has to run locally
2. **`amplify.jsonc` exists** — If not, run `aws amplifygen3 create` to generate it. Without it or `--app`, `deploy` takes the app name from `package.json` or the folder and asks to confirm it; an agent's session refuses with `APP_NAME_NOT_CONFIRMED` and deploys nothing, so pass `--app <name>`
3. **Nothing large or secret is uploaded by accident** — The deploy uploads the working tree as on disk, uncommitted edits and any `.env*` or key file included, minus `.gitignore` / `.amplifyignore` paths: before a deploy meant only to pick up a `var set`, check `git status` and tell the user what else would ship. The build service reinstalls dependencies from the lock file and builds the app itself
4. **Credentials are valid** — `aws amplifygen3 app list` should succeed

## Monitoring Deployments

After a deploy, `aws amplifygen3 logs get` reads `runtime` (default), `access`, `build`, `firewall` and `database` logs; a failed deploy shows only its `StatusReason` (capped at 1000 characters: a longer one keeps its first line and its end), and `logs get --log-type build -d <id>` returns the whole build log. See [logs.md](logs.md) for log types, scoping, time ranges, filters, follow mode and access-log sampling.

### Deployment status

```bash
# The active deployment of preview (or of -e <env>); before a first deployment succeeds, the newest one
# (stderr says "No deployment is routed in '<env>'; showing its newest, <id>.")
aws amplifygen3 deployment get

# Specific deployment
aws amplifygen3 deployment get --id lq30ykfxm1

# List all deployments for an environment
aws amplifygen3 deployment list --env production
```

A source deploy whose build fails ends its error output with the exact full-build-log command, scoped to the failed deployment ([logs.md](logs.md) "Read the full build log after a failed deploy").
