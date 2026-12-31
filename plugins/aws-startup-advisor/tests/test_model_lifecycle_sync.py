"""Tests for tools/model-lifecycle-sync.py.

Every test builds its own registry, pricing cache and page, so nothing here depends on
today's date or on the live AWS page. The model names and IDs are made up: `lint:model-id`
rejects a retired real ID outside the model catalog, and real rows change Status over time.
"""

from __future__ import annotations

import importlib.util
import re
import sys
from datetime import date
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("model_lifecycle_sync", PLUGIN / "tools" / "model-lifecycle-sync.py")
mls = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = mls  # dataclasses look the module up by name while it loads
_spec.loader.exec_module(mls)

TODAY = "2026-12-07"

REGISTRY = """# Bedrock Model Lifecycle Awareness

## Legacy / EOL Models (as of December 7, 2026)

Intro text.

| Model             | Model ID                                    | EOL Date   | Days to EOL | Status       | Active Replacement |
| ----------------- | ------------------------------------------- | ---------- | ----------- | ------------ | ------------------ |
| Orion 1   | `acme.orion-1-v1:0`   | 2027-01-08 | 32          | **excluded** | Orion 3    |
| Vega 3     | `acme.vega-3-v1:0` / `acme.vega-3`        | 2027-03-30 | 113         | legacy       | Vega 4      |
| Lyra 4 | `acme.lyra-4-v1:0` | 2027-04-08 | 122         | legacy       | Lyra 5    |

**Notes (as of Dec 7, 2026):** prose.

**Removed (past EOL as of Dec 7, 2026):**

- Lyra 3 (`acme.lyra-3-v1:0`) — EOL 2026-10-14 (replacement: Lyra 5)
- Draco 2 all sizes (`acme.draco-2-*-instruct-v1:0`) — EOL 2026-07-07
- Lyra 1 (`acme.lyra-1-v1:0`) — EOL 2026-07-30

> **AWS page lag:** prose.
"""

CACHE = """# Bedrock pricing

| Model             | Model ID                                  | Provider  | Input $/1M | Status                    |
| ----------------- | ----------------------------------------- | --------- | ---------- | ------------------------- |
| Orion 3   | acme.orion-3                 | Acme      | 5.00       | active                    |
| Orion 2   | —                                         | Acme      | 5.00       | active                    |
| Orion 1   | acme.orion-1-v1:0   | Acme      | 15.00      | excluded (EOL Jan 8, 2027) |
| Lyra 4 | acme.lyra-4-v1:0 | Acme      | 3.00       | legacy (EOL Apr 8, 2027)  |
| Lyra 3   | acme.lyra-3-v1:0   | Acme      | 3.00       | EOL (Oct 14, 2026)        |
| Draco 2 90B     | acme.draco-2-90b-instruct-v1:0           | Acme      | 0.72       | EOL (Jul 7, 2026)         |
| Pavo Pro        | acme.pavo-pro-v1:0                    | Acme      | 1.00       | restricted (gated)        |

### Acme rate card

| Model           | Input $/1M | Output $/1M |
| --------------- | ---------- | ----------- |
| Corvus 2 | 0.40       | 2.00        |
"""

ALL = "us-east-1, us-east-2, us-west-2"


def _row(provider, name, model_id, regions, legacy, eol, span=1):
    span_attr = f' rowspan="{span}"' if span > 1 else ""
    lead = "".join(f"<td{span_attr}>{value}</td>" for value in (provider, name, model_id))
    return f"<tr>{lead}<td>{regions}</td><td>{legacy}</td><td>{eol}</td><td>To be announced</td></tr>"


def _more(regions, legacy, eol):
    return f"<tr><td>{regions}</td><td>{legacy}</td><td>{eol}</td><td>—</td></tr>"


HEAD = "<thead><tr>" + "".join(f"<th>{h}</th>" for h in ("Model provider", "Model name", "Model ID", "Regions", "Legacy date", "EOL date", "Public extended access start date")) + "</tr></thead>"

