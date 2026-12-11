# Cell 0 [markdown]: Preview retrieval from a Bedrock Knowledge Base
#
# Retrieves passages for a few rows of the evaluation dataset with Bedrock
# Retrieve, fills the prompt template the way the evaluation service does for a
# RagConfiguration job, and flags a row whose passages contain the row's own
# question or answer. Each passage is printed with its Retrieve score, so the
# passages can be compared with the rows they were retrieved for. Nothing is
# created or changed in AWS: the dataset read and Retrieve are read-only.
#
# The full preview (every passage, each row's prompt, the template) is written
# to PREVIEW_PATH for the user to review; stdout prints each passage cut to
# PRINTED_PASSAGE_CHARS characters with a marker, and no prompt. Both hold
# Knowledge Base and evaluation-row text, which can be confidential: don't share
# or commit them.
#
# The SageMaker Python SDK has no Bedrock Knowledge Base runtime client, so this
# template uses boto3 (bedrock-agent-runtime) for Retrieve. The dataset is read
# with the SDK's S3Downloader. Requires the SDK and boto3 from
# sdk-getting-started.
#
# IAM: see rag/overview.md § Prerequisites.

# Cell 1: Configuration

import json
import re
from datetime import datetime, timezone

REGION = "[REGION]"
# The Knowledge Base the user picked, as its ARN (GetKnowledgeBase's knowledgeBaseArn).
KNOWLEDGE_BASE_ARN = "[KNOWLEDGE_BASE_ARN]"
NUMBER_OF_RESULTS = [NUMBER_OF_RESULTS]  # bare integer 1-100; 5 by default
# The baseline evaluation's dataset: an S3 .jsonl object, or a prefix holding one.
DATASET_S3_URI = "[DATASET_S3_URI]"
# The row field the evaluation sends as the prompt (for example "query" or
# "prompt"). For a "messages" field, the last user message is the prompt.
PROMPT_FIELD = "[PROMPT_FIELD]"
# The row field holding the reference answer (for example "response" or
# "target"); "" when the rows carry none.
ANSWER_FIELD = "[ANSWER_FIELD]"
PREVIEW_ROWS = [PREVIEW_ROWS]  # bare integer; 3 by default
# The user's own template, saved verbatim to a text file; "" for the service's
# default template below.
TEMPLATE_TEXT_PATH = "[TEMPLATE_TEXT_PATH]"
# Where the full preview is written: <project-dir>/rag/preview.json.
PREVIEW_PATH = "[PREVIEW_PATH]"

# Cell 2: The service's rendering

# A copy of the evaluation service's default template, which the service uses
# when the job carries no prompt ARN. The service owns that default and may
# change it, and this copy would not follow. To verify it, compare against a
# finished job run without a prompt ARN: each row's `rag_prompt` in the job's
# results is the exact prompt the service sent. If they differ, the job's
# prompt is the one that was evaluated.
DEFAULT_TEMPLATE = (
    "Use the following context to answer the question.\n"
    "\n"
    "Context:\n"
    "{{search_results}}\n"
    "\n"
    "Question:\n"
    "{{prompt}}"
)
# Retrieve refuses a blank query and one over this many characters; the service
# fails such a row rather than scoring it. The limit is KnowledgeBaseQuery.text's
# maximum length in the Bedrock API reference
# (https://docs.aws.amazon.com/bedrock/latest/APIReference/API_agent-runtime_KnowledgeBaseQuery.html);
# Bedrock may change it.
MAX_QUERY_CHARS = 20000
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


# Cell 3: Leakage check

# A text shorter than this is not checked: a short label such as "Yes" appears
# in every labeled example and says nothing about leakage.
LEAKAGE_MIN_CHARS = 20
# A passage sharing this many consecutive words with the row's prompt holds the
# row's own text, even in an example store's own layout ("Text: ... Label: ...");
# runs every preview row shares are the dataset's instructions and don't count.
LEAKAGE_RUN_WORDS = 8
_WORD_RE = re.compile(r"\w+")


def _normalized(text):
    return " ".join(str(text).casefold().split())


