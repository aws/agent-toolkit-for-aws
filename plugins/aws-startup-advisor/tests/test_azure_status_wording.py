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
