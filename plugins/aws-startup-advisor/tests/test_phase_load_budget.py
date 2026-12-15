"""Tests for tools/phase-load-budget.py and the migration skills' phase-load manifests.

The budget lint measures each phase route's unconditional instruction load against the
budget the skill itself declares. A manifest path that stops existing must fail (a phase
file moved), an over-budget route must warn without --strict and fail with it, and every migration skill's
manifest must name only files that exist and that the phase orchestrators load, including every
file a listed file loads outside a branch.
"""
from __future__ import annotations

import importlib.util
import json
import os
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


# Unconditional nested loads, for every migration skill: skill -> file listed on a route -> files its body always
# loads. Built from each file's own "Load `x.md`" sentences that sit outside any branch; a phase orchestrator's
# frontmatter `_fragments` and `_knowledge` are left out because test_dsl_fragments_sit_on_the_right_route and the
# manifests already cover them. When a change adds an unconditional load, add it here and to the manifest: the
# route test below fails if the manifest lags, and the discovery test fails if this map lags. Conditional loads stay
# out, for example gcp-to-aws's Decision-gate choice A report-decision-core.md in estimate.md, the per-provider
# discover-*-api.md files, and the design-refs behind an inventory type.
NESTED_UNCONDITIONAL: dict[str, dict[str, list[str]]] = {
    "gcp-to-aws": {
        "references/phases/discover/discover-iac.md": [
            "references/shared/schema-discover-iac.md",
            "references/shared/schema-graviton.md",
        ],
        "references/phases/estimate/estimate-infra.md": [
            "references/shared/schema-estimate-infra.md",
            "references/shared/handoff-gates.md",
            "references/vendored/estimate/cost-export-inputs.md",
            "references/phases/estimate/estimate-infra-observability.md",
        ],
        "references/phases/generate/generate-artifacts-report.md": [
            "references/shared/validate-artifacts.md",
            "references/shared/report-decision-core.md",
            "references/vendored/report/report-appendix-skeleton.md",
            "references/vendored/report/report-decision-core.md",
        ],
        # The report dispatch unit. Its `_assemble` file (generate-artifacts-report.md) is frontmatter, which the
        # report worker runs; test_generate_report_contract_is_counted_on_the_report_worker_route checks that.
        "references/phases/generate/generate-report.md": [
            "references/shared/validate-artifacts.md",
            "references/shared/validate-migration-report.md",
        ],
        "references/shared/report-decision-core.md": ["references/vendored/report/report-decision-core.md"],
        "references/phases/discover/discover.md": [
            "references/phases/discover/discover-preview.md",
            "references/shared/handoff-gates.md",
        ],
        "references/phases/discover/discover-app-code.md": [
            "references/shared/schema-graviton.md",
            "references/shared/graviton.md",
        ],
        # Steps 5-8 (the AI profile build) moved to this sub-file, loaded by discover-app-code.md
        # only when the AI Detection Gate passes. Inside it, Step 8 always loads the AI schema.
        "references/phases/discover/discover-app-code-ai.md": [
            "references/shared/schema-discover-ai.md",
        ],
        "references/shared/graviton.md": ["references/vendored/design/graviton-core.md"],
        "references/phases/clarify/clarify-assemble.md": ["references/shared/handoff-gates.md"],
        "references/phases/design/design.md": ["references/shared/handoff-gates.md"],
        "references/phases/estimate/estimate.md": [
            "references/shared/handoff-gates.md",
            "references/shared/pricing-cache.md",
        ],
        # The docs file is generate.md's frontmatter `_assemble`, which the rw worker runs; the worker route lists it
        # and test_gcp_generate_routes_count_each_file_in_the_window_that_loads_it checks that.
        "references/phases/generate/generate.md": [
            "references/phases/generate/generate-report.md",
            "references/shared/handoff-gates.md",
        ],
        "references/phases/generate/generate-infra.md": ["references/shared/migration-complexity.md"],
        "references/phases/generate/generate-billing.md": ["references/shared/migration-complexity.md"],
    },
    "render-to-aws": {
        "references/phases/discover/discover.md": ["references/vendored/migration/aws-sign-in-nudge.md"],
        "references/phases/discover/discover-assemble.md": ["references/shared/deterministic-identities.md"],
        "references/phases/workshop/workshop.md": ["references/vendored/workshop/workshop-invariants.md"],
        "references/phases/generate/generate-artifacts-report.md": [
            "references/shared/report-decision-core.md",
            "references/vendored/report/report-appendix-skeleton.md",
            "references/vendored/report/report-decision-core.md",
        ],
        "references/shared/report-decision-core.md": ["references/vendored/report/report-decision-core.md"],
    },
    "bedrock-migration-assessment": {
        "references/vendored/ai/ai-anthropic-to-bedrock.md": ["references/vendored/ai/bedrock-endpoint-policy.md"],
    },
    "agent-advisor": {
        "references/phases/clarify/clarify.md": ["references/decision-refs/maturity-readiness.md"],
        "references/phases/design/design.md": [
            "references/decision-refs/freshness.md",
            "references/decision-refs/maturity-readiness.md",
        ],
        "references/phases/generate/generate.md": [
            "references/diagram/build-diagram.md",
            "references/output-templates/recommendation-doc.md",
        ],
        "references/phases/generate/generate-report.md": ["references/report-shell.md", "references/report-help-banner.md"],
        "references/phases/poc/poc-report.md": ["references/report-shell.md", "references/report-help-banner.md"],
        "references/phases/migration-plan/migration-plan.md": [
            "references/diagram/build-diagram.md",
            "references/report-help-banner.md",
        ],
    },
    "azure-to-aws": {
        "references/phases/estimate/estimate.md": ["references/vendored/estimate/pricing-mode.md"],
        "references/phases/estimate/estimate-infra.md": [
            "references/vendored/estimate/cost-export-inputs.md",
            "references/vendored/estimate/pricing-mode.md",
        ],
        "references/phases/generate/generate-artifacts-report.md": [
            "references/shared/report-decision-core.md",
            "references/vendored/report/report-appendix-skeleton.md",
            "references/vendored/report/report-decision-core.md",
        ],
        "references/shared/report-decision-core.md": ["references/vendored/report/report-decision-core.md"],
        "references/phases/workshop/workshop-refresh.md": ["references/vendored/workshop/workshop-invariants.md"],
    },
    "heroku-to-aws": {
        "references/phases/discover/discover.md": ["references/vendored/migration/aws-sign-in-nudge.md"],
        "references/phases/estimate/estimate-assemble.md": ["references/vendored/estimate/cost-export-inputs.md"],
        "references/phases/estimate/estimate-cost-engine.md": [
            "references/vendored/estimate/cost-export-inputs.md",
            "references/vendored/estimate/pricing-mode.md",
            "references/vendored/estimate/ri-sp-eligibility.md",
        ],
        "references/phases/generate/generate-terraform.md": ["references/phases/generate/generate-design-flags.md"],
        "references/phases/generate/generate-guide-worker.md": [
            "references/phases/generate/generate-design-flags.md",
            "references/phases/generate/generate-docs.md",
        ],
        "references/phases/generate/generate-docs.md": ["references/phases/generate/generate-design-flags.md"],
        "references/phases/generate/generate-report-worker.md": ["references/phases/generate/generate-report.md"],
        "references/phases/generate/generate-report.md": ["references/vendored/report/report-appendix-skeleton.md"],
        "references/phases/workshop/workshop-assemble.md": ["references/vendored/workshop/workshop-invariants.md"],
        "references/phases/workshop/workshop-refresh.md": ["references/vendored/workshop/workshop-invariants.md"],
    },
    "llm-to-bedrock": {
        "SKILL.md": ["../knowledge-base-for-startups/references/offers.md"],
        "references/access-only.md": ["references/execute-prep.md"],
        "references/assess.md": ["../bedrock-migration-assessment/SKILL.md"],
    },
}


