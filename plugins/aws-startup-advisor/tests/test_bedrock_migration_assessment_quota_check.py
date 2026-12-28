"""bedrock-migration-assessment quota check: measured peaks against the account's Bedrock quotas, never a guessed 'enough'."""
from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
SCRIPT = BMA / "scripts" / "quota-check.py"
GUIDE = (BMA / "references/checks/quota-check.md").read_text(encoding="utf-8")
SKILL = (BMA / "SKILL.md").read_text(encoding="utf-8")
QUOTA_DOC = (PLUGIN_ROOT / "skills/shared/ai/bedrock-quotas.md").read_text(encoding="utf-8")
TABLE = json.loads((PLUGIN_ROOT / "skills/shared/ai/bedrock-quota-burndown.json").read_text(encoding="utf-8"))

spec = importlib.util.spec_from_file_location("bma_quota_check", SCRIPT)
QC = importlib.util.module_from_spec(spec)
sys.modules["bma_quota_check"] = QC
spec.loader.exec_module(QC)

PREFIX = {"in_region": "On-demand model inference", "geo": "Cross-region model inference", "global": "Global cross-region model inference"}


def _quota(name: str, value: float, adjustable: bool = True) -> dict:
    return {"QuotaName": name, "QuotaCode": "L-" + f"{abs(hash(name)) % 16**8:08X}", "Value": value, "Adjustable": adjustable}


def _runtime(scope: str, model: str, tpm: float, rpm: float | None = None, adjustable: bool = True) -> list[dict]:
    out = [_quota(f"{PREFIX[scope]} tokens per minute for {model}", tpm, adjustable)]
    return out + ([_quota(f"{PREFIX[scope]} requests per minute for {model}", rpm, adjustable)] if rpm is not None else [])


def _mantle(model: str, tin: float, tout: float) -> list[dict]:
    return [_quota(f"[bedrock-mantle endpoint] Input tokens per minute for {model}", tin),
            _quota(f"[bedrock-mantle endpoint] Output tokens per minute for {model}", tout)]


def _usage(*rows: dict) -> dict:
    return {"metadata": {"source": "openai_usage_api", "window_days": 30, "active_days": 30, "partial_window": False},
            "summary": {"monthly_cost_usd": 1.0}, "usage_by_model": list(rows)}


def _row(model: str, tin: float | None, tout: float | None, rpm: float | None = None, **extra) -> dict:
    return {"model": model, "input_tokens": 1, "output_tokens": 1,
            "peak": {"peak_input_tokens_per_minute": tin, "peak_output_tokens_per_minute": tout, "peak_requests_per_minute": rpm, "peak_source": "minute"},
            **extra}


def _design(*pairs: tuple[str, str], path: str = "runtime_openai_cris") -> dict:
    return {"ai_architecture": {"bedrock_models": [{"source_model_id": s, "aws_model_id": t, "migration_path": path} for s, t in pairs]}}


def _check(design: dict, usage: list[dict], quotas: list[dict] | None, headroom: float = 1.5) -> dict:
    return QC.check(design, usage, quotas, headroom, TABLE)


def _one(result: dict) -> dict:
    assert len(result["targets"]) == 1, result["targets"]
    return result["targets"][0]


TERRA = _design(("gpt-4o", "us.openai.gpt-5.6-terra"))
PEAK = [_usage(_row("gpt-4o", 100_000, 20_000, 60))]  # 100,000 + 20,000 x 10 = 300,000; x 1.5 headroom = 450,000


# --------------------------------------------------------------------------- the need and the verdict
def test_runtime_need_weights_output_tokens_and_adds_headroom() -> None:
    target = _one(_check(TERRA, PEAK, _runtime("geo", "GPT-5.6 Terra", 450_000, 90)))
    tokens, requests = target["lines"]
    assert (tokens["peak"], tokens["with_headroom"], tokens["quota"], tokens["status"]) == (300_000, 450_000, 450_000, "enough")
    assert (requests["peak"], requests["with_headroom"], requests["status"]) == (60, 90, "enough")
    assert (target["status"], target["output_burndown"], target["output_burndown_basis"]) == ("enough", 10, "listed")


def test_a_quota_one_token_short_needs_an_increase_and_drafts_the_request() -> None:
    result = _check(TERRA, PEAK, _runtime("geo", "GPT-5.6 Terra", 449_999))
    line = _one(result)["lines"][0]
    assert result["status"] == _one(result)["status"] == line["status"] == "increase_needed"
    for part in ("Requesting 450,000", "Cross-region model inference tokens per minute for GPT-5.6 Terra", line["quota_code"], "now 449,999", "300,000 per minute"):
        assert part in line["request"], part


def test_a_quota_that_cannot_be_raised_is_not_drafted_as_a_request() -> None:
    line = _one(_check(TERRA, PEAK, _runtime("geo", "GPT-5.6 Terra", 1000, adjustable=False)))["lines"][0]
    assert line["status"] == "increase_needed" and "is not adjustable" in line["request"] and "Requesting" not in line["request"]


def test_mantle_compares_input_and_output_separately_with_no_rate() -> None:
    design = _design(("gpt-4o", "openai.gpt-5.6-terra"), path="mantle_openai_responses")
    target = _one(_check(design, PEAK, _mantle("GPT-5.6 Terra", 150_000, 29_999)))
    tin, tout = target["lines"]
    assert (tin["with_headroom"], tin["status"], tout["with_headroom"], tout["status"]) == (150_000, "enough", 30_000, "increase_needed")
    assert target["endpoint"] == "bedrock-mantle" and "output_burndown" not in target and target["status"] == "increase_needed"


