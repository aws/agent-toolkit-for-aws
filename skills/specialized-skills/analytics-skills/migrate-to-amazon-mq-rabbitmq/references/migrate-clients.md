# Sub-skill: migrate-clients (stage 4)

> Loaded from [SKILL.md](../SKILL.md). Read [jms-compatibility.md](jms-compatibility.md) and
> [client-quirks.md](client-quirks.md) first.

**Goal:** change only the connection layer of each JMS application so it connects to Amazon
MQ for RabbitMQ through the RabbitMQ JMS client. Leave every JMS API call and every line of
business logic unchanged. The same ActiveMQ construct is always rewritten the same way, so
the tenth application reviews faster than the first.

**Inputs:** the per-application readiness from assess (run it first if missing), and the target
AMQPS endpoint for the client's IP type (IPv4 unless the app connects over IPv6) from
`decisions.md` ([provision.md](provision.md) step 6), or as the user gives it. Never build or invent one;
if it is unknown, use the placeholder `amqps://CHANGE_ME_broker_endpoint:5671`.

**Self-managed RabbitMQ source:** the applications already connect to RabbitMQ, so follow the migrate-clients section of [rabbitmq-source.md](rabbitmq-source.md); the table at its top says what it replaces here.

**Stop first if:** the application is `BLOCKED` and the user has not decided how to handle each
blocker (XA, `ConnectionConsumer` / JCA, `setDeliveryDelay`, advisory dependence). Do not
migrate around a blocker. Code that needs more than a connection-layer change (queue
selectors, `BlobMessage`, transactions the user decided to remove, the retry bound of a
`RedeliveryPolicy` that step 5 removes) is the user's change; this recipe leaves it untouched and
lists it as an open item.

## Contents

1. Backup check (before any edit)
2. Prepare the diff for one application (no edits yet)
3. Gate 3: approve the diff
4. Apply and check
5. Summary per application
6. Pitfalls

## 1. Backup check (before any edit)

Ask the user to confirm that the project is under version control with no uncommitted work
they would lose, or that they have a safe copy. You may check `git status` read-only and show
the result, but the user's confirmation is what counts. If they do not confirm, stop: do not
edit anything. Record the answer in `decisions.md`.
A reply that only asks you to go on, such as "ok", "okok please continue" or "go ahead", does not confirm a backup. Only a yes to the backup question itself does, such as "yes, it is all committed", or the user's own clear statement that the project is committed with no uncommitted work or has a safe copy, given with or without your question (for example "It is in git with no uncommitted work, I confirm the backup"). After an ambiguous reply, ask once more as a yes or no question, and edit nothing until the user says yes.

## 2. Prepare the diff for one application (no edits yet)

Work one application at a time. Apply the following recipe to a proposed change set and show the
user a unified diff with a one-line reason per hunk. Do not write anything yet. Mask secret
values on every line of the diff, unchanged context lines included (SKILL.md rule 7); the file
itself keeps its real value.

### Recipe

1. **Build file.** Remove `org.apache.activemq:activemq-client`, `activemq-pool`,
   `activemq-all`, `activemq-spring`, `activemq-broker` (unless tests embed a broker; ask) and
   the Spring Boot `spring-boot-starter-activemq`. That starter is what brings `spring-jms`
   ([starter POM](https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-starter-activemq/3.2.0/spring-boot-starter-activemq-3.2.0.pom)), so when you remove it, add back what it brought, by Spring Boot version.
   On Spring Boot 3.x and earlier, add `org.springframework:spring-jms` with the version Spring
   Boot manages. On Spring Boot 4, add `org.springframework.boot:spring-boot-starter-jms` instead:
   Boot 4 moved the JMS auto-configuration into the `spring-boot-jms` module, which that starter
   brings together with `spring-jms`, so `spring-jms` alone leaves the app with no auto-configured
   `JmsTemplate` or listener container factory
   ([4.0.0 starter POM](https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-starter-jms/4.0.0/spring-boot-starter-jms-4.0.0.pom)). Add `com.rabbitmq.jms:rabbitmq-jms`: a 2.x
   version for `javax.jms`, a 3.x version for `jakarta.jms` (for example 2.16.1 or 3.9.1;
   confirm the current version on Maven Central with a metadata lookup, do not run Maven). It
   brings the AMQP client transitively, but in a Spring Boot project Boot's dependency management sets the `amqp-client` version ([managed versions](https://docs.spring.io/spring-boot/appendix/dependency-versions/coordinates.html)), so name the version that resolves; keep the JMS API dependency the project already has.
   Make the equivalent change for Gradle.
