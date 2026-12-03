import json
import os
import sys
from typing import Any, Dict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from get_deployable_models import SUPPORTED_CUSTOMIZATION_TECHNIQUES  # noqa: E402

"""
Filters deployable models based on constraints from a use case spec.

Usage:
    python filter_deployable_models.py <models_json_file> [constraint:value ...]

Behavior:
    Models are excluded when they lack metadata for a filtered field OR when
    their metadata positively mismatches a constraint. Only models with matching
    metadata for every applied filter are included in results.

    Multiple values for the same key are OR-ed together. For example:
        size:1b size:1b-10b size:7b
    matches models with ANY of those sizes.

    `language` is the exception: every language value must match, so
        language:spanish language:german
    matches only models that list both. `/` inside one value lists
    alternatives, so
        language:spanish/german
    matches models that list either. Every model is assumed to handle English,
    so a value that includes english never removes a model:
        language:english language:spanish
    checks Spanish only.

    Different keys are AND-ed together. For example:
        size:<=10b data_type:text
    matches models that have size <=10b AND data type text.

Constraints (all optional, repeatable):
    data_type:<value>      - Match against 'data_types' field (substring match)
    input_modality:<value> - Match against 'input_modalities' field (substring match)
    output_modality:<value>- Match against 'output_modalities' field (substring match)
    license:<value>        - Match against 'license' field (substring match)
    size:<value>           - Match against 'size' field (exact match)
    context_window:<value> - Match against 'context_window' field (exact match)
    language:<value>       - Match against 'languages' field (substring match; every
                             language value must match; `a/b` matches either)
    model_type:<value>     - Match against 'model_type' field (exact match)
    provider:<value>       - Match against 'provider' field (substring match)
    bedrock:<true|false>                  - Filter by Bedrock eligibility
    customization:true                    - Require customization capability
    customization_technique:<value>       - Match a validated fine-tuning technique exactly
                                            (see references/select-for-deployment.md)
    name:<value>                          - Match model 'name' (substring, case-insensitive)
    model_access:<value>                  - Match against 'model_access' field (exact match:
                                            subscription, gated, or open; unknown matches a List
                                            summary with no access keyword and is a List-only value
                                            that the SageMakerPublicHub Search path rejects)

Example:
    python filter_deployable_models.py models.json "data_type:text" "size:<=10b" "size:11b-70b"
"""

# `task` was removed as a filter key. The hint names its replacement so the caller fixes the next call.
TASK_KEY = "task"
TASK_KEY_HINT = (
    ". The hub's task tags are not a filter: map the use case to data_type, input_modality, and "
    "output_modality (select-for-deployment.md Step 2b)"
)

VALID_KEYS = {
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
}


LANGUAGE_ALTERNATIVE_SEPARATOR = "/"
ASSUMED_LANGUAGE = "english"


def language_groups(values):
    """Split `language` values into groups: every group must match, any language in a group may.

    Each `language:` value is one group, so `language:spanish language:german` needs
    both. A value with `/` is a group of alternatives, so `language:spanish/german`
    needs either one. `/` is safe unquoted in a shell command.
    """
    groups = []
    for value in values:
        group = [
            part.strip() for part in value.split(LANGUAGE_ALTERNATIVE_SEPARATOR) if part.strip()
        ]
        if group:
            groups.append(group)
    return groups


def required_language_groups(values):
    """The language groups a model is actually checked against.

    Every model is assumed to handle English, whatever its tags say, so a group
    that includes English is always met and is dropped: `language:english`
    checks nothing, and `language:english language:spanish` checks Spanish only.
    """
    return [group for group in language_groups(values) if ASSUMED_LANGUAGE not in group]


def matches(model, constraints):
    """Check if a model matches all constraints.

    Models are excluded when they lack metadata for a filtered field OR when
    their metadata positively mismatches the constraint.

    Multiple values for the same key are OR-ed (match any), except `language`:
    each `language` value must match, and `/` inside one value lists
    alternatives (see language_groups).
    Different keys are AND-ed (must match all).

    Args:
        model: Model dict with metadata fields.
        constraints: Dict of filter key -> list of values.
    """
    for key, values in constraints.items():
        if key == "data_type":
            data_types = model.get("data_types", None)
            if data_types is None:
                return False
            if not any(v in d.lower() for v in values for d in data_types):
                return False

        elif key == "input_modality":
            modalities = model.get("input_modalities", None)
            if modalities is None:
                return False
            if not any(v in m.lower() for v in values for m in modalities):
                return False

        elif key == "output_modality":
            modalities = model.get("output_modalities", None)
            if modalities is None:
                return False
            if not any(v in m.lower() for v in values for m in modalities):
                return False

        elif key == "license":
            model_license = model.get("license", None)
            if model_license is None:
                return False
            if not any(v in model_license.lower() for v in values):
                return False

        elif key == "size":
            model_size = model.get("size", None)
            if model_size is None:
                return False
            if not any(v == model_size.lower() for v in values):
                return False

        elif key == "context_window":
            ctx = model.get("context_window", None)
            if ctx is None:
                return False
            if not any(v == ctx.lower() for v in values):
                return False

        elif key == "language":
            groups = required_language_groups(values)
            if not groups:
                continue
            languages = model.get("languages", None)
            if languages is None:
                return False
            listed = [lang.lower() for lang in languages]
            for group in groups:
                if not any(v in lang for v in group for lang in listed):
                    return False

        elif key == "model_type":
            mt = model.get("model_type", None)
            if mt is None:
                return False
            if not any(v == mt.lower() for v in values):
                return False

        elif key == "provider":
            provider = model.get("provider", None)
            if provider is None:
                return False
            if not any(v in provider.lower() for v in values):
                return False

        elif key == "bedrock":
            bedrock_val = model.get("bedrock_eligible", None)
            if bedrock_val is None:
                return False
            # Use last value for bedrock (true/false is binary)
            value = values[-1]
            if value == "true" and not bedrock_val:
                return False
            elif value == "false" and bedrock_val:
                return False

        elif key == "customization":
            # Search supports the positive capability only. Keep fallback
            # behavior identical instead of treating an absent capability as
            # a supported negative filter.
            if values[-1] != "true" or not model.get("customization_capable", False):
                return False

        elif key == "customization_technique":
            techniques = model.get("customization_techniques")
            if techniques is None:
                return False
            if not any(value == technique.lower() for value in values for technique in techniques):
                return False

        elif key == "name":
            model_name = model.get("name", "").lower()
            if not any(v in model_name for v in values):
                return False

        elif key == "model_access":
            model_access = model.get("model_access", None)
            if model_access is None:
                return False
            if not any(v == model_access.lower() for v in values):
                return False

    return True


