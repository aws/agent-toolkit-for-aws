# RLAIF Fine-Tuning Guide

RLAIF (Reinforcement Learning from AI Feedback) uses a Bedrock LLM as a judge to score model outputs during training. No human-labeled preference pairs are needed — the judge evaluates responses in real time.

## How RLAIF Differs from RLVR

- **RLVR**: reward comes from a Lambda function (verifiable, deterministic)
- **RLAIF**: reward comes from a Bedrock LLM judge (flexible, open-ended)
- **Best for**: summarization, helpfulness, instruction-following, open-ended quality

## Reward Model Options

The `reward_model_id` sets the Bedrock LLM used as judge. To get the current list of available models, run:

```bash
venv/bin/python3 -c "from sagemaker.train.constants import _ALLOWED_REWARD_MODEL_IDS; import json; print(json.dumps(_ALLOWED_REWARD_MODEL_IDS, indent=2))"

```

Present the output to the user as a numbered list showing each model name and its available regions, then ask them to pick one. When the reward comes from evaluation criteria, step 2 of [Judge Prompt from Evaluation Criteria](#judge-prompt-from-evaluation-criteria) says which judge to recommend and who chooses it.

---

## Option 1: Builtin Reward Prompt

The simplest path. Choose one of the four builtin prompts — the SDK maps it to the corresponding Jinja template in the Hub recipe.

Pass the builtin name directly as the `reward_prompt` parameter. The names are the options of the recipe's `judge_prompt_template` hyperparameter, matched case-insensitively:

- `"Builtin.summarize"` — evaluates summarization quality
- `"Builtin.faithfulness"` — evaluates factual consistency with source
- `"Builtin.cot"` — evaluates step-by-step reasoning quality
- `"Builtin.evaluate"` — general response quality evaluation

**When to use**: When one of the four builtin prompts matches the use case well enough. Ask the user which one fits, or suggest based on the task.

**Under the hood**: `reward_prompt="Builtin.summarize"` sets the hyperparameter `judge_prompt_template` to the matching template. No `Evaluator.create()` call needed.

See `code_templates/rlaif_builtin.py` for the full code template.

---

## Option 2: Custom Reward Prompt

When the builtin prompts don't fit the use case, register a custom Jinja prompt file as a `RewardPrompt` evaluator.
Suitable for: domain-specific quality, structured output validation, or multi-criteria scoring.

**Key difference from RLVR**:

- RLVR uses `Evaluator.create(type=REWARD_FUNCTION)` → deploys a Lambda function
- RLAIF uses `Evaluator.create(type=REWARD_PROMPT)` → uploads a text/Jinja file to S3

The Bedrock judge receives the prompt and evaluates the model output. No Lambda is involved.

### Steps

1. **Write the prompt file** — create a `.jinja` file with a suitable name in the project's scripts directory. The prompt should instruct the judge how to evaluate the model's response. It can reference `{{prompt}}` and `{{response}}` template variables, written without spaces, and must ask the judge to return a number under the key `score`.

   **To help user write the prompt** - think:

   - What should the judge look for in a good response?
   - What should it penalize?
   - Should it return a score, a label, or a ranking?

2. **Register the prompt as an evaluator**:

   ```python
   from sagemaker.ai_registry.evaluator import Evaluator
   from sagemaker.ai_registry.air_constants import REWARD_PROMPT

   reward_prompt_evaluator = Evaluator.create(
       name="[GENERATE A NAME HERE]",  # lowercase alphanumeric + hyphens, max 63 chars, with the project id (Step 9 of rlvr_reward_function.md)
       type=REWARD_PROMPT,
       source="path/to/custom_reward_prompt.jinja",  # local file path or S3 URI
       judge_models=[{"InferenceProvider": "Bedrock", "ModelId": REWARD_MODEL_ID}],
       output_metrics=[{"Name": "score", "Type": "number"}],
       sagemaker_session=sagemaker_session,
       wait=True
   )
   REWARD_PROMPT_ARN = reward_prompt_evaluator.arn
   print(f"Evaluator ARN: {REWARD_PROMPT_ARN}")

   ```

3. **Pass the ARN as `reward_prompt`** to `RLAIFTrainer` (instead of the builtin string).

See `code_templates/rlaif_custom_prompt.py` for the full code template.

---

## Judge Prompt from Evaluation Criteria

Use this path when the task's evaluation scores with an LLM judge (*Choosing a Reward Source* in `references/rlvr_reward_function.md`), so that RLAIF optimizes what that judge measures.

1. **Reward prompt from the evaluation rubric.** For a custom judge metric, start from its prompt in the `## Judge metrics` section of `<project-dir>/specs/metric_plan.md` (authored in Step 5 of `eval-criteria/references/metric-derivation.md`) and write the Option 2 prompt file from it: the same aspects, rating scale, and pass/fail boundary, with the inputs taken from the reward prompt's template variables. An aspect that needs an input those variables do not carry, such as the reference answer, cannot be judged during training: the agent leaves it out and says so. Code checks that the same criteria gates on become rubric items when a judge can check them, such as a required format. For a built-in LLM-as-Judge metric, write the prompt from the metric's definition in `model-evaluation/references/llmaaj-builtin-evaluation.md`; a builtin reward prompt that measures the same aspect (Option 1) can replace it only when step 3 can score with that prompt's template text.
2. **Judge.** A model from the allowlist ([Reward Model Options](#reward-model-options)) that is available in the run's region and at least as capable on the task as the model being trained; the evaluation judge's own model when the allowlist has it. The allowlist holds open-weight models, so the reward judge usually differs from the evaluation judge while RL optimizes the reward judge. Recommend the judge and the reward prompt and confirm them with the user.
3. **Self-test.** Score the four responses of Step 7 in `references/rlvr_reward_function.md` (excellent, partial, bad, gaming) for at least three training prompts with the judge and the reward prompt. They must come out in that order, and every reply must parse to a score. Outside training, call the judge with `aws bedrock-runtime converse --model-id <judge-model-id>` on each prompt rendered with the case's prompt and response, using the same inference settings on every call; leave out a setting the model rejects, such as a temperature. The result is one JSON object with `schema_version` (the value *Deriving the Reward from an Evaluation Scorer* in `references/rlvr_reward_function.md` gives under Self-test before registering), `passed` (true only when the order holds and every reply parses), and `cases`, each with `case_id`, `prompt_id`, `kind` (`excellent`, `partial`, `bad`, or `gaming`), `prompt`, `response`, `score`, and `parsed` (whether the reply parsed to a score); it has no named checks, and its version is the entry's. Record it as the `self_test` of an `analysis` / `tested` entry with `technique` `RLAIF`, `version`, and `spec` the reward-prompt file, through the run-log writer on stdin as a reward's self-test is recorded (*Deriving the Reward from an Evaluation Scorer* in `references/rlvr_reward_function.md`, Self-test before registering), never in a file. To rescore the same cases, read them from this entry (`run_log.py list --project-dir <project-dir> --id <tested entry id> --get self_test.cases`).
4. **Register and use it.** Register a custom prompt and pass it to the trainer as steps 2 and 3 of Option 2 describe; a builtin prompt is passed by name (Option 1).

---

## Notes

- `mlflow_experiment_name` and `mlflow_run_name` are optional but recommended for tracking.
- For continued fine-tuning from a previously trained model, pass a `ModelPackage` object as `model` instead of a base model string. See `continuous_customization.md`.
