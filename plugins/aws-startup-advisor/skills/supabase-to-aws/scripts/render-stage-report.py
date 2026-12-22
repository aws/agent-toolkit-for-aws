#!/usr/bin/env python3
"""Render a stage report (Mobilize, Migrate or Modernize) as HTML and a Markdown twin.

Usage:
  python3 render-stage-report.py --stage mobilize|migrate|modernize --migration-dir DIR [--skill-base DIR]

Reads <stage>-results.json from the migration directory (and, when present, the
read-only side files source-inventory.json, preferences.json, .phase-status.json
and cost-estimate.json) and writes <stage>-report.html and <stage>-report.md as a
pair, atomically. The same input gives the same bytes: no clock, no network.
A missing or invalid input exits 1 with one line on stderr and writes nothing.
Standard library only. The low-level helpers come from the plan renderer.
"""
from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

import importlib.util  # noqa: E402


def _sibling(module_name: str, filename: str):
    module = sys.modules.get(module_name)
    if module is None:
        spec = importlib.util.spec_from_file_location(module_name, HERE / filename)
        module = importlib.util.module_from_spec(spec)
        sys.modules[module_name] = module
        spec.loader.exec_module(module)
    return module


M = _sibling("stage_report_model", "stage-report-model.py")
P = _sibling("render_supabase_migration_plan", "render-supabase-migration-plan.py")
SECTIONS = _sibling("stage_report_sections", "stage-report-sections.py")
RenderError, h, ws, md_escape = P.RenderError, P.h, P.ws, P.md_escape

SIDE_FILES = {
    "inventory": "source-inventory.json",
    "preferences": "preferences.json",
    "phase": ".phase-status.json",
    "cost": "cost-estimate.json",
}
PROG = "render-stage-report"


def slug(label: object) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(label).lower()).strip("-")


# --------------------------------------------------------------------------
# Inline parts: str, ("b", t), ("status", label), ("code", t)
# --------------------------------------------------------------------------

_MD_CODE_UNSAFE = re.compile(r"[`<>&|\\\[\]]")


# A date, a time, a resource type or id, or a path: letters, digits and underscores joined by - . : or /.
_KEEP_WHOLE = re.compile(r"[A-Za-z0-9_]+(?:[-.:/][A-Za-z0-9_]+)+")
_KEEP_WHOLE_MAX = 25  # a time such as 2026-10-22T17:52:19Z or an AWS id such as subnet-0123456789abcdef0; longer names may wrap


def text_html(text: object) -> str:
    """Escaped text in which each date, time or short id of up to 25 characters is kept on one line.

    HTML only: the Markdown twin is unchanged.
    """
    value = P.squash(text)
    out, last = [], 0
    for found in _KEEP_WHOLE.finditer(value):
        if len(found.group(0)) > _KEEP_WHOLE_MAX:
            continue
        out.append(html.escape(value[last:found.start()], quote=True))
        out.append('<span class="nowrap">' + found.group(0) + "</span>")
        last = found.end()
    out.append(html.escape(value[last:], quote=True))
    return "".join(out)


def inline_html(parts: object) -> str:
    if isinstance(parts, str):
        return text_html(parts)
    out = []
    for part in parts:
        if isinstance(part, str):
            out.append(text_html(part))
        elif part[0] == "b":
            out.append("<strong>" + h(part[1]) + "</strong>")
        elif part[0] == "status":
            label = ws(part[1])
            out.append('<span class="badge badge-status-' + slug(label) + '">' + h(label) + "</span>")
        elif part[0] == "code":
            # A code value without spaces (a hash, an id, a name) is kept whole; a command or sentence wraps at its spaces.
            attrs = "" if " " in ws(part[1]) else ' class="value"'
            out.append("<code" + attrs + ">" + h(part[1]) + "</code>")
    return "".join(out)


def inline_md(parts: object, cell: bool = False) -> str:
    if isinstance(parts, str):
        return md_escape(parts, cell)
    out = []
    for index, part in enumerate(parts):
        lead = index == 0
        if isinstance(part, str):
            out.append(md_escape(part, cell, lead))
        elif part[0] == "b" and not cell:
            out.append("**" + md_escape(part[1], lead=False) + "**")
        elif part[0] == "code" and not _MD_CODE_UNSAFE.search(str(part[1])) and ws(part[1]):
            out.append("`" + ws(part[1]) + "`")
        else:
            out.append(md_escape(part[-1], cell, lead))
    return "".join(out)


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------


