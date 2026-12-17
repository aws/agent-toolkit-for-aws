"""Offline fake HTTP for the usage capture modules that gcp-to-aws and azure-to-aws vendor.

The hosts run `references/vendored/usage/<provider>_capture.py` (canonical source `skills/shared/usage/`). These helpers
load a host's vendored copy without writing bytecode under `references/vendored/`, answer its requests from the
`fixtures/bma-<provider>-usage/capture/` files, and record every request it sends. Tests that used to pin capture
mechanics in the host phase files assert on that behavior instead.
"""
from __future__ import annotations

import importlib.util
import io
import json
import sys
import urllib.error
import urllib.parse
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
HOSTS = ("gcp-to-aws", "azure-to-aws")
FIXTURES = PLUGIN_ROOT / "fixtures"
KEYS = {
    "openai": (".openai-admin-env", "OPENAI_ADMIN_KEY", "sk-admin-TESTKEY0123456789"),
    "anthropic": (".anthropic-admin-env", "ANTHROPIC_ADMIN_KEY", "sk-ant-admin01-TESTKEY0123456789"),
    "openrouter": (".openrouter-key-env", "OPENROUTER_PROVISIONING_KEY", "fake-openrouter-management-key"),
}
SCOPE = {"openai": ["--project", "proj_app"], "anthropic": ["--workspace", "wrkspc_app"], "openrouter": []}
EMPTY = {"data": [], "has_more": False, "next_page": None}
OPENAI_COSTS, OPENAI_COMPLETIONS = "/v1/organization/costs", "/v1/organization/usage/completions"
ANTHROPIC_COST, ANTHROPIC_USAGE = "/v1/organizations/cost_report", "/v1/organizations/usage_report/messages"


def load(skill: str, provider: str):
    """A host skill's vendored capture module, loaded without leaving __pycache__ in references/vendored/."""
    path = PLUGIN_ROOT / "skills" / skill / "references" / "vendored" / "usage" / f"{provider}_capture.py"
    name = f"host_{skill.replace('-', '_')}_{provider}_capture"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    previous, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        sys.modules[name] = module
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    return module


def fixture(provider: str) -> dict:
    return {p.name: json.loads(p.read_text()) for p in (FIXTURES / f"bma-{provider}-usage" / "capture").glob("*.json")}


class FakeAPI:
    """Stands in for urlopen. `answer(path, pairs, body)` returns a JSON body, an HTTP status int, or an exception."""

    def __init__(self, base_url: str, answer):
        self.base_url, self.answer, self.requests = base_url, answer, []

    def __call__(self, request, timeout=None):
        path, _, query = request.full_url.removeprefix(self.base_url).partition("?")
        pairs = urllib.parse.parse_qsl(query)
        body = json.loads(request.data) if request.data else None
        self.requests.append({"method": request.get_method(), "path": path, "query": pairs, "body": body})
        result = self.answer(path, pairs, body)
        if isinstance(result, Exception):
            raise result
        if isinstance(result, int):
            raise urllib.error.HTTPError(request.full_url, result, "err", {}, io.BytesIO(b'{"error": {"message": "rejected"}}'))
        return io.BytesIO(json.dumps(result).encode())


