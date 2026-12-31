# Select for Deployment

Select a base model to deploy by filtering the catalog against the user's `use_case_spec.md`.

> **First screen.** A user who chose to deploy a base model as-is sees the shortlist of
> `../overview.md` Step 3B first, with both routes, with its confirmation (Step 3B, *On the
> deploy-as-is path*: the models to evaluate, or the one model to deploy once the user declined
> evaluation).
> Steps 1 to 4 below are the list for a user whose reserved capacity Step 0 records. A user who
> asks to see every match gets the catalog of `references/unified-catalog.md` (`../overview.md`
> Routing Rule 3). A user who asks what is available for the use case asks for the shortlist, not
> this list.
> Steps 5A to 6
> resolve the hosting of a JumpStart pick from any of these lists. A Bedrock pick continues at
> `../../model-deployment/references/bedrock-hosted-model.md`.

## Prerequisites

- A `use_case_spec.md` file with a **Deployment Constraints** section, or the user's answers in the conversation
  when they declined the spec. Then map the constraints from the conversation; the Step 3B assumptions block
  states what was assumed.
- Public-Hub Search requires the boto3 and botocore versions enforced by `search_deployable_models.py`'s `MINIMUM_SDK_VERSION`. SageMaker PySDK v3 does not expose `Search(Resource="HubContent")`, so the public path intentionally uses the version-gated boto3 client. An older client triggers the visible List-and-filter fallback described in Step 3.

## Step 0: Reserved Capacity from Deployment

Do not ask about reserved capacity here. There is a `capacity_reservation` block for
the Step 4 filter in two cases; otherwise there is none:

- `model-deployment` sent the user back with one (the model they were deploying
  cannot run on the reserved instance type).
- The user explicitly asks to see only models that fit their reserved capacity (a
  training plan or an ML reservation). Before Step 1, resolve it with
  `model-deployment/references/reserved-capacity.md`, starting at Step 2, and record the
  block it returns.

Steps 1 to 4 run only with a block. When the reservation cannot be used and the user continues
selection without the filter (`model-deployment/references/reserved-capacity.md` Step 2), no block
is recorded, and selection continues at the shortlist of `../overview.md` Step 3B.

## Step 1: Discover Available Filter Values

Branch on the selected Hub.

### SageMakerPublicHub

Create one unique, short-lived catalog snapshot while discovering values:

```bash
python3 model-selection/scripts/get_deployable_models.py \
    SageMakerPublicHub --list-values --create-snapshot <region>
```

The command creates a unique private temporary file and returns four fields:

- `snapshot_file`: the file to reuse for preflight and Search.
- `available_values`: values observed in the compact `ListHubContents` keywords.
- `canonical_values`: every value allowed by the public-Hub producer's closed contracts.
- `canonical_rules`: how to handle language and provider, whose contracts are not closed lists.

`available_values` is an observation, not an allowlist: the Hub writes at most 50 keywords per model, so a value may be absent there while still present in the Search document. Record the exact `snapshot_file` value in conversation context; later commands MUST use that literal path.

The snapshot is a per-selection-session cache of compact, normalized `ListHubContents` summaries. It provides current keyword spellings, raw size values, `OriginalCreationTime`, local fallback data, and compatibility with models published before the canonical contracts. It does not contain credentials, model documents, or markdown. The canonical values and rules are static contract data returned alongside the snapshot, not inferred from it. Reuse the snapshot only while the Hub and region remain unchanged, and delete it as described under **Snapshot cleanup**.

### Private Hub

Run the existing discovery command without a snapshot:

```bash
python3 model-selection/scripts/get_deployable_models.py <hub-name> --list-values <region>
```

The private-Hub command returns only its observed values because private Hubs have no public producer contract and continue using local filtering. For the public Hub, the same observed object appears under `available_values`, alongside `canonical_values` and `canonical_rules`. An observed values object looks like:

```json
{
  "data_types": ["audio", "multimodal", "tabular", "text", "vision", ...],
  "input_modalities": ["audio", "image", "text", "time series", ...],
  "output_modalities": ["audio", "embeddings", "image", "text", "video", ...],
  "sizes": ["<=10b", "11b-70b", "71b-100b", ">100b", "unknown"],
  ...
}

```

## Step 2: Map Soft Constraints to Hard Filters

Read `use_case_spec.md` and extract the **Deployment Constraints** section. These are natural language preferences from the user.

