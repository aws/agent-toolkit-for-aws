#!/usr/bin/env python3
"""pricing-staleness.py — surface stale pricing caches across the migration skills.

WHY: every Estimate phase prices a migration from a cached snapshot (there is no live
pricing lookup). Each cache already declares its own freshness contract — a
`**Last updated:** YYYY-MM-DD` line plus a "more than N days" staleness note in the
markdown caches, `_meta.last_updated` + `_meta.staleness_days` or `as_of` + `max_age_days`
in the JSON caches — and the skills tell the agent to flag estimates built on a cache
past its window. Nothing enforced the contract itself, so a cache could sit two months
past its own window with no signal to anyone but the end user reading a caveat.

This is the pricing sibling of `model-staleness.py`: it reads each cache's OWN declared
date and window and reports drift. Vendored copies are not compared here;
`lint:vendored-parity` (tools/sync-vendored.py --check) already does that.

Everything this script reads lives inside this plugin directory. It does not depend on,
or write to, anything at the repository root.

Two failure classes, gated differently:

    - A listed cache that is missing, or whose freshness contract cannot be read (no
      date, no window, a date that is not a calendar date, a date in the future), is a
      correctness problem — the plugin is inconsistent right now. Fails ALWAYS.
    - Staleness (the snapshot aged past its window) is time-based. It fails ONLY under
      --strict and stays warn-only otherwise, so an aged cache does not block unrelated
      work; the warning is the signal to schedule a refresh.

Modes (run from anywhere; paths resolve relative to this file):

    python3 plugins/aws-startup-advisor/tools/pricing-staleness.py
        # exit 1 on a missing cache or malformed contract; staleness is warn-only
    python3 plugins/aws-startup-advisor/tools/pricing-staleness.py --strict
        # ALSO exit 1 on staleness (use for a scheduled refresh check)
    python3 plugins/aws-startup-advisor/tools/pricing-staleness.py --json
        # machine-readable report on stdout (one object per cache)

Stdlib only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

# tools/pricing-staleness.py -> plugins/aws-startup-advisor/
PLUGIN_ROOT = Path(__file__).resolve().parent.parent

# Canonical pricing caches. Vendored copies under references/vendored/ are
# deliberately absent: lint:vendored-parity keeps them byte-identical, so the
# canonical file's contract is theirs. Add a cache here when a skill gains one;
# a listed path that disappears is a hard failure, not a silent pass.
CACHES: tuple[Path, ...] = (
    Path("skills/shared/pricing/aws-infra-pricing.json"),
    Path("skills/shared/ai/bedrock-pricing-cache.md"),
    Path("skills/gcp-to-aws/references/shared/pricing-cache.md"),
    # Conditional slices of pricing-cache.md: carry the same freshness contract.
    Path("skills/gcp-to-aws/references/shared/pricing-cache-compliance.md"),
    Path("skills/gcp-to-aws/references/shared/pricing-cache-source-provider.md"),
    Path("skills/gcp-to-aws/references/shared/gcp-infra-pricing-cache.md"),
    Path("skills/azure-to-aws/references/shared/pricing-cache.md"),
    Path("skills/heroku-to-aws/references/shared/heroku-pricing-cache.md"),
    Path("skills/render-to-aws/knowledge/estimate/render-pricing-cache.json"),
)

# Markdown contract. The date line may carry a parenthetical refresh note after
# the date. The window is either the explicit form model-staleness.py uses or
# the prose form the pricing caches already carry ("more than 30 days after").
MD_DATE_RE = re.compile(r"^\*\*Last updated:\*\*\s*(\d{4}-\d{2}-\d{2})\b", re.MULTILINE)
MD_WINDOW_EXPLICIT_RE = re.compile(r"^\*\*Staleness window:\*\*\s*(\d+)\s*days?\b", re.MULTILINE)
MD_WINDOW_PROSE_RE = re.compile(r"more than\s+(\d+)\s+days\s+after", re.IGNORECASE)


def days_since(iso_date: str) -> int:
    then = datetime.strptime(iso_date, "%Y-%m-%d").date()
    return (date.today() - then).days


class Findings:
    def __init__(self) -> None:
        self.hard: list[str] = []
        self.stale: list[str] = []
        self.notes: list[str] = []
        self.report: list[dict] = []


def read_contract(path: Path) -> tuple[str | None, int | None, str | None]:
    """Return (last_updated, window_days, error). Exactly one of error / the pair is set."""
    if path.suffix == ".json":
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            return None, None, f"not valid JSON ({exc.msg} at line {exc.lineno})"
        meta = data.get("_meta") if isinstance(data.get("_meta"), dict) else {}
        last = meta.get("last_updated") or data.get("as_of")
        window = meta.get("staleness_days") if "staleness_days" in meta else data.get("max_age_days")
        if not isinstance(last, str):
            return None, None, "no `_meta.last_updated` or `as_of` string — the freshness contract is missing"
        if not isinstance(window, int) or isinstance(window, bool) or window <= 0:
            return None, None, "no positive integer `_meta.staleness_days` or `max_age_days` — the window is missing"
        return last, window, None

    text = path.read_text(encoding="utf-8")
    m_date = MD_DATE_RE.search(text)
    if m_date is None:
        return None, None, "no '**Last updated:** YYYY-MM-DD' line — the freshness contract is missing"
    m_win = MD_WINDOW_EXPLICIT_RE.search(text) or MD_WINDOW_PROSE_RE.search(text)
    if m_win is None:
        return None, None, (
            "no staleness window — add '**Staleness window:** N days' or a "
            "'more than N days after' note"
        )
    return m_date.group(1), int(m_win.group(1)), None


def check_plugin(plugin_root: Path, findings: Findings) -> None:
    for rel in CACHES:
        path = plugin_root / rel
        entry: dict = {"cache": str(rel)}
        if not path.is_file():
            findings.hard.append(f"{rel}: MISSING — a pricing cache the Estimate phases read. Restore it or remove it from CACHES deliberately.")
            entry["status"] = "missing"
            findings.report.append(entry)
            continue
        last, window, err = read_contract(path)
        if err is not None:
            findings.hard.append(f"{rel}: {err}.")
            entry["status"] = "malformed"
            entry["error"] = err
            findings.report.append(entry)
            continue
        assert last is not None and window is not None
        entry.update({"last_updated": last, "window_days": window})
        try:
            age = days_since(last)
        except ValueError:
            findings.hard.append(f"{rel}: last updated '{last}' is not a real calendar date.")
            entry["status"] = "malformed"
            findings.report.append(entry)
            continue
        entry["age_days"] = age
        if age < 0:
            # A future date would read as "fresh" forever and disable the gate.
            findings.hard.append(f"{rel}: last updated {last} is in the future ({-age}d from now). Fix the date.")
            entry["status"] = "malformed"
        elif age > window:
            findings.stale.append(
                f"{rel}: STALE — last updated {last} ({age}d ago), window {window}d, over by {age - window}d. "
                f"Re-verify the rates against their cited sources and bump the date."
            )
            entry["status"] = "stale"
        else:
            findings.notes.append(f"{rel}: fresh — {age}d old (window {window}d, {window - age}d of headroom).")
            entry["status"] = "fresh"
        findings.report.append(entry)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--strict", action="store_true", help="also fail on staleness. Missing / malformed contracts fail regardless.")
    ap.add_argument("--json", action="store_true", help="print a JSON report to stdout instead of the text summary.")
    args = ap.parse_args()

    findings = Findings()
    check_plugin(PLUGIN_ROOT, findings)

    if args.json:
        print(json.dumps({"strict": args.strict, "caches": findings.report}, indent=2))
    else:
        for note in findings.notes:
            print(f"  ok: {note}")
    for failure in findings.hard:
        print(f"  ERROR: {failure}", file=sys.stderr)
    for failure in findings.stale:
        label = "ERROR" if args.strict else "WARN"
        print(f"  {label}: {failure}", file=sys.stderr)

    should_fail = bool(findings.hard) or (args.strict and bool(findings.stale))
    if should_fail:
        n = len(findings.hard) + (len(findings.stale) if args.strict else 0)
        print(f"\npricing-staleness: {n} problem(s) — failing.", file=sys.stderr)
        return 1
    summary_out = sys.stderr if args.json else sys.stdout
    if findings.stale:
        print(f"\npricing-staleness: {len(findings.stale)} stale cache(s) — warn-only (--strict fails on these).", file=summary_out)
        return 0
    print("\npricing-staleness: every pricing cache is within its declared window.", file=summary_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
