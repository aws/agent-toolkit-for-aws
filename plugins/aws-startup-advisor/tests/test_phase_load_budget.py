"""Tests for tools/phase-load-budget.py and the migration skills' phase-load manifests.

The budget lint measures each phase route's unconditional instruction load against the
budget the skill itself declares. A manifest path that stops existing must fail (a phase
file moved), an over-budget route must warn without --strict and fail with it, and the real
gcp-to-aws manifest must name only files that exist and that the phase orchestrators load.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPT = PLUGIN_ROOT / "tools" / "phase-load-budget.py"
GCP = PLUGIN_ROOT / "skills" / "gcp-to-aws"
MANIFEST = GCP / "references" / "phase-load-manifest.json"


def _load():
    spec = importlib.util.spec_from_file_location("phase_load_budget", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["phase_load_budget"] = mod
    spec.loader.exec_module(mod)
    return mod


plb = _load()


def _fake_skill(tmp_path: Path, files: dict[str, int], budget: int = 100) -> Path:
    skill = tmp_path / "skills" / "fake"
    for rel, n in files.items():
        p = skill / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("x\n" * n, encoding="utf-8")
    (skill / "references").mkdir(exist_ok=True)
    (skill / "references" / "phase-load-manifest.json").write_text(json.dumps(
        {"budget_lines": budget, "routes": {"r": {"orchestrator": next(iter(files)), "files": list(files)}}}), encoding="utf-8")
    return skill / "references" / "phase-load-manifest.json"


def test_within_budget_is_a_note(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 40, "b.md": 50})
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert not f.hard and not f.over and len(f.notes) == 1
    assert f.report[0]["loaded_lines"] == 90


def test_over_budget_warns_and_names_the_largest_file(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"small.md": 10, "big.md": 120})
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert len(f.over) == 1 and "big.md (120)" in f.over[0] and "1.3x" in f.over[0]
    assert not f.hard


def test_missing_file_is_hard_failure(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"orch.md": 5, "a.md": 10})
    (tmp_path / "skills" / "fake" / "a.md").unlink()
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert len(f.hard) == 1 and "does not exist" in f.hard[0]


def test_malformed_manifest_is_hard_failure(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 10})
    m.write_text(json.dumps({"routes": {"r": {"orchestrator": "a.md", "files": ["a.md"]}}}), encoding="utf-8")
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert f.hard and "budget_lines" in f.hard[0]


def test_real_gcp_manifest_paths_exist_and_are_loaded_by_the_phase_files() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert manifest["budget_lines"] == 800
    _assert_route_coverage(GCP, manifest)


def test_real_gcp_manifest_has_no_hard_failures() -> None:
    f = plb.Findings(); plb.check_manifest(MANIFEST, PLUGIN_ROOT, f)
    assert not f.hard, f.hard
    assert len(f.report) == len(json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"])


def test_ci_collects_the_non_strict_task_only() -> None:
    mise = (PLUGIN_ROOT / "mise.toml").read_text(encoding="utf-8")
    assert 'run = "python3 tools/phase-load-budget.py"' in mise
    ci_line = next(ln for ln in mise.splitlines() if ln.startswith("depends = ") and '"lint:model-staleness"' in ln)
    assert '"lint:phase-load-budget"' in ci_line and '"lint:phase-load-budget:strict"' not in ci_line


def test_skill_md_points_at_the_lint() -> None:
    text = (GCP / "SKILL.md").read_text(encoding="utf-8")
    assert "phase-load-manifest.json" in text and "lint:phase-load-budget" in text


# Unconditional nested loads: file listed in a route -> files it always loads. Built from the
# phase files' own "Load `x.md`" statements that sit outside any branch. When a fragment gains
# an unconditional load, add it here AND to the manifest; the test below fails if the manifest
# lags. Conditional loads (Decision-gate choice A's report-decision-core in estimate.md, the
# per-provider discover-*-api.md files, design-refs behind an inventory type) stay out.
NESTED_UNCONDITIONAL = {
    "references/phases/discover/discover-iac.md": ["references/shared/schema-discover-iac.md"],
    "references/phases/estimate/estimate-infra.md": ["references/shared/schema-estimate-infra.md"],
    "references/phases/generate/generate-infra.md": ["references/shared/migration-complexity.md"],
    "references/phases/generate/generate-artifacts-report.md": [
        "references/shared/validate-artifacts.md",
        "references/shared/report-decision-core.md",
        "references/vendored/report/report-appendix-skeleton.md",
        "references/shared/validate-migration-report.md",
    ],
    "references/shared/report-decision-core.md": ["references/vendored/report/report-decision-core.md"],
}


def test_manifest_routes_include_every_nested_unconditional_load() -> None:
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    for route, spec in manifest["routes"].items():
        files = set(spec["files"])
        for parent, children in NESTED_UNCONDITIONAL.items():
            if parent in files:
                for child in children:
                    assert child in files, f"{route}: {parent} always loads {child}, which the route does not list"


def test_nested_map_matches_the_phase_files() -> None:
    """Every child in NESTED_UNCONDITIONAL is named by its parent (so the map cannot drift from the docs)."""
    for parent, children in NESTED_UNCONDITIONAL.items():
        text = (GCP / parent).read_text(encoding="utf-8")
        for child in children:
            assert Path(child).name in text, f"{parent} no longer mentions {Path(child).name}"


def test_estimate_route_excludes_the_decision_gate_only_load() -> None:
    """estimate.md loads report-decision-core.md only after Decision-gate choice A (branch), so the route must not list it."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    est = manifest["routes"]["estimate (infra route)"]["files"]
    assert "references/shared/report-decision-core.md" not in est


