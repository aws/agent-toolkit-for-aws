"""Inputs nested too deeply to parse, shared by the handoff and gateway tests.

Each value is 200,000 characters long. A test that puts one in `pytest.mark.parametrize` must name the case with `ids=`
(or `pytest.param(..., id=...)`). Without a name, pytest before 9 uses the whole value as the test id and exports it in
the `PYTEST_CURRENT_TEST` environment variable. Linux refuses to start a process when one argument or environment
string is longer than about 128 KB, so every script the test runs then fails with `OSError: [Errno 7] Argument list too
long`. `tests/test_deep_payload_ids.py` fails when a case is left unnamed.

The payload itself reaches the script under test as a file, never as an argument.
"""
from __future__ import annotations

DEPTH = 200_000  # deep enough that json.loads raises RecursionError and Python's parser refuses the source

DEEP_JSON = b"[" * DEPTH
DEEP_PYTHON = "(" * DEPTH
PRINT_DEEP_JSON = f'print("[" * {DEPTH})\n'  # a script body that writes the deep JSON to stdout
