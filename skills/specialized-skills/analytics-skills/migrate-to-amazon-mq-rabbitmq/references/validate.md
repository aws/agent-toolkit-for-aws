# Sub-skill: validate (stage 5)

> Loaded from [SKILL.md](../SKILL.md). Uses [client-quirks.md](client-quirks.md) and
> [config-surfaces.md](config-surfaces.md).

**Goal:** verify what this skill produced, then hand the user a test plan for the test broker
they choose (section 2). The user runs the tests; you can help interpret results if they
share them. You do not run the application or load-test the broker unless the user explicitly
asks (SKILL.md rule 14); the test plan offers the load test for the user to run.

"Behaves the same" means the same as on ActiveMQ, except for the differences the user
accepted at Gate 1 (`migration-report.md`, "Accepted differences"). Report against that list,
not against identical behavior.

For a self-managed RabbitMQ source, "behaves the same" means the same as on the source RabbitMQ cluster, with the same Gate 1 exceptions. The validate section of [rabbitmq-source.md](rabbitmq-source.md) adds its broker read-back and test-plan lines.

## 1. Check the artifacts (yourself)

Say what each check covers before you run it, then report pass, fail or "not checked" for each:

- `python3 -I scripts/validate_definitions.py <dir>/definitions.json` (with `--source rabbitmq` for a self-managed RabbitMQ source) exits 0 (without Python:
  "not checked by the bundled validator").
  A binding-end WARN (a non-built-in `amq.*` end included) does not stop exit 0: re-check that
  each one is resolved, with its Gate 1 answer in `decisions.md`
  ([config-surfaces.md](config-surfaces.md) section 4, Binding ends).
- If provision ran and the user agrees to read-only calls: the broker is `RUNNING`
  (`aws mq describe-broker`), and the topology on the broker matches `definitions.json`
  (`GET /api/queues`, `/api/exchanges`, `/api/bindings`, `/api/policies`, each sent as
  `amq_auth | curl -sS --fail -K -` or with `amq_token`, [provision.md](provision.md) step 6).
- For each migrated application: no `org.apache.activemq` references remain (except listed
  open items), the endpoint is the single `amqps://...:5671`, exactly one `rabbitmq-jms`
  dependency is declared, `requeueOnMessageListenerException` is set in code (a JNDI attribute does
  not count, [client-quirks.md](client-quirks.md)), `channelsQos` is set, and
  every factory verifies the broker: `useDefaultSslContext(true)` (or
  `setUseDefaultSslContext(true)`, or `useSslProtocol(SSLContext)` with a context built from a
  trust store) and the recipe's post-processor with `cf.enableHostnameVerification()`
  ([client-quirks.md](client-quirks.md), Connection layer), with no no-argument `useSslProtocol()`,
  `useSslProtocol(String)`, `useTlsWithNoVerification`, `setHostnameVerification(false)` or
  trust-all `TrustManager` (the searches in [client-quirks.md](client-quirks.md), Connection layer). A JNDI
  factory (`RMQObjectFactory`) passes when code sets both TLS settings on each looked-up factory
  before its first connection, or when the amqp-client it loads at run time is 5.33.0 or later:
  every amqp-client jar it can load ([client-quirks.md](client-quirks.md); a jar you cannot see
  counts as below 5.33.0); otherwise it is a fail, reported as an open item that blocks cutover.
  When the searches find no factory for an application that uses JMS, these checks are not
  checked, an open item that blocks cutover too.
  `setTrustedPackages` is set on every connection factory, whether or not the application uses
  `ObjectMessage` ([migrate-clients.md](migrate-clients.md) step 5), in code or as the bean's
  `trustedPackages` property. For a JNDI factory with no code to set it, the step 5
  `TrustedPackagesPrefixes` value counts once it is in the launch configuration or the user has
  confirmed the running JVM has it; until then it is a fail, reported as the open item it is. A
  missing list, or a list that is just `*` or holds an empty string, is a fail, because the
  client then deserializes every package. A list without `com.rabbitmq.jms` and `java.lang` is a
  fail too (without `com.rabbitmq.jms` every receive fails), and so is one without `java.util` when a
  destination carries queue-declare arguments or the producer cannot be seen (a message whose serialized destination carries arguments then fails to convert: lost under an AUTO_ACKNOWLEDGE `receive()`, a closed channel for a listener), and so are an application that uses
  `ObjectMessage` with none of its own packages in the list and the `CHANGE_ME` placeholder,
  reported as the open item it is.
- For each application that moved from a self-managed RabbitMQ source, the AMQP client checks in the validate section of [rabbitmq-source.md](rabbitmq-source.md) replace the JMS checks in the previous item, except the `setTrustedPackages` check, which still applies to a JMS app among them.
- Every blocker in `migration-report.md` has a recorded decision in `decisions.md`.