2. **Connection factory.** Replace `org.apache.activemq.ActiveMQConnectionFactory` with
   `com.rabbitmq.jms.admin.RMQConnectionFactory`, using a no-argument constructor plus setters,
   and set the settings every migration needs ([client-quirks.md](client-quirks.md)):

   ```java
   RMQConnectionFactory factory = new RMQConnectionFactory();
   factory.setUri(brokerUrl);                          // from describe-broker, else amqps://CHANGE_ME_broker_endpoint:5671
   factory.useDefaultSslContext(true);                 // verify the broker certificate with the JVM trust store
   factory.setAmqpConnectionFactoryPostProcessor(cf -> cf.enableHostnameVerification()); // and its hostname; the factory keeps only the last post-processor set, so if the app sets its own, call cf.enableHostnameVerification() inside that one
   factory.setUsername(username);
   factory.setPassword(password);                      // with OAuth 2.0: a current access token
   factory.setRequeueOnMessageListenerException(true); // requeue, not lose, on a listener exception; also catch in onMessage (client-quirks.md)
   factory.setChannelsQos(prefetch);                   // port the old ActiveMQ prefetch, or 10-300
   factory.setTrustedPackages(List.of("com.rabbitmq.jms", "java.lang")); // step 5 (Java 8: Arrays.asList); plus java.util when step 5 needs it, and the app's ObjectMessage packages
   ```

   Add `setDeclareReplyToDestination(false)` on applications that reply to temporary queues,
   and `setOnMessageTimeoutMs(...)` above the longest `onMessage` time if a `MessageListener` can
   run longer than 2 s (a Spring `DefaultMessageListenerContainer` polls instead, see
   [client-quirks.md](client-quirks.md)). `setUri` throws a checked `JMSException` (`javax.jms` or `jakarta.jms`,
   matching the project), unlike the ActiveMQ constructor: if the factory is built at field
   initialization or outside a `try`, move it into the `try` that already handles
   `JMSException`, or declare `throws JMSException` on a Spring `@Bean` method. A factory built
   in a `static final` field needs a `static {}` block that catches `JMSException` and rethrows
   it unchecked. If the configuration holds host and port separately, use `setHost(host)`,
   `setPort(5671)` and `setVirtualHost("/")` instead of `setUri`, with the same two TLS lines.
   Below amqp-client 5.33.0 (which `rabbitmq-jms` brings transitively), an `amqps://` URI alone
   or `useSslProtocol()` with no arguments trusts every certificate and checks no hostname
   ([5.33.0 release notes](https://github.com/rabbitmq/rabbitmq-java-client/releases/tag/v5.33.0),
   [TLS in the Java client](https://www.rabbitmq.com/docs/4.3/ssl#java-client-connecting),
   [hostname verification](https://www.rabbitmq.com/docs/4.3/ssl#java-client-hostname-verification),
   [RMQConnectionFactory](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/admin/RMQConnectionFactory.java)).
   For Spring, change only the factory bean definition. A Spring Boot app with none gets its factory from `spring.activemq.*` ([Spring Boot JMS](https://docs.spring.io/spring-boot/reference/messaging/jms.html)): add one `@Bean` that returns the `RMQConnectionFactory`, remove only the `spring.activemq.*` keys it replaces and name them, but keep `spring.activemq.user` and `spring.activemq.password` and have the `@Bean` read them (`@Value`), so the edit never carries the password (SKILL.md rule 7). For an acknowledge mode, check the Spring Boot version: on 3.2 and later write `spring.jms.listener.session.acknowledge-mode`, not the deprecated `spring.jms.listener.acknowledge-mode` ([deprecated properties](https://docs.spring.io/spring-boot/appendix/deprecated-application-properties/index.html)); before 3.2 keep `spring.jms.listener.acknowledge-mode`, because those versions do not know the new key and ignore it ([3.2.0 JmsProperties](https://github.com/spring-projects/spring-boot/blob/v3.2.0/spring-boot-project/spring-boot-autoconfigure/src/main/java/org/springframework/boot/autoconfigure/jms/JmsProperties.java#L173)).
3. **Endpoint.** Replace any OpenWire URL (`tcp://`, `ssl://`, `nio://`, including Amazon MQ for ActiveMQ's
   `ssl://...:61617`) with the single `amqps://...:5671` endpoint. Collapse
   `failover:(url1,url2,...)` to that one endpoint: a RabbitMQ cluster sits behind one
   endpoint, and `setUri` rejects `failover:`. Change it in code and in resource files
   (`*.properties`, `*.yml`), keeping their key names. Drop ActiveMQ URI options
   (`jms.prefetchPolicy.*`, `jms.redeliveryPolicy.*`, `wireFormat.*`, `jms.blobTransferPolicy.*`).
4. **Pooling.** The RabbitMQ JMS client has no JMS pool. Remove `PooledConnectionFactory`
   and `JmsPoolConnectionFactory`, with their imports, construction, setters and `stop()`
   teardown, and point their callers at the `RMQConnectionFactory`. If the application opened
   a connection per message, wrap the factory in Spring `CachingConnectionFactory` (in
   `spring-jms`) and say why. It reuses a session only after the code closes it, so keep every
   `close()`. It also keeps each consumer of a cached session open, so set
   `setCacheConsumers(false)` when the app opens a consumer per message
   ([CachingConnectionFactory](https://docs.spring.io/spring-framework/docs/current/javadoc-api/org/springframework/jms/connection/CachingConnectionFactory.html)).
   It hands every caller one shared connection, so an app that both sends and consumes through it
   puts producers and consumers on one connection; give the consumers their own factory, as
   [client-quirks.md](client-quirks.md) says. It caches one session by default
   (`sessionCacheSize` 1), so set `setSessionCacheSize(...)` to the number of threads that send at
   the same time.
5. **ActiveMQ-only settings.** Remove `RedeliveryPolicy`, `ActiveMQPrefetchPolicy`,
   `setUseAsyncSend` and other `ActiveMQConnectionFactory`-only setters, except the
   deserialization allowlist, which this step keeps (below).
   Redelivery limits become a broker policy (`delivery-limit` plus a dead-letter exchange) defined
   in plan, which on RabbitMQ 4.3 does not bound the client's retries ([client-quirks.md](client-quirks.md),
   Failed messages come back with no limit).
   That bound is the user's code change: when you remove a `RedeliveryPolicy`, list its retry
   bound as an open item (section 5), with this reason.
   **Deserialization allowlist (every application).** The RabbitMQ JMS client checks every class
   it deserializes from a received message against its factory's list, and that list trusts every
   package unless it is set ([client-quirks.md](client-quirks.md)). Every message on a JMS
   destination carries its destination and reply-to as serialized `com.rabbitmq.jms` objects, so
   the list must always hold `com.rabbitmq.jms`, or every receive fails: a `receive()` call in
   `AUTO_ACKNOWLEDGE` loses each message, because the client acknowledges it before it converts
   it, and a `MessageListener` stops receiving, because its channel closes (the message stays on the queue). It also always holds `java.lang`, which declare-argument values and most
   `ObjectMessage` payloads need; these two are the base entries, the ones the client's own tests
   trust. So for every application, whether or not it uses `ObjectMessage`, this diff calls
   `RMQConnectionFactory.setTrustedPackages(List<String>)` on every factory the application builds
   or looks up, before its first `createConnection`, and lists it under settings added
   (section 5). The list is the base entries, plus `java.util` if a destination this application
   uses carries queue-declare arguments, in its own code or in a producer's (the serialized
   destination is the producer's; when you cannot see the producer, add `java.util`), plus:
   - **An explicit ActiveMQ list, ported.** Port the list ActiveMQ enforced: trust-all
     wins; then the factory's own `setTrustedPackages(...)` or `trustedPackages` property in Spring
     or Camel XML; then the Spring Boot key `spring.activemq.packages.trusted` (only when Spring
     Boot builds the factory); then the JVM property
     `-Dorg.apache.activemq.SERIALIZABLE_PACKAGES=<list>`, wherever it is set (code, build file,
     launch script, container or deployment file). Remove the `spring.activemq.packages.*` keys
     with the other `spring.activemq.*` keys (step 2), and the `SERIALIZABLE_PACKAGES` flag where
     it is in the repository; list it as a follow-up where it is not. Leave out entries for
     ActiveMQ's own packages (`org.apache.activemq`, `org.fusesource.hawtbuf`,
     `com.thoughtworks.xstream`), which the RabbitMQ client never needs.
   - **An application that uses `ObjectMessage`, with no list or a list that trusts everything**
     (`setTrustAllPackages(true)`, a `trustAllPackages` XML property,
     `spring.activemq.packages.trust-all=true`, or a list that is just `*`): propose its packages
     in this diff, from the classes the code puts into or reads from an `ObjectMessage`, plus the packages of every class their serialized fields hold, third-party libraries included,
     and the JDK packages beyond `java.lang` (`java.util` for collections, `java.time`, `java.math`
     for `BigDecimal`). `java.lang` covers boxed numbers and the `Enum` superclass; list the
     package of each application enum as well.
     Say in the hunk's reason that the user confirms the list at Gate 3, and that a package missing
     from it loses those messages or stops the listener. If the code does not show
     those classes, add `CHANGE_ME.application.packages`, which matches no class, so
     `ObjectMessage` reads fail until the user replaces it (lost, or the listener stops, as
     above), and list it as an open item the user owns that must be resolved before cutover
     (section 5).
   - **An application that does not use `ObjectMessage`**, with no list or a list that trusts
     everything: the base entries alone. An `ObjectMessage` of any other class sent to it then fails instead of being
     deserialized.

   An application uses `ObjectMessage` when its code names it; calls JMS 2.0
   `JMSProducer.send(destination, Serializable)`, `JMSConsumer.receiveBody(...)` or
   `Message.getBody(...)` with a class other than `String`, `byte[]` or `Map`; passes such an
   object through Spring's default message converter (`convertAndSend`, `receiveAndConvert`, a
   `@JmsListener` method or a `MessageListenerAdapter` delegate that takes one), a Spring
   Integration JMS adapter or Camel's JMS component; or consumes a destination whose producer
   sends `ObjectMessage`. When you are not sure, treat it as one and propose a list.

   This client matches each entry as a plain text prefix (`com.acme` also trusts `com.acmetools`),
   where ActiveMQ matched whole package names, so write the most specific package of each class
   (`com.acme.orders.model`, not `com.acme`); when you port a broader entry, narrow it to the
   packages the code's `ObjectMessage` classes are in if you can see them, and say so in the
   hunk's reason.

   Never leave the default, never pass a list that is just `*`, and never an entry that is an
   empty string: this client reads either as every package. The JVM property
   `com.rabbitmq.jms.TrustedPackagesPrefixes` only sets that default; it does not replace the
   setter. Write `List.of(...)` (on Java 8, `Arrays.asList(...)`); for a factory defined in Spring
   XML, set the bean's `trustedPackages` property as a list
   (`<property name="trustedPackages"><list><value>com.rabbitmq.jms</value><value>java.lang</value>...</list></property>`),
   not one comma-separated `value`, which plain Spring reads as a single entry that matches no
   package, so every receive fails. A factory from JNDI (an `RMQObjectFactory`
   resource in the server's `context.xml` or other JNDI configuration, used through a lookup, `@Resource` or
   `JndiObjectFactoryBean`) has no list setting: cast it to `RMQConnectionFactory` and set the list
   (and `setRequeueOnMessageListenerException(true)`, client-quirks.md) where the code or bean produces it, before the first connection (for a resource the server
   defines, see the JNDI part of the client-quirks.md TLS rule). If no code does, put
   `-Dcom.rabbitmq.jms.TrustedPackagesPrefixes=com.rabbitmq.jms,java.lang,<the rest of the list>`
   in the launch configuration, in this diff if it is in the repository. Write it with no spaces
   and no leading or doubled comma, because the client splits it on commas as it is and an empty
   entry trusts every package. The property sets the default for every factory in that JVM, so on
   a shared application server it must hold the packages of every application there. If the
   launch configuration is not in the repository, the flag is an open item that blocks cutover
   until the user confirms the running JVM has it (section 5).
6. **Destination names.** Keep queue and topic names unchanged. Rewrite ActiveMQ wildcard
   subscriptions: `>` (match the rest) becomes `#`; `*` (one segment) stays `*`; the `.`
   separator is the same. Drop ActiveMQ destination options such as `?consumer.exclusive=true`
   and `?consumer.prefetchSize=...` from names, and note what replaces each.
7. **Credentials.** Keep the existing source (environment variables, properties, a secrets
   store). Keep external key names such as `ACTIVEMQ_URL`, even though they now point at
   RabbitMQ; renaming them breaks deployments, so rename only if asked. Never hardcode or
   commit a secret; add any secrets file to `.gitignore`.

Things this recipe never touches: sessions, producers, consumers, listeners, message types,
selectors on topics, transactions, `send` calls, and business logic. Recommend, but do not
make, the move to asynchronous sends with a `CompletionListener` for data that must not be lost
([client-quirks.md](client-quirks.md)); that is an application change the user owns.

## 3. Gate 3: approve the diff

Ask the user to approve this application's diff explicitly. Apply only what they approve. If
they reject a hunk, leave it unchanged and note it. For a broker with many applications,
approve per application; never apply several applications in one approval. Record each
approval in `decisions.md`. When the user says not to edit anything yet, or the diff is partial while
you wait for more files, still end with the Gate 3 question for this application by name, for
the hunks shown: the approval is what allows the edit later.
Show one application's diff at a time and ask about that application alone, by name. Never ask about several applications in one question. A yes counts only for the application whose diff you showed and named in your question. It never covers another application, even when it says "all" or lists several, so show each other application's diff and ask for it separately. Record each yes as its own `Gate 3: <application>` entry.

## 4. Apply and check

Apply the approved diff exactly. Then check, with search tools only:

- no `org.apache.activemq` import or reference remains (except code the user chose to keep,
  such as an embedded test broker or `BlobMessage` code listed as an open item);
- every endpoint is a single well-formed `amqps://...:5671` (no `failover:`, `tcp://`,
  `ssl://`);
- no dangling pool references;
- the build file declares exactly one `rabbitmq-jms` dependency;
- every connection factory the application builds or looks up verifies the broker: it sets `useDefaultSslContext(true)` (or
  `setUseDefaultSslContext(true)`, or `useSslProtocol(SSLContext)` with a context built from a
  trust store) and the recipe's post-processor with `cf.enableHostnameVerification()`
  ([client-quirks.md](client-quirks.md), Connection layer), and no no-argument `useSslProtocol()`,
  `useSslProtocol(String)`, `useTlsWithNoVerification`, `setHostnameVerification(false)` or
  trust-all `TrustManager` remains; run the searches in
  [client-quirks.md](client-quirks.md) (Connection layer) and read each hit; a JNDI factory (`RMQObjectFactory`) passes when code sets both TLS settings on each looked-up
  factory before its first connection, or when the amqp-client it loads at run time is 5.33.0 or
  later: every amqp-client jar it can load ([client-quirks.md](client-quirks.md); a jar you
  cannot see counts as below 5.33.0); otherwise, or when the searches find no factory, it is an open
  item that blocks cutover (section 5);
- every connection factory the application builds or looks up, an `RMQObjectFactory` in JNDI
  configuration included, gets `setTrustedPackages` (or the bean's `trustedPackages` property)
  before its first connection, or, for JNDI only, the step 5 `TrustedPackagesPrefixes` value in
  this diff (a flag outside the repository is reported as not passed, and stays an open item until
  the user confirms the running JVM has it, step 5). Its
  list holds `com.rabbitmq.jms` and `java.lang` (and `java.util` when a destination carries queue-declare arguments or the producer cannot be seen, step 5), is not just `*`, holds no empty string, and, if
  the application uses `ObjectMessage`, holds its packages (step 5); report the `CHANGE_ME`
  placeholder as not passed, and keep it as an open item; when the
  searches find no factory for an application that uses JMS (the smoke-test class does not
  count), report this check as not checked, an open item that blocks cutover;
- the business-logic files are byte-for-byte unchanged except the approved hunks.

Do not compile or run the application unless the user asks; compiling is the user's step
(`mvn compile`, `gradle build`), and testing happens in validate. Offer a throwaway smoke-test
class for the user to run, shown as its own unified diff and its own Gate 3 (recorded as `Gate 3: <application> smoke test`) and
written only after that yes, as a new file in the application's test sources (for example `src/test/java/`), never its main sources.
It runs on the test broker the user chose ([validate.md](validate.md) section 2), as the application user that plan gave access to the `migration.smoketest` queue in `definitions.json`, and it uses only that queue: no queue name comes from arguments, properties or the environment. It builds its factory with the recipe's two TLS lines, `useDefaultSslContext(true)` and `setAmqpConnectionFactoryPostProcessor(cf -> cf.enableHostnameVerification())`, never a trust-all form, and sets the deserialization allowlist by the step 5 rule before its first `createConnection`: `setTrustedPackages(List.of("com.rabbitmq.jms", "java.lang"))`, the base entries, because it sends and receives only a `TextMessage` on a queue it declares with no arguments. Never `*` and never an empty entry: without the list the client trusts every package, and without `com.rabbitmq.jms` its own receive fails. Before it sends, it waits briefly for a message; if one arrives, it stops without acknowledging or sending anything and reports that the queue is not empty. Then it sends one message that carries a unique ID, receives with `CLIENT_ACKNOWLEDGE`, acknowledges the message only if it carries that ID, and closes. If a message it receives is not its own, it stops without acknowledging anything and reports it. It never purges or deletes. If `definitions.json` has no `migration.smoketest` queue, say so and offer no smoke test; never create the queue as the admin.

## 5. Summary per application

Files changed (before -> after) · what stayed identical · removed constructs (what, why,
impact) · the `rabbitmq-jms` version and why · settings added and why (with the `setTrustedPackages` list, step 5) · checks passed · what
was not verified (compile, behavior) · open items the user owns (selectors, `BlobMessage`,
async sends, the retry bound of a removed `RedeliveryPolicy`: on RabbitMQ 4.3 and later a delivery
limit and a dead-letter exchange do not bound those retries, so the application must bound them
itself; and the only ones that block cutover: an `ObjectMessage` allowlist left as the `CHANGE_ME` placeholder, a JNDI `TrustedPackagesPrefixes` flag not yet confirmed in the running JVM (step 5), a JNDI factory whose TLS does not verify the broker (section 4); these, and any allowlist or TLS check in section 4 that failed or was not checked, block cutover) · follow-ups (endpoint, real credentials, security group 5671, the test plan from
validate) · the changed build reaches only RabbitMQ, so it deploys at this application's
cutover step ([cutover.md](cutover.md) section 1), never in an earlier release; for a consumer
that is not drain-first, it runs beside the old build, never as an in-place update of it.

## Pitfalls

- **Queue selectors.** On the RabbitMQ JMS client, creating a queue consumer with a non-empty
  selector fails. If such code remains, the application fails when it creates that consumer.
  It must have been resolved at assess.
- **406 PRECONDITION_FAILED on startup** usually means the broker queue was declared with
  arguments the client's re-declare does not match. Fix `definitions.json` in plan; do not
  change client code to work around it (for a RabbitMQ source, fix the declare instead:
  rabbitmq-source.md, Migrate clients section 6).
- **Temporary-queue request/reply** works only when requester and replier are on the same
  broker. [cutover.md](cutover.md) section 1 gives their cutover order.
- **Standard Spring listener containers.** `DefaultMessageListenerContainer` and
  `DefaultJmsListenerContainerFactory` work with `RMQConnectionFactory`; only
  `ServerSessionPool` / JCA setups use the unsupported server-session API. They poll with
  `receive()` (`basic.get`), which a quorum queue with single active consumer refuses and a
  classic queue serves to any caller, so they do not replace an exclusive consumer
  ([client-quirks.md](client-quirks.md)).
