"""Text contract: azure-to-aws never presents MGN as the decided VM cutover.

Q-C6 (vm_cutover) is ESSENTIAL with no default because MGN replication and a rebuild produce
different runbooks. Two design-ref rows nevertheless read "EC2, MGN-based cutover", which an
agent loading them alongside Q-C6 cannot reconcile, and the question gave a startup with a
handful of scripted VMs no signal that a rebuild is usually the smaller project. This pins the
rows to defer to Q-C6 and the question to carry the estate-sized hint without a default.
"""
from __future__ import annotations

from pathlib import Path

AZURE = Path(__file__).resolve().parent.parent / "skills" / "azure-to-aws" / "references"


def test_design_refs_defer_vm_cutover_to_q_c6() -> None:
    compute = (AZURE / "design-refs" / "compute.md").read_text(encoding="utf-8")
    index = (AZURE / "design-refs" / "index.md").read_text(encoding="utf-8")
    for text, name in ((compute, "compute.md"), (index, "index.md")):
        row = next(ln for ln in text.splitlines() if ln.startswith("| `Microsoft.Compute/virtualMachines`"))
        assert "MGN-based cutover" not in row, f"{name}: row decides the cutover Q-C6 leaves open"
        assert "Q-C6" in row and "MGN" in row and "rebuild" in row, f"{name}: {row}"


def test_q_c6_keeps_no_default_and_carries_the_sizing_hint() -> None:
    text = (AZURE / "phases" / "clarify" / "clarify-compute.md").read_text(encoding="utf-8")
    start = text.index("### Q-C6")
    stop = text.index("### Q-C7", start)
    q = text[start:stop]
    assert "**No default.**" in q
    assert "it is advice, not a default" in q
    assert "Build provenance decides first" in q
    assert "virtualMachineScaleSets" in q and "point at **[B]** at any count" in q
    assert "point at **[A]**, unless the Azure Edition blocker below suppresses [A]" in q
    assert "stateful" in q
    assert "one answer for the whole estate" in q and "the runbook and the estimate apply" in q
    assert "`generate-artifacts-docs.md` step 3" in q
    docs = (AZURE / "phases/generate/generate-artifacts-docs.md").read_text(encoding="utf-8")
    assert "`vm_cutover` applies to every VM" in docs and "**rebuild candidate**" in docs
    flat = " ".join(docs.split())
    assert "a VM extension that builds or configures the guest" in flat
    assert "Monitoring, login, and security agents" in flat and "do not count" in flat
    assert "overrides[]" not in q, "vm_cutover is a scalar in preferences.json; do not invent a per-VM field"
