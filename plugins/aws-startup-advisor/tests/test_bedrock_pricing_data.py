"""Tests for skills/shared/ai/bedrock-pricing.json, the single source of truth for Bedrock token rates.

The JSON is checked against its schema, against itself (every priced prefix has a long-context
rate when the model has that tier), and against bedrock-pricing-cache.md: every table row whose
model id the JSON prices must state the same rate, so the human-readable cache and the
machine-readable table cannot drift apart.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SHARED_AI = PLUGIN_ROOT / "skills" / "shared" / "ai"
PRICING_PATH = SHARED_AI / "bedrock-pricing.json"
CACHE_PATH = SHARED_AI / "bedrock-pricing-cache.md"
SCHEMA_PATH = PLUGIN_ROOT / "scripts" / "contracts" / "bedrock-pricing.schema.json"
VENDORED_COPY = PLUGIN_ROOT / "skills" / "llm-to-bedrock" / "references" / "vendored" / "ai" / "bedrock-pricing.json"
REGISTRY_PATH = SHARED_AI / "models" / "bedrock-model-registry.json"

PROFILE_PREFIXES = {"global", "us", "eu", "in", "au", "jp", "ca", "apac", "us-gov"}


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


VALIDATOR = _load_module("bedrock_pricing_data__validator", PLUGIN_ROOT / "scripts" / "validate-artifacts.py")


def _pricing() -> dict:
    return json.loads(PRICING_PATH.read_text())


def _schema_findings(value) -> list:
    out: list = []
    VALIDATOR.validate_json_schema(json.loads(SCHEMA_PATH.read_text()), value, "", "pricing",
                                   str(SCHEMA_PATH), out)
    return out


def _cache_rows():
    """(model id, input, output, is_long_context_row, status) for each quick-reference row."""
    for line in CACHE_PATH.read_text().splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) < 8 or not re.match(r"^[a-z]+\.", cells[1]):
            continue
        try:
            rate_in, rate_out = float(cells[3]), float(cells[4])
        except ValueError:
            continue
        long_context = cells[5].startswith(">") or cells[5].endswith("+") or "Long Context" in cells[0]
        yield cells[1], rate_in, rate_out, long_context, cells[7]


def _split(model_id: str):
    prefix, _, rest = model_id.partition(".")
    return (prefix, rest) if prefix in PROFILE_PREFIXES else ("bare", model_id)


# ------------------------------------------------------------------ the checked-in file

def test_schema_uses_only_enforced_keywords_and_accepts_the_file():
    assert VALIDATOR.unsupported_keywords(json.loads(SCHEMA_PATH.read_text())) == []
    assert _schema_findings(_pricing()) == []


def test_llm_to_bedrock_reads_a_byte_identical_vendored_copy():
    assert VENDORED_COPY.read_bytes() == PRICING_PATH.read_bytes()


def test_long_context_tier_covers_every_priced_prefix():
    for bare, model in _pricing()["models"].items():
        lc = model.get("long_context")
        if lc:
            assert set(lc["rates"]) == set(model["rates"]), bare
            for prefix, rate in lc["rates"].items():
                base = model["rates"][prefix]
                assert rate["input"] > base["input"] and rate["output"] >= base["output"], (bare, prefix)


def test_registry_no_longer_carries_pricing():
    registry = json.loads(REGISTRY_PATH.read_text())
    assert not [k for k, m in registry["models"].items() if "pricing" in m]


# ------------------------------------------------------------------ cache agreement

def test_every_cache_row_for_a_priced_model_matches_the_json():
    models = _pricing()["models"]
    checked, errors = 0, []
    for model_id, rate_in, rate_out, long_context, _status in _cache_rows():
        prefix, bare = _split(model_id)
        if bare not in models:
            continue
        model = models[bare]
        if long_context and "long_context" in model:
            rates = model["long_context"]["rates"]
        else:
            # A long-context row for a model with no long-context tier states the base rate.
            rates = model["rates"]
        rate = rates.get(prefix)
        checked += 1
        if rate is None:
            errors.append(f"{model_id}: the cache lists a {prefix} rate the JSON does not price")
        elif (rate["input"], rate["output"]) != (rate_in, rate_out):
            errors.append(f"{model_id}: cache {rate_in}/{rate_out} != JSON {rate['input']}/{rate['output']}")
    assert not errors, errors
    assert checked >= 20, f"only {checked} cache rows matched a JSON model; the row parser may be broken"


def test_cache_check_catches_a_drifted_rate(monkeypatch, tmp_path):
    drifted = CACHE_PATH.read_text().replace(
        "| global.anthropic.claude-sonnet-5-5       | Anthropic | 2.00       | 10.00",
        "| global.anthropic.claude-sonnet-5-5       | Anthropic | 2.50       | 10.00")
    assert drifted != CACHE_PATH.read_text(), "fixture row not found; update the probe"
    fake = tmp_path / "cache.md"
    fake.write_text(drifted)
    monkeypatch.setattr(sys.modules[__name__], "CACHE_PATH", fake)
    with pytest.raises(AssertionError, match="global.anthropic.claude-sonnet-5-5"):
        test_every_cache_row_for_a_priced_model_matches_the_json()


def test_cache_points_readers_at_the_json_for_profile_rates():
    text = " ".join(CACHE_PATH.read_text().replace("\n> ", "\n").split())
    assert "The per-profile source of truth is `bedrock-pricing.json`" in text
    assert "STATIC_FALLBACK" not in text


def _cache_section(title: str) -> str:
    """The cache markdown between a `## <title>` heading and the next `## ` heading."""
    text = CACHE_PATH.read_text()
    start = text.index(f"## {title}")
    rest = text[start + 3:]
    nxt = rest.find("\n## ")
    return rest if nxt == -1 else rest[:nxt]


# ------------------------------------------------------------------ service_rates agreement

# Each managed-policy row in the cache's Guardrails table, mapped to its service_rates key by a
# substring of the row label. The test parses the rate out of the row and compares it to the keyed
# JSON rate, so changing either side alone (a row to $0.20, or a JSON rate to 0.20) fails.
GUARDRAIL_ROW_TO_KEY = {
    "Content filters": "content_filters",
    "Denied topics": "denied_topics",
    "managed PII": "sensitive_information_managed_pii",
    "Contextual grounding": "contextual_grounding",
}


def _priced_table_rows(section: str):
    """(label, rate float) for each `| label | $rate | ... |` row in a cache section."""
    for line in section.splitlines():
        if not line.startswith("|"):
            continue
        cells = [c.strip() for c in line.split("|")[1:-1]]
        if len(cells) < 2:
            continue
        m = re.match(r"\$(\d+(?:\.\d+)?)", cells[1])
        if m:
            yield cells, float(m.group(1))


def test_guardrail_rates_agree_between_json_and_cache():
    """Each Guardrails cache row is mapped to its service_rates.guardrails policy key and its rate
    compared to that key's JSON rate; the free policies are 0.0 and stated free in the cache."""
    policies = _pricing()["service_rates"]["guardrails"]["policies"]
    section = _cache_section("Amazon Bedrock Guardrails")
    seen = set()
    for cells, rate in _priced_table_rows(section):
        key = next((k for sub, k in GUARDRAIL_ROW_TO_KEY.items() if sub in cells[0]), None)
        assert key is not None, f"cache Guardrails row not mapped to a policy key: {cells[0]!r}"
        assert policies[key]["per_1k_text_units"] == rate, (
            cells[0], key, "cache", rate, "json", policies[key]["per_1k_text_units"])
        seen.add(key)
    assert seen == set(GUARDRAIL_ROW_TO_KEY.values()), f"mapped {seen}, expected all four paid policies"
    assert policies["word_filters"]["per_1k_text_units"] == 0.0
    assert policies["regex_pii"]["per_1k_text_units"] == 0.0
    assert "regex-based pii and word filters are free" in section.lower()


