"""Canonical discovery-metadata values for public-Hub Search requests.

The Hub producer normalizes every open-weight model's discovery fields to one
spelling per value before publishing. This module carries the same
vocabularies and alias maps so this skill can build an exact ``Metadata.*`` Search
value from a customer's request even when no model kept that value as a
``ListHubContents`` keyword.

Why the port exists. The catalog snapshot learns values from
``HubContentSearchKeywords``, and the Hub writes at most 50 keywords per
model. A value carried only by models whose keyword slots ran out (eight
documents list Kyrgyz; none has an ``@language:kyrgyz`` keyword) has no
keyword anywhere, so snapshot resolution cannot see it. The contract is the
second source: a value the snapshot does not know is resolved here and sent to
Search, which decides whether any model matches. An empty Search result is a
real empty result, not a validation failure.

Source of truth: the Hub producer's discovery-metadata contract and its
``DataType``, ``ProblemType``, and ``EulaType`` vocabularies. The vocabularies
below are a frozen copy, so a change to them is deliberate.

Dependencies: Python standard library only.
"""

import re
import unicodedata
from dataclasses import dataclass

# Resolution statuses. The first three are sendable; the last two need the user.
CANONICAL = "canonical"  # one or more values of a closed vocabulary
DERIVED = "derived"  # a rule-based field produced its display form
OPEN = "open"  # the field has no vocabulary; send the request as given
AMBIGUOUS = "ambiguous"  # several canonical values, or a code-shaped language
UNKNOWN = "unknown"  # a closed vocabulary with no match

# --- Closed vocabularies -----------------------------------------------------

DATA_TYPE_VALUES = frozenset({"Multimodal", "vision", "text", "audio", "tabular", "biology"})
INPUT_MODALITY_VALUES = frozenset(
    {"Audio", "Image", "Protein", "Tabular", "Text", "Time series", "Video"}
)
OUTPUT_MODALITY_VALUES = frozenset(
    {"Audio", "Embeddings", "Forecasts", "Image", "Structure", "Tabular", "Text", "Video"}
)
CONTEXT_WINDOW_VALUE_ORDER = ("<4K", "4K-8K", "8K-32K", "32K-128K", ">128K")
CONTEXT_WINDOW_VALUES = frozenset(CONTEXT_WINDOW_VALUE_ORDER)
MODEL_SIZE_VALUE_ORDER = ("<1B", "1B-10B", "10B-70B", "70B-100B", ">100B")
MODEL_SIZE_VALUES = frozenset(MODEL_SIZE_VALUE_ORDER)
MODEL_TYPE_VALUES = frozenset({"OPEN_WEIGHTS", "PROPRIETARY"})
# The fine-tuning techniques a Hub document lists in SupportedCustomizationTechniques.
# The producer writes them upper-case; the request arrives lower-case and folds to them.
CUSTOMIZATION_TECHNIQUE_VALUES = frozenset({"SFT", "DPO", "RLVR", "RLAIF"})
CUSTOMIZATION_TECHNIQUE_VALUE_ORDER = ("SFT", "DPO", "RLVR", "RLAIF")
LICENSE_VALUES = frozenset(
    {
        "Alexa Model License",
        "Apache-2.0",
        "BSD",
        "BigCode Open RAIL-M v1",
        "BigScience BLOOM RAIL 1.0",
        "BigScience RAIL License",
        "CreativeML Open RAIL++-M",
        "CreativeML Open RAIL-M",
        "Databricks Open Model License",
        "Falcon LLM License",
        "GLM-5.3 License",
        "Kanana License Agreement",
        "Kimi K3 License",
        "Llama 2 Community License",
        "Llama 3 Community License",
        "Llama 3.1 Community License",
        "Llama 3.2 Community License",
        "Llama 3.3 Community License",
        "Llama 4 Community License",
        "Llama Community License",
        "MIT",
        "Muse Model License",
        "NVIDIA License",
        "NVIDIA Open Model Agreement",
        "OpenMDW License Agreement",
    }
)
# Open-weight Task values (the producer's ProblemType display names).
# Proprietary models publish a free-text Task that is not under contract;
# every model keeps its task keyword, so the snapshot resolves those.
TASK_VALUES = frozenset(
    {
        "Audio Classification",
        "Automatic Speech Recognition",
        "Decision",
        "Fill-Mask",
        "Image Classification",
        "Image Segmentation",
        "Image-Text-to-Image",
        "Image-Text-to-Text",
        "Image-to-Image",
        "Image-to-Text",
        "Object Detection",
        "Protein Structure Prediction",
        "Question Answering",
        "Reasoning",
        "Sentence Similarity",
        "Tabular Classification",
        "Tabular Regression",
        "Text Classification",
        "Text Embedding",
        "Text Generation",
        "Text Summarization",
        "Text-to-Image",
        "Text-to-Speech",
        "Text-to-Video",
        "Text2Text Generation",
        "Time Series Forecasting",
        "Token Classification",
        "Translation",
        "Zero-Shot Classification",
    }
)

