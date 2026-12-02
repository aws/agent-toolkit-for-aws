# Reference: RabbitMQ JMS client behavior on Amazon MQ for RabbitMQ

> Loaded by [assess.md](assess.md), [migrate-clients.md](migrate-clients.md) and
> [validate.md](validate.md). Mention an item when the user's code or stack matches it. These
> are behaviors to plan around, not blockers, except the `setTrustedPackages` row and the TLS rule
> under Connection layer, which every migrated factory must meet (the TLS rule lists the ways to
> meet it). Setter names are from `RMQConnectionFactory`
> in the [RabbitMQ JMS client](https://github.com/rabbitmq/rabbitmq-jms-client); defaults are
> from its [documentation](https://rabbitmq.github.io/rabbitmq-jms-client/3.x/stable/htmlsingle/index.html#defining-the-jms-connection-factory).

## Settings every migration should set on `RMQConnectionFactory`

| Setting | Default | Why it matters | What to set |
|---|---|---|---|
| `setRequeueOnMessageListenerException(boolean)` | `false` | For a `MessageListener` set on a consumer: with the default, the client acknowledges a message **before** calling `onMessage`, so a `RuntimeException` in an `AUTO_ACKNOWLEDGE` listener loses the message (ActiveMQ redelivers it, then sends it to the DLQ). With `true`, that exception requeues the message and cancels the consumer, which gets nothing more, with no error to the app, until the app sets the listener again or restarts the connection ([MessageListenerConsumer](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/MessageListenerConsumer.java#L151-L155)), so a poison message stops each listener it reaches | `true`, set in code: a JNDI `RMQObjectFactory` resource ignores the attribute ([RMQObjectFactory](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQObjectFactory.java#L196-L230)), so set it where the code casts the looked-up factory ([migrate-clients.md](migrate-clients.md) step 5). Also catch exceptions inside `onMessage` (handle the message or dead-letter it there) and alarm on each queue's consumer count; a rollback inside `onMessage` stops the listener too (below) |
| `setChannelsQos(int)` | `-1` (no prefetch limit) | One consumer can hoard messages, and the broker and that consumer hold every unacknowledged one in memory (quorum queues cap prefetch at 2,000); ActiveMQ `jms.prefetchPolicy.*` and `consumer.prefetchSize` become no-ops | a bounded prefetch, for example the old ActiveMQ value or 10-300 |
| `setOnMessageTimeoutMs(int)` | 2000 ms | A `MessageListener` that runs longer is interrupted and its session's channel closes | above the longest `onMessage` processing time |
| `setDeclareReplyToDestination(boolean)` | `true` | A request/reply server re-declaring the requester's temporary reply queue fails | `false` on the replying side |
| `setTrustedPackages(List<String>)` | `*` (every package) | Every class the client deserializes from a received message is checked against this list, in every application: an `ObjectMessage` body, and the destination and reply-to, which each message carries as serialized `com.rabbitmq.jms` objects. With the default, anyone who can publish can send a serialized gadget; a list without `com.rabbitmq.jms` fails every receive | `com.rabbitmq.jms` and `java.lang` (plus `java.util` when a destination carries queue-declare arguments or the producer cannot be seen), plus the application's `ObjectMessage` packages ([migrate-clients.md](migrate-clients.md) step 5) |

`com.rabbitmq.jms.TrustedPackagesPrefixes` (a JVM system property) only sets the default for
that list, and itself defaults to `*`. `*` trusts every package only as the list's sole entry; an
entry that is an empty string also trusts every package; and a prefix matches as plain text
(`com.acme` also matches `com.acmeevil`). Set the list on the factory with
`setTrustedPackages(List<String>)`, as [migrate-clients.md](migrate-clients.md) step 5 says,
rather than relying on the property; only a JNDI factory with no code to set it falls back to
the property (step 5).

## Publishing and acknowledgement semantics

- **Synchronous `send()` is not broker-acknowledged.** ActiveMQ blocks a persistent
  non-transacted send until the broker has stored the message. The RabbitMQ JMS client uses
  publisher confirms only for JMS 2.0 asynchronous sends (`send(message, CompletionListener)`),
  so a plain `send()` returns before the broker has the message. For at-least-once delivery,
  use async sends with a `CompletionListener`, or accept the risk explicitly. Without confirms,
  a message rejected at a queue length limit or lost during a node failover produces no error.
- **Failed messages come back with no limit.** A rollback or `Session.recover()` (`basic.recover`)
  and a listener exception with `requeueOnMessageListenerException` (`basic.nack`) requeue the
  message at once, with no back-off, and RabbitMQ 4.3 and later count neither toward a quorum
  queue's `delivery-limit`
  ([nack](https://www.rabbitmq.com/docs/4.3/nack#reject-vs-nack),
  [poison message handling](https://www.rabbitmq.com/docs/4.3/quorum-queues#poison-message-handling),
  [basic.nack](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L1249-L1258), [basic.recover](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L1494-L1525)),
  so a delivery-limit and dead-letter policy never stop a message that keeps failing. A listener
  with that flag stops at its first failure: after an exception (table above), and after a
  `session.rollback()` in `onMessage`, where the client then acks the message's already-requeued
  delivery tag, so the broker closes the session's channel (`PRECONDITION_FAILED`, unknown delivery tag:
  [MessageListenerConsumer](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/MessageListenerConsumer.java#L136-L170),
  [RMQSession](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQSession.java#L503-L519),
  [rabbit_channel.erl](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L2021)).
  To bound retries, the application counts attempts and moves the message to a dead-letter queue itself, or rolls back
  a transacted session whose factory sets `nackOnRollback`, which rejects the message without
  requeue at its first rollback: the queue's dead-letter exchange gets it, or, if the queue has
  none, it is discarded. `nackOnRollback` acts only on messages read with `receive()` (Spring's
  `DefaultMessageListenerContainer` included) or by a listener without
  `requeueOnMessageListenerException`; from rabbitmq-jms 2.12.0 and 3.5.0, a flagged listener never
  registers its message for the reject, so its rollback requeues it.
  Delayed retry gives these returns only a fixed delay ([config-surfaces.md](config-surfaces.md) section 4).
- **Consumer acknowledgement timeout.** A consumer that holds a message unacknowledged longer
  than `consumer_timeout` (30 minutes by default) loses it to redelivery, so the work can run
  twice, and a `MessageListener` stops ([config-surfaces.md](config-surfaces.md) section 3).
  Long batch-style `CLIENT_ACKNOWLEDGE` consumers need it raised.

## Connection layer

- **`setUri` throws a checked `JMSException`**, unlike the ActiveMQ factory constructor.
  Construct the factory inside the `try` that handles `JMSException`.
- **TLS must verify the broker.** Keep the `amqps://` URI (or `setHost`, `setPort(5671)` and TLS),
  and on the factory set `useDefaultSslContext(true)` (or `setUseDefaultSslContext(true)`, or
  `useSslProtocol(SSLContext)` with a context initialised from a trust store) and the recipe's
  `setAmqpConnectionFactoryPostProcessor(cf -> cf.enableHostnameVerification())`. The factory
  keeps only the last post-processor set, so enable it in the last one.
  `setHostnameVerification(true)` alone is not enough: from rabbitmq-jms 2.14.0 and 3.7.0 it no
  longer enables the check, and leaves it to amqp-client 5.33.0 or later, which Spring Boot's
  managed version can hold lower
  ([RMQConnectionFactory 2.16.1](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v2.16.1/src/main/java/com/rabbitmq/jms/admin/RMQConnectionFactory.java#L563-L568),
  [3.9.1](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQConnectionFactory.java#L537-L542),
  [amqp-client 5.33.0](https://github.com/rabbitmq/rabbitmq-java-client/blob/v5.33.0/src/main/java/com/rabbitmq/client/ConnectionFactory.java#L904-L908)).
  Never write the no-argument `useSslProtocol()`, `useSslProtocol(String)`,
  `useTlsWithNoVerification`, `setHostnameVerification(false)` or a `TrustManager` that accepts
  every certificate. Below amqp-client 5.33.0 the no-argument and `String` forms, like an
  `amqps://` URI alone, trust every certificate and check no hostname; `useTlsWithNoVerification`
  and a trust-all `TrustManager` never verify. Anyone on the network path can then pose as the
  broker and read the password
  ([RMQConnectionFactory 3.9.1](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQConnectionFactory.java#L515-L535),
  [amqp-client 5.25.0](https://github.com/rabbitmq/rabbitmq-java-client/blob/v5.25.0/src/main/java/com/rabbitmq/client/ConnectionFactory.java#L774-L800),
  [TLS in the Java client](https://www.rabbitmq.com/docs/4.3/ssl#java-client-connecting)).
  To check, search code and resource files (Java, Kotlin, Groovy, XML, `*.properties`, `*.yml`,
  `*.yaml`), ignoring case, for `RMQConnectionFactory`, `useSslProtocol(`, `DefaultSslContext`,
  `HostnameVerifi`, `useTlsWithNoVerification`, `TrustManager`, `checkServerTrusted`,
  `TrustEverything`, `AmqpConnectionFactoryPostProcessor`, `RMQObjectFactory`, `lookup(`,
  `@Resource`, `JndiObjectFactoryBean`, `jndi-lookup`, `jndi-name` and `JmsXA`, and read each hit: every factory sets both TLS settings, every `useSslProtocol(` argument is an `SSLContext`
  built from a trust store, not a `String` (`SSLContext.getDefault()` counts), and each enables
  hostname verification in the last post-processor set. A factory the code looks up by JNDI counts as a
  JNDI factory, also when its resource is defined outside the repository. If an application uses JMS and
  these searches find none of its factories, report its TLS check as not checked, an open item
  that blocks cutover; the smoke-test class is not one of its factories. A factory defined
  through JNDI (`RMQObjectFactory`, for example a Tomcat `<Resource>`) always uses the no-argument
  form and has no hostname setting
  ([RMQObjectFactory 2.16.1](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v2.16.1/src/main/java/com/rabbitmq/jms/admin/RMQObjectFactory.java#L216-L218),
  [3.9.1](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQObjectFactory.java#L217-L219)):
  build it in code instead; or cast each looked-up factory to `RMQConnectionFactory` and call
  `useDefaultSslContext(true)` and the recipe's post-processor on it before its first
  connection, where [migrate-clients.md](migrate-clients.md) step 5 sets its allowlist; or pin a `rabbitmq-jms` that brings amqp-client 5.33.0 or later (2.14.0
  or later, or 3.7.0 or later; [rabbitmq-source.md](rabbitmq-source.md) section 2.8) and confirm the amqp-client it loads at run time is 5.33.0 or later. That means every amqp-client jar the
  factory can load: the one the application bundles (confirm the build resolves amqp-client 5.33.0
  or later; a direct `amqp-client` pin or Spring Boot's managed version can hold it lower), and
  any in the application server's own `lib` directory, which the build does not see. When you cannot see such a jar, for example because the resource is defined outside the repository, treat it as
  below 5.33.0 unless the user confirms the version. An application that casts a factory the
  server defines must use the server's `rabbitmq-jms`, not bundle its own (Maven `provided`,
  Gradle `compileOnly`), or the cast fails; on a resource several applications share, the cast
  settings replace another application's (its post-processor included) and apply to every
  connection opened after them, so its allowlist must hold every sharing application's packages. If none of these holds, that factory trusts every certificate: report it as an open
  item that blocks cutover ([migrate-clients.md](migrate-clients.md) section 5). A JMS app that moves from a self-managed
  RabbitMQ source follows [rabbitmq-source.md](rabbitmq-source.md) section 2.8, and this paragraph and its searches for a JNDI factory.
- **One endpoint, no `failover:`.** A cluster is reached through a single endpoint. Recovery
  after a node failure is the client's reconnect logic; sends can throw while it reconnects.
  Keep the application's existing reconnect or retry handling, and test it with a node
  restart.
- **No JMS-level connection pool.** `connection.close()` really closes. Applications that
  opened a connection per message relied on the ActiveMQ pool, and now churn connections.
  Reuse long-lived connections (next item) and create sessions from them. If pooling is
  genuinely needed, `org.messaginghub:pooled-jms` or Spring `CachingConnectionFactory` can
  wrap `RMQConnectionFactory`.
- **Connection and channel practice:** long-lived connections, one for publishing and one for consuming per process
  (AWS recommends one per process; the next item is why publishing gets its own), and a session (channel) per thread
  ([broker setup](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-broker-setup.html)),
  and a bounded prefetch ([performance](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html)).
- **Separate connections for producing and consuming.** A memory or disk alarm blocks
  publishing connections; a consumer that shares a connection with a publisher stalls too.
  A Spring `CachingConnectionFactory` hands every caller one shared connection, so producers
  and consumers that use the same one share a connection; give each side its own factory.
  Exception: a local transaction that consumes and publishes spans one session, so that work stays
  on one session and connection.
- **Queues are re-declared** on every `createQueue` / `createProducer` / `createConsumer`. By
  default the client declares them with no arguments, so a broker queue declared with `x-*`
  arguments the client does not send (dead-lettering, length limits, TTL) risks a 406
  PRECONDITION_FAILED on re-declare. A declare with no `x-queue-type` gets the default type, quorum,
  before the broker compares, so it matches a quorum queue and fails against a `classic` one.
  `quorum_queue.property_equivalence.relaxed_checks_on_redeclaration`, true by default on Amazon MQ
  for RabbitMQ ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)),
  only covers an explicit `classic` declare against a quorum queue, and still compares its
  dead-letter, length, TTL and expiry arguments ([quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues#relaxed-property-equivalence),
  [rabbit_amqqueue.erl](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqqueue.erl#L709-L782)). Either keep queue arguments empty
  and use policies, or give each destination the broker's arguments in its `RMQDestination`
  constructor or JNDI `queueDeclareArguments`; the factory has no such setter.
- **Wildcards:** ActiveMQ `>` becomes RabbitMQ `#`.
- **Temporary queues** live on one broker and are classic, non-replicated queues, so
  request/reply pairs must move together.
- **Consumers per session.** A JMS session maps to one AMQP channel, and Amazon MQ for RabbitMQ allows 10
  consumers per channel by default; a session with more consumers fails until the limit is
  raised.
- **Spring `DefaultMessageListenerContainer`** (behind `@JmsListener`) works with `RMQConnectionFactory`.
  It polls with `receive()`, which the client serves with `basic.get`
  ([JMS client source](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQMessageConsumer.java#L570)), so `requeueOnMessageListenerException` and the
  `onMessage` timeout do not act on it. Single active consumer does not make it exclusive either: a
  quorum queue with single active consumer refuses `basic.get`
  ([broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_fifo.erl#L391-L393)),
  and a classic queue serves `basic.get` to any caller
  ([classic queue source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqqueue_process.erl#L1328-L1345)).
  An exclusive-consumer queue needs a consumer that subscribes with a `MessageListener` (see
  Exclusive consumers in [assess.md](assess.md)). A listener exception follows
  the container's session mode: Spring Boot's default factory is transacted, so the session rolls
  back and the message comes back ([Spring Boot JMS](https://docs.spring.io/spring-boot/reference/messaging/jms.html)); in `AUTO_ACKNOWLEDGE` without a
  transaction the container acknowledges before the listener runs, and the message is lost
  ([listener container modes](https://docs.spring.io/spring-framework/docs/current/javadoc-api/org/springframework/jms/listener/AbstractMessageListenerContainer.html)). Avoid
  `CACHE_NONE` with high message rates, because it reopens connections per receive.
- **Authentication.** `RMQConnectionFactory` has no OAuth 2.0 setting. With OAuth 2.0 on the
  broker, either pass a current access token as the password (the username is ignored) and
  fetch a fresh one before each reconnect, or set the Java client's OAuth 2.0 credentials provider
  and `DefaultCredentialsRefreshService` in the same `setAmqpConnectionFactoryPostProcessor` that
  enables hostname verification (Connection layer; JMS client
  1.10.0 and later; it runs after the factory's own settings,
  [JMS client source](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQConnectionFactory.java#L324-L337)).
  Test reconnects and long-lived connections across token expiry.
- Feature differences (selectors, `QueueBrowser`, transactions, `NoLocal`, XA,
  `ConnectionConsumer`, `setDeliveryDelay`, `BlobMessage`) are in
  [jms-compatibility.md](jms-compatibility.md).
