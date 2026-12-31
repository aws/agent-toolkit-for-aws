"""Contract: usage-API discovery keeps peaks, cache/tier splits, and OpenRouter latency.

The gcp-to-aws and azure-to-aws discover sub-files run the vendored capture
scripts (`references/vendored/usage/<provider>_capture.py`), which are the
implementation. These checks pin the requests and the fields those scripts
write into the usage profiles, by running each host's copy against fake HTTP
(see `usage_capture_fakes.py`), plus the adapter text that still names them and
the llm-to-bedrock consumer that reads them.
"""
from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_capture_fakes as fakes  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent


def _pair(skill: str, name: str) -> list[Path]:
    return [
        PLUGIN_ROOT / "skills" / provider / "references" / "phases" / skill / name
        for provider in ("gcp-to-aws", "azure-to-aws")
    ]


OPENAI = _pair("discover", "discover-openai-api.md")
ANTHROPIC = _pair("discover", "discover-anthropic-api.md")
OPENROUTER = _pair("discover", "discover-openrouter-api.md")
SKILL = PLUGIN_ROOT / "skills" / "llm-to-bedrock" / "references" / "usage-profile.md"  # llm-to-bedrock Step 1.5, moved out of SKILL.md
DAY_A, DAY_B = 1791590400, 1792454400  # 2026-10-10 and 2026-10-20, UTC midnight


def _iso(epoch: int) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _capture_dir(tmp_path: Path, files: dict, **manifest) -> Path:
    """A capture directory the summarize step accepts: these files, all recorded ok, and a complete manifest."""
    d = tmp_path / "cap"
    d.mkdir()
    for name, data in files.items():
        (d / name).write_text(json.dumps(data))
    (d / "manifest.json").write_text(json.dumps({"captured_at": "2026-11-01T00:00:00Z", "window_days": 30, "result": "complete",
                                                 "captures": [{"endpoint": "x", "file": n, "status": "ok", "note": None} for n in files],
                                                 **manifest}))
    return d


def test_openai_profiles_keep_cache_tier_and_peak() -> None:
    for path in OPENAI:
        text = path.read_text(encoding="utf-8")
        for needle in (
            "group_by=model&group_by=batch&group_by=service_tier",
            "bucket_width=1h",
            "limit=168",
            "bucket_width=1m",
            "limit=1440",
            "input_cached_tokens",
            "input_cache_write_tokens",
            "are already inside `input_tokens`",
        ):
            assert needle in text, f"{path.name} missing {needle}"


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_openai_capture_and_profile_keep_cache_tier_and_peak(monkeypatch, tmp_path, skill) -> None:
    code, api, _, _, out = fakes.capture(monkeypatch, tmp_path, skill, "openai")
    completions = {dict(r["query"])["bucket_width"]: r["query"] for r in api.requests if r["path"] == fakes.OPENAI_COMPLETIONS}
    assert code == 0 and set(completions) == {"1d", "1h", "1m"}
    for width, limit in (("1d", "31"), ("1h", "168"), ("1m", "1440")):
        assert [v for k, v in completions[width] if k == "group_by"] == ["model", "batch", "service_tier"]
        assert ("limit", limit) in completions[width]
    hourly = json.loads((out / "usage-completions-hourly.json").read_text())
    profile = fakes.summarize(tmp_path, skill, "openai", out)
    row = next(r for r in profile["usage_by_model"] if r["endpoint_type"] == "completions")
    for field in ("input_cached_tokens", "input_cache_write_tokens", "batch", "service_tier"):
        assert field in row, field
    assert row["peak"]["peak_input_tokens_per_minute"] is not None and row["peak"]["peak_source"] in ("hour", "minute")
    daily = [r for b in json.loads((out / "usage-completions.json").read_text()) for r in b["results"]
             if (r["model"], bool(r["batch"]), r["service_tier"] or "default") == (row["model"], row["batch"], row["service_tier"])]
    # input_tokens already includes cached and cache-write tokens: the profile sums the API's input_tokens, nothing on top.
    assert row["input_tokens"] == sum(r["input_tokens"] for r in daily)
    assert hourly, "the hourly row was not captured"


