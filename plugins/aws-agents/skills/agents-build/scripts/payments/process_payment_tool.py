"""Framework-agnostic payment tool for AgentCore Payments (x402, MPP, and AWS Billing).

Copy this file into your agent project and register `x402_fetch` as a tool in
whatever framework you use (Strands, LangGraph, OpenAI Agents SDK, etc.). The
core logic is pure Python with no framework dependency.

Flow (stablecoin wallet):
  request -> detect 402 -> PaymentManager.generate_payment_header (the SDK
  validates the 402, selects the network, processes the payment, and builds the
  version-aware v1/v2 proof header) -> retry with a fresh client.

Flow (AWS Billing, when PAYMENT_INSTRUMENT_ID is aws.agentcorepayments.awsbilling.v1):
  request -> detect 402 -> pick the `accepts` entry whose network is `aws:base`
  (unchanged, including the seller-signed extra.quoteToken) -> ProcessPayment with
  paymentType AWS_BILLING_X402 -> build the x402 v2 PAYMENT-SIGNATURE header
  {"x402Version": 2, "resource", "accepted", "payload": {"paymentToken"}} -> retry
  with a fresh client. The charge appears on the AWS bill of the account that
  owns the payment manager. The payment token is valid for 5 minutes and is a
  credential: it is never logged or returned to the agent.

Transient settlement: the SDK builds a valid header, but the merchant's
on-chain settlement is occasionally transient and the paid retry still returns
402. The SDK does not make the merchant HTTP call (it only builds the header),
so it cannot retry that — this tool re-runs the settle+replay flow up to
X402_MAX_PAYMENT_ATTEMPTS times before giving up. A single idempotency token
(client_token) is reused across all attempts of one fetch, so ProcessPayment is
idempotent: every retry replays the SAME on-chain authorization/nonce. That
recovers a not-yet-settled transient failure, and if the merchant actually did
settle but still returned 402, the replay simply reverts on-chain (nonce already
used) rather than charging the user a second time.

Control-plane resources (payment manager/connector) are created by the AgentCore
CLI; the per-user instrument/session are created by setup_payment_user.py. This
tool only consumes them, via these environment variables:

  PAYMENT_MANAGER_ARN        payment manager ARN      (from agentcore status --json)
  PAYMENT_INSTRUMENT_ID      per-user wallet ID, or aws.agentcorepayments.awsbilling.v1
                             for AWS Billing           (from setup_payment_user.py)
  PAYMENT_SESSION_ID         per-conversation session (from setup_payment_user.py)
  PAYMENT_USER_ID            end-user identity        (required)
  AWS_REGION                 region, used only without a manager ARN (the ARN sets it)
  X402_MAX_PAYMENT_ATTEMPTS  transient-402 retry cap  (default 5; wallet payments only)
"""
import base64
import ipaddress
import json
import os
import socket
import uuid
from typing import NamedTuple
from urllib.parse import urlsplit

import httpx
from bedrock_agentcore.payments import PaymentManager


def _arn_region(arn):
    """The Region in an ARN (arn:partition:service:region:account:resource), or None."""
    parts = (arn or "").split(":")
    return parts[3] if len(parts) > 5 and parts[3] else None


PAYMENT_MANAGER_ARN = os.getenv("PAYMENT_MANAGER_ARN")
PAYMENT_INSTRUMENT_ID = os.getenv("PAYMENT_INSTRUMENT_ID")
PAYMENT_SESSION_ID = os.getenv("PAYMENT_SESSION_ID")
PAYMENT_USER_ID = os.environ.get("PAYMENT_USER_ID")  # required — no insecure default
# The manager's ARN carries its Region, so an AWS_REGION set for something else can't send calls elsewhere.
REGION = _arn_region(PAYMENT_MANAGER_ARN) or os.getenv("AWS_REGION", "us-west-2")
# Transient on-chain settlement can leave the paid retry at 402 even though the
# header was valid; re-settle (fresh header + idempotency token) up to this many times.
MAX_PAYMENT_ATTEMPTS = int(os.getenv("X402_MAX_PAYMENT_ATTEMPTS", "5"))