def build_css(skill_base: Path) -> str:
    css = P.extract_css(skill_base)
    addendum = M.STAGE_CSS_ADDENDUM
    for pattern, label in P.CSS_FORBIDDEN:
        if pattern.search(addendum):
            raise RenderError("stage CSS invalid: it contains " + label)
    return css.replace("</style>", addendum.strip("\n") + "\n</style>", 1)


def render_html(stage: str, sections: list, css: str) -> str:
    title = M.PHASE_TITLES[stage]
    titles = M.SECTION_TITLES[stage]
    toc = ['<nav class="toc" id="toc" aria-label="Table of contents">', '<p class="toc-title">Contents</p>']
    toc += ['<a href="#' + sid + '">' + h(titles[sid]) + "</a>" for sid, _ in sections]
    toc.append("</nav>")
    out = [
        "<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="UTF-8">',
        '<meta name="viewport" content="width=device-width, initial-scale=1.0">',
        "<title>" + h(title) + "</title>", css, "</head>", "<body>", '<div class="report">',
        "<h1>" + h(title) + "</h1>",
    ]
    for index, (sid, blocks) in enumerate(sections):
        out += ['<section id="' + sid + '">', "<h2>" + h(titles[sid]) + "</h2>"]
        for block in blocks:
            kind = block[0]
            if kind == "verdict":
                out.append('<p class="verdict-headline">' + h(block[1]) + "</p>")
            elif kind == "meta":
                out.append('<p class="verdict-meta">' + h(block[1]) + "</p>")
            elif kind == "p":
                out.append("<p>" + inline_html(block[1]) + "</p>")
            elif kind == "h3":
                out.append("<h3>" + h(block[1]) + "</h3>")
            elif kind == "label":
                out.append('<p class="list-label">' + h(block[1]) + "</p>")
            elif kind in ("ul", "ol"):
                out.append("<" + kind + ">")
                out += ["<li>" + inline_html(item) + "</li>" for item in block[1]]
                out.append("</" + kind + ">")
            elif kind == "box":
                out.append('<div class="verdict' + block[1] + '"><strong>' + h(block[2]) + "</strong> " + inline_html(block[3]) + "</div>")
            elif kind == "table":
                _, caption, headers, rows, nums = block
                out.append(
                    '<div class="table-wrap" role="region" aria-label="' + h(caption) + '" tabindex="0">'
                    "<table><caption>" + h(caption) + "</caption>"
                )
                head = "".join(
                    '<th scope="col"' + (' class="num"' if i in nums else "") + ">" + h(name) + "</th>"
                    for i, name in enumerate(headers)
                )
                out += ["<thead><tr>" + head + "</tr></thead>", "<tbody>"]
                for row in rows:
                    cells = "".join(
                        "<td" + (' class="num"' if i in nums else "") + ">" + inline_html(cell) + "</td>"
                        for i, cell in enumerate(row)
                    )
                    out.append("<tr>" + cells + "</tr>")
                out.append("</tbody></table></div>")
        out.append("</section>")
        if index == 0:
            out += toc
    out += ["<footer>" + h(M.FOOTER_TEXT) + "</footer>", "</div>", "</body>", "</html>"]
    return "\n".join(out) + "\n"


def render_markdown(stage: str, sections: list) -> str:
    titles = M.SECTION_TITLES[stage]
    out = ["# " + M.PHASE_TITLES[stage], ""]
    for sid, blocks in sections:
        out += ["## " + titles[sid], ""]
        for block in blocks:
            kind = block[0]
            if kind == "verdict":
                out += ["Verdict: **" + md_escape(block[1]) + "**", ""]
            elif kind == "meta":
                out += [md_escape(block[1]), ""]
            elif kind == "p":
                out += [inline_md(block[1]), ""]
            elif kind == "h3":
                out += ["### " + md_escape(block[1]), ""]
            elif kind == "label":
                out += [md_escape(block[1]), ""]
            elif kind == "ul":
                out += ["- " + inline_md(item) for item in block[1]] + [""]
            elif kind == "ol":
                out += [str(n) + ". " + inline_md(item) for n, item in enumerate(block[1], 1)] + [""]
            elif kind == "box":
                out += [md_escape(block[2]) + " " + inline_md(block[3]), ""]
            elif kind == "table":
                _, caption, headers, rows, _nums = block
                out += ["Table: " + md_escape(caption), ""]
                out.append("| " + " | ".join(md_escape(name, True) for name in headers) + " |")
                out.append("| " + " | ".join("---" for _ in headers) + " |")
                for row in rows:
                    out.append("| " + " | ".join(inline_md(cell, True) for cell in row) + " |")
                out.append("")
    out += ["_" + md_escape(M.FOOTER_TEXT, lead=False) + "_", ""]
    return "\n".join(out)


