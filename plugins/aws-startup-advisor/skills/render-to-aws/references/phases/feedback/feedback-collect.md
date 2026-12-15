---
_fragment: collect
_of_phase: feedback
_contributes:
  - feedback.json
---

# Give the user the feedback form link

The feedback questions live in a browser form. Do not ask feedback questions in chat, and do not build, display, or ask the user to paste a usage trace.

Build the link from exactly four query parameters. They are the only data the link carries:

- `ide`: the host, one of `kiro`, `claude-code`, `cursor`, or `unknown`;
- `version`: the plugin version from the nearest `plugin.json`, or `0.0.0` when it cannot be read;
- `skill`: always `render-to-aws`;
- `phase`: the last completed backbone phase in `.phase-status.json`, one of `discover`, `clarify`, `design`, `estimate`, or `generate`.

Sanitize every value to the characters `[a-zA-Z0-9._~-]`. Add no other parameter. Never put names and IDs (including migration, source-resource, workspace, project, environment, account, deploy, domain, and service identifiers), paths, repository data, account/email data, configuration or environment names/values, costs, or anything the user typed into the link.

Output only this, with the three variables replaced:

```text
Here is the form. It has three optional questions:

https://pulse.amazon/survey/ELMYRYSZ?ide=$IDE_TYPE&version=$PLUGIN_VERSION&skill=render-to-aws&phase=$LAST_PHASE

The link tells us only your editor, the plugin version, the skill name, and the last phase you completed.
```

Write `feedback.json` atomically with only `schema_version`, `skill`, `skill_version`, `host`, `phase`, `survey_url`, and timestamp. The file records that the link was shown. It never holds the user's answers, which exist only in the form; do not persist free text.

If feedback persistence fails, leave no partial file and return the recoverable failure behavior to the assembler. Feedback never changes recommendations, ranking, generated files, `current_phase`, or `run_mode`.
