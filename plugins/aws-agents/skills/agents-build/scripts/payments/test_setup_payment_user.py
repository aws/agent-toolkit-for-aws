"""Tests for payment-user setup and v1 project resource discovery."""

import importlib.util
import json
import sys
import types
from pathlib import Path
from unittest.mock import Mock, patch

import pytest


script = Path(__file__).with_name("setup_payment_user.py")
spec = importlib.util.spec_from_file_location("setup_payment_user", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

MANAGER_ARN = "arn:aws:bedrock-agentcore:us-east-1:111111111111:payment-manager/test"
STATUS = {
    "resources": [{
        "resourceType": "payment-manager",
        "arn": MANAGER_ARN,
        "children": [{"resourceType": "payment-connector", "id": "connector-test"}],
    }],
}


def test_discovers_unique_payment_resources_from_v1_status(tmp_path, monkeypatch):
    (tmp_path / "agentcore").mkdir()
    (tmp_path / "agentcore" / "agentcore.json").write_text('{"version":2}')
    monkeypatch.chdir(tmp_path)

    with patch.object(module.subprocess, "run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = json.dumps(STATUS)
        assert module._from_deployed_state() == (MANAGER_ARN, "connector-test")
        assert module._from_deployed_state(manager_arn="arn:other") == (None, None)

        second_manager = {
            "resourceType": "payment-manager",
            "arn": "arn:aws:bedrock-agentcore:us-east-1:111111111111:payment-manager/other",
            "children": [{"resourceType": "payment-connector", "id": "other-connector"}],
        }
        run.return_value.stdout = json.dumps({
            "resources": [*STATUS["resources"], second_manager],
        })
        assert module._from_deployed_state() == (None, None)
        assert module._from_deployed_state(manager_arn=second_manager["arn"]) == (
            second_manager["arn"], "other-connector"
        )

        run.return_value.stdout = json.dumps({
            "resources": [{
                **STATUS["resources"][0],
                "children": [
                    *STATUS["resources"][0]["children"],
                    {"resourceType": "payment-connector", "id": "connector-2"},
                ],
            }],
        })
        assert module._from_deployed_state() == (MANAGER_ARN, None)
        assert run.call_count == 5


@pytest.mark.parametrize("missing_flag", ["--instrument-id", "--budget"])
def test_session_only_requires_instrument_and_budget(monkeypatch, missing_flag):
    arguments = [
        "setup_payment_user.py",
        "--user-id", "alice",
        "--session-only",
        "--instrument-id", "instrument-1",
        "--budget", "5",
    ]
    flag_index = arguments.index(missing_flag)
    del arguments[flag_index:flag_index + 2]
    monkeypatch.setattr(sys, "argv", arguments)

    with pytest.raises(SystemExit) as error:
        module.main()

    assert error.value.code == 2


def test_session_only_reuses_instrument_and_creates_bounded_session(monkeypatch, capsys):
    manager = Mock()
    manager.create_payment_session.return_value = {"paymentSessionId": "session-1"}
    payment_manager = Mock(return_value=manager)

    payments_module = types.ModuleType("bedrock_agentcore.payments")
    payments_module.PaymentManager = payment_manager
    agentcore_module = types.ModuleType("bedrock_agentcore")
    agentcore_module.payments = payments_module
    monkeypatch.setitem(sys.modules, "bedrock_agentcore", agentcore_module)
    monkeypatch.setitem(sys.modules, "bedrock_agentcore.payments", payments_module)
    monkeypatch.setattr(module.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: "approve")
    monkeypatch.setattr(sys, "argv", [
        "setup_payment_user.py",
        "--user-id", "alice",
        "--session-only",
        "--instrument-id", "instrument-1",
        "--budget", "5",
        "--manager-arn", MANAGER_ARN,
    ])

    module.main()

    payment_manager.assert_called_once_with(
        payment_manager_arn=MANAGER_ARN,
        region_name="us-east-1",
    )
    manager.create_payment_instrument.assert_not_called()
    manager.create_payment_session.assert_called_once_with(
        user_id="alice",
        expiry_time_in_minutes=60,
        limits={"maxSpendAmount": {"value": "5", "currency": "USD"}},
    )
    output = capsys.readouterr().out
    assert "Instrument ID : instrument-1" in output
    assert "Session ID    : session-1" in output


def test_session_creation_refuses_noninteractive_terminal(monkeypatch):
    monkeypatch.setattr(sys, "argv", [
        "setup_payment_user.py", "--user-id", "alice", "--session-only",
        "--instrument-id", "instrument-1", "--budget", "5",
    ])
    monkeypatch.setattr(module.sys.stdin, "isatty", lambda: False)

    with pytest.raises(SystemExit, match="interactive terminal"):
        module.main()


# --- AWS Billing (--aws-billing): a session on the service-managed instrument, no wallet ---

OTHER_REGION_ARN = "arn:aws:bedrock-agentcore:us-east-2:111111111111:payment-manager/east"


@pytest.fixture(autouse=True)
def _clean_environment(monkeypatch):
    # main() reads these as argument defaults; keep the caller's shell from changing the result.
    for name in ("AWS_REGION", "PAYMENT_MANAGER_ARN", "PAYMENT_CONNECTOR_ID", "AGENTCORE_TARGET"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def sdk(monkeypatch):
    """Stub the AgentCore SDK; return the PaymentManager factory and the manager it builds."""
    manager = Mock()
    manager.create_payment_session.return_value = {"paymentSessionId": "session-1"}
    factory = Mock(return_value=manager)
    payments_module = types.ModuleType("bedrock_agentcore.payments")
    payments_module.PaymentManager = factory
    agentcore_module = types.ModuleType("bedrock_agentcore")
    agentcore_module.payments = payments_module
    monkeypatch.setitem(sys.modules, "bedrock_agentcore", agentcore_module)
    monkeypatch.setitem(sys.modules, "bedrock_agentcore.payments", payments_module)
    return factory, manager


def _approve(monkeypatch, answer="approve"):
    monkeypatch.setattr(module.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda _: answer)


def test_aws_billing_creates_only_the_session(monkeypatch, capsys, sdk):
    factory, manager = sdk
    _approve(monkeypatch)
    monkeypatch.setattr(sys, "argv", [
        "setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "5",
        "--manager-arn", MANAGER_ARN,
    ])

    with patch.object(module.subprocess, "run") as run:
        module.main()

    run.assert_not_called()  # the manager ARN was given and AWS Billing needs no connector
    factory.assert_called_once_with(payment_manager_arn=MANAGER_ARN, region_name="us-east-1")
    manager.create_payment_instrument.assert_not_called()
    manager.create_payment_session.assert_called_once_with(
        user_id="alice",
        expiry_time_in_minutes=60,
        limits={"maxSpendAmount": {"value": "5", "currency": "USD"}},
    )
    output = capsys.readouterr().out
    assert "AWS Marketplace sellers without per-payment approval" in output
    assert "export PAYMENT_INSTRUMENT_ID=aws.agentcorepayments.awsbilling.v1" in output
    assert "export PAYMENT_SESSION_ID=session-1" in output
    assert "export AWS_REGION=us-east-1" in output
    assert "Wallet address" not in output
    assert "Delegation" not in output


def test_aws_billing_region_comes_from_the_manager_arn(monkeypatch, capsys, sdk):
    # A shell AWS_REGION set for another Region must not redirect the calls.
    factory, _ = sdk
    _approve(monkeypatch)
    monkeypatch.setenv("AWS_REGION", "us-west-2")
    monkeypatch.setattr(sys, "argv", [
        "setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "1",
        "--manager-arn", OTHER_REGION_ARN,
    ])

    module.main()

    factory.assert_called_once_with(payment_manager_arn=OTHER_REGION_ARN, region_name="us-east-2")
    assert "export AWS_REGION=us-east-2" in capsys.readouterr().out


def test_aws_billing_discovers_the_manager_without_a_unique_connector(tmp_path, monkeypatch, sdk):
    # A manager with a wallet connector and an AWS Billing connector has no unique connector,
    # which a wallet instrument needs but an AWS Billing session doesn't.
    factory, _ = sdk
    _approve(monkeypatch)
    (tmp_path / "agentcore").mkdir()
    (tmp_path / "agentcore" / "agentcore.json").write_text('{"version":2}')
    monkeypatch.chdir(tmp_path)
    status = {"resources": [{
        **STATUS["resources"][0],
        "children": [
            {"resourceType": "payment-connector", "id": "wallet-connector"},
            {"resourceType": "payment-connector", "id": "billing-connector"},
        ],
    }]}
    monkeypatch.setattr(sys, "argv", [
        "setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "5", "--target", "prod",
    ])

    with patch.object(module.subprocess, "run") as run:
        run.return_value.returncode = 0
        run.return_value.stdout = json.dumps(status)
        module.main()

    assert run.call_args.args[0] == ["agentcore", "status", "--target", "prod", "--json"]
    factory.assert_called_once_with(payment_manager_arn=MANAGER_ARN, region_name="us-east-1")


@pytest.mark.parametrize("extra", [[], ["--session-only"], ["--instrument-id", "instrument-1"]])
def test_aws_billing_rejects_a_missing_budget_or_a_wallet_instrument(monkeypatch, extra):
    arguments = ["setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--manager-arn", MANAGER_ARN]
    if extra:
        arguments += ["--budget", "5", *extra]
    monkeypatch.setattr(sys, "argv", arguments)

    with pytest.raises(SystemExit) as error:
        module.main()

    assert error.value.code == 2


def test_aws_billing_session_is_cancelled_without_approval(monkeypatch, sdk):
    factory, _ = sdk
    _approve(monkeypatch, answer="no")
    monkeypatch.setattr(sys, "argv", [
        "setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "5",
        "--manager-arn", MANAGER_ARN,
    ])

    with pytest.raises(SystemExit, match="cancelled"):
        module.main()

    factory.assert_not_called()
