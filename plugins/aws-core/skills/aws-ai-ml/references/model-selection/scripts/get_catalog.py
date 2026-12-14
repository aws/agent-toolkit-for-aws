"""Enumerate one model catalog across SageMaker JumpStart and Amazon Bedrock.

Usage:
    python get_catalog.py <hub-name> [region] [--source jumpstart|bedrock|all]
        [--constraint key:value ...] [--describe filtered|none] [--describe-limit N]
        [--compact] [--output-file path] [--background]

Arguments:
    hub-name   The SageMaker hub to list (for example SageMakerPublicHub).
    region     Optional AWS region override (defaults to the boto3 session region).
    --source       Which source to enumerate. Defaults to all.
    --constraint   Repeatable. A filter in the key:value form of filter_deployable_models.py
                   (size, license, language, context_window, data_type, input_modality,
                   output_modality, model_type, provider, and customization_technique). Values
                   for one key are OR-ed, except language (see filter_deployable_models.py);
                   keys are AND-ed. Applied to the JumpStart half on its ListHubContents keywords,
                   with one document read first for a model whose keyword list hit the Hub's
                   cap (get_deployable_models.KEYWORD_CAP), because the cap drops scalar
                   keywords the document still carries. Applied to the Bedrock half through
                   references/bedrock-model-facts.md, the hand-maintained table of the fields
                   Bedrock's API does not publish (task, size, context window, license, model
                   type, languages, description); a model with no row or a blank cell lacks that field and
                   a constraint on it excludes the model. The applied constraints are echoed
                   under `constraints` in the output, and `sources.bedrock.filtered_out`
                   counts the callable Bedrock models they removed.
    --describe     filtered (default): read each surviving JumpStart model's Hub document
                   with DescribeHubContent. none: read no document beyond those the filter
                   needed; `card.hub_document` is then null for every other record and
                   `fine_tunable` comes from the customization tag alone.
    --describe-limit  The most DescribeHubContent reads of the public hub after a failed or
                   partial Search (default DESCRIBE_FALLBACK_LIMIT, 200). A runtime without a
                   shell command cap can pass a higher value to read every document.
    --compact      Print a small display index instead of the full catalog.
    --output-file  Also write the full catalog JSON to this local path. The file is written
                   whole through a run-specific temporary name, then atomically renamed. The
                   same run writes a `.done` marker afterward with its run ID, exit code, and
                   record count. A matching done marker proves the catalog is complete.
    --background   Requires --output-file. Atomically claim `<output>.pid`, then start one
                   detached worker and return with its run ID, PID, arguments, readiness,
                   output, done marker, PID record, stdout, and stderr paths. The launcher
                   waits briefly for the signal-handler handshake; a live worker still
                   importing at that deadline returns `ready: false` and is never killed.
                   A second launch refuses while that PID is alive and no matching done
                   marker exists. The worker records handled termination signals and all
                   ordinary failures, so a caller observes one identified run rather than
                   starting another after a shell time limit.

Output:
    One JSON object:
      region        The region that served the calls.
      hub_name      The hub the JumpStart half listed.
      sources       One entry per source with its candidate count, or its error text when
                    that source could not be listed. The other source is still returned. The
                    JumpStart entry also carries `documents`: how many model documents came
                    from Search and how many from DescribeHubContent, plus `skipped` and a
                    `warning` text when more public hub models than DESCRIBE_FALLBACK_LIMIT
                    were left unread after a failed or partial Search.
      candidates    One record per model, every record with the fields of RECORD_FIELDS:
                    source, model_id, invocation_id, model_name, provider, license,
                    fine_tunable, size, size_bucket, and card. `fine_tunable` is the Hub
                    document field `SupportedCustomizationTechniques` when the document was
                    read and has the field: true with a technique, false when empty. When
                    the field is absent, the read failed, or no document was read, it is
                    whether the hub tags the model `@capability:customization`. A Bedrock
                    record is null.
                    The `card` holds the fields that apply to one source alone. JumpStart:
                    hub_name, version, tasks, input_modalities and output_modalities (the
                    hub's modality keywords), recipes (the techniques of RECIPE_TECHNIQUES
                    the hub publishes), framework, context_window, description,
                    original_creation_time (the ListHubContents OriginalCreationTime as ISO
                    8601, the date rank_by_proximity.py orders ties by), and hub_document (the
                    facts of hub_model_facts.py: customization_techniques,
                    quality_benchmarks, hostable, default_inference_instance_type,
                    hosting_benchmarks, and read_error). Bedrock: route,
                    inference_profile_ids, input_modalities, output_modalities, streaming,
                    customizations_supported (Bedrock-side customization as the API lists
                    it, not this skill's fine-tuning), and facts (the model's row of
                    bedrock-model-facts.md: tasks, size, context_window, license,
                    model_type, languages, description; null when the table has no row). A Bedrock
                    record's size, size_bucket, and license come from that row.
                    references/unified-catalog.md says how the agent reads them.
      excluded      The Bedrock models the account cannot call for text generation, each
                    with model_id and reason (from get_bedrock_candidates.py).

    With --compact, stdout instead contains source counts plus a small `models` display index.
    Exact matching model names from the two sources become one entry, and so do a hub id and
    a Bedrock id of one row of references/benchmarks/model-ids.md (the grouping of
    build_shortlist_table.py). The entry carries `model_name` and `provider` (the Bedrock
    record's when the model has one, else the hub record's), the sources in `available_on`,
    and the `fine_tunable` value of its JumpStart record. build_shortlist_table.py resolves
    the exact `model_name` against the saved catalog, so the ids stay in the full catalog.
    With --output-file, the complete object above is written to that path so later filtering
    and handoff do not call the AWS APIs again.

    The JumpStart half lists every model of the hub with ListHubContents, fine-tunable or
    deploy-only, applies --constraint on the search keywords (after one document read for a
    keyword-capped model), and reads license, size, provider, tasks, and fine-tuning recipes
    from the keywords. Each surviving record then carries the Hub document fields of
    hub_model_facts.py for its listed version, read once per model from one paged
    Search(Resource="HubContent") on SageMakerPublicHub or from DescribeHubContent, under the
    read budget of _HubDocuments. Filter first, then describe: a model Search does not index
    costs one DescribeHubContent read, so pass the user's constraints or --describe none when
    the user only wants to look at the list. The Bedrock half is get_bedrock_candidates.py
    joined with bedrock-model-facts.md and filtered on the same constraints. The script makes
    read-only calls and never invokes a model.

Exit code:
    0 when at least one source was listed, 1 when both failed or the arguments are wrong.

Dependencies: boto3 and botocore, which the SageMaker Python SDK installs.
"""

import concurrent.futures
import glob
import json
import os
import re
import signal
import subprocess
import sys
import time
import uuid
from contextlib import contextmanager
from typing import Any, Dict, List, Tuple

import boto3
import botocore.exceptions

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import get_bedrock_candidates as bedrock  # noqa: E402
from filter_deployable_models import matches  # noqa: E402
from get_deployable_models import (  # noqa: E402
    KEYWORD_CAP,
    SUPPORTED_CUSTOMIZATION_TECHNIQUES,
    normalize_hub_content,
    normalize_size_bucket,
)
from hub_model_facts import (  # noqa: E402
    RETRY_CONFIG,
    document_facts,
    failed_facts,
    fine_tunable,
    read_model_document,
    read_model_facts,
)
from search_deployable_models import (  # noqa: E402
    PUBLIC_HUB_NAME,
    ConstraintValidationError,
    SearchAdapterError,
    parse_constraints,
    preflight_constraint_values,
    search_deployable_models,
)
from shortlist_tables import load_bedrock_facts, read_identities  # noqa: E402

os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")

