"""Custom aggregation over a grouped run: accuracy averaged over the groups of a subset.

Fill the five placeholders below, then check this aggregator with `validate_aggregator.py` before
it is uploaded. It imports only the standard library; the validator checks any other import
against what the sandbox has, which installs nothing at run time.

The service calls `init(context)` once, `update(state, batch, context)` once per batch of
samples, and `compute(state, context)` once, which returns `[{"name", "value"}, ...]`. The state
here is nested plain counts, per subset and per group, so it accumulates across batches and the
result does not depend on how the samples are batched or ordered.

Each sample names its group (`GROUP_PATH`), the subset of groups that group belongs to
(`SUBSET_PATH`, the empty string when every group forms one set), its true label
(`TRUE_LABEL_PATH`) and the model's answer (`PREDICTED_LABEL_PATH`). This aggregator decides
correctness itself, from those two labels, rather than averaging a per-sample metric.

With `ANSWER_KEY` set the answer carries the label under that key: a mapping, or the last
top-level JSON object in a string, whatever text, thinking block or code fence surrounds it, and
the label is that key's string entry; anything else holds no label. With `ANSWER_KEY` empty the
answer is the bare label: a string, a boolean as `true` or `false`, a whole number as its integer.
A true label reads the same way, except that with `ANSWER_KEY` set it may also be the label
itself, at the path or under the key: a string holding no JSON object, a boolean or a number,
which is how a label column spells it. Both sides are trimmed, and a true label of one character or
of digits only must be matched exactly, any other label case-insensitively.

A sample with no group, with no true label, or with no subset where `SUBSET_PATH` is set, is not
counted (`samples_skipped`). A counted sample whose answer holds no label is wrong and counts in
`samples_unparsed`.

`compute` reports `samples_counted`, `samples_skipped` and `samples_unparsed` over every sample,
and per subset `<subset>_macro_accuracy`, the mean over the subset's groups of the group's
accuracy (its correct samples over its samples); `<subset>_macro_balanced_accuracy`, the mean over
those groups of the group's balanced accuracy, itself the mean recall over the true labels present
in that group; `<subset>_micro_accuracy`, correct over samples across the subset; and
`<subset>_groups`, how many groups it holds. `<subset>` is the subset value as an identifier
suffix: every run of other characters becomes `_`, lowercased, a leading digit prefixed, and a
suffix already taken reads `_2`, `_3`, ... With `SUBSET_PATH` empty the names carry no prefix, as
in `macro_accuracy`. Per group it reports `accuracy_<group>`, the group slugged the same way and
unique across every group and against the names above, dropped altogether when the metrics would
not all fit inside `MAX_METRICS`. `compute` raises instead when the counts and the subset metrics
would exceed `MAX_METRICS`, which is `SUBSET_PATH` naming a high-cardinality column rather than
the few sets the groups sort into. A ratio with a zero denominator is `0.0`. With no counted
sample only the three counts are returned, so a condition on a ratio is not evaluable rather than
failed.
"""
# NOTEBOOK_EXEMPT: the aggregator the sandbox imports and runs from S3, not a notebook template.

import json
import math
import re

# Dotted path to the sample field naming the row's group, as in
# "metadata.original_record.task_name".
GROUP_PATH = "[GROUP_PATH]"
# Dotted path to the sample field naming the subset a group belongs to, as in
# "metadata.original_record.domain". Replace the quoted token with "" when every group forms
# one set.
SUBSET_PATH = "[SUBSET_PATH]"
# Dotted path to the sample field holding the true label.
TRUE_LABEL_PATH = "[TRUE_LABEL_PATH]"
# Dotted path to the sample field holding the model's answer.
PREDICTED_LABEL_PATH = "[PREDICTED_LABEL_PATH]"
# The key the model's answer holds the label under, as in "label". Replace the quoted token with
# "" when the answer is the bare label.
ANSWER_KEY = "[ANSWER_KEY]"

MAX_METRICS = 200
SUBSET_LIMIT = 32
GROUP_LIMIT = 40

