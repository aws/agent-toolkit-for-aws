<!-- markdownlint-disable MD033 -->

# Self-managed RabbitMQ sources

> Loaded from [SKILL.md](../SKILL.md) together with the stage file, when the source is a self-managed RabbitMQ cluster. Read the section for the current stage.

The stage files still set the stages, gates, `decisions.md` entries, file names and section orders. For a self-managed open source RabbitMQ 4.3.x cluster, these stage-file sections are replaced; everything else in the stage file applies, with the additions in this file's section for the stage:

| Stage | Replaced in the stage file |
|---|---|
| assess | [assess.md](assess.md) sections 2 to 6 and 9 (intake, questions, scope, protocols, features, verdict rules, readiness); sections 1, 7, 8 and 10 apply |
| plan | [plan.md](plan.md) sections 1 to 3, the self-check list and the fix-every-ERROR rule of section 4, and the content of the section 6 report parts; sections 5 (with Limits and sizing) and 7 apply |
| provision | none |
| migrate-clients | [migrate-clients.md](migrate-clients.md) section 2 (the recipe), the JMS checks of section 4 and the Pitfalls; sections 4 and 5 keep their shape with this file's contents |
| validate | the JMS client checks of [validate.md](validate.md) section 1 for AMQP apps (a JMS app keeps the `setTrustedPackages` check) |
| cutover | [cutover.md](cutover.md) section 2's ActiveMQ `QueueSize` drain check (the `rabbitmqctl list_queues` drain check here), its rollback to ActiveMQ (the rollback here, with the source as the old broker) and section 4 (Retiring the source cluster here); sections 1 to 3 apply otherwise, with this file's strategy, preconditions and sequence points |
| feedback | none |

AWS facts come from the public page linked next to each one, as checked on 2026-10-26 and 2026-10-27 unless the fact gives its own date (Dated snapshots in SKILL.md), and RabbitMQ facts from the linked docs and source. Read the page when an answer depends on a number.

## Contents

1. Assess (stage 1): scope and source version, inputs and the first command, questions, running the validator, validator findings, verdict rules, readiness, caveats, `assessment.md`
2. Plan (stage 2): inputs, questions, definitions from convert, policy and vhost edits, change entry rules, Gate 1 topology decisions, `rabbitmq.conf` key map, `advanced.config` and plugins, authentication, limits and sizing, network, self-check, `migration-report.md`, accepted differences, the user's own actions
3. Provision (stage 3): user prerequisites, security group and pre-flight, the import, the bootstrap admin, configuration and reboots, encryption and logs, authentication backends
4. Migrate clients (stage 4): backup check, one diff per application with the library recipes, Gate 3, checks after applying, summary, pitfalls
5. Validate (stage 5): artifact checks, broker read-back, `test-plan.md`, hand-over
6. Cutover (stage 6): strategy, preconditions, sequence, `cutover-runbook.md`, retiring the source cluster
7. Feedback (stage 7)

## Assess (stage 1)

The table at the top of this file says what this section replaces in [assess.md](assess.md). The stage stays read-only: it changes nothing on the source or in AWS. Never name an instance type or a cost in the assessment, not even to say that the load fits one; plan does both.

### Scope and source version

This path covers a self-managed RabbitMQ cluster on the open source build, version 4.3.x, with any number of nodes. The target is a 3-node Amazon MQ for RabbitMQ broker (`CLUSTER_MULTI_AZ`) on the latest 4.x engine (4.3 today) on `mq.m7g`.

Read the version and build from the export's `rabbitmq_version`, `product_name` and `product_version` fields, which the count command below prints, or from `rabbitmq-diagnostics server_version`. If the export has no version, or its `product_name` names a commercial build, confirm with the user. Check scope before any other finding. Out of scope comes first and ends the assessment: give the reason and what would change it, and no other verdict. Write the verdict line as `Verdict: Out of scope`, never as a No.

| Source | Result | What to say |
|---|---|---|
| Open source RabbitMQ 4.3.x | In scope | Continue with this section |
| RabbitMQ 3.x, 4.0, 4.1 or 4.2 | Out of scope | This skill covers RabbitMQ 4.3.x sources only. Once the cluster runs 4.3, assess it again |
| RabbitMQ 4.4 or later | Out of scope | Amazon MQ for RabbitMQ offers 4.3 and 4.2 ([RabbitMQ 4 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)), so this source would move to an older version. This skill covers 4.3.x sources only |
| Tanzu RabbitMQ that uses commercial features, such as the JMS queue type or warm standby replication | Out of scope | This skill covers the open source build. Amazon MQ for RabbitMQ documents the RabbitMQ JMS client, not the JMS queue type ([JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html)) |
| An Amazon MQ for RabbitMQ broker | Out of scope | This path moves self-managed clusters. See [upgrading the engine version](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/upgrading-brokers.html) instead |

There is no table of version changes. A 4.3.x source already has the 4.1 to 4.3 changes, such as the `frame_max` minimum of 8192 and the 4.3 denial of transient non-exclusive queues and global QoS.

### Inputs and the first command

The target has no host access and no node CLI: no `rabbitmqctl`, `rabbitmq-diagnostics`, `rabbitmq-plugins` or `rabbitmq-queues`. Clients reach only the AMQPS port, the management HTTP API and the optional Prometheus endpoints ([listener ports](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/working-with-rabbitmq.html), [Prometheus metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-prometheus-metrics.html)). So collect from the source now everything that assess and plan need, with commands the user runs on a source node.

The first command, before anything else:

```bash
rabbitmqctl list_deprecated_features --used
```

