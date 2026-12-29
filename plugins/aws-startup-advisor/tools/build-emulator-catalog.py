#!/usr/bin/env python3
"""build-emulator-catalog.py: turn AWS Emulator's published fidelity data into the knowledge the
rehearse-migration skill reads.

Why
---
What the skill may promise a user depends on what AWS Emulator can do, per service and per
behavior. AWS publishes that evidence with every emulator release: one named test per behavior,
with its result. A pass rate hides which behaviors work, so this tool keeps the names.

Inputs (all public, fetched by hand so this tool stays offline and deterministic)
------
    TAG=$(gh release view -R aws/aws-emulator --json tagName --jq .tagName)
    gh release download $TAG -R aws/aws-emulator -p scores.json.gz
    git clone --depth 1 https://github.com/aws/aws-emulator-evaluation-suite suite
    git clone --depth 1 --filter=blob:none --sparse https://github.com/aws/aws-emulator emu-repo
    git -C emu-repo sparse-checkout set issues/things-that-do-not-work

- scores.json.gz: one result per fidelity test for that release.
- suite/manifest.jsonl: each test's service and labels (plane:control, plane:data, dp:api, dp:native, dp:endpoint).
- emu-repo/issues/things-that-do-not-work/: the gaps the emulator team tracks in the open, one document each.

Layout of skills/rehearse-migration/references/emulator/
-------
- services/<key>.md: hand-written, one small file per service the migration skills generate.
  Front matter (key, name, kind, modes) and then what the preview gets, its conditions and limits.
  This is the only place that judgment is written.
- fidelity/<key>/: generated, one folder per service the emulator publishes tests for. Never edit.
    summary.json       counts per plane, and operations that answer NotImplemented
    data.fail.txt      behaviors of USING the service that do not match AWS, one test name per line
    data.pass.txt      behaviors of using the service that match AWS          (curated services only)
    control.fail.txt   behaviors of CONFIGURING the service that do not match AWS
    control.pass.txt   behaviors of configuring the service that match AWS    (curated services only)
    gaps.txt           titles of the tracked gap documents                     (curated services only)
  A data line ends with the door the test uses: [api], [native] or [endpoint].
- fidelity/_source.json: generated. The release, commits and URLs the files came from.
- README.md: generated. How to use the folder, and one table of the curated services.

Usage
-----
    python3 tools/build-emulator-catalog.py --release v1.0.1504 --scores scores.json.gz \\
        --manifest suite/manifest.jsonl --issues-dir emu-repo/issues/things-that-do-not-work --corpus-commit <sha>
    python3 tools/build-emulator-catalog.py            # rewrite README.md after editing a services/ file
    python3 tools/build-emulator-catalog.py --check    # exit 1 when README.md is out of date

Stdlib only.
"""

import argparse
import gzip
import json
import re
import shutil
import sys
import tempfile
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "skills" / "rehearse-migration" / "references" / "emulator"
FIDELITY, SERVICES, PAGE = ROOT / "fidelity", ROOT / "services", ROOT / "README.md"
KINDS = ("compute", "datastore", "messaging", "storage", "secrets", "edge", "auth", "ai", "other")
MODES = ("container", "emulator", "stand_in", "not_available")
PLANES = ("control", "data_api", "data_native", "data_endpoint")
DOORS = {"dp:api": "api", "dp:native": "native", "dp:endpoint": "endpoint"}


def front_matter(path):
    """The `key: value` lines between the two `---` lines at the top of a services/ file."""
    lines = path.read_text().splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise ValueError(f"{path.name}: no front matter")
    meta = dict(line.split(": ", 1) for line in lines[1:lines.index("---", 1)] if ": " in line)
    meta["modes"] = [m.strip() for m in meta.get("modes", "").split(",") if m.strip()]
    return meta


def load_curated():
    curated, problems = {}, []
    for path in sorted(SERVICES.glob("*.md")):
        try:
            meta = front_matter(path)
        except ValueError as e:
            problems.append(str(e))
            continue
        if meta.get("key") != path.stem or not meta.get("name") or meta.get("kind") not in KINDS or not meta["modes"] or not set(meta["modes"]) <= set(MODES):
            problems.append(f"{path.name}: front matter needs key (the file name), name, kind and modes from {', '.join(MODES)}")
        curated[path.stem] = meta
    return curated, problems


def recover_interrupted_swap():
    """A build killed between its two renames leaves no fidelity/ and one fidelity.*.old beside it: put that back."""
    olds = sorted(FIDELITY.parent.glob("fidelity.*.old"), key=lambda p: p.stat().st_mtime)
    if not FIDELITY.exists() and olds:
        olds.pop().rename(FIDELITY)  # the newest generation that was whole
    for left in olds:  # older leftovers would only get in the way of the next recovery
        shutil.rmtree(left, ignore_errors=True)