def test_source_models_that_share_a_target_are_added_and_batch_rows_left_out() -> None:
    design = _design(("gpt-4o", "us.openai.gpt-5.6-terra"), ("gpt-4.1", "us.openai.gpt-5.6-terra"))
    usage = [_usage(_row("gpt-4o", 100_000, 20_000), _row("openai/gpt-4.1", 50_000, 0), _row("gpt-4o", 9e9, 9e9, batch=True),
                    _row("gpt-4o", 9e9, 9e9, service_tier="batch"), _row("gpt-4o", 9e9, 9e9, service_tier="unknown"))]
    target = _one(_check(design, usage, _runtime("geo", "GPT-5.6 Terra", 10**9)))
    assert target["lines"][0]["peak"] == 350_000 and target["source_models"] == ["gpt-4o", "gpt-4.1"] and target["status"] == "enough"


# --------------------------------------------------------------------------- never a guessed 'enough'
def test_no_quota_file_reports_the_need_and_not_a_verdict() -> None:
    result = _check(TERRA, PEAK, None)
    target = _one(result)
    assert result["status"] == target["status"] == "quota_not_read" and result["quota_region"] is None
    # the measured need is still there, as numbers: 100,000 + 20,000 x 10 tokens and 60 requests per minute, x 1.5
    tokens, requests = target["lines"]
    assert (tokens["dimension"], tokens["peak"], tokens["with_headroom"]) == ("tokens per minute (input + output x 10)", 300_000, 450_000)
    assert (requests["dimension"], requests["peak"], requests["with_headroom"]) == ("requests per minute", 60, 90)
    assert (target["output_burndown"], target["output_burndown_basis"]) == (10, "listed")
    for line in target["lines"]:
        assert line["status"] == "quota_not_read" and "quota" not in line and "request" not in line


def test_no_quota_file_gives_both_rates_for_an_unknown_rate_and_both_dimensions_for_mantle() -> None:
    unknown = _one(_check(_design(("gpt-4o", "us.anthropic.claude-sonnet-5-5")), PEAK, None))
    assert [line["with_headroom"] for line in unknown["lines"]] == [180_000, 600_000, 90] and unknown["status"] == "quota_not_read"
    mantle = _one(_check(_design(("gpt-4o", "openai.gpt-5.6-terra"), path="mantle_openai_responses"), PEAK, None))
    assert [(line["dimension"], line["with_headroom"]) for line in mantle["lines"]] == [("input tokens per minute", 150_000),
                                                                                       ("output tokens per minute", 30_000)]


@pytest.mark.parametrize("name", ["GPT-5.6 Terra Preview", "GPT-5.6", "GPT-5.6 Luna", "GPT-6.1 Terra"])
def test_a_quota_for_a_similarly_named_model_is_never_used(name) -> None:
    target = _one(_check(TERRA, PEAK, _runtime("geo", name, 10**9)))
    assert target["status"] == "quota_not_found" and target["lines"][0]["status"] == "quota_not_found"
    assert "nothing here says the quota is enough" in target["detail"]


@pytest.mark.parametrize(("model_id", "scope"), [("us.openai.gpt-5.6-terra", "in_region"), ("us.openai.gpt-5.6-terra", "global"),
                                                 ("openai.gpt-5.6-terra", "geo"), ("global.openai.gpt-5.6-terra", "geo")])
def test_a_quota_for_another_scope_is_never_used(model_id, scope) -> None:
    target = _one(_check(_design(("gpt-4o", model_id)), PEAK, _runtime(scope, "GPT-5.6 Terra", 10**9)))
    assert target["status"] == "quota_not_found"


def test_a_runtime_quota_is_never_used_for_mantle_or_the_reverse() -> None:
    mantle = _design(("gpt-4o", "openai.gpt-5.6-terra"), path="mantle_openai_responses")
    assert _one(_check(mantle, PEAK, _runtime("in_region", "GPT-5.6 Terra", 10**9)))["status"] == "quota_not_found"
    assert _one(_check(_design(("gpt-4o", "openai.gpt-5.6-terra")), PEAK, _mantle("GPT-5.6 Terra", 10**9, 10**9)))["status"] == "quota_not_found"


def test_a_source_model_with_no_peak_keeps_the_target_from_being_enough() -> None:
    design = _design(("gpt-4o", "us.openai.gpt-5.6-terra"), ("gpt-4.1", "us.openai.gpt-5.6-terra"))
    result = _check(design, PEAK, _runtime("geo", "GPT-5.6 Terra", 10**9))
    assert _one(result)["status"] == result["status"] == "partly_measured" and _one(result)["unmeasured_source_models"] == ["gpt-4.1"]


@pytest.mark.parametrize("usage", [[], [_usage(_row("gpt-4o", None, None))], [_usage({"model": "gpt-4o", "peak": None})],
                                   [_usage(_row("gpt-4o", 5, 5, batch=True))]], ids=["no-profile", "day-only-peak", "no-peak", "batch-only"])
def test_no_per_minute_peak_means_no_verdict(usage) -> None:
    target = _one(_check(TERRA, usage, _runtime("geo", "GPT-5.6 Terra", 10**9)))
    assert target["status"] == "no_peak_measured" and target["lines"] == []


def test_the_overall_status_is_the_most_serious_one() -> None:
    design = _design(("gpt-4o", "us.openai.gpt-5.6-terra"), ("gpt-4o-mini", "us.openai.gpt-5.6-luna"))
    usage = [_usage(_row("gpt-4o", 100_000, 20_000), _row("gpt-4o-mini", 1000, 100))]
    quotas = _runtime("geo", "GPT-5.6 Terra", 10) + _runtime("geo", "GPT-5.6 Luna", 10**9)
    result = _check(design, usage, quotas)
    assert [t["status"] for t in result["targets"]] == ["increase_needed", "enough"] and result["status"] == "increase_needed"