RabbitMQ 4.3 denies some deprecated features by default, such as transient non-exclusive queues, global QoS, the queue master locator and AMQP 1.0 v1 addresses ([4.3.0 release notes](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/release-notes/4.3.0.md)). A 4.3 source uses one only when a `deprecated_features.permit.*` key permits it. That key is not among the Amazon MQ for RabbitMQ [configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html), so each feature the source uses is a must-change item for the apps that use it. On 4.3 the output can list only transient non-exclusive queues ([`list(used)`](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_deprecated_features.erl#L375-L384)): find the others from the `deprecated_features.permit.*` keys in the `read_rabbitmq_conf.py` output, and search the app code for each one permitted.

| Input | How the user gets it | Why |
|---|---|---|
| Definitions export of the whole cluster | `rabbitmqctl export_definitions '<file>'`, or `GET /api/definitions` on a running node | Topology, users, permissions, policies, parameters and version. It holds password hashes, so it is sensitive |
| `rabbitmq.conf` and every `conf.d` file | a copy from one node, if all nodes match. `rabbitmqctl status` lists the files under Config files in the order the node reads them, after any `advanced.config` ([status](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_config.erl#L36-L43)). By default that is `rabbitmq.conf`, then the `conf.d/*.conf` files sorted by name in byte order ([load order](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbitmq_prelaunch/src/rabbit_prelaunch_conf.erl#L215-L224)). Pass them to `scripts/read_rabbitmq_conf.py` in that order | Settings to translate key by key. The node parses the files in that order ([parsing](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbitmq_prelaunch/src/rabbit_prelaunch_conf.erl#L287)). When a key repeats, in one file or across files, the last value wins. They can hold secrets, such as `default_pass` |
| `enabled_plugins` | the file, or `rabbitmq-plugins list -E -m` | A plugin outside the Amazon MQ for RabbitMQ list blocks the apps that need it |
| Node count | the user's answer to the first question, or `rabbitmqctl cluster_status` | The export lists no nodes |
| Whether `advanced.config` exists and what it sets, and the client list | the user | Neither is in the export. Static shovels live in `advanced.config` |

### Ask for what the export cannot show

Ask in one short message, and only for what the files do not show:

1. **Clients:** each app with its language, client library and version, such as Java amqp-client, Spring AMQP, pika, Celery, .NET, amqplib, amqp091-go, an AMQP 1.0 library or the RabbitMQ JMS client.
2. **Protocols** each app uses: AMQP 0-9-1, AMQP 1.0, JMS, streams, MQTT, STOMP, or MQTT and STOMP over WebSockets.
3. **Build:** open source or Tanzu RabbitMQ, and any commercial feature in use. Confirm it even when the export's `product_name` says, because operators can change that field.
4. **Node count**, if `cluster_status` was not run and the user has not given it.
5. **What the export leaves out:** static shovels, local random exchanges, message interceptors, other `advanced.config` settings, and operator policies when the export has no `operator_policy` parameters (`rabbitmqctl list_operator_policies` per vhost, or `GET /api/operator-policies`).
6. **Backlog:** the steady peak of waiting messages as one copy of the data, which is the sum of message bytes over all queues. Not the disk used on each node.
7. **Largest message:** `rabbitmq-diagnostics message_size_stats` shows the spread of sizes.
8. **Per app:** producer, consumer or both; the apps it depends on; whether it needs strict ordering or must never have two builds consuming at once (an exclusive or single active consumer, a singleton); how it retries; any dead-letter queue backlog left to drain. Cutover uses these answers.
9. **Authentication:** the backends in use; which CA signs the OAuth 2.0 identity provider's certificate; whether the LDAP or HTTP auth server is reachable from the public internet.
10. **TLS and compliance:** whether each client library supports TLS 1.2, and whether a compliance rule requires encryption between broker nodes.

With thin input (no export and no files), give no verdict, not even a provisional one, and ask every item. Say which answers would change the verdict: streams, MQTT or STOMP clients, the delayed message exchange, a plugin outside the Amazon MQ for RabbitMQ list, or an identity provider behind a private CA. If the user cannot answer an item or give an input, such as the export, continue and list it under Could not check, with the verdict the other inputs support (on thin input, still none). Do not ask again for an item the user said they cannot give. Plan, not assess, asks for sizing figures such as connections per node.

### Run the validator on the export

**With Python 3.10 or later**, run the validator on the user's export, read from its own path. It prints INFO, WARN and ERROR lines, then a `RESULT:` line, and writes no file:

```bash
python3 -I scripts/validate_definitions.py --source rabbitmq '<export.json>'
```

- A raw export with password users exits 1, because each of them carries a `password_hash`. RabbitMQ exports a user without a password with an empty `password_hash`, and the validator gives that user WARN `has no password` instead. Assess raises the "Users without a password" Maybe item from that WARN. An export with no password users, such as one for OAuth 2.0 only or for certificate users, exits 0 unless another finding is an ERROR. Neither exit 0 nor exit 1 is a verdict: take each finding's effect from the table below, WARN lines included. Exit 2 prints one `FATAL:` line: the export is unreadable, over 10 MiB, nested too deeply to parse, holds NaN, Infinity or a number too large for a float, or is not a definitions document. Ask for a fresh export from a running node, unless the line is `FATAL: this script needs Python 3.10 or later`, which counts as no Python. Convert has a lower limit of 64 levels of nesting, which step 2 under Definitions from convert covers. `FATAL: cannot check the input file` is a fault in the validator, so stop and report it. A run that does not finish points to a policy pattern that backtracks heavily, such as `^(a+)+$`: its matching time doubles with each character of a queue name, so a long name can take hours. Stop the run and ask the user to simplify the pattern. A fresh export does not fix one over 10 MiB, so ask instead for an export without the objects of some apps, as "Readiness per application" below describes for a blocked app.
- Never open `rabbitmq.conf`, a `conf.d` file or `enabled_plugins` yourself. Run `python3 -I scripts/read_rabbitmq_conf.py --rabbitmq-conf '<rabbitmq.conf>' [--rabbitmq-conf '<conf.d file>']... --enabled-plugins '<enabled_plugins>'` on the user's paths. Put `--rabbitmq-conf` before each file, `rabbitmq.conf` first and then the `conf.d` files in read order. Map its JSON with the key map and plugin table of the plan section. A setting with `value_hidden` gives only its key: use the key name, and never ask for or guess the value. List the `problems` line numbers under Could not check. A file with `include_lines` above 0 includes other files, which the reader does not read. Ask the user for the included files and pass each with its own `--rabbitmq-conf`. On exit 2, ask the user to fix the file the `FATAL:` line names. The reader shows a value only for a key that a key map row names, other than "any other key", and hides only obvious secrets. It hides the value of a key whose name holds `pass`, `pwd`, `secret`, `token`, `credential`, `cookie`, `access_key`, `private_key`, `api_key`, `signing_key`, `store_key`, `authorization`, `verifier` or `assertion` (the two-word ones also with `-`, `_`, `.`, a blank or nothing between the words), or a secret stem such as `apiKey`, `account.key`, `authCode`, `x-auth`, `session-id`, `ticket` (as a whole part, so `ticketExchange` shows), `jwt`, `signature` or `hmac`, or ends in `sig` or `pw`. It also hides a value that holds `encrypted:`, a PEM block, a `:` before an `@` (a user and password, or a token, before a host), `Bearer` or `Basic` before a credential, a JWT, or a `name=value` or `name: value` parameter whose name holds one of those words, `signature`, `jwt`, `bearer`, `hmac`, `ticket` or a session id, or a secret stem such as `apiKey`, `account.key`, `authCode` or `x-auth`, or ends in `sig` or `pw`, or is only `key`, `code`, `auth`, `otp`, `totp`, `pin` or a session id, plain or after a dotted part (`x.code`), as it is or %-decoded once. A key under `..._params.` is such a parameter. A name such as `routing_key`, `errorCode`, `needClientAuth` or `socket.keyStore` is not a secret, so its value shows. Any other value of a key map key shows, a URL's path and query included, and so does a secret in base64 or another encoding. When `may_contain_secrets` is set, tell the user, in one line, which keys may hold a secret (by name, never a value), that the reader hides only obvious secrets, and that a secret in a file they share with you is exposed to you: ask them to keep secrets out of shared files and to rotate any they shared. A place with `shown: true` has its value in the output, and it may be a secret: never repeat or write it. A node name such as `rabbit@host` still shows. Never repeat or write a value that may be a secret: a password hash, a hidden value, or such a value in the export, as in a shovel or federation link. Write `<redacted>` in its place.
- Never copy the export, `rabbitmq.conf` or `enabled_plugins` into the folder, and save no copy of them.
- Count the objects for `assessment.md` with this command. It reads UTF-8 with or without a byte order mark, as the validator does. It prints the version fields, the `cluster_name` value, counts, and the names of vhosts, users, operator policies and parameters, never a password hash, permission or other parameter value. A name with a `:` before an `@` (a `user:password@` part, or `://` before an `@`) prints as `<redacted>`, also where a section groups its counts by vhost; several such vhosts then share one `<redacted>` count, which is their sum, and the `vhosts` line lists each of them:

```bash
python3 -I -c '
import collections, json, sys
d = json.load(open(sys.argv[1], encoding="utf-8-sig"))
def r(v):
    v = str(v)
    return "<redacted>" if "@" in v and ":" in v[: v.rfind("@")] else v
print({k: d.get(k) for k in ("rabbitmq_version", "rabbit_version", "product_name", "product_version")}, "cluster_name", [r(p.get("value")) for p in d.get("global_parameters") or [] if p.get("name") == "cluster_name"])
def count(section, key, names=False):
    found = collections.defaultdict(list)
    for x in d.get(section) or []:
        found[r(key(x))].append(r(x.get("name")))
    print(section, len(d.get(section) or []), {k: v if names else len(v) for k, v in sorted(found.items())})
count("vhosts", lambda v: "names", True)
count("users", lambda u: u.get("tags") or "no tags", True)
count("queues", lambda q: q.get("type") or (q.get("arguments") or {}).get("x-queue-type") or "no type")
count("exchanges", lambda e: e.get("type"))
for s in ("bindings", "policies", "topic_permissions"): count(s, lambda x: x.get("vhost", "/"))
count("operator_policies", lambda x: x.get("vhost", "/"), True)
count("parameters", lambda p: p.get("component"), True)
count("global_parameters", lambda p: "names", True)
perms = d.get("permissions") or []
print("permissions", len(perms), "with .* for configure, write and read:", sorted({r(p.get("user")) for p in perms if all(p.get(k) == ".*" for k in ("configure", "write", "read"))}))
' '<export.json>'
```

**Without Python**, read the export by hand with the How you know columns of the verdict tables below, and say the findings were read by hand, not checked by the bundled validator. Ask the user to list the `rabbitmq.conf` and `conf.d` keys and the enabled plugins, without their values, and never open those files.

### Validator findings

Key on the phrase. It appears in the message after any object name, count, key or value. `<x>` stands for a value, and `...` for a list of names. Assess gives the verdict a blocker adds, or the Gate 1 item of a Maybe item. Plan gives the converter rule that fixes it, the Gate 1 item, a fresh export, or rule N of Policy and vhost edits. Under the five labels of assess.md section 2, a blocker is a Blocker, a Maybe item is Needs discussion, and a fix by the converter or a rule Maps, unless it changes what the apps see: the converter's `transient-queue` and `log-exchange-binding`, a policy rule whose Record line says the queues now behave differently, or quorum queues kept at 3 replicas for a larger source. Those are Approximated, each with the change in one line.

| Finding | Assess | Plan |
|---|---|---|
| ERROR `rabbitmq_version is "<v>"; the skill moves RabbitMQ 4.3.x only` | Out of scope | None |
| WARN `which this validator cannot read`, WARN `product_name is "<v>", not RabbitMQ` | Confirm the version and build with the user (question 3) before any verdict | None |
| WARN `the file has no queues, exchanges, bindings or policies`, WARN `no vhosts section` | No verdict: ask for a whole-cluster export from a running node | Fresh export |
| ERROR `have a null or non-string vhost` (a binding's vhost included), ERROR `field(s) have the wrong type`, such as a list or object as a policy's `definition.dead-letter-exchange`, ERROR `policy priority(ies) are not integers`, ERROR `has invalid destination_type`, ERROR `has destination_type 'exchange' but`, ERROR `has destination_type 'queue' but`, ERROR `a source must be an exchange name` | No verdict: the export was edited or built by hand. Ask for a fresh export | Fresh export |
| WARN `binding source exchange '<x>' (vhost '<v>') is not declared and is not a built-in`, WARN `binding destination exchange '<x>' (vhost '<v>') is not declared in this file`, WARN `binding destination queue '<x>' (vhost '<v>') is not declared in this file` (a JMS-client exchange included, whose WARN also says `is created by the JMS client only when it first connects`; each WARN names the binding: source, destination, vhost and routing key) | None | A Gate 1 decision for each, with the options in [config-surfaces.md](config-surfaces.md) section 4, Binding ends; unresolved, the import fails with HTTP 400 `resources_missing` |
| ERROR `default_queue_type is stream` or `is not a queue type`, ERROR `exchange(s) are super streams`, ERROR `stream queues are not supported`, ERROR `comes from the event exchange plugin` | Blocker, No. Amazon MQ for RabbitMQ does not support streams ([version management](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)); an untyped queue in a stream-default vhost points to that vhost's ERROR | None |
| WARN `queue(s) hold MQTT or STOMP sessions` | None for the queues: they import as ordinary queues but are left orphaned, because Amazon MQ for RabbitMQ offers neither MQTT nor STOMP. They are MQTT or STOMP evidence, so ask which apps still use those protocols; such a client is a blocker (Clients row under No as-is) | Converter: `mqtt-queue`, `stomp-queue` (kept). List each queue for deletion after cutover, or skip it |
| ERROR `exchange '<n>' has type '<t>', which Amazon MQ for RabbitMQ does not offer` | Blocker, No. For `x-local-random`, Maybe, decided in assess | For `x-local-random`, an export with the new type |
| ERROR `invalid x-queue-type '<t>'` | Out of scope for `jms`, a Tanzu queue type. Else Blocker, No | None |
| WARN `is not a built-in exchange, and the import skips every exchange whose name starts with 'amq.'` (it names the binding) | None. The import never creates such an exchange, so the binding can never import: HTTP 400 `resources_missing`, and only routing through it is lost ([config-surfaces.md](config-surfaces.md) section 4, Binding ends). A Gate 1 decision: rename the exchange or remove the binding, never confirm that it exists | Converter: `reserved-name` |
| WARN `default_queue_type is classic` (from `metadata` or the vhost's top-level field) | None | Converter: `vhost-default-queue-type` |
| ERROR `user 'guest' is not supported` | None | Converter: `guest-user` |
| ERROR `user(s) carry a password_hash`, WARN `has a literal password that is not a CHANGE_ME placeholder` | None | Converter: `placeholder-password` |
| ERROR `binding source exchange 'amq.rabbitmq.log'` | None | Converter: `log-exchange-binding` |
| ERROR `argument x-queue-mode is not supported`, ERROR `x-queue-version is <v>, and RabbitMQ 4.3 accepts only 2`, ERROR `argument x-queue-master-locator is rejected` | None | Converter: `removed-queue-argument`. Gate 1 item 2 for `x-queue-mode` |
| ERROR `durable is <v>; RabbitMQ 4.3 rejects queues` | None | Converter: `transient-queue` |
| WARN `user(s) have CHANGE_ME placeholder passwords`, WARN `has no permissions entry`, WARN `permissions reference user`, WARN `permissions for '<u>' target vhost`, WARN `jms.* exchanges are created by the RabbitMQ JMS client`, WARN `x-quorum-initial-group-size is <n>`, INFO `queue(s) keep queue arguments from the source export` | None | None |
| WARN `has no password; it keeps the sign-in method` | Maybe | Authentication map |
| WARN `has tag(s) [...]; Amazon MQ supports the administrator` | Maybe, Gate 1 item 7 | Apply the answer |
| WARN `binding(s) from amq.rabbitmq.trace` | Maybe: firehose tracing | Kept. The plugin table makes tracing a Gate 1 decision |
| WARN `durable classic queue(s) (...) are not replicated`, WARN `queue(s) have no type` | Maybe, Gate 1 item 1 | `--quorum` for each queue the user moves |
| WARN `queue(s) set x-max-priority` | Maybe, Gate 1 item 3 | `--quorum` if the user moves it |
| WARN `sets federation-upstream,` or `sets federation-upstream-set,`, WARN `runtime parameter '<n>' (<component>): check the Amazon MQ plugin restrictions` | Maybe, Gate 1 item 5 | Rule 1 for the policy keys. Converter: `shovel-or-federation` |
| WARN `'operator_policies' present` | Maybe, Gate 1 item 6 | Converter: `operator-policy` |
| WARN `runtime parameter(s) (...); the converter keeps only integer vhost-limits` | Maybe for each entry that is not an integer `vhost-limits`: Gate 1 item 5 for `federation-upstream-set`, item 6 for `operator_policy`, else confirm it can go. None when all are integer `vhost-limits` | Converter: `runtime-parameter`, `shovel-or-federation` for shovel and federation, or `operator-policy` for `operator_policy`, except integer `vhost-limits` |
| WARN `'global_parameters' present` | None. A global parameter name in the count output that starts with `mqtt` or `stomp`, such as `mqtt_port_to_vhost_mapping`, is MQTT or STOMP evidence, a blocker | Converter: `global-parameter`, or `cluster-name` for `cluster_name` and `internal_cluster_id` |
| ERROR `contains classic-mirroring keys`, ERROR `sets queue-master-locator`, ERROR `sets queue-mode and applies to`, WARN `queue-mode has no effect`, WARN `sets queue-version`, WARN `is not in the known-safe list` | None | Rule 1. Check any other unknown key on 4.3 |
| ERROR `has an empty definition` | None | Rule 2 |
| WARN `sets overflow reject-publish-dlx` | None | Rule 3 |
| WARN `sets dead-letter-strategy at-least-once without overflow` | None | Rule 4 |
| WARN `needs a priority above 1` | None | Rule 5 |
| WARN `replaces the Amazon MQ default policies` | None | Rule 6 |
| WARN `Amazon MQ adds its default policies to vhost '/' only` | None | Rule 7, Gate 1 item 8 |
| WARN `policy match(es) on a queue type that apply-to excludes`, WARN `pattern cannot be checked` | None | Rule 8 |
| WARN `match two or more policies at the same top priority` | None | Converter: `policy-tie` |
| ERROR `<key> is <v>, but the import accepts only an integer` | None | For `CHANGE_ME_max_length`, run convert with `--target-instance` (rule 6). Else fix the value |
| WARN `dead-letter-exchange '<x>' is not declared in this file`, WARN `no policy or queue argument sets a dead-letter exchange`, WARN `queue(s) get no dead-letter exchange` | None: warning 3 | Gate 1 item 4 |

### Verdict rules

Apply these in order. The first match decides: Out of scope, then No verdict, then No (said "No as-is"), then Maybe, then Yes. A finding whose effect is to confirm the version and build comes first: confirm them, then apply the order. Take each validator finding's effect from the findings table. A finding with no assess effect does not change the verdict: report it in the inventory, and plan acts on it. Base each finding on the validator output, the `read_rabbitmq_conf.py` output, or the user's answers, and say which. In your reply and in `assessment.md`, name each queue, exchange, policy, operator policy, shovel or federation upstream that a blocker or open item comes from, as the export names it, for example "the shovel `<name>`". A count or a type alone, such as "1 shovel" or "the federation upstream", does not name it.

**No as-is.** Each of these blocks the apps that depend on it:

| Finding | How you know | Why | What would change it |
|---|---|---|---|
| Stream queues or super streams, or another queue type that is not classic or quorum | queues of type `stream` or another type in the export | Amazon MQ for RabbitMQ does not support streams ([version management](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)) | Redesign them on quorum queues, or keep them on a broker that offers streams |
| Clients on the stream protocol, MQTT, STOMP, Web MQTT, Web STOMP, or any protocol other than AMQP 0-9-1, AMQP 1.0 and JMS | `rabbitmq_stream`, `rabbitmq_mqtt`, `rabbitmq_stomp`, `rabbitmq_web_mqtt` or `rabbitmq_web_stomp` in `enabled_plugins`; the client list | Amazon MQ for RabbitMQ supports AMQP 0-9-1, AMQP 1.0 and JMS, over TLS only ([supported protocols](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-supported-protocols.html)). It listens on 5671, plus 443 and 15671 for management ([listener ports](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/working-with-rabbitmq.html)) | Keep these clients on a broker that offers their protocol, or move them to AMQP |
| Delayed message exchange | exchanges of type `x-delayed-message`; `rabbitmq_delayed_message_exchange` in `enabled_plugins`; a JMS app that calls `setDeliveryDelay` | The plugin is not on the [Amazon MQ plugin list](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html), and Amazon MQ for RabbitMQ does not support `setDeliveryDelay` ([JMS support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-jms-support.html)) | A per-queue message TTL (`message-ttl` policy) plus dead-letter pattern for a fixed delay per queue (a per-message TTL expires only at the queue head, [ttl](https://www.rabbitmq.com/docs/4.3/ttl#message-ttl-applied-retroactively); on a quorum queue, with at-least-once dead-lettering, [config-surfaces.md](config-surfaces.md) section 4), or an external scheduler. The 4.3 quorum queue delayed retry only backs off redeliveries |
| Another plugin outside the Amazon MQ for RabbitMQ list that an app depends on, such as sharded queues, the event exchange, the recent history exchange, or a community or custom plugin | `enabled_plugins`; exchange types such as `x-recent-history`; the user | Amazon MQ for RabbitMQ offers a fixed plugin list and runs no custom plugins | Remove the dependency first |
| An OAuth 2.0 identity provider whose server certificate comes from a private CA | the user | Amazon MQ for RabbitMQ does not support a certificate issued by a private CA ([OAuth 2.0](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html)) | Give the identity provider a certificate from a public CA |
| A steady backlog above 497.85 GB (about 463 GiB), as one copy | the user | Checked 2026-11-06: the largest disk per node is 500 GB, and publishers block below 2 GiB of free disk, so `size_and_cost.py` fits no size above it ([instance types](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html)). Each node holds a full copy of every quorum queue | Shrink the steady backlog |
| Messages above 128 MiB | the user | 128 MiB is the highest `max_message_size` ([maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)) | A claim check: the payload in Amazon S3, a reference in the message |

An enabled plugin outside the Amazon MQ for RabbitMQ list, such as a protocol, delayed message or event exchange plugin, counts as used until the user confirms that nothing uses it. Then it is dropped and listed under Managed by Amazon MQ. The `x-modulus-hash` exchange type is in RabbitMQ 4.3 core, so it needs no sharding plugin ([RabbitMQ 4.3 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html)).

**Maybe.** Each of these is an open decision. Most are answered at Gate 1 in plan; the user can also answer them here:

| Finding | How you know | The decision |
|---|---|---|
| Durable classic queues | queues of type `classic` in the export | Per queue: it needs durability, so it moves to quorum; or it does not, so it stays classic. Amazon MQ for RabbitMQ classic queues are not replicated, and AWS says they are not guaranteed to be durable in all cases ([RabbitMQ 4 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)) |
| Priority queues | the `x-max-priority` queue argument | Keep a classic priority queue classic, or move it to quorum, which gives strict priority with up to 32 levels, so lower priorities can starve. AWS and RabbitMQ docs describe `x-max-priority` on 4.3 quorum queues differently, so the user accepts a delivery order test in validate |
| The source's own shovels and federation links | shovel and federation parameters and policies in the export; static shovels from the user | Not migrated: convert removes the parameters and the policy keys (Policy and vhost edits rule 1). The user recreates them during cutover as dynamic shovels or federation upstreams, at the step the Cutover section gives for each direction, or drops them. Amazon MQ for RabbitMQ supports dynamic shovels only ([plugins](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html)) |
| Operator policies | `operator_policy` parameters in the export, or the user's list | Unlock operator policy changes in the configuration and recreate each one by hand after creation, or drop it |
| Local random exchanges | exchanges of type `x-local-random`; the user | Not supported, because the nodes sit behind a network load balancer ([RabbitMQ 4 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)). Pick another exchange type in assess, before plan: the validator stops the import while the export holds one, so the user changes the type in the export and in the apps first |
| Plugins the Amazon MQ for RabbitMQ list does not name, such as `rabbitmq_top`, `rabbitmq_trust_store` or `rabbitmq_tracing`, and firehose tracing | `enabled_plugins`; bindings from `amq.rabbitmq.trace` in the export | Once the user confirms that nothing depends on them, they are dropped and listed under Managed by Amazon MQ. If an app depends on one, it is a No as-is finding |
| Users with tags other than `administrator`, `management`, `monitoring` and `policymaker` | the user list in the export | Amazon MQ for RabbitMQ documents only those four tags ([broker users](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-simple-auth-broker-users.html)). Keep, change or drop each tag at Gate 1 |
| Users without a password | the validator WARN `has no password`, one line per user whose `password_hash` is empty or missing | They sign in another way, such as client certificates or another backend. Map that method with the authentication map in plan |
| Queues without a type, and runtime parameters other than shovel and federation | the export | A queue with no type becomes a quorum queue on Amazon MQ for RabbitMQ, so confirm the type each one needs. Convert drops other runtime parameters, except integer `vhost-limits`, so confirm that each one can go or is recreated |
| Message interceptors | `message_interceptors.*` keys in `rabbitmq.conf` | Not supported ([RabbitMQ 4 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)). The app sets those headers itself, or stops relying on them |
| `advanced.config` settings with no documented equivalent | the user | Drop each one, or find an allowlisted key or runtime parameter that covers it |
| An LDAP or HTTP auth server not reachable from the public internet | the user | The [LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html) and [HTTP auth](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/http-for-amq-for-rabbitmq.html) pages require a public server. [Private networking](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/private-networking.html) reaches a private LDAP or OAuth 2.0 identity provider, and names no HTTP auth path. Choose public exposure over TLS, private networking, or another method |
| UAA as the OAuth 2.0 identity provider | `management.oauth_client_secret` in `rabbitmq.conf`; the user | Amazon MQ for RabbitMQ does not support UAA ([OAuth 2.0](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html)). Choose another identity provider |
| A custom auth backend | `enabled_plugins`; `auth_backends.*` in `rabbitmq.conf` | Choose a supported method: internal users, LDAP, OAuth 2.0, HTTP auth or x.509 client certificates |
| Certificate-only (strict mTLS) management access | `management.ssl.fail_if_no_peer_cert = true` | Not supported for the management API ([mTLS](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-mtls.html)). Accept password or token login for management |
| A compliance rule that requires encryption between broker nodes | the user | Amazon MQ for RabbitMQ clustered brokers do not support inter-node encryption. Replication traffic stays in the broker VPC, and traffic between AWS data centers is encrypted at the physical layer ([data protection](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/data-protection.html)). The user's compliance owner decides |
| Messages between 512 KiB and 128 MiB | the user | The maximum message size is configurable: `max_message_size`, 512 KiB by default, up to 128 MiB ([maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)). Raise it for messages up to 1 MB; above that, the [performance best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html) recommend messages under 1 MB, so offer a claim check first (the payload elsewhere, a reference in the message; [assess.md](assess.md) section 7) |

A Maybe lists every open item with the answer or change that resolves it. List one item per named object. A classic priority queue is one item, and a policy that sets `federation-upstream` belongs to the item of its upstream. Record each answer as its own `Blocker decision: <item>` entry in `decisions.md` (SKILL.md rule 9). Once every open item has a recorded decision, the verdict becomes Yes. The app keeps its READY-WITH-CHANGES label, so its changes stay on the list. Plan's other Gate 1 questions, such as dead-lettering, administrator users, broad permissions, vhosts without default policies and the network, come with every plan and do not make the verdict Maybe.

**Yes.** Everything else, including:

- quorum queues, and classic queues once the user decides to keep them classic;
- exchanges of the built-in types, consistent hash and JMS topic exchanges, bindings, vhosts, permissions and topic permissions;
- users, recreated with placeholder passwords;
- `x-quorum-initial-group-size` above 3, which convert keeps so apps can still redeclare the queue, although the 3-node broker gives every quorum queue 3 replicas ([quorum queue best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-best-practices.html));
- what convert fixes, policy edits included, and lists in `definitions-changes.json`, as the findings table names them;
- the client changes the migrate-clients recipe makes, which the READY row below lists. They are must-change items per app, not decisions. More than 10 consumers on one channel is one of them: plan raises the limit up to 1,000, or the app uses more channels.

### Readiness per application

Give each app a readiness label. The cluster verdict is the worst of the labels and the cluster-wide findings. It covers only the apps assessed (say so): under Could not check, name each queue and exchange in the export that no assessed app uses and each other producer or consumer the user mentions, and ask which app uses it. When a later answer, file or decision changes a fact, re-derive every readiness label and the verdict from these rules, and say what changed (assess.md section 9).

| Readiness | Means | Verdict |
|---|---|---|
| READY | Every change the app needs is in the migrate-clients recipe: the single endpoint, `amqps` on 5671 with TLS 1.2, the Amazon trust chain and a hostname check against the certificate SAN, credentials, reconnects and heartbeats, per-consumer prefetch instead of global QoS, durable or exclusive declares, declares without `x-queue-mode`, `x-queue-version` 1 or `x-queue-master-locator`, and consumers per channel | Yes |
| READY-WITH-CHANGES | The app depends on a Maybe item, or needs a change the recipe does not make; list each with its fix | Maybe while an item waits for a decision; Yes once each item has a recorded decision |
| BLOCKED | The app depends on a No as-is finding | No |

One BLOCKED app makes the whole cluster No, because this skill does not migrate part of a cluster. Say what would change it: the app drops the dependency, or the user exports the definitions without the blocked app's objects and assesses again. The blocked app then stays on the source, and the user retires the source only after that app moves. For stream, MQTT or STOMP clients that cannot change, offer keeping them on a broker that offers those protocols.

JMS apps already on the RabbitMQ JMS client keep their code; only the connection URI, the TLS verification settings and the deserialization allowlist change (2.8). An app that calls `setDeliveryDelay` is BLOCKED.

AMQP 1.0 apps: a 4.3 source already denies the v1 address forms (`/exchange/...`, `/topic/...`, `/amq/queue/...`) unless its configuration permits them. If the first command lists AMQP 1.0 v1 addresses, the app moves to the v2 forms (`/exchanges/...`, `/queues/...`) as a must-change item.

### Warnings and caveats

Of the five warnings in assess.md section 8:

- Warning 3 (no dead-letter queue by default) applies to every queue that is or becomes a quorum queue: after 20 counted deliveries a message is dropped unless a dead-letter target is set. Plan makes adding one a Gate 1 decision.
- Warning 4 (the default length limit) applies to vhost `/`, and to the source policies that plan raises above the default policy, since they copy the limit. Amazon MQ for RabbitMQ adds no default policies to other vhosts ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html)). Policy and vhost edits rules 5 to 7 cover both cases.
- Warnings 1, 2 and 5 describe the RabbitMQ JMS client. Give them only for JMS apps, and say these apps already run on that client, so their behavior does not change, apart from the TLS verification settings and the deserialization allowlist that 2.8 sets.
- The best-practices check after the warnings applies to every app, with the [best-practices.md](best-practices.md) rows for AMQP clients (connections and channels, polling, `consumer_timeout`, names, certificate checks, Celery).

Give these AMQP client caveats with every Yes or Maybe, one line each:

1. **One endpoint.** One DNS name fronts the 3 nodes, and clients replace node host lists with it.
2. **TLS only.** Clients connect on 5671 with TLS 1.2 and one of two ECDHE RSA AES GCM cipher suites; TLS 1.3 is not available ([data protection](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/data-protection.html)). They trust the Amazon trust chain and check the broker name against the certificate SAN, never the CN, a pinned certificate or a DNS alias.
3. **Reconnects.** The weekly maintenance window restarts one node at a time and closes its connections ([maintenance window](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/maintaining-brokers.html)). Every client needs automatic reconnects and a retried first connect.
4. **Limits are on by default:** connections and channels per node, 10 consumers per channel, and queues, exchanges and vhosts per broker ([default limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html)). Plan compares the source peaks with them, so do not compare them here or name an instance type.
5. **Publisher confirms.** At the default length limit the broker rejects new messages, and a publisher without confirms sees no error.
6. **Queues tied to a connection.** Exclusive and server-named queues disappear when their node restarts, so clients declare them again after a reconnect.
7. **Three replicas.** Quorum queues get 3 replicas, also when the source declared `x-quorum-initial-group-size` above 3 ([quorum queue best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-best-practices.html)). The cluster survives one node down, not two.

### Writing assessment.md

Keep the parts of assess.md section 10, in order. For a RabbitMQ source each part comes from:

| Part | Content | From |
|---|---|---|
| 1 Verdict | Yes, No as-is, Maybe or Out of scope, in one sentence; a Maybe with its condition, as in assess.md section 9 | the verdict rules |
| 2 Out of scope or blockers | the scope reason, or each No as-is finding with what would change it | the Out of scope and blocker findings; the `read_rabbitmq_conf.py` output; the user's answers |
| 3 Inventory | the counts as-is (vhosts, queues by type, exchanges by type, bindings, policies, users with their tags, permissions, shovels and federation links, global parameters, plugins), the source version and node count, the findings under the five labels, what convert and the policy edits would change, and whether the bundled scripts produced them | the count command, the validator output, the plan column of the findings table, the `read_rabbitmq_conf.py` output and the user |
| 4 Reasons | each finding with its verdict contribution and a one-line reason | the findings, the answers and the verdict rules |
| 5 Per-application readiness | one label per app, with its items | the client list and answers; the queues and exchanges the user ties to each app |
| 6 Caveats | the section 8 warnings that apply, the AMQP client caveats, and the Managed by Amazon MQ keys and plugins worth knowing | this section, the key map and the plugin table |
| 7 Could not check | each fact the files do not show and the user did not give | the question list |
| 8 Files | each file you wrote, or "I wrote no files" | assess.md section 10 |
| 9 Next steps | each open item with its fix, then the plan offer from assess.md section 10 | the Maybe items |

## Plan (stage 2)

The table at the top of this file says what this section replaces in [plan.md](plan.md). Section 7 (Gate 1) applies as written: one message, now, with every open decision and a direct request for an explicit yes. When an answer changes a file (a `--quorum` rerun, a rule 7 or 8 policy, another size), regenerate it, show what changed and ask for the yes again before provision; an answer that changes no file needs no second yes. Plan writes files only and makes no AWS writes; besides public docs pages it reads only the Region's public price list, with no credentials (plan.md, Goal; [broker-parameters.md](broker-parameters.md) section 4).

### What plan reads

Plan reads the files assess wrote, and never rebuilds them: `assessment.md` (verdict, blockers, readiness per app, open items) and `decisions.md`, for answers the user already gave. It reads the export from the user's own path, and runs `read_rabbitmq_conf.py` on `rabbitmq.conf`, the `conf.d` files and `enabled_plugins` as assess does, never opening them. If the export is gone, ask the user for a new one and assess it again.

If `assessment.md` is missing, run assess first. Plan starts when the verdict is Yes or Maybe, and each open Maybe item becomes a decision in report section 6, answered at Gate 1. For No as-is or Out of scope, say what must change first and stop.

### Ask for what is missing

Ask in one message, and only for what is missing:

- **Region.** A self-managed source has no Amazon MQ Region to copy.
- **Maintenance window:** day, time and time zone. Amazon MQ may do maintenance in this weekly window, one node at a time, which can restart or replace a node and close its connections, so pick a low-traffic slot ([maintenance window](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/maintaining-brokers.html)).
- **Tags** the organization requires, up to 50 per broker.
- **Account quotas:** 200 brokers per Region, 5 security groups and 50 tags per broker, and 300 revisions per configuration ([quotas](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-limits.html)). If the plan needs more than a quota allows, name the quota and the value it needs, and ask the user to request the increase before Gate 2. The skill makes no quota request.
- **Workload peaks** for `plan-inputs.json`, with the source commands in "Limits and sizing" below.
- **Network:** the VPC and three private subnets in three Availability Zones, the endpoint IP type, the VPCs and AWS accounts the clients run in, and the on-premises address ranges. Private by default, public only if the user asks. Placeholders are fine at this stage.
- **Authentication:** what the authentication map below needs, and the name of the CreateBroker admin user. Check the name against the rules under "Bootstrap admin" before convert runs: 2 to 100 characters, letters, digits, `-`, `.` and `_` only, never `guest` and never `monitoring-AWS-OWNED-DO-NOT-DELETE`. If it breaks them, ask for another name.

The deployment mode is always `CLUSTER_MULTI_AZ` on this path.

### Definitions from convert

For a RabbitMQ source, plan does not write `definitions.json` by hand, and the ActiveMQ rules in config-surfaces.md section 4 (empty `arguments`, a dead-letter policy for every queue, users from access rules) do not apply. Convert builds the file from the export and lists every change:

```bash
python3 -I scripts/convert_rabbitmq_definitions.py '<export.json>' -o <dir>/definitions.json --changes <dir>/definitions-changes.json --target-instance <mq.m7g.size> [--admin-user '<name>']
```

1. `--admin-user` is the CreateBroker admin name, so choose it before convert runs, and pass it on every convert run unless the broker uses OAuth 2.0 only. Convert drops a source user with that name only when the option names it; otherwise the import would reset the admin's password to a placeholder, and the self-check for a RabbitMQ source below refuses that `definitions.json`. Convert keeps no state: every run, each rerun below included, passes all three options (`--target-instance`, `--quorum`, `--admin-user`) with the values chosen so far, which `options` in `definitions-changes.json` records.
2. Exit 0 means both files are written. Convert refuses nothing because of what the export holds: a blocker passes through, and the validator reports it as an ERROR. A blocker contradicts a Yes or Maybe, so report it and go back to assess. A local random exchange needs its replacement type decided first, as a `Blocker decision` entry in assess: the user changes the type in the export, or on the source and exports again, and in the apps, then convert runs on that export. Exit 2 means the export or the `--quorum` file is unreadable, too large or the wrong shape, an option or an output path is wrong, the run was interrupted, or an unexpected error occurred. An exit 2 changes no file: the export and any `definitions.json` and `definitions-changes.json` of an earlier run stay as they were, and convert adds no file. The exceptions are SIGKILL and any other fatal signal that convert does not handle, a crash and a power loss (below), and a cleanup that itself fails. The `FATAL:` line names each file such a cleanup leaves, in double quotes, with its folder: "left, safe to remove: <file> in <folder>" names a hidden `.tmp` or `.bak` file that convert may not have removed; delete it. "left, and this user cannot remove: <file> in <folder> (<who can>)" names one that only another user, such as the folder's owner, or root can delete; ask them. A new `definitions.json` where there was none that convert cannot remove is named too; delete it. If convert cannot put an older output back, the line says that the output is the new file and that the older one is the `.bak` file it names; rename that file back to the output name. After any exit 2 use neither output, and run convert again once the cause is fixed. An output path that convert cannot check, for a reason other than that nothing is there, such as a folder it cannot search, is an exit 2 before any write, and so is an older output that is another user's file in a sticky folder, such as `/tmp`, that the user does not own. Ctrl-C, SIGTERM, SIGHUP and SIGQUIT are exit 2 too, until both new files are written; from then on convert ignores them, and the run exits 0 unless a backup link or a rename fails. A signal that is ignored when convert starts stays ignored, as SIGHUP is under `nohup`. A signal at the very start, before convert sets its handlers, changes no file and ends it as the signal does. SIGKILL, another fatal signal, a crash or a power loss can leave hidden `.tmp` or `.bak` files beside the outputs, or, during the two renames at the end, a new `definitions.json` with the older `definitions-changes.json`; if that may have happened, delete both outputs and those files and run convert again. Convert does not support another process writing to the output folders while it runs. A bad option prints the usage; any other exit 2 prints one `FATAL:` line on stderr that quotes no input value. If stderr cannot take the usage or that line, as on a full disk, the exit code is 120. An exit 0 with a `WARNING:` line left the `.bak` files it names, in the same two forms, and both outputs are new; exit 0 holds even if that line or the summary cannot be written. A fresh export does not fix an exit 2 that says `"definitions.json" would be larger than 10485760 bytes`. Ask instead for an export without the objects of some apps and assess it again, as "Readiness per application" above describes for a blocked app. A fresh export also does not fix an exit 2 that says the export nests deeper than 64 levels, which the validator accepts. Ask the user to change the deeply nested value on the source, such as a queue argument, and export again. A `FATAL: unexpected <error>` message means the converter met a case it does not handle. Report it as it is. Ask for a fresh export from a running node only if this one was edited or built by hand; otherwise offer feedback ([feedback.md](feedback.md)).
3. Size the target (Limits and sizing below). The final `HostInstanceType` is `sizing.recommended_instance` (it already includes node-failure headroom), or the size the user picks at Gate 1: a larger one, or a smaller one down to `sizing.range.lower_bound` once a load test validates it (validate.md), with its `limits_to_raise` and `StorageSize` (`limits_to_raise` and `storage_size_gb` of its entry in `sizing.smaller_sizes_to_validate`). Convert takes the rule 6 `max-length` for this size from `--target-instance`, so a different size means a convert rerun with the new value.
4. Add the smoke-test objects to `definitions.json` in this first pass, before Gate 1 (and again after every convert rerun), in the vhost of one app user, normally the first app to migrate: the durable `migration.smoketest` queue that plan.md section 3 describes, with `"arguments": {"x-queue-type": "quorum"}` so it is a quorum queue in any vhost, a durable direct exchange `migration.smoketest`, and a binding from that exchange to the queue with the routing key `migration.smoketest`. Add `migration\.smoketest` to that user's configure, write and read patterns: an empty pattern, which means no access, becomes `^migration\.smoketest$`, and any other pattern `<old>` becomes `(?:<old>)|^migration\.smoketest$`. Never leave an empty alternative such as a leading `|`, because it matches every name. The test publishes to its own exchange, because a publish through the default exchange needs write permission on `amq.default`, which reaches every queue in the vhost ([access control](https://www.rabbitmq.com/docs/4.3/access-control)). List them for deletion after cutover. With OAuth 2.0 only, `definitions.json` has no users or permissions, so add only the queue, the exchange and the binding. The user gives the client that runs the smoke test the matching configure, write and read scopes for `migration.smoketest` in that vhost, in their identity provider, as plan.md section 3 says ([OAuth 2.0](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html)). The skill does not change the identity provider. After the Gate 1 decisions, add each policy the user chose under rules 7 and 8 below and each Gate 1 item 4 `drop-head` copy, then show the regenerated file at Gate 1.
5. Run the validator again (`python3 -I scripts/validate_definitions.py --source rabbitmq <dir>/definitions.json`), in plan.md section 4, and fix every ERROR whose Plan column in the findings table names a fix. The `--source` default, `activemq`, is for files written from an ActiveMQ source. An ERROR that the table makes a blocker, a Maybe or Out of scope is never yours to fix in `definitions.json`: report it and go back to assess, as step 2 says. This replaces the plan.md section 4 rule to fix every ERROR. In this mode one INFO line counts the converted queues that keep their source arguments; that is expected, so keep the arguments. The dead-letter WARN names the queues with no dead-letter target, for the Gate 1 dead-lettering decision; for `migration.smoketest` it is expected, and so is a rule 7 WARN that names only `migration.smoketest`.
6. After the Gate 1 decisions, write the queues the user moves to quorum into a file, one per line, as `<vhost><TAB><queue>` or as `<vhost>/<queue>` (so `/<queue>` for the default vhost). Blank lines and lines that start with `#` are skipped. A `<vhost>/<queue>` line counts only when exactly one vhost and queue in the export match it. Convert exits 2 and gives the line number when a line matches no queue or several, or names an auto-delete queue or a queue that cannot become quorum, so use the tab form for names that contain `/`. A line that names a queue convert drops (an `amq.*` name, exclusive or not durable) does not apply: the run exits 0, and that queue's `removed` entry, or the `kept` entry of an MQTT or STOMP session queue, gets `quorum_line`. `--quorum <file>` lists the durable classic queues the user chose to convert to quorum. Run convert again with `--quorum <file>` and the other options, then repeat steps 4 and 5. Applying the user's answers to the open decisions needs no separate approval of its own. Regenerate `definitions.json`, the validator result and `migration-report.md` sections 4, 6 and 10, show the user what changed in one message, and record each applied answer as its own `Blocker decision: <item>` entry ([decisions-format.md](decisions-format.md)). Then Gate 1 follows plan.md section 7: when the answers changed an artifact (a `--quorum` rerun, a rule 7 or 8 policy, another size), ask again for the explicit yes on the regenerated `migration-report.md`, in the message that shows what changed; a yes given with answers that change no file approves Gate 1. Ask the decisions again only when a rerun changes something the user did not choose, such as a new change entry, a new WARN or an ERROR.

### Policy and vhost edits

Convert applies rules 1 to 6 to the policies itself and records each edit in `definitions-changes.json` under the rule that "Change entry rules" below names. Rule 7 is a `decision` entry for Gate 1 item 8, and rule 8 stays with the agent. Each rule says what changes and why, so report section 4 can explain every entry. Report each policy entry in section 4 with the rule number, the vhost, the policy, the key, and the old and new values, and give each removed or added policy one line in section 10. A policy you add for rule 7 or 8 gets the same lines.

A queue policy is one whose `apply-to` is `all`, `queues`, `classic_queues` or `quorum_queues`. A missing `apply-to` means `all`, and a missing `priority` counts as 0. A policy applies to a queue when its pattern matches the queue's name and its `apply-to` includes the queue's type. A queue with no type counts as every type.

A rerun of convert, such as the Gate 1 `--quorum` rerun, redoes rules 1 to 6 by itself. It writes a new `definitions.json` without the smoke-test objects, a policy added for rule 7 or 8 or a Gate 1 item 4 `drop-head` copy, so repeat steps 4 and 5 after each run. When only `HostInstanceType` changes, run convert again with the new `--target-instance` and the other options.

1. **ERROR `contains classic-mirroring keys`, ERROR `sets queue-master-locator`, ERROR `sets queue-mode` or WARN `queue-mode has no effect`, WARN `sets queue-version`, WARN `sets federation-upstream`, or WARN `key 'ha-...' is not in the known-safe list`.** Convert removes from each policy every key that starts with `ha-`, and `queue-mode`, `queue-version`, `queue-master-locator`, `federation-upstream` and `federation-upstream-set`. The import rejects `ha-*` keys, and 4.3 rejects `queue-master-locator`. `queue-mode` and `queue-version` have no use on 4.x. `queue-mode` in a policy that can apply to quorum queues (`apply-to` `all`, `queues` or `quorum_queues`) is an ERROR, not a WARN: Amazon MQ for RabbitMQ applies all or none of the attributes within a policy, and requires `queue-mode` to be removed from a policy for quorum queues, so it drops the whole policy for them, and every other key in it, such as `max-length` or dead-lettering, is lost too, not just `queue-mode` ([quorum queue policies](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-policy-configurations.html)). The fix is to remove `queue-mode`, as convert does, or to split the policy with `apply-to` `classic_queues`. The source's federation links do not move. Record: section 4. A federation key also goes under Gate 1 item 5.
2. **ERROR `has an empty definition`, or a policy that rule 1 leaves empty.** Convert deletes the policy, because the import rejects an empty one. Record: sections 4 and 10.
3. **WARN `sets overflow reject-publish-dlx, which quorum queues do not support`.** A quorum queue under that policy drops its oldest messages at the policy's own length limit, so when `apply-to` is `quorum_queues` and the policy has its own `max-length` (count) limit, or only `max-length-bytes` with a `dead-letter-exchange`, convert sets `overflow` to `drop-head`, which keeps that behaviour. RabbitMQ applies one `overflow` to both limits, so with a `dead-letter-exchange` the oldest messages are dead-lettered, not discarded, at the byte limit and at the limit convert adds (rule 6). Without its own `max-length` and without a `dead-letter-exchange`, or with `dead-letter-strategy` `at-least-once`, convert sets `reject-publish`, so the limit convert adds never drops the oldest messages; with only `max-length-bytes`, the byte limit itself then rejects new publishes, where the source dropped the oldest messages, and a quorum queue under it that sets its own `x-dead-letter-exchange` is named in a `byte-limit-queue-dlx` decision (rule 6) ([quorum queue policies](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-policy-configurations.html)). When it is `queues` or `all`, convert splits the policy, so classic queues keep dead-lettering at the length limit:
   - The policy keeps its name, with `apply-to` set to `classic_queues`.
   - A copy named `<name>-quorum` gets `apply-to` `quorum_queues` and the same `overflow` as above: `drop-head` with the policy's own `max-length` (count) limit, or only `max-length-bytes` with a `dead-letter-exchange`, and no at-least-once dead-lettering, else `reject-publish`. With only `max-length-bytes` and no `dead-letter-exchange`, the copy gets `reject-publish`, so the `max-length` that rule 6 adds never drops the oldest messages, and the byte limit itself rejects new publishes instead of dropping the oldest messages.
   - When `--quorum` moves classic queues whose policy this is, a copy named `<name>-quorum-moved` names only them (pattern `^(<queue>|...)$`), one priority above, with `overflow` `reject-publish`. Quorum queues do not support `reject-publish-dlx` ([quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues#length-limit)); `reject-publish` keeps rejecting publishes at the limit, as the classic queue did, but a rejected message is no longer dead-lettered. A moved classic queue with its own `x-overflow` `drop-head` dropped its oldest messages on the source; as a quorum queue the policy's `reject-publish` wins, so it now rejects at that limit: say so in its `quorum-side-effect` decision. A `--quorum` queue with no type and no vhost default took its source type from the node's `default_queue_type`, which the export does not show; convert treats it as classic, RabbitMQ's own default, so it is in this part too, and adds a `queue-type-unknown` decision for it with its `quorum_line`. Check that decision against the `default_queue_type` that `read_rabbitmq_conf.py` shows: if the node default was quorum, the queue was already quorum on the source, so leave it out of the `--quorum` file. Without a type it is created as a quorum queue on Amazon MQ for RabbitMQ, so it keeps `<name>-quorum` and that part's `overflow` (`drop-head` only under the policy's own `max-length` (count) limit, or only `max-length-bytes` with a `dead-letter-exchange`, without at-least-once dead-lettering, as on the source), and its `queue-type-unknown` decision records why.
   - When `apply-to` was `all` and the policy sets `alternate-exchange`, that key moves to a third copy named `<name>-exchanges`, with `apply-to` `exchanges`.

   Every part keeps the vhost. `<name>`, `<name>-quorum` and `<name>-exchanges` keep the pattern and priority. `<name>-quorum-moved` has its own pattern, which names only the moved queues, and the policy's priority plus 1, so it is their top policy; if another `quorum_queues` policy at that priority matches a moved queue, convert adds a `policy-tie` decision for it. `<name>`, `<name>-quorum` and `<name>-quorum-moved` keep the other keys, each with its own `overflow`. If `<name>-quorum`, `<name>-quorum-moved` or `<name>-exchanges` is taken in the vhost, convert adds `-2` to it, then `-3`, until it is free, as in `<name>-quorum-2`. For example, `reports` with `apply-to` `all` and `{"overflow": "reject-publish-dlx", "dead-letter-exchange": "dlx", "alternate-exchange": "unrouted"}` becomes:

   ```json
   {"name": "reports", "apply-to": "classic_queues", "definition": {"overflow": "reject-publish-dlx", "dead-letter-exchange": "dlx", "max-length": 8000000}}
   {"name": "reports-quorum", "apply-to": "quorum_queues", "definition": {"overflow": "reject-publish", "dead-letter-exchange": "dlx", "max-length": 8000000}}
   {"name": "reports-exchanges", "apply-to": "exchanges", "definition": {"alternate-exchange": "unrouted"}}
   ```

   (`max-length` 8000000 is the rule 6 value for `--target-instance mq.m7g.large`; convert adds it to every queue-policy part.) With `--quorum` moving the classic queue `reports.daily` from under `reports` (priority 5), convert adds:

   ```json
   {"name": "reports-quorum-moved", "pattern": "^(reports\\.daily)$", "apply-to": "quorum_queues", "priority": 6, "definition": {"overflow": "reject-publish", "dead-letter-exchange": "dlx", "max-length": 8000000}}
   ```

   Record: section 4 says what the quorum queues it matches do at the limit: with the policy's own `max-length` (count) limit, or only `max-length-bytes` with a `dead-letter-exchange`, and no at-least-once, they drop their oldest messages, as on the source (with a `dead-letter-exchange`, they dead-letter them); otherwise they reject new publishes at the limit (rule 6 adds the `max-length` when the policy has none; with only `max-length-bytes`, also at that byte limit, where the source dropped the oldest messages), which a publisher sees only with confirms. Section 10 gets each added policy. A classic queue that `--quorum` moves under such a policy keeps rejecting publishes at the limit through `<name>-quorum-moved`, but its rejected messages are no longer dead-lettered, so it gets a `quorum-side-effect` decision, which only the `--quorum` re-run creates: show it with the regenerated files before the Gate 1 yes (step 6). There is no other Gate 1 item.
4. **WARN `sets dead-letter-strategy at-least-once without overflow reject-publish`.** At-least-once dead-lettering needs `overflow` `reject-publish` ([dead-lettering](https://www.rabbitmq.com/docs/4.3/quorum-queues#dead-lettering)). When the policy has `apply-to` `all`, `queues` or `quorum_queues` and no `overflow`, convert sets `overflow` to `reject-publish`. Publishers are then rejected at the length limit. A policy that sets another `overflow` keeps it, with a `kept` entry, and its dead-lettering stays at-most-once, as on the source. Rule 4 makes no change to a `classic_queues` policy. Rule 6 still sets its `overflow` when it sets none: `reject-publish`, so its WARN is gone after convert, or `drop-head` when it has its own `max-length` (count) limit, or only `max-length-bytes` with a `dead-letter-exchange`, so its WARN is expected. One that sets another `overflow` keeps it, and its WARN is expected. Record: section 4, also for each `kept` entry.
5. **WARN `needs a priority above 1`, for a queue policy on vhost `/`.** The Amazon MQ for RabbitMQ default policies on `/` have priority 1, and only the highest priority policy applies to a queue ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html)). In each vhost, convert takes the lowest priority among the queue policies. If it is below 2, convert adds 2 minus that value to the priority of every policy in the vhost, exchange policies too. So 0, 1 and 5 become 2, 3 and 7, and the order stays the same. Then convert applies rule 6 to every queue policy of the vhost, because on `/` each one now replaces the default policy for its queues. Record: section 4, one line per policy with its old and new priority.
6. **Default length limit: WARN `replaces the Amazon MQ default policies`, and rules 5 and 7.** In a queue policy without `max-length`, convert sets `max-length` to the value for the `--target-instance` size, which is the `HostInstanceType` that plan writes in `create-broker.json`. In one without `overflow`, convert sets `overflow` to `reject-publish`. Both are the Amazon MQ for RabbitMQ cluster defaults. A policy with its own `max-length` (count) limit and no `overflow` dropped the oldest messages at that limit on the source, the RabbitMQ default, so convert sets `drop-head` in it instead, except under at-least-once dead-lettering on a policy whose `apply-to` includes quorum queues, which rule 4 has already given `reject-publish`. RabbitMQ applies one `overflow` to both length limits. A policy with only `max-length-bytes` and a `dead-letter-exchange` also gets `drop-head`, with the same at-least-once exception: at its byte limit, and at the `max-length` convert adds, the oldest messages are dead-lettered, not discarded, as on the source. One with only `max-length-bytes` and no `dead-letter-exchange` gets `reject-publish`, so the `max-length` convert adds never drops the oldest messages, and the byte limit itself now rejects new publishes, where the source dropped the oldest messages: for example, an `audit-retention` policy that kept a rolling window of the newest 2 GiB rejects publishes at 2 GiB on the target, so say so in its line. This also holds when the dead-letter exchange is set only as the `x-dead-letter-exchange` queue argument: the source dead-lettered those queues' oldest messages at the byte limit, and on the target they reject new publishes there, which are not dead-lettered (a quorum queue takes `overflow` from its policy first; a classic queue keeps its own `x-overflow`). Convert keeps `reject-publish`, because `drop-head` would make the policy's queues without a dead-letter exchange drop their oldest messages at the `max-length` it adds, and adds a `byte-limit-queue-dlx` decision entry for each exported queue it applies to that sets `x-dead-letter-exchange`, with the policy in `policy`. Queues that the apps declare at runtime are not in the export, so ask the user whether any app declares a queue with `x-dead-letter-exchange` that such a policy matches. Each is a Gate 1 item 4 decision. Without `--target-instance`, `max-length` is `CHANGE_ME_max_length` with a `placeholder` entry, and the validator reports an ERROR until convert runs with the size. A policy that keeps its own `overflow`, such as `drop-head`, acts on it at the limit instead of rejecting publishes, so say so in its line. Record: section 4, with the instance type and the date below. Accepted difference 8 covers the queues these policies match. Checked 2026-11-02: `max-length` is 500000 on `mq.m7g.medium`, 8000000 on `mq.m7g.large`, 9000000 on `mq.m7g.xlarge`, 10000000 on `mq.m7g.2xlarge`, 12000000 on `mq.m7g.4xlarge`, 20000000 on `mq.m7g.8xlarge`, 30000000 on `mq.m7g.12xlarge` and 40000000 on `mq.m7g.16xlarge` ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html)).
7. **WARN `Amazon MQ adds its default policies to vhost '/' only`.** It names each vhost other than `/` that holds no queues, or holds queues that no length-limited policy covers, with those queues. A vhost that the import creates gets no default policy, so those queues have no length limit. Convert adds no policy for this rule. It records a `decision` entry with rule `vhost-without-defaults` for each vhost other than `/`, with `queues_without_length_limit`. Whether those queues, and a vhost with no queues, get a limit is Gate 1 item 8. If the user wants one, add this policy in step 4 after each convert run, here for `mq.m7g.large`:

   ```json
   {"vhost": "<v>", "name": "migration-length-limit", "pattern": ".*", "apply-to": "queues", "priority": 1, "definition": {"max-length": 8000000, "overflow": "reject-publish"}}
   ```

   After rule 5 every source queue policy there sits at 2 or above, so this one reaches only queues that no other policy applies to, including queues that apps create later. If the user records at Gate 1 that these queues need no limit, add nothing. Record: sections 4 and 10 for the added policy, and the Gate 1 item 8 answer in section 6 and `decisions.md`.
8. **WARN `on a queue type that apply-to excludes`.** It names each `classic_queues` policy that matches a quorum queue, and each `quorum_queues` policy that matches a classic queue. That queue does not get the policy's keys. Gate 1 asks: add a policy for the queue's type with the keys it needs, in step 4 after each convert run, or accept that the queue goes without them. A new finding of this kind after the `--quorum` rerun is a change the user did not choose, so ask Gate 1 again. WARN `pattern cannot be checked` names a policy whose pattern the validator cannot test, so no rule 7 or rule 8 finding covers it: find the queues it matches by hand, and apply rules 7 and 8 to them. Record: the Gate 1 item in section 6 and `decisions.md`.

### Change entry rules

Each entry in `definitions-changes.json` has an `action` (`removed`, `changed`, `added`, `placeholder`, `decision` or `kept`), a `rule`, the object with its vhost and name, and for a changed key its `key`, `from` and `to`. Some entries add `dropped_keys`, `tags`, `policy`, `policies` or `queues_without_length_limit`. A queue entry gets `quorum_line` when a `--quorum` line names a queue that convert removes or keeps as a session queue; that line does not apply. Report each entry in section 4, one line per object or per rule. A `decision` entry is a Gate 1 item. Take the step the last column adds.

| Rule | Action | What convert did | What the agent does |
|---|---|---|---|
| `export-key` | removed | a top-level key other than a section and the header keys `rabbit_version`, `rabbitmq_version`, `product_name`, `product_version`, `rabbitmq_definition_format`, `original_cluster_name` and `explanation` | |
| `guest-user` | removed | `guest` and its permissions, because Amazon MQ for RabbitMQ deletes it | apps move off `guest` (migrate-clients 2.1 item 10) |
| `reserved-user` | removed | a user whose name holds `AWS-OWNED-DO-NOT-DELETE`, and its permissions | |
| `admin-user` | removed, kept | removed the `--admin-user` user and kept its permissions; kept when no export user has that name | CreateBroker creates that user. On a kept entry, check the name |
| `placeholder-password` | changed | set the password `CHANGE_ME_<user>`, with each character outside `[A-Za-z0-9_]` as `_`, in place of the keys `dropped_keys` lists (`password_hash`, `hashing_algorithm`, `password`) | provision sets the real password before the import |
| `passwordless-user` | kept | a user with no password, which likely signs in with a certificate or another backend | the authentication map |
| `user-tags` | kept | a user with the tags in `tags`, which are not `administrator`, `management`, `monitoring` or `policymaker` | Gate 1 item 7 |
| `administrator-user` | decision | a user with the `administrator` tag; the import replaces the password of a user that exists | Gate 1 item 7. If it is the CreateBroker admin, run convert again with `--admin-user` |
| `broad-permissions` | decision | a permission with `.*` for configure, write and read | Gate 1 item 7 |
| `passive-declare-permissions` | decision | a permission with no configure access but with write or read access; on RabbitMQ 4.3.0 a passive declare also needs configure. From 4.3.1, any one of configure, write or read is enough ([access control](https://www.rabbitmq.com/docs/4.3/access-control#passive-declarations)) | a Gate 1 decision: grant configure, or change the apps that declare passively. No change is needed on 4.3.1 or later |
| `vhost-default-queue-type` | changed | set a vhost default queue type other than `quorum` to `quorum` | |
| `runtime-parameter` | removed | a `parameters` entry that is not shovel, federation, an operator policy or a `vhost-limits` entry with only whole-number `max-connections` and `max-queues`, named by component, never by value. A kept entry is copied whole | confirm that it can go or is recreated |
| `shovel-or-federation` | removed, changed | a shovel or federation parameter; changed, a `federation-upstream` or `federation-upstream-set` policy key (rule 1) | Gate 1 item 5 |
| `operator-policy` | removed | an `operator_policy` parameter or an `operator_policies` entry | Gate 1 item 6 |
| `cluster-name` | removed | the global parameters `cluster_name` and `internal_cluster_id` | |
| `global-parameter` | removed | any other global parameter, named without its value | |
| `classic-mirroring` | changed | an `ha-*` policy key, set to null (rule 1) | |
| `queue-master-locator` | changed | the policy key of that name (rule 1), or the `x-queue-master-locator` queue argument, set to null | |
| `removed-policy-key` | changed | a `queue-mode` or `queue-version` policy key, set to null (rule 1) | |
| `empty-policy` | removed | a policy whose definition is empty at the source or after rule 1 (rule 2) | |
| `reject-publish-dlx` | changed, added | a policy whose `overflow` quorum queues do not support, changed or split; added names each new part (rule 3) | |
| `at-least-once` | changed, kept | set `overflow` to `reject-publish` for at-least-once dead-lettering; kept when the policy keeps another `overflow` (rule 4) | say its dead-lettering stays at-most-once |
| `policy-priority` | changed | raised the priority of each policy in a vhost whose lowest queue policy priority was below 2 (rule 5) | |
| `default-guardrail` | changed, placeholder | set `max-length` and `overflow` in a queue policy, `overflow` `drop-head` when the policy has its own `max-length` (count) limit, or only `max-length-bytes` with a `dead-letter-exchange`; placeholder means `CHANGE_ME_max_length`, without `--target-instance` (rule 6) | on a placeholder, run convert again with `--target-instance` |
| `vhost-without-defaults` | decision | a vhost other than `/`, with `queues_without_length_limit` (rule 7) | Gate 1 item 8 |
| `byte-limit-queue-dlx` | decision | a queue that sets `x-dead-letter-exchange` under a policy (or its `-quorum` part) with only `max-length-bytes` and no `dead-letter-exchange` that convert gave `reject-publish`, named in `policy`: the source dead-lettered its oldest messages at the byte limit, and it now rejects publishes there (rules 3 and 6). A classic queue with its own `x-overflow` is left out, because it keeps it. So is a queue whose own `x-overflow` `reject-publish` decided its overflow on the source, where it already rejected publishes: a quorum queue, or one with no type, under a policy that set no `overflow`, or a classic queue that `--quorum` moves, whose `reject-publish-dlx` convert rewrites to `reject-publish`. Under a `reject-publish-dlx` policy, a quorum queue took `drop-head` from the policy, whatever its own `x-overflow`, and dead-lettered its oldest messages, so it is named. A queue that also has a `queue-type-unknown` or `quorum-side-effect` decision may have been a classic queue on the source, under a `reject-publish-dlx` policy, that rejected publishes and dead-lettered them instead: settle that decision first | Gate 1 item 4; also ask about queues the apps declare at runtime |
| `policy-tie` | decision | a queue that two or more policies with different definitions match at the same top priority, named in `policies`. RabbitMQ applies one of them, and which one is not defined, so the validator counts a key only when each of them sets it | a Gate 1 decision: which policy the queue gets. The user raises that policy's priority in the export, or on the source and exports again, then convert runs again |
| `reserved-name` | removed | an `amq.*` queue or exchange, a binding to such a queue that the export lists, and a binding from or to an `amq.*` exchange that is not built in. A binding from `amq.rabbitmq.event` stays, so the validator reports it, unless its destination is removed or is such an exchange | |
| `exclusive-queue` | removed | an exclusive queue and its bindings | the client declares it again after it connects |
| `transient-queue` | removed | a queue that is not durable, and its bindings | the app's declare changes (migrate-clients 2.2) |
| `mqtt-queue` | kept | a queue whose name starts with `mqtt-subscription-` or `mqtt-will-`, which holds an MQTT session, so the validator reports it as a WARN | list it for deletion after cutover, or skip it. An MQTT client that still uses it is a blocker: go back to assess |
| `stomp-queue` | kept | a queue whose name starts with `stomp-subscription-`, which holds a STOMP session, so the validator reports it as a WARN | list it for deletion after cutover, or skip it. A STOMP client that still uses it is a blocker: go back to assess |
| `log-exchange-binding` | removed | a binding from `amq.rabbitmq.log` | |
| `internal-exchange-binding` | kept | a binding from `amq.rabbitmq.trace`, which carries messages only while firehose tracing is on | the plugin table makes tracing a Gate 1 decision |
| `removed-queue-argument` | changed | removed `x-queue-mode` or an `x-queue-version` other than 2 from a queue | `x-queue-mode` goes to Gate 1 item 2 |
| `queue-type-explicit` | changed | wrote the classic type from the `type` field or the vhost default into `x-queue-type`, and a stream vhost default into an untyped queue, so the validator reports it | |
| `queue-type-mismatch` | changed | set `x-queue-type` to the queue's `type` field, where it named another type or was empty or not a string | the app's declare matches it (migrate-clients 2.2) |
| `queue-type-unknown` | decision | a queue with no type and no vhost default, which Amazon MQ for RabbitMQ creates as a quorum queue; for a `--quorum` queue, with its `quorum_line`, because convert treated it as classic (rule 3) | Gate 1 item 1: confirm the type it needs, or for a `--quorum` queue the type it had on the source |
| `classic-queue-decision` | decision | a durable classic queue that is not auto-delete | Gate 1 item 1 |
| `classic-auto-delete` | changed, decision | wrote `classic` into `x-queue-type` of an untyped auto-delete queue in any vhost, a stream default included, since a quorum queue cannot be auto-delete (in a classic-default vhost that change is `queue-type-explicit`); a decision names each classic auto-delete queue, whatever the vhost | Gate 1 item 1: it stays classic. A move to quorum needs the apps to stop declaring it auto-delete and an export that lists it with `auto_delete` false, because convert refuses an auto-delete queue in `--quorum` |
| `quorum-requested` | changed, kept | made a `--quorum` queue quorum; kept when it already was | report it as the Gate 1 item 1 or 3 answer |
| `quorum-side-effect` | changed, decision | removed `x-max-priority` and `x-queue-version` from a `--quorum` queue and set its `x-overflow` `reject-publish-dlx` to `reject-publish`, as rule 3 does for a policy: it still rejects publishes at the limit, but a rejected message is no longer dead-lettered, since quorum queues do not support `reject-publish-dlx` ([quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues#length-limit)); a decision names in `policy` the classic-only policy the queue no longer gets | report it with that queue's Gate 1 answer |
| `quorum-group-size` | kept | an `x-quorum-initial-group-size` above 3, so apps can still redeclare the queue; Amazon MQ for RabbitMQ keeps 3 replicas | |

### Gate 1 topology decisions

Put each of these in report section 6 with its options and a doc link, and ask them all in the single Gate 1 message. End that message with the Gate 1 question: ask the user to approve `migration-report.md` explicitly, with a yes, including section 11. Record each answer as its own `Blocker decision: <item>` entry in `decisions.md`, named as report section 6 names it.

1. **Queue type, per durable classic queue.** Convert keeps it classic, and the validator WARN `durable classic queue(s)` names it. Each queue the WARN `queue(s) have no type` names is an item too: it takes the vhost default, so confirm the type it needs, and list it in `--quorum` to make quorum explicit, unless rule 3 says to leave it out (no vhost default, a node `default_queue_type` of quorum, under a `reject-publish-dlx` policy). Each queue with a `classic-auto-delete` decision entry is an item too. Say that an Amazon MQ for RabbitMQ classic queue is not replicated: it lives on one node and is unavailable while that node restarts. AWS recommends quorum queues for durability, because classic queues are not guaranteed to be durable in all cases ([RabbitMQ 4 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)). Then ask per queue: it needs durability, so it moves to quorum; or it does not, so it stays classic. An auto-delete queue stays classic, because a quorum queue cannot be auto-delete and convert refuses it in `--quorum`; offer it quorum only if the apps stop declaring it auto-delete and convert then runs on an export that lists it with `auto_delete` false, changed in the export, or on the source and exported again. A queue kept classic stays durable, because 4.3 rejects transient non-exclusive queues. An app that still declares a moved queue as classic gets no channel error while the relaxed redeclaration check is on, which is the Amazon MQ for RabbitMQ default ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)).
2. **Removed `x-queue-mode`.** Convert removed `x-queue-mode` from the queues `definitions-changes.json` lists with rule `removed-queue-argument`. An app that still declares it on one of them must drop it before cutover, or its declare can fail; the migrate-clients recipe makes that change. Confirm the list with the user.
3. **Priority queues.** The validator WARN `queue(s) set x-max-priority` names them. A classic priority queue that moves to quorum gets strict priority with up to 32 levels, and lower priorities can starve while higher ones keep arriving ([RabbitMQ 4.3 on Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html)). Keep it classic, or move it and test the delivery order in validate.
4. **Dead-lettering.** A quorum queue drops a message after 20 counted (failed) deliveries unless a dead-letter target is set ([quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues)). The validator's dead-letter WARN names the queues that have none. Options: keep the policies as convert left them, or add a dead-letter policy, with its exchange, DLQ and binding, for queues that have none. An added policy needs a priority above 1 and carries `max-length` and `overflow`, as rule 6 says. At-least-once dead-lettering also needs `overflow` set to `reject-publish`. The `byte-limit-queue-dlx` decision entries are an item per policy too, with the queues they name and any queue an app declares at runtime with `x-dead-letter-exchange` under that policy: keep `reject-publish`, so those queues reject publishes at the byte limit (seen only with publisher confirms), or add a `drop-head` copy, so they dead-letter their oldest messages at both limits, as on the source. The copy is the policy that `policy` names, as `definitions.json` has it, with the same vhost, `apply-to` and `definition` (the `max-length` rule 6 added included), and four changes: `overflow` `drop-head`, `priority` one above that policy's, a name that no policy in that vhost has, such as `<policy>-dlx-drop-head`, and the pattern `^(<queue>|<queue>|...)$`, which names exactly those queues, each name regex-escaped with a backslash before each of `\ . ^ $ | ? * + ( ) [ ] { }`. JSON doubles that backslash: for `orders.in`, `"pattern": "^(orders\\.in)$"`. Any other pattern also matches queues without a dead-letter exchange, which then drop their oldest messages at the `max-length` rule 6 added: under a byte-only `orders` policy with pattern `^orders`, the pattern `orders.in` also matches `orders.inbound` and `orders-in`, and `^(orders.in)$` matches `orders-in`. Add the copy in step 4 after each convert run, as rules 7 and 8 do: a rerun, such as the `--quorum` rerun, writes `definitions.json` without it, and its `byte-limit-queue-dlx` entries name the policy to copy then, which can be a `-quorum` part. Record: sections 4 and 10 for the added policy, and the item 4 answer in section 6 and `decisions.md`.
5. **The source's own shovels and federation links.** Convert removed their parameters (rule `shovel-or-federation`), and rule 1 removes their keys from policies. The user recreates them during cutover, at the step the Cutover section gives for each direction, or drops them. Say Amazon MQ for RabbitMQ's limits next to the options: the number of shovels per node is limited by `runtime_parameters.limits.shovel` (on an `mq.m7g.large` cluster, 30 by default, up to 150; every size in [broker-parameters.md](broker-parameters.md) section 5), so count the shovels to recreate against the chosen size in that table, by hand (`size_and_cost.py` does not check shovels and refuses a `workload.shovels` field); and it supports dynamic shovels only, so a static shovel becomes a dynamic one ([plugins](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html)). A link that an Amazon MQ broker opens to a private broker (another Amazon MQ broker, or one inside the user's network) goes through Amazon MQ private networking, which the user sets up on the opening broker once it runs and which applies at a reboot, so before the cutover starts. TLS peer verification is on by default from RabbitMQ 4: for another Amazon MQ broker, the resource configuration's custom domain name is that broker's endpoint; for a self-managed broker, it is a verified domain name that the broker's certificate names. The link's URI uses the DNS name that `aws mq describe-shared-resources` reports ([private networking](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/private-networking.html)).
6. **Operator policies.** For each one: set `management.restrictions.operator_policy_changes.disabled = false` in `configuration.conf` and recreate the policy by hand after creation, or drop it. Convert removed them, with rule `operator-policy`.
7. **Users to review:** users with the `administrator` tag and users with `.*` permissions on every vhost, which you find in `definitions.json`, and the users the validator WARN `has tag(s)` names, whose tags are not `administrator`, `management`, `monitoring` or `policymaker` ([broker users](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-simple-auth-broker-users.html)). For each one: keep, rename, narrow or drop. With OAuth 2.0 only, leave out the users that exist only in the identity provider.
8. **Vhosts other than `/`.** Amazon MQ for RabbitMQ adds its default length limit policies only to `/` ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html)). Convert records a `vhost-without-defaults` decision entry for each vhost other than `/`. For each vhost the rule 7 WARN names, ask whether to add the rule 7 length limit policy, or record that those queues need no limit.
9. **Settings fixed at creation.** The VPC, the subnets and the endpoint IP type cannot change after creation ([private broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)). In CloudFormation, a change to the deployment mode, engine type, encryption options, public access, authentication strategy or broker name replaces the broker ([AWS::AmazonMQ::Broker](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-amazonmq-broker.html)). Fix all of them at Gate 1.
10. **Policies that skip a queue type.** Each rule 8 finding, with the choice rule 8 gives.

### rabbitmq.conf key map

One Amazon MQ broker configuration replaces `rabbitmq.conf`, `conf.d`, `advanced.config`, `rabbitmq-env.conf` and `enabled_plugins`, and it accepts only documented keys ([configuring a broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-broker-configuration-parameters.html), [configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)). Take each key from the `read_rabbitmq_conf.py` output for the user's `rabbitmq.conf` and `conf.d` files, never from the files themselves, and map it yourself; a `value_hidden` setting maps by its key name. Translate every source key into exactly one place: `configuration.conf`, Managed by Amazon MQ (report section 5), a Gate 1 decision, or a blocker from assess. A key bound for `configuration.conf` goes there only when its value differs from the Amazon MQ for RabbitMQ default. Never repeat a secret value, as the assess section defines it; name its key with `<redacted>`. Where the target key takes an ARN, write a `CHANGE_ME` ARN placeholder.

| Source key | Goes to | Note |
|---|---|---|
| `consumer_timeout` | configuration.conf | Default 30 minutes on both sides; 0 means no limit. 4.3 enforces it on quorum queues only |
| `heartbeat` | configuration.conf | 60 to 3600 seconds on Amazon MQ for RabbitMQ |
| `max_message_size` | configuration.conf | Up to 134217728 (128 MiB). The Amazon MQ for RabbitMQ default is 512 KiB, the open source default 16 MiB. The source value is a limit, not a message size: set it from the largest real message (assess question 7), and above 1 MB offer a claim check first ([assess.md](assess.md) section 7) |
| `connection_max`, `channel_max_per_node`, `consumer_max_per_channel`, `cluster_queue_limit`, `cluster_exchange_limit`, `vhost_max`, `runtime_parameters.limits.shovel` | configuration.conf | Defaults are on for each instance type, and a value above the maximum is refused ([resource limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-resource-limits.html)). The source value is a sizing input: set only the `limits_to_raise` values of the chosen size, and load test raised limits first |
| `management.restrictions.operator_policy_changes.disabled` | configuration.conf | Only when Gate 1 recreates operator policies |
| `quorum_queue.property_equivalence.relaxed_checks_on_redeclaration`, `secure.management.http.headers.enabled` | configuration.conf | Both default to true on Amazon MQ for RabbitMQ |
| `auth_backends.*`, `auth_mechanisms.*`, `auth_oauth2.*`, `management.oauth_*`, `auth_ldap.*`, `auth_http.*` | configuration.conf | As the authentication map says, including its unsupported keys and `aws.arns.*` keys |
| `ssl_cert_login_from`, `ssl_cert_login_san_type`, `ssl_cert_login_san_index`, `ssl_options.verify`, `ssl_options.fail_if_no_peer_cert`, `ssl_options.depth` | configuration.conf | For x.509 client certificates |
| `ssl_options.cacertfile` | configuration.conf | As `aws.arns.ssl_options.cacertfile`, only when the source verifies client certificates |
| `management.ssl.verify`, `management.ssl.depth`, `management.ssl.cacertfile` | configuration.conf | The CA becomes `aws.arns.management.ssl.cacertfile` |
| `management.ssl.fail_if_no_peer_cert` | Gate 1 decision | Strict mTLS for management is not supported |
| `message_interceptors.*` | Gate 1 decision | Not supported on Amazon MQ for RabbitMQ |
| `mqtt.*`, `stomp.*`, `web_mqtt.*`, `web_stomp.*`, `stream.*` | Blocker | Assess reports these protocols as blockers |
| `ssl_options.*` (other keys), `management.ssl.*` (other keys) | Managed by Amazon MQ | AWS issues and rotates the server certificate. TLS 1.2 with two cipher suites, and no CRL checks |
| `listeners.*`, `num_acceptors.*`, `tcp_listen_options.*`, `management.tcp.*`, `management.listener.*`, `prometheus.*` | Managed by Amazon MQ | Fixed listeners: 5671 for AMQP, 443 and 15671 for management |
| `vm_memory_high_watermark.*`, `vm_memory_high_watermark_paging_ratio`, `vm_memory_calculation_strategy`, `total_memory_available_override_value`, `disk_free_limit.*` | Managed by Amazon MQ | Set by instance type, and cannot be changed ([instance types](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html)). Size by instance type and storage instead |
| `cluster_formation.*`, `cluster_name`, `cluster_partition_handling`, `cluster_keepalive_interval`, `default_queue_type`, `queue_leader_locator`, `queue_master_locator` | Managed by Amazon MQ | Amazon MQ for RabbitMQ forms the cluster, and its default queue type is quorum |
| `log.*` | Managed by Amazon MQ | Logs go to CloudWatch Logs when log publishing is on. JSON logging is not supported ([version management](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)) |
| `default_user`, `default_pass`, `default_vhost`, `default_permissions.*`, `default_user_tags.*`, `loopback_users`, `loopback_users.*` | Managed by Amazon MQ | CreateBroker creates the bootstrap admin. Never repeat `default_pass` |
| `load_definitions`, `definitions.*` | Managed by Amazon MQ | Definitions are imported through the HTTP API after creation |
| `deprecated_features.permit.*` | Managed by Amazon MQ | Not configurable, so the 4.3 denials apply. Fix the apps that use these features |
| `frame_max`, `channel_max`, `collect_statistics_interval`, `management.rates_mode`, `classic_queue.*`, `quorum_queue.*` (other keys), `raft.*`, `distribution.*`, `credit_flow_default_credit` | Managed by Amazon MQ | Not among the documented keys |
| any other key | Managed by Amazon MQ | Never put an undocumented key in configuration.conf |

Limits can go in instance sections such as `{{m7g.large.3}}`, which accept limit keys only. Settle every limit in plan: after creation, a configuration change waits for a reboot or the maintenance window, as instance type and engine version changes do ([applying configurations](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-creating-applying-configurations.html)). Raised limits must be in place before the definitions import, so the import does not run into them.

### advanced.config, rabbitmq-env.conf and plugins

- **advanced.config.** Amazon MQ for RabbitMQ offers no `advanced.config`. The broker configuration takes only the documented keys ([configuring a broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-broker-configuration-parameters.html), [configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)); no AWS page mentions `advanced.config`, so say that this follows from the documented keys. List each setting the user gives. A static shovel becomes a Gate 1 decision, like the source's other links. A setting with a documented key moves to `configuration.conf`. Any other setting is dropped and listed under Managed by Amazon MQ, or becomes a Gate 1 decision when an app relies on it.
- **rabbitmq-env.conf and Erlang VM flags.** There is no way to set them. The configuration has no key for them. List the dropped runtime tuning under Managed by Amazon MQ, and plan a load test instead.
- **enabled_plugins.** Map each plugin that `read_rabbitmq_conf.py` lists under `enabled_plugins`, never the file itself, with this table:

| Plugin | Goes to |
|---|---|
| `rabbitmq_management`, `rabbitmq_shovel`, `rabbitmq_federation`, `rabbitmq_consistent_hash_exchange`, `rabbitmq_prometheus`, `rabbitmq_jms_topic_exchange` | Managed by Amazon MQ: on the [Amazon MQ plugin list](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html), and the broker configuration has no plugin setting |
| `rabbitmq_management_agent`, `rabbitmq_web_dispatch`, `rabbitmq_shovel_management`, `rabbitmq_shovel_prometheus`, `rabbitmq_federation_management`, `rabbitmq_federation_prometheus` | Managed by Amazon MQ: companions of the plugins in the row above, with no setting of their own to carry over |
| `rabbitmq_auth_backend_oauth2`, `rabbitmq_auth_backend_ldap`, `rabbitmq_auth_backend_http`, `rabbitmq_auth_mechanism_ssl`, `rabbitmq_aws` | Managed by Amazon MQ: turned on by the matching keys in `configuration.conf`, as the authentication map below says |
| `rabbitmq_amqp1_0` | Managed by Amazon MQ: AMQP 1.0 is part of RabbitMQ 4 core |
| `rabbitmq_peer_discovery_*` | Managed by Amazon MQ: Amazon MQ for RabbitMQ forms the cluster |
| `rabbitmq_auth_backend_cache` | Managed by Amazon MQ: dropped, so the LDAP or HTTP server gets every lookup. Size that server for it |
| `rabbitmq_top`, `rabbitmq_trust_store`, `rabbitmq_tracing`, `rabbitmq_auth_backend_internal_loopback` | Gate 1 decision: dropped once the user confirms that nothing depends on it. A trusted client CA moves to `aws.arns.ssl_options.cacertfile` |
| `rabbitmq_stream`, `rabbitmq_stream_management`, `rabbitmq_mqtt`, `rabbitmq_stomp`, `rabbitmq_web_mqtt`, `rabbitmq_web_stomp`, `rabbitmq_web_mqtt_examples`, `rabbitmq_web_stomp_examples`, `rabbitmq_delayed_message_exchange`, `rabbitmq_event_exchange` | Blocker, unless the user confirms that nothing uses it |
| `rabbitmq_schema_definition_sync`, `rabbitmq_standby_replication` | Out of scope: Tanzu RabbitMQ commercial plugins |
| `rabbitmq_sharding`, `rabbitmq_recent_history_exchange`, and any other community or custom plugin | Blocker when an app depends on it; otherwise dropped and listed under Managed by Amazon MQ |

### Authentication map

| Source | Target | What changes |
|---|---|---|
| Internal users | simple users in `definitions.json` with `CHANGE_ME_*` passwords, plus the bootstrap admin from CreateBroker | Password hashes are not imported. Provision fills in the real passwords before the import, so no user is live with a placeholder. `guest` is dropped, because Amazon MQ for RabbitMQ deletes it. Supported user tags are `administrator`, `management`, `monitoring` and `policymaker` ([broker users](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-simple-auth-broker-users.html)) |
| LDAP (`auth_ldap.*`) | LDAP in `configuration.conf` | LDAPS is required: set `auth_ldap.use_ssl` or `auth_ldap.use_starttls`. Bind passwords and certificate files become `aws.arns.*` keys, with `aws.arns.assume_role_arn`. `auth_ldap.log` cannot be `network_unsafe`. The server must be reachable from the public internet, or through private networking ([LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html)) |
| OAuth 2.0 (`auth_oauth2.*`, and `management.oauth_*` for management login) | OAuth 2.0 in `configuration.conf` | URLs start with `https://`, tokens are JWTs, and the identity provider's certificate comes from a public CA. These keys are not supported: `auth_oauth2.https.cacertfile`, `auth_oauth2.oauth_providers.*.https.cacertfile`, `auth_oauth2.signing_keys.*`, `management.oauth_client_secret` and `management.oauth_resource_servers.*.oauth_client_secret`. So UAA cannot be the identity provider, and static signing keys move to a JWKS endpoint. Turning OAuth 2.0 on for an existing broker needs `mq:UpdateBrokerAccessConfiguration` ([OAuth 2.0](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html)) |
| HTTP auth (`auth_http.*`) | HTTP auth in `configuration.conf` | Paths use `https://`, `auth_http.http_method` is `get` or `post`, and certificate files become `aws.arns.*` keys. The server must be reachable from the public internet ([HTTP auth](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/http-for-amq-for-rabbitmq.html)) |
| x.509 client certificates (`rabbitmq_auth_mechanism_ssl`) | SSL certificate authentication in `configuration.conf` | Keep `ssl_cert_login_from` (`distinguished_name`, `common_name` or `subject_alternative_name`, with `ssl_cert_login_san_type` and `ssl_cert_login_san_index`). The client CA becomes `aws.arns.ssl_options.cacertfile`, and a private CA is allowed. CRL checks (`ssl_options.crl_check`) are not supported ([SSL certificate authentication](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ssl-for-amq-for-rabbitmq.html)) |
| Management over mTLS | `management.ssl.verify`, with the CA as `aws.arns.management.ssl.cacertfile` | Strict mTLS is not available for the management API, so certificate-only management access cannot be enforced ([mTLS](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-mtls.html)) |
| `rabbitmq_auth_backend_cache` | dropped | The LDAP or HTTP server gets every lookup |
| A custom auth backend | a supported method chosen at Gate 1 | Amazon MQ for RabbitMQ runs no custom plugins |
| Several backends (`auth_backends.1`, `auth_backends.2`) | the same chain | Keep an internal fallback where the source had one. When you recommend OAuth 2.0, name the fallback: simple username and password authentication, with the password in AWS Secrets Manager |

### Limits and sizing

Amazon MQ for RabbitMQ turns resource limits on by default, while open source RabbitMQ leaves most of them unset (`connection_max`, the queue and vhost limits); its `max_message_size` defaults to 16 MiB ([configuration](https://www.rabbitmq.com/docs/4.3/configure)). Each limit can be raised up to its maximum. Compare each source peak with the target default and maximum before you pick the size. The figures below were checked 2026-11-06 ([default limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html), [maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html), [instance types](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html)):

| Source peak | Target default | When the peak is higher |
|---|---|---|
| Connections per node | per instance type, for example 500 on `mq.m7g.large` | `connection_max` up to its maximum (5,000 per node on `mq.m7g.large`), or a larger instance |
| Channels per node | per instance type, for example 1,500 on `mq.m7g.large` | `channel_max_per_node` up to its maximum, or a larger instance |
| Consumers on one channel | 10 on every size, at most 1,000 | `consumer_max_per_channel` below 1,000; above it, the app spreads consumers over more channels |
| Queues, exchanges and vhosts per broker | per instance type, for example 1,000 queues, 1,000 exchanges and 50 vhosts on `mq.m7g.large` | The matching limit key, or a larger instance |
| Largest message | 512 KiB | `max_message_size`, up to 128 MiB, set from the largest real message; above 1 MB, a claim check first |
| Backlog per node | the default disk per node | `StorageSize` up to the instance's maximum: Amazon MQ for RabbitMQ supports configurable storage ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)). It is a multiple of 5 GB ([instance types page](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html)) |

Size with plan.md section 5 and `size_and_cost.py`, as the [sizing guidelines](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-sizing-guidelines.html) say, and put any raised limit in `configuration.conf` so it applies before the definitions import. An export has no node count and no load figures, so ask for them in one message. Use the peak over at least two weeks of normal traffic, as totals for the whole source cluster: the script spreads connections and channels over the 3 target nodes, so never divide them by the source node count.

| `plan-inputs.json` field | Source figure | Where it comes from |
|---|---|---|
| `workload.connections` | connections at peak | Prometheus `rabbitmq_connections` summed over the nodes; `GET /api/overview` field `object_totals.connections`; `rabbitmqctl list_connections name pid channels` |
| `workload.channels` | channels at peak | Prometheus `rabbitmq_channels`; `GET /api/overview` field `object_totals.channels`; `rabbitmqctl list_channels name pid consumer_count` |
| `workload.consumers_per_channel` | the most consumers on one channel | `GET /api/channels?columns=name,consumer_count`, or the largest `consumer_count` from `list_channels`, read while every app runs |
| `workload.queues` | the larger of the queue count in `definitions.json` and the queue count at run time | Prometheus `rabbitmq_queues`; `GET /api/overview` field `object_totals.queues`. Apps can declare queues the export does not hold |
| `workload.exchanges`, `workload.vhosts` | the counts after convert | `definitions.json` |
| `workload.max_message_bytes` | the largest message body, in bytes | `rabbitmq-diagnostics message_size_stats` or Prometheus `rabbitmq_message_size_bytes_bucket` |
| `workload.current_store_gb` | one copy of the backlog at peak, in GB of 1,000,000,000 bytes | the sum of `message_bytes` from `GET /api/queues?columns=vhost,name,type,message_bytes`, or Prometheus `rabbitmq_queue_messages_bytes` |
| `source_brokers` | `[]` | A self-managed cluster has no Amazon MQ price, so report section 9 shows the target cost only. Never estimate the on-premises cost |

- The list commands and the HTTP API report the whole cluster from any node, but only at the moment they run ([rabbitmqctl](https://www.rabbitmq.com/docs/4.3/man/rabbitmqctl.8), [HTTP API](https://www.rabbitmq.com/docs/4.3/http-api-reference)). Prometheus keeps the history, for example `max_over_time(sum(rabbitmq_connections)[14d:5m])` ([Prometheus](https://www.rabbitmq.com/docs/4.3/prometheus)). Each node reports its own connections and channels, and the queues it leads, so the sum counts each one once. On 4.3, `list_connections` and `list_channels` have no `node` column; their `pid` starts with the node name.
- `message_size_stats` counts messages in ranges whose upper ends are 100, 1,000, 10,000, 100,000, 1,000,000, 10,000,000, 50,000,000 and 100,000,000 bytes. Use the upper end of the highest range that holds messages, unless the app owners know better. The range that ends at 1,000,000 bytes spans the 512 KiB default, so ask the app owners first in that case.

From N source nodes to 3:

- **Load per node.** The cluster has exactly 3 nodes ([deployment options](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-broker-architecture.html)). A source with N nodes moves its whole load onto 3, so each target node carries about N/3 times the connections, channels and classic queues of a source node. During maintenance, 2 nodes carry it all.
- **The store input.** `current_store_gb` is the backlog counted once. Do not use `rabbitmqctl list_queues message_bytes`, which prints an empty value for quorum queues ([rabbit_quorum_queue](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_quorum_queue.erl#L2227)). Do not use or add up the disk the source nodes use, because each quorum queue member keeps a full copy on its own node ([quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues)). Each of the 3 target nodes holds every quorum queue in full ([quorum queue best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-best-practices.html)), so the script compares the whole store, plus the 2 GiB disk alarm limit, with the disk of one node. A source with N nodes and 3 replicas per queue kept about 3/N of the quorum data on each node.
- **Memory per node.** Memory grows the same way, by about N/3 times. The bundled script does not check memory, so label this check "not checked by the bundled script". Multiply the peak resident memory of the busiest source node (`rabbitmq-diagnostics status` prints gb of 1,000,000,000 bytes, so convert to GiB) by N/3. Keep the result under the memory high watermark of the target instance type: read it from `memory_high_watermark_gib` in the bundled limits snapshot, [rabbitmq-m7g-limits.json](../assets/rabbitmq-m7g-limits.json), and give its `memory_verified` date and its source, the Memory alarm table on the [instance types](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rmq-broker-instance-types.html) page (`field_sources.memory_high_watermark_gib`). Otherwise recommend the smallest size in the snapshot's `instance_order` whose watermark holds it, and re-run the script with `target.instance` to cost it. Source tuning of the memory and disk thresholds becomes a choice of instance type and storage, and the user's load test decides.

Read `sizing-and-cost.json` as broker-parameters.md section 2 says, with these points for a RabbitMQ source:

- **Node loss.** Maintenance restarts one node at a time, and its clients reconnect to the other two ([maintenance window](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/maintaining-brokers.html)). Both bounds of `sizing.range` check connections and channels on 2 of the 3 nodes. For example, 900 connections and 4,000 channels give 2,000 channels per node with one node down: the upper bound is `mq.m7g.xlarge` (default 3,000), and the lower bound is `mq.m7g.large` with `channel_max_per_node` raised to 2,000 (maximum 15,000), for after a load test validates it.
- **Storage.** The largest disk is 500 GB per node, so a one-copy backlog above 497.85 GB fits no size and the script exits 3. When the costed disk leaves less than 10 GB above `need_gb_per_node`, recommend the smallest larger `StorageSize` that leaves 10 GB (Amazon MQ for RabbitMQ supports configurable storage), costed with `target.storage_gb_per_node`, and name the smaller one (or the default disk) as the cheaper option. The 500 GB and 10 GB figures were checked 2026-11-06 ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)). Set the instance type and `StorageSize` in `create-broker.json`, because a later change waits for a reboot or the maintenance window.

For example, a 5-node source with peaks of 4,500 connections and 13,500 channels has 2,250 connections and 6,750 channels per node with one node down. The upper bound and recommendation is `mq.m7g.4xlarge`, because 2,250 connections exceed the `mq.m7g.2xlarge` default of 2,000. The lower bound is `mq.m7g.large`, within its maximums of 5,000 and 15,000, with `connection_max` 2,250 and `channel_max_per_node` 6,750.

### Network

- Private by default, as plan.md says. On-premises clients, and the host that runs the definitions import, reach a private broker over VPN or AWS Direct Connect into the broker VPC. That is the user's own action, in report section 12.
- Choose the VPC and the subnets (one per Availability Zone, up to 3; none for a public cluster) now. They cannot change after creation; a change means a new broker with a new endpoint.
- Choose the endpoint IP type now: IPv4, IPv6 or dual stack. It follows the subnets and cannot change later ([private broker](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)). A dual-stack broker has a second endpoint name that ends in `on.aws`, and IPv6 clients use that name ([connecting to Amazon MQ](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/connect-to-amazonmq.html)).
- List the VPCs and AWS accounts the clients run in. Clients outside the broker VPC need routes into it, such as VPC peering, AWS Transit Gateway, VPN or Direct Connect, and DNS that resolves the broker endpoint.
- Keep the on-premises address ranges for the pre-flight's `--client-cidr` in provision.

### Self-check for a RabbitMQ source

Check `create-broker.json`, `definitions.json` and `configuration.conf` against this list instead of the list in plan.md section 4. Fix anything that fails, except an ERROR that step 5 under Definitions from convert sends back to assess. Check again, and put the final result in report section 10:

- [ ] `EngineVersion` is the latest version Amazon MQ recommends, not carried over from the source
- [ ] `HostInstanceType` is `mq.m7g.large` or larger, from the sizing guidelines
- [ ] `HostInstanceType` is the final instance, as step 3 under Definitions from convert says, and every `max-length` that rules 6 and 7 set is the rule 6 value for it; every `limits_to_raise` value of the chosen size is in `configuration.conf`; `options.target_instance` in `definitions-changes.json` equals it, `options.admin_user` is the CreateBroker admin name, and `options.quorum_file` is set when the user moved queues to quorum at Gate 1; the `quorum-requested` entries, `changed` or `kept`, name exactly the queues of the Gate 1 quorum list, apart from a line whose `removed` or `kept` entry carries `quorum_line`
- [ ] `DeploymentMode` is `CLUSTER_MULTI_AZ`
- [ ] `PubliclyAccessible` is false unless the user chose public
- [ ] one subnet per Availability Zone, up to 3, for a private cluster; none for a public broker; and every network value is a `CHANGE_ME_*` placeholder
- [ ] at most one admin user, with a `CHANGE_ME_*` password, or none with OAuth 2.0 only; never `guest`
- [ ] no `definitions.json` user has the admin's name (`Users[0].Username` in `create-broker.json`): the import would change that user's password and tags; run convert again with `--admin-user`, or rename the application user
- [ ] `Logs.General` is true; `EncryptionOptions`, the maintenance window and tags are set
- [ ] `definitions.json` comes from convert, `definitions-changes.json` lists every change convert made, and report section 4 lists every entry and every policy plan added
- [ ] every queue keeps its type, durability and arguments, except what `definitions-changes.json` lists; the only added queue is `migration.smoketest`; no stream queues and no transient non-exclusive queues
- [ ] no vhost default queue type of `classic`, no `global_parameters` or `operator_policies` section, and no `parameters` entry other than `vhost-limits`
- [ ] every policy on vhost `/` that applies to queues (`apply-to` `all`, `queues`, `classic_queues` or `quorum_queues`) has a priority above 1 and sets `max-length`; no policy has an `ha-*`, `queue-mode`, `queue-version`, `queue-master-locator` or federation key; each vhost the rule 7 WARN names has a length limit policy, or a Gate 1 item 8 answer that it needs none
- [ ] every user that had a password or a hash on the source has a `CHANGE_ME_*` password, a user without one keeps none, and no user has a `password_hash`; the Gate 1 user decisions are applied
- [ ] `configuration.conf` holds only documented keys, and every source `rabbitmq.conf` key is in it, in report section 5, or in a Gate 1 decision
- [ ] no permission or topic permission pattern has an empty alternative: none starts or ends with `|` or holds `||`, `(|` or `|)`
- [ ] every `aws.arns.*` key comes with `aws.arns.assume_role_arn`
- [ ] no secret anywhere in the folder: no password hash, no copy of the export or the conf files, and no secret value from them
- [ ] `validate_definitions.py --source rabbitmq` exits 0, and each binding-end WARN (a non-built-in `amq.*` end included) has the user's answer recorded in `decisions.md` ([config-surfaces.md](config-surfaces.md) section 4, Binding ends)

### migration-report.md for a RabbitMQ source

Keep the 12 sections of plan.md section 6, in order. For a RabbitMQ source they hold:

| Section | Content |
|---|---|
| 1 Summary | the verdict, and the numbers of blockers and Gate 1 decisions |
| 2 Cannot be migrated | the No as-is findings from assess, repeated first |
| 3 Direct mappings | `rabbitmq.conf` keys that land in `configuration.conf`, topology that converts unchanged, and authentication that maps as it is |
| 4 Approximate mappings | each entry of `definitions-changes.json` with the meaning of its rule, each policy plan added for rules 7 and 8, and each authentication or TLS setting that changes, with what behaves differently |
| 5 Managed by Amazon MQ | the dropped keys, plugins, `advanced.config` and `rabbitmq-env.conf` settings, and why |
| 6 Blockers and decisions needed | the Gate 1 topology decisions and any other open Maybe items, each with options and a doc link |
| 7 Client readiness | the label per app, its must-change items, and the client settings every app needs from the migrate-clients section |
| 8 Target broker | the instance as the sizing-guidelines recommendation, `CLUSTER_MULTI_AZ`, storage, network, authentication, the sizing reason and the node-failure headroom; the sizing range (`sizing.range`: the upper bound on the default limits, the lower bound on the maximum limits with its `limits_to_raise`), the rule to stay at the recommendation (the upper bound, or the largest size when no size holds the load on its defaults) until a load test validates a smaller size, and the offer to plan that sizing validation. No cost here |
| 9 Estimated monthly cost | the target cost, and a pre-production test broker's cost as plan.md section 6 says; with simple authentication, or an admin kept with OAuth 2.0, the Secrets Manager line (`cost.secrets`); a self-managed source has no Amazon MQ price to compare |
| 10 Self-check results | the self-check above, the last validator output, and a count reconciliation: the export count of each object type against `definitions.json`, one line per difference from `definitions-changes.json` or from a policy plan added, and one line each for the smoke-test queue, exchange and binding |
| 11 Accepted differences | the list below, plus any the plan adds |
| 12 Next steps | provision (Gate 2), client migration (Gate 3), validation, cutover (Gate 4), and the user's own actions below |

### Accepted differences

Put these in report section 11. Validate and cutover measure "behaves the same" against this list:

1. **Three nodes.** The cluster has exactly 3 nodes and survives one node down, not two. A source with 5 or 7 replicas survived two or three nodes down.
2. **Three replicas.** Each quorum queue has 3 replicas, whatever the source used.
3. **Classic queues are not replicated.** A queue kept classic lives on one node, is unavailable while that node restarts, and is not guaranteed to be durable in all cases.
4. **Weekly maintenance.** Amazon MQ may do maintenance in the weekly maintenance window, one node at a time, which can restart or replace a node and close its connections.
5. **Fixed alarm thresholds.** The memory and disk alarm thresholds come from the instance type and cannot be changed.
6. **No host access.** There is no node CLI and no shell. Operations use the management HTTP API, the Amazon MQ API and the console ([listener ports](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/working-with-rabbitmq.html)).
7. **Metrics.** CloudWatch has broker metrics, not per-queue metrics, for RabbitMQ 4 ([CloudWatch metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html)). Per-queue data comes from Prometheus or the management API.
8. **Default length limit.** What a queue does at a length limit on the target, where it differs from the source (a publisher sees a rejection only with publisher confirms):
   - Queues on vhost `/`, and queues that a policy from rules 6 and 7 matches, reject new messages at the rule 6 `max-length`, unless their policy keeps another `overflow`.
   - A policy with its own `max-length` (count) limit, or with only `max-length-bytes` and a `dead-letter-exchange`, and no `overflow` of its own keeps `drop-head`, as on the source, unless it has at-least-once dead-lettering and its `apply-to` includes quorum queues (`all`, `queues` or `quorum_queues`): then the policy gets `reject-publish`, or, for a split `reject-publish-dlx` policy, its `-quorum` part does while the classic part keeps dead-lettering. With only `max-length-bytes` and a `dead-letter-exchange`, the oldest messages are dead-lettered, not discarded, at the byte limit and at the count `max-length` that rule 6 adds. With only `max-length-bytes` and no `dead-letter-exchange`, the policy gets `reject-publish`: the count `max-length` that rule 6 adds never drops the oldest messages, and the byte limit itself now rejects new publishes where the source dropped the oldest messages. For example, an `audit-retention` rolling window with `max-length-bytes` 2 GiB rejects publishes at 2 GiB instead of keeping the newest 2 GiB. That covers a queue that sets only the `x-dead-letter-exchange` queue argument too: the source dead-lettered its oldest messages at the byte limit, and the target rejects new publishes there without dead-lettering them. A `byte-limit-queue-dlx` decision names each exported one; queues the apps declare at runtime are not in the export, so ask about them (Gate 1 item 4).
   - A limit set only as a queue argument (`x-max-length`, `x-max-length-bytes`) is not the policy's own. Where the source dropped the oldest messages at it: a quorum queue rejects publishes at it whenever the applying policy's `overflow` is `reject-publish` (rule 3 or rule 6), even with its own `x-overflow`, because a quorum queue takes `overflow` from its policy first; a classic queue with its own `x-overflow` keeps that behaviour; a classic queue without one takes the policy's `overflow` (under `reject-publish-dlx` it keeps dead-lettering at the limit, under rule 6's `reject-publish` it rejects).
   - A queue on vhost `/` with only a queue-argument limit and no source policy falls under the Amazon MQ for RabbitMQ default policy and rejects at that limit.
   - A vhost where Gate 1 item 8 chose no limit has none.
9. **SLA.** Clustered brokers have a 99.9% monthly uptime commitment ([Amazon MQ SLA](https://aws.amazon.com/amazon-mq/sla/)).
10. **Dropped tuning.** Erlang VM flags, `rabbitmq-env.conf`, `advanced.config` and the other Managed by Amazon MQ settings do not carry over.
11. **TLS.** TLS 1.2 only with two cipher suites, no CRL checks for client certificates, no strict mTLS for management, and no encryption between broker nodes.

### Your own actions (report section 12)

List these in report section 12, after the gates, as the user's own actions. The skill does not do them, and the cutover preconditions ask the user to confirm or accept each one:

1. **Network path:** VPN or AWS Direct Connect from on-premises into the broker VPC, for clients and for the host that runs the definitions import.
2. **DNS:** on-premises and peered resolvers resolve the broker endpoint.
3. **Trust stores:** add the Amazon trust chain to every client trust store before the switch.
4. **Infrastructure as code:** move host and configuration file code to the Amazon MQ broker and configuration resources: CloudFormation `AWS::AmazonMQ::Broker` and `AWS::AmazonMQ::Configuration`, Terraform `aws_mq_broker` and `aws_mq_configuration`, or AWS CDK, which offers L1 constructs only. Keep only the bootstrap admin in that code, and manage other users through the HTTP API: Terraform does not see them, and a change to its user block replaces the broker ([Terraform aws_mq_broker](https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/mq_broker)). Add a pipeline step that applies the definitions after broker creation.
5. **Dashboards and alarms:** rebuild them in CloudWatch or Prometheus before the first message moves. Amazon MQ for RabbitMQ creates no alarms for you.
6. **Runbooks:** rewrite the steps that use SSH, node files or node CLIs. Drop node add and remove steps, because the cluster scales by instance type or storage only. Drop quorum replica management, because Amazon MQ for RabbitMQ keeps 3 replicas. See [quorum queue best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/quorum-queues-best-practices.html).
7. **Backups:** schedule definitions exports through the HTTP API. There is no node access for data directory backups, and messages cannot be backed up ([RabbitMQ backup](https://www.rabbitmq.com/docs/4.3/backup)).
8. **Disaster recovery:** cross-Region data replication is an ActiveMQ feature ([CRDR](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/crdr-for-active-mq.html)). For RabbitMQ, build recovery yourself: a second broker with shovel or federation, or replay from producers.
9. **Audit:** CloudTrail logs Amazon MQ API calls, not changes made through the RabbitMQ management API ([CloudTrail](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/security-logging-monitoring-cloudtrail.html)). If compliance needs a trail of user, vhost or policy changes, add another control.
10. **Uptime:** compare the 99.9% SLA with the source's measured uptime.
11. **Upgrades:** plan future minor and major upgrades through UpdateBroker, one version step at a time. A major upgrade may need downtime or a second broker ([upgrading the engine version](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/upgrading-brokers.html)).

## Provision (stage 3)

Follow [provision.md](provision.md) as written; the parts below add to it (table at the top of this file). `create-broker.json` is the CLUSTER_MULTI_AZ template from plan, private unless the user asked for a public broker, so provision only replaces its network placeholders. If `HostInstanceType` changes after Gate 1, run convert again with the new `--target-instance` and the other options, repeat steps 4 and 5 under Definitions from convert, and treat it as a change under plan.md section 7 before Gate 2.

In the Gate 2 summary, say in one sentence that billing starts as soon as the broker exists and runs until the user deletes it. End the summary with the Gate 2 question and ask for an explicit yes. A pre-flight WARN is part of that question, as provision.md step 2 says, not an input question that holds the summary back. Ask for secret names before the summary, as provision.md step 3 says.

### User prerequisites

The skill does not set these up. Say them before the pre-flight. In the Gate 2 summary, list them next to the pre-flight result as checks the pre-flight cannot make.

- **Network path.** A private broker cannot be reached from outside its VPC ([private brokers](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)). On-premises clients therefore need a route into that VPC: AWS Site-to-Site VPN or AWS Direct Connect, or VPC peering or a transit gateway when the source runs in another VPC.
- **DNS for the endpoint.** On-premises hosts must resolve the endpoint name that `describe-broker` reports. This skill has not confirmed that the name resolves from on-premises DNS without extra setup. Once the broker exists, ask the user to check it from an on-premises client host (`nslookup <endpoint>`). If it does not resolve, DNS forwarding into the broker VPC is the user's own setup, for example with Amazon Route 53 Resolver inbound endpoints.
- **VPC DNS attributes.** `enableDnsSupport` and `enableDnsHostnames` must be on in the broker VPC ([RabbitMQ tutorials](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-on-amazon-mq.html)). Ask the user to confirm both before the pre-flight. Turning them on is the user's change.
- **No private networking.** This migration does not need Amazon MQ private networking (VPC Lattice resource gateways and resource shares), because the skill builds no shovel or federation link. Only an authentication backend inside the user's network can need it (see "Authentication backends" below), or a source link the user recreates on Amazon MQ during cutover that reaches a private broker (Gate 1 item 5).
- **Security group.** For a private broker, the user creates a dedicated security group with its rules, and gives its ID, before the pre-flight (next part). This is the one prerequisite the pre-flight checks. A public broker (only if the user asks) uses no security group, and the pre-flight checks no network prerequisite for it: follow the "Public broker" paragraph in provision.md step 2.

### Security group and pre-flight

- For a private broker, attach a dedicated security group at creation (a public broker gets none; see provision.md step 2). The set of security groups cannot change after creation, but the group's rules can ([private brokers](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configuring-private-broker.html)). The user creates that group for the broker, with its rules, before the pre-flight, and gives its ID (provision.md step 2). The skill does not create security groups or change their rules.
- Its rules allow TCP 5671 and 443 from each on-premises client range and from the host that runs the import, and never 0.0.0.0/0. The Prometheus ports stay optional, as SKILL.md says. Only a FAIL on these rules stops before the Gate 2 summary: the user changes the rules and the pre-flight runs again. A WARN on them goes into the Gate 2 summary as a decision, with its options, and you still show the whole summary (provision.md step 2).
- Pass every on-premises client range to the pre-flight with `--client-cidr`, once per range. C3
  then checks the rules against those ranges as well as this host and the VPC. Without it, a correct
  rule that allows only an on-premises range makes C3 report a WARN (C3 is a FAIL only when no rule allows TCP 443 or 5671 from any
  address; provision.md step 2).

```bash
python3 -I scripts/preflight_network.py --create-broker-json <dir>/create-broker.json --region <R> \
  --client-cidr <on-premises CIDR> [--client-cidr <another on-premises CIDR> ...]
```

- C4 warns when this host is outside the broker VPC, which is normal for an on-premises host. For this source, the option to offer is running the import from inside the VPC (next part). Offer a public broker only if the user asks for one, as provision.md says.

### Import from inside the VPC

- Run the import and its read-back (provision.md step 6) from a host inside the broker VPC, for example an instance in one of the broker's subnets. If this session cannot run there, hand over the commands, as provision.md says.
- Import `definitions.json`, the converted and edited file. Never import the raw source export, which holds password hashes.
- **Credentials.** The import, the read-back and the validate checks use the admin user that CreateBroker created. Its password comes from AWS Secrets Manager and reaches curl on standard input (`amq_auth | curl -K -`, provision.md step 6). It never goes on a command line, in chat or in the output folder; it passes only through the private temporary files of provision.md step 6, deleted on exit (SKILL.md, Security considerations). With OAuth 2.0 only, use a management token from the user's identity provider, read from a private file that reaches curl on standard input too (`amq_token | curl -K -`, provision.md step 6). Use no other credential, and never ask the user to paste one.
- **A re-import does not fix a queue or an exchange.** Importing the file again leaves a queue or exchange that already exists as it is, so a wrong type, durability or argument stays wrong. An existing vhost, such as `/`, is the exception: it takes its description, tags and default queue type from the file. To fix a queue or exchange, delete it, then import again. Each delete is a repair write after Gate 2, like deleting a failed broker in provision.md: name the object, say what deleting it loses (a deleted queue loses its messages), and ask for its own yes. A request to "fix it" is not that yes.
- Users, vhosts and permissions exist only inside RabbitMQ. Create and change them through the management API or the console; the Amazon MQ Users API does not store or show them ([broker users](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-simple-auth-broker-users.html)). `definitions.json` keeps the `CHANGE_ME` passwords. The import runs from a private copy in which provision fills in each app user's real password from its own Secrets Manager secret (provision.md step 6), so no app user is live with a placeholder.
- There is no boot-time definitions loading. `load_definitions` and the `definitions.*` keys are not configurable values, so they never go in `configuration.conf` ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)). The management API import after creation is the only bulk path.
- **Default policies on vhost /.** Amazon MQ for RabbitMQ sets its AWS-DEFAULT policies (on a cluster, a `max-length` with `overflow` `reject-publish`) on the default vhost `/` only. A vhost that the import creates gets none ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html), [applying default policies](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults-applying-policies.html)). After the import, confirm that each imported vhost has the guardrail policy the plan chose, or that `decisions.md` records that it has none.
- Record the broker ID (provision.md step 5) and each AMQPS endpoint, exactly as `describe-broker` reports it (step 6), in `decisions.md`. Clients and the cutover use those names.

### Bootstrap admin

- CreateBroker creates one admin user, or none with OAuth 2.0 only. Every other user comes from the definitions import, never from CreateBroker ([CreateBroker](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html)).
- The admin username has 2 to 100 characters: letters, digits, `-`, `.` and `_` only, and it is never `guest` ([CreateBroker](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers.html)). It is also never `monitoring-AWS-OWNED-DO-NOT-DELETE`, the system user Amazon MQ for RabbitMQ creates for its own monitoring ([LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html)). If the source's admin name breaks these rules, ask the user for a new one. Plan already checked these rules. If the name must still change here, go back to plan: run convert again with the new `--admin-user`, redo the policy and vhost edits and the smoke-test objects, validate again, and treat it as a change under plan.md section 7 before Gate 2.

### Configuration, reboots and the maintenance window

- `configuration.conf` is created and attached before the broker (provision.md step 5), so it applies from the start. Amazon MQ for RabbitMQ accepts allowlisted keys only ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)). If `update-configuration` rejects the file, report the error as returned and fix the key in plan. Never drop a key silently to get past the error.
- Put every raised resource limit in `configuration.conf` before the import, so the import and the first clients do not hit a default limit. A value above the instance's maximum is refused ([resource limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configure-resource-limits.html), [maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)).
- **Operator policies.** Operator policy changes are off by default. If Gate 1 chose to recreate source operator policies, `configuration.conf` sets `management.restrictions.operator_policy_changes.disabled = false`, and the user recreates each one by hand after creation (`PUT /api/operator-policies/<vhost>/<name>`, with the vhost and the name URL-encoded, SKILL.md rule 13), as Gate 1 decided; the skill does not. Where a policy and an operator policy set the same limit, RabbitMQ applies the more conservative value ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html), [RabbitMQ policies](https://www.rabbitmq.com/docs/4.3/policies)).
- **Changes after creation.** A new configuration revision, an engine version change or an instance type change applies only at the next reboot or maintenance window, one node at a time. A storage size change waits for the next restart (`pendingStorageSize`). Batch these changes into one reboot before the first client moves. A reboot takes about 5 minutes, longer with deep queues or an instance type change, and the cluster stays available while its nodes restart one at a time ([configurations](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-creating-applying-configurations.html), [rebooting](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-rebooting-broker.html), [Broker API](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers-broker-id.html)). Name a change the plan already needs, with its reboot, in the Gate 2 summary. A change that comes up after Gate 2 is a repair write: name it with its impact and ask for its own yes before each `update-configuration`, `update-broker` or `reboot-broker` call.
- Pick the instance type and the storage size before the cutover; Amazon MQ for RabbitMQ supports configurable storage ([configurable storage](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-configurable-storage.html)). Set the storage size at creation. A later resize or storage increase is a rolling restart, and clients reconnect as each node restarts ([changing the instance type](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/upgrading-instance-type.html)).
- The maintenance window is weekly and lasts up to 2 hours. Pick a low-traffic slot ([maintenance window](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/maintaining-brokers.html)); cutover.md Before you start keeps the cutover out of it.

### Encryption, tags and logs

- Encryption at rest is always on, and the key is chosen at creation. Amazon MQ and Amazon EBS use grants on a customer managed KMS key, so the role that creates or updates the broker needs `kms:CreateGrant` and `kms:DescribeKey` on it. Disabling or deleting that key degrades the broker ([data protection](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/data-protection.html)).
- Set the organization's required tags at creation. A broker takes up to 50 tags ([quotas](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-limits.html)).
- Keep `Logs.General` true. `describe-broker` reports the log group as `Logs.GeneralLogGroup`. Point log searches and alerts there instead of node log files ([broker preferences](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-rabbitmq-editing-broker-preferences.html), [Broker API](https://docs.aws.amazon.com/amazon-mq/latest/api-reference/brokers-broker-id.html)).

### Authentication backends

Only when plan kept one of these:

- **LDAP.** LDAPS or StartTLS only. Put the bind password in Secrets Manager. Give the password and any certificate file as ARNs, with the role in `aws.arns.assume_role_arn` ([LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html), [ARN support](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/arn-support-rabbitmq-configuration.html)). How the broker reaches the server is in [config-surfaces.md](config-surfaces.md) section 3.
- **HTTP authentication.** The service needs HTTPS URLs and certificate files given as ARNs, and the broker reaches it over the public internet. The private networking page does not list it, so a private auth service is not a confirmed path. Say so, and have the user test it before relying on it ([HTTP authentication](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/http-for-amq-for-rabbitmq.html)).
- **OAuth 2.0.** The broker's path to the JWKS URI, and the internal admin a private broker keeps until a token login works, are in [config-surfaces.md](config-surfaces.md) section 3. Plan a login test right after creation, before any client moves ([OAuth 2.0](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/oauth-for-amq-for-rabbitmq.html)).

## Migrate clients (stage 4)

The table at the top of this file says what this section replaces in [migrate-clients.md](migrate-clients.md). Load [client-quirks.md](client-quirks.md) and [jms-compatibility.md](jms-compatibility.md) only for JMS apps (2.8).

**Goal:** change only the connection layer of each application, so it connects to Amazon MQ for RabbitMQ 4.3 with the client library it already uses. Leave message handling, routing and business logic unchanged. Rewrite the same construct the same way in every application.

**Inputs:**

- The per-application readiness and client library list from assess. Run assess first if they are missing.
- The AMQPS endpoint for the app's IP type from `decisions.md` ([provision.md](provision.md) step 6), or as the user gives it. The broker FQDN is the host part of that URI. Never build or invent one. If it is unknown, use `amqps://CHANGE_ME_broker_endpoint:5671`, or host `CHANGE_ME_broker_endpoint` with port 5671.
- `definitions.json` and `definitions-changes.json` from plan. They give the app's user and vhost, and what convert kept, changed or removed for each queue the app declares.
- The `read_rabbitmq_conf.py` output for the user's source `rabbitmq.conf` and `conf.d` files, for `deprecated_features.permit.*` keys. Never open those files.

**Stop first if:** the application is `BLOCKED` and the user has not decided each blocker, such as a stream, MQTT, STOMP or WebSocket client, or a plugin Amazon MQ for RabbitMQ does not offer. Do not migrate around a blocker. Code that needs more than a connection-layer change is the user's change. Leave it untouched and list it as an open item.

### 1. Backup check (before any edit)

As in migrate-clients.md section 1: a reply that only asks you to go on is not a confirmation. Record the answer as a `Backup check: <project>` entry in `decisions.md`.

### 2. Prepare the diff for one application (no edits yet)

Work one application at a time. Read its build file and connection code, and note the client library and its version. Apply 2.1 and 2.2 with the library recipe in 2.3 to 2.8. Show the user one unified diff for the application, with a one-line reason per hunk. Do not write anything yet.

#### 2.1 What every diff covers

1. **One endpoint.** Replace every node host list, address array, list of connection parameters, load balancer name and DNS alias with the broker FQDN, in code and in resource files (`*.properties`, `*.yml`, `.env` examples). Keep the configuration key names and change only their values. A cluster is one Network Load Balancer endpoint in front of 3 nodes ([deployment options](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-broker-architecture.html)). The client checks the certificate against the FQDN, so a DNS alias of your own fails ([certificate verification](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/verify-broker-certificate-rabbitmq.html)). Apps keep using the FQDN after cutover.
2. **TLS on 5671.** Use `amqps` on port 5671 with a TLS context, and move any other port to 5671. All listeners use TLS, and 5671 serves AMQP 0-9-1 and AMQP 1.0 ([listener ports](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/working-with-rabbitmq.html)).
3. **Amazon trust chain.** Build the TLS context from a trust store that holds the Amazon Trust Services roots, preferably the runtime's default store. AWS issues and rotates the broker certificate, and the AWS examples show the issuer Amazon RSA 2048 M01 ([broker certificates](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/amazon-mq-certificates.html)). If the app or its host uses a custom store that holds only the on-premises CA (`javax.net.ssl.trustStore`, a Spring trust store, a Python `cafile`, a Node.js `ca`), add the Amazon roots to it. Amazon Trust Services recommends that a custom store hold all five of its roots: Amazon Root CA 1 to 4 and Starfield Services Root Certificate Authority G2 ([repository](https://www.amazontrust.com/repository/)).
4. **Hostname check.** Verify the broker FQDN against the certificate's subjectAltName. Remove code that trusts every certificate, turns verification off, matches only the CN, or pins a certificate, fingerprint or subject. Amazon MQ for RabbitMQ rotates broker certificates, and the subject can change ([certificate verification](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/verify-broker-certificate-rabbitmq.html)).
5. **TLS 1.2.** TLS 1.3 is not available for RabbitMQ brokers, and the two supported cipher suites are TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384 and TLS_ECDHE_RSA_WITH_AES_128_GCM_SHA256 ([data protection](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/data-protection.html)). Remove settings that allow only TLS 1.3, and cipher lists that contain neither suite.
6. **Reconnect.** Keep or turn on the library's automatic recovery, and retry the first connect with capped backoff, for example 1 second doubling to 30 seconds. Maintenance restarts one node at a time, and the connections to that node are severed and must be re-established ([deployment options](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-broker-architecture.html)). Automatic recovery does not cover a failed first connect ([network resilience](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)).
7. **Re-declare after a reconnect.** Exclusive and server-named queues are deleted when their connection closes ([queues](https://www.rabbitmq.com/docs/4.3/queues)). Re-declare them, with their bindings and consumers, after every reconnect. Topology recovery does this in the Java and .NET clients.
8. **Heartbeats.** Keep AMQP heartbeats on, at 60 seconds or less. A Network Load Balancer stops tracking a TCP flow that is idle for longer than its idle timeout, 350 seconds by default, and the next packet gets a reset ([NLB idle timeout](https://docs.aws.amazon.com/elasticloadbalancing/latest/network/network-load-balancers.html#connection-idle-timeout)). The broker heartbeat is 60 seconds by default and can be set from 60 to 3600 ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)). Use heartbeats rather than TCP keepalive tuning to keep idle connections open. Change the client value only where the app sets 0 or more than 60, and then set 30 ([heartbeats](https://www.rabbitmq.com/docs/4.3/heartbeats)). If `configuration.conf` raises `heartbeat` above 60, also set 30 in every client that accepts the broker's value.
9. **Publisher confirms.** Turn on publisher confirms on every publishing channel, and let a negative acknowledgement (nack) reach the app's error handling. On a cluster, the default policy sets `max-length` with `overflow: reject-publish`, so a full queue rejects new messages, and publishers must use confirms to avoid losing them ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html)). Messages published while a connection is down are lost ([Java client](https://www.rabbitmq.com/client-libraries/java-api-guide#publishers)), so resend messages that were not confirmed. A resend can create a duplicate, so consumers should be idempotent ([confirms](https://www.rabbitmq.com/docs/4.3/confirms)).
10. **Credentials and vhost.** Keep the app's secret source, such as environment variables or a secrets store. Use the app's user and vhost from `definitions.json`; provision sets the real passwords. Never use `guest`, which Amazon MQ for RabbitMQ deletes ([broker setup](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-broker-setup.html)). That includes a library default of `guest` when the app sets no user. Never hardcode or commit a secret.
11. **Connection name.** Set a client-provided connection name ([connection names](https://www.rabbitmq.com/docs/4.3/connections#client-provided-names)), so each connection can be traced to its app without relying on client IP addresses.

#### 2.2 What to change only when the code has it

- **More than 10 consumers on one channel.** Amazon MQ for RabbitMQ allows 10 consumers per channel by default ([default limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-limits-configuration.html), checked 2026-10-27), and the next `basic.consume` fails with `NOT_ALLOWED` ([limit errors](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)). Give each group of at most 10 consumers its own channel. If the app cannot split them, raising `consumer_max_per_channel` in `configuration.conf` is a plan change: go back to plan and Gate 1.
- **Global QoS.** Remove `global=true` and set the prefetch per consumer; if several consumers shared one global prefetch, divide it between them. The AWS page says 4.3 returns a channel error ([RabbitMQ 4.3](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html)); open-source 4.3 applies the value per consumer instead ([rabbit_channel.erl](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L1472-L1492)), which multiplies the unacknowledged messages by the consumer count.
- **Transient non-exclusive queues.** On 4.3, a declare that is both non-durable and non-exclusive is rejected ([RabbitMQ 4.3](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-43.html)). Convert dropped these queues and their bindings, and listed each one in `definitions-changes.json`. Make the declare durable if several connections share the queue, or exclusive if only the declaring connection uses it. A queue TTL (`x-expires`) deletes a durable replacement when it is unused ([queue TTL](https://www.rabbitmq.com/docs/4.3/ttl#queue-ttl)). If the app relied on an imported binding for such a queue, add the bind after the declare.
- **Declared flags and arguments.** A declare of an existing queue must match that queue, or the broker closes the channel with `406 PRECONDITION_FAILED` ([property equivalence](https://www.rabbitmq.com/docs/4.3/queues#property-equivalence)). Make each declare's durable, exclusive and auto-delete flags and its `x-` arguments equal to that queue in `definitions.json`. Where convert changed a queue, change the declare the same way. For example, a queue moved to quorum with `--quorum` loses `x-max-priority`. Convert removes `x-queue-mode` and lists it in `definitions-changes.json`, so drop it from every declare, or the re-declare fails with 406. Also drop `x-queue-version: 1` and `x-queue-master-locator`. 4.3 rejects all three ([4.3.0 release notes](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/release-notes/4.3.0.md)). A declare without `x-queue-type` creates a quorum queue on Amazon MQ for RabbitMQ ([RabbitMQ 4](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)). So when the app creates a queue at run time that `definitions.json` does not hold, set `x-queue-type` in the declare to the type the user chose.
- **Passive declares.** On RabbitMQ 4.3.0, a passive declare needs `configure` permission. From 4.3.1, any one of configure, write or read is enough ([access control](https://www.rabbitmq.com/docs/4.3/access-control#passive-declarations)). An app that works on the source needs no change if plan kept its permissions.
- **Local random exchange.** Amazon MQ for RabbitMQ does not support local random exchanges, because the nodes are behind a Network Load Balancer ([RabbitMQ 4](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-4.html)). Change the app's exchange declare to the type recorded in its `Blocker decision` entry from assess.
- **Deprecated features the source re-permits.** The Amazon MQ for RabbitMQ configurable values list no `deprecated_features.permit.*` key ([configurable values](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/configurable-values.html)), so the 4.3 defaults apply: change each app that uses a feature found under Assess, Inputs and the first command (the items above, and 2.7 for address v1).
- **`frame_max` and amqplib.** RabbitMQ 4.1 and later need a `frame_max` of at least 8192, and Node.js amqplib 0.10.7 or later ([RabbitMQ 4.2](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-42.html)). Remove any lower client override. An app that connects to a 4.3 source today already meets both.
- **A connection per message or per request.** Every connection pays a TLS handshake. AWS recommends one connection per process and one channel per thread ([broker setup](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-broker-setup.html)). Reuse one long-lived connection when the connection code is in one place. Otherwise list it as an open item.
- **Publishing and consuming on one connection.** A memory or disk alarm blocks publishing connections, and a consumer on the same connection stalls too. RabbitMQ advises separate connections for publishing and consuming ([alarms](https://www.rabbitmq.com/docs/4.3/alarms)). Add a publishing connection where that stays in the connection code (2.3, 2.4). Otherwise list it as an open item.
- **Management API, UI and `rabbitmqadmin`.** The management listener is HTTPS on 443 and 15671, and there is no 15672 ([listener ports](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/working-with-rabbitmq.html)); the security group opens only 443 for management ([SKILL.md](../SKILL.md), Security considerations), so point HTTP API calls, health checks and dashboards at the `ConsoleURL` from `describe-broker`. RabbitMQ 4.3 removed the `rabbitmqadmin` v1 download ([4.3.0 release notes](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/release-notes/4.3.0.md)), so move scripts to [rabbitmqadmin v2](https://www.rabbitmq.com/docs/4.3/management-cli), and test them against the broker first.
- **Limit errors.** Retry a connection refused with `NOT_ALLOWED` (node connection limit) after a backoff, because a new connection can reach another node ([limit errors](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)). A `PRECONDITION_FAILED` on publish (a message above `max_message_size`, 512 KiB by default) or on declare is a fix to make, not an error to retry.

#### 2.3 Java amqp-client

- **Version.** Keep `com.rabbitmq:amqp-client` 5.x. From 5.33.0, TLS validates the certificate with the JVM default trust store and verifies the hostname by default. Before 5.33.0, an `amqps` URI or `useSslProtocol()` with no argument trusts every certificate and checks no hostname ([5.33.0 release notes](https://github.com/rabbitmq/rabbitmq-java-client/releases/tag/v5.33.0)). The code below verifies on 5.4.0 and later. With `useNio()`, use 5.21.0 or later, which fixed a TLS 1.2 handshake error through an AWS NLB ([5.21.0 release notes](https://github.com/rabbitmq/rabbitmq-java-client/releases/tag/v5.21.0)).
- **Factory and endpoint.** Replace `newConnection(Address[])`, `Address.parseAddresses(...)` and address lists with one host, as below. `trust.init((KeyStore) null)` loads the JVM default store, or the store that `javax.net.ssl.trustStore` names. If the app reads an AMQP URI, set it to `amqps://<fqdn>:5671/<vhost>`, then call `useSslProtocol(tls)` and `enableHostnameVerification()` after `setUri`.
- **Recovery.** Remove `setAutomaticRecoveryEnabled(false)` and `setTopologyRecoveryEnabled(false)`, and connect through the retry helper. Do not handle errors with `Connection.close()`, because a closed connection is not recovered ([network resilience](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-network-resilience.html)).
- **Publishing.** Open a second connection for publishing if the app also consumes. Call `confirmSelect()` once per publishing channel, and `waitForConfirms(timeout)` after each publish or batch. It returns false when the broker nacks a message, and throws `TimeoutException` when no confirm arrives in time. Either way the message is not confirmed, so the error path must keep or resend it. Do not call `waitForConfirmsOrDie` on a long-lived channel, because it closes the channel on a nack or a timeout ([ChannelN](https://github.com/rabbitmq/rabbitmq-java-client/blob/v5.37.1/src/main/java/com/rabbitmq/client/impl/ChannelN.java)). In a consumer callback, acknowledge the delivery only after the confirm. If the confirm fails, reject the delivery with requeue (`basicReject(tag, true)`) instead of throwing, because the default exception handler closes the channel when a callback throws ([exception handler](https://github.com/rabbitmq/rabbitmq-java-client/blob/v5.37.1/src/main/java/com/rabbitmq/client/impl/StrictExceptionHandler.java)). On RabbitMQ 4.3 a requeued `basic.reject` counts toward the quorum queue delivery limit and a requeued `basic.nack` does not, so a nacked message never reaches the dead-letter queue ([basic.nack](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L1249-L1257), [basic.reject](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_channel.erl#L1527-L1534), [delivery count](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_fifo.erl#L3884-L3899)). On a queue with no dead-letter exchange, the message is dropped after the limit, so back off before you reject it.
- **QoS and declares.** `basicQos(n, true)` becomes `basicQos(n)`. `queueDeclare()` with no arguments is server-named and exclusive, so it stays. Change other declares as in 2.2.

```java
ConnectionFactory factory = new ConnectionFactory();
factory.setHost(brokerHost);
factory.setPort(5671);
factory.setVirtualHost(vhost);
factory.setUsername(username);
factory.setPassword(password);
TrustManagerFactory trust = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm());
trust.init((KeyStore) null);
SSLContext tls = SSLContext.getInstance("TLS");
tls.init(null, trust.getTrustManagers(), null);
factory.useSslProtocol(tls);
factory.enableHostnameVerification();
factory.setAutomaticRecoveryEnabled(true);
factory.setTopologyRecoveryEnabled(true);
Connection connection = connectWithRetry(factory, "orders-worker");
```

```java
static Connection connectWithRetry(ConnectionFactory factory, String name)
        throws IOException, TimeoutException, InterruptedException {
    long delayMs = 1000;
    for (int attempt = 1; ; attempt++) {
        try {
            return factory.newConnection(name);
        } catch (IOException | TimeoutException e) {
            if (attempt >= 10) {
                throw e;
            }
            Thread.sleep(delayMs);
            delayMs = Math.min(delayMs * 2, 30000);
        }
    }
}
```

#### 2.4 Spring AMQP and Spring Boot

- **Endpoint and TLS.** With Spring Boot auto-configuration, set `spring.rabbitmq.addresses` to `amqps://<fqdn>:5671`, in `application.properties` or `application.yml`. Keep a placeholder key such as `${RABBIT_ADDRESSES:...}` and change its value. The `amqps` scheme turns TLS on. Spring Boot then validates the certificate with the default trust store and verifies the hostname, because `spring.rabbitmq.ssl.validate-server-certificate` and `spring.rabbitmq.ssl.verify-hostname` default to true ([Spring Boot properties](https://docs.spring.io/spring-boot/appendix/application-properties/index.html)). Set both to true explicitly, so the diff shows the checks, and remove any `false` override. If the app sets `host` and `port` instead, set the FQDN, port 5671 and `spring.rabbitmq.ssl.enabled: true`.
- **Hand-built factories.** Prefer the auto-configured factory. A hand-built `CachingConnectionFactory` must not get an `amqps` URI on an amqp-client below 5.33.0, because that URI then trusts every certificate (2.3). Spring Boot 3.5.x manages amqp-client 5.25.0, 4.0.x 5.27.1 and 4.1.0 to 4.1.2 5.30.0; 4.1.3 and later manage 5.37.1 ([3.5.16](https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-dependencies/3.5.16/spring-boot-dependencies-3.5.16.pom), [4.0.10](https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-dependencies/4.0.10/spring-boot-dependencies-4.0.10.pom), [4.1.2](https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-dependencies/4.1.2/spring-boot-dependencies-4.1.2.pom), [4.1.3](https://repo1.maven.org/maven2/org/springframework/boot/spring-boot-dependencies/4.1.3/spring-boot-dependencies-4.1.3.pom) dependencies). Build such a factory from `RabbitConnectionFactoryBean` with `setUseSSL(true)`, which uses the default trust store with hostname verification.
- **Recovery.** Spring AMQP turns off the Java client's recovery and runs its own ([Spring AMQP connections](https://docs.spring.io/spring-amqp/reference/amqp/connections.html)). Keep it. Listener containers retry every 5 seconds by default. If the app does not retry failed sends, set `spring.rabbitmq.template.retry.enabled: true`.
- **Publishing.** Set `spring.rabbitmq.publisher-confirm-type: simple`, and wrap each send in `rabbitTemplate.invoke(ops -> { ops.convertAndSend(...); ops.waitForConfirmsOrDie(10000); return null; })`. If the app both listens and sends, add the `RabbitTemplateCustomizer` below, so sends use a separate connection. Its package is `org.springframework.boot.autoconfigure.amqp` in Spring Boot 3 and `org.springframework.boot.amqp.autoconfigure` in Spring Boot 4.
- **Channels, QoS and declares.** The default `SimpleMessageListenerContainer` consumes all queues of one listener on one channel per consumer, so a listener with more than 10 queues needs splitting (2.2). Remove `setGlobalQos(true)`. `spring.rabbitmq.listener.simple.prefetch` is per consumer and stays. `new Queue(name, false)` and `QueueBuilder.nonDurable(name)` without `exclusive()` declare transient non-exclusive queues, so change them as in 2.2. `AnonymousQueue` is exclusive and stays.

```yaml
spring:
  rabbitmq:
    addresses: ${RABBIT_ADDRESSES:amqps://CHANGE_ME_broker_endpoint:5671}
    ssl:
      validate-server-certificate: true
      verify-hostname: true
    publisher-confirm-type: simple
    template:
      retry:
        enabled: true
```

```java
@Bean
ConnectionNameStrategy connectionNameStrategy() {
    return connectionFactory -> "shop-notify";
}

@Bean
RabbitTemplateCustomizer separatePublisherConnection() {
    return template -> template.setUsePublisherConnection(true);
}
```

#### 2.5 Python pika

- **Recovery.** pika has no automatic recovery, and its README loop stops on `ConnectionClosedByBroker` ([pika](https://github.com/pika/pika#connection-recovery)). When a node shuts down, the broker closes its connections, for example with reply code 320 `CONNECTION_FORCED`, after which a client may retry ([AMQP 0-9-1 spec](https://github.com/rabbitmq/amqp-0.9.1-spec/blob/b8e975a762b8677263ebbbba1e70654b5263af81/xml/amqp0-9-1.xml#L184-L187)). So that loop exits. Reconnect on it too, with backoff, except on reply code 403 `ACCESS_REFUSED`, which retrying cannot fix. pika raises a failure during the TLS handshake as the underlying `ssl` or socket error, not as a pika exception. So also reconnect on `OSError`, except on `ssl.SSLCertVerificationError`, because a certificate or hostname failure does not fix itself. Keep the declares, QoS and consumers inside the loop, so they run after every reconnect.
- **TLS.** `pika.URLParameters("amqps://...")` builds a default TLS context that checks the certificate and the hostname. With `ConnectionParameters`, pass `ssl_options` as below. `ssl.create_default_context()` uses the operating system's trust store, or a bundle given with `cafile`. Remove `ssl.CERT_NONE` (also `cert_reqs=ssl.CERT_NONE` in an options dict), `check_hostname = False` and `ssl._create_unverified_context()`.
- **Heartbeat.** `heartbeat=0` turns heartbeats off, so set 30. `heartbeat=None` accepts the broker's value (2.1 item 8).
- **Declares and QoS.** `queue_declare(queue=name)` defaults to non-durable and non-exclusive, which 4.3 rejects, so set the flags as in 2.2. Remove `global_qos=True` from `basic_qos`.
- **Publishing.** Call `channel.confirm_delivery()` once. `basic_publish` then raises `pika.exceptions.NackError` when the broker does not confirm, or `UnroutableError` when `mandatory=True` and no queue takes the message. Both are channel errors, which the loop below treats as fatal, so catch them where the app publishes. In a consumer callback, reject the delivery with requeue (`basic_reject(delivery_tag=..., requeue=True)`, not `basic_nack`, as 2.3 says) instead of acknowledging it. If the app publishes and consumes on one connection, list that as an open item.

```python
def connection_parameters():
    context = ssl.create_default_context()
    return pika.ConnectionParameters(
        host=BROKER_HOST,
        port=5671,
        virtual_host=VHOST,
        credentials=CREDENTIALS,
        ssl_options=pika.SSLOptions(context, server_hostname=BROKER_HOST),
        heartbeat=30,
        client_properties={"connection_name": "telemetry-consumer"},
    )


def main():
    delay = 1
    while True:
        try:
            connection = pika.BlockingConnection(connection_parameters())
            delay = 1
            channel = connection.channel()
            channel.queue_declare(queue=QUEUE, durable=True)
            channel.basic_qos(prefetch_count=10)
            channel.basic_consume(queue=QUEUE, on_message_callback=on_message)
            channel.start_consuming()
        except pika.exceptions.ConnectionClosedByBroker as error:
            if error.reply_code == 403:
                raise
        except pika.exceptions.AMQPChannelError:
            break
        except pika.exceptions.AMQPConnectionError:
            pass
        except ssl.SSLCertVerificationError:
            raise
        except OSError:
            pass
        time.sleep(delay)
        delay = min(delay * 2, 30)
```

#### 2.6 Other AMQP 0-9-1 libraries (guidance only)

No sample app checks these. Apply 2.1 and 2.2 with these library settings.

| Library | TLS and hostname | Recovery and first connect | Heartbeat and QoS |
|---|---|---|---|
| .NET `RabbitMQ.Client` | Set `Ssl.Enabled = true` and `Ssl.ServerName` to the FQDN. Remove `Ssl.AcceptablePolicyErrors` and any `SslOption.CertificateValidationCallback` that accepts errors ([.NET TLS](https://www.rabbitmq.com/docs/4.3/ssl#dotnet-client)) | Set `AutomaticRecoveryEnabled = true` and `TopologyRecoveryEnabled = true` explicitly, and retry the first `CreateConnectionAsync` ([.NET recovery](https://www.rabbitmq.com/client-libraries/dotnet-api-guide#recovery)) | `RequestedHeartbeat` of 60 seconds or less; `global: false` in `BasicQosAsync` |
| Node.js `amqplib` | Use an `amqps://...:5671` URL. Node.js verifies the certificate and hostname by default, so remove `rejectUnauthorized: false`, `NODE_TLS_REJECT_UNAUTHORIZED=0`, a `checkServerIdentity` that returns `undefined`, and a `ca` that holds only the on-premises CA | 0.10.7 or later is required. From 1.1.0, `connectWithRecoveryPromise` reconnects, and 2.2.0 adds `initialMaxRetries` for the first connect; otherwise keep the app's reconnect loop ([amqplib changelog](https://github.com/amqp-node/amqplib/blob/v2.2.1/CHANGELOG.md)) | From 2.0.0, `heartbeat: 0` turns heartbeats off; `prefetch(n, false)` |
| Go `amqp091-go` | `amqp.DialConfig` with `TLSClientConfig: &tls.Config{ServerName: fqdn}`. Remove `InsecureSkipVerify: true`, and a `VerifyPeerCertificate` callback that stood in for verification | From v1.12.0, set `Config.Recovery` to a non-nil `*amqp.Recovery` (topology recovery from v1.13.0), or keep the app's `NotifyClose` loop. Retry the first dial ([amqp091-go changelog](https://github.com/rabbitmq/amqp091-go/blob/v1.16.0/CHANGELOG.md)) | `Config.Heartbeat` (10 seconds by default); `Qos(n, 0, false)` |
| Python Celery | Apply 2.1 to `broker_url` and `broker_use_ssl` | Follow the AWS [Celery guidance](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html): Celery 5.5 or later with quorum queues and `confirm_publish` | As in 2.1 |

#### 2.7 AMQP 1.0 applications

2.1 applies, with these differences.

- RabbitMQ requires SASL for AMQP 1.0 ([AMQP 1.0](https://www.rabbitmq.com/docs/4.3/amqp)). Use PLAIN with the app's user, or the access token if plan chose OAuth 2.0.
- Use address v2: `/queues/:queue` and `/exchanges/:exchange/:routing-key`, percent-encoded. Address v1 forms (`/exchange/...`, `/topic/...`, `/amq/queue/...`, `/queue/...`) are denied on 4.3 ([addresses](https://www.rabbitmq.com/docs/4.3/amqp#addresses)). With v2 addresses, the app declares its own queues and bindings.
- Since 4.2, a sender that omits the header section sends non-durable messages. The RabbitMQ AMQP 1.0 clients send durable messages by default ([4.2.0 release notes](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/release-notes/4.2.0.md)). With other clients, set `durable=true` on messages that must survive a restart.
- A non-default vhost goes in the open frame hostname as `vhost:<name>` ([AMQP 1.0](https://www.rabbitmq.com/docs/4.3/amqp)). The RabbitMQ clients set it from the URI path or the vhost setting.
- AMQP 1.0 uses an idle timeout instead of AMQP 0-9-1 heartbeats. Keep it at 60 seconds or less. The Java client defaults to 60 seconds.
- A `rejected` outcome is the AMQP 1.0 form of a nack, for example from a queue at its length limit ([outcomes](https://www.rabbitmq.com/docs/4.3/amqp#outcomes)). Handle it as in 2.1 item 9.
- The RabbitMQ AMQP 1.0 clients recover connections and topology by default ([AMQP 1.0 clients](https://www.rabbitmq.com/client-libraries/amqp-client-libraries)). Retry the first connect yourself.

**Java (`com.rabbitmq.client:amqp-client` 1.x).** Build `tls` as in 2.3, and wrap `builder.build()` in a retry helper that catches `AmqpException`. Hostname verification is on by default, and `trustEverything()` turns verification off, so remove it. If the app sets the endpoint on the environment (`new AmqpEnvironmentBuilder().connectionSettings()`), make the same changes there: one `.uri("amqps://<fqdn>:5671")` instead of `.uris(...)`, then `.tls().sslContext(tls).hostnameVerification(true).connection()` before `.environmentBuilder()`.

```java
Environment environment = new AmqpEnvironmentBuilder().build();
ConnectionBuilder builder = environment.connectionBuilder()
        .host(brokerHost)
        .port(5671)
        .virtualHost(vhost)
        .username(username)
        .password(password)
        .name("orders-amqp10")
        .tls().sslContext(tls).hostnameVerification(true).connection()
        .recovery().activated(true).topology(true).connectionBuilder();
Connection connection = connectWithRetry(builder);
```

**Python (`rabbitmq-amqp-python-client`, Python 3.10 or later).** With `ssl_context`, the client verifies the certificate against `ca_cert` and the peer name against the host ([client source](https://github.com/rabbitmq/rabbitmq-amqp-python-client/blob/v1.0.1/rabbitmq_amqp_python_client/connection.py#L276-L278)). Pass a CA bundle that holds the Amazon roots, such as the operating system bundle. Pass the user and password explicitly, because `AmqpUri` defaults to `guest` ([client source](https://github.com/rabbitmq/rabbitmq-amqp-python-client/blob/v1.0.1/rabbitmq_amqp_python_client/entities.py#L566)). Recovery retries 5 times by default, doubling from 5 seconds, so raise `MaxReconnectAttempts` to ride out a longer outage ([client source](https://github.com/rabbitmq/rabbitmq-amqp-python-client/blob/v1.0.1/rabbitmq_amqp_python_client/entities.py#L550-L551)). Retry `dial()` for the first connect.

```python
environment = Environment(
    amqp_uri=AmqpUri(schema="amqps", host=BROKER_HOST, port=5671, user=USER, password=PASSWORD, vhost=VHOST),
    ssl_context=PosixSslConfigurationContext(ca_cert=CA_BUNDLE),
    recovery_configuration=RecoveryConfiguration(active_recovery=True, MaxReconnectAttempts=20),
)
connection = environment.connection()
connection.dial()
```

#### 2.8 JMS apps on the RabbitMQ JMS client

Change the URI to `amqps://<fqdn>:5671`, in `RMQConnectionFactory.setUri` or in the resource file that feeds it. Then check the build. The JMS client runs on the Java client, and below amqp-client 5.33.0 an `amqps` URI trusts every certificate (2.3). Read which amqp-client version the build resolves from the build or lock files, or ask the user to run `mvn dependency:tree -Dincludes=com.rabbitmq:amqp-client` (do not run it yourself), because a direct `amqp-client` dependency in the app's pom wins over the version rabbitmq-jms brings. If it resolves an older one, or the app's rabbitmq-jms is older than 1.10.0 (the first version with the post-processor), raise rabbitmq-jms in the same diff, to 2.14.0 or later for `javax.jms` or 3.7.0 or later for `jakarta.jms`, which bring amqp-client 5.33.0 or later ([rabbitmq-jms 2.14.0 POM](https://repo1.maven.org/maven2/com/rabbitmq/jms/rabbitmq-jms/2.14.0/rabbitmq-jms-2.14.0.pom), [rabbitmq-jms 3.7.0 POM](https://repo1.maven.org/maven2/com/rabbitmq/jms/rabbitmq-jms/3.7.0/rabbitmq-jms-3.7.0.pom); [migrate-clients.md](migrate-clients.md) step 1), raise or remove a direct `amqp-client` pin below 5.33.0, and say why. [client-quirks.md](client-quirks.md) lists the JMS client settings to keep. On every factory
built in code, also set the recipe's two TLS lines ([migrate-clients.md](migrate-clients.md)
step 2: `useDefaultSslContext(true)` and the post-processor that enables hostname verification),
so TLS verifies the broker on any amqp-client version: raising rabbitmq-jms does not raise an
amqp-client version that Spring Boot manages. Set the
deserialization allowlist on every factory as [migrate-clients.md](migrate-clients.md) step 5
says. Use the entries this application needs (its own packages and the JDK or library packages its `ObjectMessage` payloads use, not other co-hosted applications' packages), from an explicit `setTrustedPackages` list or a `com.rabbitmq.jms.TrustedPackagesPrefixes`
value, as the list for `setTrustedPackages`, adding `com.rabbitmq.jms` and `java.lang` if it lacks them, `java.util` as step 5 says, and
dropping any empty entry; a list that is just `*`, or holds nothing but empty entries, trusts every package, so treat it as no list. With no
list, write the base entries, plus `java.util` as step 5 says, plus the app's `ObjectMessage` packages. On a shared server this does not narrow a JNDI `-D` flag, which holds every application's packages (step 5). A JNDI factory
(`RMQObjectFactory`) meets the JNDI part of the TLS rule in [client-quirks.md](client-quirks.md)
(Connection layer), because the amqp-client it loads at run time can be the application server's
own jar, not the one the build resolves; one that does not is an open item that blocks cutover.

This recipe never touches message bodies and headers, exchange, queue and routing key names, message processing, transactions or business logic. It changes acknowledgement code only to acknowledge after a publish confirm.

### 3. Gate 3: approve the diff

As in migrate-clients.md section 3: approve per application, never several applications with one yes, and record each approval as its own `Gate 3: <application>` entry in `decisions.md`.

### 4. Apply and check

Apply the approved diff exactly. Then check with search tools only, and report each check as passed or failed:

- No source node hostname or IP address, no `:5672` and no `amqp://` remains in code or resource files. Search for each node name that `read_rabbitmq_conf.py` prints for the source `rabbitmq.conf`, such as `cluster_formation.classic_config.nodes.*`, and in the app's old configuration.
- Every endpoint is the broker FQDN for the app's IP type from `decisions.md`, or `CHANGE_ME_broker_endpoint`, on port 5671.
- TLS is on, and nothing that 2.1 items 3 to 5 remove is left. Search for `TrustEverythingTrustManager`, `useTlsWithNoVerification`, `trustEverything(`, `X509TrustManager`, `HostnameVerifier`, `setSkipServerCertificateValidation(true)`, `validate-server-certificate: false`, `verify-hostname: false`, `CERT_NONE`, `cert_reqs`, `check_hostname = False`, `_create_unverified_context`, `InsecureSkipVerify`, `VerifyPeerCertificate`, `rejectUnauthorized`, `NODE_TLS_REJECT_UNAUTHORIZED`, `checkServerIdentity`, `AcceptablePolicyErrors`, `CertificateValidationCallback`, `ServerCertificateValidationCallback` and `TLSv1.3`, in code, resource files and the files that set the app's environment (`Dockerfile`, `.env` files, deployment manifests, launch scripts), and read each hit. These forms turn verification off (trust-all), each with its verified-TLS fix:
  - Java: the forms 2.3 to 2.8 remove. Fix: an explicit TLS context from a trust store with `enableHostnameVerification()` (2.3), Spring Boot auto-configuration (2.4), or the two TLS lines of 2.8.
  - Node.js: `NODE_TLS_REJECT_UNAUTHORIZED=0`, which turns verification off for every TLS connection in the process; `rejectUnauthorized: false`; a `checkServerIdentity` override that returns `undefined` (without calling `tls.checkServerIdentity`), which accepts any hostname. Fix: remove all three, so Node.js checks the certificate and the `servername` by default.
  - Python: `ssl.CERT_NONE`, also as `cert_reqs=ssl.CERT_NONE` in the options dict of pika 0.x (passed to `wrap_socket`) or of kombu and Celery (passed to py-amqp); `check_hostname = False`; `ssl._create_unverified_context()`. `cert_reqs=ssl.CERT_OPTIONAL` is not trust-all: on a client socket it means the same as `CERT_REQUIRED`. Fix: a context that checks both the certificate and the hostname, `ctx = ssl.create_default_context(cafile=...)` (without `cafile` it loads the system store), which sets `check_hostname = True` and `verify_mode = ssl.CERT_REQUIRED`; keep both. Pass it the way the library takes it: in pika 1.x, `SSLOptions(ctx, server_hostname=fqdn)`. kombu and Celery (the default py-amqp transport for `amqps://`) take a dict, not a context: py-amqp silently ignores an `SSLContext` passed as `ssl` / `broker_use_ssl`, and then checks the chain but not the hostname. The fix there is the dict `{'cert_reqs': ssl.CERT_REQUIRED, 'ca_certs': '<CA bundle path>', 'server_hostname': fqdn}`: with `server_hostname` set, py-amqp turns on `check_hostname` and sends the FQDN as SNI (without `ca_certs` it loads the system store). Without `server_hostname` the dict checks the chain but not the name, so that is the item to fix. pika 0.x is different: it passes its dict to `ssl.wrap_socket`, which takes no server hostname and never turns on `check_hostname` (and is gone from Python 3.12), so pika 0.x cannot verify the hostname. The fix is to upgrade it (pika 1.x with `SSLOptions`), and until then it is an open item that blocks cutover.
  - Go: `InsecureSkipVerify: true`. A `VerifyPeerCertificate` callback runs after the normal verification and replaces it only when `InsecureSkipVerify` is also set, so read each hit and count it as trust-all only beside `InsecureSkipVerify`. Fix: remove `InsecureSkipVerify` (and a callback that stood in for verification) and set `tls.Config{ServerName: fqdn}`.
  - .NET `RabbitMQ.Client`: an `SslOption.CertificateValidationCallback` (a `RemoteCertificateValidationCallback`) that returns `true` or ignores its `SslPolicyErrors`, and an `AcceptablePolicyErrors` other than `SslPolicyErrors.None`. Fix: remove both and set `Ssl.Enabled = true` and `Ssl.ServerName` to the FQDN, so the default validation checks the chain and the name. `ServicePointManager.ServerCertificateValidationCallback` does not affect RabbitMQ.Client's own TLS stream; one that returns `true` turns verification off for `HttpWebRequest` calls (and, on .NET Framework, `HttpClient`), such as management API scripts against the broker, so remove it there too.
  - Any language: a trust-all hit is an open item that blocks cutover: it must be fixed before cutover, in an approved diff, and this search re-run until it finds none.
- Hostname verification is on: `enableHostnameVerification()` in Java amqp-client code, `server_hostname=` in pika code, no Spring override, and the AMQP 1.0 client defaults.
- A Java app builds an explicit TLS context (2.3, 2.7) or uses Spring Boot auto-configuration (2.4). Otherwise its build file pins amqp-client 5.33.0 or later, directly or through rabbitmq-jms (2.8). If the version comes from a parent or BOM, report it as not verified.
- Automatic recovery is not turned off, and the first connect is retried.
- A JMS app (2.8) sets `setTrustedPackages` on every factory, as [migrate-clients.md](migrate-clients.md) section 4 checks; every factory built in code sets the two TLS lines; and each JNDI factory meets the JNDI part of the [client-quirks.md](client-quirks.md) TLS rule. A factory that does not, or an application whose factories the searches do not find, is an open item that blocks cutover.
- No `global=true` QoS, no transient non-exclusive declare, and no `x-queue-mode`, `x-queue-version` or `x-queue-master-locator` argument remains. Each declare matches `definitions.json`.
- No heartbeat of 0 in pika or amqplib 2.x, and no heartbeat above 60 seconds, remains.
- Every publishing channel turns on publisher confirms.
- No `guest` user and no new secret appears in code or committed files.
- Business-logic files are byte-for-byte unchanged except the approved hunks.

Do not compile or run the application unless the user asks. Compiling is the user's step, and testing happens in validate. Before the first run, the user can check the route, the trust chain and the hostname from the client host:

```bash
openssl s_client -connect "$BROKER_HOST:5671" -servername "$BROKER_HOST" -verify_hostname "$BROKER_HOST" -verify_return_error < /dev/null
```

The output must show `Verify return code: 0 (ok)` and TLSv1.2. This uses the host's OpenSSL trust store, not the app's.

Offer a throwaway smoke test for the user to run, in the app's language and with the app's own connection code, shown, approved and written as [migrate-clients.md](migrate-clients.md) section 4 says for the smoke-test class (test sources here: for example `src/test/java/` or `tests/`). Plan adds a durable quorum queue `migration.smoketest` and a `migration.smoketest` direct exchange bound to it to `definitions.json`, and gives one app user configure, write and read on them. Run the test as that user (with OAuth 2.0 only, as the client that holds the `migration.smoketest` scopes):

1. Connect with the app's settings and the connection name `migration-smoketest`.
2. Turn on publisher confirms. Publish one persistent message with a unique message ID to `migration.smoketest`, and wait for the confirm. With AMQP 0-9-1, publish to the `migration.smoketest` exchange with the routing key `migration.smoketest` and the mandatory flag; with AMQP 1.0, use the address `/exchanges/migration.smoketest/migration.smoketest`. A returned message, a refused link or a `released` outcome means the queue is missing: stop and report it, and never create the queue as the administrator.
3. Read with manual acknowledgement only (`basic.get` without auto-ack, or a receiver that settles each message itself). Acknowledge only the message with that ID. If the first message is not its own, stop without acknowledging it, and report it.
4. Close the connection, and print PASS, or FAIL with the error.

### 5. Summary per application

The nine parts of migrate-clients.md section 5, in that order:

- files changed (before and after);
- what stayed identical;
- removed constructs, such as node lists, plaintext ports, trust-all or no-hostname code, global QoS, transient declares and rejected arguments, each with why and its impact;
- the client library version and why;
- settings added and why: TLS context, hostname check, recovery and first-connect retry, heartbeat, publisher confirms, connection name;
- checks passed;
- what was not verified: compile, behavior and the trust stores on the user's hosts;
- open items the user owns, such as what to do with a nacked message, connection reuse, and separate publishing connections that needed more than a connection-layer change;
- follow-ups: the Amazon roots in custom trust stores on each host; the real endpoint and credentials; a security group rule for 5671 from the client range; DNS and the VPN or Direct Connect route; the validate test plan with a broker reboot; redeploying with the FQDN at cutover.

### 6. Pitfalls

- **406 PRECONDITION_FAILED on a declare** means the declare differs from the imported queue. Fix the declare to match `definitions.json`. Change `definitions.json` only if the user reverses a Gate 1 choice in plan.
- **A silent trust-all.** amqp-client below 5.33.0 with only an `amqps` URI or `useSslProtocol()` connects without checking the certificate or the hostname, and nothing reports it. Hand-built Spring factories inherit this.
- **Certificate errors after a passing openssl check** mean the app uses another trust store, often one that `javax.net.ssl.trustStore` or a bundled CA file names.
- **A hostname mismatch** means the app connects through an IP address or a DNS alias. Use the FQDN.
- **`NOT_ALLOWED` on `basic.consume`** means more than 10 consumers on one channel.
- **`PRECONDITION_FAILED` with "message size"** means a message above `max_message_size` (512 KiB by default, configurable up to 128 MiB). Raise `max_message_size` in `configuration.conf` in plan for messages up to 1 MB; above 1 MB offer a claim check first ([performance best practices](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/best-practices-performance.html)).
- **Lost messages in exclusive queues** after a node restart are expected. Move data that matters to durable queues.

## Validate (stage 5)

Follow [validate.md](validate.md). For this source, "behaves the same" means the same as on the source RabbitMQ cluster, except the differences the user accepted at Gate 1. The parts below change.

### Artifact checks

- `python3 -I scripts/validate_definitions.py --source rabbitmq <dir>/definitions.json` exits 0. A binding-end WARN (a non-built-in `amq.*` end included) does not stop exit 0: re-check that each one is resolved, with its answer in `decisions.md` ([config-surfaces.md](config-surfaces.md) section 4, Binding ends). A converted file keeps each queue's declared arguments, including `x-queue-type`, by design, so this mode prints one INFO line for those queues instead of a WARN per queue. The first-declare test in the test plan shows whether each app's own declare matches. Still show every WARN and say what it means.
- Arguments that `definitions-changes.json` lists as removed must also be gone from the app declares. The migrate-clients recipe removes them.
- For each migrated application, repeat the search-only checks of the migrate-clients section of this file. At least: the endpoint is the one for the app's IP type from `decisions.md` ([provision.md](provision.md) step 6), on `amqps` port 5671, with no node list; TLS verification is on, with no CN-only match, no pinning and no disabled check: the section 4 TLS search, with every language's forms, finds no trust-all hit, and a hit blocks cutover; automatic recovery is on and the first connect is retried; heartbeats are on; no channel sets global QoS; no declare carries `x-queue-mode`, `x-queue-version` or `x-queue-master-locator`; no declare makes a transient queue that is not exclusive; each Java app builds an explicit TLS context or uses Spring Boot auto-configuration, or resolves amqp-client 5.33.0 or later, because older versions trust every certificate on an `amqps` URI.
- Every blocker in `migration-report.md` has its own `Blocker decision: <item>` entry in `decisions.md` (SKILL.md rule 9).

### Broker read-back

Run it only after provision, with the user's go-ahead, from a host that reaches the console on 443. Use the provision credentials: the admin password from Secrets Manager, passed to curl on standard input, never on a command line.

```bash
CONSOLE="$(aws mq describe-broker --broker-id <b-id> --region <R> --query 'BrokerInstances[0].ConsoleURL' --output text)"
amq_auth() { local p; p="$(aws secretsmanager get-secret-value --secret-id '<secret>' \
  --region <R> --query SecretString --output text)" || p=
  case "$p" in ""|*[[:cntrl:]]*) echo "amq_auth: no password read from the secret, or it holds a newline or another control character: stop" >&2
    printf '%s\n' 'proto = "=file"' amq-auth-refused; return 1 ;; esac
  p="${p//\\/\\\\}"; printf 'user = "<admin-user>:%s"\n' "${p//\"/\\\"}"; }
amq_auth | curl -sS --fail -K - "$CONSOLE/api/vhosts"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/queues"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/exchanges"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/bindings"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/policies"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/permissions"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/topic-permissions"
amq_auth | curl -sS --fail -K - "$CONSOLE/api/users" | python3 -I -c 'import json,sys; print(json.dumps([{"name": u["name"], "tags": u.get("tags")} for u in json.load(sys.stdin)]))'
```

The user list holds password hashes, so read it only through that filter, and never print, log or save the raw response.

- **Counts per object type.** For vhosts, users, permissions, topic permissions, exchanges, queues, bindings and policies, report three numbers: the export count from migration-report.md section 10 (run the assess count command on the export only when section 10 lacks that count; the skill keeps no copy of the export), the `definitions.json` count from the assess count command run on that file, and the count read back. Every difference between the export and `definitions.json` needs a line in the report section 10 reconciliation. Compare `definitions.json` with the read-back object by object, as provision.md step 6 does. Each object in `definitions.json` must be on the broker with the same properties. A missing or different object is a failure. An object that is on the broker only is also a failure, unless RabbitMQ or Amazon MQ created it. Leave those objects out of the read-back count, list them once as created by RabbitMQ or Amazon MQ, and name every failure. Only these objects count as created by RabbitMQ or Amazon MQ, and an export never holds them:
  - in every vhost, the default exchange, whose name is `""`, and every exchange whose name starts with `amq.` ([exchanges](https://www.rabbitmq.com/docs/4.3/exchanges));
  - every binding whose `source` is `""`, because the default exchange binds each queue under the queue's own name ([exchanges](https://www.rabbitmq.com/docs/4.3/exchanges));
  - exclusive queues, which belong to a connected client;
  - the vhost `/`, if `definitions.json` has no `/`;
  - the CreateBroker admin user (none with OAuth 2.0 only) and the `monitoring-AWS-OWNED-DO-NOT-DELETE` user that Amazon MQ for RabbitMQ creates for its own monitoring ([LDAP](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/ldap-for-amq-for-rabbitmq.html)), with any permissions and topic permissions they have;
  - on `/` only, the policies whose names start with `AWS-DEFAULT` ([broker defaults](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-defaults.html)).
- **Per queue.** `type`, `durable` and `arguments` match `definitions.json`. `policy` names the policy the plan intended. `effective_policy_definition` holds that policy merged with any operator policy, and is `{}` when no policy applies ([RabbitMQ 4.3.0 release notes](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/release-notes/4.3.0.md)). On `/`, a queue that no customer policy matches shows an AWS-DEFAULT policy.
- **Quorum members.** Every quorum queue lists 3 nodes in `members`, including queues that had a larger group size on the source. Report the count, not the node names.
- **Vhost default queue type.** Each vhost's default queue type (`default_queue_type`, or `metadata.default_queue_type`) is quorum or not set. A vhost that reads classic was changed by the import. Report it as a failure. Validate changes nothing on the broker: fixing it is a broker write, so hand it back to provision, where it is named with its impact and gets its own yes.
- **Users.** Compare names and tags only. Never delete `monitoring-AWS-OWNED-DO-NOT-DELETE`, and never import `guest`.

Report each check as pass, fail or "not checked", as validate.md section 1 does.

### test-plan.md

Keep the same 5 parts per application, in the same order. The baseline is the source RabbitMQ cluster. Tests run on the test broker the user chose (validate.md section 2), never against the production source. The migrate-clients smoke test runs there too, and it is not part of test-plan.md.

1. **What to run.** The validate.md list, read for AMQP clients, plus these lines:
   - First declare: start each app against the test broker and confirm that no queue or exchange declare fails with `406 PRECONDITION_FAILED`. A failure means that app's declare must change in migrate-clients, not the definitions.
   - Poison message: make each app's own consumer fail on one test message through its real error path, and record how its client returns the message. `basic.reject` with `requeue=true`, or the AMQP 1.0 `modified` outcome with `delivery-failed=true` and `undeliverable-here=false`, counts toward the delivery limit. On 4.3, `basic.nack` and the AMQP 1.0 `released` outcome return the message without counting a failed delivery, so it never reaches the limit and keeps coming back ([nack](https://www.rabbitmq.com/docs/4.3/nack#reject-vs-nack), [quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues)). The `rejected` outcome dead-letters or drops the message at once, so it does not test the limit either ([rabbit_amqp_session.erl](https://github.com/rabbitmq/rabbitmq-server/blob/v4.3.6/deps/rabbit/src/rabbit_amqp_session.erl#L2129-L2159)). Stop after the delivery limit plus 2 deliveries. A message still in the queue then is a fail: the app must bound its retries itself or return the message with a counted outcome. Confirm it reaches the dead-letter queue the plan set, or is dropped where Gate 1 chose no dead-letter exchange. A quorum queue drops a message after 20 deliveries when no dead-letter exchange is set ([quorum queues](https://www.rabbitmq.com/docs/4.3/quorum-queues)). A classic queue has no delivery limit, so on a classic queue confirm what the app does with a message it keeps rejecting.
   - Message loss on send: with the producer's real publish mode, fill a queue that has a length limit until it reaches the limit. Without publisher confirms the producer sees nothing; with confirms it gets a nack.
   - Limit errors: apps and infrastructure code handle each one. A connection, channel or consumer over its limit gets `NOT_ALLOWED`. A message above `max_message_size` gets `PRECONDITION_FAILED`. Queue, exchange and vhost creation can be refused ([maximum limits](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-resource-hard-limit.html)).
   - Prefetch sweep: run each consumer at the source's prefetch, at half of it and at double it. Keep the per-consumer value that meets the latency and throughput targets.
   - Behaviors the sources disagree on, confirmed on the pre-production broker before cutover, or on the new broker when it is the test broker: an app that still sets global QoS (`basic.qos` with global set to true); a declare that carries `x-queue-mode`; priority messages on the queues moved from classic priority queues to quorum, which no longer carry `x-max-priority`, including whether low priorities still get delivered under load; and `consumer_timeout` on classic queues, which 4.3 enforces on quorum queues only.
   - Leader spread: after the reboot test, read `leader` for the quorum queues (`GET /api/queues`) and note whether the leaders sit on all 3 nodes. Whether Amazon MQ for RabbitMQ rebalances them, or accepts `POST /api/rebalance/queues`, is not confirmed, so do not plan on either.
   - Classic queues kept classic: during the reboot test, confirm the app copes while a classic queue's node restarts, because the queue is not replicated.
   - On-premises path: connect from an on-premises client host over the VPN or Direct Connect path, using the endpoint name, never an IP address.
2. **At what scale.** The source's peak figures from `plan-inputs.json`, with headroom. For the before-and-after run, run the same load against the source's pre-production cluster first, then against the test broker.
3. **What counts as a pass.** The validate.md criteria, plus a clean source at the go or no-go decision: `rabbitmq-diagnostics check_alarms` on a source node reports no memory or disk alarm anywhere in the cluster, and no source queue grows without consumers ([rabbitmq-diagnostics](https://www.rabbitmq.com/docs/4.3/man/rabbitmq-diagnostics.8)).
4. **What to watch.** The validate.md metric list, plus this line:
   - Monitoring for this source: Amazon MQ for RabbitMQ creates no alarms, so the user rebuilds dashboards and alarms before the first message moves. Broker-level CloudWatch metrics sum the 3 nodes, so alarm on memory and disk per node with the `Node` dimension. Use those node metrics or the per-node Prometheus ports for node checks, because a node-local check through the endpoint reaches whichever node the load balancer picks. Per-queue metrics are not in CloudWatch on 4.x: scrape Prometheus `/metrics/detailed` over HTTPS with broker credentials on ports 16001 to 16003, one port per node, every 60 seconds or slower, or poll the management API at 1 minute or slower; `/metrics/per-object` is not supported. `PublishRate`, `ConfirmRate` and `AckRate` count AMQP 0-9-1 only, so take AMQP 1.0 rates from Prometheus. Logs go to CloudWatch Logs with no JSON format, so log parsers that expect JSON must change ([RabbitMQ metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-logging-monitoring.html), [Prometheus metrics](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-prometheus-metrics.html), [version management](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-version-management.html)). [monitoring.md](monitoring.md) answers alarm questions when the user asks.
5. **Accepted differences to observe.** Copy each from the report, with how to confirm it.

### Hand over

Hand over as validate.md section 3 says. When the user reports results, append one `Test plan: <application>` entry per application to `decisions.md`: `Outcome: passed` only when every test for that application passed on the test broker, otherwise `Outcome: not passed: <what failed or was not run>`. Cutover checks these entries first.

## Cutover (stage 6)

Follow [cutover.md](cutover.md) with the source cluster as the old broker. The parts below change.

### Choose the strategy first

Check the `Test plan` records first, as cutover.md says. Then open the reply with all four points below, whatever the records show, and give the record result after them. Put them in the final message that asks for Gate 4 (saying them only in an earlier message of the turn does not count), and also when the user asks for a bridge, for no downtime or for you to run the cutover. A missing or not passed record decides which applications get placeholder steps. It never takes these points out of the reply. Give each point on its own line, with its links written out. Then ask for Gate 4: the user approves the drain-only runbook with one explicit yes before it is used. If the runbook is not written yet, write it first, as cutover.md says, and offer to record any test plan result that is not recorded yet.

- This skill writes a drain-only runbook. Migrated consumers start on Amazon MQ beside the source consumers, producers move, the source drains, then the source consumers stop (cutover.md section 1). A consumer whose old and migrated builds must never consume at once (an exclusive consumer of a shared, named queue, single active consumer, singleton, message groups or strict ordering) keeps the drain-first order: its producers stop, the source drains, its source build stops, its migrated build starts, and once it consumes, the producers restart on Amazon MQ. The consumer of its own exclusive or server-named queue is not one (Sequence below). Each application's migrated build is deployed once. Call the result minimal downtime, never zero downtime.
- Blue/green with a shovel or federation link, which moves queued messages from the source to Amazon MQ, is a documented option. The user designs, builds and runs it. Point to the [Amazon MQ migration guide](https://docs.aws.amazon.com/amazon-mq/latest/migration-guide/rabbitmq-migration-guide.html) and the RabbitMQ pages on [blue-green deployment](https://www.rabbitmq.com/docs/4.3/blue-green-upgrade), [shovel](https://www.rabbitmq.com/docs/4.3/shovel) and [federation](https://www.rabbitmq.com/docs/4.3/federation). Say that the migration guide was written for RabbitMQ 3 classic mirrored queues, which RabbitMQ 4 removed, so only its message-movement part applies. Such a link needs its own network path into the source network, its own TLS trust and its own clean-up ([plugins](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/rabbitmq-basic-elements-plugins.html), [private networking](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/private-networking.html)).
- Rollback, by phase (cutover.md section 2). Before producers move, the migrated consumers stop. After they move, producers go back to the source and the migrated consumers drain Amazon MQ before they stop. After the source consumers stop, they restart on the source first, then producers go back and Amazon MQ drains. A drain-first consumer's producers stop first and go back last.
- The skill never generates, configures or runs a shovel or federation link, and never runs the cutover. The config-surfaces.md rule that lets shovel or federation join RabbitMQ brokers does not make one part of this runbook. `cutover-runbook.md` stays drain only.

### Preconditions block

Put a "Preconditions" block at the top of `cutover-runbook.md`, before the first group. Write the runbook first, then ask: never stop to ask about a precondition before the file exists. Mark each line the user has not confirmed as open, and ask the user to confirm the open lines in the Gate 4 message. An application without a recorded pass gets placeholder steps, marked not to run until its test plan passes, as cutover.md says.

- For each application in the cutover, the latest `Test plan: <application>` entry in `decisions.md` has `Outcome: passed` (validate section 3), or a line in which the user reports that the test plan passed names it or no application.
- Every blocker has its `Blocker decision: <item>` entry, and no app user still has a `CHANGE_ME` password.
- If the tests ran on the new broker, what they left behind is removed and its topology matches `definitions.json` again (validate.md section 2).
- The network path works: VPN, Direct Connect, peering or a transit gateway reaches the broker VPC; on-premises client hosts resolve the endpoint name; the security group allows 5671 and 443 from every client range.
- Client trust stores hold the Amazon trust chain.
- No JMS app has an open item that blocks cutover, and no AMQP app has one from Migrate clients section 4 ([cutover.md](cutover.md), Before you start).
- No migrated app has a trust-all TLS hit: re-run the section 4 TLS search, in every language, for each app before you write the runbook. A hit is an unmet prerequisite, and that app's steps are marked not to run until the fix is in an approved diff and the search finds none.
- Dashboards and alarms are rebuilt, as the test plan's "What to watch" says.
- The user's own actions from report section 12, each confirmed or accepted, as the plan section of this file lists them: runbooks without host access, scheduled definitions exports, retired node scaling and replica management, a disaster recovery design, an audit trail if compliance needs one, the 99.9% SLA, infrastructure code on the Amazon MQ resources with only the bootstrap admin in it, and planned engine upgrades.

### Sequence

The cutover.md sequence applies. For this source, also check each of these:

- **Drain-first consumers.** On this source, they also include the consumer of each queue with `x-single-active-consumer` in its `arguments` in the export, and each app that calls `basic.consume` with `exclusive` set on a shared, named queue (from its code or its Assess answers).
- **Exclusive and server-named queues.** They are not in `definitions.json`, and they exist on Amazon MQ only once their consumer connects. A message that an exchange routes before then has no queue: it is dropped, or returned to a publisher that sets mandatory. Each instance has its own such queue, so its consumer is not drain-first, `exclusive` on `basic.consume` or not: cutover.md step 1 starts it before its producers move, which avoids that loss. The source copy and its messages go when its consumer disconnects, so include it in the drain check and stop that consumer only at 0 and 0.
- **Request/reply.** Repliers start with the consumers and requesters move with the producers, as cutover.md says. This covers Direct Reply-to (`amq.rabbitmq.reply-to`), whose replies reach the requester only on the broker the requester uses.
- **The source's own shovels and federation links.** Handle each one that moves messages into or out of a group's queues and exchanges by its direction ([dynamic shovels](https://www.rabbitmq.com/docs/4.3/shovel-dynamic), [federation](https://www.rabbitmq.com/docs/4.3/federation)). A link that feeds the group, such as a shovel whose destination is the group's queue or exchange, or a federated queue or exchange of the group that pulls from an upstream, is one of the group's producers. Before a group's drain check, the user stops each one that feeds it, at the producer switch, or it keeps refilling a drained queue, and recreates it on Amazon MQ when the other producers of the queue or exchange it feeds start there, pointing at the Amazon MQ queue or exchange. A link that takes messages out of a group's queue, such as a shovel whose source is that queue, is one of the group's consumers: it stays until the drain check passes, or the messages left in the queue never reach their downstream and the drain never reaches 0. The user recreates it on Amazon MQ with the group's migrated consumers, before the producer switch, and stops the source one once the drain check passes. Recreate both as plan recorded, within the Amazon MQ for RabbitMQ limits of Gate 1 item 5.
- **Delayed messages.** If the source still holds messages in a delayed message exchange, they stay there until their delay ends, then route to source queues. Keep the source consumers until the longest remaining delay has passed, then run the drain check again.

### cutover-runbook.md per group

Write the steps of cutover.md section 2 per application group, in its order. On this source, read each Amazon MQ queue as the cutover.md silent-loss watch says (URL-encode the vhost and the queue name), as the bootstrap admin of the Broker read-back in stage 5 (`amq_auth | curl -K -`; with OAuth 2.0 only, `amq_token | curl -K -`, provision.md step 6). The steps change as follows:

- **Endpoint.** Every migrated build uses the AMQPS endpoint for its IP type from `decisions.md` ([provision.md](provision.md) step 6). Never switch through a DNS alias or CNAME. Amazon MQ for RabbitMQ offers no custom hostname, and clients check the certificate against the broker's own name, so an alias fails the hostname check. A rebuilt broker gets a new name, so a switch is always a configuration change in each app ([TLS certificate verification](https://docs.aws.amazon.com/amazon-mq/latest/developer-guide/verify-broker-certificate-rabbitmq.html)).
- **Drain check.** The user runs it on a source node, for each vhost (`rabbitmqctl list_vhosts name` lists them): `rabbitmqctl list_queues -p '<vhost>' name messages_ready messages_unacknowledged`. Every moved queue shows 0 and 0, and stays at 0 for the time the group agreed. This replaces the ActiveMQ `QueueSize` check. An unacknowledged message returns to its queue when the consumer's channel closes, so keep the source consumers until both counts are 0 ([rabbitmqctl](https://www.rabbitmq.com/docs/4.3/man/rabbitmqctl.8)).
- **Success check.** As cutover.md section 2 says, polling apps included, with `GET /api/queues/<vhost>/<queue>` on Amazon MQ, read as in the paragraph above. Then reconcile each moved queue: the messages producers published during the group's window (confirmed, where publishers use confirms) equal the messages consumers processed on the source after the producer switch, plus those processed on Amazon MQ, plus any dead-lettered on either side. Take the counts from the apps' own counters or logs, the same ones the test plan's before-and-after run used, and name them in the runbook. A gap that does not close is a rollback trigger.
- **Rollback.** The rollback table of cutover.md section 2, with the source as the old broker, reading Amazon MQ as the paragraph above says. Name a trigger for each step:
  - consumer start: the migrated consumers cannot connect (TLS, DNS or login errors);
  - producer switch: producers cannot connect, or their publishes fail or get nacks, or a moved queue's `messages_ready` on Amazon MQ for RabbitMQ nears its length limit, or keeps rising while its consumers run there;
  - drain check: the source has not drained by the deadline the user set for this group;
  - consumer switch (drain-first consumers): the consumer cannot connect, or its queue's `messages_ready` on Amazon MQ for RabbitMQ keeps rising after it moves;
  - source consumers stop: a source queue of the group fills again, because a producer or a link still writes to it;
  - success check: a queue's counts do not reconcile, or a memory or disk alarm fires on either side.

If a rollback needs topology that was created on Amazon MQ, read it with `GET /api/definitions` and trim it on standard input before anything is written, so no file holds the Amazon MQ users' password hashes or parameter values (SKILL.md rule 7). Keep only the topology the rollback needs: `queues`, `exchanges` and `bindings`, and the entries in `vhosts` that the source does not have. Everything else is dropped: `policies`, `parameters`, `global_parameters`, `users`, `permissions`, `topic_permissions` and every vhost the source already has. The trimmed file is `rollback-definitions.json` in the output folder; name each vhost the source already has after its path. `CONSOLE` and `amq_auth` are those of the Broker read-back in stage 5; with OAuth 2.0 only, `amq_token` (provision.md step 6) takes the place of `amq_auth`:

```bash
amq_auth | curl -sS --fail -K - "$CONSOLE/api/definitions" | python3 -I -c 'import json, sys
d = json.load(sys.stdin); have = set(sys.argv[2:])
out = {k: d.get(k, []) for k in ("queues", "exchanges", "bindings")}
out["vhosts"] = [v for v in d.get("vhosts", []) if v.get("name") not in have]
json.dump(out, open(sys.argv[1], "w"), indent=2)' <dir>/rollback-definitions.json '<source vhost>' '<source vhost>'
```

The user imports `rollback-definitions.json` on the source. An import leaves an existing queue or exchange as it is, but it sets each policy, parameter, user and permission by name, and it updates an existing vhost's description, tags and default queue type. So it would replace the source's own settings with the Amazon MQ versions: the plan's policies with the rule 6 `max-length` and `overflow` `reject-publish`, the Amazon MQ users and passwords, plus the Amazon MQ admin, and the vhost metadata. The source keeps its own policies. If a queue created on Amazon MQ after cutover needs a policy on the source, the user sets it there by hand. When the import creates a vhost the source lacked, the user grants each application user that needs that vhost the permissions it has there on Amazon MQ, with `rabbitmqctl set_permissions -p '<vhost>' '<user>' '<configure>' '<write>' '<read>'`, because the trimmed file holds no permissions. Never save the full export: it holds password hashes.

**Watch for silent loss** as cutover.md section 2 says. On this source it covers AMQP publishers too: one without publisher confirms gets no error when a queue rejects messages at its length limit, and one with confirms gets a nack ([maximum length](https://www.rabbitmq.com/docs/4.3/maxlength), [TTL](https://www.rabbitmq.com/docs/4.3/ttl)).

Gate 4 is cutover.md section 3; on this source the one explicit yes also covers the preconditions block and the rollback triggers. Record it as the `Gate 4` entry in `decisions.md`.

### Retiring the source cluster

Tell the user the source cluster can be retired when all of these hold:

- Every source queue in every vhost is empty, including dead-letter queues. No bridge moves leftover messages, so the user first reprocesses or republishes the messages left in source dead-letter queues, and any messages left unacknowledged, with their own tooling.
- The source has had no client connections (`rabbitmqctl list_connections`) for the period the user chooses, covering at least one full business cycle.
- No message still on the source is needed.
- The user keeps a last definitions export, `rabbitmq.conf` and `enabled_plugins` outside the output folder, in their own secret store, because the export holds password hashes. The skill keeps no copy. If a later step needs a source fact, such as a shovel to recreate, ask the user for the export, or to read it from the source cluster.

The source is the user's own cluster, so shutting it down is their own step on their own servers. Do not offer `aws mq delete-broker`, and run no command on the source. The user may keep the idle source as a fallback first, then remove its nodes, DNS records, firewall rules and monitoring. Remind them that messages still on the source are lost once its nodes are removed. If assess listed the source's own shovels or federation links, the user has recreated the ones they still need on Amazon MQ during the cutover; `definitions-changes.json` lists them.

## Feedback (stage 7)

Follow [feedback.md](feedback.md), with two changes:

- Add the source type and version to the run facts, for example "Source: self-managed RabbitMQ 4.3.x, 5 nodes", taking the version from the export and the node count from `assessment.md` part 3 (Inventory), else from the user's answers in assess.
- Redact vhost, exchange, user and policy names too, along with the cluster name and node names. Node names such as `rabbit@<host>` contain hostnames, and so can the folder name when it comes from the cluster name, so redact it in paths too.
