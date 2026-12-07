---
_assemble: assemble-feedback
_of_phase: feedback
_reads:
  - collect (fragment contribution)
_produces:
  - { file: feedback.json, _when: "the assembler's link re-check passes" }
---

# Feedback — Assemble

> **Assembler unit.** The single creator of the sidebar artifact. See `feedback.md`
> for how it is composed into the sidebar.

Writes `$MIGRATION_DIR/feedback.json` from the URL the collect fragment showed:

```json
{
  "timestamp": "<ISO 8601>",
  "skill": "azure-to-aws",
  "survey_url": "<the URL shown to the user>",
  "phases_completed_at_feedback": ["<completed phases>"]
}
```

Before writing, re-check the link boundary against the URL itself rather than trusting
the fragment that built it: the query string holds exactly `ide`, `version`, `skill`,
and `phase`, and each value matches `[a-zA-Z0-9._~-]+`. If it does not, write no file,
tell the user that no feedback was recorded, and ask for nothing: no re-run and no
second offer. The sidebar's completion gate requires `feedback.json` only when the
re-check passed, so this path passes it, and `SKILL.md` sets `phases.feedback` to
`"completed"` either way.

The file records that the link was shown. It never holds the user's answers, which
exist only in the form.

## Status — implemented

Writes `feedback.json` after the link-boundary re-check.