def test_kb_opensearch_floor_math_and_cache_agreement():
    """service_rates.knowledge_base_opensearch_serverless: the floor is the product of its own
    inputs (so a hand edit to one field cannot pass), and the cache OCU-hour row states the same
    OCU rate, minimum, and computed floor."""
    kb = _pricing()["service_rates"]["knowledge_base_opensearch_serverless"]
    assert kb["monthly_floor_est"] == round(kb["per_ocu_hour"] * kb["minimum_ocus"] * kb["monthly_floor_hours"], 2)
    section = _cache_section("Bedrock Knowledge Base — vector store (OpenSearch Serverless)")
    ocu_rows = [(cells, rate) for cells, rate in _priced_table_rows(section) if cells[0].startswith("OCU-hour")]
    assert len(ocu_rows) == 1, ocu_rows
    cells, rate = ocu_rows[0]
    assert rate == kb["per_ocu_hour"], (cells, rate, kb["per_ocu_hour"])
    assert f"{kb['minimum_ocus']}-OCU minimum" in cells[2], cells
    floor_m = re.search(r"\$(\d+\.\d+)/mo floor", cells[2])
    assert floor_m and float(floor_m.group(1)) == kb["monthly_floor_est"], (cells, kb["monthly_floor_est"])


def test_every_vendored_cache_has_the_json_it_points_to():
    # Review on #669: the cache says bedrock-pricing.json is "in this directory", so every
    # skill that vendors the cache must vendor the JSON beside it, byte-identical.
    caches = sorted((PLUGIN_ROOT / "skills").glob("*/references/vendored/ai/bedrock-pricing-cache.md"))
    assert len(caches) >= 4, caches
    canonical = PRICING_PATH.read_bytes()
    for cache in caches:
        sibling = cache.with_name("bedrock-pricing.json")
        assert sibling.is_file(), f"{cache.parent}: has the cache but not bedrock-pricing.json"
        assert sibling.read_bytes() == canonical, sibling
        manifest = (cache.parent.parent / "README.md").read_text()
        assert "| `ai/bedrock-pricing.json`" in manifest, cache.parent.parent