# Each placeholder, whether it may be left empty, and what to fill it with.
PLACEHOLDERS = (
    ("GROUP_PATH", GROUP_PATH, False,
     'a sample field path, as in "metadata.original_record.task_name"'),
    ("SUBSET_PATH", SUBSET_PATH, True, 'a sample field path, or "" when every group forms one set'),
    ("TRUE_LABEL_PATH", TRUE_LABEL_PATH, False, 'a sample field path, as in "target"'),
    ("PREDICTED_LABEL_PATH", PREDICTED_LABEL_PATH, False, 'a sample field path, as in "output"'),
    ("ANSWER_KEY", ANSWER_KEY, True, 'the key the label sits under, as in "label", or "" when the '
                                     "answer is the bare label"),
)


def _check_placeholders():
    """Stop with what to fill when a placeholder is left as the template carries it."""
    for name, value, may_be_empty, fill in PLACEHOLDERS:
        if not isinstance(value, str) or "[" in value or (not value and not may_be_empty):
            raise ValueError(f"{name} must be {fill}")


_check_placeholders()


def _field(sample, path):
    """The value at a dotted path of the sample, or None when the path is not there."""
    node = sample
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _scalar(value):
    """`value` as the data spells it, or None when it is no scalar: a boolean is `true` or
    `false`, a whole number its integer."""
    if isinstance(value, bool):  # before any numeric check: a bool is an int
        return "true" if value else "false"
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return str(int(value)) if value.is_integer() else str(value)
    if isinstance(value, int):
        return str(value)
    return value if isinstance(value, str) else None


def _trimmed(text):
    """`text` without its surrounding space, or None when nothing is left of it."""
    return (text.strip() or None) if isinstance(text, str) else None


def _key(sample, path):
    """The group or subset the sample names, or None when that field names none."""
    return _trimmed(_scalar(_field(sample, path)))


def _last_object(text):
    """The last top-level JSON object in `text`, whatever surrounds it, or None when it holds
    none. Read left to right, an object that parses is taken whole, so one nested in it is never
    the answer."""
    decoder = json.JSONDecoder()
    found, position = None, text.find("{")
    while position >= 0:
        try:
            found, end = decoder.raw_decode(text, position)
        except (ValueError, RecursionError):  # RecursionError: nested deeper than json reads
            end = position + 1
        position = text.find("{", end)
    return found


def _label(value, gold=False):
    """The label `value` holds, or None when it holds none.

    `gold` reads a true label, which while `ANSWER_KEY` is set may also be the label itself, at
    the path or under the key: a string with no JSON object in it, a boolean or a number.
    """
    if not ANSWER_KEY:
        return _trimmed(_scalar(value))
    if isinstance(value, str):
        holder = _last_object(value)
        if holder is None:
            return _trimmed(value) if gold else None
    elif isinstance(value, dict):
        holder = value
    else:
        return _trimmed(_scalar(value)) if gold else None
    entry = holder.get(ANSWER_KEY)
    return _trimmed(_scalar(entry) if gold else entry)


def _exactly(truth):
    """Whether this true label is matched exactly: one character, or digits only."""
    return len(truth) == 1 or truth.isdigit()


def _correct(truth, prediction):
    """Whether the prediction is the true label under the dataset's matching rule."""
    if prediction is None:
        return 0
    if _exactly(truth):
        return int(prediction == truth)
    return int(prediction.casefold() == truth.casefold())


def _class_of(truth):
    """The true label as a class of its own: the labels one match treats as one are one class."""
    return truth if _exactly(truth) else truth.casefold()


def _ratio(numerator, denominator):
    """`numerator / denominator`, or 0.0 when that is undefined or not finite."""
    if not denominator:
        return 0.0
    value = numerator / denominator
    return value if math.isfinite(value) else 0.0


def _mean(values):
    return _ratio(sum(values), len(values))


def _suffixes(values, fallback, limit, taken=()):
    """One identifier suffix per value, in order: the value slugged, and when that is taken `_2`,
    `_3`, ... until it is none of the suffixes already assigned and none of `taken`, so no two
    values name one metric. `limit` keeps every name built on a suffix inside the 64 characters a
    name may have, the `_N` included."""
    suffixes = []
    for value in values:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").lower()
        if not slug or slug[0].isdigit():
            slug = f"{fallback}_{slug}"
        slug = slug[:limit].strip("_") or fallback
        suffix, attempt = slug, 1
        while suffix in suffixes or suffix in taken:
            attempt += 1
            suffix = f"{slug}_{attempt}"
        suffixes.append(suffix)
    return suffixes


