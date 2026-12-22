# Troubleshooting — PostgreSQL Migration

## Overview

Common errors and resolutions encountered during PostgreSQL migrations to Aurora/RDS, organized by category. Reference this file when encountering errors during any migration phase.

## Generic Database Connection Errors

### SSL/TLS Connection Failures

**Symptom**: `SSL connection is required` or `SSL error: certificate verify failed` when connecting to Aurora.

**Root Cause**: Either the server requires SSL and the client connected without it, or the client is verifying the server and cannot validate the certificate. `rds.force_ssl` defaults to 1 on Aurora PostgreSQL 17 and later and to 0 on 16 and older ([Securing Aurora PostgreSQL data with SSL/TLS](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.Security.html), read 2026-12-11). Only `verify-ca` and `verify-full` use the RDS CA certificate bundle. `require` encrypts and does not check the CA or the host name, so it needs no bundle and it does not fail with `certificate verify failed`. The default for a client is `verify-full` with the bundle. Use `require` only as a short-term fallback.

**SSL Modes Summary**:

| Mode | Encrypted | CA Verified | Hostname Verified |
| ---- | --------- | ----------- | ----------------- |
| `disable` | ❌ | ❌ | ❌ |
| `allow` | maybe | ❌ | ❌ |
| `prefer` | maybe | ❌ | ❌ |
| `require` | ✅ | ❌ | ❌ |
| `verify-ca` | ✅ | ✅ | ❌ |
| `verify-full` | ✅ | ✅ | ✅ |

**Resolution**:

1. Verify the Aurora parameter group has `rds.force_ssl = 1` (the default on Aurora PostgreSQL 17 and later, and the recommended setting on every version — do NOT disable it)
2. Download the RDS CA bundle and connect with `sslmode=verify-full` and `sslrootcert` (the default for every client):

   ```bash
   curl -fsSo global-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem
   psql "host=<aurora-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem"
   ```

   The bundle page is [Using SSL/TLS to encrypt a connection to a DB cluster](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/UsingWithRDS.SSL.html) (read 2026-12-11). Details and the host name note are in `references/shared/prerequisites-and-connectivity.md` → "TLS to Aurora: `verify-full` is the default".
3. For application connection pools, set the SSL option in the pool config. Lead with the verified setting:

   ```javascript
   // Node.js (pg): sslmode=verify-full equivalent (use this)
   const pool = new Pool({ ssl: { rejectUnauthorized: true, ca: fs.readFileSync('global-bundle.pem') } })
   ```

4. Short-term fallback only, when the bundle is not available yet. Tell the user that the connection is encrypted and the server is not verified, and switch back before cutover:

   ```bash
   psql "host=<aurora-endpoint> port=5432 dbname=<db> user=postgres sslmode=require"
   ```

   ```javascript
   // Node.js (pg): sslmode=require equivalent. NOT verified. Short-term fallback only
   const pool = new Pool({ ssl: { rejectUnauthorized: false } })
   ```

5. The Aurora Data API needs none of this. It has no database connection from your code, so there is no `sslmode` or CA bundle to set.

### pg_hba.conf / Authentication Errors

**Symptom**: `FATAL: no pg_hba.conf entry for host` or `FATAL: password authentication failed`.

**Root Cause**: The client IP is not allowed to connect, or the credentials are incorrect.

**Resolution**:

1. On Aurora/RDS, `pg_hba.conf` is managed via security groups — verify the security group allows inbound TCP 5432 from the client IP or security group:

   ```bash
   aws ec2 describe-security-groups --group-ids <aurora-sg-id> --region <region> \
     --query "SecurityGroups[0].IpPermissions[?FromPort==\`5432\`]"
   ```

2. Verify the password is correct — retrieve from Secrets Manager:

   ```bash
   aws secretsmanager get-secret-value --secret-id <secret-id> --region <region> \
     --query SecretString --output text | python3 -c "import sys,json; print(json.load(sys.stdin)['password'])"
   ```

3. Verify the username exists on the target: `SELECT usename FROM pg_user;`
4. For source databases (Supabase, etc.), check the platform dashboard for the correct connection credentials

### Connection Timeout

**Symptom**: `connection timed out` or `could not connect to server: Operation timed out`.

**Root Cause**: Network path is blocked — security group, NACL, routing, or the endpoint is unreachable.

**Resolution**:

1. Verify the endpoint is correct (cluster endpoint for writes, reader endpoint for reads)
2. Check security group inbound rules allow TCP 5432 from the source
3. Check VPC route tables — if connecting from outside the VPC, ensure a NAT gateway or internet gateway is configured
4. Test basic connectivity: `nc -zv <endpoint> 5432` (should show "Connection succeeded")
5. If connecting via SSM to an EC2 bastion, verify the bastion's security group allows outbound to Aurora
6. For cross-VPC or cross-account connections, verify VPC peering or Transit Gateway routes

### IPv6 / Dual-Stack Connectivity

**Symptom**: A DMS replication instance does not connect to a source database that resolves to an IPv6 address (AAAA record only), or connections time out despite correct security group rules.

