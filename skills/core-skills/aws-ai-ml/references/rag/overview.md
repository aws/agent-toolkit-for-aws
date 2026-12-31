# RAG Evaluation with a Bedrock Knowledge Base

Measure whether context retrieved from a Bedrock Knowledge Base improves a candidate model's score on the project's evaluation set. The candidate "model + Knowledge Base" is scored by `model-evaluation` with the same model, dataset and criteria as the model's baseline evaluation, and lands on the project's leaderboard next to the same model without retrieval. The evaluation service retrieves passages for every row, fills the prompt template, calls the model and scores the answer; this reference picks the Knowledge Base, previews retrieval, settles the template, launches the job and points to the exact prompts the evaluation sent.

Prompt template: the text the evaluation fills with each row's prompt and passages. Code template: a file in `code_templates/`.

## Prerequisites

- A completed baseline evaluation of the candidate model (`model-evaluation`), scored with an LLM-as-Judge or Custom Scorer criterion; a `Benchmark` baseline cannot take retrieval (`../model-evaluation/overview.md` § *Evaluating a candidate with retrieval*). Its candidate, dataset, criteria and execution role are read from its manifest under `<project-dir>/manifests/`, and its verdict is the score retrieval is compared against. Without one, run the baseline evaluation first.
- The environment verified by `sdk-getting-started` (region, execution role).
- The launch template `../model-evaluation/code_templates/genai_evaluation_sdk.py`. If that file is not in this skill, the launch (Steps 4 to 7) has no validated workflow in this reference. Say so in the first reply. Then do Steps 1 to 3 only. Do not submit an evaluation job with other code.
- An existing Bedrock Knowledge Base in the evaluation job's account and Region, `ACTIVE` and synced at least once. It may hold labeled examples (an example store) or documents.
- The AWS CLI. The AWS MCP server is recommended but not required.
- The identity the agent runs as can make this reference's own calls (the execution role's own permissions are Step 2's):
  - Steps 1 and 3, Knowledge Base: `bedrock:ListKnowledgeBases`; and `bedrock:GetKnowledgeBase`, `bedrock:ListDataSources`, `bedrock:ListIngestionJobs` and `bedrock:Retrieve` on the Knowledge Base.
  - Step 3, S3: `s3:GetObject` on the evaluation dataset, plus `s3:ListBucket` when it is a prefix.
  - Steps 4-5, Prompt Management: `bedrock:ListPrompts` and `bedrock:GetPrompt`; `bedrock:CreatePrompt` and `bedrock:CreatePromptVersion` with `bedrock:TagResource` (both requests carry the `sagemaker:rag-evaluation` tag); optionally `bedrock:ListTagsForResource` (Step 5). Never `bedrock:UpdatePrompt`: `rag_prompt_create.py` does not change an existing prompt.
  - Step 6, lineage: `sagemaker:ListArtifacts`, `sagemaker:CreateArtifact`, `sagemaker:ListContexts`, `sagemaker:DescribeTrialComponent` and `sagemaker:AddAssociation`; optionally `sagemaker:ListTrialComponents` (Step 6).
  - Step 2, only when it simulates: `iam:SimulatePrincipalPolicy`.

## Where this reference starts

This reference starts after the candidate's baseline evaluation, when the user decides to test retrieval from their Knowledge Base, or asks whether retrieval would help a model that already has a baseline evaluation. A fine-tuned model package with a Knowledge Base is a valid candidate too: its baseline is that package's own evaluation, and the result keeps the package's customization technique. On the leaderboard, the candidate's RAG Dimensions set it apart from the same model or package without retrieval (`../leaderboard/overview.md`).

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- Building a RAG application or a Bedrock Agent on a Knowledge Base, or answering with `RetrieveAndGenerate`
- Creating a Knowledge Base, adding data sources to it, or syncing it
- A Knowledge Base in a different account or Region from the evaluation job
- Metadata filters or a search-type override on retrieval
- A Knowledge Base whose `knowledgeBaseConfiguration.type` is not `VECTOR`
- Retrieval for a customized Nova model

