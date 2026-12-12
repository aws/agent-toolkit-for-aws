> Part 3 of 3 of this playbook (the file is split to keep each phase load under budget). File map: [shared/README.md](../../shared/README.md).

## ENUM Types (DMS Requirement)

If using DMS, ENUM types must exist on the target before migration. DMS does not create or migrate ENUM types.

```sql
-- On source: list all ENUM types and their values
SELECT t.typname, e.enumlabel
FROM pg_type t
JOIN pg_enum e ON t.oid = e.enumtypid
ORDER BY t.typname, e.enumsortorder;
```

Recreate each ENUM on the target manually before starting DMS tasks.

## Source Database Configuration

### Enable Logical Replication on Source

The source database must have `wal_level = logical` and sufficient replication slots/senders. Configuration method varies by platform:

| Source Platform | How to Enable Logical Replication |
| --------------- | --------------------------------- |
| Supabase | Supabase CLI: `supabase --experimental --project-ref <ref> postgres-config update --config max_replication_slots=10` (see `references/shared/feature-mapping-platform.md` → "Supabase CLI Replication Configuration" for full commands) |
| Neon | Neon Dashboard → Project Settings → enable logical replication (Pro/Scale plans) |
| On-premises | Edit `postgresql.conf`: `wal_level = logical`, `max_replication_slots = 10`, `max_wal_senders = 10`; restart PostgreSQL |

### Replication Parameters

Ensure these parameters are set on the source:

```
max_replication_slots = 10    (or higher, based on number of subscriptions/DMS tasks)
max_wal_senders = 10          (or higher)
wal_sender_timeout = 0        (prevents timeout during large initial copy)
max_slot_wal_keep_size = 4GB  (prevents unbounded WAL growth)
max_wal_size = 2GB            (allows larger WAL segments for replication)
```

### Verify Source Configuration

```sql
SELECT name, setting, context, pending_restart
FROM pg_settings
WHERE name IN ('wal_level', 'max_replication_slots', 'max_wal_senders',
               'wal_sender_timeout', 'max_slot_wal_keep_size', 'max_wal_size');
```

`wal_level` must show `logical`. If `pending_restart` is `on` for any parameter, the source database needs a restart before replication will work.

## Native Logical Replication Setup

Use this path when all target tables have primary keys and native replication is the preferred approach. For an IPv6-only source the online route is DMS in dual-stack mode (§ AWS DMS Setup) or this path over the IPv4 add-on; a direct Aurora subscription to an IPv6-only publisher is covered by Verification status in `references/shared/prerequisites-and-connectivity.md`.

### Step 1: Create Publication on Source

```sql
-- Create publication for all tables in public schema
CREATE PUBLICATION source_to_target FOR ALL TABLES IN SCHEMA public;

-- Or create for specific tables
CREATE PUBLICATION source_to_target FOR TABLE public.table1, public.table2, public.table3;
```

### Step 2: Create Replication Slot on Source

```sql
SELECT pg_create_logical_replication_slot('migration_slot', 'pgoutput');
```

### Step 3: Verify Publication and Slot

```sql
-- Verify publication
SELECT pubname, puballtables, pubinsert, pubupdate, pubdelete FROM pg_publication;

-- Verify tables in publication
SELECT schemaname, tablename FROM pg_publication_tables WHERE pubname = 'source_to_target';

-- Verify replication slot
SELECT slot_name, plugin, slot_type, active FROM pg_replication_slots;
```

### Step 4: Create Subscription on Target

```sql
CREATE SUBSCRIPTION migration_sub
CONNECTION 'host=<source-host> user=<source-user> password=<source-password> dbname=<source-database>'
PUBLICATION source_to_target
WITH (copy_data = true, create_slot = false, slot_name = 'migration_slot');
```

Key parameters:

- `copy_data = true` — copies existing data before streaming changes
- `create_slot = false` — uses the slot created in Step 2
- `slot_name` — references the slot from Step 2

### Step 5: Verify Replication is Active

```sql
-- On source: check active replication connections
SELECT pid, usename, application_name, client_addr, state,
  sent_lsn, write_lsn, flush_lsn, replay_lsn
FROM pg_stat_replication;

-- On target: check subscription status
SELECT subname, subenabled, subslotname
FROM pg_stat_subscription;
```

If replication is active, the source will show a row in `pg_stat_replication` with `state = 'streaming'` and the target will show the subscription as enabled.

### Platform-Specific Notes for Native Replication

- **Supabase**: Steps 1–2 require write access — the agent provides SQL commands for the user to run in the Supabase SQL Editor or psql. The Supabase MCP server (read-only) cannot create publications or slots. See the Supabase-specific reference files (`references/shared/prerequisites-and-connectivity.md`, `references/shared/feature-mapping-platform.md`) for details.
- **Other managed platforms (for example Neon)**: Ensure logical replication is enabled at the platform level before running Steps 1–2.
- **On-premises**: Full control — run Steps 1–2 directly via psql.

