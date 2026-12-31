"""Drop train rows whose question is also in the held-out (step-6 evaluation) file.

Usage:
    python drop_eval_overlap.py --train TRAIN.jsonl --train-field FIELD
        --heldout HELDOUT.jsonl [--heldout-field query] --out OUT.jsonl

The SDK refuses a prompt optimization run when an APO row's `query` is also a
held-out row's `query`, so repeats are removed from the train set BEFORE it is
split (overview.md, "Optimization and held-out rows"). Two texts are the same
question when they are equal after normalization: leading and trailing whitespace
removed, lowercased, and every run of whitespace collapsed to one space.

Arguments:
    --train          the raw train JSONL file (local path), read line by line.
    --train-field    the train rows' raw input field, the one the step-5
                     transformation turns into `query` (for example `question`).
    --heldout        the held-out JSONL file the step-6 evaluation scored (local
                     path), flat `{query, response}` rows.
    --heldout-field  the held-out rows' input field (default `query`).
    --out            where to write the kept train rows: a new file, never the
                     train or held-out file.

Output: one JSON object on stdout with `train_rows`, `dropped`, `kept`, `out`, and
up to five `examples` of dropped questions. Exit status 0 on success; 2 with the
reason on stderr when an argument or a row is invalid (a train row without the
field, a line that is not a JSON object, or an existing --out file). Rows are
written unchanged and in their input order.
"""

import argparse
import json
import os
import re
import sys

MAX_EXAMPLES = 5
_SPACE_RE = re.compile(r"\s+")


class OverlapError(ValueError):
    """An argument or an input row is invalid."""


def normalize(text):
    """The overlap key: stripped, lowercased, whitespace runs collapsed to one space."""
    return _SPACE_RE.sub(" ", str(text).strip().lower())


def _rows(path):
    with open(path, encoding="utf-8") as handle:
        for number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as error:
                raise OverlapError(f"{path} line {number} is not JSON: {error}")
            if not isinstance(row, dict):
                raise OverlapError(f"{path} line {number} is not a JSON object")
            yield number, line, row


def heldout_keys(path, field):
    keys = set()
    for number, _, row in _rows(path):
        value = row.get(field)
        if not isinstance(value, str) or not value.strip():
            raise OverlapError(f"{path} line {number} has no non-empty string `{field}`")
        keys.add(normalize(value))
    return keys


def drop_overlap(train, train_field, heldout, heldout_field, out):
    paths = {os.path.realpath(p) for p in (train, heldout)}
    if os.path.realpath(out) in paths:
        raise OverlapError("--out must be a new file, not the train or held-out file")
    if os.path.exists(out):
        raise OverlapError(f"--out {out} already exists; write the kept rows to a new file")
    keys = heldout_keys(heldout, heldout_field)
    total, dropped = 0, 0
    examples: list = []
    tmp = out + ".partial"
    try:
        with open(tmp, "w", encoding="utf-8") as sink:
            for number, line, row in _rows(train):
                value = row.get(train_field)
                if not isinstance(value, str):
                    raise OverlapError(f"{train} line {number} has no string `{train_field}`")
                total += 1
                if normalize(value) in keys:
                    dropped += 1
                    if len(examples) < MAX_EXAMPLES:
                        examples.append(value)
                    continue
                sink.write(line if line.endswith("\n") else line + "\n")
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return {
        "train_rows": total,
        "dropped": dropped,
        "kept": total - dropped,
        "out": out,
        "examples": examples,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--train", required=True)
    parser.add_argument("--train-field", required=True)
    parser.add_argument("--heldout", required=True)
    parser.add_argument("--heldout-field", default="query")
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    try:
        summary = drop_overlap(
            args.train, args.train_field, args.heldout, args.heldout_field, args.out
        )
    except (OverlapError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