## Code templates and modes

| Template | What it does | Calls |
|---|---|---|
| `code_templates/rag_preview.py` | Retrieves for a few evaluation rows, fills the template the way the evaluation service does, flags leakage. Holds a copy of the service's default template (`DEFAULT_TEMPLATE`) and the rendering functions. The service can change its default; when a preview and a job disagree, check a finished job's `rag_prompt` in its results | Read-only: S3 `GetObject` (through the SDK), Bedrock `Retrieve`; writes the full preview to `[PREVIEW_PATH]` |
| `code_templates/rag_prompt_create.py` | Validates the user's template; then saves it as a versioned Bedrock prompt, or checks a versioned prompt the user already has | Bedrock Prompt Management |
| `code_templates/rag_lineage.py` | Records the Knowledge Base in the project's lineage | SageMaker lineage |

The agent runs these templates as scripts (script mode). Each one's IAM is in *Prerequisites*. Emit them into the notebook as well when the user works in notebook mode, following `../code_output_guide.md`. Every placeholder is filled inside the template's existing quotes, except the bare literals `[NUMBER_OF_RESULTS]`, `[PREVIEW_ROWS]` and `[RUN_LOG_ITERATION]`.

| Placeholder | Template | Format | Example |
|---|---|---|---|
| `[REGION]` | all | The evaluation job's Region | `us-west-2` |
| `[KNOWLEDGE_BASE_ARN]` | preview, lineage | `knowledgeBaseArn` from Step 1 | `arn:aws:bedrock:us-west-2:123456789012:knowledge-base/KB12345678` |
| `[KNOWLEDGE_BASE_NAME]` | lineage | `name` from Step 1 | `contract-clauses` |
| `[NUMBER_OF_RESULTS]` | preview | *Bare literal* integer 1-100. `5` unless the user chose another | `5` |
| `[DATASET_S3_URI]` | preview | The baseline evaluation's `[DATASET_S3_URI]` | `s3://my-bucket/eval/eval.jsonl` |
| `[PROMPT_FIELD]` | preview | The row field the evaluation sends as the prompt, read from the dataset's format (`query` in the SageMaker AI Evaluation format, `prompt` in a prompt/target file, `messages` in the OpenAI format) | `query` |
| `[ANSWER_FIELD]` | preview | The row field with the reference answer (`response`, `target`), or `""` when there is none | `response` |
| `[PREVIEW_ROWS]` | preview | *Bare literal* integer. `3` | `3` |
| `[PREVIEW_PATH]` | preview | Where the full preview is written, `<project-dir>/rag/preview.json` | `/work/projects/claims/rag/preview.json` |
| `[TEMPLATE_TEXT_PATH]` | preview, prompt | The file holding the user's template verbatim, `<project-dir>/rag/prompt_template.txt` (with `[EXISTING_PROMPT_ARN]`, `rag_prompt_create.py` writes the prompt's text there); `""` in the preview for the service's default | `/work/projects/claims/rag/prompt_template.txt` |
| `[EXISTING_PROMPT_ARN]` | prompt | The versioned Bedrock prompt ARN the user picked or gave (`arn:...:prompt/<id>:<version>`); `""` when the user pasted the template | `arn:aws:bedrock:us-west-2:123456789012:prompt/G6YW8KITTA:3` |
| `[PROMPT_NAME]` | prompt | The exact Bedrock prompt name the user approved at the launch summary (Step 4): 1-100 characters, each letter or digit optionally followed by one `_` or `-` (`PROMPT_NAME_RE`); `""` with `[EXISTING_PROMPT_ARN]` | `claims-rag-template` |
| `[PROJECT_ID]` | prompt | The active SageMaker Project's `ProjectId`, as model-evaluation fills its `[PROJECT_ID]`; `""` when no project is active. It is the value of the prompt's `sagemaker:rag-evaluation` tag (`true` without a project) | `p-abc123def456` |
| `[PROJECT_ARN]` | lineage | The active project's ARN | `arn:aws:sagemaker:us-west-2:123456789012:project/claims` |
| `[EVAL_JOB_ARN]` | lineage | The `arn` of the evaluation's launch run-log entry | `arn:aws:sagemaker:us-west-2:123456789012:job/GenAIEvaluation/claims-rag-1700000000-a1b2c3` |
| `[PROJECT_DIR]`, `[RUN_LOG_WRITER_DIR]`, `[RUN_LOG_STEP]`, `[RUN_LOG_ITERATION]` | prompt, lineage | The run-log placeholders in `../directory-management/overview.md` § *Run Log* | `rag-evaluation` |

