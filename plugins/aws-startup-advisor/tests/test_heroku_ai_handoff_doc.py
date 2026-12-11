"""heroku-to-aws runs its AI Clarify, Design, Estimate and Generate in bedrock-migration-assessment: the handoff doc and the phase files that call it."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
HEROKU = SKILLS / "heroku-to-aws"
BMA = SKILLS / "bedrock-migration-assessment"
HANDOFF_DOC = HEROKU / "references" / "shared" / "ai-handoff.md"
SCRIPT = HEROKU / "scripts" / "bma-handoff.py"
PHASES = HEROKU / "references" / "phases"
PROFILE = PLUGIN_ROOT / "fixtures" / "bma-estimate-measured" / "ai-workload-profile.json"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _doc() -> str:
    return _read(HANDOFF_DOC)


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    rest = text[start + len(heading):]
    end = re.search(r"^## ", rest, re.M)
    return text[start:start + len(heading) + (end.start() if end else len(rest))]


def _script():
    spec = importlib.util.spec_from_file_location("heroku_bma_handoff_doc", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# --------------------------------------------------------------------------- the route table

def _route(tmp_path: Path, state: str, infra_only: bool, profile: bool = True) -> dict:
    root = tmp_path / "skills"
    (root / "heroku-to-aws" / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "heroku-to-aws" / "scripts" / SCRIPT.name)
    if state != "absent":
        shutil.copytree(BMA, root / "bedrock-migration-assessment", ignore=shutil.ignore_patterns("__pycache__"))
    if state == "tampered":
        (root / "bedrock-migration-assessment" / "scripts" / "readiness.py").unlink()
    run = tmp_path / ".migration" / "1201-1700"
    run.mkdir(parents=True)
    if profile:
        shutil.copy(PROFILE, run / "ai-workload-profile.json")
    args = [sys.executable, str(root / "heroku-to-aws" / "scripts" / SCRIPT.name), "route", str(run)] + (["--infra-only"] if infra_only else [])
    return json.loads(subprocess.run(args, capture_output=True, text=True, timeout=120).stdout)


def _route_rows() -> dict[tuple[str, str], str]:
    rows = {}
    for line in _section(_doc(), "## Step 1: Route").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0].startswith("`") and cells[0] != "`route`":
            key = (cells[0].strip("`"), cells[1].strip("`"))
            assert key not in rows, key
            rows[key] = cells[2]
    return rows


@pytest.mark.parametrize("state", ["present", "absent", "tampered"])
@pytest.mark.parametrize("infra_only", [False, True], ids=["default", "infra-only"])
def test_every_route_the_script_prints_has_exactly_one_row(state, infra_only, tmp_path: Path) -> None:
    out = _route(tmp_path, state, infra_only)
    action = _route_rows()[(out["route"], out.get("reason", "—"))]
    if out["route"] == "stop":
        assert "`message`" in action and "--infra-only" in action
    if out["route"] == "defer":
        assert "deferred" in action and "`message`" in action and "Step 2" not in action
    if out["route"] == "delegate":
        assert "Step 2" in action and "`resume`" in action and "Step 4" in action


def test_a_run_without_a_profile_has_a_row(tmp_path: Path) -> None:
    out = _route(tmp_path, "present", False, profile=False)
    assert out["route"] == "no_ai" and "Step 2" not in _route_rows()[("no_ai", "—")]


def test_the_route_table_has_no_row_the_script_cannot_print() -> None:
    assert set(_route_rows()) == {("no_ai", "—"), ("delegate", "—"), ("defer", "bma_absent"),
                                  ("defer", "user_chose_infra_only"), ("stop", "bma_tampered")}


def test_estimate_rechecks_the_ai_estimate_after_a_workshop_before_the_decision_gate() -> None:
    track = _section(_read(PHASES / "estimate/estimate.md"), "## Step: AI track")
    assert "workshop-assemble.md" in track and '--through estimate' in track and "`host_answers_stale`" in track


# --------------------------------------------------------------------------- the handoff steps

def test_handoff_runs_the_script_commands_in_order() -> None:
    doc = _doc()
    order = ["HANDOFF probe", "HANDOFF route", "HANDOFF convert", "<BMA_BASE>/SKILL.md", "HANDOFF host-answers", "HANDOFF accept"]
    positions = [doc.index(step) for step in order]
    assert positions == sorted(positions), list(zip(order, positions))
    assert "HEROKU_TO_AWS" in doc and "ai-workload-profile.neutral.json" in doc
    assert "--scan" not in doc and "discover-app-code.md" not in _section(doc, "## Step 2: Convert")


def test_every_handoff_command_quotes_its_path_arguments() -> None:
    commands = re.findall(r"`HANDOFF ([a-z-]+)([^`]*)`", _doc())
    assert len(commands) >= 5
    for name, args in commands:
        for token in args.split():
            if "$" in token or "/" in token:
                assert token.startswith('"') and token.endswith('"'), (name, token)


def test_handoff_defines_both_bases() -> None:
    paths = _section(_doc(), "## Paths")
    assert "`<BMA_BASE>`" in paths and "`bma_base`" in paths and "absolute" in paths
    assert "`<HEROKU_BASE>`" in paths and "never under `<HEROKU_BASE>`" in paths


def test_every_path_the_handoff_names_exists_and_the_probe_checks_it() -> None:
    doc = _doc()
    bma_paths = set(re.findall(r"<BMA_BASE>/([\w./-]+\.(?:md|py))", doc))
    heroku_paths = set(re.findall(r"<HEROKU_BASE>/([\w./-]+\.(?:md|py))", doc))
    assert bma_paths and heroku_paths
    for rel in bma_paths:
        assert (BMA / rel).is_file(), rel
    for rel in heroku_paths:
        assert (HEROKU / rel).is_file(), rel
    assert bma_paths <= set(_script().REQUIRED_FILES), bma_paths - set(_script().REQUIRED_FILES)


def test_handoff_names_one_stop_after_per_phase() -> None:
    table = _section(_doc(), "## Phase entry points")
    for phase in ("clarify", "design", "estimate", "generate"):
        assert re.search(rf"\| {phase.title()}\s*\| `{phase}`", table), phase
    assert "only then write `stop_after` `generate`" in table


def test_handoff_error_table_covers_every_error_the_commands_print() -> None:
    source = _read(SCRIPT)
    printed = (set(re.findall(r'HandoffError\(\s*"([a-z_]+)"', source)) | set(re.findall(r'"error": "([a-z_]+)"', source))
               | set(re.findall(r'_read_json\([^)]*, "([a-z_]+)"\)', source))
               | set(re.findall(r'"bma_tampered" if [^\n]* else "([a-z_]+)"', source)))
    named = set(re.findall(r"^\| `([a-z_]+)`", _section(_doc(), "## Errors"), re.M)) - {"error"}
    assert "filesystem_error" in printed and "profile_invalid" in printed
    assert printed == named, (printed - named, named - printed)


def test_host_answers_stale_sends_the_user_back_to_ai_clarify() -> None:
    row = next(line for line in _section(_doc(), "## Errors").splitlines() if line.startswith("| `host_answers_stale`"))
    assert "`<phase>` `clarify`" in row and "Step 4.1" in row and "workshop" in row


def test_records_from_an_earlier_version_are_routed_by_the_script() -> None:
    legacy = _section(_doc(), "## Records from an earlier version")
    for phrase in ("`infrastructure_moves`", "`skipped`", "`user_chose_infra_only`", "Step 1", "`bma-`", "left as it is"):
        assert phrase in legacy, phrase


def test_the_merged_preferences_block_is_valid_json_with_every_merged_field() -> None:
    block = _section(_doc(), "## preferences.json after accept")
    example = json.loads(re.search(r"```json\n(.*?)```", block, re.S).group(1))
    assert set(example) == {"metadata", "ai_constraints", "startup_constraints"}
    assert set(example["metadata"]["ai_preferences_source"]) == {
        "assessment_dir", "sha256", "startup_keys", "startup_before", "startup_absent", "ai_constraints_before"}


# --------------------------------------------------------------------------- phase wiring

@pytest.mark.parametrize(("file", "phase"), [("clarify/clarify.md", "clarify"), ("design/design.md", "design"),
                                             ("estimate/estimate.md", "estimate"), ("generate/generate.md", "generate")])
def test_each_phase_calls_the_handoff_for_its_own_phase(file, phase) -> None:
    text = _read(PHASES / file)
    assert "references/shared/ai-handoff.md" in text and f"`<phase>` `{phase}`" in text and "ai-handoff.json" in text, file
    front = text.split("---", 2)[1]
    assert "ai-handoff.json" in front, f"{file} has no AI postcondition"


@pytest.mark.parametrize(("file", "artifact"), [("design/design.md", "aws-design-ai.json"), ("estimate/estimate.md", "estimation-ai.json"),
                                                ("generate/generate.md", "generation-ai.json")])
def test_ai_track_lines_send_each_route_to_one_place(file, artifact) -> None:
    track = _section(_read(PHASES / file), "## Step: AI track")
    lines = [line for line in track.splitlines() if re.match(r"\d\. ", line)]
    assert len(lines) == 5 and "first line that matches" in track, lines
    assert "`ai-workload-profile.json` does not exist" in lines[0] and f"`{artifact}`" in lines[0]
    assert "`ai-handoff.json` does not exist" in lines[1] and "Runs without a handoff record" in lines[1]
    assert "`infrastructure_moves`" in lines[2] and "Records from an earlier version" in lines[2]
    assert "`deferred`" in lines[3] and "skip" in lines[3].lower()
    assert "Step 4" in lines[4] and "main window" in track
    for line in (lines[0], lines[3]):
        assert "AI files no handoff recorded" in line and "delete it" not in line, line


def test_leftover_ai_files_are_removed_only_after_the_user_confirms() -> None:
    section = _section(_doc(), "## AI files no handoff recorded")
    for name in ("`aws-design-ai.json`", "`estimation-ai.json`", "`generation-ai.json`", "`ai-migration/`", "`*-usage-profile.json`"):
        assert name in section, name
    assert "confirm" in section and "stop the phase" in section and "move every listed file out of `$MIGRATION_DIR`" in section


def test_clarify_runs_the_handoff_after_the_infrastructure_answers_and_before_its_gate() -> None:
    text = _read(PHASES / "clarify/clarify.md")
    step = _section(text, "## Step 3: AI handoff")
    assert "Steps 1 to 4" in step and "`<phase>` `clarify`" in step and "before" in step and "Completion Handoff Gate" in step
    assert text.index("## Step 2") < text.index("## Step 3: AI handoff")


def test_generate_forbids_preferences_but_names_the_accept_exception() -> None:
    track = _section(_read(PHASES / "generate/generate.md"), "## Step: AI track")
    assert "`_forbids_files`" in track and "`preferences.json`" in track


def test_skill_md_points_at_the_handoff_and_no_longer_runs_the_assessment_standalone() -> None:
    skill = _read(HEROKU / "SKILL.md")
    section = _section(skill, "## AI handoff")
    assert "references/shared/ai-handoff.md" in section and "combined mode" in section
    for gone in ("profile route", "answer no", "`skipped`", "deferred_shared_ai_engine", "Before loading Clarify"):
        assert gone not in section, gone
    assert "Resume latest never selects it" in section
    for provider in ("OpenAI", "Anthropic", "Gemini", "OpenRouter"):
        assert provider in section, provider


def test_discover_no_longer_writes_the_ai_track_file() -> None:
    discover = _read(PHASES / "discover/discover.md")
    assert "deferred_shared_ai_engine" not in discover and "write `$MIGRATION_DIR/ai-track.json`" not in discover
    assert "delete any `ai-workload-profile.json` and `ai-track.json` that an earlier Discover run left" in discover
    assert "follow the AI handoff in `SKILL.md` before Clarify" not in discover


# --------------------------------------------------------------------------- report wiring

def test_the_report_reads_the_assessment_ai_spend_key() -> None:
    layer = _read(HEROKU / "references" / "shared" / "report-decision-core.md")
    row = next(line for line in layer.splitlines() if line.startswith("| ⟨ai_spend_key⟩"))
    assert "`current_costs.monthly_ai_spend`" in row and "no AI track" not in row


@pytest.mark.parametrize("path", ["references/shared/report-decision-core.md", "references/phases/generate/generate.md",
                                  "references/phases/generate/generate-report.md", "references/phases/estimate/estimate-assemble.md"])
def test_every_report_validator_command_passes_the_ai_estimate_when_it_exists(path) -> None:
    text = _read(HEROKU / path)
    blocks = [b for b in re.findall(r"```bash\n(.*?)```", text, re.S) if "validate-migration-report.py" in b]
    assert blocks, path
    for block in blocks:
        assert '--estimation-ai "$MIGRATION_DIR/estimation-ai.json"' in block, path
    assert "only when `estimation-ai.json` exists" in text, path


def test_the_report_spec_renders_appendix_d_and_the_run_rate_from_the_copied_artifacts() -> None:
    spec = _read(PHASES / "generate/generate-report.md")
    row = next(line for line in spec.splitlines() if line.startswith("| ⟨ai_appendix_spec⟩"))
    assert "`aws-design-ai.json`" in row and "Declared omission" not in row
    assert "This worker writes no `appendix-ai` section" in row and "the main window" in row and "design_blocks[]" not in row
    assert "Never write `appendix-ai` or a TOC link to it" in spec
    assert "`exec-tco`" in spec and "`estimation-ai.json`" in spec


def test_the_gamma_package_carries_the_handoff() -> None:
    spec = importlib.util.spec_from_file_location("build_gamma_skillset_heroku", PLUGIN_ROOT / "scripts" / "build-gamma-skillset.py")
    builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(builder)
    assert {"scripts/bma-handoff.py", "references/shared/ai-handoff.md"} <= set(builder.REQUIRED_FILES["heroku-to-aws"])
