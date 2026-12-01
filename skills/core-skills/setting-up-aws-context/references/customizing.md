# Customizing an agent context

## Contents

- Which to use for what
- Before an upload
- Data dictionary
- Query examples
- Retrieval instructions
- Wait for the task
- After it publishes

## Which to use for what

| Knowledge | Put it in |
|---|---|
| What a table or column means, code values | Glue table descriptions and column comments (`managing-data-catalog`) |
| A shared term on several tables and columns | A Glue glossary term attached to each column |
| Concepts, metrics that are not columns, column meanings and joins with their keys | A data dictionary |
| Known-good questions with their SQL, join paths | Query examples |
| Which sources to trust, what terms mean, what to cite and what to avoid, for every query | Retrieval instructions |
| The domain vocabulary as classes, for documents and table links | A custom ontology (`ontologies.md`) |

A retrieval instruction applies to every query and is not cited. A query example, a data dictionary concept and an ontology class become nodes in the graph that an answer can cite. Use a dictionary concept or an ontology class for a term that must be auditable.

Add one layer at a time, and ask the three questions again after each one. Pick the smallest fix for the answer that missed.

## Before an upload

- Before a dictionary or query-example upload, show the user the files, the destination agent context with its account and Region, and who can read the result: every caller of the agent context. Get the user's yes. A task is a write. For ontology registration or generation, use the destination, audience and approval rules in `ontologies.md`.
- A task takes 1 to 10 files and 10 MiB in total. Keep uploads small.
- Read the attached policies' published versions and their rules. If publication behaviour cannot be established, say before asking for approval that the change may become visible immediately. List the attached policies with `aws context list-curation-policies --region <region> --agent-context-id <id>`.
- Send no `accessControlConfig`, or one entry that allows every principal (`*`). The service refuses any other entry. Keep credentials, personal data and row values out of uploads, and keep restricted definitions in a separate agent context.
- Start a task with the AWS CLI or the console. Review its files before the yes, because a completed task is not undone as a unit.
- Each file's `content` member is a blob that takes the file's bytes. Base64-encode each file's original bytes and pass `--cli-binary-format base64` explicitly. Use that one mode for a request that mixes text files and PDFs. For a request with text files only, the file's own text with an explicit `--cli-binary-format raw-in-base64-out` also works. Build the JSON with a JSON tool such as `jq -n --arg`. This form applies to every upload in this skill, including ontology generation. `create-ontology --source` takes literal Turtle text.
- For a data dictionary, compare the returned task document sizes with the original byte counts. For induction, run `aws context get-ontology-induction --region <region> --ontology-induction-id <id> --query 'inputConfig.documents[].{name:name,sizeBytes:sizeBytes}'` and compare each file. If a size differs or cannot be verified, stop, record the existing task or induction, and check its state before proposing a corrected upload. A size about a third larger means the base64 text was stored.
- For a file too large for a command argument, or material that must not appear in a shell history or a transcript, use the console's upload or an SDK that reads the file as bytes.

## Data dictionary

The console's card is Upload data dictionaries. The API is `aws context start-task` with a data dictionary input of Markdown, CSV, JSON or YAML files. Each file carries its name, its content type (`MARKDOWN`, `CSV`, `JSON` or `YAML`) and its content:

```bash
aws context start-task --region <region> --agent-context-id <id> --client-token <token> --description "<what it adds>" \
  --input-configuration '{"importDataDictionary": {"documents": [{"name": "<file name>", "contentType": "MARKDOWN", "content": "<base64 of the file bytes>"}]}}' \
  --cli-binary-format base64
```

What it adds on Glue tables: concept nodes linked to their columns, metric nodes with formulas, column descriptions and `AWS::CONTEXT::JOINS_TO` edges with their keys.

A dictionary file the user gives:

- Upload it as given, under its own name and with its original bytes, after the upload approval. Do not rewrite, reformat, split or rename it, and do not add ARNs to it.
- If it holds material that "Before an upload" keeps out of uploads, or it exceeds the size limit, ask the user for a revised file before you ask for the upload yes.
- The size check in "Before an upload" compares the stored sizes with that file.
- If it names its tables as `database.table` rather than by Glue table ARN, tell the user before the upload that the import adds the column text but not each table's own definition. The user decides whether to edit the file first.

