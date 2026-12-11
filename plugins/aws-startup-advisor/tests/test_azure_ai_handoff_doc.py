"""azure-to-aws runs its AI Clarify, Design, Estimate and Generate in bedrock-migration-assessment: the handoff doc and the phase files that call it."""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

import jsonschema
import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
AZURE = SKILLS / "azure-to-aws"
BMA = SKILLS / "bedrock-migration-assessment"
HANDOFF_DOC = AZURE / "references" / "shared" / "ai-handoff.md"
SCRIPT = AZURE / "scripts" / "bma-handoff.py"
PHASES = AZURE / "references" / "phases"
RUBRIC = AZURE / "references" / "design-refs" / "ai.md"
DELETED = ("clarify/clarify-ai.md", "clarify/clarify-ai-only.md", "design/design-ai.md", "estimate/estimate-ai.md",
           "generate/generate-artifacts-ai.md")
DELETED_SHARED = ("references/shared/schema-design-aws-ai.md",)
PRUNED_VENDORED = ("ai/ai-capability-catalog.json", "ai/bedrock-quotas.md", "ai/design-ref-harness.md")
VENDORED = AZURE / "references" / "vendored"
TRADITIONAL_FIXTURE = PLUGIN_ROOT / "fixtures" / "azure-traditional-ml"
CONTRACTS = PLUGIN_ROOT / "scripts" / "contracts"


def _doc() -> str:
    return HANDOFF_DOC.read_text(encoding="utf-8")


def _section(text: str, heading: str) -> str:
    start = text.index(heading)
    rest = text[start + len(heading):]
    end = re.search(r"^## ", rest, re.M)
    return text[start:start + len(heading) + (end.start() if end else len(rest))]


