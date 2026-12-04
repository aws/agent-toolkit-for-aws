"""Offline fake-HTTP tests for the one usage-capture implementation every skill runs.

The capture mechanics for OpenAI, Anthropic and OpenRouter live once in `skills/shared/usage/<provider>_capture.py`.
gcp-to-aws and azure-to-aws run their vendored copy (`references/vendored/usage/<provider>_capture.py`) directly.
bedrock-migration-assessment runs `scripts/<provider>-usage.py`, a wrapper that loads its own vendored copy as
`.capture` and adds the neutral-profile merge. These tests drive all nine entry points against the same fake HTTP
(`usage_capture_fakes.py`, answering from `fixtures/bma-<provider>-usage/capture/`) and check:

- the key file is gone after every capture and every failed probe;
- each host adapter deletes the key file on every skip and decline;
- the allowlist refuses other endpoints, forbidden groupings, more than 5 Anthropic `group_by[]` and OpenRouter
  `dimensions` before any request is sent, and a full capture sends only allowlisted requests;
- the hosts carry no neutral validator and no `merge`;
- the three skills' copies send the same requests and write the same manifest and profile.

Modules are loaded with `sys.dont_write_bytecode = True`, so no `__pycache__` lands under `references/vendored/`.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import urllib.error
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import usage_capture_fakes as fakes  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = PLUGIN_ROOT / "skills"
ASSESSMENT = "bedrock-migration-assessment"
SKILLS = (*fakes.HOSTS, ASSESSMENT)
PROVIDERS = ("openai", "anthropic", "openrouter")
CASES = [(skill, provider) for skill in SKILLS for provider in PROVIDERS]
HOST_CASES = [(skill, provider) for skill in fakes.HOSTS for provider in PROVIDERS]
FROZEN_NOW = 1793491200  # 2026-11-01T00:00:00Z
FROZEN_ISO = "2026-11-01T00:00:00Z"


def _load_assessment(provider: str):
    path = SKILLS_DIR / ASSESSMENT / "scripts" / f"{provider}-usage.py"
    name = f"shared_capture_test_bma_{provider}_usage"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def entry(skill: str, provider: str):
    """(CLI module, module whose `opener`/`sleep`/`get`/`call` the CLI uses) for one skill's capture entry point."""
    if skill == ASSESSMENT:
        module = _load_assessment(provider)
        return module, module.capture
    module = fakes.load(skill, provider)
    return module, module


def _fake(monkeypatch, skill, provider, overrides=None):
    cli, target = entry(skill, provider)
    api = fakes.FakeAPI(target.BASE_URL, fakes.answers(provider, overrides))
    monkeypatch.setattr(target, "opener", api)
    monkeypatch.setattr(target, "sleep", lambda s: None)
    return cli, target, api


def run_capture(monkeypatch, tmp_path, skill, provider, overrides=None):
    cli, _, api = _fake(monkeypatch, skill, provider, overrides)
    key, out = fakes.key_file(tmp_path, provider), tmp_path / "cap"
    code = cli.main(["capture", "--key-file", str(key), "--out-dir", str(out)] + fakes.SCOPE[provider])
    manifest = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").is_file() else None
    return code, api, manifest, key, out


def run_probe(monkeypatch, tmp_path, skill, provider, overrides=None):
    cli, _, api = _fake(monkeypatch, skill, provider, overrides)
    key = fakes.key_file(tmp_path, provider)
    return cli.main(["probe", "--key-file", str(key)]), api, key


