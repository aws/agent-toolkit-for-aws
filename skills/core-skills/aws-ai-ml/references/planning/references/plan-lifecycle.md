# Plan Lifecycle and Execution

Load this reference when the user is ready to review a detailed plan. It owns plan presentation and approval, optional persistence and project association, execution handoff, revision, and completion.

An eval dataset construction run reads only step 4 below, for the `AGENTS.md` section it writes: it follows `references/eval-dataset-construction-plan.md` from the gate in `../overview.md` and records its own `approve-plan` entry at its plan gate. § Task execution does not apply to it either: the opening of its plan says how it keeps `PLAN.md` current.

## Detailed plan approval

Present the user-facing numbered plan without internal reference annotations and ask the user to approve or revise it. If the user requests changes, update the plan and ask for approval of the revised version. A revised plan keeps every task the user asked for and names each task it removed or replaced since the version the user last saw, so a change is approved knowingly. A time or spend limit the user set for the run bounds every task: a task whose default exceeds it is sized to fit, and the plan shows the figure. If the user asks to change the plan without saying what, suggest about three changes to the proposed tasks, each with a one-line reason drawn from the user's goal or data, and ask the user to choose any of them or describe their own. ⏸ Then update the plan with their choice and ask for approval of the revised version. Do not ask them to reconfirm an approach they already accepted.

Plan review is a required decision checkpoint: after presenting the numbered plan, wait for the user to approve it or request changes. Asking whether to start the first task does not approve the plan and MUST NOT start that task. A plan response with no approval question is incomplete. When the project directory is already known and has an `AGENTS.md`, say with the plan that approving it also appends the section from § Plan persistence step 4 to that file.

After approval, proceed with the plan whether or not the user uses a SageMaker Project.

## Plan persistence and project setup

When the approved plan is first saved:

1. Load `../../directory-management/overview.md` to reuse or establish the working directory.
2. Reuse the active SageMaker Project when one exists. Otherwise, load `../../projects/overview.md`; that reference owns project-name confirmation, creation, and project metadata.
3. Append the approved task list to `PLAN.md`, preserving any existing metadata header.
4. Write the project's `AGENTS.md`, which agent hosts load at the start of a session, so any agent that opens the project goes to its plan. When `<project-dir>/AGENTS.md` does not exist, create it with the section below. When it exists, append the section below to the end of it unless it already has the section, and leave the rest of the file unchanged; the plan approval covered this append.

   ```markdown
   ## SageMaker project

   This project's plan is `specs/PLAN.md`. You MUST read it at the start of EVERY task, before you choose what to do next, and mark a finished task done before you start the next one. Follow the instructions at its top.
   ```

5. Record the plan approval as the first run-log entry (`../../directory-management/overview.md` § *Run Log*): `python3 <skill-root>/references/directory-management/scripts/run_log.py write --project-dir <project-dir> --kind approval --step approve-plan --iteration 0 --status approved --field plan_name='"<plan>"'`, with the plan template's name as `plan_name`. The approval exists before the project does, so it is the first run-log entry.

Planning coordinates this sequence but does not define project fields or create the project itself.

## PLAN.md ownership

`PLAN.md` may contain two sections with different owners:

- An optional metadata header above the numbered task list. The capability that writes a metadata entry owns its fields. Planning MUST preserve the entire header and MUST NOT enumerate, rewrite, or remove its keys.
- The numbered task list, owned by planning.

Write the task list under `## Steps`, below the top block. If `PLAN.md` already contains metadata but no task list, append `## Steps` with the task list, then `## Notes`, after the metadata. Put the plan file's opening `Keep PLAN.md current` sentence directly above `## Steps`; a plan written without a template gets the sentence shown here.

`PLAN.md` has exactly three parts, in this order: the top (title, metadata header, the `Keep PLAN.md current` sentence), `## Steps`, and `## Notes`. Do not add other `##` sections. Inside `## Steps`, a `###` heading may group tasks.

