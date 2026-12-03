"""Check whether a RAG candidate's Knowledge Base changed since it was evaluated (read-only).

Usage:
    from knowledge_base_freshness import check_knowledge_base_freshness

    # candidate: an entry of get_leaderboard_snapshot()["candidates"] or a get_candidate_details() result
    freshness = check_knowledge_base_freshness(candidate["dimensions"])
    # freshness["changed"] is True / False, or None when it cannot be decided;
    # recorded_last_modified_time / current_last_modified_time / sync_in_progress / errors say why.

A Bedrock Knowledge Base has no versions: its ARN stays the same when its content changes. The
evaluation records the Knowledge Base's last-modified time when the job is created, and the candidate
carries it as the RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME dimension. This script recomputes that time
now with the same rule and compares the two; any difference is a change, since the leaderboard treats
a different time as a different candidate. The rule: the latest of the Knowledge Base's updatedAt,
each data source's updatedAt, and, per data source, the completion time of its newest COMPLETE
ingestion job that added, modified or deleted at least one document. Syncs that change nothing do
not count. Content changed without an ingestion job (direct document ingestion) and a STOPPED or
FAILED sync that applied some changes do not move the time, so they are not detected. A deleted
data source is detected only when it held the latest time, which makes the current time earlier
than the recorded one.

The Knowledge Base is read in the region its ARN names.

Calls bedrock-agent GetKnowledgeBase, ListDataSources and ListIngestionJobs only; never writes.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

# Dependencies: boto3 (the PySDK has no Bedrock Knowledge Base resources).
from botocore.exceptions import BotoCoreError, ClientError

DIMENSION_KNOWLEDGE_BASE_ARN = "RAG_KNOWLEDGE_BASE_ARN"
DIMENSION_KNOWLEDGE_BASE_LAST_MODIFIED_TIME = "RAG_KNOWLEDGE_BASE_LAST_MODIFIED_TIME"
PAGE_SIZE = 100
MAX_PAGES = 10  # per list call; beyond this the time is unknown rather than guessed
SYNC_IN_PROGRESS_STATUSES = ("STARTING", "IN_PROGRESS", "STOPPING")

# A Knowledge Base ARN, optionally followed by a ":<12 hex>" revision suffix.
_KNOWLEDGE_BASE_ARN = re.compile(
    r"^arn:aws[a-z\-]*:bedrock:(?P<region>[a-z0-9-]+):[0-9]{12}:knowledge-base/"
    r"(?P<id>[0-9a-zA-Z]{10})(?::[0-9a-f]{12})?$"
)
_RFC3339 = re.compile(
    r"^(?P<seconds>\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(?P<fraction>\d{1,9}))?Z$"
)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def check_knowledge_base_freshness(
    dimensions: dict[str, str],
    *,
    client: Any = None,
) -> dict[str, Any]:
    """Compare a RAG candidate's recorded Knowledge Base last-modified time with the current one.

    Args:
        dimensions: The candidate's Dimensions as a {Key: Value} map.
        client: Optional pre-built bedrock-agent client (tests, custom sessions); by default
            one is built for the region in the Knowledge Base ARN.

    Returns:
        Dict with keys: knowledge_base_arn, knowledge_base_id, region, recorded_last_modified_time,
        current_last_modified_time, sync_in_progress, changed, errors. ``changed`` is None
        when the candidate recorded no time, a sync is running, or a read failed.
    """
    knowledge_base_arn = (dimensions or {}).get(DIMENSION_KNOWLEDGE_BASE_ARN)
    if not knowledge_base_arn:
        raise ValueError(f"the candidate has no {DIMENSION_KNOWLEDGE_BASE_ARN} dimension")
    match = _KNOWLEDGE_BASE_ARN.match(knowledge_base_arn)
    if not match:
        raise ValueError(f"not a Knowledge Base ARN: {knowledge_base_arn}")

    recorded = dimensions.get(DIMENSION_KNOWLEDGE_BASE_LAST_MODIFIED_TIME)
    out: dict[str, Any] = {
        "knowledge_base_arn": knowledge_base_arn,
        "knowledge_base_id": match.group("id"),
        "region": match.group("region"),
        "recorded_last_modified_time": recorded,
        "current_last_modified_time": None,
        "sync_in_progress": False,
        "changed": None,
        "errors": [],
    }
    if client is None:
        import boto3

        client = boto3.client("bedrock-agent", region_name=out["region"])

    try:
        current, syncing = _current_last_modified(client, out["knowledge_base_id"])
    except (ClientError, BotoCoreError, _PageLimit) as exc:
        out["errors"].append(_describe_error(exc))
        return out
    out["sync_in_progress"] = syncing
    if syncing:
        return out
    out["current_last_modified_time"] = _format(current)
    recorded_time = _parse_rfc3339(recorded) if recorded else None
    if recorded and recorded_time is None:
        out["errors"].append(
            {
                "step": "RecordedLastModifiedTime",
                "code": "InvalidTimestamp",
                "message": f"{DIMENSION_KNOWLEDGE_BASE_LAST_MODIFIED_TIME} is not RFC 3339 UTC: {recorded}",
            }
        )
        return out
    if recorded_time is not None and current is not None:
        out["changed"] = current != recorded_time
    return out


# ---------------------------------------------------------------------------
# Internals
# ---------------------------------------------------------------------------


class _PageLimit(Exception):
    """A list call returned more than MAX_PAGES pages."""

    def __init__(self, step: str):
        super().__init__(f"more than {MAX_PAGES} pages of results")
        self.step = step


def _current_last_modified(client: Any, kb_id: str) -> tuple[datetime | None, bool]:
    """(last-modified time, sync in progress) for the Knowledge Base as it is now."""
    knowledge_base = client.get_knowledge_base(knowledgeBaseId=kb_id)["knowledgeBase"]
    latest = _utc(knowledge_base.get("updatedAt"))
    for source in _list_data_sources(client, kb_id):
        latest = _later(latest, _utc(source.get("updatedAt")))
        sync, syncing = _latest_effective_sync(client, kb_id, source["dataSourceId"])
        if syncing:
            return None, True
        latest = _later(latest, sync)
    return latest, False


def _list_data_sources(client: Any, kb_id: str) -> list[dict[str, Any]]:
    sources: list[dict[str, Any]] = []
    token: str | None = None
    for _ in range(MAX_PAGES):
        kwargs: dict[str, Any] = {"knowledgeBaseId": kb_id, "maxResults": PAGE_SIZE}
        if token:
            kwargs["nextToken"] = token
        page = client.list_data_sources(**kwargs)
        sources.extend(page.get("dataSourceSummaries") or [])
        token = page.get("nextToken")
        if not token:
            return sorted(sources, key=lambda source: source["dataSourceId"])
    raise _PageLimit("ListDataSources")


def _latest_effective_sync(client: Any, kb_id: str, ds_id: str) -> tuple[datetime | None, bool]:
    """When the newest COMPLETE sync that changed documents finished, and whether a sync is running.
    Jobs are read newest first, so a running sync is seen before any older one."""
    token: str | None = None
    for _ in range(MAX_PAGES):
        kwargs: dict[str, Any] = {
            "knowledgeBaseId": kb_id,
            "dataSourceId": ds_id,
            "sortBy": {"attribute": "STARTED_AT", "order": "DESCENDING"},
            "maxResults": PAGE_SIZE,
        }
        if token:
            kwargs["nextToken"] = token
        page = client.list_ingestion_jobs(**kwargs)
        for job in page.get("ingestionJobSummaries") or []:
            if job.get("status") in SYNC_IN_PROGRESS_STATUSES:
                return None, True
            if job.get("status") == "COMPLETE" and _changed_documents(job.get("statistics")):
                finished = _utc(job.get("updatedAt")) or _utc(job.get("startedAt"))
                if finished is not None:
                    return finished, False
        token = page.get("nextToken")
        if not token:
            return None, False
    raise _PageLimit("ListIngestionJobs")


def _changed_documents(statistics: dict[str, Any] | None) -> bool:
    if not statistics:
        return False
    return (
        (statistics.get("numberOfNewDocumentsIndexed") or 0)
        + (statistics.get("numberOfModifiedDocumentsIndexed") or 0)
        + (statistics.get("numberOfDocumentsDeleted") or 0)
    ) > 0


def _utc(value: Any) -> datetime | None:
    """A timestamp as an aware UTC datetime at microsecond precision."""
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _later(latest: datetime | None, value: datetime | None) -> datetime | None:
    if value is None:
        return latest
    if latest is None or value > latest:
        return value
    return latest


def _parse_rfc3339(text: str) -> datetime | None:
    """Parse the recorded RFC 3339 UTC time. Its fraction can carry nanoseconds; it is cut to
    microseconds, the precision the current time is read at, so equal instants compare equal."""
    match = _RFC3339.match(text.strip())
    if not match:
        return None
    try:
        seconds = datetime.strptime(match.group("seconds"), "%Y-%m-%dT%H:%M:%S")
    except ValueError:
        return None
    micros = int((match.group("fraction") or "").ljust(6, "0")[:6] or 0)
    return seconds.replace(microsecond=micros, tzinfo=timezone.utc)


def _format(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.isoformat().replace("+00:00", "Z")


def _describe_error(exc: Exception) -> dict[str, str]:
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        return {
            "step": exc.operation_name,
            "code": err.get("Code", "ClientError"),
            "message": err.get("Message", str(exc)),
        }
    if isinstance(exc, _PageLimit):
        return {"step": exc.step, "code": "PageLimit", "message": str(exc)}
    return {"step": "KnowledgeBase", "code": type(exc).__name__, "message": str(exc)}