# Overrides that drive each outcome, in the shape `usage_capture_fakes.answers` takes.
SKIPPED_ROWS = {
    "openai": {(fakes.OPENAI_COMPLETIONS, "1h"): fakes.EMPTY},  # no busiest day, so the minute row is skipped
    "anthropic": {(fakes.ANTHROPIC_USAGE, "1h"): fakes.EMPTY},
    "openrouter": {"/key": 500},  # /key is optional and is skipped on failure
}
MID_RUN_401 = {
    "openai": {(fakes.OPENAI_COMPLETIONS, "1d"): 401},
    "anthropic": {(fakes.ANTHROPIC_USAGE, "1d"): 401},
    "openrouter": {"/activity": 401},
}
ALL_USAGE_FAILED = {
    "openai": {(path, "1d"): 500 for path in (fakes.OPENAI_COMPLETIONS, "/v1/organization/usage/embeddings", "/v1/organization/usage/images",
                                              "/v1/organization/usage/audio_speeches", "/v1/organization/usage/audio_transcriptions")},
    "anthropic": {(fakes.ANTHROPIC_USAGE, "1d"): 500},
    "openrouter": {"/activity": 500},
}
PROBE_PATH = {"openai": (fakes.OPENAI_COSTS, "1d"), "anthropic": (fakes.ANTHROPIC_COST, "1d"), "openrouter": "/credits"}
DOWN = urllib.error.URLError("network unreachable")


def _everywhere(provider: str, reply) -> dict:
    """Overrides that answer every request the capture or probe can send with `reply`."""
    if provider == "openrouter":
        return {p: reply for p in ("/credits", "/workspaces", "/activity", "/key", "/analytics/meta", "/analytics/query")}
    if provider == "openai":
        return {(p, w): reply for p in (fakes.OPENAI_COSTS, fakes.OPENAI_COMPLETIONS, "/v1/organization/usage/embeddings", "/v1/organization/usage/images",
                                        "/v1/organization/usage/audio_speeches", "/v1/organization/usage/audio_transcriptions") for w in ("1d", "1h", "1m")}
    return {(p, w): reply for p in (fakes.ANTHROPIC_COST, fakes.ANTHROPIC_USAGE) for w in ("1d", "1h", "1m")}


# Key file gone ------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("skill,provider", CASES)
def test_complete_capture_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    code, api, manifest, key, _ = run_capture(monkeypatch, tmp_path, skill, provider)
    assert code == 0 and manifest["result"] == "complete"
    assert api.requests and not key.exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_capture_with_skipped_rows_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    code, _, manifest, key, _ = run_capture(monkeypatch, tmp_path, skill, provider, SKIPPED_ROWS[provider])
    assert code == 0 and manifest["result"] == "complete"
    assert any(c["status"] == "skipped" for c in manifest["captures"])
    assert not key.exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_probe_key_rejected_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    code, _, key = run_probe(monkeypatch, tmp_path, skill, provider, {PROBE_PATH[provider]: 401})
    assert code == 2 and not key.exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_probe_forbidden_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    """403 is KEY_REJECTED for Anthropic and OpenRouter; OpenAI raises it as an HTTP error, and the key still goes."""
    overrides = {PROBE_PATH[provider]: 403}
    if provider == "openai":
        with pytest.raises(RuntimeError, match="HTTP 403"):
            run_probe(monkeypatch, tmp_path, skill, provider, overrides)
        assert not (tmp_path / fakes.KEYS[provider][0]).exists()
        return
    code, _, key = run_probe(monkeypatch, tmp_path, skill, provider, overrides)
    assert code == 2 and not key.exists()


@pytest.mark.parametrize("skill", SKILLS)
def test_anthropic_org_not_supported_deletes_the_key(monkeypatch, tmp_path, skill) -> None:
    code, _, key = run_probe(monkeypatch, tmp_path, skill, "anthropic", {PROBE_PATH["anthropic"]: 404})
    assert code == 8 and not key.exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_401_mid_run_exits_3_and_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    code, _, manifest, key, _ = run_capture(monkeypatch, tmp_path, skill, provider, MID_RUN_401[provider])
    assert code == 3 and manifest["result"] == "key_invalid_mid_run"
    assert not key.exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_all_usage_failed_exits_4_and_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    code, _, manifest, key, _ = run_capture(monkeypatch, tmp_path, skill, provider, ALL_USAGE_FAILED[provider])
    assert code == 4 and manifest["result"] == "all_usage_failed"
    assert not key.exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_urlerror_on_probe_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    with pytest.raises(urllib.error.URLError):
        run_probe(monkeypatch, tmp_path, skill, provider, _everywhere(provider, DOWN))
    assert not (tmp_path / fakes.KEYS[provider][0]).exists()


