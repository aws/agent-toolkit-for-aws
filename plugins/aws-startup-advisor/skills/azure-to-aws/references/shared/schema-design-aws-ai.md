# Schema — aws-design-ai.json

> **Why this file exists.** `aws-design.json` had no schema once and a capability run
> reverse-engineered its shape from postconditions, inventing key names the golden did not
> share (§13.3a). The AI design artifact is the same risk one layer over: `design-ai.md`
> produces it, `estimate-ai.md` and `generate-artifacts-ai.md` consume it, and a prose-only
> contract drifts between the three by construction. This file is the single written contract
> for `aws-design-ai.json`. It is the AI analogue of `schema-design-aws.md`, and it is
> deliberately kept parallel to gcp-to-aws's `aws-design-ai.json` shape so the estimate and
> generate ports stay straight (§19.10).

`aws-design-ai.json` is written by `phases/design/design-ai.md` **only when
`ai-workload-profile.json` exists**. It is a SEPARATE artifact from `aws-design.json`
(§19.10): the infra assembler still solely owns `aws-design.json`; the AI fragment owns this
file. When there is no AI workload, this file is not produced and nothing downstream looks
for it.

## Shape

```jsonc
{
  "phase": "design",
  "focus": "ai",
  "timestamp": "<ISO 8601>",
  "source_profile": "ai-workload-profile.json",
  "metadata": {
    "ai_source": "azure_openai", // MUST equal summary.ai_source from the profile
    "bedrock_models_selected": [], // aws_model_id strings chosen (Bedrock targets only)
    "regional_validation": "checked" // checked | fallback_static  (see § regional_validation)
  },
  "design_blocks": [], // one per workloads[] entry — see § design_blocks
  "ai_architecture": { // see § ai_architecture
    "honest_assessment": "strong_migrate",
    "honest_assessment_reason": null,
    "tiered_strategy": null,
    "bedrock_models": [],
    "capability_mapping": {},
    "code_migration": {},
    "infrastructure": [],
    "services_to_migrate": [],
    "quota_risk": "low", // low | medium | high — monthly table, then the observed on-demand peak. Optional on older designs that recorded risk only on bedrock_models[]
    "quota_risk_basis": "monthly_volume" // monthly_volume | observed_on_demand_peak — optional; present when Design applied the observed-peak rule
  },
  "regional_warnings": [], // ALWAYS present, [] when clean — see § regional_warnings
  "multi_model_warnings": [], // ALWAYS present, [] when single model — see § multi_model_warnings
  "agentic_design": null, // present ONLY when agentic_profile.is_agentic — see § agentic_design
  "halt": {} // present ONLY when the AI design is failing its gate
}
```

**Accounting invariant.** Every entry in the profile's `workloads[]` (or `models[]` when
`workloads[]` is empty) appears in exactly one `design_blocks[]` row, in input order.

## design_blocks[]

One row per confirmed workload. This is the per-workload target decision.

```jsonc
{
  "workload_id": "wl_3a1f2c", // from the profile's workloads[]; preserve verbatim
  "model_id": "gpt-4o", // the source model / SDK method the workload used
  "target_bedrock_model": "anthropic.claude-sonnet-4-5-v1:0", // XOR target_aws_service — see below
  "target_aws_service": null, // XOR target_bedrock_model — see below
  "capability": "text_generation", // the workload's capability (see § capability vocabulary)
  "capability_confidence": "high", // high | medium | low
  "rationale": "<one or two sentences a customer can read>",
  "confidence_warning": null // non-null string when capability_confidence == "low"
}
```

- **`target_bedrock_model` XOR `target_aws_service` — exactly one is non-null per row.**
  Bedrock-model capabilities (`text_generation`, `structured_output`, `image_generation`,
  `embedding`, `speech_to_text`, `text_to_speech`, `unknown`) set `target_bedrock_model` and
  leave `target_aws_service` null. The three traditional-AI capabilities
  (`document_extraction`, `image_analysis`, `speech_transcription`) set `target_aws_service`
  (one of `"textract"`, `"rekognition"`, `"transcribe"`, `"comprehend"`, `"translate"`,
  `"polly"`, `"sagemaker"`) and leave `target_bedrock_model` null. This is the same rule gcp
  enforces; it exists because those three are AWS AI services, not Bedrock model swaps.
