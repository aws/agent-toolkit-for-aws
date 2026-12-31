---
_fragment: collect
_of_phase: feedback
_contributes:
  - survey link (the URL shown to the user, for feedback.json)
---

# Feedback — Collect

> **Fragment unit.** See `feedback.md` for how it is composed into the sidebar.

Gives the user a link to a three-question feedback form. The questions live in the
browser form. Do not ask feedback questions in chat, and do not build, display, or ask
the user to paste a usage trace.

## Build the link

Build the link from exactly four query parameters. They are the only data the link
carries:

- `ide`: the host. `claude-code` when the `CLAUDE_CODE` environment variable is set,
  `cursor` when `CURSOR_TRACE_ID` is set, `kiro` in a Kiro agent context, otherwise
  `unknown`.
- `version`: the `version` field of `$PLUGIN_ROOT/.claude-plugin/plugin.json`, or `0.0.0`
  when it cannot be read.
- `skill`: always `azure-to-aws`.
- `phase`: the last completed backbone phase in `.phase-status.json`: `generate` when
  `phases.generate` is `"completed"`, otherwise the latest of `estimate`, `design`,
  `clarify`, `discover` marked `"completed"`.

Sanitize every value to the characters `[a-zA-Z0-9._~-]`. Store them as `$IDE_TYPE`,
`$PLUGIN_VERSION`, and `$LAST_PHASE`.

**The four-parameter rule is a hard boundary, not a best effort.** Add no other
parameter. The link never carries resource names, ARM resource IDs, subscription or
tenant IDs, file paths, dollar figures, or anything the user typed. Azure raises the
stakes here relative to the sibling skills, because an ARM resource ID embeds the
subscription ID and the resource group name in a single string.

## Show the link

Output only this, with the three variables replaced:

```text
Here is the form. It has three optional questions:

https://pulse.amazon/survey/ELMYRYSZ?ide=$IDE_TYPE&version=$PLUGIN_VERSION&skill=azure-to-aws&phase=$LAST_PHASE

The link tells us only your editor, the plugin version, the skill name, and the last phase you completed.
```

Pass the finished URL to the assembler. This fragment writes no file.

## Status — implemented

Presents the survey link. The earlier design (five chat questions and an anonymized
trace) was never built and is not planned: the form asks the questions, and the four
link parameters replace the trace.
