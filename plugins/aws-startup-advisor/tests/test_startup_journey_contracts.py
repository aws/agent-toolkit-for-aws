"""Contract: the startup journey that architect-for-startups and start-building-for-startups show.

Adapted from the AWS App Monetization team's startup-journey proposal. The journey's text lives once in
skills/shared/journey/ and is vendored into both skills (tools/sync-vendored.py keeps the copies identical).
These checks pin what the proposal left open for this plugin: the Monetize step names the in-plugin
monetize-for-startups skill, the journey never repeats App Monetization's pitch, and each skill keeps the
rules that stop the journey from crowding a picker question or a single-service answer.
"""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
JOURNEY = SKILLS / "shared" / "journey" / "startup-journey.md"
ARCHITECT_MD = SKILLS / "architect-for-startups" / "SKILL.md"
START_BUILDING_MD = SKILLS / "start-building-for-startups" / "SKILL.md"
JOURNEY_LINK = "references/vendored/journey/startup-journey.md"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _flat(text: str) -> str:
    return " ".join(text.split())


def test_monetize_step_names_the_plugin_skill() -> None:
    text = _read(JOURNEY)
    row = next(line for line in text.splitlines() if "**Monetize**" in line and line.startswith("|"))
    assert "`monetize-for-startups`" in row
    assert "`monetize`" not in text, "the external skill's old name would stop matching once it ships as aws-app-monetization"


def test_journey_leaves_the_pitch_to_the_suggestion() -> None:
    text = _flat(_read(JOURNEY))
    assert "name the Monetize step without describing AWS App Monetization" in text
    assert "AWS App Monetization is an AWS service" not in text


def test_start_building_shows_the_journey_outside_picker_turns() -> None:
    text = _read(START_BUILDING_MD)
    assert "### Journey Message" in text and JOURNEY_LINK in text
    assert "never in a picker-question turn" in _flat(text)


def test_architect_adds_where_this_fits_except_for_single_service_picks() -> None:
    text = _flat(_read(ARCHITECT_MD))
    assert "7. **Where this fits**" in text and JOURNEY_LINK in text
    assert "skip it for a single-service pick" in text