# A dispatched worker's route lists the phase file the worker reads, but the worker skips that file's main-window
# steps, so the loads in those steps count on the main-window route only. Each entry needs a reason.
WORKER_WINDOW_ROUTES: dict[tuple[str, str], dict] = {
    ("gcp-to-aws", "generate: rw worker (infra run)"): {
        "parent": "references/phases/generate/generate.md",
        "main_window_route": "generate (always-on)",
        "main_window_only": [
            "references/phases/generate/generate-report.md",
            "references/shared/handoff-gates.md",
        ],
        "reason": "generate.md § Dispatch: the worker loads only its fragments, the files they load and the docs "
                  "assembler. The HTML Report step and Phase Completion run in the main window.",
    },
    ("gcp-to-aws", "generate: report worker"): {
        "parent": "references/phases/generate/generate-report.md",
        "main_window_route": "generate (always-on)",
        "main_window_only": ["references/shared/validate-migration-report.md"],
        "reason": "generate-report.md Step B: the report worker skips every step marked (MAIN WINDOW) and runs only "
                  "the `_assemble` unit. Step C, which loads the report validator's file, runs in the main window. "
                  "validate-artifacts.md stays on the worker route because the unit's own Step 0 loads it.",
    },
}


def test_nested_map_covers_every_migration_skill() -> None:
    assert set(NESTED_UNCONDITIONAL) == set(MIGRATION_SKILLS)