- **`confidence_warning`** is a non-null string (naming the workload and that manual review is
  required) when `capability_confidence == "low"`; null for `high`/`medium`.
- **Input order preserved:** `design_blocks[]` order matches the profile's `workloads[]` order.

## capability vocabulary

Bedrock-model capabilities: `text_generation`, `structured_output`, `image_generation`,
`embedding`, `speech_to_text`, `text_to_speech`, `unknown`.
Traditional-AI capabilities (AWS AI service, not Bedrock): `document_extraction`,
`image_analysis`, `speech_transcription`.

## ai_architecture

- **`honest_assessment`** — `strong_migrate | moderate_migrate | weak_migrate |
  recommend_stay | not_applicable`. Overall value = the weakest across all Bedrock models.
  `not_applicable` is a PER-WORKLOAD value for the three traditional-AI capabilities only —
  never the overall assessment (they are feature swaps, not a cost-driven model decision).
- **`honest_assessment_reason`** — REQUIRED (non-null) when `honest_assessment ==
  "recommend_stay"`; names the specific non-cost blocker (fixed region with no suitable model,
  a Realtime/streaming dependency, an Assistants-style feature with no Bedrock equivalent, or a
  confirmed unsupported API surface). Null otherwise. Cost parity alone is never sufficient to
  recommend staying when the source models are on Bedrock.
- **`tiered_strategy`** — object when `ai_token_volume == "high"` (a 3-tier routing plan);
  null for low/medium.
- **`bedrock_models[]`** — per Bedrock target: `source_model_id`, `aws_model_id`,
  `capabilities_matched[]`, `capability_gaps[]`, `honest_assessment`, `source_provider_price`,
  `bedrock_price`, `price_comparison`, `migration_complexity`, `model_change` (bool),
  `migration_path` (see below), `quota_risk` (`low|medium|high`), `required_client_api`
  (see below), `mantle_selector` (REQUIRED on every `mantle_*` row, absent otherwise — see
  below), `mantle_requirement` (REQUIRED on every `mantle_*` row) and `endpoint_assumption`
  (REQUIRED on every non-`mantle_*` row) — see § mantle_selector. Traditional-AI capabilities do
  NOT appear here — they are `design_blocks[]` rows with `target_aws_service`.
- **`capability_mapping`** — per capability that is `true` in the profile's
  `integration.capabilities_summary`: `{ parity: "full|partial|none", notes }`.
- **`code_migration`** — `migration_path` (the selected API/endpoint path consumed by Generate),
  `primary_pattern` (matches profile `integration.pattern`),
  `framework`, `files_to_modify[]`, `dependency_changes`, and — when the source is Azure
  OpenAI / OpenAI — `openrouter_path` when a router was detected
  (`same_model_runtime|same_model_mantle|direct|litellm|keep_openrouter`; `same_model_runtime`
  is the default same-model route — `bedrock-runtime` CRIS — and `same_model_mantle` requires a
  `mantle_selector` on the row).
- **`infrastructure[]`** — Azure AI infra resource → AWS equivalent, with confidence.
- **`services_to_migrate[]`** — Azure AI service → AWS service, effort, notes.
- **`quota_risk`** — optional `low|medium|high` on `ai_architecture`, the value
  Design writes after the monthly table and the observed on-demand peak. Older
  designs that recorded risk only on `bedrock_models[]` stay valid.
- **`quota_risk_basis`** — optional `monthly_volume|observed_on_demand_peak`.
  Present when Design applied the observed-peak rule. Absent on older designs.

## migration_path vocabulary

**`bedrock-runtime` is the default endpoint for every new path** (`vendored/ai/bedrock-endpoint-policy.md`):
a same-model Azure OpenAI / OpenAI source records `runtime_openai_cris`, an Anthropic SDK source
records `runtime_messages`, and a `mantle_*` path is recorded only with a
`bedrock_models[].mantle_selector`.

