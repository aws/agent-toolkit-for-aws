# Metrics

Amplify Gen 3 publishes an app's metrics to Amazon CloudWatch in your account, in the app's Region, under one namespace, `AWS/AmplifyGen3`: the site's requests (`Web*`), its server code (`Compute*`), the managed firewall (`Waf*`), the backend's requests and their credential checks (`Backend*`, `Auth*`) and its database (`Database*`). Metrics count every request, so they answer "how many" and "since when" where the sampled access log can't. Read them with the AWS CLI ([Read metrics](#read-metrics)). To find the cause behind a count, go to the log the same row names ([debugging.md](debugging.md)).

## Contents

- [Read metrics](#read-metrics)
- [Debug with metrics](#debug-with-metrics)
- [Site and server code](#site-and-server-code)
- [Firewall](#firewall)
- [Backend](#backend)
- [Timing and totals](#timing-and-totals)
- [Reading and alarming](#reading-and-alarming)

## Read metrics

`aws amplifygen3` has no metrics command: read them with the AWS CLI, using the same AWS credentials (`--profile` or `AWS_PROFILE`) and the same Region the app was created in (`--region <app region>`). Reading them is read-only.

**Step 1: find the app's series.** `list-metrics` returns each series with its full `Dimensions` array. List the app's series by matching a dimension *value* (the app's name), and use a `Dimensions` array exactly as returned:

```bash
app=<app> env=production branch=production region=<app region>
aws cloudwatch list-metrics --namespace AWS/AmplifyGen3 --metric-name BackendRequests --region "$region" --output json \
  | jq -c --arg app "$app" '.Metrics[].Dimensions | select(any(.[]; .Value == $app))'
```

Each printed line is one series' dimension set. Every series names the app as `AppName`, and all but the app-wide `Compute*` and `Waf*` series name the environment as `EnvironmentName`; the backend's and database's also have `Branch`. A `Backend*`, `Auth*` or `Database*` series named by `App` and `Environment` gets no new data: skip it. Several lines mean several splits (environments, backend branches, a compute type or rule): pick one by its values. The production environment's backend branch is named `production`; another branch has its own name, the one in the log lines' `branch` field. The metrics of one family (all `Backend*`, all `Web*`) share the same set, except that `WafBlockedRequests` adds the rule, and `WebCacheHitRate` has no rollout split: for those, and for another family, run step 1 with that metric's name.

**Step 2: read the values.** Put the dimension set into a `get-metric-data` query file, one query per metric, with `Period` 60 (300 for `Database*`) and the statistic that fits: `Sum` for counts and bytes, `Average` or `p99` for latency (`Web*` and `Backend*`), `Maximum` for memory, storage and connections, `Average` for `WebCacheHitRate`. This reads the backend's requests and 5xx per minute for the last 3 hours:

```bash
dims=$(aws cloudwatch list-metrics --namespace AWS/AmplifyGen3 --metric-name BackendRequests --region "$region" --output json \
  | jq -c --arg app "$app" --arg env "$env" --arg branch "$branch" \
      '[.Metrics[].Dimensions | select(any(.[]; .Name == "AppName" and .Value == $app) and any(.[]; .Name == "EnvironmentName" and .Value == $env)
                                    and any(.[]; .Name == "Branch" and .Value == $branch))]
       | if length == 1 then .[0] else error("\(length) series match: set app, env and branch to one series") end')
jq -n --argjson d "$dims" '[
  {Id: "requests", MetricStat: {Metric: {Namespace: "AWS/AmplifyGen3", MetricName: "BackendRequests",  Dimensions: $d}, Period: 60, Stat: "Sum"}},
  {Id: "errors5xx", MetricStat: {Metric: {Namespace: "AWS/AmplifyGen3", MetricName: "Backend5xxErrors", Dimensions: $d}, Period: 60, Stat: "Sum"}}
]' > queries.json
aws cloudwatch get-metric-data --region "$region" --metric-data-queries file://queries.json \
  --start-time "$(date -u -d '3 hours ago' +%Y-%m-%dT%H:%M:%SZ)" --end-time "$(date -u +%Y-%m-%dT%H:%M:%SZ)" \
  --scan-by TimestampAscending --output json \
  | jq -r '.MetricDataResults[] | .Id as $id | [.Timestamps, .Values] | transpose[] | "\(.[0]) \($id) \(.[1])"'
```

Each output line is `<minute, UTC> <query id> <value>`. A minute with no datapoint is absent, not zero. For an environment with several backend branches, each branch is its own series: read one query per branch and add them for the environment's total. On macOS, `date -u -v-3H +%Y-%m-%dT%H:%M:%SZ` gives the start time.

**Find when a spike started.**

- Read 1-minute values to find the minute it started, and 5-minute sums (`Period` 300) for totals.
- Read a minute only once it is final ([Timing and totals](#timing-and-totals)): about 70 seconds for `Web*`, `Backend*` and `Auth*`, 2 to 3 minutes for `Compute*`; `Waf*` runs a minute late.
- Line the start minute up with the times in `aws amplifygen3 deployment list -e <env>`, then read the logs for that minute and branch ([debugging.md](debugging.md#where-to-look)).
- Compare ratios, not only counts: errors over requests, and bytes over requests. More requests at the same error rate is load; a higher rate, or a change in bytes per request, right after a deployment is a regression.

**When nothing comes back.**

- An empty result is not an error. It means the dimension set is wrong or incomplete (copy it whole from `list-metrics`), the Region or account is not the app's, or the minute isn't final yet.
- `list-metrics` shows only series that had data in the last two weeks: an app with no recent traffic lists nothing.

## Debug with metrics

1. **Which part, since when.** Compare `Web5xxErrors` with `Backend5xxErrors` (and the `4xx` pair) per 5 minutes over the last hours: the first one to rise is where to look, and when it rose bounds the log window. The firewall series runs a minute behind the site's.
2. **Then the log for that part and window:** web lines and the runtime log for `Web*` and `Compute*`, backend lines and the database log for `Backend*`, `Auth*` and `Database*`, the firewall log for `Waf*` ([debugging.md](debugging.md#where-to-look)).
3. **A count with no kept line is sampling**, not a missing error: raise the access-log rate and reproduce ([debugging.md](debugging.md#sampling-and-delay)).

## Site and server code

One datum per minute, per app and environment. During a gradual rollout the `Web*` request metrics are also split by rollout target, the current or the new deployment.

| Metric | Unit | Statistic | What it counts |
|---|---|---|---|
| `WebRequests` | Count | Sum | Requests to the site: pages, assets, server routes, from the cache or the app, including the ones the firewall blocked |
| `Web4xxErrors`, `Web5xxErrors` | Count | Sum (Average is the error fraction: each request counts 0 or 1) | Requests answered 4xx or 5xx; a firewall block is a 4xx (`403`) |
| `WebLatency` | Milliseconds | p50, p99, Average | Time to first byte, for the requests that have one: most cache hits have none, so this is mostly the time of requests the app answered |
| `WebDataTransferOut` | Bytes | Sum | Response bytes sent |
| `WebCacheHitRate` | Percent | Average | Share of cache hits among requests that were a hit or a miss (not `POST` or `PUT`, not a firewall block or other edge error) |
| `ComputeInvocations` | Count | Sum | Requests the server code ran for, including pages it rendered as not found |
| `ComputeDuration` | Milliseconds | Sum | Time the server code's instances were up, summed: each instance that is up adds about 60,000 a minute, with or without traffic. It is not per request |
| `ComputeCpuTime` | Milliseconds (vCPU) | Sum | CPU time the server code used |
| `ComputeMaxMemoryUsed` | Megabytes | Maximum | Peak memory of one server-code instance |

The `Compute*` metrics exist per app across all environments, per app and environment, and per app, environment and compute type (server rendering or middleware). They have no percentiles: p50 and p99 return no datapoints.

## Firewall

The managed firewall's decisions, per app across environments and per app and environment. Each is also split by surface (the site or the backend), by country, or by the rule or rule group that decided.

| Metric | Unit | Statistic | What it counts |
|---|---|---|---|
| `WafTotalRequests` | Count | Sum | Requests the firewall inspected |
| `WafAllowedRequests` | Count | Sum | Requests it allowed |
| `WafBlockedRequests` | Count | Sum | Requests it blocked; also split by the rule inside the group that blocked them (such as `SizeRestrictions_QUERYSTRING`) |

They run one minute late (see [Timing and totals](#timing-and-totals)). To know which request was blocked, and when, read the firewall log ([debugging.md](debugging-firewall-log.md#firewall-waf-log)). An app on a custom Web ACL has no `Waf*` metrics: read AWS WAF's own `AWS/WAFV2` metrics for that Web ACL in `us-east-1` instead ([firewall.md](firewall.md)).

## Backend

Per app, environment and backend branch (the branch named in the log lines' `branch` field). One datum per minute, except the two `Database*` metrics.

| Metric | Unit | Statistic | What it counts |
|---|---|---|---|
| `BackendRequests` | Count | Sum | `/rest` and `/auth` calls, refused ones included |
| `Backend4xxErrors`, `Backend5xxErrors` | Count | Sum | Calls answered 4xx or 5xx; no datum in a minute with none |
| `BackendLatency` | Milliseconds | p50, p99, Average, Maximum | How long each call took |
| `BackendDataTransferOut` | Bytes | Sum | Response bytes sent |
| `BackendRowsReturned` | Count | Sum, Average, Maximum | Rows the Data API's answers returned (reads, and writes that return rows) |
| `BackendThrottledCount` | Count | Sum | Calls refused for a limit, with no split by cause: the branch's or account's request rate, or one address's failed credentials or unknown-branch calls (these answer `429`), or a backend that could not be started (`404`). Each such call's access line reads `error_reason` `throttled` |
| `AuthSuccessCount` | Count | Sum | Calls that passed authentication: every call answered with a status other than `401` or a 5xx, one with no credential included |
| `AuthFailureCount` | Count | Sum | Credentials it refused; the reason is on each call's access line (`error_reason`) |
| `DatabaseConnections` | Count | Maximum, Average | Open client sessions on the branch's database, the backend's own Data API and `/auth` pool included, one sample per 5-minute window |
| `DatabaseStorageBytes` | Bytes | Maximum | The branch's database storage, one sample per 5-minute window |

Read `DatabaseConnections` and `DatabaseStorageBytes` with a period of 300 seconds or more: each datum is stamped at the start of its 5-minute window.

No metric counts the database's compute. For how much a backend used this month, read `BCU-hours this month` under `Database usage` in `aws amplifygen3 app get --app <name>` (all its branches), and one branch's share, storage and connections now in `aws amplifygen3 branch get --name <branch> --env <env>` ([backend-environments.md](backend-environments.md)).

## Timing and totals

- **`Web*`: final about 60 to 70 seconds after the minute ends.**
  - Before that a minute shows only a few percent of its requests, so don't read it early.
  - Each request is counted in the minute Amplify processed it, a second or two after it arrived. A single minute can differ from that minute's access-log lines by about 2%, but sums over 5 minutes or more match exactly.
- **`Compute*`: final about 2 to 3 minutes after the minute ends.** Each request is counted in the minute it ran, and a minute does not change once it shows.
- **`Waf*`: one minute late.**
  - Each datapoint counts mostly the requests of the minute before its timestamp. A request shows 15 to 75 seconds after it was made.
  - Compare firewall counts with the site's metrics over 5 minutes or more, and use the firewall log for exact times.
- **`Backend*` and `Auth*`: final about 30 to 70 seconds after the minute ends**, counted in the minute the call finished (an `Auth*` count can land a minute later).
- **Totals match the logs.**
  - With the access-log rate at 100, `WebRequests`, `Web4xxErrors` and `WebDataTransferOut` over 5 minutes equal the access log's web lines, their status codes and their `response_bytes`.
  - With the firewall-log rate at 100, `WafAllowedRequests` and `WafBlockedRequests` over the same span equal the firewall log's `ALLOW` and `BLOCK` lines.
  - With the access-log rate at 100, a minute's `BackendRequests` equals that minute's `surface` `backend` lines.
  - At a lower log rate the metrics still count every request.

## Reading and alarming

- An error rate is errors over requests: metric math `100 * FILL(errors, 0) / requests` with both at Sum over the same period.
- Alarm on the error counts with missing data treated as not breaching: a minute with no errors has no `Backend4xxErrors` or `Backend5xxErrors` datum.
- Creating an alarm (`aws cloudwatch put-metric-alarm`) changes the user's account: say what it watches and get their yes first.
