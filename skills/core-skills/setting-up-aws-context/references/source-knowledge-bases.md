# Source: Amazon Bedrock managed knowledge bases

## Contents

- What arrives
- Whether questions answer
- Before you connect
- Roles and grants
- Connect and map
- When documents arrive
- Check that it worked
- What breaks

## What arrives

- Documents come from an Amazon Bedrock managed knowledge base in the same account and Region. The connection includes all of its data sources. Only a managed knowledge base sends documents.
- Each delivered document gets one `AWS::BEDROCK_KNOWLEDGE_BASE::DOCUMENT` node, with the key terms extracted from it. Document text stays in the knowledge base, and answers read it from the knowledge base passages.

## Whether questions answer

- Answers read passages from the knowledge base and cite the documents.
- S3 data sources deliver Markdown, PDF, HTML, DOCX and CSV documents. Images and image-only PDF pages answer when image extraction is on in the knowledge base.

## Before you connect

| Check | Ready when |
|---|---|
| Type | `aws bedrock-agent get-knowledge-base` shows a managed knowledge base |
| Documents indexed | `aws bedrock-agent list-knowledge-base-documents` lists every document the questions need as `INDEXED` |
| Versions | A superseded document says what replaces it, and the current one says it is current, with dates written out |
| Duplicates | The same file is not uploaded twice under the data source |

- Creating or syncing a knowledge base belongs to the `amazon-bedrock` skill in the `aws-core` plugin.

## Roles and grants

- The ingestion role is trusted by `bedrock.amazonaws.com`, with `aws:SourceAccount` and `aws:SourceArn` on the knowledge base ARN. Use the ingestion and data access policies in `permissions.md`.
- The data access role is trusted by `context.amazonaws.com`. It allows `bedrock:Retrieve` on the knowledge base ARN. Document answers need `bedrock:Retrieve`, and `bedrock:GetDocumentContent` alone does not answer them.

## Connect and map

1. Create the connection. A knowledge base connection has no scope, so it covers the entire knowledge base with all of its data sources:

   ```bash
   aws context create-connection --region <region> --name <name> --client-token <token> \
     --data-source "type=BEDROCK_KNOWLEDGE_BASE,location={arn=arn:aws:bedrock:<region>:<account-id>:knowledge-base/<knowledge base id>}" \
     --access-config "iamRole={roleArn=<data access role ARN>}" \
     --ingestion-config "roleArn=<ingestion role ARN>"
   ```

2. Map it on the agent context with `STANDARD` extraction and the `enterprise` or `business-process` ontology, named by its ARN. Never map the `data` ontology alone on a knowledge base mapping. The mapping entry in `aws context create-agent-context` is:

   ```json
   {"connectionId": "<connection ARN>", "type": "BEDROCK_KNOWLEDGE_BASE", "extractionDepth": "STANDARD", "ontologyMappings": [{"ontologyId": "arn:aws:context:<region>::ontology/enterprise"}]}
   ```

3. Set any data filter before the first delivery. A filter can select by file type, tags, dates and document size.

- A data filter limits which documents are extracted into the graph, not which documents answers can read. Answers can still cite documents the filter keeps out. To keep documents away from agents, connect a knowledge base that holds only what they may read.
- Set the filter before the first delivery. A later change applies only to documents sent after it.
- A knowledge base that does not exist, or one in another Region, answers 400 `Knowledge base data source not found.`

## When documents arrive

- After the agent context is `ACTIVE`, count the document nodes (`arrival-check.md`).
- Compare the expected documents (indexed, less those the mapping's data filter keeps out) with the document nodes through the observation window (`arrival-check.md`, "Waiting windows"). Consider a sync of the whole data source only after two complete post-window reads confirm the same missing document: name the data source and the agent contexts that map the connection, get the user's yes, wait for the ingestion job to finish, then count again. A sync is a write, and it can process additions, changes and deletions in that data source.
- Only a managed knowledge base feeds an agent context.
- Removing a knowledge base mapping deletes its document nodes. Adding it again answers 409 while the old data is deleted. Wait for the deletion to finish and read the mapping list again before adding it.

## Check that it worked

- Wait as `arrival-check.md`, "Waiting windows", says, with read calls only. Changing a knowledge base mapping while its documents are still arriving can start their load again.
- Build the expected list: the documents the knowledge base lists as `INDEXED`, less those the data filter keeps out.
- Find one document node for each expected document (`arrival-check.md`).
- Ask one question whose answer cites a document.

## What breaks

| Symptom | Cause | Next step |
|---|---|---|
| No document arrives, and the connection reads `ACTIVE` | The expected list, the mapping's data filter, the time since the last change, or an ingestion role grant | Check each in that order. Ask the role's owner to correct a grant only when a denied operation or a read of the policy shows the missing permission |
| Documents arrive with no entities | Extraction kept no key term from them | The document arrived. Its text stays reachable through the passages |
| A document Bedrock did not index | Indexing, not AWS Context | Check the document's status with `aws bedrock-agent list-knowledge-base-documents`, or the `amazon-bedrock` skill |