## Workflow

### Step 1: Pick the Knowledge Base

List the Knowledge Bases in the evaluation job's Region with `aws bedrock-agent list-knowledge-bases --region <region>` (follow `nextToken`), and for each one its data sources with `aws bedrock-agent list-data-sources --knowledge-base-id <id> --region <region>`. Offer them to the user by name, with their description, status and data source names, so the user can tell which one holds data for this task; never ask for an id the agent has not listed.

- **Listing denied** (`AccessDeniedException`): say so, name `bedrock:ListKnowledgeBases` (in `AmazonSageMakerAIKnowledgeBaseEvaluationAccess`) for the identity that made the call (the agent's own; in Studio, the execution role), say the execution role also needs that policy for the evaluation job, and ask the user for the Knowledge Base name or id before any other lookup. ⏸ This is the one case where asking for an unlisted id is right.
- **None:** tell the user the account has no Knowledge Base in this Region. Creating one is supported by Bedrock but has no validated workflow in this reference (*Out of Scope*): offer best-effort guidance on creating and syncing one, then return to this step.
- **One:** recommend it and confirm it at the checkpoint in Step 4.
- **Several:** ask the user to choose one. ⏸ The preview in Step 3 depends on the choice.

For the chosen one, run `aws bedrock-agent get-knowledge-base --knowledge-base-id <id> --region <region>` and take `knowledgeBase.knowledgeBaseArn`; the job and the templates name it by that ARN. Check:

- `knowledgeBase.status` is `ACTIVE`. Otherwise report the status, and `failureReasons` when it is `FAILED`, and stop: the evaluation service rejects a Knowledge Base that is not ready.
- `knowledgeBase.knowledgeBaseConfiguration.type` is `VECTOR`; another type has no validated workflow (*Out of Scope*).
- It has synced: for each of its data sources, `aws bedrock-agent list-ingestion-jobs --knowledge-base-id <id> --data-source-id <data-source-id> --region <region>` shows at least one job with status `COMPLETE` and none `STARTING` or `IN_PROGRESS`. If none has completed, tell the user the Knowledge Base has never synced; if a sync is running, tell the user to wait for it. The service rejects both, so stop.

### Step 2: Check the execution role

The evaluation job uses the baseline's execution role (its `[ROLE_ARN]`) twice: `CreateJob` reads the Knowledge Base with it and rejects the job when it cannot, and the job retrieves with it for every row. On the Knowledge Base ARN, the role needs the four Knowledge Base actions in `../model-evaluation/overview.md` § *Execution role permissions*; the command and the statement below name them.

- **The agent runs as that role:** `aws sts get-caller-identity` returns `arn:aws:sts::<account>:assumed-role/<role-name>/<session>`, and `<role-name>` is the last segment of `[ROLE_ARN]`. Step 1's `get-knowledge-base`, `list-data-sources` and `list-ingestion-jobs` calls already proved three of the four, and Step 3's preview proves `bedrock:Retrieve`. Do not simulate. An `AccessDeniedException` in Step 3 means the role lacks `bedrock:Retrieve`: give the statement below and stop until the user says it is in place. ⏸
- **Otherwise**, check the role with `aws iam simulate-principal-policy --policy-source-arn <role-arn> --action-names bedrock:Retrieve bedrock:GetKnowledgeBase bedrock:ListDataSources bedrock:ListIngestionJobs --resource-arns <knowledge-base-arn> --query "EvaluationResults[].[EvalActionName,EvalDecision]" --output text`.
  - Every action is `allowed`: continue.
  - Any other decision: give the user this statement to add to the role, and stop until they say it is in place. ⏸ Changing the role is theirs to do; the agent never attaches it.

    ```json
    {"Effect": "Allow", "Action": ["bedrock:Retrieve", "bedrock:GetKnowledgeBase", "bedrock:ListDataSources", "bedrock:ListIngestionJobs"], "Resource": "<knowledge-base-arn>"}
    ```

  - The simulation itself is denied: give the same statement, say the service rejects the job at creation when the role lacks any of these actions, and continue.

**With a prompt ARN.** When Step 5 settles a versioned prompt ARN (`rag_prompt_arn`), `CreateJob` also reads that prompt version with the role, so the role needs `bedrock:GetPrompt` on it. Check it after Step 5 and before the launch: when the agent runs as the role, `aws bedrock-agent get-prompt --prompt-identifier <prompt-id> --prompt-version <version> --region <region>` succeeding proves it; otherwise simulate `bedrock:GetPrompt` with `--resource-arns <prompt-version-arn>`, with the outcomes above. When the prompt has a `customerEncryptionKeyArn`, the role also needs `kms:Decrypt` on that key. A missing permission gets these statements, next to the Knowledge Base statement above, and the same stop (the second only for a prompt with a `customerEncryptionKeyArn`):

```json
[
  {"Effect": "Allow", "Action": "bedrock:GetPrompt", "Resource": "<prompt-version-arn>"},
  {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "<customerEncryptionKeyArn>"}
]
```

### Step 3: Preview retrieval

Fill `code_templates/rag_preview.py` with the Knowledge Base ARN, `5` results, the baseline's dataset, the dataset's prompt and answer fields, `3` rows, and `[TEMPLATE_TEXT_PATH]` `""` (or the user's template file once Step 5 has settled it). Fill `[PREVIEW_PATH]` with `<project-dir>/rag/preview.json`. Run it. It writes the full preview to that file: for each row, the search text, the passages in retrieval order with their Retrieve scores, the exact prompt the evaluation will send, and any leakage finding, plus the template text it used (`template_text`). It prints the same without the prompts and the template, with each passage cut to 500 characters and marked where it was cut. Read the full passages and prompts from the file.

The preview, printed and saved, holds Knowledge Base passages and evaluation-row text, which can be confidential. Tell the user so: don't share the output or the file, and don't commit the file.

The agent determines from the passages which kind of Knowledge Base this is, and states it at the checkpoint:

- **Example store** (each passage is an input with its label): each retrieved example must carry its label, or retrieval shows the model inputs without answers. A task whose label only means something for its own question, such as an option letter for that question's choices, gains nothing from retrieved examples, because a retrieved row's label refers to that row's own choices and carries no meaning for the current question: recommend not running it, and ask the user to choose at the launch summary whether to stop or go on.
- **Document store**: no label rules apply. An `answer` leakage finding is expected when the reference answers quote the documents: that is grounding, not leakage.

The agent also compares the passages with the preview rows they were retrieved for. When they look unrelated to the rows' task or topic, or their Retrieve scores are uniformly low, the Knowledge Base may not fit the evaluation set. Scores are not comparable across Knowledge Bases or embedding models, so judge from the passages first and use no fixed score threshold. This is a soft check and no stop of its own: show the launch summary (Step 4) with the note that the passages don't look related to the evaluation set, and offer there to pick another Knowledge Base (Step 1). If the user keeps this one, their approval of that summary launches the run.

When a row returns no passages, the evaluation scores it with an empty `{{search_results}}`. When every row returns none, check the ingestion jobs (Step 1) before going on. With a single preview row, a `question` finding may be only the dataset's shared instructions. A row the preview reports as blank or too long fails in the evaluation too. A row reported without the prompt field means `[PROMPT_FIELD]` is wrong: refill it from the field names listed and rerun.

### Step 4: Launch summary

Hand the candidate to `../model-evaluation/overview.md` § *Evaluating a candidate with retrieval*, with `[RAG_CONFIGURATION_JSON]` set to the Knowledge Base ARN and the number of results (`{"knowledge_base_arn": "<arn>", "number_of_results": 5}`). Its launch summary is the single checkpoint for this run, and this reference adds to it:

- the Knowledge Base (name and ARN) and its kind from Step 3, with the mismatch note when Step 3 found the passages unrelated to the evaluation set;
- the number of results (`5` unless the user changes it);
- the prompt template: the service's default, or the user's once Step 5 has settled it, with its text from the preview file's `template_text`;
- the preview rows, with one row's full prompt as the evaluation will send it, from the preview file;
- a leakage warning when the preview flagged one: if the evaluation rows are also in the Knowledge Base, the score overstates what retrieval adds;
- the question whether the user has a RAG prompt template in production to share, so the evaluation matches it:
  - **Pasted text** is saved in the user's account as a versioned Bedrock prompt; it stays until they delete it. State the exact name it will get: before the summary, list the prompt names with `aws bedrock-agent list-prompts --region <region> --query "promptSummaries[].[name,id,arn]" --output text` (read-only; the CLI follows `nextToken`) and take the first of `<project-or-model>-rag-template`, `<project-or-model>-rag-template-2`, `-3`, ... that is not listed. The user approves that name or gives another, which is checked the same way.
  - **In Prompt Management:** offer the prompts `list-prompts` returned and use the picked one's newest numbered version (`list-prompts --prompt-identifier <id>`) unless they name another.
- with an active project, that Step 6 records the Knowledge Base in the project's lineage (an Artifact and associations, at no cost, kept until deleted);
- that every evaluation row makes a `Retrieve` call (an embedding call and a vector-store query, billed to the account) on top of the evaluation job, and that it runs against the account's Bedrock `Retrieve` quota, which production traffic shares.

⏸ The user approves the launch with these settings, changes the Knowledge Base or the number of results, or shares a template. A changed Knowledge Base or number of results reruns Steps 1-3 for the new values and comes back to this summary. A shared template is validated (Step 5), the Step 3 preview reruns with it, and this summary comes back with one row's prompt rendered from it; only the user's approval of that summary creates the prompt (Step 5 *Create*) and launches.

### Step 5: Settle the template

- **The service's default:** create nothing; `[RAG_CONFIGURATION_JSON]` has no `rag_prompt_arn`.
- **The user's pasted template:**
  - **Validate.** Save the text verbatim to `<project-dir>/rag/prompt_template.txt`, then fill every placeholder of `code_templates/rag_prompt_create.py`, with `[PROMPT_NAME]` the name stated at the launch summary, and run its Cells 1-2. They validate without calling AWS: `{{search_results}}` and `{{prompt}}` each exactly once, no other placeholder than `{{current_time}}`, at most 4,000 characters. When validation lists problems, tell the user what to fix; nothing is created and no job is launched until a corrected template passes. ⏸
  - **Preview.** When it passes, follow the order at Step 4's checkpoint.
  - **Create.** On approval, run the whole of `rag_prompt_create.py`. It creates the prompt under the approved name, tagged `sagemaker:rag-evaluation` and nothing else, and its version (the version request carries the same tag), and prints the versioned ARN; add it to `[RAG_CONFIGURATION_JSON]` as `rag_prompt_arn`. It never changes an existing prompt.
  - **Rerun or collision.** When a prompt already holds the name: a version with the same text is reused (a re-run), and a draft with the same text that an interrupted run left is versioned only when that prompt carries the `sagemaker:rag-evaluation` tag (a draft whose tags cannot be read counts as another prompt's). Otherwise the template creates nothing, leaves that prompt as it is, and stops with `"outcome": "name_taken"` and the next free name (`next_free_name`).
  - **Name.** On `name_taken`, tell the user the name is taken and offer `next_free_name`. ⏸ Run again only with a name the user approved, as `[PROMPT_NAME]`. To evaluate a version of an existing prompt as it is, use its versioned ARN as `[EXISTING_PROMPT_ARN]` instead.
- **An existing Bedrock prompt:** run the whole of `code_templates/rag_prompt_create.py` with `[EXISTING_PROMPT_ARN]` set to the versioned ARN the user picked or gave, `[PROMPT_NAME]` `""` and `[TEMPLATE_TEXT_PATH]` `<project-dir>/rag/prompt_template.txt`. Cell 2 refuses a DRAFT or unversioned ARN, or one outside the job's Region, without calling AWS; ask the user to create a version, or to paste the text. ⏸ Cell 3 reads that version (`GetPrompt`), checks that it is a TEXT prompt whose text meets the same rules, writes the text to the file, creates and changes nothing, and prints the same ARN; add it to `[RAG_CONFIGURATION_JSON]` as `rag_prompt_arn`. When the text fails the rules, tell the user what to fix in a new version of their prompt, or to paste corrected text. ⏸ When it passes, go back to Step 4.

With a prompt ARN from either path, run Step 2's prompt check before the launch.

An edited template is a new prompt version, and so a new candidate on the leaderboard. So is a Knowledge Base re-synced with changed documents: the candidate's RAG Dimensions include the Knowledge Base's last-modified time (`../leaderboard/overview.md`).

### Step 6: Launch

`model-evaluation` fills and runs `../model-evaluation/code_templates/genai_evaluation_sdk.py` with the baseline's values and `[RAG_CONFIGURATION_JSON]`; the template passes the retrieval settings to `GenAIEvaluator`'s `rag_configuration`, and its run-log writer records the launch. The dataset is the baseline's file unchanged. When the installed SDK's `GenAIEvaluator` has no `rag_configuration`, the template stops before submitting (`../model-evaluation/overview.md` § *Evaluating a candidate with retrieval*); the job is not submitted any other way.

When a project is active, run `code_templates/rag_lineage.py` after the launch, with the Knowledge Base, the project ARN and the job ARN from the launch entry. It links the Knowledge Base to the project, and to the evaluation job's trial component (lineage records an evaluation job as a trial component named `<job name>-aws-job`, not as an Artifact or a Context; by that name alone when `ListTrialComponents` is denied) when lineage has recorded the job. A lineage failure leaves the job running; report it to the user.

### Step 7: Hand-off note

If Step 6's lineage run printed that lineage had not recorded the evaluation job yet, rerun `rag_lineage.py` Cell 2 first.

After `model-evaluation` collects the result, run `aws sagemaker describe-job --job-name <name> --job-category GenAIEvaluation --region <region>` and parse its `JobConfigDocument` JSON string (`jq -r '.JobConfigDocument | fromjson'`, or `json.loads`). Its `RagConfiguration` echoes the settings as submitted, with no template text. The hand-off note gives all four, even when the user asked only about the score:

- the verdict next to the baseline's;
- where the results are: `ServiceOutput.EvaluationResultsOutputPath`, as an S3 URI;
- that each result row's `rag_prompt` is the exact prompt the model received, with its retrieved passages;
- a closing line that `model-deployment` gives the exact retrieval and prompt wiring for production when the user deploys this candidate.

When retrieval clears the bar, the user can adopt it and defer fine-tuning; when it helps but not enough, improve the Knowledge Base or the settings and evaluate again, or fine-tune with this result as the bar to beat.
