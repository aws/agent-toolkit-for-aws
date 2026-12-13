#!/usr/bin/env python3
"""Turn the facts the agent gathered into the prepared compute config: both eligibility trees and the result check.

Usage:
    python choose_compute.py --facts <facts.json>

The script reads one JSON file, evaluates the serverless tree (S0 to S3, S5, S6) and the serverful
tree (H, F1, F2 to F4, then the preference list from P1 to P3), stops each tree at its first unmet requirement, and prints the
``compute_choice`` JSON that ``references/compute-prepared-config.md`` documents. It makes no API call.

Input (every key is optional unless marked required):

    {
      "byo": false,                                   # the request brings its own script or image (S0)
      "longest_row_tokens": 5000,                     # int; null skips the two length checks
      "longest_row_source": "estimate",               # customer | estimate, passed through
      "longest_row_estimate": { ...output of estimate_row_tokens.py... },  # passed through
      "dataset_rows": 1500,                           # training rows, int or null (S4 signal)
      "dataset_rows_source": "dq_report",             # customer | dq_report, passed through
      "technique": "SFT",                             # SFT | DPO | RLVR | RLAIF; else serverless.config, else the recipe (S4)
      "epochs": 3,                                    # the job's epochs, int or null: null uses the technique default (S4)
      "customer": {
        "compute_requirements": ["training plan team-p4d"],  # training plan or other compute phrase the request names (S6)
        "requested_instance_types": ["ml.g5.2xlarge"],  # instance types the request names explicitly (S6, explicit compute)
        "explicit_serverful": false,                  # the request asks to run on its own instances / a training job (explicit compute)
        "requested_nodes": null,                      # int or null (S6, F4)
        "wants_fixed_instances": false,               # soft preference, a recommendation signal
        "wants_node_control": false,                  # soft preference, a recommendation signal
        "hpo_requested": false,                       # H: the customer asks to search hyperparameters
        "starts_from_model_package": false,           # F0: the starting model is a model package or its ARN
        "hpo_signal": null                            # H1..H5, the trigger, passed through
      },
      "serverless": {
        "region_ok": true,                            # S1
        "offered": true,                              # S2
        "max_sequence_tokens": 4096,                  # S3, from the documented sequence-length table
        "unsupported_settings": [],                   # S5, settings the serverless recipe does not expose
        "config": {}                                  # the current serverless config, passed through
      },
      "serverful": {
        "region_ok": true,                            # F1
        "recipes": [ ...entries of <Trainer>.list_serverful_recipes(model)... ],   # F2 (empty list: no recipe)
        "recipe_gpus_per_node": {"<recipe name>": 8}, # GPUs per node the recipe is sized for (trainer.devices)
        "gpus_per_instance": {"ml.g5.2xlarge": 1},    # EC2 GPU count per instance type
        "byo_instances": [{"instance_type": "ml.g5.2xlarge", "instance_count": 1}],  # BYO only
        "recipe_length_is_ceiling": true              # false: the recipe length is a default the job may raise
      },
      "capacity": { ...output of list_serverful_capacity.py... }
    }

Notes:
    * Only an Active plan backs an entry. A plan-backed entry is not filtered by quota, because the
      plan holds the capacity. A Scheduled plan has not started: it never backs an entry, picks the
      recipe or sets a signal. When it could hold one of the chosen recipe's instance types, it is
      reported in ``serverful.scheduled_plan_notice`` as information only.
    * Only a verl recipe may list an instance type off its tested list, and only one the request
      names, when the account has quota for it and the GPU count per instance is known. It carries
      a label.
    * With several recipes left after F2 to F4, the one that fits the longest row wins (when none
      fits, the longest one), then the one with an Active-plan-backed entry, then the one with a
      quota-backed entry, then the one with more entries, then the first in input order.
    * With ``recipe_length_is_ceiling`` false, F3 never fails: the recipes that fit come first, and
      when none fits every recipe stays and ``sequence_length_raise_needed`` is set.
    * S4: when the training dataset's row-epochs (``dataset_rows`` x 0.9 x epochs)
      reach the technique's ``ROW_EPOCH_THRESHOLDS`` value, the ``row_count`` signal holds, so serverful
      is recommended when both options are eligible. The technique is ``technique``, else
      ``serverless.config.technique``, else the first recipe's; a technique not in the table gets
      no signal. It is a signal only.
    * Explicit compute: ``customer.requested_instance_types`` narrows every recipe's list to those
      types, and they or ``customer.explicit_serverful`` make the request explicit. When the
      serverful tree then passes, ``path`` is serverful and ``explicit_compute.met`` is true: no
      options screen. When it does not, the result is computed without them so both options can be
      shown, and ``explicit_compute.reason`` says why the named compute cannot run the job.
    * No price, rate, total or "paid for" field is computed or printed.
"""

