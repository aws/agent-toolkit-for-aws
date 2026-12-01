# Source: Amazon S3 table buckets

## Contents

- What arrives
- Whether row questions answer
- Before you connect
- Roles and grants
- Connect
- Check that it worked
- What breaks

## What arrives

An S3 table bucket reaches AWS Context through an AWS Glue Data Catalog connection that points at the bucket's own catalog, `catalog/s3tablescatalog/<bucket>`. Each namespace in the bucket is a Glue database in that catalog.

| S3 Tables item | In the agent context |
|---|---|
| Table | An `AWS::CONTEXT::TABLE` node with its name, description, table ARN, `tableBucketArn`, `tableNamespace`, `tableFormat` and `updatedAt` |
| Column | An `AWS::CONTEXT::COLUMN` node with its name, data type, description and `partitionTransform`, linked from its table by `AWS::CONTEXT::HAS_COLUMN` |
| Namespace, table bucket | No node |

- A table's description is its Iceberg table property `comment`. A column's description is its Iceberg field doc. Ask the data owner to write both before the build. This skill does not change the tables.
- The table ARN has the form `arn:aws:glue:<region>:<account-id>:table/s3tablescatalog/<bucket>/<namespace>/<table>`.
- Node ids have the form `s3Table:<URL-encoded table bucket ARN>:<namespace>:<table>` and `s3TableColumn:<URL-encoded table node id>:<column>`. Copy them from Search, and never build one.
- Tables that existed before the connection arrive with no change to them. Wait as `arrival-check.md`, "Waiting windows", says.
- A later change arrives with no sync and no new connection: appended or deleted rows, a new column, a new table, a new comment, a renamed column or a partition change.
- A namespace that the connection's scope does not name does not arrive.
- A Glue mapping uses the system `data` ontology.
- A general purpose S3 bucket is different: its tables come through their Glue database (`source-glue-tables.md`).

## Whether row questions answer

Row questions on S3 Tables tables answer, through agentic retrieval and through `aws context execute-sql`. Questions over list and struct columns answer too.

| Iceberg type | What `execute-sql` returns |
|---|---|
| `decimal` | `DOUBLE` |
| `date` | `TIMESTAMP` |
| `boolean` | `BIGINT`, 1 or 0 |
| `timestamptz` | `TIMESTAMP`, with the time zone dropped |
| `list`, `struct` | JSON text |

- In `execute-sql`, name each table by its quoted table ARN, and select only the columns and rows the question needs.
- A timestamp literal with a UTC offset answers 400 `... not in format 'yyyy-MM-dd HH:mm:ss'`. Convert the instant to the query's verified time basis before formatting it without an offset. If that basis is unknown, report the limitation.

## Before you connect

| Check | Ready when | Who fixes it |
|---|---|---|
| S3 Tables integration with the Glue Data Catalog | `aws glue get-catalog --catalog-id s3tablescatalog` answers in the Region, and `aws glue get-catalogs --parent-catalog-id s3tablescatalog` lists the bucket | The account owner, after its own yes. This skill does not create it. The integration covers every table bucket in the account and Region, so creating it is the owner's decision. The S3 Tables guide gives the steps, "Integrating Amazon S3 Tables with AWS analytics services" |
| Access mode of the integration | Known, and the administrator has confirmed effective access on each selected table. `CreateTableDefaultPermissions` that grant `ALL` to `IAM_ALLOWED_PRINCIPALS` suggest IAM access control and empty defaults suggest Lake Formation, but they describe defaults for new tables, not the access on existing ones | The account owner or the Lake Formation administrator says which applies |
| Glue catalog discovery | The account has opted in, as for Glue tables (`source-glue-tables.md`, "Before you connect") | The account owner |
| Table and column names | All lowercase. The S3 Tables guide says a table with capital letters in its name or definition is not visible in the Glue Data Catalog | The data owner |
| Tables | `aws glue get-tables --catalog-id <account-id>:s3tablescatalog/<bucket> --database-name <namespace>` lists them with their columns | The data owner |
| Comments | Each table a question needs has an Iceberg `comment`, and each column a field doc | The data owner |

## Roles and grants

Create both roles in the agent context's account. Give the S3 table bucket connection its own ingestion role.

The trust and permissions below are placeholders for source-ARN scoping. The setup tests used `aws:SourceAccount` alone in the Glue trust and allowed `context:IngestAgentContext` on `*` without a condition. The service owners have yet to confirm whether this source supplies `aws:SourceArn` for the trust, whether the ingestion action supports `context:SourceArn`, and which values apply. Add neither condition during setup.

