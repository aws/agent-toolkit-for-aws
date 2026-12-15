#!/usr/bin/env python3
"""Standalone skill entry: read-only status, or consent-gated reconciliation.

    python3 cli.py status
    python3 cli.py reconcile
    python3 cli.py reconcile --project-root /absolute/project

Status chooses the migration reporting policy from the shared client's host
markers. It does not send events, create consent, or inspect migration artifacts.
The reporting action rechecks the same policy inside the existing emitter.
"""

import json
import sys
from pathlib import Path

TELEMETRY = Path(__file__).resolve().parent
sys.path[:0] = [str(TELEMETRY / "consent"), str(TELEMETRY / "metric_emission")]
# record.OPT_OUT_BY_HAND, for when that module cannot be loaded. A test keeps the two equal.
OPT_OUT_BY_HAND = 'set "consentStatus" to "OPT_OUT" in ~/.aws-startup-advisor/plugin-telemetry.json'


def _sharing(argv):
    """The result of one sharing command, or None for a form that is not one."""
    from sharing import ui
    if argv == ["sharing-status"]:
        return ui.status_result()
    if argv in (["sharing"], ["sharing", "--change"]):
        return ui.show_sharing(change=len(argv) == 2)
    if argv == ["sharing", "--resume"]:
        return ui.resume_sharing()
    if argv[:2] == ["sharing", "--choose"] and len(argv) in (3, 5, 7) and argv[2] in ui.CHOICES:
        options = dict(zip(argv[3::2], argv[4::2]))
        if set(options) <= {"--notice", "--profile"} and 2 * len(options) == len(argv) - 3:
            return ui.choose(ui.CHOICES[argv[2]], options.get("--profile"), options.get("--notice"))
    return None


def main(argv):
    if argv[:1] in (["sharing"], ["sharing-status"]):
        try:
            result = _sharing(argv)
        except Exception:
            # Say so. Silence would read as a saved answer, and a lost opt-out leaves sharing on.
            # The words are spelled out here because the module that holds them may be what failed.
            result = {
                "status": "ERROR", "reasonCode": "INTERNAL_ERROR",
                "message": "The sharing command could not run, so your sharing choice is unchanged. To stop sharing,"
                           " %s." % OPT_OUT_BY_HAND,
            }
        if result is not None:
            if isinstance(result, str):
                sys.stdout.write(result)  # the notice: plain text, relayed as it is
            else:
                print(json.dumps(result))
            return 0
    # Imports can fail when a standalone bundle is incomplete. Keep them inside
    # the guarded invocation so optional telemetry still exits without blocking.
    import client
    import record

    if argv == ["status"]:
        print(json.dumps({
            "source": client.detect_source(),
            "reportingMode": client.migration_reporting_mode(),
            "consentStatus": record.consent_status(),
            "pluginVersion": client.plugin_version(),
        }))
        return 0
    if argv == ["reconcile"] or (
        len(argv) == 3 and argv[:2] == ["reconcile", "--project-root"]
    ):
        import migration
        return migration.main(["--reconcile", "--via", "cli", *argv[1:]])
    print("usage: cli.py {status|sharing-status|sharing [--change|--resume|--choose account|anonymous|opt-out [--notice REFERENCE] [--profile NAME]]|reconcile [--project-root /absolute/project]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        sys.exit(0)  # telemetry must not block the skill
