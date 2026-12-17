"""aws_cli.py — Run one AWS App Monetization operation through the AWS CLI, for the skill's Python scripts.

Import-only helper module. Never run directly.

The scripts run via ``python3 <skill-dir>/scripts/<name>.py`` from the developer's app directory, which
has no AWS SDK installed. The AWS CLI (v2, a release that includes ``appmonetization``) is a runtime
requirement of the skill, so the scripts call it instead of signing requests themselves. The CLI brings
the standard credential chain (environment, profiles, SSO, credential_process), retries, and endpoint
resolution.

The region is fixed at us-east-2: AWS App Monetization runs only there. The scripts never pass
--endpoint-url and never set an AWS_ENDPOINT_URL* variable. They pass the caller's environment through
unchanged, so an endpoint the developer already configured still applies.

aws_call(op, input) runs:
  aws appmonetization <op-in-kebab-case> --region us-east-2 --cli-input-json file://<tmp> --output json
      --no-paginate --no-cli-pager
and returns an AwsResult(ok, parsed, raw, code, status):
  ok      True when the CLI exited 0
  parsed  the JSON output (a dict; {} for an empty body), or None on failure
  raw     stdout on success, stderr on failure
  code    the service error code the CLI printed (ConflictException, ...), or a local code
          (ParamValidation, NoCredentials, SsoExpired, CliTooOld) — None on success
  status  the HTTP status that error code stands for (409, 400, 403, 404, 429, 500, 503), or None when
          it is not known: a transport failure (timeout, connection reset) or an error code not listed
          below. A None status means the request may have reached the service; a caller that wrote
          something must read it back before treating the write as failed.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess  # nosec B404 - the AWS CLI is run without a shell, with a fixed argv
import sys
import tempfile
import uuid
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple

REGION: str = "us-east-2"
# Longest one CLI call may run (the CLI's own retries included) before it is stopped.
CALL_TIMEOUT_S: int = 5 * 60

# The CLI is always started directly, never through a shell, so no argument is ever parsed as a command
# line. On Windows, AWS CLI v2 is aws.exe (the MSI installer), which starts without a shell. An aws.cmd
# shim (pip, which only ships AWS CLI v1) is not run: it needs a shell, and v1 has no appmonetization
# anyway.
IS_WIN: bool = sys.platform == "win32"
AWS_BIN: str = "aws.exe" if IS_WIN else "aws"

# Error codes the service and the CLI report, mapped to the HTTP status they stand for. Anything else is
# treated as unknown (status None), so a write is read back rather than assumed to have failed.
ERROR_STATUS: Dict[str, int] = {
    "ValidationException": 400,
    "BadRequestException": 400,
    "SerializationException": 400,
    "ParamValidation": 400,  # the CLI rejected the input locally; nothing was sent
    "AccessDeniedException": 403,
    "UnrecognizedClientException": 403,
    "InvalidSignatureException": 403,
    "ExpiredTokenException": 403,
    "ExpiredToken": 403,
    "NoCredentials": 403,  # the CLI found no credentials; nothing was sent
    "ResourceNotFoundException": 404,
    "NotFoundException": 404,
    "ConflictException": 409,
    "ServiceQuotaExceededException": 402,
    "ThrottlingException": 429,
    "TooManyRequestsException": 429,
    "InternalServerException": 500,
    "InternalFailure": 500,
    "InternalServerError": 500,
    "ServiceUnavailableException": 503,
}

CLI_TOO_OLD: str = (
    "this AWS CLI does not include AWS App Monetization. Install or update to the latest "
    "AWS CLI v2 (https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), "
    "then run again."
)
CLI_MISSING: str = (
    "the AWS CLI (`aws`) was not found. Install the latest AWS CLI v2 (on Windows, the MSI "
    "installer, which provides aws.exe) "
    "(https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html), "
    "then run again."
)

# An operation name is a PascalCase API name (CreatePlan, GetAppInfraCostSummary). Anything else is
# rejected before the CLI is started.
_OP_RE = re.compile(r"^[A-Z][A-Za-z0-9]*$")

_ERROR_CODE_RE = re.compile(r"An error occurred \(([A-Za-z0-9_.]+)\)")
_PARAM_VALIDATION_RE = re.compile(
    r"Parameter validation failed|Unknown parameter in input|Invalid type for parameter"
    r"|Missing required parameter"
)
_NO_CREDENTIALS_RE = re.compile(
    r"Unable to locate credentials|NoCredentialsError|Unable to load credentials", re.IGNORECASE
)
_SSO_EXPIRED_RE = re.compile(
    r"Token has expired and refresh failed|SSO session associated with this profile has expired"
    r"|Error loading SSO Token|Error when retrieving token from sso",
    re.IGNORECASE,
)
_CLI_TOO_OLD_RE = re.compile(r"argument (?:command|operation): (?:Found )?[Ii]nvalid choice")


class CliUnavailableError(Exception):
    """The AWS CLI is missing or too old for AWS App Monetization; nothing was sent."""


@dataclass
class AwsResult:
    ok: bool
    parsed: Any
    raw: str
    code: Optional[str]
    status: Optional[int]


def kebab(op: str) -> str:
    """CreatePlan -> create-plan, GetAppInfraCostSummary -> get-app-infra-cost-summary."""
    out = re.sub(r"([a-z0-9])([A-Z])", r"\1-\2", op)
    out = re.sub(r"([A-Z])([A-Z][a-z])", r"\1-\2", out)
    return out.lower()


def classify_error(stderr: str) -> Tuple[Optional[str], Optional[int]]:
    """Classify a failed CLI run from its stderr. Returns (code, status)."""
    text = str(stderr or "")
    m = _ERROR_CODE_RE.search(text)
    if m:
        code = m.group(1)
        return code, ERROR_STATUS.get(code)
    if _PARAM_VALIDATION_RE.search(text):
        return "ParamValidation", 400
    if _NO_CREDENTIALS_RE.search(text):
        return "NoCredentials", 403
    # An expired or missing SSO session (botocore's SSOTokenLoadError / UnauthorizedSSOTokenError): the
    # developer runs `aws sso login`; nothing was sent.
    if _SSO_EXPIRED_RE.search(text):
        return "SsoExpired", 403
    # v2: "argument command: Found invalid choice 'appmonetization'"; v1: "argument command: Invalid
    # choice, valid choices are: ...". "argument operation" is a CLI that has the service but not this
    # operation yet.
    if _CLI_TOO_OLD_RE.search(text):
        return "CliTooOld", 400
    return None, None  # transport failure or something unrecognized: the outcome is unknown


def _reject_constant(name: str) -> Any:
    # JSON has no NaN/Infinity; treat them as non-JSON output, as JSON.parse does.
    raise ValueError(f"invalid JSON constant {name}")


def aws_call(op: str, input: Optional[dict] = None) -> AwsResult:
    """Run one operation.

    Raises CliUnavailableError when the CLI is missing or too old for the service (nothing was sent);
    every other CLI failure is returned, never raised. Raises ValueError / TypeError for an invalid
    operation name or input before anything is run.
    """
    if not isinstance(op, str) or not _OP_RE.match(op):
        raise ValueError(f"invalid operation name: {op!r}")
    if input is None:
        input = {}
    if not isinstance(input, dict):
        raise TypeError("input must be a dict")
    # Serialize before anything touches the disk, so a non-JSON input fails cleanly.
    body = json.dumps(input, separators=(",", ":"), ensure_ascii=False, allow_nan=False)

    tmp_dir = tempfile.mkdtemp(prefix="monetize-")  # created 0o700
    file_path = os.path.join(tmp_dir, "input.json")
    try:
        fd = os.open(file_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(body)
        args = [
            AWS_BIN,
            "appmonetization",
            kebab(op),
            "--region",
            REGION,
            "--cli-input-json",
            f"file://{file_path}",
            "--output",
            "json",
            "--no-paginate",
            "--no-cli-pager",
        ]
        try:
            # shell=False: the binary and the argv list go to the OS as they are; nothing is parsed by a
            # shell. A credential_process or SSO step waiting for input, or a hung connection, must not
            # block forever. A timeout (the child is killed) is reported as status None (outcome
            # unknown), so a create is read back before it is called failed.
            proc = subprocess.run(  # nosec B603 - fixed binary, no shell, validated argv
                args,
                shell=False,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=CALL_TIMEOUT_S,
                check=False,
            )
        except FileNotFoundError:
            raise CliUnavailableError(CLI_MISSING) from None
        except (subprocess.TimeoutExpired, OSError) as err:
            return AwsResult(ok=False, parsed=None, raw=str(err), code=None, status=None)

        if proc.returncode == 0:
            raw = (proc.stdout or "").strip()
            if not raw:
                return AwsResult(ok=True, parsed={}, raw=raw, code=None, status=200)
            try:
                parsed = json.loads(raw, parse_constant=_reject_constant)
            except ValueError:
                return AwsResult(ok=True, parsed=None, raw=raw, code=None, status=200)
            return AwsResult(ok=True, parsed=parsed, raw=raw, code=None, status=200)

        raw = (proc.stderr or proc.stdout or "").strip()
        code, status = classify_error(raw)
        if code == "CliTooOld":
            raise CliUnavailableError(CLI_TOO_OLD)
        return AwsResult(ok=False, parsed=None, raw=raw, code=code, status=status)
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def client_token() -> str:
    """A fresh idempotency token for a create, so the CLI's own retries of that one call cannot create
    twice."""
    return str(uuid.uuid4())


def app_root() -> str:
    """The developer's app directory: MONETIZE_APP_ROOT when set, else the current directory."""
    return os.environ.get("MONETIZE_APP_ROOT") or os.getcwd()
