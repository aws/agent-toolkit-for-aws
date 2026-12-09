"""Build the shortlist from one saved catalog: the assumptions it rests on, then one table per
hosting option (per token, then per hour), each with the fixed columns, the optional columns on
request, and one fixed last column, `If the base model falls short`.

Usage:
    python build_shortlist_table.py --catalog PATH
        --assume traffic=TEXT --assume language=TEXT --assume input=TEXT --assume output=TEXT
        --assume priority=TEXT [--traffic-quote TEXT]
        --why "MODEL=TEXT" | --why "MODEL:bedrock=TEXT" --why "MODEL:jumpstart=TEXT" ... (one per displayed row)
        [--column NAME ...] [--cell "MODEL:COLUMN=TEXT" ...] [--cost-basis TEXT] [--basis TEXT]
        [--source jumpstart|bedrock] [--format markdown|json] [--references-dir PATH]
        [--cut-file PATH] [--named MODEL ...]
        MODEL [MODEL ...]

Arguments:
    --catalog      The full catalog JSON that get_catalog.py wrote with --output-file.
    MODEL          The exact `model_name` of a compact index entry, or a catalog `model_id` or
                   Bedrock `invocation_id`. Two choices that name one model give one row. A
                   name that two models share is refused; pass an id instead.
    --assume       Repeatable `key=text`. The keys priority, language, input, output, and
                   traffic are required; other keys may be added. The block prints before the
                   table, in that order with the other keys last, whatever order the keys were
                   given in, and ends with "Correct me if any of these are off." Each text is what
                   the agent assumed or the user said, in plain words ("accuracy, assumed: you
                   did not say what to optimize for", "English, none stated", "text", "text",
                   "not stated"). Only what changes the shortlist belongs here; who uses the app
                   is not a key. Traffic is the user's words or `not stated`, never a figure the
                   agent made up (--traffic-quote).
    --traffic-quote  What the user said about their traffic, in their words: their message, the
                   option they picked, or the use-case spec's Traffic field. Without it, the
                   traffic assumption starts with `not stated` and holds no number. With it,
                   every number in the traffic assumption is one the quote holds, and a rate
                   (a number per minute, hour, day, month) is there only when the quote states
                   one in the same unit. Printed nowhere.
    --why          Repeatable `MODEL:bedrock=text` or `MODEL:jumpstart=text`, one per displayed
                   row, cut models and models the user named (--named) alike. A model with one
                   displayed row, the no-hosting-option table included, takes `MODEL=text`. A
                   model with two displayed rows refuses an unqualified `MODEL=text`. Each
                   rationale is one short sentence giving the overall reason the model was
                   selected for this user (the cheapest per-token option, the one model you can
                   fine-tune, the only open-weights model that reads images). A cut model's
                   `dimension` (and `route_dimensions` for its other row) is the basis of that
                   reason, not its text: it is the script's internal reasoning, which the user
                   never sees (model-selection/overview.md Step 3B). A per-hour row's text that says "per-token" or
                   "Bedrock", or a per-token row's that says "per-hour", "hourly", "instance",
                   "endpoint", "hosted", "SageMaker" or "JumpStart", is refused (ROUTE_WORDS):
                   a row's reason is true of its own table. Two rows with the same text are
                   refused. A public benchmark never
                   appears here, and neither does the provider as the reason ("the strongest
                   Amazon model"): who built a model is not a dimension the user chose on.
                   A rationale never references the model's size (a parameter count, "small",
                   "largest"), and mechanism phrases ("through a SageMaker recipe") add nothing
                   to it (model-selection/overview.md Step 3B).
    --column       Repeatable. An optional column from OPTIONAL_COLUMNS: latency, throughput,
                   input_modality, output_modality, license, smallest_instance. Add one only
                   when it bears on what the user said matters. A fixed column (cost among
                   them) and any other name are errors: no provider, languages, price per
                   training recipe, benchmark, or public-score column exists. Fine-tuning is
                   part of the fixed last column.
    --cell         Repeatable `MODEL:COLUMN=text` for the cells the catalog does not hold:
                   bedrock_cost (the Estimated cost of the model's row in the per-token table),
                   jumpstart_cost (its row in the per-hour table), latency, throughput, and
                   smallest_instance (per-hour table only). A cost for a hosting option the
                   model does not have is refused. A row without a value shows `unknown`, and without a cost shows
                   `not priced`. license, input_modality, and output_modality come from the
                   catalog and take no --cell.
    --cost-basis   Required with a cost cell, and refused without one: the token figures, the
                   volume or "not stated", the workload, the per-hour instance types, and the
                   price source the cells were computed from
                   ("1,500 tokens in and 30 out per article; 20,000 articles a month;
                   summarize workload; ml.g6e.2xlarge; AWS Price List, us-west-2"). Printed
                   as a footnote. A bedrock_cost with a dollar amount is the cost per unit of
                   the user's work ("about $0.004 per recipe"), and a jumpstart_cost with one
                   gives the hourly price ("$13.12 an hour per ml.g6e.12xlarge"), with, at the
                   user's volume, the estimated cost per unit ("about $0.002 per recipe at your
                   volume on 1 instance, estimated"). A total over a day, week, month, or year
                   (a period word after a dollar amount), a price per token, and a multiple of
                   training recipes are refused. A cell with no amount ("no published price")
                   needs no cost per unit or hourly price.
    --unit         Required with a cost cell that has a dollar amount: the user's unit of work,
                   a singular noun as pricing's --unit takes it (recipe, article, support ticket;
                   request when the use case names none). Each such cost is "per <unit>".
    --basis        Goes with a latency, throughput, or smallest_instance cell, and is refused
                   without one: the measurement or the document each such cell was read from
                   ("p50 of a 200-request run on ml.g5.2xlarge, 2026-11-04; smallest instance
                   from the Hub document"). Printed as a footnote. A figure the agent remembers
                   has no basis and gets no cell: the row shows `unknown`.
    --source       The hosting preference the user stated: only that hosting option's table is
                   shown, and a model with no record of that source is an error. With
                   `jumpstart`, the last column keeps the prompt optimization entry for a
                   hostable hub record alone (that workflow also takes a SageMaker endpoint),
                   and drops it for a Bedrock-only model, the route the user set aside.
    --format       markdown (default) prints the assumptions line, the tables, and the
                   footnotes for the chat reply. json prints {assumptions, tables, footnotes,
                   warnings}: each of `tables` holds `route` (bedrock, jumpstart, or null),
                   `heading`, `columns` ({key, label} in display order), and `rows` (one object
                   per model keyed by column key), the shape a host table component takes.
    --cut-file     The cut rank_by_proximity.py wrote for this catalog. Every MODEL must be in it,
                   or named by the user with --named; a cut written for another hub, region, or set
                   of constraints is refused. Each cut model's `dimension` is the basis of its --why.
                   Its `priority` sets the order of the rows (Tables, below).
    --named        Repeatable. A model the user named (a candidate, a swap, an addition). With no
                   --cut-file, every MODEL must be named.
    --references-dir  The model-selection `references/` directory (benchmarks/model-ids.md,
                   benchmarks/public-scores.md). Defaults to the one next to this script.

Removed versions. rank_by_proximity.py removes a version of a model for another version of that
model, on either route: an older version for a newer one, or a version that a pinned model holds
back. The cut file lists the removed record in `superseded`. The script removes that record from
the catalog before it groups the records, so the record is no hosting option of its model. A
model that stays on its other route has a row in that table alone. A record that --named names
stays. A MODEL that names a removed record alone is an error, and the error names the version
that stayed.

Size ceiling. rank_by_proximity.py --max-parameters leaves off the per-hour records over the size
ceiling that the user stated, and the cut file lists them in `size_ceiling.removed`. The script
gives such a record no per-hour row, so a model on the two routes shows in the per-token table
alone. The record stays in the catalog, so that row keeps the Hub facts of its model (its license).
A record that --named names keeps its row. A MODEL that names such a record alone is an error.

Tables. One per hosting option, in this order, each shown only when a shortlisted model has that
option: `Pay per token (Bedrock)`, then `Pay per hour (SageMaker)`. A model with both
options has a row in each, since each table's cost is its own option's. Rows follow the cut file's
order, whatever order the models were named in (a model named with --named and not in the cut
follows them, in the order given), except that the per-hour table lists the rows with a `Fine-tune`
entry first, then the rest, each group in that order: fine-tuning runs on the per-hour route, so
that table leads with the models it can train. With a cut file whose `priority` is `cost` (the
--priority of the rank_by_proximity.py run that wrote it), the cost cells order each of these two
tables instead, low to high. The key is the first dollar amount of the cell, then the second (the
cost per unit of the user's work, or the hourly price, comes first; a per-hour cell's cost per
unit is its second amount). The script refuses a priced cell
that does not give that price first, because its row would stand at a wrong place. A row with no
amount in its cost cell follows the priced rows. Equal amounts, and the rows with no amount, keep
the cut's order.
The per-hour table keeps its two groups, and the cost order applies in each. A prioritized row of
the cut is in the cost order too: its cost cell sets its place in the table, and its place in the
cut does not. Another priority, or no cut file, moves no row for its cost. The SageMaker option counts
only when the hub record is hostable (hub_model_facts.py); a customization-only hub record with no
Bedrock record has no hosting option for the base model, so it goes in a last table headed
`Fine-tune first (no base-model hosting option)`, which has no cost column. That table keeps the
cut's order. rank_by_proximity.py leaves such a record off its cut, so the table shows a model the
user named. A per-hour row whose default inference instance is p5-class (P5_CLASS: ml.p5 and every
later family) gets a footnote saying that capacity may be unavailable without a reservation, with a
link to SageMaker training plans for endpoints (capacity_notes).
Columns. Fixed, always first in each table: `Model`, `Why it's here`, `Estimated cost` (the --cell
bedrock_cost or jumpstart_cost of that table, else `not priced`). Then the optional columns, in
OPTIONAL_COLUMNS order; `Smallest instance` only in the per-hour table. One fixed last column in
every table: `If the base model falls short`.

`If the base model falls short` names the ways this workflow can improve the model after the
baseline run, from the row's route and the catalog facts. A Bedrock row has a fine-tuning entry
only when its hub record is customization-only, since no per-hour row carries it then; that entry
ends `on SageMaker`, the route the fine-tuning runs on. In a per-hour, no-hosting-option, or such
a per-token row, the catalog record's `fine_tunable` is the answer
(unified-catalog.md: the Hub document field, else the hub's customization tag). A `true` record
reads `Fine-tune (<techniques>)`, the techniques from the Hub document
`SupportedCustomizationTechniques` list, else the hub's recipe keywords, in upper case, in the
order SFT, DPO, RLVR, RLAIF. A `true` record with no technique name reads `Fine-tune (techniques
unknown)`. A `false` record and a model with no hub record have no fine-tuning entry: the hub says
no, and this workflow fine-tunes hub records alone. `Prompt optimization` appears when the prompt
optimization workflow can call the model: through a Bedrock record, or on a SageMaker endpoint of
a hub record whose document says it is hostable. A hub record whose document read failed keeps
the entry, because `hostable` is then unknown, not false, and the read error prints as a catalog
warning. Under `--source jumpstart` the entry stays for a hostable hub record alone. `none through
this workflow` appears when nothing applies. The cell never says that a model cannot be
fine-tuned anywhere. A provider can offer customization outside this workflow. `License` is the
record's Hub license (the hub keyword, or the document `License` field for a keyword-capped
model), else the Bedrock record's license (bedrock-model-facts.md), else `unknown`. `Input` and
`Output` read a Bedrock record's API modalities and show `unknown` for a hub-only model.

No benchmark column exists, and no public score appears anywhere in the output: the script refuses
a --why, --cell, --assume, --cost-basis, or --basis text that names a public benchmark, and checks
the finished table once more. A benchmark is named by the phrases leaderboard, arena, and public
score, and by the title of any board the use-case map names (a `Family: Task` title also by its
family alone), however the words are joined; the titles are read from the board files, so a board
is covered once its key is in references/use-case-benchmarks.md. It also refuses one of those texts
that says JumpStart outside a link: the customer reads the hub catalog as SageMaker, and the
headings say so. A model's name or license passes as the catalog gives it.

A model whose records share one id-map row is one model. Other records group by display identity,
as get_catalog.py groups the compact index. The script reads files only and makes no AWS call. A
bad name or id, a missing assumption or rationale, a traffic figure the quote does not hold, a
disallowed column, a per-token cost, a per-token total with no rate to multiply, a cost for a hosting
option the model does not have, a compact index in place of the full catalog, or an unreadable table
exits 1 with one `Error:` line on stderr.

Dependencies: get_catalog.py, hub_model_facts.py, and shortlist_tables.py next to this script.
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from get_catalog import BEDROCK, JUMPSTART, SOURCES, display_record, model_groups  # noqa: E402
from hub_model_facts import hostable, validated_facts  # noqa: E402
from shortlist_tables import benchmark_name_pattern, load_tables  # noqa: E402

FIXED_COLUMNS = (
    ("model", "Model"),
    ("why", "Why it's here"),
    ("cost", "Estimated cost"),
)
# One table per hosting option, the per-token one first. A per-token cost and an hourly price do not
# compare in one column, so each option gets its own table; a model with both has a row in each.
ROUTE_TABLES = (
    (BEDROCK, "Pay per token (Bedrock)"),
    (JUMPSTART, "Pay per hour (SageMaker)"),
)
# A customization-only hub record: a recipe fine-tunes it, and no instance hosts the base model.
NO_ROUTE_HEADING = "Fine-tune first (no base-model hosting option)"
# The --cell column that fills the `Estimated cost` cell of a model's row in each hosting option's table.
COST_CELLS = {BEDROCK: "bedrock_cost", JUMPSTART: "jumpstart_cost"}
# The priority of a cut (rank_by_proximity.py --priority) that puts each hosting option's table in
# the order of its cost cells.
COST_PRIORITY = "cost"
# One dollar amount of a cost cell: "$0.0019", "$ 13.12", "$1,105.95".
COST_AMOUNT = re.compile(r"\$\s?(\d[\d,]*(?:\.\d+)?)")
# The words that follow the first dollar amount of a priced cost cell when that amount orders its
# table. With a cost priority, that amount is the cost per unit of the user's work (per-token table)
# or the hourly price (per-hour table).
COST_KEY_UNITS = {
    BEDROCK: re.compile(r"[\s(]*(?:per|a|an|each)\s", re.IGNORECASE),
    JUMPSTART: re.compile(r"[\s(]*an hour\b", re.IGNORECASE),
}
# The table of each hosting option, and the written form of the price that orders it (check_cost_key).
COST_KEY_FORMS = {
    BEDROCK: ("per-token", 'cost per unit first, written as "$<n> per <unit>"'),
    JUMPSTART: ("per-hour", 'hourly price first, written as "$<n> an hour"'),
}
OPTIONAL_COLUMNS = (
    ("latency", "Latency"),
    ("throughput", "Throughput"),
    ("input_modality", "Input"),
    ("output_modality", "Output"),
    ("license", "License"),
    ("smallest_instance", "Smallest instance"),
)
FIXED_LABELS = dict(FIXED_COLUMNS)
# The last column of every table: what this workflow can do when the baseline is not enough.
NEXT_STEPS_COLUMN = ("next_steps", "If the base model falls short")
OPTIONAL_LABELS = dict(OPTIONAL_COLUMNS)
TECHNIQUE_ORDER = ("SFT", "DPO", "RLVR", "RLAIF")
FINE_TUNE_LABEL = "Fine-tune"
# The per-token row of a customization-only hub record names where its fine-tuning runs: the row's
# route is Bedrock, and this workflow fine-tunes on SageMaker.
ON_SAGEMAKER = " on SageMaker"
TECHNIQUES_UNKNOWN = "techniques unknown"
PROMPT_OPTIMIZATION_LABEL = "Prompt optimization"
NO_NEXT_STEP = "none through this workflow"
AGENT_CELLS = ("bedrock_cost", "jumpstart_cost", "latency", "throughput", "smallest_instance")
# A latency, throughput, or smallest-instance cell is a measurement or a Hub fact, never a figure
# the agent remembers. --basis names where each one was read, as --cost-basis does for a cost.
SOURCED_CELLS = ("latency", "throughput", "smallest_instance")
# The block shows these keys in this order, whatever order --assume gave them in, then any other key
# in the order given. The priority comes first because it orders the shortlist. Traffic comes last
# because it only prices the cost column.
REQUIRED_ASSUMPTIONS = ("priority", "language", "input", "output", "traffic")
CONFIRM_LINE = "Correct me if any of these are off."
NOT_PRICED = "not priced"
# Traffic is the user's words or `not stated`: a figure the agent made up reads, in the block, as
# something the user said. A number is a run of digits ("1,000" and "1000" are one number).
NOT_STATED = "not stated"
NUMBER_PATTERN = re.compile(r"\d[\d,]*(?:\.\d+)?")
# A rate: a number, then within the same clause (no `;`, sentence end, or line break between) a
# time unit it is counted over ("20 requests a minute", "50 req/min"), or a count of units after
# per or every ("one article every 10 minutes"). A deadline is not a rate: "live in a month".
RATE_UNIT = r"(?:second|minute|hour|day|week|month|year)"
TRAFFIC_RATE_PATTERN = re.compile(
    r"\d[^;.!?\n]*?(?:(?<!\bin )(?<!\bwithin )\b(?:per|a|an|each|every)\s+" + RATE_UNIT + r"\b"
    r"|/\s?(?:s|sec|min|h|hr|hour|day|d|wk|week|mo|month|yr|year)\b"
    r"|\b(?:hourly|daily|weekly|monthly|yearly|annually|rpm|rps|qps|tps)\b)"
    r"|\b(?:per|each|every)\s+\d[\d,]*(?:\.\d+)?\s*" + RATE_UNIT + r"s\b",
    re.IGNORECASE,
)
# The time unit a rate is counted over, from the word it ends with: "a minute", "/min" and "rpm"
# are one unit, so a rate the user gave per day cannot reach the table per minute.
RATE_UNIT_WORDS = {
    "second": "second",
    "sec": "second",
    "s": "second",
    "rps": "second",
    "qps": "second",
    "tps": "second",
    "minute": "minute",
    "min": "minute",
    "rpm": "minute",
    "hour": "hour",
    "hr": "hour",
    "h": "hour",
    "hourly": "hour",
    "day": "day",
    "d": "day",
    "daily": "day",
    "week": "week",
    "wk": "week",
    "weekly": "week",
    "month": "month",
    "mo": "month",
    "monthly": "month",
    "year": "year",
    "yr": "year",
    "yearly": "year",
    "annually": "year",
}
RATE_UNIT_TOKEN = re.compile(
    r"\b(" + "|".join(sorted(RATE_UNIT_WORDS, key=len, reverse=True)) + r")s?\b", re.IGNORECASE
)
# A cost total over a period, which no cost cell shows. An hour is the per-hour price's own unit,
# so it is not a period here.
PERIOD_TOTAL_PATTERN = re.compile(
    r"\b(?:a|an|per|each|every)\s+(?:day|week|month|year)\b|/\s?(?:day|wk|week|mo|month|yr|year)\b"
    r"|\b(?:daily|weekly|monthly|yearly|annual(?:ly)?)\b",
    re.IGNORECASE,
)
# How the user pays on each route, as the route count names it.
PAYMENT_OPTIONS = (
    (BEDROCK, "per token"),
    (JUMPSTART, "per hour"),
)
UNKNOWN = "unknown"
NOT_HOSTABLE = "the hub record is customization-only (no inference instance type), so SageMaker hosting is not offered"
# A per-hour row whose default SageMaker instance is p5-class gets a footnote: that capacity may be
# unavailable without a reservation, as runs of a 200B+ model on p5en showed in us-west-2. P5_CLASS is
# ml.p5 and every later family (p5e, p5en, p6, and a two-digit family such as p10). Which families lack
# on-demand capacity changes over time and differs by region and account, so this list is a judgment
# to revisit. A SageMaker training plan reserves capacity for an endpoint (CAPACITY_RESERVATION_DOCS).
P5_CLASS = re.compile(r"^ml\.p(?:[5-9]|\d{2,})", re.IGNORECASE)
CAPACITY_RESERVATION_DOCS = "https://docs.aws.amazon.com/sagemaker/latest/dg/training-plan-utilization-for-inference-endpoints.html"
P5_CLASS_NOTE = (
    "its default SageMaker instance, {instance}, is p5-class and may have no capacity without a capacity "
    "reservation (SageMaker training plans: " + CAPACITY_RESERVATION_DOCS + ")"
)
# A public benchmark never reaches the customer table, from a cell or from the agent's text.
PUBLIC_SCORE_PATTERN = re.compile(r"leaderboard|arena|public score", re.IGNORECASE)
# The customer reads the hub catalog as SageMaker. `jumpstart` is the scripts' and the records' name
# for it (`--source jumpstart`, `source: jumpstart`), and no text of the agent's names it. The word
# alone: "jumpstarts" is English. A link may hold it (a hub EULA URL), and so may a record or a
# command shown as it is written (`"source": "jumpstart"`, `--source jumpstart`): those are data,
# not a name the customer reads.
CATALOG_NAME_PATTERN = re.compile(r"\bjump\s?start\b", re.IGNORECASE)
LINK_PATTERN = re.compile(r"\b(?:https?|s3)://\S+", re.IGNORECASE)
RECORD_SOURCE_PATTERN = re.compile(
    r"""(?:["']?source["']?\s*[:=]\s*|--source[\s=])["']?jumpstart["']?""", re.IGNORECASE
)
# The name the customer reads for each source, in a catalog error line.
SOURCE_NAMES = {JUMPSTART: "SageMaker", BEDROCK: "Bedrock"}
# A rationale names why the model fits the user, never its maker: a provider's name next to a
# superlative or a possessive ("strongest Amazon model", "Anthropic's latest", "AWS's own") is
# the provider as the reason.
# Providers every catalog is likely to carry, kept as a floor under the catalog's own list.
KNOWN_PROVIDER_WORDS = frozenset(
    {
        "amazon",
        "aws",
        "anthropic",
        "openai",
        "google",
        "meta",
        "mistral",
        "cohere",
        "deepseek",
        "nvidia",
        "qwen",
        "alibaba",
        "xai",
        "writer",
        "ai21",
        "stability",
    }
)
# A superlative or a possessive beside a provider's name: the provider as the reason.
IDENTITY_WORDS = (
    r"(own|latest|newest|best|strongest|flagship|top|premier|first-party|in-house|native)"
)
# Provider words that are also ordinary words of a rationale; alone they name no provider.
COMMON_WORDS = frozenset(
    {"ai", "inc", "labs", "lab", "the", "and", "of", "model", "models", "team"}
)
# Provider names that are also everyday words of a rationale ("top writer on the board", "best
# stability under load", "best meta reasoning score") name the provider only capitalized, as a
# proper noun.
EVERYDAY_PROVIDER_WORDS = frozenset({"writer", "stability", "meta"})


def provider_words(catalog):
    """The words of every `provider` in the catalog (Mistral AI gives mistral; xAI gives xai), plus the
    known floor, so a provider the catalog adds later is caught without an edit here."""
    words = set(KNOWN_PROVIDER_WORDS)
    for record in catalog.get("candidates", []) if isinstance(catalog, dict) else []:
        provider = record.get("provider") if isinstance(record, dict) else None
        if isinstance(provider, str):
            parts = re.sub(r"[^a-z0-9]+", " ", provider.lower()).split()
            words.update(word for word in parts if len(word) > 1 and word not in COMMON_WORDS)
            if len(parts) > 1:
                words.add(" ".join(parts))  # the whole name too: "Mistral AI's latest"
    return words


def provider_identity_pattern(catalog=None):
    """The regex that catches a rationale naming its provider as the reason, built from the catalog's providers."""
    words = provider_words(catalog or {})

    def alternation(names):
        return "|".join(sorted((re.escape(name) for name in names), key=len, reverse=True))

    names = alternation(words - EVERYDAY_PROVIDER_WORDS)
    proper_nouns = [word.capitalize() for word in words & EVERYDAY_PROVIDER_WORDS]
    if proper_nouns:
        names += "|(?-i:" + alternation(proper_nouns) + ")"
    # A provider word stands alone: a hyphenated continuation ("meta-learning", "google-style") is
    # another word, which `\b` alone would not tell apart.
    alone_before, alone_after = r"(?<![\w-])", r"(?![\w-])"
    return re.compile(
        alone_before + r"(" + names + r")" + alone_after + r"(['’]s)?\s+" + IDENTITY_WORDS + r"\b"
        r"|\b" + IDENTITY_WORDS + r"\s+" + alone_before + r"(" + names + r")" + alone_after,
        re.IGNORECASE,
    )


# A cost cell is never a multiple of the SageMaker training recipes a model offers; a multiple is
# caught by its sign.
RECIPE_MULTIPLE_PATTERN = re.compile(
    r"(training|fine-?tuning|sagemaker) recipes?|[×*]|\bx ?\d", re.IGNORECASE
)
# A cost is per unit of the user's work in every cell (--unit), so the rows compare in the unit the
# user counts; a price per token is refused.
TOKEN_PRICE = re.compile(
    r"\bper (?:1 ?[KM]|1,000(?:,000)?|million|thousand|\d[\d,]*|a|one)? ?tokens?\b|\bper [KM]\b|\beach token\b"
    r"|/ ?(?:1 ?)?[KM]\b|/ ?token\b|\btokens? (?:in|out)\b",
    re.IGNORECASE,
)
HOURLY = re.compile(r"\ban hour\b", re.IGNORECASE)
REFERENCES_DIRECTORY = Path(__file__).resolve().parent.parent / "references"


@dataclass(frozen=True)
class RationaleContext:
    lookup: dict
    labels: dict
    routes: dict
    identity_pattern: re.Pattern
    cut_dimensions: dict
    groups: list
    benchmarks: re.Pattern | None = None


@dataclass(frozen=True)
class RowInputs:
    route: str | None
    columns: list
    why: str
    cells: dict


def validate_record(record):
    if not isinstance(record, dict) or record.get("source") not in SOURCES:
        raise ValueError("A catalog record has no known source")
    if not isinstance(record.get("model_id"), str) or not record["model_id"]:
        raise ValueError("A catalog record has no model id")
    for field in ("model_name", "provider", "license", "invocation_id"):
        if record.get(field) is not None and not isinstance(record[field], str):
            raise ValueError("A catalog record has an invalid " + field)
    if record.get("fine_tunable") is not None and not isinstance(record["fine_tunable"], bool):
        raise ValueError("A catalog record has an invalid fine_tunable")
    if not isinstance(record.get("card"), dict):
        raise ValueError("A catalog record has no card")
    recipes = record["card"].get("recipes")
    if recipes is not None and (
        not isinstance(recipes, list) or not all(isinstance(item, str) for item in recipes)
    ):
        raise ValueError("A catalog record has an invalid recipes")
    facts = record["card"].get("hub_document")
    if facts is None:
        return
    if not isinstance(facts, dict):
        raise ValueError("A catalog record has an invalid hub_document")
    validated_facts(
        facts.get("customization_techniques"),
        facts.get("quality_benchmarks"),
        facts.get("hostable"),
    )


def validate_catalog(catalog):
    if not isinstance(catalog, dict) or not isinstance(catalog.get("candidates"), list):
        raise ValueError("Use the full catalog written with --output-file, not the compact index")
    if not isinstance(catalog.get("sources"), dict):
        raise ValueError("The catalog has no source results")
    identities = set()
    for record in catalog["candidates"]:
        validate_record(record)
        identity = record["source"], record["model_id"]
        if identity in identities:
            raise ValueError("The catalog has a duplicate model id: " + record["model_id"])
        identities.add(identity)


def group_lookup(groups):
    """{exact model name or id: set of group indexes}. An id names one group; a name can name two."""
    lookup: Dict[Any, Any] = {}
    for index, records in enumerate(groups):
        for record in records:
            for key in (record["model_id"], record.get("invocation_id"), record.get("model_name")):
                if key:
                    lookup.setdefault(key, set()).add(index)
    return lookup


def resolve_choice(lookup, choice):
    matches = lookup.get(choice, set())
    if not matches:
        raise ValueError("No catalog record has the name or id: " + choice)
    if len(matches) > 1:
        raise ValueError("Two models share the name, so pass a model id instead: " + choice)
    return next(iter(matches))


def select_groups(groups, choices):
    """The group indexes the exact names or ids name, in first-named order, one per model."""
    lookup = group_lookup(groups)
    selected = []
    for choice in choices:
        index = resolve_choice(lookup, choice)
        if index not in selected:
            selected.append(index)
    return selected, lookup


def hub_facts(record):
    """The readable Hub facts of a JumpStart record, or an empty object."""
    if record is None:
        return {}
    facts = record["card"].get("hub_document") or {}
    return {} if facts.get("read_error") else facts


def hub_record_of(records):
    return next((record for record in records if record["source"] == JUMPSTART), None)


def bedrock_record_of(records):
    return next((record for record in records if record["source"] == BEDROCK), None)


def model_label(records):
    display = display_record(records)
    return display.get("model_name") or display["model_id"]


def hosting_options(records, facts):
    """The sources that can serve the model: a hub record counts only when its document says so. A
    hub record over the user's size ceiling (OVER_CEILING) does not count, because the user hosts no
    model of that size."""
    options = {record["source"] for record in records}
    if JUMPSTART in options and (
        hostable(facts) is False or any(record.get(OVER_CEILING) for record in records)
    ):
        options.discard(JUMPSTART)
    return options


def shown_routes(records, source):
    """The routes whose tables show the model: its hosting options, or the one `source` names."""
    options = hosting_options(records, hub_facts(hub_record_of(records)))
    if source is not None and source not in options:
        raise ValueError("The model has no " + source + " hosting option: " + model_label(records))
    return {source} if source is not None else options


def technique_names(techniques):
    """The recipe techniques in upper case and in TECHNIQUE_ORDER, then any other technique in the
    hub's own spelling, in name order."""
    names = {str(technique) for technique in techniques}
    upper = {name.upper() for name in names}
    known = [name for name in TECHNIQUE_ORDER if name in upper]
    return known + sorted(name for name in names if name.upper() not in TECHNIQUE_ORDER)


def fine_tunable_first(members, groups):
    """The per-hour table's rows: the models with a fine-tuning entry, then the rest, each group in
    the order given (the cut's, or the cost order of cost_ordered)."""

    def tunable(index):
        hub_record = hub_record_of(groups[index])
        return fine_tuning_entry(hub_record, hub_facts(hub_record)) is not None

    return [index for index in members if tunable(index)] + [
        index for index in members if not tunable(index)
    ]


def cost_amounts(cell):
    """The dollar amounts of a cost cell as numbers, in the cell's order: the cost per unit, or the
    hourly price, comes first. A cell with no amount (`not priced`, `no published
    price`) gives an empty tuple."""
    return tuple(float(amount.replace(",", "")) for amount in COST_AMOUNT.findall(cell or ""))


def cost_ordered(members, cell_map, column):
    """The rows of one table in the order of their cost cells (`column` of `cell_map`), low to high:
    by the first dollar amount of the cell, then the second. A row with no amount follows the priced
    rows. Equal amounts, and the rows with no amount, keep the order given (the sort is stable)."""

    def key(index):
        amounts = cost_amounts(cell_map.get(index, {}).get(column))
        return not amounts, amounts[:2]

    return sorted(members, key=key)


def check_cost_key(text, model, route):
    """Refuse a priced cost cell of `route` whose first dollar amount is not written as the price that
    orders its table (COST_KEY_UNITS). With a cost priority, that amount sets the place of the row
    (cost_ordered), so a different amount first would move the row with no error. A cell with no
    amount passes."""
    first = COST_AMOUNT.search(text)
    if first is None or COST_KEY_UNITS[route].match(text, first.end()):
        return
    table, form = COST_KEY_FORMS[route]
    raise ValueError(
        "The "
        + table
        + " cost cell of "
        + model
        + " does not give its "
        + form
        + ". A cost priority orders the rows by the first amount: "
        + text
    )


def check_cost_keys(route_tables):
    """check_cost_key for each row of each hosting option's table. The table of no hosting option has
    no cost cell."""
    for table in route_tables:
        if table["route"] is None:
            continue
        for row in table["rows"]:
            check_cost_key(row["cost"], row["model"], table["route"])


def fine_tuning_entry(hub_record, facts):
    """The fine-tuning entry of the next-steps cell. The record's `fine_tunable` (the Hub field,
    else the hub's customization tag) decides whether the entry exists. The Hub field, else the
    hub's recipe keywords, names the techniques. None for a `false` record and for a model with no
    hub record, because this workflow fine-tunes hub records alone."""
    if hub_record is None or not hub_record.get("fine_tunable"):
        return None
    techniques = (
        facts.get("customization_techniques") or hub_record.get("card", {}).get("recipes") or []
    )
    if techniques:
        return FINE_TUNE_LABEL + " (" + ", ".join(technique_names(techniques)) + ")"
    return FINE_TUNE_LABEL + " (" + TECHNIQUES_UNKNOWN + ")"


def next_steps_cell(records, route):
    """What this workflow can do after the baseline run, for the row of one route. The fine-tuning
    entry appears in a per-hour or no-hosting-option row of a fine-tunable hub record, and in the
    per-token row of one whose hub record is customization-only (Nova): that model has no per-hour
    row to carry it, and the entry says where the fine-tuning runs. The prompt optimization entry
    appears for a Bedrock record or a hostable hub record on that route."""
    hub_record = hub_record_of(records)
    facts = hub_facts(hub_record)
    entries = []
    if route == BEDROCK:
        fine_tuning = fine_tuning_entry(hub_record, facts) if hostable(facts) is False else None
        fine_tuning = fine_tuning + ON_SAGEMAKER if fine_tuning is not None else None
    else:
        fine_tuning = fine_tuning_entry(hub_record, facts)
    if fine_tuning is not None:
        entries.append(fine_tuning)
    if _prompt_optimization_target(records, facts, route):
        entries.append(PROMPT_OPTIMIZATION_LABEL)
    return "; ".join(entries) or NO_NEXT_STEP


def _prompt_optimization_target(records, facts, source):
    """Whether prompt optimization can call the model: through Bedrock, else on a SageMaker endpoint
    of a hostable hub record (`../prompt-optimization/overview.md` § `[MODEL_ID]`)."""
    if bedrock_record_of(records) is not None and source != JUMPSTART:
        return True
    return hub_record_of(records) is not None and hostable(facts) is not False


def license_cell(records):
    """The hub record's Hub license, else the Bedrock record's license, else `unknown`. No static
    table stands in for the Hub value."""
    hub_record = hub_record_of(records)
    if hub_record is not None and hub_record.get("license"):
        return hub_record["license"]
    bedrock_record = bedrock_record_of(records) or {}
    return bedrock_record.get("license") or UNKNOWN


def modality_cell(records, field):
    """The Bedrock API modalities of the model, lower case; `unknown` for a hub-only model."""
    bedrock = bedrock_record_of(records)
    values = (bedrock or {}).get("card", {}).get(field) or []
    return ", ".join(str(value).lower() for value in values) or UNKNOWN


def check_customer_text(text, what, agents_own=True, benchmarks=None):
    """A text that reaches the customer table must be non-empty and name no public benchmark. A text
    of the agent's own (every one but the user's traffic quote) never names a benchmark board either
    (`benchmarks`, the pattern of the boards' titles), nor calls the hub catalog JumpStart: the
    scores order the table and stay out of it, and the customer reads SageMaker. A catalog value (a
    model's name, its license) is not checked, since the agent cannot change it."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError(what + " is empty")
    if PUBLIC_SCORE_PATTERN.search(text):
        raise ValueError(
            what + " names a public benchmark score, which never appears in the table: " + text
        )
    if agents_own:
        named = benchmarks.search(text) if benchmarks else None
        if named:
            raise ValueError(
                what
                + " names a benchmark ("
                + named.group(0)
                + "), which never appears in the table; "
                "say what the model does well for the user instead: " + text
            )
        if names_catalog(text):
            raise ValueError(
                what
                + " says JumpStart; the customer reads the hub catalog as SageMaker, so say SageMaker: "
                + text
            )
    return text.strip()


def names_catalog(text):
    """Whether a text calls the hub catalog JumpStart outside a link and a record's or a command's
    `source` value."""
    return bool(
        CATALOG_NAME_PATTERN.search(RECORD_SOURCE_PATTERN.sub("", LINK_PATTERN.sub("", text)))
    )


def check_cost_text(text, model):
    if RECIPE_MULTIPLE_PATTERN.search(text):
        raise ValueError(
            "The cost cell of "
            + model
            + " multiplies a price by training recipes or a count: "
            + text
        )
    if TOKEN_PRICE.search(text):
        raise ValueError(
            "The cost cell of "
            + model
            + " gives a price per token; give the cost per unit of the user's "
            "work (--unit) instead: " + text
        )
    return text


def numbers_in(text):
    """The numbers of `text`, thousands separators dropped."""
    return {number.replace(",", "") for number in NUMBER_PATTERN.findall(text)}


def rate_units(text):
    """The time units the rates of `text` are counted over: {"minute"} for "20 requests a minute"."""
    units = set()
    for rate in TRAFFIC_RATE_PATTERN.finditer(text):
        words = RATE_UNIT_TOKEN.findall(rate.group(0))
        if words:
            units.add(RATE_UNIT_WORDS[words[-1].lower()])
    return units


def check_traffic(text, quote):
    """The traffic assumption is the user's words, or `not stated` with no figure in it."""
    if quote is None:
        if not text.casefold().startswith(NOT_STATED) or NUMBER_PATTERN.search(text):
            raise ValueError(
                "The traffic assumption is not the user's figure: write traffic=not stated, or pass what the "
                "user said about their traffic as --traffic-quote: " + text
            )
        return
    quote = check_customer_text(quote, "--traffic-quote", agents_own=False)
    unquoted = sorted(numbers_in(text) - numbers_in(quote))
    if unquoted:
        raise ValueError(
            "The traffic assumption has a number the user did not say ("
            + ", ".join(unquoted)
            + "); "
            "state their figure in their words, or write traffic=not stated: " + text
        )
    if TRAFFIC_RATE_PATTERN.search(text) and not TRAFFIC_RATE_PATTERN.search(quote):
        raise ValueError(
            "The traffic assumption states a rate the user did not give; state what they said, or write "
            "traffic=not stated: " + text
        )
    other_units = sorted(rate_units(text) - rate_units(quote))
    if other_units:
        raise ValueError(
            "The traffic assumption counts a rate per "
            + ", ".join(other_units)
            + ", and the user's rate is per "
            + (", ".join(sorted(rate_units(quote))) or "nothing")
            + "; state their rate in their unit: "
            + text
        )


def per_unit_pattern(unit):
    """`per recipe`, `a recipe`, `each recipe` (or `recipes`) for --unit recipe."""
    return re.compile(
        r"\b(?:per|a|an|each)\s+" + re.escape(unit.strip()) + r"(?:e?s)?\b", re.IGNORECASE
    )


def check_cost_units(text, model, route, unit=None):
    """A cost is per unit of the user's work (per-token table), or the hourly price with, at a stated
    volume, the cost per unit (per-hour table), never a total over a period. A cell with no dollar
    amount (`no published price`) passes."""
    # A period counts only within 60 characters after an amount, so a unit named for one, later in
    # the cell ("too slow at its measured speed for one daily report"), is not a total.
    if any(
        PERIOD_TOTAL_PATTERN.search(text[amount.start() : amount.start() + 60])
        for amount in re.finditer(r"\$\s?\d", text)
    ):
        raise ValueError(
            "The cost cell of " + model + " is a total over a period; give the cost per unit "
            "or per hour instead: " + text
        )
    if "$" not in text:
        return
    if not unit or not unit.strip():
        raise ValueError(
            "--unit is required with a cost cell: the user's unit of work (recipe, article, request)"
        )
    per_unit = per_unit_pattern(unit)
    if route == BEDROCK and not per_unit.search(text):
        raise ValueError(
            "The per-token cost cell of " + model + " gives no cost per " + unit + ": " + text
        )
    if route == JUMPSTART:
        if not HOURLY.search(text):
            raise ValueError(
                "The per-hour cost cell of "
                + model
                + ' gives no hourly price written as "$<n> an hour": '
                + text
            )
        if len(re.findall(r"\$\s?\d", text)) > 1 and not per_unit.search(text):
            raise ValueError(
                "The per-hour cost cell of "
                + model
                + " gives an estimate that is not per "
                + unit
                + ": "
                + text
            )


def parse_pairs(items, what):
    """{left: right} from `left=right` strings; a repeated left is an error."""
    pairs = {}
    for item in items or []:
        left, sep, right = item.partition("=")
        if not sep or not left.strip():
            raise ValueError(what + " must be written as NAME=TEXT: " + item)
        if left.strip() in pairs:
            raise ValueError(what + " is given twice: " + left.strip())
        pairs[left.strip()] = right.strip()
    return pairs


def parse_assumptions(items, benchmarks=None):
    assumptions = parse_pairs(items, "--assume")
    missing = [key for key in REQUIRED_ASSUMPTIONS if not assumptions.get(key)]
    if missing:
        raise ValueError(
            "--assume is missing: " + ", ".join(missing) + " (each is stated before a shortlist)"
        )
    return {
        key: check_customer_text(text, "The assumption " + key, benchmarks=benchmarks)
        for key, text in assumptions.items()
    }


def shown_assumptions(assumptions):
    """The block's entries: the REQUIRED_ASSUMPTIONS keys in that order, then the other keys in the
    order given."""
    order = list(REQUIRED_ASSUMPTIONS) + [
        key for key in assumptions if key not in REQUIRED_ASSUMPTIONS
    ]
    return [{"key": key, "text": assumptions[key]} for key in order if key in assumptions]


def parse_columns(names):
    for name in names or []:
        if name in FIXED_LABELS:
            raise ValueError(
                "The " + name + " column is fixed and always shown; drop --column " + name
            )
        if name == "payment":
            raise ValueError(
                "How the user pays is each table's heading, not a column; drop --column payment"
            )
        if name not in OPTIONAL_LABELS:
            raise ValueError(
                "No column named "
                + name
                + ". The optional columns are: "
                + ", ".join(OPTIONAL_LABELS)
                + ". Provider, languages, price per training recipe, and benchmark or public-score columns do not exist, "
                + "and fine-tuning is part of the fixed last column."
            )
    return [key for key, _label in OPTIONAL_COLUMNS if key in set(names or [])]


def shortlisted(lookup, selected, model, what):
    index = resolve_choice(lookup, model)
    if index not in selected:
        raise ValueError(what + " names a model that is not on the shortlist: " + model)
    return index


def parse_cells(items, lookup, selected, columns, benchmarks=None):
    """{group index: {column: text}} from `MODEL:COLUMN=text` strings, shortlisted models only."""
    cells: Dict[Any, Any] = {}
    for item in items or []:
        target, sep, text = item.partition("=")
        model, colon, column = target.rpartition(":")
        if not sep or not colon or not model.strip() or not column.strip():
            raise ValueError("--cell must be written as MODEL:COLUMN=TEXT: " + item)
        model, column = model.strip(), column.strip()
        if column == "cost":
            raise ValueError(
                "Each hosting option has its own table, so name the cost's table: --cell MODEL:bedrock_cost= for the "
                "per-token table, --cell MODEL:jumpstart_cost= for the per-hour table: " + item
            )
        if column not in AGENT_CELLS:
            raise ValueError("--cell sets only " + ", ".join(AGENT_CELLS) + ", not " + column)
        if column not in COST_CELLS.values() and column not in columns:
            raise ValueError("--cell names a column that is not shown; add --column " + column)
        text = check_customer_text(
            text, "The " + column + " cell of " + model, benchmarks=benchmarks
        )
        if column in COST_CELLS.values():
            text = check_cost_text(text, model)
        index = shortlisted(lookup, selected, model, "--cell")
        if column in cells.get(index, {}):
            raise ValueError("--cell is given twice for " + model + ":" + column)
        cells.setdefault(index, {})[column] = text
    return cells


# The words that tie a rationale to one table. A row's reason is true of its own table: a
# per-hour row never says "among the per-token options", and a per-token row never names an
# instance or an endpoint.
ROUTE_WORDS = {
    BEDROCK: re.compile(r"per[- ]token|\bbedrock\b", re.IGNORECASE),
    JUMPSTART: re.compile(
        r"per[- ]hour|\bhourly\b|\bjumpstart\b|\bsagemaker\b|\bendpoints?\b|\binstances?\b|\bhosted\b",
        re.IGNORECASE,
    ),
}


def check_route_words(text, row, labels):
    """A row's reason never names the other table, whatever else it says: a per-hour row's text that
    says per-token or Bedrock, and a per-token row's that says per-hour, hourly, instance, endpoint,
    hosted, SageMaker or JumpStart, is refused (ROUTE_WORDS)."""
    index, route = row
    other = {BEDROCK: JUMPSTART, JUMPSTART: BEDROCK}.get(route)
    if other is None or not ROUTE_WORDS[other].search(text):
        return
    options = dict(PAYMENT_OPTIONS)
    raise ValueError(
        "The rationale of "
        + labels[index]
        + "'s "
        + options[route].replace(" ", "-")
        + " row names the "
        + options[other].replace(" ", "-")
        + " table; give that row a reason that is true in its own table: "
        + text
    )


def rationale_row(context, target):
    """The (model group, route) that a `--why` target names.

    An exact catalog name or id is checked first, so a Bedrock id such as `qwen.qwen3-32b-v1:0`
    never splits at its own colon. The route suffix applies when the target is not a catalog name.
    """
    if target not in context.lookup:
        model, colon, route = target.rpartition(":")
        if colon and model in context.lookup:
            if route not in SOURCES:
                raise ValueError(
                    "--why names no route of the tables; write MODEL:bedrock=TEXT or MODEL:jumpstart=TEXT, not "
                    + target
                )
            index = shortlisted(context.lookup, context.routes, model, "--why")
            if route not in context.routes[index]:
                raise ValueError("--why names a route that is not shown: " + target)
            return index, route
    index = shortlisted(context.lookup, context.routes, target, "--why")
    routes = context.routes[index] or {None}
    if len(routes) != 1:
        raise ValueError(
            "--why is ambiguous for "
            + target
            + ": the model has two rows, so pass MODEL:bedrock=TEXT and MODEL:jumpstart=TEXT"
        )
    return index, next(iter(routes))


def parse_rationales(items, context):
    """Map each displayed (model group, route) to one distinct rationale, every one a --why.

    Each rationale says why the model fits the user's use case or stated criteria. A cut model's
    `dimension` (`context.cut_dimensions`, {model id: tag}) is the basis of the reason for the row of
    the route the cut ranked, and the missing-rationale error names it to the agent, but the tag is
    never shown in the table: it is the script's internal reasoning."""
    basis = cut_rows(context)
    rationales = {}
    seen = {}
    for target, text in parse_pairs(items, "--why").items():
        row = rationale_row(context, target)
        if row in rationales:
            raise ValueError("--why is given twice for the same displayed row: " + target)
        text = check_customer_text(
            text, "The rationale of " + target, benchmarks=context.benchmarks
        )
        if context.identity_pattern.search(text):
            raise ValueError(
                "The rationale of "
                + target
                + " names its provider as the reason. Say why it fits the user "
                "(price, modality, license, fine-tuning, what its card says it does): " + text
            )
        key = rationale_key(text)
        if key in seen:
            raise ValueError("Two rows share one rationale. Name what sets each apart: " + text)
        check_route_words(text, row, context.labels)
        seen[key] = row
        rationales[row] = text
    missing = [
        context.labels[index]
        + " ("
        + (route or "no hosting route")
        + ("; basis: " + basis[index, route] if (index, route) in basis else "")
        + ")"
        for index, routes in context.routes.items()
        for route in sorted(routes or {None}, key=lambda value: value or "")
        if (index, route) not in rationales
    ]
    if missing:
        raise ValueError(
            "--why is missing for: " + ", ".join(missing) + " (one rationale per displayed row)"
        )
    return rationales


def rationale_key(text):
    """The text of a rationale with its case and spacing folded, the key two rows must not share."""
    return " ".join(text.casefold().split())


def cut_route(records, model_id, routes):
    """The displayed route of the record a cut id names: the source of the record that carries the
    id, or None when the tables hide that route."""
    sources = {record["source"] for record in records if model_id in record_keys(record)}
    shown = [route for route in routes if route in sources]
    return shown[0] if len(shown) == 1 else None


def cut_rows(context):
    """{(group index, route): tag} for the cut models the tables show: the basis of each row's reason."""
    tagged: Dict[Any, Any] = {}
    for model_id, tag in context.cut_dimensions.items():
        for index in context.lookup.get(model_id, set()):
            if index not in context.routes:
                continue
            route = cut_route(context.groups[index], model_id, context.routes[index])
            if route is None:
                continue
            if (index, route) in tagged and tagged[index, route] != tag:
                raise ValueError(
                    "The cut file tags one model with two dimensions: "
                    + tagged[index, route]
                    + ", "
                    + tag
                )
            tagged[index, route] = tag
    return tagged


SOURCED_CELL_WORDS = {
    "latency": "Latency",
    "throughput": "Throughput",
    "smallest_instance": "Smallest instance",
}


def sourced_columns(cell_map):
    """The latency, throughput, and smallest_instance columns with a cell, in SOURCED_CELLS order."""
    present = {column for row_cells in cell_map.values() for column in row_cells}
    return [column for column in SOURCED_CELLS if column in present]


def sourced_cells_label(cell_map):
    """The --basis footnote names the sourced columns the table shows: `Latency cells`, `Latency and
    smallest instance cells`, `Latency, throughput, and smallest instance cells`."""
    words = [SOURCED_CELL_WORDS[column] for column in sourced_columns(cell_map)]
    words = [words[0]] + [word.lower() for word in words[1:]]
    if len(words) == 1:
        return words[0] + " cells"
    if len(words) == 2:
        return words[0] + " and " + words[1] + " cells"
    return ", ".join(words[:-1]) + ", and " + words[-1] + " cells"


def check_sourced_cells(cell_map, basis):
    """A latency, throughput, or smallest-instance cell and --basis come together or not at all."""
    sourced = sourced_columns(cell_map)
    if sourced and not basis:
        raise ValueError(
            "--basis is necessary with a "
            + ", ".join(sourced)
            + " cell: the measurement or the document the "
            "figure was read from. A figure from memory gets no cell. The row shows unknown"
        )
    if basis and not sourced:
        raise ValueError(
            "--basis describes the latency, throughput, and smallest_instance cells, and no row has one. Drop --basis or add the cells"
        )


def table_columns(route, columns):
    """The (key, label) columns of one route's table: the fixed ones, then the optional ones asked
    for, then the last column. The table of no route has no cost, and only the per-hour table has a
    smallest instance."""
    fixed = [(key, label) for key, label in FIXED_COLUMNS if key != "cost" or route is not None]
    optional = [
        (key, OPTIONAL_LABELS[key])
        for key in columns
        if key != "smallest_instance" or route == JUMPSTART
    ]
    return fixed + optional + [NEXT_STEPS_COLUMN]


def check_cells_fit_routes(cells, routes, label):
    """A cost or a smallest instance only for a route whose table shows the model."""
    for route, column in COST_CELLS.items():
        if column in cells and route not in routes:
            way = dict(PAYMENT_OPTIONS)[route]
            raise ValueError(
                "--cell "
                + column
                + " is the cost in the "
                + way.replace(" ", "-")
                + " table, and "
                + label
                + " has no "
                + way
                + " option there; drop the cell"
            )
    if "smallest_instance" in cells and JUMPSTART not in routes:
        raise ValueError(
            "Smallest instance applies to a per-hour option, and " + label + " has none"
        )


def build_row(records, inputs, unit=None):
    row = {"model": model_label(records), "why": inputs.why}
    if inputs.route is not None:
        cost = inputs.cells.get(COST_CELLS[inputs.route])
        if cost is not None:
            check_cost_units(cost, row["model"], inputs.route, unit)
        row["cost"] = cost if cost is not None else NOT_PRICED
    catalog_cells = {
        "license": lambda: license_cell(records),
        "input_modality": lambda: modality_cell(records, "input_modalities"),
        "output_modality": lambda: modality_cell(records, "output_modalities"),
    }
    for column in inputs.columns:
        row[column] = (
            catalog_cells[column]()
            if column in catalog_cells
            else inputs.cells.get(column, UNKNOWN)
        )
    row[NEXT_STEPS_COLUMN[0]] = next_steps_cell(records, inputs.route)
    return row


def table_warnings(catalog, groups):
    warnings = [
        SOURCE_NAMES.get(source, source) + ": " + str(result["error"])
        for source, result in catalog["sources"].items()
        if isinstance(result, dict) and result.get("error")
    ]
    for records in groups:
        for record in records:
            facts = record["card"].get("hub_document") or {}
            if facts.get("read_error"):
                warnings.append(record["model_id"] + ": " + str(facts["read_error"]))
    return warnings


def capacity_notes(groups, selected, routes):
    """One footnote per model with a per-hour row whose hub record's default inference instance is
    p5-class (P5_CLASS), naming the model as the row does."""
    notes = []
    for index in selected:
        instance = hub_facts(hub_record_of(groups[index])).get("default_inference_instance_type")
        if JUMPSTART in routes[index] and isinstance(instance, str) and P5_CLASS.match(instance):
            notes.append(
                model_label(groups[index]) + ": " + P5_CLASS_NOTE.format(instance=instance)
            )
    return notes


def hosting_notes(groups):
    """One footnote per customization-only hub record, naming the model as the row does."""
    return [
        model_label(records) + ": " + NOT_HOSTABLE
        for records in groups
        if any(
            record["source"] == JUMPSTART and hub_facts(record).get("hostable") is False
            for record in records
        )
    ]


def route_count(option_sets, source=None):
    """One sentence with the number of models per hosting route, for the reply to quote."""
    count = f"{len(option_sets)} model{'s' if len(option_sets) != 1 else ''}"
    if source is not None:
        return count + ", all " + dict(PAYMENT_OPTIONS)[source] + "."
    on_hour = sum(1 for options in option_sets if options == {JUMPSTART})
    on_token = sum(1 for options in option_sets if options == {BEDROCK})
    on_both = sum(1 for options in option_sets if options == {JUMPSTART, BEDROCK})
    no_route = sum(1 for options in option_sets if not options)
    sentence = f"{count}: {on_hour} per hour only, {on_token} per token only, {on_both} either way"
    if no_route:
        sentence += f", {no_route} with no base-model hosting option"
    return sentence + "."


# The row cells the agent writes: the reason and its --cell values. A model's name, its license, its
# modalities, and the next-steps entry are the catalog's, and a benchmark word in them is not a leak.
AGENT_ROW_KEYS = ("why",) + AGENT_CELLS + ("cost",)


def assert_no_public_score(table, benchmarks=None):
    """The hard rule: nothing the customer sees names a public benchmark score, and no text the agent
    wrote names a board: a heading, a column label, an assumption, a reason, a cell it filled. The
    footnotes are left out of the board check: the two the agent writes (--cost-basis, --basis) were
    checked as they came in, and the others quote the catalog (a customization-only model's name).
    """
    agents = [entry["text"] for entry in table["assumptions"]]
    catalogs = list(table["footnotes"])
    for part in table["tables"]:
        agents += [part["heading"]] + [column["label"] for column in part["columns"]]
        for row in part["rows"]:
            agents += [text for key, text in row.items() if key in AGENT_ROW_KEYS]
            catalogs += [text for key, text in row.items() if key not in AGENT_ROW_KEYS]
    for text in agents + catalogs:
        if PUBLIC_SCORE_PATTERN.search(text):
            raise ValueError("A public benchmark score reached the table: " + text)
    for text in agents:
        named = benchmarks.search(text) if benchmarks else None
        if named:
            raise ValueError("A benchmark name reached the table (" + named.group(0) + "): " + text)


@dataclass(frozen=True)
class VersionRemovals:
    """A catalog after the version removals of a cut file. `catalog` is the catalog without the
    removed records. `replacements` has one key for each name or id that a removed record alone
    carries. The value is the name of the version that stayed, or None when the cut file gives none.
    """

    catalog: dict
    replacements: dict


# The key that mark_over_ceiling() sets on a per-hour record over the user's size ceiling.
# hosting_options() reads it. get_catalog.py writes no such key.
OVER_CEILING = "over_size_ceiling"


@dataclass(frozen=True)
class CeilingMarks:
    """A catalog after the size ceiling of a cut file. `catalog` is the catalog with a mark
    (OVER_CEILING) on each per-hour record over the ceiling. `sizes` has one key for each name or id
    that such a record alone carries. The value is the size that put the record over the ceiling, or
    None when the cut file gives none."""

    catalog: dict
    sizes: dict


@dataclass(frozen=True)
class ListedRecords:
    """The records that one list of the cut file holds: records that rank_by_proximity.py left off
    its pool. `details` is {(source, model id): the text of one field of the entry, or None}. `named`
    holds the names and ids that --named gave. A record that one of them names counts as not
    listed, because the user asked for that model."""

    details: dict
    named: frozenset

    def lists(self, record):
        """Whether the list holds `record` and --named does not name it."""
        return (record["source"], record["model_id"]) in self.details and not record_keys(
            record
        ) & self.named

    def without(self, catalog):
        """The catalog without the listed records."""
        return {
            **catalog,
            "candidates": [record for record in catalog["candidates"] if not self.lists(record)],
        }

    def marked(self, catalog, key):
        """The catalog with `key` set on a copy of each listed record. The catalog given is not changed."""
        return {
            **catalog,
            "candidates": [
                {**record, key: True} if self.lists(record) else record
                for record in catalog["candidates"]
            ],
        }

    def lone_keys(self, catalog):
        """{name or id that a listed record alone carries: the detail of that record}. A name that
        another record carries too still names a model of the tables."""
        other_keys = {
            key for record in self.without(catalog)["candidates"] for key in record_keys(record)
        }
        listed = {
            key: self.details[record["source"], record["model_id"]]
            for record in catalog["candidates"]
            if self.lists(record)
            for key in record_keys(record)
        }
        return {key: detail for key, detail in listed.items() if key not in other_keys}


def listed_details(entries, field):
    """{(source, model id): the entry's `field` text, or None} of one list of the cut file whose
    entries name records that rank_by_proximity.py removed. A value that is no list, and an entry
    that is no object with a source and a model id, name no record."""
    if not isinstance(entries, list):
        return {}
    details = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source, model_id, text = entry.get("source"), entry.get("model_id"), entry.get(field)
        if isinstance(source, str) and isinstance(model_id, str):
            details[source, model_id] = text if isinstance(text, str) and text else None
    return details


def superseded_records(cut_file):
    """{(source, model id): name of the version that stayed, or None} of the cut file's `superseded`
    list. The list holds the records that rank_by_proximity.py removed for another version of the
    model, on either route. No cut file, no list, and an entry that is no object with a source and a
    model id remove nothing."""
    if cut_file is None:
        return {}
    cut = json.loads(Path(cut_file).read_text(encoding="utf-8"))
    return listed_details(cut.get("superseded") if isinstance(cut, dict) else None, "superseded_by")


def over_ceiling_records(cut_file):
    """{(source, model id): the size that put the record over the ceiling, or None} of the cut file's
    `size_ceiling.removed` list. The list holds the per-hour records that rank_by_proximity.py
    --max-parameters left off as over the size ceiling the user stated. No cut file, no ceiling, no
    list, and an entry that is no object with a source and a model id name no record. The ceiling
    applies to the per-hour records alone, so an entry of the per-token source names none either."""
    if cut_file is None:
        return {}
    cut = json.loads(Path(cut_file).read_text(encoding="utf-8"))
    ceiling = cut.get("size_ceiling") if isinstance(cut, dict) else None
    listed = listed_details(ceiling.get("removed") if isinstance(ceiling, dict) else None, "size")
    return {identity: size for identity, size in listed.items() if identity[0] == JUMPSTART}


def remove_superseded(catalog, cut_file, named):
    """The catalog without the records that the cut file lists as superseded (superseded_records).
    A model then has a hosting option only where the ranker kept its record. A record that --named
    names stays: the user asked for that model."""
    listed = ListedRecords(superseded_records(cut_file), frozenset(named))
    return VersionRemovals(listed.without(catalog), listed.lone_keys(catalog))


def mark_over_ceiling(catalog, cut_file, named):
    """The catalog with a mark (OVER_CEILING) on each per-hour record that the cut file lists as
    over the size ceiling (over_ceiling_records). The ceiling is the user's answer about the models
    they host, so a marked record is no per-hour option (hosting_options). The record stays in the
    catalog. A model on the two routes thus keeps the Hub facts of its per-token row. A record that
    --named names gets no mark: the user asked for that model."""
    listed = ListedRecords(over_ceiling_records(cut_file), frozenset(named))
    return CeilingMarks(listed.marked(catalog, OVER_CEILING), listed.lone_keys(catalog))


# What the agent passes in place of a MODEL that names a record that the ranker removed.
PASS_A_CUT_MODEL = (
    "Pass the cut's model id or model name, or --named for a model that the user asked for"
)


def check_choices_stayed(choices, replacements):
    """Refuse a MODEL that names a removed record alone (VersionRemovals.replacements). The error
    names the version that stayed. That version is not always the newer one: a pinned model holds
    back a newer version too. The error of resolve_choice names no cause for such a MODEL."""
    removed = next((choice for choice in choices if choice in replacements), None)
    if removed is None:
        return
    kept = replacements[removed]
    raise ValueError(
        removed
        + " names a record that rank_by_proximity.py removed for "
        + (kept + ", " if kept else "")
        + "another version of that model (the cut file's `superseded` list). "
        + PASS_A_CUT_MODEL
    )


def check_choices_fit(choices, sizes):
    """Refuse a MODEL that names a record over the size ceiling alone (CeilingMarks.sizes). The
    error of resolve_choice names no cause for such a MODEL."""
    removed = next((choice for choice in choices if choice in sizes), None)
    if removed is None:
        return
    size = sizes[removed]
    raise ValueError(
        removed
        + " names a per-hour record that rank_by_proximity.py left off as over the user's size ceiling"
        + (" (" + size + ")" if size else "")
        + " (the cut file's `size_ceiling` list). "
        + PASS_A_CUT_MODEL
    )


def allowed_models(catalog, cut_file, named):
    """The names and ids the table can show, and the cut's dimension per model id: the ranked cut for
    this catalog, plus the models the user named. The shortlist comes from rank_by_proximity.py,
    never from the agent's memory, and so does the basis of each cut model's rationale."""
    if cut_file is None and not named:
        raise ValueError(
            "--cut-file is required: pass the cut rank_by_proximity.py wrote, or --named for each model the user named"
        )
    allowed = set(named)
    dimensions = {}
    if cut_file is not None:
        cut = json.loads(Path(cut_file).read_text(encoding="utf-8"))
        models = cut.get("models") if isinstance(cut, dict) else None
        if not isinstance(models, list) or not all(isinstance(model, dict) for model in models):
            raise ValueError(
                "The cut file is not a cut: pass the file rank_by_proximity.py --cut-file wrote"
            )
        for key in ("hub_name", "region", "constraints"):
            if cut.get(key) != catalog.get(key):
                raise ValueError(
                    "The cut file was written for another catalog (its "
                    + key
                    + " differs); run rank_by_proximity.py on this catalog"
                )
        allowed |= {model["model_id"] for model in models if model.get("model_id")}
        dimensions = {
            model["model_id"]: model["dimension"]
            for model in models
            if model.get("model_id")
            and isinstance(model.get("dimension"), str)
            and model["dimension"].strip()
        }
    return allowed, dimensions


def cut_order(cut_file):
    """The model ids of the cut file, in the cut's order, or [] without one. The table lists the cut's
    models in this order whatever order the command named them in, so each table starts from the
    order rank_by_proximity.py chose. build_table says which rows then move."""
    if cut_file is None:
        return []
    cut = json.loads(Path(cut_file).read_text(encoding="utf-8"))
    return [
        model["model_id"]
        for model in (cut.get("models") or [])
        if isinstance(model, dict) and model.get("model_id")
    ]


def cut_priority(cut_file):
    """The priority that ordered the cut: the `priority` of the cut file (the --priority of the
    rank_by_proximity.py run that wrote it), or None without a cut file or without that field."""
    if cut_file is None:
        return None
    cut = json.loads(Path(cut_file).read_text(encoding="utf-8"))
    priority = cut.get("priority")
    return priority if isinstance(priority, str) else None


def record_keys(record):
    return {
        key
        for key in (record["model_id"], record.get("invocation_id"), record.get("model_name"))
        if key
    }


def build_table(
    catalog,
    choices,
    tables,
    assumptions,
    rationales,
    columns=(),
    cells=(),
    cost_basis=None,
    source=None,
    allowed=None,
    traffic_quote=None,
    basis=None,
    cut_dimensions=None,
    order=(),
    priority=None,
    unit=None,
):
    """The table object. `assumptions` is the parsed --assume mapping, `columns` the parsed
    --column keys; `rationales` and `cells` are the raw --why and --cell strings, `traffic_quote`
    the user's words about their traffic, or None, `basis` the source of the latency,
    throughput, and smallest-instance cells, or None, and `cut_dimensions` the
    {model id: dimension} of the cut file, the basis of each cut row's --why, which the
    missing-rationale error names, and `order` the cut file's model ids in its order (cut_order),
    which orders the chosen models; a model the user named and the cut does not hold follows them,
    in the order given. `priority` is the cut file's priority (cut_priority), or None. With
    COST_PRIORITY, each hosting option's table is in the order of its cost cells (cost_ordered).
    Each priced cell must then give the price that orders its table first (check_cost_keys)."""
    validate_catalog(catalog)
    traffic = assumptions.get("traffic") or ""
    check_traffic(traffic, traffic_quote)
    columns = parse_columns(columns)
    groups = model_groups(catalog, tables.identities)
    selected, lookup = select_groups(groups, choices)
    if order:
        position = {model_id: rank for rank, model_id in enumerate(order)}
        selected.sort(
            key=lambda index: min(
                (
                    position[key]
                    for record in groups[index]
                    for key in record_keys(record)
                    if key in position
                ),
                default=len(position),
            )
        )
    chosen = [groups[index] for index in selected]
    labels = {index: model_label(groups[index]) for index in selected}
    if allowed is not None:
        outside = [
            labels[index]
            for index in selected
            if not any(record_keys(record) & allowed for record in groups[index])
        ]
        if outside:
            raise ValueError(
                ", ".join(outside)
                + (" is" if len(outside) == 1 else " are")
                + " not in the ranked cut and not named by the "
                "user; the shortlist is the cut rank_by_proximity.py wrote (--cut-file). Pass --named only for a model the user asked for"
            )
    routes = {index: shown_routes(groups[index], source) for index in selected}
    benchmarks = benchmark_name_pattern(tables.boards)
    rationale_context = RationaleContext(
        lookup,
        labels,
        routes,
        provider_identity_pattern(catalog),
        cut_dimensions or {},
        groups,
        benchmarks,
    )
    whys = parse_rationales(rationales, rationale_context)
    cell_map = parse_cells(cells, lookup, selected, columns, benchmarks)
    priced = any(
        column in row_cells for row_cells in cell_map.values() for column in COST_CELLS.values()
    )
    if priced and not cost_basis:
        raise ValueError(
            "--cost-basis is required with a cost cell: the token figures, the volume or not stated, the "
            "workload, the per-hour instance types, and the price source"
        )
    if cost_basis and not priced:
        # The footnote describes the cost cells; with none, it would describe costs the tables do not show.
        raise ValueError(
            "--cost-basis describes the cost cells, and no row has one; drop --cost-basis or add the cost cells"
        )
    check_sourced_cells(cell_map, basis)
    for index in selected:
        check_cells_fit_routes(cell_map.get(index, {}), routes[index], labels[index])
    # The models of each table in the order they were chosen (the cut's order). With a cost priority,
    # the cost cells order each hosting option's table instead (cost_ordered). The per-hour table
    # then lists the rows this workflow can fine-tune first, each group in the order it has.
    # Fine-tuning runs on the per-hour route, so that table leads with the models it can train. A
    # model with no hosting route still shows, in a last table of its own, in the cut's order.
    parts = [
        (route, heading, [index for index in selected if route in routes[index]])
        for route, heading in ROUTE_TABLES
    ]
    if priority == COST_PRIORITY:
        parts = [
            (route, heading, cost_ordered(members, cell_map, COST_CELLS[route]))
            for route, heading, members in parts
        ]
    parts = [
        (route, heading, fine_tunable_first(members, groups) if route == JUMPSTART else members)
        for route, heading, members in parts
    ]
    parts.append((None, NO_ROUTE_HEADING, [index for index in selected if not routes[index]]))  # type: ignore[arg-type]
    route_tables = []
    for route, heading, members in parts:
        if not members:
            continue
        shown = table_columns(route, columns)
        rows = [
            build_row(
                groups[index],
                RowInputs(route, columns, whys[index, route], cell_map.get(index, {})),
                unit,
            )
            for index in members
        ]
        route_tables.append(
            {
                "route": route,
                "heading": heading,
                "columns": [{"key": key, "label": label} for key, label in shown],
                "rows": [{key: row[key] for key, _label in shown} for row in rows],
            }
        )
    if priority == COST_PRIORITY:
        check_cost_keys(route_tables)
    option_sets = [
        hosting_options(records, hub_facts(hub_record_of(records))) for records in chosen
    ]
    footnotes = (
        [route_count(option_sets, source)]
        + hosting_notes(chosen)
        + capacity_notes(groups, selected, routes)
    )
    if cost_basis:
        footnotes.append(
            "Estimated cost assumes "
            + check_customer_text(cost_basis, "--cost-basis", benchmarks=benchmarks)
            + ". Tell us if your usage differs."
        )
    if basis:
        footnotes.append(
            sourced_cells_label(cell_map)
            + " read from "
            + check_customer_text(basis, "--basis", benchmarks=benchmarks)
            + "."
        )
    table = {
        "assumptions": shown_assumptions(assumptions),
        "tables": route_tables,
        "footnotes": footnotes,
        "warnings": table_warnings(catalog, chosen),
    }
    assert_no_public_score(table, benchmarks)
    return table


def markdown_cell(value):
    """One table cell: HTML and Markdown characters escaped."""
    text = html.escape(value, quote=False).replace("\r", " ").replace("\n", " ")
    return re.sub(r"([\\`*_|\[\]])", r"\\\1", text)


def render_assumptions(table):
    return (
        "Assumptions: "
        + "; ".join(entry["key"] + ": " + entry["text"] for entry in table["assumptions"])
        + ". "
        + CONFIRM_LINE
    )


def render_markdown(table):
    lines = [render_assumptions(table)]
    for part in table["tables"]:
        headers = [column["label"] for column in part["columns"]]
        lines += [
            "",
            "**" + part["heading"] + "**",
            "",
            "| " + " | ".join(headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        for row in part["rows"]:
            lines.append(
                "| "
                + " | ".join(markdown_cell(row[column["key"]]) for column in part["columns"])
                + " |"
            )
    lines.extend("\n" + note for note in table["footnotes"])
    lines.extend("\nCatalog error: " + markdown_cell(warning) for warning in table["warnings"])
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build the shortlist table.")
    parser.add_argument("--catalog", type=Path, required=True)
    parser.add_argument("--references-dir", type=Path, default=REFERENCES_DIRECTORY)
    parser.add_argument("--assume", action="append", default=[], metavar="KEY=TEXT")
    parser.add_argument("--why", action="append", default=[], metavar="MODEL[:ROUTE]=TEXT")
    parser.add_argument("--column", action="append", default=[], metavar="NAME")
    parser.add_argument("--cell", action="append", default=[], metavar="MODEL:COLUMN=TEXT")
    parser.add_argument("--cost-basis")
    parser.add_argument("--basis")
    parser.add_argument("--traffic-quote")
    parser.add_argument("--unit")
    parser.add_argument("--source", choices=SOURCES)
    parser.add_argument("--format", choices=("markdown", "json"), default="markdown")
    parser.add_argument("--cut-file", type=Path)
    parser.add_argument("--named", action="append", default=[], metavar="MODEL")
    parser.add_argument("models", nargs="+", metavar="MODEL")
    args = parser.parse_args(argv)
    try:
        catalog = json.loads(args.catalog.read_text(encoding="utf-8"))
        validate_catalog(catalog)  # before the cut-file check reads the catalog's keys
        tables = load_tables(args.references_dir)
        assumptions = parse_assumptions(args.assume, benchmark_name_pattern(tables.boards))
        columns = parse_columns(args.column)
        allowed, cut_dimensions = allowed_models(catalog, args.cut_file, args.named)
        removals = remove_superseded(catalog, args.cut_file, args.named)
        check_choices_stayed(args.models, removals.replacements)
        fitting = mark_over_ceiling(removals.catalog, args.cut_file, args.named)
        check_choices_fit(args.models, fitting.sizes)
        table = build_table(
            fitting.catalog,
            args.models,
            tables,
            assumptions=assumptions,
            rationales=args.why,
            columns=columns,
            cells=args.cell,
            cost_basis=args.cost_basis,
            source=args.source,
            allowed=allowed,
            traffic_quote=args.traffic_quote,
            basis=args.basis,
            cut_dimensions=cut_dimensions,
            order=cut_order(args.cut_file),
            priority=cut_priority(args.cut_file),
            unit=args.unit,
        )
    except (OSError, ValueError) as error:
        print("Error: " + " ".join(str(error).split()), file=sys.stderr)
        return 1
    print(
        json.dumps(table, ensure_ascii=False) if args.format == "json" else render_markdown(table)
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
