#!/usr/bin/env python3
"""Estimate the token length of a dataset's longest row from a dataset-quality report.

Usage:
    python3 estimate_row_tokens.py --quality-report <quality_report.json> [--tokens-per-char 0.5] [--margin 0.1] [--rows-total N]
    python3 estimate_row_tokens.py --max-chars N [--tokens-per-char 0.5] [--margin 0.1] [--rows-total N]

Inputs:
    --quality-report  The ``aggregate/quality_report.json`` of a dataset-quality job that ran
                      ``character_count`` on the dataset's text columns. The report gives one
                      maximum per column, not per row, so the sum of the columns' maxima is used:
                      an upper bound on the longest row (max_row_chars_basis
                      dq_sum_of_column_maxima, is_upper_bound true, column_max_chars per column).
                      With chosen and rejected columns the prompt's maximum counts twice, as the
                      DPO trainer packs each pair as 2 x prompt + chosen + rejected.
    --max-chars       A longest-row character count the customer gave, in place of
                      --quality-report. Never a figure computed by reading the data locally.
    --tokens-per-char The ratio applied to the characters (default 0.5, conservative for English).
    --margin          Safety margin added to the estimate (default 0.1, 10 percent).
    --rows-total      Dataset row count, when the quality report does not give one.

The script reads no dataset: compute selection takes the figures from the dataset-quality job or
the customer (../references/compute-row-length.md).

Output (JSON):
    {"longest_row_tokens": <int>, "method": "dq_chars_x_fixed_ratio", "is_estimate": true,
     "max_row_chars": <int>, "tokens_per_char": <float>, "margin": <float>,
     "rows_total": <int or null>, "max_row_chars_basis": "dq_sum_of_column_maxima" | "given",
     "column_max_chars": {<column>: <int>} or null, "is_upper_bound": <bool>}

Errors print one ``Error:`` line on stderr and exit 1. The script makes no network call.
"""

import argparse
import json
import math
import sys
from typing import Any

DQ_BASIS = "dq_sum_of_column_maxima"
GIVEN_BASIS = "given"
DEFAULT_TOKENS_PER_CHAR = 0.5
DEFAULT_MARGIN = 0.1


def column_name(view, index):
    """Return the column a character_count run measured, from its view, else run_<index>."""
    for key in ("Text", "Column"):
        value = (view or {}).get(key)
        if isinstance(value, str) and value:
            return value[len("dq_input__") :] if value.startswith("dq_input__") else value
    return f"run_{index}"


def column_maxima_from_report(report):
    """Return ({column: character_count max}, total rows or None) from a quality report."""
    runs = report.get("character_count")
    if not isinstance(runs, list) or not runs:
        raise ValueError("the quality report has no character_count runs")
    maxima: dict[Any, Any] = {}
    for index, run in enumerate(runs):
        value = ((run or {}).get("result") or {}).get("max")
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            raise ValueError("a character_count run has no numeric max")
        name = column_name((run or {}).get("view"), index)
        maxima[name] = max(int(value), maxima.get(name, 0))
    rows = report.get("total_samples")
    return maxima, rows if isinstance(rows, int) and not isinstance(rows, bool) else None


def max_chars_from_report(report):
    """Return (sum of each column's character_count max, total rows or None) from a quality report.

    The report gives one maximum per column, not per row, and the longest prompt and the longest
    completion can be in different rows. Their sum is an upper bound on the longest row. With
    chosen and rejected columns the prompt counts twice, as the DPO trainer packs it.
    """
    maxima, rows = column_maxima_from_report(report)
    total = sum(maxima.values())
    if {"prompt", "chosen", "rejected"} <= set(maxima):
        total += maxima["prompt"]
    return total, rows


def estimate(
    max_chars, tokens_per_char=DEFAULT_TOKENS_PER_CHAR, margin=DEFAULT_MARGIN, rows_total=None
):
    """Return the estimate dict for a character maximum at a fixed tokens-per-character ratio."""
    if tokens_per_char <= 0:
        raise ValueError("the tokens-per-character ratio must be positive")
    if max_chars <= 0:
        raise ValueError("the maximum row length in characters must be positive")
    if margin < 0:
        raise ValueError("the margin must not be negative")
    return {
        "longest_row_tokens": math.ceil(tokens_per_char * max_chars * (1 + margin)),
        "method": "dq_chars_x_fixed_ratio",
        "is_estimate": True,
        "max_row_chars": int(max_chars),
        "tokens_per_char": tokens_per_char,
        "margin": margin,
        "rows_total": rows_total,
    }


def with_basis(result, basis, column_maxima=None):
    """Label where max_row_chars came from: the report's column-maxima sum, or a given figure."""
    result["max_row_chars_basis"] = basis
    result["column_max_chars"] = column_maxima
    result["is_upper_bound"] = basis == DQ_BASIS
    return result


def main(argv):
    """Run the CLI with the arguments after the script name."""
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--quality-report")
    source.add_argument("--max-chars", type=int)
    parser.add_argument("--tokens-per-char", type=float, default=DEFAULT_TOKENS_PER_CHAR)
    parser.add_argument("--margin", type=float, default=DEFAULT_MARGIN)
    parser.add_argument("--rows-total", type=int, default=None)
    args = parser.parse_args(argv)
    try:
        rows_total = args.rows_total
        if args.quality_report:
            with open(args.quality_report, encoding="utf-8") as handle:
                report = json.load(handle)
            column_maxima, _ = column_maxima_from_report(report)
            max_chars, report_rows = max_chars_from_report(report)
            rows_total = rows_total if rows_total is not None else report_rows
            result = with_basis(
                estimate(max_chars, args.tokens_per_char, args.margin, rows_total),
                DQ_BASIS,
                column_maxima,
            )
        else:
            result = with_basis(
                estimate(args.max_chars, args.tokens_per_char, args.margin, rows_total), GIVEN_BASIS
            )
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result))


if __name__ == "__main__":
    main(sys.argv[1:])
