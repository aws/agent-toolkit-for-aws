"""Print one batch of a saved catalog file in the script's own JSON.

Usage:
    python read_catalog.py <catalog-file> [--field candidates|excluded] [--offset N] [--limit N]
                           [--source jumpstart|bedrock] [--provider NAME] [--name TEXT] [--table]

Arguments:
    <catalog-file>  The file a catalog run wrote: the stdout of get_bedrock_candidates.py
                    redirected to a file, or the --output-file of get_catalog.py.
    --field         The list to read: `candidates` (default) or `excluded`.
    --offset        The index of the first model to print. Defaults to 0.
    --limit         The most models to print, 1 to 50. Defaults to 10, one page of
                    references/unified-catalog.md.
    --source        Keep the models with a record of this `source`.
    --provider      Keep the models with a record whose `provider` is this name, with case, spaces,
                    and punctuation ignored (`Mistral AI` matches the hub's `mistralai`).
    --name          Keep the models with a record whose `model_name` contains this text,
                    case-insensitive.
    --table         Print the page of `candidates` as a table first (see Output).

The filters narrow which models print; they never change a record. A model is kept when one of
its records matches every filter given, and all of its records print, so a model offered on both
sources still shows both hosting options under `--source`. `offset` and `total` count the
matching models, and `batch.filters` echoes the filters, so a reply can say what the page is a
page of. These are the filters references/unified-catalog.md offers after the first page; a
size or modality requirement is a `--constraint` of the catalog run, not a filter on its file.

Output: one JSON object on stdout. It holds the file's top-level fields other than
`candidates` and `excluded` (`region`, and for get_catalog.py also `hub_name`, `constraints`,
and `sources`), the records of the requested models under the chosen list's own key, and
`batch` = {field, unit, offset, limit, returned, total, filters}. In the `candidates` of a get_catalog.py
file, a model is one unique model of get_catalog.model_groups, the grouping of the compact
index, so a model offered on both sources prints its records side by side and `unit` is
`model`. Elsewhere a model is one record and `unit` is `record`. `offset`, `returned`, and
`total` count in that unit. Each record is printed unchanged, so the batch carries the
script's field names and values. A whole catalog is longer than a tool's output limit; a batch
stops before MAX_CHARS characters so it fits, and `returned` says how many models it holds.
The next batch starts at `offset + returned`. An offset past the end prints an empty list
with the total.

With --table, stdout starts with the page as a Markdown table: one row per model, up to --limit
models from --offset after the filters, under the fixed TABLE_COLUMNS. Model and Provider are the
fields of get_catalog.display_record, Modalities the input and output modalities of the records'
cards, Size and License the records' own values (each with its catalog when the two records
differ), SageMaker option the JumpStart record's `model_id` with its `fine_tunable` as yes or no,
marked fine-tune only when its Hub document says it cannot be hosted (`hostable` false), and
Bedrock option the Bedrock record's `invocation_id`. A missing value is NO_VALUE. A line with the
range the page shows follows the table, with the filters, or for an unfiltered page the file's
record count per source. Then come a blank line and the JSON object, which stops early for length
so that the whole output stays within MAX_CHARS unless the table and one model's records exceed
it. The table holds the whole page even then.

A missing or unreadable file, a file that is not a JSON object with a `candidates` list, an
offset or limit out of range, or --table with --field excluded exits 1 with one `Error:` line on
stderr. The script reads the file
only and makes no AWS call.
"""

import argparse
import json
import os
import re
import sys
from pathlib import Path

# `python -I` drops the script directory from sys.path. get_catalog.py guards its sibling imports
# the same way.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from get_catalog import display_record, model_groups, model_identities  # noqa: E402

FIELDS = ("candidates", "excluded")
SOURCES = ("jumpstart", "bedrock")
SOURCE_NAMES = {"jumpstart": "SageMaker", "bedrock": "Bedrock"}
DEFAULT_LIMIT = 10
MAX_LIMIT = 50
MAX_CHARS = 20000
TABLE_COLUMNS = (
    "#",
    "Model",
    "Provider",
    "Modalities",
    "Size",
    "License",
    "SageMaker option",
    "Fine-tunable on SageMaker",
    "Bedrock option",
)
NO_VALUE = "-"


