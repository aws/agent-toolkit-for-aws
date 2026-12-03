#!/usr/bin/env python3
"""Link an existing MLflow run to a training job the agent did not launch (references/onboard-external-training-job.md Step 4).

Usage:
    python3 training-jobs/scripts/onboard_external_training_job_link_run.py --region <region> \\
        --mlflow-app-arn <app arn> --run-id <run id> --training-job-name <job name> \\
        --technique <technique> --base-model <hf model id or name> --model-package-arn <package arn> \\
        [--project-id <project id>]

Reads the run with MLflow, tags it with the model's type, base model and package, and writes the run's
IDs onto the job's trial component (``<job>-aws-training-job``) as the five ``SageMaker.Mlflow*``
parameters, so the model shows in Experiments. It creates no run: a run made after the job ended would
hold no metrics. When a parameter of the same name already holds another value, it changes nothing and
exits 2 with the values it found. Prints one JSON object. Needs ``mlflow`` and ``sagemaker-mlflow``.
"""
import argparse
import json
import sys

LINK_KEYS = (
    "SageMaker.MlflowResourceArn",
    "SageMaker.MlflowExperimentId",
    "SageMaker.MlflowExperimentName",
    "SageMaker.MlflowRunId",
    "SageMaker.MlflowRunName",
)


def parse(argv):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--region", required=True)
    p.add_argument("--mlflow-app-arn", required=True)
    p.add_argument("--run-id", required=True)
    p.add_argument("--training-job-name", required=True)
    p.add_argument(
        "--technique", required=True, help="the technique; tagged in lowercase as run_type"
    )
    p.add_argument(
        "--base-model",
        required=True,
        help="the base model the check found (found.base_model.value), as registered in Step 3",
    )
    p.add_argument(
        "--model-package-arn", required=True, help="the versioned package ARN from Step 3"
    )
    p.add_argument("--project-id")
    return p.parse_args(argv)


def run_tags(args):
    tags = {
        "run_type": args.technique.lower(),
        "base_model": args.base_model,
        "sagemaker:training-job-name": args.training_job_name,
        "model_package_arn": args.model_package_arn,
    }
    if args.project_id:
        tags["sagemaker:project-id"] = args.project_id
    return tags


def link(sm, client, args):
    """Tag the run and write the link parameters. Returns (exit code, result)."""
    run = client.get_run(args.run_id)  # raises when the run is not in this app
    experiment = client.get_experiment(run.info.experiment_id)
    wanted = dict(
        zip(
            LINK_KEYS,
            (
                args.mlflow_app_arn,
                experiment.experiment_id,
                experiment.name,
                args.run_id,
                run.info.run_name,
            ),
        )
    )
    component = f"{args.training_job_name}-aws-training-job"
    existing = sm.describe_trial_component(TrialComponentName=component).get("Parameters") or {}
    clash = {
        k: existing[k].get("StringValue")
        for k in wanted
        if k in existing and existing[k].get("StringValue") != wanted[k]
    }
    if clash:
        return 2, {
            "error": f"{component} already carries other MLflow parameters; nothing was changed",
            "found": clash,
        }
    # Add missing tags only: a tag the customer's run already has with another value is kept and reported.
    current = dict(run.data.tags or {})
    kept = {}
    for key, value in run_tags(args).items():
        if key in current and current[key] != value:
            kept[key] = current[key]
            continue
        client.set_tag(args.run_id, key, value)
    missing = {k: {"StringValue": v} for k, v in wanted.items() if k not in existing}
    if missing:
        sm.update_trial_component(TrialComponentName=component, Parameters=missing)
    return 0, {
        "trial_component": component,
        "run_id": args.run_id,
        "experiment": experiment.name,
        "tags_kept": kept,
        "parameters_written": sorted(missing),
        "tags": run_tags(args),
    }


def main(argv=None, sm=None, client=None):
    args = parse(argv)
    if sm is None:
        import boto3

        sm = boto3.client("sagemaker", region_name=args.region)
    if client is None:
        import mlflow
        from mlflow.tracking import MlflowClient

        mlflow.set_tracking_uri(args.mlflow_app_arn)
        client = MlflowClient()
    try:
        code, result = link(sm, client, args)
    except Exception as e:  # noqa: BLE001 -- one error line for the agent to report
        print(json.dumps({"error": f"{type(e).__name__}: {e}"}))
        return 1
    print(json.dumps(result, indent=2))
    return code


if __name__ == "__main__":
    sys.exit(main())
