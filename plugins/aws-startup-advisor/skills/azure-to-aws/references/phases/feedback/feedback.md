---
_phase: feedback
_title: "Feedback (Optional)"
_kind: sidebar
_requires_phase: discover
_input: "**/.phase-status.json"
_trigger: { _when: "the user opts in to providing feedback at a feedback sidebar" }
_fragments:
  - _id: collect
    _trigger: { _always: true }
    _file: phases/feedback/feedback-collect.md
_assemble:
  _file: phases/feedback/feedback-assemble.md
_produces:
  - { file: feedback.json, _when: "feedback-collect.md defines a question set and the user answered it (never while that fragment is wiring only)" }
  - { file: trace.json, _when: "feedback-collect.md defines a question set and the user answered it (never while that fragment is wiring only)" }
_interactive: true
_preconditions:
  - _check_phase_completed: discover
    _on_failure: _halt_and_inform
_postconditions:
  - _assert: "While feedback-collect.md defines no question set, this run wrote neither feedback.json nor trace.json, and that is the passing state: no file is required. Once it defines one and the user answered, feedback.json exists and is valid JSON"
    _on_failure: _warn_and_skip
  - _assert: "When trace.json exists, it contains no resource names, ARM resource IDs, subscription IDs, tenant IDs, file paths, or exact dollar figures"
    _on_failure: _warn_and_skip
---

# Sidebar: Feedback (Optional)

## Orientation

**Not available yet.** The sidebar is meant to ask five optional questions and build an
anonymized trace, but `feedback-collect.md` defines neither, so a run that loads this file
(a user who asks to give feedback) says so, asks nothing, and writes no file. The completion gate requires no file in that state, so the run ends with that one message: no `GATE_FAIL`, no `.gate-failures.json` entry, and `phases.feedback` is set to `"completed"`. This is a
**sidebar**: off-backbone, entered only by its `_trigger`, and it returns control rather
than advancing. It declares no `_gates` — feedback blocks nothing.

Resolving this sidebar means it was offered and dealt with. A decline still marks
`phases.feedback` as `"completed"`, so the migration can terminate cleanly. Whether
the user actually participated is a separate signal: `feedback.json` exists only if
they engaged.

Where the sidebar is offered is orchestration prose — see SKILL.md § Sidebar
Placement.

> **Plan-share links are GATED OFF.** The share landing page is not yet live (404).
> Do not offer, generate, or present a share link here.

## Status — skeleton (build step 1)

Wiring only: one fragment and an assembler. The question set and the trace builder
land alongside the fixtures work.

## Step: Run the sidebar

1. Run `feedback-collect.md`. Today it tells the user the feedback step is not available
   and collects nothing.
2. Run `feedback-assemble.md`. With nothing collected it writes nothing.
3. Return control. Do not advance `current_phase`.
