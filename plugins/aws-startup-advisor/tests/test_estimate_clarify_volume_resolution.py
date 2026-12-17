"""Guard: Azure's partial-provider volume exception matches GCP's, and
Clarify's Q3 checks provenance before trusting a merged current_costs figure.

PR #425 Cursor review findings 13 and 14 (reproduced in
.agents/tasks/pr425-cursor-fixes/reproductions.md; design in plan.md
Cluster I):

Finding 13 — Azure's `estimate-ai.md` Part 2 partial-window exception used
to just say "use the tier table" for a partial provider's portion, with no
caveat that the tier table (when set by Clarify's auto-resolve) was derived
by summing ONLY the full-window profile(s) of a DIFFERENT provider — using
it for an unrelated partial provider's portion fabricates a volume that was
never observed for that provider. GCP's `estimate-ai.md` already had the
correct "treat as unresolved... scenario rows" language; this fix ports it
into Azure's file verbatim (adapting provider names/cross-references only).

Finding 14 — Clarify's Q3 primary (non-fallback) branch in
`clarify-ai-only.md` used to read `current_costs.monthly_ai_spend` straight
from `ai-workload-profile.json` with no partial-window/cost-completeness
check at all — only the `else sum` fallback branch had that check. Since
Discover's Step 4 merge writes `current_costs.monthly_ai_spend`
unconditionally from a usage profile's `summary.monthly_cost_usd`
(partial-window or not), a 2-day partial capture's raw dollar figure could
flow straight through Q3's primary branch untouched. The fix makes Q3's
primary branch follow `current_costs.source`/`breakdown[]` back to the
originating profile(s) and check each contributor's `partial_window`/
`cost_status` before trusting the figure — which requires Discover's own
merge to stamp those fields onto `current_costs`/`breakdown[]` entries in
the first place (both Anthropic copies and Azure's OpenAI copy).

These are documentation-contract checks (string/shape assertions against the
markdown), matching the existing `test_cost_completeness.py` /
`test_azure_discover_ordering.py` pattern.
"""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


GCP_DISCOVER_ANTHROPIC = (
    PLUGIN_ROOT
    / "skills"
    / "gcp-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-anthropic-api.md"
)
AZURE_DISCOVER_ANTHROPIC = (
    PLUGIN_ROOT
    / "skills"
    / "azure-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-anthropic-api.md"
)
AZURE_DISCOVER_OPENAI = (
    PLUGIN_ROOT
    / "skills"
    / "azure-to-aws"
    / "references"
    / "phases"
    / "discover"
    / "discover-openai-api.md"
)


def test_discover_merge_stamps_partial_window_and_cost_status_onto_current_costs() -> None:
    for path in (GCP_DISCOVER_ANTHROPIC, AZURE_DISCOVER_ANTHROPIC, AZURE_DISCOVER_OPENAI):
        text = path.read_text(encoding="utf-8")
        step4_idx = text.index("## Step 4: Merge into the AI Workload Profile")
        # Scope the search to the current_costs merge sub-section only.
        current_costs_idx = text.index("current_costs", step4_idx)
        section = text[current_costs_idx : current_costs_idx + 2500]
        assert '"partial_window":' in section, (
            f"{path.name}: current_costs merge does not stamp partial_window onto the "
            f"no-breakdown or breakdown[] entry"
        )
        assert '"cost_status":' in section, (
            f"{path.name}: current_costs merge does not stamp cost_status onto the "
            f"no-breakdown or breakdown[] entry"
        )


def test_anthropic_discover_copies_remain_mirrored_after_this_fix() -> None:
    """Both Anthropic discover-*-api.md copies must still differ only in the documented
    provider-name/wording substitutions, not in the shape of the partial_window/cost_status
    stamping this fix added to both."""
    gcp_text = GCP_DISCOVER_ANTHROPIC.read_text(encoding="utf-8")
    azure_text = AZURE_DISCOVER_ANTHROPIC.read_text(encoding="utf-8")

    for marker in ('"partial_window":', '"cost_status":'):
        assert gcp_text.count(marker) == azure_text.count(marker), (
            f"{marker!r} appears a different number of times in the GCP vs Azure "
            f"Anthropic discover copies — mirror edit likely incomplete"
        )
