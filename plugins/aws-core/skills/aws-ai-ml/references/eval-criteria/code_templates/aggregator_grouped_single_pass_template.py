"""Independent check on the grouped aggregator's metrics, for `validate_aggregator.py` to compare.

Fill the same five placeholders as the aggregator, with the same values. `single_pass(samples)`
holds every counted sample as one row of (subset, group, true class, hit) and reads each metric off
those rows, so the batched aggregator is checked against a result a reader can confirm by eye. It
imports only the standard library.

The metric names and definitions, counting and skipping included, are the ones
`aggregator_grouped_source_template.py` documents.
"""
# NOTEBOOK_EXEMPT: a check `validate_aggregator.py` runs, not a notebook template.

import json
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

for _name, _value, _fill in (
    ("GROUP_PATH", GROUP_PATH, 'a sample field path, as in "metadata.original_record.task_name"'),
    ("TRUE_LABEL_PATH", TRUE_LABEL_PATH, 'a sample field path, as in "target"'),
    ("PREDICTED_LABEL_PATH", PREDICTED_LABEL_PATH, 'a sample field path, as in "output"'),
):
    if not isinstance(_value, str) or not _value or "[" in _value:
        raise ValueError(f"{_name} must be {_fill}")
if not isinstance(SUBSET_PATH, str) or "[" in SUBSET_PATH:
    raise ValueError('SUBSET_PATH must be a sample field path, or "" when every group forms '
                     "one set")
if not isinstance(ANSWER_KEY, str) or "[" in ANSWER_KEY:
    raise ValueError('ANSWER_KEY must be the key the label sits under, as in "label", or "" when '
                     "the answer is the bare label")


def _read(sample, path):
    """The value at a dotted path of the sample, or None when the path is not there."""
    value = sample
    for key in path.split("."):
        if not isinstance(value, dict) or key not in value:
            return None
        value = value[key]
    return value


def _text(value):
    """`value` as the data spells it, or None when it is no scalar: a boolean is `true` or
    `false`, a whole number its integer."""
    if value is True:
        return "true"
    if value is False:
        return "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if not float("-inf") < value < float("inf"):
            return None
        return str(int(value)) if value.is_integer() else str(value)
    return value if isinstance(value, str) else None


def _object_in(text):
    """The last top-level JSON object `text` holds, ignoring whatever sits around it, or None."""
    reader = json.JSONDecoder()
    found, resume = None, 0
    for position, character in enumerate(text):
        if character != "{" or position < resume:
            continue  # not an opening brace, or one inside the object just read
        try:
            found, resume = reader.raw_decode(text, position)
        except (ValueError, RecursionError):  # RecursionError: nested deeper than json reads
            continue
    return found


def _answer(value):
    """The label the model's answer holds, or None when it holds none."""
    if not ANSWER_KEY:
        text = _text(value)
        return text.strip() or None if text is not None else None
    holder = value if isinstance(value, dict) else None
    if holder is None and isinstance(value, str):
        holder = _object_in(value)
    label = holder.get(ANSWER_KEY) if isinstance(holder, dict) else None
    return label.strip() or None if isinstance(label, str) else None


def _gold(value):
    """The true label. With `ANSWER_KEY` set it may also be the label itself, at the path or
    under the key: a string with no object in it, a boolean or a number."""
    if ANSWER_KEY:
        holder = _object_in(value) if isinstance(value, str) else value
        if isinstance(holder, dict):
            value = holder.get(ANSWER_KEY)
    text = _text(value)
    return text.strip() or None if text is not None else None


def _name_in(sample, path):
    """The group or subset the sample names, or None when that field names none."""
    text = _text(_read(sample, path))
    return text.strip() or None if text is not None else None


def _exact(label):
    """Whether this true label is matched exactly: one character, or digits only."""
    return len(label) == 1 or label.isdigit()