## 2. Write `test-plan.md`

For each application:

1. **What to run.**
   - Build and start against the test broker named in item 2.
   - Send and receive on every queue; publish and subscribe on every topic, including durable
     subscribers (check that no two applications share a durable subscription name).
   - Request/reply if used; transacted sessions if used.
   - **`ObjectMessage` classes:** for each application that uses `ObjectMessage`, send one real
     instance of every class it reads, built with each producer's own classes (for a producer not
     migrated yet, from a test sender that uses them), and confirm the migrated consumer's `getObject()` returns it. A class missing from the
     deserialization allowlist loses the message in `AUTO_ACKNOWLEDGE` or stops the listener
     ([migrate-clients.md](migrate-clients.md) step 5).
   - **Poison message:** make the listener throw on one test message. Confirm the message is not lost: the queue still holds it (`messages` in `GET /api/queues/<vhost>/<queue>`, with the vhost and the queue name URL-encoded, SKILL.md rule 13). If the exception escapes `onMessage`, also confirm the queue's consumer count drops by one: the client cancels that listener's consumer, and on RabbitMQ 4.3 the delivery limit does not count the return ([client-quirks.md](client-quirks.md), Failed messages come back with no limit). Record how the app bounds the retries instead. To test the limit on a quorum queue, receive the message in a `CLIENT_ACKNOWLEDGE` session that is not transacted, close the connection without acknowledging the message, and repeat on a new connection. Each close counts as one failed delivery. A transacted session does not work for this, because the client rolls it back before it closes ([JMS client source](https://github.com/rabbitmq/rabbitmq-jms-client/blob/v3.9.1/src/main/java/com/rabbitmq/jms/client/RMQSession.java#L567-L600)). Stop after the delivery limit plus 2 receives. Confirm the message is then in the DLQ, not dropped. A message still in the queue then is a fail. A classic queue has no delivery limit, so on a classic queue skip the limit test and record what the app does with a message that keeps coming back. AMQP clients from a RabbitMQ source use the poison message test in [rabbitmq-source.md](rabbitmq-source.md) instead.
   - **Message loss on send:** with the producer's real send mode, stop consumers until a queue
     reaches its length limit, and confirm what the producer sees (sync sends get no error
     without publisher confirms).
   - TTL, priority and message size near the largest real message.
   - **Reconnect:** reboot the broker (a rolling restart on a cluster) under load and confirm
     producers and consumers recover; with OAuth 2.0, also across token expiry.
   - **Peak load:** run the application at the user's peak message rate and connection count, as
     item 2 sets out.
   - **Before and after:** if possible, run the same application load against ActiveMQ and
     then against RabbitMQ with the same configurable rates (produce rate, consume rate, queue
     count, duration), logging sent and received counts per queue at a fixed interval, plus one
     run where producers are faster than consumers to exercise backlog and the length limit.
   - **Broker headroom (optional):** RabbitMQ PerfTest (`pivotalrabbitmq/perf-test`, an AMQP
     0-9-1 tool, so it tests the broker, not the JMS client) from a host inside the VPC, run
     with the PerfTest command below this list, so the password never reaches the command line.
2. **At what scale.**
   - The user's peak message rate and connection count from plan, with headroom, sustained for
     at least as long as their busiest hour, on the test broker (next item), never on a broker
     that carries production traffic.
   - Where: the test broker, which the user chooses. It is either a pre-production broker the user provides, or the new broker created at Gate 2, before any traffic moves to it. A pre-production broker is created and paid for outside the skill, has the target's instance type, deployment mode, configuration and definitions, and the plan states its monthly cost. The tests leave messages, queues and policy changes behind, and the reconnect test reboots the broker, so on the new broker run them before cutover. Before cutover, remove what they left behind and check again that the topology on the broker matches `definitions.json` (section 1). Name the test broker in test-plan.md, or give both choices if the user has not chosen. The migrate-clients smoke test runs on the test broker too.
   - Sizing was based on resource limits; this test is where throughput is proven.
   - **Sizing validation (when the user wants a size below `sizing.recommended_instance`):** run the
     same tests at the user's peak on a test broker of the smaller size, down to
     `sizing.range.lower_bound`, with that size's limits to raise (the `limits_to_raise` of its
     entry, by `instance`, in `sizing.smaller_sizes_to_validate`, the same as
     `sizing.limits_to_raise` of a re-run with only `target.instance` set to it; connections and
     channels with one node down on a cluster) set in its configuration (each `config_key` at
     its `raise_to`, above its default, never above its maximum), `StorageSize` set to that
     entry's `storage_size_gb` when it is not null (null when the size's default disk holds the
     store plus the disk-alarm headroom), and one node rebooted during the run (all clients must
     reconnect to the other two). When the entry has a `margin_warning`, its disk leaves under
     10 GB above the disk alarm limit: offer its `storage_size_for_margin_gb` for the test broker
     as broker-parameters.md section 2 says for `sizing.storage`. The entry's disk fields are
     what that re-run gives in `sizing.storage`; a re-run that also sets
     `target.storage_gb_per_node` describes that requested disk instead, or exits 2 when the size
     cannot take it. `sizing.why_smaller_sizes_need_raised_limits` gives the raises and the
     `StorageSize` as text to quote. For a
     RabbitMQ source, run convert again with `--target-instance` set to that smaller size for the
     test broker's definitions, so their rule 6 `max-length` is that size's
     ([rabbitmq-source.md](rabbitmq-source.md)); adopting the smaller size is a plan change
     (convert rerun, self-check, Gate 1). The
     smaller size passes only with every pass criterion below met; until then the plan keeps the
     recommendation. Offer to write this case into test-plan.md.