GCP_REPORT_FILES = {
    "references/phases/generate/generate-artifacts-report.md",
    "references/shared/validate-artifacts.md",
    "references/shared/report-decision-core.md",
    "references/vendored/report/report-decision-core.md",
    "references/vendored/report/report-appendix-skeleton.md",
    "references/shared/validate-migration-report.md",
}


def test_generate_report_contract_is_counted_on_the_main_window_route_and_loads_only_at_the_report_step() -> None:
    """The HTML Report step runs on every Generate run in the main window (generate.md dispatches only its
    fragments and assembler to the `rw` worker), so a run pays for the report contract and the main-window
    route must count it. generate.md must also not load any of those files before that step."""
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    assert "generate: report" not in routes, "a separate report route would hide files every run loads"
    main = routes["generate (always-on)"]
    assert GCP_REPORT_FILES <= set(main["files"]), sorted(GCP_REPORT_FILES - set(main["files"]))
    for route, spec in routes.items():
        if route.startswith("generate") and route != "generate (always-on)":
            assert not GCP_REPORT_FILES & set(spec["files"]), f"{route} lists report files the worker never loads"
    text = (GCP / "references/phases/generate/generate.md").read_text(encoding="utf-8")
    assert re.search(r"^### HTML Report \(MAIN WINDOW", text, re.M), "the report step no longer says it runs in the main window"
    fm = text[4:text.index("\n---\n", 4)]
    assert "generate-artifacts-report.md" not in fm, "the report became a dispatched unit: count it on the worker's route"
    before_report = text[: text.index("### HTML Report")]
    # The Tier-basis check cites the report's "How to read cost tiers" section; that is a pointer, not a load.
    cited = "How to read cost tiers"
    for line in before_report.splitlines():
        for path in GCP_REPORT_FILES:
            if path.rsplit("/", 1)[-1] in line and cited not in line:
                raise AssertionError(f"generate.md loads {path} before its HTML Report step: {line[:120]}")


