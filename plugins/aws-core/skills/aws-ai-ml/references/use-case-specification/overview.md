# Use Case Specification

Multi-turn conversation to gather use case details and produce a use case specification document.

## Principles

1. **Confirm the spec before completing.** Treat this skill as complete only after the user approves the use case specification (the checkpoint in Step 2).
2. **Do NOT ask about base model selection.** Model selection is handled exclusively by the model-selection reference.

## Workflow

### Step 0: Check for Existing Spec

Before starting discovery, check if a `*_use_case_spec.md` file already exists in the project. If it does, present it to the user and ask whether they want to reuse it, modify it, or start fresh.

### Step 1: Determine Intent

Check the plan (`PLAN.md`) or conversation context to determine whether the user wants to:

- **Fine-tune a model** → read `references/spec-for-finetuning.md` and follow it.
- **Evaluate a base model** (check whether fine-tuning is needed, or compare base models) → read `references/spec-for-finetuning.md` and follow it, recording `## Intent` as `Evaluate base model` instead of `Fine-tune`.
- **Deploy a base model** → read `references/spec-for-deployment.md` and follow it.

If the intent is already clear from the plan (e.g., finetuning steps → fine-tune; model-evaluation on a base model with no deployment → evaluate; only model-selection + model-deployment → deploy), use that. If ambiguous and not already resolved by the planning skill, ask:

> "For your use case, would you like to fine-tune a model, evaluate a base model as-is, or deploy a base model as-is?"

⏸ Wait for user response.

### Step 2: Produce and Present the Spec

The three intents share this step. The chosen `references/spec-for-*.md` supplies only the spec template body.

1. Save all generated artifacts under the project directory structure defined by the directory-management reference, if available.
2. Synthesize the information into a Markdown document called `[relevant_title]_use_case_spec.md`, using the spec template from the chosen `references/spec-for-*.md`.
3. Show the user the complete current spec: the file it was saved in, that a use case specification is a design principle recommended by the [AWS Responsible AI Lens](https://docs.aws.amazon.com/wellarchitected/latest/responsible-ai-lens/design-principles.html), and the use case in human-readable form. Then the approval checkpoint: the user confirms it matches their intent or says what to change.

⏸ Wait for user approval.

## Edit Protocol

- If the user requests changes pertaining to any information covered by use_case_spec.md, edit it accordingly, then repeat Step 2 item 3 for the revised spec before asking the user to confirm that version.
- The user can edit use_case_spec.md directly if they want to. If the user says they've updated the file directly, read it to get the latest in your context.

## References

- `references/spec-for-finetuning.md` — Discovery and spec generation workflow for fine-tuning
- `references/spec-for-deployment.md` — Discovery and spec generation workflow for base model deployment