**Root Cause**: Some managed database providers (e.g., Supabase) expose endpoints that resolve to IPv6 addresses only. By default, DMS replication instances and Aurora clusters use IPv4-only networking. For an IPv6-only source endpoint the replication instance needs dual-stack mode (`--network-type DUAL`), and the route the user chose in "Connectivity Routes: Facts" decides which other settings apply.

**How to check**: Verify whether the source host resolves to IPv6:

```bash
# Check DNS resolution
dig AAAA db.<project-ref>.supabase.co
nslookup -type=AAAA db.<project-ref>.supabase.co

# If you see an AAAA record (e.g., 2a05:d014:...), the host is IPv6
```

**Resolution**: Follow the complete IPv6 and dual-stack setup steps in `references/shared/prerequisites-and-connectivity.md` → "IPv6 and Dual-Stack Connectivity" and → "Online Migration from IPv6-Only Supabase Sources". The facts of each route are in → "Connectivity Routes: Facts".

### Subscription worker connection to an IPv6-only publisher times out

**Symptom**: An Aurora `CREATE SUBSCRIPTION` to an IPv6-only Supabase host stays enabled, but the Aurora PostgreSQL log shows `could not connect to the publisher ... port 5432 failed: Connection timed out` on every retry, and the Supabase side shows no connection.

**First check**: From a normal session on the Aurora instance run `dblink_connect` to the source with `hostaddr=<ipv6>` (the command is in "Re-test the native route" in `references/shared/prerequisites-and-connectivity.md`). When it also ends in `Connection timed out`, the subscription worker is not the difference (observed on Aurora PostgreSQL 17.9 on 2026-12-15). A control connection from another resource in the same subnets and security group (a temporary Lambda function or EC2 instance) shows whether the path and the source answer for that resource. `dblink` ignored `connect_timeout=10` and ran for about 130 seconds, and the Data API cancels a statement after 45 seconds (observed 2026-12-15), so run the probe with `--continue-after-timeout` and read the result from a table.

**Route**: Use DMS in dual-stack mode, a publicly accessible writer when the user requires it, the relay recipe, or the IPv4 add-on path. The Verification status row for a direct subscription from a private writer is "Observed, mechanism not documented". The Verification status table in `references/shared/prerequisites-and-connectivity.md` (under "Online Migration from IPv6-Only Supabase Sources") has the evidence and the re-test steps.

## DMS-Specific Errors

### Reading DMS Task Logs

DMS task logs are available in CloudWatch Logs under the log group `dms-tasks-<replication-instance-id>`, in a stream named `dms-task-<task-external-id>` (the external id is the last part of the task ARN). DMS assigns both names and you cannot set them ([logging task settings](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Tasks.CustomizingTasks.TaskSettings.Logging.html)). Key log signatures:

- `]E:` — Error messages (critical, usually cause task failure)
- `]W:` — Warning messages (may indicate data issues but task continues)
- `]I:` — Informational messages (normal operation)

**Troubleshooting workflow**:

1. Check the DMS task status in the console or via CLI:

   ```bash
   aws dms describe-replication-tasks \
     --filters Name=replication-task-id,Values=<task-id> \
     --region <region> \
     --query "ReplicationTasks[0].{Status:Status,StopReason:StopReason,LastError:ReplicationTaskStats}"
   ```

2. Search CloudWatch Logs for errors:

   ```bash
   aws logs filter-log-events \
     --log-group-name dms-tasks-<replication-instance-id> \
     --filter-pattern "]E:" \
     --region <region> \
     --query "events[*].message" --output text
   ```