# The routes SKILL.md § Context Budget quotes: the five always-on infra routes and Generate's worker
# window on an infra run. The conditional Generate routes (billing, startup programs, AI handoff) are
# measured but not quoted there.
GCP_QUOTED_ROUTES = {
    "discover (Terraform + app code, no live capture)": "Discover",
    "clarify (infra route)": "Clarify",
    "design (infra route)": "Design",
    "estimate (infra route)": "Estimate",
    "generate (always-on)": "Generate",
    "generate: rw worker (infra run)": "Generate worker",
}
def test_skill_md_ratios_match_the_tool() -> None:
    f = plb.Findings(); plb.check_manifest(MANIFEST, PLUGIN_ROOT, f)
    text = (GCP / "SKILL.md").read_text(encoding="utf-8")
    quoted = [e for e in f.report if e["route"] in GCP_QUOTED_ROUTES]
    assert len(quoted) == len(GCP_QUOTED_ROUTES)
    for entry in quoted:
        phase = GCP_QUOTED_ROUTES[entry["route"]]
        assert f"{phase} {entry['loaded_lines']:,} lines ({entry['ratio']}x)" in text, (phase, entry["loaded_lines"], entry["ratio"])


# --- Every migration skill: manifest present, paths exist, every route names its orchestrator ---

SKILLS = PLUGIN_ROOT / "skills"
MIGRATION_SKILLS = (
    "gcp-to-aws", "azure-to-aws", "heroku-to-aws", "render-to-aws",
    "agent-advisor", "llm-to-bedrock", "bedrock-migration-assessment",
)


def _manifest(skill: str) -> dict:
    return json.loads((SKILLS / skill / "references" / "phase-load-manifest.json").read_text(encoding="utf-8"))


def _assert_route_coverage(skill_dir: Path, manifest: dict) -> None:
    """Every listed file is the route's orchestrator, or is named by the orchestrator, by SKILL.md,
    or by another file on the same route (a nested load). The orchestrator is explicit per route;
    it is never derived from the route name."""
    skill_md = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    for route, spec in manifest["routes"].items():
        orch_rel = spec["orchestrator"]
        assert (skill_dir / orch_rel).is_file(), f"{skill_dir.name}/{route}: orchestrator {orch_rel}"
        orchestrator = (skill_dir / orch_rel).read_text(encoding="utf-8")
        for rel in spec["files"]:
            assert (skill_dir / rel).is_file(), f"{skill_dir.name}/{route}: {rel}"
            name = Path(rel).name
            siblings = "\n".join((skill_dir / f).read_text(encoding="utf-8") for f in spec["files"] if f != rel)
            assert rel == orch_rel or name in orchestrator or name in skill_md or name in siblings, (
                f"{skill_dir.name}/{route}: {rel} is not named by {orch_rel}, SKILL.md, or another file on the route")


@pytest.mark.parametrize("skill", MIGRATION_SKILLS)
def test_every_migration_skill_has_a_manifest_the_tool_accepts(skill: str) -> None:
    path = SKILLS / skill / "references" / "phase-load-manifest.json"
    assert path.is_file(), f"{skill} has no phase-load manifest"
    manifest = _manifest(skill)
    assert manifest["budget_lines"] == 800 and manifest.get("budget_source")
    f = plb.Findings(); plb.check_manifest(path, PLUGIN_ROOT, f)
    assert not f.hard, f.hard
    assert len(f.report) == len(manifest["routes"])


@pytest.mark.parametrize("skill", MIGRATION_SKILLS)
def test_every_route_is_covered_by_its_orchestrator(skill: str) -> None:
    _assert_route_coverage(SKILLS / skill, _manifest(skill))


@pytest.mark.parametrize("skill", MIGRATION_SKILLS)
def test_skill_md_points_at_its_manifest_and_the_lint(skill: str) -> None:
    text = (SKILLS / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "phase-load-manifest.json" in text and "lint:phase-load-budget" in text


def test_route_without_an_orchestrator_is_a_hard_failure(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 10})
    data = json.loads(m.read_text(encoding="utf-8"))
    del data["routes"]["r"]["orchestrator"]
    m.write_text(json.dumps(data), encoding="utf-8")
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert len(f.hard) == 1 and "orchestrator" in f.hard[0]


