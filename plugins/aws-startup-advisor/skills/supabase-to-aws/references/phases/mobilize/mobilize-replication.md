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
| Supabase | Supabase CLI `postgres-config update`, only after the user agrees to the values (see "Replication Parameters" below and `references/shared/prerequisites-and-connectivity.md` → "Replication Parameters (Supabase CLI)") |
| Neon | Neon Dashboard → Project Settings → enable logical replication (Pro/Scale plans) |
| On-premises | Edit `postgresql.conf`: `wal_level = logical`, `max_replication_slots = 10`, `max_wal_senders = 10`; restart PostgreSQL |

### Replication Parameters

Show the user the current values before any change: `max_replication_slots`, `max_wal_senders`, `max_slot_wal_keep_size`, `wal_sender_timeout`, the slots and senders in use, and the free disk of the project (the user reads it in the Supabase dashboard). The query is under "Verify Source Configuration" below, and the rules are in `references/shared/prerequisites-and-connectivity.md` → "Replication Parameters (Supabase CLI)":

- Change a restart-required value (`max_replication_slots`, `max_wal_senders`) only when the free slots or senders are fewer than the migration will use plus one spare, and only after the user agrees. Never restart a live project without the user's agreement.
- Keep `max_slot_wal_keep_size` below the free disk. A value of `-1` lets a slot retain WAL without a limit.
- `wal_sender_timeout = 0` is optional and needs no restart. `max_wal_size` is optional.
- A source you operate yourself needs the same checks. Size the values to the number of subscriptions and DMS tasks, and do not copy a fixed number from this skill.

### Verify Source Configuration

```sql
SELECT name, setting, unit, context, pending_restart
FROM pg_settings
WHERE name IN ('wal_level', 'max_replication_slots', 'max_wal_senders',
               'wal_sender_timeout', 'max_slot_wal_keep_size', 'max_wal_size');

SELECT count(*) AS slots_in_use FROM pg_replication_slots;
```

`wal_level` must show `logical`. If `pending_restart` is `on` for any parameter, the source database needs a restart before replication will work.

## Native Logical Replication Setup

Use this path when all target tables have primary keys and the user chose native replication. For an IPv6-only source the online routes (DMS in dual-stack mode, § AWS DMS Setup; DMS over the Supabase IPv4 add-on with a NAT gateway and a private replication instance, Route C, the architecture that the user verifies in their own environment; or this path over the IPv4 add-on, a relay or a publicly accessible writer) and their facts are in "Connectivity Routes: Facts" in `references/shared/prerequisites-and-connectivity.md`. A direct subscription from a private dual-stack writer to an IPv6-only publisher timed out in the tests listed under Verification status in the same file.

### Step 1: Create Publication on Source

```sql
-- Create publication for all tables in public schema
CREATE PUBLICATION source_to_target FOR TABLES IN SCHEMA public;

-- Or create for specific tables
CREATE PUBLICATION source_to_target FOR TABLE public.table1, public.table2, public.table3;
```