def render(batch):
    return json.dumps(batch, ensure_ascii=False)


def models(catalog, field):
    """The records of `catalog[field]` as one list per model, and the unit that names a model."""
    if field == "candidates" and "sources" in catalog:
        return model_groups(catalog, model_identities()), "model"
    return [[record] for record in catalog.get(field, [])], "record"


def _text(record, key):
    value = record.get(key) if isinstance(record, dict) else None
    return value.casefold() if isinstance(value, str) else ""


def _provider_key(text):
    """A provider name with case, spaces, and punctuation dropped, as get_catalog groups records:
    the hub's `mistralai` and Bedrock's `Mistral AI` are one provider."""
    return re.sub(r"[^a-z0-9]+", "", text.casefold())


def matches(group, source=None, provider=None, name=None):
    """Whether one record of the model matches every filter given."""
    for record in group:
        if source and _text(record, "source") != source:
            continue
        if provider and _provider_key(_text(record, "provider")) != _provider_key(provider):
            continue
        if name and name.casefold() not in _text(record, "model_name"):
            continue
        return True
    return False


def read_batch(
    catalog,
    field="candidates",
    offset=0,
    limit=DEFAULT_LIMIT,
    max_chars=MAX_CHARS,
    source=None,
    provider=None,
    name=None,
):
    """The batch object of the models of `catalog[field]` from `offset` on, narrowed by the filters."""
    if not isinstance(catalog, dict) or not isinstance(catalog.get("candidates"), list):
        raise ValueError("The file is not a catalog: it has no candidates list")
    if field not in FIELDS:
        raise ValueError("The field is not one of: " + ", ".join(FIELDS))
    if not isinstance(catalog.get(field, []), list):
        raise ValueError("The catalog's " + field + " is not a list")
    if offset < 0:
        raise ValueError("The offset is negative")
    if not 1 <= limit <= MAX_LIMIT:
        raise ValueError(f"The limit is not between 1 and {MAX_LIMIT}")
    if source is not None and source not in SOURCES:
        raise ValueError("The source is not one of: " + ", ".join(SOURCES))
    filters = {
        key: value
        for key, value in (("source", source), ("provider", provider), ("name", name))
        if value
    }
    groups, unit = models(catalog, field)
    if filters:
        groups = [group for group in groups if matches(group, source, provider, name)]
    top = {key: value for key, value in catalog.items() if key not in FIELDS}

    def assemble(chosen):
        batch = dict(top)
        batch[field] = [record for group in chosen for record in group]
        batch["batch"] = {
            "field": field,
            "unit": unit,
            "offset": offset,
            "limit": limit,
            "returned": len(chosen),
            "total": len(groups),
            "filters": filters,
        }
        return batch

    chosen: list = []
    for group in groups[offset : offset + limit]:
        if chosen and len(render(assemble(chosen + [group]))) > max_chars:
            break
        chosen.append(group)
    return assemble(chosen)


def _distinct(values):
    """The non-empty text values in order, a value once whatever its case."""
    kept, seen = [], set()
    for value in values:
        text = " ".join(value.split()) if isinstance(value, str) else ""
        if text and text.casefold() not in seen:
            seen.add(text.casefold())
            kept.append(text)
    return kept


def _cell(value):
    text = " ".join(str(value).split())
    return text.replace("|", "\\|") if text else NO_VALUE


def _modalities(group):
    """`input, input → output` from the cards of a model's records, lowercased."""

    def side(key):
        return ", ".join(
            _distinct(
                [
                    str(value).lower()
                    for record in group
                    for value in (record.get("card") or {}).get(key) or []
                ]
            )
        )

    inputs, outputs = side("input_modalities"), side("output_modalities")
    if not inputs and not outputs:
        return NO_VALUE
    return f"{_cell(inputs)} → {_cell(outputs)}"


def _option(record, key):
    return f"`{_cell(record[key])}`" if record is not None and record.get(key) else NO_VALUE


def _per_source(key, hub, bedrock):
    """A field of the model's records: one value when they agree, else each value with its catalog,
    SageMaker first as the option columns are."""
    values = [
        (SOURCE_NAMES[source], record.get(key))
        for source, record in (("jumpstart", hub), ("bedrock", bedrock))
        if record is not None and _distinct([record.get(key)])
    ]
    if len(_distinct([value for _, value in values])) > 1:
        return _cell(" / ".join(f"{_distinct([value])[0]} ({name})" for name, value in values))
    return _cell(_distinct([value for _, value in values])[0] if values else "")


