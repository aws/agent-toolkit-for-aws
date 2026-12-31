"""Tests for tools/pricing-staleness.py — the pricing-cache freshness gate.

A throwaway plugin tree exercises every contract shape and both failure classes; the last
tests run the real plugin and pin (a) every listed cache exists with a readable contract and
(b) the mise `ci` task collects the non-strict check.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "tools" / "pricing-staleness.py"


def _load():
    spec = importlib.util.spec_from_file_location("pricing_staleness", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["pricing_staleness"] = mod
    spec.loader.exec_module(mod)
    return mod


ps = _load()


def _iso(days_ago: int) -> str:
    return (date.today() - timedelta(days=days_ago)).isoformat()


def _write(root: Path, rel: str, text: str) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _md(last_updated: str, window_line: str) -> str:
    return f"# Cache\n\n**Last updated:** {last_updated} (refresh note)\n{window_line}\n\n| a | b |\n"


def _run(root: Path, *flags: str) -> tuple[int, str, str]:
    proc = subprocess.run(  # nosec B603 — test-only, fixed argv
        [sys.executable, str(SCRIPT), *flags],
        capture_output=True,
        text=True,
        cwd=root,
    )
    return proc.returncode, proc.stdout, proc.stderr


def _check(root: Path) -> ps.Findings:
    findings = ps.Findings()
    ps.check_plugin(root, findings)
    return findings


# --- contract readers ------------------------------------------------------------


def test_markdown_prose_window_is_read(tmp_path: Path) -> None:
    _write(tmp_path, "c.md", _md(_iso(5), "> **Staleness warning:** if today is more than 30 days after **Last updated**, flag it."))
    assert ps.read_contract(tmp_path / "c.md") == (_iso(5), 30, None)


def test_markdown_explicit_window_is_read(tmp_path: Path) -> None:
    _write(tmp_path, "c.md", _md(_iso(5), "**Staleness window:** 45 days"))
    assert ps.read_contract(tmp_path / "c.md") == (_iso(5), 45, None)


def test_json_meta_and_as_of_shapes_are_read(tmp_path: Path) -> None:
    _write(tmp_path, "a.json", json.dumps({"_meta": {"last_updated": _iso(3), "staleness_days": 30}}))
    _write(tmp_path, "b.json", json.dumps({"as_of": _iso(3), "max_age_days": 90}))
    assert ps.read_contract(tmp_path / "a.json") == (_iso(3), 30, None)
    assert ps.read_contract(tmp_path / "b.json") == (_iso(3), 90, None)


def test_missing_date_or_window_is_an_error(tmp_path: Path) -> None:
    _write(tmp_path, "nodate.md", "# Cache\n**Staleness window:** 30 days\n")
    _write(tmp_path, "nowin.md", f"# Cache\n**Last updated:** {_iso(1)}\n")
    _write(tmp_path, "nowin.json", json.dumps({"as_of": _iso(1)}))
    _write(tmp_path, "boolwin.json", json.dumps({"as_of": _iso(1), "max_age_days": True}))
    for name in ("nodate.md", "nowin.md", "nowin.json", "boolwin.json"):
        last, window, err = ps.read_contract(tmp_path / name)
        assert (last, window) == (None, None) and err, name


# --- gating ----------------------------------------------------------------------


def _plugin_with(tmp_path: Path, **overrides: str) -> Path:
    """A fake plugin tree with every listed cache fresh unless overridden."""
    for rel in ps.CACHES:
        text = overrides.get(str(rel))
        if text is None:
            text = (
                json.dumps({"as_of": _iso(1), "max_age_days": 30})
                if rel.suffix == ".json"
                else _md(_iso(1), "**Staleness window:** 30 days")
            )
        _write(tmp_path, str(rel), text)
    return tmp_path


def test_all_fresh_passes_in_both_modes(tmp_path: Path) -> None:
    root = _plugin_with(tmp_path)
    f = _check(root)
    assert not f.hard and not f.stale and len(f.notes) == len(ps.CACHES)


def test_stale_cache_warns_without_strict_and_fails_with_strict(tmp_path: Path, monkeypatch) -> None:
    stale_rel = str(ps.CACHES[2])
    root = _plugin_with(tmp_path, **{stale_rel: _md(_iso(40), "**Staleness window:** 30 days")})
    f = _check(root)
    assert len(f.stale) == 1 and stale_rel in f.stale[0] and "over by 10d" in f.stale[0]
    assert not f.hard
    # End-to-end exit codes through main(), pointing PLUGIN_ROOT at the fake tree.
    monkeypatch.setattr(ps, "PLUGIN_ROOT", root)
    monkeypatch.setattr(sys, "argv", ["pricing-staleness.py"])
    assert ps.main() == 0
    monkeypatch.setattr(sys, "argv", ["pricing-staleness.py", "--strict"])
    assert ps.main() == 1


def test_missing_cache_is_hard_failure_even_without_strict(tmp_path: Path, monkeypatch) -> None:
    root = _plugin_with(tmp_path)
    (root / ps.CACHES[0]).unlink()
    f = _check(root)
    assert len(f.hard) == 1 and "MISSING" in f.hard[0]
    monkeypatch.setattr(ps, "PLUGIN_ROOT", root)
    monkeypatch.setattr(sys, "argv", ["pricing-staleness.py"])
    assert ps.main() == 1


def test_future_date_is_hard_failure(tmp_path: Path) -> None:
    rel = str(ps.CACHES[1])
    root = _plugin_with(tmp_path, **{rel: _md((date.today() + timedelta(days=3)).isoformat(), "**Staleness window:** 30 days")})
    f = _check(root)
    assert len(f.hard) == 1 and "in the future" in f.hard[0]
    assert not f.stale, "a future date must not be reported as fresh or stale"


def test_malformed_json_is_hard_failure(tmp_path: Path) -> None:
    rel = str(ps.CACHES[0])
    root = _plugin_with(tmp_path, **{rel: "{ not json"})
    f = _check(root)
    assert len(f.hard) == 1 and "not valid JSON" in f.hard[0]


def test_json_mode_emits_parseable_report_only_on_stdout(tmp_path: Path, monkeypatch) -> None:
    stale_rel = str(ps.CACHES[2])
    root = _plugin_with(tmp_path, **{stale_rel: _md(_iso(40), "**Staleness window:** 30 days")})
    monkeypatch.setattr(ps, "PLUGIN_ROOT", root)
    # Run as a subprocess so stdout/stderr separation is what a caller sees.
    code, out, err = _run(root, "--json")
    # The subprocess resolves PLUGIN_ROOT from its own file, so run against the real plugin
    # only for stream separation; the per-cache statuses are checked in-process below.
    assert code in (0, 1)
    report = json.loads(out)
    assert {"strict", "caches"} <= set(report)
    f = _check(root)
    statuses = {e["cache"]: e["status"] for e in f.report}
    assert statuses[stale_rel] == "stale"
    assert sum(1 for s in statuses.values() if s == "fresh") == len(ps.CACHES) - 1


# --- the real plugin -------------------------------------------------------------


def test_every_listed_cache_exists_with_a_readable_contract() -> None:
    f = _check(PLUGIN_ROOT)
    assert not f.hard, f.hard
    assert len(f.report) == len(ps.CACHES)
    for entry in f.report:
        assert entry["status"] in {"fresh", "stale"}, entry


def test_ci_task_collects_the_non_strict_check() -> None:
    mise = (PLUGIN_ROOT / "mise.toml").read_text(encoding="utf-8")
    assert 'run = "python3 tools/pricing-staleness.py"' in mise
    assert 'run = "python3 tools/pricing-staleness.py --strict"' in mise
    ci_line = next(ln for ln in mise.splitlines() if ln.startswith("depends = ") and '"lint:model-staleness"' in ln)
    assert '"lint:pricing-staleness"' in ci_line
    assert '"lint:pricing-staleness:strict"' not in ci_line, "strict mode is a scheduled check, not a CI gate"


def test_heroku_cache_declares_its_window() -> None:
    text = (PLUGIN_ROOT / "skills/heroku-to-aws/references/shared/heroku-pricing-cache.md").read_text(encoding="utf-8")
    assert ps.MD_WINDOW_EXPLICIT_RE.search(text), "heroku-pricing-cache.md must declare **Staleness window:** N days"
