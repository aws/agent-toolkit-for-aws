# Source: AWS Glue Data Catalog tables in another account

## Contents

- What this covers
- Confirm the owner's grants first
- Roles and grants
- Connect
- Check that it worked
- What breaks

In this file the consumer is the account that holds the agent context, `111122223333`. The owner is the account that holds the Glue Data Catalog database and its Amazon S3 bucket, `<owner-account-id>`.

## What this covers

- An agent context can map a Glue Data Catalog database that another account owns in the same Region. This file covers tables that IAM controls, with files in Amazon S3.
- Tables and columns arrive as for a Glue source in the same account (`source-glue-tables.md`). Wait as `arrival-check.md`, "Waiting windows", says. A change in the owner's catalog arrives with no sync.
- Row questions answer through agentic retrieval. The consumer's data access role reads the owner's catalog and files, and the owner's CloudTrail shows its `GetTable` calls.
- `aws context execute-sql` answers 400 `... must be a table in the agent context's account.` for a table in another account. Ask through AgenticRetrieveStream, or with `aws context agentic-retrieve` (`arrival-check.md`, "Ask the three questions").
- Only the owner opts in to Glue catalog discovery, in the owner's account and Region.
- For any other source in another account, tell the user it is not covered here and point to the AWS Context documentation. That includes tables Lake Formation manages, an owner bucket under a customer managed key, S3 table buckets, knowledge bases and Amazon Redshift.

## Confirm the owner's grants first

Do these steps in this order. The skill creates no connection and no agent context until step 5.

1. Show the plan and get the user's yes. Name the owner account, the Region, the database, the bucket and the table prefix, and show the exact statements the owner will be asked to add.
2. Create the data access role and the ingestion role in the consumer account ("Roles and grants"). The owner's policies name them by ARN, so they come first.
3. Give the owner the exact statements for its Glue catalog resource policy and its bucket policy ("Roles and grants"). The skill never writes in the owner's account.
4. Only the source owner opts in, merges the approved statements through its policy-management process, preserves all existing statements, and confirms the catalog policy, bucket ARN and prefix policy, and opt-in before connection creation. The owner's read-backs:
   - `aws glue get-resource-policy --region <region>` shows the data access role's reads on `catalog`, `database/<database>` and `table/<database>/*`, its `glue:GetCatalog` and `glue:GetCatalogs` on `catalog/*`, and the ingestion role's `glue:SendMetadata` on `catalog` and `catalog/*`;
   - `aws s3api get-bucket-policy --bucket <bucket>` shows the data access role's `s3:GetObject` and `s3:ListBucket`;
   - the owner's account has opted in to Glue catalog discovery in the Region, on the AWS Glue step of the AWS Context console.
5. Create the connection only after the owner's confirmation.

Why this order:

- A missing ingestion grant shows no error anywhere. CreateConnection checks only the data access role's reads and answers 201 without the ingestion grant. The connection and the agent context then read `ACTIVE` and stay empty.
- The consumer cannot read the owner's catalog policy. A Glue `GetCatalog` on another account's default catalog answers `Cross account catalog references are not allowed.` Only the owner's read of its own policy confirms the grant.
- Never map a connection to another account's catalog before the owner's confirmation. If a mapped connection turns out to lack the grant, tell the user and the owner at once. Changing the mapping is their decision.

## Roles and grants

Create both roles in the consumer account. The caller who asks needs nothing in the owner's account.

### The owner's Glue catalog resource policy

The owner adds these statements to its existing policy:

```json
[{"Sid": "ContextDataAccessRead", "Effect": "Allow",
  "Principal": {"AWS": "arn:aws:iam::111122223333:role/<data access role>"},
  "Action": ["glue:GetCatalog", "glue:GetCatalogs", "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable",
             "glue:GetTables", "glue:GetPartition", "glue:GetPartitions", "glue:BatchGetPartition", "glue:SearchTables"],
  "Resource": ["arn:aws:glue:<region>:<owner-account-id>:catalog",
               "arn:aws:glue:<region>:<owner-account-id>:database/<database>",
               "arn:aws:glue:<region>:<owner-account-id>:table/<database>/*"]},
 {"Sid": "ContextDataAccessCatalogs", "Effect": "Allow",
  "Principal": {"AWS": "arn:aws:iam::111122223333:role/<data access role>"},
  "Action": ["glue:GetCatalog", "glue:GetCatalogs"],
  "Resource": "arn:aws:glue:<region>:<owner-account-id>:catalog/*"},
 {"Sid": "ContextIngestionSend", "Effect": "Allow",
  "Principal": {"AWS": "arn:aws:iam::111122223333:role/<ingestion role>"},
  "Action": "glue:SendMetadata",
  "Resource": ["arn:aws:glue:<region>:<owner-account-id>:catalog", "arn:aws:glue:<region>:<owner-account-id>:catalog/*"]}]
```

- The owner reads the current policy with `aws glue get-resource-policy --region <region>`. For an existing Glue policy, submit the merged document with `--policy-exists-condition MUST_EXIST --policy-hash-condition <PolicyHash>`. After confirmed absence (the read answers `EntityNotFoundException`), use `--policy-exists-condition NOT_EXIST` and omit the hash. Re-read on conflict.
- If existing Lake Formation cross-account grants require `--enable-hybrid TRUE` (AWS Glue guide, "Granting cross-account access"), the owner must include it to proceed.
- Without `glue:GetCatalog` on `catalog/*`, CreateConnection answers 403.

### The owner's bucket policy

```json
[{"Sid": "ContextDataAccessObjects", "Effect": "Allow",
  "Principal": {"AWS": "arn:aws:iam::111122223333:role/<data access role>"},
  "Action": "s3:GetObject", "Resource": "arn:aws:s3:::<bucket>/<table prefix>/*"},
 {"Sid": "ContextDataAccessList", "Effect": "Allow",
  "Principal": {"AWS": "arn:aws:iam::111122223333:role/<data access role>"},
  "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::<bucket>",
  "Condition": {"StringLike": {"s3:prefix": ["<table prefix>/*", "<table prefix>/"]}}}]
```

- The bucket example contains additions to `Statement`; the owner applies the complete merged policy.

### The data access role

Trust:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "context.amazonaws.com"},
  "Action": ["sts:AssumeRole", "sts:TagSession", "sts:SetSourceIdentity", "sts:SetContext"],
  "Condition": {"StringEquals": {"aws:SourceAccount": "111122223333"}}}]}
```

The setup tests used `aws:SourceAccount` as the only condition in this trust. Leave `aws:SourceArn` out of this template during setup. The service owners have yet to confirm which call paths supply it and what value each supplies.

Permissions:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow",
   "Action": ["glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables", "glue:GetPartition",
              "glue:GetPartitions", "glue:BatchGetPartition", "glue:SearchTables"],
   "Resource": ["arn:aws:glue:<region>:<owner-account-id>:catalog",
                "arn:aws:glue:<region>:<owner-account-id>:database/<database>",
                "arn:aws:glue:<region>:<owner-account-id>:table/<database>/*"]},
  {"Effect": "Allow", "Action": ["glue:GetCatalog", "glue:GetCatalogs"],
   "Resource": ["arn:aws:glue:<region>:<owner-account-id>:catalog", "arn:aws:glue:<region>:<owner-account-id>:catalog/*"]},
  {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::<bucket>/<table prefix>/*"},
  {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::<bucket>",
   "Condition": {"StringLike": {"s3:prefix": ["<table prefix>/*", "<table prefix>/"]}}}]}
```

- `glue:GetCatalog` must allow both `catalog` and `catalog/*` in the role's own policy as well as in the owner's policy. With `catalog` alone, CreateConnection answers 403.
- The administrator provides any Lake Formation access this role needs.

### The ingestion role