SCHEDULED = [
    _row("Acme", "Orion 1", "acme.orion-1-v1:0", ALL, "July 8, 2026", "January 8, 2027"),
    _row("Acme", "Lyra 4", "acme.lyra-4-v1:0", ALL, "October 8, 2026", "April 8, 2027", span=2),
    _more("us-gov-east-1, us-gov-west-1", "October 27, 2026", "April 27, 2027"),
    _row("Acme", "Vega 3", "acme.vega-3-v1:0 (bedrock-runtime), acme.vega-3 (bedrock-mantle)", "us-east-2, us-west-2", "September 30, 2026", "March 30, 2027"),
    _row("Acme", "Lyra 1", "acme.lyra-1-v1:0", "ap-south-1, eu-west-2", "October 10, 2026", "November 13, 2026"),
    _row("Acme", "Corvus 2", "acme.corvus-2", ALL, "September 30, 2026", "March 30, 2027"),
]
REACHED = [
    _row("Acme", "Lyra 3", "acme.lyra-3-v1:0", ALL, "April 14, 2026", "October 14, 2026"),
    _row("Acme", "Draco 2 90B Instruct", "acme.draco-2-90b-instruct-v1:0", ALL, "January 7, 2026", "July 7, 2026"),
]
ORION_2 = _row("Acme", "Orion 2", "acme.orion-2-v1:0", ALL, "November 23, 2026", "May 23, 2027")


def _page(scheduled=SCHEDULED, reached=REACHED) -> str:
    return (
        "<html><body><p><b>Models with a scheduled EOL date</b></p>"
        f"<table>{HEAD}{''.join(scheduled)}</table>"
        "<p><b>Models that have reached EOL</b></p>"
        f"<table>{HEAD}{''.join(reached)}</table></body></html>"
    )


@pytest.fixture
def tree(tmp_path):
    shared = tmp_path / "skills" / "shared" / "ai"
    shared.mkdir(parents=True)
    (shared / "ai-model-lifecycle.md").write_text(REGISTRY, encoding="utf-8")
    (shared / "bedrock-pricing-cache.md").write_text(CACHE.replace("| Orion 2   | —                                         | Acme      | 5.00       | active                    |\n", ""), encoding="utf-8")
    return tmp_path


def _run(tree, capsys, *args, page=None):
    argv = ["--plugin-root", str(tree), "--today", TODAY, *args]
    if page is not None:
        page_file = tree / "page.html"
        page_file.write_text(page, encoding="utf-8")
        argv += ["--page", str(page_file)]
    code = mls.main(argv)
    return code, capsys.readouterr()


def _edit(tree, name, old, new):
    path = tree / "skills" / "shared" / "ai" / name
    text = path.read_text(encoding="utf-8")
    assert old in text, old
    path.write_text(text.replace(old, new), encoding="utf-8")


# --- page parsing ---------------------------------------------------------


def test_page_rowspans_repeat_the_model_cells():
    rows = [r for r in mls.parse_page(_page()) if r.name == "Lyra 4"]
    assert [(r.regions[0], r.eol) for r in rows] == [("us-east-1", date(2027, 4, 8)), ("us-gov-east-1", date(2027, 4, 27))]
    assert all(r.ids == ("acme.lyra-4-v1:0",) for r in rows)


def test_page_reads_both_ids_of_a_dual_endpoint_model():
    row = next(r for r in mls.parse_page(_page()) if r.name == "Vega 3")
    assert row.ids == ("acme.vega-3-v1:0", "acme.vega-3")


def test_page_marks_the_second_table_as_reached_eol():
    reached = {r.name for r in mls.parse_page(_page()) if r.reached}
    assert reached == {"Lyra 3", "Draco 2 90B Instruct"}


@pytest.mark.parametrize(
    "html_text",
    [
        "<html><body><p>nothing here</p></body></html>",
        _page(scheduled=[]),
        _page(reached=[]),
        _page().replace("Models that have reached EOL", "Retired models"),
        _page().replace("January 8, 2027", "soon"),
    ],
)
def test_a_changed_page_shape_is_an_error_not_a_pass(tree, capsys, html_text):
    code, io = _run(tree, capsys, "--check", page=html_text)
    assert code == 2
    assert "model-lifecycle-sync:" in io.err


# --- the page against the registry ----------------------------------------


def test_matching_registry_passes(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page())
    assert code == 0, io.out
    assert "no findings" in io.out


def test_new_legacy_model_with_a_status_row_is_reported(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md").write_text(CACHE, encoding="utf-8")
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED + [ORION_2]))
    assert code == 1
    assert "Orion 2" in io.out and "registry has no row" in io.out


def test_new_legacy_model_named_by_id_is_reported(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "models").mkdir()
    (tree / "skills" / "shared" / "ai" / "models" / "catalog.json").write_text('{"id": "acme.orion-2-v1:0"}', encoding="utf-8")
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED + [ORION_2]))
    assert code == 1
    assert "registry has no row" in io.out


