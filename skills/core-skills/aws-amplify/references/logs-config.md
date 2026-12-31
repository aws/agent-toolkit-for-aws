# Log Delivery and Sampling (`logs-config`)

`aws amplifygen3 logs-config get` shows an environment's log delivery, and `logs-config edit` sets it: the access-log, firewall-log and database-log sampling rates for CloudWatch and for S3 (a rate of 0 turns that delivery off, a rate above 0 turns it on), which requests the firewall log covers, and the S3 bucket each log type is delivered to. Reading logs, and the sampling notices `logs get` prints: [logs.md](logs.md).

## Configuring Log Sampling (`logs-config`)

`logs-config edit` covers the log-sampling subset of `env edit`, with one difference: when you pass an access or firewall flag but not `--access-log-cwl-sampling-rate`, and the environment has no CloudWatch access-log rate, it sets that rate to 5 (see below). `logs-config get` reads the same settings back.

```bash
# Show the sampling rates and the database log delivery
aws amplifygen3 logs-config get -e production

# Turn on CloudWatch access-log delivery for preview (off by default)
aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 100 -e preview

# Capture every request in production while debugging (5% by default)
aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 100 -e production

# Cut CloudWatch volume back down, leave the S3 rate alone
aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 5 -e production

# Stop CloudWatch delivery entirely
aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 0 -e production

# Deliver every line of the backend's database logs to CloudWatch (0 turns that delivery off)
aws amplifygen3 logs-config edit --database-log-cwl-sampling-rate 100 -e production

# Deliver a quarter of the database log lines to CloudWatch
aws amplifygen3 logs-config edit --database-log-cwl-sampling-rate 25 -e production
```

`aws amplifygen3 env edit` takes the same flags: `env edit --access-log-cwl-sampling-rate <rate> --env <name>` sets the same field. Use `logs-config edit` when logs are all you are changing.

