#!/usr/bin/env python3
"""Report and close out a serverful fine-tune pipeline run: train, register, link (and evaluate).

    finish_serverful_run.py --execution-arn ARN [--region REGION]
        [--mlflow-app-arn ARN --run-id ID]
        [--project-dir DIR --step NAME --iteration N [--run-log-writer-dir DIR]]
        [--json]

One call does what the agent otherwise writes by hand each time:

1. Reads the execution, its steps, the training job and the registered package.
2. Prints the status and the instance the job ran on. A job started from an instance
   preference list has no `ResourceConfig.InstanceType`; the chosen type is
   `ResourceConfig.SelectedInstanceType`, with `SelectedInstanceCount`.
3. When the execution has ended and `--project-dir` is given, appends one `job` entry to the
   run log: `completed`, `failed` or `stopped`, with the execution ARN, the training job, the
   selected instance, the package and the failed steps. It writes nothing twice for one
   execution and status, and nothing while the execution is still running.
4. When the execution Succeeded and `--mlflow-app-arn` and `--run-id` are given, sets the
   `model_package_arn` tag on that run, from the `register` step's package. The legacy
   Experiments Result column reads that tag, because a classic training job never fills
   `OutputModelPackageArn`. Needs the `mlflow` and `sagemaker-mlflow` packages.

Exit code 0: the execution ended and everything asked for was done. 3: the execution is still
running (the status is printed, nothing is written). 4: the run-log entry was written (--project-dir) but the MLflow
step failed (for example mlflow is not installed); fix the cause and run again, which skips the
entry that exists. 1: an error, printed to stderr.
"""

import argparse
import json
import os
import sys
from pathlib import Path

TERMINAL = {"Succeeded": "completed", "Failed": "failed", "Stopped": "stopped"}
RUN_LOG_STATUS_FIELDS = (
    "training_job_arn",
    "selected_instance_type",
    "selected_instance_count",
    "model_package_arn",
)


def _steps(sm, execution_arn):
    steps, token = [], None
    while True:
        kwargs = {"PipelineExecutionArn": execution_arn}
        if token:
            kwargs["NextToken"] = token
        page = sm.list_pipeline_execution_steps(**kwargs)
        steps += page.get("PipelineExecutionSteps", [])
        token = page.get("NextToken")
        if not token:
            return steps


def read_run(sm, execution_arn):
    """The facts about one execution, read from the service. Never raises on a missing piece."""
    execution = sm.describe_pipeline_execution(PipelineExecutionArn=execution_arn)
    steps = _steps(sm, execution_arn)
    run = {
        "execution_arn": execution_arn,
        "status": execution["PipelineExecutionStatus"],
        "steps": {s["StepName"]: s.get("StepStatus") for s in steps},
        "failed_steps": [s["StepName"] for s in steps if s.get("StepStatus") == "Failed"],
        "failure_reason": execution.get("FailureReason"),
        "training_job_arn": None,
        "training_job_status": None,
        "secondary_status": None,
        "selected_instance_type": None,
        "selected_instance_count": None,
        "billable_seconds": None,
        "model_package_arn": None,
    }
    for step in steps:
        meta = step.get("Metadata") or {}
        if (meta.get("TrainingJob") or {}).get("Arn") and run["training_job_arn"] is None:
            run["training_job_arn"] = meta["TrainingJob"]["Arn"]
        if (meta.get("RegisterModel") or {}).get("Arn"):
            run["model_package_arn"] = meta["RegisterModel"]["Arn"]
    if run["training_job_arn"]:
        try:
            job = sm.describe_training_job(TrainingJobName=run["training_job_arn"].split("/")[-1])
        except (
            Exception
        ):  # noqa: BLE001 -- not visible yet or throttled: report the execution, read the job next time
            job = {}
        resources = job.get("ResourceConfig") or {}
        run["training_job_status"] = job.get("TrainingJobStatus")
        run["secondary_status"] = job.get("SecondaryStatus")
        # InstanceType is empty for a job started from an instance preference list.
        run["selected_instance_type"] = resources.get("SelectedInstanceType") or resources.get(
            "InstanceType"
        )
        run["selected_instance_count"] = (
            resources.get("SelectedInstanceCount") or resources.get("InstanceCount") or None
        )
        # Optional: absent until the job has billed time, and on some stopped or failed jobs.
        run["billable_seconds"] = job.get("BillableTimeInSeconds")
        if job.get("FailureReason") and not run["failure_reason"]:
            run["failure_reason"] = job["FailureReason"]
    return run