USAGE = (
    "Usage: python get_catalog.py <hub-name> [region] "
    "[--source jumpstart|bedrock|all] [--constraint key:value ...] "
    "[--describe filtered|none] [--describe-limit N] [--compact] [--output-file path] "
    "[--background]"
)
DESCRIBE_MODES = ("filtered", "none")
NO_REGION_ERROR = "Error: No AWS region configured. Pass a region or set AWS_DEFAULT_REGION."
SOURCES = ("jumpstart", "bedrock")
# Constraint keys gated by the producer contract before the list call. Language
# is the one key whose two-letter requests substring-match the wrong documents.
CATALOG_PREFLIGHT_KEYS = ("language",)
JUMPSTART = "jumpstart"
BEDROCK = "bedrock"
READ_SEARCH = "search"
READ_DESCRIBE = "describe"
READ_SKIPPED = "skipped"
# Measured against SageMakerPublicHub (766 models) in us-west-2, not a published quota, so this can
# change: DescribeHubContent accepted a burst of about 200 calls, then about 10 per second, so 8
# readers took 61 s to 76 s for the hub and more readers added throttled calls, not speed.
DOCUMENT_READ_WORKERS = 8
# The default of --describe-limit: the most public hub models read with DescribeHubContent after a
# failed or partial Search. About 200 reads stay inside the measured burst and keep the fallback
# bounded for hosts with command time limits. A runtime without a command cap can pass a higher
# limit.
DESCRIBE_FALLBACK_LIMIT = 200
RECIPE_PREFIX = "@recipe:finetuning_"
RECIPE_TECHNIQUES = SUPPORTED_CUSTOMIZATION_TECHNIQUES
REFERENCES_PATH = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "references"
)
MODEL_IDS_PATH = os.path.join(REFERENCES_PATH, "benchmarks", "model-ids.md")
RECORD_FIELDS = (
    "source",
    "model_id",
    "invocation_id",
    "model_name",
    "provider",
    "license",
    "fine_tunable",
    "size",
    "size_bucket",
    "card",
)


def _keyword_values(keywords, prefix):
    """Every value of the hub keywords that start with `prefix`, in hub order."""
    return [keyword.split(":", 1)[1] for keyword in keywords if keyword.startswith(prefix)]


def _first_keyword(keywords, prefix):
    values = _keyword_values(keywords, prefix)
    return values[0] if values else None


def normalize_license(value):
    """One filter value for equivalent case, space, underscore, and hyphen spellings."""
    if not isinstance(value, str) or not value.strip():
        return None
    return re.sub(r"[\s_-]+", "-", value.strip().casefold())


def recipe_techniques(keywords):
    """The fine-tuning techniques the hub's recipe keywords name, in the skill's order."""
    found = {
        keyword[len(RECIPE_PREFIX) :].split("_")[0]
        for keyword in keywords
        if keyword.startswith(RECIPE_PREFIX)
    }
    return [technique for technique in RECIPE_TECHNIQUES if technique in found]


def list_hub_models(sm_client, hub_name):
    """Every HubContentSummary of type Model in the hub, across every page."""
    contents = []
    params = {"HubName": hub_name, "HubContentType": "Model", "MaxResults": 100}
    while True:
        response = sm_client.list_hub_contents(**params)
        contents.extend(response.get("HubContentSummaries", []))
        next_token = response.get("NextToken")
        if not next_token:
            return contents
        params = {**params, "NextToken": next_token}


def fine_tunable_from(hub_document, tagged):
    """The Hub document answer when the field exists, else the hub's customization tag.

    A document with the field but no technique is `false` even when the tag is present: the
    document is the newer, more specific source. Without the field, the tag says whether an
    AWS-tested customization path exists, which is what this skill fine-tunes through.
    `tagged` is normalize_hub_content's `customization_capable`: the `@capability:customization`
    keyword, or `customization` in the document's `Capabilities` when the summary carries the
    document, so a keyword-capped model that lost the keyword still answers from its document.
    """
    answer = fine_tunable(hub_document) if hub_document is not None else None
    if answer is not None:
        return answer
    return bool(tagged)


def jumpstart_record(summary, hub_name, hub_document=None):
    """One unified record for a hub model, fine-tunable or deploy-only.

    `summary` is the ListHubContents summary, with a `HubContentDocument` string added when the
    document was read for the model (jumpstart_records does this for a keyword-capped model).
    `hub_document` is the facts object of hub_model_facts.read_model_facts for the model's
    listed version, or None when the document was not read.
    """
    keywords = summary.get("HubContentSearchKeywords", [])
    # The normalized shape reads each field from its keyword, else from the document when the
    # summary carries one, so a keyword-capped model shows the values it was filtered on.
    normalized = normalize_hub_content(summary)
    size = normalized.get("size_raw")
    model_id = summary.get("HubContentName") or ""
    return {
        "source": JUMPSTART,
        "model_id": model_id,
        "invocation_id": None,
        "model_name": summary.get("HubContentDisplayName") or model_id,
        "provider": normalized.get("provider") or "",
        "license": normalize_license(normalized.get("license")),
        "fine_tunable": fine_tunable_from(hub_document, normalized.get("customization_capable")),
        "size": size,
        "size_bucket": normalize_size_bucket(size),
        "card": {
            "hub_name": hub_name,
            "version": summary.get("HubContentVersion"),
            "tasks": normalized.get("tasks") or [],
            "input_modalities": normalized.get("input_modalities") or [],
            "output_modalities": normalized.get("output_modalities") or [],
            "recipes": recipe_techniques(keywords),
            "framework": normalized.get("framework") or _first_keyword(keywords, "@framework:"),
            "context_window": normalized.get("context_window"),
            "description": summary.get("HubContentDescription") or "",
            "original_creation_time": _iso_time(summary.get("OriginalCreationTime")),
            "hub_document": hub_document,
        },
    }


def _iso_time(value):
    """The hub's model-level catalog date as an ISO 8601 string, or None when the summary has none."""
    if value is None:
        return None
    return value.isoformat() if hasattr(value, "isoformat") else str(value)


def _model_name(summary):
    return summary.get("HubContentName") or ""


def _is_capped(summary):
    return len(summary.get("HubContentSearchKeywords", [])) >= KEYWORD_CAP


def search_hub_documents(sm_client, hub_name):
    """The Search records of the hub's models by name and None, or None and the error text when Search failed.

    Search indexes one document per public hub model, its latestSupported version, the version
    ListHubContents lists on that hub, and the record carries that version's
    `HubContentDocument` (on the live hub every Search document equaled the DescribeHubContent
    document of the listed version, byte for byte). `searched_document` still compares the
    version of each record with the listing, so a change of the index costs DescribeHubContent
    reads, not a wrong document. The pager of search_deployable_models.py runs the query and
    gates the SDK version. A name that repeats across pages keeps its first record. A denied or
    failed Search, an old SDK, or a malformed response gives None and the error text, which
    _HubDocuments reports once with the reads it costs.
    """
    expression = {
        "Operator": "And",
        "Filters": [
            {"Name": "HubName", "Operator": "Equals", "Value": hub_name},
            {"Name": "HubContentType", "Operator": "Equals", "Value": "Model"},
        ],
    }
    try:
        records = search_deployable_models(
            hub_name, {}, [], sm_client=sm_client, expression=expression, normalize=dict
        )
    except SearchAdapterError as error:
        return None, str(error)
    by_name: Dict[str, Any] = {}
    for record in records:
        by_name.setdefault(record.get("HubContentName") or "", record)
    return by_name, None


def searched_document(search_records, summary):
    """The Search record that carries the document of a listed model at its listed version, or None."""
    record = search_records.get(summary.get("HubContentName") or "")
    if record is None or record.get("HubContentVersion") != summary.get("HubContentVersion"):
        return None
    document = record.get("HubContentDocument")
    return record if isinstance(document, str) and document else None


