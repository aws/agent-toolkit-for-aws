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
        names = [tool.__name__ for tool in tools.payment_tools_for("buyer-1", "conv-1")]
        self.assertEqual(names, ["create_payment_intent", "get_payment_intent"])

    def test_a_missing_or_padded_buyer_or_conversation_id_is_rejected(self):
        for bad in ("", "   ", " buyer-1", None, 42):
            with self.subTest(user_id=bad), self.assertRaises(ValueError):
                tools.payment_tools_for(bad, "conv-1")
            with self.subTest(conversation_id=bad), self.assertRaises(ValueError):
                tools.payment_tools_for("buyer-1", bad)
        with self.assertRaises(TypeError):
            tools.payment_tools_for("buyer-1")  # pylint: disable=no-value-for-parameter

    def test_prices_and_the_total_come_from_the_catalog(self):
        create, _ = tools.payment_tools_for("buyer-1", "conv-1")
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
        self.assertNotIn("amountMode", details)  # the service derives UPTO from SETUP and ignores amountMode
        self.assertEqual(kwargs["payment_connector_id"], "stripe-connector")
        self.assertEqual(kwargs["capture_strategy"], "INSTANT")
        self.assertEqual(kwargs["user_id"], "buyer-1")

    def test_a_json_string_cart_is_accepted(self):
        create, _ = tools.payment_tools_for("buyer-1", "conv-1")
        result = json.loads(create('[{"sku": "SKU-MUG", "quantity": 3}]'))
        self.assertEqual(result["paymentIntentId"], "pi-1")
        details = self.manager.create_payment_intent.call_args.kwargs["checkout_details"]
        self.assertEqual(details["totalAmount"]["value"], "37.50")

    def test_setup_sends_the_return_url_and_no_amount_mode(self):
        with mock.patch.object(tools, "CAPTURE_STRATEGY", "SETUP"):
            tools.payment_tools_for("buyer-1", "conv-1")[0]([{"sku": "SKU-TEE", "quantity": 1}])
        kwargs = self.manager.create_payment_intent.call_args.kwargs
        self.assertEqual(kwargs["capture_strategy"], "SETUP")
        self.assertEqual(kwargs["checkout_details"]["returnUrl"], "https://shop.example/return")
        self.assertNotIn("amountMode", kwargs["checkout_details"])

    def test_setup_without_a_return_url_is_refused_before_any_call(self):
        with mock.patch.object(tools, "CAPTURE_STRATEGY", "SETUP"), \
                mock.patch.object(tools, "CHECKOUT_RETURN_URL", None):
            result = json.loads(tools.payment_tools_for("buyer-1", "conv-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
        self.assertIn("CHECKOUT_RETURN_URL", result["error"])
        self.manager.create_payment_intent.assert_not_called()

    def test_a_repeated_create_for_the_same_cart_reuses_the_client_token(self):
        cart = [{"sku": "SKU-TEE", "quantity": 2}]
        create = tools.payment_tools_for("buyer-1", "conv-1")[0]
        create(cart)
        create(cart)
        first, second = (c.kwargs["client_token"] for c in self.manager.create_payment_intent.call_args_list)
        self.assertEqual(first, second)
        self.assertGreaterEqual(len(first), 33)
        create([{"sku": "SKU-TEE", "quantity": 3}])  # a different cart is a different intent
        self.assertNotEqual(self.manager.create_payment_intent.call_args.kwargs["client_token"], first)
        tools.payment_tools_for("buyer-1", "conv-2")[0](cart)  # another conversation is another purchase
        self.assertNotEqual(self.manager.create_payment_intent.call_args.kwargs["client_token"], first)

    def test_a_changed_price_or_setting_gets_a_new_token_not_a_conflict(self):
        cart = [{"sku": "SKU-TEE", "quantity": 1}]
        create = tools.payment_tools_for("buyer-1", "conv-1")[0]
        create(cart)
        first = self.manager.create_payment_intent.call_args.kwargs["client_token"]
        changes = (mock.patch.dict(tools.CATALOG, {"SKU-TEE": {"name": "T-shirt", "price": "21.00"}}),
                   mock.patch.object(tools, "MERCHANT_NAME", "Renamed Shop"),
                   mock.patch.object(tools, "CHECKOUT_RETURN_URL", "https://shop.example/other-return"))
        tokens = {first}
        for change in changes:
            with self.subTest(change=change), change:
                create(cart)
                tokens.add(self.manager.create_payment_intent.call_args.kwargs["client_token"])
        self.assertEqual(len(tokens), 4)

    def test_a_cart_the_buyer_already_paid_for_gets_a_new_intent(self):
        # The replayed create returns the original response, so the tool reads the intent's current state.
        paid = dict(INTENT, status="CAPTURED", buyerApprovalStatus="BUYER_APPROVAL_CONFIRMED")
        fresh = dict(INTENT, paymentIntentId="pi-2")
        self.manager.create_payment_intent.side_effect = [dict(INTENT), dict(fresh)]
        self.manager.get_payment_intent.side_effect = [paid, fresh]
        result = json.loads(tools.payment_tools_for("buyer-1", "conv-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
        self.assertEqual(result["paymentIntentId"], "pi-2")
        self.assertEqual(result["status"], "CREATED")
        first, second = (c.kwargs["client_token"] for c in self.manager.create_payment_intent.call_args_list)
        self.assertNotEqual(first, second)

    def test_creation_stops_after_a_bounded_number_of_attempts(self):
        self.manager.get_payment_intent.return_value = dict(INTENT, status="CAPTURED",
                                                            buyerApprovalStatus="BUYER_APPROVAL_CONFIRMED")
        result = json.loads(tools.payment_tools_for("buyer-1", "conv-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
        self.assertIn("error", result)
        self.assertEqual(self.manager.create_payment_intent.call_count, tools.MAX_CREATE_ATTEMPTS)

    def test_a_conversation_id_keeps_the_token_across_turns(self):
        cart = [{"sku": "SKU-MUG", "quantity": 1}]
        tools.payment_tools_for("buyer-1", conversation_id="conv-42")[0](cart)
        tools.payment_tools_for("buyer-1", conversation_id="conv-42")[0](cart)
        tokens = {c.kwargs["client_token"] for c in self.manager.create_payment_intent.call_args_list}
        self.assertEqual(len(tokens), 1)
        tools.payment_tools_for("buyer-2", conversation_id="conv-42")[0](cart)  # another buyer never shares it
        self.assertNotIn(self.manager.create_payment_intent.call_args.kwargs["client_token"], tokens)

    def test_bad_carts_are_rejected_before_any_call(self):
        create, _ = tools.payment_tools_for("buyer-1", "conv-1")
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
        create, get = tools.payment_tools_for("buyer-1", "conv-1")
        for result in (json.loads(create([{"sku": "SKU-TEE", "quantity": 1}])), json.loads(get("pi-1"))):
            self.assertEqual(set(result), {"paymentIntentId", "status", "buyerApprovalStatus", "captureStrategy",
                                           "checkoutUrl"})
            self.assertEqual(result["checkoutUrl"], "https://shop.example/checkout?paymentIntentId=pi-1")

    def test_the_bound_buyer_survives_a_worker_thread(self):
        _, get = tools.payment_tools_for("buyer-2", "conv-1")
        worker = threading.Thread(target=get, args=("pi-1",))
        worker.start()
        worker.join()
        self.manager.get_payment_intent.assert_called_once_with(payment_intent_id="pi-1", user_id="buyer-2")

    def test_an_sdk_failure_returns_the_code_not_the_message(self):
        error = RuntimeError("service text that might echo payment data")
        error.code, error.request_id = "ValidationException", "req-123"
        self.manager.create_payment_intent.side_effect = error
        result = json.loads(tools.payment_tools_for("buyer-1", "conv-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
        self.assertEqual(result["code"], "ValidationException")
        self.assertIn("req-123", result["error"])
        self.assertNotIn("service text", result["error"])

    def test_missing_configuration_is_reported(self):
        with mock.patch.object(tools, "MERCHANT_NAME", None):
            result = json.loads(tools.payment_tools_for("buyer-1", "conv-1")[0]([{"sku": "SKU-TEE", "quantity": 1}]))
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
