"""Agent-side payment intent tools for AgentCore Payments agentic e-commerce (Amazon Pay, Stripe, PayPal).

Copy this file into your agent project. For each request, call payment_tools_for(<signed-in buyer's
ID>, <conversation ID>) and register the two functions it returns in whatever framework you use
(Strands, LangGraph, OpenAI Agents SDK, etc.):

  create_payment_intent(items)          -> builds the cart from YOUR catalog, creates the intent
  get_payment_intent(payment_intent_id) -> reports status and buyer approval status

The tools return only the payment intent ID, its statuses, and the link to your
own checkout page. They never return an approval URL, partnerIntentData (such as
the Stripe clientSecret), or provider credentials, and they never call
CreateBuyerApprovalUrl, InitiatePaymentIntent, AuthorizePaymentIntent,
CapturePaymentIntent, or CancelPaymentIntent. Those run in your merchant backend
(checkout_backend.py), which the agent never calls. The agent has no cancel tool:
a model decides on its own when to call a tool, so it could cancel a purchase
that the buyer still wants. Run these tools with a role that allows only
CreatePaymentIntent and GetPaymentIntent.

Trusted inputs come from your code, not from the model:
  - prices: lookup_price(sku) reads YOUR catalog; the model picks only SKUs and quantities
  - buyer:  the user ID you pass to payment_tools_for(), from the signed-in buyer's session.
            The tools are bound to it, so they work the same in any thread; there is no default buyer.
  - manager, connector, capture strategy, merchant, return URL: environment variables

A repeated create_payment_intent call with the same request in the same conversation, in this turn
or a later one, returns the same payment intent instead of a second one while the buyer hasn't
approved it yet: the tool sends a client token derived from the conversation, the buyer, and every
request parameter. A changed cart, price, or setting gets a new intent, and so does the same cart
after the buyer approves or pays.

  PAYMENT_MANAGER_ARN        payment manager ARN       (from `agentcore status`)
  PAYMENT_CONNECTOR_ID       Amazon Pay, Stripe, or PayPal connector ID
  PAYMENT_CAPTURE_STRATEGY   INSTANT (default), FUTURE, or SETUP (Stripe only; needs CHECKOUT_RETURN_URL)
  PAYMENT_CURRENCY           USD (default) or EUR
  MERCHANT_NAME              shown to the buyer in the approval widget (required)
  MERCHANT_WEBSITE           optional, shown in the approval widget
  CHECKOUT_RETURN_URL        fixed return page on your site (required for Amazon Pay and SETUP)
  CHECKOUT_PAGE_URL          your checkout page; the tool returns <url>?paymentIntentId=<id>
  AWS_REGION                 region, used only without a manager ARN (the ARN sets it)
"""
import hashlib
import json
import os
import uuid
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from urllib.parse import urlencode

from bedrock_agentcore.payments import PaymentManager


def _arn_region(arn):
    """The Region in an ARN (arn:partition:service:region:account:resource), or None."""
    parts = (arn or "").split(":")
    return parts[3] if len(parts) > 5 and parts[3] else None


PAYMENT_MANAGER_ARN = os.getenv("PAYMENT_MANAGER_ARN")
PAYMENT_CONNECTOR_ID = os.getenv("PAYMENT_CONNECTOR_ID")
CAPTURE_STRATEGY = os.getenv("PAYMENT_CAPTURE_STRATEGY", "INSTANT")
CURRENCY = os.getenv("PAYMENT_CURRENCY", "USD")
MERCHANT_NAME = os.getenv("MERCHANT_NAME")
MERCHANT_WEBSITE = os.getenv("MERCHANT_WEBSITE")
CHECKOUT_RETURN_URL = os.getenv("CHECKOUT_RETURN_URL")
CHECKOUT_PAGE_URL = os.getenv("CHECKOUT_PAGE_URL")
# The manager's ARN carries its Region, so an AWS_REGION set for something else can't send calls elsewhere.
REGION = _arn_region(PAYMENT_MANAGER_ARN) or os.getenv("AWS_REGION", "us-east-1")
MAX_QUANTITY = 99
# A repeated create reuses an earlier intent only while the buyer hasn't started on it.
UNSTARTED_APPROVAL = ("BUYER_APPROVAL_REQUIRED", "BUYER_APPROVAL_IN_PROGRESS")
MAX_CREATE_ATTEMPTS = 5

