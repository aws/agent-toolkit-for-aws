"""Each host runs the assessment's AI report builder in its main window, and no worker spec asks for the tables, the AI risks group or the AI terms by hand."""
from __future__ import annotations

from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parent.parent / "skills"
COMMAND = 'python3 "<BMA_BASE>/scripts/report-ai.py" host-section "$MIGRATION_DIR"'
DECISION_COMMAND = COMMAND + " --decision"
# Per host that writes decision-report.html: the Decision gate file its main window follows. azure-to-aws writes no decision-report.html.
DECISION_GATES = {"gcp-to-aws": "references/phases/estimate/estimate.md", "heroku-to-aws": "references/phases/estimate/estimate-assemble.md"}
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
    allowed = {main, "references/shared/validate-migration-report.md"} | ({DECISION_GATES[host]} if host in DECISION_GATES else set())
    assert set(mentions) <= allowed and main in mentions, mentions
    text = _text(host, main)
    assert text.count(COMMAND) == 1 and DECISION_COMMAND not in text
    assert step in text and text.index(step) < text.index(COMMAND), "the command must sit in the main-window step"
    line = next(l for l in text.splitlines() if COMMAND in l)
    assert "`status` other than `deferred`" in line or "the assessment route" in line
    assert "you do not edit the HTML" in line and "A non-zero exit means the block was not inserted" in line and "fails the report" in line
    assert 'The same command adds the unranked "AI migration risks" group at the end of `exec-risks`' in line and "`appendix-glossary`" in line
    assert "After any later change to the report, run the command again before the validator" in line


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


@pytest.mark.parametrize("host", sorted(DECISION_GATES))
def test_the_decision_gate_adds_the_ai_risks_group_in_the_main_window_before_it_validates(host: str) -> None:
    text = _text(host, DECISION_GATES[host])
    assert text.count(DECISION_COMMAND) == 1 and text.count("host-section") == 1
    line = next(l for l in text.splitlines() if DECISION_COMMAND in l)
    assert "`status` other than `deferred`" in line and "in this window" in line and "you do not edit the HTML" in line
    assert "A non-zero exit means the group was not added" in line and "fails the decision report" in line
    step = text.index("**Render the decision pack:**")
    written = text.index("decision-report.html", step)
    assert step < written < text.index(DECISION_COMMAND) < text.index("validate-migration-report.py", step)
    assert "worker" not in line.lower()


def test_azure_writes_no_decision_report_so_its_estimate_files_do_not_run_the_builder() -> None:
    estimate = sorted((SKILLS / "azure-to-aws/references/phases/estimate").glob("*.md"))
    assert estimate and all("host-section" not in path.read_text(encoding="utf-8") for path in estimate)
    assert "The full HTML `decision-report.html` twin is deferred" in _text("azure-to-aws", "references/phases/estimate/estimate-assemble.md")


@pytest.mark.parametrize("host", sorted(HOSTS))
def test_no_other_file_runs_the_builder_and_the_vendored_rules_carry_no_command(host: str) -> None:
    for path in sorted((SKILLS / host).rglob("*.md")):
        rel, text = str(path.relative_to(SKILLS / host)), path.read_text(encoding="utf-8")
        if rel in (HOSTS[host][0], DECISION_GATES.get(host), "references/shared/validate-migration-report.md"):
            continue
        assert "host-section" not in text and "report-ai.py" not in text, rel
    for rel in ("references/vendored/report/report-decision-core.md", "references/vendored/report/report-appendix-skeleton.md"):
        assert "--decision" not in _text(host, rel)


def test_the_shared_rules_leave_the_ai_risks_group_and_the_ai_terms_to_the_builder() -> None:
    risks = (SKILLS / "shared/report/report-decision-core.md").read_text(encoding="utf-8").split("## Top Risks (`exec-risks`)")[1].split("\n## ")[0]
    assert 'adds an unranked "AI migration risks" group at the end of this section, in both report modes' in risks
    assert "Never write or edit that group" in risks and "The table above and its rules are unchanged" in risks and "main window" in risks
    assert "Table columns: Risk · **Impact** · **Likelihood** · Mitigation" in risks
    terms = (SKILLS / "shared/report/report-appendix-skeleton.md").read_text(encoding="utf-8").split("### Appendix J — Glossary")[1].split("\n## ")[0]
    assert 'appends an "AI terms used in this report" table after yours' in terms and "your table does not define" in terms
    assert "Never write or edit that table" in terms and "Your own table still needs its three rows" in terms and "main window" in terms
    assert "Include only terms that appear in the report" in terms
    for text in (risks, terms):
        assert "host-section" not in text and "report-ai.py" not in text


def test_the_assessment_doc_describes_the_three_blocks_and_the_decision_flag() -> None:
    doc = (SKILLS / "bedrock-migration-assessment/references/phases/report/report-ai.md").read_text(encoding="utf-8").split("## Host reports: the AI blocks")[1]
    for needle in ("host-section <the host's $MIGRATION_DIR> [--decision]", "| AI migration risks | `exec-risks` |", "| AI glossary | `appendix-glossary` |",
                   "`no_section`", "run the command again after every change, before the validator", "into `decision-report.html`",
                   "without the capability-catalog gaps", "only when `ai-handoff.json` records it",
                   "The host's validator also reads the blocks' text with its readability and executive-vocabulary checks",
                   "Do not edit the block: the next run puts the words back", "redo the phase that wrote that file", "run the host's handoff accept step again"):
        assert needle in doc, needle
    whole = (SKILLS / "bedrock-migration-assessment/references/phases/report/report-ai.md").read_text(encoding="utf-8")
    assert "writes only the AI appendix block" not in whole and "the AI migration risks group and the AI glossary terms) into the host's report" in whole
@pytest.mark.parametrize("host, rel", sorted([(host, HOSTS[host][0]) for host in HOSTS] + list(DECISION_GATES.items())))
def test_each_main_window_file_says_where_a_block_sentence_that_fails_a_text_check_is_fixed(host: str, rel: str) -> None:
    """The block's words come from the assessment's files; editing the block fails its hash and a rerun restores the words."""
    line = next(l for l in _text(host, rel).splitlines() if "When a readability or executive-vocabulary failure quotes words inside" in l)
    assert "host-section" in line and "because the next run puts the words back" in line and "`aws-design-ai.json`" in line
    assert "redo the phase that wrote that file with the sentence reworded" in line and "run the handoff's `accept` step again (`references/shared/ai-handoff.md`)" in line
    assert ("`generation-ai.json`" in line) == (rel == HOSTS[host][0])
