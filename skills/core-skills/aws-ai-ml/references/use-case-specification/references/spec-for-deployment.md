# Spec for Deployment

## Phase 1: Discovery (1–3 turns)

Review what is already known from the conversation so far, then identify what is still missing. You need:

- **What** is the problem the user is trying to solve (the business problem)
- **Who** will use the model and in what context
- **Deployment preferences** — gather the user's preferences in natural language. Don't require specific values or formats. Just understand what they need.

**Core questions to ask (1–2 turns max):**

1. What should the model do? (task/use case)
2. What matters most once it is running: cost, latency, throughput, or a balance?
3. Roughly how much traffic will it serve? Take the user's unit (requests per second, minute, hour, or day; "a handful a day"; "an internal tool for 20 people"). "Not sure" is an answer: record **Traffic** as "not stated".

Infer any of the three that the conversation already answers, and ask only the rest, in one turn. Traffic prices the hosting routes and never picks one. Model-selection keeps the per-token and the per-hour route whatever the traffic, and a traffic answer changes the cost column alone. No traffic answer blocks the shortlist. The conditions of every question model-selection asks before its shortlist live in `model-selection/overview.md` Step 3B, **Ask only what changes the answer**. Do not ask about size, budget, or whether this is an experiment. Size is a proxy for cost that selection handles by preferring the smallest model that does the job. An experiment is still on its way to production.

That's it for the default flow. The table below lists additional preferences you can capture **if the user volunteers them or asks to drill down** — but do not ask about these unprompted:

| Preference | What to ask about | Examples of user answers |
|---|---|---|
| **Task** | What should the model do? | "text generation", "chatbot", "translate documents", "classify images" |
| **Optimization goal** | Cost, latency, throughput, or balanced? | "as cheap as possible", "fast replies", "lots of users at once", "balanced" |
| **Traffic** | How much, in the user's unit? | "10 requests a minute", "a few hundred a day", "spiky, up to 50 a second" |
| **Latency limit** | Only when the user states a hard limit | "under 2 seconds to the first token" |
| **Data type** | What kind of data? | "text", "images", "audio", "mixed text and images" |
| **Size ceiling** | Only when the user states a hard limit | "must fit on one g5.xlarge", "under 10B params" |
| **Deployment target** | Where will it run? | "SageMaker", "Bedrock", "wherever is easiest", "don't care" |
| **License preference** | Any restrictions? | "must be Apache 2.0", "open source only", "no restrictions" |
| **Context length** | How much input text? | "long documents", "short messages", "don't need much" |
| **Languages** | What languages? | "English only", "multilingual", "Japanese and English" |
| **Model type** | Open weights or proprietary? | "open source", "proprietary is fine", "no preference" |
| **Recency** | Want the latest? | "latest available", "newest", "don't care" |

**Guidelines**:

- Infer from context — "chatbot" implies task=text generation, data type=text
- Only ask the core questions above. Do NOT walk through the preferences table asking each one.
- If the user volunteers additional constraints (e.g., "must be Apache 2.0"), capture them.
- Record the user's words as-is. Do NOT map to specific keyword values — that happens later in model-selection.
- If the user says "I don't care" or "any" for a preference, omit it from the spec.

⏸ Wait for user after each clarifying question.

## Phase 2: Produce Spec

Follow `overview.md` § *Step 2: Produce and Present the Spec* for saving,
synthesizing, and presenting. Use this deployment-specific template as the
`[relevant_title]_use_case_spec.md` body:

```markdown
# Use Case Specification

## Intent

Deploy base model

## Business Problem

[Concise problem statement + what the model will do]

## Primary Users

[Who uses the model and in what context]

## Deployment Constraints

- **Task**: [user's words — e.g., "text generation", "chatbot", "image classification"]
- **Optimization goal**: [user's words — e.g., "cheapest", "fast replies", "many users at once", "balanced"]
- **Traffic**: [user's words with their unit, and the size of one unit when known — e.g., "10 requests a minute, about 800 tokens in and 300 out", or "not stated" when the user is not sure]
- **Latency limit**: [only for a stated limit — e.g., "under 2 seconds to the first token"]
- **Data type**: [user's words — e.g., "text", "images", "multimodal"]
- **Size ceiling**: [user's words, only for a stated hard limit — e.g., "under 10B", "one g5.xlarge"]
- **Deployment target**: [user's words — e.g., "SageMaker", "Bedrock", "either"]
- **License**: [user's words — e.g., "Apache 2.0", "open source", "any"]
- **Context window**: [user's words — e.g., "long documents", "short messages"]
- **Languages**: [user's words — e.g., "English", "multilingual"]
- **Model type**: [user's words — e.g., "open source", "proprietary OK"]
- **Recency**: [user's words — e.g., "latest available", "newest"]

```

Only include preferences that have a known value. Omit fields the user didn't specify or said "any" / "don't care" for.