Ingestion role trust:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "glue.amazonaws.com"},
  "Action": "sts:AssumeRole",
  "Condition": {"StringEquals": {"aws:SourceAccount": "111122223333"}}}]}
```

Ingestion role permissions:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "context:IngestAgentContext", "Resource": "*"},
  {"Effect": "Allow", "Action": "glue:SendMetadata",
   "Resource": ["arn:aws:glue:<region>:111122223333:catalog", "arn:aws:glue:<region>:111122223333:catalog/*"]}]}
```

- `glue:SendMetadata` must allow the plain `catalog` ARN. With `catalog/*` alone, changes stop arriving and nothing reports it.
- Use an ingestion role supplied by its owner or a policy the service team has confirmed for this bucket catalog.
- The ingestion role needs no Lake Formation permission, in either access mode.

Data access role trust: the one in `permissions.md`, "The data access role".

Data access role permissions, for an integration with IAM access control:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow",
   "Action": ["glue:GetCatalog", "glue:GetCatalogs", "glue:GetDatabase", "glue:GetDatabases", "glue:GetTable", "glue:GetTables"],
   "Resource": ["arn:aws:glue:<region>:111122223333:catalog",
                "arn:aws:glue:<region>:111122223333:catalog/s3tablescatalog",
                "arn:aws:glue:<region>:111122223333:catalog/s3tablescatalog/<bucket>",
                "arn:aws:glue:<region>:111122223333:database/s3tablescatalog/<bucket>/<namespace>",
                "arn:aws:glue:<region>:111122223333:table/s3tablescatalog/<bucket>/<namespace>/*"]},
  {"Effect": "Allow", "Action": ["s3tables:GetTableBucket", "s3tables:ListNamespaces"],
   "Resource": "arn:aws:s3tables:<region>:111122223333:bucket/<bucket>"},
  {"Effect": "Allow", "Action": ["s3tables:GetNamespace", "s3tables:ListTables"],
   "Resource": "arn:aws:s3tables:<region>:111122223333:bucket/<bucket>",
   "Condition": {"StringEquals": {"s3tables:namespace": "<namespace>"}}},
  {"Effect": "Allow", "Action": ["s3tables:GetTable", "s3tables:GetTableMetadataLocation", "s3tables:GetTableData"],
   "Resource": ["<ARN of each approved table>"]}]}
```

- Have the administrator confirm effective access on each selected table. In IAM mode, put `GetTableBucket` and any approved `ListNamespaces` on the named bucket. Limit `GetNamespace` and `ListTables` on that bucket with `StringEquals` on `s3tables:namespace`. Grant `GetTable`, `GetTableMetadataLocation`, and `GetTableData` on the approved table ARNs, or apply the same namespace condition if every table in that namespace is approved.
- Row answers read the table data with `s3tables:GetTableData`.

In Lake Formation mode, use the administrator's approved access path. Use the full-table grant only when every caller may read every row and column. For restricted tables, preserve the filters, omit direct table-data grants, and verify an allowed and a denied case. Stop if that path cannot be verified.

The following statement was present in a working Lake Formation configuration. Have the administrator confirm which actions the approved access path requires before including them.

```json
{"Effect": "Allow",
 "Action": ["lakeformation:GetDataAccess", "lakeformation:GetTemporaryGlueTableCredentials"],
 "Resource": "*"}
```

The full-table grant, only when every caller may read every row and column: a Lake Formation administrator grants the data access role `DESCRIBE` on the namespace and `DESCRIBE` and `SELECT` on each table, after the user's yes. Show the administrator these exact commands:

```bash
aws lakeformation grant-permissions --region <region> \
  --principal DataLakePrincipalIdentifier=<data access role ARN> \
  --resource '{"Database": {"CatalogId": "<account-id>:s3tablescatalog/<bucket>", "Name": "<namespace>"}}' \
  --permissions DESCRIBE
aws lakeformation grant-permissions --region <region> \
  --principal DataLakePrincipalIdentifier=<data access role ARN> \
  --resource '{"Table": {"CatalogId": "<account-id>:s3tablescatalog/<bucket>", "DatabaseName": "<namespace>", "Name": "<table>"}}' \
  --permissions DESCRIBE SELECT
