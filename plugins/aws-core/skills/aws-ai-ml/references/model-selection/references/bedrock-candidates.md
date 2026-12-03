# Bedrock Candidates

Enumerate the Amazon Bedrock models that the user's account can call in the selected region. The
frontier baseline shortlist then holds them beside the JumpStart candidates. This reference
produces candidates for evaluation only. It deploys nothing and it fine-tunes nothing.

## When to Use

Read this reference from `overview.md` Step 3B for a frontier baseline or a comparison of base
models on the user's own data. Read it from `overview.md` Step 3 for a Bedrock-only browse: the
user asks to browse or pick from the callable Bedrock models and names no JumpStart source. Do not read
it for the fine-tuning path (`overview.md` Routing Rule 9, and the Step 3A list): every candidate there must be fine-tunable on SageMaker.
Do not read it for the deployment path (`select-for-deployment.md`): that path deploys a
JumpStart model to a SageMaker endpoint. Do not read it when the user wants to call one
Bedrock-hosted model now: `model-deployment/references/bedrock-hosted-model.md` gives that call.

## Scope

Bedrock serves two kinds of models as managed APIs, and the pool holds the two:

- Proprietary models (for example Anthropic Claude, OpenAI GPT, Amazon Nova).
- Open-weight models (for example Qwen, Gemma, Llama, DeepSeek, GLM, gpt-oss).

The source decides the evaluation backend, not the model's identity. The raw catalog keeps one
record per hosting option. Apply the exact-model grouping and benchmark evidence rules in
`overview.md` Step 3B when presenting or ranking those records.

## Step 1: Enumerate the catalog

If you arrived here from `references/unified-catalog.md` or `overview.md` Step 3B, the Bedrock catalog is already enumerated and filtered: `get_catalog.py` returns the same candidate fields (its `card` holds `route`, `inference_profile_ids`, `input_modalities`, `output_modalities`, `streaming`, `customizations_supported`, and `facts`), applies the user's `--constraint` values to each Bedrock record through `references/bedrock-model-facts.md`, and returns the same `excluded` list. Do not run the script again; skip to Step 2.

Otherwise, run the script with the region resolved in `overview.md` Step 1. Put the output at `<catalog-file>`. Inside a project, `<catalog-file>` is `<project-dir>/manifests/bedrock-catalog.json` (`../directory-management/overview.md` § *Directory Structure*). Before a project exists, `<catalog-file>` is `<working-dir>/bedrock-catalog.json`, where `<working-dir>` is the absolute path of the user's working directory, not the installed skill directory:

```bash
python3 model-selection/scripts/get_bedrock_candidates.py <region> > <catalog-file>
```

The script is the Bedrock catalog. Do not list the models with `aws bedrock list-foundation-models`
in its place. That call alone omits a model the account can call only through an inference
profile, and keeps a model whose output is not text. When the user asked for the Bedrock catalog
alone, show every candidate with its `model_name` and `invocation_id`, in script order, one row per
candidate: never group the versions of a line into one row (`Claude Fable 5 / 5.1 / 5.2`) or shorten
an id (`…-fable-5-1`), because the user picks a row and the id goes into a `Converse` call. Copy the
`invocation_id` as the script prints it, with its `us.` or `global.` profile prefix: `model_id`
(`zai.glm-5.3`) is not the id a `Converse` call accepts for a profile-only model. Say that
the list came from the script. The list is supporting detail for the pick, with its count
(`SKILL.md` § *Working with the user*). Bedrock models carry no JumpStart license gate, so
this list gets no license note.

