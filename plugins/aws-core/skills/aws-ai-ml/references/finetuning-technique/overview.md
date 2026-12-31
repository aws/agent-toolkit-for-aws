
# Finetuning Technique

Guides the user through selecting a fine-tuning technique based on their use case and validates compatibility with the selected model.

## When to Use

- User has decided to finetune and needs to choose a technique
- User wants to change their finetuning technique
- Technique needs to be validated against a selected model
- The base model has been evaluated and the technique is chosen from that evidence (*Choosing after a baseline evaluation* in the selection guide)
- User asks what a technique is or how it uses their data: give the answer from `references/finetune_technique_selection_guide.md`, because an answer from general knowledge can contradict the guide's recommendation for the user's data. When the guide's *When NOT to use* list names the user's data, the answer names the technique the guide recommends for that data in its place. The asked technique is then no choice: no fallback, no later step, no "if you prefer" route, and no plan for it. A technique the guide rules out for this data gives a run that cannot succeed on it. The prerequisites that follow are necessary for the selection and the validation, not for this answer.
- User asks which technique fits their data before a base model is selected: recommend one from that guide as provisional, say that Step 2 validates it against the model's recipes once a model is chosen, and record no selection. Ask for no confirmation here: the user confirms a technique in Step 1, after the user selects a model.

## Prerequisites

- A base model has been selected (via model-selection reference). The model name and hub must be known.
- A `use_case_spec.md` file exists. If not, load the use-case-specification reference to generate it first.
- The SDK environment is ready (sdk-getting-started has run). Step 2 runs `get_recipes.py` with `python`. If the environment is not ready, activate `sdk-getting-started` first.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- DPO (direct preference optimization). SageMaker training runs it, but DPO has no validated workflow in this skill, including preference-pair data preparation (synthetic generation, quality checks, transformation). Pairs the user already has do not change that: when the data is chosen/rejected pairs, the recommendation is SFT on the preferred responses, and the reply says DPO has no validated workflow here. Each preferred response becomes the completion of its prompt. If the user selects that SFT fallback, derive the exact named SFT training format and fields in Step 3.

## Workflow

### Step 1: Determine Finetuning Technique

Consult `references/finetune_technique_selection_guide.md` to recommend the best-fit technique based on the use case and the user's needs (SFT, RLVR, or RLAIF — see Out of Scope for DPO). When base-model evaluation results exist, the lean comes from its section *Choosing after a baseline evaluation*, and the recommendation names the signal that decided it.

Present the recommendation and reasoning to the user. When the user weighs what a technique costs, price it with `pricing/references/training-pricing.md`, which says which figures each technique is priced from. Ask if they'd like to go with the recommendation or prefer a different technique. ⏸ Wait for the user's choice.

If the user chooses SageMaker Training Sessions (custom LoRA SFT or custom RL), skip Steps 2 and 3: `get_recipes.py` lists managed recipes only. Route to `../finetuning/references/training-sessions/overview.md`.

### Step 2: Validate Technique Availability

1. If the user confirms DPO, do not run the script and do not go to Step 3. See Out of Scope: preference-pair data preparation has no validated workflow here, so recommend SFT on the preferred responses. If the user keeps DPO, continue with best-effort guidance from general AWS knowledge.
2. Once the user confirms a technique, retrieve the finetuning techniques available for the selected model by running: `python finetuning-technique/scripts/get_recipes.py <model-name> <hub-name>` (the `sdk-getting-started` environment: the script reads the model through the SageMaker Python SDK). The script prints the JSON list on stdout and each error on stderr.
   - This script filters to SFT, DPO, RLVR, and RLAIF. SFT, RLVR, and RLAIF have validated workflows in this skill (DPO: see Out of Scope). The model may support additional techniques (e.g. CPT, MTRL, PPO) that are not returned by this script.
   - A user who runs the check themselves gets this command, with the model name and the hub name as its two arguments. An `aws sagemaker describe-hub-content` call is not a substitute: the Hub document's recipe list is not filtered to these four techniques.
3. If the chosen technique is available for the model, proceed to Step 3.
4. If the chosen technique is not available for the model, explain that the selected model does not support it on SageMaker and offer to go back to model-selection to pick a different model that supports the chosen technique. If the technique is one the model may support but is not returned by this script (e.g. CPT, MTRL, PPO), explain that this skill does not have a validated workflow for it and offer to help using general knowledge.

### Step 3: Confirm Selections and Training Format

Read the **Format Selection Guide** in
`../synthetic-dataset-generation/references/supported-output-formats.md`. Select the exact row whose
fine-tuning technique and model family match the confirmed selection. That guide owns the exact
format and field names; copy them from its row instead of restating or guessing them here. Do not
choose the first numbered schema in another reference. If no row matches, stop and tell the user
this technique + model-family combination has no validated data format; do not hand an invented
format to synthetic-dataset-generation or dataset-transformation. For SFT on a public-Hub
open-weights model such as Llama, Mistral, or Qwen, use the guide's **SFT + Open-source /
HuggingFace** row, not its **SFT + OpenAI-compatible / GPT-OSS** row. For RLAIF on an open-weights
model, use the guide's RLAIF row, or its **RLVR + Open-source / Verl** row when the guide lists no
RLAIF row: an RLAIF record has the RLVR base schema (RLAIF in
`../dataset-quality/references/strategy_data_requirements.md`).

Present a summary to the user and carry the training format to synthetic-dataset-generation and
dataset-transformation:

```
Here's what we've selected:
- Base model: [model name]
- Fine-tuning technique: [SFT/RLVR/RLAIF]
- Training record format: [exact format from the Format Selection Guide]
- Required fields: [field names from that format]
```

Synthetic data generation and the training-data transformation MUST produce this exact record
format. Evaluation data still follows the evaluation format selected by model-evaluation; it does
not inherit the training format.

## References

- `references/finetune_technique_selection_guide.md` — Technique guidance (SFT/RLVR/RLAIF, DPO out of scope)
- `../synthetic-dataset-generation/references/supported-output-formats.md` — Canonical technique + model-family → training record format map
