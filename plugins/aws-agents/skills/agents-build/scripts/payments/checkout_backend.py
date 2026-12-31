"""Merchant checkout backend for AgentCore Payments agentic e-commerce, plus a local sandbox server.

The backend runs the operations that get buyer approval and move money. Your agent
never calls it: the agent's tools create the payment intent (payment_intent_tools.py)
and hand the buyer off to your checkout page with the payment intent ID. The page
then calls this backend.

  create_approval_url  CreateBuyerApprovalUrl  -> URL goes only to the checkout page
  start_checkout       GetPaymentIntent (approval confirmed?) -> InitiatePaymentIntent
  authorize            AuthorizePaymentIntent (Amazon Pay: pass amazonCheckoutSessionId)
  capture              CapturePaymentIntent (FUTURE, or later charges for SETUP; one client token per capture)
  cancel / status      CancelPaymentIntent / GetPaymentIntent

Run these with a role that allows CreateBuyerApprovalUrl, InitiatePaymentIntent,
AuthorizePaymentIntent, CapturePaymentIntent, CancelPaymentIntent, and GetPaymentIntent. In production,
take the user ID from the signed-in buyer's session, check that the payment intent
belongs to that buyer, and put the routes behind your site's own authentication.

Sandbox server (local testing only):

  python checkout_backend.py --serve [--port 8765]

It binds to 127.0.0.1 only and serves checkout.html (next to this file), the Buyer
Approval SDK from node_modules (next to this file, or in the current directory), and JSON
routes for the page. It refuses to start for a LIVE payment service provider; that check
calls the control-plane GetPaymentConnector and GetPaymentCredentialProvider, so the
identity that runs --serve needs those two permissions too. To open it from another machine, use an SSH
local port forward (ssh -L 8765:127.0.0.1:8765 <host>) and browse to
http://localhost:8765 in your own browser. The approval widget doesn't start in
automation-controlled browsers.

  PAYMENT_MANAGER_ARN                 payment manager ARN (required)
  PAYMENT_CONNECTOR_ID                connector the intents use (required for --serve, for the sandbox check)
  PAYMENT_TEST_USER_ID                sandbox buyer ID (--serve only; production uses the signed-in buyer)
  AWS_REGION                          region, used only without a manager ARN (the ARN sets it)
  CHECKOUT_STRIPE_PUBLISHABLE_KEY     pk_test_ key, if the Stripe credential provider has none
  CHECKOUT_PAYPAL_CLIENT_ID           sandbox REST app client ID, for the PayPal JavaScript SDK
  CHECKOUT_AMAZON_PAY_REGION          NA or EU, only for a credential provider without a region (it must match)
"""
import argparse
import json
import os
import sys
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

import boto3
from bedrock_agentcore.payments import PaymentManager


def _arn_region(arn):
    """The Region in an ARN (arn:partition:service:region:account:resource), or None."""
    parts = (arn or "").split(":")
    return parts[3] if len(parts) > 5 and parts[3] else None


PAYMENT_MANAGER_ARN = os.getenv("PAYMENT_MANAGER_ARN")
PAYMENT_CONNECTOR_ID = os.getenv("PAYMENT_CONNECTOR_ID")
# The manager's ARN carries its Region, so an AWS_REGION set for something else can't send calls elsewhere.
REGION = _arn_region(PAYMENT_MANAGER_ARN) or os.getenv("AWS_REGION", "us-east-1")
HERE = Path(__file__).resolve().parent
SDK_RELATIVE_PATH = Path("node_modules/@aws/buyer-approval-sdk-agentcore-payments/dist/index.js")


def _sdk_path():
    """The Buyer Approval SDK installed next to this file, else in the current directory, else None."""
    return next((p for p in (HERE / SDK_RELATIVE_PATH, SDK_RELATIVE_PATH) if p.exists()), None)

_manager = PaymentManager(payment_manager_arn=PAYMENT_MANAGER_ARN, region_name=REGION) if PAYMENT_MANAGER_ARN else None