def describe_documents(sm_client, hub_name, summaries):
    """The facts of each summary's listed version by model name, from one DescribeHubContent read each.

    The reads run DOCUMENT_READ_WORKERS at a time on the one client (a botocore client is thread
    safe). A failed read gives `failed_facts`, so one unreadable model does not hide the hub.
    """
    if not summaries:
        return {}

    def read_facts(summary):
        return read_model_facts(
            sm_client,
            hub_name,
            summary.get("HubContentName") or "",
            summary.get("HubContentVersion"),
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=DOCUMENT_READ_WORKERS) as executor:
        facts = list(executor.map(read_facts, summaries))
    return {summary.get("HubContentName") or "": fact for summary, fact in zip(summaries, facts)}


class _HubDocuments:
    """The Hub document facts of one hub's models, each read once.

    On the public hub a model's facts come from its Search record when the record carries the
    listed version's document (`search_records`, from search_hub_documents, or None after a
    failed Search). Every other model is read with DescribeHubContent, the pre-filter reads of
    keyword-capped models included, under one budget: after a failed or partial public hub Search,
    the reads stop at `describe_limit` (DESCRIBE_FALLBACK_LIMIT, or --describe-limit). `facts`
    holds the facts object of each model read so far by name, and `read_by` names the read that
    supplied it: READ_SEARCH, READ_DESCRIBE, or READ_SKIPPED for a public hub model left unread
    above the limit, whose reason `warning` holds. `search_error` is the text of a failed Search,
    for the one warning line.
    """

    def __init__(
        self,
        sm_client,
        hub_name,
        search_records,
        search_error=None,
        describe_limit=DESCRIBE_FALLBACK_LIMIT,
    ):
        self.sm_client = sm_client
        self.hub_name = hub_name
        self.search_records = search_records
        self.search_error = search_error
        self.describe_limit = describe_limit
        self.facts = {}
        self.read_by = {}
        self.warning = None

    def with_document(self, summary, listed):
        """The keyword-capped summary with its document text, read now from Search or DescribeHubContent.

        The document stays on the summary, so the filter and `jumpstart_record` read the fields
        the keyword cap dropped. Its facts serve the describe step, so the model costs one read.
        `listed` is the count of listed models, for the budget: a capped model of the public hub
        above the limit of DescribeHubContent reads is not read, and is filtered on its keywords.
        """
        name = _model_name(summary)
        record = searched_document(self.search_records or {}, summary)
        if record is not None:
            self._keep(name, document_facts(record), READ_SEARCH)
            return {**summary, "HubContentDocument": record["HubContentDocument"]}
        if self._over_budget(1, listed):
            self._keep(name, failed_facts(self.warning), READ_SKIPPED)
            return summary
        version = summary.get("HubContentVersion")
        document_text, facts = read_model_document(self.sm_client, self.hub_name, name, version)
        self._keep(name, facts, READ_DESCRIBE)
        return (
            summary if document_text is None else {**summary, "HubContentDocument": document_text}
        )

    def read_facts(self, summaries):
        """Read the facts of every summary not read yet.

        A Search record with the listed version's document answers with no call. The rest are
        read with DescribeHubContent, DOCUMENT_READ_WORKERS at a time, unless more than
        DESCRIBE_FALLBACK_LIMIT public hub models would be read: then none is read, each carries
        the reason as `read_error`, and the reason is reported on stderr and under `warning`.
        """
        missing = []
        for summary in summaries:
            name = _model_name(summary)
            if name in self.facts:
                continue
            record = searched_document(self.search_records or {}, summary)
            if record is not None:
                self._keep(name, document_facts(record), READ_SEARCH)
            else:
                missing.append(summary)
        self._describe(missing, summaries)

    def _describe(self, missing, summaries):
        if not missing:
            return
        if self._over_budget(len(missing), len(summaries)):
            for summary in missing:
                self._keep(_model_name(summary), failed_facts(self.warning), READ_SKIPPED)
            return
        if self.hub_name == PUBLIC_HUB_NAME:
            outcome = self._outcome(len(summaries))
            reads = f"reading {len(missing)} with DescribeHubContent instead"
            print(f"Warning: Search of {self.hub_name} {outcome}, {reads}", file=sys.stderr)
        for name, facts in describe_documents(self.sm_client, self.hub_name, missing).items():
            self._keep(name, facts, READ_DESCRIBE)

    def _over_budget(self, wanted, listed):
        """Whether `wanted` more DescribeHubContent reads of the public hub pass `describe_limit`.

        A private hub has no Search, so every model is read with no message. On the public hub,
        after a failed or partial Search, the reads made so far plus `wanted` stay at or under the
        limit, or none of the `wanted` is made and `warning` names the bounded fallback. The reason
        is printed once.
        """
        if self.hub_name != PUBLIC_HUB_NAME:
            return False
        described = sum(1 for read in self.read_by.values() if read == READ_DESCRIBE)
        if described + wanted <= self.describe_limit:
            return False
        if self.warning is None:
            self.warning = (
                f"Search of {self.hub_name} {self._outcome(listed)}, and the models left are more than the "
                f"{self.describe_limit} DescribeHubContent reads the fallback allows (--describe-limit), so the Hub "
                "document fields of those models were not read"
            )
            print(f"Warning: {self.warning}", file=sys.stderr)
        return True

    def _outcome(self, listed):
        """What the public hub Search gave: the failure text, or the count of listed documents it returned."""
        if self.search_records is None:
            return f"failed ({self.search_error})"
        from_search = sum(1 for read in self.read_by.values() if read == READ_SEARCH)
        return f"returned the listed document of {from_search} of {listed} models"

    def _keep(self, name, facts, read):
        self.facts[name] = facts
        self.read_by[name] = read

    def counts(self, summaries):
        """The documents of `summaries` per read: `search` and `describe`, plus `skipped` and `warning` after a skip."""
        reads = [self.read_by.get(_model_name(summary)) for summary in summaries]
        counts: Dict[Any, Any] = {read: reads.count(read) for read in (READ_SEARCH, READ_DESCRIBE)}
        if READ_SKIPPED in reads:
            counts[READ_SKIPPED] = reads.count(READ_SKIPPED)
            counts["warning"] = self.warning
        return counts


