---
key: memorydb
name: Amazon MemoryDB
kind: datastore
modes: emulator, stand_in
---

The emulator accepts clusters, users, ACLs and subnet groups, so the Terraform applies, and it runs a real Valkey engine behind each cluster, with TLS as on AWS. As with an ElastiCache replication group, the endpoint the API reports is an address inside the emulated VPC that a container of the preview cannot reach; the engine listens on a local port the API does not name.

Verified by hand: v1.0.1509: a one-shard cluster with the `open-access` ACL reached `available`; its reported endpoint (127.x.x.x, port 6379) refused connections from a container sharing the emulator's network; `valkey-cli --tls --cacert ca.pem` at 127.0.0.1 on the emulator's own listener answered PING, SET and GET.

## Conditions

For `emulator`:

- After the Terraform rehearsal, `rehearsal-report.json` lists the cluster under `terraform.local_endpoints`. Point the client at that `host` and `port` (`--set`), with TLS and `/emulator/ca.pem` as its certificate authority. Put the entry's `basis` in the component's `reason`: when it starts with `observed`, the port was found by looking at the emulator, not reported by it.

For `stand_in`:

- The cluster is listed under `terraform.local_endpoints_unresolved` (several caches or nodes that cannot be told apart), or the application failed against the engine in this rehearsal. Use a Valkey or Redis container, and quote the reason.

## Limits

- With `stand_in`, the Terraform still creates the emulated cluster; the application just does not use it.
- Durability, multi-AZ failover, snapshots and ACL enforcement are not exercised by a preview.
