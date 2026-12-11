# Cell 0 [markdown]: Call the model with the prompt that won prompt optimization
#
# The endpoint holds only the model. This code sends the winning prompt on every call, the
# same way the held-out evaluation scored it. Without the prompt, the app gets the old score.
# Runs as a script or as notebook cells, top to bottom.
#
# Needs: the SageMaker Python SDK v3 (sagemaker-core) and boto3 1.35 or later (bedrock-agent
# get_prompt). IAM: bedrock:GetPrompt on the prompt and sagemaker:InvokeEndpoint on the
# endpoint.
#
# render_prompt_handoff.py fills every placeholder below with a Python literal.

# Cell 1: Configuration

REGION = [REGION]
ENDPOINT_NAME = [ENDPOINT_NAME]
INFERENCE_COMPONENT = [INFERENCE_COMPONENT]  # None unless the endpoint uses inference components
PROMPT_VERSION_ARN = [PROMPT_VERSION_ARN]  # Prompt Management version; None uses PROMPT_TEXT
PROMPT_TEXT = [PROMPT_TEXT]  # used only when PROMPT_VERSION_ARN is None
INFERENCE_PARAMS = [INFERENCE_PARAMS]  # the evaluation's settings; keep them to keep the score
SAMPLE_INPUT = "Say hello."  # replace with a real input from your app

# Cell 2: Setup

import json
import re

import boto3
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.resources import Endpoint

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

# A {{variable}} in the prompt stands for the user's input, which goes in the user message.
_VARIABLE = re.compile(r"\{\{\s*[a-zA-Z0-9_]+\s*\}\}")


def load_system_text():
    """The prompt's text with its variables removed, as the evaluation sent it."""
    text = PROMPT_TEXT
    if PROMPT_VERSION_ARN:
        prompt_id, _, version = PROMPT_VERSION_ARN.rsplit("/", 1)[1].partition(":")
        prompt = boto3.client("bedrock-agent", region_name=REGION).get_prompt(
            promptIdentifier=prompt_id, promptVersion=version)
        name = prompt.get("defaultVariant")
        variants = prompt.get("variants") or []
        variant = next((v for v in variants if v.get("name") == name), None)
        if variant is None and len(variants) == 1:
            variant = variants[0]
        if variant is None:
            raise ValueError(f"{PROMPT_VERSION_ARN} has no default variant to read")
        if variant.get("templateType") != "TEXT":
            raise ValueError(f"{PROMPT_VERSION_ARN} variant {variant.get('name')!r} is "
                             f"{variant.get('templateType')}, not TEXT: this code reads TEXT only")
        text = variant["templateConfiguration"]["text"]["text"]
    return _VARIABLE.sub("", text or "").strip()


SYSTEM_TEXT = load_system_text()
# Built from the name only: invoke() needs nothing else, and skipping Endpoint.get avoids a
# DescribeEndpoint call and parsing the endpoint's full description.
ENDPOINT = Endpoint(endpoint_name=ENDPOINT_NAME)

# Cell 3: Call the endpoint with the prompt


def ask(user_input):
    """Send the prompt and one user input; return the model's answer."""
    body = {
        # A system message only when there is system text, as the evaluation sent it.
        "messages": ([{"role": "system", "content": SYSTEM_TEXT}] if SYSTEM_TEXT else [])
        + [{"role": "user", "content": user_input}],
        **INFERENCE_PARAMS,
        "stream": False,
    }
    options = {"inference_component_name": INFERENCE_COMPONENT} if INFERENCE_COMPONENT else {}
    result = ENDPOINT.invoke(body=json.dumps(body), content_type="application/json",
                             accept="application/json", region=REGION, **options)
    reply = json.loads(result.body.read())
    return reply["choices"][0]["message"]["content"]


# Cell 4: Try it

print(ask(SAMPLE_INPUT))