def _suffixes(values, fallback, limit, reserved=()):
    """One identifier suffix per value, in order: the value slugged, or the first of `<slug>_2`,
    `<slug>_3`, ... no earlier value took and none of `reserved`, so no two values name one
    metric."""
    taken = []
    for value in values:
        slug = re.sub(r"[^A-Za-z0-9]+", "_", value).strip("_").lower()
        if not slug or slug[0].isdigit():
            slug = fallback + "_" + slug
        slug = slug[:limit].strip("_") or fallback
        options = [slug] + [f"{slug}_{number}"
                            for number in range(2, len(values) + len(reserved) + 2)]
        taken.append(next(option for option in options
                          if option not in taken and option not in reserved))
    return taken


def single_pass(samples: list[dict]) -> dict[str, float]:
    """Every metric of the aggregator, computed in one pass over all of the samples."""
    rows = []      # (subset, group, true class, 1 when the answer is the true label) once counted
    skipped = 0    # samples with no group, no subset or no true label, which are not counted
    unparsed = 0   # counted samples whose answer holds no label, each of them wrong
    for sample in samples:
        group = _name_in(sample, GROUP_PATH)
        subset = _name_in(sample, SUBSET_PATH) if SUBSET_PATH else ""
        truth = _gold(_read(sample, TRUE_LABEL_PATH))
        if group is None or subset is None or truth is None:
            skipped += 1
            continue
        prediction = _answer(_read(sample, PREDICTED_LABEL_PATH))
        if prediction is None:
            unparsed += 1
            hit = 0
        elif _exact(truth):
            hit = int(prediction == truth)
        else:
            hit = int(prediction.casefold() == truth.casefold())
        rows.append((subset, group, truth if _exact(truth) else truth.casefold(), hit))

    metrics = {"samples_counted": float(len(rows)), "samples_skipped": float(skipped),
               "samples_unparsed": float(unparsed)}
    if not rows:
        return metrics

    subsets = sorted({subset for subset, _, _, _ in rows})
    if len(metrics) + 4 * len(subsets) > MAX_METRICS:
        raise ValueError(f"SUBSET_PATH names {len(subsets)} subsets; with 4 metrics each and the "
                         f"3 counts that is more than the {MAX_METRICS} an aggregation may return")
    pairs = [(subset, group) for subset in subsets
             for group in sorted({row[1] for row in rows if row[0] == subset})]
    hits = {pair: [row[3] for row in rows if (row[0], row[1]) == pair] for pair in pairs}
    balanced = {}
    for subset, group in pairs:
        group_rows = [row for row in rows if (row[0], row[1]) == (subset, group)]
        recalls = [sum(row[3] for row in group_rows if row[2] == label)
                   / sum(1 for row in group_rows if row[2] == label)
                   for label in sorted({row[2] for row in group_rows})]
        balanced[(subset, group)] = sum(recalls) / len(recalls)

    prefixes = _suffixes(subsets, "subset", SUBSET_LIMIT) if SUBSET_PATH else [""]
    for subset, prefix in zip(subsets, prefixes):
        mine = [pair for pair in pairs if pair[0] == subset]
        counted = [row[3] for row in rows if row[0] == subset]
        head = prefix + "_" if prefix else ""
        metrics[head + "macro_accuracy"] = sum(
            sum(hits[pair]) / len(hits[pair]) for pair in mine) / len(mine)
        metrics[head + "macro_balanced_accuracy"] = sum(balanced[pair] for pair in mine) / len(mine)
        metrics[head + "micro_accuracy"] = sum(counted) / len(counted)
        metrics[head + "groups"] = float(len(mine))

    reserved = {name[len("accuracy_"):] for name in metrics if name.startswith("accuracy_")}
    per_group = {f"accuracy_{suffix}": sum(hits[pair]) / len(hits[pair])
                 for pair, suffix in zip(pairs, _suffixes([group for _, group in pairs],
                                                          "group", GROUP_LIMIT, reserved))}
    if len(metrics) + len(per_group) <= MAX_METRICS:
        metrics.update(per_group)
    return metrics


# The smoke test's entry point; what this prints is compared with the aggregator's result.
if __name__ == "__main__":
    import sys

    json.dump(single_pass([json.loads(line) for line in sys.stdin.buffer if line.strip()]),
              sys.stdout)
