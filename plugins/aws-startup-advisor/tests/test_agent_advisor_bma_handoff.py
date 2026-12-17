"""agent-advisor runs its migration-plan AI track in bedrock-migration-assessment as host AGENT_ADVISOR, through gcp-to-aws's handoff script or, without gcp-to-aws, its own AI-only commands."""
from __future__ import annotations

import hashlib
import json
import os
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
AI_ONLY = ADVISOR / "scripts" / "bma_ai_only.py"
ENGINE = GCP / "scripts" / "bma-handoff.py"
PLAN_DIR = ADVISOR / "references" / "phases" / "migration-plan"
PLAN = PLAN_DIR / "migration-plan.md"
TRACK = PLAN_DIR / "migration-plan-ai-track.md"
AI_ONLY_PLAN = PLAN_DIR / "migration-plan-ai-only.md"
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
    for src, dest in ((WRAPPER, root / "agent-advisor" / "scripts"), (AI_ONLY, root / "agent-advisor" / "scripts"),
                      (ENGINE, root / "gcp-to-aws" / "scripts")):
        dest.mkdir(parents=True, exist_ok=True)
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
    assert len(source.splitlines()) < 85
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
    if other == "LLM_TO_BEDROCK":
        assert code == 1 and (out["error"], out["reason"]) == ("assessment_not_ready", "host_not_supported"), out
    else:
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
    assert wrapper == {"engine_absent", "engine_tampered", "ai_only_tampered"} and wrapper - {"ai_only_tampered"} <= named, wrapper - named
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


@pytest.mark.parametrize("other", ["GCP_TO_AWS", "AZURE_TO_AWS"])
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


# --------------------------------------------------------------------------- AI-only plan without gcp-to-aws

def _scan(tmp_path: Path) -> Path:
    scan = tmp_path / "scan.json"
    shutil.copy(FIXTURES / "bma-estimate-measured" / "ai-workload-profile.json", scan)
    return scan


def _plan_dir(tmp_path: Path) -> Path:
    plan = tmp_path / ".migration" / "1201-1200"
    plan.mkdir(parents=True)
    return plan