class CheckoutError(Exception):
    """A checkout step that the page can show to the buyer."""


def _token(*parts):
    """A deterministic idempotency token for one logical operation, so a retry of it is never repeated."""
    return str(uuid.uuid5(uuid.NAMESPACE_URL, "agentcore-checkout:" + ":".join(str(p) for p in parts)))


def _provider(partner_intent_data):
    """Name the payment service provider from the partnerIntentData keys."""
    if "buttonPayload" in partner_intent_data:
        return "amazonpay"
    if "orderId" in partner_intent_data:
        return "paypal"
    if "clientSecret" in partner_intent_data or "setupCheckoutUrl" in partner_intent_data:
        return "stripe"
    return "unknown"


def status(payment_intent_id, user_id):
    intent = _manager.get_payment_intent(payment_intent_id=payment_intent_id, user_id=user_id)
    return {
        "paymentIntentId": intent["paymentIntentId"],
        "status": intent.get("status"),
        "buyerApprovalStatus": intent.get("buyerApprovalStatus"),
        "captureStrategy": intent.get("captureStrategy"),
        "currency": intent.get("checkoutDetails", {}).get("totalAmount", {}).get("currency"),
        "captures": [{"status": c.get("status")} for c in intent.get("captures", [])],
    }


SANDBOX_ROUTES = ("/api/status", "/api/approval-url", "/api/start", "/api/authorize", "/api/capture", "/api/cancel")


def _assert_sandbox_intent(payment_intent_id, user_id):
    """Sandbox server only: act only on intents of the connector that _assert_sandbox() checked is not LIVE."""
    intent = _manager.get_payment_intent(payment_intent_id=payment_intent_id, user_id=user_id)
    if intent.get("paymentConnectorId") != PAYMENT_CONNECTOR_ID:
        raise CheckoutError("This sandbox server handles only payment intents of its PAYMENT_CONNECTOR_ID.")


def create_approval_url(payment_intent_id, user_id, parent_origin):
    """Return the approval URL for the checkout page. Never log it or send it to the agent."""
    approval = _manager.create_buyer_approval_url(
        payment_intent_id=payment_intent_id, parent_origin=parent_origin, user_id=user_id
    )
    return {"buyerApprovalUrl": approval["buyerApprovalUrl"], "expiresAt": str(approval["expiresAt"])}


def start_checkout(payment_intent_id, user_id):
    """Confirm the approval on the server, then start the payment service provider checkout."""
    current = status(payment_intent_id, user_id)
    if current["buyerApprovalStatus"] != "BUYER_APPROVAL_CONFIRMED":
        raise CheckoutError(f"Buyer approval is {current['buyerApprovalStatus']}, not confirmed.")
    # One initiate per intent: a retry returns the stored result, even after the approval expires.
    initiated = _manager.initiate_payment_intent(
        payment_intent_id=payment_intent_id, user_id=user_id, client_token=_token("initiate", payment_intent_id)
    )
    data = initiated["partnerIntentData"]
    return {
        "provider": _provider(data),
        "partnerIntentData": data,
        "captureStrategy": current["captureStrategy"],
        "currency": current["currency"],
    }


def authorize(payment_intent_id, user_id, partner_callback_result=None, client_token=None):
    """Authorize after the page receives the provider's confirmation. Amazon Pay needs amazonCheckoutSessionId.

    Pass the same client_token to retry a call that timed out. Each new call gets a new token, so a
    later call can authorize after an earlier one failed (for example, before the buyer finished
    checkout) or refresh a CAPTURE_PENDING capture. AgentCore Payments completes a checkout only once.
    """
    result = _manager.authorize_payment_intent(
        payment_intent_id=payment_intent_id,
        partner_callback_result=partner_callback_result,
        user_id=user_id,
        client_token=client_token or str(uuid.uuid4()),
    )
    intent, capture = result["paymentIntent"], result.get("capture") or {}
    return {"status": intent["status"], "captureStatus": capture.get("status")}


