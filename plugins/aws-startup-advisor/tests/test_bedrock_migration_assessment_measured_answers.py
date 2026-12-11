"""Clarify takes Q3 and Q7 from measured usage only when migration-preview.py says the measurement answers them."""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
FIXTURES = PLUGIN_ROOT / "fixtures"
CLARIFY = (BMA / "references/phases/clarify/clarify-ai-only.md").read_text(encoding="utf-8")
TIERS = json.loads((BMA / "references/vendored/ai/token-volume-tiers.json").read_text(encoding="utf-8"))


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


PREVIEW = _module("bma_migration_preview_answers", "migration-preview.py")


def _profile(fixture: str = "bma-scan-openai-direct") -> dict:
    return json.loads((FIXTURES / fixture / "ai-workload-profile.json").read_text(encoding="utf-8"))


def _usage(source: str = "openai_usage_api", tokens: int = 4_000_000, cost: float | None = 750.0, model: str = "gpt-4o", **metadata) -> dict:
    md = {"source": source, "window_days": 30, "active_days": 30, "partial_window": False, "cost_status": "complete", "capture_warnings": []}
    md.update(metadata)
    row = {"model": model, "input_tokens": tokens, "output_tokens": 0, "monthly_cost_usd": cost or 0}
    return {"metadata": md, "summary": {"monthly_cost_usd": cost}, "usage_by_model": [row]}


def _real_usage(tmp_path, script: str, fixture: str, full_month: bool = True) -> dict:
    """What the real usage reader writes for a repository capture fixture, warnings included."""
    reader = _module("bma_real_reader_" + script.split("-")[0], script)
    out = tmp_path / f"{fixture}.json"
    assert reader.main(["summarize", "--capture-dir", str(FIXTURES / fixture / "capture"), "--out", str(out)]) == 0
    usage = json.loads(out.read_text(encoding="utf-8"))
    if full_month:  # the fixtures hold 11 or 12 active days of a 30-day window; the answers need activity on every day
        usage["metadata"].update(active_days=usage["metadata"]["window_days"], partial_window=False)
    return usage


def _answers(usage: list[dict], profile: dict | None = None) -> dict:
    return PREVIEW.preview(profile or _profile(), usage)["measured_usage"]["answers"]


def _one_source(provider: str, service: str, model: str, gateway: str | None = None) -> dict:
    """A 1.2 profile with one source and one workload, direct or through one gateway."""
    profile = _profile("bma-scan-workloads-mixed")
    source = copy.deepcopy(next(s for s in profile["ai_sources"] if s["provider"] == provider and s["source_service"] == service))
    workload = copy.deepcopy(next(w for w in profile["workloads"] if (w["provider"], w["source_service"]) == (provider, service)))
    observation = next(o for o in source["model_observations"] if o["normalized_model"] == workload["model"])
    source.update(models=[workload["model"]], model_observations=[observation], model_families=[observation["model_family"]])
    workload.pop("gateway", None)
    out = {"schema_version": "1.2", "ai_sources": [source], "gateways": [], "integration": profile["integration"], "workloads": [workload]}
    if gateway:
        workload["gateway"] = gateway
        out["gateways"] = [{"product": gateway, "type": "llm_router", "upstream_evidence": "observed",
                            "upstreams": [{"provider": provider, "source_service": service, "model_families": [
                                {"family": observation["model_family"], "model_evidence": source["model_evidence"], "models": [workload["model"]]}]}]}]
    assert model == workload["model"], workload["model"]
    return out


# --------------------------------------------------------------------------- a complete month of every source answers both questions
@pytest.mark.parametrize(("cost", "band"), [(0, "<$500"), (499.99, "<$500"), (500, "$500-$2K"), (1999.99, "$500-$2K"), (2000, "$2K-$10K"),
                                            (9999.99, "$2K-$10K"), (10000, "$2K-$10K"), (10000.01, ">$10K"), (25000, ">$10K")])
def test_a_measured_month_is_placed_in_the_q3_band(cost, band) -> None:
    answers = _answers([_usage(cost=cost)])
    assert answers["ai_monthly_spend"] == band and answers["spend_not_answered_because"] == []