@pytest.mark.parametrize(("files", "expected"), [
    ({"infra/main.tf": 'provider "google" {\n  project = "p"\n}\n'}, ["infra/main.tf"]),
    ({"app.yaml": "runtime: python312\n", "src/app.py": "print(1)\n"}, ["app.yaml"]),
    ({"src/app.py": "import openai\n", "infra/main.tf": 'provider "aws" {}\n'}, []),
    ({"infra/main.tf.json": '{"resource": {"google_cloud_run_v2_service": {"api": {}}}}'}, ["infra/main.tf.json"]),
    ({".github/workflows/deploy.yml": "steps:\n  - uses: google-github-actions/deploy-cloudrun@v2\n"}, [".github/workflows/deploy.yml"]),
    ({"infra/requirements.txt": "pulumi-gcp==8.0.0\n", "app/requirements.txt": "openai\n"}, ["infra/requirements.txt"]),
    ({"live/terragrunt.hcl": 'terraform {\n  source = "git::https://github.com/terraform-google-modules/terraform-google-network"\n}\n'},
     ["live/terragrunt.hcl"]),
    ({"Pulumi.yaml": "resources:\n  svc:\n    type: gcp:cloudrunv2:Service\n"}, ["Pulumi.yaml"]),
    ({"deploy.sh": "gcloud --project p beta run deploy api --source .\n"}, ["deploy.sh"]),
    ({"setup.sh": "gcloud sql instances create db --tier=db-f1-micro\n"}, ["setup.sh"]),
    ({"setup.sh": "gsutil mb -l us gs://b\n", "data.sh": "bq --location=US mk analytics\n"}, ["data.sh", "setup.sh"]),
    ({"Makefile": "bucket:\n\tgcloud storage buckets create gs://b\n"}, ["Makefile"]),
    ({"go.mod": "require github.com/pulumi/pulumi-gcp/sdk/v8 v8.0.0\n"}, ["go.mod"]),
    ({"dm/vm.yaml": "resources:\n- name: vm\n  type: compute.v1.instance\n"}, ["dm/vm.yaml"]),
    ({"dm/config.yaml": "imports:\n- path: vm_template.py\nresources:\n- name: vm\n  type: vm_template.py\n", "dm/vm_template.py": ""},
     ["dm/config.yaml"]),
    ({"firebase.json": "{}"}, ["firebase.json"]),
    ({"k8s/svc.yaml": "metadata:\n  annotations:\n    run.googleapis.com/ingress: all\n"}, ["k8s/svc.yaml"]),
    ({"infra/gcp-secrets/main.tf": 'provider "google" {}\n'}, ["infra/gcp-secrets/main.tf"]),
    ({".env": 'provider "google"\n', "node_modules/x/main.tf": 'resource "google_x" "y" {}\n', "app.py": ""}, []),
    ({"go.mod": "module app\n\nrequire cloud.google.com/go/vertexai v0.12.0\n"}, []),
    ({".github/workflows/ci.yml": "steps:\n  - uses: actions/upload-artifact@v4\n    with:\n      path: reports/coverage.py\n"}, []),
    ({"ci/matrix.yaml": "inputs:\n  type: compute.v1.instance\n"}, []),
    ({"k8s/svc.yaml": "metadata:\n  annotations:\n    cloud.google.com/neg: '{\"ingress\": true}'\n"}, ["k8s/svc.yaml"]),
    ({"k8s/db.yaml": "apiVersion: sql.cnrm.cloud.google.com/v1beta1\nkind: SQLInstance\n"}, ["k8s/db.yaml"]),
], ids=["terraform-google", "app-engine", "no-gcp", "terraform-json", "github-actions", "pulumi", "terragrunt-module", "pulumi-yaml",
                              "gcloud-flags", "gcloud-sql", "gsutil-and-bq", "gcloud-storage", "pulumi-go", "deployment-manager", "deployment-manager-python-template", "firebase", "cloud-run-manifest", "secret-named-infra-directory-read",
                              "secret-and-vendored-ignored", "go-vertex-ai-client", "workflow-upload-path", "dm-type-outside-deployment-manager",
                              "gke-annotation", "config-connector"])
def test_scope_finds_google_cloud_infrastructure_without_gcp_to_aws(files: dict, expected: list, tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "gcp-to-aws")
    repo = tmp_path / "repo"
    for rel, body in files.items():
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text(body)
    code, out = _cli(tree, "scope", str(repo))
    assert code == 0 and out["evidence"] == expected and out["gcp_infrastructure"] is bool(expected) and out["unread"] == [], out


def test_scope_on_a_missing_repo_is_a_named_error(tree: Path, tmp_path: Path) -> None:
    code, out = _cli(tree, "scope", str(tmp_path / "absent"))
    assert code == 1 and out["error"] == "repo_not_found"


def test_an_ai_only_plan_runs_end_to_end_without_gcp_to_aws(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "gcp-to-aws")
    assert _cli(tree, "probe")[1]["error"] == "engine_absent"
    code, out = _cli(tree, "ai-only", "probe")
    assert code == 0 and out["status"] == "present", out
    plan, bma = _plan_dir(tmp_path), _bma_run(tmp_path, "AGENT_ADVISOR")
    code, out = _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))
    assert code == 0 and (plan / "ai-workload-profile.neutral.json").read_bytes() == (bma / "ai-workload-profile.json").read_bytes(), out
    assert _cli(tree, "ai-only", "accept", str(plan), str(bma), "--through", "estimate")[1]["error"] == "handoff_not_open"
    code, out = _cli(tree, "ai-only", "host-answers", str(plan), str(bma), "--stop-after", "estimate")
    assert code == 0, out
    assert json.loads((bma / "host-answers.json").read_text()) == {
        "host_skill": "agent-advisor", "infrastructure_moves": False, "stop_after": "estimate", "design_constraints": {}}
    code, out = _cli(tree, "ai-only", "accept", str(plan), str(bma), "--through", "estimate")
    assert code == 0 and out["copied"] == ["aws-design-ai.json", "estimation-ai.json", "preferences.json"], out
    for name in out["copied"]:
        assert (plan / name).read_bytes() == (bma / name).read_bytes()
    record = json.loads((plan / "ai-handoff.json").read_text())
    assert (record["mode"], record["through"], record["assessment_dir"]) == ("ai_only", "estimate", bma.name)
    assert _cli(tree, "ai-only", "accept", str(plan), str(bma), "--through", "design")[1]["error"] == "accept_regressed"
    code, out = _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))
    assert code == 0 and not (plan / "aws-design-ai.json").exists(), "a new open withdraws the earlier copies"


