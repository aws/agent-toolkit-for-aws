"""Contract tests for ai-capability-catalog.json, the catalog bedrock-migration-assessment enforces at run time."""
from __future__ import annotations

import copy
import importlib.util
import json
import sys
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
CATALOG_SCHEMA = PLUGIN_ROOT / "scripts" / "contracts" / "ai-capability-catalog.schema.json"
CATALOG_DATA = PLUGIN_ROOT / "skills" / "shared" / "ai" / "ai-capability-catalog.json"
VALIDATOR_PATH = PLUGIN_ROOT / "scripts" / "validate-artifacts.py"

VENDORED_COPIES = [
    PLUGIN_ROOT / "skills" / "gcp-to-aws" / "references" / "vendored" / "ai" / "ai-capability-catalog.json",
    PLUGIN_ROOT / "skills" / "bedrock-migration-assessment" / "references" / "vendored" / "ai" / "ai-capability-catalog.json",
]
SKILLS = PLUGIN_ROOT / "skills"


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


VALIDATOR = _load_module("ai_capability_catalog__validator", VALIDATOR_PATH)


def _load(path: Path) -> dict:
    return json.loads(path.read_text())


def _catalog_schema() -> dict:
    return _load(CATALOG_SCHEMA)


def _catalog_findings(catalog: dict) -> list:
    findings = []
    VALIDATOR.validate_json_schema(_catalog_schema(), catalog, "", "catalog", str(CATALOG_SCHEMA), findings)
    return findings


def _assert_catalog_semantics(catalog: dict) -> None:
    """Duplicate-identity rejection and the gateway-upstream-points-at-a-real-provider
    cross-array check — a check the schema itself cannot express."""
    provider_identities = set()
    for provider in catalog["providers"]:
        identity = provider["identity"]
        assert identity not in provider_identities, f"duplicate provider identity: {identity}"
        provider_identities.add(identity)

    gateway_identities = set()
    for gateway in catalog["gateways"]:
        identity = gateway["identity"]
        assert identity not in gateway_identities, f"duplicate gateway identity: {identity}"
        gateway_identities.add(identity)

        for upstream in gateway["upstream_providers"]:
            assert upstream in provider_identities, (
                f"gateway {identity!r} names upstream_provider {upstream!r} not declared in providers[]"
            )


def _base_catalog() -> dict:
    return copy.deepcopy(_load(CATALOG_DATA))


# --------------------------------------------------------------------------- schema self-validity

def test_schema_has_no_unsupported_keywords() -> None:
    assert VALIDATOR.unsupported_keywords(_catalog_schema()) == []


def test_schema_is_valid_json_and_draft07_shaped() -> None:
    schema = _catalog_schema()
    assert schema["$schema"] == "http://json-schema.org/draft-07/schema#"
    assert schema["type"] == "object"


# --------------------------------------------------------------------------- positive fixture

def test_canonical_catalog_validates_against_schema() -> None:
    assert _catalog_findings(_load(CATALOG_DATA)) == []


def test_canonical_catalog_satisfies_semantic_invariants() -> None:
    _assert_catalog_semantics(_load(CATALOG_DATA))


def _skill_dir(adapter: str) -> Path:
    return SKILLS / adapter.replace("_", "-")


def test_every_adapter_route_and_implemented_host_names_a_skill_and_entry_on_disk() -> None:
    catalog = _load(CATALOG_DATA)
    for entry in catalog["providers"] + catalog["gateways"]:
        adapter = entry.get("implemented_adapter", entry.get("route"))
        assert adapter is not None and (_skill_dir(adapter) / "SKILL.md").is_file(), entry["identity"]
    for host in catalog["hosts"]:
        if host["status"] == "implemented":
            assert (SKILLS / host["skill"] / host["entry"]).is_file(), host["skill"]
        else:
            assert host["entry"] is None, host["skill"]