def test_renamed_orchestrator_is_a_hard_failure(tmp_path: Path) -> None:
    m = _fake_skill(tmp_path, {"a.md": 10, "b.md": 5})
    data = json.loads(m.read_text(encoding="utf-8"))
    data["routes"]["r"]["orchestrator"] = "renamed.md"
    m.write_text(json.dumps(data), encoding="utf-8")
    f = plb.Findings(); plb.check_manifest(m, tmp_path, f)
    assert len(f.hard) == 1 and "renamed.md" in f.hard[0]


def test_gcp_lists_the_conditional_generate_routes_apart_from_the_infra_route() -> None:
    routes = _manifest("gcp-to-aws")["routes"]
    infra = set(routes["generate (always-on)"]["files"])
    conditional = {
        "generate: rw worker (infra run)": "references/phases/generate/generate-artifacts-scripts.md",
        "generate: billing-only plan": "references/phases/generate/generate-billing.md",
        "generate: billing skeleton artifacts": "references/phases/generate/generate-artifacts-billing.md",
        "generate: startup programs": "references/phases/generate/generate-startup-programs.md",
        "generate: AI handoff": "references/shared/ai-handoff.md",
    }
    for route, file in conditional.items():
        assert file in routes[route]["files"], route
        assert file not in infra, f"{file} loads only on a condition and must not inflate the infra route"


def test_gcp_generate_routes_count_each_file_in_the_window_that_loads_it() -> None:
    """generate.md dispatches its fragments and assembler to one `rw` worker, which reads generate.md
    itself (generic-phase-worker-rw step 1). The main-window route lists no dispatched unit, and the
    worker route lists generate.md, every fragment an infra run triggers, and the assembler, and nothing
    only the main window loads."""
    import yaml
    routes = _manifest("gcp-to-aws")["routes"]
    gen = "references/phases/generate/generate.md"
    text = (GCP / gen).read_text(encoding="utf-8")
    fm = yaml.safe_load(text[4:text.index("\n---\n", 4)])
    assert fm["_exec"] == {"_agent": "rw"}
    units = {"references/" + f["_file"] for f in fm["_fragments"]} | {"references/" + fm["_assemble"]["_file"]}
    main = set(routes["generate (always-on)"]["files"])
    assert not units & main, sorted(units & main)
    infra_units = {"references/" + f["_file"] for f in fm["_fragments"]
                   if "estimation-infra.json" in f["_trigger"].get("_when", "")} | {"references/" + fm["_assemble"]["_file"]}
    worker = set(routes["generate: rw worker (infra run)"]["files"])
    assert gen in worker and infra_units <= worker, sorted(infra_units - worker)
    assert worker - {gen} <= units | {"references/shared/migration-complexity.md"}, sorted(worker - units)


def test_gcp_generate_worker_skips_the_main_window_loads() -> None:
    """The worker reads generate.md in full, so the two unconditional Load lines above the dispatch
    (telemetry PROTOCOL.md and INTERPRETER.md) must be marked main-window-only and skipped by the worker,
    or the worker route would understate the worker window."""
    text = (GCP / "references/phases/generate/generate.md").read_text(encoding="utf-8")
    for heading in ("Telemetry boundary", "Execution model"):
        assert re.search(rf"^## {heading} \(MAIN WINDOW\)$", text, re.M), heading
    dispatch = text[text.index("### Dispatch (worker)"):text.index("### Stage 2 dirty-state")]
    assert "The worker skips the Telemetry boundary and Execution model sections" in dispatch


