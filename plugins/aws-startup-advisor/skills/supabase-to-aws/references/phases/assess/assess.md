# Phase 1: Assess

**Phase 1 of 4**: discover the Supabase source read-only, run the intake, decide the migration approach, compare costs, and get the user's explicit confirmation of the plan.

> **HARD GATE: Assess before Mobilize.** Do not load `references/phases/mobilize/mobilize.md` or any later phase file, create any AWS resource, or change any application code until the user has confirmed the plan in step A5 **and** `$MIGRATION_DIR/.phase-status.json` records `phases.assess` as `"completed"`. If the user asks to skip the intake, refuse briefly and run it. A `preferences.json` that was not produced by an actual run of A2 does not count.

Assess is the mandatory intake flow (Steps 0 to 4: verify MCP servers, source details, application details, target details, confirm the plan) joined to the Assess phase decisions. Auto-discover as much as possible. Only ask the user for what cannot be inferred. Present what was found, ask for confirmation, then proceed.

## Steps

| Step | What | Load | Output |
| ---- | ---- | ---- | ------ |
| A0 | Behavioral rules (PF1) | `references/shared/behavioral-rules.md` | Rules in force for every phase |
| A1 | Preflight and auto-discovery (PF2 to PF6, D1 to D14) | `phases/assess/assess-discover.md`, `references/shared/discovery-queries.md` | `source-inventory.json` |
| A2 | Intake (Q1 to Q12, Q14 to Q18, and PF7 in Batch 2 after Q8) | `phases/assess/assess-clarify.md`, `references/shared/intake-catalog.md` | `preferences.json` |
| A3 | Decisions and compatibility | `phases/assess/assess-decisions.md`; only the needed sections of `phases/assess/assess-analysis.md` | `decision-summary.md` (draft) |
| A4 | Cost analysis (mandatory) | `phases/assess/assess-cost.md` | `cost-estimate.json` (six-option cost comparison) |
| A5 | Plan report and confirmation gate | `phases/assess/assess-confirm.md`, `references/shared/report-template.md` | `decision-summary.md` (final), `migration-plan.html`, `migration-plan.md`, the user's choice to confirm, save, or adjust, and `run_mode` |

Run the steps in order. Do not skip A4: the cost analysis is a required deliverable of this phase even when the user does not ask for it.

## Context budget

Load one step's files at a time. The three `assess-*` source files total about 700 lines, so load them per step (A3 reads `assess-decisions.md`, then only the `assess-analysis.md` sections that D1 to D14 results make relevant; A4 reads `assess-cost.md`). Do not keep a finished step's files in working context. Carry forward only the written artifacts. One exception in A2: the Q2 wording is in `assess-cost.md` Step 1 and the Q11 capacity thresholds are in `assess-decisions.md` Decision 6, so read only those two sections at the question and nothing else of either file.

## State

On entry (when an earlier run exists, only after the user chose a new run in the Cold start question in `SKILL.md`), create `$MIGRATION_DIR` (`.migration/<MMDD-HHMM>/`) and its `.gitignore` containing a single line `*` (so the whole run directory, including that file, stays out of version control), then write `.phase-status.json` with `migration_id` (the folder name), `last_updated`, `current_phase: "assess"`, and `phases.assess: "in_progress"` (shape in `references/shared/README.md`). Refresh `last_updated` on every state change. If a `.migration/` run exists, A2 handles the prior-run check (reuse or start fresh).

## Exit

Assess is complete only when all of these are true:

- The Validation Checklist in `references/shared/intake-catalog.md` passes.
- The plan files `migration-plan.html` and `migration-plan.md` were written and passed the validator in `--mode confirmed`.
- The user explicitly confirmed the plan in A5 (choice [A]).
- `run_mode` is `decide_and_execute` in `.phase-status.json`. Fast Path or Full Path is recorded as `decisions.path_mode` in `preferences.json`, not in `run_mode`.

Then set `phases.assess` to `"completed"` and `current_phase` to `"mobilize"`, and follow the next-phase rule in `assess-confirm.md` (Full Path: load Mobilize. Fast Path: follow the Fast Path steps in `assess-confirm.md`).

If the user chooses [B] (save the plan and stop), Assess is not complete. Set `run_mode` to `decide`, keep `current_phase` at `assess` and `phases.assess` at `in_progress`, leave the other phases `pending`, take no AWS or code action, and end the turn. On the next invocation with that state, do not redo A1 to A4: re-validate the saved plan and show the gate again (resume rule in `assess-confirm.md`). The HARD GATE above still applies until the user chooses [A].

## Deliverables

The deliverables list, success criteria, and timeline of the Assess phase are in `phases/assess/assess-cost.md` (§ Deliverables, § Success Criteria, § Timeline).
