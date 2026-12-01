"""Guard: the AI-only decision gate's option C names what Generate actually writes in each skill."""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

GCP_ESTIMATE = PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "phases" / "estimate" / "estimate.md"
AZURE_ESTIMATE_ASSEMBLE = PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "estimate" / "estimate-assemble.md"


def test_azure_ai_only_option_c_names_what_each_route_generates() -> None:
    text = AZURE_ESTIMATE_ASSEMBLE.read_text(encoding="utf-8")
    gate = text[text.index("For an AI-only run (Step 1 item 0"):text.index('**The "Assumptions behind this number" block**')]
    assert "[C] Generate the AI migration artifacts and the migration report" in gate and "bedrock-migration-assessment" in gate
    assert "[C] Generate the migration report from the AI design and estimate (no AI migration scripts are generated for traditional AI services)" in gate
    assert "`summary.ai_source` is `other`" in gate and "does not change the application code" in gate
    assert "OpenRouter subroute" not in text and "migration_path" not in text


def test_gcp_ai_only_option_c_names_what_the_assessment_generates() -> None:
    text = GCP_ESTIMATE.read_text(encoding="utf-8")
    assert "OpenRouter subroute" not in text
    gate = text[text.index("For an AI-only run, also replace option C's"):]
    assert "bedrock-migration-assessment's Generate" in gate
    assert "[C] Generate the AI migration artifacts: Bedrock client files, a comparison harness, an IAM policy, and a dry-run setup script" in gate
    assert "does not change the" in gate
