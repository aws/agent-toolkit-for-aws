---
key: rds
name: Amazon RDS and Aurora
kind: datastore
modes: stand_in, emulator
---

The emulator accepts instances, clusters, subnet and parameter groups, so the Terraform applies, and it serves a PostgreSQL- or MySQL-compatible engine behind the instance endpoint. That engine is not the real database server: a mainstream driver failed to connect to it. For the preview, run the real engine in a container unless the application's own driver is known to work.

Verified by hand: v1.0.1504: `postgres` and `mysql` instances created; psycopg and PyMySQL connected, created a table, inserted and read a row. A Java service using the PostgreSQL JDBC driver 42.7 with HikariCP failed at connection with `unrecognized configuration parameter "application_name"`, which a real PostgreSQL accepts. The published tests do not cover driver connection behavior.

## Conditions

For `emulator` (all must hold; otherwise use `stand_in`):

- The application connects with a driver verified above (psycopg or PyMySQL), or the rehearsal shows the application's own driver connecting and running its migrations. Do not use it for a Java application on the PostgreSQL JDBC driver.
- Take the host and port from the Terraform outputs in `rehearsal-report.json` (`terraform.outputs`) or from DescribeDBInstances after the rehearsal. The endpoint is 127.0.0.1 on a port the emulator picks, never 5432 or 3306. Pass it to the application with `preview --step apps --set NAME=value`.
- The client shares the emulator's network: a process on the same host, or a container using `network_mode: "service:emulator"`.
- The application accepts a non-default port and does not insist on verifying an RDS certificate authority.

## Limits

- With `stand_in`, the Terraform still creates the emulated instance; the application just does not use it. Say so: the wiring from the instance endpoint to the application is not exercised.
- A Terraform `aws_db_instance` with no `engine_version` was rejected (`Cannot find version for postgres`), although the same call without a version succeeds from the AWS CLI. If the generated Terraform omits the version, set one in the working copy as a stand-in input and list it.
- The emulator accepts the engine versions it lists in DescribeDBEngineVersions and rejects others, as AWS does for retired versions.
- All data is in memory and is gone when the emulator stops.
- Backups, snapshots, failover, read replicas, parameter groups and performance are not exercised by a preview.
