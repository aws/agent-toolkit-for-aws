"""Guard: PR #433 second review round (leon1418) fixes stay in place.

Finding 1 — GPT-6 source-price breakpoint note (pricing-cache.md OpenAI tables).
Finding 2 — runtime_openai_cris gate/dispatch coverage for GPT-6/GPT-5.6.
Finding 3 — GPT-6 Astra Invoke-support correction (openai-on-bedrock.md).
"""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent

PRICING_CACHE_FILES = [
    PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "shared" / "pricing-cache.md",
    PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "shared" / "pricing-cache.md",
]

OPENAI_ON_BEDROCK_FILES = [
    PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "vendored" / "ai" / "openai-on-bedrock.md",
    PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "vendored" / "ai" / "openai-on-bedrock.md",
]

GENERATE_ARTIFACTS_AI_FILES = [
    PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "phases" / "generate" / "generate-artifacts-ai.md",
]

SCHEMA_DESIGN_AWS_AI = (
    PLUGIN_ROOT / "skills" / "azure-to-aws" / "references" / "shared" / "schema-design-aws-ai.md"
)



# --- Finding 1: source-price breakpoint note ---

def test_both_pricing_caches_document_gpt6_breakpoint() -> None:
    for f in PRICING_CACHE_FILES:
        text = f.read_text(encoding="utf-8")
        assert "GPT-6" in text and "272,000 input tokens" in text, (
            f"{f}: GPT-6 source-price breakpoint note missing (Finding 1)"
        )


# --- Finding 2: runtime_openai_cris gate/dispatch ---

def test_generate_artifacts_ai_dispatches_runtime_openai_cris() -> None:
    for f in GENERATE_ARTIFACTS_AI_FILES:
        text = f.read_text(encoding="utf-8")
        assert "runtime_openai_cris" in text, (
            f"{f}: generator does not dispatch runtime_openai_cris (Finding 2)"
        )


def test_schema_design_aws_ai_vocabulary_includes_runtime_openai_cris() -> None:
    text = SCHEMA_DESIGN_AWS_AI.read_text(encoding="utf-8")
    assert "runtime_openai_cris" in text, (
        "schema-design-aws-ai.md: migration_path vocabulary missing runtime_openai_cris (Finding 2)"
    )
    assert "GPT-5.5" in text and "GPT-5.4" in text, (
        "schema-design-aws-ai.md: runtime_openai_cris vocabulary must name GPT-5.5/GPT-5.4 "
        "specifically, not blanket 'proprietary GPT' (Finding 2)"
    )
    # The ban is on BARE proprietary GPT ids paired with converse/bedrock-runtime,
    # not on the GPT-5.5/GPT-5.4 models — their cards list us./global. CRIS ids.
    normalized = re.sub(r"\s+", " ", text)
    assert "those models are mantle-only" not in normalized
    assert "mantle-only, no CRIS" not in normalized
    assert "**bare** proprietary `openai.gpt-*`" in normalized
    assert "us.openai.gpt-5.5" in normalized or "GPT-5.5 / GPT-5.4 runtime support" in normalized
    # Runtime-default vocabulary: Anthropic SDK on bedrock-runtime, the runtime
    # OpenRouter route, and the selector every mantle_* row must carry.
    assert "runtime_messages" in text
    assert "same_model_runtime" in text
    assert "mantle_selector" in text


# --- Finding 3: Astra Invoke-support correction ---

def test_openai_on_bedrock_scopes_invoke_support_per_model() -> None:
    for f in OPENAI_ON_BEDROCK_FILES:
        text = f.read_text(encoding="utf-8")
        normalized = re.sub(r"\s+", " ", text)
        assert "does NOT support `Invoke`" in normalized, (
            f"{f}: no per-model Invoke-support carve-out (Finding 3)"
        )
        assert "Astra" in text, f"{f}: Astra Invoke exception not documented (Finding 3)"
        # The old, now-wrong blanket claim must be gone.
        assert "All four support `Responses`, `Chat Completions`, `Invoke`, and" not in text, (
            f"{f}: stale blanket Invoke-support claim still present (Finding 3)"
        )


def test_openai_on_bedrock_notes_mantle_never_supports_invoke() -> None:
    for f in OPENAI_ON_BEDROCK_FILES:
        text = f.read_text(encoding="utf-8")
        assert "Invoke is NOT available on `bedrock-mantle`" in text or (
            "Invoke" in text and "mantle" in text.lower()
        ), f"{f}: missing the mantle-never-supports-Invoke correction (Finding 3)"