> **ENFORCEMENT — read before mapping.** Apply these rules in order:
>
> 1. **Use ONLY the tables below.** Do not infer filter values from your own
>    knowledge of model sizes, modalities, or context lengths, and do not substitute
>    "close enough" values. The tables are the single source of truth, so the SAME
>    user words always produce the SAME filter set every run.
> 2. **Unmapped soft term → ASK; concrete public-Hub value → preflight.** If a
>    soft term is not listed below, ask the user rather than guessing. A concrete
>    value the user named (a license, language, provider, or modality) is not
>    rejected for being absent from `available_values`; the Step 2f preflight
>    resolves it through the producer contract and asks only when it cannot.
> 3. **Ambiguous term → ask before you map.** If a term is ambiguous ("qa" =
>    *question answering* or *quality assurance*) and neither the conversation nor the
>    Deployment Constraints of `use_case_spec.md` say what the model must read and
>    produce, ask that before you map it or write it into the spec, and offer the rows
>    of 2b as examples ("answer questions from text, read images, transcribe speech").
>    When one of them already says it, map from that and do not ask.
> 4. **"any" / "don't care" → no filter** for that field.
> 5. **Pass each value in a cell as its own argument** with the same key; the
>    filter OR-s values within a key, except `language` (Step 2e).
>
> 6. **A row is one filter, never a menu.** A row that maps to two values applies both
>    (`long context` is `context_window:32k-128k` and `context_window:>128k`). Never render a
>    table's rows as options to pick one value from: a size or context-window choice card drops
>    every model in the values not picked.
> 7. **Keep the user's answer as given.** A value the tables do not map ("multilingual") is a
>    clarifying question with the mapped options, or no filter with that said; never a value the
>    user did not give (one language in place of "multilingual").

### 2a. Size — hard ceiling only → exact `size` value

Pass a `size` filter only when the spec records a **Size ceiling** the user stated
(a parameter cap, or an instance the model must fit). A soft preference such as
"small", "cheap", or "fast" is not a filter: it is carried to Step 4 as a note
beside the list (the smallest model that does the job is the cheaper one), and
the **Optimization goal** of the spec is what Step 5A reads for the hosting
configuration. The spec's **Traffic** and **Latency limit** are not filters
either, so do not ask about them here: they size the per-hour cost estimate of
the shortlist (Step 3B of `../overview.md`, as `--units-per-month` and
`--max-ttft-seconds`). `get_deployable_models.py`
normalizes every model into one of five canonical size buckets (`<=10b` /
`11b-70b` / `71b-100b` / `>100b` / `unknown`). The four below are the selectable
values; `unknown` means the model's size could not be determined — it is excluded
by any size filter and has no soft-term mapping.

| If the stated ceiling is… | Use exactly |
|---|---|
| up to 10B parameters, fits one small GPU instance | `size:<=10b` |
| up to 70B parameters | `size:<=10b` `size:11b-70b` |
| up to 100B parameters | `size:<=10b` `size:11b-70b` `size:71b-100b` |
| no ceiling stated | no `size` filter |

### 2b. Use case — soft term → exact data type and modality value(s)

