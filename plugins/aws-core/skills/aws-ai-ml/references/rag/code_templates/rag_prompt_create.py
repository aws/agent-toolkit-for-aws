# Cell 0 [markdown]: Save the user's RAG template as a versioned Bedrock prompt
#
# Validates the template the user pasted against the evaluation service's
# rules, then saves it in Bedrock Prompt Management as a TEXT prompt and cuts a
# version (CreatePrompt, then CreatePromptVersion). The evaluation job takes the
# versioned ARN this prints. Cells 1-2 alone validate without calling AWS.
#
# When the user already keeps the template in Bedrock Prompt Management and
# gives its versioned ARN (EXISTING_PROMPT_ARN), this reads that version
# (GetPrompt), checks its text against the same rules, writes the text to
# TEMPLATE_TEXT_PATH for the preview, and prints the same ARN. It creates and
# changes nothing.
#
# This template never changes an existing prompt (no UpdatePrompt), and it
# creates a prompt only under PROMPT_NAME, the name the user approved at the
# launch summary (Step 4 picks a free name with ListPrompts before the
# summary). When that name exists: a numbered version with the same text is
# reused (a re-run); a DRAFT with the same text that an interrupted run left is
# versioned, only when that prompt carries the sagemaker:rag-evaluation tag;
# otherwise nothing is created and the template stops, printing the next free
# name ("<name>-2", "<name>-3", ...) for the user to approve or replace.
#
# A prompt this template creates carries one tag, sagemaker:rag-evaluation
# (RAG_TAG_KEY), and no other. Every CreatePromptVersion request carries the same
# tag, because a version ARN holds no tags of its own. So an IAM policy can allow
# CreatePrompt and CreatePromptVersion only when the request carries that tag
# key. Its value is PROJECT_ID, or "true" with no active project.
#
# The SageMaker Python SDK has no Bedrock Prompt Management client (its only
# Prompt Management code, prompt optimization's BedrockPromptStore, creates
# untagged prompts and versions a same-named prompt on conflict), so this
# template uses boto3 (bedrock-agent). Requires boto3, installed by
# sdk-getting-started; nothing here imports sagemaker.
#
# IAM: see rag/overview.md § Prerequisites (ListTagsForResource is optional).

# Cell 1: Configuration

import json
import re
import sys

REGION = "[REGION]"
# The versioned ARN of a Bedrock prompt the user already has
# (arn:...:prompt/<id>:<version>); "" when the user pasted the template.
EXISTING_PROMPT_ARN = "[EXISTING_PROMPT_ARN]"
# The template the user pasted, saved verbatim to a text file. With
# EXISTING_PROMPT_ARN, the file this template writes the prompt's text to.
TEMPLATE_TEXT_PATH = "[TEMPLATE_TEXT_PATH]"
# The Bedrock prompt name: 1-100 characters, letters and digits, each optionally
# followed by one "_" or "-". "" with EXISTING_PROMPT_ARN.
PROMPT_NAME = "[PROMPT_NAME]"
# The active SageMaker Project's ProjectId, the value of the prompt's
# sagemaker:rag-evaluation tag; "" with no active project (the value is then
# "true").
PROJECT_ID = "[PROJECT_ID]"

# --- Run log ---
PROJECT_DIR = "[PROJECT_DIR]"
RUN_LOG_WRITER_DIR = "[RUN_LOG_WRITER_DIR]"
RUN_LOG_STEP = "[RUN_LOG_STEP]"
RUN_LOG_ITERATION = [RUN_LOG_ITERATION]

# Cell 2: Validate the template

