"""Print a model's endpoint config: the instance type and inference config its endpoints run on.

Usage:
    python3 get_endpoint_config.py --project-dir <project-dir> --model <model-id> --region <region>
        [--model-version <version>]

A model's endpoint config is the newest run-log entry, in file order, among its
`decision` / `hosting-chosen` entries (written by `record_hosting.py`) and the `artifact` /
`deployed` entries of its JumpStart deployments
(`model-deployment/code_templates/deploy-jumpstart-sagemaker.py`), matched on `--model` (the
entry's `model_id` or `hub_content_name`: a private hub's ModelReference records the public model
id as `model_id`), `region` (`endpoint_region` on a `deployed` entry) and, when given,
`model_version`.

Prints one JSON object: `id` (the entry, for `record_hosting.py --replaces`), `kind`, `step`,
`iteration`, `hub_name`, `model_version`, `region`, `instance_type` and `inference_config_name`.
A `null` `inference_config_name` means: deploy with no config name, so the Hub's top-ranked config for the
instance type (or the model's only hosting, when it has no labeled configs) is used. Prints `null`
when the model has no endpoint config. Exit codes: 0 printed, 3 the run log could not be read.
"""

import argparse
import json
import sys
from pathlib import Path

_RUN_LOG_SCRIPTS = Path(__file__).resolve().parents[2] / "directory-management" / "scripts"
if str(_RUN_LOG_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_RUN_LOG_SCRIPTS))

from run_log import RunLogError, read_entries  # noqa: E402


def _region(entry):
    return (
        entry.get("endpoint_region") if entry.get("status") == "deployed" else entry.get("region")
    )


def _is_endpoint_config(entry):
    return (entry.get("kind"), entry.get("status")) in (
        ("decision", "hosting-chosen"),
        ("artifact", "deployed"),
    ) and entry.get("instance_type")


def get_endpoint_config(project_dir, model_id, region, model_version=None):
    """The newest endpoint config entry of the model, as printed, or None."""
    found = None
    for entry in read_entries(project_dir):
        if model_id not in (entry.get("model_id"), entry.get("hub_content_name")):
            continue
        if not _is_endpoint_config(entry) or _region(entry) != region:
            continue
        if model_version and entry.get("model_version") != model_version:
            continue
        found = entry
    if found is None:
        return None
    return {
        "id": found.get("id"),
        "kind": found.get("kind"),
        "step": found.get("step"),
        "iteration": found.get("iteration"),
        "hub_name": found.get("hub_name"),
        "model_version": found.get("model_version"),
        "region": region,
        "instance_type": found.get("instance_type"),
        "inference_config_name": found.get("inference_config_name"),
    }


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--model", required=True, help="the model's id or hub content name")
    parser.add_argument("--region", required=True)
    parser.add_argument("--model-version")
    args = parser.parse_args(arguments)
    try:
        config = get_endpoint_config(args.project_dir, args.model, args.region, args.model_version)
    except (OSError, RunLogError) as error:
        print(f"get_endpoint_config.py: the run log could not be read: {error}", file=sys.stderr)
        return 3
    print(json.dumps(config))
    return 0


if __name__ == "__main__":
    sys.exit(main())