def test_anthropic_profiles_keep_tier_context_cache_split_and_peak() -> None:
    for path in ANTHROPIC:
        text = path.read_text(encoding="utf-8")
        for needle in (
            "group_by[]=model&group_by[]=service_tier&group_by[]=context_window&group_by[]=inference_geo",
            "cache_creation_5m_tokens",
            "cache_creation_1h_tokens",
            "web_search_requests",
            "bucket_width=1h",
            "limit=168",
        ):
            assert needle in text, f"{path.name} missing {needle}"
        assert "group_by[]=model&group_by[]=service_tier" in text


def _anthropic_row(context="0-200k", uncached=0, read=0, c5=0, c1=0, out=0):
    return {"model": "claude-sonnet-5", "service_tier": "standard", "context_window": context, "inference_geo": "us", "speed": "standard",
            "workspace_id": "wrkspc_app", "uncached_input_tokens": uncached, "cache_read_input_tokens": read, "output_tokens": out,
            "cache_creation": {"ephemeral_5m_input_tokens": c5, "ephemeral_1h_input_tokens": c1}, "server_tool_use": {"web_search_requests": 2}}


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_anthropic_profile_does_not_collapse_rows_and_keeps_the_cache_split(tmp_path, skill) -> None:
    daily = [{"starting_at": _iso(DAY_A), "ending_at": _iso(DAY_A + 86400),
              "results": [_anthropic_row("0-200k", uncached=100, read=50, c5=30, c1=20, out=10), _anthropic_row("200k-1M", uncached=7, out=1)]}]
    d = _capture_dir(tmp_path, {"usage-messages.json": daily}, workspace_filter=["wrkspc_app"])
    rows = {r["context_window"]: r for r in fakes.summarize(tmp_path, skill, "anthropic", d)["usage_by_model"]}
    assert set(rows) == {"0-200k", "200k-1M"}, "rows with a different context window were collapsed"
    small = rows["0-200k"]
    assert (small["input_tokens"], small["cache_read_tokens"], small["cache_creation_5m_tokens"], small["cache_creation_1h_tokens"],
            small["cache_creation_tokens"], small["web_search_requests"]) == (100, 50, 30, 20, 50, 2)


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_openai_minute_sample_cannot_lower_a_different_days_hourly_peak(tmp_path, skill) -> None:
    # A model whose busiest hour is 6,000 tokens on a day the minute file did not sample stays at 100 tokens/minute
    # when that minute file only saw 1 token for the key.
    def row(tokens, requests=1):
        return {"model": "gpt-4o", "batch": False, "service_tier": "default", "input_tokens": tokens, "output_tokens": 0, "num_model_requests": requests}
    d = _capture_dir(tmp_path, {
        "usage-completions.json": [{"start_time": DAY_A, "results": [row(6000)]}, {"start_time": DAY_B, "results": [row(60)]}],
        "usage-completions-hourly.json": [{"start_time": DAY_A + 3600, "results": [row(6000)]}, {"start_time": DAY_B + 3600, "results": [row(60)]}],
        "usage-completions-minute.json": [{"start_time": DAY_B + 3600, "results": [row(1, requests=0)]}],
    }, project_filter=["proj_app"])
    peak = fakes.summarize(tmp_path, skill, "openai", d)["usage_by_model"][0]["peak"]
    assert peak["peak_input_tokens_per_minute"] == 100 and peak["peak_source"] == "hour" and peak["peak_window"] == "full_window"


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_anthropic_quota_peak_includes_cache_writes_not_reads(tmp_path, skill) -> None:
    # A bucket with 1,000 uncached input tokens, 250,000 cache-write tokens, and 1,000 output tokens is 251,000 input-side
    # tokens before output burndown, not 1,000; cache reads stay out of the peak, and input_tokens stays uncached input.
    hot = _anthropic_row(uncached=1000, read=90000, c5=200000, c1=50000, out=1000)
    d = _capture_dir(tmp_path, {
        "usage-messages.json": [{"starting_at": _iso(DAY_A), "ending_at": _iso(DAY_A + 86400), "results": [hot]}],
        "usage-messages-hourly.json": [{"starting_at": _iso(DAY_A + 3600), "ending_at": _iso(DAY_A + 7200), "results": [hot]}],
    }, workspace_filter=["wrkspc_app"])
    row = fakes.summarize(tmp_path, skill, "anthropic", d)["usage_by_model"][0]
    assert row["peak"]["peak_input_tokens_per_minute"] == round(251000 / 60, 2) and row["peak"]["peak_source"] == "hour"
    assert row["input_tokens"] == 1000 and row["cache_read_tokens"] == 90000 and row["cache_creation_tokens"] == 250000