# --------------------------------------------------------------------------- quota names match the model exactly
@pytest.mark.parametrize(("model_id", "quota_model"), [
    ("us.anthropic.claude-sonnet-5", "Anthropic Claude Sonnet 5"), ("us.anthropic.claude-sonnet-5-5", "Anthropic Claude Sonnet 5.5"),
    ("us.anthropic.claude-haiku-4-5-20251001-v1:0", "Anthropic Claude Haiku 4.5"), ("us.amazon.nova-lite-v1:0", "Amazon Nova Lite"),
    ("us.cohere.embed-v4:0", "Cohere Embed V4"), ("us.amazon.titan-embed-text-v2:0", "Amazon Titan Text Embeddings V2"),
    ("us.amazon.titan-embed-text-v1", "Amazon Titan Text Embeddings"), ("us.openai.gpt-5.5", "GPT-5.5")])
def test_real_quota_name_shapes_match_their_model(model_id, quota_model) -> None:
    decoys = [m for _, m in [("", "Anthropic Claude Sonnet 5"), ("", "Anthropic Claude Sonnet 5.5"), ("", "Amazon Titan Text Embeddings"),
                             ("", "Amazon Titan Text Embeddings V2"), ("", "Anthropic Claude 3.5 Sonnet")] if m != quota_model]
    quotas = [q for m in decoys for q in _runtime("geo", m, 1)] + _runtime("geo", quota_model, 777)
    found = QC.find_quotas(quotas, model_id, "geo")
    assert found["tpm"]["value"] == 777 and found["tpm"]["name"].endswith(quota_model)


@pytest.mark.parametrize("prefix", ["us", "us-gov", "eu", "apac", "jp", "au", "ca", "in", "global"])
def test_every_inference_profile_prefix_design_writes_is_read_as_a_profile(prefix) -> None:
    model = f"{prefix}.anthropic.claude-sonnet-4-5-20250929-v1:0"
    scope = "global" if prefix == "global" else "geo"
    assert QC.scope_of({"aws_model_id": model}) == scope
    assert QC.model_tokens(model) == ["claude", "sonnet", "4", "5"]
    assert QC.burndown(model, TABLE) == (5, "listed")
    other = "geo" if scope == "global" else "global"
    quotas = _runtime(other, "Anthropic Claude Sonnet 4.5 V1", 1) + _runtime("in_region", "Anthropic Claude Sonnet 4.5 V1", 1) \
        + _runtime(scope, "Anthropic Claude Sonnet 4.5 V1", 10**9)
    target = _one(_check(_design(("gpt-4o", model)), PEAK, quotas))
    assert target["status"] == "enough" and target["quota_scope"] == QC.SCOPES[scope][1]
    assert target["lines"][0]["quota"] == 10**9 and target["lines"][0]["dimension"] == "tokens per minute (input + output x 5)"


def test_the_profile_prefixes_are_the_ones_design_accepts() -> None:
    design_source = (BMA / "scripts" / "design-ai.py").read_text(encoding="utf-8")
    (pattern,) = re.findall(r'^CRIS_PREFIX = re\.compile\(r"([^"]+)"\)', design_source, flags=re.M)
    assert QC.PROFILE_PREFIX.pattern == pattern


# --------------------------------------------------------------------------- the Region the quotas were read in
def _read_in(region: str, quotas: list[dict]) -> list[dict]:
    return [dict(q, QuotaArn=f"arn:aws:servicequotas:{region}:111122223333:bedrock/{q['QuotaCode']}") for q in quotas]


def _check_in(design: dict, quotas: list[dict], design_region: str | None) -> dict:
    return QC.check(design, PEAK, quotas, 1.5, TABLE, design_region)


def test_quotas_read_in_another_region_are_never_reported_as_enough() -> None:
    plenty = _read_in("us-west-2", _runtime("geo", "GPT-5.6 Terra", 10**9, 10**6))
    result = _check_in(TERRA, plenty, "us-east-1")
    target = _one(result)
    assert result["status"] == target["status"] == "quota_region_mismatch"
    assert (result["design_region"], result["quota_region"]) == ("us-east-1", "us-west-2")
    assert "us-west-2" in target["detail"] and "us-east-1" in target["detail"]
    # the need is reported, and no quota value from the other Region sits beside it
    assert [(line["with_headroom"], line["status"]) for line in target["lines"]] == [(450_000, "quota_region_mismatch"), (90, "quota_region_mismatch")]
    assert all("quota" not in line for line in target["lines"])


def test_quotas_read_in_the_designs_region_are_compared_and_the_region_recorded() -> None:
    result = _check_in(TERRA, _read_in("us-east-1", _runtime("geo", "GPT-5.6 Terra", 450_000)), "us-east-1")
    assert result["status"] == "enough" and (result["design_region"], result["quota_region"]) == ("us-east-1", "us-east-1")
    assert not [note for note in result["notes"] if "Region" in note]


def test_a_file_that_mixes_regions_is_not_compared() -> None:
    quotas = _read_in("us-west-2", _runtime("geo", "GPT-5.6 Terra", 10**9)) + _read_in("us-east-1", _runtime("geo", "GPT-5.6 Terra", 10**9))
    for design_region in ("us-east-1", None):
        result = _check_in(TERRA, quotas, design_region)
        assert result["status"] == "quota_region_mismatch" and result["quota_region"] is None, design_region


def test_an_unknown_region_on_either_side_is_said_and_not_assumed() -> None:
    no_arn = _check_in(TERRA, _runtime("geo", "GPT-5.6 Terra", 450_000), "us-east-1")
    assert no_arn["status"] == "enough" and no_arn["quota_region"] is None
    assert "The quota file does not say which Region it was read in." in no_arn["notes"][0]
    no_design_region = _check_in(TERRA, _read_in("eu-west-1", _runtime("geo", "GPT-5.6 Terra", 450_000)), None)
    assert no_design_region["quota_region"] == "eu-west-1" and no_design_region["design_region"] is None
    assert "The design's Region is not known to this check" in no_design_region["notes"][0]


