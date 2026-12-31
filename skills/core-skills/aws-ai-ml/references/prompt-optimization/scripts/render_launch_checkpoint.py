"""Print the prompt optimization launch checkpoint as fixed markdown.

Usage:
    python render_launch_checkpoint.py --project-dir DIR
        --run-id MODEL_INDEX:OBJECTIVE_INDEX=po-<8hex> [--run-id ...]
        [--price INSTANCE_TYPE=USD_PER_HOUR ...]
        [--token-price MODEL_ID=INPUT_USD,OUTPUT_USD,UNIT ...]
        [--token-price MODEL_ID=STATUS ...] [--price-source TEXT]

Reads the recorded decisions from the project's run log and prints the launch card
for Checkpoint 4 (overview.md, Checkpoints). Three decisions are the user's answers
to Checkpoints 1-3 (target model, endpoint, objective). Four are recorded by the
agent without a question: the baseline prompt (the eval-criteria system prompt),
the grader, the APO and held-out rows, and the held-out evaluation, which names the
parity check against the step-6 baseline. The preflight's leaderboard-access check
is read per run. The agent shows the output unchanged. The script computes nothing
it was not given: every value comes from a recorded entry or an argument, and a
missing value is an error, not a guess.

The card has a plain-words top part (what a yes does, how each answer is scored,
what it costs and what stays, what to know before saying yes, the current prompt
and the closing question) and a collapsed Details section that holds every id,
ARN, hash, path, account, timeout, parity result and price source. The top part
names no ARN, hash, run id of this launch, or skill term.

The held-out evaluation mode is checked against its evidence: `optimized_only`
(compare the optimized prompt with the step-6 baseline score) needs a passed parity
check and APO rows that did not come from the eval set; otherwise the decision must
be `both`, and the card says why.

Arguments:
    --project-dir   the project dir whose run-log.jsonl holds the decisions.
    --run-id        one per model-objective pair: the zero-based model index in the
                    model decision, the zero-based objective index in the objective
                    decision, and the skill run id minted for that pair.
    --price         one per temporary endpoint instance type: the hourly USD rate
                    exactly as ../pricing/scripts/get_inference_prices.py sagemaker
                    printed it. Required for every temporary endpoint.
    --token-price   one per Bedrock target and judge model: the input and output
                    token rates and their unit exactly as
                    ../pricing/scripts/get_inference_prices.py bedrock printed them
                    (rates.input.usd, rates.output.usd, unit), or that script's status
                    when it found no price (for example not_priced_in_region).
    --price-source  where the prices came from; required with --price or
                    --token-price.

Exit status: 0 with the card on stdout; 2 with the reason on stderr when a decision
or value is missing.
"""

import argparse
import math
import os
import re
import sys
from decimal import Decimal, InvalidOperation

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_HERE, "..", "..", "directory-management", "scripts"))
from run_log import latest_entry, read_entries  # noqa: E402

# Asked: Checkpoints 1-3.
MODEL_STEP = "select-prompt-optimization-models"
ENDPOINT_STEP = "select-prompt-optimization-endpoint"
OBJECTIVE_STEP = "select-prompt-optimization-objectives"
# Recorded without a question (overview.md, Checkpoints).
BASELINE_STEP = "select-prompt-optimization-baseline"
GRADER_STEP = "select-prompt-optimization-grader"
ROWS_STEP = "select-prompt-optimization-rows"
EVALUATION_STEP = "select-prompt-optimization-evaluation"
PARITY_STEP = "check-prompt-optimization-parity"
PARITY_STATUSES = ("passed", "failed")
# Written by apo_job.py's preflight, one per run id (overview.md, Preflight checklist).
LEADERBOARD_STEP = "check-prompt-optimization-leaderboard-access"
LEADERBOARD_STATUSES = ("denied", "not_denied", "unknown")
# The parity checks against the step-6 baseline evaluation, in card order, in words.
PARITY_CHECKS = {
    "model_endpoint": "the model or its endpoint setup",
    "prompt_text": "the prompt text",
    "prompt_placement": "where the prompt is placed",
    "decoding": "the decoding settings (max_tokens, temperature)",
    "criteria": "the scoring criteria",
    "judge": "the judge model",
    "row_set": "the set of test problems",
}
# The failed-run lifecycle of a temporary endpoint, word for word as the Checkpoint 2
# questions in overview.md state it (a test keeps the two in step).
FAILED_RUN_LIFECYCLE = (
    "If a step after the endpoint fails, the endpoint is kept so a retry "
    "can reuse it, and it keeps billing. Nothing checks on the run while "
    "you're away. It is deleted when you come back and approve "
    "`run.release()`, or by the next run in this project that deploys an "
    "endpoint, 24 hours or more after the failure"
)