def jumpstart_records(
    sm_client, hub_name, constraints=None, describe="filtered", limit=DESCRIBE_FALLBACK_LIMIT
):
    """The hub models that pass `constraints`, as unified records in hub order, and the documents per read.

    `constraints` is the normalized dict of filter_deployable_models (size, license,
    language, context_window, data_type, modalities, model_type, provider,
    customization_technique), or None for every model. Filtering reads the ListHubContents keywords only, so one paginated list call
    serves the whole hub.

    A summary with KEYWORD_CAP keywords may have lost `@model-size:`, `@context-window:`,
    `@license:`, `@provider:`, or some `@language:` keywords to the Hub's cap, and
    `matches` excludes a model that lacks a filtered field. So under a constraint, such a
    summary's document is read first and the filter runs on the summary normalized with the
    document, the way the deployment path's Search results are. An uncapped summary is
    filtered on its keywords alone. A capped model's document, once read, also stays on the
    summary the record is built from, so its `fine_tunable` tag fallback and its record fields
    can use the document's `Capabilities` where the cap evicted the `@capability:customization`
    keyword.

    A `customization_technique` constraint reads every summary's document before the filter,
    the way a capped summary is read: the filter then runs on the document's top-level
    `SupportedCustomizationTechniques`, which wins over the `@recipe:` keywords when the two
    differ. Those reads serve the describe step too, so the model still costs one read.

    With `describe="filtered"`, each surviving record then carries the Hub facts of
    hub_model_facts.py for its listed version. A failed read leaves
    `card.hub_document.read_error` set, so one unreadable model does not hide the hub. With
    `describe="none"`, no document is read for an uncapped model and `card.hub_document` is
    None, and a capped model under a constraint is read with DescribeHubContent alone.

    _HubDocuments reads each document once: from one paged Search on SageMakerPublicHub with
    `describe="filtered"`, else with DescribeHubContent, under the `limit` budget
    (--describe-limit). The second value counts the documents per read, `search` and `describe`,
    plus `skipped` and the `warning` text when the public hub fallback was above the limit.
    """
    summaries = list_hub_models(sm_client, hub_name)
    reads_capped_first = bool(constraints) or describe == "filtered"
    # The technique field lives in the document only; a recipe keyword can be stale.
    reads_every_document = bool(constraints and "customization_technique" in constraints)
    search_records, search_error = None, None
    if hub_name == PUBLIC_HUB_NAME and (describe == "filtered" or reads_every_document):
        search_records, search_error = search_hub_documents(sm_client, hub_name)
    documents = _HubDocuments(sm_client, hub_name, search_records, search_error, limit)
    kept = []
    for summary in summaries:
        if reads_every_document or (reads_capped_first and _is_capped(summary)):
            summary = documents.with_document(summary, len(summaries))
        if constraints and not matches(normalize_hub_content(summary), constraints):
            continue
        kept.append(summary)
    if describe == "filtered":
        documents.read_facts(kept)
    records = [
        jumpstart_record(summary, hub_name, documents.facts.get(_model_name(summary)))
        for summary in kept
    ]
    return records, documents.counts(kept)


def describe_mode(describe):
    """The describe mode of `describe`: the string itself, or the first item of a (mode, limit) pair."""
    return describe[0] if isinstance(describe, tuple) else describe


def describe_limit(describe):
    """The DescribeHubContent read limit of `describe`: the second item of a (mode, limit) pair, else the default."""
    return describe[1] if isinstance(describe, tuple) else DESCRIBE_FALLBACK_LIMIT


def jumpstart_source(records, reads):
    """The `sources.jumpstart` entry: the record count, the documents per read, and the warning of a skip."""
    source = {
        "count": len(records),
        "documents": {key: value for key, value in reads.items() if key != "warning"},
    }
    if "warning" in reads:
        source["warning"] = reads["warning"]
    return source


def bedrock_filter_shape(record):
    """The record of a Bedrock model in the normalized shape filter_deployable_models.matches reads.

    The API fields (modalities, provider) come from the record; size, context window,
    license, model type, and languages come from `card.facts`, the row of
    references/bedrock-model-facts.md. A field with no fact is absent, so a constraint on it
    excludes the model, as it excludes a hub model that lacks the keyword.
    """
    card = record["card"]
    facts = card.get("facts") or {}
    shape = {
        "name": record["model_id"],
        "provider": record["provider"].lower() or None,
        "input_modalities": [value.lower() for value in card.get("input_modalities", [])],
        "output_modalities": [value.lower() for value in card.get("output_modalities", [])],
        "data_types": ["text"],
    }
    if facts.get("languages"):
        shape["languages"] = list(facts["languages"])
    for field in ("context_window", "license", "model_type"):
        if facts.get(field):
            shape[field] = facts[field]
    if facts.get("size"):
        # The size filter reads the canonical bucket, as normalize_hub_content stores it.
        shape["size_raw"] = facts["size"]
        shape["size"] = normalize_size_bucket(facts["size"])
    if "image" in shape["input_modalities"]:
        shape["data_types"].append("multimodal")
    return {key: value for key, value in shape.items() if value is not None}


def bedrock_record(candidate, facts=None):
    """One unified record for a candidate of get_bedrock_candidates.py.

    `facts` is the model's row of references/bedrock-model-facts.md (shortlist_tables
    .read_bedrock_facts), or None when the table has no row: the seven fact fields are then
    null and `card.facts` is None.
    """
    size = (facts or {}).get("size")
    return {
        "source": BEDROCK,
        "model_id": candidate["model_id"],
        "invocation_id": candidate["invocation_id"],
        "model_name": candidate.get("model_name") or candidate["model_id"],
        "provider": candidate.get("provider") or "",
        # Bedrock publishes no license keyword; the facts table names the license, and the
        # provider's terms apply on the first call either way.
        "license": normalize_license((facts or {}).get("license")),
        # The Hub field that answers fine-tunability describes a hub model, not a Bedrock route.
        "fine_tunable": None,
        "size": size,
        "size_bucket": normalize_size_bucket(size),
        "card": {
            "route": candidate.get("route"),
            "inference_profile_ids": list(candidate.get("inference_profile_ids", [])),
            "input_modalities": list(candidate.get("input_modalities", [])),
            "output_modalities": list(candidate.get("output_modalities", [])),
            "streaming": bool(candidate.get("streaming", False)),
            # Bedrock-side customization (not this skill's fine-tuning), as the API lists it.
            "customizations_supported": list(candidate.get("customizations_supported", [])),
            "facts": None if facts is None else dict(facts),
        },
    }


def bedrock_records(bedrock_client, region, constraints=None, facts=None):
    """The Bedrock candidates as unified records, the excluded list the Bedrock script reports,
    and the count of candidates a constraint removed.

    `facts` is the whole facts table ({model id: facts}); each record gets its row. With
    `constraints`, a record stays only when its filter shape matches, so the Bedrock half
    answers the same constraints as the JumpStart half.
    """
    result = bedrock.select_candidates(bedrock.list_catalog(bedrock_client), region)
    facts = facts or {}
    records = [
        bedrock_record(candidate, facts.get(candidate["model_id"]))
        for candidate in result["candidates"]
    ]
    if constraints:
        kept = [record for record in records if matches(bedrock_filter_shape(record), constraints)]
        return kept, result["excluded"], len(records) - len(kept)
    return records, result["excluded"], 0


def _error_text(error):
    if isinstance(error, botocore.exceptions.ClientError):
        code = error.response["Error"]["Code"]
        message = error.response["Error"]["Message"]
        return f"AWS API call failed ({code}): {message}"
    if isinstance(error, botocore.exceptions.NoCredentialsError):
        return "No AWS credentials found. Configure credentials via 'aws configure' or environment variables."
    return str(error)


# The failures a source can hit at client creation or on its first call: the service said no,
# the network did not answer, the region is not one, or credentials are missing, partial, or
# could not be loaded (credential_process, SSO, token refresh). ParamValidationError and the
# other BotoCoreError subclasses that mean a bug in this script stay out, so they propagate.
AWS_SOURCE_ERRORS = (
    botocore.exceptions.ClientError,
    botocore.exceptions.ConnectionError,
    botocore.exceptions.HTTPClientError,
    botocore.exceptions.InvalidRegionError,
    botocore.exceptions.NoCredentialsError,
    botocore.exceptions.PartialCredentialsError,
    botocore.exceptions.CredentialRetrievalError,
    botocore.exceptions.SSOError,
    botocore.exceptions.TokenRetrievalError,
)