## AWS DMS Setup (Fallback Path)

Use DMS for tables where native replication doesn't work (no primary key, unsupported types), when the source is IPv6-only, or when built-in validation is needed.

This section holds the only DMS create commands in the skill. Other files state the rules and point here.
After each create command, record the resource in `mobilize-results.json` under `resources` (`references/shared/stage-reports.md` § Record points).

> **Before you run any command**
>
> These four Mobilize decisions must be recorded in `preferences.json` under `decisions.dms`:
>
> - Decision 1, schema method (`schema_method`)
> - Decision 4, plugin (`plugin`)
> - Decision 5, target table prep mode (`target_prep_mode`)
> - Decision 6, foreign key bypass (`fk_bypass`)
>
> If any of them is not recorded, stop and apply the Mobilize decisions first (`references/phases/mobilize/mobilize.md`, Decisions 1, 4, 5 and 6, then "Record the DMS decisions"). Then run `python3 scripts/validate-artifacts.py --run-dir <dir> --skill supabase-to-aws` and fix every `RULE_VIOLATION`.
>
> The four rules: `decisions.dms` holds all four values and a reason for each; Method B needs `DO_NOTHING`; a source with foreign keys needs a bypass (`fk_bypass` is not `none`); Method A cannot create foreign keys and needs `DROP_AND_CREATE` or `TRUNCATE_BEFORE_LOAD`. If `scripts/validate-artifacts.py` is not present (standalone install), check these four rules by reading `preferences.json` yourself.

### What you need before the first command

- The recorded Mobilize decisions from the box above. Steps 4 and 5 use the plugin and the foreign key bypass. Decision 5 sets the task template in `references/phases/migrate/migrate.md` Path 3.
- Two secrets in Secrets Manager, one for the source and one for the target (Step 1).
- An IAM role that lets DMS read those two secrets (Step 1b).
- The route for the replication instance, from the connectivity decision in `references/shared/prerequisites-and-connectivity.md` ("DMS Replication Instance — Network Configuration"). **Route A**: IPv6-only source, public dual-stack instance, the user is asked first. **Route B**: source reachable over IPv4 with a NAT gateway in the DMS subnets, private instance. Each step below names the route it belongs to.
- A replication subnet group (Step 2): dual-stack public subnets for route A, private subnets with a NAT route for route B.
- A security group for the replication instance, and an inbound rule on the Aurora security group (Step 3a).
- The replication instance (Step 3b), then the source and target endpoints (Steps 4 and 5), then connection tests (Step 6).

Ask for the user's consent before each create call (behavioral rule 1 in `references/shared/behavioral-rules.md`). Print the matching delete command at the same time. In every command below, `<region>` and `<aws-region>` mean the same Region.

### Step 1: Create Secrets in AWS Secrets Manager

**IMPORTANT**: Do NOT pass passwords as plaintext in CLI commands — they will be visible in shell history. Use the secure input pattern below (works in both bash and zsh):

```bash
# Source credentials (password entered interactively, hidden from terminal)
echo -n "Enter source DB password: " && read -s SOURCE_PASS && echo && \
aws secretsmanager create-secret \
  --name dms-source-<project-name> \
  --secret-string "{\"username\":\"<source-user>\",\"password\":\"$SOURCE_PASS\",\"host\":\"<source-host>\",\"port\":5432,\"dbname\":\"<source-database>\"}" \
  --region <aws-region> && \
unset SOURCE_PASS

# Target credentials (password entered interactively, hidden from terminal)
echo -n "Enter target DB password: " && read -s TARGET_PASS && echo && \
aws secretsmanager create-secret \
  --name dms-target-<project-name> \
  --secret-string "{\"username\":\"<target-user>\",\"password\":\"$TARGET_PASS\",\"host\":\"<target-endpoint>\",\"port\":5432,\"dbname\":\"<database-name>\"}" \
  --region <aws-region> && \
unset TARGET_PASS
```

Alternative: Create secrets via the AWS Console (Secrets Manager → Store a new secret → Other type of secret) to avoid CLI entirely.