ENDPOINT_MODES = ("none", "reuse", "temporary")
EVALUATION_MODES = {
    "both": (2, "initial and optimized prompts"),
    "optimized_only": (1, "optimized prompt only"),
    "none": (0, "no held-out evaluation"),
}
NO_PRICE_STATUSES = ("no_price_name", "not_priced_in_region", "no_price_for_scope")
BASELINE_SOURCES = {
    "eval-criteria": "the eval-criteria system prompt",
    "user": "your prompt, verbatim",
    "drafted": "drafted by the agent",
}
ROW_SOURCES = {
    "train": "train set",
    "train_all": "train set, all rows",
    "eval": "carved from the eval set",
}
SPLIT_METHODS = ("cluster", "stratified", "none")
LAMBDA_DEPLOYS = ("new", "update", "reuse")
RUN_ID_RE = re.compile(r"^(\d+):(\d+)=(po-[0-9a-f]{8})$")
DURATION = "Takes: over an hour per run. I check on it on a later turn."
LEADERBOARD_DENIED = (
    "- The run's role blocks leaderboard writes, so the scores will be in " "the run results only."
)


class CheckpointError(ValueError):
    """A recorded decision or a required value is missing or inconsistent."""


def format_usd(value):
    """The price string with trailing zeros removed, keeping at least two decimals.

    Only zeros are dropped, so the value is never rounded: "1.5150000000" -> "1.515",
    "0.0000600000" -> "0.00006", "2" -> "2.00".
    """
    exact = Decimal(value)
    text = format(exact.normalize(), "f")
    if exact.normalize().as_tuple().exponent > -2:  # type: ignore[operator]
        text = format(exact.quantize(Decimal("0.01")), "f")
    if Decimal(text) != exact:  # pragma: no cover - guards the no-rounding rule
        raise CheckpointError(f"price {value!r} would change when formatted")
    return text


def _cell(text):
    """A table cell: a `|` would end the cell, a line break the row."""
    return str(text).replace("|", "\\|").replace("\n", " ")


def _decision(project_dir, step):
    entry = latest_entry(project_dir, kind="decision", step=step, status="selected")
    if entry is None:
        raise CheckpointError(
            f"no `selected` decision for step {step}; record it first " "(overview.md, Checkpoints)"
        )
    return entry


def _parse_run_ids(values):
    run_ids = {}
    for value in values:
        match = RUN_ID_RE.match(value)
        if not match:
            raise CheckpointError(f"--run-id must be MODEL:OBJECTIVE=po-<8hex>, got {value!r}")
        run_ids[(int(match.group(1)), int(match.group(2)))] = match.group(3)
    return run_ids


def _parse_prices(values):
    prices = {}
    for value in values:
        instance_type, sep, usd = value.partition("=")
        try:
            if not sep or not Decimal(usd).is_finite() or Decimal(usd) < 0:
                raise InvalidOperation
        except InvalidOperation:
            raise CheckpointError(f"--price must be INSTANCE_TYPE=USD_PER_HOUR, got {value!r}")
        prices[instance_type] = usd
    return prices


def _parse_token_prices(values):
    prices = {}
    for value in values:
        model_id, sep, rest = value.rpartition("=")
        if not sep or not model_id:
            raise CheckpointError(
                "--token-price must be MODEL_ID=INPUT_USD,OUTPUT_USD,UNIT "
                f"or MODEL_ID=STATUS, got {value!r}"
            )
        if rest in NO_PRICE_STATUSES:
            prices[model_id] = rest
            continue
        parts = rest.split(",", 2)
        try:
            amounts = [Decimal(p) for p in parts[:2]] if len(parts) == 3 else []
            if (
                len(parts) != 3
                or not parts[2].strip()
                or not all(a.is_finite() for a in amounts)
                or min(amounts) < 0
            ):
                raise InvalidOperation
        except InvalidOperation:
            raise CheckpointError(
                "--token-price must be MODEL_ID=INPUT_USD,OUTPUT_USD,UNIT "
                f"or MODEL_ID=STATUS ({', '.join(NO_PRICE_STATUSES)}), "
                f"got {value!r}"
            )
        prices[model_id] = (parts[0], parts[1], parts[2].strip())
    return prices


def _check_rows_reuse(project_dir, rows):
    """APO rows an earlier rows decision already recorded must name it in `reused_from`."""
    if rows.get("reused_from"):
        return
    for earlier in read_entries(project_dir, kind="decision", step=ROWS_STEP, status="selected"):
        if (
            earlier.get("id") != rows.get("id")
            and rows.get("apo_s3")
            and earlier.get("apo_s3") == rows.get("apo_s3")
        ):
            raise CheckpointError(
                f"the APO rows `{rows.get('apo_s3')}` are the rows of the earlier rows decision "
                f"{earlier.get('id')!r}; record the rows decision again with `reused_from` and "
                "`reused_from_run` (overview.md, Optimization and held-out rows)"
            )


