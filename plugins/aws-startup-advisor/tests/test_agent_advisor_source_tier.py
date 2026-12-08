"""agent-advisor's nearest-tier rule for an OpenAI source that is not on Bedrock must agree with the shared guide Design reads."""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = PLUGIN_ROOT / "skills" / "agent-advisor" / "scripts"
GUIDE = PLUGIN_ROOT / "skills" / "shared" / "ai" / "ai-openai-to-bedrock.md"
VENDORED = PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "references" / "vendored" / "ai" / "ai-openai-to-bedrock.md"

sys.path.insert(0, str(SCRIPTS))
spec = importlib.util.spec_from_file_location("advisor_openai_tier", SCRIPTS / "openai_model_recommendation.py")
ENGINE = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ENGINE)

DISPLAY = {"GPT-6 Astra": "openai_gpt_6_astra", "GPT-5.6 Sol": "openai_gpt_5_6_sol", "GPT-5.6 Terra": "openai_gpt_5_6_terra",
           "GPT-5.6 Luna": "openai_gpt_5_6_luna"}
# One or more real model ids for each example the guide names in its source-tier column.
EXAMPLES = {"o1-pro": ["o1-pro"], "o3-pro": ["o3-pro"], "GPT-5 Pro": ["gpt-5-pro"], "`*-Pro`": ["gpt-5.2-pro"],
            "GPT-4o": ["gpt-4o"], "GPT-4.1": ["gpt-4.1"], "GPT-5/5.1/5.2": ["gpt-5", "gpt-5.1", "gpt-5.2"], "GPT-4": ["gpt-4", "gpt-4-turbo"],
            "o1": ["o1"], "o3": ["o3"], "o4-mini": ["o4-mini"],
            "`*-mini`": ["gpt-4o-mini", "gpt-4.1-mini", "gpt-5-mini"], "`*-nano`": ["gpt-4.1-nano", "gpt-5-nano"],
            "GPT-3.5 Turbo": ["gpt-3.5-turbo", "gpt-35-turbo"]}


def _guide_rows() -> list[tuple[list[str], list[str]]]:
    text = GUIDE.read_text(encoding="utf-8")
    table = text[text.index("Option A tier mapping:"):]
    rows = [line for line in table.splitlines()[1:12] if line.startswith("|") and "Source tier" not in line and "---" not in line]
    out = []
    for row in rows:
        source, target = [cell.strip() for cell in row.strip("|").split("|")]
        examples = [e.strip() for e in re.search(r"\((.*)\)", source).group(1).split(",")]
        targets = [DISPLAY[name] for name in re.findall(r"GPT-[0-9.]+ [A-Z][a-z]+", target)]
        out.append((examples, targets))
    return out


def test_the_guide_table_is_read_in_full() -> None:
    rows = _guide_rows()
    assert len(rows) == 4 and all(examples and targets for examples, targets in rows)
    assert {e for examples, _ in rows for e in examples} == set(EXAMPLES)
    assert VENDORED.read_bytes() == GUIDE.read_bytes()


@pytest.mark.parametrize(("example", "targets"), [(e, t) for examples, t in _guide_rows() for e in examples])
def test_the_engine_tier_for_each_guide_example_is_the_guides_target(example: str, targets: list[str]) -> None:
    for model_id in EXAMPLES[example]:
        assert list(ENGINE._source_tier_keys({"model_ids": [model_id]})) == targets, model_id


def test_every_tier_target_is_a_selectable_catalog_model() -> None:
    catalog = json.loads((PLUGIN_ROOT / "skills" / "agent-advisor" / "references" / "vendored" / "ai" / "models"
                          / "openai-bedrock.json").read_text(encoding="utf-8"))
    for _, keys in ENGINE._SOURCE_TIER_RULES:
        for key in keys:
            assert catalog["models"][key]["selection_status"] == "selectable", key


MODEL_RECOMMEND = PLUGIN_ROOT / "skills" / "agent-advisor" / "references" / "phases" / "model-recommend" / "model-recommend.md"


@pytest.mark.parametrize("script", ["model_recommendation.py", "verify_model_path.py"])
def test_the_documented_command_installs_jsonschema_for_each_script_that_imports_it(script: str) -> None:
    assert "import jsonschema" in (SCRIPTS / script).read_text(encoding="utf-8")
    lines = [line for line in MODEL_RECOMMEND.read_text(encoding="utf-8").splitlines() if line.startswith("uv run") and script in line]
    assert lines and all("--with jsonschema" in line for line in lines), lines


def test_model_recommend_states_the_nearest_tier_rule() -> None:
    text = re.sub(r"\s+", " ", MODEL_RECOMMEND.read_text(encoding="utf-8"))
    assert "The nearest-tier target leads the OpenAI-API candidate order" in text
    assert "It is only the first candidate: a capability, API, region or governance filter can still select a later one." in text
    assert "a `*-pro` source in a region without GPT-6 Astra leads with GPT-5.6 Sol" in text
    assert "including GPT-5.4 Mini, GPT-5.4 Pro and GPT-5.5 Pro" in text
    assert "takes the Converse tier map below, whose targets are Claude models" in text
    assert "Only the first entry of `model_ids[]` is read." in text
    for overclaim in ("its first candidate is the same vendor's model in the nearest tier", "a cheap source model is never moved to a flagship model"):
        assert overclaim not in text, overclaim
