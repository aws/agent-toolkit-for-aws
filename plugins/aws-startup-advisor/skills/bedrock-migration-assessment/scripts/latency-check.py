#!/usr/bin/env python3
"""Latency check: how fast does each target model answer the application's own prompts, at the percentile that matters?

For an approved test set it calls each target model on the application's prompts, several times each, and reports the
response time at p50, p90 and a percentile the user chooses. When the user gives a budget, each target is within_budget or
over_budget at that percentile. `plan` is offline. `run` calls Bedrock on the user's account through bedrock_client.py, which
needs boto3 and aws-bedrock-token-generator.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, HERE / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


core = _load("bma_latency_core", "checks-core.py")
client_mod = _load("bma_latency_client", "bedrock_client.py")
CheckInputError = core.CheckInputError
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]$")  # it becomes part of the host name a request is sent to
STATUSES = ("within_budget", "over_budget", "no_budget_set", "not_measured")


def model_apis(args) -> dict[str, str]:
    if args.target:
        return dict(client_mod.parse_target(t) for t in args.target)
    return client_mod.model_apis_from_design(core._read_json(args.run_dir / "aws-design-ai.json", "design"))


def budgets_from_args(values: list[str], model_ids: list[str]) -> dict[str, int]:
    """`--budget-ms 1500` sets one budget for every model; `--budget-ms MODEL=1500` sets it per model. Repeatable."""
    out: dict[str, int] = {}
    for value in values:
        model, sep, ms = value.rpartition("=")
        number = ms if sep else value
        if not number.isdigit() or int(number) <= 0:
            raise CheckInputError("budget_invalid", f"{value!r} is not a positive whole number of milliseconds, or MODEL=milliseconds")
        if sep and model.strip():
            out[model.strip()] = int(number)
        else:
            for m in model_ids:
                out.setdefault(m, int(number))
    return out


def summarize(result: dict, percentile: float, budgets: dict[str, int], notes: list[str]) -> dict:
    """Turn checks-core.run's samples into one latency result: a target per model, with its times and budget verdict."""
    label = f"p{round(percentile * 100):d}"
    targets = []
    for summary in core.summarize(result["samples"], percentile, result["model_ids"]):
        model_id = summary["model_id"]
        latency, measured = summary["latency_ms"], summary["latency_ms"][label]
        budget = budgets.get(model_id)
        if measured is None:
            status = "not_measured"
        elif budget is None:
            status = "no_budget_set"
        else:
            status = "within_budget" if measured <= budget else "over_budget"
        targets.append({"model_id": model_id, "status": status, "percentile": label, "latency_ms": latency,
                        "measured_ms": measured, "samples": latency["samples"], "failed_calls": summary["failed_calls"],
                        **({"budget_ms": budget} if budget is not None else {})})
    order = ("over_budget", "not_measured", "no_budget_set", "within_budget")
    overall = min((t["status"] for t in targets), key=order.index) if targets else "not_measured"
    return core.build_result(
        "latency", overall,
        {"percentile": label, "repeats": result["plan"]["repeats"], "cases": result["plan"]["cases"],
         "ceiling_usd": result["plan"]["ceiling_usd"], "upper_cost_usd": result["plan"]["upper_cost_usd"],
         "spent_usd": result["spent_usd"]},
        targets,
        [{"model_id": r["model_id"], "case_id": r["case_id"], "repeat": r["repeat"], "reason": r["reason"]} for r in result["not_run"]],
        notes + [f"Times are wall-clock milliseconds measured on the user's account on the run's day, at {label} unless another was asked for.",
                 "A failed call is left out of the times: it is counted in failed_calls, not timed.",
                 "A percentile needs enough answered calls to mean anything; measured_ms is null when there were too few."])


# ----------------------------------------------------------------------------- command line
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run"))
    parser.add_argument("run_dir", type=Path, help="the run directory, or any directory when --target and --test-set are used")
    parser.add_argument("--target", action="append", default=[], metavar="MODEL=API",
                        help=f"use instead of aws-design-ai.json; API is one of {', '.join(client_mod.APIS)}")
    parser.add_argument("--test-set", type=Path, help="the test set (default: <run_dir>/checks/test-set.json)")
    parser.add_argument("--budget-ms", action="append", default=[], metavar="MS|MODEL=MS", help="a response-time budget, overall or per model")
    parser.add_argument("--percentile", type=float, default=0.95, help="the percentile to judge, between 0 and 1 (default 0.95)")
    parser.add_argument("--repeats", type=int, default=core.DEFAULT_REPEATS)
    parser.add_argument("--ceiling-usd", type=float, default=core.DEFAULT_CEILING_USD)
    parser.add_argument("--region", help="the AWS Region to call (run only)")
    parser.add_argument("--out", type=Path, help="write the result here as well as printing it (run only)")
    args = parser.parse_args(argv)
    write_error = None
    try:
        apis = model_apis(args)
        test_set = core._read_json(args.test_set or args.run_dir / "checks" / "test-set.json", "test_set")
        cands = core.candidates(list(apis))
        planned = core.plan(test_set, cands, args.repeats, args.ceiling_usd)
        budgets = budgets_from_args(args.budget_ms, list(apis))
        if args.command == "plan":
            out = {**planned, "percentile": f"p{round(args.percentile * 100):d}", "budgets_ms": budgets}
        else:
            if not args.region:
                raise CheckInputError("region_missing", "run needs --region, the Region the design targets")
            if not REGION.fullmatch(args.region):
                raise CheckInputError("region_invalid", f"{args.region!r} is not an AWS Region name such as us-east-1")
            if not planned["within_ceiling"]:
                raise CheckInputError("over_ceiling", f"the planned calls could cost {planned['upper_cost_usd']} US dollars, above the "
                                      f"{planned['ceiling_usd']} ceiling; test fewer cases or models, lower --repeats, or raise --ceiling-usd")
            core.percentile([], args.percentile)  # validates the percentile is between 0 and 1 before any paid call
            if args.out:
                try:
                    args.out.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise CheckInputError("out_unusable", f"cannot create the folder for --out {args.out}: {exc}")
            try:
                client = client_mod.make_client(args.region, apis)
            except ImportError as exc:
                raise CheckInputError("dependencies_missing", f"{exc}. Run with: uv run --no-project --with 'boto3>=1.35,<2' "
                                      "--with 'aws-bedrock-token-generator>=1,<2' python3 <this script> run ...")
            result = core.run(test_set, cands, client, args.repeats, args.ceiling_usd)
            out = summarize(result, args.percentile, budgets, [])
            if args.out:
                try:
                    args.out.write_text(json.dumps(out, indent=2) + "\n", encoding="utf-8")
                except OSError as exc:
                    write_error = f"could not write the result to {args.out}: {exc}"
    except CheckInputError as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}, indent=2))
        return 1
    print(json.dumps(out, indent=2))
    if write_error:
        print(write_error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
