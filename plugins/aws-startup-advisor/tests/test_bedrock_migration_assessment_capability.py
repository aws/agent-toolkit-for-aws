"""bedrock-migration-assessment designs only what its vendored capability catalog supports, and accepts only the host skills it lists."""
from __future__ import annotations

import copy
import importlib.util
import json
import os
import shutil
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
BMA = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
FIXTURES = PLUGIN_ROOT / "fixtures"
CATALOG = BMA / "references" / "vendored" / "ai" / "ai-capability-catalog.json"
MIXED = FIXTURES / "bma-design-anthropic-direct-and-openrouter"
HIGH_VOLUME = FIXTURES / "bma-design-anthropic-gemini-high-volume"
RUN_ID = "5b0c3d1e-7a2f-4c6b-9e81-2d4f6a8b0c13"


def _module(name: str, file: str, root: Path = BMA):
    spec = importlib.util.spec_from_file_location(name, root / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


READER = _module("bma_capability_catalog", "capability_catalog.py")
DESIGN = _module("bma_capability_design", "design-ai.py")
ESTIMATE = _module("bma_capability_estimate", "estimate-ai.py")
READY = _module("bma_capability_readiness", "readiness.py")
VALIDATOR = DESIGN.validator


def _load(run: Path) -> tuple[dict, dict, dict]:
    return tuple(json.loads((run / n).read_text(encoding="utf-8")) for n in ("aws-design-ai.json", "ai-workload-profile.json", "preferences.json"))


def _source(provider: str, service: str, models: dict[str, str]) -> dict:
    return {"provider": provider, "source_service": service, "model_families": sorted(set(models.values())), "model_evidence": "observed",
            "models": sorted(models), "model_observations": [
                {"normalized_model": m, "raw_model": m, "model_family": f, "evidence": [{"provenance": "code", "confidence": "high"}]}
                for m, f in sorted(models.items())]}


def _profile(*sources: dict, gateways: list[dict] | None = None) -> dict:
    return {"schema_version": "1.0", "ai_sources": list(sources), "gateways": gateways or []}


def _plan(profile: dict, catalog: dict | None = None) -> dict:
    VALIDATOR.validate_profile(profile)
    prefs = _load(MIXED)[2]
    if catalog is None:
        return DESIGN.build_plan(profile, prefs)
    rows = DESIGN._rows(profile, catalog)
    return {"rows": rows, "capability_gaps": DESIGN._gaps(profile, catalog)}


def _kinds(plan: dict) -> list[tuple[str, tuple[str, ...]]]:
    return [(g["kind"], tuple(g["models"])) for g in plan["capability_gaps"]]


MISTRAL = _source("mistral", "mistral_api", {"mistral-large-latest": "mistral"})
CLAUDE = _source("anthropic", "anthropic_api", {"claude-sonnet-5": "claude"})


# --------------------------------------------------------------------------- the catalog the engine reads

def test_the_engine_reads_its_own_vendored_copy() -> None:
    assert READER.CATALOG_PATH == CATALOG
    assert CATALOG.read_bytes() == (PLUGIN_ROOT / "skills/shared/ai/ai-capability-catalog.json").read_bytes()
    assert READER.SCHEMA_PATH.read_bytes() == (PLUGIN_ROOT / "scripts/contracts/ai-capability-catalog.schema.json").read_bytes()
    assert READER.load()["schema_version"] == 2


@pytest.mark.parametrize("body", [b"{not json", b"\xff\xfe{}", b"[" * 200_000, b"[]", b'{"schema_version": 2}'],
                         ids=["not-json", "not-utf8", "deeply-nested", "not-object", "missing-keys"])
def test_a_broken_catalog_fails_closed(body: bytes, tmp_path: Path) -> None:
    path = tmp_path / "ai-capability-catalog.json"
    path.write_bytes(body)
    with pytest.raises(READER.CatalogInvalid) as info:
        READER.load(path)
    assert info.value.code == "catalog_invalid" and "Traceback" not in info.value.detail


def test_a_symlinked_or_missing_catalog_fails_closed(tmp_path: Path) -> None:
    link = tmp_path / "ai-capability-catalog.json"
    os.symlink(CATALOG, link)
    with pytest.raises(READER.CatalogInvalid):
        READER.load(link)
    with pytest.raises(READER.CatalogInvalid):
        READER.load(tmp_path / "absent.json")


@pytest.mark.parametrize("mutate", [
    lambda c: c["providers"].append(copy.deepcopy(c["providers"][0])),
    lambda c: c["gateways"][0]["upstream_providers"].append("mistral"),
    lambda c: c["gateways"].append({**c["gateways"][0], "identity": "openrouter_eu"}),
    lambda c: c["hosts"].append({**c["hosts"][1], "skill": "other-host"}),
    lambda c: c["hosts"][1].update(initiated_by=None),
], ids=["duplicate-provider", "unknown-upstream", "duplicate-gateway-product", "duplicate-initiated-by", "combined-without-initiated-by"])
def test_catalog_semantics_the_schema_cannot_express_are_checked(mutate, tmp_path: Path) -> None:
    catalog = json.loads(CATALOG.read_text())
    mutate(catalog)
    path = tmp_path / "ai-capability-catalog.json"
    path.write_text(json.dumps(catalog))
    with pytest.raises(READER.CatalogInvalid):
        READER.load(path)


def test_the_cli_reports_catalog_invalid_when_the_vendored_copy_is_damaged(tmp_path: Path, capsys) -> None:
    tree = tmp_path / "bedrock-migration-assessment"
    shutil.copytree(BMA, tree, ignore=shutil.ignore_patterns("__pycache__"))
    (tree / "references/vendored/ai/ai-capability-catalog.json").write_bytes(b"[" * 200_000)
    design = _module("bma_capability_design_copy", "design-ai.py", tree)
    run = tmp_path / "run"
    run.mkdir()
    for name in ("ai-workload-profile.json", "preferences.json"):
        shutil.copy(MIXED / name, run / name)
    assert design.main(["plan", str(run)]) == 1
    assert json.loads(capsys.readouterr().out)["error"] == "catalog_invalid"


# --------------------------------------------------------------------------- sources the catalog does not support

def test_an_unsupported_provider_alone_halts_the_design() -> None:
    plan = _plan(_profile(MISTRAL))
    assert plan["rows"] == []
    assert _kinds(plan) == [("provider_not_in_catalog", ("mistral-large-latest",))]
    assert plan["capability_gaps"][0]["workload_ids"] == ["mistral_api.mistral-large-latest"]


def test_a_supported_source_is_still_designed_next_to_an_unsupported_one() -> None:
    profile = _profile(CLAUDE, MISTRAL)
    plan = _plan(profile)
    assert [r["workload_id"] for r in plan["rows"]] == ["anthropic_api.claude-sonnet-5"]
    assert _kinds(plan) == [("provider_not_in_catalog", ("mistral-large-latest",))]
    assert [r["workload_id"] for r in ESTIMATE.design_ai._rows(profile)] == ["anthropic_api.claude-sonnet-5"]


def test_a_design_from_the_previous_release_that_designed_mistral_fails_with_its_own_code() -> None:
    design, profile, prefs = _load(HIGH_VOLUME)
    profile, design = copy.deepcopy(profile), copy.deepcopy(design)
    workload = {**profile["workloads"][0], "workload_id": "mistral_api.mistral-large-latest.mistralai.chat.complete.plain",
                "provider": "mistral", "source_service": "mistral_api", "model": "mistral-large-latest", "sdk_method": "mistralai.chat.complete"}
    profile["ai_sources"].append(MISTRAL)
    profile["workloads"].append(workload)
    design["metadata"]["ai_sources"] = profile["ai_sources"]
    assert DESIGN.check_design(design, profile, prefs)["ok"] is True
    design["design_blocks"].append({**design["design_blocks"][0], "workload_id": workload["workload_id"], "model_id": "mistral-large-latest"})
    result = DESIGN.check_design(design, profile, prefs)
    assert [e["code"] for e in result["errors"]] == ["unsupported_source_designed"]
    assert "provider_not_in_catalog" in result["errors"][0]["detail"]


@pytest.mark.parametrize(("service", "kinds"), [
    ("gemini_api", []), ("vertex_ai", []), ("foo_api", [("source_service_not_supported", ("gemini-2.5-flash",))])])
def test_google_source_services_are_matched_exactly(service: str, kinds: list) -> None:
    plan = _plan(_profile(_source("google", service, {"gemini-2.5-flash": "gemini"})))
    assert _kinds(plan) == kinds
    assert len(plan["rows"]) == (0 if kinds else 1)


def test_an_alias_written_as_a_provider_is_a_gap() -> None:
    plan = _plan(_profile(_source("claude", "anthropic_api", {"claude-sonnet-5": "claude"})))
    assert plan["rows"] == [] and _kinds(plan) == [("provider_not_in_catalog", ("claude-sonnet-5",))]


def test_an_unlisted_family_drops_only_that_model() -> None:
    plan = _plan(_profile(_source("openai", "openai_api", {"gpt-4o": "gpt", "davinci-002": "davinci", "dall-e-3": "dall"})))
    assert [r["model_id"] for r in plan["rows"]] == ["dall-e-3", "gpt-4o"]
    assert _kinds(plan) == [("model_family_not_supported", ("davinci-002",))]


@pytest.mark.parametrize(("change", "kind"), [
    ({"status": "restricted"}, "provider_not_supported"), ({"implemented_adapter": None}, "provider_no_adapter")])
def test_a_provider_without_status_supported_or_an_adapter_is_a_gap(change: dict, kind: str) -> None:
    catalog = READER.load()
    next(p for p in catalog["providers"] if p["identity"] == "anthropic").update(change)
    plan = _plan(_profile(CLAUDE, _source("openai", "openai_api", {"gpt-4o": "gpt"})), catalog)
    assert [r["provider"] for r in plan["rows"]] == ["openai"]
    assert _kinds(plan) == [(kind, ("claude-sonnet-5",))]


# --------------------------------------------------------------------------- gateways

def _litellm(provider: str = "anthropic", models: list[str] | None = None) -> dict:
    return {"product": "litellm", "type": "llm_router", "upstream_evidence": "observed", "upstreams": [
        {"provider": provider, "source_service": "anthropic_api",
         "model_families": [{"family": "claude", "model_evidence": "observed", "models": models or ["claude-haiku-4-5"]}]}]}


def test_openrouter_is_a_supported_gateway() -> None:
    _, profile, prefs = _load(MIXED)
    assert DESIGN.build_plan(profile, prefs)["capability_gaps"] == []


def test_an_unknown_gateway_is_designed_but_must_be_disclosed() -> None:
    design, profile, prefs = (copy.deepcopy(d) for d in _load(MIXED))
    profile["gateways"][0] = design["metadata"]["gateways"][0] = _litellm()
    plan = DESIGN.build_plan(profile, prefs)
    assert [r["fronted_by"] for r in plan["rows"]] == [["litellm"], []]
    assert [(g["kind"], g["gateway"], g["workload_ids"]) for g in plan["capability_gaps"]] == \
        [("gateway_not_supported", "litellm", ["anthropic_api.claude-haiku-4-5"])]
    result = DESIGN.check_design(design, profile, prefs)
    assert [(e["code"], e["detail"].split(":")[0]) for e in result["errors"]] == [("gateway_not_disclosed", "anthropic_api.claude-haiku-4-5")]
    design["ai_architecture"]["bedrock_models"][0]["capability_gaps"] = ["litellm routing is not moved by this design; reconfigure it by hand"]
    assert DESIGN.check_design(design, profile, prefs)["ok"] is True


def test_an_upstream_the_gateway_does_not_list_is_a_gap() -> None:
    catalog = READER.load()
    catalog["gateways"][0]["upstream_providers"] = ["openai", "google"]
    _, profile, _ = _load(MIXED)
    plan = _plan(profile, catalog)
    assert [(g["kind"], g["provider"], g["workload_ids"]) for g in plan["capability_gaps"]] == \
        [("gateway_upstream_not_supported", "anthropic", ["anthropic_api.claude-haiku-4-5"])]
    assert len(plan["rows"]) == 2


# --------------------------------------------------------------------------- direct and gateway models on one source

def test_a_gateway_upstream_may_list_a_subset_of_the_source_models() -> None:
    _, profile, prefs = _load(MIXED)
    assert VALIDATOR.validate_profile(profile)["ok"] is True
    rows = DESIGN.build_plan(profile, prefs)["rows"]
    assert {r["model_id"]: r["fronted_by"] for r in rows} == {"claude-haiku-4-5": ["openrouter"], "claude-sonnet-5": []}
    assert DESIGN.check_design(*_load(MIXED))["ok"] is True


@pytest.mark.parametrize(("mutate", "code"), [
    (lambda f: f["models"].append("claude-opus-5"), "upstream_models_mismatch"),
    (lambda f: f.update(family="gpt"), "upstream_family_mismatch"),
], ids=["unobserved-model", "family-not-on-source"])
def test_an_upstream_that_is_not_a_subset_is_rejected(mutate, code: str) -> None:
    profile = copy.deepcopy(_load(MIXED)[1])
    mutate(profile["gateways"][0]["upstreams"][0]["model_families"][0])
    with pytest.raises(VALIDATOR.ProfileRejected) as info:
        VALIDATOR.validate_profile(profile)
    assert info.value.code == code


def test_a_service_less_upstream_fronts_only_the_models_it_lists() -> None:
    _, profile, prefs = (copy.deepcopy(d) for d in _load(MIXED))
    del profile["gateways"][0]["upstreams"][0]["source_service"]
    rows = DESIGN.build_plan(profile, prefs)["rows"]
    assert {r["model_id"]: r["fronted_by"] for r in rows} == {"claude-haiku-4-5": ["openrouter"], "claude-sonnet-5": []}


# --------------------------------------------------------------------------- hosts

def _run(tmp_path: Path, initiated_by: str | None) -> Path:
    run = tmp_path / "bma-1201-1200"
    run.mkdir()
    for f in (FIXTURES / "bma-estimate-measured").iterdir():
        shutil.copy(f, run / f.name)
    doc = {"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-12-01T12:00:00Z", "current_phase": "complete",
           "phases": dict.fromkeys(("discover", "clarify", "design", "estimate"), "completed")}
    if initiated_by is not None:
        doc["initiated_by"] = initiated_by
    (run / ".phase-status.json").write_text(json.dumps(doc))
    return run


@pytest.mark.parametrize("initiated_by", [None, "GCP_TO_AWS", "AZURE_TO_AWS", "AGENT_ADVISOR", "HEROKU_TO_AWS"])
def test_supported_hosts_and_direct_runs_are_ready(initiated_by, tmp_path: Path) -> None:
    assert READY.check(_run(tmp_path, initiated_by), "estimate")["initiated_by"] == initiated_by


@pytest.mark.parametrize("initiated_by", ["HEROKU_TO_AWS", "SOME_OTHER_HOST"])
@pytest.mark.parametrize("through", ["discover", "estimate", "generate"])
def test_a_pending_or_unknown_host_is_not_supported(initiated_by: str, through: str, tmp_path: Path, monkeypatch) -> None:
    catalog = copy.deepcopy(READER.load())
    next(h for h in catalog["hosts"] if h["initiated_by"] == "HEROKU_TO_AWS").update(status="pending", entry=None)
    monkeypatch.setattr(READY.catalog_reader, "load", lambda *args, **kwargs: catalog)
    with pytest.raises(READY.NotReady) as info:
        READY.check(_run(tmp_path, initiated_by), through)
    assert info.value.reason == "host_not_supported" and initiated_by in info.value.detail


def test_every_implemented_combined_host_ships_its_initiated_by_in_its_entry() -> None:
    for host in READER.load()["hosts"]:
        if host["mode"] == "combined" and host["status"] == "implemented":
            text = (PLUGIN_ROOT / "skills" / host["skill"] / host["entry"]).read_text(encoding="utf-8")
            assert f'INITIATED_BY = "{host["initiated_by"]}"' in text, host["skill"]


def test_the_validator_summary_names_the_gateway_per_model() -> None:
    summary = VALIDATOR.validate_profile(_load(MIXED)[1])["ai_sources"][0]
    assert summary["via_gateways"] == ["openrouter"]
    assert {m["model"]: m["via_gateways"] for m in summary["models"]} == {"claude-haiku-4-5": ["openrouter"], "claude-sonnet-5": []}


def test_the_catalog_check_command_prints_json(tmp_path: Path) -> None:
    import subprocess
    out = subprocess.run([sys.executable, str(BMA / "scripts" / "capability_catalog.py")], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0 and json.loads(out.stdout) == {"ok": True}


def test_two_sources_with_one_service_and_model_get_distinct_fallback_ids() -> None:
    design, profile, prefs = (copy.deepcopy(d) for d in _load(FIXTURES / "bma-design-v10-profile"))
    alias = _source("openai_alias", "openai_api", {"gpt-4o": "gpt"})
    profile["ai_sources"].append(alias)
    design["metadata"]["ai_sources"] = profile["ai_sources"]
    plan = DESIGN.build_plan(profile, prefs)
    assert [r["workload_id"] for r in plan["rows"]] == ["openai_api.gpt-4o.openai"]
    assert plan["capability_gaps"][0]["workload_ids"] == ["openai_api.gpt-4o.openai_alias"]
    assert {e["code"] for e in DESIGN.check_design(design, profile, prefs)["errors"]} == {"design_blocks_mismatch"}
    design["design_blocks"][0]["workload_id"] = "openai_api.gpt-4o.openai"
    for row in design["ai_architecture"]["bedrock_models"]:
        row["endpoint_assumption"] = row["endpoint_assumption"].replace("openai_api.gpt-4o", "openai_api.gpt-4o.openai")
    design["design_blocks"][0]["confidence_warning"] = "openai_api.gpt-4o.openai: " + design["design_blocks"][0]["confidence_warning"].split(": ", 1)[1]
    assert DESIGN.check_design(design, profile, prefs)["ok"] is True


def test_a_gateway_gap_names_only_workloads_that_stay_designed() -> None:
    claude = _source("anthropic", "anthropic_api", {"claude-haiku-4-5": "claude"})
    gateway = {"product": "litellm", "type": "llm_router", "upstream_evidence": "observed", "upstreams": [
        {"provider": "anthropic", "source_service": "anthropic_api",
         "model_families": [{"family": "claude", "model_evidence": "observed", "models": ["claude-haiku-4-5"]}]},
        {"provider": "mistral", "source_service": "mistral_api",
         "model_families": [{"family": "mistral", "model_evidence": "observed", "models": ["mistral-large-latest"]}]}]}
    plan = _plan(_profile(claude, MISTRAL, gateways=[gateway]))
    assert [r["workload_id"] for r in plan["rows"]] == ["anthropic_api.claude-haiku-4-5"]
    by_kind = {g["kind"]: g["workload_ids"] for g in plan["capability_gaps"]}
    assert by_kind == {"provider_not_in_catalog": ["mistral_api.mistral-large-latest"],
                       "gateway_not_supported": ["anthropic_api.claude-haiku-4-5"]}


def test_the_report_lists_every_gap_and_says_whether_a_designed_row_sits_behind_a_gateway() -> None:
    report = _module("bma_capability_report", "report-ai.py")
    design = {"ai_architecture": {"bedrock_models": []}, "regional_warnings": [], "multi_model_warnings": []}
    gaps = [{"kind": "provider_not_in_catalog", "provider": "mistral", "source_service": "mistral_api", "models": ["mistral-large"],
             "gateway": None, "detail": "mistral is not a provider this assessment designs", "workload_ids": ["w1"]},
            {"kind": "gateway_not_supported", "provider": None, "source_service": None, "models": [], "gateway": "litellm",
             "detail": "litellm is not a gateway this assessment routes", "workload_ids": []}]
    html = report.render_risks({"data": {"aws-design-ai.json": design}, "capability_gaps": gaps})
    assert "Not designed: mistral-large" in html and "no designed workload sits behind it" in html and "litellm" in html
    gaps[1]["workload_ids"] = ["w2"]
    html = report.render_risks({"data": {"aws-design-ai.json": design}, "capability_gaps": gaps})
    assert "the models behind it were designed, but move the litellm setup by hand" in html


def test_the_report_records_the_catalog_it_rendered_gaps_from(tmp_path: Path) -> None:
    import hashlib
    report = _module("bma_capability_report_inputs", "report-ai.py")
    run = tmp_path / "bma-1201-1300"
    run.mkdir()
    for f in (FIXTURES / "bma-estimate-measured").iterdir():
        shutil.copy(f, run / f.name)
    (run / ".phase-status.json").write_text(json.dumps({"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-12-01T13:00:00Z",
                                                       "current_phase": "complete", "phases": dict.fromkeys(("discover", "clarify", "design", "estimate"), "completed")}))
    assert report.gather(run)["inputs"]["ai-capability-catalog.json"] == hashlib.sha256(CATALOG.read_bytes()).hexdigest()


def test_a_catalog_that_disappears_during_the_report_is_a_named_error(tmp_path: Path, monkeypatch) -> None:
    report = _module("bma_capability_report_race", "report-ai.py")
    run = tmp_path / "bma-1201-1400"
    run.mkdir()
    for f in (FIXTURES / "bma-estimate-measured").iterdir():
        shutil.copy(f, run / f.name)
    (run / ".phase-status.json").write_text(json.dumps({"migration_id": run.name, "run_id": RUN_ID, "last_updated": "2026-12-01T14:00:00Z",
                                                       "current_phase": "complete", "phases": dict.fromkeys(("discover", "clarify", "design", "estimate"), "completed")}))

    class Vanishing:
        name, reads = CATALOG.name, []

        def read_bytes(self):
            self.reads.append(1)
            if len(self.reads) > 1:
                raise FileNotFoundError(2, "No such file or directory")
            return CATALOG.read_bytes()

    monkeypatch.setattr(report.readiness.catalog_reader, "CATALOG_PATH", Vanishing())
    with pytest.raises(report.ReportError) as info:
        report.gather(run)
    assert info.value.code == "catalog_invalid"
