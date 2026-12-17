"""Read the vendored AI capability catalog and list what a profile asks for that this engine does not design."""
from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from typing import Any

SKILL_ROOT = Path(__file__).resolve().parent.parent
CATALOG_PATH = SKILL_ROOT / "references" / "vendored" / "ai" / "ai-capability-catalog.json"
SCHEMA_PATH = SKILL_ROOT / "references" / "contracts" / "ai-capability-catalog.schema.json"
ENGINE = "bedrock_migration_assessment"

_spec = importlib.util.spec_from_file_location("bma_catalog_validator", Path(__file__).with_name("validate-ai-profile.py"))
_validator = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_validator)


class CatalogInvalid(Exception):
    """The catalog is missing, unreadable or fails its schema; the engine designs nothing until it is reinstalled."""

    code = "catalog_invalid"

    def __init__(self, detail: str) -> None:
        super().__init__(f"catalog_invalid: {detail}")
        self.detail = detail


def load(path: Path = CATALOG_PATH, schema_path: Path = SCHEMA_PATH) -> dict:
    if path.is_symlink() or not path.is_file():
        raise CatalogInvalid(f"{path.name} is missing, a symbolic link, or not a regular file; reinstall bedrock-migration-assessment")
    try:
        catalog = json.loads(path.read_bytes().decode("utf-8"))
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError, RecursionError) as exc:
        raise CatalogInvalid(f"{path.name} cannot be read ({type(exc).__name__}); reinstall bedrock-migration-assessment")
    errors = _validator._schema_errors(schema, catalog, schema) if isinstance(catalog, dict) else ["$: expected object"]
    if not errors:
        errors = _semantic_errors(catalog)
    if errors:
        raise CatalogInvalid(f"{path.name}: {'; '.join(errors[:3])}; reinstall bedrock-migration-assessment")
    return catalog


def _semantic_errors(catalog: dict) -> list[str]:
    errors = []
    for key, field in (("providers", "identity"), ("gateways", "identity"), ("gateways", "product"), ("hosts", "skill")):
        names = [entry[field] for entry in catalog[key]]
        errors += [f"$.{key}: duplicate {field} {name!r}" for name in sorted({n for n in names if names.count(n) > 1})]
    providers = {p["identity"] for p in catalog["providers"]}
    for gateway in catalog["gateways"]:
        errors += [f"$.gateways: {gateway['identity']} upstream {u!r} is not a provider" for u in gateway["upstream_providers"] if u not in providers]
    combined = [h["initiated_by"] for h in catalog["hosts"] if h["mode"] == "combined"]
    errors += ["$.hosts: a combined host needs initiated_by" for value in combined if value is None]
    errors += [f"$.hosts: duplicate initiated_by {v!r}" for v in sorted({v for v in combined if v and combined.count(v) > 1})]
    return errors


def _gap(kind: str, detail: str, provider: str | None = None, source_service: str | None = None,
         models: list[str] | None = None, gateway: str | None = None) -> dict:
    return {"kind": kind, "provider": provider, "source_service": source_service, "models": models or [], "gateway": gateway, "detail": detail}


def source_gap(source: dict, catalog: dict) -> dict | None:
    provider, service = source["provider"], source["source_service"]
    entry = next((p for p in catalog["providers"] if p["identity"] == provider), None)
    models = list(source["models"])
    if entry is None:
        return _gap("provider_not_in_catalog", f"{provider} is not a provider this assessment designs", provider, service, models)
    if entry["status"] != "supported":
        return _gap("provider_not_supported", f"{provider} has catalog status {entry['status']}", provider, service, models)
    if entry["implemented_adapter"] != ENGINE:
        return _gap("provider_no_adapter", f"{provider} has no adapter in this assessment", provider, service, models)
    if service not in entry["source_services"]:
        return _gap("source_service_not_supported", f"{provider} through {service} is not a source service this assessment designs",
                    provider, service, models)
    return None


def family_gaps(source: dict, catalog: dict) -> list[dict]:
    entry = next(p for p in catalog["providers"] if p["identity"] == source["provider"])
    by_family: dict[str, list[str]] = {}
    for item in source["model_observations"]:
        if item["model_family"] not in entry["model_families"]:
            by_family.setdefault(item["model_family"], []).append(item["normalized_model"])
    return [_gap("model_family_not_supported", f"{source['provider']} model family {family!r} is not one this assessment designs",
                 source["provider"], source["source_service"], sorted(models)) for family, models in sorted(by_family.items())]


def gateway_gaps(gateway: dict, catalog: dict) -> list[dict]:
    product = gateway["product"]
    entry = next((g for g in catalog["gateways"] if g["product"] == product), None)
    if entry is None or entry["status"] != "supported" or entry["route"] != ENGINE:
        return [_gap("gateway_not_supported", f"{product} is not a gateway this assessment routes", gateway=product)]
    return [_gap("gateway_upstream_not_supported", f"{product} upstream {u['provider']} is not one the catalog lists for {product}",
                 provider=u["provider"], source_service=u.get("source_service"), gateway=product)
            for u in gateway["upstreams"] if u["provider"] not in entry["upstream_providers"]]


def gaps(profile: dict, catalog: dict) -> list[dict]:
    found = []
    for source in profile["ai_sources"]:
        gap = source_gap(source, catalog)
        found += [gap] if gap else family_gaps(source, catalog)
    for gateway in profile["gateways"]:
        found += gateway_gaps(gateway, catalog)
    return found


def undesigned(profile: dict, catalog: dict) -> set[tuple[str, str, str]]:
    return {(g["provider"], g["source_service"], m) for g in gaps(profile, catalog) if not g["gateway"] for m in g["models"]}


def host(catalog: dict, initiated_by: Any) -> dict | None:
    return next((h for h in catalog["hosts"] if h["mode"] == "combined" and h["status"] == "implemented"
                 and h["initiated_by"] == initiated_by), None)


def main(argv: list[str]) -> int:
    try:
        load()
    except CatalogInvalid as exc:
        print(json.dumps({"ok": False, "error": exc.code, "detail": exc.detail}))
        return 1
    print(json.dumps({"ok": True}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
