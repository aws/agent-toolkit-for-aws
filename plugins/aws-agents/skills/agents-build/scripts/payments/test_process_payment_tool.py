"""Offline tests for process_payment_tool.py's URL vetting and IP pinning (no network, no AWS).

Run: python -m unittest test_process_payment_tool   (needs httpx; the AgentCore SDK is stubbed)
"""
import base64
import importlib
import json
import os
import socket
import sys
import types
import unittest
from unittest import mock

import httpx

# Stub the SDK so the tests run without it; the tests replace _manager where they need it.
_sdk = types.ModuleType("bedrock_agentcore.payments")
_sdk.PaymentManager = lambda **kwargs: None
sys.modules.setdefault("bedrock_agentcore", types.ModuleType("bedrock_agentcore"))
sys.modules.setdefault("bedrock_agentcore.payments", _sdk)
os.environ["PAYMENT_USER_ID"] = "user-1"  # override a shell value: the assertions expect user-1
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import process_payment_tool as tool  # noqa: E402

PUBLIC_IP = "93.184.216.34"
_REAL_CLIENT = httpx.Client  # tool.httpx is this module, so keep the real class before patching


def _addrinfo(*ips):
    return [
        (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, socket.IPPROTO_TCP, "", (ip, 443))
        for ip in ips
    ]


class _Recorder:
    """Stands in for httpx.Client: records the client options and each request, answers from a handler."""

    def __init__(self, handler):
        self.handler, self.requests, self.client_kwargs = handler, [], []

    def __call__(self, **kwargs):
        self.client_kwargs.append(kwargs)
        recorder = self

        def record(request):
            recorder.requests.append(request)
            return recorder.handler(request)

        return _REAL_CLIENT(transport=httpx.MockTransport(record), follow_redirects=kwargs.get("follow_redirects"))


