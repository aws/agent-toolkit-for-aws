# Sub-skill: assess (stage 1)

> Loaded from [SKILL.md](../SKILL.md). Uses [jms-compatibility.md](jms-compatibility.md) for
> JMS client features, [client-quirks.md](client-quirks.md) for client-library behavior and
> [best-practices.md](best-practices.md) for the best-practices check in section 8.

**Goal:** tell the user, plainly and early, whether their ActiveMQ workload can move to
Amazon MQ for RabbitMQ: **Yes**, **No** or **Maybe**, with reasons, caveats and next steps, and
a readiness label per application. Read-only: this stage changes nothing anywhere.

## Contents

1. Overview mode
2. Intake (with or without tools)
3. Ask only for missing facts
4. Out of scope first
5. Protocols
6. Broker and JMS features
7. Persistence, storage and message size
8. Warnings every migration gets
9. Verdict rule and per-application readiness
10. Output and hand-off

## 1. Overview mode

When the user asks how migration works, or has no input yet: explain the seven stages in one
line each (assess, plan, provision, migrate clients, validate, cutover, feedback), what the
user decides at each of the four gates, and that the user runs testing and cutover in their own
environment. Then ask what they have: an `activemq.xml`, an Amazon MQ broker ID or ARN, JMS
client code, or a description. For a self-managed RabbitMQ cluster, ask instead for a definitions export, `rabbitmq.conf`, `enabled_plugins`, the node count if the user has not given it, and the client list ([rabbitmq-source.md](rabbitmq-source.md), assess section). Do not run scripts, call AWS or produce findings in this mode.

