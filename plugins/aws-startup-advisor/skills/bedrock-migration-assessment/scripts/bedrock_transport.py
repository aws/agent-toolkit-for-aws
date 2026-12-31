#!/usr/bin/env python3
"""The live transport for the model checks: sends one request to Amazon Bedrock on the user's own account.

Imported only when a check runs for real. Needs boto3 and aws-bedrock-token-generator; credentials come from the standard
AWS credential chain and are never printed, logged, or written anywhere. The short-term bearer token it mints for the
OpenAI-compatible and Anthropic Messages endpoints stays in memory and is minted again for every request, so a long run
never sends a token that outlived the credentials it was made from.

A non-streamed answer carries `elapsed_s`: the seconds the request itself took, from just before it is sent to the last byte of
the answer. It leaves out resolving credentials and minting the token, so a latency check times the model and not the sign-in.
`single_attempt` turns off boto3's retries on Converse, so a throttled attempt is a failed call and is not timed as a slow one.
"""
from __future__ import annotations

import json
import re
import time
import urllib.error
import urllib.request

PATHS = {"chat_completions": "/openai/v1/chat/completions", "responses": "/openai/v1/responses", "messages": "/anthropic/v1/messages"}
TIMEOUT_S = 120
ERROR_CHARS = 600
# The Region goes into the host name the bearer token is sent to, so it must be a Region name and nothing else.
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]$")


def kind_of(status: int | None, code: str = "") -> str:
    """access, throttled, unavailable (the call never got a Bedrock verdict on the request), or request (Bedrock rejected the request)."""
    if status in (401, 403) or "AccessDenied" in code or "UnrecognizedClient" in code:
        return "access"
    if status == 429 or "Throttling" in code or "TooManyRequests" in code:
        return "throttled"
    if status is None or status == 408 or status >= 500 or any(c in code for c in ("ServiceUnavailable", "InternalServer", "ModelTimeout")):
        return "unavailable"
    return "request"


def read_sse(lines, started: float, clock=time.time) -> list[tuple[float, dict]]:
    """Server-sent events as (seconds since the request started, event), skipping keep-alives and the [DONE] marker."""
    events = []
    for raw in lines:
        line = (raw.decode("utf-8", "replace") if isinstance(raw, bytes) else raw).strip()
        if not line.startswith("data:"):
            continue  # the closing "data: [DONE]" line is not JSON and is skipped below
        try:
            event = json.loads(line[5:])
        except json.JSONDecodeError:
            continue
        events.append((round(clock() - started, 3), event))
    return events


def make_transport(region: str, error_class: type, single_attempt: bool = False):
    """transport(api, model_id, body, stream) for features-check.py and the other checks. It raises `error_class(status, message, kind)`.

    With `single_attempt`, the Converse client makes one attempt and has the same read timeout as the other APIs, so no retry or
    backoff is added to a timed call. The other three APIs never retry.
    """
    if not (isinstance(region, str) and REGION.fullmatch(region)):
        raise ValueError(f"{region!r} is not an AWS Region name")
    import boto3
    from aws_bedrock_token_generator import provide_token
    from botocore.exceptions import BotoCoreError, ClientError

    TransportError = error_class
    if single_attempt:
        from botocore.config import Config
        client = boto3.client("bedrock-runtime", region_name=region,
                              config=Config(retries={"total_max_attempts": 1}, read_timeout=TIMEOUT_S))
    else:
        client = boto3.client("bedrock-runtime", region_name=region)
    base = f"https://bedrock-runtime.{region}.amazonaws.com"

    def transport(api: str, model_id: str, body: dict, stream: bool) -> dict:
        started = time.time()
        if api == "converse":
            try:
                if not stream:
                    timer = time.perf_counter()
                    answer = client.converse(modelId=model_id, **body)
                    return {"json": answer, "elapsed_s": time.perf_counter() - timer}
                response = client.converse_stream(modelId=model_id, **body)
                return {"events": [(round(time.time() - started, 3), event) for event in response["stream"]]}
            except ClientError as exc:
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                code = exc.response.get("Error", {}).get("Code", "")
                raise TransportError(status, f"{code}: {exc.response.get('Error', {}).get('Message', '')}"[:ERROR_CHARS], kind_of(status, code))
            except BotoCoreError as exc:
                raise TransportError(None, f"{type(exc).__name__}: {exc}"[:ERROR_CHARS], "unavailable")
        token = provide_token(region=region)  # minted for this request only
        headers = {"Content-Type": "application/json"}
        if api == "messages":
            headers.update({"x-api-key": token, "anthropic-version": "2023-06-01"})
        else:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(base + PATHS[api], data=json.dumps(body).encode("utf-8"), headers=headers)
        timer = time.perf_counter()  # after the token is minted: the sign-in is not the model's time
        try:
            with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310 - fixed https Bedrock endpoint
                if stream:
                    return {"events": read_sse(response, started)}
                answer = json.loads(response.read())
                return {"json": answer, "elapsed_s": time.perf_counter() - timer}
        except urllib.error.HTTPError as exc:
            text = exc.read().decode("utf-8", "replace")
            try:
                error = json.loads(text).get("error")
                text = (error.get("message") if isinstance(error, dict) else error) or text
            except (json.JSONDecodeError, AttributeError):
                pass
            raise TransportError(exc.code, str(text).replace(token, "[token]")[:ERROR_CHARS], kind_of(exc.code))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise TransportError(None, f"{type(exc).__name__}: {exc}".replace(token, "[token]")[:ERROR_CHARS], "unavailable")

    return transport
