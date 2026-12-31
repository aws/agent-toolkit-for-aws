---
key: docdb
name: Amazon DocumentDB
kind: datastore
modes: emulator, stand_in
---

The emulator accepts clusters, instances and subnet groups, so the Terraform applies, and it serves the MongoDB wire protocol behind them, with TLS as on AWS. Use it first; fall back to a MongoDB container (`stand_in`) only when the application's own queries fail on it, and say what failed.

Verified by hand: v1.0.1509, from a container sharing the emulator's network: `mongosh` with `tls=true`, `/emulator/ca.pem` and `directConnection=true` connected to the **instance** endpoint (127.0.0.1 on the port DescribeDBInstances reports) as the master user and ran: insertMany, a compound index, a unique index and its violation, find with filter, sort and limit, updateOne with `$set` and `$inc`, aggregation with `$match`, `$group`, `$sort` and `$unwind`, countDocuments, distinct, deleteMany, and an aborted transaction. Without TLS the connection was closed. The reader endpoint answered `not primary` to a write, as it should.

## Conditions

For `emulator`:

- Connect to an instance endpoint, not the cluster endpoint: take `Endpoint.Address` and `Endpoint.Port` of the instance from the Terraform outputs or from `rehearse.py run -- aws docdb describe-db-instances`, and pass them with `--set`.
- The client uses TLS with `/emulator/ca.pem` as its certificate authority, and connects directly (`directConnection=true`, no replica set discovery).
- The password is the one the Terraform set: give the Terraform password variable this run's secret with `terraform --secret-var`.

## Limits

- The cluster endpoint is reported as 127.0.0.1 port 27017, where nothing listens; the emulator's listener for it is on another port that no API answer names.
- Seen by hand (v1.0.1509): the aggregation stage `$lookup` is refused (`Unrecognized pipeline stage name: '$lookup'`), although DocumentDB supports it. Read the application's queries for it before choosing `emulator`.
- DocumentDB differs from MongoDB in supported operators, and the emulator may differ from both: an operator not in the list above is evidence only once it ran in this rehearsal.
- With `stand_in`, the Terraform still creates the emulated cluster; the application just does not use it.