# --------------------------------------------------------------------------- where an increase request goes
def test_a_mantle_increase_is_drafted_for_the_aws_support_form_with_its_five_fields() -> None:
    design = _design(("gpt-4o", "openai.gpt-5.6-terra"), path="mantle_openai_responses")
    for adjustable in (True, False):  # Service Quotas does not process mantle increases, so its Adjustable flag decides nothing
        quotas = [dict(q, Adjustable=adjustable) for q in _read_in("us-east-1", _mantle("GPT-5.6 Terra", 149_999, 30_000))]
        tin, tout = _one(_check_in(design, quotas, "us-east-1"))["lines"]
        assert tin["status"] == "increase_needed" and tin["request_via"] == "aws_support_limit_increase_form"
        for field in ("AWS Support limit increase request, service Amazon Bedrock.", "Endpoint: bedrock-mantle.", "Region: us-east-1.",
                      "Model: openai.gpt-5.6-terra.", 'Quota: "[bedrock-mantle endpoint] Input tokens per minute for GPT-5.6 Terra".',
                      "Requested value: 150,000 (now 149,999)."):
            assert field in tin["request"], field
        assert "Service Quotas" not in tin["request"] and "not adjustable" not in tin["request"]
        assert tout["status"] == "enough" and "request_via" not in tout


def test_a_runtime_increase_is_drafted_for_service_quotas() -> None:
    line = _one(_check(TERRA, PEAK, _runtime("geo", "GPT-5.6 Terra", 449_999)))["lines"][0]
    assert line["request_via"] == "service_quotas" and line["request"].startswith("Requesting 450,000 for ")
    fixed = _one(_check(TERRA, PEAK, _runtime("geo", "GPT-5.6 Terra", 449_999, adjustable=False)))["lines"][0]
    assert "request_via" not in fixed and "not adjustable" in fixed["request"]


# --------------------------------------------------------------------------- a model measured by two readers
def _openrouter(*rows: dict) -> dict:
    profile = _usage(*rows)
    profile["metadata"]["source"] = "openrouter_usage_api"
    return profile


def test_byok_traffic_measured_by_a_direct_reader_and_openrouter_is_counted_once() -> None:
    quotas = _runtime("geo", "GPT-5.6 Terra", 150_000)  # one reader: 40,000 + 4,000 x 10 = 80,000, x 1.5 = 120,000
    direct = _usage(_row("gpt-4o", 40_000, 4_000))
    routed = _openrouter(_row("openai/gpt-4o", 40_000, 4_000, cost_provenance="byok_passthrough"))
    result = _check(TERRA, [direct, routed], quotas)
    target = _one(result)
    assert target["lines"][0]["peak"] == 80_000 and target["status"] == "enough"
    assert target["overlap_excluded"] == [{"model": "openai/gpt-4o", "cost_provenance": "byok_passthrough"}]
    assert "overlap_counted" not in target
    assert any("counted once" in note for note in result["notes"])
    # the order of the profiles does not matter
    assert _one(_check(TERRA, [routed, direct], quotas))["lines"][0]["peak"] == 80_000


def test_openrouter_traffic_that_is_not_the_direct_readers_is_still_added() -> None:
    quotas = _runtime("geo", "GPT-5.6 Terra", 150_000)
    direct = _usage(_row("gpt-4o", 40_000, 4_000))
    # confirmed not BYOK: separate traffic, so both peaks count (160,000, x 1.5 = 240,000)
    separate = _one(_check(TERRA, [direct, _openrouter(_row("openai/gpt-4o", 40_000, 4_000, cost_provenance="no_byok"))], quotas))
    assert separate["lines"][0]["peak"] == 160_000 and separate["status"] == "increase_needed" and "overlap_excluded" not in separate
    # OpenRouter alone, and OpenRouter beside a direct row that has no peak: the only measured peak is kept
    byok = _row("openai/gpt-4o", 40_000, 4_000, cost_provenance="byok_passthrough")
    alone = _one(_check(TERRA, [_openrouter(byok)], quotas))
    assert alone["lines"][0]["peak"] == 80_000 and "overlap_excluded" not in alone
    no_direct_peak = _one(_check(TERRA, [_usage(_row("gpt-4o", None, None)), _openrouter(byok)], quotas))
    assert no_direct_peak["lines"][0]["peak"] == 80_000 and no_direct_peak["status"] == "enough" and "overlap_excluded" not in no_direct_peak


@pytest.mark.parametrize("provenance", ["mixed", "uncertain", "unknown", None])
def test_an_overlapping_openrouter_row_that_is_not_all_byok_keeps_its_peak(provenance: str | None) -> None:
    """Its credit-funded traffic is not in the direct profile, so leaving the row out would report `enough` on too small a quota."""
    quotas = _runtime("geo", "GPT-5.6 Terra", 120_000)  # covers the direct need alone: 50,000 + 3,000 x 10 = 80,000, x 1.5 = 120,000
    direct = _usage(_row("gpt-4o", 50_000, 3_000))
    assert _one(_check(TERRA, [direct], quotas))["status"] == "enough"
    extra = {} if provenance is None else {"cost_provenance": provenance}
    routed = _openrouter(_row("openai/gpt-4o", 60_000, 4_000, **extra))  # 60,000 + 4,000 x 10 = 100,000
    for profiles in ([direct, routed], [routed, direct]):
        result = _check(TERRA, profiles, quotas)
        target = _one(result)
        assert target["lines"][0]["peak"] == 180_000 and target["lines"][0]["with_headroom"] == 270_000
        assert target["status"] == "increase_needed" and result["status"] == "increase_needed"
        assert target["overlap_counted"] == [{"model": "openai/gpt-4o", "cost_provenance": provenance or "unknown"}]
        assert "overlap_excluded" not in target
        (note,) = [n for n in result["notes"] if "not confirmed as all BYOK" in n]
        assert f"(here: {provenance or 'unknown'})" in note and "can overstate the need" in note
        assert not any("counted once" in n for n in result["notes"])
    # the same row, all BYOK, is still counted once
    all_byok = _one(_check(TERRA, [direct, _openrouter(_row("openai/gpt-4o", 60_000, 4_000, cost_provenance="byok_passthrough"))], quotas))
    assert all_byok["lines"][0]["peak"] == 80_000 and all_byok["status"] == "enough" and "overlap_counted" not in all_byok


