"""The notice and the answers to it, through the real writers, using isolated state."""

import importlib.util
import json
import os
import re
import signal
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import client
import notice
import record
from conftest import PLUGIN_ROOT, TELEMETRY, real_install, run
from sharing import policy, runtime, ui

SIGN_IN = {"status": "SIGN_IN_REQUIRED", "reasonCode": "SIGN_IN_REQUIRED"}
ACCOUNT_READY = {"status": "READY", "awsAccountId": "123456789012"}


def split(output):
    """The notice for the user, and what follows it for the agent: one JSON object on one line."""
    body, agent = output.split("\n%s\n" % ui.MARKER)
    assert agent.endswith("\n") and agent.count("\n") == 1
    return body, json.loads(agent)


def shown():
    """The reference of the notice, as an agent that relayed it has it."""
    return split(ui.notice_text())[1]["reference"]


def answer(choice, profile=None, reference=None, **options):
    """Answer the notice that was just shown. The message is checked on its own."""
    result = ui.choose(choice, profile, shown() if reference is None else reference, **options)
    assert isinstance(result.pop("message"), str)
    return result


def words(text):
    return re.sub(r"\s+", " ", text).strip()


@pytest.fixture
def account_policy(monkeypatch):
    configured = {"enabled": True, "approved": True, "noticeVersion": 3,
                  "noticeText": "Synthetic approved notice for test only.\n\nIts second  paragraph, spaced as written.",
                  "endpoint": "https://report.example.test/v1/plugin-telemetry-event",
                  "audience": "startup-advisor:test:report:v1"}
    monkeypatch.setattr(policy, "account_policy", lambda: configured)
    # The account helper is present unless a test removes it.
    monkeypatch.setattr(runtime, "worker_python", lambda: sys.executable)
    return configured


def test_notice_is_the_same_text_every_time_and_the_question_is_data_for_the_agent(home, monkeypatch, account_policy):
    text = ui.notice_text()
    assert ui.notice_text() == text
    record.write_anonymous()  # no saved choice changes a word of it
    assert ui.notice_text() == text
    body, asked = split(text)
    # The anonymous notice word for word, and the account notice byte for byte.
    assert words(notice.NOTICE_BODY.format(opt_out=record.OPT_OUT_INSTRUCTION)) in words(body)
    assert "\n\n%s\n\n" % account_policy["noticeText"] in body
    assert body.index("Data Privacy Query") < body.index("no AWS account or console access") < body.index("DSAR_RTF.html")
    assert body.count("DSAR_RTF.html") == 1
    # The notice asks nothing itself: the question and its options follow it as data.
    assert "Reply with" not in body and "reference" not in body.lower()
    assert re.fullmatch(r"[0-9a-f]{12}", asked["reference"])
    assert asked["question"].endswith("?")
    assert [(option["label"], option["choose"]) for option in asked["options"]] == [
        ("Sign in and share", "account"), ("Share without signing in", "anonymous"),
        ("Continue without sharing", "opt-out"),
    ]
    # The plain-text form offers the same three, numbered.
    plain = asked["withoutQuestionTool"]
    assert [line.strip()[:2] for line in plain.splitlines() if re.match(r"\s+\d\. ", line)] == ["1.", "2.", "3."]
    for option in asked["options"]:
        assert plain.count(option["label"]) == 1
    # A changed notice, in text or in version, has another reference.
    for change in ({"noticeText": "Another synthetic notice."}, {"noticeVersion": 4}):
        monkeypatch.setattr(policy, "account_policy", lambda: {**account_policy, **change})
        assert shown() != asked["reference"]


def test_notice_without_account_reporting_is_the_anonymous_notice(home):
    body, asked = split(ui.notice_text())
    # Shown as plain text, it is the approved anonymous notice as before.
    assert "%s\n%s\n" % (body, asked["withoutQuestionTool"]) == record.disclaimer()
    assert [(option["label"], option["choose"]) for option in asked["options"]] == [
        ("Acknowledge", "anonymous"), ("Opt out", "opt-out"),
    ]
    assert "Sign in and share" not in ui.notice_text()


@pytest.mark.parametrize("account", [True, False])
def test_question_fits_a_question_tool_and_the_command(account):
    asked = notice.question(account)
    assert asked["question"].endswith("?")
    assert asked["multiSelect"] is False
    assert 2 <= len(asked["options"]) <= 4
    assert len(asked["header"]) <= 12
    for option in asked["options"]:
        assert option["label"] and option["description"]
        assert option["choose"] in ui.CHOICES
    for key in ("label", "reply"):
        assert len({option[key] for option in asked["options"]}) == len(asked["options"])
    # A typed reply records the choice the plain-text question gives it.
    recorded = {option["reply"]: option["choose"] for option in asked["options"]}
    plain = asked["withoutQuestionTool"]
    if account:
        assert recorded == {"1": "account", "2": "anonymous", "3": "opt-out"}
        for option in asked["options"]:
            assert re.search(r"^\s+%s\. %s" % (option["reply"], re.escape(option["label"])), plain, re.M)
    else:
        assert recorded == {"yes": "anonymous", "opt out": "opt-out"}
        assert 'Reply "yes" to acknowledge, or "opt out"' in words(plain)


