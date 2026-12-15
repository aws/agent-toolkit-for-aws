# Planning

Planning turns a user's AI/ML goal into an appropriate end-to-end workflow and guides it through approval and execution. It uses an existing plan when one fits and adapts or constructs one when needed.

**Eval dataset construction gate (check first).** When the deliverable is an evaluation or test dataset built from the user's own files, tables, documents, traces or logs, or from a public benchmark or dataset they name (not a split, filter or format conversion of a dataset the user already has: `../dataset-transformation/overview.md`), read only `references/eval-dataset-construction-plan.md` and follow it instead of the flow below:

- The data preparation region gate still applies, with the rules of `references/region-availability.md`: in a region without data preparation skills, the run stops before any job with the pure data preparation blocking message.
- It does not use the Available plans table or *How a plan is formed*: it writes its own task list into `PLAN.md` and the project's `AGENTS.md` (`references/plan-lifecycle.md` § Plan persistence and project setup, step 4) and starts in the same response, except where its § *Task List* says otherwise (a project name it must propose); its `approve-plan` entry is recorded at its plan gate (G1).
- Its plan gate (G1) is the plan review, and its `freeze-dataset` entry is its report.

**No evaluation dataset.** When a plan scores a model and the user has no evaluation or held-out test set, and no single dataset the split rule below can carve one from, offer to build one first through the eval dataset construction gate above, from their own files, tables, documents, traces or logs or a public benchmark or dataset they name. It runs in a project folder of its own; once it freezes, continue this plan with the registered dataset as its evaluation dataset.

## Available plans

Plan names and files are internal routing scaffolding. Use them to choose and build the workflow, but do not expose their names, filenames, or capability-reference names in the initial user response.

| Plan | Use when | Planning needs to know | Routing guidance and constraints | End state |
|---|---|---|---|---|
| [Evaluate first](references/evaluate-first-plan.md) | The user has a use case but no validated model, wants to compare models, wants to reduce production cost, or is considering fine-tuning without a baseline. | The user's goal and quality bar, whether representative evaluation data exists, any named candidates or existing production model, and whether deployment is part of the goal. Model-selection Step 3B builds one live catalog of SageMaker and Amazon Bedrock options, shows each exact model in the table of each hosting option it has, and records one chosen hosting route per shortlisted model; a frontier model the user already calls can join the shortlist. | The recommended default when the path is not explicit. A fine-tuning request does not by itself skip evaluation. For cost reduction, baseline the production model and compare cheaper models or hosting configurations against the same bar; see `evaluate-first-plan.md`. | A validated candidate plus a decision to deploy, improve, fine-tune, compare more models, or stop. |
| [Direct fine-tuning](references/model-customization-plan.md) | The user already evaluated the base model, explicitly chooses to skip a baseline after hearing the tradeoff, or returns from an evaluate-first decision ready to train. | The selected or eligible model, the supported technique or task shape, the available training and evaluation data, and the existing quality bar when one exists. | Treat the completed evaluation as the decision. The technique reference (`../finetuning-technique/overview.md`) selects the technique. A user who asks how to improve an evaluated model goes to next-step-recommender in standalone mode (`../next-step-recommender/overview.md`); its `train` handoff goes to finetuning-technique, the skill of the evaluate-first plan's **Select Finetuning Technique** step. See `model-customization-plan.md`. | An evaluated custom model, optionally ready for deployment. |
| [Deploy a base model](references/deploy-base-model-plan.md) | The user wants to deploy a catalog model without training, whether they named a model or need help selecting one. | Whether a model is already selected, whether the user wants evaluation before launch, the deployment constraints, and the evidence already available. | Routes named-model deployments, with or without evaluation. When the user needs a model selected, model-selection shows the Step 3B shortlist and asks which models to evaluate while the plan keeps its evaluation steps, or which one model to deploy when the user declined them; the choice is asked, never inferred, and a rendered form marks no option recommended or pre-selected (`../model-selection/overview.md` Routing Rules 1 and 3). A model Bedrock already hosts that the user only wants to call is not a deployment; use the `model-deployment` reference's Bedrock-hosted model case without a plan. | A working endpoint. |
| [Prepare a dataset](references/dataset-composition-plan.md) | The user's goal is to generate, import, evaluate, or transform data without training a model. | The desired dataset outcome, source data or generation need, quality requirements, and intended downstream consumer. | Use the input-output contracts to include only the capabilities required for the requested dataset outcome. | A validated and, when requested, registered dataset. |
| [Label a dataset](references/auto-labeling-plan.md) | The user wants a dataset labeled and more than the labels: review of the uncertain rows, a spot-check, a score per label, a data-quality or transformation step around the labeling, further passes, or training on the labels; or a labeling run configuration they hand in. | The unlabeled data, the labeling spec or the need to draft one, any labeled seed, and what happens to the labels next. | Use `references/auto-labeling-plan.md`. A request that needs only the labels, or one operation on a spec or on existing labels, goes to the `auto-labeling` reference directly, not a plan. When the user also wants to train, this plan runs first and hands the labeled dataset to the training path. | A labeled dataset with a held-out accuracy report, the reviewed rows folded in, and, when requested, a registered dataset. |
| [Eval dataset construction](references/eval-dataset-construction-plan.md) | An evaluation or test dataset built from the user's own data or from a public benchmark or dataset they name. | The sources and what the set is for. | Entered by the gate above. | A qualified, frozen and registered evaluation dataset, recorded by its `freeze-dataset` entry. |