# AWS Billing: the service-managed instrument ID and the x402 network of AWS Marketplace quotes.
AWS_BILLING_INSTRUMENT_ID = "aws.agentcorepayments.awsbilling.v1"
AWS_BILLING_NETWORK = "aws:base"

# AgentCore Payments data-plane client (SDK). Created when configured.
_manager = PaymentManager(payment_manager_arn=PAYMENT_MANAGER_ARN, region_name=REGION) if PAYMENT_MANAGER_ARN else None


class _PinnedTarget(NamedTuple):
    """An HTTPS request target whose IP address was resolved and vetted once, then reused."""

    url: str           # https://<vetted-ip>:<port><path>?<query> — no second DNS lookup
    host_header: str   # the original hostname (plus a non-default port) for the Host header
    sni_hostname: str  # the original hostname for TLS SNI and certificate verification


def _is_public_ip(ip):
    """True only for globally routable unicast addresses, including the IPv4 inside mapped/6to4/Teredo IPv6."""
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = [a for a in (ip.ipv4_mapped, ip.sixtofour, ip.teredo and ip.teredo[1]) if a is not None]
        if embedded and not all(_is_public_ip(a) for a in embedded):
            return False
        if ip.ipv4_mapped is not None:
            return True
    return ip.is_global and not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    )


def _pin_url(url):
    """Resolve and vet the URL's host once, and return (target, error).

    The returned target connects to the vetted IP address itself, so the request goes
    to the address that was checked, whatever a later lookup of the hostname returns.
    Every address the name resolves to must be public.
    """
    parsed = urlsplit(url)  # urlsplit keeps ;params in .path; urlparse would drop them
    if parsed.scheme != "https":
        return None, "Only HTTPS URLs are supported for payment requests"
    if not parsed.hostname or parsed.username is not None or parsed.password is not None:
        return None, "The URL must have a hostname and no user information"
    try:
        port = parsed.port or 443
        hostname = parsed.hostname.encode("idna").decode("ascii")
    except (ValueError, UnicodeError):
        return None, "Invalid URL host or port"
    try:
        addresses = [ipaddress.ip_address(hostname)]
    except ValueError:
        try:
            infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP)
        except (socket.gaierror, UnicodeError):
            return None, "Cannot resolve hostname"
        addresses = [ipaddress.ip_address(info[4][0].split("%", 1)[0]) for info in infos]
    if not addresses or not all(_is_public_ip(ip) for ip in addresses):
        return None, "Cannot fetch private/internal network addresses"
    ip = addresses[0]
    netloc = f"[{ip}]:{port}" if ip.version == 6 else f"{ip}:{port}"
    path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    host = f"[{hostname}]" if ":" in hostname else hostname  # an IPv6 literal needs brackets in Host
    host_header = host if port == 443 else f"{host}:{port}"
    return _PinnedTarget(f"https://{netloc}{path}", host_header, hostname), None


def _encode_body(method, json_body):
    """Return (body bytes or None, error). The model may pass the JSON body as an object or a JSON string."""
    if json_body is None:
        return None, None
    if method.upper() in ("GET", "HEAD", "DELETE"):
        return None, f"A JSON body needs method POST, PUT, or PATCH, not {method}"
    if isinstance(json_body, str):
        try:
            json_body = json.loads(json_body)
        except ValueError:
            return None, "json_body must be a JSON object, array, or string of JSON"
    return json.dumps(json_body, separators=(",", ":")).encode(), None


def _send(target, method, headers=None, body=None):
    """Send one request to the pinned IP, with the hostname in Host and TLS SNI. Certificates are verified
    against the hostname, redirects are never followed, and each call uses a FRESH client (no cookies).
    A JSON body, if any, is sent as is with every request, including the paid retry."""
    headers = {**(headers or {}), "Host": target.host_header}
    if body is not None:
        headers["Content-Type"] = "application/json"
    with httpx.Client(verify=True, follow_redirects=False) as client:
        return client.request(
            method,
            target.url,
            headers=headers,
            content=body,
            extensions={"sni_hostname": target.sni_hostname},
            timeout=30,
        )


