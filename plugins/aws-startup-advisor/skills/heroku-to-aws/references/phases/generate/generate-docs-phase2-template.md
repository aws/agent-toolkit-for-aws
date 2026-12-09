# Phase 2 data-migration section template

> Conditional template, not a fragment. `generate-docs.md` Step 1 reads this file only
> when `has_data_store` is true and renders it in place of the Phase 2 placeholder in
> `MIGRATION_GUIDE.md`. The `docs-data` fragment writes the database migration scripts
> only; it does not write a snippet for another fragment to consume.

## Rendering rules

- Resolve every `{{...}}` placeholder from `aws-design.json`, `preferences.json`, and
  `heroku-resource-inventory.json` using `generate-docs.md`'s Template Variable
  Resolution rules; never invent one. `{{app_name}}` is the target service's
  `heroku_app`; `{{health_check_path}}` comes from the app's EB/Fargate web service;
  database/Redis/Kafka connection values come from the generated Terraform and secret
  references. Render per app where the template uses `{{app_name}}`.
- If `has_postgres == false`, omit the entire "PostgreSQL Migration" subsection; do the
  same for Redis and Kafka. `has_data_store` guarantees at least one is present, so
  never emit an empty Phase 2.
- Phase 2 "Heroku CLI Cutover Sequence" renders steps 1–4 always, and step 1 records the
  formation, scales every printed process type to 0, and turns Scheduler off before the
  export. Steps 5–7 (the database handoff, in this order: `heroku addons` →
  `addons:attach <add-on> --as HEROKU_POSTGRESQL_LEGACY` → `addons:detach DATABASE` →
  `config:set DATABASE_URL` → restore the recorded formation → confirm web answers →
  `maintenance:off`; no step ever detaches an add-on's last attachment) render only for
  `interim_cutover_data_first`, and the "Full cutover: Heroku is never repointed at AWS"
  paragraph only for `full_cutover`. Never both.
- Render the markdown below without the outer code fence.

````markdown
## Phase 2: Data Migration

{{IF has_postgres}}

### PostgreSQL Migration (Heroku Postgres → RDS/Aurora)

**Strategy:** Use `pg_dump` / `pg_restore` for a full database migration with minimal downtime.

#### Pre-Migration Steps

1. Enable maintenance mode on Heroku to prevent writes during migration:

   ```bash
   heroku maintenance:on -a {{app_name}}
   ```

2. Verify source database size and estimate transfer time:

   ```bash
   heroku pg:info -a {{app_name}}
   ```

#### Execute Migration

Run the database migration script:

```bash
bash scripts/migrate-postgres.sh
```

Or execute manually. First read both passwords into shell variables, one block at a time — `read -s`
takes the terminal, so a block pasted with commands after it stops at the prompt in a shell without
bracketed paste (bash before 5.1, including macOS `/bin/bash`). Passwords are never typed into a
command (shell history) or filled into this file. Source: `heroku pg:credentials:url -a {{app_name}}`;
target: `db_password` in terraform/terraform.tfvars (with RDS Proxy, also the `password` field of
`{{DB_CREDENTIALS_SECRET}}`). The variables last for this shell session; `unset` them when done.

```bash
printf 'Heroku Postgres password: '; read -rs SOURCE_DB_PASSWORD; echo
```

```bash
printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
```

Then run the export and import:

```bash
# Export from Heroku Postgres
PGPASSWORD="$SOURCE_DB_PASSWORD" pg_dump \
  -h {{SOURCE_DB_HOST}} \
  -p {{SOURCE_DB_PORT}} \
  -U {{SOURCE_DB_USER}} \
  -d {{SOURCE_DB_NAME}} \
  -Fc \
  --no-owner \
  --no-acl \
  --verbose \
  > heroku_backup.dump

# Import to AWS RDS/Aurora
PGPASSWORD="$TARGET_DB_PASSWORD" pg_restore \
  -h {{TARGET_DB_HOST}} \
  -p {{TARGET_DB_PORT}} \
  -U {{TARGET_DB_USER}} \
  -d {{TARGET_DB_NAME}} \
  --no-owner \
  --no-acl \
  --verbose \
  heroku_backup.dump
```

#### Post-Migration Verification

```bash
# Read-only: compares per-table row counts on both sides and exits non-zero on any difference.
# Runs only psql — never pg_dump or pg_restore — so it is safe at any point, including after cutover.
bash scripts/migrate-postgres.sh --verify
```

Or compare by hand. Read the password first (its own block, for the paste reason above), then query:

```bash
printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
```

```bash
# Connect to target and verify row counts
PGPASSWORD="$TARGET_DB_PASSWORD" psql \
  -h {{TARGET_DB_HOST}} \
  -p {{TARGET_DB_PORT}} \
  -U {{TARGET_DB_USER}} \
  -d {{TARGET_DB_NAME}} \
  -c "SELECT schemaname, relname, n_live_tup FROM pg_stat_user_tables ORDER BY n_live_tup DESC;"
```

Compare row counts between source and target to confirm data integrity. `n_live_tup` is a planner estimate: when the script lists a differing table, confirm with `SELECT count(*)` on that table on both sides. The comparison is only meaningful while no writer is active on either database (before the database handoff, or after quiescing writers for a failback).

{{IF migration_approach == "interim_cutover_data_first"}}

#### Interim Database Exposure (TLS Prerequisite, Then a Scoped Allowlist)

During the interim period your Heroku app connects to the AWS database. Work through the steps below **in the order given** — Step 1 is a prerequisite gate that must pass before any network path is opened in Step 2. The database stays private by default; Step 2 is about picking the narrowest path that works for your Heroku runtime.

> **⚠️ Never open port 5432 to `0.0.0.0/0`.** TLS protects the traffic, not the listener — a world-reachable database port is still exposed to internet-wide port scanning, credential stuffing, and protocol-level exploitation, and Heroku's "dynamic dyno IPs" are not a reason to accept it. Every path below ends in a **bounded, enumerated allowlist**.

##### Step 1 (prerequisite) — Enforce TLS and prove it is in effect

Complete every part of Step 1 and pass its verification gate before touching Step 2.

1. **Require TLS on the database.** The generated Terraform already sets `rds.force_ssl = 1` for this database, so `terraform apply` puts it in place — there is no console step and no way to skip it. Where the parameter lives, and whether it needs a reboot, depends on the engine:

   - **RDS for PostgreSQL** — set in the instance-level `aws_db_parameter_group`. The parameter is **static**, so reboot the instance once so it takes effect:

     ```bash
     aws rds reboot-db-instance --db-instance-identifier <db_identifier>
     ```

   - **Aurora PostgreSQL** — set in the cluster-level `aws_rds_cluster_parameter_group` (a cluster parameter, so an instance-level group cannot carry it). The parameter is **dynamic** here, so no reboot is needed and `reboot-db-instance` does not apply to a cluster. `terraform apply` is sufficient.

   > Defaults differ by engine, which is why the generated Terraform always sets this explicitly rather than relying on them. **RDS for PostgreSQL:** `rds.force_ssl` defaults to `1` (on) on major version 15 and later; on 14 and earlier the default is `0` (off). **Aurora PostgreSQL:** the default is `0` (**off**) on version 16 and older, and `1` (on) only from version 17 — so on the Aurora version this guide pins, TLS is _not_ enforced by default.

   Either way, do not treat this as done because the code exists — step 4 below is the gate that proves it.

2. **Ship the RDS CA bundle with your Heroku app** so the client can verify the server certificate:

   ```bash
   curl -o config/rds-ca-bundle.pem https://truststore.pki.rds.amazonaws.com/global/global-bundle.pem
   git add config/rds-ca-bundle.pem && git commit -m "Add RDS CA bundle" && git push heroku main
   ```

3. **Prepare the AWS connection string with full certificate verification** (`verify-full`, not `require` — `require` encrypts but does not authenticate the server). This is the value the database handoff (Heroku CLI Cutover Sequence, step 5 below) will set; do **not** set it yet — the network path from Step 2 does not exist, and `DATABASE_URL` is still an add-on attachment value that `heroku config:set` refuses to overwrite:

   ```bash
   # Used in the handoff (step 5 of the cutover sequence), after Step 2's path is open. The handoff
   # reads the password into $TARGET_DB_PASSWORD with `read -s`, so it is never typed into shell history:
   # postgres://{{TARGET_DB_USER}}:${TARGET_DB_PASSWORD}@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=verify-full&sslrootcert=config/rds-ca-bundle.pem
   ```

4. **Verification gate.** From a host that can already reach the database (for example the workstation or bastion you ran `pg_restore` from), confirm enforcement is real rather than assumed:

   ```bash
   # (a) pg_hba rules must be hostssl, not host
   psql "$ADMIN_DATABASE_URL" -c "SELECT type, database, auth_method FROM pg_hba_file_rules;"

   # (b) a plaintext connection must be REJECTED
   psql "postgres://{{TARGET_DB_USER}}@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=disable"
   # Expected: FATAL: no pg_hba.conf entry for host "...", user "...", database "...", SSL off
   ```

   If (a) shows `host` instead of `hostssl`, or (b) succeeds, **stop here** — `rds.force_ssl` is not in effect (most often a missed reboot or a parameter group that was never attached). Do not open any network path until both checks pass.

##### Step 2 — Choose the narrowest connectivity path

Determine your runtime first: `heroku spaces:info --space <space_name>` succeeds only if the app runs in a Private Space; otherwise the app is on the Common Runtime. Then take the **first** path that applies.

**Path A — Private Space peered to your AWS VPC (preferred: no public exposure at all).**
Available on **Cedar**-generation Private Spaces. Private Space Peering establishes a private network connection between your dynos and an AWS VPC you control that does not traverse the public internet, so the database stays `Not publicly accessible` in private subnets.

```bash
heroku spaces:peering:info <space_name>          # Heroku-side account/VPC/CIDRs
# then request peering FROM your AWS account, and accept it on the Heroku side:
aws ec2 create-vpc-peering-connection --vpc-id <your_vpc_id> \
  --peer-vpc-id <heroku_vpc_id> --peer-owner-id <heroku_account_id>
heroku spaces:peerings:accept <pcx_id> --space <space_name>
```

Requirements and consequences:

- Your VPC must use an RFC 1918 CIDR that does not overlap the Private Space CIDRs (default `10.0.0.0/16`, `10.1.0.0/16`, `172.17.0.0/16`); check with `heroku spaces:peering:info` before requesting.
- Add a route for the Space CIDR to the route tables of the subnets holding the database.
- **Allowlist:** the Space's dyno CIDRs from `heroku spaces:peering:info` (e.g. `10.0.128.0/20`, `10.0.144.0/20`) — private ranges, a handful of entries.
- VPC peering is **not** available for **Fir**-generation Private Spaces. If your space is Fir, use Path B.

**Path B — Private Space stable outbound IPs (no peering available).**
Every Private Space, Cedar or Fir, egresses through a NAT gateway from "a small, stable list of IP addresses dedicated to the space." List them and allowlist those `/32`s:

```bash
heroku spaces:info --space <space_name>   # read the "Outbound IPs" line
```

**Allowlist:** each outbound IP as a `/32` (typically 4 addresses).

**Path C — Common Runtime plus a static-egress add-on.**
Common Runtime dynos have no controllable egress address — Heroku states you cannot control the originating IP address of outbound dyno requests, so there is no set of dyno IPs to allowlist. Do **not** compensate by widening the allowlist. Instead route the database connection through a SOCKS5 proxy add-on that owns static IPs, then allowlist the proxy:

- **QuotaGuard Static** — `heroku addons:create quotaguardstatic`. Provides a load-balanced pair of static IPs and a SOCKS5 tunnel (QGTunnel) that carries arbitrary TCP, PostgreSQL included, without application code changes.
- **Fixie Socks** — `heroku addons:create fixie-socks`. A standard SOCKS V5 proxy giving static outbound IPs for database and other TCP traffic; `fixie-wrench` forwards a local port for runtimes with no native SOCKS5 support.

Read the add-on's own dashboard for its current IP list — the addresses are per-plan and can change when you change plans.

**Allowlist:** the proxy's static IPs as `/32`s (typically 2).

Paths B and C send traffic over the public internet, so they additionally require the database to be publicly accessible **and** its DB subnet group to sit in subnets with an internet gateway route. The generated Terraform places the database in private subnets, so a Path B/C interim period means moving the DB subnet group as well — one more reason to prefer Path A and to keep the interim period short.

**There is no fourth path.** If you cannot enumerate a bounded allowlist by any of the routes above, the data-first interim approach is not viable for your setup: switch to `full_cutover` and migrate the database and application in one window instead.

##### Step 3 — Apply the allowlist in Terraform, never by hand in the console

Make every interim change in the generated Terraform and commit it, not through the RDS or EC2 console:

- A console edit is invisible to code review, so nobody sees that a database port was opened.
- A console edit is silently reverted by the next `terraform apply`, so the exposure exists only in the running account and never in Git — you cannot audit when it opened or whether it closed.

In `terraform/terraform.tfvars`, set the interim variables the generator emits, then plan and apply:

```hcl
interim_heroku_ingress_cidrs = ["203.0.113.10/32", "203.0.113.11/32"] # from Step 2
interim_db_public_access     = false                                  # true only on Path B or C
```

```bash
terraform plan -out=tfplan   # review the single added ingress rule before applying
terraform apply tfplan
```

Both variables default to closed (`[]` and `false`). `interim_heroku_ingress_cidrs = []` emits no ingress rule at all, and the variable rejects `0.0.0.0/0`.

##### Step 4 — Close the interim path after the rollback window

Not at cutover. From the database handoff (step 5 of the cutover sequence below) until Heroku is decommissioned, Heroku dynos reach the AWS database over this path — and a Phase 6 rollback puts Heroku back in front of customers **using that same path**. Closing it at `cutover_weight = 100` would make the rollback you are keeping Heroku alive for impossible. Do this only once the application has run on AWS at `cutover_weight = 100` for the full Phase 6 rollback window (72 hours) and you have decided not to roll back (Phase 7 lists it as the first lockdown item):

1. Reset both variables to their defaults (`interim_heroku_ingress_cidrs = []`, `interim_db_public_access = false`), then `terraform apply`. Confirm the plan removes the ingress rule.
2. Delete the interim variables and the gated ingress block from the Terraform, and remove the static-egress add-on if you provisioned one for Path C.
3. Tear down the peering connection if you used Path A: `heroku spaces:peerings:destroy <pcx_id> --space <space_name>`.
4. Confirm the application reaches the database over private VPC networking only, and that the database reports `Not publicly accessible`.
   {{ENDIF}}

{{IF migration_method == "dms"}}

#### Alternative: AWS DMS Bulk Migration

For databases over ~10GB, AWS DMS can provide a faster migration with less downtime:

⚠️ **Important limitation:** AWS DMS **cannot** perform continuous replication (CDC) with Heroku Postgres. Heroku does not grant the `REPLICATION` role required for logical replication slots. DMS is for **one-time bulk data migration** with a final cutover window only.

**DMS Setup Steps:**

1. Create a DMS replication instance (publicly accessible, same VPC as target RDS)
2. Create source endpoint pointing to Heroku Postgres (SSL mode: require)
3. Create target endpoint pointing to your AWS RDS/Aurora instance
4. Copy schema first: `pg_dump --schema-only` from Heroku → `pg_restore` to target
5. Create migration task with:
   - Migration type: "Migrate existing data" (NOT "Replicate data changes")
   - Target table prep mode: "Do nothing" (schema already copied)
   - LOB mode: "Full LOB mode"
6. Enable pre-migration assessment and review results
7. Start the migration task
8. After completion, perform final cutover using the Heroku CLI sequence below
   {{ENDIF}}

{{IF migration_method == "bucardo"}}

#### Alternative: Bucardo (Near-Zero Downtime)

For near-zero downtime migration using trigger-based replication:

**Requirements:**

- Dedicated EC2 instance (Ubuntu 20.04+) to run Bucardo
- PostgreSQL client matching source version
- Ability to create triggers on Heroku database
- Primary keys on all source tables

**Setup overview:** Bucardo performs an initial full copy, then switches to delta-push mode for continuous replication until cutover. See the detailed Bucardo setup procedure in your migration reference documentation.

**Note:** Bucardo does not support LOB migration. Stored functions/procedures must be migrated separately via `pg_dump --schema-only`.
{{ENDIF}}

{{IF migration_method == "wal_g"}}

#### Alternative: WAL-G (Minimal Downtime for Large Databases)

For large databases requiring minimal downtime via WAL-based replication:

**Requirements:**

- Dedicated EC2 instance for WAL-G processing
- S3 bucket for WAL archive storage
- Network access between Heroku Postgres and your AWS infrastructure

**Setup overview:** WAL-G captures write-ahead logs from the source database and replays them on the target, allowing continuous catch-up with minimal final cutover window. See the detailed WAL-G setup procedure in your migration reference documentation.
{{ENDIF}}

#### Heroku CLI Cutover Sequence

Regardless of migration method, the final data copy follows this sequence. Step 5 is the **database handoff** — the moment the AWS database becomes the primary for every writer. Whether that step happens here depends on your migration approach, and everything in Phase 5 and Phase 6 about "where the data is" follows from it.

```bash
# 1. Stop every writer before the final export, and keep them stopped until
#    cancellation or a finished database failback. maintenance:on does not stop
#    worker dynos, clock processes, or Scheduler one-offs, and under full cutover
#    those processes still write to Heroku Postgres after AWS becomes primary.
#    Record the formation and the Scheduler jobs first: the data-first handoff
#    and a cancellation both restore them.
heroku ps:scale -a {{app_name}} | tee heroku-formation-before-cutover.txt
heroku maintenance:on -a {{app_name}}
heroku ps:scale -a {{app_name}}    # print the types, then scale each one to 0
heroku ps:scale web=0 -a {{app_name}}   # repeat once per printed type: worker=0, clock=0, ...
heroku ps -a {{app_name}}          # must list no web, worker, clock, or run dynos
# If the Scheduler add-on is installed, write down each job, then turn every job off.

# 2. Final backup (safety net) — only after `heroku ps` shows no dynos
heroku pg:backups:capture -a {{app_name}}

# 3. If using pg_dump: run final migration now
# If using DMS/Bucardo/WAL-G: wait for final sync, then stop replication

# 4. Verify data in target database (read-only; imports nothing)
bash scripts/migrate-postgres.sh --verify
```

{{IF migration_approach == "interim_cutover_data_first"}}

Before step 5, read the AWS database password into a shell variable. Run this block on its own: `read -s`
takes the terminal, so pasted together with the commands below it would stop the handoff between
`addons:detach` and `config:set` in a shell without bracketed paste (bash before 5.1, including
macOS `/bin/bash`). The value is `db_password` in terraform/terraform.tfvars (with RDS Proxy, also
the `password` field of `{{DB_CREDENTIALS_SECRET}}`).

```bash
printf 'AWS database password: '; read -rs TARGET_DB_PASSWORD; echo
```

```bash
# 5. DATABASE HANDOFF — Heroku dynos switch to the AWS database over the interim path
#    (Interim Database Exposure Step 2 must be open and Step 1's gate must have passed).
#    DATABASE_URL is an add-on attachment value: `heroku config:set DATABASE_URL=…` fails with
#    "Cannot overwrite attachment values DATABASE_URL" until the attachment is detached.
#    Heroku also refuses to detach an add-on's LAST attachment ("Cannot destroy last attachment to
#    billing app"), so give the add-on a second name first: it keeps that name (and its data) as
#    HEROKU_POSTGRESQL_LEGACY_URL through the rollback window, and the detach removes only the
#    DATABASE name — DATABASE_URL becomes a plain config var that `config:set` can write.
heroku addons -a {{app_name}}                 # record the Heroku Postgres add-on name, e.g. postgresql-rectangular-1234 — you need it to fail back
heroku addons:attach <heroku-postgres-addon-name> --as HEROKU_POSTGRESQL_LEGACY -a {{app_name}}   # second attachment, so the next line is allowed
heroku addons:detach DATABASE -a {{app_name}} # removes the DATABASE name only; the add-on stays attached as HEROKU_POSTGRESQL_LEGACY with its data
#    The password comes from the $TARGET_DB_PASSWORD you read above, so it is not typed here (shell
#    history) and not filled into this file. `config:set` echoes every value it set, so its stdout goes
#    to /dev/null; a non-zero exit still shows, and step 7 checks the masked value.
heroku config:set DATABASE_URL="postgres://{{TARGET_DB_USER}}:${TARGET_DB_PASSWORD}@{{TARGET_DB_HOST}}:{{TARGET_DB_PORT}}/{{TARGET_DB_NAME}}?sslmode=verify-full&sslrootcert=config/rds-ca-bundle.pem" -a {{app_name}} >/dev/null
unset TARGET_DB_PASSWORD

# 6. Restore the formation and Scheduler jobs recorded in step 1. Confirm the web
#    dynos are up and the health path answers, then disable maintenance.
#    From here Heroku dynos write to the AWS database.
heroku ps:scale <web=N worker=N ... from heroku-formation-before-cutover.txt> -a {{app_name}}
heroku ps -a {{app_name}}    # web must be up, at the recorded quantity
curl -fsS -o /dev/null -w '%{http_code}\n' "https://{{app_name}}.herokuapp.com{{health_check_path}}"
heroku maintenance:off -a {{app_name}}

# 7. Verify application is working with new database (the sed masks the credentials; the value
#    `config:get` prints is the full URL, password included)
heroku config:get DATABASE_URL -a {{app_name}} | sed -E 's#://[^@]*@#://<credentials>@#'   # must show {{TARGET_DB_HOST}}
```

**From this point the AWS database is the single primary** for Heroku dynos and, once deployed, for AWS compute. Heroku Postgres is a frozen pre-handoff snapshot that stays attached to the app as `HEROKU_POSTGRESQL_LEGACY` (`HEROKU_POSTGRESQL_LEGACY_URL`): keep the add-on (do not `addons:destroy` or `addons:detach HEROKU_POSTGRESQL_LEGACY` it) through the Phase 6 rollback window — it is the target of a database failback — and keep the interim path open for the same period (Interim Database Exposure Step 4). Because every writer shares one database, the Phase 5 weighted canary is safe and a DNS rollback at any weight moves no data.

{{ELSE}}

**Full cutover: Heroku is never repointed at AWS.** You chose to migrate the database and the application together in one maintenance window (Clarify Q6b), and the generated Terraform opens no network path from Heroku to the AWS database — so there is no step 5/6 here. Heroku stays in maintenance mode on Heroku Postgres (its data is now your rollback snapshot), the AWS application is configured with the AWS database, and Phase 5 moves traffic in a single step. Workers, clock processes, and Scheduler stay at the step 1 stop until you cancel this window or finish a database failback: `heroku maintenance:off` does not restore them, and leaving them running writes to the old Heroku Postgres after AWS is primary. Run steps 1–4 at the **start** of the maintenance window, immediately before Phase 5. To cancel before Phase 5 completes, scale back to `heroku-formation-before-cutover.txt`, re-enable the Scheduler jobs you wrote down, confirm web answers, then `heroku maintenance:off -a {{app_name}}`. That reopens Heroku on Heroku Postgres with no data moved, and steps 1–4 must be repeated at the start of the real window because Heroku Postgres will have received writes since this export.

{{ENDIF}}

**After decommission only (Phase 7, once the rollback window has closed):**

```bash
# Destroy Heroku Postgres — only after Phase 6's 72-hour window with no trigger fired
# heroku addons:destroy <heroku-postgres-addon-name> -a {{app_name}}
```

{{ENDIF}}
{{IF has_redis}}

### Redis Migration (Heroku Redis → ElastiCache Valkey)

**Strategy:** Export Redis data using `DUMP`/`RESTORE` or `redis-cli --rdb` depending on dataset size. ElastiCache Valkey accepts Redis OSS RDB files and `redis-cli`/Redis client libraries unchanged.

#### Pre-Migration Steps

1. Check current Redis memory usage and key count:

   ```bash
   heroku redis:info -a {{app_name}}
   ```

2. Determine migration approach:
   - **Small dataset (< 1 GB):** Use key-by-key `DUMP`/`RESTORE`
   - **Large dataset (≥ 1 GB):** Use RDB snapshot transfer

#### Execute Migration (Small Dataset)

```bash
bash scripts/migrate-redis.sh
```

Or execute manually using `redis-cli`:

```bash
# Connect to source and dump keys
redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
  -a "{{SOURCE_REDIS_PASSWORD}}" --tls \
  --scan --pattern '*' | while read key; do
    redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
      -a "{{SOURCE_REDIS_PASSWORD}}" --tls \
      DUMP "$key" | redis-cli -h {{TARGET_REDIS_HOST}} -p {{TARGET_REDIS_PORT}} \
      -a "{{TARGET_REDIS_PASSWORD}}" --tls \
      RESTORE "$key" 0 -
done
```

#### Execute Migration (Large Dataset)

```bash
# Generate RDB snapshot from source
redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
  -a "{{SOURCE_REDIS_PASSWORD}}" --tls \
  --rdb heroku_redis.rdb

# Import to ElastiCache (use S3 as intermediary)
aws s3 cp heroku_redis.rdb s3://{{MIGRATION_BUCKET}}/redis/heroku_redis.rdb
# Then use ElastiCache seed-from-S3 or restore from backup
```

#### Post-Migration Verification

```bash
# Compare key counts
echo "Source keys:" && redis-cli -h {{SOURCE_REDIS_HOST}} -p {{SOURCE_REDIS_PORT}} \
  -a "{{SOURCE_REDIS_PASSWORD}}" --tls DBSIZE
echo "Target keys:" && redis-cli -h {{TARGET_REDIS_HOST}} -p {{TARGET_REDIS_PORT}} \
  -a "{{TARGET_REDIS_PASSWORD}}" --tls DBSIZE
```

{{ENDIF}}
{{IF has_kafka}}

### Kafka Migration (Heroku Kafka → Amazon MSK)

**Strategy:** Use MirrorMaker 2 or topic recreation with producer replay for migration.

#### Pre-Migration Steps

1. Document current topic configuration:

   ```bash
   heroku kafka:topics -a {{app_name}}
   ```

2. Record consumer group offsets for replay:

   ```bash
   heroku kafka:consumer-groups -a {{app_name}}
   ```

#### Execute Migration

##### Option A: Topic Recreation (recommended for most cases)

1. Create topics on MSK matching source configuration:

   ```bash
   # For each topic, create with matching partitions and replication
   aws kafka create-topic \
     --cluster-arn {{MSK_CLUSTER_ARN}} \
     --topic-name {{TOPIC_NAME}} \
     --partitions {{PARTITION_COUNT}} \
     --replication-factor {{REPLICATION_FACTOR}}
   ```

2. Configure producers to write to MSK endpoint.

3. Replay historical data if needed using consumer offset reset.

##### Option B: MirrorMaker 2 (for zero-downtime with large backlogs)

```bash
# Configure MirrorMaker 2 to replicate from Heroku Kafka to MSK
# mm2.properties template:
clusters = source, target
source.bootstrap.servers = {{SOURCE_KAFKA_BROKERS}}
target.bootstrap.servers = {{TARGET_MSK_BROKERS}}
source->target.enabled = true
source->target.topics = .*
```

#### Post-Migration Verification

```bash
# Verify topic list on MSK
aws kafka list-topics --cluster-arn {{MSK_CLUSTER_ARN}}

# Verify message counts per topic/partition
kafka-consumer-groups.sh --bootstrap-server {{TARGET_MSK_BROKERS}} \
  --describe --all-groups
```

{{ENDIF}}

---

````
