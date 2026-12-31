# Sub-skill: plan (stage 2)

> Loaded from [SKILL.md](../SKILL.md). Read [config-surfaces.md](config-surfaces.md) (where
> each setting goes, definitions rules, pitfalls) and
> [broker-parameters.md](broker-parameters.md) (parameters, sizing, cost) before starting.

**Goal:** define the target and get the user's approval of it. Writes files only and makes no
AWS writes. Besides public docs pages, it reads only the Region's public price list (no
credentials; [broker-parameters.md](broker-parameters.md) section 4) and, only with the user's
go-ahead, read-only CloudWatch peaks of an Amazon MQ for ActiveMQ source (section 1 there).

**Inputs:** the assessment from assess (run it first if it is missing). The verdict must be
Yes, or Maybe with every open item decided by the user; for a No, say what must change first
and stop. This holds when the user asks to skip ahead or to run end to end: ask for the open
items' decisions first. A feature the assessment did not find but the user has not confirmed
unused is possibly used: keep it as an open item under "Blockers and decisions needed" (section
6) until the user confirms ([assess.md](assess.md) section 10, "Features the scan did not find").

**Self-managed RabbitMQ source:** read the plan section of [rabbitmq-source.md](rabbitmq-source.md) before step 1. For this source, `convert_rabbitmq_definitions.py` builds `definitions.json` and `definitions-changes.json` in step 3, and queues keep their exported type and arguments except what `definitions-changes.json` lists. The `"arguments": {}` and per-queue dead-letter rules in steps 3 and 4 apply to ActiveMQ sources only.

**Outputs** (in `amq-rabbitmq-migration/<source-name>/`): `definitions.json`,
`create-broker.json`, `configuration.conf` (only when needed), `plan-inputs.json` and
`sizing-and-cost.json` (when Python is available), `migration-report.md`.

**Partial requests.** If the user asks only for the CreateBroker parameters or only for a cost
estimate, produce that part (steps 1, 5 and the relevant part of step 3) in chat, say the full
report and Gate 1 come before provisioning, and offer the rest.

## Contents

1. Ask for what the configuration cannot tell you
2. Map every setting
3. Generate the artifacts
4. Validate and self-check
5. Size the target and estimate cost
6. Write `migration-report.md`
7. Gate 1: approve the migration report
8. Pitfalls

## 1. Ask for what the configuration cannot tell you

Ask only for what is missing, in one message (details in
[broker-parameters.md](broker-parameters.md) section 1):

- **Workload:** peak connections, sessions, queues (including one per topic subscriber),
  message rate, typical and largest message size, consumers per session, peak backlog per
  queue. Per broker when several ActiveMQ brokers consolidate into one target.
- **Availability:** production (3-node cluster) or test/dev (single instance).
- **Network:** private (default) or public. Placeholders are fine at this stage.
- **Authentication:** recommend **OAuth 2.0** if the organization has an identity provider
  that issues JWTs; otherwise simple users with the password in AWS Secrets Manager. When you
  recommend OAuth 2.0, name the fallback plainly: simple username and password authentication,
  with the password in AWS Secrets Manager (the same applies to an admin user kept with
  `auth_backends.2 = internal`). If the user gives the CreateBroker admin user name, use it;
  plan does not wait for it (provision asks for it).

If the user cannot give workload figures, say that sizing rests on the configuration alone and
is less reliable.

## 2. Map every setting

For an ActiveMQ source, plan works from the inventory that the `Assessed:` entry in
`decisions.md` with the latest UTC time names; an inventory no such entry names is never used.
Without any entry, use the inventory that exists, and ask if both `inventory.json` and
`inventory-revision.json` do.

Route each inventory item to exactly one place on the target (broker settings, configuration or definitions) using the decision table in
[config-surfaces.md](config-surfaces.md) section 5. State each mapping and its reason as you
make it. Nothing silently disappears: every item lands in an artifact, under "Managed by
Amazon MQ", or under "Blockers and decisions".

## 3. Generate the artifacts

- `definitions.json`: all topology, following [config-surfaces.md](config-surfaces.md)
  section 4: durable queues with empty arguments and names exactly as the clients use them; a
  dead-letter exchange, DLQ queues, bindings and a dead-letter policy for every application
  queue; length limits and TTL as policies; placeholder user passwords and permissions scoped
  to each application's names (or no users with OAuth 2.0 only). For an Amazon MQ for ActiveMQ
  source read with describe-broker, the `Users` names in `broker-metadata.json` are the
  application users to recreate (assess.md section 2).
  Add one test queue for the migrate-clients smoke test: a durable `migration.smoketest` with `"arguments": {}`, added to the configure, write and read patterns of one application user, normally the first application to migrate (with OAuth 2.0 only, the matching scopes): an empty pattern becomes `^migration\.smoketest$`, and any other pattern `<old>` becomes `(?:<old>)|^migration\.smoketest$`, never with an empty alternative, such as a leading `|`, which matches every name. It is not an application queue and gets no dead-letter policy, so the validator WARN that names it is expected. List it in the report's next steps as a test queue to delete after cutover.
