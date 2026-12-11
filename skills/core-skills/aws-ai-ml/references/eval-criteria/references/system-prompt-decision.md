# System Prompt Decision

Decide whether this evaluation needs a system prompt, author one if it does and the data doesn't
already carry one, and record the decision in the run log. The decision is meant to ensure a
fair comparison between base and finetuned models.

## Step 1: Read the data description

Use the description of the evaluation data you produced in the data inspection step, and its
profile `manifests/data_profile.json` if there is one.

**First, look for an instruction that is the same in every record.** The data description marks
each property `invariant` or `variable`. The instruction can sit in the system field or in the
user turn.

**The system field:**

- **Present and identical in every record** → the condition is `canonical` and that text is the
  prompt. Carry it **verbatim** to Step 5. Do not reword it, shorten it, or author a
  replacement. Record `in_data` as `system_field`, then ask the user whether anything needs the
  prompt in a system field, for example whatever calls the model sends it as a system message.
  Only the SageMaker Evaluation format carries a system field, so a yes means that format and the
  placement `system_turn`. Otherwise the placement is `folded_into_user`, and the transform moves
  the text to the start of the user turn.

  ⏸ Wait for the user. Then skip to Step 5.
- **Present but different across records** → it is part of the task input, not a fixed
  condition. Record `none` and skip to Step 5.
- **Absent from every record** → continue below.

**Then look at the user turn alone — is it self-describing?**

- **Self-describing** — the request states the task and the form of the answer, including every
  allowed label when the answer comes from a closed set: `"Summarize this ticket: …"`,
  `"Translate to French: …"`, `"Is this clause an indemnity? Answer Yes or No: …"`.
  - The same instruction in every record → the condition is `canonical` and that text is the
    prompt, taken verbatim. The rows already carry it: record `in_data` as `user_turn` and the
    placement as `folded_into_user`, and skip to Step 5.
  - Each record states its own task → the condition is `none`; skip to Step 5.
- **Bare input** — raw payload with no instruction: a document with no question, a sentence to be
  classified, a record to be scored. A request that names the task but not its allowed labels is
  bare input too. → continue to Step 2.

## Step 2: Ask what the caller sends

Ask the user whether, when this model is used in their project, the endpoint receives the raw
input as-is, or whether whatever calls the model prepends an instruction to each input.
Explain that this matters because the evaluation and training data need to reflect that choice in
the system prompt. If offering the prepended-instruction option as a concrete example, fill it in
with a one-line instruction for the task the data description shows, not a generic example. When
the caller prepends one, ask also whether it must be a system message. The default is the start of
the user turn. A system message means a system field, which only the SageMaker Evaluation format
carries, so tell the user that the evaluation format follows from that choice.

**When the rows ask for different tasks.** Explain to the user that the requests ask the model for different tasks, so
the system prompt has to vary with the task. If the conversation or `*_use_case_spec.md` already gives each task's instruction, use it. Otherwise ask whether the user has the task definitions, and if not, suggest one per task from the use-case spec and the sample and get approval. Ask also whether whatever calls the
model knows each request's task, since that is what selects the prompt.

⏸ Wait for the user.

## Step 3: Pick the condition

| Step 2 answer | Condition |
|---|---|
| Will send a fixed instruction | `canonical` — one fixed prompt, used in fine-tuning, in serving, and when evaluating both the base and the fine-tuned model |
| Will send bare input — cannot prepend one, or would rather not | `split` — the fine-tuned model gets the raw record; the base model gets the best prompt you can write |

**For `split`**, gate on whether a fine-tuned model is in plan and clarify what a comparison against a base model, if relevant given the context, would compare in one short sentence.

**If the user is not sure** explain in one short sentence why the base model needs a system prompt, and offer the two options with consequence:

- Apply to base model only → the comparison is between using a finetuned model without instruction vs a base model with instructions.
- Apply to both → direct comparison, but the model in production will expect a prepended instruction.

⏸ Wait for the user.