@pytest.mark.parametrize("skill,provider", CASES)
def test_urlerror_on_capture_deletes_the_key(monkeypatch, tmp_path, skill, provider) -> None:
    with pytest.raises(urllib.error.URLError):
        run_capture(monkeypatch, tmp_path, skill, provider, _everywhere(provider, DOWN))
    assert not (tmp_path / fakes.KEYS[provider][0]).exists()


# Skip and decline in the host adapters ------------------------------------------------------------------------------


def _section(text: str, heading: str) -> str:
    start = text.index(f"\n## {heading}")
    end = text.find("\n## ", start + 1)
    return text[start:end if end != -1 else None]


@pytest.mark.parametrize("skill,provider", HOST_CASES)
def test_every_skip_and_decline_removes_the_key_file(skill, provider) -> None:
    text = (SKILLS_DIR / skill / "references" / "phases" / "discover" / f"discover-{provider}-api.md").read_text()
    rm = f'rm -f "$MIGRATION_DIR/{fakes.KEYS[provider][0]}"'
    decline = [line for line in _section(text, "Step 0").splitlines() if line.startswith("- **[B]**")]
    skip = [line for line in _section(text, "Step 1:").splitlines() if "**[C] Skip" in line]
    row = [line for line in _section(text, "Error Handling").splitlines() if line.startswith("|") and "skips or declines" in line]
    for found in (decline, skip, row):
        assert len(found) == 1 and rm in found[0], (skill, provider, found)


# Allowlist ----------------------------------------------------------------------------------------------------------


KEY = "test-key"
REFUSED = {
    "openai": [
        lambda m: m.get(KEY, "/v1/organization/users", {}),
        lambda m: m.get(KEY, fakes.OPENAI_COSTS, {"group_by": ["user_id"]}),
        lambda m: m.get(KEY, fakes.OPENAI_COMPLETIONS, {"group_by": ["model", "api_key_id"]}),
    ],
    "anthropic": [
        lambda m: m.get(KEY, "/v1/organizations/api_keys", {}),
        lambda m: m.get(KEY, fakes.ANTHROPIC_USAGE, {"group_by": ["api_key_id"]}),
        lambda m: m.get(KEY, fakes.ANTHROPIC_USAGE, {"group_by": ["account_id"]}),
        lambda m: m.get(KEY, fakes.ANTHROPIC_COST, {"group_by": ["service_account_id"]}),
        lambda m: m.get(KEY, fakes.ANTHROPIC_USAGE, {"group_by": ["model", "service_tier", "context_window", "inference_geo", "workspace_id", "speed"]}),
    ],
    "openrouter": [
        lambda m: m.call(KEY, "/keys"),
        lambda m: m.call(KEY, "/analytics/query"),  # POST-only path sent as GET
        lambda m: m.call(KEY, "/credits", body={"metrics": ["request_count"]}),  # GET-only path sent as POST
        lambda m: m.call(KEY, "/activity", {"api_key_hash": "x"}),
        lambda m: m.call(KEY, "/activity", {"user_id": "x"}),
        lambda m: m.call(KEY, "/activity", {"group_by": "model"}),
        lambda m: m.call(KEY, "/analytics/query", body={"metrics": ["request_count"], "dimensions": ["model"]}),
    ],
}
REFUSAL_CASES = [(skill, provider, i) for skill in SKILLS for provider in PROVIDERS for i in range(len(REFUSED[provider]))]


@pytest.mark.parametrize("skill,provider,case", REFUSAL_CASES)
def test_allowlist_refuses_before_any_request(monkeypatch, skill, provider, case) -> None:
    _, target, api = _fake(monkeypatch, skill, provider)
    with pytest.raises(ValueError):
        REFUSED[provider][case](target)
    assert api.requests == []


