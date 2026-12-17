"""Drive the real host handoff, engine and integration scripts through one run, writing only what the agent writes from each plan."""
from __future__ import annotations

import copy
import hashlib
import json
import shutil
import subprocess  # nosec B404 — test-only, list args, no shell, committed script paths
import sys
from pathlib import Path
from typing import Any

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILLS = PLUGIN_ROOT / "skills"
FIXTURES = PLUGIN_ROOT / "fixtures"
BMA = SKILLS / "bedrock-migration-assessment" / "scripts"
INTEGRATION = PLUGIN_ROOT / "scripts" / "integration-validation.py"
REPORT_VALIDATOR = PLUGIN_ROOT / "scripts" / "validate-migration-report.py"
MATRIX = json.loads((FIXTURES / "runtime-matrix" / "matrix.json").read_text(encoding="utf-8"))
HEROKU_GOLDEN = FIXTURES / "heroku-ai-combined" / "after-generate"
AZURE_GOLDEN = FIXTURES / "azure-iac-terraform"
GCP_GOLDEN = FIXTURES / "gcp-workshop" / "seed"
# Per host: its infrastructure Design and Estimate goldens, its report golden, and the migration id that report names.
INFRA_GOLDENS = {
    "heroku-to-aws": (HEROKU_GOLDEN / "aws-design.json", HEROKU_GOLDEN / "estimation-infra.json", HEROKU_GOLDEN / "migration-report.html", None),
    "azure-to-aws": (AZURE_GOLDEN / "after-design" / "aws-design.json", AZURE_GOLDEN / "after-estimate" / "estimation-infra.json",
                     AZURE_GOLDEN / "after-generate" / "migration-report.html", "0908-1200"),
    "gcp-to-aws": (GCP_GOLDEN / "aws-design.json", GCP_GOLDEN / "estimation-infra.json", FIXTURES / "migration-report-reference.html", "0611-0606"),
}
ENGINE_PREFS = FIXTURES / "bma-design-anthropic-direct-and-openrouter" / "preferences.json"
ESTIMATE_TEMPLATE = FIXTURES / "bma-generate-mixed" / "estimation-ai.json"
REGION = "us-east-1"
HOST_RUN_ID = "5b0e3c2a-7d41-4f8e-9a16-2c4d6e8f0a13"
ENGINE_RUN_ID = "9c1d2e3f-4a5b-4c6d-8e7f-0a1b2c3d4e5f"
INITIATED_BY = {"heroku-to-aws": "HEROKU_TO_AWS", "gcp-to-aws": "GCP_TO_AWS", "azure-to-aws": "AZURE_TO_AWS"}
ENGINE_PHASES = ("discover", "clarify", "design", "estimate", "generate")
# Every host's integration checks look for this switch in the Cutover and Rollback sections of its guide.
GUIDE = """# Migration Guide

## Cutover

Keep `AI_PROVIDER=source` until the infrastructure cutover passes verification, then follow the AI plan phases.

## Rollback

Revert DNS. For the AI track, set `AI_PROVIDER=source` and reload the service.
"""
BASELINE = 'resource "aws_cloudtrail" "main" {\n  name = "main"\n}\n'
ASSUMPTION = ("No Mantle-only requirement was recorded for {ids}; bedrock-runtime selected. If this workload needs background "
              "inference, server-side tools, Projects/Workspaces, or single-Region processing, re-run Clarify.")


class StepFailed(AssertionError):
    """A real script returned an error where the run expected success."""


def run_script(script: Path, *args: Any) -> tuple[int, Any]:
    proc = subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True, timeout=180, check=False)  # nosec B603
    try:
        out = json.loads(proc.stdout)
    except json.JSONDecodeError:
        out = {"stdout": proc.stdout, "stderr": proc.stderr}
    return proc.returncode, out


def ok(script: Path, *args: Any) -> Any:
    code, out = run_script(script, *args)
    if code != 0:
        raise StepFailed(f"{script.name} {' '.join(map(str, args))} -> {code}: {json.dumps(out)[:2000]}")
    return out


