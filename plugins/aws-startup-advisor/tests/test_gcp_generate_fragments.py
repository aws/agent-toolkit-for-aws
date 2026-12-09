"""gcp-to-aws Generate dispatches its file-writing work to `rw` workers.

One worker runs generate.md's DSL fragments and the docs assembler. A second one, dispatched
from generate-report.md, writes the HTML report. Neither has a shell, so every command
(validators, terraform, the report checks, the open-in-browser step, the web-handoff writer)
must sit in a named main-window step of generate.md or generate-report.md, and the consent
guard, dirty-state tracking and completion gates must stay in generate.md.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

import yaml

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL = PLUGIN_ROOT / "skills/gcp-to-aws"
REFS = SKILL / "references"
GENERATE = REFS / "phases/generate/generate.md"

FRAGMENTS = [
    ("plan-infra", "phases/generate/generate-infra.md"),
    ("plan-billing", "phases/generate/generate-billing.md"),
    ("artifacts-infra", "phases/generate/generate-artifacts-infra.md"),
    ("artifacts-scripts", "phases/generate/generate-artifacts-scripts.md"),
    ("startup-programs", "phases/generate/generate-startup-programs.md"),
    ("artifacts-billing", "phases/generate/generate-artifacts-billing.md"),
]
ASSEMBLER = "phases/generate/generate-artifacts-docs.md"
REPORT_UNIT = REFS / "phases/generate/generate-report.md"
REPORT_FILE = REFS / "phases/generate/generate-artifacts-report.md"

# Text that tells the reader to run a command. A dispatched unit must contain none of it.
COMMAND_MARKERS = (
    "python3 ",
    "run `scripts/",
    "post-writing validation context",
    "validate-terraform-report.py",
    "validate-migration-report.py",
    "validate-migration-artifacts.py",
    "emit-plan-json.py",
    "validate-startup-program-artifacts.py",
    'integration-validation.py" write',
)

# Every command the phase runs, each of which must first appear under a main-window step.
MAIN_WINDOW_COMMANDS = (
    "shared/validate-artifacts.md",
    "`tf-best-practices` skill for the post-writing validation context",
    "validate-terraform-report.py",
    "$PLUGIN_ROOT/scripts/validate-migration-report.py",
    'integration-validation.py" write',
    "validate-migration-artifacts.py",
    "emit-plan-json.py",
    "validate-startup-program-artifacts.py",
)


def _split(path: Path) -> tuple[dict, str]:
    text = path.read_text(encoding="utf-8")
    assert text.startswith("---\n"), path
    end = text.index("\n---\n", 4)
    return yaml.safe_load(text[4:end]), text[end + 5:]


def test_generate_dispatches_the_artifact_work_to_an_rw_worker() -> None:
    fm, _ = _split(GENERATE)
    assert fm["_exec"] == {"_agent": "rw"} and fm["_interactive"] is False
    assert [(f["_id"], f["_file"]) for f in fm["_fragments"]] == FRAGMENTS
    assert fm["_assemble"]["_file"] == ASSEMBLER
    for _, rel in [*FRAGMENTS, ("assembler", ASSEMBLER)]:
        assert (REFS / rel).is_file(), rel
    files = [f["_file"] for f in fm["_fragments"]] + [fm["_assemble"]["_file"]]
    assert not any("generate-artifacts-report.md" in f or "generate-report.md" in f for f in files), (
        "the HTML report has its own worker, dispatched from generate-report.md")
    for fid, rel in FRAGMENTS:
        unit, _ = _split(REFS / rel)
        assert unit["_fragment"] == fid and unit["_of_phase"] == "generate", rel
    unit, _ = _split(REFS / ASSEMBLER)
    assert unit["_of_phase"] == "generate" and unit["_produces"] == ["MIGRATION_GUIDE.md", "README.md"]


def test_no_dispatched_unit_is_told_to_run_a_command() -> None:
    for rel in [f for _, f in FRAGMENTS] + [ASSEMBLER]:
        text = (REFS / rel).read_text(encoding="utf-8")
        found = [m for m in COMMAND_MARKERS if m in text]
        assert not found, f"{rel} runs in the rw worker but tells it to run {found}"


def test_every_command_has_a_named_main_window_step() -> None:
    _, body = _split(GENERATE)
    for command in MAIN_WINDOW_COMMANDS:
        at = body.index(command)
        headings = re.findall(r"^(#{2,3} .+)$", body[:at], flags=re.M)
        assert headings, command
        heading = headings[-1]
        assert "MAIN WINDOW" in heading or heading == "## Phase Completion", (command, heading)


def test_consent_guard_dirty_state_and_completion_stay_in_generate_md() -> None:
    fm, body = _split(GENERATE)
    assert "**CONSENT GUARD" in body and '`run_mode: "decide_and_execute"`' in body
    assert '"stage": "stage_1_planning"' in body and '"stage": "stage_2_artifacts"' in body
    assert "HANDOFF_OK | phase=generate" in body and "GATE_FAIL | phase=generate" in body
    pre = " ".join(p["_assert"] for p in fm["_preconditions"])
    for anchor in ("Phase 2 (Clarify) not completed", "No estimation artifacts found",
                   "_optimized_basis", "security_baseline_compliance"):
        assert anchor in pre, anchor
    # The Region availability gate is an entry gate too: it stops before dispatch, in the main window.
    (region_gate,) = [p["_assert"] for p in fm["_preconditions"] if "region-availability.json" in p["_assert"]]
    assert "`region_verdict` is `blocked`: **STOP**" in region_gate and "does not stop Generate" in region_gate
    assert "ignore it" in region_gate and "A missing file means Design ran before the check existed" in region_gate
    assert "region-availability.json" not in body
    assert all(p["_on_failure"] == "_halt_and_inform" for p in fm["_preconditions"] + fm["_postconditions"])
    post = " ".join(p["_assert"] for p in fm["_postconditions"])
    for anchor in ("generation-infra.json", "generation-billing.json", "validate-terraform-report.py",
                   "ARTIFACTS_OK", "terraform/skeleton.tf", "integration-validation.json", "MIGRATION_GUIDE.md"):
        assert anchor in post, anchor
    for anchor in ("`generate-infra.md` § Output Validation Checklist",
                   "`generate-billing.md` § Output Validation Checklist", "`terraform/baseline.tf`"):
        assert anchor in post, anchor


def test_fragment_gates_and_worker_blocked_fail_closed() -> None:
    _, body = _split(GENERATE)
    dispatch = body.split("### Dispatch (worker)", 1)[1].split("\n### ", 1)[0]
    assert "`Completion Handoff Gate` / `Phase Completion` artifact gate is fragment work" in dispatch
    blocked = next(s for s in dispatch.split("\n") if s.startswith("When it returns `WORKER_BLOCKED`"))
    assert "do NOT advance" in blocked and "GATE_FAIL | phase=generate" in blocked and "STOP" in blocked


# Outputs written after the artifact worker returns: three by the main window and the HTML report by the
# report worker. The artifact worker must never be asked to find them.
MAIN_WINDOW_OUTPUTS = {
    "validation-report.json": "§ Terraform validation",
    "artifact-validation-status.json": "§ Final infrastructure artifact checks",
    "integration-validation.json": "§ Integration Check",
    "migration-report.html": "§ HTML Report",
}
SKIP_NOTE = "the main window writes it after the worker returns, so the worker's self-check skips it"
REPORT_SKIP_NOTE = "the report worker writes it at § HTML Report after this worker returns, so this worker's self-check skips it"


def _skip_note(name: str) -> str:
    return REPORT_SKIP_NOTE if name == "migration-report.html" else SKIP_NOTE


def test_main_window_outputs_are_not_worker_obligations() -> None:
    fm, body = _split(GENERATE)
    entries = {e["file"] if isinstance(e, dict) else e: e for e in fm["_produces"]}
    for name in MAIN_WINDOW_OUTPUTS:
        assert isinstance(entries[name], dict) and _skip_note(name) in entries[name]["_when"], name
    others = [e for f, e in entries.items() if f not in MAIN_WINDOW_OUTPUTS]
    assert not any(isinstance(e, dict) and (SKIP_NOTE in e["_when"] or REPORT_SKIP_NOTE in e["_when"]) for e in others), (
        "a worker output lost its self-check")
    dispatch = body.split("### Dispatch (worker)", 1)[1].split("\n### ", 1)[0]
    for name, step in MAIN_WINDOW_OUTPUTS.items():
        assert f"`{name}` ({step})" in dispatch, name
    assert "self-check and every fragment and assembler gate do not require them" in dispatch
    assert "their absence is not a `WORKER_BLOCKED` reason" in dispatch


def test_docs_assembler_exempts_main_window_outputs_from_its_path_gates() -> None:
    _, body = _split(REFS / ASSEMBLER)
    self_check = next(s for s in body.split("\n") if s.startswith("1. **All file references are valid**"))
    gate = next(s for s in body.split("\n") if s.startswith("- Referenced artifact paths in docs exist"))
    catalog = next(s for s in body.split("\n") if s.startswith("- **Artifact catalog**"))
    for line in (self_check, gate):
        assert "exempt" in line, line
    for line in (self_check, gate, catalog):
        assert "named as written after this guide" in line, line
        for name in MAIN_WINDOW_OUTPUTS:
            assert f"`{name}`" in line, (name, line)
    # The HTML report is optional (not written on GATE_FAIL, removed or renamed on REPORT_FAIL), so the guide must
    # never list it as a file every run has.
    assert "`migration-report.html` (only when the HTML Report step writes it)" in catalog, catalog
    assert catalog.count("`migration-report.html`") == 1, catalog
    assert "report is optional output" in _split(GENERATE)[1], "generate.md no longer calls the report optional"


# --- The HTML report: a second rw worker, dispatched from generate-report.md ---

# Text that tells the reader to run a command. The report file names the validator script in a self-check
# item and a heading, so it gets its own list instead of COMMAND_MARKERS.
REPORT_COMMAND_MARKERS = ("python3 ", "integration-validation.py", "Resolve script from plugin root", "Run: `open", "xdg-open")

# Every command of the report step, each of which must first appear under a main-window step of the unit.
REPORT_MAIN_WINDOW_COMMANDS = (
    "shared/validate-artifacts.md",
    "integration-validation.py report",
    "shared/validate-migration-report.md",
    "$PLUGIN_ROOT/scripts/validate-migration-report.py",
    'open "$MIGRATION_DIR/migration-report.html"',
)


def _section(body: str, heading: str) -> str:
    return body.split(heading, 1)[1].split("\n## ", 1)[0]


def test_report_dispatch_unit_hands_only_the_report_file_to_an_rw_worker() -> None:
    fm, body = _split(REPORT_UNIT)
    assert fm["_phase"] == "generate" and fm["_exec"] == {"_agent": "rw"} and fm["_interactive"] is False
    assert fm["_assemble"] == {"_file": "phases/generate/generate-artifacts-report.md"}
    assert [e["file"] for e in fm["_produces"]] == ["migration-report.html"]
    # A dispatch unit, not a lifecycle phase: it has no gates, no fragments and advances nothing.
    for key in ("_fragments", "_preconditions", "_postconditions", "_requires_phase", "_advances_to"):
        assert key not in fm, key
    assert "This file is a dispatch unit, not a lifecycle phase" in body
    assert "generate.md owns the entry gate, the completion gate and `.phase-status.json`" in body
    unit, _ = _split(REPORT_FILE)
    assert unit == {"_assemble": "artifacts-report", "_of_phase": "generate", "_produces": ["migration-report.html"]}


def test_report_worker_file_is_not_told_to_run_a_command() -> None:
    text = REPORT_FILE.read_text(encoding="utf-8")
    found = [m for m in REPORT_COMMAND_MARKERS if m in text]
    assert not found, f"generate-artifacts-report.md runs in the rw report worker but tells it to run {found}"
    assert "## Step 5" not in text, "the open-in-browser step is a command; it belongs to generate-report.md Step D"
    # The shared skeleton and decision core resolve the validator command through this parameter row.
    row = next(s for s in text.split("\n") if s.startswith("| ⟨validator_invocation⟩"))
    assert "The command block in generate-report.md Step C, run by the main window after this unit returns" in row, row
    assert "Step 4" not in row, row


def test_no_file_on_the_report_worker_route_hands_the_worker_a_command() -> None:
    """The vendored decision core resolves its validator command through this skill's layer file, which the
    report worker loads. Both commands that layer names must be given to the main window."""
    manifest = json.loads((REFS / "phase-load-manifest.json").read_text(encoding="utf-8"))
    route = manifest["routes"]["generate: report worker"]["files"]
    assert "references/shared/report-decision-core.md" in route, route
    flat = " ".join(" ".join((SKILL / rel).read_text(encoding="utf-8").split()) for rel in route)
    assert ("Full mode: the main window runs the same command against `$MIGRATION_DIR/migration-report.html` with "
            "`--mode full` from `generate-report.md` Step C, after the report worker returns; the report worker "
            "does not run it.") in flat
    assert ("_Full mode only:_ the main window runs `scripts/validate-startup-program-artifacts.py --migration-dir "
            "$MIGRATION_DIR` (`generate-report.md` Step A and generate.md § Startup-program check); the report "
            "worker does not.") in flat
    assert "after Generate, run `scripts/validate-startup-program-artifacts.py" not in flat
    assert "### Startup-program check (MAIN WINDOW)" in GENERATE.read_text(encoding="utf-8")


def test_agent_advisor_does_not_put_the_report_file_back_in_its_main_window() -> None:
    """agent-advisor runs generate.md in its own window after loading this fragment, so the fragment must not
    name the report worker's file as a main-window load or say that file opens the browser."""
    text = (PLUGIN_ROOT / "skills/agent-advisor/references/phases/migration-plan/migration-plan-gcp-constraints.md"
            ).read_text(encoding="utf-8")
    flat = " ".join(text.split())
    assert "Always-load files in Generate" not in flat
    assert "- `generate-artifacts-report.md`" not in flat
    assert "The HTML report step (gcp-to-aws `generate.md` § HTML Report, through `generate-report.md`)" in flat
    assert "It must NOT be skipped." in flat
    assert ("The report worker reads `generate-artifacts-report.md`; the main window runs the validator and the "
            "`open` / `xdg-open` step from `generate-report.md` Steps C and D.") in flat