@pytest.mark.parametrize("other", ["GCP_TO_AWS", "LLM_TO_BEDROCK"])
def test_an_ai_only_plan_refuses_a_run_another_host_started(other: str, tree: Path, tmp_path: Path) -> None:
    plan, bma = _plan_dir(tmp_path), _bma_run(tmp_path, other)
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))[0] == 0
    code, out = _cli(tree, "ai-only", "host-answers", str(plan), str(bma), "--stop-after", "clarify")
    assert code == 1 and out["error"] in ("handoff_mismatch", "assessment_not_ready"), out
    assert not (bma / "host-answers.json").exists()


def test_an_ai_only_plan_rejects_a_bad_scan_and_unsafe_destinations(tree: Path, tmp_path: Path) -> None:
    plan = _plan_dir(tmp_path)
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"metadata": {}, "models": []}))
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(bad))[1]["error"] == "scan_invalid"
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(tmp_path / "absent.json"))[1]["error"] == "scan_unreadable"
    outside = tmp_path / "outside.json"
    outside.write_text("{}")
    (plan / "ai-handoff.json").symlink_to(outside)
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))[1]["error"] == "unsafe_destination"
    assert outside.read_text() == "{}"
    assert _cli(tree, "ai-only", "accept", str(plan))[1]["error"] == "usage"


def test_without_the_assessment_the_ai_only_probe_reports_absent(tree: Path, tmp_path: Path) -> None:
    shutil.rmtree(tree / "bedrock-migration-assessment")
    code, out = _cli(tree, "ai-only", "probe")
    assert code == 1 and out["status"] == "absent"
    code, out = _cli(tree, "ai-only", "open", str(_plan_dir(tmp_path)), "--scan", str(_scan(tmp_path)))
    assert code == 1 and out["error"] == "bma_absent"


def test_step_minus_one_runs_the_ai_only_plan_only_without_google_cloud_infrastructure() -> None:
    plan = PLAN.read_text(encoding="utf-8")
    step = plan[plan.index("## Step -1"):plan.index("## Step 0")]
    assert 'bma-handoff.py" scope "$REPO"' in step and "migration-plan-ai-only.md" in step
    assert '"gcp_infrastructure": false' in step and "follow items 1 to 4" in step and "When `unread` lists paths" in step
    assert "id: migration-plan-ai-only" in plan.replace("_id: ", "id: ")


def test_with_gcp_to_aws_installed_step_one_never_reuses_an_ai_only_plan_directory() -> None:
    step1 = " ".join(_section(PLAN.read_text(encoding="utf-8"), "## Step 1 — ").split())
    rule = step1[step1.index("Check this first, on this gcp-to-aws path only"):step1.index("- If it exists")]
    assert "has no `.phase-status.json` and is not empty" in rule and "Leave it untouched" in rule, rule
    assert "first entry" in rule and "rewrite `migration_plan_ctx`" in rule, rule
    first = " ".join(_section(AI_ONLY_PLAN.read_text(encoding="utf-8"), "## Step 1").split())
    assert "starts a new plan directory and leaves this one as it is" in first, first
    assert "skip its bullet for an AI-only plan directory" in first and "gcp-to-aws path only" in rule, first
    assert "a gcp-to-aws plan started while gcp-to-aws was installed" in first and "leave it untouched" in first, first
    resume = " ".join(_section(AI_ONLY_PLAN.read_text(encoding="utf-8"), "## Resume").split())
    assert "When `through` is `generate`, run Step 6" in resume, resume


