"""Part 1 of the stage report contract tests: schema docs, manifest and shared constants."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
SKILL = PLUGIN / "skills" / "supabase-to-aws"
SHARED = SKILL / "references" / "shared"
MANIFEST = PLUGIN / "scripts" / "artifact-contracts.json"
VALIDATE_ARTIFACTS = PLUGIN / "scripts" / "validate-artifacts.py"
MODEL = SKILL / "scripts" / "stage-report-model.py"

STAGES = ("mobilize", "migrate", "modernize")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


model = _load("stage_report_model_for_contract_test", MODEL)
va = _load("validate_artifacts_for_stage_contract_test", VALIDATE_ARTIFACTS)


def _doc(stage: str) -> Path:
    return SHARED / f"schema-{stage}-results.md"


def _root_block(stage: str):
    heading = f"{stage}-results.json"
    blocks = [b for b in va.extract_blocks(_doc(stage)) if b.heading.strip("`") == heading and b.lang == "jsonc"]
    assert len(blocks) == 1, f"{stage}: expected one jsonc block under '{heading}'"
    return blocks[0]


def _parsed(stage: str):
    text, comments, keys = va.strip_jsonc(_root_block(stage).text)
    return json.loads(text), comments, keys


def _walk(value, visit, key=""):
    visit(key, value)
    if isinstance(value, dict):
        for k, child in value.items():
            _walk(child, visit, k)
    elif isinstance(value, list):
        for child in value:
            _walk(child, visit, key)


def _pipe_tokens(raw: str):
    parts = raw.split("|")
    if len(parts) >= 2 and all(re.fullmatch(r"[A-Za-z0-9_.:+\-/]+", p) for p in parts):
        return tuple(parts)
    return None


def _documented_enums(stage: str) -> dict:
    value, comments, keys = _parsed(stage)
    found: dict = {}
    for line, comment in comments.items():
        key = keys.get(line)
        enum = va._enum_from_comment(comment)
        if key and enum:
            found[key] = tuple(sorted(enum))

    def visit(key, node):
        if isinstance(node, str):
            tokens = _pipe_tokens(node)
            if tokens:
                found[key] = tuple(sorted(tokens))

    _walk(value, visit)
    return found


@pytest.mark.parametrize("stage", STAGES)
def test_schema_doc_has_one_jsonc_root_block_and_field_notes(stage: str) -> None:
    value, _, _ = _parsed(stage)
    assert value["schema_version"] == 1
    assert value["stage"] == stage
    text = _doc(stage).read_text(encoding="utf-8")
    assert "### Field notes" in text
    for word in model.STATUS_WORDS:
        assert f"`{word}`" in text, f"{stage}: status word '{word}' missing from Field notes"
    assert "secret" in text and "connection string" in text


@pytest.mark.parametrize("stage", STAGES)
def test_documented_enums_agree_with_the_model(stage: str) -> None:
    documented = _documented_enums(stage)
    expected = {k: tuple(sorted(v)) for k, v in model.SHAPE_ENUMS[stage].items()}
    assert documented == expected


@pytest.mark.parametrize("stage", STAGES)
def test_rule_enum_values_appear_in_the_doc(stage: str) -> None:
    text = _doc(stage).read_text(encoding="utf-8")
    for values in model.RULE_ENUMS.get(stage, {}).values():
        for value in values:
            assert value in text, f"{stage}: '{value}' not described in the schema doc"
    for outcome in model.POSITIVE_OUTCOMES[stage]:
        assert f"`{outcome}`" in text


def test_manifest_lists_the_three_results_artifacts() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entries = manifest["skills"]["supabase-to-aws"]
    for stage in STAGES:
        entry = entries[f"{stage}-results.json"]
        assert entry["shape"] == f"skills/supabase-to-aws/references/shared/schema-{stage}-results.md"
        assert entry["root_heading"] == f"{stage}-results.json"
        assert (PLUGIN / entry["shape"]).is_file()


def test_migrate_example_carries_the_live_numbers() -> None:
    value, _, _ = _parsed("migrate")
    rows = value["tables"]
    assert [r["name"] for r in rows] == [f"app_table_{i}" for i in range(1, 8)]
    assert [r["source_count"] for r in rows] == [3, 7, 10, 9, 10, 4, 0]
    assert all(r["source_count"] == r["target_count"] and r["source_md5"] == r["target_md5"] for r in rows)
    fourth = rows[3]
    assert fourth["dms_validation"] == "Mismatched records"
    assert fourth["decoded"]["conclusion"] == "representation_difference|data_difference|not_determined"
    assert "match" not in fourth


@pytest.mark.parametrize("stage", STAGES)
def test_example_passes_the_artifact_shape_check(stage: str, tmp_path: Path) -> None:
    value, _, _ = _parsed(stage)

    def pick(node):
        if isinstance(node, dict):
            return {k: pick(v) for k, v in node.items()}
        if isinstance(node, list):
            return [pick(v) for v in node]
        if isinstance(node, str):
            tokens = _pipe_tokens(node)
            return tokens[0] if tokens else node
        return node

    (tmp_path / f"{stage}-results.json").write_text(json.dumps(pick(value), indent=2), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(VALIDATE_ARTIFACTS), "--run-dir", str(tmp_path), "--skill", "supabase-to-aws", "--json"],
        capture_output=True, text=True, check=False,
    )
    # Shape errors (keys, types, enums) fail the test. The example is illustrative data, so the
    # cross-field stage rule (supabase-stage-results) may have its own opinion; it is tested elsewhere.
    errors = json.loads(result.stdout)["errors"]
    assert [e for e in errors if e["contract"] != "supabase-stage-results"] == [], result.stdout + result.stderr
    assert model.STAGES == STAGES
    assert len(model.STATUS_WORDS) == 4 and len(set(model.STATUS_WORDS)) == 4
    for stage in STAGES:
        ids = model.SECTION_IDS[stage]
        assert ids[0] == "summary" and len(set(ids)) == len(ids)
        assert set(model.SECTION_TITLES[stage]) == set(ids)
        assert model.PHASE_TITLES[stage].startswith("Supabase to Aurora PostgreSQL ")
        assert model.RESULTS_FILES[stage] == f"{stage}-results.json"


def test_new_scripts_and_docs_stay_under_the_line_budget() -> None:
    new_scripts = [SKILL / "scripts" / n for n in ("stage-report-model.py", "record-stage-result.py")]
    for path in list(SKILL.rglob("*.md")) + new_scripts:
        lines = len(path.read_text(encoding="utf-8").splitlines())
        assert lines < 800, f"{path.relative_to(SKILL)} has {lines} lines"


def test_new_files_hold_no_banned_phrases_or_identifiers() -> None:
    files = [_doc(s) for s in STAGES] + [MODEL, SKILL / "scripts" / "record-stage-result.py"]
    for path in files:
        text = path.read_text(encoding="utf-8")
        for phrase in model.BANNED_PHRASES:
            assert phrase not in text, f"{path.name} contains a banned phrase"
        assert not re.search(r"\b(master|slave|whitelist|blacklist)\b", text, re.I)
        assert not re.search(r"\b\d{12}\b", text.replace("111122223333", ""))


# ---------------------------------------------------------------------------
# Part 2: exit gates, registration, procedure doc parity, commands in the docs
# ---------------------------------------------------------------------------

REFS = SKILL / "references"
PHASE_FILES = {
    "mobilize": REFS / "phases" / "mobilize" / "mobilize.md",
    "migrate": REFS / "phases" / "migrate" / "migrate.md",
    "modernize": REFS / "phases" / "modernize" / "modernize.md",
}
STEP_FILES = [
    REFS / "phases" / "mobilize" / "mobilize.md",
    REFS / "phases" / "mobilize" / "mobilize-target.md",
    REFS / "phases" / "mobilize" / "mobilize-replication.md",
    REFS / "phases" / "migrate" / "migrate.md",
    REFS / "phases" / "migrate" / "migrate-cutover.md",
    REFS / "phases" / "modernize" / "modernize.md",
]
PROCEDURE = SHARED / "stage-reports.md"
SKILL_MD = SKILL / "SKILL.md"
RULES_MD = SHARED / "behavioral-rules.md"
README_MD = SHARED / "README.md"
ASSESS_CONFIRM = REFS / "phases" / "assess" / "assess-confirm.md"
# sha256 of the SKILL.md description after the PR review routing change (launch-with-aws for Lovable and Bolt apps, aws-amplify for other web apps): change it only with a deliberate routing decision.
DESCRIPTION_SHA256 = "73742f446230af7a5c6a3864fa29d6ff4665e15b6eed85a24064e6a425e532c5"
GATE = (
    "Set `phases.<stage>` to `completed` only after `<stage>-results.json` is written, "
    "`<stage>-report.html` and `<stage>-report.md` are rendered and validated, "
    "and the user has seen the report summary."
)
RESUME = (
    "Resume rule: if `<stage>-report.html` exists while `phases.<stage>` is `in_progress`, "
    "run the validator again and show the gate again."
)
RENDER_CMD = 'python3 "<SKILL_BASE>/scripts/render-stage-report.py" --stage {stage} --migration-dir "$MIGRATION_DIR"'
VALIDATE_CMD = 'python3 "<SKILL_BASE>/scripts/validate-stage-report.py" --stage {stage} --migration-dir "$MIGRATION_DIR"'
ARTIFACTS_CMD = 'python3 "<SKILL_BASE>/../../scripts/validate-artifacts.py" --run-dir "$MIGRATION_DIR" --skill supabase-to-aws'
EXPECTED_SCRIPTS = {
    "record-stage-result.py",
    "render-stage-report.py",
    "render-supabase-migration-plan.py",
    "stage-report-model.py",
    "stage-report-sections.py",
    "validate-stage-report.py",
    "validate-supabase-migration-plan.py",
}
NEW_DOCS = ["stage-reports.md", "schema-mobilize-results.md", "schema-migrate-results.md", "schema-modernize-results.md"]
NEW_SCRIPTS = [
    "record-stage-result.py", "render-stage-report.py", "validate-stage-report.py",
    "stage-report-model.py", "stage-report-sections.py",
]


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _concrete(text: str, stage: str) -> str:
    return text.replace("<stage>", stage)


@pytest.mark.parametrize("stage", STAGES)
def test_phase_file_ends_with_its_final_step_section(stage: str) -> None:
    text = _text(PHASE_FILES[stage])
    headings = re.findall(r"^## .*$", text, re.M)
    assert headings[-1] == f"## Final Step: {stage.capitalize()} Report"
    section = text[text.rindex(headings[-1]):]
    assert _concrete(GATE, stage) in section
    assert _concrete(RESUME, stage) in section
    assert RENDER_CMD.format(stage=stage) in section
    assert VALIDATE_CMD.format(stage=stage) in section
    assert ARTIFACTS_CMD in section
    assert len(section.splitlines()) <= 30


@pytest.mark.parametrize("stage", STAGES)
def test_phase_outline_links_to_the_final_step(stage: str) -> None:
    text = _text(PHASE_FILES[stage])
    assert f"[Final Step: {stage.capitalize()} Report](#final-step-{stage}-report)" in text


def test_mobilize_quick_navigation_has_a_final_step_row() -> None:
    assert "| Final Step | Render and validate the Mobilize report" in _text(PHASE_FILES["mobilize"])


def test_migrate_file_stays_within_its_line_budget() -> None:
    assert len(_text(PHASE_FILES["migrate"]).splitlines()) <= 760


def test_procedure_doc_has_the_exact_gate_resume_and_commands() -> None:
    text = _text(PROCEDURE)
    assert GATE in text
    assert RESUME in text
    assert RENDER_CMD.format(stage="<stage>") in text
    assert VALIDATE_CMD.format(stage="<stage>") in text
    assert ARTIFACTS_CMD in text
    assert len(text.splitlines()) < 300


def test_procedure_doc_names_the_four_status_words_and_the_record_helper() -> None:
    text = _text(PROCEDURE)
    for word in model.STATUS_WORDS:
        assert f"`{word}`" in text
    assert "record-stage-result.py" in text
    assert "Record points" in text


def _doc_sections(stage: str) -> list:
    lines = _text(PROCEDURE).splitlines()
    start = lines.index(f"{stage}:") + 1
    rows = []
    for line in lines[start:]:
        if line.startswith("|"):
            rows.append(line)
        elif rows:
            break
    cells = [[c.strip() for c in row.strip("|").split("|")] for row in rows[2:]]
    return [(c[0].strip("`"), c[1]) for c in cells]


@pytest.mark.parametrize("stage", STAGES)
def test_procedure_doc_sections_equal_the_model(stage: str) -> None:
    expected = [(sid, model.SECTION_TITLES[stage][sid]) for sid in model.SECTION_IDS[stage]]
    assert _doc_sections(stage) == expected


def test_skill_md_registers_the_gate_files_and_stays_small() -> None:
    text = _text(SKILL_MD)
    assert len(text.splitlines()) <= 260
    description = re.search(r'^description: "(.*)"$', text, re.M).group(1)
    assert len(description) <= 1024
    assert hashlib.sha256(description.encode("utf-8")).hexdigest() == DESCRIPTION_SHA256
    rows = {line.split("|")[1].strip(): line for line in text.splitlines() if re.match(r"\| \d\. ", line)}
    for phase in ("2. Mobilize", "3. Migrate", "4. Modernize"):
        row = next(v for k, v in rows.items() if k.startswith(phase))
        assert "report written, validated, and shown" in row and "stage-reports.md" in row
    assert RESUME in text
    for name in NEW_DOCS + NEW_SCRIPTS:
        assert name in text, f"SKILL.md omits {name}"
    context_rows = [line for line in text.splitlines() if line.startswith("| Mobilize, Migrate, Modernize")]
    assert any("stage-reports.md" in row for row in context_rows)
    assert any("schema-mobilize-results.md" in row and "schema-modernize-results.md" in row for row in context_rows)
    assert "mobilize-results.json" in text and "<stage>-report.md" in text


def test_behavioral_rules_state_the_gate() -> None:
    text = _text(RULES_MD)
    rule = next(line for line in text.splitlines() if line.startswith("11. "))
    assert "record-stage-result.py" in rule
    assert "`completed`" in rule and "validated report" in rule
    assert "verified" in rule and "not verified live" in rule and "not checked" in rule and "failed" in rule


def test_skill_md_short_form_carries_the_stage_report_rule() -> None:
    text = _text(SKILL_MD)
    block = text.split("## Non-negotiables")[1].split("\n---")[0]
    items = {int(m.group(1)): m.group(0) for m in re.finditer(r"^(\d+)\. .*$", block, re.M)}
    assert sorted(items) == list(range(1, len(items) + 1))
    stage_items = [v for v in items.values() if "record-stage-result.py" in v]
    assert len(stage_items) == 1, "the short form needs exactly one stage evidence and report item"
    item = stage_items[0]
    assert "validated" in item and "report" in item and "stage-reports.md" in item
    assert "behavioral-rules.md" in block and "wins" in block


def test_shared_readme_registers_every_new_file_and_artifact() -> None:
    text = _text(README_MD)
    for name in NEW_DOCS + NEW_SCRIPTS:
        assert f"`{name}`" in text or f"`scripts/{name}`" in text, f"README omits {name}"
    for stage in STAGES:
        for artifact in (f"{stage}-results.json", f"{stage}-report.html", f"{stage}-report.md"):
            assert artifact in text, f"README omits {artifact}"


def test_assess_fast_path_sentence_requires_the_mobilize_report_gate() -> None:
    text = _text(ASSESS_CONFIRM)
    assert "Mobilize report gate" in text and "Final Step: Mobilize Report" in text


def test_skill_scripts_equal_the_expected_set_and_stay_small() -> None:
    names = {p.name for p in (SKILL / "scripts").glob("*.py")}
    assert names == EXPECTED_SCRIPTS
    for name in names:
        lines = len(_text(SKILL / "scripts" / name).splitlines())
        assert lines < 800 or name.startswith(("render-supabase", "validate-supabase")), f"{name}: {lines}"


def test_procedure_doc_and_scripts_hold_no_banned_phrases_or_identifiers() -> None:
    from_ipv6 = _load("plan_validator_for_gate_test", SKILL / "scripts" / "validate-supabase-migration-plan.py")
    for path in [PROCEDURE] + [SKILL / "scripts" / n for n in NEW_SCRIPTS]:
        text = _text(path)
        for phrase in model.BANNED_PHRASES:
            assert phrase not in text, f"{path.name} contains a banned phrase"
        assert not re.search(r"\b(master|slave|whitelist|blacklist)\b", text, re.I), path.name
        assert not re.search(r"\b(Heroku|GCP|Azure)\b", text), path.name
        assert not re.search(r"\b\d{12}\b", text.replace("111122223333", "")), path.name
        assert not re.search(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", text), path.name
    assert not any(from_ipv6.find_ipv6_claim(p) for p in _text(PROCEDURE).split("\n"))


def test_record_lines_name_real_top_level_keys() -> None:
    pattern = re.compile(
        r"[Rr]ecord[^\n]*?`(mobilize|migrate|modernize)-results\.json` under ([^\n]*?) \(`references/shared/stage-reports\.md`"
    )
    seen = {stage: 0 for stage in STAGES}
    for path in STEP_FILES:
        for match in pattern.finditer(_text(path)):
            stage = match.group(1)
            top = set(_parsed(stage)[0])
            tokens = re.findall(r"`([^`]+)`", match.group(2))
            assert tokens, f"{path.name}: no key named"
            for token in tokens:
                root = re.split(r"[.\[]", token)[0]
                assert root in top, f"{path.name}: {token} is not a top-level key of {stage}-results.json"
            seen[stage] += 1
    assert all(count >= 3 for count in seen.values()), seen


def _doc_commands(prefix: str) -> list:
    found = []
    for path in [PROCEDURE] + STEP_FILES:
        for line in _text(path).splitlines():
            if line.strip().startswith(prefix):
                found.append((path.name, line.strip()))
    return found


def _run(command: str, migration_dir: Path, stage: str) -> subprocess.CompletedProcess:
    argv = shlex.split(command.replace("<SKILL_BASE>", str(SKILL)).replace("<stage>", stage))
    argv = [str(migration_dir) if token == "$MIGRATION_DIR" else token for token in argv]
    return subprocess.run(argv, capture_output=True, text=True, cwd=PLUGIN)


def test_record_commands_printed_in_the_docs_parse_and_run(tmp_path: Path) -> None:
    commands = _doc_commands('python3 "<SKILL_BASE>/scripts/record-stage-result.py"')
    assert len(commands) >= 2
    for name, command in commands:
        stage = re.search(r"--stage (\w+)", command).group(1)
        result = _run(command, tmp_path, stage)
        assert result.returncode == 0, f"{name}: {command}\n{result.stderr}"
        assert result.stdout.startswith("RECORDED "), result.stdout
        assert "Traceback" not in result.stderr
    assert (tmp_path / "mobilize-results.json").is_file()


@pytest.mark.parametrize("stage", STAGES)
def test_render_and_validate_commands_parse(stage: str, tmp_path: Path) -> None:
    for template in (RENDER_CMD, VALIDATE_CMD):
        result = _run(template.format(stage=stage), tmp_path, stage)
        assert result.returncode == 1, result.stderr  # parsed, then failed on the missing results file
        assert "Traceback" not in result.stderr
        assert "usage:" not in result.stderr
    assert not list(tmp_path.glob("*-report.*"))


def test_recording_conventions_cover_the_live_run_cases() -> None:
    text = (PLUGIN / "skills" / "supabase-to-aws" / "references" / "shared" / "stage-reports.md").read_text(encoding="utf-8")
    assert "## Recording conventions" in text
    section = text.split("## Recording conventions")[1].split("\n## ")[0]
    for needle in ("`state` `reused`", "`required: false`", "`path.rehearsal`", "`scope` `rehearsal`", "prefix", "`not recorded`", "`not_complete`", "`decisions.extension_check`"):
        assert needle in section, needle
    modernize = (PLUGIN / "skills" / "supabase-to-aws" / "references" / "phases" / "modernize" / "modernize.md").read_text(encoding="utf-8")
    assert "`not_complete`" in modernize.split("## Final Step: Modernize Report")[1]


TIME_SENTENCE = (
    "Take the time before a long step starts (instance or cluster creation, the data load, a task stop, the cutover) "
    "and record start, finish and duration with `record-stage-result.py` when it ends; "
    "a time not taken stays Not recorded and is never estimated."
)

# The Record lines of the steps that can take long: cluster and instance creation, the load, the cutover.
TIME_RECORD_FILES = [
    REFS / "phases" / "mobilize" / "mobilize.md",
    REFS / "phases" / "mobilize" / "mobilize-target.md",
    REFS / "phases" / "mobilize" / "mobilize-replication.md",
    REFS / "phases" / "migrate" / "migrate.md",
    REFS / "phases" / "migrate" / "migrate-cutover.md",
]


def test_the_agent_is_told_to_take_the_time_before_a_long_step() -> None:
    procedure = _text(PROCEDURE)
    record_points = procedure.split("## Record points")[1].split("\n## ")[0]
    assert TIME_SENTENCE in record_points
    for path in TIME_RECORD_FILES:
        lines = [line for line in _text(path).splitlines() if TIME_SENTENCE in line]
        assert lines, f"{path.name}: the time sentence is missing"
        for line in lines:
            assert line.startswith("Record") or "Record" in line.split(TIME_SENTENCE)[0], f"{path.name}: not on a Record line"
    migrate = sum(_text(path).count(TIME_SENTENCE) for path in TIME_RECORD_FILES if path.parent.name == "migrate")
    assert migrate >= 2


def test_the_manual_way_to_record_start_finish_and_duration_is_documented() -> None:
    text = _text(PROCEDURE)
    section = text.split("## Recording times")[1].split("\n## ")[0]
    for needle in ("date -u +%Y-%m-%dT%H:%M:%SZ", "timeline.started_at", "timeline.load_finished_at", "timeline.cutover_at", "timeline.events", "pilot.duration_seconds", "Never estimate"):
        assert needle in section, needle