class PinningTest(unittest.TestCase):
    def setUp(self):
        tool._manager = None
        tool.PAYMENT_INSTRUMENT_ID = "payment-instrument-test"

    def _fetch(self, url, resolver, handler):
        recorder = _Recorder(handler)
        with mock.patch.object(tool.socket, "getaddrinfo", side_effect=resolver) as gai, \
                mock.patch.object(tool.httpx, "Client", recorder):
            result = json.loads(tool.x402_fetch(url))
        return result, recorder, gai

    def test_a_later_lookup_does_not_change_the_target(self):
        answers = iter([_addrinfo(PUBLIC_IP)])

        def resolver(*args, **kwargs):  # public at check time, internal on any later lookup
            return next(answers, _addrinfo("127.0.0.1"))

        result, recorder, gai = self._fetch("https://merchant.example/data?q=1", resolver,
                                            lambda r: httpx.Response(200, text="ok"))
        self.assertEqual(result, {"status_code": 200, "body": "ok"})
        self.assertEqual(gai.call_count, 1)
        request = recorder.requests[0]
        self.assertEqual(request.url.host, PUBLIC_IP)
        self.assertEqual(request.url.path, "/data")
        self.assertEqual(request.url.query, b"q=1")
        self.assertEqual(request.headers["host"], "merchant.example")
        self.assertEqual(request.extensions["sni_hostname"], "merchant.example")
        self.assertEqual(recorder.client_kwargs, [{"verify": True, "follow_redirects": False}])

    def test_paid_retry_uses_the_same_pinned_ip(self):
        answers = iter([_addrinfo(PUBLIC_IP)])
        tool._manager = mock.Mock(generate_payment_header=mock.Mock(return_value={"PAYMENT-SIGNATURE": "proof"}))
        responses = iter([httpx.Response(402, json={"x402Version": 2, "accepts": []}), httpx.Response(200, text="paid")])
        result, recorder, gai = self._fetch("https://merchant.example/paid",
                                            lambda *a, **k: next(answers, _addrinfo("10.0.0.5")),
                                            lambda r: next(responses))
        self.assertEqual(result["status_code"], 200)
        self.assertTrue(result["payment_made"])
        self.assertEqual(gai.call_count, 1)
        self.assertEqual([r.url.host for r in recorder.requests], [PUBLIC_IP, PUBLIC_IP])
        self.assertEqual(recorder.requests[1].headers["payment-signature"], "proof")
        self.assertTrue(all(r.headers["host"] == "merchant.example" for r in recorder.requests))
        self.assertTrue(all(kw == {"verify": True, "follow_redirects": False} for kw in recorder.client_kwargs))

    def test_aws_billing_retry_uses_the_same_pinned_ip(self):
        tool.PAYMENT_INSTRUMENT_ID = tool.AWS_BILLING_INSTRUMENT_ID
        tool._manager = mock.Mock(process_payment=mock.Mock(return_value={
            "paymentOutput": {"awsBillingX402": {"version": "2", "paymentToken": "token"}}}))
        entry = {"network": "aws:base", "extra": {"quoteToken": "q"}}
        challenge = base64.b64encode(json.dumps({"x402Version": 2, "accepts": [entry]}).encode()).decode()
        responses = iter([httpx.Response(402, headers={"payment-required": challenge}), httpx.Response(200, text="ok")])
        result, recorder, gai = self._fetch("https://seller.example/item", lambda *a, **k: _addrinfo(PUBLIC_IP),
                                            lambda r: next(responses))
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(gai.call_count, 1)
        self.assertEqual([r.url.host for r in recorder.requests], [PUBLIC_IP, PUBLIC_IP])
        self.assertEqual(recorder.requests[1].extensions["sni_hostname"], "seller.example")

    def test_aws_billing_delivery_failure_after_payment_is_not_reported_as_unpaid(self):
        tool.PAYMENT_INSTRUMENT_ID = tool.AWS_BILLING_INSTRUMENT_ID
        tool._manager = mock.Mock(process_payment=mock.Mock(return_value={
            "paymentOutput": {"awsBillingX402": {"version": "2", "paymentToken": "token"}}}))
        entry = {"network": "aws:base", "extra": {"quoteToken": "q"}}
        challenge = base64.b64encode(json.dumps({"x402Version": 2, "accepts": [entry]}).encode()).decode()
        calls = iter([httpx.Response(402, headers={"payment-required": challenge})])

        def handler(request):
            response = next(calls, None)
            if response is None:  # the paid replay times out after ProcessPayment succeeded
                raise httpx.ReadTimeout("timed out", request=request)
            return response

        result, _, _ = self._fetch("https://seller.example/item", lambda *a, **k: _addrinfo(PUBLIC_IP), handler)
        self.assertTrue(result["payment_made"])
        self.assertNotIn("status_code", result)
        self.assertIn("Do not pay again", result["error"])
        self.assertEqual(tool._manager.process_payment.call_count, 1)

    def test_wallet_delivery_failure_after_payment_is_not_reported_as_unpaid(self):
        tool._manager = mock.Mock(generate_payment_header=mock.Mock(return_value={"PAYMENT-SIGNATURE": "proof"}))
        calls = iter([httpx.Response(402, json={"x402Version": 2, "accepts": []})])

        def handler(request):
            response = next(calls, None)
            if response is None:  # the paid replay times out after the proof was generated
                raise httpx.ReadTimeout("timed out", request=request)
            return response

        result, _, _ = self._fetch("https://merchant.example/paid", lambda *a, **k: _addrinfo(PUBLIC_IP), handler)
        self.assertTrue(result["payment_made"])
        self.assertNotIn("header generation", result["error"])
        self.assertIn("Do not pay again", result["error"])
        self.assertEqual(tool._manager.generate_payment_header.call_count, 1)

    def test_wallet_error_after_payment_warns_against_paying_again(self):
        tool._manager = mock.Mock(generate_payment_header=mock.Mock(return_value={"PAYMENT-SIGNATURE": "proof"}))
        responses = iter([httpx.Response(402, json={"x402Version": 2, "accepts": []}), httpx.Response(503, text="busy")])
        result, _, _ = self._fetch("https://merchant.example/paid", lambda *a, **k: _addrinfo(PUBLIC_IP),
                                   lambda r: next(responses))
        self.assertEqual(result["status_code"], 503)
        self.assertFalse(result["payment_made"])
        self.assertTrue(result["payment_processed"])
        self.assertIn("Do not pay again", result["error"])

    def test_wallet_retries_exhausted_do_not_claim_the_payment_failed(self):
        tool._manager = mock.Mock(generate_payment_header=mock.Mock(return_value={"PAYMENT-SIGNATURE": "proof"}))
        result, recorder, _ = self._fetch("https://merchant.example/paid", lambda *a, **k: _addrinfo(PUBLIC_IP),
                                          lambda r: httpx.Response(402, json={"x402Version": 2, "accepts": []}))
        self.assertEqual(result["status_code"], 402)
        self.assertNotIn("payment_made", result)
        self.assertTrue(result["payment_processed"])
        self.assertIn("Do not pay again", result["error"])
        self.assertEqual(len(recorder.requests), 1 + tool.MAX_PAYMENT_ATTEMPTS)
        tokens = {c.kwargs["client_token"] for c in tool._manager.generate_payment_header.call_args_list}
        self.assertEqual(len(tokens), 1)  # every replay reuses the fetch's idempotency token

    def test_path_parameters_are_kept(self):
        result, recorder, _ = self._fetch("https://merchant.example/item;variant=blue?q=1",
                                          lambda *a, **k: _addrinfo(PUBLIC_IP),
                                          lambda r: httpx.Response(200, text="ok"))
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(recorder.requests[0].url.raw_path, b"/item;variant=blue?q=1")

    def test_ipv6_literal_host_header_is_bracketed(self):
        result, recorder, _ = self._fetch("https://[2606:4700:4700::1111]:8443/x",
                                          lambda *a, **k: self.fail("an IP literal must not be resolved"),
                                          lambda r: httpx.Response(200, text="ok"))
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(recorder.requests[0].headers["host"], "[2606:4700:4700::1111]:8443")

    def test_redirects_are_not_followed(self):
        result, recorder, _ = self._fetch(
            "https://merchant.example/", lambda *a, **k: _addrinfo(PUBLIC_IP),
            lambda r: httpx.Response(302, headers={"Location": "https://169.254.169.254/latest/meta-data/"}))
        self.assertEqual(result["status_code"], 302)
        self.assertEqual(len(recorder.requests), 1)

    def test_non_default_port_and_ipv6_are_pinned(self):
        result, recorder, _ = self._fetch("https://merchant.example:8443/x",
                                          lambda *a, **k: _addrinfo("2606:4700:4700::1111"),
                                          lambda r: httpx.Response(200, text="ok"))
        self.assertEqual(result["status_code"], 200)
        request = recorder.requests[0]
        self.assertEqual(request.url.host, "2606:4700:4700::1111")
        self.assertEqual(request.url.port, 8443)
        self.assertEqual(request.headers["host"], "merchant.example:8443")
        self.assertEqual(request.extensions["sni_hostname"], "merchant.example")

    def test_rejected_addresses_never_reach_the_network(self):
        blocked = [
            "10.0.0.1", "172.16.0.1", "192.168.1.1",        # private
            "127.0.0.1", "0.0.0.0", "100.64.0.1",           # loopback, unspecified, shared address space
            "169.254.169.254", "224.0.0.1", "240.0.0.1",    # link-local (instance metadata), multicast, reserved
            "::1", "::", "fe80::1", "fc00::1", "ff02::1",   # IPv6 loopback, unspecified, link-local, ULA, multicast
            "::ffff:127.0.0.1", "::ffff:169.254.169.254",   # IPv4-mapped IPv6
            "2002:7f00:1::1",                               # 6to4 wrapping 127.0.0.1
        ]
        for ip in blocked:
            with self.subTest(ip=ip):
                result, recorder, _ = self._fetch("https://merchant.example/", lambda *a, **k: _addrinfo(ip),
                                                  lambda r: httpx.Response(200))
                self.assertIn("error", result)
                self.assertEqual(recorder.requests, [])

    def test_any_internal_answer_rejects_the_host(self):
        result, recorder, _ = self._fetch("https://merchant.example/", lambda *a, **k: _addrinfo(PUBLIC_IP, "10.1.2.3"),
                                          lambda r: httpx.Response(200))
        self.assertIn("error", result)
        self.assertEqual(recorder.requests, [])

    def test_ip_literals_and_bad_urls_are_rejected(self):
        for url in ("https://127.0.0.1/", "https://[::ffff:10.0.0.1]/", "http://merchant.example/",
                    "https://user:pass@merchant.example/", "https:///nohost", "https://merchant.example:99999/"):
            with self.subTest(url=url):
                result, recorder, gai = self._fetch(url, lambda *a, **k: _addrinfo(PUBLIC_IP),
                                                    lambda r: httpx.Response(200))
                self.assertIn("error", result)
                self.assertEqual(recorder.requests, [])