def load_summaries():
    return {p.parent.name: json.loads(p.read_text()) for p in FIDELITY.glob("*/summary.json")}


def load_results(scores_path):
    """{manifest key: (result, operation that failed)} for behavioral tests, plus the report's metadata."""
    with gzip.open(scores_path, "rt") as f:
        report = json.load(f)
    results = {}
    for unit in report["units"]:
        if unit.get("kind") != "behavioral" or not isinstance(unit.get("unitId"), str):
            continue
        site = (unit.get("detail") or {}).get("site") or {}
        outcome = unit.get("outcome")
        if outcome == "pass":
            result = "pass"
        elif outcome != "fail":
            continue  # skipped: says nothing about the emulator
        elif site.get("errorCode") == "NotImplemented":
            result = "not_implemented"
        else:
            result = "fail"
        key = unit["unitId"].replace(".", "/", 1)
        if results.get(key, (result,))[0] != result:
            raise SystemExit(f"FAIL: the scores give {key} two different results")  # one would silently win
        results[key] = (result, site.get("errorOperation") or "")
    return {"commit": report.get("commit"), "scored_at": report.get("scoredAt")}, results


def aggregate(manifest_lines, results):
    """Per service: counts per plane, the named tests per list, and NotImplemented operations."""
    services = defaultdict(lambda: {"counts": defaultdict(lambda: [0, 0]), "tests": defaultdict(list), "not_implemented": Counter()})
    for line in manifest_lines:
        row = json.loads(line)
        hit = results.get(row.get("key"))
        if row.get("kind") != "behavioral" or not hit:
            continue
        members, labels, passed = row["service"].split("__"), row.get("labels", []), hit[0] == "pass"
        if len(members) > 1:  # a test across services says something about each, but is nobody's own behavior
            for svc in members:
                services[svc]["counts"]["with_other_services"][1] += 1
                services[svc]["counts"]["with_other_services"][0] += passed
            continue
        svc, name = services[members[0]], row["key"].split("/", 1)[1]
        doors = [DOORS[x] for x in labels if x in DOORS]
        for bucket in (["control"] if "plane:control" in labels else []) + [f"data_{d}" for d in doors]:
            svc["counts"][bucket][1] += 1
            svc["counts"][bucket][0] += passed
        outcome = "pass" if passed else "fail"
        if doors:
            svc["tests"][f"data.{outcome}"].append(f"{name} [{', '.join(doors)}]")
        if "plane:control" in labels:
            svc["tests"][f"control.{outcome}"].append(name)
        if hit[0] == "not_implemented" and hit[1]:
            svc["not_implemented"][hit[1]] += 1
    return services


def read_gaps(issues_dir, known_services):
    """{service: ["Operation: title", ...]} from the tracked gap documents, by the service each file name starts with."""
    by_len = sorted(known_services, key=len, reverse=True)
    gaps = defaultdict(list)
    for path in sorted(Path(issues_dir).glob("*.md")):
        slug = re.sub(r"^\d{8}T\d{6}Z-", "", path.stem)
        svc = next((s for s in by_len if slug == s or slug.startswith(s + "-")), None)
        if not svc:
            continue
        title, operation, lines = "", "", path.read_text(errors="replace").splitlines()
        for i, line in enumerate(lines):
            if line.startswith("# ") and not title:
                title = line[2:].strip()
            elif line.strip() == "## Operation" and i + 1 < len(lines):
                operation = lines[i + 1].strip()
        gaps[svc].append(f"{operation}: {title}" if operation else title or slug)
    return gaps


SERVICE_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


def input_problems(services, matched, behavioral, curated, scored=0):
    """Reasons the inputs cannot be trusted to replace the committed data. scored: test results in the scores file."""
    problems = []
    if behavioral == 0 or matched < behavioral * 0.95:  # v1.0.1504: 99.7% one way, 93.8% the other
        problems.append(f"only {matched} of {behavioral} tests in the manifest have a result in the scores: the two files are not from the same release")
    if scored and matched < scored * 0.9:  # the other direction: results the manifest no longer names would silently vanish from the lists
        problems.append(f"the manifest names only {matched} of the {scored} tests the scores have results for: it is truncated or from another release")
    problems += [f"service name {name!r} in the manifest is not a plain name; refusing to use it as a folder" for name in services if not SERVICE_NAME.fullmatch(name)]
    problems += [f"no test results for the curated service {key}" for key in curated if key not in services]
    return problems


