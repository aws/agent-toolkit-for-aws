"""A schema 1.2 profile records which workload goes through a gateway, so one model called directly and through a gateway keeps both paths (#389)."""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script paths
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from deep_payloads import DEEP_PYTHON  # noqa: E402

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
FIXTURES = PLUGIN_ROOT / "fixtures"
PREFS = json.loads((FIXTURES / "bma-design-anthropic-direct-and-openrouter" / "preferences.json").read_text(encoding="utf-8"))
INTEGRATION = PLUGIN_ROOT / "scripts" / "integration-validation.py"
GOLDEN = FIXTURES / "heroku-ai-combined" / "after-generate"
RUN_ID = "5b0c3d1e-7a2f-4c6b-9e81-2d4f6a8b0c13"


def _module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


GEN = _module("bma_gateway_generate", BMA / "scripts" / "generate-ai.py")
DESIGN = GEN.design_ai
VALIDATOR = DESIGN.validator

DIRECT = "anthropic_api.claude-sonnet-5.anthropic.messages.create.plain"
ROUTED = "anthropic_api.claude-sonnet-5.openai.chat.completions.create.plain.openrouter"


def _source(provider: str, service: str, family: str, *models: str) -> dict:
    return {"provider": provider, "source_service": service, "model_families": [family], "model_evidence": "observed",
            "models": list(models), "model_observations": [
                {"normalized_model": m, "raw_model": m, "model_family": family, "evidence": [{"provenance": "code", "confidence": "high"}]}
                for m in models]}


def _gateway(product: str, provider: str, service: str | None, family: str, *models: str) -> dict:
    upstream = {"provider": provider, "model_families": [{"family": family, "model_evidence": "observed", "models": list(models)}]}
    if service:
        upstream["source_service"] = service
    return {"product": product, "type": "llm_router", "upstream_evidence": "observed", "upstreams": [upstream]}


def _workload(workload_id: str, model: str, sdk_method: str, gateway: str | None = None, provider: str = "anthropic",
              service: str = "anthropic_api") -> dict:
    workload = {"workload_id": workload_id, "provider": provider, "source_service": service, "model": model, "sdk_method": sdk_method,
                "capability": "text_generation", "capability_confidence": "medium", "structured_output": False,
                "call_sites": [{"file": "app/chat.py", "line": 10}]}
    if gateway:
        workload["gateway"] = gateway
    return workload


def _profile(version: str = "1.2") -> dict:
    """claude-sonnet-5 called with the Anthropic SDK and, through OpenRouter, with the OpenAI SDK."""
    return {"schema_version": version, "ai_sources": [_source("anthropic", "anthropic_api", "claude", "claude-sonnet-5")],
            "gateways": [_gateway("openrouter", "anthropic", "anthropic_api", "claude", "claude-sonnet-5")],
            "workloads": [_workload(DIRECT, "claude-sonnet-5", "anthropic.messages.create"),
                          _workload(ROUTED, "claude-sonnet-5", "openai.chat.completions.create", "openrouter")]}


def _fronted(profile: dict) -> dict[str, list[str]]:
    VALIDATOR.validate_profile(profile)
    return {r["workload_id"]: r["fronted_by"] for r in DESIGN.build_plan(profile, PREFS)["rows"]}


def _rejected(profile: dict) -> str:
    with pytest.raises(VALIDATOR.ProfileRejected) as err:
        VALIDATOR.validate_profile(profile)
    return err.value.code


# --------------------------------------------------------------------------- design rows

def test_the_same_model_direct_and_through_openrouter_gives_two_rows() -> None:
    assert _fronted(_profile()) == {DIRECT: [], ROUTED: ["openrouter"]}


