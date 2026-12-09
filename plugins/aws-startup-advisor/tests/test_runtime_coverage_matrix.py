"""Representative runtime coverage for #389: each pairwise run goes through the real host handoff, engine phases, integration check and report.

Runs in ``runs`` start from a profile the harness builds. Runs in ``scan_runs`` start from the profile Discover's code scan writes for a
committed repository. The scan itself is an agent following discover-app-code.md, so no offline test runs it.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import combined_run_harness as h  # noqa: E402

RUNS = h.MATRIX["runs"]
SCANS = h.MATRIX["scan_runs"]
COMBINED = [name for name, spec in RUNS.items() if spec["host"] and (spec["direct"] or spec["openrouter"])]
INFRA_ONLY = [name for name, spec in RUNS.items() if spec["host"] and not spec["direct"] and not spec["openrouter"]]
OUT = "integration-validation.json"


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> dict:
    done: dict[str, dict] = {}

    def get(name: str) -> dict:
        if name not in done:
            parent = tmp_path_factory.mktemp(name)
            declined = ()
            if name in SCANS:
                host, profile = SCANS[name]["host"], h.scan_profile(SCANS[name]["fixture"])
                declined = tuple(SCANS[name].get("declined_signals", ()))
            else:
                spec = RUNS[name]
                host, profile = spec["host"], h.build_profile(spec) if spec["direct"] or spec["openrouter"] else None
            done[name] = h.direct_run(parent, profile, declined) if host is None else h.combined_run(parent, host, profile, declined=declined)
        return done[name]
    return get


def _expected(spec: dict) -> set[tuple[str, str, str]]:
    return {(p, s, m) for p, s, _, models in spec["direct"] + spec["openrouter"] for m in models}


def _reached(gen: dict) -> set[tuple[str, str, str]]:
    return {(e["provider"], e["source_service"], m["model"]) for e in gen["artifacts_by_source"] for m in e["models"] if m["generated_files"]}


def _route_files_by_model(gen: dict, routes: list[dict]) -> dict[tuple[str, str, str], set[str]]:
    route_files = {f for r in routes for f in r["files"]}
    return {(e["provider"], e["source_service"], m["model"]): set(m["generated_files"]) & route_files
            for e in gen["artifacts_by_source"] for m in e["models"]}


def _own_route_files(routes: list[dict], key: tuple[str, str, str]) -> set[str]:
    provider, service, model = key
    (route,) = [r for r in routes if r["source_model_id"] == model and {"provider": provider, "source_service": service} in r["sources"]]
    return set(route["files"])


def _routes(steps: dict) -> dict[str, dict]:
    return {r["source_model_id"]: r for r in steps["generate_plan"]["routes"]}


def test_the_matrix_covers_every_pair_the_issue_names() -> None:
    pairs = {(spec["host"], "direct", p) for spec in RUNS.values() for p, *_ in spec["direct"]}
    pairs |= {(spec["host"], "openrouter", p) for spec in RUNS.values() for p, *_ in spec["openrouter"]}
    required = {(None, "direct", "anthropic"), ("heroku-to-aws", "direct", "google"), ("heroku-to-aws", "direct", "openai"),
                ("heroku-to-aws", "direct", "anthropic"), ("gcp-to-aws", "direct", "anthropic"), ("azure-to-aws", "direct", "anthropic"),
                ("heroku-to-aws", "openrouter", "anthropic"),
                ("gcp-to-aws", "openrouter", "anthropic"), ("azure-to-aws", "openrouter", "openai")}
    assert required <= pairs
    assert {RUNS[name]["host"] for name in INFRA_ONLY} == set(h.INITIATED_BY)
    assert any(len({p for p, *_ in spec["direct"]}) > 2 for spec in RUNS.values())
    scanned = {(spec["host"], s["provider"]) for spec in SCANS.values() for s in h.scan_profile(spec["fixture"])["ai_sources"]}
    assert {(None, "openai"), (None, "google"), ("gcp-to-aws", "anthropic"), ("azure-to-aws", "anthropic")} <= scanned
    assert {spec["host"] for spec in SCANS.values()} == {None, *h.INITIATED_BY}
    multi = [spec["openrouter"] for spec in RUNS.values() if len({p for p, *_ in spec["openrouter"]}) > 2]
    assert multi and any(len(models) > 1 for *_, models in multi[0])


CACHE = (h.SKILLS / "bedrock-migration-assessment" / "references" / "vendored" / "ai" / "bedrock-pricing-cache.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("source", sorted(h.MATRIX["targets"]))
def test_every_stand_in_target_is_an_active_pricing_cache_row(source: str) -> None:
    base = re.sub(r"^(us|eu|apac|global)\.", "", h.MATRIX["targets"][source]["aws_model_id"])
    rows = [line for line in CACHE.splitlines() if f"| {base} " in line]
    assert rows and all(re.search(r"\|\s*active\b", line) for line in rows), base


SOURCE_PRICES = (h.SKILLS / "bedrock-migration-assessment" / "references" / "vendored" / "ai" / "source-provider-pricing.md").read_text(encoding="utf-8")


def _priced(source: str) -> list[tuple[str | None, dict]]:
    """Each source service a target is priced for: its default, then every by_service override."""
    target = h.MATRIX["targets"][source]
    return [(None, target), *((service, {**target, **override}) for service, override in target.get("by_service", {}).items())]
def _price_cases() -> list[tuple[str, str | None]]:
    return [(source, service) for source in sorted(h.MATRIX["targets"]) for service, _ in _priced(source)]
@pytest.mark.parametrize(("source", "service"), _price_cases())
def test_every_stand_in_source_price_is_the_published_source_rate(source: str, service: str | None) -> None:
    target = dict(_priced(source))[service]
    table = [[c.strip() for c in line.split("|")[1:4]] for line in SOURCE_PRICES.splitlines() if line.startswith("|")]
    if target["source_pricing_row"] is None:
        assert source not in {cells[0].lower().replace(" ", "-") for cells in table}, "the list Design reads has a row for this model"
        published = "unverified"
    else:
        ((rate_in, rate_out),) = [cells[1:] for cells in table if cells[0] == target["source_pricing_row"]]
        published = "unverified" if "_unverified_" in (rate_in, rate_out) else f"{rate_in}/{rate_out} per 1M tokens"
    assert target["source_provider_price"] == published
def _all_scanned_workloads() -> list[tuple[str, str, str]]:
    return sorted({(w["workload_id"], w["source_service"], w["model"]) for spec in SCANS.values() for w in h.scan_profile(spec["fixture"])["workloads"]})
def test_a_scanned_vertex_ai_gemini_2_5_workload_is_priced_at_the_named_replacement_never_the_retired_row() -> None:
    """source-provider-pricing.md "Gemini 2.5 retirement": a Vertex AI workload on any 2.5 model is estimated against Google's replacement, never the 2.5 row."""
    vertex = [(sid, model) for sid, service, model in _all_scanned_workloads() if service == "vertex_ai" and model.startswith("gemini-2.5")]
    assert vertex, "no scan run exercises a Vertex AI 2.5 model"
    retired = {cells[0] for line in SOURCE_PRICES.splitlines() if line.startswith("|") for cells in [[c.strip() for c in line.split("|")[1:]]]
               if cells[0].startswith("Gemini 2.5") and "Vertex AI 2026-10-20" in line}
    assert "Gemini 2.5 Pro" in retired and "Gemini 2.5 Flash" in retired
    for _, model in vertex:
        priced = dict(_priced(model))
        price = priced.get("vertex_ai", priced[None])
        assert price["source_pricing_row"] not in retired, model
        assert price["source_provider_price"] == "0.75/3.75 per 1M tokens", model