def test_the_ai_only_plan_never_reads_gcp_to_aws_and_names_every_error() -> None:
    doc = AI_ONLY_PLAN.read_text(encoding="utf-8")
    assert "$GCP_BASE" not in doc and "GCP_TO_AWS" not in doc and "`AGENT_ADVISOR`" in doc
    order = ["HANDOFF ai-only probe", "discover-app-code.md", "HANDOFF ai-only open", "<BMA_BASE>/SKILL.md",
             "HANDOFF ai-only host-answers", "HANDOFF ai-only accept"]
    steps = doc[doc.index("## Step 2"):]
    positions = [steps.index(step) for step in order]
    assert positions == sorted(positions), list(zip(order, positions))
    for rel in set(re.findall(r"<BMA_BASE>/([\w./-]+\.(?:md|py))", doc)):
        assert (BMA / rel).is_file(), rel
    raised = set(re.findall(r'HandoffError\("([a-z_]+)"', AI_ONLY.read_text(encoding="utf-8"))) | {"filesystem_error"}
    plan = PLAN.read_text(encoding="utf-8")
    assert "On `repo_not_found`, ask for the repo path again" in plan[plan.index("## Step -1"):plan.index("## Step 0")]
    raised.discard("repo_not_found")
    named = set(re.findall(r"`([a-z_]+)`", "\n".join(re.findall(r"^\| ((?:`[a-z_]+`(?:, )?)+) \|", _section(doc, "## Errors"), re.M))))
    assert raised <= named, raised - named


def test_scope_counts_an_unreadable_terraform_file_as_evidence(tree: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "main.tf").write_text('provider "aws" {}\n')
    (repo / "main.tf").chmod(0)
    try:
        if os.access(repo / "main.tf", os.R_OK):
            pytest.skip("running as a user that can read a mode-000 file")
        code, out = _cli(tree, "scope", str(repo))
    finally:
        (repo / "main.tf").chmod(0o644)
    assert code == 0 and out["gcp_infrastructure"] is False and out["unread"] == ["main.tf (unreadable)"], out


def test_a_damaged_handoff_record_is_replaced_by_a_new_open(tree: Path, tmp_path: Path) -> None:
    plan = _plan_dir(tmp_path)
    (plan / "ai-handoff.json").write_text("[" * 200_000)
    bma = _bma_run(tmp_path, "AGENT_ADVISOR")
    assert _cli(tree, "ai-only", "host-answers", str(plan), str(bma), "--stop-after", "clarify")[1]["error"] == "handoff_unreadable"
    code, out = _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))
    assert code == 0, out
    assert json.loads((plan / "ai-handoff.json").read_text())["status"] == "converted"


def test_a_new_open_withdraws_copies_an_interrupted_accept_left_pending(tree: Path, tmp_path: Path) -> None:
    plan = _plan_dir(tmp_path)
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))[0] == 0
    copied = FIXTURES / "bma-estimate-measured" / "aws-design-ai.json"
    shutil.copy(copied, plan / "aws-design-ai.json")
    record = json.loads((plan / "ai-handoff.json").read_text())
    record.update(status="in_progress", pending_artifacts={"aws-design-ai.json": _sha(copied)})
    (plan / "ai-handoff.json").write_text(json.dumps(record))
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))[0] == 0
    assert not (plan / "aws-design-ai.json").exists()