# Example catalog. Replace lookup_price with a read from your own product catalog.
CATALOG = {
    "SKU-TEE": {"name": "T-shirt", "price": "20.00"},
    "SKU-MUG": {"name": "Mug", "price": "12.50"},
}

_manager = PaymentManager(payment_manager_arn=PAYMENT_MANAGER_ARN, region_name=REGION) if PAYMENT_MANAGER_ARN else None


def lookup_price(sku):
    """Return the unit price of a SKU as a decimal string, or None if the SKU isn't sold."""
    item = CATALOG.get(sku)
    return item["price"] if item else None


def _summary(intent):
    summary = {key: intent.get(key) for key in ("paymentIntentId", "status", "buyerApprovalStatus", "captureStrategy")}
    if CHECKOUT_PAGE_URL and intent.get("paymentIntentId"):
        summary["checkoutUrl"] = f"{CHECKOUT_PAGE_URL}?{urlencode({'paymentIntentId': intent['paymentIntentId']})}"
    return summary


def _error(message, code=None):
    return json.dumps({"error": message, **({"code": code} if code else {})})


def _sdk_error(action, error):
    """An SDK failure for the agent: the error code and request ID only, never the service's message text."""
    code = getattr(error, "code", None) or type(error).__name__
    request_id = getattr(error, "request_id", None)
    return _error(f"Could not {action} ({code})" + (f"; request ID: {request_id}" if request_id else ""), code)