@pytest.mark.parametrize("name,changed", [
    ("NOTICE_TITLE", "Another title"),
    ("NOTICE_BODY", "Another notice. You can opt-out by {opt_out}."),
    ("NOTICE_VERSION", 99),
    ("DELETION_HEADING", "Another heading"),
    ("DELETION_BODY", ("Another paragraph.",)),
    ("CHOICE_QUESTION", "Another question?"),
    ("QUESTION_HEADER", "Another"),
    ("CHOICES", (("Another label", "d", "account", "1"),) + notice.CHOICES[1:]),
    ("CHOICES", (("Sign in and share", "Another description", "account", "1"),) + notice.CHOICES[1:]),
    ("CHOICES", (notice.CHOICES[1], notice.CHOICES[0], notice.CHOICES[2])),
    ("CHOICES", (notice.CHOICES[0][:2] + ("anonymous", "1"),) + notice.CHOICES[1:]),
    ("CHOICES", (notice.CHOICES[0][:3] + ("one",),) + notice.CHOICES[1:]),
    ("CHOICE_PROMPT", "Another prompt:"),
    ("CHOICE_OPTIONS", ("1. Another option", "2. b", "3. c")),
])
def test_reference_names_every_word_the_user_is_shown_or_offered(home, monkeypatch, account_policy, name, changed):
    reference = shown()
    monkeypatch.setattr(notice, name, changed)
    assert shown() != reference
    # An answer to what was shown before the change is not saved.
    assert answer("ANONYMOUS", reference=reference)["reasonCode"] == "NOTICE_NOT_SHOWN"
    assert record.read_state() is None


@pytest.mark.parametrize("name,changed", [
    ("NOTICE_BODY", "Another notice. You can opt-out by {opt_out}."),
    ("ACKNOWLEDGE_QUESTION", "Another question?"),
    ("ACKNOWLEDGE_CHOICES", (("Agree", "d", "anonymous", "yes"), notice.ACKNOWLEDGE_CHOICES[1])),
    ("ACKNOWLEDGE_CHOICES", (notice.ACKNOWLEDGE_CHOICES[0][:3] + ("ok",), notice.ACKNOWLEDGE_CHOICES[1])),
    ("ACKNOWLEDGE_PROMPT", "Another prompt?"),
])
def test_reference_of_the_anonymous_notice_names_its_words_too(home, monkeypatch, name, changed):
    reference = shown()
    monkeypatch.setattr(notice, name, changed)
    assert shown() != reference
    assert answer("ANONYMOUS", reference=reference)["reasonCode"] == "NOTICE_NOT_SHOWN"
    assert record.read_state() is None


def test_notice_text_cannot_hold_the_line_that_ends_the_notice(account_policy):
    assert policy.validate_account_policy(account_policy) == account_policy
    for text in ("First line.\n%s\nRest of the notice." % ui.MARKER, "Notice. %s and more." % policy.NOTICE_END):
        assert policy.validate_account_policy({**account_policy, "noticeText": text}) is None


def test_every_instruction_text_names_what_the_command_prints(home):
    sys.path.insert(0, str(TELEMETRY / "consent"))
    import session_start
    texts = {
        "hook": session_start.build_message(),
        "protocol": (TELEMETRY / "PROTOCOL.md").read_text(encoding="utf-8"),
        "usage-data": (PLUGIN_ROOT / "commands" / "usage-data.md").read_text(encoding="utf-8"),
        "operate-on-aws": (PLUGIN_ROOT / "skills/operate-on-aws/references/connecting.md").read_text(encoding="utf-8"),
    }
    asked = split(ui.notice_text())[1]
    assert set(asked) == {"reference", "question", "header", "multiSelect", "options", "withoutQuestionTool"}
    for name, wrapped in texts.items():
        text = " ".join(wrapped.split())  # the texts are wrapped, and phrases straddle the breaks
        assert policy.NOTICE_END in text, name
        # Named as fields, in quotes or backticks, not as ordinary words.
        for key in ("question", "header", "label", "description", "choose", "reply", "reference", "withoutQuestionTool"):
            assert '"%s"' % key in text or "`%s`" % key in text, (name, key)
        assert "AskUserQuestion" in text, name
        for choice in ui.CHOICES:
            assert "sharing --choose %s" % choice in text, (name, choice)
        # A choice that was not saved is reported before anything else.
        assert "Your choice could not be saved." in text, name


def test_notice_is_shown_only_when_there_is_something_to_ask(home):
    assert ui.show_sharing() == ui.notice_text()
    assert record.read_state() is None  # showing it saves nothing
    record.write_anonymous()
    assert ui.show_sharing() == {"reportingMode": "ANONYMOUS", "status": "READY"}
    assert ui.show_sharing(change=True) == ui.notice_text()
    record.write_state(record.OPT_OUT)
    assert ui.show_sharing() == {"status": "SKIPPED", "reasonCode": "OPT_OUT"}  # a saved opt-out is not asked again


