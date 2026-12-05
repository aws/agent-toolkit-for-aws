"""Guard: Discover resume/schema consistency (PR #425 findings 7, 8).

Finding 7: both gcp-to-aws's and azure-to-aws's discover.md gated Anthropic
resume/postcondition checks on bare manifest.json *existence*, not on whether
any capture row actually succeeded — unlike the OpenRouter sibling in the same
files, which already checks captures[]/activity status. These checks anchor
on the row-status language so a future edit can't silently regress back to
existence-only gating.

Finding 8: Anthropic's Step 4.4b sentinel-workload absence check was narrower
than Azure's — it only looked for a workload row with sdk_method: "usage_api"
specifically, so a model already covered by a real code workload under a
different sdk_method would still get a redundant usage_api sentinel. Azure's
discover-openai-api.md had no equivalent workload-row append at all. This
guards that both are now aligned.
"""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

GCP_DISCOVER = PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "phases" / "discover" / "discover.md"
AZURE_DISCOVER = PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "discover" / "discover.md"
GCP_ANTHROPIC = PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "phases" / "discover" / "discover-anthropic-api.md"
AZURE_ANTHROPIC = PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "discover" / "discover-anthropic-api.md"
AZURE_OPENAI = PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "discover" / "discover-openai-api.md"


def test_gcp_discover_checks_anthropic_row_status_not_bare_existence() -> None:
    # The usage sub-files now run the capture script, whose manifest carries `result`; the resume rule and the route
    # output gate read it instead of per-row status, and the retry_pending carve-out is gone (the script deletes the key).
    text = GCP_DISCOVER.read_text(encoding="utf-8")
    resume = text[text.index("**Resuming a usage source.**"):text.index("**1e.")]
    for needle in ("`complete` → execute from the sub-file's Step 3", "`key_invalid_mid_run` or `all_usage_failed` → consent was given",
                   "No `result` key"):
        assert needle in resume, f"gcp-to-aws discover.md resume rule lost: {needle}"
    assert '`result: "complete"` -> require that source\'s usage profile' in text, (
        "gcp-to-aws discover.md's route output gate no longer requires the usage profile only for a complete capture "
        "(regressed to bare manifest existence)"
    )
    assert "retry_pending" not in text, "gcp-to-aws discover.md still references the removed retry_pending carve-out"


def test_azure_discover_checks_anthropic_row_status_not_bare_existence() -> None:
    text = AZURE_DISCOVER.read_text(encoding="utf-8")
    reentry = text[text.index("**Re-entry by capture manifest"):text.index("### OpenAI usage-API consent + capture")]
    for needle in ('`result: "complete"` and the usage profile exists', '`result: "complete"` and no usage profile',
                   '`result: "key_invalid_mid_run"` or `"all_usage_failed"`', "No `result` key"):
        assert needle in reentry, f"azure-to-aws discover.md re-entry rule lost: {needle}"
    assert "retry_pending" not in text, "azure-to-aws discover.md still references the removed retry_pending carve-out"
    # The _postconditions assert must still distinguish a failed capture from a successful one.
    assert "records result 'key_invalid_mid_run' or 'all_usage_failed'" in text, (
        "azure-to-aws discover.md's usage postcondition no longer distinguishes a failed capture from a successful one"
    )
    assert "A manifest whose result is 'complete' requires the profile" in text
    assert "substituting the Anthropic step, anthropic-capture/manifest.json, and anthropic-usage-profile.json" in text


def test_azure_openai_discover_now_appends_workload_row() -> None:
    text = AZURE_OPENAI.read_text(encoding="utf-8")
    assert "workloads[]" in text, (
        "azure-to-aws discover-openai-api.md Step 4 still has no workloads[] "
        "append for usage-only models (finding 8 regression)"
    )
    assert "Workload row" in text, (
        "azure-to-aws discover-openai-api.md Step 4 is missing the "
        "'Workload row' sub-step mirroring Anthropic's corrected 4b logic"
    )


def test_anthropic_sentinel_condition_has_no_sdk_method_qualifier() -> None:
    for f in (GCP_ANTHROPIC, AZURE_ANTHROPIC):
        text = f.read_text(encoding="utf-8")
        assert 'AND `sdk_method: "usage_api"`' not in text, (
            f"{f.name}: Step 4.4b absence check still carries the "
            f"sdk_method qualifier (finding 8 regression) — it must match "
            f"it (any sdk_method)"
        )
        assert "any `sdk_method`" in text, (
            f"{f.name}: Step 4.4b absence check no longer documents that "
            f"it matches model_id under any sdk_method"
        )