def capture(payment_intent_id, user_id, *, client_token, capture_amount=None):
    """Capture after you fulfill the order (FUTURE), or charge a saved payment method (SETUP).

    client_token names one logical capture, such as one shipment: persist it and reuse it to retry
    that capture. A new token requests a new capture. Omit capture_amount to capture the remainder.
    """
    result = _manager.capture_payment_intent(
        payment_intent_id=payment_intent_id,
        client_token=client_token,
        capture_amount=capture_amount,
        user_id=user_id,
    )
    return {"status": result["paymentIntent"]["status"], "captureStatus": (result.get("capture") or {}).get("status")}


def cancel(payment_intent_id, user_id):
    intent = _manager.cancel_payment_intent(payment_intent_id=payment_intent_id, user_id=user_id)
    return {"status": intent["status"]}


def _assert_sandbox():
    """Refuse to serve a LIVE provider. Reads the connector's payment credential provider (no secret values).

    Returns the Amazon Pay merchant region (NA or EU) for an Amazon Pay connector, else None.
    """
    manager_id = PAYMENT_MANAGER_ARN.rsplit("/", 1)[-1]
    control = boto3.client("bedrock-agentcore-control", region_name=REGION)
    connector = control.get_payment_connector(paymentManagerId=manager_id, paymentConnectorId=PAYMENT_CONNECTOR_ID)
    config = (connector.get("credentialProviderConfigurations") or [{}])[0]
    reference = next(iter(config.values()), {}) if config else {}
    arn = reference.get("credentialProviderArn")
    if not arn:
        sys.exit(f"Connector {PAYMENT_CONNECTOR_ID} has no payment service provider credentials.")
    provider = control.get_payment_credential_provider(name=arn.rsplit("/", 1)[-1])
    output = provider["providerConfigurationOutput"]
    paypal, amazonpay, stripe = (output.get(k) for k in ("payPalConfiguration", "amazonPayConfiguration",
                                                         "stripeConfiguration"))
    if paypal or amazonpay:
        environment = (paypal or amazonpay).get("environment")
        if environment != "SANDBOX":
            sys.exit(f"Refusing to serve: the credential provider environment is {environment}, not SANDBOX.")
        return (amazonpay or {}).get("amazonPayRegion")
    elif stripe:
        # The restricted key is never returned, so check the mode of every publishable key in play.
        keys = [k for k in (stripe.get("publishableKey"), os.getenv("CHECKOUT_STRIPE_PUBLISHABLE_KEY")) if k]
        if not keys or not all(k.startswith("pk_test_") for k in keys):
            sys.exit("Refusing to serve: the Stripe publishable key must be a pk_test_ key (stored on the "
                     "credential or in CHECKOUT_STRIPE_PUBLISHABLE_KEY), and the restricted key an rk_test_ key.")
    else:
        sys.exit("Refusing to serve: the connector isn't an Amazon Pay, Stripe, or PayPal connector.")


def _amazon_pay_script_region(credential_region, override):
    """The Amazon Pay script region (NA or EU). The credential provider's region wins: a different script
    region breaks the signed button payload in the browser, so a conflicting override stops the server."""
    if credential_region and override and override != credential_region:
        sys.exit(f"CHECKOUT_AMAZON_PAY_REGION={override} doesn't match the credential provider's Amazon Pay "
                 f"region, {credential_region}. Unset it.")
    return credential_region or override or "NA"


