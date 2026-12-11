"""Tests for the stage result record helper (record-stage-result.py)."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "skills" / "supabase-to-aws" / "scripts"
HELPER = SCRIPTS / "record-stage-result.py"
NOW = "2026-05-12T11:00:00Z"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


rec = _load("record_stage_result_for_test", HELPER)


@pytest.fixture()
def run_dir(tmp_path: Path, monkeypatch) -> Path:
    monkeypatch.setenv("STAGE_RECORD_NOW", NOW)
    (tmp_path / ".phase-status.json").write_text(json.dumps({"migration_id": "0512-1030"}), encoding="utf-8")
    (tmp_path / "source-inventory.json").write_text(json.dumps({"project": {"ref": "example-project"}}), encoding="utf-8")
    return tmp_path


def _results(run_dir: Path, stage: str = "mobilize") -> dict:
    return json.loads((run_dir / f"{stage}-results.json").read_text(encoding="utf-8"))


def _cli(run_dir: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, STAGE_RECORD_NOW=NOW)
    return subprocess.run(
        [sys.executable, str(HELPER), "--migration-dir", str(run_dir), *args],
        capture_output=True, text=True, env=env, check=False,
    )


def test_set_creates_skeleton_and_stamps(run_dir: Path) -> None:
    code = rec.main(["--migration-dir", str(run_dir), "--stage", "mobilize",
                     "--set", "decisions.network_consent", '{"status": "verified", "source": "chat"}'])
    assert code == 0
    doc = _results(run_dir)
    assert doc["schema_version"] == 1 and doc["stage"] == "mobilize"
    assert doc["run_id"] == "0512-1030" and doc["project"] == "example-project"
    assert doc["generated_at"] == NOW
    assert doc["decisions"]["network_consent"]["recorded_at"] == NOW
    assert doc["resources"] == [] and doc["open_items"] == []


def test_each_stage_has_its_own_skeleton(run_dir: Path) -> None:
    for stage, key in (("migrate", "tables"), ("modernize", "checklist")):
        assert rec.main(["--migration-dir", str(run_dir), "--stage", stage, "--set", "verdict.outcome", '"blocked"']) == 0
        doc = _results(run_dir, stage)
        assert doc["stage"] == stage and doc[key] == []


def test_append_and_upsert(run_dir: Path) -> None:
    base = ["--migration-dir", str(run_dir), "--stage", "migrate"]
    assert rec.main(base + ["--append", "tables", '{"name": "app_table_1", "source_count": 3}']) == 0
    assert rec.main(base + ["--append", "tables", '{"name": "app_table_2", "source_count": 7}']) == 0
    assert rec.main(base + ["--upsert", "tables", "name", '{"name": "app_table_1", "source_count": 4}']) == 0
    assert rec.main(base + ["--upsert", "tables", "name", '{"name": "app_table_3", "source_count": 10}']) == 0
    names = [row["name"] for row in _results(run_dir, "migrate")["tables"]]
    assert names == ["app_table_1", "app_table_2", "app_table_3"]
    assert _results(run_dir, "migrate")["tables"][0]["source_count"] == 4


def test_set_with_index_path_and_file_variants(run_dir: Path, tmp_path_factory) -> None:
    base = ["--migration-dir", str(run_dir), "--stage", "mobilize"]
    row_file = tmp_path_factory.mktemp("values") / "row.json"
    row_file.write_text(json.dumps({"type": "aurora-cluster", "name": "example-cluster", "state": "created"}), encoding="utf-8")
    assert rec.main(base + ["--append-file", "resources", str(row_file)]) == 0
    assert rec.main(base + ["--set", "resources[0].state", '"kept"']) == 0
    assert _results(run_dir)["resources"][0]["state"] == "kept"
    assert rec.main(base + ["--set-file", "decisions.target", str(row_file)]) == 0
    assert rec.main(base + ["--upsert-file", "resources", "name", str(row_file)]) == 0
    assert len(_results(run_dir)["resources"]) == 1


def test_recorded_at_is_not_overwritten_and_only_for_status_words(run_dir: Path) -> None:
    base = ["--migration-dir", str(run_dir), "--stage", "modernize"]
    row = {"item": "backup_retention", "status": "verified", "source": "describe", "recorded_at": "2026-01-01T00:00:00Z"}
    assert rec.main(base + ["--append", "checklist", json.dumps(row)]) == 0
    assert rec.main(base + ["--set", "cost", '{"status": "not measured"}']) == 0
    doc = _results(run_dir, "modernize")
    assert doc["checklist"][0]["recorded_at"] == "2026-01-01T00:00:00Z"
    assert "recorded_at" not in doc["cost"]


def test_only_verified_and_failed_rows_get_recorded_at(run_dir: Path) -> None:
    """A not checked or not verified live row carries a reason `instead of source and recorded_at`."""
    base = ["--migration-dir", str(run_dir), "--stage", "mobilize"]
    rows = [
        {"name": "a", "kind": "network", "status": "verified", "source": "psql"},
        {"name": "b", "kind": "network", "status": "failed", "source": "psql"},
        {"name": "c", "kind": "network", "status": "not checked", "reason": "Skipped"},
        {"name": "d", "kind": "network", "status": "not verified live", "reason": "Not run"},
    ]
    for row in rows:
        assert rec.main(base + ["--append", "connectivity_checks", json.dumps(row)]) == 0
    checks = _results(run_dir)["connectivity_checks"]
    assert [bool(c.get("recorded_at")) for c in checks] == [True, True, False, False]


def test_incident_rows_are_not_stamped_with_recorded_at(run_dir: Path) -> None:
    """The schema gives an incident the key `at` and no `recorded_at`; the shape check rejects extra keys."""
    base = ["--migration-dir", str(run_dir), "--stage", "migrate"]
    incident = {"at": "2026-05-12T12:10:00Z", "what": "A task stopped", "recovery": "Resumed it", "status": "verified"}
    assert rec.main(base + ["--append", "incidents", json.dumps(incident)]) == 0
    assert rec.main(base + ["--set", "cdc_test", '{"status": "verified", "source": "round trip"}']) == 0
    doc = _results(run_dir, "migrate")
    assert "recorded_at" not in doc["incidents"][0]
    assert doc["cdc_test"]["recorded_at"] == NOW


def test_two_writes_keep_both_values_and_lock_is_removed(run_dir: Path) -> None:
    base = ["--migration-dir", str(run_dir), "--stage", "mobilize"]
    assert rec.main(base + ["--set", "pilot.ran", "true"]) == 0
    assert rec.main(base + ["--set", "verdict.outcome", '"blocked"']) == 0
    doc = _results(run_dir)
    assert doc["pilot"]["ran"] is True and doc["verdict"]["outcome"] == "blocked"
    assert not list(run_dir.glob("*.lock"))
    assert not list(run_dir.glob("*.tmp"))


def test_a_stale_lock_is_taken_over(run_dir: Path) -> None:
    lock = run_dir / ".mobilize-results.json.lock"
    lock.write_text("", encoding="utf-8")
    old = lock.stat().st_mtime - rec.STALE_LOCK_SECONDS - 60
    os.utime(lock, (old, old))
    result = _cli(run_dir, "--stage", "mobilize", "--set", "pilot.ran", "true")
    assert result.returncode == 0, result.stderr
    assert _results(run_dir)["pilot"]["ran"] is True
    assert not lock.exists()


def test_a_fresh_lock_is_respected_and_the_message_names_the_recovery(run_dir: Path, monkeypatch) -> None:
    monkeypatch.setattr(rec, "LOCK_TRIES", 2)
    monkeypatch.setattr(rec, "LOCK_WAIT_SECONDS", 0)
    lock = run_dir / ".mobilize-results.json.lock"
    lock.write_text("", encoding="utf-8")
    with pytest.raises(rec.RecordError) as raised:
        rec.record(run_dir, "mobilize", "set", "pilot.ran", True)
    message = str(raised.value)
    assert ".mobilize-results.json.lock" in message and "delete" in message
    assert lock.exists()
    assert not (run_dir / "mobilize-results.json").exists()


def test_failure_between_temp_write_and_replace_keeps_old_file(run_dir: Path, monkeypatch) -> None:
    base = ["--migration-dir", str(run_dir), "--stage", "mobilize"]
    assert rec.main(base + ["--set", "pilot.ran", "false"]) == 0
    target = run_dir / "mobilize-results.json"
    before = target.read_bytes()

    def boom(src, dst):
        raise OSError("simulated failure")

    monkeypatch.setattr(rec.os, "replace", boom)
    with pytest.raises(OSError):
        rec.record(run_dir, "mobilize", "set", "pilot.ran", True)
    monkeypatch.undo()
    assert target.read_bytes() == before
    assert not list(run_dir.glob("*.tmp"))
    assert not list(run_dir.glob("*.lock"))


def test_unknown_stage_is_rejected_and_writes_nothing(run_dir: Path) -> None:
    result = _cli(run_dir, "--stage", "assess", "--set", "a", "1")
    assert result.returncode == 2
    with pytest.raises(rec.RecordError):
        rec.record(run_dir, "assess", "set", "a", 1)
    assert not list(run_dir.glob("*-results.json"))


def test_invalid_json_value_is_rejected(run_dir: Path) -> None:
    result = _cli(run_dir, "--stage", "mobilize", "--set", "pilot", "{not json")
    assert result.returncode == 2 and "REJECTED" in result.stderr
    assert not (run_dir / "mobilize-results.json").exists()


def test_invalid_existing_file_is_rejected_untouched(run_dir: Path) -> None:
    target = run_dir / "mobilize-results.json"
    target.write_text("{broken", encoding="utf-8")
    result = _cli(run_dir, "--stage", "mobilize", "--set", "pilot.ran", "true")
    assert result.returncode == 2
    assert target.read_text(encoding="utf-8") == "{broken"
    assert not list(run_dir.glob("*.lock"))


@pytest.mark.parametrize("key", ["password", "db_secret", "access_token", "connection_string", "dsn", "api_key"])
def test_secret_like_key_names_are_rejected(run_dir: Path, key: str) -> None:
    result = _cli(run_dir, "--stage", "mobilize", "--set", "decisions.target", json.dumps({key: "x"}))
    assert result.returncode == 2 and "named like a secret" in result.stderr
    result = _cli(run_dir, "--stage", "mobilize", "--set", f"decisions.{key}", '"x"')
    assert result.returncode == 2
    assert not (run_dir / "mobilize-results.json").exists()


def test_secret_like_values_are_rejected(run_dir: Path) -> None:
    fake_key = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
    fake_uri = "postgres" + "://app_user:" + "hunter2value" + "@db.example.invalid:5432/app"
    fake_jwt = ".".join(["ey" + "JhbGciOiJIUzI1NiJ9", "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0", "abcdefghijk"])
    for value in (fake_key, fake_uri, fake_jwt):
        result = _cli(run_dir, "--stage", "mobilize", "--append", "open_items", json.dumps(value))
        assert result.returncode == 2, value
        assert value not in result.stderr
    assert not (run_dir / "mobilize-results.json").exists()


def test_a_secrets_manager_arn_is_recorded_but_a_secret_value_next_to_it_is_not(run_dir: Path) -> None:
    arn = "arn:aws:secretsmanager:us-east-1:123456789012:" + "secret:rds!cluster-0a1b2c3d-1111-2222-3333-444455556666-AbCdEf"
    row = {"type": "secret", "name": "rds-managed administrator secret", "arn": arn, "status": "verified", "source": "describe-db-clusters"}
    result = _cli(run_dir, "--stage", "mobilize", "--append", "resources", json.dumps(row))
    assert result.returncode == 0, result.stderr
    assert _results(run_dir)["resources"][0]["arn"] == arn
    leak = {"type": "secret", "name": "note", "detail": "pass" + "word = " + "correcthorsebattery", "status": "verified", "source": "chat"}
    result = _cli(run_dir, "--stage", "mobilize", "--append", "resources", json.dumps(leak))
    assert result.returncode == 2
def test_bad_paths_are_rejected(run_dir: Path) -> None:
    base = ["--migration-dir", str(run_dir), "--stage", "mobilize"]
    assert rec.main(base + ["--set", "pilot.ran", "true"]) == 0
    before = (run_dir / "mobilize-results.json").read_bytes()
    for args in (
        ["--set", "pilot.ran.deeper", "1"],
        ["--set", "resources[3].state", '"x"'],
        ["--append", "pilot", "{}"],
        ["--set", "../escape", "1"],
        ["--upsert", "resources", "name", '{"other": 1}'],
    ):
        assert rec.main(base + args) == 2, args
    assert (run_dir / "mobilize-results.json").read_bytes() == before
    assert sorted(p.name for p in run_dir.iterdir() if p.name.endswith("-results.json")) == ["mobilize-results.json"]


def test_exactly_one_operation_is_required(run_dir: Path) -> None:
    assert _cli(run_dir, "--stage", "mobilize").returncode == 2
    both = _cli(run_dir, "--stage", "mobilize", "--set", "a", "1", "--append", "b", "2")
    assert both.returncode == 2


def test_cli_prints_recorded_line(run_dir: Path) -> None:
    result = _cli(run_dir, "--stage", "mobilize", "--set", "pilot.ran", "true")
    assert result.returncode == 0
    assert result.stdout.strip() == f"RECORDED mobilize {run_dir / 'mobilize-results.json'}"


def test_help_exits_zero() -> None:
    assert subprocess.run([sys.executable, str(HELPER), "--help"], capture_output=True, check=False).returncode == 0


def test_stage_mismatch_in_existing_file_is_rejected(run_dir: Path) -> None:
    (run_dir / "mobilize-results.json").write_text(json.dumps({"stage": "migrate"}), encoding="utf-8")
    assert _cli(run_dir, "--stage", "mobilize", "--set", "pilot.ran", "true").returncode == 2


def test_script_is_stdlib_only_and_short() -> None:
    text = HELPER.read_text(encoding="utf-8")
    assert len(text.splitlines()) < 800
    assert "requests" not in text and "boto3" not in text
