# How AWS Context fits together

## Contents

- What an agent context is
- How context flows
- How it behaves
- Console terms and API names

## What an agent context is

- AWS Context is a managed, Regional AWS service. A customer creates an agent context and connects it to sources. AWS Context then builds the context graph inside it, from table and column metadata and from documents. Agents use it through MCP tools and an API.
- The agent context is the resource the customer creates, names and connects. Its id starts with `ac-`. "Context graph" names what is built inside it.
- One agent context serves one use case or one access boundary.
- An account has a limit on agent contexts per Region, and an agent context a limit on connection mappings. Use separate agent contexts to keep content apart.

## How context flows

1. **Sources.** Tables come through the AWS Glue Data Catalog connection. Documents come through an Amazon Bedrock managed knowledge base.
2. **Connections and roles.** Each source is a connection with an ingestion role and, for the connections this skill builds, a data access role. A connection reads `ACTIVE` at create and starts sending once an agent context maps it. One connection can be mapped into several agent contexts.
3. **Ingestion.** The source service assumes the ingestion role and pushes metadata or documents into every agent context that maps the connection. Ingestion runs continuously, so count what arrived (`arrival-check.md`). Glue sends tables once the account opts in to Glue catalog discovery.
4. **Asking.** Agents search and traverse the graph, or ask AgenticRetrieveStream for a cited answer. Table rows are read with SQL at question time, with the connection's data access role.

Table rows stay in the source. Document text stays in the knowledge base. The graph holds one node per document. At query time AWS Context reads rows and passages from the source. An approved evaluation writes its questions, answers and retrieved material to CloudWatch Logs.

## How it behaves

- Table rows are read at question time and stay in the source.
- On a connection with a data access role, answers read rows and passages with that role for every caller (`permissions.md`).
- Meaning comes from the catalog and the documents the customer supplies. Table descriptions, column comments and glossary terms are the main input for table answers.
- Answers are generated, so identical calls can differ. Compare each answer with the expected one.

## Console terms and API names

| Console | API | Plain meaning |
|---|---|---|
| Agent context | `AgentContext`, id `ac-` | The place agents ask, holding the context graph |
| Connection | `Connection`, id `conn-` | One source and its roles |
| Change | Change set, id `cs-` | Any write to the agent context |
| Changes to review | Curation proposals in `PENDING_REVIEW`, id `cp-` | Changes a policy holds for a person |
| Approve, Reject | AcceptCurationProposal, RejectCurationProposal | The person's decision |
