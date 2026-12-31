"""Offline tests for checkout_backend.py: the checkout steps, the sandbox check, and the loopback server (no AWS).

Run: python -m unittest test_checkout_backend   (boto3 and the AgentCore SDK are stubbed)
"""
import http.client
import importlib
import json
import os
import socket
import sys
import threading
import time
import types
import unittest
from unittest import mock

# Stub the SDK and boto3 so the tests run without them; each test installs its own _manager.
_sdk = types.ModuleType("bedrock_agentcore.payments")
_sdk.PaymentManager = lambda **kwargs: None
sys.modules.setdefault("bedrock_agentcore", types.ModuleType("bedrock_agentcore"))
sys.modules.setdefault("bedrock_agentcore.payments", _sdk)
sys.modules.setdefault("boto3", types.SimpleNamespace(client=None))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import checkout_backend as backend  # noqa: E402

ARN = "arn:aws:bedrock-agentcore:us-east-1:111122223333:payment-manager/pm-test"


class _Manager:
    """Records SDK calls and answers like AgentCore Payments for one Stripe payment intent."""

    def __init__(self):
        self.calls, self.approval, self.status = [], "BUYER_APPROVAL_REQUIRED", "CREATED"
        self.connector = "connector-1"

    def _record(self, name, kwargs):
        self.calls.append((name, kwargs))

    def get_payment_intent(self, **kwargs):
        self._record("get", kwargs)
        return {"paymentIntentId": kwargs["payment_intent_id"], "status": self.status, "captureStrategy": "FUTURE",
                "paymentConnectorId": self.connector,
                "buyerApprovalStatus": self.approval, "checkoutDetails": {"totalAmount": {"currency": "USD"}}}

    def create_buyer_approval_url(self, **kwargs):
        self._record("approval-url", kwargs)
        return {"buyerApprovalUrl": "https://approval.example/x", "expiresAt": "2026-12-10T00:10:00Z"}

    def initiate_payment_intent(self, **kwargs):
        self._record("initiate", kwargs)
        return {"partnerIntentData": {"clientSecret": "cs_test", "publishableKey": "pk_test_x"}}

    def authorize_payment_intent(self, **kwargs):
        self._record("authorize", kwargs)
        return {"paymentIntent": {"status": "AUTHORIZED"}}

    def capture_payment_intent(self, **kwargs):
        self._record("capture", kwargs)
        return {"paymentIntent": {"status": "CAPTURED"}, "capture": {"status": "CAPTURED"}}

    def cancel_payment_intent(self, **kwargs):
        self._record("cancel", kwargs)
        return {"status": "CANCELLED"}

    def last(self, name):
        return [kwargs for call, kwargs in self.calls if call == name][-1]


class CheckoutStepsTest(unittest.TestCase):
    def setUp(self):
        self.manager = _Manager()
        patcher = mock.patch.object(backend, "_manager", self.manager)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_checkout_does_not_start_before_the_buyer_approves(self):
        with self.assertRaises(backend.CheckoutError):
            backend.start_checkout("pi-1", "buyer-1")
        self.assertNotIn("initiate", [name for name, _ in self.manager.calls])

    def test_a_retried_initiate_reuses_its_idempotency_token(self):
        self.manager.approval = "BUYER_APPROVAL_CONFIRMED"
        first = backend.start_checkout("pi-1", "buyer-1")
        token = self.manager.last("initiate")["client_token"]
        backend.start_checkout("pi-1", "buyer-1")
        self.assertEqual(self.manager.last("initiate")["client_token"], token)
        self.assertEqual(first["provider"], "stripe")
        self.assertEqual(first["captureStrategy"], "FUTURE")

    def test_each_authorize_gets_a_new_token_unless_one_is_passed(self):
        backend.authorize("pi-1", "buyer-1")
        first = self.manager.last("authorize")["client_token"]
        backend.authorize("pi-1", "buyer-1")
        self.assertNotEqual(self.manager.last("authorize")["client_token"], first)
        backend.authorize("pi-1", "buyer-1", "S01-amazon-session", client_token=first)
        call = self.manager.last("authorize")
        self.assertEqual((call["client_token"], call["partner_callback_result"]), (first, "S01-amazon-session"))

    def test_capture_needs_a_caller_chosen_token(self):
        with self.assertRaises(TypeError):
            backend.capture("pi-1", "buyer-1")  # pylint: disable=missing-kwoa
        backend.capture("pi-1", "buyer-1", client_token="shipment-1",
                        capture_amount={"value": "5.00", "currency": "USD"})
        call = self.manager.last("capture")
        self.assertEqual((call["client_token"], call["capture_amount"]),
                         ("shipment-1", {"value": "5.00", "currency": "USD"}))

    def test_the_provider_is_named_from_partner_intent_data(self):
        cases = {"amazonpay": {"buttonPayload": "x"}, "paypal": {"orderId": "1"}, "stripe": {"clientSecret": "c"},
                 "unknown": {}}
        for provider, data in cases.items():
            with self.subTest(provider=provider):
                self.assertEqual(backend._provider(data), provider)
        self.assertEqual(backend._provider({"setupCheckoutUrl": "https://checkout.stripe.com/x"}), "stripe")


