"""Read a SageMaker Customer Model Leaderboard and prepare a chat shortlist (read-only).

Usage:
    from list_candidates import get_leaderboard_snapshot, rank_candidates, shortlist_table

    snapshot = get_leaderboard_snapshot(
        "arn:aws:sagemaker:us-west-2:123456789012:leaderboard/my-leaderboard", "us-west-2"
    )
    ranking = rank_candidates(snapshot["candidates"], sort_metric=snapshot["default_sort_metric"])
    table = shortlist_table(ranking["candidates"], snapshot["required_metrics"], sort_metric=ranking["sort_metric"])
    # ranking["direction"] is "higher_is_better" or "lower_is_better" (see metric_direction);
    # pass lower_is_better={...} to rank_candidates to override the name heuristic.
    # table["widget"] (columns, rows) goes to the host's table control; omitted_rows / omitted_columns go in prose.

    # Full result history for one candidate (drill-down)
    from list_candidates import get_candidate_details
    details = get_candidate_details(snapshot["leaderboard_arn"], ranking["candidates"][0]["candidate_id"], "us-west-2")

    # After an evaluation: did its results reach the leaderboard?
    from list_candidates import verify_candidate_ingested
    check = verify_candidate_ingested(
        snapshot["leaderboard_arn"], model_ref, dataset_arn, eval_criteria_arn, "us-west-2",
        run_tags=run.data.tags,  # the MLflow run's tags, fetched by the caller
    )

Calls GetLeaderboard, ListCandidates and GetCandidate only; never writes. Why ranking and
readiness are computed here, and what the agent does with the results, is in overview.md.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

# Dependencies: botocore and the SageMaker Python SDK package.
from botocore.exceptions import BotoCoreError, ClientError

MAX_TABLE_COLUMNS = 5
MAX_TABLE_ROWS = 10
DEFAULT_MAX_CANDIDATES = 100
PAGE_SIZE = 100  # ListCandidates MaxResults upper bound
MISSING = "\u2014"  # em dash shown for a missing metric value

HIGHER_IS_BETTER = "higher_is_better"
LOWER_IS_BETTER = "lower_is_better"
# Name heuristic for the metric direction (see metric_direction). Names are split into words
# (harm_rate -> harm, rate; HarmRate -> harm, rate); a word starting with one of these makes the
# metric lower-is-better ("toxic" covers toxic and toxicity) ...
LOWER_IS_BETTER_HINTS = (
    "rate",
    "error",
    "loss",
    "latency",
    "harm",
    "toxic",
    "cost",
    "perplexity",
    "miss",
)
# ... unless a word starts with one of these (pass_rate, success_rate, win_rate, acceptance_rate).
HIGHER_IS_BETTER_HINTS = ("pass", "success", "win", "accept")

REQUIRED_OPERATIONS = ("get_leaderboard", "list_candidates")

SERVICE_MODEL_HELP = (
    "The installed SageMaker Python SDK has no leaderboard operations, so it is too old. "
    "Upgrade it, then start a fresh Python process. No leaderboard data was read."
)


# MLflow run tags of leaderboard auto-ingestion. The evaluation service stamps candidate
# metadata under mlflow.sagemaker.leaderboard. on every evaluation run, and INGESTION_TAG_ARN,
# which opts the run in, only on a run whose job was given a leaderboard ARN. The plugin records the
# AddCandidate outcome in INGESTION_TAG_CANDIDATE_ID: the CandidateId on success and an empty
# value on failure. INGESTION_TAG_ERROR carries the failure details. Legacy runs that wrote the
# error into INGESTION_TAG_CANDIDATE_ID are still recognized.
INGESTION_TAG_ARN = "mlflow.sagemaker.leaderboard.arn"
INGESTION_TAG_CANDIDATE_ID = "mlflow.sagemaker.leaderboard.candidate_id"
INGESTION_TAG_ERROR = "mlflow.sagemaker.leaderboard.candidate_id.error_message"
# The prompt template the run was evaluated with. It is part of the candidate's identity; the
# service stores the effective value in PromptTemplateArn whether ingestion sent it as that field
# or as the PROMPT_TEMPLATE_ARN dimension, so the field is what a candidate is compared on.
INGESTION_TAG_PROMPT_TEMPLATE_ARN = "mlflow.sagemaker.leaderboard.subject.prompt_template_arn"

# Candidate Dimensions of a retrieval-augmented (RAG) evaluation. A RAG candidate has the same
# ModelRef, DatasetArn and EvalCriteriaArn as the same model evaluated without retrieval; every
# RAG_ dimension is part of the candidate's identity, so these are what set the two apart. A
# Knowledge Base has no versions, so RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME (when the KB's settings
# or synced content last changed, as of the evaluation job's creation) tells two states of one KB
# apart. RAG_PROMPT_TEMPLATE_ARN is absent when the default RAG prompt template was used.
DIMENSION_KNOWLEDGE_BASE_ARN = "RAG_KNOWLEDGE_BASE_ARN"
DIMENSION_KNOWLEDGE_BASE_LAST_MODIFIED_TIME = "RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME"
DIMENSION_NUMBER_OF_RESULTS = "RAG_NUMBER_OF_RESULTS"
DIMENSION_RAG_PROMPT_TEMPLATE_ARN = "RAG_PROMPT_TEMPLATE_ARN"
RAG_DIMENSION_PREFIX = "RAG_"
# The evaluation service stamps a RAG run's settings under these tags; ingestion sends each as the
# candidate Dimension it maps to.
INGESTION_RAG_TAGS = {
    "mlflow.sagemaker.leaderboard.subject.rag.knowledge_base_arn": DIMENSION_KNOWLEDGE_BASE_ARN,
    "mlflow.sagemaker.leaderboard.subject.rag.knowledge_base_last_modified_time": (
        DIMENSION_KNOWLEDGE_BASE_LAST_MODIFIED_TIME
    ),
    "mlflow.sagemaker.leaderboard.subject.rag.number_of_results": DIMENSION_NUMBER_OF_RESULTS,
    "mlflow.sagemaker.leaderboard.subject.rag.prompt_template_arn": DIMENSION_RAG_PROMPT_TEMPLATE_ARN,
}
DIMENSIONS_UNREADABLE_HELP = (
    "The installed SageMaker Python SDK does not report candidate Dimensions, "
    "so a candidate evaluated with a Knowledge Base cannot be told apart from the same model "
    "evaluated without one. Upgrade the SDK, then start a fresh Python process."
)
_CUSTOMER_MODEL_CONFIG_SHAPE = "LeaderboardCustomerModelConfig"
# A candidate-id tag that does not fit the service's LeaderboardCandidateId shape holds an
# error message. The shape is read from the client's service model; this copy of its pattern
# is the fallback when the model lacks the shape or the pattern does not compile, and must be kept equal to it. A one-word message that fits the shape cannot be
# told apart from an id.
_CANDIDATE_ID_SHAPE = "LeaderboardCandidateId"
_CANDIDATE_ID_FALLBACK_PATTERN = r"[a-zA-Z0-9][a-zA-Z0-9\-]{0,63}"
ADD_CANDIDATE_PERMISSION_HINT = (
    "The MLflow app role likely lacks sagemaker:AddCandidate on the leaderboard ARN; grant it, "
    "then re-run the evaluation so the plugin can ingest the results."
)
# A denial naming sagemaker:AddCandidate, matched against the lowercased error message, so
# the case the plugin or the SDK writes does not matter. The plugin's fallback text for an
# AddCandidate error with no message also reads "... when calling the AddCandidate operation".
_PERMISSION_MARKERS = ("accessdenied", "not authorized")
_ADD_CANDIDATE_PERMISSION_PATTERN = re.compile(r"\bperform:\s*sagemaker:addcandidate\b")


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def get_leaderboard_snapshot(
    leaderboard_arn: str,
    region: str,
    *,
    max_candidates: int = DEFAULT_MAX_CANDIDATES,
    client: Any = None,
) -> dict[str, Any]:
    """Read the leaderboard and all of its candidates (read-only).

    Args:
        leaderboard_arn: arn:aws:sagemaker:<region>:<account>:leaderboard/<name>
        region: AWS region of the leaderboard (the region in its ARN).
        max_candidates: Stop paginating after this many candidates (default 100).
        client: Optional pre-built SageMaker client (tests, custom sessions).

    Returns:
        Dict with keys: leaderboard_arn, leaderboard, required_metrics,
        default_sort_metric, candidates, candidate_count, truncated,
        dimensions_readable, errors. Check ``errors`` first: an empty ``candidates`` list
        together with an error is a setup problem, not an empty leaderboard.
        ``dimensions_readable`` is False when the SDK in use drops
        candidate Dimensions, so RAG candidates show no Knowledge Base settings.
    """
    if not leaderboard_arn or not region:
        raise ValueError("leaderboard_arn and region are required")
    if max_candidates < 1:
        raise ValueError("max_candidates must be >= 1")

    errors: list[dict[str, str]] = []
    result: dict[str, Any] = {
        "leaderboard_arn": leaderboard_arn,
        "leaderboard": None,
        "required_metrics": [],
        "default_sort_metric": None,
        "candidates": [],
        "candidate_count": 0,
        "truncated": False,
        "dimensions_readable": False,
        "errors": errors,
    }

    if client is None:
        try:
            from sagemaker.core.resources import Candidate, Leaderboard

            _set_sdk_attribution()
            result["dimensions_readable"] = _sdk_reports_dimensions()
            leaderboard_resource = Leaderboard.get(
                arn=leaderboard_arn,
                region=region,
            )
            required = [
                {"criterion": item.criterion_name, "metric": metric}
                for item in (leaderboard_resource.required_metrics or [])
                for metric in item.metric_names
            ]
            result["leaderboard"] = {
                "arn": leaderboard_resource.arn,
                "name": leaderboard_resource.name,
                "type": leaderboard_resource.type,
                "description": leaderboard_resource.description,
                "creation_time": _to_iso(leaderboard_resource.creation_time),
            }
            result["required_metrics"] = required
            result["default_sort_metric"] = _default_sort_metric(required)
            items: list = []
            for candidate in Candidate.get_all(
                leaderboard_arn=leaderboard_arn,
                region=region,
            ):
                if len(items) >= max_candidates:
                    result["truncated"] = True
                    break
                items.append(_candidate_resource_to_wire(candidate))
        except ImportError:
            errors.append(
                {
                    "step": "service_model",
                    "code": "OperationNotInModel",
                    "message": SERVICE_MODEL_HELP,
                }
            )
            return result
        except (ClientError, BotoCoreError, TypeError, ValueError) as exc:
            errors.append(_describe_error("ReadLeaderboard", exc))
            return result
        result["candidates"] = [_normalize_candidate(item, required, True) for item in items]
        result["candidate_count"] = len(result["candidates"])
        return result

    missing_ops = [op for op in REQUIRED_OPERATIONS if not hasattr(client, op)]
    if missing_ops:
        errors.append(
            {
                "step": "service_model",
                "code": "OperationNotInModel",
                "message": SERVICE_MODEL_HELP,
            }
        )
        return result

    result["dimensions_readable"] = _client_reports_dimensions(client)
    required_known = False
    try:
        leaderboard = client.get_leaderboard(Arn=leaderboard_arn)
        required = _flatten_required_metrics(leaderboard.get("RequiredMetrics") or [])
        result["leaderboard"] = {
            "arn": leaderboard.get("Arn", leaderboard_arn),
            "name": leaderboard.get("Name"),
            "type": leaderboard.get("Type"),
            "description": leaderboard.get("Description"),
            "creation_time": _to_iso(leaderboard.get("CreationTime")),
        }
        result["required_metrics"] = required
        result["default_sort_metric"] = _default_sort_metric(required)
        required_known = True
    except (ClientError, BotoCoreError) as exc:
        errors.append(_describe_error("GetLeaderboard", exc))

    items, truncated = _list_all_candidates(client, leaderboard_arn, max_candidates, errors)
    result["candidates"] = [
        _normalize_candidate(item, result["required_metrics"], required_known) for item in items
    ]
    result["candidate_count"] = len(result["candidates"])
    result["truncated"] = truncated
    return result


def get_candidate_details(
    leaderboard_arn: str,
    candidate_id: str,
    region: str,
    *,
    client: Any = None,
) -> dict[str, Any]:
    """Full EvaluationResults history and Dimensions for one candidate via GetCandidate (read-only)."""
    if not leaderboard_arn or not candidate_id or not region:
        raise ValueError("leaderboard_arn, candidate_id and region are required")
    out: dict[str, Any] = {
        "candidate_id": candidate_id,
        "history": [],
        "dimensions_readable": False,
        "errors": [],
    }
    if client is not None and not hasattr(client, "get_candidate"):
        out["errors"].append(
            {
                "step": "service_model",
                "code": "OperationNotInModel",
                "message": SERVICE_MODEL_HELP,
            }
        )
        return out
    try:
        if client is None:
            resp = _sdk_candidate_get(leaderboard_arn, candidate_id, region)
            readable = _sdk_reports_dimensions()
        else:
            resp = client.get_candidate(LeaderboardArn=leaderboard_arn, CandidateId=candidate_id)
            readable = _client_reports_dimensions(client)
    except ImportError:
        out["errors"].append(
            {
                "step": "service_model",
                "code": "OperationNotInModel",
                "message": SERVICE_MODEL_HELP,
            }
        )
        return out
    except (ClientError, BotoCoreError, TypeError, ValueError) as exc:
        out["errors"].append(_describe_error("GetCandidate", exc))
        return out

    out.update(_candidate_from_response(resp))
    out["dimensions_readable"] = readable
    return out


def _candidate_id_pattern(client) -> re.Pattern:
    """The LeaderboardCandidateId shape's pattern from the client's service model, so a
    change to the id shape is picked up with the model; the pinned copy is the fallback."""
    try:
        pattern = client.meta.service_model.shape_for(_CANDIDATE_ID_SHAPE).metadata.get("pattern")
        return re.compile(pattern or _CANDIDATE_ID_FALLBACK_PATTERN)
    except Exception:  # noqa: BLE001 -- no shape in the model, or a pattern Python cannot compile
        return re.compile(_CANDIDATE_ID_FALLBACK_PATTERN)


def verify_candidate_ingested(
    leaderboard_arn: str,
    model_ref: str,
    dataset_arn: str,
    eval_criteria_arn: str,
    region: str,
    run_tags: dict[str, str] | None = None,
    *,
    client: Any = None,
) -> dict[str, Any]:
    """Check whether one evaluation run reached the leaderboard (read-only).

    The run's ``mlflow.sagemaker.leaderboard.candidate_id`` tag is authoritative:
    it holds the service-issued CandidateId after successful auto-ingestion, or the
    ingestion error text after a failed attempt. A valid id is verified with
    ``GetCandidate`` and its stored model, dataset, and criteria are checked against
    the evaluation. This run-first order prevents an older candidate for the same
    inputs from being mistaken for this run's successful ingestion.

    The explicit error tag, an empty candidate-id tag, or a legacy error-valued
    candidate-id tag reports ``ingestion_failed`` without a leaderboard read. A
    bound run whose candidate-id tag is absent reports ``pending``; a run with no
    leaderboard binding reports ``not_tagged``.

    A run evaluated with a Knowledge Base carries its RAG settings in run tags
    (INGESTION_RAG_TAGS). The candidate matches only when its RAG_ Dimensions equal
    those settings, so a RAG run is never confirmed by its non-RAG baseline candidate
    or the reverse. ``dataset_arn`` may be empty: a candidate need not name a dataset.

    Returns ``present`` (True / False / None when presence could not be established),
    the tagged ``candidate_id``, candidate details when present, ``results_count``,
    ``status`` (ingested | ingestion_failed | pending | id_mismatch | not_tagged |
    unknown | leaderboard_not_found | error), ``diagnosis``, ``hint`` and ``errors``.
    """
    if not all((leaderboard_arn, model_ref, eval_criteria_arn, region)):
        raise ValueError("leaderboard_arn, model_ref, eval_criteria_arn and region are required")

    tags = {str(k): ("" if v is None else str(v)) for k, v in (run_tags or {}).items()}
    expected_rag = _run_rag_dimensions(tags)
    candidate_id_tag_present = INGESTION_TAG_CANDIDATE_ID in tags
    error_message = tags.get(INGESTION_TAG_ERROR, "").strip()
    tagged_id = tags.get(INGESTION_TAG_CANDIDATE_ID, "").strip()
    if tagged_id and not _candidate_id_pattern(client).fullmatch(tagged_id):
        error_message = error_message or tagged_id
        tagged_id = ""
    tagged_leaderboard = tags.get(INGESTION_TAG_ARN, "").strip()

    out: dict[str, Any] = {
        "present": False,
        "candidate_id": tagged_id or None,
        "candidate": None,
        "results_count": 0,
        "status": None,
        "diagnosis": None,
        "hint": None,
        "errors": [],
    }
    if run_tags is None:
        out["status"] = "unknown"
        out["diagnosis"] = (
            "Pass all of the evaluation run's MLflow tags to check ingestion: "
            f"{INGESTION_TAG_ARN} opts the run in, {INGESTION_TAG_CANDIDATE_ID} "
            f"holds the CandidateId on success or is empty on failure, and "
            f"{INGESTION_TAG_ERROR} carries failure details when available."
        )
        return out
    if error_message:
        out["status"] = "ingestion_failed"
        out["diagnosis"] = f"Auto-ingestion failed: {error_message}"
        lowered = error_message.lower()
        if _ADD_CANDIDATE_PERMISSION_PATTERN.search(lowered) and any(
            marker in lowered for marker in _PERMISSION_MARKERS
        ):
            out["hint"] = ADD_CANDIDATE_PERMISSION_HINT
        return out
    if candidate_id_tag_present and not tagged_id:
        out["status"] = "ingestion_failed"
        out["diagnosis"] = f"Auto-ingestion failed: {INGESTION_TAG_CANDIDATE_ID} is empty."
        return out
    if not tagged_id:
        if tagged_leaderboard:
            out["status"] = "pending"
            target = (
                ""
                if tagged_leaderboard == leaderboard_arn
                else f" into {tagged_leaderboard}, not this leaderboard,"
            )
            out["diagnosis"] = (
                f"The run is tagged for leaderboard ingestion{target} but carries no outcome yet; "
                "ingestion may still be running, or it recorded nothing. Retry in a moment."
            )
        else:
            out["status"] = "not_tagged"
            out["diagnosis"] = (
                f"The evaluation run was not tagged for leaderboard ingestion "
                f"(no {INGESTION_TAG_ARN} tag), so nothing was added; the results "
                "exist only in MLflow."
            )
        return out

    expected_id = tagged_id
    if client is not None and not hasattr(client, "get_candidate"):
        out["present"] = None
        out["status"] = "error"
        out["errors"].append(
            {
                "step": "service_model",
                "code": "OperationNotInModel",
                "message": SERVICE_MODEL_HELP,
            }
        )
        out["diagnosis"] = (
            "Cannot check the leaderboard: the installed SageMaker Python SDK has no "
            "GetCandidate operation, so it is too old."
        )
        return out

    try:
        if client is None:
            resp = _sdk_candidate_get(leaderboard_arn, expected_id, region)
            readable = _sdk_reports_dimensions()
        else:
            resp = client.get_candidate(LeaderboardArn=leaderboard_arn, CandidateId=expected_id)
            readable = _client_reports_dimensions(client)
    except ImportError:
        out["present"] = None
        out["status"] = "error"
        out["errors"].append(
            {
                "step": "service_model",
                "code": "OperationNotInModel",
                "message": SERVICE_MODEL_HELP,
            }
        )
        out["diagnosis"] = (
            "Cannot check the leaderboard: the sagemaker-core leaderboard resources are unavailable."
        )
        return out
    except ClientError as exc:
        err = _describe_error("GetCandidate", exc)
        if err["code"] not in ("ResourceNotFound", "ResourceNotFoundException"):
            out["present"] = None
            out["status"] = "error"
            out["errors"].append(err)
            out["diagnosis"] = (
                f"GetCandidate failed ({err['code']}): {err['message']}. " "Presence unknown."
            )
            return out
        if _names_missing_leaderboard(err["message"], expected_id):
            out["present"] = None
            out["status"] = "leaderboard_not_found"
            out["errors"].append(err)
            out["diagnosis"] = (
                f"The leaderboard itself was not found ({leaderboard_arn}); "
                "check the ARN and region."
            )
            return out
        out["status"] = "pending"
        out["diagnosis"] = (
            f"The plugin recorded candidate {expected_id}, but GetCandidate did not find it; "
            "this may be read-after-write lag. Retry in a moment."
        )
        return out
    except (BotoCoreError, TypeError, ValueError) as exc:
        out["present"] = None
        out["status"] = "error"
        out["errors"].append(_describe_error("GetCandidate", exc))
        out["diagnosis"] = "GetCandidate could not be completed; presence unknown."
        return out
    else:
        details = _candidate_from_response(resp)
        if expected_rag and not readable:
            out["present"] = None
            out["status"] = "error"
            out["errors"].append(
                {
                    "step": "service_model",
                    "code": "DimensionsNotInModel",
                    "message": DIMENSIONS_UNREADABLE_HELP,
                }
            )
            out["diagnosis"] = (
                f"The run was evaluated with a Knowledge Base, but candidate {expected_id}'s "
                "Dimensions cannot be read, so it cannot be told apart from the same model "
                "evaluated without one; presence unknown."
            )
            return out
        candidate_rag = {
            key: value
            for key, value in details["dimensions"].items()
            if key.startswith(RAG_DIMENSION_PREFIX)
        }
        # The run's candidate-id tag chooses the resource. Confirm that the
        # stored candidate belongs to this evaluation before reporting success.
        if (
            details["model_ref"] == model_ref
            and (details["dataset_arn"] or None) == (dataset_arn or None)
            and details["eval_criteria_arn"] == eval_criteria_arn
            and (details["prompt_template_arn"] or None)
            == (tags.get(INGESTION_TAG_PROMPT_TEMPLATE_ARN, "").strip() or None)
            and candidate_rag == expected_rag
        ):
            out["present"] = True
            out["candidate"] = details
            out["results_count"] = len(details["history"])
            out["status"] = "ingested"
            name = details.get("display_name") or expected_id
            out["diagnosis"] = (
                f"Candidate {name} ({expected_id}) is on the leaderboard with "
                f"{out['results_count']} evaluation result(s)."
            )
            return out
        out["status"] = "id_mismatch"
        out["diagnosis"] = (
            f"The run's candidate-id tag holds {expected_id}, but that candidate's model, "
            "dataset, evaluation criteria, prompt template, or Knowledge Base settings do not match "
            "this evaluation."
        )
        return out


def metric_direction(
    metric: dict[str, str] | None, lower_is_better: set[str] | None = None
) -> tuple[str | None, str | None]:
    """Direction to rank ``metric`` by, and where that decision came from.

    Returns ``(direction, source)``: ``direction`` is ``"higher_is_better"`` or
    ``"lower_is_better"`` (``None`` without a metric); ``source`` is ``"explicit"`` when
    ``lower_is_better`` was given, otherwise ``"heuristic"``.

    ``lower_is_better`` names the lower-is-better metrics by metric name, criterion name
    or ``criterion.metric`` key (case-insensitive). Any set -- even an empty one, meaning
    every metric is higher-is-better -- replaces the heuristic. The heuristic splits the
    metric and criterion names into words (on ``_``, ``-``, ``.``, spaces and camelCase)
    and treats a word starting with one of LOWER_IS_BETTER_HINTS as lower-is-better,
    unless a word starts with one of HIGHER_IS_BETTER_HINTS; everything else is
    higher-is-better. The API carries no direction, so the agent must state the one used
    and offer to flip it.
    """
    if not metric:
        return None, None
    names = (metric.get("metric") or "", metric.get("criterion") or "", _metric_key(metric))
    if lower_is_better is not None:
        wanted = {str(name).lower() for name in lower_is_better}
        lower = any(name.lower() in wanted for name in names if name)
        return (LOWER_IS_BETTER if lower else HIGHER_IS_BETTER), "explicit"
    words = _name_words(names[0], names[1])
    if any(word.startswith(hint) for word in words for hint in HIGHER_IS_BETTER_HINTS):
        return HIGHER_IS_BETTER, "heuristic"
    if any(word.startswith(hint) for word in words for hint in LOWER_IS_BETTER_HINTS):
        return LOWER_IS_BETTER, "heuristic"
    return HIGHER_IS_BETTER, "heuristic"


def rank_candidates(
    candidates: list[dict[str, Any]],
    sort_metric: dict[str, str] | None = None,
    *,
    lower_is_better: set[str] | None = None,
) -> dict[str, Any]:
    """Rank candidates deterministically and report the metric direction used.

    Order: required metrics met first (True, then unknown, then False); then the sort
    metric in its direction (candidates lacking it come after those that have it);
    then CandidateId. The direction comes from ``metric_direction`` -- pass
    ``lower_is_better`` to override its name heuristic.

    Returns ``{"candidates", "sort_metric", "direction", "direction_source"}`` where
    ``candidates`` are new dicts with a 1-based ``rank``; the input is not modified.
    """
    direction, source = metric_direction(sort_metric, lower_is_better)
    descending = direction != LOWER_IS_BETTER
    readiness_order = {True: 0, None: 1, False: 2}

    def key(c: dict[str, Any]) -> tuple:
        value = _metric_value(c, sort_metric) if sort_metric else None
        # A NaN metric value breaks sorted()'s total order (every NaN comparison is False), so rank it as missing.
        if isinstance(value, float) and value != value:
            value = None
        has_value = 0 if value is not None else 1
        if value is None:
            value_key = 0.0
        else:
            value_key = -value if descending else value
        return (
            readiness_order.get(c.get("required_metrics_met"), 1),
            has_value,
            value_key,
            c.get("candidate_id") or "",
        )

    ranked = []
    for position, cand in enumerate(sorted(candidates, key=key), start=1):
        entry = dict(cand)
        entry["rank"] = position
        ranked.append(entry)
    return {
        "candidates": ranked,
        "sort_metric": dict(sort_metric) if sort_metric else None,
        "direction": direction,
        "direction_source": source,
    }


def shortlist_table(
    ranked: list[dict[str, Any]],
    required_metrics: list[dict[str, str]],
    *,
    sort_metric: dict[str, str] | None = None,
    max_rows: int = MAX_TABLE_ROWS,
    max_columns: int = MAX_TABLE_COLUMNS,
) -> dict[str, Any]:
    """Build the chat-table descriptor: at most 5 columns and 10 rows (host-enforced caps).

    ``widget`` holds exactly what the host's ``table`` control accepts -- ``columns``
    (``[{key, label}]``) and ``rows`` (string cells; a missing value is an em dash) -- and
    nothing else, because the host rejects unknown props. Columns: Candidate,
    Required metrics met, then up to three metric columns (the sort metric first, then the
    remaining required metrics in leaderboard order). A candidate evaluated with a
    Knowledge Base is named with its labels plus RAG, e.g. ``llama-3-1-8b-ft (SFT + RAG)``,
    so it does not read the same as the model without retrieval. Whatever does not fit is reported
    beside the widget in ``omitted_rows`` / ``omitted_columns`` for the agent's prose.
    """
    if max_columns > MAX_TABLE_COLUMNS or max_rows > MAX_TABLE_ROWS:
        raise ValueError(
            f"chat tables are capped at {MAX_TABLE_COLUMNS} columns x {MAX_TABLE_ROWS} rows"
        )

    metric_order: list[dict[str, str]] = []
    if sort_metric:
        metric_order.append(sort_metric)
    for req in required_metrics:
        if req not in metric_order:
            metric_order.append(req)

    fixed_columns = [
        {"key": "candidate", "label": "Candidate"},
        {"key": "required_metrics_met", "label": "Required metrics met"},
    ]
    metric_slots = max(0, max_columns - len(fixed_columns))
    shown_metrics = metric_order[:metric_slots]
    omitted_metrics = [_metric_key(m) for m in metric_order[metric_slots:]]

    columns = fixed_columns + [
        {"key": _metric_key(m), "label": _metric_key(m)} for m in shown_metrics
    ]

    rows = []
    for cand in ranked[:max_rows]:
        row: dict[str, str] = {
            "candidate": _candidate_cell(cand),
            "required_metrics_met": _ready_label(cand.get("required_metrics_met")),
        }
        for metric in shown_metrics:
            row[_metric_key(metric)] = _format_cell(_metric_value(cand, metric))
        rows.append(row)

    return {
        "widget": {"columns": columns, "rows": rows},
        "omitted_rows": max(0, len(ranked) - len(rows)),
        "omitted_columns": omitted_metrics,
    }


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


def _set_sdk_attribution() -> None:
    """Attribute PySDK leaderboard calls to the SageMaker agent plugin."""
    from sagemaker.core import Attribution, set_attribution

    set_attribution(Attribution.SAGEMAKER_AGENT_PLUGIN)


def _sdk_reports_dimensions() -> bool:
    """Whether the installed SageMaker Python SDK carries candidate Dimensions. An SDK built before
    they existed drops them while deserializing, so every candidate reads as having none."""
    try:
        from sagemaker.core.shapes.shapes import LeaderboardCustomerModelConfig
    except ImportError:
        return False
    return "dimensions" in getattr(LeaderboardCustomerModelConfig, "model_fields", {})


def _client_reports_dimensions(client: Any) -> bool:
    """Whether the client's service model has the Dimensions member; botocore drops members
    its model does not define."""
    try:
        shape = client.meta.service_model.shape_for(_CUSTOMER_MODEL_CONFIG_SHAPE)
        return "Dimensions" in shape.members
    except Exception:  # noqa: BLE001 -- no such shape, or not a botocore client
        return False


def _dimensions(config: dict[str, Any]) -> dict[str, str]:
    """A candidate's Dimensions as a {Key: Value} map (each key appears at most once)."""
    return {
        str(item["Key"]): str(item["Value"])
        for item in config.get("Dimensions") or []
        if item.get("Key") and item.get("Value") is not None
    }