def init(context):
    return {"subsets": {}, "counted": 0, "skipped": 0, "unparsed": 0}


def update(state, batch, context):
    for sample in batch:
        group = _key(sample, GROUP_PATH)
        subset = _key(sample, SUBSET_PATH) if SUBSET_PATH else ""
        truth = _label(_field(sample, TRUE_LABEL_PATH), gold=True)
        if group is None or subset is None or truth is None:
            state["skipped"] += 1
            continue
        prediction = _label(_field(sample, PREDICTED_LABEL_PATH))
        hit = _correct(truth, prediction)
        state["counted"] += 1
        state["unparsed"] += int(prediction is None)
        counts = state["subsets"].setdefault(subset, {}).setdefault(
            group, {"samples": 0, "correct": 0, "classes": {}})
        counts["samples"] += 1
        counts["correct"] += hit
        per_class = counts["classes"].setdefault(_class_of(truth), {"samples": 0, "correct": 0})
        per_class["samples"] += 1
        per_class["correct"] += hit
    return state


def compute(state, context):
    subsets = state["subsets"]
    metrics = [
        {"name": "samples_counted", "value": float(state["counted"])},
        {"name": "samples_skipped", "value": float(state["skipped"])},
        {"name": "samples_unparsed", "value": float(state["unparsed"])},
    ]
    if not state["counted"]:
        return metrics

    names = sorted(subsets)
    if len(metrics) + 4 * len(names) > MAX_METRICS:
        raise ValueError(f"SUBSET_PATH names {len(names)} subsets; with 4 metrics each and the 3 "
                         f"counts that is more than the {MAX_METRICS} an aggregation may return")
    prefixes = _suffixes(names, "subset", SUBSET_LIMIT) if SUBSET_PATH else [""]
    for subset, prefix in zip(names, prefixes):
        groups = list(subsets[subset].values())
        head = f"{prefix}_" if prefix else ""
        metrics += [
            {"name": f"{head}macro_accuracy",
             "value": _mean([_ratio(group["correct"], group["samples"]) for group in groups])},
            {"name": f"{head}macro_balanced_accuracy",
             "value": _mean([_mean([_ratio(counts["correct"], counts["samples"])
                                    for counts in group["classes"].values()])
                             for group in groups])},
            {"name": f"{head}micro_accuracy",
             "value": _ratio(sum(group["correct"] for group in groups),
                             sum(group["samples"] for group in groups))},
            {"name": f"{head}groups", "value": float(len(groups))},
        ]

    pairs = [(subset, group) for subset in names for group in sorted(subsets[subset])]
    taken = [metric["name"][len("accuracy_"):] for metric in metrics
             if metric["name"].startswith("accuracy_")]
    per_group = [
        {"name": f"accuracy_{suffix}",
         "value": _ratio(subsets[subset][group]["correct"], subsets[subset][group]["samples"])}
        for (subset, group), suffix in zip(
            pairs, _suffixes([group for _, group in pairs], "group", GROUP_LIMIT, taken))
    ]
    if len(metrics) + len(per_group) <= MAX_METRICS:
        metrics.extend(per_group)
    return metrics


# The smoke test's entry point; the service imports this file and never executes it as a
# script.
if __name__ == "__main__":
    import sys

    samples = [json.loads(line) for line in sys.stdin.buffer if line.strip()]
    size = int(sys.argv[1])
    context = {"contract_version": "1.0", "aggregation": "aggregation", "criteria": "criteria",
               "sample_count": len(samples)}
    state = init(context)
    for start in range(0, len(samples), size):
        state = update(state, samples[start:start + size], context)
        if state is None:
            sys.exit(f"update returned None after {start} samples; it must return the state, "
                     "which the next call and compute receive")
    json.dump(compute(state, context), sys.stdout)