def describe(run):
    """The status lines the agent reports to the customer."""
    lines = [
        f"Execution {run['status']}. Steps: "
        + ", ".join(f"{k} {v}" for k, v in run["steps"].items())
    ]
    if run["training_job_arn"]:
        lines.append(
            f"Training job {run['training_job_arn'].split('/')[-1]}: "
            f"{run['training_job_status']} ({run['secondary_status']})"
        )
        if run["selected_instance_type"]:
            count = run["selected_instance_count"] or 1
            lines.append(
                f"Instance: {count} x {run['selected_instance_type']} (ResourceConfig.SelectedInstanceType)"
            )
        else:
            lines.append(
                "Instance: not assigned yet (ResourceConfig.SelectedInstanceType is empty until the job gets one)"
            )
        if run["billable_seconds"] is not None:
            # Seconds and instances only: the skill gives no rate, total or estimate.
            lines.append(
                f"Billable time: {run['billable_seconds']} s x {run['selected_instance_count'] or 1} instance(s)"
            )
    if run["model_package_arn"]:
        lines.append(f"Model package: {run['model_package_arn']}")
    if run["failed_steps"]:
        lines.append(
            f"Failed steps: {', '.join(run['failed_steps'])}. Reason: {run['failure_reason'] or 'not reported'}"
        )
    return lines


def _load_run_log(writer_dir):
    candidates = [writer_dir] if writer_dir else []
    candidates.append(str(Path(__file__).resolve().parents[2] / "directory-management" / "scripts"))
    for directory in candidates:
        if directory and os.path.isfile(os.path.join(directory, "run_log.py")):
            sys.path.insert(0, directory)
            import run_log  # noqa: E402

            return run_log
    raise SystemExit(
        "run_log.py not found: pass --run-log-writer-dir (directory-management/scripts)"
    )


def record_result(run_log, run, project_dir, step, iteration):
    """Append the result entry once per execution and status. Returns the id, or None if present."""
    status = TERMINAL[run["status"]]
    # Keyed by execution and status only, so a call with another --step writes no second entry.
    existing = run_log.read_entries(
        project_dir, kind="job", status=status, arn=run["execution_arn"]
    )
    if existing:
        return None
    fields = {k: run[k] for k in RUN_LOG_STATUS_FIELDS if run.get(k) is not None}
    if run["failed_steps"]:
        fields["failed_steps"] = run["failed_steps"]
    if run["failure_reason"]:
        fields["failure_reason"] = run["failure_reason"]
    return run_log.record_job(
        project_dir,
        step=step,
        iteration=iteration,
        status=status,
        arn=run["execution_arn"],
        **fields,
    )


def tag_run(app_arn, run_id, package_arn):
    import mlflow  # needs mlflow and sagemaker-mlflow; the app ARN is the tracking URI

    mlflow.set_tracking_uri(app_arn)
    client = mlflow.tracking.MlflowClient()
    client.set_tag(run_id, "model_package_arn", package_arn)
    return client.get_run(run_id).data.tags.get("model_package_arn")


def end_run(app_arn, run_id, status):
    """End a run the training container may never have ended (a failed or stopped execution)."""
    import mlflow  # needs mlflow and sagemaker-mlflow; the app ARN is the tracking URI

    mlflow.set_tracking_uri(app_arn)
    client = mlflow.tracking.MlflowClient()
    if client.get_run(run_id).info.status == "RUNNING":
        client.set_terminated(run_id, status)
    return client.get_run(run_id).info.status


