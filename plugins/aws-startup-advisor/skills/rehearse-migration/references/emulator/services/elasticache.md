---
key: elasticache
name: Amazon ElastiCache
kind: datastore
modes: emulator, stand_in
---

The emulator accepts clusters, replication groups, serverless caches, users and subnet groups, so the Terraform applies, and it runs a real Valkey engine behind each cache. Whether the application can reach that engine depends on the kind of cache and on where the client runs.

Verified by hand, v1.0.1509, clients in a container sharing the emulator's network unless stated:

- **Serverless cache**: the endpoint DescribeServerlessCaches reports (a 127.x.x.x address and a port the emulator picks) answered `valkey-cli --tls --cacert ca.pem`, also at `127.0.0.1` and `localhost` on that port; SET and GET worked. Without TLS it answers a protocol error, as on AWS.
- **Replication group or cache cluster**: the reported endpoint (127.x.x.x, port 6379) refused connections, with and without transit encryption, and still after the cache's security group admitted 127.0.0.0/8, the VPC range and 0.0.0.0/0. The engine (Valkey 9.1.0) was listening on another local port and answered there, but no API answer names that port.
- **A Lambda function in the cache's VPC** reached a replication group at its reported endpoint and ran SET and GET; the same function outside the VPC was refused (`no inbound rule of the cache's security groups admits this connection`). AWS's published native-protocol tests connect this way.

## Conditions

For `emulator`, one of:

- The Terraform creates a **serverless cache**. Take the address and port from the Terraform outputs or from `rehearse.py run -- aws elasticache describe-serverless-caches`, pass them with `--set`, and give the client TLS with `/emulator/ca.pem` as its certificate authority. The application must speak TLS to its cache, as it must on AWS.
- Every client is a **Lambda function** the emulator runs (`services/lambda.md`) in the cache's VPC, with a security group the cache admits. Check it with one real invocation.

- A container of the preview needs a **replication group or cache cluster**, and after the Terraform rehearsal `rehearsal-report.json` lists it under `terraform.local_endpoints`. `rehearse.py terraform` finds the local port of the engine the emulator runs for the cache (also for a MemoryDB cluster), because the API reports only an address inside the emulated VPC. Point the client at that `host` and `port` (`--set`), with TLS and `/emulator/ca.pem` when `tls` is true. Put the entry's `basis` in the component's `reason`: when it starts with `observed`, the port was found by looking at the emulator, not reported by it.

For `stand_in`:

- The cache is listed under `terraform.local_endpoints_unresolved` (several caches or nodes that cannot be told apart, or a native emulator with no Compose preview), or the application failed against the engine in this rehearsal. Use a Valkey or Redis container of the same major version, and quote the reason.

## Limits

- With `stand_in`, the Terraform still creates the emulated cache; the application just does not use it. Node sizing, failover, cluster mode and authentication settings are not exercised.
- A Valkey replication group must state TransitEncryptionEnabled, as on AWS.
- Seen in two rehearsals (v1.0.1504): `aws_elasticache_user` with IAM authentication is rejected (`InvalidParameterCombination: No password required flag is false but provided authentication type is iam`); the user group and replication group that depend on it are then blocked. Report it as something to confirm against AWS.
- AWS's published tests show the engine's limits: cluster-mode slot routing, Lua script atomicity and eviction under memory pressure fail there (`fidelity/elasticache/data.fail.txt`), and the emulator team tracks the unreachable replication-group endpoints (`fidelity/elasticache/gaps.txt`).