# --------------------------------------------------------------------------- output-token rates
@pytest.mark.parametrize(("model_id", "rate", "basis"), [
    ("anthropic.claude-opus-4-8", 15, "listed"), ("us.anthropic.claude-opus-5-5", 10, "listed"), ("us.anthropic.claude-sonnet-5", 10, "listed"),
    ("global.anthropic.claude-sonnet-5-20261001-v1:0", 10, "listed"), ("us.anthropic.claude-opus-5", 10, "listed"),
    ("us.anthropic.claude-fable-5-1", 10, "listed"), ("us.anthropic.claude-fable-5-2", 10, "listed"), ("us.anthropic.claude-fable-5", 5, "listed"),
    ("us.anthropic.claude-mythos-5", 2.5, "listed"), ("us.anthropic.claude-mythos-5-2", 2.5, "listed"),
    ("us.anthropic.claude-haiku-4-5-20251001-v1:0", 5, "listed"), ("anthropic.claude-sonnet-4-7", 5, "listed"),
    ("us.openai.gpt-5.6-terra", 10, "listed"), ("us.openai.gpt-6-astra", 10, "listed"), ("global.openai.gpt-6.3-astra", 10, "listed"),
    ("us.anthropic.claude-sonnet-5-5", None, "unknown"), ("us.anthropic.claude-haiku-5-5", None, "unknown"), ("us.anthropic.claude-opus-6", None, "unknown"),
    ("us.amazon.nova-lite-v1:0", 1, "default"), ("us.openai.gpt-5.5", 1, "default"), ("cohere.embed-v4:0", 1, "default")])
def test_output_token_rate_per_model(model_id, rate, basis) -> None:
    assert QC.burndown(model_id, TABLE) == (rate, basis)


def test_an_unknown_rate_gives_a_verdict_only_when_the_lowest_and_highest_rate_agree() -> None:
    design = _design(("gpt-4o", "us.anthropic.claude-sonnet-5-5"))  # 100,000 + 20,000 x (1 or 15), x 1.5 = 180,000 or 600,000
    need = [line["with_headroom"] for line in _one(_check(design, PEAK, _runtime("geo", "Anthropic Claude Sonnet 5.5", 1)))["lines"]]
    assert need == [180_000, 600_000]
    for quota, status in ((600_000, "enough"), (599_999, "burndown_unknown"), (180_000, "burndown_unknown"), (179_999, "increase_needed")):
        assert _one(_check(design, PEAK, _runtime("geo", "Anthropic Claude Sonnet 5.5", quota)))["status"] == status, quota


UNKNOWN_RATE = _design(("gpt-4o", "us.anthropic.claude-sonnet-5-5"))  # tokens need 180,000 (x1) or 600,000 (x15); requests need 90


@pytest.mark.parametrize(("tpm", "rpm", "status"), [
    (179_999, 90, "increase_needed"),      # both token lines need more: the rates agree, whatever requests say
    (179_999, None, "increase_needed"),
    (600_000, 89, "increase_needed"),      # both token lines fit, requests do not
    (600_000, 90, "enough"),
    (600_000, None, "enough"),
    (300_000, 90, "burndown_unknown"),     # the token lines disagree and nothing else needs an increase
    (300_000, None, "burndown_unknown"),
    (300_000, 89, "increase_needed"),      # the token lines disagree, but requests need an increase either way
])
def test_only_the_two_token_lines_decide_an_unknown_rate(tpm, rpm, status) -> None:
    target = _one(_check(UNKNOWN_RATE, PEAK, _runtime("geo", "Anthropic Claude Sonnet 5.5", tpm, rpm)))
    assert target["output_burndown"] is None and target["status"] == status, target["lines"]
    if (tpm, rpm) == (300_000, 89):
        assert "depends on this model's output-token rate" in target["detail"] and "model card" in target["detail"]


def test_a_default_rate_is_flagged_for_confirmation() -> None:
    target = _one(_check(_design(("gpt-4o", "us.openai.gpt-5.5")), PEAK, _runtime("geo", "GPT-5.5", 10**9)))
    assert target["output_burndown_basis"] == "default" and "Confirm it on the model card" in target["output_burndown_note"]


def test_the_rate_table_and_the_quota_guide_state_the_same_rates() -> None:
    section = QUOTA_DOC[QUOTA_DOC.index("On `bedrock-runtime`, one output token consumes:"):QUOTA_DOC.index("Scripts read these rates from")]
    by_rate: dict[float, str] = {}
    for rate, text in re.findall(r"^- \*\*([\d.]+)\*\* (.*)$", section, flags=re.M):
        by_rate[float(rate)] = by_rate.get(float(rate), "") + " " + text
    for model in TABLE["models"]:
        guide = by_rate[float(model["rate"])]
        words = model["name"].replace("Claude ", "").replace("GPT-5.6 ", "").split()
        assert all(word in guide for word in words), (model["name"], model["rate"])
    assert "Claude 4.8" in by_rate[15.0] and "4.7 and below" in by_rate[5.0] and "unless its model card says otherwise" in by_rate[1.0]
    assert sorted(by_rate) == sorted({float(m["rate"]) for m in TABLE["models"]} | {float(r["rate"]) for r in TABLE["claude_by_version"]}
                                     | {float(TABLE["other_models"])})
    assert "has no published rate" in by_rate[5.0] and TABLE["unlisted_claude"] is None
    assert TABLE["source"] in QUOTA_DOC and f"read {TABLE['read']}" in QUOTA_DOC


