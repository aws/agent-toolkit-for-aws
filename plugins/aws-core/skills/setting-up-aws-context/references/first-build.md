# First build: plan, one yes, create, read back, teardown

## Contents

- The order, and why
- The plan
- The yes
- The creates
- After the create
- Adding a source
- A test slice
- Teardown

## The order, and why

1. **Glue catalog discovery first**, for Glue sources. Opt in before creating the agent context, so that the tables are sent. The account owner opts in.
2. **Roles and their grants next.** Create them before the agent context, so that the source can send the first changes as soon as it maps the connection.
3. **Connections next**, one per source. A connection reads `ACTIVE` at once and starts sending once an agent context maps it.
4. **The agent context last**, with its mappings.
5. **A knowledge base sync** only after two complete post-window reads confirm the same missing document and the user approves (`arrival-check.md`, "Waiting windows").

## The plan

Write the plan into the user's working directory before anything is created. It names:

- the account and the caller from `aws sts get-caller-identity`, and the Region agreed with the user;
- each source, and the databases or knowledge bases in scope;
- each role, with its trust policy and permission policy in full (`permissions.md`);
- for tables under Lake Formation, the data access role's Lake Formation access on each table and the administrator who grants it (`permissions.md`, "Lake Formation");
- each connection, with its name, its source and scope, and the two roles it names;
- the agent context's name and its mappings. Each mapping names its connection and at least one ontology: `data` for a table source, and `enterprise` or `business-process` for a knowledge base;
- a fixed client token for each create that accepts one;
- who will be able to ask, and that every caller gets the data access role's view of the rows on the connections this skill builds;
- the other agent contexts in the account that map the same sources. Changing a knowledge base mapping can reprocess documents. Never change a mapping to replay missing documents;
- for a caller who cannot create, give the administrator the one-page plan in your reply. For each role, explain its purpose and name its trusted service. List each IAM permission action with its resource and any condition that limits its scope. For Glue ingestion, include `context:IngestAgentContext` and `glue:SendMetadata`. For knowledge base ingestion, include `context:IngestAgentContext` and `bedrock:SendKnowledgeBaseEntities`. Include any additional grants required for the chosen source. Identify anything the owner still needs to confirm. Stop after the plan.

Use a short name prefix that does not suggest production. Names are 3 to 63 characters, start with a letter and use letters, digits and hyphens. Names are not unique: a second create with the same name and a new client token makes a second resource.

## The yes

Ask one plain question (`SKILL.md`, "Plain questions"). It says what will be created and in which account and Region. It names any Lake Formation grant. It states the scope the connection exposes: "This connection covers [the named Glue databases, or the entire knowledge base with all of its data sources]. Everyone allowed to ask gets answers from all of it. Is that scope approved?" Show any policy the user asks to see. After the yes, run the whole plan in order without asking again. Stop at the first failure, and ask again if the plan has to change.

## The creates

| Order | Command | Read back with |
|---|---|---|
| 1 | `aws iam create-role` for each new role, with its trust policy | `aws iam get-role` |
| 2 | `aws iam put-role-policy` for each role this session created | `aws iam get-role-policy` |
| 3 | `aws lakeformation grant-permissions` by a Lake Formation administrator, only for tables under Lake Formation | `aws lakeformation list-permissions --principal DataLakePrincipalIdentifier=<data access role ARN>` |
| 4 | `aws context create-connection` for each source | `aws context get-connection` |
| 5 | `aws context create-agent-context` with the connection mappings, each naming its ontologies | `aws context get-agent-context` |

- The connection commands are in each source's reference, under "Connect". The other forms are below. Read `aws context <command> help` for any other option, and send only the parameters the step depends on.
- Send each create once. A create that takes a client token gets the fixed token from the plan, and a retry repeats the identical request with the same token. `aws iam create-role` takes no client token: after an unclear answer, read the role by name before retrying, and treat a role found that way as uncertain unless this session's create response confirms it.
- For a reused role, read its trust and policies only. Never call `put-role-policy` on it. Give its owner the missing permission.
- Record a resource as created only after a successful create response from this session. Record reused and uncertain resources separately, and leave them untouched during setup and teardown. Never record an id a read did not show.
- Name each ontology on a mapping by its ARN. A system ontology's ARN carries no account, for example `arn:aws:context:<region>::ontology/data`. The AWS CLI refuses a mapping that names no ontology.

