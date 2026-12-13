"""Custom aggregation over a classification run: per-class and joint metrics.

Fill the three placeholders below, then check this aggregator with `validate_aggregator.py` before
it is uploaded. It imports only the standard library; the validator checks any other import
against what the sandbox has, which installs nothing at run time.

The service calls `init(context)` once, `update(state, batch, context)` once per batch of
samples, and `compute(state, context)` once, which returns `[{"name", "value"}, ...]`. The
state here is a confusion matrix of plain counts, so it accumulates across batches and the result
does not depend on how the samples are batched or ordered.

Counting follows the service's classification metrics. A sample whose true label is missing or
outside `LABELS` is not counted (`samples_skipped`). A sample whose true label is a label but whose
prediction is not counts as a miss of its true class — a false negative for that class, a false
positive for none (`samples_unparsed`).

`compute` reports `samples_counted`, `samples_skipped` and `samples_unparsed`, and over the counted
samples `accuracy`, `balanced_accuracy`, `macro_f1`, `weighted_f1`, `cohen_kappa` and
`precision_<label>`, `recall_<label>` and `f1_<label>` per label for up to 64 labels, above which
the per-label metrics are dropped to stay inside `MAX_METRICS`. `macro_f1` is the mean
of F1 over every label in `LABELS`; `weighted_f1` weights each label by its true-sample count;
`balanced_accuracy` is the mean recall over the labels with at least one true sample; `cohen_kappa`
is over the counted samples, an unparsed prediction agreeing with no label. A ratio with a zero
denominator is `0.0`. With no counted sample only the three counts are returned, so a condition on
a ratio is not evaluable rather than failed.
"""
# NOTEBOOK_EXEMPT: the aggregator the sandbox imports and runs from S3, not a notebook template.

import math
import re

# The label set, as the true labels spell them: at least two, each one once. Replace the quoted
# token, its quotes included, with the quoted labels, as in ["routine", "soon", "urgent"].
LABELS = ["[LABEL_SET]"]
# Dotted path to the sample field holding the true label.
TRUE_LABEL_PATH = "[TRUE_LABEL_PATH]"
# Dotted path to the sample field holding the model's predicted label.
PREDICTED_LABEL_PATH = "[PREDICTED_LABEL_PATH]"

MAX_METRICS = 200
SUFFIX_LIMIT = 48


def _normalized(value):
    """`value` as a label is matched: trimmed of space and trailing punctuation, lowercased; a
    boolean is `true` or `false`, a whole number its integer."""
    if isinstance(value, bool):  # before any numeric check: a bool is an int
        value = "true" if value else "false"
    elif isinstance(value, float) and math.isfinite(value) and value.is_integer():
        value = int(value)
    return " ".join(str(value).strip().strip(".\"'").lower().split())


def _check_placeholders():
    """Stop with what to fix when a placeholder is unfilled or the label set is unusable."""
    unfilled = [label for label in LABELS if not isinstance(label, str) or not label or "[" in label]
    if unfilled or len(LABELS) < 2:
        raise ValueError(
            'LABELS must hold at least two filled label strings, as in ["routine", "urgent"]'
        )
    if len(set(LABELS)) != len(LABELS):
        raise ValueError("LABELS repeats a label; list each label once")
    collisions = [label for label in LABELS
                  if [_normalized(other) for other in LABELS].count(_normalized(label)) > 1]
    if collisions:
        raise ValueError(f"these labels are one label once normalized, so no sample can be "
                         f"attributed to either: {', '.join(repr(label) for label in collisions)}")
    for name, path in (("TRUE_LABEL_PATH", TRUE_LABEL_PATH), ("PREDICTED_LABEL_PATH", PREDICTED_LABEL_PATH)):
        if not isinstance(path, str) or not path or "[" in path:
            raise ValueError(f'{name} must be a sample field path, as in "target"')


_check_placeholders()