```markdown
# Plan

<!-- Optional metadata written by other capabilities. Planning preserves it unchanged. -->

Keep `PLAN.md` current: you MUST re-read it at the start of EVERY task, then record each task's status (⬜ not started, 🔄 in progress, ✅ completed) and, under the task, the `id` of every `run-log.jsonl` entry it produced. Mark a task ✅ the moment it is done, before you read anything for the next task.

## Steps

1. ⬜ **[Task name]**: [Description]. _(Capability: references/[capability]/overview.md)_
2. ⬜ **[Task name]**: [Description]. _(Capability: references/[capability]/overview.md)_
   - Run log: [run-log entry id], [run-log entry id]
3. ⬜ **[Task name]**: [Description]. _(Capabilities: references/[capability]/overview.md, references/[capability]/overview.md)_
   - Output: [path or S3 URI]

## Notes
```

A composite task (one a plan file gives several capabilities) lists every capability reference, as task 3 shows.

Every task MUST be one line, with nothing before the number: the number, one status marker, the task name in bold, then its description and routing note as the plan file gives them. For example:

`N. ⬜ **Task name**: Description. _(Capability: references/[capability]/overview.md)_`

- Number tasks with whole numbers (`4.`, `5.`, never `4a.`), and write them only under `## Steps`, never inside a code fence. Don't put a task in a sub-bullet or under any heading other than `## Steps` and a `###` group inside it.
- Put exactly one status marker, from the `Keep PLAN.md current` sentence, before the bold name. No other marker.
- Under a task, write only `- Run log:` (the `id` of every `run-log.jsonl` entry it produced) and `- Output:` (files no run-log entry names). These lines never carry a marker. Put everything else in `## Notes`.
- When work is added or split mid-plan, such as parallel candidates or a side task the user asks for, add each piece as its own numbered task and renumber the tasks after it. Adding a task is a plan revision (*Plan revision and resume*, below).
- Re-read `PLAN.md` immediately before every write to it. Another session may have edited it since you last read it.

## Environment and region checks

Environment setup is independent of project association and is not a visible user plan step. Before the first task that requires AWS access, follow `../../sdk-getting-started/overview.md` for region, endpoint, role, and required SDKs.

This is the one place the region is checked before execution. For a plan containing fine-tuning or any data preparation skill (synthetic-dataset-generation, dataset-quality, dataset-transformation, auto-labeling), check the configured region immediately before execution:

```bash
python3 -c "import boto3; print(boto3.session.Session().region_name)"
```

- If the result is `None`, sdk-getting-started obtains the region later; continue.
- If a region is present, check it against `region-availability.md`:
  - **Fine-tuning.** If the region does not support serverless model customization, continue: the fine-tune step's compute selection (`../../finetuning/references/compute-selection.md`) offers serverful when it is eligible. Stop and use the blocking message from `region-availability.md` only when compute selection reports that neither path is eligible.
  - **Data preparation only.** If the region does not support data preparation skills, STOP before any job and use the pure data preparation blocking message from `region-availability.md`.
  - **Both fine-tuning and data preparation.** If the region supports serverless model customization but not data preparation skills, use the step-exclusion message from `region-availability.md`, remove every data preparation step from `PLAN.md`, and continue with the fine-tuning path.
  - Otherwise the region supports everything the plan needs; continue.

## Task execution

For each task:

1. Re-read `PLAN.md`, then mark the task 🔄 while preserving any metadata header.
2. Load every capability reference recorded for the task in `PLAN.md` before doing any work. Do not perform the task from general knowledge.
3. Follow that reference's workflow and checkpoints.
4. When the task completes, mark it ✅ and record its run-log entry IDs and untracked output paths before starting the next task.
5. Confirm completion and continue to the next task.

An asynchronous human-review task remains 🔄 until the review completes.

## Plan revision and resume

- If the user asks to change the plan, or changes the goal during execution, keep completed tasks unchanged and revise only the remaining tasks:
  - If the request says what to change, show only the tasks that change (each removed or replaced task named, as § Detailed plan approval says) and the effect on later tasks, and ask the user to apply it or keep the current plan. ⏸
  - If it does not, suggest about three changes to the remaining tasks (skip, redo, reorder, or add a task), each with its effect on later tasks and a one-line reason drawn from results so far or the user's goal. Ask the user to choose any of them, describe their own, or keep the current plan. ⏸
  - Write the chosen changes to `PLAN.md` and continue with the next not-started task.
- When resuming, read the metadata header, task statuses, and run log before deciding what remains.
- Reuse completed outputs. Do not rerun a completed task unless the user asks or its output is invalid.

## Completion

When all tasks are complete, summarize the result and ask what the user wants to do next. A new goal returns to planning and does not alter the completed plan.