def test_skill_md_quotes_the_two_turn_and_inline_generate_totals() -> None:
    """An infra run pays the main window and the worker window; an inline host pays both in one window,
    reading generate.md once."""
    f = plb.Findings(); plb.check_manifest(MANIFEST, PLUGIN_ROOT, f)
    by_route = {e["route"]: e for e in f.report}
    main = by_route["generate (always-on)"]["loaded_lines"]
    worker = by_route["generate: rw worker (infra run)"]["loaded_lines"]
    gen = plb.line_count(GCP / "references/phases/generate/generate.md")
    budget = by_route["generate (always-on)"]["budget_lines"]
    text = (GCP / "SKILL.md").read_text(encoding="utf-8")
    assert f"{main + worker:,} lines across two turns" in text, main + worker
    inline = main + worker - gen
    assert f"generate.md once: {inline:,} lines ({round(inline / budget, 2)}x)" in text, inline


def _fragments(orchestrator: Path) -> list[tuple[str, str, str]]:
    text = orchestrator.read_text(encoding="utf-8")
    fm = text[4:text.find("\n---", 4)] if text.startswith("---\n") else ""
    return re.findall(r"_id: (\S+)\n\s+_trigger: (.+)\n\s+_file: (\S+)", fm)


INFRA_TRIGGER_HINTS = ("infra track", "resource-inventory.json exists")


@pytest.mark.parametrize("skill", ("azure-to-aws", "heroku-to-aws", "render-to-aws", "agent-advisor", "gcp-to-aws"))
def test_dsl_fragments_sit_on_the_right_route(skill: str) -> None:
    """An `_always` fragment is on its phase's always-on route. A fragment behind any other trigger
    is NOT on that route (the tool does not evaluate `_when`, so listing it would inflate every run)
    and has a route of its own. Infra-track fragments ride the phase's infra route."""
    skill_dir = SKILLS / skill
    routes = _manifest(skill)["routes"]
    for orch in sorted((skill_dir / "references" / "phases").glob("*/*.md")):
        if orch.stem != orch.parent.name:
            continue
        frags = _fragments(orch)
        if not frags:
            continue
        orch_rel = str(orch.relative_to(skill_dir))
        # A dispatched worker's route also lists the phase file it reads; it is named `<phase>: …`.
        main = [r for r, s in routes.items() if s["orchestrator"] == orch_rel and orch_rel in s["files"] and ": " not in r]
        assert len(main) == 1, f"{skill}: {orch_rel} needs exactly one always-on/infra route, found {main}"
        main_files = set(routes[main[0]]["files"])
        for fid, trig, f in frags:
            rel = "references/" + f
            if "_always" in trig or any(h in trig for h in INFRA_TRIGGER_HINTS):
                assert rel in main_files, f"{skill}/{main[0]}: always/infra fragment {fid} ({rel}) is missing"
            else:
                assert rel not in main_files, f"{skill}/{main[0]}: conditional fragment {fid} ({rel}) inflates the route"
                own = [r for r, s in routes.items() if rel in s["files"] and s["orchestrator"] == orch_rel]
                assert own, f"{skill}: conditional fragment {fid} ({rel}) has no route of its own"


LLM_MODE_FILES = {
    "access-only": "references/access-only.md",
    "usage profile (Step 1.5)": "references/usage-profile.md",
    "assess": "references/assess.md",
    "execute-prep": "references/execute-prep.md",
    "execute": "references/execute.md",
}


