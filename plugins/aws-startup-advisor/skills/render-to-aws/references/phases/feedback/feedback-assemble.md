---
_assemble: assemble-feedback
_of_phase: feedback
_reads:
  - collect
_produces:
  - feedback.json
---

# Resolve feedback

Snapshot `current_phase`, `run_mode` presence/value, all backbone phase statuses, and generated-file digests before reading feedback outputs.

On success, require `feedback.json`. Re-run the collector's link check: `survey_url` carries exactly the four parameters `ide`, `version`, `skill`, and `phase`, each sanitized, and the file holds no answers or free text. Then update `.phase-status.json` by read-merge-write: set only `phases.feedback: "completed"` and `last_updated`. Re-read state and prove the snapshot fields are unchanged.

On collection, validation, or write failure, delete no pre-existing file and patch no output. Surface a concise recoverable message, set only `phases.feedback: "completed"` and `last_updated`, and prove `current_phase`, `run_mode`, recommendations, and generated artifacts are unchanged. Feedback failure never changes the Done-versus-Generate decision and never blocks completion.

Return control to `SKILL.md`. Do not emit a backbone handoff, advance a phase, trigger Generate, rerank recommendations, or offer feedback again.