def build_catalog(
    session,
    hub_name,
    region,
    sources=SOURCES,
    constraints=None,
    describe="filtered",
    bedrock_facts=None,
):
    """Enumerate the requested sources and merge them into one catalog object.

    A source that fails is reported under `sources[<name>]["error"]` and the other source
    is still returned, so a missing Bedrock permission does not hide the hub. `constraints`
    narrows the JumpStart half before any document read and the Bedrock half through the
    facts of `bedrock_facts` (references/bedrock-model-facts.md, loaded by main; None reads
    the bundled table), and is echoed in the output so the reader knows what was applied.
    `sources.bedrock.filtered_out` counts the callable Bedrock models the constraints removed.
    `describe` is the describe mode, or a (mode, limit) pair with the --describe-limit value.
    """
    facts_error = None
    if BEDROCK in sources and bedrock_facts is None:
        try:
            bedrock_facts = load_bedrock_facts(REFERENCES_PATH)
        except (OSError, ValueError) as error:
            facts_error = f"references/bedrock-model-facts.md could not be read: {error}"
    catalog = {
        "region": region,
        "hub_name": hub_name,
        "constraints": constraints or {},
        "sources": {},
        "candidates": [],
        "excluded": [],
    }
    if JUMPSTART in sources:
        try:
            records, reads = jumpstart_records(
                session.client("sagemaker", region_name=region, config=RETRY_CONFIG),
                hub_name,
                constraints=constraints,
                describe=describe_mode(describe),
                limit=describe_limit(describe),
            )
            catalog["candidates"].extend(records)
            catalog["sources"][JUMPSTART] = jumpstart_source(records, reads)
        except AWS_SOURCE_ERRORS as error:
            catalog["sources"][JUMPSTART] = {"count": 0, "error": _error_text(error)}
    if BEDROCK in sources and facts_error is not None:
        catalog["sources"][BEDROCK] = {"count": 0, "error": facts_error}
    elif BEDROCK in sources:
        try:
            records, excluded, filtered_out = bedrock_records(
                session.client("bedrock", region_name=region),
                region,
                constraints=constraints,
                facts=bedrock_facts,
            )
            catalog["candidates"].extend(records)
            catalog["excluded"].extend(excluded)
            catalog["sources"][BEDROCK] = {"count": len(records), "filtered_out": filtered_out}
        except (*AWS_SOURCE_ERRORS, bedrock.MissingOperationError) as error:
            catalog["sources"][BEDROCK] = {"count": 0, "error": _error_text(error)}
    catalog["candidates"].sort(
        key=lambda record: (
            record["source"],
            record["provider"].lower(),
            record["model_name"].lower(),
            record["model_id"],
        )
    )
    return catalog


def _display_key(record):
    """Conservative display identity: provider plus normalized model display name."""
    provider = re.sub(r"[^a-z0-9]+", "", str(record.get("provider") or "").casefold())
    name = re.sub(r"[^a-z0-9]+", "", str(record.get("model_name") or "").casefold())
    return provider, name


def _merge_mapped(buckets, identities):
    """The display buckets, with the buckets that the id map names as one model merged.

    `identities` maps a hub id or a Bedrock model id to the name of its id-map row. A display
    bucket whose records name two rows stays as it is.
    """
    merged: Dict[Any, List[Any]] = {}
    for key, records in buckets.items():
        names = {
            identities[record["model_id"]] for record in records if record["model_id"] in identities
        }
        merge_key = ("map", names.pop()) if len(names) == 1 else ("display", key)
        merged.setdefault(merge_key, []).extend(records)
    return merged


def model_groups(catalog, identities=None):
    """The catalog records grouped by model identity: one list per unique model.

    Records of two sources with one display key are one model, and so are records whose ids
    share one row of the id map (`identities`, see build_shortlist_table.py). Two records of
    one source in one group are ambiguous, so each stays its own group.
    """
    buckets: Dict[Any, List[Any]] = {}
    for record in catalog["candidates"]:
        buckets.setdefault(_display_key(record), []).append(record)
    if identities:
        buckets = _merge_mapped(buckets, identities)
    groups: List[Any] = []
    for records in buckets.values():
        source_counts = {
            source: sum(record["source"] == source for record in records) for source in SOURCES
        }
        if any(count > 1 for count in source_counts.values()):
            groups.extend([record] for record in records)
            continue
        groups.append(records)
    return groups


def display_record(records):
    """The record whose `model_name` and `provider` a group shows.

    Bedrock publishes a display name and a provider (`Qwen3 32B (dense)`, `Amazon`). A hub
    summary carries the keyword spelling (`Qwen3-32B`, `nova`), so a group with a Bedrock
    record shows the Bedrock fields.
    """
    return next((record for record in records if record["source"] == BEDROCK), records[0])


def _compact_entry(records):
    hub_record = next((record for record in records if record["source"] == JUMPSTART), None)
    display = display_record(records)
    return {
        "model_name": display["model_name"],
        "provider": display["provider"],
        "available_on": [record["source"] for record in records],
        "fine_tunable": None if hub_record is None else hub_record["fine_tunable"],
    }


def model_identities(path=MODEL_IDS_PATH):
    """The id map of model-ids.md, or an empty map when the file is absent or malformed.

    The compact index is a display aid, so a missing map costs the id-map grouping and
    nothing else. build_shortlist_table.py refuses a malformed map.
    """
    try:
        with open(path, encoding="utf-8") as handle:
            return read_identities(handle.read())
    except (OSError, ValueError):
        return {}


def compact_catalog(catalog, identities=None):
    """Return a small display index of unambiguous cross-source matches and id-map matches."""
    if identities is None:
        identities = model_identities()
    models = [_compact_entry(records) for records in model_groups(catalog, identities)]
    return {
        "region": catalog["region"],
        "hub_name": catalog["hub_name"],
        "sources": catalog["sources"],
        "raw_candidate_count": len(catalog["candidates"]),
        "models": models,
    }


def parse_output_args(args):
    """Remove output-only options, returning (catalog args, compact, output file)."""
    remaining = []
    compact = False
    output_file = None
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--compact":
            compact = True
            index += 1
            continue
        if arg == "--output-file":
            if output_file is not None or index + 1 >= len(args):
                return None
            output_file = args[index + 1]
            index += 2
            continue
        remaining.append(arg)
        index += 1
    return remaining, compact, output_file


def parse_args(args):
    """Return (hub_name, region, sources, raw constraints, (describe mode, describe limit)) or None when wrong."""
    positional = []
    sources: Tuple[str, ...] = SOURCES
    raw_constraints = []
    describe = "filtered"
    limit = DESCRIBE_FALLBACK_LIMIT
    index = 0
    while index < len(args):
        arg = args[index]
        if arg == "--source":
            if index + 1 >= len(args):
                return None
            choice = args[index + 1].lower()
            if choice == "all":
                sources = SOURCES
            elif choice in SOURCES:
                sources = (choice,)
            else:
                return None
            index += 2
            continue
        if arg == "--constraint":
            if index + 1 >= len(args):
                return None
            raw_constraints.append(args[index + 1])
            index += 2
            continue
        if arg == "--describe":
            if index + 1 >= len(args) or args[index + 1].lower() not in DESCRIBE_MODES:
                return None
            describe = args[index + 1].lower()
            index += 2
            continue
        if arg == "--describe-limit":
            if index + 1 >= len(args) or not args[index + 1].isdigit():
                return None
            limit = int(args[index + 1])
            index += 2
            continue
        if arg.startswith("-"):
            return None
        positional.append(arg)
        index += 1
    if not 1 <= len(positional) <= 2:
        return None
    return (
        positional[0],
        (positional[1] if len(positional) == 2 else None),
        sources,
        raw_constraints,
        (describe, limit),
    )