def _metric_suffixes():
    """One identifier suffix per label, in label order: the label slugged, and when that is taken
    `_2`, `_3`, ... until it is none of the suffixes already assigned, so no two labels name one
    metric. `SUFFIX_LIMIT` keeps `precision_<suffix>` inside the 64 characters a name may have,
    the `_N` included."""
    suffixes = []
    for label in LABELS:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").lower()
        if not slug or slug[0].isdigit():
            slug = "class_" + slug
        slug = slug[:SUFFIX_LIMIT].strip("_") or "class"
        suffix, attempt = slug, 1
        while suffix in suffixes:
            attempt += 1
            suffix = f"{slug}_{attempt}"
        suffixes.append(suffix)
    return suffixes


SUFFIXES = _metric_suffixes()
CANONICAL = {_normalized(label): label for label in LABELS}


def _field(sample, path):
    """The value at a dotted path of the sample, or None when the path is not there."""
    node = sample
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return None
        node = node[key]
    return node


def _label(value):
    """The label `value` names once normalized, or None when it names none of `LABELS`."""
    if value is None or isinstance(value, (dict, list)):
        return None
    return CANONICAL.get(_normalized(value))


def _ratio(numerator, denominator):
    """`numerator / denominator`, or 0.0 when that is undefined or not finite."""
    if not denominator:
        return 0.0
    value = numerator / denominator
    return value if math.isfinite(value) else 0.0


def _mean(values):
    return _ratio(sum(values), len(values))


def init(context):
    return {"matrix": {truth: {prediction: 0 for prediction in LABELS} for truth in LABELS},
            "unparsed": {truth: 0 for truth in LABELS}, "skipped": 0}


def update(state, batch, context):
    for sample in batch:
        truth = _label(_field(sample, TRUE_LABEL_PATH))
        if truth is None:
            state["skipped"] += 1
            continue
        prediction = _label(_field(sample, PREDICTED_LABEL_PATH))
        if prediction is None:
            state["unparsed"][truth] += 1
        else:
            state["matrix"][truth][prediction] += 1
    return state


def compute(state, context):
    matrix, unparsed = state["matrix"], state["unparsed"]
    support = {label: sum(matrix[label].values()) + unparsed[label] for label in LABELS}
    predicted = {label: sum(matrix[truth][label] for truth in LABELS) for label in LABELS}
    counted = sum(support.values())
    correct = sum(matrix[label][label] for label in LABELS)

    metrics = [
        {"name": "samples_counted", "value": float(counted)},
        {"name": "samples_skipped", "value": float(state["skipped"])},
        {"name": "samples_unparsed", "value": float(sum(unparsed.values()))},
    ]
    if not counted:
        return metrics

    precision, recall, f1 = {}, {}, {}
    for label in LABELS:
        true_positives = matrix[label][label]
        precision[label] = _ratio(true_positives, predicted[label])
        recall[label] = _ratio(true_positives, support[label])
        f1[label] = _ratio(2 * precision[label] * recall[label], precision[label] + recall[label])

    present = [label for label in LABELS if support[label]]
    accuracy = _ratio(correct, counted)
    chance = _ratio(sum(support[label] * predicted[label] for label in LABELS), counted * counted)

    metrics += [
        {"name": "accuracy", "value": accuracy},
        {"name": "balanced_accuracy", "value": _mean([recall[label] for label in present])},
        {"name": "macro_f1", "value": _mean([f1[label] for label in LABELS])},
        {"name": "weighted_f1", "value": _ratio(sum(support[label] * f1[label] for label in LABELS), counted)},
        {"name": "cohen_kappa", "value": _ratio(accuracy - chance, 1.0 - chance)},
    ]
    per_class = [
        {"name": f"{measure}_{suffix}", "value": values[label]}
        for label, suffix in zip(LABELS, SUFFIXES)
        for measure, values in (("precision", precision), ("recall", recall), ("f1", f1))
    ]
    if len(metrics) + len(per_class) <= MAX_METRICS:
        metrics.extend(per_class)
    return metrics


# The smoke test's entry point; the service imports this file and never executes it as a
# script.
if __name__ == "__main__":
    import json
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
