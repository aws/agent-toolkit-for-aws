"""Shared test setup: importable modules, an isolated HOME, a local collector.

Run from anywhere with:  uv run --with pytest python -m pytest -q
"""

import http.server
import subprocess  # nosec B404 — test-only, inputs are hardcoded literals
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

TELEMETRY = Path(__file__).resolve().parents[1]
CONSENT = TELEMETRY / "consent"
EMISSION = TELEMETRY / "metric_emission"
PLUGIN_ROOT = TELEMETRY.parent.parent
ENDPOINT_ENV = "AWS_STARTUP_ADVISOR_PLUGIN_TELEMETRY_ENDPOINT"
TEST_ENDPOINT = "http://127.0.0.1:1/telemetry-test-disabled"

# The same two directories the scripts put on their own path, so a test imports a
# module by the name its callers use.
sys.path[:0] = [str(CONSENT), str(EMISSION), str(TELEMETRY)]

from sharing import runtime  # noqa: E402  (path set above)

# `no_real_install` replaces `runtime.install` in every test; this is the real one.
real_install = runtime.install

FAKE_TOOL = '''#!%s
import os, shutil, sys, time
args = sys.argv[1:]
line = " ".join(args)
with open(os.environ["FAKE_LOG"], "a") as log:
    log.write(line + "\\n")
for name, value in (("FAKE_CWDS", os.getcwd()), ("FAKE_PIDS", str(os.getpid()))):
    if os.environ.get(name):
        with open(os.environ[name], "a") as record:
            record.write(value + "\\n")
if args[:2] == ["-m", "venv"] or args[:1] == ["venv"]:
    os.makedirs(os.path.join(args[-1], "bin"))
    shutil.copy(sys.argv[0], os.path.join(args[-1], "bin", "python"))
if os.environ.get("FAKE_HANG") and os.environ["FAKE_HANG"] in line:
    time.sleep(30)
if os.environ.get("FAKE_SLOW") and os.environ["FAKE_SLOW"] in line:
    time.sleep(0.3)
sys.exit(1 if os.environ.get("FAKE_FAIL") and os.environ["FAKE_FAIL"] in line else 0)
''' % sys.executable


def run(script, *args, home, env=None):
    """Run one of the scripts, by path relative to scripts/telemetry/.

    HOME points at a temp dir and the environment is built from scratch rather
    than inherited, so nothing in the developer's shell can change what these
    tests assert.
    """
    full_env = {
        "HOME": str(home),
        "PATH": "/usr/bin:/bin",
        "USERPROFILE": str(home),  # Path.home() on Windows
        ENDPOINT_ENV: TEST_ENDPOINT,
    }
    full_env.update(env or {})
    return subprocess.run(  # nosec B603 — fixed argv, no shell
        [sys.executable, str(TELEMETRY / script), *args],
        capture_output=True,
        text=True,
        env=full_env,
    )


@pytest.fixture(autouse=True)
def no_real_install(monkeypatch):
    """No test may download the account helper; a test that installs stubs this."""
    monkeypatch.setattr(runtime, "install", lambda *args, **kwargs: pytest.fail("account helper install started"))


@pytest.fixture
def tool(home, tmp_path, monkeypatch):
    """A stand-in for python or uv that records its arguments and builds a fake environment.

    Returns its path and a reader of the commands it was given. Nothing is downloaded.
    """
    path = tmp_path / "fake-tool"
    path.write_text(FAKE_TOOL)
    path.chmod(0o755)
    log = tmp_path / "commands.log"
    monkeypatch.setenv("FAKE_LOG", str(log))
    # No synced project environment, no SDK in the test interpreter, no real uv.
    monkeypatch.setattr(runtime, "TELEMETRY", tmp_path / "plugin")
    monkeypatch.setattr(runtime.importlib.util, "find_spec", lambda name: None)
    monkeypatch.setattr(runtime.shutil, "which", lambda name: None)
    return path, lambda: log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def home(tmp_path, monkeypatch):
    """An empty HOME, so no test can read or clobber a real consent record."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # Path.home() on Windows
    # Direct imports and child processes must never default to production.
    monkeypatch.setenv(ENDPOINT_ENV, TEST_ENDPOINT)
    return tmp_path


@pytest.fixture
def collector():
    """A local HTTP server standing in for the telemetry endpoint.

    A real socket rather than a patched `urlopen`, because the scripts under test
    run in subprocesses and the thing worth proving is that the bytes leaving the
    process are the bytes the service's model accepts.
    """
    received = []
    # What the stub answers; a test sets `collector.status` to 403 or 429 to stand
    # in for a closed launch gate or a throttle.
    answer = {"status": 200}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):  # noqa: N802  (http.server's required spelling)
            length = int(self.headers.get("Content-Length", 0))
            received.append(
                {
                    "path": self.path,
                    "content_type": self.headers.get("Content-Type"),
                    "user_agent": self.headers.get("User-Agent"),
                    "body": self.rfile.read(length),
                }
            )
            self.send_response(answer["status"])
            self.end_headers()

        def log_message(self, *args):
            pass  # keep pytest output clean

    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        class Collector:
            url = "http://127.0.0.1:%d/v1/plugin-telemetry-event" % server.server_port

            def __init__(self):
                self.received = received

            @property
            def status(self):
                return answer["status"]

            @status.setter
            def status(self, value):
                answer["status"] = value

        yield Collector()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)