def load_decisions(project_dir, run_ids=None):
    decisions = {
        "models": _decision(project_dir, MODEL_STEP),
        "endpoint": _decision(project_dir, ENDPOINT_STEP),
        "objectives": _decision(project_dir, OBJECTIVE_STEP),
        "baseline": _decision(project_dir, BASELINE_STEP),
        "grader": _decision(project_dir, GRADER_STEP),
        "rows": _decision(project_dir, ROWS_STEP),
        "evaluation": _decision(project_dir, EVALUATION_STEP),
    }
    if decisions["objectives"].get("model_decision") != decisions["models"].get("id"):
        raise CheckpointError("the objective decision names a different model decision")
    _check_rows_reuse(project_dir, decisions["rows"])
    parity_id = decisions["evaluation"].get("parity_check")
    decisions["parity"] = None
    if decisions["evaluation"].get("mode") != "none":
        if not parity_id:
            raise CheckpointError(
                f"the evaluation decision names no `parity_check`; run the "
                f"parity check and record its `{PARITY_STEP}` entry first"
            )
        found = read_entries(project_dir, id=parity_id)
        if len(found) != 1 or (found[0].get("kind"), found[0].get("step")) != (
            "analysis",
            PARITY_STEP,
        ):
            raise CheckpointError(
                f"parity_check {parity_id!r} is not a `{PARITY_STEP}` " "analysis entry"
            )
        decisions["parity"] = found[0]
    decisions["leaderboard"] = {}
    for pair, run_id in sorted((run_ids or {}).items()):
        entry = latest_entry(project_dir, kind="analysis", step=LEADERBOARD_STEP, run_id=run_id)
        if entry is None:
            raise CheckpointError(
                f"no `{LEADERBOARD_STEP}` entry for {run_id}; run the filled "
                "apo_job.py with [ACTION] preflight first (overview.md, "
                "Preflight checklist, check 7)"
            )
        if entry.get("status") not in LEADERBOARD_STATUSES:
            raise CheckpointError(
                f"{LEADERBOARD_STEP} status must be one of " f"{LEADERBOARD_STATUSES}"
            )
        decisions["leaderboard"][pair] = entry
    return decisions


def check_weights(objectives):
    """Each metric `weight` in the objective decision is a JSON number, never a string."""
    for o, objective in enumerate(objectives):
        for metric in objective.get("metrics") or []:
            weight = metric.get("weight")
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise CheckpointError(
                    f"objective {o} metric {metric.get('name')!r} weight must be a JSON "
                    f"number, got {weight!r}; record the objective decision again"
                )
            if not math.isfinite(weight) or weight < 0:
                raise CheckpointError(
                    f"objective {o} metric {metric.get('name')!r} weight must be a "
                    f"non-negative number, got {weight!r}"
                )


def _weight_text(weight):
    if isinstance(weight, float) and weight.is_integer():
        return str(int(weight))
    return repr(weight)


def scoring_words(o, objective):
    """What the objective scores, in words: each metric's description and its weight."""
    metrics = objective.get("metrics") or []
    if not metrics:
        raise CheckpointError(f"objective {o} has no metrics")
    parts = []
    for metric in metrics:
        description = metric.get("description")
        if not isinstance(description, str) or not description.strip():
            raise CheckpointError(
                f"objective {o} metric {metric.get('name')!r} needs "
                "`description`, what it checks in plain words; record the "
                "objective decision again"
            )
        text = description.strip()
        if metric.get("direction") == "lower":
            text += " (lower is better)"
        parts.append(text)
    if len(metrics) == 1:
        return parts[0]
    return " + ".join(f"{_weight_text(m.get('weight'))} × {p}" for m, p in zip(metrics, parts))


def display_name(model):
    """The model's name for the top part: its recorded display name, else the model name
    of a hub-content ARN, else its id."""
    if model.get("display_name"):
        return model["display_name"]
    model_id = str(model.get("model_id") or "")
    if ":hub-content/" in model_id:
        parts = model_id.split("/")
        if len(parts) >= 3:
            return parts[-2]
    return model_id


def _role_name(role_arn):
    return str(role_arn).rsplit("/", 1)[-1]


def _function_name(lambda_arn):
    return str(lambda_arn).split(":function:", 1)[-1].split(":", 1)[0]


def _token_price_cell(model_id, token_prices):
    if model_id not in token_prices:
        raise CheckpointError(
            f"no --token-price for {model_id}; run "
            "../pricing/scripts/get_inference_prices.py bedrock"
        )
    price = token_prices[model_id]
    if isinstance(price, str):
        return f"no published price found ({price})"
    input_usd, output_usd, unit = price
    return (
        f"${format_usd(input_usd)} per {unit} input; "
        f"${format_usd(output_usd)} per {unit} output"
    )


