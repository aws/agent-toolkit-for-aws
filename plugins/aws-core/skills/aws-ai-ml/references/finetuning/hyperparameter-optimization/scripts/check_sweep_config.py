# NOTEBOOK_EXEMPT: command-line check the agent runs before asking for launch
# approval; never rendered as a notebook.

# Check Sweep Config

"""Check a project's sweep files and print every problem, then the hash to approve.

    python <project>/scripts/check_sweep_config.py <project>

Reads and hashes <project>/sweep_config.json (the
HyperparameterOptimizer.from_config_file() shape) and <project>/sweep_target.json
({"region": ...}); from_config_file() reads sweep_config.json
again to build the optimizer. Then, in order:

1. Offline: checks sweep_target.json, then builds the optimizer from
   sweep_config.json with no session. No AWS call.
2. Online: builds a session for the target and runs HyperparameterOptimizer.validate(),
   which makes read-only AWS calls and creates nothing.

Prints ``OK sha256=<hex>`` only when both pass. The launch approval names that hash,
which covers both files, so an edit to either needs a new yes.

Exit codes: 0 valid; 1 one or more problems, all listed; 2 usage error, missing file
or invalid JSON.

sweep_launcher.py and sweep_status.py import the helpers below, so the hash and the
target rule live in one place.
"""

# Imports

import argparse
import hashlib
import json
import os
import re
import sys

EXIT_OK = 0
EXIT_ERRORS = 1
EXIT_USAGE = 2

CONFIG_NAME = "sweep_config.json"
TARGET_NAME = "sweep_target.json"
APPROVAL_NAME = "launch_approval.json"
#: The files the approval hash covers, in hash order.
HASHED_FILES = (CONFIG_NAME, TARGET_NAME)
NOTHING_SUBMITTED = "Nothing was submitted."

_REGION = re.compile(r"[a-z]{2}(-[a-z]+)+-\d")
_PLACEHOLDER = re.compile(r"\[[A-Z][A-Z0-9_]*\]")
_SHA256 = re.compile(r"[0-9a-f]{64}")


class SweepFilesError(Exception):
    """A sweep file is missing, unreadable, or not valid JSON."""


class LaunchNotApproved(RuntimeError):
    """launch_approval.json does not name the exact bytes being launched."""


class Loaded:
    """Both sweep files, read once: their bytes, the parsed target and the hash."""

    def __init__(self, project_dir, raw):
        self.project_dir = project_dir
        self.raw = raw
        self.config_path = os.path.join(project_dir, CONFIG_NAME)
        self.target = json.loads(raw[TARGET_NAME].decode("utf-8"))
        self.sha256 = files_sha256(raw)


# Helpers


def files_sha256(raw):
    """SHA-256 over every file in HASHED_FILES: name, byte length, then the bytes.

    The length keeps the boundary between the files fixed, so moving bytes from
    one file into the other changes the hash.
    """
    digest = hashlib.sha256()
    for name in HASHED_FILES:
        data = raw[name]
        digest.update(f"{name}\0{len(data)}\0".encode("utf-8"))
        digest.update(data)
    return digest.hexdigest()