def _create_payment_intent(user_id, items, conversation_id):
    """Create a payment intent for the buyer's cart and return its ID and checkout link.

    items: a list of {"sku": "<catalog SKU>", "quantity": <1-99>}. Prices come from the
    merchant catalog, not from this argument. The buyer approves the merchant and the total,
    with the number of items, in the approval widget on the checkout page before anything is
    charged.
    """
    if not _manager or not PAYMENT_CONNECTOR_ID or not MERCHANT_NAME:
        return _error("Payments are not configured. Set PAYMENT_MANAGER_ARN, PAYMENT_CONNECTOR_ID, and MERCHANT_NAME.")
    if CAPTURE_STRATEGY == "SETUP" and not CHECKOUT_RETURN_URL:
        return _error("A SETUP payment intent needs a return URL. Set CHECKOUT_RETURN_URL.")
    if isinstance(items, str):
        try:
            items = json.loads(items)
        except ValueError:
            return _error("items must be a list of {sku, quantity}")
    if not isinstance(items, list) or not items or len(items) > 100:
        return _error("items must be a list of 1 to 100 {sku, quantity} entries")

    line_items, total = [], Decimal("0")
    for entry in items:
        sku = entry.get("sku") if isinstance(entry, dict) else None
        quantity = entry.get("quantity") if isinstance(entry, dict) else None
        price = lookup_price(sku) if isinstance(sku, str) else None
        if price is None:
            return _error(f"Unknown SKU: {sku!r}")
        if not isinstance(quantity, int) or isinstance(quantity, bool) or not 1 <= quantity <= MAX_QUANTITY:
            return _error(f"quantity for {sku} must be a whole number from 1 to {MAX_QUANTITY}")
        try:
            unit = Decimal(price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        except InvalidOperation:
            return _error(f"The catalog price for {sku} is not a decimal amount")
        line_items.append({"sku": sku, "quantity": quantity, "amount": {"value": str(unit), "currency": CURRENCY}})
        total += unit * quantity

    checkout_details = {
        "merchant": {"name": MERCHANT_NAME, **({"website": MERCHANT_WEBSITE} if MERCHANT_WEBSITE else {})},
        "totalAmount": {"value": str(total), "currency": CURRENCY},
        "lineItems": line_items,
    }
    # For SETUP, the service treats totalAmount as the maximum of all later charges.
    if CHECKOUT_RETURN_URL:
        checkout_details["returnUrl"] = CHECKOUT_RETURN_URL
    # Same conversation + buyer + request -> same token, so a repeated tool call returns the existing intent
    # instead of a second one. Every request parameter is in the token, so a changed price or setting gets a
    # new token rather than a ConflictException. The replayed response is the original one, so read the
    # intent: once the buyer has approved or paid it, a new purchase of the same cart needs a new intent.
    request = json.dumps({"connector": PAYMENT_CONNECTOR_ID, "captureStrategy": CAPTURE_STRATEGY,
                          "checkoutDetails": checkout_details}, sort_keys=True, separators=(",", ":"))
    seed = f"agentcore-create-intent:{conversation_id}:{user_id}:{hashlib.sha256(request.encode()).hexdigest()}"
    try:
        for _ in range(MAX_CREATE_ATTEMPTS):
            intent = _manager.create_payment_intent(
                payment_connector_id=PAYMENT_CONNECTOR_ID,
                capture_strategy=CAPTURE_STRATEGY,
                checkout_details=checkout_details,
                user_id=user_id,
                client_token=str(uuid.uuid5(uuid.NAMESPACE_URL, seed)),
            )
            current = _manager.get_payment_intent(payment_intent_id=intent["paymentIntentId"], user_id=user_id)
            if current.get("status") == "CREATED" and current.get("buyerApprovalStatus") in UNSTARTED_APPROVAL:
                return json.dumps(_summary(current))
            seed = f"{seed}:{intent['paymentIntentId']}"
    except Exception as e:  # noqa: BLE001 - surface the failure to the agent without payment data
        return _sdk_error("create the payment intent", e)
    # Every intent in this conversation's token chain for this cart is already approved, paid, or closed.
    return _error("This cart already has several approved or closed payment intents in this conversation. "
                  "To buy it again, start a new conversation.")


def _get_payment_intent(user_id, payment_intent_id):
    """Report the status and buyer approval status of one of this buyer's payment intents."""
    if not _manager:
        return _error("Payments are not configured. Set PAYMENT_MANAGER_ARN.")
    try:
        intent = _manager.get_payment_intent(payment_intent_id=payment_intent_id, user_id=user_id)
    except Exception as e:  # noqa: BLE001
        return _sdk_error("read the payment intent", e)
    return json.dumps(_summary(intent))


def payment_tools_for(user_id, conversation_id):
    """Return the two payment intent tools, bound to one signed-in buyer in one conversation. Call it per request.

    user_id must come from your authenticated session, never from model output. AgentCore
    Payments rejects a get call for an intent that another user ID created. conversation_id is
    your stable ID for the conversation (for example, the AgentCore Runtime session ID), so a
    repeated create in a later turn returns the same intent.
    """
    for name, value in (("user ID", user_id), ("conversation ID", conversation_id)):
        if not isinstance(value, str) or not value.strip() or value != value.strip():
            raise ValueError(f"payment_tools_for() needs the signed-in buyer's {name}")

    # The agent framework calls these two functions when the model chooses a tool; register them as the
    # agentic-commerce reference's Step 6 shows. Nothing in this file or the merchant backend calls them.
    def create_payment_intent(items: list) -> str:
        """Create a payment intent for the buyer's cart and return its ID and checkout link.

        items: a list of {"sku": "<catalog SKU>", "quantity": <1-99>}. Prices come from the
        merchant catalog, not from this argument. The buyer approves the merchant and the total,
        with the number of items, in the approval widget on the checkout page before anything is
        charged.
        """
        return _create_payment_intent(user_id, items, conversation_id)

    def get_payment_intent(payment_intent_id: str) -> str:
        """Report the status and buyer approval status of one of this buyer's payment intents."""
        return _get_payment_intent(user_id, payment_intent_id)

    return [create_payment_intent, get_payment_intent]
