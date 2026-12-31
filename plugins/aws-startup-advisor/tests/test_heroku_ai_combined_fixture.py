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


# --------------------------------------------------------------------------- the AI migration risks group and the AI glossary terms

DECISION_GATES = {"heroku": PLUGIN_ROOT / "fixtures" / "heroku-decision-gate" / "after-decide-complete",
                  "gcp": PLUGIN_ROOT / "fixtures" / "gcp-decision-gate" / "after-decide-complete"}


def test_the_golden_holds_one_block_of_each_kind_at_the_end_of_its_section() -> None:
    html = (GOLDEN / "migration-report.html").read_text(encoding="utf-8")
    assert [html.count(f'<div class="{cls}"') for cls in ("bma-ai-sections", "bma-ai-risks", "bma-ai-glossary")] == [1, 1, 1]
    risks = html.split('<section id="exec-risks">', 1)[1].split("</section>", 1)[0]
    assert risks.index("<table") < risks.index('<div class="bma-ai-risks"') and risks.rstrip().endswith("</div>")
    assert "<h3>AI migration risks</h3>" in risks and "Impact" in risks.split('<div class="bma-ai-risks"')[0]
    glossary = html.split('<section id="appendix-glossary">', 1)[1].split("</section>", 1)[0]
    assert glossary.index('class="glossary-table"') < glossary.index('<div class="bma-ai-glossary"') and glossary.rstrip().endswith("</div>")
    assert "<caption>AI terms used in this report</caption>" in glossary


@pytest.mark.parametrize(("old", "new", "reason"), [
    ("<h3>AI migration risks</h3>", "<h3>AI migration risk</h3>", "the AI migration risks block was edited after it was written"),
    ("<caption>AI terms used in this report</caption>", "<caption>AI terms</caption>", "the AI glossary block was edited after it was written"),
    ("<title>", "<title> ", "the AI glossary block was written for another version of this report"),
], ids=["risks_edited", "glossary_edited", "report_edited_after_the_blocks"])
def test_an_edit_to_a_new_block_or_to_the_report_after_it_fails_the_gate_until_the_builder_runs_again(tmp_path: Path, old, new, reason) -> None:
    run_dir = _copy(tmp_path)
    report = run_dir / "migration-report.html"
    html = report.read_text(encoding="utf-8")
    assert html.count(old) == 1
    report.write_text(html.replace(old, new), encoding="utf-8")
    shared, _ = _gate(run_dir)
    assert shared.returncode == 1 and "REPORT_FAIL" in shared.stdout + shared.stderr and reason in shared.stderr, shared.stdout + shared.stderr
    assert "Traceback" not in shared.stderr
    result = _run(str(BUILDER), "host-section", str(run_dir))
    assert result.returncode == 0 and json.loads(result.stdout)["state"] == "replaced", result.stdout
    shared, local = _gate(run_dir)
    assert shared.returncode == 0 and local.returncode == 0, shared.stderr + local.stderr


def test_a_design_warning_reaches_top_risks_as_a_sentence_and_the_gate_still_passes(tmp_path: Path) -> None:
    run_dir = _copy(tmp_path)
    design = json.loads((run_dir / "aws-design-ai.json").read_text(encoding="utf-8"))
    design["regional_warnings"] = [{"service": "Claude Sonnet 4.5", "target_region": "eu-central-1", "nearest_available": "eu-west-1",
                                    "impact": "Requests leave eu-central-1 until the model is offered there."}]
    design["multi_model_warnings"] = [{"type": "embeddings_reindex", "message": "Re-embed every document and rebuild the index before cutover."}]
    (run_dir / "aws-design-ai.json").write_text(json.dumps(design, indent=2), encoding="utf-8")
    handoff = json.loads((run_dir / "ai-handoff.json").read_text(encoding="utf-8"))
    handoff["artifacts"]["aws-design-ai.json"] = hashlib.sha256((run_dir / "aws-design-ai.json").read_bytes()).hexdigest()
    (run_dir / "ai-handoff.json").write_text(json.dumps(handoff), encoding="utf-8")
    built = _run(str(BUILDER), "host-section", str(run_dir))
    assert built.returncode == 0, built.stdout + built.stderr
    html = (run_dir / "migration-report.html").read_text(encoding="utf-8")
    risks = html[html.index('<div class="bma-ai-risks"'):]
    risks = risks[:risks.index("</div>")]
    assert ("<li>Claude Sonnet 4.5 in eu-central-1 (nearest available Region: eu-west-1): Requests leave eu-central-1 until the model "
            "is offered there.</li><li>Re-embed every document and rebuild the index before cutover.</li>") in risks
    assert "{" not in risks and "&quot;" not in risks
    shared, local = _gate(run_dir)
    assert shared.returncode == 0 and "REPORT_OK" in shared.stdout, shared.stdout + shared.stderr
    assert local.returncode == 0 and "REPORT_OK" in local.stdout, local.stdout + local.stderr