- `create-broker.json`: from the template and rules in
  [broker-parameters.md](broker-parameters.md) section 3, with the instance type from step 5
  once it is known, and the admin user name in `Users[0].Username` when the user gave one
  (else `CHANGE_ME_admin_user`).
- `configuration.conf`: only when an allowlisted key is needed: OAuth 2.0 (`auth_backends`,
  `auth_oauth2.*`), `max_message_size` above 512 KiB, `consumer_timeout` for long-running
  consumers, or another raised resource limit. Placeholders for every IdP URL.

## 4. Validate and self-check

**Deterministic path:** `python3 -I scripts/validate_definitions.py <dir>/definitions.json`.
Fix every ERROR and re-run until it exits 0. Show the WARNs and say what each means for the
user. Do not ask about a binding-end WARN here (a non-built-in `amq.*` end included): list each one in the Gate 1 message as a
decision (section 7; rule and options in [config-surfaces.md](config-surfaces.md) section 4, Binding ends), and record the answer in `decisions.md`. **Without Python:** apply the rules in config-surfaces.md section 4 by hand, and say
in the report that the definitions were not checked by the bundled validator and must be
validated before import.

Then check `create-broker.json` and `definitions.json` against this list. Fix anything that
fails, re-check, and put the final result (pass, or pass after a fix you describe) in the
report:

