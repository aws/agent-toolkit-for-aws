# Reference: where each setting goes on Amazon MQ for RabbitMQ

> Shared reference, loaded by [plan.md](plan.md), [provision.md](provision.md) and
> [validate.md](validate.md). Sources:
> [CreateBroker API](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html) ·
> [Configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html) ·
> [RabbitMQ definitions](https://www.rabbitmq.com/docs/4.3/definitions) ·
> [Amazon MQ for RabbitMQ defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html).

## Contents

1. The four places a setting can go
2. Broker settings (CreateBroker)
3. Broker configuration (allowlisted keys)
4. Broker definitions (definitions.json)
5. Where each ActiveMQ setting goes
6. Amazon MQ pitfalls
7. Remediation doc links

## 1. The four places a setting can go (route every setting to exactly one)

1. **CreateBroker API**: infrastructure (engine version, instance type, deployment mode, one
   admin user or none with OAuth 2.0, VPC and security groups, KMS, logs, maintenance window,
   storage size). Parameters and template: [broker-parameters.md](broker-parameters.md).
2. **Configuration resource**: Cuttlefish `key = value`, from a sanitized allowlist only (the
   general keys in section 3 plus authentication sections and resource limits). Not a free-form
   `rabbitmq.conf`. Applied at creation, or on reboot after a change.
3. **definitions.json**: all topology (vhosts, users, permissions, queues, exchanges,
   bindings, policies), imported after creation through `POST /api/definitions`.
4. **Runtime**: what applications declare themselves (the RabbitMQ JMS client declares its
   queues and exchanges); not a generated artifact.

In customer-facing text, name these places in plain words ("the broker settings", "the broker
configuration", "the queue and exchange definitions"), never by number or as "surfaces".

Target rules (do not carry source infrastructure choices over): the latest engine version
Amazon MQ recommends (4.3, checked 2026-10-13), `mq.m7g.*` only, `CLUSTER_MULTI_AZ` for
production, private, logs on, a maintenance window and tags, sized by the guidelines in
[broker-parameters.md](broker-parameters.md). Never `3.x`, `m5`, `t3.micro`, or a size copied
from the ActiveMQ source.

## 2. Broker settings (CreateBroker)

Fields, defaults and the ActiveMQ-only fields that must never be emitted are in
[broker-parameters.md](broker-parameters.md) section 3. Subnet cardinality: `SINGLE_INSTANCE`
takes exactly 1 subnet. For `CLUSTER_MULTI_AZ` the recommended layout is one subnet per
Availability Zone, up to 3 (3 in a 3-AZ Region, 2 in a 2-AZ Region such as us-west-1), all in
different AZs of one VPC. It is a recommendation, not a hard rule: the CreateBroker API reference
requires only at least one subnet (`subnetIds`) for a private cluster
([CreateBroker](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html))
and sets no upper limit. With fewer subnets, the
client-facing VPC endpoint ENIs sit in fewer Availability Zones than the recommended one subnet
per AZ, up to 3: a private cluster's nodes run in the service account, and the subnets hold
only those ENIs (the reference does not say how the nodes are spread). No AWS page says what a
subnet past one per AZ, up to 3, adds. So the pre-flight's C1 makes another cluster count a
WARN, not a FAIL. Never generate an ActiveMQ active/standby broker's 2-subnet shape for a cluster in a 3-AZ Region; a layout the user chooses that differs from the recommended one is a
C1 WARN that the user decides at Gate 2.
Amazon MQ for RabbitMQ supports configurable storage ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)): `StorageSize` applies only to RabbitMQ 4.2 and later `CLUSTER_MULTI_AZ` on m7g. It is a multiple of 5 GB ([instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html); `storage_step_gb` in the bundled limits asset).

## 3. Broker configuration (allowlisted keys)

General keys, the complete list
([source](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)):

| Key | Default | Range |
|---|---|---|
| `consumer_timeout` | 1800000 ms | 0 (infinite) to 2147483647 |
| `heartbeat` | 60 s | 60 to 3600 |
| `management.restrictions.operator_policy_changes.disabled` | true | bool |
| `quorum_queue.property_equivalence.relaxed_checks_on_redeclaration` | true | bool |
| `secure.management.http.headers.enabled` | true | bool |