# --- Alias maps (non-canonical spelling -> canonical value) ------------------

LICENSE_NAME_ALIASES = {
    "Apache 2.0": "Apache-2.0",
    "BigScience RAIL": "BigScience RAIL License",
    "CreativeML OpenRAIL-M": "CreativeML Open RAIL-M",
    "CreativeML OpenRAIL++-M": "CreativeML Open RAIL++-M",
    "Llama 2 Community": "Llama 2 Community License",
    "Llama 3 Community": "Llama 3 Community License",
    "Llama 3.1 Community": "Llama 3.1 Community License",
    "Llama 3.2 Community": "Llama 3.2 Community License",
    "bigcode-openrail-m": "BigCode Open RAIL-M v1",
    "modified-mit": "MIT",
}
# English names the producer's language data resolves to a newer display name.
# ``Yi`` -> ``Sichuan Yi`` is not here: lower-cased it is also Yiddish's ISO
# 639-1 code, so it asks (_AMBIGUOUS_SHORT_LANGUAGE_VALUES).
LANGUAGE_NAME_ALIASES = {
    "Bengali": "Bangla",
    "Ossetian": "Ossetic",
}

# The selectable size buckets map onto the producer's ModelSize buckets.
# ``<=10b`` spans two producer buckets. The other three align.
SIZE_BUCKET_CANONICAL_VALUES = {
    # Each key is a ``size:`` constraint value that
    # ``search_deployable_models.py`` accepts.
    "<=10b": ("<1B", "1B-10B"),
    "11b-70b": ("10B-70B",),
    "71b-100b": ("70B-100B",),
    ">100b": (">100B",),
}

# Code-shaped values require interpretation that this portable skill contract
# deliberately leaves to the user. ``so`` has two concrete interpretations.
_LANGUAGE_TAG_PATTERN = re.compile(r"[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*")
# A two-letter token that is both a producer language name and an ISO 639-1 code
# for a different language. Neither reading wins; the user chooses.
_AMBIGUOUS_SHORT_LANGUAGE_VALUES = {
    "ga": ("Ga", "Irish"),
    "so": ("Somali", "So (Democratic Republic of Congo)"),
    "yi": ("Sichuan Yi", "Yiddish"),
}
# Canonical English display names of at most three characters known to the
# producer's language data, plus the Twi and Fon names. Check these before interpreting the same token as a code.
# A name that is also an ISO 639-1 code for another language (``ga``: Ga, Irish)
# lives in _AMBIGUOUS_SHORT_LANGUAGE_VALUES instead, so it asks.
_SHORT_LANGUAGE_NAMES = {
    "asu": "Asu",
    "ewe": "Ewe",
    "fon": "Fon",
    "ido": "Ido",
    "jju": "Jju",
    "lao": "Lao",
    "rwa": "Rwa",
    "twi": "Twi",
    "vai": "Vai",
}
# Producer display names whose punctuation or internal capitalization cannot be
# reconstructed safely by capitalizing words. Unknown apostrophe names ask for
# clarification rather than issuing an exact Search that cannot match.
_SPECIAL_LANGUAGE_DISPLAY_NAMES = {
    "k'iche'": "Kʼicheʼ",
    "kʼicheʼ": "Kʼicheʼ",
    "n'ko": "N’Ko",
    "n’ko": "N’Ko",
}
_LANGUAGE_APOSTROPHES = frozenset("'’ʼ")
_LANGUAGE_NAME_PUNCTUATION = frozenset(" -'’ʼ()")
# Words the producer writes in lower case inside a display name
# (``So (Democratic Republic of Congo)``). Word-initial capitalization would
# turn them into ``Of``, so a free-form name that carries one is not derived.
_LANGUAGE_CONNECTORS = frozenset({"of", "and", "the"})