import argparse
import json
import sys

MAX_PREFERENCES = 5
# S4: a training dataset whose row-epochs reach its technique's threshold is a serverful
# recommendation signal (``row_count``). It never makes an option ineligible.
# Row-epochs = dataset_rows x S4_TRAINED_FRACTION x epochs. Epochs are the job's ``epochs`` fact,
# else ``serverless.config.hyperparameters.max_epochs``, else the technique's default_epochs.
# This is the ONE place to set S4 values: one entry per technique (keys upper case). A technique
# with no entry, or an unknown technique, gets no S4 signal.
# Starter values from the per-technique serverless runtime estimates.
ROW_EPOCH_THRESHOLDS = {
    "SFT": {"row_epochs": 40000, "default_epochs": 3},
    "DPO": {"row_epochs": 10000, "default_epochs": 3},
    "RLVR": {"row_epochs": 60000, "default_epochs": 2},
    "RLAIF": {"row_epochs": 30000, "default_epochs": 2},
}
S4_TRAINED_FRACTION = 0.9  # the serverless train/validation split the estimates assume
PLAN_TARGET = "training-job"
OFF_LIST_LABEL = "not on the recipe's tested list"
QUOTA_CONSOLE_URL = "https://console.aws.amazon.com/servicequotas/home/services/sagemaker/quotas"
HPO_REASON = "this reference has no validated workflow for a serverful hyperparameter search"
HPO_ALTERNATIVE = (
    "neither option searches hyperparameters for this job: run one serverful training job "
    "with hyperparameter values you choose"
)


def _unmet(requirement, why):
    return f"{requirement}: {why}"


def _code(unmet):
    """Return the requirement code of an unmet requirement ("S3", "H", ...), or None."""
    return unmet.split(":", 1)[0] if unmet else None


def serverless_unmet(facts):
    """Return the first unmet serverless requirement as "S<n>: why", or None when eligible."""
    customer = facts.get("customer") or {}
    serverless = facts.get("serverless") or {}
    longest = facts.get("longest_row_tokens")

    if facts.get("byo"):
        return _unmet(
            "S0", "the request brings its own script or image, which only a serverful job runs"
        )
    if not serverless.get("region_ok"):
        return _unmet("S1", "serverless customization is not available in this region")
    if not serverless.get("offered"):
        return _unmet("S2", "serverless customization does not offer this model and technique")
    maximum = serverless.get("max_sequence_tokens")
    if longest is not None and not (
        isinstance(maximum, (int, float)) and not isinstance(maximum, bool)
    ):
        return _unmet("S3", "the serverless maximum for this model and technique was not looked up")
    if longest is not None and longest > maximum:
        return _unmet(
            "S3",
            f"the longest row is {longest} tokens and the serverless maximum is {maximum} tokens",
        )
    if serverless.get("unsupported_settings"):
        names = ", ".join(serverless["unsupported_settings"])
        return _unmet("S5", f"the serverless recipe does not expose: {names}")
    requirements = list(customer.get("compute_requirements") or [])
    requirements += [f"instance type {name}" for name in _requested_types(facts)]
    if customer.get("explicit_serverful") and not requirements:
        requirements.append("your own instances")
    if customer.get("requested_nodes") is not None:
        requirements.append(f"{customer['requested_nodes']} node(s)")
    if requirements:
        return _unmet(
            "S6",
            "the request needs compute that service-managed capacity does not give: "
            + ", ".join(requirements),
        )
    return None


def _gpus(recipe, instance_type, facts):
    """Return (the recipe's GPUs per node, the instance type's GPU count); either can be None."""
    serverful = facts.get("serverful") or {}
    per_node = (serverful.get("recipe_gpus_per_node") or {}).get(recipe["name"])
    per_instance = (serverful.get("gpus_per_instance") or {}).get(instance_type)
    return per_node, per_instance


