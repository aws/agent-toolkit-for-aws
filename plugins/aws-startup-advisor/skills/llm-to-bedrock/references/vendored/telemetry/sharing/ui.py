"""The sharing notice and the user's answer to it; account details never reach agent stdout."""

import hashlib
import json
import signal
import sys
import time
from pathlib import Path

TELEMETRY = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(TELEMETRY), str(TELEMETRY / "consent"), str(TELEMETRY / "metric_emission")]

import client
import notice
import record
from sharing import policy, runtime

# Under the two minutes a host commonly gives one command.
CHOICE_SECONDS = 100.0
# Left of that time for the account check that follows an install.
ACCOUNT_CHECK_SECONDS = 5.0
ACCOUNT_SAVE_SECONDS = 3.0

# The answers `cli.py sharing --choose` takes.
CHOICES = {"account": record.AWS_ACCOUNT, "anonymous": record.ANONYMOUS, "opt-out": record.OPT_OUT}
# Ends the notice in the output of `cli.py sharing`. What follows is one JSON object for the agent.
MARKER = "----- END OF THE NOTICE. The line below is for the agent, not for the user. -----"

SIGN_IN_HELP = (
    " Sign in with your existing AWS tool, then choose Sign in and share again. For an"
    " IAM Identity Center profile, use `aws sso login --profile <your-profile>`. AWS"
    " sign-in instructions: https://docs.aws.amazon.com/cli/latest/userguide/cli-configure-sso.html"
)
_SAVED = {
    record.AWS_ACCOUNT: "Sharing with your AWS account is saved. The account ID is in %s." % record.DISPLAY_STATE_PATH,
    record.ANONYMOUS: "Anonymous sharing is saved.",
}
_OUTCOME = {
    "OPT_OUT": "No usage data will be sent.",
    "SIGN_IN_REQUIRED": "Your AWS sign-in needs attention.",
    "CREDENTIALS_UNAVAILABLE": "Your AWS sign-in needs attention.",
    "SDK_UNAVAILABLE": "Install the account helper dependencies as described in the telemetry README, then try again.",
    "SDK_INSTALL_FAILED": "The AWS sign-in helper could not be installed. Check your network connection and that"
                          " Python can create virtual environments, then choose Sign in and share again.",
    "SDK_INSTALL_TIMEOUT": "Setting up the AWS sign-in helper took too long. Choose Sign in and share again to retry.",
    "PYTHON_VERSION_UNSUPPORTED": "Account sharing needs macOS or Linux with Python 3.10 or newer.",
    "ACCOUNT_REPORTING_DISABLED": "Account sharing is not available in this version.",
    "CHOICE_BUSY": "Your choice could not be saved while a report was being sent. Choose Sign in and share again.",
    "CHOICE_CHANGED": "Your choice changed during setup. Ask to change your sharing choice to continue.",
    "CHOICE_EXPIRED": "Setup took too long. Choose Sign in and share again to retry.",
    "CHOICE_NOT_SAVED": "Your choice could not be saved.",
    "OPT_OUT_NOT_SAVED": "Your opt-out could not be saved. Your previous sharing choice is unchanged, so sharing may"
                         " continue. Try again, or %s." % record.OPT_OUT_BY_HAND,
    "INTERNAL_ERROR": "Your choice could not be saved.",
    "NOTICE_NOT_SHOWN": "Your choice was not saved, because the notice has to be shown again first.",
    "NOTICE_RENEWAL_REQUIRED": "Your choice was not saved, because the notice changed during setup.",
    "SDK_INSTALL_STOPPED": "Setting up the AWS sign-in helper was interrupted. Choose Sign in and share again to retry.",
}
_UNCHECKED = "Your account could not be checked. You can retry or choose another sharing mode."
_KEPT = {
    record.ANONYMOUS: " Anonymous sharing is still on.",
    record.AWS_ACCOUNT: " Sharing with your current AWS account is still on.",
    None: " Nothing is shared until you choose.",
}


def status_result():
    """Only the mode and bounded outcome may be exposed to the coding agent."""
    return _status(record.read_state())


def notice_text():
    """The notice as the user must see it, then the question and its reference for the agent."""
    configured = policy.account_policy()
    asked = {"reference": _reference(configured), **_question(configured)}
    return "%s\n%s\n%s\n" % (_notice_body(configured), MARKER, json.dumps(asked))


