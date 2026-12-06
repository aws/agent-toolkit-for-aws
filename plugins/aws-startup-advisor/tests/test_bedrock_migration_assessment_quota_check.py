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
    assert result["status"] == _one(result)["status"] == "quota_not_read" and _one(result)["lines"] == []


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


# --------------------------------------------------------------------------- output-token rates
@pytest.mark.parametrize(("model_id", "rate", "basis"), [
    ("anthropic.claude-opus-4-8", 15, "listed"), ("us.anthropic.claude-opus-5-5", 10, "listed"), ("us.anthropic.claude-sonnet-5", 10, "listed"),
    ("global.anthropic.claude-sonnet-5-20261001-v1:0", 10, "listed"), ("us.anthropic.claude-opus-5", 10, "listed"),
    ("us.anthropic.claude-fable-5-1", 10, "listed"), ("us.anthropic.claude-fable-5-2", 10, "listed"), ("us.anthropic.claude-fable-5", 5, "listed"),
    ("us.anthropic.claude-mythos-5", 2.5, "listed"), ("us.anthropic.claude-mythos-5-2", 2.5, "listed"),
    ("us.anthropic.claude-haiku-4-5-20251001-v1:0", 5, "listed"), ("anthropic.claude-sonnet-4-7", 5, "listed"),
    ("us.openai.gpt-5.6-terra", 10, "listed"), ("us.openai.gpt-6-astra", 10, "listed"),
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


def test_the_skill_routes_to_the_check_and_the_access_skill_hands_off_to_it() -> None:
    checks = SKILL[SKILL.index("## Checks"):]
    assert "`references/checks/quota-check.md`" in checks and "A check never changes `.phase-status.json`" in checks
    access = (PLUGIN_ROOT / "skills/bedrock-model-access-for-startups/SKILL.md").read_text(encoding="utf-8")
    handoff = access[access.index("## Hand off to other skills"):]
    assert "the quota check in `bedrock-migration-assessment`" in handoff and "Quota Manager" not in access
    assert "quota increases (bedrock-migration-assessment)" in access.split("---")[1]