def _settle_and_retry(target, method, response, client_token, body=None):
    """Build the payment header from a 402 response via the SDK, then replay the request.

    The SDK's generate_payment_header does the whole settle workflow (validate the
    402, pick the network, ProcessPayment, build the v1 `X-PAYMENT` / v2
    `PAYMENT-SIGNATURE` proof) and returns {header_name: header_value}. We pass a
    STABLE client_token (the same one for every attempt of a single fetch) so
    ProcessPayment is idempotent — each retry replays the same authorization/nonce
    and can never double-charge.
    Returns the retry httpx.Response. Raises on a header-generation failure.
    """
    payment_header = _manager.generate_payment_header(
        payment_instrument_id=PAYMENT_INSTRUMENT_ID,
        payment_session_id=PAYMENT_SESSION_ID,
        user_id=PAYMENT_USER_ID,
        client_token=client_token,
        payment_required_request={
            "statusCode": response.status_code,
            "headers": dict(response.headers),
            "body": response.text,
        },
    )
    # Retry the same pinned address with a FRESH client, so cookies from the 402 don't contaminate it.
    return _send(target, method, payment_header, body)


def _payment_required(response):
    """Return the x402 PaymentRequired object from a 402: PAYMENT-REQUIRED header (base64 JSON) or JSON body."""
    header = response.headers.get("payment-required")
    if header:
        return json.loads(base64.b64decode(header))
    return response.json()


def _pay_with_aws_billing(response, client_token):
    """Pay an AWS Marketplace seller's x402 quote with AWS Billing and build the paid-request header.

    Forwards the seller's `aws:base` accepts entry unchanged (any change to
    extra.quoteToken invalidates its signature), gets a payment token from
    ProcessPayment, and wraps it in the x402 v2 PAYMENT-SIGNATURE header value.
    Returns the PAYMENT-SIGNATURE header value. Raises on a payment failure; nothing is sent to the seller here.
    """
    payment_required = _payment_required(response)
    if str(payment_required.get("x402Version")) != "2":
        # AWS Billing quotes are paid with an x402 v2 PAYMENT-SIGNATURE header; refuse before paying anything else.
        raise ValueError(f"AWS Billing needs an x402 version 2 quote, got x402Version {payment_required.get('x402Version')!r}")
    accepted = next(
        (entry for entry in payment_required.get("accepts", []) if entry.get("network") == AWS_BILLING_NETWORK),
        None,
    )
    if accepted is None:
        raise ValueError("The 402 response offers no AWS Billing (aws:base) payment option")

    result = _manager.process_payment(
        payment_session_id=PAYMENT_SESSION_ID,
        payment_instrument_id=AWS_BILLING_INSTRUMENT_ID,
        payment_type="AWS_BILLING_X402",
        payment_input={
            "awsBillingX402": {
                "version": "2",
                "payload": accepted,
            }
        },
        user_id=PAYMENT_USER_ID,
        client_token=client_token,
    )
    payment_token = result["paymentOutput"]["awsBillingX402"]["paymentToken"]
    proof = {
        "x402Version": 2,
        "resource": payment_required.get("resource"),
        "accepted": accepted,
        "payload": {"paymentToken": payment_token},
    }
    return base64.b64encode(json.dumps(proof, separators=(",", ":")).encode()).decode()


DO_NOT_PAY_AGAIN = "Do not pay again for this resource; ask the user before retrying."


def _paid_outcome(retry_response, **fields):
    """The result of a paid retry. A payment was processed, so any non-2xx answer warns against paying again."""
    result = {
        "status_code": retry_response.status_code,
        "body": retry_response.text,
        "payment_made": 200 <= retry_response.status_code < 300,
        **fields,
    }
    if not result["payment_made"]:
        result["payment_processed"] = True  # the budget was spent even though the merchant didn't deliver
        result["error"] = (f"A payment was processed, but the merchant answered HTTP {retry_response.status_code}. "
                           + DO_NOT_PAY_AGAIN)
    return result


