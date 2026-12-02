# Retrieving from AWS Context

## Pick the path

Use **AgenticRetrieveStream** in the following cases:

- The question names no specific table, dashboard, document or other entity. For example "How do we calculate monthly active users?" or "What data do we have about customer churn?"
- The task's retrieval plan is ambiguous and needs data discovery, research and retrieval over both documents and tables.
- The question is about a policy, definition, procedure or other content inside documents, and the user does not name the document. For example "How long do customers have to request a refund?" Call AgenticRetrieveStream directly; do not search first to find the document.
- The answer needs facts combined across several entities. For example "Which dashboards depend on tables owned by the payments team?"
- The answer needs data values, not just metadata. For example "What was total refund volume last quarter?" Agentic retrieval can query table rows. Search and traverse return only what the graph knows about the data.

Pass the user's question and the relevant conversation turns, then answer from its final result.

When the data entities to retrieve from are known, use SearchAgentContext and
TraverseAgentContext for lower latency. For example "Find the orders table", "What
columns does fact_orders have?" or "What is connected to the revenue dashboard?"

For a question that requires discovering the tables, use AgenticRetrieveStream. For exact
values from a table you have found, check the table's source in its search result first:

- An AWS Glue Data Catalog or Amazon S3 table bucket table in the agent context's account and
  Region: use ExecuteSql with one read-only query that names the table by its Glue table ARN, and
  show the user the SQL with the result.
- An Amazon Redshift table, whose node ID starts with `redshiftTable:` and which has no Glue table
  ARN, or a Glue table in another account: use AgenticRetrieveStream.

## Search and traverse

1. Call SearchAgentContext with a query text of what you need. Start with the automatic search type.
2. Call TraverseAgentContext on the best match to see its neighborhood and the edges that connect it.
3. Answer, or decide what to search or traverse next.

If two turns of SearchAgentContext and TraverseAgentContext have not answered the
question, switch to AgenticRetrieveStream.

## Exact passages from a knowledge base

When the user wants the exact wording from an Amazon Bedrock knowledge base they name, look at the
input schema your client lists for RetrieveKnowledgeBase.

- For a text question, if the listed schema declares `retrievalQuery` as an object, pass the named knowledge base ID and `retrievalQuery: {"text":"<question>"}`. Quote returned passage text with its source.
- If the schema leaves the arguments undeclared, skip this tool because some models encode the object as a string.
- If a typed call returns `SerializationException - Unexpected field type`, stop retrying it.

In either case, use AgenticRetrieveStream only on an agent context authorized for this request that
includes the named knowledge base. State which condition caused the fallback. Quote only wording
verified against a passage from that knowledge base. If only a generated answer is available, label
it as a summary and say the exact wording could not be verified. If access is denied, report the
denial.

## When agentic retrieval needs consent

If AgenticRetrieveStream returns a URL asking the user to authorize a
connected source, show the URL, wait for the user to finish, then retry.

## When an answer is declined

If an answer is declined for access, stop. Show the user what it said, and ask the agent
context's administrator to check the caller's permissions and the connection's data access
role. Do not retry the question in other words.

## When the graph has no answer

If nothing relevant comes back after one retry on AgenticRetrieveStream, tell the user the graph
has no answer. If the user says the graph is wrong or missing something, read
`curation.md`.