def _endpoint(endpoint, prices, model, token_prices):
    """(cost row, server step, release step) for one target model."""
    name = display_name(model)
    mode = endpoint.get("mode")
    if mode not in ENDPOINT_MODES:
        raise CheckpointError(f"endpoint mode must be one of {ENDPOINT_MODES}, got {mode!r}")
    if mode == "none":
        return (
            f"| Bedrock serves **{name}** | "
            f"{_token_price_cell(model.get('model_id'), token_prices)} | nothing to delete |",
            None,
            None,
        )
    if mode == "reuse":
        endpoint_name = endpoint.get("endpoint_name")
        if not endpoint_name:
            raise CheckpointError("a reused endpoint needs endpoint_name")
        return (
            f"| Your endpoint `{endpoint_name}` for **{name}** | already billing; not "
            "changed | kept; the run never deletes it |",
            f"Use your running endpoint `{endpoint_name}` for **{name}**.",
            None,
        )
    instance_type = endpoint.get("instance_type")
    if not instance_type:
        raise CheckpointError("a temporary endpoint needs instance_type")
    if instance_type not in prices:
        raise CheckpointError(
            f"no --price for {instance_type}; run "
            "../pricing/scripts/get_inference_prices.py sagemaker"
        )
    cleanup = endpoint.get("cleanup_after_run", True)
    if not isinstance(cleanup, bool):
        raise CheckpointError("cleanup_after_run must be true or false")
    on = f"`{instance_type}`" + _hosting_config_words(endpoint)
    on_success = (
        "deleted by its Release step when the run succeeds"
        if cleanup
        else "kept after the run succeeds too, billing until you delete it"
    )
    release = (
        f"Delete the server for **{name}**."
        if cleanup
        else f"Keep the server for **{name}** running, as you asked; it bills until you "
        "delete it."
    )
    return (
        f"| Temporary server for **{name}** on {on} | "
        f"${format_usd(prices[instance_type])} per hour | created by the run's Endpoint "
        f"step; {on_success}. {FAILED_RUN_LIFECYCLE}. |",
        f"Start a temporary server for **{name}** on {on}.",
        release,
    )


def _hosting_config_words(endpoint):
    """The words naming a recorded hosting config after the instance type; "" for none."""
    config = endpoint.get("hosting_config_name")
    if config is None:
        return ""
    if not isinstance(config, str) or not config:
        raise CheckpointError("hosting_config_name must be a config name or null")
    return f" with hosting config `{config}`"


def _required(entry, fields, what):
    missing = [f for f in fields if entry.get(f) in (None, "")]
    if missing:
        raise CheckpointError(f"{what} needs {', '.join(missing)}")


def _grader(o, grader, label):
    """(how-scored text, what-a-yes-creates text, cost row, details value, deployed name)."""
    _required(grader, ("built_from",), f"the grader of objective {o}")
    kind = grader.get("kind")
    if kind == "judge":
        _required(grader, ("rubric_path", "judge_model"), f"the judge grader of objective {o}")
        return (
            "an LLM judge reading the rubric written for this objective",
            "nothing",
            None,
            f"LLM judge: rubric `{grader['rubric_path']}`, judge "
            f"`{grader['judge_model']}`; nothing is deployed",
            None,
        )
    if kind != "lambda":
        raise CheckpointError(f"grader kind must be lambda or judge for objective {o}")
    deploy = grader.get("deploy")
    if deploy not in LAMBDA_DEPLOYS:
        raise CheckpointError(
            f"the Lambda grader of objective {o} needs `deploy`, one of " f"{LAMBDA_DEPLOYS}"
        )
    # APO invokes the grader with the pipeline role's own permissions; the function
    # carries no resource policy, so there is no permission state to show.
    if deploy == "reuse":
        _required(grader, ("lambda_arn",), f"the reused Lambda grader of objective {o}")
        earlier = grader.get("reused_from_run")
        if earlier is not None and not re.fullmatch(r"po-[0-9a-f]{8}", str(earlier)):
            raise CheckpointError(
                f"the grader of objective {o} `reused_from_run` must be the "
                "earlier run's skill run id, or null"
            )
        name = _function_name(grader["lambda_arn"])
        scorer = (
            f"the grader from run `{earlier}` (Lambda **{name}**)"
            if earlier
            else f"your Lambda **{name}**"
        )
        return (
            scorer,
            "nothing",
            f"| Grader Lambda **{name}** | each call at the public Lambda price; APO calls "
            "it for every answer it scores | unchanged |",
            f"`{grader['lambda_arn']}`; not deployed, updated or changed",
            None,
        )
    _required(
        grader,
        (
            "lambda_arn",
            "function_name",
            "account",
            "region",
            "role_arn",
            "role_source",
            "timeout",
            "source",
            "zip_sha256",
        ),
        f"the Lambda grader of objective {o}",
    )
    name, role = grader["function_name"], _role_name(grader["role_arn"])
    scorer = (
        f"a new grader Lambda **{name}** (runs as role **{role}**)"
        if deploy == "new"
        else f"your grader Lambda **{name}**, updated (runs as role **{role}**)"
    )
    creates = (
        f"the grader Lambda **{name}**"
        if deploy == "new"
        else f"new code for the grader Lambda **{name}**"
    )
    creates += "; it stays after the run"
    change = "new function" if deploy == "new" else "change to the existing function"
    details = (
        f"**{name}** ({change}) `{grader['lambda_arn']}`; account {grader['account']}, "
        f"region {grader['region']}, execution role `{grader['role_arn']}` "
        f"({grader['role_source']}), timeout {grader['timeout']} seconds, from "
        f"`{grader['source']}` (zip SHA-256 `{grader['zip_sha256']}`); the "
        "function stays until you remove it"
    )
    return (
        scorer,
        creates,
        f"| Grader Lambda **{name}** | each call at the public Lambda price; APO calls it "
        "for every answer it scores | stays until you remove it |",
        details,
        name,
    )


