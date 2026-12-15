"""Guard: EU AI Act / AI-regime posture (PR 1, slice 1) canonical content.

B2 — ai-security-core.md Part 7 layers EU AI Act obligations by tier on top of
     the Bedrock security posture, cites the EU AI Act / NIST AI RMF / ISO 42001,
     and never asserts conformity on the user's behalf.
B4 — ai-security-core.md Part 1 row 11 recommends a per-principal token budget +
     request throttle as an OWASP LLM10 (Unbounded Consumption) security control,
     free and tied to the Bedrock cost budget; ai-migration-guardrails.md
     cross-references it from its throughput guidance.

Byte-identity of the vendored copies is enforced by lint:vendored-parity; here we
guard the canonical wording so a future edit cannot quietly drop the controls.
"""
from __future__ import annotations

from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SECURITY_CORE = PLUGIN_ROOT / "skills" / "shared" / "ai" / "ai-security-core.md"
GUARDRAILS = PLUGIN_ROOT / "skills" / "shared" / "ai" / "ai-migration-guardrails.md"
# The copy the AI-only assessment actually loads.
BMA_SECURITY_CORE = (PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "references"
                     / "vendored" / "ai" / "ai-security-core.md")


def _security_core() -> str:
    return SECURITY_CORE.read_text(encoding="utf-8")


# --------------------------------------------------------------------------- B4: OWASP LLM10

def test_part_1_recommends_a_per_principal_token_budget_as_the_llm10_control() -> None:
    text = _security_core()
    part1 = text[text.index("## Part 1"):text.index("## Part 2")]
    assert "| 11 |" in part1  # a new posture row, not a rewrite of an existing one
    assert "Per-principal token budget" in part1 and "throttle" in part1
    assert "LLM10" in part1
    # tied to the budget the AI migration already emits, and framed as a security control
    assert "Budgets" in part1 and "Cost Anomaly Detection" in part1


def test_the_unbounded_consumption_note_frames_it_as_free_and_security_not_only_cost() -> None:
    text = _security_core()
    assert "Unbounded consumption (row 11, free)" in text
    assert "denial of" in text and "per principal" in text


def test_guardrails_throughput_cross_references_the_llm10_row() -> None:
    text = GUARDRAILS.read_text(encoding="utf-8")
    assert "ai-security-core.md" in text and "LLM10" in text


# --------------------------------------------------------------------------- B2: EU AI Act obligations

def test_part_7_layers_obligations_by_tier_and_fires_only_when_the_regime_applies() -> None:
    text = _security_core()
    part7 = text[text.index("## Part 7"):text.index("## What a consuming skill supplies")]
    assert "EU AI Act" in text[text.index("## Part 7"):text.index("## Part 7") + 80]
    assert "applies: true" in part7  # gated on design_constraints.ai_regime applying
    for tier in ("High-risk", "Limited-risk", "Minimal-risk"):
        assert f"### {tier}" in part7, tier


def test_high_risk_obligations_cover_retention_oversight_system_card_and_handoff() -> None:
    text = _security_core()
    part7 = text[text.index("## Part 7"):text.index("## What a consuming skill supplies")]
    high = part7[part7.index("### High-risk"):part7.index("### Limited-risk")]
    assert "Art. 19" in high and "six months" in high  # retention window
    assert "Art. 14" in high  # human oversight
    assert "Art. 9" in high  # risk-management system
    assert "ai-system-card.md" in high  # generated artifact
    # conformity assessment is a specialist handoff, never self-serve
    assert "Art. 43" in high and ("account team" in high or "notified body" in high)


def test_limited_risk_requires_a_user_facing_ai_disclosure() -> None:
    text = _security_core()
    part7 = text[text.index("## Part 7"):text.index("## What a consuming skill supplies")]
    limited = part7[part7.index("### Limited-risk"):part7.index("### Minimal-risk")]
    assert "Art. 50" in limited and "AI-generated" in limited


def test_part_7_cites_its_governance_sources_and_disclaims_legal_advice() -> None:
    text = _security_core()
    assert "Regulation (EU) 2024/1689" in text  # EU AI Act
    assert "NIST AI Risk Management Framework" in text
    assert "ISO/IEC 42001" in text
    part7 = text[text.index("## Part 7"):text.index("## What a consuming skill supplies")]
    assert "not legal advice" in part7


def test_the_bma_assessment_loads_a_copy_carrying_the_same_controls() -> None:
    # The AI-only assessment reads the vendored copy; parity keeps it byte-identical,
    # but guard that the controls are actually present in what it loads.
    vendored = BMA_SECURITY_CORE.read_text(encoding="utf-8")
    assert "## Part 7 — AI-regime obligations (EU AI Act)" in vendored
    assert "Per-principal token budget" in vendored and "LLM10" in vendored
