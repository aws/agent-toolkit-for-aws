#!/usr/bin/env python3
"""Turn a label-distribution DQ job's report into the two files metric-derivation reads.

    dq_to_data_profile.py --metadata s3://<out>/<job>-<suffix>/metadata.json \\
        --sample specs/data_sample.jsonl \\
        --profile manifests/data_profile.json

    # or name the aggregate report directly (S3 URI or local path):
    dq_to_data_profile.py --report s3://<out>/<job>-<suffix>/aggregate/quality_report.json ...

The job is the one `references/label-distribution-spec.md` describes: `code!` aggregate criteria
only, run by `../../dataset-quality/references/bring-your-own-spec.md` on its skill-caller lane.
This reads straight from S3 with PySDK's `S3Downloader` when given `s3://` URIs; nothing is downloaded, the dataset is never
opened. With `--metadata`, the report path is taken from `Reports.Aggregate[0]`, so the output
folder's random suffix never has to be typed. Local paths also work (tests).

Writes (each to a temp name then renamed, so a failure leaves no partial file):

- the sample file — the `representative_sample` rows verbatim, one JSON object per line, in the
  order the job returned them. This is `data-inspection.md` Step 5's `specs/data_sample.jsonl`.
- the profile file — a JSON object with `row_count`, `rows_missing_target`, `label_distribution`,
  `label_set_sizes`, `label_distribution_by_group` (when the job ran with a group field), and
  `sample_allocation`. `data-inspection.md` Step 4 describes the label distribution from this file.

  A criterion the job ran but returned no value for (it failed, or found no labels) is written as
  the string `unknown`, with the report's reason under `unknown_reasons`, so the pages that read the
  profile take their `unknown` path instead of computing from null. A criterion the spec does not
  contain (`label_distribution_by_group` in the no-group template) stays null: it does not apply.

Exits non-zero with a message if the report has no spec-eval section or the sample came back empty:
metric-derivation cannot proceed without a sample.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


def _read_text(uri: str) -> str:
    if uri.startswith("s3://"):
        # PySDK, imported here so local paths and the tests need no SDK or AWS credentials.
        from sagemaker.core import Attribution, set_attribution
        from sagemaker.core.s3 import S3Downloader

        set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)
        return S3Downloader.read_file(uri)
    with open(uri, "r", encoding="utf-8") as handle:
        return handle.read()


def _load(uri: str) -> dict[str, Any]:
    return json.loads(_read_text(uri))


def aggregate_report_uri(metadata: dict[str, Any]) -> str:
    """The aggregate report path recorded in the job's metadata.json."""
    paths = (metadata.get("Reports") or {}).get("Aggregate") or []
    if not paths:
        raise SystemExit("metadata.json has no Reports.Aggregate entry -- pass --report instead")
    return paths[0]


def spec_result(report: dict[str, Any]) -> dict[str, Any]:
    """The spec-eval result block of an aggregate report, whichever shape the report uses."""
    section = report.get("spec_eval")
    if isinstance(section, list):
        section = section[0].get("result", section[0]) if section else None
    elif isinstance(section, dict) and "result" in section:
        section = section["result"]
    if not isinstance(section, dict):
        raise SystemExit("report has no spec_eval section -- was this a label-distribution job?")
    return section


UNKNOWN = "unknown"


def _value(spec: dict[str, Any], criterion_id: str) -> Any:
    return (spec.get("aggregate_criteria", {}).get(criterion_id) or {}).get("value")


def _profile_value(spec: dict[str, Any], criterion_id: str, unknown: dict[str, str]) -> Any:
    """A criterion's value; `unknown` (reason recorded) when it ran without one; None when the
    spec has no such criterion."""
    criteria = spec.get("aggregate_criteria") or {}
    if criterion_id not in criteria:
        return None
    entry = criteria.get(criterion_id) or {}
    value = entry.get("value")
    if value is None:
        unknown[criterion_id] = str(
            entry.get("reason") or entry.get("justification") or "no value returned"
        )
        return UNKNOWN
    return value


def convert(report_path: str, sample_path: str, profile_path: str) -> dict[str, Any]:
    report = _load(report_path)
    spec = spec_result(report)

    sample = _value(spec, "representative_sample") or {}
    rows = sample.get("rows") or []
    if not rows:
        raise SystemExit(
            "representative_sample returned no rows -- metric-derivation needs a sample"
        )

    sample_out = Path(sample_path)
    _write_atomic(sample_out, "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows))

    unknown: dict[str, str] = {}
    row_count_value = _profile_value(spec, "row_count", unknown)
    if isinstance(row_count_value, dict):
        row_count = row_count_value.get("rows")
        rows_missing_target = row_count_value.get("rows_missing_target")
        if row_count is None:
            unknown["row_count"] = "row_count returned no rows key"
            row_count = UNKNOWN
        if rows_missing_target is None:
            unknown["rows_missing_target"] = "row_count returned no rows_missing_target key"
            rows_missing_target = UNKNOWN
    else:
        row_count = UNKNOWN if row_count_value is None else row_count_value
        rows_missing_target = UNKNOWN
        unknown["rows_missing_target"] = "row_count returned no dictionary"
        if row_count_value is None:
            unknown["row_count"] = "criterion missing from the report"

    # Required in both templates: a missing one is a failed job, not a criterion that does not apply.
    required = {}
    for criterion_id in ("label_distribution", "label_set_sizes"):
        value = _profile_value(spec, criterion_id, unknown)
        if value is None:
            unknown[criterion_id] = "criterion missing from the report"
            value = UNKNOWN
        required[criterion_id] = value

    profile = {
        "row_count": row_count,
        "rows_missing_target": rows_missing_target,
        "label_distribution": required["label_distribution"],
        "label_set_sizes": required["label_set_sizes"],
        "label_distribution_by_group": _profile_value(spec, "label_distribution_by_group", unknown),
        "unknown_reasons": unknown,
        "sample_allocation": sample.get("allocation") or {},
        "sample_rows": len(rows),
        "report_path": report_path,
    }
    if unknown:
        print(
            "dq_to_data_profile: recorded as unknown: "
            + "; ".join(f"{k} ({v})" for k, v in sorted(unknown.items())),
            file=sys.stderr,
        )
    _write_atomic(Path(profile_path), json.dumps(profile, indent=2, ensure_ascii=False) + "\n")
    return profile


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--metadata", help="s3://.../metadata.json of the job (preferred)")
    source.add_argument(
        "--report", help="aggregate/quality_report.json URI, when metadata is not at hand"
    )
    parser.add_argument("--sample", required=True, help="where to write specs/data_sample.jsonl")
    parser.add_argument(
        "--profile", required=True, help="where to write manifests/data_profile.json"
    )
    args = parser.parse_args(argv)

    report_path = args.report or aggregate_report_uri(_load(args.metadata))
    profile = convert(report_path, args.sample, args.profile)
    print(json.dumps({k: profile[k] for k in ("row_count", "sample_rows", "sample_allocation")}))


if __name__ == "__main__":
    main()
