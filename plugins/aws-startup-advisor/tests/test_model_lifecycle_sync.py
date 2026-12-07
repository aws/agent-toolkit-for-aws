"""Tests for tools/model-lifecycle-sync.py.

Every test builds its own registry, pricing cache and page, so nothing here depends on
today's date or on the live AWS page. The model names and IDs are made up: `lint:model-id`
rejects a retired real ID outside the model catalog, and real rows change Status over time.
"""

from __future__ import annotations

import importlib.util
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
OPUS_45 = _row("Acme", "Orion 2", "acme.orion-2-v1:0", ALL, "November 23, 2026", "May 23, 2027")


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
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED + [OPUS_45]))
    assert code == 1
    assert "Orion 2" in io.out and "registry has no row" in io.out


def test_new_legacy_model_named_by_id_is_reported(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "models").mkdir()
    (tree / "skills" / "shared" / "ai" / "models" / "catalog.json").write_text('{"id": "acme.orion-2-v1:0"}', encoding="utf-8")
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED + [OPUS_45]))
    assert code == 1
    assert "registry has no row" in io.out


def test_legacy_model_the_plugin_does_not_name_is_only_a_note(tree, capsys):
    code, io = _run(tree, capsys, "--check", page=_page(scheduled=SCHEDULED + [OPUS_45]))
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
    assert "Draco 2 90B" not in io.out


def test_report_mode_prints_markdown_with_the_same_exit_code(tree, capsys):
    (tree / "skills" / "shared" / "ai" / "bedrock-pricing-cache.md").write_text(CACHE, encoding="utf-8")
    code, io = _run(tree, capsys, "--report", page=_page(scheduled=SCHEDULED + [OPUS_45]))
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


# --- the real plugin files parse ------------------------------------------


def test_real_registry_and_cache_parse():
    registry = mls.parse_registry((PLUGIN / mls.REGISTRY_REL).read_text(encoding="utf-8"))
    assert registry.table and registry.removed
    assert mls.status_rows((PLUGIN / mls.CACHE_REL).read_text(encoding="utf-8"))
