"""Record each model's endpoint config as one `decision` / `hosting-chosen` run-log entry.

Usage:
    python3 record_hosting.py --project-dir <project-dir> --step <step> --iteration <n>
        --hub-name <hub-name> [--region <region>]
        --model <model-id>=<config-name|none|auto> [--model ...]
        [--instance-type <model-id>=<instance-type> ...] [--replaces <entry-id>]

The agent chooses the inference config of each model (Step 5A of
`references/select-for-deployment.md`); this script does the rest. For each model it reads the
live Hub document with `get_model_details.py`, checks the config, takes the config's default
instance type (or the `--instance-type` override, which must be one the config supports or was
benchmarked on, in its `benchmark_metrics`: Step 5A's capacity-reservation bias can pick one), and
writes the entry through the shared run-log writer (`directory-management/scripts/run_log.py`)
with `model_id`, `hub_name`, `hub_content_name`, `model_version`, `region`, `instance_type` and
`inference_config_name`. `none` is for a model with no labeled configs: it takes the document's
default instance type, or the first supported one when the Hub names no default. `auto`, with
`--instance-type`, records the config the SDK deploys for that type when no config is named: the
first ranked config, in the document's `InferenceConfigRankings`, whose supported types hold it
(every config by name when the document has no ranking).

Every model and config is checked before anything is written, so a refused one writes nothing;
a writer failure part way through leaves the entries already written. `--replaces` records, as
`replaces_entry`, the id of the endpoint config entry a change replaces (one `--model` with it).
Prints a JSON list of the written entries: `id` and the seven fields above. Exit codes: 0 written, 1 a Hub
read failed, 2 invalid arguments, config or instance type, 3 the run-log writer failed.
"""

import argparse
import json
import os
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parent
_RUN_LOG_SCRIPTS = _SCRIPTS.parents[1] / "directory-management" / "scripts"
for _path in (_SCRIPTS, _RUN_LOG_SCRIPTS):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))

from get_model_details import get_model_details  # noqa: E402
from hub_api import HubApiError, HubRequest  # noqa: E402
from run_log import RunLogError, write_entry  # noqa: E402

NO_CONFIG = "none"
AUTO = "auto"


class HostingError(ValueError):
    """An argument, config or instance type the script refuses."""


def _pairs(values, flag):
    pairs = {}
    for value in values or []:
        name, sep, choice = value.partition("=")
        if not sep or not name or not choice:
            raise HostingError(f"{flag} takes <model-id>=<value>, got {value!r}")
        if name in pairs:
            raise HostingError(f"{flag} names {name} twice")
        pairs[name] = choice
    return pairs


def _allowed(config):
    # A config publishes its supported types and, in `benchmark_metrics`, the types it was
    # measured on; Step 5A's capacity-reservation bias can pick a type from either list.
    benchmarked = config.get("benchmark_metrics")
    return list(config.get("supported_instance_types") or []) + (
        list(benchmarked) if isinstance(benchmarked, dict) else []
    )


def _ranked(details):
    # The configs the SDK considers for an instance type when none is named: the ranked ones,
    # in ranking order, or every config by name when the document has no ranking
    # (get_top_config_from_ranking in sagemaker-core).
    configs = details.get("inference_configs") or {}
    rankings = details.get("config_rankings")
    if rankings:
        return [name for name in rankings if name in configs]
    return sorted(configs)


