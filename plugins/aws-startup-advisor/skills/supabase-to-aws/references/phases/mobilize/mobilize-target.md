> Part 2 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

## Target Environment Setup

### Cluster Provisioning Decisions

Before provisioning, decide:

| Decision | Options | Guidance |
| -------- | ------- | -------- |
| Engine | Aurora PostgreSQL vs RDS PostgreSQL | Aurora for HA, read replicas, cloning; RDS for simpler workloads |
| Capacity model | Provisioned vs Serverless v2 | Serverless v2 for variable workloads; provisioned for steady-state |
| Instance type | Graviton (db.r7g) vs Intel (db.r6i) | Graviton recommended (up to 20% price-performance improvement) |
| Engine version | Newest available minor of the source major version, unless the user pinned one | Read the source major with `SELECT version();`, then pick the minor with `aws rds describe-db-engine-versions --engine aurora-postgresql` (read-only) and confirm it with the user |
| Multi-AZ | Yes / No | Yes for production workloads |
| Storage encryption | Yes (default) | Always enable — cannot be changed after creation |

Use AWS Pricing MCP to compare costs across instance types and capacity models for the target region.

### Provision with the AWS CLI (no Aurora MCP needed)

This recipe creates the target with the AWS CLI alone. The Aurora PostgreSQL MCP server is optional and is not needed here. Run every command with `--profile <profile> --region <region>` (the profile from Q9), and unset stale environment credentials as in `phases/assess/assess-discover.md` PF5.

**Inputs**, and where each comes from:

| Input | Source |
| ----- | ------ |
| `<region>` | `target.region` in `cost-estimate.json` |
| `<app>` (cluster id) | `target.cluster.id` |
| `<database-name>` | the database the application uses on the source |
| `<subnet-group>` and `<vpc-id>` | Decision 0 Step 3 in `phases/mobilize/mobilize.md`, or a PF7 `subnet_group` entry in `target.existing_resources` |
| `<major.minor>` | the engine version rule below |
| `<project-tag>` | the project name, used as the `Project` tag on every resource |
| Capacity | the confirmed plan: `target.acu_min`, `target.acu_max`, `target.auto_pause` |

**Consent before any create call.** Creating resources is a write. List every resource, the cost, the tags and the clean-up, then wait for an explicit yes:

```text
"I will create these resources in <region> on account <account-alias-or-id>:
- a security group <app>-aurora with no inbound rules
- an Aurora PostgreSQL cluster <app> (Serverless v2, encrypted, Data API on)
- a writer instance <app>-writer
- a secret for the administrator password, created and managed by RDS
- only when you choose that I create the application database role (Decision 12): a database role <app>_app and a Secrets Manager secret <app>/<app>_app
Estimated monthly cost: $<recommended.monthly_total> from the plan, plus the Secrets Manager secret and Data API request charges.
Every resource is tagged Project=<project-tag>.
To remove them later you run: aws rds delete-db-instance, aws rds delete-db-cluster, aws ec2 delete-security-group. For the application role: the SQL DROP OWNED BY <app>_app, then DROP ROLE <app>_app (through the Data API), and aws secretsmanager delete-secret --secret-id <app>/<app>_app --recovery-window-in-days 7.
Shall I go ahead?"
```

**Subnet group.** Reuse the private group found by PF7 or Decision 0, and check it first (read-only):

```bash
aws rds describe-db-subnet-groups --db-subnet-group-name <subnet-group> --query 'DBSubnetGroups[0].[VpcId,Subnets[].SubnetAvailabilityZone.Name]'
```

Run `aws rds create-db-subnet-group` only after the user consented to the subnets and CIDRs in Decision 0 Step 5.

**Engine version.** Use the newest minor of the source major unless the user pinned one. This read-only query lists the minors and whether each supports a 0 ACU minimum:

```bash
aws rds describe-db-engine-versions --engine aurora-postgresql --query "DBEngineVersions[?starts_with(EngineVersion, '<major>.')].[EngineVersion,ServerlessV2FeaturesSupport.MinCapacity,ServerlessV2FeaturesSupport.MaxCapacity]" --output text
```

When this was checked in us-east-1, Aurora PostgreSQL 17.4 to 17.11 all reported a MinCapacity of 0. Run the query again and read the result; do not rely on this sentence. Automatic pause needs a minor that reports 0.

**1. Security group with no inbound rules.** The Data API is reached over HTTPS, so the cluster needs none. Add port 5432 rules only for an application host in the VPC, native replication, or DMS.

```bash
aws ec2 create-security-group --group-name <app>-aurora --description "Aurora <app>: no inbound rules, Data API access only" --vpc-id <vpc-id> --tag-specifications 'ResourceType=security-group,Tags=[{Key=Name,Value=<app>-aurora},{Key=Project,Value=<project-tag>}]'
```

**2. Cluster.** Serverless v2 with automatic pause, an RDS-managed administrator password, the Data API on at creation, and encryption:

```bash
aws rds create-db-cluster --db-cluster-identifier <app> --engine aurora-postgresql --engine-version <major.minor> \
  --serverless-v2-scaling-configuration MinCapacity=0,MaxCapacity=<target.acu_max>,SecondsUntilAutoPause=600 \
  --master-username postgres --manage-master-user-password --db-subnet-group-name <subnet-group> \
  --vpc-security-group-ids <sg-id> --storage-encrypted --backup-retention-period 7 --enable-http-endpoint \
  --tags Key=Project,Value=<project-tag>
```

**3. Writer instance.** The cluster is available within seconds. The writer takes about 4 minutes (creating, configuring-enhanced-monitoring, available):

```bash
aws rds create-db-instance --db-instance-identifier <app>-writer --db-cluster-identifier <app> --engine aurora-postgresql --db-instance-class db.serverless --no-publicly-accessible
aws rds wait db-instance-available --db-instance-identifier <app>-writer
```

**4. Verify.** The instance status is `available`, the Data API is on, the scaling configuration matches the plan, and the managed secret exists:

```bash
aws rds describe-db-instances --db-instance-identifier <app>-writer --query 'DBInstances[0].DBInstanceStatus'
aws rds describe-db-clusters --db-cluster-identifier <app> --query 'DBClusters[0].[Status,HttpEndpointEnabled,ServerlessV2ScalingConfiguration,MasterUserSecret.SecretArn]'
```

For a cluster that already exists, turn the Data API on with `aws rds enable-http-endpoint --resource-arn <cluster-arn>`. This is a write, so it needs consent too.

**Capacity defaults.** Use the confirmed plan. The ceiling is always `target.acu_max`; propose 2 only when the plan has no `acu_max`. When the user has not chosen otherwise:

| Case | Scaling flag |
| ---- | ------------ |
| Non-production, `target.auto_pause` true | `MinCapacity=0,MaxCapacity=<target.acu_max>,SecondsUntilAutoPause=600` |
| Production, or `auto_pause` false | `MinCapacity=0.5,MaxCapacity=<target.acu_max>` |
| Provisioned model | No scaling flag; pass `--db-instance-class <class>` on the instance call instead of `db.serverless` |

The pause delay is 600 seconds because the minimum is 300 seconds and a shorter delay pauses the cluster between short test runs. The awake hours in the plan do not depend on it. With a minimum of 0, the first request after a pause gets a resume error and must retry (`shared/troubleshooting.md` § DatabaseResumingException).

**Administrator password.** RDS creates and rotates the secret (`rds!cluster-...`) because of `--manage-master-user-password`. Never print or paste its value. Pass its ARN by reference, read with `aws rds describe-db-clusters --db-cluster-identifier <app> --query 'DBClusters[0].MasterUserSecret.SecretArn' --output text`. The hand-made secret with a secure password prompt stays as the alternative: see `phases/mobilize/mobilize-replication.md` § Step 1: Create Secrets in AWS Secrets Manager. This administrator secret is for the migration and for administration only. The application never gets it: the app uses the role in Application database role below.

**Describe before retry.** A create call in this shell can return exit -1 with no output although it succeeded. After any create or enable call that gives no clear answer, run the matching `describe-*` command first, and call create again only if the resource is absent.

**Tags.** Every resource the agent creates carries `Project=<project-tag>`. RDS tags the managed secret itself, so the agent does not tag it.

**After provisioning.** Continue with Check extensions on the cluster below, then Post-Provisioning Configuration, then the schema steps.
Record in `mobilize-results.json` under `resources` and `decisions.target` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### Express configuration with the internet access gateway

The recipe above creates a private traditional cluster in the user's VPC. It is the cluster this skill creates unless the user chooses otherwise. Aurora PostgreSQL express configuration with VPC networking is a documented alternative: name the subnet group and the security group yourself, and the cluster then behaves like a normal VPC cluster. The express configuration with the internet access gateway is different, and the skill offers it only as an explicit, opt-in choice for a user who wants a public, IAM-only cluster. It is never a workaround for a failed connection and never pre-selected.

Facts, with tags (pages read 2026-12-16 and 2026-12-17; observations on Aurora PostgreSQL 17.9 on 2026-12-16):

