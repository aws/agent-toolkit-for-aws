#!/usr/bin/env python3
"""Read an RLVR or RLAIF training job's per-step curves, check its health, and select
the checkpoint to evaluate.

Source: ``--training-job-name NAME``, the job's CloudWatch log (log group
``/aws/sagemaker/TrainingJobs``, streams ``NAME/...``; region ``--region``, else
``AWS_REGION``, else ``AWS_DEFAULT_REGION``, else the SDK's configuration).

What the log gives:

* per step, from the trainer's ``step:N - key:value - ...`` lines (values may be wrapped,
  as in ``np.float64(0.5)``): ``critic/rewards/mean``, ``/min``, ``/max``, every
  ``val-core/...`` metric, ``actor/kl_loss``, ``actor/ppo_kl``, ``response_length/mean``,
  ``/max``, ``/clip_ratio``, ``prompt_length/mean``, the zero-advantage counts,
  ``perf/total_num_tokens`` and the top-level ``timing_s/*`` phases;
* ``total_training_steps``, from ``Total training steps: N``;
* ``reward_timeouts``: the ``Timeout for task`` lines before a step line, each one reward
  the trainer timed out and scored 0.0;
* ``trainer_config``, the first value the config dump prints of ``save_freq``,
  ``test_freq``, ``max_response_length`` and ``val_do_sample`` (``do_sample`` of the
  rollout's ``val_kwargs``).

Derived per step: ``responses`` (``perf/total_num_tokens`` / (prompt + response mean
length)), ``zero_adv_share`` (``zero_adv_ratio``, else ``zero_adv_responses`` /
responses), ``reward_timeout_share`` (timeouts / responses), and ``reward_mean_unclipped``
= (mean - clip_ratio x floor) / (1 - clip_ratio), the training reward without the rollouts
cut at the length limit, which score the floor (``--reward-floor``, else the step's
``critic/rewards/min``).

Flags (``flags``):

* ``kl_reference``: ``base`` for a checkpoint init trained with LoRA (``--init-kind
  checkpoint``; ``--lora``/``--no-lora``, LoRA with a warning when neither is given),
  because the trainer's reference policy is then the base with the adapter disabled;
  ``init`` otherwise.
* ``ppo_kl_step1_flag``: step-1 ``actor/ppo_kl`` above 0.01. ``kl_step1_flag`` (``init``
  reference only): step-1 ``actor/kl_loss`` above 0.1; with ``base`` the same comparison
  is ``kl_step1_vs_base``, information about the adapter's distance. ``logprob_mismatch``:
  either flag, because at step 1 the actor and the rollout policy are the same model.
* ``zero_adv_flag``: mean ``zero_adv_share`` of the first 3 steps above 0.6.
* ``clip_flag``: ``response_length/clip_ratio`` above 0.02 on two consecutive steps.
* ``reward_timeout_flag``: a step whose ``reward_timeout_share`` is above 0.005.
* ``overrides``: per key of ``save_freq`` and ``test_freq``, ``{sent, applied, status}``
  from ``--sent-*-freq`` (the values submitted) and the log. ``status`` is ``dropped``
  (applied differs from sent), ``applied`` (they match), or null when either is unknown.
  ``overrides_dropped`` is null when no key has a status.
* ``val_greedy``: ``trainer_config.val_do_sample`` is false.

Validation and selection (``validation``): the curve is every
``val-core/<source>/reward/mean@1`` combined, weighted by each source's validation rows
(``--val-rows-by-source SOURCE=N``, or the ``data_source`` counts of ``--val-file``), else
unweighted with a warning; step 0 is the score before training. A step has a checkpoint
when it is the final step or a multiple of the applied ``save_freq`` (unknown without the
config dump). ``best_step`` is the best validated step (the later on a tie); ``candidates``
are the validated steps with a checkpoint (all of them when the save frequency is
unknown). The noise is 2 x the binomial standard error of the best value on
``--val-rows`` rows (default: the row weights' total) over the reward span
[``--reward-floor``, default 0, 1]. ``selected_step`` is the best candidate when the last
one trails it by more than the noise (``last_trails_best``), else the last
(``within_noise``); with no candidate it is the final step (``final_step``). It is null
without validation rows.
``best_without_checkpoint`` is true when ``best_step`` has no checkpoint and the selected
step trails it by more than the noise.

Reward by epoch (``reward_by_epoch``, with ``--max-epochs`` and the log's total steps):
per epoch the mean training reward, clip ratio and ``reward_mean_unclipped``.

Timing (``timing``): ``step1_seconds``; ``steady_step_seconds``, the median
``timing_s/step`` of ``steady_steps`` (steps 2 onward); ``first_step_extra_seconds``,
step 1 minus that; ``steady_phases``, each ``timing_s/*`` phase's median over those steps;
and ``steady_tokens``, their median ``prompt_length_mean``, ``response_length_mean`` and
``responses`` and their mean ``clip_ratio``.

Report (written to ``--out``, which then prints a one-line summary; printed otherwise)::

    {"schema_version", "source": {"kind", "job", "path"}, "total_training_steps",
     "trainer_config", "steps": [{"step", <metric>: value, ..., <derived>}], "flags",
     "validation": {"metrics", "weighting", "weights", "per_source", "curve",
                    "initial_value", "save_freq", "best_step", "best_value",
                    "best_step_has_checkpoint", "candidates", "last_step",
                    "last_value", "gap", "val_rows", "noise", "selected_step",
                    "selection_reason", "selected_step_has_checkpoint",
                    "best_without_checkpoint"},
     "selected_step", "reward_by_epoch", "timing", "warnings"}

Exit codes: 0 report written; 2 invalid input or a log that cannot be read. CloudWatch
reads use boto3 directly, because the SageMaker Python SDK has no log-reading call.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

SCHEMA_VERSION = "2.0"
EXIT_OK = 0
EXIT_INPUT = 2
LOG_GROUP = "/aws/sagemaker/TrainingJobs"
TRAINER_CONFIG_KEYS = ("save_freq", "test_freq", "val_do_sample", "max_response_length")
OVERRIDE_KEYS = ("save_freq", "test_freq")

KEEP_KEYS = frozenset(
    {
        "critic/rewards/mean",
        "critic/rewards/min",
        "critic/rewards/max",
        "critic/score/mean",
        "actor/kl_loss",
        "actor/ppo_kl",
        "actor/entropy",
        "actor/grad_norm",
        "response_length/mean",
        "response_length/max",
        "response_length/clip_ratio",
        "prompt_length/mean",
        "critic/advantages/zero_adv_ratio",
        "critic/advantages/zero_adv_responses",
        "perf/total_num_tokens",
        "val-aux/response_length/mean",
        "val-aux/response_length/clip_ratio",
    }
)
_KEEP_PATTERNS = (re.compile(r"^timing_s/[^/]+$"), re.compile(r"^val-core/"))
_VAL_REWARD_RE = re.compile(r"^val-core/(.+)/reward/mean@1$")
_STEP_RE = re.compile(r"\bstep:(\d+) - (.*)$")
_TOTAL_RE = re.compile(r"Total training steps:\s*(\d+)")
_TIMEOUT_RE = re.compile(r"Timeout for task", re.IGNORECASE)
_TRAINER_CFG_RE = re.compile(
    r"['\"]?\b(save_freq|test_freq|max_response_length)['\"]?\s*[:=]\s*(-?\d+)\b"
)
_VAL_KWARGS_RE = re.compile(r"\bval_kwargs\b")
_DO_SAMPLE_RE = re.compile(r"['\"]?\bdo_sample['\"]?\s*[:=]\s*(True|False|true|false)\b")
# Lines after a `val_kwargs` key in which its `do_sample` may follow (both dump styles
# print it within a few lines of the key).
VAL_KWARGS_WINDOW = 8
_WRAPPED_RE = re.compile(r"^[A-Za-z_][\w.]*\((.*)\)$")

KL_STEP1_MAX = 0.1
PPO_KL_STEP1_MAX = 0.01
ZERO_ADV_MAX = 0.6
EARLY_STEPS = 3
CLIP_MAX = 0.02
TIMEOUT_SHARE_MAX = 0.005
REWARD_MAX = 1.0
INIT_KINDS = ("base", "checkpoint")


class InputError(Exception):
    """A contract violation in the inputs, or a log that cannot be read."""


def keep_key(key: str) -> bool:
    return key in KEEP_KEYS or any(p.match(key) for p in _KEEP_PATTERNS)


def parse_value(text: str) -> Optional[float]:
    """A logged value as a number: ``0.5``, ``np.float64(0.5)``, ``np.int32(2)``; else None."""
    text = text.strip()
    wrapped = _WRAPPED_RE.match(text)
    if wrapped:
        text = wrapped.group(1).strip()
    try:
        value = float(text)
    except ValueError:
        return None
    if math.isnan(value) or math.isinf(value):
        return None
    return value


def _bool(text: str) -> bool:
    return text.lower() == "true"


def _trainer_config_line(line: str, config: Dict[str, Any], window: int) -> int:
    """Record the trainer-config values one log line holds; returns the lines left in
    which a ``val_kwargs`` block's ``do_sample`` may still follow."""
    for key, value in _TRAINER_CFG_RE.findall(line):
        config.setdefault(key, int(value))
    if "val_do_sample" in config:
        return 0
    marker = _VAL_KWARGS_RE.search(line)
    if marker:
        window, start = VAL_KWARGS_WINDOW + 1, marker.end()
    else:
        start = 0
    if not window:
        return 0
    found = _DO_SAMPLE_RE.search(line, start)
    if found:
        config["val_do_sample"] = _bool(found.group(1))
        return 0
    return window - 1