def test_hosts_cover_every_skill_that_reaches_the_engine() -> None:
    hosts = {h["skill"]: (h["mode"], h["initiated_by"], h["status"]) for h in _load(CATALOG_DATA)["hosts"]}
    assert hosts == {
        "bedrock-migration-assessment": ("direct", None, "implemented"),
        "gcp-to-aws": ("combined", "GCP_TO_AWS", "implemented"),
        "azure-to-aws": ("combined", "AZURE_TO_AWS", "implemented"),
        "agent-advisor": ("combined", "AGENT_ADVISOR", "implemented"),
        "llm-to-bedrock": ("consumer", None, "implemented"),
        "heroku-to-aws": ("combined", "HEROKU_TO_AWS", "implemented"),
    }


def test_every_combined_host_tells_the_agent_resuming_cannot_fix_an_unsupported_host() -> None:
    for host in _load(CATALOG_DATA)["hosts"]:
        doc = SKILLS / host["skill"] / "references" / "shared" / "ai-handoff.md"
        if host["mode"] != "combined" or not doc.is_file():
            continue
        row = next(line for line in doc.read_text(encoding="utf-8").splitlines() if line.startswith("| `assessment_not_ready` |"))
        assert "`host_not_supported` or `catalog_invalid`, resuming cannot help" in row, host["skill"]


def test_google_keeps_vertex_ai_and_the_gemini_api_distinct() -> None:
    google = next(p for p in _load(CATALOG_DATA)["providers"] if p["identity"] == "google")
    assert google["source_services"] == ["vertex_ai", "gemini_api"]


# --------------------------------------------------------------------------- vendored-copy byte-identity

@pytest.mark.parametrize("vendored_path", VENDORED_COPIES, ids=lambda p: str(p.relative_to(PLUGIN_ROOT)))
def test_vendored_copy_is_byte_identical_to_canonical(vendored_path: Path) -> None:
    assert vendored_path.read_bytes() == CATALOG_DATA.read_bytes(), (
        f"{vendored_path} has drifted from canonical {CATALOG_DATA} — "
        "run tools/sync-vendored.py"
    )


# --------------------------------------------------------------------------- negative mutations

def test_duplicate_provider_identity_is_rejected() -> None:
    catalog = _base_catalog()
    catalog["providers"].append(copy.deepcopy(catalog["providers"][0]))
    if not _catalog_findings(catalog):
        with pytest.raises(AssertionError):
            _assert_catalog_semantics(catalog)
    else:
        assert _catalog_findings(catalog)


def test_openrouter_as_a_direct_provider_identity_is_rejected() -> None:
    catalog = _base_catalog()
    catalog["providers"][0]["identity"] = "openrouter"
    assert _catalog_findings(catalog) != []


def test_invalid_status_enum_value_is_rejected() -> None:
    catalog = _base_catalog()
    catalog["providers"][0]["status"] = "maybe"
    assert _catalog_findings(catalog) != []


def test_missing_hosts_or_a_malformed_host_is_rejected() -> None:
    catalog = _base_catalog()
    del catalog["hosts"]
    assert _catalog_findings(catalog) != []
    catalog = _base_catalog()
    catalog["hosts"][0]["mode"] = "embedded"
    assert _catalog_findings(catalog) != []
    catalog = _base_catalog()
    catalog["schema_version"] = 1
    assert _catalog_findings(catalog) != []


def test_non_null_malformed_implemented_adapter_is_rejected() -> None:
    catalog = _base_catalog()
    catalog["providers"][0]["implemented_adapter"] = "Not Valid!"
    assert _catalog_findings(catalog) != []


def test_missing_required_field_is_rejected() -> None:
    catalog = _base_catalog()
    del catalog["providers"][0]["source_services"]
    assert _catalog_findings(catalog) != []


def test_gateway_upstream_provider_absent_from_providers_is_rejected_semantically() -> None:
    """This is a cross-array check the schema cannot express (it has no way to compare
    one array's contents against another's) — document it as semantic, not schema-level,
    the same distinction test_ai_workload_profile_contracts.py draws."""
    catalog = _base_catalog()
    catalog["gateways"][0]["upstream_providers"].append("nonexistent_provider")
    assert _catalog_findings(catalog) == []
    with pytest.raises(AssertionError):
        _assert_catalog_semantics(catalog)
