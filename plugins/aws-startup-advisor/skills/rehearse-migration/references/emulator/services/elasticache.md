---
key: elasticache
name: Amazon ElastiCache
kind: datastore
modes: stand_in
---

The emulator accepts clusters, replication groups, users and subnet groups, so the Terraform applies. For the preview, use a Valkey or Redis container.

Verified by hand: v1.0.1504: cache cluster and TLS replication group reached `available`; reported endpoints refused connections.

## Limits

- The endpoint the API reports (a 127.x.x.x address on port 6379) refused connections from the host. A Valkey server did answer on another local port, but nothing published tells a client which.
- A Valkey replication group must state TransitEncryptionEnabled, as on AWS.
- Seen in two rehearsals (v1.0.1504): `aws_elasticache_user` with IAM authentication is rejected with `InvalidParameterCombination: No password required flag is false but provided authentication type is iam`. The emulator accepts the same user when the flag is omitted; the Terraform provider sends it as false. The user group and the replication group that depend on it are then blocked, so the cache itself is not rehearsed. Report it as something to confirm against AWS.