def _word_runs(text, size):
    words = _WORD_RE.findall(str(text).casefold())
    return {tuple(words[i:i + size]) for i in range(len(words) - size + 1)}


def shared_runs(questions):
    """The word runs all of two or more prompts share (shorter prompts are left out)."""
    runs = [r for r in (_word_runs(q, LEAKAGE_RUN_WORDS) for q in questions) if r]
    return frozenset(set.intersection(*runs)) if len(runs) >= 2 else frozenset()


def find_leakage(question, answer, passages, ignore_runs=frozenset()):
    """One {"passage": <1-based number>, "contains": "question" | "answer"} per
    passage holding the row's question or answer, or a question word run."""
    findings = []
    checks = [("question", _normalized(question)), ("answer", _normalized(answer or ""))]
    question_runs = _word_runs(question, LEAKAGE_RUN_WORDS) - ignore_runs
    for number, passage in enumerate(passages, 1):
        text = _normalized(passage)
        hit_question = False
        for label, needle in checks:
            if len(needle) >= LEAKAGE_MIN_CHARS and needle in text:
                findings.append({"passage": number, "contains": label})
                hit_question = hit_question or label == "question"
        if not hit_question and question_runs & _word_runs(passage, LEAKAGE_RUN_WORDS):
            findings.append({"passage": number, "contains": "question"})
    return findings


# Cell 4: Retrieve and render the preview rows

import os

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from sagemaker.core import Attribution, set_attribution
from sagemaker.core.helper.session_helper import Session
from sagemaker.core.s3.client import S3Downloader

set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)

KNOWLEDGE_BASE_ID = KNOWLEDGE_BASE_ARN.rsplit("/", 1)[-1]
# stdout shows each passage cut to this many characters; PREVIEW_PATH keeps it whole.
PRINTED_PASSAGE_CHARS = 500


def search_text(row):
    """The text the evaluation searches with: the row's prompt field, or the
    last user message of a messages list."""
    value = row.get(PROMPT_FIELD)
    if isinstance(value, list):
        users = [m for m in value if isinstance(m, dict) and m.get("role") == "user"]
        value = users[-1].get("content") if users else ""
        if isinstance(value, list):
            value = "".join(part.get("text", "") for part in value if isinstance(part, dict))
    return "" if value is None else str(value)


def answer_text(row):
    if not ANSWER_FIELD:
        return ""
    value = row.get(ANSWER_FIELD)
    return value if isinstance(value, str) else json.dumps(value)


def dataset_object(session, uri):
    """The dataset object's URI: the URI itself, or the first .jsonl object under
    it when it is a prefix."""
    if uri.endswith(".jsonl"):
        return uri
    for object_uri in S3Downloader.list(uri, sagemaker_session=session):
        if object_uri.endswith(".jsonl"):
            return object_uri
    raise FileNotFoundError("No .jsonl object under %s." % uri)


def dataset_lines(session, object_uri):
    """The lines of the dataset object, streamed from S3 when the installed SDK can stream them."""
    if hasattr(S3Downloader, "iter_lines"):
        return S3Downloader.iter_lines(object_uri, sagemaker_session=session)
    # An SDK with no S3Downloader.iter_lines reads the whole object into memory. A later SDK streams it.
    return S3Downloader.read_file(object_uri, sagemaker_session=session).splitlines()


def read_rows(session, uri, count):
    """The first `count` rows of the dataset, read line by line."""
    rows = []
    for line in dataset_lines(session, dataset_object(session, uri)):
        if line.strip():
            rows.append(json.loads(line))
        if len(rows) == count:
            break
    return rows


def printed_passage(text):
    """A passage as stdout shows it: whole up to PRINTED_PASSAGE_CHARS, else cut there
    with a marker that says how much was left out."""
    if len(text) <= PRINTED_PASSAGE_CHARS:
        return text
    return text[:PRINTED_PASSAGE_CHARS] + " [... %d more characters; full text in %s]" % (
        len(text) - PRINTED_PASSAGE_CHARS, PREVIEW_PATH)


