"""Contract: the AWS Amplify gate that architect-for-startups and start-building-for-startups run.

The gate's text lives once in skills/shared/amplify/ and is vendored into both skills
(tools/sync-vendored.py keeps the copies identical). These checks pin the launch scope: Amplify is
recommended only for a web app, with nothing ruling it out, to a founder new to AWS; the Advisor hands off
to the `aws-amplify` skill instead of running Amplify itself; and no skill names the outdated
`amplifygen3` skill.
"""
from __future__ import annotations

import re
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
GATE = SKILLS / "shared" / "amplify" / "amplify-gate.md"
JOURNEY = SKILLS / "shared" / "journey" / "startup-journey.md"
ARCHITECT_MD = SKILLS / "architect-for-startups" / "SKILL.md"
START_BUILDING_MD = SKILLS / "start-building-for-startups" / "SKILL.md"
GATE_LINK = "references/vendored/amplify/amplify-gate.md"
SETUP_PROMPT_URL = "https://docs.aws.amazon.com/amplify/latest/userguide/deploy-with-ai-agents.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_both_skills_link_the_vendored_gate() -> None:
    for skill_md in (ARCHITECT_MD, START_BUILDING_MD):
        assert GATE_LINK in _read(skill_md), f"{skill_md.parent.name} must run the shared Amplify gate"


def test_gate_requires_web_app_no_disqualifier_and_new_to_aws() -> None:
    text = _flat(_read(GATE))
    assert "all three checks pass" in text
    assert "What kind of app are you deploying?" in text
    assert "How familiar are you with AWS?" in text
    assert "Only option 1 passes." in text
    for disqualifier in ("Terraform", "Dockerfile", "HIPAA", "Vercel", "launch-with-aws", "Lightsail"):
        assert disqualifier in text, f"gate lost the {disqualifier} disqualifier"


def test_gate_hands_off_instead_of_running_amplify() -> None:
    text = _flat(_read(GATE))
    assert "`aws-amplify`" in text
    assert SETUP_PROMPT_URL in text
    assert "aws agent-toolkit add-skill --skill-name aws-amplify" in text
    assert "never writes `amplify.jsonc` or runs the Amplify CLI itself" in text


def test_start_building_keeps_todays_flow_when_the_gate_fails() -> None:
    text = _flat(_read(START_BUILDING_MD))
    assert "### Deploying a Web App (AWS Amplify gate)" in text
    assert "continue with the discovery flow and defaults below as if the gate had not run" in text


def test_journey_names_aws_amplify_only_behind_the_gate() -> None:
    text = _read(JOURNEY)
    row = next(line for line in text.splitlines() if "**Deploy**" in line and line.startswith("|"))
    assert "`aws-amplify`" in row and "gate" in row


def test_no_skill_names_the_outdated_amplify_skill() -> None:
    # The Amplify skill ships as `aws-amplify`; `amplifygen3` survives only as the CLI (`aws amplifygen3`).
    banned = re.compile(r"(?<!aws )\bamplifygen3\b")
    hits = []
    for path in SKILLS.rglob("*.md"):
        for n, line in enumerate(_read(path).splitlines(), 1):
            if banned.search(line):
                hits.append(f"{path.relative_to(PLUGIN_ROOT)}:{n}")
    assert not hits, f"outdated skill name `amplifygen3` found (use `aws-amplify`): {hits}"
