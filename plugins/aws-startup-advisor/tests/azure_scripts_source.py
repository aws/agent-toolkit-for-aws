"""The azure-to-aws migration-script templates as one text, in the order a run with every category reads them.

`generate-artifacts-scripts.md` holds Step 1, the Script Rules and scripts 01 and 05. Scripts 02, 03 and 04 each
live in their own file, which the core file loads from one pointer line only when its Step 1 flag is true.
`read_text()` puts each sub-file's body back where its pointer line sits, so tests that slice the templates by
section order keep reading them in that order. This mirrors tests/gcp_scripts_source.py.
"""
from __future__ import annotations

from pathlib import Path

GENERATE = Path(__file__).resolve().parents[1] / "skills/azure-to-aws/references/phases/generate"
CORE = GENERATE / "generate-artifacts-scripts.md"
# flag -> the file the core loads when that flag is true
SUB_FILES = {
    "has_database": GENERATE / "generate-artifacts-scripts-data.md",
    "has_containers": GENERATE / "generate-artifacts-scripts-containers.md",
    "has_secrets": GENERATE / "generate-artifacts-scripts-secrets.md",
}


def pointer(flag: str) -> str:
    return f"IF `{flag}` is true: load `{SUB_FILES[flag].name}` and generate this script from it.\n"


def body(flag: str) -> str:
    """A sub-file's template text: everything after its H1 and its one loader note."""
    h1, blank, note, blank2, rest = SUB_FILES[flag].read_text(encoding="utf-8").split("\n", 4)
    assert h1.startswith("# ") and note.startswith("> Loaded by generate-artifacts-scripts.md Step 2 only when ")
    assert blank == "" and blank2 == "", SUB_FILES[flag].name
    return rest


def read_text() -> str:
    text = CORE.read_text(encoding="utf-8")
    for flag in SUB_FILES:
        assert text.count(pointer(flag)) == 1, f"{CORE.name} must load {SUB_FILES[flag].name} from exactly one line"
        text = text.replace(pointer(flag), body(flag))
    return text
