# Reference: broker creation parameters, sizing and cost estimate

> Loaded by [plan.md](plan.md) and [provision.md](provision.md). This reference only generates
> parameters and estimates; the broker is created in provision, after Gate 2, or by the user.

## Contents

1. Inputs to ask for
2. Sizing (always via the published guidelines)
3. Broker creation parameters (CreateBroker request)
4. Cost estimate
5. Snapshot tables (fallback when the live pages cannot be read)

## 1. Inputs to ask for

Ask only for what is missing:

- **Environment**: production or test/dev.
- **Region** (needed for the cost estimate; prices differ by Region). If clients run in another Region, say that adds latency and data transfer out of each Region at EC2 rates ([pricing](https://aws.amazon.com/amazon-mq/pricing/)).
- **Peak workload**: connections, channels (JMS sessions), queues, exchanges (the application's
  own: the script adds RabbitMQ's 7 built-in exchanges per virtual host; count up to two more per JMS
  session that holds a topic subscriber with a selector, one for durable and one for non-durable), virtual hosts,
  consumers per session, largest message size. For several ActiveMQ brokers consolidated into
  one target, sum them. Remember that every JMS topic subscriber gets its own queue on
  RabbitMQ, so count subscriptions as queues.
- **Message store size** in GB, in this order: the measured store usage at peak backlog, from
  metrics (on Amazon MQ for ActiveMQ, the peak `StorePercentUsage` times the broker's storage
  quota, [quotas](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-limits.html);
  self-managed, the KahaDB store size at peak); else an estimate from the workload description
  (peak backlog in messages times the average message size); else the store size the user
  expects (a store figure, not a wish for a larger broker). Say which of the three it is.
- **Amazon MQ for ActiveMQ source: the peaks are in CloudWatch**
  ([ActiveMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/activemq-logging-monitoring.html);
  dimension `Broker`, plus `Queue` or `Topic` for destination metrics):

  | Metric | Feeds |
  |---|---|
  | `StorePercentUsage` | store size (peak x storage quota) and the target disk |
  | `CurrentConnectionsCount` | peak connections, against the per-node limit |
  | `TotalConsumerCount`, `TotalProducerCount` | consumers and producers on the broker; who moves at cutover |
  | `QueueSize` | backlog per queue (store estimate); the cutover drain check |
  | `EnqueueCount`, `DequeueCount` | message rates per minute; consumers keep up |
  | `TotalMessageCount` | backlog on the whole broker |
  | `InactiveDurableTopicSubscribersCount` | inactive durable subscribers (up to 2000), whose queues still move |
  | `CpuUtilization`, `HeapUsage` | how loaded the source is (context only, never a sizing multiple) |

  Ways to get them, and give both ways in the answer: the user reads the peaks in the CloudWatch
  console or pastes them; or, only after the user's go-ahead (never unasked), run a read-only pass with their credentials
  (`cloudwatch:GetMetricStatistics`), for example `aws cloudwatch get-metric-statistics --region
  <broker Region> --namespace AWS/AmazonMQ --metric-name CurrentConnectionsCount --dimensions
  Name=Broker,Value=<broker-name>-1 --statistics Maximum --period 3600 --start-time <30 days ago>
  --end-time <now>` over the last 14 to 30 days, also for `<broker-name>-2` on an active/standby
  broker, and use the peak (`Maximum`) values. The `Broker` dimension is the broker's name
  (`BrokerName` from `describe-broker`) with the suffix `-1` (`-1` and `-2` on an active/standby
  pair), never the `b-...` broker ID. An empty `Datapoints` list means a wrong name or Region,
  not zero. On active/standby, take the larger of the two values per period, never their sum.
- **Authentication** (section 3): OAuth 2.0 if the organization has an identity provider,
  otherwise simple users; LDAP is an option too. OAuth 2.0 and LDAP need a network path from the
  broker to their server ([config-surfaces.md](config-surfaces.md) section 3).
- **Maintenance window** preference, and **tags** the user's organization requires.

## 2. Sizing (always via the published guidelines)

The instance type is never this skill's own opinion, and the snapshot in section 5 is not the
source of truth. Always phrase the result as:

> "Based on the current Amazon MQ for RabbitMQ sizing guidelines at
> https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-sizing-guidelines.html,
> this is what we would recommend: ..."

**Deterministic path (Python 3.10+).** Write `plan-inputs.json` and run
`python3 -I scripts/size_and_cost.py --input <dir>/plan-inputs.json [--prices <dir>/index.json] -o <dir>/sizing-and-cost.json [--secrets-prices <dir>/secrets-index.json]`:

```json
{
  "region": "us-east-1",
  "deployment_mode": "CLUSTER_MULTI_AZ",
  "allow_test_instance": false,
  "workload": {"connections": 400, "channels": 800, "queues": 120, "exchanges": 20,
               "vhosts": 1, "consumers_per_channel": 1, "max_message_bytes": 262144,
               "current_store_gb": 12},
  "source_brokers": [{"name": "orders", "instance": "mq.m5.large",
                      "deployment_mode": "ACTIVE_STANDBY_MULTI_AZ",
                      "storage_type": "efs", "storage_gb": 20, "crdr": false}],
  "target": {"broker_count": 1}
}
```

`connections` and `queues` are required; omit what you do not know (the script lists it in
`sizing.not_checked`). Use only the field names in this section and section 4: the script
ignores any other name (the exit code does not change) and warns: a stderr WARN line and an
`input_warnings` entry with the closest name (`did_you_mean`, null when none is close), also in
the exit-2 error document and the exit-3 and exit-4 documents. Each entry's `field` is the name as its WARN
line shows it (the unknown name in JSON quotes) and `path` its exact segments
(`["source_brokers", 0, "foo"]`); past 100 names `input_warnings_omitted` counts the rest. Show
every `input_warnings` entry to the user, fix the name in `plan-inputs.json` and re-run before
quoting any size or cost.
`current_store_gb` is the store size from section 1, never the
source's allocated or EFS storage (`source_brokers[].storage_gb` is the source's average used storage
in a month, which Amazon MQ bills ([pricing](https://aws.amazon.com/amazon-mq/pricing/)), not its quota or allocation, and prices the source only);
with none of its three sources, omit it. A wish to stay "at least as big as today"
does not change the recommendation: recommend the script's pick, then offer the larger size
second with its cost difference. `allow_test_instance` is `true` only for an explicit test broker.
The workload is per target broker: with `target.broker_count` above 1, give each broker's share.
`source_brokers` are Amazon MQ for ActiveMQ brokers (self-managed sources have no Amazon MQ
price; leave them out and say so). Leave `target.instance` out on the first run; set it (or
`target.storage_gb_per_node`) only to cost an alternative the
user wants or the `storage_size_for_margin_gb` that the `sizing.storage` rule below recommends,
and re-run the script for every alternative you quote rather than computing it by hand.

Read the output as-is:

- `sizing.range`: the sizing is a range, and both bounds hold connections and channels with one
  cluster node down (the clients of a restarting node reconnect to the other two, so each
  bound is checked at the need divided by 2 per node; say so). `upper_bound` is the smallest m7g
  instance whose **default** sizing limits hold the workload: the limits the broker runs with
  out of the box. Its `limits_to_raise` can list only the flat limits
  (`consumer_max_per_channel`, `max_message_size`, the same on every size), which it still needs
  set in the broker configuration. `lower_bound` is the smallest whose **maximum** limits hold it: what Amazon MQ
  for RabbitMQ supports once its `limits_to_raise` are set in the broker configuration. Name
  each of those with its `config_key`, `raise_to` value and scope (for example "`connection_max`
  2500 per node on `mq.m7g.large`; default 500, maximum 5000")
  ([default limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html),
  [maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html),
  [resource limit configuration](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-resource-limits.html)).
  Each bound's `node_failure_headroom` gives the per-node figures with one node down, and its
  `storage` the `StorageSize` that size needs. `sizing.node_failure_headroom` gives them for the
  costed instance (the recommendation, or `target.instance`) against the limits it will run
  with: its default limits (`limits_checked` `default`), or, when its `limits_to_raise` raises
  connections or channels, that `raise_to` (`limits_checked` `configured`, with
  `connections_configured_limit` and `channels_configured_limit`), never the maximum, which is
  only the ceiling a raise may reach. A `raise_to` equals the need with one node down, so it
  leaves no spare then. Quote that block for the recommendation, also when no size holds the
  workload on its defaults.
- `sizing.recommended_instance`: the upper bound; when `upper_bound.instance` is null (no size
  holds the workload on its defaults), the recommendation is the largest size, with its raised
  limits and a load test before cutover, so more load never gives a smaller recommendation. Stay there until a
  load test of the user's own workload validates a smaller size, down to the lower bound, and
  offer to help plan that sizing validation (validate.md, test plan). When the bounds are equal,
  there is one size; still set its `limits_to_raise`, because a consumer or message-size limit
  can need a raise at any size. `why_smaller_instances_do_not_fit` names the limit each smaller
  size misses on its default limits; say it for each. Only a size below the lower bound is
  ruled out; a size from the lower bound up to (not including) the recommendation is one a load
  test can validate, so say "on its default limits" for it. For each such size, smallest
  first, `sizing.smaller_sizes_to_validate` has an entry with its
  `instance`, its `limits_to_raise` (every limit its load test needs raised, with `config_key`
  and `raise_to`; connections and channels with one node down on a cluster), its
  `storage_size_gb`, the `StorageSize` its test broker needs (null when its default disk holds
  the store plus the disk-alarm headroom), its `storage_size_for_margin_gb` and, when that disk
  leaves under 10 GB above the disk alarm limit, its `margin_warning`, read as for
  `sizing.storage` below. Each is what a re-run with only `target.instance` set to that size
  gives in `sizing.limits_to_raise` and `sizing.storage`; a re-run that also sets
  `target.storage_gb_per_node` describes that requested disk instead, or exits 2 when the size
  cannot take it. `sizing.why_smaller_sizes_need_raised_limits` gives the raises and the
  `StorageSize` as text lines per size. Use those for a sizing validation without a re-run, and
  never call those sizes too small. Always name the limit or rule that drove the size (a resource limit, the
  production floor, the store, or node-failure headroom), with both numbers for a limit (for
  example "1500 queues exceed the large size's limit of 1000"), and cite the full
  sizing-guidelines URL in the answer, not only in the files.
- **Keep sizing and cost apart.** Give no cost next to the two bounds, never present the range as
  a price trade-off, and never let cost choose the size. The cost step (section 4) prices the
  size actually chosen.
- `sizing.limits_to_raise`: the limits the costed instance needs in `configuration.conf`. It is
  empty at the upper bound unless a limit no default holds (such as message size) must be raised.
- `sizing.storage`: whether the default disk per node holds the store plus the disk alarm
  headroom, and the `StorageSize` to set when it does not. `margin_above_alarm_gb` is the disk
  per node left above the disk alarm limit at the peak store, for the costed disk. Under 10 GB,
  `margin_warning` says so. Then recommend `storage_size_for_margin_gb`, the smallest 5 GB step
  that leaves 10 GB, citing the
  [configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)
  best practice, and cost it by a re-run with `target.storage_gb_per_node`, so the
  recommendation, its cost and `create-broker.json` all hold that disk. Name the first run's
  `storage_size_gb` (or the default disk, when it is null) as the cheaper option, with the first
  run's cost and its risk (under 10 GB above the disk alarm limit at the peak store). When
  `storage_size_for_margin_gb` is null (a single instance, or above the cluster maximum), keep
  `storage_size_gb` (or the default disk) and offer what the warning names (a larger instance;
  on the largest instance, such as mq.m7g.16xlarge, a smaller backlog or a split across brokers;
  on a single instance, a smaller backlog or a cluster sized for it) as an option the user picks
  at Gate 1. In that re-run `storage_size_gb` is the
  requested disk (`sized_storage_size_gb` keeps the sized one), so `create-broker.json` gets the
  disk that was costed. It is null on a single instance and at the instance's default disk:
  then omit `StorageSize`. Without `workload.current_store_gb`, `sizing.storage` still gives the
  requested disk as `storage_size_gb`.
- `sizing.message_size`: message size never changes the instance. The maximum message size is configurable, so its `action` raises `max_message_size`; above 1 MB, offer a claim check first, as [assess.md](assess.md) section 7 says ([performance best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html)).
  If the user takes the claim check, re-run sizing with the message size that is left (the
  reference message, not the payload), and keep a `max_message_size` raise out of
  `configuration.conf` and `limits_to_raise` unless that size still needs it.
- `sizing.consumers_per_channel`: the per-channel consumer limit is the same on every size, so it
  never changes the instance either; follow its `action`.
- `sizing.limits_source`: the limits snapshot's engine, dates and pages; say "limits checked
  `verified`; verify on" the sizing guidelines URL. `engine` says they are RabbitMQ 4.2 values,
  the version AWS publishes them for: for a 4.3 broker, say so and verify the limits on the page.
- Exit 3: the workload (with one node down, on the maximum limits) or the store exceeds the
  largest instance; propose splitting across
  brokers or reducing the backlog, and ask. With a split, a client connects only to the broker
  that holds the queues it uses (no routing between them): every producer and consumer of a queue
  uses that queue's broker, and an app with queues on two brokers connects to both. Keep the
  queues one transaction or request/reply pair uses on the same broker.
  Each broker has its own limits and its own cost, sized separately.
- Exit 4: the requested `target.instance` is below `sizing.range.lower_bound`, so it does not
  hold the workload even with its limits raised. This is not a split case: say which limit rules
  it out (`why_smaller_than_lower_bound`), offer the size `error` names or a larger one, and
  re-run with that size.

**Without Python** (say the result was not checked by the bundled script):

1. **If you can read web pages**, read the sizing guidelines page and the
   [default resource limits page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html)
   and the [maximum resource limits page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)
   now, and use what they say today. **Otherwise** use the snapshot in section 5 and say:
   "This uses a snapshot of the guidelines checked 2026-11-06; verify it on the page before you
   create the broker."
2. Give a range. In a 3-node cluster, connections and channels are per node: divide the
   workload's connections and channels by 3 (round up), and, because a restarting node's
   clients reconnect to the other two, also by 2 (round up); both must fit. Queues, exchanges
   and virtual hosts are per broker. The **upper bound** is the smallest instance type whose
   **default** limits hold that; the **lower bound** is the smallest whose **maximum** limits
   hold it. For production, both are at or above `mq.m7g.large` (`mq.m7g.medium` is for testing
   only); never recommend `mq.t3.micro` (deprecated; no new brokers). Name the limit that ruled
   out each smaller instance.
3. Recommend the upper bound: it runs on the defaults. When no size holds the workload on its
   defaults (there is no upper bound), recommend the largest size with its raised limits and a
   load test before cutover, as the script does, never the lower bound. Name every limit of the
   recommended size, of the lower bound and of each size between them whose default is below the
   need (a sizing validation may test any of them), with its
   configuration key and value: `connection_max` and `channel_max_per_node` per node (the need
   divided by 2 on a cluster, the whole need on a single instance), `cluster_queue_limit`,
   `cluster_exchange_limit`, `vhost_max`,
   `consumer_max_per_channel`, `max_message_size`
   ([resource limit configuration](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-resource-limits.html)).
   Amazon MQ for RabbitMQ lets each limit be raised up to its maximum, and AWS recommends testing
   configuration changes before production: the lower bound is for after a load test of the
   user's workload validates it. Give no cost next to either bound. The limits that are the same
   on every size (`consumer_max_per_channel`, `max_message_size`) also need a raise on the
   recommended size when the need is above their default: name those for it too.
4. **Storage**: compare the current store usage plus the disk alarm headroom with the disk per
   node for the chosen instance type, and for each smaller size a sizing validation tests (table in [assess.md](assess.md) section 7, from the
   [instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html)).
   If usage is above the default, say that Amazon MQ for RabbitMQ supports configurable storage ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)), and set `StorageSize` (cluster on m7g only,
   up to the instance's maximum, a multiple of 5 GB, as the [instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html)
   says) or choose a larger instance, and say which and why. If the disk
   leaves less than 10 GB above the disk alarm limit at the peak store, recommend the smallest 5 GB
   step that leaves 10 GB (the same best practice), costed, and name the smaller `StorageSize` (or the default
   disk, when it is the smaller one) as the cheaper option with what it risks.

**Compare with the source; do not inflate.** Source brokers are often sized for an old peak plus
a margin and never scaled back. Recommend the `size_and_cost.py` pick (or the upper bound
from the steps above) even when it is smaller than the source brokers, and, in the cost step,
show its monthly cost against the source brokers' cost (`cost.source` and `cost.change`), in
USD and percent. Explain why it can be smaller in terms the user can check: the instance is
chosen from the Amazon MQ for RabbitMQ default resource limits for the stated peak, one cluster
replaces an active/standby pair, and node-failure headroom is already checked. Do not size up to
match the source. If the
user wants more headroom than the script models, name the recommended instance first and a
larger option second, with the cost difference (only a size above the recommendation; the lower
bound never gets a cost comparison) (re-run the script with `target.instance` for
it). Basis: the same rule in the `migrate-to-msk` skill (compare the recommendation against the
source footprint).

Either way, say that the size rests on resource limits, not measured throughput, and that the
user should load-test their peak message rate on the broker before cutover. For context only:
AWS documents that an Amazon MQ for ActiveMQ broker handles roughly 80 persistent 1 KB messages
per second on EFS (the storage active/standby brokers use) and roughly 500 on EBS
([broker storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/broker-storage.html)),
so EFS throughput is often the ActiveMQ ceiling. AWS publishes no equivalent figure for
RabbitMQ: never quote a RabbitMQ throughput multiple or "N ActiveMQ brokers become M RabbitMQ
brokers"; the user's load test decides consolidation.

## 3. Broker creation parameters (CreateBroker request)

Present the parameter set and write `create-broker.json` in the output folder. Every network
value and secret is a `CHANGE_ME_*` placeholder at this stage; never fill in real subnet IDs,
security groups, passwords or account IDs, even if the user pasted them. Provision replaces
the network placeholders with the user's real IDs; the password never enters the file.

| Parameter | Value | Why |
|---|---|---|
| `EngineType` | `RABBITMQ` | target engine |
| `EngineVersion` | the latest version Amazon MQ recommends (4.3, checked 2026-10-13; check the [version page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)) | never carry a 3.x version over; 4.x runs on m7g only |
| `DeploymentMode` | `CLUSTER_MULTI_AZ` for production; `SINGLE_INSTANCE` only for test/dev or if the user asks | 3 nodes across Availability Zones; never downgrade an active/standby source to single instance |
| `HostInstanceType` | from section 2, phrased as the sizing-guidelines recommendation | |
| `PubliclyAccessible` | `false` unless the user explicitly asks for a public broker | private by default |
| `SubnetIds` | one `CHANGE_ME` private subnet per Availability Zone for a cluster (3 in a 3-AZ Region, 2 in a 2-AZ Region), exactly 1 for a single instance; all in the same VPC; never generate a copy of an active/standby source's 2 subnets (a layout the user chooses that differs from the recommended one is a pre-flight C1 WARN, decided at Gate 2). Public broker: omit it for a cluster, keep 1 for a single instance | |
| `SecurityGroups` | omit it for a public broker, which uses no security group. Otherwise `CHANGE_ME`; allow TCP 5671 (AMQPS) and 443 (management) only from the client CIDRs or security groups, never `0.0.0.0/0`. Optional, only if the user scrapes Prometheus (RabbitMQ 4.2 and later): 16001 on a single instance, 16001-16003 on a cluster (confirm in `describe-broker`), only from the monitoring or scraper source, never `0.0.0.0/0`; the rule is in [SKILL.md](../SKILL.md) (Security considerations) | [Prometheus metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-prometheus-metrics.html) |
| Authentication | **OAuth 2.0 (recommended where the user has an identity provider):** attach a configuration with `auth_backends.1 = oauth2` and the `auth_oauth2.*` keys (see [config-surfaces.md](config-surfaces.md)); omit `Users` for OAuth only, or keep one admin user and add `auth_backends.2 = internal` for OAuth plus simple. The broker then reports `AuthenticationStrategy` `config_managed`. **Otherwise**, and as the fallback to name whenever you recommend OAuth: `AuthenticationStrategy` `SIMPLE`, simple username and password with the password in AWS Secrets Manager (not a "break-glass" account) | OAuth gives short-lived tokens instead of static passwords. Amazon MQ for RabbitMQ needs JWTs (no opaque tokens or token introspection), HTTPS URLs and a server certificate from a public CA ([OAuth 2.0 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html)). JMS clients pass the token as the password and must refresh it on reconnect ([client-quirks.md](client-quirks.md)) |
| `Users` | for SIMPLE: one admin user; password `CHANGE_ME_from_secrets_manager` | keep the credential in AWS Secrets Manager and pass it in at creation; never print or invent a password; never `guest` |
| `Configuration` | `{"Id": "CHANGE_ME_configuration_id", "Revision": "CHANGE_ME_configuration_revision"}` only when `configuration.conf` is needed (OAuth, raised resource limits, `consumer_timeout`) | created in provision |
| `MaintenanceWindowStartTime` | the user's preference, else a low-traffic weekend slot | |
| `Logs` | `{"General": true}` | troubleshooting; the logs go to CloudWatch Logs, so recommend encrypting the log group with a KMS key and setting CloudWatch alarms on the broker metrics |
| `AutoMinorVersionUpgrade` | `true` | required for current RabbitMQ versions |
| `EncryptionOptions` | AWS owned key by default; a customer managed KMS key (`CHANGE_ME` ARN) if the user's compliance requires it | |
| `StorageSize` | only if section 2 found the store above the instance's default disk per node, or `sizing.storage` recommends `storage_size_for_margin_gb` for the 10 GB margin (then the disk the re-run costed, so it matches the recommendation and its cost); up to the maximum, a multiple of 5 GB ([instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html); `storage_step_gb` in the limits asset) | Amazon MQ for RabbitMQ supports configurable storage ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)) on RabbitMQ 4.2 and later `CLUSTER_MULTI_AZ` on m7g only; omit it otherwise |
| `Tags` | the user's required tags, plus `"CreatedBy": "migrate-to-amazon-mq-rabbitmq"` | the user may remove it |

Never emit ActiveMQ-only fields for a RabbitMQ broker: `LdapServerMetadata`,
`DataReplicationMode`, `DataReplicationPrimaryBrokerArn`, `StorageType`, `Logs.Audit`,
`Users[].ConsoleAccess`, `Users[].Groups`, or `DeploymentMode` `ACTIVE_STANDBY_MULTI_AZ`.

Template (production cluster, simple authentication):

```json
{
  "BrokerName": "CHANGE_ME_broker_name",
  "EngineType": "RABBITMQ",
  "EngineVersion": "CHANGE_ME_latest_recommended_for_example_4.3",
  "HostInstanceType": "CHANGE_ME_from_sizing_guidelines",
  "DeploymentMode": "CLUSTER_MULTI_AZ",
  "PubliclyAccessible": false,
  "AutoMinorVersionUpgrade": true,
  "AuthenticationStrategy": "SIMPLE",
  "Users": [{"Username": "CHANGE_ME_admin_user", "Password": "CHANGE_ME_from_secrets_manager"}],
  "SubnetIds": ["CHANGE_ME_subnet_az1", "CHANGE_ME_subnet_az2", "CHANGE_ME_subnet_az3"],
  "SecurityGroups": ["CHANGE_ME_security_group"],
  "EncryptionOptions": {"UseAwsOwnedKey": true},
  "Logs": {"General": true},
  "MaintenanceWindowStartTime": {"DayOfWeek": "SUNDAY", "TimeOfDay": "03:00", "TimeZone": "UTC"},
  "Tags": {"CreatedBy": "migrate-to-amazon-mq-rabbitmq"}
}
```

For a public broker (only if the user asks): set `"PubliclyAccessible": true` and remove
`SecurityGroups`, and `SubnetIds` too for a cluster; public RabbitMQ brokers use no security
groups, and a public cluster needs no subnets ([private brokers](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)).

For OAuth 2.0 only: remove `AuthenticationStrategy` and `Users`, and add
`"Configuration": {"Id": "CHANGE_ME_configuration_id", "Revision": "CHANGE_ME_configuration_revision"}`
(the revision that `update-configuration` returns, never 1, which holds the default data). For a customer managed
KMS key: `"EncryptionOptions": {"UseAwsOwnedKey": false, "KmsKeyId": "CHANGE_ME_kms_key_arn"}`.
Link the [CreateBroker API reference](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html)
so the user can check each field.

## 4. Cost estimate

In plan, the report includes the monthly cost before and after. Outside plan, give a cost
estimate only when the user asks; you may offer one. The estimate must be accurate.

**Prices.** None are bundled. When the user expects a cost, download the Region's public offer
file from the [AWS Price List bulk API](https://docs.aws.amazon.com/awsaccountbilling/latest/aboutv2/using-the-aws-price-list-bulk-api-fetching-price-list-files-manually.html) without asking, since it is a read with no
credentials, and say that you are downloading it: `curl -fsS -o <dir>/index.json https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AmazonMQ/current/<region>/index.json`.
`<dir>` is the run's folder when the stage writes files ([SKILL.md](../SKILL.md) rule 9);
otherwise, such as a cost question outside plan, a new temporary directory (`mktemp -d`), never
the user's working directory. If the download fails, give no figure: give the pricing page and
the calculator inputs, as below; make no signed AWS call for prices. For a China Region
(`cn-*`), download nothing and give no figure: those Regions publish CNY prices on another
endpoint, which the script refuses, and the skill does not price them; say so. Prices are USD
list prices; never convert them to another currency.

**Secrets Manager (simple authentication, or an admin kept with OAuth 2.0).** Put
`"secrets_manager": {"new_secrets": <n>}` in `plan-inputs.json`: one for the admin and one per
application user with a `CHANGE_ME_*` password, each only if new (a secret the user already
has costs nothing new; provision.md step 3). An OAuth 2.0 plan that keeps one admin user
(`auth_backends.2 = internal`) keeps that admin's password in its own Secrets Manager secret
too, so count it and price it like the others. In plan, count each as new unless the user has
named an existing secret for it; with several brokers, count every broker's own secrets. Download the Region's offer file the same way,
`curl -fsS -o <dir>/secrets-index.json https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSSecretsManager/current/<region>/index.json`,
and pass it as `--secrets-prices`. Show `cost.secrets` as its own line of the breakdown (new
secrets x the secret-month rate, with its offer file date and URL); if `cost.secrets.computed`
is false, give no figure, and give the [Secrets Manager pricing page](https://aws.amazon.com/secrets-manager/pricing/)
and `cost.secrets.calculator_inputs`. API calls are a separate charge: name it and do not
estimate it unless the user gives a call rate. With OAuth 2.0 only (no `Users`), omit
`secrets_manager`: there is no secrets line. Without Python, take the on-demand USD rate of the offer file's
`Secret` product (unit `Secrets`) with its `publicationDate`, compute new secrets x rate, and
label it; without the file, give no figure and the pricing page link.

**Deterministic path:** run the script with `--prices <dir>/index.json` and use `cost` as-is
(its amounts are strings with two decimals, such as `"739.10"`; quote the digits unchanged, with
the currency on each figure, such as `USD 739.10`):
`cost.target`, `cost.source`, `cost.change`, `cost.formula`, `cost.pricing` (Region, publication
date, offer file URL, hours per month) and `cost.notes`. Show `cost.formula` with each rate
(the broker-hour rate and the storage rate per GB-month, with their units) next to the total. Never quote a figure the script did not
compute, not even one you look up yourself: if `cost.computed` is false (no price file, one it
could not use in `cost.price_file_error`, or a rate in `cost.missing_rates`), give no figure, say why, and give the
[Amazon MQ pricing page](https://aws.amazon.com/amazon-mq/pricing/) and the
[AWS Pricing Calculator](https://calculator.aws/) with `cost.calculator_inputs` (Region,
instance, mode, nodes, GB per node, hours). If `cost.source.computed` is false, give the target
cost only and name the missing source rate. If `cost.m7g_offered_in_region` is false, the
Region's offer file lists no RabbitMQ m7g instance: Amazon MQ for RabbitMQ 4 on m7g is not
offered in that Region, so the sized broker cannot be created there. Say so, do not pass Gate 1
with that Region, and ask the user to choose a Region that offers it.

**Without Python** (say the figures were not computed by the bundled script), follow every
step:

1. **Rates.** Take each on-demand USD `pricePerUnit` from the offer file: the `Broker Instances`
   product whose `regionCode`, `brokerEngine`, `instanceType` and `deploymentOption`
   (`Multi-AZ` for a cluster or an ActiveMQ active/standby broker, `Single-AZ` for a single
   instance) match and whose `cross-regionDataReplication` is `No` (the `Yes` product is the
   ActiveMQ cross-Region data replication add-on, never the broker rate); `instanceType` may
   omit the `mq.` prefix (`m7g.large` for `mq.m7g.large`). For storage, take the
   `Broker Storage` product whose `usagetype` ends in `TimedStorage-RabbitMQ-ByteHrs`
   (ActiveMQ source brokers: `TimedStorage-EBS-ByteHrs` for EBS, `TimedStorage-ByteHrs` for
   EFS), with the file's `publicationDate`. If the file lists no RabbitMQ product with an m7g
   `instanceType`, RabbitMQ 4 on m7g is not offered in that Region: say so as above. Without
   the file, give no figure: give the pricing page and the calculator with the inputs of step 2.
2. **State the formula and every input** before computing:
   `monthly cost = broker-hour rate x hours per month + nodes x storage GB per node x storage rate per GB-month`.
   Inputs: Region, instance type, deployment mode, node count (3 for a cluster, 1 for a
   single instance), hours per month (730; the pricing page examples use 744 for a 31-day
   month, so say which you used), storage GB per node (cluster: the `StorageSize` you set,
   else the instance's default from [assess.md](assess.md) section 7; m7g single instance:
   the fixed 200 GB disk, 1 node), each rate, and the rate's source and date. The cluster
   broker-hour rate already covers all 3 nodes; do not multiply it by 3. Storage **is** billed
   per node, so multiply it by 3 for a cluster.
   Worked example, to show the arithmetic only (rates 0.8201 per broker-hour and 0.10 per GB-month from the us-east-1
   offer file with `publicationDate` 2026-09-11; not a price to quote): an `mq.m7g.large` cluster at its default
   15 GB per node = 0.8201 x 730 = 598.673 (instance) + 3 x 15 x 0.10 = 4.50 (storage)
   = **USD 603.17 per month**.
3. **Compute** with a code-execution or calculator tool when you have one. Otherwise show
   every arithmetic step.
4. **Re-check** the result: recompute it a second way (for example storage and compute
   separately, then add) and confirm both match before you present it.

Either way, **present** the monthly total and each component, rounded to cents only at the
end. Label every cost figure an estimate in the same line ("Estimated monthly cost: about USD
603.17"), and say that it is a USD list price estimate (on-demand) for the Region and offer file date, that data transfer (USD 0.01/GB each
direction for cross-AZ traffic between brokers; none within a RabbitMQ cluster), private
networking (USD 0.01 per GB processed, plus the VPC Lattice resource gateway charge, if the
user sets it up), public IPv4 address charges (a public broker), free-tier credits, taxes and
discounts are excluded, and give the pricing page link. Say that the
pricing examples bill the full per-node volume, and the user should confirm on the pricing
page whether storage is billed on the provisioned volume or on bytes used. For the current
ActiveMQ cost, use the offer file's ActiveMQ rates the same way (EFS: its free GB-month
allowance applies to each source broker). Do not promise credits, discounts or migration incentives; those are for the user's AWS
account team. Do not claim performance differences from prices.

## 5. Snapshot tables (fallback when the live pages cannot be read)

Each table states the date it was checked and its source. Quote both with any figure you take from it, and
follow the stale-snapshot rule in [SKILL.md](../SKILL.md) ("Dated snapshots").

### Default resource limits, RabbitMQ 4.2 on m7g (checked 2026-11-06; verify on the page)

Captured on RabbitMQ 4.2. If the broker will run a newer version (such as 4.3), verify the
limits for that version on the page.

Source: [default resource limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html),
used with the [sizing guidelines](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-sizing-guidelines.html).
Connections and channels are per node; queues, exchanges and virtual hosts are per broker.
Every instance type allows 10 consumers per channel and a 512 KiB maximum message size by
default. `mq.m7g.medium` is recommended for testing only; `mq.m7g.large` or larger for
production.

| Instance | Cluster: connections / node | Cluster: channels / node | Cluster: queues | Cluster: exchanges | Cluster: vhosts | Single: connections | Single: channels | Single: queues | Single: exchanges | Single: vhosts |
|---|---|---|---|---|---|---|---|---|---|---|
| mq.m7g.medium | 100 | 300 | 100 | 100 | 10 | 100 | 500 | 500 | 500 | 10 |
| mq.m7g.large | 500 | 1500 | 1000 | 1000 | 50 | 1500 | 4500 | 1000 | 1000 | 50 |
| mq.m7g.xlarge | 1000 | 3000 | 2000 | 2000 | 100 | 3000 | 9000 | 2000 | 2000 | 100 |
| mq.m7g.2xlarge | 2000 | 6000 | 4000 | 4000 | 150 | 6000 | 18000 | 4000 | 4000 | 150 |
| mq.m7g.4xlarge | 4000 | 12000 | 8000 | 8000 | 200 | 12000 | 36000 | 8000 | 8000 | 200 |
| mq.m7g.8xlarge | 8000 | 24000 | 16000 | 16000 | 250 | 24000 | 72000 | 16000 | 16000 | 250 |
| mq.m7g.12xlarge | 12000 | 36000 | 24000 | 24000 | 300 | 36000 | 108000 | 24000 | 24000 | 300 |
| mq.m7g.16xlarge | 16000 | 48000 | 32000 | 32000 | 350 | 48000 | 144000 | 32000 | 32000 | 350 |

### Maximum resource limits, RabbitMQ 4.2 on m7g (checked 2026-11-06; verify on the page)

Source: [maximum resource limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html).
Each limit can be raised up to these values in the broker configuration. Every instance type
allows up to 1,000 consumers per channel and a 128 MiB (134217728-byte) message.

| Instance | Cluster: connections / node | Cluster: channels / node | Cluster: queues | Cluster: exchanges | Cluster: vhosts | Single: connections | Single: channels | Single: queues | Single: exchanges | Single: vhosts |
|---|---|---|---|---|---|---|---|---|---|---|
| mq.m7g.medium | 300 | 900 | 500 | 500 | 10 | 300 | 900 | 2500 | 12500 | 10 |
| mq.m7g.large | 5000 | 15000 | 10000 | 50000 | 1500 | 5000 | 15000 | 20000 | 100000 | 1500 |
| mq.m7g.xlarge | 10000 | 30000 | 15000 | 75000 | 1500 | 10000 | 30000 | 30000 | 150000 | 1500 |
| mq.m7g.2xlarge | 20000 | 60000 | 20000 | 100000 | 1500 | 20000 | 60000 | 40000 | 200000 | 1500 |
| mq.m7g.4xlarge | 40000 | 120000 | 30000 | 150000 | 1500 | 40000 | 120000 | 60000 | 300000 | 1500 |
| mq.m7g.8xlarge | 80000 | 240000 | 40000 | 200000 | 1500 | 80000 | 240000 | 80000 | 400000 | 1500 |
| mq.m7g.12xlarge | 120000 | 360000 | 50000 | 250000 | 1500 | 120000 | 360000 | 100000 | 500000 | 1500 |
| mq.m7g.16xlarge | 160000 | 480000 | 60000 | 300000 | 1500 | 160000 | 480000 | 120000 | 600000 | 1500 |

### Shovels per node, RabbitMQ 4.2 on m7g (checked 2026-11-06; verify on the page)

Sources: the [default](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html)
and [maximum](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)
resource limits pages; the configuration key is `runtime_parameters.limits.shovel`. Sizing
does not check shovels and `plan-inputs.json` has no shovel field (`size_and_cost.py` refuses
`workload.shovels`); compare the shovels the user recreates during cutover with these by hand.

| Instance | Cluster: default | Cluster: maximum | Single: default | Single: maximum |
|---|---|---|---|---|
| mq.m7g.medium | 10 | 50 | 30 | 150 |
| mq.m7g.large | 30 | 150 | 50 | 250 |
| mq.m7g.xlarge | 60 | 300 | 100 | 500 |
| mq.m7g.2xlarge | 120 | 600 | 200 | 1000 |
| mq.m7g.4xlarge | 240 | 1200 | 400 | 2000 |
| mq.m7g.8xlarge | 480 | 2400 | 800 | 4000 |
| mq.m7g.12xlarge | 720 | 3600 | 1200 | 6000 |
| mq.m7g.16xlarge | 960 | 4800 | 1600 | 8000 |
