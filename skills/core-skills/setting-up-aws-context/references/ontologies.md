# Ontologies

## Contents

- What an ontology does here
- When one is needed
- Tables first
- Import your own
- Generate one from documents
- Read the warnings, fix and import again
- Bring it to the tables and documents
- The proposed links: list, explain, stop
- Change a model

## What an ontology does here

An ontology is a model of business concepts: classes, the relationships between them and their attributes, with definitions. In AWS Context it does three things:

- it types the entities extracted from documents;
- its classes and properties become nodes in the context graph once its import publishes;
- tables and columns link to its classes through approved `MAPPED_TO` links.

The ontology guides how the agent answers. State a rule in a class comment, where the agent reads it as text.

## When one is needed

| Situation | Add |
|---|---|
| Descriptions and glossary terms carry every meaning the questions need | Nothing beyond the system ontologies |
| Questions need joins, metrics or definitions | Query examples and a data dictionary (`customizing.md`) |
| A meaning lives only in the customer's model | A custom ontology |
| Documents need entities typed under business classes | A custom ontology on the knowledge base mapping |
| Table names are cryptic and questions use business terms | A custom ontology, for its table links |
| A definition must be cited as a class | A custom ontology |

The system ontologies are `data` for every Glue mapping, and `enterprise` and `business-process` for knowledge base mappings. Every mapping names at least one ontology, so a Glue mapping names `data`. Customers do not edit the system ontologies.

## Tables first

For table links, load the tables and confirm them with the arrival check, then bring the ontology in. A document-only ontology needs only the documents' arrival. Once the import publishes, link proposals follow for the tables already loaded, later than the import itself. Before saying none came, list proposals with status `PENDING_REVIEW`, because a pending proposal does not show in the graph.

## Import your own

Use one self-contained OWL Turtle file. Show the file, destination account and Region, and who can read the registered ontology. If the user asked to add this supplied file to a named agent context, also identify that context and who can see its classes. That request approves registering this file if needed and associating the resulting ontology with that context. If the user identified an already published ontology, use its approved version and skip registration. Otherwise get the user's yes before sending the file. For a file approved for registration, `aws context create-ontology` (console: Import ontology) takes the Turtle text itself in `--source`:

```bash
aws context create-ontology --region <region> --name <name> --client-token <token> --source-format TURTLE --source "<the Turtle text>"
```

It answers with its id and ARN, version `1.0.0` and its validation issues. Take the identifier the response returns (`ontologyId` or `id`); if only the ARN is returned, use its final segment. Read its status with `aws context get-ontology --region <region> --ontology-id <id> --query status --output text`. Merge every imported term into the file, because `owl:imports` is refused.

Authoring rules:

- Scope the model to the business area and the questions. On a knowledge base mapping, stay within 128 classes and 49 fields per class, including the fields the service adds.
- Give every class a clear `rdfs:label` and one `rdfs:comment` or `skos:definition` that says what one instance is and tells it apart from similar classes. Put aliases, code meanings and formulas at the start of the comment.
- For table links, label each class in the words the table's name and description use. Add the table name as `skos:altLabel`. Name each property in `rdfs:label` with the column's words.
- Give every datatype property an `rdfs:domain`. Give each object property one domain and one range, with the range class in the same file.
- Type identifiers as `xsd:string` unless every value is a number.
- Avoid number, date or true-or-false attributes named like built-in fields, such as `version`, `unit`, `name` and `createdAt`.
- Use a `#` or `/` before each local name, and a distinct local name per class.
- Use `rdfs:subClassOf` only when every instance of the narrower class is also an instance of the broader class. State rules in comments, and leave out inverse properties and unions.

An ontology over the knowledge base mapping limits registers with `MAPPING_LIMITS_EXCEEDED`. It can still be associated with the tables for table links.

## Generate one from documents