# --------------------------------------------------------------------------- the command line
def _cli(tmp_path: Path, *args: str, design: dict | None = TERRA, usage: dict | None = PEAK[0], quotas=None) -> tuple[int, dict]:
    if design is not None:
        (tmp_path / "aws-design-ai.json").write_text(json.dumps(design))
    if usage is not None:
        (tmp_path / "openai-usage-profile.json").write_text(json.dumps(usage))
    extra = []
    if quotas is not None:
        (tmp_path / "q.json").write_text(quotas if isinstance(quotas, str) else json.dumps({"Quotas": quotas}))
        extra = ["--quotas", str(tmp_path / "q.json")]
    proc = subprocess.run([sys.executable, "-B", str(SCRIPT), str(tmp_path), *extra, *args], capture_output=True, text=True)
    assert "Traceback" not in proc.stderr, proc.stderr
    return proc.returncode, json.loads(proc.stdout)


def test_cli_writes_the_result_and_exits_zero(tmp_path) -> None:
    code, out = _cli(tmp_path, "--out", str(tmp_path / "quota-check.json"), quotas=_runtime("geo", "GPT-5.6 Terra", 450_000))
    assert code == 0 and out["ok"] is True and out["status"] == "enough"
    assert json.loads((tmp_path / "quota-check.json").read_text()) == out


def test_cli_takes_the_designs_region_from_the_flag_or_the_runs_preferences(tmp_path) -> None:
    quotas = _read_in("us-west-2", _runtime("geo", "GPT-5.6 Terra", 10**9))
    code, out = _cli(tmp_path, "--region", "us-east-1", quotas=quotas)
    assert code == 0 and out["status"] == "quota_region_mismatch" and out["design_region"] == "us-east-1"
    code, out = _cli(tmp_path, "--region", "us-west-2", quotas=quotas)
    assert code == 0 and out["status"] == "enough" and out["quota_region"] == "us-west-2"
    (tmp_path / "preferences.json").write_text(json.dumps({"design_constraints": {"target_region": {"value": "eu-west-1"}}}))
    code, out = _cli(tmp_path, quotas=quotas)
    assert code == 0 and out["status"] == "quota_region_mismatch" and out["design_region"] == "eu-west-1"
    (tmp_path / "preferences.json").write_text("{not json")
    code, out = _cli(tmp_path, quotas=quotas)
    assert code == 0 and out["design_region"] is None and out["status"] == "enough"


def test_cli_map_replaces_the_design(tmp_path) -> None:
    code, out = _cli(tmp_path, "--map", "gpt-4o=mantle:openai.gpt-5.6-terra", design=None, quotas=_mantle("GPT-5.6 Terra", 150_000, 30_000))
    assert code == 0 and out["status"] == "enough" and out["targets"][0]["endpoint"] == "bedrock-mantle"


@pytest.mark.parametrize(("kwargs", "args", "error"), [
    ({"design": None}, [], "design_not_found"),
    ({"design": {"ai_architecture": {}}}, [], "design_unreadable"),
    ({"design": {"ai_architecture": {"bedrock_models": [{"aws_model_id": 5, "source_model_id": "x"}]}}}, [], "design_unreadable"),
    ({"usage": {"usage_by_model": "x"}}, [], "usage_unreadable"),
    ({"quotas": "{not json"}, [], "quotas_unreadable"),
    ({"quotas": [{"QuotaName": "Something else", "Value": 1}]}, [], "quotas_empty"),
    ({"quotas": []}, [], "quotas_empty"),
    ({}, ["--headroom", "0.5"], "headroom_invalid"),
    ({"design": None}, ["--map", "gpt-4o"], "map_invalid"),
], ids=["no-design", "design-without-rows", "wrong-typed-model-id", "bad-usage", "bad-quota-json", "no-bedrock-quota", "empty-quotas", "headroom", "bad-map"])
def test_cli_names_a_bad_input_and_never_crashes(tmp_path, kwargs, args, error) -> None:
    code, out = _cli(tmp_path, *args, **kwargs)
    assert code == 1 and out["ok"] is False and out["error"] == error and out["detail"]


@pytest.mark.parametrize("value", ["12", None, -5, True, [1]])
def test_a_wrong_typed_quota_value_or_peak_is_not_used(tmp_path, value) -> None:
    quotas = [dict(q, Value=value) for q in _runtime("geo", "GPT-5.6 Terra", 1)]
    code, out = _cli(tmp_path, quotas=quotas)
    assert code == 0 and out["targets"][0]["status"] == "quota_not_found"
    code, out = _cli(tmp_path, usage=_usage(_row("gpt-4o", value, value)), quotas=_runtime("geo", "GPT-5.6 Terra", 10**9))
    assert code == 0 and out["targets"][0]["status"] == "no_peak_measured"


# --------------------------------------------------------------------------- the guide, the skill and the hand-off
def test_guide_names_every_status_and_the_read_only_command() -> None:
    statuses = set(re.findall(r'status="([a-z_]+)"', SCRIPT.read_text(encoding="utf-8"))) | {"enough", "increase_needed"}
    assert statuses == set(re.findall(r"^\| `([a-z_]+)` \|", GUIDE, flags=re.M)) - {"status"}
    for rule in ("aws service-quotas list-service-quotas --service-code bedrock --region <Region> --output json", "`servicequotas:ListServiceQuotas`",
                 "Ask the user before running this read-only command", "Never treat a quota that was not read as enough",
                 "It never submits an increase request", "Do not run this command for them unless they ask", "`bedrock-model-access-for-startups`"):
        assert rule in GUIDE, rule