- A cluster uses either VPC networking or the internet access gateway. The page says it does not use both at the same time and does not have both turned off [documented: [express configuration](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/CHAP_GettingStartedAurora.AuroraPostgreSQL.ExpressConfig.html)].
- A gateway cluster reported no subnet group, no security group and no network type. `describe-db-clusters` showed `InternetAccessGatewayEnabled` true and `VPCNetworkingEnabled` false. The instance showed `PubliclyAccessible` false, and its endpoint answered a TCP connection and a PostgreSQL SSL request from the internet [observed].
- A `modify-db-instance` call that set `PubliclyAccessible` to true on a gateway instance was rejected with `InvalidParameterCombination` (Amazon RDS requires `PubliclyAccessible` to be false when the internet access gateway is enabled). A call that set it to false was accepted and changed nothing [observed]. So `PubliclyAccessible` does not describe whether the endpoint is reachable from the internet on this kind of cluster. Check `InternetAccessGatewayEnabled` and `VPCNetworkingEnabled` in `describe-db-clusters` instead.
- `modify-db-cluster --enable-vpc-networking --no-enable-internet-access-gateway` moved a gateway cluster into a VPC. With no subnet group and no security group in the request, the cluster used the subnet group named `default` and the VPC's default security group, in a VPC whose subnets route to an internet gateway. `PubliclyAccessible` stayed false, and the endpoint resolved to a private address. In one move the gateway was off 19 seconds after the request and the cluster was available after about 27 seconds [observed]. The documentation says that until the move completes, an IAM principal with `rds-db:connect` can still connect through the gateway [documented: express configuration page].
- After the move, a `modify-db-instance` call that set `PubliclyAccessible` to true was accepted and the endpoint resolved to a public address after about 72 seconds. Setting it back to false returned the endpoint to a private address after about 41 seconds [observed]. `PubliclyAccessible` can be changed after creation on a cluster in a VPC [documented: [ModifyDBInstance](https://docs.aws.amazon.com/AmazonRDS/latest/APIReference/API_ModifyDBInstance.html)]. Turning it on is a separate change that needs the user's consent ("Consent before a public setting" in `references/shared/prerequisites-and-connectivity.md`).

Consent text before a gateway cluster is created or kept:

```text
"This creates an Aurora PostgreSQL express cluster on the internet access gateway. The cluster is not in a VPC, has no subnet group and no security group, and its endpoint answers connections from the internet. Access is controlled by IAM database authentication only (rds-db:connect, 15-minute tokens). PubliclyAccessible shows false on this kind of cluster and the API rejected a change to true (observed on 2026-12-16); the field does not describe whether the endpoint is reachable from the internet. Do you want a cluster that is reachable from the internet through the gateway? Please answer yes or no."
```

Consent text when the user asks to move it into a VPC:

```text
"Turning on VPC networking moves the cluster into a VPC with the same endpoint name. Connections from the internet through the gateway stop within about a minute. If you do not name a DB subnet group, Aurora uses the account's default subnet group and the VPC's default security group; in an account with a default VPC these are public-type subnets. PubliclyAccessible is false after the move, so the cluster is reachable only from inside the VPC or networks connected to it. Name the subnet group and the security group yourself, and choose a subnet group with a subnet in every Availability Zone of the Region. Making the instance public afterwards is a separate change that needs your consent."
```

DMS as the writer to a gateway cluster. When an AWS DMS 3.6.1 endpoint targets an Aurora express cluster that has the internet access gateway on, with `AuthenticationMethod=iam`, `test-connection` returned `FATAL: PAM authentication failed for user "<user>"` on two clusters, for the cluster administrator user and for a dedicated `rds_iam` user, with `require`, `verify-ca` and `verify-full`, and with the cluster, instance and reader endpoint names (observed on DMS 3.6.1 on 2026-12-16; cause not identified). A `psql` token generated by the AWS CLI, also from a role session with the DMS session name and policy, logged in through the same gateway. The [DMS IAM page](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Endpoints.Creating.IAMRDS.html) and the express configuration page do not describe this case. For a DMS target, use the private traditional cluster or an express cluster with VPC networking, where the same DMS settings passed (observed on DMS 3.6.1 on 2026-12-16). Offer the gateway option only when the user does not need DMS to write to it. A user who builds IAM tokens by hand needs the exact cluster, instance or reader endpoint name and port 5432: with `psql`, tokens signed for another host or port were rejected (observed on 2026-12-16).

### Check extensions on the cluster

Assess labels each extension from the AWS documentation (or from the fixed fallback list when no documentation tool was available). Once the cluster is available, and before any copy or schema step, ask the target which extensions it can install. Reading the catalog changes nothing. The target result overrides the documentation.

Data API form (use the `data_api` helper from `phases/migrate/migrate-small-copy.md` section 10 in place of `aws rds-data`, so a `DatabaseResumingException` is retried while the cluster resumes; when the whole retry budget still ends with that error, run the helper again). The rows come back in `formattedRecords`:

```bash
aws rds-data execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$SECRET_ARN" --database "$DB_NAME" --sql "SELECT name, default_version, installed_version FROM pg_available_extensions ORDER BY name" --format-records-as JSON
```

When the Data API is off, run the same query with `psql`. Hold the connection string in an environment variable and never echo it:

```bash
# TARGET_DATABASE_URL is the conninfo of "TLS to Aurora": sslmode=verify-full sslrootcert=global-bundle.pem
psql "$TARGET_DATABASE_URL" -c "SELECT name, default_version, installed_version FROM pg_available_extensions ORDER BY name;"
```

Compare the `name` column with every entry of `extensions[]` in `source-inventory.json`:

| Assess label | On the cluster | What to do |
| ------------ | -------------- | ---------- |
| `compatible` | Listed | Keep it. Set `aurora_source` to `cluster`. |
| `compatible` | Missing | Stop the copy for that extension. Relabel it `unsupported`, set `aurora_source` to `cluster`, tell the user, and ask what to do: drop the usage, use a replacement, or choose another target. |
| `unsupported` or `needs_review` | Listed | Report it as a finding. Ask before adding it. Relabel it `compatible` only after the user agrees. |
| `unsupported` or `needs_review` | Missing | Confirm `unsupported` and set `aurora_source` to `cluster`. |

Write the result back to `source-inventory.json`: the `aurora` label and `"aurora_source": "cluster"` for every extension that was compared. An entry still waiting for the user's answer keeps its old `aurora_source`. Any difference from the Assess labels goes into the migration report. If the check cannot run (the cluster does not answer, or neither the Data API nor `psql` works), stop and ask. Do not fall back to the Assess labels.
Record in `mobilize-results.json` under `decisions.extensions` (`references/shared/stage-reports.md` § Record points).

### Post-Provisioning Configuration

After the cluster is available, configure the parameter group:

```sql
-- Recommended parameter group settings
-- rds.logical_replication = 1   (if Aurora will also act as a replication source later)
-- max_replication_slots = 10
-- max_wal_senders = 10
-- shared_preload_libraries = 'pg_stat_statements'
```

Install the extensions the schema needs, and only those that passed the check in Check extensions on the cluster (`aurora` is `compatible` and `aurora_source` is `cluster`), plus `pg_stat_statements` for tuning. Do not create `pgcrypto` or `uuid-ossp` unless the schema or the application uses them:

```sql
CREATE EXTENSION IF NOT EXISTS pg_stat_statements;
-- One line per extension that passed the cluster check and that the schema uses:
-- CREATE EXTENSION IF NOT EXISTS "<extension>";
```

Extension availability is decided by the cluster check above, not by a documentation search at this point.

### Security Group Configuration

A target reached only through the Data API needs no inbound rule (see Provision with the AWS CLI above). Otherwise the target security group must allow inbound TCP 5432 from:

- Application hosts (EC2, ECS, Lambda VPC)
- Source database IP range (for native logical replication)
- DMS replication instance subnet (if using DMS)

Record in `mobilize-results.json` under `resources` (`references/shared/stage-reports.md` § Record points).

## Schema Migration

### Export Schema from Source

No `pg_dump` route (an IPv6-only source with no IPv6 on this machine, or no source password in the agent's hands because the agent never asks for secrets in chat): use the read-only `schema-ddl` query in `phases/migrate/migrate-small-copy.md` section 3, or a bastion with IPv6. Foreign keys come from the query in section 4 of that file. Otherwise export the schema from the source database, excluding platform-specific schemas:

```bash
pg_dump -h <source-host> -U <source-user> -d <source-database> \
  --schema-only \
  --no-owner --no-acl \
  -F p -f schema.sql
```

Add `--exclude-table='*.awsdms_*'` to leave out tables created by earlier DMS tasks (names start with `awsdms_`). Add `-N <schema>` flags to exclude platform-specific schemas. Common exclusions by platform:

| Source Platform | Schemas to Exclude (`-N` flags) |
| --------------- | ------------------------------- |
| Supabase | `auth`, `storage`, `realtime`, `extensions`, `supabase_functions` |
| Neon | `neon` (if present) |
| On-premises | Any custom internal/admin schemas |

Example with Supabase exclusions:

```bash
pg_dump -h <source-host> -U <source-user> -d <source-database> \
  --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F p -f schema.sql
```

### Review and Apply Schema

Review `schema.sql` before applying — remove any platform-specific references, functions, or triggers that won't work on the target.

**Executing DDL against a private Aurora cluster** — Aurora is in a private VPC, so you need a method to reach it:

| Method | When to Use | How |
| ------ | ----------- | --- |
| **Aurora Data API** (recommended for agent) | Default — agent runs DDL directly, no VPC needed. Works with private subnets. | `aws rds-data execute-statement` — use transactions for multi-statement. Enable with `aws rds enable-http-endpoint --resource-arn <arn>` |
| **EC2 bastion + SSM** (recommended for large schemas) | Scripts exceeding Data API's 45-second timeout or needing `psql -f` | Agent provisions t4g.nano, runs psql -f schema.sql via SSM, terminates after |
| **RDS Console integrated CloudShell** (recommended for manual) | When user prefers manual control | RDS Console → select cluster → Connect → integrated CloudShell with pre-configured connection |
| **CloudShell VPC environment** (manual alternative) | When RDS console CloudShell is unavailable | CloudShell → "+" → Create VPC environment in Aurora's VPC/subnet |

**Agent decision logic for Method B execution:**

1. For simple DDL (individual statements, < 45s each): use Data API directly (`aws rds-data execute-statement`). Use transactions for multi-statement sequences.
2. For large schema files or complex scripts: use EC2 bastion + SSM (full psql, no timeout limits).
3. If user prefers manual: direct them to RDS Console → select Aurora cluster → Connect button → integrated CloudShell.

**EC2 bastion approach.** The bastion creation (instance, instance role, instance profile, security group, subnet and image choice) and the `verify-full` test through it are documented and not tested in this project, and this file gives no create recipe for it. Ask the user which way to reach the cluster before you offer it. If the `aws-core` secret hook denies the command below, follow the note under rule 1 in `references/shared/behavioral-rules.md`. Applying a schema with `psql` through a bastion, once one exists:

```bash
# Agent provisions a t4g.nano in Aurora's VPC, uploads schema.sql via SSM, runs psql:
aws ssm send-command \
  --instance-ids <bastion-instance-id> \
  --document-name "AWS-RunShellScript" \
  --parameters commands='["export PGPASSWORD=$(aws secretsmanager get-secret-value --secret-id <rds-secret-id> --region <region> --query SecretString --output text | python3 -c \"import sys,json; print(json.load(sys.stdin)[\\\"password\\\"])\") && curl -fsSo /tmp/global-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem && psql \"host=<target-endpoint> port=5432 dbname=<database-name> user=postgres sslmode=verify-full sslrootcert=/tmp/global-bundle.pem\" -f /tmp/schema.sql"]'
```

**CloudShell approach (manual):**

```bash
# In RDS Console integrated CloudShell or CloudShell VPC environment:
curl -fsSo /tmp/global-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem
export PGPASSWORD=$(aws secretsmanager get-secret-value \
  --secret-id '<rds-secret-id>' --region <region> \
  --query SecretString --output text | python3 -c "import sys,json; print(json.load(sys.stdin)['password'])")

psql "host=<target-endpoint> port=5432 dbname=<database-name> user=postgres sslmode=verify-full sslrootcert=/tmp/global-bundle.pem" -f schema.sql
```

### Application database role

Run this section when the app reaches Aurora through the Data API or connects directly with a driver, after Decision 12 in `phases/mobilize/mobilize.md` has been answered. Skip it when no application connects to the new cluster in this run.

The application never gets the `postgres` administrator secret that RDS manages. That user owns the restored tables, and a table owner normally bypasses row-level security, as do superusers and roles with the `BYPASSRLS` attribute ([PostgreSQL: Row Security Policies](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), read 2026-12-17). Row-level security policies would therefore not apply to an app that connects as the administrator. The application role is a role that is not the table owner and has `NOBYPASSRLS`, so the policies apply to it.

**When to run it.** The grants name existing tables, so run this section once the tables exist: after the schema is applied (Methods B and C), or after the DMS full load for Method A, because `DROP_AND_CREATE` re-creates the tables without their grants. Repeat the grants after any step that re-creates a table. The checks of the role and of row-level security need rows to compare, so when the data is copied later, run check 2 again after the data load (`phases/migrate/migrate.md`) and record it as `not checked` until then.

**Inputs.** `<app>_app` is the role name (lower-case letters, digits and underscores). `<schemas>` are the schemas the app uses, read from `source-inventory.json` (usually `public`). `$CLUSTER_ARN` and `$DB_NAME` are the cluster and database. `$ADMIN_SECRET_ARN` is the managed administrator secret from `describe-db-clusters` (`MasterUserSecret.SecretArn`), used here only to create and grant. `$APP_SECRET_ARN` is the secret of the application role. Run each Data API call through the `data_api` helper from `phases/migrate/migrate-small-copy.md` section 10, one statement per call.

**If the user provides the role** (`decisions.app_role.source` is `user_provided`): ask for the ARN of its secret only, never the password, and never in chat. Run the checks below with that secret. When a check names a missing permission, follow the permission rule below. Record the role as `reused`.

**If the skill creates the role** (`decisions.app_role.source` is `skill_created`): show this consent text and wait for an explicit yes. Creating a role and a secret is a write.

```text
"I will create these in <region> on account <account-alias-or-id>:
- a database role <app>_app: LOGIN, no superuser, no CREATEDB, no CREATEROLE, NOBYPASSRLS, and not the owner of any table
- a Secrets Manager secret <app>/<app>_app that holds the role's username and a generated password
- grants for that role on the schemas <schemas>: USAGE on the schemas, SELECT, INSERT, UPDATE and DELETE on their tables, USAGE and SELECT on their sequences
The secret is tagged Project=<project-tag> and costs the Secrets Manager per-secret monthly price plus API calls (current rate from the Pricing MCP).
To remove them later you run: the SQL DROP OWNED BY <app>_app, then DROP ROLE <app>_app, and aws secretsmanager delete-secret --secret-id <app>/<app>_app --recovery-window-in-days 7.
Shall I go ahead?"
```

**Step 1. Generate the password into private files.** The password is generated here. It is never asked for in chat, never printed and never passed as the value of a command argument. `get-random-password` leaves out punctuation, so the value is safe inside the SQL literal:

```bash
umask 077
WORK_DIR="$(mktemp -d)"
APP_PW="$(aws secretsmanager get-random-password --password-length 32 --exclude-punctuation --query RandomPassword --output text)"
printf '{"username":"%s","password":"%s"}' "<app>_app" "$APP_PW" > "$WORK_DIR/secret-string"
printf "CREATE ROLE <app>_app LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '%s'" "$APP_PW" > "$WORK_DIR/create-role-statement"
unset APP_PW
```

**Step 2. Create the secret** from the file (the `file://` form keeps the value out of the argument list). The Data API reads the credentials from a secret that holds the `username` and `password` of the database role ([Authorizing access to the Amazon RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.access.html), read 2026-12-17):

```bash
aws secretsmanager create-secret --name "<app>/<app>_app" --description "Application database role for <app>" --secret-string "file://$WORK_DIR/secret-string" --tags Key=Project,Value=<project-tag> --query ARN --output text
```

**Step 3. Create the role** with the administrator secret, from the file, then remove both files. `CREATE ROLE` sends the password in the statement text, and the PostgreSQL documentation notes that such a password can be logged in the client history or the server log ([PostgreSQL: CREATE ROLE](https://www.postgresql.org/docs/current/sql-createrole.html), read 2026-12-17). Tell the user this in one line. A user who wants no password in any log can create the role themselves (Decision 12, "provide a role").

```bash
data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$ADMIN_SECRET_ARN" --database "$DB_NAME" --sql "file://$WORK_DIR/create-role-statement"
rm -f "$WORK_DIR/secret-string" "$WORK_DIR/create-role-statement" && rmdir "$WORK_DIR"
```

**Step 4. Grant the role what the app needs**, one statement per call, for each schema in `<schemas>`. Announce each grant before you run it. The role is not given ownership, a membership in another role or a blanket privilege grant:

```sql
GRANT USAGE ON SCHEMA <schema> TO <app>_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA <schema> TO <app>_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA <schema> TO <app>_app;
```

Grants cover the tables that exist now. Default privileges for tables created later (`ALTER DEFAULT PRIVILEGES IN SCHEMA <schema> GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO <app>_app`, which applies to objects created by the role that runs it) are set only when the user wants them.

**Verify the role** with the role's own secret (`$APP_SECRET_ARN`) through the Data API. Run all three checks and record each result:

**Check 1. Identity.** The row must show the application role, `false` and `false`. Also check that the role owns no table:

```bash
data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$APP_SECRET_ARN" --database "$DB_NAME" --sql "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user" --format-records-as JSON
data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$APP_SECRET_ARN" --database "$DB_NAME" --sql "SELECT count(*) AS owned_tables FROM pg_tables WHERE tableowner = current_user" --format-records-as JSON
```

**Check 2. Row-level security applies.** List tables that have a policy (`SELECT schemaname, tablename FROM pg_policies LIMIT 5`, with the administrator secret). On one of them, run `SELECT count(*) FROM <schema>.<table>` with the administrator secret and again with the application role secret. The two counts must differ, because the owner bypasses the policy and the role does not. When no table has a policy, when the table has no rows yet, or when both counts are equal, the check does not show that policies apply: record it as `not checked` with that reason, and say so to the user.

**Check 3. Reads and writes work.** On a table the app writes, open a transaction, run one insert, update, select and delete on a row the skill builds from the table definition (values that satisfy its NOT NULL, check and foreign key rules), then roll the transaction back. On a table with a row-level security policy, the row must satisfy the policy (set the session variable the policy reads with `SET LOCAL`, as the app does), because the policy also checks inserts and updates. Run the rollback in every case, including after an error. A rolled-back insert still uses up a sequence value; Decision 11 resets sequences at cutover.

```bash
TX_ID="$(aws rds-data begin-transaction --resource-arn "$CLUSTER_ARN" --secret-arn "$APP_SECRET_ARN" --database "$DB_NAME" --query transactionId --output text)"
data_api execute-statement --resource-arn "$CLUSTER_ARN" --secret-arn "$APP_SECRET_ARN" --database "$DB_NAME" --transaction-id "$TX_ID" --sql "<one INSERT, UPDATE, SELECT or DELETE per call>"
aws rds-data rollback-transaction --resource-arn "$CLUSTER_ARN" --secret-arn "$APP_SECRET_ARN" --transaction-id "$TX_ID"
```

When no valid row can be built without the user's data, record check 3 as `not checked` with the reason and ask the user to run one write through the app.

**Record it.** Write `decisions.app_role` to `preferences.json` (`references/shared/intake-catalog.md`): the `source` and the secret ARN, never a value. In `mobilize-results.json` add one `resources` entry for the role and one for the secret, each with its `delete_command` (the `DROP OWNED BY` and `DROP ROLE` calls for the role, `aws secretsmanager delete-secret` for the secret), and one `connectivity_checks` row of kind `other` for each check (`references/shared/stage-reports.md` § Record points). The role entry uses the type `db-role`, so it is not counted as the target database:

```json
{
  "type": "db-role",
  "name": "<app>_app",
  "purpose": "Application role for the Data API, not the administrator user",
  "monthly_cost_usd": 0,
  "cost_basis": "A database role has no charge",
  "delete_command": "aws rds-data execute-statement --resource-arn <cluster-arn> --secret-arn <admin-secret-arn> --database <database-name> --sql \"DROP OWNED BY <app>_app\" && aws rds-data execute-statement --resource-arn <cluster-arn> --secret-arn <admin-secret-arn> --database <database-name> --sql \"DROP ROLE <app>_app\"",
  "state": "created",
  "status": "verified",
  "source": "Data API identity check with the role secret",
  "detail": ""
}
```

**Permission problems.** When the Data API or PostgreSQL returns a permission error (for example `permission denied for table <name>`, or AccessDenied from Secrets Manager or `rds-data`), name the action that failed and the permission that is missing, tell the user in one line, and add the smallest scoped grant for the object named in the error. Announce each `GRANT` or policy change before you run it. The user approved adding the permissions the work needs as the baseline, so one scoped grant does not need a new question. Never fall back to the `postgres` user or the administrator secret to get past the error. Ask first when the fix needs more than the object in the error, for example `BYPASSRLS`, a role membership, ownership of a table, or a wildcard policy.

### Verify Schema Migration

Run the read-only `schema-parity` statement from `phases/migrate/migrate-small-copy.md` section 9 on the source and on Aurora, and compare the seven counts. It counts only ordinary tables from `pg_class` (`relkind = 'r'`) and leaves out tables named `awsdms_*`, so DMS leftovers on the source and the views and functions that `pg_stat_statements` adds on the target do not change the result. A raw count of everything in `public` is not a parity check: equal table counts can hide different index, function and sequence counts. Compare functions and triggers by name, without the `awsdms_*` names and without objects an extension owns.
Record in `mobilize-results.json` under `schema.applied`, `schema.parity` and `schema.skipped` (`references/shared/stage-reports.md` § Record points).

### Method A: Let DMS Create Tables (Recommended for Simple Schemas)

When using DMS with a simple schema (no CHECK constraints, no custom ENUM types, no partitions, no triggers), let DMS create the tables automatically during full load. This is the easiest and most reliable path — no separate schema migration step, no need to connect to private Aurora for DDL.

**How it works:**

1. Set `TargetTablePrepMode: DROP_AND_CREATE` in the DMS task settings (Decision 5 in `mobilize.md`; `TRUNCATE_BEFORE_LOAD` only for tables that no foreign key references)
2. DMS creates tables with columns and primary keys during full load
3. No additional schema objects to manage — Method A is only for schemas with columns and PKs

**What DMS creates automatically:**

- Tables with correct column names and data types
- Primary key constraints

**What DMS does NOT create:**

- Secondary indexes, CHECK constraints, UNIQUE constraints, foreign keys, triggers, defaults, sequences
- If your schema needs ANY of these → use Method B instead (see Decision 1)

**When NOT to use Method A** (use Method B instead):

- Schema has ANY foreign keys, CHECK constraints, or UNIQUE constraints (DMS doesn't create these)
- Schema has ENUM types or custom domains (DMS maps ENUMs to VARCHAR)
- Schema has partitioned tables (must pre-create partition structure — see Scenario C)
- Schema has secondary indexes you want to preserve (DMS only creates PKs)
- You need column defaults (e.g., `DEFAULT gen_random_uuid()`) — DMS doesn't preserve these
- Schema has triggers (create only after cutover — see Decision 8 Reference)

### Schema Migration Scenarios (Method B — Pre-Create Schema)

Schema migration complexity varies. Use the appropriate approach based on your schema characteristics:

**Scenario A: Simple schema — no partitions, no custom types, no complex dependencies:**

Single `pg_dump --schema-only` export and `psql -f` import. This is the default path. Every `psql` and `pg_restore` example against Aurora in this file uses the conninfo of "TLS to Aurora" in `references/shared/prerequisites-and-connectivity.md` (`sslmode=verify-full`, `sslrootcert=global-bundle.pem`; download the bundle into the working directory first).

```bash
pg_dump -h <source> -U postgres -d <db> --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F p -f schema.sql
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -f schema.sql
```

**Scenario B: Schema with ENUM types or custom domains:**

ENUM types and custom domains must exist before tables that reference them. If `pg_dump` orders them correctly (it usually does), Scenario A works. If not:

```bash
# Step 1: Extract and create types first
pg_dump -h <source> -U postgres -d <db> --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F p -f schema.sql

# Step 2: Extract just the type definitions
grep -E "^CREATE TYPE" schema.sql > types.sql
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -f types.sql

# Step 3: Apply full schema (types already exist, will get "already exists" notices — safe to ignore)
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -f schema.sql
```

**Scenario C: Schema with partitioned tables:**

**Preferred approach: Create partitioned table structure on target first, then let DMS + PostgreSQL partition routing handle data placement.**

DMS (version 2.4.3+) supports migrating to native PostgreSQL partitioned tables. When the partitioned table structure exists on the target, DMS inserts into the parent table and PostgreSQL's partition routing automatically places rows in the correct child partition. No special DMS configuration is needed.

Steps:

1. Export partition DDL from source (parent table + child partitions with bounds)
2. Create the partitioned structure on the target (parent + all partitions)
3. Create indexes on each partition (not the parent)
4. Run DMS with `TargetTablePrepMode: DO_NOTHING` — DMS inserts into the parent, PG routes to partitions

```sql
-- List partitioned tables and their partitions (run on source to discover structure)
SELECT parent.relname AS parent_table, child.relname AS partition_name
FROM pg_inherits
JOIN pg_class parent ON pg_inherits.inhparent = parent.oid
JOIN pg_class child ON pg_inherits.inhrelid = child.oid
WHERE parent.relkind = 'p'
ORDER BY parent.relname, child.relname;

-- Example: Create partitioned table on target
CREATE TABLE partition_schema.my_table (
  id bigint NOT NULL,
  data text,
  created_at timestamptz NOT NULL
) PARTITION BY RANGE (created_at);

-- Create partitions with correct bounds
CREATE TABLE partition_schema.my_table_2024 PARTITION OF partition_schema.my_table
  FOR VALUES FROM ('2024-01-01') TO ('2025-01-01');
CREATE TABLE partition_schema.my_table_2025 PARTITION OF partition_schema.my_table
  FOR VALUES FROM ('2025-01-01') TO ('2026-01-01');

-- Create indexes on each partition
CREATE INDEX ON partition_schema.my_table_2024 (id);
CREATE INDEX ON partition_schema.my_table_2025 (id);
```

Reference: [Migrate to native partitioned tables in PostgreSQL 10 using AWS DMS](https://aws.amazon.com/blogs/database/migrate-to-native-partitioned-tables-in-postgresql-10-using-aws-database-migration-service/)

Alternative approaches (less preferred):

- **pg_dump per partitioned table**: If downtime is acceptable, use `pg_dump -t <table>` for each partitioned table instead of DMS.

**Scenario D: Schema with foreign keys and DMS full load:**

**Preferred approach**: Include FKs in the pre-created schema and use `AfterConnectScript: "SET session_replication_role = 'replica';"` on the DMS target endpoint. This bypasses FK checks during both full load and CDC — no need to drop/recreate FKs. See Decision 1 (Foreign keys section) and Decision 6 (Reference) for details.

**Fallback** (only if `AfterConnectScript` is not applicable): Manually drop FKs before full load, re-add after at `StopTaskCachedChangesApplied`:

```bash
# Generate drop FK script
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -c "
  SELECT 'ALTER TABLE ' || conrelid::regclass || ' DROP CONSTRAINT ' || conname || ';'
  FROM pg_constraint WHERE contype = 'f';" -t -o drop_fks.sql

# Generate re-add FK script (save for after load)
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -c "
  SELECT 'ALTER TABLE ' || conrelid::regclass || ' ADD CONSTRAINT ' || conname || ' ' || pg_get_constraintdef(oid) || ';'
  FROM pg_constraint WHERE contype = 'f';" -t -o add_fks.sql

# Drop FKs → run DMS full load → stop at StopTaskCachedChangesApplied → re-add FKs
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -f drop_fks.sql
# ... DMS full load runs ...
psql "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" -f add_fks.sql
```

**Scenario E: Large schema with many dependencies — use pg_restore TOC reordering:**

For complex schemas where object creation order matters:

```bash
# Step 1: Export in custom format
pg_dump -h <source> -U postgres -d <db> --schema-only --no-owner --no-acl \
  -N auth -N storage -N realtime -N extensions -N supabase_functions \
  -F c -f schema.backup

# Step 2: Generate table of contents (TOC)
pg_restore --list schema.backup > toc.list

# Step 3: Edit toc.list to reorder objects (move types before tables, tables before FKs, etc.)
# Lines starting with ; are comments. Reorder or remove lines as needed.

# Step 4: Restore using the reordered TOC
pg_restore --no-owner --no-acl --use-list=toc.list -d "host=<target-endpoint> port=5432 dbname=<db> user=postgres sslmode=verify-full sslrootcert=global-bundle.pem" schema.backup
```

This gives full control over object creation order and is the most flexible approach for complex schemas.

### Migration Branch for Application Refactoring

Before starting application code refactoring (e.g., replacing Supabase SDK with direct PostgreSQL), create a dedicated migration branch:

```bash
git checkout -b migration/aurora-refactor
```

This keeps migration changes isolated from ongoing feature development and allows:

- Easy rollback if the migration is delayed
- Parallel development on the main branch
- Clean PR/CR review of all migration-related code changes
- Testing the refactored app against Aurora without affecting the main branch

**The actual refactoring work is done during the Migrate phase** — see `references/phases/migrate/migrate-cutover.md` → "Application Code Refactoring & Testing" for the full workflow. During Mobilize, only create the branch and optionally plan the refactoring approach by reading `references/shared/feature-mapping-app-refactor.md` → "Application Code Refactoring".
