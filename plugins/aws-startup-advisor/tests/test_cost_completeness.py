"""Guard: cost completeness is tracked separately from window completeness.

PR #425 Cursor review findings 4 and 5 (reproduced in
.agents/tasks/pr425-cursor-fixes/reproductions.md; design in plan.md Cluster C):

Finding 4 — a full-window usage success does not imply the dollar figure is
known. `metadata.partial_window` only tracks whether the USAGE window itself
is short; it says nothing about whether `cost_report` (the dollar-side call)
succeeded. Before this fix, a `cost_report` failure alongside a fully
successful `usage_report/messages` call produced `partial_window: false` with
no signal that the cost figure is actually missing/stale — downstream readers
had no way to tell "usage known, cost unknown" from "usage and cost both
known". The fix adds `metadata.cost_status` (`complete | partial_window |
cost_unavailable`) to the Anthropic usage-profile schema in both
`discover-anthropic-api.md` copies, threads it through both clouds'
`estimate-ai.md` (token volume still counts toward Part 2; the dollar figure
is excluded from Part 1), `llm-to-bedrock/SKILL.md` Step 1.5's
`usage-baseline.json` schema and SUM step, and
`agents/llm2bedrock-report-generator.md` §6.3's presentation rule.

Finding 5 — OpenRouter BYOK-routed spend can double-count against the same
traffic's direct-provider usage profile. The fix adds
`metadata.cost_provenance` to the OpenRouter usage-profile schema. Originally
this was documented as always `"unknown"` (true per-row BYOK detection was
not feasible from the `/activity` response shape alone). A later revision
(openrouter-byok-detection) adds a new `/analytics/query` capture
(`byok_usage`/`openrouter_usage` per model) that makes real detection
possible: `cost_provenance` is now derived per model
(`usage_by_model[].cost_provenance`) and rolled up to
`metadata.cost_provenance`, using a 4-value enum
(`byok_passthrough|mixed|no_byok|unknown`) — `no_byok` is new, a positive
confirmation of no BYOK overlap, distinct from the no-signal `unknown`. The
matching SUM-discipline exception in `llm-to-bedrock/SKILL.md` Step 1.5 now
reads the per-model field (gated on its presence, for backward compatibility
with profiles written before this change) rather than only the profile-level
field.

Most are documentation-contract checks (string/shape assertions against the
markdown). The gcp-to-aws and azure-to-aws discover sub-files now run the
vendored capture scripts (`references/vendored/usage/<provider>_capture.py`),
which compute `cost_status` and `cost_provenance`; the checks that pinned that
computation run each host's copy instead (see `usage_capture_fakes.py`).
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_capture_fakes as fakes  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _step3(text: str) -> str:
    # Each host names its own base directory in the script path; the rest must match word for word.
    text = text.replace("<AZURE_BASE>", "<GCP_BASE>")
    return text[text.index("## Step 3:"):text.index("## Step 4:")]


def _anthropic_capture(tmp_path: Path, tier: str | None = None, cost_ok: bool = True) -> Path:
    """The Anthropic fixture capture, with one usage row's service tier changed or the cost row recorded failed."""
    d = tmp_path / "cap"
    shutil.copytree(fakes.FIXTURES / "bma-anthropic-usage" / "capture", d)
    if tier:
        usage = json.loads((d / "usage-messages.json").read_text())
        next(b for b in usage if b["results"])["results"][0]["service_tier"] = tier
        (d / "usage-messages.json").write_text(json.dumps(usage))
    if not cost_ok:
        manifest = json.loads((d / "manifest.json").read_text())
        for c in manifest["captures"]:
            if c["file"] == "cost-report.json":
                c["status"] = "failed"
        (d / "manifest.json").write_text(json.dumps(manifest))
    return d

ANTHROPIC_DISCOVER_FILES = [
    PLUGIN_ROOT
    / "skills"
    / "gcp-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-anthropic-api.md",
    PLUGIN_ROOT
    / "skills"
    / "azure-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-anthropic-api.md",
]

OPENROUTER_DISCOVER_FILES = [
    PLUGIN_ROOT
    / "skills"
    / "gcp-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-openrouter-api.md",
    PLUGIN_ROOT
    / "skills"
    / "azure-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-openrouter-api.md",
]

USAGE_PROFILE_MD = PLUGIN_ROOT / "skills" / "llm-to-bedrock" / "references" / "usage-profile.md"  # Step 1.5, moved out of SKILL.md
REPORT_GENERATOR = PLUGIN_ROOT / "agents" / "llm2bedrock-report-generator.md"


# ---------------------------------------------------------------------------
# Finding 4 — cost_status on the Anthropic usage profile
# ---------------------------------------------------------------------------


