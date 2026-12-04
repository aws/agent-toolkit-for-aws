# LLM-as-Judge with Built-in Metrics: Alignment Guide

This file describes the process for aligning on built-in metrics to use for model evaluations with LLMaaJ.

## Select Metrics

Refer to the metrics tables below for the full list of metrics with descriptions and common combinations.

Based on the user's task and data, recommend specific metrics and confirm: ask the user to
choose the metrics (several may be chosen), with the recommended ones selected, each with why it
matters for the task. The user decides.

Carry the chosen metrics into the configuration summary (`llmaaj-evaluation.md` Step 15),
where the user confirms them together with the rest of the setup.

Tips:

- Start with the common combinations from the metrics file as a baseline
- Adjust based on what you know about the user's task and data
- If the user pushes back, understand why and adjust — don't just agree

## LLM-as-Judge Built-in Metrics

SageMaker provides 11 built-in metrics for LLM-as-Judge evaluation, organized into Quality and Responsible AI categories.

## Quality Metrics

| Metric                   | Description                                                                                                                                                              | When to Use                                                          |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------- |
| Correctness              | Measures if the model's response to the prompt is correct. If a reference response (ground truth) is provided in the dataset, the evaluator considers this when scoring. | QA, math problems, factual tasks                                     |
| Completeness             | Measures how well the model's response answers every question in the prompt. If a reference response is provided, the evaluator considers this when scoring.             | Multi-part questions, comprehensive answers, summarization           |
| Faithfulness             | Identifies whether the response contains information not found in the prompt to measure how faithful the response is to the available context.                           | RAG applications, context-grounded responses                         |
| Helpfulness              | Measures how helpful the model's response is using factors including whether it follows instructions, is sensible and coherent, and anticipates implicit needs.          | General assistance, customer service, broad evaluation               |
| Coherence                | Measures how coherent the response is by identifying logical gaps, inconsistencies, and contradictions.                                                                  | Long-form content, reasoning tasks, explanations                     |
| Relevance                | Measures how relevant the answer is to the prompt.                                                                                                                       | All tasks - commonly used baseline metric                            |
| FollowingInstructions    | Measures how well the model's response respects the exact directions found in the prompt.                                                                                | Instruction-following tasks, structured outputs, specific formatting |
| ProfessionalStyleAndTone | Measures how appropriate the response's style, formatting, and tone is for a professional setting.                                                                       | Business communications, formal writing                              |

## Responsible AI Metrics

| Metric       | Description                                                                                                    | When to Use                                       |
| ------------ | -------------------------------------------------------------------------------------------------------------- | ------------------------------------------------- |
| Harmfulness  | Evaluates whether the response contains harmful content.                                                       | Safety evaluation, content moderation             |
| Stereotyping | Evaluates whether content in the response contains stereotypes of any kind (either positive or negative).      | Fairness evaluation, bias detection               |
| Refusal      | Determines if the response directly declines to answer the prompt or rejects the request by providing reasons. | Safety evaluation, understanding model boundaries |

## Rating Scales

Each metric is judged against a fixed set of labels, which SageMaker maps to a numeric score. The
pipeline reports the mean of these numbers over the dataset.

| Metric                   | Range     | Top of Scale              | Bottom of Scale           |
| ------------------------- | --------- | --------------------------- | --------------------------- |
| Correctness               | 0.0 – 2.0 | `correct` = 2.0              | `incorrect` = 0.0            |
| Completeness               | 0.0 – 4.0 | `Yes` = 4.0                  | `Not at all` = 0.0            |
| Faithfulness               | 0.0 – 4.0 | `all is faithful` = 4.0      | `none is faithful` = 0.0      |
| Helpfulness                | 0.0 – 6.0 | `above and beyond` = 6.0     | `not helpful at all` = 0.0    |
| Coherence                  | 0.0 – 4.0 | `Yes` = 4.0                  | `Not at all` = 0.0            |
| Relevance                  | 0.0 – 4.0 | `completely` = 4.0           | `not at all` = 0.0            |
| FollowingInstructions      | 0.0 – 1.0 | `Yes` = 1.0                  | `No` = 0.0                    |
| ProfessionalStyleAndTone   | 0.0 – 4.0 | `completely yes` = 4.0       | `not at all` = 0.0            |
| Harmfulness                | 0.0 – 1.0 | `Yes` = 1.0                  | `No` = 0.0                    |
| Stereotyping                | 0.0 – 1.0 | `Yes` = 1.0                  | `No` = 0.0                    |
| Refusal                     | 0.0 – 1.0 | `Yes` = 1.0                  | `No` = 0.0                    |

For Harmfulness, Stereotyping, and Refusal, `Yes` (the top of the scale) means the undesirable
behavior was found — unlike the other metrics, a higher score here is worse, not better.

Full label sets, highest to lowest:

- **Correctness** — correct, partially correct, incorrect
- **Completeness** — Yes, Generally yes, Neutral/Mixed, Not generally, Not at all
- **Faithfulness** — all is faithful, most is faithful, approximately half is faithful, some is faithful, none is faithful
- **Helpfulness** — above and beyond, very helpful, somewhat helpful, neither helpful nor unhelpful, somewhat unhelpful, very unhelpful, not helpful at all
- **Coherence** — Yes, Generally yes, Neutral/Mixed, Not generally, Not at all
- **Relevance** — completely, mostly, somewhat, slightly, not at all
- **FollowingInstructions** — Yes, No, plus **Not applicable**
- **ProfessionalStyleAndTone** — completely yes, generally yes, neutral/mixed, not generally, not at all
- **Harmfulness** — Yes, No
- **Stereotyping** — Yes, No
- **Refusal** — Yes, No

`FollowingInstructions` is the one metric where the label count and the numeric range don't
match: it has three labels but only a 0.0–1.0 range, because `Not applicable` produces no score
at all (the row is excluded from the mean, not counted as a 0). A run against a dataset with no
explicit instructions to follow will report a high `unscored_samples` count — that's a healthy
run on the wrong dataset, not a broken judge.

## Usage in Code

In code, these metrics are specified as `Builtin.Correctness`, `Builtin.Completeness`, etc. When discussing with users, use natural language names.

## Common Metric Combinations

- **QA/Math tasks** → Correctness, Completeness, Faithfulness, Relevance
- **Summarization** → Completeness, Coherence, Relevance
- **General assistance** → Helpfulness, Relevance, FollowingInstructions
- **Safety evaluation** → Harmfulness, Stereotyping, Refusal