# --------------------------------------------------------------------------
# Inputs and outputs
# --------------------------------------------------------------------------


def read_side_files(migration_dir: Path) -> dict:
    """Optional inputs. A file that is absent or not a JSON object is left out."""
    ctx = {}
    for key, name in SIDE_FILES.items():
        path = migration_dir / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            continue
        if isinstance(data, dict):
            ctx[key] = data
    return ctx


def render(stage: str, migration_dir: Path, skill_base: Path) -> tuple:
    """Both documents as strings. Raises RenderError before anything is written."""
    results = P.read_json_object(migration_dir / M.RESULTS_FILES[stage])
    if results.get("stage") != stage:
        raise RenderError("input invalid: " + M.RESULTS_FILES[stage] + " must have stage " + stage)
    css = build_css(skill_base)
    sections = SECTIONS.build_sections(stage, results, read_side_files(migration_dir))
    return render_html(stage, sections, css), render_markdown(stage, sections), results


def write_pair(migration_dir: Path, stage: str, html_text: str, md_text: str) -> tuple:
    names = M.REPORT_FILES[stage]
    targets = [(migration_dir / names[0], html_text), (migration_dir / names[1], md_text)]
    temporary = []
    try:
        for path, text in targets:
            temp = path.with_name(path.name + ".tmp")
            with open(temp, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(text)
            temporary.append((temp, path))
        for temp, path in temporary:
            os.replace(temp, path)
    except OSError as exc:
        for temp, _ in temporary:
            try:
                temp.unlink()
            except OSError:
                pass
        raise RenderError("cannot write the report files: " + type(exc).__name__) from None
    return targets[0][0], targets[1][0]


def summary_lines(stage: str, results: dict, html_path: Path, md_path: Path) -> list:
    verdict = results.get("verdict") if isinstance(results.get("verdict"), dict) else {}
    outcome = verdict.get("outcome") if isinstance(verdict.get("outcome"), str) else "unknown"
    label = SECTIONS.VERDICT_LABELS[stage].get(outcome, outcome)
    counts = M.count_statuses(stage, results)
    open_items = results.get("open_items") if isinstance(results.get("open_items"), list) else []
    return [
        "SUMMARY",
        "stage: " + stage,
        "verdict: " + label + " (" + outcome + ")",
        "evidence: " + ", ".join(str(counts[w]) + " " + w for w in M.STATUS_WORDS),
        "open items: " + str(len(open_items)),
        "html: " + str(html_path),
        "markdown: " + str(md_path),
    ]


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a Supabase migration stage report (HTML and Markdown).")
    parser.add_argument("--stage", required=True, choices=list(M.STAGES))
    parser.add_argument("--migration-dir", required=True, help="the migration directory that holds <stage>-results.json")
    parser.add_argument("--skill-base", default=None, help="the directory that holds SKILL.md (default: this skill)")
    args = parser.parse_args(argv)
    migration_dir = Path(args.migration_dir)
    skill_base = Path(args.skill_base) if args.skill_base else HERE.parent
    try:
        if not migration_dir.is_dir():
            raise RenderError("input missing: migration directory " + str(migration_dir) + " does not exist")
        html_text, md_text, results = render(args.stage, migration_dir, skill_base)
        html_path, md_path = write_pair(migration_dir, args.stage, html_text, md_text)
    except RenderError as exc:
        print(PROG + ": " + str(exc), file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - never show a traceback for a malformed input
        print(PROG + ": internal error (" + type(exc).__name__ + "): check the inputs", file=sys.stderr)
        return 1
    print("RENDERED " + str(html_path) + " " + str(md_path))
    print("\n".join(summary_lines(args.stage, results, html_path, md_path)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
