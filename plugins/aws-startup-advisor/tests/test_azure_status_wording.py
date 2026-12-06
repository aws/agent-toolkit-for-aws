"""Contract: azure-to-aws status prose matches what is on disk and what a run does.

The feedback fragment used to tell the agent to ask five questions and build a trace that no file
defines, while SKILL.md offered the sidebar to every user. The design and discover status blocks
listed files and sources that had since landed. These tests keep prose and disk in step.
"""
from __future__ import annotations

from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL = PLUGIN_ROOT / "skills" / "azure-to-aws"
REFS = SKILL / "references"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_feedback_collect_does_not_claim_questions_it_does_not_define() -> None:
    text = _flat(REFS / "phases/feedback/feedback-collect.md")
    assert "Asks the five optional questions" not in text
    assert "defines no question set and no trace builder" in text
    assert "ask nothing" in text and "write neither `feedback.json` nor `trace.json`" in text
    assert "Do not improvise questions" in text


def test_the_skill_does_not_offer_a_feedback_sidebar_that_collects_nothing() -> None:
    skill = _flat(SKILL / "SKILL.md")
    assert "Would you like to share quick feedback?" not in skill
    assert "do not offer feedback yet" in skill
    assert 'Set `phases.feedback` to `"completed"` and continue' in skill
    # the header already says the sidebar is wiring only; the placement rule must agree with it
    assert "feedback sidebar (wiring only)" in skill.replace("> ", "")
    # the offer returns when the collect fragment carries its questions
    collect = (REFS / "phases/feedback/feedback-collect.md").read_text(encoding="utf-8")
    if "defines no question set" not in collect:
        raise AssertionError("feedback-collect.md now defines questions: restore the offer in SKILL.md Sidebar Placement")


def test_no_other_surface_describes_a_working_feedback_step() -> None:
    """While the collect fragment is wiring only, nothing a user or the agent reads may promise feedback."""
    collect = (REFS / "phases/feedback/feedback-collect.md").read_text(encoding="utf-8")
    if "defines no question set" not in collect:
        raise AssertionError("feedback-collect.md now defines questions: restore Feedback in the description, the "
                             "Estimate progress line, feedback.md Orientation and the assembler")
    # the sidebar file a user reaches by asking for feedback
    sidebar = _flat(REFS / "phases/feedback/feedback.md")
    orientation = sidebar.split("## Orientation", 1)[1].split("## Status", 1)[0]
    assert orientation.startswith(" **Not available yet.**")
    assert "says so, asks nothing, and writes no file" in orientation
    assert "Five optional questions plus an anonymized trace." not in sidebar
    assert "With nothing collected it writes nothing." in sidebar
    # the assembler is a no-op, and says what it will do only as a later intent
    assembler = _flat(REFS / "phases/feedback/feedback-assemble.md")
    body = assembler.split("# Feedback — Assemble", 1)[1]
    assert "**Does nothing yet.**" in body
    assert "write neither `feedback.json` nor `trace.json`" in body
    assert "Finalizes `feedback.json` and `trace.json`" not in assembler
    assert "is meant to finalize `feedback.json` and `trace.json`" in body
    # the decision pack every user sees, and the skill description
    progress = next(line for line in (REFS / "phases/estimate/estimate-assemble.md").read_text(encoding="utf-8").splitlines()
                    if line.startswith("Phase 4 of 7 complete (Estimate)."))
    assert progress == "Phase 4 of 7 complete (Estimate). Remaining: Generate (+ optional Workshop)."
    description = next(line for line in (SKILL / "SKILL.md").read_text(encoding="utf-8").splitlines()
                       if line.startswith("description:"))
    assert "Feedback" not in description and "feedback" not in description
    assert "Runs Discover, Clarify, Design, Estimate, optional repricing, and Generate;" in description


def test_design_status_names_every_rubric_file_on_disk() -> None:
    status = _flat(REFS / "phases/design/design.md").split("## Status — build step 5", 1)[1]
    on_disk = {p.name for p in (REFS / "design-refs").glob("*.md") if p.name != "index.md"}
    assert "specialist-gates.md" in on_disk
    missing = sorted(name for name in on_disk if f"`{name}`" not in status)
    assert not missing, f"design.md Status omits rubric files that exist: {missing}"
    # files it says are still to come must really be absent
    for name in ("licensing.md", "gpu-hpc.md", "patterns.md"):
        assert f"`{name}`" in status
        assert name not in on_disk, f"{name} landed: remove it from the 'still to come' list"


def test_discover_status_lists_rdfa_as_done() -> None:
    text = (REFS / "phases/discover/discover.md").read_text(encoding="utf-8")
    heading = next(line for line in text.splitlines() if line.startswith("## Status — Terraform"))
    assert "RDfA" in heading
    row = next(line for line in text.splitlines() if line.startswith("|") and "RDfA archive parsing is real" in line)
    assert row.startswith("| done "), row
    assert (REFS / "phases/discover/discover-rdfa.md").is_file()