# Constraint key -> (Hub document field, vocabulary, aliases)
_CLOSED_CONTRACTS = {
    "data_type": ("DataType", DATA_TYPE_VALUES, {}),
    "input_modality": ("InputModalities", INPUT_MODALITY_VALUES, {}),
    "output_modality": ("OutputModalities", OUTPUT_MODALITY_VALUES, {}),
    "context_window": ("ContextWindow", CONTEXT_WINDOW_VALUES, {}),
    "license": ("License", LICENSE_VALUES, LICENSE_NAME_ALIASES),
    "task": ("Task", TASK_VALUES, {}),
    "model_type": ("ModelTypes", MODEL_TYPE_VALUES, {}),
    "customization_technique": (
        "SupportedCustomizationTechniques",
        CUSTOMIZATION_TECHNIQUE_VALUES,
        {},
    ),
}
_RULE_BASED_FIELDS = {"language": "Languages"}
_OPEN_FIELDS = {"provider": "Provider"}
_CLOSED_VALUE_ORDERS = {
    "context_window": CONTEXT_WINDOW_VALUE_ORDER,
    "data_type": ("text", "vision", "audio", "Multimodal", "tabular", "biology"),
    "model_type": ("OPEN_WEIGHTS", "PROPRIETARY"),
    "customization_technique": CUSTOMIZATION_TECHNIQUE_VALUE_ORDER,
}

_SEPARATOR_PATTERN = re.compile(r"[\s,._-]+")


@dataclass(frozen=True)
class ContractResolution:
    """How one requested value maps onto the producer contract.

    ``values`` are exact document values to send when ``resolved`` is true.
    ``canonical_values`` lists the whole vocabulary of a closed field so a
    caller can offer the choices back to the user; it is empty for rule-based
    and open fields.
    """

    key: str
    requested_value: str
    status: str
    document_field: str
    values: tuple = ()
    canonical_values: tuple = ()

    @property
    def resolved(self):
        return self.status in (CANONICAL, DERIVED, OPEN)


def fold_value(value):
    """Return a comparison key: NFKC, case-folded, separators collapsed.

    Mirrors the producer's ``fold_value`` so ``Apache_2.0``, ``apache 2.0``,
    and ``APACHE-2.0`` compare equal without changing any stored value.
    """
    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    # Strip again: a leading or trailing separator becomes a space above.
    return _SEPARATOR_PATTERN.sub(" ", normalized).strip()


def _resolve_closed(key, requested_value, match_mode):
    document_field, vocabulary, aliases = _CLOSED_CONTRACTS[key]
    folded = fold_value(requested_value)
    canonical_values = tuple(_CLOSED_VALUE_ORDERS.get(key, sorted(vocabulary, key=str.lower)))

    def resolution(status, values=()):
        return ContractResolution(
            key=key,
            requested_value=requested_value,
            status=status,
            document_field=document_field,
            values=tuple(values),
            canonical_values=canonical_values,
        )

    # A value made only of separators folds to nothing, and an empty substring
    # is inside every vocabulary value. That is a request with no content, not
    # a request for the whole vocabulary, so ask.
    if not folded:
        return resolution(UNKNOWN)

    for alias, canonical in aliases.items():
        if fold_value(alias) == folded:
            return resolution(CANONICAL, [canonical])

    exact = sorted((v for v in vocabulary if fold_value(v) == folded), key=str.lower)
    if len(exact) == 1:
        return resolution(CANONICAL, exact)
    if len(exact) > 1:
        return resolution(AMBIGUOUS, exact)

    if match_mode == "substring":
        # A substring request OR-s every value it covers, the same semantics
        # the snapshot path applies to ``license:apache`` or ``task:class``.
        matches = {v for v in vocabulary if folded in fold_value(v)}
        matches.update(
            canonical for alias, canonical in aliases.items() if folded in fold_value(alias)
        )
        if matches:
            return resolution(CANONICAL, sorted(matches, key=str.lower))

    return resolution(UNKNOWN)


def _language_resolution(requested_value, status, values=()):
    return ContractResolution(
        key="language",
        requested_value=requested_value,
        status=status,
        document_field=_RULE_BASED_FIELDS["language"],
        values=tuple(dict.fromkeys(values)),
    )


def _is_language_name(value):
    """Return whether a value can be normalized as a full language name."""
    return bool(value) and all(
        character.isalpha() or character in _LANGUAGE_NAME_PUNCTUATION for character in value
    )


