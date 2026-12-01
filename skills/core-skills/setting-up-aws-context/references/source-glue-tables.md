# Source: AWS Glue Data Catalog tables

## Contents

- What arrives
- Whether row questions answer
- Before you connect
- Roles and grants
- Connect
- Check that it worked
- What breaks

## What arrives

| Glue item | In the agent context |
|---|---|
| Database | An `AWS::CONTEXT::SCHEMA` node with its name and description |
| Table | An `AWS::CONTEXT::TABLE` node with its name, description, database and table ARN |
| Column | An `AWS::CONTEXT::COLUMN` node with its name, data type, description and whether it is a partition key, linked from its table by `AWS::CONTEXT::HAS_COLUMN` |
| Glossary term | A term node with its definition, linked by `AWS::CONTEXT::TAGGED_WITH` from each column that carries it |
| Metadata form | An attachment node holding the form, linked from its table |
| Table parameters | Nothing |

- Every table and view arrives as metadata, whatever its format. Rows stay in S3 and are read with SQL at question time.
- Business metadata is the main input for table answers: table descriptions, column comments and glossary terms. Write them before building the agent context.
- A glossary term reaches an agent context only once a column in the connection's scope carries it.
- A Glue mapping uses the system `data` ontology.

## Whether row questions answer

| Format | Row questions |
|---|---|
| Parquet registered in Glue, including Hive-partitioned tables | Answer |
| CSV with a header line on `LazySimpleSerDe` | Answer |
| CSV on `OpenCSVSerde`, every column text | Answer |
| Any other format, or an Athena view | Ask one row question on the table before relying on it |

- A refused format comes back as a declined answer inside an HTTP 200 response, not as an error.
- Read a table's format with `aws glue get-table --database-name <db> --name <table>`: its `InputFormat` and `SerDeInfo`.

## Before you connect

| Check | Ready when | Who fixes it |
|---|---|---|
| Glue catalog discovery | The account has opted in, once per account and Region, with "Enable auto-discovery" on the AWS Glue step of the AWS Context console. Ask the account owner whether it is on. Create the agent context after the opt-in. Tables arriving prove it. When none arrive, the owner checks that step in the console | The account owner |
| Table descriptions | Every table a question needs says, in business words, what one row is, the process it serves, the rules for using it and the keys it joins on | `managing-data-catalog` |
| Column comments | Every column a question needs has a comment, and every code a question needs is explained there. Glue caps a comment at 255 characters, so put a long definition in the table description | `managing-data-catalog` |
| Look-alike tables | Each archive, staging or copy table says in its description that it is a copy, or the connection's scope leaves it out | `managing-data-catalog` |
| Glossary terms | Each term a question needs is attached to its columns, at most 10 per table and 5 per column | `managing-data-catalog` |
| Partitions | Every partition a question reads is registered | The data owner |
| Formats | Every table a row question needs is in a format that answers | The data owner |

Opt in to Glue catalog discovery before attaching glossary terms.

Report coverage as counts with their denominators, such as "12 of 19 tables have a description that says what one row is".

## Roles and grants

- Use the ingestion and data access policies in `permissions.md`.
- The data access role's S3 read grants are for tables that IAM controls. For tables Lake Formation manages, the Lake Formation administrator's approved access path applies (`permissions.md`, "Lake Formation").
- Table files under a customer managed key need `kms:Decrypt` for the data access role.

## Connect

1. Confirm the opt-in and both roles.
2. Create the connection. Its data source is the Glue Data Catalog, named by the catalog ARN. Its scope names each database the questions need, one selector per database:

   ```bash
   aws context create-connection --region <region> --name <name> --client-token <token> \
     --data-source "type=GLUE_DATA_CATALOG,location={arn=arn:aws:glue:<region>:<account-id>:catalog}" \
     --scope '{"selectors": [{"path": [{"level": "glueDatabase", "id": "<database>"}]}]}' \
     --access-config "iamRole={roleArn=<data access role ARN>}" \
     --ingestion-config "roleArn=<ingestion role ARN>"
   ```

3. Map it on the agent context. The mapping names the system `data` ontology, `arn:aws:context:<region>::ontology/data`.

- A Glue database that does not exist answers 400 `Glue Data Catalog data source not found.` at create.
- A catalog in another Region answers 400.
- Scope each connection to the databases the questions need. A broad scope brings every look-alike table.

## Check that it worked

- Content keeps arriving after `ACTIVE`, and columns can arrive after their tables. Wait as `arrival-check.md`, "Waiting windows", says, with read calls only.
- Compare each table's columns by name against `aws glue get-tables`, on two reads (`arrival-check.md`).
- Ask one row question on a table in an answering format. That question is the proof that the data access role reads the rows.

## What breaks

| Symptom | Cause | Fix |
|---|---|---|
| No table arrives, and everything reads `ACTIVE` | The account has not opted in to Glue catalog discovery | The account owner opts in. Create the agent context after the opt-in |
| No table arrives, and the opt-in is in place | The ingestion role lacks `glue:SendMetadata` on the catalog ARN, or a trust or `context:SourceArn` condition does not match | The role's owner corrects the grant after a yes. Then ask the table's owner to send it again, or report it (`troubleshooting.md`) |
| A row question declines while metadata questions answer | The format, a data access role grant or a Lake Formation permission | `troubleshooting.md`, "Declined answers" |
| A live change does not show | Not yet arrived | Count again after a wait |
