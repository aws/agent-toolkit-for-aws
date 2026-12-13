"""Pins the feedback survey link and where the migration skills offer it.

The feedback form is a three-question browser survey. Each skill links to it
with four hidden fields and offers it once, in the message that ends the run.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILLS = PLUGIN_ROOT / "skills"

SURVEY_ID = "ELMYRYSZ"
RETIRED_SURVEY_ID = "MY0ZY7UA"

# The file in each skill that builds the link the user sees.
LINK_FILES = {
    "azure-to-aws": "references/phases/feedback/feedback-collect.md",
    "gcp-to-aws": "references/phases/feedback/feedback.md",
    "heroku-to-aws": "references/phases/feedback/feedback-collect.md",
    "render-to-aws": "references/phases/feedback/feedback-collect.md",
}

SURVEY_URL = re.compile(r"https://pulse\.amazon/survey/([A-Z0-9]+)(\?[^\s\"`]*)?")


def _read(skill: str, relative: str) -> str:
    return (SKILLS / skill / relative).read_text(encoding="utf-8")


def _feedback_text(skill: str) -> str:
    folder = SKILLS / skill / "references/phases/feedback"
    return "\n".join(path.read_text(encoding="utf-8") for path in sorted(folder.glob("*.md")))


@pytest.mark.parametrize("skill", sorted(LINK_FILES))
def test_every_survey_link_uses_the_current_form_and_four_hidden_fields(skill: str) -> None:
    text = _read(skill, LINK_FILES[skill])
    links = [match for match in SURVEY_URL.finditer(text)]
    assert links, f"{skill}: no survey link in {LINK_FILES[skill]}"
    for match in links:
        assert match.group(1) == SURVEY_ID, match.group(0)
        query = (match.group(2) or "").lstrip("?")
        names = [pair.split("=", 1)[0] for pair in query.split("&") if pair]
        assert names == ["ide", "version", "skill", "phase"], match.group(0)
        assert f"skill={skill}" in query, match.group(0)


def test_the_retired_survey_is_not_linked_anywhere_in_the_skills() -> None:
    offenders = [
        str(path.relative_to(PLUGIN_ROOT))
        for path in SKILLS.rglob("*.md")
        if RETIRED_SURVEY_ID in path.read_text(encoding="utf-8", errors="ignore")
    ]
    assert offenders == []


@pytest.mark.parametrize("skill", sorted(LINK_FILES))
def test_feedback_asks_nothing_in_chat_and_builds_no_trace(skill: str) -> None:
    text = _feedback_text(skill)
    assert "trace.json" not in text
    assert "trace_included" not in text
    link_file = _read(skill, LINK_FILES[skill])
    assert "Do not ask feedback questions in chat" in link_file
    assert "three optional questions" in link_file
    # The old offers promised five questions and a pasted trace.
    assert "5 quick questions" not in text
    assert "Migration trace (optional)" not in text


def test_gcp_feedback_trace_builder_is_gone() -> None:
    assert not (SKILLS / "gcp-to-aws/references/phases/feedback/feedback-trace.md").exists()
    assert "feedback-trace.md" not in _read("gcp-to-aws", "SKILL.md")


@pytest.mark.parametrize("skill", sorted(LINK_FILES))
def test_the_offer_is_three_questions_and_never_mentions_usage_data(skill: str) -> None:
    entry = _read(skill, "SKILL.md")
    assert "three optional questions" in entry
    assert "5 optional questions" not in entry
    assert "anonymized usage data" not in entry


def test_gcp_offers_feedback_once_at_the_end_of_the_run() -> None:
    entry = _read("gcp-to-aws", "SKILL.md")
    assert "Offer feedback **once per run**, in the message that ends the run" in entry
    assert "**After Discover**: No feedback offer." in entry
    assert "**After gate C** (continuing to Generate), no feedback offer." in entry
    assert "Wait until after the Estimate phase" not in entry
    assert "two chances" not in entry
    estimate = _read("gcp-to-aws", "references/phases/estimate/estimate.md")
    assert "Do not offer feedback here" in estimate
    assert "post-gate feedback checkpoint" not in estimate


def test_heroku_offers_feedback_once_at_the_end_of_the_run() -> None:
    entry = _read("heroku-to-aws", "SKILL.md")
    assert "Feedback is offered **once per run**, in the message that ends the run" in entry
    assert '**Choice C** (`run_mode: "decide_and_execute"`): no feedback offer.' in entry
    assert "[A] Yes, share feedback" not in entry
    estimate = _read("heroku-to-aws", "references/phases/estimate/estimate-assemble.md")
    assert "no feedback offer here; it comes after Generate" in estimate


def test_gcp_state_machine_does_not_close_feedback_before_the_generate_offer() -> None:
    entry = _read("gcp-to-aws", "SKILL.md")
    row = next(line for line in entry.splitlines()
               if '`phases.generate == "completed"` AND `phases.feedback == "pending"`' in line)
    assert "On resume only" in row
    assert "the Generate completion message already carried the feedback offer" in row
    generate = _read("gcp-to-aws", "references/phases/generate/generate.md")
    assert generate.count("the last line of the completion message, after the web-handoff block") == 2


def test_agent_advisor_does_not_make_the_gcp_feedback_offer() -> None:
    """agent-advisor runs gcp-to-aws's estimate.md and generate.md inside its own session."""
    constraints = _read("agent-advisor", "references/phases/migration-plan/migration-plan-gcp-constraints.md")
    flat = " ".join(constraints.split())
    assert "do not make that offer in either place" in flat
    assert "the close in `estimate.md`" in flat and "the completion message in `generate.md`" in flat
    # the old text described two prompts that no longer exist
    assert "at both sidebars" not in flat
    assert "`discover.md` and `estimate.md` each offer a feedback prompt" not in flat