def test_a_model_reached_only_through_the_gateway_is_still_one_fronted_row() -> None:
    profile = _profile()
    profile["ai_sources"] = [_source("anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    profile["gateways"] = [_gateway("openrouter", "anthropic", "anthropic_api", "claude", "claude-haiku-4-5")]
    haiku = "anthropic_api.claude-haiku-4-5.openai.chat.completions.create.plain.openrouter"
    profile["workloads"] = [profile["workloads"][0], _workload(haiku, "claude-haiku-4-5", "openai.chat.completions.create", "openrouter")]
    assert _fronted(profile) == {DIRECT: [], haiku: ["openrouter"]}


def test_two_gateways_and_a_direct_call_on_one_model_give_three_rows() -> None:
    profile = _profile()
    profile["gateways"].append({**_gateway("litellm", "anthropic", None, "claude", "claude-sonnet-5"), "type": "api_gateway"})
    via_litellm = "anthropic_api.claude-sonnet-5.litellm.completion.plain.litellm"
    profile["workloads"].append(_workload(via_litellm, "claude-sonnet-5", "litellm.completion", "litellm"))
    assert _fronted(profile) == {DIRECT: [], ROUTED: ["openrouter"], via_litellm: ["litellm"]}


def test_a_1_1_profile_keeps_fronting_every_workload_of_an_upstream_model() -> None:
    profile = _profile("1.1")
    del profile["workloads"][1]["gateway"]
    assert _fronted(profile) == {DIRECT: ["openrouter"], ROUTED: ["openrouter"]}


def test_a_1_2_profile_without_workloads_fronts_by_upstream_like_1_0() -> None:
    profile = _profile()
    profile["workloads"] = []
    assert list(_fronted(profile).values()) == [["openrouter"]]


def test_a_workload_through_an_unresolved_gateway_is_fronted() -> None:
    profile = _profile()
    profile["gateways"] = [{"product": "openrouter", "type": "llm_router", "upstream_evidence": "unresolved", "upstreams": []}]
    assert _fronted(profile) == {DIRECT: [], ROUTED: ["openrouter"]}


# --------------------------------------------------------------------------- validator

def test_a_workload_naming_an_unknown_gateway_is_rejected() -> None:
    profile = _profile()
    profile["workloads"][1]["gateway"] = "litellm"
    assert _rejected(profile) == "unmatched_workload_gateway"


def test_a_workload_naming_a_gateway_that_does_not_list_its_model_is_rejected() -> None:
    profile = _profile()
    profile["ai_sources"] = [_source("anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    profile["gateways"] = [_gateway("openrouter", "anthropic", "anthropic_api", "claude", "claude-haiku-4-5")]
    assert _rejected(profile) == "unmatched_workload_gateway"


def test_a_gateway_listing_the_model_for_another_source_does_not_count() -> None:
    profile = _profile()
    profile["ai_sources"].append(_source("openai", "openai_api", "gpt", "gpt-4o"))
    profile["gateways"] = [_gateway("openrouter", "openai", "openai_api", "gpt", "gpt-4o")]
    assert _rejected(profile) == "unmatched_workload_gateway"


def test_a_service_less_upstream_that_lists_the_model_is_accepted() -> None:
    profile = _profile()
    profile["gateways"] = [_gateway("openrouter", "anthropic", None, "claude", "claude-sonnet-5")]
    assert _fronted(profile) == {DIRECT: [], ROUTED: ["openrouter"]}


def test_an_upstream_listing_every_source_model_still_fronts_only_the_named_workloads() -> None:
    # openrouter-usage.py merge rewrites each upstream to every model of the source, including models called only directly.
    profile = _profile()
    profile["ai_sources"] = [_source("anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    profile["gateways"] = [_gateway("openrouter", "anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    haiku = "anthropic_api.claude-haiku-4-5.openai.chat.completions.create.plain.openrouter"
    profile["workloads"] = [profile["workloads"][0], _workload(haiku, "claude-haiku-4-5", "openai.chat.completions.create", "openrouter")]
    assert _fronted(profile) == {DIRECT: [], haiku: ["openrouter"]}


def test_a_gateway_field_needs_schema_1_2() -> None:
    assert _rejected(_profile("1.1")) == "version_mismatch"


@pytest.mark.parametrize("value", ["", "OpenRouter", 5, None, "unknown"])
def test_a_malformed_gateway_value_is_a_schema_violation(value) -> None:
    profile = _profile()
    profile["workloads"][1]["gateway"] = value
    assert _rejected(profile) == "schema_violation"


def test_every_schema_copy_accepts_1_2_and_the_gateway_field() -> None:
    copies = [PLUGIN_ROOT / "scripts/contracts/ai-workload-profile.schema.json",
              BMA / "references/contracts/ai-workload-profile.schema.json",
              PLUGIN_ROOT / "skills/render-to-aws/references/contracts/ai-workload-profile.schema.json"]
    for path in copies:
        schema = json.loads(path.read_text(encoding="utf-8"))
        assert schema["properties"]["schema_version"]["enum"] == ["1.0", "1.1", "1.2"], path
        assert schema["definitions"]["workload"]["properties"]["gateway"]["$ref"] == "#/definitions/gatewayIdentity", path


# --------------------------------------------------------------------------- discover and the validator summary

SCAN = (BMA / "references/phases/discover/discover-app-code.md").read_text(encoding="utf-8")
CLARIFY = (BMA / "references/phases/clarify/clarify-ai-only.md").read_text(encoding="utf-8")


def _gateway_rule() -> str:
    start = SCAN.index("**`gateway`**")
    return SCAN[start:SCAN.index("**`sdk_method`**", start)]


def test_discover_attributes_a_prefixed_model_on_a_key_detected_openrouter_to_the_gateway() -> None:
    rule = _gateway_rule()
    assert "Use the first line that matches" in rule and "An API key name alone does not show where a call goes." not in rule
    for line in ("1. The call goes through LiteLLM", "2. The client's `base_url` contains `openrouter.ai`", "4. Otherwise: omit `gateway`"):
        assert line in rule, line
    third = rule[rule.index("3. "):rule.index("4. ")]
    assert all(t in third for t in ("`anthropic/`", "`openai/`", "routed `google/`", "no literal `base_url`", "Agents SDK"))


def test_the_key_name_fixture_designs_its_call_through_openrouter() -> None:
    profile = json.loads((FIXTURES / "bma-scan-openrouter-key-name" / "ai-workload-profile.json").read_text(encoding="utf-8"))
    assert _fronted(profile) == {"anthropic_api.claude-3.5-sonnet.openai.chat.completions.create.plain.openrouter": ["openrouter"]}


def _summary(profile: dict) -> dict:
    return VALIDATOR.validate_profile(profile)["ai_sources"][0]


def test_the_summary_shows_a_model_called_directly_and_through_openrouter() -> None:
    source = _summary(_profile())
    assert (source["via_gateways"], source["direct"]) == (["openrouter"], True)
    assert source["models"] == [{"model": "claude-sonnet-5", "raw_model": "claude-sonnet-5", "high_confidence": True,
                                 "via_gateways": ["openrouter"], "direct": True}]


def test_the_summary_takes_routing_from_workloads_not_from_a_merged_upstream() -> None:
    profile = _profile()
    profile["ai_sources"] = [_source("anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    profile["gateways"] = [_gateway("openrouter", "anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    haiku = "anthropic_api.claude-haiku-4-5.openai.chat.completions.create.plain.openrouter"
    profile["workloads"] = [profile["workloads"][0], _workload(haiku, "claude-haiku-4-5", "openai.chat.completions.create", "openrouter")]
    source = _summary(profile)
    assert {m["model"]: (m["via_gateways"], m["direct"]) for m in source["models"]} == {
        "claude-haiku-4-5": (["openrouter"], False), "claude-sonnet-5": ([], True)}
    assert (source["via_gateways"], source["direct"]) == (["openrouter"], True)


def test_a_source_lists_only_the_gateways_its_models_go_through() -> None:
    profile = _profile()
    profile["gateways"].append({**_gateway("litellm", "anthropic", None, "claude", "claude-sonnet-5"), "type": "api_gateway"})
    assert _summary(profile)["via_gateways"] == ["openrouter"]


def test_a_model_without_a_workload_keeps_its_upstream_routing_in_a_1_2_summary() -> None:
    profile = _profile()
    profile["ai_sources"] = [_source("anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    profile["gateways"] = [_gateway("openrouter", "anthropic", "anthropic_api", "claude", "claude-haiku-4-5", "claude-sonnet-5")]
    models = {m["model"]: (m["via_gateways"], m["direct"]) for m in _summary(profile)["models"]}
    assert models == {"claude-haiku-4-5": (["openrouter"], None), "claude-sonnet-5": (["openrouter"], True)}


@pytest.mark.parametrize("version", ["1.1", "1.2"])
def test_a_summary_without_per_path_workloads_is_unchanged(version: str) -> None:
    profile = _profile(version)
    if version == "1.1":
        del profile["workloads"][1]["gateway"]
    else:
        profile["workloads"] = []
    source = _summary(profile)
    assert "direct" not in source and all("direct" not in m for m in source["models"])
    assert source["via_gateways"] == ["openrouter"] and source["models"][0]["via_gateways"] == ["openrouter"]


def test_clarify_says_directly_and_through_the_gateway() -> None:
    sources, models = (line for line in CLARIFY.splitlines() if line.startswith(("> **AI sources:**", "> **Models detected:**")))
    assert "`direct` is not `true`" in sources and "partly through" in sources
    assert "\"directly and through [gateway product]\"" in models and "`direct` is `true`" in models


# --------------------------------------------------------------------------- generate routes

def _generate_run(tmp_path: Path) -> Path:
    run = tmp_path / "bma-1116-1900"
    shutil.copytree(FIXTURES / "bma-generate-same-model", run)
    (run / ".phase-status.json").write_text(json.dumps({
        "migration_id": "bma-1116-1900", "run_id": RUN_ID, "last_updated": "2026-11-16T19:00:00Z", "current_phase": "generate",
        "run_mode": "decide_and_execute", "phases": {p: "completed" for p in ("discover", "clarify", "design", "estimate")} | {"generate": "in_progress"}}))
    return run


def _patch(monkeypatch, run: Path, profile: dict, workload_ids: list[str], figures: dict, openrouter_path: str = "same_model_runtime") -> None:
    """Serve one design row to every workload id, with readiness and the estimate taken as already checked."""
    real = GEN._read

    def read(run_dir: Path, name: str):
        doc = real(run_dir, name)
        if name == "ai-workload-profile.json":
            return copy.deepcopy(profile)
        if name == "aws-design-ai.json":
            block = doc["design_blocks"][0]
            doc["design_blocks"] = [{**block, "workload_id": w} for w in workload_ids]
            doc["ai_architecture"]["bedrock_models"][0]["endpoint_assumption"] = DESIGN.ASSUMPTION.format(ids=", ".join(workload_ids))
            doc["ai_architecture"]["code_migration"]["openrouter_path"] = openrouter_path
        return doc
    monkeypatch.setattr(GEN, "_read", read)
    monkeypatch.setattr(GEN.readiness, "check", lambda run_dir, through: {"migration_id": "bma-1116-1900"})
    monkeypatch.setattr(GEN.estimate_ai, "figures_for", lambda run_dir: figures)


def test_one_design_row_serving_a_direct_and_a_gateway_workload_becomes_two_routes(tmp_path: Path, monkeypatch) -> None:
    run = _generate_run(tmp_path)
    figures = GEN.estimate_ai.figures_for(run)
    direct, routed = "openai_api.gpt-4o.openai.chat.completions.create.plain", "openai_api.gpt-4o.openai.chat.completions.create.plain.openrouter"
    profile = {"schema_version": "1.2", "ai_sources": [_source("openai", "openai_api", "gpt", "gpt-4o")],
               "gateways": [_gateway("openrouter", "openai", "openai_api", "gpt", "gpt-4o")],
               "workloads": [_workload(direct, "gpt-4o", "openai.chat.completions.create", None, "openai", "openai_api"),
                             _workload(routed, "gpt-4o", "openai.chat.completions.create", "openrouter", "openai", "openai_api")]}
    VALIDATOR.validate_profile(profile)
    _patch(monkeypatch, run, profile, [direct, routed], figures)
    routes = {r["route_id"]: (r["workload_ids"], r["fronted_by"], r["source_call"]) for r in GEN.build_plan(run)["routes"]}
    assert routes == {
        "gpt-4o__runtime-openai-cris__chat-completions": ([direct], [], ("openai_api", "chat_completions")),
        "gpt-4o__runtime-openai-cris__chat-completions__via-openrouter": ([routed], ["openrouter"], None),
    }


def test_a_row_shared_by_a_fronted_and_an_unfronted_source_splits_in_a_1_0_profile(tmp_path: Path, monkeypatch) -> None:
    run = _generate_run(tmp_path)
    figures = GEN.estimate_ai.figures_for(run)
    azure = _source("openai", "azure_openai", "gpt", "gpt-4o")
    profile = {"schema_version": "1.0", "ai_sources": [_source("openai", "openai_api", "gpt", "gpt-4o"), azure],
               "gateways": [_gateway("openrouter", "openai", "openai_api", "gpt", "gpt-4o")]}
    VALIDATOR.validate_profile(profile)
    ids = ["openai_api.gpt-4o", "azure_openai.gpt-4o"]
    _patch(monkeypatch, run, profile, ids, figures)
    routes = {r["route_id"]: (r["workload_ids"], r["fronted_by"]) for r in GEN.build_plan(run)["routes"]}
    assert routes == {"gpt-4o__runtime-openai-cris__chat-completions__via-openrouter": ([ids[0]], ["openrouter"]),
                      "gpt-4o__runtime-openai-cris__chat-completions": ([ids[1]], [])}


def test_a_gateway_route_id_part_cannot_collide_with_a_direct_route_id() -> None:
    keys = [("m", "converse", "converse", "", ""), ("m", "converse", "converse", "", "via-openrouter"),
            ("m", "converse", "converse", "via-openrouter", ""), ("m", "converse", "converse", "", "via-my_gw")]
    ids = GEN.route_ids(keys)
    assert len(set(ids)) == len(ids) and ids[0] == "m__converse__converse" and ids[3] == "m__converse__converse__via-my-gw"


# --------------------------------------------------------------------------- host converters

@pytest.mark.parametrize("host", ["gcp-to-aws", "azure-to-aws", "heroku-to-aws"])
def test_each_host_convert_keeps_the_workload_gateway(host: str, tmp_path: Path) -> None:
    root = tmp_path / "skills"
    (root / host / "scripts").mkdir(parents=True)
    shutil.copy(PLUGIN_ROOT / "skills" / host / "scripts" / "bma-handoff.py", root / host / "scripts" / "bma-handoff.py")
    shutil.copytree(BMA, root / "bedrock-migration-assessment", ignore=shutil.ignore_patterns("__pycache__"))
    run = tmp_path / ".migration" / "1201-1600"
    run.mkdir(parents=True)
    scan = tmp_path / "scan.json"
    scan.write_text(json.dumps(_profile()), encoding="utf-8")
    args = ["convert", str(run)]
    if host == "heroku-to-aws":
        shutil.copy(scan, run / "ai-workload-profile.json")
        (run / "heroku-resource-inventory.json").write_text(json.dumps({"resources": [
            {"resource_id": "web", "resource_type": "dyno_formation", "heroku_app": "acme-api", "config": {}}]}))
    else:
        (run / "ai-workload-profile.json").write_text(json.dumps({"metadata": {}, "summary": {}, "models": [], "infrastructure": []}))
        args += ["--scan", str(scan)]
    out = subprocess.run([sys.executable, str(root / host / "scripts" / "bma-handoff.py"), *args], capture_output=True, text=True,
                         cwd=root, timeout=120)  # nosec B603
    assert out.returncode == 0, out.stdout + out.stderr
    neutral = _json(run / "ai-workload-profile.neutral.json")
    assert neutral["schema_version"] == "1.2" and [w.get("gateway") for w in neutral["workloads"]] == [None, "openrouter"]


# --------------------------------------------------------------------------- integration validation

def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _dump(path: Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


GOLDEN_ROUTE = "ai-migration/routes/gpt-4o__runtime-openai-cris__chat-completions.py"
GOLDEN_DIRECT, GOLDEN_ROUTED = "openai_api.gpt-4o", "openai_api.gpt-4o.openai.chat.completions.create.plain.openrouter"


def _combined(tmp_path: Path, version: str = "1.2") -> Path:
    run_dir = tmp_path / "run"
    shutil.copytree(GOLDEN, run_dir)
    _dump(run_dir / "validation-report.json", {"$schema": "validation-report/v2", "status": "passed", "policy_status": "POLICY_OK"})
    (run_dir / "terraform").mkdir()
    (run_dir / "terraform" / "baseline.tf").write_text('resource "aws_cloudtrail" "main" {\n  name = "main"\n}\n', encoding="utf-8")
    (run_dir / "MIGRATION_GUIDE.md").write_text(
        "# Migration Guide\n\n## Cutover\n\nKeep `AI_PROVIDER=source` until verification passes.\n\n"
        "## Rollback\n\nSet `AI_PROVIDER=source` and reload the service.\n", encoding="utf-8")
    prefs = _json(run_dir / "preferences.json")
    prefs["global"]["target_region"] = "us-east-1"
    _dump(run_dir / "preferences.json", prefs)
    for name in ("ai-workload-profile.json", "ai-workload-profile.neutral.json"):
        profile = _json(run_dir / name)
        profile["schema_version"] = version
        profile["gateways"] = [_gateway("openrouter", "openai", "openai_api", "gpt", "gpt-4o")]
        profile["workloads"] = [_workload(GOLDEN_DIRECT, "gpt-4o", "openai.chat.completions.create", None, "openai", "openai_api"),
                                _workload(GOLDEN_ROUTED, "gpt-4o", "openai.chat.completions.create",
                                          "openrouter" if version == "1.2" else None, "openai", "openai_api")]
        _dump(run_dir / name, profile)
    design = _json(run_dir / "aws-design-ai.json")
    design["design_blocks"].append({**design["design_blocks"][0], "workload_id": GOLDEN_ROUTED})
    _dump(run_dir / "aws-design-ai.json", design)
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["assessment_profile_digest"] = "sha256:" + _sha(run_dir / "ai-workload-profile.neutral.json")
    handoff["artifacts"]["aws-design-ai.json"] = _sha(run_dir / "aws-design-ai.json")
    _dump(run_dir / "ai-handoff.json", handoff)
    return run_dir


def _route(run_dir: Path, rel: str, text: str) -> None:
    path = run_dir / rel
    path.write_bytes(text.encode("utf-8") if isinstance(text, str) else text)
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["artifacts"][rel] = _sha(path)
    _dump(run_dir / "ai-handoff.json", handoff)


def _set_ids(run_dir: Path, rel: str, ids: tuple[str, ...]) -> None:
    text = (run_dir / GOLDEN_ROUTE).read_text(encoding="utf-8")
    _route(run_dir, rel, text.replace("WORKLOAD_IDS = ('openai_api.gpt-4o',)", f"WORKLOAD_IDS = {ids!r}"))


def _data_flow(run_dir: Path) -> tuple[int, list[dict]]:
    result = subprocess.run([sys.executable, str(INTEGRATION), "write", str(run_dir), "--host", "heroku-to-aws"],
                            capture_output=True, text=True, check=False)  # nosec B603
    assert "Traceback" not in result.stderr, result.stderr
    out = json.loads(result.stdout)
    return result.returncode, [(f["reason"], f["detail"] or f["file"]) for f in out.get("failures", []) if f["part"] == "data_flow"]


@pytest.fixture
def run_dir(tmp_path: Path) -> Path:
    return _combined(tmp_path)


def test_each_gateway_path_and_each_direct_path_needs_its_own_route(run_dir: Path) -> None:
    assert _data_flow(run_dir) == (1, [("route_path_missing", f"{GOLDEN_ROUTED} through openrouter")])
    _set_ids(run_dir, "ai-migration/routes/gpt-4o__runtime-openai-cris__chat-completions__via-openrouter.py", (GOLDEN_ROUTED,))
    assert _data_flow(run_dir) == (0, [])


def test_one_route_serving_the_direct_and_the_gateway_workload_fails_both(run_dir: Path) -> None:
    _set_ids(run_dir, GOLDEN_ROUTE, (GOLDEN_DIRECT, GOLDEN_ROUTED))
    assert _data_flow(run_dir) == (1, [("route_path_missing", f"{GOLDEN_DIRECT} direct"),
                                       ("route_path_missing", f"{GOLDEN_ROUTED} through openrouter")])


def test_a_direct_workload_without_a_route_fails(run_dir: Path) -> None:
    _set_ids(run_dir, GOLDEN_ROUTE, (GOLDEN_ROUTED,))
    assert _data_flow(run_dir) == (1, [("route_path_missing", f"{GOLDEN_DIRECT} direct")])


@pytest.mark.parametrize("version", ["1.1", "1.2"])
def test_a_workload_design_left_as_a_capability_gap_needs_no_route(version: str, tmp_path: Path) -> None:
    run_dir = _combined(tmp_path, version)
    _set_ids(run_dir, "ai-migration/routes/gpt-4o__runtime-openai-cris__chat-completions__via-openrouter.py", (GOLDEN_ROUTED,))
    gap = "mistral_api.mistral-large-3.mistralai.chat.complete.plain"
    for name in ("ai-workload-profile.json", "ai-workload-profile.neutral.json"):
        profile = _json(run_dir / name)
        profile["ai_sources"].append(_source("mistral", "mistral_api", "mistral", "mistral-large-3"))
        profile["workloads"].append(_workload(gap, "mistral-large-3", "mistralai.chat.complete", None, "mistral", "mistral_api"))
        _dump(run_dir / name, profile)
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["assessment_profile_digest"] = "sha256:" + _sha(run_dir / "ai-workload-profile.neutral.json")
    _dump(run_dir / "ai-handoff.json", handoff)
    # Mistral is not in the capability catalog: Design leaves it undesigned, so it needs no route and is not a dropped source.
    assert _data_flow(run_dir) == (0, [])


def test_a_gateway_path_dropped_from_the_design_fails_when_its_model_has_a_direct_route(run_dir: Path) -> None:
    design = _json(run_dir / "aws-design-ai.json")
    design["design_blocks"] = [b for b in design["design_blocks"] if b["workload_id"] != GOLDEN_ROUTED]
    _dump(run_dir / "aws-design-ai.json", design)
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["artifacts"]["aws-design-ai.json"] = _sha(run_dir / "aws-design-ai.json")
    _dump(run_dir / "ai-handoff.json", handoff)
    assert _data_flow(run_dir) == (1, [("route_path_missing", f"{GOLDEN_ROUTED} through openrouter")])


def test_a_1_1_profile_is_not_checked_per_path(tmp_path: Path) -> None:
    run_dir = _combined(tmp_path, "1.1")
    _set_ids(run_dir, GOLDEN_ROUTE, (GOLDEN_DIRECT, GOLDEN_ROUTED))
    assert _data_flow(run_dir) == (0, [])


@pytest.mark.parametrize("body", [
    "WORKLOAD_IDS = (\n", "WORKLOAD_IDS = ('a', 5)\n", "WORKLOAD_IDS = open('x')\n", "ROUTE_ID = 'x'\n", b"\xff\xfe",
    "WORKLOAD_IDS = " + DEEP_PYTHON + "\n",
], ids=["unclosed-tuple", "non-string-id", "call-expression", "no-workload-ids", "not-utf8", "too-deep"])
def test_a_route_file_whose_workload_ids_cannot_be_read_is_a_named_failure(body, run_dir: Path) -> None:
    _set_ids(run_dir, "ai-migration/routes/via.py", (GOLDEN_ROUTED,))
    _route(run_dir, "ai-migration/routes/via.py", body)
    code, failures = _data_flow(run_dir)
    assert code == 1 and ("ai_input_malformed", "ai-migration/routes/via.py") in failures


def test_a_symlinked_route_file_is_a_named_failure(run_dir: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.py"
    outside.write_text(f"WORKLOAD_IDS = {(GOLDEN_ROUTED,)!r}\n", encoding="utf-8")
    os.symlink(outside, run_dir / "ai-migration/routes/via.py")
    code, failures = _data_flow(run_dir)
    assert code == 1 and ("ai_input_malformed", "ai-migration/routes/via.py") in failures


@pytest.mark.parametrize("linked", ["ai-migration", "ai-migration/routes"])
def test_a_symlinked_route_directory_is_a_named_failure_and_its_routes_do_not_count(linked: str, run_dir: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside"
    shutil.move(run_dir / linked, outside)
    os.symlink(outside, run_dir / linked)
    code, failures = _data_flow(run_dir)
    assert code == 1 and ("ai_input_malformed", "ai-migration/routes/") in failures


def test_a_gateway_value_of_the_wrong_type_is_malformed_input_not_a_traceback(run_dir: Path) -> None:
    for name in ("ai-workload-profile.json", "ai-workload-profile.neutral.json"):
        profile = _json(run_dir / name)
        profile["workloads"][1]["gateway"] = ["openrouter"]
        _dump(run_dir / name, profile)
    handoff = _json(run_dir / "ai-handoff.json")
    handoff["assessment_profile_digest"] = "sha256:" + _sha(run_dir / "ai-workload-profile.neutral.json")
    _dump(run_dir / "ai-handoff.json", handoff)
    code, failures = _data_flow(run_dir)
    assert code == 1 and [r for r, _ in failures] == ["ai_input_malformed"]
