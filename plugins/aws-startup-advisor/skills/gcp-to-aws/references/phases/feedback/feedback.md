# Phase 6: Feedback (Optional)

Gives the user a link to a three-question feedback form. The questions are asked in the form, not in chat.

**Execute ALL steps in order. Do not skip or deviate.**

## Prerequisites

Read `$MIGRATION_DIR/.phase-status.json`. Verify `phases.discover == "completed"`. If not: **STOP**. Output: "Feedback requires at least the Discover phase to be completed."

## Step 0: Collect the four link values

The survey link carries four values as query parameters, so the answers can be grouped by where they came from. They are the only data the link carries. Do not add any other parameter, and do not put resource names, project IDs, file paths, costs, or anything the user typed into the link.

### `ide`

Determine which IDE is running:

- **Claude Code**: Check if the environment indicates Claude Code (e.g., the `CLAUDE_CODE` environment variable is set, or the skill was invoked via `/skill` or Claude Code CLI). Set `ide` to `claude-code`.
- **Cursor**: Check if the environment indicates Cursor (e.g., the `CURSOR_TRACE_ID` environment variable is set, or the editor context is Cursor). Set `ide` to `cursor`.
- **Kiro**: Check if the agent context is Kiro. Set `ide` to `kiro`.
- **Fallback**: If detection fails, set `ide` to `unknown`.

### `version`

Read the plugin version from the plugin manifest:

- **Claude Code, Kiro, and `unknown`**: Read `.claude-plugin/plugin.json` → `version` field (relative to the plugin install root).
- **Cursor**: Read `.cursor-plugin/plugin.json` → `version` field (relative to the plugin install root).
- **Fallback**: If the manifest cannot be read, set `version` to `0.0.0`.

### `skill`

Always `gcp-to-aws`.

### `phase`

The last completed backbone phase in `.phase-status.json`: `generate` when `phases.generate` is `"completed"`, otherwise `estimate`, `design`, `clarify`, or `discover`, whichever is the latest one marked `"completed"`.

### Sanitization

Values must use only Pulse-safe characters: letters, numbers, dots (`.`), tildes (`~`), hyphens (`-`), and underscores (`_`). Strip or replace any other characters.

Store the values as `$IDE_TYPE`, `$PLUGIN_VERSION`, and `$LAST_PHASE` for use in Step 1.

## Step 1: Give the user the link

Do not ask feedback questions in chat, and do not build, display, or ask the user to paste a usage trace. Output only this, with the three variables replaced by the values from Step 0:

```
Here is the form. It has three optional questions:

https://pulse.amazon/survey/ELMYRYSZ?ide=$IDE_TYPE&version=$PLUGIN_VERSION&skill=gcp-to-aws&phase=$LAST_PHASE

The link tells us only your editor, the plugin version, the skill name, and the last phase you completed.
```

Example: `https://pulse.amazon/survey/ELMYRYSZ?ide=claude-code&version=1.0.0&skill=gcp-to-aws&phase=estimate`

## Step 2: Write feedback.json

Write `$MIGRATION_DIR/feedback.json`:

```json
{
  "timestamp": "<ISO 8601>",
  "skill": "gcp-to-aws",
  "survey_url": "https://pulse.amazon/survey/ELMYRYSZ?ide=$IDE_TYPE&version=$PLUGIN_VERSION&skill=gcp-to-aws&phase=$LAST_PHASE",
  "phases_completed_at_feedback": ["<list of completed phases>"]
}
```

The file records that the link was shown. It never holds the user's answers, which exist only in the form.

## Step 3: Update Phase Status

Before status update, enforce output gate:

- `feedback.json` must exist.

If output gate fails: STOP and output: "Feedback outputs are incomplete. Fix feedback artifacts before completion."

Use the Phase Status Update Protocol (read-merge-write) to update `.phase-status.json` with `phases.feedback` set to `"completed"` — **in the same turn** as the output message below.

Output to user: "Thank you for helping improve this tool."

After feedback completes, return control to the workflow execution in SKILL.md. The run is already at its end when feedback is offered, so nothing further is loaded.