The script calls `ListFoundationModels` and `ListInferenceProfiles`, so the role that runs it must
allow `bedrock:ListFoundationModels` and `bedrock:ListInferenceProfiles`. The `BedrockCatalogList`
statement in the error paragraph below grants the two actions. In the `BedrockCatalogList` statement, `Resource` is `*` because
`bedrock:ListFoundationModels` and `bedrock:ListInferenceProfiles` have no resource type in the
[Service Authorization Reference](https://docs.aws.amazon.com/service-authorization/latest/reference/list_bedrock.html).

The script prints one JSON object. Keep the unmodified stdout in `<catalog-file>` until the pick has a run-log entry. Leave stderr separate so an error cannot enter the catalog. After exit 0, read the file's `candidates` and `excluded` with the fields listed here. Do not run the script again to filter, format, or recover fields. Read the file back with `python3 model-selection/scripts/read_catalog.py <catalog-file> [--field excluded] [--offset N]`, which prints ten records at a time in the script's own JSON; a whole catalog is longer than a tool's output limit. Read on from `batch.offset` + `batch.returned` until that sum reaches `batch.total`; a batch can hold fewer than ten records when it stops for length. Every candidate must have been read before the list is shown. Run the reader as its own command and let its JSON stand as the tool result: do not pipe it into `python -c`, `jq`, `head` or a loop, and do not read the file through a filter of your own. The batch the reader prints is the record that the reply and the run log quote, and a line you derive is not. The two lists hold:

- `candidates` holds every active text-to-text model that the account can call. Each candidate
  carries `invocation_id` (the id to put in a `Converse` call), `model_id`, `model_name`,
  `provider`, and `source` (always `bedrock`). Each candidate also carries `route` (`on_demand` or
  `inference_profile`), `inference_profile_ids`, `input_modalities`, `output_modalities`,
  `streaming`, and `customizations_supported`.
- `excluded` holds every other model with one `reason`: `not_active`, `not_text`,
  `not_text_generation` (embedding and rerank models), or `no_invocation_route` (an active text
  model with neither on-demand access nor a system inference profile in this region).

The script never invents a route. A model that is only reachable through a cross-region inference
profile gets the profile id as `invocation_id`. The profile that matches the region's geography
comes first (`us.` in a `us-*` region), then `global.`.

On an error the script prints one `Error: ...` line to stderr and exits 1. Tell the user the exact
line. A credentials or permissions error is not a reason to list Bedrock models from memory. An
`AccessDeniedException` on `ListFoundationModels` or `ListInferenceProfiles` means that the role
lacks `bedrock:ListFoundationModels` or `bedrock:ListInferenceProfiles`. Name the missing action
from the error line. Then find who owns the role. Run `aws sts get-caller-identity` and read the
role name in the `Arn`:

- When the platform supplied the credentials (a remote SageMaker Space or a hosted agent, whose
  `Arn` names the execution role the platform created, such as `SageMakerExecutionRole`), the
  platform owns the role. Report the
  missing action as a limit of the platform, not as a step for the user.
- When the user owns the role, ask them to add the `BedrockCatalogList` statement as an inline
  policy. Give them this command, which carries the one-statement policy document inline:
  `aws iam put-role-policy --role-name <role-name> --policy-name BedrockCatalogList --policy-document '{"Version": "2012-10-17", "Statement": [{"Sid": "BedrockCatalogList", "Effect": "Allow", "Action": ["bedrock:ListFoundationModels", "bedrock:ListInferenceProfiles"], "Resource": "*"}]}'`.
  The command adds one inline policy to the role, costs nothing, and is reversible:
  `aws iam delete-role-policy --role-name <role-name> --policy-name BedrockCatalogList` removes it.
  The policy applies to each session that uses the role, so the owner of a shared role must agree
  to it. Once the user says the policy is attached, run the script again. This command holds the
  one copy of the `BedrockCatalogList` statement.
- When the `Arn` does not settle it, ask the user whether they can edit the role.

The next step depends on the path that brought you here:

- When the user asked for the Bedrock catalog alone, there is no JumpStart list to continue with.
  Say that you cannot show the Bedrock catalog until the role allows the missing action, then stop.
  Do not list Bedrock models from memory. Do not show the JumpStart catalog in its place.
- When you arrived from `references/unified-catalog.md` or `overview.md` Step 3B, `get_catalog.py`
  reported the error in `sources.bedrock.error` and listed the JumpStart half. Then continue with
  the JumpStart candidates. The Bedrock catalog supplements the JumpStart shortlist, so a missing
  catalog narrows the pool and does not stop the selection.

## Step 2: Filter and mark the candidates

The catalog's `--constraint` filter has already applied the size, language, context
window, license, and model type constraints through `references/bedrock-model-facts.md`, and
the modality constraints from the API record itself; a candidate with no facts row passed only
the modality constraints, and its `card.facts` is `null`. Do not narrow further by model name or by what you recall about a model. Then record,
for each candidate you keep:

- `source: bedrock` and the `invocation_id`.
- Fine-tuning through this workflow: unavailable for the Bedrock hosting option, so the record's
  `fine_tunable` is `null` (`references/unified-catalog.md`). Some Bedrock models support
  customization through other workflows; do not make a general claim that the model cannot be
  fine-tuned.
- Reasoning tier, from the smoke call in Step 3 when you make one. Without a smoke call the tier
  is unknown: `overview.md` Step 3B takes no catalog fact from an outside source, and the tier is
  never shown to the user.

Apply the fairness and completeness rules of `overview.md` Step 3B to the Bedrock candidates in the
same way as to the JumpStart candidates.

## Step 3: Make sure that the shortlisted candidates are callable

Catalog metadata is not proof that the account can call a model. For each Bedrock candidate on the
shortlist, make one small `Converse` call with no tools. Use the call from
`model-deployment/code_templates/invoke-bedrock-hosted-model.py` with `MAX_TOKENS` set to 16 (not
1: a reasoning model must have room for its trace). Before the call, tell the user that the call is
billed per token and that the first call to a third-party model accepts the provider's license
agreement (`model-deployment/references/bedrock-hosted-model.md` item 4 applies here too), and get
their explicit agreement to the two.

Read the response:

- A `reasoningContent` block, or a `<think>` trace in the text, means the model reasons by default
  (tier 1). Record it. The evaluation must strip the trace and size `maxTokens` for trace plus
  answer.
- A direct answer means tier 2 or 3 for this request shape.
- `AccessDeniedException` is an access problem, not a model problem. Point the user at the access
  prerequisites in `model-deployment/references/bedrock-hosted-model.md` item 2, then do the call
  again. Do not drop the model silently.
- `ValidationException` is a request problem. A model can reject `temperature`. Do the call
  again without `temperature`. Drop the model only when the call still fails after the fix, and
  record the reason in the `excluded` run-log entry (`overview.md` Step 3B).

## Step 4: Present the shortlist and confirm

Present the shortlist with the table helper of `overview.md` Step 3B (**The table**): the Bedrock
options are the rows of its `Pay per token (Bedrock)` table, with the columns it prints and no
others. Keep each option's `invocation_id` for the run log and the evaluation, not as a column.
Apply the cost rule in `overview.md` Step 3B, which reads prices with
`pricing/references/inference-pricing.md`. Ask the user to add or
swap candidates before the evaluation; on the Step 3B path, this is the shortlist confirmation
there, asked once. ⏸ Wait for the user.

## Output

For a direct browse pick, use `references/unified-catalog.md` Step 4, including its rule for a pick before a project exists. For a frontier shortlist, return to `overview.md` Step 3B. Those paths use the same `candidates` record shape from Step 3B. The Bedrock `model_id` is the `invocation_id`, and `"fine_tunable": null` is its value.

The `model-evaluation` reference runs each candidate over the same evaluation dataset with the same
scorer and returns one leaderboard. The user picks the winner from that leaderboard.

## Links

- Supported models and IDs: https://docs.aws.amazon.com/bedrock/latest/userguide/models-supported.html
- Inference profiles: https://docs.aws.amazon.com/bedrock/latest/userguide/cross-region-inference.html
- Model access prerequisites: https://docs.aws.amazon.com/bedrock/latest/userguide/model-access.html
- Pricing: https://aws.amazon.com/bedrock/pricing/