def printed_preview(preview):
    """The preview as stdout shows it: passages cut, no prompt, no template text."""
    rows = []
    for row in preview["rows"]:
        shown = {key: value for key, value in row.items() if key != "prompt_sent"}
        if "passages" in shown:
            shown["passages"] = [printed_passage(text) for text in shown["passages"]]
        if "prompt_sent" in row:
            shown["prompt_sent_chars"] = len(row["prompt_sent"])
        rows.append(shown)
    shown = {key: value for key, value in preview.items() if key not in ("rows", "template_text")}
    return dict(shown, rows=rows, full_preview=PREVIEW_PATH)


def retrieve(client, text):
    """The retrieved passages in retrieval order, as (text, score) pairs."""
    response = client.retrieve(
        knowledgeBaseId=KNOWLEDGE_BASE_ID,
        retrievalQuery={"text": text},
        retrievalConfiguration={
            "vectorSearchConfiguration": {"numberOfResults": NUMBER_OF_RESULTS}
        },
    )
    return [
        ((result.get("content") or {}).get("text", ""), result.get("score"))
        for result in response.get("retrievalResults", [])
    ]


def preview_row(client, row, ignore_runs=frozenset()):
    if PROMPT_FIELD not in row:
        return {"error": "The row has no %r field; its fields are %s. Fill PROMPT_FIELD with "
                         "the field the evaluation sends as the prompt." % (PROMPT_FIELD, sorted(row))}
    question = search_text(row)
    entry = {"search_text": question}
    if not question.strip() or len(question) > MAX_QUERY_CHARS:
        entry["error"] = (
            "The prompt is blank or longer than %d characters, so Retrieve refuses "
            "it and the evaluation fails this row." % MAX_QUERY_CHARS
        )
        return entry
    try:
        results = retrieve(client, question)
    except (ClientError, BotoCoreError) as error:
        entry["error"] = "Retrieve failed: %s" % error
        return entry
    passages = [text for text, _ in results]
    entry["passages"] = passages
    # Retrieve's relevance scores, in passage order. They rank passages within one
    # Knowledge Base; they are not comparable across Knowledge Bases or embedding
    # models.
    entry["scores"] = [score for _, score in results]
    entry["prompt_sent"] = fill_template(TEMPLATE, question, passages)
    entry["leakage"] = find_leakage(question, answer_text(row), passages, ignore_runs)
    if not passages:
        entry["note"] = "No passages: the evaluation scores this row with empty context."
    return entry


if TEMPLATE_TEXT_PATH:
    with open(TEMPLATE_TEXT_PATH, encoding="utf-8") as handle:
        TEMPLATE = handle.read()
else:
    TEMPLATE = DEFAULT_TEMPLATE

session = Session(boto_session=boto3.Session(region_name=REGION))
runtime = boto3.client("bedrock-agent-runtime", region_name=REGION)
PREVIEW = {
    "knowledge_base_arn": KNOWLEDGE_BASE_ARN,
    "number_of_results": NUMBER_OF_RESULTS,
    "template": "user" if TEMPLATE_TEXT_PATH else "service default",
    "template_text": TEMPLATE,
}
ROWS = read_rows(session, DATASET_S3_URI, PREVIEW_ROWS)
INSTRUCTION_RUNS = shared_runs([search_text(row) for row in ROWS if PROMPT_FIELD in row])
PREVIEW["rows"] = [preview_row(runtime, row, INSTRUCTION_RUNS) for row in ROWS]
os.makedirs(os.path.dirname(PREVIEW_PATH) or ".", exist_ok=True)
with open(PREVIEW_PATH, "w", encoding="utf-8") as handle:
    json.dump(PREVIEW, handle, indent=2)
print(json.dumps(printed_preview(PREVIEW), indent=2))
if any(row.get("leakage") for row in PREVIEW["rows"]):
    print(
        "WARNING: a retrieved passage contains a row's own question or answer. If the "
        "evaluation rows are in this Knowledge Base, the score overstates what "
        "retrieval adds."
    )