@pytest.mark.parametrize("tier", TIERS["tiers"], ids=lambda t: t["value"])
def test_a_measured_month_is_placed_in_the_q7_tier_at_both_bounds(tier) -> None:
    assert _answers([_usage(tokens=tier["min_tokens"])])["ai_token_volume"] == tier["value"]
    if tier["max_tokens"] is not None:
        assert _answers([_usage(tokens=tier["max_tokens"] - 1)])["ai_token_volume"] == tier["value"]
        assert _answers([_usage(tokens=tier["max_tokens"])])["ai_token_volume"] != tier["value"]


def test_the_q3_bands_are_the_values_clarify_writes() -> None:
    q3 = CLARIFY[CLARIFY.index("## Q3 "):CLARIFY.index("## Q5 ")]
    interpret = next(line for line in q3.splitlines() if line.startswith("Interpret → `ai_monthly_spend`"))
    assert re.findall(r'→ `"([^"]+)"`', interpret.split(" Default:")[0]) == [band for _, band in PREVIEW.SPEND_BANDS]


def test_no_usage_profile_means_no_answers() -> None:
    assert PREVIEW.preview(_profile(), [])["measured_usage"] is None


# --------------------------------------------------------------------------- an incomplete measurement answers nothing, and says why
@pytest.mark.parametrize(("metadata", "reason"), [
    ({"active_days": 12, "partial_window": True, "cost_status": "partial_window"}, "only 12 days of activity"),
    ({"window_days": 7, "active_days": 7}, "covers 7 days, not a month"),
    ({"capture_warnings": ["usage-audio-transcriptions.json failed (HTTP 403 Missing scope)"]}, "usage-audio-transcriptions.json failed"),
], ids=["partial-window", "short-window", "a-usage-file-failed"])
def test_an_incomplete_measurement_answers_neither_question(metadata, reason) -> None:
    answers = _answers([_usage(**metadata)])
    assert (answers["ai_monthly_spend"], answers["ai_token_volume"]) == (None, None)
    for key in ("spend_not_answered_because", "volume_not_answered_because"):
        assert any(reason in why for why in answers[key]), answers[key]


@pytest.mark.parametrize("warning", ["costs.json failed (HTTP 500)", "cost-report.json failed (HTTP 403)"])
def test_a_failed_cost_request_blocks_only_the_spend_answer(warning) -> None:
    source = "anthropic_usage_api" if warning.startswith("cost-report") else "openai_usage_api"
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5") if source.startswith("anthropic") else None
    answers = _answers([_usage(source=source, cost=None, cost_status="cost_unavailable", capture_warnings=[warning])], profile)
    assert answers["ai_monthly_spend"] is None
    assert any("spend is not available" in why for why in answers["spend_not_answered_because"])
    assert answers["ai_token_volume"] == "medium" and answers["volume_not_answered_because"] == []