For a query examples file the user gives, keep its original name and bytes after the upload approval.

When the user asks you to write a dictionary, use a layout of tables, columns, definitions and keys, for example:

```yaml
tables:
  - name: arn:aws:glue:<region>:111122223333:table/sales_db/orders
    meaning: One row is one order line shipped to a customer. Amounts are in USD.
    columns:
      - name: service_level_cd
        meaning: Shipping service level. 56 is express, 12 is standard.
joins:
  - sales_db.orders.customer_id = sales_db.customers.customer_id
concepts:
  - name: late shipment
    definition: An order line delivered more than one calendar day after its promised date.
metrics:
  - name: late shipment rate
    definition: Late shipments divided by shipped order lines in the period.
```

- Use one canonical name per concept. Concepts and metrics match existing nodes by name only, so two names for one metric give two nodes.
- Write one join line per relationship, with full table and column names.
- Repeat a rule under each table it applies to.
- If the service reports a template-size limit, give the validation issue to the owner of the affected mapping.

In a dictionary you write, name each table by its full Glue table ARN, the identifier its node carries in the graph. In a Markdown file, put the ARN in the table's heading.

## Query examples

The console's card is Upload query examples. The API is `aws context start-task` with a query examples input of SQL, CSV, TXT or JSON files. The command is the data dictionary one with `importVerifiedQueries` in place of `importDataDictionary`, and a content type of `SQL`, `CSV`, `TXT` or `JSON`.

- Each example is a known-good question with SQL that a person ran and checked.
- Use explicit `JOIN ... ON` clauses and full table names.
- What it adds: an `AWS::CONTEXT::VALID_SQL` node that holds the question and its SQL, an `AWS::CONTEXT::VALIDATES_TABLE` edge from it to each table the SQL reads, and an `AWS::CONTEXT::JOINS_TO` edge with its keys between the tables the SQL joins. Other nodes and edges can come with it. Read what arrived and do not count on more.

```sql
-- Late shipments by service level for last month
SELECT o.service_level_cd, COUNT(*) AS late_lines
FROM sales_db.orders o
WHERE o.delivered_date > o.promised_date + INTERVAL '1' DAY
  AND o.ship_date >= DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1' MONTH
  AND o.ship_date < DATE_TRUNC('month', CURRENT_DATE)
GROUP BY o.service_level_cd;
```

## Retrieval instructions

- One text block per agent context, 1 to 2,048 characters, that applies to every query.
- Show the owner the current and proposed full text. The owner applies the approved change on the Customize retrieval instructions card in the console and tests an affected question.
- Restoring an earlier instruction requires its exact prior text and the owner's approval.
- Text with bracketed upper-case tokens such as `[FOO]`, or tags such as `<examples>`, is refused.
- Answers follow it once it publishes, without citing it.
- Anyone who can query the agent context can read it, so keep confidential text out of it.

## Wait for the task

Read the task with `aws context get-task --region <region> --agent-context-id <id> --task-id <task id> --query status --output text` about once a minute until it reads `COMPLETED`, `FAILED` or `CANCELLED`.

| Answer | Next step |
|---|---|
| `COMPLETED` | Note the change set ids in its outputs. When some wait for review, the user approves only proposals whose change set id is in this task's outputs |
| `FAILED` with `No entity in the documents matches the graph's ontology.` | The file is malformed or names nothing the agent context holds. Check the file's format, that it names tables of a Glue connection, any earlier task for the same file and what the graph holds now. A byte-identical repeat of a dictionary that names its tables as `database.table` also ends this way once the first import has applied its column text |

## After it publishes

- For a join check, return only the expected edge and its approved identifiers: Traverse at `BOTH` from each table, and select with `--query` only the `AWS::CONTEXT::JOINS_TO` edge and its keys.
- Search for each concept by its canonical name, and look for duplicates under other names. Read past the first search hit when confirming a new concept, because column nodes that match the same word can rank above it.
- Ask the question that missed again.
