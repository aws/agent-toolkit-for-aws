"""Browser decisions exercise the real loopback boundary, using isolated state."""

import json
import os
import sys
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import record
import client
from conftest import real_install, run
from sharing import policy, runtime, ui


@contextmanager
def page(timeout=5):
    server = ui.SharingServer(timeout)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def request(server, path="/state", body=None, token=True, headers=None):
    values = {"X-Sharing-Token": server.token} if token else {}
    if body is not None:
        values.update({"Origin": server.origin, "Content-Type": "application/json"})
    values.update(headers or {})
    req = urllib.request.Request(server.origin + path,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers=values)
    with urllib.request.urlopen(req, timeout=4) as response:
        return response.status, json.loads(response.read()), dict(response.headers)


@pytest.fixture
def account_policy(monkeypatch):
    configured = {"enabled": True, "approved": True, "noticeVersion": 3,
                  "noticeText": "Synthetic approved notice for test only",
                  "endpoint": "https://report.example.test/v1/plugin-telemetry-event",
                  "audience": "startup-advisor:test:report:v1"}
    monkeypatch.setattr(policy, "account_policy", lambda: configured)
    # The account helper is present unless a test removes it.
    monkeypatch.setattr(runtime, "worker_python", lambda: sys.executable)
    return configured


def test_local_page_denies_missing_token_cross_origin_and_wrong_host(home, monkeypatch):
    monkeypatch.setattr(policy, "account_policy", lambda: None)
    with page() as server:
        assert server.server_address[0] == "127.0.0.1"
        for options in ({"token": False}, {"headers": {"Origin": "https://evil.test"}},
                        {"headers": {"Host": "evil.test"}}):
            with pytest.raises(urllib.error.HTTPError) as error:
                request(server, **options)
            assert error.value.code == 403
        assert record.read_state() is None
        _, state, headers = request(server)
        assert state["accountAvailable"] is False
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in headers["Content-Security-Policy"]


def test_page_links_the_aws_privacy_request_form(home):
    with page() as server:
        req = urllib.request.Request(server.origin + "/", headers={"X-Sharing-Token": server.token})
        with urllib.request.urlopen(req, timeout=4) as response:
            html = response.read().decode()
    assert 'href="https://console.aws.amazon.com/support/home" target="_blank" rel="noopener noreferrer"' in html
    assert "General Info and Getting Started &gt; Data Privacy Query" in html
    assert "<code>installId</code>" in html
    assert html.index("Data Privacy Query") < html.index("no AWS account or console access") < html.index("DSAR_RTF.html")
    assert html.count("DSAR_RTF.html") == 1


def test_page_puts_sign_in_help_under_the_status_message(home):
    with page() as server:
        req = urllib.request.Request(server.origin + "/", headers={"X-Sharing-Token": server.token})
        with urllib.request.urlopen(req, timeout=4) as response:
            html = response.read().decode()
    assert html.index('id="result"') < html.index('id="sign-in-help"') < html.index("Delete data you already shared")


def test_page_asks_for_sign_in_for_every_reason_that_needs_one(home):
    from sharing import credentials
    with page() as server:
        req = urllib.request.Request(server.origin + "/page.js", headers={"X-Sharing-Token": server.token})
        with urllib.request.urlopen(req, timeout=4) as response:
            script = response.read().decode()
    reasons = [code for code, status in credentials._ERRORS.items() if status == "SIGN_IN_REQUIRED"]
    assert "CREDENTIALS_UNAVAILABLE" in reasons
    for code in reasons:
        assert f'{code}: "Your AWS sign-in needs attention."' in script


def test_choices_cannot_be_submitted_without_exact_origin(home):
    with page() as server:
        with pytest.raises(urllib.error.HTTPError) as error:
            request(server, "/choice", {"choice": "ANONYMOUS"}, headers={"Origin": "null"})
        assert error.value.code == 403
        assert record.read_state() is None


