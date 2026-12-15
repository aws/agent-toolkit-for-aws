"""Text contract: every infra migration skill's generated MIGRATION_GUIDE opens its
Prerequisites with the root-user controls that `baseline.tf` cannot enforce.

`baseline.tf` sets the account controls Terraform can manage (password policy, S3 public
access block, CloudTrail, GuardDuty, budgets). Root MFA, root-key removal and IAM Identity
Center access are console-only, so the generated runbook has to tell the operator to do
them. gcp-to-aws carried this list; azure-to-aws, heroku-to-aws and render-to-aws did not.
This test pins the four skills to the same AWS Startup Security Baseline control IDs so a
future edit cannot drop one skill out of parity again.
"""
from __future__ import annotations

from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"

DOCS_FRAGMENTS = {
    "gcp-to-aws": SKILLS / "gcp-to-aws" / "references" / "phases" / "generate" / "generate-artifacts-docs.md",
    "azure-to-aws": SKILLS / "azure-to-aws" / "references" / "phases" / "generate" / "generate-artifacts-docs.md",
    "heroku-to-aws": SKILLS / "heroku-to-aws" / "references" / "phases" / "generate" / "generate-docs.md",
    "render-to-aws": SKILLS / "render-to-aws" / "references" / "phases" / "generate" / "generate-artifacts-docs.md",
}

# Verified against docs.aws.amazon.com/prescriptive-guidance/latest/aws-startup-security-baseline/acct-NN.html
# on 2026-11-29: 02 Restrict use of the root user; 03 Configure console access for each user;
# 04 Assign permissions; 05 Require MFA; 13 Use short-lived credentials.
REQUIRED_CONTROL_IDS = ("ACCT.02", "ACCT.03", "ACCT.04", "ACCT.05", "ACCT.13")
SSB_URL = "docs.aws.amazon.com/prescriptive-guidance/latest/aws-startup-security-baseline/"


def _prerequisites_block(skill: str, text: str) -> str:
    """Return the slice of the docs fragment that specifies the Prerequisites section."""
    start = text.index("Pre-migration: root user security")
    # The block is short; 1,500 characters covers every skill's wording without reaching the
    # next section, and keeps the assertion local to the root-user list.
    return text[start : start + 1500]


@pytest.mark.parametrize("skill", sorted(DOCS_FRAGMENTS))
def test_prerequisites_name_root_user_controls(skill: str) -> None:
    text = DOCS_FRAGMENTS[skill].read_text(encoding="utf-8")
    assert "Pre-migration: root user security" in text, f"{skill}: root-user list missing from Prerequisites"
    block = _prerequisites_block(skill, text)
    for control in REQUIRED_CONTROL_IDS:
        assert control in block, f"{skill}: {control} missing from the root-user list"
    assert "root mfa" in block.lower(), f"{skill}: must tell the operator to enable root MFA"
    assert "access keys" in block, f"{skill}: must tell the operator to delete root access keys"
    assert "IAM Identity Center" in block, f"{skill}: must point day-to-day access at IAM Identity Center"
    assert SSB_URL in block, f"{skill}: must cite the Startup Security Baseline so the IDs resolve"


def test_root_user_list_does_not_claim_terraform_enforces_it() -> None:
    """The list exists because baseline.tf cannot set these; no skill may imply it does."""
    for skill, path in DOCS_FRAGMENTS.items():
        block = _prerequisites_block(skill, path.read_text(encoding="utf-8"))
        assert "landing-zone spec" not in block, f"{skill}: dangling reference to a spec the plugin does not ship"
        assert "The plugin does not manage MFA devices" in block or "cannot set" in block or "does not create" in block, skill


def test_render_golden_guide_renders_the_root_user_list() -> None:
    """The render fixture is the emitted form of its docs fragment; spec and golden must agree."""
    guide = (SKILLS / "render-to-aws" / "fixtures" / "expected" / "generated" / "MIGRATION_GUIDE.md").read_text(encoding="utf-8")
    prereqs = guide[guide.index("## Prerequisites") : guide.index("## Build and deployment migration")]
    assert "Pre-migration: root user security" in prereqs
    for control in REQUIRED_CONTROL_IDS:
        assert control in prereqs, control
    assert SSB_URL in prereqs
