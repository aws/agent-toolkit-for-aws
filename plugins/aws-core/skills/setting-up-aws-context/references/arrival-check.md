# Arrival check: count what arrived against the sources

## Contents

- Why count
- Waiting windows
- Read the agent context first
- Tables
- Documents
- Read again, and decide
- Ask the three questions

## Why count

Ingestion is a continuous push. `ACTIVE` means the agent context accepts reads and writes, while content keeps arriving. A connection or agent context that reads `ACTIVE` does not show whether every change arrived. So compare what arrived with the source, and read twice. A total that stops moving is not enough.

These states look healthy while nothing arrived:

- the agent context and its connections read `ACTIVE`;
- a search returns other nodes.

None of them is a count.

## Waiting windows

`ACTIVE` usually comes 3 to 5 minutes after the create. Content keeps arriving after that, table by table and document by document. Allow an initial observation window of 30 minutes for every source type: tables, columns and documents. Start it at the later of the first `ACTIVE` read and the successful attachment of the affected mapping. Compare against the source about once a minute. Finish early when two complete reads match the expected inventory. Make only read calls while waiting. After the window, report what is still absent as of the check. Report an incomplete inventory or a failed read as Unknown. Consider a whole-data-source sync only after two complete post-window reads confirm the same missing document and the user approves the affected data source and agent contexts. Changing a knowledge base mapping while its documents are still arriving can start their load again, so change nothing while waiting.

Ask the user when the agent context, its connections or its mappings last changed, because that sets the start of the window. When the reads still differ after the window, go to `troubleshooting.md`.

## Read the agent context first

- `aws context get-agent-context`: its status, and each mapping with its ontologies, depth and data filter.
- For a Glue source, confirm with the user that the account opted in to Glue catalog discovery. Tables arrive once it has.

## Tables

The expected columns of a table are its columns plus its partition keys. Verify each new connection. For a Glue database in the account, read them with `aws glue get-tables --database-name <db>`. Obtain the cross-account inventory from its owner and match the owner's table ARN. For S3 Tables, inventory the bucket subcatalog and namespace and compare current columns. Compare names, not only counts: two equal counts can hide a missing column and an extra one.

1. **Find the table node.** Search for the table name, filtered to table nodes. The request has a member named `query`, which collides with the AWS CLI's own `--query` option, so pass the whole request as one inline JSON string. Build it with a JSON tool such as `jq -n --arg` when it holds user values, and never pass it as a file path:

   ```bash
   aws context search-agent-context --region <region> --no-paginate --cli-input-json '{"agentContextId": "<id>", "query": "<table name>", "searchType": "KEYWORD", "maxResults": 50, "filter": {"in": {"key": "nodeType", "value": {"stringListValue": ["AWS::CONTEXT::TABLE"]}}}}'
   ```

   - For Redshift, match the returned table node's `namespaceId`, `catalogName` (database), `schemaName` and `tableName` to the warehouse inventory. For other tables, match the returned node's `tableArn`. Filter tables by `tableName` or `tableArn` when the name matches many nodes. A `name` filter returns no table.
   - Keep `KEYWORD` queries to a few words.
   - Read every page: a page can be empty and still carry a `nextToken`. Send the request again with that token in the JSON as `"nextToken"` until an answer carries none.

2. **Walk from it.** Traverse one hop out from the node id Search returned:

   ```bash
   aws context traverse-agent-context --region <region> --agent-context-id "<id>" --node-id "<table node id from Search>" --traversal-strategy '{"direction": "OUTGOING", "maxDepth": 1}' --max-results 1000 --no-paginate \
     --query '{nextToken:nextToken,edges:items[].pathEdges[].{type:properties.edgeType.stringValue,from:edgeId.from,to:edgeId.to}}'
   ```

   - Keep the edges whose source is the table node and whose type is `AWS::CONTEXT::HAS_COLUMN`. The edge type is in `pathEdges[].properties.edgeType.stringValue`, and the endpoints are in `pathEdges[].edgeId.from` and `.to`. The `--query` reduces each path edge to `type`, `from` and `to`, and keeps `nextToken`. One item of the raw answer, with its ids shortened:

     ```json
     {"nodeId": "glueColumn:<table node id, encoded>:customer_id", "depth": 1,
      "properties": {"nodeType": {"stringValue": "AWS::CONTEXT::COLUMN"}, "dataType": {"stringValue": "string"}},
      "pathEdges": [{"edgeId": {"from": "glueTable:<URL-encoded table ARN>", "to": "glueColumn:<table node id, encoded>:customer_id"},
                     "properties": {"edgeType": {"stringValue": "AWS::CONTEXT::HAS_COLUMN"}}}]}
     ```

   - Read every page the same way, passing back the token the answer carries.
   - A path repeats an edge once per path, so count each column once.
   - Compare edges, not column nodes. A renamed or dropped column can leave a node with no edge.
   - A seed that does not exist answers 200 with no items. That is why the seed comes from Search.

