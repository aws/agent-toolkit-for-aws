"""Pull request 7 of #901: the host skills and the quota surfaces point at the four measured checks.

These are drift guards on prose, not behaviour: they fail if a wiring pointer is dropped or a guide it names is moved.
"""
from __future__ import annotations

from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
BMA = SKILLS / "bedrock-migration-assessment"
CHECK_GUIDES = ("quota-check.md", "features-check.md", "latency-check.md", "quality-check.md")
HOSTS = ("gcp-to-aws", "azure-to-aws", "heroku-to-aws")


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_every_named_check_guide_exists() -> None:
    for guide in CHECK_GUIDES:
        assert (BMA / "references" / "checks" / guide).is_file(), guide


@pytest.mark.parametrize("host", HOSTS)
def test_each_host_handoff_offers_the_checks_after_design(host) -> None:
    handoff = _read(SKILLS / host / "references" / "shared" / "ai-handoff.md")
    assert "## Checks" in handoff
    assert "After Design" in handoff
    for name in ("quota", "features", "latency", "quality"):
        assert name in handoff, (host, name)
    # It points at the assessment's own Checks registry, not a second copy of the four guide
    # paths: naming a <BMA_BASE> file obliges bma-handoff.py's probe to verify it (the
    # test_*_ai_handoff_doc.py REQUIRED_FILES contract), and SKILL.md already carries them.
    assert "`<BMA_BASE>/SKILL.md` § Checks" in handoff
    assert "references/checks/" not in handoff, host
    # The handoff must not claim a check changes run state.
    assert "never change" in handoff and ".phase-status.json" in handoff
    # All three of the features, latency and quality checks call a model, so none is offered as free.
    assert "the features, latency and quality checks call a model and show their cost before any call" in handoff, host


def test_design_points_quota_risk_at_the_measured_quota_check() -> None:
    design = _read(BMA / "references" / "phases" / "design" / "design-ai.md")
    assert "quota-check.json" in design
    assert "references/checks/quota-check.md" in design
    assert "measured_quota_check" in design
    # The rule must be raise-only, so it never conflicts with the quota_risk_floor validator.
    assert "can only raise `quota_risk`, never lower it" in design
    # The rule reads the file through the script, which checks the Region, and says how a later result reaches the design.
    assert "quota-check.py $MIGRATION_DIR --raised-rows" in design and "design_region_mismatch" in design
    assert "runs Design again" in design
    # In a host run the result goes into the host phase summary only: no host re-run route is promised.
    assert "host phase summary only" in design and "`accept` again" not in design
    guide = _read(BMA / "references" / "checks" / "quota-check.md")
    assert "does not change the design that is already written" in guide and "--raised-rows" in guide
    assert "host phase summary only" in guide and "`accept` again" not in guide


def test_llm_to_bedrock_assess_points_at_the_checks() -> None:
    assess = _read(SKILLS / "llm-to-bedrock" / "references" / "assess.md")
    assert "After Design" in assess
    for guide in CHECK_GUIDES:
        assert f"$BMA_BASE/references/checks/{guide}" in assess, guide
    # The quota check is named as authoritative over the preflight RPM estimate.
    assert "authoritative" in assess and "preflight" in assess


def test_preflight_rpm_warning_defers_to_the_quota_check() -> None:
    preflight = _read(SKILLS / "llm-to-bedrock" / "scripts" / "preflight_bedrock.py")
    assert "references/checks/quota-check.md" in preflight
    assert "not a quota verdict" in preflight