def test_openrouter_analytics_adds_volume_latency_and_hourly_peak() -> None:
    for path in OPENROUTER:
        text = path.read_text(encoding="utf-8")
        for needle in (
            "tokens_prompt",
            "cached_tokens",
            "byok_fees",
            "byok_request_count",
            "p95_latency",
            "p95_throughput",
            "usage_web",
            "guardrail_invoked_count",
            "granularity `hour`",
            "A truncated reply is retried once with `limit` 5000",
            "byok_usage",
            "openrouter_usage",
            "plus one read-only POST",
            "Never split a mixed model's tokens",
        ):
            assert needle in text, f"{path.name} missing {needle}"


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_openrouter_capture_sends_hourly_granularity_and_retries_a_truncated_reply(monkeypatch, tmp_path, skill) -> None:
    code, api, manifest, _, out = fakes.capture(monkeypatch, tmp_path, skill, "openrouter")
    posts = [r for r in api.requests if r["method"] == "POST"]
    assert code == 0 and posts and all(r["path"] == "/analytics/query" for r in posts)
    assert {r["body"].get("granularity") for r in posts} == {None, "hour"}
    truncated = [r for r in posts if r["body"]["limit"] == 5000]
    assert truncated, "a truncated reply was not retried with limit 5000"
    note = {c["file"]: c["note"] for c in manifest["captures"]}["analytics-hourly.json"]
    assert note and "truncated" in note
    row = next(r for r in fakes.summarize(tmp_path, skill, "openrouter", out)["usage_by_model"] if r.get("p95_latency_ms") is not None)
    for field in ("cached_tokens", "byok_fees_usd", "byok_request_count", "analytics_request_count", "p95_throughput_tokens_per_sec",
                  "web_search_cost_usd", "guardrail_invoked_count"):
        assert field in row, field


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_optional_analytics_failure_is_a_terminal_omission(monkeypatch, tmp_path, skill) -> None:
    # A failed analytics-volume.json or analytics-hourly.json does not block Step 3, classification, or key deletion.
    fx = fakes.answers("openrouter")

    def answer(path, pairs, body):
        if body is not None and (body.get("granularity") or "p95_latency" in body["metrics"]):
            return 500
        return fx(path, pairs, body)
    module = fakes.load(skill, "openrouter")
    api = fakes.FakeAPI(module.BASE_URL, answer)
    monkeypatch.setattr(module, "opener", api)
    monkeypatch.setattr(module, "sleep", lambda s: None)
    key, out = fakes.key_file(tmp_path, "openrouter"), tmp_path / "cap"
    assert module.main(["capture", "--key-file", str(key), "--out-dir", str(out)]) == 0 and not key.exists()
    manifest = json.loads((out / "manifest.json").read_text())
    status = {c["file"]: c["status"] for c in manifest["captures"]}
    assert manifest["result"] == "complete" and status["analytics-volume.json"] == status["analytics-hourly.json"] == "failed"
    assert status["analytics.json"] == "ok"
    profile = fakes.summarize(tmp_path, skill, "openrouter", out)
    assert profile["metadata"]["cost_provenance"] != "unknown", "a failed optional row made classification unknown"
    assert any("analytics-hourly.json failed" in w for w in profile["metadata"]["capture_warnings"])


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_openrouter_analytics_rows_are_addressed_by_file(monkeypatch, tmp_path, skill) -> None:
    code, _, manifest, _, _ = fakes.capture(monkeypatch, tmp_path, skill, "openrouter")
    files = [c["file"] for c in manifest["captures"] if c["endpoint"] == "/analytics/query"]
    assert code == 0 and files == ["analytics.json", "analytics-volume.json", "analytics-hourly.json"]
    for path in OPENROUTER:
        text = path.read_text(encoding="utf-8")
        assert "`analytics.json`" in text and "analytics-volume.json" in text


def test_skill_adds_byok_fee_when_the_field_is_present() -> None:
    text = SKILL.read_text(encoding="utf-8")
    step = text[text.index("## Step 1.5") :]
    assert "byok_fees_usd" in step
    assert "byok_request_count" in step