def table_row(number, group):
    """One row of TABLE_COLUMNS for one model: the values of its records, nothing derived."""
    hub = next((record for record in group if record.get("source") == "jumpstart"), None)
    bedrock = next((record for record in group if record.get("source") == "bedrock"), None)
    shown = display_record(group)
    fine_tunable = None if hub is None else hub.get("fine_tunable")
    sagemaker = _option(hub, "model_id")
    if (
        hub is not None
        and ((hub.get("card") or {}).get("hub_document") or {}).get("hostable") is False
    ):
        # A customization-only record: SageMaker fine-tunes it and has no endpoint to serve it.
        sagemaker += " (fine-tune only)" if fine_tunable else " (no SageMaker endpoint)"
    cells = [
        str(number),
        _cell(shown.get("model_name") or shown.get("model_id") or ""),
        _cell(shown.get("provider") or ""),
        _modalities(group),
        _per_source("size", hub, bedrock),
        _per_source("license", hub, bedrock),
        sagemaker,
        NO_VALUE if fine_tunable is None else ("yes" if fine_tunable else "no"),
        _option(bedrock, "invocation_id"),
    ]
    return "| " + " | ".join(cells) + " |"


def render_table(catalog, offset=0, limit=DEFAULT_LIMIT, source=None, provider=None, name=None):
    """The page of `catalog["candidates"]` as a Markdown table, then the range it shows."""
    groups, _ = models(catalog, "candidates")
    filters = {
        key: value
        for key, value in (("source", source), ("provider", provider), ("name", name))
        if value
    }
    if filters:
        groups = [group for group in groups if matches(group, source, provider, name)]
    page = groups[offset : offset + limit]
    scope = [f"on {SOURCE_NAMES[source]}"] if source else []
    scope += [f"provider {provider}"] if provider else []
    scope += [f'name containing "{name}"'] if name else []
    if not scope:
        # The unfiltered page also counts the file's records, the counts Step 3 states.
        records = [record for record in catalog["candidates"] if isinstance(record, dict)]
        counts = [
            f"{sum(record.get('source') == key for record in records)} {label}"
            for key, label in SOURCE_NAMES.items()
        ]
        scope = [f"{len(records)} records: " + ", ".join(counts)]
    if not page:
        return f"No models from row {offset + 1}: the list has {len(groups)} ({', '.join(scope)})."
    lines = ["| " + " | ".join(TABLE_COLUMNS) + " |", "|" + "---|" * len(TABLE_COLUMNS)]
    lines += [table_row(offset + index + 1, group) for index, group in enumerate(page)]
    lines += [
        "",
        f"Models {offset + 1}-{offset + len(page)} of {len(groups)} ({', '.join(scope)}).",
    ]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Print one batch of a saved catalog file.")
    parser.add_argument("catalog_file", type=Path)
    parser.add_argument("--field", choices=FIELDS, default="candidates")
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    parser.add_argument("--source", choices=SOURCES)
    parser.add_argument("--provider")
    parser.add_argument("--name")
    parser.add_argument("--table", action="store_true")
    args = parser.parse_args(argv)
    table = None
    try:
        catalog = json.loads(args.catalog_file.read_text(encoding="utf-8"))
        filters = {"source": args.source, "provider": args.provider, "name": args.name}
        batch = read_batch(catalog, args.field, args.offset, args.limit, **filters)
        if args.table:
            if args.field != "candidates":
                raise ValueError("--table prints the candidates list, not " + args.field)
            table = render_table(catalog, args.offset, args.limit, **filters)
            budget = max(1, MAX_CHARS - len(table) - 2)
            batch = read_batch(
                catalog, args.field, args.offset, args.limit, max_chars=budget, **filters
            )
    except (OSError, ValueError) as error:
        print("Error: " + " ".join(str(error).split()), file=sys.stderr)
        return 1
    if table is not None:
        print(table + "\n")
    print(render(batch))
    return 0


if __name__ == "__main__":
    sys.exit(main())