def build_fidelity(args):
    """Build the new data beside the old, and replace the old only when the new is whole. Returns the problems found."""
    meta, results = load_results(args.scores)
    with open(args.manifest) as f:
        rows = f.readlines()
    behavioral = [json.loads(line) for line in rows if '"behavioral"' in line]
    matched = sum(1 for row in behavioral if row.get("kind") == "behavioral" and row.get("key") in results)
    services = aggregate(rows, results)
    curated, malformed = load_curated()
    keys = Counter(row.get("key") for row in behavioral)
    repeated = sorted(k for k, n in keys.items() if n > 1)
    if repeated:  # each would be counted twice
        malformed = malformed + [f"the manifest names {len(repeated)} tests more than once, for example {repeated[0]}"]
    problems = malformed + input_problems(services, matched, len(behavioral), curated, scored=len(results))
    final = FIDELITY
    before = len(list(final.glob("*/summary.json"))) if final.is_dir() else 0
    if len(services) < before * 0.8 and not args.allow_shrink:  # a truncated manifest matches its own rows perfectly
        problems.append(f"the new data covers {len(services)} services where the existing data covers {before}; pass --allow-shrink if AWS really dropped that many")
    if problems:
        return problems
    gaps = read_gaps(args.issues_dir, services) if args.issues_dir else {}
    build = Path(tempfile.mkdtemp(prefix="fidelity.", dir=final.parent))  # its own folder, so two builds cannot write into each other
    old = final.with_name(build.name + ".old")
    try:
        write_fidelity(build, args, meta, services, gaps, curated)
        if final.exists():
            final.rename(old)  # the previous generation stays whole until the new one is in place
        build.rename(final)
    except BaseException:
        if old.exists() and not final.exists():
            old.rename(final)
        shutil.rmtree(build, ignore_errors=True)
        raise
    shutil.rmtree(old, ignore_errors=True)
    return []


def write_fidelity(FIDELITY, args, meta, services, gaps, curated):
    source = {
        "schema": "rehearse-migration.emulator-fidelity/v2",
        "release": args.release, "emulator_commit": meta["commit"], "scored_at": meta["scored_at"], "corpus_commit": args.corpus_commit,
        "scores": f"https://github.com/aws/aws-emulator/releases/download/{args.release}/scores.json.gz",
        "corpus": "https://github.com/aws/aws-emulator-evaluation-suite",
        "gaps": "https://github.com/aws/aws-emulator/tree/main/issues/things-that-do-not-work",
        "how_to_read": "Every line of a .txt list is the name of one fidelity test: a behavior AWS has, checked on the emulator. pass: the emulator matched AWS. "
                       "fail: it did not. control: configuring resources. data: using them, through the door named at the end of the line (api: the signed AWS API; "
                       "native: a database, cache or broker client; endpoint: an HTTP endpoint or socket). The test's source is "
                       "behavioral/<service>/check_<name with underscores>.py in the corpus.",
    }
    (FIDELITY / "_source.json").write_text(json.dumps(source, indent=1) + "\n")
    for key in sorted(services):
        svc, folder = services[key], FIDELITY / key
        folder.mkdir()
        summary = {k: svc["counts"][k] for k in (*PLANES, "with_other_services") if svc["counts"][k][1]}
        if svc["not_implemented"]:
            summary["not_implemented"] = [op for op, _ in svc["not_implemented"].most_common(20)]
        if gaps.get(key):
            summary["tracked_gaps"] = len(gaps[key])
        text = re.sub(r"\[\s+(\d+),\s+(\d+)\s+\]", r"[\1, \2]", json.dumps(summary, indent=1, sort_keys=True))  # each count pair on one line
        (folder / "summary.json").write_text(text + "\n")
        lists = {name: svc["tests"][name] for name in ("data.fail", "control.fail") + (("data.pass", "control.pass") if key in curated else ())}
        if key in curated and gaps.get(key):
            lists["gaps"] = gaps[key]
        for name, lines in lists.items():
            if lines:
                (folder / f"{name}.txt").write_text("\n".join(sorted(lines)) + "\n")


def cell(entry, key):
    passed, total = entry.get(key, [0, 0])
    return f"{passed}/{total}" if total else "none"