def _aws_billing_fetch(target, method, response, body=None):
    """Settle a 402 with AWS Billing. One attempt: a fresh 402 carries a new quote, which needs a new payment."""
    try:
        header_value = _pay_with_aws_billing(response, str(uuid.uuid4()))
    except Exception as e:  # noqa: BLE001 - surface any payment failure (incl. typed SDK errors) to the agent
        return json.dumps({"status_code": 402, "error": f"AWS Billing payment failed: {e}"})
    # ProcessPayment succeeded, so the session budget is spent. A failure from here on is a delivery
    # failure, not a payment failure: tell the agent not to pay again for this resource.
    try:
        # Retry the same pinned address within the token's 5-minute lifetime, with a FRESH client.
        retry_response = _send(target, method, {"PAYMENT-SIGNATURE": header_value}, body)
    except httpx.HTTPError as e:
        return json.dumps({
            "error": f"Paid with AWS Billing, but the paid request failed ({type(e).__name__}). " + DO_NOT_PAY_AGAIN,
            "payment_made": True,
            "payment_method": "AWS_BILLING_X402",
        })
    return json.dumps(_paid_outcome(retry_response, payment_method="AWS_BILLING_X402"))


def x402_fetch(url, method="GET", json_body=None):
    """Fetch a URL, automatically settling any x402 402 Payment Required response.

    url: the HTTPS URL to call, with any query parameters.
    method: the HTTP method, GET by default. Use POST (or PUT or PATCH) to send json_body.
    json_body: optional JSON request body, as an object, for endpoints that take one. The same body
      is sent with the first request and with the paid retry.

    Returns a JSON string with status_code, body, and (on payment) payment_made. After a processed payment
    that didn't deliver, payment_processed is true and error says not to pay again without asking the user.
    """
    # Resolve and vet the host ONCE; every request below goes to that same vetted IP address.
    target, url_error = _pin_url(url)
    if url_error:
        return json.dumps({"error": url_error})
    if not PAYMENT_USER_ID:
        return json.dumps({"error": "PAYMENT_USER_ID environment variable is required"})
    body, body_error = _encode_body(method, json_body)
    if body_error:
        return json.dumps({"error": body_error})

    response = _send(target, method, body=body)
    if response.status_code != 402:
        return json.dumps({"status_code": response.status_code, "body": response.text})

    if not _manager:
        return json.dumps({
            "status_code": 402,
            "error": "No payment configuration. Set PAYMENT_MANAGER_ARN.",
            "body": response.text,
        })

    if PAYMENT_INSTRUMENT_ID == AWS_BILLING_INSTRUMENT_ID:
        return _aws_billing_fetch(target, method, response, body)

    # One idempotency token for the whole fetch: every retry replays the SAME
    # authorization/nonce, so a transient 402 can be re-settled without ever double-charging.
    client_token = str(uuid.uuid4())
    for attempt in range(1, MAX_PAYMENT_ATTEMPTS + 1):
        try:
            retry_response = _settle_and_retry(target, method, response, client_token, body)
        except httpx.HTTPError as e:
            # Only the paid replay sends HTTP: the proof was generated, so the merchant may have settled it.
            return json.dumps({
                "error": f"Paid, but the paid request failed ({type(e).__name__}). " + DO_NOT_PAY_AGAIN,
                "payment_made": True,
                "payment_attempts": attempt,
            })
        except Exception as e:  # noqa: BLE001 - surface any payment failure (incl. typed SDK errors) to the agent
            return json.dumps({"status_code": 402, "error": f"Payment header generation failed: {e}"})

        if retry_response.status_code != 402:
            # Success (2xx) or a non-transient error — return it; payment_made reflects the actual status.
            return json.dumps(_paid_outcome(retry_response, payment_attempts=attempt))

        # Transient post-payment 402 — retry with the same idempotency token (same
        # authorization/nonce), giving settlement another chance without double-charging.
        response = retry_response

    return json.dumps({
        "status_code": 402,
        "error": f"Paid and retried {MAX_PAYMENT_ATTEMPTS} times but the merchant still returned 402 "
                 "(transient on-chain settlement). A payment may have settled. " + DO_NOT_PAY_AGAIN,
        "body": response.text,
        "payment_processed": True,  # settlement is unknown, so don't claim the payment was or wasn't made
        "payment_attempts": MAX_PAYMENT_ATTEMPTS,
    })