def test_every_report_command_has_a_named_main_window_step() -> None:
    _, body = _split(REPORT_UNIT)
    for command in REPORT_MAIN_WINDOW_COMMANDS:
        headings = re.findall(r"^(## .+)$", body[:body.index(command)], flags=re.M)
        assert headings and "(MAIN WINDOW" in headings[-1], (command, headings[-1:])
    assert re.findall(r"^## (Step .+)$", body, flags=re.M) == [
        "Step A: Artifact validation (MAIN WINDOW, before dispatch)",
        "Step B: Dispatch (worker)",
        "Step C: Post-write validation (MAIN WINDOW, after the worker returns)",
        "Step D: Open Report in Browser (MAIN WINDOW)",
    ]


def test_report_rules_sit_in_the_window_that_applies_them() -> None:
    """The validator command, its outcomes and the browser step moved to the dispatch unit; the rendering rules
    and the writer's own checks stayed in the report file."""
    _, unit = _split(REPORT_UNIT)
    step_c = _section(unit, "## Step C: Post-write validation")
    for rule in (
        "**Run automated validator (mandatory when HTML was written):**",
        "The validator is **stdlib Python only**.",
        "**not** skip validation because those tools are missing",
        '--migration-dir "$MIGRATION_DIR"',
        "Pass `--estimation-infra` / `--estimation-ai` / `--aws-design` only when those files exist in `$MIGRATION_DIR`.",
        "Use `--no-readability` only for non-customer test fixtures",
        "- On `REPORT_OK`: proceed to Step D.",
        "- On `REPORT_FAIL`: **rename** to `migration-report.incomplete.html` (default; do not delete)",
        "Do **not** claim a complete report was delivered",
    ):
        assert rule in step_c, rule
    step_d = _section(unit, "## Step D: Open Report in Browser")
    for rule in ("(macOS) or `xdg-open", "If the open command fails, fall back to presenting the full file path",
                 "file://$MIGRATION_DIR/migration-report.html"):
        assert rule in step_d, rule

    _, report = _split(REPORT_FILE)
    for rule in (
        "## Step 0: Validate Artifacts (Read Only)",
        "Load and execute `shared/validate-artifacts.md` **before** building report content.",
        "The report worker skips check 16: it is a command, and the main window ran it before the dispatch",
        "- On any `GATE_FAIL`: output failure lines to the user, **do NOT write** `migration-report.html`",
        "Pre-Write Sanity Check",
        "## Step 4: Self-Check and Post-Write Validation",
        "1. **Required section IDs**",
        "17. **Appendix self-check**",
        "`REPORT_OK` is not a substitute for this file or for",
        "run in the main window after this unit returns (generate-report.md Steps C and D)",
        "**Non-blocking:**",
    ):
        assert rule in report, rule


