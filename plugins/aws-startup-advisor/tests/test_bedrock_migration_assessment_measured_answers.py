"""Clarify takes Q3 and Q7 from measured usage only when migration-preview.py says the measurement answers them."""
from __future__ import annotations

import copy
import importlib.util
import json
import re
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
                                            (9999.99, "$2K-$10K"), (10000, ">$10K")])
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
    q3 = CLARIFY[CLARIFY.index("## Q3 "):CLARIFY.index("## Q4 ")]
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


@pytest.mark.parametrize("usage", [
    _usage(cost=None, cost_status="cost_unavailable"),
    _usage(source="anthropic_usage_api", model="claude-sonnet-4-5", uncosted_service_tiers=["priority"]),
], ids=["cost-request-failed", "uncosted-tier"])
def test_unknown_spend_blocks_only_the_spend_answer(usage) -> None:
    profile = _one_source("anthropic", "anthropic_api", "claude-sonnet-4-5") if usage["metadata"]["source"].startswith("anthropic") else None
    answers = _answers([usage], profile)
    assert answers["ai_monthly_spend"] is None and answers["spend_not_answered_because"]
    assert answers["ai_token_volume"] == "medium" and answers["volume_not_answered_because"] == []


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
    for start, end, key, source in (("## Q3 ", "## Q4 ", "ai_monthly_spend", "migration-preview.json:measured_usage.monthly_cost_usd"),
                                    ("## Q7 ", "## Q8 ", "ai_token_volume", "migration-preview.json:measured_usage.total_tokens")):
        body = CLARIFY[CLARIFY.index(start):CLARIFY.index(end)]
        skip = next(line for line in body.splitlines() if line.startswith("_Skip when:_"))
        assert f"`measured_usage.answers.{key}` and it is not `null`" in skip
        assert f'`source: "{source}"`' in skip and '`chosen_by: "extracted"`' in skip
        assert "`scripts/migration-preview.py` sets it only when" in skip and "Otherwise ask as below" in skip
        assert 'recorded with `chosen_by: "user"`' in body  # the asked path is unchanged


def test_detected_mantle_signals_are_confirmed_on_the_sheet_and_not_asked_again() -> None:
    q = CLARIFY[CLARIFY.index("## Q10.5 "):CLARIFY.index("## Q11 ")]
    assert "confirm each with the user" not in q
    for rule in ("is confirmed on the Step 1.75 sheet", "not by a second question here", "one the user declined is dropped",
                 "Ask only the sub-questions no signal answered",
                 "Sub-question d is always asked"):
        assert rule in q, rule
    sheet = CLARIFY[CLARIFY.index("## Step 1.75"):CLARIFY.index("## Step 2:")]
    for row in ("| Provider-run features |", "| Monthly AI spend |", "| Monthly AI volume |"):
        assert row in sheet, row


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
