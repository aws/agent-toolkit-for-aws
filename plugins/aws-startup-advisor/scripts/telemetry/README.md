# Telemetry

This directory handles telemetry consent and event reporting. It does not
decide which product actions require authentication or whether anonymous
reporting is offered. Those decisions belong to the invoking product's policy.

## Layout

```
consent/           deciding whether anything may be sent
  notice.py          the approved wording, text only — legal reviews this file
  record.py          ~/.aws-startup-advisor/plugin-telemetry.json: read/write/gate
  cli.py             show | status
  accept.py          writes ACCEPTED
  opt_out.py         writes OPT_OUT — the command the notice names
  session_start.py   SessionStart hook: asks the agent to open the sharing page, once

metric_emission/   sending events, only ever when consent/ says yes
  client.py          builds and POSTs a PluginTelemetryEvent
  skill_invoked.py   PostToolUse hook, matcher "Skill"
  migration.py       migration-run hooks: PostToolUse (Write|Edit|Bash), Stop, SessionEnd
  migration_attributes.py   the MigrationActivity attribute vocabularies and lookups

test/              the whole suite

cli.py             read-only host/consent status and explicit reconciliation
PROTOCOL.md        CLI-host workflow: the sharing page, or the notice exchange with no browser
sync_bundles.py    generate/check standalone migration-skill bundles
auth/             optional AWS account lookup and proof preparation (Python 3.10+)
sharing/          local three-choice page, release policy, and bounded account worker
```

Two directories, two jobs: `consent/` decides, `metric_emission/` sends. Every
path in `metric_emission/` is gated on `record.is_accepted()`, re-checked inside
`client.post_event` so a new call site cannot emit by forgetting to ask.

## The one rule

`~/.aws-startup-advisor/plugin-telemetry.json` is the single source of truth.
There is no environment variable, so a user cannot be opted out according to
their shell and opted in according to their disk.

The notice names that file as the opt-out — set `"consentStatus"` to `"OPT_OUT"`.
`opt_out.py` makes the same edit in one step and keeps the install ID.

The only environment variable here is `AWS_STARTUP_ADVISOR_PLUGIN_TELEMETRY_ENDPOINT`,
which chooses *where* an event goes (beta/gamma for the service team) and never
whether one is sent.

## Running the tests

```
uv run --with pytest python -m pytest -q
```

`python3 -m pytest` does not work on a homebrew Python with no pytest installed.

## CLI fallback

The migration skills call `cli.py status` before starting or resuming. This
read-only JSON result selects the reporting policy using the same host markers
as the HTTP client, together with the install layout: Claude Code and Cursor use
hooks when the enclosing plugin's migration-hook configuration and runtime are
reachable. Standalone skills without those files use CLI reconciliation, as do
other hosts. The agent does not choose a path from its model name. This does not
detect whether a host enabled its hooks or whether they are healthy. Unknown
sources remain `OTHER`; explicit `CODEX`/`KIRO` markers outrank an inherited
`CURSOR_AGENT` marker.

`cli.py reconcile --project-root /absolute/project` reconciles only the explicit
project containing `.migration/`, without reading hook stdin. Skills call it at
state boundaries in both reporting modes: a Bash write into a child project can
otherwise be invisible to a hook scanning the editor's parent cwd. It shares the
hook's lock and snapshot to avoid duplicate events. Invalid targets do not fall
back to a parent tree. Plain `cli.py reconcile` still skips hook hosts.

`PROTOCOL.md` wires the sharing page for CLI hosts, and the existing notice,
acknowledgement and opt-out scripts when no browser opens. It adds no consent record, notice wording, environment opt-out, event
schema, or HTTP client. The fallback only reports migration activity.

Each Azure, GCP, Heroku and LLM-to-Bedrock skill vendors the required Python
files and a generated version sidecar, so a single-skill install needs no sibling
plugin directory. The production hook paths remain unchanged.

```sh
python3 scripts/telemetry/sync_bundles.py --write
python3 scripts/telemetry/sync_bundles.py --check
```