def test_legacy_model_the_plugin_does_not_name_is_only_a_note(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED + [ORION_2]))
    assert code == 0, io.out
    assert "note: Orion 2" in io.out


def test_rate_card_table_without_status_column_is_not_searched_by_name(tree, capsys):
    # Corvus 2 is on the page and in the cache's Mistral rate card, which has no Status column.
    code, io = _run(tree, capsys, "--check", page=_page())
    assert code == 0, io.out
    assert "note: Corvus 2" in io.out


def test_eol_date_that_differs_from_the_page_is_reported(tree, capsys):
    page = _page().replace("<td>April 8, 2027</td>", "<td>March 8, 2027</td>")
    code, io = _run(tree, capsys, "--check", page=page)
    assert code == 1
    assert "Lyra 4" in io.out and "2027-03-08" in io.out


def test_other_region_dates_do_not_count(tree, capsys):
    # Lyra 1 is Removed with its US date; the page now lists only other Regions with a later date.
    code, io = _run(tree, capsys, "--check", page=_page())
    assert code == 0, io.out
    assert "Lyra 1" not in io.out
    code, io = _run(tree, capsys, "--check", "--regions", "ap-south-1", page=_page())
    assert code == 1
    assert "Lyra 1: Removed says EOL 2026-07-30; the page says 2026-11-13" in io.out


def test_table_row_the_page_lists_as_reached_eol_is_reported(tree, capsys):
    moved = _row("Acme", "Orion 1", "acme.orion-1-v1:0", ALL, "July 8, 2026", "January 8, 2027")
    page = _page(scheduled=SCHEDULED[1:], reached=REACHED + [moved])
    code, io = _run(tree, capsys, "--check", page=page)
    assert code == 1
    assert "Orion 1" in io.out and "past EOL" in io.out


def test_removed_wildcard_covers_the_page_id(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page())
    assert code == 0, io.out
    assert "Draco 2 90B" not in io.out


