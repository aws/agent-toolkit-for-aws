"""Offline tests for setup_payment_user.py: resolving the deployed manager and connector, and --aws-billing.

Run: python -m unittest test_setup_payment_user   (the AgentCore SDK and CLI are stubbed)
"""
import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

_sdk = types.ModuleType("bedrock_agentcore.payments")
_sdk.PaymentManager = lambda **kwargs: None
sys.modules.setdefault("bedrock_agentcore", types.ModuleType("bedrock_agentcore"))
sys.modules.setdefault("bedrock_agentcore.payments", _sdk)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import setup_payment_user as setup  # noqa: E402

A = "arn:aws:bedrock-agentcore:us-west-2:111122223333:payment-manager/a-1"
B = "arn:aws:bedrock-agentcore:us-east-2:111122223333:payment-manager/b-1"
STATUS = {"region": "us-west-2", "resources": [
    {"resourceType": "payment-manager", "name": "A", "arn": A, "children": [
        {"resourceType": "payment-connector", "name": "Stripe", "id": "stripe-1"},
        {"resourceType": "payment-connector", "name": "Billing", "id": "billing-1"},
    ]},
    {"resourceType": "payment-manager", "name": "B", "arn": B, "children": [
        {"resourceType": "payment-connector", "name": "Only", "id": "only-1"},
    ]},
    {"resourceType": "agent", "name": "Agent"},
]}


def _cli(status):
    """Patch the AgentCore CLI so `agentcore status --json` prints the given status."""
    completed = subprocess.CompletedProcess([], 0, json.dumps(status))
    run = mock.patch.object(setup.subprocess, "run", return_value=completed)
    which = mock.patch.object(setup.shutil, "which", return_value="/usr/bin/agentcore")
    return which, run


class CliStatusTest(unittest.TestCase):
    def _resolve(self, *args, status=STATUS):
        which, run = _cli(status)
        with which, run:
            return setup._from_cli_status(*args)

    def test_a_manager_arn_picks_that_manager_and_its_only_connector(self):
        self.assertEqual(self._resolve(B, None, None, True), (B, "only-1", "us-west-2"))

    def test_names_pick_the_manager_and_connector(self):
        self.assertEqual(self._resolve(None, "A", "Billing", True), (A, "billing-1", "us-west-2"))

    def test_aws_billing_needs_no_connector(self):
        self.assertEqual(self._resolve(None, "A", None, False), (A, None, "us-west-2"))

    def test_several_managers_or_connectors_ask_for_a_name(self):
        for args, message in (((None, None, None, True), "Several managers"),
                              ((None, "A", None, True), "Several connectors")):
            with self.subTest(args=args):
                with self.assertRaises(SystemExit) as raised:
                    self._resolve(*args)
                self.assertIn(message, str(raised.exception))

    def test_no_cli_or_bad_output_falls_back(self):
        with mock.patch.object(setup.shutil, "which", return_value=None):
            self.assertEqual(setup._from_cli_status(None, None, None, True), (None, None, None))
        with mock.patch.object(setup.shutil, "which", return_value="/usr/bin/agentcore"), \
                mock.patch.object(setup.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "not json")):
            self.assertEqual(setup._from_cli_status(None, None, None, True), (None, None, None))


class DeployedStateTest(unittest.TestCase):
    def _resolve(self, state, *args):
        with tempfile.TemporaryDirectory() as project:
            path = Path(project, "agentcore/.cli/deployed-state.json")
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(state))
            cwd = os.getcwd()
            os.chdir(project)
            try:
                return setup._from_deployed_state(*args)
            finally:
                os.chdir(cwd)

    def test_the_older_cli_list_shape(self):
        state = {"targets": {"default": {"resources": {"payments": [
            {"name": "Pay", "managerArn": A, "connectors": [{"name": "Coinbase", "connectorId": "cb-1"}]}]}}}}
        self.assertEqual(self._resolve(state, None, None, None, True), (A, "cb-1"))

    def test_the_map_shape(self):
        state = {"targets": {"default": {"resources": {"payments": {
            "Pay": {"managerArn": A, "connectors": {"Coinbase": {"connectorId": "cb-1"}}}}}}}}
        self.assertEqual(self._resolve(state, None, "Pay", "Coinbase", True), (A, "cb-1"))


class AwsBillingSetupTest(unittest.TestCase):
    def setUp(self):
        # main() reads these as argument defaults; keep the caller's shell from changing the result.
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in ("AWS_REGION", "PAYMENT_MANAGER_ARN", "PAYMENT_CONNECTOR_ID"):
            os.environ.pop(name, None)

    def test_aws_billing_creates_only_the_session(self):
        manager = mock.Mock(create_payment_session=mock.Mock(return_value={"paymentSessionId": "payment-session-1"}))
        argv = ["setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "5", "--manager-arn", A]
        out = io.StringIO()
        with mock.patch.object(sys, "argv", argv), mock.patch.object(setup, "PaymentManager", return_value=manager), \
                contextlib.redirect_stdout(out):
            setup.main()
        manager.create_payment_instrument.assert_not_called()
        manager.create_payment_session.assert_called_once_with(
            user_id="alice", expiry_time_in_minutes=60,
            limits={"maxSpendAmount": {"value": "5", "currency": "USD"}})
        self.assertIn("export PAYMENT_INSTRUMENT_ID=aws.agentcorepayments.awsbilling.v1", out.getvalue())
        self.assertIn("export PAYMENT_SESSION_ID=payment-session-1", out.getvalue())
        self.assertIn("export AWS_REGION=us-west-2", out.getvalue())  # from the manager ARN
        self.assertNotIn("Delegation", out.getvalue())

    def test_the_manager_arn_sets_the_region_even_with_another_aws_region(self):
        # Reproduces a live failure: AWS_REGION=us-west-2 in the shell, manager in us-east-2.
        manager = mock.Mock(create_payment_session=mock.Mock(return_value={"paymentSessionId": "payment-session-1"}))
        argv = ["setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "1", "--manager-arn", B]
        out = io.StringIO()
        with mock.patch.dict(os.environ, {"AWS_REGION": "us-west-2"}), mock.patch.object(sys, "argv", argv), \
                mock.patch.object(setup, "PaymentManager", return_value=manager) as factory, \
                contextlib.redirect_stdout(out):
            setup.main()
        factory.assert_called_once_with(payment_manager_arn=B, region_name="us-east-2")
        self.assertIn("export AWS_REGION=us-east-2", out.getvalue())

    def test_a_region_that_does_not_match_the_manager_is_refused(self):
        argv = ["setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--budget", "1",
                "--manager-arn", B, "--region", "us-west-2"]
        with mock.patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as raised:
            setup.main()
        self.assertIn("us-east-2", str(raised.exception))

    def test_aws_billing_without_a_budget_is_refused(self):
        argv = ["setup_payment_user.py", "--aws-billing", "--user-id", "alice", "--manager-arn", A]
        with mock.patch.object(sys, "argv", argv), self.assertRaises(SystemExit) as raised:
            setup.main()
        self.assertIn("--budget", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