# --------------------------------------------------------------------------- review round: order of the close, and the gcp version source
_SKILLS_ROOT = Path(__file__).resolve().parent.parent / "skills"
_LAST_LINE = "as the last line of the message: after the web-handoff block below when that block is shown, otherwise after the close sentence"


def _text(rel: str) -> str:
    return (_SKILLS_ROOT / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize(("close", "skill_md", "fold"), [
    ("azure-to-aws/references/phases/estimate/estimate.md", "azure-to-aws/SKILL.md",
     "make it the last line of that message, after the web-handoff block when `estimate.md` shows it"),
    ("gcp-to-aws/references/phases/estimate/estimate.md", "gcp-to-aws/SKILL.md",
     "Make it the last line of that message, after the web-handoff block when `estimate.md` shows it."),
    ("heroku-to-aws/references/phases/estimate/estimate-assemble.md", "heroku-to-aws/SKILL.md",
     "make it the last line of that message, after the web-handoff block when `estimate-assemble.md` shows it"),
], ids=["azure", "gcp", "heroku"])
def test_the_done_for_now_offer_comes_after_the_web_handoff_block(close: str, skill_md: str, fold: str) -> None:
    """What's next ends by asking the user to reply, and any reply that is not a yes closes the offer, so the offer
    must be the last thing in the message, not a line above the web-handoff block."""
    text = _text(close)
    (step,) = [line for line in text.splitlines() if "Make the one-line feedback offer per `SKILL.md`" in line
               or "make the one-line feedback offer per `SKILL.md`" in line]
    assert _LAST_LINE in step, step
    assert "as the last line of the close." not in text
    # the step that places the offer is written before the block it must follow
    assert text.index(_LAST_LINE) < text.index("Web-handoff — only when") < text.index("**💬 What's next**")
    assert fold in " ".join(_text(skill_md).split())
    # Generate's completion message already had this order
    assert _text("gcp-to-aws/references/phases/generate/generate.md").count(
        "the last line of the completion message, after the web-handoff block") == 2


def test_gcp_names_a_version_manifest_for_every_ide_value() -> None:
    text = _text("gcp-to-aws/references/phases/feedback/feedback.md")
    ide = text[text.index("### `ide`"):text.index("### `version`")]
    version = text[text.index("### `version`"):text.index("### `skill`")]
    values = set(re.findall(r"set `ide` to `([a-z-]+)`", ide, flags=re.I))
    assert values == {"claude-code", "cursor", "kiro", "unknown"}
    assert ("- **Claude Code, Kiro, and `unknown`**: Read `.claude-plugin/plugin.json` → `version` field "
            "(relative to the plugin install root).") in version
    assert "- **Cursor**: Read `.cursor-plugin/plugin.json` → `version` field (relative to the plugin install root)." in version
    assert "- **Fallback**: If the manifest cannot be read, set `version` to `0.0.0`." in version