def _instance_count(recipe, instance_type, facts):
    """Return the instance count a recipe needs on one instance type, or None when it cannot run there.

    The count is the recipe's tested node count. It is never raised to reach the recipe's GPU total
    with more, smaller instances: the SDK leaves the template's GPUs per node (trainer.devices)
    unchanged, so an instance with fewer GPUs than that cannot run the recipe. A type off the
    recipe's list needs both GPU figures, because nothing else says it fits.
    """
    per_node, per_instance = _gpus(recipe, instance_type, facts)
    if per_node and per_instance and per_instance < per_node:
        return None
    if instance_type not in recipe["supported_instance_types"] and not (per_node and per_instance):
        return None
    return recipe.get("instance_count") or 1


def _candidates(recipe, facts, quotas):
    """Return P1: [(instance_type, instance_count, label)] for one recipe, tested types first."""
    candidates: list = []
    for instance_type in recipe["supported_instance_types"]:
        count = _instance_count(recipe, instance_type, facts)
        if count:
            candidates.append((instance_type, count, None))
    if recipe.get("family") == "verl":
        known = {candidate[0] for candidate in candidates}
        for instance_type in _requested_types(facts):
            if instance_type not in known and quotas.get(instance_type, 0) > 0:
                count = _instance_count(recipe, instance_type, facts)
                if count:
                    candidates.append((instance_type, count, OFF_LIST_LABEL))
    return candidates


def _training_plans(capacity, status):
    """Return the plans of ``capacity`` with this status that target training jobs."""
    return [
        plan
        for plan in capacity.get("plans") or []
        if plan.get("status") == status and PLAN_TARGET in (plan.get("targets") or [])
    ]


def _plan_match(plan, candidates, used_types=(), unknown_count_matches=False):
    """Return the first candidate (type, count, label) this plan can hold, or None.

    ``unknown_count_matches`` lets a plan with no reported free count match on its instance
    type alone: right for the information-only Scheduled notice, never for an entry.
    """
    for instance_type, count, label in candidates:
        if instance_type in used_types or instance_type not in (plan.get("instance_types") or []):
            continue
        available = plan.get("available_instance_count")
        # An unknown free count is not capacity: the plan backs no entry and sets no recommendation.
        if available is None and unknown_count_matches:
            return instance_type, count, label
        if available is None or available < count:
            continue
        return instance_type, count, label
    return None


def scheduled_plan_notice(candidates, capacity):
    """Return the advisory for the first Scheduled plan that could hold a candidate, or None.

    A Scheduled plan has not started, so it never backs an entry, picks a recipe or sets a
    signal. It is reported only so the customer knows it exists and when it starts.
    """
    for plan in _training_plans(capacity, "Scheduled"):
        match = _plan_match(plan, candidates, unknown_count_matches=True)
        if match:
            instance_type, count, _ = match
            start = plan.get("start_time")
            when = f"starting {start}" if start else "that has not started"
            return {
                "plan_name": plan.get("name"),
                "training_plan_arn": plan.get("arn"),
                "instance_type": instance_type,
                "instance_count": count,
                "start_time": start,
                "text": (
                    f"You have a training plan {plan.get('name')} for {count} x {instance_type} "
                    f"{when}; it can't run this job until then."
                ),
            }
    return None


def preference_list(candidates, capacity):
    """Return (entries, quota_notice) for P2 to P4 over the candidates [(type, count, label)].

    Only an Active plan backs an entry. A Scheduled plan is left to ``scheduled_plan_notice``.
    """
    quotas = capacity.get("quotas") or {}
    entries = []
    used_types: set = set()

    for plan in _training_plans(capacity, "Active"):
        match = _plan_match(plan, candidates, used_types)
        if match:
            instance_type, count, label = match
            entries.append(
                {
                    "instance_type": instance_type,
                    "instance_count": count,
                    "training_plan_arn": plan["arn"],
                    "label": label,
                }
            )
            used_types.add(instance_type)

    for instance_type, count, label in candidates:
        if instance_type in used_types or quotas.get(instance_type, 0) < count:
            continue
        entries.append({"instance_type": instance_type, "instance_count": count, "label": label})
        used_types.add(instance_type)

    if entries:
        return entries[:MAX_PREFERENCES], None

    fallback = [
        {"instance_type": instance_type, "instance_count": count, "label": label}
        for instance_type, count, label in candidates
        if label is None
    ][:MAX_PREFERENCES]
    notice = (
        "No candidate instance type has training-job quota for the instance count it needs. "
        "Request an increase for the type you want in Service Quotas "
        f"({QUOTA_CONSOLE_URL}), quota name '<instance type> for training job usage'. "
        "Nothing has been requested."
    )
    return fallback, notice if fallback else None


