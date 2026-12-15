"""The account helper environment: where it is found and how the account choice installs it.

Every installer here is a local fake. No test downloads anything.
"""

import os
import re
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from conftest import TELEMETRY, real_install as install

sys.path.insert(0, str(TELEMETRY))
from sharing import credentials, runtime


def test_install_builds_the_pinned_environment_and_the_worker_uses_it(home, tool, monkeypatch, tmp_path):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.chdir(project)
    monkeypatch.setenv("FAKE_CWDS", str(tmp_path / "cwds"))
    target = runtime.environment_dir()
    (target / "left-by-an-interrupted-attempt").mkdir(parents=True)
    started = []
    assert runtime.worker_python() is None

    assert install(10, started.append) == {"status": "READY"}

    python = target / "bin/python"
    assert commands() == [
        "-m venv %s" % target,
        "-m pip install --quiet --no-input --disable-pip-version-check"
        " --only-binary :all: --require-hashes -r %s" % runtime.REQUIREMENTS,
        "-c import botocore, rfc8785",
    ]
    assert len(started) == 3
    # No step runs in the caller's project, where `python -m` would import its files.
    assert set((tmp_path / "cwds").read_text().split()) == {os.path.realpath(str(target.parent))}
    assert not (target / "left-by-an-interrupted-attempt").exists()
    assert runtime.installed_python() == python
    assert credentials._command() == [str(python), str(credentials.WORKER)]
    # A second request finds the environment and runs nothing.
    assert install(10) == {"status": "READY"}
    assert len(commands()) == 3


def test_two_installs_at_once_build_the_environment_once(home, tool, monkeypatch):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setenv("FAKE_SLOW", "pip install")

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: install(10), range(2)))

    assert results == [{"status": "READY"}, {"status": "READY"}]
    assert len(commands()) == 3


def test_install_uses_uv_when_no_supported_python_is_present(home, tool, monkeypatch):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: None)
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "uv" else None)
    target = runtime.environment_dir()

    assert runtime.can_install()
    assert install(10) == {"status": "READY"}

    assert commands()[:2] == [
        "venv --quiet --python 3.12 %s" % target,
        "pip install --quiet --python %s --only-binary :all: --require-hashes -r %s"
        % (target / "bin/python", runtime.REQUIREMENTS),
    ]


def test_install_falls_back_to_uv_when_the_python_environment_cannot_be_built(home, tool, monkeypatch):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "uv" else None)
    monkeypatch.setenv("FAKE_FAIL", "-m venv")
    target = runtime.environment_dir()

    assert install(10) == {"status": "READY"}

    assert commands() == [
        "-m venv %s" % target,
        "venv --quiet --python 3.12 %s" % target,
        "pip install --quiet --python %s --only-binary :all: --require-hashes -r %s"
        % (target / "bin/python", runtime.REQUIREMENTS),
        "-c import botocore, rfc8785",
    ]
    assert runtime.installed_python() == target / "bin/python"


@pytest.mark.parametrize("fault,step,timeout,code", [
    ("FAKE_FAIL", "pip install", 10, "SDK_INSTALL_FAILED"),
    ("FAKE_FAIL", "import botocore", 10, "SDK_INSTALL_FAILED"),
    ("FAKE_HANG", "pip install", 0.5, "SDK_INSTALL_TIMEOUT"),
])
def test_failed_or_slow_install_leaves_no_environment(home, tool, monkeypatch, fault, step, timeout, code):
    path, _ = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setenv(fault, step)
    started = time.monotonic()

    assert install(timeout) == {"status": "ERROR", "reasonCode": code}

    assert time.monotonic() - started < 5
    assert not (runtime.environment_dir()).exists()
    assert runtime.worker_python() is None


def test_timed_out_install_does_not_start_the_uv_fallback(home, tool, monkeypatch):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "uv" else None)
    monkeypatch.setenv("FAKE_HANG", "-m pip install")

    assert install(1) == {"status": "ERROR", "reasonCode": "SDK_INSTALL_TIMEOUT"}

    assert not any(line.startswith("venv ") for line in commands())


def test_stopped_install_ends_its_step_and_starts_no_other(home, tool, monkeypatch):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "uv" else None)
    monkeypatch.setenv("FAKE_HANG", "-m venv")
    steps = []

    # The caller stops the install as its first step starts.
    began = time.monotonic()
    result = install(10, steps.append, lambda: bool(steps))

    assert result == {"status": "ERROR", "reasonCode": "SDK_INSTALL_STOPPED"}
    assert time.monotonic() - began < 5  # at once, not when the step would have timed out
    assert len(steps) == 1 and steps[0].poll() is not None
    assert len(commands()) <= 1
    assert runtime.worker_python() is None