def answers(provider: str, overrides: dict | None = None):
    """Fixture-backed replies. Override keys: OpenAI and Anthropic (path, bucket_width); OpenRouter path."""
    fx, overrides = fixture(provider), overrides or {}
    if provider == "openai":
        table = {(OPENAI_COSTS, "1d"): fx["costs.json"], (OPENAI_COMPLETIONS, "1d"): fx["usage-completions.json"],
                 (OPENAI_COMPLETIONS, "1h"): fx["usage-completions-hourly.json"], (OPENAI_COMPLETIONS, "1m"): fx["usage-completions-minute.json"],
                 ("/v1/organization/usage/embeddings", "1d"): fx["usage-embeddings.json"],
                 ("/v1/organization/usage/images", "1d"): fx["usage-images.json"],
                 ("/v1/organization/usage/audio_speeches", "1d"): fx["usage-audio-speeches.json"]}

        def answer(path, pairs, body):
            key = (path, dict(pairs).get("bucket_width"))
            if key in overrides:
                return overrides[key]
            return {"data": table.get(key, []), "has_more": False, "next_page": None}
        return answer
    if provider == "anthropic":
        table = {(ANTHROPIC_COST, "1d"): fx["cost-report.json"], (ANTHROPIC_USAGE, "1d"): fx["usage-messages.json"],
                 (ANTHROPIC_USAGE, "1h"): fx["usage-messages-hourly.json"], (ANTHROPIC_USAGE, "1m"): fx["usage-messages-minute.json"]}

        def answer(path, pairs, body):
            if sum(1 for k, _ in pairs if k == "group_by[]") > 5:
                return 400  # the live API's limit
            key = (path, dict(pairs).get("bucket_width"))
            if key in overrides:
                return overrides[key]
            if ("speeds[]", "fast") in pairs:
                return EMPTY
            return {"data": table.get(key, []), "has_more": False, "next_page": None}
        return answer
    table = {"/credits": fx["credits.json"], "/activity": fx["activity.json"], "/analytics/meta": fx["analytics-meta.json"],
             "/key": fx["key.json"], "/workspaces": {"data": [{"id": "ws-1", "name": "Production", "slug": "prod"}]}}
    replies = {(name, q["model_permaslug"]): q["response"] for name in ("analytics.json", "analytics-volume.json", "analytics-hourly.json")
               for q in fx[name]["data"]}

    def answer(path, pairs, body):
        if path in overrides:
            return overrides[path]
        if body is None:
            return table.get(path, {"data": []})
        name = "analytics-hourly.json" if body.get("granularity") else \
            "analytics.json" if set(body["metrics"]) <= {"byok_usage", "openrouter_usage"} else "analytics-volume.json"
        slug = next(f["value"] for f in body["filters"] if f["field"] == "model")
        return replies.get((name, slug), {"data": {"data": [], "metadata": {"truncated": False}}})
    return answer


def key_file(tmp_path: Path, provider: str) -> Path:
    name, var, key = KEYS[provider]
    path = tmp_path / name
    path.write_text(f"{var}={key}\n")
    return path


def capture(monkeypatch, tmp_path: Path, skill: str, provider: str, overrides: dict | None = None, scope: list[str] | None = None):
    """Run `capture` on a host's vendored module. Returns (exit code, FakeAPI, manifest or None, key file, capture dir)."""
    module = load(skill, provider)
    api = FakeAPI(module.BASE_URL, answers(provider, overrides))
    monkeypatch.setattr(module, "opener", api)
    monkeypatch.setattr(module, "sleep", lambda s: None)
    key, out = key_file(tmp_path, provider), tmp_path / "cap"
    code = module.main(["capture", "--key-file", str(key), "--out-dir", str(out)] + (SCOPE[provider] if scope is None else scope))
    manifest = json.loads((out / "manifest.json").read_text()) if (out / "manifest.json").is_file() else None
    return code, api, manifest, key, out


def probe(monkeypatch, tmp_path: Path, skill: str, provider: str, overrides: dict | None = None):
    """Run `probe` on a host's vendored module. Returns (exit code, FakeAPI, key file)."""
    module = load(skill, provider)
    api = FakeAPI(module.BASE_URL, answers(provider, overrides))
    monkeypatch.setattr(module, "opener", api)
    monkeypatch.setattr(module, "sleep", lambda s: None)
    key = key_file(tmp_path, provider)
    return module.main(["probe", "--key-file", str(key)]), api, key


def summarize(tmp_path: Path, skill: str, provider: str, capture_dir: Path | None = None) -> dict:
    """Run `summarize` on a host's vendored module (default: the fixture capture) and return the usage profile."""
    out = tmp_path / f"{provider}-usage-profile.json"
    capture_dir = capture_dir or FIXTURES / f"bma-{provider}-usage" / "capture"
    assert load(skill, provider).main(["summarize", "--capture-dir", str(capture_dir), "--out", str(out)]) == 0
    return json.loads(out.read_text())
