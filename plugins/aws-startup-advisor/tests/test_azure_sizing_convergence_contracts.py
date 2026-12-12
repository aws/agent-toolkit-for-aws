"""Guard: azure-to-aws right-sizing converged onto the continuous engine for DATABASES, and
VMs are sized like-for-like (continuous VM convergence deferred).

The database rubric's three-band bucketer (<=35% -> quarter, <=70% -> half, else same) plus
the four-level aggressiveness slider were replaced with gcp-to-aws's continuous rule
(capacity x p95 x headroom, anchored and step-capped), reading flexible-server-rds-sizing.json
as the catalog. VMs do NOT get a measured rule: Azure's only VM memory metric is
'Available Memory Bytes', whose P95 is the idle tail and cannot safely drive a downsize of a
fixed-ratio family, so compute.md § 5 keeps VMs like-for-like pending a busy-tail signal.

Azure sizing is prose-driven (no size-from-utilization script), so these contracts anchor on
the thresholds JSON keys and on stable substrings in the rubrics that a benign rewording could
silently drop:

1. The thresholds file carries the continuous engine and NO longer carries band/slider keys.
2. The preference model is cost_optimization only; the aggressiveness slider is retired.
3. database.md runs the engine, requires BOTH cpu and memory rows eligible, uses the
   memory_percent fraction, and cites schema-required evidence (metric_error, sample_count).
4. compute.md sizes VMs like-for-like, states WHY no VM measured rule runs, and names the
   follow-up; the memory signal file marks the VM path deferred.
5. No dead warning code: the VM-only rightsizing_memory_unverified code was removed with the
   VM measured path.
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
DESIGN_INFRA = SKILL / "references" / "phases" / "design" / "design-infra.md"
CLARIFY_GLOBAL = SKILL / "references" / "phases" / "clarify" / "clarify-global.md"
ESTIMATE_INFRA = SKILL / "references" / "phases" / "estimate" / "estimate-infra.md"


def _json(path: Path) -> dict:
    return json.loads(path.read_text())


def _text(path: Path) -> str:
    return path.read_text()


def test_thresholds_carry_continuous_engine_and_drop_bands() -> None:
    t = _json(THRESHOLDS)
    assert t["headroom_factor"] == 1.3
    assert t["step_cap"] == {"balanced": 2, "aggressive": None}
    assert "p95_bands" not in t
    assert "aggressiveness" not in t
    # Fail-closed confidence contract preserved (also asserted by the RDfA test).
    req = t["confidence_rules"]["measured_requires"]
    assert "sample_count > 0" in req
    assert "Null/unknown window_days fails closed" in req
    assert t["confidence_rules"]["min_window_days"] == 14


def test_engine_is_database_scoped_and_vm_path_is_deferred() -> None:
    t = _json(THRESHOLDS)
    # The engine's memory term is the DB memory_percent fraction.
    assert "memory_percent" in t["memory_signal"]["database"]
    # VMs are explicitly NOT sized by this engine, with the reason recorded.
    deferred = t["memory_signal"]["_vm_deferred"]
    assert "Available Memory Bytes" in deferred
    assert "idle tail" in deferred
    # There is no VM available-bytes downsize term anymore.
    assert "vm" not in t["memory_signal"]
    assert "memory_available_bytes" not in THRESHOLDS.read_text()


def test_preference_model_is_cost_optimization_only() -> None:
    t = _json(THRESHOLDS)
    model = t["_preference_model"]
    for level in ("conservative", "balanced", "aggressive"):
        assert level in model
    assert "retired" in model
    assert "target_utilization" not in THRESHOLDS.read_text()
    assert "aggressiveness slider" not in _text(CLARIFY_GLOBAL)
    assert "step_cap" in _text(CLARIFY_GLOBAL)


def test_database_rule_requires_both_rows_and_cites_schema_evidence() -> None:
    d = _text(DATABASE)
    # Both CPU and memory rows must be eligible (not a single "eligible P95").
    assert "both" in d and "`cpu_percent` and `memory_percent`" in d
    assert "capacity × p95 × headroom" in d
    assert "memory_percent.p95" in d
    assert "flexible-server-rds-sizing.json" in d
    # Measured entries cite the schema-required eligibility fields PER SIGNAL (F7), so the
    # artifact can show that both the cpu and memory rows passed the gate.
    assert 'sizing_provenance: "measured"' in d
    assert "cpu: {p95, metric_error, sample_count, window_days}" in d
    assert "memory: {p95, metric_error, sample_count, window_days}" in d
    assert "never pick above the anchor" in d
    # A burstable source stays like-for-like because the catalog has no baseline (F8),
    # and that declared path is stamped with a named reason (F9).
    assert "burstable source" in d.lower() and "floors.burstable_caution" in d
    # F9: the burstable-no-baseline branch stamps a named reason, not an invented one.
    assert 'declared_reason: "burstable_no_baseline"' in d
    assert "aggressiveness slider are gone" in d


def test_no_stale_band_wording_in_discover_rdfa() -> None:
    # F5: the retired bands must not be named as a live consumer of the metrics.
    rdfa = _text(SKILL / "references" / "phases" / "discover" / "discover-rdfa.md")
    assert "rubric bands" not in rdfa
    assert "P95 rubric bands" not in rdfa
    # memory_available_bytes is captured but documented as not yet consumed (VM deferred).
    assert "not" in rdfa and "memory_available_bytes" in rdfa


def test_compute_sizes_vms_like_for_like_and_names_the_follow_up() -> None:
    c = _text(COMPUTE)
    assert "sized like-for-like" in c
    assert "No measured auto-downsize runs for a VM" in c
    # The reason is stated: the available-bytes idle tail.
    assert "Available Memory Bytes" in c and "idle" in c
    assert "follow-up" in c
    # The band is referenced only as the thing that was removed.
    assert "three-band" in c
    # VMs are table/inferred, never measured.
    assert 'sizing_provenance: "table"' in c


def test_vm_table_note_says_like_for_like_and_deferred() -> None:
    note = _json(VM_TABLE)["_measured_sizing"]
    assert "LIKE-FOR-LIKE" in note
    assert "NO measured auto-downsize" in note
    assert "follow-up" in note


def test_dead_vm_warning_code_removed() -> None:
    assert "rightsizing_memory_unverified" not in _text(DESIGN_INFRA)
    assert "rightsizing_memory_unverified" not in _text(COMPUTE)


def test_estimate_describes_continuous_engine() -> None:
    e = _text(ESTIMATE_INFRA)
    assert "continuous engine" in e
    assert "capacity × p95 × headroom" in e