def test_both_anthropic_discover_copies_document_cost_status_enum() -> None:
    for f in ANTHROPIC_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        assert "metadata.cost_status" in text, (
            f"{f}: missing metadata.cost_status (finding 4 — cost completeness "
            f"distinct from window completeness)"
        )
        for value in ("`complete`", "`partial_window`", "`cost_unavailable`"):
            assert value in text, (
                f"{f}: cost_status enum value {value} not documented"
            )


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_anthropic_cost_failure_is_cost_unavailable_not_zero(tmp_path, skill) -> None:
    full = fakes.summarize(tmp_path, skill, "anthropic", _anthropic_capture(tmp_path))
    assert full["metadata"]["cost_status"] in ("complete", "partial_window") and full["summary"]["monthly_cost_usd"] is not None
    other = tmp_path / "failed"
    other.mkdir()
    failed = fakes.summarize(other, skill, "anthropic", _anthropic_capture(other, cost_ok=False))
    assert failed["metadata"]["cost_status"] == "cost_unavailable" and failed["summary"]["monthly_cost_usd"] is None
    assert failed["usage_by_model"], "token usage must still be reported when the cost row failed"


def test_both_anthropic_discover_copies_document_cost_unavailable_null_semantics() -> None:
    for f in ANTHROPIC_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        assert "summary.monthly_cost_usd: null" in text, (
            f"{f}: cost_unavailable semantics must set summary.monthly_cost_usd "
            f"to null, never 0 or a stale figure"
        )
        assert "never `0`" in text or "never 0" in text, (
            f"{f}: must explicitly rule out 0 as a stand-in for an unknown cost"
        )


def test_both_anthropic_discover_copies_error_handling_table_sets_cost_unavailable() -> None:
    for f in ANTHROPIC_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        error_handling_idx = text.index("## Error Handling")
        error_table = text[error_handling_idx:]
        assert "cost_unavailable" in error_table, (
            f"{f}: Error Handling table does not mention cost_status: "
            f"cost_unavailable for a cost_report failure"
        )
        assert "cost_report" in error_table, (
            f"{f}: Error Handling table row for cost_report failure is missing"
        )


def test_anthropic_discover_copies_remain_mirrored_for_cost_status_text() -> None:
    # The Step 3 summary (which names cost_status) must be identical in both copies.
    gcp_text = ANTHROPIC_DISCOVER_FILES[0].read_text(encoding="utf-8")
    azure_text = ANTHROPIC_DISCOVER_FILES[1].read_text(encoding="utf-8")
    assert "`metadata.cost_status` is `cost_unavailable`" in gcp_text
    assert _step3(gcp_text) == _step3(azure_text), (
        "cost_status block text has drifted between the gcp-to-aws and "
        "azure-to-aws discover-anthropic-api.md copies"
    )


# ---------------------------------------------------------------------------
# Finding 4 — llm-to-bedrock SKILL.md usage-baseline.json schema + SUM step
# ---------------------------------------------------------------------------


def test_skill_md_usage_baseline_schema_has_cost_status_per_window() -> None:
    text = USAGE_PROFILE_MD.read_text(encoding="utf-8")
    assert '"cost_status"' in text, (
        "SKILL.md's usage-baseline.json schema example does not include "
        "cost_status in its windows.<provider> entries"
    )
    assert "windows.<provider>.cost_status" in text, (
        "SKILL.md's validation rules do not document windows.<provider>.cost_status"
    )


def test_skill_md_sum_step_excludes_cost_unavailable_dollars() -> None:
    text = USAGE_PROFILE_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = len(text)  # Step 1.5 is the last section of usage-profile.md
    step15_section = text[step15_idx:phase_a_idx]
    assert "cost_status" in step15_section
    assert "cost_unavailable" in step15_section
    assert "EXCLUDE it from this dollar SUM" in step15_section, (
        "Step 1.5's SUM-across-profiles logic does not exclude a "
        "cost_unavailable profile's dollars from the summed baseline"
    )


# ---------------------------------------------------------------------------
# Finding 4 — report-generator §6.3 presentation rule
# ---------------------------------------------------------------------------


def test_report_generator_documents_cost_unavailable_presentation_rule() -> None:
    text = REPORT_GENERATOR.read_text(encoding="utf-8")
    section_idx = text.index("## 6.3")
    next_section_idx = text.index("# 6.4")
    section = text[section_idx:next_section_idx]
    assert "cost_status" in section, (
        "§6.3 does not read windows.<provider>.cost_status before presenting "
        "the source-side dollar comparison"
    )
    assert "cost_unavailable" in section
    assert "unavailable" in section.lower()
    assert "savings" in section.lower()


# ---------------------------------------------------------------------------
# Finding 5 — OpenRouter cost_provenance + BYOK overlap SUM exception
# ---------------------------------------------------------------------------


