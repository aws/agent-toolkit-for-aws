"""Guard: azure-to-aws VM/database right-sizing uses the continuous engine, not the old bands.

The sizing math converged onto gcp-to-aws's continuous rule (capacity x p95 x headroom,
anchored to the like-for-like size and bounded below by a step_cap tied to cost_optimization).
The three-band bucketer (<=35% -> quarter, <=70% -> half, else same) and the four-level
aggressiveness slider were removed; the family-mapping table (vm-ec2-sizing.json) is kept as
the catalog the formula picks within. Azure sizing is prose-driven (no size-from-utilization
script), so these contracts anchor on the thresholds JSON keys and on stable substrings in the
design-refs rubrics that a benign rewording could silently drop:

1. The thresholds file carries the continuous engine (headroom_factor, step_cap, memory_signal)
   and NO longer carries the retired band/slider keys.
2. The preference model is cost_optimization only (conservative/balanced/aggressive); the
   aggressiveness slider is gone and its former consumers point at the engine instead.
3. compute.md keeps the anchor -> requirement -> pick -> cap rule, the VM memory-tail caution,
   and the provenance reconciliation (sizing_provenance vs confidence).
4. database.md uses the same engine with the memory_percent fraction form.
5. The family table documents that it is the catalog, and GPU/HPC/L/M rows stay decisions.
"""

from __future__ import annotations

import json
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL = PLUGIN_ROOT / "skills" / "azure-to-aws"
THRESHOLDS = SKILL / "knowledge" / "estimate" / "rightsizing-thresholds.json"
VM_TABLE = SKILL / "knowledge" / "design" / "vm-ec2-sizing.json"
COMPUTE = SKILL / "references" / "design-refs" / "compute.md"
DATABASE = SKILL / "references" / "design-refs" / "database.md"
CLARIFY_GLOBAL = SKILL / "references" / "phases" / "clarify" / "clarify-global.md"
ESTIMATE_INFRA = SKILL / "references" / "phases" / "estimate" / "estimate-infra.md"


def _json(path: Path) -> dict:
    return json.loads(path.read_text())


def _text(path: Path) -> str:
    return path.read_text()


def test_thresholds_carry_continuous_engine_and_drop_bands() -> None:
    t = _json(THRESHOLDS)
    # The continuous engine, modelled on gcp-to-aws.
    assert t["headroom_factor"] == 1.3
    assert t["step_cap"] == {"balanced": 2, "aggressive": None}
    # The retired band/slider keys are gone.
    assert "p95_bands" not in t
    assert "aggressiveness" not in t
    # The fail-closed confidence contract is preserved (also asserted by the RDfA test).
    req = t["confidence_rules"]["measured_requires"]
    assert "sample_count > 0" in req
    assert "Null/unknown window_days fails closed" in req
    assert t["confidence_rules"]["min_window_days"] == 14


def test_memory_signal_splits_vm_available_bytes_from_db_percent() -> None:
    sig = _json(THRESHOLDS)["memory_signal"]
    # VMs: Available Memory Bytes, converted to a requirement; tail caution documented.
    assert "Available Memory Bytes" in sig["vm"]
    assert "memory_available_bytes.p95" in sig["vm"]
    assert "load test" in sig["_vm_tail_caution"].lower()
    # Databases: the clean memory_percent fraction form.
    assert "memory_percent" in sig["database"]


def test_preference_model_is_cost_optimization_only() -> None:
    t = _json(THRESHOLDS)
    model = t["_preference_model"]
    for level in ("conservative", "balanced", "aggressive"):
        assert level in model
    # The slider is explicitly retired, and the retired four levels are not reintroduced.
    assert "retired" in model
    assert "target_utilization" not in THRESHOLDS.read_text()
    # Former slider consumers now point at the engine, not "the aggressiveness slider".
    assert "aggressiveness slider" not in _text(CLARIFY_GLOBAL)
    assert "step_cap" in _text(CLARIFY_GLOBAL)


def test_compute_rule_anchor_requirement_pick_cap_and_provenance() -> None:
    c = _text(COMPUTE)
    for anchor in ("Anchor", "Catalog", "Requirement", "Pick", "Cap"):
        assert anchor in c
    assert "capacity × p95 × headroom" in c
    assert "never picks above the anchor" in c
    assert "memory_downsize_unverified" in c
    # Provenance aligned with schema-design-aws.md: a measured size is sizing_provenance
    # "measured" (NOT table/model_prior), confidence "measured"; a declared size is table +
    # inferred. The schema vocabulary is named so the rubric cannot drift from it.
    assert 'sizing_provenance: "measured"' in c
    assert "{table, measured, user_stated," in c
    assert "model_prior" in c and "confidence" in c
    # The bands are described only as the thing that was replaced.
    assert "three-band" in c or "three band" in c


def test_database_uses_same_engine_with_memory_percent() -> None:
    d = _text(DATABASE)
    assert "shared with `compute.md § 5`" in d
    assert "memory_percent.p95" in d
    assert "flexible-server-rds-sizing.json" in d
    assert "aggressiveness slider are gone" in d


def test_vm_table_documents_catalog_role_and_decision_rows() -> None:
    table = _json(VM_TABLE)
    note = table["_measured_sizing"]
    assert "ANCHOR" in note
    assert "family minimum" in note
    assert "model_prior" in note
    # GPU/HPC/L/M rows remain decisions, not lookups.
    assert "GPU/HPC/L/M" in note


def test_estimate_describes_continuous_engine_not_bands() -> None:
    e = _text(ESTIMATE_INFRA)
    assert "continuous engine" in e
    assert "capacity × p95 × headroom" in e
