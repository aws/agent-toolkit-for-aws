"""Build and run exact SageMaker Search queries for public Hub models.

A short-lived ListHubContents snapshot provides exact value resolution, local
fallback, and stable OriginalCreationTime ordering. Search performs candidate
retrieval for SageMakerPublicHub; private Hubs continue to use the existing
List-and-filter workflow.

Structured constraints use ``Metadata.*`` document fields. The
``customization_technique`` constraint targets the top-level
``SupportedCustomizationTechniques`` array. License and provider also search exact
keywords to preserve producer casing.

Value resolution is snapshot first, contract second. A requested value the
snapshot knows keeps every current keyword spelling. A value the snapshot does
not know (one that every carrying model lost to the 50-keyword cap) is resolved
through ``discovery_metadata_contracts`` and sent to Search anyway, because the
document still carries it and Search decides membership. Only a value the
contract cannot resolve raises ``ValueNormalizationError``, whose message asks
the user to choose. ``--resolve-only`` runs this resolution without Search so
the skill can confirm the plan with the user first.

``model_access`` is the one constraint Search cannot express. The access rule in
``hub_api.model_access_from_document`` reads ``GatedBucket``, a boolean the
Search index does not store, and the Marketplace fields. Search returns each
document, so the adapter applies the rule to every result after retrieval with
the same ``matches`` function the List fallback uses. The List fallback reads
the access keyword alone, so it reports a model without that keyword as
``unknown`` and excludes it, and the fallback output says so.

Usage:
    python search_deployable_models.py SageMakerPublicHub \
        --snapshot-file /tmp/sagemaker-model-catalog.ABC123.json \
        --region us-east-2 \
        "data_type:text" "size:<=10b"

The snapshot is optional for direct developer use. Without one, this script
loads the catalog immediately before Search for backward CLI compatibility.
The activated skill always supplies the session snapshot so it does not repeat
the catalog call after the user confirms filters.

Dependency: boto3 and botocore must meet the ``MINIMUM_SDK_VERSION`` defined
below for native ``Search(Resource="HubContent")`` response support. SageMaker
PySDK v3 has no equivalent HubContent Search operation, so this adapter
intentionally uses the low-level boto3 client and gates its version before
calling Search.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass

import boto3
import botocore
import botocore.exceptions

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import discovery_metadata_contracts as contracts  # noqa: E402
from filter_deployable_models import (  # noqa: E402
    LANGUAGE_ALTERNATIVE_SEPARATOR,
    TASK_KEY,
    TASK_KEY_HINT,
    filter_models,
    language_groups,
    matches,
    required_language_groups,
    sort_models_newest_first,
)
from get_deployable_models import (  # noqa: E402
    SUPPORTED_CUSTOMIZATION_TECHNIQUES,
    CatalogSnapshotError,
    get_deployable_models,
    load_catalog_snapshot,
    normalize_hub_content,
)
from hub_api import HubApiError

PUBLIC_HUB_NAME = "SageMakerPublicHub"
HUB_ERROR_LINE_PREFIX = "Error: "
MINIMUM_SDK_VERSION = (1, 43, 100)
MAX_EXPRESSION_ITEMS = 20
MAX_FILTER_VALUE_LENGTH = 1024
SEARCH_PAGE_SIZE = 100
SEARCH_SORT_BY = "HubContentName"

SUPPORTED_CONSTRAINT_KEYS = (
    "data_type",
    "input_modality",
    "output_modality",
    "license",
    "size",
    "context_window",
    "language",
    "model_type",
    "provider",
    "bedrock",
    "customization",
    "customization_technique",
    "name",
    "model_access",
)

_KEYWORD_COMPATIBILITY_PREFIXES = {
    "license": "@license:",
    "provider": "@provider:",
}

# normalized field, filter, match mode, casing
_METADATA_CONSTRAINTS = {
    "data_type": ("data_types", "Metadata.DataType", "substring", "free_text"),
    "input_modality": (
        "input_modalities",
        "Metadata.InputModalities",
        "substring",
        "free_text",
    ),
    "output_modality": (
        "output_modalities",
        "Metadata.OutputModalities",
        "substring",
        "free_text",
    ),
    "customization_technique": (
        "customization_techniques",
        "Metadata.SupportedCustomizationTechniques",
        "exact",
        "enum",
    ),
    "model_type": ("model_type", "Metadata.ModelTypes", "exact", "enum"),
    "context_window": (
        "context_window",
        "Metadata.ContextWindow",
        "exact",
        "free_text",
    ),
    "language": ("languages", "Metadata.Languages", "substring", "free_text"),
    "license": ("license", "Metadata.License", "substring", "license"),
    "provider": ("provider", "Metadata.Provider", "substring", "provider"),
}

_PROVIDER_METADATA_SPELLINGS = {
    "alibaba-nlp": "Alibaba-NLP",
    "cohereforai": "CohereForAI",
    "coherelabs": "CohereLabs",
    "eleutherai": "EleutherAI",
    "facebookai": "FacebookAI",
    "helsinki-nlp": "Helsinki-NLP",
    "huggingfaceh4": "HuggingFaceH4",
    "jetbrains": "JetBrains",
    "minimaxai": "MiniMaxAI",
    "moritzlaurer": "MoritzLaurer",
    "nexaai": "NexaAI",
    "nousresearch": "NousResearch",
    "openfold": "OpenFold",
    "redhatai": "RedHatAI",
    "thebloke": "TheBloke",
    "tinyllama": "TinyLlama",
    "wan-ai": "Wan-AI",
}

_LICENSE_METADATA_TOKENS = {
    "bigscience": "BigScience",
    "bloom": "BLOOM",
    "rail": "RAIL",
    "cc": "CC",
    "by": "BY",
    "nc": "NC",
    "sa": "SA",
    "creativeml": "CreativeML",
    "openrail": "OpenRAIL",
    "glm": "GLM",
    "nvidia": "NVIDIA",
    "openmdw": "OpenMDW",
}

# Size buckets expand to exact catalog labels because metadata stores strings.
_SIZE_METADATA_FILTER = "Metadata.ModelSize"
# Constraints whose values the Hub never writes as keywords. Their contract
# resolution is the only path, so it produces no snapshot-miss note.
_CONTRACT_ONLY_KEYS = frozenset({"customization_technique"})

# filter, required enum
_METADATA_CAPABILITIES = {
    "bedrock": ("Metadata.Capabilities", "BEDROCK_CONSOLE"),
    "customization": ("Metadata.Capabilities", "CUSTOMIZATION"),
}

# Constraints the document rule decides after retrieval, with their permitted
# values. A Search result always carries the document, so "unknown" never
# matches one, and the plan rejects it before the service call.
_DOCUMENT_RULE_VALUES = {
    "model_access": ("subscription", "gated", "open"),
}


@dataclass(frozen=True)
class OrderingSummary:
    """Timestamp coverage and provenance for deterministic candidate ordering."""

    field: str
    timestamp_source: str
    dated_models: int
    undated_models: int


@dataclass(frozen=True)
class FallbackReason:
    """Why public-Hub Search used the complete local catalog fallback."""

    type: str
    message: str


@dataclass(frozen=True)
class PublicHubSelection:
    """Typed result for Search-backed public-Hub candidate selection."""

    retrieval_backend: str
    ordering: OrderingSummary
    warnings: list[str]
    models: list[dict]
    fallback_reason: FallbackReason | None = None

    def to_output_dict(self):
        """Return the stable JSON shape, omitting an absent fallback reason."""
        output = asdict(self)
        if output["fallback_reason"] is None:
            del output["fallback_reason"]
        return output


@dataclass(frozen=True)
class SelectionCatalog:
    """Catalog data and provenance used for one CLI selection."""

    models: list[dict]
    region_name: str | None
    source: str


@dataclass(frozen=True)
class SearchPlan:
    """A built SearchExpression plus the notes its value resolution produced.

    ``notes`` name each requested value the snapshot did not know and the
    contract value that was searched instead. The activated selection surfaces
    them as warnings so the customer learns a candidate came from document
    metadata rather than from a keyword.
    """

    expression: dict
    notes: list[str]


class SearchAdapterError(Exception):
    """Base error for public-Hub Search adapter failures."""


class ConstraintValidationError(SearchAdapterError):
    """A constraint cannot be represented by the public-Hub query contract."""


class ValueNormalizationError(ConstraintValidationError):
    """A requested value is unknown to the snapshot and the contract cannot resolve it.

    The skill turns this into a clarifying question. ``canonical_values`` holds
    the whole vocabulary of a closed field so the question can offer choices;
    it is empty for a code-shaped language, where the fix is the full name.
    """

    def __init__(self, key, requested_value, status, document_field, canonical_values=()):
        self.key = key
        self.requested_value = requested_value
        self.status = status
        self.document_field = document_field
        self.canonical_values = tuple(canonical_values)
        super().__init__(self._message())

    def _message(self):
        prefix = (
            f"Constraint {self.key!r} value {self.requested_value!r} is not in the "
            "current catalog"
        )
        choices = ", ".join(self.canonical_values)
        if self.key == "language":
            if choices:
                return (
                    f"{prefix} and has more than one deterministic language "
                    f"interpretation: {choices}. Ask the user which full language "
                    "name they meant."
                )
            return (
                f"{prefix} and cannot be normalized to a known language. Ask the "
                "user for the full language name, then search again."
            )
        if self.status == contracts.AMBIGUOUS:
            return (
                f"{prefix} and matches more than one canonical {self.document_field} "
                f"value: {choices}. Ask the user which one they meant."
            )
        return (
            f"{prefix} and is not a canonical {self.document_field} value. "
            f"Canonical values: {choices}. Ask the user which of these they meant."
        )


class UnsupportedSdkError(SearchAdapterError):
    """The installed SDK does not understand HubContent Search records."""


class SearchServiceError(SearchAdapterError):
    """The SageMaker Search request failed."""


class SearchResponseError(SearchAdapterError):
    """The Search response does not contain the expected HubContent shape."""


def _parse_version(version):
    """Return the first three numeric components of an SDK version."""
    match = re.match(r"^\s*(\d+)\.(\d+)\.(\d+)", str(version))
    if not match:
        raise UnsupportedSdkError(f"Cannot parse SDK version: {version!r}")
    return tuple(int(part) for part in match.groups())


def validate_sdk_versions(boto3_version=None, botocore_version=None):
    """Require the first boto3/botocore versions with HubContent Search support."""
    versions = {
        "boto3": boto3.__version__ if boto3_version is None else boto3_version,
        "botocore": botocore.__version__ if botocore_version is None else botocore_version,
    }
    minimum = ".".join(str(part) for part in MINIMUM_SDK_VERSION)
    for package, version in versions.items():
        if _parse_version(version) < MINIMUM_SDK_VERSION:
            raise UnsupportedSdkError(
                f"{package} {minimum} or newer is required for "
                f'Search(Resource="HubContent"); found {version}'
            )


def normalize_constraints(constraints):
    """Validate and normalize a mapping of filter keys to value lists."""
    if not isinstance(constraints, Mapping):
        raise ConstraintValidationError("Constraints must be a mapping of keys to value lists")

    normalized = {}
    for key, values in constraints.items():
        if key not in SUPPORTED_CONSTRAINT_KEYS:
            valid = ", ".join(SUPPORTED_CONSTRAINT_KEYS)
            hint = TASK_KEY_HINT if key == TASK_KEY else ""
            raise ConstraintValidationError(
                f"Unsupported constraint key {key!r}. Supported keys: {valid}{hint}"
            )
        if isinstance(values, str) or not isinstance(values, Sequence) or not values:
            raise ConstraintValidationError(f"Constraint {key!r} must contain at least one value")

        clean_values = []
        for value in values:
            if not isinstance(value, str) or not value.strip():
                raise ConstraintValidationError(
                    f"Constraint {key!r} contains an empty or non-string value"
                )
            stripped = value.strip()
            if key == "language":
                # ``Ga`` is the user's answer to the ``ga`` question (Ga or Irish);
                # lower-cased it would be the ambiguous token again and the
                # question would repeat. Every other language is lower-cased: the
                # snapshot and keyword matches below compare lower-cased. Each
                # ``/`` alternative is checked on its own.
                group = language_groups([stripped])
                if not group:
                    raise ConstraintValidationError(
                        f"Constraint {key!r} contains an empty or non-string value"
                    )
                clean_values.append(
                    LANGUAGE_ALTERNATIVE_SEPARATOR.join(
                        part if contracts.is_ambiguous_token_answer(part) else part.lower()
                        for part in group[0]
                    )
                )
            else:
                clean_values.append(stripped.lower())
        clean_values = list(dict.fromkeys(clean_values))
        if key == "customization_technique":
            unsupported = [
                value for value in clean_values if value not in SUPPORTED_CUSTOMIZATION_TECHNIQUES
            ]
            if unsupported:
                supported = ", ".join(
                    technique.upper() for technique in SUPPORTED_CUSTOMIZATION_TECHNIQUES
                )
                raise ConstraintValidationError(
                    "Constraint 'customization_technique' has no validated "
                    f"workflow for: {', '.join(unsupported)}. Choose one of: "
                    f"{supported}."
                )
        normalized[key] = clean_values

    return normalized


def parse_constraints(raw_constraints):
    """Parse repeatable ``key:value`` CLI arguments into normalized constraints."""
    constraints: dict[str, list[str]] = {}
    for raw in raw_constraints:
        if ":" not in raw:
            raise ConstraintValidationError(f"Malformed constraint {raw!r}; expected key:value")
        key, value = raw.split(":", 1)
        key = key.strip()
        constraints.setdefault(key, []).append(value)
    return normalize_constraints(constraints)


def _document_rule_constraints(normalized_constraints):
    """Return the constraints that run on each Search document after retrieval."""
    return {
        key: values
        for key, values in normalized_constraints.items()
        if key in _DOCUMENT_RULE_VALUES
    }


def _client_side_constraints(normalized_constraints):
    """Return the constraints `matches` re-checks on each Search document.

    The document rules run only here. `language` also runs here because the
    Search expression ORs every requested language (Search has no per-value
    AND), so `matches` applies the all-groups rule of language_groups.
    """
    constraints = _document_rule_constraints(normalized_constraints)
    if "language" in normalized_constraints:
        constraints["language"] = normalized_constraints["language"]
    return constraints


def _validate_document_rule_values(key, values):
    permitted = _DOCUMENT_RULE_VALUES[key]
    rejected = [value for value in values if value not in permitted]
    if rejected:
        raise ConstraintValidationError(
            f"The Search adapter supports {key}:{', '.join(permitted)} only; "
            f"{', '.join(repr(value) for value in rejected)} cannot match a Search document"
        )


def _catalog_field_values(model, field):
    """Yield string values from a scalar or list-valued normalized field."""
    value = model.get(field)
    if isinstance(value, str):
        yield value
    elif isinstance(value, Sequence):
        for item in value:
            if isinstance(item, str):
                yield item


def _snapshot_values(field, match_mode, requested_value, catalog_models):
    """Return the catalog values one requested value matches, catalog-cased."""
    resolved: dict[str, str] = {}
    for model in catalog_models:
        for catalog_value in _catalog_field_values(model, field):
            lowered = catalog_value.lower()
            if match_mode == "exact":
                matches = lowered == requested_value
            else:
                matches = requested_value in lowered
            if matches:
                resolved.setdefault(catalog_value, catalog_value)
    return list(resolved.values())


def _contract_values(key, match_mode, requested_value):
    """Resolve one value the snapshot does not know through the producer contract."""
    resolution = contracts.resolve_search_values(key, requested_value, match_mode)
    if not resolution.resolved:
        raise ValueNormalizationError(
            key,
            requested_value,
            resolution.status,
            resolution.document_field,
            resolution.values or resolution.canonical_values,
        )
    return list(resolution.values), resolution.document_field


def preflight_constraint_values(constraints, catalog_models=(), keys=None):
    """Raise ``ValueNormalizationError`` for any discovery value that must be clarified.

    The gate every public-Hub retrieval path shares. A value the snapshot knows
    is fine as it stands. A value it does not know is fine when the contract
    resolves it (Search or a document read decides membership). Only a value
    the contract calls ambiguous or unknown raises, with the choices to offer.

    ``keys`` limits the gate to those constraint keys. A caller with no
    snapshot yet (``get_catalog.py`` before its one list call) passes the keys
    whose value space the contract fully describes, so ``language:so`` asks
    instead of substring-matching a language that happens to contain "so",
    while a license or provider spelling the contract has not seen still
    reaches the documents and is matched there as before.
    """
    normalized = normalize_constraints(constraints)
    for key, values in normalized.items():
        if keys is not None and key not in keys:
            continue
        if key not in _METADATA_CONSTRAINTS and key not in _KEYWORD_COMPATIBILITY_PREFIXES:
            continue
        field, _filter_name, match_mode, _casing = _METADATA_CONSTRAINTS[key]
        # A / language value is a group of alternatives (language_groups): each
        # alternative is checked on its own, so language:spanish/german passes.
        requested = (
            [part for group in language_groups(values) for part in group]
            if key == "language"
            else values
        )
        for requested_value in requested:
            if _snapshot_values(field, match_mode, requested_value, catalog_models):
                continue
            _contract_values(key, match_mode, requested_value)


def _resolve_catalog_values(key, field, match_mode, requested_values, catalog_models):
    """Return the exact values to search for the customer's request.

    Each requested value is matched against the selection-session snapshot
    first, so current keyword spellings are kept and a substring request
    expands to every catalog spelling it covers. A value the snapshot does not
    know fails open to the producer contract: the contract's exact document
    value is searched and Search decides membership. Only a value the contract
    cannot resolve raises ``ValueNormalizationError``.

    Returns ``(values, notes)``. ``notes`` has one entry per contract-resolved
    value so the caller can tell the customer where the value came from.
    """
    resolved: dict[str, str] = {}
    notes: list[str] = []
    for requested_value in requested_values:
        values = _snapshot_values(field, match_mode, requested_value, catalog_models)
        if not values:
            values, document_field = _contract_values(key, match_mode, requested_value)
            # A technique is never a keyword, so its contract resolution is the
            # normal path and not news the customer needs.
            if key not in _CONTRACT_ONLY_KEYS:
                notes.append(
                    f"The {key} value {requested_value!r} has no keyword in the catalog "
                    f"snapshot; resolved by the producer contract to exact "
                    f"Metadata.{document_field} value(s): "
                    f"{', '.join(repr(value) for value in values)}."
                )
        for value in values:
            resolved.setdefault(value, value)
    return sorted(resolved.values(), key=str.lower), notes


def _metadata_spellings(value, casing, document_spellings=()):
    """Expand a lower-cased keyword value to the document casings metadata keeps.

    See ``_METADATA_CONSTRAINTS``: keywords are the lower-cased document value,
    metadata matches the document value exactly. Enum fields have one
    upper-case spelling; free-text fields may be lower-case, capitalized, or
    upper-case depending on which Hub producer wrote the document.
    ``document_spellings`` are the exact ``HubContentDocument`` values of the
    field that a Search result carried for this value, the live producer casing.
    They come first. The bundled provider, task, and license casing tables are
    the fallback for a value no document in ``catalog_models`` showed. A
    ListHubContents snapshot carries no document, so its queries read the
    tables. A Search result fed back as ``catalog_models`` reads the live
    casing.
    """
    lowered = value.lower()
    if casing == "enum":
        return [lowered.upper()]
    # title() handles each word; capitalize() handles only the first.
    spellings = [
        spelling for spelling in document_spellings if isinstance(spelling, str) and spelling
    ]
    spellings.extend(
        [
            value,
            lowered,
            lowered.capitalize(),
            lowered.title(),
            lowered.upper(),
        ]
    )
    if casing == "provider" and lowered in _PROVIDER_METADATA_SPELLINGS:
        spellings.append(_PROVIDER_METADATA_SPELLINGS[lowered])
    if casing == "license":
        canonical = re.sub(
            r"[A-Za-z]+",
            lambda match: _LICENSE_METADATA_TOKENS.get(match.group(0).lower(), match.group(0)),
            lowered.title(),
        )
        spellings.append(canonical)
    return list(dict.fromkeys(spellings))


def _document_spellings(catalog_models, field, value):
    """The exact document casings of ``value`` among the snapshot's ``<field>_document`` values.

    ``get_deployable_models.normalize_hub_content`` records the document spelling of a scalar
    field beside its keyword copy (``provider_document``, ``license_document``) when a Search
    result carried the document, so the next query gets the live producer casing with no
    table. A ListHubContents summary carries no document, and the entry has no such key.
    """
    lowered = value.lower()
    spellings = []
    for model in catalog_models:
        spelling = model.get(f"{field}_document")
        if isinstance(spelling, str) and spelling.lower() == lowered and spelling not in spellings:
            spellings.append(spelling)
    return spellings


def _resolve_metadata_filter(key, requested_values, catalog_models):
    """Resolve a constraint to its ``Metadata.*`` filter name, exact values, and notes.

    A technique value is a closed contract vocabulary that the ListHubContents
    snapshot rarely carries as a keyword, so it resolves through the contract
    like any other snapshot miss; the contract supplies the document's casing.
    """
    field, filter_name, match_mode, _casing = _METADATA_CONSTRAINTS[key]
    values, notes = _resolve_catalog_values(
        key, field, match_mode, requested_values, catalog_models
    )
    return filter_name, _metadata_filter_spellings(key, values, catalog_models), notes


def _metadata_filter_spellings(key, values, catalog_models):
    """Expand resolved catalog values to every document casing the filter must match."""
    field, _filter_name, _match_mode, casing = _METADATA_CONSTRAINTS[key]
    spellings: dict[str, str] = {}
    for value in values:
        document_spellings = _document_spellings(catalog_models, field, value)
        for spelling in _metadata_spellings(value, casing, document_spellings):
            spellings.setdefault(spelling, spelling)
    return list(spellings.values())


def _resolve_size_values(requested_values, catalog_models):
    """Expand normalized size buckets to the ``ModelSize`` values they contain.

    The raw labels come from the catalog snapshot, where they are the Hub's
    lower-cased keyword copies. The document keeps its own casing (``7B``),
    so each raw label is expanded to every casing before it is sent. A bucket
    no snapshot model carries fails open to the producer's canonical ModelSize
    values for that bucket (``>100b`` searches ``>100B``), so a model whose
    size keyword was dropped by the keyword cap is still reachable.

    Returns ``(values, notes)`` like ``_resolve_catalog_values``.
    """
    resolved: dict[str, str] = {}
    notes: list[str] = []
    for requested_value in requested_values:
        raw_sizes: dict[str, str] = {}
        for model in catalog_models:
            normalized_size = model.get("size")
            raw_size = model.get("size_raw")
            if (
                isinstance(normalized_size, str)
                and normalized_size.lower() == requested_value
                and isinstance(raw_size, str)
                and raw_size
            ):
                raw_sizes.setdefault(raw_size, raw_size)
        if not raw_sizes:
            canonical = contracts.canonical_size_values(requested_value)
            if not canonical:
                raise ConstraintValidationError(
                    f"Size value {requested_value!r} is not a selectable size "
                    f"bucket. Selectable buckets: "
                    f"{', '.join(contracts.SIZE_BUCKET_CANONICAL_VALUES)}"
                )
            raw_sizes = {value: value for value in canonical}
            notes.append(
                f"The size bucket {requested_value!r} has no model-size keyword in "
                f"the catalog snapshot; resolved by the producer contract to exact "
                f"Metadata.ModelSize value(s): "
                f"{', '.join(repr(value) for value in canonical)}."
            )
        for raw_size in raw_sizes:
            for spelling in _metadata_spellings(raw_size, "free_text"):
                resolved.setdefault(spelling, spelling)
    return sorted(resolved.values(), key=str.lower), notes


def _resolve_model_names(requested_values, catalog_models):
    """Resolve case-insensitive substrings to exact current Hub model names."""
    resolved = set()
    for model in catalog_models:
        name = model.get("name")
        if isinstance(name, str) and any(
            requested in name.lower() for requested in requested_values
        ):
            resolved.add(name)

    if not resolved:
        raise ConstraintValidationError(
            f"Model-name values {requested_values!r} do not match any current " "public-Hub model"
        )
    return sorted(resolved, key=lambda name: (name.lower(), name))


def _shared_name_spelling(requested_value, resolved_names):
    """Return one catalog-cased substring shared by every resolved name."""
    spellings = set()
    for name in resolved_names:
        start = name.lower().find(requested_value)
        if start < 0:
            return None
        spellings.add(name[start : start + len(requested_value)])
    return next(iter(spellings)) if len(spellings) == 1 else None


def _alternative_filters(name, values):
    """Pack exact alternatives into safe In filters and literal-comma Equals filters."""
    search_filters: list[dict] = []
    in_values: list[str] = []
    in_length = 0

    def flush_in_values():
        nonlocal in_values, in_length
        if not in_values:
            return
        if len(in_values) == 1:
            search_filters.append({"Name": name, "Operator": "Equals", "Value": in_values[0]})
        else:
            search_filters.append({"Name": name, "Operator": "In", "Value": ",".join(in_values)})
        in_values = []
        in_length = 0

    for value in values:
        if "," in value:
            flush_in_values()
            search_filters.append({"Name": name, "Operator": "Equals", "Value": value})
            continue

        added_length = len(value) + (1 if in_values else 0)
        if in_values and in_length + added_length > MAX_FILTER_VALUE_LENGTH:
            flush_in_values()
            added_length = len(value)
        in_values.append(value)
        in_length += added_length

    flush_in_values()
    return search_filters


def _or_expression(search_filters):
    """Build a nested OR tree whose individual lists stay within service limits."""
    if len(search_filters) <= MAX_EXPRESSION_ITEMS:
        return {"Operator": "Or", "Filters": search_filters}

    level = [
        {"Operator": "Or", "Filters": search_filters[index : index + MAX_EXPRESSION_ITEMS]}
        for index in range(0, len(search_filters), MAX_EXPRESSION_ITEMS)
    ]
    while len(level) > MAX_EXPRESSION_ITEMS:
        level = [
            {"Operator": "Or", "SubExpressions": level[index : index + MAX_EXPRESSION_ITEMS]}
            for index in range(0, len(level), MAX_EXPRESSION_ITEMS)
        ]
    return {"Operator": "Or", "SubExpressions": level}


def _append_exact_alternatives(filters, subexpressions, name, values):
    """Add exact alternatives without exceeding filter-list or value limits."""
    if len(values) == 1:
        filters.append({"Name": name, "Operator": "Equals", "Value": values[0]})
        return

    alternative_filters = _alternative_filters(name, values)
    if len(alternative_filters) == 1:
        filters.append(alternative_filters[0])
        return
    subexpressions.append(_or_expression(alternative_filters))


def _metadata_with_keyword_compatibility_expression(
    key, keyword_prefix, requested_values, catalog_models
):
    """Match document metadata without dropping existing keyword matches.

    This keeps a license or provider value reachable when a producer writes a
    casing the spelling maps do not list. Returns ``(expression, notes)``.
    """
    # Resolve once; the Metadata.* filter and the keyword filter below are two
    # views of the same catalog values and must never drift apart.
    field, filter_name, match_mode, _casing = _METADATA_CONSTRAINTS[key]
    catalog_values, notes = _resolve_catalog_values(
        key, field, match_mode, requested_values, catalog_models
    )
    spellings = _metadata_filter_spellings(key, catalog_values, catalog_models)
    compatibility_filters = _alternative_filters(filter_name, spellings)
    # The Hub writes each keyword as the lower-cased document value. Snapshot
    # values are already lower-case; a contract value keeps document casing.
    compatibility_filters.extend(
        _alternative_filters(
            "HubContentSearchKeywords",
            list(dict.fromkeys(f"{keyword_prefix}{value.lower()}" for value in catalog_values)),
        )
    )
    return _or_expression(compatibility_filters), notes


def validate_search_expression(expression, path="SearchExpression"):
    """Validate generated expression-list and filter-value service limits."""
    if not isinstance(expression, Mapping):
        raise ConstraintValidationError(f"{path} must be an object")

    has_condition = False
    for collection_name in ("Filters", "NestedFilters", "SubExpressions"):
        if collection_name not in expression:
            continue
        values = expression[collection_name]
        if not isinstance(values, list) or not values:
            raise ConstraintValidationError(f"{path}.{collection_name} must be a non-empty list")
        has_condition = True
        if len(values) > MAX_EXPRESSION_ITEMS:
            raise ConstraintValidationError(
                f"{path}.{collection_name} has {len(values)} elements; "
                f"the maximum is {MAX_EXPRESSION_ITEMS}"
            )

    for index, search_filter in enumerate(expression.get("Filters", [])):
        if not isinstance(search_filter, Mapping):
            raise ConstraintValidationError(f"{path}.Filters[{index}] must be an object")
        value = search_filter.get("Value")
        if not isinstance(value, str) or not value:
            raise ConstraintValidationError(
                f"{path}.Filters[{index}].Value must be a non-empty string"
            )
        if len(value) > MAX_FILTER_VALUE_LENGTH:
            raise ConstraintValidationError(
                f"{path}.Filters[{index}].Value exceeds " f"{MAX_FILTER_VALUE_LENGTH} characters"
            )

    for index, subexpression in enumerate(expression.get("SubExpressions", [])):
        validate_search_expression(subexpression, f"{path}.SubExpressions[{index}]")

    for index, nested_filter in enumerate(expression.get("NestedFilters", [])):
        if not isinstance(nested_filter, Mapping):
            raise ConstraintValidationError(f"{path}.NestedFilters[{index}] must be an object")
        nested_expression = {"Filters": nested_filter.get("Filters", [])}
        validate_search_expression(nested_expression, f"{path}.NestedFilters[{index}]")

    if not has_condition:
        raise ConstraintValidationError(f"{path} must contain at least one condition")


def build_search_plan(hub_name, constraints, catalog_models):
    """Translate confirmed constraints into a SearchExpression plus resolution notes."""
    if hub_name != PUBLIC_HUB_NAME:
        raise ConstraintValidationError(
            "The Search adapter supports SageMakerPublicHub only; "
            "private Hubs must continue using ListHubContents"
        )

    normalized_constraints = normalize_constraints(constraints)
    filters = [
        {"Name": "HubName", "Operator": "Equals", "Value": PUBLIC_HUB_NAME},
        {"Name": "HubContentType", "Operator": "Equals", "Value": "Model"},
    ]
    subexpressions: list[dict] = []
    notes: list[str] = []

    for key in SUPPORTED_CONSTRAINT_KEYS:
        if key not in normalized_constraints:
            continue
        values = normalized_constraints[key]

        if key in _KEYWORD_COMPATIBILITY_PREFIXES:
            expression, key_notes = _metadata_with_keyword_compatibility_expression(
                key,
                _KEYWORD_COMPATIBILITY_PREFIXES[key],
                values,
                catalog_models,
            )
            subexpressions.append(expression)
            notes.extend(key_notes)
        elif key in _METADATA_CONSTRAINTS:
            if key == "language":
                # Search ORs these; matches() then keeps models with every group.
                # A group with English is always met, so it never reaches Search.
                values = list(
                    dict.fromkeys(v for group in required_language_groups(values) for v in group)
                )
                if not values:
                    continue
            filter_name, spellings, key_notes = _resolve_metadata_filter(
                key, values, catalog_models
            )
            notes.extend(key_notes)
            _append_exact_alternatives(filters, subexpressions, filter_name, spellings)
        elif key == "size":
            raw_sizes, key_notes = _resolve_size_values(values, catalog_models)
            notes.extend(key_notes)
            _append_exact_alternatives(filters, subexpressions, _SIZE_METADATA_FILTER, raw_sizes)
        elif key in _METADATA_CAPABILITIES:
            # Only positive capability filters have verified Search semantics.
            if values != ["true"]:
                raise ConstraintValidationError(
                    f"The Search adapter supports {key}:true only; "
                    "absence-based false matching is not yet verified"
                )
            filter_name, capability = _METADATA_CAPABILITIES[key]
            filters.append({"Name": filter_name, "Operator": "Equals", "Value": capability})
        elif key in _DOCUMENT_RULE_VALUES:
            _validate_document_rule_values(key, values)
        elif key == "name":
            names = _resolve_model_names(values, catalog_models)
            spelling = _shared_name_spelling(values[0], names) if len(values) == 1 else None
            if spelling is not None:
                filters.append(
                    {
                        "Name": "HubContentName",
                        "Operator": "Contains",
                        "Value": spelling,
                    }
                )
            else:
                # Exact names preserve case-insensitive substring matching.
                _append_exact_alternatives(filters, subexpressions, "HubContentName", names)

    expression = {"Operator": "And", "Filters": filters}
    if subexpressions:
        expression["SubExpressions"] = subexpressions
    validate_search_expression(expression)
    return SearchPlan(expression=expression, notes=notes)


def build_search_expression(hub_name, constraints, catalog_models):
    """Translate confirmed model-selection constraints into a SearchExpression."""
    return build_search_plan(hub_name, constraints, catalog_models).expression


def _search_error(error):
    """Convert a ClientError into a stable adapter error."""
    code = error.response.get("Error", {}).get("Code", "Unknown")
    message = error.response.get("Error", {}).get("Message", str(error))
    return SearchServiceError(f"SageMaker Search failed ({code}): {message}")


def search_deployable_models(
    hub_name,
    constraints,
    catalog_models,
    region_name=None,
    sm_client=None,
    check_sdk=True,
    expression=None,
    normalize=normalize_hub_content,
):
    """Search the public Hub and return normalized candidate models.

    ``expression`` overrides the constraint-built expression and ``normalize``
    overrides the per-record conversion. The live tests use both to send one
    ``Metadata.*`` branch alone, without the keyword alternative that would
    otherwise hide a stale casing-map entry, and to read a document's exact
    spelling before normalization lower-cases it.
    """
    if expression is None:
        expression = build_search_expression(hub_name, constraints, catalog_models)
    document_constraints = _client_side_constraints(normalize_constraints(constraints))
    if check_sdk:
        validate_sdk_versions()
    try:
        client = sm_client or boto3.client("sagemaker", region_name=region_name)
    except botocore.exceptions.BotoCoreError as error:
        raise SearchServiceError(f"Could not create SageMaker client: {error}") from error

    models = []
    next_token = None
    seen_tokens = set()
    seen_names = set()

    while True:
        request = {
            "Resource": "HubContent",
            "SearchExpression": expression,
            "MaxResults": SEARCH_PAGE_SIZE,
            # Sorting stabilizes pages; restore_catalog_order sets display order.
            "SortBy": SEARCH_SORT_BY,
            "SortOrder": "Ascending",
        }
        if next_token:
            request["NextToken"] = next_token

        try:
            response = client.search(**request)
        except botocore.exceptions.ClientError as error:
            raise _search_error(error) from error
        except botocore.exceptions.BotoCoreError as error:
            raise SearchServiceError(f"SageMaker Search failed: {error}") from error

        records = response.get("Results", [])
        if not isinstance(records, list):
            raise SearchResponseError("Search response Results must be a list")
        for index, record in enumerate(records):
            if not isinstance(record, Mapping) or not isinstance(record.get("HubContent"), Mapping):
                raise SearchResponseError(
                    f"Search result {index} does not contain a HubContent object"
                )
            model = normalize(record["HubContent"])
            if not matches(model, document_constraints):
                continue
            name = model.get("name")
            if isinstance(name, str):
                if name in seen_names:
                    continue
                seen_names.add(name)
            models.append(model)

        next_token = response.get("NextToken")
        if next_token is None or next_token == "":
            break
        if not isinstance(next_token, str):
            raise SearchResponseError("Search response NextToken must be a string")
        if next_token in seen_tokens:
            raise SearchResponseError("Search returned a repeated NextToken")
        seen_tokens.add(next_token)

    return models


def _ordering_summary(models, timestamp_source):
    """Describe timestamp coverage so missing List-only dates stay visible."""
    dated_models = sum(model.get("original_creation_time") is not None for model in models)
    return OrderingSummary(
        field="OriginalCreationTime",
        timestamp_source=timestamp_source,
        dated_models=dated_models,
        undated_models=len(models) - dated_models,
    )


def restore_catalog_order(
    search_models,
    catalog_models,
    timestamp_source="selection_session_snapshot",
):
    """Attach catalog dates to Search matches and apply current ordering.

    Search ``CreationTime`` identifies the indexed version and can move when
    ``latestSupported`` changes. This join deliberately removes any normalized
    Search timestamp and uses only ListHubContents ``OriginalCreationTime``.
    A Search-only model stays undated and sorts after dated models by name.
    """
    catalog_dates = {
        model.get("name"): model.get("original_creation_time")
        for model in catalog_models
        if isinstance(model.get("name"), str)
        and isinstance(model.get("original_creation_time"), str)
    }
    restored = []
    for model in search_models:
        candidate = dict(model)
        candidate.pop("original_creation_time", None)
        catalog_date = catalog_dates.get(candidate.get("name"))
        if catalog_date is not None:
            candidate["original_creation_time"] = catalog_date
        restored.append(candidate)

    ordered = sort_models_newest_first(restored)
    return ordered, _ordering_summary(ordered, timestamp_source)


def select_public_hub_models(
    hub_name,
    constraints,
    catalog_models,
    region_name=None,
    sm_client=None,
    catalog_source="snapshot",
):
    """Use Search for candidates, with a visible complete local fallback.

    A successful empty Search response is authoritative and does not fall back.
    Only explicit SDK, service, transport, or response failures use the complete
    ListHubContents snapshot. Constraint and snapshot validation errors remain
    visible because falling back would hide a query or workflow defect.
    """
    if catalog_source == "snapshot":
        search_timestamp_source = "selection_session_snapshot"
        fallback_timestamp_source = "list_hub_contents_snapshot"
    elif catalog_source == "live_list":
        search_timestamp_source = fallback_timestamp_source = "live_list"
    else:
        raise ConstraintValidationError(f"Unsupported catalog source: {catalog_source!r}")

    # Build the plan before any service call so a constraint or normalization
    # error stays visible and a contract-resolved value can be reported.
    plan = build_search_plan(hub_name, constraints, catalog_models)

    try:
        search_models = search_deployable_models(
            hub_name,
            constraints,
            catalog_models,
            region_name=region_name,
            sm_client=sm_client,
            expression=plan.expression,
        )
    except (UnsupportedSdkError, SearchServiceError, SearchResponseError) as error:
        fallback_models = filter_models(catalog_models, constraints)
        fallback_warnings = list(plan.notes)
        fallback_warnings.append(
            "SageMaker Search was unavailable; used the complete "
            "ListHubContents snapshot and local filtering instead."
        )
        # ``plan.notes`` is exactly the set of values the fallback cannot
        # match: a value with no keyword in the snapshot. A technique also
        # resolves through the contract with no note, but the snapshot carries
        # each model's ``customization_techniques`` from its document, and
        # ``filter_models`` matches it there, so a technique has no gap.
        if plan.notes:
            fallback_warnings.append(
                "The ListHubContents fallback cannot match contract-resolved values "
                "that have no keyword, so those values may have no fallback results."
            )
        if _document_rule_constraints(normalize_constraints(constraints)):
            fallback_warnings.append(
                "The ListHubContents fallback reads model_access from the access keyword "
                "alone, so a model without that keyword is reported unknown and excluded."
            )
        return PublicHubSelection(
            retrieval_backend="list_fallback",
            fallback_reason=FallbackReason(
                type=type(error).__name__,
                message=str(error),
            ),
            ordering=_ordering_summary(fallback_models, fallback_timestamp_source),
            warnings=fallback_warnings,
            models=fallback_models,
        )

    ordered_models, ordering = restore_catalog_order(
        search_models,
        catalog_models,
        timestamp_source=search_timestamp_source,
    )
    warnings = list(plan.notes)
    if ordering.undated_models:
        warnings.append(
            f"{ordering.undated_models} of {len(ordered_models)} Search results "
            "had no cached OriginalCreationTime and were ordered after dated models."
        )
    return PublicHubSelection(
        retrieval_backend="search",
        ordering=ordering,
        warnings=warnings,
        models=ordered_models,
    )


def _parser():
    parser = argparse.ArgumentParser(
        description="Search SageMakerPublicHub models with confirmed exact constraints."
    )
    parser.add_argument("hub_name", help="Must be SageMakerPublicHub")
    parser.add_argument("constraints", nargs="*", help="Repeatable key:value constraints")
    parser.add_argument("--region", dest="region_name", help="AWS region override")
    parser.add_argument(
        "--snapshot-file",
        help="Selection-session catalog snapshot created during --list-values",
    )
    parser.add_argument(
        "--resolve-only",
        action="store_true",
        help="Resolve constraints through the snapshot and contract without calling Search",
    )
    return parser


def parse_cli_args(argv=None):
    """Parse options and repeatable constraints in any documented order."""
    parser = _parser()
    # Needed for documented option/constraint ordering on Python 3.10.
    return parser.parse_intermixed_args(argv)


def _load_catalog_for_selection(args):
    """Load a session snapshot, or preserve direct CLI compatibility."""
    if args.snapshot_file:
        snapshot = load_catalog_snapshot(
            args.snapshot_file,
            expected_hub=args.hub_name,
            expected_region=args.region_name,
        )
        return SelectionCatalog(
            models=snapshot["catalog_models"],
            region_name=snapshot["region"],
            source="snapshot",
        )

    try:
        models = get_deployable_models(args.hub_name, args.region_name)
    except HubApiError as error:
        hub_error_detail = str(error)[len(HUB_ERROR_LINE_PREFIX) :]
        raise SearchServiceError(
            f"Public-Hub catalog discovery failed: {hub_error_detail}"
        ) from error
    return SelectionCatalog(
        models=models,
        region_name=args.region_name,
        source="live_list",
    )


def main(argv=None):
    args = parse_cli_args(argv)
    try:
        constraints = parse_constraints(args.constraints)
        if args.hub_name != PUBLIC_HUB_NAME:
            raise ConstraintValidationError(
                "The public-Hub Search adapter supports SageMakerPublicHub only; "
                "private Hubs must continue using ListHubContents"
            )

        catalog = _load_catalog_for_selection(args)
        if args.resolve_only:
            plan = build_search_plan(args.hub_name, constraints, catalog.models)
            print(
                json.dumps(
                    {
                        "filters_applied": constraints,
                        "resolution_notes": plan.notes,
                    }
                )
            )
            return 0
        selection = select_public_hub_models(
            args.hub_name,
            constraints,
            catalog.models,
            region_name=catalog.region_name,
            catalog_source=catalog.source,
        )
        selection_output = selection.to_output_dict()
        print(
            json.dumps(
                {
                    "total_models": len(catalog.models),
                    "filters_applied": constraints,
                    "matched": len(selection.models),
                    "catalog_source": catalog.source,
                    **selection_output,
                }
            )
        )
        return 0
    except (SearchAdapterError, CatalogSnapshotError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