def _script():
    spec = importlib.util.spec_from_file_location("azure_bma_handoff_doc", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _frontmatter(rel: str) -> str:
    return (PHASES / rel).read_text(encoding="utf-8").split("---", 2)[1]


def test_azure_no_longer_ships_its_own_ai_phases() -> None:
    for rel in DELETED:
        assert not (PHASES / rel).exists(), rel
    for rel in DELETED_SHARED:
        assert not (AZURE / rel).exists(), rel
    assert RUBRIC.is_file()


def test_no_azure_file_names_a_deleted_ai_phase_by_its_stem() -> None:
    stems = ("clarify-ai", "clarify-ai-only", "design-ai", "estimate-ai", "generate-artifacts-ai", "generate-ai")
    for path in AZURE.rglob("*.md"):
        if "vendored" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for match in re.finditer(r"(?<![\w-])(" + "|".join(map(re.escape, stems)) + r")(?![\w-])(?!\.json)", text):
            before = text[max(0, match.start() - 120):match.start()]
            assert "<BMA_BASE>" in before or "bedrock-migration-assessment" in before or "assessment's" in before, \
                f"{path.relative_to(AZURE)} names {match.group(1)}"


def test_pruned_vendored_files_are_gone_with_their_readme_rows() -> None:
    readme = (VENDORED / "README.md").read_text(encoding="utf-8")
    for rel in PRUNED_VENDORED:
        assert not (VENDORED / rel).exists(), rel
        assert f"`{rel}`" not in readme, rel


def test_every_kept_vendored_ai_file_has_a_reader() -> None:
    texts = [p.read_text(encoding="utf-8") for p in AZURE.rglob("*") if p.is_file() and p.suffix in (".md", ".py")
             and "vendored" not in p.relative_to(AZURE).parts]
    pending = {p for p in (VENDORED / "ai").iterdir() if p.is_file()}
    reached = True
    while reached:
        reached = {p for p in pending if any(p.name in text for text in texts)}
        pending -= reached
        texts += [p.read_text(encoding="utf-8") for p in reached if p.suffix == ".md"]
    assert not pending, sorted(p.name for p in pending)


def test_no_azure_file_names_a_deleted_ai_phase() -> None:
    names = [Path(rel).name for rel in DELETED]
    for path in AZURE.rglob("*.md"):
        rel = path.relative_to(AZURE).as_posix()
        if "vendored" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for name in names:
            for match in re.finditer(r"(?<![\w-])" + re.escape(name), text):
                before = text[max(0, match.start() - 120):match.start()]
                assert "<BMA_BASE>" in before or "bedrock-migration-assessment" in before, f"{rel} names {name}"


@pytest.mark.parametrize("phase", ["clarify/clarify.md", "design/design.md", "estimate/estimate.md", "generate/generate.md"])
def test_no_phase_loads_an_ai_fragment(phase: str) -> None:
    front = _frontmatter(phase)
    assert "_id: ai" not in front, phase
    for rel in DELETED:
        assert rel not in front, (phase, rel)


@pytest.mark.parametrize("assembler", ["clarify/clarify-assemble.md", "design/design-assemble.md", "estimate/estimate-assemble.md",
                                       "generate/generate-assemble.md"])
def test_no_assembler_reads_an_ai_fragment(assembler: str) -> None:
    assert "ai (fragment contribution" not in _frontmatter(assembler), assembler


# --------------------------------------------------------------------------- the route matrix

def _tree(tmp_path: Path, state: str) -> Path:
    root = tmp_path / "skills"
    (root / "azure-to-aws" / "scripts").mkdir(parents=True)
    shutil.copy(SCRIPT, root / "azure-to-aws" / "scripts" / SCRIPT.name)
    if state != "absent":
        shutil.copytree(BMA, root / "bedrock-migration-assessment", ignore=shutil.ignore_patterns("__pycache__"))
    if state == "tampered":
        (root / "bedrock-migration-assessment" / "scripts" / "readiness.py").unlink()
    return root


def _route(tmp_path: Path, state: str, infra: bool, infra_only: bool, ai_source: str | None = "azure_openai") -> dict:
    root = _tree(tmp_path, state)
    run = tmp_path / ".migration" / "1130-1800"
    run.mkdir(parents=True)
    if ai_source is not None:
        (run / "ai-workload-profile.json").write_text(json.dumps({
            "summary": {"ai_source": ai_source}, "models": [{"model_id": "gpt-4o", "service": "azure_openai"}]}))
    if infra:
        (run / "azure-resource-inventory.json").write_text(json.dumps({"resources": [{"azure_type": "Microsoft.Web/serverfarms"}]}))
    args = [sys.executable, str(root / "azure-to-aws" / "scripts" / SCRIPT.name), "route", str(run)] + (["--infra-only"] if infra_only else [])
    return json.loads(subprocess.run(args, capture_output=True, text=True, timeout=120).stdout)


def _route_rows() -> dict[tuple[str, str], str]:
    table = _section(_doc(), "## Step 1: Route")
    rows = {}
    for line in table.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 3 and cells[0].startswith("`") and cells[0] != "`route`":
            key = (cells[0].strip("`"), cells[1].strip("`"))
            assert key not in rows, key
            rows[key] = cells[2]
    return rows


@pytest.mark.parametrize("state", ["present", "absent", "tampered"])
@pytest.mark.parametrize("infra", [True, False], ids=["infra", "ai-only"])
@pytest.mark.parametrize("infra_only", [False, True], ids=["default", "infra-only"])
def test_every_route_the_script_prints_has_exactly_one_row(state, infra, infra_only, tmp_path: Path) -> None:
    out = _route(tmp_path, state, infra, infra_only)
    key = (out["route"], out.get("reason", "—"))
    rows = _route_rows()
    assert key in rows, f"no row for {key}: {sorted(rows)}"
    action = rows[key]
    if out["route"] == "stop":
        assert "stop" in action.lower() and "`message`" in action
    if out["route"] == "defer":
        assert "deferred" in action and "`message`" in action and "Step 2" not in action
    if out["route"] == "delegate":
        assert "Step 2" in action


@pytest.mark.parametrize("ai_source, route", [(None, "no_ai"), ("other", "traditional_ml")])
@pytest.mark.parametrize("state", ["present", "absent"])
def test_routes_that_never_reach_the_assessment_have_a_row(ai_source, route, state, tmp_path: Path) -> None:
    out = _route(tmp_path, state, True, False, ai_source)
    assert out["route"] == route
    action = _route_rows()[(route, "—")]
    assert "Step 2" not in action
    if route == "traditional_ml":
        assert "design-refs/ai.md" in action and "Runs without a handoff record" in action


def test_the_route_table_has_no_row_the_script_cannot_print() -> None:
    printable = {("no_ai", "—"), ("traditional_ml", "—"), ("delegate", "—"), ("defer", "bma_absent"), ("defer", "bma_tampered"),
                 ("defer", "user_chose_infra_only"), ("stop", "bma_required"), ("stop", "bma_tampered")}
    assert set(_route_rows()) == printable


def test_a_tampered_sibling_offers_infra_only_only_when_infrastructure_moves() -> None:
    row = _route_rows()[("stop", "bma_tampered")]
    assert "--infra-only" in row and "infrastructure" in row


# --------------------------------------------------------------------------- the handoff steps

def test_handoff_runs_the_script_commands_in_order() -> None:
    doc = _doc()
    order = ["handoff probe", "handoff route", "discover-app-code.md", "handoff convert", "<BMA_BASE>/SKILL.md",
             "handoff host-answers", "handoff accept"]
    positions = [doc.lower().index(step.lower()) for step in order]
    assert positions == sorted(positions), list(zip(order, positions))
    assert '--scan "$MIGRATION_DIR/ai-workload-profile.scan.json"' in doc
    assert "AZURE_TO_AWS" in doc and "ai-workload-profile.neutral.json" in doc


def test_every_handoff_command_quotes_its_path_arguments() -> None:
    commands = re.findall(r"`HANDOFF ([a-z-]+)([^`]*)`", _doc())
    assert commands
    for name, args in commands:
        for token in args.split():
            if "$" in token or "/" in token:
                assert token.startswith('"') and token.endswith('"'), (name, token)


def test_handoff_defines_both_bases() -> None:
    paths = _section(_doc(), "## Paths")
    assert "`<BMA_BASE>`" in paths and "`bma_base`" in paths and "absolute" in paths
    assert "`<AZURE_BASE>`" in paths
    assert "`<SKILL_BASE>`" in paths and "never under `<AZURE_BASE>`" in paths


def test_every_path_the_handoff_names_exists() -> None:
    doc = _doc()
    bma_paths = set(re.findall(r"<BMA_BASE>/([\w./-]+\.(?:md|py))", doc))
    azure_paths = set(re.findall(r"<AZURE_BASE>/([\w./-]+\.(?:md|py))", doc))
    assert bma_paths and azure_paths
    for rel in bma_paths:
        assert (BMA / rel).is_file(), rel
    for rel in azure_paths:
        assert (AZURE / rel).is_file(), rel


def test_probe_checks_every_assessment_file_the_handoff_loads() -> None:
    loaded = set(re.findall(r"<BMA_BASE>/([\w./-]+\.(?:md|py))", _doc()))
    assert loaded <= set(_script().REQUIRED_FILES), loaded - set(_script().REQUIRED_FILES)


def test_handoff_names_one_stop_after_per_wired_phase() -> None:
    table = _section(_doc(), "## Phase entry points")
    for phase in ("clarify", "design", "estimate", "generate"):
        assert re.search(rf"\| {phase.title()}\s*\| `{phase}`", table), phase
    assert "generate-artifacts-ai.md" not in table and "§ Step: AI track" not in table


def test_generate_row_names_every_file_accept_copies() -> None:
    script = _script()
    row = next(line for line in _section(_doc(), "## Phase entry points").splitlines() if line.startswith("| Generate"))
    new = [name for name in script.THROUGH_FILES["generate"] if name not in script.THROUGH_FILES["estimate"]]
    assert new == ["generation-ai.json"]
    for name in new:
        assert f"`{name}`" in row, name
    assert f"`{script.AI_MIGRATION}/`" in row


def test_only_the_opt_in_generate_writes_stop_after_generate() -> None:
    entry = _section(_doc(), "## Phase entry points")
    assert "Generate is opt-in" in entry and "only then write `stop_after` `generate`" in entry
    assert "Generate does not use this file" not in _doc()


def test_runs_without_a_handoff_record_list_every_file_an_earlier_version_wrote() -> None:
    legacy = _section(_doc(), "## Runs without a handoff record")
    item = next(line for line in legacy.splitlines() if line.startswith("1. "))
    for name in ("`aws-design-ai.json`", "`estimation-ai.json`", "`generation-ai.json`", "`ai-migration/`"):
        assert name in item, name
    assert "copying `ai-migration/` first" in item


def test_generate_removes_ai_files_an_earlier_version_wrote_beside_a_handoff_record() -> None:
    section = _section(_doc(), "## Generate files from an earlier version")
    item = next(line for line in section.splitlines() if line.startswith("1. "))
    assert "`generation-ai.json` when it exists and `artifacts` does not list it" in item
    assert "every file under `ai-migration/` that `artifacts` does not list" in item
    assert "`STARTUP_PROGRAMS.md` when `preferences.json` has neither" in item
    assert "move every listed file out of `$MIGRATION_DIR`" in section
    assert "confirm" in section and "copying `ai-migration/` first" in section
    assert "on every route" in section and "`traditional_ml`" in section and "deferred" in section
    assert "no `ai-handoff.json` has no recorded files" in section
    for route in ("traditional_ml", "no_ai"):
        assert "except § Generate files from an earlier version" in _route_rows()[(route, "—")], route
    assert "no `ai-workload-profile.json`" in section
    entry = _section(_doc(), "## Phase entry points")
    assert "§ Generate files from an earlier version" in entry


def test_handoff_error_table_covers_every_error_the_commands_print() -> None:
    source = SCRIPT.read_text(encoding="utf-8")
    printed = (set(re.findall(r'HandoffError\("([a-z_]+)"', source)) | set(re.findall(r'"error": "([a-z_]+)"', source))
               | set(re.findall(r'_read_json\([^)]*, "([a-z_]+)"\)', source)) | set(re.findall(r' else "([a-z_]+)", result\["detail"\]', source)))
    named = set(re.findall(r"^\| `([a-z_]+)`", _section(_doc(), "## Errors"), re.M)) - {"error"}
    assert "filesystem_error" in printed
    assert printed <= named, printed - named
    assert named <= printed, named - printed


def test_convert_conflict_offers_both_ways_forward() -> None:
    errors = _section(_doc(), "## Errors")
    row = next(line for line in errors.splitlines() if line.startswith("| `convert_conflict`"))
    assert "--infra-only" in row and "bedrock-migration-assessment on its own" in row and "ask" in row.lower()


# --------------------------------------------------------------------------- phase wiring

@pytest.mark.parametrize(("file", "phase"), [("clarify/clarify.md", "clarify"), ("design/design.md", "design"),
                                             ("estimate/estimate.md", "estimate")])
def test_each_phase_calls_the_handoff_for_its_own_phase(file, phase) -> None:
    text = (PHASES / file).read_text(encoding="utf-8")
    assert "references/shared/ai-handoff.md" in text, file
    assert f"`<phase>` `{phase}`" in text and "ai-handoff.json" in text, file


@pytest.mark.parametrize("file", ["design/design.md", "estimate/estimate.md"])
def test_ai_track_lines_send_each_route_to_one_place(file) -> None:
    text = (PHASES / file).read_text(encoding="utf-8")
    track = _section(text, "## Step: AI track")
    lines = [line for line in track.splitlines() if line.startswith(("1. ", "2. ", "3. ", "4. ", "5. "))]
    assert len(lines) == 5, lines
    assert "first line that matches" in track
    assert "does not exist" in lines[0] and "`ai-workload-profile.json`" in lines[0]
    assert "`other`" in lines[1] and "design-refs/ai.md" in lines[1]
    assert "`ai-handoff.json` does not exist" in lines[2] and "Runs without a handoff record" in lines[2]
    assert "`deferred`" in lines[3] and "skip" in lines[3].lower()
    assert "`<phase>`" in lines[4] and "Step 4" in lines[4]


@pytest.mark.parametrize("file", ["design/design.md", "estimate/estimate.md"])
def test_a_delegate_run_names_its_traditional_ai_items(file) -> None:
    track = _section((PHASES / file).read_text(encoding="utf-8"), "## Step: AI track")
    names = track[track.index("Traditional-AI items"):]
    assert "document_extraction" in names and "cognitive_" in names and "azure_ml" in names
    assert "design-refs/ai.md" in names


def test_runs_without_a_handoff_record_skip_the_traditional_route() -> None:
    legacy = _section(_doc(), "## Runs without a handoff record")
    for name in ("aws-design-ai.json", "estimation-ai.json", "Step 1", "`clarify`", "confirm", "`other`"):
        assert name in legacy, name


def test_clarify_runs_the_handoff_once_between_the_assembler_and_the_postconditions() -> None:
    text = (PHASES / "clarify" / "clarify.md").read_text(encoding="utf-8")
    run = _section(text, "## Step: Run the phase")
    items = [line for line in run.splitlines() if re.match(r"\d\. ", line)]
    assert "clarify-assemble.md" in items[1] and "AI handoff" in items[2] and "once" in items[2] and "_postconditions" in items[3]
    handoff = _section(text, "## Step: AI handoff")
    assert "a `defer` route" in handoff and "item 4" in handoff
    assert "traditional_ml" in handoff


def test_clarify_postcondition_accepts_each_route() -> None:
    front = _frontmatter("clarify/clarify.md")
    rule = next(line for line in front.splitlines() if "ai-handoff.json" in line)
    assert "deferred" in rule and "ai_preferences_source.assessment_dir" in rule and "`other`" in rule.replace("'", "`")
    assert "startup_program_status" not in front
    for line in front.splitlines():
        if any(key in line for key in ("licensing is set", "identity is set", "cpu_architecture is set", "clarify-assemble.md pass")):
            assert '_assert: "WHEN azure-resource-inventory.json exists:' in line, line


# --------------------------------------------------------------------------- the traditional_ml writer

def _load(name: str) -> dict:
    return json.loads((TRADITIONAL_FIXTURE / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize(("artifact", "schema"), [("aws-design-ai.json", "aws-design-ai.schema.json"),
                                                  ("estimation-ai.json", "estimation-ai.schema.json")])
def test_the_traditional_route_writes_the_neutral_contract(artifact: str, schema: str) -> None:
    contract = json.loads((CONTRACTS / schema).read_text(encoding="utf-8"))
    jsonschema.validate(_load(artifact), contract)


def test_the_traditional_design_maps_every_workload_to_an_aws_service() -> None:
    profile, design = _load("ai-workload-profile.json"), _load("aws-design-ai.json")
    assert profile["summary"]["ai_source"] == "other"
    blocks = design["design_blocks"]
    assert [b["workload_id"] for b in blocks] == [w["workload_id"] for w in profile["workloads"]]
    assert all(b["target_bedrock_model"] is None and b["target_aws_service"] for b in blocks)
    assert design["metadata"]["ai_sources"] == [] and design["metadata"]["bedrock_models_selected"] == []


def test_the_traditional_estimate_lists_every_block_as_not_estimated() -> None:
    design, estimate = _load("aws-design-ai.json"), _load("estimation-ai.json")
    listed = [(s["workload_id"], s["target_aws_service"]) for s in estimate["services_not_estimated"]]
    assert listed == [(b["workload_id"], b["target_aws_service"]) for b in design["design_blocks"]]
    assert estimate["cost_comparison"]["projected_bedrock_monthly"] is None
    assert estimate["cost_by_source"] == [] and estimate["model_comparison"] == []


def test_the_rubric_has_writer_sections_for_both_phases() -> None:
    rubric = RUBRIC.read_text(encoding="utf-8")
    design = _section(rubric, "## Write the design")
    estimate = _section(rubric, "## Write the estimate")
    assert "references/vendored/ai/schema-design-aws-ai.md" in design and "target_aws_service" in design
    assert "services_not_estimated[]" in estimate and "not_token_priced" in estimate
    assert "references/vendored/ai/schema-estimate-ai.md" in estimate


# --------------------------------------------------------------------------- contracts and shared files

def test_artifact_contracts_use_the_neutral_ai_schemas_for_azure() -> None:
    manifest = json.loads((PLUGIN_ROOT / "scripts" / "artifact-contracts.json").read_text(encoding="utf-8"))
    azure = manifest["skills"]["azure-to-aws"]
    assert "aws-design-ai.json" not in azure
    assert azure["estimation-ai.json"] == {"json_schema": "scripts/contracts/estimation-ai.schema.json"}
    text = json.dumps(azure)
    for rel in DELETED:
        assert rel not in text, rel


@pytest.mark.parametrize("name", ["schema-design-aws-ai.md", "schema-estimate-ai.md", "schema-generate-ai.md"])
def test_shared_ai_contracts_name_azure_as_a_copier(name: str) -> None:
    text = (SKILLS / "shared" / "ai" / name).read_text(encoding="utf-8")
    for rel in DELETED:
        assert f"skills/azure-to-aws/references/phases/{rel}" not in text, rel
    assert "Azure's current `design-ai.md`" not in text and "Azure's `estimate-ai.md`" not in text
    assert "skills/azure-to-aws/references/shared/ai-handoff.md" in text


def test_pricing_parity_check_reads_no_deleted_file() -> None:
    script = (PLUGIN_ROOT / "scripts" / "check-bedrock-pricing-parity.py").read_text(encoding="utf-8")
    for rel in DELETED:
        assert rel not in script, rel


def test_skill_md_points_ai_work_at_the_assessment() -> None:
    skill = (AZURE / "SKILL.md").read_text(encoding="utf-8")
    assert "references/shared/ai-handoff.md" in skill and "agent-advisor" in skill
    assert "bedrock-migration-assessment" in skill
    recovery = skill[skill.index("**Invalid JSON**"):skill.index("**Unrecognized phase**")]
    assert "ai-handoff.json" in recovery


def test_report_decision_core_reads_the_neutral_spend_key() -> None:
    core = (AZURE / "references" / "shared" / "report-decision-core.md").read_text(encoding="utf-8")
    assert "`current_costs.monthly_ai_spend`" in core and "azure_monthly_ai_spend" not in core


# --------------------------------------------------------------------------- Generate on the assessment

GENERATE = PHASES / "generate"


def _generate() -> str:
    return (GENERATE / "generate.md").read_text(encoding="utf-8")


def test_design_deletes_a_skill_written_ai_design_when_it_defers() -> None:
    track = _section((PHASES / "design" / "design.md").read_text(encoding="utf-8"), "## Step: AI track")
    deferred = next(line for line in track.splitlines() if line.startswith("4. "))
    assert "`deferred`" in deferred and "delete" in deferred and "`aws-design-ai.json`" in deferred


def test_generate_ai_track_sends_each_route_to_one_place() -> None:
    track = _section(_generate(), "## Step: AI track")
    lines = [line for line in track.splitlines() if re.match(r"\d\. ", line)]
    assert len(lines) == 5, lines
    assert "first line that matches" in track
    assert "does not exist" in lines[0] and "`ai-workload-profile.json`" in lines[0]
    assert "`other`" in lines[1] and "ai_artifacts_not_generated" in lines[1]
    assert "`ai-handoff.json` does not exist" in lines[2] and "Runs without a handoff record" in lines[2]
    assert "`deferred`" in lines[3] and "skip" in lines[3].lower()
    assert "Step 4" in lines[4] and "`<phase>` `generate`" in lines[4]
    before = track[:track.index("1. ")]
    assert "§ Generate files from an earlier version" in before
    assert "When `generation-ai.json`, `ai-migration/`, or `STARTUP_PROGRAMS.md` exists" in before and "whether or not `ai-workload-profile.json` exists" in before


def test_generate_runs_the_handoff_in_the_main_window_before_dispatch() -> None:
    run = _section(_generate(), "## Step: Run the phase")
    items = [line for line in run.splitlines() if re.match(r"\d\. ", line)]
    handoff = next(i for i, line in enumerate(items) if "Step: AI track" in line)
    precheck = next(i for i, line in enumerate(items) if "Artifact pre-check" in line)
    worker = next(i for i, line in enumerate(items) if "(worker)" in line)
    assert handoff < precheck < worker, items
    assert "MAIN WINDOW" in items[handoff]


def test_generate_postconditions_require_the_copied_generate_output() -> None:
    front = _frontmatter("generate/generate.md")
    rule = next(line for line in front.splitlines() if "_assert" in line and "through" in line and "generation-ai.json" in line)
    assert "status other than deferred" in rule and "'other'" in rule
    assert "deferred or absent: there is no generation-ai.json and no ai-migration/ directory" in rule
    assert "'other'): there is no generation-ai.json and no ai-migration/ directory" in rule
    assert "through 'generate'" in rule and "ai-migration/" in rule and "SHA-256" in rule
    produces = front.split("_produces:")[1].split("_advances_to")[0]
    assert "generation-ai.json" in produces and "ai-migration/" in produces and "STARTUP_PROGRAMS.md" in produces
    assert "WHEN aws-design-ai.json exists: this phase wrote no generation-ai.json" not in front


def test_only_the_traditional_route_records_ai_artifacts_not_generated() -> None:
    assemble = (GENERATE / "generate-assemble.md").read_text(encoding="utf-8")
    step = _section(assemble, "## Step 1: Account for every designed service")
    sentence = step[:step.index("Walk `aws-design.json`")]
    assert "ai_artifacts_not_generated" in sentence and "`other`" in sentence
    assert "Generate writes no AI migration artifacts yet" not in assemble
    assert "ai_artifacts_not_generated" not in _section(_generate(), "## Step: Run the phase")


def test_generate_writes_startup_programs_from_the_merged_preference_paths() -> None:
    fragment = (GENERATE / "generate-startup-programs.md").read_text(encoding="utf-8")
    assert fragment.split("---", 2)[1].strip().startswith("_fragment: startup-programs")
    for path in ("startup_constraints.startup_program_status.value", "ai_constraints.ai_monthly_spend.value",
                 "agentic_profile.is_agentic"):
        assert path in fragment, path
    assert re.search(r"(?<![.\w])startup_program_status(?![.\w])", fragment.replace("`startup_program_status`", "")) is None
    front = _frontmatter("generate/generate.md")
    assert "_file: phases/generate/generate-startup-programs.md" in front
    assert "startup-programs (fragment contribution" in (GENERATE / "generate-assemble.md").read_text(encoding="utf-8")
    run = _section(_generate(), "## Step: Run the phase")
    assert "validate-startup-program-artifacts.py" in run
    assert "terraform apply" not in fragment, "an AI-only run has no Terraform"
    assert "`startup_constraints.startup_program_status` is absent, render the `unknown` branch" in fragment
    assert "`ai_constraints.ai_monthly_spend` is absent, omit the AI monthly spend line" in fragment


def test_no_generate_or_gate_file_reads_the_old_ai_design_shape() -> None:
    files = [GENERATE / "generate.md", GENERATE / "generate-assemble.md", GENERATE / "generate-artifacts-report.md",
             GENERATE / "generate-startup-programs.md", PHASES / "estimate" / "estimate-assemble.md"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert "code_migration.migration_path" not in text and "code_migration.openrouter_path" not in text, path.name


def test_the_handoff_doc_and_the_delegate_message_name_the_same_phases(tmp_path: Path) -> None:
    out = _route(tmp_path, "present", True, False)
    assert out["route"] == "delegate"
    assert out["message"] == "AI Clarify, Design, Estimate, and Generate run in bedrock-migration-assessment."
    entry = _section(_doc(), "## Phase entry points")
    for phase in ("Clarify", "Design", "Estimate", "Generate"):
        assert re.search(rf"^\| {phase}\s*\|", entry, re.M), phase


def test_the_decision_gate_promises_ai_artifacts_only_on_the_assessment_route() -> None:
    text = (PHASES / "estimate" / "estimate-assemble.md").read_text(encoding="utf-8")
    gate = text[text.index("When `aws-design-ai.json` also exists"):text.index('**The "Assumptions behind this number" block**')]
    assert "bedrock-migration-assessment" in gate and "`other`" in gate
    assert "this version does not generate the AI migration scripts" not in gate
    assert "[C] Generate the AI migration artifacts and the migration report" in gate


def test_skill_md_treats_generate_as_incomplete_until_the_handoff_accepted_it() -> None:
    skill = (AZURE / "SKILL.md").read_text(encoding="utf-8")
    check = skill[skill.index("**Partial-write check:**"):skill.index("2. Present the inferred status")]
    assert "Generate is completed only if" in check and "`through` `generate`" in check
    assert "`generation-*.json`" not in check
    assert "AI migration scripts are not generated yet" not in skill


# --------------------------------------------------------------------------- Discover and the report

DISCOVER = PHASES / "discover" / "discover.md"


def test_discover_skips_its_usage_readers_when_the_assessment_is_installed() -> None:
    run = _section(DISCOVER.read_text(encoding="utf-8"), "## Step: Run the phase")
    rule = run[run.index("**Usage readers when bedrock-migration-assessment is installed.**"):]
    rule = rule[:rule.index("### OpenAI usage-API consent + capture")]
    assert "bma-handoff.py\" probe" in rule or "bma-handoff.py probe" in rule
    assert "<AZURE_BASE>" in rule and "references/shared/ai-handoff.md" in rule
    for name in ("discover-openai-api.md", "discover-openrouter-api.md", "discover-anthropic-api.md"):
        assert name in rule, name
    for manifest in ("openai-capture/", "openrouter-capture/", "anthropic-capture/"):
        assert manifest in rule, manifest
    assert "resume rule" in rule
    assert run.index("**Usage readers when") < run.index("### OpenAI usage-API consent + capture")


def test_accept_copies_the_usage_profiles_discover_skipped() -> None:
    script = _script()
    front = DISCOVER.read_text(encoding="utf-8").split("---", 2)[1]
    for name in script.USAGE_PROFILES:
        assert name in front, name


REPORT = GENERATE / "generate-artifacts-report.md"
GUARDRAIL_STEP = "== 6. Bedrock budget and cost anomaly monitor"


def test_report_keys_cost_guardrails_on_the_assessment_setup_script() -> None:
    text = REPORT.read_text(encoding="utf-8")
    assert "bedrock_monitoring.tf" not in text
    guardrails = text[text.index("### Azure add-ons — Appendix G cost guardrails"):]
    guardrails = guardrails[:guardrails.index("\n### ", 1)]
    assert "ai-migration/setup_bedrock.sh" in guardrails and GUARDRAIL_STEP in guardrails
    assert 'BUDGET_USD="${BUDGET_USD:-<amount>}"' in guardrails and 'BUDGET_SERVICES="${BUDGET_SERVICES:-<services>}"' in guardrails
    assert "Never add an Inference profiles row" in guardrails and "--execute" in guardrails
    params = text[text.index("### Parameters"):text.index("### Declared exceptions")]
    row = next(line for line in params.splitlines() if line.startswith("| ⟨cost_guardrail_rows⟩"))
    assert "Appendix G cost guardrails" in row and "setup_bedrock.sh" in row
    pack = next(line for line in params.splitlines() if line.startswith("| ⟨pack_extras⟩"))
    assert "ai-migration/" in pack and "STARTUP_PROGRAMS.md" in pack and "not generate" not in pack


def test_report_no_longer_says_generate_writes_no_ai_artifacts() -> None:
    text = REPORT.read_text(encoding="utf-8")
    assert "Generate writes no AI migration artifacts yet" not in text
    assert "no `generation-ai.json` or `ai-migration/` yet" not in text
    assert "the AI migration scripts are not generated in this version" not in text


def test_assessment_fixture_setup_script_carries_the_guardrail_step() -> None:
    setup = (PLUGIN_ROOT / "fixtures" / "bma-generate-same-model" / "ai-migration" / "setup_bedrock.sh").read_text(encoding="utf-8")
    assert GUARDRAIL_STEP in setup and 'BUDGET_USD="${BUDGET_USD:-' in setup and 'BUDGET_SERVICES="${BUDGET_SERVICES:-' in setup


# --------------------------------------------------------------------------- shared contracts

def test_artifact_contracts_map_azure_generation_ai_to_the_neutral_schema() -> None:
    azure = json.loads((PLUGIN_ROOT / "scripts" / "artifact-contracts.json").read_text(encoding="utf-8"))["skills"]["azure-to-aws"]
    assert azure["generation-ai.json"] == {"json_schema": "scripts/contracts/generation-ai.schema.json"}


def test_shared_generate_contract_names_azure_as_a_copier() -> None:
    text = (SKILLS / "shared" / "ai" / "schema-generate-ai.md").read_text(encoding="utf-8")
    status = _section(text, "## Status")
    assert "skills/azure-to-aws/references/shared/ai-handoff.md" in status
    assert "generate-artifacts-ai.md" not in text
    assert "For `azure-to-aws` this is a target-only contract" not in text


@pytest.mark.parametrize("name", ["schema-design-aws-ai.md", "schema-estimate-ai.md", "schema-generate-ai.md"])
def test_shared_ai_contracts_cite_no_deleted_azure_file(name: str) -> None:
    text = (SKILLS / "shared" / "ai" / name).read_text(encoding="utf-8")
    assert "generate-artifacts-ai.md" not in text
    assert "references/shared/schema-design-aws-ai.md" not in text