def test_both_openrouter_discover_copies_document_real_cost_provenance_detection() -> None:
    for f in OPENROUTER_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        normalized = " ".join(text.split())
        assert "metadata.cost_provenance" in text, (
            f"{f}: missing metadata.cost_provenance (finding 5 — BYOK/overlap "
            f"spend provenance)"
        )
        assert "`cost_provenance` per model" in text, (
            f"{f}: missing the per-model cost_provenance field (openrouter-byok-detection — "
            f"per-model is the precise signal the llm-to-bedrock consumer needs)"
        )
        assert '"byok_passthrough" | "mixed" | "no_byok" |' in normalized, (
            f"{f}: cost_provenance enum must document the 4-value set including "
            f"the new no_byok value"
        )
        assert "POST /analytics/query" in text, (
            f"{f}: missing the new /analytics/query capture step that supplies "
            f"the real byok_usage/openrouter_usage detection signal"
        )
        assert "byok_usage" in text and "openrouter_usage" in text, (
            f"{f}: missing the Analytics metrics (byok_usage/openrouter_usage) "
            f"the detection logic classifies on"
        )


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_openrouter_profile_writes_cost_provenance_per_model(tmp_path, skill) -> None:
    profile = fakes.summarize(tmp_path, skill, "openrouter")
    labels = {r["model"]: r["cost_provenance"] for r in profile["usage_by_model"]}
    assert labels and set(labels.values()) <= {"byok_passthrough", "mixed", "no_byok", "uncertain", "unknown"}
    assert "no_byok" in labels.values() and profile["metadata"]["cost_provenance"] == "mixed"


def test_openrouter_discover_copies_remain_mirrored_for_cost_provenance_text() -> None:
    gcp_text = OPENROUTER_DISCOVER_FILES[0].read_text(encoding="utf-8")
    azure_text = OPENROUTER_DISCOVER_FILES[1].read_text(encoding="utf-8")
    assert _step3(gcp_text) == _step3(azure_text), (
        "cost_provenance block text has drifted between the gcp-to-aws and "
        "azure-to-aws discover-openrouter-api.md copies"
    )


def test_both_openrouter_discover_copies_have_fourth_analytics_table_row() -> None:
    # The classification query is row 5 now: row 4 is GET /analytics/meta, which the script reads first.
    for f in OPENROUTER_DISCOVER_FILES:
        text = f.read_text(encoding="utf-8")
        assert "| 5 | `POST /analytics/query`   | metrics `byok_usage`, `openrouter_usage`" in text, (
            f"{f}: Step 2c Capture Endpoint Table is missing the /analytics/query classification row"
        )
        assert "| 4 | `GET /analytics/meta`" in text
        assert "analytics.json" in text


# ---------------------------------------------------------------------------
# PR #425 review 5475407077, Finding B — Priority Tier dollars excluded from
# cost_report are not allowed to produce a "complete" cost_status.
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
@pytest.mark.parametrize("tier", ["priority", "priority_on_demand"])
def test_both_anthropic_discover_copies_detect_priority_tier_rows(tmp_path, skill, tier) -> None:
    profile = fakes.summarize(tmp_path, skill, "anthropic", _anthropic_capture(tmp_path, tier=tier))
    assert tier in profile["metadata"]["uncosted_service_tiers"], f"{tier} usage was not detected as uncosted"
    for f in ANTHROPIC_DISCOVER_FILES:
        assert "`metadata.uncosted_service_tiers` names those tiers" in " ".join(f.read_text(encoding="utf-8").split())


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_both_anthropic_discover_copies_do_not_mark_priority_tier_as_complete(tmp_path, skill) -> None:
    profile = fakes.summarize(tmp_path, skill, "anthropic", _anthropic_capture(tmp_path, tier="priority"))
    assert profile["metadata"]["cost_status"] == "partial_window", "Priority Tier usage must not leave cost_status complete"
    assert profile["summary"]["monthly_cost_usd"] is not None, "the standard/batch total is real, never null"
    assert any("does not include priority tier spend" in w for w in profile["metadata"]["capture_warnings"]), (
        "missing the capture_warnings line for excluded Priority Tier dollars (finding B)"
    )


def test_skill_md_sum_step_has_byok_overlap_exception() -> None:
    text = USAGE_PROFILE_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = len(text)  # Step 1.5 is the last section of usage-profile.md
    step15_section = text[step15_idx:phase_a_idx]
    assert "byok_passthrough" in step15_section, (
        "Step 1.5 does not document the BYOK/overlap SUM-discipline exception "
        "for OpenRouter + direct-provider double counting"
    )
    assert "cost_provenance" in step15_section
    assert "openrouter-usage-profile.json" in step15_section


def test_skill_md_step15_consumes_per_model_cost_provenance() -> None:
    """openrouter-byok-detection: Step 1.5's de-dupe exception must read the
    per-model usage_by_model[].cost_provenance field the producer now writes,
    including the new no_byok value, while keeping an explicit old-profile
    (field-absent) fallback path for backward compatibility."""
    text = USAGE_PROFILE_MD.read_text(encoding="utf-8")
    step15_idx = text.index("## Step 1.5")
    phase_a_idx = len(text)  # Step 1.5 is the last section of usage-profile.md
    step15_section = text[step15_idx:phase_a_idx]
    assert "no_byok" in step15_section, (
        "Step 1.5 does not mention no_byok — the new positive-signal "
        "cost_provenance value from the per-model detection"
    )
    assert "usage_by_model[].cost_provenance" in step15_section, (
        "Step 1.5 does not read the per-model usage_by_model[].cost_provenance "
        "field produced by discover-openrouter-api.md Step 3"
    )
    assert "old profile" in step15_section.lower() or "backward compat" in step15_section.lower(), (
        "Step 1.5 must document the backward-compatibility fallback for "
        "OpenRouter profiles written before per-model cost_provenance existed"
    )