def test_report_dispatch_fails_closed() -> None:
    """A failed artifact check never reaches the worker, the worker cannot run a main-window step, and the
    main window validates whatever report is on disk instead of trusting the worker's status line."""
    _, unit = _split(REPORT_UNIT)
    step_a = _section(unit, "## Step A: Artifact validation")
    assert "Load and execute `shared/validate-artifacts.md`, including the command of check 16." in step_a
    gate_fail = next(s for s in step_a.split("\n") if s.startswith("- On any `GATE_FAIL`"))
    for anchor in ("do **NOT** dispatch", "do **NOT** write `migration-report.html`", "do **NOT** patch artifacts"):
        assert anchor in gate_fail, anchor

    step_b = _section(unit, "## Step B: Dispatch (worker)")
    for anchor in (
        "Phase file: references/phases/generate/generate-report.md",
        "If one exists, rename it to `migration-report.previous.html` (do not delete it), so a `migration-report.html` "
        "on disk after the worker returns was written by this dispatch.",
        "The worker skips every step marked `(MAIN WINDOW)` and runs only the `_assemble` unit.",
        "It writes only `migration-report.html`: it runs no command, prompts no one and does not touch `.phase-status.json`.",
        "In the unit's Step 0 it skips check 16, which Step A ran.",
        "ends the worker with `WORKER_BLOCKED` naming the check, and the worker writes no report",
        "When the worker returns, do not trust its status line: re-read `$MIGRATION_DIR` from disk.",
        "- `WORKER_BLOCKED`: show the user the reason the worker named, as a warning.",
        "- `migration-report.html` does not exist: tell the user the report was not written, do not run Steps C and D, "
        "return to generate.md and continue with § Final infrastructure artifact checks. The report is optional output, so this "
        "does not fail Generate.",
        "- `migration-report.html` exists, whatever the worker reported: run Step C, which decides whether it is presented.",
    ):
        assert anchor in step_b, anchor

    step_c = _section(unit, "## Step C: Post-write validation")
    # An earlier attempt's report is moved aside before the worker (or the inline run) can write a new one.
    assert step_b.index("migration-report.previous.html") < step_b.index("Dispatch a second `generic-phase-worker-rw`")
    assert step_b.index("migration-report.previous.html") < step_b.index("On a host with no sub-agent tool")
    assert step_c.lstrip().startswith("(MAIN WINDOW, after the worker returns)")
    assert "Run this step only when `migration-report.html` exists." in step_c
    assert step_c.index("`integration-validation.py report`") < step_c.index("validate-migration-report.py")
    # A failed validation is retried through the worker, once; the main window never patches the HTML itself.
    report_fail = next(s for s in step_c.split("\n") if s.startswith("- On `REPORT_FAIL`"))
    assert ("Do **not** edit the HTML in this window: the rendering rules load only in the report worker. A retry is "
            "Step B and Step C once more; if the second validation also fails, stop retrying, keep the incomplete file and "
            "the failure lines, do not run Step D, and return to generate.md, which continues with § Final infrastructure "
            "artifact checks.") in report_fail, report_fail

    # Every early exit of the report step goes on to the two main-window steps that follow it, never straight to
    # Phase Completion: only § Final infrastructure artifact checks writes artifact-validation-status.json.
    next_step = "§ Final infrastructure artifact checks"
    assert f"and return to generate.md, which continues with {next_step}." in gate_fail
    assert unit.count(f"continue with {next_step}") + unit.count(f"continues with {next_step}") == 3
    assert "Phase Completion" not in unit
    _, generate_body = _split(GENERATE)
    html_report = generate_body.split("### HTML Report", 1)[1].split("### Final infrastructure artifact checks", 1)[0]
    assert f"and continue with {next_step} (report is optional output" in html_report
    assert "Phase Completion" not in html_report
    order = [generate_body.index(h) for h in ("### HTML Report", "### Final infrastructure artifact checks",
                                              "### Startup-program check", "## Phase Completion")]
    assert order == sorted(order)

    # No worker-side check needs the file only the main window loads, and generate.md still re-runs both checks.
    report = REPORT_FILE.read_text(encoding="utf-8")
    assert "validate-migration-report.md` scope" in report and "Load `shared/validate-migration-report.md`" not in report
    _, generate = _split(GENERATE)
    html_report = generate.split("### HTML Report", 1)[1].split("\n### ", 1)[0]
    assert "> Load `generate-report.md` and run its steps in order." in html_report
    assert "does not rely on the report worker's status line" in html_report
    assert "`generate-report.md` Step A, before the dispatch and before any HTML is written" in html_report
    assert "`generate-report.md` Step C, after `migration-report.html` is written" in html_report
