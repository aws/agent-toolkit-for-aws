"""Offline tests for payment_intent_tools.py: cart math, input checks, and the buyer binding (no AWS).

Run: python -m unittest test_payment_intent_tools   (the AgentCore SDK is stubbed)
"""
import importlib
import json
import os
import sys
import threading
import types
import unittest
from unittest import mock

# Stub the SDK so the tests run without it; each test installs its own _manager.
_sdk = types.ModuleType("bedrock_agentcore.payments")
_sdk.PaymentManager = lambda **kwargs: None
sys.modules.setdefault("bedrock_agentcore", types.ModuleType("bedrock_agentcore"))
sys.modules.setdefault("bedrock_agentcore.payments", _sdk)
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import payment_intent_tools as tools  # noqa: E402

INTENT = {"paymentIntentId": "pi-1", "status": "CREATED", "buyerApprovalStatus": "BUYER_APPROVAL_REQUIRED",
          "captureStrategy": "INSTANT", "buyerApprovalUrl": "https://approval.example/secret",
          "partnerIntentData": {"clientSecret": "cs_test_secret"}}


class PaymentIntentToolsTest(unittest.TestCase):
    def setUp(self):
        self.manager = mock.Mock(create_payment_intent=mock.Mock(return_value=dict(INTENT)),
                                 get_payment_intent=mock.Mock(return_value=dict(INTENT)))
        patches = {"_manager": self.manager, "PAYMENT_CONNECTOR_ID": "stripe-connector",
                   "MERCHANT_NAME": "Example Shop",
                   "MERCHANT_WEBSITE": "https://shop.example", "CHECKOUT_RETURN_URL": "https://shop.example/return",
                   "CHECKOUT_PAGE_URL": "https://shop.example/checkout", "CAPTURE_STRATEGY": "INSTANT",
                   "CURRENCY": "USD"}
        for name, value in patches.items():
            patcher = mock.patch.object(tools, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_agent_gets_only_create_and_get(self):
        names = [tool.__name__ for tool in tools.payment_tools_for("buyer-1")]
        self.assertEqual(names, ["create_payment_intent", "get_payment_intent"])

    def test_a_missing_or_padded_buyer_id_is_rejected(self):
        for user_id in ("", "   ", " buyer-1", None, 42):
            with self.subTest(user_id=user_id), self.assertRaises(ValueError):
                tools.payment_tools_for(user_id)

    def test_prices_and_the_total_come_from_the_catalog(self):
        create, _ = tools.payment_tools_for("buyer-1")
        create([{"sku": "SKU-TEE", "quantity": 2, "price": "0.01"}, {"sku": "SKU-MUG", "quantity": 1}])
        kwargs = self.manager.create_payment_intent.call_args.kwargs
        details = kwargs["checkout_details"]
        self.assertEqual(details["totalAmount"], {"value": "52.50", "currency": "USD"})
        self.assertEqual(details["lineItems"], [
            {"sku": "SKU-TEE", "quantity": 2, "amount": {"value": "20.00", "currency": "USD"}},
            {"sku": "SKU-MUG", "quantity": 1, "amount": {"value": "12.50", "currency": "USD"}},
        ])
        self.assertEqual(details["merchant"], {"name": "Example Shop", "website": "https://shop.example"})
        self.assertEqual(details["returnUrl"], "https://shop.example/return")
        self.assertNotIn("amountMode", details)
        self.assertEqual(kwargs["payment_connector_id"], "stripe-connector")
        self.assertEqual(kwargs["capture_strategy"], "INSTANT")
        self.assertEqual(kwargs["user_id"], "buyer-1")

    def test_a_json_string_cart_is_accepted(self):
        create, _ = tools.payment_tools_for("buyer-1")
        result = json.loads(create('[{"sku": "SKU-MUG", "quantity": 3}]'))
        self.assertEqual(result["paymentIntentId"], "pi-1")
        details = self.manager.create_payment_intent.call_args.kwargs["checkout_details"]
        self.assertEqual(details["totalAmount"]["value"], "37.50")

    def test_setup_marks_the_total_as_a_maximum(self):
        with mock.patch.object(tools, "CAPTURE_STRATEGY", "SETUP"):
            tools.payment_tools_for("buyer-1")[0]([{"sku": "SKU-TEE", "quantity": 1}])
        kwargs = self.manager.create_payment_intent.call_args.kwargs
        self.assertEqual(kwargs["capture_strategy"], "SETUP")
        self.assertEqual(kwargs["checkout_details"]["amountMode"], "UPTO")

    def test_bad_carts_are_rejected_before_any_call(self):
        create, _ = tools.payment_tools_for("buyer-1")
        bad_carts = (
            [{"sku": "SKU-NOPE", "quantity": 1}],
            [{"sku": "SKU-TEE", "quantity": 0}],
            [{"sku": "SKU-TEE", "quantity": 100}],
            [{"sku": "SKU-TEE", "quantity": 1.5}],
            [{"sku": "SKU-TEE", "quantity": True}],
            [{"sku": "SKU-TEE"}],
            [], "not json", "{}", [None],
            [{"sku": "SKU-MUG", "quantity": 1}] * 101,
        )
        for cart in bad_carts:
            with self.subTest(cart=cart if len(str(cart)) < 80 else "101 items"):
                self.assertIn("error", json.loads(create(cart)))
        self.manager.create_payment_intent.assert_not_called()

    def test_results_never_carry_the_approval_url_or_provider_data(self):
        create, get = tools.payment_tools_for("buyer-1")
        for result in (json.loads(create([{"sku": "SKU-TEE", "quantity": 1}])), json.loads(get("pi-1"))):
            self.assertEqual(set(result), {"paymentIntentId", "status", "buyerApprovalStatus", "captureStrategy",
                                           "checkoutUrl"})
            self.assertEqual(result["checkoutUrl"], "https://shop.example/checkout?paymentIntentId=pi-1")

    def test_the_bound_buyer_survives_a_worker_thread(self):
        _, get = tools.payment_tools_for("buyer-2")
        worker = threading.Thread(target=get, args=("pi-1",))
        worker.start()
        worker.join()
        self.manager.get_payment_intent.assert_called_once_with(payment_intent_id="pi-1", user_id="buyer-2")

    def test_an_sdk_failure_is_returned_as_an_error(self):
        self.manager.create_payment_intent.side_effect = RuntimeError("ValidationException: bad connector")
        result = json.loads(tools.payment_tools_for("buyer-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
        self.assertIn("bad connector", result["error"])

    def test_missing_configuration_is_reported(self):
        with mock.patch.object(tools, "MERCHANT_NAME", None):
            result = json.loads(tools.payment_tools_for("buyer-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
        self.assertIn("MERCHANT_NAME", result["error"])
        self.manager.create_payment_intent.assert_not_called()


class RegionTest(unittest.TestCase):
    """The payment manager's ARN sets the Region, even when the shell's AWS_REGION names another one."""

    def test_the_manager_arn_wins_over_aws_region(self):
        arn = "arn:aws:bedrock-agentcore:us-east-2:111122223333:payment-manager/pm-test"
        try:
            with mock.patch.dict(os.environ, {"PAYMENT_MANAGER_ARN": arn, "AWS_REGION": "us-west-2"}):
                importlib.reload(tools)
                self.assertEqual(tools.REGION, "us-east-2")
            with mock.patch.dict(os.environ, {"AWS_REGION": "eu-west-1"}):
                os.environ.pop("PAYMENT_MANAGER_ARN", None)
                importlib.reload(tools)
                self.assertEqual(tools.REGION, "eu-west-1")
        finally:
            importlib.reload(tools)

    def test_arn_region(self):
        arn = "arn:aws:bedrock-agentcore:eu-central-1:111122223333:payment-manager/x"
        self.assertEqual(tools._arn_region(arn), "eu-central-1")
        for value in (None, "", "not-an-arn", "arn:aws:iam::1:role/x"):
            with self.subTest(value=value):
                self.assertIsNone(tools._arn_region(value))


if __name__ == "__main__":
    unittest.main()