# The placeholders the evaluation service fills; {{search_results}} and
# {{prompt}} are each required exactly once, {{current_time}} is optional.
REQUIRED_PLACEHOLDERS = ("search_results", "prompt")
OPTIONAL_PLACEHOLDERS = ("current_time",)
# The evaluation service's limit on a RagConfiguration prompt template: CreateJob
# rejects a longer one with a ValidationException. No public Bedrock or SageMaker
# docs page states it; the value is the service's CreateJob validation rule. The
# service owns it and may change it; its ValidationException is authoritative.
MAX_TEMPLATE_CHARS = 4000
# Bedrock's prompt name rule: 1-100 characters, each letter or digit optionally
# followed by one "_" or "-". The pattern bounds the groups, so the length is
# checked on its own.
PROMPT_NAME_RE = re.compile(r"([0-9a-zA-Z][_-]?)+")
MAX_PROMPT_NAME_CHARS = 100
# The one tag a created prompt carries. A ProjectId is letters, digits and "-".
RAG_TAG_KEY = "sagemaker:rag-evaluation"
PROJECT_ID_RE = re.compile(r"[A-Za-z0-9](-*[A-Za-z0-9]){0,19}")
_ANY_PLACEHOLDER_RE = re.compile(r"\{\{(.*?)\}\}", re.DOTALL)


def prompt_name_problems(name):
    """Return what is wrong with the prompt name, as sentences; [] when it is valid."""
    if 1 <= len(name) <= MAX_PROMPT_NAME_CHARS and PROMPT_NAME_RE.fullmatch(name):
        return []
    return [
        "The prompt name %r must be 1-%d characters: letters and digits, each "
        "optionally followed by one '_' or '-'." % (name, MAX_PROMPT_NAME_CHARS)
    ]


def template_problems(text):
    """Return what is wrong with the template, as sentences; [] when it is valid."""
    problems = []
    if not text.strip():
        return ["The template is empty."]
    if len(text) > MAX_TEMPLATE_CHARS:
        problems.append(
            "The template is %d characters; the limit is %d." % (len(text), MAX_TEMPLATE_CHARS)
        )
    names = _ANY_PLACEHOLDER_RE.findall(text)
    for name in REQUIRED_PLACEHOLDERS:
        count = names.count(name)
        if count != 1:
            problems.append(
                "{{%s}} must appear exactly once; it appears %d times." % (name, count)
            )
    known = set(REQUIRED_PLACEHOLDERS) | set(OPTIONAL_PLACEHOLDERS)
    unknown = sorted({name for name in names if name not in known})
    for name in unknown:
        problems.append(
            "{{%s}} is not a placeholder the evaluation fills; use {{search_results}}, "
            "{{prompt}} or {{current_time}}, written without spaces." % name
        )
    return problems


# --- Check the inputs (no AWS call) ---
# The service rejects a DRAFT or unversioned prompt ARN, or one outside the
# job's Region.
PROMPT_ARN_RE = re.compile(
    r"arn:aws[a-z\-]*:bedrock:%s:[0-9]{12}:prompt/[0-9A-Za-z]+:[0-9]+" % re.escape(REGION)
)
if EXISTING_PROMPT_ARN:
    PROBLEMS = [] if PROMPT_ARN_RE.fullmatch(EXISTING_PROMPT_ARN) else [
        "EXISTING_PROMPT_ARN must be a versioned Bedrock prompt ARN in %s "
        "(arn:...:prompt/<id>:<version>), not %r. A DRAFT or unversioned prompt "
        "is refused: create a version of it, or paste its text instead."
        % (REGION, EXISTING_PROMPT_ARN)
    ]
else:
    with open(TEMPLATE_TEXT_PATH, encoding="utf-8") as handle:
        TEMPLATE = handle.read()
    PROBLEMS = template_problems(TEMPLATE) + prompt_name_problems(PROMPT_NAME)
    if PROJECT_ID and not PROJECT_ID_RE.fullmatch(PROJECT_ID):
        PROBLEMS.append(
            "PROJECT_ID must be the active project's ProjectId (for example "
            "p-abc123def456), or \"\" with no active project; not %r." % (PROJECT_ID,)
        )
if PROBLEMS:
    raise ValueError("Nothing was created:\n- " + "\n- ".join(PROBLEMS))
if not EXISTING_PROMPT_ARN:
    print("The template is valid (%d characters)." % len(TEMPLATE))