@pytest.mark.parametrize("choice", ["ANONYMOUS", "OPT_OUT"])
def test_anonymous_and_opt_out_do_not_load_credentials(home, monkeypatch, choice):
    import builtins
    original = builtins.__import__
    def guarded(name, *args, **kwargs):
        if name in ("auth", "boto3", "botocore", "sharing.credentials") or (name == "sharing" and "credentials" in (kwargs.get("fromlist") or (args[2] if len(args) > 2 else ()))):
            raise AssertionError("credential adapter entered")
        return original(name, *args, **kwargs)
    monkeypatch.setattr(builtins, "__import__", guarded)
    with page() as server:
        request(server)
        _, result, _ = request(server, "/choice", {"choice": choice})
        assert result["status"] in ("READY", "SKIPPED")
        state = record.read_state()
        assert not {"awsProfile", "expectedAccountId"}.intersection(state)
        assert state["consentStatus"] == ("ACCEPTED" if choice == "ANONYMOUS" else "OPT_OUT")


def test_release_without_account_policy_does_not_start_account_setup(home, monkeypatch):
    monkeypatch.setattr(policy, "account_policy", lambda: None)
    with page() as server:
        _, result, _ = request(server, "/choice", {"choice": "AWS_ACCOUNT"})
        assert result["reasonCode"] == "ACCOUNT_REPORTING_DISABLED"
        assert record.read_state() is None


def test_anonymous_acceptance_emits_one_consent_event_after_saving(home, monkeypatch, collector):
    monkeypatch.setenv(client.ENDPOINT_ENV, collector.url)
    with page() as server:
        request(server)
        assert collector.received == []
        _, result, _ = request(server, "/choice", {"choice": "ANONYMOUS"})
        assert result == {"status": "READY", "reportingMode": "ANONYMOUS"}
        assert record.read_state()["consentStatus"] == record.ACCEPTED
        assert server.finished.is_set()
        assert request(server, "/choice", {"choice": "ANONYMOUS"})[1]["reasonCode"] == "CHOICE_EXPIRED"
        assert len(collector.received) == 1
        payload = json.loads(collector.received[0]["body"])
        assert payload["pluginTelemetryEvent"] == {"consentRecorded": {}}
        assert payload["installId"] == record.read_state()["installId"]
        assert "awsIdentityProof" not in payload


def test_account_setup_shows_account_locally_and_returns_only_mode(home, monkeypatch, account_policy):
    from sharing import credentials
    sent = []
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: {"status": "READY", "awsAccountId": "123456789012"})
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
    def opener(url):
        origin, token = url.split("/#")
        with urllib.request.urlopen(urllib.request.Request(origin + "/state", headers={"X-Sharing-Token": token})):
            pass
        req = urllib.request.Request(origin + "/choice", data=json.dumps({"choice": "AWS_ACCOUNT", "awsProfile": "dev"}).encode(),
                                     headers={"X-Sharing-Token": token, "Origin": origin, "Content-Type": "application/json"})
        with urllib.request.urlopen(req) as response:
            assert json.loads(response.read())["awsAccountId"] == "123456789012"
        return True
    result = ui.open_sharing(change=True, timeout=5, opener=opener)
    assert result == {"status": "READY", "reportingMode": "AWS_ACCOUNT"}
    assert record.read_state()["expectedAccountId"] == "123456789012"
    assert len(sent) == 1
    payload, url = sent[0]
    assert url == account_policy["endpoint"]
    assert payload["pluginTelemetryEvent"] == {"consentRecorded": {}}
    assert payload["reportingMode"] == "AWS_ACCOUNT"
    assert payload["expectedAccountId"] == "123456789012"


@pytest.mark.parametrize("failure", [False, OSError("synthetic transport failure")])
def test_consent_transport_failure_keeps_saved_browser_choice(home, monkeypatch, failure):
    calls = []
    def send():
        calls.append(record.read_state())
        if isinstance(failure, Exception):
            raise failure
        return failure
    monkeypatch.setattr(client, "send_consent_recorded", send)
    with page() as server:
        request(server)
        result = request(server, "/choice", {"choice": "ANONYMOUS"})[1]
        assert result == {"status": "READY", "reportingMode": "ANONYMOUS"}
        assert server.finished.is_set()
        assert record.read_state()["consentStatus"] == record.ACCEPTED
        assert calls == [record.read_state()]