@pytest.mark.parametrize("choice", ["ANONYMOUS", "OPT_OUT"])
def test_anonymous_and_opt_out_do_not_load_credentials(home, monkeypatch, choice):
    import builtins
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name in ("auth", "boto3", "botocore", "sharing.credentials") or (name == "sharing" and "credentials" in (kwargs.get("fromlist") or (args[2] if len(args) > 2 else ()))):
            raise AssertionError("credential adapter entered")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    result = answer(choice)
    assert result["status"] in ("READY", "SKIPPED")
    state = record.read_state()
    assert not {"awsProfile", "expectedAccountId"}.intersection(state)
    assert state["consentStatus"] == ("ACCEPTED" if choice == "ANONYMOUS" else "OPT_OUT")


def test_default_release_does_not_start_account_setup(home):
    assert answer("AWS_ACCOUNT")["reasonCode"] == "ACCOUNT_REPORTING_DISABLED"
    assert record.read_state() is None


def test_anonymous_acceptance_emits_one_consent_event_after_saving(home, monkeypatch, collector):
    monkeypatch.setenv(client.ENDPOINT_ENV, collector.url)
    reference = shown()
    assert collector.received == []
    assert answer("ANONYMOUS", reference=reference) == {"status": "READY", "reportingMode": "ANONYMOUS"}
    assert record.read_state()["consentStatus"] == record.ACCEPTED
    assert len(collector.received) == 1
    payload = json.loads(collector.received[0]["body"])
    assert payload["pluginTelemetryEvent"] == {"consentRecorded": {}}
    assert payload["installId"] == record.read_state()["installId"]
    assert "awsIdentityProof" not in payload


def test_account_choice_returns_only_the_mode_and_never_the_account(home, monkeypatch, account_policy):
    from sharing import credentials
    sent = []
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(ACCOUNT_READY))
    monkeypatch.setenv(client.ENDPOINT_ENV, account_policy["endpoint"])
    def prepare_report(payload, selected, configured, timeout):
        assert record.read_state() == selected
        assert selected["consentStatus"] == record.ACCEPTED
        return {"status": "READY", "requestBody": json.dumps(payload).encode()}
    def send_report(body, url, timeout):
        sent.append((json.loads(body), url))
        return {"status": "SENT", "httpStatus": 200}
    monkeypatch.setattr(credentials, "prepare_report", prepare_report)
    monkeypatch.setattr(credentials, "send_report", send_report)
    result = ui.choose("AWS_ACCOUNT", "dev", shown())
    assert result == {
        "status": "READY", "reportingMode": "AWS_ACCOUNT",
        "message": "Sharing with your AWS account is saved. The account ID is in %s." % record.DISPLAY_STATE_PATH,
    }
    assert "123456789012" not in json.dumps(result)
    saved = record.read_state()
    assert (saved["expectedAccountId"], saved["awsProfile"]) == ("123456789012", "dev")
    assert len(sent) == 1
    payload, url = sent[0]
    assert url == account_policy["endpoint"]
    assert payload["pluginTelemetryEvent"] == {"consentRecorded": {}}
    assert payload["reportingMode"] == "AWS_ACCOUNT"
    assert payload["expectedAccountId"] == "123456789012"


@pytest.mark.parametrize("failure", [False, OSError("synthetic transport failure")])
def test_consent_transport_failure_keeps_saved_choice(home, monkeypatch, failure):
    calls = []
    def send():
        calls.append(record.read_state())
        if isinstance(failure, Exception):
            raise failure
        return failure
    monkeypatch.setattr(client, "send_consent_recorded", send)
    assert answer("ANONYMOUS") == {"status": "READY", "reportingMode": "ANONYMOUS"}
    assert record.read_state()["consentStatus"] == record.ACCEPTED
    assert calls == [record.read_state()]


@pytest.mark.parametrize("outcome", ["display", "opt_out", "failed_setup", "failed_save"])
def test_unaccepted_outcomes_emit_no_consent_event(home, monkeypatch, account_policy, outcome):
    from sharing import credentials
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("unaccepted choice reported"))
    if outcome == "display":
        ui.show_sharing()
        assert record.read_state() is None
    elif outcome == "opt_out":
        assert answer("OPT_OUT")["reasonCode"] == "OPT_OUT"
    elif outcome == "failed_setup":
        monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(SIGN_IN))
        assert answer("AWS_ACCOUNT")["status"] == "SIGN_IN_REQUIRED"
        assert record.read_state()["consentStatus"] == record.PENDING
    else:
        def fail_save():
            raise OSError("synthetic preference write failure")
        monkeypatch.setattr(record, "write_anonymous", fail_save)
        assert answer("ANONYMOUS") == {"status": "ERROR", "reasonCode": "CHOICE_NOT_SAVED"}
        assert record.read_state() is None


def test_failed_opt_out_says_that_sharing_may_continue(home, monkeypatch):
    accepted = record.write_anonymous()

    def fail_save(status):
        raise OSError("synthetic preference write failure")

    monkeypatch.setattr(record, "write_state", fail_save)
    result = ui.choose("OPT_OUT")
    assert (result["status"], result["reasonCode"]) == ("ERROR", "OPT_OUT_NOT_SAVED")
    assert "sharing may continue" in result["message"]
    assert record.OPT_OUT_INSTRUCTION.split("setting ", 1)[1] in result["message"]
    assert record.read_state() == accepted


