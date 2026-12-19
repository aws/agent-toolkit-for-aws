"""Tests for the `decisions.dms` contract and the `supabase-dms-decisions` rule in
scripts/validate-artifacts.py.

The rule is the machine check behind the Mobilize decision pass: a pre-created schema
(Method B) must run DMS with DO_NOTHING, and foreign keys need a bypass. These tests use
two valid goldens under fixtures/ and six invalid cases under tests/data/, plus copies built
in tmp_path for the phase and sibling-file behaviour.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "scripts" / "validate-artifacts.py"
GOLD = PLUGIN_ROOT / "fixtures" / "supabase-dms-decisions"
INVALID = PLUGIN_ROOT / "tests" / "data" / "supabase-dms-decisions-invalid"
PLAN_GATE = PLUGIN_ROOT / "fixtures" / "supabase-plan-gate" / "after-plan-saved"
MANIFEST = PLUGIN_ROOT / "scripts" / "artifact-contracts.json"
INTAKE = PLUGIN_ROOT / "skills" / "supabase-to-aws" / "references" / "shared" / "intake-catalog.md"

FILES = (".phase-status.json", "source-inventory.json", "preferences.json")


def _load():
    spec = importlib.util.spec_from_file_location("validate_artifacts_dms", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["validate_artifacts_dms"] = mod
    spec.loader.exec_module(mod)
    return mod


va = _load()


def _run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True,
                          cwd=str(PLUGIN_ROOT), env={"PYTHONDONTWRITEBYTECODE": "1", "PATH": "/usr/bin:/bin"})


def _validate(run_dir: Path, *extra):
    r = _run("--run-dir", str(run_dir), "--skill", "supabase-to-aws", "--json", *extra)
    return r.returncode, json.loads(r.stdout)


def _copy(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst)
    return dst


def _read(d: Path, name: str):
    return json.loads((d / name).read_text(encoding="utf-8"))


def _write(d: Path, name: str, obj) -> None:
    (d / name).write_text(json.dumps(obj, indent=2) + "\n", encoding="utf-8")


def _codes(report):
    return [(e["code"], e["message"]) for e in report["errors"]]


# case name -> (golden it must equal except for the listed edits, message stem)
CASES = {
    "missing-dms": ("method-b-with-fks",
                    "decisions.dms is required once Mobilize has started and decisions.path is online-dms or hybrid"),
    "method-b-truncate": ("method-b-with-fks", "schema_method B needs target_prep_mode DO_NOTHING"),
    "fks-without-bypass": ("method-b-with-fks",
                           "source-inventory.json lists foreign keys, so fk_bypass must not be none"),
    "method-a-with-fks": ("method-b-with-fks", "schema_method A cannot create foreign keys; use Method B"),
    "method-a-do-nothing": ("method-a-simple", "schema_method A needs DROP_AND_CREATE or TRUNCATE_BEFORE_LOAD"),
    "empty-reason": ("method-b-with-fks", "reasons.plugin must be a non-empty string"),
}

# The preferences.json paths each invalid case is allowed to change, relative to its golden.
ALLOWED_DIFF = {
    "missing-dms": {"decisions.dms"},
    "method-b-truncate": {"decisions.dms.target_prep_mode"},
    "fks-without-bypass": {"decisions.dms.fk_bypass"},
    "method-a-with-fks": {"decisions.dms.schema_method", "decisions.dms.target_prep_mode"},
    "method-a-do-nothing": {"decisions.dms.target_prep_mode"},
    "empty-reason": {"decisions.dms.reasons.plugin"},
}


def _diff(a, b, path=""):
    """Dotted paths where two JSON values differ."""
    if isinstance(a, dict) and isinstance(b, dict):
        out = set()
        for k in set(a) | set(b):
            p = f"{path}.{k}" if path else k
            if k not in a or k not in b:
                out.add(p)
            else:
                out |= _diff(a[k], b[k], p)
        return out
    return set() if a == b else {path}


# --------------------------------------------------------------------------- goldens


@pytest.mark.parametrize("name", ["method-b-with-fks", "method-a-simple"])
def test_golden_passes(name):
    code, report = _validate(GOLD / name)
    assert code == 0 and report["errors"] == [], report["errors"]
    assert report["checked_artifacts"] >= 2


def test_golden_values_match_the_brief():
    b = _read(GOLD / "method-b-with-fks", "preferences.json")["decisions"]["dms"]
    a = _read(GOLD / "method-a-simple", "preferences.json")["decisions"]["dms"]
    assert (b["schema_method"], b["plugin"], b["target_prep_mode"], b["fk_bypass"]) == (
        "B", "test_decoding", "DO_NOTHING", "after_connect_script")
    assert (a["schema_method"], a["plugin"], a["target_prep_mode"], a["fk_bypass"]) == (
        "A", "test_decoding", "DROP_AND_CREATE", "none")
    assert _read(GOLD / "method-b-with-fks", "source-inventory.json")["foreign_keys"]["count"] > 0
    assert _read(GOLD / "method-a-simple", "source-inventory.json")["foreign_keys"]["count"] == 0
    for g in (a, b):
        assert set(g["reasons"]) == {"schema_method", "plugin", "target_prep_mode", "fk_bypass"}
        assert all(isinstance(v, str) and v.strip() for v in g["reasons"].values())


def test_goldens_are_picked_up_by_the_fixtures_run():
    r = _run("--fixtures")
    assert r.returncode == 0, r.stdout[-800:]


# --------------------------------------------------------------------------- invalid cases


@pytest.mark.parametrize("name", sorted(CASES))
def test_invalid_case_is_rejected_with_the_right_message(name):
    code, report = _validate(INVALID / name)
    assert code == 1
    stem = CASES[name][1]
    hits = [m for c, m in _codes(report) if c == "RULE_VIOLATION" and stem in m]
    assert hits, _codes(report)
    # one deliberate defect: nothing else is reported
    assert len(report["errors"]) == 1, _codes(report)


@pytest.mark.parametrize("name", sorted(CASES))
def test_invalid_case_differs_from_its_golden_only_where_intended(name):
    golden = CASES[name][0]
    for f in FILES:
        g, c = _read(GOLD / golden, f), _read(INVALID / name, f)
        diff = _diff(g, c)
        if f == "preferences.json":
            assert diff <= ALLOWED_DIFF[name] and diff, (name, diff)
        else:
            assert not diff, (name, f, diff)


# --------------------------------------------------------------------------- phase awareness


def test_assess_fixture_with_dms_path_and_no_decisions_dms_still_passes():
    code, report = _validate(PLAN_GATE)
    assert _read(PLAN_GATE, "preferences.json")["decisions"]["path"] == "hybrid"
    assert _read(PLAN_GATE, ".phase-status.json")["phases"]["mobilize"] == "pending"
    assert code == 0, _codes(report)


def test_same_preferences_without_phase_status_fail_closed(tmp_path):
    d = _copy(PLAN_GATE, tmp_path / "run")
    (d / ".phase-status.json").unlink()
    code, report = _validate(d)
    assert code == 1
    assert any("decisions.dms is required" in m for _, m in _codes(report))


def test_same_preferences_with_mobilize_in_progress_fail(tmp_path):
    d = _copy(PLAN_GATE, tmp_path / "run")
    status = _read(d, ".phase-status.json")
    status["phases"]["mobilize"] = "in_progress"
    _write(d, ".phase-status.json", status)
    code, report = _validate(d)
    assert code == 1
    assert any("decisions.dms is required" in m for _, m in _codes(report))


def test_malformed_phase_status_fails_closed(tmp_path):
    d = _copy(PLAN_GATE, tmp_path / "run")
    (d / ".phase-status.json").write_text("{not json", encoding="utf-8")
    code, report = _validate(d)
    assert code == 1
    assert any("decisions.dms is required" in m for _, m in _codes(report))


@pytest.mark.parametrize("path", ["offline", "online-native-replication"])
def test_non_dms_path_without_decisions_dms_passes_even_when_mobilize_started(tmp_path, path):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    prefs["decisions"]["path"] = path
    del prefs["decisions"]["dms"]
    _write(d, "preferences.json", prefs)
    code, report = _validate(d)
    assert code == 0, _codes(report)


def test_offline_path_with_valid_decisions_dms_passes(tmp_path):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    prefs["decisions"]["path"] = "offline"
    _write(d, "preferences.json", prefs)
    code, report = _validate(d)
    assert code == 0, _codes(report)


def test_offline_path_with_invalid_decisions_dms_fails(tmp_path):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    prefs["decisions"]["path"] = "offline"
    prefs["decisions"]["dms"]["target_prep_mode"] = "TRUNCATE_BEFORE_LOAD"
    _write(d, "preferences.json", prefs)
    code, report = _validate(d)
    assert code == 1
    assert any("schema_method B needs target_prep_mode DO_NOTHING" in m for _, m in _codes(report))


# --------------------------------------------------------------------------- shape and siblings


def test_unknown_enum_value_is_an_enum_violation(tmp_path):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    prefs["decisions"]["dms"]["schema_method"] = "C"
    _write(d, "preferences.json", prefs)
    code, report = _validate(d)
    assert code == 1
    assert any(e["code"] == "ENUM_VIOLATION" and e["path"].endswith("dms.schema_method") for e in report["errors"])


@pytest.mark.parametrize("key", ["schema_method", "plugin", "target_prep_mode", "fk_bypass", "reasons"])
def test_missing_dms_key_is_missing_required(tmp_path, key):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    del prefs["decisions"]["dms"][key]
    _write(d, "preferences.json", prefs)
    code, report = _validate(d)
    assert code == 1
    assert any(e["code"] == "MISSING_REQUIRED" and e["path"].endswith(f"dms.{key}") for e in report["errors"]), \
        report["errors"]


def test_unknown_dms_key_is_reported(tmp_path):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    prefs["decisions"]["dms"]["extra"] = "x"
    _write(d, "preferences.json", prefs)
    code, report = _validate(d)
    assert code == 1
    assert any(e["code"] == "UNKNOWN_KEY" for e in report["errors"])


def test_missing_source_inventory_skips_the_foreign_key_rules(tmp_path):
    d = _copy(INVALID / "fks-without-bypass", tmp_path / "run")
    (d / "source-inventory.json").unlink()
    code, report = _validate(d)
    assert code == 0, _codes(report)
    d2 = _copy(INVALID / "method-a-with-fks", tmp_path / "run2")
    (d2 / "source-inventory.json").write_text("not json", encoding="utf-8")
    _, report = _validate(d2)
    # the broken inventory is reported by the shape check; the rule itself neither crashes
    # nor raises a RULE_VIOLATION
    assert not any(c == "RULE_VIOLATION" for c, _ in _codes(report)), _codes(report)


def test_non_integer_foreign_key_count_skips_the_foreign_key_rules(tmp_path):
    d = _copy(INVALID / "fks-without-bypass", tmp_path / "run")
    inv = _read(d, "source-inventory.json")
    inv["foreign_keys"]["count"] = "31"
    _write(d, "source-inventory.json", inv)
    code, report = _validate(d)
    assert not any(c == "RULE_VIOLATION" for c, _ in _codes(report))


def test_method_a_with_do_nothing_and_foreign_keys_reports_both_rules(tmp_path):
    d = _copy(GOLD / "method-b-with-fks", tmp_path / "run")
    prefs = _read(d, "preferences.json")
    prefs["decisions"]["dms"]["schema_method"] = "A"
    _write(d, "preferences.json", prefs)
    _, report = _validate(d)
    msgs = [m for _, m in _codes(report)]
    assert any("cannot create foreign keys" in m for m in msgs)
    assert any("needs DROP_AND_CREATE or TRUNCATE_BEFORE_LOAD" in m for m in msgs)


# --------------------------------------------------------------------------- manifest and docs


def test_self_check_passes():
    r = _run("--self-check")
    assert r.returncode == 0, r.stdout


def test_manifest_attaches_the_rule_to_supabase_preferences():
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    entry = manifest["skills"]["supabase-to-aws"]["preferences.json"]
    assert entry["rules"] == ["supabase-dms-decisions"]
    assert entry["_rules_why"]


def test_manifest_naming_an_unknown_rule_fails_with_schema_parse(tmp_path):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["skills"]["supabase-to-aws"]["preferences.json"]["rules"] = ["no-such-rule"]
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    r = _run("--self-check", "--manifest", str(path), "--json")
    assert r.returncode == 1
    errors = json.loads(r.stdout)["errors"]
    assert any(e["code"] == "SCHEMA_PARSE" and "no-such-rule" in e["message"] for e in errors)


def test_manifest_rules_must_be_a_list(tmp_path):
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    manifest["skills"]["supabase-to-aws"]["preferences.json"]["rules"] = "supabase-dms-decisions"
    path = tmp_path / "manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    r = _run("--self-check", "--manifest", str(path), "--json")
    assert r.returncode == 1
    assert any(e["code"] == "SCHEMA_PARSE" for e in json.loads(r.stdout)["errors"])


def test_rule_violation_is_a_registered_error_code():
    assert "RULE_VIOLATION" in va.ERROR_CODES
    assert "RULE_VIOLATION" in (va.__doc__ or "")
    assert set(va.RULES) == {"supabase-dms-decisions", "supabase-stage-results"}


def test_script_stays_python_39_compatible():
    import ast
    ast.parse(SCRIPT.read_text(encoding="utf-8"), feature_version=(3, 9))


def test_intake_catalog_documents_decisions_dms():
    text = INTAKE.read_text(encoding="utf-8")
    block = text.split("## `preferences.json`")[1].split("### `.phase-status.json`")[0]
    for token in ('"dms": {', '"schema_method": "A|B"', '"plugin": "test_decoding|pglogical"',
                  '"target_prep_mode": "DO_NOTHING|DROP_AND_CREATE|TRUNCATE_BEFORE_LOAD"',
                  '"fk_bypass": "after_connect_script|manual_drop|none"', '"reasons": {', '"<decision_key>": "..."'):
        assert token in block, token
    assert "recorded together under `decisions.dms`" in text.split("## `preferences.json`")[0]
    notes = block.split("```", 2)[2]
    assert "Assess does not write it" in notes
    assert "`RULE_VIOLATION`" in notes and "scripts/validate-artifacts.py" in notes
    checklist = text.split("## Validation checklist")[1]
    assert "decisions.dms" not in checklist