The hub's task tags are never a filter. They are inconsistent across models (a chat
model carries `text generation`, `generation-text`, or neither; a vision-language
model carries `image-text-to-text`), so a task filter drops models that fit. Map what
the model reads and writes instead, and pass every value of the matching row. The text
and code rows pair `data_type:text` and `data_type:multimodal` with `output_modality:text`.
A model passes with one of the two data types and the output modality. `data_type:text`
alone also matches the embedding models and the zero-shot rerankers, whose output
modality is `embeddings` or `classifications`, so the output modality drops them. A
text-classification model carries `output_modality:text`, so the pair keeps it. A
vision-language model that reads text and writes text (Gemma 3, Llama 4, Qwen3.6-27B,
Mistral Small 3.2) carries `data_type:multimodal` and no `data_type:text`. The second data
type keeps it as a text candidate. A vision model that reads an image alone carries
`data_type:vision`, so the row drops it. A text-generation model whose summary carries no
output-modality keyword (some of the public hub's older ones) drops out of the row. When the
row returns few or no models, tell the user that the models with no output-modality keyword
are left out, and offer the `name:` filter of 2e. A user who asks for one by name gets it
through that filter.

| If the user wants… | Use exactly |
|---|---|
| chatbot, assistant, customer support, summarize, classify text, translate, question answering over text, reasoning, math, step-by-step, agent (reads text, writes text) | `data_type:text` `data_type:multimodal` `output_modality:text` |
| code, coding, programming | `data_type:text` `data_type:multimodal` `output_modality:text` — then tell the user that code-focused models are not separately tagged; to find them, add a `name:` filter per code family the catalog names show (`codellama`, `coder`, `starcoder`, and `code-instruct` among them). The set changes as the hub does, so read the names and do not recite this list |
| vision, multimodal chat, read images or scanned pages and answer in text (describe charts, extract fields, OCR, visual question answering) | `input_modality:image` `output_modality:text` |
| generate images from a text prompt | `input_modality:text` `output_modality:image` |
| transcribe speech, speech to text, call recordings | `input_modality:audio` `output_modality:text` |
| text to speech, read text aloud | `input_modality:text` `output_modality:audio` |
| embeddings, semantic search, similarity, retrieval over text | `data_type:text` `output_modality:embeddings` |
| generate video | `output_modality:video` |
| forecast a time series | `input_modality:time series` |
| classify or predict from tabular rows | `data_type:tabular` |

### 2c. Context window — soft term → exact `context_window` value(s)

| If the user says… | Use exactly |
|---|---|
| short, small context | `context_window:<4k` `context_window:4k-8k` |
| medium context | `context_window:8k-32k` |
| long, long documents, long context | `context_window:32k-128k` `context_window:>128k` |
| very long, largest context | `context_window:>128k` |

> `context_window` uses the public-Hub canonical buckets exactly: `<4k` /
> `4k-8k` / `8k-32k` / `32k-128k` / `>128k`. A canonical bucket does not
> need to appear in `available_values`; the preflight can resolve it directly.
> A value outside these buckets, such as `16k`, is not canonical. Do not silently
> substitute a bucket; run preflight and ask the user to choose from the returned
> canonical options.
> A private hub has no preflight. For a private hub, use a value of the
> `context_windows` list that Step 1 returned: a bucket that the hub does not
> hold gives an empty result.

### 2d. Other fields — exact mappings

| Field | If the user says… | Use exactly |
|---|---|---|
| Data type | text | `data_type:text` |
| | image, vision | `data_type:vision` |
| | audio, speech | `data_type:audio` |
| | multimodal | `data_type:multimodal` |
| | tabular | `data_type:tabular` |
| | biology, protein, protein structure | `data_type:biology` |
| Model type | open source, open weights | `model_type:open_weights` |
| | proprietary, closed | `model_type:proprietary` |
| Access | no EULA, no subscription, open access | `model_access:open` |
| | EULA, gated | `model_access:gated` |
| | subscription, marketplace | `model_access:subscription` |
| Fine-tuning technique | supervised fine-tuning, SFT | `customization_technique:sft` |
| | direct preference optimization, DPO | `customization_technique:dpo` |
| | verifiable rewards, RLVR | `customization_technique:rlvr` |
| | AI feedback, RLAIF | `customization_technique:rlaif` |
| Deployment target | Bedrock | `bedrock:true` |
| | SageMaker, either, unspecified | *(no filter)* |

DPO can filter the catalog, but its data-preparation workflow is not validated; follow the
`finetuning-technique/overview.md` **Out of Scope** guidance after selection.

### 2e. Concrete fields — user names the value directly

For **license, language, provider, model name**, and a modality the user names
directly, the user names a concrete value rather than a soft category.

For the public Hub:

1. Check `available_values` first. A match preserves every current keyword spelling, including legacy aliases from models published before the canonical contracts; for example, `license:apache` searches `Metadata.License` for both `Apache 2.0` and `Apache-2.0`.
2. If license, language, provider, or modality is absent, do **not** reject it. Keep the customer's value and run the Step 2f preflight. Closed fields resolve against `canonical_values`; language and provider follow `canonical_rules`.
3. Model name is the exception: it has no producer contract. It must match an observed model name; otherwise ask the user.

The preflight resolves case and known aliases. For example, `license:apache 2.0` becomes `Metadata.License = Apache-2.0`, and `language:somali` becomes `Metadata.Languages = Somali` even when neither value has a keyword. Provider is open text and is searched in the producer casings supported by the adapter.

A short language token can be both a code and a language name. For example, `so` can mean the ISO code for Somali or the language named So. Do not choose one. Let preflight return both interpretations, then ask: "Did you mean Somali, or So (Democratic Republic of Congo)?" ⏸ Wait for the answer. Do not run fuzzy Search over structured metadata.

For a private Hub, keep the existing rule: concrete values must appear in its Step 1 observed values because private selection has no public producer contract or metadata Search fallback.

**Several languages.** The agent determines from the user's words whether the model
must handle every language or any one of them, and filters accordingly:

- **All of them** ("Spanish, German and Japanese", "must support all three"): one filter
  per language, `language:spanish language:german language:japanese`. A model must list
  every one.
- **Any of them** ("Spanish or German", "either"): one filter with the alternatives joined
  by `/`, `language:spanish/german`. A model must list at least one.

The two forms combine: "Spanish, plus German or French" is
`language:spanish language:german/french`.

Every model is treated as supporting English, because model cards often leave English
out of their language list. A `language:` filter that includes the value `english` is
always met, so `language:english` filters nothing, and
`language:english language:spanish` checks Spanish only. Keep English in the filter
when the user named it, so the applied filters still show what they asked for. Do not
tell the user that a model was checked for English.

With no "and" or "or" in the user's list, the agent requires all of them and says so in
the `language` line of the Step 3B assumptions block (`../overview.md`), or in the
resolved-mapping confirmation below, before filtering, so the user can change it to any.

Before that confirmation, check each non-English language against the Step 1
`--list-values` output. A missing language filters out every model without an error, so
name it and ask the user whether to drop it or to make the list any of them.

The filter keys you pass are the same for every field. Internally the adapter
sends `data_type`, `input_modality`, `output_modality`, `model_type`,
`customization_technique`, `bedrock`, `customization`, `license`, `provider`, `size`,
`context_window`, and `language` as exact `Metadata.*` filters over the model document. License
and provider also include exact `HubContentSearchKeywords` alternatives that
protect existing matches from new producer casing. The
`name` filter uses `HubContentName`. A `size`,
`context_window`, `language`, or `license` filter can return a few models the
private-Hub path would not: the Hub writes at most 50 keywords per model, and a
model with many languages can run out of slots before its remaining metadata is
written. The document still carries every value, so Search finds the model and
the script fills in `size_raw`, `context_window`, `license`, and the missing
`languages` from the document. Present those models exactly like the others. A
contract-resolved language is requestable even if no model kept it as a
keyword; Search, not the keyword snapshot, determines whether a model carries
it.

### 2f. Preflight public-Hub values

After assembling the complete public-Hub filter list, resolve it without calling Search:

```bash
python3 model-selection/scripts/search_deployable_models.py \
    SageMakerPublicHub --snapshot-file <recorded-snapshot-path> \
    --resolve-only <filter1> <filter2> ...
```

Preflight reads the recorded snapshot and does not call AWS, so it does not need a region argument.

Handle the result as follows:

- **Exit 0:** The filters are deterministic. Record every `resolution_notes` entry; it names a value absent from the keyword snapshot and the exact document value that Search will use.
- **Unknown or ambiguous value:** The error says `Ask the user` and includes either canonical choices or language interpretations. Present those choices in one concise question and ⏸ wait. Do not substitute a value, omit the constraint, or call Search. After the user answers, replace the value and rerun this preflight.
- **Any other error:** Report it and stop. Do not bypass preflight.

This is the only value-validity gate for public-Hub Search. `available_values`
is consulted first for compatibility, but absence there does not reject a
contract-resolvable value.

**General rules:**

- If the user said "any" or "don't care" for a field, do not create a filter for it.
- When the tables above do not map a soft term, or the term is ambiguous (like "qa"), ASK a clarifying question. List the mapped options that apply, so that the user can choose (for a use case: what the model reads and writes, the rows of 2b). Do not guess.
- For a concrete public-Hub value, let preflight determine whether it is canonical, unknown, or ambiguous. Do not reject it merely because it is absent from `available_values`, and do not use a fuzzy metadata query.

After preflight succeeds, present the resolved mapping to the user for confirmation. If `resolution_notes` is non-empty, explain each contract-resolved value in the mapping:

> "Based on your preferences, I'll filter with these criteria: [list each mapping, including any canonical value resolved by preflight]. Does this look right?"

⏸ Wait for user confirmation. If they disagree, adjust only to a table value, an observed value, or a value the preflight resolves successfully; then rerun preflight before asking for confirmation again.

## Step 3: Retrieve and Filter Candidates

Branch on the selected Hub after the user confirms the complete filter mapping.

### SageMakerPublicHub: Search

Run Search with the literal snapshot path recorded in Step 1:

```bash
python3 model-selection/scripts/search_deployable_models.py \
    SageMakerPublicHub --region <region> \
    --snapshot-file <recorded-snapshot-path> \
    <filter1> <filter2> ...
```

The adapter uses Search for candidate membership, restores each result's cached `OriginalCreationTime`, and applies the existing deterministic order. It never substitutes Search `CreationTime`, because that timestamp belongs to the indexed version and can move when a new version becomes `latestSupported`.

Inspect these output fields before presenting candidates:

- `retrieval_backend: "search"` means Search returned the candidate set.
- `retrieval_backend: "list_fallback"` means an explicit SDK, permission, service, transport, or Search-response failure caused the adapter to apply the complete confirmed filter set to the cached List catalog. The adapter performs this fallback internally from the existing snapshot. Do not call `get_deployable_models.py` or `filter_deployable_models.py` after a Search failure, and do not make another List request. Tell the user: "SageMaker Search was unavailable, so I used the existing complete Hub catalog filtering path for this selection."
- A successful Search with `matched: 0` is a real empty result and does not invoke fallback.
- Present every entry in `warnings`. In particular, if a Search result lacks cached `OriginalCreationTime`, explain that it was placed after dated models and ordered by name.

Never merge Search and List results. One invocation uses either the Search result or the complete local fallback.

### Private Hub: existing local filtering

Run the unchanged List-and-filter path:

```bash
python3 model-selection/scripts/get_deployable_models.py \
    <hub-name> <region> > /tmp/deployable_models.json

python3 model-selection/scripts/filter_deployable_models.py \
    /tmp/deployable_models.json <filter1> <filter2> ...
```

For either Hub, report:

> "Based on your constraints, I applied these filters: [list each]. This narrowed [total_models] models down to [matched] candidates."

## Step 4: Handle Results

This list is the reserved-capacity list of Step 0. The first screen of the deploy path is the
shortlist of `../overview.md` Step 3B.

### If results are non-empty (≤20 models)

**First, apply the capacity-reservation post-filter.** Now that the list is narrowed to ≤20,
apply the reserved-instance-type filter of Step 0's `capacity_reservation`, defined in
`references/capacity-reservations.md` (the model's inference / hosting instance types). Do not restate the extraction or matching logic here — follow the
reference, including its zero-match handling (offer to search all models keeping
the reservation). Note the fitting reserved type(s) alongside each kept model, and
for each record whether the fit is **confirmed** (the model lists the reserved
instance at its exact size) or **unconfirmed** (family-only match) — the same
confirmed/unconfirmed note the >20 branch records, so Step 5A's capacity bias and
the Step 2 presentation rule receive the classification regardless of which branch
selected the model.

The candidate script returns models in a fixed, deterministic order: **newest
first** (by original creation date, descending), with model name (A→Z) breaking
ties and any models lacking a creation date placed last (also A→Z). **Present
the models in exactly the order the script returned them — do NOT re-sort,
re-group, or reorder by size, name, license, or relevance.** This guarantees the
same constraints always produce the same ordered list. The one exception is a
recorded `capacity_reservation`: show confirmed fits before unconfirmed ones
(`references/capacity-reservations.md`), keeping script order within each tier.

Present all matching models. The `license` and `model_access` fields come from each model's Hub keywords. There is no static license table. Each model is one entry, in script order, and each entry surfaces the model name, its size, its license, its `model_access`, and whether a Bedrock route exists for it. The size is the model's `size_raw` field (the parameter count, for example `7b`), which says more than the normalized `size` bucket. Fall back to `size` only if `size_raw` is absent. Omit fields that are unknown rather than showing blanks. **Display every matching model — completeness is required.**

Show `model_access` as `open`, `gated (EULA acceptance necessary)`, `subscription`, or `unknown`. The list value
comes from the `@model-access` search keyword, and `unknown` means the summary has no such keyword.
The Step 5A document read replaces the list value with `open`, `gated`, or `subscription` from the
Hub document (the `overview.md` Step 4a rule). Thus the Step 6 hand-off
and the deploy template never see `unknown`. A SageMaker Marketplace subscription is necessary for a
`subscription` model, and this reference has no validated deployment workflow for it. If the user
selects one, say so, show the `model_subscription_link` from Step 5A, and offer best-effort guidance
instead of the Step 5 to Step 6 path.

Ask the user to select:

> "Which model would you like to deploy?"

⏸ Wait for user selection. Once the user selects a model, **proceed immediately to Step 5** (do not confirm or hand off yet). On a plan that keeps its evaluation steps the pick is a shortlist of one and is evaluated before Step 5A (`../overview.md` Step 3B, *On the deploy-as-is path*).

### If results are non-empty but large (>20 models)

Do not show an unfiltered list. Walk the matched models newest-first and apply the
reserved-instance-type filter (`references/capacity-reservations.md`) with its confirmed-first walk bound and honest-count
reporting, recording for each kept model the reserved type(s) it matched and
whether the fit is **confirmed** (exact-size) or **unconfirmed** (family-only) —
the same note the ≤20 branch makes, so Step 5A can bias toward a reserved type.
Show only fitting models (a model that does not fit is never shown). Do not
restate the walk bound here: the scan cap, the confirmed-first ordering, and the
"never a fixed 20" reporting all live in that Step 2 and must not be re-specified,
so they cannot drift from it. If **zero** fit, use its zero-match handling (tell
the user plainly, quoting the reserved types, and offer to search all models while
keeping the reservation noted for deployment).

Once the fitting list is produced (one or more models fit), **present and select
it exactly as the ≤20 branch above does** — surface that branch's fields for each
entry (the name, the size, the license, the `model_access`, the Bedrock route), in
script order, every fitting model shown, ask **"Which model would you like to deploy?"**, wait
for the user's choice, and then **proceed immediately to Step 5**. The filtering
only narrowed the set; presentation, selection, and the Step 5 hand-off are the
same single path for both branches.

### If results are empty

Re-run the active Hub's candidate command with one constraint removed at a time to identify which filter is most restrictive. For `SageMakerPublicHub`, reuse the same snapshot and rerun `search_deployable_models.py`; for a private Hub, rerun `filter_deployable_models.py`.

Do not treat a successful zero-result Search as an availability failure and do not switch to List merely because the result is empty. Report:

> "No models matched all your constraints. The most restrictive filter was [field]: [value], which eliminated [N] candidates. Would you like to relax this constraint?"

If the user agrees, adjust the filter and re-run from Step 3. If they want to change their use case spec, activate the `use-case-specification` skill, then re-run from Step 1.

### Snapshot cleanup

For `SageMakerPublicHub`, keep the snapshot while the user may refine filters or ask to see more. When the user selects a model, cancels selection, changes Hub or region, or the workflow ends with an unrecoverable error, delete only the exact temporary file created in Step 1:

```bash
rm -f -- "<recorded-snapshot-path>"
```

If the Hub or region changes, delete the old snapshot and create a new one before filtering. The snapshot is selection-session state, not a shared or long-lived cache.

## Step 5A: Select Instance Type

Once the user selects a model, read its live Hub document with the `get_model_details.py` command
in `overview.md` Step 4a. `<hub-name>` is the hub of `../overview.md` Step 2 (the same
`<hub-name>` passed to `get_deployable_models.py`, or a catalog record's `card.hub_name`),
`<selected-model-id>` is the selected model's `name` from the Step 4 list (its `HubContentName`),
or the `model_id` of the JumpStart record of a shortlist or catalog pick, and `<region>` is the
region from overview.md Step 1. Step 4a is the one home of that command and of its error handling: when the script exits
with an error, STOP as Step 4a says, and do not select an instance from memory.

The script prints one JSON object. The object has `model_id`, `hub_content_name`, `hub_content_type`,
`model_version`, `model_access`, `model_subscription_link`, `license`, `source_url`, `eula_url`, `task`,
`input_modalities`, `output_modalities`, `default_instance_type`, `supported_instance_types`, `inference_configs`,
`recommendation_job_instance_types`, `config_rankings`,
`example_payload`, and `async_inference_recommended`. Deployment reads `async_inference_recommended`
for the endpoint mode (`model-deployment/references/async-inference.md`). A
component of an inference config merges into the base fields key by key, the way the SageMaker SDK
resolves a config, so a config's `example_payload` can come from the base document. Keep the whole
output for Step 5B, Step 6, and overview.md Step 4a.

Read the model's endpoint config with `python3 model-selection/scripts/get_endpoint_config.py --project-dir <project-dir> --model <model-id> --region <region> --model-version <version>`, the version Step 4a read (`overview.md` Step 3B, *The endpoint config*). When it prints one, take its `inference_config_name` and `instance_type` as the default pick of the steps below, and say that model selection, prompt optimization or an earlier deployment chose them. Every other check of this step still applies.

An `evaluation-hosting-fallback` handoff carries the exact version from the failed job's
hub-content Model ARN and only the `ml.*` instance types that its AI recommendation job explicitly
named as failed. Run Step 4a's versioned `get_model_details.py` form; if the ARN has no version or
that version is no longer available, return to `model-evaluation/references/hosting-fallback.md`
and do not deploy a different version. Apply the endpoint-usage quota rule in
`model-deployment/references/deploy-oss-sagemaker.md` Step 2 to each candidate type, including its
handling for a missing applied quota and a denied quota read. Remove the failed types from the recommendations and
`fallback_instance_types`; do not infer another failed type. Ignore a recorded endpoint config when
its instance type failed. For this handoff only, the untried-type rule overrides the
default-instance rule below. On the labeled-configs path, keep configurations that match the
workload, have an untried supported type, and publish an `example_payload.body` object with
`messages`; then apply the normal pricing rule to those types and recommend the lowest-priced
result. On the no-labeled-configs path, require the top-level `example_payload.body` to contain
`messages`, keep the untried entries of `supported_instance_types`, price all of them, and recommend
the lowest-priced type. If neither path has an untried compatible type, return to
`model-evaluation/references/hosting-fallback.md` and use its wait or quota path.

If the user
names an instance type or family the model does not publish, keep your recommendation as the confirmed
type and tell them the named one is checked at deployment.

If `model_access` is `subscription`, stop here: this reference has no validated deployment workflow
for a SageMaker Marketplace model. Show the `model_subscription_link` and offer best-effort guidance.

Decide whether the Hub document has a hosting path. A hosting path exists when any of these holds:
`default_instance_type` is set, `supported_instance_types` is non-empty, or an entry of
`inference_configs` has its own `default_instance_type` or a non-empty `supported_instance_types`.
The script returns the three independently, so a `null` top-level `default_instance_type` can
coexist with a labeled config or a supported instance list. Only when none holds, stop here: the
Hub document has no hosting instance for the base model, so this reference has no validated base
deployment for it. Offer the customization path instead.

Determine the instance type from the script output:

> **Capacity-reservation bias (when a `capacity_reservation` is recorded, not
> `none`).** Match the instance type to the reservation instead of an unreserved
> on-demand type. So when a `capacity_reservation` is recorded,
> **bias the recommendation toward the instance type** the model fits
> from `capacity_reservation.instance_types` (the fitting types Step 4 noted
> alongside the model, confirmed first):
>
> - Prefer a reserved-fitting type; among several reserved-fitting types, pick the
>   cheapest of *those* (do not pick a cheaper unreserved type over a reserved one).
> - Only if **no** reserved-fitting type is actually deployable for this model, fall
>   back to the normal cheapest recommendation and warn plainly that the chosen
>   instance will **not use the reservation**.
>
> `model-deployment` deploys onto the reservation itself (see
> `references/capacity-reservations.md` § Hand-off).
>
> This bias applies to **both** Step 5A branches below.

**AI Recommendation Job question (necessary — do not skip; both Step 5A branches below).** In the same
confirmation, ask one yes-or-no question: run an AI Recommendation Job before deploying? The job benchmarks the
model on up to three of its instance types for a text workload like the user's and recommends one. Say that it
takes longer than deploying now, and that its cost and time are shown for approval before it runs
(`model-deployment/references/optimization/recommendation-workflow.md` Step 4). Ask it whenever all of these hold:

- `hub_name` is `SageMakerPublicHub`, `model_access` is `open`, the `capacity_reservation` is `none`, and no
  reservation block is recorded in this conversation.
- The script's `input_modalities` and `output_modalities` both include `text`, the use case is not the vision row
  of Step 2b, and § Applies to of `model-deployment/references/optimization/recommendation-workflow.md` covers the
  model and region.
- The script's `recommendation_job_instance_types` holds the recommended type and at least one other type of the
  recommended config's `supported_instance_types` (the top-level list when the model has no labeled configs).
  When it is `null`, the SDK predates the job: read the accepted types from the `--compute-spec` `InstanceTypes`
  enum of `aws sagemaker create-ai-recommendation-job help`.

Do not ask when the user already declined, picked or asked for one for this model earlier in this conversation (an
ask is an optimization cue of `model-deployment/overview.md` Step 0), when the Another model route of
`model-deployment/references/capacity-error.md` sent the user here, or when an
`evaluation-hosting-fallback` handoff is selecting direct hosting after an AI recommendation job failed.
When the user says yes, hand off as Step 6 says; deployment runs the job first
(`model-deployment/overview.md` Step 0B).

### If `inference_configs` is non-empty (labeled configs):

The model has pre-configured hosting profiles optimized for different use cases. Each config name follows the pattern `<use-case>_<optimization>`, e.g.:

- `generate_best_price_performance` — balanced cost/speed for text generation
- `summarize_lowest_latency` — fastest for summarization tasks
- `interact_lowest_cost` — cheapest for interactive/chatbot use
- `max_context_best_price_performance` — best value for long-context inputs

Each config includes `benchmark_metrics` with latency and throughput per instance type, and
`config_rankings` lists the configs in the Hub's default preference order.

**Recommend a config** based on the user's use case from `use_case_spec.md`:

1. Match the config's workload, the start of its name (`generate`, `summarize`, `interact`, `max_context`, `modify`, as the cost rule in Step 3B of `overview.md` describes them), to the user's task.
2. Default to `best_price_performance` optimization unless the user expressed a preference for speed (`lowest_latency`) or cost (`lowest_cost`).
3. Use the matched config's `default_instance_type` as the instance type. If the user names another
   instance, it must appear in that config's `supported_instance_types`. **When a `capacity_reservation`
   is recorded (not `none`), apply the capacity-reservation bias above:** among the configs matching the
   use-case prefix, prefer a config that can run on a reserved type: first one whose `default_instance_type`
   is a confirmed reserved type, otherwise one whose `benchmark_metrics` lists a reserved instance type, and
   **override the instance type to that reserved type** (not the config's default) so the instance type
   matches the reservation. A model that passed the Step 4 filter through a `benchmark_metrics` reserved type
   has a usable reserved instance here. Only if no matching config can run on any reserved type, fall back to
   the `best_price_performance` default and warn plainly that the chosen instance will **not use the
   reservation**.
4. Price the instance type from item 3 and the other instance types the matched config's `benchmark_metrics` lists, in one run of the SageMaker endpoint part of `pricing/references/inference-pricing.md` for the deployment region. When it reports `not_priced_in_region` for the item 3 type, recommend instead the lowest-priced of the config's other benchmarked types that its `supported_instance_types` lists, so the config deploys on it, unless the capacity-reservation bias chose the item 3 type, and say which type had no price. When none of them is priced, keep the item 3 type and say that no published price was found for it in this region.
5. Recommend the matched configuration and confirm. Surface the use case it matches, the config name, the instance type and its hourly price, and the latency and throughput of its `benchmark_metrics` for that type. Surface the count of the other configurations. Ask the user to keep the recommendation or see the others.

⏸ Wait for user confirmation or selection.

### If `inference_configs` is empty (no labeled configs):

The model has basic hosting info only. Recommend `default_instance_type`, the Hub's regional
default for this model, and confirm it with the user (⏸ below). The alternatives are the other
entries of `supported_instance_types`. The two values come from the Hub document for the selected
region, so a model can default to a different instance in another region. When
`default_instance_type` is `null`, the Hub names no default for this region: recommend the first
entry of `supported_instance_types`, say so, and confirm it with the user the same way.

If the user asks for the cheapest option, price every entry of `supported_instance_types` in one run
of the SageMaker endpoint part of `pricing/references/inference-pricing.md` for the deployment region,
and order them by hourly `rate`; a type it reports `not_priced_in_region` for is dropped, as Step 4c of
`model-deployment/overview.md` drops it. When the price cannot be read, say so and order the types
by GPU count, fewest first, then by instance generation, oldest first (the generation is the digit
of the instance family, `g4dn` before `g5` before `g6`, and the same digit across families goes in
alphabetical order of the family, `g5` before `p5`), with a note that the price was not read. Read
the GPU count with `aws ec2 describe-instance-types --instance-types <type without the ml. prefix> --query "InstanceTypes[0].GpuInfo.Gpus[0].Count"`,
as Step 4c of `model-deployment/overview.md` reads it. This is the one home of the fallback order.
Do not rank from memory alone. An instance outside `supported_instance_types` is not a
validated choice for this model. When a `capacity_reservation` is recorded, the capacity-reservation
bias above wins: prefer a
reserved-fitting type (the cheapest among those), and fall back to the cheapest unreserved instance only when
no reserved-fitting type is deployable, with a plain warning that it will **not use the reservation**.

Recommend the default and confirm. Surface the region and the recommended type (`default_instance_type`, or the first entry of `supported_instance_types` when the default is `null`, and say which) with its hourly price, read with the SageMaker endpoint part of `pricing/references/inference-pricing.md`. Surface the other entries of `supported_instance_types` as the alternatives. Ask the user to keep the recommended type or pick one of the alternatives.

⏸ Wait for user confirmation.

---

## Step 5B: Resolve Hosting Configuration

> ⚠️ Do NOT proceed to Step 6 until you have completed this step. The user confirming an instance type does NOT mean the step is done.

Now that the instance type is confirmed, resolve the hosting configuration:

1. On the labeled-configs path, confirm the instance appears in the confirmed config's
   `supported_instance_types` from the Step 5A output.
2. On the no-labeled-configs path, confirm the instance appears in the top-level
   `supported_instance_types`.
3. If the instance appears in neither list, go back to Step 5A and pick a supported instance. The
   SDK resolves the serving container and environment for a supported instance from the Hub document
   at deployment time.

---

## Step 6: Hand Off

Emit a deployment config with exactly these ten flat fields, copied from the Step 5A output and the
user's confirmations, plus the `capacity_reservation` block:

- [ ] `model_id` — the public hub model ID (`model_id` in the Step 5A output).
- [ ] `hub_name` — the hub selected in overview.md Step 2 (`SageMakerPublicHub` by default, or the
      private Hub's name). Deployment resolves the model's artifacts from this Hub.
- [ ] `hub_content_name` — the model's name in that hub (`hub_content_name` in the Step 5A output).
      It equals `model_id` in the public hub and can differ in a private hub.
- [ ] `model_version` — the resolved `model_version` from the Step 5A output, never `null`, so the
      deployment pins and records the exact Hub version.
- [ ] `instance_type` — the user-confirmed instance type. Picking the AI Recommendation Job confirms the type Step 5A recommended, which the job can replace.
- [ ] `inference_config_name` — the config name the user **confirmed** in Step 5A (the one you
      recommended, or a different one they chose), e.g. `generate_best_price_performance`, so
      deployment deploys THAT config instead of the SDK's top-ranked default. This is required
      whenever the model has labeled `inference_configs`: because the instance type was derived from
      this config, omitting the name lets deployment pick a different (top-ranked) config for which
      the chosen instance may be unsupported. If the user switched to a different config, make sure
      the `instance_type` you hand off is that config's `default_instance_type` (re-derive
      it), so the pair stays consistent. Set it to `null` ONLY on the Step 5A "no labeled configs"
      path. **Exception when a `capacity_reservation` is active:** Step 5A's capacity bias may
      have overridden `instance_type` to a reserved type drawn from the config's `benchmark_metrics`
      rather than its `default_instance_type` — in that case hand off the reserved
      `instance_type` as chosen and **do NOT re-derive back to the** config default, since the whole
      point was to match the reservation's instance type. The handed-off `instance_type` is still one the config
      actually supports (it came from that config's `benchmark_metrics`), **never an instance the config does not list**.
- [ ] `model_access` — `open` or `gated` from the Step 5A output (a `subscription` model stopped in
      Step 5A). Deployment uses it for the license gate and the `accept_eula` flag.
- [ ] `license` — the `license` from the Step 5A output, or `null` when the Hub document has none.
- [ ] `example_payload` — the `example_payload` object (`content_type`, `body`, and `custom_attributes`
      when the Hub request has one) from the Step 5A
      output, or `null` when the Hub document has none. On the labeled-configs path hand off the
      confirmed config's own `example_payload`, and hand off `null` when that config has none: the
      top-level value can come from the top-ranked config, whose container can expect the other
      request shape. Deployment sends this request first, so the request shape (`inputs` or
      `messages`) matches the serving container, and a `null` stops deployment before the build.
- [ ] `fallback_instance_types` — candidate fallbacks: the confirmed config's other supported
      instance types (labeled configs: that config's `supported_instance_types` in the Step 5A output
      minus the chosen type; no labeled configs: the other entries of the top-level
      `supported_instance_types`), also minus the explicitly failed types of an
      `evaluation-hosting-fallback` handoff, as concrete `ml.<family>.<size>` types only (family keys such as
      `g5` are skipped), unordered, possibly empty. Step 4c of `model-deployment/overview.md` ranks,
      prices, and presents them.

The SDK resolves the serving container and environment from `inference_config_name`, so Step 5B
stays a validation step (confirm a hosting config exists for the chosen instance) and its output is
not part of the hand-off. Do not emit the role ARN, region, or endpoint/model naming either — those
are set at deployment time, not here.

- [ ] `capacity_reservation` — the **entire** block from Step 0
      (or `none`), carried forward verbatim per
      `references/capacity-reservations.md` § Hand-off, which owns the
      carry-the-whole-block rule; its § Input lists the block's fields (never re-enumerate
      or hand-pick them). Selection does not validate or
      consume the reservation.

If any of the ten fields or the `capacity_reservation` block is missing, go back and resolve it before you continue.

Return to Step 4 of the main `overview.md` (Confirm Selection) with these outputs.