def test_opt_out_that_fails_for_any_reason_says_so(home, monkeypatch):
    def fail_save(status, **options):
        raise RuntimeError("synthetic unexpected failure")

    monkeypatch.setattr(record, "write_state", fail_save)
    result = ui.choose("OPT_OUT")
    assert result["reasonCode"] == "OPT_OUT_NOT_SAVED"
    assert "sharing may continue" in result["message"]


@pytest.mark.parametrize("held,saved", [(0.5, True), (None, False)])
def test_opt_out_and_resume_wait_for_a_report_in_flight(home, monkeypatch, held, saved):
    accepted = record.write_anonymous()
    monkeypatch.setattr(ui, "ACCOUNT_SAVE_SECONDS", 3.0 if saved else 0.2)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: None)

    def during_a_report(action):
        sending, done = threading.Event(), threading.Event()

        def report():
            with record.state_guard(shared=True):
                sending.set()
                done.wait(held)

        threading.Thread(target=report, daemon=True).start()
        assert sending.wait(2)
        try:
            return action()
        finally:
            done.set()
            time.sleep(0.05)  # the report lets go of the record

    declined = during_a_report(lambda: ui.choose("OPT_OUT"))
    if not saved:
        assert declined["reasonCode"] == "OPT_OUT_NOT_SAVED"
        assert record.read_state() == accepted
        record.write_state(record.OPT_OUT)
    else:
        assert declined["reasonCode"] == "OPT_OUT"
    resumed = during_a_report(ui.resume_sharing)
    if saved:
        assert resumed == {"reportingMode": "ANONYMOUS", "status": "READY"}
    else:
        # Busy is not "nothing to resume": the record is as it was and can be tried again.
        assert resumed == {"status": "ERROR", "reasonCode": "CHOICE_BUSY"}
        assert record.can_resume()


def test_opt_out_wins_over_slow_account_lookup(home, monkeypatch, account_policy):
    from sharing import credentials
    started, release = threading.Event(), threading.Event()
    def prepare(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return dict(ACCOUNT_READY)
    monkeypatch.setattr(credentials, "prepare_account", prepare)
    reference = shown()
    with ThreadPoolExecutor(max_workers=1) as pool:
        account = pool.submit(answer, "AWS_ACCOUNT", reference=reference)
        assert started.wait(2)
        assert answer("OPT_OUT")["reasonCode"] == "OPT_OUT"  # another session, while the account is checked
        release.set()
        assert account.result()["reasonCode"] == "CHOICE_CHANGED"
    assert record.read_state()["consentStatus"] == "OPT_OUT"


def test_failed_setup_stays_pending_and_anonymous_can_still_be_chosen(home, monkeypatch, account_policy):
    from sharing import credentials
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(SIGN_IN))
    assert answer("AWS_ACCOUNT")["status"] == "SIGN_IN_REQUIRED"
    assert record.read_state()["consentStatus"] == "PENDING"
    assert answer("ANONYMOUS")["status"] == "READY"
    assert record.sharing_mode(record.read_state()) == "ANONYMOUS"


def test_failed_account_setup_never_interrupts_anonymous_sharing(home, monkeypatch, account_policy):
    from sharing import credentials
    anonymous = record.write_anonymous()

    def prepare(*args, **kwargs):
        assert record.read_state() == anonymous  # still in force while the account is checked
        return dict(SIGN_IN)

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    assert answer("AWS_ACCOUNT") == {**SIGN_IN, "currentChoice": "ANONYMOUS"}
    assert record.read_state() == anonymous
    assert record.is_accepted()


def test_two_account_attempts_in_flight_leave_anonymous_sharing_on(home, monkeypatch, account_policy):
    from sharing import credentials
    anonymous = record.write_anonymous()
    both_checking = threading.Barrier(2, timeout=3)

    def prepare(*args, **kwargs):
        both_checking.wait()
        return dict(SIGN_IN)

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    reference = shown()
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(answer, "AWS_ACCOUNT", reference=reference) for _ in range(2)]
        results = [attempt.result() for attempt in attempts]
    assert results == [{**SIGN_IN, "currentChoice": "ANONYMOUS"}] * 2
    assert record.read_state() == anonymous


def test_failed_switch_to_another_account_stops_reporting_under_the_old_one(home, monkeypatch, account_policy):
    from sharing import credentials
    record.complete_account(record.begin_account("dev", 3), "123456789012")
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(SIGN_IN))
    assert answer("AWS_ACCOUNT", "other") == {**SIGN_IN, "currentChoice": None}
    assert record.read_state()["consentStatus"] == record.PENDING
    assert "expectedAccountId" not in record.read_state()


def saved_choice(previous):
    if previous == "anonymous":
        return record.write_anonymous()
    if previous == "account":
        return record.complete_account(record.begin_account("dev", 3), "123456789012")
    return None


