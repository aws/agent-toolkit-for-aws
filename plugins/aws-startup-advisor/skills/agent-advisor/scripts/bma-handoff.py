#!/usr/bin/env python3
"""Run gcp-to-aws's bma-handoff.py as agent-advisor: the same commands and checks, host identifier AGENT_ADVISOR, advisor stop messages."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent.parent / "gcp-to-aws" / "scripts" / "bma-handoff.py"
HOST_SKILL = "agent-advisor"
INITIATED_BY = "AGENT_ADVISOR"
INSTALL_HINT = ("Install the bedrock-migration-assessment skill from the same plugin as agent-advisor, "
                "then resume this migration plan.")
STOPS = "The migration plan needs it to design the AI workloads, so it stops here. "
STOP_MESSAGES = {
    "bma_absent": "bedrock-migration-assessment is not installed. " + STOPS + INSTALL_HINT,
    "bma_required": "bedrock-migration-assessment is not installed. " + STOPS + INSTALL_HINT,
    "bma_tampered": ("bedrock-migration-assessment is installed but failed its checks, so its results cannot be trusted. " + STOPS
                     + "Reinstall it from the same plugin as agent-advisor, then resume this migration plan."),
}


def _engine():
    spec = importlib.util.spec_from_file_location("gcp_bma_handoff", ENGINE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.HOST_SKILL, module.INITIATED_BY, module.INSTALL_HINT = HOST_SKILL, INITIATED_BY, INSTALL_HINT
    engine_route = module.route
    if not callable(engine_route) or not callable(module.main):
        raise TypeError("route and main must be functions")

    def route(gcp_dir: Path, infra_only: bool) -> tuple[int, dict]:
        code, result = engine_route(gcp_dir, infra_only)
        if result.get("reason") in STOP_MESSAGES:
            result = {**result, "message": STOP_MESSAGES[result["reason"]]}
        return code, result

    module.route = route
    return module


def _fail(error: str, detail: str) -> int:
    print(json.dumps({"ok": False, "error": error, "detail": detail}, indent=2))
    return 1


def main(argv: list[str] | None = None) -> int:
    if not ENGINE.is_file():
        return _fail("engine_absent", f"{ENGINE.parent.parent.name} is not installed")
    try:
        engine = _engine()
    except (Exception, SystemExit) as exc:  # deliberately broad: any failure while loading the sibling script
        return _fail("engine_tampered", f"{ENGINE.parent.parent.name}'s {ENGINE.name} failed to load ({type(exc).__name__})")
    return engine.main(argv)


if __name__ == "__main__":
    sys.exit(main())
