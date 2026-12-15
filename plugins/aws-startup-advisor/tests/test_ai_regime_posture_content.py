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
    part7 = text[text.index("## Part 7"):text.index("## Part 8")]
    assert "EU AI Act" in text[text.index("## Part 7"):text.index("## Part 7") + 80]
    assert "applies: true" in part7  # gated on design_constraints.ai_regime applying
    for tier in ("High-risk", "Limited-risk", "Minimal-risk"):
        assert f"### {tier}" in part7, tier


def test_high_risk_obligations_cover_retention_oversight_system_card_and_handoff() -> None:
    text = _security_core()
    part7 = text[text.index("## Part 7"):text.index("## Part 8")]
    high = part7[part7.index("### High-risk"):part7.index("### Limited-risk")]
    assert "Art. 19" in high and "six months" in high  # retention window
    assert "Art. 14" in high  # human oversight
    assert "Art. 9" in high  # risk-management system
    assert "ai-system-card.md" in high  # generated artifact
    # conformity assessment is a specialist handoff, never self-serve
    assert "Art. 43" in high and ("account team" in high or "notified body" in high)


def test_limited_risk_requires_a_user_facing_ai_disclosure() -> None:
    text = _security_core()
    part7 = text[text.index("## Part 7"):text.index("## Part 8")]
    limited = part7[part7.index("### Limited-risk"):part7.index("### Minimal-risk")]
    assert "Art. 50" in limited and "AI-generated" in limited


def test_part_7_cites_its_governance_sources_and_disclaims_legal_advice() -> None:
    text = _security_core()
    assert "Regulation (EU) 2024/1689" in text  # EU AI Act
    assert "NIST AI Risk Management Framework" in text
    assert "ISO/IEC 42001" in text
    part7 = text[text.index("## Part 7"):text.index("## Part 8")]
    assert "not legal advice" in part7


def test_the_bma_assessment_loads_a_copy_carrying_the_same_controls() -> None:
    # The AI-only assessment reads the vendored copy; parity keeps it byte-identical,
    # but guard that the controls are actually present in what it loads.
    vendored = BMA_SECURITY_CORE.read_text(encoding="utf-8")
    assert "## Part 7 — AI-regime obligations (EU AI Act)" in vendored
    assert "Per-principal token budget" in vendored and "LLM10" in vendored


# --------------------------------------------------------------------------- Part 8: NIST / ISO mapping (slice 2)

BMA_ROOT = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
DESIGN_AI = BMA_ROOT / "references" / "phases" / "design" / "design-ai.md"
GENERATE_AI = BMA_ROOT / "references" / "phases" / "generate" / "generate-ai.md"


def _part_8() -> str:
    text = _security_core()
    return text[text.index("## Part 8"):text.index("## What a consuming skill supplies")]


def test_part_8_maps_posture_controls_to_nist_rmf_and_iso_42001() -> None:
    part8 = _part_8()
    assert "Framework mapping" in _security_core()[_security_core().index("## Part 8"):_security_core().index("## Part 8") + 90]
    # Every NIST AI RMF function and the ISO management-system standard are named.
    for fn in ("Govern", "Map", "Measure", "Manage"):
        assert fn in part8, fn
    assert "NIST AI Risk Management Framework" in part8 and "ISO/IEC 42001" in part8
    # It is a control crosswalk, keyed to the posture rows and the Part 7 obligations.
    for control in ("Guardrail", "Model-invocation logging", "Least-privilege IAM", "Risk-management system",
                    "System card", "Cross-region-inference residency"):
        assert control in part8, control
    # ISO clauses/Annex A controls are cited, not just the standard number.
    assert "A.7" in part8 and ("6.1" in part8 or "9.1" in part8)


def test_part_8_is_guidance_not_a_resource_or_a_certification() -> None:
    part8 = _part_8()
    # Mirrors compliance-core's non-certification discipline: a mapping, not an attestation, not a new resource.
    assert "not a new emitted Terraform resource" in part8 or "not a new emitted" in part8
    assert "not an attestation" in part8 and "certification" in part8
    # Additive invariant: the crosswalk adds no obligation on its own.
    assert "adds no obligation on its own" in " ".join(part8.split())


def test_part_8_surface_list_names_only_the_surfaces_that_render_the_crosswalk() -> None:
    # F1 (PR #981): every surface Part 8 names must actually carry the per-control mapping. The
    # security appendix and the README do; the AI-regulatory appendix and the system card carry the
    # Part 7 obligations, not this crosswalk — so they must not be named as crosswalk surfaces.
    part8 = _part_8()
    surface = " ".join(part8[part8.index("**Surface it**"):].split())
    assert "AI-security-posture section" in surface and "README" in surface
    assert "not this per-control crosswalk" in surface  # regulatory appendix / system card disclaimed
    # consuming item 6 agrees: it names the report's security posture and the README, not the card
    core = _security_core()
    item6 = " ".join(core[core.index("6. **Framework mapping (Part 8)**"):core.index("Identical for every skill")].split())
    assert "AI-security-posture section" in item6 and "README" in item6 and "system card" not in item6


def test_high_risk_names_cross_region_residency_and_its_mitigation() -> None:
    text = _security_core()
    part7 = text[text.index("## Part 7"):text.index("## Part 8")]
    high = part7[part7.index("### High-risk"):part7.index("### Limited-risk")]
    assert "cross-region inference" in high
    assert "residency" in high
    # the mitigation: pin an in-Region / in-boundary profile, or disable cross-region inference
    assert "in-Region" in high and ("disable cross-region inference" in high or "in-boundary geo" in high)
    # it is the posture restatement of the design-time gate, not a second trigger
    assert "design-ai.md" in high and "regional_warnings" in high


def test_bma_vendored_copy_carries_part_8_and_the_residency_obligation() -> None:
    vendored = BMA_SECURITY_CORE.read_text(encoding="utf-8")
    assert "## Part 8 — Framework mapping (NIST AI RMF + ISO/IEC 42001)" in vendored
    assert "Cross-region-inference residency control" in vendored


def test_design_summary_surfaces_the_framework_mapping_and_residency() -> None:
    text = DESIGN_AI.read_text(encoding="utf-8")
    step8 = text[text.index("## Step 8"):]
    assert "NIST AI RMF" in step8 and "ISO/IEC 42001" in step8 and "Part 8" in step8
    # the residency warning carries its in-Region mitigation into the summary when present
    assert "residency" in step8 and ("in-Region" in step8 or "single-Region" in step8)


def test_generate_readme_surfaces_the_framework_mapping() -> None:
    text = GENERATE_AI.read_text(encoding="utf-8")
    # both the compliance "Harden" section and the high-risk AI-regime section cite the Part 8 crosswalk
    assert text.count("Part 8") >= 2
    assert "Govern / Map / Measure / Manage" in text and "ISO/IEC 42001" in text
    # high-risk README carries the residency mitigation when Design recorded a warning
    assert "disable cross-region inference" in text