@pytest.mark.parametrize("skill,provider", CASES)
def test_a_full_capture_sends_only_allowlisted_requests(monkeypatch, tmp_path, skill, provider) -> None:
    code, api, _, _, _ = run_capture(monkeypatch, tmp_path, skill, provider)
    _, target = entry(skill, provider)
    assert code == 0 and api.requests
    for request in api.requests:
        if provider == "openrouter":
            post = request["path"] in target.POST_PATHS
            assert request["path"] in target.GET_PATHS | target.POST_PATHS, request
            assert request["method"] == ("POST" if post else "GET"), request
            assert post == (request["body"] is not None) and not (request["body"] or {}).get("dimensions"), request
            assert not target.FORBIDDEN_PARAMS & {k for k, _ in request["query"]}, request
        else:
            assert request["path"] in target.ALLOWED_PATHS and request["method"] == "GET", request
        if provider == "anthropic":
            assert sum(1 for k, _ in request["query"] if k == "group_by[]") <= 5, request


# No neutral validator in the hosts ----------------------------------------------------------------------------------


@pytest.mark.parametrize("skill", fakes.HOSTS)
def test_hosts_vendor_no_neutral_validator_or_schema(skill) -> None:
    vendored = SKILLS_DIR / skill / "references" / "vendored"
    assert not list(vendored.rglob("validate-ai-profile.py"))
    assert not list(vendored.rglob("ai-workload-profile.schema.json"))


def test_no_capture_module_loads_a_sibling_or_the_validator() -> None:
    copies = [SKILLS_DIR / "shared" / "usage" / f"{p}_capture.py" for p in PROVIDERS]
    copies += [SKILLS_DIR / s / "references" / "vendored" / "usage" / f"{p}_capture.py" for s in SKILLS for p in PROVIDERS]
    for path in copies:
        text = path.read_text()
        assert "validate-ai-profile" not in text and "_sibling" not in text, path


@pytest.mark.parametrize("skill,provider", HOST_CASES)
def test_host_capture_cli_rejects_merge(skill, provider, capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        fakes.load(skill, provider).main(["merge", "--usage", "x", "--profile", "y"])
    assert exit_info.value.code == 2
    assert "invalid choice: 'merge'" in capsys.readouterr().err


# Same output everywhere ---------------------------------------------------------------------------------------------


def _outputs(monkeypatch, tmp_path, skill, provider) -> dict:
    tmp_path.mkdir()
    monkeypatch.setattr(time, "time", lambda: FROZEN_NOW)
    code, api, manifest, _, out = run_capture(monkeypatch, tmp_path, skill, provider)
    assert code == 0
    manifest["captured_at"] = FROZEN_ISO
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    cli, _ = entry(skill, provider)
    profiles = {}
    for label, capture_dir in (("capture", out), ("fixture", fakes.FIXTURES / f"bma-{provider}-usage" / "capture")):
        target = tmp_path / f"{label}-profile.json"
        assert cli.main(["summarize", "--capture-dir", str(capture_dir), "--out", str(target)]) == 0
        profiles[label] = json.loads(target.read_text())
    files = {p.name: json.loads(p.read_text()) for p in sorted(out.glob("*.json")) if p.name != "manifest.json"}
    return {"requests": api.requests, "manifest": manifest, "files": files, "profiles": profiles}


@pytest.mark.parametrize("provider", PROVIDERS)
def test_every_skill_copy_produces_identical_output(monkeypatch, tmp_path, provider) -> None:
    results = {skill: _outputs(monkeypatch, tmp_path / skill, skill, provider) for skill in SKILLS}
    reference = results[ASSESSMENT]
    for skill in fakes.HOSTS:
        for part in ("requests", "manifest", "files", "profiles"):
            assert results[skill][part] == reference[part], (skill, provider, part)


@pytest.mark.parametrize("provider", PROVIDERS)
def test_vendored_copies_are_byte_identical_to_the_shared_source(provider) -> None:
    source = (SKILLS_DIR / "shared" / "usage" / f"{provider}_capture.py").read_bytes()
    for skill in SKILLS:
        assert (SKILLS_DIR / skill / "references" / "vendored" / "usage" / f"{provider}_capture.py").read_bytes() == source, skill