def test_guide_sends_each_increase_to_the_place_that_processes_it() -> None:
    after = GUIDE[GUIDE.index("## After the check"):]
    runtime, mantle = (next(line for line in after.splitlines() if line.startswith(f"- `increase_needed` on `{endpoint}`"))
                       for endpoint in ("bedrock-runtime", "bedrock-mantle"))
    assert ("aws service-quotas request-service-quota-increase --service-code bedrock --region <Region> --quota-code <quota_code> "
            "--desired-value <with_headroom>") in runtime
    assert "`request_via: service_quotas`" in runtime and "without `--region` the command goes to the user's default Region" in runtime
    assert "`request_via: aws_support_limit_increase_form`" in mantle
    assert "Service Quotas shows these quotas but does not process increases for them" in mantle
    assert "the endpoint (`bedrock-mantle`), the Region, the model, the quota name and the requested value" in mantle
    assert "https://docs.aws.amazon.com/bedrock/latest/userguide/quotas-mantle.html#quotas-mantle-increase" in mantle
    assert "request-service-quota-increase" not in mantle
    assert "--region <Region> --out $MIGRATION_DIR/quota-check.json" in GUIDE and "`design_region`" in GUIDE and "`quota_region`" in GUIDE
    assert "The measured need on each line (`peak` and `with_headroom`)" in GUIDE
    assert "counted once only when the OpenRouter row's `cost_provenance` is `byok_passthrough`" in GUIDE
    assert "`overlap_excluded` names the row and its provenance" in GUIDE
    assert "A row that is `mixed`, `uncertain` or `unknown` can carry credit-funded traffic the direct profile never saw" in GUIDE
    assert "its peak is added to the direct peak and `overlap_counted` names the row and its provenance" in GUIDE
    assert "this can overstate the need by the row's BYOK share" in GUIDE


def test_the_shared_readme_lists_the_rate_table() -> None:
    readme = (PLUGIN_ROOT / "skills/shared/ai/README.md").read_text(encoding="utf-8")
    (row,) = [line for line in readme.splitlines() if line.startswith("| `bedrock-quota-burndown.json`")]
    assert "must state the same rates as `bedrock-quotas.md`" in row and "`quota-check.py`" in row


def test_the_skill_routes_to_the_check_and_the_access_skill_hands_off_to_it() -> None:
    checks = SKILL[SKILL.index("## Checks"):]
    assert "`references/checks/quota-check.md`" in checks and "A check never changes `.phase-status.json`" in checks
    access = (PLUGIN_ROOT / "skills/bedrock-model-access-for-startups/SKILL.md").read_text(encoding="utf-8")
    handoff = access[access.index("## Hand off to other skills"):]
    assert "the quota check in `bedrock-migration-assessment`" in handoff and "Quota Manager" not in access
    assert "quota increases (bedrock-migration-assessment)" in access.split("---")[1]


# --------------------------------------------------------------------------- the route into the design (Design Step 4)
def _stored_check(run_dir: Path, region: str | None, *targets: tuple[str, str, str]) -> None:
    """A quota-check.json as the check writes it: (aws_model_id, endpoint, status) per target."""
    (run_dir / "quota-check.json").write_text(json.dumps({
        "ok": True, "check": "quota", "design_region": region,
        "targets": [{"aws_model_id": m, "endpoint": e, "status": s} for m, e, s in targets]}))


def _prefs(run_dir: Path, region: str) -> None:
    (run_dir / "preferences.json").write_text(json.dumps({"design_constraints": {"target_region": {"value": region}}}))