1. List the selected files from the documents or folder the user named, the destination account and Region, and who can read the draft. An explicit instruction to have AWS Context draft from those documents approves sending those files to start generation. Otherwise ask before sending them. An instruction to publish an existing draft supplies no upload approval. Review the generated draft before using any approval to publish it. Associate it only if the user also approved that ontology and a specific agent context.
2. Start a run with `aws context start-ontology-induction` (console: Create ontology, then Generate ontology). Each document carries its name, its content type and its content. The content type is `MARKDOWN` for a Markdown file, `TXT` for plain text and `PDF` for a PDF. The content member takes each file's original bytes, base64-encoded, with `--cli-binary-format base64`. After the start, compare each file's size as `customizing.md`, "Before an upload", says. Write the user's requirements in `--prompt`. A requirement such as "Model only billing concepts" narrows the draft:

   ```bash
   aws context start-ontology-induction --region <region> --client-token <token> --ontology-name <name> \
     --ontology-description "<description>" --prompt "<requirements>" \
     --input-config '{"documents": [{"name": "<file name>", "contentType": "MARKDOWN", "content": "<base64 of the file bytes>"}]}' \
     --cli-binary-format base64
   ```

3. Optionally name a published template ontology with `--seed-ontology-id`. Compare the draft with the seed and the selected documents.
4. Read the run with `aws context get-ontology-induction --region <region> --ontology-induction-id <id>` and a `--query`. Use the agreed Region. Select only status, identifiers, revision and validation codes for the transcript. Take the identifier the response returns (`ontologyInductionId` or `id`); if only the ARN is returned, use its final segment. It reads `INDUCING` while it runs. Wait until it reads `DRAFT`, `FAILED` or `CANCELLED`. A `DRAFT` run names the new ontology: read its id from `ontologyId`, or from the end of `ontologyArn` when the answer has no `ontologyId`.
5. Read the draft with `aws context get-ontology --region <region> --ontology-id <id>` and a `--query`. Use the agreed Region. Select only status, identifiers, revision and validation codes for the transcript. Review the full draft in the approved console, and show the user its classes in plain words.
6. Check every number, date and true-or-false attribute against the authoring rules above.
7. The user publishes it in the console. Or, after the user's yes, publish it with the `revisionId` from step 5:

   ```bash
   aws context update-ontology --region <region> --ontology-id <id> --revision-id <revisionId> --status PUBLISHED --client-token <token>
   ```

8. If the user approved association with a named agent context, follow "Bring it to the tables and documents". Otherwise stop after publication.

- Generate from a small set of policy documents or with a template, not from a whole corpus.
- Each generation run gives its own draft, so review a draft as a starting point. Compare the draft with the seed and the selected documents, and verify the definitions, rules and relationships this use depends on before publishing.
- Add `skos:altLabel` for table links yourself.
- Each run gives a new ontology with its own IRIs.
- To change a published ontology's classes, download its Turtle, edit it and import it under a new name.

## Read the warnings, fix and import again

Read every validation issue before mapping the ontology. A dropped property shows in these issues.

| Issue | Meaning | Fix |
|---|---|---|
| `SYNTHESIZED_NODE_ID` | No usable identifier, so the service adds one | Add an identifier property of type `xsd:string` |
| `SYNTHESIZED_LABEL` | No label field, so the service adds a `name` field and names instances by it | Nothing to fix: the issue is informational |
| `UNMAPPABLE_PROPERTY` | No `rdfs:domain`, or an object property whose range class is not in the file. The property is dropped | Add the domain, or the range class |
| `UNMAPPABLE_CLASS` | No `#` or `/` before the class's local name | Fix the IRI |
| `UNHANDLED_CONSTRUCTS` | Restrictions, class expressions or `owl:hasKey` | Restate them in the class comment |
| `DOCUMENTATION_TRUNCATED` | A comment was cut | Shorten it, and keep the key text at the start |
| `RESERVED_PROPERTY_RETYPED` | A reserved name such as `name`, typed other than string, retyped to string | Rename or retype it |
| `MAPPING_LIMITS_EXCEEDED` | Over the knowledge base mapping limits | Scope a slice for documents, or use it for table links only |
| `UNSAFE_RDF`, `RDF_PARSE_ERROR` | `owl:imports`, or a Turtle syntax error with its line | Merge the imports, fix the line |
| `NO_CLASSES` | No classes | Add classes |

An imported ontology keeps version `1.0.0`. A fixed model is imported as a new ontology, after the user's yes. After importing, check that each string a question depends on survived.

## Bring it to the tables and documents