## Choosing, adapting, and presenting a plan

### How a plan is formed

Check these in order and use the first that applies:

1. **A plan is already active:** keep its completed steps and revise only the remaining work.
2. **Simple bounded request:** no formal plan. Route directly to the owning capability reference.
3. **A plan in the table matches:** use the plan whose **Use when** best fits the goal, load only that plan file and [input-output-contracts.md](references/input-output-contracts.md), and adapt it to the user's specific needs.
4. **No plan fits:** load [input-output-contracts.md](references/input-output-contracts.md) and build one end-to-end workflow from the available capabilities.

If you adapt a matching plan (step 3) or build a new one (step 4), you MUST load [input-output-contracts.md](references/input-output-contracts.md) before recommending a direction. Use its prerequisites and restrictions to decide which steps can be reused, added, removed, or reordered.

A goal that needs a step no capability in [input-output-contracts.md](references/input-output-contracts.md) covers (for example, a preprocessing step before fine-tuning) is still an adapted plan, not a separate best-effort answer. Keep the plan for the rest, include that step as a best-effort step, tell the user it is not from a validated workflow, and load the contracts as the rule above says.

### Routing signals

- **Which models to use.** When the user wants to know which models to use, read `../model-selection/overview.md` before the reply, with a plan and without one. The Routing Rules and Step 3B of that file apply to a best-effort answer too.
- **Retrieval from a Knowledge Base asked for up front** ("evaluate my model with my knowledge base", "would retrieval help before I fine-tune?") → the evaluate-first plan, with its **Evaluate with a Knowledge Base** step planned after the baseline evaluation ([evaluate-first-plan.md](references/evaluate-first-plan.md) § *Retrieval from a Knowledge Base*). A model that already has a baseline evaluation needs no plan: route to `../rag/overview.md`.

### Tips when creating the plan

- Reuse confirmed artifacts and completed work instead of repeating steps.
- Don't ask what you already know: check conversation history and project files before asking the user.
- Add a conditional branch only when later evidence decides which path is useful. Do not add every optional capability up front.
- If the user explicitly chooses another supported path, explain any material tradeoff once and honor the choice.

### Rules every plan follows

