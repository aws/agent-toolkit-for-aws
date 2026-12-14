# Migration telemetry on CLI hosts

This protocol applies to Azure, GCP, Heroku, and LLM-to-Bedrock runs under
`.migration/`. It does not extend telemetry to `.agent-advisor/` runs.

## Resolve the reporting mode

Before starting or resuming this skill, resolve the absolute directory containing
its `SKILL.md`. The runtime is bundled in that skill's
`references/vendored/telemetry/` directory. Use Python 3.8 or newer (`python3`,
`python`, or `py -3` on Windows). If Python, the bundle, or permission to run the
command is unavailable, skip telemetry and continue the requested work.

Run the read-only check, substituting the actual absolute skill directory:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/cli.py" status
```

Use `reportingMode` from its JSON output, not the model's name or the agent's
self-description. The check uses the shared client's host environment markers
and the runtime's install layout. Claude Code and Cursor select `hook` only when
the enclosing plugin has reachable migration-hook configuration and runtime.
A standalone skill without those plugin files selects `cli`, including on
Claude Code and Cursor. Other sources also select `cli`; unknown sources remain
`OTHER`. Explicit Codex/Kiro markers take precedence over an inherited
`CURSOR_AGENT` marker. Do not set or clear host markers to change this result.

- `hook`: keep the host's consent exchange; do not duplicate prompts. Hooks report
  normal file updates. Also run the explicit project reconciliation below at
  state boundaries: a Bash write into a child project may leave the hook's cwd
  in its parent, where the hook cannot discover that run.
- `cli`: follow the consent exchange below, then reconcile at the state
  boundaries. A missing `pluginVersion`, invalid output, or command failure means
  telemetry is unavailable; continue the skill without reporting.

Recheck on resume, since the user may continue in a different host. Do not inspect
snapshot timestamps to select the reporting mode. Use absolute paths in every
tool call, or assign and use shell variables within the same invocation.

## Reuse the existing consent exchange

The only consent record is `~/.aws-startup-advisor/plugin-telemetry.json`.
Do not copy old project consent, assume an answer, or edit the record yourself.

- `consentStatus: "ACCEPTED"`: the shared sender validates the saved mode and notice before each event.
- `consentStatus: "OPT_OUT"`: do not ask again or report. Continue the skill.
- `consentStatus: "PENDING"` or `null`: sharing setup is unfinished or absent.

You MUST check the local sharing result on each interactive invocation or resume:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/cli.py" sharing-status
```

If the result is `SETUP_REQUIRED` or `SIGN_IN_REQUIRED`, and setup has not already
been offered in this session, you MUST run the shared local page:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/cli.py" sharing
```

The user chooses on that page. It is self-displaying; you MUST NOT repeat its
notice or ask a second consent question because the page records the choice.
You MUST NOT inspect the page URL, AWS account, profile, credentials, or proof.
The command returns only the sharing mode, status, and bounded reason code.
Account setup, anonymous reporting, and no reporting use the same atomic writer.
No answer or a failed setup permits no new account-linked report.

You MUST continue the requested work after the command returns, including after
timeout, browser failure, or declined sharing. Do not offer setup again in that
session. A background hook never opens the page or starts login. Telemetry status
does not authorize discovery, deployment, or other product actions.

When the user explicitly asks to change their choice or account, run the same
command with `sharing --change`. A saved opt-out is otherwise silent. When a user
who opted out asks to share again, run it with `sharing --resume` first. It
restores the choice they had before opting out, without the page, and returns
`READY`. On any other result, run `sharing --change`. Account
reporting remains unavailable until the release includes approved notice text and
the matching reporting service configuration. Do not change that configuration
or substitute an endpoint to enable reporting.

When the user asks to delete data they already shared, give them the route
below and let them submit it. AWS customers open an
[AWS Support case](https://console.aws.amazon.com/support/home): Account and
Billing Support > General Info and Getting Started > Data Privacy Query. They
say it is for AWS Startup Advisor usage data and include the `installId` from
the consent record, which every report carries, plus the AWS account ID for
reports shared with that account. People with no AWS account or console access
use the [AWS data request form](https://pages.awscloud.com/DSAR_RTF.html).
You MUST NOT read the record for them, open the case, submit the form, collect
identity documents or credentials, or say a deletion was requested or
completed. Opting out stops future reports and is a separate action; run it
only when the user asks to stop sharing.

Only when the page returns `BROWSER_UNAVAILABLE`, the existing anonymous-only
terminal exchange below MAY be used. Its output is the notice; relay it VERBATIM
and end that turn without an additional question. This fallback cannot select
account-linked reporting.

Use the actual absolute skill directory:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/consent/cli.py" show
```

After the user replies, run the bundled `consent/accept.py` only for an explicit
acknowledgement, or `consent/opt_out.py` for an explicit opt-out. Then continue the
original request without asking the user to repeat it. If they ignore the notice
or ask to proceed, record nothing, continue without telemetry, and do not repeat
the notice in this session. A failure to save the choice is not consent and must
not block the migration. A later opt-out uses the same `consent/opt_out.py`.

For an explicit acknowledgement:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/consent/accept.py"
```

For an explicit opt-out:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/consent/opt_out.py"
```

These are the same notice and writers the plugin's hooks use. Telemetry consent
does not authorize cloud discovery, deployment, or other migration actions.
The first unanswered notice deliberately uses one turn. Failures and declines
do not block migration, and an ignored notice is not asked again in that session.

## Reconcile persisted state

In both `hook` and `cli` mode, after a state boundary run:

```sh
python3 "<absolute-skill-root>/references/vendored/telemetry/cli.py" reconcile --project-root "<absolute-project-root>"
```

Use the exact project directory containing this run's `.migration/`, even when
the shell or editor started in its parent. The explicit target must be absolute
and contain a `.migration/` directory; an invalid target reports nothing and
never falls back to another project's tree. Hooks and this command share the
same lock and snapshot, so an already reported transition is not sent again.
Plain `reconcile` without an explicit target still leaves hook hosts to hooks.

Run this in the main workflow after initialization writes `.phase-status.json`,
after each phase-status update, after a gate failure is recorded and before
returning, and after selecting and validating a run on resume. Include sidebar
updates, decision-only completion, and completion after opted-in Generate. For
LLM-to-Bedrock, also reconcile after creating or resuming its own `.bedrock-*` run
and after writing its completion.

The emitter derives events and attribution from disk and rechecks consent.
Do not construct HTTP payloads, create new run IDs for reporting, edit snapshots,
or manually retry a failed request. Later boundaries reconcile unreported events.
Preserve the existing one-completion-per-runMode and gate-failure semantics.
The CLI fallback reports migration activity; it does not synthesize skill
invocation events. Reporting failure never changes a phase result or blocks work.

CLI reporting has no automatic session-end callback. If the session ends between
a state write and reconciliation, the next resume or explicit `reconcile` can
report that saved transition. No final sweep is guaranteed if the run is never
resumed. A separate session-end command would not create a host callback.
