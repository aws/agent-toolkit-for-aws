# Firewall (WAF) Log

The managed firewall's log, field by field: which rule blocked a request and why. The debugging workflow, sampling and correlation are in [debugging.md](debugging.md).

## Firewall (WAF) log

**Holds** one line per request the managed firewall evaluated on the app's host: whether it allowed or blocked it, and which rule decided. Read it for an Amazon CloudFront "Request blocked" HTML 403, the plain-text "Request blocked because it has no User-Agent header", or `REQUEST_BLOCKED` / `request_blocked` from the backend SDK. Which rules block, and what to do about each: [firewall.md](firewall.md).

**Turn it on first, after the environment's first deployment.** Firewall logs are off on every environment until a rate is set (the CloudWatch and S3 rates: [logs-config.md](logs-config.md#firewall-log-delivery)); nothing is backfilled. Set it, send the request again, then read:

```bash
aws amplifygen3 logs-config edit --firewall-log-cwl-sampling-rate 100 -e production
aws amplifygen3 logs get --log-type firewall -e production --since 30m --filter '{ $.action = "BLOCK" }'
```

A request's line arrives about a minute after the request. A read that finds none prints no lines, exits 0 and says why on stderr in a `No firewall ...` message, with what to try next.

One line per request, readable:

```bash
aws amplifygen3 logs get --log-type firewall -e production --since 1h \
  | jq -c 'select(.action) | {time: (.eventTimestamp/1000|todate), action, surface, host, path, rule: .terminatingRuleId}'
```

| To see | `--filter` |
|---|---|
| The site only | `'{ $.surface = "web" }'` |
| The backend only | `'{ $.surface = "backend" }'` |
| Blocked backend requests | `'{ $.surface = "backend" && $.action = "BLOCK" }'` |
| One path | `'{ $.path = "/projects/42" }'` |

`--firewall-log-scope blocked-only` leaves out allowed requests. A custom Web ACL logs to its own `aws-waf-logs-<name>` group in `us-east-1`, which `logs get` does not read ([firewall.md](firewall.md#seeing-what-the-firewall-is-doing)). Those are AWS WAF's own log lines, written by AWS WAF to your log group. The [AWS WAF log fields](https://docs.aws.amazon.com/waf/latest/developerguide/logging-fields.html) list has no `surface` field, so the `--filter` examples above do not apply. To find backend requests there, match the backend's host, which ends in `.backend.amplify.app`:

```bash
aws logs filter-log-events --region us-east-1 --log-group-name aws-waf-logs-<name> \
  --filter-pattern '"backend.amplify.app"'
```

The lines use AWS WAF's log fields ([AWS WAF log fields](https://docs.aws.amazon.com/waf/latest/developerguide/logging-fields.html)).

| Field | Meaning |
|---|---|
| `action` | `ALLOW` or `BLOCK`, the action that ended the evaluation; a Count match never shows here |
| `surface` | Added by Amplify to the managed firewall's lines; not in the [AWS WAF log fields](https://docs.aws.amazon.com/waf/latest/developerguide/logging-fields.html) a custom Web ACL writes. `web` for the site, `backend` for the backend's host: `{ $.surface = "backend" }` |
| `terminatingRuleId` | The Web ACL rule that decided, named after its rule group (`AWSManagedRulesCommonRuleSet`), or `NoUserAgentBlock`; `Default_Action` on an allowed request |
| `terminatingRuleType` | `MANAGED_RULE_GROUP` for a rule group, `REGULAR` for `NoUserAgentBlock` and `Default_Action` |
| `ruleGroupList[].terminatingRule.ruleId` | The rule inside the group that matched (`SizeRestrictions_QUERYSTRING`, `SizeRestrictions_Cookie_HEADER`, `ExploitablePaths_URIPATH`) |
| `ruleGroupList[].nonTerminatingMatchingRules` | The group's rules that matched on Count (`NoUserAgent_HEADER`) |
| `host`, `path`, `method`, `country`, `userAgent`, `ip` | The request, flat |
| `httpRequest` | `uri`, `args`, `httpMethod`, `host`, `headers`, `clientIp`, `country`, `requestId` (the `x-amz-cf-id`: the web line's `request_id`) |
| `queryString`, `httpRequest.args` | `REDACTED`: the query is inspected but never stored |
| also | `eventTimestamp` (epoch ms), `rateBasedRuleList`, `terminatingRuleMatchDetails` |

`authorization`, `cookie`, `x-api-key`, `apikey` and `x-amplifygen3-session` header values are hashed, so a record names a size rule but not which value was too big. A blocked request never reaches the app, so it has no runtime line.

Rules the managed firewall blocks with most often ([firewall.md](firewall.md#core-rule-set-rules-that-block) has all of them):

| Rule | What it matched |
|---|---|
| `SizeRestrictions_QUERYSTRING` | A query string over 2,048 bytes as sent |
| `SizeRestrictions_Cookie_HEADER` | A `Cookie` header of 10,240 bytes or more. From about 8 KB up to that the CDN answers an empty `400` instead, and the firewall line reads `ALLOW` |
| `ExploitablePaths_URIPATH` | A path such as `/.env` |
| `CrossSiteScripting_BODY` | HTML in a request body |
| `NoUserAgentBlock` | A request with no `User-Agent` header |

An `ALLOW` line for a request that got a 403 means another layer refused it ([firewall.md](firewall.md#a-403-in-the-access-logs-with-no-block-in-the-firewall-logs)).

| You see | Why |
|---|---|
| `ALLOW`, but the browser got a `302` to sign-in | The firewall allowed it, then [access control](access-control.md) sent the visitor to sign in. Expected on a gated environment. |
| Fewer lines than requests | The sampling rate is under 100, or the scope is `blocked-only`: `aws amplifygen3 logs-config get -e <env>` |