def _run_rag_dimensions(tags: dict[str, str]) -> dict[str, str]:
    """The RAG_ Dimensions a run's tags say its candidate carries; empty for a non-RAG run."""
    return {
        dimension: tags[tag].strip()
        for tag, dimension in INGESTION_RAG_TAGS.items()
        if tags.get(tag, "").strip()
    }


def _candidate_cell(cand: dict[str, Any]) -> str:
    """Shortlist name: the display name, plus the labels and RAG for a Knowledge Base candidate."""
    name = str(cand.get("display_name") or cand.get("candidate_id") or "")
    if DIMENSION_KNOWLEDGE_BASE_ARN not in (cand.get("dimensions") or {}):
        return name
    labels = cand.get("labels") or {}
    usual = labels.get("customizationTechnique") or (
        "Baseline" if labels.get("CandidateType") == "Baseline" else ""
    )
    return f"{name} ({usual} + RAG)" if usual else f"{name} (RAG)"


def _resource_result_to_wire(result: Any) -> dict[str, Any]:
    wire = {
        "CriterionName": getattr(result, "criterion_name", None),
        "Metrics": dict(getattr(result, "metrics", None) or {}),
        "RecordedAt": getattr(result, "recorded_at", None),
    }
    for attribute, member in (
        ("producer", "Producer"),
        ("source_id", "SourceId"),
        ("source_url", "SourceUrl"),
        ("references", "References"),
        ("ingested_at", "IngestedAt"),
    ):
        value = getattr(result, attribute, None)
        if isinstance(value, dict):
            value = dict(value)
        if value is not None:
            wire[member] = value
    return wire


