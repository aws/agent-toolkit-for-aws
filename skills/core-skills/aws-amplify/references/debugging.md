# Debug a Deployed App from Its Logs and Metrics

An Amplify Gen 3 app is one service. Its site, its server code, its backend (`/rest`, `/auth`) and its database each write to the environment's logs and to one Amazon CloudWatch metric namespace, `AWS/AmplifyGen3`. When a deployed build, page or call fails or is slow, read that evidence before the code: the logs show what actually happened, the source only what should happen. This file explains what each log contains, how sampling, delay and correlation work, and where to look for each kind of problem. Flags, time windows and sampling settings: [logs.md](logs.md). Metric names and dimensions: [metrics.md](metrics.md).

## Contents

- [The logs at a glance](#the-logs-at-a-glance)
- [Sampling and delay](#sampling-and-delay)
- [Correlate lines across logs](#correlate-lines-across-logs)
- [Debug from evidence](#debug-from-evidence)
- [Where to look](#where-to-look)
- [Deployments and cache](#deployments-and-cache)
- Each log, field by field: [build and runtime](debugging-build-runtime.md), [access: web and backend lines](debugging-access-log.md), [database](debugging-database-log.md), [firewall](debugging-firewall-log.md)

## The logs at a glance

`aws amplifygen3 logs get --log-type <type> -e <env>` reads every type over a time window (`--since 30m`; 1 hour by default, the whole log for `build`). Every command defaults to `preview`: pass `-e production` for production. `aws amplifygen3 logs-config get -e <env>` shows what is delivered and at what rate. You never pass a log group; it is named here for CloudWatch Logs Insights and alarms.

| Log | `--log-type` | Log group | Sampled | Readable after |
|---|---|---|---|---|
| Build and deployment: one deployment's sign-in configuration, migrations, install and build | `deployment` (alias `build`) | `/aws/amplifygen3/<app>/build` | No | Seconds; live during the build |
| Runtime: what the server code (server rendering, API routes, middleware) prints | `runtime` (default) | `/aws/amplifygen3/<app>/<env>/runtime-logs.local` | No | Seconds |
| Access: one line per request to the site (`surface` `web`) and to the backend's `/rest` and `/auth` (`surface` `backend`) | `access` | `/aws/amplifygen3/<app>/<env>/access-logs` | 5% on `production` by default; off on `preview` until a rate is set | About 10 seconds |
| Database: errors, slow statements and schema changes | `database` | `/aws/amplifygen3/<app>/<env>/database-logs` | Every line by default (rate 100) on every environment of an app with a backend | Usually about 15 seconds; sometimes over a minute |
| Firewall: the managed firewall's decision per request | `firewall` | `/aws/amplifygen3/<app>/<env>/waf` | Off until a rate is set | About a minute |

Filter on a field with `--filter '{ $.<field> = "<value>" }'`.

## Sampling and delay

- **Access lines are sampled per request**, at the environment's rate: 5% on `production` by default, and nothing on `preview` or a custom environment until a rate is set. A 5xx is sampled like a 200. At a rate `r`, `n` requests keep at least one line with probability `1 - (1 - r)^n`: at 5%, about 60 requests give 95%. While a rate below 100 applies, `logs get` prints `Note: Access logs are sampled at <rate>% — results may not reflect all traffic.` on stderr. So an error the user did not find in the access log was most likely not kept: raise the rate and read again before suspecting the firewall.
- **A rate change** (`aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 100 -e production`) applies within about a second of the command returning to the web lines of requests the app answered, and within about a minute to those the CDN answered from its cache; each request is judged by the rate in effect when it finishes. Backend lines can take up to about 3 minutes to follow it. Nothing is backfilled: only requests served after the change are captured. A higher rate adds log volume, so set it back afterwards.
- **Always kept:** the backend's rate-limited auth routes (sign-in, sign-up, password change or reset, verification email, magic link, email OTP, two-factor) at any rate above 0; every build and runtime line; every database line at the default rate 100.
- **Metrics are not sampled.** A `Web5xxErrors` or `Backend5xxErrors` count with no kept access line means sampling, not a missing error ([metrics.md](metrics.md)).
- **Delay.** An access line is readable about 10 seconds after its request, a database line usually about 15 seconds after its statement and sometimes over a minute, and a firewall line about a minute after its request. An empty read right after a failure is not "no error": read the same window again.

## Correlate lines across logs

- **`trace_id` on a backend line is the correlation id.** Every backend line carries it. By default it is the same value the caller got back in the `x-request-id` response header (the SDK's `error.requestId`). When the app's server code forwards its page's id ([logs.md](logs.md#find-every-backend-call-of-one-page)), every call of that page shares that page id as `trace_id`. The call's own `x-request-id` is always its `request_id`, so one call's line is `--filter '{ $.request_id = "<x-request-id>" }'` either way.
- **`branch` scopes backend and database lines.** It is the backend branch's name (`production`; in another environment `source-upload` for a CLI deploy, or the git branch's name, which a pull request's deployments use too), on both backend access lines and database lines: `--filter '{ $.surface = "backend" && $.branch = "<name>" }'`.
- **Backend line to database line: by `branch` and time.** Take the database lines of that `branch` in the same minute, and narrow them by `sql_state_code` (the backend line's `error_reason` for a Postgres error) and `user_name` (`api` for the app's Data API calls, `amplify_admin` for `db` commands, `migration` for a deployment's migrations).
- **A page and its backend calls: by time.** The calls a page's server code makes fall within about a second of the page's web line, with `user_agent` `node` and the page's `branch`. To link them for good, have the server code log the `x-request-id` of each backend response it gets.

## Debug from evidence

1. **Scope it:** which environment, since when, and which part of the app: the site, its server code, the backend or the database. The metrics answer "since when" and "how many" for every request ([metrics.md](metrics.md#debug-with-metrics); how to read them: [Read metrics](metrics.md#read-metrics)).
2. **Get one failing request and its id:** reproduce it: send the request the user sent (`curl -i` the page, not a call its server code makes) and note the status and the `x-amz-cf-id` (a page) or `x-request-id` (a backend call). A page that renders an error or a fallback with a 200 can hide a failed call its server code made, which the browser never sees. When you can't send the request yourself (a third party's call, one user's device), raise the access-log rate first (a line kept at the default 5% is luck) and wait for the next real one: give it a few minutes, and read every line, or `{ $.status_code >= 400 }`, not only your route's `path`, since the caller may still use an old or wrong URL.
   A request you send to that call's path yourself is another request, with your client's `user_agent`: it shows that the path fails, not that the page's call did. To see the page's own call, load the page, then read the access log with `--filter '{ $.path = "<call path>" && $.user_agent = "node" }'`. With the rate left as it is, load the page enough times for one kept line: at 5%, about 60 loads give a 95% chance.
3. **Read the log for that part** ([Where to look](#where-to-look)) over that window, and quote the line and field that show the cause, with tokens, query strings, client IPs and email addresses masked.
4. **Follow the request across logs** ([Correlate](#correlate-lines-across-logs)): the web line, the runtime `ERROR` lines that minute, the backend lines, then the database lines. To read the live schema or data, run `aws amplifygen3 db query --env <env> "<sql>"`: the SQL is positional, and there is no `--sql` flag ([Database log](debugging-database-log.md#database-log)). To call the backend yourself (`/rest`, `/auth`, `/health`), take its URL and publishable key from `aws amplifygen3 backend info -e <env>`; there is no `backend endpoint` command.
5. **Rule out sampling and delay** before you call a line missing ([Sampling and delay](#sampling-and-delay)).
6. **Fix and confirm:** change the code, or add a migration, deploy (production only after the user's yes), and send the same request again at the environment URL. Fix the cause inside the app as it is: keep its pages, API routes and sign-in flow answering as before, since users and other code still call them, rather than replacing them with a new design.
   After the user's yes, deploy production with `aws amplifygen3 deploy -e production`; a variable change, too, takes effect only on the next deployment. To read only lines from after the fix, pass `--start-time` the deployment's `EndedAt` (`aws amplifygen3 deployment get --id <id> -e production --output json`), so errors from before it don't read as new. That command is all a fix's deploy needs; [deployment-deploy.md](deployment-deploy.md) covers the other `deploy` options.
7. **Clean up:** delete each test user and test row you created for the check, and name them in your answer. A test user goes with `aws amplifygen3 backend user delete --env <env> --email <email> --yes`; the go-ahead to create it covers that delete ([backend-auth-users.md](backend-auth-users.md)). Delete a test row by its key, never with an unscoped `delete`.

## Where to look

| What you're debugging | Read first | Then |
|---|---|---|
| A deployment or build that failed | `deployment get --id <id>`, then the [build and deployment log](debugging-build-runtime.md#build-and-deployment-log) with `-d <id>` | The [database log](debugging-database-log.md#database-log) with `-d <id>` when a migration failed |
| Errors in the server code | The [runtime log](debugging-build-runtime.md#runtime-log) | The same requests' [web lines](debugging-access-log.md#access-log-web-lines) |
| Requests that fail or are slow | The access log: [web lines](debugging-access-log.md#access-log-web-lines) for the site, [backend lines](debugging-access-log.md#access-log-backend-lines) for `/rest` and `/auth` | The runtime log for the site's requests; the [database log](debugging-database-log.md#database-log) for the backend's |
| Requests that are blocked | The [firewall log](debugging-firewall-log.md#firewall-waf-log), off until a rate is set | The blocked requests' web lines |
| Data or query errors | The backend lines' `error_reason` | The [database log](debugging-database-log.md#database-log) for the SQL and its SQLSTATE |
| Something that changed since some time | The metrics, to find when and which part ([metrics.md](metrics.md)) | `deployment list` for what changed then, and that minute's logs |

Once the line shows the cause, the fix for a common one is in the file for its symptom:

- A failed build, or a deploy that succeeds and then serves a blank page, a file that 404s or a deep link that 404s: [troubleshooting-build.md](troubleshooting-build.md).
- Errors in the server code: [Runtime Errors](troubleshooting-runtime.md#runtime-errors). A request cut off at a time limit: [Timeout Issues](troubleshooting-runtime.md#timeout-issues).
- A blocked request: [Blocked Requests and 403 Pages](troubleshooting-runtime.md#blocked-requests-and-403-pages). The managed firewall answers a block with a 403, so only a 403 needs the firewall log.
- Data or query errors: [backend-troubleshooting-data.md](backend-troubleshooting-data.md). An `error_reason` that is a `PGRST` code or a refused credential (`invalid_token`) is the Data API's own answer, not a Postgres error, so the database log has no ERROR line for it.
- A deployment that is stuck, cancelled or never starts: [troubleshooting-deploy-state.md](troubleshooting-deploy-state.md). Another error message: [troubleshooting-errors.md](troubleshooting-errors.md).

## Deployments and cache

- **Which deployment is live.** `aws amplifygen3 deployment list -e production` marks the one the environment URL serves `(ACTIVE)`; with auto-promote off, a deployment that succeeded is not live until promoted ([deployment-rollback.md](deployment-rollback.md#deploy-without-promoting)). During a gradual rollout the new one takes only a slice of traffic ([gradual-deployment.md](gradual-deployment.md#monitoring-a-rollout)). To tell which deployment served a request, compare the environment URL's response with each deployment's `Deployment URL` from `deployment get --id <id> -e production`.
- **The CDN cache.** A deployment that goes live, a rollback, a promote and an abort purge the environment domain's CDN cache, best-effort ([deployment-rollback.md](deployment-rollback.md#rollbacks)); an ISR page keeps its cached copy until revalidated ([isr-cache.md](isr-cache.md)). `curl -sI` shows `age`, `x-cache` and `x-amplify-cache`. A 404 is not cached.
- **A page that changes only on a redeploy.** A Next.js page that reads no request data (`headers()`, `cookies()`, `searchParams`) and exports no `dynamic` or `revalidate` is prerendered at build: it shows the data the build read until the next deployment, its web lines are mostly `cache_status` `Hit`, and it has no runtime line. The build log's route table marks such a route `○`, and a route rendered on each request `ƒ`. Export `dynamic = "force-dynamic"` from the page to render it on each request, or `revalidate = <seconds>` to render it again at most that often.
- **Variables.** Browser code gets only build-inlined public variables (`NEXT_PUBLIC_*`, `VITE_*`, `PUBLIC_*`), fixed per deployment; everything else exists only in server code, and a variable change takes effect on the next deployment ([core-var.md](core-var.md)).