**`consumer_timeout`** applies on RabbitMQ 4.3 to quorum queues only; a classic queue never
times out a consumer
([RabbitMQ 4.3](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html)).
When it fires, the message is redelivered, so the work can run twice, and the return does not
count toward the delivery limit. The timeout cancels the consumer of a client that supports
consumer cancel notifications, as the Java and RabbitMQ JMS clients do, and closes the channel with
`PRECONDITION_FAILED` only for other AMQP 0-9-1 clients and for `basic.get` (JMS `receive()`)
([consumers](https://www.rabbitmq.com/docs/4.3/consumers#acknowledgement-timeout),
[rabbit_channel](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L2825-L2837)). A cancelled
JMS `MessageListener` is not subscribed again, so it stops with no error
([MessageListenerConsumer](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/MessageListenerConsumer.java#L117-L120)).
Set it above the longest time a message stays unacknowledged, and alarm on each queue's consumer
count.

Plus dedicated sections, each with its own page under "Configuring a RabbitMQ broker" in the
developer guide: OAuth 2.0, LDAP, HTTP authentication, SSL / mTLS, AMQP client SSL, resource
limits (for example `max_message_size`, up to 128 MiB), and ARN support.

**OAuth 2.0 (recommended authentication where the user has an identity provider):** show this
block as written, with each `CHANGE_ME_*` value exactly as it is (never an example value such as
`rabbitmq`, a `<...>` placeholder of your own or a guessed URL), and tell the user to replace
each with their identity provider's value, or ask for it.

```
auth_backends.1 = oauth2
# add the next line only to keep simple (internal) users as well
# auth_backends.2 = internal
auth_oauth2.jwks_uri = CHANGE_ME_https_jwks_uri
auth_oauth2.issuer = CHANGE_ME_https_issuer
auth_oauth2.resource_server_id = CHANGE_ME_resource_server_id
# management console login, only if wanted: the IdP's public client, with the broker endpoint as a callback URL
# management.oauth_enabled = true
# management.oauth_client_id = CHANGE_ME_public_client_id
# management.oauth_scopes = CHANGE_ME_admin_scope
# with management.oauth_enabled, the console accepts only OAuth 2.0 logins unless the next line is set:
# keep it so the simple-auth admin can still log in to the console as the fallback
# management.oauth_disable_basic_auth = false
```

Amazon MQ for RabbitMQ accepts the RabbitMQ OAuth 2.0 plugin variables except the `cacertfile` keys,
`management.oauth_client_secret`, `management.oauth_resource_servers.*.oauth_client_secret`
and `auth_oauth2.signing_keys.*`; every URL must start with `https://`; tokens must be JWTs
(no opaque tokens or introspection); the IdP's server certificate must not come from a private
CA ([OAuth 2.0 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html),
[tutorial](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-tutorial.html)).
The broker itself fetches the JWKS URI and connects to an LDAP server. A private broker must
reach the JWKS URI from within its VPC, through a VPC endpoint, a NAT gateway or another network configuration
([private brokers](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)).
The LDAP server must be reachable over the public internet ([LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html)).
Amazon MQ private networking, set up on the running broker and applied at a reboot, reaches a
private OAuth 2.0 or LDAP server instead ([private networking](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/private-networking.html)).
Without a path the broker rejects every token, the definitions import's included, so a private
broker keeps one internal admin (`auth_backends.2 = internal`) until a token login works.
The IdP must issue RabbitMQ scopes (`<resource_server_id>.read:<vhost>/<resource>`, and `write`, `configure`,
`tag:administrator`), or its own names mapped with `auth_oauth2.scope_prefix` and `auth_oauth2.scope_aliases.*`.
Scope them to the application's own resources, not `*/*`, for least privilege. When recommending OAuth 2.0, always name the
fallback: simple username and password authentication, with the password in AWS Secrets
Manager. With OAuth 2.0 console login turned on, the console keeps that fallback's
username and password login only with `management.oauth_disable_basic_auth = false`
([basic and OAuth 2.0 login in the management UI](https://www.rabbitmq.com/docs/4.3/management#allow-basic-auth-for-mgt-ui)). Call it that, not a "break-glass" account.

**Queue type and default policies on RabbitMQ 4.** A queue declared without a queue type is a
quorum queue (the default queue type). Policies cannot set a queue type. Amazon MQ for RabbitMQ adds default
broker policies (on clusters, a `max-length` with `overflow: reject-publish`); they set no
dead-letter exchange. Classic mirroring (`ha-mode`, `ha-sync-mode`) does not exist on 4.x.
Operator policy changes are locked unless
`management.restrictions.operator_policy_changes.disabled = false`.

Anything else from a source configuration (listeners, memory watermark, disk free limit,
cluster formation, log levels, `advanced.config`) is "managed by Amazon MQ" in the report;
do not emit it.

## 4. Broker definitions (definitions.json)

```json
{
  "vhosts": [{"name": "/"}],
  "users": [{"name": "orders-app", "password": "CHANGE_ME_orders_app", "tags": []}],
  "permissions": [{"user": "orders-app", "vhost": "/",
                   "configure": "^(orders\\..*|DLQ\\.orders\\..*|jms\\..*)$",
                   "write": "^(orders\\..*|DLQ\\.orders\\..*|jms\\..*)$",
                   "read": "^(orders\\..*|DLQ\\.orders\\..*|jms\\..*)$"}],
  "exchanges": [{"name": "orders.dlx", "vhost": "/", "type": "direct", "durable": true,
                 "auto_delete": false, "internal": false, "arguments": {}}],
  "queues": [{"name": "orders.new", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {}},
             {"name": "DLQ.orders.new", "vhost": "/", "durable": true, "auto_delete": false, "arguments": {}}],
  "bindings": [{"source": "orders.dlx", "vhost": "/", "destination": "DLQ.orders.new",
                "destination_type": "queue", "routing_key": "orders.new", "arguments": {}}],
  "policies": [{"vhost": "/", "name": "orders-dlx", "pattern": "^orders\\.", "apply-to": "queues",
                "priority": 2, "definition": {"dead-letter-exchange": "orders.dlx", "delivery-limit": 6,
                "dead-letter-strategy": "at-least-once", "max-length": 8000000, "overflow": "reject-publish"}}]
}
```

Rules (encoded in `scripts/validate_definitions.py`; run it rather than re-deriving them):

- No `guest` user; no `password_hash` from a source; `CHANGE_ME_*` placeholder passwords; every
  user has permissions scoped to its own resources. With OAuth 2.0 only, application users live
  in the identity provider, so omit `users` and `permissions`.
- Queues: names exactly as the clients use them, `durable: true`, `"arguments": {}`. Put
  dead-lettering, length limits and TTL in policies. A JMS client re-declares queues with its
  own arguments (none by default), so `x-*` arguments it does not send risk a 406
  PRECONDITION_FAILED on re-declare; `x-queue-type: quorum` does not ([client-quirks.md](client-quirks.md)). When asked why the arguments are empty, always say all three: (1) a queue with
  no type is already a quorum queue; (2) the re-declare risk; (3) dead-lettering, length limits
  and TTL belong in policies. Keep `"arguments": {}`; only if the user still wants explicit
  arguments besides `x-queue-type: quorum`, say that the client's queue-declare arguments must then match them. No stream
  queues: Amazon MQ for RabbitMQ does not support streams
  ([version management](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)).
- Every application queue gets a dead-letter policy: quorum queues drop a message after 20
  counted (failed) deliveries unless a dead-letter exchange is set; with it, expired messages are dead-lettered, not dropped. Map ActiveMQ
  `individualDeadLetterStrategy` to a DLQ per queue (`dead-letter-routing-key` or one binding
  per queue).
- **Only one policy applies to a queue** (the highest priority), so a dead-letter policy above
  the Amazon MQ for RabbitMQ default (priority 0 on a single instance, 1 on a cluster:
  [defaults page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html))
  replaces it. Each dead-letter policy therefore copies the `max-length` of the default it
  replaces (that page's row for the instance type and deployment mode; the example is a cluster
  on `mq.m7g.large`), or
  takes one the user chooses. Where that default sets none (a single instance from `mq.m7g.large` up), it adds none, and the queue
  grows until a node's disk or memory alarm blocks publishers (validate.md section 2 item 4).
  Each also sets `overflow: reject-publish` (with a limit, a full queue otherwise drops its oldest
  messages; with none, it never rejects) and `dead-letter-strategy: at-least-once`, which needs
  `reject-publish`: the quorum default, `at-most-once`, loses a message whose dead-lettering
  fails, as into a full DLQ. With at-least-once that message waits in its queue, in memory and
  counted toward `max-length`, until the DLQ confirms it, and may reach the DLQ twice
  ([at-least-once](https://www.rabbitmq.com/docs/4.3/quorum-queues#activating-at-least-once-dead-lettering)).
  The report offers `at-most-once` as the alternative for a queue whose dead-lettered messages
  are only informational. Scope each policy's pattern to the
  application's own queues, with each name's regular expression characters escaped (SKILL.md
  rule 13), and never edit the `AWS-DEFAULT-*` policies.
- No `ha-*` keys; no operator policies.
- **Binding ends** (the one statement of this rule; the stage files point here). A binding whose
  source exchange, destination exchange or destination queue is neither in the file nor a
  built-in exchange makes `POST /api/definitions` return HTTP 400 `resources_missing`
  ([rabbit_db_binding](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_db_binding.erl#L94-L96),
  [rabbit_mgmt_wm_definitions](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbitmq_management/src/rabbit_mgmt_wm_definitions.erl#L355-L358)),
  unless that end already exists on the broker the file is imported into. The import creates
  bindings last and queues every one before it reports the first error, so every other object in the
  file is still created, only routing through that binding is lost, and the broker stays usable
  ([rabbit_definitions](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_definitions.erl#L556-L577),
  [error](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_definitions.erl#L709-L733)). The validator makes each
  such end (a JMS-client exchange included) a WARN that names the binding (source, destination,
  vhost and routing key): `binding source exchange '<x>' (vhost '<v>') is not declared and is not a built-in`, `binding destination exchange '<x>' (vhost '<v>') is not declared in this file` or `binding destination queue '<x>' (vhost '<v>') is not declared in this file`. Each is a Gate 1 decision, with the answer
  recorded in `decisions.md`: declare the exchange or queue in the file, remove the binding, or,
  for a RabbitMQ source, ask for a fresh export; for an import into an existing broker only, the
  user may instead confirm that it exists there with a read-only `GET /api/exchanges/<vhost>/<name>` or `GET /api/queues/<vhost>/<name>` (URL-encode the vhost and the name, `%2F` for `/`). On a broker the skill
  has just created it is never there. A binding from or to an `amq.*` exchange that is not
  built in is a WARN that names the binding as well,
  `is not a built-in exchange, and the import skips every exchange whose name starts with 'amq.'`:
  the import never creates such an exchange
  ([rabbit_definitions](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_definitions.erl#L938-L942)),
  so the binding can never import (HTTP 400 `resources_missing`, only that routing lost). It is a Gate 1 decision
  too: rename the exchange or remove the binding, never "confirm that it exists".
- JMS client exchanges (`jms.durable.queues`, `jms.durable.topic`) are created by the client
  when it first connects, so a file needs to declare one only when a binding in it uses that
  exchange (Binding ends, above). JMS topic subscribers create their own queues.
- The JMS client needs configure, write and read rights on the queues it declares. On its
  `jms.*` exchanges, every JMS user needs configure and read on `jms.durable.queues`, which it
  declares and binds its queues from. Write there only for a user that sends, and rights on
  `jms.durable.topic` only when the inventory has topics (write there only for a publisher).
  The validator warns when a user's write regex is set but misses `jms.durable.queues`; that
  WARN applies if the user sends (a consumer-only user, with an empty write regex, gets none).
- **Translating ActiveMQ access rules.** An `authorizationEntry` grants `read`, `write` and
  `admin` to groups on a destination pattern. RabbitMQ permissions are per user, as three
  regular expressions (configure, write, read) per vhost: `admin` becomes configure, `write`
  becomes write, `read` becomes read. Translate the pattern: `.` becomes `\.`, `*` (one
  segment) becomes `[^.]+`, `>` (the rest) becomes `.*`, and every other regular expression
  character in a name is escaped with `\` (SKILL.md rule 13), anchored with `^...$`. RabbitMQ has no
  groups, so give each application user the union of its groups' rules; say in the report how
  many entries became how many users.

Policy keys that belong in customer policies: `message-ttl`, `expires`, `max-length`,
`max-length-bytes`, `overflow`, `dead-letter-exchange`, `dead-letter-routing-key`,
`dead-letter-strategy`, `delivery-limit`, `queue-leader-locator`, and on 4.3
`delayed-retry-type`, `delayed-retry-min`, `delayed-retry-max`. Delayed retry takes
`delayed-retry-type` `all`, `failed` or `returned`, and `delayed-retry-min` (and optional `delayed-retry-max`) in
milliseconds; the delay is `min(min x delivery count, max)` ([delayed retry](https://www.rabbitmq.com/docs/4.3/quorum-queues#delayed-retry)).
The delivery count grows only on a reject (or a modify that marks the delivery failed), and the
RabbitMQ JMS client's retries leave it as it was ([client-quirks.md](client-quirks.md), Failed
messages come back with no limit). So for a JMS app, `delayed-retry-type` `returned` or
`all` delays each retry by exactly `delayed-retry-min`, `failed` does not delay it at all, and
no type gives a growing (linear or exponential) back-off.

## 5. Where each ActiveMQ setting goes

| Source setting | Destination |
|---|---|
| Deployment mode | Broker settings: ActiveMQ `ACTIVE_STANDBY_MULTI_AZ` -> RabbitMQ `CLUSTER_MULTI_AZ`; `SINGLE_INSTANCE` -> `SINGLE_INSTANCE`. Never downgrade HA |
| Instance type | Broker settings: from the sizing guidelines ([broker-parameters.md](broker-parameters.md)); never mapped size-for-size from the source |
| `destinations` (queues, topics) | Definitions: queues; topics are served by the JMS client's topic exchange and per-subscriber queues |
| `policyEntry` dead-letter strategy | Definitions: dead-letter-exchange policy plus DLQ queues and bindings |
| `policyEntry` `memoryLimit` | nowhere: it throttles producers or pages to disk and never drops stored messages, so no length limit (a `max-length-bytes` policy would drop or reject messages). With `sendFailIfNoSpace` (or `sendFailIfNoSpaceAfterTimeout`) on `systemUsage`, the send fails with an exception (`ResourceAllocationException`) instead of blocking |
| `policyEntry` `expireMessagesPeriod` | managed (an expiry-sweep interval, not a TTL); per-message TTL comes from producers |
| `redeliveryPolicy`, `redeliveryPlugin` | Definitions: `delivery-limit` plus a dead-letter policy; no exponential back-off (4.3 quorum queues' delayed retry gives JMS client retries only a fixed delay, section 4). The broker does not bound the RabbitMQ JMS client's retries; the app does ([client-quirks.md](client-quirks.md), Failed messages come back with no limit) |
| `authorizationPlugin` users and ACLs | Definitions: users (placeholders) and permission regexes, or OAuth 2.0 scopes (configuration) |
| `simpleAuthenticationPlugin`, JAAS | users recreated (definitions) or OAuth 2.0 / LDAP (broker settings + configuration); values never read |
| Virtual topics, composite destinations | Definitions: for a virtual topic, one queue per consumer group under its `Consumer.<group>.VirtualTopic.<name>` name, bound from `jms.durable.topic` (the topic exchange the RabbitMQ JMS client publishes topic messages to) with `VirtualTopic.<name>` as the binding key. Never a fanout or own exchange, which JMS producers do not publish to. A composite queue: each forward-to queue bound from `jms.durable.queues`, the direct exchange JMS queue sends go to, with the composite's name as the binding key (a composite topic: from `jms.durable.topic`). Declare each exchange these bindings come from in the definitions, durable, with the type the client declares (`topic`, `direct`), so the bindings import. A producer declares and binds the composite queue itself ([client-quirks.md](client-quirks.md), queues are re-declared), so it gets every message too, as with `forwardOnly="false"`; `forwardOnly="true"` needs a code change: the producer sends to an AMQP `RMQDestination` (exchange `jms.durable.queues`, routing key the composite's name), which declares nothing ([JMS client source](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQSession.java#L704-L724)). A filtered composite: [assess.md](assess.md) section 6 |
| `transportConnectors` | Broker settings for OpenWire and AMQP (the AMQPS endpoint comes with the broker); STOMP and MQTT are blockers |
| `networkConnectors` | load-balancing mesh -> one cluster, connector dropped (managed); selective store-and-forward -> design decision. Shovel or federation may link the *new RabbitMQ brokers to each other*, never ActiveMQ to RabbitMQ |
| `systemUsage`, `persistenceAdapter`, `sslContext` | managed by Amazon MQ, report only |
| `schedulerSupport` | nowhere on the broker: a fixed delay per queue becomes a per-queue message TTL (`message-ttl` policy) plus dead-letter (a per-message TTL expires only at the queue head, [ttl](https://www.rabbitmq.com/docs/4.3/ttl#message-ttl-applied-retroactively)), with section 4's dead-letter policy keys (at-least-once, so a delayed message whose dead-lettering fails is not dropped); recurring delivery moves to an external scheduler. Never `setDeliveryDelay` (not supported on Amazon MQ for RabbitMQ) |
| Exclusive consumer | queue argument `x-single-active-consumer` declared by the client (the one place a queue argument is needed; [single active consumer](https://www.rabbitmq.com/docs/4.3/consumers#single-active-consumer)) |
| Message groups | gap: consistent-hash exchange ([on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html)) declared with the argument `hash-header` set to `JMSXGroupID` (a fixed routing key sends every message to one shard; [jms-compatibility.md](jms-compatibility.md)), plus a queue per shard, imperfect |
| Large messages | Configuration: `max_message_size`, configurable up to 128 MiB; above 1 MB offer a claim check first ([performance best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html), [assess.md](assess.md) section 7) |
| `consumer_timeout`, `heartbeat` | Configuration (section 3) |

## 6. Amazon MQ pitfalls (check before presenting artifacts)

| Pitfall | What happens | Rule |
|---|---|---|
| `guest` user | not supported on Amazon MQ for RabbitMQ | never generate it |
| Admin password | rejected unless at least 12 characters, at least 4 unique, no `,` `:` `=` | from Secrets Manager; placeholders elsewhere |
| Queue `x-*` arguments | a client re-declaring with other arguments can get 406 PRECONDITION_FAILED | `"arguments": {}`; policies for DLX, limits, TTL |
| No dead-letter policy | poison messages are dropped after 20 counted deliveries (section 5) | DLX policy plus DLQs for every application queue |
| Cluster default `max-length` + `reject-publish` | new messages are rejected at the limit; JMS sync sends get no error | compare peak backlog; recommend publisher confirms |
| Classic mirroring keys | invalid on 4.x | never emit |
| Stream queues | not supported on Amazon MQ for RabbitMQ ([version management](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)) | never emit |
| Subnet count | a single instance with other than 1 subnet fails; a cluster with fewer than one per AZ, up to 3, is accepted, but its client-facing VPC endpoint ENIs sit in fewer AZs than recommended; a cluster with more: no AWS page says what the extra subnets add (C1 WARN: remove subnets down to the recommended count, or keep the layout knowingly) | one per AZ, up to 3, for a cluster; one for a single instance |
| Operator policies | locked by default | do not generate them |
| Engine or instance carried from the source | legacy target | latest recommended 4.x on `mq.m7g.*` |
| `mq.m7g.medium` in production | recommended for testing only | production floor `mq.m7g.large` |
| Default message size 512 KiB | configurable up to 128 MiB; the [performance best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html) recommend under 1 MB | raise `max_message_size` up to 1 MB; above, a claim check first; until raised, larger messages fail and close the channel |
| 10 consumers per channel | a JMS session with more consumers fails | raise the limit or spread consumers over sessions |
| Private broker console | unreachable from outside the VPC | import from inside the VPC, or hand over the command |
| `mq.t3.micro` | deprecated; no new brokers | never recommend it |

## 7. Remediation doc links (cite these in reports)

| Topic | Link |
|---|---|
| Shovel and federation on Amazon MQ (between RabbitMQ brokers only) | [plugins](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html) · [private networking](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/private-networking.html) · [shovel](https://www.rabbitmq.com/docs/4.3/shovel) · [federation](https://www.rabbitmq.com/docs/4.3/federation) |
| Amazon MQ migration guide | [RabbitMQ chapter](https://docs.aws.amazon.com/amazon-mq/latest/migration-guide/rabbitmq-migration-guide.html) |
| Fixed delay workaround (per-queue message TTL plus dead-letter) | [dlx](https://www.rabbitmq.com/docs/4.3/dlx) · [ttl](https://www.rabbitmq.com/docs/4.3/ttl) |
| Poison messages and delivery limit | [quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues) |
| Publisher confirms and acknowledgements | [confirms](https://www.rabbitmq.com/docs/4.3/confirms) · [Amazon MQ message reliability](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-message-reliability.html) |
| Resource limits | [configure resource limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-resource-limits.html) |
| JMS on Amazon MQ for RabbitMQ | [JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html) |
| Amazon MQ for RabbitMQ best practices (SKILL.md rule 12) | [overview](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-rabbitmq.html) · [broker setup: cluster, instance type, quorum queues, connections and channels](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-broker-setup.html) · [message reliability: persistence, confirms, short queues](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-message-reliability.html) · [performance: message size, consumers, prefetch](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html) · [network resilience](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html) · [configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html) · [resource naming: characters in vhost, queue, exchange and policy names](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-resource-naming.html) · [TLS certificate verification: the broker FQDN against `subjectAltName`](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/verify-broker-certificate-rabbitmq.html) |

If a link is more than two months older than today, check that it is still current before
citing it.