def _candidate_resource_to_wire(candidate: Any) -> dict[str, Any]:
    config = getattr(candidate, "candidate_config", None)
    customer = getattr(config, "customer_model_config", None)
    customer_wire = {
        "ModelRef": getattr(customer, "model_ref", None),
        "DatasetArn": getattr(customer, "dataset_arn", None),
        "EvalCriteriaArn": getattr(customer, "eval_criteria_arn", None),
    }
    prompt_template_arn = getattr(customer, "prompt_template_arn", None)
    if isinstance(prompt_template_arn, str):
        customer_wire["PromptTemplateArn"] = prompt_template_arn
    dimensions = getattr(customer, "dimensions", None)
    if isinstance(dimensions, list):
        customer_wire["Dimensions"] = [
            {"Key": getattr(item, "key", None), "Value": getattr(item, "value", None)}
            for item in dimensions
        ]
    labels = getattr(candidate, "labels", None)
    return {
        "CandidateId": getattr(candidate, "candidate_id", None),
        "LeaderboardArn": getattr(candidate, "leaderboard_arn", None),
        "DisplayName": getattr(candidate, "display_name", None),
        "Labels": dict(labels) if isinstance(labels, dict) else {},
        "CandidateConfig": {"CustomerModelConfig": customer_wire},
        "EvaluationResults": [
            _resource_result_to_wire(result)
            for result in (getattr(candidate, "evaluation_results", None) or [])
        ],
        "CreationTime": getattr(candidate, "creation_time", None),
        "LastModifiedTime": getattr(candidate, "last_modified_time", None),
    }