def _rows(rows_decision, heldout_count):
    """(practice-rows words, details rows) for the rows decision."""
    source = rows_decision.get("source")
    if source not in ROW_SOURCES:
        raise CheckpointError(f"rows source must be one of {tuple(ROW_SOURCES)}")
    method = rows_decision.get("split_method")
    if method not in SPLIT_METHODS:
        raise CheckpointError(f"rows split_method must be one of {SPLIT_METHODS}")
    if (source == "train_all") != (method == "none"):
        raise CheckpointError(
            "split_method `none` goes with source `train_all` only " "(a train set under 100 rows)"
        )
    _required(rows_decision, ("apo_s3", "apo_rows", "heldout_s3"), "the rows decision")
    apo_rows = rows_decision["apo_rows"]
    if isinstance(apo_rows, bool) or not isinstance(apo_rows, int) or apo_rows < 1:
        raise CheckpointError("rows apo_rows must be a positive integer")
    split = "no split" if method == "none" else f"{method} split"
    if method != "none":
        _required(rows_decision, ("split_seed",), "a split rows decision")
        split += f", Seed {rows_decision['split_seed']}"
    step6 = rows_decision.get("heldout_is_step6_file")
    if not isinstance(step6, bool):
        raise CheckpointError("rows heldout_is_step6_file must be true or false")
    reused, reused_run = rows_decision.get("reused_from"), rows_decision.get("reused_from_run")
    if reused is not None and (not isinstance(reused, str) or not reused.strip()):
        raise CheckpointError("rows reused_from must be the earlier rows entry id, or null")
    if bool(reused) != bool(reused_run) or (
        reused_run and not re.fullmatch(r"po-[0-9a-f]{8}", str(reused_run))
    ):
        raise CheckpointError(
            "rows reused_from and reused_from_run go together: the earlier "
            "rows entry id and that run's skill run id"
        )
    sampled_count = min(apo_rows, 100)
    sampled = " (APO gets a fixed sample of 100)" if apo_rows > 100 else ""
    where = {
        "train": "your train set",
        "train_all": "your train set (all of it)",
        "eval": "your test set (they are left out of the test below)",
    }[source]
    words = f"{sampled_count} practice problems from {where}"
    if reused:
        words = f"the same {sampled_count} practice problems as run `{reused_run}`"
        split += f"; same rows as `{reused}` (run `{reused_run}`)"
    heldout_what = (
        "the step-6 evaluation file, all rows" if step6 else "the eval rows APO does not see"
    )
    details = [
        f"| APO rows | {ROW_SOURCES[source]} ({split}) `{rows_decision['apo_s3']}`, "
        f"{apo_rows}{sampled} |",
        f"| Held-out rows | {heldout_what} `{rows_decision['heldout_s3']}`, " f"{heldout_count} |",
    ]
    return words, details


def _parity_reasons(parity, rows_decision, names):
    """Why the step-6 score is not a fair comparison, in words; [] when it is."""
    if parity.get("status") not in PARITY_STATUSES:
        raise CheckpointError(f"{PARITY_STEP} status must be one of {PARITY_STATUSES}")
    checks = parity.get("checks") or {}
    if set(checks) != set(PARITY_CHECKS) or not all(isinstance(v, bool) for v in checks.values()):
        raise CheckpointError(
            f"{PARITY_STEP} checks must be true or false for each of " f"{', '.join(PARITY_CHECKS)}"
        )
    if (parity["status"] == "passed") != all(checks.values()):
        raise CheckpointError(f"{PARITY_STEP} status contradicts its checks")
    reasons = []
    if rows_decision.get("source") == "eval":
        reasons.append("the practice problems came from your test set")
    missing = parity.get("no_step6_job") or []
    if missing:
        unknown = [m for m in missing if m not in names]
        if unknown:
            raise CheckpointError(
                f"{PARITY_STEP} no_step6_job names models that are not " f"targets: {unknown}"
            )
        for model_id in missing:
            reasons.append(
                f"{names[model_id]} was not evaluated in step 6, so there is no "
                "baseline to compare with"
            )
        return reasons
    failed = []
    for key, words in PARITY_CHECKS.items():
        if checks[key]:
            continue
        unsendable = (parity.get("unsendable_params") or []) if key == "decoding" else []
        if unsendable:
            words = (
                "the decoding settings: step 6 also set "
                + ", ".join(unsendable)
                + ", which this run cannot send"
            )
        failed.append(words)
    if failed:
        reasons.append(
            "step 6 measured your current prompt differently (" + "; ".join(failed) + ")"
        )
    return reasons