def helper_missing(monkeypatch, install):
    """The computer has no account helper yet; `install` stands in for the download."""
    installed = []

    def run_install(timeout, *callbacks):
        assert timeout > 0
        result = install()
        if result["status"] == "READY":
            installed.append(True)
        return result

    monkeypatch.setattr(runtime, "worker_python", lambda: sys.executable if installed else None)
    monkeypatch.setattr(runtime, "can_install", lambda: True)
    monkeypatch.setattr(runtime, "install", run_install)


@pytest.mark.parametrize("previous,current", [("anonymous", "ANONYMOUS"), ("account", None), (None, None)])
def test_failed_helper_install_keeps_anonymous_sharing_and_no_other_choice(
    home, monkeypatch, account_policy, previous, current,
):
    from sharing import credentials
    before = saved_choice(previous)
    helper_missing(monkeypatch, lambda: {"status": "ERROR", "reasonCode": "SDK_INSTALL_FAILED"})
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: pytest.fail("checked the account without the helper"))
    assert answer("AWS_ACCOUNT", timeout=30) == {
        "status": "ERROR", "reasonCode": "SDK_INSTALL_FAILED", "currentChoice": current,
    }
    after = record.read_state()
    if previous == "anonymous":
        assert after == before
    else:
        # A switch never keeps reporting under the account it is leaving.
        assert after["consentStatus"] == record.PENDING
        assert "expectedAccountId" not in after


@pytest.mark.parametrize("previous", ["anonymous", None])
def test_account_choice_is_refused_before_any_change_where_the_helper_cannot_run(
    home, monkeypatch, account_policy, previous,
):
    before = saved_choice(previous)
    monkeypatch.setattr(runtime, "worker_python", lambda: None)
    monkeypatch.setattr(runtime, "can_install", lambda: False)
    monkeypatch.setattr(runtime, "install", lambda *args: pytest.fail("installed where it cannot run"))
    assert answer("AWS_ACCOUNT") == {
        "status": "ERROR", "reasonCode": "PYTHON_VERSION_UNSUPPORTED",
        "currentChoice": "ANONYMOUS" if previous else None,
    }
    assert record.read_state() == before


def test_account_is_saved_after_the_helper_installs_with_anonymous_sharing_on_until_then(
    home, monkeypatch, account_policy,
):
    from sharing import credentials
    anonymous = record.write_anonymous()
    seen = []

    def install():
        seen.append(record.read_state())
        return {"status": "READY"}

    helper_missing(monkeypatch, install)
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(ACCOUNT_READY))
    monkeypatch.setattr(client, "send_consent_recorded", lambda: None)
    assert answer("AWS_ACCOUNT", timeout=30) == {"status": "READY", "reportingMode": "AWS_ACCOUNT"}
    assert seen == [anonymous]
    saved = record.read_state()
    assert (saved["installId"], saved["expectedAccountId"]) == (anonymous["installId"], "123456789012")


@pytest.mark.parametrize("previous,change", [
    ("anonymous", "opt_out"), (None, "opt_out"), ("anonymous", "anonymous_again"),
])
def test_choice_made_elsewhere_during_the_install_is_kept(home, monkeypatch, account_policy, previous, change):
    from sharing import credentials
    saved_choice(previous)

    def install():
        time.sleep(0.05)
        record.write_state(record.OPT_OUT)  # another session, or the documented hand edit
        if change == "anonymous_again":
            record.write_anonymous()
        return {"status": "READY"}

    helper_missing(monkeypatch, install)
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(ACCOUNT_READY))
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("acknowledged a choice that was not saved"))
    assert answer("AWS_ACCOUNT", timeout=30) == {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_CHANGED"}
    after = record.read_state()
    assert "expectedAccountId" not in after
    assert after["consentStatus"] == (record.OPT_OUT if change == "opt_out" else record.ACCEPTED)


@pytest.mark.parametrize("held,saved", [(0.6, True), (None, False)])
def test_account_confirmation_waits_for_an_anonymous_report_in_flight(home, monkeypatch, account_policy, held, saved):
    from sharing import credentials
    anonymous = record.write_anonymous()
    monkeypatch.setattr(ui, "ACCOUNT_SAVE_SECONDS", 3.0 if saved else 0.2)
    sending, done = threading.Event(), threading.Event()

    def report():
        # A sender holds the record from its last consent check through its request.
        with record.state_guard(shared=True):
            sending.set()
            done.wait(held)

    def prepare(*args, **kwargs):
        threading.Thread(target=report, daemon=True).start()
        assert sending.wait(2)
        return dict(ACCOUNT_READY)

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: None)
    try:
        result = answer("AWS_ACCOUNT", timeout=30)
    finally:
        done.set()
    if saved:
        assert result["status"] == "READY"
        assert record.read_state()["expectedAccountId"] == "123456789012"
    else:
        assert result == {"status": "ERROR", "reasonCode": "CHOICE_BUSY", "currentChoice": "ANONYMOUS"}
        assert record.read_state() == anonymous


@pytest.mark.parametrize("previous", ["anonymous", None])
def test_malformed_profile_is_refused_before_any_install(home, monkeypatch, account_policy, previous):
    before = saved_choice(previous)
    helper_missing(monkeypatch, lambda: pytest.fail("installed for a request that cannot be saved"))
    assert answer("AWS_ACCOUNT", "bad\nprofile", timeout=30) == {"status": "ERROR", "reasonCode": "CHOICE_NOT_SAVED"}
    assert record.read_state() == before


