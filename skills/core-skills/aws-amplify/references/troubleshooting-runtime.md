# Runtime Errors, Timeouts and Blocked Requests

A deployed app that answers 500s or shows its own error page, a request cut off at a time limit (a function at 60 seconds gets a `502`, Next.js middleware at about 10 seconds a `500` with an empty body), or a request the managed firewall blocked with a 403: which logs to read, the common causes and their fixes, and the platform's limits.

## Runtime Errors

### Symptoms

- Deployed app returns 500 errors
- Pages fail to load after deployment
- Database queries fail, S3 operations return access denied, or integration env vars are undefined

### Steps

1. **Read the logs**: the server code's own output, the page's web line, then the failed backend calls and the database ([debugging.md](debugging.md#where-to-look)). Runtime logs miss an error the code catches and renders as its own message:

   ```bash
   aws amplifygen3 logs get -e production --filter "ERROR"
   aws amplifygen3 logs get --log-type access -e production --filter '{ $.surface = "web" && $.status_code >= 500 }'
   aws amplifygen3 logs get --log-type access -e production --filter '{ $.surface = "backend" && $.status_code >= 400 }'
   aws amplifygen3 logs get --log-type database -e production --filter '{ $.error_severity = "ERROR" }'
   ```

2. **Check integrations and variables** — Integrations are per-environment. Confirm the integration is connected to this environment, the exact env var keys it injects, and that the underlying resource (DSQL cluster, S3 bucket, etc.) exists:

   ```bash
   aws amplifygen3 integration list
   aws amplifygen3 integration get --name <name>
   aws amplifygen3 var list --all --env <environment>   # --all adds the integrations' variables
   ```

3. **Verify server-side code** — Integration env vars are only available server-side. Client components cannot access them.
4. **Common causes:**
   - Integration not connected to this environment (run `aws amplifygen3 integration connect --name <name> -e <env>`, then redeploy: the environment gets its variables and access at its next deployment)
   - The resource behind the integration was deleted, or lives in a different account or region than the ARN implies
   - Accessing integration env vars or secrets in client components: they are `undefined` in the browser, and a public prefix (`NEXT_PUBLIC_*`) ships them to every visitor; fetch on the server instead
   - A browser global (`window`, `document`, `localStorage`) read during a server render: the page works after a client-side click and fails on a direct load or refresh (`ReferenceError: ... is not defined` in the runtime log)
   - A file the server code reads at runtime but never imports, missing from the deployment (`ENOENT` in the runtime log, a clean build log)
   - A write to the deployed code's directory (`ENOENT ... mkdir '/var/task/...'`): it is read-only; write to `os.tmpdir()`, which is per instance and temporary
   - A variable set only in a gitignored `.env.local`: it is not deployed, so production gets the code's fallback (a `connect ECONNREFUSED 127.0.0.1:<port>` for a `localhost` URL). Set it with `aws amplifygen3 var set <NAME> <value> -e production` and redeploy: a variable takes effect on the next deployment, not on the running one ([core-var.md](core-var.md))
   - A page shows a fallback or its own error message with a 200 and the runtime log is empty: a call its server code made failed and was caught; read the access log's lines with `user_agent` `node` for that call's `path` and `status_code` ([debugging.md](debugging-access-log.md#access-log-web-lines))
   - It fails for some users only: compare the `user_agent` of the access log's 5xx web lines with the 200 lines ([debugging.md](debugging-access-log.md#access-log-web-lines))
   - Unhandled promise rejections in server components

## Blocked Requests and 403 Pages

An Amazon CloudFront HTML 403 ("Request blocked"), the plain-text "Request blocked because it has no User-Agent header", or `REQUEST_BLOCKED` / `request_blocked` from the backend SDK is the managed firewall, not the app's code.

1. **Turn the firewall log on, reproduce, read it**: it is off until a rate is set and does not backfill ([debugging.md](debugging-firewall-log.md#firewall-waf-log)):

   ```bash
   aws amplifygen3 logs-config edit --firewall-log-cwl-sampling-rate 100 -e production
   aws amplifygen3 logs get --log-type firewall -e production --since 30m --filter '{ $.action = "BLOCK" }'
   ```

2. **Name the rule**: `terminatingRuleId` is the rule group, `ruleGroupList[].terminatingRule.ruleId` the rule (`SizeRestrictions_QUERYSTRING` for a query over 2,048 bytes). The managed rules can't be changed: change the request (a shorter query, a `POST`), or use a custom Web ACL on a paid plan ([firewall.md](firewall.md#core-rule-set-rules-that-block)).
3. **No `BLOCK` line** for a 403: another layer answered it ([firewall.md](firewall.md#a-403-in-the-access-logs-with-no-block-in-the-firewall-logs)); the access log's line for it has the status and, on a backend call, the `error_reason`.

## Timeout Issues

A request that runs past the function timeout (60 seconds) gets a `502` at about 60 seconds, although its HTML page is titled "504 Gateway Timeout"; the page shows a Request ID. The access log's web line shows `status_code` `502` and `time_taken_ms` about 60,000, and the runtime log gets no timeout line. The server code is not stopped at the cutoff: it keeps running and finishes after the client got the `502`, so its writes and other side effects still happen. Make work that can take that long asynchronous: start it, answer at once, and let the client check for the result. The page's Request ID is the runtime log's `requestId`, so `--filter '{ $.requestId = "<Request ID>" }'` finds that request's runtime lines. Next.js middleware is stopped at about 10 seconds instead: the request gets a `500` with an empty body, and the runtime log gets no line, so the evidence is the access log's web line (`status_code` `500`, `time_taken_ms` about 10,000). A middleware that awaits a slow outbound call hits that limit, so bound each such call with a timeout and a fallback, or make the call outside middleware. Separately, a request body over 6 MB gets an empty HTTP 400, while a response is streamed and has no 6 MB cap; the managed firewall does not block a request for its body size ([firewall.md](firewall.md#request-bodies)). See [Deployment Limits](#deployment-limits). The first request to a server-rendered route after a deploy or a quiet spell is slower while the function starts; no setting keeps one warm. Nothing invokes the app on a schedule: there is no cron or scheduled trigger, so a timer or background loop in server code runs only while an instance is up, and the instance stops after a quiet spell. Run scheduled work from outside the app, calling one of its routes.

A WebSocket handshake (`Upgrade: websocket`) gets `400` `WebSockets are not supported on Amplify Hosting.`: server code can't hold a connection open, so a WebSocket server (Socket.IO's too) can't run on Gen 3; poll for updates instead.

## Deployment Limits

| Limit | Value |
|-------|-------|
| Function timeout | 60 seconds (Next.js middleware: 10 seconds) |
| Request body size | 6 MB |
| Response body size | No 6 MB cap: the response is streamed |
| Build time | 60 minutes on most accounts; some accounts, new ones among them, get 15 or 30 minutes |
| Concurrent executions | Not your account's AWS Lambda quota: the server code runs in Amplify Gen 3's own accounts |
| Backend database connections | A per-database connection limit: 150 at the default maximum of 1 BCU, higher with a higher `env edit --max-backend-capacity-units`. Past it a new connection fails with `53300` `too many connections for database ...`, a `FATAL` line in the database log ([debugging.md](debugging-database-log.md#database-log)) |

These are fixed, except the build time: for a longer one, contact AWS Support.
