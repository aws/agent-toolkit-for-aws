#!/usr/bin/env python3
"""Compare the Bedrock lifecycle registry with the AWS legacy lifecycle page and with today's date.

Why
---
`skills/shared/ai/ai-model-lifecycle.md` records which Bedrock models are Legacy or past
end-of-life (EOL). It is edited by hand from the AWS "Model lifecycle (Legacy)" page.
`model-staleness.py` only checks that the file's date is recent, so a model AWS moved to
Legacy, or a row whose EOL date has passed, stays wrong until someone re-reads the page.
This script reads the page and reports the differences. It never edits model facts: a
person decides the replacement model and the wording.

What it checks
--------------
Against the page (skipped with --offline):
- A model the page lists as Legacy or past EOL in one of the checked Regions, that the
  registry does not track, and that the plugin names: its model ID appears in a file under
  `skills/shared/ai/`, its name has a row in a pricing-cache table with a Status column, or
  the registry recommends it as a replacement (its ID, or its name as the page writes it,
  is in an Active Replacement cell or after `replacement:` in a Removed entry).
  Rate-card tables without a Status column are not searched by name.
- A tracked model whose EOL date differs from every date the page gives it.
- A registry table row for a model the page lists as past EOL.

Inside the plugin (no network):
- The Days to EOL cell must equal EOL date minus the table's "as of" date.
- A tracked model's row in a `bedrock-pricing-cache.md` table that has a Status column
  must carry the matching Status keyword (`legacy`, `excluded`, or `EOL`). A row is
  matched by model ID, or by its exact model name when it has no ID. `restricted` rows
  are left alone. The cache must still have a Status table, and a row that carries a
  tracked model's ID must sit in one; otherwise the run stops with exit 2.
- Date findings: a row whose EOL date has passed must move to Removed, and Status must be
  `excluded` at 90 days or fewer to EOL and `legacy` above that.

Scope
-----
The page covers only models launched before 2026-09-07. Newer models are governed by
their model cards and are not checked here. Lifecycle state can differ by Region; a page
row counts only when it covers one of --regions (default: us-east-1, us-east-2,
us-west-2). When the plugin names a model, its rows for other Regions are listed in the
report as not checked. Rows for other Regions of a model the plugin does not name are
left out.

Modes
-----
--check        Fetch the page, run every check, exit 1 on any finding (default).
--report       Same checks and exit codes, printed as Markdown (scheduled job).
--offline      Skip the page. Date findings are warnings unless --strict.
--write-dates  Recompute Days to EOL, Status and the table's "as of" date in the canonical
               registry file from --today. Moves no rows and edits no prose. Run
               `python3 tools/sync-vendored.py` afterwards.
--page FILE    Read the page HTML from FILE instead of the network (tests, offline).
--today DATE   Use DATE (YYYY-MM-DD) instead of today's UTC date.

Exit codes: 0 no findings, 1 findings, 2 the page could not be fetched or parsed, the
registry or the pricing cache's Status tables could not be parsed, or the script itself
failed. Exit 2 never means drift.

Stdlib only.
"""

from __future__ import annotations

import argparse
import fnmatch
import http.client
import re
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

PLUGIN = Path(__file__).resolve().parent.parent
REGISTRY_REL = "skills/shared/ai/ai-model-lifecycle.md"
CACHE_REL = "skills/shared/ai/bedrock-pricing-cache.md"
SHARED_AI_REL = "skills/shared/ai"
PAGE_URL = "https://docs.aws.amazon.com/bedrock/latest/userguide/model-lifecycle-legacy.html"
USER_AGENT = "agent-toolkit-for-aws model-lifecycle-sync"
DEFAULT_REGIONS = ("us-east-1", "us-east-2", "us-west-2")
EXCLUSION_DAYS = 90

SCHEDULED_MARKER = "Models with a scheduled EOL date"
REACHED_MARKER = "Models that have reached EOL"
HEADING_RE = re.compile(r"^## Legacy / EOL Models \(as of ([^)]+)\)\s*$")
TABLE_HEADER_RE = re.compile(r"^\|\s*Model\s*\|\s*Model ID\s*\|\s*EOL Date\s*\|\s*Days to EOL\s*\|\s*Status\s*\|")
REMOVED_EOL_RE = re.compile(r"[—–-]\s*EOL (\d{4}-\d{2}-\d{2})")
BACKTICK_ID_RE = re.compile(r"`([a-z0-9]+\.[^`\s]+|v\d+:\d+)`")
PAGE_HEADER = (
    "model provider",
    "model name",
    "model id",
    "regions",
    "legacy date",
    "eol date",
    "public extended access start date",
)
MODEL_ID_RE = re.compile(r"[a-z0-9]+\.[A-Za-z0-9][A-Za-z0-9.:*-]*")