def _decision_run(tmp_path: Path, host: str) -> tuple[Path, list[str]]:
    """A combined run at the Decision gate: the host's decision golden plus the AI design and estimate the handoff accepted."""
    run_dir = tmp_path / "after-decide-complete"
    shutil.copytree(DECISION_GATES[host], run_dir)
    record = json.loads((GOLDEN / "ai-handoff.json").read_text())
    record["artifacts"].pop("generation-ai.json")  # Generate has not run at the Decision gate
    record["through"] = "estimate"
    (run_dir / "ai-handoff.json").write_text(json.dumps(record, indent=2) + "\n")
    for name in ("aws-design-ai.json", "estimation-ai.json"):
        shutil.copy(GOLDEN / name, run_dir / name)
    gate = [str(SHARED), str(run_dir / "decision-report.html"), *(("--profile", "heroku") if host == "heroku" else ()), "--mode", "decision",
            "--estimation-infra", str(run_dir / "estimation-infra.json"), "--migration-dir", str(run_dir)]
    return run_dir, gate


@pytest.mark.parametrize("host", sorted(DECISION_GATES))
def test_a_combined_decision_report_gets_the_risks_group_and_the_gate_requires_it(tmp_path: Path, host: str) -> None:
    run_dir, gate = _decision_run(tmp_path, host)
    report = run_dir / "decision-report.html"
    bare = report.read_text(encoding="utf-8")
    missing = _run(*gate)
    assert missing.returncode == 1 and "must hold exactly one AI migration risks block" in missing.stderr and \
        "host-section on this run directory again with --decision" in missing.stderr and "Traceback" not in missing.stderr, missing.stderr
    result = _run(str(BUILDER), "host-section", str(run_dir), "--decision")
    out = json.loads(result.stdout)
    assert result.returncode == 0 and out["state"] == "inserted" and out["report"] == "decision-report.html", result.stdout
    assert out["blocks"]["risks"]["state"] == "written" and sorted(out["inputs"]) == ["aws-design-ai.json", "estimation-ai.json"]
    html = report.read_text(encoding="utf-8")
    assert html.count('<div class="bma-ai-risks"') == 1 and 'data-generation-ai-sha256="none"' in html
    assert "bma-ai-sections" not in html and "bma-ai-glossary" not in html and 'id="appendix-ai"' not in html
    start = html.index('<div class="bma-ai-risks"')
    end = html.index("</div>\n", start) + len("</div>\n")
    assert html[:start] + html[end:] == bare and html[end:].startswith("</section>")
    passed = _run(*gate)
    assert passed.returncode == 0 and "REPORT_OK" in passed.stdout, passed.stdout + passed.stderr
    assert json.loads(_run(str(BUILDER), "host-section", str(run_dir), "--decision").stdout)["state"] == "unchanged"
    assert report.read_text(encoding="utf-8") == html and not (run_dir / "migration-report.html").exists()
    report.write_text(html.replace("<h3>AI migration risks</h3>", "<h3>AI risks</h3>"), encoding="utf-8")
    edited = _run(*gate)
    assert edited.returncode == 1 and "the AI migration risks block was edited after it was written" in edited.stderr, edited.stderr


@pytest.mark.parametrize("host", sorted(DECISION_GATES))
def test_an_infrastructure_only_decision_report_needs_no_block(tmp_path: Path, host: str) -> None:
    run_dir, gate = _decision_run(tmp_path, host)
    (run_dir / "ai-handoff.json").write_text(json.dumps({"status": "deferred", "reason": "user_chose_infra_only"}))
    assert _run(*gate).returncode == 0
    result = _run(str(BUILDER), "host-section", str(run_dir), "--decision")
    assert json.loads(result.stdout) == {"ok": True, "state": "no_ai_track", "report": "decision-report.html"}