3. Correlate DMS errors with target database logs by timestamp. When the DMS message points to the target database logs, follow [DMS table error: exitwhy 1 / check target database logs](#dms-table-error-exitwhy-1--check-target-database-logs)
4. Common DMS error patterns:
   - `Cannot find or open table` — table doesn't exist on target; check schema migration
   - `No primary key` — for a source table with no primary key, AWS DMS ignores UPDATE and DELETE during CDC; add a primary key, set `REPLICA IDENTITY FULL` on the table, or move the table offline at cutover
   - `Replication slot does not exist` — slot was dropped or never created; recreate on source
   - `ENUM type does not exist` — create ENUM types on target before starting DMS task

### DMS task failed with `Unable to find Secrets Manager secret` after a long CDC run
**Symptom**: A `full-load-and-cdc` task that was in CDC for many hours moves to `failed`. `describe-replication-tasks` shows `LastFailureMessage` with `Unable to find Secrets Manager secret ... FATAL_ERROR`.
**What the message can mean** (inferred; AWS DMS documentation does not describe this case): the task reads an endpoint's secret when it opens a connection, and in steady CDC it opens none. After a network interruption the task reconnects and reads the secrets again. When the instance has no network path to Secrets Manager, the read fails and the message can name a missing secret although the secret exists. Check the secret and the access role first, then the network path, with the steps below.
**Check in this order**:

1. Read the first `]E:` line of the task log, not the last (see "Reading DMS Task Logs").
2. Search CloudTrail for `GetSecretValue` by the endpoint access role in the failure window. No event means the call did not reach the service. An `AccessDeniedException` or `ResourceNotFoundException` means a permission or secret problem instead.
3. Look for account-level network changes in the same window with `aws cloudtrail lookup-events`: VPC Block Public Access, route table, gateway, security group and endpoint changes.
4. Read `aws ec2 describe-vpc-block-public-access-options` and `aws ec2 describe-vpc-block-public-access-exclusions` (both read-only). The EC2 documentation says the `block-ingress` mode blocks internet traffic to the VPCs in the Region, except for exclusions, and allows only traffic through NAT gateways and egress-only internet gateways ([VPC BPA basics](https://docs.aws.amazon.com/vpc/latest/userguide/security-vpc-bpa-basics.html), read 2026-12-17). A public replication instance reaches the source and Secrets Manager through an internet gateway, so that description applies to it. Do not create an exclusion or change the mode without the user's yes and the account owner's input.
5. After the path is restored, run `test-connection` for both endpoints and wait for `successful`. `describe-connections` shows the last test, not the current state.

Then follow "Resume after an interruption" below.
### DMS Endpoint Connection Failures

**Symptom**: `test-connection` returns `failed` status.

**Resolution**:

1. For source endpoints (Supabase, etc.): verify the DMS replication instance has a path to the source. A public instance (Route A) needs a route to an internet gateway for its subnets and a public address. A private instance (Route C) needs a NAT gateway route to reach the source over IPv4. A private dual-stack instance with an egress-only gateway route timed out on an IPv6-only source in one run (observed on DMS 3.5.4 on 2026-12-15); in Route B2 the relay host uses the egress-only route and the instance reaches the relay's private address. Either private design needs a Secrets Manager interface endpoint in the replication subnets ([Configuring VPC endpoints for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_VPC_Endpoints.html), read 2026-12-17). An account-level VPC Block Public Access mode can change the outcome for a public instance: see "DMS task failed with `Unable to find Secrets Manager secret` after a long CDC run" below
2. For target endpoints (Aurora): verify the DMS replication instance security group can reach Aurora on port 5432
3. Verify credentials are correct — test with psql from an EC2 instance in the same VPC
4. Check that the DMS replication instance is in the correct VPC and subnet group
5. A source message that contains `Network is unreachable` together with a host name and an IPv6 address is the sign of a source host that has an IPv6 address only and an instance with no IPv6 path. Observed on DMS 3.5.4 on 2026-12-16 and 2026-12-17: a private IPv4-only instance tested against a host with an AAAA record and no A record ended `failed` with `[unixODBC]could not connect to server: Network is unreachable`. The VPC in that run had no IPv6, so the message does not isolate a NAT gateway as the cause. Check `dig A` and `dig AAAA` for the host, then choose a route from "Connectivity Routes: Facts" in `references/shared/prerequisites-and-connectivity.md`.

### DMS `create-endpoint` fails with `Unsupported value 'mapBooleanAsBoolean'`

**Symptom**: `create-endpoint` for the Aurora target returns `InvalidParameterValueException: Unsupported value 'mapBooleanAsBoolean' for extra connection attributes`.

**Cause**: the attribute string `mapBooleanAsBoolean=true` is accepted on the source endpoint, rejected on the aurora-postgresql target endpoint as an extra connection attribute (observed on DMS 3.5.4 on 2026-12-15 and 2026-12-16). The `PostgreSQLSettings` page lists `MapBooleanAsBoolean` as a setting that must be on both endpoints to take effect ([PostgreSQLSettings](https://docs.aws.amazon.com/dms/latest/APIReference/API_PostgreSQLSettings.html), read 2026-12-17).

**Resolution**: remove `--extra-connection-attributes` from the target command and add `"MapBooleanAsBoolean": true` to the `--postgre-sql-settings` JSON file (`references/phases/mobilize/mobilize-replication.md` Step 5). The same setting given as that JSON member created the endpoint with status `active` (observed on DMS 3.5.4 on 2026-12-16).

### DMS `create-replication-subnet-group` fails with an access error that names `dms-vpc-role`

**Symptom**: the first DMS create call in an account fails with an access error that names `dms-vpc-role`.

**Cause**: DMS looks up the roles `dms-vpc-role` and `dms-cloudwatch-logs-role` by their exact names ([Creating the IAM roles to use with AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/security-iam.html#CHAP_Security.APIRole), read 2026-12-17).

**Resolution**: check both roles read-only and create a missing one with the user's consent: `references/phases/mobilize/mobilize-replication.md` Step 1c.

### DMS table error: exitwhy 1 / check target database logs

**Symptom**: a table shows `Table error` in `describe-table-statistics` and the DMS task log has only lines like `Command failed to load data with exit error code 0 and exitwhy 1. Please check target database logs for more information.` and `Failed to load data from csv file.` The DMS log does not name the cause anywhere in the failure window. The cause is in the target database log.

Do this lookup yourself. Do not ask the user to read the logs.

1. Read the `]E:` and `]W:` lines from the task log group `dms-tasks-<replication-instance-id>` (see "Reading DMS Task Logs" above). Note the failure time and the table name.
2. List the target error log files, newest last, and pick the one that covers the failure time. `<writer>` is the writer instance of the Aurora cluster. `LastWritten` is in epoch milliseconds:

   ```bash
   aws rds describe-db-log-files --db-instance-identifier <writer> --filename-contains error/postgresql --query "DescribeDBLogFiles[].[LogFileName,LastWritten,Size]" --output text --region <region>
   ```

3. Download that file and keep the error lines. Without a starting marker the API returns at most the 10000 most recent lines, and a marker of `0` starts at the beginning of the file ([DownloadDBLogFilePortion](https://docs.aws.amazon.com/AmazonRDS/latest/APIReference/API_DownloadDBLogFilePortion.html)). The CLI passes `--starting-token 0` as that marker. The CLI page ([download-db-log-file-portion](https://docs.aws.amazon.com/cli/latest/reference/rds/download-db-log-file-portion.html)) describes the pagination token. AWS recommends publishing the logs to CloudWatch for large reads:

   ```bash
   aws rds download-db-log-file-portion --db-instance-identifier <writer> --log-file-name <file> --starting-token 0 --output text --region <region> | grep -E "ERROR:|DETAIL:"
   ```

   Look at the `ERROR:` and `DETAIL:` lines that name the target database and the table.

Aurora PostgreSQL rotates the log every 60 minutes by default, and the file name pattern follows the `log_filename` parameter, so a failure near an hour boundary can sit in two files ([log file rotation](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/USER_LogAccess.Concepts.PostgreSQL.overview.parameter-groups.html)). The log download API uses resources on the database instance, so AWS recommends publishing the logs to CloudWatch Logs and reading them there. Aurora PostgreSQL can export the `postgresql` log type to the log group `/aws/rds/cluster/<cluster-id>/postgresql` ([publishing to CloudWatch Logs](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/AuroraPostgreSQL.CloudWatch.html)). Turning the export on is a cluster change (`aws rds modify-db-cluster --cloudwatch-logs-export-configuration` with `EnableLogTypes`), so ask first. It publishes from that point on and does not backfill.

Map the cause:

| Target log line | Cause | Fix |
| --------------- | ----- | --- |
| `duplicate key value violates unique constraint` | The target is not empty. A `DO_NOTHING` load found rows from an earlier run. | [Reload after a failed or partial run](#reload-after-a-failed-or-partial-run) |
| `violates foreign key constraint` | Load order, or the foreign key bypass is missing. | Check `AfterConnectScript` on the target endpoint (Mobilize Decision 6) |
| `cannot truncate a table referenced in a foreign key constraint` | `TRUNCATE_BEFORE_LOAD` on a preloaded schema. | Mobilize Decision 5: `DO_NOTHING` on an empty target |
| `invalid input syntax for type` or `is of type ... but expression is of type` | Type mapping. | Compare the column types on both sides and fix the mapping |

### DMS validation: Mismatched records

**Symptom**: `describe-table-statistics` shows `Mismatched records` (or `Suspended records`) for a table when validation is on.

The target's validation failures table holds the reason. Read it yourself as the first step, before you give the user any explanation. The queries, the control schema lookup and the `_v2` / `_v1` choice are in [migrate.md Path 3 Step 4](../phases/migrate/migrate.md#step-4-monitor-dms-validation). Do not hard-code the schema.

**What the columns mean** ([DMS data validation](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html), read 2026-10): `"FAILURE_TYPE"` is `RECORD_DIFF`, `MISSING_SOURCE`, `MISSING_TARGET` or `TABLE_WARNING`. `"KEY"` holds the primary key of the failed record. `"DETAILS"` is a JSON formatted string of the source and target column values that do not match for that key. The page does not say which of the two entries is the source, so do not rely on their order.

**Decode it**:

1. Read `"FAILURE_TYPE"` and `"DETAILS"`. Take the key values from `"KEY"` (`"KEY"::json->'key'`).
2. Run the same `SELECT ... WHERE pk IN (...)` on both endpoints (source read-only, target with psql or the Data API), with `md5(t::text)` per row. Use the key lookup and not the order of the entries in `"DETAILS"`.
3. Compare what the values mean, not how they print. Equal hashes for every failed key mean the rows are identical and the mismatch is a difference in how the validator represents the value.
4. If only the representation differs and the independent counts and checksums match ([migrate-small-copy.md](../phases/migrate/migrate-small-copy.md) post-copy checklist), record it as a validation representation difference and continue. If any value differs, treat it as data loss and stop.

To join the failure rows to a target table by key, use `"KEY"::json->'key'->>0 = t.id::text` (a single-column primary key). This follows the AWS suggestion to use the key to compare the record on both sides ([source and target data mismatch](https://repost.aws/knowledge-center/dms-source-target-data-mismatch)). The same page and [DMS task issues](https://repost.aws/knowledge-center/dms-task-issues-during-migration) also list checking that the source data type maps to a compatible target type, and checking character sets and collations.

For `MISSING_SOURCE` and `MISSING_TARGET`, compare the key on both sides: a row that exists on one side only is a data difference until you show otherwise. For `Suspended records`, the source row is likely changing while DMS compares it. Read it again after the writes stop.

The failures table is not cleared by a reload. Group the rows by minute to tell which load wrote them (the grouped query is in Step 4 above).

### DMS validation mismatch on boolean columns

**Symptom**: with validation on, a table that has a boolean column ends as `Mismatched records`, while exact row counts and checksums are equal on both sides.

**Observed once** (one run, full load, PostgreSQL source and Aurora PostgreSQL target, engine version 3.5.4): the failure rows were `RECORD_DIFF`. For the rows where the target boolean was true, `"DETAILS"` was `[[{'<boolean_column>': '\u0001'}, {'<boolean_column>': '1'}],]`. For the rows where it was false, it was `[[{'<boolean_column>': '<null>'}, {'<boolean_column>': '0'}],]` (a NUL byte prints as `<null>`). The two entries in each row are the same value in two representations: a raw boolean byte (0x01 or 0x00) and the text `'1'` or `'0'`. So the mismatch was a datatype representation difference in the validator, not a data difference. This agreed with the independent evidence: row counts and `md5(string_agg(x::text, ',' ORDER BY pk))` checksums were identical on all tables (session time zone UTC on both sides), and the `md5(t::text)` of every failed key was identical on both sides. A task built by hand earlier showed the same. After the boolean settings moved from the extra connection attribute string into `PostgreSQLSettings` on the source, the printed values changed, but the mismatch remained.

**What to do**: follow the decoding steps in [DMS validation: Mismatched records](#dms-validation-mismatched-records). Equal checksums (the counts-and-checksums comparison in the post-copy checklist of [migrate-small-copy.md](../phases/migrate/migrate-small-copy.md)) and equal key hashes are the deciding evidence. Never act on a validation mismatch alone.

Do not skip validation. Record what you saw. The cause of the representation difference inside DMS was not determined, and moving the boolean settings between the extra connection attribute string and `PostgreSQLSettings` did not change the outcome. This is not claimed to be a DMS defect, and it is not claimed that another engine version behaves the same or differently (untested). More detail: [migrate-cutover.md](../phases/migrate/migrate-cutover.md#dms-validation-mismatch-on-boolean-columns).

### DMS Full Load + CDC Foreign Key Handling

**Symptom**: DMS full load fails with foreign key constraint violations, or `TRUNCATE TABLE` / `DROP TABLE` fails with `cannot truncate a table referenced in a foreign key constraint`. The prep mode rule is stated once, in Mobilize [Decision 5](../phases/mobilize/mobilize.md#decision-5-dms-target-table-preparation-mode): a preloaded schema uses `DO_NOTHING` on an empty target. Read it first.

**Root Cause**: DMS loads each table one at a time during full load, but table order is not guaranteed. If a child table's rows arrive before the parent table's rows, foreign key constraints cause the task to fail. PostgreSQL also has a failsafe mechanism that prevents truncation even when `session_replication_role` is set to `replica`.

Reference: [AWS DMS — Using PostgreSQL as a target](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Target.PostgreSQL.html)

**Resolution — Method 1: Use `session_replication_role` (recommended)**

Set the `session_replication_role` parameter to `replica` on the DMS target endpoint. This deactivates foreign key triggers during full load so DMS can load tables in any order without FK violations.

You can set this via the DMS endpoint Extra Connection Attribute (ECA):

```
AfterConnectScript=SET session_replication_role = 'replica'
```

Or set it via the Aurora/RDS custom parameter group before starting the DMS task:

1. In the RDS console (or via CLI), modify the custom parameter group for your Aurora cluster
2. Set `session_replication_role` = `replica`
3. Apply the change (no reboot required — this is a dynamic parameter)

```bash
# Via AWS CLI
aws rds modify-db-cluster-parameter-group \
  --db-cluster-parameter-group-name <your-custom-param-group> \
  --parameters "ParameterName=session_replication_role,ParameterValue=replica,ApplyMethod=immediate"
```

**Note**: `ALTER SYSTEM` is not allowed on RDS/Aurora — you must use the parameter group.

After migration cutover is complete and the application is writing directly to Aurora, re-enable FK enforcement:

```bash
aws rds modify-db-cluster-parameter-group \
  --db-cluster-parameter-group-name <your-custom-param-group> \
  --parameters "ParameterName=session_replication_role,ParameterValue=origin,ApplyMethod=immediate"
```

Then verify FK integrity:

```sql
-- Check for orphaned rows (example for a specific FK relationship)
SELECT child.id FROM child_table child
LEFT JOIN parent_table parent ON child.parent_id = parent.id
WHERE parent.id IS NULL;
```

**Resolution — Method 2: Use `DO_NOTHING` target table preparation mode**

If you set the DMS task's target table preparation mode to `DO_NOTHING`, DMS will not attempt to `DROP` or `TRUNCATE` target tables before loading. This avoids the PostgreSQL failsafe that blocks truncation of tables referenced by foreign keys, even when `session_replication_role` is set to `replica`. When to choose it is stated once in Mobilize [Decision 5](../phases/mobilize/mobilize.md#decision-5-dms-target-table-preparation-mode).

```json
"FullLoadSettings": {
  "TargetTablePrepMode": "DO_NOTHING"
}
```

**Important**: `DO_NOTHING` keeps every row that is already there, so the target tables must be empty before the load starts. A non-empty target ends in `duplicate key` errors. Do not skip this check.

**A failed first run leaves partial data.** A load that failed on the truncate step had already loaded some tables, and switching to `DO_NOTHING` and starting again made those tables fail with duplicate keys. After any failed or partial run: stop the task, run `TRUNCATE ... CASCADE` on every task table on the target, reload with `aws dms start-replication-task --start-replication-task-type reload-target`, and verify exact counts. The ordered recipe is [Reload after a failed or partial run](#reload-after-a-failed-or-partial-run).

### DMS Truncate/Drop Cascade for Reload Scenarios

**Symptom**: DMS task with `DROP_AND_CREATE` or `TRUNCATE_BEFORE_LOAD` target table prep mode fails because PostgreSQL cannot drop or truncate a table that is referenced by foreign key constraints from other tables.

**Root Cause**: PostgreSQL prevents `TRUNCATE` and `DROP` on tables that have dependent foreign keys from other tables. Even with `session_replication_role = 'replica'`, the failsafe mechanism blocks truncation of FK-referenced tables.

**Resolution**:

If you need to reload tables from scratch (e.g., after a failed DMS task), manually truncate with `CASCADE` before restarting the DMS task. `TRUNCATE ... CASCADE` automatically truncates all dependent (child) tables as well.

```sql
-- Truncate the parent table and all tables that reference it via FK
TRUNCATE TABLE parent_table CASCADE;
```

**Critical**: When you use `CASCADE`, all related tables in the FK chain are also truncated. You MUST reload ALL cascaded tables — not just the one you intended to truncate. Otherwise those dependent tables will be empty.

Steps for a clean reload:

1. Identify all tables that will be affected by the cascade:

   ```sql
   -- Find all tables that reference a given table via FK
   SELECT DISTINCT tc.table_schema, tc.table_name
   FROM information_schema.table_constraints tc
   JOIN information_schema.constraint_column_usage ccu
     ON tc.constraint_name = ccu.constraint_name
   WHERE tc.constraint_type = 'FOREIGN KEY'
     AND ccu.table_name = 'parent_table';
   ```

2. Run `TRUNCATE ... CASCADE` on the target:

   ```sql
   TRUNCATE TABLE parent_table CASCADE;
   ```

3. Ensure the DMS task table mappings include ALL cascaded tables so they are all reloaded
4. Reload with `TargetTablePrepMode: DO_NOTHING` (since you already truncated manually), following [Reload after a failed or partial run](#reload-after-a-failed-or-partial-run)

Alternatively, truncate the referencing tables and the referenced table in one command. PostgreSQL does not truncate a table that other tables reference by foreign key unless all of those tables are in the same command ([TRUNCATE](https://www.postgresql.org/docs/17/sql-truncate.html), read 2026-12-17). Two separate `TRUNCATE` commands, children first, still end with `cannot truncate a table referenced in a foreign key constraint` on the second one, even with `session_replication_role = 'replica'` set (observed on PostgreSQL 17.12 on 2026-12-17), so list every table together. The parameter group does not need to change for this:

```sql
TRUNCATE TABLE child_table, parent_table;
```

### Reload after a failed or partial run

Use this recipe after any failed, stopped or partial full load, and whenever you need to load every table again. It worked in one test run. Follow the order. Poll the status calls at intervals (30 seconds or more), not in a tight loop.

1. Stop the task: `aws dms stop-replication-task --replication-task-arn <task-arn>`. Wait until `describe-replication-tasks` shows `stopped`. In one run this took 1 to 2 minutes.
2. Only if task settings change: `aws dms modify-replication-task` (the task must be `stopped`). Wait for the status to return to `stopped` after `modifying`.
3. On the target, run `TRUNCATE ... CASCADE` on every task table (the list is in the table mapping), then check that every count is 0. `CASCADE` empties dependent tables too, so the list must cover all of them.
4. If you changed an endpoint, run `aws dms test-connection` for it and wait until `describe-connections` shows `successful`. Editing an endpoint invalidates its earlier test, and `start-replication-task` fails with `InvalidResourceStateFault` until the test is `successful`.
5. Clear old validation failures (see the note below), then start: `aws dms start-replication-task --replication-task-arn <task-arn> --start-replication-task-type reload-target`.
6. Wait until `describe-table-statistics` shows `Table completed` for every table. A table in `Table error` goes back to [DMS table error: exitwhy 1 / check target database logs](#dms-table-error-exitwhy-1--check-target-database-logs).
7. Verify exact counts and checksums against the source (`count(*)` and `md5(string_agg(x::text, ',' ORDER BY pk))` per table, session time zone UTC on both sides). Statistics-view estimates are not valid counts.

**The validation failures table keeps old rows.** `reload-target` and truncating the data tables do not clear `awsdms_validation_failures_v1`. Rows from an earlier run stay. Before a reload, either filter by `"FAILURE_TIME"` when you read it, or delete only this task's rows with `DELETE FROM <control-schema>.<failures-table> WHERE "TASK_NAME" = '<task-external-id>'` (the last part of the task ARN). Truncating a `_v1` table is safe only when no other task validates against the same target database. Never drop or truncate a `awsdms_validation_failures_v2` table: it is shared by every task with validation on the target. The control schema is a task setting, so find it first; the queries (quoted uppercase column names, `FAILURE_TIME` ordering and the grouped summary) are in [migrate.md Path 3 Step 4](../phases/migrate/migrate.md#step-4-monitor-dms-validation).

**What this recipe does not show.** The full-load test that produced it covered the full load only. The CDC insert, update and delete counters were not exercised in that test, so nothing here claims that CDC was verified. A later cutover rehearsal saw CDC changes apply on one run; it is an [observation](../phases/migrate/migrate-cutover.md#cutover-rehearsal-on-a-dms-loaded-target-observed-on-one-run), not a verification.

### Resume after an interruption
`resume-processing` is the documented start type for continuing a `full-load-and-cdc` task from its last stop position, and it is only available for a task that ran before ([StartReplicationTask](https://docs.aws.amazon.com/dms/latest/APIReference/API_StartReplicationTask.html), read 2026-12-17). Check these before you use it, and do not run it until the user agrees:

1. The cause of the interruption is fixed and `test-connection` is `successful` for both endpoints.
2. The source slot still exists and its `wal_status` is `reserved` or `extended`. Read it on the source (read-only):

   ```sql
   SELECT slot_name, active, wal_status, pg_size_pretty(safe_wal_size) AS safe_wal_size,
          pg_size_pretty(pg_wal_lsn_diff(pg_current_wal_lsn(), restart_lsn)) AS retained
   FROM pg_replication_slots ORDER BY slot_name;
   SHOW max_slot_wal_keep_size;
   ```

3. The user approved the start.

If the slot is `lost` or missing, `resume-processing` has nothing to continue from. Follow "Reload after a failed or partial run" above, and drop the dead slot only after the user approves (`SELECT pg_drop_replication_slot('<slot-name>');` on the source).

WAL retention, as PostgreSQL documents it ([pg_replication_slots](https://www.postgresql.org/docs/current/view-pg-replication-slots.html) and [replication settings](https://www.postgresql.org/docs/current/runtime-config-replication.html), read 2026-12-17): `wal_status` is `reserved` while the WAL is within `max_wal_size`, `extended` when it is beyond that and still kept, `unreserved` when the slot no longer retains the files it needs, and `lost` when the slot is no longer usable. `safe_wal_size` is NULL for a lost slot and when `max_slot_wal_keep_size` is `-1`. With a non-negative `max_slot_wal_keep_size`, a slot that falls further behind than that size can no longer continue, because the WAL it needs is removed. With `-1`, the slot may keep an unlimited amount of WAL, which can fill the source disk. A task that stays failed with its slot in place keeps WAL on the source, so decide with the user whether to resume it or to drop the slot.
## Aurora Data API Errors

### UUID Type Mismatch

**Symptom**: `operator does not exist: uuid = text` when using Aurora Data API with UUID columns.

**Root Cause**: The RDS Data API treats all string parameters as `text` type by default. When comparing against a `uuid` column, PostgreSQL cannot implicitly cast `text` to `uuid` in the `=` operator.

**Resolution**:

Option A — Add `typeHint: "UUID"` to the SqlParameter:

```json
{
  "name": "id",
  "value": { "stringValue": "550e8400-e29b-41d4-a716-446655440000" },
  "typeHint": "UUID"
}
```

Option B — Cast to `::text` in the SQL query:

```sql
SELECT * FROM users WHERE id::text = :id;
```

Option C — Cast the parameter to `::uuid` in the SQL query:

```sql
SELECT * FROM users WHERE id = :id::uuid;
```

Option A is preferred because it leaves the `uuid` column untouched. Option B casts the column, so the planner does not use the index on `id` (a sequential scan in the plan on PostgreSQL 17.12, observed on 2026-12-17). Option C casts the parameter, so the index stays usable (an index scan in the same plan).

### Data API Timeout (45 seconds)

**Symptom**: `Communications link failure` or timeout after ~45 seconds.

**Root Cause**: By default the Aurora Data API cancels a statement that does not finish within 45 seconds (documented as of 2026-12-11, [Controlling Data API timeout behavior](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api-timeouts.html)). The `continueAfterTimeout` parameter of `ExecuteStatement` keeps the statement running after the call times out, but the caller still receives the timeout error. Check the current page before you quote the limit.

**Resolution**:

- For long-running queries, use a direct psql connection (via bastion/SSM) instead of Data API
- For large data operations, batch into smaller transactions
- Data API is best suited for small, quick operations (CRUD, validation queries, ad-hoc checks)

### DatabaseResumingException / first request after idle is slow

**Symptom**: A Data API call fails with HTTP 400 `DatabaseResumingException`, or the first page load after a quiet period takes about 15 seconds.

**Root Cause**: The cluster uses a `MinCapacity` of 0 (automatic pause). After the idle delay, the writer pauses. The next request starts the resume and is rejected while it runs.

**Measured behavior** (one live run, small database): the cluster paused after 10 idle minutes (`ServerlessDatabaseCapacity` in CloudWatch went to 0). The next Data API call returned the resuming error once and succeeded on retry after about 10 seconds. The first request through the application took about 15 seconds.

**Resolution**:

- Retry only this error. The tested application helper is in `references/shared/data-api-app-guide.md`, and the shell version is in `references/phases/migrate/migrate-small-copy.md` § 10. Do not retry other errors.
- For production, or for users who cannot wait, set a minimum of 0.5 ACU: `aws rds modify-db-cluster --db-cluster-identifier <cluster> --serverless-v2-scaling-configuration MinCapacity=0.5,MaxCapacity=<n> --apply-immediately`. This is a write that needs the user's consent, and it adds the always-on compute cost from the plan.
- Frequent calls, such as a health check, keep the cluster awake. An RDS Proxy keeps connections open, so the cluster does not pause.

**Tell the user**: "The first request after about 10 idle minutes waits roughly 15 seconds while the database wakes up. Later requests are fast. If that wait is not acceptable, set the minimum capacity to 0.5 ACU."

## Deployment Platform Errors

### Vercel OIDC / IAM Authentication Failures

**Symptom**: `InvalidIdentityTokenException` or `OpenIDConnect provider's HTTPS certificate doesn't match configured thumbprint` when using Vercel OIDC with AWS.

**Root Cause**: The AWS IAM OIDC provider for Vercel is not configured correctly, or the trust policy doesn't match the Vercel project/team.

**Resolution**:

1. Create the OIDC provider in IAM (if not already done):

   ```bash
   aws iam create-open-id-connect-provider \
     --url https://oidc.vercel.com \
     --client-id-list https://vercel.com/<team-slug> \
     --thumbprint-list <thumbprint>
   ```

2. Get the correct thumbprint — this changes periodically. Use the AWS CLI to fetch it:

   ```bash
   # Get the OIDC provider thumbprint
   openssl s_client -servername oidc.vercel.com -showcerts -connect oidc.vercel.com:443 </dev/null 2>/dev/null | \
     openssl x509 -fingerprint -noout | sed 's/://g' | cut -d= -f2 | tr '[:upper:]' '[:lower:]'
   ```

3. Verify the IAM role trust policy matches the Vercel project:

   ```json
   {
     "Effect": "Allow",
     "Principal": { "Federated": "arn:aws:iam::<account-id>:oidc-provider/oidc.vercel.com" },
     "Action": "sts:AssumeRoleWithWebIdentity",
     "Condition": {
       "StringEquals": {
         "oidc.vercel.com:aud": "https://vercel.com/<team-slug>",
         "oidc.vercel.com:sub": "owner:<team-slug>:project:<project-name>:environment:production"
       }
     }
   }
   ```

4. If the thumbprint error persists, update the OIDC provider with the latest thumbprint:

   ```bash
   aws iam update-open-id-connect-provider-thumbprint \
     --open-id-connect-provider-arn arn:aws:iam::<account-id>:oidc-provider/oidc.vercel.com \
     --thumbprint-list <new-thumbprint>
   ```

### Vercel / Serverless Platform Cannot Connect to Private Aurora

**Symptom**: Application deployed on Vercel (or similar serverless platform) cannot connect to Aurora in a private VPC.

**Root Cause**: Vercel functions run outside your VPC and cannot reach private Aurora endpoints.

**Resolution options** (the platform plan and feature facts in options 3 to 5 are documented as of 2026-12-11. Check the platform's current page and the user's own plan, and follow the research rule in `references/phases/assess/assess-analysis.md` § Deployment Platform Assessment):

1. **Aurora Data API** — no VPC connectivity needed; access Aurora via HTTPS. Best for simple CRUD operations (under the default 45 second timeout, documented as of 2026-12-11). Requires enabling Data API on the Aurora cluster.
2. **Aurora public access** — only if the user explicitly requires it with a valid reason: enable public accessibility on the Aurora instance and restrict via security group to known IPs. Less secure but simplest.
3. **Vercel Secure Compute** (Enterprise plan, bought from Vercel) — provides a dedicated network with VPC peering or AWS PrivateLink ([Vercel Secure Compute](https://vercel.com/docs/networking/secure-compute)).
4. **Moving hosting to AWS Amplify or ECS/Fargate** — a hosting change is the user's decision and is outside this skill. AWS lists private VPC resources as available in AWS Amplify (through a network connector, on the Pro and Pro Plus plans) and not available in Amplify Hosting, the older product. See [AWS Amplify and Amplify Hosting compared](https://docs.aws.amazon.com/amplify/latest/userguide/amplify-gen3-vs-amplify-hosting.html).
5. **PrivateLink** — put Aurora behind a Network Load Balancer and a VPC endpoint service, and connect from Vercel. Vercel documents it for Pro (through its paid Advanced Networking) and Enterprise ([Vercel PrivateLink](https://vercel.com/docs/networking/privatelink)). After a failover the Network Load Balancer target must follow the new writer IP ([AWS Database Blog](https://aws.amazon.com/blogs/database/access-amazon-rds-across-vpcs-using-aws-privatelink-and-network-load-balancer/)).

For the complete OIDC setup, IAM role configuration, and Aurora Data API client implementation, see `references/shared/feature-mapping-vercel-dms-cost.md` → "Vercel + Aurora Connectivity".
