#!/usr/bin/env python3
"""Single source of the Bedrock model-access section's vocabulary and founder-facing copy.

report-ai.py (the assessment's own report) and the plugin-level integration-validation.py (the
combined infrastructure + AI report written by a host skill) both render a "Bedrock model access"
section. They render different HTML wrappers to fit their own report frameworks, but they MUST
agree on the status vocabulary and the founder-facing wording. This module is that agreement, so
there is one place to read and one place to change it.

PROPOSED founder-facing copy (PR 3 and PR 5 of #933). This wording is a proposal pending the
Startups-team / brand sign-off noted in those PRs; it has not been approved as final. The whole
report is already a "draft for review", and this section inherits that framing.
"""
from __future__ import annotations

import hashlib
import html
import json
from pathlib import Path
from typing import Any

# One label per access-check status, in access-check.py's SEVERITY order. The key set must stay in
# lockstep with that SEVERITY tuple (test_the_status_labels_cover_exactly_the_check_statuses guards
# it): a status with no label here renders the raw token to the founder.
ACCESS_STATUS_LABELS = {
    "enabled": "Reachable now",
    "requested_pending": "Access requested — pending",
    "not_available_in_region": "Not served in this Region",
    "model_not_found": "Not found in this Region",
    "needs_explicit_enable": "Enable in the Bedrock Model catalog",
    "needs_first_use_form": "Enable and submit the use-case form",
    "needs_mantle": "Verify on the bedrock-mantle endpoint",
    "needs_account_access": "Request account access from AWS",
    "unknown": "Not verified",
}

# The go-live gate itself, shown when the Access check has not left a readable access-readiness.json.
# It never implies any model is reachable.
GATE_BODY = (
    "<p>Model access has not been verified for this run. A model can be designed and priced "
    "and still be unreachable until it is enabled on your account — access is approved "
    "separately from quota, and neither implies the other. Before you move any traffic, run "
    "the bedrock-migration-assessment Access check for every recommended model and confirm "
    "each one is reachable. Until then, treat model access as unconfirmed.</p>"
)

SECTION_HEADING = "Bedrock model access"


def _e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def status_label(status: Any) -> str:
    """The founder-facing label for a status, falling back to the raw status for an unknown one."""
    return ACCESS_STATUS_LABELS.get(status, status if isinstance(status, str) else "")


def intro(region: Any, top_label: str) -> str:
    """The lead paragraph for the populated (access-was-read) section."""
    where = f" for {_e(region)}" if region else ""
    return (f"<p>Checked against the access you captured{where}. "
            f"Overall: {_e(top_label)}. Only a Reachable-now status means a model can be called today; for anything "
            "else, complete the step shown before you move traffic. The calling role still needs its own permission "
            "to invoke each model on the endpoint it uses (<code>bedrock:InvokeModel</code>, or "
            "<code>bedrock-mantle:CreateInference</code> for a Mantle target) — this check reads account-level "
            "access, not IAM. This reflects the access at capture time, so re-check close to cutover.</p>")


def readiness(access: Any) -> dict | None:
    """True shape of a usable access-readiness.json payload, or None. Shared by every reader so
    'what counts as a readable access result' is defined once: a JSON object the Access check wrote
    (`check` == "access", `ok` is True) with a list of target rows."""
    if not isinstance(access, dict) or access.get("check") != "access" or access.get("ok") is not True:
        return None
    if not isinstance(access.get("targets"), list):
        return None
    return access


def load(path: Path) -> tuple[dict | None, str | None]:
    """Read access-readiness.json at `path`. Returns (payload, sha256) when it is a usable access
    result, else (None, None). Never raises: an absent, unreadable, or wrong-shaped file is simply
    'access was not read', which renders the gate."""
    try:
        raw = path.read_bytes()
        data = json.loads(raw.decode("utf-8"))
    except (OSError, ValueError):
        return None, None
    return (readiness(data), hashlib.sha256(raw).hexdigest()) if readiness(data) is not None else (None, None)


def target_rows(access: dict) -> list[dict]:
    """The target rows, each a dict, from a payload `readiness()` already accepted."""
    return [t for t in access.get("targets", []) if isinstance(t, dict)]


def _design_is_current(readiness_path: Path, access: dict) -> bool:
    """A readiness payload is for the CURRENT design only when its recorded design_sha256 is the
    SHA-256 of the sibling aws-design-ai.json. This is the same guard readiness._access_readiness
    applies to the assessment's own run directory, kept here so every renderer and the validator
    share it: a result the Access check left for an EARLIER design — a refresh that failed after a
    design change leaves `--out` untouched (availability_unreadable, availability_invalid, …) — or a
    `--map` result (null design_sha256) is stale, and must render the gate rather than the earlier
    design's models as reachable while the current models are missing."""
    design_sha = access.get("design_sha256")
    if not isinstance(design_sha, str):
        return False
    try:
        current = hashlib.sha256((readiness_path.parent / "aws-design-ai.json").read_bytes()).hexdigest()
    except OSError:
        return False
    return design_sha == current


def section_state(path: Path) -> tuple[str, dict | None, str | None]:
    """Decide, once, whether the model-access section at `path` renders a populated table or the
    go-live gate. Returns ("table", payload, sha256) when the Access check left a usable result
    with at least one target row FOR THE CURRENT design, else ("gate", None, None) — an absent,
    unreadable, wrong-shaped, target-less, or stale-design file is the gate. The renderers
    (integration-validation.py, report-ai.py) and the gate (validate-migration-report.py) all call
    this so they never disagree on which state a run is in."""
    data, digest = load(path)
    if data is not None and target_rows(data) and _design_is_current(path, data):
        return "table", data, digest
    return "gate", None, None
