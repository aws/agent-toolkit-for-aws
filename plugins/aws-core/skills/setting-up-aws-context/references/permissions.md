# Permissions

## Contents

- The identities
- The deployer
- A denied CreateRole
- The ingestion role
- The data access role
- Lake Formation
- KMS
- The caller who asks
- A connection that uses the caller's credentials

## The identities

| Identity | Who | What it decides |
|---|---|---|
| Deployer | The person or role that runs this skill | Which roles, connections and agent contexts get created |
| Ingestion role | Assumed by `glue.amazonaws.com` or `bedrock.amazonaws.com` | Whether the source may send changes into the agent contexts that map the connection |
| Data access role | Assumed by `context.amazonaws.com` when someone asks | Which rows and passages answers read on its connection, the same for every caller |
| Caller | The principal that signs each question | Which agent contexts and operations it may call |

- Give each connection its own ingestion role. Create every role in the agent context's account.
- One data access role can serve both a Glue connection and a knowledge base connection. Its grants then reach both sources, and every caller gets the role's whole view (below). Keep one data access role per connection where audiences differ.
- Both roles are read when they are used, not at create. CreateConnection checks that the deployer may pass them. A connection reads `ACTIVE` even when a role is missing or untrusted, so check each role before relying on the status.
- A read of a policy shows that the configuration looks consistent. It does not prove a read works. For a Glue source, the first row question is the proof.

## The deployer

| Purpose | Actions | Resource |
|---|---|---|
| Create and read the roles | `iam:CreateRole`, `iam:TagRole`, `iam:PutRolePolicy`, `iam:GetRole`, `iam:GetRolePolicy` | The roles' ARNs, for example `arn:aws:iam::111122223333:role/<prefix>-*` |
| Pass each role to its service | `iam:PassRole` with an `iam:PassedToService` condition | Each role's ARN |
| Create and read AWS Context resources | `context:CreateConnection`, `context:CreateAgentContext`, `context:PassConnection`, `context:GetAgentContext`, `context:GetConnection` | `"*"` for the creates; the resources' ARNs for the reads and for `context:PassConnection` |
| Add a source to an existing agent context | `context:UpdateAgentContext` | The agent context's ARN |
| List | `context:ListAgentContexts`, `context:ListConnections` | `"*"` |

- Use a separate `iam:PassRole` statement for each role ARN. Set `iam:PassedToService` to `context.amazonaws.com` for the data access role, and to the source service (`glue.amazonaws.com` or `bedrock.amazonaws.com`) for the ingestion role.
- CreateAgentContext needs `context:PassConnection` on each connection.
- Teardown needs `context:DeleteAgentContext`, `context:DeleteConnection`, `context:DeleteOntology`, `iam:DeleteRolePolicy` and `iam:DeleteRole` on the resources this session created. Ask the resource owner to perform any cleanup the caller cannot perform.

## A denied CreateRole

- Some accounts allow `iam:CreateRole` only when the new role carries a permissions boundary. The deployer's policy then holds an `iam:PermissionsBoundary` condition, and a create without the boundary is denied because "no identity-based policy allows the iam:CreateRole action".
- Ask the user or the account owner for the boundary policy ARN.
- Pass that boundary with `aws iam create-role --permissions-boundary <boundary policy ARN>`, and name it in the plan.
- Never drop, replace or widen a boundary. A grant the boundary does not allow stays denied: name it to the user.

## The ingestion role

An S3 table bucket and a source in another account use the trust and permissions in their own reference (`source-s3-table-buckets.md`, `sources-in-another-account.md`).

Trust for a Glue source:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "glue.amazonaws.com"},
  "Action": "sts:AssumeRole",
  "Condition": {"StringEquals": {"aws:SourceAccount": "111122223333"},
                "ArnLike": {"aws:SourceArn": "arn:aws:glue:<region>:111122223333:catalog"}}}]}
```

Permissions for a Glue source:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "context:IngestAgentContext", "Resource": "*",
   "Condition": {"ArnLike": {"context:SourceArn": "arn:aws:glue:<region>:111122223333:catalog"}}},
  {"Effect": "Allow", "Action": "glue:SendMetadata",
   "Resource": ["arn:aws:glue:<region>:111122223333:catalog", "arn:aws:glue:<region>:111122223333:catalog/*"]}]}
```

- `glue:SendMetadata` must allow the catalog ARN itself. A grant on `catalog/*` alone is not enough.
- A `context:SourceArn` condition must name this catalog. With another catalog's ARN, nothing arrives.
- A catalog encrypted with a customer managed key needs `kms:Decrypt` on that key for the ingestion role.

Trust for a knowledge base source:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "bedrock.amazonaws.com"},
  "Action": "sts:AssumeRole",
  "Condition": {"StringEquals": {"aws:SourceAccount": "111122223333"},
                "ArnLike": {"aws:SourceArn": "arn:aws:bedrock:<region>:111122223333:knowledge-base/<kb-id>"}}}]}
```

Permissions for a knowledge base source:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "context:IngestAgentContext", "Resource": "*",
   "Condition": {"ArnLike": {"context:SourceArn": "arn:aws:bedrock:<region>:111122223333:knowledge-base/<kb-id>"}}},
  {"Effect": "Allow", "Action": "bedrock:SendKnowledgeBaseEntities",
   "Resource": "arn:aws:bedrock:<region>:111122223333:knowledge-base/<kb-id>"}]}
```

