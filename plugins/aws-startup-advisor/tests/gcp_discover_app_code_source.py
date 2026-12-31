"""gcp-to-aws's app-code discovery as one text, in the order a run past the AI gate reads it.

`discover-app-code.md` holds Steps 0-4 (self-scan, SDK detection, resource inference, the
Graviton scan, AI-signal flagging and the AI Detection Gate) and the Scope Boundary. Steps 5-8
(AI model extraction, mantle signals, integration mapping, tool manifest, supporting
infrastructure and the `ai-workload-profile.json` output contract) live in
`discover-app-code-ai.md`, which the core loads from one pointer line only when the gate passes
(overall AI confidence >= 70%). `read_text()` puts the sub-file's body back where its pointer
line sits, so tests that assert on the Step 5-8 contract keep reading it. Mirrors
tests/gcp_scripts_source.py.
"""
from __future__ import annotations

from pathlib import Path

DISCOVER = Path(__file__).resolve().parents[1] / "skills/gcp-to-aws/references/phases/discover"
CORE = DISCOVER / "discover-app-code.md"
SUB = DISCOVER / "discover-app-code-ai.md"

POINTER = (
    "**If confidence >= 70%:** load `discover-app-code-ai.md` and follow it to extract the AI "
    "model details, workloads, integration and supporting infrastructure, and to generate "
    "`ai-workload-profile.json`.\n"
)


def body() -> str:
    """The sub-file's text: everything after its H1 and its one loader note."""
    h1, blank, note, blank2, rest = SUB.read_text(encoding="utf-8").split("\n", 4)
    assert h1.startswith("# ") and note.startswith("> Loaded by discover-app-code.md Step 4 only when ")
    assert blank == "" and blank2 == "", SUB.name
    return rest


def read_text() -> str:
    text = CORE.read_text(encoding="utf-8")
    assert text.count(POINTER) == 1, f"{CORE.name} must load {SUB.name} from exactly one line"
    return text.replace(POINTER, body())
