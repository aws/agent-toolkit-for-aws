"""Verify that an endpoint accepts GenAIEvaluation's inference contract.

The evaluation runtime invokes every existing SageMaker endpoint candidate with an
OpenAI chat-completions request and reads an OpenAI chat-completions response. Run
this check before submitting an evaluation that uses ``EndpointArn``, whether the
user supplied the endpoint or ``model-deployment`` created it.
"""

import argparse
import json
import re

_ENDPOINT_ARN_RE = re.compile(
    r"^arn:aws[a-z-]*:sagemaker:(?P<region>[a-z0-9-]+):[0-9]{12}:"
    r"endpoint/(?P<name>[A-Za-z0-9](?:-*[A-Za-z0-9])*)$"
)


def endpoint_identity(endpoint_arn):
    """Return the endpoint's region and name from its ARN."""
    match = _ENDPOINT_ARN_RE.fullmatch(endpoint_arn)
    if not match:
        raise ValueError(
            "--endpoint-arn must be a full SageMaker endpoint ARN, not %r." % endpoint_arn
        )
    return match.group("region"), match.group("name")


def validate_response(response):
    """Require the OpenAI chat-completions response shape GenAIEvaluation reads."""
    if not isinstance(response, dict):
        raise ValueError("Endpoint response must be a JSON object.")
    choices = response.get("choices")
    if not isinstance(choices, list) or not choices:
        raise ValueError("Endpoint response has no non-empty 'choices' list.")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if not isinstance(content, str) or not content.strip():
        raise ValueError("Endpoint response has no non-empty 'choices[0].message.content'.")
    return content


def check_endpoint(endpoint_arn):
    """Invoke the endpoint once with the request shape GenAIEvaluation uses."""
    from sagemaker.core import Attribution, set_attribution
    from sagemaker.core.resources import Endpoint

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
    region, endpoint_name = endpoint_identity(endpoint_arn)
    endpoint = Endpoint.get(endpoint_name=endpoint_name, region=region)
    request = {
        "messages": [{"role": "user", "content": "Reply with OK."}],
        "max_tokens": 8,
        "temperature": 0.0,
        "stream": False,
    }
    result = endpoint.invoke(
        body=json.dumps(request),
        content_type="application/json",
        accept="application/json",
    )
    raw = result.body.read()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    try:
        response = json.loads(raw)
    except (TypeError, json.JSONDecodeError) as error:
        raise ValueError("Endpoint response is not valid JSON: %s" % error) from error
    return validate_response(response)


def main():
    parser = argparse.ArgumentParser(
        description="Verify an endpoint's GenAIEvaluation request and response format."
    )
    parser.add_argument("--endpoint-arn", required=True)
    args = parser.parse_args()
    check_endpoint(args.endpoint_arn)
    print("Compatible: the endpoint accepted the GenAIEvaluation request and response format.")


if __name__ == "__main__":
    main()