class SandboxCheckTest(unittest.TestCase):
    """The sandbox server refuses LIVE credential providers; it reads only non-secret configuration."""

    def _check(self, provider_output, publishable_key_env=None):
        control = mock.Mock()
        control.get_payment_connector.return_value = {"credentialProviderConfigurations": [
            {"stripe": {"credentialProviderArn": "arn:aws:acps:us-east-1:111122223333:token-vault/default/x/cp-1"}}]}
        control.get_payment_credential_provider.return_value = {"providerConfigurationOutput": provider_output}
        env = {"CHECKOUT_STRIPE_PUBLISHABLE_KEY": publishable_key_env} if publishable_key_env else {}
        with mock.patch.object(backend, "PAYMENT_MANAGER_ARN", ARN), \
                mock.patch.object(backend, "PAYMENT_CONNECTOR_ID", "connector-1"), \
                mock.patch.object(backend.boto3, "client", return_value=control), \
                mock.patch.dict(os.environ, env, clear=False):
            if not publishable_key_env:
                os.environ.pop("CHECKOUT_STRIPE_PUBLISHABLE_KEY", None)
            result = backend._assert_sandbox()
        control.get_payment_connector.assert_called_once_with(paymentManagerId="pm-test",
                                                              paymentConnectorId="connector-1")
        control.get_payment_credential_provider.assert_called_once_with(name="cp-1")
        return result

    def test_sandbox_providers_pass(self):
        self.assertIsNone(self._check({"payPalConfiguration": {"environment": "SANDBOX"}}))
        self.assertIsNone(self._check(_stripe(publishableKey="pk_test_123")))
        self.assertIsNone(self._check(_stripe(), publishable_key_env="pk_test_456"))

    def test_the_amazon_pay_region_comes_from_the_credential_provider(self):
        self.assertEqual(self._check({"amazonPayConfiguration": {"environment": "SANDBOX", "amazonPayRegion": "EU"}}),
                         "EU")

    def test_the_amazon_pay_script_region_follows_the_credential(self):
        self.assertEqual(backend._amazon_pay_script_region("EU", None), "EU")
        self.assertEqual(backend._amazon_pay_script_region("EU", "EU"), "EU")
        self.assertEqual(backend._amazon_pay_script_region(None, "EU"), "EU")  # older credential without a region
        self.assertEqual(backend._amazon_pay_script_region(None, None), "NA")
        with self.assertRaises(SystemExit) as raised:
            backend._amazon_pay_script_region("NA", "EU")
        self.assertIn("doesn't match", str(raised.exception))

    def test_live_providers_are_refused(self):
        for output, key in (
            ({"payPalConfiguration": {"environment": "LIVE"}}, None),
            ({"amazonPayConfiguration": {"environment": "LIVE", "amazonPayRegion": "NA"}}, None),
            (_stripe(publishableKey="pk_live_123"), None),
            (_stripe(publishableKey="pk_test_123"), "pk_live_456"),
            (_stripe(), None),  # no publishable key anywhere, so the mode can't be checked
            ({}, None),
        ):
            with self.subTest(output=output, key=key), self.assertRaises(SystemExit):
                self._check(output, key)