def parse_log_lines(lines: Iterable[str]) -> Dict[str, Any]:
    """Per-step records, total steps, trainer config, and reward timeouts from log lines."""
    records: Dict[int, Dict[str, Any]] = {}
    total: Optional[int] = None
    trainer_config: Dict[str, Any] = {}
    val_window = 0
    pending_timeouts = 0
    for raw in lines:
        line = raw.rstrip("\n")
        if total is None:
            found = _TOTAL_RE.search(line)
            if found:
                total = int(found.group(1))
        val_window = _trainer_config_line(line, trainer_config, val_window)
        if _TIMEOUT_RE.search(line):
            pending_timeouts += 1
            continue
        match = _STEP_RE.search(line)
        if not match:
            continue
        step = int(match.group(1))
        values: Dict[str, float] = {}
        for part in match.group(2).split(" - "):
            key, sep, value = part.partition(":")
            key = key.strip()
            if not sep or not keep_key(key):
                continue
            number = parse_value(value)
            if number is not None:
                values[key] = number
        if step >= 1:
            values["reward_timeouts"] = (
                records.get(step, {}).get("reward_timeouts", 0) + pending_timeouts
            )
            pending_timeouts = 0
        records.setdefault(step, {"step": step}).update(values)
    return {"records": records, "total_training_steps": total, "trainer_config": trainer_config}