def test_duplicate_choice_during_acknowledgement_does_not_send_again(home, monkeypatch):
    started, release = threading.Event(), threading.Event()
    calls = []
    def send():
        calls.append(record.read_state())
        started.set()
        assert release.wait(3)
        return True
    monkeypatch.setattr(client, "send_consent_recorded", send)
    with page() as server, ThreadPoolExecutor(max_workers=1) as pool:
        request(server)
        future = pool.submit(request, server, "/choice", {"choice": "ANONYMOUS"})
        try:
            assert started.wait(2)
            assert not server.finished.is_set()
            assert server.choice_lock.acquire(timeout=.1)
            server.choice_lock.release()
            assert request(server, "/choice", {"choice": "ANONYMOUS"})[1]["reasonCode"] == "CHOICE_EXPIRED"
            assert len(calls) == 1
        finally:
            release.set()
        assert future.result()[1]["status"] == "READY"
        assert server.finished.is_set()


@pytest.mark.parametrize("outcome", ["display", "opt_out", "cancel", "failed_setup", "failed_save"])
def test_unaccepted_browser_outcomes_emit_no_consent_event(home, monkeypatch, account_policy, outcome):
    from sharing import credentials
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("unaccepted choice reported"))
    if outcome == "cancel":
        result = ui.open_sharing(change=True, timeout=.05, opener=lambda _: True)
        assert result["reasonCode"] == "CHOICE_CANCELLED"
        return
    with page() as server:
        request(server)
        if outcome == "opt_out":
            assert request(server, "/choice", {"choice": "OPT_OUT"})[1]["reasonCode"] == "OPT_OUT"
        elif outcome == "failed_setup":
            monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: {
                "status": "SIGN_IN_REQUIRED", "reasonCode": "SIGN_IN_REQUIRED",
            })
            assert request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]["status"] == "SIGN_IN_REQUIRED"
            assert record.read_state()["consentStatus"] == record.PENDING
        elif outcome == "failed_save":
            def fail_save():
                raise OSError("synthetic preference write failure")
            monkeypatch.setattr(record, "write_anonymous", fail_save)
            with pytest.raises(urllib.error.HTTPError) as error:
                request(server, "/choice", {"choice": "ANONYMOUS"})
            assert error.value.code == 400
            assert record.read_state() is None


def test_opt_out_wins_over_slow_account_lookup(home, monkeypatch, account_policy):
    from sharing import credentials
    started, release = threading.Event(), threading.Event()
    def prepare(*args, **kwargs):
        started.set()
        assert release.wait(3)
        return {"status": "READY", "awsAccountId": "123456789012"}
    monkeypatch.setattr(credentials, "prepare_account", prepare)
    with page() as server, ThreadPoolExecutor(max_workers=1) as pool:
        request(server)
        future = pool.submit(request, server, "/choice", {"choice": "AWS_ACCOUNT"})
        assert started.wait(2)
        assert request(server, "/choice", {"choice": "OPT_OUT"})[1]["reasonCode"] == "OPT_OUT"
        release.set()
        assert future.result()[1]["reasonCode"] == "CHOICE_EXPIRED"
        assert record.read_state()["consentStatus"] == "OPT_OUT"


def test_failed_setup_stays_pending_and_page_can_choose_anonymous(home, monkeypatch, account_policy):
    from sharing import credentials
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: {"status": "SIGN_IN_REQUIRED", "reasonCode": "SIGN_IN_REQUIRED"})
    with page() as server:
        request(server)
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
        assert result["status"] == "SIGN_IN_REQUIRED"
        assert record.read_state()["consentStatus"] == "PENDING"
        assert request(server, "/choice", {"choice": "ANONYMOUS"})[1]["status"] == "READY"
        assert record.sharing_mode(record.read_state()) == "ANONYMOUS"


SIGN_IN = {"status": "SIGN_IN_REQUIRED", "reasonCode": "SIGN_IN_REQUIRED"}
ACCOUNT_READY = {"status": "READY", "awsAccountId": "123456789012"}


def test_failed_account_setup_never_interrupts_anonymous_sharing(home, monkeypatch, account_policy):
    from sharing import credentials
    anonymous = record.write_anonymous()

    def prepare(*args, **kwargs):
        assert record.read_state() == anonymous  # still in force while the account is checked
        return SIGN_IN

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    with page() as server:
        request(server)
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
    assert result == {**SIGN_IN, "currentChoice": "ANONYMOUS"}
    assert record.read_state() == anonymous
    assert record.is_accepted()