def _capitalize_language_words(value):
    """Upper-case the first letter of each space- or hyphen-separated word.

    Every other letter keeps its case, so ``guinea-bissau creole`` becomes
    ``Guinea-Bissau Creole``, which is how the producer writes hyphenated names,
    and ``k'iche'`` becomes ``K'iche'``. This is word-initial casing only: the
    resolver sends it names made of letters, spaces and hyphens, and refuses a
    name with an apostrophe, a parenthesis, or a connector word such as ``of``
    first, since the producer's casing for those is not word-initial.
    """
    # A run of separators is one separator: ``haitian  creole`` derives to the
    # producer's ``Haitian Creole``, not an exact value with two spaces that
    # Search can never match.
    value = re.sub(r"-+", "-", re.sub(r"\s+", " ", value.strip()))
    capitalized = []
    for word in re.split(r"([ -])", value):
        first_letter = next(
            (index for index, character in enumerate(word) if character.isalpha()),
            None,
        )
        if first_letter is None:
            capitalized.append(word)
            continue
        capitalized.append(
            word[:first_letter] + word[first_letter].upper() + word[first_letter + 1 :]
        )
    return "".join(capitalized)


def is_ambiguous_token_answer(value):
    """Return whether ``value`` is the exact spelling of an offered answer that
    folds to its own ambiguous token (``Ga`` for ``ga``).

    Constraint input is lower-cased before it reaches this contract
    (``search_deployable_models.normalize_constraints``). This answer is the
    one spelling that must keep its case: lower-cased it is the token again,
    and the question would repeat. The other answers (``Somali``, ``Irish``)
    lower-case to a different string and resolve through
    ``_offered_language_values``.
    """
    stripped = value.strip()
    return any(
        stripped in candidates and fold_value(stripped) == fold_value(token)
        for token, candidates in _AMBIGUOUS_SHORT_LANGUAGE_VALUES.items()
    )


def _offered_language_values():
    """Return every exact value this resolver can present to the user."""
    values = list(LANGUAGE_NAME_ALIASES.values())
    values.extend(_SHORT_LANGUAGE_NAMES.values())
    values.extend(_SPECIAL_LANGUAGE_DISPLAY_NAMES.values())
    for candidates in _AMBIGUOUS_SHORT_LANGUAGE_VALUES.values():
        values.extend(candidates)
    return tuple(dict.fromkeys(values))


def _resolve_language(requested_value):
    folded = fold_value(requested_value)
    # A value made only of separators folds to nothing. It is a request with no
    # content, not a name to derive, so ask (the closed fields do the same).
    if not folded:
        return _language_resolution(requested_value, UNKNOWN)

    for alias, canonical in LANGUAGE_NAME_ALIASES.items():
        if fold_value(alias) == folded:
            return _language_resolution(requested_value, CANONICAL, [canonical])

    for spelling, canonical in _SPECIAL_LANGUAGE_DISPLAY_NAMES.items():
        if fold_value(spelling) == folded:
            return _language_resolution(requested_value, CANONICAL, [canonical])

    # A bare token with two readings asks before anything can claim it. This
    # runs before the round-trip check because an ambiguous token's own
    # candidates are offered values (``ga`` is in the map and ``Ga`` is one of
    # its answers), and the round-trip must not pick one reading silently.
    # The comparison folds case and whitespace so ``SO`` and `` so`` cannot slip
    # past and come back as a derived ``SO``. The one exception is the exact
    # spelling of an offered answer (``Ga``): that is the user's pick, and
    # ``normalize_constraints`` keeps its case for that reason
    # (``is_ambiguous_token_answer``); every other value arrives lower-cased.
    stripped = requested_value.strip()
    for token, candidates in _AMBIGUOUS_SHORT_LANGUAGE_VALUES.items():
        if fold_value(token) != folded:
            continue
        if stripped in candidates:
            return _language_resolution(requested_value, CANONICAL, [stripped])
        return _language_resolution(requested_value, AMBIGUOUS, candidates)

    # A value offered by an earlier clarification must round-trip byte for byte.
    # This check runs before title-casing, which would incorrectly turn the
    # connector in ``So (Democratic Republic of Congo)`` into ``Of``.
    for canonical in _offered_language_values():
        if fold_value(canonical) == folded:
            return _language_resolution(requested_value, CANONICAL, [canonical])

    # A short ISO/BCP 47 shape is not a full language name. Ask rather than
    # guess which language the customer meant. The LLM returns with a full name
    # (for example ``so`` -> Somali), which this function then normalizes.
    if _LANGUAGE_TAG_PATTERN.fullmatch(requested_value.strip().casefold()):
        return _language_resolution(requested_value, UNKNOWN)

    if not _is_language_name(requested_value):
        return _language_resolution(requested_value, UNKNOWN)
    if any(character in _LANGUAGE_APOSTROPHES for character in requested_value):
        return _language_resolution(requested_value, UNKNOWN)
    # A parenthesis or a connector word has producer casing that is not
    # word-initial (``So (Democratic Republic of Congo)``), and a derived value
    # goes to Search as an exact ``Metadata.Languages`` value, where a casing
    # miss is a silent empty result. Ask instead of guessing.
    if "(" in requested_value or ")" in requested_value:
        return _language_resolution(requested_value, UNKNOWN)
    if any(word in _LANGUAGE_CONNECTORS for word in re.split(r"[ -]", requested_value.casefold())):
        return _language_resolution(requested_value, UNKNOWN)

    # Public-Hub language metadata uses English display names. Constraint input
    # is lower-cased before it reaches this contract, so capitalizing the first
    # alphabetic character of each space- or hyphen-separated word restores
    # names such as Somali, Haitian Creole and Guinea-Bissau Creole. Only names
    # made of letters, spaces and hyphens reach this point.
    return _language_resolution(
        requested_value, DERIVED, [_capitalize_language_words(requested_value)]
    )