def read(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_profile(spec: dict) -> dict:
    """A schema 1.0 profile: each direct and gateway model is an ai_sources model, and OpenRouter lists its upstreams."""
    sources: dict[tuple[str, str], dict] = {}
    for via, entries in (("direct", spec["direct"]), ("openrouter", spec["openrouter"])):
        for provider, service, family, models in entries:
            source = sources.setdefault((provider, service), {"provider": provider, "source_service": service, "model_families": [family],
                                                              "model_evidence": "observed", "models": [], "model_observations": []})
            for model in models:
                if model in source["models"]:
                    continue
                raw = model if via == "direct" else f"{provider}/{model}"
                detail = f"app/{provider}_{via}.py:12 {'OpenRouter chat.completions.create' if via == 'openrouter' else 'SDK call'}"
                source["models"].append(model)
                source["model_observations"].append({"normalized_model": model, "raw_model": raw, "model_family": family,
                                                     "evidence": [{"provenance": "code", "confidence": "high", "detail": detail}]})
    gateways = []
    if spec["openrouter"]:
        gateways.append({"product": "openrouter", "type": "llm_router", "upstream_evidence": "observed", "upstreams": [
            {"provider": p, "source_service": s, "model_families": [{"family": f, "model_evidence": "observed", "models": list(m)}]}
            for p, s, f, m in spec["openrouter"]]})
    return {"schema_version": "1.0", "ai_sources": list(sources.values()), "gateways": gateways}


# --------------------------------------------------------------------------- engine run (the agent's writes, judged by each check)

def engine_run(parent: Path, profile: bytes, initiated_by: str | None) -> Path:
    bma = parent / "bma-1204-0900"
    bma.mkdir(parents=True)
    (bma / "ai-workload-profile.json").write_bytes(profile)
    status = {"migration_id": bma.name, "run_id": ENGINE_RUN_ID, "last_updated": "2026-12-04T09:00:00Z", "phases": {"discover": "completed"},
              "current_phase": "clarify"}
    if initiated_by:
        status["initiated_by"] = initiated_by
    dump(bma / ".phase-status.json", status)
    return bma


def _complete(bma: Path, phase: str) -> None:
    status = read(bma / ".phase-status.json")
    status["phases"][phase] = "completed"
    later = ENGINE_PHASES[ENGINE_PHASES.index(phase) + 1:]
    status["current_phase"] = later[0] if later else "complete"
    dump(bma / ".phase-status.json", status)


def clarify(bma: Path, declined: tuple[str, ...] = ()) -> dict:
    """preferences.json from a full Clarify, carrying the host's answers when host-answers.json is present.

    Every scanned mantle_signals entry is confirmed on the sheet (source detected) except the selectors in `declined`."""
    prefs = read(ENGINE_PREFS)
    host_path = bma / "host-answers.json"
    if host_path.is_file():
        host = read(host_path)
        prefs["design_constraints"].update(copy.deepcopy(host["design_constraints"]))
        prefs["startup_constraints"].update(copy.deepcopy(host.get("startup_constraints", {})))
    signals = read(bma / "ai-workload-profile.json").get("mantle_signals", [])
    if signals:
        _confirm_signals(prefs, [s for s in signals if s["selector"] not in declined])
    dump(bma / "preferences.json", prefs)
    ok(BMA / "design-ai.py", "preferences", bma)
    _complete(bma, "clarify")
    return prefs


def _confirm_signals(prefs: dict, signals: list[dict]) -> None:
    """The user leaves every detected provider-run feature on the Step 1.75 sheet: Q10.5 writes one `detected` entry per signal (clarify-ai-only.md Q10.5)."""
    entry = prefs["ai_constraints"]["mantle_requirements"]
    entry.update(value=[{"workload_id": "*", "selector": s["selector"], "source": "detected", "evidence": s["evidence"][0]["detail"]} for s in signals],
                 chosen_by="user")
    entry.pop("source", None)
    entry["prompt"] = entry["prompt"].replace(" (default applied)", "")
    meta = prefs["metadata"]
    meta["questions_defaulted"] = [q for q in meta["questions_defaulted"] if q != "Q10.5"]
    meta["questions_asked"] = [*meta["questions_asked"], "Q10.5"] if "Q10.5" not in meta["questions_asked"] else meta["questions_asked"]
    meta["report_caveats"] = ["Mantle-only requirements other than the detected ones were not confirmed by the user; bedrock-runtime assumed"]


def scan_profile(fixture: str) -> dict:
    """The profile Discover's code scan writes for a committed repository: fixtures/<fixture>/repo and its expected profile."""
    return read(FIXTURES / fixture / "ai-workload-profile.json")


def _client(row: dict, target: dict) -> tuple[str, str]:
    """The target's path and client API, kept on the API the scan saw the source call when the path offers it."""
    path, api, called = target["migration_path"], target["required_client_api"], row["source_api"]
    if path == "runtime_openai_cris" and called in ("responses", "chat_completions"):
        return path, called
    if path == "runtime_messages" and called not in (None, "messages", "framework"):
        return "converse", "converse"
    return path, api


SAME_PROTOCOL_PATHS = ("runtime_openai_cris", "runtime_messages")


def _files_to_modify(profile: dict, plan_rows: list[dict]) -> list[str]:
    """design-ai.md code_migration: the files of the rows' call_sites, [] for a profile with no workloads (schema 1.0)."""
    sites = {w["workload_id"]: w.get("call_sites", []) for w in profile.get("workloads", [])}
    return list(dict.fromkeys(c["file"] for r in plan_rows for c in sites.get(r["workload_id"], [])))


def _openrouter_path(plan_rows: list[dict], rows: list[dict]) -> dict:
    """design-ai.md code_migration: openrouter_path when a row is fronted by OpenRouter. Mantle, then same-model runtime, else direct."""
    fronted = {(r["model_id"]) for r in plan_rows if "openrouter" in r["fronted_by"]}
    paths = [(r["migration_path"], r["model_change"]) for r in rows if r["source_model_id"] in fronted]
    if not paths:
        return {}
    if any(p.startswith("mantle_") for p, _ in paths):
        return {"openrouter_path": "same_model_mantle"}
    if any(p == "runtime_openai_cris" and not change for p, change in paths):
        return {"openrouter_path": "same_model_runtime"}
    return {"openrouter_path": "direct"}


def design(bma: Path, targets: dict | None = None) -> dict:
    """aws-design-ai.json from design-ai.py plan, choosing each row's target from the matrix's target table."""
    targets = targets or MATRIX["targets"]
    plan = ok(BMA / "design-ai.py", "plan", bma)
    profile = read(bma / "ai-workload-profile.json")
    integration = profile.get("integration")
    blocks, rows, by_pair = [], [], {}
    for row in plan["rows"]:
        target = targets[row["model_id"]]
        blocks.append({"workload_id": row["workload_id"], "model_id": row["model_id"], "target_bedrock_model": target["aws_model_id"],
                       "target_aws_service": None, "capability": row["capability"], "capability_confidence": row["capability_confidence"],
                       "rationale": f"{target['aws_model_id']} on Bedrock" + (f", reached today through {', '.join(row['fronted_by'])}"
                                                                              if row["fronted_by"] else ", called directly today") + ".",
                       "confidence_warning": row["confidence_warning"]})
        path, api = _client(row, target)
        lane, mantle = row["mantle"], {}
        if lane["lane"] == "mantle" and path in SAME_PROTOCOL_PATHS:  # the target keeps the source's protocol, so Design writes the Mantle path
            path, api = lane["mantle_path"], row["source_api"]
            mantle = {"mantle_selector": lane["selector"], "mantle_requirement": lane["requirement"]}
        key = (row["model_id"], target["aws_model_id"], path, api, json.dumps(mantle, sort_keys=True))
        price = {**target, **target.get("by_service", {}).get(row["source_service"], {})}["source_provider_price"]
        if key in by_pair and by_pair[key]["source_provider_price"] != price:
            # design-ai.py check allows one row per model, target, path and API, so a second service's price has no row to go in.
            raise StepFailed(f"{row['model_id']} is called through services with different source prices ({by_pair[key]['source_provider_price']} and {price}): "
                             "the stand-in has no one price to write for the row")
        if key not in by_pair:
            gateway_gaps = sorted({g["gateway"] for g in plan["capability_gaps"] if g["gateway"] and row["workload_id"] in g["workload_ids"]})
            by_pair[key] = {"source_model_id": row["model_id"], "aws_model_id": target["aws_model_id"], "capabilities_matched": ["text_generation"],
                            "capability_gaps": gateway_gaps, "honest_assessment": "strong_migrate",
                            "source_provider_price": price, "bedrock_price": target["bedrock_price"],
                            "price_comparison": "see the estimate", "migration_complexity": "medium" if target["model_change"] else "low",
                            "model_change": target["model_change"], "migration_path": path, "quota_risk": "low",
                            "required_client_api": api, **mantle, "_workloads": []}
            # design-ai.py check requires a row that changes the model to say how its target was chosen.
            by_pair[key]["selection_basis"] = target["selection_basis"] if target["model_change"] else "same_model"
            rows.append(by_pair[key])
        by_pair[key]["_workloads"].append(row["workload_id"])
    for row in rows:
        ids = row.pop("_workloads")
        if "mantle_selector" not in row:
            row["endpoint_assumption"] = ASSUMPTION.format(ids=", ".join(ids))
    selected = list(dict.fromkeys(b["target_bedrock_model"] for b in blocks))
    warnings = [{"type": "multi_model_tiered", "message": "More than three source models; route each to its own Bedrock target."}] \
        if len({b["model_id"] for b in blocks}) > 3 else []
    doc = {"phase": "design", "focus": "ai", "timestamp": "2026-12-04T09:10:00Z", "source_profile": "ai-workload-profile.json",
           "metadata": {"ai_sources": profile["ai_sources"], "gateways": profile["gateways"], "bedrock_models_selected": selected,
                        "regional_validation": "checked"},
           "design_blocks": blocks,
           "ai_architecture": {"honest_assessment": "strong_migrate", "honest_assessment_reason": None, "tiered_strategy": None,
                               "bedrock_models": rows, "capability_mapping": {
                                   cap: {"parity": "full", "notes": "Served by the chosen Bedrock target."}
                                   for cap, used in (integration or {}).get("capabilities_summary", {}).items() if used},
                               "code_migration": {"primary_pattern": integration["pattern"] if integration else "direct_sdk",
                                                  "framework": ((integration or {}).get("frameworks") or ["none"])[0],
                                                  "files_to_modify": _files_to_modify(profile, plan["rows"]),
                                                  "dependency_changes": "Each SDK points at its Bedrock route.",
                                                  **_openrouter_path(plan["rows"], rows)},
                               "infrastructure": [], "services_to_migrate": [
                                   {"source_service": s["source_service"], "aws_service": "Amazon Bedrock", "effort": "low", "notes": "Same call shape."}
                                   for s in profile["ai_sources"] if s["models"]]},
           "regional_warnings": [], "multi_model_warnings": warnings,
           "agentic_design": {"migration_approach": "undecided"} if plan["agentic"] else None}
    dump(bma / "aws-design-ai.json", doc)
    ok(BMA / "design-ai.py", "check", bma)
    _complete(bma, "design")
    return plan


def estimate(bma: Path) -> dict:
    """estimation-ai.json with every figure estimate-ai.py plan computed and prose a reader would replace."""
    figures = ok(BMA / "estimate-ai.py", "plan", bma)
    doc = read(ESTIMATE_TEMPLATE)
    targets = figures["bedrock_targets"]
    services = sorted({e["source_service"] for e in figures["cost_by_source"]})
    doc.update(timestamp="2026-12-04T09:20:00Z", pricing_source=figures["pricing_source"], token_volume=figures["token_volume"],
               cost_comparison=figures["cost_comparison"], cost_by_source=figures["cost_by_source"],
               services_not_estimated=figures["services_not_estimated"])
    doc["current_costs"].update(services=services)
    rows = read(bma / "aws-design-ai.json")["ai_architecture"]["bedrock_models"]
    cost = {}
    for row in rows:
        figure = figures["per_model"][row["source_model_id"]]
        tier = figure.get("if_all_traffic")
        cost.setdefault(row["aws_model_id"], figure["monthly_cost"] if tier is None else {"low": tier["low"], "high": tier["high"]})
    doc["model_comparison"] = [{"model": t, "monthly_cost": cost[t], "vs_current": None, "quality": "see Design", "capabilities_match": True,
                                "missing_capabilities": []} for t in targets]
    doc["recommended_model"].update(model=targets[0], rationale="The first Design target, for a balanced priority at the Q7 volume.")
    doc["backup_model"].update(model=targets[1] if len(targets) > 1 else None, rationale="The next Design target.")
    doc["roi_analysis"].update(projected_bedrock_monthly_range=figures["projected_bedrock_monthly_range"],
                               source_list_monthly_range=figures["source_list_monthly_range"],
                               source_measured_monthly=figures["source_measured_monthly"])
    doc["recommendation"].update(confidence="medium", rationale="Figures come from estimate-ai.py plan.")
    doc.pop("embeddings", None)
    dump(bma / "estimation-ai.json", doc)
    ok(BMA / "estimate-ai.py", "check", bma)
    _complete(bma, "estimate")
    return figures


def _fill(value: Any) -> Any:
    if isinstance(value, str):
        return "Written for this run." if value.startswith("WRITE:") else value
    if isinstance(value, list):
        return [_fill(v) for v in value]
    if isinstance(value, dict):
        return {k: _fill(v) for k, v in value.items()}
    return value


def generate(bma: Path) -> dict:
    """generate-ai.py scaffold, then the README, prompts and prose fields the agent writes."""
    plan = ok(BMA / "generate-ai.py", "plan", bma)
    ok(BMA / "generate-ai.py", "scaffold", bma)
    gen = _fill(read(bma / "generation-ai.json"))
    gen["migration_plan"]["phases"] = [{"name": n, "sequence": i, "activities": [a]} for i, (n, a) in enumerate(
        (("Set up and shadow", "Run setup_bedrock.sh and AI_PROVIDER=shadow"), ("Compare", "Run test_comparison.py"),
         ("Move traffic", "Set AI_PROVIDER=bedrock one service at a time")), start=1)]
    dump(bma / "generation-ai.json", gen)
    readme = ["# Bedrock migration artifacts", "", "Switch with the AI_PROVIDER flag: source, shadow or bedrock.", ""]
    readme += [f"- Route `{r['route_id']}`: `{r['source_model_id']}` -> `{r['aws_model_id']}`" for r in plan["routes"]]
    (bma / "ai-migration" / "README.md").write_text("\n".join(readme) + "\n", encoding="utf-8")
    dump(bma / "ai-migration" / "prompts.json", [
        {"id": "support-answer", "prompt": "A customer asks how to reset their password. Answer in two sentences.", "expected_traits": ["password"]},
        {"id": "summary", "prompt": "Summarize in one sentence: the order shipped late because of a holiday.", "expected_traits": ["late"]},
        {"id": "json", "prompt": "Return a JSON object with keys name and city for: Ana lives in Lisbon.", "expected_traits": ["Lisbon"]}])
    ok(BMA / "generate-ai.py", "check", bma)
    _complete(bma, "generate")
    return plan


# --------------------------------------------------------------------------- host runs

def _host_prefs(host: str) -> dict:
    if host == "heroku-to-aws":
        return {"migration_id": "1204-0855", "skill": host, "metadata": {"timestamp": "2026-12-04T08:55:00Z", "clarify_mode": "fast_path"},
                "global": {"target_region": REGION, "compliance": "none", "availability": "multi_az", "startup_program_status": "unknown"},
                "design_constraints": {"compute_target": {"default": "elastic_beanstalk", "overrides": [], "chosen_by": "default"}},
                "sources": {"Q1": "user", "Q2": "user", "Q17": "user"}}
    if host == "gcp-to-aws":
        engine = read(ENGINE_PREFS)["design_constraints"]
        return {"metadata": {"migration_type": "full", "clarify_mode": "wizard"},
                "design_constraints": {"target_region": {**engine["target_region"], "chosen_by": "user"}, "compliance": engine["compliance"]},
                "startup_constraints": {}}
    return {"phase": "clarify", "clarify_status": "COMPLETE", "metadata": {"clarify_mode": "wizard"},
            "global": {"target_region": {"disposition": "DETECTED", "value": REGION, "default": REGION, "source": "every resource is eastus"}},
            "design_constraints": {"compliance": {"disposition": "ESSENTIAL", "value": ["none"], "default": None}}}


def _discover(host_dir: Path, host: str, profile: dict | None) -> Path | None:
    """The host's Discover output; returns the scan profile a gcp or azure convert takes with --scan."""
    if host == "heroku-to-aws":
        dump(host_dir / "heroku-resource-inventory.json", {"resources": [
            {"resource_id": "web", "resource_type": "dyno_formation", "heroku_app": "acme-api", "config": {}}]})
        if profile is not None:
            dump(host_dir / "ai-workload-profile.json", profile)
        return None
    if host == "gcp-to-aws":
        dump(host_dir / "gcp-resource-inventory.json", {"resources": [{"type": "google_cloud_run_v2_service"}]})
        legacy = {"metadata": {"profile_source": "merged"}, "summary": {"ai_source": "anthropic"}, "models": [],
                  "integration": {"pattern": "direct_sdk"}, "infrastructure": [], "workloads": []}
    else:
        dump(host_dir / "azure-resource-inventory.json", {"resources": [
            {"azure_id": "/subscriptions/0/resourceGroups/rg/providers/Microsoft.Web/sites/app", "azure_type": "Microsoft.Web/sites"}]})
        legacy = {"metadata": {"profile_source": "merged"}, "summary": {"ai_source": "openai"}, "models": [],
                  "integration": {"pattern": "unknown"}, "infrastructure": [], "detection_signals": [], "workloads": []}
    if profile is None:
        return None
    dump(host_dir / "ai-workload-profile.json", legacy)
    scan = host_dir.parent / "scan.json"
    dump(scan, profile)
    return scan


def host_run(parent: Path, host: str, profile: dict | None) -> tuple[Path, Path | None]:
    host_dir = parent / "1204-0855"
    host_dir.mkdir(parents=True)
    dump(host_dir / ".phase-status.json", {"migration_id": host_dir.name, "run_id": HOST_RUN_ID, "last_updated": "2026-12-04T08:55:00Z",
                                           "phases": {"discover": "completed", "clarify": "completed"}, "current_phase": "design"})
    dump(host_dir / "preferences.json", _host_prefs(host))
    return host_dir, _discover(host_dir, host, profile)


def infrastructure_track(host_dir: Path, host: str) -> None:
    """The host's own Design, Estimate, Generate and validation output; the integration checks read these files."""
    design, estimate, report, report_id = INFRA_GOLDENS[host]
    shutil.copy(design, host_dir / "aws-design.json")
    shutil.copy(estimate, host_dir / "estimation-infra.json")
    dump(host_dir / "validation-report.json", {"$schema": "validation-report/v2", "status": "passed", "policy_status": "POLICY_OK"})
    if host == "gcp-to-aws":
        dump(host_dir / "generation-infra.json", {"phase": "generate", "migration_plan": {"phases": []}})
    (host_dir / "terraform").mkdir(exist_ok=True)
    (host_dir / "terraform" / "baseline.tf").write_text(BASELINE, encoding="utf-8")
    (host_dir / "MIGRATION_GUIDE.md").write_text(GUIDE, encoding="utf-8")
    text = report.read_text(encoding="utf-8")
    (host_dir / "migration-report.html").write_text(text.replace(report_id, host_dir.name) if report_id else text, encoding="utf-8")

def handoff(host: str) -> Path:
    return SKILLS / host / "scripts" / "bma-handoff.py"


def combined_run(parent: Path, host: str, profile: dict | None, integrate: bool = True, declined: tuple[str, ...] = ()) -> dict:
    """probe, route, convert, host-answers, the engine phases, accept, the integration check, the host report and its AI appendix block, in that order."""
    script = handoff(host)
    host_dir, scan = host_run(parent, host, profile)
    steps: dict[str, Any] = {"host_dir": host_dir, "probe": ok(script, "probe")}
    steps["route"] = ok(script, "route", host_dir)
    if steps["route"]["route"] != "delegate":
        infrastructure_track(host_dir, host)
        steps["integration"] = ok(INTEGRATION, "write", host_dir, "--host", host)
        steps["report"] = ok(INTEGRATION, "report", host_dir)
        return steps
    steps["convert"] = ok(script, "convert", host_dir, *(("--scan", scan) if scan else ()))
    neutral = (host_dir / "ai-workload-profile.neutral.json").read_bytes()
    bma = engine_run(parent, neutral, INITIATED_BY[host])
    steps["bma_dir"] = bma
    steps["host_answers"] = ok(script, "host-answers", host_dir, bma, "--stop-after", "generate")
    steps["catalog"] = ok(BMA / "capability_catalog.py")
    clarify(bma, declined)
    steps["design_plan"] = design(bma)
    steps["figures"] = estimate(bma)
    steps["generate_plan"] = generate(bma)
    steps["readiness"] = ok(BMA / "readiness.py", bma, "--through", "generate")
    steps["accept"] = ok(script, "accept", host_dir, bma, "--through", "generate")
    infrastructure_track(host_dir, host)
    if not integrate:
        return steps
    steps["integration"] = ok(INTEGRATION, "write", host_dir, "--host", host)
    steps["report"] = ok(INTEGRATION, "report", host_dir)
    steps["ai_section"] = ok(BMA / "report-ai.py", "host-section", host_dir)
    return steps


def validate_report(host_dir: Path, host: str) -> subprocess.CompletedProcess[str]:
    profile = ("--profile", "heroku", "--mode", "full") if host == "heroku-to-aws" else ()
    return subprocess.run([sys.executable, str(REPORT_VALIDATOR), str(host_dir / "migration-report.html"), *profile, "--migration-dir",
                           str(host_dir)], capture_output=True, text=True, timeout=180, check=False)  # nosec B603


def direct_run(parent: Path, profile: dict, declined: tuple[str, ...] = ()) -> dict:
    """The engine on its own: Clarify through Generate, then its standalone report."""
    bma = engine_run(parent, (json.dumps(profile, indent=2) + "\n").encode("utf-8"), None)
    steps: dict[str, Any] = {"bma_dir": bma, "catalog": ok(BMA / "capability_catalog.py")}
    clarify(bma, declined)
    steps["design_plan"] = design(bma)
    steps["figures"] = estimate(bma)
    steps["generate_plan"] = generate(bma)
    steps["readiness"] = ok(BMA / "readiness.py", bma, "--through", "generate")
    steps["report_write"] = ok(BMA / "report-ai.py", "write", bma)
    steps["report_check"] = ok(BMA / "report-ai.py", "check", bma)
    return steps