def test_worker_window_routes_are_live() -> None:
    """Each worker-window exemption names a real route that lists the parent, leaves out only loads the map knows,
    and has a main-window route that does list them, so an exempt load is always measured somewhere."""
    for (skill, route), entry in WORKER_WINDOW_ROUTES.items():
        routes = _manifest(skill)["routes"]
        assert entry["reason"], (skill, route)
        assert entry["parent"] in routes[route]["files"], (skill, route)
        assert set(entry["main_window_only"]) <= set(NESTED_UNCONDITIONAL[skill][entry["parent"]]), (skill, route)
        main = set(routes[entry["main_window_route"]]["files"])
        assert entry["parent"] in main and set(entry["main_window_only"]) <= main, (skill, route)
    dispatch = (GCP / "references/phases/generate/generate.md").read_text(encoding="utf-8")
    dispatch = dispatch[dispatch.index("### Dispatch (worker)"):dispatch.index("### Stage 2 dirty-state")]
    assert "it loads only its fragments, the files they load, and the docs assembler" in dispatch


@pytest.mark.parametrize("skill", sorted(NESTED_UNCONDITIONAL))
def test_manifest_routes_include_every_nested_unconditional_load(skill: str) -> None:
    for route, spec in _manifest(skill)["routes"].items():
        files = set(spec["files"])
        worker = WORKER_WINDOW_ROUTES.get((skill, route), {})
        for parent, children in NESTED_UNCONDITIONAL[skill].items():
            if parent in files:
                for child in children:
                    if parent == worker.get("parent") and child in worker["main_window_only"]:
                        assert child not in files, f"{skill}/{route}: the worker never loads {child}; it counts on the main-window route"
                        continue
                    assert child in files, f"{skill}/{route}: {parent} always loads {child}, which the route does not list"


@pytest.mark.parametrize("skill", sorted(NESTED_UNCONDITIONAL))
def test_nested_map_matches_the_phase_files(skill: str) -> None:
    """Every parent and child in the map exists, and the parent names the child (so the map cannot drift from the docs)."""
    skill_dir = SKILLS / skill
    for parent, children in NESTED_UNCONDITIONAL[skill].items():
        assert (skill_dir / parent).is_file(), f"{skill}: {parent} does not exist"
        text = (skill_dir / parent).read_text(encoding="utf-8")
        for child in children:
            assert (skill_dir / child).is_file(), f"{skill}: {parent} -> {child}: {child} does not exist"
            assert Path(child).name in text, f"{skill}: {parent} no longer names {Path(child).name}"


# Loads the discovery test below reads as unconditional but that a branch the heuristic cannot see guards. Keep this
# to a handful; when a new conditional form shows up, tighten the heuristic first. Each entry needs a reason.
CONDITIONAL_LOADS: dict[tuple[str, str], dict] = {
    ("gcp-to-aws", "references/phases/discover/discover-iac.md"): {
        "children": [
            "references/clustering/terraform/classification-rules.md",
            "references/clustering/terraform/typed-edges-strategy.md",
            "references/clustering/terraform/depth-calculation.md",
            "references/clustering/terraform/clustering-algorithm.md",
        ],
        "reason": "Steps 3-6 run only on the full path; Step 2.5 sends <= 8 primary resources to Step 3S and says 'Skip Steps 3-6'.",
    },
    ("azure-to-aws", "references/phases/discover/discover.md"): {
        "children": ["references/vendored/migration/upfront-credits.md"],
        "reason": "Rendered once on a fresh run only; a resumed run skips it (gcp-to-aws's Discover route leaves the same notice off).",
    },
    ("heroku-to-aws", "references/phases/discover/discover.md"): {
        "children": ["references/vendored/migration/upfront-credits.md"],
        "reason": "Same as azure-to-aws: rendered once right after _init resolves to a fresh run, skipped on resume or re-entry.",
    },
    ("gcp-to-aws", "references/phases/generate/generate-artifacts-infra.md"): {
        "children": ["references/vendored/compliance/compliance-core.md"],
        "reason": "compliance.tf is emitted, and compliance-core.md loaded, only when the normalized compliance array holds a real regime (Step 1.5); a []/none/unknown run creates no file and reads neither.",
    },
    ("azure-to-aws", "references/phases/generate/generate-artifacts-infra.md"): {
        "children": ["references/vendored/compliance/compliance-core.md"],
        "reason": "Mirrors the gcp-to-aws entry: Step 1.6 emits compliance.tf and loads compliance-core.md only when design_constraints.compliance holds a real regime (soc2/pci/hipaa/fedramp/gdpr/ccpa); a []/none/unknown run does not create the file and reads neither.",
    },
    ("bedrock-migration-assessment", "references/vendored/ai/ai-migration-guardrails.md"): {
        "children": ["references/vendored/ai/ai-security-core.md"],
        "reason": "design-ai.md loads ai-migration-guardrails.md only when agentic_profile.is_agentic (its line 9); ai-security-core.md loads with it, so a non-agentic run reads neither.",
    },
}

