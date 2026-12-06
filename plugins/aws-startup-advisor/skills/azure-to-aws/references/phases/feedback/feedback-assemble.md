---
_assemble: assemble-feedback
_of_phase: feedback
_reads:
  - collect (fragment contribution)
_produces:
  - { file: feedback.json, _when: "feedback-collect.md defines a question set and the user answered it (never while that fragment is wiring only)" }
  - { file: trace.json, _when: "feedback-collect.md defines a question set and the user answered it (never while that fragment is wiring only)" }
---

# Feedback — Assemble

> **Assembler unit.** The single creator of both sidebar artifacts. See `feedback.md`
> for how it is composed into the sidebar.

**Does nothing yet.** `feedback-collect.md` defines no question set and no trace builder,
so there is no contribution to assemble: write neither `feedback.json` nor `trace.json`,
and do not build either by hand. The sidebar's completion gate requires
neither file while the fragment is wiring only, so the sidebar completes without them.

Once the fragment collects something, this unit is meant to finalize `feedback.json` and
`trace.json`, then re-check the anonymization boundary against the produced trace rather
than trusting the fragment that wrote it. A leak found there fails the sidebar's
postcondition; because the action is `_warn_and_skip`, the migration continues without
the trace rather than shipping it.

## Status — skeleton (build step 1)

Wiring only; the re-check implementation lands alongside the fixtures work.