def _num(record: Mapping[str, Any], key: str) -> Optional[float]:
    value = record.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _median(values: Sequence[float]) -> Optional[float]:
    return round(statistics.median(values), 4) if values else None


def _mean(values: Sequence[float]) -> Optional[float]:
    return round(sum(values) / len(values), 6) if values else None


def derive(
    records: Dict[int, Dict[str, Any]], reward_floor: Optional[float]
) -> List[Dict[str, Any]]:
    """Records sorted by step, with the derived per-step values added."""
    out = []
    for step in sorted(records):
        rec = dict(records[step])
        if step >= 1:
            prompt, response = _num(rec, "prompt_length/mean"), _num(rec, "response_length/mean")
            total = _num(rec, "perf/total_num_tokens")
            responses: Optional[float] = None
            if total and prompt is not None and response is not None and prompt + response > 0:
                responses = round(total / (prompt + response))
            rec["responses"] = responses
            ratio = _num(rec, "critic/advantages/zero_adv_ratio")
            zero = _num(rec, "critic/advantages/zero_adv_responses")
            rec["zero_adv_share"] = (
                ratio
                if ratio is not None
                else (round(zero / responses, 6) if zero is not None and responses else None)
            )
            timeouts = int(rec.get("reward_timeouts") or 0)
            rec["reward_timeouts"] = timeouts
            rec["reward_timeout_share"] = round(timeouts / responses, 6) if responses else None
            mean = _num(rec, "critic/rewards/mean")
            clip = _num(rec, "response_length/clip_ratio")
            floor = reward_floor if reward_floor is not None else _num(rec, "critic/rewards/min")
            if mean is None:
                unclipped = None
            elif not clip:
                unclipped = mean
            elif clip >= 1.0 or floor is None:
                unclipped = None
            else:
                unclipped = round((mean - clip * floor) / (1.0 - clip), 6)
            rec["reward_mean_unclipped"] = unclipped
        out.append(rec)
    return out