CALLER = """
import sys
sys.path.insert(0, sys.argv[1])
from sharing import runtime
runtime._base_python = lambda: sys.argv[2]
runtime.shutil.which = lambda name: None
runtime.install(30)
"""


def test_install_lock_outlives_a_caller_killed_while_a_step_is_writing(home, tool, monkeypatch, tmp_path):
    path, commands = tool
    pids = tmp_path / "pids"
    monkeypatch.setenv("FAKE_PIDS", str(pids))
    monkeypatch.setenv("FAKE_HANG", "pip install")
    lock = home / ".aws-startup-advisor" / runtime.LOCK_NAME
    caller = subprocess.Popen([sys.executable, "-c", CALLER, str(TELEMETRY), str(path)])
    try:
        waited = time.monotonic() + 10
        while not any("pip install" in line for line in commands()):
            assert time.monotonic() < waited, "the install never reached its download step"
            time.sleep(0.05)
        caller.kill()
        caller.wait(timeout=5)

        # The orphaned step still holds the lock, so no second install builds over it.
        assert runtime._lock(lock, time.monotonic() + 0.3) is None
    finally:
        caller.kill()
        for pid in pids.read_text().split() if pids.exists() else []:
            try:
                os.kill(int(pid), signal.SIGKILL)
            except OSError:
                pass

    freed = runtime._lock(lock, time.monotonic() + 5)
    assert freed is not None
    os.close(freed)


def test_stop_ends_the_wait_for_another_installers_lock(home, tool, monkeypatch):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    lock = home / ".aws-startup-advisor" / runtime.LOCK_NAME
    lock.parent.mkdir(mode=0o700)
    held = runtime._lock(lock, time.monotonic() + 5)
    try:
        started = time.monotonic()
        stopped = lambda: time.monotonic() - started > 0.3  # the command is told to stop while it waits
        assert install(30, stopped=stopped) == {"status": "ERROR", "reasonCode": "SDK_INSTALL_STOPPED"}
        assert time.monotonic() - started < 3
        assert commands() == []
    finally:
        os.close(held)


def test_finished_step_is_never_signalled(home, monkeypatch):
    step = subprocess.Popen([sys.executable, "-c", "pass"], start_new_session=True)
    step.wait(timeout=10)
    monkeypatch.setattr(runtime.os, "killpg", lambda *args: pytest.fail("signalled a process group that has ended"))

    runtime.stop(step)


def test_command_on_an_older_python_installs_with_any_newer_one_on_the_path(home, tool, monkeypatch):
    path, commands = tool
    # The command runs on Python 3.9, and the only newer interpreter is later than any this code names.
    monkeypatch.setattr(runtime, "sys", SimpleNamespace(version_info=(3, 9, 6), executable=sys.executable))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "python3.14" else None)

    assert runtime.can_install()
    assert install(10) == {"status": "READY"}

    assert commands()[0] == "-m venv %s" % runtime.environment_dir()
    assert not any(line.startswith("venv ") for line in commands())


def test_computer_without_python_3_10_or_uv_cannot_install(home, tool, monkeypatch):
    monkeypatch.setattr(runtime, "_base_python", lambda: None)

    assert not runtime.can_install()
    assert install(10) == {"status": "ERROR", "reasonCode": "PYTHON_VERSION_UNSUPPORTED"}


def test_changed_lock_is_installed_afresh_and_the_old_environment_is_not_used(home, tool, monkeypatch, tmp_path):
    path, commands = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    assert install(10) == {"status": "READY"}
    built_from_the_old_lock = runtime.installed_python()
    bumped = tmp_path / "requirements.lock"
    bumped.write_bytes(runtime.REQUIREMENTS.read_bytes() + b"# a dependency was bumped\n")
    monkeypatch.setattr(runtime, "REQUIREMENTS", bumped)

    assert runtime.worker_python() is None
    assert install(10) == {"status": "READY"}

    assert runtime.installed_python() not in (None, built_from_the_old_lock)
    assert len(commands()) == 6


def test_explicitly_synced_project_environment_comes_first(home, tool, monkeypatch):
    path, _ = tool
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    assert install(10) == {"status": "READY"}
    synced = runtime.TELEMETRY / "auth/.venv/bin/python"
    synced.parent.mkdir(parents=True)
    synced.write_text("")

    assert runtime.worker_python() == str(synced)


def test_pinned_requirements_match_the_project_lock():
    lock = (TELEMETRY / "auth/uv.lock").read_text()
    locked = set(re.findall(r'\[\[package\]\]\nname = "([^"]+)"\nversion = "([^"]+)"', lock))
    locked.discard(("startup-advisor-account-reporting", "0.1.0"))
    pinned = set(re.findall(r"^([a-z0-9-]+)==(\S+) \\$", runtime.REQUIREMENTS.read_text(), re.M))

    assert pinned == locked