def _stripe(**fields):
    """A realistic stripeConfiguration output: restrictedKeyArn is always present (the key itself never is)."""
    secret = {"secretArn": "arn:aws:secretsmanager:us-east-1:111122223333:secret:rk"}
    return {"stripeConfiguration": {"restrictedKeyArn": secret, **fields}}


def _free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class SandboxServerTest(unittest.TestCase):
    """The loopback server: same-origin JSON only, the approval guard, and the AUTHORIZED-only capture route."""

    @classmethod
    def setUpClass(cls):
        cls.manager = _Manager()
        cls.port = _free_port()
        cls.patches = [mock.patch.object(backend, "_manager", cls.manager),
                       mock.patch.object(backend, "PAYMENT_CONNECTOR_ID", "connector-1"),
                       mock.patch.object(backend, "_assert_sandbox", return_value=None),
                       mock.patch.dict(os.environ, {"PAYMENT_TEST_USER_ID": "buyer-1"})]
        for patcher in cls.patches:
            patcher.start()
        threading.Thread(target=backend.serve, args=(cls.port,), daemon=True).start()
        for _ in range(50):  # wait for the listener
            try:
                socket.create_connection(("127.0.0.1", cls.port), timeout=0.1).close()
                break
            except OSError:
                time.sleep(0.05)

    @classmethod
    def tearDownClass(cls):
        for patcher in reversed(cls.patches):
            patcher.stop()

    def setUp(self):
        self.manager.calls.clear()
        self.manager.approval, self.manager.status = "BUYER_APPROVAL_REQUIRED", "CREATED"
        self.manager.connector = "connector-1"

    def _request(self, method, path, body=None, host=None, origin="default", content_type="application/json"):
        host = host or f"localhost:{self.port}"
        headers = {"Host": host}
        if origin:
            headers["Origin"] = f"http://localhost:{self.port}" if origin == "default" else origin
        if content_type:
            headers["Content-Type"] = content_type
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = connection.getresponse()
        payload = response.read()
        connection.close()
        return response.status, json.loads(payload) if response.getheader("Content-Type", "").startswith(
            "application/json") else payload

    def test_the_server_listens_on_loopback_only(self):
        with socket.socket() as probe:
            probe.settimeout(0.5)
            self.assertEqual(probe.connect_ex(("127.0.0.1", self.port)), 0)
        status, page = self._request("GET", "/")
        self.assertEqual(status, 200)
        self.assertIn(b"<html", page.lower())

    def test_requests_under_another_host_name_are_refused(self):
        self.assertEqual(self._request("GET", "/", host=f"attacker.example:{self.port}")[0], 403)
        self.assertEqual(self._request("POST", "/api/status", {"paymentIntentId": "pi-1"},
                                       host=f"attacker.example:{self.port}")[0], 403)

    def test_cross_site_and_non_json_posts_are_refused(self):
        self.assertEqual(self._request("POST", "/api/status", {"paymentIntentId": "pi-1"},
                                       origin="https://attacker.example")[0], 403)
        self.assertEqual(self._request("POST", "/api/status", {"paymentIntentId": "pi-1"}, origin=None)[0], 403)
        self.assertEqual(self._request("POST", "/api/status", {"paymentIntentId": "pi-1"},
                                       content_type="text/plain")[0], 415)
        self.assertEqual(self.manager.calls, [])

    def test_checkout_starts_only_after_approval(self):
        status, body = self._request("POST", "/api/start", {"paymentIntentId": "pi-1"})
        self.assertEqual(status, 409)
        self.assertIn("not confirmed", body["error"])
        self.manager.approval = "BUYER_APPROVAL_CONFIRMED"
        status, body = self._request("POST", "/api/start", {"paymentIntentId": "pi-1"})
        self.assertEqual((status, body["provider"]), (200, "stripe"))

    def test_the_approval_url_is_bound_to_the_page_origin(self):
        status, body = self._request("POST", "/api/approval-url", {"paymentIntentId": "pi-1"})
        self.assertEqual(status, 200)
        call = self.manager.last("approval-url")
        self.assertEqual((call["parent_origin"], call["user_id"]), (f"http://localhost:{self.port}", "buyer-1"))
        self.assertEqual(body["buyerApprovalUrl"], "https://approval.example/x")

    def test_the_amazon_pay_session_is_passed_to_authorize(self):
        status, _ = self._request("POST", "/api/authorize", {"paymentIntentId": "pi-1",
                                                             "amazonCheckoutSessionId": "S01-session"})
        self.assertEqual(status, 200)
        self.assertEqual(self.manager.last("authorize")["partner_callback_result"], "S01-session")

    def test_only_an_authorized_intent_can_be_captured_from_the_page(self):
        self.assertEqual(self._request("POST", "/api/capture", {"paymentIntentId": "pi-1"})[0], 409)
        self.assertNotIn("capture", [name for name, _ in self.manager.calls])
        self.manager.status = "AUTHORIZED"
        status, body = self._request("POST", "/api/capture", {"paymentIntentId": "pi-1"})
        self.assertEqual((status, body["status"]), (200, "CAPTURED"))
        token = self.manager.last("capture")["client_token"]
        self._request("POST", "/api/capture", {"paymentIntentId": "pi-1"})
        self.assertEqual(self.manager.last("capture")["client_token"], token)  # a page retry repeats the same capture

    def test_another_connectors_intent_is_refused(self):
        # A LIVE connector on the same manager must not be driven by the sandbox server.
        self.manager.connector, self.manager.approval = "live-connector", "BUYER_APPROVAL_CONFIRMED"
        for path in ("/api/status", "/api/approval-url", "/api/start", "/api/authorize", "/api/capture"):
            with self.subTest(path=path):
                status, body = self._request("POST", path, {"paymentIntentId": "pi-1"})
                self.assertEqual(status, 409)
                self.assertIn("PAYMENT_CONNECTOR_ID", body["error"])
        self.assertEqual({name for name, _ in self.manager.calls}, {"get"})

    def test_unknown_routes_and_bad_bodies_fail_closed(self):
        self.assertEqual(self._request("POST", "/api/refund", {"paymentIntentId": "pi-1"})[0], 404)
        self.assertEqual(self._request("POST", "/api/status", {})[0], 400)
        self.assertEqual(self._request("GET", "/node_modules/secret")[0], 404)


class RegionTest(unittest.TestCase):
    """The payment manager's ARN sets the Region, even when the shell's AWS_REGION names another one."""

    def test_the_manager_arn_wins_over_aws_region(self):
        arn = "arn:aws:bedrock-agentcore:us-east-2:111122223333:payment-manager/pm-test"
        try:
            with mock.patch.dict(os.environ, {"PAYMENT_MANAGER_ARN": arn, "AWS_REGION": "us-west-2"}):
                importlib.reload(backend)
                self.assertEqual(backend.REGION, "us-east-2")
            with mock.patch.dict(os.environ, {"AWS_REGION": "eu-west-1"}):
                os.environ.pop("PAYMENT_MANAGER_ARN", None)
                importlib.reload(backend)
                self.assertEqual(backend.REGION, "eu-west-1")
        finally:
            importlib.reload(backend)

    def test_arn_region(self):
        arn = "arn:aws:bedrock-agentcore:eu-central-1:111122223333:payment-manager/x"
        self.assertEqual(backend._arn_region(arn), "eu-central-1")
        for value in (None, "", "not-an-arn", "arn:aws:iam::1:role/x"):
            with self.subTest(value=value):
                self.assertIsNone(backend._arn_region(value))


if __name__ == "__main__":
    unittest.main()