def main(argv=None, sm=None):
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--execution-arn", required=True)
    p.add_argument("--region", default=None)
    p.add_argument("--mlflow-app-arn")
    p.add_argument("--run-id")
    p.add_argument("--project-dir")
    p.add_argument("--step", default="fine-tune-model", help="plan step name, kebab-case")
    p.add_argument("--iteration", type=int, default=0)
    p.add_argument("--run-log-writer-dir")
    p.add_argument("--json", action="store_true", help="print one JSON object instead of lines")
    a = p.parse_args(argv)
    if bool(a.mlflow_app_arn) != bool(a.run_id):
        p.error("--mlflow-app-arn and --run-id go together")

    try:
        return _finish(a, sm)
    except SystemExit:
        raise
    except (
        Exception
    ) as error:  # noqa: BLE001 -- the docstring's exit code 1, with the error on stderr
        print(f"Error: {type(error).__name__}: {error}", file=sys.stderr)
        return 1


def _finish(a, sm):
    if sm is None:
        import boto3

        region = a.region or a.execution_arn.split(":")[3]
        sm = boto3.client("sagemaker", region_name=region)
    run = read_run(sm, a.execution_arn)
    out = {"run": run, "run_log_entry": None, "tag": None}
    for line in [] if a.json else describe(run):
        print(line)
    if run["status"] not in TERMINAL:
        if a.json:
            print(json.dumps(out))
        else:
            print("The execution has not ended: nothing was written. Ask again later.")
        return 3

    # A failed run-log write must not leave the MLflow run RUNNING: it is reported after the MLflow step.
    record_error = None
    if a.project_dir:
        try:
            out["run_log_entry"] = record_result(
                _load_run_log(a.run_log_writer_dir), run, a.project_dir, a.step, a.iteration
            )
            if not a.json:
                print(
                    f"Run log: {out['run_log_entry'] or 'a ' + TERMINAL[run['status']] + ' entry for this execution already exists'}"
                )
        except (
            Exception
        ) as error:  # noqa: BLE001 -- reported as exit 1 once the MLflow step has run
            record_error = f"{type(error).__name__}: {error}"
            out["run_log_error"] = record_error
            print(f"The run-log entry was not written: {record_error}", file=sys.stderr)
    # The run-log entry is already written, so an MLflow failure is reported as partial (exit 4).
    mlflow_error = None
    try:
        if a.mlflow_app_arn and run["status"] in ("Failed", "Stopped"):
            # A run the job never reached (a capacity failure, a stop) would otherwise stay RUNNING.
            out["run_status"] = end_run(
                a.mlflow_app_arn, a.run_id, "FAILED" if run["status"] == "Failed" else "KILLED"
            )
            if not a.json:
                print(f"MLflow run {a.run_id}: {out['run_status']}")
        if a.mlflow_app_arn and run["status"] == "Succeeded":
            if not run["model_package_arn"]:
                # The result entry is written; only the tag is missing, so the close-out still succeeds.
                print(
                    "Warning: no registered package on this execution, so the run was not tagged.",
                    file=sys.stderr,
                )
                out["tag"] = None
            else:
                out["tag"] = tag_run(a.mlflow_app_arn, a.run_id, run["model_package_arn"])
                if not a.json:
                    print(f"MLflow run {a.run_id}: model_package_arn = {out['tag']}")
    except Exception as error:  # noqa: BLE001 -- reported as exit 4, the entry above stays written
        mlflow_error = f"{type(error).__name__}: {error}"
        out["mlflow_error"] = mlflow_error
        print(
            f"The run-log entry is written, but the MLflow step failed: {mlflow_error}",
            file=sys.stderr,
        )
    if a.json:
        print(json.dumps(out))
    if record_error:
        return 1
    if mlflow_error:
        # Exit 4 only when a run-log entry exists; with no --project-dir nothing was written, so it is an error.
        return 4 if a.project_dir else 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
