"""The Design model-choice matrix: the target the rule picks for each source, recomputed from the guides, and inputs plan accepts."""
from __future__ import annotations

import copy
import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import bma_design_matrix as matrix  # noqa: E402

BMA = matrix.PLUGIN_ROOT / "skills" / "bedrock-migration-assessment"
VENDORED = BMA / "references" / "vendored" / "ai"
DESIGN_DOC = (BMA / "references/phases/design/design-ai.md").read_text(encoding="utf-8")


def _module(name: str, file: str):
    spec = importlib.util.spec_from_file_location(name, BMA / "scripts" / file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


DESIGN = _module("bma_design_ai_matrix", "design-ai.py")
MATRIX = matrix.load()
ROWS = MATRIX["rows"]
SOURCES = MATRIX["sources"]
RULE_ROWS = [r for r in ROWS if r["group"] == "rule"]
SHARED = matrix.PLUGIN_ROOT / "skills" / "shared" / "ai"


def _tables(text: str) -> list[list[dict[str, str]]]:
    tables, header, rows = [], None, []
    for line in text.splitlines() + [""]:
        if line.startswith("|"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if header is None:
                header = cells
            elif not set("".join(cells)) <= set("-: "):
                rows.append(dict(zip(header, cells)))
        elif header is not None:
            tables.append(rows)
            header, rows = None, []
    return tables


def _cache_statuses() -> tuple[dict[str, list[str]], dict[str, list[str]]]:
    by_id: dict[str, list[str]] = {}
    by_name: dict[str, list[str]] = {}
    for table in _tables((VENDORED / "bedrock-pricing-cache.md").read_text(encoding="utf-8")):
        for row in table:
            if "Status" not in row:
                continue
            by_name.setdefault(row.get("Model", ""), []).append(row["Status"])
            if row.get("Model ID", "—") not in ("—", ""):
                by_id.setdefault(matrix.base_id(row["Model ID"]), []).append(row["Status"])
    return by_id, by_name


def _capability_table() -> dict[str, dict[str, str]]:
    text = (VENDORED / "ai-model-lifecycle.md").read_text(encoding="utf-8")
    section = text[text.index("## Capability Constraints"):text.index("## Legacy / EOL Models")]
    table = next(t for t in _tables(section) if t and "Image input" in t[0])
    return {re.search(r"`([^`]+)`", r["Model ID"]).group(1): r for r in table}


# --------------------------------------------------------------------------- shape

def test_rows_have_unique_ids_known_sources_and_a_selection_basis() -> None:
    assert len({r["id"] for r in ROWS}) == len(ROWS)
    for row in ROWS:
        assert row["source"] in SOURCES and row["selection_basis"] in DESIGN.SELECTION_BASES and row["allowed"] and row["basis"], row["id"]
        assert (row["group"] == "capability") == (row["selection_basis"] == "capability"), row["id"]
    assert {r["selection_basis"] for r in ROWS} == set(DESIGN.SELECTION_BASES) - {"user_named"}
    assert not [k for r in ROWS for k in r["preferences"] if k in DESIGN.REMOVED_PREFERENCES]


@pytest.mark.parametrize("row", ROWS, ids=[r["id"] for r in ROWS])
def test_row_preferences_use_only_pinned_values(row) -> None:
    assert set(row["preferences"]) == set(DESIGN.PREFERENCE_VALUES), row["id"]
    for key, value in row["preferences"].items():
        assert value in DESIGN.PREFERENCE_VALUES[key], (row["id"], key, value)


def test_fixtures_readme_counts_match_the_matrix() -> None:
    readme = (matrix.FIXTURES / "README.md").read_text(encoding="utf-8")
    entry = next(line for line in readme.splitlines() if line.startswith("- `bma-design-model-matrix/`"))
    counts = {g: sum(r["group"] == g for r in ROWS) for g in ("rule", "capability")}
    assert f"The {counts['rule']} `rule` rows" in entry and f"{counts['capability']} `capability` rows" in entry
    assert "ai_priority" not in entry and "pairwise" not in entry


# --------------------------------------------------------------------------- coverage

@pytest.mark.parametrize("key", list(DESIGN.PREFERENCE_VALUES))
def test_every_pinned_value_appears_in_a_row(key) -> None:
    assert {r["preferences"][key] for r in ROWS} == set(DESIGN.PREFERENCE_VALUES[key])


def test_every_non_text_capability_has_a_row() -> None:
    caps = {SOURCES[r["source"]]["capability"] for r in ROWS if r["selection_basis"] == "capability"}
    assert caps == {"embedding", "image_generation", "speech_to_text", "text_to_speech"}


# --------------------------------------------------------------------------- the expected targets

def test_a_rule_row_expects_exactly_one_target() -> None:
    for row in RULE_ROWS:
        assert len(row["allowed"]) == 1 and not row["allowed"][0].endswith("*"), row["id"]


def test_a_same_model_source_keeps_its_model_whatever_the_input_or_volume() -> None:
    for row in RULE_ROWS:
        same = SOURCES[row["source"]]["same_model"]
        assert (row["selection_basis"] == "same_model") == bool(same), row["id"]
        if same:
            assert row["allowed"] == [same], row["id"]
    seen = {(r["preferences"]["ai_vision"], r["preferences"]["ai_token_volume"]) for r in RULE_ROWS if r["selection_basis"] == "same_model"}
    assert {v for v, _ in seen} == set(DESIGN.PREFERENCE_VALUES["ai_vision"]) and {t for _, t in seen} == set(DESIGN.PREFERENCE_VALUES["ai_token_volume"])


def test_a_source_always_gets_the_same_target() -> None:
    by_source: dict[str, set] = {}
    for row in RULE_ROWS:
        by_source.setdefault(row["source"], set()).add(tuple(row["allowed"]))
    assert all(len(targets) == 1 for targets in by_source.values()), by_source


def _display_names() -> dict[str, str]:
    return {k: v["display_name"] for k, v in json.loads((SHARED / "bedrock-pricing.json").read_text(encoding="utf-8"))["models"].items()}


def _names_match(model_id: str, guide_name: str) -> bool:
    display = _display_names().get(model_id, "")
    return bool(display) and all(word in display.split() for word in guide_name.split())


def _option_a_rows() -> list[dict[str, str]]:
    text = (SHARED / "ai-openai-to-bedrock.md").read_text(encoding="utf-8")
    section = text[text.index("Option A tier mapping:"):text.index("Option A is subject to the same region gate")]
    return _tables(section)[0]


@pytest.mark.parametrize("row", [r for r in RULE_ROWS if r["selection_basis"] == "same_vendor_tier"], ids=lambda r: r["id"])
def test_a_same_vendor_row_is_the_option_a_tier_the_openai_guide_lists(row) -> None:
    assert row["guide_file"] == "ai-openai-to-bedrock.md"
    hits = [r for r in _option_a_rows() if row["guide_source"] in r["Source tier"]]
    assert len(hits) == 1, (row["id"], row["guide_source"])
    assert hits[0]["Bedrock GPT target"].split(";")[0].strip() == row["guide_target"], row["id"]
    assert _names_match(row["allowed"][0], row["guide_target"]), row["id"]


PRICE = re.compile(r"\$(\d+(?:\.\d+)?) / \$(\d+(?:\.\d+)?)")


def _blended(pair: tuple[str, str]) -> float:
    return (2 * float(pair[0]) + float(pair[1])) / 3


def _gemini_candidates(guide_source: str) -> tuple[float, list[tuple[str, float]]]:
    """The source's blended price and each Bedrock match the Gemini guide lists for it, with its blended price."""
    text = (SHARED / "ai-gemini-to-bedrock.md").read_text(encoding="utf-8")
    section = text[text.index("## Gemini → Bedrock Model Mapping"):text.index("## Decision Paths by Priority")]
    rows = [r for t in _tables(section) for r in t if r.get("Gemini Model") == guide_source]
    assert rows, guide_source
    source = _blended(PRICE.search(rows[0]["Price (in/out per 1M)"]).groups())
    found = []
    for r in rows:
        matches = [re.split(r" \(| with | for | when ", m.strip())[0] for m in r["Best Bedrock Match"].split(";")]
        prices = PRICE.findall(r["Bedrock Price"])
        assert len(prices) >= len(matches), (guide_source, r["Bedrock Price"])
        found += [(name, _blended(price)) for name, price in zip(matches, prices)]
    return source, found


@pytest.mark.parametrize("row", [r for r in RULE_ROWS if r["selection_basis"] == "guide_nearest_price"], ids=lambda r: r["id"])
def test_a_nearest_price_row_is_the_nearest_match_the_gemini_guide_lists(row) -> None:
    assert row["guide_file"] == "ai-gemini-to-bedrock.md"
    source, candidates = _gemini_candidates(row["guide_source"])
    assert len({name for name, _ in candidates}) >= 2, "a single match would not exercise the rule"
    nearest = min(candidates, key=lambda c: (abs(c[1] - source), c[1]))
    assert nearest[0] == row["guide_target"], (row["id"], source, candidates)
    assert _names_match(row["allowed"][0], row["guide_target"]), row["id"]


def test_the_nearest_price_rule_is_not_the_cheapest_or_the_first_listed() -> None:
    picks = {r["guide_source"]: r["guide_target"] for r in RULE_ROWS if r["selection_basis"] == "guide_nearest_price"}
    differs_from_cheapest = differs_from_first = False
    for guide_source, target in picks.items():
        _, candidates = _gemini_candidates(guide_source)
        differs_from_cheapest |= min(candidates, key=lambda c: c[1])[0] != target
        differs_from_first |= candidates[0][0] != target
    assert differs_from_cheapest and differs_from_first


def test_the_gemini_guide_states_the_rule_the_matrix_recomputes() -> None:
    text = (SHARED / "ai-gemini-to-bedrock.md").read_text(encoding="utf-8")
    intro = " ".join(text[text.index("## Decision Paths by Priority"):text.index("### Quality-First")].split())
    for rule in ("No question asks for a priority", "nearest the source in blended price (2:1 input to output; the cheaper one on a tie)",
                 "limited to models that take the workload's inputs"):
        assert rule in intro, rule


@pytest.mark.parametrize("target", sorted({a for r in ROWS for a in r["allowed"] if not a.startswith("service:")}))
def test_every_allowed_target_is_an_active_unrestricted_cache_row(target) -> None:
    by_id, by_name = _cache_statuses()
    statuses = by_name.get(MATRIX["wildcard_targets"][target], []) if target.endswith("*") else by_id.get(target, [])
    assert statuses, f"{target} is not in bedrock-pricing-cache.md"
    assert all(s.startswith("active") for s in statuses), (target, statuses)


def test_service_targets_are_the_ones_design_names() -> None:
    services = {a for r in ROWS for a in r["allowed"] if a.startswith("service:")}
    assert services == {f"service:{s}" for s in DESIGN.SPEECH_SERVICES.values()}


INPUT_COLUMNS = {"vision": "Image input", "audio": "Audio input"}
INPUT_WORDS = {"vision": "image", "audio": "audio"}


def _sections(text: str) -> dict[str, str]:
    heads = [(m.start(), len(m.group(1)), m.group(2).strip()) for m in re.finditer(r"^(#+) (.+)$", text, re.M)]
    found = {}
    for i, (start, level, title) in enumerate(heads):
        end = next((s for s, lv, _ in heads[i + 1:] if lv <= level), len(text))
        found[title] = " ".join(text[start:end].split())
    return found


def _input_violations(rows: list[dict]) -> list[tuple]:
    caps, evidence = _capability_table(), {(e["model"], e["modality"]): e for e in MATRIX["input_evidence"]}
    bad = []
    for row in rows:
        modality = row["preferences"]["ai_vision"]
        if modality not in INPUT_COLUMNS:
            continue
        for target in row["allowed"]:
            entry = evidence.get((target, modality))
            if caps.get(target, {}).get(INPUT_COLUMNS[modality]) == "yes":
                continue
            if caps.get(target, {}).get(INPUT_COLUMNS[modality]) == "no" or not entry:
                bad.append((row["id"], target, "no Capability Constraints yes and no input_evidence entry"))
            elif entry["probe"] and {"model": target, "modality": modality} not in row.get("probes", []):
                bad.append((row["id"], target, f"input_evidence says to probe {modality}; list it in probes"))
    return bad


def test_no_row_allows_a_model_that_cannot_take_its_input() -> None:
    assert not _input_violations(ROWS)


@pytest.mark.parametrize(("row_id", "target"), [("pair-04", "amazon.titan-embed-text-v2:0"), ("pair-04", "amazon.nova-micro-v1:0"),
                                                ("pair-03", "anthropic.claude-sonnet-5"), ("pair-15", "openai.gpt-5.4"),
                                                ("pair-03", "openai.gpt-5.6-terra")])
def test_the_input_check_rejects_a_target_with_no_input_evidence(row_id, target) -> None:
    row = copy.deepcopy(next(r for r in ROWS if r["id"] == row_id))
    row["allowed"].append(target)
    assert [v[:2] for v in _input_violations([row])] == [(row_id, target)]


def test_the_input_check_accepts_a_capability_constraints_yes() -> None:
    row = copy.deepcopy(next(r for r in ROWS if r["id"] == "pair-15"))
    row["allowed"].append("openai.gpt-6.1-terra")
    assert not _input_violations([row])


def test_the_input_check_requires_the_probe_on_a_probe_only_target() -> None:
    row = copy.deepcopy(next(r for r in ROWS if r["id"] == "pair-03"))
    assert row["probes"] and not _input_violations([row])
    row.pop("probes")
    assert _input_violations([row]) == [("pair-03", "openai.gpt-5.5", "input_evidence says to probe audio; list it in probes")]


@pytest.mark.parametrize("entry", MATRIX["input_evidence"], ids=[f"{e['model']}-{e['modality']}" for e in MATRIX["input_evidence"]])
def test_each_input_evidence_entry_quotes_its_guide(entry) -> None:
    section = _sections((VENDORED / entry["file"]).read_text(encoding="utf-8")).get(entry["section"], "")
    assert " ".join(entry["quote"].split()) in section, entry
    assert entry["names"] in entry["quote"] and INPUT_WORDS[entry["modality"]] in entry["quote"].lower()
    assert ("probe" in entry["quote"]) is entry["probe"]
    family = re.escape(entry["names"].lower().replace(" ", "-")).replace(r"\.x", r"\.\d+")
    assert re.search(rf"\.{family}(\b|-|:)", entry["model"]), entry
    assert entry["model"] not in _capability_table() or _capability_table()[entry["model"]][INPUT_COLUMNS[entry["modality"]]] != "no"


def test_every_probe_a_row_lists_has_probe_evidence() -> None:
    probes = {(e["model"], e["modality"]) for e in MATRIX["input_evidence"] if e["probe"]}
    for row in ROWS:
        for probe in row.get("probes", []):
            assert (probe["model"], probe["modality"]) in probes and probe["modality"] == row["preferences"]["ai_vision"], row["id"]
            assert probe["model"] in row["allowed"], row["id"]


def _design_step2_item(number: int) -> str:
    step2 = DESIGN_DOC[DESIGN_DOC.index("## Step 2:"):DESIGN_DOC.index("## Step 3:")]
    found = re.search(rf"^{number}\. (.*)$", step2, re.MULTILINE)
    assert found, f"design-ai.md Step 2 has no item {number}"
    return found.group(1)


def test_design_tells_design_to_record_every_probe_the_matrix_requires() -> None:
    # The matrix accepts a probe-only target on condition that Design names the probe, so the rule must be in the doc Design reads.
    assert "design-ai.md Step 2 item 6" in MATRIX["input_evidence_note"]
    item = _design_step2_item(6)
    assert "probe" in item and "`capability_gaps[]`" in item and "before cutover" in item
    for entry in (e for e in MATRIX["input_evidence"] if e["probe"]):
        assert entry["names"] in item and INPUT_WORDS[entry["modality"]] in item.lower(), entry
        assert f"`{entry['file']}` {entry['section']}" in item, entry


def test_vision_rows_exclude_nova_micro() -> None:
    rows = [r for r in ROWS if r["preferences"]["ai_vision"] == "vision"]
    assert rows and not [r["id"] for r in rows if "amazon.nova-micro-v1:0" in r["allowed"]]


def test_capability_rows_follow_design_step_2_item_1() -> None:
    item = DESIGN_DOC[DESIGN_DOC.index("1. **By capability:**"):DESIGN_DOC.index("2. **Text models")]
    names = {"amazon.titan-embed-text-v2:0": "Amazon Titan Text Embeddings V2", "service:transcribe": "Amazon Transcribe",
             "service:polly": "Amazon Polly", "stability.stable-image-core-v1:1": "Stable Image Core",
             "stability.stable-image-ultra-v1:1": "Ultra"}
    for row in (r for r in ROWS if r["selection_basis"] == "capability"):
        assert all(names[a] in item for a in row["allowed"]), row["id"]


@pytest.mark.parametrize(("allowed", "target", "ok"), [
    (["anthropic.claude-sonnet-5"], "us.anthropic.claude-sonnet-5", True),
    (["anthropic.claude-sonnet-5"], "global.anthropic.claude-sonnet-5-5", False),
    (["amazon.nova-2-sonic*"], "amazon.nova-2-sonic-v1:0", True),
    (["amazon.nova-2-sonic*"], "amazon.nova-2-lite-v1:0", False),
    (["service:polly"], "service:polly", True),
    (["service:polly"], "service:transcribe", False)])
def test_target_matching_strips_only_the_cris_prefix(allowed, target, ok) -> None:
    assert matrix.matches(allowed, target) is ok


# --------------------------------------------------------------------------- the inputs are real

@pytest.mark.parametrize("row", ROWS, ids=[r["id"] for r in ROWS])
def test_each_row_builds_a_profile_and_preferences_that_plan_accepts(row) -> None:
    profile, prefs = matrix.build_profile(SOURCES[row["source"]]), matrix.build_preferences(row)
    DESIGN.validator.validate_profile(profile)
    plan = DESIGN.build_plan(profile, prefs)
    assert [(r["model_id"], r["capability"]) for r in plan["rows"]] == [(SOURCES[row["source"]]["model"],
                                                                       SOURCES[row["source"]]["capability"])]
    assert all(plan["constraints"][k]["value"] == v for k, v in row["preferences"].items())
    assert plan["rows"][0]["mantle"]["lane"] == "runtime"
    high = row["preferences"]["ai_token_volume"] in ("high", "very_high")
    assert plan["tiered_strategy_required"] is high and (plan["quota_risk_floor"] == "high") is high