def test_an_ai_only_open_refuses_another_skills_handoff_and_quotes_the_validator(tree: Path, tmp_path: Path) -> None:
    plan = _plan_dir(tmp_path)
    (plan / "ai-handoff.json").write_text(json.dumps({"status": "converted", "artifacts": {}}))
    code, out = _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))
    assert code == 1 and out["error"] == "directory_in_use", out
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"metadata": {}, "models": []}))
    out = _cli(tree, "ai-only", "open", str(_plan_dir(tmp_path / "other")), "--scan", str(bad))[1]
    assert out["error"] == "scan_invalid" and "legacy_profile_rejected" in out["detail"] and "metadata" in out["detail"], out


def test_scope_counts_an_unreadable_directory_as_evidence(tree: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "infra").mkdir(parents=True)
    (repo / "infra").chmod(0)
    try:
        if os.access(repo / "infra", os.R_OK):
            pytest.skip("running as a user that can list a mode-000 directory")
        code, out = _cli(tree, "scope", str(repo))
    finally:
        (repo / "infra").chmod(0o755)
    assert code == 0 and out["gcp_infrastructure"] is False and out["unread"] == ["infra (unreadable)"], out


def test_the_ai_only_probe_reports_a_missing_catalog_as_tampered(tree: Path) -> None:
    (tree / "bedrock-migration-assessment" / "references" / "vendored" / "ai" / "ai-capability-catalog.json").unlink()
    code, out = _cli(tree, "ai-only", "probe")
    assert code == 1 and out["status"] == "tampered" and "ai-capability-catalog.json" in out["detail"]


def test_scope_reports_a_symlinked_terraform_file_and_open_refuses_a_symlinked_plan_dir(tree: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (tmp_path / "elsewhere.tf").write_text('provider "aws" {}\n')
    (repo / "main.tf").symlink_to(tmp_path / "elsewhere.tf")
    assert _cli(tree, "scope", str(repo))[1]["unread"] == ["main.tf (symbolic link, not read)"]
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / ".migration").mkdir(exist_ok=True)
    (tmp_path / ".migration" / "linked").symlink_to(outside)
    code, out = _cli(tree, "ai-only", "open", str(tmp_path / ".migration" / "linked"), "--scan", str(_scan(tmp_path)))
    assert code == 1 and out["error"] == "unsafe_destination" and not any(outside.iterdir()), out


def test_accept_refuses_to_overwrite_a_file_it_did_not_write(tree: Path, tmp_path: Path) -> None:
    plan, bma = _plan_dir(tmp_path), _bma_run(tmp_path, "AGENT_ADVISOR")
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))[0] == 0
    assert _cli(tree, "ai-only", "host-answers", str(plan), str(bma), "--stop-after", "design")[0] == 0
    (plan / "aws-design-ai.json").write_text('{"edited": true}')
    code, out = _cli(tree, "ai-only", "accept", str(plan), str(bma), "--through", "design")
    assert code == 1 and out["error"] == "destination_changed", out
    assert json.loads((plan / "aws-design-ai.json").read_text()) == {"edited": True}


@pytest.mark.parametrize("body", [None, "def main(:\n", "raise ImportError('broken')\n", "main = 1\n", "import sys\nsys.exit(0)\n"],
                         ids=["missing", "syntax", "raises", "main-not-callable", "exits"])
def test_a_broken_ai_only_module_reports_ai_only_tampered(body, tree: Path, tmp_path: Path) -> None:
    module = tree / "agent-advisor" / "scripts" / AI_ONLY.name
    if body is None:
        module.unlink()
    else:
        module.write_text(body)
    out = subprocess.run([sys.executable, str(tree / "agent-advisor" / "scripts" / WRAPPER.name), "scope", str(tmp_path)],
                         capture_output=True, text=True, cwd=tree, timeout=120)
    assert "Traceback" not in out.stderr, out.stderr
    assert out.returncode == 1 and json.loads(out.stdout)["error"] == "ai_only_tampered"
    assert "`ai_only_tampered`" in _section(AI_ONLY_PLAN.read_text(encoding="utf-8"), "## Errors")


