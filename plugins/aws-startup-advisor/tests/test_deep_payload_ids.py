"""A parametrized case that carries a huge value must have a short, explicit id (see tests/deep_payloads.py)."""
from __future__ import annotations

import ast
import json
import subprocess  # nosec B404 — test-only, list args, no shell
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import deep_payloads  # noqa: E402

TESTS = Path(__file__).resolve().parent
LINUX_MAX_ARG_STRLEN = 131072  # one argument or environment string, in bytes, on Linux with 4 KB pages
HUGE = 100_000  # a repeat count at or above this makes a value too long to be a test id
SHARED_NAMES = {"DEEP_JSON", "DEEP_PYTHON"}
HOSTS = ("test_azure_bma_handoff.py", "test_heroku_bma_handoff.py", "test_bma_gateway_workloads.py")


def _is_huge(node: ast.AST) -> bool:
    """True when the expression contains a shared deep payload or a literal repeated HUGE times or more."""
    for sub in ast.walk(node):
        if isinstance(sub, ast.Name) and sub.id in SHARED_NAMES:
            return True
        if isinstance(sub, ast.Attribute) and sub.attr in SHARED_NAMES:
            return True
        if isinstance(sub, ast.BinOp) and isinstance(sub.op, ast.Mult):
            for side in (sub.left, sub.right):
                if isinstance(side, ast.Constant) and isinstance(side.value, int) and side.value >= HUGE:
                    return True
    return False


def _has_param_id(node: ast.AST) -> bool:
    return (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "param"
            and any(k.arg == "id" for k in node.keywords))


def unnamed_huge_cases(source: str) -> list[int]:
    """Line numbers of parametrize calls that hold a huge value with neither `ids=` nor a `pytest.param(..., id=...)`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "parametrize"):
            continue
        if len(node.args) < 2 or any(k.arg == "ids" for k in node.keywords):
            continue
        values = node.args[1]
        cases = values.elts if isinstance(values, (ast.List, ast.Tuple)) else [values]
        if any(_is_huge(case) and not _has_param_id(case) for case in cases):
            found.append(node.lineno)
    return found


def test_every_huge_parametrized_case_has_an_explicit_id() -> None:
    offenders = {path.name: lines for path in sorted(TESTS.glob("test_*.py"))
                 if (lines := unnamed_huge_cases(path.read_text(encoding="utf-8")))}
    assert not offenders, f"add ids= to these parametrize calls (file: lines): {offenders}"


@pytest.mark.parametrize(("source", "lines"), [
    ('@pytest.mark.parametrize("raw", [b"x", DEEP_JSON])\ndef test_a(raw): pass\n', [1]),
    ('@pytest.mark.parametrize("raw", [b"x", deep_payloads.DEEP_PYTHON])\ndef test_a(raw): pass\n', [1]),
    ('@pytest.mark.parametrize("raw", ["x", "[" * 200_000])\ndef test_a(raw): pass\n', [1]),
    ('@pytest.mark.parametrize(("raw", "why"), [(b"[]", "a"), (DEEP_JSON, "b")])\ndef test_a(raw, why): pass\n', [1]),
    ('@pytest.mark.parametrize("raw", [b"x", DEEP_JSON], ids=["short", "too-deep"])\ndef test_a(raw): pass\n', []),
    ('@pytest.mark.parametrize("raw", [b"x", pytest.param(DEEP_JSON, id="too-deep")])\ndef test_a(raw): pass\n', []),
    ('@pytest.mark.parametrize("raw", [b"x", pytest.param(DEEP_JSON)])\ndef test_a(raw): pass\n', [1]),
    ('@pytest.mark.parametrize("raw", [b"x", b"[" * 20])\ndef test_a(raw): pass\n', []),
], ids=["shared-name", "module-attribute", "literal-repeat", "tuple-case", "ids-list", "param-id", "param-without-id", "small-repeat"])
def test_the_scan_finds_unnamed_huge_cases(source: str, lines: list[int]) -> None:
    assert unnamed_huge_cases(source) == lines


@pytest.mark.parametrize("name", HOSTS)
def test_the_handoff_and_gateway_tests_share_one_deep_payload(name: str) -> None:
    source = (TESTS / name).read_text(encoding="utf-8")
    assert "deep_payloads" in source, f"{name} must take its deep payload from tests/deep_payloads.py"
    own = [node.lineno for node in ast.walk(ast.parse(source))
           if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mult)
           and any(isinstance(s, ast.Constant) and isinstance(s.value, int) and s.value >= HUGE for s in (node.left, node.right))]
    assert not own, f"{name} builds its own deep payload on lines {own}"
    assert "* 200000" not in source and "* 200_000" not in source, f"{name} writes its own deep payload into a script body"


def test_the_deep_payloads_are_still_too_deep_to_parse() -> None:
    assert len(deep_payloads.DEEP_JSON) == len(deep_payloads.DEEP_PYTHON) == deep_payloads.DEPTH > LINUX_MAX_ARG_STRLEN
    with pytest.raises(RecursionError):
        json.loads(deep_payloads.DEEP_JSON)
    with pytest.raises((RecursionError, SyntaxError, MemoryError)):
        ast.parse("WORKLOAD_IDS = " + deep_payloads.DEEP_PYTHON + "\n")
    printed = subprocess.run([sys.executable, "-c", deep_payloads.PRINT_DEEP_JSON], capture_output=True, timeout=60, check=True)
    assert printed.stdout.strip() == deep_payloads.DEEP_JSON