def test_a_real_anthropic_month_with_an_uncosted_tier_answers_volume_and_not_spend(tmp_path) -> None:
    usage = _real_usage(tmp_path, "anthropic-usage.py", "bma-anthropic-usage")
    assert usage["metadata"]["uncosted_service_tiers"] == ["priority"]
    assert usage["metadata"]["capture_warnings"] == ["cost_report does not include priority tier spend; this total excludes it"]
    answers = _answers([usage], _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5"))
    assert answers["ai_token_volume"] == "low" and answers["volume_not_answered_because"] == []
    assert answers["ai_monthly_spend"] is None
    assert answers["spend_not_answered_because"] == ["anthropic_usage_api spend excludes priority tier spend"]


def test_a_real_openrouter_month_whose_only_warnings_are_reader_notes_answers_volume(tmp_path) -> None:
    usage = _real_usage(tmp_path, "openrouter-usage.py", "bma-openrouter-usage")
    notes = usage["metadata"]["capture_warnings"]
    for needle in ("analytics.json ok (truncated for", "analytics-volume.json ok (truncated for", "analytics-hourly.json ok (truncated for",
                   "cost_provenance uncertain", "of BYOK inference was billed by your own provider keys"):
        assert any(needle in note for note in notes), (needle, notes)
    answers = _answers([usage], _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter"))
    assert answers["ai_token_volume"] == "low" and answers["volume_not_answered_because"] == []
    # an unverified BYOK split is a spend gap only, and it is the one reason given
    assert answers["ai_monthly_spend"] is None
    (why,) = answers["spend_not_answered_because"]
    assert "cost_provenance uncertain" in why
    # with that row's provenance settled, the same month answers spend too: no reader note blocks it
    usage["metadata"]["capture_warnings"] = [n for n in notes if "cost_provenance" not in n]
    settled = _answers([usage], _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter"))
    assert settled["ai_monthly_spend"] == "<$500" and settled["spend_not_answered_because"] == []


def test_a_real_openrouter_month_whose_analytics_metadata_failed_still_answers_volume(tmp_path) -> None:
    """A failed analytics-meta.json makes the reader skip the three analytics files. Tokens come from activity.json."""
    capture = tmp_path / "capture"
    shutil.copytree(FIXTURES / "bma-openrouter-usage" / "capture", capture)
    manifest = json.loads((capture / "manifest.json").read_text(encoding="utf-8"))
    for entry in manifest["captures"]:
        if entry["file"] == "analytics-meta.json":
            entry.update(status="failed", note="HTTP 500")
        elif entry["file"].startswith("analytics"):
            entry.update(status="skipped", note="analytics metadata unavailable")
    (capture / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter")
    whole = _real_usage(tmp_path, "openrouter-usage.py", "bma-openrouter-usage")
    reader = _module("bma_real_reader_openrouter_meta_failed", "openrouter-usage.py")
    out = tmp_path / "meta-failed.json"
    assert reader.main(["summarize", "--capture-dir", str(capture), "--out", str(out)]) == 0
    usage = json.loads(out.read_text(encoding="utf-8"))
    usage["metadata"].update(active_days=usage["metadata"]["window_days"], partial_window=False)
    notes = usage["metadata"]["capture_warnings"]
    assert "analytics-meta.json failed (HTTP 500)" in notes
    assert "analytics-volume.json skipped (analytics metadata unavailable)" in notes
    # the same tokens as the complete capture, so the volume is answered; only the spend answer is withheld
    assert sum(PREVIEW._tokens(r) for r in usage["usage_by_model"]) == sum(PREVIEW._tokens(r) for r in whole["usage_by_model"])
    answers = _answers([usage], profile)
    assert answers["ai_token_volume"] == _answers([whole], profile)["ai_token_volume"] == "low"
    assert answers["volume_not_answered_because"] == []
    assert answers["ai_monthly_spend"] is None
    assert any("analytics-volume.json skipped" in why for why in answers["spend_not_answered_because"])


def test_a_real_openai_month_with_a_failed_usage_file_answers_neither(tmp_path) -> None:
    usage = _real_usage(tmp_path, "openai-usage.py", "bma-openai-usage")
    assert usage["metadata"]["capture_warnings"] == ["usage-audio-transcriptions.json failed (HTTP 403 Missing scope)"]
    answers = _answers([usage])
    assert (answers["ai_monthly_spend"], answers["ai_token_volume"]) == (None, None)
    assert answers["volume_not_answered_because"] == ["openai_usage_api: usage-audio-transcriptions.json failed (HTTP 403 Missing scope)"]


@pytest.mark.parametrize(("warning", "blocks"), [
    ("usage-messages.json failed (HTTP 500)", "both"), ("usage-embeddings.json skipped (HTTP 403)", "both"),
    ("activity.json failed (HTTP 500)", "both"),
    ("activity empty but credits.total_usage is $12 lifetime — spend exists outside the 30-day window; per-model attribution unavailable", "both"),
    ("something a later reader version writes", "both"),
    ("cost-report.json failed (HTTP 403)", "spend"), ("costs.json failed (401)", "spend"),
    ("analytics.json skipped — cost_provenance is unknown for all models", "spend"),
    ("analytics.json skipped (HTTP 403)", "spend"), ("analytics-meta.json failed (HTTP 500)", "spend"),
    ("analytics-volume.json skipped (analytics metadata unavailable)", "spend"), ("analytics-volume.json failed (HTTP 500)", "spend"),
    ("gpt-4o: cost_provenance uncertain — at least one contributing permaslug has no Analytics signal", "spend"),
    ("usage-messages-hourly.json failed (HTTP 500)", None), ("usage-completions-minute.json skipped (no busiest on-demand day from the hourly capture)", None),
    ("analytics-hourly.json skipped (HTTP 403)", None), ("key.json skipped (HTTP 403)", None),
    ("analytics.json ok (truncated for anthropic/claude-sonnet-5-20261001)", None),
    ("cost_report does not include priority tier spend; this total excludes it", None),
    ("$2.0 of BYOK inference was billed by your own provider keys and is not in monthly_cost_usd", None),
    ("gpt-4o: guardrail_invoked_count not measured (metric not offered or not reported); null, not zero", None),
])
def test_each_reader_warning_blocks_only_what_it_leaves_unknown(warning, blocks) -> None:
    assert PREVIEW._warning_blocks(warning) == blocks
    answers = _answers([_usage(capture_warnings=[warning])])
    assert (answers["ai_token_volume"] is None) == (blocks == "both")
    assert (answers["ai_monthly_spend"] is None) == (blocks in ("both", "spend"))


def test_every_warning_text_the_readers_write_is_classified() -> None:
    """A new warning in a reader must be given a rule in _warning_blocks, not fall to the block-both default by accident."""
    shared = PLUGIN_ROOT / "skills" / "shared" / "usage"
    sources = {name: (shared / name).read_text(encoding="utf-8") for name in ("anthropic_capture.py", "openai_capture.py", "openrouter_capture.py")}
    # one file-status line per reader, plus the five free-text warnings classified by name in _warning_blocks
    assert {name: text.count("warnings.append(") for name, text in sources.items()} == {
        "anthropic_capture.py": 1, "openai_capture.py": 0, "openrouter_capture.py": 5}
    for name, text in sources.items():
        assert text.count("""warnings = [f"{c['file']} {c['status']}\"""") == 1, name
    for needle in ("cost_report does not include ", ": cost_provenance uncertain", "cost_provenance is unknown for all models",
                   "activity empty but credits.total_usage", "of BYOK inference was billed by your own provider keys",
                   "not measured (metric not offered or not reported)"):
        assert any(needle in text for text in sources.values()), needle


@pytest.mark.parametrize("file", ["usage-completions-hourly.json", "usage-completions-minute.json"])
def test_a_failed_peak_detail_file_does_not_block_the_answers(file) -> None:
    answers = _answers([_usage(capture_warnings=[f"{file} failed (HTTP 500)"])])
    assert (answers["ai_monthly_spend"], answers["ai_token_volume"]) == ("$500-$2K", "medium")


# --------------------------------------------------------------------------- every source the profile lists must be measured
def test_a_source_no_reader_measured_blocks_both_answers() -> None:
    profile = _profile("bma-scan-workloads-mixed")
    providers = {s["provider"] for s in profile["ai_sources"]}
    assert len(providers) > 1, "the fixture must list more than one provider"
    answers = _answers([_usage()], profile)
    assert (answers["ai_monthly_spend"], answers["ai_token_volume"]) == (None, None)
    assert any("usage was not measured" in why for why in answers["volume_not_answered_because"])


def test_a_reader_for_another_provider_does_not_count() -> None:
    answers = _answers([_usage(source="anthropic_usage_api", model="claude-sonnet-4-5")])
    assert answers["ai_token_volume"] is None
    assert "openai/openai_api usage was not measured" in answers["volume_not_answered_because"]


def test_a_gateway_only_source_is_answered_by_the_openrouter_reader_alone() -> None:
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter")
    usage = _usage(source="openrouter_usage_api", model="anthropic/claude-sonnet-4-5")
    assert _answers([usage], profile)["ai_token_volume"] == "medium"
    blocked = _answers([_usage(source="anthropic_usage_api", model="claude-sonnet-4-5")], profile)
    assert blocked["ai_token_volume"] is None
    assert "anthropic/anthropic_api usage through openrouter was not measured" in blocked["volume_not_answered_because"]


def test_another_gateway_is_never_measured() -> None:
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="litellm")
    answers = _answers([_usage(source="openrouter_usage_api", model="anthropic/claude-sonnet-4-5")], profile)
    assert answers["ai_token_volume"] is None
    assert "anthropic/anthropic_api usage through litellm was not measured" in answers["volume_not_answered_because"]


def test_a_profile_that_cannot_rule_out_direct_calls_needs_the_direct_reader() -> None:
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter")
    profile["schema_version"] = "1.1"
    del profile["workloads"][0]["gateway"]
    answers = _answers([_usage(source="openrouter_usage_api", model="anthropic/claude-sonnet-4-5")], profile)
    assert answers["ai_token_volume"] is None
    assert "anthropic/anthropic_api usage was not measured" in answers["volume_not_answered_because"]


def test_a_model_with_no_workload_keeps_the_direct_reader_required() -> None:
    """validate-ai-profile.py reports the source as direct False, but the model without a workload has direct None."""
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter")
    source = profile["ai_sources"][0]
    extra = dict(copy.deepcopy(source["model_observations"][0]), normalized_model="claude-haiku-4-5", raw_model="claude-haiku-4-5")
    source["models"].append("claude-haiku-4-5")
    source["model_observations"].append(extra)
    profile["gateways"][0]["upstreams"][0]["model_families"][0]["models"].append("claude-haiku-4-5")
    summary = PREVIEW.validator.validate_profile(profile)["ai_sources"][0]
    assert summary["direct"] is False and {m["model"]: m["direct"] for m in summary["models"]} == {"claude-sonnet-4-5": False, "claude-haiku-4-5": None}
    answers = _answers([_usage(source="openrouter_usage_api", model="anthropic/claude-sonnet-4-5")], profile)
    assert (answers["ai_monthly_spend"], answers["ai_token_volume"]) == (None, None)
    assert "anthropic/anthropic_api usage was not measured" in answers["volume_not_answered_because"]
    # with the direct reader as well, the same profile is answered
    both = [_usage(source="openrouter_usage_api", model="anthropic/claude-sonnet-4-5"), _usage(source="anthropic_usage_api", model="claude-opus-4-1")]
    assert _answers(both, profile)["ai_token_volume"] is not None


def test_a_model_measured_by_two_readers_blocks_both_answers() -> None:
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5", gateway="openrouter")
    profile["workloads"].append(dict(profile["workloads"][0], workload_id="direct-call"))
    del profile["workloads"][1]["gateway"]
    usage = [_usage(source="anthropic_usage_api", model="claude-sonnet-4-5"), _usage(source="openrouter_usage_api", model="anthropic/claude-sonnet-4-5")]
    answers = _answers(usage, profile)
    assert (answers["ai_monthly_spend"], answers["ai_token_volume"]) == (None, None)
    assert any("measured by two sources" in why for why in answers["volume_not_answered_because"])


# --------------------------------------------------------------------------- Clarify reads the answer, never computes it
def test_clarify_skips_q3_and_q7_only_on_the_computed_answer() -> None:
    for start, end, key, source, lead in (
            ("## Q3 ", "## Q5 ", "ai_monthly_spend", "migration-preview.json:measured_usage.monthly_cost_usd", "_Never asked._"),
            ("## Q7 ", "## Q10.5 ", "ai_token_volume", "migration-preview.json:measured_usage.total_tokens", "_Skip when:_")):
        body = CLARIFY[CLARIFY.index(start):CLARIFY.index(end)]
        skip = next(line for line in body.splitlines() if line.startswith(lead))
        assert f"`measured_usage.answers.{key}` and it is not `null`" in skip
        assert f'`source: "{source}"`' in skip and '`chosen_by: "extracted"`' in skip
        assert "`scripts/migration-preview.py` sets it only when" in skip
        if key == "ai_token_volume":
            assert "Otherwise ask as below" in skip and 'recorded with `chosen_by: "user"`' in body  # the asked path is unchanged
        else:
            assert "Otherwise write no `ai_monthly_spend` key and list Q3 in none of the question lists" in skip
            assert "tell the user the figure as information, with no question" in body and "No default:" in body
            assert 'records the band below with `chosen_by: "user"`' in body and "Don't know" not in body


def test_detected_mantle_signals_are_confirmed_on_the_sheet_and_not_asked_again() -> None:
    q = CLARIFY[CLARIFY.index("## Q10.5 "):CLARIFY.index("## Q11 ")]
    assert "confirm each with the user" not in q
    for rule in ("is confirmed on the Step 1.75 sheet", "not by a second question here", "one the user declined is dropped",
                 "Sub-questions a to c are not asked", "With no confirmed signal for a, b or c, record nothing for it",
                 "Sub-question d is always asked"):
        assert rule in q, rule
    sheet = CLARIFY[CLARIFY.index("## Step 1.75"):CLARIFY.index("## Step 2:")]
    for row in ("| Provider-run features |", "| Monthly AI spend |", "| Monthly AI volume |"):
        assert row in sheet, row


def _flat(start: str, end: str) -> str:
    return " ".join(CLARIFY[CLARIFY.index(start):CLARIFY.index(end)].split())


def test_sheet_decisions_on_batch_2_questions_survive_a_resume_after_batch_1() -> None:
    sheet = _flat("## Step 1.75", "## Step 2:")
    assert "**Sheet decisions on Batch 2 questions.**" in sheet
    assert "The Batch 1 draft saves them in `metadata.sheet_decisions`" in sheet
    assert ('a later batch, a resume, the fast path, and "use defaults for the rest" never replace a corrected volume, '
            "bring back a declined signal, or drop a confirmed one") in sheet
    draft = _flat("### Batch 1 → Save Draft", "### Batch 2 —")
    assert "with Batch 1 answers and the Step 1.75 sheet's decisions on Batch 2 questions (`sheet_decisions`" in draft
    assert '"sheet_decisions": { "ai_token_volume": {' in draft and '"mantle_signals": { "confirmed": [...], "declined": [...] }' in draft
    resume = next(line for line in CLARIFY.splitlines() if line.startswith("- If 1: load the draft"))
    assert "Do not show the Step 1.75 sheet again" in resume
    assert "take the Q7 value and the confirmed and declined signals from the draft's `metadata.sheet_decisions`" in resume
    assert "A draft without `sheet_decisions`" in resume and "run Step 1.75 again before Batch 2" in resume
    q7 = next(line for line in _section_lines("## Q7 ", "## Q10.5 ") if line.startswith("_Skip when:_"))
    assert "A volume the user corrected on the Step 1.75 sheet" in q7 and "wins over this rule" in q7
    assert "do not replace it with the measured tier" in q7
    # the draft-only field does not reach preferences.json
    assert "(`draft`, `batches_completed`, `batches_remaining`, `sheet_decisions`)" in _flat("## Step 3:", "## Step 4:")


def _section_lines(start: str, end: str) -> list[str]:
    return CLARIFY[CLARIFY.index(start):CLARIFY.index(end)].splitlines()


def test_a_confirmed_signal_reaches_mantle_requirements_on_the_fast_path_and_under_defaults() -> None:
    fast = _flat("## Step 1.5", "## Step 1.75")
    assert "Q10.5 is not asked on this path." in fast
    assert ("Each signal the user confirmed on the Step 1.75 sheet is written to `ai_constraints.mantle_requirements` as Q10.5 describes; "
            "with no confirmed signal Q10.5 takes its default.") in fast
    q = _flat("## Q10.5 ", "## Q11 ")
    assert "The default answers only the sub-questions no confirmed signal answered." in q
    assert ('write its `source: "detected"` entry on every path, including the Step 1.5 fast path and "use defaults for the rest": '
            'write no `selector: "none"` entry, use `chosen_by: "user"`') in q
    assert '"Mantle-only requirements other than the detected ones were not confirmed by the user"' in q
    # the plain default is still there for a run with no confirmed signal
    assert 'Default: `[{ "workload_id": "*", "selector": "none", "source": "none" }]` with `chosen_by: "default"`' in q


# --------------------------------------------------------------------------- the report names the real source of a measured answer
def test_the_report_does_not_call_a_measured_answer_found_in_code() -> None:
    report = _module("bma_report_ai_measured_answers", "report-ai.py")
    row = {"chosen_by": "extracted", "prompt": "Detected", "design_consequence": "x"}
    prefs = {"ai_constraints": {
        "ai_token_volume": dict(row, value="medium", question_id="Q7", source="migration-preview.json:measured_usage.total_tokens"),
        "ai_model_baseline": dict(row, value="gpt-4o", question_id="Q5", source="ai-profile:ai_sources[].models")}}
    html = report.render_config({"data": {"preferences.json": prefs}})
    volume, model = (next(r for r in html.split("<tr") if value in r) for value in (">medium<", ">gpt-4o<"))
    assert "Measured usage" in volume and "Found in your code" not in volume
    assert "Found in your code" in model and "Measured usage" not in model