In addition to the above, if the user asks whether they can move ("could we move to Amazon MQ
for RabbitMQ?") and gives no configuration or code, that is thin input: give no verdict, and
in the same message ask every item in section 3 as written there (read it now). Do not drop
any: the client libraries, the protocols, every feature in item 3 (XA, selectors, scheduled
delivery, message groups and MDBs among them), whether a network of brokers is used and why,
and the current message store size and the largest message size. Then say which answers would
change the verdict. For a self-managed RabbitMQ cluster, ask the questions of the assess section of [rabbitmq-source.md](rabbitmq-source.md) instead.

## 2. Intake (with or without tools)

Check the source first, before you save, parse or classify anything. An ActiveMQ Artemis source (a `broker.xml` with `<core xmlns="urn:activemq:core">`, `org.apache.activemq.artemis` classes, or the user says Artemis) is out of scope (SKILL.md, Scope): say only that, and stop; do not run the parser or assess its features.

Accept whatever the user has, in any combination:

- **A pasted or attached `activemq.xml`** (or an excerpt). Look for `<transportConnectors>`,
  `<networkConnectors>`, `<destinationInterceptors>` (virtual and composite destinations),
  `<destinationPolicy>`, the `schedulerSupport` broker attribute, `<persistenceAdapter>`
  (for example `kahaDB`) and authentication plugins (`simpleAuthenticationPlugin`,
  `jaasAuthenticationPlugin`).
  - **Deterministic path (Python 3.10+ available):** say that you will run the parser on the
    user's file where it is and record the assessment in `decisions.md` in
    `amq-rabbitmq-migration/<source-name>/` (`<dir>`):
    `python3 -I scripts/parse_activemq_xml.py '<file>' -o <dir>/inventory.json`. For pasted XML,
    ask the user to save it to a file and give you its path: pasted text reaches the parser
    only through a command (SKILL.md rule 7). If they decline, replace every password,
    hash, key and token in it with `<redacted>` yourself, then pass that text on standard input
    (`-`). Only the inventory is saved, never the XML, raw or redacted.
    Report counts and flags from `inventory.json` as-is, using the labels in the following table.
    A flag that ends "from a placeholder" means a `${...}` property decides that setting: ask the
    user for its resolved value (the broker's properties file or start-up arguments) in the one
    message of questions, and until it is answered report the feature it may turn on (STOMP,
    MQTT, the scheduler) as Needs discussion, never as absent. A "selector hidden" flag: ask for
    that selector's property names and values (never a secret) before mapping the filtered
    destination.
    When the parser prints a `may_contain_secrets:` line, read `may_contain_secrets` in the
    inventory and tell the user, in one line, which elements and attributes may hold a secret
    (by name, never a value), that the parser hides only obvious secrets, and that a secret in a
    file they share with you is exposed to you: ask them to keep secrets out of shared files and
    to rotate any they shared. A place with `shown: true` was not hidden and may be a secret: never
    repeat or write its value.
    When you give the findings for the source, and only then (after the user's choice when a
    file and the revision were both read), append one `decisions.md` entry
    `Assessed: <source-name>` with only an `Outcome:` line naming the inventory they come from
    and the UTC time, for example `Outcome: inventory-revision.json (2026-11-07T05:30Z)`.
    Exit 2 means the file is unreadable, refused (larger than 5 MiB, or it contains a DOCTYPE
    or ENTITY declaration) or has no `<broker>` element: report the message and, for a refusal,
    ask the user to remove the DTD. `FATAL: this script needs Python 3.10 or later` means the
    No Python path below. Exit 0 with `WARNING: inventory is empty` means the parser found
    no destinations, connectors, policies, features or plugins in the file: say so (clients can
    still create destinations on demand), ask for
    the broker's real `activemq.xml` or the list of destinations clients use, and give no
    verdict from its counts: unless code or a description also shows the workload, the input
    is thin (section 3). Never hand-edit `inventory.json`.
  - **No Python:** read the XML yourself with the same rules, and say the inventory was read
    by hand, not checked by the bundled parser.

  | Parser severity | Label shown to the user |
  |---|---|
  | `mappable` | Maps |
  | `approximate` | Approximated |
  | `managed` | Managed by Amazon MQ |
  | `blocker-discussion` | Needs discussion |
  | `blocker` | Blocker |

- **A plain description** ("Spring Boot apps over OpenWire, 30 queues, durable topic
  subscribers, about 40 GB in the store"). Assess it directly.
- **JMS client code** (pasted, or files in the user's working directory). Classify it with
  [jms-compatibility.md](jms-compatibility.md); record file:line for each finding. Read-only:
  never edit code in this stage.
- **An Amazon MQ for ActiveMQ broker ID or ARN.** The broker's current configuration revision is
  the source, also when the user gives a file as well. An `activemq.xml` in the client
  application's folder or repository is not the broker's configuration unless the user says so
  (it is often an embedded test broker or an old copy): say you found it, with the line
  `Not assessed: <path> (not the broker's configuration)`, do not assess it, and get the
  revision from the broker. If the user says a file is the broker's configuration, still get the
  revision and compare the two inventories: the file's `inventory.json` and the revision's
  `inventory-revision.json` (option 2 below, or for a pasted revision, parsed as pasted XML
  above with `-o <dir>/inventory-revision.json`). If they differ,
  say what differs (destinations, connectors, policies, flags) and ask which one to assess
  before giving findings from either. Offer two ways to get the revision and let the user choose:
  1. **Paste:** the configuration revision XML from the Amazon MQ console, with the broker's
     instance type, deployment mode, storage type and storage used.
  2. **Read it for them (AWS CLI v2, the user's own credentials, read-only
     `mq:DescribeBroker` and `mq:DescribeConfigurationRevision`):** only after the user says
     yes. An ARN ends in `:broker:<name>:<broker-id>`; use the `b-...` segment and the ARN's
     Region. The inventory file is `inventory.json`, or `inventory-revision.json` when the user
     has also given a file they say is the broker's configuration (so that file's
     `inventory.json` stays for the comparison above); use that name in the announcement and in
     place of `inventory.json` in the command below. Say first that you will write
     `broker-metadata.json`, that inventory (the parser's redacted output) and the `decisions.md`
     entry under `amq-rabbitmq-migration/<source-name>/` (SKILL.md rule 1).

     ```bash
     aws mq describe-broker --broker-id <ID> --region <R> \
       --query '{Name:BrokerName,Engine:EngineType,Version:EngineVersion,Instance:HostInstanceType,Mode:DeploymentMode,Storage:StorageType,Replication:DataReplicationMode,Auth:AuthenticationStrategy,Users:Users[].Username,Config:Configurations.Current}' \
       --output json > <dir>/broker-metadata.json
     ```

     Before the second call, check `Engine` in `broker-metadata.json`: if it is not `ACTIVEMQ`
     (compare case-insensitively), stop, because the source is not an ActiveMQ broker. Then:

     ```bash
     ( set -o pipefail
       aws mq describe-configuration-revision --configuration-id <Config.Id> \
         --configuration-revision <Config.Revision> --region <R> \
         --query 'Data' --output text \
       | python3 -I -c 'import sys,base64; sys.stdout.buffer.write(base64.b64decode(sys.stdin.read()))' \
       | python3 -I scripts/parse_activemq_xml.py - -o <dir>/inventory.json )
     ```

     The revision goes from the AWS CLI through the parser in a pipe and is never written to a
     file, raw or redacted; only the parser's inventory is saved. It hides only obvious secrets: an attribute whose name
     holds a secret word (password, pwd, secret, token, credential, cookie, an access, private,
     API, signing or store key, authorization, verifier, assertion) or a secret stem (apiKey,
     account.key, authCode, x-auth, session-id, ticket, jwt, signature, hmac), or ends in `sig`
     or `pw`, the
     value of a property with such a name, and a value that holds a `user:password@` or
     `token@`, a Bearer or Basic credential, a JWT, an `encrypted:` value, a PEM block or a query
     parameter named with one of those words, signature, jwt, bearer, hmac, ticket or a session
     id, or with a secret stem such as apiKey, account.key, authCode or x-auth, or ending in sig
     or pw, or named only key, code, auth, otp, totp, pin or a session id, plain or
     after a dotted part (x.code) (raw or %-decoded once). A name such as
     routing_key, errorCode or needClientAuth is not a secret, so its value shows. Such a URI keeps only its scheme, as in `static:(ssl://<redacted>`.
     Everything else is shown as it is, a secret in base64 or another encoding included. Report it as in the Deterministic path above. A non-zero exit means the
     read or the parse failed, and no inventory is written. If the user needs the XML itself
     later, they paste it or point to a file, and the pasted-file path above applies. This read needs Python 3.10 or later: on an older Python the parser
     prints `FATAL: this script needs Python 3.10 or later` and writes nothing, so use option 1
     and the No Python path. If the CLI is missing or a call fails, fall back to option 1 too.
     Report `Auth`, the broker's authentication strategy. `SIMPLE` means broker users, recreated
     on the target with placeholder passwords. `LDAP` means an LDAP server, which Amazon MQ for
     RabbitMQ can also use ([LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html));
     ask whether it is reachable from the public internet, and if it is not, list it as a Maybe
     item: public exposure over TLS, [private networking](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/private-networking.html)
     or another method. Carry the `Users` names (describe-broker returns no passwords) into plan
     as the application users to recreate.

A self-managed RabbitMQ source (a definitions export, `rabbitmq.conf`, `enabled_plugins`, or a described RabbitMQ cluster) does not stop here. Follow the assess section of [rabbitmq-source.md](rabbitmq-source.md) for its intake, questions, findings and verdict, and give the output in the order of section 10.

If the input is neither an ActiveMQ nor a RabbitMQ configuration or workload (for example a Kafka config), say so and stop.

Never echo a password, password hash, key or token from the input. Write `<redacted>`.

## 3. Ask only for missing facts

Ask, in one short message, only for the facts the input does not show and the verdict needs.
Check the files the user pointed to and the working directory first (SKILL.md, first question),
and do not ask for a fact a file there shows. When a question uses a term the user may not know
(for example a network of brokers, or a node), say in a few words what it means.

1. **Client languages and libraries.** Which applications connect, and with which client
   (Java JMS with the ActiveMQ client, Spring JMS, Qpid JMS, or a non-Java client)?
2. **Protocols clients actually use** (OpenWire, AMQP, STOMP, MQTT, WebSocket). Always ask
   for Amazon MQ for ActiveMQ sources and for `auto` connectors (see section 5).
3. **Features the code depends on**, when no code was given: transacted sessions, XA, queue
   selectors, `QueueBrowser`, advisory topics, scheduled delivery or `setDeliveryDelay`,
   `BlobMessage`, `ConnectionConsumer` / JCA / MDBs in an application server, message groups.
4. **Whether a network of brokers is configured**, and if so what it is for (section 6).
5. **Current message store usage** in GB, and the largest message size.

With a thin input (a sentence or two, no configuration or code), give no verdict, not even a
provisional one ("likely yes"), and ask every item in this list, including the network of
brokers, selectors and MDBs (item 3) and the largest message size. Say which answers would
change the verdict (for example STOMP or MQTT clients, XA, `setDeliveryDelay`).

With a configuration or code (a configuration alone is enough), the input is not thin: always
give the verdict that input supports, on the first line. What you cannot see in it (for example
what the client code does) is not a Maybe item by itself: list it as a question that could change
the verdict, under the verdict.

If the user cannot answer an item or give an input (for example no access to the broker's
configuration), continue and list it under "Could not check": with a configuration or code, give
the verdict the rest of the input supports; on thin input, still give no verdict. Do not ask
again for an item the user said they cannot give, and never ask for the same item a third time.
Do not ask for sizing inputs (connection counts, rates) here; plan asks for them.

## 4. Out of scope first

This section applies to ActiveMQ sources only. For a self-managed RabbitMQ source, AMQP 0-9-1 and AMQP 1.0 clients in any language, and JMS applications already on the RabbitMQ JMS client, are in scope. Follow the assess section of [rabbitmq-source.md](rabbitmq-source.md) instead.

Before any other finding, report clients this skill does not assess:

- **Non-JMS clients**: C++ (CMS), .NET (NMS), PHP, Python, Node.js or generic AMQP client
  libraries. Say they are out of scope for this skill and give no assessment and no rewrite
  offer for them. Continue with the JMS applications, if there are any.
- If **every** client is non-JMS, the answer is "out of scope", not a verdict. Stop there: no
  feature-by-feature review, no statement about which protocols Amazon MQ for RabbitMQ offers
  for those clients, no rewrite offer or code sketch and no broker parameters. Say only that this skill
  covers JMS clients and that the user can ask AWS about other clients.

## 5. Protocols

| Protocol clients use | Verdict contribution | What to say |
|---|---|---|
| OpenWire with the ActiveMQ JMS client | **Yes** | The JMS API code moves; the connection layer changes to a RabbitMQ-compatible JMS client (see [jms-compatibility.md](jms-compatibility.md)) |
| AMQP 0-9-1 through the RabbitMQ JMS client | **Yes** | The usual target client for JMS apps |
| AMQP 1.0 through an AMQP 1.0 JMS client (for example Qpid JMS) | **Maybe** | Give the verdict and reasons from "Verdict for an AMQP 1.0 JMS client" in [jms-compatibility.md](jms-compatibility.md) section 3, which states it for every such application, and the code changes it lists for queue selectors, `NoLocal` and `QueueBrowser` |
| STOMP | **No** | Say: "Amazon MQ for RabbitMQ does not offer STOMP; its documented protocols are AMQP 0-9-1, AMQP 1.0 and JMS. Treat STOMP clients as a blocker, and check the [Amazon MQ release notes](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-release-notes.html) for newly supported features." Make no commitment for AWS and give no date |
| MQTT | **No** | MQTT is not supported on Amazon MQ for RabbitMQ. Give no timeline and promise nothing |
| WebSocket transports (`ws`, `wss`) | Ask which protocol runs over them, then apply that row | |

Amazon MQ for RabbitMQ documents AMQP 0-9-1, AMQP 1.0 and JMS (1.1, 2.0, 3.1) on its
[supported protocols page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-supported-protocols.html).

Two cases where the configuration cannot show what clients use:

- **Amazon MQ for ActiveMQ sources** expose OpenWire, AMQP, STOMP, MQTT and WSS endpoints by
  default, and their configuration has no `<transportConnectors>`. Ask the user which
  protocols their clients use before saying "no STOMP or MQTT", and say why in the same
  sentence: the configuration cannot show it, and STOMP or MQTT clients would make the verdict No.
- An **`auto` transport connector** accepts several protocols on one port. Ask which ones
  clients actually use.

## 6. Broker and JMS features

Report each feature found, with its verdict contribution and a one-line reason. For JMS API
features, use [jms-compatibility.md](jms-compatibility.md).

| Feature | How you know | Verdict contribution |
|---|---|---|
| Queues, topics, durable subscriptions, DLQ policy, request/reply | config or code | **Yes** |
| Virtual topics, composite destinations | `<virtualDestinationInterceptor>`, `<compositeQueue>`, `<compositeTopic>`, `VirtualTopic.*` / `Consumer.*.VirtualTopic.*` names | **Yes**: routing maps to RabbitMQ exchanges and bindings. Definitions create each `Consumer.*.VirtualTopic.*` queue under its own name, so clients keep their destination names, bound from `jms.durable.topic`, the topic exchange the RabbitMQ JMS client publishes JMS topic messages to, with the virtual topic's name as the binding key ([JMS client source](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/DefaultNamingStrategy.java#L8)). Never bind them from a fanout or other exchange of their own: JMS producers never publish to it, so those queues get no messages. A filtered composite destination (a `<compositeQueue>` forward with a selector or filter) maps to a headers exchange, or to a routing key derived from the filtered property; never to a fanout exchange, which copies every message to every queue. |
| Network of brokers used for **load balancing or scale-out** (a mesh where any broker serves any client, often duplex, `conduitSubscriptions`, `networkTTL`) | `<networkConnectors>` plus the user's answer | **Yes**: one Amazon MQ for RabbitMQ cluster (3 nodes) replaces the mesh |
| Network of brokers used for **selective store-and-forward** (routing chosen destinations between sites or regions, `staticallyIncludedDestinations`, `excludedDestinations`, hub-and-spoke) | `<networkConnectors>` plus the user's answer; the parser lists these elements as selective-routing indicators | **Maybe**: needs a design decision (for example separate brokers with application-level forwarding, the user's own app consuming from one RabbitMQ broker and republishing to another, or RabbitMQ federation or shovel between RabbitMQ brokers, never as a bridge from ActiveMQ) |
| Network of brokers, purpose unknown | `<networkConnectors>`, no answer | Ask what it is for. If still unknown, **Maybe**, and say which answer turns it into Yes |
| Cross-region data replication (CRDR) on an Amazon MQ for ActiveMQ source | the user says so, or `broker-metadata.json` `Replication` = `CRDR` | **Maybe**: no equivalent feature; disaster recovery is a separate design |
| Scheduled or delayed delivery | `schedulerSupport="true"`, or `AMQ_SCHEDULED_*` headers in code | **Maybe**: no delayed-message plugin on Amazon MQ for RabbitMQ. A fixed delay per queue can use a per-queue message TTL (`message-ttl` policy) plus dead-letter pattern (a per-message TTL expires only at the queue head, [ttl](https://www.rabbitmq.com/docs/4.3/ttl#message-ttl-applied-retroactively); on a quorum queue, with at-least-once dead-lettering, [config-surfaces.md](config-surfaces.md) section 4). RabbitMQ 4.3 quorum queues have delayed retry (`delayed-retry-*` policy keys, [config-surfaces.md](config-surfaces.md) section 4), but it delays only redeliveries, never a first delivery, and for the RabbitMQ JMS client's retries it gives only a fixed delay (`delayed-retry-type` `returned` or `all`); a growing (linear or exponential) back-off has no native equivalent. Recurring or cron delivery (`AMQ_SCHEDULED_PERIOD`, `REPEAT`, `CRON`) must move to an application-side or external scheduler. JMS 2.0 `setDeliveryDelay` is **not** an alternative: it is not supported on Amazon MQ for RabbitMQ |
| JMS 2.0 delivery delay | `setDeliveryDelay` (or Spring `JmsTemplate.setDeliveryDelay`) with a value above 0 | **No as-is**: "`JMSProducer.setDeliveryDelay` API is not supported" ([Amazon MQ JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html)). Remove it (for example a per-queue message TTL plus dead-letter pattern for a fixed delay, or an external scheduler) first |
| Local transacted sessions | `createSession(true, ...)`, `SESSION_TRANSACTED`, `commit()`, `rollback()`, Spring `sessionTransacted=true`, or a Spring Boot `@JmsListener` app with no JTA transaction manager (Boot's listener container is transacted by default; `spring.jms.listener.session.transacted=false`, Boot 3.2+, turns it off) | **Maybe**: see [jms-compatibility.md](jms-compatibility.md). The application may need to re-architect away from relying on transactions (idempotent consumer, outbox) |
| XA / distributed transactions | `XAConnectionFactory`, `XASession`, JTA with the broker as a resource | **No as-is**: re-architect (outbox or idempotent consumer) before migrating |
| Advisory topics the application depends on | `ActiveMQ.Advisory.*` in code | **No as-is**: no equivalent; the dependency must be removed. Monitoring-only use is a caveat (rebuild it on the management API) |
| `ConnectionConsumer`, `ServerSessionPool`, JCA resource adapter, application-server MDBs that use them | code or deployment descriptors | **No as-is**. A standard Spring `DefaultMessageListenerContainer` is not affected |
| `BlobMessage` (`ActiveMQSession.createBlobMessage`, `blobTransferPolicy`) | code or connection URI | **Maybe**: `BlobMessage` is an ActiveMQ-only API, not JMS, so it cannot run on another provider. Replace it with a claim check (payload in Amazon S3 or another store, a reference in the message) |
| Queue selectors, `QueueBrowser` | `createConsumer(queue, selector)`, `createReceiver(queue, selector)`, `createBrowser` | **Client-dependent caveat: at most Maybe, never No, with the RabbitMQ JMS client.** With an AMQP 1.0 client such as Qpid JMS the behavior differs (a queue selector is ignored, a browse removes messages): Maybe, and the code must change. See [jms-compatibility.md](jms-compatibility.md) |
| Topic selectors, temporary queues, TTL, wildcards | code | **Yes** (wildcard `>` becomes `#`) |
| Message priority the application relies on | `setPriority`, `JMSPriority` | **Yes**, with a caveat: see [jms-compatibility.md](jms-compatibility.md); this skill does not cover every priority detail, so check the [RabbitMQ 4.3 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html) page |
| Exclusive consumers | `consumer.exclusive=true`, or `allConsumersExclusiveByDefault="true"` on a matching `policyEntry` | **Yes**, with a caveat: RabbitMQ's single active consumer gives similar behavior per queue, but it is a queue argument (`x-single-active-consumer`), not a policy, so the queue must be declared with it. It governs subscribed consumers only: an app that polls with `receive()`, as Spring's `DefaultMessageListenerContainer` does, reads with `basic.get`, which a quorum queue with single active consumer refuses ([JMS client source](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQMessageConsumer.java#L570), [broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_fifo.erl#L391-L393)). On a classic queue, `basic.get` ignores single active consumer, so a polling app there is not exclusive at all ([broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqqueue_process.erl#L1328-L1345)). On either queue type, that app is **Maybe** until its consumer subscribes with a `MessageListener` (for example Spring's `SimpleMessageListenerContainer`; [single active consumer](https://www.rabbitmq.com/docs/4.3/consumers#single-active-consumer)) |
| Message groups (`JMSXGroupID`) the application relies on for ordering | code | **Maybe**: only approximations exist (single active consumer per queue, or a consistent-hash exchange that hashes on the `JMSXGroupID` header, with the exchange argument `hash-header` set to `JMSXGroupID`, which Amazon MQ for RabbitMQ offers: [plugins](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html); a fixed routing key sends every message to one shard, see [jms-compatibility.md](jms-compatibility.md)) |
| `NoLocal` the application relies on | code | **Maybe**: see [jms-compatibility.md](jms-compatibility.md) |
| Shared non-durable topic subscriptions | `createSharedConsumer`, Spring `subscriptionShared=true` without `subscriptionDurable` | **Maybe**: see [jms-compatibility.md](jms-compatibility.md) |
| Authentication plugins, `kahaDB`, `sslContext` | config (the parser reports presence only) | Report presence only. Users are recreated on the target; persistence and TLS are managed by Amazon MQ |

## 7. Persistence, storage and message size

- **Non-persistent messages are a valid use case.** Never discourage `NON_PERSISTENT`
  delivery or suggest switching to persistent. Facts to give
  ([JMS `MessageProducer`](https://docs.oracle.com/javaee/7/api/javax/jms/MessageProducer.html),
  [RabbitMQ queues](https://www.rabbitmq.com/docs/4.3/queues),
  [quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues),
  [Amazon MQ RabbitMQ 4](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)):
  - JMS producers default to `PERSISTENT` unless the code sets otherwise; the RabbitMQ JMS
    client sends it as `delivery_mode` 2 (persistent) and `NON_PERSISTENT` as 1 (transient).
  - On Amazon MQ for RabbitMQ 4, a queue declared without a queue type is a quorum queue.
    Quorum queues write every message to disk whatever its delivery mode, so
    `NON_PERSISTENT` does not reduce disk I/O on them.
  - RabbitMQ 4.3 rejects shared transient queues (non-durable and non-exclusive). Exclusive
    queues, which non-durable topic subscriptions and temporary queues use, are still
    supported, as classic (non-replicated) queues.
  - This skill does not settle which queue type to recommend for a transient workload. Say so,
    recommend none, and link [RabbitMQ 4.3 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html) and [quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues).
- **Storage.** Ask how much the current message store uses (for KahaDB, the store size at
  peak backlog, not the disk size). Quorum queues keep a copy on every node, so compare the
  whole store with the disk **per node**. In this stage, do not pick or name an instance type:
  compare only with the largest target (500 GB per node on a cluster, 200 GB on a single
  instance) and say whether the default disk of the smaller sizes is enough. Never say storage
  is not a constraint when the store plus the disk alarm headroom is above the default disk
  per node of the smaller sizes in the table below: always say that quorum queues keep a full
  copy on every node, so the whole store must fit on each node's disk; say which sizes it exceeds, by size name
  (for example "the medium and large sizes"), not as an instance type, and that plan must
  configure `StorageSize` or pick a larger size. This is a note for plan, not a Maybe item,
  while some cluster size can hold the store. Instance choice happens in plan. If you can read web pages, read the current disk sizes on the
  [Amazon MQ for RabbitMQ instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html);
  otherwise use this snapshot (checked 2026-11-06; verify on the page):

  | m7g cluster (RabbitMQ 4.x) | medium | large | xlarge | 2xlarge | 4xlarge | 8xlarge | 12xlarge | 16xlarge |
  |---|---|---|---|---|---|---|---|---|
  | Default disk per node (GB) | 5 | 15 | 25 | 45 | 90 | 175 | 260 | 345 |
  | Max configurable (GB) | 25 | 75 | 125 | 180 | 250 | 400 | 500 | 500 |

  Amazon MQ for RabbitMQ supports configurable storage ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)):
  `StorageSize`, up to the maximum, on RabbitMQ 4.2 and later `CLUSTER_MULTI_AZ` brokers on m7g only (a multiple of 5 GB, as the [instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html) says). m7g single-instance brokers and all m5 brokers have a
  fixed 200 GB disk. If current usage is above what the target can hold, say so plainly and
  add it as a **Maybe**: configure more storage, choose a larger instance, or reduce the
  backlog. Above 497.85 GB per node (the 500 GB maximum less the 2 GiB disk alarm headroom, as
  `size_and_cost.py` computes it), no cluster configuration holds it today, and reducing the backlog is its only path. The verdict
  differs by source: for an ActiveMQ source it is still a Maybe (section 9); for a RabbitMQ
  source it is No as-is, as the rabbitmq-source.md verdict rules say. Also say that RabbitMQ blocks publishers when free disk on a node falls below the
  disk alarm limit (2 GiB on an m7g cluster, 10 GiB on an m7g single instance), so leave
  headroom.
- **Message size.** The maximum message size on Amazon MQ for RabbitMQ is configurable:
  `max_message_size` in the broker configuration, 512 KiB (524288 bytes) by default on every m7g
  size, up to **128 MiB**
  ([default limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html),
  [maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)).
  The [performance best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html) recommend keeping messages under 1 MB and describe the claim check pattern
  (payload in Amazon S3, a reference in the message) for large messages; they do not suggest
  raising the limit (its "128 MB by default" is upstream RabbitMQ 3.13; the Amazon MQ for
  RabbitMQ default is 512 KiB, as above). Messages between 512 KiB and 1 MB are a **Maybe**: raise `max_message_size`. Messages
  between 1 MB and 128 MiB are a **Maybe**: recommend the claim check; a raised limit also
  works, and the page warns large messages can trigger memory alarms. Messages above 128 MiB
  are **No as-is**: they need a claim check. Until the limit is raised, a larger message fails with
  `PRECONDITION_FAILED - message size ... is larger than configured max size` and closes the
  session's channel. For AMQP 0-9-1 clients, the RabbitMQ JMS client among them, the broker
  checks the limit against the message body only, not its properties or headers
  ([size check](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L992-L1007), [body size](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit_common/src/rabbit_writer.erl#L367)).
  The body is the payload as the client encodes it, which can differ from the size the
  application measures, so set the claim-check threshold below `max_message_size` with a margin,
  and check that every producer that can send a large payload sends the S3 reference instead.

## 8. Warnings every migration gets

Give these with every Yes or Maybe, briefly, as "settings to plan for". They are behavior
differences of the RabbitMQ JMS client and RabbitMQ 4 defaults, not blockers. The exact
settings are in [client-quirks.md](client-quirks.md).

1. **A listener exception loses the message when the listener is not transacted.** With an asynchronous
   `MessageListener` in `AUTO_ACKNOWLEDGE`, the RabbitMQ JMS client acknowledges before
   calling `onMessage`, so a `RuntimeException` drops the message instead of redelivering
   it. Set `requeueOnMessageListenerException=true` in code; a listener that throws is then cancelled, so catch exceptions in `onMessage`. Spring's
   `DefaultMessageListenerContainer` polls with `receive()` instead, so its session mode decides
   ([client-quirks.md](client-quirks.md)): with its default local transaction
   (`sessionTransacted=true`, or a `@JmsListener` on the Spring Boot defaults) an exception rolls the
   session back and the message is redelivered, so do not tell that user their listener loses the
   message. State the loss only for a listener you have seen is not transacted; otherwise give this
   warning as the condition ("if a listener runs non-transacted in `AUTO_ACKNOWLEDGE`").
2. **Synchronous `send()` does not wait for the broker.** The client uses publisher confirms
   only for JMS 2.0 asynchronous sends with a `CompletionListener`, so a successful `send()`
   no longer proves the message was stored. Data that must not be lost needs async sends with
   a `CompletionListener` (publisher confirms).
3. **No dead-letter queue by default.** On quorum queues a message is dropped after 20 counted
   deliveries unless a dead-letter exchange is set by policy. RabbitMQ 4.3 does not count the
   RabbitMQ JMS client's retries after a listener exception or a rollback, so the app bounds them
   ([client-quirks.md](client-quirks.md), Failed messages come back with no limit).
4. **Cluster queues reject new messages at the default length limit.** Amazon MQ for RabbitMQ cluster
   defaults set a `max-length` (for example 8,000,000 messages on `mq.m7g.large` and 500,000 on
   `mq.m7g.medium`, checked 2026-10-19; AWS sizes these for an average message of 5 kB; check the
   [defaults page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html))
   with `overflow: reject-publish`; without publisher confirms, producers get no error. Compare
   the peak backlog per queue with it. The plan's dead-letter policies replace this default for
   their queues and carry its limit themselves ([config-surfaces.md](config-surfaces.md) section 4).
5. **Prefetch is unbounded by default** (quorum queues cap it at 2,000); ActiveMQ prefetch
   settings are ignored. Set `channelsQos`.

**Best practices.** With every Yes or Maybe, also read [best-practices.md](best-practices.md)
and check the workload against the Amazon MQ for RabbitMQ best practices. List each practice
the input shows unmet, one line each with its link, as that file says; never list one the input
cannot show.

## 9. Verdict rule and per-application readiness

Whenever the user gave a configuration or code, the answer starts with the verdict line (thin input, sections 1 and 3, is the only case without one).
A Maybe verdict line keeps the label first and adds its condition, naming the item that decides
it: `Verdict: Maybe: yes, if <decision or change>` or `Verdict: Maybe: no, unless <change>`
(with several open items, name the main one and say how many more follow).

For a self-managed RabbitMQ source, use the verdict rules in the assess section of [rabbitmq-source.md](rabbitmq-source.md) instead.

Apply in this order:

1. **Out of scope**: every client is non-JMS. Say so: the verdict line says Out of scope, with no Yes, No or Maybe.
2. **No**: the workload depends on something with no path on Amazon MQ for RabbitMQ: MQTT,
   STOMP, XA, `setDeliveryDelay`, advisory-topic dependence, `ConnectionConsumer` / JCA,
   messages above 128 MiB. Say "No as-is" and what
   would have to change for the answer to become Maybe. For STOMP or MQTT clients that cannot
   change, always offer keeping the STOMP and MQTT clients on a broker that offers those
   protocols, such as Amazon MQ for ActiveMQ, and moving only the JMS applications.
3. **Maybe**: a path exists but needs a change or a decision: local transactions, selective
   store-and-forward, network purpose unknown, scheduled delivery, CRDR, `BlobMessage`, queue
   selectors or `QueueBrowser` depending on the client, an AMQP 1.0 JMS client such as Qpid
   JMS, an LDAP server not reachable from the public internet, message groups, an exclusive consumer that polls with `receive()`, `NoLocal`, a retry bound
   the application configures (a `RedeliveryPolicy` set in code or as a bean,
   `jms.redeliveryPolicy.*` options on the connection URI, or a `redeliveryPlugin` in the
   broker configuration), store usage above the target's storage (above 497.85 GB per node, the only path is a smaller backlog, section 7), messages between 512 KiB and
   128 MiB. A consumer that can fail a message (a listener exception, a rollback) but configures
   no retry bound gets section 8 warning 3 as a caveat, not a Maybe item.
4. **Yes**: everything else, including plain JMS queues and topics, virtual and composite
   destinations, a load-balancing network of brokers, non-persistent messaging and topic
   selectors.

A **Maybe** always lists each open item and the answer or change that resolves it. When the
user resolves every Maybe item, the verdict becomes Yes. When a later answer, file or decision
changes a fact, re-derive every readiness label and the verdict from this section, and say what changed.

**Per application** (when code or a per-application description is given), also give a
readiness label, and the overall verdict is the worst of them. It covers only the applications assessed
(say so): under "Could not check", name each destination in the configuration that no assessed application
uses and each other producer or consumer the user mentions, and ask which application uses it:

| Readiness | Means | Verdict |
|---|---|---|
| `READY` | only connection-layer changes (factory, endpoint, pooling, ActiveMQ-only setters) | Yes |
| `READY-WITH-CHANGES` | Maybe items the user must decide or change in code (each listed with its fix), including a configured retry bound (a `RedeliveryPolicy` in any of the forms above, or a `redeliveryPlugin`): on RabbitMQ 4.3 and later a delivery limit and a dead-letter exchange do not bound those retries, so the application bounds them itself (section 8, warning 3) | Maybe until the user resolves every item, then Yes. Each decision is a `Blocker decision` entry in `decisions.md`, and the label stays so the code change is not lost |
| `BLOCKED` | a No-as-is item the application depends on | No |

When you list a configured retry bound, give the reason in the same sentence: on RabbitMQ 4.3 and later a delivery limit and a dead-letter exchange do not bound those retries, so the application must bound them itself.

## 10. Output and hand-off

In chat by default. Write `assessment.md` in `amq-rabbitmq-migration/<source-name>/` only if
the user asks or continues to plan (rule 9 in SKILL.md).

1. **Verdict**: Yes, No, Maybe or Out of scope, in one sentence; a Maybe with its condition
   (section 9).
2. **Out of scope / blockers** (first, if any).
3. **Inventory** (when an `activemq.xml` was given): counts and flags under the five labels,
   only for features the configuration or code uses; say whether the bundled parser produced
   them or they were read by hand, without its internals (exit codes or JSON keys).
   List every flag the parser reports under its label, the **Managed by Amazon MQ** and **Needs
   discussion** ones included, each with the parser's own detail sentence (what it maps to on the
   target and what changes), not a summary such as "managed resource controls". For example, a
   `policyEntry` `memoryLimit` maps to no length limit on the target, and with `sendFailIfNoSpace`
   on `systemUsage` a send on the source fails with `ResourceAllocationException` instead of
   blocking ([config-surfaces.md](config-surfaces.md) section 5).
4. **Reasons**: a table of what moves as is, what changes and what is blocked, one row per
   finding with its verdict contribution and one-line reason; cite each file by its path from
   the working directory with a line, never a bare file name or "throughout".
5. **Per-application readiness** (when applications are known).
6. **Caveats**: client changes, the section 8 warnings, the unmet best practices (section 8)
   and behavior differences to plan for. With every Yes or Maybe, one line that the new broker
   needs its own CloudWatch memory and disk alarms, with the
   [network resilience and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)
   link ([best-practices.md](best-practices.md)).
7. **Could not check**: facts missing from the input, and what the user can check. List the
   features the scan did not find (next paragraph).
8. **Files**: each file you wrote, with its path from the working directory, or "I wrote no
   files".
9. **Next steps**, always last: what to resolve; then, if the verdict is Yes (or Maybe with every item
   resolved), offer: "I can continue to the plan: the broker definitions, the CreateBroker
   parameters with placeholders, a sizing recommendation and a cost estimate, in a migration
   report for you to approve. Would you like that?" With Maybe items open, end with the same
   offer for once they are decided, and say the report is approved at Gate 1 before any broker
   is created. With a No, say the plan waits until the blocker is removed.

**Features the scan did not find.** Never report a feature as not used or not needed only
because the scan found no use of it. When the verdict or the plan depends on a feature being
unused (for example XA, `QueueBrowser` or advisory topics), say what you searched (the files, the
configuration and the patterns, such as `createBrowser` or `XAConnectionFactory`) and that you
found none, and ask the user to confirm that the feature is unused before plan relies on that.
Ask about all of them in one question. Until the user confirms, plan treats the feature as
possibly used and carries it as an open item into the migration report for Gate 1. The verdict
on the first line still follows from the input you have (section 3).

Never name an instance type in the assessment itself, and never volunteer a cost estimate
here; plan does both.