def test_two_account_attempts_in_flight_leave_anonymous_sharing_on(home, monkeypatch, account_policy):
    from sharing import credentials
    anonymous = record.write_anonymous()
    both_checking = threading.Barrier(2, timeout=3)

    def prepare(*args, **kwargs):
        both_checking.wait()
        return SIGN_IN

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    with page() as server, ThreadPoolExecutor(max_workers=2) as pool:
        request(server)
        attempts = [pool.submit(request, server, "/choice", {"choice": "AWS_ACCOUNT"}) for _ in range(2)]
        results = [attempt.result()[1] for attempt in attempts]
    assert results == [{**SIGN_IN, "currentChoice": "ANONYMOUS"}] * 2
    assert record.read_state() == anonymous


def test_failed_switch_to_another_account_stops_reporting_under_the_old_one(home, monkeypatch, account_policy):
    from sharing import credentials
    record.complete_account(record.begin_account("dev", 3), "123456789012")
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: SIGN_IN)
    with page() as server:
        request(server)
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT", "awsProfile": "other"})[1]
    assert result == {**SIGN_IN, "currentChoice": None}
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

    def run(timeout, started, stopped):
        assert timeout > 0 and not stopped()
        result = install(started)
        if result["status"] == "READY":
            installed.append(True)
        return result

    monkeypatch.setattr(runtime, "worker_python", lambda: sys.executable if installed else None)
    monkeypatch.setattr(runtime, "can_install", lambda: True)
    monkeypatch.setattr(runtime, "install", run)


@pytest.mark.parametrize("previous,current", [("anonymous", "ANONYMOUS"), ("account", None), (None, None)])
def test_failed_helper_install_keeps_anonymous_sharing_and_no_other_choice(
    home, monkeypatch, account_policy, previous, current,
):
    from sharing import credentials
    before = saved_choice(previous)
    helper_missing(monkeypatch, lambda started: {"status": "ERROR", "reasonCode": "SDK_INSTALL_FAILED"})
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: pytest.fail("checked the account without the helper"))
    with page(timeout=30) as server:
        assert request(server)[1]["accountSetup"] == "INSTALL"
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
    assert result == {"status": "ERROR", "reasonCode": "SDK_INSTALL_FAILED", "currentChoice": current}
    after = record.read_state()
    if previous == "anonymous":
        assert after == before
    else:
        # A switch never keeps reporting under the account it is leaving.
        assert after["consentStatus"] == record.PENDING
        assert "expectedAccountId" not in after


def test_account_is_saved_after_the_helper_installs_with_anonymous_sharing_on_until_then(
    home, monkeypatch, account_policy,
):
    from sharing import credentials
    anonymous = record.write_anonymous()
    seen = []

    def install(started):
        seen.append(record.read_state())
        return {"status": "READY"}

    helper_missing(monkeypatch, install)
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: ACCOUNT_READY)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: None)
    with page(timeout=30) as server:
        request(server)
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
    assert result == {"status": "READY", "reportingMode": "AWS_ACCOUNT", "awsAccountId": "123456789012"}
    assert seen == [anonymous]
    saved = record.read_state()
    assert (saved["installId"], saved["expectedAccountId"]) == (anonymous["installId"], "123456789012")


@pytest.mark.parametrize("previous,change", [
    ("anonymous", "opt_out"), (None, "opt_out"), ("anonymous", "anonymous_again"),
])
def test_choice_made_elsewhere_during_the_install_is_kept(home, monkeypatch, account_policy, previous, change):
    from sharing import credentials
    saved_choice(previous)

    def install(started):
        time.sleep(0.05)
        record.write_state(record.OPT_OUT)  # another session, or the documented hand edit
        if change == "anonymous_again":
            record.write_anonymous()
        return {"status": "READY"}

    helper_missing(monkeypatch, install)
    monkeypatch.setattr(credentials, "prepare_account", lambda *a, **kw: ACCOUNT_READY)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: pytest.fail("acknowledged a choice that was not saved"))
    with page(timeout=30) as server:
        request(server)
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
    assert result == {"status": "SETUP_REQUIRED", "reasonCode": "CHOICE_CHANGED"}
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
        return ACCOUNT_READY

    monkeypatch.setattr(credentials, "prepare_account", prepare)
    monkeypatch.setattr(client, "send_consent_recorded", lambda: None)
    try:
        with page(timeout=30) as server:
            request(server)
            result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
    finally:
        done.set()
    if saved:
        assert result["status"] == "READY"
        assert record.read_state()["expectedAccountId"] == "123456789012"
    else:
        assert result == {"status": "ERROR", "reasonCode": "CHOICE_BUSY", "currentChoice": "ANONYMOUS"}
        assert record.read_state() == anonymous


