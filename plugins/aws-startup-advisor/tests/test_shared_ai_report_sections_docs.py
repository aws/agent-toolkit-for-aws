"""Each host runs the assessment's AI appendix builder in its main window, and no worker spec asks for the tables by hand."""
from __future__ import annotations

from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "skills"
COMMAND = 'python3 "<BMA_BASE>/scripts/report-ai.py" host-section "$MIGRATION_DIR"'
# Per host: the file its main window follows after the report worker returns, the heading of that main-window step, and the worker's report spec.
HOSTS = {
    "gcp-to-aws": ("references/phases/generate/generate-report.md", "## Step C: Post-write validation (MAIN WINDOW",
                   "references/phases/generate/generate-artifacts-report.md"),
    "heroku-to-aws": ("references/phases/generate/generate.md", "runs the additional checks in the MAIN window", "references/phases/generate/generate-report.md"),
    "azure-to-aws": ("references/phases/generate/generate.md", "7. **Integration check — MAIN WINDOW", "references/phases/generate/generate-artifacts-report.md"),
}


def _text(host: str, rel: str) -> str:
    return (SKILLS / host / rel).read_text(encoding="utf-8")


@pytest.mark.parametrize("host", sorted(HOSTS))
def test_only_the_main_window_file_runs_the_builder(host: str) -> None:
    main, step, _ = HOSTS[host]
    mentions = {str(path.relative_to(SKILLS / host)): path.read_text(encoding="utf-8").count("host-section")
                for path in sorted((SKILLS / host).rglob("*.md")) if "host-section" in path.read_text(encoding="utf-8")}
    assert set(mentions) <= {main, "references/shared/validate-migration-report.md"} and main in mentions, mentions
    text = _text(host, main)
    assert text.count(COMMAND) == 1
    assert step in text and text.index(step) < text.index(COMMAND), "the command must sit in the main-window step"
    line = next(l for l in text.splitlines() if COMMAND in l)
    assert "`status` other than `deferred`" in line or "the assessment route" in line
    assert "you do not edit the HTML" in line and "A non-zero exit means the block was not inserted" in line and "fails the report" in line


@pytest.mark.parametrize("host", sorted(HOSTS))
def test_the_command_runs_after_the_integration_report_and_before_the_report_validator(host: str) -> None:
    main, step, _ = HOSTS[host]
    text = _text(host, main)
    start = text.index(step)
    assert text.index("integration-validation.py", start) < text.index(COMMAND, start)
    after = text[text.index(COMMAND, start):]
    assert "validate-migration-report" in after or "report validator" in after


@pytest.mark.parametrize("host", sorted(HOSTS))
def test_the_worker_spec_leaves_the_tables_to_the_main_window(host: str) -> None:
    spec = _text(host, HOSTS[host][2])
    row = next(line for line in spec.splitlines() if line.startswith("| ⟨ai_appendix_spec⟩"))
    assert "main window" in row and "report-ai.py" not in spec, row
    assert "main window inserts" in spec


def test_azure_runs_the_report_validator_only_after_the_block_on_the_assessment_route() -> None:
    """An inline host follows the report fragment with a shell; its validator step must not run before step 7 inserts the block."""
    spec = _text("azure-to-aws", HOSTS["azure-to-aws"][2]).split("## Step 5: Validate the rendered report", 1)[1].split("\n## ", 1)[0]
    note = "**Assessment route (`ai-handoff.json` exists):** do not run the validator in this step."
    assert spec.count(note) == 1 and spec.index(note) < spec.index("validate-migration-report.py")
    assert "`generate.md` § Step: Run the phase, step 7" in spec.split(note, 1)[1].split("\n\n", 1)[0]
    main = _text("azure-to-aws", HOSTS["azure-to-aws"][0])
    after = " ".join(main[main.index(COMMAND):].split())
    assert "the first and only run on it, where Step 5 leaves it to this step" in after
    assert after.index("run the report validator with the arguments of `generate-artifacts-report.md` Step 5") < after.index("8. **Startup-program check")


def test_the_shared_skeleton_says_the_tables_are_never_written_by_hand() -> None:
    section = (SKILLS / "shared/report/report-appendix-skeleton.md").read_text(encoding="utf-8").split("### Appendix D — AI Migration")[1].split("### Appendix E")[0]
    assert "never write the model mapping, cost or workload tables by hand" in section and "main window" in section
    assert "fails an edited or out-of-date one" in section and "⟨ai_appendix_spec⟩" in section


def test_render_to_aws_does_not_run_the_builder() -> None:
    hits = [str(path) for path in sorted((SKILLS / "render-to-aws").rglob("*.md"))
            if "report-ai.py" in path.read_text(encoding="utf-8") or "host-section" in path.read_text(encoding="utf-8")]
    assert hits == []