def test_the_vertex_ai_gemini_price_reaches_the_design_row_while_the_developer_api_row_keeps_its_own(runs) -> None:
    rows = {(r["source_model_id"]): r for r in h.read(runs("ai-only-gemini-scan")["bma_dir"] / "aws-design-ai.json")["ai_architecture"]["bedrock_models"]}
    assert rows["gemini-2.5-pro"]["source_provider_price"] == "0.75/3.75 per 1M tokens"
    assert rows["gemini-2.5-flash"]["source_provider_price"] == "0.30/2.50 per 1M tokens"
@pytest.mark.parametrize("vertex_first", [False, True])
def test_one_model_scanned_through_two_services_with_different_source_prices_fails_the_stand_in(runs, tmp_path: Path, vertex_first: bool) -> None:
    """Design allows one row per model and target, so the stand-in refuses to pick one service's price for gemini-2.5-pro, in either workload order."""
    bma = tmp_path / "bma"
    shutil.copytree(runs("ai-only-gemini-scan")["bma_dir"], bma)
    profile = h.read(bma / "ai-workload-profile.json")
    api_source, vertex_source = profile["ai_sources"]
    api_source["models"], api_source["model_observations"] = ["gemini-2.5-pro"], [dict(vertex_source["model_observations"][0])]
    api_work, vertex_work = profile["workloads"]
    api_work.update(workload_id="gemini_api.gemini-2.5-pro.genai.models.generate_content.plain", model="gemini-2.5-pro")
    profile["ai_sources"] = [vertex_source, api_source] if vertex_first else [api_source, vertex_source]
    profile["workloads"] = [vertex_work, api_work] if vertex_first else [api_work, vertex_work]
    h.dump(bma / "ai-workload-profile.json", profile)
    with pytest.raises(h.StepFailed, match=r"gemini-2.5-pro is called through services with different source prices \((?:.*1\.25/10\.00.*0\.75/3\.75|.*0\.75/3\.75.*1\.25/10\.00)"):
        h.design(bma)
