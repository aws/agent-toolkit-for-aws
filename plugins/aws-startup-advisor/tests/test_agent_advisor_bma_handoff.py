"""agent-advisor runs its migration-plan AI track in bedrock-migration-assessment as host AGENT_ADVISOR through a thin wrapper of gcp-to-aws's handoff script."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
FIXTURES = PLUGIN_ROOT / "fixtures"
ADVISOR = SKILLS / "agent-advisor"
GCP = SKILLS / "gcp-to-aws"
BMA = SKILLS / "bedrock-migration-assessment"
WRAPPER = ADVISOR / "scripts" / "bma-handoff.py"
ENGINE = GCP / "scripts" / "bma-handoff.py"
PLAN_DIR = ADVISOR / "references" / "phases" / "migration-plan"
PLAN = PLAN_DIR / "migration-plan.md"
TRACK = PLAN_DIR / "migration-plan-ai-track.md"
RUN_ID = "5b0c3d1e-7a2f-4c6b-9e81-2d4f6a8b0c13"
BMA_FILES = ("ai-workload-profile.json", "preferences.json", "aws-design-ai.json", "estimation-ai.json", "openai-usage-profile.json")
DELETED_GCP_AI_FILES = ("clarify-ai.md", "clarify-ai-only.md", "design-ai.md", "estimate-ai.md", "generate-ai.md", "generate-artifacts-ai.md")
# the routes an advisor run can print: it never passes --infra-only
ADVISOR_ROUTES = {("no_ai", "—"), ("delegate", "—"), ("defer", "bma_absent"), ("stop", "bma_required"), ("stop", "bma_tampered")}


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    rest = text[start + len(heading):]
    end = re.search(r"^## ", rest, re.M)
    return text[start:start + len(heading) + (end.start() if end else len(rest))]


def _track() -> str:
    return TRACK.read_text(encoding="utf-8")


@pytest.fixture
def tree(tmp_path: Path) -> Path:
    root = tmp_path / "skills"
    for src, dest in ((WRAPPER, root / "agent-advisor" / "scripts"), (ENGINE, root / "gcp-to-aws" / "scripts")):
        dest.mkdir(parents=True)
        shutil.copy(src, dest / src.name)
    shutil.copytree(BMA, root / "bedrock-migration-assessment", ignore=shutil.ignore_patterns("__pycache__"))
    return root


def _cli(tree: Path, *args: str) -> tuple[int, dict]:
    out = subprocess.run([sys.executable, str(tree / "agent-advisor" / "scripts" / WRAPPER.name), *args],
                         capture_output=True, text=True, cwd=tree, timeout=120)
    return out.returncode, json.loads(out.stdout)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _gcp_run(tmp_path: Path, infra: bool, ai: bool = True) -> Path:
    run = tmp_path / ".migration" / "1119-2100"
    run.mkdir(parents=True)
    if ai:
        (run / "ai-workload-profile.json").write_text(json.dumps({"models": [{"model_id": "gemini-2.5-flash", "service": "vertex_ai_generative"}]}))
    if infra:
        (run / "gcp-resource-inventory.json").write_text(json.dumps({"resources": [{"type": "google_cloud_run_v2_service"}]}))
    return run


def _bma_run(tmp_path: Path, initiated_by: str) -> Path:
    run = tmp_path / ".migration" / "bma-1119-2101"
    run.mkdir(parents=True)
    for name in BMA_FILES:
        shutil.copy(FIXTURES / "bma-estimate-measured" / name, run / name)
    status = {"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-11-19T21:00:00Z", "initiated_by": initiated_by,
              "phases": dict.fromkeys(("discover", "clarify", "design", "estimate"), "completed")}
    (run / ".phase-status.json").write_text(json.dumps(status))
    return run


def _open_handoff(gcp: Path, bma: Path) -> None:
    shutil.copy(bma / "ai-workload-profile.json", gcp / "ai-workload-profile.neutral.json")
    (gcp / "ai-handoff.json").write_text(json.dumps({
        "profile_digest": "sha256:" + _sha(gcp / "ai-workload-profile.json"), "status": "converted",
        "assessment_profile_digest": "sha256:" + _sha(bma / "ai-workload-profile.json"), "artifacts": {},
        "infrastructure_moves": (gcp / "gcp-resource-inventory.json").exists()}))


# --------------------------------------------------------------------------- the four routes

def _route(tree: Path, tmp_path: Path, state: str, infra: bool, ai: bool = True) -> dict:
    if state == "absent":
        shutil.rmtree(tree / "bedrock-migration-assessment")
    if state == "tampered":
        (tree / "bedrock-migration-assessment" / "scripts" / "readiness.py").unlink()
    return _cli(tree, "route", str(_gcp_run(tmp_path, infra, ai)))[1]


def _route_rows() -> dict[tuple[str, str], str]:
    rows = {}
    for line in _section(_track(), "## Step 1: Route").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0].startswith("`") and cells[0] != "`route`":
            key = (cells[0].strip("`"), cells[1].strip("`"))
            assert key not in rows, key
            rows[key] = cells[2]
    return rows


@pytest.mark.parametrize("state", ["present", "absent", "tampered"])
@pytest.mark.parametrize("infra", [True, False], ids=["infra", "ai-only"])
def test_every_route_the_wrapper_prints_has_exactly_one_row(state, infra, tree: Path, tmp_path: Path) -> None:
    out = _route(tree, tmp_path, state, infra)
    key = (out["route"], out.get("reason", "—"))
    assert key in _route_rows(), f"no row for {key}"
    assert key in ADVISOR_ROUTES, key


def test_a_run_without_an_ai_profile_routes_to_no_ai(tree: Path, tmp_path: Path) -> None:
    out = _route(tree, tmp_path, "present", infra=True, ai=False)
    assert (out["route"], out.get("reason", "—")) == ("no_ai", "—")


def test_the_route_table_has_exactly_the_rows_an_advisor_run_can_reach() -> None:
    assert set(_route_rows()) == ADVISOR_ROUTES


def test_the_route_rows_say_what_the_advisor_does() -> None:
    rows = _route_rows()
    assert "Step 2" in rows[("delegate", "—")]
    for key in (("defer", "bma_absent"), ("stop", "bma_required"), ("stop", "bma_tampered")):
        assert "`message`" in rows[key] and "stop" in rows[key].lower() and "Step 2" not in rows[key], key
    no_ai = rows[("no_ai", "—")]
    assert "stop" in no_ai and "§ Failure handling" in no_ai and "infrastructure phases" not in no_ai, no_ai


@pytest.mark.parametrize("state", ["absent", "tampered"])
@pytest.mark.parametrize("infra", [True, False], ids=["infra", "ai-only"])
def test_a_missing_or_failing_assessment_message_offers_no_path_the_advisor_does_not_take(state, infra, tree: Path, tmp_path: Path) -> None:
    out = _route(tree, tmp_path, state, infra)
    message = out["message"]
    for offer in ("continues", "infrastructure only", "defer the AI"):
        assert offer not in message, message
    assert "migration plan" in message and "stops here" in message, message
    assert ("Reinstall" if state == "tampered" else "Install") in message and "agent-advisor" in message, message


def test_the_advisor_never_passes_infra_only() -> None:
    assert not re.search(r'HANDOFF route "?\$MIGRATION_DIR"? --infra-only', _track())
    assert "Never pass `--infra-only`" in _track()


# --------------------------------------------------------------------------- host identifier

def test_the_wrapper_runs_the_gcp_engine_unchanged_with_the_advisor_host() -> None:
    source = WRAPPER.read_text(encoding="utf-8")
    assert 'INITIATED_BY = "AGENT_ADVISOR"' in source and 'HOST_SKILL = "agent-advisor"' in source
    assert len(source.splitlines()) < 60
    assert re.findall(r"^    module\.(\w+) = ", source, re.M) == ["route"], "the wrapper replaces only route's stop messages"


def test_host_answers_names_the_advisor_and_accept_takes_its_run(tree: Path, tmp_path: Path) -> None:
    gcp, bma = _gcp_run(tmp_path, infra=False), _bma_run(tmp_path, "AGENT_ADVISOR")
    _open_handoff(gcp, bma)
    code, out = _cli(tree, "host-answers", str(gcp), str(bma), "--stop-after", "estimate")
    assert code == 0 and out["ok"], out
    assert json.loads((bma / "host-answers.json").read_text())["host_skill"] == "agent-advisor"
    code, out = _cli(tree, "accept", str(gcp), str(bma), "--through", "estimate")
    assert code == 0 and out["ok"], out
    assert (gcp / "aws-design-ai.json").is_file() and (gcp / "estimation-ai.json").is_file()


@pytest.mark.parametrize("other", ["GCP_TO_AWS", "AZURE_TO_AWS", "LLM_TO_BEDROCK"])
def test_a_run_another_host_started_is_refused(other: str, tree: Path, tmp_path: Path) -> None:
    gcp, bma = _gcp_run(tmp_path, infra=False), _bma_run(tmp_path, other)
    _open_handoff(gcp, bma)
    code, out = _cli(tree, "host-answers", str(gcp), str(bma), "--stop-after", "estimate")
    assert code == 1 and out["error"] == "handoff_mismatch", out
    assert not (gcp / "aws-design-ai.json").exists()


def test_the_regional_answer_carries_the_advisor_as_its_source(tree: Path, tmp_path: Path) -> None:
    gcp, bma = _gcp_run(tmp_path, infra=True), _bma_run(tmp_path, "AGENT_ADVISOR")
    (gcp / "preferences.json").write_text(json.dumps({"design_constraints": {"target_region": {"value": "eu-west-1", "chosen_by": "user"}}}))
    _open_handoff(gcp, bma)
    code, out = _cli(tree, "host-answers", str(gcp), str(bma), "--stop-after", "clarify")
    assert code == 0, out
    held = json.loads((bma / "host-answers.json").read_text())
    assert held["design_constraints"]["target_region"]["source"] == "host:agent-advisor"


def test_without_the_gcp_engine_the_wrapper_reports_engine_absent(tree: Path) -> None:
    shutil.rmtree(tree / "gcp-to-aws")
    code, out = _cli(tree, "probe")
    assert code == 1 and out["error"] == "engine_absent"


@pytest.mark.parametrize("body", ["def main(:\n", "raise ImportError('broken')\n", "import no_such_module_x\n",
                                  "def main(argv=None):\n    return 0\n", "import sys\nsys.exit(0)\n",
                                  "def route(gcp_dir, infra_only):\n    return 0, {}\n",
                                  "def route(gcp_dir, infra_only):\n    return 0, {}\nmain = 1\n",
                                  "route = None\ndef main(argv=None):\n    return route(None, False)\n"],
                         ids=["syntax", "raises", "import", "no-route", "exits", "no-main", "main-not-callable",
                              "route-not-callable"])
@pytest.mark.parametrize("command", ["probe", "route"])
def test_a_gcp_engine_that_fails_to_load_reports_engine_tampered(body: str, command: str, tree: Path, tmp_path: Path) -> None:
    (tree / "gcp-to-aws" / "scripts" / ENGINE.name).write_text(body)
    args = [command] + ([str(_gcp_run(tmp_path, infra=False))] if command == "route" else [])
    out = subprocess.run([sys.executable, str(tree / "agent-advisor" / "scripts" / WRAPPER.name), *args],
                         capture_output=True, text=True, cwd=tree, timeout=120)
    assert "Traceback" not in out.stderr, out.stderr
    result = json.loads(out.stdout)
    assert out.returncode == 1 and result["ok"] is False and result["error"] == "engine_tampered" and result["detail"], result


# --------------------------------------------------------------------------- the procedure doc

def test_a_file_system_error_in_the_gcp_engine_reaches_the_advisor_as_json(tree: Path, tmp_path: Path) -> None:
    gcp = _gcp_run(tmp_path, infra=True, ai=False)
    (gcp / "ai-workload-profile.json").mkdir()
    (gcp / "ai-handoff.json").write_text(json.dumps({"status": "converted"}))
    code, out = _cli(tree, "route", str(gcp))
    assert code == 1 and out["error"] == "filesystem_error" and "ai-workload-profile.json" in out["detail"], out
    assert str(tmp_path) not in out["detail"]


def test_the_track_runs_the_commands_in_order_with_the_advisor_host() -> None:
    doc = _track()
    order = ["HANDOFF probe", "HANDOFF route", "discover-app-code.md", "HANDOFF convert", "<BMA_BASE>/SKILL.md",
             "HANDOFF host-answers", "HANDOFF accept"]
    positions = [doc.index(step) for step in order]
    assert positions == sorted(positions), list(zip(order, positions))
    assert "`AGENT_ADVISOR`" in doc and "$ADVISOR_BASE/scripts/bma-handoff.py" in doc
    assert "GCP_TO_AWS" not in doc


def test_every_path_the_track_names_exists() -> None:
    doc = _track()
    paths = set(re.findall(r"<BMA_BASE>/([\w./-]+\.(?:md|py))", doc))
    assert paths
    for rel in paths:
        assert (BMA / rel).is_file(), rel
    assert (ADVISOR / "scripts" / "bma-handoff.py").is_file()


def test_the_probe_checks_every_assessment_file_the_track_loads() -> None:
    source = ENGINE.read_text(encoding="utf-8")
    required = set(re.findall(r'"((?:SKILL\.md|scripts|references)[^"]*)"', source[source.index("REQUIRED_FILES"):source.index("# Fixed probe inputs")]))
    loaded = set(re.findall(r"<BMA_BASE>/([\w./-]+\.(?:md|py))", _track()))
    assert loaded <= required, loaded - required


def test_the_error_table_covers_every_error_the_engine_raises() -> None:
    source = ENGINE.read_text(encoding="utf-8")
    raised = set(re.findall(r'HandoffError\("([a-z_]+)"', source)) | set(re.findall(r'"error": "([a-z_]+)"', source))
    assert "filesystem_error" in raised
    named = set(re.findall(r"`([a-z_]+)`", "\n".join(re.findall(r"^\| ((?:`[a-z_]+`(?:, )?)+) \|", _section(_track(), "## Errors"), re.M))))
    assert raised <= named, raised - named
    wrapper = set(re.findall(r'_fail\("([a-z_]+)"', WRAPPER.read_text(encoding="utf-8")))
    assert wrapper == {"engine_absent", "engine_tampered"} and wrapper <= named, wrapper - named
    assert "bma_absent" in named


@pytest.mark.parametrize(("phase", "label"), [("clarify", "Phase B"), ("design", "Phase C"), ("estimate", "Phase D"), ("generate", "Phase E")])
def test_each_infrastructure_phase_runs_its_ai_step_in_the_track(phase: str, label: str) -> None:
    plan = PLAN.read_text(encoding="utf-8")
    block = plan[plan.index(f"### {label} "):]
    block = block[:block.index("\n### ", 5)] if "\n### " in block[5:] else block
    assert "migration-plan-ai-track.md" in block and f"`<phase>` `{phase}`" in block, label
    assert "shared/ai-handoff.md" not in block


def test_discover_runs_steps_one_to_three_once_and_the_fragment_is_loaded() -> None:
    plan = PLAN.read_text(encoding="utf-8")
    phase_a = plan[plan.index("### Phase A"):plan.index("### Phase B")]
    assert "Steps 1 to 3 once" in phase_a
    assert "id: migration-plan-ai-track" in plan.replace("_id: ", "id: ")
    step = _section(plan, "## Step 2.6")
    assert "migration-plan-ai-track.md" in step and "never loads" in step


def test_the_migration_plan_never_loads_the_gcp_ai_handoff_or_its_deleted_phase_files() -> None:
    for path in PLAN_DIR.glob("*.md"):
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"shared/ai-handoff\.md", text):
            window = text[max(0, match.start() - 160):match.end() + 160]
            assert re.search(r"do not load it|never loads|replaces", window), f"{path.name}: {window!r}"
        for name in DELETED_GCP_AI_FILES:
            for match in re.finditer(re.escape(name), text):
                before = text[max(0, match.start() - 120):match.start()]
                assert "<BMA_BASE>" in before or "bedrock-migration-assessment" in before, f"{path.name} names {name}"


def test_the_engine_absent_path_is_kept() -> None:
    plan = PLAN.read_text(encoding="utf-8")
    step = plan[plan.index("## Step -1"):plan.index("## Step 0")]
    assert "$GCP_BASE/references/phases/design/design.md" in step
    assert "migration_plan_unavailable" in step and "engine_absent" in step
    assert "Still offer Gate 2" in step


def test_the_post_hoc_model_check_is_kept_and_no_assessment_input_hook_is_added() -> None:
    plan = PLAN.read_text(encoding="utf-8")
    step = plan[plan.index("### Step 3.5"):plan.index("### Phase D")]
    assert "advisor wins" in step and "chooses the plan's models without reading the injection" in step
    assert "ai-handoff.json" not in step and "injection" not in _section(_track(), "## Step 3: Start the assessment")


def test_the_advisor_resolves_its_own_base() -> None:
    plan = PLAN.read_text(encoding="utf-8")
    assert "$ADVISOR_BASE = ${CLAUDE_PLUGIN_ROOT}/skills/agent-advisor" in plan
    assert "This formula resolves correctly" not in plan
    table = plan[plan.index("relative path resolution table"):plan.index("## Step 0")]
    assert re.search(r'\| `<BMA_BASE>/\.\.\.`\s*\|[^|]*`HANDOFF probe`[^|]*`python3 "\$ADVISOR_BASE/scripts/bma-handoff\.py"`', table)


# --------------------------------------------------------------------------- resume

def _before_each_phase() -> list[str]:
    return re.findall(r"^\d\. (.+)$", _section(_track(), "## Before each phase"), re.M)


def test_every_phase_takes_the_first_matching_line_before_its_phase_file() -> None:
    lines = _before_each_phase()
    assert len(lines) == 4, lines
    assert "ai-workload-profile.json" in lines[0] and "Step 1 again" in lines[0] and "skip" not in lines[0]
    assert "`ai-handoff.json` does not exist" in lines[1] and "§ Runs without a handoff record" in lines[1]
    assert "`deferred`" in lines[2] and "`converted`" in lines[2] and "Steps 1 to 3 again" in lines[2]
    assert lines[3].startswith("Otherwise") and "HANDOFF probe" in lines[3] and "<BMA_BASE>" in lines[3], lines[3]
    for line in lines:
        assert "then Step 4" not in line and "Then run Step 4" not in line, line
    assert "## Before Step 4" not in _track() and "Run Step 4 only when" not in _track()


def _plan_phase(letter: str) -> str:
    plan = PLAN.read_text(encoding="utf-8")
    start = plan.index(f"### Phase {letter} — ")
    end = re.search(r"^##+ ", plan[start + 4:], re.M)
    return plan[start:start + 4 + end.start()]


@pytest.mark.parametrize("letter", ["B", "C", "D", "E"])
def test_each_later_phase_takes_the_first_match_list_before_its_gcp_to_aws_file(letter: str) -> None:
    section = " ".join(_plan_phase(letter).split())
    assert "`migration-plan-ai-track.md` § Before each phase" in section, section[:400]
    assert section.index("§ Before each phase") < section.index("Read and execute:"), section[:400]


def test_a_plan_re_entered_after_no_ai_stops_at_phase_b(tree: Path, tmp_path: Path) -> None:
    out = _route(tree, tmp_path, "present", infra=True, ai=False)
    assert (out["route"], out.get("reason", "—")) == ("no_ai", "—")
    assert "stop" in _route_rows()[("no_ai", "—")]
    first = _before_each_phase()[0]
    assert "does not exist" in first and "stops the phase" in first, first
    phase_b = " ".join(_plan_phase("B").split())
    assert phase_b.index("§ Before each phase") < phase_b.index("clarify.md"), phase_b[:400]


def test_a_run_without_a_handoff_record_removes_the_old_ai_files_before_a_new_assessment() -> None:
    section = _section(_track(), "## Runs without a handoff record")
    for name in ("aws-design-ai.json", "estimation-ai.json", "generation-ai.json", "ai-migration/"):
        assert name in section, name
    steps = re.findall(r"^\d\. (.+)$", section, re.M)
    assert "confirm" in steps[0] and "Step 1" in steps[1] and "Delete" in steps[2] and "Steps 2 and 3" in steps[3]
    assert "phase that sent you here" not in steps[3] and "AI route" in steps[3], steps[3]
    assert "`delegate`" in steps[1] and "item 3" in steps[1] and "instead of Step 2" in steps[1], steps[1]


def test_a_stale_host_answer_returns_to_the_phase_that_raised_it() -> None:
    row = next(line for line in _section(_track(), "## Errors").splitlines() if line.startswith("| `host_answers_stale`"))
    assert "`clarify`" in row and "the phase that raised" in row, row


def test_bma_dir_is_known_before_host_answers_records_it() -> None:
    paths = _section(_track(), "## Paths")
    assert "Step 3" in paths[paths.index("`$BMA_DIR`"):]


@pytest.mark.parametrize("other", ["GCP_TO_AWS", "LLM_TO_BEDROCK"])
def test_a_run_another_host_started_is_resolved_by_a_new_assessment_not_the_recorded_one(other: str, tree: Path, tmp_path: Path) -> None:
    gcp, bma = _gcp_run(tmp_path, infra=False), _bma_run(tmp_path, other)
    _open_handoff(gcp, bma)
    record = json.loads((gcp / "ai-handoff.json").read_text()) | {"assessment_dir": bma.name, "status": "in_progress"}
    (gcp / "ai-handoff.json").write_text(json.dumps(record))
    code, out = _cli(tree, "host-answers", str(gcp), str(bma), "--stop-after", "design")
    assert code == 1 and out["error"] == "handoff_mismatch" and "not started by agent-advisor" in out["detail"], out
    row = next(line for line in _section(_track(), "## Errors").splitlines() if line.startswith("| `handoff_mismatch`"))
    cause = row[row.index("not started by agent-advisor"):]
    assert "Steps 2 to 4 again" in cause.split(".")[0] + cause.split(".")[1], row


def test_the_translation_table_names_no_reader_that_ignores_the_injection() -> None:
    text = " ".join((ADVISOR / "references" / "handoff" / "handoff-migration.md").read_text(encoding="utf-8").split())
    sentence = text[text.index("The summary also carries this translation table"):].split("):", 1)[0]
    assert "bedrock-migration-assessment" not in sentence and "migration plan" not in sentence, sentence
    note = text[text.index("does not read this table") - 200:text.index("does not read this table") + 200]
    assert "bedrock-migration-assessment" in note and "Step 3.5" in note, note


def test_every_handoff_command_quotes_its_path_arguments() -> None:
    commands = re.findall(r"`HANDOFF [a-z-]+([^`]*)`", _track())
    assert commands
    for args in commands:
        assert not re.search(r'(?<!")\$[A-Z_]+', args), args


def test_the_completion_gate_checks_the_ai_track_was_accepted_through_generate() -> None:
    plan = PLAN.read_text(encoding="utf-8")
    gate = next(line for line in plan.splitlines() if "accepted through generate" in line)
    step5 = " ".join(plan[plan.index("## Step 5 — "):plan.index("## Step 5.5")].split())
    for text in (gate, step5):
        assert "generation-ai.json" in text and "ai-handoff.json" in text and "through" in text, text
    assert "`through` is `generate`" in step5 and "§ Before each phase" in step5 and "Step 4 with `<phase>` `generate`" in step5, step5