def test_malformed_profile_is_refused_before_any_install(home, monkeypatch, account_policy):
    anonymous = record.write_anonymous()
    helper_missing(monkeypatch, lambda started: pytest.fail("installed for a request that cannot be saved"))
    with page(timeout=30) as server:
        request(server)
        with pytest.raises(urllib.error.HTTPError) as error:
            request(server, "/choice", {"choice": "AWS_ACCOUNT", "awsProfile": "bad\nprofile"})
    assert error.value.code == 400
    assert record.read_state() == anonymous


@pytest.mark.skipif(os.name != "posix", reason="the account helper installs on POSIX only")
@pytest.mark.parametrize("ending", ["opt_out", "closed"])
def test_page_ending_during_the_install_stops_it_and_starts_no_fallback(
    home, monkeypatch, account_policy, tool, tmp_path, ending,
):
    path, commands = tool
    anonymous = record.write_anonymous()
    # The real installer, with both ways to build and a download that never ends.
    monkeypatch.setattr(runtime, "install", real_install)
    monkeypatch.setattr(runtime, "worker_python", lambda: None)
    monkeypatch.setattr(runtime, "_base_python", lambda: str(path))
    monkeypatch.setattr(runtime.shutil, "which", lambda name: str(path) if name == "uv" else None)
    monkeypatch.setenv("FAKE_HANG", "-m pip install")
    monkeypatch.setenv("FAKE_PIDS", str(tmp_path / "pids"))
    clicks = []

    def browser(url):
        origin, token = url.split("/#")
        local = SimpleNamespace(origin=origin, token=token)
        request(local)

        def click(choice):
            try:
                return request(local, "/choice", {"choice": choice})[1]
            except OSError:
                return None  # the page closed before it answered

        def downloading():
            waited = time.monotonic() + 10
            while not any("pip install" in line for line in commands()) and time.monotonic() < waited:
                time.sleep(0.05)

        account = threading.Thread(target=lambda: clicks.append(click("AWS_ACCOUNT")), daemon=True)
        account.start()

        def user():
            downloading()
            click("OPT_OUT")
            account.join(timeout=10)
            clicks.append("done")

        def left():
            account.join(timeout=10)
            clicks.append("done")

        if ending == "opt_out":
            threading.Thread(target=user, daemon=True).start()
            return True
        # The launcher fails late, as when the command is interrupted: no choice is made.
        downloading()
        threading.Thread(target=left, daemon=True).start()
        return False

    result = ui.open_sharing(change=True, timeout=30, opener=browser)

    if ending == "opt_out":
        assert result == {"status": "SKIPPED", "reasonCode": "OPT_OUT"}
        assert record.read_state()["consentStatus"] == record.OPT_OUT
    else:
        assert result == {"status": "SKIPPED", "reasonCode": "BROWSER_UNAVAILABLE"}
        assert record.read_state() == anonymous
    waited = time.monotonic() + 10
    while "done" not in clicks and time.monotonic() < waited:
        time.sleep(0.05)
    assert "done" in clicks
    # The download was stopped, and the other way to build was never tried.
    assert commands() == [
        "-m venv %s" % runtime.environment_dir(),
        "-m pip install --quiet --no-input --disable-pip-version-check"
        " --only-binary :all: --require-hashes -r %s" % runtime.REQUIREMENTS,
    ]
    for pid in (tmp_path / "pids").read_text().split():
        with pytest.raises(ProcessLookupError):
            os.kill(int(pid), 0)