def test_ai_only_direct_anthropic_runs_in_the_engines_direct_mode(runs) -> None:
    steps = runs("ai-only-anthropic")
    assert steps["readiness"]["initiated_by"] is None and steps["readiness"]["through"] == "generate"
    assert steps["design_plan"]["capability_gaps"] == []
    assert [(r["model_id"], r["fronted_by"]) for r in steps["design_plan"]["rows"]] == [("claude-sonnet-5", [])]
    assert "appendix-ai" in steps["report_check"]["sections"]
    assert not list(steps["bma_dir"].parent.glob("[0-9]*-[0-9]*"))


@pytest.mark.parametrize("name", INFRA_ONLY)
def test_an_infra_only_run_writes_no_ai_track_and_a_valid_report(name: str, runs) -> None:
    steps = runs(name)
    host_dir = steps["host_dir"]
    assert steps["route"]["route"] == "no_ai"
    assert steps["integration"]["mode"] == "infra_only" and steps["integration"]["written"] is None
    assert steps["report"]["report"] == "unchanged"
    assert not (host_dir / OUT).exists() and not (host_dir / "ai-handoff.json").exists() and not (host_dir / "ai-migration").exists()
    assert not list(host_dir.parent.glob("bma-*"))
    result = h.validate_report(host_dir, RUNS[name]["host"])
    assert result.returncode == 0, result.stderr


def test_a_stale_integration_file_in_an_infra_only_run_is_removed(runs) -> None:
    host_dir = runs("heroku-infra-only")["host_dir"]
    shutil.copy(runs("heroku-anthropic")["host_dir"] / OUT, host_dir / OUT)
    out = h.ok(h.INTEGRATION, "write", host_dir, "--host", "heroku-to-aws")
    assert out["mode"] == "infra_only" and out["removed"] is True and not (host_dir / OUT).exists()


@pytest.mark.parametrize("name", COMBINED)
def test_each_combined_run_passes_one_shared_handoff_integration_check_and_report(name: str, runs) -> None:
    spec, steps = RUNS[name], runs(name)
    host, host_dir, bma = spec["host"], steps["host_dir"], steps["bma_dir"]
    assert steps["probe"]["status"] == "present" and steps["route"]["route"] == "delegate"
    assert steps["catalog"] == {"ok": True} and steps["design_plan"]["capability_gaps"] == []
    assert steps["readiness"]["initiated_by"] == h.INITIATED_BY[host]
    assert [p.name for p in host_dir.parent.iterdir() if p.is_dir()] in ([host_dir.name, bma.name], [bma.name, host_dir.name])
    record = h.read(host_dir / "ai-handoff.json")
    assert record["status"] == "assessment_completed" and record["through"] == "generate" and record["assessment_dir"] == bma.name
    for rel, digest in record["artifacts"].items():
        if rel != "preferences.json":
            assert h.sha(host_dir / rel) == digest == h.sha(bma / rel), rel
    assert steps["integration"]["verdict"] == "passed" and steps["integration"]["failures"] == []
    doc = h.read(host_dir / OUT)
    assert doc["run_id"] == h.HOST_RUN_ID and doc["verdict"] == "passed"
    html = (host_dir / "migration-report.html").read_text(encoding="utf-8")
    assert html.count('<section id="integration-validation"') == 1 and f'data-source-sha256="{h.sha(host_dir / OUT)}"' in html
    result = h.validate_report(host_dir, host)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name", COMBINED)
def test_every_source_model_reaches_a_design_row_an_estimate_and_a_generated_file(name: str, runs) -> None:
    spec, steps = RUNS[name], runs(name)
    host_dir = steps["host_dir"]
    expected = _expected(spec)
    design = h.read(host_dir / "aws-design-ai.json")
    estimate = h.read(host_dir / "estimation-ai.json")
    assert {(r["provider"], r["source_service"], r["model_id"]) for r in steps["design_plan"]["rows"]} == expected
    assert {b["model_id"] for b in design["design_blocks"]} == {m for _, _, m in expected}
    assert {(e["provider"], e["source_service"], m["model"]) for e in estimate["cost_by_source"] for m in e["models"]} == expected
    assert {c["model"] for c in estimate["model_comparison"]} == {h.MATRIX["targets"][m]["aws_model_id"] for _, _, m in expected}
    gen = h.read(host_dir / "generation-ai.json")
    assert _reached(gen) == expected
    routes = steps["generate_plan"]["routes"]
    linked = _route_files_by_model(gen, routes)
    assert {key: _own_route_files(routes, key) for key in expected} == linked
    for route in routes:
        for rel in route["files"]:
            assert (host_dir / rel).is_file(), rel