| Option | Description |
|---|---|
| `--access-log-cwl-sampling-rate <0-100>` | CloudWatch Logs access-log sampling rate. `0` disables CloudWatch delivery; `100` captures every request. |
| `--access-log-s3-sampling-rate <0-100>` | S3 access-log sampling rate, independent of the CloudWatch one. Above 0 it needs a bucket ([Delivering logs to S3](#delivering-logs-to-s3)). |
| `--firewall-log-cwl-sampling-rate <0-100>` | CloudWatch Logs sampling rate for WAF request logs. |
| `--firewall-log-s3-sampling-rate <0-100>` | S3 sampling rate for WAF request logs. Above 0 it needs a bucket. |
| `--firewall-log-scope <all-requests\|blocked-only>` | Which requests WAF logs cover. Needs a firewall rate, in this command or already on the environment. |
| `--database-log-cwl-sampling-rate <0-100>` | Percentage of the backend's database (Postgres) log lines delivered to CloudWatch Logs. `0` turns that delivery off. Omitted keeps the stored rate. |
| `--database-log-s3-sampling-rate <0-100>` | Percentage of the database log lines delivered to S3. `0` turns that delivery off; above 0 it needs a bucket. Omitted keeps the stored rate. |
| `--access-log-s3-bucket <name\|arn>` | Bucket the access logs are delivered to: a bucket name or `arn:aws:s3:::<bucket>`. Omitted keeps the environment's bucket. |
| `--firewall-log-s3-bucket <name\|arn>` | Bucket the firewall (WAF) logs are delivered to. Omitted keeps the environment's bucket. |
| `--database-log-s3-bucket <name\|arn>` | Bucket the database logs are delivered to. Omitted keeps the environment's bucket. |
| `--managed-bucket` | Use the app's managed bucket for each log type this command delivers to S3 without a bucket flag: the one another environment of the app already delivers to, else a new one. |
| `-e, --env <name>` | Target environment (default: `preview`). |
| `-a, --app <name>` | App name override. See [App Resolution](logs.md#app-resolution). |
| `-c, --config <path>` | Path to the `amplify.jsonc` used for app resolution. Not available on `logs get`. |

Behavior worth knowing:

- **At least one flag is required in CI or an agent session.** There, a bare `aws amplifygen3 logs-config edit -e production` exits **252** with a usage message. At an interactive terminal it opens a picker instead.
- A non-integer value or anything outside `0`–`100` also exits **252**, naming the offending flag.
- The two destinations are independent. Only the rates you supply are sent, so the other one is left as it is.
- **A rate of 0 disables a destination** rather than leaving it enabled at 0%, for access, firewall and database logs alike, and a rate above 0 turns it on. No flag turns a log type on or off by itself: `--database-log-cwl-status` is not a flag, nor is `--database-log-s3-status` (`Unknown options`). Where database log delivery is not available, the service refuses the change and says why.
- The CloudWatch rate is defaulted to 5 **only** when you omit the flag, pass an access or firewall flag, *and* the environment has no rate set at all. The `--database-log-*` flags on their own never trigger it. A value you pass is always honored; a value already stored is always preserved. The S3 rate is never defaulted.
- That defaulting has a side effect on `preview`: running `logs-config edit` without `--access-log-cwl-sampling-rate` (for example with only `--access-log-s3-sampling-rate`, or only a firewall flag) against an environment that has no CloudWatch rate set will also switch CloudWatch access-log delivery on at 5%. If you want the S3 rate changed and CloudWatch left off, pass `--access-log-cwl-sampling-rate 0` explicitly, or use `env edit`, which does no defaulting.
- `logs-config get` shows the database logs as a `Database logs` table with a CloudWatch and an S3 row (Status: `Enabled`, `Disabled` or `Not configured`; Sampling rate; Bucket); `--output json` adds `DatabaseLogConfig`. The access-log and firewall-log tables have no Bucket column: their buckets are in `--output json`, at `AccessLogConfig.S3Config.BucketArn` and `WafLogConfig.S3Config.BucketArn`.
- **CloudWatch keeps access, firewall and database lines for 7 days**: turning a log type's CloudWatch delivery on sets that retention on its log group. For longer retention, an audit for instance, deliver them to S3 ([Delivering logs to S3](#delivering-logs-to-s3)).
- **No flag sets log retention or sends logs to a CloudWatch log group of your own**: the service has neither setting. `--access-logs`, `--firewall-logs`, `--<type>-log-delivery`, `--<type>-log-retention`, `--<type>-log-cwl-log-group-arn` and `--<type>-log-s3-bucket-arn` never existed, and the CLI answers `Unknown options`. The rate flag you pass picks the destination (`-cwl-` or `-s3-`), a rate above 0 turns it on, and the bucket flags are `--<type>-log-s3-bucket`.
- **`--backend-access-log-cwl-status` is not a flag**, and there is no separate backend access log: `logs-config edit -e production --backend-access-log-cwl-status enable` exits **252** with `Unknown options: --backend-access-log-cwl-status, enable`. The backend's requests are in the environment's `access` log, at the access-log rates (5% on `production` by default). To record them all, run `aws amplifygen3 logs-config edit --access-log-cwl-sampling-rate 100 -e production`, then read them with `aws amplifygen3 logs get --log-type access -e production`.
- Everything else about an environment (role ARN, skew protection, auto-promote, rollout) belongs to `env edit`.

### Delivering logs to S3

Each log type delivered to S3 needs a bucket in your account. Name one with the log type's bucket flag, or pass `--managed-bucket` to use the app's managed bucket, which the CLI creates when no environment of the app has one yet:

```bash
# Firewall logs to the app's managed bucket: reused from another environment, else created
aws amplifygen3 logs-config edit --firewall-log-s3-sampling-rate 100 --managed-bucket -e production

# Database logs to your own bucket (a name, or arn:aws:s3:::my-database-logs)
aws amplifygen3 logs-config edit --database-log-s3-sampling-rate 100 --database-log-s3-bucket my-database-logs -e production
```

- The bucket is picked in this order: the log type's bucket flag, then `--managed-bucket`, then the bucket the environment already has. A bucket, once set, is kept until you name another.
- Turning S3 delivery on with no bucket stored and neither flag exits **252** before anything changes, for example `S3 delivery of firewall (AWS WAF) logs needs a bucket, and the environment has none yet.`
- A bucket flag or `--managed-bucket` needs a change in the same command that leaves that log type's S3 delivery on: `--access-log-s3-sampling-rate`, `--firewall-log-s3-sampling-rate` or `--database-log-s3-sampling-rate` above 0. Without one it exits **252**, for example `--access-log-s3-bucket was given, but this command does not deliver the access logs to Amazon S3.` To move logs to another bucket, pass the S3 rate again with the new bucket.
- `--managed-bucket` gives each log type one bucket per app, shared by the app's environments: `ag3-<type>-logs-<app>-<account>-<region>-an`, in the Region the command runs against. `<type>` is `access`, `firewall` or `database`, and each `_` in the app name becomes `-`. An app name that would take the name past 63 characters is cut and followed by an 8-character hash of the whole name. The bucket is in the account regional namespace, where only your account can create that name. The command creates the bucket when it does not exist (a deleted one too) and otherwise reuses it. It lists the app's environments first: if they cannot be listed, it fails before it creates anything.
- An environment may deliver to a bucket you named instead, so read the bucket from `aws amplifygen3 logs-config get -e <env> --output json` (`AccessLogConfig.S3Config.BucketArn`, `WafLogConfig.S3Config.BucketArn` or `DatabaseLogConfig.S3Config.BucketArn`) rather than build the name.
- A new bucket blocks public access, uses SSE-S3 encryption, and its policy lets only CloudWatch Logs deliveries from your account write to it. Checking a bucket needs `s3:ListBucket`, and creating one needs `s3:CreateBucket`, `s3:PutBucketPublicAccessBlock`, `s3:PutEncryptionConfiguration`, `s3:GetBucketPolicy` and `s3:PutBucketPolicy`. A reused bucket keeps its own settings: the CLI only adds its delivery statement to the bucket policy. A reused bucket that was deleted is created again under the same name. A bucket that belongs to another account fails: pass the bucket flag with a bucket you own.
- Your own bucket's policy must let CloudWatch Logs (`delivery.logs.amazonaws.com`) write to it, limited to your account with `aws:SourceAccount` and `aws:SourceArn` (`arn:aws:logs:<region>:<account>:*`) conditions; keep the bucket's Block Public Access and default encryption on. The CLI does not change your bucket's policy.
- At an interactive terminal, when a setting you pick delivers a log type to S3, the picker asks which bucket to use: the current one, the app's managed bucket (`Use the app's managed bucket (<name>)` when another environment has one, else `Create a managed bucket (<name>)`), or one you name. When the current bucket is the managed one, only the current one and one you name are offered.
- The success summary shows each bucket you named or had created, as an ARN.

### Firewall log delivery

Firewall rates are on `logs-config edit` (and on `env edit`):

```bash
aws amplifygen3 logs-config edit --firewall-log-cwl-sampling-rate 100 -e production
```

Same validation and same "0 disables delivery" rule. A firewall S3 rate above 0 needs a bucket ([Delivering logs to S3](#delivering-logs-to-s3)), and `logs get --log-type firewall` reads only the CloudWatch delivery. The firewall flags are `--firewall-log-cwl-sampling-rate`, `--firewall-log-s3-sampling-rate` (with `--firewall-log-s3-bucket` or `--managed-bucket` for its bucket) and `--firewall-log-scope`: `blocked-only` leaves out allowed requests, and the scope needs a firewall rate, in the same command or already set. Unlike the access CloudWatch rate, firewall rates are never defaulted — omitting one leaves the stored value alone. A firewall flag can still switch on the access-log default above. WAF log delivery is configurable only after the environment exists.