def sort_models_newest_first(models):
    """Return models sorted deterministically, newest first.

    The ordering is total and stable, so identical input always produces
    identical output:

      1. Models WITH an ``original_creation_time`` come before models that lack
         one. Undated models are pushed to the end.
      2. Among dated models, sort by ``original_creation_time`` DESCENDING
         (most recent first). Creation times are ISO 8601 strings, which
         compare correctly lexicographically.
      3. ``name`` ASCENDING (case-insensitive) is the tie-breaker applied
         throughout. It orders dated models that share a creation time AND
         alphabetizes the undated group among themselves at the end. So if
         four models are undated, all four sit at the end of the list sorted
         A -> Z relative to each other.

    Implementation note: we split into dated/undated groups and use Python's
    stable sort with two passes (name ascending, then time descending), rather
    than a single composite key. This avoids comparing ``None`` to strings and
    avoids any per-character math on the timestamp: ISO 8601 strings of
    DIFFERENT lengths (e.g. with vs. without fractional seconds, since
    ``datetime.isoformat()`` omits microseconds when they are zero) compare
    correctly as-is under ``reverse=True``, whereas a per-character inversion
    would let a shorter string become a prefix of a longer one and sort wrong.

    Args:
        models: List of model dicts.

    Returns:
        A new sorted list (the input list is not mutated).
    """

    def name_key(model):
        return (model.get("name") or "").lower()

    dated = [m for m in models if m.get("original_creation_time") is not None]
    undated = [m for m in models if m.get("original_creation_time") is None]

    # Stable two-pass sort for the dated group: establish the name (A->Z)
    # tie-break first, then sort by time descending. Because the sort is
    # stable, models sharing a creation time keep the name ordering.
    dated.sort(key=name_key)
    dated.sort(key=lambda m: m["original_creation_time"], reverse=True)

    # Undated group: alphabetical by name.
    undated.sort(key=name_key)

    return dated + undated


def filter_models(models, constraints):
    """Apply every constraint and return the existing deterministic order.

    The public-Hub Search adapter reuses this complete List-and-filter behavior
    only when Search fails. Keeping one function for the CLI, private Hubs, and
    public fallback prevents their matching semantics from drifting.
    """
    return sort_models_newest_first([model for model in models if matches(model, constraints)])


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print(
            "Usage: python filter_deployable_models.py <models_json_file> [constraint:value ...]",
            file=sys.stderr,
        )
        sys.exit(1)

    models_file = sys.argv[1]
    raw_constraints = sys.argv[2:] if len(sys.argv) > 2 else []

    # Parse constraints — accumulate multiple values per key
    constraints: Dict[Any, Any] = {}
    for c in raw_constraints:
        if ":" not in c:
            print(
                f"Warning: Ignoring malformed constraint (no ':' separator): {c}", file=sys.stderr
            )
            continue
        key, value = c.split(":", 1)
        if key not in VALID_KEYS:
            hint = TASK_KEY_HINT if key == TASK_KEY else ""
            print(
                f"Warning: Unrecognized constraint key '{key}'. Valid keys: {', '.join(sorted(VALID_KEYS))}{hint}",
                file=sys.stderr,
            )
            continue
        value = value.lower()
        if key == "customization_technique" and value not in SUPPORTED_CUSTOMIZATION_TECHNIQUES:
            supported = ", ".join(
                technique.upper() for technique in SUPPORTED_CUSTOMIZATION_TECHNIQUES
            )
            print(
                "Error: customization_technique has no validated workflow for "
                f"{value!r}. Choose one of: {supported}.",
                file=sys.stderr,
            )
            sys.exit(1)
        if key == "language" and not language_groups([value]):
            print(f"Error: language constraint has no language: {c}", file=sys.stderr)
            sys.exit(1)
        constraints.setdefault(key, []).append(value)

    # Load models
    try:
        with open(models_file, "r") as f:
            models = json.load(f)
    except FileNotFoundError:
        print(f"Error: File not found: {models_file}", file=sys.stderr)
        sys.exit(1)
    except json.JSONDecodeError as e:
        print(f"Error: Invalid JSON in {models_file}: {e}", file=sys.stderr)
        sys.exit(1)

    filtered = filter_models(models, constraints)

    # Output summary + results
    result = {
        "total_models": len(models),
        "filters_applied": constraints,
        "matched": len(filtered),
        "models": filtered,
    }

    print(json.dumps(result))
