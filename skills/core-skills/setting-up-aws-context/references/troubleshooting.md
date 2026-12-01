# Troubleshooting setup

Every check here is a read. A fix that writes waits for the user's yes on the exact change, and the owner of the resource makes it. Never widen a principal, drop a trust condition, turn encryption off or loosen Lake Formation to make something work.

## Contents

- First checks
- A step did nothing
- Nothing arrived
- Tables or columns are missing
- Documents are missing
- Declined answers
- Errors by text
- Reporting a problem

## First checks

1. Read the status and the body. Over MCP, read `isError` and the embedded `statusCode` and `errorMessage`, not the HTTP status.
2. `ACTIVE` means the agent context accepts reads and writes. Content keeps arriving after it, so count before you conclude (`arrival-check.md`). Wait as `arrival-check.md`, "Waiting windows", says, with read calls only.
3. Confirm any absence on a second read surface.
4. Check an agent context id with `aws context get-agent-context` before reading an empty list as a result.
5. Keep the request id of every failing call.

## A step did nothing

| What the user sees | What to read | Who fixes it |
|---|---|---|
| 403 `AWS Context is not enabled for this account.` | The Region of the call | The account owner enables the account in that Region. No IAM change helps |
| 402 on a create | The account's agent contexts in the Region | Tell the user the account is at its limit. Freeing a place is their decision |
| No table arrives, and everything reads `ACTIVE` | Whether the account opted in to Glue catalog discovery | The account owner |
| No table arrives, and the opt-in is in place | The ingestion role's `glue:SendMetadata` grant on the catalog ARN itself | The role's owner, after a yes |
| Tables arrive with no columns | A second count after a wait | Nobody yet: columns can arrive after their tables |
| Documents never arrive | The mapping's ontologies, the ingestion role's grants and the knowledge base's indexed documents | "Documents are missing" |
| An answer declines | The caller's actions, the data access role's grants and the table's format | "Declined answers" |

## Nothing arrived

1. The first-load window has passed (`arrival-check.md`, "Waiting windows").
2. For a Glue source, the account is opted in to Glue catalog discovery in that Region, and the agent context was created after the opt-in. The account owner checks "Enable auto-discovery" on the AWS Glue step of the AWS Context console.
3. The ingestion role exists, was in place before the first build or before the new mapping was attached to an existing agent context, and its trust names `glue.amazonaws.com` or `bedrock.amazonaws.com`. Compare the trust with the template for this source:
   - the templates for ordinary same-account Glue Data Catalog tables and a same-account knowledge base use `aws:SourceAccount` and `aws:SourceArn`;
   - the S3 table bucket template uses `aws:SourceAccount` alone;
   - the cross-account Glue template allows either the consumer account or the owner account as `aws:SourceAccount`;
   - for a Redshift source, ask the owner to verify the supplied role against its approved Redshift policy;
   - for any other owner-supplied role, ask its owner to verify the conditions.
4. The ingestion role holds `context:IngestAgentContext`, and `glue:SendMetadata` on the catalog ARN itself or `bedrock:SendKnowledgeBaseEntities` on the knowledge base. For ordinary same-account Glue Data Catalog tables or a same-account knowledge base, compare any existing `context:SourceArn` condition with that source's example in `permissions.md`. The S3 table bucket and cross-account Glue templates carry no `context:SourceArn` condition, so for those sources compare the statement with the template in the source's own reference. For a Redshift source, ask the owner to verify the supplied role against its approved Redshift policy.
5. CloudTrail shows the ingestion role's `AssumeRole` by `glue.amazonaws.com` or `bedrock.amazonaws.com`.
6. The connection's scope covers the databases or the knowledge base the questions need.
7. For an S3 table bucket or a source in another account, the roles match that source's reference. For another account, the owner confirms that its catalog policy allows the ingestion role `glue:SendMetadata` (`sources-in-another-account.md`, "What breaks").

When a grant was missing, its owner corrects it after a yes. Then ask the source's owner to send the item again, or report it ("Reporting a problem").

## Tables or columns are missing

1. The first-load window has passed (`arrival-check.md`, "Waiting windows").
2. `aws glue get-tables` lists the table with its columns, partition keys included.
3. The opt-in and the ingestion role, as in "Nothing arrived".
4. After a grant is corrected, ask the table's owner to send the table again, or report it.

## Documents are missing