# Discovery heuristic. A load is a sentence that tells the agent to load, read, follow, execute or render a backticked
# `.md` path, outside every branch form: an IF/When/Only if/Unless/Otherwise/Choice heading, section guard or list item
# (and everything nested under it), a decision-gate choice (`→`), a keyed "first line that matches" list item, a
# {{IF}}...{{ENDIF}} block, a table row, a fenced block or HTML comment, or a condition before the verb or after the
# path in the same sentence. Frontmatter (`_fragments`, `_assemble`, `_knowledge`, `_when`) is skipped; the DSL test and the
# manifests own it.
_LOAD_TOKEN = re.compile(r"`([^`\s]+\.md)[^`]*`")
_LOAD_VERB = re.compile(r"\b(load|loads|read|follow|following|execute|render)\b(?!-)", re.I)  # not "follow-up"
_HEAD_COND = re.compile(r"\b(if|when|whenever|only|unless|otherwise|else|for each|for every|choice|instead)\b|\bfor\s+`|→|=>", re.I)
_NEGATION = re.compile(r"\b(do not|don't|never|not|nothing|no)\b", re.I)
_TAIL_COND = re.compile(r"^[^.]*?\b(when|if|unless|only)\b", re.I)
_BRANCH_HEAD = re.compile(r"^\s*(?:[-*+]|\d+[.)])?\s*(?:\*\*)?\s*(IF|If|When|Only if|Only when|Unless|Otherwise|ELSE|Else|Choice)\b")
_SECTION_COND = re.compile(r"\((?:only if|only when|optional|conditional)\b|\bOptional\b", re.I)
_SECTION_GUARD = re.compile(r"^[_*>\s]*(Run only when|Only when|Only if|Only run|Skip (?:this|entirely)|When |If |IF )")
_KEYED_ITEM = re.compile(
    r"^(?:[-*+]|\d+[.)])\s+[^:]*`[^`]+`[^:]*\b(is|are|has|have|does not exist|exists|lists|names|equals|is not)\b[^:]*:\s")
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s")
_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\**\s+(?=[A-Z*`(>])")
# Skill-level loads (every DSL manifest's _what_this_is says so), not a phase file's.
_SKILL_LEVEL_LOADS = {"SKILL.md", "references/vendored/dsl/INTERPRETER.md", "references/vendored/telemetry/PROTOCOL.md"}


def _body_units(text: str) -> list[tuple[str, bool]]:
    """Split a Markdown body (frontmatter dropped) into paragraphs and list items, each flagged True inside a branch."""
    if text.startswith("---\n"):
        text = text[text.find("\n---", 4) + 4:]
    units: list[tuple[str, bool]] = []
    buf: list[str] = []
    buf_branch = False
    fence = ""  # the open fence's marker; a ``` inside a ```` block does not close it
    comment = section_first = False
    if_depth = 0
    branch_indent: int | None = None  # -1: the whole section is a branch; n >= 0: a branch list item at indent n

    def flush() -> None:
        if buf:
            units.append((" ".join(buf), buf_branch))
        buf.clear()

    for ln in text.split("\n"):
        ln = re.sub(r"^(\s*>)+\s?", "", ln)
        s = ln.strip()
        marker = re.match(r"(`{3,}|~{3,})", s)
        if marker and (not fence or (marker.group(1).startswith(fence) and s == marker.group(1))):
            fence = "" if fence else marker.group(1)
            flush()
            continue
        if fence:
            continue
        if comment:
            comment = "-->" not in s
            continue
        if s.startswith("<!--"):
            comment = "-->" not in s
            flush()
            continue
        bare = re.sub(r"`[^`]*`", "", s)  # a `{{IF x}}` named in inline code is prose, not a block
        closes = len(re.findall(r"\{\{\s*(?:/IF|END\s*IF)\b", bare))
        if_depth += len(re.findall(r"\{\{\s*#?IF\b", bare))
        if not s or s.startswith("|"):
            flush()
            if_depth = max(0, if_depth - closes)
            continue
        indent = len(ln) - len(ln.lstrip())
        is_item = bool(_LIST_ITEM.match(ln))
        if s.startswith("#"):
            flush()
            branch_indent = -1 if _BRANCH_HEAD.match(s.lstrip("# ")) or _SECTION_COND.search(s) else None
            if_depth = max(0, if_depth - closes)
            section_first = True
            continue
        if section_first and _SECTION_GUARD.match(s):
            branch_indent = -1
        section_first = False
        if branch_indent is not None and branch_indent >= 0 and indent <= branch_indent and (is_item or indent == 0):
            branch_indent = None
        if is_item:
            flush()
        in_branch = if_depth > 0 or (branch_indent is not None and (branch_indent == -1 or indent > branch_indent))
        if is_item and branch_indent is None and (_BRANCH_HEAD.match(ln) or "→" in s or _KEYED_ITEM.match(s)):
            branch_indent = indent
            in_branch = True
        if not buf:
            buf_branch = in_branch
        buf.append(s)
        if_depth = max(0, if_depth - closes)
    flush()
    return units


def test_body_units_close_an_if_block_at_endif() -> None:
    """A load inside {{IF}}...{{ENDIF}} is in a branch and one after {{ENDIF}} is not. An inline `{{IF y}}` is prose,
    and a ```bash block inside a ```` block stays code (so `c.md` is skipped and `d.md` is found)."""
    text = ("Mentions `{{IF y}}` in prose.\n\n{{IF has_x}}\nLoad `a.md` and follow it.\n{{ENDIF}}\n\n"
            "Load `b.md` and follow it.\n\n````markdown\n```bash\nLoad `c.md` and follow it.\n```\n````\n\n"
            "Load `d.md` and follow it.\n")
    assert [branch for unit, branch in _body_units(text) if "Load `" in unit] == [True, False, False]


def _resolve(skill_dir: Path, token: str) -> str | None:
    """A backticked path as the manifests write it (relative to the skill dir), or None when it names no file."""
    token = token.split("#")[0]
    for candidate in (skill_dir / token, skill_dir / "references" / token):
        if candidate.is_file():
            return Path(os.path.relpath(candidate, skill_dir)).as_posix()
    if "/" not in token:
        hits = list((skill_dir / "references").rglob(token))
        if len(hits) == 1:
            return hits[0].relative_to(skill_dir).as_posix()
    return None


def _load_sentences(skill_dir: Path, rel: str) -> list[tuple[str, str]]:
    """(child, sentence) for every load sentence in `rel` that sits outside a branch and names a file."""
    found = []
    for unit, in_branch in _body_units((skill_dir / rel).read_text(encoding="utf-8")):
        if in_branch:
            continue
        for sentence in _SENTENCE_BREAK.split(unit):
            for tok in _LOAD_TOKEN.finditer(sentence):
                before = sentence[:tok.start()]
                verbs = list(_LOAD_VERB.finditer(before))
                if not verbs:
                    continue
                verb = verbs[-1]
                gap, head, tail = before[verb.end():], before[:verb.start()], sentence[tok.end():]
                if len(gap.split()) > 6 or re.search(r"[:;`]", gap) or re.search(r"\bof\s*$", gap):
                    continue
                if verb.group(1).lower() == "render" and not re.match(r"\s*(it\b|\(|$)", gap):
                    continue  # "Render" the platform, not "render it"
                if re.match(r"loads this file\b", sentence[verb.start():], re.I):
                    continue  # "`SKILL.md` loads this file after X (`x.md`)" says when this file loads, not a load of x.md
                if re.match(r"read by\b", sentence[verb.start():], re.I):
                    continue
                if _HEAD_COND.search(head) or _NEGATION.search(head) or _NEGATION.search(gap) or _TAIL_COND.match(tail):
                    continue
                child = _resolve(skill_dir, tok.group(1))
                if child is not None:
                    found.append((child, " ".join(sentence.split())))
    return found


def _owned_elsewhere(skill_dir: Path, routes: dict, parent: str, child: str) -> bool:
    """Loads another test or route already measures: the parent itself, a skill-level load, another phase's file (a
    transition or re-run, measured on that phase's routes), a fragment or assembler the parent's own phase declares
    in DSL frontmatter (`_fragments`, `_assemble`), or the first file of a conditional route this parent orchestrates."""
    if child == parent or child in _SKILL_LEVEL_LOADS:
        return True
    p_phase = re.match(r"references/phases/([^/]+)/", parent)
    c_phase = re.match(r"references/phases/([^/]+)/", child)
    if p_phase and c_phase and p_phase.group(1) != c_phase.group(1):
        return True
    if p_phase:
        orch = skill_dir / "references" / "phases" / p_phase.group(1) / f"{p_phase.group(1)}.md"
        text = orch.read_text(encoding="utf-8") if orch.is_file() else ""
        front = text[4:text.find("\n---", 4)] if text.startswith("---\n") else ""
        if child in {"references/" + f for f in re.findall(r"_file: (\S+)", front)}:
            return True
    return any(s["orchestrator"] == parent and parent not in s["files"] and s["files"][0] == child for s in routes.values())


@pytest.mark.parametrize("skill", sorted(NESTED_UNCONDITIONAL))
def test_every_unconditional_body_load_is_in_the_map(skill: str) -> None:
    """A file on a route that loads another file outside any branch must have that load in NESTED_UNCONDITIONAL (or
    in CONDITIONAL_LOADS, with a reason). With the route test above, a new always-loaded file cannot go unmeasured."""
    skill_dir = SKILLS / skill
    routes = _manifest(skill)["routes"]
    missing = []
    for route, spec in routes.items():
        for parent in spec["files"]:
            if not (skill_dir / parent).is_file():
                continue  # test_every_migration_skill_has_a_manifest_the_tool_accepts reports it
            known = set(NESTED_UNCONDITIONAL[skill].get(parent, ())) | set(
                CONDITIONAL_LOADS.get((skill, parent), {}).get("children", ()))
            for child, sentence in _load_sentences(skill_dir, parent):
                if child not in known and not _owned_elsewhere(skill_dir, routes, parent, child):
                    missing.append(f"{skill}/{route}: {parent} always loads {child}, which NESTED_UNCONDITIONAL "
                                   f"does not list: \"{sentence[:200]}\"")
    assert not missing, "\n".join(dict.fromkeys(missing))


# A route file whose tail the discovery scan cannot see (an unclosed fence, comment or {{IF}}), keyed to the text that
# opens the blind tail. Everything before the anchor must stay visible. Fix the file, not this list.
BLIND_TAIL = {
    ("heroku-to-aws", "references/phases/generate/generate-docs.md"): (
        "````\n### Template Variable Resolution\n\n| Variable | Source |",  # the L1017 copy; L772 has prose next
        "Fences mis-paired at L273/L946, so the ```` at L1017 never closes and L1017-1099 read as code; handoff "
        "PR 4b restructures this file.",
    ),
}


@pytest.mark.parametrize("skill", sorted(NESTED_UNCONDITIONAL))
def test_discovery_sees_the_end_of_every_route_file(skill: str) -> None:
    """A plain load appended to any route file is seen outside a branch, so an unbalanced fence, comment or {{IF}}
    cannot silently blind test_every_unconditional_body_load_is_in_the_map to the rest of a file. A BLIND_TAIL file
    must stay visible up to its anchor."""
    probe = "Load `__probe__.md` and follow it."
    on_route = {rel for spec in _manifest(skill)["routes"].values() for rel in spec["files"]}
    blind, stale = set(), set()
    for rel in sorted(on_route):
        path = SKILLS / skill / rel
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        seen = (probe, False) in _body_units(text + f"\n\n# Probe\n\n{probe}\n")
        if (skill, rel) in BLIND_TAIL:
            cut = text.rfind(BLIND_TAIL[(skill, rel)][0])
            if seen or cut < 0:
                stale.add(rel)
            elif (probe, False) not in _body_units(text[:cut] + f"\n\n# Probe\n\n{probe}\n\n" + text[cut:]):
                blind.add(rel)
        elif not seen:
            blind.add(rel)
    gone = sorted(rel for (s, rel) in BLIND_TAIL if s == skill and rel not in on_route)
    assert not blind, f"{skill}: the discovery test cannot see the end of {sorted(blind)}"
    assert not stale, f"{skill}: BLIND_TAIL lists {sorted(stale)}, which is now readable or lost its anchor; drop the entry"
    assert not gone, f"{skill}: BLIND_TAIL lists {gone}, which is on no route; drop the entry"


def test_conditional_loads_allowlist_is_live() -> None:
    """Every allowlisted parent and child exists, the parent still names the child, and every entry has a reason."""
    for (skill, parent), entry in CONDITIONAL_LOADS.items():
        skill_dir = SKILLS / skill
        assert entry["reason"].strip(), (skill, parent)
        assert (skill_dir / parent).is_file(), f"{skill}: {parent} does not exist"
        text = (skill_dir / parent).read_text(encoding="utf-8")
        for child in entry["children"]:
            assert (skill_dir / child).is_file(), f"{skill}: {parent} -> {child}: {child} does not exist"
            assert Path(child).name in text, f"{skill}: {parent} no longer names {Path(child).name}"


def test_estimate_route_excludes_the_decision_gate_only_load() -> None:
    """estimate.md loads report-decision-core.md only after Decision-gate choice A (branch), so the route must not list it."""
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    est = manifest["routes"]["estimate (infra route)"]["files"]
    assert "references/shared/report-decision-core.md" not in est


GCP_REPORT_UNIT = "references/phases/generate/generate-report.md"
GCP_REPORT_FILE = "references/phases/generate/generate-artifacts-report.md"
# What only the report worker's window reads: the report file and the report contract it loads.
GCP_REPORT_WORKER_ONLY = {
    GCP_REPORT_FILE,
    "references/shared/report-decision-core.md",
    "references/vendored/report/report-decision-core.md",
    "references/vendored/report/report-appendix-skeleton.md",
}
# What the main window reads for the report step: the dispatch unit and the two files whose commands it runs.
GCP_REPORT_MAIN_WINDOW = {
    GCP_REPORT_UNIT,
    "references/shared/validate-artifacts.md",
    "references/shared/validate-migration-report.md",
}


def test_generate_report_contract_is_counted_on_the_report_worker_route() -> None:
    """generate.md § HTML Report loads the dispatch unit generate-report.md, which hands the report file to a
    second `rw` worker. The report file and its contract count on that worker's route and on no other; the main
    window route counts the unit and the two validation files whose commands run there. generate.md must not
    load any report file itself, before the report step or at it."""
    import yaml
    routes = json.loads(MANIFEST.read_text(encoding="utf-8"))["routes"]
    report = routes["generate: report worker"]
    assert report["orchestrator"] == GCP_REPORT_UNIT and report["files"][0] == GCP_REPORT_UNIT
    assert set(report["files"]) == GCP_REPORT_WORKER_ONLY | {GCP_REPORT_UNIT, "references/shared/validate-artifacts.md"}
    for route, spec in routes.items():
        if route != "generate: report worker":
            hit = GCP_REPORT_WORKER_ONLY & set(spec["files"])
            assert not hit, f"{route} lists report files only the report worker loads: {sorted(hit)}"
    main = set(routes["generate (always-on)"]["files"])
    assert GCP_REPORT_MAIN_WINDOW <= main, sorted(GCP_REPORT_MAIN_WINDOW - main)

    unit = (GCP / GCP_REPORT_UNIT).read_text(encoding="utf-8")
    unit_fm = yaml.safe_load(unit[4:unit.index("\n---\n", 4)])
    assembled = "references/" + unit_fm["_assemble"]["_file"]
    assert assembled == GCP_REPORT_FILE and assembled in report["files"] and assembled not in main
    assert unit_fm["_exec"] == {"_agent": "rw"}

    text = (GCP / "references/phases/generate/generate.md").read_text(encoding="utf-8")
    assert re.search(r"^### HTML Report \(MAIN WINDOW", text, re.M), "the report step no longer says it runs in the main window"
    fm = text[4:text.index("\n---\n", 4)]
    assert "generate-artifacts-report.md" not in fm and "generate-report.md" not in fm, (
        "the report is dispatched from § HTML Report by generate-report.md, not from generate.md's frontmatter")
    assert not re.search(r"^>?\s*Load `?generate-artifacts-report\.md", text, re.M), (
        "generate.md loads the report file into the main window again")
    assert "> Load `generate-report.md` and run its steps in order." in text[text.index("### HTML Report"):]
    before_report = text[: text.index("### HTML Report")]
    # The Tier-basis check cites the report's "How to read cost tiers" section; that citation is a pointer, not a
    # load. Only the citation itself is exempt, so a load added anywhere else on the same line still fails.
    citation = "(`report-decision-core.md`, How to read cost tiers)"
    assert before_report.count(citation) == 1, "the Tier-basis citation moved or was reworded; update this exemption"
    for line in before_report.splitlines():
        rest = line.replace(citation, "")
        for path in GCP_REPORT_WORKER_ONLY | GCP_REPORT_MAIN_WINDOW:
            if path.rsplit("/", 1)[-1] in rest:
                raise AssertionError(f"generate.md names {path} before its HTML Report step: {line[:120]}")


# The routes SKILL.md § Context Budget quotes: the five always-on infra routes and Generate's two worker
# windows on an infra run. The conditional Generate routes (script templates, billing, startup programs,
# AI handoff) are measured but not quoted as figure lines there.
GCP_QUOTED_ROUTES = {
    "discover (Terraform + app code, no live capture)": "Discover",
    "clarify (infra route)": "Clarify",
    "design (infra route)": "Design",
    "estimate (infra route)": "Estimate",
    "generate (always-on)": "Generate",
    "generate: rw worker (infra run)": "Generate worker",
    "generate: report worker": "Generate report worker",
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


GCP_SCRIPT_ROUTES = {
    "generate: data migration script": "references/phases/generate/generate-artifacts-scripts-data.md",
    "generate: container migration script": "references/phases/generate/generate-artifacts-scripts-containers.md",
    "generate: secrets migration script": "references/phases/generate/generate-artifacts-scripts-secrets.md",
}


def test_gcp_lists_the_conditional_generate_routes_apart_from_the_infra_route() -> None:
    routes = _manifest("gcp-to-aws")["routes"]
    infra = set(routes["generate (always-on)"]["files"])
    conditional = {
        "generate: rw worker (infra run)": "references/phases/generate/generate-artifacts-scripts.md",
        "generate: billing-only plan": "references/phases/generate/generate-billing.md",
        "generate: billing skeleton artifacts": "references/phases/generate/generate-artifacts-billing.md",
        "generate: startup programs": "references/phases/generate/generate-startup-programs.md",
        "generate: AI handoff": "references/shared/ai-handoff.md",
        **GCP_SCRIPT_ROUTES,
    }
    for route, file in conditional.items():
        assert file in routes[route]["files"], route
        assert file not in infra, f"{file} loads only on a condition and must not inflate the infra route"
    # The scripts fragment loads each 02/03/04 template only when its Step 1 flag is true, so none of them may
    # sit on a window route every infra run pays.
    worker = set(routes["generate: rw worker (infra run)"]["files"])
    for route, file in GCP_SCRIPT_ROUTES.items():
        assert routes[route] == {"orchestrator": "references/phases/generate/generate-artifacts-scripts.md", "files": [file]}, route
        assert file not in worker, f"{file} loads only when its category is detected; the worker route must not list it"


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


GCP_GENERATE_WINDOWS = ("generate (always-on)", "generate: rw worker (infra run)", "generate: report worker")


def test_skill_md_quotes_the_three_turn_and_inline_generate_totals() -> None:
    """An infra run pays the main window and both worker windows. An inline host pays all three in one window,
    reading each file once. The conditional script templates add to the artifact worker window."""
    f = plb.Findings(); plb.check_manifest(MANIFEST, PLUGIN_ROOT, f)
    by_route = {e["route"]: e for e in f.report}
    total = sum(by_route[r]["loaded_lines"] for r in GCP_GENERATE_WINDOWS)
    routes = _manifest("gcp-to-aws")["routes"]
    union = {rel for r in GCP_GENERATE_WINDOWS for rel in routes[r]["files"]}
    inline = sum(plb.line_count(GCP / rel) for rel in union)
    budget = by_route["generate (always-on)"]["budget_lines"]
    scripts = [by_route[r]["loaded_lines"] for r in GCP_SCRIPT_ROUTES]
    worker_max = by_route["generate: rw worker (infra run)"]["loaded_lines"] + sum(scripts)
    for name in ("SKILL.md", "references/phase-load-manifest.json"):
        text = (GCP / name).read_text(encoding="utf-8")
        assert f"three turns ({total:,} lines)" in text or f"{total:,} lines across three turns" in text, (name, total)
        assert f"{inline:,} lines" in text, (name, inline)
        assert "({}, {} and {} lines)".format(*scripts) in text, (name, scripts)
        assert f"up to {worker_max:,} lines with all three" in text, (name, worker_max)
        # The inline window also holds the script templates when their flags are true.
        assert f"or up to {inline + sum(scripts):,} with all three script templates" in text, (name, inline)
    text = (GCP / "SKILL.md").read_text(encoding="utf-8")
    assert f"each file once: {inline:,} lines ({round(inline / budget, 2)}x)" in text, inline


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
