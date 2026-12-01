# AI/ML Services Design Rubric

**Applies to:** the non-OpenAI kinds of `Microsoft.CognitiveServices/accounts` (Azure AI
Vision, Document Intelligence, Speech, Language, Translator), `Microsoft.MachineLearningServices/*`
(Azure Machine Learning), and any traditional-ML workload detected in app code
(`image_analysis`, `document_extraction`, `speech_transcription`). This is the `ai_source:
"other"` / capability-routed rubric. It is the Azure port of gcp-to-aws's `ai.md`: the AWS
targets are identical (they do not depend on the source cloud); only the source-service
signals change.

> **Not for Azure OpenAI.** A `Microsoft.CognitiveServices/accounts` with `kind: OpenAI`, or an
> app-code workload whose `ai_source` is `azure_openai`/`openai`/`anthropic`, is designed by
> bedrock-migration-assessment, not here — see § LLM Routing.

## LLM Routing

- `summary.ai_source == "other"` (the `traditional_ml` route of
  `references/shared/ai-handoff.md`) → this file designs and estimates every AI workload:
  § Write the design and § Write the estimate.
- Any other `ai_source` → bedrock-migration-assessment designs and prices the generative
  workloads (`references/shared/ai-handoff.md`). A traditional-AI workload in the same run
  (an `azure_openai` codebase that also calls Document Intelligence) is not handed over:
  Design and Estimate name it in their summaries with its target from § Signals below, and
  write no row for it.

## Signals (Decision Criteria)

### Azure Machine Learning (`Microsoft.MachineLearningServices/workspaces`, online/batch endpoints, jobs)

- **Custom model inference (online endpoint)** → SageMaker Endpoints.
- **Pre-built / catalog model APIs** → the AWS AI API for that capability (Rekognition,
  Textract, Comprehend, Transcribe, Translate, Polly).
- **Batch scoring / batch endpoint** → SageMaker Batch Transform.
- **Training jobs, AutoML** → SageMaker managed training / SageMaker Autopilot.

### Azure AI Vision (Computer Vision) — `kind: ComputerVision`

- **Image classification, object/label detection, moderation, faces** → AWS Rekognition.
- **OCR / read (printed or handwritten text in images)** → AWS Textract (`DetectDocumentText`)
  for document OCR; Rekognition `DetectText` for scene text in images.

### Azure AI Document Intelligence / Form Recognizer — `kind: FormRecognizer`

- **Form / invoice / receipt / ID / business-card extraction** → AWS Textract
  (`AnalyzeExpense` for invoices/receipts, `AnalyzeID` for identity documents, or
  `AnalyzeDocument` with `FORMS`/`TABLES` for general structured extraction).
- **General document OCR** → AWS Textract (`DetectDocumentText`).
- **Custom/trained document models** → Textract custom queries, or SageMaker if the model is
  a genuinely custom vision model rather than a Document-Intelligence template.

### Azure AI Speech — `kind: SpeechServices`

- **Audio/video transcription (batch or streaming)** → AWS Transcribe
  (`StartTranscriptionJob` / `StartStreamTranscription`).
- **Call-centre audio with sentiment/topic needs** → AWS Transcribe Call Analytics.
- **Text-to-speech / voice synthesis** → AWS Polly (a new, separate line item — Azure bundles
  STT and TTS under one Speech resource; on AWS they are Transcribe and Polly respectively).

### Azure AI Language (Text Analytics) — `kind: TextAnalytics`

- **Sentiment, key-phrase, entity/PII recognition, language detection, summarization** → AWS
  Comprehend (or Comprehend Medical for PHI-bearing clinical text).
- **Custom text classification / custom NER** → Comprehend custom classifiers/entity
  recognizers, or SageMaker for a fully custom model.

### Azure AI Translator — `kind: TextTranslation`

- **Text translation** → AWS Translate.

## 6-Criteria Rubric

Apply in order, first match wins (the rubric selects a SERVICE; sizing is post-selection):

1. **Eliminators:** does the Azure config require an AWS-unsupported feature? If yes, note the
   gap and pick the closest alternative (or defer).
2. **Operational Model:** managed (SageMaker / the managed AWS AI APIs) vs custom (EC2 +
   training). Prefer managed.