1. The first-load window has passed (`arrival-check.md`, "Waiting windows").
2. The knowledge base's document list: `aws bedrock-agent list-knowledge-base-documents` for each data source. A document Bedrock did not index cannot arrive.
3. The ingestion role's permissions: `bedrock:SendKnowledgeBaseEntities` and `context:IngestAgentContext`.
4. The mapping names `enterprise` or `business-process`, not `data` alone.
5. An expected document that two complete post-window reads confirm missing: the user's yes to a sync of the whole data source (`arrival-check.md`, "Waiting windows"), then count again. List every agent context that maps the connection first, because the sync reaches all of them.
6. A document node with no entities still counts as arrived.

## Declined answers

A declined answer arrives as HTTP 200 with the decline in the answer text. Read, in this order:

1. Check the action for the retrieval path used, and `context:SearchAgentContext` for a table search. Without Search, a table question answers with an apology that names the action.
2. The question's tables have arrived (`arrival-check.md`).
3. The data access role's grants (`permissions.md`):
   - an answer that relays a permission error naming `glue:GetTable` means the Glue grant does not cover the catalog, the database and the table;
   - an answer that reports an access denial points at a missing S3 grant, or a missing `kms:Decrypt` on the bucket's customer managed key;
   - a document answer that names `bedrock:Retrieve` or reports an access denial on a document means the role lacks `bedrock:Retrieve` on the knowledge base ARN;
   - a missing role, or a trust that does not name `context.amazonaws.com`, makes the answer decline.
4. When Lake Formation manages the table, the data access role's Lake Formation permissions on it (`permissions.md`, "Lake Formation").
5. The table's format (`source-glue-tables.md`).
6. Answers are generated, so identical calls can differ. Compare each answer with the expected one.

The role's owner or the Lake Formation administrator makes any fix, after a yes.

## Errors by text

| Error | Cause and next step |
|---|---|
| 400 `… Value at 'ingestionConfig' failed to satisfy constraint: Member must not be null` | CreateConnection without an ingestion role. Name one |
| `Missing required parameter in connectionMappings[0]: "ontologyMappings"` | The AWS CLI refuses a mapping that names no ontology. Name `data` on a table source's mapping, and `enterprise` or `business-process` on a knowledge base mapping |
| 400 `Glue Data Catalog data source not found.` or `Knowledge base data source not found.` | The database or knowledge base does not exist, or is in another Region |
| 403 on `iam:CreateRole`: `no identity-based policy allows the iam:CreateRole action` | The account may require a permissions boundary on new roles (`permissions.md`, "A denied CreateRole") |
| 403 `Credential should be scoped to a valid region` | The call is signed for the wrong Region or service name |
| 403 `… because no resource-based policy allows the context:<action> action` | The ARN names another account's agent context |
| 403 `AccessDeniedException` naming `context:<Action>` | Report the denied operation, the resource and the request id, and ask the administrator to check the policies that apply |
| 403 from `aws context execute-sql`: `Unable to assume the connection's DataAccessRole. Check that its trust policy allows the Context service principal.` | Ask the role's owner to check that the role exists, trusts `context.amazonaws.com` and has `aws:SourceAccount` set to the agent context's account. If `aws:SourceArn` is already present, see the ExecuteSql comparison in `permissions.md` under "The data access role". Do not add or change an ARN condition on the strength of this error alone |
| `AccessDeniedException` from `aws context execute-sql`: `The query engine denied access for this query. Check that the connection's DataAccessRole can read the listed tables.` | The connection's data access role cannot read the tables' Amazon S3 location. Its owner checks its `s3:GetObject` and `s3:ListBucket` grants, and `kms:Decrypt` on a customer managed key |
| 402 that names the account's context graph quota | Tell the user the account is at its limit. Freeing a place is their decision |
| 409 on `update-agent-context` | The agent context is not `ACTIVE` |
| 409 `Connection … was removed from this agent context and its data is still being deleted. Retry adding its mapping after the deletion finishes.` | Wait for the deletion to finish, read the mapping list again, then add the mapping |
| 409 `… is linked by one or more graphs; unlink via UpdateAgentContext first, then retry DeleteConnection` | An agent context still maps this connection. Its owner decides |
| 5xx | Retry with backoff. If it persists, report it (below) |

## Reporting a problem

Report through the AWS account team or AWS Support. Include:

- the Region and the agent context id;
- the UTC time and the operation;
- the request's shape, without customer data;
- the status, the error type and the request id;
- for content that did not arrive, the count that showed it.

Remove credentials, session tokens, presigned URL values and account details from anything shared. Report what was sent and what came back.
