"""Contract tests for the third convergence pass of the supabase-to-aws fix round.

Pins: the Method A text (documented fact, one prep-mode rule everywhere, checked against the validator),
Route C in every list of IPv6-only choices, the DMS pilot task bookkeeping, the pilot skip check and the
wording of the dry-run sentence and the facts-table evidence cells.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
REFS = SKILL_DIR / "references"
FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-stage-reports"
PREREQ = "shared/prerequisites-and-connectivity.md"
DMS_DOC = "https://docs.aws.amazon.com/dms/latest/userguide/CHAP_BestPractices.html"
METHOD_A_RULE = ("DMS automatic table creation (Method A) takes `DROP_AND_CREATE`, or `TRUNCATE_BEFORE_LOAD` for tables "
                 "that no foreign key references, and not `DO_NOTHING`")
PLAIN_WORD_FILES = ("phases/mobilize/mobilize.md", "phases/mobilize/mobilize-replication.md", "phases/migrate/migrate.md")


def _ref(rel: str) -> str:
    return (REFS / rel).read_text(encoding="utf-8")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def _line(text: str, start: str) -> str:
    found = [line for line in text.splitlines() if line.startswith(start)]
    assert len(found) == 1, (start, len(found))
    return found[0]


def _plain_words_line(rel: str) -> str:
    text = _ref(rel)
    found = [line for line in text.splitlines() if "Method B needs `DO_NOTHING`" in line and "fk_bypass" in line]
    assert len(found) == 1, rel
    return found[0]


# ---------------------------------------------------------------- 1: Method A, documented fact and skill rule
@pytest.mark.parametrize("rel", PLAIN_WORD_FILES)
def test_method_a_text_is_the_documented_fact_and_the_skill_rule(rel: str) -> None:
    line = _plain_words_line(rel)
    assert "cannot create foreign keys" not in line
    assert not re.search(r"\bcan(?:not|'t)\b|\blimitation\b", line, re.I)
    assert "AWS documents that DMS supports basic schema migration, including the creation of tables and primary keys" in line
    assert "does not automatically create secondary indexes, foreign keys, user accounts and so on" in line
    assert f"({DMS_DOC}), read 2026-12-18)" in line.replace("[Best practices for AWS DMS](", "(")
    assert "a source with foreign keys goes to Method B (Decision 1)" in line
    # the skill's own term is named in full on first use in the file
    assert line.index("DMS automatic table creation (Method A)") < line.index("Method A", line.index("DMS automatic table creation (Method A)") + 5)


def test_no_skill_file_says_method_a_cannot_create_foreign_keys() -> None:
    for path in SKILL_DIR.rglob("*"):
        if path.is_file() and path.suffix in (".md", ".py", ".json") and "__pycache__" not in path.parts:
            text = path.read_text(encoding="utf-8")
            assert "Method A cannot" not in text, path.name
            assert "cannot create foreign keys" not in text, path.name


def test_decision_5_states_the_documented_fact_with_its_source() -> None:
    text = _ref("phases/mobilize/mobilize.md")
    section = text.split("### Decision 5: DMS Target Table Preparation Mode", 1)[1].split("### Decision 6", 1)[0]
    assert DMS_DOC in section and "read 2026-12-18" in section
    assert "DMS creates tables and primary keys; add secondary indexes, foreign keys and other objects after the load" in section


# ---------------------------------------------------------------- 2: one prep-mode rule everywhere, checked against the validator
def _validator_accepted_modes(tmp_path: Path) -> set[str]:
    va = _load("validate_artifacts_third_pass", PLUGIN_ROOT / "scripts" / "validate-artifacts.py")
    accepted = set()
    for mode in ("DO_NOTHING", "DROP_AND_CREATE", "TRUNCATE_BEFORE_LOAD"):
        value = {"decisions": {"dms": {"schema_method": "A", "plugin": "test_decoding", "target_prep_mode": mode, "fk_bypass": "none"}}}
        out: list = []
        va.rule_supabase_dms_decisions(value, tmp_path, "preferences.json", out)
        if not [f for f in out if f.path == "decisions.dms.target_prep_mode"]:
            accepted.add(mode)
    return accepted


def test_the_method_a_prep_mode_rule_is_the_same_in_the_docs_and_the_validator(tmp_path: Path) -> None:
    documented = set(re.findall(r"`([A-Z_]+)`", METHOD_A_RULE.split(", and not")[0]))
    assert documented == {"DROP_AND_CREATE", "TRUNCATE_BEFORE_LOAD"}
    assert _validator_accepted_modes(tmp_path) == documented
    for rel in PLAIN_WORD_FILES:
        assert METHOD_A_RULE in _plain_words_line(rel), rel


def test_every_place_that_names_a_method_a_prep_mode_carries_the_same_rule() -> None:
    decision_5 = _ref("phases/mobilize/mobilize.md").split("### Decision 5: DMS Target Table Preparation Mode", 1)[1].split("### Decision 6", 1)[0]
    assert "└── YES → DROP_AND_CREATE" in decision_5
    assert "TRUNCATE_BEFORE_LOAD only for tables that no foreign key references" in decision_5
    assert "DO_NOTHING is not used for Method A" in decision_5
    tree = _ref("phases/mobilize/mobilize.md")
    assert "Use TargetTablePrepMode: DROP_AND_CREATE (rule and the TRUNCATE_BEFORE_LOAD exception: Decision 5)" in tree
    assert "DROP_AND_CREATE, or TRUNCATE_BEFORE_LOAD for tables no foreign key references (Method A)" in tree
    assert "Method A: `DROP_AND_CREATE` (or `TRUNCATE_BEFORE_LOAD` for tables that no foreign key references, Decision 5)" in _ref("phases/migrate/migrate.md")
    assert "`TRUNCATE_BEFORE_LOAD` only for tables that no foreign key references" in _ref("phases/mobilize/mobilize-target.md")
    # no line that ties Method A to TRUNCATE_BEFORE_LOAD leaves out the foreign key condition
    for path in REFS.rglob("*.md"):
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if "Method A" in line and "TRUNCATE_BEFORE_LOAD" in line:
                assert re.search(r"no foreign key references?", line), (path.name, number)


# ---------------------------------------------------------------- 3: Route C in every list of IPv6-only choices
def _ipv6_lists() -> dict:
    """Name -> function returning the line. The lines are read inside each test, so the module collects on any tree."""
    skill = lambda: (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    return {
        "SKILL.md IPv6-only row": lambda: _line(skill(), "| Source is IPv6-only"),
        "SKILL.md Aurora is private": lambda: _line(skill(), "- **Aurora is private**"),
        "behavioral rule 7": lambda: _line(_ref("shared/behavioral-rules.md"), "7. **IPv6-only Supabase sources"),
        "mobilize.md IPv6 only": lambda: _line(_ref("phases/mobilize/mobilize.md"), "- **IPv6 only**"),
        "mobilize.md routes sentence": lambda: _line(_ref("phases/mobilize/mobilize.md"), "For an IPv6-only source the routes are"),
        "strategy-reference external connectivity": lambda: _line(_ref("shared/strategy-reference.md"), "- External connectivity: for online migration from IPv6-only"),
        "feature-mapping-platform routes": lambda: _line(_ref("shared/feature-mapping-platform.md"), "- The routes for an IPv6-only source"),
        "assess-decisions IPv6-only branch": lambda: next(l.strip() for l in _ref("phases/assess/assess-decisions.md").splitlines() if "NO (IPv6-only source)" in l),
        "assess-analysis production row": lambda: next(l for l in _ref("phases/assess/assess-analysis.md").splitlines() if l.startswith("2. **Production, zero-downtime needed")),
        "intake-catalog Q22": lambda: _line(_ref("shared/intake-catalog.md"), "| Q22 |"),
        "mobilize-replication online routes": lambda: next(l for l in _ref("phases/mobilize/mobilize-replication.md").splitlines() if "For an IPv6-only source the online routes" in l),
        "report-template online route paragraph": lambda: next(l for l in _ref("shared/report-template.md").splitlines() if "the online route is DMS in dual-stack mode" in l),
    }
@pytest.mark.parametrize("where", sorted(_ipv6_lists()))
def test_a_list_of_ipv6_only_choices_names_route_c(where: str) -> None:
    assert "Route C" in _ipv6_lists()[where](), where
def test_the_method_table_in_the_ipv6_section_has_a_route_c_row() -> None:
    text = _ref(PREREQ)
    table = text.split("| Method | Use for IPv6-only Supabase? | Notes |", 1)[1].split("#### Verification status", 1)[0]
    rows = [r for r in table.splitlines() if r.startswith("| DMS")]
    assert any("Route A" in r for r in rows) and any("Route B2" in r for r in rows)
    route_c = [r for r in rows if "Route C" in r]
    assert len(route_c) == 1
    assert "the user verifies it in their own environment" in route_c[0]


def test_route_c_is_listed_without_a_ranking_word() -> None:
    for where, read in _ipv6_lists().items():
        line = read()
        for sentence in re.split(r"(?<=[.;])\s+", line):
            if "Route C" in sentence:
                assert not re.search(r"\b(?:best|recommended|preferred|default|cheapest|fastest|safest)\b", sentence, re.I), (where, sentence)


# ---------------------------------------------------------------- 4: DMS pilot task bookkeeping
def _pilot_section() -> str:
    text = _ref("phases/migrate/migrate-cutover.md")
    return text.split("## DMS Pilot Load on a Table Subset", 1)[1].split("## Offline Validation", 1)[0]


def test_the_pilot_task_is_recorded_with_a_delete_command_and_removed_in_cleanup() -> None:
    section = _pilot_section()
    assert "aws dms delete-replication-task --replication-task-arn <pilot-task-arn> --region <aws-region>" in section
    appended = re.search(r"--append resources '(\{.*?\})'", section)
    assert appended, "the pilot task must be appended to resources"
    row = json.loads(appended.group(1))
    assert row["type"] == "dms-replication-task" and row["name"] == "dms-pilot-<project-name>"
    assert row["delete_command"].startswith("aws dms delete-replication-task") and row["state"] == "created"
    cleanup = _ref("phases/migrate/migrate-cutover.md").split("### DMS Cleanup on the Source", 1)[1].split("2. Find the slot", 1)[0]
    assert "pilot task `dms-pilot-<project-name>`" in cleanup and "delete command is in its `resources` row" in cleanup


def test_emptying_the_pilot_tables_is_one_truncate_statement() -> None:
    section = _pilot_section()
    assert "`TRUNCATE TABLE <schema>.<pilot_table_1>, <schema>.<pilot_table_2> CASCADE;`" in section
    assert "separate `TRUNCATE` commands fail on a table that a foreign key references" in section


# ---------------------------------------------------------------- 5: pilot skip check
@pytest.fixture(scope="module")
def stage_validator():
    return _load("stage_validator_third_pass", SKILL_DIR / "scripts" / "validate-stage-report.py")


def _run(tmp_path: Path, pilot: dict, size_gb: object) -> Path:
    run = tmp_path / "run"
    shutil.copytree(FIXTURES / "complete-run", run)
    results = json.loads((run / "mobilize-results.json").read_text(encoding="utf-8"))
    results["pilot"] = pilot
    (run / "mobilize-results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    inventory = json.loads((run / "source-inventory.json").read_text(encoding="utf-8"))
    if size_gb is None:
        inventory["database"].pop("size_gb", None)
    else:
        inventory["database"]["size_gb"] = size_gb
    (run / "source-inventory.json").write_text(json.dumps(inventory, indent=2) + "\n", encoding="utf-8")
    return run


SKIP = {"ran": False, "status": "not checked", "reason": "Decision 9: small, simple database; pilot skipped"}
DEFERRAL = {"ran": False, "status": "not checked", "reason": "The DMS pilot is the first Migrate load on a table subset"}


def _has(errors: list, needle: str) -> bool:
    return any(needle in e for e in errors)


def test_a_decision_9_skip_on_a_small_source_passes_and_the_same_skip_on_a_large_source_does_not(stage_validator, tmp_path: Path) -> None:
    assert stage_validator.validate_results("mobilize", _run(tmp_path / "small", dict(SKIP), 4.2)) == []
    # The same pilot, with only the size changed, is refused. The 5377f2c validator has no pilot clause and returns [] here.
    errors = stage_validator.validate_results("mobilize", _run(tmp_path / "large", dict(SKIP), 250.5))
    assert _has(errors, "a Decision 9 pilot skip applies only to a database under 10 GB")


def test_a_skip_whose_reason_is_the_deferral_sentence_is_rejected(stage_validator, tmp_path: Path) -> None:
    errors = stage_validator.validate_results("mobilize", _run(tmp_path, dict(DEFERRAL), 4.2))
    assert _has(errors, "pilot reason is the deferral sentence but deferred_to is not migrate")


def test_the_same_deferral_sentence_with_deferred_to_migrate_passes_and_is_refused_at_migrate(stage_validator, tmp_path: Path) -> None:
    deferred = {**DEFERRAL, "deferred_to": "migrate"}
    run = _run(tmp_path / "deferred", deferred, 4.2)
    assert stage_validator.validate_results("mobilize", run) == []
    assert stage_validator._pilot_state(deferred) == "deferred"
    # The deferred pilot is enforced at Migrate: a complete DMS verdict is refused while it is still deferred.
    errors = stage_validator.validate_results("migrate", run)
    assert _has(errors, "pilot in mobilize-results.json is still deferred to Migrate")


@pytest.mark.parametrize("size", [10, 10.0, 250.5])
def test_a_skip_on_a_source_of_10_gb_or_more_is_rejected(stage_validator, tmp_path: Path, size: float) -> None:
    errors = stage_validator.validate_results("mobilize", _run(tmp_path, dict(SKIP), size))
    assert _has(errors, "a Decision 9 pilot skip applies only to a database under 10 GB")


@pytest.mark.parametrize("size", [None, "unknown", True])
def test_a_skip_with_no_recorded_size_is_rejected(stage_validator, tmp_path: Path, size: object) -> None:
    errors = stage_validator.validate_results("mobilize", _run(tmp_path, dict(SKIP), size))
    assert _has(errors, "a Decision 9 pilot skip needs database.size_gb in source-inventory.json")


# ---------------------------------------------------------------- 6: dry-run sentence and facts-table evidence
def test_the_dry_run_sentence_says_network_design_and_commands_only_everywhere() -> None:
    for path in REFS.rglob("*.md"):
        text = path.read_text(encoding="utf-8")
        assert "without a connection to a Supabase host" not in text, path.name
        assert "no connection to a Supabase host" not in text, path.name
    text = _ref(PREREQ)
    assert text.count("checked the network design and the commands only") >= 2


def test_the_facts_table_rows_carry_version_and_date_or_neutral_wording() -> None:
    table = _ref(PREREQ).split("## Connectivity Routes: Facts", 1)[1].split("## DMS Connectivity Prerequisites", 1)[0]
    rows = {r.split("|")[1].strip(): r for r in table.splitlines() if r.startswith("| ") and not r.startswith("| Route") and not r.startswith("| -")}
    private = next(r for k, r in rows.items() if k.startswith("Native logical replication, direct, private Aurora"))
    assert "[observed, Aurora PostgreSQL 17.6 and 17.9, 2026-10 and 2026-12]" in private
    assert "timed out on 17.6 and 17.9 (observed, 2026-10 and 2026-12)" in private
    offline = next(r for k, r in rows.items() if k.startswith("Offline dump and restore"))
    assert "exercised in the small-copy path" not in offline
    assert offline.rstrip().endswith("| documented; no run of this route is recorded in this table |")

# ---------------------------------------------------------------- 7: the pilot is enforced at Migrate (user decision 12)
def test_a_complete_dms_verdict_without_a_readable_mobilize_results_file_is_an_error(stage_validator, tmp_path: Path) -> None:
    run = tmp_path / "run"
    shutil.copytree(FIXTURES / "complete-run", run)
    assert stage_validator.validate_results("migrate", run) == []
    (run / "mobilize-results.json").unlink()
    errors = stage_validator.validate_results("migrate", run)
    assert _has(errors, "needs mobilize-results.json in the run folder as valid JSON")
@pytest.mark.parametrize("rel", ["shared/schema-mobilize-results.md", "phases/mobilize/mobilize-replication.md", "phases/migrate/migrate.md", "phases/mobilize/mobilize.md"])
def test_the_text_says_the_pilot_is_enforced_at_migrate(rel: str) -> None:
    assert re.search(r"pilot is enforced (?:at Migrate|here)", _ref(rel)), rel