def _sdk_candidate_get(
    leaderboard_arn: str,
    candidate_id: str,
    region: str,
) -> dict[str, Any]:
    from sagemaker.core.resources import Candidate

    _set_sdk_attribution()
    candidate = Candidate.get(
        leaderboard_arn=leaderboard_arn,
        candidate_id=candidate_id,
        region=region,
    )
    return _candidate_resource_to_wire(candidate)


def _list_all_candidates(
    client: Any, leaderboard_arn: str, max_candidates: int, errors: list[dict[str, str]]
) -> tuple[list[dict[str, Any]], bool]:
    """Paginate ListCandidates without server-side sorting. Sequential: the API's request rate limit is low."""
    items: list[dict[str, Any]] = []
    token: str | None = None
    truncated = False
    # A page may carry fewer items than asked for, so allow slack beyond the minimum page count.
    # The cap stops a response that keeps returning a NextToken with no items from looping forever.
    max_pages = 10 * -(-max_candidates // PAGE_SIZE) + 10
    for _ in range(max_pages):
        kwargs: dict[str, Any] = {
            "LeaderboardArn": leaderboard_arn,
            "MaxResults": max(1, min(PAGE_SIZE, max_candidates - len(items))),
        }
        if token:
            kwargs["NextToken"] = token
        try:
            page = client.list_candidates(**kwargs)
        except (ClientError, BotoCoreError) as exc:
            errors.append(_describe_error("ListCandidates", exc))
            break
        items.extend(page.get("Items") or [])
        token = page.get("NextToken")
        if not token:
            break
        if len(items) >= max_candidates:
            truncated = True
            break
    else:
        truncated = True
    return items, truncated


def _normalize_candidate(
    item: dict[str, Any], required_metrics: list[dict[str, str]], required_known: bool
) -> dict[str, Any]:
    config = (item.get("CandidateConfig") or {}).get("CustomerModelConfig") or {}

    latest: dict[str, dict[str, dict[str, Any]]] = {}
    for res in item.get("EvaluationResults") or []:
        criterion = res.get("CriterionName")
        if not criterion:
            continue
        recorded = _to_epoch(res.get("RecordedAt"))
        for metric, value in (res.get("Metrics") or {}).items():
            current = latest.setdefault(criterion, {}).get(metric)
            if current is None or (recorded or 0.0) >= (current["recorded_at"] or 0.0):
                latest[criterion][metric] = {"value": value, "recorded_at": recorded}

    latest_metrics = {
        c: {m: v["value"] for m, v in metrics.items()} for c, metrics in latest.items()
    }
    latest_recorded_at = {
        c: {m: _epoch_to_iso(v["recorded_at"]) for m, v in metrics.items()}
        for c, metrics in latest.items()
    }

    missing = [
        _metric_key(req)
        for req in required_metrics
        if req["metric"] not in latest_metrics.get(req["criterion"], {})
    ]
    if not required_known or not required_metrics:
        required_metrics_met: bool | None = None  # readiness undefined without RequiredMetrics
    else:
        required_metrics_met = not missing

    return {
        "candidate_id": item.get("CandidateId"),
        "display_name": item.get("DisplayName"),
        "labels": dict(item.get("Labels") or {}),
        "model_ref": config.get("ModelRef"),
        "dataset_arn": config.get("DatasetArn"),
        "eval_criteria_arn": config.get("EvalCriteriaArn"),
        "dimensions": _dimensions(config),
        "latest_metrics": latest_metrics,
        "latest_recorded_at": latest_recorded_at,
        "missing_required": missing,
        "required_metrics_met": required_metrics_met,
        "result_count": len(item.get("EvaluationResults") or []),
    }


def _candidate_from_response(resp: dict[str, Any]) -> dict[str, Any]:
    """Normalize a GetCandidate response: config fields, timestamps, and the full
    EvaluationResults history sorted by (recorded_at, criterion)."""
    config = (resp.get("CandidateConfig") or {}).get("CustomerModelConfig") or {}
    history = []
    for res in resp.get("EvaluationResults") or []:
        history.append(
            {
                "criterion": res.get("CriterionName"),
                "metrics": dict(res.get("Metrics") or {}),
                "producer": res.get("Producer"),
                "source_id": res.get("SourceId"),
                "source_url": res.get("SourceUrl"),
                "references": dict(res.get("References") or {}),
                "recorded_at": _to_iso(res.get("RecordedAt")),
                "ingested_at": _to_iso(res.get("IngestedAt")),
            }
        )
    history.sort(key=lambda h: (h["recorded_at"] or "", h["criterion"] or ""))
    return {
        "display_name": resp.get("DisplayName"),
        "labels": resp.get("Labels") or {},
        "model_ref": config.get("ModelRef"),
        "dataset_arn": config.get("DatasetArn"),
        "eval_criteria_arn": config.get("EvalCriteriaArn"),
        "prompt_template_arn": config.get("PromptTemplateArn"),
        "dimensions": _dimensions(config),
        "creation_time": _to_iso(resp.get("CreationTime")),
        "last_modified_time": _to_iso(resp.get("LastModifiedTime")),
        "history": history,
    }


def _flatten_required_metrics(required: list[dict[str, Any]]) -> list[dict[str, str]]:
    flat: list[dict[str, str]] = []
    for entry in required:
        criterion = entry.get("CriterionName")
        for metric in entry.get("MetricNames") or []:
            if criterion and metric:
                flat.append({"criterion": criterion, "metric": metric})
    return flat


def _default_sort_metric(required: list[dict[str, str]]) -> dict[str, str] | None:
    """Default sort: accuracy when the leaderboard requires an accuracy metric, otherwise
    the first required metric. The agent must still name the metric and let the user
    pick another one."""
    if not required:
        return None
    for metric in required:
        if "accuracy" in metric["metric"].lower() or "accuracy" in metric["criterion"].lower():
            return metric
    return required[0]


def _metric_key(metric: dict[str, str]) -> str:
    return f"{metric['criterion']}.{metric['metric']}"


def _metric_value(candidate: dict[str, Any], metric: dict[str, str] | None) -> float | None:
    if not metric:
        return None
    return (
        (candidate.get("latest_metrics") or {}).get(metric["criterion"], {}).get(metric["metric"])
    )


_CAMEL_BOUNDARY = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_WORD_SEPARATORS = re.compile(r"[^0-9A-Za-z]+")


def _name_words(*names: str) -> list[str]:
    """Lower-cased words of metric/criterion names: harm_rate, HarmRate, harm-rate -> harm, rate."""
    words: list[str] = []
    for name in names:
        for word in _WORD_SEPARATORS.split(_CAMEL_BOUNDARY.sub(" ", name or "")):
            if word:
                words.append(word.lower())
    return words


def _ready_label(value: bool | None) -> str:
    if value is True:
        return "yes"
    if value is False:
        return "no"
    return "n/a"


def _format_cell(value: Any) -> str:
    """String cell for the chat table: three significant digits, no exponent for |x| >= 1."""
    if value is None:
        return MISSING
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        text = f"{value:.3g}"
        if "e" in text and abs(value) >= 1:
            text = f"{value:.0f}"
        return text
    return str(value)


def _describe_error(step: str, exc: Exception) -> dict[str, str]:
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        return {
            "step": step,
            "code": err.get("Code", "ClientError"),
            "message": err.get("Message", str(exc)),
        }
    return {"step": step, "code": type(exc).__name__, "message": str(exc)}


_ARN_RE = re.compile(r"arn:aws[a-z\-]*:[^\s'\"]*")


def _names_missing_leaderboard(message: str, expected_id: str) -> bool:
    """Tell a ResourceNotFound for the leaderboard itself from one for the candidate.

    A leaderboard ARN carries the path segment ``leaderboard/`` and a candidate-not-found message
    often echoes that ARN, so the bare substring is not enough. The leaderboard is the missing
    resource only when the message, with ARNs removed, still names the leaderboard as a word, and
    neither names the candidate we asked for nor talks about a candidate at all.
    """
    text = message.lower()
    if expected_id and expected_id.lower() in text:
        return False
    stripped = _ARN_RE.sub(" ", text)
    if "candidate" in stripped:
        return False
    return re.search(r"\bleaderboard\b", stripped) is not None


def _to_epoch(value: Any) -> float | None:
    """Accept datetime, epoch number, or ISO-8601 string (what the CLI prints)."""
    if value is None:
        return None
    if isinstance(value, datetime):
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.timestamp()
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        try:
            parsed = datetime.fromisoformat(text)
        except ValueError:
            return None
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.timestamp()
    return None


def _epoch_to_iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc).isoformat()


def _to_iso(value: Any) -> str | None:
    return _epoch_to_iso(_to_epoch(value))