# Cell 3: Create and version the prompt

import hashlib
import os

import boto3
from botocore.exceptions import ClientError

sys.path.insert(0, RUN_LOG_WRITER_DIR)
from run_log import write_entry

VARIANT_NAME = "rag"


def variant(text):
    return {
        "name": VARIANT_NAME,
        "templateType": "TEXT",
        "templateConfiguration": {
            "text": {
                "text": text,
                "inputVariables": [{"name": name} for name in REQUIRED_PLACEHOLDERS
                                   + tuple(n for n in OPTIONAL_PLACEHOLDERS
                                           if "{{%s}}" % n in text)],
            }
        },
    }


def default_variant(response):
    """The variant named by defaultVariant, else the first; None when there is none."""
    variants = response.get("variants") or []
    default = response.get("defaultVariant")
    return next((v for v in variants if v.get("name") == default), variants[0] if variants else None)


def prompt_text(response):
    """The text of a prompt version's default (or first) variant; None when it has
    none or is not a TEXT prompt (a CHAT prompt of the same name never matches)."""
    chosen = default_variant(response)
    if not chosen or chosen.get("templateType") != "TEXT":
        return None
    return chosen["templateConfiguration"]["text"]["text"]


def read_existing_prompt(client, arn):
    """Return (name, template text) of the prompt version `arn` names."""
    prompt_id, version = arn.rsplit("/", 1)[1].split(":")
    response = client.get_prompt(promptIdentifier=prompt_id, promptVersion=version)
    chosen = default_variant(response)
    if not chosen or chosen.get("templateType") != "TEXT":
        raise ValueError(
            "The prompt %s is not a TEXT prompt, which the evaluation service "
            "requires. Nothing was changed; paste its text instead." % arn
        )
    return response.get("name"), chosen["templateConfiguration"]["text"]["text"]


def prompt_ids(client):
    """{name: id} of every prompt in the Region."""
    ids, token = {}, None
    while True:
        page = client.list_prompts(**({"nextToken": token} if token else {}))
        for summary in page.get("promptSummaries", []):
            ids.setdefault(summary["name"], summary["id"])
        token = page.get("nextToken")
        if not token:
            return ids


def suffixed_name(name, number):
    """`name` with "-<number>" appended, shortened to fit the 100-character limit
    and never with two separators in a row."""
    suffix = str(number)
    base = name[:MAX_PROMPT_NAME_CHARS - len(suffix) - 1]
    return base + ("" if base.endswith(("-", "_")) else "-") + suffix


def prompt_tags():
    """The tags of a created prompt: the sagemaker:rag-evaluation key only."""
    return {RAG_TAG_KEY: PROJECT_ID or "true"}


def matching_version_arn(client, prompt_id, text):
    """The ARN of an existing numbered version whose text is `text`, or None."""
    token = None
    while True:
        kwargs = {"promptIdentifier": prompt_id}
        if token:
            kwargs["nextToken"] = token
        page = client.list_prompts(**kwargs)
        for summary in page.get("promptSummaries", []):
            if summary.get("version") in (None, "DRAFT"):
                continue
            version = client.get_prompt(promptIdentifier=prompt_id, promptVersion=summary["version"])
            if prompt_text(version) == text:
                return version["arn"]
        token = page.get("nextToken")
        if not token:
            return None


def has_rag_tag(client, prompt_arn):
    """Whether the prompt carries the sagemaker:rag-evaluation tag; None when denied."""
    try:
        tags = client.list_tags_for_resource(resourceArn=prompt_arn).get("tags", {})
    except ClientError as error:
        if error.response.get("Error", {}).get("Code") in ("AccessDenied", "AccessDeniedException"):
            return None
        raise
    return RAG_TAG_KEY in tags