**When invoked from the iterative-SDG training loop, `split` is not available.** The loop
evaluates every model against one merged
evaluation file and renders its training rows with the same renderer, so the base model cannot be served a different prompt from
the fine-tuned model. Still ask Step 2 to learn what the caller sends, but resolve the condition to
`canonical` regardless of the answer: use the fixed instruction if the caller sends one, otherwise
author the best prompt you can write. Where that prompt sits (the system turn, or folded into the
user turn when the training recipe rejects a system turn) is decided at the plan's
**Derive evaluation contract** stage and recorded as the `prompt_placement` field of its
`derive-evaluation-contract` entry (`derived_config.prompt_placement` in the run's state view); the text is the same either way. A per-task prompt (Step 4)
is not available either, because the loop serves one prompt text to every row: when the rows hold
several tasks, tell the user that the loop cannot vary the prompt by task, and ask how to proceed.

⏸ Wait for the user.

## Step 4: Author the prompt

Skip this for `none`, and for a prompt Step 1 took verbatim from the data.

The prompt must be **self-contained**: a model that sees only the prompt and the user turn must
know what answer is expected, with no access to the data description, the profile, or any other
file. Name the task and the required output — the allowed values,
and the delimiter or structure the answer must use — and the list of allowed labels when
the answer comes from a closed set.

Take the output from two sources:

- **The format, from the data description.** If every sampled response ends after an `###`
  delimiter or wraps the answer in a tag, say so. A model prompted without that instruction has
  no reason to produce this format.
- **The labels, from `manifests/data_profile.json`.** When the target is a closed set of labels,
  list every key of `label_distribution.values`, decoded from its JSON key and spelled exactly as
  in the data (`"\"Yes\""` → `Yes`). The profile counts every row, so its list is complete; the
  data sample is not, so never take the list from the sample.
  - `other_labels` above 0 → the profile lists only the most frequent labels, so the target is
    not a set the prompt can enumerate. Describe the answer's form instead.
  - No profile, or `label_distribution` is `unknown` → ask the user for the full list of allowed
    labels before writing the prompt.

    ⏸ Wait for the user.

**A per-task prompt.** When the rows hold several tasks and the caller knows each
request's task, write one template and one entry per task instead of a single prompt:

- **The template** holds the text every task shares, such as the output format, and a
  `{{name}}` placeholder for each part that varies by task, such as `{{task_instruction}}` and
  `{{labels}}`. Every other character is literal, single braces included.
- **Each task's entry** fills every placeholder: the instruction the user gave or approved, and
  the task's labels, from its group's `values` in `label_distribution_by_group`, decoded and
  spelled as above. The `other_labels` rule applies to each group.
- **Each entry's key** is the task key's value as it appears in the rows, decoded from the
  profile's group key (`"\"nys_judicial_ethics\""` → `nys_judicial_ethics`).

When the caller does not know each request's task, no prompt can carry each task's instruction
and labels: tell the user, and ask how to proceed.

⏸ Wait for the user.

Any other property may go into the prompt only if **all three** hold:

- `data-inspection.md` marked it **invariant**.
- It constrains what the model **outputs**.
- It is checkable from the response text alone. A property no scorer can verify costs tokens on
  every call and buys no signal.

Everything else stays out: no examples, no reasoning instructions, no commentary on the data, and
no role or persona unless the user or the task's own instruction gives one.

**Where the prompt sits.** Put it at the start of the user turn (`folded_into_user`). Use the
system turn (`system_turn`) only when the user asked for a system field, in Step 1 or Step 2. The
evaluation format is then SageMaker Evaluation, the format that carries one.

When the user asks for a system field while a fine-tuning recipe in plan rejects a system turn
(`../../dataset-transformation/references/sagemaker_dataset_formats.md` § _Training Datasets_),
tell them that its training rows carry the prompt in the user turn, so the evaluation would place
it differently from training. Inside the iterative-SDG loop, the plan decides where the prompt
sits: record no placement.

## Step 5: Write the prompt file and record the decision

Write each prompt to its own file under the project's `specs/` directory, containing the prompt
text and nothing else — no heading, no quotes, no trailing commentary. Every consumer reads these
files verbatim.

- `specs/system_prompt.txt` — the prompt the fine-tuned model is served with. Write it for
  `canonical` only.
- `specs/base_model_prompt.txt` — the prompt written for the base model. Write it for `split`
  only.
- If `none`, do not write the file.

For a per-task prompt, each of these files holds the template, and
`specs/system_prompt_values.json` holds the entries: a JSON object mapping each task's key to an
object of placeholder name → text. Every template the decision names is filled from it.

The decision is the `system_prompt` field of the `derive-evaluation-criteria` decision entry, holding:

| Field | Value |
|---|---|
| `condition` | `none` \| `canonical` \| `split` |
| `prompt_file` | path to the fine-tuned model's prompt file, relative to the project directory. `null` for `none` and for `split` |
| `base_model_prompt_file` | path to the base model's prompt file — `split` only, `null` otherwise |
| `rationale` | one sentence: what Steps 1 and 2 found, and whether the prompt was taken from the data or authored |
| `placement` | `folded_into_user` \| `system_turn`. `system_turn` only when the user asked for a system field. `null` for `none` and inside the iterative-SDG loop |
| `in_data` | where Step 1 found the prompt text in the rows, so the transform does not add it a second time: `system_field` \| `user_turn`. `null` for a prompt you authored, for `none` and for `split` |
| `prompt_key` | per-task prompt only: the row field whose value selects the task's entry, as a dotted path. `null` otherwise |
| `prompt_values_file` | per-task prompt only: path to `specs/system_prompt_values.json`, relative to the project directory. `null` otherwise |
| `task_template_files` | optional list of paths, relative to the project directory, to files holding fixed task text that every row's user turn repeats (a label inventory, a hypothesis template, instruction variants). Omit it or leave it empty when there is none. Inside the iterative-SDG plan the leakage scans mask this text |

Read each file you referenced back and confirm its contents are the prompt you authored before
continuing. For a per-task prompt, also confirm that every task in the profile has an entry and
that every entry fills every placeholder of each template.

Then:

- Put one sentence naming the condition in the criteria's `Description` — the entity has no
  field for the prompt itself.
- Return to `../overview.md`, which carries `condition` into its Step 5 approval summary.

If the user asks for the same model measured both with and without the prompt, tell them that is
two dataset variants and two runs before agreeing to it.
