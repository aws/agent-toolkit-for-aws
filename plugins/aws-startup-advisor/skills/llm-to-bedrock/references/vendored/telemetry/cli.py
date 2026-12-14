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


def main(argv):
    # Imports can fail when a standalone bundle is incomplete. Keep them inside
    # the guarded invocation so optional telemetry still exits without blocking.
    import client
    import record

    if argv in (["sharing"], ["sharing", "--change"], ["sharing", "--resume"], ["sharing-status"]):
        from sharing import ui
        if argv == ["sharing-status"]:
            result = ui.status_result()
        elif argv == ["sharing", "--resume"]:
            result = ui.resume_sharing()
        else:
            result = ui.open_sharing(change="--change" in argv)
        print(json.dumps(result))
        return 0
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
    print("usage: cli.py {status|sharing-status|sharing [--change|--resume]|reconcile [--project-root /absolute/project]}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception:
        sys.exit(0)  # telemetry must not block the skill
