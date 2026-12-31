---
key: rds
name: Amazon RDS and Aurora
kind: datastore
modes: emulator, stand_in
---

The emulator accepts instances, clusters, subnet and parameter groups, so the Terraform applies, and it serves a PostgreSQL- or MySQL-compatible engine behind the instance endpoint. Use that engine first: the application then connects to the instance the Terraform created. It is not the real database server; fall back to the real engine in a container (`stand_in`) only when the application's setup or queries fail on it, and say what failed.

Verified by hand: v1.0.1509, from a container sharing the emulator's network: `mysql` 8.4.4 took CREATE TABLE, INSERT, SELECT, CREATE USER, GRANT and a transaction from the `mysql` client, and a Go service (go-sql-driver) read and wrote rows; `postgres` 16.4 took CREATE TABLE, INSERT ... ON CONFLICT, UPDATE ... RETURNING and SELECT from `psql`. v1.0.1504: psycopg and PyMySQL worked; the PostgreSQL JDBC driver 42.7 with HikariCP failed at connection (`unrecognized configuration parameter "application_name"`).

## Conditions

For `emulator`, the first choice:

- Take the host and port from the Terraform outputs in `rehearsal-report.json` (`terraform.outputs`) or from DescribeDBInstances after the rehearsal (`rehearse.py run -- aws rds describe-db-instances ...`). The endpoint is 127.0.0.1 on a port the emulator picks, never 5432 or 3306. Pass it to the application with `preview --step apps --set NAME=value`.
- The password is the one the Terraform set: give the Terraform password variable this run's secret with `terraform --secret-var`, and the application `${PREVIEW_SECRET}`.
- The client shares the emulator's network: a container using `network_mode: "service:emulator"`, or a process on the same host as a native emulator.
- The database starts empty. Create the schema the way the project does, from a one-off service in `compose.yaml` (preview.md, section 4).
- The application accepts a non-default port and does not insist on verifying an RDS certificate authority.

Use `stand_in` instead when one of these holds, and put the reason in the plan:

- The application or its schema setup failed against the emulated engine in this rehearsal. Quote the error.
- The application is a Java service on the PostgreSQL JDBC driver (seen failing above), or its setup depends on a statement listed under Limits and cannot be run without it.

## Limits

- Seen by hand (v1.0.1509), MySQL, with a real application's schema: `CREATE TABLE` with ``id int unsigned NOT NULL AUTO_INCREMENT`` and a separate `PRIMARY KEY (id)` line is refused (`ERROR 1064: AUTOINCREMENT is only allowed on an INTEGER PRIMARY KEY`); `id INT AUTO_INCREMENT PRIMARY KEY` is accepted. Read the project's schema and migrations for the constructs in this list before you choose `emulator`: when one is there, go straight to `stand_in` and name it as the reason, instead of starting a preview that is known to fail.
- Seen by hand (v1.0.1509), MySQL: `SHOW TABLES` is refused (`this emulator's MySQL endpoint does not serve SHOW TABLES`), which migration tools and ORMs often send. A file that starts with comment lines, as `mysqldump` writes it, stops at line 1 with `ERROR 1065: Query was empty`; the same statements without the comment lines are accepted.
- With `stand_in`, the Terraform still creates the emulated instance; the application just does not use it. Say so: the wiring from the instance endpoint to the application is not exercised.
- A Terraform `aws_db_instance` with no `engine_version` was rejected (`Cannot find version for postgres`), although the same call without a version succeeds from the AWS CLI. If the generated Terraform omits the version, set one in the working copy as a stand-in input and list it.
- Data is in memory. Backups, snapshots, failover, read replicas, parameter groups and performance are not exercised.