Each route is a write. For a requested document-typing change, show the mapping owner the complete before-and-after mapping, affected sources and possible document reprocessing. The owner applies a shared mapping change. Re-read immediately before the change, preserve all other entries, filters and depth, and stop if the approved state has changed. Never remap to replay missing documents. An association with the tables needs the user's separate yes, which a request that names the agent context and gives the go-ahead to add this ontology to it already gives ("Import your own").

| Route | When | What happens |
|---|---|---|
| Map it on the knowledge base mapping | Documents need the business classes | Extraction types documents by its classes once the mapping exists. An import change set follows. Changing a knowledge base mapping can reprocess documents. Never change a mapping to replay missing documents |
| Associate ontologies: `aws context start-task` with an ontology import that names each ontology by its id or ARN, and optionally its version | Tables need the classes, or the agent context has only Glue sources | When the task completes, its change set publishes or waits |

- A custom ontology is accepted only on a knowledge base mapping.
- Read the attached policies' published versions and their rules. If publication behaviour cannot be established, say before asking for approval that the change may become visible immediately. A held import takes effect once a person approves it.
- A second import of the same ontology version ends `FAILED` with `ONTOLOGY_ALREADY_IMPORTED`.
- Once the import publishes, its classes are in the graph even while the table links are still held.
- Associate an ontology with the tables like this, naming the ontology by its id or ARN:

  ```bash
  aws context start-task --region <region> --agent-context-id <id> --client-token <token> \
    --input-configuration '{"importOntology": {"ontologies": [{"ontologyId": "<ontology id>", "ontologyVersion": "1.0.0"}]}}'
  ```

- Wait with `aws context get-task --region <region> --agent-context-id <id> --task-id <task id> --query status --output text` until it reads `COMPLETED`, `FAILED` or `CANCELLED`.
- Confirm that the import published, and match each class by its exact IRI: a keyword match on a class name can find an older ontology. Search for each class name, filtered to `AWS::CONTEXT::ONTOLOGY_CLASS` nodes, and keep only the nodes whose IRI belongs to this ontology. Search takes its request as one inline JSON string, because its `query` member collides with the CLI's own `--query` option. Read every page, passing back the token the answer carries:

  ```bash
  aws context search-agent-context --region <region> --no-paginate --cli-input-json '{"agentContextId": "<id>", "query": "<class name>", "searchType": "KEYWORD", "maxResults": 10, "filter": {"in": {"key": "nodeType", "value": {"stringListValue": ["AWS::CONTEXT::ONTOLOGY_CLASS"]}}}}'
  ```

## The proposed links: list, explain, stop

1. Page through pending proposals in the agreed Region with `aws context list-curation-proposals --region <region> --agent-context-id <id> --status PENDING_REVIEW`, passing back the token each answer carries.
2. Show only ontology-grounding proposals attributable to the requested ontology and version and to the approved tables. For each, read its operations with `aws context list-change-set-operations --region <region> --agent-context-id <id> --change-set-id <change set id>`, and verify every operation's edge type, source id and target IRI. Skip mixed or unidentifiable proposals.
3. Explain each matched proposal in plain words: "this proposal links the table customer_accounts to your class Customer, and its column cust_id to customer id". Say whether the class describes what one row of the table is. A related class, or a link to an archive or copy table, is a reason to reject.
4. If none match, report that none was observed, and say that proposals will show on the Curation tab under "Changes to review".
5. Stop. The user approves or rejects each whole matched proposal on the Curation tab, under "Changes to review". Never send the decision.
6. After the user decides, read back only the approved link: Traverse at `BOTH` from the table, and select with `--query` only the edge to the approved class IRI.

- Read the attached policies' published versions and their rules. If publication behaviour cannot be established, say before asking for approval that the change may become visible immediately. A policy's rule also says how long a held proposal waits.
- Tables with no matching class get no proposal.
- Link proposals vary between runs. Review each one against the binding the user expects.

## Change a model

1. Import the corrected Turtle as a new ontology under a new name, after the user's yes, and read its issues. Never delete the old one to reuse its name.
2. For documents, follow the shared mapping procedure above: the mapping owner applies the change. For tables, associate the new ontology after the user's yes.
3. Review the new links.
4. Leave the old ontology in place. Tell the user that it remains and can be removed later in teardown (`first-build.md`, "Teardown").