3. **User Preference:** `preferences.json` → `design_constraints.cost_optimization` +
   `ai_constraints` (if present). Cost-sensitive → prefer SageMaker Spot + Autopilot, and the
   pay-per-call AI APIs over always-on endpoints.
4. **Feature Parity:** does the Azure config need a model type unavailable on AWS? (e.g. a
   custom framework — most map to SageMaker containers.)
5. **Cluster Context:** are other resources in the cluster running ML on SageMaker? Prefer
   SageMaker affinity.
6. **Simplicity:** managed AI APIs / SageMaker endpoints over custom EC2.

## Right-Sizing

Post-selection, structurally parallel to the compute rubric's `## Right-Sizing`. The managed
AWS AI APIs (Rekognition, Textract, Comprehend, Transcribe, Translate, Polly) are pay-per-call
and carry no instance size — set `sizing_provenance` accordingly and do not invent a capacity.
A SageMaker endpoint DOES carry an instance type: size it from observed traffic when
utilization exists (`sizing_provenance: measured`), else state a dev-tier default
(`ml.m5.large`) with `sizing_provenance: model_prior`.

## CPU Architecture

Not applicable to the managed AI APIs. A SageMaker endpoint follows the skill's `x86_64`
default unless a Graviton-supported container image and a stated preference both hold.

## Examples

### Example 1 — Azure ML online endpoint (custom PyTorch model) → SageMaker Endpoint

`azure_type: Microsoft.MachineLearningServices/workspaces/onlineEndpoints`,
`azure_config: { framework: "PyTorch", version: "2.1" }` → `aws_service: "SageMaker"`,
`aws_config: { endpoint_name: "...", instance_type: "ml.m5.large", container_image:
"pytorch:2.1" }`, `confidence: inferred`, `sizing_provenance: model_prior`,
`rationale: "Azure ML custom online endpoint → SageMaker Endpoint (PyTorch supported)"`.

### Example 2 — Azure AI Vision (image labelling) → Rekognition (capability `image_analysis`)

`azure_type: Microsoft.CognitiveServices/accounts` (`kind: ComputerVision`) →
`target_aws_service: "rekognition"`, `target_bedrock_model: null`, `confidence: inferred`,
`honest_assessment: "not_applicable"`, `rationale: "Azure AI Vision label/object detection →
Rekognition DetectLabels"`.

### Example 3 — Azure AI Document Intelligence (invoices) → Textract (capability `document_extraction`)

`kind: FormRecognizer`, invoice/receipt extraction → `target_aws_service: "textract"`,
`aws_config: { api: "AnalyzeExpense" }`, `confidence: inferred`,
`honest_assessment: "not_applicable"`.

### Example 4 — Azure AI Language (sentiment/entities) → Comprehend

`kind: TextAnalytics` → `target_aws_service: "comprehend"`, `confidence: inferred`,
`honest_assessment: "not_applicable"`, `rationale: "Azure AI Language sentiment + entity
recognition → Amazon Comprehend"`. This section has no gcp analogue — it is net-new for Azure.

### Example 5 — Azure AI Speech (transcription) → Transcribe (capability `speech_transcription`)

`kind: SpeechServices`, batch transcription → `target_aws_service: "transcribe"`,
`confidence: inferred`, `honest_assessment: "not_applicable"`. If the resource also does
synthesis, name Polly in its `services_to_migrate[]` row and add a `speech_separate`
`multi_model_warnings[]` entry; the workload keeps one `design_blocks[]` row.

## Output Schema

The examples above name the decision per resource. § Write the design says where each fact
goes: the neutral `design_blocks[]` row carries the target, and `confidence`,
`honest_assessment`, `aws_config`, and the Azure source facts go in
`ai_architecture.services_to_migrate[]`, because the neutral row allows no other keys.

## Write the design

Runs on the `traditional_ml` route only (`design.md` § Step: AI track line 2). Write
`$MIGRATION_DIR/aws-design-ai.json` against `references/vendored/ai/schema-design-aws-ai.md`
(JSON Schema `scripts/contracts/aws-design-ai.schema.json`), from `ai-workload-profile.json`
and `preferences.json`:

1. **Items.** One item per `workloads[]` entry, in input order. When `workloads[]` is empty,
   one per `models[]` entry; when both are empty, one per `infrastructure[]` Cognitive
   Services account or Machine Learning workspace (not a deployment).
2. **`design_blocks[]`**, one row per item, with exactly these keys: `workload_id` (the
   workload's id; for a `models[]` item its `model_id`; for an `infrastructure[]` item its
   `address`, else its `azure_id`; when two items would share an id, append `#2`, `#3`, … in
   input order), `model_id` (the workload's or model's `model_id`; for an `infrastructure[]`
   item its `config.kind`, else its `type`), `target_bedrock_model: null`,
   `target_aws_service` (from § Signals: `textract`, `rekognition`, `transcribe`, `comprehend`,
   `translate`, `polly`, or `sagemaker`), `capability` (the workload's; for other items
   `document_extraction` for Document Intelligence, `image_analysis` for Vision,
   `speech_transcription` for Speech, `unknown` otherwise), `capability_confidence` (the
   workload's; `medium` for other items), `rationale`, and `confidence_warning` (names the
   item and asks for manual review when `capability_confidence` is `low`; `null` otherwise).
3. **`metadata`**: `ai_sources: []` and `gateways: []` (no Bedrock source is migrated),
   `bedrock_models_selected: []`, and `regional_validation` — `checked` when
   `aws___get_regional_availability` confirmed every target service in
   `design_constraints.target_region` (or `global.target_region`), `fallback_static` when the
   call failed. With `fallback_static`, write no `regional_warnings[]` entry and say in the
   Design summary that each target service's availability in that Region is not confirmed.
4. **`ai_architecture`**: `bedrock_models: []` and `services_to_migrate[]`, one entry per
   row: `workload_id`, `azure_source` (the Azure service or resource type, with `azure_id`
   when known), `aws_service`, `aws_config`, `confidence` (`inferred`, or `measured` when
   utilization sized a SageMaker endpoint), `sizing_provenance`, and `notes`.
5. `phase: "design"`, `focus: "ai"`, `timestamp`, `source_profile: "ai-workload-profile.json"`,
   `regional_warnings[]` (one per target service the Region lacks: `service`,
   `target_region`, `nearest_available`, `impact`), and `multi_model_warnings[]` (`[]` unless
   Example 5's synthesis case applies). No `agentic_design`.

## Write the estimate

Runs on the `traditional_ml` route only (`estimate.md` § Step: AI track line 2). These
services are priced per page, image, character, or minute, and this skill's estimate does not
price them. Write `$MIGRATION_DIR/estimation-ai.json` against
`references/vendored/ai/schema-estimate-ai.md` (JSON Schema
`scripts/contracts/estimation-ai.schema.json`), so the user sees each one as not estimated
rather than free:

1. `services_not_estimated[]`: one entry per `aws-design-ai.json` `design_blocks[]` row, in
   the same order — `{ workload_id, target_aws_service, reason: "not_token_priced" }`.
2. `current_costs`: `source`, `monthly_ai_spend`, and `services` copied from the profile's
   `current_costs` (`source`, `monthly_ai_spend`, `services_detected`); with no
   `current_costs`, `source: "unavailable"`, `monthly_ai_spend: null`, `services: []`.
3. `cost_comparison`: `current_source_monthly` is `current_costs.monthly_ai_spend`; the four
   other fields are `null`. Never write `0` for a cost that was not computed.
4. `pricing_source: "unavailable"`, `accuracy_confidence: "not estimated"`,
   `token_volume: {}`, `model_comparison: []`, `recommended_model: {}`, `backup_model: {}`,
   `roi_analysis: {}`, `optimization_opportunities: []`, `optimized_projection: {}`,
   `cost_by_source: []`, and `migration_cost_considerations` with `categories: []`, one
   `complexity_factors[]` line per AWS service in `ai_architecture.services_to_migrate[]`
   (including Polly from Example 5's synthesis case, which has no row of its own), and a
   `note` saying these services are not estimated.
5. `recommendation`: `path: "migrate_phased"` (each service moves on its own, behind its own
   API calls), `confidence: "low"` (nothing was priced), and `path_label`, `migrate_if`,
   `stay_if`, and `rationale` that say the AWS cost of these services is not estimated and
   that the user should price them from the AWS pricing pages before committing.