DONE_SUFFIX = ".done"
PID_SUFFIX = ".pid"
BACKGROUND_FLAG = "--background"
WORKER_FLAG = "--background-worker"
# A live process with a matching Linux start token keeps ownership without a time limit.
# When that identity is unavailable, fifteen minutes admits a degraded run but prevents a reused
# markerless PID from wedging the path indefinitely.
BACKGROUND_CLAIM_MAX_AGE_SECONDS = 15 * 60
IS_WINDOWS = os.name == "nt"
# A launcher holds the claim lock for one read of the PID record and one rename. The wait is
# longer than the owner probes of a slow Windows host, and it ends inside a command time limit.
CLAIM_LOCK_TIMEOUT_SECONDS = 30.0
CLAIM_LOCK_POLL_SECONDS = 0.05
PROCESS_QUERY_TIMEOUT_SECONDS = 10
PROCESS_LIST_ERROR_CHARS = 300
# The full path: a `tasklist` of the working directory or of PATH is not the system command.
WINDOWS_TASKLIST = os.path.join(
    os.environ.get("SystemRoot", r"C:\Windows"), "System32", "tasklist.exe"
)
# On Windows, a rename onto a file fails with PermissionError while a different process holds
# that file open. An open of a file during such a rename fails the same way. The launcher and the
# worker each read the PID record while the other one writes it. Each of the two calls thus tries
# again for this time.
FILE_RETRY_SECONDS = 2.0
FILE_RETRY_POLL_SECONDS = 0.01


class ClaimLockError(RuntimeError):
    """No claim lock in the wait time.

    Not an OSError: the handler of a file failure writes the PID record, and the process that
    holds the lock owns that record.
    """


class ProcessListError(RuntimeError):
    """`tasklist` gave no usable process list. The text holds its exit code and its output."""


def done_file(output_file):
    """The done marker path of an output file."""
    return str(output_file) + DONE_SUFFIX


def pid_file(output_file):
    """The persisted worker record path of an output file."""
    return str(output_file) + PID_SUFFIX


def with_file_retry(operation):
    """The result of a file call. On Windows, call again while a different process holds the file."""
    deadline = time.monotonic() + (FILE_RETRY_SECONDS if IS_WINDOWS else 0.0)
    while True:
        try:
            return operation()
        except PermissionError:
            if time.monotonic() >= deadline:
                raise
        time.sleep(FILE_RETRY_POLL_SECONDS)


def read_json_file(path):
    """One JSON object from path, or None when it is missing or incomplete."""

    def load():
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)

    try:
        value = with_file_retry(load)
    except (OSError, ValueError):
        return None
    return value if isinstance(value, dict) else None


def write_json_atomic(path, value, run_id):
    """Write one JSON object to a run-specific temporary path, then rename it."""
    temporary = f"{path}.{run_id}.tmp"
    try:
        descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
            json.dump(value, handle)
        with_file_retry(lambda: os.replace(temporary, path))
    except BaseException:
        try:
            os.remove(temporary)
        except FileNotFoundError:
            pass
        raise


def write_done_file(
    output_file, run_id, exit_code, candidates=None, signal_name=None, error_message=None
):
    """Atomically write the terminal state of one identified catalog run."""
    marker = {"run_id": run_id, "exit_code": exit_code}
    if candidates is not None:
        marker["candidates"] = candidates
    if signal_name is not None:
        marker["signal"] = signal_name
    if error_message is not None:
        marker["error"] = error_message
    write_json_atomic(done_file(output_file), marker, run_id)


def write_catalog_file(output_file, catalog, run_id, exit_code):
    """Write the catalog whole, then commit it and its done marker as one signal-safe state."""
    temporary = f"{output_file}.{run_id}.tmp"
    try:
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(catalog, handle)
        # On the Linux/Unix hosts that run this skill, defer SIGTERM/SIGINT across the two
        # renames. A pending signal then sees the matching success marker and cannot turn a
        # fully committed catalog into a failure. Other hosts keep the conservative fallback.
        old_mask = None
        if hasattr(signal, "pthread_sigmask"):
            old_mask = signal.pthread_sigmask(signal.SIG_BLOCK, {signal.SIGTERM, signal.SIGINT})
        try:
            with_file_retry(lambda: os.replace(temporary, output_file))
            write_done_file(output_file, run_id, exit_code, len(catalog["candidates"]))
        finally:
            if old_mask is not None:
                signal.pthread_sigmask(signal.SIG_SETMASK, old_mask)
    except BaseException:
        try:
            os.remove(temporary)
        except FileNotFoundError:
            pass
        raise


def background_paths(output_file):
    """The result and diagnostic files one output path owns (not its PID claim)."""
    output = str(output_file)
    marker = done_file(output)
    return (
        output,
        output + ".tmp",
        marker,
        marker + ".tmp",
        output + ".stdout",
        output + ".stderr",
    )


def result_temporary_paths(output_file):
    """Run-specific catalog and done-marker temporary files (not the PID-record temp)."""
    output = str(output_file)
    matches = glob.glob(glob.escape(output) + ".*.tmp")
    return tuple(path for path in matches if not path.startswith(pid_file(output) + "."))


def run_temporary_paths(output_file):
    """All run-specific temporary/claim files left by an interrupted older run."""
    patterns = (
        glob.escape(pid_file(output_file)) + ".*.tmp",
        glob.escape(pid_file(output_file)) + ".*.claim",
    )
    return (
        *result_temporary_paths(output_file),
        *(path for pattern in patterns for path in glob.glob(pattern)),
    )


def clear_background_results(output_file):
    """Clear completed/stale results only after this launcher owns the PID claim."""
    for stale in (*background_paths(output_file), *run_temporary_paths(output_file)):
        try:
            os.remove(stale)
        except FileNotFoundError:
            pass


def process_start_token(pid):
    """Linux process start ticks, which distinguish a worker from a reused PID; None elsewhere."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as handle:
            stat = handle.read()
    except OSError:
        return None
    # comm is parenthesized and can contain spaces; fields after its final ')' start at field 3.
    fields = stat[stat.rfind(")") + 2 :].split()
    return fields[19] if len(fields) > 19 else None  # field 22: starttime


def worker_record(output_file, run_id, raw_args, pid=None, launcher_pid=None):
    """The persisted identity and paths of one background run."""
    output = str(output_file)
    return {
        "run_id": run_id,
        "pid": pid,
        "pid_start_token": process_start_token(pid),
        "launcher_pid": launcher_pid,
        "launcher_start_token": process_start_token(launcher_pid),
        "started_at": time.time(),
        "ready": False,
        "arguments": list(raw_args),
        "output_file": output,
        "done_file": done_file(output),
        "pid_file": pid_file(output),
        "stdout_file": output + ".stdout",
        "stderr_file": output + ".stderr",
    }


def windows_process_ids():
    """The PID of each process that Windows lists, as bytes.

    `tasklist` prints one CSV row for each process, with the PID in the second field. A list
    without the row of this process is not usable.
    """
    command = [WINDOWS_TASKLIST, "/FO", "CSV", "/NH"]
    try:
        completed = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=PROCESS_QUERY_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise ProcessListError(f"`tasklist` did not run: {error}") from error
    rows = (line.split(b'","') for line in completed.stdout.splitlines())
    listed = {row[1] for row in rows if len(row) > 1}
    if str(os.getpid()).encode("ascii") not in listed:
        output = (completed.stdout + completed.stderr).decode("ascii", "replace").strip()
        raise ProcessListError(
            f"`tasklist` (exit code {completed.returncode}) listed no row of this process: "
            f"{output[:PROCESS_LIST_ERROR_CHARS]!r}"
        )
    return listed


def windows_process_alive(pid):
    """Whether Windows lists a process with this PID. A list that is not usable counts as live.

    `os.kill(pid, 0)` is no probe on Windows. Signal 0 is CTRL_C_EVENT there, and Python before
    3.12 ends the process when that event fails. A wrong `live` holds the output path until the
    claim expires. A wrong `dead` starts a second worker on a path in use.
    """
    try:
        return str(pid).encode("ascii") in windows_process_ids()
    except ProcessListError as error:
        print(f"Warning: {error}. PID {pid} counts as live.", file=sys.stderr)
        return True


def process_alive(pid, expected_start_token=None):
    """Whether PID is live and, when Linux exposes it, is the same process that claimed the path."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return False
    if IS_WINDOWS:
        return windows_process_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    except OverflowError:
        return False
    current_start_token = process_start_token(pid)
    return not (
        expected_start_token is not None
        and current_start_token is not None
        and current_start_token != expected_start_token
    )


