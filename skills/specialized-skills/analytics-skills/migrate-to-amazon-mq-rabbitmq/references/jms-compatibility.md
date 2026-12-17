# Reference: JMS client compatibility on Amazon MQ for RabbitMQ

> Loaded by [assess.md](assess.md) (client code and JMS feature questions) and
> [migrate-clients.md](migrate-clients.md). Sources: the
> [RabbitMQ JMS client documentation](https://rabbitmq.github.io/rabbitmq-jms-client/3.x/stable/htmlsingle/index.html)
> (Limitations section), its [source](https://github.com/rabbitmq/rabbitmq-jms-client), and
> [Amazon MQ JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html).
> Cite them when you classify.

The JMS API is portable, so most application code moves unchanged. Migration risk sits in
two places: provider-specific construction and configuration (the connection layer changes),
and the handful of JMS features that behave differently or have no equivalent. Report the
second precisely, with its verdict contribution from [assess.md](assess.md). Do not warn about
supported features.

Amazon MQ for RabbitMQ states what is not supported (quoted from
[Amazon MQ JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html),
checked 2026-10-19; read the page if you can, since AWS may add support): "Server sessions
APIs", "XA transaction APIs", "JMS selector for JMS Queue destination", the "JMS `NoLocal` subscription attribute", and, of the
JMS 2.0 and 3.1 additions, "`JMSProducer.setDeliveryDelay`". Everything else in JMS 1.1, 2.0 and
3.1 is supported with the RabbitMQ JMS client on Amazon MQ for RabbitMQ 4.

**Which client.** JMS applications reach Amazon MQ for RabbitMQ through a RabbitMQ-compatible
JMS client: the RabbitMQ JMS client (AMQP 0-9-1), or an AMQP 1.0 JMS client such as Qpid JMS.
Feature support differs between them and between versions. When a finding depends on the
client, say which client the statement is about, and if the user has not chosen one, say the
answer depends on that choice.

To detect the namespace in code: `javax.jms` (JMS 1.1 / 2.0) or `jakarta.jms` (Jakarta
Messaging 3.x). Say which one the application uses and match the RabbitMQ JMS client to it: 2.x for `javax.jms`, 3.x for `jakarta.jms`
(Java 11 or later) ([RabbitMQ JMS client](https://github.com/rabbitmq/rabbitmq-jms-client)). ActiveMQ Classic 6.x clients use `jakarta.jms`
([ActiveMQ 6.0.0](https://activemq.apache.org/components/classic/download/classic-06-00-00)).

**Exchange-based designs.** This applies only when the design approved at Gate 1 has
clients address an exchange directly (a topic, headers or consistent-hash exchange with a queue
per consumer group). It does not apply to virtual topics or composite destinations: definitions
map them so that clients keep their destination names ([assess.md](assess.md)). A JMS app
reaches such an exchange with an AMQP-mapped destination,
`RMQDestination(destinationName, amqpExchangeName, amqpRoutingKey, amqpQueueName)`: the exchange
and routing key to send, the name of a queue that already exists (in `definitions.json`) to
consume. It sends only `BytesMessage` and `TextMessage` and does not cover JMS topics
([destination interoperability](https://rabbitmq.github.io/rabbitmq-jms-client/3.x/stable/htmlsingle/index.html#destination-interoperability)).

- A `TextMessage` sent to an AMQP-mapped destination arrives as a `BytesMessage` unless the
  sending application's factory sets `setKeepTextMessageType(true)` (RabbitMQ JMS client 2.5.0
  and later, [RMQConnectionFactory](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQConnectionFactory.java)).
  A consumer that casts it to `TextMessage` throws `ClassCastException`, and an
  `AUTO_ACKNOWLEDGE` listener without `requeueOnMessageListenerException` then loses the
  message ([client-quirks.md](client-quirks.md)). Set it on every application that sends text
  to such a destination, or make the consumers handle `BytesMessage`.
- A consistent-hash exchange (the message-group approximation in [assess.md](assess.md)) must
  hash on the `JMSXGroupID` header: declare it with the argument `hash-header` set to
  `JMSXGroupID`. The client sends JMS properties, `JMSXGroupID` included, as AMQP headers
  ([RMQMessage.java](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQMessage.java)),
  but an `RMQDestination` has one fixed routing key, so hashing on the routing key sends every
  message to one queue. Messages without the header also all go to one queue
  ([consistent hash exchange](https://github.com/rabbitmq/rabbitmq-server/tree/v4.3.6/deps/rabbitmq_consistent_hash_exchange#routing-on-a-header)).

## Contents

1. Supported: migrates cleanly (verdict Yes, do not warn)
2. Yes, with a client change or caveat (does not lower the verdict)
3. Client-dependent: at most Maybe, never No
4. Needs a change or a decision (Maybe)
5. No as-is
6. ActiveMQ-only constructs that the connection-layer change removes

## Supported: migrates cleanly (verdict Yes, do not warn)

- Queues and topics; `createConsumer(destination)`; `receive` / `receiveNoWait`; async
  `setMessageListener` (see the listener-exception setting in
  [client-quirks.md](client-quirks.md)).
- Durable topic subscriptions, including **with a message selector** (with the RabbitMQ JMS
  client, topic selectors are evaluated by the broker's JMS topic exchange).
- Temporary queues and topics (`createTemporaryQueue`, `createTemporaryTopic`), within one broker.
- All message body types (`Text`, `Bytes`, `Map`, `Object`, `Stream`); message properties;
  `JMSReplyTo` and `JMSCorrelationID` request/reply.
- Per-message TTL.
- Both delivery modes, `PERSISTENT` (the JMS default, sent as `delivery_mode` 2) and
  `NON_PERSISTENT` (sent as 1). Non-persistent messaging is a valid choice; never discourage
  it. How each mode is stored on the target is in [assess.md](assess.md) section 7.

## Yes, with a client change or caveat (does not lower the verdict)

- **Wildcard subscriptions.** ActiveMQ `>` (rest of the name) has no RabbitMQ meaning; the
  RabbitMQ topic equivalent is `#`. `*` (one segment) and the `.` separator are the same.
  This is a code change; on its own it does not lower the verdict.
- **Temporary-queue request/reply** works only when requester and replier share a broker, so
  request/reply pairs move together. The replying side needs `declareReplyToDestination=false`
  (see [client-quirks.md](client-quirks.md)).
- **Message priority.** Priorities are accepted. On 4.3 quorum queues, AWS and RabbitMQ
  describe priority differently ([RabbitMQ 4.3 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html),
  [quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues)), so this skill does not settle it.
  If the application relies on priority ordering, say so, link both pages, and plan a
  delivery-order test on the target.
- **`ObjectMessage`.** Supported. The allowlist limits which classes a consumer deserializes
  from a message. Keep the allowlist in code:
  `RMQConnectionFactory.setTrustedPackages(...)`, as [migrate-clients.md](migrate-clients.md)
  step 5 says (security).
- **Durable subscription names.** The client names the subscription queue after the
  subscription name only, not the client ID. Two applications that use the same subscription
  name share one queue; make names unique per logical subscriber.

## Client-dependent: at most Maybe, never No

Queue selectors and `QueueBrowser` are caveats, never a No. With the open-source **RabbitMQ
JMS client** (from its Limitations section, and Amazon MQ for RabbitMQ's own list earlier in this file):

- **Message selectors on queues are not supported** (`createConsumer(queue, selector)`,
  `QueueSession.createReceiver(queue, selector)` with a non-empty selector): creating such a
  consumer fails. Selectors on **topic** subscribers are supported, through the JMS Topic
  Exchange plugin that Amazon MQ for RabbitMQ provides. Keep the two distinct.
- **`QueueBrowser` works but is not a true browse.** The client consumes the messages,
  evaluates selectors on the client, and requeues them when the browser closes. While a browse
  runs, those messages are unavailable to other consumers, and they can be received out of
  order afterwards.

For an AMQP 1.0 client such as **Qpid JMS**, the application gets what AMQP 1.0 on RabbitMQ
supports; RabbitMQ's JMS documentation describes limited built-in support, not a complete list
of what does not work. On classic and quorum queues RabbitMQ drops the selector and no-local
filters a Qpid consumer sends, so queue selectors and `NoLocal` are silently ignored (the
consumer gets every message). RabbitMQ keeps a `jms-selector` filter only on a queue type that
offers the `APACHE.ORG:SELECTOR` capability, which classic and quorum queues do not, and leaves
out of the attach any other filter it cannot parse, such as no-local
([broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqp_session.erl#L3373-L3411));
RabbitMQ documents AMQP filter expressions for streams only ([AMQP 1.0](https://www.rabbitmq.com/docs/4.3/amqp)).
These queues also have no non-destructive browse, so a `QueueBrowser` removes the messages it
browses: Qpid JMS opens a browser link with the `copy` distribution mode and pre-settled
delivery ([Qpid JMS source](https://github.com/apache/qpid-jms/blob/2.11.0/qpid-jms-client/src/main/java/org/apache/qpid/jms/provider/amqp/builders/AmqpConsumerBuilder.java#L219-L221),
[settle mode](https://github.com/apache/qpid-jms/blob/2.11.0/qpid-jms-client/src/main/java/org/apache/qpid/jms/provider/amqp/builders/AmqpConsumerBuilder.java#L122-L126)),
classic and quorum queues offer only `move`
([classic](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_classic_queue.erl#L662),
[quorum](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_quorum_queue.erl#L642)),
RabbitMQ answers such a link with `move` instead of refusing it
([broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqp_session.erl#L3274-L3285)),
and RabbitMQ delivers on a pre-settled link without acknowledgements
([broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqp_session.erl#L1537-L1575)).
Broker-side queue selectors and non-destructive
browsing exist in the commercial Tanzu RabbitMQ JMS queue type, which Amazon MQ for RabbitMQ does not offer.

**Verdict for an AMQP 1.0 JMS client.** This is the one place the verdict is stated; assess
points here. Every application on an AMQP 1.0 JMS client such as Qpid JMS is **Maybe**, whatever
JMS features it uses: AWS documents JMS support for the RabbitMQ JMS client
([JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html)),
a Qpid JMS application gets only what AMQP 1.0 on RabbitMQ supports
([supported protocols](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-supported-protocols.html)),
and AMQP 1.0 on RabbitMQ has no transactions ([AMQP 1.0](https://www.rabbitmq.com/docs/4.3/amqp)).
An application that also uses queue selectors, `NoLocal` or `QueueBrowser` needs code changes
for them (previous paragraph). Recommend testing on the target, or the RabbitMQ JMS client.

Always say, wherever you report a queue selector or `QueueBrowser`, that this behavior is
specific to the RabbitMQ JMS client. With an AMQP 1.0 client such as Qpid JMS, a queue selector
is silently ignored, so a consumer can get another requester's reply, and a `QueueBrowser`
removes the messages it browses (the Qpid JMS paragraph and the verdict above).

Flag every use with its file:line. Ways to resolve it: a queue per selector value (routing by
binding key or a headers exchange) instead of a queue selector, filtering in the consumer, or
accepting the requeue behavior of the browser with the RabbitMQ JMS client (for example for
an admin tool).

## Needs a change or a decision (Maybe)

- **Local transacted sessions** (`createSession(true, ...)`, `commit` / `rollback`). Say:
  "Local transacted sessions are supported but not atomic (no atomicity even on a single
  queue) and much slower; do not rely on them. Re-architect, for example with an idempotent
  consumer or the outbox pattern, and use publisher confirms plus consumer acknowledgements." Confirms need a non-transacted session:
  "A transactional channel cannot be put into confirm mode" ([confirms](https://www.rabbitmq.com/docs/4.3/confirms)).
  RabbitMQ documents AMQP 0-9-1 transactions as closer to batching than ACID: a commit can be
  partially applied, and transactions reduce throughput sharply
  ([semantics](https://www.rabbitmq.com/docs/4.3/semantics),
  [confirms](https://www.rabbitmq.com/docs/4.3/confirms)). The RabbitMQ JMS client's `rollback()`
  requeues the consumed messages at once, with no limit, so never say a rolled-back message is
  lost unless `nackOnRollback` discards it ([client-quirks.md](client-quirks.md), Failed messages
  come back with no limit). A crash or rollback before the commit loses nothing;
  a failure during the commit can leave it partly applied, so consumers must tolerate
  duplicates. The RabbitMQ JMS client says "Local
  transactions do not guarantee atomicity and can result in partial completion". AMQP 1.0 on
  RabbitMQ does not support transactions: RabbitMQ refuses the transaction coordinator
  ("Transactions not supported",
  [rabbit_amqp_session.erl](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqp_session.erl#L3414-L3415)).
  Never call local transactions "unsupported". Flag
  every use; verdict Maybe.
- **Shared non-durable subscriptions** (`createSharedConsumer`, Spring `subscriptionShared=true`
  without `subscriptionDurable`): the RabbitMQ JMS client shares them only among the sessions of
  one connection, so each instance of a scaled-out app receives every message
  ([RMQSession.java](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQSession.java#L1437),
  [RMQConnection.java](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQConnection.java#L75-L76)).
  Use `createSharedDurableConsumer` (one queue named after the subscription, shared across
  connections; unsubscribe it when retired) or a queue. Flag every use; verdict Maybe.
- **`NoLocal`**: Amazon MQ for RabbitMQ lists the attribute as not supported; with the RabbitMQ JMS client
  it is accepted but silently ignored, so a subscriber still receives its own connection's
  messages. Call it out if the application relies on it.
- **`BlobMessage`** (`ActiveMQSession.createBlobMessage`, `jms.blobTransferPolicy.*`): an
  ActiveMQ-only API that sends the payload out of band. It is not JMS, so it does not exist on
  any other provider. Replace it with a claim check: store the payload (for example in Amazon
  S3) and send a reference in a normal message. This is a code change beyond the connection
  layer, so the client migration does not rewrite it.

## No as-is

- **XA / distributed transactions**: `XAConnectionFactory`, `XAConnection`, `XASession`,
  `ActiveMQXAConnectionFactory`. Amazon MQ for RabbitMQ: "XA transaction APIs are not supported."
  Re-architect (outbox, idempotent consumer) first; do not suggest local transactions as the
  replacement, because they are not atomic either.
- **Server sessions / `ConnectionConsumer`**: `createConnectionConsumer`,
  `createDurableConnectionConsumer`, `ServerSessionPool`. Amazon MQ for RabbitMQ: "Server sessions APIs
  are not supported." This affects JCA resource adapters and some application-server MDB
  setups; a standard Spring `DefaultMessageListenerContainer` does not use them.
- **JMS 2.0 delivery delay** (`MessageProducer.setDeliveryDelay`, `JMSProducer.setDeliveryDelay`,
  Spring `JmsTemplate.setDeliveryDelay`) with a delay above 0. Amazon MQ for RabbitMQ: "`JMSProducer.setDeliveryDelay`
  API is not supported." The client needs a delayed-message exchange plugin, and Amazon MQ for RabbitMQ has no
  delayed-message plugin. Remove it first; a per-queue message TTL (`message-ttl` policy) plus
  dead-letter pattern (a fixed delay per queue; on a quorum queue, with at-least-once dead-lettering, [config-surfaces.md](config-surfaces.md) section 4) or an external scheduler can replace it. RabbitMQ 4.3 quorum queues have delayed
  retry (`delayed-retry-*`, [config-surfaces.md](config-surfaces.md) section 4), but it delays
  only redeliveries, not this first delivery, and for the RabbitMQ JMS client's retries it gives
  only a fixed delay (`delayed-retry-type` `returned` or `all`); a growing (linear or
  exponential) back-off has no native equivalent. Never offer `setDeliveryDelay` as an alternative to anything.
- **Advisory topics** (`ActiveMQ.Advisory.*`) the application depends on: no equivalent.

## ActiveMQ-only constructs that the connection-layer change removes

`PooledConnectionFactory` (`activemq-pool`) and a `JmsPoolConnectionFactory` (`pooled-jms`)
that wraps the ActiveMQ factory;
`RedeliveryPolicy` (on RabbitMQ 4.3 and later no broker policy bounds its retries after a
listener exception or a rollback, so its retry bound is a READY-WITH-CHANGES item in
[assess.md](assess.md), see [client-quirks.md](client-quirks.md)); `ActiveMQPrefetchPolicy`
(`channelsQos` replaces it); the `failover:(...)` transport (one cluster endpoint replaces it);
`vm://` embedded brokers. Scheduled-delivery headers (`AMQ_SCHEDULED_*`) and virtual-topic consumer naming
(`Consumer.*.VirtualTopic.*`) are covered by the feature table in [assess.md](assess.md).