`runtime_openai_cris` (GPT-6 / GPT-5.6 / GPT-5.5 / GPT-5.4 same-model move served via
`bedrock-runtime` `/openai/v1` with a CRIS id — `us.`/`in.`/`global.` prefixed for GPT-5.6
Terra / Luna, `us.`/`global.` only for GPT-5.6 Sol, GPT-6, GPT-5.5 and GPT-5.4 — `model_change: false`,
`required_client_api` = the source app's `responses` or `chat_completions`) · `runtime_messages`
(Anthropic SDK kept on `bedrock-runtime` `/anthropic` with a Claude profile id,
`required_client_api: "messages"`) · `mantle_openai_chat` (preserves a selected Chat Completions
API on Mantle for a model whose card lists it there — GPT-6, GPT-5.5, GPT-5.4; requires
`mantle_selector`) · `mantle_openai_responses` (Azure OpenAI / OpenAI source, model on Bedrock,
region carries it — keep the SDK, `model_change: false`; requires `mantle_selector`) ·
`mantle_messages` (Anthropic SDK on the Mantle `/anthropic` endpoint; requires `mantle_selector`,
normally `workspaces`) · `converse` (Bedrock-native Converse/`bedrock-runtime`; set
`model_change: true` when the workload needs Knowledge Bases, intelligent prompt routing, or
another feature the same-model CRIS path itself cannot serve) · `gpt-oss` (OpenAI-lineage model
on the Bedrock-native runtime) · `direct` (framework-agnostic Bedrock SDK swap). A **bare**
proprietary `openai.gpt-*` id (including bare `openai.gpt-5.5` / `openai.gpt-5.4`) is NEVER paired
with a `converse`/`bedrock-runtime` path — bare ids are mantle ids. GPT-5.6, GPT-6, **GPT-5.5 and
GPT-5.4** MAY use `runtime_openai_cris` on `bedrock-runtime` with a CRIS-prefixed id — this is
not a violation (GPT-5.5 / GPT-5.4 runtime support: model cards read 2026-11-06, `us.`/`global.`
ids only, no runtime in-region form). Note: `runtime_openai_cris` for GPT-6 Astra is valid
only via Responses/Chat Completions/Converse — Astra does not support `Invoke`, so a design that
needs Guardrails or Application Inference Profiles (Converse-only features that also require
Invoke-adjacent plumbing on some other models) must verify against Astra's model card
per-feature, not assume parity with Sol/Luna/6.1 Sol.

## mantle_selector (required on every `mantle_*` `bedrock_models[]` entry)

One of `background_inference | server_side_tools | web_search | projects | workspaces |
mantle_only_model_or_api | in_region_processing` — the verified Mantle-only need that justified
leaving the `bedrock-runtime` default (definitions in `vendored/ai/bedrock-endpoint-policy.md`).
API continuity (the app already calls Responses, Chat Completions or Messages) is not a selector.
Absent on `runtime_*`, `converse`, `gpt-oss` and `direct` rows.

**How it is derived (`mantle_requirement` / `endpoint_assumption`).** `design-ai.md` Step 0.8
reads `preferences.json → ai_constraints.mantle_requirements.value[]` (Clarify Q22b / Q10.5;
absent on older runs = no requirement recorded). A workload with a matching entry (its own
`workload_id` or `*`) whose `selector` is one of `background_inference | server_side_tools |
web_search | projects | workspaces | in_region_processing` and whose `source` is `detected` or
`user` takes the Mantle path for its source API with that `mantle_selector`, and the row records
`mantle_requirement` — object, REQUIRED on every `mantle_*` row, absent otherwise:
`{ workload_id, selector, source, evidence?, region? }` (`selector` equals `mantle_selector`;
`source` ∈ `detected | user | catalog`; `evidence` present when `source` is `detected` or
`catalog`; `region` present iff `selector` is `in_region_processing`). `mantle_only_model_or_api`
comes from the model catalog with `source: "catalog"`, never from Clarify. A matching entry on a
workload whose source API has no Mantle path (a cross-family `direct` / `converse` / `gpt-oss`
target) keeps `bedrock-runtime` and the verbatim `endpoint_assumption`, and discloses the
unhonored selector in `rationale` and `capability_gaps[]`. A matched selector is validated against the API it requires before the path is chosen (`web_search`, `background_inference`, and `server_side_tools` require the Responses API; `workspaces` the Anthropic Messages API; `projects` an OpenAI-compatible API — read 2026-11-09): a Chat Completions or Anthropic Messages source matched by a Responses-only selector is an explicit API-continuity decision — keep the source API on `bedrock-runtime` and drop the requirement (disclosed in `capability_gaps[]`), or move to `mantle_openai_responses` — never a silent same-API Mantle row; a provider mismatch (`workspaces` on OpenAI, `projects` on Anthropic) keeps `bedrock-runtime` and re-runs Clarify. Every other row keeps
`bedrock-runtime` and records `endpoint_assumption` — string, REQUIRED on every non-`mantle_*`
row, exactly: `No Mantle-only requirement was recorded for <workload_id>; bedrock-runtime
selected. If this workload needs background inference, server-side tools, Projects/Workspaces, or
single-Region processing, re-run Clarify.` (`<workload_id>` = the `design_blocks[].workload_id`
whose `model_id` equals the row's `source_model_id`; several → comma-joined).

## required_client_api (per `bedrock_models[]` entry)

`responses | converse | chat_completions | invoke | messages` — records the client API surface the
generated code must use. For a region-only `runtime_openai_cris` move (no Guardrails or other
client-surface need) record the API the source app already calls — `responses` for a Responses
source, `chat_completions` for a Chat Completions source; Converse is never an implicit default
for `runtime_openai_cris`. `messages` belongs to `runtime_messages`. A Guardrails-requiring workload on
`runtime_openai_cris` sets it to the surface that is actually Guardrails-capable for that model:
`converse` for GPT-6 Astra, GPT-5.6 Sol / Terra / Luna, GPT-5.5, GPT-5.4 and GPT-6.1 Terra (their
cards list Guardrails as Converse-only); `responses` / `chat_completions` / `invoke` / `converse` for
GPT-6 Sol and GPT-6 Luna; `chat_completions` / `invoke` / `converse` (never `responses`) for GPT-6.1
Sol — the Guardrails API scope is per model card, model cards read 2026-11-09 (`model-card-openai-gpt-6-sol.html`, `model-card-openai-gpt-6-luna.html`,
`model-card-openai-gpt-6-1-sol.html`, `model-card-openai-gpt-6-astra.html`,
`model-card-openai-gpt-56-sol.html`, `model-card-openai-gpt-56-terra.html`,
`model-card-openai-gpt-56-luna.html`, `model-card-openai-gpt-55.html`, `model-card-openai-gpt-54.html`
under `https://docs.aws.amazon.com/bedrock/latest/userguide/`). Application inference profiles also require
`converse` on every model whose card lists them as Converse-only — GPT-6.1 Terra, Astra, and GPT-5.5 /
GPT-5.4 (cards read 2026-11-07: "Converse API only; not supported with Responses or Chat Completions
APIs") — so a workload needing them on `runtime_openai_cris` sets `converse`, never leaves the field
absent; a same-workload Responses-only need (GPT-5.5 / GPT-5.4 structured outputs, implicit caching)
is an explicit design decision, not a silent drop. `generate-artifacts-ai.md`'s CRIS Step 1M reads this field and
emits that surface instead of defaulting to `responses.create`. Keep the existing Astra-no-Invoke
migration_path note above — `required_client_api` never sets `invoke` for Astra.

## regional_validation

`checked` (`aws___get_regional_availability` on the AWS MCP Server confirmed model/region
availability) · `fallback_static` (the call failed; the static table in
`vendored/ai/ai-migration-guardrails.md` was used).

## regional_warnings[]

ALWAYS present (`[]` when clean). Per unavailable service:
`{ service, target_region, nearest_available, impact }`. A compliance constraint that forced a
region (e.g. `fedramp` → GovCloud, `gdpr` → EU `eu.` profiles) records the models it excluded
here. Never blocks the design — it flags the constraint and proceeds.

## multi_model_warnings[]

ALWAYS present (`[]` when a single model / no coordination issue). Per warning:
`{ type, message }`, `type ∈ embeddings_reindex | cascade_pair | multi_model_tiered |
image_separate | speech_separate`.

## agentic_design

Present ONLY when the profile's `agentic_profile.is_agentic == true`; null/absent otherwise.
`{ migration_approach: "retarget|harness|strands|undecided", ...path-specific config }`. When
`migration_approach == "harness"` carry `harness_config` (with `source_model_provider`, which
is `"open_ai"` for an `azure_openai` source — see §19.9(b)); when `"strands"` carry the
AgentCore Runtime config from `vendored/ai/design-ref-agentic-to-agentcore.md`.

## halt

Present ONLY when the AI design is failing its gate. `{ reason, blocking[] }` where each
`blocking[]` entry is `{ kind, identifier, why, action }`. The AI design halts when a routed
rubric file (`ai.md`, `ai-azure-openai-to-bedrock.md`, or a `vendored/ai/*` ref) named by
`index.md` is not on disk — the same missing-rubric guard the infra design uses.

## Validation Checklist

- [ ] `metadata.ai_source` equals `summary.ai_source` from `ai-workload-profile.json`.
- [ ] Every `workloads[]` entry (or `models[]` when workloads is empty) has exactly one
      `design_blocks[]` row, in input order.
- [ ] Every `design_blocks[]` row has exactly one of `target_bedrock_model` /
      `target_aws_service` non-null (XOR).
- [ ] Every traditional-AI row (`document_extraction`/`image_analysis`/`speech_transcription`)
      has `target_bedrock_model: null`, a non-null `target_aws_service`, and (in
      `ai_architecture`) is not counted in `bedrock_models[]`.
- [ ] Every `bedrock_models[]` entry has `source_provider_price`, `bedrock_price`,
      `price_comparison`.
- [ ] `honest_assessment` overall is the weakest across `bedrock_models[]`; if
      `recommend_stay`, `honest_assessment_reason` names a non-cost blocker.
- [ ] Bare proprietary GPT ids use Mantle; runtime Astra uses a supported `us.` / `global.`
      CRIS id and its caller-region gate. The recorded API and `model_change` match the design.
- [ ] No `bedrock_models[]` entry pairs a **bare** proprietary GPT id (including bare
      `openai.gpt-5.5` / `openai.gpt-5.4`) with a `converse`/`bedrock-runtime` migration path.
      GPT-5.6, GPT-6, GPT-5.5 and GPT-5.4 MAY use `migration_path: "runtime_openai_cris"` on
      `bedrock-runtime` with a CRIS id (`us.`/`in.`/`global.` for GPT-5.6 Terra / Luna, `us.`/`global.`
      only for GPT-5.6 Sol, GPT-6, GPT-5.5 and GPT-5.4) — this is NOT a violation.
- [ ] Every `runtime_openai_cris` entry whose driving need includes application inference profiles,
      on a model whose card lists them as Converse-only (GPT-5.5, GPT-5.4, GPT-6.1 Terra, Astra),
      records `required_client_api: "converse"` — not absent, `responses` or `chat_completions`.
      A same-workload Responses-only need (GPT-5.5 / GPT-5.4 structured outputs or implicit
      caching) is recorded as an explicit decision, not silently dropped. A region-only CRIS
      move with no such need keeps the source app's own API as the default `required_client_api`
      (`responses` for a Responses source, `chat_completions` for a Chat Completions source) —
      never an implicit Converse.
- [ ] If `ai_source` is `azure_openai` or `openai`: every source model that is available on
      Bedrock and carried by the target region maps to ITSELF with `model_change: false` — not
      to a Claude/Nova substitute — and records `migration_path: "runtime_openai_cris"` by default.
- [ ] Every `bedrock_models[]` row whose `migration_path` starts with `mantle_` carries a
      `mantle_selector` from the enum above; no `runtime_*`/`converse` row carries one.
- [ ] Every `mantle_*` row carries `mantle_requirement` with `selector == mantle_selector`
      (derived in Step 0.8 from `ai_constraints.mantle_requirements`, or the catalog for
      `mantle_only_model_or_api`); every non-`mantle_*` row carries the `endpoint_assumption`
      sentence naming its workload.
- [ ] `regional_warnings` and `multi_model_warnings` are present (`[]` when clean).
- [ ] If `agentic_profile.is_agentic == true`: `agentic_design` is present with
      `migration_approach` matching `preferences.json`; a `harness` source with an
      `azure_openai` origin sets `source_model_provider: "open_ai"`.
- [ ] All Bedrock model IDs are Active per `vendored/ai/ai-model-lifecycle.md` (a Legacy ID is
      used only if no Active alternative exists, with the EOL date noted).
- [ ] `"App Runner"` appears nowhere in the artifact.

## Status — not read

azure-to-aws no longer writes this shape: Design copies `aws-design-ai.json` from
bedrock-migration-assessment, or writes it for the `traditional_ml` route, against the neutral
contract in `references/vendored/ai/schema-design-aws-ai.md`. Nothing reads this shape now:
Generate no longer loads `generate-artifacts-ai.md` (`generate.md` § Step: AI track), and both
files go when Generate moves to the assessment.