`FOR TABLES IN SCHEMA` needs PostgreSQL 15 or later on the publisher, and the invoking user must be a superuser. `FOR TABLE` needs ownership of each table ([CREATE PUBLICATION](https://www.postgresql.org/docs/17/sql-createpublication.html), read 2026-12-17). When the source role is not a superuser, use the `FOR TABLE` form. On the Supabase project used to check the statements in this skill (PostgreSQL 17.6, observed on 2026-12-17) the role `postgres` was not a superuser, so read `SELECT rolsuper FROM pg_roles WHERE rolname = current_user;` first and use the `FOR TABLE` form unless it returns true. Check the publisher's version with `SHOW server_version;` first.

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

The conninfo uses `sslmode=require` as a short-term fallback for subscriptions; the note below the statement gives the observation.

```sql
CREATE SUBSCRIPTION migration_sub
CONNECTION 'host=<source-host> user=<source-user> password=<source-password> dbname=<source-database> sslmode=require'
PUBLICATION source_to_target
WITH (copy_data = true, create_slot = false, slot_name = 'migration_slot');
```

Key parameters:

- `copy_data = true` — copies existing data before streaming changes
- `create_slot = false` — uses the slot created in Step 2
- `slot_name` — references the slot from Step 2
- `sslmode=require` — encrypts the connection and does not verify the server. When a subscription on Aurora used `sslmode=verify-full`, the connection reported `root certificate file ... does not exist`, and with `sslrootcert=system` it reported `CERTIFICATE_VERIFY_FAILED` against the Supabase certificate (observed on Aurora PostgreSQL 17.9 on 2026-12-15), so these examples use `sslmode=require`. Check the current documentation for certificate options. `verify-full` stays the default for client tools; this note is about the subscription conninfo only.
- To create the subscription without a connection, `connect = false` forces `enabled`, `create_slot` and `copy_data` to false, and a true value for any of them is not allowed ([CREATE SUBSCRIPTION](https://www.postgresql.org/docs/17/sql-createsubscription.html), read 2026-12-17). Run `ALTER SUBSCRIPTION migration_sub ENABLE` afterwards.

For an IPv6-only source, the agent works through this list before it creates the subscription:

1. Show the options with the status wording of "Verification status" in `references/shared/prerequisites-and-connectivity.md`.
2. Ask: "Does the user require a publicly accessible Aurora instance?" Offer the publicly accessible route only when the answer is yes with a valid reason, after the consent text in "Consent before a public setting" (item 2) in the same file. Aurora stays private by default.
3. Run the `dblink_connect` control from the Aurora instance ("Re-test the native route" in the same file). When it ends in `Connection timed out`, stop and choose another route instead of waiting for the worker's retry.
4. Use `sslmode=require` and the SQL on this page.
5. Record the route offered and the user's choice in the plan (`Route offered: <route>. User chose: <route or undecided>.`), and store the route in the optional `decisions.network_route` key of `preferences.json` (`references/shared/intake-catalog.md`).

### Step 5: Verify Replication is Active

```sql
-- On source: check active replication connections
SELECT pid, usename, application_name, client_addr, state,
  sent_lsn, write_lsn, flush_lsn, replay_lsn
FROM pg_stat_replication;

-- On target: check subscription status
SELECT subname, subenabled, subslotname
FROM pg_subscription;

-- On target: progress of the subscription workers
SELECT subname, pid, received_lsn, latest_end_lsn, last_msg_receipt_time
FROM pg_stat_subscription;
```

If replication is active, the source will show a row in `pg_stat_replication` with `state = 'streaming'` and the target will show the subscription as enabled.

### Platform-Specific Notes for Native Replication

- **Supabase**: Steps 1–2 require write access. The Supabase MCP server may be read-only. When it runs with write access, `execute_sql` created the schema, role, table and publication in a test on 2026-12-15 and blocked `DROP` and `DELETE` statements. Check which mode applies. When it is read-only, the agent provides the SQL for Steps 1–2 and the user runs it in the Supabase SQL Editor or psql. The agent never edits the MCP configuration. See the Supabase-specific reference files (`references/shared/prerequisites-and-connectivity.md`, `references/shared/feature-mapping-platform.md`) for details.
- **Other managed platforms (for example Neon)**: Ensure logical replication is enabled at the platform level before running Steps 1–2.
- **On-premises**: Full control — run Steps 1–2 directly via psql.

## AWS DMS Setup (Fallback Path)

Use DMS when native replication does not work for the data (for example an unsupported type), when the source is IPv6-only, or when built-in validation is needed.

For a PostgreSQL source table with no primary key, AWS DMS ignores UPDATE and DELETE operations for that table during CDC, and the same page lists data validation, batch apply and full LOB capability among the features that do not apply to such a table (<https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Source.PostgreSQL.html>; read on 2026-12-17). The same page documents `REPLICA IDENTITY FULL` as a workaround that works with the `test_decoding` plugin, not with `pglogical`, and recommends careful testing first. A table without a primary key is not sent to DMS CDC as it is: add a primary key or set `REPLICA IDENTITY FULL` first, or move that table offline at cutover.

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
> If any of them is not recorded, stop and apply the Mobilize decisions first (`references/phases/mobilize/mobilize.md`, Decisions 1, 4, 5 and 6, then "Record the DMS decisions"). Then run `python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir <dir> --skill supabase-to-aws` and fix every `RULE_VIOLATION` that names `decisions.dms`. Required-key errors for Mobilize results that are not written yet are expected before the first render and do not block.
>
> The four rules: `decisions.dms` holds all four values and a reason for each; Method B needs `DO_NOTHING`; a source with foreign keys needs a bypass (`fk_bypass` is not `none`); DMS automatic table creation (Method A) takes `DROP_AND_CREATE`, or `TRUNCATE_BEFORE_LOAD` for tables that no foreign key references, and not `DO_NOTHING`. AWS documents that DMS supports basic schema migration, including the creation of tables and primary keys, and that it does not automatically create secondary indexes, foreign keys, user accounts and so on ([Best practices for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.html), read 2026-12-18). The skill rule: a source with foreign keys goes to Method B (Decision 1), and the validator rejects Method A when `source-inventory.json` lists foreign keys. If `<SKILL_BASE>/../../scripts/validate-artifacts.py` does not exist (a standalone install carries only the skill directory), check these four rules by reading `preferences.json` yourself and say so in the stage report.

### What you need before the first command

- The recorded Mobilize decisions from the box above. Steps 4 and 5 use the plugin and the foreign key bypass. Decision 5 sets the task template in `references/phases/migrate/migrate.md` Path 3.
- Two secrets in Secrets Manager, one for the source and one for the target (Step 1).
- An IAM role that lets DMS read those two secrets (Step 1b).
- The route for the replication instance, from the connectivity decision in `references/shared/prerequisites-and-connectivity.md` ("DMS Replication Instance — Network Configuration"). **Route A**: IPv6-only source, public dual-stack instance, the user is asked first. **Route B2**: IPv6-only source, private dual-stack instance plus a relay host the user operates. **Route C**: source reachable over IPv4 (the Supabase IPv4 add-on) with a NAT gateway in the DMS subnets, private instance. The user chooses the route from "Connectivity Routes: Facts" and the choice is recorded before any create call. Each step below names the route it belongs to.
- A replication subnet group (Step 2): dual-stack public subnets for route A, private subnets for route B2 (IPv6 and an egress-only route) and for route C (a NAT route).
- A security group for the replication instance, and an inbound rule on the Aurora security group (Step 3a).
- The replication instance (Step 3b), then the source and target endpoints (Steps 4 and 5), then connection tests (Step 6).

Ask for the user's consent before each create call (behavioral rule 1 in `references/shared/behavioral-rules.md`). Print the matching delete command at the same time. In every command below, `<region>` and `<aws-region>` mean the same Region.

### Step 1: Create Secrets in AWS Secrets Manager

**The user creates the source secret.** It holds the source `postgres` password, which only the user has. The agent never asks for it in chat and never receives it (`references/shared/behavioral-rules.md`). Give the user the console steps or the command below, wait for the user to say the secret exists, then check it read-only with `aws secretsmanager describe-secret --secret-id dms-source-<project-name>` (metadata only, no value). `<project-tag>` is the Project tag value from intake: every create command below carries it.

**IMPORTANT**: Do NOT pass passwords as plaintext in CLI commands. An `--secret-string "...$PASS..."` argument puts the password in the argument list of the `aws` process, where `ps` shows it while the command runs, and in shell history. Use the console first, then a mode 600 file with `file://` as the CLI form (works in both bash and zsh):

- Console (first choice): Secrets Manager, Store a new secret, Other type of secret. Add the keys `username`, `password`, `host` and `port`, name the secret `dms-source-<project-name>`, and add the tag `Project=<project-tag>`. No command touches the password.

```bash
# dms_secret <secret-name> <user> <host> <database>: the password is typed hidden, written to a mode 600
# file (mktemp) and passed as file://, and the file is removed at once.
dms_secret() {
  local f; f="$(mktemp)"
  echo -n "Enter the DB password for $2: " && read -s PW && echo
  PW="$PW" python3 -c 'import json,os,sys; print(json.dumps({"username":sys.argv[1],"password":os.environ["PW"],"host":sys.argv[2],"port":5432,"dbname":sys.argv[3]}))' "$2" "$3" "$4" > "$f"
  unset PW
  aws secretsmanager create-secret --name "$1" --secret-string "file://$f" --tags Key=Project,Value=<project-tag> --region <aws-region>
  rm -f "$f"
}
dms_secret dms-source-<project-name> <source-user> <source-host> <source-database>   # the user runs this one
dms_secret dms-target-<project-name> <target-user> <target-endpoint> <database-name>
```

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

Observed on Aurora PostgreSQL 17.11 on 2026-12-16 through the Data API: the four statements above returned OK, and a target endpoint test with that user and the `AfterConnectScript` from Step 5 was `successful`. No data load ran through that user, and the earlier full-load run used the cluster admin user, so run Step 6 and a small load before relying on the role. The grants cover one schema: when tables live in another schema, repeat the `GRANT USAGE, CREATE` and `GRANT SELECT, INSERT, UPDATE, DELETE` lines for that schema. On a new Serverless v2 cluster with minimum capacity 0, the first Data API calls can return `DatabaseResumingException`. Retry every 20 seconds for up to 2 minutes (observed once on Aurora PostgreSQL 17.11 on 2026-12-16: the first two statements failed, and a retry about 1 minute later ran all eight). The `GRANT SET ON PARAMETER` form comes from [How do I turn off foreign keys or triggers in RDS for PostgreSQL or Aurora PostgreSQL](https://repost.aws/knowledge-center/rds-postgresql-foreign-keys) (read 2026-10). That page says PostgreSQL 14 and earlier need `rds_superuser` instead. `CREATE` on the schema lets DMS create its control tables.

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
  --assume-role-policy-document file://dms-secrets-trust.json \
  --tags Key=Project,Value=<project-tag>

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
- A replication instance in a private subnet needs a Secrets Manager interface VPC endpoint and the extra connection attribute `secretsManagerEndpointOverride=<endpoint DNS name>` on both endpoints, as documented on [Configuring AWS DMS secrets manager VPC Endpoint](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Advanced.Endpoints.secretsmanager.html) (read 2026-12-11). Route B2 and route C need it: create the endpoint with the user's consent (its security group allows port 443 from the replication instance security group, and the endpoint is in the instance's subnets), and add the attribute to the `--extra-connection-attributes` of Steps 4 and 5. The DMS page says the endpoint's subnets must be the same as the subnets in the replication subnet group, so create the endpoint in every subnet of the group ([Configuring VPC endpoints for AWS DMS](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_VPC_Endpoints.html), read 2026-12-17). Before creating it in a VPC that other workloads share, read "Route B2 relay: when to use it" in `references/shared/prerequisites-and-connectivity.md` about private DNS. Route A uses a publicly accessible instance in public subnets, which was not observed to need it.

**Create the Secrets Manager endpoint (route B2 and route C).** Ask for consent first, with the price from the pricing tool. The subnets are the subnets of the replication subnet group from Step 2, because the DMS page above says the two sets must be the same:

```bash
aws ec2 create-vpc-endpoint \
  --vpc-endpoint-type Interface \
  --vpc-id <vpc-id> \
  --service-name com.amazonaws.<aws-region>.secretsmanager \
  --subnet-ids <subnet-id-1> <subnet-id-2> \
  --security-group-ids <endpoint-sg-id> \
  --private-dns-enabled \
  --tag-specifications 'ResourceType=vpc-endpoint,Tags=[{Key=Project,Value=<project-tag>}]' \
  --region <aws-region>

# The DNS name for secretsManagerEndpointOverride, and the state (wait for available)
aws ec2 describe-vpc-endpoints --vpc-endpoint-ids <vpc-endpoint-id> \
  --query "VpcEndpoints[0].[State,DnsEntries[0].DnsName]" --output text --region <aws-region>

# Delete command (print it at the consent step)
# aws ec2 delete-vpc-endpoints --vpc-endpoint-ids <vpc-endpoint-id> --region <aws-region>
```

The endpoint was `available` about 1 minute after the create call (observed once, 2026-12-16). The dry run created it with private DNS on. Private DNS changes how the regional Secrets Manager name resolves for every workload in the VPC, so ask before turning it on in a shared VPC. Observed once, 2026-12-16, engine 3.5.4: a target endpoint without the `secretsManagerEndpointOverride` attribute also connected when private DNS was on and a NAT route existed. One run does not show whether the attribute is needed, so keep the instruction above.

### Step 1c: Check the Account-Level DMS Roles

DMS looks up two IAM roles by their exact names in the account: `dms-vpc-role` (needed for the replication subnet group and a VPC instance) and `dms-cloudwatch-logs-role` (needed for task logs). In an account that never used DMS, the first create call can fail with an access error that names `dms-vpc-role`. Check both first (read-only):

```bash
aws iam get-role --role-name dms-vpc-role --query Role.Arn --output text
aws iam get-role --role-name dms-cloudwatch-logs-role --query Role.Arn --output text
```

When both exist, go on to Step 2. When one is missing, tell the user the role is account-wide and shared with every other DMS user in the account, ask before you create it, and print the delete commands with the consent text. The create recipe from the AWS documentation is in "DMS Account-Level IAM Roles" in `references/shared/prerequisites-and-connectivity.md`.

### Step 2: Create DMS Subnet Group

Route A uses the dual-stack public subnets below. Route B2 uses two new private subnets with IPv6 blocks (see the Route B2 recipe in Step 3b). For route C, pass two or more private subnets in different Availability Zones instead (`<private-subnet-id-1> <private-subnet-id-2>`). Each one must have a route table whose default IPv4 route (the all-addresses destination) targets a NAT gateway. Check it first (read-only). Each row must show that destination and a `nat-` ID. An empty result means the subnet has no NAT route. The `NatGatewayId &&` guard is needed because the `local` route has no NAT gateway ID, and the same query without it printed an AWS CLI error from `starts_with()` (observed on AWS CLI 2.43.2 on 2026-12-16):

```bash
aws ec2 describe-route-tables --filters "Name=association.subnet-id,Values=<private-subnet-id-1>" \
  --query "RouteTables[*].Routes[?NatGatewayId && starts_with(NatGatewayId, 'nat-')].[DestinationCidrBlock,NatGatewayId]" --output text
```

If a subnet has no NAT route, stop and tell the user. Creating a NAT gateway is a paid write that needs the user's consent and a price from the pricing tool, never a figure from memory.

A NAT network has these parts. Building one in an empty VPC took 12 commands, and the NAT gateway was `available` about 2 minutes after the create call (observed once, 2026-12-16). The NAT gateway sits in a public subnet whose route table sends the default IPv4 route (the all-addresses destination) to an internet gateway. It needs an Elastic IP, which is the address the source sees. A private route table, associated with each replication subnet, sends its default IPv4 route to the NAT gateway. Wait before the next step with `aws ec2 wait nat-gateway-available --nat-gateway-ids <nat-gateway-id> --region <aws-region>`.

Before building, check the quotas for VPCs, internet gateways and Elastic IPs, for example `aws service-quotas get-service-quota --service-code vpc --quota-code L-F678F1CE --region <aws-region>` (VPCs per Region). After an approved increase, allow a few minutes before the create call works: on 2026-12-16 `get-service-quota` showed the new value, and `CreateVpc` still returned `VpcLimitExceeded` for about 4.5 minutes more.

In the command below, `<subnet-id-1> <subnet-id-2>` are the dual-stack public subnets for route A and the private subnets for route B2 and route C.

```bash
aws dms create-replication-subnet-group \
  --replication-subnet-group-identifier dms-subnet-group-<project-name> \
  --replication-subnet-group-description "PostgreSQL migration" \
  --subnet-ids <subnet-id-1> <subnet-id-2> \
  --tags Key=Project,Value=<project-tag> \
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
  --tag-specifications 'ResourceType=security-group,Tags=[{Key=Project,Value=<project-tag>}]' \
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
  --query "OrderableReplicationInstances[].[ReplicationInstanceClass,EngineVersion]" --output text | sort -u
```

The output can list each class and version twice (observed on 2026-12-16), so `sort -u` removes the duplicates.

Then create the instance with the command for your route. These two commands are the only replication instance commands in the skill. They differ only in the public access flag and the network type line. Route B2 uses the route C command with `--network-type DUAL` added. Always pass one of the two public access flags: the API default is a public instance ([CreateReplicationInstance](https://docs.aws.amazon.com/dms/latest/APIReference/API_CreateReplicationInstance.html), read 2026-12-11).

**Route A: IPv6-only source, public dual-stack instance.** A full load and CDC were verified on this route in an e2e run (DMS 3.5.4, Dec 2026). Before the create call, read the account's VPC Block Public Access settings (the two read-only commands in "Consent before a public setting" in `references/shared/prerequisites-and-connectivity.md`) and, when the mode is on, ask the user about an exclusion, Route C (NAT gateway, private instance) or Route B2 (relay host) instead of creating the instance. Then show the user the Route A consent text from the same section. It says the instance gets a public address and why (AWS says DMS disables internet gateway access for the IPv6 endpoints of a private dual-stack instance; the facts of the other routes are in "Connectivity Routes: Facts"). Create it only after the user agrees. Run the command below only after the user has answered yes to the consent text above, and record the reason in the migration notes and the answer in `decisions.network_consent`. A public instance with an IPv6-only source depends on the internet gateway for the source and for Secrets Manager.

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
  --tags Key=Project,Value=<project-tag> \
  --region <aws-region>

# Delete command (print it at the consent step)
# aws dms delete-replication-instance --replication-instance-arn <instance-arn> --region <aws-region>
```

**Route C: source reachable over IPv4, NAT gateway in the DMS subnets, private instance.** AWS documents NAT gateway outbound routing for replication instances. No AWS page walks through a private instance that reaches an external public source. A dry run on 2026-12-16 with a stand-in source (DMS 3.5.4, Aurora PostgreSQL 17.11) checked the network design and the commands only. Route C is the architecture to be verified by the user in their environment. Tell the user that the connection tests in Step 6 verify the route in their own environment before the task starts. No public address is created.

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
  --tags Key=Project,Value=<project-tag> \
  --region <aws-region>

# Delete command (print it at the consent step)
# aws dms delete-replication-instance --replication-instance-arn <instance-arn> --region <aws-region>
```

- `--publicly-accessible` (route A) gives the instance a public address so it can reach an IPv6-only source. `--no-publicly-accessible` (routes B2 and C) keeps a private address. The ModifyReplicationInstance API reference lists no `PubliclyAccessible` parameter ([API reference](https://docs.aws.amazon.com/dms/latest/APIReference/API_ModifyReplicationInstance.html), read 2026-12-18), so treat the setting as fixed when the instance is created. With the wrong one, delete and recreate the instance. After creation, check `PubliclyAccessible` in the `describe-replication-instances` output against the route you chose.
- `--network-type DUAL` (route A) enables IPv4 and IPv6. Write the value in uppercase. `modify-replication-instance --network-type DUAL` changes it later (see "IPv6 and Dual-Stack Connectivity" in `references/shared/prerequisites-and-connectivity.md`). Route B2 also passes `DUAL`. Route C leaves the option out for an IPv4 instance. The DMS pages list IPv4 as the supported type and dual-stack for IPv6 use ([Creating a replication instance](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_ReplicationInstance.Creating.html), read 2026-12-11), and they do not state the default, so read `NetworkType` in the describe output.
- `--engine-version`: choose a version from the check above and record it in the migration notes. The API default is the latest available version, which can change between runs. The skill's steps were exercised on engine version 3.5.4, so use that when it is listed. Other versions have not been exercised. The validation failures table differs by version: DMS creates `awsdms_validation_failures_v2` on a PostgreSQL target from version 3.6.1 on, and `_v1` before that ([AWS DMS data validation](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_Validating.html), read 2026-10).
- `--allocated-storage`: 20 GB is a sample for a small database. Raise it for a heavy full load, because changes that do not fit in memory and the task logs use this disk ([Selecting the best size for a replication instance](https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.SizingReplicationInstance.html), read 2026-10).

**Route B2: IPv6-only source, private dual-stack instance plus a relay (ran once, DMS 3.5.4, 2026-12-15).** The instance command is the route C command with `--network-type DUAL` added. It keeps `--no-publicly-accessible`, so it still carries exactly one public access flag. The network, the Secrets Manager endpoint, the relay host and the source secret are in `references/shared/route-b2-relay-recipe.md`. Create it only when the user chose it from "Connectivity Routes: Facts", after reading "Route B2 relay: when to use it" in `references/shared/prerequisites-and-connectivity.md`.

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
  --tags Key=Project,Value=<project-tag> \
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
| `test_decoding` | Built into PostgreSQL, no extension install needed. Works with `REPLICA IDENTITY FULL`, which `pglogical` does not (AWS DMS PostgreSQL source documentation, read on 2026-12-17). | Platforms where pglogical is unavailable (Supabase, Neon). Migrations where all tables are part of CDC. A table without a primary key only after `REPLICA IDENTITY FULL` is set on it, or after it is moved offline at cutover. |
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

Set the `extra-connection-attributes` of the source endpoint based on the chosen plugin (Decision 4):

```
pluginName=<plugin>;heartbeatEnable=true;heartbeatFrequency=5;mapBooleanAsBoolean=true
```

`<plugin>` is `test_decoding` or `pglogical`.

Key attributes:

- `pluginName` — `test_decoding` or `pglogical` (see tables above for platform availability and recommendation)
- `heartbeatEnable=true` — prevents replication slot WAL growth during idle periods
- `heartbeatFrequency=5` — heartbeat every 5 minutes
- `mapBooleanAsBoolean=true` — correct boolean type mapping (DMS defaults to `varchar(5)` without this). Accepted on the source endpoint. The target gets the same setting as a member of `target-settings.json` (Step 5), not as an attribute.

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
  --tags Key=Project,Value=<project-tag> \
  --region <aws-region>
```

`target-settings.json` holds the secret, the role, the foreign key bypass from Decision 6 and the boolean mapping:

```json
{
  "SecretsManagerSecretId": "<target-secret-arn>",
  "SecretsManagerAccessRoleArn": "<dms-secrets-role-arn>",
  "AfterConnectScript": "SET session_replication_role = 'replica';",
  "MapBooleanAsBoolean": true
}
```

Keep `AfterConnectScript` unless `decisions.dms.fk_bypass` is not `after_connect_script` (Decision 6). Omit it only in that case. The script contains single quotes, and the AWS CLI shorthand syntax rejects it (`Error parsing parameter '--postgre-sql-settings': Expected: ',', received: '''`). Use the JSON file with `file://`.

For RDS PostgreSQL targets, use `--engine-name postgres` instead of `aurora-postgresql`.

> **Boolean mapping.** DMS maps PostgreSQL `boolean` to `varchar(5)` unless the setting is on both endpoints. The `PostgreSQLSettings` page says to set `MapBooleanAsBoolean` on both the source and target endpoints for it to take effect ([PostgreSQLSettings](https://docs.aws.amazon.com/dms/latest/APIReference/API_PostgreSQLSettings.html), read 2026-12-17). On the target, give it as the `"MapBooleanAsBoolean": true` member of the `--postgre-sql-settings` JSON above. The attribute string `mapBooleanAsBoolean=true` is accepted on the source endpoint, rejected on the aurora-postgresql target endpoint as an extra connection attribute (observed on DMS 3.5.4 on 2026-12-15 and 2026-12-16), where `create-endpoint` failed with `InvalidParameterValueException: Unsupported value 'mapBooleanAsBoolean' for extra connection attributes`. The target command therefore carries no `--extra-connection-attributes` for it.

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

Poll `describe-connections` for each endpoint every 30 seconds, for at most 10 minutes. The terminal values are `successful` and `failed`, and `testing` means the test is still running. Stop on `failed` and print `LastFailureMessage`. Both endpoints must show `successful`. Observed on DMS 3.5.4 on 2026-12-16 and 2026-12-17: tests ended 20 to 75 seconds after the call, and a target on a paused Aurora Serverless v2 cluster resumed during the test and ended `successful` about 45 seconds after the call.

```bash
for i in $(seq 1 20); do
  S=$(aws dms describe-connections --filters Name=endpoint-arn,Values=<endpoint-arn> --query "Connections[0].Status" --output text --region <aws-region>); echo "$S"
  [ "$S" = "successful" ] && break
  [ "$S" = "failed" ] && { aws dms describe-connections --filters Name=endpoint-arn,Values=<endpoint-arn> --query "Connections[0].LastFailureMessage" --output text --region <aws-region>; break; }
  sleep 30
done
```

If a connection fails, check security groups, network ACLs, and credentials. A source message that contains `Network is unreachable` is the sign of a source host with an IPv6 address only and an instance with no IPv6 path (`references/shared/troubleshooting.md`, DMS Endpoint Connection Failures). On an endpoint that uses a secret, suspect the secrets role first: its trust policy (Step 1b), the two secret ARNs in its permission policy, and whether the secret's password still matches the database user (rotation).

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
- A table without a primary key (to test the fix you chose: a primary key, `REPLICA IDENTITY FULL`, or the offline move at cutover)

### Pilot Execution Steps

1. Run the chosen migration path (offline, native replication, or DMS) on pilot tables
2. Validate row counts match between source and target
3. Validate data integrity with spot checks on key columns
4. Measure migration throughput (rows/second, MB/second)
5. Estimate full migration duration based on pilot results
6. Document any issues encountered and resolutions

**A DMS pilot is the first Migrate load on a table subset.** Mobilize does not create the replication task: task creation stays in `references/phases/migrate/migrate.md` Path 3, where a selection rule lists only the pilot tables. Until that load has run, record `pilot` as deferred: `ran` false, status `not checked`, `deferred_to` `migrate` and the reason "the DMS pilot is the first Migrate load on a table subset". Migrate Path 3 Step 0 runs the load and records `pilot` as `verified`, and the pilot is enforced at Migrate: the Migrate validator refuses a `complete` verdict while `pilot` is still deferred, and when `mobilize-results.json` is missing or unreadable. A Decision 9 skip is recorded the same way without `deferred_to`. Offline and native pilots run in Mobilize as described above.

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

- [ ] Pilot migration completed for at least one representative table (if applicable per Decision 9; a DMS pilot is the first Migrate load on a table subset)
- [ ] Migration duration estimated from pilot results

**NOT done in Mobilize (deferred to Migrate phase):**

- DMS replication task creation and execution → `references/phases/migrate/migrate.md` Path 3
- Application code refactoring → `references/phases/migrate/migrate-cutover.md` "Application Code Refactoring & Testing"
- Cutover and rollback → `references/phases/migrate/migrate-cutover.md` "Cutover Procedure"