- The same-account Glue and knowledge base examples above put `context:SourceArn` on the `context:IngestAgentContext` statement. For S3 Tables and cross-account Glue, use an owner-provided ingestion role or a service-team-confirmed policy for that source. Confirm the catalog ARNs and conditions before creating a role from either example. A generic denial, internal error or empty graph calls for checking the source and the effective permissions before proposing a grant. `bedrock:SendKnowledgeBaseEntities` takes the knowledge base ARN.
- With a missing grant the connection still reads `ACTIVE` and nothing arrives. After the fix, give the source's owner the missing items, the configuration, the UTC time and the request id so that they can be sent again (`troubleshooting.md`).
- Create the role and its permissions before CreateAgentContext.

## The data access role

A source in another account uses the trust and permissions in `sources-in-another-account.md`. An S3 table bucket uses this trust with the permissions in `source-s3-table-buckets.md`.

Trust:

```json
{"Version": "2012-10-17", "Statement": [{"Effect": "Allow", "Principal": {"Service": "context.amazonaws.com"},
  "Action": ["sts:AssumeRole", "sts:TagSession", "sts:SetSourceIdentity"],
  "Condition": {"StringEquals": {"aws:SourceAccount": "111122223333"}}}]}
```

The setup tests used `aws:SourceAccount` as the only condition in this trust. Leave `aws:SourceArn` out of this template during setup. The service owners have yet to confirm which call paths supply it and what value each supplies.

Permissions for Glue tables that IAM controls:

```json
{"Version": "2012-10-17", "Statement": [
  {"Effect": "Allow", "Action": "glue:GetTable",
   "Resource": ["arn:aws:glue:<region>:111122223333:catalog",
                "arn:aws:glue:<region>:111122223333:database/<database>",
                "arn:aws:glue:<region>:111122223333:table/<database>/*"]},
  {"Effect": "Allow", "Action": "s3:GetObject", "Resource": "arn:aws:s3:::<bucket>/<table prefix>/*"},
  {"Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::<bucket>"}]}
```

- `glue:GetTable` must cover the catalog, the database and the table. A grant on the table ARN alone fails.
- If a row answer names another Glue action, such as a partition read, give the role's owner that action and the resource the answer names. Do not add it yourself.
- If ExecuteSql returns 403 `Unable to assume the connection's DataAccessRole. Check that its trust policy allows the Context service principal.`, ask the role's owner to check that the role exists, trusts `context.amazonaws.com` and has `aws:SourceAccount` set to the agent context's account. Inspect any `aws:SourceArn` condition already present. The ARN comparison on an earlier build covered only ExecuteSql. It succeeded with the exact agent context ARN and returned this 403 with the exact connection ARN. Do not add or change an ARN condition on the strength of this error alone.
- For a knowledge base, the role allows `bedrock:Retrieve` on the knowledge base ARN. Document answers need `bedrock:Retrieve`, and `bedrock:GetDocumentContent` alone does not answer them.
- On a connection with this role, every caller gets the role's view. The caller's own IAM, Lake Formation and S3 permissions are not consulted. So scope the role to what every caller of the agent context may read. With data access roles, audiences that may read different rows need different connections and different agent contexts.

| Missing on the data access role | What the user sees |
|---|---|
| `glue:GetTable`, or GetTable on the table ARN alone | The answer relays the permission error and declines |
| `s3:GetObject` or `s3:ListBucket` | An agentic retrieval answer declines. `aws context execute-sql` answers `AccessDeniedException`. Check that the data access role can read the tables' Amazon S3 location |
| `kms:Decrypt` on the key of an SSE-KMS bucket | The answer declines with no figure |
| The role, or its trust of `context.amazonaws.com` | The answer declines |
| `bedrock:Retrieve` | Document questions decline |

## Lake Formation

- When Lake Formation manages the tables, the data access role needs Lake Formation permissions on them as well as IAM permissions.
- When IAM alone controls this data access role's access to a table, make no Lake Formation grant for that role and table.
- When Lake Formation manages this role's access and the approved scope includes all rows and columns of a table, a Lake Formation administrator grants the data access role `DESCRIBE` and `SELECT` on it, after the user's yes:

  ```bash
  aws lakeformation grant-permissions --region <region> --principal DataLakePrincipalIdentifier=<data access role ARN> \
    --resource '{"Table": {"DatabaseName": "<database>", "Name": "<table>"}}' --permissions DESCRIBE SELECT
  ```

- For restricted access, the Lake Formation administrator grants the data access role access through an approved data cells filter and confirms an allowed and a denied case through this connection.
- Never remove a Lake Formation permission or a filter to make a step work.

## KMS

- Table files in a bucket under a customer managed key need `kms:Decrypt` on that key for the data access role. A grant in the key policy alone works, and so does one limited by `kms:ViaService` to S3.
- A missing `kms:Decrypt` does not change the connection's status. CloudTrail shows it as a `kms:Decrypt` AccessDenied under the data access role.
- Documents synced into a knowledge base from an SSE-KMS bucket answer, because the key is used when the knowledge base syncs.
- Never turn encryption off to make a step work.

## The caller who asks

- A caller who asks through AgenticRetrieveStream needs `context:AgenticRetrieveStream` on the agent context.
- A question asked with `aws context agentic-retrieve` needs the action named for that operation. `context:AgenticRetrieveStream` does not authorize it.
- The agent's own searches run as the caller. So a table answer also needs `context:SearchAgentContext`. Without it, a table question answers HTTP 200 with an apology that names the missing action.
- A caller allowed on an agent context gets answers built from every row and document its data access roles can read. Where every connection has a data access role, the agent context's ARN is the caller's data boundary.
- Keep `context:AcceptCurationProposal`, `context:RejectCurationProposal` and `context:UpdateChangeSet` off agent roles, so a person decides held changes.
- Signing in and connecting an agent belong to the `aws-context` skill in the `aws-context` plugin.

## A connection that uses the caller's credentials

A connection can use the caller's credentials instead of a data access role. Each caller then needs their own read access to the source.

This skill builds every connection with a data access role, and the rest of this file describes those connections.
