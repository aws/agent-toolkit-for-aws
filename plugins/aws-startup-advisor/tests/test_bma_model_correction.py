"""bedrock-migration-assessment: a model the user corrects in Clarify replaces the scanned one in the profile (#389)."""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script paths
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
SCRIPT = BMA / "scripts" / "correct-model.py"
FIXTURES = PLUGIN_ROOT / "fixtures"
CLARIFY = (BMA / "references/phases/clarify/clarify-ai-only.md").read_text(encoding="utf-8")
RUN_ID = "7a1d3c52-9e4b-4f60-8a27-3b5c9d1e2f40"


def _load(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


correction = _load("bma_model_correction_under_test", "correct-model.py")
validator = correction.validator
usage = _load("bma_openai_usage_for_model_correction", "openai-usage.py")


def _json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def _run_dir(tmp_path: Path, fixture: str, **status) -> Path:
    run = tmp_path / "bma-1205-0900"
    run.mkdir()
    shutil.copy(FIXTURES / fixture / "ai-workload-profile.json", run / "ai-workload-profile.json")
    doc = {"migration_id": "bma-1205-0900", "run_id": RUN_ID, "last_updated": "2026-12-05T09:00:00Z", "current_phase": "clarify",
           "phases": {"discover": "completed", "clarify": "in_progress", "design": "pending", "estimate": "pending", "generate": "pending"}}
    doc.update(status)
    (run / ".phase-status.json").write_text(json.dumps(doc), encoding="utf-8")
    return run


def _cli(run: Path, provider: str, service: str, old: str, new: str) -> tuple[int, dict, str]:
    result = subprocess.run([sys.executable, str(SCRIPT), str(run), "--provider", provider, "--source-service", service,
                             "--from", old, "--to", new], capture_output=True, text=True, check=False)  # nosec B603
    return result.returncode, json.loads(result.stdout), result.stderr


SCAN_FIXTURES = sorted(p.parent.name for p in FIXTURES.glob("bma-scan-*/ai-workload-profile.json"))
EVERY_MODEL = [(name, s["provider"], s["source_service"], model)
               for name in SCAN_FIXTURES
               for s in _json(FIXTURES / name / "ai-workload-profile.json")["ai_sources"] for model in s["models"]]


def test_the_scan_fixtures_cover_gateways_agents_and_mantle_signals() -> None:
    profiles = [_json(FIXTURES / name / "ai-workload-profile.json") for name in SCAN_FIXTURES]
    assert len(EVERY_MODEL) >= 20
    assert any(w.get("gateway") for p in profiles for w in p.get("workloads", []))
    assert any(p.get("agentic_profile") for p in profiles) and any(p.get("mantle_signals") for p in profiles)


@pytest.mark.parametrize("fixture, provider, service, old", EVERY_MODEL)
def test_replacing_any_scanned_model_leaves_a_valid_profile_that_names_only_the_new_model(fixture, provider, service, old) -> None:
    before = _json(FIXTURES / fixture / "ai-workload-profile.json")
    new = f"{old}-x9"
    result = correction.apply_correction(before, provider, service, old, new)
    after = result["profile"]
    validator.validate_profile(after)
    source = next(s for s in after["ai_sources"] if (s["provider"], s["source_service"]) == (provider, service))
    assert new in source["models"] and old not in source["models"]
    observation = next(o for o in source["model_observations"] if o["normalized_model"] == new)
    assert observation["evidence"][-1] == {"provenance": "user_confirmed", "confidence": "high",
                                           "detail": f"Clarify: the user replaced {old} with {new}"}
    # Nothing that belonged to the corrected source still names the old model.
    key = (provider, service)
    assert not [w for w in after.get("workloads", []) if (w["provider"], w["source_service"]) == key and w["model"] == old]
    assert not [s for s in after.get("mantle_signals", []) if (s["provider"], s["source_service"]) == key and s["model"] == old]
    moved = [w for w in after.get("workloads", []) if (w["provider"], w["source_service"], w["model"]) == (provider, service, new)]
    old_workloads = [w for w in before.get("workloads", []) if (w["provider"], w["source_service"], w["model"]) == (provider, service, old)]
    assert len(moved) == len(old_workloads)
    assert [w.get("gateway") for w in moved] == [w.get("gateway") for w in old_workloads]
    assert sorted(result["renamed_workloads"]) == sorted(w["workload_id"] for w in old_workloads)
    # Other sources are untouched, and the input was not modified.
    others = lambda p: [s for s in p["ai_sources"] if (s["provider"], s["source_service"]) != key]  # noqa: E731
    assert others(after) == others(before)
    assert before == _json(FIXTURES / fixture / "ai-workload-profile.json")


def test_a_model_behind_a_gateway_moves_in_the_upstream_and_keeps_its_gateway_workload() -> None:
    before = _json(FIXTURES / "bma-scan-framework-gateway" / "ai-workload-profile.json")
    source = ("anthropic", "anthropic_api")
    detected, corrected = "claude-3.5-sonnet", "claude-sonnet-5"
    after = correction.apply_correction(before, *source, detected, corrected)["profile"]
    upstream = next(u for g in after["gateways"] for u in g["upstreams"] if u["provider"] == "anthropic")
    assert [f["models"] for f in upstream["model_families"]] == [["claude-sonnet-5"]]
    (workload,) = [w for w in after["workloads"] if w["provider"] == "anthropic"]
    assert workload["gateway"] == "openrouter" and workload["workload_id"].startswith("anthropic_api.claude-sonnet-5.")
    assert workload["workload_id"].endswith(".openrouter")
    validator.validate_profile(after)


def test_a_replacement_in_another_family_updates_the_families_and_the_agents() -> None:
    before = _json(FIXTURES / "bma-scan-agents-openai" / "ai-workload-profile.json")
    result = correction.apply_correction(before, "openai", "openai_api", "gpt-4.1", "o3")
    after = result["profile"]
    source = after["ai_sources"][0]
    assert result["model_family"] == "o_series" and set(source["model_families"]) == {"gpt", "o_series"}
    was = [a["agent_id"] for a in before["agentic_profile"]["agents"] if a["model"] == "gpt-4.1"]
    assert was and [a["agent_id"] for a in after["agentic_profile"]["agents"] if a["model"] == "o3"] == was
    assert result["agents_changed"] == len(was)
    validator.validate_profile(after)


@pytest.mark.parametrize("model, family", [
    ("gpt-5.6-terra", "gpt"), ("o4-mini", "o_series"), ("claude-sonnet-5", "claude"), ("gemini-3.5-flash", "gemini"),
    ("text-embedding-3-small", "embedding"), ("ft:gpt-4o-mini-2024-07-18:acme:triage:a1b2", "gpt"),
    ("imagen-3.0-generate-001", "imagen"), ("mistral-large-3", "mistral"),
    # Step 4's `o1*`, `o3*`, `o4*` is a plain prefix: no separator is needed after it.
    ("o1", "o_series"), ("o3.5", "o_series"), ("o4mini", "o_series"), ("o3pro", "o_series"), ("o1pro", "o_series"),
    ("ft:o4mini:acme:triage:a1b2", "o_series"),
])
def test_the_family_follows_the_scan_rule(model: str, family: str) -> None:
    assert correction.model_family(model) == family
    # The usage capture applies the same rule; a family Design does not plan would drop the corrected workload.
    assert usage.model_family(model) == family


def test_a_separator_less_o_series_correction_stays_in_the_family_design_plans() -> None:
    before = _json(FIXTURES / "bma-scan-agents-openai" / "ai-workload-profile.json")
    result = correction.apply_correction(before, "openai", "openai_api", "gpt-4.1", "o4mini")
    assert result["model_family"] == "o_series"
    validator.validate_profile(result["profile"])


def test_the_script_rewrites_the_run_and_design_then_plans_the_corrected_model(tmp_path: Path) -> None:
    run = _run_dir(tmp_path, "bma-design-anthropic-gemini-high-volume")
    shutil.copy(FIXTURES / "bma-design-anthropic-gemini-high-volume" / "preferences.json", run / "preferences.json")
    code, out, err = _cli(run, "google", "gemini_api", "gemini-2.5-flash", "gemini-3.5-flash")
    assert code == 0 and out["ok"] is True and "Traceback" not in err, out
    assert (out["from"], out["to"], out["model_family"]) == ("gemini-2.5-flash", "gemini-3.5-flash", "gemini")
    plan = subprocess.run([sys.executable, str(BMA / "scripts" / "design-ai.py"), "plan", str(run)],
                          capture_output=True, text=True, check=False)  # nosec B603
    models = [r["model_id"] for r in json.loads(plan.stdout)["rows"]]
    assert "gemini-3.5-flash" in models and "gemini-2.5-flash" not in models
    ready = subprocess.run([sys.executable, str(BMA / "scripts" / "readiness.py"), str(run), "--through", "discover"],
                           capture_output=True, text=True, check=False)  # nosec B603
    assert json.loads(ready.stdout)["ready"] is True
    assert not list(run.glob(".ai-workload-profile.json.tmp-*"))


def _combined_by_status(run: Path) -> None:
    status = _json(run / ".phase-status.json")
    status["initiated_by"] = "GCP_TO_AWS"
    (run / ".phase-status.json").write_text(json.dumps(status), encoding="utf-8")


def _combined_by_host_answers(run: Path) -> None:
    (run / "host-answers.json").write_text("{}", encoding="utf-8")


def _combined_by_a_dangling_host_answers_link(run: Path) -> None:
    (run / "host-answers.json").symlink_to(run / "no-such-file.json")


def _combined_by_a_host_answers_link(run: Path) -> None:
    real = run / "answers-elsewhere.json"
    real.write_text("{}", encoding="utf-8")
    (run / "host-answers.json").symlink_to(real)


def _another_skills_run(run: Path) -> None:
    status = _json(run / ".phase-status.json")
    status["owning_skill"] = "GCP_TO_AWS"
    (run / ".phase-status.json").write_text(json.dumps(status), encoding="utf-8")


def _discover_running(run: Path) -> None:
    status = _json(run / ".phase-status.json")
    status["phases"]["discover"] = "in_progress"
    (run / ".phase-status.json").write_text(json.dumps(status), encoding="utf-8")


def _profile_not_json(run: Path) -> None:
    (run / "ai-workload-profile.json").write_text("{", encoding="utf-8")


def _profile_is_a_link(run: Path) -> None:
    real = run / "elsewhere.json"
    (run / "ai-workload-profile.json").rename(real)
    (run / "ai-workload-profile.json").symlink_to(real)


def _status_is_a_list(run: Path) -> None:
    (run / ".phase-status.json").write_text("[]", encoding="utf-8")


def _profile_invalid(run: Path) -> None:
    profile = _json(run / "ai-workload-profile.json")
    profile["ai_sources"][0]["models"].append("gpt-9")
    (run / "ai-workload-profile.json").write_text(json.dumps(profile), encoding="utf-8")


GOOD = ("openai", "openai_api", "gpt-4o", "gpt-5.6-terra")


@pytest.mark.parametrize("change, args, error", [
    (_combined_by_status, GOOD, "combined_run"),
    (_combined_by_host_answers, GOOD, "combined_run"),
    (_combined_by_a_dangling_host_answers_link, GOOD, "combined_run"),
    (_combined_by_a_host_answers_link, GOOD, "combined_run"),
    (_another_skills_run, GOOD, "not_this_skill"),
    (_status_is_a_list, GOOD, "not_this_skill"),
    (_discover_running, GOOD, "discover_not_completed"),
    (_profile_not_json, GOOD, "profile_unreadable"),
    (_profile_is_a_link, GOOD, "profile_unreadable"),
    (_profile_invalid, GOOD, "profile_invalid"),
    (None, ("openai", "azure_openai", "gpt-4o", "gpt-5.6-terra"), "source_not_found"),
    (None, ("openai", "openai_api", "gpt-4.1", "gpt-5.6-terra"), "model_not_observed"),
    (None, ("openai", "openai_api", "gpt-4o", "text-embedding-3-small"), "model_already_observed"),
    (None, ("openai", "openai_api", "gpt-4o", "gpt-4o"), "nothing_to_change"),
    (None, ("openai", "openai_api", "gpt-4o", "GPT 5.6 Terra"), "model_invalid"),
    (None, ("openai", "openai_api", "gpt-4o", "unknown"), "model_invalid"),
    (None, ("openai", "openai_api", "gpt-4o", "both"), "model_invalid"),
    (None, ("openai", "openai_api", "gpt-4o", "9000"), "family_unknown"),
])
def test_a_refused_correction_names_its_reason_and_leaves_the_run_unchanged(change, args, error, tmp_path: Path) -> None:
    run = _run_dir(tmp_path, "bma-scan-openai-direct")
    if change:
        change(run)
    before = {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()}
    code, out, err = _cli(run, *args)
    assert code == 1 and out["ok"] is False and out["error"] == error and out["detail"], out
    assert "Traceback" not in err
    assert {p.name: p.read_bytes() for p in run.iterdir() if p.is_file()} == before


def test_a_missing_run_directory_is_a_named_error(tmp_path: Path) -> None:
    code, out, err = _cli(tmp_path / "nope", *GOOD)
    assert (code, out["error"]) == (1, "run_not_found") and "Traceback" not in err


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n{heading}")
    end = text.find("\n## ", start + 1)
    following = text.find("\n### ", start + 1)
    ends = [e for e in (end, following) if e != -1]
    return " ".join(text[start:min(ends) if ends else len(text)].split())


def test_clarify_applies_a_model_correction_to_the_profile_and_never_in_a_combined_run() -> None:
    rule = _section(CLARIFY, "### Model corrections")
    assert "python3 <SKILL_BASE>/scripts/correct-model.py $MIGRATION_DIR --provider <provider> --source-service <source_service> --from <detected model> --to <the user's model>" in rule
    assert "read their models from `ai-workload-profile.json`, never from the Q5 answer" in rule
    # The combined-run line comes first and forbids the script.
    assert rule.index("**Combined run**") < rule.index("**Otherwise**")
    combined = rule[rule.index("**Combined run**"):rule.index("**Otherwise**")]
    assert "do not run the script" in combined
    assert "this run stays designed for the detected model" in combined
    assert "a model can be corrected only in a run this skill starts on its own" in combined
    # Nothing the user cannot act on or see: no host Discover step changes a detected model, and no report in a
    # combined run reads metadata.report_caveats.
    assert "Discover" not in combined and "handoff again" not in combined and "report_caveats" not in combined
    # After a correction the summary and the preview are produced again; a refusal changes nothing.
    assert "Run `scripts/validate-ai-profile.py` on the profile again and use that summary from here on" in rule
    assert "run Discover Step 2d again so `migration-preview.json` names the corrected model" in rule
    assert "A non-zero exit changed nothing. Quote `detail` and ask again." in rule
    assert "Adding a model the scan did not find, or removing one, is not a correction" in rule
    # Q5 and the input contract point at the rule, and the skill file names the script.
    assert "An answer that replaces a detected model follows § Model corrections first" in CLARIFY
    assert "The one change this flow makes to the profile is a model the user corrects (§ Model corrections)." in CLARIFY
    skill = (BMA / "SKILL.md").read_text(encoding="utf-8")
    assert "with `scripts/correct-model.py` (never in a combined run)" in skill
