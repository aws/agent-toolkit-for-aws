# Sub-skill: cutover (stage 6)

> Loaded from [SKILL.md](../SKILL.md).

**Goal:** give the user a sequence and a runbook for moving traffic from ActiveMQ to Amazon
MQ for RabbitMQ with minimal downtime. The user executes it. Never call it "zero downtime".

**Self-managed RabbitMQ source:** the source cluster takes the place of the old broker. Also follow the cutover section of [rabbitmq-source.md](rabbitmq-source.md): the strategy statement, the preconditions block, the source drain check, per-queue count reconciliation and retiring the source cluster. Its four strategy points, blue/green among them, go in your final message with their links written out, even when `cutover-runbook.md` also holds them.

**Before you start:** the target broker exists with its topology imported, the migrated
applications have passed the user's test plan (validate), and the user has a rollback
decision ready.
A pending change on an Amazon MQ broker in the cutover (a `Pending*` field or `Configurations.Pending` in `describe-broker`) applies at its next reboot or maintenance window: the user applies the target's with a reboot before the first client moves, and schedules a source's outside the cutover (a reboot takes a single-instance source offline). Keep each group's window out of each Amazon MQ broker's weekly maintenance window (up to 2 hours, [maintenance window](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/maintaining-brokers.html)).
No migrated application has an open allowlist item: the `CHANGE_ME` entry, or a JNDI `TrustedPackagesPrefixes` flag the user has not confirmed in the running JVM ([migrate-clients.md](migrate-clients.md) step 5).
No migrated application has an open item that blocks cutover ([migrate-clients.md](migrate-clients.md) section 5, [validate.md](validate.md) section 1, [rabbitmq-source.md](rabbitmq-source.md) Migrate clients section 4), or an allowlist or TLS check in those sections that failed or was not checked. Check results are not recorded in `decisions.md`, so before you write the runbook, re-run the allowlist and TLS checks of migrate-clients.md section 4 (rabbitmq-source.md section 4 for an app from a RabbitMQ source) for each JMS application. List each as an unmet prerequisite, and mark the runbook steps of that application's whole group (section 1) not to run until it is resolved (the fix is in an approved diff and the re-run check passes, or, for a JNDI flag or an amqp-client version, the user confirms it); then show those steps and ask for Gate 4 again before the user runs them.
If the tests ran on the target broker, what they left behind is removed and its topology matches `definitions.json` again (validate section 2). If the user has not confirmed this, list it as an unmet prerequisite.
Check the test plan record in `decisions.md`. Each application in the cutover needs a `Test plan` entry with the outcome `passed` (validate section 3). A line in which the user reports that the test plan passed also counts as a recorded pass, for the applications it names, or for every application in the cutover if it names none. A pass counts only when it comes after the last regeneration of `test-plan.md` for that application, which leaves a `not passed: test plan regenerated` entry (SKILL.md rule 9). If an application has no recorded pass, or its latest entry is `not passed`, list it as an unmet prerequisite: name it, say that its test plan has no recorded pass, give it placeholder steps in the runbook, marked not to run until its test plan passes, and offer to record the user's results. For a cutover plan, no prerequisite or check stops the answer (a request to retire or delete the old broker is answered by section 4): always give the sequence with every rule of section 1 (topics, request/reply, applications that both consume and produce, drain-first consumers) even when the inventory shows none, the rollback, and that Gate 4 asks for explicit approval of the runbook before it is used; write `cutover-runbook.md`, and then ask for Gate 4. If the user reports a pass now, record it first, then continue.

**This skill does not build a bridge between the two brokers.** That is its scope, not a
technical limit: do not generate or configure a shovel, federation link, or any other process
that moves messages between them. For an ActiveMQ source, do not suggest one either. For a
self-managed RabbitMQ source, name blue/green with a shovel or federation link as the documented
option the user builds (rabbitmq-source.md, Cutover). Messages move because applications move:
producers write to the new broker, and the old broker drains. The application-level forwarding
that assess names for store-and-forward runs between RabbitMQ brokers after the move, never from
ActiveMQ.

## 1. The sequence (per application group)

