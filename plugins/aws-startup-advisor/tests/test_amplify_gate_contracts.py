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
    assert "What kind of app are you building or deploying?" in text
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
    assert "if it fails, discovery continues with every topic still open" in text
    assert "AWS Budgets still does" in text
    assert "After a hand-off to `aws-amplify`, skip this skill's implementation phase" in text


def test_journey_names_aws_amplify_only_behind_the_gate() -> None:
    text = _read(JOURNEY)
    row = next(line for line in text.splitlines() if "**Deploy**" in line and line.startswith("|"))
    assert "`aws-amplify`" in row and "Amplify gate passed" in row
    assert "`amplifygen3`" not in text


def test_gate_lists_the_amplify_regions() -> None:
    text = _read(GATE)
    for region in ("us-east-1", "us-east-2", "us-west-2", "eu-west-1", "eu-west-2", "eu-north-1",
                   "ap-south-1", "ap-southeast-2", "ap-northeast-1"):
        assert region in text, f"gate lost the {region} Region"


def test_architect_references_mention_amplify_only_with_the_gate() -> None:
    refs = SKILLS / "architect-for-startups" / "references"
    for path in [ARCHITECT_MD, *refs.glob("*.md")]:
        for n, line in enumerate(_read(path).splitlines(), 1):
            if "amplify" in line.lower():
                assert "amplify-gate.md" in line, f"{path.name}:{n} mentions Amplify outside the gate"


def test_architect_keeps_output_format_and_offers_after_the_gate() -> None:
    text = _flat(_read(ARCHITECT_MD))
    assert "the other Output Format items and the Contextual offers step still apply" in text
    assert "only when the founder picks the gate's deploy option" in text


def test_no_skill_names_the_outdated_amplify_skill() -> None:
    # The Amplify skill ships as `aws-amplify`; `amplifygen3` survives only as the CLI (`aws amplifygen3`).
    banned = re.compile(r"(?<!aws )(?<![\w-])amplifygen3\b")
    hits = []
    for path in SKILLS.rglob("*.md"):
        for n, line in enumerate(_read(path).splitlines(), 1):
            if banned.search(line):
                hits.append(f"{path.relative_to(PLUGIN_ROOT)}:{n}")
    assert not hits, f"outdated skill name `amplifygen3` found (use `aws-amplify`): {hits}"


def test_skip_markers_match_how_aws_amplify_classifies_projects() -> None:
    text = _read(GATE)
    skip = text[text.index("## Skip the gate"):text.index("## The gate")]
    handoff = skip[:skip.index("These two cases do not skip the gate")]
    for marker in ("amplify.jsonc", "amplify/backend.ts", "@aws-amplify/backend", "amplify_outputs.json", "amplify.yml"):
        assert f"`{marker}`" in handoff, f"{marker} must skip the gate"
    for gen1 in ("amplify/.config/", "aws-exports.js"):
        assert gen1 not in handoff, f"Gen 1 marker {gen1} must not hand off"
        assert gen1 in text[text.index("**2. Nothing rules it out.**"):], f"Gen 1 marker {gen1} must fail check 2"
    assert "`@aws-amplify/*`" not in handoff, "a bare Amplify library must not skip check 2"
    assert "Only an Amplify library" in skip and "run the gate from check 1" in _flat(skip)


def test_gen1_markers_win_over_amplify_yml() -> None:
    # aws-amplify decides by first match and lists Gen 1 before `amplify.yml`, so a Gen 1 app with an
    # Amplify Hosting build spec must not be handed off.
    skip = _flat(_read(GATE)[_read(GATE).index("## Skip the gate"):_read(GATE).index("## The gate")])
    assert "`amplify.yml` with no Gen 1 marker below" in skip
    assert "even with an `amplify.yml` build spec" in skip


def test_hosting_only_iac_offers_amplify_alongside_the_existing_iac() -> None:
    text = _flat(_read(GATE))
    assert "IaC that only hosts a static site (S3, CloudFront, a deploy pipeline for them) does not fail this check" in text
    assert "creates more than static hosting" in text
    assert "Keep using my existing CDK" in text
    assert "Replace option 3 (do not add a fourth option)" in text
    assert "If unsure, treat it as more than hosting" in text
    assert "Never suggest deleting or destroying existing infrastructure" in text


def test_scheduled_reminders_still_rule_amplify_out() -> None:
    text = _flat(_read(GATE))
    assert "scheduled jobs outside the web app (for example appointment reminders sent on a schedule)" in text
    raw = _read(GATE)
    rec = raw[raw.index("## Recommend"):raw.index("## Hand off")].replace("\n> ", "\n")
    assert "no scheduled jobs or background workers" in _flat(rec), "the recommendation must name scheduled jobs as an assumption"


def test_start_building_runs_the_gate_for_build_requests() -> None:
    text = _flat(_read(START_BUILDING_MD))
    assert "When my request is to build, deploy, or host a website or web app" in text
    gate = _flat(_read(GATE))
    assert "In `start-building-for-startups` only" in gate and "Build it with AWS Amplify (recommended)" in gate
    assert "`architect-for-startups` keeps \"Deploy with AWS Amplify\"" in gate
    assert "Build it with" not in _read(ARCHITECT_MD)