def claim_started_at(output_file, record):
    """The record timestamp, or the PID file timestamp for a pre-revision record."""
    started_at = record.get("started_at")
    if isinstance(started_at, (int, float)) and not isinstance(started_at, bool):
        return float(started_at)
    try:
        return os.path.getmtime(pid_file(output_file))
    except OSError:
        return 0.0


def run_is_active(output_file, record):
    """Whether a claim has no terminal marker and still owns its identified process."""
    marker = read_json_file(done_file(output_file))
    if marker is not None and marker.get("run_id") == record.get("run_id"):
        return False
    age = max(0.0, time.time() - claim_started_at(output_file, record))
    for pid_key, token_key in (
        ("pid", "pid_start_token"),
        ("launcher_pid", "launcher_start_token"),
    ):
        pid = record.get(pid_key)
        expected_token = record.get(token_key)
        if not process_alive(pid, expected_token):
            continue
        # A matching Linux start token identifies the same process even during a degraded run
        # longer than the fallback age. Apply the age only when process identity is unavailable.
        if expected_token is not None and process_start_token(pid) == expected_token:
            return True
        if age <= BACKGROUND_CLAIM_MAX_AGE_SECONDS:
            return True
    return False


def open_claim_lock(path):
    """One try for the claim lock: its descriptor, or None while a different process holds it.

    The system releases the lock when the descriptor closes, also when the launcher dies. On
    Windows, the lock is the file: O_EXCL fails while the file exists, and O_TEMPORARY deletes
    the file at that close. Elsewhere, the lock is a POSIX record lock on the file, which
    excludes a different process and not a second thread of this one.
    """
    if IS_WINDOWS:
        try:
            return os.open(
                path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_TEMPORARY, 0o600  # type: ignore[attr-defined]
            )
        except (FileExistsError, PermissionError):
            # PermissionError: Windows did not delete the file of the last holder yet, or the
            # directory permits no file. The wait of claim_guard has a limit for the second case.
            return None
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    try:
        os.lockf(descriptor, os.F_TLOCK, 0)
    except (BlockingIOError, PermissionError):
        # POSIX permits EAGAIN or EACCES for a lock that a different process holds.
        os.close(descriptor)
        return None
    except OSError:
        os.close(descriptor)
        raise
    return descriptor


@contextmanager
def claim_guard(output_file):
    """Serialize claim/reclaim across processes. The system releases this lock if a launcher dies."""
    path = pid_file(output_file) + ".lock"
    deadline = time.monotonic() + CLAIM_LOCK_TIMEOUT_SECONDS
    descriptor = open_claim_lock(path)
    while descriptor is None:
        if time.monotonic() >= deadline:
            raise ClaimLockError(
                f"the claim lock {path} is not free after {CLAIM_LOCK_TIMEOUT_SECONDS:g} s. A launch of this "
                "output path holds the lock, the directory permits no lock file, or a system failure left the "
                "file. When no launch of this path runs, delete the file"
            )
        time.sleep(CLAIM_LOCK_POLL_SECONDS)
        descriptor = open_claim_lock(path)
    try:
        yield
    finally:
        os.close(descriptor)


def claim_background_run(output_file, run_id, raw_args):
    """Atomically replace an inactive claim, or return the active owner."""
    path = pid_file(output_file)
    record = worker_record(output_file, run_id, raw_args, launcher_pid=os.getpid())
    with claim_guard(output_file):
        existing = read_json_file(path)
        if existing is not None and run_is_active(output_file, existing):
            return None, existing
        # write_json_atomic publishes a complete record in one rename. No PID path is empty
        # between an old inactive owner and this one, and no second launcher can reclaim here.
        write_json_atomic(path, record, run_id)
        return record, None


def launcher_recorded_this_worker(record, run_id):
    """Whether the PID record holds the PID that the launcher recorded for this worker.

    On Windows, the Python of a virtual environment is a launcher that starts the interpreter as
    a child process. The recorded PID is then the PID of that launcher, and not the PID of this
    process. The run id alone thus names the worker there.
    """
    if record is None or record.get("run_id") != run_id:
        return False
    pid = record.get("pid")
    if IS_WINDOWS:
        return isinstance(pid, int) and not isinstance(pid, bool)
    return pid == os.getpid()


def mark_worker_ready(output_file, run_id, timeout=5.0):
    """Persist installed signal handlers after the launcher records this worker's PID."""
    path = pid_file(output_file)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = read_json_file(path)
        if launcher_recorded_this_worker(record, run_id):
            # Store the PID of this interpreter: the owner probe must find the process that reads the catalog.
            record.update({"pid": os.getpid(), "ready": True})
            write_json_atomic(path, record, run_id)
            return True
        time.sleep(0.02)
    return False