def serve(port):
    if not _manager or not PAYMENT_CONNECTOR_ID or not os.getenv("PAYMENT_TEST_USER_ID"):
        sys.exit("Set PAYMENT_MANAGER_ARN, PAYMENT_CONNECTOR_ID, and PAYMENT_TEST_USER_ID before --serve.")
    amazon_pay_region = _assert_sandbox()
    user_id = os.environ["PAYMENT_TEST_USER_ID"]
    allowed_hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    allowed_origins = {f"http://{host}" for host in allowed_hosts}
    page_config = {
        "stripePublishableKey": os.getenv("CHECKOUT_STRIPE_PUBLISHABLE_KEY"),
        "paypalClientId": os.getenv("CHECKOUT_PAYPAL_CLIENT_ID"),
        "amazonPayRegion": _amazon_pay_script_region(amazon_pay_region, os.getenv("CHECKOUT_AMAZON_PAY_REGION")),
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            # Log the method and path only: query strings can carry amazonCheckoutSessionId.
            sys.stderr.write(f"{self.command} {urlsplit(self.path).path}\n")

        def _send(self, code, body, content_type="application/json"):
            payload = body if isinstance(body, bytes) else json.dumps(body, default=str).encode()
            self.send_response(code)
            self.send_header("Content-Type", content_type)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(payload)

        def _host_ok(self):
            # Rejects DNS-rebinding requests that reach the socket under another host name.
            return self.headers.get("Host") in allowed_hosts

        def do_GET(self):
            if not self._host_ok():
                return self._send(403, {"error": "forbidden"})
            path = urlsplit(self.path).path
            if path == "/":
                return self._send(200, (HERE / "checkout.html").read_bytes(), "text/html; charset=utf-8")
            if path == "/buyer-approval-sdk.js":
                sdk = _sdk_path()
                if sdk is None:
                    return self._send(404, {"error": "Run npm install @aws/buyer-approval-sdk-agentcore-payments"})
                return self._send(200, sdk.read_bytes(), "text/javascript; charset=utf-8")
            if path == "/config":
                return self._send(200, page_config)
            return self._send(404, {"error": "not found"})

        def do_POST(self):
            origin = self.headers.get("Origin")
            # Same-origin JSON only: blocks other sites in the browser from driving checkout.
            if not self._host_ok() or origin not in allowed_origins:
                return self._send(403, {"error": "forbidden"})
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":
                return self._send(415, {"error": "JSON required"})
            try:
                body = json.loads(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), 65536)) or b"{}")
                intent_id = body["paymentIntentId"]
                path = urlsplit(self.path).path
                if path not in SANDBOX_ROUTES:
                    return self._send(404, {"error": "not found"})
                _assert_sandbox_intent(intent_id, user_id)  # a LIVE connector's intent is never driven from here
                if path == "/api/status":
                    result = status(intent_id, user_id)
                elif path == "/api/approval-url":
                    result = create_approval_url(intent_id, user_id, origin)
                elif path == "/api/start":
                    result = start_checkout(intent_id, user_id)
                elif path == "/api/authorize":
                    result = authorize(intent_id, user_id, body.get("amazonCheckoutSessionId"))
                elif path == "/api/capture":
                    # Sandbox: one capture of the remaining FUTURE hold. SETUP charges run from your backend only.
                    if status(intent_id, user_id)["status"] != "AUTHORIZED":
                        raise CheckoutError("Only an AUTHORIZED (FUTURE) payment intent can be captured from this page.")
                    result = capture(intent_id, user_id, client_token=_token("sandbox-capture", intent_id))
                elif path == "/api/cancel":
                    result = cancel(intent_id, user_id)
                else:
                    return self._send(404, {"error": "not found"})
            except CheckoutError as e:
                return self._send(409, {"error": str(e)})
            except Exception as e:  # noqa: BLE001 - the SDK's PaymentError messages carry no payment data
                return self._send(400, {"error": str(e)})
            return self._send(200, result)

    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Sandbox checkout on http://localhost:{port}/?paymentIntentId=<id> (bound to 127.0.0.1)")
    server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="AgentCore Payments merchant checkout backend")
    parser.add_argument("--serve", action="store_true", help="run the local sandbox checkout server")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    if not args.serve:
        parser.error("import this module from your backend, or pass --serve for the local sandbox")
    serve(args.port)