@pytest.mark.skipif(os.name != "posix", reason="the account helper installs on POSIX only")
@pytest.mark.parametrize("other_way", [True, False])
def test_interrupted_command_stops_the_install_and_starts_no_fallback(
    home, monkeypatch, account_policy, tool, tmp_path, other_way,
):
    path, commands = tool
    anonymous = record.write_anonymous()
    # The real installer and a download that never ends, with or without a second way to build.
    monkeypatch.setattr(runtime, "install", real_install)
    monkeypatch.setattr(runtime, "worker_python", lambda: None)
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "uv" and other_way else None)
    monkeypatch.setenv("FAKE_HANG", "-m pip install")
    monkeypatch.setenv("FAKE_PIDS", str(tmp_path / "pids"))
    # A signal that arrives after the command has finished must not end the test run.
    late = []
    before = signal.signal(signal.SIGTERM, lambda *args: late.append(1))
    finished = threading.Event()

    def host_ends_the_command():
        waited = time.monotonic() + 10
        while not any("pip install" in line for line in commands()) and time.monotonic() < waited:
            if finished.wait(0.05):
                return
        os.kill(os.getpid(), signal.SIGTERM)

    try:
        ours = signal.getsignal(signal.SIGTERM)
        threading.Thread(target=host_ends_the_command, daemon=True).start()
        result = answer("AWS_ACCOUNT", timeout=30)
        finished.set()
        assert signal.getsignal(signal.SIGTERM) is ours  # put back as it was
    finally:
        finished.set()
        signal.signal(signal.SIGTERM, before)
    assert result == {"status": "ERROR", "reasonCode": "SDK_INSTALL_STOPPED", "currentChoice": "ANONYMOUS"}
    assert late == []
    assert record.read_state() == anonymous
    # The download was stopped, and no other way to build was tried.
    assert commands() == [
        "-m venv %s" % runtime.environment_dir(),
        "-m pip install --quiet --no-input --disable-pip-version-check"
        " --only-binary :all: --require-hashes -r %s" % runtime.REQUIREMENTS,
    ]
    for pid in (tmp_path / "pids").read_text().split():
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)


def test_signal_the_caller_ignores_stays_ignored_during_the_install(home, monkeypatch, account_policy):
    seen = []

    def install(timeout, started, stopped):
        seen.append((signal.getsignal(signal.SIGINT), callable(signal.getsignal(signal.SIGTERM))))
        return {"status": "ERROR", "reasonCode": "SDK_INSTALL_FAILED"}

    monkeypatch.setattr(runtime, "worker_python", lambda: None)
    monkeypatch.setattr(runtime, "can_install", lambda: True)
    monkeypatch.setattr(runtime, "install", install)
    before = signal.signal(signal.SIGINT, signal.SIG_IGN)
    try:
        assert answer("AWS_ACCOUNT")["reasonCode"] == "SDK_INSTALL_FAILED"
        assert signal.getsignal(signal.SIGINT) is signal.SIG_IGN
    finally:
        signal.signal(signal.SIGINT, before)
    assert seen == [(signal.SIG_IGN, True)]


def test_recovery_and_notice_change_prompt_next_interactive_invocation(home, account_policy):
    pending = record.begin_account(notice_version=3)
    accepted = record.complete_account(pending, "123456789012")
    assert ui.status_result()["status"] == "READY"
    assert record.mark_recovery(accepted, "SETUP_REQUIRED", "ACCOUNT_MISMATCH")
    assert ui.status_result()["reasonCode"] == "ACCOUNT_MISMATCH"
    pending = record.begin_account(notice_version=2)
    record.complete_account(pending, "123456789012")
    assert ui.status_result()["reasonCode"] == "NOTICE_RENEWAL_REQUIRED"


@pytest.mark.parametrize("choice", ["ANONYMOUS", "AWS_ACCOUNT"])
@pytest.mark.parametrize("reference", ["", "000000000000"])
def test_sharing_cannot_be_chosen_without_the_reference_of_the_notice(home, monkeypatch, account_policy, choice, reference):
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("acknowledged"))
    result = ui.choose(choice, None, reference or None)
    assert (result["status"], result["reasonCode"]) == ("ERROR", "NOTICE_NOT_SHOWN")
    assert record.read_state() is None
    assert answer("OPT_OUT", reference="")["reasonCode"] == "OPT_OUT"  # declining needs no notice


@pytest.mark.parametrize("choice", ["ANONYMOUS", "AWS_ACCOUNT"])
def test_notice_change_after_it_was_shown_cannot_accept_the_unseen_one(home, monkeypatch, account_policy, choice):
    reference = shown()
    monkeypatch.setattr(policy, "account_policy", lambda: {**account_policy, "noticeVersion": 4})
    assert answer(choice, reference=reference)["reasonCode"] == "NOTICE_NOT_SHOWN"
    assert record.read_state() is None