def resolve_search_values(key, requested_value, match_mode="exact"):
    """Resolve one requested value to the exact document value(s) to search.

    ``match_mode`` is ``"exact"`` or ``"substring"`` and mirrors how the
    snapshot path matches the same constraint key. Raises ``KeyError`` for a
    key the contract does not cover (``size`` has its own bucket map; ``name``,
    ``bedrock``, and ``customization`` are not discovery values).
    """
    if key in _CLOSED_CONTRACTS:
        return _resolve_closed(key, requested_value, match_mode)
    if key in _RULE_BASED_FIELDS:
        return _resolve_language(requested_value)
    if key in _OPEN_FIELDS:
        return ContractResolution(
            key=key,
            requested_value=requested_value,
            status=OPEN,
            document_field=_OPEN_FIELDS[key],
            values=(requested_value,),
        )
    raise KeyError(f"No discovery metadata contract covers constraint key {key!r}")


def canonical_size_values(size_bucket):
    """Return the producer ModelSize values inside one selectable size bucket."""
    return SIZE_BUCKET_CANONICAL_VALUES.get(size_bucket, ())


def canonical_values_for_requests():
    """Return the closed vocabularies, keyed like ``available_values``.

    Values keep the document's casing; constraint requests are matched
    case-insensitively, so ``context_window:8k-32k`` reaches ``8K-32K``.
    Sizes are the selectable buckets, which the adapter expands to the
    producer's ModelSize values.
    """
    return {
        "tasks": sorted(TASK_VALUES, key=str.lower),
        "data_types": sorted(DATA_TYPE_VALUES, key=str.lower),
        "input_modalities": sorted(INPUT_MODALITY_VALUES, key=str.lower),
        "output_modalities": sorted(OUTPUT_MODALITY_VALUES, key=str.lower),
        "sizes": list(SIZE_BUCKET_CANONICAL_VALUES),
        "licenses": sorted(LICENSE_VALUES, key=str.lower),
        "context_windows": list(CONTEXT_WINDOW_VALUE_ORDER),
        "model_types": sorted(MODEL_TYPE_VALUES),
        "customization_techniques": list(CUSTOMIZATION_TECHNIQUE_VALUE_ORDER),
    }


def canonical_rules_for_requests():
    """Describe the fields that have a rule instead of a vocabulary."""
    aliases = ", ".join(f"{k} -> {v}" for k, v in LANGUAGE_NAME_ALIASES.items())
    return {
        "languages": (
            "English language names as the Hub publishes them, for example "
            "Somali or Haitian Creole. A name the catalog does not list is still "
            "searched. Code-shaped values must be clarified to a full name "
            "unless they match a known short name such as Lao, Ewe, or Ido. "
            f"Aliases: {aliases}."
        ),
        "providers": (
            "Any provider name. A name the catalog does not list is searched in "
            "every producer casing."
        ),
    }
