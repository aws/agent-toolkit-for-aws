# Shared usage capture (canonical)

Read-only usage capture for the three provider usage APIs a migration reads with
the user's consent. Each file here is the single source of truth and is vendored
into every consuming skill at `references/vendored/usage/<same name>`, which must
stay byte-identical to it.

**Edit here, never in a vendored copy**, then run
`python3 plugins/aws-startup-advisor/tools/sync-vendored.py`; CI runs it with `--check`.

| File                    | What it owns                                                                                          |
| ----------------------- | ----------------------------------------------------------------------------------------------------- |
| `openai_capture.py`     | OpenAI Admin key: key-file format, endpoint allowlist, `check-key`, `probe`, `capture`, `summarize`   |
| `anthropic_capture.py`  | Anthropic Admin key: the same commands, at most 5 `group_by[]` dimensions, and the standard/fast split |
| `openrouter_capture.py` | OpenRouter management key: the same commands, and the per-model aggregate analytics queries           |

Each module is the only code that reads its key file. It deletes the key file
after every capture and after every probe that does not succeed, retries one
HTTP 429, and redacts keys from error messages. It imports no other script.

Consumers:

- `bedrock-migration-assessment` vendors all three. Its
  `scripts/<provider>-usage.py` wraps a module, keeps the same CLI, and adds the
  `merge` into the neutral `ai-workload-profile.json`. That merge and its
  validator stay in the assessment skill.
- Host skills that vendor these modules run them directly and never get
  `validate-ai-profile.py` or the neutral profile schema. The modules have no
  `merge` command, so a host profile is never passed to the neutral validator.

To patch the HTTP layer in a test, set `opener` and `sleep` on the capture
module (for the assessment wrappers, `<wrapper>.capture`).
