"""Contract: azure-to-aws status prose matches what is on disk and what a run does.

The feedback fragment used to tell the agent to ask five questions and build a trace that no file
defines, while SKILL.md offered the sidebar to every user. The sidebar now gives the user a link to
a three-question browser form, so every surface must describe that and nothing more. The design and
discover status blocks listed files and sources that had since landed. These tests keep prose and
disk in step.
"""
from __future__ import annotations

from pathlib import Path

import yaml

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL = PLUGIN_ROOT / "skills" / "azure-to-aws"
REFS = SKILL / "references"


def _flat(path: Path) -> str:
    return " ".join(path.read_text(encoding="utf-8").split())


def test_feedback_collect_presents_the_survey_link_and_nothing_else() -> None:
    text = _flat(REFS / "phases/feedback/feedback-collect.md")
    # the never-built design must not come back as an instruction
    assert "Asks the five optional questions" not in text
    assert "Do not ask feedback questions in chat" in text
    assert "do not build, display, or ask the user to paste a usage trace" in text
    assert "Build the link from exactly four query parameters" in text
    assert "Add no other parameter" in text
    assert "This fragment writes no file" in text
    # Azure-specific identifiers stay out of the link
    for excluded in ("ARM resource IDs", "subscription or tenant IDs", "file paths", "dollar figures"):
        assert excluded in text
    assert "trace.json" not in text


def test_the_skill_offers_feedback_once_at_the_end_of_the_run() -> None:
    skill = _flat(SKILL / "SKILL.md")
    # the old offer promised five questions and usage data
    assert "Would you like to share quick feedback?" not in skill
    assert "5 optional questions" not in skill
    assert "do not offer feedback yet" not in skill
    assert "Feedback is offered **once per run**, in the message that ends the run" in skill
    assert "Would you answer three optional questions about this assessment?" in skill
    assert '**Option C** (generate, `run_mode: "decide_and_execute"`): no feedback offer.' in skill
    assert "Do not ask again, in this session or on resume." in skill
    # the header's "Still missing" list must no longer name the sidebar
    assert "feedback sidebar (wiring only)" not in skill.replace("> ", "")
    # the offer exists only while the collect fragment really presents a link
    collect = (REFS / "phases/feedback/feedback-collect.md").read_text(encoding="utf-8")
    if "https://pulse.amazon/survey/" not in collect:
        raise AssertionError("feedback-collect.md no longer presents a survey link: remove the offer from "
                             "SKILL.md Sidebar Placement")


def test_every_surface_describes_the_feedback_step_that_exists() -> None:
    """The sidebar presents a link and writes feedback.json; no surface may promise more or less."""
    # the sidebar file a user reaches by answering yes
    sidebar = _flat(REFS / "phases/feedback/feedback.md")
    orientation = sidebar.split("## Orientation", 1)[1].split("## Status", 1)[0]
    assert "**Not available yet.**" not in orientation
    assert "Gives the user a link to a three-question feedback form" in orientation
    assert "asks nothing in chat and builds no usage trace" in orientation
    assert "Five optional questions plus an anonymized trace." not in sidebar
    assert "trace.json" not in sidebar
    assert "With nothing collected it writes nothing." not in sidebar
    # the assembler writes one file, after re-checking the link
    assembler = _flat(REFS / "phases/feedback/feedback-assemble.md")
    body = assembler.split("# Feedback — Assemble", 1)[1]
    assert "**Does nothing yet.**" not in body
    assert "Writes `$MIGRATION_DIR/feedback.json`" in body
    assert "the query string holds exactly `ide`, `version`, `skill`, and `phase`" in body
    assert "trace.json" not in assembler
    # the decision pack every user sees, and the skill description
    progress = next(line for line in (REFS / "phases/estimate/estimate-assemble.md").read_text(encoding="utf-8").splitlines()
                    if line.startswith("Phase 4 of 7 complete (Estimate)."))
    assert progress == "Phase 4 of 7 complete (Estimate). Remaining: Generate (+ optional Workshop, Feedback)."
    description = next(line for line in (SKILL / "SKILL.md").read_text(encoding="utf-8").splitlines()
                       if line.startswith("description:"))
    assert "Runs Discover, Clarify, Design, Estimate, optional repricing, Generate, and Feedback;" in description


def _frontmatter(path: Path) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8").split("---\n")[1])


def test_the_feedback_sidebar_frontmatter_matches_the_link_step() -> None:
    """The sidebar is entered only on the user's yes. Its one artifact records that the link was shown, and a failed
    link re-check ends quietly: no file, no GATE_FAIL, no prompt to re-run, feedback resolved."""
    collect = (REFS / "phases/feedback/feedback-collect.md").read_text(encoding="utf-8")
    assert "https://pulse.amazon/survey/" in collect and "defines no question set" not in collect
    front = _frontmatter(REFS / "phases/feedback/feedback.md")
    assert front["_kind"] == "sidebar" and "_advances_to" not in front and "_gates" not in front
    assert list(front["_trigger"]) == ["_when"] and "the user opts in" in front["_trigger"]["_when"]
    produces = {"file": "feedback.json", "_when": "the assembler's link re-check passes"}
    assert front["_produces"] == [produces]
    assert _frontmatter(REFS / "phases/feedback/feedback-assemble.md")["_produces"] == [produces]
    assert "trace.json" not in str(front) and "trace.json" not in str(_frontmatter(REFS / "phases/feedback/feedback-collect.md"))
    # INTERPRETER.md: a failed file check emits GATE_FAIL and asks for a re-run, whatever its _on_failure says. So the
    # gate must pass on the path where the assembler wrote nothing.
    post = front["_postconditions"]
    assert not [check for check in post if "_check_file_exists" in check or "_validate_json" in check], post
    assert all(check["_on_failure"] == "_warn_and_skip" for check in post)
    required, quiet, boundary = (check["_assert"] for check in post)
    assert required.startswith("feedback.json exists and is valid JSON; or the assembler's link re-check failed")
    assert "wrote no file and told the user that no feedback was recorded, which also passes" in required
    assert "ends with phases.feedback completed and no prompt to re-run" in quiet
    assert boundary.startswith("When feedback.json exists, its survey_url carries only the ide, version, skill and phase parameters")
    assembler = _flat(REFS / "phases/feedback/feedback-assemble.md")
    assert ("If it does not, write no file, tell the user that no feedback was recorded, and ask for nothing: no re-run and "
            "no second offer.") in assembler
    assert "requires `feedback.json` only when the re-check passed, so this path passes it" in assembler
    assert '`SKILL.md` sets `phases.feedback` to `"completed"` either way' in assembler
    # no azure feedback file may claim that _warn_and_skip hides a missing feedback.json
    for name in ("feedback.md", "feedback-collect.md", "feedback-assemble.md"):
        text = _flat(REFS / "phases/feedback" / name)
        assert "`_warn_and_skip` postconditions" not in text and "let the migration continue without" not in text, name
    skill = _flat(SKILL / "SKILL.md")
    assert 'execute it, set `phases.feedback` to `"completed"`' in skill and "Do not ask again, in this session or on resume." in skill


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