def _recipe_options(facts):
    """Return (options, unmet): the recipes that pass F2 to F4 with their P-step results, or the first unmet F-step."""
    serverful = facts.get("serverful") or {}
    capacity = facts.get("capacity") or {}
    quotas = capacity.get("quotas") or {}
    longest = facts.get("longest_row_tokens")
    nodes = (facts.get("customer") or {}).get("requested_nodes")

    recipes = list(serverful.get("recipes") or [])
    if not recipes:
        return [], _unmet("F2", "no serverful recipe covers this model and technique")

    fitting = [
        recipe
        for recipe in recipes
        if longest is None or (recipe.get("sequence_length_tokens") or 0) >= longest
    ]
    if not fitting and serverful.get("recipe_length_is_ceiling") is False:
        fitting = sorted(recipes, key=lambda recipe: -(recipe.get("sequence_length_tokens") or 0))
    if not fitting:
        if all(recipe.get("sequence_length_tokens") is None for recipe in recipes):
            return [], _unmet(
                "F3", "the recipe's sequence length could not be read from the Hub document"
            )
        longest_recipe = max((recipe.get("sequence_length_tokens") or 0) for recipe in recipes)
        return [], _unmet(
            "F3",
            f"the longest row is {longest} tokens and the longest recipe sequence length is {longest_recipe} tokens",
        )

    tested = [
        recipe
        for recipe in fitting
        if nodes is None or (recipe.get("instance_count") or 1) >= nodes
    ]
    if not tested:
        best = max((recipe.get("instance_count") or 1) for recipe in fitting)
        return [], _unmet(
            "F4", f"the job needs {nodes} nodes and the recipes were tested with at most {best}"
        )

    options = []
    requested = _requested_types(facts)
    for recipe in tested:
        candidates = _candidates(recipe, facts, quotas)
        if requested:
            candidates = [candidate for candidate in candidates if candidate[0] in requested]
        if not candidates:
            continue
        entries, notice = preference_list(candidates, capacity)
        if not entries:
            continue
        options.append(
            {"recipe": recipe, "entries": entries, "quota_notice": notice, "candidates": candidates}
        )
    if not options:
        if requested:
            return [], _unmet("P1", _requested_reason(tested, requested, facts, quotas))
        return [], _unmet("P1", "no recipe lists an instance type that can be sized for this job")
    return options, None


def _requested_types(facts):
    """Return the instance types the request names, in order, without duplicates."""
    names = (facts.get("customer") or {}).get("requested_instance_types") or []
    return list(dict.fromkeys(str(name) for name in names if name))


def _requested_reason(recipes, requested, facts, quotas):
    """Say why no recipe can run on the requested instance types."""
    parts = []
    for instance_type in requested:
        why = None
        for recipe in recipes:
            listed = instance_type in (recipe.get("supported_instance_types") or [])
            off_list = recipe.get("family") == "verl"
            if not (listed or off_list):
                continue
            count = _instance_count(recipe, instance_type, facts)
            if not count:
                per_node, per_instance = _gpus(recipe, instance_type, facts)
                if per_node and per_instance and per_instance < per_node:
                    why = (
                        f"{instance_type}: it has {per_instance} GPU(s) and the recipe {recipe['name']} "
                        f"needs {per_node} per instance"
                    )
                else:
                    why = f"{instance_type}: the recipe {recipe['name']} cannot be sized for it"
                continue
            quota = quotas.get(instance_type, 0)
            why = (
                f"{instance_type}: the recipe {recipe['name']} needs {count} instance(s) and the "
                f"training-job quota is {quota}"
            )
            break
        if why is None:
            only_verl = (
                ""
                if any(r.get("family") == "verl" for r in recipes)
                else (" (only a verl recipe runs on an instance type off its tested list)")
            )
            why = f"{instance_type}: no recipe for this model and technique lists it{only_verl}"
        parts.append(why)
    return "the instance type you named cannot run this job: " + "; ".join(parts)