@pytest.mark.parametrize(("name", "provider", "path", "api"), [
    ("heroku-gemini", "google", "converse", "converse"),
    ("heroku-openai", "openai", "runtime_openai_cris", "chat_completions"),
    ("heroku-anthropic", "anthropic", "runtime_messages", "messages"),
])
def test_heroku_composes_with_each_direct_provider(name: str, provider: str, path: str, api: str, runs) -> None:
    steps = runs(name)
    (route,) = steps["generate_plan"]["routes"]
    assert route["sources"][0]["provider"] == provider and route["fronted_by"] == []
    assert (route["migration_path"], route["required_client_api"]) == (path, api)
    assert h.read(steps["bma_dir"] / "host-answers.json")["host_skill"] == "heroku-to-aws"


def test_one_openrouter_gateway_keeps_every_upstream_provider_family_and_model(runs) -> None:
    spec, steps = RUNS["heroku-openrouter-multi"], runs("heroku-openrouter-multi")
    rows = steps["design_plan"]["rows"]
    assert len(rows) == len(_expected(spec)) == 4
    assert all(r["fronted_by"] == ["openrouter"] for r in rows)
    assert {r["provider"] for r in rows} == {"anthropic", "google", "openai"}
    assert sorted(r["model_id"] for r in rows if r["provider"] == "anthropic") == ["claude-haiku-4-5", "claude-sonnet-5"]
    routes = _routes(steps)
    assert len({r["route_id"] for r in routes.values()}) == 4 and all(r["fronted_by"] == ["openrouter"] for r in routes.values())
    assert {m: routes[m]["aws_model_id"] for m in routes} == {m: h.MATRIX["targets"][m]["aws_model_id"] for m in routes}
    profile = h.read(steps["host_dir"] / "ai-workload-profile.neutral.json")
    (gateway,) = profile["gateways"]
    assert [(u["provider"], u["model_families"][0]["models"]) for u in gateway["upstreams"]] == [(p, m) for p, _, _, m in spec["openrouter"]]


def test_direct_anthropic_and_anthropic_behind_openrouter_stay_separate_routes(runs) -> None:
    steps = runs("gcp-anthropic-and-openrouter")
    assert {r["model_id"]: r["fronted_by"] for r in steps["design_plan"]["rows"]} == {"claude-sonnet-5": [], "claude-haiku-4-5": ["openrouter"]}
    routes = _routes(steps)
    assert routes["claude-sonnet-5"]["fronted_by"] == [] and routes["claude-haiku-4-5"]["fronted_by"] == ["openrouter"]
    assert routes["claude-sonnet-5"]["route_id"] != routes["claude-haiku-4-5"]["route_id"]
    gen = h.read(steps["host_dir"] / "generation-ai.json")
    (entry,) = gen["artifacts_by_source"]
    files = {m["model"]: set(m["generated_files"]) for m in entry["models"]}
    assert routes["claude-sonnet-5"]["files"][0] in files["claude-sonnet-5"] - files["claude-haiku-4-5"]
    assert routes["claude-haiku-4-5"]["files"][0] in files["claude-haiku-4-5"] - files["claude-sonnet-5"]


def _recopy(host_dir: Path, rel: str, edit) -> None:
    data = h.read(host_dir / rel)
    edit(data)
    h.dump(host_dir / rel, data)
    record = h.read(host_dir / "ai-handoff.json")
    record["artifacts"][rel] = h.sha(host_dir / rel)
    h.dump(host_dir / "ai-handoff.json", record)


def test_dropping_one_upstream_model_from_generate_fails_only_that_model(runs, tmp_path: Path) -> None:
    host_dir = tmp_path / "1204-0855"
    shutil.copytree(runs("heroku-openrouter-multi")["host_dir"], host_dir)

    def drop(gen: dict) -> None:
        gen["artifacts_by_source"] = [e for e in gen["artifacts_by_source"] if e["provider"] != "google"]
    _recopy(host_dir, "generation-ai.json", drop)
    code, out = h.run_script(h.INTEGRATION, "write", host_dir, "--host", "heroku-to-aws")
    assert code == 1 and out["verdict"] == "failed"
    assert [(f["reason"], f["detail"]) for f in out["failures"]] == [("ai_source_dropped", "google/gemini_api/gemini-3.8-flash")]


