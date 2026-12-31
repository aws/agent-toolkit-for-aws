#!/usr/bin/env python3
"""Derive the render-to-aws acceptance fixture (after-generate/) from the skill's Generate golden.

The render golden under skills/render-to-aws/fixtures/expected/ is organised for the report
tests (artifacts beside a generated/ folder) and uses readable source ids such as `rr-web`,
which the inventory contract (schema-render-resource-inventory.json, `^rr-[0-9a-f]{24}$`)
does not accept. A completed run that scripts/accept-migration-run.py can audit needs:

  * the run-dir layout Generate actually writes (`_produces`: report, ledger,
    validation-report.json, README.md, MIGRATION_GUIDE.md, terraform/, scripts/ at the root);
  * a `render-resource-inventory.json` whose ids the design accounts for, byte-for-byte the
    object `preferences.json`/`aws-design.json`/`scenarios/index.json` fingerprint;
  * a `.phase-status.json` owned by RENDER_TO_AWS at the decide_and_execute terminal.

This script is the only writer of after-generate/. It copies the golden, rewrites every
`rr-<name>` id to its 24-hex form (one deterministic map, longest names first so
`rr-workflow` never eats `rr-workflow-task`, and a following `-ExecutionsFailed` suffix stays), authors the inventory from the design's
mappings, replaces the golden's placeholder fingerprint with the inventory's real digest and
writes the state file. `--check` re-derives into memory and fails when the committed copy
differs, so the fixture cannot drift from the golden it is a view of.

    python3 fixtures/render-generate/derive_from_golden.py --write
    python3 fixtures/render-generate/derive_from_golden.py --check
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PLUGIN = HERE.parents[1]
GOLDEN = PLUGIN / "skills/render-to-aws/fixtures/expected"
OUT = HERE / "after-generate"
PLACEHOLDER = "sha256:" + "a" * 64

TOP_LEVEL = ("aws-design.json", "estimation-infra.json", "preferences.json")
GENERATED_IGNORE = {".terraform", ".terraform.lock.hcl"}

SOURCE_NAMES = ("workflow-task", "env-group", "build", "cron", "db", "disk", "domain", "env", "kv",
                "private", "project", "static", "web", "worker", "workflow")
ID_RE = re.compile(r"\brr-(" + "|".join(sorted(SOURCE_NAMES, key=len, reverse=True)) + r")(?![a-z0-9_])")

WORKSPACE = "tea-render-generate-fixture"
ATTEMPT_ID = "6f1d2c3b-4a59-4e6f-8a7b-9c0d1e2f3a4b"
PROJECT = "prj-render-generate-fixture0"
ENVIRONMENT = "evm-render-generate-fixture0"

# Minimal per-kind config: enough for a reviewer to recognise the resource, never a secret.
KIND_CONFIG: dict[str, dict] = {
    "render.build_source": {"repo": "https://github.com/example/app", "branch": "main", "auto_deploy": True},
    "render.cron_job": {"schedule": "0 3 * * *", "plan": "starter", "runtime": "docker"},
    "render.postgres": {"plan": "basic_1gb", "version": "16", "high_availability": False, "disk_gb": 16},
    "render.persistent_disk": {"size_gb": 10, "mount_path": "/var/data"},
    "render.custom_domain": {"domain": "app.example.com", "verification_status": "verified"},
    "render.environment": {"name": "production", "protected": True},
    "render.environment_group": {"env_var_count": 6, "secret_file_count": 0},
    "render.key_value": {"plan": "starter", "maxmemory_policy": "allkeys-lru"},
    "render.private_service": {"plan": "standard", "runtime": "docker", "num_instances": 1},
    "render.project": {"name": "fixture", "environment_count": 1},
    "render.static_site": {"publish_path": "dist", "build_command": "npm run build"},
    "render.web_service": {"plan": "standard", "runtime": "docker", "num_instances": 2, "health_check_path": "/healthz"},
    "render.background_worker": {"plan": "standard", "runtime": "docker", "num_instances": 1},
    "render.workflow": {"runtime": "python", "task_count": 1},
    "render.workflow_task": {"timeout_seconds": 300, "retries": 2},
}


def hex_id(name: str) -> str:
    return "rr-" + hashlib.sha256(f"render-generate:rr-{name}".encode("utf-8")).hexdigest()[:24]


def rewrite_ids(text: str) -> str:
    return ID_RE.sub(lambda match: hex_id(match.group(1)), text)


def canonical_bytes(value: object) -> bytes:
    return (json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"), sort_keys=True)
            + "\n").encode("utf-8")


def inventory_from_design(design: dict) -> dict:
    """One inventory resource per design mapping, in the design's (sorted) id order."""
    resources = []
    for mapping in design["mappings"]:
        kind = mapping["render_kind"]
        topology = kind in ("render.project", "render.environment")
        resources.append({
            "id": mapping["source_resource_id"],
            "kind": kind,
            "render_id": mapping["source_resource_id"].replace("rr-", "srv-", 1) if not topology else None,
            "name": kind.split(".", 1)[1].replace("_", "-"),
            "workspace_id": WORKSPACE,
            "project_id": None if kind == "render.project" else PROJECT,
            "environment_id": None if topology else ENVIRONMENT,
            "region": "oregon",
            "config": KIND_CONFIG[kind],
            "provenance": {"sources": ["render_cli", "render_rest"], "attempt_id": ATTEMPT_ID},
            "confidence": "deterministic",
            "accounting_disposition": "inventory",
        })
    ids = [item["id"] for item in resources]
    return {
        "schema_version": "1.0",
        "attempt_id": ATTEMPT_ID,
        "workspace_id": WORKSPACE,
        "resources": resources,
        "edges": [],
        "drift": [],
        "discovery_sources": ["render_cli", "render_rest"],
        "accounting": {"resource_count": len(ids), "accounted_resource_ids": ids},
        "billing": None,
    }


