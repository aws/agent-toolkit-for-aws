---
_fragment: collect
_of_phase: feedback
_contributes:
  - feedback.json (survey URL, share-link state)
---

# Feedback Phase: Collect

> Self-contained feedback-collection sub-file. Collects the four link values,
> presents the link to the three-question feedback form, and writes
> `feedback.json`. (Share-link generation is spec'd in Step 3 but GATED OFF until
> the landing page ships.) The final output gate + phase completion are owned by
> the assembler (`feedback-assemble.md`).

**Execute ALL steps in order. Do not skip or deviate.**

---

## Step 0: Collect the Four Link Values

The survey link carries four values as query parameters, so the answers can be grouped by where they came from. They are the only data the link carries. Do not add any other parameter, and do not put app names, add-on names, file paths, costs, or anything the user typed into the link.

- `ide`:
  - **Claude Code**: `CLAUDE_CODE` env var set → `ide = claude-code`
  - **Cursor**: `CURSOR_TRACE_ID` env var set → `ide = cursor`
  - **Kiro**: Kiro agent context → `ide = kiro`
  - **Fallback**: `ide = unknown`
- `version`: read plugin version from nearest `plugin.json` → `version`. Fallback: `0.0.0`.
- `skill`: always `heroku-to-aws`.
- `phase`: the last completed backbone phase in `.phase-status.json`: `generate` when `phases.generate` is `"completed"`, otherwise the latest of `estimate`, `design`, `clarify`, `discover` marked `"completed"`.

Sanitize every value to Pulse-safe chars: `[a-zA-Z0-9._~-]`.

Store as `$IDE_TYPE`, `$PLUGIN_VERSION`, and `$LAST_PHASE`.

---

## Step 1: Give the User the Link

Do not ask feedback questions in chat, and do not build, display, or ask the user to paste a usage trace. Output only this, with the three variables replaced by the values from Step 0:

```
Here is the form. It has three optional questions:

https://pulse.amazon/survey/ELMYRYSZ?ide=$IDE_TYPE&version=$PLUGIN_VERSION&skill=heroku-to-aws&phase=$LAST_PHASE

The link tells us only your editor, the plugin version, the skill name, and the last phase you completed.
```

Then continue to Step 4 (Step 3 is gated off; this file has no Step 2).

---

## Step 3: Generate Share Link (GATED OFF — do not run)

> **This step is disabled until the share landing page ships.**
> `https://aws.amazon.com/startups/migrate/connect` currently returns 404, so a
> generated link would dead-end for the user. Skip directly to Step 4 and leave
> `share_link_presented: false` in `feedback.json`. The spec below is preserved
> so the feature can be re-enabled by removing this gate (here and in SKILL.md
> § Feedback & Sharing Sidebars) once the page is live and verified.

Required artifacts: `preferences.json`, `estimation-infra.json`. If missing, output "Cannot generate share link — required artifacts not found." and skip to Step 4.

### Payload

```json
{
  "schema_version": "1.0",
  "plugin_version": "<$PLUGIN_VERSION>",
  "generated_at": "<ISO 8601 UTC>",
  "skill": "heroku-to-aws",
  "clarify_answers": { "<question_id>": "<answer_value>" },
  "cost_summary": {
    "current_heroku_monthly": "<billing_profile total or null>",
    "projected_aws_monthly": "<from estimation-infra.json>",
    "delta": "<projected - current or null>",
    "currency": "USD"
  },
  "detected_services": ["<addon_service values from inventory>"],
  "resource_names": [{ "type": "<resource_type>", "name": "<heroku_app>" }],
  "workload_types": ["infra"],
  "spend_band": "<under-10k|10k-50k|50k-100k|over-100k|unknown>",
  "share_sidebar": "<after_estimate|after_generate>",
  "phases_completed": ["<completed phases>"]
}
```

**Secret redaction**: Scan `clarify_answers` for AWS key IDs (`AKIA...`), private key headers, passwords in connection strings, high-entropy tokens. Replace with `"[REDACTED]"`.

**Encode**: Minify JSON → gzip → Base64URL. If > 8,192 chars, truncate `resource_names`, then longest `clarify_answers`, then cap `detected_services` at 20. If still too large, skip.

**URL**: `https://aws.amazon.com/startups/migrate/connect#<base64url_payload>`

Share link generation is **non-blocking** — failures never halt the phase.

---

## Step 4: Write feedback.json

Write `$MIGRATION_DIR/feedback.json`:

```json
{
  "timestamp": "<ISO 8601>",
  "skill": "heroku-to-aws",
  "survey_url": "https://pulse.amazon/survey/ELMYRYSZ?ide=$IDE_TYPE&version=$PLUGIN_VERSION&skill=heroku-to-aws&phase=$LAST_PHASE",
  "phases_completed_at_feedback": ["<completed phases>"],
  "share_link_presented": false,
  "share_link_generated_at": null,
  "share_sidebar": null
}
```

- If share link generated: `"share_link_presented": true`, populate `share_link_generated_at` and `share_sidebar`

The file records that the link was shown; it never holds the user's answers, which exist
only in the form. When `feedback.json` is written, control passes to
the assembler (`feedback-assemble.md`) for the output gate and phase completion.