def test_notice_change_during_the_account_check_is_not_accepted(home, monkeypatch, account_policy):
    from sharing import credentials

    def prepare(*args, **kwargs):
        monkeypatch.setattr(policy, "account_policy", lambda: {**account_policy, "noticeVersion": 4})
        return dict(ACCOUNT_READY)

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("acknowledged"))
    assert answer("AWS_ACCOUNT") == {"status": "SETUP_REQUIRED", "reasonCode": "NOTICE_RENEWAL_REQUIRED"}
    assert not record.is_accepted()


def test_unknown_anonymous_notice_requires_interactive_setup(home):
    record.write_anonymous(notice_version=999)
    assert ui.status_result()["reasonCode"] == "NOTICE_RENEWAL_REQUIRED"


@pytest.mark.parametrize("previous,kept", [
    ("anonymous", " Anonymous sharing is still on."), (None, " Nothing is shared until you choose."),
])
def test_failed_sign_in_tells_the_user_how_to_sign_in_and_what_is_still_on(home, monkeypatch, account_policy, previous, kept):
    from sharing import credentials
    saved_choice(previous)
    reasons = [code for code, status in credentials._ERRORS.items() if status == "SIGN_IN_REQUIRED"]
    assert "CREDENTIALS_UNAVAILABLE" in reasons
    for code in reasons:
        monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: {"status": "SIGN_IN_REQUIRED", "reasonCode": code})
        message = ui.choose("AWS_ACCOUNT", None, shown())["message"]
        assert message == "Your AWS sign-in needs attention." + kept + ui.SIGN_IN_HELP
    assert "aws sso login --profile" in ui.SIGN_IN_HELP


def command_line():
    spec = importlib.util.spec_from_file_location("telemetry_cli", str(TELEMETRY / "cli.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_commands_never_print_the_account(home, monkeypatch, account_policy, capsys):
    from sharing import credentials
    # A worker answer carrying more than the bounded fields, on success and on failure.
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: {**SIGN_IN, "awsAccountId": "123456789012"})
    monkeypatch.setattr(client, "send_consent_recorded", lambda: None)
    cli = command_line()
    reference = shown()
    assert cli.main(["sharing", "--choose", "account", "--notice", reference]) == 0
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: dict(ACCOUNT_READY))
    for arguments in (["--choose", "account", "--notice", reference, "--profile", "dev"], [],
                      ["--choose", "opt-out"], ["--resume"]):
        assert cli.main(["sharing", *arguments]) == 0
    assert cli.main(["sharing-status"]) == 0
    assert record.read_state()["expectedAccountId"] == "123456789012"
    printed = capsys.readouterr()
    assert printed.out.count('"reportingMode": "AWS_ACCOUNT"') == 4
    assert "123456789012" not in printed.out + printed.err


@pytest.mark.parametrize("arguments", [["--choose", "opt-out"], ["--resume"], []])
@pytest.mark.parametrize("broken_at", ["command", "import"])
def test_command_that_cannot_run_says_so_and_how_to_stop_sharing(home, monkeypatch, capsys, arguments, broken_at):
    accepted = record.write_anonymous()
    cli = command_line()
    assert cli.OPT_OUT_BY_HAND == record.OPT_OUT_BY_HAND

    def broken(*args, **kwargs):
        raise RuntimeError("synthetic failure outside the choice")

    if broken_at == "command":
        for name in ("choose", "resume_sharing", "show_sharing"):
            monkeypatch.setattr(ui, name, broken)
    else:
        monkeypatch.setattr(cli, "_sharing", broken)  # as when a module of the bundle is missing
    assert cli.main(["sharing", *arguments]) == 0
    result = json.loads(capsys.readouterr().out)
    assert (result["status"], result["reasonCode"]) == ("ERROR", "INTERNAL_ERROR")
    assert record.OPT_OUT_BY_HAND in result["message"]
    assert record.read_state() == accepted


def test_opt_out_from_a_bundle_missing_a_module_is_not_silent(home, tmp_path):
    import shutil
    accepted = record.write_anonymous()
    copy = tmp_path / "telemetry"
    shutil.copytree(str(TELEMETRY), str(copy), ignore=shutil.ignore_patterns("test", ".venv", "__pycache__", ".pytest_cache"))
    (copy / "consent" / "record.py").unlink()
    done = run(str(copy / "cli.py"), "sharing", "--choose", "opt-out", home=home)
    assert done.returncode == 0
    result = json.loads(done.stdout)
    assert result["reasonCode"] == "INTERNAL_ERROR"
    assert record.OPT_OUT_BY_HAND in result["message"]
    assert record.read_state() == accepted


@pytest.mark.parametrize("error,code", [(record.StateBusyError("held"), "CHOICE_BUSY"), (OSError("read-only"), "CHOICE_NOT_SAVED")])
def test_resume_that_cannot_write_reports_why(home, monkeypatch, error, code):
    record.write_anonymous()
    record.write_state(record.OPT_OUT)

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(record, "resume_choice", fail)
    assert ui.resume_sharing() == {"status": "ERROR", "reasonCode": code}