def test_report_mode_prints_markdown_with_the_same_exit_code(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md").write_text(CACHE, encoding="utf-8")
    code, io = _run(tree, capsys, "--report", page=_page(scheduled=SCHEDULED + [ORION_2]))
    assert code == 1
    assert io.out.startswith("## Bedrock model lifecycle drift")
    assert "### Needs a registry change" in io.out
    assert "- Orion 2" in io.out


# --- checks that need no page ---------------------------------------------


def test_offline_passes_on_a_consistent_registry(tree, capsys):
    code, io = _run(tree, capsys, "--offline", "--strict")
    assert code == 0, io.out


def test_days_cell_must_match_the_as_of_date(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "| 2027-04-08 | 122  ", "| 2027-04-08 | 150  ")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "Days to EOL reads 150" in io.out and "is 122" in io.out


def test_pricing_cache_status_must_match_the_registry(tree, capsys):
    _edit(tree, "bedrock-pricing-cache.md", "legacy (EOL Apr 8, 2027) ", "active                   ")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "'Lyra 4' has Status `active`" in io.out


def test_pricing_cache_row_for_a_removed_model_must_read_eol(tree, capsys):
    _edit(tree, "bedrock-pricing-cache.md", "EOL (Jul 7, 2026)  ", "excluded (EOL 2026-07-07)")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "'Draco 2 90B'" in io.out and "`EOL`" in io.out


def test_restricted_status_is_left_alone(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "| Lyra 4 | `acme.lyra-4-v1:0` |", "| Pavo Pro        | `acme.pavo-pro-v1:0`                    |")
    code, io = _run(tree, capsys, "--offline")
    assert code == 0, io.out


def test_passed_eol_date_warns_offline_and_fails_when_strict(tree, capsys):
    argv = ["--plugin-root", str(tree), "--today", "2027-01-09", "--offline"]
    assert mls.main(argv) == 0
    assert "warning: Orion 1" in capsys.readouterr().out
    assert mls.main(argv + ["--strict"]) == 1
    assert "ERROR: Orion 1" in capsys.readouterr().out


@pytest.mark.parametrize(("today", "flagged"), [("2026-12-29", False), ("2026-12-30", True)])
def test_status_flips_to_excluded_at_ninety_days(tree, capsys, today, flagged):
    # Vega 3 reaches EOL on 2027-03-30, which is 90 days after 2026-12-30.
    code = mls.main(["--plugin-root", str(tree), "--today", today, "--offline", "--strict"])
    out = capsys.readouterr().out
    assert ("Vega 3" in out) is flagged
    assert code == (1 if flagged else 0)


def test_check_mode_fails_on_date_findings_without_strict(tree, capsys):
    argv = ["--plugin-root", str(tree), "--today", "2026-12-30"]
    page_file = tree / "page.html"
    page_file.write_text(_page(), encoding="utf-8")
    assert mls.main(argv + ["--check", "--page", str(page_file)]) == 1


def test_unparseable_registry_is_exit_two(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "**Removed (past EOL", "**Archive (past EOL")
    code, io = _run(tree, capsys, "--offline")
    assert code == 2
    assert "Removed" in io.err


# --- --write-dates --------------------------------------------------------


def test_write_dates_recomputes_days_status_and_heading(tree, capsys):
    code = mls.main(["--plugin-root", str(tree), "--today", "2026-12-30", "--write-dates"])
    assert code == 0
    text = (tree / "skills" / "shared" / "ai" / "ai-model-lifecycle.md").read_text(encoding="utf-8")
    assert "## Legacy / EOL Models (as of December 30, 2026)" in text
    assert "| `acme.vega-3-v1:0` / `acme.vega-3`        | 2027-03-30 | 90          | **excluded** | Vega 4      |" in text
    assert "| 2027-04-08 | 99          | legacy       |" in text
    assert "| 2027-01-08 | 9           | **excluded** |" in text
    # Prose and the Removed list are untouched.
    assert "**Notes (as of Dec 7, 2026):** prose." in text
    assert text.count("\n- ") == REGISTRY.count("\n- ")
    capsys.readouterr()
    assert mls.main(["--plugin-root", str(tree), "--today", "2026-12-30", "--offline", "--strict"]) == 0


def test_write_dates_leaves_a_passed_row_for_a_person_to_move(tree, capsys):
    mls.main(["--plugin-root", str(tree), "--today", "2027-01-09", "--write-dates"])
    capsys.readouterr()
    code = mls.main(["--plugin-root", str(tree), "--today", "2027-01-09", "--offline", "--strict"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Orion 1" in out and "Move the row to Removed" in out


# --- page shapes that must not pass silently -------------------------------


def _page_with(extra_row: str) -> str:
    return _page(scheduled=SCHEDULED + [extra_row])


@pytest.mark.parametrize(
    "bad_row",
    [
        # A cell that spans two columns.
        '<tr><td>Acme</td><td colspan="2">Orion 2</td><td>us-east-1</td><td>November 23, 2026</td><td>May 23, 2027</td><td>—</td></tr>',
        # Seven cells, one of which spans two columns.
        ORION_2.replace("<td>Acme</td>", '<td colspan="2">Acme</td>'),
        # One cell short.
        "<tr><td>Acme</td><td>Orion 2</td><td>us-east-1</td><td>November 23, 2026</td><td>May 23, 2027</td><td>—</td></tr>",
        # One cell too many.
        ORION_2.replace("</tr>", "<td>extra</td></tr>"),
    ],
)
def test_a_row_with_the_wrong_number_of_cells_is_an_error(tree, capsys, bad_row):
    code, io = _run(tree, capsys, "--check", page=_page_with(bad_row))
    assert code == 2
    assert "model-lifecycle-sync:" in io.err


def test_a_renamed_or_added_column_is_an_error(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page().replace("<th>EOL date</th>", "<th>Retirement date</th>"))
    assert code == 2
    assert "columns" in io.err
    code, io = _run(tree, capsys, "--check", page=_page().replace("<th>Regions</th>", "<th>Regions</th><th>Notes</th>"))
    assert code == 2


def test_row_header_cells_are_read_as_cells(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md").write_text(CACHE, encoding="utf-8")
    as_th = ORION_2.replace("<td>Acme</td><td>Orion 2</td>", '<th scope="row">Acme</th><th scope="row">Orion 2</th>')
    assert as_th != ORION_2
    code, io = _run(tree, capsys, "--check", page=_page_with(as_th))
    assert code == 1
    assert "Orion 2" in io.out and "registry has no row" in io.out


def test_tables_are_identified_by_their_title_not_their_order(tree, capsys):
    swapped = (
        "<html><body><p><b>Models that have reached EOL</b></p>"
        f"<table>{HEAD}{''.join(REACHED)}</table>"
        "<p><b>Models with a scheduled EOL date</b></p>"
        f"<table>{HEAD}{''.join(SCHEDULED)}</table></body></html>"
    )
    code, io = _run(tree, capsys, "--check", page=swapped)
    assert code == 0, io.out
    assert "past EOL" not in io.out


def test_a_table_without_its_title_is_an_error(tree, capsys):
    extra = _page().replace("</body>", f"<table>{HEAD}{ORION_2}</table></body>")
    code, io = _run(tree, capsys, "--check", page=extra)
    assert code == 0, io.out  # an unrelated third table is ignored
    twice = _page().replace("<p><b>Models that have reached EOL</b></p>", "")
    code, io = _run(tree, capsys, "--check", page=twice)
    assert code == 2


def test_abbreviated_month_names_are_read(tree, capsys):
    page = _page().replace("April 8, 2027", "Apr 8, 2027").replace("October 14, 2026", "Oct 14, 2026")
    _edit(tree, "ai-model-lifecycle.md", "(as of December 7, 2026)", "(as of Dec 7, 2026)")
    code, io = _run(tree, capsys, "--check", page=page)
    assert code == 0, io.out


# --- registry shapes --------------------------------------------------------


def test_indented_and_wrapped_removed_bullets_stay_tracked(tree, capsys):
    _edit(
        tree,
        "ai-model-lifecycle.md",
        "- Draco 2 all sizes (`acme.draco-2-*-instruct-v1:0`) — EOL 2026-07-07\n",
        "  - Draco 2 all sizes (`acme.draco-2-*-instruct-v1:0`)\n    — EOL 2026-07-07\n",
    )
    # The entry after the wrapped one must still be read: its pricing-cache row is checked.
    registry = mls.parse_registry((tree / mls.REGISTRY_REL).read_text(encoding="utf-8"))
    assert [e.name for e in registry.removed] == ["Lyra 3", "Draco 2 all sizes", "Lyra 1"]
    _edit(tree, "bedrock-pricing-cache.md", "EOL (Jul 7, 2026)  ", "active             ")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "'Draco 2 90B'" in io.out


def test_removed_list_ends_at_the_blockquote(tree):
    registry = mls.parse_registry(REGISTRY + "\n- not a model (`acme.other-1`) — EOL 2026-01-01\n")
    assert len(registry.removed) == 3


def test_version_suffix_names_a_second_id(tree):
    text = REGISTRY.replace("(`acme.lyra-3-v1:0`)", "(`acme.lyra-3-v1:0` / `v1:1`)")
    registry = mls.parse_registry(text)
    assert registry.removed[0].ids == ("acme.lyra-3-v1:0", "acme.lyra-3-v1:1")


def test_wildcard_in_a_table_id_matches(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "| `acme.lyra-4-v1:0` |", "| `acme.lyra-4-*`    |")
    code, io = _run(tree, capsys, "--check", page=_page())
    assert code == 0, io.out
    assert "Lyra 4" not in io.out  # matched to its page rows, so no "not on the page" note
    page = _page().replace("<td>April 8, 2027</td>", "<td>March 8, 2027</td>")
    code, io = _run(tree, capsys, "--check", page=page)
    assert code == 1
    assert "Lyra 4" in io.out and "2027-03-08" in io.out


def test_replacement_id_in_a_removed_bullet_is_not_tracked(tree):
    text = REGISTRY.replace("(replacement: Lyra 5)", "(replacement: `acme.lyra-5`)")
    assert mls.parse_registry(text).removed[0].ids == ("acme.lyra-3-v1:0",)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("- Lyra 1 (`acme.lyra-1-v1:0`) — EOL 2026-07-30", "- Lyra 1 (`acme.lyra-1-v1:0`) — EOL 2026-13-45"),
        ("- Lyra 1 (`acme.lyra-1-v1:0`) — EOL 2026-07-30", "- Lyra 1 (`acme.lyra-1-v1:0`) retired last summer"),
        ("- Lyra 1 (`acme.lyra-1-v1:0`) — EOL 2026-07-30", "- Lyra 1 — EOL 2026-07-30"),
        ("| 122         | legacy       |", "| 122         | active       |"),
        ("| 2027-04-08 | 122 ", "| next April | 122 "),
    ],
)
def test_unreadable_registry_entry_is_exit_two_not_skipped(tree, capsys, old, new):
    _edit(tree, "ai-model-lifecycle.md", old, new)
    code, io = _run(tree, capsys, "--offline")
    assert code == 2, io.out
    assert "cannot read" in io.err


def test_empty_legacy_table_is_exit_two(tree, capsys):
    path = tree / "skills" / "shared" / "ai" / "ai-model-lifecycle.md"
    kept = [ln for ln in path.read_text(encoding="utf-8").split("\n") if "| 20" not in ln]
    path.write_text("\n".join(kept), encoding="utf-8")
    code, io = _run(tree, capsys, "--offline")
    assert code == 2
    assert "0 table rows" in io.err


def test_eol_today_counts_as_passed(tree, capsys):
    code = mls.main(["--plugin-root", str(tree), "--today", "2027-01-08", "--offline", "--strict"])
    out = capsys.readouterr().out
    assert code == 1
    assert "Orion 1" in out and "has passed" in out


# --- pricing-cache matching --------------------------------------------------


def test_cache_row_without_an_id_is_matched_by_name(tree, capsys):
    _edit(tree, "bedrock-pricing-cache.md", "| Lyra 4 | acme.lyra-4-v1:0 | Acme      | 3.00       | legacy (EOL Apr 8, 2027)  |", "| Lyra 4 | — | Acme      | 3.00       | active  |")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "'Lyra 4' has Status `active`" in io.out


def test_cache_row_for_a_removed_model_without_an_id_is_matched_by_name(tree, capsys):
    _edit(tree, "bedrock-pricing-cache.md", "| Lyra 3   | acme.lyra-3-v1:0   | Acme      | 3.00       | EOL (Oct 14, 2026)        |", "| Lyra 3   | —   | Acme      | 3.00       | active        |")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "'Lyra 3' has Status `active`" in io.out and "`EOL`" in io.out


def test_status_table_without_a_model_id_column_is_read(tree, capsys):
    path = tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n### Speech\n\n| Model  | Price | Status |\n| ------ | ----- | ------ |\n| Lyra 3 | 1.00  | active |\n",
        encoding="utf-8",
    )
    code, io = _run(tree, capsys, "--offline")
    assert code == 1
    assert "'Lyra 3' has Status `active`" in io.out


def test_status_column_does_not_carry_into_the_next_table(tree, capsys):
    # The rate card after the Status table has "active" nowhere; its third column must not be read as Status.
    path = tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n### More rates\n\n| Model  | Unit   | In   | Out  | Notes  |\n| ------ | ------ | ---- | ---- | ------ |\n| Lyra 3 | tokens | 1.00 | 2.00 | active |\n",
        encoding="utf-8",
    )
    code, io = _run(tree, capsys, "--offline")
    assert code == 0, io.out