3. **What counts as a pass.**
   - No lost or duplicated messages beyond what the application already tolerates.
   - Latency and throughput within the user's targets.
   - No broker alarms: memory or disk alarms, or connection, channel or consumer limits reached.
   - Every accepted difference behaves as described, and nothing else differs.
4. **What to watch** (Amazon MQ for RabbitMQ CloudWatch metrics): at broker level
   `MessageCount`, `MessageReadyCount`, `MessageUnacknowledgedCount`, `PublishRate`,
   `AckRate`, `ConsumerCount`, `ConnectionCount`, `ChannelCount`, `SystemCpuUtilization`; for
   each node (`Node` dimension, RabbitMQ 4.2 and later), `RabbitMQMemUsed` vs
   `RabbitMQMemLimit` and `RabbitMQDiskFree` vs `RabbitMQDiskFreeLimit`, because the broker
   level sums the nodes and an alarm on any node blocks every publisher
   ([RabbitMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)). For per-queue depth, use the
   management API; rebuild any JMX or advisory-based monitoring there. Alarm guidance:
   [network resilience and monitoring](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html).
5. **Accepted differences to observe** (copied from the report), each with how to confirm it.

**PerfTest command** (item 1, broker headroom). PerfTest
cannot read its URI from a file, but it reads the `URI` environment variable for `--uri`
([environment variables as options](https://github.com/rabbitmq/rabbitmq-perf-test/blob/v2.25.0/src/docs/asciidoc/usage-advanced.adoc)),
so the password goes into a private temporary env file that is deleted on exit, never onto
the command line. The command starts a container, so it goes into test-plan.md for the user to
run (SKILL.md rule 14): run it yourself only if the user explicitly asks. The test user's
password comes from its Secrets Manager secret:

```bash
(
umask 077
ENVF="$(mktemp "${TMPDIR:-/tmp}/amq-perftest.XXXXXX")" || exit 1
trap 'rm -f "$ENVF"' EXIT
trap 'exit 129' HUP
trap 'exit 130' INT
trap 'exit 143' TERM
AMQ_PASSWORD="$(aws secretsmanager get-secret-value --secret-id '<user-secret>' --region <R> \
  --query SecretString --output text)" \
python3 -I -c 'import os,sys,urllib.parse as u; p=os.environ["AMQ_PASSWORD"]; p or sys.exit("no password read from the secret"); q=lambda x: u.quote(x, safe=""); open(sys.argv[1], "w").write("URI=amqps://%s:%s@%s:5671/%s\n" % (q(sys.argv[2]), q(p), sys.argv[3], q(sys.argv[4])))' \
  "$ENVF" '<user>' '<broker-host>' '<vhost>' &&
  docker run --rm --env-file "$ENVF" pivotalrabbitmq/perf-test --use-default-ssl-context <options>
)
```

The command always passes `--use-default-ssl-context` (`-udsc`), so PerfTest checks the
broker certificate against the JVM trust store (Amazon MQ broker certificates chain to a public
CA); without it PerfTest trusts any certificate on an `amqps` URI, so never drop it from
`<options>` or a test-plan.md copy. Even with it, PerfTest does not check the broker's hostname
(PerfTest 2.25.0), so list that as an open item in test-plan.md.

Run each case at least three times and report the spread; judge a run by its results, not
its exit code.

## 3. Hand over

Tell the user what you verified (step 1), what you did not (the application's behavior), and
that the test plan is theirs to run. Offer to read their results. Do not say the migration
"works" until they report a passing test plan, and even then report it as their result.

When the user reports results, append one `Test plan: <application>` entry per application to `decisions.md` (SKILL.md rule 9). Its outcome is `passed` only if the user says every test for that application passed on the test broker. Otherwise it is `not passed:` with what failed or was not run. A partial or unclear report is not a pass: ask which tests passed. Cutover reads these entries before it writes any runbook steps.