def kl_reference(args: argparse.Namespace, warnings: List[str]) -> str:
    """The KL reference the init kind implies (see the module docstring)."""
    if args.init_kind != "checkpoint":
        return "init"
    lora = args.lora
    if lora is None:
        warnings.append(
            "checkpoint init with no LoRA setting (--lora or --no-lora): LoRA "
            "is assumed, so the KL reference is the base"
        )
        lora = True
    return "base" if lora else "init"


def _flags(steps: Sequence[Dict[str, Any]], reference: str) -> Dict[str, Any]:
    by_step = {r["step"]: r for r in steps}
    first = by_step.get(1, {})
    kl1, ppo1 = _num(first, "actor/kl_loss"), _num(first, "actor/ppo_kl")
    kl_over = kl1 is not None and kl1 > KL_STEP1_MAX
    # Against the base, step-1 kl_loss is the adapter's distance from it, not a mismatch.
    kl_flag: Optional[bool] = kl_over if reference == "init" else None
    ppo_flag = ppo1 is not None and ppo1 > PPO_KL_STEP1_MAX
    trained = [r for r in steps if r["step"] >= 1]
    early = [
        r["zero_adv_share"] for r in trained[:EARLY_STEPS] if r.get("zero_adv_share") is not None
    ]
    early_mean = _mean(early)
    clip_steps = [
        r["step"] for r in trained if (_num(r, "response_length/clip_ratio") or 0.0) > CLIP_MAX
    ]
    consecutive = any(b == a + 1 for a, b in zip(clip_steps, clip_steps[1:]))
    shares = [
        r["reward_timeout_share"] for r in trained if r.get("reward_timeout_share") is not None
    ]
    return {
        "kl_reference": reference,
        "kl_step1": kl1,
        "kl_step1_flag": kl_flag,
        "kl_step1_vs_base": kl_over if reference == "base" else None,
        "ppo_kl_step1": ppo1,
        "ppo_kl_step1_flag": ppo_flag,
        "logprob_mismatch": bool(kl_flag) or ppo_flag,
        "zero_adv_early": early_mean,
        "zero_adv_flag": early_mean is not None and early_mean > ZERO_ADV_MAX,
        "clip_flag": consecutive,
        "clip_steps": clip_steps,
        "reward_timeouts_total": sum(int(r.get("reward_timeouts") or 0) for r in trained),
        "reward_timeout_flag": any(s > TIMEOUT_SHARE_MAX for s in shares),
    }


def _overrides(trainer_config: Mapping[str, Any], args: argparse.Namespace) -> Dict[str, Any]:
    detail: Dict[str, Any] = {}
    statuses = []
    for key in OVERRIDE_KEYS:
        sent = getattr(args, f"sent_{key}")
        applied = trainer_config.get(key)
        status = None
        if sent is not None and applied is not None:
            status = "dropped" if sent != applied else "applied"
            statuses.append(status)
        detail[key] = {"sent": sent, "applied": applied, "status": status}
    return {
        "overrides": detail,
        "overrides_dropped": "dropped" in statuses if statuses else None,
    }