def test_an_id_only_in_the_registry_file_does_not_count_as_named(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "**Notes (as of Dec 7, 2026):** prose.", "**Notes (as of Dec 7, 2026):** the page also lists `acme.orion-2-v1:0`.")
    code, io = _run(tree, capsys, "--check", page=_page_with(ORION_2))
    assert code == 0, io.out
    assert "note: Orion 2" in io.out


# --- notes, report body, failures of the script itself ----------------------


def test_tracked_model_listed_only_outside_the_regions_is_a_note(tree, capsys):
    page = _page().replace(f"<td>{ALL}</td><td>July 8, 2026</td>", "<td>eu-west-1</td><td>July 8, 2026</td>")
    code, io = _run(tree, capsys, "--check", page=page)
    assert code == 0, io.out
    assert "note: Orion 1" in io.out and "only outside --regions" in io.out


def test_tracked_model_missing_from_the_page_is_a_note(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED[1:]))
    assert code == 0, io.out
    assert "note: Orion 1" in io.out and "not on the page" in io.out


def test_named_model_legacy_only_in_other_regions_is_a_note(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md").write_text(CACHE, encoding="utf-8")
    seoul = ORION_2.replace(ALL, "ap-northeast-2")
    code, io = _run(tree, capsys, "--check", page=_page_with(seoul))
    assert code == 0, io.out
    assert "Orion 2" in io.out and "Legacy only in ap-northeast-2" in io.out


def test_report_lists_notes_and_never_says_matches_beside_findings(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md").write_text(CACHE, encoding="utf-8")
    code, io = _run(tree, capsys, "--report", page=_page_with(ORION_2))
    assert code == 1
    assert "### Not checked or not tracked" in io.out and "- Corvus 2" in io.out
    assert "The registry matches." not in io.out


def test_report_says_matches_when_clean(tree, capsys):
    code, io = _run(tree, capsys, "--report", page=_page())
    assert code == 0
    assert "The registry matches." in io.out
    assert "### Needs a registry change" not in io.out


def test_a_cut_off_download_is_exit_two(tree, capsys, monkeypatch):
    import http.client

    def cut_off(*_args, **_kwargs):
        raise http.client.IncompleteRead(b"<html>")

    monkeypatch.setattr(mls.urllib.request, "urlopen", cut_off)
    monkeypatch.setattr(mls.time, "sleep", lambda _seconds: None)
    code = mls.main(["--plugin-root", str(tree), "--today", TODAY, "--report"])
    io = capsys.readouterr()
    assert code == 2
    assert io.out == ""
    assert "cannot fetch" in io.err


def test_an_unexpected_error_is_exit_two_with_no_report(tree, capsys, monkeypatch):
    def boom(*_args, **_kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr(mls, "check_dates", boom)
    code = mls.main(["--plugin-root", str(tree), "--today", TODAY, "--offline"])
    io = capsys.readouterr()
    assert code == 2
    assert io.out == ""
    assert "unexpected error: RuntimeError: boom" in io.err


def test_write_dates_does_not_change_the_status_of_a_passed_row(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "| 32          | **excluded** |", "| 32          | legacy       |")
    mls.main(["--plugin-root", str(tree), "--today", "2027-01-09", "--write-dates"])
    text = (tree / "skills" / "shared" / "ai" / "ai-model-lifecycle.md").read_text(encoding="utf-8")
    assert "| 2027-01-08 | -1          | legacy       |" in text


# --- a model the registry recommends as a replacement ----------------------

# Vega 4 is the registry's replacement for Vega 3 and appears in no other plugin file.
VEGA_4 = _row("Acme", "Vega 4", "acme.vega-4", ALL, "November 23, 2026", "May 23, 2027")


def test_replacement_only_model_that_turns_legacy_fails_the_run(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page_with(VEGA_4))
    assert code == 1, io.out
    assert "ERROR: Vega 4" in io.out and "replacement for Vega 3" in io.out
    assert "note: Vega 4" not in io.out


def test_replacement_only_model_legacy_in_other_regions_is_a_note(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page_with(VEGA_4.replace(ALL, "ap-northeast-2")))
    assert code == 0, io.out
    assert "note: Vega 4" in io.out and "Legacy only in ap-northeast-2" in io.out
    assert "replacement for Vega 3" in io.out


def test_replacement_named_only_by_id_fails_the_run(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "| Vega 4      |", "| the newer model (`acme.vega-4`) |")
    code, io = _run(tree, capsys, "--check", page=_page_with(VEGA_4.replace("Vega 4", "Vega Four")))
    assert code == 1, io.out
    assert "ERROR: Vega Four" in io.out and "replacement for Vega 3" in io.out


def test_replacement_in_a_removed_entry_fails_the_run(tree, capsys):
    # Lyra 5 is the replacement for Lyra 4 (table) and Lyra 3 (Removed); leave only the Removed one.
    _edit(tree, "ai-model-lifecycle.md", "| Lyra 5    |", "| Lyra 6    |")
    lyra_5 = _row("Acme", "Lyra 5", "acme.lyra-5", ALL, "November 23, 2026", "May 23, 2027")
    code, io = _run(tree, capsys, "--check", page=_page_with(lyra_5))
    assert code == 1, io.out
    assert "ERROR: Lyra 5" in io.out and "replacement for Lyra 3" in io.out


@pytest.mark.parametrize("cell", ["Vega 4.5", "Vega 40", "Mega Vega 4x"])
def test_replacement_name_must_stand_alone(tree, capsys, cell):
    _edit(tree, "ai-model-lifecycle.md", "| Vega 4      |", f"| {cell} |")
    code, io = _run(tree, capsys, "--check", page=_page_with(VEGA_4))
    assert code == 0, io.out
    assert "note: Vega 4" in io.out and "not named in the plugin" in io.out


def test_replacement_name_is_found_beside_other_text(tree, capsys):
    _edit(tree, "ai-model-lifecycle.md", "| Vega 4      |", "| Vega 5 / Vega 4 (verify the target Region). |")
    code, io = _run(tree, capsys, "--check", page=_page_with(VEGA_4))
    assert code == 1, io.out
    assert "replacement for Vega 3" in io.out


# --- the pricing cache's Status tables must stay readable --------------------

CACHE_HEADER = "| Model             | Model ID                                  | Provider  | Input $/1M | Status                    |"


@pytest.mark.parametrize("renamed", ["Lifecycle status", "State"])
def test_renamed_status_header_is_exit_two_not_a_pass(tree, capsys, renamed):
    # With the header renamed, a real contradiction in that table would go unreported.
    _edit(tree, "bedrock-pricing-cache.md", "excluded (EOL Jan 8, 2027)", "active                    ")
    code, io = _run(tree, capsys, "--offline")
    assert code == 1 and "'Orion 1' has Status `active`" in io.out
    _edit(tree, "bedrock-pricing-cache.md", CACHE_HEADER, CACHE_HEADER.replace("Status", renamed))
    code, io = _run(tree, capsys, "--offline")
    assert code == 2, io.out
    assert "bedrock-pricing-cache.md" in io.err and "Status" in io.err
    assert io.out == ""


def test_renamed_status_header_of_a_table_without_ids_is_exit_two(tree, capsys):
    path = tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n### Speech\n\n| Model  | Price | Lifecycle status |\n| ------ | ----- | ------ |\n| Lyra 3 | 1.00  | active |\n",
        encoding="utf-8",
    )
    code, io = _run(tree, capsys, "--offline")
    assert code == 2, io.out
    assert "Lifecycle status" in io.err


def test_tracked_id_in_a_table_without_a_status_column_is_exit_two(tree, capsys):
    # Another Status table still exists, so only the tracked ID shows that the main table was skipped.
    path = tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n### Speech\n\n| Model  | Price | Status |\n| ------ | ----- | ------ |\n| Sonus 1 | 1.00  | active |\n",
        encoding="utf-8",
    )
    _edit(tree, "bedrock-pricing-cache.md", CACHE_HEADER, CACHE_HEADER.replace("Status", "State"))
    code, io = _run(tree, capsys, "--offline")
    assert code == 2, io.out
    assert "tracked model ID `acme.orion-1-v1:0`" in io.err and "without a Status column" in io.err


def test_status_table_row_without_a_status_cell_is_exit_two(tree, capsys):
    _edit(tree, "bedrock-pricing-cache.md", "| Acme      | 15.00      | excluded (EOL Jan 8, 2027) |", "| Acme      | 15.00      |")
    code, io = _run(tree, capsys, "--offline")
    assert code == 2, io.out
    assert "'Orion 1' has no Status cell" in io.err


def test_cache_without_any_status_table_is_exit_two(tree, capsys):
    path = tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md"
    path.write_text("# Bedrock pricing\n\n| Model    | Input $/1M |\n| -------- | ---------- |\n| Corvus 2 | 0.40       |\n", encoding="utf-8")
    code, io = _run(tree, capsys, "--offline")
    assert code == 2, io.out
    assert "no table with a Status column" in io.err


def test_write_dates_does_not_need_the_pricing_cache_tables(tree, capsys):
    _edit(tree, "bedrock-pricing-cache.md", CACHE_HEADER, CACHE_HEADER.replace("Status", "State"))
    code, io = _run(tree, capsys, "--write-dates")
    assert code == 0, io.err


# --- docs/development.md ----------------------------------------------------


def test_refresh_commands_in_the_development_guide_run_from_the_repository_root():
    repo = PLUGIN.parents[1]
    guide = (PLUGIN / "docs" / "development.md").read_text(encoding="utf-8")
    paragraph = next(ln for ln in guide.split("\n") if "model-lifecycle-sync.py" in ln)
    scripts = re.findall(r"`python3 (\S+\.py)", paragraph)
    assert len(scripts) == 3, scripts
    for script in scripts:
        assert (repo / script).is_file(), f"`python3 {script}` does not run from the repository root"
    files = re.findall(r"`([\w./-]+\.md)`", paragraph)
    assert len(files) == 2, files
    for name in files:
        assert (repo / name).is_file(), f"{name} is not a path from the repository root"


# --- the real plugin files parse ------------------------------------------


def test_real_registry_and_cache_parse():
    registry = mls.parse_registry((PLUGIN / mls.REGISTRY_REL).read_text(encoding="utf-8"))
    assert registry.table and registry.removed
    cache_text = (PLUGIN / mls.CACHE_REL).read_text(encoding="utf-8")
    assert mls.status_rows(cache_text)
    mls.check_cache_shape(registry, cache_text)
    assert registry.replacements, "the Active Replacement column was not read"
