---
name: usage-data
description: Show or change whether AWS Startup Advisor collects optional usage data
argument-hint: "[status | opt-out | opt-in | show]"
---

The user wants to see or change their usage-data setting for the AWS Startup
Advisor plugin. They typed this themselves, so they have already asked for it.
Do not argue for either answer, and do not ask them to confirm a choice they
already stated in the argument.

One file decides everything: `~/.aws-startup-advisor/plugin-telemetry.json`. There
is no environment variable. Opting out means setting `"consentStatus"` to
`"OPT_OUT"` in that file, which is what the notice tells the user and what the
script below does in one step — the script also keeps their install ID, so prefer
it over editing by hand.

Each block below is one command: run it whole, in a single shell invocation. The
two setup lines are repeated in every block on purpose — shell variables do not
survive between separate invocations, so a block that omitted them would run
`python3` against an empty path.

`${CLAUDE_PLUGIN_ROOT}` has to appear as exactly that token to be substituted, so
it carries no shell default. If it does not resolve, the script path will not exist
and Python will say so: relay that and stop. Do not hunt for the files yourself and
do not hand-edit the record.

Act on `$ARGUMENTS`, case-insensitively, treating anything unrecognised as empty:

**Empty or `status`**

```bash
CONSENT="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry/consent"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$CONSENT/cli.py" status
```

Relay that output as-is, then mention they can pass `opt-out`, `opt-in`, or
`show`.

**`opt-out`**

```bash
CONSENT="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry/consent"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$CONSENT/opt_out.py"
```

No confirmation. Asking someone to confirm twice in order to decline is a dark
pattern.

**`opt-in`** — first restore the choice they had before opting out, if there is
one:

```bash
TELEMETRY="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$TELEMETRY/cli.py" sharing --resume
```

If the output has `"status": "READY"`, sharing is on in the mode named by
`reportingMode`: say so and stop. Otherwise show the notice, since answering it
is what opting in means:

```bash
TELEMETRY="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$TELEMETRY/cli.py" sharing --change
```

Its output is the notice, then a line that starts with `----- END OF THE NOTICE`,
then one JSON object for you. Reproduce the notice, everything above that line,
VERBATIM: no summarizing, shortening, translating, reordering, or rewriting. It
is a legal notice and the exact wording is the point. Do not show them that line
or the JSON object.

Ask the question from the JSON object in the same message, right after the
notice. With a structured question tool (for example AskUserQuestion), call it
with the object's `question`, its `header`, and each option's `label` and
`description`, exactly as given and in that order, as a question with one
answer, and add no option of your own. If the tool fails or they dismiss it
without answering, that is no answer: change nothing. Without such a tool,
print the object's `withoutQuestionTool` text exactly as given and end your turn
there. Do not add a question of your own.

When they answer, run the one block below named by the `choose` value of the
option they picked, with the object's `reference`. A typed reply picks the
option whose `reply` or `label` it gives. If it picks none, ask again once, the
same way, with no words of your own; if the next reply picks none either,
change nothing.

`account` (add `--profile NAME` when they name an AWS profile):

```bash
TELEMETRY="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$TELEMETRY/cli.py" sharing --choose account --notice REFERENCE
```

`anonymous`:

```bash
TELEMETRY="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$TELEMETRY/cli.py" sharing --choose anonymous --notice REFERENCE
```

`opt-out`:

```bash
TELEMETRY="${CLAUDE_PLUGIN_ROOT}/scripts/telemetry"
PY="$(command -v python3 || command -v python || echo 'py -3')"
$PY "$TELEMETRY/cli.py" sharing --choose opt-out
```

Then give them the `message` from its output, exactly as it is, and add no
words of your own about sharing. If it printed no JSON object at all, say
exactly "Your choice could not be saved." in its place. If its `reasonCode` is `NOTICE_NOT_SHOWN` or
`NOTICE_RENEWAL_REQUIRED`, show the notice again with `sharing --change`
instead.

**`show`** — print the notice with `sharing --change`, everything above the
`----- END OF THE NOTICE` line, verbatim as above, and change nothing. Ask no
question. It writes nothing, so do not report it as having changed their
setting.

## Rules

- Never run `sharing --choose account` or `sharing --choose anonymous` unless the
  user chose that answer in this conversation. Printing the notice is not an
  answer.
- If a script exits non-zero, relay its stderr as-is. It says exactly what was
  not saved; guessing is worse.
- Opting out disables nothing. Every skill works identically either way. Say so
  if asked, and never imply otherwise.