def validation_rows_by_source(args: argparse.Namespace) -> Optional[Dict[str, int]]:
    """Validation rows per ``data_source``: ``--val-rows-by-source``, else ``--val-file``."""
    if args.val_rows_by_source:
        rows: Dict[str, int] = {}
        for item in args.val_rows_by_source:
            source, sep, count = item.rpartition("=")
            try:
                value = int(count)
            except ValueError:
                value = 0
            if not sep or not source or value < 1:
                raise InputError(f"--val-rows-by-source needs SOURCE=N with N >= 1, got {item!r}")
            rows[source] = value
        return rows
    if args.val_file:
        rows = {}
        for number, line in enumerate(_read_text(args.val_file, "validation file").splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except ValueError as exc:
                raise InputError(f"validation file line {number} is not JSON: {exc}") from exc
            source = row.get("data_source") if isinstance(row, Mapping) else None
            if isinstance(source, str) and source:
                rows[source] = rows.get(source, 0) + 1
        if not rows:
            raise InputError("the validation file has no rows with a data_source")
        return rows
    return None


def _metric_source(metric: str) -> str:
    match = _VAL_REWARD_RE.match(metric)
    return match.group(1) if match else metric


def _validation(
    steps: Sequence[Dict[str, Any]],
    args: argparse.Namespace,
    final_step: Optional[int],
    save_freq: Optional[int],
    source_rows: Optional[Mapping[str, int]],
    warnings: List[str],
) -> Dict[str, Any]:
    metrics = sorted({k for r in steps for k in r if _VAL_REWARD_RE.match(k)})
    sources = {m: _metric_source(m) for m in metrics}
    weights: Optional[Dict[str, int]] = None
    if len(metrics) <= 1:
        weighting = "single"
    elif source_rows and all(s in source_rows for s in sources.values()):
        weighting = "rows"
        weights = {s: source_rows[s] for s in sources.values()}
    else:
        weighting = "unweighted"
        missing = sorted(s for s in sources.values() if s not in (source_rows or {}))
        warnings.append(
            f"several validation sources {metrics}: the curve is their "
            f"unweighted mean (no row counts for {missing}); pass "
            "--val-rows-by-source or --val-file to weight them by rows"
        )
    val_rows = args.val_rows
    if val_rows is None and weights:
        val_rows = sum(weights.values())

    final = final_step if final_step is not None else steps[-1]["step"]

    reached = {r["step"] for r in steps}

    def has_checkpoint(step: int) -> Optional[bool]:
        if save_freq is None:
            return None
        if step not in reached:  # a step the job has not run yet has no checkpoint
            return False
        return step == final or (save_freq > 0 and step % save_freq == 0)

    curve = []
    per_source: Dict[str, List[Dict[str, Any]]] = {sources[m]: [] for m in metrics}
    for rec in steps:
        present = [(m, _num(rec, m)) for m in metrics]
        present = [(m, v) for m, v in present if v is not None]
        if not present:
            continue
        for m, v in present:
            per_source[sources[m]].append({"step": rec["step"], "value": v})
        if weights:
            total = sum(weights[sources[m]] for m, _ in present)
            value = sum(weights[sources[m]] * v for m, v in present) / total  # type: ignore[operator, misc]
        else:
            value = sum(v for _, v in present) / len(present)  # type: ignore[misc]
        curve.append(
            {
                "step": rec["step"],
                "value": round(value, 6),
                "has_checkpoint": has_checkpoint(rec["step"]) if rec["step"] >= 1 else None,
            }
        )
    block: Dict[str, Any] = {
        "metrics": metrics,
        "weighting": weighting,
        "weights": weights,
        "per_source": per_source,
        "curve": curve,
        "initial_value": None,
        "save_freq": save_freq,
        "best_step": None,
        "best_value": None,
        "best_step_has_checkpoint": None,
        "candidates": [],
        "last_step": None,
        "last_value": None,
        "gap": None,
        "val_rows": val_rows,
        "noise": None,
        "selected_step": None,
        "selection_reason": None,
        "selected_step_has_checkpoint": None,
        "best_without_checkpoint": None,
    }
    initial = [p for p in curve if p["step"] == 0]
    if initial:
        block["initial_value"] = initial[0]["value"]
    if save_freq is None:
        warnings.append(
            "the save frequency is unknown (no save_freq in the log's trainer "
            "config): checkpoint availability is not checked"
        )
    validated = [p for p in curve if p["step"] >= 1]
    if not validated:
        warnings.append("no validated training step: no checkpoint is selected")
        return block
    best = max(validated, key=lambda p: (p["value"], p["step"]))
    block.update(
        best_step=best["step"],
        best_value=best["value"],
        best_step_has_checkpoint=best["has_checkpoint"],
    )
    candidates = [p for p in validated if p["has_checkpoint"] is not False]
    block["candidates"] = [p["step"] for p in candidates]
    if candidates:
        top = max(candidates, key=lambda p: (p["value"], p["step"]))
        last = candidates[-1]
        block.update(
            last_step=last["step"],
            last_value=last["value"],
            gap=round(top["value"] - last["value"], 6),
        )
    if not val_rows:
        warnings.append(
            "pass --val-rows (the validation set's row count) to select a " "checkpoint"
        )
        return block
    low = args.reward_floor if args.reward_floor is not None else 0.0
    span = REWARD_MAX - low
    p = min(1.0, max(0.0, (best["value"] - low) / span))
    noise = round(2.0 * span * math.sqrt(p * (1.0 - p) / val_rows), 6)
    block["noise"] = noise
    if candidates:
        if block["gap"] > noise:
            selected, reason = top["step"], "last_trails_best"
        else:
            selected, reason = last["step"], "within_noise"
    else:
        selected, reason = final, "final_step"
    block["selected_step"], block["selection_reason"] = selected, reason
    block["selected_step_has_checkpoint"] = has_checkpoint(selected)
    values = {p["step"]: p["value"] for p in curve}
    if block["best_step_has_checkpoint"] is True:
        block["best_without_checkpoint"] = False
    elif block["best_step_has_checkpoint"] is False and selected in values:
        block["best_without_checkpoint"] = block["best_value"] - values[selected] > noise
    return block


def _reward_by_epoch(
    steps: Sequence[Dict[str, Any]], steps_per_epoch: Optional[int]
) -> Optional[List[Dict[str, Any]]]:
    if not steps_per_epoch:
        return None
    epochs: Dict[int, List[Dict[str, Any]]] = {}
    for rec in steps:
        if rec["step"] >= 1:
            epochs.setdefault((rec["step"] - 1) // steps_per_epoch + 1, []).append(rec)
    out = []
    for epoch in sorted(epochs):
        recs = epochs[epoch]

        def col(key: str) -> List[float]:
            return [v for v in (_num(r, key) for r in recs) if v is not None]

        out.append(
            {
                "epoch": epoch,
                "steps": [r["step"] for r in recs],
                "reward_mean": _mean(col("critic/rewards/mean")),
                "clip_ratio_mean": _mean(col("response_length/clip_ratio")),
                "reward_mean_unclipped": _mean(col("reward_mean_unclipped")),
            }
        )
    return out


def timing_summary(steps: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The report's ``timing`` block from per-step records (see the module docstring)."""
    by_step = {r["step"]: r for r in steps}
    steady = [r for r in steps if r["step"] >= 2]

    def median_of(key: str) -> Optional[float]:
        return _median([v for v in (_num(r, key) for r in steady) if v is not None])

    step1 = _num(by_step.get(1, {}), "timing_s/step")
    steady_step = median_of("timing_s/step")
    phases = sorted({k for r in steady for k in r if k.startswith("timing_s/")})
    clip = [v for v in (_num(r, "response_length/clip_ratio") for r in steady) if v is not None]
    return {
        "step1_seconds": step1,
        "steady_step_seconds": steady_step,
        "first_step_extra_seconds": (
            round(max(0.0, step1 - steady_step), 4)
            if step1 is not None and steady_step is not None
            else None
        ),
        "steady_steps": [r["step"] for r in steady],
        "steady_phases": {k[len("timing_s/") :]: median_of(k) for k in phases},
        "steady_tokens": {
            "prompt_length_mean": median_of("prompt_length/mean"),
            "response_length_mean": median_of("response_length/mean"),
            "responses": median_of("responses"),
            "clip_ratio": _mean(clip),
        },
    }


def build_report(
    parsed: Mapping[str, Any], args: argparse.Namespace, source: Dict[str, Any]
) -> Dict[str, Any]:
    """The report for parsed per-step records (see the module docstring)."""
    warnings: List[str] = []
    records = parsed["records"]
    if not records:
        raise InputError("no per-step metrics found in the source")
    steps = derive(records, args.reward_floor)
    total = parsed.get("total_training_steps")
    found = parsed.get("trainer_config") or {}
    trainer_config = {key: found.get(key) for key in TRAINER_CONFIG_KEYS}
    reference = kl_reference(args, warnings)
    flags = _flags(steps, reference)
    flags.update(_overrides(trainer_config, args))
    do_sample = trainer_config["val_do_sample"]
    flags["val_greedy"] = None if do_sample is None else not do_sample
    validation = _validation(
        steps, args, total, trainer_config["save_freq"], validation_rows_by_source(args), warnings
    )
    steps_per_epoch = None
    if args.max_epochs and total:
        steps_per_epoch = total // args.max_epochs or None
    return {
        "schema_version": SCHEMA_VERSION,
        "source": source,
        "total_training_steps": total,
        "trainer_config": trainer_config,
        "steps": steps,
        "flags": flags,
        "validation": validation,
        "selected_step": validation["selected_step"],
        "reward_by_epoch": _reward_by_epoch(steps, steps_per_epoch),
        "timing": timing_summary(steps),
        "warnings": warnings,
    }


def cloudwatch_lines(job_name: str, logs_client: Any) -> List[List[str]]:
    """Every log stream of the training job, one list of messages per stream."""
    streams: List[str] = []
    token = None
    try:
        while True:
            kwargs: dict = {"logGroupName": LOG_GROUP, "logStreamNamePrefix": job_name + "/"}
            if token:
                kwargs["nextToken"] = token
            page = logs_client.describe_log_streams(**kwargs)
            streams += [s["logStreamName"] for s in page.get("logStreams", [])]
            token = page.get("nextToken")
            if not token:
                break
        out = []
        for stream in sorted(streams):
            messages: List[str] = []
            token = None
            while True:
                kwargs = {"logGroupName": LOG_GROUP, "logStreamName": stream, "startFromHead": True}
                if token:
                    kwargs["nextToken"] = token
                page = logs_client.get_log_events(**kwargs)
                messages += [e.get("message", "") for e in page.get("events", [])]
                following = page.get("nextForwardToken")
                if not following or following == token:
                    break
                token = following
            out.append(messages)
    except Exception as exc:  # noqa: BLE001 - any SDK failure is reported the same way
        raise InputError(
            f"could not read the CloudWatch log of {job_name}: " f"{type(exc).__name__}: {exc}"
        ) from exc
    if not streams:
        raise InputError(f"no CloudWatch log streams for {job_name} in {LOG_GROUP}")
    return out


def resolve_region(region: Optional[str] = None) -> Optional[str]:
    """``region``, else ``AWS_REGION``, else ``AWS_DEFAULT_REGION``; None leaves it to the
    SDK's configuration (botocore itself reads only ``AWS_DEFAULT_REGION``)."""
    return region or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")


def make_logs_client(region: Optional[str] = None):
    """A CloudWatch Logs client (boto3 is imported only here)."""
    os.environ.setdefault("AWS_SDK_UA_APP_ID", "AWSSkill-SageMaker")
    import boto3  # noqa: PLC0415 - optional dependency, needed only for CloudWatch

    region = resolve_region(region)
    return boto3.client("logs", region_name=region) if region else boto3.client("logs")


def _parse_from_streams(streams: Sequence[Sequence[str]]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {"records": {}, "total_training_steps": None, "trainer_config": {}}
    for messages in streams:
        parsed = parse_log_lines(messages)
        for step, rec in parsed["records"].items():
            current = merged["records"].setdefault(step, {"step": step})
            timeouts = current.get("reward_timeouts", 0) + rec.get("reward_timeouts", 0)
            current.update(rec)
            if step >= 1:
                current["reward_timeouts"] = timeouts
        if merged["total_training_steps"] is None:
            merged["total_training_steps"] = parsed["total_training_steps"]
        for key, value in parsed["trainer_config"].items():
            merged["trainer_config"].setdefault(key, value)
    return merged


def _parse_args(argv: Optional[List[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Read an RLVR or RLAIF job's per-step curves, check its health, and "
        "select the checkpoint to evaluate."
    )
    parser.add_argument(
        "--training-job-name", required=True, help="The training job whose CloudWatch log to read."
    )
    parser.add_argument(
        "--region",
        default=None,
        help="AWS region of the job (default: AWS_REGION, else "
        "AWS_DEFAULT_REGION, else the SDK's configuration).",
    )
    parser.add_argument(
        "--val-rows",
        type=int,
        default=None,
        help="Rows in the validation set; needed to select a checkpoint "
        "(default with row weights: their total).",
    )
    weights = parser.add_mutually_exclusive_group()
    weights.add_argument(
        "--val-rows-by-source",
        action="append",
        default=None,
        metavar="SOURCE=N",
        help="Validation rows of one data_source (repeatable): weights "
        "the validation curve by rows.",
    )
    weights.add_argument(
        "--val-file",
        default=None,
        help="The validation JSONL file: its data_source counts weight " "the validation curve.",
    )
    for key in OVERRIDE_KEYS:
        flag = key.replace("_", "-")
        parser.add_argument(
            f"--sent-{flag}",
            type=int,
            default=None,
            help=f"The {key} the job was submitted with (overrides=).",
        )
    parser.add_argument(
        "--init-kind",
        choices=INIT_KINDS,
        default=None,
        help="What the job trained from: the base model or a fine-tuned "
        "checkpoint (default: base).",
    )
    parser.add_argument(
        "--lora",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="Whether the job trains a LoRA adapter (default for a "
        "checkpoint init: LoRA, with a warning).",
    )
    parser.add_argument(
        "--reward-floor",
        type=float,
        default=None,
        help="The reward's lowest score, which a clipped rollout earns "
        "(default: the step's critic/rewards/min, and 0 for the "
        "selection noise).",
    )
    parser.add_argument(
        "--max-epochs",
        type=int,
        default=None,
        help="With the log's total steps, gives the reward by epoch.",
    )
    parser.add_argument("--out", default=None, help="Write the JSON report to this path.")
    args = parser.parse_args(argv)
    for name in ("val_rows", "max_epochs", "sent_save_freq", "sent_test_freq"):
        value = getattr(args, name)
        if value is not None and value < 1:
            parser.error(f"--{name.replace('_', '-')} must be a positive integer")
    if args.reward_floor is not None and not args.reward_floor < REWARD_MAX:
        parser.error(f"--reward-floor must be below {REWARD_MAX:g}")
    return args


def _read_text(path: str, what: str) -> str:
    p = Path(path)
    if not p.is_file():
        raise InputError(f"{what} not found: {path}")
    return p.read_text(encoding="utf-8", errors="replace")


def load_source(
    args: argparse.Namespace, logs_client: Any = None
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Parsed records and the source description."""
    job = args.training_job_name
    client = logs_client or make_logs_client(args.region)
    parsed = _parse_from_streams(cloudwatch_lines(job, client))
    return parsed, {"kind": "cloudwatch", "job": job, "path": LOG_GROUP}


def summary_line(report: Mapping[str, Any], out: Path) -> str:
    """The one line printed when the report goes to ``--out``."""
    raised = sorted(k for k, v in report["flags"].items() if v is True)
    timing = report["timing"]
    return (
        f"wrote {out}: total_training_steps {report['total_training_steps']}, "
        f"selected_step {report['selected_step']}, "
        f"flags true: {', '.join(raised) or 'none'}, "
        f"trainer_config {json.dumps(report['trainer_config'], sort_keys=True)}, "
        f"steady_step_seconds {timing['steady_step_seconds']}, "
        f"first_step_extra_seconds {timing['first_step_extra_seconds']}, "
        f"{len(report['warnings'])} warnings"
    )


def main(argv: Optional[List[str]] = None, logs_client: Any = None) -> int:
    args = _parse_args(argv)
    try:
        parsed, source = load_source(args, logs_client)
        report = build_report(parsed, args, source)
    except InputError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_INPUT

    text = json.dumps(report, indent=2, sort_keys=True)
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
        print(summary_line(report, out))
    else:
        print(text)
    for warning in report["warnings"]:
        print(f"warning: {warning}", file=sys.stderr)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