A group is every producer and consumer of the same queues and topics, at any site: move it in
one window. Split across nights, it keeps both fleets running and drain-first producers
stopped. Sort each app by role: a requester (it consumes only its replies) is a producer; any
other app that consumes is a consumer, or a drain-first consumer (below).

1. **Migrated consumers start**, downstream first: before any migrated build that publishes to
   their queues or topics, since what an app publishes on its own triggers (HTTP requests,
   timers) reaches RabbitMQ at once. Each is a separate deployment beside the old one: its own
   ECS service, Kubernetes Deployment, Auto Scaling group or process. Never update the old one
   in place (`aws ecs update-service` on it, a rollout of its Deployment): that replaces the
   ActiveMQ consumers, and ActiveMQ never drains. A topic delivers only to subscriptions that exist when
   a message is published, and temporary reply queues exist on one broker only. So this step
   puts each topic subscription and replier on RabbitMQ before topic producers and requesters
   move; check that each durable subscription exists. Check that hosts, connection limits and
   downstream systems can take both fleets at once.
2. **Producers move.** Redeploy each producer, requesters included, pointing at RabbitMQ.
   Requests awaiting a reply when a requester moves or rolls back time out, as its temporary
   reply queue closes with the old connection.
3. **The old broker drains**, durable subscriptions and request queues included, until the
   drain check (section 2) passes.
