#!/usr/bin/env python3
"""phase-load-budget.py — measure what each phase of a skill loads against the skill's own budget.

WHY: gcp-to-aws/SKILL.md § Context Budget says "Each phase should load no more than ~800 lines
of instructions" and that new reference files must be split or made conditional when a phase
would exceed it. Nothing measured it. The standard infrastructure route of Estimate loads about
three times the budget and Generate about four, and every new fragment grows that silently.

This tool reads a per-skill manifest (`skills/<skill>/references/phase-load-manifest.json`)
that lists, for each phase route, the instruction files the phase orchestrator loads
unconditionally on that route (the "Load `x.md`" statements in the phase file, minus the ones
behind a condition). It sums their line counts and reports each route against the budget the
manifest declares. Vendored copies count (the agent reads them); user artifacts (JSON profiles,
MCP results) do not, matching the budget's own wording.

Two failure classes, gated differently (same pattern as model-staleness.py and
pricing-staleness.py):

    - A manifest that names a file that does not exist, a route with no files, or a route whose
      `orchestrator` (the phase file or SKILL.md that loads the route) is missing, is a
      correctness problem (a phase file was renamed and the manifest was not). Fails ALWAYS.
    - A route over its budget is a design debt, not a defect: it warns by default and fails
      only under --strict, so the number is visible on every CI run without blocking work.

Modes (run from anywhere; paths resolve relative to this file):

    python3 plugins/aws-startup-advisor/tools/phase-load-budget.py            # warn on over-budget
    python3 plugins/aws-startup-advisor/tools/phase-load-budget.py --strict   # fail on over-budget
    python3 plugins/aws-startup-advisor/tools/phase-load-budget.py --json     # machine-readable

Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
MANIFEST_GLOB = "skills/*/references/phase-load-manifest.json"


class Findings:
    def __init__(self) -> None:
        self.hard: list[str] = []
        self.over: list[str] = []
        self.notes: list[str] = []
        self.report: list[dict] = []


def line_count(path: Path) -> int:
    with path.open("rb") as fh:
        return sum(1 for _ in fh)


def check_manifest(manifest_path: Path, plugin_root: Path, findings: Findings) -> None:
    skill_dir = manifest_path.parent.parent
    skill = skill_dir.name
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        findings.hard.append(f"{skill}: manifest is not valid JSON ({exc.msg} at line {exc.lineno}).")
        return
    budget = manifest.get("budget_lines")
    if not isinstance(budget, int) or isinstance(budget, bool) or budget <= 0:
        findings.hard.append(f"{skill}: manifest has no positive integer `budget_lines`.")
        return
    routes = manifest.get("routes")
    if not isinstance(routes, dict) or not routes:
        findings.hard.append(f"{skill}: manifest has no `routes`.")
        return
    for route, spec in routes.items():
        files = spec.get("files") if isinstance(spec, dict) else None
        if not isinstance(files, list) or not files:
            findings.hard.append(f"{skill}/{route}: route lists no files.")
            continue
        orchestrator = spec.get("orchestrator")
        if not isinstance(orchestrator, str) or not (skill_dir / orchestrator).is_file():
            findings.hard.append(
                f"{skill}/{route}: `orchestrator` {orchestrator!r} is not a file in the skill — every route names the "
                "phase file (or SKILL.md) that loads it, so the route-coverage test does not have to guess it from the route name."
            )
        total = 0
        per_file: list[dict] = []
        for rel in files:
            path = skill_dir / rel
            if not path.is_file():
                findings.hard.append(f"{skill}/{route}: `{rel}` does not exist — the phase file moved and the manifest did not.")
                continue
            n = line_count(path)
            total += n
            per_file.append({"file": rel, "lines": n})
        per_file.sort(key=lambda e: -e["lines"])
        entry = {"skill": skill, "route": route, "budget_lines": budget, "loaded_lines": total,
                 "ratio": round(total / budget, 2), "files": per_file}
        findings.report.append(entry)
        if total > budget:
            biggest = ", ".join(f"{e['file']} ({e['lines']})" for e in per_file[:3])
            findings.over.append(
                f"{skill}/{route}: loads {total} lines against a {budget}-line budget ({total / budget:.1f}x). "
                f"Largest: {biggest}. Split the largest file or move a section behind a condition."
            )
        else:
            findings.notes.append(f"{skill}/{route}: {total} lines of {budget} ({budget - total} of headroom).")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--strict", action="store_true", help="also fail on over-budget routes. Missing files fail regardless.")
    ap.add_argument("--json", action="store_true", help="print a JSON report to stdout instead of the text summary.")
    args = ap.parse_args()

    findings = Findings()
    manifests = sorted(PLUGIN_ROOT.glob(MANIFEST_GLOB))
    if not manifests:
        print("ERROR: no phase-load-manifest.json under skills/*/references/", file=sys.stderr)
        return 1
    for m in manifests:
        check_manifest(m, PLUGIN_ROOT, findings)

    if args.json:
        print(json.dumps({"strict": args.strict, "routes": findings.report}, indent=2))
    else:
        for note in findings.notes:
            print(f"  ok: {note}")
    for failure in findings.hard:
        print(f"  ERROR: {failure}", file=sys.stderr)
    for failure in findings.over:
        print(f"  {'ERROR' if args.strict else 'WARN'}: {failure}", file=sys.stderr)

    summary_out = sys.stderr if args.json else sys.stdout
    should_fail = bool(findings.hard) or (args.strict and bool(findings.over))
    if should_fail:
        n = len(findings.hard) + (len(findings.over) if args.strict else 0)
        print(f"\nphase-load-budget: {n} problem(s) — failing.", file=sys.stderr)
        return 1
    if findings.over:
        print(f"\nphase-load-budget: {len(findings.over)} route(s) over budget — warn-only (--strict fails on these).", file=summary_out)
        return 0
    print("\nphase-load-budget: every route within budget.", file=summary_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