def test_an_increase_needed_target_is_raised_for_the_design_being_written(tmp_path: Path, capsys) -> None:
    _prefs(tmp_path, "us-east-1")
    _stored_check(tmp_path, "us-east-1", ("us.anthropic.model-a", "bedrock-runtime", "increase_needed"),
                  ("us.openai.model-g", "bedrock-runtime", "enough"), ("openai.gpt-x", "bedrock-mantle", "increase_needed"))
    assert QC.main([str(tmp_path), "--raised-rows"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["raise"] == [{"aws_model_id": "us.anthropic.model-a", "endpoint": "bedrock-runtime"},
                            {"aws_model_id": "openai.gpt-x", "endpoint": "bedrock-mantle"}]


def test_a_result_from_another_region_raises_nothing(tmp_path: Path) -> None:
    _prefs(tmp_path, "eu-west-1")
    _stored_check(tmp_path, "us-east-1", ("us.anthropic.model-a", "bedrock-runtime", "increase_needed"))
    out = QC.raised_rows(tmp_path)
    assert out["raise"] == [] and out["reason"] == "design_region_mismatch"
    assert QC.raised_rows(tmp_path, "us-east-1")["raise"] != []  # --region names the run's Region when preferences.json has none


def test_a_result_with_no_region_or_for_a_run_with_no_region_raises_nothing(tmp_path: Path) -> None:
    _stored_check(tmp_path, None, ("us.anthropic.model-a", "bedrock-runtime", "increase_needed"))
    assert QC.raised_rows(tmp_path)["reason"] == "design_region_mismatch"
    _prefs(tmp_path, "us-east-1")
    assert QC.raised_rows(tmp_path)["reason"] == "design_region_mismatch"


@pytest.mark.parametrize("status", ["enough", "quota_region_mismatch", "partly_measured", "quota_not_found", "burndown_unknown",
                                    "quota_not_read", "no_peak_measured"])
def test_only_increase_needed_raises_a_row(tmp_path: Path, status: str) -> None:
    _prefs(tmp_path, "us-east-1")
    _stored_check(tmp_path, "us-east-1", ("us.anthropic.model-a", "bedrock-runtime", status))
    assert QC.raised_rows(tmp_path) == {"ok": True, "raise": [], "reason": "no_increase_needed", "design_region": "us-east-1"}


def test_a_line_short_of_quota_raises_a_target_whose_other_line_was_not_found(tmp_path: Path) -> None:
    """check() marks a whole target quota_not_found when one line's quota is missing, even if another line is measured short."""
    _prefs(tmp_path, "us-east-1")
    lines = lambda *st: [{"dimension": f"d{i}", "status": x} for i, x in enumerate(st)]  # noqa: E731
    (tmp_path / "quota-check.json").write_text(json.dumps({"ok": True, "check": "quota", "design_region": "us-east-1", "targets": [
        {"aws_model_id": "m-short", "endpoint": "bedrock-runtime", "status": "quota_not_found", "lines": lines("quota_not_found", "increase_needed")},
        {"aws_model_id": "m-missing", "endpoint": "bedrock-runtime", "status": "quota_not_found", "lines": lines("quota_not_found", "enough")},
        {"aws_model_id": "m-ok", "endpoint": "bedrock-runtime", "status": "enough", "lines": lines("enough", "enough")}]}))
    assert QC.raised_rows(tmp_path)["raise"] == [{"aws_model_id": "m-short", "endpoint": "bedrock-runtime"}]


def test_a_real_check_with_one_quota_missing_and_one_short_raises_the_row(tmp_path: Path, capsys) -> None:
    """Round trip from check() itself: the target is quota_not_found, and --raised-rows still lists it."""
    _prefs(tmp_path, "us-east-1")
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(TERRA))
    (tmp_path / "openai-usage-profile.json").write_text(json.dumps(PEAK[0]))
    quotas = tmp_path / "quotas.json"
    # Only the requests-per-minute quota exists, and it is below demand; no tokens-per-minute quota matches.
    quotas.write_text(json.dumps({"Quotas": [_quota(f"{PREFIX['geo']} requests per minute for GPT-5.6 Terra", 1)]}))
    out = tmp_path / "quota-check.json"
    assert QC.main([str(tmp_path), "--quotas", str(quotas), "--out", str(out)]) == 0
    capsys.readouterr()
    written = json.loads(out.read_text())
    statuses = {line["status"] for line in written["targets"][0]["lines"]}
    assert written["targets"][0]["status"] == "quota_not_found" and "increase_needed" in statuses
    assert QC.raised_rows(tmp_path)["raise"] == [{"aws_model_id": written["targets"][0]["aws_model_id"], "endpoint": "bedrock-runtime"}]


def test_a_burndown_unknown_target_is_not_raised_on_its_disagreeing_token_lines(tmp_path: Path, capsys) -> None:
    """Round trip from check() itself: an unpublished rate's two token lines disagree (one is increase_needed), the
    target status is burndown_unknown, and --raised-rows must not list it on that line."""
    _prefs(tmp_path, "us-east-1")
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(UNKNOWN_RATE))
    (tmp_path / "openai-usage-profile.json").write_text(json.dumps(PEAK[0]))
    quotas = tmp_path / "quotas.json"
    quotas.write_text(json.dumps({"Quotas": _runtime("geo", "Anthropic Claude Sonnet 5.5", 300_000, 90)}))
    out = tmp_path / "quota-check.json"
    assert QC.main([str(tmp_path), "--quotas", str(quotas), "--out", str(out)]) == 0
    capsys.readouterr()
    written = json.loads(out.read_text())
    assert written["targets"][0]["status"] == "burndown_unknown"
    assert {line["status"] for line in written["targets"][0]["lines"]} == {"enough", "increase_needed"}
    assert QC.raised_rows(tmp_path) == {"ok": True, "raise": [], "reason": "no_increase_needed", "design_region": "us-east-1"}


def test_a_missing_or_unreadable_result_raises_nothing(tmp_path: Path) -> None:
    assert QC.raised_rows(tmp_path) == {"ok": True, "raise": [], "reason": "no_quota_check"}
    (tmp_path / "quota-check.json").write_text("{not json")
    assert QC.raised_rows(tmp_path)["reason"] == "quota_check_unreadable"
    (tmp_path / "quota-check.json").write_text(json.dumps({"check": "latency", "targets": []}))
    assert QC.raised_rows(tmp_path)["reason"] == "quota_check_unreadable"


def test_a_real_check_result_round_trips_into_the_raise_list(tmp_path: Path, capsys) -> None:
    """The route end to end: the check's own output file, read back by --raised-rows for the same run."""
    _prefs(tmp_path, "us-east-1")
    (tmp_path / "aws-design-ai.json").write_text(json.dumps(TERRA))
    (tmp_path / "openai-usage-profile.json").write_text(json.dumps(PEAK[0]))
    quotas = tmp_path / "quotas.json"
    quotas.write_text(json.dumps({"Quotas": _runtime("geo", "GPT-5.6 Terra", 449_999)}))
    assert QC.main([str(tmp_path), "--quotas", str(quotas), "--out", str(tmp_path / "quota-check.json")]) == 0
    capsys.readouterr()
    written = json.loads((tmp_path / "quota-check.json").read_text())
    assert written["status"] == "increase_needed"
    assert QC.main([str(tmp_path), "--raised-rows"]) == 0
    raised = json.loads(capsys.readouterr().out)["raise"]
    assert raised == [{"aws_model_id": written["targets"][0]["aws_model_id"], "endpoint": "bedrock-runtime"}]
