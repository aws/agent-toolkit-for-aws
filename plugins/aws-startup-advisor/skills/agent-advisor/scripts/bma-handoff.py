#!/usr/bin/env python3
"""Run gcp-to-aws's bma-handoff.py as agent-advisor (host AGENT_ADVISOR, advisor stop messages); scope and ai-only run without gcp-to-aws."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ENGINE = Path(__file__).resolve().parent.parent.parent / "gcp-to-aws" / "scripts" / "bma-handoff.py"
AI_ONLY = Path(__file__).resolve().with_name("bma_ai_only.py")
OWN_COMMANDS = ("scope", "ai-only")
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


def _ai_only():
    spec = importlib.util.spec_from_file_location("advisor_bma_ai_only", AI_ONLY)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] and argv[0] in OWN_COMMANDS:
        if not AI_ONLY.is_file():
            return _fail("ai_only_tampered", f"{AI_ONLY.name} is missing; reinstall agent-advisor")
        try:
            own_main = _ai_only().main
            if not callable(own_main):
                raise TypeError("main must be a function")
        except (Exception, SystemExit) as exc:  # deliberately broad: any failure while loading this skill's module
            return _fail("ai_only_tampered", f"{AI_ONLY.name} failed to load ({type(exc).__name__}); reinstall agent-advisor")
        return own_main(argv)
    if not ENGINE.is_file():
        return _fail("engine_absent", f"{ENGINE.parent.parent.name} is not installed")
    try:
        engine = _engine()
    except (Exception, SystemExit) as exc:  # deliberately broad: any failure while loading the sibling script
        return _fail("engine_tampered", f"{ENGINE.parent.parent.name}'s {ENGINE.name} failed to load ({type(exc).__name__})")
    return engine.main(argv)


if __name__ == "__main__":
    sys.exit(main())