class AwsBillingTest(unittest.TestCase):
    """The AWS Billing branch: quote selection, the ProcessPayment input, and the PAYMENT-SIGNATURE proof."""

    CRYPTO = {"scheme": "exact", "network": "eip155:8453", "amount": "1", "payTo": "0xabc", "asset": "0xdef"}
    BILLING = {"scheme": "exact", "network": "aws:base", "amount": "10000", "asset": "iso4217:USD", "payTo": "seller",
               "maxTimeoutSeconds": 300, "extra": {"quoteToken": "header.payload.signature"}}
    RESOURCE = {"url": "https://seller.example/report"}

    def setUp(self):
        tool.PAYMENT_INSTRUMENT_ID = tool.AWS_BILLING_INSTRUMENT_ID
        tool.PAYMENT_SESSION_ID = "payment-session-test"
        tool._manager = mock.Mock(process_payment=mock.Mock(return_value={
            "status": "PROOF_GENERATED",
            "paymentOutput": {"awsBillingX402": {"version": "2", "paymentToken": "TOKEN"}}}))

    def _fetch(self, first_response):
        responses = iter([first_response, httpx.Response(200, text="paid content")])
        recorder = _Recorder(lambda request: next(responses))
        with mock.patch.object(tool.socket, "getaddrinfo", return_value=_addrinfo(PUBLIC_IP)), \
                mock.patch.object(tool.httpx, "Client", recorder):
            result = json.loads(tool.x402_fetch("https://seller.example/report"))
        return result, recorder

    def _requirement(self, version=2, accepts=None):
        return {"x402Version": version, "resource": self.RESOURCE, "accepts": accepts or [self.CRYPTO, self.BILLING]}

    def test_quote_from_the_header_or_the_body_is_paid_and_replayed(self):
        requirement = self._requirement()
        header = base64.b64encode(json.dumps(requirement).encode()).decode()
        for label, response in (("PAYMENT-REQUIRED header", httpx.Response(402, headers={"payment-required": header})),
                                ("JSON body", httpx.Response(402, json=requirement))):
            with self.subTest(source=label):
                tool._manager.process_payment.reset_mock()
                result, recorder = self._fetch(response)
                kwargs = tool._manager.process_payment.call_args.kwargs
                # The seller's aws:base entry is forwarded unchanged: editing extra.quoteToken breaks its signature.
                self.assertEqual(kwargs["payment_input"], {"awsBillingX402": {"version": "2", "payload": self.BILLING}})
                self.assertEqual(kwargs["payment_type"], "AWS_BILLING_X402")
                self.assertEqual(kwargs["payment_instrument_id"], "aws.agentcorepayments.awsbilling.v1")
                self.assertEqual(kwargs["payment_session_id"], "payment-session-test")
                self.assertEqual(kwargs["user_id"], "user-1")
                self.assertTrue(kwargs["client_token"])
                proof = json.loads(base64.b64decode(recorder.requests[1].headers["payment-signature"]))
                self.assertEqual(proof, {"x402Version": 2, "resource": self.RESOURCE, "accepted": self.BILLING,
                                         "payload": {"paymentToken": "TOKEN"}})
                self.assertEqual(result, {"status_code": 200, "body": "paid content", "payment_made": True,
                                          "payment_method": "AWS_BILLING_X402"})
                self.assertNotIn("TOKEN", json.dumps(result))  # the payment token never reaches the agent

    def test_a_quote_without_aws_base_is_not_paid(self):
        result, recorder = self._fetch(httpx.Response(402, json=self._requirement(accepts=[self.CRYPTO])))
        self.assertEqual(result["status_code"], 402)
        self.assertIn("aws:base", result["error"])
        tool._manager.process_payment.assert_not_called()
        self.assertEqual(len(recorder.requests), 1)

    def test_an_x402_v1_quote_is_refused_before_payment(self):
        result, recorder = self._fetch(httpx.Response(402, json=self._requirement(version=1)))
        self.assertEqual(result["status_code"], 402)
        self.assertIn("version 2", result["error"])
        tool._manager.process_payment.assert_not_called()
        self.assertEqual(len(recorder.requests), 1)

    def test_a_payment_failure_is_reported_as_unpaid(self):
        tool._manager.process_payment.side_effect = RuntimeError("Session budget exceeded")
        result, recorder = self._fetch(httpx.Response(402, json=self._requirement()))
        self.assertEqual(result["status_code"], 402)
        self.assertIn("Session budget exceeded", result["error"])
        self.assertNotIn("payment_made", result)
        self.assertEqual(len(recorder.requests), 1)

    def test_a_second_402_is_not_paid_again(self):
        # A fresh 402 carries a new quote, so the tool makes one payment and reports the merchant's answer.
        responses = iter([httpx.Response(402, json=self._requirement()), httpx.Response(402, json=self._requirement())])
        recorder = _Recorder(lambda request: next(responses))
        with mock.patch.object(tool.socket, "getaddrinfo", return_value=_addrinfo(PUBLIC_IP)), \
                mock.patch.object(tool.httpx, "Client", recorder):
            result = json.loads(tool.x402_fetch("https://seller.example/report"))
        self.assertEqual(tool._manager.process_payment.call_count, 1)
        self.assertEqual(result["status_code"], 402)
        self.assertFalse(result["payment_made"])
        self.assertTrue(result["payment_processed"])
        self.assertIn("Do not pay again", result["error"])  # the session budget was already charged