def test_the_ai_only_probe_reports_a_malformed_catalog_as_tampered(tree: Path) -> None:
    (tree / "bedrock-migration-assessment" / "references" / "vendored" / "ai" / "ai-capability-catalog.json").write_text("[" * 200_000)
    code, out = _cli(tree, "ai-only", "probe")
    assert code == 1 and out["status"] == "tampered" and "capability catalog" in out["detail"], out


def test_scope_reports_a_symlinked_directory_as_evidence(tree: Path, tmp_path: Path) -> None:
    repo, target = tmp_path / "repo", tmp_path / "infra-elsewhere"
    repo.mkdir()
    target.mkdir()
    (repo / "infra").symlink_to(target)
    out = _cli(tree, "scope", str(repo))[1]
    assert (out["gcp_infrastructure"], out["unread"]) == (False, ["infra (symbolic link, not read)"]), out


def test_scope_caps_evidence_when_symlinks_push_it_past_the_limit(tree: Path, tmp_path: Path) -> None:
    repo, target = tmp_path / "repo", tmp_path / "elsewhere"
    repo.mkdir()
    target.mkdir()
    for i in range(12):
        (repo / f"link{i:02d}").symlink_to(target)
    (repo / "sub").mkdir()
    (repo / "sub" / "app.yaml").write_text("runtime: python312\n")
    out = _cli(tree, "scope", str(repo))[1]
    assert out["gcp_infrastructure"] is True and out["evidence"] == ["sub/app.yaml"] and len(out["unread"]) == 10, out


def test_an_ai_only_open_refuses_a_directory_another_skill_started(tree: Path, tmp_path: Path) -> None:
    plan = _plan_dir(tmp_path)
    (plan / ".phase-status.json").write_text("{}")
    code, out = _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))
    assert code == 1 and out["error"] == "directory_in_use" and ".phase-status.json" in out["detail"], out
    (plan / ".phase-status.json").unlink()
    (plan / "migration-plan-injection.json").write_text("{}")
    assert _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))[0] == 0


def test_a_damaged_record_next_to_another_skills_state_is_not_taken_over(tree: Path, tmp_path: Path) -> None:
    plan = _plan_dir(tmp_path)
    (plan / "ai-handoff.json").write_text("not json")
    (plan / ".phase-status.json").write_text("{}")
    code, out = _cli(tree, "ai-only", "open", str(plan), "--scan", str(_scan(tmp_path)))
    assert code == 1 and out["error"] == "directory_in_use", out
    assert (plan / "ai-handoff.json").read_text() == "not json"


def test_scope_lists_a_symlinked_deploy_file_as_unread(tree: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / ".github" / "workflows").mkdir(parents=True)
    (tmp_path / "deploy.yml").write_text("steps: []\n")
    (repo / ".github" / "workflows" / "deploy.yml").symlink_to(tmp_path / "deploy.yml")
    out = _cli(tree, "scope", str(repo))[1]
    assert (out["gcp_infrastructure"], out["unread"]) == (False, [".github/workflows/deploy.yml (symbolic link, not read)"]), out


def test_scope_lists_a_secret_named_terraform_file_as_unread(tree: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    (repo / "secret-manager.tf").write_text('provider "google" {}\n')
    (repo / ".env").write_text("X=1\n")
    out = _cli(tree, "scope", str(repo))[1]
    assert (out["gcp_infrastructure"], out["unread"]) == (False, ["secret-manager.tf (secret file, not read)"]), out


def test_scope_lists_a_secret_directory_as_unread_without_reading_it(tree: Path, tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    (repo / "secrets").mkdir(parents=True)
    (repo / "secrets" / "deploy.yaml").write_text("uses: google-github-actions/auth@v2\n")
    out = _cli(tree, "scope", str(repo))[1]
    assert (out["gcp_infrastructure"], out["evidence"], out["unread"]) == (False, [], ["secrets (secret directory, not read)"]), out
