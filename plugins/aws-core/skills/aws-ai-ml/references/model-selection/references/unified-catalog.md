# Unified Model Catalog

One catalog of the SageMaker models and callable Amazon Bedrock Serverless models the user can baseline, in one record shape. Use it when the user wants to browse or compare candidates from the two sources at once, for example at the start of a Project before an evaluate-first plan. A user who asks which model to use, or what is available for a use case, asks for the shortlist of `overview.md` Step 3B, not for this page (Routing Rule 3). To deploy a SageMaker model as-is, `references/select-for-deployment.md` Steps 5A to 6 resolve its instance and hosting configuration, for a pick from this page too.

## Model classes the catalog carries

The class comes from the hub's `data_types`, `input_modalities`, and `output_modalities` keywords (the `--list-values` output of `get_deployable_models.py`) and from the Bedrock facts table. The table below is a captured `--list-values` output of the public hub, so a live `--list-values` run outranks it. A keyword the run returns and the table lacks is a class the catalog gained. `overview.md` Routing Rule 6 reads the run, or this table when no shell can run it, before any model is named. A task that takes a class with no model in either gets no list, from the catalog or from memory.

| Class the catalog carries | Hub values | What a model of this class does and does not do |
|---|---|---|
| Text generation, chat, reasoning, code | `data_type:text` or `data_type:multimodal`, `input_modality:text`, `output_modality:text` | Reads and writes text. A vision-language model that reads text and writes text is in this class too, with `data_type:multimodal`. The Bedrock route is this class alone: `get_bedrock_candidates.py` keeps a model with `TEXT` in and `TEXT` out and drops an embedding or rerank model (`not_text`, `not_text_generation`), so the Bedrock embedding, rerank, and image models are outside this catalog, not outside Bedrock. |
| Vision-language | `data_type:multimodal`, `input_modality:image` or `input_modality:video`, `output_modality:text` | Reads an image or a video frame and writes text. It can name or locate an object in words, or as a box or a point written as text. It produces no pixel mask and no keypoint set. |
| Image classification, object detection, instance and semantic segmentation of still images | `data_type:vision`, `input_modality:image`, `output_modality:text`, `output_modality:image`, or `output_modality:embeddings` | Labels an image, draws boxes, or writes a mask for one still image on a SageMaker endpoint. No keypoint or pose model, and nothing that runs on a phone. |
| Text to image and text to video | `input_modality:text`, `output_modality:image` or `output_modality:video` | Writes an image or a video from a prompt. |
| Speech | `data_type:audio`, `input_modality:audio`, `output_modality:text` or `output_modality:audio` | Transcribes speech, or reads text aloud. |
| Embeddings and reranking | `output_modality:embeddings`, or a `name:rerank` filter (the hub's rerankers carry no modality keyword, and `--list-values` lists no task) | Writes a vector or an order for retrieval, no generated text. |
| Tabular and time series | `data_type:tabular`, `input_modality:tabular` or `input_modality:time series`, `output_modality:text` or `output_modality:forecasts` | Classifies or regresses rows, or forecasts a series. |
| Protein structure | `data_type:biology`, `output_modality:structure` | Predicts a protein structure. |

Classes with no model in the catalog, in the words users use for them:

- Keypoint and pose detection (foot, hand, or body landmarks in a video stream).
- Real-time per-pixel segmentation of a video stream.
- A model packaged to run on a phone, in a browser, or on an edge device (CoreML, TFLite, ONNX Runtime Mobile).
- Model format conversion.
- 3D reconstruction.
- Audio or video generation beyond the two rows above.

Every model in the catalog runs on a SageMaker endpoint, a SageMaker training job, or Bedrock, never on the user's device. A new class enters this table when a `--list-values` run returns a keyword for it. Before the reply says that a class is missing, read the live `--list-values` keywords for it (an `output_modality` such as `keypoints`, a `data_type` such as `pose`). A matching keyword means the catalog gained the class: drop the claim and run the catalog for it.

### When a task takes a missing class

The reply names the missing class. It names the closest class the catalog carries and what it does and does not do (a vision-language model locates an object in a frame as text, a box, or a point, and produces no pixel mask). It says that SageMaker and AWS support the work (a training job with the user's container, SageMaker Neo for an edge target) but this reference has no validated workflow for it. It names the steps the skills can run (a training job with the user's container, a text-model evaluation, a catalog deployment) and gives best-effort guidance for the user's own steps. That guidance names no model, model family, or architecture for the missing class (no detector, segmenter, or backbone name, not as a candidate and not as an architecture to train): it describes what the user's model must do, and the user picks it. A catalog shortlist for the part of the task the catalog does carry appears only when the user picks that part, from a catalog run.

## Step 1: Enumerate

Run `python3 model-selection/scripts/get_catalog.py <hub-name> [region] [--source jumpstart|bedrock|all] [--constraint key:value ...] [--describe filtered|none] --compact --output-file "${TMPDIR:-/tmp}/model-selection-catalog.json"`. The compact index on stdout names the models; the file holds their full records. Run the command as its own tool call, with no pipe, no filter, and no redirect after it: its output stands as the tool result, and a `| tail -c` or `| python -c` after it hides the run from the record. The hub name and region come from Step 1 and Step 2 of `overview.md`. Pass `--source jumpstart` or `--source bedrock` only when the user asked for one source. For a recommendation, `overview.md` Step 3B runs the same command in the background and adds the use-case constraints.

`--constraint` takes the same `key:value` filters as `references/select-for-deployment.md` Step 2 (size, license, language, context window, data type, modalities, and fine-tuning technique), one flag per value; the script applies them to the JumpStart half on its search keywords before reading any model document, and to the Bedrock half through `references/bedrock-model-facts.md` (the size, context window, license, model type, and languages Bedrock's API does not publish), and echoes them under `constraints` in the output. `sources.bedrock.filtered_out` counts the Bedrock models the constraints removed. A browse with no requirement runs without `--constraint`; it then reads one document per hub model (the public hub holds hundreds), so pass `--describe none` when the user only wants to look at the list. With `--describe none`, `card.hub_document` is `null` for every JumpStart record. Compact stdout contains only `model_name`, `provider`, `available_on`, and `fine_tunable` for candidate discovery. `model_name` and `provider` are the Bedrock record's when the model has one, else the hub record's. Before displaying or recording a selected model, read its `model_id`, `invocation_id`, license, fine-tuning fields, and source-specific `card` from the matching full record in the output file. Never infer those fields from the compact index. A `customization_technique` constraint accepts the values mapped in `references/select-for-deployment.md` Step 2d and removes Bedrock records because this skill applies the filter to SageMaker fine-tuning recipes.

The JumpStart half lists every model of the hub, fine-tunable or deploy-only; a record's `fine_tunable` field says which. The fine-tuning path (`overview.md` Routing Rule 9, and the Step 3A list) narrows to fine-tunable models, because a fine-tuning plan needs one. Here the user is choosing a baseline to evaluate, and a deploy-only model can be that baseline.

The script lists both sources with read-only calls and never invokes a model. Read `sources` in the output first: a source that failed carries an `error` text and a `count` of 0, and the other source is still listed. Tell the user which source is missing and why, and continue with the records you have. Never fill a missing source from memory.

A `sources.bedrock.error` that names `AccessDeniedException` means that the role lacks `bedrock:ListFoundationModels` or `bedrock:ListInferenceProfiles`. The error text names the missing action. Read the `AccessDeniedException` paragraph of `references/bedrock-candidates.md` Step 1 for who owns the role (the platform or the user) and for the inline-policy command.

## Step 2: Read the Records

The docstring of `scripts/get_catalog.py` is the authoritative list of record fields and card fields; what follows is how to read them. Every entry of `candidates` has the same fields:

- `source`: `jumpstart` or `bedrock`. It decides the evaluation backend.
- `model_id`: the hub content name for JumpStart, the foundation model id for Bedrock.
- `invocation_id`: the id a `Converse` call accepts, Bedrock only (`null` for JumpStart).
- `model_name`, `provider`.
- `license`: the normalized license keyword (case folded, with spaces, underscores, and hyphens treated alike): the hub keyword for JumpStart, the `bedrock-model-facts.md` row for Bedrock, where the provider's terms still apply on the first call (see `references/bedrock-candidates.md`); `null` when neither names one. When a JumpStart record's value is `null`, read the model's live Hub document with `python3 model-selection/scripts/get_model_details.py <hub-name> <model_id> <region>` (`overview.md` Step 4a) and display its `license` and `source_url`; do not report that the model has no license.
- `fine_tunable`: whether this skill can fine-tune a JumpStart record, fine-tunable or deploy-only. It is the Hub document field `SupportedCustomizationTechniques` when the document was read and carries the field: `true` when it holds a technique, `false` when it is empty. When the field is absent, the read failed, or no document was read (`--describe none`), it is whether the hub tags the model `@capability:customization`, the keyword the hub sets for a model with an AWS-tested customization path. The tag remains the compatibility answer for records whose document predates or omits the field. `null` for Bedrock. `card.hub_document.customization_techniques` says which source answered: a list when the field was read, `null` when the tag answered. With `--describe none`, `card.hub_document` itself is `null` and the tag answered for every record. The shortlist's `If the base model falls short` column shows a `true` record as `Fine-tune (<techniques>)`, the techniques in upper case in the order SFT, DPO, RLVR, RLAIF. For a record without the field, that entry shows the `card.recipes` techniques, the one permitted fallback for the technique names, because the hub derives those keywords from the same recipe collection as the field. With no recipe either, the record's `fine_tunable` answers, and a `true` record reads `Fine-tune (techniques unknown)`. A `false` record has no fine-tuning entry, and a field with no technique and a model with no JumpStart record have none either. Never infer the answer from a model name, a model family, or a Bedrock record. Tell the user when a candidate they pick has no fine-tuning entry in this workflow, and name what its `If the base model falls short` entry offers instead.
- `size`, `size_bucket`: the parameter-count label and its normalized bucket: the hub keyword for JumpStart, the facts row for Bedrock; `null` and `unknown` when neither has one (every closed frontier model).
- `card`: the fields that exist for one source alone.

A JumpStart `card` holds `hub_name`, `version`, `tasks`, `input_modalities` and `output_modalities` (the hub's modality keywords), `recipes` (the fine-tuning techniques the hub publishes for the model, among `sft`, `dpo`, `rlvr`, `rlaif`), `framework`, `context_window`, `description`, `original_creation_time` (the hub's model-level catalog date, ISO 8601; `scripts/rank_by_proximity.py` orders ties by it), and `hub_document` (`customization_techniques`, `quality_benchmarks`, `hostable`, `default_inference_instance_type`, `hosting_benchmarks`, and `read_error`, read once from the model's Hub document; `scripts/hub_model_facts.py` defines each). `hostable` is `true` when the document names an inference instance type or a hosting artifact, so a SageMaker endpoint can serve the model as-is; `false` for a customization-only record (a Hub document with no `SupportedInferenceInstanceTypes`, `DefaultInferenceInstanceType`, or `HostingArtifactUri`), which shows no SageMaker hosting option in the shortlist; `null` when the read failed. `hub_document` is not the `HubContentDocument` and carries no access field; Step 4a of `overview.md` reads `model_access` from the document itself.

A Bedrock `card` holds `route` (`on_demand` or `inference_profile`), `inference_profile_ids`, `input_modalities`, `output_modalities`, `streaming`, `customizations_supported` (Bedrock-side customization as the API lists it; it is not this skill's fine-tuning and does not set `fine_tunable`), and `facts` (the model's `bedrock-model-facts.md` row: `tasks`, `size`, `context_window`, `license`, `model_type`, `languages`, and `description`, the one sentence `scripts/rank_by_proximity.py` searches for the user's words; `null` when the table has no row, in which case say the fields are unknown rather than inferring them).

`excluded` lists the Bedrock models the account cannot call for text generation, each with a reason; `references/bedrock-candidates.md` explains the reasons.

When `sources.jumpstart.warning` is set, the script left the documents of `sources.jumpstart.documents.skipped` public hub models unread after a failed or partial Search, and each of those records names the reason in `read_error`. The public hub Search calls `sagemaker:Search`, so the role must allow that action. Tell the user that the Hub document fields of those models (hosting, fine-tuning techniques, benchmarks) were not read and why. Then decide the way on: when you hold the user's constraints from the conversation, the use-case spec, or `overview.md` Step 3B, run the script again with them, so fewer models fall back (the limit counts the models that pass the filter). Otherwise ask the user to choose: add constraints and run again, or continue with the keyword fields marked unconfirmed. Ask only for the constraints you do not hold. A runtime without a shell command cap can pass `--describe-limit <count>` to read every document.

## Step 3: Present the Catalog

State the total raw record count and the count for each source, the sources named as the user reads
them (SageMaker and Bedrock, `overview.md` § *The catalog names the user reads*). Apply the exact-model grouping rule
in `overview.md` Step 3B. This page lists the catalog, not the shortlist: show each grouped model once
with the identifier of each hosting option it has, labeled with its catalog as below. The page has
no How you pay or cost column. Cost belongs to the shortlist, which shows each model in the table of
each hosting option it has, headed by how the user pays (Step 3B). The raw source records remain
unchanged for the later hosting decision, which the user makes at the Step 3B checkpoint.

Read the page from the file with `python3 model-selection/scripts/read_catalog.py "${TMPDIR:-/tmp}/model-selection-catalog.json" --table --offset <N>`, which prints the page as one table and the range it shows, then up to ten unique models in the script's own JSON, every record of a model side by side. The table holds the whole page even when the JSON after it stops early for length (`batch.returned`); before a detail or a pick of a model whose records it does not hold, read them with `--offset <its row minus 1> --limit 1`. The next page's `--offset` is this page's plus the rows it shows. Run the reader as its own command and let its JSON stand as the tool result: do not pipe it into `python -c`, `jq`, `head` or a loop, and do not read the file through a filter of your own. The batch the reader prints is the record that the reply and the run log quote, and a line you derive is not. Show one page of unique models in script order: the first page is the first ten unique models, not every model the file holds, and not a table of your own that drops the models without a hosting option you expect. Show the
page's rows under the reader's columns, in its order (#, Model, Provider, Modalities, Size, License,
SageMaker option, Fine-tunable on SageMaker, Bedrock option), each value as the reader gives it,
and its range line with them; `-` marks a value the records do not have. Do not rename, reorder,
add, or drop a column, or rewrite a value, except a SageMaker option's `-` license, which Step 2
replaces with the Hub document's. For each model, show its name and the identifiers and
verified fields for each available hosting option. Label each identifier with the catalog it comes
from, as the user reads the catalogs (SageMaker or Bedrock; `overview.md` § *The catalog names the
user reads*), so the reader can tell a `model_id` from an `invocation_id`. In a table, the label is
the header of the column that holds the identifier (`SageMaker option`, `Bedrock option`). A host
that renders its own catalog view labels the identifier its own way.
For a Bedrock option show the `invocation_id`; for a SageMaker option show the `model_id`, whether
SageMaker can fine-tune it (`fine_tunable`), and the EULA disclaimer of Step 3A in `overview.md`.
For every model, also show its provider, its modalities, its size, and its license, as the table does. A label that names what the option does
(`Fine-tune on SageMaker`) is not a catalog name. The user can ask for the two groups by what they can
do, and the label still names the catalog the identifier comes from.
In a text conversation the first page is 10 unique models; a host that renders its own catalog view
sets its own page size. Do not estimate a missing field.

When the user asks for the fine-tunable models and the hosted ones, keep the page as the list. Each model's `source` and `fine_tunable` fields decide its group. The option and Fine-tunable columns show each model's group; never divide the page into lists of your own.

If more models remain, state the displayed range and offer to show the next page or to narrow the
same file by hosting option, provider, or model name. Narrow it with the reader's `--source`,
`--provider`, or `--name`, which print the matching models' records unchanged and count them in
`batch.total`, on the same `--table` command; its range line says what the page is a page of. A size or modality requirement is a Step 1
`--constraint`, not a filter on this file. Reuse the first script output; do not run
`get_catalog.py` again to filter, sort, or show details.

When the user asks for detail on one model, surface the `card` of each available hosting option. For
JumpStart show the version, tasks, license, size, fine-tuning techniques, and context window. For
Bedrock show the route, modalities, and whether it streams. A field the record leaves `null` is said
to be missing ("the hub lists no size"), never filled from memory. Keep the script order unless the user asks for another
sort. Let the user filter and pick; the pick is theirs.

## Step 4: Record the Pick

A direct browse pick skips ranking and records only the selected candidate(s) as the `candidates` of the `decision` / `shortlisted` run-log entry that Step 3B in `overview.md` records. A pick by position in a group (`the first hosted one`, `the first one I could fine-tune`) is the first model of the page whose record of that source is not already a pick. Two picks are then two models. A model that stands in the two groups is the pick of the group named first, and the other group's pick is the next model of that other group. The group named first is the one the user named first in their words ("the ones I could fine-tune and the hosted ones" names the fine-tune group first), not the column the page put first. When the resolved pick is not the literal first row of the named group, name the two resolved models and the reason. The user can then correct the pick before the entry is written. The entry is the one of the plan step's name (else `select-base-model`, iteration 0), in its record shape, not the catalog record: `model_id` is the `invocation_id` for a Bedrock candidate (the id a `Converse` call and the evaluation template accept; a Bedrock candidate reachable only through an inference profile has a different `model_id` in the catalog) and the hub content name for a JumpStart candidate, with the `source`, `provider`, `region`, and `fine_tunable` of the record. It records no `excluded` entry, because no ranked pool was cut. Continue with Step 4a of `overview.md` for each selected JumpStart candidate, then hand the `candidates` to `model-evaluation`. A request to set the pick up as the baseline evaluation candidate, or to write its candidate settings to a file, is that hand-off, for a JumpStart or a Bedrock pick: fill the evaluation template's candidate block as Step 4b of `overview.md` says. The block needs no project; only the record below waits for one.

The writer appends to the run log of the project directory (`../directory-management/overview.md` § *Run Log*). That directory exists after the user confirms the project name and the agent does steps 4 and 5 of § *Project Setup*. Those steps create the SageMaker Project through `../projects/overview.md` unless the user declined it, then the local directory. When the user picks before a project exists, show the five values the writer will take (`model_id`, `source`, `provider`, `region`, `fine_tunable`) exactly as they will be written, as one record and not a paraphrase. In a text reply, that record is the JSON object the writer takes. In a host's own view, it is the five fields with those values. Then propose the project name as § *Project Setup* says. That section owns the name checkpoint, and does not propose the SageMaker Project again when the offer in `../../../SKILL.md` § Rules, *Offer a project before the first resource*, was already answered. Once the directory exists, with or without a SageMaker Project, run the writer with the pick as the first entry. A declined project stays declined for the rest of the conversation; until the directory exists, the pick stays in the conversation. Never write the record to a file in place of the entry. Until the writer returns the entry's `id`, state that the pick is not saved.

If the user asks for a recommendation, a frontier comparison, or a shortlist rather than directly picking from the catalog, return to Step 3B in `overview.md`. That path ranks the full pool, cuts the shortlist `rank_by_proximity.py` composes (its size is stated in `overview.md` Step 3B), records each omitted candidate and its reason in the `excluded` run-log entry, and then hands the shortlist to `model-evaluation`.