Roles, with the trust and permission policies from `permissions.md` and the boundary only when the account requires one:

```bash
aws iam create-role --role-name <name> --assume-role-policy-document '<trust policy JSON>' --permissions-boundary <boundary policy ARN>
aws iam put-role-policy --role-name <name> --policy-name <policy name> --policy-document '<permission policy JSON>'
```

The agent context, with one mapping entry per connection. This example maps a Glue connection and a knowledge base connection:

```bash
aws context create-agent-context --region <region> --name <name> --client-token <token> --connection-mappings '[
  {"connectionId": "<Glue connection ARN>", "type": "GLUE_DATA_CATALOG", "ontologyMappings": [{"ontologyId": "arn:aws:context:<region>::ontology/data"}]},
  {"connectionId": "<knowledge base connection ARN>", "type": "BEDROCK_KNOWLEDGE_BASE", "extractionDepth": "STANDARD", "ontologyMappings": [{"ontologyId": "arn:aws:context:<region>::ontology/enterprise"}]}]'
```

## After the create

- Read `aws context get-agent-context` until the status reads `ACTIVE`, usually 3 to 5 minutes after the create. `ACTIVE` means the agent context accepts reads and writes. Content keeps arriving afterwards.
- Hand over to the arrival check (`arrival-check.md`). Ask no question before it reports a match.
- Wait as `arrival-check.md`, "Waiting windows", says, with read calls only.

## Adding a source

1. Read the agent context's current mappings with `aws context get-agent-context`. Read each mapped connection with `aws context get-connection`, and note in the plan whether it names a data access role.
2. Show the current and the new mapping list side by side in the plan, with the new source's roles and connection. Get a yes before anything is created.
3. Create the source's roles and connection as above.
4. Read the full mapping list again immediately before the update. If it changed since the plan, stop and show the user the change. For an agent context that others also change, its owner makes the mapping change.
5. Call `aws context update-agent-context` with the full mapping list: every current mapping unchanged, plus the new one with its ontologies. The update replaces every mapping, so a list without the old ones removes them.

- Adding a mapping sends that source in.
- List each connection once.
- The update answers 409 when the agent context is not `ACTIVE`.
- Adding a connection needs `context:PassConnection` on it.

## A test slice

When the user has no data to try, or the test should stay small:

- take one knowledge base with a few documents, or one Glue database with a few tables that the three questions need;
- keep the slice in the agent context's own account and Region;
- write the expected answers before the first question, from the sources themselves;
- ask the knowledge base owner, or the `amazon-bedrock` skill, to create a managed knowledge base over a few synthetic documents when the user has none.

## Teardown

Delete only what this session's list records as created, after a separate yes on the exact list. A general yes to the plan is not that yes: the user confirms the named list itself.

| Order | Command | Done when |
|---|---|---|
| 1 | `aws context delete-agent-context` | `aws context get-agent-context` answers 404 |
| 2 | `aws context delete-connection` | `aws context get-connection` answers 404 |
| 3 | `aws iam delete-role-policy`, for an inline policy this session created | `aws iam list-role-policies` no longer lists it |
| 4 | `aws iam delete-role`, for a role this session created | `aws iam get-role` answers `NoSuchEntity` |
| 5 | `aws context delete-ontology`, for an ontology this session created, once nothing maps it | `aws context get-ontology` answers 404 |

- Ask the Lake Formation administrator to revoke only the grants it confirms were newly added for this session.
- Never delete a resource this session did not create, even when the user names it. Hand that to its owner.
- A deleted agent context frees its slot at once.
- Uploaded documents and synced knowledge bases stay after teardown. Their owner removes them.
- The Glue catalog discovery opt-in stays. It is account-wide in the Region and serves every agent context there. Only the account owner turns it off.