def test_llm_to_bedrock_routes_are_the_router_plus_one_mode_file() -> None:
    """Each route is SKILL.md (the router) plus the one mode file its Mode files table names, plus that
    file's own unconditional loads. Access-only never carries Phase C, and execute never carries AC1-AC5."""
    skill_dir = SKILLS / "llm-to-bedrock"
    routes = _manifest("llm-to-bedrock")["routes"]
    assert set(routes) == set(LLM_MODE_FILES)
    router = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    table = router[router.index("## Mode files"):router.index("## Failure handling")]
    for route, mode_file in LLM_MODE_FILES.items():
        spec = routes[route]
        assert spec["orchestrator"] == "SKILL.md" and spec["files"][0] == "SKILL.md", route
        assert "references/vendored/telemetry/PROTOCOL.md" in spec["files"], route
        assert f"`{mode_file}`" in table, f"the router's Mode files table does not name {mode_file}"
        others = set(LLM_MODE_FILES.values()) - {mode_file}
        extra = others & set(spec["files"])
        if route == "access-only":
            assert extra == {"references/execute-prep.md"}, extra  # B2 and B4 only
        else:
            assert not extra, (route, extra)
    assert "references/execute.md" not in routes["access-only"]["files"]
    assert "references/access-only.md" not in routes["execute"]["files"]
    assert routes["assess"]["files"][-1] == "../bedrock-migration-assessment/SKILL.md"
    access_only = (skill_dir / "references/access-only.md").read_text(encoding="utf-8")
    assert "load `references/execute-prep.md` before AC3" in access_only
    # The one read of execute.md access-only makes is scoped to the Endpoint policy section, never Phase C.
    flat = " ".join(access_only.split())
    sentences = [s for s in re.split(r"(?<=[.])\s+(?=[A-Z*`(-])", flat) if "references/execute.md" in s]
    assert sentences
    for sentence in sentences:
        assert "read only that section" in sentence and "do not load the rest of that file" in sentence, sentence
    assert "**Load `$BMA_BASE/SKILL.md`**" in (skill_dir / "references/assess.md").read_text(encoding="utf-8")
    # The files each route loads hold no step of the other mode.
    for rel in ("references/execute-prep.md", "references/execute.md"):
        text = (skill_dir / rel).read_text(encoding="utf-8")
        assert "\n## Access-only mode" not in text and not re.search(r"\n### AC\d", text), rel
    for rel in ("references/access-only.md", "references/execute-prep.md"):
        text = (skill_dir / rel).read_text(encoding="utf-8")
        assert "\n## Phase C" not in text and not re.search(r"\n### C\d", text), rel


def test_llm_to_bedrock_access_only_resolves_its_own_paths() -> None:
    """claude-apps-to-bedrock loads access-only.md without llm-to-bedrock's SKILL.md, so the file defines
    the paths it uses in terms of <SKILL_BASE>."""
    access_only = " ".join((SKILLS / "llm-to-bedrock/references/access-only.md").read_text(encoding="utf-8").split())
    assert "`$SCRIPTS` = `<SKILL_BASE>/scripts`" in access_only
    assert "`$HELPERS` = `<SKILL_BASE>/references/helpers`" in access_only
    assert "every `references/...` path below resolves under `<SKILL_BASE>`" in access_only
    claude_apps = (SKILLS / "claude-apps-to-bedrock/SKILL.md").read_text(encoding="utf-8")
    assert "`<SKILL_BASE>/../llm-to-bedrock/references/access-only.md`" in claude_apps
    assert "## Access-only mode" not in claude_apps


def test_llm_to_bedrock_failure_handling_names_the_file_holding_c7() -> None:
    """An abort before Phase C has not loaded execute.md, so the router names it wherever it cites C7."""
    router = (SKILLS / "llm-to-bedrock/SKILL.md").read_text(encoding="utf-8")
    failure = " ".join(router[router.index("## Failure handling"):router.index("## Contextual offers")].split())
    assert "C7" in failure
    for sentence in re.split(r"(?<=[.])\s+", failure):
        if "C7" in sentence:
            assert "`references/execute.md` § C7 (read only that section)" in sentence, sentence


def test_llm_to_bedrock_router_holds_no_mode_procedure() -> None:
    router = (SKILLS / "llm-to-bedrock" / "SKILL.md").read_text(encoding="utf-8")
    for heading in ("## Step 1.5", "## Phase A", "## Phase B", "## Phase C", "## Access-only mode",
                    "## Endpoint policy", "## Inline mode"):
        assert f"\n{heading}" not in router, heading