def _best_option(options, longest=None):
    def score(option):
        entries = option["entries"]
        length = option["recipe"].get("sequence_length_tokens") or 0
        shortfall = min(0, length - longest) if longest is not None else 0
        return (
            shortfall,
            any(entry.get("training_plan_arn") for entry in entries),
            option["quota_notice"] is None and bool(entries),
            len(entries),
        )

    best = options[0]
    for option in options[1:]:
        if score(option) > score(best):
            best = option
    return best


def serverful_choice(facts):
    """Return (serverful block, unmet) for the serverful tree: one of them is None."""
    serverful = facts.get("serverful") or {}
    capacity = facts.get("capacity") or {}
    longest = facts.get("longest_row_tokens")

    if (facts.get("customer") or {}).get("hpo_requested"):
        return None, _unmet("H", HPO_REASON)
    if (facts.get("customer") or {}).get("starts_from_model_package"):
        return None, _unmet(
            "F0",
            "this reference has no validated workflow for starting a serverful job from a model package",
        )
    # A BYO job needs only training jobs in the region, so an unset region_ok counts as available
    # there; only an explicit false blocks it. A recipe job still needs region_ok from F1.
    region_ok = serverful.get("region_ok")
    if region_ok is None and facts.get("byo"):
        region_ok = True
    if not region_ok:
        return None, _unmet("F1", "SageMaker training jobs are not available in this region")

    if facts.get("byo"):
        candidates = [
            (item["instance_type"], int(item.get("instance_count") or 1), None)
            for item in serverful.get("byo_instances") or []
        ]
        if not candidates:
            return None, _unmet(
                "P1", "the request names no instance type to run its own script or image on"
            )
        entries, notice = preference_list(candidates, capacity)
        if not entries:
            return None, _unmet(
                "P1", "the request names no instance type to run its own script or image on"
            )
        return (
            {
                "recipe": None,
                "recipe_family": None,
                "instance_preferences": entries,
                "quota_notice": notice,
                "longest_row_tokens": longest,
                "recipe_sequence_length": None,
                "recipe_length_is_ceiling": False,
                "sequence_length_raise_needed": False,
                "scheduled_plan_notice": scheduled_plan_notice(candidates, capacity),
            },
            None,
        )

    options, unmet = _recipe_options(facts)
    if unmet:
        return None, unmet
    best = _best_option(options, longest)
    recipe = best["recipe"]
    recipe_length = recipe.get("sequence_length_tokens")
    raise_needed = bool(
        longest is not None and recipe_length is not None and longest > recipe_length
    )
    return (
        {
            "recipe": recipe["name"],
            "recipe_family": recipe.get("family"),
            "instance_preferences": best["entries"],
            "quota_notice": best["quota_notice"],
            "longest_row_tokens": longest,
            "recipe_sequence_length": recipe_length,
            "recipe_length_is_ceiling": serverful.get("recipe_length_is_ceiling") is not False,
            "sequence_length_raise_needed": raise_needed,
            "scheduled_plan_notice": scheduled_plan_notice(best["candidates"], capacity),
        },
        None,
    )


def _serverful_reason(block):
    entries = block["instance_preferences"]
    if block["recipe"] is None:
        return "Serverful runs your own script or image on instances you choose."
    parts = [f"Serverful uses the recipe {block['recipe']} on instances you control"]
    if any(entry.get("training_plan_arn") for entry in entries):
        parts.append("a training plan you hold reserves the first instance in the list")
    if block.get("sequence_length_raise_needed"):
        parts.append(
            f"the recipe's default sequence length is {block['recipe_sequence_length']} tokens, "
            f"so the job raises it to fit your longest row ({block['longest_row_tokens']} tokens)"
        )
    elif block["quota_notice"]:
        parts.append("your account has no quota for these instance types")
    return "; ".join(parts) + "."


def _dataset_rows(facts):
    """Return the training dataset's row count as an int, or None when it is not known."""
    rows = facts.get("dataset_rows")
    if rows is None or isinstance(rows, bool):
        return None
    return int(rows)


