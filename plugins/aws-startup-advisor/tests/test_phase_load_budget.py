"""Tests for tools/phase-load-budget.py and the gcp-to-aws phase-load manifest.

The budget lint measures each phase route's unconditional instruction load against the
budget the skill itself declares. A manifest path that stops existing must fail (a phase
file moved), an over-budget route must warn without --strict and fail with it, and the real
gcp-to-aws manifest must name only files that exist and that the phase orchestrators load.
"""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "tools" / "phase-load-budget.py"
GCP = PLUGIN_ROOT / "skills" / "gcp-to-aws"
MANIFEST = GCP / "references" / "phase-load-manifest.json"


def _load():
    spec = importlib.util.spec_from_file_location("phase_load_budget", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["phase_load_budget"] = mod
    spec.loader.exec_module(mod)
    return mod


plb = _load()


def _fake_skill(tmp_path: Path, files: dict[str, int], budget: int = 100) -> Path:
    skill = tmp_path / "skills" / "fake"
    for rel, n in files.items():
        p = skill / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n" * n, encoding="utf-8")
    (skill / "references").mkdir(exist_ok=True)
    (skill / "references" / "phase-load-manifest.json").write_text(json.dumps(
        {"budget_lines": budget, "routes": {"r": {"files": list(files)}}}), encoding="utf-8")
    return skill / "references" / "phase-load-manifest.json"


def test_within_budget_is_a_note(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 40, "b.md": 50})
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert not f.hard and not f.over and len(f.notes) == 1
    assert f.report[0]["loaded_lines"] == 90


def test_over_budget_warns_and_names_the_largest_file(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"small.md": 10, "big.md": 120})
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert len(f.over) == 1 and "big.md (120)" in f.over[0] and "1.3x" in f.over[0]
    assert not f.hard


def test_missing_file_is_hard_failure(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 10})
    (tmp_path / "skills" / "fake" / "a.md").unlink()
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert len(f.hard) == 1 and "does not exist" in f.hard[0]


def test_malformed_manifest_is_hard_failure(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 10})
    m.write_text(json.dumps({"routes": {"r": {"files": ["a.md"]}}}), encoding="utf-8")
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert f.hard and "budget_lines" in f.hard[0]


def test_real_gcp_manifest_paths_exist_and_are_loaded_by_the_phase_files() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["budget_lines"] == 800
    for route, spec in manifest["routes"].items():
        phase = route.split(" ")[0]
        orchestrator = (GCP / "references" / "phases" / phase / f"{phase}.md").read_text(encoding="utf-8")
        skill_md = (GCP / "SKILL.md").read_text(encoding="utf-8")
        siblings = "\n".join((GCP / f).read_text(encoding="utf-8") for f in spec["files"] if (GCP / f).is_file())
        for rel in spec["files"]:
            assert (GCP / rel).is_file(), f"{route}: {rel}"
            name = Path(rel).name
            # the orchestrator itself, a file it (or SKILL.md's workflow) names, or a nested load
            # named by another file on the route (schema a fragment reads, vendored canonical a shared file loads)
            assert name == f"{phase}.md" or name in orchestrator or name in skill_md or name in siblings, f"{route}: {rel} is not referenced by {phase}.md or any listed file"


def test_real_gcp_manifest_has_no_hard_failures() -> None:
    f = plb.Findings(); plb.check_manifest(MANIFEST, PLUGIN_ROOT, f)
    assert not f.hard, f.hard
    assert len(f.report) == len(json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"])


def test_ci_collects_the_non_strict_task_only() -> None:
    mise = (PLUGIN_ROOT / "mise.toml").read_text(encoding="utf-8")
    assert 'run = "python3 tools/phase-load-budget.py"' in mise
    ci_line = next(ln for ln in mise.splitlines() if ln.startswith("depends = ") and '"lint:model-staleness"' in ln)
    assert '"lint:phase-load-budget"' in ci_line and '"lint:phase-load-budget:strict"' not in ci_line


def test_skill_md_points_at_the_lint() -> None:
    text = (GCP / "SKILL.md").read_text(encoding="utf-8")
    assert "phase-load-manifest.json" in text and "lint:phase-load-budget" in text


# Unconditional nested loads: file listed in a route -> files it always loads. Built from the
# phase files' own "Load `x.md`" statements that sit outside any branch. When a fragment gains
# an unconditional load, add it here AND to the manifest; the test below fails if the manifest
# lags. Conditional loads (Decision-gate choice A's report-decision-core in estimate.md, the
# per-provider discover-*-api.md files, design-refs behind an inventory type) stay out.
NESTED_UNCONDITIONAL = {
    "references/phases/discover/discover-iac.md": ["references/shared/schema-discover-iac.md"],
    "references/phases/estimate/estimate-infra.md": ["references/shared/schema-estimate-infra.md"],
    "references/phases/generate/generate-artifacts-report.md": [
        "references/shared/validate-artifacts.md",
        "references/shared/report-decision-core.md",
        "references/vendored/report/report-appendix-skeleton.md",
        "references/shared/validate-migration-report.md",
    ],
    "references/shared/report-decision-core.md": ["references/vendored/report/report-decision-core.md"],
}


def test_manifest_routes_include_every_nested_unconditional_load() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for route, spec in manifest["routes"].items():
        files = set(spec["files"])
        for parent, children in NESTED_UNCONDITIONAL.items():
            if parent in files:
                for child in children:
                    assert child in files, f"{route}: {parent} always loads {child}, which the route does not list"


def test_nested_map_matches_the_phase_files() -> None:
    """Every child in NESTED_UNCONDITIONAL is named by its parent (so the map cannot drift from the docs)."""
    for parent, children in NESTED_UNCONDITIONAL.items():
        text = (GCP / parent).read_text(encoding="utf-8")
        for child in children:
            assert Path(child).name in text, f"{parent} no longer mentions {Path(child).name}"


def test_estimate_route_excludes_the_decision_gate_only_load() -> None:
    """estimate.md loads report-decision-core.md only after Decision-gate choice A (branch), so the route must not list it."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    est = manifest["routes"]["estimate (infra route)"]["files"]
    assert "references/shared/report-decision-core.md" not in est


def test_skill_md_ratios_match_the_tool() -> None:
    f = plb.Findings(); plb.check_manifest(MANIFEST, PLUGIN_ROOT, f)
    text = (GCP / "SKILL.md").read_text(encoding="utf-8")
    for entry in f.report:
        phase = entry["route"].split(" ")[0].capitalize()
        assert f"{phase} {entry['loaded_lines']:,} lines ({entry['ratio']}x)" in text, (phase, entry["loaded_lines"], entry["ratio"])