class JsonBodyTest(unittest.TestCase):
    """json_body: the same JSON body goes with the first request and with every paid retry."""

    BODY = {"query": "agentic commerce", "max_results": 3}

    def setUp(self):
        tool.PAYMENT_INSTRUMENT_ID = "payment-instrument-test"
        tool._manager = mock.Mock(generate_payment_header=mock.Mock(return_value={"PAYMENT-SIGNATURE": "proof"}),
                                  process_payment=mock.Mock(return_value={
                                      "paymentOutput": {"awsBillingX402": {"version": "2", "paymentToken": "T"}}}))

    def _fetch(self, responses, **kwargs):
        responses = iter(responses)
        recorder = _Recorder(lambda request: next(responses))
        with mock.patch.object(tool.socket, "getaddrinfo", return_value=_addrinfo(PUBLIC_IP)), \
                mock.patch.object(tool.httpx, "Client", recorder):
            result = json.loads(tool.x402_fetch("https://seller.example/search", **kwargs))
        return result, recorder

    def _assert_body_on_every_request(self, recorder):
        self.assertEqual(len(recorder.requests), 2)
        for request in recorder.requests:
            self.assertEqual(request.method, "POST")
            self.assertEqual(json.loads(request.content), self.BODY)
            self.assertEqual(request.headers["content-type"], "application/json")

    def test_the_body_is_resent_with_the_paid_retry(self):
        result, recorder = self._fetch([httpx.Response(402, json={"x402Version": 2, "accepts": []}),
                                        httpx.Response(200, text="results")], method="POST", json_body=self.BODY)
        self.assertEqual(result["status_code"], 200)
        self._assert_body_on_every_request(recorder)
        self.assertEqual(recorder.requests[1].headers["payment-signature"], "proof")

    def test_the_body_is_resent_with_the_aws_billing_retry(self):
        tool.PAYMENT_INSTRUMENT_ID = tool.AWS_BILLING_INSTRUMENT_ID
        quote = {"x402Version": 2, "accepts": [{"network": "aws:base", "extra": {"quoteToken": "q"}}]}
        result, recorder = self._fetch([httpx.Response(402, json=quote), httpx.Response(200, text="results")],
                                       method="POST", json_body=json.dumps(self.BODY))  # a JSON string works too
        self.assertTrue(result["payment_made"])
        self._assert_body_on_every_request(recorder)
        self.assertIn("payment-signature", recorder.requests[1].headers)

    def test_a_body_with_get_or_bad_json_is_refused_before_any_request(self):
        for kwargs in ({"json_body": self.BODY}, {"method": "HEAD", "json_body": self.BODY},
                       {"method": "POST", "json_body": "{not json"}):
            with self.subTest(**{k: str(v) for k, v in kwargs.items()}):
                result, recorder = self._fetch([], **kwargs)
                self.assertIn("error", result)
                self.assertEqual(recorder.requests, [])

    def test_no_body_sends_no_content_type(self):
        result, recorder = self._fetch([httpx.Response(200, text="ok")])
        self.assertEqual(result["status_code"], 200)
        self.assertEqual(recorder.requests[0].content, b"")
        self.assertNotIn("content-type", recorder.requests[0].headers)


class RegionTest(unittest.TestCase):
    """The payment manager's ARN sets the Region, even when the shell's AWS_REGION names another one."""

    def test_the_manager_arn_wins_over_aws_region(self):
        arn = "arn:aws:bedrock-agentcore:us-east-2:111122223333:payment-manager/pm-test"
        try:
            with mock.patch.dict(os.environ, {"PAYMENT_MANAGER_ARN": arn, "AWS_REGION": "us-west-2"}):
                importlib.reload(tool)
                self.assertEqual(tool.REGION, "us-east-2")
            with mock.patch.dict(os.environ, {"AWS_REGION": "eu-west-1"}):
                os.environ.pop("PAYMENT_MANAGER_ARN", None)
                importlib.reload(tool)
                self.assertEqual(tool.REGION, "eu-west-1")
        finally:
            importlib.reload(tool)

    def test_arn_region(self):
        arn = "arn:aws:bedrock-agentcore:eu-central-1:111122223333:payment-manager/x"
        self.assertEqual(tool._arn_region(arn), "eu-central-1")
        for value in (None, "", "not-an-arn", "arn:aws:iam::1:role/x"):
            with self.subTest(value=value):
                self.assertIsNone(tool._arn_region(value))


if __name__ == "__main__":
    unittest.main()