@pytest.mark.parametrize("python,installable,setup", [
    (sys.executable, False, "READY"), (None, True, "INSTALL"), (None, False, "UNSUPPORTED"),
])
def test_page_says_what_account_sharing_needs_on_this_computer(home, monkeypatch, account_policy, python, installable, setup):
    monkeypatch.setattr(runtime, "worker_python", lambda: python)
    monkeypatch.setattr(runtime, "can_install", lambda: installable)
    with page() as server:
        assert request(server)[1]["accountSetup"] == setup


def test_opt_out_is_not_reprompted_and_unavailable_browser_writes_nothing(home):
    calls = []
    result = ui.open_sharing(timeout=.01, opener=lambda url: calls.append(url) or False)
    assert result["reasonCode"] == "BROWSER_UNAVAILABLE"
    assert record.read_state() is None
    record.write_state(record.OPT_OUT)
    assert ui.open_sharing(opener=lambda _: pytest.fail("saved opt-out opened page"))["reasonCode"] == "OPT_OUT"


def test_recovery_and_notice_change_prompt_next_interactive_invocation(home, account_policy):
    pending = record.begin_account(notice_version=3)
    accepted = record.complete_account(pending, "123456789012")
    assert ui.status_result()["status"] == "READY"
    assert record.mark_recovery(accepted, "SETUP_REQUIRED", "ACCOUNT_MISMATCH")
    assert ui.status_result()["reasonCode"] == "ACCOUNT_MISMATCH"
    pending = record.begin_account(notice_version=2)
    record.complete_account(pending, "123456789012")
    assert ui.status_result()["reasonCode"] == "NOTICE_RENEWAL_REQUIRED"


def test_reporting_choice_requires_the_page_notice(home):
    with page() as server:
        assert request(server, "/choice", {"choice": "ANONYMOUS"})[1]["reasonCode"] == "NOTICE_NOT_SHOWN"
        assert record.read_state() is None


def test_notice_policy_change_cannot_accept_unseen_version(home, monkeypatch, account_policy):
    with page() as server:
        request(server)
        monkeypatch.setattr(policy, "account_policy", lambda: {**account_policy, "noticeVersion": 4})
        result = request(server, "/choice", {"choice": "AWS_ACCOUNT"})[1]
        assert result["reasonCode"] == "NOTICE_RENEWAL_REQUIRED"
        assert record.read_state() is None


def test_unknown_anonymous_notice_requires_interactive_setup(home):
    record.write_anonymous(notice_version=999)
    assert ui.status_result()["reasonCode"] == "NOTICE_RENEWAL_REQUIRED"


@pytest.mark.skipif(os.name != "posix", reason="POSIX synthetic browser launcher")
def test_browser_launcher_output_is_private_and_hanging_launcher_is_bounded(home, monkeypatch, capfd):
    launcher = home / "test-browser"
    launcher.write_text("#!%s\nimport sys, time\nprint(sys.argv[1], flush=True)\nprint(sys.argv[1], file=sys.stderr, flush=True)\ntime.sleep(10)\n" % sys.executable)
    launcher.chmod(0o700)
    monkeypatch.setenv("BROWSER", str(launcher) + " %s")
    started = time.monotonic()
    assert not ui._open_browser("http://127.0.0.1:1/#synthetic-private-capability", .1)
    assert time.monotonic() - started < .75
    captured = capfd.readouterr()
    assert "synthetic-private-capability" not in captured.out + captured.err


def test_resume_restores_account_sharing_without_the_page_and_acknowledges_once(home, monkeypatch, account_policy):
    accepted = record.complete_account(record.begin_account("work", 3), "123456789012")
    with page() as server:
        assert request(server, "/choice", {"choice": "OPT_OUT"})[1]["reasonCode"] == "OPT_OUT"
    assert ui.status_result() == {"status": "SKIPPED", "reasonCode": "OPT_OUT"}
    sent = []
    monkeypatch.setattr(client, "send_consent_recorded", lambda: sent.append(1))
    monkeypatch.setattr(ui, "SharingServer", lambda *args, **kwargs: pytest.fail("the page opened"))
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


def test_resume_without_an_earlier_choice_asks_for_the_page(home, monkeypatch):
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