def use_prompt(client, prompt_id, text):
    """For an existing prompt: (versioned ARN, "reused" | "created") when it can hold
    this text without being changed, else None. Never calls UpdatePrompt."""
    existing = matching_version_arn(client, prompt_id, text)
    if existing:
        return existing, "reused"
    draft = client.get_prompt(promptIdentifier=prompt_id)
    if prompt_text(draft) == text and has_rag_tag(client, draft["arn"]):
        # A run that created the prompt but stopped before versioning it.
        return client.create_prompt_version(promptIdentifier=prompt_id, tags=prompt_tags())["arn"], "created"
    return None


def free_prompt_name(ids, name):
    """`name` when no prompt holds it, else the first free "<name>-2", "<name>-3", ..."""
    number, candidate = 1, name
    while candidate in ids:
        number += 1
        candidate = suffixed_name(name, number)
    return candidate


class PromptNameTaken(Exception):
    """The approved name is held by a prompt this template must not use."""

    def __init__(self, name, next_free_name):
        super().__init__(name, next_free_name)
        self.name, self.next_free_name = name, next_free_name


def save_prompt(client, name, text):
    """Return (versioned ARN, "created" | "reused") for the prompt named `name`.
    Raises PromptNameTaken, having created nothing, when another prompt holds
    the name; never saves under a name the user has not approved."""
    ids = prompt_ids(client)
    if name in ids:
        used = use_prompt(client, ids[name], text)
        if used:
            return used
        raise PromptNameTaken(name, free_prompt_name(ids, name))
    prompt_id = client.create_prompt(
        name=name, defaultVariant=VARIANT_NAME, variants=[variant(text)],
        tags=prompt_tags(),
    )["id"]
    arn = client.create_prompt_version(promptIdentifier=prompt_id, tags=prompt_tags())["arn"]
    return arn, "created"


bedrock_agent = boto3.client("bedrock-agent", region_name=REGION)
if EXISTING_PROMPT_ARN:
    PROMPT_NAME, TEMPLATE = read_existing_prompt(bedrock_agent, EXISTING_PROMPT_ARN)
    PROBLEMS = template_problems(TEMPLATE)
    if PROBLEMS:
        raise ValueError(
            "The prompt %s does not meet the evaluation service's rules. Nothing was "
            "changed; the user fixes it in a new version, or pastes corrected text:\n- %s"
            % (EXISTING_PROMPT_ARN, "\n- ".join(PROBLEMS))
        )
    os.makedirs(os.path.dirname(TEMPLATE_TEXT_PATH) or ".", exist_ok=True)
    with open(TEMPLATE_TEXT_PATH, "w", encoding="utf-8") as handle:
        handle.write(TEMPLATE)
    RAG_PROMPT_ARN, OUTCOME = EXISTING_PROMPT_ARN, "existing"
else:
    try:
        RAG_PROMPT_ARN, OUTCOME = save_prompt(bedrock_agent, PROMPT_NAME, TEMPLATE)
    except PromptNameTaken as taken:
        print(json.dumps({"outcome": "name_taken", "prompt_name": taken.name,
                          "next_free_name": taken.next_free_name}, indent=2))
        raise RuntimeError(
            "Nothing was created: a prompt named %r already exists with other text or "
            "without a readable sagemaker:rag-evaluation tag, and was left unchanged "
            "(granting a denied bedrock:ListTagsForResource lets a rerun version it). "
            "Ask the user to approve %r or another name, then run again with it as PROMPT_NAME."
            % (taken.name, taken.next_free_name)
        ) from None
write_entry(PROJECT_DIR, kind="artifact", step=RUN_LOG_STEP, iteration=RUN_LOG_ITERATION,
            status=OUTCOME, arn=RAG_PROMPT_ARN, prompt_name=PROMPT_NAME,
            template_file=TEMPLATE_TEXT_PATH,
            template_sha256=hashlib.sha256(TEMPLATE.encode("utf-8")).hexdigest())
print(json.dumps({"rag_prompt_arn": RAG_PROMPT_ARN, "outcome": OUTCOME, "prompt_name": PROMPT_NAME},
                 indent=2))