def test_the_report_validator_fails_when_the_integration_section_is_removed(runs, tmp_path: Path) -> None:
    host_dir = tmp_path / "1204-0855"
    shutil.copytree(runs("azure-anthropic-and-openrouter-openai")["host_dir"], host_dir)
    report = host_dir / "migration-report.html"
    text = report.read_text(encoding="utf-8")
    report.write_text(re.sub(r'<section id="integration-validation".*?</section>\n?', "", text, flags=re.S), encoding="utf-8")
    result = h.validate_report(host_dir, "azure-to-aws")
    assert result.returncode == 1 and "integration-validation" in result.stderr
    assert h.ok(h.INTEGRATION, "report", host_dir)["report"] == "spliced"
    assert h.validate_report(host_dir, "azure-to-aws").returncode == 0


AI_BLOCK = re.compile(r'<div class="bma-ai-sections"[^>]*>\n(.*?)\n</div>\n?', re.S)


def _builder():
    spec = importlib.util.spec_from_file_location("bma_report_ai_matrix", h.BMA / "report-ai.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize("name", COMBINED)
def test_each_combined_report_holds_the_ai_tables_the_assessment_builder_renders(runs, name: str) -> None:
    steps = runs(name)
    host_dir = steps["host_dir"]
    assert steps["ai_section"]["state"] in ("inserted", "replaced"), steps["ai_section"]
    (body,) = AI_BLOCK.findall((host_dir / "migration-report.html").read_text(encoding="utf-8"))
    data = {file: json.loads((host_dir / file).read_text(encoding="utf-8")) for file in ("aws-design-ai.json", "estimation-ai.json")}
    assert body == _builder().ai_body({"data": data})


@pytest.mark.parametrize("name", COMBINED)
def test_each_combined_report_holds_the_ai_risks_group_and_the_ai_glossary_terms_and_passes_the_validator(runs, name: str) -> None:
    steps = runs(name)
    host_dir, builder = steps["host_dir"], _builder()
    text = (host_dir / "migration-report.html").read_text(encoding="utf-8")
    assert [steps["ai_section"]["blocks"][kind]["state"] for kind in ("risks", "glossary")] == ["written", "written"], steps["ai_section"]
    assert [len(builder.KIND_BLOCK[kind].findall(text)) for kind in ("appendix", "risks", "glossary")] == [1, 1, 1]
    data = {file: json.loads((host_dir / file).read_text(encoding="utf-8")) for file in ("aws-design-ai.json", "generation-ai.json")}
    risks = text.split('<div class="bma-ai-risks"', 1)[1].split(">\n", 1)[1].split("\n</div>", 1)[0]
    assert risks == builder.host_risks({"data": data})
    terms = steps["ai_section"]["blocks"]["glossary"]["terms"]
    assert "Amazon Bedrock" in terms and set(terms) <= {term for term, _ in builder.GLOSSARY}
    glossary = text.split('<div class="bma-ai-glossary"', 1)[1].split(">\n", 1)[1].split("\n</div>", 1)[0]
    assert glossary == builder.glossary_table("AI terms used in this report", [row for row in builder.GLOSSARY if row[0] in terms])
    result = h.validate_report(host_dir, RUNS[name]["host"])
    assert result.returncode == 0 and "REPORT_OK" in result.stdout, result.stdout + result.stderr


def test_the_report_validator_fails_when_the_ai_appendix_block_is_removed(runs, tmp_path: Path) -> None:
    host_dir = tmp_path / "1204-0855"
    shutil.copytree(runs("gcp-anthropic-and-openrouter")["host_dir"], host_dir)
    report = host_dir / "migration-report.html"
    text = report.read_text(encoding="utf-8")
    report.write_text(AI_BLOCK.sub("", text), encoding="utf-8")
    result = h.validate_report(host_dir, "gcp-to-aws")
    assert result.returncode == 1 and "AI appendix must hold exactly one block" in result.stderr, result.stderr
    assert h.ok(h.BMA / "report-ai.py", "host-section", host_dir)["state"] == "replaced"  # the risks and glossary blocks were still there
    assert report.read_text(encoding="utf-8") == text and h.validate_report(host_dir, "gcp-to-aws").returncode == 0


MISTRAL = ["mistral", "mistral_api", "mistral", ["mistral-large-3"]]


def test_an_unsupported_provider_is_a_capability_gap_and_claude_is_still_designed(tmp_path: Path) -> None:
    profile = h.build_profile({"direct": [RUNS["ai-only-anthropic"]["direct"][0], MISTRAL], "openrouter": []})
    steps = h.direct_run(tmp_path, profile)
    (gap,) = steps["design_plan"]["capability_gaps"]
    assert (gap["provider"], gap["kind"], gap["workload_ids"]) == ("mistral", "provider_not_in_catalog", ["mistral_api.mistral-large-3"])
    assert [r["model_id"] for r in steps["design_plan"]["rows"]] == ["claude-sonnet-5"]
    assert "mistral" in (steps["bma_dir"] / "migration-report.html").read_text(encoding="utf-8").lower()


def test_a_combined_run_with_a_capability_gap_still_passes_integration(tmp_path: Path) -> None:
    profile = h.build_profile({"direct": [RUNS["heroku-anthropic"]["direct"][0], MISTRAL], "openrouter": []})
    steps = h.combined_run(tmp_path, "heroku-to-aws", profile, integrate=False)
    code, out = h.run_script(h.INTEGRATION, "write", steps["host_dir"], "--host", "heroku-to-aws")
    assert code == 0 and out["verdict"] == "passed", out


def test_the_design_check_rejects_a_stand_in_block_that_does_not_match_the_plan(runs, tmp_path: Path) -> None:
    bma = runs("heroku-openai")["bma_dir"]
    for name in ("ai-workload-profile.json", "preferences.json", "aws-design-ai.json"):
        shutil.copy(bma / name, tmp_path / name)
    design = h.read(tmp_path / "aws-design-ai.json")
    design["design_blocks"][0]["model_id"] = "gpt-4o"
    h.dump(tmp_path / "aws-design-ai.json", design)
    code, out = h.run_script(h.BMA / "design-ai.py", "check", tmp_path)
    assert code == 1 and "design_block_field" in {e["code"] for e in out["errors"]}


def test_three_direct_providers_in_one_run_each_keep_their_own_direct_route(runs) -> None:
    spec, steps = RUNS["heroku-direct-three-providers"], runs("heroku-direct-three-providers")
    rows = steps["design_plan"]["rows"]
    assert {(r["provider"], r["source_service"], r["model_id"]) for r in rows} == _expected(spec) and len(rows) == 4
    assert {r["provider"] for r in rows} == {"anthropic", "google", "openai"} and all(r["fronted_by"] == [] for r in rows)
    routes = _routes(steps)
    assert len({r["route_id"] for r in routes.values()}) == 4 and all(r["fronted_by"] == [] for r in routes.values())
    assert h.read(steps["host_dir"] / "ai-workload-profile.neutral.json")["gateways"] == []


# --------------------------------------------------------------------------- runs that start from a scanned repository

def _scan(name: str) -> dict:
    return h.scan_profile(SCANS[name]["fixture"])


def _artifacts(steps: dict) -> Path:
    return steps.get("host_dir") or steps["bma_dir"]


@pytest.mark.parametrize("name", sorted(SCANS))
def test_each_scan_run_starts_from_a_valid_scan_profile_whose_call_sites_are_real_lines(name: str) -> None:
    fixture = h.FIXTURES / SCANS[name]["fixture"]
    profile = _scan(name)
    assert profile["schema_version"] == "1.2" and profile["workloads"]
    assert h.ok(h.BMA / "validate-ai-profile.py", fixture / "ai-workload-profile.json")["ok"] is True
    for workload in profile["workloads"]:
        assert workload["call_sites"], workload["workload_id"]
        for site in workload["call_sites"]:
            lines = (fixture / "repo" / site["file"]).read_text(encoding="utf-8").splitlines()
            assert lines[site["line"] - 1].strip(), site


@pytest.mark.parametrize("name", sorted(SCANS))
def test_every_scanned_workload_reaches_a_design_row_a_route_and_a_generated_file(name: str, runs) -> None:
    steps, profile = runs(name), _scan(name)
    workloads = profile["workloads"]
    rows = steps["design_plan"]["rows"]
    assert steps["design_plan"]["capability_gaps"] == [] and steps["readiness"]["through"] == "generate"
    assert [(r["workload_id"], r["provider"], r["source_service"], r["model_id"]) for r in rows] == \
        [(w["workload_id"], w["provider"], w["source_service"], w["model"]) for w in workloads]
    assert [r["fronted_by"] for r in rows] == [[w["gateway"]] if w.get("gateway") else [] for w in workloads]
    routes = steps["generate_plan"]["routes"]
    assert sorted(w for r in routes for w in r["workload_ids"]) == sorted(w["workload_id"] for w in workloads)
    root = _artifacts(steps)
    assert _reached(h.read(root / "generation-ai.json")) == {(w["provider"], w["source_service"], w["model"]) for w in workloads}
    for route in routes:
        assert route["files"]
        for rel in route["files"]:
            assert (root / rel).is_file(), rel


@pytest.mark.parametrize(("name", "providers"), [("ai-only-openai-scan", {"openai"}), ("ai-only-gemini-scan", {"google"})])
def test_a_scanned_openai_or_gemini_repository_runs_ai_only_with_no_infrastructure_input(name: str, providers: set, runs) -> None:
    steps = runs(name)
    assert steps["readiness"]["initiated_by"] is None and steps["readiness"]["ready"] is True
    assert {r["provider"] for r in steps["design_plan"]["rows"]} == providers
    assert "appendix-ai" in steps["report_check"]["sections"]
    assert [p.name for p in steps["bma_dir"].parent.iterdir()] == [steps["bma_dir"].name]


def test_one_scanned_model_called_through_two_apis_keeps_one_route_per_api(runs) -> None:
    routes = runs("ai-only-openai-scan")["generate_plan"]["routes"]
    assert sorted((r["source_model_id"], r["required_client_api"]) for r in routes) == [("gpt-4o", "chat_completions"), ("gpt-4o", "responses")]


def test_a_scanned_provider_run_feature_flows_through_clarify_and_design_to_a_mantle_route_per_api(runs) -> None:
    steps = runs("ai-only-openai-scan")
    bma, signals = steps["bma_dir"], _scan("ai-only-openai-scan")["mantle_signals"]
    q105 = h.read(bma / "preferences.json")["ai_constraints"]["mantle_requirements"]
    kept = [s for s in signals if s["selector"] == "projects"]
    assert q105["chosen_by"] == "user" and [(e["selector"], e["source"], e["evidence"]) for e in q105["value"]] == \
        [(s["selector"], "detected", s["evidence"][0]["detail"]) for s in kept]
    rows = h.read(bma / "aws-design-ai.json")["ai_architecture"]["bedrock_models"]
    assert sorted((r["migration_path"], r["required_client_api"], r["mantle_selector"], r["mantle_requirement"]["source"]) for r in rows) == \
        [("mantle_openai_chat", "chat_completions", "projects", "detected"), ("mantle_openai_responses", "responses", "projects", "detected")]
    assert all("endpoint_assumption" not in r for r in rows)
    assert sorted((r["route_id"].split("__")[1], r["required_client_api"]) for r in steps["generate_plan"]["routes"]) == \
        [("mantle-openai-chat", "chat_completions"), ("mantle-openai-responses", "responses")]
def test_every_declined_signal_is_one_the_scan_detected() -> None:
    for spec in SCANS.values():
        detected = {s["selector"] for s in h.scan_profile(spec["fixture"]).get("mantle_signals", [])}
        assert set(spec.get("declined_signals", ())) <= detected
def test_a_scanned_profile_without_provider_run_features_keeps_the_skipped_default(runs) -> None:
    q105 = h.read(runs("ai-only-gemini-scan")["bma_dir"] / "preferences.json")["ai_constraints"]["mantle_requirements"]
    assert q105["chosen_by"] == "default" and q105["value"] == [{"workload_id": "*", "selector": "none", "source": "none"}]
@pytest.mark.parametrize("name", sorted(SCANS))
def test_design_lists_the_files_the_scan_found_and_names_the_openrouter_path_only_for_a_gateway_call(name: str, runs) -> None:
    steps, profile = runs(name), _scan(name)
    root = _artifacts(steps)
    migration = h.read(root / "aws-design-ai.json")["ai_architecture"]["code_migration"]
    assert migration["files_to_modify"] == list(dict.fromkeys(c["file"] for w in profile["workloads"] for c in w["call_sites"]))
    fronted = any(w.get("gateway") == "openrouter" for w in profile["workloads"])
    assert ("openrouter_path" in migration) is fronted
    if fronted:
        assert migration["openrouter_path"] == "direct"
    assert "disclosures" in steps["generate_plan"]
    assert not [d for d in steps["generate_plan"]["disclosures"] if "openrouter_path" in d]
def test_one_provider_scanned_through_two_source_services_keeps_both(runs) -> None:
    rows = runs("ai-only-gemini-scan")["design_plan"]["rows"]
    assert sorted((r["provider"], r["source_service"], r["model_id"]) for r in rows) == \
        [("google", "gemini_api", "gemini-2.5-flash"), ("google", "vertex_ai", "gemini-2.5-pro")]


@pytest.mark.parametrize("name", sorted(n for n, spec in SCANS.items() if spec["host"]))
def test_a_scanned_profile_reaches_the_engine_unchanged_and_the_combined_run_passes(name: str, runs) -> None:
    host, steps, profile = SCANS[name]["host"], runs(name), _scan(name)
    host_dir, bma = steps["host_dir"], steps["bma_dir"]
    assert steps["route"]["route"] == "delegate" and steps["readiness"]["initiated_by"] == h.INITIATED_BY[host]
    assert h.read(host_dir / "ai-workload-profile.neutral.json") == profile == h.read(bma / "ai-workload-profile.json")
    assert steps["integration"]["verdict"] == "passed" and steps["integration"]["failures"] == []
    result = h.validate_report(host_dir, host)
    assert result.returncode == 0, result.stderr


def test_two_scanned_direct_providers_in_one_heroku_run_stay_separate(runs) -> None:
    steps = runs("heroku-two-direct-providers-scan")
    routes = steps["generate_plan"]["routes"]
    assert sorted((s["provider"], r["fronted_by"]) for r in routes for s in r["sources"]) == [("anthropic", []), ("google", [])]
    assert len({r["route_id"] for r in routes}) == 2
    assert h.read(steps["host_dir"] / "aws-design-ai.json")["agentic_design"] == {"migration_approach": "undecided"}


def test_a_scanned_gateway_call_and_a_scanned_direct_call_keep_their_own_call_path_through_gcp(runs) -> None:
    steps = runs("gcp-openrouter-and-direct-scan")
    routes = steps["generate_plan"]["routes"]
    assert sorted((s["provider"], r["source_model_id"], r["fronted_by"]) for r in routes for s in r["sources"]) == \
        [("anthropic", "claude-3.5-sonnet", ["openrouter"]), ("google", "gemini-2.5-flash", [])]


# --------------------------------------------------------------------------- evidence the engine's validator refuses at run time

def _source(profile: dict) -> dict:
    return profile["ai_sources"][0]


def _gateway(profile: dict) -> dict:
    return profile["gateways"][0]


ONE_OF = "matches 0 oneOf branches"
AMBIGUOUS = {
    "observed_source_with_no_models": (lambda p: _source(p).update(models=[], model_observations=[]), f"$.ai_sources[0]: {ONE_OF}"),
    "not_observed_source_that_lists_models": (lambda p: _source(p).update(model_evidence="not_observed"), f"$.ai_sources[0]: {ONE_OF}"),
    "source_without_model_evidence": (lambda p: _source(p).pop("model_evidence"), "$.ai_sources[0]: missing required 'model_evidence'"),
    "model_named_unknown": (lambda p: _source(p)["models"].__setitem__(0, "unknown"), "$.ai_sources[0].models[0]: 'unknown' does not match"),
    "provider_named_both": (lambda p: _source(p).update(provider="both"), "$.ai_sources[0].provider: 'both' does not match"),
    "provider_named_unknown": (lambda p: _source(p).update(provider="unknown"), "$.ai_sources[0].provider: 'unknown' does not match"),
    "observed_gateway_with_no_upstreams": (lambda p: _gateway(p).update(upstreams=[]), f"$.gateways[0]: {ONE_OF}"),
    "unresolved_gateway_that_lists_upstreams": (lambda p: _gateway(p).update(upstream_evidence="unresolved"), f"$.gateways[0]: {ONE_OF}"),
    "gateway_without_upstream_evidence": (lambda p: _gateway(p).pop("upstream_evidence"), "$.gateways[0]: missing required 'upstream_evidence'"),
    "gateway_named_unknown": (lambda p: _gateway(p).update(product="unknown"), "$.gateways[0].product: 'unknown' does not match"),
    "observed_upstream_family_with_no_models": (lambda p: _gateway(p)["upstreams"][0]["model_families"][0].update(models=[]),
                                                f"$.gateways[0].upstreams[0].model_families[0]: {ONE_OF}"),
}


@pytest.mark.parametrize("case", sorted(AMBIGUOUS))
def test_the_engines_validator_rejects_ambiguous_evidence_and_placeholder_ids(case: str, tmp_path: Path) -> None:
    edit, reason = AMBIGUOUS[case]
    profile = h.scan_profile("bma-scan-openrouter-google-pinned")
    path = tmp_path / "ai-workload-profile.json"
    h.dump(path, profile)
    assert h.ok(h.BMA / "validate-ai-profile.py", path)["ok"] is True
    edit(profile)
    h.dump(path, profile)
    code, out = h.run_script(h.BMA / "validate-ai-profile.py", path)
    assert code == 1 and out["ok"] is False and out["error"] == "schema_violation", out
    assert reason in out["detail"], out["detail"]


# --------------------------------------------------------------------------- one run is the default; a second, separate AI run is not

@pytest.mark.parametrize("host", sorted(h.INITIATED_BY))
def test_with_the_engine_installed_a_host_defers_the_ai_track_only_on_request_and_records_why(host: str, tmp_path: Path) -> None:
    profile = h.build_profile(RUNS["heroku-anthropic"])
    host_dir, _ = h.host_run(tmp_path, host, profile)
    assert h.ok(h.handoff(host), "route", host_dir)["route"] == "delegate"
    assert not (host_dir / "ai-handoff.json").exists()
    out = h.ok(h.handoff(host), "route", host_dir, "--infra-only")
    assert (out["route"], out["reason"]) == ("defer", "user_chose_infra_only")
    record = h.read(host_dir / "ai-handoff.json")
    assert (record["status"], record["reason"]) == ("deferred", "user_chose_infra_only")