# Files a phase body loads on every run that the first manifests left off their always-on route. Each entry is
# (skill, route, file on the route, phase file that loads it, text in that phase file naming the file). This is not
# the general "every unconditional load is listed" check (a later item); it pins the omissions found in review so
# they cannot return, and ties each one to the sentence in the phase file that makes it unconditional.
BODY_LOADS = [
    ("agent-advisor", "generate (always-on)", "references/report-shell.md", "references/phases/generate/generate-report.md", "references/report-shell.md"),
    ("agent-advisor", "generate (always-on)", "references/report-help-banner.md", "references/phases/generate/generate-report.md", "references/report-help-banner.md"),
    ("agent-advisor", "poc (always-on)", "references/report-shell.md", "references/phases/poc/poc-report.md", "references/report-shell.md"),
    ("agent-advisor", "poc (always-on)", "references/report-help-banner.md", "references/phases/poc/poc-report.md", "references/report-help-banner.md"),
    ("heroku-to-aws", "estimate (always-on)", "references/vendored/estimate/cost-export-inputs.md", "references/phases/estimate/estimate-cost-engine.md", "cost-export-inputs.md"),
    ("heroku-to-aws", "estimate (always-on)", "references/vendored/estimate/pricing-mode.md", "references/phases/estimate/estimate-cost-engine.md", "pricing-mode.md"),
    ("heroku-to-aws", "estimate (always-on)", "references/vendored/estimate/ri-sp-eligibility.md", "references/phases/estimate/estimate-cost-engine.md", "ri-sp-eligibility.md"),
    ("heroku-to-aws", "workshop (always-on)", "references/vendored/workshop/workshop-invariants.md", "references/phases/workshop/workshop-assemble.md", "workshop-invariants.md"),
    ("render-to-aws", "discover (always-on)", "references/shared/deterministic-identities.md", "references/phases/discover/discover-assemble.md", "deterministic-identities.md"),
    ("render-to-aws", "workshop (always-on)", "references/vendored/workshop/workshop-invariants.md", "references/phases/workshop/workshop.md", "workshop-invariants.md"),
]


@pytest.mark.parametrize("skill,route,listed,phase_file,named", BODY_LOADS)
def test_routes_list_the_body_loads_the_review_found_missing(skill: str, route: str, listed: str, phase_file: str, named: str) -> None:
    assert listed in _manifest(skill)["routes"][route]["files"], f"{skill} {route} omits {listed}"
    assert (SKILLS / skill / listed).is_file(), listed
    assert named in (SKILLS / skill / phase_file).read_text(encoding="utf-8"), f"{phase_file} no longer names {named}"


def test_bedrock_design_route_lists_every_always_guide_design_ai_returns() -> None:
    """scripts/design-ai.py puts every ALWAYS_GUIDES entry in guides[] on every run and design-ai.md says to load them all;
    read the list from the script so the route cannot drift from it."""
    skill = SKILLS / "bedrock-migration-assessment"
    source = (skill / "scripts" / "design-ai.py").read_text(encoding="utf-8")
    block = re.search(r"ALWAYS_GUIDES\s*=\s*\((.*?)\)\n", source, re.S).group(1)
    guides = re.findall(r'"([^"]+\.md)"', block)
    assert len(guides) == 8, guides
    guide_dir = re.search(r'GUIDE_DIR\s*=\s*"([^"]+)"', source).group(1)
    route = _manifest("bedrock-migration-assessment")["routes"]["design"]["files"]
    missing = [g for g in guides if f"{guide_dir}/{g}" not in route]
    assert missing == [], f"design route omits ALWAYS_GUIDES entries: {missing}"
    assert "load every file listed" in (skill / "references/phases/design/design-ai.md").read_text(encoding="utf-8")
