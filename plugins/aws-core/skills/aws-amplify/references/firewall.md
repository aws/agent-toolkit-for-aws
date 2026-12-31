# Firewall (AWS WAF)

How an Amplify Gen 3 app is protected by AWS WAF, how to put your own Web ACL in front of it, and how to see what the firewall is doing.

## Contents

- [What you get by default](#what-you-get-by-default)
- [Bring your own Web ACL (custom firewall)](#bring-your-own-web-acl-custom-firewall)
- [Seeing what the firewall is doing](#seeing-what-the-firewall-is-doing)
- [Recommending rules for an app](#recommending-rules-for-an-app)
- [Configuring the rules (AWS WAF references)](#configuring-the-rules-aws-waf-references)

## What you get by default

Every Amplify Gen 3 app is protected by a managed **Secured by default** firewall from the moment it is served, on every plan including the free one, at no additional cost — the user sets nothing up. It filters attacks, not who can open the app: without [access control](access-control.md) every URL is public. `aws amplifygen3 app get` shows `Firewall: Secured by default` under `Security` until a custom Web ACL is associated; then `Firewall ARN` and `Firewall status` (`ASSOCIATED` once it is live; `ASSOCIATING`, `ASSOCIATION_FAILED`, `DISASSOCIATING` or `DISASSOCIATION_FAILED` otherwise, with a `Status reason`).

### What is included

| Protection | Included |
|---|---|
| Layer 3 and Layer 4 (network and transport layer) DDoS protection | Always on, built into the CDN |
| AWS WAF Web ACL with three AWS managed rule groups | `AWSManagedRulesKnownBadInputsRuleSet`, `AWSManagedRulesAmazonIpReputationList`, `AWSManagedRulesCommonRuleSet` (the core rule set) |
| Credential hashing | `authorization`, `cookie`, `x-api-key`, `apikey` and `x-amplifygen3-session` headers are one-way hashed in firewall logs, sampled requests and rule match details |
| Query string redaction | The query string is replaced with `REDACTED` in firewall logs, sampled requests and rule match details, so reset tokens, OAuth codes and presigned URL signatures are not stored. The firewall still inspects the real query string, and the app still gets it. To follow one request across logs, use its CloudFront request ID. |
| Firewall logs | Per-request decisions through `logs get --log-type firewall`, once a sampling rate is set (see [Seeing what the firewall is doing](#seeing-what-the-firewall-is-doing)) |

Not included in the managed firewall: Bot Control, Fraud Control (account takeover and account creation), the SQL database rule group (`AWSManagedRulesSQLiRuleSet`), other managed rule groups, CAPTCHA or challenge, geographic or IP rules, and custom responses. These come only with a custom Web ACL on a paid plan ([Plan requirements](#plan-requirements)). The managed rule set cannot be edited, tuned or turned off.

### Where it applies

The managed firewall is a Web ACL on the app's CloudFront distribution, so it sees every request that reaches the app through the CDN:

| Request path | Behind the firewall? |
|---|---|
| The app's own host and its attached custom domains (pages, assets, API and server routes) | Yes |
| The backend on its branch's own host (the Data API and `/auth` at `AMPLIFY_BACKEND_URL`, a host that ends in `.backend.amplify.app`) | Yes, labeled `amplify:backend` |
| An S3 presigned URL upload or download, or any AWS service the app calls directly | No |

A custom Web ACL, once associated, replaces the managed one on exactly the same paths. Whatever the firewall does, grants and row level security are what keep backend data private.

### The rules, in order

The managed firewall's default action is Allow, with these rules applied in order:

| Rule | What it does |
|---|---|
| `AWSManagedRulesKnownBadInputsRuleSet` | Blocks request patterns known to be invalid and tied to exploiting or finding vulnerabilities (its rules are listed below). HTTP 403. |
| `AWSManagedRulesAmazonIpReputationList` | Blocks source IPs on the Amazon threat-intelligence reputation list (its rules are listed below). HTTP 403. |
| `AWSManagedRulesCommonRuleSet` | Blocks OWASP-style common threats with HTTP 403 (its rules are listed below). Its `NoUserAgent_HEADER` rule is set to Count too; the missing-User-Agent rule below does the blocking. |
| Backend label | Labels backend requests as `amplify:backend` for metrics and logs: a request to a backend host (`Host` ends in `.backend.amplify.app`). Count only — it does not block. |
| Missing User-Agent (`NoUserAgentBlock`) | Blocks with HTTP 403 a request that has no `User-Agent` header, and answers with the plain-text body "Request blocked because it has no User-Agent header. Add a User-Agent header and try again." Browsers and Node `fetch` always send one. A script, webhook sender or load-test tool has to set one, for example `curl -A 'my-load-test'` or `autocannon -H 'User-Agent: my-load-test'`. |

### Known bad inputs rules that block

AWS maintains these managed rule groups and can change their rules. `aws wafv2 describe-managed-rule-group --vendor-name AWS --name <group> --scope CLOUDFRONT --region us-east-1` lists a group's current rules; the tables below are for reading a 403 or a firewall log line.

The `AWSManagedRulesKnownBadInputsRuleSet` rules below block with HTTP 403; rules AWS adds for new CVEs can start on Count, label only (`ApacheMod_HTTP2`, `Java4Shell_*`, `Ruby2Shell_*`). The descriptions and examples are the public ones from [AWS WAF: Baseline rule groups](https://docs.aws.amazon.com/waf/latest/developerguide/aws-managed-rule-groups-baseline.html#aws-managed-rule-groups-baseline-known-bad-inputs); AWS does not publish the full patterns, and the rule groups change over time:

| Rule | Blocks a request when |
|---|---|
| `ExploitablePaths_URIPATH` | Its URI path tries to reach an exploitable web application path, for example `web-inf`. |
| `Host_localhost_HEADER` | Its `Host` header indicates localhost, for example `localhost`. |
| `PROPFIND_METHOD` | It uses the `PROPFIND` method. |
| `JavaDeserializationRCE_BODY`, `_URIPATH`, `_QUERYSTRING`, `_HEADER` | It carries a Java deserialization remote-code-execution attempt, for example `(java.lang.Runtime).getRuntime().exec("whoami")`. |
| `Log4JRCE_QUERYSTRING`, `_BODY`, `_URIPATH`, `_HEADER` | It carries a Log4j (Log4Shell) exploit attempt, for example `${jndi:ldap://example.com/}`. |
| `ReactJSRCE_BODY` | Its body shows signs of CVE-2025-55182 (React Server Components). |

**Requests for secret or config files are blocked by `ExploitablePaths_URIPATH`, a rule in `AWSManagedRulesKnownBadInputsRuleSet`.** When a user asks why such a path answers 403, name this rule and rule group. On a deployed app, `/.env`, `/.env.production` and `/.aws/credentials` have been seen to answer 403 "Request blocked" even when no such file exists, while `/.env.example` got the app's normal 404. This is a firewall block, not a separate path-blocking setting; the firewall logs name the rule that matched. It does not make it safe to ship secrets in the build output: keep `.env` files out of the app's public assets and use environment variables.

### Amazon IP reputation list rules

`AWSManagedRulesAmazonIpReputationList` acts on the request's source IP address, built from Amazon threat intelligence ([AWS WAF: IP reputation rule groups](https://docs.aws.amazon.com/waf/latest/developerguide/aws-managed-rule-groups-ip-rep.html)):

| Rule | Action | Matches a source IP that is |
|---|---|---|
| `AWSManagedIPReputationList` | Block (HTTP 403) | Actively engaging in malicious activity, from sources including Amazon's MadPot threat intelligence |
| `AWSManagedReconnaissanceList` | Block (HTTP 403) | Performing reconnaissance against AWS resources |
| `AWSManagedIPDDoSList` | Count (label only) | Actively engaging in DDoS activity |

AWS updates these IP lists itself; the rule group has no versions. A legitimate user behind a listed IP (a shared office or mobile network, a VPN exit) can get a 403 with the firewall log naming one of these rules. The managed firewall's rules cannot be changed, so such a user needs a different network, or the app needs a custom Web ACL on a paid plan. The managed firewall does not include `AWSManagedRulesAnonymousIpList`, so VPN, Tor, proxy and hosting-provider IPs are not blocked for that alone.

### Core rule set rules that block

The descriptions and examples below are the public ones from [AWS WAF: Baseline rule groups](https://docs.aws.amazon.com/waf/latest/developerguide/aws-managed-rule-groups-baseline.html#aws-managed-rule-groups-baseline-crs); AWS does not publish the full patterns. Every rule listed below blocks except `NoUserAgent_HEADER`, which is set to Count. Its rules:

| Rule | Blocks a request when |
|---|---|
| `NoUserAgent_HEADER` | Set to Count: it only labels a request with no `User-Agent` header. The missing-User-Agent rule above blocks it with a 403 that says why. |
| `UserAgent_BadBots_HEADER` | Its `User-Agent` looks like a bad bot, for example `nessus` or `nmap`. |
| `SizeRestrictions_QUERYSTRING` | Its query string is over 2 KB (2,048 bytes). |
| `SizeRestrictions_Cookie_HEADER` | Its `Cookie` header is 10 KB (10,240 bytes) or more. A header from about 8 KB up to that gets an empty `400` from the CDN instead, which the firewall log shows as `ALLOW`. A user whose browser already holds the big cookie stays blocked after a fix, since the app never sees the request to clear it: they clear the site's cookies. |
| `SizeRestrictions_URIPATH` | Its URI path is over 1 KB (1,024 bytes). |
| `EC2MetaDataSSRF_BODY`, `_COOKIE`, `_URIPATH`, `_QUERYARGUMENTS` | The body, cookie, path or query arguments carry an attempt to exfiltrate Amazon EC2 instance metadata. |
| `GenericLFI_QUERYARGUMENTS`, `_URIPATH`, `_BODY` | The query arguments, path or body carry a local file inclusion attempt, for example path traversal with `../../`. |
| `RestrictedExtensions_URIPATH`, `_QUERYARGUMENTS` | The path or a query argument has a system file extension that is unsafe to read or run, for example `.log` or `.ini`. |
| `GenericRFI_QUERYARGUMENTS`, `_BODY`, `_URIPATH` | The query arguments, body or path embed a URL with an IPv4 address, for example `http://`, `https://`, `ftp://`, `ftps://` or `file://` followed by an IP. |
| `CrossSiteScripting_COOKIE`, `_QUERYARGUMENTS`, `_BODY`, `_URIPATH` | The cookie, query arguments, body or path contain common cross-site scripting patterns, for example `<script>alert("hello")</script>`. An app that posts HTML, such as a rich-text editor, can trip this. |

When a legitimate request is blocked, the firewall logs name the rule that matched. Neither the managed rules nor these thresholds can be changed on the managed firewall. An app that needs different rules needs a custom Web ACL on a paid plan.

### Request bodies

Large requests, such as file uploads, reach your app through the managed firewall. The compute still caps a request body at 6 MB ([troubleshooting-runtime.md](troubleshooting-runtime.md#deployment-limits)). In a custom Web ACL, `AWSManagedRulesCommonRuleSet` blocks large bodies with a 403 by default ([AWS WAF: Baseline rule groups](https://docs.aws.amazon.com/waf/latest/developerguide/aws-managed-rule-groups-baseline.html)). For large uploads (files, images, video), recommend uploading straight to S3 with a presigned URL from an S3 integration ([integration-aws.md](integration-aws.md#amazon-s3)).

### What a blocked request looks like

A managed rule group block answers a generic HTML 403 page that names no rule, and a missing `User-Agent` answers 403 with a plain-text body that says so. For a backend request, the SDKs report the 403 as `REQUEST_BLOCKED` (Data API) or `request_blocked` (`/auth`) ([backend-troubleshooting-deployed.md](backend-troubleshooting-deployed.md)). The app's access logs show the 403, but neither the response nor the access log says which rule matched. To find it, enable firewall logs and read the matched rule ([Seeing what the firewall is doing](#seeing-what-the-firewall-is-doing)); firewall logs start only once a sampling rate is set and do not backfill.

### A 403 in the access logs with no block in the firewall logs

Not every 403 comes from the firewall. A request passes these layers in order, and any of them can answer 403:

CloudFront edge -> managed firewall -> compute front end or backend -> the app's code

**The firewall logs record only the requests the firewall evaluates.** Say this first when answering: a request that never reached the firewall has no firewall log record at all, so a missing record does not mean the firewall blocked it. A 403 with no firewall record came from a layer before the firewall (the CloudFront edge, which rejects some requests before the firewall evaluates them) or after it (one that refused a request the firewall allowed). First rule out missing logs:

| Check | What it means | What to do |
|---|---|---|
| Firewall logs are on for that environment | No firewall-log sampling rate means no firewall logs, however much the firewall blocked. They start only when the rate is set and do not backfill. | `aws amplifygen3 logs-config get -e <env>`, then `logs-config edit --firewall-log-cwl-sampling-rate 100 -e <env>` and wait for the 403 to happen again |
| Both logs are sampled | Access logs and firewall logs are sampled on their own (production access logs at 5% by default). A request in one sample can be missing from the other. | Set both rates to 100 while you investigate |
| A custom Web ACL is associated | `logs get --log-type firewall` reads only the managed firewall's logs, so it never shows a custom Web ACL's blocks | Read the Web ACL's own logs if its logging is on ([Seeing what the firewall is doing](#seeing-what-the-firewall-is-doing)); otherwise use `GetSampledRequests` (the last 3 hours) in the AWS WAF console |

With firewall logs at 100% and still no `BLOCK` for the request, find the layer:

| Layer | What its 403 looks like | In the firewall logs? |
|---|---|---|
| CloudFront edge, before the firewall | A CloudFront HTML 403 page. The best-known cause is a `GET` request that carries a body: CloudFront answers it with 403 and never passes it to the firewall ([CloudFront: GET requests that include a body](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/RequestAndResponseBehaviorCustomOrigin.html#RequestCustom-get-body)). | No record at all |
| Managed firewall | A CloudFront HTML 403 page ("Request blocked"), the plain-text "Request blocked because it has no User-Agent header. Add a User-Agent header and try again.", or `REQUEST_BLOCKED` / `request_blocked` from the backend SDK | Yes, as `BLOCK` with the matched rule |
| Compute front end, which runs the app's server code | "You are not authorized to access this endpoint." | Logged as allowed |
| Backend | JSON with `"code": "42501"` (permission denied: a missing grant) or `MISSING_OR_NULL_ORIGIN` / `INVALID_ORIGIN` ([backend-troubleshooting-data.md](backend-troubleshooting-data.md), [backend-troubleshooting-auth.md](backend-troubleshooting-auth.md)). Look in `logs get --log-type access`. | Logged as allowed |
| The app's code | The app's own page or JSON (for example its own auth check or middleware). A 403 the code returns writes no runtime line unless the code logs one: the access log's web line for it, with its `user_agent` and `path`, shows who was refused ([debugging-access-log.md](debugging-access-log.md#access-log-web-lines)). To let a client such as an uptime monitor through, change that check so the client gets the same page everyone gets; never answer it with a separate response. | Logged as allowed |

The CloudFront edge and the firewall both answer with a CloudFront HTML page, so the body alone does not tell them apart: the firewall logs do. An HTML 403 with no firewall record at all points to the edge. Check whether the client sends a body on `GET` (some HTTP clients and SDKs do when given a payload). Send the data as query parameters, or use `POST`.

A 403 that a replay clears has been seen too: retry once, and if it keeps happening, report it in a support case once the user says yes: give the request's time and path, never its query string, which can carry tokens ([Reporting Issues](troubleshooting.md#reporting-issues)).

An app needs no WAF configuration to be protected; reach for a custom Web ACL only when the user wants their own rules.

## Bring your own Web ACL (custom firewall)

Amplify Gen 3 **does not create the Web ACL** — the same bring-your-own-resource pattern as integrations. The user creates a WAF Web ACL and then associates it with the app.

### Plan requirements

A custom firewall is a **paid-plan feature**: Amplify Pro or higher. On the free Amplify Basic plan an app cannot associate a custom Web ACL at all (`app edit --firewall-web-acl` fails with `The Amplify Basic plan does not include web ACL association.`) — it stays protected by the managed Secured by default firewall, so it is never left without protection. A paid plan is required before any of the steps below work.

Higher-tier WAF capabilities depend on the plan too (for example managed rule groups, CAPTCHA, bot control, Fraud Control and larger request-body inspection), and each plan sets a firewall rule budget per Web ACL. Which capability comes with which plan changes over time, so read the current mapping from the Amplify pricing and plan documentation instead of assuming it, and keep the recommended rules within the plan's budget.

Check the app's plan before recommending or associating a custom firewall, and do not promise a capability the plan does not include.

### Your own IP allowlist or geo rule

The CLI has no flag for an IP allowlist, an IP denylist or a geographic rule, and the managed firewall has none of these rules. Each goes in a custom Web ACL on a paid plan, written into `rules.json` (see [Create, associate, verify](#create-associate-verify)):

| The user wants | Rule to write |
|---|---|
| Only some IPs can reach the app | An IP set (`aws wafv2 create-ip-set --scope CLOUDFRONT --region us-east-1`) and a rule with `Action: Block` whose statement is a `NotStatement` around an `IPSetReferenceStatement` to it, with the Web ACL's default action left `Allow`. Do not use `Action: Allow` on the IP set rule: Allow ends evaluation, so allowed IPs would skip the managed rule groups |
| Block some IPs | An `IPSetReferenceStatement` to the IP set with `Action: Block`, with no `NotStatement`, and the Web ACL's default action `Allow`. Do not reuse the allowlist rule above: its `NotStatement` would block every IP except the ones in the set |
| Allow or block countries | A `GeoMatchStatement` with `CountryCodes` |

A custom Web ACL replaces the managed firewall, so add the three managed rule groups to it as well; otherwise the app loses that protection. To let only signed-in people see the site rather than only some IPs, access control is usually the better fit ([access-control.md](access-control.md)).

### Scope and region

The app is fronted by CloudFront, so its Web ACL must be **`CLOUDFRONT` scope in `us-east-1`, regardless of the app's own region**. A `CLOUDFRONT`-scope Web ACL is created in `us-east-1` and its ARN is the `global/webacl` form:

```
arn:aws:wafv2:us-east-1:<account>:global/webacl/<name>/<id>
```

A `REGIONAL`-scope Web ACL, or one in the app's region, cannot be associated and is the most common mistake here.

### Create, associate, verify

First write the rules file. `rules.json` is one you author — a JSON array with one object per rule (managed rule groups, IP or geographic match, and so on). Write each rule from the AWS WAF references (see "Configuring the rules (AWS WAF references)" below for the JSON of every rule type), and keep the three rule groups the managed firewall runs (`AWSManagedRulesCommonRuleSet`, `AWSManagedRulesKnownBadInputsRuleSet`, `AWSManagedRulesAmazonIpReputationList`) blocking with `"OverrideAction": { "None": {} }`, with the managed firewall's rule-level Count on `SizeRestrictions_BODY` (else every request body over 8 KB gets a 403), so the app stays protected while you tune; start only the groups you add in Count mode (`"OverrideAction": { "Count": {} }`). A minimal `rules.json` with one of the three:

```json
[
  {
    "Name": "CommonRuleSet",
    "Priority": 0,
    "OverrideAction": { "None": {} },
    "Statement": {
      "ManagedRuleGroupStatement": {
        "VendorName": "AWS", "Name": "AWSManagedRulesCommonRuleSet",
        "RuleActionOverrides": [{ "Name": "SizeRestrictions_BODY", "ActionToUse": { "Count": {} } }]
      }
    },
    "VisibilityConfig": {
      "SampledRequestsEnabled": true,
      "CloudWatchMetricsEnabled": true,
      "MetricName": "CommonRuleSet"
    }
  }
]
```

Then create the Web ACL, associate it, and verify:

```bash
# 1. Create the Web ACL yourself (CLOUDFRONT scope, us-east-1), passing the rules file you wrote.
aws wafv2 create-web-acl --scope CLOUDFRONT --region us-east-1 \
  --name my-app-waf --default-action Allow={} \
  --visibility-config SampledRequestsEnabled=true,CloudWatchMetricsEnabled=true,MetricName=my-app-waf \
  --rules file://rules.json

# 2. Associate it with the app. Take the ARN from the create output.
aws amplifygen3 app edit --firewall-web-acl arn:aws:wafv2:us-east-1:123456789012:global/webacl/my-app-waf/abc123

# 3. Verify.
aws amplifygen3 app get    # Security: Firewall ARN and Firewall status (ASSOCIATED once live)

# Clear it and revert to the managed firewall. The app is never left unprotected.
aws amplifygen3 app edit --firewall-web-acl ""
```

`--firewall-web-acl ""` does not leave the app with no firewall: it reverts to the managed Secured by default firewall. It does not delete your Web ACL: the Web ACL stays in your account, where standard AWS WAF charges apply, so once nothing else uses it, name it to the user and, after their go-ahead, delete it with AWS WAF (`aws wafv2 delete-web-acl`).

`app edit --firewall-web-acl` calls AWS WAF with the caller's credentials, so the caller needs `wafv2:AssociateWebACL` (and `wafv2:DisassociateWebACL` to clear it), plus `wafv2:GetWebACL`, `wafv2:GetPermissionPolicy` and `wafv2:PutPermissionPolicy` on the Web ACL, besides its Amplify Gen 3 permissions (`amplifygen3:AssociateWebACL` and `amplifygen3:DisassociateWebACL` among them). Without one the command fails with an access-denied error naming that action; grant it to the user's or CI role and run the command again.

### Attaching a Web ACL you already have

To reuse an existing Web ACL instead of creating one, check four things first, since the association is rejected otherwise: its account, its scope and region, that no other app uses it, and that its rules fit your plan's rule budget and tier.

- **Your own account.** It must be in the app's AWS account: one from another account fails with `The WebACL ARN must be owned by your AWS account.`

- **Scope and region.** It must be `CLOUDFRONT` scope in `us-east-1` (see above). Inspect it with `aws wafv2 get-web-acl --scope CLOUDFRONT --region us-east-1 --name <name> --id <id>`.
- **Not already attached to another app.** A Web ACL maps to at most one Amplify Gen 3 app; it cannot be shared or reused across apps. If it already protects another app, the associate is rejected — use a Web ACL that is free, or create one. `aws wafv2 get-permission-policy --resource-arn <web-acl-arn>` shows which app, if any, it already grants.
- **Fits your plan.** Its rules must stay within the plan's per-Web-ACL rule budget and use only capabilities your plan includes — Bot Control, Fraud Control, advanced DDoS, and regex / JS-challenge rules each need a higher paid plan, and a custom firewall needs a paid plan at all. If the Web ACL uses a capability your plan does not include, remove that rule or move to a higher plan first.

When all four hold, attach and verify it the same way as a new Web ACL: `aws amplifygen3 app edit --firewall-web-acl <arn>`, then `aws amplifygen3 app get`.

### What a successful response means

Associating or disassociating returns success as soon as Amplify Gen 3 **accepts** the change — not when it is live on every endpoint. Amplify Gen 3 then propagates the Web ACL to the app's endpoints in the background, so allow a short time after a success before it is enforced everywhere. The CLI says so: `→ Firewall association requested: <arn>` or `→ Firewall removal requested`, and the app's `Firewall status` stays `ASSOCIATING` or `DISASSOCIATING` until the change finishes. Re-run `aws amplifygen3 app get` to confirm the current state.

- Re-sending the same association while it is still propagating, or when it is already active, is an idempotent success.
- `Firewall status` `ASSOCIATION_FAILED` means the custom Web ACL is not in force on every endpoint. Usually it did not attach, and the app stays on the managed firewall. With `Status reason` `The WebACL is not associated with the app's backend endpoints. Associate the WebACL with the app again.` (`StatusReasonCode` `INTERNAL_ERROR` in `--output json`) it means the Web ACL is on the site but not on the backend's endpoints, which stay on the managed firewall. Either way, run the same `app edit --firewall-web-acl <arn>` again: a repeat brings every endpoint onto it.
- Associating a different Web ACL, or disassociating, while a change is still propagating is rejected — wait for the in-flight change to finish, then retry.
- Disassociating returns the app to the managed Secured by default firewall once the change propagates; the app is never left unprotected.
- Associating updates the Web ACL's permission policy so Amplify Gen 3 can use it. To view that policy, run `aws wafv2 get-permission-policy --resource-arn <web-acl-arn>`.

## Seeing what the firewall is doing

Request visibility depends on which firewall is active.

| Firewall | How to inspect requests |
|---|---|
| Managed (Secured by default) | `aws amplifygen3 logs get --log-type firewall` — each request's `ALLOW` or `BLOCK` and the rule that decided it; rules that only counted are under `ruleGroupList[].nonTerminatingMatchingRules`. Per environment (`-e <env>`), like access logs; `-d` only picks that deployment's environment. Delivery is off until you set a firewall-log sampling rate (see below). |
| Custom (your Web ACL) | **Its own AWS WAF logs, once its logging is on; with logging off, WAF `GetSampledRequests`.** AWS WAF writes them to a CloudWatch Logs log group in your account whose name starts with `aws-waf-logs-`, in `us-east-1`. Turn it on from the Amplify Gen 3 console's Security page, or with `aws logs create-log-group --region us-east-1 --log-group-name aws-waf-logs-<name> --kms-key-id <key-arn>` (a KMS key whose policy lets CloudWatch Logs use it) and `aws logs put-retention-policy --region us-east-1 --log-group-name aws-waf-logs-<name> --retention-in-days <days>`, then `aws wafv2 put-logging-configuration --region us-east-1 --logging-configuration '{"ResourceArn": "<web-acl-arn>", "LogDestinationConfigs": ["<log-group-arn>"], "RedactedFields": [{"SingleHeader": {"Name": "authorization"}}, {"SingleHeader": {"Name": "cookie"}}, {"SingleHeader": {"Name": "x-amplifygen3-session"}}]}'`. Unlike the managed firewall's logs, these hash nothing: redact every header that carries a credential (add `apikey` and `x-api-key` when requests send them). CloudWatch Logs charges apply. `logs get` does not read that group: use `aws logs filter-log-events --region us-east-1 --log-group-name aws-waf-logs-<name>`. With logging off, use WAF `GetSampledRequests` in the AWS WAF console: a weighted sample from at most the last 3 hours, not a complete record. |

**Managed firewall log delivery is off until you enable it.** CloudWatch firewall-log delivery starts only once a sampling rate is set, so `logs get --log-type firewall` finds no logs on an app that never enabled it, and says so: `No firewall logs exist for environment '<env>'. Their delivery to CloudWatch is off (...)`, with the `logs-config edit` command that turns it on. Turn it on, then read:

```bash
aws amplifygen3 logs-config edit --firewall-log-cwl-sampling-rate 100 -e <env>
aws amplifygen3 logs get --log-type firewall -e <env>
```

`0` disables delivery; `--firewall-log-scope blocked-only` limits the logs to blocked requests (allowed requests are then absent). Check the configured rates with `aws amplifygen3 logs-config get -e <env>`. Only requests served after the change are captured; enabling does not backfill. `env edit` sets the same field. Firewall-log delivery to S3, and every firewall-log flag: [logs-config.md](logs-config.md#firewall-log-delivery).

Each field of a managed firewall log line, and the rule to read for each block: [debugging-firewall-log.md](debugging-firewall-log.md#firewall-waf-log). Per-minute counts of the managed firewall's decisions, by surface, country or rule, are the `Waf*` metrics: [metrics.md](metrics.md#firewall).

A custom Web ACL keeps no complete record until its logging is on, and turning logging on does not backfill: turn it on before you tune rules or investigate a block.

### Shared App Web ACL metrics

A custom Web ACL fronts the app's frontend and its backend hosts. To AWS WAF they are one protected resource (the app), so no dimension of its own AWS WAF metrics separates them: allowed and blocked counts are **aggregate across frontend and backend** and cannot be split by those metrics alone. They publish only to `us-east-1` under the WebACL dimension. The managed firewall's `Waf*` metrics are split by surface ([metrics.md](metrics.md#firewall)).

To tell backend traffic from frontend traffic, inspect `GetSampledRequests` and read each request's **Host**: backend requests go to the backend's host, the one in `AMPLIFY_BACKEND_URL`, which ends in `.backend.amplify.app` (the managed firewall already labels them `amplify:backend`).

For an ongoing count of backend traffic in a custom Web ACL, add a rule with `Action: Count` whose statement matches a `Host` that ends in `.backend.amplify.app` (a `ByteMatchStatement` on `SingleHeader` `{"Name": "host"}` with `PositionalConstraint: ENDS_WITH` and a `LOWERCASE` text transformation), with `CloudWatchMetricsEnabled: true` and its own `MetricName`. That rule's metric counts the backend requests it matches. It does not split the Web ACL's allowed and blocked totals, which stay combined.

The Web ACL sees every request to the backend's host. Whatever the firewall does, grants and row level security are what keep backend data private.

## Recommending rules for an app

When the user asks what rules their Web ACL needs, read the app's shape first and name its use case, then propose rules that fit it. Do not propose rules blindly, and confirm the set with the user before anything runs in Block. First confirm the app is on a paid plan — a custom firewall is unavailable on the free plan — and keep the rule set within the plan's per-Web-ACL rule budget and the capabilities its tier includes (see "Plan requirements" above).

### Read the app's shape

| Signal | Where | Tells you |
|---|---|---|
| Framework | `package.json` dependencies (`next`, `nuxt`, `astro`, `@sveltejs/kit`) | Static site vs. app with server/API routes |
| Backend | the user's description (a managed backend: Data API, Postgres) | SQL-bearing traffic to the backend's host (`.backend.amplify.app`) |
| Sign-in | the user's description, or login routes in the code | Login traffic to protect |

A static site with no backend is frontend-only. A backend adds attack surface (SQL over the Data API, credential stuffing on sign-in) that the rules should cover, for the backend requests that reach the Web ACL (those to the backend's host).

### Suggested rules by shape

| Condition | Rules |
|---|---|
| Any app | `AWSManagedRulesCommonRuleSet`, `AWSManagedRulesKnownBadInputsRuleSet`, `AWSManagedRulesAmazonIpReputationList` |
| + a backend (Data API) | add `AWSManagedRulesSQLiRuleSet` scoped to the backend's host (`Host` ends in `.backend.amplify.app`) |
| + sign-in configured | protect the login path with Fraud Control (`AWSManagedRulesATPRuleSet` for account takeover), a higher-paid-plan capability |

Because one Web ACL covers frontend and backend, scope the backend-specific rules to the backend's host (a `ScopeDownStatement` with a `ByteMatchStatement` on the `host` header, `ENDS_WITH` `.backend.amplify.app`, `LOWERCASE`) so they do not over-block static assets.

### Count first, then Block

Create every managed rule group you add in **Count** mode (`OverrideAction: Count` on the managed group), with the Web ACL's default action `Allow`; the three groups the managed firewall runs keep blocking (`OverrideAction: None`). Observe for a few hours through CloudWatch WebACL metrics (`us-east-1`, scoped by WebACL name), the Web ACL's logs if its logging is on, and `GetSampledRequests`, then switch the validated rules to **Block**.

This order is required here: counting before enforcing is the only safe way to find false positives, and without logging a custom Web ACL keeps only a 3-hour sample to audit them afterwards. Never put a newly added rule group straight in Block.

## Configuring the rules (AWS WAF references)

This skill covers what is specific to an Amplify Gen 3 app: the Web ACL is `CLOUDFRONT` scope in `us-east-1`, backend traffic goes to hosts that end in `.backend.amplify.app`, managed rule groups you add start in Count mode, capabilities are plan-gated, and an associate/disassociate is accepted first and propagated in the background. For the mechanics of building each rule type, use the `waf` skill — its `SKILL.md` routes each task to a self-contained procedure in `references/`:

| To configure | Reference |
|---|---|
| Create a Web ACL and associate it with a resource | `creating-a-web-acl-and-associating-it-with-a-resource.md` |
| Add AWS Managed Rules and tune them in Count mode | `adding-managed-rules-and-tuning-with-count-mode.md` |
| IP allow/deny lists and geographic match rules | `using-ip-sets-and-geographic-match-rules.md` |
| Recover the real client IP behind a CDN or proxy in front of another origin. Not needed here: the Web ACL is on the app's own CloudFront distribution and already sees the viewer IP, so IP rules match that. Never match an IP rule on `X-Forwarded-For` or another header, which the client can set | `recovering-the-real-client-ip-behind-a-cdn.md` |
| Strip inbound WAF headers before trusting them | `stripping-inbound-waf-headers-before-trusting-them.md` |
| Set up logging and request sampling | `setting-up-logging-and-request-sampling.md` |
| Bot Control, and turning its labels into a confidence signal | `protecting-against-bots-with-bot-control.md`, `turning-bot-control-labels-into-a-confidence-signal.md` |
| Protect logins and sign-ups (fraud / account-takeover control) | `protecting-logins-and-signups-with-fraud-control.md` |
| See and manage AI-crawler traffic | `seeing-and-managing-ai-crawler-traffic.md` |
| Forward signals with dynamic label interpolation, and act on them | `forwarding-signals-with-dynamic-label-interpolation.md`, `adaptive-mitigation-playbook-for-forwarded-signals.md` |

When following these, keep the Amplify Gen 3 constraints above:

- Credential stuffing and fake-account creation are account-based abuse — use Fraud Control (account-takeover and account-creation protection).
- Bot Control's Common set catches only self-identifying bots and known-bad IPs; a login, checkout, or other high-value endpoint facing evasive bots needs Targeted. Whenever a bot signal or the client IP is forwarded to the origin, add the inbound-header-stripping rule so it cannot be spoofed.
- The three groups the managed firewall runs stay at `OverrideAction: None` (with `SizeRestrictions_BODY` on Count), even where the `waf` skill adds every managed group in Count first; tune one of their rules with `RuleActionOverrides`.
- Validate Count-mode rules before switching to Block, with the Web ACL's logs (turn its logging on first) or with `GetSampledRequests` and the WebACL metrics.
- Confirm in the current plan mapping that the plan includes a capability, such as Bot Control, Fraud Control, AI-crawler control or advanced DDoS, before recommending it.
