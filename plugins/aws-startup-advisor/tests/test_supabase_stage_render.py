"""Tests for the stage report renderer (scripts/render-stage-report.py).

The renderer writes <stage>-report.html and <stage>-report.md from <stage>-results.json.
The golden files in fixtures/supabase-stage-reports are produced by the renderer; these
tests compare fresh renders with them and check the properties the reports promise:
determinism, HTML and Markdown parity, working anchors, escaping, no custom properties,
no script or external URL, and money only under the cost header. Every test works on
copies; the checked-in fixtures are never written.
"""
from __future__ import annotations

import html.parser
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

PLUGIN_ROOT = Path(__file__).resolve().parent.parent
SKILL_DIR = PLUGIN_ROOT / "skills" / "supabase-to-aws"
SCRIPTS = SKILL_DIR / "scripts"
RENDERER = SCRIPTS / "render-stage-report.py"
FIXTURES = PLUGIN_ROOT / "fixtures" / "supabase-stage-reports"
STAGES = ("mobilize", "migrate", "modernize")
FIXTURE_DIRS = ("complete-run", "rehearsal-rolled-back", "fast-path-offline")


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


renderer = _load("stage_render_under_test", RENDERER)
model = renderer.M


def _cases():
    return [(d, s) for d in FIXTURE_DIRS for s in STAGES if (FIXTURES / d / f"{s}-results.json").is_file()]


CASES = _cases()


def _copy_inputs(src: Path, dst: Path) -> Path:
    """Everything except the checked-in report files."""
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.is_file() and "-report." not in item.name:
            shutil.copy2(item, dst / item.name)
    return dst


def _cli(stage: str, directory: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(RENDERER), "--stage", stage, "--migration-dir", str(directory)],
        capture_output=True, text=True,
    )


def _render(stage: str, directory: Path):
    html_text, md_text, _results = renderer.render(stage, directory, SKILL_DIR)
    return html_text, md_text


def _results(directory: Path, stage: str) -> dict:
    return json.loads((directory / f"{stage}-results.json").read_text(encoding="utf-8"))


def _edit(directory: Path, stage: str, fn) -> None:
    path = directory / f"{stage}-results.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    fn(data)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


# --------------------------------------------------------------------------- HTML helpers


