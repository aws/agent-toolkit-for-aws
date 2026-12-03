"""Single-pass check on the aggregator's metrics, for `validate_aggregator.py` to compare.

Fill the same three placeholders as the aggregator, with the same values. `single_pass(samples)`
takes every sample at once and computes each metric the most direct way, so the batched aggregator
can be checked against something a reader can confirm by eye. It imports only the standard library.

The metric names and definitions, counting and skipping included, are the ones
`aggregator_source_template.py` documents.
"""
# NOTEBOOK_EXEMPT: a check `validate_aggregator.py` runs, not a notebook template.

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

def _text(value):
    """`value` as a label is matched: trimmed of space and trailing punctuation, lowercased; a
    boolean is `true` or `false`, a whole number its integer."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, float) and float("-inf") < value < float("inf") and value.is_integer():
        return str(int(value))  # 1.0 reads as the label "1"
    return " ".join(str(value).strip().strip(".\"'").lower().split())


if len(LABELS) < 2 or any(not isinstance(label, str) or not label or "[" in label for label in LABELS) \
        or len(set(LABELS)) != len(LABELS):
    raise ValueError('LABELS must hold at least two filled label strings, each once, as in ["routine", "urgent"]')
_SAME = [label for label in LABELS if [_text(other) for other in LABELS].count(_text(label)) > 1]
if _SAME:
    raise ValueError("these labels are one label once normalized, so no sample can be attributed "
                     "to either: " + ", ".join(repr(label) for label in _SAME))
if "[" in TRUE_LABEL_PATH or "[" in PREDICTED_LABEL_PATH:
    raise ValueError('TRUE_LABEL_PATH and PREDICTED_LABEL_PATH must be sample field paths, as in "target"')


def _suffixes():
    """One identifier suffix per label, in label order: the label slugged, or the first of
    `<slug>_2`, `<slug>_3`, ... no earlier label was given, so no two labels name one metric."""
    taken = []
    for label in LABELS:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", label).strip("_").lower()
        if not slug or slug[0].isdigit():
            slug = "class_" + slug
        slug = slug[:SUFFIX_LIMIT].strip("_") or "class"
        options = [slug] + [f"{slug}_{number}" for number in range(2, len(LABELS) + 2)]
        taken.append(next(option for option in options if option not in taken))
    return taken


def _read(sample, path):
    """The value at a dotted path of the sample, or None when the path is not there."""
    value = sample
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def _as_label(value):
    """The label `value` names once normalized, or None when it names none of `LABELS`."""
    if value is None or isinstance(value, (dict, list)):
        return None
    text = _text(value)
    for label in LABELS:
        if text == _text(label):
            return label
    return None


def single_pass(samples: list[dict]) -> dict[str, float]:
    """Every metric of the aggregator, computed in one pass over all of the samples."""
    pairs = []        # (true label, predicted label) of a counted sample with a parsed prediction
    unparsed = []     # true label of a counted sample whose prediction is not a label
    skipped = 0       # samples with no usable true label, which are not counted
    for sample in samples:
        truth = _as_label(_read(sample, TRUE_LABEL_PATH))
        if truth is None:
            skipped += 1
            continue
        prediction = _as_label(_read(sample, PREDICTED_LABEL_PATH))
        if prediction is None:
            unparsed.append(truth)
        else:
            pairs.append((truth, prediction))

    total = len(pairs) + len(unparsed)
    metrics = {"samples_counted": float(total), "samples_skipped": float(skipped),
               "samples_unparsed": float(len(unparsed))}
    if not total:
        return metrics

    supports, precisions, recalls, f1s = [], [], [], []
    per_class = {}
    for label, suffix in zip(LABELS, _suffixes()):
        hits = sum(1 for truth, prediction in pairs if truth == label and prediction == label)
        support = sum(1 for truth, _ in pairs if truth == label) + unparsed.count(label)
        predictions = sum(1 for _, prediction in pairs if prediction == label)
        precision = hits / predictions if predictions else 0.0
        recall = hits / support if support else 0.0
        supports.append(support)
        precisions.append(precision)
        recalls.append(recall)
        f1s.append(2 * precision * recall / (precision + recall) if precision + recall else 0.0)
        per_class[f"precision_{suffix}"] = precisions[-1]
        per_class[f"recall_{suffix}"] = recalls[-1]
        per_class[f"f1_{suffix}"] = f1s[-1]

    present = [index for index, support in enumerate(supports) if support]
    accuracy = sum(1 for truth, prediction in pairs if truth == prediction) / total
    chance = sum(
        supports[index] * sum(1 for _, prediction in pairs if prediction == label) / (total * total)
        for index, label in enumerate(LABELS)
    )

    metrics.update({
        "accuracy": accuracy,
        "balanced_accuracy": sum(recalls[index] for index in present) / len(present) if present else 0.0,
        "macro_f1": sum(f1s) / len(LABELS),
        "weighted_f1": sum(supports[index] * f1s[index] for index in range(len(LABELS))) / total,
        "cohen_kappa": (accuracy - chance) / (1.0 - chance) if 1.0 - chance else 0.0,
    })
    if len(metrics) + len(per_class) <= MAX_METRICS:
        metrics.update(per_class)
    return metrics


# The smoke test's entry point; what this prints is compared with the aggregator's result.
if __name__ == "__main__":
    import json
    import sys

    json.dump(single_pass([json.loads(line) for line in sys.stdin.buffer if line.strip()]),
              sys.stdout)