- **Keep template tasks separate.** When a plan file matches, keep each necessary task under its template name as its own numbered task. Tailor its description and omit a task whose output already exists, but do not compress the template into a few broad phases. In a plan formed from the plan table, each task has exactly one capability: **Define Use Case** is not **Define Evaluation Criteria**, and **Evaluate Dataset** is not **Transform Dataset**. Two cases are exempt: the eval dataset construction plan keeps its own task list, and **Fine-Tune and Evaluate (pipeline run)** is the one step that `../pipelines/references/wiring.md` § Deciding to compose owns. If a task is not needed, omit it; do not merge it into another task.
- **Split a single dataset before its first consumer.** When the plan evaluates or trains and the user has one dataset with no existing splits, include a dataset-transformation split step (train / eval, plus test when a held-out test score is wanted) before the first evaluation, fine-tuning, or hyperparameter-optimization step, including a base-model baseline, and before the format conversion. Skip it when the user brings pre-split data.
- **Keep the dataset-quality check on a plan-generated dataset.** When a step generates a dataset that a later step uses to score or train a model, keep the dataset-quality check between them. It is not an optional tailoring step, and approving or editing the plan does not remove it; drop it only if the user explicitly declines that check. It does not apply when the generated dataset is the deliverable and no model consumes it (the dataset plan's "Generate only" variation).
- **Exclude region-unsupported skills.** If the Region gate flagged data preparation as unavailable for the user's region, exclude every data preparation step from the generated plan. Only include steps that will actually run.
- **Fine-tune and evaluate run as one pipeline** when `../pipelines/references/wiring.md` § Deciding to compose, "A fine-tune and its evaluation" says they do. The two are then one plan step, "Fine-Tune and Evaluate (pipeline run)".
- **Pipelines:** Other plan steps run interactively. `../pipelines/overview.md` says when a run of steps becomes one SageMaker Pipeline instead.

### Conversational default

For a new multi-step goal, the default is to establish direction before presenting the full plan. A useful response usually acknowledges the goal, recommends an approach with a brief reason, and invites the user to agree or adjust it. Do not make the detailed plan wait on answers to your questions; open questions can be listed with the plan.

When the direction is the evaluate-first plan, the reply also says in one clause, as a statement, that retrieval from a Bedrock Knowledge Base can be tested too, as in the example below. Ask nothing about Knowledge Bases now: the plan checks for one at its Decision Gate ([evaluate-first-plan.md](references/evaluate-first-plan.md) § *Retrieval from a Knowledge Base*).

Only ask questions that change the plan: a question is in scope when its answer selects a different workflow or step. Ask one question at a time, and avoid generic or out-of-domain questions. Execution details can wait until the selected capability needs them, unless one decides whether the workflow is supported. If something is unclear, ask one natural question rather than a list.

Use judgment rather than following a fixed script. It can be better to ask a routing question first, present a detailed plan immediately when the user asks for one or has already chosen the approach, or respond another way when the context makes that more helpful.

Keep internal plan names, filenames, capability-reference names, skill instructions, project setup, and execution mechanics out of user-facing prose, including brief messages between tool calls, unless they are useful to the user.

Example default:

> I can help with that. I recommend evaluating a small set of candidates on representative examples first, so we can see which model meets your quality, latency, and cost needs before deploying anything. If none meets the bar, we can use the results to choose the most useful improvement. If you have a Bedrock Knowledge Base, I can also test retrieval from it. Does that direction work for you?

### Continuing the conversation

When the user agrees with a direction, chooses an approach, or asks for the plan, present the detailed plan before starting any step, even if some of your questions are still unanswered.

## Region gates

Fine-tuning region support does not gate the plan: an unsupported serverless region is handled at execution time by the fine-tune step's compute selection (see *Additional information*). Data preparation has a hard region gate.

- **Data preparation region gate (check FIRST).** If the user's request involves any data preparation skill (synthetic-dataset-generation, dataset-quality, dataset-transformation, auto-labeling), AND their region is already known (stated in their message, or stored in conversation context from a prior sdk-getting-started run), check it against the supported regions in `references/region-availability.md`:
  - **If the request involves data preparation only** (maps to `dataset-composition-plan.md` or `auto-labeling-plan.md`) and the region does NOT support data preparation skills, STOP immediately. Do NOT generate any plan. Instead, tell the user the pure data preparation blocking message from `references/region-availability.md` (substituting their region).
  - **If the request involves both fine-tuning and data preparation** (maps to `model-customization-plan.md` or `evaluate-first-plan.md`) and the region supports serverless model customization but NOT data preparation skills, tell the user the step-exclusion message from `references/region-availability.md` (substituting their region), and exclude every data preparation step from the generated plan (see *Rules every plan follows* → **Exclude region-unsupported skills**).
- The execution-time region check, for both fine-tuning and data preparation, is in [plan-lifecycle.md](references/plan-lifecycle.md) § *Environment and region checks*.

## Plan format and execution handoff

Before presenting any detailed plan, whatever prompted it (the eval dataset construction gate above excepted), you MUST read [plan-lifecycle.md](references/plan-lifecycle.md) in this conversation, and for an adapted or custom plan confirm you have loaded input-output-contracts.md. The lifecycle file owns plan presentation and approval, optional persistence and project association, execution handoff, revision, and completion.

Present one flat plan containing only the steps needed for the stated goal. Keep each item at capability level, combine implementation detail that the capability's reference will settle, and give the plan a clear end state.

A plan names no base model and no technique: `model-selection` picks the model from the live catalog and `finetuning-technique` picks the technique, so the plan, its introduction, and the reply around it name no model, model family, model size, or technique. Read `../model-selection/overview.md` before the reply names a model, model family, or architecture (a model the user named is the exception: the plan uses the user's words for it). A technique task names the `finetuning-technique` reference and no technique; when the user named a technique, the task names it as the user's choice, which the reference validates. The example task line: `**Select Fine-Tuning Technique**: the reference recommends a technique for your data, and you confirm it.`

User-facing plan:

```text
Based on what you've described, here's what I propose:

1. **[Task name]**: [What this accomplishes for the user.]
2. **[Task name]**: [What this accomplishes for the user.]
3. **[Task name]**: [What this accomplishes for the user.]

Does this plan look right, or would you like to change anything?
```

Plan files name each step's capability. After approval, record each task's capability reference in `PLAN.md` as `references/<capability>/overview.md` from the `aws-ai-ml` skill root, so execution remains deterministic; [plan-lifecycle.md](references/plan-lifecycle.md) shows the format, including a composite task's several capabilities. Leave these labels out of the user-facing plan.

## Additional information

- Use the Restrictions column of [input-output-contracts.md](references/input-output-contracts.md) to surface decisions that constrain downstream options. Do not ask the user to select a model during planning; the model-selection reference owns that decision.
- If a fine-tuning region is already known, read [region-availability.md](references/region-availability.md). An unsupported region does not stop the plan: the fine-tune step's compute selection (`../finetuning/references/compute-selection.md`) offers serverful when it is eligible. Stop and use the blocking message from `region-availability.md` only when compute selection reports that neither path is eligible. The execution-time check is in [plan-lifecycle.md](references/plan-lifecycle.md) § *Environment and region checks*.
- A SageMaker Project ask is not a plan: follow `../projects/overview.md` Step 1 first (`../../SKILL.md` § Rules, *SageMaker Projects — Read the projects reference before answering a project ask*). A plan that includes project setup still loads `../projects/references/project-lifecycle.md` for that step; [plan-lifecycle.md](references/plan-lifecycle.md) § *Plan persistence and project setup* coordinates it.
- Before the first task that requires AWS access, `sdk-getting-started` runs for region, endpoint, role, and required SDKs; it is not a visible user plan step, and [plan-lifecycle.md](references/plan-lifecycle.md) § *Environment and region checks* owns the execution-time check. This is the plan's verified-environment prerequisite in [input-output-contracts.md](references/input-output-contracts.md).
- Follow the approval checkpoints in the root `aws-ai-ml` skill. The numbered plan requires approval before execution. When the agent discusses the approach separately, user agreement is the earlier alignment checkpoint.

## Out of Scope

The following are supported by SageMaker and AWS but do not have a validated workflow in this reference. If the user's request matches one of these, let them know and proceed with best-effort guidance using general AWS knowledge:

- DPO, on any path: preference-pair data preparation has no validated workflow (Out of Scope in `../finetuning-technique/overview.md`). For chosen/rejected pairs, recommend SFT on the preferred responses.
- CPT, MTRL, or PPO, on any path: technique selection has no validated workflow for them.