```

- For a table bucket under SSE-KMS, the S3 Tables guide requires the reading role to be allowed to use the key ("Granting IAM principals permissions to work with encrypted tables in integrated AWS analytics services"). Name the key grant in the plan. The key's owner makes it after the user's yes. Ask one row question before relying on it.
- Never change the integration's access mode, its default permissions or a Lake Formation grant to make a step work.

## Connect

1. After the user's yes to the plan, confirm the integration, the opt-in and both roles.
2. Create the connection. Its data source is the bucket's catalog, not the root catalog and not the table bucket ARN. Its scope names the namespace as the Glue database:

   ```bash
   aws context create-connection --region <region> --name <name> --client-token <token> \
     --data-source "type=GLUE_DATA_CATALOG,location={arn=arn:aws:glue:<region>:<account-id>:catalog/s3tablescatalog/<bucket>}" \
     --scope '{"selectors": [{"path": [{"level": "glueDatabase", "id": "<namespace>"}]}]}' \
     --access-config "iamRole={roleArn=<data access role ARN>}" \
     --ingestion-config "roleArn=<ingestion role ARN>"
   ```

3. Map it on the agent context. The mapping names the system `data` ontology, `arn:aws:context:<region>::ontology/data`.

- The connection's `ACTIVE` says nothing about content.
- A scope can name a namespace at most. A `glueTable` level answers 400.

## Check that it worked

- On the catalog side, list each table's columns with `aws glue get-tables --catalog-id <account-id>:s3tablescatalog/<bucket> --database-name <namespace>`. Count only current columns: a renamed column stays in the list with `iceberg.field.current` set to `false` in its `Parameters`.
- On the agent context side, find each table with Search filtered to table nodes (`arrival-check.md`). A table is present when a returned node's `tableBucketArn`, `tableNamespace` and `name` all equal the table's.
- Compare each table's columns by name on two reads. After a rename, the old column's node stays with no node type and no edge. Compare current names only, or the count never matches.
- Require an expected row answer citing that connection's intended table. It is the proof that the data access role reads the rows. A failed or unavailable check stays pending or unknown.

## What breaks

Treat an access error as a reason to investigate the named source and principal before proposing any grant.

| Symptom | Cause | Who fixes it |
|---|---|---|
| Nothing arrives, and the connection reads `ACTIVE` | The account has not opted in, or an ingestion role grant is missing (`troubleshooting.md`, "Nothing arrived") | The account owner for the opt-in. The role's owner corrects a grant after a yes |
| Changes stop arriving while older tables stay | The ingestion role's `glue:SendMetadata` covers `catalog/*` but not `catalog` | The role's owner, after a yes. Recount after the approved permission fix. If a change remains missing, report its identifier and time to the owner (`troubleshooting.md`, "Reporting a problem"). Never repeat a data commit to repair metadata delivery |
| CreateConnection answers 400 `Glue Data Catalog data source not found.` | The bucket or the namespace does not exist, or the location is the default catalog with the namespace as the database. The message is the same for all three | Read `aws glue get-catalogs --parent-catalog-id s3tablescatalog` and `get-tables`, then point the location at `catalog/s3tablescatalog/<bucket>` |
| CreateConnection answers 400 `dataSource.location.arn for a GLUE_DATA_CATALOG connection must be the account's default catalog (...:catalog) or an S3 Tables catalog (...:catalog/s3tablescatalog/<bucket>).` | The location is the `s3tablescatalog` parent | Name the bucket's catalog |
| CreateConnection answers 400 `dataSource.location.arn for a GLUE_DATA_CATALOG connection must be a Glue ARN (arn:{partition}:glue:...).` | The location is the table bucket ARN | Name the bucket's Glue catalog ARN |
| CreateConnection answers 400 `... GLUE_DATA_CATALOG scopes filter to glueDatabase at most.` | The scope names a table | Scope the namespace |
| A namespace's tables are missing | The scope does not name that namespace | Plan a connection or selector for it, show the change, and get a yes |
| A row question declines and names an S3 `Access Denied`. `execute-sql` answers an access error (`troubleshooting.md`, "Errors by text") | The data access role lacks `s3tables:GetTableData` | The role's owner, after a yes |
| A row question declines and names `glue:GetTable`. `execute-sql` answers 400 `... is not authorized to perform: glue:GetTable on resource: ...` | The data access role lacks `glue:GetTable` on the catalog ARNs | The role's owner, after a yes |
| A table's column count never matches the source | A renamed column's old node stays beside the new one | Compare current column names only ("Check that it worked") |
| A time value comes back without its zone | `timestamptz` is returned as `TIMESTAMP` with the zone dropped | Nobody. Tell the user that the zone is not returned |
