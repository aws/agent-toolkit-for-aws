# RAG Hand-off After Deploying a Candidate Evaluated with a Knowledge Base

A candidate evaluated with a Bedrock Knowledge Base (RAG) was scored on prompts the evaluation service built from retrieved passages. The model deploys as its family does (`../overview.md`, or `bedrock-hosted-model.md` for a model Bedrock hosts); this file adds what the application needs to build the same prompts: a snippet that retrieves and fills the template, put in front of the model call the deployment already gives, and a hand-off note. The rag reference owns how the evaluation service fills a template: its default template and rendering functions in `rag/code_templates/rag_preview.py`, which the snippet copies.

## When this applies

The leaderboard's hand-off carries `RAG_KNOWLEDGE_BASE_ARN`. Without it, skip this file; the deployment is unchanged.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- A SageMaker endpoint whose container does not accept OpenAI chat requests (`messages`)
- Matching the evaluation's decoding settings or a system message its dataset rows carried

## Workflow

### Step 1: Collect the values

From the leaderboard's hand-off, verbatim:

- **Knowledge Base:** `RAG_KNOWLEDGE_BASE_ARN`. It can end in a `:<revision>` suffix after the Knowledge Base id; the snippet drops it, and the IAM policy in Step 3 names the ARN without it.
- **Number of results:** `RAG_NUMBER_OF_RESULTS`.
- **Template:** `RAG_PROMPT_TEMPLATE_ARN`, a versioned prompt ARN; when the hand-off says the default template was used, `""` (the evaluation service's default).
- **Knowledge Base last-modified time:** `RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME`, for the note; when absent, none was recorded.

And the model to call:

- A model this deployment put on an endpoint: that endpoint, and its inference component when the pathway made one.
- A candidate evaluated on an existing endpoint (its `model_ref` is an endpoint ARN): that endpoint. There is nothing to deploy.
- A Bedrock-hosted model: its model ID or inference profile ID.

### Step 2: Confirm, then give the code

Show the Knowledge Base ARN, the number of results, the template (prompt ARN or the default) and the model to call with the values the user approves: for a model this deployment puts on an endpoint, in the pathway's configuration summary, so that one approval covers both; otherwise (a Bedrock-hosted model, or a candidate on an existing endpoint) in a summary of their own. ⏸ Wait for the user's approval, or for the values they change.

Then fill `../code_templates/rag-production-snippet.py` and add one last cell after it: the model call the deployment already gives, with `build_prompt(<user input>)` as the user message's content in place of its example prompt.

- A SageMaker endpoint: Cell 6 of `../code_templates/deploy-oss-sagemaker.py`, the OpenAI chat request (`messages`), whichever pathway deployed the model. The cell also carries what that template's Cells 1 and 2 give it: the `json` and `Endpoint` imports, the attribution lines, `os.environ["AWS_DEFAULT_REGION"]`, and `endpoint = Endpoint.get(endpoint_name=...)` with the inference component name when there is one. It needs the SageMaker Python SDK, which `sdk-getting-started` installs; list it with boto3 as the code's dependencies.
- A Bedrock-hosted model: Cell 2 of `../code_templates/invoke-bedrock-hosted-model.py`, with `PROMPT = build_prompt(...)`.

Write it as `code_output_guide.md` says; for a Bedrock-hosted model outside a project, give it in the reply. It is the application's code: the agent does not run it.

| Placeholder             | Format                                                   | Example                                                            |
| ----------------------- | -------------------------------------------------------- | ------------------------------------------------------------------ |
| `[KNOWLEDGE_BASE_ARN]`  | `RAG_KNOWLEDGE_BASE_ARN` verbatim                        | `arn:aws:bedrock:us-west-2:123456789012:knowledge-base/KB12345678` |
| `[NUMBER_OF_RESULTS]`   | _Bare literal_ integer, `RAG_NUMBER_OF_RESULTS`          | `5`                                                                |
| `[PROMPT_TEMPLATE_ARN]` | `RAG_PROMPT_TEMPLATE_ARN`; `""` for the default template | `arn:aws:bedrock:us-west-2:123456789012:prompt/G6YW8KITTA:3`       |

### Step 3: Give the hand-off note

Add these to the Step 6 summary of `../overview.md`, as its retrieval topic; when nothing was deployed (a Bedrock-hosted model, or a candidate on an existing endpoint), give them with the code:

- The Knowledge Base (ARN), its last-modified time when it was evaluated (or that none was recorded), the number of results, and the template: the prompt ARN with its version, or the evaluation service's default. A re-sync with changed documents can change answers.
- An IAM policy document (JSON) for the application's role, one statement per resource, each scoped to that resource's ARN: `bedrock:Retrieve` on the Knowledge Base, named without a `:<revision>` suffix; `bedrock:GetPrompt` on the prompt when one is set (and `kms:Decrypt` on its key when a customer managed key encrypts it); and `sagemaker:InvokeEndpoint` on the endpoint, or `bedrock:InvokeModel` on the model or inference profile (for a profile, also the foundation-model permissions item 2 of `bedrock-hosted-model.md` gives). Give the user the policy to attach themselves; do not attach it.
- That the scores hold only while production retrieves from that Knowledge Base with those settings and builds the prompt this way: a filter, another number of results or an edited template makes production differ from what was scored. The call's decoding settings, and a system message the evaluation's dataset rows carried, are not set from the evaluation; say so.