- [ ] `EngineVersion` is the latest version Amazon MQ recommends; not carried over from the source
- [ ] `HostInstanceType` is `mq.m7g.*`, from the sizing guidelines
- [ ] `DeploymentMode` `CLUSTER_MULTI_AZ` unless the user chose single instance
- [ ] `PubliclyAccessible` false unless the user chose public
- [ ] subnet count matches the deployment mode; every network value is a `CHANGE_ME_*` placeholder
- [ ] at most one admin user with a `CHANGE_ME_*` password placeholder, or none with OAuth 2.0 only; never `guest`
- [ ] no `definitions.json` user has the admin's name (`Users[0].Username` in `create-broker.json`): the import would change that user's password and tags ([broker source](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_auth_backend_internal.erl#L732-L799)); rename the application user. While the name is still `CHANGE_ME_admin_user`, this check is open: say so in the report; provision step 3 runs it once the name is set
- [ ] `Logs.General` true; `EncryptionOptions` set; maintenance window set; tags present
- [ ] every queue durable with `"arguments": {}`; no stream queues
- [ ] every application queue is covered by one dead-letter policy whose exchange, DLQ and binding exist and that sets `overflow: reject-publish`, its `dead-letter-strategy` and the replaced default's `max-length` if it has one ([config-surfaces.md](config-surfaces.md) section 4)
- [ ] no `ha-*` keys; no operator policies
- [ ] user permissions or OAuth scopes limited to the application's resources
- [ ] no real secrets or `password_hash` values anywhere

## 5. Size the target and estimate cost

Follow [broker-parameters.md](broker-parameters.md) sections 2 and 4. With Python, build
`plan-inputs.json` and run `python3 -I scripts/size_and_cost.py --input <dir>/plan-inputs.json [--prices <dir>/index.json] -o <dir>/sizing-and-cost.json [--secrets-prices <dir>/secrets-index.json]`,
then copy its instance, storage size and money figures exactly. If it has `input_warnings`, show
every entry to the user, fix the field name in `plan-inputs.json` and re-run before quoting any
size or cost (broker-parameters.md section 2). Give `sizing.range` as
broker-parameters.md section 2 says: both bounds hold the load with one node down, the upper
bound (or, when no size holds the load on its defaults, the largest size) is the
recommendation until a load test validates a smaller size, and no cost goes next
to the bounds; the cost figures describe the chosen size only. Put every `sizing.limits_to_raise` value of the chosen size in
`configuration.conf`. A smaller size the user load-tests takes its limits to raise and its
`StorageSize` from its entry in `sizing.smaller_sizes_to_validate` (`limits_to_raise` and
`storage_size_gb`; validate.md, sizing validation); quote the recommendation's node-failure headroom from `sizing.node_failure_headroom`. With simple authentication, or an admin kept with OAuth 2.0, set `secrets_manager.new_secrets` to the
secrets the plan creates (broker-parameters.md section 4); with OAuth 2.0 only (no `Users`), leave it out.
Without Python, follow the manual steps there and label the result. Use that
instance and `StorageSize` in `create-broker.json`. Phrase the instance only as the
sizing-guidelines recommendation.

## 6. Write `migration-report.md`

Plain language, for someone deciding whether to proceed. Show the reasoning for every line.

1. **Summary**: verdict in two sentences; blockers count; decisions count.
2. **Cannot be migrated** (from assess, repeated first).
3. **Direct mappings**: source setting -> where it goes on the target -> reason; dead-lettering
   as `at-least-once`, with `at-most-once` offered as the alternative (config-surfaces.md section 4).
4. **Approximate mappings**: source -> target -> what behaves differently.
5. **Managed by Amazon MQ**: dropped settings and why.
6. **Blockers and decisions needed**: each with options, and each option's doc link from
   [config-surfaces.md](config-surfaces.md) section 7.
7. **Client readiness**: readiness per application (READY / READY-WITH-CHANGES / BLOCKED), and
   the client settings every application needs ([client-quirks.md](client-quirks.md)).
8. **Target broker**: instance (as the sizing-guidelines recommendation), deployment mode,
   storage, network, authentication; the sizing reason and the node-failure headroom; the
   sizing range (`sizing.range`: the upper bound on the default limits, the lower bound on the
   maximum limits with its `limits_to_raise`), the rule to stay at the recommendation (the upper bound, or the largest
   size when no size holds the load on its defaults) until a load test validates a smaller size, and the offer to plan that sizing validation. No cost here.
9. **Estimated monthly cost**: before and after, the change in USD and %, the formula, the
   basis (Region, USD on-demand list price, offer file date and URL, hours per month), or with
   no figure the pricing links and `cost.calculator_inputs`, and any
   consolidation note. With simple authentication, or an admin kept with OAuth 2.0, the Secrets Manager line (`cost.secrets`)
   as its own line, with API calls named and not estimated
   ([pricing](https://aws.amazon.com/secrets-manager/pricing/)); none with OAuth 2.0 only (no `Users`). Unless the user chose the new broker as the test broker
   ([validate.md](validate.md) section 2), also the estimated monthly cost of a pre-production
   broker of the same type. No credits, discounts or incentives; refer those to the AWS
   account team.
10. **Self-check results** (step 4) and the validator output, or "not checked by the bundled
    validator". Include a **count reconciliation**: for every count that differs between the
    assessment and the artifacts (for example 4 queues in `activemq.xml` but 10 in
    `definitions.json` because each gets a DLQ, or 3 access-control entries becoming 2 users
    with permissions), say why in one line. Check that the queue, exchange and virtual host
    counts in `plan-inputs.json` match `definitions.json`, and re-run sizing if they do not.
11. **Accepted differences**: each behavior that will differ (for example no client-side
    redelivery back-off, synchronous sends without publisher confirms, priority semantics,
    browser requeue). Validate and cutover measure "behaves the same" against this list.
12. **Next steps**: provision (Gate 2), client migration (Gate 3), validation, cutover (Gate 4).

## 7. Gate 1: approve the migration report

Run steps 4 and 5 (`validate_definitions.py` and `size_and_cost.py`, with Python) before this
message, also when the request is mostly about names or the admin user: the message carries
their results.
Present the report first, in chat: the summary, blockers and decisions, target broker, cost and
accepted differences, then list the artifact files as supporting detail. The user approves the
report, not the files one by one; this is the only question of the stage, so put every open
decision into this one message, including each binding-end WARN from step 4 with its options
(config-surfaces.md section 4, Binding ends). Ask the user to review `migration-report.md` and approve it explicitly: say that the approval
includes the accepted differences in section 11, then end with the gate line (SKILL.md rule 2). When the user answers, record the question and answer in `decisions.md`; write nothing there before the answer. Do not move to
provision without a clear yes. If the user changes anything, regenerate the affected
artifacts, re-run steps 4 and 5 and ask again. For a self-managed RabbitMQ source, still ask for the explicit yes in the
first Gate 1 message; when an answer changes `definitions.json`, show the regenerated files and
ask again ([rabbitmq-source.md](rabbitmq-source.md), Plan).

## Pitfalls

- **406 PRECONDITION_FAILED** after cutover usually means a queue was imported with `x-*`
  arguments that the client's re-declare does not match. The validator warns about this;
  never suppress it.
- Never carry the source's engine version, instance family or size into the target.
- `consumer_timeout` and `heartbeat` go in the configuration, not in `definitions.json`.
- Never put `setDeliveryDelay` or a delayed-message exchange in the plan; Amazon MQ for RabbitMQ offers
  neither.