def _technique(facts):
    """Return the job's technique (SFT, DPO, RLVR, RLAIF) in upper case, or None."""
    technique = facts.get("technique") or ((facts.get("serverless") or {}).get("config") or {}).get(
        "technique"
    )
    if not technique:
        recipes = (facts.get("serverful") or {}).get("recipes") or []
        technique = next(
            (recipe.get("technique") for recipe in recipes if recipe.get("technique")), None
        )
    return str(technique).upper() if technique else None


def row_epoch_threshold(technique=None, table=None):
    """Return the S4 entry {row_epochs, default_epochs} for the technique, or None."""
    table = ROW_EPOCH_THRESHOLDS if table is None else table
    key = str(technique).upper() if technique else None
    entry = table.get(key) if key else None
    if not entry or entry.get("row_epochs") is None:
        return None
    return entry


def _epochs(facts, entry):
    """Return (epochs, source): the job's, the serverless config's, else the technique default."""
    given = facts.get("epochs")
    if given is None:
        hyperparameters = ((facts.get("serverless") or {}).get("config") or {}).get(
            "hyperparameters"
        ) or {}
        given = hyperparameters.get("max_epochs")
        if given is not None:
            return int(given), "config"
    else:
        return int(given), "job"
    return (int(entry["default_epochs"]), "technique_default") if entry else (None, None)


def row_count_signal(facts):
    """Return the row_count_threshold block and whether the row-count signal holds (requirement S4)."""
    rows = _dataset_rows(facts)
    technique = _technique(facts)
    entry = row_epoch_threshold(technique)
    epochs, epochs_source = _epochs(facts, entry)
    row_epochs = None
    if rows is not None and epochs is not None:
        row_epochs = int(round(rows * S4_TRAINED_FRACTION * epochs))
    holds = bool(entry and row_epochs is not None and row_epochs >= entry["row_epochs"])
    block = {
        "unit": "row_epochs",
        "row_epochs": entry["row_epochs"] if entry else None,
        "technique": technique,
        "epochs": epochs,
        "epochs_source": epochs_source,
        "trained_fraction": S4_TRAINED_FRACTION,
        "dataset_row_epochs": row_epochs,
    }
    return block, holds


def _serverless_reason(facts):
    maximum = (facts.get("serverless") or {}).get("max_sequence_tokens")
    longest = facts.get("longest_row_tokens")
    if (facts.get("customer") or {}).get("hpo_requested"):
        base = (
            "Serverless runs the hyperparameter search you asked for; this reference has no validated "
            "workflow for one on serverful"
        )
    else:
        base = "Serverless needs no instance, quota or plan: the service manages the compute"
    if longest is not None and maximum:
        base += f", and your longest row ({longest} tokens) fits its maximum ({maximum} tokens)"
    return base + "."


def choose_compute(facts):
    """Return the compute_choice dict for the gathered facts.

    Explicit compute: when the request names instance types or asks to run on its own
    instances, a serverful result that meets every check is the customer's pick (``path`` is
    serverful, no options screen). When it does not, the result is the one without the named
    instances, so both options can be shown, with ``explicit_compute.reason`` saying why.
    """
    customer = facts.get("customer") or {}
    requested = _requested_types(facts)
    explicit = bool(requested or customer.get("explicit_serverful"))
    result = _choose(facts)
    block = {"requested": explicit, "instance_types": requested, "met": False, "reason": None}
    if not explicit:
        result["explicit_compute"] = block
        return result
    if result["serverful"] is not None:
        block["met"] = True
        result["path"] = "serverful"
        result["recommended"] = "serverful"
        result["explicit_compute"] = block
        return result
    block["reason"] = result["unmet"]["serverful"]
    relaxed = json.loads(json.dumps(facts))
    relaxed_customer = relaxed.setdefault("customer", {})
    relaxed_customer["requested_instance_types"] = []
    relaxed_customer["explicit_serverful"] = False
    fallback = _choose(relaxed)
    fallback["explicit_compute"] = block
    return fallback