def wait_for_worker_ready(output_file, run_id, process, timeout=5.0):
    """Return the ready PID record, or None when startup exits or exceeds its short deadline."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        record = read_json_file(pid_file(output_file))
        if record is not None and record.get("run_id") == run_id and record.get("ready") is True:
            return record
        if process.poll() is not None:
            return None
        time.sleep(0.02)
    return None


def record_startup_failure(output_file, run_id, record, return_code):
    """Persist a child that exited before its signal-handler readiness handshake."""
    exit_code = return_code if isinstance(return_code, int) and return_code != 0 else 1
    record.update({"ready": False, "startup_exit_code": return_code})
    write_json_atomic(pid_file(output_file), record, run_id)
    if not done_matches(output_file, run_id):
        write_done_file(output_file, run_id, exit_code, error_message="worker exited before ready")
    return exit_code


def report_background_launch_error(output_file, run_id, record, error):
    """Return one structured launch failure and persist it when the output directory permits."""
    message = "Could not start background catalog: " + str(error)
    state = record or worker_record(output_file, run_id, [], launcher_pid=os.getpid())
    state["launcher_error"] = str(error)
    result = {"started": False, "error": message, **state}
    try:
        write_json_atomic(pid_file(output_file), state, run_id)
        if not done_matches(output_file, run_id):
            write_done_file(output_file, run_id, 1, error_message=message)
    except OSError as state_error:
        result["state_error"] = str(state_error)
    print(json.dumps(result), file=sys.stderr)
    return 1


def stop_detached_process(process):
    """Terminate and reap a worker whose launcher cannot persist its ownership record."""
    if process.poll() is not None:
        return
    process.terminate()
    try:
        process.wait(timeout=1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=1)


def start_background(raw_args, output_file):
    """Claim the output path, detach one worker, and return its persistent identity."""
    run_id = uuid.uuid4().hex
    record = None
    try:
        record, active = claim_background_run(output_file, run_id, raw_args)
        if active is not None:
            print(
                json.dumps({"started": False, "error": "catalog run already active", **active}),
                file=sys.stderr,
            )
            return 2
        clear_background_results(output_file)
        with open(record["stdout_file"], "w", encoding="utf-8") as stdout, open(
            record["stderr_file"], "w", encoding="utf-8"
        ) as stderr:
            process = subprocess.Popen(
                [sys.executable, os.path.abspath(__file__), *raw_args, f"{WORKER_FLAG}={run_id}"],
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                start_new_session=True,
                close_fds=True,
            )
    except ClaimLockError as error:
        message = "Could not start background catalog: " + str(error)
        print(json.dumps({"started": False, "error": message}), file=sys.stderr)
        return 1
    except OSError as error:
        return report_background_launch_error(output_file, run_id, record, error)

    record.update(
        {
            "pid": process.pid,
            "pid_start_token": process_start_token(process.pid),
            "launcher_pid": None,
            "launcher_start_token": None,
        }
    )
    try:
        write_json_atomic(pid_file(output_file), record, run_id)
    except OSError as error:
        stop_detached_process(process)
        return report_background_launch_error(output_file, run_id, record, error)

    ready_record = wait_for_worker_ready(output_file, run_id, process)
    if ready_record is None:
        return_code = process.poll()
        if return_code is not None:
            record_startup_failure(output_file, run_id, record, return_code)
            print(
                json.dumps({"started": False, "error": "worker exited before ready", **record}),
                file=sys.stderr,
            )
            return 1
        # Startup is slower than the short handshake wait, but the worker is alive. Return its
        # persisted not-ready state rather than killing healthy work; polling observes ready/done.
        ready_record = read_json_file(pid_file(output_file)) or record
    print(json.dumps({"started": True, **ready_record}))
    return 0


def done_matches(output_file, run_id):
    """Whether the output path has a terminal marker from this exact run."""
    marker = read_json_file(done_file(output_file))
    return marker is not None and marker.get("run_id") == run_id


def terminate_worker(output_file, run_id, signum):
    """Record a handled signal without ever marking a partial catalog successful."""
    exit_code = 128 + signum
    for temporary in (
        f"{output_file}.{run_id}.tmp",
        f"{done_file(output_file)}.{run_id}.tmp",
        f"{pid_file(output_file)}.{run_id}.tmp",
    ):
        try:
            os.remove(temporary)
        except FileNotFoundError:
            pass
    if not done_matches(output_file, run_id):
        write_done_file(output_file, run_id, exit_code, signal_name=signal.Signals(signum).name)
    return exit_code


def install_worker_signal_handlers(output_file, run_id):
    """Make SIGTERM and SIGINT terminal states; SIGKILL is detected from the persisted PID."""

    def handler(signum, _frame):
        exit_code = 128 + signum
        try:
            exit_code = terminate_worker(output_file, run_id, signum)
        finally:
            os._exit(exit_code)

    signal.signal(signal.SIGTERM, handler)
    signal.signal(signal.SIGINT, handler)


def prepare_foreground_output(output_file, run_id, raw_args):
    """Claim and clear a foreground output while no other identified process owns it."""
    with claim_guard(output_file):
        owner = read_json_file(pid_file(output_file))
        if (
            owner is not None
            and owner.get("run_id") != run_id
            and run_is_active(output_file, owner)
        ):
            return owner
        for stale in (
            str(output_file),
            str(output_file) + ".tmp",
            done_file(output_file),
            done_file(output_file) + ".tmp",
            *result_temporary_paths(output_file),
        ):
            try:
                os.remove(stale)
            except FileNotFoundError:
                pass
        current = worker_record(output_file, run_id, raw_args, pid=os.getpid())
        current["ready"] = True
        write_json_atomic(pid_file(output_file), current, run_id)
    return None


def foreground_claim_exit_code(output_file, run_id, raw_args):
    """Claim the output path of a foreground run: None, or the exit code after one error line."""
    try:
        owner = prepare_foreground_output(output_file, run_id, raw_args)
    except ClaimLockError as error:
        print(f"Error: Could not claim {output_file}: {error}", file=sys.stderr)
        return 1
    if owner is not None:
        print(json.dumps({"error": "catalog run already active", **owner}), file=sys.stderr)
        return 2
    return None


def run_catalog(raw_args, run_id):
    """Build and print one identified catalog in the foreground."""
    output_options = parse_output_args(raw_args)
    if output_options is None:
        print(USAGE, file=sys.stderr)
        return 1
    catalog_args, compact, output_file = output_options
    if output_file is not None:
        claim_exit_code = foreground_claim_exit_code(output_file, run_id, raw_args)
        if claim_exit_code is not None:
            return claim_exit_code
    parsed = parse_args(catalog_args)
    if parsed is None:
        print(USAGE, file=sys.stderr)
        return 1
    hub_name, region_arg, sources, raw_constraints, describe = parsed
    try:
        constraints = parse_constraints(raw_constraints) if raw_constraints else None
        # Ask about an ambiguous or unknown language before any Hub call, the
        # same gate the Search path applies. No catalog is loaded yet, so only
        # the key whose value space the contract fully describes is gated; a
        # license or provider spelling is still matched against the documents.
        # The contract is the public Hub's producer contract: a private hub has
        # none, so its values keep matching the keywords it carries, as before.
        if constraints and hub_name == PUBLIC_HUB_NAME:
            preflight_constraint_values(constraints, keys=CATALOG_PREFLIGHT_KEYS)
    except ConstraintValidationError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    try:
        session = boto3.Session(region_name=region_arg)
    except botocore.exceptions.BotoCoreError as error:
        print(f"Error: {_error_text(error)}", file=sys.stderr)
        return 1
    region = session.region_name
    if not region:
        print(NO_REGION_ERROR, file=sys.stderr)
        return 1
    catalog = build_catalog(
        session, hub_name, region, sources, constraints=constraints, describe=describe
    )
    failed = [name for name, status in catalog["sources"].items() if "error" in status]
    all_failed = len(failed) == len(catalog["sources"])
    exit_code = 1 if all_failed else 0
    if output_file is not None and not all_failed:
        try:
            write_catalog_file(output_file, catalog, run_id, exit_code)
        except OSError as error:
            print(f"Error: Could not write catalog to {output_file}: {error}", file=sys.stderr)
            return 1
    print(json.dumps(compact_catalog(catalog) if compact else catalog))
    for name in failed:
        print(f"Error: {name}: {catalog['sources'][name]['error']}", file=sys.stderr)
    return exit_code


def main(argv=None):
    """Run in the foreground, start one detached worker, or finish that identified worker."""
    raw_args = sys.argv[1:] if argv is None else list(argv)
    background = raw_args.count(BACKGROUND_FLAG)
    worker_args = [arg for arg in raw_args if arg.startswith(WORKER_FLAG + "=")]
    malformed_worker = WORKER_FLAG in raw_args or any(
        arg.startswith(WORKER_FLAG + "=") and not arg.split("=", 1)[1] for arg in raw_args
    )
    if background + len(worker_args) > 1 or malformed_worker:
        print(USAGE, file=sys.stderr)
        return 1
    worker_run_id = worker_args[0].split("=", 1)[1] if worker_args else None
    raw_args = [
        arg for arg in raw_args if arg != BACKGROUND_FLAG and not arg.startswith(WORKER_FLAG + "=")
    ]
    output_options = parse_output_args(raw_args)
    output_file = output_options[2] if output_options is not None else None
    if background:
        if output_file is None or parse_args(output_options[0]) is None:
            print(USAGE, file=sys.stderr)
            return 1
        return start_background(raw_args, output_file)
    run_id = worker_run_id or uuid.uuid4().hex
    if worker_run_id is not None and output_file is not None:
        install_worker_signal_handlers(output_file, run_id)
        if not mark_worker_ready(output_file, run_id):
            print(
                "Error: Background catalog PID record is missing or belongs to another run",
                file=sys.stderr,
            )
            write_done_file(
                output_file, run_id, 1, error_message="PID record missing or mismatched"
            )
            return 1
    exit_code = 1
    try:
        exit_code = run_catalog(raw_args, run_id)
        return exit_code
    finally:
        # The normal success path writes the candidate count. A background exception or failed
        # catalog still needs the same run's terminal marker so polling can stop and show stderr.
        if (
            worker_run_id is not None
            and output_file is not None
            and not done_matches(output_file, run_id)
        ):
            try:
                write_done_file(output_file, run_id, exit_code)
            except OSError as error:
                print(
                    f"Error: Could not write catalog done marker for {output_file}: {error}",
                    file=sys.stderr,
                )


if __name__ == "__main__":
    sys.exit(main())