def load(project_dir):
    """Read both sweep files once. Raises :class:`SweepFilesError`."""
    raw = {}
    for name in HASHED_FILES:
        path = os.path.join(project_dir, name)
        try:
            with open(path, "rb") as handle:
                raw[name] = handle.read()
        except OSError as exc:
            raise SweepFilesError(f"cannot read {path} ({exc}).") from exc
        try:
            json.loads(raw[name].decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as exc:
            raise SweepFilesError(f"{path} is not valid JSON ({exc}).") from exc
    return Loaded(project_dir, raw)


def target_problems(target):
    """Every problem in the parsed sweep_target.json, as a list of messages."""
    if not isinstance(target, dict):
        return [f"{TARGET_NAME}: expected an object with region."]
    problems = []
    extra = sorted(set(target) - {"region"})
    if extra:
        problems.append(f"{TARGET_NAME}: unknown keys {extra}; only region is allowed.")
    region = target.get("region")
    if not isinstance(region, str) or not _REGION.fullmatch(region):
        problems.append(
            f"{TARGET_NAME}.region: expected a Region such as us-west-2, " f"got {region!r}."
        )
    if isinstance(region, str) and _PLACEHOLDER.search(region):
        problems.append(f"{TARGET_NAME}.region: still holds the placeholder {region!r}.")
    return problems


def apply_target(target, environ=None):
    """Point this process at the target before any SageMaker client is built."""
    environ = os.environ if environ is None else environ
    environ["AWS_REGION"] = target["region"]
    environ["AWS_DEFAULT_REGION"] = target["region"]


def require_target(loaded):
    """Raise ValueError listing every target problem."""
    problems = target_problems(loaded.target)
    if problems:
        raise ValueError("\n".join(problems + [NOTHING_SUBMITTED]))


def session_for(target):
    """A SageMaker session in the target's Region, on the default credential chain.

    Default chain only: a named profile could check one account and
    launch in another.
    """
    import boto3
    from sagemaker.core.helper.session_helper import Session

    apply_target(target)
    return Session(boto_session=boto3.Session(region_name=target["region"]))


def check_launch_approval(loaded):
    """Raise :class:`LaunchNotApproved` unless the approval names these exact bytes.

    The agent writes launch_approval.json only after the user said yes to the check
    output, so the hash binds the yes to one pair of files: any edit to either,
    whitespace included, needs a new yes. Approvals do not expire.
    """
    path = os.path.join(loaded.project_dir, APPROVAL_NAME)
    refusal = (
        f"launch not approved for these exact files (sha {loaded.sha256}). Show "
        f"the check output and get an explicit yes. {NOTHING_SUBMITTED}"
    )
    try:
        with open(path, "rb") as handle:
            approval = json.loads(handle.read().decode("utf-8"))
    except FileNotFoundError:
        raise LaunchNotApproved(f"{path} does not exist. {refusal}") from None
    except (OSError, UnicodeDecodeError, ValueError) as exc:
        raise LaunchNotApproved(f"{path} is not readable JSON ({exc}). {refusal}") from exc
    sha = approval.get("config_sha256") if isinstance(approval, dict) else None
    if not isinstance(sha, str) or not _SHA256.fullmatch(sha):
        raise LaunchNotApproved(f"{path}: config_sha256 is not 64 lower-case hex. {refusal}")
    if sha != loaded.sha256:
        raise LaunchNotApproved(
            f"{path}: config_sha256 is {sha}, but the sweep files "
            f"are now {loaded.sha256}. {refusal}"
        )


# Command Line


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check a project's sweep files before asking to launch the sweep."
    )
    parser.add_argument("project", help="the project dir holding sweep_config.json")
    # argparse itself exits 2 on a usage error.
    args = parser.parse_args(argv)

    try:
        loaded = load(args.project)
    except SweepFilesError as exc:
        print(f"ERROR {exc}", file=sys.stderr)
        return EXIT_USAGE

    problems = target_problems(loaded.target)
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} problem(s) in {TARGET_NAME}")
        return EXIT_ERRORS

    from sagemaker.core import Attribution, set_attribution

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

    from sagemaker.train.hyperparameter_optimization import (
        ConfigError,
        ConfigInvalid,
        HyperparameterOptimizer,
    )

    try:
        # Offline: no session, so the constructor makes no AWS call.
        HyperparameterOptimizer.from_config_file(loaded.config_path)
        # Online, read-only: account, role, MLflow app, model and trainer checks.
        HyperparameterOptimizer.from_config_file(
            loaded.config_path, sagemaker_session=session_for(loaded.target)
        ).validate()
    except ConfigInvalid as exc:
        print(exc)
        print(f"problem(s) in {CONFIG_NAME}")
        return EXIT_ERRORS
    except ConfigError as exc:
        # The SDK's stricter parse: a duplicate key or NaN/Infinity.
        print(f"ERROR {exc}", file=sys.stderr)
        return EXIT_USAGE
    print(f"OK sha256={loaded.sha256}")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