def show_sharing(change=False):
    """The notice to relay, or the saved status when there is nothing to ask."""
    current = status_result()
    if not change and current["status"] in ("READY", "SKIPPED"):
        return current
    return notice_text()


def choose(mode, profile=None, reference=None, timeout=CHOICE_SECONDS):
    """Save the user's answer to the notice. Returns a bounded outcome and a message for them."""
    try:
        result = _choose(mode, profile, reference, time.monotonic() + timeout)
    except Exception as error:
        if mode == record.OPT_OUT:
            # A lost opt-out is the one failure that leaves sharing on, so it has its own words.
            code = "OPT_OUT_NOT_SAVED"
        else:
            code = "CHOICE_NOT_SAVED" if isinstance(error, (OSError, ValueError, KeyError, TypeError)) else "INTERNAL_ERROR"
        result = {"status": "ERROR", "reasonCode": code}
    if result["status"] == "READY":
        # The choice is saved before reporting, so a failed report cannot undo acceptance.
        try:
            client.send_consent_recorded()
        except Exception:
            pass
    return {**result, "message": _message(result)}


def resume_sharing():
    """Restore the choice a saved opt-out replaced, without showing the notice again."""
    current = status_result()
    if current.get("reasonCode") != "OPT_OUT":
        return current
    try:
        restored = record.resume_choice(
            lambda state: _status(state)["status"] == "READY", timeout=ACCOUNT_SAVE_SECONDS,
        )
    except record.StateBusyError:
        # A report in flight held the record. Nothing changed, and it can be tried again.
        return {"status": "ERROR", "reasonCode": "CHOICE_BUSY"}
    except OSError:
        return {"status": "ERROR", "reasonCode": "CHOICE_NOT_SAVED"}
    except ValueError:
        restored = None
    if restored is None:
        # No earlier choice, or its notice has changed: the notice has to ask.
        return {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_REQUIRED"}
    try:
        client.send_consent_recorded()
    except Exception:
        pass
    return status_result()


def _status(state):
    if state is None:
        return {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_REQUIRED"}
    mode = record.sharing_mode(state)
    result = {"reportingMode": mode} if mode else {}
    if state["consentStatus"] == record.OPT_OUT:
        return {**result, "status": "SKIPPED", "reasonCode": "OPT_OUT"}
    if state["consentStatus"] == record.PENDING:
        return {**result, "status": "SETUP_REQUIRED", "reasonCode": "SETUP_PENDING"}
    if state.get("recoveryStatus"):
        return {**result, "status": state["recoveryStatus"], "reasonCode": state["recoveryReason"]}
    if mode == record.ANONYMOUS and state.get("noticeVersion", 1) > notice.NOTICE_VERSION:
        return {**result, "status": "SETUP_REQUIRED", "reasonCode": "NOTICE_RENEWAL_REQUIRED"}
    if mode == record.AWS_ACCOUNT:
        configured = policy.account_policy()
        if configured is None:
            return {**result, "status": "SETUP_REQUIRED", "reasonCode": "ACCOUNT_REPORTING_DISABLED"}
        if state.get("noticeVersion") != configured["noticeVersion"]:
            return {**result, "status": "SETUP_REQUIRED", "reasonCode": "NOTICE_RENEWAL_REQUIRED"}
    return {**result, "status": "READY"}


def _notice_body(configured):
    return notice.render_notice(record.OPT_OUT_INSTRUCTION, configured["noticeText"] if configured else None)


def _question(configured):
    return notice.question(configured is not None)


def _reference(configured):
    # Names the exact notice, question and versions, so an answer cannot be saved
    # against a notice that was never printed or has changed since.
    named = "%s\n%s\n%s\n%s" % (
        _notice_body(configured), json.dumps(_question(configured), sort_keys=True),
        notice.NOTICE_VERSION, configured["noticeVersion"] if configured else "",
    )
    return hashlib.sha256(named.encode("utf-8")).hexdigest()[:12]


def _anonymous(state):
    return bool(state) and state["consentStatus"] == record.ACCEPTED and record.sharing_mode(state) == record.ANONYMOUS


def _failed(result):
    """A failed account setup, with the choice now in force."""
    state = record.read_state()
    accepted = bool(state) and state["consentStatus"] == record.ACCEPTED
    return {
        **{key: result[key] for key in ("status", "reasonCode") if key in result},
        "currentChoice": record.sharing_mode(state) if accepted else None,
    }


def _install(timeout):
    """Install the account helper, ending it at once if this command is told to stop."""
    steps, stopped = [], []

    def end(signum, frame):
        stopped.append(signum)
        for step in steps:
            runtime.stop(step)

    previous = {}
    for number in (signal.SIGINT, signal.SIGTERM):
        try:
            if signal.getsignal(number) is not signal.SIG_IGN:  # one the caller ignores stays ignored
                previous[number] = signal.signal(number, end)
        except ValueError:
            pass  # not the main thread, where a signal cannot arrive either
    try:
        return runtime.install(timeout, steps.append, lambda: bool(stopped))
    finally:
        for number, handler in previous.items():
            if handler is not None:  # None is a handler Python did not install and cannot put back
                signal.signal(number, handler)


def _message(result):
    if result["status"] == "READY":
        return _SAVED[result["reportingMode"]]
    text = _OUTCOME.get(result.get("reasonCode"), _UNCHECKED)
    if "currentChoice" in result:
        text += _KEPT.get(result["currentChoice"], "")
    return text + (SIGN_IN_HELP if result["status"] == "SIGN_IN_REQUIRED" else "")


def _choose(mode, profile, reference, deadline):
    if mode == record.OPT_OUT:
        # Long enough for a report in flight to finish, so declining is not refused for it.
        record.write_state(record.OPT_OUT, timeout=ACCOUNT_SAVE_SECONDS)
        return {"status": "SKIPPED", "reasonCode": "OPT_OUT"}
    if mode not in (record.ANONYMOUS, record.AWS_ACCOUNT):
        return {"status": "ERROR", "reasonCode": "INVALID_CHOICE"}
    configured = policy.account_policy()
    if mode == record.AWS_ACCOUNT and configured is None:
        return {"status": "ERROR", "reasonCode": "ACCOUNT_REPORTING_DISABLED"}
    if reference != _reference(configured):
        return {"status": "ERROR", "reasonCode": "NOTICE_NOT_SHOWN"}
    if mode == record.ANONYMOUS:
        record.write_anonymous()
        return {"status": "READY", "reportingMode": record.ANONYMOUS}

    if runtime.worker_python() is None and not runtime.can_install():
        return _failed({"status": "ERROR", "reasonCode": "PYTHON_VERSION_UNSUPPORTED"})

    # Accepted anonymous sharing stays in force until the account is confirmed.
    # Any other choice is cleared now, as a switch must be.
    before = record.read_state()
    if _anonymous(before):
        if profile is not None and not record.valid_profile(profile):
            raise ValueError("INVALID_PROFILE")
        pending, version = None, record.state_version()
    else:
        pending, version = record.begin_account(profile, configured["noticeVersion"]), None

    # This is the only path here that loads the credential adapter.
    from sharing import credentials
    if runtime.worker_python() is None:
        installed = _install(deadline - time.monotonic() - ACCOUNT_CHECK_SECONDS)
        if installed["status"] != "READY":
            return _failed(installed)
    remaining = min(3.0, deadline - time.monotonic())
    if remaining <= 0:
        return {"status": "SKIPPED", "reasonCode": "CHOICE_EXPIRED"}
    prepared = credentials.prepare_account(profile, timeout=remaining)
    if prepared.get("status") != "READY":
        return _failed(prepared)
    if policy.account_policy() != configured:
        return {"status": "SETUP_REQUIRED", "reasonCode": "NOTICE_RENEWAL_REQUIRED"}
    if pending is None:
        try:
            # Long enough for an anonymous report in flight to finish.
            saved = record.accept_account(
                before, version, prepared["awsAccountId"], profile,
                configured["noticeVersion"], timeout=ACCOUNT_SAVE_SECONDS,
            )
        except record.StateBusyError:
            return _failed({"status": "ERROR", "reasonCode": "CHOICE_BUSY"})
    else:
        saved = record.complete_account(pending, prepared["awsAccountId"])
    if not saved:
        return {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_CHANGED"}
    return {"status": "READY", "reportingMode": record.AWS_ACCOUNT}