class _Page(html.parser.HTMLParser):
    """Collects headings, ids, anchors, tables and the visible body text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tags = Counter()
        self.ids: list[str] = []
        self.hrefs: list[str] = []
        self.headings: list[tuple[str, str]] = []
        self.tables: list[list[list[str]]] = []
        self.captions: list[str] = []
        self.text: list[str] = []
        self.badges: list[str] = []
        self._skip = 0
        self._head_tag = ""
        self._buf: list[str] = []
        self._row: list[str] | None = None
        self._cell: list[str] | None = None
        self._caption: list[str] | None = None
        self._order: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        self.tags[tag] += 1
        self._order.append(tag)
        if "id" in a:
            self.ids.append(a["id"])
        if tag == "a" and "href" in a:
            self.hrefs.append(a["href"])
        if tag in ("style", "script", "title"):
            self._skip += 1
        if tag in ("h1", "h2", "h3"):
            self._head_tag, self._buf = tag, []
        if tag == "table":
            self.tables.append([])
        if tag == "caption":
            self._caption = []
        if tag == "tr":
            self._row = []
            self.tables[-1].append(self._row)
        if tag in ("td", "th"):
            self._cell = []
        if tag == "span" and "class" in a and "badge-status-" in a["class"]:
            self.badges.append(a["class"].split("badge-status-")[1])

    def handle_endtag(self, tag):
        if tag in ("style", "script", "title"):
            self._skip -= 1
        if tag in ("h1", "h2", "h3"):
            self.headings.append((tag, "".join(self._buf).strip()))
            self._head_tag = ""
        if tag == "caption" and self._caption is not None:
            self.captions.append("".join(self._caption).strip())
            self._caption = None
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append("".join(self._cell).strip())
            self._cell = None

    def handle_data(self, data):
        if self._skip:
            return
        self.text.append(data)
        if self._head_tag:
            self._buf.append(data)
        if self._caption is not None:
            self._caption.append(data)
        if self._cell is not None:
            self._cell.append(data)


def _page(html_text: str) -> _Page:
    page = _Page()
    page.feed(html_text)
    return page


def _md_unescape(text: str) -> str:
    return re.sub(r"\\(.)", r"\1", text)


def _md_tables(md_text: str):
    tables, current = [], None
    for line in md_text.splitlines():
        if line.startswith("|"):
            cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
            if all(re.fullmatch(r"-+", c) for c in cells):
                continue
            if current is None:
                current = []
                tables.append(current)
            current.append([_md_unescape(c).replace("`", "") for c in cells])
        else:
            current = None
    return tables


NUMBER = re.compile(r"\d+(?:\.\d+)?")


def _numbers(text: str) -> Counter:
    return Counter(NUMBER.findall(text))


# --------------------------------------------------------------------------- goldens


@pytest.mark.parametrize("directory,stage", CASES)
def test_golden_bytes_equal_a_fresh_render(tmp_path, directory, stage):
    work = _copy_inputs(FIXTURES / directory, tmp_path / "run")
    html_text, md_text = _render(stage, work)
    assert (FIXTURES / directory / f"{stage}-report.html").read_bytes() == html_text.encode("utf-8")
    assert (FIXTURES / directory / f"{stage}-report.md").read_bytes() == md_text.encode("utf-8")


def test_fixture_layout_has_three_runs_and_the_expected_stages():
    assert sorted(p.name for p in FIXTURES.iterdir() if p.is_dir()) == sorted(FIXTURE_DIRS)
    got = {d: [s for s in STAGES if (FIXTURES / d / f"{s}-results.json").is_file()] for d in FIXTURE_DIRS}
    assert got["complete-run"] == list(STAGES)
    assert got["rehearsal-rolled-back"] == ["mobilize", "migrate"]
    assert got["fast-path-offline"] == ["mobilize", "migrate"]
    for d in FIXTURE_DIRS:
        for name in (".phase-status.json", "preferences.json", "source-inventory.json", "cost-estimate.json"):
            assert (FIXTURES / d / name).is_file(), f"{d}/{name}"
        assert json.loads((FIXTURES / d / "source-inventory.json").read_text())["objects"]["tables"] == 7


@pytest.mark.parametrize("directory,stage", CASES)
def test_render_twice_gives_identical_bytes(tmp_path, directory, stage):
    work = _copy_inputs(FIXTURES / directory, tmp_path / "run")
    outputs = []
    for _ in range(2):
        proc = _cli(stage, work)
        assert proc.returncode == 0, proc.stderr
        outputs.append(tuple((work / f"{stage}-report.{ext}").read_bytes() for ext in ("html", "md")))
    assert outputs[0] == outputs[1]
    assert outputs[0] == (
        (FIXTURES / directory / f"{stage}-report.html").read_bytes(),
        (FIXTURES / directory / f"{stage}-report.md").read_bytes(),
    )
    assert not list(work.glob("*.tmp"))


def test_complete_run_renders_each_stage_twice_the_same(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    for stage in STAGES:
        assert _render(stage, work) == _render(stage, work)


# --------------------------------------------------------------------------- structure and parity


@pytest.mark.parametrize("directory,stage", CASES)
def test_sections_toc_anchors_and_title(directory, stage):
    text = (FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8")
    page = _page(text)
    ids = list(model.SECTION_IDS[stage])
    assert [i for i in page.ids if i != "toc"] == ids
    assert len(set(page.ids)) == len(page.ids)
    assert page.hrefs == ["#" + i for i in ids]
    assert all(h[1:] in page.ids for h in page.hrefs)
    h1 = [t for tag, t in page.headings if tag == "h1"]
    assert h1 == [model.PHASE_TITLES[stage]]
    assert [t for tag, t in page.headings if tag == "h2"] == [model.SECTION_TITLES[stage][i] for i in ids]
    # the contents nav follows the first section
    assert text.index('id="toc"') > text.index('<section id="summary">')
    assert text.index('id="toc"') < text.index('<section id="' + ids[1] + '">')
    assert text.count("<footer>") == 1 and model.FOOTER_TEXT in text
    assert page.tags["table"] == len(page.captions)
    assert re.search(r'<th scope="col"', text)


@pytest.mark.parametrize("directory,stage", CASES)
def test_markdown_twin_shares_headings_tables_and_numbers(directory, stage):
    base = FIXTURES / directory
    page = _page((base / f"{stage}-report.html").read_text(encoding="utf-8"))
    md = (base / f"{stage}-report.md").read_text(encoding="utf-8")
    md_headings = [(f"h{len(m.group(1))}", _md_unescape(m.group(2))) for m in re.finditer(r"^(#{1,3}) (.+)$", md, re.M)]
    assert md_headings == page.headings
    html_tables = [[[re.sub(r"\s+", " ", c) for c in row] for row in table] for table in page.tables]
    md_tables = _md_tables(md)
    assert len(md_tables) == len(html_tables)
    for h_table, m_table in zip(html_tables, md_tables):
        assert h_table == [[re.sub(r"\s+", " ", c) for c in row] for row in m_table]
    md_captions = [_md_unescape(m.group(1)) for m in re.finditer(r"^Table: (.+)$", md, re.M)]
    assert md_captions == page.captions
    body = " ".join(page.text)
    assert _numbers(body) == _numbers(_md_unescape(md))


@pytest.mark.parametrize("directory,stage", CASES)
def test_html_has_no_custom_properties_script_or_external_urls(directory, stage):
    text = (FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8")
    assert "var(" not in text and ":root" not in text
    assert not re.search(r"(?<![\w-])--[A-Za-z0-9_-]+\s*:", text)
    assert "<script" not in text.lower() and "<link" not in text.lower() and "<img" not in text.lower()
    assert "http://" not in text and "https://" not in text and "javascript:" not in text.lower()
    md = (FIXTURES / directory / f"{stage}-report.md").read_text(encoding="utf-8")
    assert "http://" not in md and "https://" not in md and "<" not in re.sub(r"`[^`]*`", "", md)


@pytest.mark.parametrize("directory,stage", CASES)
def test_badges_use_only_the_four_status_words(directory, stage):
    page = _page((FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8"))
    allowed = {w.replace(" ", "-") for w in model.STATUS_WORDS}
    assert page.badges and set(page.badges) <= allowed


def test_stage_css_has_literal_hex_colours_only():
    css = renderer.build_css(SKILL_DIR)
    assert "var(" not in css and ":root" not in css
    assert "--" not in re.sub(r"/\*.*?\*/", "", css, flags=re.S).replace("-->", "")
    for word in model.STATUS_WORDS:
        assert ".badge-status-" + word.replace(" ", "-") in css
    assert css.count("<style") == 1 and css.count("</style>") == 1


def test_stage_css_passes_the_plan_validator_css_and_contrast_checks():
    spec = importlib.util.spec_from_file_location("plan_validator_for_stage_css", SCRIPTS / "validate-supabase-migration-plan.py")
    v = importlib.util.module_from_spec(spec)
    sys.modules["plan_validator_for_stage_css"] = v
    spec.loader.exec_module(v)
    inner = re.sub(r"^<style[^>]*>|</style>$", "", renderer.build_css(SKILL_DIR).strip())
    assert v._css_issues(inner) == []
    assert v._contrast_issues(inner) == []


# --------------------------------------------------------------------------- content rules


@pytest.mark.parametrize("directory,stage", CASES)
def test_dollar_figures_only_under_the_cost_header(directory, stage):
    md = (FIXTURES / directory / f"{stage}-report.md").read_text(encoding="utf-8")
    for line in md.splitlines():
        if "$" in line:
            assert line.startswith("|"), f"dollar figure outside a table: {line!r}"
    for table in _md_tables(md):
        header = table[0]
        for row in table[1:]:
            for column, cell in enumerate(row):
                if re.search(r"\$\d", cell):
                    assert header[column] == "Estimated monthly cost (USD)", (header, cell)
    for section in md.split("\n## ")[1:]:
        if re.search(r"\$\d", section):
            assert "estimated monthly" in section.lower()


def test_not_checked_row_replaces_an_empty_list(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "mobilize", lambda d: d.update(connectivity_checks=[], resources=[]))
    html_text, md_text = _render("mobilize", work)
    assert "badge-status-not-checked" in html_text
    assert "No result recorded." in html_text and "No result recorded." in md_text
    for table in _md_tables(md_text):
        assert all(cell.strip() for row in table for cell in row)
    assert "$" not in md_text


def test_every_table_cell_is_non_empty_in_all_goldens():
    for directory, stage in CASES:
        md = (FIXTURES / directory / f"{stage}-report.md").read_text(encoding="utf-8")
        for table in _md_tables(md):
            for row in table:
                assert all(cell.strip() for cell in row), (directory, stage, row)


def test_dms_section_is_data_driven_for_the_offline_path():
    md = (FIXTURES / "fast-path-offline" / "migrate-report.md").read_text(encoding="utf-8")
    assert "Not applicable: the migration path is offline" in md
    mobilize = (FIXTURES / "fast-path-offline" / "mobilize-report.md").read_text(encoding="utf-8")
    assert "Not applicable: the migration path is offline" in mobilize
    full = (FIXTURES / "complete-run" / "mobilize-report.md").read_text(encoding="utf-8")
    assert "DMS schema method" in full and "DMS reason: Fk bypass" in full


def test_match_column_is_computed_not_stored(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    assert "match" not in " ".join(k for t in _results(work, "migrate")["tables"] for k in t)
    _edit(work, "migrate", lambda d: d["tables"][2].update(target_md5="f" * 32))
    _, md_text = _render("migrate", work)
    assert "| no match |" in md_text
    assert "Tables matching | 6 of 7" in md_text
    _edit(work, "migrate", lambda d: d["tables"][2].update(target_count=11))
    _, md_text = _render("migrate", work)
    assert "Tables matching | 6 of 7" in md_text


def test_decoded_failure_table_appears_only_for_rows_with_decoded(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    html_text, _ = _render("migrate", work)
    assert html_text.count("<caption>Decoded validation differences</caption>") == 1
    _edit(work, "migrate", lambda d: d["tables"][3].update(decoded=None))
    html_text, md_text = _render("migrate", work)
    assert "Decoded validation differences" not in html_text
    assert "Not decoded" in md_text


def test_modernize_prints_not_measured_when_observed_cost_is_null():
    md = (FIXTURES / "complete-run" / "modernize-report.md").read_text(encoding="utf-8")
    assert "| Observed | not measured |" in md
    assert "$97" in md


def test_modernize_difference_is_computed_when_observed_cost_exists(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "modernize", lambda d: d["cost"].update(observed_monthly_usd=110, status="measured", observed_source="Cost Explorer", observed_period="2026-06"))
    _, md_text = _render("modernize", work)
    assert "| Observed | $110 | Cost Explorer 2026-06 |" in md_text
    assert "$13 above the plan estimate" in md_text


def test_rolled_back_run_shows_a_warning_box_and_pending_steps():
    text = (FIXTURES / "rehearsal-rolled-back" / "migrate-report.html").read_text(encoding="utf-8")
    assert 'class="verdict verdict-warning"' in text
    assert "Rolled back" in text
    assert "Cutover steps verified: 2 of 4." in text


def test_complete_run_uses_the_positive_box():
    text = (FIXTURES / "complete-run" / "migrate-report.html").read_text(encoding="utf-8")
    assert '<div class="verdict">' in text and 'class="verdict verdict-warning"' not in text


# --------------------------------------------------------------------------- escaping


HOSTILE = "<script>alert(1)</script> a|b `tick` *star* [x](http://e.example)"


@pytest.mark.parametrize("stage", ("mobilize", "migrate", "modernize"))
def test_values_are_escaped_in_both_outputs(tmp_path, stage):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")

    def hostile(d):
        d["project"] = HOSTILE
        d["open_items"] = [HOSTILE]
        d["verdict"]["reason"] = HOSTILE
        d["incidents"] = [{"at": "2026-05-12T10:45:00Z", "what": HOSTILE, "recovery": HOSTILE, "status": "verified"}]
        if stage == "mobilize":
            d["resources"][0].update(name=HOSTILE, arn=HOSTILE, purpose=HOSTILE, delete_command=HOSTILE)
            d["decisions"]["extensions"][0]["note"] = HOSTILE
        if stage == "migrate":
            d["tables"][0].update(name=HOSTILE, source="count " + HOSTILE)
            d["counts_method"] = HOSTILE
        if stage == "modernize":
            d["checklist"][0].update(label=HOSTILE, changed=HOSTILE)
            d["decommission"][0].update(resource=HOSTILE, delete_command=HOSTILE)

    _edit(work, stage, hostile)
    html_text, md_text = _render(stage, work)
    assert "<script>" not in html_text and "alert(1)</script>" not in html_text
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert not re.search(r"(?<!\\)<", md_text), "an unescaped '<' reached the Markdown"
    assert "\\<script>" in md_text
    assert "a\\|b" in md_text
    assert "\\`tick\\`" in md_text
    assert "\\*star\\*" in md_text
    assert "\\[x\\]" in md_text
    assert "[x](" not in md_text
    page = _page(html_text)
    assert page.tags["script"] == 0 and page.tags["a"] == len(model.SECTION_IDS[stage])
    assert "<table" in html_text


# --------------------------------------------------------------------------- failures write nothing


def test_missing_results_exits_one_and_writes_nothing(tmp_path):
    proc = _cli("mobilize", tmp_path)
    assert proc.returncode == 1
    assert len([l for l in proc.stderr.splitlines() if l.strip()]) == 1
    assert "mobilize-results.json" in proc.stderr and "Traceback" not in proc.stderr
    assert proc.stdout == ""
    assert list(tmp_path.iterdir()) == []


def test_missing_migration_dir_exits_one(tmp_path):
    proc = _cli("migrate", tmp_path / "absent")
    assert proc.returncode == 1 and "does not exist" in proc.stderr
    assert not (tmp_path / "absent").exists()


@pytest.mark.parametrize("content", ["{not json", "[]", "null", ""])
def test_invalid_results_exit_one_and_write_nothing(tmp_path, content):
    (tmp_path / "migrate-results.json").write_text(content, encoding="utf-8")
    proc = _cli("migrate", tmp_path)
    assert proc.returncode == 1 and "Traceback" not in proc.stderr
    assert sorted(p.name for p in tmp_path.iterdir()) == ["migrate-results.json"]


def test_results_for_another_stage_are_rejected(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    shutil.copy2(work / "migrate-results.json", work / "modernize-results.json")
    for ext in ("html", "md"):
        assert not (work / f"modernize-report.{ext}").exists()
    proc = _cli("modernize", work)
    assert proc.returncode == 1 and "must have stage modernize" in proc.stderr
    assert not (work / "modernize-report.html").exists() and not (work / "modernize-report.md").exists()


def test_malformed_shapes_never_show_a_traceback(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    (work / "migrate-results.json").write_text(json.dumps({"stage": "migrate", "tables": "x", "cutover": [], "verdict": 3}), encoding="utf-8")
    proc = _cli("migrate", work)
    assert "Traceback" not in proc.stderr
    assert proc.returncode in (0, 1)


def test_unreadable_side_files_are_ignored(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    (work / "source-inventory.json").write_text("{broken", encoding="utf-8")
    html_text, md_text = _render("migrate", work)
    assert "Tables in the source inventory" not in md_text


def test_cli_prints_rendered_line_and_summary(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    proc = _cli("migrate", work)
    lines = proc.stdout.splitlines()
    assert lines[0].startswith("RENDERED ") and lines[0].endswith("migrate-report.md")
    assert lines[1] == "SUMMARY"
    assert "verdict: Cutover complete (complete)" in lines
    assert "evidence: 20 verified, 0 not verified live, 2 not checked, 0 failed" in lines
    assert "open items: 1" in lines


def test_invalid_stage_is_refused(tmp_path):
    proc = subprocess.run(
        [sys.executable, str(RENDERER), "--stage", "assess", "--migration-dir", str(tmp_path)], capture_output=True, text=True
    )
    assert proc.returncode != 0 and list(tmp_path.iterdir()) == []


# --------------------------------------------------------------------------- repository checks


def test_new_scripts_stay_under_the_size_limit_and_are_stdlib_only():
    for name in ("render-stage-report.py", "stage-report-sections.py", "stage-report-model.py"):
        text = (SCRIPTS / name).read_text(encoding="utf-8")
        assert len(text.splitlines()) < 800, name
        assert "from __future__ import annotations" in text
        stdlib = getattr(sys, "stdlib_module_names", None)
        if stdlib is None:
            continue
        for module in re.findall(r"^\s*(?:import|from)\s+([A-Za-z_]\w*)", text, re.M):
            assert module in stdlib, (name, module)


def test_plan_files_are_untouched_by_the_stage_renderer():
    out = subprocess.run(
        ["git", "-C", str(PLUGIN_ROOT), "status", "--porcelain", "--", "skills/supabase-to-aws/scripts/render-supabase-migration-plan.py",
         "skills/supabase-to-aws/scripts/validate-supabase-migration-plan.py", "skills/supabase-to-aws/references/shared/report-template.md",
         "fixtures/supabase-plan-gate"],
        capture_output=True, text=True,
    )
    assert out.stdout.strip() == ""


def test_artifact_validation_of_the_fixtures_still_passes():
    proc = subprocess.run(
        [sys.executable, str(PLUGIN_ROOT / "scripts" / "validate-artifacts.py"), "--fixtures"], capture_output=True, text=True, cwd=PLUGIN_ROOT
    )
    assert proc.returncode == 0, proc.stdout[-2000:]


def test_an_exploratory_failed_check_is_labelled_and_explained_in_the_summary():
    md = (FIXTURES / "fast-path-offline" / "mobilize-report.md").read_text(encoding="utf-8")
    assert "IPv6 (exploratory)" in md
    assert "exploratory" in md.split("## Decisions")[0], "the summary must explain the failed exploratory check"
    data = _results(FIXTURES / "fast-path-offline", "mobilize")
    assert any(c.get("required") is False and c.get("status") == "failed" for c in data["connectivity_checks"])


def test_an_unfinished_modernize_run_gets_its_own_verdict_and_next_step(tmp_path):
    run = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(run, "modernize", lambda d: d.update(verdict={"outcome": "not_complete", "reason": "Items remain"}))
    _html, md = _render("modernize", run)
    assert "Verdict: **Not complete**" in md
    assert "Next step: Finish the open checklist and decommission items." in md
    assert "Resolve the failed items" not in md


# --------------------------------------------------------------------------- reader usability (live-run findings)


def test_cents_are_kept_in_stage_report_figures(tmp_path):
    """A plan estimate of 10.94 dollars is not shown as $11, and a small difference is not rounded away."""
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "mobilize", lambda d: d["resources"][0].update(monthly_cost_usd=10.94))
    _, md_text = _render("mobilize", work)
    assert "| $10.94 |" in md_text
    assert "$43" not in md_text.replace("$43.20", "")
    _edit(work, "modernize", lambda d: d["cost"].update(observed_monthly_usd=97.46, status="measured", observed_source="Cost Explorer", observed_period="2026-06"))
    _, md_text = _render("modernize", work)
    assert "| Observed | $97.46 | Cost Explorer 2026-06 |" in md_text
    assert "$0.46 above the plan estimate" in md_text


def test_missing_values_read_as_plain_not_recorded(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "migrate", lambda d: d["timeline"].update(started_at=None))
    _, md_text = _render("migrate", work)
    assert "| Started at | Not recorded |" in md_text
    assert "not checked Not recorded" not in md_text


def test_a_table_compared_by_count_only_is_not_reported_as_a_mismatch(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")

    def count_only(d):
        d["tables"][2].pop("source_md5")
        d["tables"][2].pop("target_md5")

    _edit(work, "migrate", count_only)
    _, md_text = _render("migrate", work)
    assert "counts match, md5 not recorded" in md_text
    assert "| no match |" not in md_text
    assert "Tables matching | 6 of 7" in md_text
    assert "Tables compared by count only | 1" in md_text


def test_shortened_md5_values_are_explained(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "migrate", lambda d: d["tables"][0].update(source_md5="d5434c80", target_md5="d5434c80"))
    _, md_text = _render("migrate", work)
    assert "prefixes of the full hash (shortest: 8 characters)" in md_text
    assert "| match |" in md_text
    plain_md = (FIXTURES / "complete-run" / "migrate-report.md").read_text(encoding="utf-8")
    assert "prefixes of the full hash" not in plain_md


def test_an_unrecorded_dms_validation_state_is_not_shown_as_validated(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "migrate", lambda d: d["tables"][0].update(dms_validation="not recorded"))
    _, md_text = _render("migrate", work)
    dms_section = md_text.split("## DMS validation")[1].split("## ")[0]
    assert "| app_table_1 | Not recorded | Not recorded |" in dms_section
    assert "not recorded" in model.RULE_ENUMS["migrate"]["dms_validation"]


def test_the_delete_table_lists_only_resources_that_can_be_deleted_with_a_command(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")

    def strip(d):
        for row in d["resources"]:
            row.pop("arn", None)
            row.pop("delete_command", None)
        d["resources"][3].update(arn="arn:aws:dms:us-east-1:111122223333:endpoint:EXAMPLE", delete_command="aws dms delete-endpoint --endpoint-arn arn:aws:dms:us-east-1:111122223333:endpoint:EXAMPLE")
        d["resources"][1].update(state="deleted", arn="arn:aws:ec2:us-east-1:111122223333:security-group/sg-example")

    _edit(work, "mobilize", strip)
    _, md_text = _render("mobilize", work)
    delete_part = md_text.split("Table: How to delete each resource")[1].split("## ")[0]
    assert "example-source-endpoint" in delete_part
    assert "Not recorded" not in delete_part
    assert "example-target-sg" not in delete_part
    assert "2 resources have no delete command recorded." in md_text

    def none(d):
        for row in d["resources"]:
            row.pop("arn", None)
            row.pop("delete_command", None)

    _edit(work, "mobilize", none)
    _, md_text = _render("mobilize", work)
    assert "Table: How to delete each resource" not in md_text
    assert "No delete commands were recorded for the 4 resources." in md_text


def test_the_cost_total_says_how_many_resources_it_covers(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _, md_text = _render("mobilize", work)
    assert "Table: Total of the resources with a recorded cost" in md_text
    assert "Resources with a recorded cost (3 of 4)" in md_text


@pytest.mark.parametrize("directory,expected", [
    ("complete-run", "$55.70"), ("rehearsal-rolled-back", "$55.70"), ("fast-path-offline", "$43.20"),
])
def test_the_cost_total_shows_the_sum_not_unknown(directory, expected):
    md_text = (FIXTURES / directory / "mobilize-report.md").read_text(encoding="utf-8")
    total_row = [line for line in md_text.splitlines() if line.startswith("| Resources with a recorded cost (")]
    assert len(total_row) == 1
    assert total_row[0].endswith("| " + expected + " |"), total_row[0]
    assert "Unknown" not in md_text


def test_the_money_formatter_accepts_the_decimal_sum_it_is_given():
    sections = renderer.SECTIONS
    assert sections.usd(10.94) == "$10.94"
    assert sections.usd(sections.round_half_up(10.94, 2)) == "$10.94"
    assert sections.usd(sections.round_half_up(43.2, 2)) == "$43.20"
    assert sections.usd(sections.round_half_up(0, 2)) == "$0"
    assert sections.usd(None) == "Unknown"


def test_the_modernize_delete_table_lists_only_items_with_a_command(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")

    def no_command(d):
        d["decommission"][0].pop("delete_command")
        d["decommission"][1]["delete_command"] = ""

    _edit(work, "modernize", no_command)
    _, md_text = _render("modernize", work)
    delete_part = md_text.split("Table: Delete commands (run only after you confirm)")[1].split("## ")[0]
    assert "Supabase source database" in delete_part
    assert "example-dms-task" not in delete_part
    assert "example-dms-instance" not in delete_part
    assert "Not recorded" not in delete_part
    assert "2 items have no delete command recorded." in md_text

    def none(d):
        for item in d["decommission"]:
            item.pop("delete_command", None)

    _edit(work, "modernize", none)
    _, md_text = _render("modernize", work)
    assert "Table: Delete commands" not in md_text
    assert "No delete commands were recorded for the 3 items." in md_text


def test_the_modernize_detail_column_appears_only_when_an_item_is_deferred(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _, md_text = _render("modernize", work)
    assert "| Resource | Kind | State | Detail | Evidence |" in md_text
    assert "Reason deferred: Kept until the stabilization window ends" in md_text

    def nothing_deferred(d):
        d["decommission"][2].update(state="done", deferred_reason="")
        d["verdict"] = {"outcome": "complete", "reason": "All decommission items done"}

    _edit(work, "modernize", nothing_deferred)
    _, md_text = _render("modernize", work)
    assert "| Resource | Kind | State | Evidence |" in md_text
    assert "| Detail |" not in md_text.split("Table: Decommission list")[1].split("Table: Delete commands")[0]


def test_the_summary_explains_what_a_recorded_time_means():
    md = (FIXTURES / "complete-run" / "mobilize-report.md").read_text(encoding="utf-8")
    assert "| Recorded times | When each result was written to the results file |" in md


# --------------------------------------------------------------------------- facts the first live run needed (optional keys)


def test_migrate_path_names_the_target_database_and_a_rehearsal(tmp_path):
    work = _copy_inputs(FIXTURES / "fast-path-offline", tmp_path / "run")

    def rehearsal(d):
        d["path"].update(target_database="app_db", rehearsal={
            "method": "online-dms", "database": "app_db_test",
            "note": "A DMS full-load-and-cdc task ran on a test database next to the one-time copy"})

    _edit(work, "migrate", rehearsal)
    _, md_text = _render("migrate", work)
    assert "| Target database | app_db |" in md_text
    assert "| Rehearsal | Online (DMS) on app_db_test: A DMS full-load-and-cdc task ran on a test database next to the one-time copy |" in md_text


def test_cutover_counts_production_and_rehearsal_steps_apart(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")

    def scoped(d):
        steps = d["cutover"]["steps"]
        for step in steps[:2]:
            step["scope"] = "rehearsal"
        steps[2].update(state="pending", status="not checked", reason="Not rehearsed")
        steps[3].update(state="pending", status="not checked", reason="Not rehearsed")
        d["verdict"] = {"outcome": "not_complete", "reason": "Only the rehearsal ran"}

    _edit(work, "migrate", scoped)
    _, md_text = _render("migrate", work)
    assert "Production cutover steps verified: 0 of 2. Rehearsal steps verified: 2 of 2." in md_text
    cutover = md_text.split("## Cutover")[1].split("## ")[0]
    assert "| No. | Step | Scope | State | Evidence |" in cutover
    assert "| Rehearsal |" in cutover and "| Production |" in cutover


def test_the_preview_deployment_is_an_evidence_row(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")

    def preview(d):
        d["application"]["preview"].update(
            status="verified", source="CloudTrail AssumeRoleWithWebIdentity events for the preview role",
            detail="3 events with the preview environment subject; createItem ran through the preview")

    _edit(work, "migrate", preview)
    _, md_text = _render("migrate", work)
    assert "| Preview deployment | verified · Source: `CloudTrail AssumeRoleWithWebIdentity events for the preview role`" in md_text
    assert "3 events with the preview environment subject" in md_text
    plain = (FIXTURES / "complete-run" / "migrate-report.md").read_text(encoding="utf-8")
    assert "| Preview deployment |" not in plain.split("## Cutover")[0].split("Table: Application checks")[1]
    counts = model.count_statuses("migrate", _results(work, "migrate"))
    base = model.count_statuses("migrate", _results(FIXTURES / "complete-run", "migrate"))
    assert counts["verified"] == base["verified"] + 1


def test_a_decoded_difference_shows_the_failed_rows_and_columns(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    _edit(work, "migrate", lambda d: d["tables"][3]["decoded"].update(failed_rows=9, columns=["flag"]))
    _, md_text = _render("migrate", work)
    decoded = md_text.split("Table: Decoded validation differences")[1].split("## ")[0]
    assert "| Table | Control query | Source lookup | Target lookup | Conclusion | Failed rows | Columns | Note |" in decoded
    assert "| Representation difference | 9 | flag |" in decoded


def test_mobilize_target_shows_the_optional_cluster_settings(tmp_path):
    work = _copy_inputs(FIXTURES / "fast-path-offline", tmp_path / "run")

    def extras(d):
        d["decisions"]["target"].update(
            data_api=True, encrypted=True, backup_retention_days=7, admin_credentials_managed=True,
            subnet_group="example-private-subnets", vpc_id="vpc-example", network_type="DUAL", parameter_group="example-params")

    _edit(work, "mobilize", extras)
    _, md_text = _render("mobilize", work)
    for row in ("| Data API | yes |", "| Encrypted | yes |", "| Backup retention (days) | 7 |", "| Admin credentials | Managed in Secrets Manager |",
                "| Subnet group | example-private-subnets |", "| VPC | vpc-example |", "| Network type | DUAL |", "| Parameter group | example-params |"):
        assert row in md_text, row
    plain = (FIXTURES / "fast-path-offline" / "mobilize-report.md").read_text(encoding="utf-8")
    assert "| Data API |" not in plain


def test_mobilize_extension_check_is_an_evidence_row(tmp_path):
    work = _copy_inputs(FIXTURES / "fast-path-offline", tmp_path / "run")
    _edit(work, "mobilize", lambda d: d["decisions"].update(extension_check={
        "rows_checked": 97, "installed": ["plpgsql"], "status": "verified", "source": "pg_available_extensions query on the cluster"}))
    _, md_text = _render("mobilize", work)
    assert "Table: Extension check" in md_text
    assert "| Extensions listed by the cluster | 97 |" in md_text
    assert "| Installed on the cluster | plpgsql |" in md_text
    counts = model.count_statuses("mobilize", _results(work, "mobilize"))
    base = model.count_statuses("mobilize", _results(FIXTURES / "fast-path-offline", "mobilize"))
    assert counts["verified"] == base["verified"] + 1


def test_the_complete_run_golden_shows_the_optional_live_run_keys():
    md = (FIXTURES / "complete-run" / "mobilize-report.md").read_text(encoding="utf-8")
    assert "| Data API | yes |" in md and "| Network type | DUAL |" in md and "Table: Extension check" in md
    migrate = (FIXTURES / "complete-run" / "migrate-report.md").read_text(encoding="utf-8")
    assert "| Failed rows | Columns |" in migrate
    offline = (FIXTURES / "fast-path-offline" / "migrate-report.md").read_text(encoding="utf-8")
    assert "| Target database | app_db |" in offline and "Rehearsal steps verified: 2 of 2." in offline


# --------------------------------------------------------------------------- table layout


def _rule_body(css: str, selector: str) -> str:
    """The declarations of the first rule whose selector list contains `selector`."""
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", css):
        if selector in [s.strip() for s in match.group(1).split(",")]:
            return match.group(2)
    return ""


def test_code_in_table_cells_never_breaks_inside_the_value():
    css = renderer.build_css(SKILL_DIR)
    body = _rule_body(css, "td code.value")
    assert re.search(r"white-space:\s*nowrap", body), "a hash or other code value must stay on one line"
    assert "anywhere" not in body and "break-word" not in body
    assert _rule_body(css, "th code.value") == body


def test_a_command_with_spaces_inside_a_cell_still_wraps():
    # Only a code value without spaces (a hash, an id, a name) is kept on one line. A command or a sentence in
    # code must wrap at its spaces, otherwise it widens the table and squeezes the other columns.
    css = renderer.build_css(SKILL_DIR)
    assert _rule_body(css, "td code") == "" and _rule_body(css, "td > code:only-child") == ""
    assert "overflow-wrap: anywhere" in _rule_body(css, "code")
    for directory, stage in CASES:
        text = (FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8")
        for attrs, inner in re.findall(r"<code([^>]*)>(.*?)</code>", text):
            assert (attrs == ' class="value"') == (" " not in inner), (directory, stage, attrs, inner)


def test_dates_and_times_in_html_never_break_inside_the_value():
    css = renderer.build_css(SKILL_DIR)
    assert re.search(r"white-space:\s*nowrap", _rule_body(css, ".nowrap"))
    for directory, stage in CASES:
        text = (FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8")
        body = re.sub(r"<style.*?</style>", "", text, flags=re.S)
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", body):
            stripped = re.sub(r'<span class="nowrap">.*?</span>|<code[^>]*>.*?</code>', "", cell)
            assert not re.search(r"\d{4}-\d{2}-\d{2}", stripped), (directory, stage, cell)


def test_identifiers_in_html_cells_never_break_at_a_hyphen():
    # A resource type, a resource id or a path such as `aurora-cluster` or `sg-0123456789abcdef0` in plain text
    # broke after the hyphen in a narrow column. Short hyphenated or dotted tokens are kept whole in HTML.
    token = re.compile(r"[A-Za-z0-9_]+(?:[-.:/][A-Za-z0-9_]+)+")
    seen = 0
    for directory, stage in CASES:
        text = (FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8")
        body = re.sub(r"<style.*?</style>", "", text, flags=re.S)
        for cell in re.findall(r"<td[^>]*>(.*?)</td>", body):
            stripped = re.sub(r'<span class="nowrap">.*?</span>|<code[^>]*>.*?</code>', " ", cell)
            plain = html.unescape(re.sub(r"<[^>]+>", " ", stripped))
            for found in token.finditer(plain):
                assert len(found.group(0)) > 25, (directory, stage, found.group(0))
            seen += len(re.findall(r'<span class="nowrap">', cell))
    assert seen > 0
    out = renderer.text_html("Type aurora-cluster, id sg-0123456789abcdef0 and example-aurora-cluster-logrep.")
    assert out.count('<span class="nowrap">') == 2  # a longer name may wrap, or it would widen the table past the page
    assert renderer.text_html("x" * 13 + "-" + "y" * 13).count("nowrap") == 0
    assert renderer.text_html("2026-10-22T17:52:19Z").count("nowrap") == 1
    assert renderer.text_html("rule sgr-0123456789abcdef0 and subnet-0123456789abcdef0").count("nowrap") == 2
    md = (FIXTURES / "complete-run" / "migrate-report.md").read_text(encoding="utf-8")
    assert "nowrap" not in md and "<span" not in md


def test_wide_tables_scroll_inside_a_wrapper_instead_of_overflowing():
    css = renderer.build_css(SKILL_DIR)
    assert re.search(r"overflow-x:\s*auto", _rule_body(css, ".table-wrap"))
    assert re.search(r"max-width:\s*100%", _rule_body(css, ".table-wrap"))
    assert "var(" not in css and ":root" not in css


def test_wide_tables_get_room_at_1200_pixels():
    # Found in the browser check: the seven-column Resources table was wider than the page at 1200 px, so its last
    # column was cut off. The stage report page is wider and its cells are tighter than the plan report's.
    css = renderer.build_css(SKILL_DIR)
    last = css[css.index(".badge-status-verified"):]  # the stage addendum comes after the plan report CSS
    width = re.search(r"max-width:\s*(\d+)px", _rule_body(last, ".report"))
    assert width and int(width.group(1)) >= 1160
    assert re.search(r"padding:\s*0\.3rem 0\.45rem", _rule_body(last, "td"))
    assert _rule_body(last, "td") == _rule_body(last, "th")


@pytest.mark.parametrize("directory,stage", CASES)
def test_every_rendered_table_sits_in_a_scroll_wrapper(directory, stage):
    text = (FIXTURES / directory / f"{stage}-report.html").read_text(encoding="utf-8")
    tables = text.count("<table>")
    assert tables > 0
    assert text.count('<div class="table-wrap"') == tables
    assert text.count("</table></div>") == tables
    assert re.findall(r'<div class="table-wrap"[^>]*>(?!<table>)', text) == []


def test_the_markdown_output_has_no_wrapper_markup(tmp_path):
    work = _copy_inputs(FIXTURES / "complete-run", tmp_path / "run")
    for stage in STAGES:
        _, md_text = _render(stage, work)
        assert "table-wrap" not in md_text and "<div" not in md_text
