#!/usr/bin/env python3
"""Run gcp-to-aws's bma-handoff.py as agent-advisor: the same commands and checks, host identifier AGENT_ADVISOR."""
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


def _engine():
    spec = importlib.util.spec_from_file_location("gcp_bma_handoff", ENGINE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.HOST_SKILL, module.INITIATED_BY, module.INSTALL_HINT = HOST_SKILL, INITIATED_BY, INSTALL_HINT
    return module


def main(argv: list[str] | None = None) -> int:
    if not ENGINE.is_file():
        print(json.dumps({"ok": False, "error": "engine_absent", "detail": f"{ENGINE.parent.parent.name} is not installed"}, indent=2))
        return 1
    return _engine().main(argv)


if __name__ == "__main__":
    sys.exit(main())
