# Cell 0 [markdown]: Build the evaluated RAG prompt in your application
#
# Builds each prompt the way the evaluation that scored this candidate built it:
# retrieve from the same Bedrock Knowledge Base with the same number of results
# (the user's input is the search text, no filter), then fill the same template
# (the versioned Bedrock prompt, or the evaluation service's default) the way
# the evaluation service does. The model call after this file sends the filled
# prompt as the user message. The leaderboard scores hold only while production
# builds prompts this way.
#
# Uses boto3 (bedrock-agent-runtime, bedrock-agent): the SageMaker Python SDK
# has no Bedrock Knowledge Base or Prompt Management client. Requires
# boto3>=1.34.143, the first release with Prompt Management's GetPrompt.
# IAM: the policy the hand-off note gives for the application's role.

# Cell 1: Setup

# %pip install 'boto3>=1.34.143,<2.0' --quiet  # NOTEBOOK_ONLY
import re
from datetime import datetime, timezone

import boto3

# Cell 2: Configuration

# The Knowledge Base the candidate was evaluated with, as the leaderboard
# recorded it. A trailing ":<revision>" after the id is dropped below.
KNOWLEDGE_BASE_ARN = "[KNOWLEDGE_BASE_ARN]"
NUMBER_OF_RESULTS = [NUMBER_OF_RESULTS]  # bare integer, as the evaluation used
# The versioned Bedrock prompt the evaluation used ("arn:...:prompt/<id>:<version>");
# "" when it used the evaluation service's default template.
PROMPT_TEMPLATE_ARN = "[PROMPT_TEMPLATE_ARN]"

# Cell 3: Fill the template the way the evaluation service does

# The rag reference's default template and rendering functions, copied as they
# are, so prompts are filled exactly as the evaluation filled them.
DEFAULT_TEMPLATE = (
    "Use the following context to answer the question.\n"
    "\n"
    "Context:\n"
    "{{search_results}}\n"
    "\n"
    "Question:\n"
    "{{prompt}}"
)
_PLACEHOLDER_RE = re.compile(r"\{\{(search_results|prompt|current_time)\}\}")


def render_search_results(passages):
    """{{search_results}} as the service fills it: each passage's text, trimmed
    of leading and trailing whitespace with its inner line breaks kept, in
    retrieval order, with exactly one blank line between passages and no label
    or number. A passage is never cut. No passages renders as an empty string."""
    return "\n\n".join(text.strip() for text in passages)


def current_time_value(now=None):
    """{{current_time}} as the service fills it: ISO-8601 UTC, whole seconds, with
    a Z suffix (2026-01-31T23:59:59Z)."""
    now = now or datetime.now(timezone.utc)
    return now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def fill_template(template, prompt, passages, current_time=None):
    """Fill the template in one pass, so placeholder-like text inside a passage
    or the prompt is inserted as is and never substituted."""
    values = {
        "search_results": render_search_results(passages),
        "prompt": prompt,
        "current_time": current_time or current_time_value(),
    }
    return _PLACEHOLDER_RE.sub(lambda match: values[match.group(1)], template)


# Cell 4: Knowledge Base and template


def knowledge_base_id(arn):
    """The Knowledge Base id Retrieve takes: the ARN's last path segment,
    without a ":<revision>" suffix."""
    return arn.rsplit("/", 1)[-1].split(":", 1)[0]


def arn_region(arn):
    """The Region an ARN names (arn:aws:<service>:<region>:...)."""
    return arn.split(":")[3]


def prompt_reference(arn):
    """(prompt id, version) of a versioned prompt ARN."""
    prompt_id, _, version = arn.rsplit("/", 1)[-1].partition(":")
    if not version.isdigit():
        raise ValueError(
            "PROMPT_TEMPLATE_ARN must name a numbered prompt version "
            "(arn:...:prompt/<id>:<version>); got %r." % arn
        )
    return prompt_id, version


def load_template(agent_client, arn):
    """The template of that exact prompt version, read as the evaluation read it:
    the variant defaultVariant names, else the first, which must be a TEXT
    template."""
    prompt_id, version = prompt_reference(arn)
    response = agent_client.get_prompt(promptIdentifier=prompt_id, promptVersion=version)
    variants = response.get("variants") or []
    chosen = next((v for v in variants if v.get("name") == response.get("defaultVariant")),
                  variants[0] if variants else None)
    if not chosen or chosen.get("templateType") != "TEXT":
        raise ValueError("Prompt %s has no TEXT default variant." % arn)
    return chosen["templateConfiguration"]["text"]["text"]


KNOWLEDGE_BASE_ID = knowledge_base_id(KNOWLEDGE_BASE_ARN)
retrieval_client = boto3.client("bedrock-agent-runtime", region_name=arn_region(KNOWLEDGE_BASE_ARN))
TEMPLATE = (
    load_template(boto3.client("bedrock-agent", region_name=arn_region(PROMPT_TEMPLATE_ARN)),
                  PROMPT_TEMPLATE_ARN)
    if PROMPT_TEMPLATE_ARN else DEFAULT_TEMPLATE
)

# Cell 5: Build the prompt


def build_prompt(user_input, client=None, current_time=None):
    """The filled template for one user input: what the model receives as the
    user message."""
    response = (client or retrieval_client).retrieve(
        knowledgeBaseId=KNOWLEDGE_BASE_ID,
        retrievalQuery={"text": user_input},
        retrievalConfiguration={"vectorSearchConfiguration": {"numberOfResults": NUMBER_OF_RESULTS}},
    )
    passages = [(r.get("content") or {}).get("text", "") for r in response.get("retrievalResults", [])]
    return fill_template(TEMPLATE, user_input, passages, current_time)
