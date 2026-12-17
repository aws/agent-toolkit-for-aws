#!/usr/bin/env python3
"""Quality check: on the application's own prompts, is a cheaper candidate as good as the model the rule picked?

For an approved test set it calls a baseline model and each cheaper candidate on the same prompts, the same number of times,
grades the answers mechanically, and compares each candidate's pass rate with the baseline's. Two models are told apart only
when their 95% intervals stay apart; a case with no mechanical grade is shown side by side for a person to read. `plan` is
offline. `run` calls Bedrock on the user's account through bedrock_client.py, which needs boto3 and aws-bedrock-token-generator.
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


client_mod = _load("bma_quality_client", "bedrock_client.py")
core = client_mod.core  # one checks-core instance, so the client's CheckInputError and CheckCallError are the ones this check catches
CheckInputError = core.CheckInputError
REGION = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]$")  # it becomes part of the host name a request is sent to
STATUSES = ("as_good_or_better", "cannot_tell_apart", "worse", "not_measured")


def model_apis(args) -> tuple[str, dict[str, str], list[dict]]:
    """The baseline model, the {model -> API} map for the baseline and every candidate, and the design rows left out.

    Candidates default to the design's other models.
    """
    baseline_model, baseline_api = client_mod.parse_target(args.baseline)
    apis, skipped = {baseline_model: baseline_api}, []
    if args.candidate:
        apis.update(dict(client_mod.parse_target(c) for c in args.candidate))
    else:
        design, skipped = client_mod.read_design(core._read_json(args.run_dir / "aws-design-ai.json", "design"))
        apis.update({m: a for m, a in design.items() if m != baseline_model})
    if len(apis) < 2:
        raise CheckInputError("no_candidate", "name at least one candidate with --candidate MODEL=API, or run in a directory with a design that has another model")
    return baseline_model, apis, skipped


def require_usable_baseline(cands: list[dict], baseline_model: str) -> None:
    """Refuse before any call when the baseline cannot be called: every candidate is judged against it, so nothing is measurable without it."""
    baseline = next(c for c in cands if c["model_id"] == baseline_model)
    if not baseline["usable"]:
        raise CheckInputError("baseline_refused", f"the baseline {baseline_model} cannot be used: {baseline['refused_because']}")


def require_a_usable_candidate(cands: list[dict], baseline_model: str) -> None:
    """Refuse before any call when every candidate is refused: a run of the baseline alone compares nothing, and the result would not say why."""
    others = [c for c in cands if c["model_id"] != baseline_model]
    if not any(c["usable"] for c in others):
        raise CheckInputError("no_usable_candidate", "every candidate was refused: " + "; ".join(f"{c['model_id']}: {c['refused_because']}" for c in others))


def skipped_notes(skipped: list[dict]) -> list[str]:
    return [f"Not measured: {r['model_id']}{' on ' + r['api'] if r.get('api') else ''}: {r['reason']}." for r in skipped]


def measured_cost(samples: list[dict], model_id: str) -> tuple[float, bool]:
    """(the token cost of this model's answered calls with token counts, whether that is every call it was planned for).

    A failed call, and an answer without token counts, are charged the most they could cost so the spend ceiling holds. That
    figure is not what the model cost, so it is left out here and the cost is marked incomplete.
    """
    mine = [s for s in samples if s["model_id"] == model_id]
    exact = [s for s in mine if "error" not in s and not s.get("usage_missing")]
    return round(sum(s["cost_usd"] for s in exact), 6), len(exact) == len(mine)


def _side_by_side(test_set: dict, samples: list[dict], baseline: str, candidate: str) -> list[dict]:
    """For each case with no mechanical grade, the first answer of the baseline and of the candidate, to read side by side."""
    unscored = [c["id"] for c in test_set["cases"] if c["grader"]["type"] == "none"]
    out = []
    for case_id in unscored:
        answers = {m: next((s["text"] for s in samples if s["model_id"] == m and s["case_id"] == case_id and "error" not in s), None)
                   for m in (baseline, candidate)}
        if answers[baseline] is not None or answers[candidate] is not None:
            out.append({"case_id": case_id, "baseline_text": answers[baseline], "candidate_text": answers[candidate]})
    return out


def compare(result: dict, test_set: dict, baseline_model: str, notes: list[str]) -> dict:
    """Compare each candidate with the baseline on pass rate and cost, and write one quality result."""
    summaries = {s["model_id"]: s for s in core.summarize(result["samples"], model_ids=result["model_ids"])}
    base = summaries[baseline_model]
    base_cost, base_complete = measured_cost(result["samples"], baseline_model)
    targets = []
    for model_id, summary in summaries.items():
        if model_id == baseline_model:
            continue
        cost, complete = measured_cost(result["samples"], model_id)
        comparable = complete and base_complete
        entry = {"model_id": model_id, "pass_rate": summary["pass_rate"], "pass_rate_interval_95": summary["pass_rate_interval_95"],
                 "scored_samples": summary["scored_samples"], "failed_calls": summary["failed_calls"],
                 "cost_usd": cost, "baseline_cost_usd": base_cost, "cost_comparable": comparable,
                 "cheaper": cost < base_cost if comparable else None,
                 "cheaper_by_usd": round(base_cost - cost, 6) if comparable else None}
        if summary["pass_rate"] is None or base["pass_rate"] is None:
            status = "not_measured"
        elif baseline_model in summary["cannot_tell_apart_from"]:
            status = "cannot_tell_apart"
        elif summary["pass_rate"] >= base["pass_rate"]:
            status = "as_good_or_better"
        else:
            status = "worse"
        side = _side_by_side(test_set, result["samples"], baseline_model, model_id)
        targets.append({**entry, "status": status, **({"side_by_side": side} if side else {})})
    for refused in result["plan"].get("refused", []):
        if refused["model_id"] == baseline_model:
            continue
        targets.append({"model_id": refused["model_id"], "status": "not_measured", "refused_because": refused["refused_because"]})
    order = ("worse", "not_measured", "cannot_tell_apart", "as_good_or_better")
    overall = min((t["status"] for t in targets), key=order.index) if targets else "not_measured"
    return core.build_result(
        "quality", overall,
        {"baseline_model": baseline_model, "baseline_pass_rate": base["pass_rate"], "baseline_pass_rate_interval_95": base["pass_rate_interval_95"],
         "baseline_cost_usd": base_cost, "repeats": result["plan"]["repeats"], "cases": result["plan"]["cases"],
         "scored_cases": core.check_test_set(test_set)["scored_cases"], "ceiling_usd": result["plan"]["ceiling_usd"],
         "upper_cost_usd": result["plan"]["upper_cost_usd"], "spent_usd": result["spent_usd"]},
        targets,
        [{"model_id": r["model_id"], "case_id": r["case_id"], "repeat": r["repeat"], "reason": r["reason"]} for r in result["not_run"]],
        notes + ["A candidate is told apart from the baseline only when their 95% intervals stay apart, widened for any failed calls on scored cases.",
                 "cannot_tell_apart is not a tie proven: it means these cases and repeats could not measure a difference. More cases narrow it.",
                 "Cost is the token cost of the answered calls in this run, on the same cases and repeats; it is not a monthly bill. "
                 "A failed call, or an answer without token counts, is left out of it. When either side has one, cost_comparable is "
                 "false and cheaper and cheaper_by_usd are null, because the two sums no longer cover the same calls.",
                 "A case with no mechanical grade is not scored. Its answers are in side_by_side for a person to read."])


# ----------------------------------------------------------------------------- command line
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("plan", "run"))
    parser.add_argument("run_dir", type=Path, help="the run directory, or any directory when --baseline and --candidate and --test-set are used")
    parser.add_argument("--baseline", required=True, metavar="MODEL=API",
                        help=f"the model to compare against (the rule's pick); API is one of {', '.join(client_mod.APIS)}")
    parser.add_argument("--candidate", action="append", default=[], metavar="MODEL=API", help="a cheaper candidate to compare; repeat for each. Defaults to the design's other models")
    parser.add_argument("--test-set", type=Path, help="the test set (default: <run_dir>/checks/test-set.json)")
    parser.add_argument("--repeats", type=int, default=core.DEFAULT_REPEATS)
    parser.add_argument("--ceiling-usd", type=float, default=core.DEFAULT_CEILING_USD)
    parser.add_argument("--region", help="the AWS Region to call (run only)")
    parser.add_argument("--out", type=Path, help="write the result here as well as printing it (run only)")
    args = parser.parse_args(argv)
    write_error = None
    try:
        baseline_model, apis, skipped = model_apis(args)
        test_set = core._read_json(args.test_set or args.run_dir / "checks" / "test-set.json", "test_set")
        cands = core.candidates(list(apis))
        require_usable_baseline(cands, baseline_model)
        require_a_usable_candidate(cands, baseline_model)
        planned = core.plan(test_set, cands, args.repeats, args.ceiling_usd)
        client_mod.check_requests(test_set, {c["model_id"]: apis[c["model_id"]] for c in cands if c["usable"]})
        if args.command == "plan":
            out = {**planned, "baseline_model": baseline_model, "candidate_models": [m for m in apis if m != baseline_model],
                   "skipped_rows": skipped}
        else:
            if not args.region:
                raise CheckInputError("region_missing", "run needs --region, the Region the design targets")
            if not REGION.fullmatch(args.region):
                raise CheckInputError("region_invalid", f"{args.region!r} is not an AWS Region name such as us-east-1")
            if not planned["within_ceiling"]:
                raise CheckInputError("over_ceiling", f"the planned calls could cost {planned['upper_cost_usd']} US dollars, above the "
                                      f"{planned['ceiling_usd']} ceiling; test fewer cases or candidates, lower --repeats, or raise --ceiling-usd")
            if args.out:
                try:
                    args.out.parent.mkdir(parents=True, exist_ok=True)
                except OSError as exc:
                    raise CheckInputError("out_unusable", f"cannot create the folder for --out {args.out}: {exc}")
            try:
                client = client_mod.make_client(args.region, apis, single_attempt=False)  # the time is not used: let the SDK retry a throttle
            except ImportError as exc:
                raise CheckInputError("dependencies_missing", f"{exc}. Run with: uv run --no-project --with 'boto3>=1.35,<2' "
                                      "--with 'aws-bedrock-token-generator>=1,<2' python3 <this script> run ...")
            result = core.run(test_set, cands, client, args.repeats, args.ceiling_usd)
            out = compare(result, test_set, baseline_model, skipped_notes(skipped))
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