The trust and permissions below are placeholders for source-ARN scoping. The setup tests used `aws:SourceAccount` alone in the Glue trust and allowed `context:IngestAgentContext` on `*` without a condition. The service owners have yet to confirm whether this source supplies `aws:SourceArn` for the trust, whether the ingestion action supports `context:SourceArn`, and which values apply. Add neither condition during setup.

Trust:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "glue.amazonaws.com"},
  "Action": "sts:AssumeRole",
  "Condition": {"StringEquals": {"aws:SourceAccount": ["111122223333", "<owner-account-id>"]}}}]}
```

- The condition names the consumer account and the owner account. Name no other account.

Permissions:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "context:IngestAgentContext", "Resource": "*"},
  {"Effect": "Allow", "Action": "glue:SendMetadata",
   "Resource": ["arn:aws:glue:<region>:<owner-account-id>:catalog", "arn:aws:glue:<region>:<owner-account-id>:catalog/*"]}]}
```

## Connect

After the owner's confirmation:

1. Create the connection. Its location is the owner's catalog ARN, and its scope names the database:

   ```bash
   aws context create-connection --region <region> --name <name> --client-token <token> \
     --data-source "type=GLUE_DATA_CATALOG,location={arn=arn:aws:glue:<region>:<owner-account-id>:catalog}" \
     --scope '{"selectors": [{"path": [{"level": "glueDatabase", "id": "<database>"}]}]}' \
     --access-config "iamRole={roleArn=<data access role ARN>}" \
     --ingestion-config "roleArn=<ingestion role ARN>"
   ```

2. Map it on the agent context. The mapping names the system `data` ontology, `arn:aws:context:<region>::ontology/data`.

- A scope is required for a connection to another account's catalog.
- A 201 confirms the catalog create-time checks. Verify ingestion and row access separately.

## Check that it worked

- Ask the owner for each table's column list from its own account, `aws glue get-tables --region <region> --database-name <database>`. Match the owner's table ARN, and compare the columns by name on two reads (`arrival-check.md`).
- Ask one row question on one table through AgenticRetrieveStream or `aws context agentic-retrieve`. Require an expected row answer citing that connection's intended table. It is the proof that the data access role reads the owner's rows. A failed or unavailable check stays pending or unknown.
- The owner can confirm the reads in its CloudTrail: `GetTable` calls by the consumer's data access role.

## What breaks

| Symptom | Cause | Who fixes it |
|---|---|---|
| CreateConnection answers 400 `dataSource.location.arn is a cross-account data source; it must be owned by the caller's account.` | The location is a database ARN in another account | Name the owner's catalog ARN and scope the database |
| CreateConnection answers 400 `scope is required for a connection to another account's default AWS Glue catalog: ...` | No scope | Add the database selector |
| CreateConnection answers 403 `The Glue Data Catalog or a database in the connection's scope could not be read with the connection's data access role. It may not exist, or its owner may not have granted that role access.` | A data access grant is missing on either side. The text is the same for every missing grant. Check `glue:GetCatalog` on `catalog/*` first, in the owner's policy and in the role's own policy | The owner for its policy. The role's owner for the role, after a yes |
| The connection and the agent context read `ACTIVE`, nothing arrives, statistics show 0 pending and 0 failed, and answers find nothing relevant | The owner's catalog policy does not allow the ingestion role `glue:SendMetadata` | Tell the user and the owner at once. The owner adds the grant after its own yes. Nothing in the consumer account shows this cause |
| Row answers report an internal error | The owner's bucket policy, or the role's own policy, lacks `s3:GetObject` or `s3:ListBucket` | The owner for the bucket policy. The role's owner for the role, after a yes |
| `execute-sql` answers 400 `... must be a table in the agent context's account.` | `execute-sql` reads only tables in the agent context's account | Ask through AgenticRetrieveStream or `aws context agentic-retrieve` |
| CreateConnection answers 400 `glueConnectionMappings[0].path[0].id must belong to the caller's account, partition and Region.` | A Redshift namespace in another account | Not covered by this skill |
