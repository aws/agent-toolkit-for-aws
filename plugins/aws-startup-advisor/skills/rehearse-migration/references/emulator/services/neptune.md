---
key: neptune
name: Amazon Neptune
kind: datastore
modes: emulator, not_available
---

The emulator accepts clusters and instances, so the Terraform applies, and it answers graph queries through its own AWS endpoint: the cluster's reported endpoint is the emulator's address and port, and requests must be signed, as with IAM authentication on AWS.

Verified by hand: v1.0.1509: `aws neptunedata execute-open-cypher-query` created two nodes and a relationship and matched them; `execute-gremlin-query` answered `g.V().count()`. An unsigned HTTPS request to the reported endpoint was refused (`UnknownService`).

## Conditions

For `emulator`:

- The application queries Neptune through the AWS SDK's Neptune data client, or signs its HTTPS requests with SigV4 (IAM authentication). The preview's environment file supplies the endpoint and keys.

Use `not_available` when the application connects with a Gremlin WebSocket or Bolt driver without signing: that path was not checked, and the reported endpoint is not a separate graph port. Say so; do not stand a different graph database in its place.

## Limits

- Only the two openCypher statements and one Gremlin traversal above were checked. AWS publishes no data-plane tests for Neptune.
- Bulk loading from Amazon S3, SPARQL, streams and read replicas are not exercised.