def _choose(facts):
    """Return the compute_choice dict without the explicit-compute rule."""
    serverless_why = serverless_unmet(facts)
    serverful_block, serverful_why = serverful_choice(facts)
    customer = facts.get("customer") or {}
    longest = facts.get("longest_row_tokens")

    serverless_ok = serverless_why is None
    serverful_ok = serverful_why is None
    signals = []
    reasons = []
    alternatives: list = []

    if serverful_ok and any(
        entry.get("training_plan_arn") for entry in serverful_block["instance_preferences"]
    ):
        signals.append("training_plan")
    if serverful_ok and customer.get("wants_fixed_instances"):
        signals.append("fixed_instances")
    if serverful_ok and customer.get("wants_node_control"):
        signals.append("node_control")
    rows = _dataset_rows(facts)
    row_count_block, row_count_holds = row_count_signal(facts)
    if serverful_ok and row_count_holds:
        signals.append("row_count")

    if serverless_ok:
        reason = _serverless_reason(facts)
        if (
            not row_count_holds
            and row_count_block.get("dataset_row_epochs") is not None
            and row_count_block.get("row_epochs")
        ):
            # S4 below its threshold: show the arithmetic, so the row count is part of why serverless fits.
            reason = (
                f"{reason[:-1]}; your training dataset has {rows:,} rows: {rows:,} x {S4_TRAINED_FRACTION} x "
                f"{row_count_block['epochs']} epochs = {row_count_block['dataset_row_epochs']:,} row-epochs, below the "
                f"{row_count_block['row_epochs']:,} row-epoch threshold for {row_count_block['technique']} at which "
                "serverful is recommended."
            )
        reasons.append(reason)
    if serverful_ok:
        reason = _serverful_reason(serverful_block)
        if "row_count" in signals:
            reason = (
                f"{reason[:-1]}; your training dataset has {rows} rows, which at "
                f"{row_count_block['epochs']} epochs is about {row_count_block['dataset_row_epochs']} row-epochs, at or above the "
                f"{row_count_block['row_epochs']} row-epoch threshold for {row_count_block['technique']} above which serverful "
                "is recommended."
            )
        reasons.append(reason)

    if serverless_ok and serverful_ok:
        recommended = "serverful" if signals else "serverless"
    elif serverful_ok:
        recommended = "serverful"
    elif serverless_ok:
        recommended = "serverless"
    else:
        recommended = None
        alternatives = []
        if serverful_why.startswith("H:"):
            alternatives.append(HPO_ALTERNATIVE)
        alternatives += ["choose another model or technique"]
        alternatives.append(
            "name an instance type for your own script or image"
            if facts.get("byo")
            else "bring your own script (own-container training job)"
        )
        if serverful_why.startswith("F4"):
            alternatives.append("run on a HyperPod cluster")
        if serverful_why.startswith("F3"):
            longest_recipe = max(
                (recipe.get("sequence_length_tokens") or 0)
                for recipe in (facts.get("serverful") or {}).get("recipes") or []
            )
            if longest_recipe > 0:
                alternatives.append(f"shorten or drop the rows longer than {longest_recipe} tokens")

    return {
        "path": None,
        "recommended": recommended,
        "reasons": reasons,
        "signals": signals,
        "longest_row_tokens": longest,
        "longest_row_source": facts.get("longest_row_source"),
        "longest_row_estimate": facts.get("longest_row_estimate"),
        "dataset_rows": rows,
        "dataset_rows_source": facts.get("dataset_rows_source") if rows is not None else None,
        "row_count_threshold": row_count_block,
        "hpo_requested": bool(customer.get("hpo_requested")),
        "hpo_signal": customer.get("hpo_signal"),
        "serverful": serverful_block if serverful_ok else None,
        "serverless": (
            {
                "config": (facts.get("serverless") or {}).get("config") or {},
                "max_sequence_length": (facts.get("serverless") or {}).get("max_sequence_tokens"),
            }
            if serverless_ok
            else None
        ),
        "unmet": {
            "serverless": serverless_why,
            "serverful": serverful_why,
            "codes": {"serverless": _code(serverless_why), "serverful": _code(serverful_why)},
            "alternatives": alternatives,
        },
    }


def main(argv):
    """Run the CLI with the arguments after the script name."""
    parser = argparse.ArgumentParser(description=__doc__.strip().split("\n")[0])
    parser.add_argument("--facts", required=True, help="Path of the facts JSON file")
    args = parser.parse_args(argv)
    try:
        with open(args.facts, encoding="utf-8") as handle:
            facts = json.load(handle)
        if not isinstance(facts, dict):
            raise ValueError("the facts file must hold a JSON object")
        result = choose_compute(facts)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
