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
  - { file: feedback.json, _when: "the assembler's link re-check passes" }
_interactive: true
_preconditions:
  - _check_phase_completed: discover
    _on_failure: _halt_and_inform
_postconditions:
  - _assert: "feedback.json exists and is valid JSON; or the assembler's link re-check failed, it wrote no file and told the user that no feedback was recorded, which also passes"
    _on_failure: _warn_and_skip
  - _assert: "No file is required when the re-check failed: that path ends with phases.feedback completed and no prompt to re-run"
    _on_failure: _warn_and_skip
  - _assert: "When feedback.json exists, its survey_url carries only the ide, version, skill and phase parameters — no resource names, ARM resource IDs, subscription IDs, tenant IDs, file paths, or dollar figures"
    _on_failure: _warn_and_skip
---

# Sidebar: Feedback (Optional)

## Orientation

Gives the user a link to a three-question feedback form in their browser. It asks
nothing in chat and builds no usage trace: the link carries four values (editor, plugin
version, skill, last completed phase) and nothing else. This is a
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

## Status — implemented

One fragment that presents the survey link and an assembler that writes
`feedback.json`.

## Step: Run the sidebar

1. Run `feedback-collect.md`. It builds the survey link and shows it to the user.
2. Run `feedback-assemble.md`. It re-checks the link and writes `feedback.json`.
3. Return control. Do not advance `current_phase`.