What the secret must hold. Each secret is a JSON object with `username`, `password`, `host` and `port`. The AWS documentation calls these the minimum members and says DMS ignores any other member ([Using secrets to access DMS endpoints](https://docs.aws.amazon.com/dms/latest/userguide/security_iam_secretsmanager.html), read 2026-10). The `dbname` member above is a note for people reading the secret. DMS does not use it. The same page says DMS does not allow these characters in endpoint passwords: `;.:+{}*&,%\`. Leave them out of the password.

What follows for the endpoint commands:

- With `SecretsManagerSecretId` and `SecretsManagerAccessRoleArn` set, DMS rejects `--server-name` and `--port`. The call fails with `InvalidParameterCombinationException`: give either username, password, server name and port, or the secret and its role. Host and port therefore live inside the secret.
- `--database-name` is still required. Without it the call fails with `InvalidParameterValueException` (the parameter must be provided and must not be blank).

**Aurora's cluster-managed secret cannot be the target secret.** The secret that Aurora manages for the cluster (`MasterUserSecret`, named `rds!cluster-...`) holds only a username and a password. The AWS documentation says it lacks the host and port that DMS needs, and recommends a new user and secret instead. It also rotates, so a DMS-format secret that copies its password stops matching after the next rotation. Pick one:

- Preferred: a dedicated migration user on the target, with its own secret. The user or the Data API runs the SQL, and the password comes from the secret, never from chat.
- Otherwise: copy the admin credentials into the DMS-format secret, tell the user that rotation will make it stale, and after any rotation update the secret (`aws secretsmanager put-secret-value`) and run Step 6 again.

```sql
CREATE ROLE <migration-user> LOGIN PASSWORD '<password-from-secret>';
GRANT USAGE, CREATE ON SCHEMA public TO <migration-user>;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO <migration-user>;
-- PostgreSQL 15 or later: lets the endpoint script set session_replication_role (Decision 6)
GRANT SET ON PARAMETER session_replication_role TO <migration-user>;
```

This grant list has not been run end to end. The tested run used the cluster admin user. After creating the role, run Step 6 and a small load before relying on it. The `GRANT SET ON PARAMETER` form comes from [How do I turn off foreign keys or triggers in RDS for PostgreSQL or Aurora PostgreSQL](https://repost.aws/knowledge-center/rds-postgresql-foreign-keys) (read 2026-10). That page says PostgreSQL 14 and earlier need `rds_superuser` instead. `CREATE` on the schema lets DMS create its control tables.

### Step 1b: Create the IAM Role That Lets DMS Read the Secrets

DMS reads the secrets through a role that you pass as `SecretsManagerAccessRoleArn`. Create it before the endpoints. The trust policy names the regional DMS service principal. The AWS documentation names only the regional principal ([Using secrets to access DMS endpoints](https://docs.aws.amazon.com/dms/latest/userguide/security_iam_secretsmanager.html), read 2026-10). The tested run also listed the global principal `dms.amazonaws.com`, so the recipe keeps both.

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": ["dms.<region>.amazonaws.com", "dms.amazonaws.com"]},
    "Action": "sts:AssumeRole"
  }]
}
```

Save it as `dms-secrets-trust.json`. The permission policy grants read access on exactly the two secrets from Step 1 and nothing else:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Action": ["secretsmanager:GetSecretValue", "secretsmanager:DescribeSecret"],
    "Resource": ["<source-secret-arn>", "<target-secret-arn>"]
  }]
}
```

Save it as `dms-secrets-policy.json`, then:

```bash
aws iam create-role \
  --role-name dms-secrets-<project-name> \
  --assume-role-policy-document file://dms-secrets-trust.json

aws iam put-role-policy \
  --role-name dms-secrets-<project-name> \
  --policy-name read-dms-secrets \
  --policy-document file://dms-secrets-policy.json

# Delete commands (print them at the consent step)
# aws iam delete-role-policy --role-name dms-secrets-<project-name> --policy-name read-dms-secrets
# aws iam delete-role --role-name dms-secrets-<project-name>
```

Notes from the AWS documentation page above:

- `GetSecretValue` is the permission DMS needs. The page lists `DescribeSecret` for a secret in another account. The recipe grants it on the same two secrets either way.
- If a customer-managed KMS key encrypts a secret, add `kms:Decrypt` and `kms:DescribeKey` on that key. The default Secrets Manager key needs no KMS statement.
- The IAM principal that runs `create-endpoint` and `modify-endpoint` needs `iam:GetRole` and `iam:PassRole` on this role, and `secretsmanager:DescribeSecret` on the secrets. DMS checks both.
- A replication instance in a private subnet needs a Secrets Manager interface VPC endpoint and the extra connection attribute `secretsManagerEndpointOverride=<endpoint DNS name>` on both endpoints, as documented on [Configuring AWS DMS secrets manager VPC Endpoint](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Advanced.Endpoints.secretsmanager.html) (read 2026-12-11). Route B needs it: create the endpoint with the user's consent (its security group allows port 443 from the replication instance security group, and the endpoint is in the instance's subnets), and add the attribute to the `--extra-connection-attributes` of Steps 4 and 5. Route A uses a publicly accessible instance in public subnets, which was not observed to need it.

### Step 2: Create DMS Subnet Group

Route A uses the dual-stack public subnets below. For route B, pass two or more private subnets in different Availability Zones instead (`<private-subnet-id-1> <private-subnet-id-2>`). Each one must have a route table whose default IPv4 route (the all-addresses destination) targets a NAT gateway. Check it first (read-only). Each row must show that destination and a `nat-` ID:

```bash
aws ec2 describe-route-tables --filters "Name=association.subnet-id,Values=<private-subnet-id-1>" \
  --query "RouteTables[*].Routes[?starts_with(NatGatewayId, 'nat-')].[DestinationCidrBlock,NatGatewayId]" --output text
```

If a subnet has no NAT route, stop and tell the user. Creating a NAT gateway is a paid write that needs the user's consent and a price from the pricing tool, never a figure from memory.

```bash
aws dms create-replication-subnet-group \
  --replication-subnet-group-identifier dms-subnet-group-<project-name> \
  --replication-subnet-group-description "PostgreSQL migration" \
  --subnet-ids <public-subnet-id-1> <public-subnet-id-2> \
  --region <aws-region>
```

Use at least two subnets in two Availability Zones. For a dual-stack instance, each subnet in the group needs an IPv6 CIDR block ([IP addressing and network types](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.IPAddressing.html), read 2026-10). The same page says DMS disables internet gateway access for the IPv6 endpoints of a private dual-stack instance. So this group uses public subnets with a `::/0` route to the internet gateway. That differs from the Aurora subnet group, which stays private. Check both facts first (read-only):

```bash
aws ec2 describe-subnets --subnet-ids <public-subnet-id-1> <public-subnet-id-2> \
  --query "Subnets[*].[SubnetId,AvailabilityZone,Ipv6CidrBlockAssociationSet[0].Ipv6CidrBlock]" --output text
aws ec2 describe-route-tables --filters "Name=association.subnet-id,Values=<public-subnet-id-1>" \
  --query "RouteTables[*].Routes[?DestinationIpv6CidrBlock=='::/0'].GatewayId" --output text
```

The decision tree is in "IPv6 and Dual-Stack Connectivity" in `references/shared/prerequisites-and-connectivity.md`.

### Step 3a: Create the Security Group for the Replication Instance

The replication instance needs its own security group with no inbound rules. Aurora then accepts connections from that group on port 5432.

```bash
aws ec2 create-security-group \
  --group-name dms-<project-name> \
  --description "DMS replication instance" \
  --vpc-id <vpc-id> \
  --region <aws-region>

aws ec2 authorize-security-group-ingress \
  --group-id <aurora-sg-id> \
  --protocol tcp --port 5432 \
  --source-group <dms-sg-id> \
  --region <aws-region>

# Delete commands (print them at the consent step)
# aws ec2 revoke-security-group-ingress --group-id <aurora-sg-id> --protocol tcp --port 5432 --source-group <dms-sg-id>
# aws ec2 delete-security-group --group-id <dms-sg-id>
```

The AWS documentation says a new security group starts with no inbound rules and with an outbound rule that allows all outbound traffic ([Security group rules](https://docs.aws.amazon.com/vpc/latest/userguide/security-group-rules.html), read 2026-10). The instance needs outbound access to the source on port 5432, to Aurora on port 5432 and to Secrets Manager on port 443. Confirm the outbound rules cover the source's address family before creating the instance (read-only). An IPv6-only source needs an IPv6 rule:

```bash
aws ec2 describe-security-groups --group-ids <dms-sg-id> \
  --query "SecurityGroups[0].IpPermissionsEgress" --region <aws-region>
```

In the tested run the instance reached Aurora over the VPC in dual-stack mode, and the source over IPv6.

### Step 3b: Create DMS Replication Instance

Check which classes and engine versions the Region can order (read-only):

```bash
aws dms describe-orderable-replication-instances --region <aws-region> \
  --query "OrderableReplicationInstances[].[ReplicationInstanceClass,EngineVersion]" --output text
```

Then create the instance with the command for your route. These two commands are the only replication instance commands in the skill. They differ only in the public access flag and the network type line. Always pass one of the two public access flags: the API default is a public instance ([CreateReplicationInstance](https://docs.aws.amazon.com/dms/latest/APIReference/API_CreateReplicationInstance.html), read 2026-12-11).

**Route A: IPv6-only source, public dual-stack instance.** This is the route the tested run used. Before the create call, tell the user that the instance gets a public address, why (a private dual-stack instance has no internet gateway access for its IPv6 endpoints, so an IPv6-only source needs the public instance), and that the alternative which keeps it private is the Supabase IPv4 add-on with route B. Create it only after the user agrees, and record the reason in the migration notes.

```bash
aws dms create-replication-instance \
  --replication-instance-identifier dms-instance-<project-name> \
  --replication-instance-class <instance-class> \
  --engine-version <engine-version> \
  --allocated-storage <gb> \
  --no-multi-az \
  --publicly-accessible \
  --network-type DUAL \
  --vpc-security-group-ids <dms-sg-id> \
  --replication-subnet-group-identifier dms-subnet-group-<project-name> \
  --region <aws-region>

# Delete command (print it at the consent step)
# aws dms delete-replication-instance --replication-instance-arn <instance-arn> --region <aws-region>
```

**Route B: source reachable over IPv4, NAT gateway in the DMS subnets, private instance.** AWS documents NAT gateway outbound routing for replication instances. No AWS page walks through a private instance that reaches an external public source, and we have not run this route, so tell the user it is untested and say that the connection tests in Step 6 decide whether it works. No public address is created.

```bash
aws dms create-replication-instance \
  --replication-instance-identifier dms-instance-<project-name> \
  --replication-instance-class <instance-class> \
  --engine-version <engine-version> \
  --allocated-storage <gb> \
  --no-multi-az \
  --no-publicly-accessible \
  --vpc-security-group-ids <dms-sg-id> \
  --replication-subnet-group-identifier dms-subnet-group-<project-name> \
  --region <aws-region>

# Delete command (print it at the consent step)
# aws dms delete-replication-instance --replication-instance-arn <instance-arn> --region <aws-region>
```

- `--publicly-accessible` (route A) gives the instance a public address so it can reach an IPv6-only source. `--no-publicly-accessible` (route B) keeps a private address. The setting cannot be changed after creation. With the wrong one, delete and recreate the instance. After creation, check `PubliclyAccessible` in the `describe-replication-instances` output against the route you chose.
- `--network-type DUAL` (route A) enables IPv4 and IPv6. Write the value in uppercase. `modify-replication-instance --network-type DUAL` changes it later (see "IPv6 and Dual-Stack Connectivity" in `references/shared/prerequisites-and-connectivity.md`). Route B leaves the option out for an IPv4 instance. The DMS pages list IPv4 as the supported type and dual-stack for IPv6 use ([Creating a replication instance](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.Creating.html), read 2026-12-11), and they do not state the default, so read `NetworkType` in the describe output.
- `--engine-version`: choose a version from the check above and record it in the migration notes. The API default is the latest available version, which can change between runs. The skill's steps were exercised on engine version 3.5.4, so use that when it is listed. Other versions have not been exercised. The validation failures table differs by version: DMS creates `awsdms_validation_failures_v2` on a PostgreSQL target from version 3.6.1 on, and `_v1` before that ([AWS DMS data validation](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html), read 2026-10).
- `--allocated-storage`: 20 GB is a sample for a small database. Raise it for a heavy full load, because changes that do not fit in memory and the task logs use this disk ([Selecting the best size for a replication instance](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.SizingReplicationInstance.html), read 2026-10).

Sizing. The AWS documentation lists the class memory in [Choosing the right replication instance](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.Types.html) (read 2026-10). Start from the smallest class that fits and watch CPU, free memory, free storage and IOPS.

| Situation | Class to start with | Why |
| --------- | ------------------- | --- |
| Small database, test run, light CDC | `dms.t3.small` (the sample, 2 vCPU, 2 GiB) | Burstable T3 class, lowest cost |
| Larger tables, several tasks in parallel | `dms.t3.medium` or `dms.t3.large` (4 or 8 GiB) | More memory for the caches. Parallel tasks and threads use CPU |
| Heavy CDC, many LOB columns, large databases | A memory-optimized R class, for example `dms.r6i.large` (16 GiB) | The sizing page says LOBs are processed in memory and a high change rate grows the caches |
| Compute-bound work | A C class, for example `dms.c6i.large` (4 GiB) | More CPU for the memory |

In one run, `CreateReplicationInstance` rejected `dms.t3.micro` with "Invalid ReplicationInstance class", and `dms.t3.small` was the smallest class that region could order. The class table in the docs lists a smaller class, so run the check above and do not assume.

Poll until the instance is ready before creating endpoints. Wait at intervals (see the table under Step 6), not in a tight loop:

```bash
aws dms describe-replication-instances \
  --filters Name=replication-instance-id,Values=dms-instance-<project-name> \
  --query "ReplicationInstances[0].ReplicationInstanceStatus" --output text --region <aws-region>
```

The status must be `available`.

### Step 4: Create Source Endpoint

```bash
aws dms create-endpoint \
  --endpoint-identifier dms-source-<project-name> \
  --endpoint-type source \
  --engine-name postgres \
  --database-name <source-database> \
  --ssl-mode require \
  --postgre-sql-settings file://source-settings.json \
  --extra-connection-attributes "pluginName=<plugin>;heartbeatEnable=true;heartbeatFrequency=5;mapBooleanAsBoolean=true" \
  --region <aws-region>
```

`<plugin>` is the value recorded for Decision 4 (`test_decoding` or `pglogical`). The command carries no `--server-name`, `--port`, `--username` or `--password`. `source-settings.json` holds only ARNs, never a password:

```json
{
  "SecretsManagerSecretId": "<source-secret-arn>",
  "SecretsManagerAccessRoleArn": "<dms-secrets-role-arn>"
}
```

After any `aws dms modify-endpoint`, run Step 6 again for that endpoint (see Step 6).

AWS DMS supports two logical decoding plugins: `test_decoding` and `pglogical`. If the `pglogical` extension is installed on the source database, DMS uses it by default. Otherwise, DMS uses `test_decoding`. You can override this behavior with the `pluginName` extra connection attribute.

### Choosing Between test_decoding and pglogical

| Plugin | Advantages | Best For |
| ------ | ---------- | -------- |
| `test_decoding` | Built into PostgreSQL, no extension install needed. Captures entire row for UPDATE/DELETE (useful for tables without PKs). | Platforms where pglogical is unavailable (Supabase, Neon). Migrations where all tables are part of CDC. Tables without primary keys. |
| `pglogical` | Filters non-CDC tables at the replication slot level — reduces WAL decoding overhead, network throughput, and DMS latency. | Migrations where only a subset of tables are part of CDC. Large databases with many non-migrated tables. Self-managed PostgreSQL, RDS PostgreSQL 9.6+, Aurora PostgreSQL (check extension availability for your version). |

Reference: [Comparison of test_decoding and pglogical plugins in Amazon Aurora PostgreSQL for data migration using AWS DMS](https://aws.amazon.com/blogs/database/comparison-of-test_decoding-and-pglogical-plugins-in-amazon-aurora-postgresql-for-data-migration-using-aws-dms/)

### Plugin Availability by Source Platform

| Source Platform | `test_decoding` | `pglogical` | Recommended Plugin |
| --------------- | --------------- | ----------- | ------------------ |
| Supabase | Yes (built-in) | No (extension not available) | `test_decoding` |
| Neon | Yes (built-in) | Check plan/version | `test_decoding` (safe default) |
| RDS PostgreSQL | Yes (built-in) | Yes (9.6+) | `pglogical` if not all tables are in CDC; `test_decoding` otherwise |
| Aurora PostgreSQL | Yes (built-in) | Yes (check extension availability for your version) | `pglogical` if not all tables are in CDC; `test_decoding` otherwise |
| On-premises | Yes (built-in) | Yes (install extension) | `pglogical` if not all tables are in CDC; `test_decoding` otherwise |

### Extra Connection Attributes

Set the `extra-connection-attributes` based on the chosen plugin (Decision 4):

```
pluginName=<plugin>;heartbeatEnable=true;heartbeatFrequency=5;mapBooleanAsBoolean=true
```

`<plugin>` is `test_decoding` or `pglogical`.

Key attributes:

- `pluginName` — `test_decoding` or `pglogical` (see tables above for platform availability and recommendation)
- `heartbeatEnable=true` — prevents replication slot WAL growth during idle periods
- `heartbeatFrequency=5` — heartbeat every 5 minutes
- `mapBooleanAsBoolean=true` — correct boolean type mapping (DMS defaults to `varchar(5)` without this). **Must be set on both source and target endpoints.**

**Plugin spelling.** The plugin can be set in two places. Use one, not both.

| Where | Spelling | Notes |
| ----- | -------- | ----- |
| Extra connection attribute string | `pluginName=test_decoding` (underscore) | Valid on an endpoint that uses a secret. The DMS task log showed the slot using `test_decoding` |
| `PluginName` member of `PostgreSQLSettings` | `test-decoding` (hyphen) or `pglogical` | The API model lists `no-preference`, `test-decoding` and `pglogical`. The user guide table of PostgreSQL source settings lists `pglogical` and `test_decoding` |

The steps in this skill use the attribute string. If you move the plugin into `source-settings.json`, remove it from the attribute string and use the spelling the API accepts.

### Step 4b: What DMS Writes to the Source

The source is read-only for the agent, but the DMS task is not. When the task starts, DMS writes to the source database through the endpoint user. Tell the user at the consent step, before the task exists:

- **Heartbeat table.** `heartbeatEnable=true` makes DMS create and update a heartbeat table in the schema set by `HeartbeatSchema` (default `public`). In the tested run it was `public.awsdms_heartbeat`. Its purpose is to keep the slot's `restart_lsn` moving ([PostgreSQL source endpoint settings](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Source.PostgreSQL.html), read 2026-10).
- **DDL audit objects.** With `CaptureDdls` at its default of true, DMS creates DDL-capture artifacts when the task starts, in the schema set by `DdlArtifactsSchema` (default `public`). The same page names an audit table `awsdms_ddl_audit`, an event trigger `awsdms_intercept_ddl` and a function. In the tested run `public.awsdms_ddl_audit` appeared on the source.
- **Privilege.** The endpoint user must be able to create these objects in the schema, and to use logical replication. For a self-managed source AWS lists a superuser for CDC. For an AWS-managed source it lists the `rds_superuser` and `rds_replication` roles. For a Supabase source the skill uses the `postgres` role (`references/shared/strategy-reference.md`).
- **Replication slot.** A full load plus CDC task holds a logical replication slot on the source while it exists. A slot that nothing reads keeps WAL on the source. The heartbeat runs only while a task is running, so a stopped task with its slot still in place can fill the source disk ([Why do I see high storage consumption on my source PostgreSQL database when I run an AWS DMS CDC task?](https://repost.aws/knowledge-center/dms-high-storage-consumption-postgresql), read 2026-10).

The agent does not create, drop or edit any of these. DMS writes them, and the user drops them after cutover. The cleanup steps are in `references/phases/migrate/migrate-cutover.md`.

### Step 5: Create Target Endpoint

```bash
aws dms create-endpoint \
  --endpoint-identifier dms-target-<project-name> \
  --endpoint-type target \
  --engine-name aurora-postgresql \
  --database-name <database-name> \
  --ssl-mode require \
  --postgre-sql-settings file://target-settings.json \
  --extra-connection-attributes "mapBooleanAsBoolean=true" \
  --region <aws-region>
```

`target-settings.json` holds the secret, the role and the foreign key bypass from Decision 6:

```json
{
  "SecretsManagerSecretId": "<target-secret-arn>",
  "SecretsManagerAccessRoleArn": "<dms-secrets-role-arn>",
  "AfterConnectScript": "SET session_replication_role = 'replica';"
}
```

Keep `AfterConnectScript` unless `decisions.dms.fk_bypass` is not `after_connect_script` (Decision 6). Omit it only in that case. The script contains single quotes, and the AWS CLI shorthand syntax rejects it (`Error parsing parameter '--postgre-sql-settings': Expected: ',', received: '''`). Use the JSON file with `file://`.

For RDS PostgreSQL targets, use `--engine-name postgres` instead of `aurora-postgresql`.

> **Important**: `mapBooleanAsBoolean=true` must be set on **both** the source and target endpoints for it to take effect. Without it on both sides, DMS maps PostgreSQL `boolean` to `varchar(5)`.

After any `aws dms modify-endpoint`, run Step 6 again for that endpoint (see Step 6).

### Step 6: Test Endpoint Connections

```bash
aws dms test-connection \
  --replication-instance-arn <replication-instance-arn> \
  --endpoint-arn <source-endpoint-arn> \
  --region <aws-region>

aws dms test-connection \
  --replication-instance-arn <replication-instance-arn> \
  --endpoint-arn <target-endpoint-arn> \
  --region <aws-region>
```

Poll `describe-connections` until both show `Status: successful`:

```bash
aws dms describe-connections \
  --filters Name=endpoint-arn,Values=<endpoint-arn> \
  --query "Connections[0].[Status,LastFailureMessage]" --output text --region <aws-region>
```

If a connection fails, check security groups, network ACLs, and credentials. On an endpoint that uses a secret, suspect the secrets role first: its trust policy (Step 1b), the two secret ARNs in its permission policy, and whether the secret's password still matches the database user (rotation).

**Editing an endpoint invalidates its connection test.** After `aws dms modify-endpoint`, `start-replication-task` fails with `InvalidResourceStateFault`: the connection test for the instance and the endpoint must be successful before the task starts. Run `test-connection` again for every modified endpoint and wait for `successful` before you start or reload a task.
Record in `mobilize-results.json` under `connectivity_checks` (`references/shared/stage-reports.md` § Record points). Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) and record start, finish and duration with `record-stage-result.py` when it ends; a time not taken stays Not recorded and is never estimated.

### What to expect (observed on one run)

These times were observed on one run with `dms.t3.small`. They are not guarantees. Poll with `describe-*` calls at intervals of 30 seconds or more, never in a tight loop, and do not conclude that something is stuck before the times below have passed.

| Step | Observed |
| ---- | -------- |
| Replication instance creation (`create-replication-instance` to `available`) | About 10 minutes |
| `stop-replication-task` to status `stopped` | 1 to 2 minutes |
| `modify-replication-task` | Needs a stopped task. The status passes through `modifying` |
| Validation with `ValidationQueryCdcDelaySeconds` at 180 | The first validation states are `Pending validation` and `Pending records`. A mismatch showed up about 7 minutes after the load finished |

The reload sequence (stop, truncate, reload, wait for table states) is in `references/shared/troubleshooting.md`.

## DMS Validation Setup

For databases > 100 GB, turn DMS validation on by default in the replication task settings. The example task in `references/phases/migrate/migrate.md` Path 3 enables it for any size, which matches the tested run:

```json
{
  "ValidationSettings": {
    "EnableValidation": true,
    "ThreadCount": 5,
    "PartitionSize": 10000,
    "FailureMaxCount": 10000,
    "TableFailureMaxCount": 1000,
    "ValidationQueryCdcDelaySeconds": 0
  }
}
```

> Note: `ValidationQueryCdcDelaySeconds` default is 0, and 0 is the value used in the tested run ([Data validation task settings](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Tasks.CustomizingTasks.TaskSettings.DataValidation.html), read 2026-10). The setting delays the first validation query on both sides for each CDC update, which can reduce contention when migration latency is high. Raise it (for example to 180 seconds) when the source is busy and CDC changes need time to apply before validation compares rows. A larger delay also postpones the first validation result (see "What to expect" above).

DMS writes validation failures to a control table on the target (`awsdms_validation_failures_v1`, or `_v2` from engine version 3.6.1). When a table shows `Mismatched records`, read that table yourself first. The schema depends on the task setting `ControlTablesSettings.ControlSchema`, so use the lookup and queries in [migrate.md Path 3 Step 4](../migrate/migrate.md#step-4-monitor-dms-validation) and the decoding steps in [DMS validation: Mismatched records](../../shared/troubleshooting.md#dms-validation-mismatched-records).

CloudWatch metrics to monitor:

- `ValidationSucceededRecordCount`
- `ValidationFailedOverallCount`
- `ValidationAttemptedRecordCount`
- `ValidationSuspendedOverallCount`
- `ValidationPendingOverallCount`

## Pilot Migration

### When to Run Pilots

**Recommended when:**

- Migrating 10+ databases (validate process before scale)
- Team lacks experience with native replication or AWS DMS
- Complex schemas, large data volumes, or special data types
- Need to establish migration duration baselines
- Testing hybrid approach (native replication + DMS)

**Skip pilots when:**

- Migrating a single database with straightforward schema
- Team has proven PostgreSQL replication / DMS experience
- Small database (< 10 GB) with low risk
- Time constraints require immediate migration

### Database Complexity Classification

Use this matrix to assess migration complexity and select appropriate pilot candidates:

| Factor | Low | Medium | High |
| ------ | --- | ------ | ---- |
| Size | < 50 GB | 50–500 GB | > 500 GB |
| Tables | < 50 | 50–200 | > 200 |
| Extensions | Standard only | Few custom | Many custom / unsupported |
| Connections | < 50 concurrent | 50–200 | > 200 |
| Dependencies | Single app | 2–3 apps | 4+ apps or cross-team |
| Downtime tolerance | Hours | < 1 hour | Near-zero |

### Pilot Table Selection

Run a pilot migration with a small subset of tables to validate the approach before full execution.

Choose 3–5 tables that represent:

- A large table (to test performance and throughput)
- A table with foreign keys (to test dependency handling)
- A table with special data types (JSONB, arrays, ENUM)
- A table with RLS policies (if applicable)
- A table without a primary key (to test the offline/DMS fallback path)

### Pilot Execution Steps

1. Run the chosen migration path (offline, native replication, or DMS) on pilot tables
2. Validate row counts match between source and target
3. Validate data integrity with spot checks on key columns
4. Measure migration throughput (rows/second, MB/second)
5. Estimate full migration duration based on pilot results
6. Document any issues encountered and resolutions

### Pilot Validation Queries

```sql
-- Exact row counts for the pilot tables (read-only). Run on both source and target, then compare per table.
SELECT table_schema, table_name,
  (xpath('/row/c/text()',
         query_to_xml(format('select count(*) as c from %I.%I', table_schema, table_name), false, true, '')))[1]::text::bigint AS exact_rows
FROM information_schema.tables
WHERE table_type = 'BASE TABLE'
  AND table_name IN ('pilot_table_1', 'pilot_table_2', 'pilot_table_3')
ORDER BY table_schema, table_name;

-- Sample data spot check
SELECT * FROM pilot_table_1 ORDER BY id LIMIT 10;
SELECT * FROM pilot_table_1 ORDER BY id DESC LIMIT 10;
```

Row-count estimates from the statistics views are not valid for validation: a table that was never analyzed reports 0 even when it is full. Compare exact counts only.
Record in `mobilize-results.json` under `pilot` (`references/shared/stage-reports.md` § Record points).

## Mobilize Phase Complete — Checklist

Before proceeding to the Migrate phase, confirm:

**Infrastructure (provisioned and tested):**

- [ ] Network assessment done (Decision 0) — connectivity path selected and tested
- [ ] Aurora cluster provisioned in private subnets with correct parameter group
- [ ] DMS infrastructure ready (if using DMS): replication instance, source endpoint, target endpoint — all connections tested
- [ ] Native replication configured and active (if using native path): publication, slot, subscription running

**Schema (migrated and verified):**

- [ ] Schema migrated to target and verified (object counts match)
- [ ] Extensions created on target (only those that passed the target check, `aurora_source` is `cluster`)
- [ ] ENUM types created on target (if applicable)

**Application (branch created, ready for refactoring in Migrate phase):**

- [ ] Migration branch created (`migration/aurora-refactor`)
- [ ] Refactoring approach planned (driver choice, connectivity method identified)

**Validation:**

- [ ] Pilot migration completed for at least one representative table (if applicable per Decision 9)
- [ ] Migration duration estimated from pilot results

**NOT done in Mobilize (deferred to Migrate phase):**

- DMS replication task creation and execution → `references/phases/migrate/migrate.md` Path 3
- Application code refactoring → `references/phases/migrate/migrate-cutover.md` "Application Code Refactoring & Testing"
- Cutover and rollback → `references/phases/migrate/migrate-cutover.md` "Cutover Procedure"