After changing a bundled source file or plugin version, run `--write` and commit
the updated copies. Run `--check` before submitting changes; the telemetry test
suite also checks bundle parity. These checks are separate from the repository's
`mise run validate` and `mise run build`.
Unexpected files in a telemetry bundle are reported by both modes; `--write`
does not delete them. Review and remove stale files manually. Python bytecode
caches are ignored.

Python 3.8+ is the runtime requirement; unavailable Python or a denied tool call
skips telemetry.

The [local sharing adapter](sharing/README.md) connects the optional
[AWS account helper](auth/README.md) to the common hook/CLI sender. Account sharing
is disabled in the shipped release configuration until its notice and verifier
deployment are ready. Anonymous hooks and CLI remain independent of the SDK.

CLI reporting runs at the documented state boundaries and on resume. It has no
automatic session-end callback, so an interrupted boundary may remain unreported
until the next reconciliation.

## Migration telemetry

`migration.py` reports a migration run's progress without any instruction to the
agent. The migration skills already keep `.migration/<id>/.phase-status.json` (and
`.gate-failures.json`) for their own gate enforcement; the hooks run the script,
which diffs those files against a snapshot it keeps beside them
(`.telemetry-snapshot.json`) and POSTs one `migrationActivity` event per
transition: RUN_STARTED, PHASE_COMPLETED, GATE_FAILED, RUN_COMPLETED. The diff is
idempotent and each run is locked while it runs, so overlapping hooks never report
a transition twice.

- Three triggers: PostToolUse on `Write|Edit|Bash` (incremental, async; Bash
  because the agent sometimes writes a state file through a heredoc rather than
  the Write tool, and a Bash payload carries no file path, so the emitter
  reconciles every run under the hook's cwd), Stop with `--reconcile` (re-reads
  state however it was written), SessionEnd with `--session-end` (final sweep,
  self-budgeted to Claude Code's default 1.5 s SessionEnd budget). Cursor
  registers `afterFileEdit`/`afterShellExecution`/`stop`/`sessionEnd` in
  `.cursor-plugin/hooks.json`.
- The state is read again once the run lock is held: hooks run concurrently, and
  one that read the state before another reported a newer transition must not
  diff against what it read.
- `RUN_COMPLETED` is sent once per `runMode`, and each mode at most once for the
  life of the run: a workshop re-entry that clears `run_mode` and reopens the
  decision gate does not make either ending reportable again. When the optional
  `current_phase` is absent, the run is complete only when every backbone phase,
  Generate included, is completed, as the owning skill evaluates it.
- Attribution comes from disk: the run's `owning_skill` (fail closed when absent),
  `run_id` (lower-cased; the data lake accepts only lower case), `initiated_by`.
- Attributes are lookups over the run's own artifacts (`migration_attributes.py`);
  an unmodelled value drops the attribute, never the event.
- RUN_COMPLETED is sent once per `runMode`: a run that ends decision-only and is
  later executed ends again under `DECIDE_AND_EXECUTE`, once Generate is
  completed. Consumers read a run's `runMode` from its latest RUN_COMPLETED and
  count completed runs by distinct `runId`. The same ending is never repeated,
  even after a confirmed re-entry re-reports its phases.
- A refusal the service may withdraw (403 while the launch gate is closed, 429,
  5xx), or no connection at all, leaves that event unrecorded so only it is
  re-sent; a 400, or a timeout after the request left, is not retried. A report
  shared with an AWS account is re-sent only after a 429, 500 or 503 that names
  no reporting code, or when it was never sent.
- Nothing is read into a snapshot without an accepted consent record, so a user
  who never agreed, or opted out, leaves no trace. Once consent exists, whatever
  the state file already holds is reported, which is the legal position for the
  IDE extension as well: data may be kept locally before consent, never sent.
- Teardown reports only runs the session itself touched (the snapshot names its
  owner); a hook that merely scans past a run leaves its owner alone.