3. **Compare.** Name each expected column that has not arrived and each column the agent context holds that the catalog does not.

4. **Glossary terms and forms.** For each term a question needs, find its `AWS::CONTEXT::TAGGED_WITH` edge from the column in a walk from the column's node.

## Documents

Build the expected list:

1. for each data source of the knowledge base, the documents whose status is `INDEXED`, from `aws bedrock-agent list-knowledge-base-documents --knowledge-base-id <kb id> --data-source-id <data source id> --region <region>`;
2. less those the mapping's data filter keeps out.

Then find one `AWS::BEDROCK_KNOWLEDGE_BASE::DOCUMENT` node for each expected document. Find candidates with Search filtered to that node type and the file name or title as the query, and confirm a distinct node for each document by its knowledge base id, data source id and source URI. Report documents that failed or only partly indexed separately.

- A cited document answer does not prove the documents arrived. Count the document nodes anyway.
- A Search count is a lower bound, so look up each expected document rather than counting results.
- A document node with no entities still counts as arrived.

## Read again, and decide

Repeat the tables and documents after a wait. One table or document can arrive well after the rest.

- **Arrived**: on both reads, every table node is found, every table's columns match by name, every expected document has its node, and every term a question needs is linked.
- **Still arriving**: the window has not passed. Keep reading about once a minute, with read calls only.
- **Not arrived**: after the window, name each table, column, document and term still absent as of the check, and go to `troubleshooting.md`.
- **Unknown**: an incomplete inventory or a failed read. Name each read that failed after a retry, and each document whose identity or expected list could not be established. Unknown never counts as arrived.

## Ask the three questions

Ask each of the user's three questions once the counts match, and compare each answer with the expected one. If the AWS Context MCP tools are available, ask through AgenticRetrieveStream. Otherwise use the AWS CLI. Run the following request inside the answer check. The projection omits `retrievedContext`, but the answer can contain additional source values. Capture the JSON output in memory and compare the answer and its citation with the expected result before emitting any tool output. Return only pass, fail or pending and the approved source identifier to the transcript. If the comparison requires reading the full answer, use a runner approved for that content and audience. If neither method is available, mark the check pending. When the user asks for the answer itself, return only the requested information.

```bash
aws context agentic-retrieve --region <region> --agent-context-id <id> \
  --messages '[{"role": "USER", "content": "<question>"}]' \
  --query '{answer:answer,citations:citations}' --output json
```

- Use the single response captured in memory. Pass a factual answer only when it gives the expected value for the requested fact and its supporting citation identifies the intended source. For an expected decline, verify that the answer declines. Fail a definite mismatch. If the comparison is inconclusive, follow the consent step below or mark it pending.
- If the comparison needs a person or the agent to read the full answer, ask the user once whether answers to their own test questions may be shown in this session. With a yes, read and compare. Without it, mark the check pending.
- Check that a table answer cites the table, and that a document answer cites the document.
- For the table data access check, use the comparison and consent rules above. Pass an expected row-derived value with the intended table citation. Fail a definite mismatch, a metadata-only answer or an inability to read rows. If no expected value is available, check the source-specific read permissions and report any confirmed missing grant. Leave an unverified result pending. A successful CloudTrail AssumeRole event records role assumption only.
- A decline arrives as an answer, not as an error. `troubleshooting.md`, "Declined answers", says what to check.
- The caller needs the action of the path it uses: `context:AgenticRetrieveStream` for the MCP tool, or the action named for `aws context agentic-retrieve` for the CLI. A table answer also needs `context:SearchAgentContext` (`permissions.md`).
- If neither path is available, mark the answer check as pending and tell the user to run it after they connect an agent.

Retry a 5xx with backoff. Confirm any absence on a second read surface before reporting it. A match shows that content arrived, not that answers are right: the three questions in step 7 test that.
