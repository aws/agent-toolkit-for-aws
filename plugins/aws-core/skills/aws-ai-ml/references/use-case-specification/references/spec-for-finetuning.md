# Spec for Fine-tuning

## Phase 1: Discovery (1–3 turns)

Review what is already known from the conversation so far, then identify what is still missing. You need the first three of these things; ask about the fourth with them, and record only the parts the user knows:

- **What** is the problem the user is trying to solve with model customization
- **Who** will use the finetuned model and in what context
- **Which** success criteria can be used to evaluate how well the custom model performs compared to the base model on a test set. Success criteria must be measurable by an LLM-as-a-Judge (e.g., response accuracy, tone adherence) — not things like latency or throughput.
- **How it will be served**, for the Deployment Constraints: what matters most once it runs (cost, latency, throughput, or a balance), roughly how much traffic it will serve in the user's unit with the size of one unit when known (tokens in and out), a time to the first token the user cannot exceed, and where it should run (SageMaker, Bedrock, either). model-selection chooses the hosting route and prices the shortlist from these. Ask about them in the same clarifying question as the success criteria, so the spec checkpoint covers both.

For the **Evaluate base model** intent (`overview.md` Step 1), no custom model exists yet: the first three items are about the base models under evaluation, and the success criteria rank those models on the user's test set.

**Guidelines**:

- Infer as much as possible from what the user has already said
- If the user gave examples, use them to fill gaps rather than asking again
- Only ask clarifying questions when you cannot infer the information needed for Phase 2
- If everything is already clear, say "You've given me a clear picture. I'll put together a use case specification now." and move to Phase 2.

⏸ Wait for user after each clarifying question.

## Phase 2: Produce Spec

Follow `overview.md` § *Step 2: Produce and Present the Spec* for saving,
synthesizing, and presenting. Use this fine-tuning-specific template as the
`[relevant_title]_use_case_spec.md` body:

```markdown
# Use Case Specification

## Intent

[Fine-tune, or Evaluate base model: the intent that `overview.md` Step 1 found]

## Business Problem

[Concise problem statement + what the custom model will do]

## Primary Users

[Who uses the model and in what context]

## Success Tenets

1. **[Tenet Name]** — [Description of what success looks like, measurable by LLM-as-a-Judge]
2. **[Tenet Name]** — [Description]
3. **[Tenet Name]** — [Description]

## Deployment Constraints

- **Optimization goal**: [user's words]
- **Traffic**: [user's words with their unit, and the size of one unit when known]
- **Latency limit**: [only for a stated limit — e.g., "under 2 seconds to the first token"]
- **Deployment target**: [user's words]
```

Only include Deployment Constraints fields that have a known value; `references/spec-for-deployment.md` gives examples of each.