def choose_hosting(details, config_name, instance_type=None):
    """The (instance_type, inference_config_name) one model's endpoint config records."""
    configs = details.get("inference_configs") or {}
    if config_name == AUTO:
        # The config the SDK deploys for an instance type when none is named: the first
        # config, in the document's ranking, that publishes the type.
        if not instance_type:
            raise HostingError(f"{details['model_id']}: auto needs --instance-type")
        if not configs:
            supported = details.get("supported_instance_types") or []
            if supported and instance_type not in supported:
                raise HostingError(
                    f"{details['model_id']}: {instance_type} is not a supported instance type "
                    f"({', '.join(supported)})"
                )
            return instance_type, None
        for name in _ranked(details):
            if instance_type in (configs[name].get("supported_instance_types") or []):
                return instance_type, name
        raise HostingError(
            f"{details['model_id']}: no config publishes {instance_type} ({sorted(configs)})"
        )
    if config_name == NO_CONFIG:
        if configs:
            raise HostingError(
                f"{details['model_id']} has labeled configs; name one of {sorted(configs)}"
            )
        supported = details.get("supported_instance_types") or []
        default = details.get("default_instance_type") or (supported[0] if supported else None)
        allowed = supported
        recorded_config = None
    else:
        if config_name not in configs:
            raise HostingError(
                f"{details['model_id']} has no config {config_name!r}; its configs are "
                f"{sorted(configs) or 'none'}"
            )
        default = configs[config_name].get("default_instance_type")
        allowed = _allowed(configs[config_name])
        recorded_config = config_name
    chosen = instance_type or default
    if not chosen:
        raise HostingError(f"{details['model_id']} names no instance type for {config_name!r}")
    if instance_type and allowed and instance_type not in allowed:
        raise HostingError(
            f"{details['model_id']}: {instance_type} is not an instance type of "
            f"{config_name!r} ({', '.join(allowed)})"
        )
    return chosen, recorded_config


def record_hosting(
    project_dir,
    step,
    iteration,
    hub_name,
    models,
    region=None,
    instance_types=None,
    replaces=None,
    read=get_model_details,
):
    """Check every model, then write one hosting-chosen entry each; return the written entries."""
    instance_types = instance_types or {}
    if replaces and len(models) != 1:
        raise HostingError("--replaces names the entry of one model; pass one --model with it")
    unknown = sorted(set(instance_types) - set(models))
    if unknown:
        raise HostingError(f"--instance-type names models without --model: {', '.join(unknown)}")
    planned = []
    for model_id, config_name in models.items():
        details = read(HubRequest(hub_name=hub_name, model_name=model_id, region_name=region))
        chosen, recorded_config = choose_hosting(details, config_name, instance_types.get(model_id))
        planned.append(
            {
                "model_id": details["model_id"],
                "hub_name": details["hub_name"],
                "hub_content_name": details["hub_content_name"],
                "model_version": details["model_version"],
                "region": details["region"],
                "instance_type": chosen,
                "inference_config_name": recorded_config,
            }
        )
    written = []
    for fields in planned:
        if replaces:
            fields["replaces_entry"] = replaces
        entry_id = write_entry(
            project_dir,
            kind="decision",
            step=step,
            iteration=iteration,
            status="hosting-chosen",
            **fields,
        )
        written.append(
            {"id": entry_id, **{k: v for k, v in fields.items() if k != "replaces_entry"}}
        )
    return written


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--step", required=True)
    parser.add_argument("--iteration", type=int, required=True)
    parser.add_argument("--hub-name", required=True)
    parser.add_argument("--region")
    parser.add_argument(
        "--model",
        action="append",
        required=True,
        help="<model-id>=<config-name>, <model-id>=none for no labeled configs, or <model-id>=auto with --instance-type",
    )
    parser.add_argument(
        "--instance-type",
        action="append",
        help="<model-id>=<instance-type>, a type that model's config supports or was benchmarked on",
    )
    parser.add_argument(
        "--replaces", help="the id of the endpoint config entry this change replaces"
    )
    args = parser.parse_args(arguments)
    try:
        written = record_hosting(
            os.path.abspath(args.project_dir),
            args.step,
            args.iteration,
            args.hub_name,
            _pairs(args.model, "--model"),
            region=args.region,
            instance_types=_pairs(args.instance_type, "--instance-type"),
            replaces=args.replaces,
        )
    except HubApiError as error:
        print(str(error), file=sys.stderr)
        return 1
    except RunLogError as error:
        print(f"record_hosting.py: the run-log writer failed: {error}", file=sys.stderr)
        return 3
    except HostingError as error:
        print(f"record_hosting.py: {error}", file=sys.stderr)
        return 2
    print(json.dumps(written))
    return 0


if __name__ == "__main__":
    sys.exit(main())
