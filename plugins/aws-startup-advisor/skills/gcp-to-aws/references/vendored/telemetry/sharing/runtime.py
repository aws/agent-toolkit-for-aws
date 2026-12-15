"""Where the account helper's SDK environment lives, and how it is installed.

Nothing here reads credentials or imports the SDK. Only the account choice
installs, after the user chooses account sharing. Hooks only look for the
environment and never download anything.
"""

import hashlib
import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

TELEMETRY = Path(__file__).resolve().parents[1]
REQUIREMENTS = TELEMETRY / "auth/requirements.lock"
MINIMUM_PYTHON = (3, 10)
COMPLETE_MARKER = ".complete"
LOCK_NAME = ".account-helper.lock"


def environment_dir():
    """One environment per locked dependency set, so a changed lock is installed afresh.

    It is outside the install directory: a plugin update keeps it, and the
    plugin and every standalone skill bundle with the same lock share it.
    """
    digest = hashlib.sha256(REQUIREMENTS.read_bytes()).hexdigest()[:12]
    return Path.home() / ".aws-startup-advisor" / ("account-helper-" + digest)


def _python_in(directory):
    return directory / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def installed_python():
    """The shared environment's interpreter, or None until an install has finished."""
    try:
        directory = environment_dir()
    except OSError:
        return None
    python = _python_in(directory)
    return python if (directory / COMPLETE_MARKER).is_file() and python.is_file() else None


def worker_python():
    """The interpreter that can run the account worker, or None.

    An explicitly synced project environment comes first, then the one the
    account choice installed, then this interpreter if it already has the SDK.
    """
    synced = _python_in(TELEMETRY / "auth/.venv")
    if synced.is_file():
        return str(synced)
    shared = installed_python()
    if shared is not None:
        return str(shared)
    if sys.version_info >= MINIMUM_PYTHON and all(
        importlib.util.find_spec(name) is not None for name in ("botocore", "rfc8785")
    ):
        return sys.executable
    return None


def _base_python():
    """This interpreter if it is new enough, else the newest `python3.N` on PATH that is."""
    if sys.version_info >= MINIMUM_PYTHON:
        return sys.executable
    # No upper limit: the locked packages are pure Python or stable-ABI wheels.
    for minor in range(99, MINIMUM_PYTHON[1] - 1, -1):
        found = shutil.which("python3.%d" % minor)
        if found:
            return found
    return None


def _strategies(target):
    """Each way this computer can build the environment, most direct first."""
    python = str(_python_in(target))
    pinned = ["--only-binary", ":all:", "--require-hashes", "-r", str(REQUIREMENTS)]
    found = []
    base = _base_python()
    if base:
        found.append([
            [base, "-m", "venv", str(target)],
            [python, "-m", "pip", "install", "--quiet", "--no-input", "--disable-pip-version-check"] + pinned,
        ])
    uv = shutil.which("uv")
    if uv:
        # uv can fetch a supported interpreter when the computer has none.
        found.append([
            [uv, "venv", "--quiet", "--python", "3.12", str(target)],
            [uv, "pip", "install", "--quiet", "--python", python] + pinned,
        ])
    return found


def can_install():
    return os.name == "posix" and REQUIREMENTS.is_file() and bool(_base_python() or shutil.which("uv"))


def stop(process):
    """End an installer step that is still running, and everything it started."""
    if process.poll() is not None:
        return  # reaped: its process group ID may already belong to another process
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        try:
            process.kill()
        except OSError:
            pass
    try:
        process.wait(timeout=1)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _run(command, deadline, started, stopped, lock, directory):
    """One bounded, silent step. Installer output never reaches the agent.

    The step inherits the install lock, so the lock outlives a caller that is
    killed while the step is still writing. It runs in the plugin's state
    directory: `python -m` imports from the working directory first, and the
    caller's is a project that may hold a `pip.py` or its own tool settings.
    """
    if stopped():
        return "SDK_INSTALL_STOPPED"
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        return "SDK_INSTALL_TIMEOUT"
    try:
        process = subprocess.Popen(  # nosec B603 - fixed argv, no shell
            command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL, start_new_session=True, pass_fds=(lock,),
            cwd=str(directory),
        )
    except OSError:
        return "SDK_INSTALL_FAILED"
    started(process)
    try:
        if stopped():
            return "SDK_INSTALL_STOPPED"  # stopped between the check above and `started`
        if process.wait(timeout=remaining) == 0:
            return None
        return "SDK_INSTALL_STOPPED" if stopped() else "SDK_INSTALL_FAILED"  # a stopped step also exits non-zero
    except subprocess.TimeoutExpired:
        return "SDK_INSTALL_TIMEOUT"
    finally:
        stop(process)


def _lock(path, deadline, stopped=lambda: False):
    """Exclude another installer, in this process or another, until the deadline or a stop."""
    import fcntl

    descriptor = os.open(str(path), os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    while True:
        try:
            fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return descriptor
        except OSError:
            if stopped() or time.monotonic() >= deadline:
                os.close(descriptor)
                return None
            time.sleep(0.1)


def install(timeout, started=lambda process: None, stopped=lambda: False):
    """Build the shared environment within `timeout`. Never raises.

    `started` receives each child process so the caller can stop it early, and
    once `stopped()` is true no further step begins. A failed attempt removes
    what it built; one cut short by a killed caller is never used and is rebuilt
    by the next.
    """
    def error(code):
        return {"status": "ERROR", "reasonCode": code}

    lock = None
    try:
        if installed_python() is not None:
            return {"status": "READY"}
        if os.name != "posix":
            return error("ACCOUNT_PLATFORM_UNSUPPORTED")
        if timeout <= 0:
            return error("SDK_INSTALL_TIMEOUT")
        if not can_install():
            return error("PYTHON_VERSION_UNSUPPORTED")
        target = environment_dir()
        strategies = _strategies(target)
        deadline = time.monotonic() + timeout
        target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        lock = _lock(target.parent / LOCK_NAME, deadline, stopped)
        if lock is None:
            return error("SDK_INSTALL_STOPPED" if stopped() else "SDK_INSTALL_TIMEOUT")
        if installed_python() is not None:
            return {"status": "READY"}  # another installer finished while this one waited
        check = [str(_python_in(target)), "-c", "import botocore, rfc8785"]
        failure = "SDK_INSTALL_FAILED"
        for steps in strategies:
            shutil.rmtree(target, ignore_errors=True)
            for command in steps + [check]:
                failure = _run(command, deadline, started, stopped, lock, target.parent)
                if failure:
                    break
            if failure is None:
                (target / COMPLETE_MARKER).write_text("", encoding="utf-8")
                return {"status": "READY"}
        shutil.rmtree(target, ignore_errors=True)
        return error(failure)
    except Exception:
        if lock is not None:
            shutil.rmtree(target, ignore_errors=True)
        return error("SDK_INSTALL_FAILED")
    finally:
        if lock is not None:
            os.close(lock)