def test_refused_notice_message_is_for_the_user_not_the_agent(home, monkeypatch, account_policy):
    from sharing import credentials

    def prepare(*args, **kwargs):
        monkeypatch.setattr(policy, "account_policy", lambda: {**account_policy, "noticeVersion": 4})
        return dict(ACCOUNT_READY)

    refused = ui.choose("ANONYMOUS", None, "000000000000")
    monkeypatch.setattr(credentials, "prepare_account", prepare)
    renewed = ui.choose("AWS_ACCOUNT", None, shown())
    assert (refused["reasonCode"], renewed["reasonCode"]) == ("NOTICE_NOT_SHOWN", "NOTICE_RENEWAL_REQUIRED")
    for result in (refused, renewed):
        assert "not saved" in result["message"]
        assert "sharing --" not in result["message"]


def test_commands_show_the_notice_as_it_is_and_save_the_answer(home, collector):
    env = {client.ENDPOINT_ENV: collector.url}
    shown_text = run("cli.py", "sharing", home=home, env=env).stdout
    assert shown_text == ui.notice_text()
    reference = split(shown_text)[1]["reference"]
    done = run("cli.py", "sharing", "--choose", "anonymous", "--notice", reference, home=home, env=env)
    assert json.loads(done.stdout) == {
        "status": "READY", "reportingMode": "ANONYMOUS", "message": "Anonymous sharing is saved.",
    }
    assert record.sharing_mode(record.read_state()) == record.ANONYMOUS
    assert [json.loads(row["body"])["pluginTelemetryEvent"] for row in collector.received] == [{"consentRecorded": {}}]
    assert json.loads(run("cli.py", "sharing", home=home, env=env).stdout) == {"reportingMode": "ANONYMOUS", "status": "READY"}
    assert run("cli.py", "sharing", "--change", home=home, env=env).stdout == shown_text
    declined = run("cli.py", "sharing", "--choose", "opt-out", home=home, env=env)
    assert json.loads(declined.stdout) == {
        "status": "SKIPPED", "reasonCode": "OPT_OUT", "message": "No usage data will be sent.",
    }
    assert len(collector.received) == 1


@pytest.mark.parametrize("arguments", [
    ("--choose",), ("--choose", "maybe"), ("--choose", "anonymous", "--notice"),
    ("--choose", "anonymous", "--token", "x"), ("--choose", "anonymous", "--notice", "a", "--notice", "b"),
    ("--open",),
])
def test_unknown_sharing_commands_change_nothing(home, arguments):
    result = run("cli.py", "sharing", *arguments, home=home)
    assert result.returncode == 2
    assert result.stdout == ""
    assert record.read_state() is None


def test_resume_restores_account_sharing_without_the_notice_and_acknowledges_once(home, monkeypatch, account_policy):
    accepted = record.complete_account(record.begin_account("work", 3), "123456789012")
    assert answer("OPT_OUT")["reasonCode"] == "OPT_OUT"
    assert ui.status_result() == {"status": "SKIPPED", "reasonCode": "OPT_OUT"}
    sent = []
    monkeypatch.setattr(client, "send_consent_recorded", lambda: sent.append(1))
    monkeypatch.setattr(ui, "notice_text", lambda: pytest.fail("the notice was shown"))
    assert ui.resume_sharing() == {"reportingMode": "AWS_ACCOUNT", "status": "READY"}
    assert record.reporting_state() == accepted
    assert ui.resume_sharing() == {"reportingMode": "AWS_ACCOUNT", "status": "READY"}  # nothing left to resume
    assert sent == [1]


@pytest.mark.parametrize("current_version", (4, None))
def test_resume_changes_nothing_when_the_account_notice_is_no_longer_current(
        home, monkeypatch, account_policy, current_version):
    record.complete_account(record.begin_account("work", 3), "123456789012")
    record.write_state(record.OPT_OUT)
    changed = {**account_policy, "noticeVersion": current_version} if current_version else None
    monkeypatch.setattr(policy, "account_policy", lambda: changed)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("acknowledged"))
    assert ui.resume_sharing() == {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_REQUIRED"}
    assert ui.status_result() == {"status": "SKIPPED", "reasonCode": "OPT_OUT"}


def test_resume_without_an_earlier_choice_asks_for_the_notice(home, monkeypatch):
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("acknowledged"))
    assert ui.resume_sharing() == {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_REQUIRED"}  # no record
    record.write_state(record.OPT_OUT)
    assert ui.resume_sharing() == {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_REQUIRED"}
    assert ui.status_result() == {"status": "SKIPPED", "reasonCode": "OPT_OUT"}


def test_resume_command_restores_anonymous_sharing_and_sends_one_acknowledgement(home, collector):
    accepted = record.write_anonymous()
    record.write_state(record.OPT_OUT)
    result = run("cli.py", "sharing", "--resume", home=home, env={client.ENDPOINT_ENV: collector.url})
    assert json.loads(result.stdout) == {"reportingMode": "ANONYMOUS", "status": "READY"}
    assert record.reporting_state() == accepted
    bodies = [json.loads(row["body"]) for row in collector.received]
    assert [body["installId"] for body in bodies] == [accepted["installId"]]
    assert "consentRecorded" in bodies[0]["pluginTelemetryEvent"]
