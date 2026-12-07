"""The heroku combined-mode golden (fixtures/heroku-ai-combined/after-generate) passes both report validators, and its AI files are what bma-handoff.py accept copies.

The golden is the heroku-generate golden plus an AI track that bedrock-migration-assessment ran in
combined mode: the profile Discover wrote, the neutral copy, the copied design, estimate and Generate
files, and preferences.json with the merged AI answers. The report renders `exec-tco` and Appendix D.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script paths
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
GOLDEN = PLUGIN_ROOT / "fixtures" / "heroku-ai-combined" / "after-generate"
INFRA_ONLY = PLUGIN_ROOT / "fixtures" / "heroku-generate" / "after-generate"
ASSESSMENT = PLUGIN_ROOT / "fixtures" / "bma-generate-same-model"
SHARED = PLUGIN_ROOT / "scripts" / "validate-migration-report.py"
LOCAL = PLUGIN_ROOT / "skills" / "heroku-to-aws" / "scripts" / "validate-heroku-migration-report.py"
BUILDER = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "scripts" / "report-ai.py"
AI_FILES = ("aws-design-ai.json", "estimation-ai.json", "generation-ai.json")


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run([sys.executable, *args], capture_output=True, text=True, check=False)  # nosec B603


def _gate(run_dir: Path, ai_estimate: bool = True) -> tuple[subprocess.CompletedProcess[str], subprocess.CompletedProcess[str]]:
    report = str(run_dir / "migration-report.html")
    shared = [str(SHARED), report, "--profile", "heroku", "--mode", "full",
              "--estimation-infra", str(run_dir / "estimation-infra.json"), "--migration-dir", str(run_dir)]
    if ai_estimate:
        shared += ["--estimation-ai", str(run_dir / "estimation-ai.json")]
    return _run(*shared), _run(str(LOCAL), report, "--mode", "full", "--migration-dir", str(run_dir))


def _copy(tmp_path: Path) -> Path:
    run_dir = tmp_path / "after-generate"
    shutil.copytree(GOLDEN, run_dir)
    return run_dir


def _drop(run_dir: Path, section_id: str) -> None:
    report = run_dir / "migration-report.html"
    html = report.read_text(encoding="utf-8")
    start = html.index(f'<section id="{section_id}">')
    end = html.index("</section>", start) + len("</section>\n")
    toc = next(line for line in html.splitlines(keepends=True) if f'href="#{section_id}"' in line)
    report.write_text(html[:start].replace(toc, "") + html[end:], encoding="utf-8")


def test_the_combined_golden_passes_both_validators() -> None:
    shared, local = _gate(GOLDEN)
    assert shared.returncode == 0 and "REPORT_OK" in shared.stdout, shared.stdout + shared.stderr
    assert local.returncode == 0 and "REPORT_OK" in local.stdout, local.stdout + local.stderr


def test_the_infrastructure_only_golden_still_passes_with_no_ai_sections() -> None:
    shared, local = _gate(INFRA_ONLY, ai_estimate=False)
    assert shared.returncode == 0 and local.returncode == 0, shared.stdout + shared.stderr + local.stdout + local.stderr
    html = (INFRA_ONLY / "migration-report.html").read_text(encoding="utf-8")
    assert 'id="appendix-ai"' not in html and 'id="exec-tco"' not in html


def test_a_deferred_handoff_reports_like_an_infrastructure_only_run(tmp_path: Path) -> None:
    run_dir = tmp_path / "deferred"
    shutil.copytree(INFRA_ONLY, run_dir)
    shutil.copy(GOLDEN / "ai-workload-profile.json", run_dir / "ai-workload-profile.json")
    digest = hashlib.sha256((run_dir / "ai-workload-profile.json").read_bytes()).hexdigest()
    (run_dir / "ai-handoff.json").write_text(json.dumps({"profile_digest": f"sha256:{digest}", "status": "deferred",
                                                         "reason": "user_chose_infra_only"}))
    shared, local = _gate(run_dir, ai_estimate=False)
    assert shared.returncode == 0 and local.returncode == 0, shared.stderr + local.stderr


@pytest.mark.parametrize(("section_id", "fails_shared"), [("appendix-ai", True), ("exec-tco", True)])
def test_dropping_an_ai_section_fails_the_gate(section_id, fails_shared, tmp_path: Path) -> None:
    run_dir = _copy(tmp_path)
    _drop(run_dir, section_id)
    shared, local = _gate(run_dir)
    assert local.returncode == 1 and f'<section id="{section_id}">' in local.stderr, local.stderr
    assert (shared.returncode == 1) is fails_shared, shared.stdout + shared.stderr
    if section_id == "appendix-ai":
        assert 'the run has an AI track but the report has 0 <section id="appendix-ai">' in shared.stderr, shared.stderr


def test_the_golden_ai_appendix_is_exactly_what_the_assessment_builder_writes(tmp_path: Path) -> None:
    run_dir = _copy(tmp_path)
    before = (run_dir / "migration-report.html").read_bytes()
    result = _run(str(BUILDER), "host-section", str(run_dir))
    assert result.returncode == 0 and json.loads(result.stdout)["state"] == "unchanged", result.stdout
    assert (run_dir / "migration-report.html").read_bytes() == before


def test_an_edit_inside_the_ai_appendix_block_fails_the_gate(tmp_path: Path) -> None:
    run_dir = _copy(tmp_path)
    report = run_dir / "migration-report.html"
    html = report.read_text(encoding="utf-8")
    assert html.count("<caption>Model mapping</caption>") == 1
    report.write_text(html.replace("<caption>Model mapping</caption>", "<caption>Model mappinG</caption>"), encoding="utf-8")
    shared, _ = _gate(run_dir)
    assert shared.returncode == 1 and "the AI appendix block was edited after it was written" in shared.stderr, shared.stdout + shared.stderr


def test_ai_sections_without_the_ai_files_fail_the_gate(tmp_path: Path) -> None:
    run_dir = _copy(tmp_path)
    for name in AI_FILES:
        (run_dir / name).unlink()
    _, local = _gate(run_dir, ai_estimate=False)
    assert local.returncode == 1 and "appendix-ai" in local.stderr and "exec-tco" in local.stderr, local.stderr


def test_the_ai_files_are_byte_copies_of_the_assessment_run_that_the_handoff_recorded() -> None:
    record = json.loads((GOLDEN / "ai-handoff.json").read_text())
    assert record["status"] == "assessment_completed" and record["through"] == "generate" and record["infrastructure_moves"] is True
    for rel, sha in record["artifacts"].items():
        if rel == "preferences.json":
            continue
        assert (GOLDEN / rel).read_bytes() == (ASSESSMENT / rel).read_bytes(), rel
        assert hashlib.sha256((GOLDEN / rel).read_bytes()).hexdigest() == sha, rel
    assert (GOLDEN / "ai-workload-profile.neutral.json").read_bytes() == (GOLDEN / "ai-workload-profile.json").read_bytes()


def test_the_merged_preferences_keep_every_heroku_answer() -> None:
    merged = json.loads((GOLDEN / "preferences.json").read_text())
    infra = json.loads((INFRA_ONLY / "preferences.json").read_text())
    assessment = json.loads((ASSESSMENT / "preferences.json").read_text())
    assert {k: v for k, v in merged.items() if k not in ("metadata", "ai_constraints", "startup_constraints")} == \
        {k: v for k, v in infra.items() if k != "metadata"}
    assert merged["ai_constraints"] == assessment["ai_constraints"]
    assert merged["startup_constraints"] == assessment["startup_constraints"]
    assert merged["metadata"]["ai_preferences_source"]["assessment_dir"] == "bma-1116-1900"