def render(decisions, run_ids, prices, price_source="", token_prices=None):
    token_prices = token_prices or {}
    models = decisions["models"].get("candidates") or []
    objectives = decisions["objectives"].get("objectives") or []
    endpoints = {e.get("model_index"): e for e in decisions["endpoint"].get("endpoints") or []}
    graders = {g.get("objective_index"): g for g in decisions["grader"].get("graders") or []}
    evaluation, rows_decision = decisions["evaluation"], decisions["rows"]
    leaderboard = decisions.get("leaderboard") or {}
    mode = evaluation.get("mode")
    if mode not in EVALUATION_MODES:
        raise CheckpointError(f"evaluation mode must be one of {tuple(EVALUATION_MODES)}")
    if not models or not objectives:
        raise CheckpointError("the model and objective decisions must each name at least one item")
    check_weights(objectives)
    if (prices or token_prices) and not price_source:
        raise CheckpointError("--price-source is required with --price or --token-price")
    baseline = decisions["baseline"]
    baseline_source = baseline.get("source")
    if baseline_source not in BASELINE_SOURCES:
        raise CheckpointError(f"baseline source must be one of {tuple(BASELINE_SOURCES)}")
    prompt = baseline.get("prompt")
    if not isinstance(prompt, str) or "{{query}}" not in prompt:
        raise CheckpointError("the baseline decision needs `prompt`, with `{{query}}`")
    source_text = BASELINE_SOURCES[baseline_source]
    if baseline_source == "eval-criteria":
        _required(baseline, ("prompt_file",), "an eval-criteria baseline decision")
        source_text += f" `{baseline['prompt_file']}`, word for word, plus `{{{{query}}}}`"

    pairs = [(m, o) for m in range(len(models)) for o in range(len(objectives))]
    missing = [f"{m}:{o}" for m, o in pairs if (m, o) not in run_ids]
    extra = [f"{m}:{o}" for m, o in run_ids if (m, o) not in pairs]
    if missing or extra:
        raise CheckpointError(
            f"--run-id must cover each pair exactly; missing {missing}, " f"unknown {extra}"
        )
    for o in range(len(objectives)):
        if graders.get(o) is None:
            raise CheckpointError(f"the grader decision has no entry for objective {o}")
    for m in range(len(models)):
        if endpoints.get(m) is None:
            raise CheckpointError(f"the endpoint decision has no entry for model {m}")
    heldout_count = evaluation.get("heldout_rows")
    if isinstance(heldout_count, bool) or not isinstance(heldout_count, int) or heldout_count < 1:
        raise CheckpointError("the evaluation decision needs `heldout_rows`, a positive integer")

    names = [display_name(model) for model in models]
    practice, rows_details = _rows(rows_decision, heldout_count)
    endpoint_parts = [
        _endpoint(endpoints[m], prices, models[m], token_prices) for m in range(len(models))
    ]
    grader_parts = [
        _grader(o, graders[o], objectives[o].get("label")) for o in range(len(objectives))
    ]
    temporary = sum(endpoints[m].get("mode") == "temporary" for m in range(len(models)))

    # The step-6 baseline score, and whether the run may compare with it.
    score_text, details_baseline = None, None
    if mode != "none":
        score = evaluation.get("baseline_score")
        label = evaluation.get("baseline_label") or "step 6"
        if score is None and mode == "both":
            # No step-6 score, or a recount that could not join every row (overview.md,
            # eval-set carve): both prompts are scored in this run anyway.
            details_baseline = f"| Step-6 baseline score | not recorded ({label}) |"
        elif (
            isinstance(score, bool)
            or not isinstance(score, (int, float))
            or not math.isfinite(score)
        ):
            raise CheckpointError(
                "the evaluation decision needs `baseline_score`, the step-6 "
                "baseline score as a number"
            )
        else:
            metric = evaluation.get("baseline_metric")
            if not isinstance(metric, str) or not metric.strip():
                raise CheckpointError(
                    "the evaluation decision needs `baseline_metric`, the "
                    "criteria metric `baseline_score` measures (not the "
                    "APO objective)"
                )
            score_text = str(score)
            details_baseline = (
                f"| Step-6 baseline score | `{metric}` {score} ({label}; the "
                f"criteria metric, not the APO objective), job "
                f"`{evaluation.get('baseline_job') or 'not recorded'}` |"
            )
    model_names = {model.get("model_id"): names[m] for m, model in enumerate(models)}
    reasons = (
        _parity_reasons(decisions.get("parity") or {}, rows_decision, model_names)
        if mode != "none"
        else []
    )
    if mode == "optimized_only" and reasons:
        raise CheckpointError(
            "`optimized_only` needs a passed parity check and APO rows "
            f"from the train set; record mode `both` ({'; '.join(reasons)})"
        )

    # Top part.
    lines = [f"### Ready to improve your prompt for {' and '.join(names)}", ""]
    for m, model in enumerate(models):
        why = model.get("reason") or "not recorded"
        lines.append(f"Why this model: {why}" if len(models) == 1 else f"Why {names[m]}: {why}")
    lines += ["", "What happens if you say yes", ""]
    if len(pairs) > 1:
        lines += [
            f"{len(pairs)} runs start side by side, one per model and objective. Each "
            "run does these steps.",
            "",
        ]
    steps = [part[1] for part in endpoint_parts if part[1]]
    steps.append(
        f"APO writes new versions of your prompt and tries each one on {practice}, "
        "scoring every answer as shown below."
    )
    if mode == "optimized_only":
        steps.append(
            f"Test the improved prompt on the {heldout_count} test problems step 6 " "used."
        )
        steps.append(f"Compare its score with your current prompt's step-6 score, {score_text}.")
    elif mode == "both":
        steps.append(
            f"Test your current prompt and the improved prompt on the {heldout_count} "
            "test problems."
        )
        steps.append("Compare the two scores and pick the better prompt.")
    else:
        steps.append("No test-set check: you get only APO's own practice score.")
    steps += [part[2] for part in endpoint_parts if part[2]]
    lines += ["| # | Step |", "|---|---|"]
    lines += [f"| {n} | {_cell(step)} |" for n, step in enumerate(steps, start=1)]
    lines += [
        "",
        DURATION,
        "",
        "How each answer is scored",
        "",
        "| Objective | How each answer is scored | What a yes creates |",
        "|---|---|---|",
    ]
    for o, objective in enumerate(objectives):
        scorer, creates = grader_parts[o][0], grader_parts[o][1]
        lines.append(
            f"| {_cell(objective.get('label'))} | "
            f"{_cell(scoring_words(o, objective))}. Scored by {scorer}, built from "
            f"{_cell(graders[o]['built_from'])}. | {creates} |"
        )

    denied = any(entry.get("status") == "denied" for entry in leaderboard.values())
    per_pair, eval_label = EVALUATION_MODES[mode]
    lines += [
        "",
        "What it costs, and what stays",
        "",
        "| Item | Cost | After the run |",
        "|---|---|---|",
    ]
    lines += [part[0] for part in endpoint_parts]
    if mode != "none":
        kept = (
            "scores stay in the run results only"
            if denied
            else "scores stay in the run results and on the leaderboard"
        )
        lines.append(
            f"| Test-set scoring jobs: {per_pair * len(pairs)} ({heldout_count} test "
            "problems each) | the model's inference on every test problem (the price "
            "above), plus your criteria judge's tokens if your criteria use one | "
            f"{kept} |"
        )
    seen = set()
    for o, part in enumerate(grader_parts):
        if part[2] and part[2] not in seen:
            seen.add(part[2])
            lines.append(part[2])
        if graders[o].get("kind") == "judge":
            judge = graders[o]["judge_model"]
            lines.append(
                f"| APO's judge for {_cell(objectives[o].get('label'))} | "
                f"{_token_price_cell(judge, token_prices)}; APO calls it for every "
                "candidate prompt on every practice problem | nothing to delete |"
            )
    lines.append(
        "| APO itself | APO has no charge of its own: you pay only the items above, "
        "at their public prices | nothing to delete |"
    )

    notes = []
    if denied:
        notes.append(LEADERBOARD_DENIED)
    if mode == "optimized_only":
        notes.append(
            "- Only the improved prompt is tested: step 6 measured your current "
            "prompt the same way, so its step-6 score is the comparison. To also "
            f"re-test your current prompt, say so: that adds {len(pairs)} test job(s)."
        )
    elif mode == "both" and reasons:
        notes.append(
            "- Both prompts are tested, because "
            + "; and ".join(reasons)
            + ". So the step-6 score is not the same measurement."
        )
    elif mode == "both":
        notes.append("- Both prompts are tested, as you asked.")
    if mode == "both" and len(objectives) > 1:
        notes.append(
            "- The current prompt is tested again in every run, so each objective "
            "adds its own test job and leaderboard row for it."
        )
    for o, part in enumerate(grader_parts):
        if graders[o].get("kind") == "lambda":
            notes.append(
                f"- The grader Lambda **{_function_name(graders[o]['lambda_arn'])}** "
                "is smoke-checked right after you say yes, before the run starts; a "
                "failed check stops the launch; a denied check is reported and the run "
                "starts without it."
            )
    lines += ["", "Before you say yes", ""] + (notes or ["- Nothing else to know."])

    fence = "````" if "```" in prompt else "```"
    lines += [
        "",
        "Your current prompt (unchanged)",
        "",
        fence + "text",
        prompt,
        fence,
        "",
        "Each problem goes where it says `{{query}}`.",
        "",
    ]
    deploys = [part[4] for part in grader_parts if part[4]]
    start = "Start this run?" if len(pairs) == 1 else f"Start these {len(pairs)} runs?"
    if deploys:
        updated = any(
            graders[o].get("deploy") == "update"
            for o in range(len(objectives))
            if graders[o].get("kind") == "lambda"
        )
        verb = "deploys" if updated else "creates"
        plural = len(deploys) > 1
        what = f"the grader Lambda{'s' if plural else ''} " + ", ".join(f"**{n}**" for n in deploys)
        stays = "They stay" if plural else "It stays"
        lines.append(
            f'> "{start} Yes also {verb} {what}. {stays} after the run. Nothing '
            'starts until you say yes."'
        )
    else:
        lines.append(f'> "{start} Nothing starts until you say yes."')

    # Details: every id, ARN, hash, path, account, timeout, parity result and price source.
    details = ["", "<details>", "<summary>Details</summary>", "", "| Item | Value |", "|---|---|"]
    for m, o in pairs:
        details.append(
            f"| Run id ({_cell(names[m])}, {_cell(objectives[o].get('label'))}) | "
            f"`{run_ids[(m, o)]}` |"
        )
    for m, model in enumerate(models):
        details.append(
            f"| Model id ({_cell(names[m])}) | `{model.get('model_id')}` "
            f"({model.get('source')}) |"
        )
        endpoint = endpoints[m]
        if endpoint.get("mode") == "temporary":
            details.append(
                f"| Endpoint ({_cell(names[m])}) | new temporary endpoint, "
                f"`{endpoint['instance_type']}`"
                f"{_hosting_config_words(endpoint)} |"
            )
        elif endpoint.get("mode") == "reuse":
            details.append(
                f"| Endpoint ({_cell(names[m])}) | reuse " f"`{endpoint['endpoint_name']}` |"
            )
        else:
            details.append(f"| Endpoint ({_cell(names[m])}) | none (Bedrock serves the model) |")
    for o, objective in enumerate(objectives):
        metrics = ", ".join(
            f"`{m.get('name')}` (weight {_weight_text(m.get('weight'))}, "
            f"{m.get('weight_source')})"
            for m in objective.get("metrics") or []
        )
        details.append(f"| Objective label {o} | `{objective.get('label')}`: {metrics} |")
        details.append(f"| Grader (`{objective.get('label')}`) | {_cell(grader_parts[o][3])} |")
    details.append(f"| Baseline prompt | {source_text}; read-only, the same for every run |")
    details += rows_details
    if details_baseline:
        details.append(details_baseline)
    parity = decisions.get("parity")
    if mode != "none" and parity:
        failed = [key for key in PARITY_CHECKS if not parity["checks"][key]]
        text = parity["status"] + (f"; false: {', '.join(failed)}" if failed else "")
        if parity.get("no_step6_job"):
            text += "; no step-6 job for " + ", ".join(f"`{m}`" for m in parity["no_step6_job"])
        if parity.get("unsendable_params"):
            text += "; step 6 also set " + ", ".join(f"`{p}`" for p in parity["unsendable_params"])
        details.append(f"| Parity check | `{parity.get('id')}`: {text} |")
    details.append(f"| Held-out evaluation | `{mode}`: {eval_label} |")
    for (m, o), entry in sorted(leaderboard.items()):
        roles = ", ".join(f"`{r}`" for r in entry.get("roles") or []) or "not recorded"
        denying = entry.get("denied_by") or []
        text = f"{entry['status']} for `sagemaker:AddCandidate` ({roles})"
        if denying:
            text += "; denied by " + ", ".join(f"`{d}`" for d in denying)
        if entry["status"] == "unknown":
            text += "; the role policies could not be read, so this does not block the launch"
        details.append(f"| Leaderboard access (`{run_ids[(m, o)]}`) | {_cell(text)} |")
    details += [
        f"| APO jobs (one per run) | {len(pairs)} |",
        f"| Held-out GenAIEvaluation jobs ({eval_label}"
        + (f", {heldout_count} rows each" if per_pair else "")
        + f") | {per_pair * len(pairs)} |",
        f"| Temporary endpoints | {temporary} |",
    ]
    if price_source:
        details.append(f"| Price source | {_cell(price_source)} |")
    details += ["", "</details>"]
    return "\n".join(lines + details) + "\n"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--project-dir", required=True)
    parser.add_argument("--run-id", action="append", default=[], required=True)
    parser.add_argument("--price", action="append", default=[])
    parser.add_argument("--token-price", action="append", default=[])
    parser.add_argument("--price-source", default="")
    args = parser.parse_args(argv)
    try:
        run_ids = _parse_run_ids(args.run_id)
        card = render(
            load_decisions(args.project_dir, run_ids),
            run_ids,
            _parse_prices(args.price),
            args.price_source,
            _parse_token_prices(args.token_price),
        )
    except CheckpointError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    sys.stdout.write(card)
    return 0


if __name__ == "__main__":
    sys.exit(main())