def _resorted(data: bytes, mutate) -> bytes:
    """Apply an in-place reorder to a JSON document and re-serialise it the way the golden is."""
    doc = json.loads(data.decode("utf-8"))
    mutate(doc)
    return (json.dumps(doc, indent=2, ensure_ascii=False) + "\n").encode("utf-8")


def _sort_design(doc: dict) -> None:
    doc["accounting"]["accounted_resource_ids"].sort(key=str.encode)
    doc["mappings"].sort(key=lambda mapping: mapping["source_resource_id"].encode("utf-8"))


def phase_status() -> bytes:
    return (json.dumps({
        "migration_id": "1021-1200",
        "run_id": "9b2f4c6e-1d3a-4f5b-8c7d-0e1f2a3b4c5d",
        "owning_skill": "RENDER_TO_AWS",
        "last_updated": "2026-10-21T12:30:00Z",
        "current_phase": "complete",
        "run_mode": "decide_and_execute",
        "phases": {
            "discover": "completed", "clarify": "completed", "design": "completed",
            "estimate": "completed", "workshop": "completed", "generate": "completed",
            "feedback": "completed",
        },
    }, indent=2) + "\n").encode("utf-8")


def derive() -> dict[str, bytes]:
    """Return {relative path: bytes} for every file after-generate/ must contain."""
    files: dict[str, bytes] = {}

    def copy(source: Path, rel: str) -> None:
        raw = source.read_bytes()
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            files[rel] = raw
            return
        files[rel] = rewrite_ids(text).encode("utf-8")

    for name in TOP_LEVEL:
        copy(GOLDEN / name, name)
    for path in sorted((GOLDEN / "scenarios").rglob("*")):
        if path.is_file():
            copy(path, str(Path("scenarios") / path.relative_to(GOLDEN / "scenarios")))
    for path in sorted((GOLDEN / "generated").rglob("*")):
        if path.is_file() and not GENERATED_IGNORE.intersection(path.relative_to(GOLDEN / "generated").parts):
            copy(path, str(path.relative_to(GOLDEN / "generated")))

    # The readable names and their hex forms sort differently; restore the canonical orders
    # the render validators check (ledger ids byte-sorted, design accounting and mappings
    # in id order) and the inventory follows the design.
    files["generation-warnings.json"] = _resorted(
        files["generation-warnings.json"],
        lambda doc: doc["accounting"]["source_resource_ids"].sort(key=str.encode),
    )
    files["aws-design.json"] = _resorted(files["aws-design.json"], _sort_design)
    design = json.loads(files["aws-design.json"].decode("utf-8"))
    inventory_bytes = canonical_bytes(inventory_from_design(design))
    fingerprint = "sha256:" + hashlib.sha256(inventory_bytes).hexdigest()
    for rel, data in list(files.items()):
        if rel.endswith(".json") and PLACEHOLDER.encode("utf-8") in data:
            files[rel] = data.replace(PLACEHOLDER.encode("utf-8"), fingerprint.encode("utf-8"))
    files["render-resource-inventory.json"] = inventory_bytes
    files[".phase-status.json"] = phase_status()
    return files


def on_disk() -> dict[str, bytes]:
    return {str(path.relative_to(OUT)): path.read_bytes() for path in sorted(OUT.rglob("*")) if path.is_file()}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--write", action="store_true", help="replace after-generate/ with the derived fixture")
    mode.add_argument("--check", action="store_true", help="fail when after-generate/ differs from the derivation")
    args = parser.parse_args(argv)
    expected = derive()
    if args.write:
        import shutil

        if OUT.exists():
            shutil.rmtree(OUT)
        for rel, data in expected.items():
            target = OUT / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        print(f"wrote {len(expected)} files to {OUT.relative_to(PLUGIN)}")
        return 0
    actual = on_disk()
    problems = [f"missing: {rel}" for rel in expected if rel not in actual]
    problems += [f"unexpected: {rel}" for rel in actual if rel not in expected]
    problems += [f"differs: {rel}" for rel in expected if rel in actual and actual[rel] != expected[rel]]
    if problems:
        print("\n".join(problems))
        print(f"FAIL — after-generate/ is not the derivation of the render golden; rerun {Path(__file__).name} --write")
        return 1
    print(f"PASS — {len(expected)} files match the derivation of the render golden")
    return 0


if __name__ == "__main__":
    sys.exit(main())
