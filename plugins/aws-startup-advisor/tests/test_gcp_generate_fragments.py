"""gcp-to-aws Generate dispatches its file-writing work to an `rw` worker as DSL fragments.

The worker has no shell, so every command (validators, terraform, the report, the
web-handoff writer) must sit in a named main-window step of generate.md, and the consent
guard, dirty-state tracking and completion gates must stay there too.
"""
from __future__ import annotations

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
    assert not any("generate-artifacts-report.md" in f for f in files), "the HTML report runs in the main window"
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


# Outputs the main window writes after the worker returns. The worker must never be asked to find them.
MAIN_WINDOW_OUTPUTS = {
    "validation-report.json": "§ Terraform validation",
    "artifact-validation-status.json": "§ Final infrastructure artifact checks",
    "integration-validation.json": "§ Integration Check",
    "migration-report.html": "§ HTML Report",
}
SKIP_NOTE = "the main window writes it after the worker returns, so the worker's self-check skips it"


def test_main_window_outputs_are_not_worker_obligations() -> None:
    fm, body = _split(GENERATE)
    entries = {e["file"] if isinstance(e, dict) else e: e for e in fm["_produces"]}
    for name in MAIN_WINDOW_OUTPUTS:
        assert isinstance(entries[name], dict) and SKIP_NOTE in entries[name]["_when"], name
    others = [e for f, e in entries.items() if f not in MAIN_WINDOW_OUTPUTS]
    assert not any(isinstance(e, dict) and SKIP_NOTE in e["_when"] for e in others), "a worker output lost its self-check"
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