class PageError(Exception):
    """The lifecycle page could not be fetched or no longer has the expected tables."""


class RegistryError(Exception):
    """The registry file or the pricing cache no longer has the expected tables or list."""


@dataclass
class PageRow:
    name: str
    ids: tuple[str, ...]
    regions: tuple[str, ...]
    eol: date
    reached: bool  # True when the row is in the "reached EOL" table


@dataclass
class TableRow:
    line_no: int  # 0-based index into the registry lines
    name: str
    ids: tuple[str, ...]
    eol: date
    days: str
    status: str  # "legacy" or "excluded"


@dataclass
class RemovedEntry:
    name: str
    ids: tuple[str, ...]  # may contain fnmatch wildcards
    eol: date


@dataclass
class Registry:
    lines: list[str]
    heading_line: int
    as_of: date
    as_of_text: str
    table: list[TableRow]
    removed: list[RemovedEntry]
    # (tracked model name, the replacement text the registry gives for it)
    replacements: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Findings:
    hard: list[str] = field(default_factory=list)  # always fail
    dated: list[str] = field(default_factory=list)  # depend on today's date
    notes: list[str] = field(default_factory=list)  # never fail


# ---------------------------------------------------------------------------
# AWS page


def parse_date(text: str) -> date | None:
    cleaned = " ".join(text.replace("\xa0", " ").split())
    for fmt in ("%B %d, %Y", "%b %d, %Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(cleaned, fmt).date()
        except ValueError:
            continue
    return None


@dataclass
class _PageTable:
    marker: str | None  # "scheduled", "reached", or None when no section title precedes it
    header: list[str] = field(default_factory=list)
    rows: list[list[tuple[str, int]]] = field(default_factory=list)
    colspan: bool = False


class _TableParser(HTMLParser):
    """Collect every table: the section title before it, its header row, and its (text, rowspan) cells."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.tables: list[_PageTable] = []
        self._table: _PageTable | None = None
        self._row: list[tuple[str, int, bool]] | None = None
        self._cell: list[str] | None = None
        self._span = 1
        self._is_th = False
        self._tail = ""
        self._marker: str | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self._table = _PageTable(self._marker)
            self._marker = None
        elif tag == "tr" and self._table is not None:
            self._row = []
        elif tag in ("td", "th") and self._row is not None and self._table is not None:
            attributes = dict(attrs)
            span = attributes.get("rowspan") or "1"
            self._span = int(span) if span.isdigit() else 1
            if (attributes.get("colspan") or "1") != "1":
                self._table.colspan = True
            self._is_th = tag == "th"
            self._cell = []

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append((" ".join("".join(self._cell).split()), self._span, self._is_th))
            self._cell = None
        elif tag == "tr" and self._row is not None and self._table is not None:
            if self._row and all(is_th for _, _, is_th in self._row) and not self._table.header:
                self._table.header = [text.lower() for text, _, _ in self._row]
            elif self._row:
                self._table.rows.append([(text, span) for text, span, _ in self._row])
            self._row = None
        elif tag == "table" and self._table is not None:
            self.tables.append(self._table)
            self._table = None

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        elif self._table is None:
            # Remember which section title was seen last, so a table is identified by its title, not its position.
            self._tail = (self._tail + data)[-400:]
            found = {m: self._tail.rfind(m) for m in (SCHEDULED_MARKER, REACHED_MARKER) if m in self._tail}
            if found:
                self._marker = "scheduled" if max(found, key=found.get) == SCHEDULED_MARKER else "reached"
                self._tail = ""


def _expand_rowspans(rows: list[list[tuple[str, int]]], width: int) -> list[list[str]]:
    """Return rows with every rowspan cell repeated into the rows it covers.

    Raises PageError when a row does not fill exactly `width` columns: a row that is silently
    dropped would hide the model it describes.
    """
    carried: dict[int, tuple[str, int]] = {}
    out: list[list[str]] = []
    for row in rows:
        cells = list(row)
        full: list[str] = []
        for col in range(width):
            if col in carried:
                text, left = carried[col]
                full.append(text)
                if left > 1:
                    carried[col] = (text, left - 1)
                else:
                    del carried[col]
                continue
            if not cells:
                break
            text, span = cells.pop(0)
            full.append(text)
            if span > 1:
                carried[col] = (text, span - 1)
        if len(full) != width or cells:
            shown = " | ".join(text for text, _ in row)[:80]
            raise PageError(f"a page table row does not have {width} columns: '{shown}'")
        out.append(full)
    if carried:
        raise PageError("a page table ends inside a rowspan")
    return out


def _ids_in(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(MODEL_ID_RE.findall(text)))


def parse_page(html_text: str) -> list[PageRow]:
    """Parse both tables of the legacy lifecycle page. Raises PageError when the shape changed."""
    parser = _TableParser()
    parser.feed(html_text)
    out: list[PageRow] = []
    for marker, title in (("scheduled", SCHEDULED_MARKER), ("reached", REACHED_MARKER)):
        tables = [table for table in parser.tables if table.marker == marker]
        if len(tables) != 1:
            raise PageError(f"expected one table after '{title}', found {len(tables)}")
        table = tables[0]
        if tuple(table.header) != PAGE_HEADER:
            raise PageError(f"the table after '{title}' has columns {table.header}, expected {list(PAGE_HEADER)}")
        if table.colspan:
            raise PageError(f"the table after '{title}' has a cell that spans columns")
        rows = _expand_rowspans(table.rows, len(PAGE_HEADER))
        if not rows:
            raise PageError(f"the table after '{title}' has no rows")
        for cells in rows:
            eol = parse_date(cells[5])
            ids = _ids_in(cells[2])
            if eol is None or not ids:
                raise PageError(f"could not read the model ID or EOL date in the page row for '{cells[1]}'")
            regions = tuple(r.strip() for r in cells[3].split(",") if r.strip())
            out.append(PageRow(cells[1], ids, regions, eol, reached=marker == "reached"))
    return out


def fetch_page(page_file: Path | None) -> str:
    if page_file is not None:
        try:
            return page_file.read_text(encoding="utf-8")
        except OSError as exc:
            raise PageError(f"cannot read {page_file}: {exc}") from exc
    last: Exception | None = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(PAGE_URL, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310 (fixed https URL)
                return resp.read().decode("utf-8", errors="replace")
        # http.client.HTTPException covers a body cut off mid-read (IncompleteRead), which is not an OSError.
        except (OSError, http.client.HTTPException) as exc:
            last = exc
            time.sleep(2 * (attempt + 1))
    raise PageError(f"cannot fetch {PAGE_URL}: {last}")


# ---------------------------------------------------------------------------
# Registry


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _registry_ids(text: str) -> tuple[str, ...]:
    """Backticked model IDs in registry text, with a bare `vN:M` rebuilt against the ID before it.

    Mirrors scripts/model-id-lint.py, which reads the same cells: `provider.model-v1:0` / `v1:1`
    names two IDs.
    """
    ids: list[str] = []
    last_full: str | None = None
    for token in BACKTICK_ID_RE.findall(text):
        if "." not in token:
            if last_full is None or "-v" not in last_full:
                raise RegistryError(f"cannot tell which model the ID suffix `{token}` belongs to")
            ids.append(last_full.rsplit("-v", 1)[0] + "-" + token)
        else:
            ids.append(token)
            last_full = token
    return tuple(dict.fromkeys(ids))


def _removed_bullets(lines: list[str], start: int) -> list[str]:
    """Bullets of the Removed list, each joined with its wrapped lines.

    The list ends where scripts/model-id-lint.py ends it: at the next blockquote, heading or
    bold line. An indented or wrapped bullet stays part of the list.
    """
    bullets: list[str] = []
    for line in lines[start + 1 :]:
        if line.startswith((">", "#")) or line.startswith("**"):
            break
        stripped = line.strip()
        if stripped.startswith("-"):
            bullets.append(stripped)
        elif stripped and bullets:
            bullets[-1] += " " + stripped
    return bullets


def parse_registry(text: str) -> Registry:
    lines = text.split("\n")
    heading_line = next((i for i, ln in enumerate(lines) if HEADING_RE.match(ln)), None)
    if heading_line is None:
        raise RegistryError("no '## Legacy / EOL Models (as of <date>)' heading")
    as_of_text = HEADING_RE.match(lines[heading_line]).group(1)
    as_of = parse_date(as_of_text)
    if as_of is None:
        raise RegistryError(f"cannot read the date in the heading '{lines[heading_line]}'")
    header = next((i for i in range(heading_line, len(lines)) if TABLE_HEADER_RE.match(lines[i])), None)
    if header is None:
        raise RegistryError("no Legacy/EOL table (Model | Model ID | EOL Date | Days to EOL | Status)")
    table: list[TableRow] = []
    replacements: list[tuple[str, str]] = []
    i = header + 2
    while i < len(lines) and lines[i].startswith("|"):
        cells = _cells(lines[i])
        if len(cells) < 5:
            raise RegistryError(f"line {i + 1}: expected at least 5 cells in a Legacy/EOL table row")
        eol = parse_date(cells[2])
        status = cells[4].replace("*", "").strip().lower()
        ids = _registry_ids(cells[1])
        if eol is None or status not in ("legacy", "excluded") or not ids:
            raise RegistryError(f"line {i + 1}: cannot read the model ID, EOL date or Status of '{cells[0]}'")
        table.append(TableRow(i, cells[0], ids, eol, cells[3], status))
        if len(cells) > 5:
            replacements.append((cells[0], cells[5]))
        i += 1
    start = next((j for j in range(i, len(lines)) if lines[j].startswith("**Removed")), None)
    if start is None:
        raise RegistryError("no '**Removed' list")
    removed: list[RemovedEntry] = []
    for bullet in _removed_bullets(lines, start):
        match = REMOVED_EOL_RE.search(bullet)
        ids = _registry_ids(bullet.split("replacement:", 1)[0])
        eol = parse_date(match.group(1)) if match else None
        if eol is None or not ids:
            raise RegistryError(f"cannot read the model ID or EOL date of the Removed entry '{bullet[:60]}'")
        removed.append(RemovedEntry(bullet.lstrip("- ").split(" (")[0], ids, eol))
        if "replacement:" in bullet:
            replacements.append((removed[-1].name, bullet.split("replacement:", 1)[1]))
    if not table or not removed:
        raise RegistryError(f"parsed {len(table)} table rows and {len(removed)} Removed entries; both must be non-empty")
    return Registry(lines, heading_line, as_of, as_of_text, table, removed, replacements)


def expected_status(eol: date, today: date) -> str:
    return "excluded" if (eol - today).days <= EXCLUSION_DAYS else "legacy"


def _removed_for(model_id: str, registry: Registry) -> RemovedEntry | None:
    for entry in registry.removed:
        if any(fnmatch.fnmatchcase(model_id, pattern) for pattern in entry.ids):
            return entry
    return None


def _table_row_for(model_id: str, registry: Registry) -> TableRow | None:
    for row in registry.table:
        if any(fnmatch.fnmatchcase(model_id, pattern) for pattern in row.ids):
            return row
    return None


# ---------------------------------------------------------------------------
# Checks


def check_dates(registry: Registry, today: date, findings: Findings) -> None:
    for row in registry.table:
        want_days = (row.eol - registry.as_of).days
        if row.days != str(want_days):
            findings.hard.append(
                f"{row.name}: Days to EOL reads {row.days}, but EOL {row.eol} minus the table's "
                f"'as of' date {registry.as_of} is {want_days}."
            )
        days_left = (row.eol - today).days
        if days_left <= 0:
            findings.dated.append(
                f"{row.name} (`{row.ids[0]}`): EOL {row.eol} has passed. Move the row to Removed and "
                f"set its pricing-cache Status to `EOL ({row.eol})`."
            )
        elif row.status != expected_status(row.eol, today):
            findings.dated.append(
                f"{row.name} (`{row.ids[0]}`): Status reads `{row.status}`, but {days_left} days to EOL "
                f"on {today} makes it `{expected_status(row.eol, today)}`."
            )


def status_rows(cache_text: str) -> list[tuple[str, tuple[str, ...], str]]:
    """Return (model name, model IDs, Status cell) for every row of a table with a Status column.

    A table without a Model ID column is read too; its rows carry no IDs and match by name.
    """
    out: list[tuple[str, tuple[str, ...], str]] = []
    status_col: int | None = None
    id_col: int | None = None
    for line in cache_text.split("\n"):
        if not line.startswith("|"):
            status_col = id_col = None
            continue
        cells = _cells(line)
        if "Status" in cells:
            status_col = cells.index("Status")
            id_col = cells.index("Model ID") if "Model ID" in cells else None
            continue
        if status_col is None or len(cells) <= status_col or set(cells[0]) <= set("-: "):
            continue
        ids = _ids_in(cells[id_col]) if id_col is not None and len(cells) > id_col else ()
        out.append((cells[0], ids, cells[status_col]))
    return out


def check_cache_shape(registry: Registry, cache_text: str) -> None:
    """Raise RegistryError when the cache's Status tables can no longer be read.

    `status_rows` finds a table by a header cell that reads exactly `Status`. A renamed
    header would make it skip the table, and a contradiction in that table would go
    unreported. So: at least one Status table must exist, a header that mentions status
    must read exactly `Status`, every row of a Status table must reach the Status column,
    and a table row that carries a tracked model's ID must be in a Status table.
    """
    if not status_rows(cache_text):
        raise RegistryError(f"{CACHE_REL} has no table with a Status column")
    status_col: int | None = None
    in_table = False
    for number, line in enumerate(cache_text.split("\n"), start=1):
        if not line.startswith("|"):
            status_col = None
            in_table = False
            continue
        cells = _cells(line)
        if not in_table:
            in_table = True
            status_col = cells.index("Status") if "Status" in cells else None
            renamed = [c for c in cells if "status" in c.lower() and c != "Status"]
            if status_col is None and renamed:
                raise RegistryError(
                    f"{CACHE_REL} line {number}: the column '{renamed[0]}' is not named 'Status', so its rows cannot be checked"
                )
            continue
        if set(cells[0]) <= set("-: "):
            continue
        if status_col is not None:
            if len(cells) <= status_col:
                raise RegistryError(f"{CACHE_REL} line {number}: the row for '{cells[0]}' has no Status cell")
            continue
        tracked = [i for i in _ids_in(line) if _table_row_for(i, registry) or _removed_for(i, registry)]
        if tracked:
            raise RegistryError(
                f"{CACHE_REL} line {number}: the row for '{cells[0]}' carries the tracked model ID `{tracked[0]}` "
                "in a table without a Status column"
            )


def check_pricing_cache(registry: Registry, cache_text: str, findings: Findings) -> None:
    """Every Status-table row for a tracked model must carry the registry's keyword."""
    names = {row.name.lower(): row.status for row in registry.table}
    names.update({entry.name.lower(): "eol" for entry in registry.removed})
    for name, ids, status_cell in status_rows(cache_text):
        status = status_cell.strip("`").lower()
        if status.startswith("restricted"):
            continue
        want: str | None = None
        for model_id in ids:
            row = _table_row_for(model_id, registry)
            if row:
                want = row.status
            elif _removed_for(model_id, registry):
                want = "eol"
        if want is None and not ids:
            want = names.get(name.lower())
        if want is not None and not status.startswith(want):
            findings.hard.append(
                f"{CACHE_REL}: '{name}' has Status `{status_cell}`, but the registry tracks it "
                f"as `{'EOL' if want == 'eol' else want}`."
            )


def _plugin_names(plugin_root: Path, row: PageRow, cache_text: str) -> bool:
    """True when a Status table has a row with this name, or a shared AI file other than the registry has its ID."""
    if row.name.lower() in {name.lower() for name, _, _ in status_rows(cache_text)}:
        return True
    shared = plugin_root / SHARED_AI_REL
    for path in sorted(shared.rglob("*")):
        if not path.is_file() or path.suffix not in (".md", ".json") or path.name == Path(REGISTRY_REL).name:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if any(model_id in text for model_id in row.ids):
            return True
    return False


def _replacement_for(row: PageRow, registry: Registry) -> str | None:
    """The tracked model whose replacement text names this page model, or None.

    A model the registry recommends is named by the plugin even when no other file carries
    it. The text matches by model ID, or by the model name as the page writes it, standing
    alone: `Lyra 5` is not found inside `Lyra 5.5` or `Lyra 50`.
    """
    name = re.compile(r"(?<![\w.])" + re.escape(row.name) + r"(?!\w|\.\w)", re.IGNORECASE)
    for owner, text in registry.replacements:
        if any(model_id in _ids_in(text) for model_id in row.ids) or name.search(text):
            return owner
    return None


def check_page(
    registry: Registry,
    page: list[PageRow],
    regions: tuple[str, ...],
    plugin_root: Path,
    cache_text: str,
    findings: Findings,
) -> None:
    by_id: dict[str, list[PageRow]] = {}
    for row in page:
        for model_id in row.ids:
            by_id.setdefault(model_id, []).append(row)

    def in_scope(rows: list[PageRow]) -> list[PageRow]:
        return [r for r in rows if set(r.regions) & set(regions)]

    # Tracked models: the date must match the page, and reached-EOL rows must be in Removed.
    for row in registry.table:
        page_rows = [r for pid, rows in by_id.items() for r in rows if _table_row_for(pid, registry) is row]
        if not page_rows:
            findings.notes.append(f"{row.name} (`{row.ids[0]}`) is in the registry table but not on the page.")
            continue
        scoped = in_scope(page_rows)
        if not scoped:
            findings.notes.append(
                f"{row.name} (`{row.ids[0]}`): the page lists it only outside --regions; EOL date not compared."
            )
            continue
        dates = sorted({r.eol for r in scoped})
        if row.eol not in dates:
            findings.hard.append(
                f"{row.name} (`{row.ids[0]}`): the registry says EOL {row.eol}; the page says "
                f"{', '.join(str(d) for d in dates)}."
            )
        if all(r.reached for r in scoped):
            findings.hard.append(
                f"{row.name} (`{row.ids[0]}`): the page lists it as past EOL ({dates[0]}); "
                "move the row to Removed."
            )
    for entry in registry.removed:
        page_rows = [r for pid, rows in by_id.items() for r in rows if _removed_for(pid, registry) is entry]
        scoped = in_scope(page_rows)
        if scoped and entry.eol not in {r.eol for r in scoped}:
            findings.hard.append(
                f"{entry.name}: Removed says EOL {entry.eol}; the page says "
                f"{', '.join(str(d) for d in sorted({r.eol for r in scoped}))}."
            )

    # Page models the registry does not track.
    seen: set[tuple[str, ...]] = set()
    for row in page:
        if row.ids in seen:
            continue
        seen.add(row.ids)
        if any(_table_row_for(i, registry) or _removed_for(i, registry) for i in row.ids):
            continue
        rows = [r for r in page if r.ids == row.ids]
        scoped = in_scope(rows)
        replaces = _replacement_for(row, registry)
        named = replaces is not None or _plugin_names(plugin_root, row, cache_text)
        if not scoped:
            if named:
                where = ", ".join(sorted({reg for r in rows for reg in r.regions}))
                how = f"the registry's replacement for {replaces}" if replaces else "named in the plugin"
                findings.notes.append(
                    f"{row.name} (`{row.ids[0]}`): Legacy only in {where} (EOL {rows[0].eol}); "
                    f"{how}, not checked because none of those Regions is in --regions."
                )
            continue
        if named:
            state = "past EOL" if all(r.reached for r in scoped) else "Legacy"
            if replaces:
                findings.hard.append(
                    f"{row.name} (`{row.ids[0]}`): the page lists it as {state} (EOL {scoped[0].eol}), and the "
                    f"registry recommends it as the replacement for {replaces} without a row of its own. Add it "
                    "to the Legacy/EOL table or to Removed, and choose another replacement."
                )
                continue
            findings.hard.append(
                f"{row.name} (`{row.ids[0]}`): the page lists it as {state} (EOL {scoped[0].eol}) and the "
                "plugin names it, but the registry has no row for it. Add it to the Legacy/EOL table or "
                "to Removed, and set its pricing-cache Status."
            )
        else:
            findings.notes.append(
                f"{row.name} (`{row.ids[0]}`): on the page (EOL {scoped[0].eol}), not named in the plugin."
            )


# ---------------------------------------------------------------------------
# --write-dates


def _replace_cell(line: str, index: int, value: str) -> str:
    """Replace one cell of a Markdown table row, keeping its padded width when the value fits."""
    parts = line.split("|")
    old = parts[index + 1]
    parts[index + 1] = " " + value.ljust(max(len(old) - 2, len(value))) + " "
    return "|".join(parts)


def write_dates(registry: Registry, today: date) -> str:
    lines = list(registry.lines)
    stamp = f"{today.strftime('%B')} {today.day}, {today.year}"
    lines[registry.heading_line] = lines[registry.heading_line].replace(f"(as of {registry.as_of_text})", f"(as of {stamp})")
    for row in registry.table:
        days_left = (row.eol - today).days
        line = _replace_cell(lines[row.line_no], 3, str(days_left))
        if days_left > 0:
            status = expected_status(row.eol, today)
            line = _replace_cell(line, 4, "**excluded**" if status == "excluded" else "legacy")
        lines[row.line_no] = line
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Output


def render(findings: Findings, strict_dates: bool, markdown: bool, today: date, source: str) -> str:
    failing = findings.hard + (findings.dated if strict_dates else [])
    warnings = [] if strict_dates else findings.dated
    out: list[str] = []
    if markdown:
        out.append("## Bedrock model lifecycle drift")
        out.append("")
        out.append(f"Checked `{REGISTRY_REL}` on {today} against {source}.")
        out.append("")
        for title, items in (("Needs a registry change", failing), ("Date warnings", warnings), ("Not checked or not tracked", findings.notes)):
            if items:
                out.append(f"### {title}")
                out.append("")
                out.extend(f"- {item}" for item in items)
                out.append("")
        if not failing and not warnings:
            out.append("The registry matches.")
            out.append("")
        return "\n".join(out)
    for item in failing:
        out.append(f"  ERROR: {item}")
    for item in warnings:
        out.append(f"  warning: {item}")
    for item in findings.notes:
        out.append(f"  note: {item}")
    if failing:
        out.append(f"model-lifecycle-sync: {len(failing)} finding(s) on {today} against {source}.")
    else:
        out.append(f"model-lifecycle-sync: no findings on {today} against {source}.")
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    """Run the checks. Any failure of the script itself is exit 2, so a caller never reads it as drift."""
    try:
        return _main(argv)
    except Exception as exc:  # noqa: BLE001 (fail closed: an empty report must not look like drift)
        print(f"model-lifecycle-sync: unexpected error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


def _main(argv: list[str] | None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="fetch the page and fail on any finding (default)")
    mode.add_argument("--report", action="store_true", help="same checks, Markdown output")
    mode.add_argument("--offline", action="store_true", help="skip the page; date findings warn unless --strict")
    mode.add_argument("--write-dates", action="store_true", help="recompute Days to EOL, Status and the as-of date")
    parser.add_argument("--strict", action="store_true", help="with --offline, fail on date findings")
    parser.add_argument("--page", type=Path, help="read the page HTML from this file")
    parser.add_argument("--today", type=date.fromisoformat, help="YYYY-MM-DD (default: today, UTC)")
    parser.add_argument("--regions", default=",".join(DEFAULT_REGIONS), help="comma-separated Regions to check")
    parser.add_argument("--plugin-root", type=Path, default=PLUGIN, help="plugin tree to check (tests)")
    args = parser.parse_args(argv)

    today = args.today or datetime.now(timezone.utc).date()
    regions = tuple(r.strip() for r in args.regions.split(",") if r.strip())
    registry_path = args.plugin_root / REGISTRY_REL
    cache_path = args.plugin_root / CACHE_REL
    try:
        registry = parse_registry(registry_path.read_text(encoding="utf-8"))
        cache_text = cache_path.read_text(encoding="utf-8")
        if not args.write_dates:
            check_cache_shape(registry, cache_text)
    except (OSError, RegistryError) as exc:
        print(f"model-lifecycle-sync: cannot read the registry: {exc}", file=sys.stderr)
        return 2

    if args.write_dates:
        registry_path.write_text(write_dates(registry, today), encoding="utf-8")
        print(f"model-lifecycle-sync: rewrote Days to EOL, Status and the as-of date in {REGISTRY_REL} for {today}.")
        print("Run `python3 tools/sync-vendored.py`, then `--offline --strict` to see rows that must move to Removed.")
        return 0

    findings = Findings()
    check_dates(registry, today, findings)
    check_pricing_cache(registry, cache_text, findings)
    source = "its own dates (the AWS page was not read)"
    if not args.offline:
        try:
            page = parse_page(fetch_page(args.page))
        except PageError as exc:
            print(f"model-lifecycle-sync: {exc}", file=sys.stderr)
            return 2
        check_page(registry, page, regions, args.plugin_root, cache_text, findings)
        source = f"{PAGE_URL} (Regions {', '.join(regions)})"

    strict_dates = args.strict or not args.offline
    print(render(findings, strict_dates, args.report, today, source))
    return 1 if findings.hard or (strict_dates and findings.dated) else 0


if __name__ == "__main__":
    sys.exit(main())