def render_page(curated, summaries, source):
    lines = [
        "# What AWS Emulator can provide for a preview",
        "",
        "Generated by `tools/build-emulator-catalog.py`. Do not edit this file; edit the files in `services/` and rerun the tool.",
        "",
        f"The test results are from AWS Emulator **{source['release']}** (scored {str(source['scored_at'])[:10]}), published by AWS with each release. "
        "The emulator changes several times a day: when the installed version is newer, a limit may be gone, and a rehearsal that contradicts these files wins.",
        "",
        "## How to use this folder",
        "",
        "1. Find each AWS service of the design in the tables below. Put its key in the component's `aws.emulator_service`.",
        "2. Read `services/<key>.md` for that service only. It says what the preview gets, the conditions for it, and the limits.",
        "3. Use the **first** mode listed. Use a later mode only when a condition of the first cannot be met, and name that condition in `local.reason`. `rehearse.py plan` refuses a mode the file does not list.",
        "4. For a service in `emulator` mode, check the features this application actually uses against the named behaviors in `fidelity/<key>/`. "
        "Search, do not read whole files: `grep -i -e fifo -e 'dead-letter' fidelity/sqs/data.*.txt`. A hit in `data.fail.txt` is a behavior that differs from AWS; "
        "a hit in `data.pass.txt` is one that matches; no hit means AWS publishes no test of it and you must say it is untested. Put what you find in `local.reason`.",
        "5. A service with no file in `services/`: if `fidelity/<key>/` exists, read `summary.json` and the `.fail.txt` lists. Use `emulator` only when the summary shows "
        "passing tests for the way the application uses the service (control, API, native or endpoint) and no line in `data.fail.txt` names a feature it depends on. "
        "The page then states that the claim rests on the published tests alone. With no folder there is no evidence: use `not_available`. Compute is never runnable on this basis.",
        "",
        "## What is in `fidelity/<key>/`",
        "",
        "| File | Content |",
        "| --- | --- |",
        "| `summary.json` | Tests passed out of tests with a result, per plane, and the operations that answer `NotImplemented` |",
        "| `data.fail.txt` | Behaviors of **using** the service that do not match AWS. One test name per line |",
        "| `data.pass.txt` | Behaviors of using the service that match AWS |",
        "| `control.fail.txt` | Behaviors of **configuring** the service that do not match AWS. The Terraform rehearsal checks this plane live, so read it only to explain a rehearsal result |",
        "| `control.pass.txt` | Behaviors of configuring the service that match AWS |",
        "| `gaps.txt` | Titles of the gap documents the emulator team tracks, as `Operation: title` |",
        "",
        "A data line ends with the door the test uses: `[api]` the signed AWS API, `[native]` a database, cache or broker client, `[endpoint]` an HTTP endpoint or socket. "
        "Services without a file in `services/` have only `summary.json` and the two `.fail.txt` lists. In the tables, each count is tests passed out of tests with a result, "
        "and \"none\" means AWS publishes no test of that kind.",
        "",
    ]
    for kind in KINDS:
        rows = [(k, v) for k, v in curated.items() if v["kind"] == kind]
        if not rows:
            continue
        lines += [f"## {kind.capitalize()}", "", "| Service | Read | Modes, first is the default | Control | API | Native | Endpoint |", "| --- | --- | --- | --- | --- | --- | --- |"]
        for key, v in rows:
            f = summaries.get(key, {})
            lines.append(f"| {v['name']} | `services/{key}.md` | {', '.join(f'`{m}`' for m in v['modes'])} | " + " | ".join(cell(f, p) for p in PLANES) + " |")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release")
    ap.add_argument("--scores")
    ap.add_argument("--manifest")
    ap.add_argument("--issues-dir")
    ap.add_argument("--corpus-commit")
    ap.add_argument("--allow-shrink", action="store_true", help="accept new data that covers far fewer services than the existing data")
    ap.add_argument("--check", action="store_true", help="fail when README.md is out of date or a services/ file is malformed")
    a = ap.parse_args(argv)
    recover_interrupted_swap()
    if a.release or a.scores or a.manifest:
        if a.check or not (a.release and a.scores and a.manifest):
            ap.error("rebuilding the fidelity data needs --release, --scores and --manifest, without --check")
        refused = build_fidelity(a)
        if refused:
            for line in refused:
                print(f"FAIL: {line}", file=sys.stderr)
            print("The existing fidelity data was left untouched.", file=sys.stderr)
            return 1
    curated, problems = load_curated()
    summaries, source = load_summaries(), json.loads((FIDELITY / "_source.json").read_text())
    problems += [f"services/{k}.md: no fidelity/{k}/ folder for this key" for k in curated if k not in summaries]
    page = render_page(curated, summaries, source)
    if a.check:
        if not PAGE.is_file() or PAGE.read_text() != page:
            problems.append("README.md is out of date. Rerun this tool.")
        for line in problems:
            print(f"FAIL: {line}", file=sys.stderr)
        if not problems:
            print(f"PASS: {len(curated)} curated services, {len(summaries)} with published tests from {source['release']}")
        return 1 if problems else 0
    if problems:  # a malformed or uncovered services/ file: say so and do not present the index as good
        for line in problems:
            print(f"FAIL: {line}", file=sys.stderr)
        return 1
    PAGE.write_text(page)
    print(f"wrote README.md for {len(curated)} curated services; {len(summaries)} services have published tests from {source['release']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