4. **Old consumers stop** (scale to 0), upstream first, each once the drain check of its input
   stays at 0. Scale a fleet scaled up for the window back down
   ([AWS migration guide](https://docs.aws.amazon.com/amazon-mq/latest/migration-guide/interruption-scenarios.html)).

Each migrated build reaches only RabbitMQ and is deployed once, in its step, never in an
earlier release; its consuming and producing switch together. Splitting an app's move by
destination needs a build that keeps both connection factories, which the migrate-clients
recipe does not make. Messages from the two brokers interleave, so per-queue order is not kept
during the window. Apart from in-flight requests (step 2), only drain-first consumers, their
upstream apps, the producers stopped for them and the other consumers of those producers see an
interruption: the drain time plus their redeploy.

**Drain-first consumers** must never have their old and migrated builds consuming at once: a
JMS exclusive consumer, a single active consumer queue (`x-single-active-consumer`), a
singleton, a JMS message-group consumer (its producers set `JMSXGroupID`), or one that needs
strict ordering.
Assess flags only the exclusive and message-group ones ([assess.md](assess.md) section 6). So
the runbook and the Gate 4 message list each consumer that step 1 runs twice, under "runs as
two instances", for the user to confirm none needs strict ordering or must never consume beside
its migrated build. One the user names becomes drain-first, and Gate 4 is asked again. A
drain-first consumer, and each app that consumes and produces upstream of it (feeding its
queues directly or through other apps), skips step 1 and gets these named steps:

- **Producers stop**, in step 2: every producer that feeds it, directly or through its upstream
  apps (not those apps), stops instead of moving, also one that feeds other consumers, and
  stays stopped until the consumer switch.
- **Drain check** of its queues. Each upstream app's old build stops, upstream first, once its
  own input stays at 0.
- **Consumer switch:** its old build scales to 0, and only then its migrated build starts (never
  beside it). Once it consumes there (in `consumers` for an app that subscribes; for a polling
  app, connected with no errors in its log), the upstream apps' migrated builds start, downstream
  first, then the stopped producers, on RabbitMQ; if it does not by a deadline the user sets,
  roll back.

## 2. Write `cutover-runbook.md`

Per application group, section 1's steps in its order, then the success check and the
rollback. Run the management API reads below from a host that reaches the broker: for a private broker, inside its VPC or a network joined to it ([private broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)).

- **Drain check:** ActiveMQ `QueueSize` is 0 and stays 0 for each moved queue. On Amazon MQ
  for ActiveMQ that is the per-destination CloudWatch metric `QueueSize`; on self-managed
  ActiveMQ, use the web console or JMX. `QueueSize` does not count a durable topic
  subscription: its Pending and Dispatched Queue Size (web console Subscribers page, or JMX
  `PendingQueueSize` and `DispatchedQueueSize` on self-managed ActiveMQ) show 0 and 0, and stay at 0.
  With `schedulerSupport`, scheduled messages wait in the scheduler, not the queue, until due, so `QueueSize` does not count them: also check the web
  console's Scheduled page, or send a `BROWSE` request to `ActiveMQ.Scheduler.Management` ([ScheduledMessage](https://github.com/apache/activemq/blob/activemq-6.4.0/activemq-client/src/main/java/org/apache/activemq/ScheduledMessage.java)) until none is left for the group.
  A recurring job (`AMQ_SCHEDULED_CRON`, or `AMQ_SCHEDULED_REPEAT` with `AMQ_SCHEDULED_PERIOD`) never leaves the scheduler, so do not wait for it: once its replacement scheduler runs (assess moves recurring delivery out of the broker), the user removes it, in the web console's Scheduled page or with a message to `ActiveMQ.Scheduler.Management` that sets `AMQ_SCHEDULER_ACTION` to `REMOVE` and `scheduledJobId` to the job's ID from the `BROWSE` reply. Wait for a one-off delayed job only up to a deadline the user sets for the group; a job still pending at that deadline is a rollback trigger.
- **Success check:** on RabbitMQ, `GET /api/queues/<vhost>/<queue>` for each moved queue shows
  `consumers` as expected and `messages_ready` staying low while its consumers run there,
  read as in the silent-loss watch below; CloudWatch has no per-queue metrics on RabbitMQ 4
  ([RabbitMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)).
  An app that polls, with JMS `receive()` (as Spring's `DefaultMessageListenerContainer` does,
  [client-quirks.md](client-quirks.md)) or AMQP `basic.get`, holds no consumer, so `consumers`
  reads 0 while it runs. Count only apps that subscribe (a JMS `MessageListener` or
  `basic.consume`) in the expected `consumers`; for a polling app, check that `messages_ready`
  falls and that the app's own processed-message counter rises, and name that counter in the runbook.
- **Watch for silent loss:** synchronous JMS sends get no error when a RabbitMQ queue rejects messages at its length limit. Messages wait on RabbitMQ when a migrated consumer is slower than its producers; keep that wait short. For each moved queue, `GET /api/queues/<vhost>/<queue>` shows in one response `messages_ready`, `message_bytes_ready`, the `arguments` and the `effective_policy_definition`, which merges the queue's policy with any operator policy. Watch `messages_ready` against the lower of the `max-length` there and the `x-max-length` in the `arguments`, and `message_bytes_ready` against the lower of `max-length-bytes` and `x-max-length-bytes`; on a quorum queue, delayed retries and messages awaiting at-least-once dead-lettering also count, so `messages_ready` understates it ([maximum length](https://www.rabbitmq.com/docs/4.3/maxlength)). One `overflow` applies at both limits, so a byte-only policy rejects or drops at its byte limit. When that overflow is `drop-head`, the queue drops its oldest messages at the limit instead of rejecting publishes, so publisher confirms do not show it. A quorum queue takes `overflow` from its `effective_policy_definition` before `x-overflow` from its `arguments`, a classic queue takes `x-overflow` first, and with neither set the overflow is `drop-head` ([policies](https://www.rabbitmq.com/docs/4.3/policies#operator-policy-conflicts)). A count near its limit is a rollback trigger, as is any node's free disk near its alarm, which blocks every publisher and on `mq.m7g.large` comes long before 8,000,000 messages (validate.md section 2 item 4). A message TTL (`message-ttl`, `x-message-ttl`, or a per-message expiration: JMS `setTimeToLive`, AMQP `expiration`) drops a waiting backlog unless the queue dead-letters it (name each such queue in the runbook), and a queue expiry (`expires`, `x-expires`) deletes a queue with no consumer for that long, messages included ([queue TTL](https://www.rabbitmq.com/docs/4.3/ttl#queue-ttl)). Before step 1, an expiry shorter than the time a queue goes without a consumer, from its import or last use (publishing is not use), is an unmet prerequisite. URL-encode the vhost and the queue name (`%2F` for `/`). Read the queue at most once a minute ([HTTP API](https://www.rabbitmq.com/docs/4.3/http-api-reference)), with the admin password, or the management token with OAuth 2.0 only, on curl's standard input, never on the command line ([provision.md](provision.md) step 6: `amq_auth | curl -K -` or `amq_token | curl -K -`).
- **Rollback:** write the exact commands for the user's deployment method. Migrated builds stop
  upstream first, each once the RabbitMQ queues it consumes, and any TTL delay queue that
  dead-letters into them, show `messages` at 0 (`messages_ready` and `messages_unacknowledged`),
  read as in the silent-loss watch until a stop time the user sets. Name each RabbitMQ queue
  still holding messages at that stop time, dead-letter queues included, for the user to replay
  or keep before the target is deleted. Pointing producers back includes moving an app's own triggers (HTTP
  requests, timers) back to its old instance.

  | Phase | Rollback |
  |---|---|
  | Before producers move | Stop the migrated builds. |
  | Producers moved, old consumers still run | Point producers back at ActiveMQ first; the migrated builds drain RabbitMQ, then stop. |
  | Old consumers stopped | Restart them on ActiveMQ first, then point producers back; the migrated builds drain RabbitMQ, then stop. |
  | Drain-first consumer and its upstream apps | Stop the producers that feed it, directly or through its upstream apps (not those apps), also where they feed other consumers. The migrated builds of it and its upstream apps drain RabbitMQ and stop, upstream first. Then their old builds run on ActiveMQ, downstream first, never beside a migrated one, and the producers point back last. |

## 3. Gate 4: approve the cutover plan

Ask the user to approve `cutover-runbook.md` explicitly. The message itself states in full,
never shortened to "special handling", the order of application groups, section 1's steps with
each drain-first consumer named and the "runs as two instances" list, and the rollback for
each phase and for each drain-first consumer. If the runbook still has placeholders, such as deployment commands only the user knows, list each one in the Gate 4 question, and say that the approval covers the sequence, the checks and the rollback, not the values the user fills in. When the user answers, record the question and answer in `decisions.md`, with that scope in the `Outcome:` line; write nothing there before the answer. Do not ask Gate 4 a second time for the filled-in values; ask it again only for steps marked not to run under Before you start, or for a consumer made drain-first.

## 4. When the old broker can be retired

This section also answers a direct request to delete or retire the old broker. Answer from this
text: look the broker up only with the user's go-ahead (read-only, rule 6), and never run
`delete-broker` or any other AWS write, even when asked. If the cutover is not finished and
proven, say the old broker is the rollback path (section 2) and advise keeping it until the
cutover has held for the period the user chose; give the checks below as what must be true first.

Tell the user it is safe to decommission an ActiveMQ broker when all of these hold (a
self-managed RabbitMQ source retires as the cutover section of [rabbitmq-source.md](rabbitmq-source.md) says instead):

- every queue it hosted (dead-letter queues included) shows `QueueSize` 0, and every durable
  subscription, offline ones included, shows Pending and Dispatched Queue Size 0 (section 2):
  after the cutover every one is offline, so on Amazon MQ for ActiveMQ
  `InactiveDurableTopicSubscribersCount` reaches 0 only when the user removes them, after this
  check; no scheduled message is still pending;
- it has had no client connections for the period the user chooses (cover at least one
  full business cycle, such as batch or month-end jobs);
- no retained messages are still needed;
- the user has kept the original `activemq.xml` (the output folder holds only its inventory,
  which cannot rebuild the broker) and `broker-metadata.json` if assess wrote one.

Deleting the broker is the user's action. Only for an Amazon MQ for ActiveMQ source, and an ID
whose `describe-broker` shows `EngineType` `ACTIVEMQ` (compare case-insensitively) and the
source's name (`Name` in `broker-metadata.json`, or the name the user gives when assess did not
read the broker), offer `aws mq delete-broker --broker-id <b-id> --region <R>`
([delete-broker](https://docs.aws.amazon.com/cli/latest/reference/mq/delete-broker.html)) but do
not run it ([Deleting an Amazon MQ broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-deleting-broker.html)).
A self-managed source, ActiveMQ or RabbitMQ, is shut down on the user's own hosts: offer no AWS
command.
Remind the user that a deleted broker and the messages still on it cannot be recovered: the
Amazon MQ API has no restore operation
([API resources](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/resources.html)).
